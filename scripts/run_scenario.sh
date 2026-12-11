#!/bin/sh
# One full run against the real simulator image, without Docker for the allocator.
#   SCENARIO=peak ./scripts/run_scenario.sh [ours|baseline] [port]
# Results land in results/<scenario>/<who>/.
set -e
cd "$(dirname "$0")/.."
WHO=${1:-ours}; PORT=${2:-7070}; SC=${SCENARIO:-steady}; SPEED=${SPEED:-60}
OUT="$PWD/results/$SC/$WHO"; mkdir -p "$OUT"
NAME="sim-$SC-$WHO"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p "$PORT:7070" -v "$OUT:/app/results" ghcr.io/exaqube/yard-sim:1.0 \
  --scenario "$SC" --speed "$SPEED" >/dev/null
sleep 2
if [ "$WHO" = baseline ]; then
  docker run --rm --network host --entrypoint python ghcr.io/exaqube/yard-sim:1.0 \
    baseline/baseline.py --url "ws://localhost:$PORT/stream" > "$OUT/client.log" 2>&1
else
  HTTP=$((PORT + 1000))
  (cd backend && SIM_URL="ws://localhost:$PORT/stream" SCENARIO="$SC" SPEED="$SPEED" \
     DB_PATH="$PWD/../data/$SC.sqlite" RESULTS_DIR="$OUT" STATIC_DIR=../web/dist HTTP_PORT=$HTTP \
     ../.venv/bin/uvicorn app.main:app --port "$HTTP" --no-access-log > "$OUT/client.log" 2>&1) &
  PID=$!
  until ls "$OUT"/"$SC"-seed*.json >/dev/null 2>&1; do sleep 2; done
  sleep 2; kill $PID 2>/dev/null || true
fi
docker rm -f "$NAME" >/dev/null 2>&1 || true
echo "$SC $WHO done: $(ls "$OUT"/"$SC"-seed*.json)"
