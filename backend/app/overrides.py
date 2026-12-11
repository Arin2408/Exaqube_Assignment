"""Operator overrides: PIN_JOB, HOLD_CRANE, CLOSE_BAYS, PRIORITISE, RELEASE.

Each one is checked for feasibility *before* anything is sent. If it cannot be honoured
we answer 409 with a plain-English reason and change nothing. Otherwise we send the
commands, return 200 with the plan diff, and the allocator replans around it from then on.

Moves that need an UNASSIGN first (pin a job that sits on another crane, hold a crane with
queued work, close bays with work queued in them) happen in two steps: the UNASSIGN goes
out now, and the job is reassigned as soon as the simulator confirms it (a few ms later).
The console receives those follow-up moves as `plan_diff` messages on /live.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .rules.crossing import RailCrane, allowed_interval, check_bays
from .rules.timing import BAYS, BLOCKS
from . import validator as V

if TYPE_CHECKING:
    from .core import Core


class Conflict(Exception):
    pass


class Overrides:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self.active: dict[int, dict] = {}
        self.next_id = 1
        self.watch: dict[str, dict] = {}  # job id -> pending move to report when it lands

    @property
    def s(self):
        return self.core.state

    @property
    def margin(self) -> float:
        return self.core.allocator.start_margin_s

    # ------------------------------------------------------------------ entry
    def apply(self, body: dict) -> tuple[int, dict]:
        kind = body.get("type")
        handler = {"PIN_JOB": self._pin, "HOLD_CRANE": self._hold, "CLOSE_BAYS": self._close,
                   "PRIORITISE": self._prioritise, "RELEASE": self._release}.get(kind)
        if handler is None:
            return 422, {"reason": f"unknown override type {kind!r}"}
        before = self._plan()
        try:
            record = handler(body)
        except Conflict as e:
            return 409, {"reason": str(e)}
        except (KeyError, TypeError, ValueError) as e:
            return 422, {"reason": f"bad request: {e}"}
        oid = None
        if record is not None:
            oid = self.next_id
            self.next_id += 1
            record["id"] = oid
            self.active[oid] = record
        diff = self._diff(before, self._plan())
        self.s.dirty.closed = True
        self.s.version += 1
        return 200, {"override_id": oid, "plan_diff": diff, "state_version": self.s.version,
                     "pending": sorted(self.watch)}

    def list(self) -> list[dict]:
        return list(self.active.values())

    # ------------------------------------------------------------------ helpers
    def _plan(self) -> dict[str, dict]:
        out = {}
        for c in self.s.cranes.values():
            for i, jid in enumerate(t.job_id for t in c.job_tasks()):
                j = self.s.jobs[jid]
                out[jid] = {"crane": c.id, "pos": i + 1, "slot": list(j.slot) if j.slot else None}
        return out

    @staticmethod
    def _diff(before: dict, after: dict) -> list[dict]:
        diff = []
        for jid in sorted(set(before) | set(after)):
            a, b = before.get(jid), after.get(jid)
            if a == b:
                continue
            diff.append({"job_id": jid,
                         "from_crane": a["crane"] if a else None,
                         "to_crane": b["crane"] if b else None,
                         "from_pos": a["pos"] if a else None,
                         "to_pos": b["pos"] if b else None,
                         "slot_change": ({"from": a["slot"] if a else None,
                                          "to": b["slot"] if b else None}
                                         if (a and a["slot"]) != (b and b["slot"]) else None)})
        return diff

    def _job(self, job_id) -> object:
        job = self.s.jobs.get(job_id)
        if job is None:
            raise Conflict(f"There is no job {job_id}.")
        if job.state in ("DONE", "CANCELLED"):
            raise Conflict(f"{job_id} is already {job.state.lower()}.")
        if job.state == "STARTED":
            raise Conflict(f"{job_id} has already started on {job.crane_id}; "
                           "a started move cannot be changed.")
        return job

    def _crane(self, crane_id):
        c = self.s.cranes.get(crane_id)
        if c is None:
            raise Conflict(f"There is no crane {crane_id}.")
        return c

    def _unassign(self, job, why: str) -> None:
        crane = self.s.cranes[job.crane_id]
        # several UNASSIGNs on one crane are independent, so only the start race matters
        v = V.check_unassign(self.s, job.id, start_margin_s=self.margin)
        if v:
            raise Conflict(f"Can't move {job.id} off {crane.id} right now: {v.detail}. "
                           "Try again in a few seconds.")
        self.watch[job.id] = {"from_crane": crane.id, "why": why}
        self.core.tracker.send({"type": "UNASSIGN", "job_id": job.id})

    def landed(self) -> list[dict]:
        """Jobs we moved for an override that now have a new crane (for /live)."""
        out = []
        for jid in list(self.watch):
            j = self.s.jobs.get(jid)
            if j is None or j.state in ("DONE", "CANCELLED"):
                self.watch.pop(jid)
                continue
            if j.crane_id or j.state == "BLOCKED":
                w = self.watch.pop(jid)
                out.append({"job_id": jid, "from_crane": w["from_crane"], "to_crane": j.crane_id,
                            "slot": list(j.slot) if j.slot else None,
                            "blocked": j.blocked_reason if j.state == "BLOCKED" else None,
                            "why": w["why"]})
        return out

    # ------------------------------------------------------------------ PIN_JOB
    def _pin(self, body: dict) -> dict:
        job = self._job(body["job_id"])
        crane = self._crane(body["crane_id"])
        self._pin_check(job, crane)
        return self._pin_apply(job, crane)

    def _pin_check(self, job, crane) -> None:
        """Every PIN_JOB feasibility check, without changing anything (also used by the
        console's drag preview)."""
        s = self.s
        if crane.status == "DOWN":
            raise Conflict(f"Can't pin {job.id} to {crane.id}: {crane.id} is broken down.")
        if crane.transfer_to:
            raise Conflict(f"Can't pin {job.id} to {crane.id}: it is in the transfer lane.")
        if not job.inbound:
            box = s.yard.containers.get(job.container_id)
            if box is None or box.key is None:
                raise Conflict(f"Can't pin {job.id}: its box is not in the yard.")
            if box.key[0] != crane.block:
                raise Conflict(f"Can't pin {job.id} to {crane.id}: the box is in block "
                               f"{box.key[0]} and {crane.id} works block {crane.block}.")
            bay = box.key[1]
            if s.is_closed(crane.block, bay):
                raise Conflict(f"Can't pin {job.id}: bay {bay} is closed.")
            # would the crane be allowed to reach the box? Judge it as if the job had
            # already left its current crane (that is what the UNASSIGN will do).
            rail = s.rail(crane.block)
            old = s.cranes.get(job.crane_id or "")
            if old is not None and old.id != crane.id and old.block == crane.block:
                others = [t for t in old.live_tasks() if t.job_id != job.id]
                bays = [old.bay] + [t.bay for t in others] + \
                    [t.to_bay for t in others if t.to_bay] + \
                    ([old.park_bay] if old.park_bay else [])
                rail = [r for r in rail if r.id != old.id] + [RailCrane(old.id, old.pos, tuple(bays))]
            v = check_bays(crane.rail_view(), [bay], rail, s.closed_in(crane.block))
            if v:
                raise Conflict(f"Can't pin {job.id} to {crane.id}: {v.detail}.")
        else:
            lo, hi = allowed_interval(crane.rail_view(), s.rail(crane.block), s.closed_in(crane.block))
            if lo > hi:
                raise Conflict(f"Can't pin {job.id} to {crane.id}: it has no free bays to work in.")

    def _pin_apply(self, job, crane) -> dict:
        if job.crane_id == crane.id:
            job.pinned_to = crane.id
            return {"type": "PIN_JOB", "job_id": job.id, "crane_id": crane.id}
        prev_pin = job.pinned_to
        job.pinned_to = crane.id
        if job.crane_id:
            try:
                self._unassign(job, f"pinned to {crane.id}")
            except Conflict:
                job.pinned_to = prev_pin
                raise
        else:
            if not self.core.allocator.on_job(job.id, "OVERRIDE"):
                reason = job.blocked_reason or "no valid option"
                job.pinned_to = prev_pin
                job.state = "PENDING"
                raise Conflict(f"Can't pin {job.id} to {crane.id}: {reason}.")
        return {"type": "PIN_JOB", "job_id": job.id, "crane_id": crane.id}

    # ------------------------------------------------------------------ HOLD_CRANE
    def _hold(self, body: dict) -> dict:
        crane = self._crane(body["crane_id"])
        if crane.held:
            raise Conflict(f"{crane.id} is already on hold.")
        # check every move first, so we either do all of it or nothing
        movable = [t.job_id for t in crane.job_tasks()
                   if not t.started and self.s.jobs[t.job_id].pinned_to != crane.id]
        # a job about to start is treated like a started one: it finishes before the hold bites
        movable = [jid for jid in movable
                   if V.check_unassign(self.s, jid, start_margin_s=self.margin) is None]
        crane.held = True
        for jid in movable:
            try:
                self._unassign(self.s.jobs[jid], f"{crane.id} on hold")
            except Conflict:
                pass  # keeps it; it will run before the hold bites
        self.s.dirty.cranes.add(crane.id)
        return {"type": "HOLD_CRANE", "crane_id": crane.id}

    # ------------------------------------------------------------------ CLOSE_BAYS
    def _close(self, body: dict) -> dict:
        block, a, b = body["block"], int(body["from_bay"]), int(body["to_bay"])
        if block not in BLOCKS:
            raise Conflict(f"There is no block {block}.")
        if a > b:
            a, b = b, a
        if a < 1 or b > BAYS:
            raise Conflict(f"Bays must be between 1 and {BAYS}.")
        s = self.s
        to_move = []
        for c in s.cranes.values():
            if c.block != block or c.transfer_to:
                continue
            if a <= c.bay <= b:
                if c.status == "DOWN":
                    raise Conflict(f"Can't close {block} bays {a}-{b}: {c.id} is broken down "
                                   f"at bay {c.bay} and cannot leave.")
                started = [t for t in c.queue if t.started]
                if started:
                    raise Conflict(f"Can't close {block} bays {a}-{b}: {c.id} is working a "
                                   f"started move at bay {c.bay}.")
            for t in c.queue:
                where = t.to_bay or t.bay
                crosses = (c.pos < a and where > b) or (c.pos > b and where < a)
                inside = a <= t.bay <= b or (t.to_bay is not None and a <= t.to_bay <= b)
                if not (inside or crosses):
                    continue
                if t.started or t.kind == "RELOCATE":
                    raise Conflict(f"Can't close {block} bays {a}-{b}: {c.id} has a "
                                   f"{'started move' if t.started else 'queued relocation'} "
                                   f"at bay {t.bay}. Try again when it is done.")
                to_move.append(t.job_id)
        for jid in to_move:
            v = V.check_unassign(s, jid, start_margin_s=self.margin)
            if v:
                raise Conflict(f"Can't close {block} bays {a}-{b} yet: {v.detail}.")
        # a crane standing inside must have somewhere to go
        for c in s.block_cranes(block):
            if a <= c.bay <= b and not any(
                    1 <= tgt <= BAYS and check_bays(c.rail_view(), [tgt], s.rail(block), []) is None
                    for tgt in (a - 1, b + 1)):
                raise Conflict(f"Can't close {block} bays {a}-{b}: {c.id} stands at bay {c.bay} "
                               "and has no open bay to move out to.")
        s.closed[block].append((a, b))
        for jid in to_move:
            self._unassign(s.jobs[jid], f"bays {block}{a}-{b} closed")
        self._park_out(block, a, b)
        s.dirty.closed = True
        return {"type": "CLOSE_BAYS", "block": block, "from_bay": a, "to_bay": b}

    def _park_out(self, block: str, a: int, b: int) -> None:
        """Move idle cranes that stand in a closed range to the nearest open side."""
        s = self.s
        for c in s.block_cranes(block):
            if not (a <= c.bay <= b) or c.queue or not c.working:
                continue
            for target in sorted({a - 1, b + 1}, key=lambda x: abs(x - c.pos)):
                if 1 <= target <= BAYS:
                    # PARK is checked against the closure too; ignore it for the exit move
                    v = check_bays(c.rail_view(), [target], s.rail(block), [])
                    if v is None:
                        self.core.tracker.send({"type": "PARK", "crane_id": c.id, "bay": target})
                        break

    # ------------------------------------------------------------------ PRIORITISE
    def _prioritise(self, body: dict) -> dict:
        job = self._job(body["job_id"])
        s = self.s
        job.prioritised = True
        if job.unassigned:
            self.core.allocator.on_job(job.id, "OVERRIDE")
        if job.crane_id:
            crane = s.cranes[job.crane_id]
            ids = crane.unstarted_job_ids()
            if ids and ids[0] != job.id:
                order = [job.id] + [j for j in ids if j != job.id]
                v = V.check_reorder(s, crane.id, order, start_margin_s=self.margin,
                                    unacked=self.core.tracker.unacked_for(crane.id))
                if v and v.reason != "UNSETTLED":
                    job.prioritised = False
                    raise Conflict(f"Can't move {job.id} to the front of {crane.id} now: "
                                   f"{v.detail}. Try again in a few seconds.")
                if v is None:
                    self.core.tracker.send({"type": "REORDER", "crane_id": crane.id,
                                            "job_ids": order})
                # UNSETTLED: the periodic reorder pass puts it first once acks arrive
        s.dirty.jobs.add(job.id)
        return {"type": "PRIORITISE", "job_id": job.id}

    # ------------------------------------------------------------------ RELEASE
    def _release(self, body: dict) -> None:
        oid = int(body["override_id"])
        rec = self.active.pop(oid, None)
        if rec is None:
            raise Conflict(f"There is no active override {oid}.")
        s = self.s
        t = rec["type"]
        if t == "PIN_JOB":
            j = s.jobs.get(rec["job_id"])
            if j:
                j.pinned_to = None
        elif t == "HOLD_CRANE":
            c = s.cranes.get(rec["crane_id"])
            if c:
                c.held = False
                s.dirty.cranes.add(c.id)
        elif t == "CLOSE_BAYS":
            iv = (rec["from_bay"], rec["to_bay"])
            if iv in s.closed[rec["block"]]:
                s.closed[rec["block"]].remove(iv)
        elif t == "PRIORITISE":
            j = s.jobs.get(rec["job_id"])
            if j:
                j.prioritised = False
                s.dirty.jobs.add(j.id)
        self.core.allocator.retry_blocked("OVERRIDE")
        return None
