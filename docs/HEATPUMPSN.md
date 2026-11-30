# HeatpumpsN adapter

The adapter connects the existing HeatpumpsN `esp32dev_sim` controller to the
simulator.

## Runtime note

`esp32dev_sim` is a PlatformIO firmware target, not a Linux binary. In the first
compose file it is treated as an external endpoint at `HPN_SIL_URL`:

- a bench ESP32 running the emulated firmware,
- a QEMU instance,
- or the HeatpumpsN mock controller for development.

Running the firmware inside Docker requires an Espressif QEMU sidecar. That is a
separate spike and is not required for the rest of the testbed.

## Mapping

HeatpumpsN outputs → simulator:

| HeatpumpsN | Simulator |
|---|---|
| `heater` relay | boiler enable |
| `pump_floor`, `pump_rad1`, `pump_rad2` | pump enable |
| `mixerMotion` / `mixerDir` | mixer open/close/stop |
| floor setpoint | boiler or circuit setpoint, as configured |

Simulator sensors → HeatpumpsN:

| Simulator | HeatpumpsN role |
|---|---|
| boiler flow temperature | `boiler` |
| circuit return temperature | `return` |
| mixer forward temperature | `mix` |

The adapter uses the HeatpumpsN REST API (`/api/state`, `/api/sim`,
`/api/sim/temperature`) and MQTT demand topics.

## Demands

`multizone_heating` sends circuit/boiler demand to the adapter. The adapter maps
scenario circuit IDs to HeatpumpsN demand topics:

```yaml
heatpumpsn:
  demands:
    circuit.ground: heating_loop_1
    circuit.upstairs: heating_loop_2
    circuit.floor: floor_heating
  floor_setpoint: 35.0
```

The adapter publishes ON/OFF to `<base>/cmd/<demand>` and refreshes the demand
within the controller's keep-alive timeout.

## Configuration

Environment:

- `HPN_URL`: HeatpumpsN base URL.
- `SIM_URL`: simulator base URL.
- `SIM_API_TOKEN`: simulator token.
- `MQTT_URL`: broker URL.
- `MQTT_BASE`: MQTT base topic.

The adapter is a skeleton in this repository; the mapping is intentionally
small and explicit so it can be adapted to the exact HeatpumpsN firmware
version.
