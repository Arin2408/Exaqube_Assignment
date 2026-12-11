"""Decision log: every decision has inputs + top-3 candidates, and a run replays identically."""
import sqlite3

import orjson

from app.decision_log import DecisionLog
from app.replay import replay
from tests.simharness import Harness


def test_log_and_replay_identical(tmp_path):
    db = str(tmp_path / "d.sqlite")
    dlog = DecisionLog(db, "test")
    h = Harness("chaos", hours=2.5, dup=0.05, reorder=0.05, disconnect_at=5000,
                disconnect_for=90, dlog=dlog)
    h.run()
    st, body = h.core.apply_override({"type": "CLOSE_BAYS", "block": "B", "from_bay": 18, "to_bay": 20})
    dlog.close()

    con = sqlite3.connect(db)
    rows = con.execute("SELECT trigger_type, inputs_json, candidates_json, chosen_json "
                       "FROM decisions WHERE trigger_type='JOB_REQUEST'").fetchall()
    assert len(rows) > 100
    for trig, inputs, cands, chosen in rows:
        assert len(orjson.loads(cands)) <= 3
        assert "cranes" in orjson.loads(inputs)
    assert con.execute("SELECT COUNT(*) FROM inputs WHERE kind='override'").fetchone()[0] == 1
    con.close()

    core, out, logged = replay(db, "test")
    assert len(out) == len(logged)
    for d, (did, jid, chosen) in zip(out, logged):
        assert d["decision_id"] == did and d.get("job_id") == jid
        assert orjson.loads(orjson.dumps(d["chosen"])) == orjson.loads(chosen), did
    assert core.state.closed["B"] == h.core.state.closed["B"]
