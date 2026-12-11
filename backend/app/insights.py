"""Console insights: plain-English activity feed, score history, stack details, a dry-run
preview of PIN_JOB, and the end-of-run report.

Everything here only *reads* the model (the pin preview changes it for a moment and puts
it back before returning, inside one synchronous call, so nothing can observe it).
"""
from __future__ import annotations

import glob
import json
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING

from .allocator.scoring import NewItem, queue_schedule
from .rules.timing import RELOC_WEIGHT, REJECT_WEIGHT, ROWS

if TYPE_CHECKING:
    from .core import Core

HISTORY_EVERY_S = 300  # sim seconds between score samples
FEED_KEEP = 300
# decisions worth a feed line (RETRY runs every 5 s for waiting jobs: only report changes)
ASSIGN_TRIGGERS = {"JOB_REQUEST", "CRANE_DOWN", "REJECTED", "JOB_FAILED", "OVERRIDE",
                   "UNASSIGNED", "RECONNECT", "SNAPSHOT", "CRANE_UP", "RETRY", "JOB_DONE",
                   "JOB_CANCELLED"}


def _runner_up(d: dict) -> dict | None:
    ch = d.get("chosen") or {}
    for c in d.get("candidates", []):
        if (c["crane"], c.get("slot"), c["position"]) != (ch.get("crane"), ch.get("slot"), ch.get("position")):
            return c
    return None


def _main_reason(chosen: dict, runner: dict | None) -> str | None:
    """The score term where the chosen option beat the runner-up by most."""
    if not runner:
        return "only"
    gains = {t: runner["breakdown"].get(t, 0) - chosen["breakdown"].get(t, 0)
             for t in set(runner["breakdown"]) | set(chosen["breakdown"])}
    t, g = max(gains.items(), key=lambda kv: kv[1], default=(None, 0))
    return t if g > 0.05 else None


