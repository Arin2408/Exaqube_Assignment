"""CommandTracker: ids, optimistic apply, undo on rejection, resend after reconnect.

Every command is applied to our model the moment it is sent, so the very next decision
(possibly in the same millisecond) already sees the crane's longer queue, the reserved
slot, the new park bay. If the simulator rejects it, the undo restores exactly what the
command changed.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from .model.cranes import Task
from .model.state import State
from .rules.timing import relocate_s

log = logging.getLogger("commands")


@dataclass
class Outstanding:
    cmd: dict
    decision_id: int | None
    sent_ns: int | None = None  # None while still in the outbox
    crane_id: str | None = None
    job_id: str | None = None


@dataclass
class CommandTracker:
    state: State
    run_id: str
    send_fn: Callable[[dict], bool]  # returns False when not connected
    on_log: Callable[[str, dict], None] = lambda kind, row: None
    on_latency: Callable[[float], None] = lambda ms: None
    outstanding: dict[str, Outstanding] = field(default_factory=dict)
    accepted: int = 0
    rejected: int = 0
    rejections: list[dict] = field(default_factory=list)
    _n: int = 0
    clock_ns: Callable[[], int] = time.perf_counter_ns

    def new_id(self) -> str:
        self._n += 1
        return f"{self.run_id}-{self._n}"

    def unacked_for(self, crane_id: str) -> int:
        return sum(1 for o in self.outstanding.values() if o.crane_id == crane_id)

    # ------------------------------------------------------------------ send
    def send(self, cmd: dict, decision_id: int | None = None) -> str:
        """Apply `cmd` optimistically and send it (or queue it while disconnected).
        The caller has already validated it."""
        cmd.setdefault("cmd_id", self.new_id())
        self._apply(cmd)
        crane_id = cmd.get("crane_id")
        job_id = cmd.get("job_id")
        if cmd["type"] == "UNASSIGN":
            crane_id = cmd.get("_from_crane")
        o = Outstanding(cmd, decision_id, crane_id=crane_id, job_id=job_id)
        self.outstanding[cmd["cmd_id"]] = o
        self._transmit(o)
        return cmd["cmd_id"]

    def _transmit(self, o: Outstanding) -> None:
        wire = {k: v for k, v in o.cmd.items() if not k.startswith("_")}
        now = self.clock_ns()
        if self.send_fn(wire):
            o.sent_ns = now
            self._latency(o.cmd, now)
            self.on_log("command", {"cmd_id": o.cmd["cmd_id"], "decision_id": o.decision_id,
                                    "payload": wire, "sent_ns": now})

    def _latency(self, cmd: dict, now_ns: int) -> None:
        """Decision latency: JOB_REQUEST received -> first command naming that job sent."""
        for jid in [cmd.get("job_id"), *(cmd.get("job_ids") or [])]:
            j = self.state.jobs.get(jid) if jid else None
            if j and j.first_cmd_ns is None and j.recv_ns is not None:
                j.first_cmd_ns = now_ns
                self.on_latency((now_ns - j.recv_ns) / 1e6)

    def flush_outbox(self) -> None:
        for o in list(self.outstanding.values()):
            if o.sent_ns is None:
                self._transmit(o)

    # ------------------------------------------------------------------ answers
    def on_accepted(self, ev: dict) -> None:
        o = self.outstanding.pop(ev.get("cmd_id"), None)
        if o is None:
            return  # a duplicate answer, or not ours
        self.accepted += 1
        s = self.state
        t = o.cmd["type"]
        if t == "UNASSIGN":  # the ghost can go now
            if o.cmd.get("_slot"):
                s.yard.release(o.cmd["_slot"], "G:" + o.cmd["job_id"])
                s.dirty.stacks.add(o.cmd["_slot"])
            c = s.cranes.get(o.crane_id or "")
            if c:
                for task in list(c.queue):
                    if task.ghost and task.job_id == o.job_id:
                        c.queue.remove(task)
                s.dirty.cranes.add(c.id)
        elif t == "TRANSFER":
            c = s.cranes.get(o.cmd["crane_id"])
            if c and c.transfer_pending:
                c.transfer_pending = False  # now in the lane: off the old rail
                s.dirty.cranes.add(c.id)
        self.on_log("result", {"cmd_id": ev["cmd_id"], "result": "ACCEPTED", "reason": None})

    def on_rejected(self, ev: dict) -> dict | None:
        """Undo the command. Returns the command so the allocator can replan its job."""
        if ev.get("duplicate"):
            return None
        o = self.outstanding.pop(ev.get("cmd_id"), None)
        self.rejected += 1
        self.rejections.append({"cmd_id": ev.get("cmd_id"), "reason": ev.get("reason"),
                                "command": ev.get("command"), "sim_time": ev.get("sim_time")})
        log.error("REJECTED %s: %s (%s)", ev.get("cmd_id"), ev.get("reason"), o.cmd if o else "?")
        self.on_log("result", {"cmd_id": ev.get("cmd_id"), "result": "REJECTED",
                               "reason": ev.get("reason")})
        if o is None:
            return None
        self._undo(o.cmd)
        return o.cmd

    def unsent_or_unanswered(self) -> list[Outstanding]:
        return list(self.outstanding.values())

    def drop(self, cmd_id: str) -> None:
        """Forget a command the simulator never received, and undo it."""
        o = self.outstanding.pop(cmd_id, None)
        if o:
            self._undo(o.cmd)

    # ------------------------------------------------------------------ model effects
    def _apply(self, cmd: dict) -> None:
        s = self.state
        t = cmd["type"]
        if t == "ASSIGN":
            job = s.jobs[cmd["job_id"]]
            crane = s.cranes[cmd["crane_id"]]
            if job.inbound:
                key = (cmd["slot"]["block"], cmd["slot"]["bay"], cmd["slot"]["row"])
                job.slot = key
                s.yard.reserve(key, job.id, job.departs_at or 1e9)
                s.dirty.stacks.add(key)
                bay = key[1]
            else:
                bay = s.yard.containers[job.container_id].key[1]
            task = Task("JOB", bay, job_id=job.id, cmd_id=cmd["cmd_id"])
            task.est_s = s.task_estimate(task)
            crane.queue.append(task)
            crane.park_bay = None
            job.state, job.crane_id, job.blocked_reason = "ASSIGNED", crane.id, None
            s.dirty.cranes.add(crane.id)
            s.dirty.jobs.add(job.id)
        elif t == "RELOCATE":
            crane = s.cranes[cmd["crane_id"]]
            box = s.yard.containers[cmd["container_id"]]
            to = (cmd["to_slot"]["block"], cmd["to_slot"]["bay"], cmd["to_slot"]["row"])
            s.yard.reserve(to, "R:" + box.id, box.departs_at)
            crane.queue.append(Task("RELOCATE", box.key[1], container_id=box.id, to_key=to,
                                    to_bay=to[1], est_s=relocate_s(box.key[1], to[1]),
                                    for_job=cmd.get("_for_job"), cmd_id=cmd["cmd_id"]))
            crane.park_bay = None
            s.dirty.cranes.add(crane.id)
            s.dirty.stacks.add(to)
        elif t == "REORDER":
            crane = s.cranes[cmd["crane_id"]]
            cmd["_prev"] = [x.job_id for x in crane.queue if x.kind == "JOB" and not x.started]
            self._reorder(crane, cmd["job_ids"])
            s.dirty.cranes.add(crane.id)
        elif t == "UNASSIGN":
            job = s.jobs[cmd["job_id"]]
            crane = s.cranes[job.crane_id]
            cmd["_from_crane"] = crane.id
            task = crane.find_job(job.id, ghosts=False)
            task.ghost = True  # keeps holding the rail until the simulator agrees
            if job.slot:
                cmd["_slot"] = job.slot
                s.yard.release(job.slot, job.id)
                # keep the height reserved under a ghost owner until acked
                s.yard.reserve(job.slot, "G:" + job.id, job.departs_at or 1e9)
            job.state, job.crane_id, job.slot = "PENDING", None, None
            s.dirty.cranes.add(crane.id)
            s.dirty.jobs.add(job.id)
        elif t == "PARK":
            crane = s.cranes[cmd["crane_id"]]
            crane.park_bay = cmd["bay"]
            s.dirty.cranes.add(crane.id)
        elif t == "TRANSFER":
            crane = s.cranes[cmd["crane_id"]]
            crane.transfer_to, crane.transfer_pending = cmd["to_block"], True
            crane.park_bay = None
            s.dirty.cranes.add(crane.id)

    @staticmethod
    def _reorder(crane, job_ids: list[str]) -> None:
        """Exactly what the simulator does: started + relocations + jobs in the new order."""
        started = [x for x in crane.queue if x.started]
        relocs = [x for x in crane.queue if not x.started and x.kind == "RELOCATE"]
        ghosts = [x for x in crane.queue if x.ghost and not x.started]
        by_id = {x.job_id: x for x in crane.queue
                 if x.kind == "JOB" and not x.started and not x.ghost}
        crane.queue = started + relocs + [by_id[i] for i in job_ids if i in by_id] + ghosts

    def _undo(self, cmd: dict) -> None:
        s = self.state
        t = cmd["type"]
        if t == "ASSIGN":
            crane = s.cranes.get(cmd["crane_id"])
            job = s.jobs.get(cmd["job_id"])
            if crane:
                for x in list(crane.queue):
                    if x.cmd_id == cmd["cmd_id"]:
                        crane.queue.remove(x)
                s.dirty.cranes.add(crane.id)
            if job and job.crane_id == cmd["crane_id"] and job.state == "ASSIGNED":
                s._release_slot(job)
                job.state, job.crane_id = "PENDING", None
                s.dirty.jobs.add(job.id)
        elif t == "RELOCATE":
            crane = s.cranes.get(cmd["crane_id"])
            if crane:
                for x in list(crane.queue):
                    if x.cmd_id == cmd["cmd_id"]:
                        crane.queue.remove(x)
                        s.yard.release(x.to_key, "R:" + (x.container_id or ""))
                s.dirty.cranes.add(crane.id)
        elif t == "REORDER":
            crane = s.cranes.get(cmd["crane_id"])
            if crane and cmd.get("_prev") is not None:
                keep = [j for j in cmd["_prev"] if j in crane.unstarted_job_ids()]
                rest = [j for j in crane.unstarted_job_ids() if j not in keep]
                self._reorder(crane, keep + rest)
                s.dirty.cranes.add(crane.id)
        elif t == "UNASSIGN":
            crane = s.cranes.get(cmd.get("_from_crane", ""))
            job = s.jobs.get(cmd["job_id"])
            if cmd.get("_slot"):
                s.yard.release(cmd["_slot"], "G:" + cmd["job_id"])
            if crane:
                for x in crane.queue:
                    if x.ghost and x.job_id == cmd["job_id"]:
                        x.ghost = False
                        if job and job.unassigned:  # still ours in the simulator
                            job.state, job.crane_id = "ASSIGNED", crane.id
                            if cmd.get("_slot"):
                                job.slot = cmd["_slot"]
                                s.yard.reserve(job.slot, job.id, job.departs_at or 1e9)
                s.dirty.cranes.add(crane.id)
        elif t == "PARK":
            crane = s.cranes.get(cmd["crane_id"])
            if crane and crane.park_bay == cmd["bay"]:
                crane.park_bay = None
        elif t == "TRANSFER":
            crane = s.cranes.get(cmd["crane_id"])
            if crane and crane.transfer_pending:
                crane.transfer_to, crane.transfer_pending = None, False
                s.dirty.cranes.add(crane.id)
