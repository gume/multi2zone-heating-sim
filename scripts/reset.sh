#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ "${1:-}" != "--yes" ]]; then
  echo "This removes the compose stack, volumes and generated HA state."
  echo "Tracked scenarios and source files are kept."
  read -r -p "Continue? [y/N] " answer
  [[ "$answer" == "y" || "$answer" == "Y" ]] || exit 1
fi

docker compose down -v --remove-orphans || true

rm -rf sim-data
rm -rf ha-config/.storage ha-config/.cache ha-config/deps ha-config/tts ha-config/.cloud
rm -f ha-config/home-assistant.log* ha-config/home-assistant_v2.db* ha-config/.ha_run.lock ha-config/.HA_VERSION
rm -rf ha-config/backups

echo "Reset complete."
