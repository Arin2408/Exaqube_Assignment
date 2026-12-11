#!/bin/sh
# offline score over several seeds: ./scripts/seeds.sh peak 1 2 3 4 5
cd "$(dirname "$0")/../backend"
sc=$1; shift
for s in "$@"; do ../.venv/bin/python ../scripts/eval_offline.py $sc --seed $s 2>&1 | grep seed; done
