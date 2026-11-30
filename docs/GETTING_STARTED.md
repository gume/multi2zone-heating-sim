# Getting started

A step-by-step guide from a fresh checkout to a running heating testbed.

## 0. What you get

```
Simulator (physics + devices)  <->  Home Assistant (bridge entities)
                                     ^
                                     |  your control logic
                                     |  (VTherm, multizone_heating, scripts)
HeatpumpsN adapter  ->  HeatpumpsN esp32dev_sim  (boiler, pumps, mixer)
```

- The **simulator** runs the plant: boiler, pumps, mixer, radiator valves, ACs
  and temperature sensors. It has its own web UI and REST API.
- The **bridge** is a Home Assistant integration that publishes those devices
  as normal HA entities.
- Everything else (thermostats, demand, controllers) is control logic that you
  or another project add on top.

## 1. Prerequisites

- Docker Engine + Compose v2 (`docker compose version`).
- Free host ports: 8088 (simulator), 8123 (HA), 1883 (MQTT).
- 4 GB free disk, ~1 GB RAM for the stack.

Without Docker you can still run the simulator alone, see
[DEVELOPMENT.md](DEVELOPMENT.md#run-the-simulator-locally).

## 2. Configure

```bash
git clone git@github.com:gume/multi2zone-heating-sim.git
cd multi2zone-heating-sim
cp .env.example .env
```

Edit `.env`:

| Variable | What to set |
|---|---|
| `SIM_API_TOKEN` | Any strong random string. Protects the simulator API. |
| `HA_ADMIN_USER`, `HA_ADMIN_PASSWORD` | The HA owner account the provisioner creates. Change the demo password. |
| `HPN_SIL_URL` | Only if you already have a HeatpumpsN bench. Otherwise leave it. |
| `BRIDGE_MODE` | `rest` (default), `mqtt`, or `both`. |
| `SIM_PORT`, `HA_PORT`, `MQTT_PORT` | Change if a port is busy. |

`.env` is git-ignored. Never commit it.

## 3. Start the stack

```bash
docker compose up -d --build
docker compose ps
```

Expected eventually:

- `m2z-simulator` — healthy
- `m2z-homeassistant` — up
- `m2z-mosquitto` — up
- `m2z-heatpumpsn-adapter` — up (logs errors if `HPN_SIL_URL` is unreachable;
  that is fine)
- `m2z-provisioner` — exits after finishing

Wait for provisioning:

```bash
docker compose logs -f provisioner
```

Look for:

```
Stored HA token in the simulator
heating_sim_bridge configured
provisioning finished
```

If it fails, see [Troubleshooting](#9-troubleshooting).

## 4. Open the UIs

### Simulator

<http://localhost:8088>

- Paste `SIM_API_TOKEN` in the **Connection** panel.
- **Plant** cards show the boiler, circuits, pumps, mixers, valves, ACs and sensors.
- **Rooms** shows room temperatures and current heat input.
- **Time** controls scale, pause, step and advance.
- **Scenario** lists stored scenarios; **Faults** injects device faults.
- The **Scene** card draws the active scenario: boiler → circuits (pump,
  mixer) → radiators and ACs → rooms. Pipe colours follow the live flow/return
  temperatures, valves turn orange when open, pumps green when running.
  **Open** expands the drawing and shows an editor for the plant parameters
  (boiler power/setpoint, pump power/overrun, mixer travel, room volume/UA/
  capacity, radiator power, AC power/offset, sensor offset/noise).
  **Apply & reload** saves the scenario and restarts the plant with the new
  values.
- A **live view** refreshes every 2 seconds; physics keeps running in the background.
- The page accepts `?token=<SIM_API_TOKEN>` (or the **Connection** panel) so it
  can be opened directly.

### Home Assistant

<http://localhost:8123> — log in with `HA_ADMIN_USER` / `HA_ADMIN_PASSWORD`.

The sidebar has a **Heating simulator** dashboard with:

- simulator time, scale, pause and scenario switch,
- boiler, circuits and room temperatures,
- radiator valves, ACs and faults.

Entity naming: `sensor.hsim_<type>_<name>_<signal>`, for example
`switch.hsim_boiler_main_enable`, `switch.hsim_valve_living_enable`,
`climate.hsim_ac_living`, `sensor.hsim_sensor_living_temp`.

## 5. First demo (5 minutes)

```bash
make demo          # load demo-basic (HeatpumpsN scene) and run at 60x
```

1. Open the simulator UI. Note `Room living room` temperature and the boiler
   flow temperature.
2. In HA, turn on `switch.hsim_boiler_main_enable` and confirm the boiler
   starts firing (the UI card and `sensor.hsim_boiler_main_flow_temperature`).
3. Turn off `switch.hsim_valve_living_enable`. The living room stops receiving
   radiator heat; `sensor.hsim_sensor_living_temp` drifts down.
4. Drag `number.hsim_time_scale` to 300 and watch the rooms slowly cool or heat.
5. Inject a fault in the simulator UI (`Faults` panel, e.g. `boiler_fault`) and
   see `binary_sensor.hsim_boiler_main_fault` turn on in HA.
6. Clear all faults and resume.

## 6. Control it from Home Assistant

The simulator is a plant only; the control side decides what to do. Pick one:

### a) Manual / scripts

Drive the writable entities from HA services or automations:

| Entity | Purpose |
|---|---|
| `switch.hsim_boiler_<name>_enable` | Boiler on/off |
| `number.hsim_boiler_<name>_setpoint` | Boiler setpoint |
| `switch.hsim_pump_<name>_enable` | Pump |
| `valve.hsim_mixer_<name>` | Mixer position |
| `switch.hsim_valve_<room>_enable` | Radiator valve |
| `climate.hsim_ac_<room>` | AC target/mode |

### b) VTherm per room (quickest thermostat demo)

1. Install VTherm via HACS.
2. Add one VTherm per room.
3. Room sensor: `sensor.hsim_sensor_living_temp`.
4. Actuator: `switch.hsim_valve_living_enable` (over_switch) or
   `climate.hsim_ac_living` (over_climate).
5. Keep the simulator around 10x for VTherm; higher scales make VTherm timing
   inaccurate.

See [VTHERM.md](VTHERM.md).

### c) Demand layer

Use `multizone_heating` to turn room thermostats into circuit/boiler demand and
valve commands, with HeatpumpsN owning boiler, pumps and mixer. See
[MULTIZONE_HEATING.md](MULTIZONE_HEATING.md).

## 7. Scenarios

Scenarios describe the plant: rooms, levels, boiler, circuits, pumps, mixers,
valves, ACs, sensors, couplings and faults.

- Create from a template in the simulator UI (**Scenario** panel),
  or via API:

  ```bash
  curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
    -H 'Content-Type: application/json' \
    -d '{"template":"basic","id":"my-house","name":"My house"}' \
    http://localhost:8088/api/v1/scenarios
  ```

- Edit the YAML in `scenarios/my-house.yaml`, then reload it with the UI.
- Save the live state back: **Scenario** panel → *Save as*.
- Import an existing file:

  ```bash
  curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
    -H 'Content-Type: application/x-yaml' \
    --data-binary @tc-01.yaml \
    http://localhost:8088/api/v1/scenarios/import
  ```

Schema and validation rules: [SCENARIOS.md](SCENARIOS.md).

Saving and activating in one step (used by the scene editor):

```bash
curl -X PUT -H "Authorization: Bearer $SIM_API_TOKEN" \
  -H 'Content-Type: application/json' --data-binary @my-house.json \
  "http://localhost:8088/api/v1/scenarios/my-house?apply=true"
```

(`PUT` expects the scenario as JSON; use `scenarios/import` for YAML files.)

## 8. Time

| Scale | Use |
|---|---|
| 1x | Real-time comparison |
| 10x | VTherm and HA-timed control |
| 60x | Default visual demo |
| 100x–300x | Physics/device demos |

- `sensor.hsim_sim_time` is the simulated clock. HA itself stays on real time.
- Pause, step and deterministic `advance` are available in the UI and API; they
  are the basis for automated tests.
- Boiler and AC regulation inside the simulator run in simulated time, so they
  stay correct at high scale.
- Control components with real-time cycles (VTherm, firmware) lag at high scale.

## 9. Troubleshooting

**Port already in use** — set `SIM_PORT`, `HA_PORT` or `MQTT_PORT` in `.env`
and restart.

**Provisioner failed** — run it again; it is idempotent:

```bash
make provision
```

Common cases:

- *"still waiting for Home Assistant"* — HA is booting. The provisioner waits up
  to 300 s (`HA_WAIT_S`). Check `docker compose logs homeassistant`.
- *"the HA user is either missing or already onboarded with other credentials"* —
  the HA instance was created earlier with a different admin account. Either set
  `HA_ADMIN_USER`/`HA_ADMIN_PASSWORD` to that account, or set `HA_TOKEN` to a
  long-lived token from that HA.
- A `404` on `/api/onboarding` is normal on an already configured HA; the
  provisioner only calls it on a fresh install.

**Home Assistant entities are all unavailable after the simulator changed
scenario** — HA keeps entity objects from the previous scenario. Run
`make provision`; it verifies a sample of entities and restarts HA when all
of them fail, which rebinds them.

If bridge setup still fails, add it manually:
*Settings → Devices & services → Add integration → Heating Simulator Bridge*,
URL `http://simulator:8088`, token = `SIM_API_TOKEN`, prefix `hsim`.

**Simulator UI says "offline"** — the API token is wrong or empty on the
**Connection** panel. It is stored per browser.

**HA shows no `hsim_*` entities** — check `docker compose logs homeassistant`
for `heating_sim_bridge`, then reload the integration. Confirm the simulator
is healthy: `curl http://localhost:8088/api/v1/health`.

**Adapter keeps logging errors** — `HPN_SIL_URL` is unreachable. This does not
block the rest of the testbed. Set the correct bench address or stop the
service with `docker compose stop heatpumpsn-adapter`.

**Something is badly broken** — `make reset` removes the stack, volumes and
generated HA state, keeping source and scenarios.

## 10. Useful commands

```bash
make demo         # load demo-basic (HeatpumpsN scene), 60x
make test         # simulator tests
make e2e          # smoke test against the running stack
make provision    # re-run HA provisioning
make logs         # follow all logs
make down         # stop the stack (state is kept)
make reset        # stop and delete generated state
```

## 11. Where to go next

- [ARCHITECTURE.md](ARCHITECTURE.md) — component responsibilities
- [FEATURES.md](FEATURES.md) — device models and behaviour
- [API.md](API.md) — every endpoint
- [TEST_HOOKS.md](TEST_HOOKS.md) — wait/settle/assert for automated tests
- [HA_BRIDGE.md](HA_BRIDGE.md) — entity mapping, services, transports
- [HEATPUMPSN.md](HEATPUMPSN.md) — controller adapter
- [DEVELOPMENT.md](DEVELOPMENT.md) — local development workflow
