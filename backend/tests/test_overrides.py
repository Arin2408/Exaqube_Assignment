"""Override feasibility: 200 with a plan diff, or 409 with a plain reason."""
from tests.helpers import box, job_req, make_core


def _accept_all(core, sent, seq):
    for c in list(sent):
        if c.get("_acked"):
            continue
        c["_acked"] = True
        seq += 1
        core.on_frame({"seq": seq, "type": "CMD_ACCEPTED", "cmd_id": c["cmd_id"],
                       "command": c["type"], "sim_time": 1})
    return seq


def test_pin_feasible_moves_job_and_reports_diff():
    core, sent = make_core(containers=[box("X1", "A", 20, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    first = core.state.jobs["J1"].crane_id
    other = "RTG-A2" if first == "RTG-A1" else "RTG-A1"
    seq = _accept_all(core, sent, 1)
    status, body = core.apply_override({"type": "PIN_JOB", "job_id": "J1", "crane_id": other})
    assert status == 200, body
    assert body["plan_diff"][0]["from_crane"] == first
    assert any(c["type"] == "UNASSIGN" for c in sent)
    _accept_all(core, sent, seq)  # UNASSIGN confirmed -> reassigned to the pinned crane
    assert core.state.jobs["J1"].crane_id == other
    assert core.state.jobs["J1"].pinned_to == other


def test_pin_that_forces_crossing_is_409_with_reason():
    core, sent = make_core(containers=[box("X1", "A", 33, 1)])
    # A2 has started work at bay 32: A1 can never reach bay 33
    status, body = core.apply_override({"type": "PIN_JOB", "job_id": "nope", "crane_id": "RTG-A1"})
    assert status == 409 and "no job" in body["reason"]
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    status, body = core.apply_override({"type": "PIN_JOB", "job_id": "J1", "crane_id": "RTG-A1"})
    assert status == 409
    assert "bay 33" in body["reason"] and "RTG-A2" in body["reason"]
    assert core.state.jobs["J1"].pinned_to is None  # nothing changed


def test_pin_to_other_block_is_409():
    core, _ = make_core(containers=[box("X1", "A", 20, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    status, body = core.apply_override({"type": "PIN_JOB", "job_id": "J1", "crane_id": "RTG-B1"})
    assert status == 409 and "block A" in body["reason"]


def test_hold_moves_unstarted_work_and_stops_new_work():
    # bay 20 is 12 bays from either crane: 72 s away, beyond the 60 s start-race margin
    core, sent = make_core(containers=[box("X1", "B", 20, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    holder = core.state.jobs["J1"].crane_id
    seq = _accept_all(core, sent, 1)
    status, body = core.apply_override({"type": "HOLD_CRANE", "crane_id": holder})
    assert status == 200
    _accept_all(core, sent, seq)
    assert core.state.jobs["J1"].crane_id != holder
    # new work never goes to it
    for i in range(10):
        core.on_frame(job_req(100 + i, f"N{i}", "GATE_IN", f"C{i}", departs_at=9000, block_hint="B"))
    assert all(c.get("crane_id") != holder for c in sent if c["type"] == "ASSIGN" and c["job_id"].startswith("N"))


def test_close_bays_with_started_job_is_409():
    core, sent = make_core(containers=[box("X1", "A", 12, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    crane = core.state.jobs["J1"].crane_id
    core.on_frame({"seq": 2, "type": "CRANE_POSITION", "crane_id": crane, "block": "A", "bay": 12,
                   "moving": False, "sim_time": 30})
    core.on_frame({"seq": 3, "type": "JOB_STARTED", "job_id": "J1", "crane_id": crane, "sim_time": 30})
    status, body = core.apply_override({"type": "CLOSE_BAYS", "block": "A", "from_bay": 10, "to_bay": 14})
    assert status == 409 and "started" in body["reason"]
    assert core.state.closed["A"] == []


def test_hold_leaves_a_job_that_is_about_to_start():
    core, sent = make_core(containers=[box("X1", "B", 29, 1)])  # 3 bays from B2: 18 s away
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    holder = core.state.jobs["J1"].crane_id
    status, _ = core.apply_override({"type": "HOLD_CRANE", "crane_id": holder})
    assert status == 200
    assert not any(c["type"] == "UNASSIGN" for c in sent)  # would race the start: it finishes


def test_close_bays_then_no_placements_there():
    core, sent = make_core()
    status, _ = core.apply_override({"type": "CLOSE_BAYS", "block": "A", "from_bay": 1, "to_bay": 40})
    assert status == 409  # cranes stand inside and A1 is idle... handled below
    status, body = core.apply_override({"type": "CLOSE_BAYS", "block": "A", "from_bay": 15, "to_bay": 25})
    assert status == 200, body
    for i in range(20):
        core.on_frame(job_req(i + 1, f"J{i}", "GATE_IN", f"N{i}", departs_at=9000))
    for c in sent:
        if c["type"] == "ASSIGN" and c["slot"]["block"] == "A":
            assert not 15 <= c["slot"]["bay"] <= 25


def test_prioritise_moves_to_front_and_release_undoes():
    core, sent = make_core(containers=[box(f"X{i}", "C", 30 + i, 1) for i in range(4)])
    for i in range(4):
        core.on_frame(job_req(i + 1, f"J{i}", "GATE_OUT", f"X{i}"))
    seq = _accept_all(core, sent, 10)
    crane = core.state.cranes[core.state.jobs["J3"].crane_id]
    status, body = core.apply_override({"type": "PRIORITISE", "job_id": "J3"})
    if status == 200:
        assert crane.unstarted_job_ids()[0] == "J3" or core.state.jobs["J3"].prioritised
        status, _ = core.apply_override({"type": "RELEASE", "override_id": body["override_id"]})
        assert status == 200 and not core.state.jobs["J3"].prioritised
    else:  # the head could start too soon: the reason says so
        assert "start" in body["reason"]


def test_unknown_override_is_422():
    core, _ = make_core()
    assert core.apply_override({"type": "NOPE"})[0] == 422