class Insights:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self.feed: deque = deque(maxlen=FEED_KEEP)
        self.pending: list[dict] = []
        self.seq = 0
        self.history: list[dict] = []
        self.last_sample = -1e9
        self.waiting_announced: set[str] = set()
        self.close_calls: list[dict] = []  # smallest winning margins
        self.costly: list[dict] = []  # most expensive choices
        self.jobs_done: dict[str, int] = {}
        self.late_done: dict[str, int] = {}
        self.decisions = 0

    # ------------------------------------------------------------------ feed
    def add(self, kind: str, **data) -> None:
        self.seq += 1
        item = {"id": self.seq, "t": self.core.state.now, "kind": kind, **data}
        self.feed.append(item)
        self.pending.append(item)

    def drain(self) -> list[dict]:
        out, self.pending = self.pending, []
        return out

    def recent(self, n: int = 80) -> list[dict]:
        return list(self.feed)[-n:]

    # ------------------------------------------------------------------ hooks
    def on_decision(self, d: dict) -> None:
        trig = d.get("trigger_type")
        jid = d.get("job_id")
        chosen = d.get("chosen") or {}
        if trig == "REBALANCE":
            ch = chosen
            self.add("handover", jobs=ch.get("jobs", []), from_crane=ch.get("unassign_from"),
                     to_crane=ch.get("for"))
            return
        if not jid or trig not in ASSIGN_TRIGGERS:
            return
        job = self.core.state.jobs.get(jid)
        jtype = job.type if job else None
        if "blocked" in chosen:
            if jid not in self.waiting_announced:
                self.waiting_announced.add(jid)
                self.add("waiting", job=jid, type=jtype, reason=chosen["blocked"])
            return
        self.decisions += 1
        was_waiting = jid in self.waiting_announced
        self.waiting_announced.discard(jid)
        if trig == "RETRY" and not was_waiting:
            return
        runner = _runner_up(d)
        self.add("assign", job=jid, type=jtype, crane=chosen["crane"], slot=chosen.get("slot"),
                 cost=chosen["cost"], reason=_main_reason(chosen, runner),
                 vs=runner["crane"] if runner else None, trigger=trig,
                 digahead=len(chosen.get("digahead") or []))
        # remember the interesting ones for the report
        rec = {"decision_id": d["decision_id"], "job_id": jid, "type": jtype, "t": d["sim_time"],
               "crane": chosen["crane"], "cost": chosen["cost"],
               "runner": runner["crane"] if runner else None,
               "runner_cost": runner["cost"] if runner else None,
               "reason": _main_reason(chosen, runner), "options": len(d.get("candidates", []))}
        if runner is not None:
            rec["margin"] = round(runner["cost"] - chosen["cost"], 2)
            self.close_calls.append(rec)
            self.close_calls.sort(key=lambda r: r["margin"])
            del self.close_calls[5:]
        self.costly.append(rec)
        self.costly.sort(key=lambda r: -r["cost"])
        del self.costly[5:]

    def on_event(self, ev: dict) -> None:
        s = self.core.state
        t = ev.get("type")
        if t == "JOB_DONE":
            j = s.jobs.get(ev["job_id"])
            crane = ev.get("crane_id")
            if crane:
                self.jobs_done[crane] = self.jobs_done.get(crane, 0) + 1
            late_min = 0.0
            if j is not None:
                late_min = max(0.0, (j.done_at or s.now) - j.deadline) / 60
                if late_min > 0 and crane:
                    self.late_done[crane] = self.late_done.get(crane, 0) + 1
            self.add("done", job=ev["job_id"], type=j.type if j else None, crane=crane,
                     late_min=round(late_min, 1))
        elif t == "CONTAINER_MOVED":
            from .model.state import slot_key
            self.add("shuffle", container=ev["container_id"],
                     slot=list(slot_key(ev["slot"])) if ev.get("slot") else None,
                     reason=ev.get("reason"))
        elif t == "JOB_CANCELLED":
            self.add("cancelled", job=ev["job_id"])
        elif t == "CRANE_UP":
            self.add("crane_up", crane=ev["crane_id"])
        elif t == "RUN_COMPLETE":
            self.sample(force=True)
            res = ev.get("results") or {}
            self.add("complete", cost=res.get("cost"))

    def on_crane_down(self, alert: dict) -> None:
        self.add("crane_down", crane=alert["crane"], block=alert["block"], bay=alert["bay"],
                 jobs=len(alert["jobs_at_risk"]), replan_ms=alert["replan_ms"])

    def on_override(self, body: dict, status: int, payload: dict) -> None:
        self.add("override", what=body.get("type"), job=body.get("job_id"),
                 crane=body.get("crane_id"), block=body.get("block"),
                 from_bay=body.get("from_bay"), to_bay=body.get("to_bay"),
                 ok=status == 200, reason=payload.get("reason"))

    def sample(self, force: bool = False) -> None:
        s = self.core.state
        if not force and s.now - self.last_sample < HISTORY_EVERY_S:
            return
        self.last_sample = s.now
        k = self.core.kpis.snapshot(s)
        self.history.append({
            "t": s.now, "cost": k["cost"], "t_late": k["t_late_min"], "v_late": k["v_late_min"],
            "reloc": k["relocations"], "rejected": k["rejections"], "open": k["open_jobs"],
            "queues": {c.id: len(c.job_tasks()) for c in s.cranes.values()},
        })


# ====================================================================== baseline
def load_baseline(scenario: str, seed: int, results_dir: str) -> dict | None:
    """The shipped baseline's scored result for the same scenario and seed, if we ran it."""
    roots = [Path(results_dir), Path(__file__).resolve().parents[2] / "results"]
    for root in roots:
        for f in sorted(glob.glob(str(root / scenario / "baseline" / f"{scenario}-seed*.json")),
                        reverse=True):
            try:
                r = json.loads(Path(f).read_text())
            except (OSError, ValueError):
                continue
            if r.get("seed") == seed:
                return {"cost": r["cost"], "components": r["components"], "seed": seed,
                        "trucks_within_sla_pct": r.get("trucks_within_sla_pct"),
                        "avg_truck_turn_min": r.get("avg_truck_turn_min"),
                        "jobs_done": r.get("jobs_done"), "jobs_total": r.get("jobs_total"),
                        "decision_latency_ms": r.get("decision_latency_ms")}
    return None


