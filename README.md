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

The first visit opens a short **How it works** guide (reopen it from the top-right chip or the `?` in the sidebar).

| To | Do |
|---|---|
| See why a job got its crane | click the job card: the side panel explains it in plain words and compares the options |
| See a crane's details | click the crane on the map or its card |
| Pause / resume a crane | click the crane, then **Pause crane** |
| Make a specific crane do a job | drag the job card onto a crane card, or onto the crane on the map |
| Close bays for maintenance | hold <kbd>Shift</kbd> and drag across bays on the map, then confirm |
| Do a job next | the ↑ arrow on its card |
| Undo a manual change | ✕ on it in the "Your manual changes" bar |
| See what is happening, in words | the **Activity** tab (right panel), or the one-line ticker above the map |
| See where the score comes from | click the **Penalty score** card: breakdown, score over time, baseline |
| Inspect a stack, crane or rail | hover it on the map: boxes, when each leaves, which need a shuffle |
| Know the effect before assigning | while dragging a job, hold it over a crane: the preview says when it would finish and who would become late |
| Get the run summary | **View run report** (green bar at the end) or the chart icon in the sidebar; printable to PDF |

If a change isn't safe, the reason appears right next to it ("Not possible: …").
Due-time pills: green = on time, amber = less than 10 min to spare, red = late.
A crane breakdown shows a red banner explaining what happened and where its jobs went; the crane
flashes red on the map, and jobs it leaves unreachable appear under "Waiting for a crane".

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install fastapi "uvicorn[standard]" websockets orjson pytest hypothesis
cd backend && ../.venv/bin/python -m pytest -q -p no:asyncio   # 39 tests, ~5 s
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
  rejected (−50 each), so we don't. Compute time per decision has a p99 of 15–47 ms (see DESIGN.md).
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
