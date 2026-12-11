"""SQLite decision log. Decisions never wait on disk: rows go to an in-memory queue and a
background thread commits them every 100 ms (or 200 rows).

`inputs` records every input the core processed, in processing order (simulator events,
early job requests, overrides, reconnect markers). Feeding them back into a fresh Core
reproduces every decision: see replay.py.
"""
from __future__ import annotations

import queue
import sqlite3
import threading
import time

import orjson

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS runs(
  run_id TEXT PRIMARY KEY, scenario TEXT, started_wall TEXT, config_json TEXT, results_json TEXT);
CREATE TABLE IF NOT EXISTS inputs(
  run_id TEXT, idx INTEGER, kind TEXT, seq INTEGER, payload_json TEXT, recv_wall_ns INTEGER,
  PRIMARY KEY(run_id, idx));
CREATE TABLE IF NOT EXISTS decisions(
  run_id TEXT, decision_id INTEGER, trigger_seq INTEGER, trigger_type TEXT, job_id TEXT,
  sim_time REAL, inputs_json TEXT, candidates_json TEXT, excluded_json TEXT, chosen_json TEXT,
  latency_us INTEGER, PRIMARY KEY(run_id, decision_id));
CREATE INDEX IF NOT EXISTS decisions_job ON decisions(run_id, job_id);
CREATE TABLE IF NOT EXISTS commands(
  cmd_id TEXT PRIMARY KEY, run_id TEXT, decision_id INTEGER, payload_json TEXT,
  sent_wall_ns INTEGER, result TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS overrides(
  run_id TEXT, override_id INTEGER, at_input INTEGER, request_json TEXT, status INTEGER,
  reason TEXT, plan_diff_json TEXT, PRIMARY KEY(run_id, override_id));
"""


def dumps(x) -> str:
    return orjson.dumps(x, option=orjson.OPT_NON_STR_KEYS).decode()


class DecisionLog:
    def __init__(self, path: str, run_id: str, enabled: bool = True) -> None:
        self.path, self.run_id, self.enabled = path, run_id, enabled
        self.q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.input_idx = 0
        if enabled:
            con = sqlite3.connect(path)
            con.executescript(SCHEMA)
            con.close()
            self._thread = threading.Thread(target=self._writer, daemon=True, name="decision-log")
            self._thread.start()

    # ------------------------------------------------------------------ producers
    def run_started(self, scenario: str, config: dict) -> None:
        self._put("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",
                  (self.run_id, scenario, time.strftime("%Y-%m-%dT%H:%M:%S"), dumps(config), None))

    def run_results(self, results: dict) -> None:
        self._put("UPDATE runs SET results_json=? WHERE run_id=?", (dumps(results), self.run_id))

    def input(self, kind: str, payload: dict, seq: int | None = None, recv_ns: int | None = None) -> int:
        self.input_idx += 1
        self._put("INSERT OR REPLACE INTO inputs VALUES(?,?,?,?,?,?)",
                  (self.run_id, self.input_idx, kind, seq, dumps(payload), recv_ns))
        return self.input_idx

    def decision(self, d: dict) -> None:
        self._put("INSERT OR REPLACE INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (self.run_id, d["decision_id"], d.get("trigger_seq"), d["trigger_type"],
                   d.get("job_id"), d["sim_time"], dumps(d.get("inputs")),
                   dumps(d.get("candidates")), dumps(d.get("excluded")), dumps(d.get("chosen")),
                   d.get("latency_us")))

    def command(self, row: dict) -> None:
        self._put("INSERT OR IGNORE INTO commands VALUES(?,?,?,?,?,?,?)",
                  (row["cmd_id"], self.run_id, row.get("decision_id"), dumps(row["payload"]),
                   row.get("sent_ns"), None, None))

    def result(self, row: dict) -> None:
        self._put("UPDATE commands SET result=?, reason=? WHERE cmd_id=?",
                  (row["result"], row.get("reason"), row["cmd_id"]))

    def override(self, override_id: int, at_input: int, request: dict, status: int,
                 reason: str | None, plan_diff) -> None:
        self._put("INSERT OR REPLACE INTO overrides VALUES(?,?,?,?,?,?,?)",
                  (self.run_id, override_id, at_input, dumps(request), status, reason,
                   dumps(plan_diff)))

    def _put(self, sql: str, args: tuple) -> None:
        if self.enabled:
            self.q.put((sql, args))

    # ------------------------------------------------------------------ writer thread
    def _writer(self) -> None:
        con = sqlite3.connect(self.path, check_same_thread=False)
        while not self._stop.is_set() or not self.q.empty():
            batch = []
            deadline = time.monotonic() + 0.1
            while len(batch) < 200:
                try:
                    batch.append(self.q.get(timeout=max(0.0, deadline - time.monotonic())))
                except queue.Empty:
                    break
            if batch:
                try:
                    with con:
                        for sql, args in batch:
                            con.execute(sql, args)
                except sqlite3.Error as e:  # never take the allocator down
                    print("decision log error:", e)
        con.close()

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    # ------------------------------------------------------------------ readers (API)
    def decisions_for(self, job_id: str) -> list[dict]:
        con = sqlite3.connect(self.path)
        try:
            rows = con.execute(
                "SELECT decision_id, trigger_type, trigger_seq, sim_time, inputs_json, "
                "candidates_json, excluded_json, chosen_json, latency_us FROM decisions "
                "WHERE run_id=? AND job_id=? ORDER BY decision_id", (self.run_id, job_id)).fetchall()
        finally:
            con.close()
        return [{"decision_id": r[0], "trigger": r[1], "trigger_seq": r[2], "sim_time": r[3],
                 "inputs": orjson.loads(r[4]), "candidates": orjson.loads(r[5]),
                 "excluded": orjson.loads(r[6]), "chosen": orjson.loads(r[7]),
                 "latency_ms": round((r[8] or 0) / 1000, 3)} for r in rows]
