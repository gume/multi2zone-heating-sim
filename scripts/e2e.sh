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

json() {
  python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {'d': d}))" "$1"
}

echo "1. health"
curl -fsS "$SIM_URL/api/v1/health" | json "d['status']"

echo "2. load demo scenario"
curl -fsS "${auth[@]}" -X POST "$SIM_URL/api/v1/scenarios/demo-basic/load" -o /dev/null

echo "3. manifest"
manifest="$(curl -fsS "${auth[@]}" "$SIM_URL/api/v1/manifest")"
echo "$manifest" | json "len(d['entries'])"

echo "4. deterministic advance"
curl -fsS "${auth[@]}" -X POST -H 'Content-Type: application/json' \
  -d '{"seconds": 1800}' "$SIM_URL/api/v1/time/advance" | json "round(d['rooms']['room.living']['temperature'], 2)"

echo "5. boiler control"
curl -fsS "${auth[@]}" -X PATCH -H 'Content-Type: application/json' \
  -d '{"enabled": false}' "$SIM_URL/api/v1/boilers/boiler.main" | json "d['enabled']"

echo "6. fault injection and clear"
fault="$(curl -fsS "${auth[@]}" -X POST -H 'Content-Type: application/json' \
  -d '{"target": "boiler.main", "type": "boiler_fault"}' "$SIM_URL/api/v1/faults")"
fault_id="$(echo "$fault" | json "d['id']")"
curl -fsS "${auth[@]}" -X DELETE "$SIM_URL/api/v1/faults/$fault_id" >/dev/null

echo "7. test hooks"
curl -fsS "${auth[@]}" -X POST -H 'Content-Type: application/json' \
  -d '{"assertions": [{"condition": "len(rooms) == 5", "message": "five rooms"}]}' \
  "$SIM_URL/api/v1/test/assert" | json "d['ok']"

echo "E2E smoke test passed."
