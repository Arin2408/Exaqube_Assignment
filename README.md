# Yard crane allocator

A real-time crane allocator and operator console for the Exaqube yard simulator.
Backend: Python (FastAPI + asyncio, one process). Console: React + TypeScript + Canvas.

## Run

```bash
docker compose up                       # steady, speed 60
SCENARIO=peak docker compose up         # or chaos
SCENARIO=chaos SEED=7 docker compose up # another seed
```

Open **http://localhost:8000**. The allocator connects to the simulator as soon as both are up,
which starts the simulator clock. When the run ends the simulator writes its scored JSON to
`results/` and exits; the allocator keeps serving the console (final cost in the KPI strip).
Run `docker compose down` before starting another scenario (the simulator only runs once).

Nothing else to install. Decisions are logged to `data/decisions.sqlite`.

## Using the console

| To | Do |
|---|---|
| See why a job got its crane/slot | click the job card (or its bay on the yard) |
| Pin a job to a crane | drag the job card onto a crane card, or onto the crane on the yard |
| Hold / release a crane | click the crane (on the yard or its card header) |
| Close bays for maintenance | shift + drag across bays of a block, then confirm |
| Put a job first | the ⇡ button on its card |
| Undo an override | ✕ on it in the "Active overrides" bar |

A 409 from the allocator appears inline next to the action, in plain English.
Job colours: green = on time, amber = less than 10 min slack, red = late. Vessel jobs have a blue outline.
A crane breakdown puts a red banner on top, flashes the crane and lists the jobs it returned and where they went.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install fastapi "uvicorn[standard]" websockets orjson pytest hypothesis
cd backend && ../.venv/bin/python -m pytest -q -p no:asyncio   # 33 tests, ~5 s
cd web && npm install && npm run dev                            # console on :5173, proxies to :8000
```

- `scripts/run_all.sh`: steady, peak and chaos at speed 60 against the real simulator image, ours
  and the shipped baseline, then writes `results/SUMMARY.md`. Needs the venv above and Docker. About 16 min.
- `scripts/eval_offline.py [steady|peak|chaos] --seed N`: scores a full scenario in about 2 s by running
  the simulator's own engine in-process (with duplicates, reordering and a dropped connection).
  For tuning only. `scripts/seeds.sh peak 1 2 3` runs it over several seeds.
- `python -m app.replay --db data/steady.sqlite --check` (from `backend/`): replays a run from
  the decision log alone and checks that every decision comes out identical.
- `docs/SIM_PROTOCOL.md` is the simulator's README. `docs/sim_src/` holds the simulator source copied from the
  image. The tests use its engine as the independent reference for the rules.

## Known issues

- **p99 latency in chaos is dominated by unreachable jobs, not compute.** When a crane breaks
  down, pickups on its far side have no legal crane until it is repaired. The simulator keeps the
  latency clock running for those jobs. The only "fix" would be to send a command that gets
  rejected (−50 each), so we don't. Compute time per decision has a p99 of 17–42 ms (see DESIGN.md).
- **Rare rejection risk: a delayed `CRANE_DOWN`.** A job request planned early (ahead of a seq
  gap) can pick a crane whose breakdown event is still stuck in that gap. The simulator rejects
  it, we roll back and replan at once. Seen once in about 20 offline chaos runs across seeds.
- `PIN_JOB` / `HOLD_CRANE` / `CLOSE_BAYS` that move queued jobs take two steps (UNASSIGN, then
  reassign on the simulator's confirmation, a few ms later). The 200 response lists the jobs
  released; their new crane arrives as a "Plan updated" toast.
- A job within about 1 s (wall) of starting is treated as started by overrides and rebalancing.
  Moving it could race the start and be rejected.
- Dig-ahead relocations can't be withdrawn (the protocol has no command for it), so they still
  run if their pickup is cancelled.
- The yard canvas assumes a laptop-sized window or larger.
