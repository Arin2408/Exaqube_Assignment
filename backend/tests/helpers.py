"""Small hand-built yards for unit tests."""
from app.config import Settings
from app.core import Core


def make_core(cranes=None, containers=(), jobs=(), now=0):
    """A Core loaded from a hand-written snapshot. Commands are captured, never rejected."""
    sent: list[dict] = []
    core = Core(Settings(), "t", lambda c: sent.append(c) or True)
    if cranes is None:
        cranes = [{"id": f"RTG-{b}{i}", "block": b, "bay": bay, "pos": bay, "status": "UP",
                   "queue": [], "park_bay": None, "transfer_to": None, "transfer_left_s": 0}
                  for b in "ABC" for i, bay in ((1, 8), (2, 32))]
    snap = {"type": "YARD_SNAPSHOT", "as_of_seq": 0, "sim_time": now, "config": {},
            "cranes": list(cranes), "containers": list(containers), "open_jobs": list(jobs)}
    core.on_frame(snap)
    return core, sent


def box(cid, block, bay, row, tier=1, departs_at=10**9, reefer=False):
    return {"id": cid, "slot": {"block": block, "bay": bay, "row": row, "tier": tier},
            "reefer": reefer, "departs_at": departs_at}


def job_req(seq, jid, jtype, container, *, ready_at=0, due_at=None, block_hint="A",
            departs_at=None, reefer=False, sim_time=0):
    ev = {"seq": seq, "type": "JOB_REQUEST", "job_id": jid, "job_type": jtype,
          "container_id": container, "reefer": reefer, "ready_at": ready_at, "due_at": due_at,
          "block_hint": block_hint, "status": "PENDING", "crane_id": None, "sim_time": sim_time}
    if jtype in ("GATE_IN", "DISCHARGE"):
        ev["departs_at"] = departs_at
        ev["slot"] = None
    return ev
