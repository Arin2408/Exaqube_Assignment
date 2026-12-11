"""Core: the single writer.

Everything that changes the model runs here, synchronously, on the one asyncio loop:
simulator frames, operator overrides and timers all call into `Core` methods that never
`await`. asyncio cannot interleave two of them, so there are no locks and no races.

Every input is written to the decision log in processing order, which is what makes a
run replayable (replay.py feeds the same inputs to a fresh Core).
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Callable

from .allocator.allocator import Allocator
from .commands import CommandTracker
from .config import Settings
from .decision_log import DecisionLog
from .insights import Insights
from .kpis import Kpis
from .model.state import State
from .overrides import Overrides
from .sequencer import Sequencer

log = logging.getLogger("core")


class Core:
    def __init__(self, settings: Settings, run_id: str, send_fn: Callable[[dict], bool],
                 dlog: DecisionLog | None = None, clock_ns: Callable[[], int] = time.perf_counter_ns,
                 wall: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.run_id = run_id
        self.clock_ns = clock_ns
        self.wall = wall
        self.state = State()
        self.seq = Sequencer(clock=wall)
        self.kpis = Kpis()
        self.dlog = dlog or DecisionLog(":memory:", run_id, enabled=False)
        self.recent_decisions: dict[str, deque] = {}
        self.tracker = CommandTracker(self.state, run_id, send_fn,
                                      on_log=self._log_command, on_latency=self.kpis.on_latency,
                                      clock_ns=clock_ns)
        self.allocator = Allocator(self.state, self.tracker,
                                   start_margin_s=settings.start_margin_wall_s * settings.speed,
                                   log_decision=self._log_decision)
        self.overrides = Overrides(self)
        self.alerts: list[dict] = []
        self.alert_seq = 0
        self.connected = False
        self.disconnected_at: int | None = None  # input idx of the last reconnect
        self.reconnect_marker_ns: int | None = None
        self.last_periodic = -1.0
        self.last_reorder = -1.0
        self.listeners: list[Callable[[dict], None]] = []  # live push of one-off messages
        self.complete = False
        self.insights = Insights(self)

    # ================================================================ logging hooks
    def _log_decision(self, d: dict) -> None:
        self.dlog.decision(d)
        self.insights.on_decision(d)
        if d.get("job_id"):
            dq = self.recent_decisions.setdefault(d["job_id"], deque(maxlen=10))
            dq.append(d)

    def _log_command(self, kind: str, row: dict) -> None:
        if kind == "command":
            self.dlog.command(row)
        else:
            self.dlog.result(row)

    def broadcast(self, msg: dict) -> None:
        for fn in self.listeners:
            fn(msg)

    # ================================================================ simulator input
    def on_frame(self, ev: dict, recv_ns: int | None = None) -> None:
        """One message from the simulator socket (any order, maybe duplicated)."""
        recv_ns = recv_ns if recv_ns is not None else self.clock_ns()
        t = ev.get("type")
        if t == "YARD_SNAPSHOT":
            self.dlog.input("snapshot", ev, ev.get("as_of_seq"), recv_ns)
            self._on_snapshot(ev, recv_ns)
            return
        if t == "ERROR":
            log.error("simulator says: %s", ev)
            return
        ev["_recv_ns"] = recv_ns
        ready, early = self.seq.on_event(ev)
        for e in early:  # a JOB_REQUEST stuck behind a gap: plan it now
            self.dlog.input("early", e, e.get("seq"), recv_ns)
            job = self.state.add_job_request(e, e.get("_recv_ns"))
            if job:
                self.allocator.trigger_seq = e.get("seq")
                self.allocator.on_job(job.id, "JOB_REQUEST")
        for e in ready:
            self.dlog.input("event", e, e.get("seq"), e.get("_recv_ns"))
            self.apply(e)

    def _on_snapshot(self, snap: dict, recv_ns: int) -> None:
        self.state.load_snapshot(snap)
        self.seq.on_snapshot(int(snap.get("as_of_seq", 0)))
        self.dlog.run_started(self.settings.scenario, snap.get("config", {}))
        for j in self.state.jobs.values():
            if j.unassigned:
                j.recv_ns = recv_ns
        # anything that arrived before the snapshot and is now in order
        for e in self.seq.drain():
            self.dlog.input("event", e, e.get("seq"), e.get("_recv_ns"))
            self.apply(e)
        self.allocator.retry_blocked("SNAPSHOT")

    def apply(self, ev: dict) -> None:
        """One in-order simulator event."""
        s = self.state
        t = ev.get("type")
        if t == "JOB_REQUEST" and ev.get("job_id") in s.jobs:
            return  # already planned early
        if t == "JOB_REQUEST":
            job = s.add_job_request(ev, ev.get("_recv_ns"))
            if job:
                self.allocator.trigger_seq = ev.get("seq")
                self.allocator.on_job(job.id, "JOB_REQUEST")
            return
        self.allocator.trigger_seq = ev.get("seq")
        if t == "CMD_ACCEPTED":
            s.apply(ev)
            cmd_type = ev.get("command")
            self.tracker.on_accepted(ev)
            if cmd_type == "UNASSIGN":
                self.allocator.retry_blocked("UNASSIGNED")
            return
        if t == "CMD_REJECTED":
            s.apply(ev)
            if not ev.get("duplicate"):
                self.kpis.rejections += 1
            cmd = self.tracker.on_rejected(ev)
            if cmd and cmd.get("job_id"):
                self.allocator.on_job(cmd["job_id"], "REJECTED")
            return

        note = s.apply(ev) or {}
        self.insights.on_event(ev)
        if t == "CLOCK":
            self._on_clock()
        elif t == "CRANE_DOWN":
            self._on_crane_down(ev, note)
        elif t == "CRANE_UP":
            self._resolve_alerts(ev["crane_id"])
            self.allocator.retry_blocked("CRANE_UP")
        elif t in ("JOB_DONE", "JOB_CANCELLED"):
            if any(j.unassigned for j in s.jobs.values()):
                self.allocator.retry_blocked(t)
        elif t == "JOB_FAILED":
            if note.get("failed"):
                self.allocator.on_job(note["failed"], "JOB_FAILED")
        elif t == "CONTAINER_MOVED":
            self.kpis.on_container_moved(ev.get("reason"))
        elif t == "RUN_COMPLETE":
            self.complete = True
            self.dlog.run_results(ev.get("results") or {})
            self.broadcast({"type": "run_complete", "results": ev.get("results")})

    def _on_clock(self) -> None:
        s = self.state
        for c in s.cranes.values():
            if c.status == "UP" and (c.live_tasks() or c.transfer_to or c.moving):
                self.kpis.busy_s[c.id] = self.kpis.busy_s.get(c.id, 0) + 1
        if s.now - self.last_periodic >= self.settings.retry_interval_sim_s:
            self.last_periodic = s.now
            if any(j.unassigned for j in s.jobs.values()):
                self.allocator.retry_blocked("RETRY")
        if s.now - self.last_reorder >= self.settings.reorder_interval_sim_s:
            self.last_reorder = s.now
            self.allocator.rebalance_pass()
            self.allocator.reorder_pass()
        if int(s.now) % 5 == 0:
            s.dirty.kpis = True
        self.insights.sample()

    def _on_crane_down(self, ev: dict, note: dict) -> None:
        t0 = time.perf_counter()
        s = self.state
        returned = note.get("returned", [])
        returned.sort(key=lambda j: (s.jobs[j].weight * -1, s.jobs[j].deadline) if j in s.jobs else (0, 0))
        for jid in returned:
            self.allocator.on_job(jid, "CRANE_DOWN")
        ms = (time.perf_counter() - t0) * 1000
        self.kpis.replan_ms.append(ms)
        crane = s.cranes[ev["crane_id"]]
        at_risk = []
        for jid in returned:
            j = s.jobs.get(jid)
            if j:
                at_risk.append({"job_id": jid, "type": j.type, "state": j.state,
                                "new_crane": j.crane_id, "reason": j.blocked_reason,
                                "late_by_s": round(max(0.0, (j.eta or s.now) - j.deadline), 0)})
        self.alert_seq += 1
        alert = {"id": f"a{self.alert_seq}", "kind": "CRANE_DOWN", "crane": crane.id,
                 "block": crane.block, "bay": crane.bay, "sim_time": s.now,
                 "est_up_at": ev.get("est_up_at"), "jobs_at_risk": at_risk,
                 "replan_ms": round(ms, 2), "active": True}
        self.alerts.append(alert)
        self.insights.on_crane_down(alert)
        self.broadcast({"type": "alert", "alert": alert})
        log.warning("CRANE_DOWN %s at %s-%s: %d jobs replanned in %.1f ms", crane.id,
                    crane.block, crane.bay, len(returned), ms)

    def _resolve_alerts(self, crane_id: str) -> None:
        for a in self.alerts:
            if a.get("crane") == crane_id and a.get("active"):
                a["active"] = False
                self.broadcast({"type": "alert", "alert": a})

    # ================================================================ replay
    def replay_input(self, kind: str, payload: dict) -> None:
        """Re-run one logged input exactly as it was processed live (no sequencer: the log
        is already in processing order)."""
        if kind == "snapshot":
            self._on_snapshot(payload, 0)
        elif kind == "early":
            job = self.state.add_job_request(payload, None)
            if job:
                self.allocator.trigger_seq = payload.get("seq")
                self.allocator.on_job(job.id, "JOB_REQUEST")
        elif kind == "event":
            self.seq.last_applied = max(self.seq.last_applied, payload.get("seq", 0))
            self.apply(payload)
        elif kind == "reconnected":
            self.kpis.reconnects += 1
            self.reconnect_marker_ns = payload["at_ns"]
        elif kind == "settle":
            self.reconnect_marker_ns = payload["marker"]
            self.settle_after_reconnect()
        elif kind == "override":
            self.overrides.apply(payload)

    # ================================================================ connection
    def on_connected(self, resumed: bool) -> None:
        self.connected = True
        if resumed:
            self.kpis.reconnects += 1
            self.reconnect_marker_ns = self.clock_ns()
            self.dlog.input("reconnected", {"at_ns": self.reconnect_marker_ns})

    def on_disconnected(self) -> None:
        self.connected = False

    def settle_after_reconnect(self) -> None:
        """Called ~0.6 s after a resume: the replay has delivered the answer to every
        command the simulator received. Anything still unanswered never arrived, and the
        yard has moved on while we were away, so we undo it and plan again instead of
        resending something stale."""
        marker = self.reconnect_marker_ns
        if marker is None:
            return
        self.dlog.input("settle", {"marker": marker})
        self.reconnect_marker_ns = None
        jobs = set()
        for o in self.tracker.unsent_or_unanswered():
            if o.sent_ns is None or o.sent_ns < marker:
                self.tracker.drop(o.cmd["cmd_id"])
                if o.cmd.get("job_id"):
                    jobs.add(o.cmd["job_id"])
        log.info("settled after reconnect: replanning %d job(s)", len(jobs))
        self.allocator.retry_blocked("RECONNECT")

    # ================================================================ console
    def apply_override(self, body: dict) -> tuple[int, dict]:
        idx = self.dlog.input("override", body)
        status, payload = self.overrides.apply(body)
        self.insights.on_override(body, status, payload)
        self.dlog.override(payload.get("override_id") or 0, idx, body, status,
                           payload.get("reason"), payload.get("plan_diff"))
        return status, payload

    def kpi_snapshot(self) -> dict:
        return self.kpis.snapshot(self.state, self.seq.stats, self.tracker,
                                  extra={"connected": self.connected, "complete": self.complete,
                                         "started": self.state.loaded,
                                         "last_seq": self.seq.last_applied})

    def baseline(self) -> dict | None:
        from .insights import load_baseline
        if not hasattr(self, "_baseline"):
            self._baseline = load_baseline(self.settings.scenario, self.settings.seed,
                                           self.settings.results_dir)
        return self._baseline

    def decisions_for(self, job_id: str) -> list[dict]:
        rows = self.dlog.decisions_for(job_id) if self.dlog.enabled else []
        if not rows and job_id in self.recent_decisions:
            rows = [{**d, "trigger": d["trigger_type"],
                     "latency_ms": round(d["latency_us"] / 1000, 3)}
                    for d in self.recent_decisions[job_id]]
        return rows
