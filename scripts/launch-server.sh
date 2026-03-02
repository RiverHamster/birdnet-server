#!/bin/bash

set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
LOG_DIR=${LOG_DIR:-"$ROOT_DIR/logs"}
PORT=${PORT:-8080}
HOST=${HOST:-0.0.0.0}
SOUND_PATH=${SOUND_PATH:-"$ROOT_DIR/sounds"}
RESULT_PATH=${RESULT_PATH:-"$ROOT_DIR/results"}
SPECIES_LIST_PATH=${SPECIES_LIST_PATH:-"$ROOT_DIR/data/china_species_list.txt"}
RESTART_DELAY_SEC=${RESTART_DELAY_SEC:-3}

mkdir -p "$LOG_DIR" "$SOUND_PATH" "$RESULT_PATH"

TIMESTAMP=$(date +%Y%m%d-%H%M%S)
SERVER_LOG="$LOG_DIR/server-$TIMESTAMP.log"

SERVER_ARGS=(
    "$ROOT_DIR/server.py"
    --host "$HOST"
    --port "$PORT"
    --sound-path "$SOUND_PATH"
    --result-path "$RESULT_PATH"
)

if [[ -f "$SPECIES_LIST_PATH" ]]; then
    SERVER_ARGS+=(--species-list-path "$SPECIES_LIST_PATH")
fi

echo "Starting watchdog for birdnet-server"
echo "  host: $HOST"
echo "  port: $PORT"
echo "  sound path: $SOUND_PATH"
echo "  result path: $RESULT_PATH"
echo "  logs: $SERVER_LOG"

while true; do
    echo "[$(date +%Y-%m-%dT%H:%M:%S)] launching server"
    if python "${SERVER_ARGS[@]}" >>"$SERVER_LOG" 2>&1; then
        EXIT_CODE=0
    else
        EXIT_CODE=$?
    fi
    echo "[$(date +%Y-%m-%dT%H:%M:%S)] server exited with code $EXIT_CODE; restarting in ${RESTART_DELAY_SEC}s"
    sleep "$RESTART_DELAY_SEC"
done
