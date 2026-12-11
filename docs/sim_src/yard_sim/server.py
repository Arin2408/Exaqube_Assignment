"""WebSocket server: drives the clock, delivers events with realistic noise,
and applies allocator commands.

    python -m yard_sim.server --scenario steady --speed 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from .engine import Yard
from .scenarios import PROFILES, generate

log = logging.getLogger("yard-sim")


class SimServer:
    def __init__(self, scenario: dict, speed: float, results_dir: Path, no_noise: bool):
        self.scenario = scenario
        self.speed = speed
        self.results_dir = results_dir
        noise = scenario["delivery"]
        self.dup_rate = 0.0 if no_noise else noise["duplicate_rate"]
        self.reorder_rate = 0.0 if no_noise else noise["reorder_rate"]
        self.rnd = random.Random(f"delivery:{scenario['seed']}")
        self.events: list[tuple[str, str | None]] = []  # index = seq - 1: (json, job_id)
        self.client: ServerConnection | None = None
        self.queue: asyncio.Queue[str] | None = None
        self.first_client = asyncio.Event()
        self.done = asyncio.Event()
        self.yard = Yard(scenario, self._emit)

    # -------------------------------------------------------------- events
    def _emit(self, ev: dict) -> None:
        if ev["type"] == "_DISCONNECT":
            if self.client is not None:
                log.warning("scripted network drop at sim t=%s", self.yard.t)
                asyncio.ensure_future(self.client.close(1012, "simulated network drop"))
            return
        seq = len(self.events) + 1
        msg = json.dumps({"seq": seq, **ev}, separators=(",", ":"))
        job_id = ev["job_id"] if ev["type"] == "JOB_REQUEST" else None
        self.events.append((msg, job_id))
        self._deliver(msg, job_id)
        if ev["type"] == "RUN_COMPLETE":
            self._write_results(ev["results"])

    def _stamp(self, job_id: str | None) -> None:
        """Latency starts when a job request first reaches a connected client."""
        if job_id:
            job = self.yard.jobs.get(job_id)
            if job and job.requested_wall is None:
                job.requested_wall = time.monotonic()

    def _put(self, q: asyncio.Queue, msg: str, job_id: str | None) -> None:
        if q is not self.queue:
            return  # that client is gone; the event is replayed on resume
        q.put_nowait(msg)
        self._stamp(job_id)

    def _deliver(self, msg: str, job_id: str | None) -> None:
        q = self.queue
        if q is None:
            return  # no client: it stays in the log for resume
        loop = asyncio.get_running_loop()
        if self.rnd.random() < self.reorder_rate:
            loop.call_later(self.rnd.uniform(0.05, 0.5), self._put, q, msg, job_id)
        else:
            self._put(q, msg, job_id)
        if self.rnd.random() < self.dup_rate:
            loop.call_later(self.rnd.uniform(0.0, 0.5), self._put, q, msg, None)

    def _write_results(self, results: dict) -> None:
        self.results_dir.mkdir(parents=True, exist_ok=True)
        path = self.results_dir / f"{results['scenario']}-seed{results['seed']}-{int(time.time())}.json"
        path.write_text(json.dumps(results, indent=2))
        log.info("RUN_COMPLETE cost=%s -> %s", results["cost"], path)
        self.done.set()

    # -------------------------------------------------------------- clients
    async def handler(self, ws: ServerConnection) -> None:
        query = parse_qs(urlparse(ws.request.path).query)
        resume = query.get("resume_from", [None])[0]

        if self.client is not None:
            await self.client.close(1000, "replaced by a newer connection")
        q: asyncio.Queue[str] = asyncio.Queue()
        if resume is not None:
            try:
                start = max(0, int(resume))
            except ValueError:
                await ws.close(1008, "resume_from must be an integer")
                return
            self.client, self.queue = ws, q
            for msg, job_id in self.events[start:]:
                self._put(q, msg, job_id)
            log.info("client resumed from seq %s (%s events replayed)", start, len(self.events) - start)
        else:
            snap = self.yard.snapshot()
            snap["as_of_seq"] = len(self.events)
            self.client, self.queue = ws, q
            q.put_nowait(json.dumps(snap, separators=(",", ":")))
            for j in snap["open_jobs"]:
                self._stamp(j["job_id"])
            log.info("client connected, snapshot as_of_seq=%s", snap["as_of_seq"])
        self.first_client.set()

        sender = asyncio.create_task(self._sender(ws, q))
        try:
            async for raw in ws:
                try:
                    cmd = json.loads(raw)
                except ValueError:
                    cmd = None
                if not isinstance(cmd, dict):
                    await ws.send(json.dumps({"type": "ERROR", "error": "commands must be JSON objects"}))
                    continue
                self.yard.handle_command(cmd, time.monotonic())  # never raises
        except ConnectionClosed:
            pass
        finally:
            sender.cancel()
            if self.client is ws:
                self.client, self.queue = None, None
                log.info("client disconnected at sim t=%s, last seq=%s", self.yard.t, len(self.events))

    async def _sender(self, ws: ServerConnection, q: asyncio.Queue[str]) -> None:
        try:
            while True:
                await ws.send(await q.get())
        except (ConnectionClosed, asyncio.CancelledError):
            pass

    # -------------------------------------------------------------- clock
    async def clock(self) -> None:
        await self.first_client.wait()
        log.info("clock started: %s at %sx", self.scenario["name"], self.speed)
        tick = 1.0 / self.speed
        nxt = time.monotonic()
        while not self.yard.finished:
            self.yard.step()
            if self.yard.t % 3600 == 0:
                log.info("sim hour %d: %d jobs seen, %d rejections",
                         self.yard.t // 3600, len(self.yard.jobs), self.yard.rejections)
            nxt += tick
            delay = nxt - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            elif self.yard.t % 50 == 0:
                await asyncio.sleep(0)  # let sockets breathe when running flat out


async def main() -> None:
    ap = argparse.ArgumentParser(description="Exaqube yard simulator")
    ap.add_argument("--scenario", default="steady", choices=sorted(PROFILES))
    ap.add_argument("--scenario-file", help="load a scenario JSON instead of generating one")
    ap.add_argument("--dump-scenario", help="write the generated scenario JSON here and exit")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--hours", type=float, help="cut the scenario to its first N sim hours (quick tests)")
    ap.add_argument("--speed", type=float, default=60, help="sim seconds per wall second")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7070)
    ap.add_argument("--results-dir", default="results")
    ap.add_argument("--no-noise", action="store_true", help="no duplicates or reordering")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.scenario_file:
        scenario = json.loads(Path(args.scenario_file).read_text())
    else:
        scenario = generate(args.scenario, args.seed)
    if args.hours:
        cut = int(args.hours * 3600)
        scenario["duration_s"] = min(scenario["duration_s"], cut)
        scenario["timeline"] = [e for e in scenario["timeline"] if e["t"] < cut]
    if args.dump_scenario:
        Path(args.dump_scenario).write_text(json.dumps(scenario))
        print(f"wrote {args.dump_scenario}")
        return

    sim = SimServer(scenario, args.speed, Path(args.results_dir), args.no_noise)

    async def route(ws: ServerConnection) -> None:
        if urlparse(ws.request.path).path != "/stream":
            await ws.close(1008, "connect to /stream")
            return
        await sim.handler(ws)

    async with serve(route, args.host, args.port, max_queue=None, ping_interval=20):
        log.info("listening on ws://%s:%s/stream", args.host, args.port)
        clock = asyncio.create_task(sim.clock())
        await sim.done.wait()
        await asyncio.sleep(3)  # let the client read RUN_COMPLETE
        clock.cancel()


if __name__ == "__main__":
    asyncio.run(main())
