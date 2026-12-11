"""Console insights: activity feed, bay details, pin preview (no side effects), report."""
import copy

from app.insights import bay_detail, preview_pin, report
from tests.helpers import box, job_req, make_core
from tests.simharness import Harness


def _snapshot(core):
    s = core.state
    return ({c.id: [(t.kind, t.job_id, t.bay) for t in c.queue] for c in s.cranes.values()},
            {j.id: (j.state, j.crane_id, j.pinned_to, j.slot) for j in s.jobs.values()},
            {k: (list(v.boxes), [r.owner for r in v.reserved]) for k, v in s.yard.stacks.items()})


def test_preview_pin_changes_nothing_and_matches_reality():
    core, sent = make_core(containers=[box("X1", "A", 20, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    first = core.state.jobs["J1"].crane_id
    other = "RTG-A2" if first == "RTG-A1" else "RTG-A1"
    before, n_sent = copy.deepcopy(_snapshot(core)), len(sent)
    p = preview_pin(core, "J1", other)
    assert p["ok"] and p["crane"] == other and p["from_crane"] == first
    assert p["late_min"] == 0 and p["newly_late"] == []
    assert _snapshot(core) == before and len(sent) == n_sent  # untouched, nothing sent


def test_preview_pin_explains_impossible_moves():
    core, _ = make_core(containers=[box("X1", "A", 33, 1)])
    core.on_frame(job_req(1, "J1", "GATE_OUT", "X1"))
    p = preview_pin(core, "J1", "RTG-B1")
    assert not p["ok"] and "block A" in p["reason"]
    p = preview_pin(core, "J1", "RTG-A1")  # A2 sits at bay 32: A1 can't reach 33
    assert not p["ok"] and "bay 33" in p["reason"]


def test_bay_detail_flags_boxes_that_will_need_a_shuffle():
    core, _ = make_core(containers=[box("LOW", "A", 5, 2, tier=1, departs_at=1000),
                                    box("TOP", "A", 5, 2, tier=2, departs_at=9000)])
    d = bay_detail(core, "A", 5)
    row2 = next(r for r in d["rows"] if r["row"] == 2)
    assert [b["id"] for b in row2["boxes"]] == ["LOW", "TOP"]
    assert row2["boxes"][0]["buried_by"] == 1  # TOP leaves later and sits on LOW
    assert row2["boxes"][1]["buried_by"] == 0
    assert d["reefer_power"] is True


def test_feed_history_and_report_over_a_full_run():
    h = Harness("chaos", hours=99, dup=0.02, reorder=0.02)
    r = h.run()
    h.core.apply({"type": "RUN_COMPLETE", "sim_time": h.core.state.now, "results": r})
    ins = h.core.insights
    kinds = {i["kind"] for i in ins.feed}
    assert {"assign", "done", "shuffle", "crane_down", "complete"} <= kinds
    assert len(ins.history) > 10 and ins.history[-1]["t"] == h.core.state.now
    rep = report(h.core, None)
    assert rep["final"] and rep["cost"] == r["cost"]
    assert abs(sum(rep["points"].values()) - r["cost"]) < 0.5
    assert len(rep["breakdowns"]) == 3 and rep["cranes"]
    assert sum(c["jobs_done"] for c in rep["cranes"]) == r["jobs_done"]