# ====================================================================== stack details
def bay_detail(core: "Core", block: str, bay: int) -> dict:
    s = core.state
    rows = []
    for row in range(1, ROWS + 1):
        st = s.yard.stacks.get((block, bay, row))
        if st is None:
            continue
        boxes = []
        for i, cid in enumerate(st.boxes):
            c = s.yard.containers.get(cid)
            dep = c.departs_at if c else None
            above = st.boxes[i + 1:]
            # it will need a shuffle if something above it leaves after it does
            buried_by = [a for a in above
                         if (s.yard.containers[a].departs_at if a in s.yard.containers else 0) > (dep or 0)]
            boxes.append({"id": cid, "tier": i + 1, "reefer": bool(c and c.reefer),
                          "departs_at": dep if dep and dep < 1e8 else None,
                          "buried_by": len(buried_by)})
        work = None
        for j in s.jobs.values():
            if j.open and not j.inbound and j.container_id in st.boxes:
                work = {"job": j.id, "type": j.type, "crane": j.crane_id}
        rows.append({"row": row, "boxes": boxes,
                     "incoming": [{"owner": r.owner, "departs_at": r.departs_at if r.departs_at < 1e8 else None}
                                  for r in st.reserved],
                     "work": work})
    return {"block": block, "bay": bay, "now": s.now, "reefer_power": bay <= 8,
            "closed": s.is_closed(block, bay), "rows": rows}


# ====================================================================== pin preview
def preview_pin(core: "Core", job_id: str, crane_id: str) -> dict:
    """What would happen if the operator pinned this job to this crane? No side effects."""
    from .overrides import Conflict
    s = core.state
    ov = core.overrides
    try:
        job = ov._job(job_id)
        crane = ov._crane(crane_id)
        ov._pin_check(job, crane)
    except Conflict as e:
        return {"ok": False, "reason": str(e)}
    if job.crane_id == crane.id:
        return {"ok": True, "same": True, "crane": crane.id}

    # take the job off its current crane for a moment, ask the allocator, put it back
    old = s.cranes.get(job.crane_id or "")
    removed = []
    if old is not None:
        for i, t in enumerate(old.queue):
            if t.job_id == job.id:
                removed.append((i, t))
        for i, t in reversed(removed):
            old.queue.pop(i)
    prev_pin = job.pinned_to
    job.pinned_to = crane.id
    try:
        options, excluded, _ = core.allocator._options(job)
        best = next((o for o in options if o.crane_id == crane.id), None)
        before = {it.job_id: f for it, f in queue_schedule(s, crane) if it.job_id}
        newly_late = []
        if best is not None:
            bay = best.slot[1] if best.slot else s.job_bay(job)[1]
            item = NewItem(job.id, bay, 0)

            def sched():
                return (queue_schedule(s, crane, extra=item) if best.position is None else
                        queue_schedule(s, crane, order=[j for j in best.order if j != job.id],
                                       extra=item, extra_at=best.position))
            # the option knows when the job would finish; back out how long it takes
            f0 = next(f for it, f in sched() if it is item)
            item.est_s = max(0.0, best.eta - f0)
            after_sched = sched()
            for it, f in after_sched:
                j = s.jobs.get(it.job_id) if it.job_id else None
                if j and j.id != job.id and f > j.deadline >= before.get(j.id, 0):
                    newly_late.append({"job": j.id, "type": j.type,
                                       "late_min": round((f - j.deadline) / 60, 1)})
    finally:
        job.pinned_to = prev_pin
        for i, t in removed:
            old.queue.insert(i, t)
    if best is None:
        reasons = [e["reason"] for e in excluded if crane.id in e["option"]] or \
                  [e["reason"] for e in excluded]
        return {"ok": False, "reason": reasons[0] if reasons else f"{crane.id} has no valid option"}
    cur_eta = job.eta
    late_min = max(0.0, best.eta - job.deadline) / 60
    return {"ok": True, "crane": crane.id, "eta": round(best.eta),
            "eta_change_min": round((best.eta - cur_eta) / 60, 1) if cur_eta else None,
            "late_min": round(late_min, 1), "points": round(best.cost, 1),
            "lateness_points": round(best.breakdown.get("lateness", 0), 1),
            "slot": list(best.slot) if best.slot else None,
            "position": "append" if best.position is None else best.position + 1,
            "newly_late": newly_late[:5],
            "from_crane": job.crane_id}


