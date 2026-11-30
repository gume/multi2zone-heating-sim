# Scenarios

A scenario is a YAML file describing the plant topology, device parameters,
initial state and optional HA requirements. Scenarios do not contain room
targets or controllers.

## Location

```
scenarios/
  templates/          # read-only templates
  demo-basic.yaml     # the default HeatpumpsN scene
  external/           # imported by other projects
```

## Minimal example

```yaml
schema_version: 1
id: demo-basic
name: Basic demo
description: One boiler, two circuits, three rooms.

time:
  start: "2026-11-30T06:00:00+01:00"
  scale: 60
  paused: false

outdoor:
  mode: profile
  temperature: 4.0
  profile: {mean: 4.0, amplitude: 4.0, peak_hour: 15.0}

levels:
  - id: level.ground
    name: Ground floor
    rooms: [room.living, room.kitchen]

boilers:
  - id: boiler.main
    name: Main boiler
    power_kw: 24
    setpoint: 65
    thermal_capacity_kj_per_k: 120
    initial_flow_temperature: 55
    initial_return_temperature: 45
    initial_enabled: true

circuits:
  - id: circuit.ground
    name: Ground floor
    boiler: boiler.main
    pump: pump.ground
    mixer: mixer.ground
    supply_setpoint: 45

pumps:
  - id: pump.ground
    name: Ground pump
    circuit: circuit.ground

mixers:
  - id: mixer.ground
    name: Ground mixer
    circuit: circuit.ground
    travel_s: 60
    initial_position: 50

radiator_valves:
  - id: valve.living
    name: Living radiator valve
    room: room.living

acs: []

rooms:
  - id: room.living
    name: Living room
    level: level.ground
    circuit: circuit.ground
    volume_m3: 55
    ua_w_per_k: 90
    thermal_capacity_kj_per_k: 9000
    initial_temperature: 20.0
    radiators:
      - id: radiator.living
        valve: valve.living
        power_kw_at_dt50: 1.2
    acs: []
    sensors: [sensor.living_temp]
    couplings: []

sensors:
  - id: sensor.living_temp
    name: Living temperature
    room: room.living
    offset_c: 0.1
    noise_c: 0.02

faults: []

ha:
  thermostats: optional_vtherm
  demand_layer: multizone_heating
  controller: heatpumpsn_sil
  entity_prefix: hsim
```

## Validation

`POST /api/v1/scenarios/validate` checks:

- unique IDs,
- circuit/boiler/pump/mixer references,
- room/level/circuit references,
- radiator valve and sensor references,
- AC room references,
- at least one boiler and circuit,
- no room without a circuit.

## Operations

```bash
# list
curl -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/scenarios

# load
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/scenarios/demo-basic/load

# save current state
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"id":"my-scenario","name":"My scenario"}' \
  http://localhost:8088/api/v1/scenarios/save-active
```

## Templates

`POST /api/v1/scenarios` with:

```json
{"template": "basic", "id": "my-demo", "name": "My demo"}
```

creates a scenario from `scenarios/templates/basic.yaml` with overrides.

## HA profile

A scenario may have an HA profile archive attached. `capture-ha` stores the
current HA setup; `load` can optionally restore it. Full restore is a host
operation because HA must be stopped.
