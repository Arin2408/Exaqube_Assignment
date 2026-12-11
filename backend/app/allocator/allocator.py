"""Greedy weighted insertion with validation.

For one job:
  1. candidate cranes: UP, not in transfer, not held (unless pinned there); outbound jobs
     only in the box's block, inbound jobs in any block;
  2. each crane's *allowed interval* (how far its committed range may grow, R1);
  3. inbound: the best few slots inside that interval (rules/placement);
  4. score every (crane, slot, position) in points: lateness delta + relocations +
     small tie-breakers; positions are "append" or "EDD insert" (ASSIGN + REORDER);
  5. walk the sorted list; the first option the validator accepts is sent;
  6. nothing feasible -> BLOCKED with the most common reason; retried when state changes.

Deterministic: no randomness, sim time only, stable sort keys.
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass, field

from ..commands import CommandTracker
from ..model.cranes import Crane
from ..model.jobs import Job
from ..model.state import State
from ..rules.crossing import RailCrane, allowed_interval, check_bays
from ..rules.placement import HORIZON_S, slot_candidates
from ..rules.timing import (BLOCKS, ROWS, TIERS, lateness_cost, pick_s, place_s,
                            relocate_s, travel_s)
from .. import validator as V
from .scoring import (HINT_PENALTY, RELOC_POINTS, REORDER_THRESHOLD, W_BAL, W_ETA, W_REACH,
                      W_TRAVEL, NewItem, last_bay, queue_schedule, schedule_cost,
                      schedule_travel)

log = logging.getLogger("allocator")

SLOTS_PER_CRANE = 3
REBALANCE_GAP_S = 300.0  # queued-work difference between neighbours that triggers a hand-over


@dataclass
class Option:
    crane_id: str
    slot: tuple | None
    position: int | None  # None = append; else index among unstarted jobs (needs REORDER)
    cost: float
    breakdown: dict
    eta: float
    order: list[str] | None = None
    digahead: list[tuple[str, tuple]] = field(default_factory=list)  # (box, dest stack)

    def label(self) -> str:
        s = f"{self.crane_id}"
        if self.slot:
            s += f" slot {self.slot[0]}-{self.slot[1]:02d}-{self.slot[2]}"
        s += " append" if self.position is None else f" pos {self.position + 1}"
        return s

    def view(self) -> dict:
        return {"crane": self.crane_id,
                "slot": list(self.slot) if self.slot else None,
                "position": "append" if self.position is None else self.position + 1,
                "cost": round(self.cost, 2), "eta": round(self.eta, 1),
                "breakdown": {k: round(v, 2) for k, v in self.breakdown.items()},
                "digahead": [[b, list(k)] for b, k in self.digahead]}


class Allocator:
    def __init__(self, state: State, tracker: CommandTracker, *, start_margin_s: float,
                 log_decision=lambda d: None) -> None:
        self.state = state
        self.tracker = tracker
        self.start_margin_s = start_margin_s
        self.log_decision = log_decision
        self.decision_seq = 0
        self.blocked_since: dict[str, float] = {}
        self.last_reorder_check = -1e9
        self.trigger_seq: int | None = None  # seq of the event being handled (for the log)

    # ================================================================ public entry points
    def on_job(self, job_id: str, trigger: str = "JOB_REQUEST") -> bool:
        """Plan one unassigned job now. Returns True if a command was sent."""
        job = self.state.jobs.get(job_id)
        if job is None or not job.unassigned:
            return False
        t0 = time.perf_counter_ns()
        options, excluded, inputs = self._options(job)
        chosen = None
        failed: set[int] = set()
        for opt in options:
            v = self._validate(job, opt)
            if v is None:
                chosen = opt
                break
            failed.add(id(opt))
            excluded.append({"option": opt.label(), "reason": str(v)})
        self.decision_seq += 1
        did = self.decision_seq
        if chosen is not None:
            self._send(job, chosen, did)
            job.eta = chosen.eta
            self.blocked_since.pop(job.id, None)
        else:
            # every distinct reason, most common first: "A2 is down" alone hides that A1
            # cannot reach past it
            reasons = Counter(e["reason"] for e in excluded)
            detail = "; ".join(r for r, _ in reasons.most_common(3)) or "NO_CANDIDATE: no crane"
            job.state, job.blocked_reason = "BLOCKED", detail
            self.blocked_since.setdefault(job.id, self.state.now)
            self.state.dirty.jobs.add(job.id)
        latency_us = (time.perf_counter_ns() - t0) // 1000
        self.log_decision({
            "decision_id": did, "trigger_type": trigger, "trigger_seq": self.trigger_seq,
            "job_id": job.id, "sim_time": self.state.now, "inputs": inputs,
            "candidates": [o.view() for o in self._per_crane(options, chosen, failed)],
            "excluded": excluded[:20],
            "chosen": chosen.view() if chosen else {"blocked": job.blocked_reason},
            "latency_us": latency_us,
        })
        return chosen is not None

    @staticmethod
    def _per_crane(options: list, chosen, failed: set, n: int = 3) -> list:
        """For the log and the console: the best safe option of each crane (the chosen one
        for its crane), cheapest first. "Why this crane and not that one" is the question an
        operator asks; three slots on the same crane don't answer it."""
        out, seen = [], set()
        for o in options:
            if id(o) in failed or o.crane_id in seen:
                continue
            if chosen is not None and o.crane_id == chosen.crane_id:
                o = chosen
            seen.add(o.crane_id)
            out.append(o)
            if len(out) == n:
                break
        return out

    def retry_blocked(self, trigger: str = "RETRY") -> int:
        """Try every unassigned job again, most urgent first."""
        jobs = [j for j in self.state.jobs.values() if j.unassigned]
        jobs.sort(key=lambda j: (not j.prioritised, j.deadline - (j.weight - 1) * 600, j.id))
        sent = 0
        for j in jobs:
            if self.on_job(j.id, trigger):
                sent += 1
        if any(j.state == "BLOCKED" for j in jobs):
            self.unblock_by_parking()
        return sent

    # ================================================================ candidates
    def _eligible_cranes(self, job: Job) -> tuple[list[Crane], list[dict]]:
        s = self.state
        excluded = []
        if job.inbound:
            blocks = list(BLOCKS)
        else:
            box = s.yard.containers.get(job.container_id)
            if box is None or box.key is None:
                return [], [{"option": "any", "reason": "NO_BOX: box not in the yard"}]
            blocks = [box.key[0]]
        out = []
        for c in sorted(s.cranes.values(), key=lambda c: c.id):
            if job.pinned_to and c.id != job.pinned_to:
                continue
            if c.block not in blocks and not c.transfer_to:
                continue
            if c.status == "DOWN":
                excluded.append({"option": c.id, "reason": f"CRANE_DOWN: {c.id} is broken down"})
            elif c.transfer_to is not None:
                excluded.append({"option": c.id, "reason": f"CRANE_BUSY: {c.id} is transferring"})
            elif c.block not in blocks:
                continue
            elif c.held and job.pinned_to != c.id:
                excluded.append({"option": c.id, "reason": f"HELD: {c.id} is on hold"})
            else:
                out.append(c)
        return out, excluded

    def _committed_sets(self) -> tuple[set, set]:
        """Stacks we must not place on (a box there has work queued) and bays where an
        automatic dig may soon land boxes in any stack."""
        s = self.state
        avoid_stacks, avoid_bays = set(), set()
        for c in s.cranes.values():
            for t in c.queue:
                if t.kind == "RELOCATE":
                    box = s.yard.containers.get(t.container_id or "")
                    if box and box.key:
                        avoid_stacks.add(box.key)
                elif t.job_id:
                    j = s.jobs.get(t.job_id)
                    if j and not j.inbound:
                        box = s.yard.containers.get(j.container_id)
                        if box and box.key:
                            avoid_stacks.add(box.key)
                            if s.yard.boxes_above(j.container_id):
                                avoid_bays.add((box.key[0], box.key[1]))
        return avoid_stacks, avoid_bays

    def _options(self, job: Job) -> tuple[list[Option], list[dict], dict]:
        s = self.state
        cranes, excluded = self._eligible_cranes(job)
        avoid_stacks, avoid_bays = self._committed_sets()
        options: list[Option] = []
        inputs = {"job": {"id": job.id, "type": job.type, "reefer": job.reefer,
                          "deadline": job.deadline, "block_hint": job.block_hint,
                          "departs_at": job.departs_at, "pinned_to": job.pinned_to},
                  "now": s.now, "cranes": {}}
        blockers: list[str] = []
        out_bay = None
        if not job.inbound:
            box = s.yard.containers[job.container_id]
            out_bay = box.key[1]
            blockers = s.yard.boxes_above(job.container_id)
            inputs["job"]["box"] = list(box.key)
            inputs["job"]["blockers"] = len(blockers)
        for c in cranes:
            rail = s.rail(c.block)
            lo, hi = allowed_interval(c.rail_view(), rail, s.closed_in(c.block))
            cur_lo, cur_hi = c.committed_range()
            inputs["cranes"][c.id] = {"block": c.block, "bay": round(c.pos, 1),
                                      "range": [cur_lo, cur_hi], "allowed": [lo, hi],
                                      "queue": len(c.live_tasks())}
            if job.inbound:
                slots = slot_candidates(
                    s.yard, c.block, lo, hi, reefer=job.reefer, departs_at=job.departs_at,
                    now=s.now, crane_bay=last_bay(c), closed=s.closed_in(c.block),
                    avoid_bays={b for (blk, b) in avoid_bays if blk == c.block},
                    avoid_stacks=avoid_stacks, k=SLOTS_PER_CRANE)
                if not slots:
                    excluded.append({"option": c.id, "reason":
                                     f"NO_SLOT: no valid {'reefer ' if job.reefer else ''}slot in "
                                     f"{c.block} bays {lo}-{hi} reachable by {c.id}"})
                for sl in slots:
                    extra = {"placement": sl.score}
                    options += self._score(job, c, sl.bay, place_s(), sl.key, extra)
            else:
                v = check_bays(c.rail_view(), [out_bay], rail, s.closed_in(c.block))
                if v:
                    excluded.append({"option": c.id, "reason": str(v)})
                    continue
                dig = self._plan_digahead(job, c, blockers, lo, hi, avoid_stacks, avoid_bays)
                if dig is None:
                    excluded.append({"option": c.id, "reason":
                                     f"NO_DIG_SPACE: bay {out_bay} has no room to dig "
                                     f"{len(blockers)} box(es) and no place to relocate them"})
                    continue
                n_ahead = len(dig)
                est = pick_s(len(blockers) - n_ahead)
                dig_time = sum(relocate_s(out_bay, k[1]) for _, k in dig)
                extra = {"reloc": RELOC_POINTS * len(blockers)}
                for o in self._score(job, c, out_bay, est + dig_time, None, extra):
                    o.digahead = dig
                    options.append(o)
        options.sort(key=lambda o: (round(o.cost, 6), o.crane_id, o.slot or (), o.position or -1))
        return options, excluded, inputs

    def _score(self, job: Job, c: Crane, bay: int, est: float, slot, extra: dict) -> list[Option]:
        s = self.state
        base = queue_schedule(s, c)
        base_cost = schedule_cost(s, base)
        prev_bay = last_bay(c)
        cur_lo, cur_hi = c.committed_range()
        reach = max(0, max(cur_hi, bay) - min(cur_lo, bay) - (cur_hi - cur_lo))
        n_queue = len(c.live_tasks())
        common = {
            "travel": W_TRAVEL * travel_s(prev_bay, bay),
            "reach": W_REACH * reach,
            "balance": W_BAL * n_queue,
            "hint": HINT_PENALTY if (job.inbound and job.block_hint and
                                     c.block != job.block_hint) else 0.0,
            **extra,
        }
        item = NewItem(job.id, bay, est)
        out = []
        # 1) append
        sched = queue_schedule(s, c, extra=item)
        finish = sched[-1][1]
        late = schedule_cost(s, sched) - base_cost
        bd = {"lateness": late, "eta": W_ETA * (finish - s.now) / 60, **common}
        out.append(Option(c.id, slot, None, sum(bd.values()), bd, finish))
        # 2) insert by deadline (needs a REORDER right after the ASSIGN)
        unstarted = c.unstarted_job_ids()
        if unstarted and not c.held:
            order = self._best_order(c, unstarted + [job.id], extra_item=item)
            if order is not None and order != unstarted + [job.id]:
                pos = order.index(job.id)
                rest = [j for j in order if j != job.id]
                sched2 = queue_schedule(s, c, order=rest, extra=item, extra_at=pos)
                late2 = schedule_cost(s, sched2) - base_cost
                finish2 = next(f for it, f in sched2 if it is item)
                if late + bd["eta"] - (late2 + W_ETA * (finish2 - s.now) / 60) >= REORDER_THRESHOLD:
                    bd2 = {"lateness": late2, "eta": W_ETA * (finish2 - s.now) / 60,
                           **common, "reorder": 0.2}
                    out.append(Option(c.id, slot, pos, sum(bd2.values()), bd2, finish2,
                                      order=order))
        return out

    # ================================================================ dig-ahead
    def _plan_digahead(self, job: Job, c: Crane, blockers: list[str], lo: int, hi: int,
                       avoid_stacks: set, avoid_bays: set) -> list[tuple[str, tuple]] | None:
        """Decide whether to move the boxes above the target ourselves (RELOCATE) instead of
        letting the simulator auto-dig them. Same number of relocations either way; ours
        go to departure-aware slots, and they are the only way out when the bay is full.
        Returns [] for auto-dig, a list of (box, dest) moves, or None if impossible."""
        if not blockers:
            return []
        s = self.state
        box = s.yard.containers[job.container_id]
        blk, bay, row = box.key
        space = s.yard.bay_free_space(blk, bay, except_row=row)
        if any(V.box_committed(s, b) for b in blockers):
            return [] if space >= len(blockers) else None
        # would the automatic dig bury a box that leaves soon?
        bad_auto = False
        heights = {r: s.yard.stacks[(blk, bay, r)].effective_height for r in range(1, ROWS + 1)}
        for b in reversed(blockers):
            opts = sorted((h, r) for r, h in heights.items() if r != row and h < TIERS)
            if not opts:
                break
            _, r = opts[0]
            st = s.yard.stacks[(blk, bay, r)]
            bdep = s.yard.containers[b].departs_at
            for cid in st.boxes:
                cc = s.yard.containers.get(cid)
                if cc and cc.departs_at < bdep and cc.departs_at < s.now + HORIZON_S:
                    bad_auto = True
            heights[r] += 1
        if space >= len(blockers) and not bad_auto:
            return []
        # plan our own moves, top box first, preferring the same bay (no travel)
        moves: list[tuple[str, tuple]] = []
        taken: Counter = Counter()
        for b in reversed(blockers):
            bc = s.yard.containers[b]
            cands = slot_candidates(
                s.yard, blk, max(lo, bay - 6), min(hi, bay + 6), reefer=bc.reefer,
                departs_at=bc.departs_at, now=s.now, crane_bay=bay, closed=s.closed_in(blk),
                avoid_bays={x for (bb, x) in avoid_bays if bb == blk and x != bay},
                avoid_stacks=avoid_stacks | {(blk, bay, row)}, k=8)
            pick = None
            for cand in cands:
                if s.yard.stacks[cand.key].effective_height + taken[cand.key] < TIERS:
                    if check_bays(c.rail_view(), [bay, cand.bay], s.rail(blk),
                                  s.closed_in(blk)) is None:
                        pick = cand
                        break
            if pick is None:
                return [] if space >= len(blockers) else None
            taken[pick.key] += 1
            moves.append((b, pick.key))
        return moves

    # ================================================================ validation + send
    def _validate(self, job: Job, opt: Option):
        s = self.state
        # relocations first: they must fit together with the assign
        for b, dest in opt.digahead:
            v = V.check_relocate(s, b, opt.crane_id, dest)
            if v:
                return v
        v = V.check_assign(s, job.id, opt.crane_id, opt.slot,
                           allow_held=job.pinned_to == opt.crane_id)
        return v

    def _send(self, job: Job, opt: Option, did: int) -> None:
        s = self.state
        unacked_before = self.tracker.unacked_for(opt.crane_id)
        for b, dest in opt.digahead:
            # re-check against the model as updated by the previous move
            if V.check_relocate(s, b, opt.crane_id, dest) is None:
                self.tracker.send({"type": "RELOCATE", "container_id": b,
                                   "crane_id": opt.crane_id,
                                   "to_slot": {"block": dest[0], "bay": dest[1], "row": dest[2]},
                                   "_for_job": job.id}, did)
        cmd = {"type": "ASSIGN", "job_id": job.id, "crane_id": opt.crane_id}
        if opt.slot:
            cmd["slot"] = {"block": opt.slot[0], "bay": opt.slot[1], "row": opt.slot[2]}
        if V.check_assign(s, job.id, opt.crane_id, opt.slot,
                          allow_held=job.pinned_to == opt.crane_id) is not None:
            log.warning("option went stale between validate and send: %s", opt.label())
            return
        self.tracker.send(cmd, did)
        if opt.order is not None:
            crane = s.cranes[opt.crane_id]
            order = self._respect_priorities(crane, opt.order)
            if V.check_reorder(s, crane.id, order, start_margin_s=self.start_margin_s,
                               unacked=unacked_before) is None:
                self.tracker.send({"type": "REORDER", "crane_id": crane.id, "job_ids": order}, did)

    # ================================================================ queue order
    def _respect_priorities(self, crane: Crane, order: list[str]) -> list[str]:
        pri = [j for j in order if self.state.jobs.get(j) and self.state.jobs[j].prioritised]
        return pri + [j for j in order if j not in pri]

    def _best_order(self, crane: Crane, job_ids: list[str], extra_item: NewItem | None = None
                    ) -> list[str] | None:
        """A better order for the unstarted jobs: earliest-deadline-first, then a pass of
        adjacent swaps that lower weighted lateness (+ a little travel)."""
        s = self.state
        if len(job_ids) < 2:
            return None

        def cost(order: list[str]) -> float:
            if extra_item is not None:
                pos = order.index(extra_item.job_id)
                rest = [j for j in order if j != extra_item.job_id]
                sched = queue_schedule(s, crane, order=rest, extra=extra_item, extra_at=pos)
            else:
                sched = queue_schedule(s, crane, order=order)
            return schedule_cost(s, sched) + W_TRAVEL * 6 * schedule_travel(s, crane, sched)

        def dl(j: str) -> float:
            job = s.jobs.get(j)
            return job.deadline if job else 0.0

        pri = [j for j in job_ids if s.jobs.get(j) and s.jobs[j].prioritised]
        rest = [j for j in job_ids if j not in pri]
        best = pri + sorted(rest, key=lambda j: (dl(j), j))
        best_c = cost(best)
        cur_c = cost(job_ids)
        if cur_c < best_c:
            best, best_c = list(job_ids), cur_c
        improved = True
        rounds = 0
        while improved and rounds < 3:
            improved, rounds = False, rounds + 1
            for i in range(len(pri), len(best) - 1):
                cand = best[:i] + [best[i + 1], best[i]] + best[i + 2:]
                cc = cost(cand)
                if cc < best_c - 1e-6:
                    best, best_c, improved = cand, cc, True
        return best

    def reorder_pass(self) -> int:
        """Periodic: send a REORDER to any crane whose unstarted jobs are in a costly order."""
        s = self.state
        sent = 0
        for c in sorted(s.cranes.values(), key=lambda c: c.id):
            if not c.working:
                continue
            ids = c.unstarted_job_ids()
            if len(ids) < 2:
                continue
            order = self._best_order(c, ids)
            if order is None or order == ids:
                continue
            gain = schedule_cost(s, queue_schedule(s, c, order=ids)) - \
                schedule_cost(s, queue_schedule(s, c, order=order))
            gain += W_TRAVEL * 6 * (schedule_travel(s, c, queue_schedule(s, c, order=ids)) -
                                    schedule_travel(s, c, queue_schedule(s, c, order=order)))
            if gain < REORDER_THRESHOLD and not any(s.jobs[j].prioritised for j in ids[1:]):
                continue
            if V.check_reorder(s, c.id, order, start_margin_s=self.start_margin_s,
                               unacked=self.tracker.unacked_for(c.id)) is None:
                self.decision_seq += 1
                self.log_decision({"decision_id": self.decision_seq, "trigger_type": "REORDER",
                                   "trigger_seq": self.trigger_seq, "job_id": None,
                                   "sim_time": s.now, "inputs": {"crane": c.id, "before": ids},
                                   "candidates": [], "excluded": [],
                                   "chosen": {"crane": c.id, "order": order,
                                              "gain": round(gain, 2)}, "latency_us": 0})
                self.tracker.send({"type": "REORDER", "crane_id": c.id, "job_ids": order},
                                  self.decision_seq)
                sent += 1
        return sent

    # ================================================================ rebalance
    def rebalance_pass(self, min_gap_s: float = REBALANCE_GAP_S, max_moves: int = 3) -> int:
        """Break the range-squeeze loop. A crane whose committed range covers a bay is the
        only one that may work there, so a busy crane can keep growing its queue while its
        neighbour idles. When one crane has `min_gap_s` more queued work than its neighbour:
        hand back (UNASSIGN) up to `max_moves` of its unstarted jobs on the neighbour's side,
        nearest first, while each becomes reachable for the neighbour once it is gone.
        (Tried and dropped: moving more jobs at once, and REORDERing the busy crane to sweep
        away from its neighbour. Both caused ping-pong or vessel lateness; see DESIGN.md.)
        Handed-back jobs are replanned when the simulator confirms the UNASSIGN."""
        s = self.state
        sent = 0
        for blk in BLOCKS:
            cranes = [c for c in s.block_cranes(blk) if c.working]
            for left, right in zip(cranes, cranes[1:]):
                if self.tracker.unacked_for(left.id) or self.tracker.unacked_for(right.id):
                    continue
                wl, wr = self._work_s(left), self._work_s(right)
                if wr - wl >= min_gap_s and not left.held:
                    sent += self._hand_over(right, left, toward_low=True, max_moves=max_moves)
                elif wl - wr >= min_gap_s and not right.held:
                    sent += self._hand_over(left, right, toward_low=False, max_moves=max_moves)
        return sent

    def _work_s(self, c: Crane) -> float:
        sched = queue_schedule(self.state, c)
        return (sched[-1][1] - self.state.now) if sched else 0.0

    def _hand_over(self, busy: Crane, idle: Crane, *, toward_low: bool, max_moves: int) -> int:
        s = self.state
        movable = [t for t in busy.job_tasks() if not t.started
                   and s.jobs[t.job_id].pinned_to != busy.id and not s.jobs[t.job_id].prioritised]
        if not movable:
            return 0
        near = sorted(movable, key=lambda t: (t.bay if toward_low else -t.bay, t.job_id))
        keep_all = [t for t in busy.queue if not t.ghost]
        # (a) the largest near-side prefix that the neighbour can reach once it is gone
        best_k = 0
        for k in range(1, min(max_moves, len(near)) + 1):
            gone = set(map(id, near[:k]))
            rest = [x for x in keep_all if id(x) not in gone]
            bays = [busy.bay] + [x.bay for x in rest] + [x.to_bay for x in rest if x.to_bay]
            if busy.park_bay is not None:
                bays.append(busy.park_bay)
            shrunk = RailCrane(busy.id, busy.pos, tuple(bays))
            rail = [r for r in s.rail(busy.block) if r.id != busy.id] + [shrunk]
            ok = all(check_bays(idle.rail_view(), [t.bay], rail, s.closed_in(busy.block)) is None
                     for t in near[:k])
            ok = ok and all(V.check_unassign(s, t.job_id, start_margin_s=self.start_margin_s) is None
                            for t in near[:k])
            if not ok:
                break  # nearest first: stop at the first job that cannot go
            best_k = k
        # only hand over what the allocator would then really give the neighbour; otherwise
        # the job comes straight back on replan (a ping-pong that only churns commands)
        moved = self._would_go_to(busy, near[:best_k], idle.id) if best_k else []
        if moved:
            self.decision_seq += 1
            self.log_decision({"decision_id": self.decision_seq, "trigger_type": "REBALANCE",
                               "trigger_seq": self.trigger_seq, "job_id": None, "sim_time": s.now,
                               "inputs": {"busy": busy.id, "idle": idle.id,
                                          "work_s": [round(self._work_s(busy)), round(self._work_s(idle))]},
                               "candidates": [], "excluded": [],
                               "chosen": {"unassign_from": busy.id, "jobs": moved, "for": idle.id},
                               "latency_us": 0})
            for jid in moved:
                self.tracker.send({"type": "UNASSIGN", "job_id": jid}, self.decision_seq)
            return len(moved)
        return 0

    def _would_go_to(self, busy: Crane, tasks: list, target: str) -> list[str]:
        """Of these tasks, the jobs whose best option would be `target` once they are all off
        `busy`. Looks only: the queue is restored before returning."""
        s = self.state
        saved = list(busy.queue)
        gone = set(map(id, tasks))
        busy.queue[:] = [t for t in saved if id(t) not in gone]
        try:
            out = []
            for t in tasks:
                job = s.jobs.get(t.job_id)
                if job is None:
                    continue
                options, _, _ = self._options(job)
                if options and options[0].crane_id == target:
                    out.append(job.id)
            return out
        finally:
            busy.queue[:] = saved

    # ================================================================ unblock
    def unblock_by_parking(self) -> int:
        """A pickup is blocked when the box sits in the one bay between two tight ranges, or
        next to an idle crane. Park an idle neighbour out of the way, then retry."""
        s = self.state
        sent = 0
        for job in sorted((j for j in s.jobs.values() if j.state == "BLOCKED" and not j.inbound),
                          key=lambda j: j.id):
            box = s.yard.containers.get(job.container_id)
            if not box or not box.key:
                continue
            blk, bay = box.key[0], box.key[1]
            for n in s.block_cranes(blk):
                if not n.working or n.queue or n.park_bay is not None:
                    continue
                if abs(n.pos - bay) > 4:
                    continue
                # push it away from the box, on its own side
                direction = 1 if n.pos >= bay else -1
                target = int(min(40, max(1, bay + direction * 4)))
                if V.check_park(s, n.id, target) is None:
                    self.decision_seq += 1
                    self.tracker.send({"type": "PARK", "crane_id": n.id, "bay": target},
                                      self.decision_seq)
                    sent += 1
                    break
        return sent
