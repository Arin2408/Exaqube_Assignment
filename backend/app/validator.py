"""The final gate: every command is checked here against our model before it is sent.

Each check mirrors the simulator's own (docs/sim_src/yard_sim/engine.py `_cmd_*`), plus two
race guards the simulator cannot see from its side:

* start-safety: REORDER and UNASSIGN name unstarted jobs. If the job could start in the
  simulator before our command lands (our view lags by up to ~0.5 s of reordering), the
  command would be rejected. We only send them when the job cannot start for at least
  `start_margin_s` simulated seconds.
* one structural command at a time: no REORDER/UNASSIGN on a crane while another of our
  commands on it is still unanswered.

A rejected command costs 50 points (= 25 relocations), so when in doubt, don't send.
"""
from __future__ import annotations

from .model.state import State
from .rules.crossing import Violation, check_bays
from .rules.placement import stack_ok
from .rules.timing import BAYS, BLOCKS, MIN_GAP, TRANSFER_ENTRY_BAY, travel_s


def _crane(state: State, crane_id: str) -> tuple[object, Violation | None]:
    c = state.cranes.get(crane_id)
    if c is None:
        return None, Violation("UNKNOWN_CRANE", f"no crane {crane_id}")
    if c.status == "DOWN":
        return None, Violation("CRANE_DOWN", f"{crane_id} is broken down")
    if c.transfer_to is not None:
        return None, Violation("CRANE_BUSY", f"{crane_id} is in the transfer lane")
    return c, None


def box_committed(state: State, container_id: str, ignore_job: str | None = None) -> bool:
    for j in state.jobs.values():
        if (j.container_id == container_id and j.id != ignore_job
                and j.state in ("ASSIGNED", "STARTED")):
            return True
    for c in state.cranes.values():
        for t in c.queue:
            if t.kind == "RELOCATE" and t.container_id == container_id:
                return True
            if t.ghost and t.job_id:  # an UNASSIGN in flight still commits its box
                gj = state.jobs.get(t.job_id)
                if gj and gj.container_id == container_id:
                    return True
    return False


def time_to_start_s(state: State, crane, job_id: str) -> float:
    """Lower bound on simulated seconds before `job_id` can start on `crane`."""
    t, pos = 0.0, crane.pos
    for i, task in enumerate(crane.queue):
        if task.kind == "JOB" and task.job_id == job_id and not task.ghost:
            return t + travel_s(pos, task.bay)
        if task.started and task.started_at is not None:
            t += max(0.0, task.est_s - (state.now - task.started_at))
            pos = task.bay
        elif i == 0 and task.kind == "RELOCATE":
            pos = task.to_bay or task.bay  # may be almost done: assume nothing left
        else:
            t += travel_s(pos, task.bay) + state.task_estimate(task)
            pos = task.to_bay or task.bay
    return 0.0  # not in the queue: treat as unsafe


def check_assign(state: State, job_id: str, crane_id: str, slot: tuple | None,
                 *, allow_held: bool = False) -> Violation | None:
    job = state.jobs.get(job_id)
    if job is None or job.state in ("DONE", "CANCELLED"):
        return Violation("UNKNOWN_JOB", f"no open job {job_id}")
    if not job.unassigned:
        return Violation("ALREADY_ASSIGNED", f"{job_id} is already {job.state.lower()}")
    crane, err = _crane(state, crane_id)
    if err:
        return err
    if crane.held and not allow_held and job.pinned_to != crane_id:
        return Violation("HELD", f"{crane_id} is on hold")
    if job.inbound:
        if slot is None:
            return Violation("SLOT_INVALID", "inbound job needs a slot")
        why = stack_ok(state.yard, slot, job.reefer)
        if why:
            return Violation("SLOT_INVALID", why)
        if slot[0] != crane.block:
            return Violation("WRONG_BLOCK", f"slot is in block {slot[0]}, {crane_id} in {crane.block}")
        bay = slot[1]
    else:
        box = state.yard.containers.get(job.container_id)
        if box is None or box.key is None:
            return Violation("UNKNOWN_JOB", f"box {job.container_id} is not in the yard")
        if box.key[0] != crane.block:
            return Violation("WRONG_BLOCK", f"box is in block {box.key[0]}, {crane_id} in {crane.block}")
        if box_committed(state, job.container_id, ignore_job=job_id):
            return Violation("BOX_COMMITTED", f"box {job.container_id} already has work queued")
        bay = box.key[1]
    if state.is_closed(crane.block, bay):
        return Violation("CLOSED_BAYS", f"bay {bay} of block {crane.block} is closed")
    return check_bays(crane.rail_view(), [bay], state.rail(crane.block), state.closed_in(crane.block))


