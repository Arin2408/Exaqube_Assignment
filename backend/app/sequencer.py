"""Turns the at-least-once, slightly shuffled event stream into an exactly-once, in-order one.

* `seq <= last_applied` or already buffered -> duplicate, dropped.
* Events are released only as a contiguous run starting at `last_applied + 1`.
* A JOB_REQUEST stuck behind a gap is handed out *early* (once), so it can be planned
  within the latency budget; when its turn comes the in-order apply is a no-op.
  This is safe because a new job only adds information (see model/state.py).
* `gap_age_s()` tells the core how long the next seq has been missing, so it can force
  a resume if an event was truly lost.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class SeqStats:
    duplicates_dropped: int = 0
    reordered: int = 0  # events that arrived ahead of a gap
    early_job_requests: int = 0
    max_buffer: int = 0


@dataclass
class Sequencer:
    last_applied: int = -1  # -1 until a snapshot (or a resume point) is known
    pending: dict[int, dict] = field(default_factory=dict)
    early_seen: set[str] = field(default_factory=set)  # job ids already handed out early
    stats: SeqStats = field(default_factory=SeqStats)
    _gap_since: float | None = None
    _gap_seq: int | None = None  # the seq we are waiting for
    clock: callable = time.monotonic  # injectable for tests

    @property
    def ready(self) -> bool:
        return self.last_applied >= 0

    def on_snapshot(self, as_of_seq: int) -> None:
        self.last_applied = as_of_seq
        self.pending = {s: e for s, e in self.pending.items() if s > as_of_seq}
        self._update_gap()

    def on_event(self, ev: dict) -> tuple[list[dict], list[dict]]:
        """Returns (in_order_events_now_ready, early_job_requests)."""
        seq = ev.get("seq")
        if not isinstance(seq, int):
            return [], []
        if seq <= self.last_applied or seq in self.pending:
            self.stats.duplicates_dropped += 1
            return [], []
        self.pending[seq] = ev
        self.stats.max_buffer = max(self.stats.max_buffer, len(self.pending))
        if not self.ready:
            return [], []  # waiting for the snapshot
        ready: list[dict] = []
        while self.last_applied + 1 in self.pending:
            self.last_applied += 1
            ready.append(self.pending.pop(self.last_applied))
        early: list[dict] = []
        if self.pending:
            self.stats.reordered += 1 if seq > self.last_applied + 1 else 0
            if ev.get("type") == "JOB_REQUEST" and seq in self.pending:
                jid = ev.get("job_id")
                if jid not in self.early_seen:
                    self.early_seen.add(jid)
                    self.stats.early_job_requests += 1
                    early.append(ev)
        self._update_gap()
        return ready, early

    def drain(self) -> list[dict]:
        """Release whatever is now contiguous (e.g. events that arrived before the snapshot)."""
        ready: list[dict] = []
        while self.ready and self.last_applied + 1 in self.pending:
            self.last_applied += 1
            ready.append(self.pending.pop(self.last_applied))
        self._update_gap()
        return ready

    def _update_gap(self) -> None:
        if self.pending:
            missing = self.last_applied + 1
            if self._gap_seq != missing:
                self._gap_seq, self._gap_since = missing, self.clock()
        else:
            self._gap_seq, self._gap_since = None, None

    def gap_age_s(self) -> float:
        return 0.0 if self._gap_since is None else self.clock() - self._gap_since

    def has_gap(self) -> bool:
        return bool(self.pending)
