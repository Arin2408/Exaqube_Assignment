"""R1, the no-crossing rule: unit cases + a property test against the simulator's own check."""
from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.crossing import RailCrane, allowed_interval, block_ok, check_bays
from tests.simharness import Yard  # the simulator engine (independent reference)
from yard_sim.engine import Crane as SimCrane, Task as SimTask


def rc(id, pos, *bays):
    return RailCrane(id, float(pos), tuple(bays) or (round(pos),))


def test_gap_of_two_is_the_minimum():
    left, right = rc("L", 8), rc("R", 32)
    assert check_bays(left, [30], [left, right]) is None  # 30 <= 32 - 2
    assert check_bays(left, [31], [left, right]).reason == "CROSSING"
    assert check_bays(right, [10], [left, right]) is None  # 10 >= 8 + 2
    assert check_bays(right, [9], [left, right]).reason == "CROSSING"


def test_queue_relocation_and_park_bays_extend_the_range():
    left = rc("L", 8, 8, 20)  # queued job at 20
    right = rc("R", 32, 32, 25)  # relocation destination at 25
    assert check_bays(left, [22], [left, right]) is None  # 22 <= 25 - 2 ... but 23 is not
    assert check_bays(left, [24], [left, right]).reason == "CROSSING"
    assert allowed_interval(left, [left, right]) == (1, 23)
    assert allowed_interval(right, [left, right]) == (22, 40)


def test_down_crane_still_blocks_the_rail():
    down = rc("D", 20)  # queue cleared on breakdown: holds [20, 20]
    left = rc("L", 5)
    assert check_bays(left, [18], [left, down]) is None
    assert check_bays(left, [19], [left, down]).reason == "CROSSING"
    assert check_bays(left, [25], [left, down]).reason == "CROSSING"  # cannot get past it


def test_crane_in_transfer_holds_bay_one():
    incoming = RailCrane("T", 1.0, (1,))
    right = rc("R", 30)
    assert check_bays(right, [3], [incoming, right]) is None
    assert check_bays(right, [2], [incoming, right]).reason == "CROSSING"


def test_closed_bays_cannot_be_entered_or_crossed():
    left, right = rc("L", 5), rc("R", 35)
    closed = [(15, 18)]
    assert check_bays(left, [16], [left, right], closed).reason == "CLOSED_BAYS"
    assert check_bays(left, [25], [left, right], closed).reason == "CLOSED_BAYS"  # beyond it
    assert check_bays(left, [14], [left, right], closed) is None
    assert allowed_interval(left, [left, right], closed) == (1, 14)
    assert allowed_interval(right, [left, right], closed) == (19, 40)


def test_block_ok_reference_checker():
    assert block_ok([rc("a", 5, 5, 10), rc("b", 20, 12, 20)]) is None
    assert block_ok([rc("a", 5, 5, 11), rc("b", 20, 12, 20)]) is not None


# ---------------------------------------------------------------- property test
def _sim_verdict(me_pos, me_bays, others, extra):
    """Ask the simulator's own `_crossing_ok` the same question."""
    y = Yard({"duration_s": 1, "containers": [], "cranes": [], "timeline": [],
              "name": "t", "seed": 0}, lambda ev: None)
    me = SimCrane(id="ME", block="A", pos=float(me_pos))
    me.queue = [SimTask(kind="JOB", bay=b) for b in me_bays]
    y.cranes["ME"] = me
    for i, (pos, bays) in enumerate(others):
        c = SimCrane(id=f"O{i}", block="A", pos=float(pos))
        c.queue = [SimTask(kind="JOB", bay=b) for b in bays]
        y.cranes[c.id] = c
    return y._crossing_ok(me, extra)


bay = st.integers(1, 40)


@settings(max_examples=600, deadline=None)
@given(me_pos=st.floats(1, 40), me_bays=st.lists(bay, max_size=3),
       others=st.lists(st.tuples(st.floats(1, 40), st.lists(bay, max_size=3)), max_size=2),
       extra=st.lists(bay, min_size=1, max_size=2))
def test_matches_the_simulator(me_pos, me_bays, others, extra):
    me = RailCrane("ME", me_pos, (int(round(me_pos)), *me_bays))
    rail = [me] + [RailCrane(f"O{i}", p, (int(round(p)), *b)) for i, (p, b) in enumerate(others)]
    ours = check_bays(me, extra, rail) is None
    assert ours == _sim_verdict(me_pos, me_bays, others, extra)
