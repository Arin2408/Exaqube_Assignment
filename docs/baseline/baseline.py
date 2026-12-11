"""Baseline allocator: the reference a candidate must beat.

Strategy (deliberately naive, but never sends a crossing command):
  - pick the crane with the shortest queue whose allowed rail range covers the job
  - inbound boxes go to the first free slot in that range (lowest bay, lowest row)
  - no lookahead, no reordering, no explicit relocations, no transfers

It also shows the stream handling a real client needs: ordering by seq,
dropping duplicates, and resuming after a disconnect.

    python baseline/baseline.py --url ws://localhost:7070/stream
"""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

GAP = 2


class Baseline:
    def __init__(self):
        self.last_seq = 0
        self.buffer: dict[int, dict] = {}
        self.cfg: dict = {}
        self.cranes: dict[str, dict] = {}  # id -> {block, bay, status, tasks: {job_id: bay}}
        self.height: dict[tuple, int] = {}  # (block, bay, row) -> boxes + reservations
        self.containers: dict[str, dict] = {}  # id -> slot
        self.jobs: dict[str, dict] = {}  # every open job we know of
        self.pending: dict[str, dict] = {}  # job_id -> job waiting for a crane
        self.assigned: dict[str, tuple] = {}  # job_id -> (crane_id, reserved slot key | None)
        self.sent: dict[str, str] = {}  # cmd_id -> job_id
        self.ids = itertools.count(1)
        self.results = None

    # ---------------------------------------------------------- stream
    def on_message(self, msg: dict) -> list[dict]:
        if msg["type"] == "YARD_SNAPSHOT":
            self.load_snapshot(msg)
            return self.try_assign_all()
        seq = msg.get("seq", 0)
        if seq <= self.last_seq or seq in self.buffer:
            return []  # duplicate
        self.buffer[seq] = msg
        out = []
        while self.last_seq + 1 in self.buffer:
            self.last_seq += 1
            out += self.apply(self.buffer.pop(self.last_seq))
        return out

    def load_snapshot(self, s: dict) -> None:
        self.cfg = s["config"]
        self.last_seq = s["as_of_seq"]
        self.buffer = {k: v for k, v in self.buffer.items() if k > self.last_seq}
        self.height = {}
        self.containers = {}
        for c in s["containers"]:
            sl = c["slot"]
            self.containers[c["id"]] = sl
            k = (sl["block"], sl["bay"], sl["row"])
            self.height[k] = self.height.get(k, 0) + 1
        self.cranes = {c["id"]: {"block": c["block"], "bay": c["bay"], "status": c["status"],
                                 "tasks": {}} for c in s["cranes"]}
        self.jobs = {j["job_id"]: j for j in s["open_jobs"]}
        self.pending = {k: j for k, j in self.jobs.items() if j["status"] == "PENDING"}
        self.assigned = {}
        for j in s["open_jobs"]:
            if j["status"] != "PENDING":
                sl = j.get("slot")
                key = (sl["block"], sl["bay"], sl["row"]) if sl else None
                if key:  # the snapshot's heights don't include reservations
                    self.height[key] = self.height.get(key, 0) + 1
                self.assigned[j["job_id"]] = (j["crane_id"], key)
                bay = sl["bay"] if sl else self.containers[j["container_id"]]["bay"]
                self.cranes[j["crane_id"]]["tasks"][j["job_id"]] = bay

    def apply(self, ev: dict) -> list[dict]:
        t = ev["type"]
        if t == "JOB_REQUEST":
            self.jobs[ev["job_id"]] = ev
            self.pending[ev["job_id"]] = ev
            return self.try_assign(ev)
        if t == "JOB_CANCELLED":
            self.pending.pop(ev["job_id"], None)
            self.unassign(ev["job_id"])
            self.jobs.pop(ev["job_id"], None)
        elif t == "JOB_FAILED":
            if ev.get("job_id"):
                self.unassign(ev["job_id"], back_to_pending=True)
            return self.try_assign_all()
        elif t == "CRANE_POSITION":
            c = self.cranes[ev["crane_id"]]
            c["bay"], c["block"] = round(ev["bay"]), ev["block"]
        elif t == "JOB_DONE":
            self.assigned.pop(ev["job_id"], None)  # a placed box keeps its height
            self._drop_task(ev["job_id"])
            self.jobs.pop(ev["job_id"], None)
            if ev.get("slot"):  # inbound box placed (height was reserved when assigned)
                self.containers[ev["container_id"]] = ev["slot"]
            elif ev.get("from_slot"):  # box left the yard
                sl = ev["from_slot"]
                self.containers.pop(ev["container_id"], None)
                self.height[(sl["block"], sl["bay"], sl["row"])] -= 1
            return self.try_assign_all()
        elif t == "CONTAINER_MOVED":
            old = self.containers.get(ev["container_id"])
            if old:
                k = (old["block"], old["bay"], old["row"])
                self.height[k] -= 1
            sl = ev["slot"]
            self.containers[ev["container_id"]] = sl
            k = (sl["block"], sl["bay"], sl["row"])
            self.height[k] = self.height.get(k, 0) + 1
        elif t == "CRANE_DOWN":
            c = self.cranes[ev["crane_id"]]
            for job_id in ev["returned_jobs"]:
                self.unassign(job_id, back_to_pending=True)
            c["status"], c["tasks"] = "DOWN", {}
            return self.try_assign_all()
        elif t == "CRANE_UP":
            self.cranes[ev["crane_id"]]["status"] = "UP"
            return self.try_assign_all()
        elif t == "CMD_REJECTED" and not ev.get("duplicate"):
            job_id = self.sent.pop(ev["cmd_id"], None)
            print(f"rejected {ev['cmd_id']}: {ev['reason']}")
            if job_id and ev["reason"] not in ("UNKNOWN_JOB", "ALREADY_ASSIGNED"):
                self.unassign(job_id, back_to_pending=True)
        elif t == "CMD_ACCEPTED":
            self.sent.pop(ev["cmd_id"], None)
        elif t == "CLOCK" and ev["sim_time"] % 30 == 0 and self.pending:
            return self.try_assign_all()
        elif t == "RUN_COMPLETE":
            self.results = ev["results"]
        return []

    def unassign(self, job_id: str, back_to_pending: bool = False) -> None:
        crane_id, key = self.assigned.pop(job_id, (None, None))
        if key:
            self.height[key] -= 1
        self._drop_task(job_id)
        if back_to_pending and job_id in self.jobs:
            self.pending[job_id] = self.jobs[job_id]

    def _drop_task(self, job_id: str) -> None:
        for c in self.cranes.values():
            c["tasks"].pop(job_id, None)

    # ---------------------------------------------------------- decisions
    def allowed_range(self, cid: str) -> tuple[int, int]:
        c = self.cranes[cid]
        lo, hi = 1, self.cfg["bays"]
        for oid, o in self.cranes.items():
            if oid == cid or o["block"] != c["block"]:
                continue
            theirs = [o["bay"], *o["tasks"].values()]
            if o["bay"] > c["bay"]:
                hi = min(hi, min(theirs) - GAP)
            else:
                lo = max(lo, max(theirs) + GAP)
        return lo, hi

    def try_assign_all(self) -> list[dict]:
        out = []
        for job in sorted(self.pending.values(), key=lambda j: j["ready_at"]):
            out += self.try_assign(job)
        return out

    def try_assign(self, job: dict) -> list[dict]:
        if job["job_id"] not in self.pending:
            return []
        inbound = job["job_type"] in ("GATE_IN", "DISCHARGE")
        if inbound:
            block = job["block_hint"]
        else:
            slot = self.containers.get(job["container_id"])
            if not slot:
                return []
            block = slot["block"]
        cands = [cid for cid, c in self.cranes.items() if c["block"] == block and c["status"] == "UP"]
        cands.sort(key=lambda cid: len(self.cranes[cid]["tasks"]))
        for cid in cands:
            lo, hi = self.allowed_range(cid)
            c = self.cranes[cid]
            if inbound:
                key = self.first_free(block, lo, hi, job["reefer"])
                if key is None:
                    continue
                bay, slot = key[1], {"block": key[0], "bay": key[1], "row": key[2]}
            else:
                bay, slot, key = self.containers[job["container_id"]]["bay"], None, None
                if not lo <= bay <= hi:
                    continue
            if not (lo <= c["bay"] <= hi):
                continue
            cmd = {"type": "ASSIGN", "cmd_id": f"b{next(self.ids)}", "job_id": job["job_id"],
                   "crane_id": cid}
            if slot:
                cmd["slot"] = slot
                self.height[key] = self.height.get(key, 0) + 1
            c["tasks"][job["job_id"]] = bay
            self.assigned[job["job_id"]] = (cid, key)
            self.sent[cmd["cmd_id"]] = job["job_id"]
            del self.pending[job["job_id"]]
            return [cmd]
        return []

    def first_free(self, block, lo, hi, reefer):
        if reefer:
            hi = min(hi, self.cfg["reefer_max_bay"])
        for bay in range(lo, hi + 1):
            for row in range(1, self.cfg["rows"] + 1):
                k = (block, bay, row)
                if self.height.get(k, 0) < self.cfg["tiers"]:
                    return k
        return None


async def run(url: str) -> None:
    b = Baseline()
    while b.results is None:
        target = url if b.last_seq == 0 and not b.cfg else f"{url}?resume_from={b.last_seq}"
        try:
            async with connect(target, max_size=None) as ws:
                print(f"connected: {target}")
                async for raw in ws:
                    for cmd in b.on_message(json.loads(raw)):
                        await ws.send(json.dumps(cmd))
                    if b.results:
                        break
        except (ConnectionClosed, OSError) as e:
            print(f"connection lost ({e}); resuming from seq {b.last_seq}")
            await asyncio.sleep(0.5)
    print(json.dumps(b.results, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://localhost:7070/stream")
    asyncio.run(run(ap.parse_args().url))
