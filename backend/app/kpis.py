"""Live KPI estimates (the simulator's RUN_COMPLETE is the source of truth at the end)."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .model.state import State
from .rules.timing import RELOC_WEIGHT, REJECT_WEIGHT, TRUCK_SLA


def _pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(p * len(s)))], 2)


@dataclass
class Kpis:
    latencies_ms: deque = field(default_factory=lambda: deque(maxlen=10_000))
    relocations: int = 0
    auto_digs: int = 0
    our_relocations: int = 0
    rejections: int = 0
    reconnects: int = 0
    replan_ms: deque = field(default_factory=lambda: deque(maxlen=100))
    busy_s: dict = field(default_factory=dict)  # crane -> seconds we think it worked
    travel_bays: dict = field(default_factory=dict)

    def on_latency(self, ms: float) -> None:
        self.latencies_ms.append(ms)

    def on_container_moved(self, reason: str | None) -> None:
        self.relocations += 1
        if reason == "AUTO_DIG":
            self.auto_digs += 1
        else:
            self.our_relocations += 1

    def snapshot(self, state: State, seq_stats=None, tracker=None, extra: dict | None = None) -> dict:
        now = state.now
        t_late = v_late = 0.0
        trucks = late_trucks = 0
        turns = []
        open_jobs = 0
        projected = 0.0
        for j in state.jobs.values():
            if j.state == "CANCELLED":
                continue
            if j.state == "DONE":
                finish = j.done_at or now
            else:
                open_jobs += 1
                finish = now
                if j.eta is not None:
                    projected += max(0.0, j.eta - j.deadline) / 60 * j.weight
            if j.truck:
                turn = finish - j.ready_at
                if j.state == "DONE":
                    trucks += 1
                    turns.append(turn)
                    late_trucks += turn > TRUCK_SLA
                t_late += max(0.0, turn - TRUCK_SLA) / 60
            elif j.due_at is not None:
                v_late += max(0.0, finish - j.due_at) / 60
        lat = list(self.latencies_ms)
        span = max(1.0, now)
        util = {cid: round(100 * min(1.0, self.busy_s.get(cid, 0) / span), 1)
                for cid in sorted(state.cranes)}
        cost = t_late + 5 * v_late + RELOC_WEIGHT * self.relocations + REJECT_WEIGHT * self.rejections
        out = {
            "sim_time": now,
            "cost": round(cost, 1),
            "t_late_min": round(t_late, 1),
            "v_late_min": round(v_late, 1),
            "relocations": self.relocations,
            "auto_digs": self.auto_digs,
            "our_relocations": self.our_relocations,
            "rejections": self.rejections,
            "trucks_done": trucks,
            "trucks_in_sla_pct": round(100 * (1 - late_trucks / trucks), 1) if trucks else 100.0,
            "avg_truck_turn_min": round(sum(turns) / len(turns) / 60, 1) if turns else None,
            "utilisation_pct": round(sum(util.values()) / max(1, len(util)), 1),
            "utilisation_by_crane": util,
            "open_jobs": open_jobs,
            "projected_late_points": round(projected, 1),
            "latency_ms": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95),
                           "p99": _pct(lat, 0.99), "max": round(max(lat), 2) if lat else None,
                           "samples": len(lat)},
            "replan_ms_max": round(max(self.replan_ms), 2) if self.replan_ms else None,
            "ops": {"reconnects": self.reconnects, "anomalies": state.anomalies,
                    "blocked_jobs": sum(1 for j in state.jobs.values() if j.state == "BLOCKED")},
        }
        if seq_stats is not None:
            out["ops"].update(duplicates_dropped=seq_stats.duplicates_dropped,
                              reordered=seq_stats.reordered,
                              early_plans=seq_stats.early_job_requests)
        if tracker is not None:
            out["ops"].update(commands_accepted=tracker.accepted,
                              commands_unanswered=len(tracker.outstanding))
        if state.results:
            out["final"] = state.results
        if extra:
            out.update(extra)
        return out
