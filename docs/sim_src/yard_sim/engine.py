"""Yard simulation engine: state, rules and crane physics.

Everything here is synchronous and deterministic for a given scenario + seed.
The server drives it one simulated second at a time and turns emitted events
into WebSocket messages.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Callable, Optional

log = logging.getLogger("yard-sim")

BLOCKS = ["A", "B", "C"]
BAYS = 40
ROWS = 6
TIERS = 5
REEFER_MAX_BAY = 8
MIN_GAP = 2  # bays between cranes in one block
TRANSFER_ENTRY_BAY = 1  # cranes enter a block from the transfer lane at bay 1

GANTRY_S_PER_BAY = 6
PICK_PLACE_S = 90
PER_TIER_DUG_S = 15
RELOCATE_S = 60  # pick + place; gantry travel comes on top
TRANSFER_S = 8 * 60
TRUCK_SLA_S = 30 * 60
RETRY_MISSING_BOX_S = 10 * 60  # retrieval of a box that has not arrived yet

TRUCK_TYPES = {"GATE_IN", "GATE_OUT"}
INBOUND_TYPES = {"GATE_IN", "DISCHARGE"}
OPEN = ("PENDING", "ASSIGNED", "STARTED")


@dataclass
class Container:
    id: str
    block: str
    bay: int
    row: int
    reefer: bool
    departs_at: int
    size: int = 20


@dataclass
class Job:
    id: str
    type: str
    container_id: str
    reefer: bool
    ready_at: int
    due_at: Optional[int]
    block_hint: str
    departs_at: Optional[int] = None  # for inbound boxes
    status: str = "PENDING"  # PENDING, ASSIGNED, STARTED, DONE, CANCELLED
    crane_id: Optional[str] = None
    slot: Optional[dict] = None
    done_at: Optional[int] = None
    requested_wall: Optional[float] = None  # set by the server on first delivery
    first_cmd_wall: Optional[float] = None

    @property
    def inbound(self) -> bool:
        return self.type in INBOUND_TYPES


@dataclass
class Task:
    """One item in a crane queue: a job or an explicit relocation."""
    kind: str  # "JOB" or "RELOCATE"
    bay: int  # where the crane must be for the next phase
    job_id: Optional[str] = None
    container_id: Optional[str] = None
    to_slot: Optional[dict] = None
    to_bay: Optional[int] = None  # relocation destination, committed until placed
    started: bool = False
    phases: list = field(default_factory=list)  # [label, seconds, action]


@dataclass
class Crane:
    id: str
    block: str
    pos: float
    status: str = "UP"  # UP or DOWN
    queue: list = field(default_factory=list)  # list[Task]
    transfer_left: int = 0
    transfer_to: Optional[str] = None
    park_bay: Optional[int] = None
    busy_s: int = 0
    travel_bays: float = 0.0

    @property
    def bay(self) -> int:
        return int(round(self.pos))

    def committed_bays(self) -> list[int]:
        """Every bay this crane is at or has promised to visit."""
        bays = [self.bay]
        for t in self.queue:
            bays.append(t.bay)
            if t.to_bay is not None:
                bays.append(t.to_bay)
        if self.park_bay is not None:
            bays.append(self.park_bay)
        return bays


class Yard:
    def __init__(self, scenario: dict, emit: Callable[[dict], None]):
        self.emit = emit
        self.scenario = scenario
        self.t = 0
        self.duration = scenario["duration_s"]
        self.containers: dict[str, Container] = {}
        self.stacks: dict[tuple, list[str]] = {}  # (block, bay, row) -> bottom..top
        self.reserved: dict[tuple, int] = {}
        self.jobs: dict[str, Job] = {}
        self.cranes: dict[str, Crane] = {}
        self.cmd_results: dict[str, dict] = {}  # cmd_id -> the ack/reject we sent
        self.rejections = 0
        self.relocations = 0
        self.skipped_jobs: list[str] = []
        self.latencies_ms: list[float] = []
        self.finished = False

        for b in BLOCKS:
            for bay in range(1, BAYS + 1):
                for row in range(1, ROWS + 1):
                    self.stacks[(b, bay, row)] = []
        for c in scenario["containers"]:
            box = Container(**c)
            self.containers[box.id] = box
            self.stacks[(box.block, box.bay, box.row)].append(box.id)
        for cr in scenario["cranes"]:
            self.cranes[cr["id"]] = Crane(id=cr["id"], block=cr["block"], pos=float(cr["bay"]))
        self.timeline: dict[int, list[dict]] = {}
        for ev in scenario["timeline"]:
            self._schedule(ev["t"], ev)

    def _schedule(self, t: int, ev: dict) -> None:
        self.timeline.setdefault(t, []).append(ev)

    # ------------------------------------------------------------ views
    def snapshot(self) -> dict:
        return {
            "type": "YARD_SNAPSHOT",
            "sim_time": self.t,
            "config": {
                "blocks": BLOCKS, "bays": BAYS, "rows": ROWS, "tiers": TIERS,
                "reefer_max_bay": REEFER_MAX_BAY, "min_gap_bays": MIN_GAP,
                "transfer_entry_bay": TRANSFER_ENTRY_BAY,
            },
            "cranes": [self._crane_view(c) for c in self.cranes.values()],
            "containers": [
                {"id": c.id, "slot": self._slot_of(c), "size": c.size,
                 "reefer": c.reefer, "departs_at": c.departs_at}
                for c in self.containers.values()
            ],
            "open_jobs": [self._job_view(j) for j in self.jobs.values() if j.status in OPEN],
        }

    def _crane_view(self, c: Crane) -> dict:
        queue = []
        for t in c.queue:
            if t.kind == "JOB":
                queue.append(t.job_id)
            else:
                queue.append({"relocate": t.container_id, "to_slot": t.to_slot})
        return {"id": c.id, "block": c.block, "bay": c.bay, "pos": round(c.pos, 2),
                "status": c.status, "queue": queue, "park_bay": c.park_bay,
                "transfer_to": c.transfer_to, "transfer_left_s": c.transfer_left}

    def _job_view(self, j: Job) -> dict:
        d = {"job_id": j.id, "job_type": j.type, "container_id": j.container_id,
             "size": 20, "reefer": j.reefer, "ready_at": j.ready_at,
             "due_at": j.due_at, "block_hint": j.block_hint, "status": j.status,
             "crane_id": j.crane_id}
        if j.inbound:
            d["departs_at"] = j.departs_at
            d["slot"] = j.slot  # the reserved slot once assigned
        return d

    def _slot_of(self, c: Container) -> dict:
        stack = self.stacks[(c.block, c.bay, c.row)]
        return {"block": c.block, "bay": c.bay, "row": c.row,
                "tier": stack.index(c.id) + 1}

    # ------------------------------------------------------------ commands
    def handle_command(self, cmd, wall_now: float) -> None:
        """Apply one allocator command. Never raises: bad input is rejected."""
        try:
            self._handle_command(cmd, wall_now)
        except Exception:  # a bug or odd input must never drop the client
            log.exception("command failed: %r", cmd)
            cmd_id = cmd.get("cmd_id") if isinstance(cmd, dict) else None
            self._reject(cmd if isinstance(cmd, dict) else {},
                         "BAD_COMMAND", str(cmd_id) if cmd_id is not None else None)

    def _handle_command(self, cmd: dict, wall_now: float) -> None:
        cmd_id = cmd.get("cmd_id")
        if not isinstance(cmd_id, str) or not cmd_id:
            self._reject(cmd, "BAD_COMMAND", None)
            return
        if cmd_id in self.cmd_results:
            # retries are safe: repeat the original answer, change nothing
            self.emit({**self.cmd_results[cmd_id], "duplicate": True, "sim_time": self.t})
            return
        for key in ("job_id", "crane_id", "container_id", "to_block"):
            if key in cmd and not isinstance(cmd[key], str):
                self._reject(cmd, "BAD_COMMAND", cmd_id)
                return

        job = self.jobs.get(cmd.get("job_id")) if cmd.get("job_id") else None
        if job and job.first_cmd_wall is None and job.requested_wall is not None:
            job.first_cmd_wall = wall_now
            self.latencies_ms.append((wall_now - job.requested_wall) * 1000)

        handler = {
            "ASSIGN": self._cmd_assign, "RELOCATE": self._cmd_relocate,
            "REORDER": self._cmd_reorder, "UNASSIGN": self._cmd_unassign,
            "PARK": self._cmd_park, "TRANSFER": self._cmd_transfer,
        }.get(cmd.get("type"))
        if handler is None:
            self._reject(cmd, "UNKNOWN_COMMAND", cmd_id)
            return
        reason = handler(cmd)
        if reason:
            self._reject(cmd, reason, cmd_id)
        else:
            ack = {"type": "CMD_ACCEPTED", "cmd_id": cmd_id, "command": cmd["type"]}
            self.cmd_results[cmd_id] = ack
            self.emit({**ack, "sim_time": self.t})

    def _reject(self, cmd: dict, reason: str, cmd_id: Optional[str]) -> None:
        self.rejections += 1
        command = cmd.get("type") if isinstance(cmd.get("type"), str) else None
        rej = {"type": "CMD_REJECTED", "cmd_id": cmd_id, "command": command, "reason": reason}
        if cmd_id:
            self.cmd_results[cmd_id] = rej
        self.emit({**rej, "sim_time": self.t})

    def _usable_crane(self, crane_id) -> tuple[Optional[Crane], Optional[str]]:
        c = self.cranes.get(crane_id)
        if c is None:
            return None, "UNKNOWN_CRANE"
        if c.status == "DOWN":
            return None, "CRANE_DOWN"
        if c.transfer_left > 0:
            return None, "CRANE_BUSY"
        return c, None

    def _rail_neighbours(self, block: str, exclude: str):
        """(position, committed bays) of every crane on block's rail, including
        one still in the transfer lane on its way in (it arrives at bay 1)."""
        for o in self.cranes.values():
            if o.id == exclude:
                continue
            if o.transfer_left > 0:
                if o.transfer_to == block:
                    yield float(TRANSFER_ENTRY_BAY), [TRANSFER_ENTRY_BAY]
            elif o.block == block:
                yield o.pos, o.committed_bays()

    def _crossing_ok(self, crane: Crane, extra_bays: list[int],
                     replace_queue: Optional[list[int]] = None) -> bool:
        """Committed-range rule: a crane's committed bays must stay MIN_GAP clear
        of each neighbour's committed range, without changing their order."""
        if replace_queue is None:
            mine = crane.committed_bays() + extra_bays
        else:
            mine = [crane.bay] + replace_queue + extra_bays
        lo, hi = min(mine), max(mine)
        for pos, theirs in self._rail_neighbours(crane.block, crane.id):
            if pos > crane.pos:
                if hi > min(theirs) - MIN_GAP:
                    return False
            elif lo < max(theirs) + MIN_GAP:
                return False
        return True

    def _slot_ok(self, slot, reefer: bool) -> Optional[str]:
        if not isinstance(slot, dict):
            return "SLOT_INVALID"
        bay, row = slot.get("bay"), slot.get("row")
        if (not isinstance(bay, int) or isinstance(bay, bool)
                or not isinstance(row, int) or isinstance(row, bool)):
            return "SLOT_INVALID"
        key = (slot.get("block"), bay, row)
        if key not in self.stacks:
            return "SLOT_INVALID"
        if reefer and bay > REEFER_MAX_BAY:
            return "SLOT_INVALID"
        if len(self.stacks[key]) + self.reserved.get(key, 0) >= TIERS:
            return "SLOT_INVALID"
        return None

    def _box_committed(self, box_id: str) -> bool:
        """True if an open job or a queued relocation already involves this box."""
        for j in self.jobs.values():
            if j.container_id == box_id and j.status in ("ASSIGNED", "STARTED"):
                return True
        return any(t.kind == "RELOCATE" and t.container_id == box_id
                   for c in self.cranes.values() for t in c.queue)

    def _reserve(self, slot: dict) -> dict:
        key = (slot["block"], slot["bay"], slot["row"])
        self.reserved[key] = self.reserved.get(key, 0) + 1
        return {"block": key[0], "bay": key[1], "row": key[2]}

    def _unreserve(self, slot: Optional[dict]) -> None:
        if slot:
            key = (slot["block"], slot["bay"], slot["row"])
            self.reserved[key] = max(0, self.reserved.get(key, 0) - 1)

    def _cmd_assign(self, cmd: dict) -> Optional[str]:
        job = self.jobs.get(cmd.get("job_id"))
        if job is None or job.status in ("DONE", "CANCELLED"):
            return "UNKNOWN_JOB"
        if job.status != "PENDING":
            return "ALREADY_ASSIGNED"
        crane, err = self._usable_crane(cmd.get("crane_id"))
        if err:
            return err
        if job.inbound:
            slot = cmd.get("slot")
            err = self._slot_ok(slot, job.reefer)
            if err:
                return err
            if slot["block"] != crane.block:
                return "WRONG_BLOCK"
            bay = slot["bay"]
        else:
            box = self.containers.get(job.container_id)
            if box is None:
                return "UNKNOWN_JOB"
            if box.block != crane.block:
                return "WRONG_BLOCK"
            if self._box_committed(box.id):
                return "BOX_COMMITTED"
            bay = box.bay
        if not self._crossing_ok(crane, [bay]):
            return "CROSSING"
        if job.inbound:
            job.slot = self._reserve(slot)
        job.status, job.crane_id = "ASSIGNED", crane.id
        crane.park_bay = None
        crane.queue.append(Task(kind="JOB", job_id=job.id, bay=bay))
        return None

    def _cmd_relocate(self, cmd: dict) -> Optional[str]:
        crane, err = self._usable_crane(cmd.get("crane_id"))
        if err:
            return err
        box = self.containers.get(cmd.get("container_id"))
        if box is None:
            return "UNKNOWN_CONTAINER"
        slot = cmd.get("to_slot")
        err = self._slot_ok(slot, box.reefer)
        if err:
            return err
        if box.block != crane.block or slot["block"] != crane.block:
            return "WRONG_BLOCK"
        if (slot["bay"], slot["row"]) == (box.bay, box.row):
            return "SLOT_INVALID"
        if self._box_committed(box.id):
            return "BOX_COMMITTED"
        if not self._crossing_ok(crane, [box.bay, slot["bay"]]):
            return "CROSSING"
        crane.park_bay = None
        crane.queue.append(Task(kind="RELOCATE", bay=box.bay, container_id=box.id,
                                to_slot=self._reserve(slot), to_bay=slot["bay"]))
        return None

    def _cmd_reorder(self, cmd: dict) -> Optional[str]:
        crane, err = self._usable_crane(cmd.get("crane_id"))
        if err:
            return err
        ids = cmd.get("job_ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return "BAD_COMMAND"
        pending = [t for t in crane.queue if not t.started and t.kind == "JOB"]
        if sorted(ids) != sorted(t.job_id for t in pending):
            return "QUEUE_MISMATCH"
        by_id = {t.job_id: t for t in pending}
        started = [t for t in crane.queue if t.started]
        relocs = [t for t in crane.queue if not t.started and t.kind == "RELOCATE"]
        crane.queue = started + relocs + [by_id[i] for i in ids]
        return None

    def _cmd_unassign(self, cmd: dict) -> Optional[str]:
        job = self.jobs.get(cmd.get("job_id"))
        if job is None:
            return "UNKNOWN_JOB"
        if job.status != "ASSIGNED":
            return "NOT_UNASSIGNABLE"
        crane = self.cranes[job.crane_id]
        crane.queue = [t for t in crane.queue if t.job_id != job.id]
        self._release_job(job)
        return None

    def _cmd_park(self, cmd: dict) -> Optional[str]:
        crane, err = self._usable_crane(cmd.get("crane_id"))
        if err:
            return err
        if crane.queue:
            return "CRANE_BUSY"
        bay = cmd.get("bay")
        if not isinstance(bay, int) or isinstance(bay, bool) or not 1 <= bay <= BAYS:
            return "BAY_INVALID"
        if not self._crossing_ok(crane, [bay]):
            return "CROSSING"
        crane.park_bay = bay
        return None

    def _cmd_transfer(self, cmd: dict) -> Optional[str]:
        crane, err = self._usable_crane(cmd.get("crane_id"))
        if err:
            return err
        to = cmd.get("to_block")
        if to not in BLOCKS or to == crane.block:
            return "BLOCK_INVALID"
        if crane.queue:
            return "CRANE_BUSY"
        working = [c for c in self.cranes.values() if c.status == "UP" and (
            (c.block == to and c.transfer_left == 0) or c.transfer_to == to)]
        if len(working) >= 3:
            return "BLOCK_FULL"
        # the entry bay must stay clear of every crane already on (or heading to) that rail
        for _, theirs in self._rail_neighbours(to, crane.id):
            if min(theirs) < TRANSFER_ENTRY_BAY + MIN_GAP:
                return "CROSSING"
        crane.transfer_left = TRANSFER_S
        crane.transfer_to = to
        crane.park_bay = None
        return None

    # ------------------------------------------------------------ job helpers
    def _release_job(self, job: Job) -> None:
        self._unreserve(job.slot)
        job.status, job.crane_id, job.slot = "PENDING", None, None

    def _release_task(self, task: Task) -> Optional[str]:
        """Undo a task that will not finish; returns a job id put back to PENDING."""
        if task.kind == "JOB":
            job = self.jobs[task.job_id]
            if job.status in ("ASSIGNED", "STARTED"):
                self._release_job(job)
                return job.id
        else:
            self._unreserve(task.to_slot)
        return None

    def _fail_job(self, c: Crane, task: Task, reason: str) -> None:
        job_id = self._release_task(task)
        self.emit({"type": "JOB_FAILED", "job_id": job_id, "crane_id": c.id,
                   "reason": reason, "sim_time": self.t})

    # ------------------------------------------------------------ simulation
    def step(self) -> None:
        """Advance one simulated second."""
        for ev in self.timeline.pop(self.t, []):
            self._scripted(ev)
        for c in self.cranes.values():
            self._advance_crane(c)
        self.emit({"type": "CLOCK", "sim_time": self.t})
        if self.t >= self.duration and not self.finished:
            open_jobs = [j for j in self.jobs.values() if j.status in OPEN]
            if not open_jobs or self.t >= self.duration + 3600:
                self.finished = True
                self.emit({"type": "RUN_COMPLETE", "sim_time": self.t, "results": self.results()})
        self.t += 1

    def _scripted(self, ev: dict) -> None:
        kind = ev["kind"]
        if kind == "job":
            j = Job(**ev["job"])
            if not j.inbound and j.container_id not in self.containers:
                # the box is still arriving: try again later, give up at the end of the run
                if self.t + RETRY_MISSING_BOX_S < self.duration:
                    self._schedule(self.t + RETRY_MISSING_BOX_S, ev)
                else:
                    self.skipped_jobs.append(j.id)
                    log.info("skipped %s: box %s never arrived", j.id, j.container_id)
                return
            j.ready_at = max(j.ready_at, self.t)
            self.jobs[j.id] = j
            self.emit({"type": "JOB_REQUEST", **self._job_view(j)})
        elif kind == "cancel":
            j = self.jobs.get(ev["job_id"])
            if j is None or j.status in ("STARTED", "DONE", "CANCELLED"):
                return
            if j.crane_id:
                crane = self.cranes[j.crane_id]
                crane.queue = [t for t in crane.queue if t.job_id != j.id]
                self._release_job(j)
            j.status = "CANCELLED"
            self.emit({"type": "JOB_CANCELLED", "job_id": j.id, "sim_time": self.t})
        elif kind == "crane_down":
            c = self.cranes[ev["crane_id"]]
            if c.status == "DOWN":
                return
            c.status = "DOWN"
            returned = [jid for t in c.queue if (jid := self._release_task(t))]
            c.queue, c.park_bay = [], None
            self.emit({"type": "CRANE_DOWN", "crane_id": c.id, "bay": c.bay,
                       "est_up_at": ev.get("est_up_at"), "returned_jobs": returned,
                       "sim_time": self.t})
        elif kind == "crane_up":
            c = self.cranes[ev["crane_id"]]
            if c.status == "UP":
                return
            c.status = "UP"
            self.emit({"type": "CRANE_UP", "crane_id": c.id, "sim_time": self.t})
        elif kind == "disconnect":
            self.emit({"type": "_DISCONNECT"})  # internal: the server drops the socket

    def _advance_crane(self, c: Crane) -> None:
        if c.status == "DOWN":
            return
        if c.transfer_left > 0:
            c.transfer_left -= 1
            c.busy_s += 1
            if c.transfer_left == 0:
                c.block, c.pos, c.transfer_to = c.transfer_to, float(TRANSFER_ENTRY_BAY), None
                self.emit({"type": "CRANE_POSITION", "crane_id": c.id, "block": c.block,
                           "bay": c.bay, "moving": False, "sim_time": self.t})
            return
        if c.queue:
            target = c.queue[0].bay
        elif c.park_bay is not None:
            target = c.park_bay
        else:
            return
        if abs(c.pos - target) > 1e-6:
            self._move(c, target)
            return
        if not c.queue:
            c.park_bay = None  # arrived at the park bay
            return

        c.busy_s += 1
        task = c.queue[0]
        if not task.started and not self._start_task(c, task):
            c.queue.pop(0)
            return
        phase = task.phases[0]
        phase[1] -= 1
        if phase[1] > 0:
            return
        task.phases.pop(0)
        ok = phase[2]() is not False  # an action returns False to abort the task
        if not ok:
            c.queue.pop(0)
        elif not task.phases:
            c.queue.pop(0)

    def _move(self, c: Crane, target: int) -> None:
        step = 1.0 / GANTRY_S_PER_BAY
        new = c.pos + math.copysign(min(step, abs(target - c.pos)), target - c.pos)
        for o in self.cranes.values():
            if o.id != c.id and o.block == c.block and o.transfer_left == 0:
                if abs(new - o.pos) < MIN_GAP - 1e-6 and abs(new - o.pos) < abs(c.pos - o.pos):
                    return  # physically blocked, wait
        c.travel_bays += abs(new - c.pos)
        c.busy_s += 1
        c.pos = new
        if self.t % 2 == 0 or abs(c.pos - target) < 1e-6:
            self.emit({"type": "CRANE_POSITION", "crane_id": c.id, "block": c.block,
                       "bay": round(c.pos, 2), "moving": abs(c.pos - target) > 1e-6,
                       "sim_time": self.t})

    def _start_task(self, c: Crane, task: Task) -> bool:
        """Set up a task's phases when the crane reaches it. False = task dropped."""
        task.started = True
        box_id = task.container_id if task.kind == "RELOCATE" else self.jobs[task.job_id].container_id
        box = self.containers.get(box_id)

        if task.kind == "RELOCATE":
            stack = self.stacks[(box.block, box.bay, box.row)] if box else []
            if not box or box.bay != task.bay or stack[-1] != box.id:
                self._release_task(task)
                self.emit({"type": "RELOCATE_FAILED", "crane_id": c.id,
                           "container_id": task.container_id,
                           "reason": "NOT_ON_TOP" if box and box.bay == task.bay else "BOX_MOVED",
                           "sim_time": self.t})
                return False
            # pick here, carry along the rail to the destination bay, place there
            task.phases = [["pick", RELOCATE_S // 2, lambda: None],
                           ["carry", 1, lambda: self._carry(task)],
                           ["place", RELOCATE_S // 2, lambda: self._finish_relocate(box, task)]]
            return True

        job = self.jobs[task.job_id]
        if job.inbound:
            job.status = "STARTED"
            self.emit({"type": "JOB_STARTED", "job_id": job.id, "crane_id": c.id, "sim_time": self.t})
            task.phases = [["place", PICK_PLACE_S, lambda: self._finish_job(c, job)]]
            return True

        if not box or box.bay != task.bay:
            self._fail_job(c, task, "BOX_MOVED")
            return False
        stack = self.stacks[(box.block, box.bay, box.row)]
        above = stack[stack.index(box.id) + 1:]
        if self._dig_space(box) < len(above):
            self._fail_job(c, task, "NO_DIG_SPACE")
            return False
        job.status = "STARTED"
        self.emit({"type": "JOB_STARTED", "job_id": job.id, "crane_id": c.id, "sim_time": self.t})
        phases = [["auto_dig", RELOCATE_S, lambda b=blocker: self._auto_dig(c, task, b)]
                  for blocker in reversed(above)]
        phases.append(["pick", PICK_PLACE_S + PER_TIER_DUG_S * len(above),
                       lambda: self._finish_job(c, job)])
        task.phases = phases
        return True

    def _carry(self, task: Task) -> None:
        task.bay = task.to_bay  # the crane now travels to the destination bay
        task.to_bay = None

    def _dig_space(self, box: Container) -> int:
        free = 0
        for row in range(1, ROWS + 1):
            if row != box.row:
                key = (box.block, box.bay, row)
                free += max(0, TIERS - len(self.stacks[key]) - self.reserved.get(key, 0))
        return free

    def _auto_dig(self, c: Crane, task: Task, blocker_id: str):
        """Naive digging: move the blocker to the lowest other stack in the same bay."""
        b = self.containers[blocker_id]
        options = []
        for row in range(1, ROWS + 1):
            key = (b.block, b.bay, row)
            h = len(self.stacks[key]) + self.reserved.get(key, 0)
            if row != b.row and h < TIERS:
                options.append((h, row))
        if not options:  # space was taken while digging
            self._fail_job(c, task, "NO_DIG_SPACE")
            return False
        _, row = min(options)
        self.stacks[(b.block, b.bay, b.row)].remove(b.id)
        b.row = row
        self.stacks[(b.block, b.bay, row)].append(b.id)
        self.relocations += 1
        self.emit({"type": "CONTAINER_MOVED", "container_id": b.id, "slot": self._slot_of(b),
                   "reason": "AUTO_DIG", "sim_time": self.t})
        return True

    def _finish_relocate(self, box: Container, task: Task) -> None:
        dest = task.to_slot
        self._unreserve(dest)
        self.stacks[(box.block, box.bay, box.row)].remove(box.id)
        box.bay, box.row = dest["bay"], dest["row"]
        self.stacks[(dest["block"], dest["bay"], dest["row"])].append(box.id)
        self.relocations += 1
        self.emit({"type": "CONTAINER_MOVED", "container_id": box.id, "slot": self._slot_of(box),
                   "reason": "RELOCATE", "sim_time": self.t})

    def _finish_job(self, c: Crane, job: Job) -> None:
        if job.inbound:
            s = job.slot
            self._unreserve(s)
            box = Container(id=job.container_id, block=s["block"], bay=s["bay"], row=s["row"],
                            reefer=job.reefer, departs_at=job.departs_at or 10**9)
            self.containers[box.id] = box
            self.stacks[(s["block"], s["bay"], s["row"])].append(box.id)
            slot, from_slot = self._slot_of(box), None
        else:
            box = self.containers[job.container_id]
            from_slot = self._slot_of(box)
            del self.containers[job.container_id]
            self.stacks[(box.block, box.bay, box.row)].remove(box.id)
            slot = None
        job.status, job.done_at = "DONE", self.t
        self.emit({"type": "JOB_DONE", "job_id": job.id, "crane_id": c.id,
                   "container_id": job.container_id, "slot": slot, "from_slot": from_slot,
                   "sim_time": self.t})

    # ------------------------------------------------------------ scoring
    def results(self) -> dict:
        end = self.t
        t_late = v_late = 0.0
        turns = []
        done = late_trucks = 0
        for j in self.jobs.values():
            if j.status == "CANCELLED":
                continue
            finish = j.done_at if j.done_at is not None else end
            done += j.status == "DONE"
            if j.type in TRUCK_TYPES:
                turn = finish - j.ready_at
                turns.append(turn)
                over = max(0, turn - TRUCK_SLA_S)
                t_late += over / 60
                late_trucks += over > 0
            elif j.due_at is not None:
                v_late += max(0, finish - j.due_at) / 60
        lat = sorted(self.latencies_ms)

        def pct(p):
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 1) if lat else None

        cost = 1 * t_late + 5 * v_late + 2 * self.relocations + 50 * self.rejections
        span = max(1, end)
        return {
            "scenario": self.scenario["name"],
            "seed": self.scenario["seed"],
            "sim_seconds": end,
            "cost": round(cost, 1),
            "components": {
                "truck_minutes_late": round(t_late, 1),
                "vessel_minutes_late": round(v_late, 1),
                "relocations": self.relocations,
                "rejected_commands": self.rejections,
            },
            "jobs_total": sum(1 for j in self.jobs.values() if j.status != "CANCELLED"),
            "jobs_done": done,
            "jobs_skipped": len(self.skipped_jobs),
            "avg_truck_turn_min": round(sum(turns) / len(turns) / 60, 1) if turns else None,
            "trucks_within_sla_pct": round(100 * (1 - late_trucks / len(turns)), 1) if turns else None,
            "crane_utilisation_pct": {c.id: round(100 * c.busy_s / span, 1) for c in self.cranes.values()},
            "crane_travel_bays": {c.id: round(c.travel_bays, 1) for c in self.cranes.values()},
            "decision_latency_ms": {"p50": pct(0.5), "p99": pct(0.99), "samples": len(lat)},
        }
