#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

SIM_URL="${SIM_URL:-http://localhost:${SIM_PORT:-8088}}"
TOKEN="${SIM_API_TOKEN:-}"

auth=()
if [[ -n "$TOKEN" ]]; then
  auth=(-H "Authorization: Bearer $TOKEN")
fi

echo "Loading demo-basic (HeatpumpsN controller scene) and setting 60x..."
curl -fsS "${auth[@]}" -X POST "$SIM_URL/api/v1/scenarios/demo-basic/load" -o /dev/null
curl -fsS "${auth[@]}" -X POST -H 'Content-Type: application/json' \
  -d '{"scale": 60, "paused": false, "mode": "continuous"}' \
  "$SIM_URL/api/v1/time" >/dev/null

echo
echo "Simulator:      $SIM_URL"
echo "Home Assistant: http://localhost:${HA_PORT:-8123}"
echo "MQTT:           localhost:${MQTT_PORT:-1883}"
