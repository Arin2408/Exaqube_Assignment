# Design

One Python process on one asyncio loop: simulator client → sequencer → **Core** (model,
allocator, validator, command tracker) → decision log (SQLite, background thread) and console
API (`/state`, `/live` at 20 Hz, `/decisions`, `/overrides`, `/kpis`). Every model change
runs in a synchronous `Core` method that never awaits, so nothing interleaves: there are no locks.

The simulator ships its source in the image (`docs/sim_src`). I read it and mirrored its rules
exactly. Its engine is also the test oracle: the property test compares our crossing check
with the simulator's on random rails, and a harness replays whole scenarios through the real
engine with duplicates, reordering and a dropped connection.

## Allocation

Greedy weighted insertion, decided the moment a `JOB_REQUEST` arrives:

1. **Candidates.** Cranes that are up, not in transfer, not on hold (unless the job is pinned
   to them). Outbound jobs can only go to the box's block. Inbound jobs can go to **any** block:
   `block_hint` is not scored, and spreading inbound work is the main load-balancing lever.
2. **Reach.** For each crane, the *allowed interval* is how far its committed range may grow
   without breaking the crossing rule.
3. **Slots** (inbound): the best 3 valid stacks per crane inside that interval (see Placement).
4. **Score** every (crane, slot, position) in score points, the simulator's own currency:
   added weighted lateness (from a simulated queue schedule: 6 s/bay, 90 s + 15 s per tier,
   60 s per auto-dig), plus 2 per relocation, plus small tie-breakers: ETA (0.04/min),
   travel (0.01/s), range growth, queue length, hint. Each job is tried at two positions:
   appended, or inserted by deadline (ASSIGN + REORDER) when that saves at least 1 point.
5. Walk the sorted options. The first one the **validator** passes is sent. If none passes,
   the job is BLOCKED with every reason recorded, and it is retried on JOB_DONE, CRANE_UP,
   cancellation, acks and every 5 sim-seconds. An idle crane next to a blocked pickup is
   PARKed out of the way.

Every 30 sim-seconds a **reorder pass** re-sorts each queue (EDD, then adjacent swaps that cut
weighted lateness plus travel). A **rebalance pass** breaks the "range squeeze": a crane
whose committed range covers a bay is the only crane allowed to work there. So a busy crane
keeps attracting work while its neighbour idles. When one crane has 5 min more queued work
than its neighbour, it UNASSIGNs up to 3 of its jobs nearest the neighbour, as long as each
one becomes reachable *and* the allocator, asked as if they were already gone, would then give
them to the neighbour. (Without that second check, found through the console's activity feed,
a job could be handed over and straight back every 30 s; with it, peak cost over 13 seeds fell
by about 10%.) Those jobs are then replanned.

**Dig-ahead.** For a pickup with boxes above it, we RELOCATE the blockers ourselves when the
bay lacks dig space (otherwise the simulator would fail the job) or when the simulator's
automatic dig would bury a box that leaves soon. Same relocation count, better destinations.

## Placement

Hard filters: height including reservations below 5, reefers only in bays 1–8, inside the
crane's allowed interval, bay not closed. No stack holding a box with queued work, no bay
with a pending automatic dig (a dig could fill a stack before our ASSIGN lands), and the bay
must keep enough free space to dig out its soon-leaving boxes. Score: **2 points per box in
the stack that leaves before ours** (inside a 6 h horizon), plus small terms for using
reefer capacity, stack height, travel, and dig buffers. Departure times are known for every
box, so this keeps "early under late" from happening.

## Preventing crossing

`rules/crossing.py` is the simulator's `_crossing_ok` rule (committed bays = current bay +
every task bay + relocation destinations + park bay; neighbour on the right needs
`max(mine) <= min(theirs) - 2`, on the left `min(mine) >= max(theirs) + 2`; a down crane holds its
bay; a crane in transfer holds bay 1 of its destination), plus our closed-bay rule. The allocator
and the validator call the same function. It is property-tested against the simulator's own code.
The key argument for why a *lagging* model is still safe: every simulator event either adds
information or **shrinks** commitments (job done, crane moved on, cancellation). Our own commands
are applied the instant they are sent (optimistic apply) and undone only on rejection. So our view
of every crane's range is always a superset of the truth. UNASSIGN and TRANSFER would *shrink*
ranges, so they keep a "ghost" on the rail until acked.

## A bad stream

- **Duplicates and reordering:** buffer by `seq` and release only contiguous runs. With 1–5%
  reordered events at 60+ events/s, a gap is open most of the time. Strict ordering alone would
  add up to 500 ms to many decisions. So a `JOB_REQUEST` stuck behind a gap is planned **early**,
  once (it only adds information). Its in-order apply is then a no-op.
- **Dropped connection:** reconnect with `resume_from=last_applied`. The replay carries the answer
  to every command the simulator received. 0.6 s later, any command still unanswered never
  arrived. We undo it and replan, rather than resend a decision the yard has moved past.
  `cmd_id`s are unique per run (`<run>-<n>`), so a resend would also be safe.
