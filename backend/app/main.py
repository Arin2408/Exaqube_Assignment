"""Entry point: FastAPI app + simulator client + live push, all on one asyncio loop.

    uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.live import LiveHub
from .api.views import full_state
from .config import Settings
from .core import Core
from .decision_log import DecisionLog
from .sim_client import SimClient

settings = Settings()
logging.basicConfig(level=settings.log_level,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

RUN_ID = f"{settings.scenario}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
dlog = DecisionLog(settings.db_path, RUN_ID)

client: SimClient | None = None


def _send(cmd: dict) -> bool:
    return client.send_nowait(cmd) if client else False


core = Core(settings, RUN_ID, _send, dlog)
hub = LiveHub(core)


async def _timers() -> None:
    """Wall-clock housekeeping: settle after a resume, force a resume on a lost event."""
    settle_due: float | None = None
    last_reconnects = 0
    while True:
        await asyncio.sleep(0.05)
        if core.kpis.reconnects != last_reconnects:
            last_reconnects = core.kpis.reconnects
            settle_due = time.monotonic() + settings.settle_after_reconnect_s
        if settle_due and time.monotonic() >= settle_due and core.connected:
            settle_due = None
            core.settle_after_reconnect()
        if core.connected and core.seq.gap_age_s() > settings.gap_timeout_s and client:
            log.warning("seq %d missing for %.1fs", core.seq.last_applied + 1, core.seq.gap_age_s())
            core.seq._gap_since = time.monotonic()  # one forced resume per stall
            client.force_reconnect()
        if core.complete and not getattr(core, "_results_written", False):
            core._results_written = True
            _write_own_results()


def _write_own_results() -> None:
    res = core.state.results
    if not res:
        return
    out = Path(settings.results_dir)
    out.mkdir(parents=True, exist_ok=True)
    k = core.kpi_snapshot()
    payload = {"results": res, "allocator": {
        "run_id": RUN_ID, "our_latency_ms": k["latency_ms"], "replan_ms_max": k["replan_ms_max"],
        "ops": k["ops"]}}
    path = out / f"{res.get('scenario', settings.scenario)}_ours_{int(time.time())}.json"
    path.write_text(json.dumps(payload, indent=2))
    log.info("RUN_COMPLETE cost=%s -> %s", res.get("cost"), path)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    client = SimClient(
        settings.sim_url, core.on_frame, core.on_connected, core.on_disconnected,
        resume_from=lambda: core.seq.last_applied if core.state.loaded else None,
        finished=lambda: core.complete)
    tasks = [asyncio.create_task(client.run()), asyncio.create_task(hub.run(settings.push_hz)),
             asyncio.create_task(_timers())]
    log.info("run %s: allocator up, console on :%s", RUN_ID, settings.http_port)
    yield
    for t in tasks:
        t.cancel()
    dlog.close()


app = FastAPI(title="Yard crane allocator", lifespan=lifespan)


@app.get("/state")
def get_state():
    return JSONResponse(full_state(core))


@app.get("/kpis")
def get_kpis():
    return core.kpi_snapshot()


@app.get("/decisions/{job_id}")
def get_decisions(job_id: str):
    rows = core.decisions_for(job_id)
    if not rows:
        return JSONResponse({"job_id": job_id, "decisions": [],
                             "reason": "no decision logged for this job yet"}, status_code=404)
    return {"job_id": job_id, "decisions": rows}


@app.post("/overrides")
async def post_override(body: dict):
    status, payload = core.apply_override(body)
    return JSONResponse(payload, status_code=status)


@app.get("/health")
def health():
    return {"ok": True, "connected": core.connected, "run_id": RUN_ID,
            "last_seq": core.seq.last_applied, "complete": core.complete}


@app.websocket("/live")
async def live(ws: WebSocket):
    await hub.serve(ws)


static = Path(settings.static_dir)
if (static / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")
if static.is_dir():
    @app.get("/{path:path}")
    def spa(path: str):
        f = static / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(static / "index.html")
