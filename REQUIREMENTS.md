# Requirements

What the assignment brief requires, and where each item is done in this repo.
✅ = done, ➖ = optional stretch goal, not done.

## Backend (Python)

| # | Requirement | Status | Where |
|---|---|---|---|
| B1 | Keep correct state under a messy stream: ignore duplicates, apply in `seq` order, reconnect and resume without losing or double-assigning jobs | ✅ | `app/sequencer.py`, `app/sim_client.py`, `tests/test_sequencer.py` |
| B2 | Never send a command the simulator will reject (crossing, full slot, reefer rule, busy crane) | ✅ 0 rejected in all runs | `app/validator.py`, `app/rules/`, `tests/test_crossing.py` |
| B3 | p99 under 200 ms from `JOB_REQUEST` to first command; measured and reported | ✅ 15–47 ms per decision | `app/kpis.py`, `/kpis`, DESIGN.md |
| B4 | On `CRANE_DOWN`, reassign its jobs within 1 s; on `JOB_CANCELLED`, release the job and anything queued for it | ✅ | `app/allocator/`, `tests/test_allocator.py` |
| B5 | Choose a slot for every inbound box, using departure times to reduce digging | ✅ | `app/rules/placement.py`, `tests/test_allocator.py` |
| B6 | Log every decision with its inputs and top 3 candidates (SQLite); a run can be replayed from the log | ✅ | `app/decision_log.py`, `app/replay.py`, `tests/test_replay.py` |

## Console API

| Endpoint | Purpose | Status |
|---|---|---|
| `WS /live` | Pushes crane positions, queues, job status and KPIs (no polling) | ✅ |
| `GET /state` | Full snapshot on page load | ✅ |
| `GET /decisions/{job_id}` | Why this crane and slot: candidates, scores, ruled-out options | ✅ |
| `POST /overrides` | Operator actions; 200 with the new plan, or 409 with a plain reason | ✅ |
| `GET /kpis` | Current KPIs and cost | ✅ |

## Operator overrides

| Override | Meaning | Status |
|---|---|---|
| `PIN_JOB` | This job must go to this crane; replan the rest around it | ✅ |
| `HOLD_CRANE` | Give this crane no new work | ✅ |
| `CLOSE_BAYS` | No placements or cranes in bays X–Y of a block | ✅ |
| `PRIORITISE` | Move one job to the front | ✅ |
| Impossible override | Return 409 with the reason, never ignore it silently | ✅ `tests/test_overrides.py` |

## Console (frontend)

| # | Requirement | Status | Where |
|---|---|---|---|
| F1 | Top-down yard: 3 blocks × 40 bays × 6 rows, stack heights, reefer bays, closed bays greyed, cranes on rails | ✅ | `web/src/yard/` |
| F2 | Smooth crane motion at speed 60; 720 stacks + 6 cranes without dropped frames | ✅ | `yard/YardCanvas.tsx` (interpolated, redraws only changed cells) |
| F3 | Each crane's queue in order, with countdown to SLA / due time, coloured on time / at risk / late | ✅ | `panels/CraneQueues.tsx` |
| F4 | KPI strip: cost, trucks in SLA %, late vessel minutes, relocations, crane utilisation, p99 latency | ✅ | `panels/KpiStrip.tsx` |
| F5 | Drag a job onto a crane to pin it; click a crane to hold it; select bays to close them; show the plan change; show 409 reasons inline | ✅ | `panels/`, `yard/` |
| F6 | Click a job to see why it got its crane and slot | ✅ | `panels/ExplainDrawer.tsx` |
| F7 | Breakdowns impossible to miss, with the jobs they put at risk | ✅ | `panels/AlertBanner.tsx`, crane flashes on map |
| — | No REST polling for live data; no full yard re-render per event | ✅ | `api/live.ts` |

## Scoring

`cost = truck minutes late + 5 × vessel minutes late + 2 × relocations + 50 × rejected commands`
(lower is better). Must beat the shipped baseline.

| Scenario | Ours | Baseline |
|---|---|---|
| steady | **170** | 1,356 |
| peak | **238** | 48,131 |
| chaos | **261** | 745 |

## Deliverables

| Deliverable | Status |
|---|---|
| `docker compose up` starts the allocator and console against `ghcr.io/exaqube/yard-sim:1.0`; nothing else to install | ✅ |
| README.md: how to run, how to switch scenarios, known issues | ✅ |
| DESIGN.md (1–2 pages): allocation and placement, crossing, bad stream, what breaks first, another week | ✅ |
| `results/`: steady, peak and chaos at speed 60, next to the baseline | ✅ |
| Tests for crossing checks, dedupe and resume, override feasibility | ✅ 33 tests |

## Rules

- Backend in Python; any frontend framework. ✅
- No paid external services. ✅
- No LLM calls in the allocator's decision path. ✅

## Stretch goals (optional)

| Goal | Status |
|---|---|
| Use TRANSFER to move cranes between blocks when one is overloaded | ➖ (see DESIGN.md, "With another week") |
| Replay mode in the console from the decision log | ➖ (replay exists on the command line: `app/replay.py`) |
| Dig ahead with RELOCATE for vessel loads you can see coming | ➖ (dig-ahead happens when the pickup is requested, not before) |
