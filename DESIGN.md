# Design

## Overview

One Python process on one asyncio loop:

```
simulator ──ws──> client ──> sequencer ──> Core (yard model, allocator, validator) ──> commands
                                              ├──> decision log (SQLite, background thread)
                                              └──> console API: /state, /live, /decisions, /overrides, /kpis
```

Every change to the model happens in one synchronous `Core` method that never awaits, so
nothing runs in parallel and no locks are needed. The simulator ships its source in its image
(`docs/sim_src`). I copied its rules exactly and use its engine as the reference in tests.

## Allocation

Each job is decided the moment its `JOB_REQUEST` arrives (greedy):

1. **Candidate cranes:** up, not transferring, not paused. Pickups must use the box's block.
   Drop-offs may go to any block; that is the main way to spread load.
2. **Reach:** how far each crane's range can grow without breaking the crossing rule.
3. **Slots** (drop-offs): the best 3 stacks per crane within that reach (see Placement).
4. **Score** each crane + slot + queue position in the simulator's own points:
   - extra lateness, from simulating the crane's queue with the real move times;
   - 2 per box shuffle;
   - small tie-breakers: travel and finish time.

   The job is tried at the end of the queue and at its due-date position.
5. **Validate:** the best option that passes the validator is sent. If none passes, the job
   waits as BLOCKED, with every reason recorded, and is retried whenever the yard changes.

Every 30 simulated seconds:

- **Reorder:** each queue is re-sorted by due time when that lowers lateness.
- **Rebalance:** a busy crane's range can lock out its idle neighbour. If one crane has
  5 min more work than its neighbour, up to 3 of its jobs are released, but only jobs the
  allocator would really give to the neighbour. Without that check, jobs bounced back and forth.

**Dig-ahead:** when a pickup has boxes on top, we move them ourselves if the simulator's
automatic dig would fail or would bury a box that leaves soon.

## Placement

- **Hard rules:** stack below 5 high (counting reserved slots), reefers only in bays 1–8,
  within the crane's reach, bay not closed, no stack that has work queued on it.
- **Score:** 2 points for each box in the stack that leaves before the new box (it would need a
  shuffle later), plus small terms for height and travel. Departure times are known, so the
  allocator avoids burying early-leaving boxes.

## Preventing crossing

`rules/crossing.py` is the simulator's rule:

- A crane's committed bays are its current bay, every queued job and relocation bay, and its
  park bay.
- Neighbours must stay at least 2 bays apart.
- A broken crane still holds its bay.

The allocator and the validator use the same function, and it is property-tested against the
simulator's own code.

Why a slightly out-of-date model is still safe:

- Simulator events only add information or *shrink* a crane's range (job done, crane moved on).
- Our own commands are applied the moment they are sent, and undone only if rejected.

So our view of each range is never smaller than the real one. Commands that shrink a range
(UNASSIGN) keep the old range until the simulator confirms.

## A bad stream

- **Duplicates and reordering:** events are buffered by `seq` and applied in order. A
  `JOB_REQUEST` stuck behind a gap is planned straight away, so reordering never adds delay.
- **Dropped connection:** reconnect with `resume_from` the last applied seq. Commands the
  simulator never received are undone and replanned; `cmd_id`s are unique, so resending is safe.
- **Lost events:** a gap that stays open for 3 s forces a reconnect.
- **Races:** REORDER and UNASSIGN are sent only for jobs that can't start within 1 s.

## What breaks first under load

**Lateness, not correctness.** At peak, cranes are about 90% busy:

- When one block gets most of the ship work, its two cranes fall behind, and the shared rail
  limits how much a neighbour can help.
- Cost varies a lot with the seed: offline peak ranged from 240 to 940 over 7 seeds.

Decision time grows with queue length, but stays far below 200 ms.

## Choices where the brief was open

- `block_hint` is only a weak preference; the simulator doesn't score it.
- CLOSE_BAYS returns 409 if a started move, a broken crane or a queued relocation is inside
  the range. Otherwise it moves the affected jobs and parks cranes outside.
- Jobs cut off by a broken crane wait as BLOCKED, with the reason shown. TRANSFER can't help:
  a crane enters at bay 1 and can't pass the broken one.

## With another week

1. Dig ahead before the request: clear boxes that will be needed soon while cranes are idle.
2. Look further ahead (local search over the next ~10 jobs per block) in place of greedy plus repair.
3. TRANSFER cranes into blocks that stay overloaded.
4. A replay scrubber in the console; the log and `app/replay.py` already rebuild any run.

## Results

Speed 60, seed 42, real simulator image. Lower cost is better.

| scenario | client | cost | truck min late | ship min late | shuffles | rejected | trucks in SLA | jobs done |
|---|---|---|---|---|---|---|---|---|
| steady | **ours** | **170** | 0 | 0 | 85 | **0** | 100% | 300/300 |
| steady | baseline | 1,356 | 1,106 | 0 | 125 | 0 | 96.7% | 292/300 |
| peak | **ours** | **238** | 0.9 | 0.2 | 118 | **0** | 99.5% | 450/450 |
| peak | baseline | 48,131 | 4,668 | 8,635 | 145 | 0 | 66.5% | 409/450 |
| chaos | **ours** | **261** | 73 | 0 | 94 | **0** | 98.3% | 349/349 |
| chaos | baseline | 745 | 139 | 20 | 154 | 4 | 95.6% | 348/348 |

- Cost is 8×, 202× and 2.9× lower than the baseline, with no rejected commands. Most of our
  cost is box shuffles.
- **Latency (p99):** each decision takes 16 ms (steady), 47 ms (peak) and 15 ms (chaos) from
  request to command. The simulator reports 24 s for chaos because jobs cut off by a broken
  crane can't be assigned until it is repaired (see README, Known issues).
- Raw JSON is in `results/<scenario>/<client>/`; `scripts/run_all.sh` regenerates it.

Time spent: _(to fill in)_
