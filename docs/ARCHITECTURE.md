# Architecture

## Responsibilities

| Component | Owns | Does not own |
|---|---|---|
| Simulator | Devices, physics, sensors, faults, scenario state | Room targets, demand decisions, boiler/pump/mixer policy |
| Bridge | Exposing simulator devices/sensors as HA entities | Control logic |
| VTherm (optional) | Room thermostat UI, presets, schedules, inhibition | Plant physics |
| `multizone_heating` (extended) | Room demand, circuit/boiler demand, radiator valves | Boiler, pumps, mixer |
| HeatpumpsN `esp32dev_sim` | Boiler, pumps, mixer, floor setpoint | Room demand |
| HeatpumpsN adapter | Mapping HeatpumpsN I/O to simulator commands/sensors | Control policy |
| Provisioner | HA owner, token, bridge config, dashboard | Simulation |

## Control chain

```
VTherm (optional)
  │ target / preset / mode
  ▼
multizone_heating
  │ room demand → circuit demand → boiler demand
  ▼
HeatpumpsN esp32dev_sim
  │ boiler on/off, pump on/off, mixer open/close
  ▼
HeatpumpsN adapter
  │ simulator actuator commands
  ▼
Simulator devices + physics
  │ flow/return temperatures, room temperatures, sensor values
  ▼
Bridge
  │ HA sensor entities
  ▼
VTherm / dashboards / external project
```

## Simulator

The simulator is a FastAPI service with:

- a fixed-step simulated clock,
- a lumped plant model,
- device models for boiler, pump, mixer, radiator valve, AC and sensors,
- scenario storage and validation,
- fault injection,
- an event log,
- a manifest and capability description,
- a web UI.

It exposes REST and WebSocket APIs. MQTT publishing is optional.

## Time

- `scale` 1–300.
- `paused` and continuous mode.
- Fixed physics step, default 1 simulated second.
- `step` and `advance` for deterministic tests.
- Simulator-local boiler and AC regulation run in simulated time.
- HA and HeatpumpsN run in real time. At high scale, HA-side control loops may lag. This is documented and expected.

## HA bridge

The bridge is a custom integration that reads the simulator manifest and creates
HA entities. It supports:

- REST/WebSocket transport (default),
- MQTT discovery transport,
- a hybrid mode where the custom integration owns entities and MQTT carries
  telemetry only.

The bridge does not contain heating logic.

## Scenarios and HA profiles

A scenario describes the plant topology and device parameters. An optional HA
profile stores the HA setup for that scenario:

- Lovelace dashboard,
- VTherm entries/options,
- helper entities,
- bridge config,
- related automations/scripts.

Normal scenario loading reconciles HA through the config-flow API. A full HA
profile restore is a host operation because HA cannot safely rewrite its live
`.storage` while running.
