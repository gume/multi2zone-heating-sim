# Extending `multizone_heating` as the demand layer

`multizone_heating` is an existing HA integration. This document defines the
contract the testbed expects from its extension. The extension lives in the
`multizone_heating` repository, not in this simulator.

## Responsibility

`multizone_heating` owns:

- room demand from VTherm or generic HA thermostats,
- radiator valve commands,
- circuit demand aggregation,
- boiler demand aggregation,
- the demand interface to HeatpumpsN.

It does **not** own:

- boiler enable or setpoint,
- pumps,
- mixer position,
- boiler safety.

Those belong to HeatpumpsN.

## Inputs

Per room:

- a thermostat entity (`climate.*`), usually VTherm,
- a room temperature sensor,
- an optional window/door inhibit,
- a radiator valve switch or a list of valves.

Per circuit:

- a list of rooms,
- an optional pump entity (read-only feedback),
- a HeatpumpsN demand topic.

## Outputs

Recommended HA entities:

| Entity | Purpose |
|---|---|
| `binary_sensor.mzh_room_<room>_demand` | Room needs heat |
| `binary_sensor.mzh_circuit_<circuit>_demand` | Circuit needs heat |
| `binary_sensor.mzh_boiler_demand` | Any circuit needs heat |
| `switch.mzh_valve_<room>` | Optional abstraction over one or more valves |
| `sensor.mzh_circuit_<circuit>_demand_ratio` | 0–100 %, for diagnostics |

The demand ratio is optional. A binary demand is enough for v1.

## HeatpumpsN controller adapter

The demand layer talks to a controller through a small adapter interface, so
HeatpumpsN can be replaced by a mock:

```python
class HeatingControllerAdapter:
    async def set_boiler_demand(self, on: bool) -> None: ...
    async def set_circuit_demand(self, circuit: str, on: bool) -> None: ...
    async def set_floor_setpoint(self, temperature: float) -> None: ...
    async def read_state(self) -> dict: ...
```

The HeatpumpsN adapter implementation publishes the demand topics and refreshes
them within the controller keep-alive window. It does not command the boiler
directly; HeatpumpsN decides.

## Timing

`multizone_heating` may use simulator time for its timers:

- `sensor.hsim_sim_time` for the current simulated timestamp,
- `number.hsim_time_scale` for the scale,
- `switch.hsim_paused` for pause state.

When simulator time is unavailable, fall back to HA real time and document the
degraded behaviour.

## Configuration sketch

```yaml
multizone_heating:
  controller:
    type: heatpumpsn
    base_topic: m2z
    demands:
      circuit.ground: heating_loop_1
      circuit.upstairs: heating_loop_2
  circuits:
    - id: circuit.ground
      name: Ground floor
      rooms:
        - room: room.living
          thermostat: climate.living
          valves: [switch.hsim_valve_living_enable]
        - room: room.kitchen
          thermostat: climate.kitchen
          valves: [switch.hsim_valve_kitchen_enable]
  boiler:
    demand_entity: binary_sensor.mzh_boiler_demand
    min_on_s: 120
    min_off_s: 120
```

The exact schema belongs to the `multizone_heating` extension; this testbed
only relies on the outputs and the controller adapter.

## Acceptance for the extension

1. A room thermostat target above the room temperature creates room demand.
2. Room demand opens the room valve and creates circuit demand.
3. Circuit demand creates boiler demand.
4. Demand disappears after the thermostat is satisfied.
5. HeatpumpsN receives demand ON/OFF and keep-alive refreshes.
6. HeatpumpsN remains the only owner of boiler, pumps and mixer.
7. The demand layer can run with a mock controller for tests.

## Current status

This repository contains the simulator, the HA bridge and the HeatpumpsN
adapter. The `multizone_heating` extension itself is the next integration step
and is tracked in [ROADMAP.md](ROADMAP.md).
