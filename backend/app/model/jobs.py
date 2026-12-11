"""Jobs and their lifecycle."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..rules.timing import INBOUND_TYPES, TRUCK_TYPES, deadline, weight
from .yard import StackKey

JobState = Literal["PENDING", "ASSIGNED", "STARTED", "DONE", "CANCELLED", "BLOCKED"]
OPEN_STATES = ("PENDING", "BLOCKED", "ASSIGNED", "STARTED")


@dataclass
class Job:
    id: str
    type: str
    container_id: str
    reefer: bool
    ready_at: float
    due_at: float | None
    block_hint: str | None
    departs_at: float | None
    state: JobState = "PENDING"
    crane_id: str | None = None
    slot: StackKey | None = None  # reserved destination for inbound jobs
    pinned_to: str | None = None
    prioritised: bool = False
    blocked_reason: str | None = None
    done_at: float | None = None
    recv_ns: int | None = None  # wall clock when the JOB_REQUEST reached us
    first_cmd_ns: int | None = None  # wall clock of the first command naming it
    eta: float | None = None  # our latest estimate of completion (sim s)

    @property
    def inbound(self) -> bool:
        return self.type in INBOUND_TYPES

    @property
    def truck(self) -> bool:
        return self.type in TRUCK_TYPES

    @property
    def deadline(self) -> float:
        return deadline(self.type, self.ready_at, self.due_at)

    @property
    def weight(self) -> int:
        return weight(self.type)

    @property
    def open(self) -> bool:
        return self.state in OPEN_STATES

    @property
    def unassigned(self) -> bool:
        return self.state in ("PENDING", "BLOCKED")
