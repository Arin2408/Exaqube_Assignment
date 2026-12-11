"""Containers and stacks."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..rules.timing import BAYS, BLOCKS, REEFER_MAX_BAY, ROWS, TIERS

StackKey = tuple[str, int, int]  # (block, bay, row)


@dataclass
class Container:
    id: str
    reefer: bool
    departs_at: float
    key: StackKey | None  # None once it has left the yard


@dataclass
class Reservation:
    """A promise that a box will be put on a stack: an inbound job or a relocation."""
    owner: str  # job id, or "R:<container id>" for a relocation
    departs_at: float


@dataclass
class Stack:
    boxes: list[str] = field(default_factory=list)  # bottom -> top container ids
    reserved: list[Reservation] = field(default_factory=list)

    @property
    def height(self) -> int:
        return len(self.boxes)

    @property
    def effective_height(self) -> int:
        """What the simulator checks a new slot against: boxes + reservations."""
        return len(self.boxes) + len(self.reserved)


class Yard:
    def __init__(self) -> None:
        self.stacks: dict[StackKey, Stack] = {
            (b, bay, row): Stack()
            for b in BLOCKS for bay in range(1, BAYS + 1) for row in range(1, ROWS + 1)
        }
        self.containers: dict[str, Container] = {}

    # ------------------------------------------------------------------ queries
    @staticmethod
    def is_reefer_bay(bay: int) -> bool:
        return bay <= REEFER_MAX_BAY

    def stack_of(self, container_id: str) -> Stack | None:
        c = self.containers.get(container_id)
        return self.stacks[c.key] if c and c.key else None

    def boxes_above(self, container_id: str) -> list[str]:
        c = self.containers.get(container_id)
        if not c or not c.key:
            return []
        boxes = self.stacks[c.key].boxes
        try:
            return boxes[boxes.index(container_id) + 1:]
        except ValueError:
            return []

    def is_on_top(self, container_id: str) -> bool:
        c = self.containers.get(container_id)
        return bool(c and c.key and self.stacks[c.key].boxes and
                    self.stacks[c.key].boxes[-1] == container_id)

    def bay_free_space(self, block: str, bay: int, except_row: int | None = None) -> int:
        """Free tiers in a bay (counting reservations), as the sim's dig-space check does."""
        free = 0
        for row in range(1, ROWS + 1):
            if row != except_row:
                free += max(0, TIERS - self.stacks[(block, bay, row)].effective_height)
        return free

    def heights(self, block: str) -> list[list[int]]:
        return [[self.stacks[(block, bay, row)].height for row in range(1, ROWS + 1)]
                for bay in range(1, BAYS + 1)]

    def reserved_counts(self, block: str) -> list[list[int]]:
        return [[len(self.stacks[(block, bay, row)].reserved) for row in range(1, ROWS + 1)]
                for bay in range(1, BAYS + 1)]

    # ------------------------------------------------------------------ mutations
    def add_box(self, cid: str, key: StackKey, reefer: bool, departs_at: float) -> None:
        self.remove_box(cid)
        self.containers[cid] = Container(cid, reefer, departs_at, key)
        self.stacks[key].boxes.append(cid)

    def move_box(self, cid: str, key: StackKey) -> StackKey | None:
        c = self.containers.get(cid)
        if c is None:
            return None
        old = c.key
        if old and cid in self.stacks[old].boxes:
            self.stacks[old].boxes.remove(cid)
        c.key = key
        self.stacks[key].boxes.append(cid)
        return old

    def remove_box(self, cid: str) -> StackKey | None:
        c = self.containers.pop(cid, None)
        if c and c.key and cid in self.stacks[c.key].boxes:
            self.stacks[c.key].boxes.remove(cid)
            return c.key
        return None

    def reserve(self, key: StackKey, owner: str, departs_at: float) -> None:
        self.stacks[key].reserved.append(Reservation(owner, departs_at))

    def release(self, key: StackKey | None, owner: str) -> bool:
        if key is None:
            return False
        res = self.stacks[key].reserved
        for i, r in enumerate(res):
            if r.owner == owner:
                del res[i]
                return True
        return False
