"""Commands, placement, breakdowns, cancellations."""
from app.rules.placement import slot_candidates
from tests.helpers import box, job_req, make_core
from tests.simharness import Harness


def test_inbound_gets_a_valid_slot_and_reservation():
    core, sent = make_core()
    core.on_frame(job_req(1, "J1", "GATE_IN", "NEW1", departs_at=5000, block_hint="B"))
    a = [c for c in sent if c["type"] == "ASSIGN"][0]
    key = (a["slot"]["block"], a["slot"]["bay"], a["slot"]["row"])
    assert len(core.state.yard.stacks[key].reserved) == 1
    assert core.state.jobs["J1"].state == "ASSIGNED"
    assert core.state.jobs["J1"].first_cmd_ns is not None  # latency measured


def test_reefer_only_in_reefer_bays():
    core, sent = make_core()
    for i in range(30):
        core.on_frame(job_req(i + 1, f"J{i}", "GATE_IN", f"N{i}", departs_at=9000, reefer=True))
    for c in sent:
        if c["type"] == "ASSIGN":
            assert c["slot"]["bay"] <= 8


def test_placement_prefers_stacks_that_leave_later():
    core, _ = make_core(containers=[box("SOON", "A", 10, 1, departs_at=1000),
                                    box("LATE", "A", 10, 2, departs_at=10**9)])
    s = core.state
    best = slot_candidates(s.yard, "A", 10, 10, reefer=False, departs_at=5000, now=0,
                           crane_bay=10, k=6)
    rows = [x.key[2] for x in best]
    assert rows.index(1) > rows.index(2)  # on top of SOON would bury it
    assert next(x for x in best if x.key[2] == 1).future_digs == 1


def test_full_stack_never_offered():
    boxes = [box(f"B{t}", "A", 12, 3, tier=t) for t in range(1, 6)]
    core, _ = make_core(containers=boxes)
    best = slot_candidates(core.state.yard, "A", 12, 12, reefer=False, departs_at=1, now=0,
                           crane_bay=12, k=10)
    assert all(x.key != ("A", 12, 3) for x in best)


def test_rejection_rolls_back_exactly():
    core, sent = make_core()
    core.on_frame(job_req(1, "J1", "GATE_IN", "N1", departs_at=5000))
    a = sent[-1]
    key = (a["slot"]["block"], a["slot"]["bay"], a["slot"]["row"])
    crane = core.state.cranes[a["crane_id"]]
    assert len(crane.queue) == 1
    n_before = len(sent)
    core.on_frame({"seq": 2, "type": "CMD_REJECTED", "cmd_id": a["cmd_id"], "command": "ASSIGN",
                   "reason": "SLOT_INVALID", "sim_time": 1})
    # rolled back, then replanned with a fresh command
    assert core.kpis.rejections == 1
    assert len(sent) == n_before + 1 and sent[-1]["cmd_id"] != a["cmd_id"]
    assert all(r.owner != "J1" for r in core.state.yard.stacks[key].reserved) or \
        (sent[-1]["slot"]["bay"], sent[-1]["slot"]["row"]) == (key[1], key[2])


def test_duplicate_answers_are_ignored():
    core, sent = make_core()
    core.on_frame(job_req(1, "J1", "GATE_IN", "N1", departs_at=5000))
    cid = sent[-1]["cmd_id"]
    core.on_frame({"seq": 2, "type": "CMD_ACCEPTED", "cmd_id": cid, "command": "ASSIGN", "sim_time": 1})
    core.on_frame({"seq": 3, "type": "CMD_REJECTED", "cmd_id": cid, "command": "ASSIGN",
                   "reason": "X", "duplicate": True, "sim_time": 1})
    assert core.kpis.rejections == 0 and core.state.jobs["J1"].state == "ASSIGNED"


def test_crane_down_jobs_replanned_fast_and_unreachable_blocked():
    core, sent = make_core(containers=[box("X1", "A", 30, 1), box("X2", "A", 12, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))  # goes to A2 (bay 30)
    core.on_frame(job_req(2, "J2", "GATE_OUT", "X2"))
    assert core.state.jobs["J1"].crane_id == "RTG-A2"
    # A2 breaks down at bay 31 before starting: J1's box at 30 is now unreachable
    core.on_frame({"seq": 3, "type": "CRANE_DOWN", "crane_id": "RTG-A2", "bay": 31,
                   "est_up_at": None, "returned_jobs": ["J1"], "sim_time": 5})
    j1 = core.state.jobs["J1"]
    assert j1.state == "BLOCKED" and "CROSSING" in j1.blocked_reason
    assert core.kpis.replan_ms[-1] < 1000
    assert core.alerts[-1]["jobs_at_risk"][0]["job_id"] == "J1"
    core.on_frame({"seq": 4, "type": "CRANE_UP", "crane_id": "RTG-A2", "sim_time": 600})
    assert core.state.jobs["J1"].state == "ASSIGNED"


def test_cancel_releases_slot_and_queue():
    core, sent = make_core()
    core.on_frame(job_req(1, "J1", "GATE_IN", "N1", departs_at=5000))
    a = sent[-1]
    key = (a["slot"]["block"], a["slot"]["bay"], a["slot"]["row"])
    core.on_frame({"seq": 2, "type": "JOB_CANCELLED", "job_id": "J1", "sim_time": 3})
    assert core.state.yard.stacks[key].reserved == []
    assert core.state.cranes[a["crane_id"]].queue == []
    assert all(c["type"] != "UNASSIGN" for c in sent)  # the simulator removes it itself


def test_whole_peak_scenario_against_engine_zero_rejections():
    h = Harness("peak", hours=99, dup=0.02, reorder=0.03)
    res = h.run()
    assert res["components"]["rejected_commands"] == 0, h.core.tracker.rejections
    assert res["jobs_done"] == res["jobs_total"]
