"""Seeded scenario generator. Same name + seed always gives the same scenario."""
from __future__ import annotations

import random

from .engine import BAYS, BLOCKS, REEFER_MAX_BAY, ROWS

PROFILES = {
    # duration, gate jobs, vessel jobs, breakdowns, cancels, dup/reorder rates, disconnect
    "steady": dict(duration_h=8, gate=300, vessel=0, downs=0, cancels=0,
                   dup=0.01, reorder=0.01, disconnect_at_h=None),
    "peak": dict(duration_h=4, gate=200, vessel=250, downs=0, cancels=0,
                 dup=0.01, reorder=0.02, disconnect_at_h=None, gate_rush=True),
    "chaos": dict(duration_h=6, gate=230, vessel=120, downs=3, cancels=20,
                  dup=0.05, reorder=0.05, disconnect_at_h=2),
}

# initial stack heights 0-4; mean about 1.3 tiers, i.e. the yard starts about 26% full
HEIGHT_WEIGHTS = [0.40, 0.20, 0.18, 0.12, 0.10]
REUSE_INBOUND = 0.35  # share of pickups that take a box which arrived earlier in the run
REUSE_MIN_GAP_S = 45 * 60  # ...at least this long after that box's arrival


def generate(name: str, seed: int = 42) -> dict:
    if name not in PROFILES:
        raise ValueError(f"unknown scenario {name!r}; choose from {sorted(PROFILES)}")
    p = PROFILES[name]
    rnd = random.Random(f"{name}:{seed}")
    duration = p["duration_h"] * 3600

    cranes = []
    for b in BLOCKS:
        cranes.append({"id": f"RTG-{b}1", "block": b, "bay": 8})
        cranes.append({"id": f"RTG-{b}2", "block": b, "bay": 32})

    # ---- initial yard
    containers = []
    for b in BLOCKS:
        for bay in range(1, BAYS + 1):
            for row in range(1, ROWS + 1):
                for _ in range(rnd.choices(range(5), HEIGHT_WEIGHTS)[0]):
                    containers.append({
                        "id": f"EXQU{len(containers) + 1:07d}", "block": b, "bay": bay, "row": row,
                        "reefer": bay <= REEFER_MAX_BAY and rnd.random() < 0.3,
                        "departs_at": duration + rnd.randint(3600, 5 * 86400),
                    })
    yard_pool = list(range(len(containers)))
    rnd.shuffle(yard_pool)

    # ---- when each move happens: (time, type, due_at)
    moves = []
    for _ in range(p["gate"]):
        if p.get("gate_rush") and rnd.random() < 0.6:
            t = rnd.randint(int(0.5 * 3600), int(1.5 * 3600))
        else:
            t = rnd.randint(60, duration - 1800)
        moves.append((t, rnd.choice(["GATE_IN", "GATE_OUT"]), None))
    if p["vessel"]:
        arrive, window = int(duration * 0.25), int(duration * 0.6)
        for i in range(p["vessel"]):
            if i < p["vessel"] // 2:  # discharges first, loads later
                t, jtype = arrive + rnd.randint(0, window // 3), "DISCHARGE"
            else:
                t, jtype = arrive + rnd.randint(window // 4, window // 2), "LOAD"
            moves.append((t, jtype, t + rnd.randint(20 * 60, 90 * 60)))
    moves.sort()

    # ---- turn moves into jobs, in time order
    jobs = []
    arrived = []  # inbound jobs whose box could be picked up again later
    for t, jtype, due in moves:
        job = {"id": f"J{len(jobs) + 1:05d}", "type": jtype, "ready_at": t, "due_at": due}
        if jtype in ("GATE_IN", "DISCHARGE"):
            job.update(container_id=f"EXQN{len(jobs) + 1:07d}", reefer=rnd.random() < 0.1,
                       block_hint=rnd.choice(BLOCKS),
                       departs_at=t + rnd.randint(3600, 5 * 86400))
            arrived.append(job)
        else:
            ready = [j for j in arrived if j["ready_at"] <= t - REUSE_MIN_GAP_S]
            if ready and rnd.random() < REUSE_INBOUND:
                src = ready[rnd.randrange(len(ready))]
                arrived.remove(src)
                src["departs_at"] = t  # the yard knows when this box will leave
                src["picked_up"] = True
                job.update(container_id=src["container_id"], reefer=src["reefer"],
                           block_hint=src["block_hint"])
            else:
                box = containers[yard_pool.pop()]
                box["departs_at"] = t
                job.update(container_id=box["id"], reefer=box["reefer"], block_hint=box["block"])
        jobs.append(job)

    timeline = [{"t": j["ready_at"], "kind": "job",
                 "job": {k: v for k, v in j.items() if k != "picked_up"}} for j in jobs]

    # cancel truck jobs, but never a gate-in whose box is picked up again later
    cancellable = [j for j in jobs if j["type"] in ("GATE_IN", "GATE_OUT") and not j.get("picked_up")]
    for j in rnd.sample(cancellable, min(p["cancels"], len(cancellable))):
        timeline.append({"t": j["ready_at"] + rnd.randint(120, 1200), "kind": "cancel",
                         "job_id": j["id"]})

    for i in range(p["downs"]):
        c = rnd.choice(cranes)["id"]
        t = int(duration * (0.2 + 0.25 * i)) + rnd.randint(0, 600)
        fix = rnd.randint(15 * 60, 60 * 60)
        timeline.append({"t": t, "kind": "crane_down", "crane_id": c,
                         "est_up_at": None if i == 0 else t + fix})
        timeline.append({"t": t + fix, "kind": "crane_up", "crane_id": c})

    if p["disconnect_at_h"]:
        timeline.append({"t": int(p["disconnect_at_h"] * 3600), "kind": "disconnect"})

    timeline.sort(key=lambda e: e["t"])
    return {
        "name": name, "seed": seed, "duration_s": duration,
        "delivery": {"duplicate_rate": p["dup"], "reorder_rate": p["reorder"]},
        "cranes": cranes, "containers": containers, "timeline": timeline,
    }
