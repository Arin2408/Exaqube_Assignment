"""The no-crossing rule (R1). Pure functions, shared by the allocator and the validator.

Mirrors the simulator's `_crossing_ok` exactly:
  * a crane's committed bays = its current (rounded) bay, every queued task's bay,
    every relocation's destination bay, and its park bay;
  * for a neighbour to my right (larger pos):  max(mine) <= min(theirs) - MIN_GAP
  * for a neighbour to my left  (smaller pos): min(mine) >= max(theirs) + MIN_GAP
  * a crane in the transfer lane counts as occupying bay 1 of its destination block;
  * a DOWN crane still occupies the rail (its queue is empty, so it holds [bay, bay]).

On top of that we add our own policy for operator-closed bays: no committed bay may lie
inside a closed interval, and a crane may not have to traverse one.
"""
from __future__ import annotations

from dataclasses import dataclass

from .timing import BAYS, MIN_GAP


@dataclass(frozen=True)
class RailCrane:
    """What the crossing rule needs to know about one crane on a block's rail."""
    id: str
    pos: float
    bays: tuple[int, ...]  # committed bays (non-empty)

    @property
    def lo(self) -> int:
        return min(self.bays)

    @property
    def hi(self) -> int:
        return max(self.bays)


@dataclass(frozen=True)
class Violation:
    reason: str  # short code, e.g. CROSSING, CLOSED_BAYS
    detail: str  # plain English, shown to the operator

    def __str__(self) -> str:
        return f"{self.reason}: {self.detail}"


def round_bay(pos: float) -> int:
    """Python's round(), exactly as the simulator does it (banker's rounding on .5)."""
    return int(round(pos))


def allowed_interval(me: RailCrane, neighbours: list[RailCrane],
                     closed: list[tuple[int, int]] = ()) -> tuple[int, int]:
    """The widest bay interval my committed range may occupy without breaking R1
    (or touching a closed interval)."""
    lo, hi = 1, BAYS
    for o in neighbours:
        if o.id == me.id:
            continue
        if o.pos > me.pos:
            hi = min(hi, o.lo - MIN_GAP)
        else:
            lo = max(lo, o.hi + MIN_GAP)
    for a, b in closed:
        if b < me.pos:
            lo = max(lo, b + 1)
        elif a > me.pos:
            hi = min(hi, a - 1)
        # a crane standing inside a closed interval: handled by check_bays (closed overlap)
    return lo, hi


def check_bays(me: RailCrane, new_bays: list[int], neighbours: list[RailCrane],
               closed: list[tuple[int, int]] = (), replace: tuple[int, ...] | None = None
               ) -> Violation | None:
    """Would committing `new_bays` (on top of my current bays, or replacing my queue bays
    with `replace`) break the rule? Returns the first violation or None."""
    base = me.bays if replace is None else (round_bay(me.pos), *replace)
    mine = [*base, *new_bays]
    lo, hi = min(mine), max(mine)
    for o in neighbours:
        if o.id == me.id:
            continue
        if o.pos > me.pos:
            if hi > o.lo - MIN_GAP:
                return Violation("CROSSING",
                                 f"{me.id} would reach bay {hi}, but {o.id} holds bays "
                                 f"{o.lo}-{o.hi}; cranes must stay {MIN_GAP} bays apart")
        elif lo < o.hi + MIN_GAP:
            return Violation("CROSSING",
                             f"{me.id} would reach bay {lo}, but {o.id} holds bays "
                             f"{o.lo}-{o.hi}; cranes must stay {MIN_GAP} bays apart")
    for a, b in closed:
        for bay in new_bays:
            if a <= bay <= b:
                return Violation("CLOSED_BAYS", f"bay {bay} is inside closed bays {a}-{b}")
        if new_bays and lo < a and hi > b:
            return Violation("CLOSED_BAYS",
                             f"{me.id} would have to cross closed bays {a}-{b}")
    return None


def block_ok(cranes: list[RailCrane]) -> Violation | None:
    """Independent whole-block check: sorted by position, every adjacent pair keeps the gap.
    Used by tests and as a self-check, not in the hot path."""
    ordered = sorted(cranes, key=lambda c: c.pos)
    for left, right in zip(ordered, ordered[1:]):
        if right.lo - left.hi < MIN_GAP:
            return Violation("CROSSING", f"{left.id} {left.lo}-{left.hi} vs "
                                         f"{right.id} {right.lo}-{right.hi}")
    return None
