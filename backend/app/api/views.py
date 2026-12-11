"""JSON views of the model for the console (shared by GET /state and WS /live frames)."""
from __future__ import annotations

from ..allocator.scoring import queue_schedule
from ..model.cranes import Crane
from ..model.jobs import Job
from ..model.state import State
from ..rules.crossing import allowed_interval
from ..rules.timing import BAYS, BLOCKS, ROWS

AT_RISK_S = 600  # less than 10 minutes of slack -> amber


def risk(job: Job) -> str:
    if job.eta is None:
        return "UNKNOWN"
    slack = job.deadline - job.eta
    return "ON_TIME" if slack > AT_RISK_S else ("AT_RISK" if slack > 0 else "LATE")


def refresh_etas(state: State, cranes: list[Crane] | None = None) -> set[str]:
    """Recompute ETA of every queued job on these cranes; returns job ids that changed."""
    changed = set()
    for c in cranes if cranes is not None else state.cranes.values():
        if c.status == "DOWN":
            continue
        for item, finish in queue_schedule(state, c):
            if item.job_id and item.kind == "JOB":
                j = state.jobs.get(item.job_id)
                if j and (j.eta is None or abs(j.eta - finish) >= 1):
                    j.eta = finish
                    changed.add(j.id)
    for j in state.jobs.values():  # waiting jobs: they are at least "now" late
        if j.unassigned:
            j.eta = max(state.now, j.eta or 0)
            changed.add(j.id)
    return changed


def crane_view(state: State, c: Crane) -> dict:
    lo, hi = c.committed_range()
    if c.transfer_to is None:
        alo, ahi = allowed_interval(c.rail_view(), state.rail(c.block), state.closed_in(c.block))
    else:
        alo, ahi = 1, 1
    queue = []
    for t in c.queue:
        if t.ghost:
            continue
        if t.kind == "JOB":
            queue.append(t.job_id)
        else:
            queue.append({"relocate": t.container_id, "from_bay": t.bay, "to_bay": t.to_bay,
                          "for_job": t.for_job})
    return {"id": c.id, "block": c.block, "bay": round(c.pos, 2), "status": c.status,
            "held": c.held, "moving": c.moving, "range": [lo, hi], "allowed": [alo, ahi],
            "queue": queue, "park_bay": c.park_bay, "transfer_to": c.transfer_to,
            "down_since": c.down_since, "est_up_at": c.est_up_at, "t": state.now}


def job_view(state: State, j: Job) -> dict:
    pos = None
    if j.crane_id and j.crane_id in state.cranes:
        ids = [t.job_id for t in state.cranes[j.crane_id].job_tasks()]
        pos = ids.index(j.id) + 1 if j.id in ids else None
    where = state.job_bay(j)
    return {"id": j.id, "type": j.type, "state": j.state, "crane": j.crane_id, "pos": pos,
            "container": j.container_id, "reefer": j.reefer, "ready_at": j.ready_at,
            "due_at": j.due_at, "deadline": j.deadline, "eta": j.eta, "risk": risk(j),
            "slot": list(j.slot) if j.slot else None,
            "where": list(where) if where else None, "block_hint": j.block_hint,
            "pinned": j.pinned_to, "prioritised": j.prioritised,
            "blocked_reason": j.blocked_reason}


def full_state(core) -> dict:
    s: State = core.state
    refresh_etas(s)
    blocks = {}
    for b in BLOCKS:
        blocks[b] = {"closed": [list(iv) for iv in s.closed_in(b)],
                     "heights": s.yard.heights(b), "reserved": s.yard.reserved_counts(b)}
    return {"version": s.version, "sim_time": s.now, "speed": core.settings.speed,
            "run_id": core.run_id, "seed": core.settings.seed,
            "last_seq": core.seq.last_applied, "scenario": core.settings.scenario,
            "config": {"bays": BAYS, "rows": ROWS, "blocks": list(BLOCKS)},
            "blocks": blocks,
            "cranes": [crane_view(s, c) for c in sorted(s.cranes.values(), key=lambda c: c.id)],
            "jobs": [job_view(s, j) for j in s.jobs.values() if j.open],
            "overrides": core.overrides.list(),
            "kpis": core.kpi_snapshot(),
            "alerts": core.alerts[-20:],
            "activity": core.insights.recent(),
            "history": core.insights.history,
            "baseline": core.baseline()}
