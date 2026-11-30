# Home Assistant bridge

Custom integration: `custom_components/heating_sim_bridge`.

## Setup

1. Install the integration by mounting `bridge/custom_components/heating_sim_bridge`
   into HA's `custom_components` directory.
2. Restart HA.
3. Add the integration:
   - URL: `http://simulator:8088` (inside Docker) or `http://localhost:8088`
   - API token: value of `SIM_API_TOKEN`
   - Entity prefix: `hsim`
   - Update interval: 2 seconds

The provisioner can create this config entry automatically through the HA
WebSocket API. The integration reads `/api/v1/state`, `/api/v1/manifest` and
`/api/v1/scenarios` and creates entities from the manifest.

Devices are grouped by simulator device ID. Room devices use the room name as
`suggested_area`, so HA can place them on the matching floor/area.

## Transports

| `BRIDGE_MODE` | HA entities | Control | MQTT |
|---|---|---|---|
| `rest` | custom integration | REST | off |
| `mqtt` | MQTT discovery | MQTT | full |
| `both` | custom integration | REST | telemetry only, no discovery |

The bridge is designed so the simulator can add signals without a bridge
release. Each manifest entry contains a write descriptor.

## Entity mapping

Object IDs omit the device-type prefix. A boiler `boiler.main` therefore becomes
`hsim_boiler_main`, and a sensor `sensor.living_temp` becomes
`hsim_sensor_living_temp`.

| Simulator signal | HA entity | Writable |
|---|---|---|
| Room temperature | `sensor.hsim_sensor_<name>` | no |
| Sensor availability/fault | `binary_sensor.hsim_sensor_<name>_available` / `_fault` | no |
| Outdoor temperature | `sensor.hsim_outdoor_temperature` | no |
| Boiler enable | `switch.hsim_boiler_<name>_enable` | yes |
| Boiler setpoint | `number.hsim_boiler_<name>_setpoint` | yes |
| Boiler flow/return | `sensor.hsim_boiler_<name>_flow_temperature` / `_return_temperature` | no |
| Boiler firing/fault | `binary_sensor.hsim_boiler_<name>_firing` / `_fault` | no |
| Circuit flow/return | `sensor.hsim_circuit_<name>_flow_temperature` / `_return_temperature` | no |
| Pump enable | `switch.hsim_pump_<name>_enable` | yes |
| Pump feedback/fault | `binary_sensor.hsim_pump_<name>_feedback` / `_fault` | no |
| Mixer | `valve.hsim_mixer_<name>` | yes |
| Mixer position/fault | `sensor.hsim_mixer_<name>_position` / `binary_sensor.hsim_mixer_<name>_fault` | no |
| Radiator valve | `switch.hsim_valve_<name>_enable` | yes |
| Radiator valve feedback/fault | `binary_sensor.hsim_valve_<name>_feedback` / `_fault` | no |
| AC | `climate.hsim_ac_<name>` | yes |
| AC temperature/fault | `sensor.hsim_ac_<name>_temperature` / `binary_sensor.hsim_ac_<name>_fault` | no |
| Sim time | `sensor.hsim_sim_time` | no |
| Time scale | `number.hsim_time_scale` | yes |
| Paused | `switch.hsim_paused` | yes |
| Scenario | `select.hsim_scenario` | yes |

Example for the demo scenario:

- `switch.hsim_boiler_main_enable`
- `valve.hsim_mixer_ground`
- `switch.hsim_valve_living_enable`
- `climate.hsim_ac_living`
- `sensor.hsim_sensor_living_temp`

## VTherm

VTherm is optional. If used:

- Use the simulator room temperature sensor as the VTherm room sensor.
- Use `switch.hsim_valve_<id>_enable` as an `over_switch` actuator, or let
  extended `multizone_heating` provide a demand switch.
- VTherm remains real-time. At high simulator scale its internal cycle may lag.

## Services

The integration registers:

- `heating_sim_bridge.load_scenario`
- `heating_sim_bridge.save_scenario`
- `heating_sim_bridge.set_time_scale`
- `heating_sim_bridge.pause`
- `heating_sim_bridge.advance`
- `heating_sim_bridge.inject_fault`
- `heating_sim_bridge.clear_faults`
- `heating_sim_bridge.snapshot_ha`
- `heating_sim_bridge.restore_ha`

## MQTT topics

```
m2z/state
m2z/state/<sim_id>/<signal>
m2z/command/<sim_id>/<signal>
m2z/availability
m2z/demand/<circuit>          (adapter input)
m2z/cmd/<heatpumpsn-demand>   (adapter output)
```

In `mqtt` mode the simulator publishes HA discovery configs under
`homeassistant/<platform>/<node>/<object>/config`. In `both` mode discovery is
disabled to avoid duplicate entities.

MQTT commands accept `ON`/`OFF`, raw numbers, or JSON values. The simulator
routes them through the same command handlers as the REST API.