- **Races we cannot see:** REORDER must list exactly the unstarted jobs, and UNASSIGN fails on a
  started job. We send them only if the job cannot start within 1 s of wall time (a lower-bound
  schedule), and never while another command on that crane is unanswered.
- **Lost events:** a seq missing for 3 s forces a resume.

## What breaks first under load

Lateness, not correctness. At peak, cranes run near 90% utilisation. One block taking most of
the vessel loads (fixed by where the boxes sit) overloads its two cranes, and the 1-D rail limits
how much a neighbour can help. Results swing a lot by seed: offline peak cost ranged
240–940 over seeds 1–6 and 42. Next: decision time grows with queue length (reorder is O(n²)
schedules). It stays far inside 200 ms. On the console, the jobs list re-renders on every frame
that carries job changes. That is fine at a few hundred open jobs.

## Calls I made where the brief was open

- `block_hint` is treated as a soft preference (0.5 points). The simulator doesn't score it.
- CLOSE_BAYS returns 409 if a started move, a down crane, a queued relocation or an
  about-to-start job is inside, or if a crane inside has nowhere to go. Otherwise it releases
  the affected jobs and parks idle cranes out.
- Jobs on a down crane's far side are reported as BLOCKED with the exact reason. TRANSFER can't
  help there: a crane enters at bay 1 and can't pass the broken one.
- Latency: we report our own measure (request received → first command naming the job). It
  matches the simulator's definition, including blocked jobs that keep counting.

## Tried and dropped

- A pickup *forecast* term (boxes whose `departs_at` is near count as future work for the crane
  that can reach them) made peak worse on 5 of 7 seeds.
- Moving 6 jobs per rebalance, and REORDERing a busy crane to sweep away from its idle neighbour.
  The first ping-ponged work between cranes. The second ignored deadlines and multiplied vessel
  lateness.

## With another week

1. Lookahead from `departs_at` for **dig-ahead before the request**: clear blockers of boxes that
   leave in the next hour during idle time (the stretch goal). The data is there.
2. A small rollout or local search over the next ~10 jobs per block instead of greedy-plus-repair,
   tuned over many seeds rather than a handful.
3. TRANSFER for blocks that stay overloaded for a long time (not for breakdowns; see above).
4. A replay scrubber in the console. The log and `app/replay.py` already rebuild state.

## Console insights

The console explains itself from the allocator's own data (`app/insights.py`, read-only):
a plain-English **activity feed** built from decisions and simulator events; a **score
breakdown** with the score over time against the baseline's final result (read from
`results/<scenario>/baseline/`, same seed only); **hover details** for stacks (each box, when
it leaves, and which ones will need a shuffle), cranes and the claimed rail; a **drag preview**
that dry-runs PIN_JOB (same checks, the allocator's own scoring, then the model is restored
inside one synchronous call, so nothing can observe it) and says what would happen before you
drop; and an end-of-run **report** (printable). Decisions now log the best option *per crane*,
so "why this crane and not that one" is always answerable.

## Results (speed 60, seed 42, real simulator image)

| scenario | client | cost | truck min late | vessel min late | relocations | rejected | trucks in SLA | jobs done | p50 / p99 latency (ms) |
|---|---|---|---|---|---|---|---|---|---|
| steady | **ours** | **170** | 0 | 0 | 85 | **0** | 100% | 300/300 | 6.2 / 29.4 |
| steady | baseline | 1,356 | 1,106 | 0 | 125 | 0 | 96.7% | 292/300 | 2.1 / 485 |
| peak | **ours** | **238** | 0.9 | 0.2 | 118 | **0** | 99.5% | 450/450 | 9.9 / 51.0 |
| peak | baseline | 48,131 | 4,668 | 8,635 | 145 | 0 | 66.5% | 409/450 | 56.6 / 443 |
| chaos | **ours** | **261** | 73 | 0 | 94 | **0** | 98.3% | 349/349 | 7.0 / 24,125 |
| chaos | baseline | 745 | 139 | 20 | 154 | 4 | 95.6% | 348/348 | 138 / 35,523 |

Raw simulator JSON is in `results/<scenario>/<client>/`, the table is in `results/SUMMARY.md`
(`scripts/run_all.sh` regenerates both). Cost is 8×, 202× and 2.9× lower than the baseline,
with no rejections. Our cost is almost all relocations (2 points each). The only lateness is
in chaos, during the breakdown.

**Chaos p99 latency (24 s) misses the 200 ms target**, for the reason in README "Known
issues": jobs on the far side of a broken crane have no legal crane until it is repaired, and
the simulator's clock keeps running for them. Our compute time per decision, from the decision
log, has a p99 of 16 ms (steady), 47 ms (peak) and 15 ms (chaos). The decision logs of these
runs replay identically with `python -m app.replay --check`. The baseline's own score
varies a little between runs (it reacts to wall-clock timing): an earlier run scored 52,049 on
peak and 884 on chaos.

Time spent: _(to fill in)_.
