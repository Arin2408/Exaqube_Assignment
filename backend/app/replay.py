"""Replay a run from the decision log alone.

    python -m app.replay --db data/decisions.sqlite [--run RUN_ID] [--check]

Feeds the logged inputs (snapshot, simulator events, early job requests, overrides,
reconnect markers), in the order they were processed, into a fresh Core whose commands go
nowhere. The answers the simulator gave are part of the logged events, so the replayed
Core sees exactly what the live one saw. `--check` compares every regenerated decision
with the logged one.

Not replayed: the wall-clock send time of commands that were in flight at a reconnect
(we log them; the settle step uses them), so a replay across a reconnect matches only if
the same commands were unanswered, which the log determines.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys

import orjson

from .config import Settings
from .core import Core


def load(db: str, run_id: str | None):
    con = sqlite3.connect(db)
    if run_id is None:
        row = con.execute("SELECT run_id FROM runs ORDER BY started_wall DESC LIMIT 1").fetchone()
        if row is None:
            sys.exit("no runs in this log")
        run_id = row[0]
    inputs = con.execute("SELECT kind, payload_json FROM inputs WHERE run_id=? ORDER BY idx",
                         (run_id,)).fetchall()
    decisions = con.execute("SELECT decision_id, job_id, chosen_json FROM decisions WHERE run_id=? "
                            "ORDER BY decision_id", (run_id,)).fetchall()
    sent = {r[0]: r[1] for r in con.execute(
        "SELECT cmd_id, sent_wall_ns FROM commands WHERE run_id=?", (run_id,))}
    con.close()
    return run_id, inputs, decisions, sent


def replay(db: str, run_id: str | None = None) -> tuple[Core, list[dict], list[tuple]]:
    run_id, inputs, logged, sent = load(db, run_id)
    out: list[dict] = []
    core = Core(Settings(), run_id, lambda cmd: True)
    core.allocator.log_decision = out.append
    # commands are "sent" at the wall time they were logged with, for the reconnect settle
    tr = core.tracker
    orig_transmit = tr._transmit

    def transmit(o):
        orig_transmit(o)
        if o.cmd["cmd_id"] in sent and sent[o.cmd["cmd_id"]] is not None:
            o.sent_ns = sent[o.cmd["cmd_id"]]
        elif o.cmd["cmd_id"] not in sent:
            o.sent_ns = None
    tr._transmit = transmit
    for kind, payload in inputs:
        core.replay_input(kind, orjson.loads(payload))
    return core, out, logged


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/decisions.sqlite")
    ap.add_argument("--run")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    core, out, logged = replay(a.db, a.run)
    print(f"replayed {len(out)} decisions; final sim time {core.state.now:.0f}s; "
          f"jobs done {sum(1 for j in core.state.jobs.values() if j.state == 'DONE')}")
    if a.check:
        mismatches = 0
        for d, (did, jid, chosen) in zip(out, logged):
            if d["decision_id"] != did or d.get("job_id") != jid or \
                    orjson.loads(orjson.dumps(d["chosen"])) != orjson.loads(chosen):
                mismatches += 1
                if mismatches <= 5:
                    print("MISMATCH", did, jid, chosen, "vs", d["chosen"])
        if len(out) != len(logged):
            print(f"count differs: replay {len(out)} vs log {len(logged)}")
            mismatches += 1
        print("check:", "OK, identical" if not mismatches else f"{mismatches} mismatches")
        sys.exit(1 if mismatches else 0)


if __name__ == "__main__":
    main()
