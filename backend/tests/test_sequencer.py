"""Dedupe, ordering, early job requests, resume (unit + end-to-end against the sim engine)."""
import random

from app.sequencer import Sequencer
from tests.simharness import Harness


def ev(seq, type="CLOCK", **kw):
    return {"seq": seq, "type": type, **kw}


def test_snapshot_then_live_in_order():
    s = Sequencer()
    assert s.on_event(ev(1)) == ([], [])  # before the snapshot: buffered
    s.on_snapshot(0)
    assert [e["seq"] for e in s.drain()] == [1]
    ready, _ = s.on_event(ev(2))
    assert [e["seq"] for e in ready] == [2]


def test_snapshot_drops_older_events():
    s = Sequencer()
    s.on_event(ev(3))
    s.on_event(ev(6))
    s.on_snapshot(5)
    assert s.pending == {6: ev(6)}
    assert [e["seq"] for e in s.drain()] == [6]


def test_duplicates_are_dropped():
    s = Sequencer()
    s.on_snapshot(0)
    s.on_event(ev(1))
    assert s.on_event(ev(1)) == ([], [])
    s.on_event(ev(3))
    assert s.on_event(ev(3)) == ([], [])
    assert s.stats.duplicates_dropped == 2


def test_reordered_window_comes_out_in_seq_order():
    s = Sequencer()
    s.on_snapshot(0)
    seqs = list(range(1, 201))
    rnd = random.Random(1)
    shuffled = []
    for i in range(0, 200, 10):  # shuffle within windows (bounded reordering)
        w = seqs[i:i + 10]
        rnd.shuffle(w)
        shuffled += w
    shuffled += rnd.sample(seqs, 40)  # plus duplicates
    out = []
    for q in shuffled:
        out += [e["seq"] for e in s.on_event(ev(q))[0]]
    assert out == seqs
    assert not s.has_gap()


def test_job_request_behind_a_gap_is_released_early_once():
    s = Sequencer()
    s.on_snapshot(0)
    s.on_event(ev(1))
    ready, early = s.on_event(ev(3, "JOB_REQUEST", job_id="J1"))
    assert ready == [] and [e["job_id"] for e in early] == ["J1"]
    _, early = s.on_event(ev(3, "JOB_REQUEST", job_id="J1"))  # duplicate: nothing
    assert early == []
    ready, early = s.on_event(ev(2))
    assert [e["seq"] for e in ready] == [2, 3] and early == []


def test_gap_age_tracks_the_missing_seq():
    t = [0.0]
    s = Sequencer(clock=lambda: t[0])
    s.on_snapshot(0)
    s.on_event(ev(2))
    t[0] = 1.0
    assert s.gap_age_s() == 1.0
    s.on_event(ev(1))
    assert s.gap_age_s() == 0.0


def test_end_to_end_noise_and_resume_no_double_assign():
    """Chaos-like stream against the real engine: 5% duplicates, 5% reordered by up to 30 sim s,
    a 2-minute disconnect with resume, a breakdown. Every job is assigned exactly once per
    attempt: the engine rejects double assigns, so zero rejections proves it."""
    h = Harness("chaos", hours=2.5, dup=0.05, reorder=0.05, disconnect_at=4000,
                disconnect_for=150)
    res = h.run()
    assert res["components"]["rejected_commands"] == 0, h.core.tracker.rejections
    assert h.core.kpis.reconnects == 1
    assert h.core.seq.stats.duplicates_dropped > 0
    assert h.core.state.anomalies == 0
    assert res["jobs_done"] == res["jobs_total"]
    # no job sent twice with an ASSIGN unless it came back to the pool in between
    assigns = [c["job_id"] for c in h.sent if c["type"] == "ASSIGN"]
    returned = sum(len(e.get("returned_jobs", [])) for e in h.log if e["type"] == "CRANE_DOWN")
    failed = sum(1 for e in h.log if e["type"] == "JOB_FAILED")
    unassigned = sum(1 for c in h.sent if c["type"] == "UNASSIGN")
    assert len(assigns) - len(set(assigns)) <= returned + failed + unassigned
