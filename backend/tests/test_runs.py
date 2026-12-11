"""POST /runs input checks and GET /runs (no simulator is started here)."""
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "d.sqlite"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

client = TestClient(main.app)  # no `with`: the lifespan (simulator client) does not start


def test_run_info():
    r = client.get("/runs").json()
    assert r["scenario"] == main.settings.scenario
    assert set(r["scenarios"]) == {"steady", "peak", "chaos"}
    assert "can_start" in r


def test_bad_requests_are_422_and_start_nothing():
    for body in ({"scenario": "rush"}, {"scenario": "peak", "speed": 0},
                 {"scenario": "peak", "seed": "x"}, {"scenario": "peak", "speed": 9999}):
        r = client.post("/runs", json=body)
        assert r.status_code == 422, body
        assert r.json()["reason"]
    assert main.runner.proc is None
