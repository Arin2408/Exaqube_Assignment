"""WS /live: pushes coalesced state changes at PUSH_HZ. No client polling.

Each tick, whatever the core marked dirty since the last tick goes into one frame.
Slow clients get a bounded queue: if it overflows we drop their frames and tell them to
`resync` (refetch GET /state) instead of letting memory grow.
"""
from __future__ import annotations

import asyncio
import logging
import time

import orjson
from fastapi import WebSocket, WebSocketDisconnect

from .views import crane_view, job_view, refresh_etas

log = logging.getLogger("live")


class LiveHub:
    def __init__(self, core) -> None:
        self.clients: dict[WebSocket, asyncio.Queue] = {}
        self.last_eta_refresh = 0.0
        self.attach(core)

    def attach(self, core) -> None:
        """Follow a new Core (a new run started from the console)."""
        self.core = core
        core.listeners.append(self.push_message)

    def push_message(self, msg: dict) -> None:
        data = orjson.dumps(msg, option=orjson.OPT_NON_STR_KEYS)
        for ws, q in list(self.clients.items()):
            self._offer(q, data)

    def _offer(self, q: asyncio.Queue, data: bytes) -> None:
        if q.full():
            while not q.empty():
                q.get_nowait()
            q.put_nowait(b'{"type":"resync"}')
        else:
            q.put_nowait(data)

    def build_frame(self) -> dict | None:
        core = self.core
        s = core.state
        d = s.dirty
        now = time.monotonic()
        eta_jobs: set[str] = set()
        if now - self.last_eta_refresh > 0.5:
            self.last_eta_refresh = now
            eta_jobs = refresh_etas(s)
        elif d.cranes:
            eta_jobs = refresh_etas(s, [s.cranes[c] for c in d.cranes if c in s.cranes])
        landed = core.overrides.landed()
        activity = core.insights.drain()
        if not (d.any() or eta_jobs or landed or activity):
            return None
        jobs = (d.jobs | eta_jobs) - d.removed_jobs
        for cid in d.cranes:  # queue changes move positions of every job on that crane
            c = s.cranes.get(cid)
            if c:
                jobs |= {t.job_id for t in c.job_tasks()}
        frame = {
            "type": "frame", "version": s.version, "sim_time": s.now,
            "wall_ms": int(time.time() * 1000),
            "cranes": [crane_view(s, s.cranes[c]) for c in sorted(d.cranes) if c in s.cranes],
            "stacks": [{"block": k[0], "bay": k[1], "row": k[2],
                        "h": s.yard.stacks[k].height, "r": len(s.yard.stacks[k].reserved)}
                       for k in sorted(d.stacks)],
            "jobs": [job_view(s, s.jobs[j]) for j in sorted(jobs)
                     if j in s.jobs and s.jobs[j].open],
            "removed_jobs": sorted(d.removed_jobs),
        }
        if d.kpis or eta_jobs:
            frame["kpis"] = core.kpi_snapshot()
        if d.closed:
            frame["closed"] = {b: [list(iv) for iv in s.closed_in(b)] for b in s.closed}
            frame["overrides"] = core.overrides.list()
        if landed:
            frame["plan_diff"] = landed
        if activity:
            frame["activity"] = activity
            frame["kpis"] = core.kpi_snapshot()
            frame["history"] = core.insights.history[-1:] if core.insights.history else []
        s.dirty.__init__()
        return frame

    async def run(self, hz: float) -> None:
        period = 1.0 / hz
        while True:
            await asyncio.sleep(period)
            try:
                frame = self.build_frame()
            except Exception:
                log.exception("frame build failed")
                continue
            if frame is None or not self.clients:
                continue
            data = orjson.dumps(frame, option=orjson.OPT_NON_STR_KEYS)
            for q in list(self.clients.values()):
                self._offer(q, data)

    async def serve(self, ws: WebSocket) -> None:
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        self.clients[ws] = q
        try:
            while True:
                data = await q.get()
                await ws.send_text(data.decode())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self.clients.pop(ws, None)
