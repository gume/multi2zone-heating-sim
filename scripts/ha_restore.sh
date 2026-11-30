#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

SNAPSHOT="${1:-}"
if [[ -z "$SNAPSHOT" ]]; then
  echo "usage: $0 <snapshot-id>"
  echo "list snapshots: curl -H 'Authorization: Bearer $SIM_API_TOKEN' http://localhost:8088/api/v1/ha/snapshots"
  exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Copying snapshot $SNAPSHOT from the simulator container..."
docker compose cp "simulator:/data/ha-snapshots/${SNAPSHOT}.tar.gz" "$tmp/snapshot.tar.gz"

echo "Stopping Home Assistant..."
docker compose stop homeassistant

backup="ha-config.bak-$(date +%Y%m%d-%H%M%S)"
echo "Backing up current ha-config to $backup"
cp -a ha-config "$backup"

mkdir -p "$tmp/extract"
tar -xzf "$tmp/snapshot.tar.gz" -C "$tmp/extract"

source_dir="$tmp/extract/ha-config"
if [[ ! -d "$source_dir" ]]; then
  source_dir="$tmp/extract"
fi

echo "Restoring files..."
find ha-config -mindepth 1 -maxdepth 1 ! -name custom_components -exec rm -rf {} +
cp -a "$source_dir"/. ha-config/

# Keep the bridge mounted from the repository rather than the snapshot.
if [[ -d "$backup/custom_components" ]]; then
  mkdir -p ha-config/custom_components
  cp -a "$backup/custom_components"/. ha-config/custom_components/ 2>/dev/null || true
fi

echo "Starting Home Assistant..."
docker compose start homeassistant

echo "Restore requested. Check Home Assistant logs, then reload the heating_sim_bridge integration."
