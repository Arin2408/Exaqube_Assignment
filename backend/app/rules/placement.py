"""Where to put an inbound box (R4 + departure-aware placement). Pure functions.

Goal: never put a box on top of a box that leaves earlier, never break a rule the
simulator checks (height incl. reservations, reefer bays), and leave enough free
space in every bay for the automatic dig of boxes that will be picked soon.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..model.yard import StackKey, Yard
from .timing import REEFER_MAX_BAY, ROWS, TIERS, travel_s

# --- weights (score points; one relocation costs 2 in the real score) ---------------
FUTURE_DIG_W = 2.0  # per box in the stack that will have to be dug out because of us
REEFER_WASTE = 0.6  # a dry box in a reefer bay uses scarce powered capacity
HEIGHT_W = 0.15  # per tier already in the stack: keep headroom, shallow digs
TRAVEL_W = 0.004  # per second of gantry travel from where the crane will be
HORIZON_S = 6 * 3600  # boxes leaving later than this don't matter for this run
MIN_BAY_FREE = 3  # keep at least this many free tiers per bay after placing
MIN_EMPTY_STACKS = 4  # per block; dig buffers


@dataclass
class ScoredSlot:
    key: StackKey
    score: float
    future_digs: int
    breakdown: dict = field(default_factory=dict)

    @property
    def bay(self) -> int:
        return self.key[1]


def stack_ok(yard: Yard, key: StackKey, reefer: bool) -> str | None:
    """The simulator's own slot checks. Returns a reason or None."""
    if key not in yard.stacks:
        return "SLOT_INVALID: no such slot"
    if reefer and key[1] > REEFER_MAX_BAY:
        return f"SLOT_INVALID: reefer outside bays 1-{REEFER_MAX_BAY}"
    if yard.stacks[key].effective_height >= TIERS:
        return "SLOT_INVALID: stack full (counting reservations)"
    return None


def future_digs(yard: Yard, key: StackKey, departs_at: float, now: float) -> int:
    """Boxes in this stack (and boxes promised to it) that leave before the new box,
    within the horizon: each will need a relocation of our box later."""
    st = yard.stacks[key]
    n = 0
    for cid in st.boxes:
        c = yard.containers.get(cid)
        if c and c.departs_at < departs_at and c.departs_at < now + HORIZON_S:
            n += 1
    for r in st.reserved:
        if r.departs_at < departs_at and r.departs_at < now + HORIZON_S:
            n += 1
    return n


def bay_dig_need(yard: Yard, block: str, bay: int, now: float) -> int:
    """Free tiers this bay must keep so the soon-leaving boxes in it can be dug out."""
    need = 0
    for row in range(1, ROWS + 1):
        st = yard.stacks[(block, bay, row)]
        for i, cid in enumerate(st.boxes):
            c = yard.containers.get(cid)
            if c and c.departs_at < now + HORIZON_S:
                need = max(need, len(st.boxes) - 1 - i + len(st.reserved))
    return need


def slot_candidates(yard: Yard, block: str, bay_lo: int, bay_hi: int, *, reefer: bool,
                    departs_at: float | None, now: float, crane_bay: float,
                    closed: list[tuple[int, int]] = (), avoid_bays: set[int] = frozenset(),
                    avoid_stacks: set[StackKey] = frozenset(), k: int = 5) -> list[ScoredSlot]:
    """The k best valid stacks in [bay_lo, bay_hi] of `block`, best first.
    Deterministic: ties broken by stack key."""
    dep = float(departs_at) if departs_at is not None else 1e12  # unknown: treat as late
    if reefer:
        bay_hi = min(bay_hi, REEFER_MAX_BAY)
    empties = sum(1 for (b, _, _), st in yard.stacks.items()
                  if b == block and st.effective_height == 0)
    out: list[ScoredSlot] = []
    for bay in range(max(1, bay_lo), bay_hi + 1):
        if bay in avoid_bays or any(a <= bay <= b for a, b in closed):
            continue
        free = yard.bay_free_space(block, bay)
        if free - 1 < max(MIN_BAY_FREE, bay_dig_need(yard, block, bay, now)):
            continue
        for row in range(1, ROWS + 1):
            key = (block, bay, row)
            if key in avoid_stacks or stack_ok(yard, key, reefer):
                continue
            st = yard.stacks[key]
            h = st.effective_height
            fd = future_digs(yard, key, dep, now)
            parts = {
                "future_digs": FUTURE_DIG_W * fd,
                "reefer_waste": REEFER_WASTE if (not reefer and bay <= REEFER_MAX_BAY) else 0.0,
                "height": HEIGHT_W * h,
                "travel": TRAVEL_W * travel_s(crane_bay, bay),
                "empty_buffer": 0.5 if (h == 0 and empties <= MIN_EMPTY_STACKS) else 0.0,
            }
            out.append(ScoredSlot(key, round(sum(parts.values()), 4), fd,
                                  {k_: round(v, 3) for k_, v in parts.items()}))
    out.sort(key=lambda s: (s.score, s.key))
    return out[:k]
