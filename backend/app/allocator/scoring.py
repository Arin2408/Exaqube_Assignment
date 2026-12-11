"""Cost model for choosing a crane, a queue position and a slot.

Everything is expressed in *score points*, the same unit the simulator grades us in
(1 point = 1 late truck minute = 1/5 late vessel minute = 1/2 relocation).
The small terms (travel, reach, balance, eta) are tie-breakers that keep the yard
flexible when nothing is late yet.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..model.cranes import Crane, Task
from ..model.state import State
from ..rules.timing import lateness_cost, travel_s

# --- weights ---------------------------------------------------------------------
W_TRAVEL = 0.01  # per second of extra gantry travel
W_REACH = 0.15  # per bay the crane's committed range grows (squeezes its neighbour)
W_BAL = 0.25  # per job already queued on the crane (spreads work)
W_ETA = 0.04  # per minute until the job would be finished (prefer the crane that is free soonest)
HINT_PENALTY = 0.5  # inbound box placed outside its hinted block (not scored by the sim)
REORDER_THRESHOLD = 1.0  # only REORDER if it saves at least this many points
RELOC_POINTS = 2.0


@dataclass
class NewItem:
    """A job we are thinking about adding (not in the queue yet)."""
    job_id: str
    bay: int
    est_s: float


def queue_schedule(state: State, crane: Crane, order: list[str] | None = None,
                   extra: NewItem | None = None, extra_at: int | None = None
                   ) -> list[tuple[object, float]]:
    """Estimated finish time (sim s) of each task, in execution order.

    `order`: a new order for the unstarted jobs (as REORDER would apply it).
    `extra`: a new job appended (or inserted at index `extra_at` among unstarted jobs).
    """
    tasks = crane.live_tasks()
    started = [t for t in tasks if t.started]
    relocs = [t for t in tasks if not t.started and t.kind == "RELOCATE"]
    jobs: list = [t for t in tasks if not t.started and t.kind == "JOB"]
    if order is not None:
        by_id = {t.job_id: t for t in jobs}
        jobs = [by_id[j] for j in order if j in by_id]
        seq: list = started + relocs + jobs
    else:
        seq = list(tasks)  # the queue as it is (relocations may sit between jobs)
    if extra is not None:
        if extra_at is None:
            seq.append(extra)
        else:
            head = [t for t in seq if t.started or t.kind == "RELOCATE"]
            rest = [t for t in seq if t not in head]
            rest.insert(extra_at, extra)
            seq = head + rest

    t, pos = state.now, crane.pos
    out: list[tuple[object, float]] = []
    for item in seq:
        if isinstance(item, NewItem):
            t += travel_s(pos, item.bay) + item.est_s
            pos = item.bay
        elif item.started and item.started_at is not None:
            t += max(0.0, item.est_s - (state.now - item.started_at))
            pos = item.bay
        else:
            t += travel_s(pos, item.bay) + (item.est_s or state.task_estimate(item))
            pos = item.to_bay or item.bay
        out.append((item, t))
    return out


def schedule_cost(state: State, sched: list[tuple[object, float]]) -> float:
    """Weighted lateness (score points) of the jobs in a schedule."""
    cost = 0.0
    for item, finish in sched:
        jid = item.job_id
        job = state.jobs.get(jid) if jid else None
        if job is not None:
            cost += lateness_cost(job.type, job.deadline, finish)
    return cost


def schedule_travel(state: State, crane: Crane, sched: list[tuple[object, float]]) -> float:
    pos, total = crane.pos, 0.0
    for item, _ in sched:
        total += abs(pos - item.bay)
        pos = getattr(item, "to_bay", None) or item.bay
    return total


def last_bay(crane: Crane) -> float:
    """Where the crane will be once its current queue is done."""
    tasks = crane.live_tasks()
    if not tasks:
        return float(crane.park_bay) if crane.park_bay is not None else crane.pos
    last = tasks[-1]
    return float(last.to_bay or last.bay)
