"""Cranes and their task queues (a mirror of the simulator's queue)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..rules.crossing import RailCrane, round_bay
from .yard import StackKey


@dataclass
class Task:
    kind: Literal["JOB", "RELOCATE"]
    bay: int  # where the crane must be for the next phase
    job_id: str | None = None
    container_id: str | None = None  # relocations
    to_key: StackKey | None = None  # relocation destination (reserved)
    to_bay: int | None = None  # relocation destination bay, committed until placed
    started: bool = False
    started_at: float | None = None  # sim time (JOB_STARTED) for jobs
    est_s: float = 0.0  # estimated service time once at the bay
    for_job: str | None = None  # dig-ahead relocation: the pickup it serves
    cmd_id: str | None = None
    ghost: bool = False  # UNASSIGN sent, not yet acked: still holds the rail, no longer ours


@dataclass
class Crane:
    id: str
    block: str
    pos: float
    status: Literal["UP", "DOWN"] = "UP"
    queue: list[Task] = field(default_factory=list)
    park_bay: int | None = None
    transfer_to: str | None = None  # set while in the transfer lane (or TRANSFER in flight)
    transfer_pending: bool = False  # TRANSFER sent, not yet acknowledged
    held: bool = False  # operator HOLD_CRANE
    moving: bool = False
    down_since: float | None = None
    est_up_at: float | None = None

    @property
    def bay(self) -> int:
        return round_bay(self.pos)

    @property
    def in_transfer(self) -> bool:
        return self.transfer_to is not None

    @property
    def working(self) -> bool:
        """Can take new commands."""
        return self.status == "UP" and not self.in_transfer

    def committed_bays(self) -> tuple[int, ...]:
        bays = [self.bay]
        for t in self.queue:
            bays.append(t.bay)
            if t.to_bay is not None:
                bays.append(t.to_bay)
        if self.park_bay is not None:
            bays.append(self.park_bay)
        return tuple(bays)

    def committed_range(self) -> tuple[int, int]:
        b = self.committed_bays()
        return min(b), max(b)

    def rail_view(self) -> RailCrane:
        return RailCrane(self.id, self.pos, self.committed_bays())

    def job_tasks(self) -> list[Task]:
        return [t for t in self.queue if t.kind == "JOB" and not t.ghost]

    def live_tasks(self) -> list[Task]:
        return [t for t in self.queue if not t.ghost]

    def unstarted_job_ids(self) -> list[str]:
        return [t.job_id for t in self.queue if t.kind == "JOB" and not t.started and not t.ghost]

    def find_job(self, job_id: str, ghosts: bool = True) -> Task | None:
        for t in self.queue:
            if t.kind == "JOB" and t.job_id == job_id and (ghosts or not t.ghost):
                return t
        return None

    def remove_job(self, job_id: str) -> Task | None:
        for i, t in enumerate(self.queue):
            if t.kind == "JOB" and t.job_id == job_id:
                return self.queue.pop(i)
        return None

    def remove_reloc(self, container_id: str) -> Task | None:
        for i, t in enumerate(self.queue):
            if t.kind == "RELOCATE" and t.container_id == container_id:
                return self.queue.pop(i)
        return None
