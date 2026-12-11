# yard-sim

The container-yard simulator for the **Exaqube Assignment: Real-time yard crane allocation**.
It runs the physics and the clock, streams events over a WebSocket, applies your allocator's
commands and scores the run. You build the allocator and the console.

## Run it

```bash
docker run --rm -p 7070:7070 -v "$PWD/results:/app/results" ghcr.io/exaqube/yard-sim:1.0 --scenario steady --speed 60
```

Then connect to `ws://localhost:7070/stream`. The clock starts when the first client connects.
When the run ends the simulator sends `RUN_COMPLETE`, writes the scored results to
`results/<scenario>-seed<N>-<time>.json`, and exits.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--scenario` | `steady` | `steady`, `peak` or `chaos` |
| `--speed` | `60` | Simulated seconds per wall-clock second |
| `--seed` | `42` | Same seed, same run |
| `--hours` | full | Cut the scenario to its first N simulated hours (quick tests) |
| `--no-noise` | off | No duplicate or reordered events (for debugging only) |
| `--port` | `7070` | WebSocket port |

The image also contains a deliberately naive `baseline` allocator. It's a working example client:

```bash
docker run --rm --network host --entrypoint python ghcr.io/exaqube/yard-sim:1.0 baseline/baseline.py --url ws://localhost:7070/stream
```

To read this file from the image: `docker run --rm --entrypoint cat ghcr.io/exaqube/yard-sim:1.0 /app/README.md`

## Scenarios

| Scenario | Sim length | Jobs | Noise |
| --- | --- | --- | --- |
| `steady` | 8 h | 300 gate moves | 1% duplicates, 1% reordered |
| `peak` | 4 h | 200 gate (morning rush) + 250 vessel | 1% / 2% |
| `chaos` | 6 h | 230 gate + 120 vessel, 3 breakdowns, 20 cancellations, one dropped connection | 5% / 5% |

A hidden scenario is used for grading. It runs on the same rules.

## Yard model

- 3 blocks (`A`, `B`, `C`) × 40 bays × 6 rows × 5 tiers. Reefers only in bays 1–8. All boxes are 20 ft.
- 6 cranes: `RTG-A1` starts at bay 8 and `RTG-A2` at bay 32; the same for B and C.
- The yard starts about 25% full, with stacks from 0 to 4 high.
- Every box in the yard has a `departs_at`. About a third of pickups take a box that arrived earlier in the same run, so where you place inbound boxes matters.

| Action | Simulated time |
| --- | --- |
| Gantry travel | 6 s per bay |
| Pick or place (job) | 90 s, plus 15 s per tier dug through |
| Relocation | 60 s, plus gantry travel to the destination bay |
| Transfer to another block | 8 min; the crane enters the new block at bay 1 |

## Protocol

One WebSocket at `/stream`, JSON messages in both directions.

### Delivery

- Every simulator event has a `seq` that increases by one. Delivery is at-least-once (you will see duplicates), and events can arrive up to 500 ms out of order.
- A **fresh connection** gets a `YARD_SNAPSHOT` carrying `as_of_seq`, then live events after that seq.
- A **resume**, `/stream?resume_from=<last seq you processed>`, replays every event after that seq. It does not send a snapshot.
- A new connection replaces the old one. The simulator keeps running while you are disconnected.
- Every command needs a unique string `cmd_id`. If you repeat a `cmd_id`, nothing changes; the simulator re-sends its original `CMD_ACCEPTED` or `CMD_REJECTED` with `"duplicate": true`. Repeats are not counted as new rejections.
- A message that is not a JSON object gets an `ERROR` reply. A command with fields of the wrong type is rejected with `BAD_COMMAND`. Neither closes the connection.

### Events

| Event | Key fields |
| --- | --- |
| `YARD_SNAPSHOT` | `as_of_seq`, `config`, `cranes` (id, block, bay, pos, status, queue, park_bay, transfer_to, transfer_left_s), `containers` (id, slot, reefer, departs_at), `open_jobs` (including the reserved `slot` of assigned inbound jobs) |
| `JOB_REQUEST` | `job_id`, `job_type` (`GATE_IN`, `GATE_OUT`, `DISCHARGE`, `LOAD`), `container_id`, `reefer`, `ready_at`, `due_at` (vessel jobs), `block_hint`, `departs_at` (inbound) |
| `JOB_CANCELLED` | `job_id`. Only sent for jobs that have not started |
| `JOB_STARTED` / `JOB_DONE` | `job_id`, `crane_id`; `JOB_DONE` adds `container_id`, `slot` (inbound) or `from_slot` (pickup) |
| `JOB_FAILED` | `job_id`, `crane_id`, `reason` (`NO_DIG_SPACE`, `BOX_MOVED`). The job is back to PENDING |
| `CRANE_POSITION` | `crane_id`, `block`, `bay` (float while moving), `moving`. Every 2 simulated seconds while moving |
| `CRANE_DOWN` / `CRANE_UP` | `crane_id`, `est_up_at` (may be null), `returned_jobs` (back to PENDING) |
| `CONTAINER_MOVED` | `container_id`, `slot`, `reason` (`AUTO_DIG`, `RELOCATE`) |
| `RELOCATE_FAILED` | `container_id`, `reason` (`NOT_ON_TOP`, `BOX_MOVED`) |
| `CMD_ACCEPTED` / `CMD_REJECTED` | `cmd_id`, `command`, `reason` (rejections), `duplicate` (repeats) |
| `CLOCK` | `sim_time`. Every simulated second |
| `RUN_COMPLETE` | `results`: the scored run |

Every event also carries `sim_time`.

### Commands

```json
{"type":"ASSIGN","cmd_id":"c1","job_id":"J00012","crane_id":"RTG-A1","slot":{"block":"A","bay":14,"row":3}}
{"type":"RELOCATE","cmd_id":"c2","container_id":"EXQU0000123","crane_id":"RTG-A1","to_slot":{"block":"A","bay":15,"row":1}}
{"type":"REORDER","cmd_id":"c3","crane_id":"RTG-A1","job_ids":["J00014","J00012"]}
{"type":"UNASSIGN","cmd_id":"c4","job_id":"J00012"}
{"type":"PARK","cmd_id":"c5","crane_id":"RTG-A2","bay":38}
{"type":"TRANSFER","cmd_id":"c6","crane_id":"RTG-B2","to_block":"A"}
```

- `ASSIGN` appends the job to the crane's queue. `slot` is required for inbound jobs and ignored for pickups. The tier is always the top of the stack.
- `RELOCATE` queues a move of one box to another slot in the same block. Optional: digging happens automatically (below).
- `REORDER` replaces the order of the crane's jobs that have not started. It must list exactly those jobs.
- `UNASSIGN` returns a job that has not started to the pool.
- `PARK` moves an idle crane out of the way. It is cleared when the crane gets new work.
- `TRANSFER` sends an idle crane to another block. A block can hold at most 3 working cranes.

### Rejection reasons

| Reason | Meaning |
| --- | --- |
| `CROSSING` | Breaks the crossing rule (below) |
| `SLOT_INVALID` | No such slot, full (counting reservations), a reefer outside bays 1–8, or relocating a box onto its own stack |
| `WRONG_BLOCK` | The crane is not in the block of the slot or box |
| `BOX_COMMITTED` | The box already has an assigned job or a queued relocation |
| `CRANE_DOWN` / `CRANE_BUSY` | The crane is broken down, in transfer, or (for PARK and TRANSFER) has queued work |
| `UNKNOWN_JOB` / `UNKNOWN_CRANE` / `UNKNOWN_CONTAINER` | No such open job, crane or box |
| `ALREADY_ASSIGNED` / `NOT_UNASSIGNABLE` | The job is already assigned, or has started |
| `QUEUE_MISMATCH` | `REORDER` did not list exactly the crane's unstarted jobs |
| `BAY_INVALID` / `BLOCK_INVALID` / `BLOCK_FULL` | Bad PARK bay, bad TRANSFER block, or the block already has 3 working cranes |
| `BAD_COMMAND` / `UNKNOWN_COMMAND` | A missing or wrongly typed field, or an unknown `type` |

### The crossing rule

A crane's **committed bays** are its current bay, the bay of every task in its queue, every relocation's
destination bay, and its park bay. A command is rejected with `CROSSING` if it would bring the crane's
committed range within 2 bays of a neighbour's range in the same block, or change their order.
A broken-down crane still occupies the rail. A crane in transfer counts as already occupying bay 1 of
its destination block. If you respect the rule, cranes can never collide.

### Digging

If a pickup's box is not on top, the simulator digs when the crane arrives. Each blocker goes to the
lowest other stack in the same bay, costs 60 s and counts as a relocation. If the bay has no room, the job
fails with `JOB_FAILED` (`NO_DIG_SPACE`) and goes back to PENDING; free space with `RELOCATE`, then assign
it again. A pickup whose box has not arrived yet is only requested once the box is in the yard.

## Scoring

```
cost = truck minutes over 30 min + 5 × vessel minutes past due_at + 2 × relocations + 50 × rejected commands
```

- Truck turn time runs from `ready_at` to `JOB_DONE`. Unfinished jobs count as late up to the end of the run (the scenario's length, plus up to 1 h for open jobs to finish).
- **Decision latency** is the wall-clock time from a `JOB_REQUEST` first reaching your connection to the first command that names that job. Every job is expected to get its `ASSIGN` straight away; a job you hold back keeps counting. Time while you are disconnected does not count.
- Results also report average truck turn time, % of trucks within SLA, crane utilisation, crane travel, and p50/p99 latency.
