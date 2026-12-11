"""Start and stop the official simulator for the console's "New run" button.

Two ways, picked automatically:
  * process: inside our Docker image the simulator's own package is copied unchanged from
    the official image (see Dockerfile; SIM_HOME points at it), so we run it as a child process;
  * docker:  running on a host with the Docker CLI, we start the official image itself.

Either way the simulator listens on localhost:RUN_PORT, so it never clashes with one you
started yourself on 7070.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

log = logging.getLogger("sim_runner")

IMAGE = os.environ.get("SIM_IMAGE", "ghcr.io/exaqube/yard-sim:1.0")
RUN_PORT = int(os.environ.get("SIM_RUN_PORT", 7090))
CONTAINER = f"yard-sim-console-{RUN_PORT}"  # one per port, so two allocators never collide
SCENARIOS = ("steady", "peak", "chaos")


class SimRunner:
    def __init__(self, results_dir: str) -> None:
        self.results_dir = Path(results_dir).resolve() / "console"
        self.sim_home = os.environ.get("SIM_HOME")
        self.proc: asyncio.subprocess.Process | None = None

    @property
    def mode(self) -> str | None:
        if self.sim_home and (Path(self.sim_home) / "yard_sim").is_dir():
            return "process"
        if shutil.which("docker"):
            return "docker"
        return None

    @property
    def url(self) -> str:
        return f"ws://localhost:{RUN_PORT}/stream"

    async def start(self, scenario: str, speed: float, seed: int) -> str:
        """Start a fresh simulator; returns its stream URL once it accepts connections."""
        mode = self.mode
        if mode is None:
            raise RuntimeError("can't start a simulator here: no Docker CLI and no bundled "
                               "simulator. Start one yourself and restart the allocator.")
        await self.stop()
        self.results_dir.mkdir(parents=True, exist_ok=True)
        args = ["--scenario", scenario, "--speed", str(speed), "--seed", str(seed)]
        if mode == "process":
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "yard_sim.server", *args, "--host", "127.0.0.1",
                "--port", str(RUN_PORT), "--results-dir", str(self.results_dir),
                cwd=self.sim_home, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
        else:
            p = await asyncio.create_subprocess_exec(
                "docker", "run", "-d", "--rm", "--name", CONTAINER, "-p", f"{RUN_PORT}:7070",
                "-v", f"{self.results_dir}:/app/results", IMAGE, *args,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, err = await p.communicate()
            if p.returncode != 0:
                raise RuntimeError(f"docker run failed: {err.decode().strip()[:300]}")
        await self._wait_ready()
        log.info("simulator started (%s): %s seed %s at %sx on %s", mode, scenario, seed, speed, self.url)
        return self.url

    async def _wait_ready(self, timeout_s: float = 30.0) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while loop.time() < deadline:
            if self.proc is not None and self.proc.returncode is not None:
                raise RuntimeError("the simulator exited right after starting")
            try:
                _, w = await asyncio.open_connection("127.0.0.1", RUN_PORT)
                w.close()
                return
            except OSError:
                await asyncio.sleep(0.25)
        raise RuntimeError("the simulator did not start listening within 30 s")

    async def stop(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.proc.kill()
        self.proc = None
        if self.mode == "docker":
            p = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", CONTAINER,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await p.wait()
