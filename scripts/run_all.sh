#!/bin/sh
# steady, peak, chaos at speed 60: ours and the shipped baseline, then a comparison table.
cd "$(dirname "$0")/.."
mkdir -p data
for sc in steady peak chaos; do rm -rf "results/$sc"; done
SCENARIO=steady ./scripts/run_scenario.sh ours 7071 &
SCENARIO=peak   ./scripts/run_scenario.sh ours 7072 &
SCENARIO=chaos  ./scripts/run_scenario.sh ours 7073 &
wait
SCENARIO=steady ./scripts/run_scenario.sh baseline 7074 &
SCENARIO=peak   ./scripts/run_scenario.sh baseline 7075 &
SCENARIO=chaos  ./scripts/run_scenario.sh baseline 7076 &
wait
python3 scripts/compare.py