# ====================================================================== report
def report(core: "Core", baseline: dict | None) -> dict:
    s = core.state
    ins = core.insights
    k = core.kpi_snapshot()
    final = s.results or None
    late_jobs = []
    for j in s.jobs.values():
        if j.state == "CANCELLED":
            continue
        finish = j.done_at if j.done_at is not None else (s.now if j.open else None)
        if finish is None:
            continue
        late = (finish - j.deadline) / 60
        if late > 0.05:
            late_jobs.append({"job": j.id, "type": j.type, "late_min": round(late, 1),
                              "points": round(late * j.weight, 1), "crane": j.crane_id,
                              "done": j.state == "DONE"})
    late_jobs.sort(key=lambda r: -r["points"])
    util = (final or {}).get("crane_utilisation_pct") or k["utilisation_by_crane"]
    travel = (final or {}).get("crane_travel_bays") or {}
    cranes = [{"id": cid, "jobs_done": ins.jobs_done.get(cid, 0), "late": ins.late_done.get(cid, 0),
               "busy_pct": util.get(cid), "travel_bays": travel.get(cid)}
              for cid in sorted(s.cranes)]
    comp = (final or {}).get("components") or {
        "truck_minutes_late": k["t_late_min"], "vessel_minutes_late": k["v_late_min"],
        "relocations": k["relocations"], "rejected_commands": k["rejections"]}
    hist = list(ins.history)
    if not hist or hist[-1]["t"] < s.now:
        hist.append({"t": s.now, "cost": (final or k)["cost"]})
    return {
        "scenario": core.settings.scenario, "seed": core.settings.seed, "complete": core.complete,
        "sim_time": s.now, "cost": (final or k)["cost"], "final": final is not None,
        "components": comp,
        "points": {"trucks": round(comp["truck_minutes_late"], 1),
                   "ships": round(5 * comp["vessel_minutes_late"], 1),
                   "shuffles": RELOC_WEIGHT * comp["relocations"],
                   "rejected": REJECT_WEIGHT * comp["rejected_commands"]},
        "trucks_in_sla_pct": (final or {}).get("trucks_within_sla_pct", k["trucks_in_sla_pct"]),
        "avg_truck_turn_min": (final or {}).get("avg_truck_turn_min", k["avg_truck_turn_min"]),
        "jobs_done": (final or {}).get("jobs_done", sum(1 for j in s.jobs.values() if j.state == "DONE")),
        "jobs_total": (final or {}).get("jobs_total", sum(1 for j in s.jobs.values() if j.state != "CANCELLED")),
        "latency_ms": k["latency_ms"], "auto_digs": k["auto_digs"], "our_relocations": k["our_relocations"],
        "decisions": ins.decisions, "reconnects": k["ops"]["reconnects"],
        "history": hist, "baseline": baseline, "cranes": cranes,
        "breakdowns": [{"crane": a["crane"], "block": a["block"], "bay": a["bay"], "t": a["sim_time"],
                        "jobs": len(a["jobs_at_risk"]), "replan_ms": a["replan_ms"],
                        "moved": sum(1 for r in a["jobs_at_risk"] if r["new_crane"]),
                        "active": a["active"]} for a in core.alerts],
        "close_calls": ins.close_calls, "costly": ins.costly, "late_jobs": late_jobs[:8],
        "late_jobs_total": len(late_jobs),
    }
