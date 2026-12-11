"""Runs our Core against the simulator's *own engine*, in-process, with a hostile network.

The engine source ships in the simulator image (copied to docs/sim_src). It is the
independent reference: every command we send is judged by the real rules, and any
rejection fails the test. The harness adds what the real server does to the stream:
duplicates, out-of-order delivery, a dropped connection with resume.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

SIM_SRC = Path(__file__).resolve().parents[2] / "docs" / "sim_src"
sys.path.insert(0, str(SIM_SRC))

from yard_sim.engine import Yard  # noqa: E402
from yard_sim.scenarios import generate  # noqa: E402

from app.config import Settings  # noqa: E402
from app.core import Core  # noqa: E402


class Harness:
    def __init__(self, scenario: str = "steady", hours: float = 1.0, seed: int = 42,
                 dup: float = 0.05, reorder: float = 0.05, max_delay_s: int = 30,
                 disconnect_at: int | None = None, disconnect_for: int = 120,
                 noise_seed: int = 7, dlog=None) -> None:
        scen = generate(scenario, seed)
        cut = int(hours * 3600)
        scen["duration_s"] = min(scen["duration_s"], cut)
        scen["timeline"] = [e for e in scen["timeline"] if e["t"] < cut and e["kind"] != "disconnect"]
        self.log: list[dict] = []  # every event, index = seq - 1
        self.yard = Yard(scen, self._emit)
        self.rnd = random.Random(noise_seed)
        self.dup, self.reorder, self.max_delay = dup, reorder, max_delay_s
        self.inflight: list[tuple[int, int, dict]] = []  # (deliver_at, order, event)
        self.order = 0
        self.connected = False
        self.disconnect_at, self.disconnect_for = disconnect_at, disconnect_for
        self.reconnect_at: int | None = None
        self.settle_at: int | None = None
        self.sent: list[dict] = []
        self.wall_ns = 0
        settings = Settings()
        settings.scenario = scenario
        self.core = Core(settings, "test", self._send, dlog=dlog, clock_ns=self._clock_ns,
                         wall=lambda: self.yard.t / 60.0)

    def _clock_ns(self) -> int:
        self.wall_ns += 1000
        return self.wall_ns

    # ---------------------------------------------------------------- network
    def _emit(self, ev: dict) -> None:
        if ev["type"] == "_DISCONNECT":
            return
        ev = {"seq": len(self.log) + 1, **ev}
        self.log.append(ev)
        if self.connected:
            self._deliver(ev)

    def _deliver(self, ev: dict, noisy: bool = True) -> None:
        delay = 0
        if noisy and self.rnd.random() < self.reorder:
            delay = self.rnd.randint(1, self.max_delay)
        self._queue(ev, delay)
        if noisy and self.rnd.random() < self.dup:
            self._queue(ev, self.rnd.randint(0, self.max_delay))

    def _queue(self, ev: dict, delay: int) -> None:
        self.order += 1
        self.inflight.append((self.yard.t + delay, self.order, dict(ev)))

    def _send(self, cmd: dict) -> bool:
        if not self.connected:
            return False
        self.sent.append(cmd)
        self.yard.handle_command(dict(cmd), 0.0)
        return True

    def connect(self, resume: bool) -> None:
        self.connected = True
        self.inflight = []
        if resume:
            for ev in self.log[self.core.seq.last_applied:]:
                self._deliver(ev, noisy=False)
            self.core.on_connected(True)
            self.settle_at = self.yard.t + 36  # ~0.6 s wall at speed 60
        else:
            snap = self.yard.snapshot()
            snap["as_of_seq"] = len(self.log)
            self.core.on_connected(False)
            self.core.on_frame(snap)

    # ---------------------------------------------------------------- run
    def run(self, max_extra_s: int = 3600) -> dict:
        self.connect(resume=False)
        limit = self.yard.duration + max_extra_s + 5
        while not self.yard.finished and self.yard.t < limit:
            t = self.yard.t
            if self.disconnect_at is not None and t == self.disconnect_at:
                self.connected = False
                self.inflight = []
                self.core.on_disconnected()
                self.reconnect_at = t + self.disconnect_for
            if self.reconnect_at is not None and t == self.reconnect_at:
                self.reconnect_at = None
                self.connect(resume=True)
            if self.settle_at is not None and t >= self.settle_at:
                self.settle_at = None
                self.core.settle_after_reconnect()
            self.yard.step()
            due = sorted(x for x in self.inflight if x[0] <= self.yard.t)
            self.inflight = [x for x in self.inflight if x[0] > self.yard.t]
            for _, _, ev in due:
                self.core.on_frame(ev)
        return self.yard.results()
