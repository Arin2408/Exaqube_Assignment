"""Yard constants and timing estimates. Pure functions, simulated seconds.

Values match the simulator (docs/sim_src/yard_sim/engine.py).
"""
from __future__ import annotations

BLOCKS = ("A", "B", "C")
BAYS = 40
ROWS = 6
TIERS = 5
REEFER_MAX_BAY = 8
MIN_GAP = 2  # sim rule: my range must end <= neighbour range start - 2
TRANSFER_ENTRY_BAY = 1

TRAVEL_PER_BAY = 6
PICK_PLACE_BASE = 90
PER_TIER_DUG = 15
RELOCATION_BASE = 60  # pick 30 + place 30 (+1 s carry phase), plus travel
AUTO_DIG_S = 60  # each blocker moved by the simulator's automatic dig
TRANSFER_DURATION = 8 * 60
TRUCK_SLA = 30 * 60

TRUCK_TYPES = frozenset({"GATE_IN", "GATE_OUT"})
VESSEL_TYPES = frozenset({"DISCHARGE", "LOAD"})
INBOUND_TYPES = frozenset({"GATE_IN", "DISCHARGE"})

TRUCK_WEIGHT = 1
VESSEL_WEIGHT = 5
RELOC_WEIGHT = 2
REJECT_WEIGHT = 50


def travel_s(b1: float, b2: float) -> float:
    return TRAVEL_PER_BAY * abs(b1 - b2)


def pick_s(blockers: int) -> float:
    """A pickup with `blockers` boxes above it: auto-dig each, then pick."""
    return blockers * AUTO_DIG_S + PICK_PLACE_BASE + PER_TIER_DUG * blockers


def place_s() -> float:
    return PICK_PLACE_BASE


def relocate_s(from_bay: int, to_bay: int) -> float:
    return RELOCATION_BASE + 1 + travel_s(from_bay, to_bay)


def deadline(job_type: str, ready_at: float, due_at: float | None) -> float:
    if job_type in TRUCK_TYPES or due_at is None:
        return ready_at + TRUCK_SLA
    return float(due_at)


def weight(job_type: str) -> int:
    return TRUCK_WEIGHT if job_type in TRUCK_TYPES else VESSEL_WEIGHT


def lateness_cost(job_type: str, dl: float, finish: float) -> float:
    """Score points this job adds if it finishes at `finish` (sim s)."""
    return weight(job_type) * max(0.0, finish - dl) / 60.0
