"""Print and save the ours-vs-baseline table from results/<scenario>/<who>/*.json."""
import glob
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "results"
rows = []
for sc in ("steady", "peak", "chaos"):
    for who in ("ours", "baseline"):
        files = sorted(glob.glob(str(root / sc / who / f"{sc}-seed*.json")))
        if not files:
            continue
        r = json.loads(Path(files[-1]).read_text())
        c = r["components"]
        rows.append([sc, who, r["cost"], c["truck_minutes_late"], c["vessel_minutes_late"],
                     c["relocations"], c["rejected_commands"], r["trucks_within_sla_pct"],
                     r["avg_truck_turn_min"], r["decision_latency_ms"]["p50"],
                     r["decision_latency_ms"]["p99"], f"{r['jobs_done']}/{r['jobs_total']}"])
head = ["scenario", "client", "cost", "T_late", "V_late", "reloc", "rejected", "SLA %",
        "avg turn", "p50 ms", "p99 ms", "done"]
lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
table = "\n".join(lines)
print(table)
(root / "SUMMARY.md").write_text("# Results at speed 60, seed 42\n\n" + table + "\n")
