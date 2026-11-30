# Development

## Layout

```
simulator/                 FastAPI simulator, physics, API, web UI, tests
  app/                     application code
  tests/                   pytest suite
bridge/                    HA custom integration `heating_sim_bridge`
adapters/heatpumpsn/       HeatpumpsN → simulator adapter
provisioner/               HA onboarding, token and bridge config
ha-config/                 HA configuration and YAML dashboard
scenarios/                 stored scenarios and templates
scripts/                   demo, reset, e2e, provision, restore
docs/                      architecture and integration documentation
```

## Run the simulator locally

```bash
cd simulator
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
SIM_API_TOKEN= .venv/bin/uvicorn app.main:app --reload --port 8088
```

Open <http://localhost:8088>. With an empty `SIM_API_TOKEN`, authentication is
disabled. The simulator loads `demo-basic` on startup.

## Run tests

```bash
make test
# or
cd simulator && .venv/bin/python -m pytest -q
```

The suite covers:

- scenario reference validation and duplicate IDs,
- boiler, pump, valve, AC and sensor behaviour,
- deterministic advance,
- faults,
- API CRUD, manifest, time controls, test hooks and token auth.

## Run the full stack

```bash
cp .env.example .env
# edit tokens, HA credentials and HPN_SIL_URL
docker compose up -d --build
make demo
```

Ports are configurable in `.env`:

- simulator: `SIM_PORT` (8088)
- Home Assistant: `HA_PORT` (8123)
- MQTT: `MQTT_PORT` (1883)

## Home Assistant

The bridge is mounted read-only into HA:

```yaml
./bridge/custom_components/heating_sim_bridge:/config/custom_components/heating_sim_bridge:ro
```

After HA starts:

```bash
make provision
```

The provisioner completes onboarding, creates a long-lived token, stores it in
the simulator, and creates the bridge config entry through the HA WebSocket API.

If automatic bridge setup fails, add it manually:

1. Settings → Devices & services → Add integration.
2. Search for **Heating Simulator Bridge**.
3. URL `http://simulator:8088`, token from `.env`, prefix `hsim`.

## HA profiles

Capture the current HA setup:

```bash
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/scenarios/demo-basic/capture-ha
```

The snapshot is stored in the simulator data volume. Restore it from the host:

```bash
make ha-restore SNAPSHOT=20261130-120000
```

The restore script stops HA, backs up `ha-config`, extracts the snapshot and
starts HA again. HA must not rewrite `.storage` while it is running.

## HeatpumpsN

`esp32dev_sim` is a PlatformIO firmware target, not a Linux binary. The adapter
therefore points at an external endpoint:

```bash
HPN_SIL_URL=http://192.168.1.50
```

Use a bench ESP32, a QEMU instance, or the HeatpumpsN mock controller. Running
the firmware inside Docker requires an Espressif QEMU sidecar and is a separate
spike.

Adapter environment:

- `HPN_URL`: HeatpumpsN base URL.
- `SIM_URL`: simulator base URL.
- `SIM_API_TOKEN`: simulator token.
- `HPN_PUMPS`: comma-separated HeatpumpsN pump keys.
- `HPN_CIRCUIT_MAP`: JSON map `{"circuit.ground": "pump_rad1"}`.
- `HPN_DEMANDS`: JSON map `{"circuit.ground": "heating_loop_1"}`.

## HA smoke test

With the stack running and a HA token (see `GET /api/v1/ha/token` on the
simulator), call a few services and check the simulator:

```bash
HATOKEN=...   # token from the simulator
curl -s -X POST -H "Authorization: Bearer $HATOKEN" -H 'Content-Type: application/json' \
  -d '{"entity_id":"switch.hsim_valve_living_enable"}' \
  http://localhost:8123/api/services/switch/turn_off

curl -s -H "Authorization: Bearer $SIM_API_TOKEN" http://localhost:8088/api/v1/state
```

Valve position uses the HA service name `valve.set_valve_position`, not
`valve.set_position`.

## MQTT

`BRIDGE_MODE` controls the transport:

- `rest`: custom integration owns entities, REST/WS control.
- `mqtt`: simulator publishes discovery and telemetry.
- `both`: custom integration owns entities; MQTT carries telemetry only.

Topics:

```
m2z/state
m2z/state/<sim_id>/<signal>
m2z/command/<sim_id>/<signal>
m2z/event
m2z/availability
m2z/demand/<circuit>
m2z/cmd/<heatpumpsn-demand>
```

## Reset

```bash
make reset
```

This removes the compose stack, volumes and generated HA state. Tracked
scenarios and source files are kept.

## Adding a device or sensor

See [EXTENDING.md](EXTENDING.md).
