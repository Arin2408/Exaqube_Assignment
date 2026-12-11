"""The allocator's own model of the yard, kept in step with the simulator's events.

Rule of thumb that keeps us safe: every simulator event either adds information we
cannot have guessed (a new job, a repaired crane) or *shrinks* what cranes have
committed to (a job done, a crane moved on, a cancellation). So a model that lags the
simulator by a few events is always *more* conservative than the truth, as long as our
own commands are applied to it the moment we send them (optimistic apply) and only
taken back when the simulator rejects them.

Only `Core` calls the mutating methods here (single writer).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..rules.crossing import RailCrane
from ..rules.timing import BLOCKS, TRANSFER_ENTRY_BAY, pick_s, place_s
from .cranes import Crane, Task
from .jobs import Job
from .yard import StackKey, Yard

log = logging.getLogger("state")


def slot_key(slot: dict | None) -> StackKey | None:
    if not slot:
        return None
    return (slot["block"], int(slot["bay"]), int(slot["row"]))


@dataclass
class Dirty:
    cranes: set[str] = field(default_factory=set)
    stacks: set[StackKey] = field(default_factory=set)
    jobs: set[str] = field(default_factory=set)
    removed_jobs: set[str] = field(default_factory=set)
    kpis: bool = False
    closed: bool = False

    def any(self) -> bool:
        return bool(self.cranes or self.stacks or self.jobs or self.removed_jobs
                    or self.kpis or self.closed)


class State:
    def __init__(self) -> None:
        self.yard = Yard()
        self.cranes: dict[str, Crane] = {}
        self.jobs: dict[str, Job] = {}
        self.now: float = 0.0  # latest simulated time we have seen
        self.closed: dict[str, list[tuple[int, int]]] = {b: [] for b in BLOCKS}
        self.loaded = False
        self.version = 0
        self.dirty = Dirty()
        self.anomalies = 0
        self.results: dict | None = None
        self.config: dict = {}

    # ================================================================ views
    def rail(self, block: str) -> list[RailCrane]:
        """Every crane occupying `block`'s rail, as the simulator sees it."""
        out = []
        for c in self.cranes.values():
            if c.transfer_to is not None and not c.transfer_pending:  # in the lane
                if c.transfer_to == block:
                    out.append(RailCrane(c.id, float(TRANSFER_ENTRY_BAY), (TRANSFER_ENTRY_BAY,)))
            else:
                if c.block == block:
                    out.append(c.rail_view())
                if c.transfer_pending and c.transfer_to == block:  # hold both rails until acked
                    out.append(RailCrane(c.id + "~", float(TRANSFER_ENTRY_BAY), (TRANSFER_ENTRY_BAY,)))
        return out

    def block_cranes(self, block: str) -> list[Crane]:
        return sorted((c for c in self.cranes.values()
                       if c.block == block and (c.transfer_to is None or c.transfer_pending)),
                      key=lambda c: c.pos)

    def closed_in(self, block: str) -> list[tuple[int, int]]:
        return self.closed.get(block, [])

    def is_closed(self, block: str, bay: int) -> bool:
        return any(a <= bay <= b for a, b in self.closed.get(block, []))

    def job_bay(self, job: Job) -> tuple[str, int] | None:
        """(block, bay) where the crane must work this job, if known."""
        if job.inbound:
            return (job.slot[0], job.slot[1]) if job.slot else None
        c = self.yard.containers.get(job.container_id)
        if c is None or c.key is None:
            return None
        return c.key[0], c.key[1]

    def crane_of_job(self, job_id: str) -> Crane | None:
        j = self.jobs.get(job_id)
        return self.cranes.get(j.crane_id) if j and j.crane_id else None

    def task_estimate(self, task: Task) -> float:
        if task.kind == "RELOCATE":
            return task.est_s
        job = self.jobs.get(task.job_id or "")
        if job is None:
            return 0.0
        if job.inbound:
            return place_s()
        return pick_s(len(self.yard.boxes_above(job.container_id)))

    # ================================================================ snapshot
    def load_snapshot(self, s: dict) -> None:
        self.__init__()  # type: ignore[misc]
        self.config = s.get("config", {})
        self.now = float(s.get("sim_time", 0))
        for c in sorted(s["containers"], key=lambda c: (c["slot"]["block"], c["slot"]["bay"],
                                                       c["slot"]["row"], c["slot"].get("tier", 0))):
            self.yard.add_box(c["id"], slot_key(c["slot"]), bool(c.get("reefer")),
                              float(c.get("departs_at") or 1e9))
        for j in s.get("open_jobs", []):
            job = self._job_from(j)
            job.state = {"PENDING": "PENDING", "ASSIGNED": "ASSIGNED",
                         "STARTED": "STARTED"}.get(j.get("status"), "PENDING")
            job.crane_id = j.get("crane_id")
            job.slot = slot_key(j.get("slot"))
            if job.slot is not None:
                self.yard.reserve(job.slot, job.id, job.departs_at or 1e9)
            self.jobs[job.id] = job
        for c in s["cranes"]:
            crane = Crane(id=c["id"], block=c["block"], pos=float(c.get("pos", c["bay"])),
                          status=c.get("status", "UP"), park_bay=c.get("park_bay"))
            if c.get("transfer_to") and (c.get("transfer_left_s") or 0) > 0:
                crane.transfer_to = c["transfer_to"]
            for item in c.get("queue", []):
                if isinstance(item, str):
                    job = self.jobs.get(item)
                    if job is None:
                        continue
                    where = self.job_bay(job)
                    bay = where[1] if where else crane.bay
                    crane.queue.append(Task("JOB", bay, job_id=job.id,
                                            started=job.state == "STARTED"))
                else:
                    cid = item.get("relocate")
                    to = slot_key(item.get("to_slot"))
                    box = self.yard.containers.get(cid)
                    bay = box.key[1] if box and box.key else (to[1] if to else crane.bay)
                    if to is not None:
                        self.yard.reserve(to, "R:" + cid, box.departs_at if box else 1e9)
                    crane.queue.append(Task("RELOCATE", bay, container_id=cid, to_key=to,
                                            to_bay=to[1] if to else None, est_s=61.0))
            self.cranes[crane.id] = crane
        self.loaded = True
        self.version += 1
        self.mark_all_dirty()

    def _job_from(self, j: dict) -> Job:
        return Job(id=j["job_id"], type=j["job_type"], container_id=j["container_id"],
                   reefer=bool(j.get("reefer")), ready_at=float(j.get("ready_at") or 0),
                   due_at=j.get("due_at"), block_hint=j.get("block_hint"),
                   departs_at=j.get("departs_at"))

    def mark_all_dirty(self) -> None:
        self.dirty.cranes |= set(self.cranes)
        self.dirty.stacks |= set(self.yard.stacks)
        self.dirty.jobs |= {j.id for j in self.jobs.values() if j.open}
        self.dirty.kpis = True
        self.dirty.closed = True

    # ================================================================ events
    def apply(self, ev: dict) -> dict[str, Any] | None:
        """Apply one in-order simulator event. Returns a small note for the allocator
        (e.g. which jobs went back to the pool), or None."""
        t = ev.get("type")
        if "sim_time" in ev and isinstance(ev["sim_time"], (int, float)):
            self.now = max(self.now, float(ev["sim_time"]))
        handler = getattr(self, "_on_" + str(t), None)
        if handler is None:
            return None
        self.version += 1
        return handler(ev)

    def add_job_request(self, ev: dict, recv_ns: int | None = None) -> Job | None:
        """JOB_REQUEST. Safe to call early (ahead of seq order) and again in order."""
        jid = ev["job_id"]
        if jid in self.jobs:
            return None
        job = self._job_from(ev)
        job.recv_ns = recv_ns
        self.jobs[jid] = job
        self.dirty.jobs.add(jid)
        return job

    def _on_JOB_REQUEST(self, ev: dict) -> dict:
        job = self.add_job_request(ev)
        return {"new_job": job.id if job else None}

    def _on_JOB_CANCELLED(self, ev: dict) -> dict:
        job = self.jobs.get(ev["job_id"])
        if job is None or job.state in ("DONE", "CANCELLED"):
            return {}
        if job.state == "STARTED":
            self.anomalies += 1
            log.warning("cancel for started job %s", job.id)
        crane = self.cranes.get(job.crane_id or "")
        if crane:  # the simulator removes it from the queue itself
            crane.remove_job(job.id)
            for t in crane.queue:
                if t.for_job == job.id:
                    t.for_job = None  # a queued dig-ahead cannot be withdrawn; it still runs
            self.dirty.cranes.add(crane.id)
        self._release_slot(job)
        job.state, job.crane_id = "CANCELLED", None
        self.dirty.removed_jobs.add(job.id)
        return {"cancelled": job.id, "crane": crane.id if crane else None}

    def _on_JOB_STARTED(self, ev: dict) -> dict:
        job = self.jobs.get(ev["job_id"])
        crane = self.cranes.get(ev.get("crane_id", ""))
        if job is None or crane is None:
            return {}
        job.state, job.crane_id = "STARTED", crane.id
        task = crane.find_job(job.id)
        if task is None:
            self.anomalies += 1
        else:
            task.started, task.started_at = True, float(ev.get("sim_time", self.now))
            task.est_s = self.task_estimate(task)
            idx = crane.queue.index(task)
            if idx != 0:
                # anything ahead of it must already be finished in the simulator
                for t in crane.queue[:idx]:
                    self._drop_task(crane, t)
                crane.queue = crane.queue[idx:]
        self.dirty.jobs.add(job.id)
        self.dirty.cranes.add(crane.id)
        return {}

    def _on_JOB_DONE(self, ev: dict) -> dict:
        job = self.jobs.get(ev["job_id"])
        crane = self.cranes.get(ev.get("crane_id", ""))
        if crane:
            crane.remove_job(ev["job_id"])
            self.dirty.cranes.add(crane.id)
        if ev.get("slot"):  # inbound box placed
            key = slot_key(ev["slot"])
            if job:
                self._release_slot(job)
            self.yard.add_box(ev["container_id"], key, bool(job.reefer if job else False),
                              float((job.departs_at if job else None) or 1e9))
            self.dirty.stacks.add(key)
        elif ev.get("from_slot"):
            key = self.yard.remove_box(ev["container_id"])
            if key:
                self.dirty.stacks.add(key)
        if job:
            job.state, job.done_at = "DONE", float(ev.get("sim_time", self.now))
            self.dirty.removed_jobs.add(job.id)
        self.dirty.kpis = True
        return {"done": ev["job_id"], "crane": crane.id if crane else None}

    def _on_JOB_FAILED(self, ev: dict) -> dict:
        jid = ev.get("job_id")
        crane = self.cranes.get(ev.get("crane_id", ""))
        if jid and crane:
            crane.remove_job(jid)
            self.dirty.cranes.add(crane.id)
        job = self.jobs.get(jid or "")
        if job and job.state not in ("DONE", "CANCELLED"):
            self._release_slot(job)
            job.state, job.crane_id = "PENDING", None
            self.dirty.jobs.add(job.id)
        return {"failed": jid, "reason": ev.get("reason")}

    def _on_CRANE_POSITION(self, ev: dict) -> dict:
        c = self.cranes.get(ev["crane_id"])
        if c is None:
            return {}
        if c.transfer_to is not None and ev.get("block") == c.transfer_to:
            c.transfer_to = None  # arrived through the transfer lane
            c.transfer_pending = False
        c.block = ev.get("block", c.block)
        c.pos = float(ev["bay"])
        c.moving = bool(ev.get("moving"))
        if not c.moving and not c.queue and c.park_bay is not None and c.bay == c.park_bay:
            c.park_bay = None
        self.dirty.cranes.add(c.id)
        return {"moved": c.id}

    def _on_CRANE_DOWN(self, ev: dict) -> dict:
        c = self.cranes.get(ev["crane_id"])
        if c is None:
            return {}
        c.status = "DOWN"
        c.down_since = float(ev.get("sim_time", self.now))
        c.est_up_at = ev.get("est_up_at")
        if ev.get("bay") is not None:
            c.pos = float(ev["bay"]) if abs(c.pos - ev["bay"]) > 0.5 else c.pos
        returned = []
        for t in list(c.queue):
            jid = self._drop_task(c, t)
            if jid:
                returned.append(jid)
        for jid in ev.get("returned_jobs", []):
            job = self.jobs.get(jid)
            if job and job.state in ("ASSIGNED", "STARTED"):
                self._release_slot(job)
                job.state, job.crane_id = "PENDING", None
            if jid not in returned:
                returned.append(jid)
        c.queue, c.park_bay = [], None
        self.dirty.cranes.add(c.id)
        self.dirty.jobs |= set(returned)
        return {"down": c.id, "returned": returned}

    def _on_CRANE_UP(self, ev: dict) -> dict:
        c = self.cranes.get(ev["crane_id"])
        if c is None:
            return {}
        c.status, c.down_since, c.est_up_at = "UP", None, None
        self.dirty.cranes.add(c.id)
        return {"up": c.id}

    def _on_CONTAINER_MOVED(self, ev: dict) -> dict:
        cid, key = ev["container_id"], slot_key(ev["slot"])
        old = self.yard.move_box(cid, key)
        self.dirty.stacks.add(key)
        if old:
            self.dirty.stacks.add(old)
        if ev.get("reason") == "RELOCATE":
            for c in self.cranes.values():
                t = c.remove_reloc(cid)
                if t:
                    self.yard.release(t.to_key, "R:" + cid)
                    self.dirty.cranes.add(c.id)
                    break
        # every move, automatic dig or ours, is one relocation in the score
        self.dirty.kpis = True
        # keep pickup tasks pointing at the right bay (a relocation can move a box's bay)
        return {"moved_box": cid, "reason": ev.get("reason")}

    def _on_RELOCATE_FAILED(self, ev: dict) -> dict:
        c = self.cranes.get(ev.get("crane_id", ""))
        cid = ev.get("container_id")
        if c and cid:
            t = c.remove_reloc(cid)
            if t:
                self.yard.release(t.to_key, "R:" + cid)
            self.dirty.cranes.add(c.id)
        return {"reloc_failed": cid}

    def _on_CLOCK(self, ev: dict) -> dict:
        return {"clock": self.now}

    def _on_RUN_COMPLETE(self, ev: dict) -> dict:
        self.results = ev.get("results")
        self.dirty.kpis = True
        return {"complete": True}

    # ================================================================ helpers
    def _release_slot(self, job: Job) -> None:
        if job.inbound and job.slot is not None and job.state != "DONE":
            self.yard.release(job.slot, job.id)
            self.dirty.stacks.add(job.slot)
            job.slot = None

    def _drop_task(self, crane: Crane, task: Task) -> str | None:
        """Forget a task that the simulator no longer has. Returns its job id, if any."""
        if task in crane.queue:
            crane.queue.remove(task)
        if task.kind == "RELOCATE":
            self.yard.release(task.to_key, "R:" + (task.container_id or ""))
            if task.to_key:
                self.dirty.stacks.add(task.to_key)
            return None
        job = self.jobs.get(task.job_id or "")
        if job and job.state in ("ASSIGNED", "STARTED"):
            self._release_slot(job)
            job.state, job.crane_id = "PENDING", None
            self.dirty.jobs.add(job.id)
            return job.id
        return None
