"""Score the allocator on full scenarios in-process (simulator engine + noise), in seconds.
For tuning only; the official numbers come from the real simulator (scripts/run_all.sh).

    cd backend && ../.venv/bin/python ../scripts/eval_offline.py [steady peak chaos] [--seed N]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from tests.simharness import Harness  # noqa: E402

NOISE = {"steady": (0.01, 0.01, None), "peak": (0.01, 0.02, None), "chaos": (0.05, 0.05, 7200)}

args = [a for a in sys.argv[1:] if not a.startswith("--")]
seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 42
for name in [a for a in args if a in NOISE] or list(NOISE):
    dup, reo, disc = NOISE[name]
    t0 = time.time()
    h = Harness(name, hours=99, seed=seed, dup=dup, reorder=reo, disconnect_at=disc)
    r = h.run()
    c = r["components"]
    blocked = h.core.kpis.snapshot(h.core.state)["ops"]["blocked_jobs"]
    print(f"{name:7s} seed {seed}: cost {r['cost']:8.1f} | truck {c['truck_minutes_late']:7.1f} "
          f"vessel {c['vessel_minutes_late']:7.1f} reloc {c['relocations']:4d} rej {c['rejected_commands']} "
          f"| done {r['jobs_done']}/{r['jobs_total']} sla {r['trucks_within_sla_pct']}% "
          f"| {time.time() - t0:.0f}s")
