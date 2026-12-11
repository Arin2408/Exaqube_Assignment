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
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.live import LiveHub
from .api.views import full_state
from .config import Settings
from .core import Core
from .decision_log import DecisionLog
from .insights import bay_detail, preview_pin, report
from .sim_client import SimClient
from .sim_runner import SCENARIOS, SimRunner

settings = Settings()
logging.basicConfig(level=settings.log_level,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

RUN_ID = f"{settings.scenario}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
dlog = DecisionLog(settings.db_path, RUN_ID)

client: SimClient | None = None
client_task: asyncio.Task | None = None
run_settings = settings  # this run's scenario / speed / seed / simulator URL
runner = SimRunner(settings.results_dir)
run_lock = asyncio.Lock()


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
    path = out / f"{res.get('scenario', run_settings.scenario)}_ours_{int(time.time())}.json"
    path.write_text(json.dumps(payload, indent=2))
    log.info("RUN_COMPLETE cost=%s -> %s", res.get("cost"), path)


def _make_client() -> SimClient:
    # the lambdas read the module's current `core`, so they follow a new run
    return SimClient(
        run_settings.sim_url, core.on_frame, core.on_connected, core.on_disconnected,
        resume_from=lambda: core.seq.last_applied if core.state.loaded else None,
        finished=lambda: core.complete)


async def new_run(scenario: str, speed: float, seed: int) -> dict:
    """The console's "New run" button: start a fresh simulator, then a fresh allocator state
    connected to it. The old run's decision log and results stay where they are."""
    global core, dlog, client, client_task, RUN_ID, run_settings
    async with run_lock:
        url = await runner.start(scenario, speed, seed)  # first, so a failure changes nothing
        if client_task is not None:
            client_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await client_task
        run_settings = replace(settings, scenario=scenario, speed=float(speed), seed=int(seed),
                               sim_url=url)
        RUN_ID = f"{scenario}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        dlog.close()
        dlog = DecisionLog(settings.db_path, RUN_ID)
        core = Core(run_settings, RUN_ID, _send, dlog)
        hub.attach(core)
        client = _make_client()
        client_task = asyncio.create_task(client.run())
        info = run_info()
        hub.push_message({"type": "new_run", "run": info})
        log.info("new run %s from the console", RUN_ID)
        return info


def run_info() -> dict:
    return {"run_id": RUN_ID, "scenario": run_settings.scenario, "speed": run_settings.speed,
            "seed": run_settings.seed, "complete": core.complete, "connected": core.connected,
            "can_start": runner.mode is not None, "start_mode": runner.mode,
            "scenarios": list(SCENARIOS)}


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    global client, client_task
    client = _make_client()
    client_task = asyncio.create_task(client.run())
    tasks = [asyncio.create_task(hub.run(settings.push_hz)), asyncio.create_task(_timers())]
    log.info("run %s: allocator up, console on :%s", RUN_ID, settings.http_port)
    yield
    for t in tasks + [client_task]:
        t.cancel()
    await runner.stop()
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


@app.get("/bay/{block}/{bay}")
def get_bay(block: str, bay: int):
    """Every stack in one bay: boxes bottom to top, when each leaves, what is on its way."""
    if block not in ("A", "B", "C") or not 1 <= bay <= 40:
        return JSONResponse({"reason": "no such bay"}, status_code=404)
    return bay_detail(core, block, bay)


@app.get("/preview/pin")
def get_pin_preview(job_id: str, crane_id: str):
    """Dry run of PIN_JOB for the console's drag preview. Changes nothing."""
    return preview_pin(core, job_id, crane_id)


@app.get("/report")
def get_report():
    return report(core, core.baseline())


@app.get("/runs")
def get_run():
    return run_info()


@app.post("/runs")
async def post_run(body: dict):
    """Start a new simulator run: {"scenario": "peak", "speed": 60, "seed": 42}."""
    scenario = body.get("scenario", "steady")
    try:
        speed = float(body.get("speed", 60))
        seed = int(body.get("seed", 42))
    except (TypeError, ValueError):
        return JSONResponse({"reason": "speed and seed must be numbers"}, status_code=422)
    if scenario not in SCENARIOS:
        return JSONResponse({"reason": f"scenario must be one of {', '.join(SCENARIOS)}"}, status_code=422)
    if not 1 <= speed <= 600:
        return JSONResponse({"reason": "speed must be between 1 and 600"}, status_code=422)
    if run_lock.locked():
        return JSONResponse({"reason": "a run is already starting"}, status_code=409)
    try:
        return await new_run(scenario, speed, seed)
    except RuntimeError as e:
        return JSONResponse({"reason": str(e)}, status_code=503)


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