def check_relocate(state: State, container_id: str, crane_id: str, to_key: tuple) -> Violation | None:
    crane, err = _crane(state, crane_id)
    if err:
        return err
    box = state.yard.containers.get(container_id)
    if box is None or box.key is None:
        return Violation("UNKNOWN_CONTAINER", f"no box {container_id}")
    why = stack_ok(state.yard, to_key, box.reefer)
    if why:
        return Violation("SLOT_INVALID", why)
    if box.key[0] != crane.block or to_key[0] != crane.block:
        return Violation("WRONG_BLOCK", "relocations stay inside the crane's block")
    if (to_key[1], to_key[2]) == (box.key[1], box.key[2]):
        return Violation("SLOT_INVALID", "cannot relocate a box onto its own stack")
    if box_committed(state, container_id):
        return Violation("BOX_COMMITTED", f"box {container_id} already has work queued")
    if state.is_closed(crane.block, to_key[1]) or state.is_closed(crane.block, box.key[1]):
        return Violation("CLOSED_BAYS", "relocation touches a closed bay")
    return check_bays(crane.rail_view(), [box.key[1], to_key[1]], state.rail(crane.block),
                      state.closed_in(crane.block))


def check_reorder(state: State, crane_id: str, job_ids: list[str], *, start_margin_s: float,
                  unacked: int = 0) -> Violation | None:
    crane, err = _crane(state, crane_id)
    if err:
        return err
    if unacked:
        return Violation("UNSETTLED", f"{crane_id} has {unacked} unanswered command(s)")
    current = crane.unstarted_job_ids()
    if sorted(current) != sorted(job_ids):
        return Violation("QUEUE_MISMATCH", "order must list exactly the unstarted jobs")
    if current and time_to_start_s(state, crane, current[0]) < start_margin_s:
        return Violation("START_RACE", f"{current[0]} may start before the reorder lands")
    return None


def check_unassign(state: State, job_id: str, *, start_margin_s: float,
                   unacked: int = 0) -> Violation | None:
    job = state.jobs.get(job_id)
    if job is None:
        return Violation("UNKNOWN_JOB", f"no job {job_id}")
    if job.state != "ASSIGNED":
        return Violation("NOT_UNASSIGNABLE", f"{job_id} is {job.state.lower()}")
    crane = state.cranes.get(job.crane_id or "")
    if crane is None or crane.find_job(job_id, ghosts=False) is None:
        return Violation("NOT_UNASSIGNABLE", f"{job_id} is not in a crane queue")
    if unacked:
        return Violation("UNSETTLED", f"{crane.id} has {unacked} unanswered command(s)")
    if time_to_start_s(state, crane, job_id) < start_margin_s:
        return Violation("START_RACE", f"{job_id} is about to start on {crane.id}")
    return None


def check_park(state: State, crane_id: str, bay: int) -> Violation | None:
    crane, err = _crane(state, crane_id)
    if err:
        return err
    if crane.queue:
        return Violation("CRANE_BUSY", f"{crane_id} has queued work")
    if not isinstance(bay, int) or not 1 <= bay <= BAYS:
        return Violation("BAY_INVALID", f"bay {bay} out of range")
    return check_bays(crane.rail_view(), [bay], state.rail(crane.block), state.closed_in(crane.block))


def check_transfer(state: State, crane_id: str, to_block: str) -> Violation | None:
    crane, err = _crane(state, crane_id)
    if err:
        return err
    if to_block not in BLOCKS or to_block == crane.block:
        return Violation("BLOCK_INVALID", f"bad target block {to_block}")
    if crane.queue:
        return Violation("CRANE_BUSY", f"{crane_id} has queued work")
    working = [c for c in state.cranes.values() if c.status == "UP" and (
        (c.block == to_block and c.transfer_to is None) or c.transfer_to == to_block)]
    if len(working) >= 3:
        return Violation("BLOCK_FULL", f"block {to_block} already has 3 working cranes")
    for o in state.rail(to_block):
        if o.lo < TRANSFER_ENTRY_BAY + MIN_GAP:
            return Violation("CROSSING", f"bay 1 of block {to_block} is not clear ({o.id} at {o.lo})")
    if state.is_closed(to_block, TRANSFER_ENTRY_BAY):
        return Violation("CLOSED_BAYS", f"bay 1 of block {to_block} is closed")
    return None
