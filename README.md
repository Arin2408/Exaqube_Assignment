# Yard crane allocator

A real-time crane allocator and live operator console for the Exaqube yard simulator.

- **Backend:** Python, FastAPI + asyncio, one process.
- **Console:** React + TypeScript, yard drawn on a canvas.

## Run

```bash
docker compose up
```

Open **http://localhost:8000**. That's all; nothing else to install.

The run starts as soon as both containers are up. When it ends, the simulator writes its score to
`results/` and stops; the console keeps showing the final numbers.

**Another scenario:** stop the old run first (`docker compose down`), then:

```bash
SCENARIO=peak docker compose up          # steady | peak | chaos
SCENARIO=chaos SEED=7 docker compose up  # different jobs
```

Or copy `.env.example` to `.env` and set `SCENARIO`, `SPEED` and `SEED` there.

## Using the console

| To | Do |
|---|---|
| See why a job got its crane | click the job card |
| Pause a crane | click the crane, then **Pause crane** |
| Give a job to a specific crane | drag the job card onto a crane |
| Close bays for maintenance | hold <kbd>Shift</kbd> and drag across bays on the map |
| Do a job next | click ↑ on its card |
| Undo a manual change | click ✕ on it in the "Your manual changes" bar |

If a change isn't possible, the reason is shown right next to it.
Due-time colours: green = on time, amber = under 10 min to spare, red = late.
A crane breakdown shows a red banner and the jobs it puts at risk.

## Development

Needs Python 3.12+, Node 20+ and Docker.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# tests (33, about 5 s)
cd backend && ../.venv/bin/python -m pytest -q -p no:asyncio

# run without Docker: simulator in one terminal, allocator in another
docker run --rm -p 7070:7070 -v "$PWD/results:/app/results" ghcr.io/exaqube/yard-sim:1.0 --scenario steady --speed 60
cd backend && SCENARIO=steady STATIC_DIR=../web/dist ../.venv/bin/uvicorn app.main:app --port 8000

# console with hot reload (on :5173, talks to :8000)
cd web && npm install && npm run dev
```

Scripts:

- `scripts/run_all.sh`: runs steady, peak and chaos at speed 60 for us and for the shipped baseline,
  then writes `results/SUMMARY.md`. Takes about 16 min.
- `scripts/eval_offline.py peak --seed 7`: scores a whole scenario in about 2 s with the
  simulator's own engine. Used for tuning.
- `python -m app.replay --db data/steady.sqlite --check` (from `backend/`): rebuilds a run from
  the decision log and checks every decision comes out the same.

`docs/` holds the simulator's protocol reference and source, copied from its image.

## Known issues

- **Chaos p99 latency is high because of blocked jobs, not slow decisions.** After a breakdown,
  jobs on the far side of the broken crane have no crane that can legally reach them until it is
  repaired, and the simulator's latency clock keeps running. Each decision itself takes
  15–47 ms (p99).
- **Rare rejection:** if a crane's breakdown event arrives late (out of order), a job may already
  be planned on it. The simulator rejects the command, and we undo and replan right away. Seen
  once in about 20 test runs.
- Pin, pause and close-bays overrides take two steps: release the jobs, then reassign them a few
  ms later. The new crane appears as a "Plan updated" message.
- A job less than 1 s from starting is treated as started, so overrides don't move it.
- Our own dig-ahead box moves can't be cancelled (the protocol has no command for it).
- The yard view needs a laptop-sized window or larger.
