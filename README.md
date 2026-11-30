# Multi2Zone Heating Simulator

A device-level heating testbed for Home Assistant. The simulator models the
plant and the devices; Home Assistant, VTherm (optional), `multizone_heating`
and HeatpumpsN provide the control.

The simulator does **not** decide which room should heat. It exposes simulated
devices and sensors, and reacts to actuator commands from the control side.

This repository is a generic HA testbed. It ships no project-specific room
controller, Multi2Zone card, VTherm configuration or demand logic. Consuming
projects add those on top and can capture their own HA profile.

```
VTherm (optional, HA)
  -> multizone_heating (room/circuit/boiler demand)
    -> HeatpumpsN esp32dev_sim (boiler, pumps, mixer)
      -> simulator (devices + physics)
        -> bridge -> HA sensors -> VTherm/dashboards
```

## What is in the box

| Path | Purpose |
|---|---|
| `simulator/` | FastAPI simulator, physics, scenarios, web UI, API |
| `bridge/` | Home Assistant custom integration `heating_sim_bridge` |
| `adapters/heatpumpsn/` | Adapter between HeatpumpsN and the simulator |
| `provisioner/` | HA onboarding/token/provisioning helper |
| `ha-config/` | HA configuration and dashboard for the demo |
| `scenarios/` | Scenario files and templates |
| `docs/` | Architecture, features, API, scenarios, bridge, test hooks |

## Quick start

Prerequisites: Docker with Compose v2, and ports 8088, 8123 and 1883 free
(or set `SIM_PORT`, `HA_PORT`, `MQTT_PORT` in `.env`).

```bash
git clone git@github.com:gume/multi2zone-heating-sim.git
cd multi2zone-heating-sim

cp .env.example .env
# edit .env: at minimum SIM_API_TOKEN, HA_ADMIN_PASSWORD.
# HPN_SIL_URL can stay unreachable for the first run.

docker compose up -d --build
```

The first start takes a few minutes: the images are downloaded, Home Assistant
is onboarded, a token is created and the bridge is configured automatically.

```bash
docker compose ps                     # wait until homeassistant is "Up"
docker compose logs provisioner       # expect "provisioning finished"
make demo                             # load demo-basic at 60x
```

Then:

- Simulator UI/API: <http://localhost:8088> — the **Scene** panel draws the
  active scenario (boiler, circuits, radiators, ACs, rooms) with live values
- Home Assistant: <http://localhost:8123>
- MQTT: `localhost:1883`

The simulator API is bearer-token protected. Use the token from `.env` in the
UI or with `curl`.

```bash
curl -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/state
```

## HeatpumpsN demo (the default scenario)

The stack includes a HeatpumpsN controller double that publishes the same MQTT
topics as the real `esp32dev_sim` firmware, so Home Assistant discovers it via
the MQTT integration. The default `demo-basic` scenario binds the boiler, the
three circuit pumps and the floor mixer to that controller and is loaded at
startup. See [docs/HEATPUMPSN.md](docs/HEATPUMPSN.md).

## Demo scenario

The default scenario is `demo-basic`: a HeatpumpsN-owned boiler, three circuits
(two radiator loops and one floor loop with mixer), six rooms, radiator valves
and a bathroom floor loop. Load it from the UI or:

```bash
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/scenarios/demo-basic/load
```

Set the simulator to continuous 60x:

```bash
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"scale": 60, "paused": false, "mode": "continuous"}' \
  http://localhost:8088/api/v1/time
```

## Documentation

- [Getting started](docs/GETTING_STARTED.md) — step-by-step first run
- [Architecture](docs/ARCHITECTURE.md)
- [Features and device model](docs/FEATURES.md)
- [API](docs/API.md)
- [Scenarios](docs/SCENARIOS.md)
- [HA bridge](docs/HA_BRIDGE.md)
- [VTherm (optional)](docs/VTHERM.md)
- [Extending multizone_heating](docs/MULTIZONE_HEATING.md)
- [Test hooks](docs/TEST_HOOKS.md)
- [HeatpumpsN adapter](docs/HEATPUMPSN.md)
- [Development](docs/DEVELOPMENT.md)
- [Roadmap and status](docs/ROADMAP.md)
- [Extending](docs/EXTENDING.md)

## Status

This repository is an initial working implementation:

- Simulator clock, plant, devices, scenarios, faults, API and web UI are implemented and tested.
- HA bridge creates entities from the simulator manifest (sensor, binary sensor, switch, number, valve, climate, select).
- HeatpumpsN adapter and provisioner are functional initial versions.
- HA profile capture is implemented; restore is a host script.
- The `multizone_heating` demand-layer extension is specified but lives in its own repository.

## Safety

This is a simulation and demo testbed. It must never be connected to live
heating equipment. The HeatpumpsN `esp32dev_sim` build is emulated and must not
drive real relays.
