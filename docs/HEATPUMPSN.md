# HeatpumpsN controller demo

The testbed ships a HeatpumpsN controller double that speaks the **same MQTT
contract as the real `esp32dev_sim` firmware**. Home Assistant discovers it
through the MQTT integration, with no custom component, exactly like a bench
board.

```
HA (MQTT)  <──  mosquitto  <──  heatpumpsn-mock  <──REST──  adapter
                                    │  state/cmd topics
                                    ▼
                              simulator (physics)
```

## Run it

```bash
docker compose up -d --build
# afterwards, load the controller demo scene:
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  http://localhost:8088/api/v1/scenarios/demo-heatpumpsn/load
```

In Home Assistant the **HeatpumpsN** dashboard view shows:

| Entity | Topic |
|---|---|
| `switch.heatpumpsn_controller_heating_loop_1` | `heatpumpsn/controller/state|cmd/heating_loop_1` |
| `switch.heatpumpsn_controller_heating_loop_2` | `.../heating_loop_2` |
| `switch.heatpumpsn_controller_floor_heating` | `.../floor_heating` |
| `number.heatpumpsn_controller_floor_setpoint` | `.../state|cmd/floor_setpoint` |
| `binary_sensor.heatpumpsn_controller_heater` | `.../state/heater_physical` |
| `binary_sensor.heatpumpsn_controller_pump_1` | `.../state/pump_1_physical` |
| `binary_sensor.heatpumpsn_controller_pump_2` | `.../state/pump_2_physical` |
| `binary_sensor.heatpumpsn_controller_floor_pump` | `.../state/floor_pump_physical` |
| `sensor.heatpumpsn_controller_mixer_position` | `.../state/mixer_position` |
| `sensor.heatpumpsn_controller_temp_*` | `.../state/temp_boiler|temp_return|temp_mix` |
| `sensor.heatpumpsn_controller_power_*` | `.../state/power_*` |

The device is `HeatpumpsN Controller` (availability `heatpumpsn/controller/status`,
LWT `offline`).

## Ownership

The `demo-heatpumpsn` scenario binds the controller to the plant:

```yaml
boilers:
  - id: boiler.main
    controller: {controller: heatpumpsn, heater_relay: heater_physical}
pumps:
  - id: pump.rad1
    circuit: circuit.rad1
    controller: {controller: heatpumpsn, pump_relay: pump_1_physical}
circuits:
  - id: circuit.floor
    mixer: mixer.floor
    controller: {controller: heatpumpsn, mixer_output: true}
```

Those devices become **observed**: HeatpumpsN owns the relay/mixer state and
the simulator mirrors it from MQTT (`state/#`). The simulator still runs the
physics (flow temperature, radiator output, room temperature). `GET
/api/v1/state` marks them:

```json
"boilers": {"boiler.main": {"controlled_by": "heatpumpsn", ...}}
```

Devices without a controller link keep the simulator's own behaviour (boiler
setpoint regulation, pump overrun, mixer travel), which is what `demo-basic`
uses.

## Demand flow in the demo

1. You (or `multizone_heating`, later) toggle
   `switch.heatpumpsn_controller_heating_loop_1`.
2. The mock runs the demanded pump and the heater, publishes
   `state/pump_1_physical ON`, `state/heater_physical ON`.
3. The simulator mirrors the relay onto `pump.rad1` and `boiler.main`.
4. Physics heats the circuit and the rooms; the adapter feeds boiler flow,
   return and mixer temperature back through `POST /api/sim/temperature`.
5. HA shows the controller's `temp_*` sensors tracking the simulator.

The floor loop (`floor_heating`) also drives the mixer: the mock moves the mixer
towards `floor_setpoint` using the injected mixer temperature and publishes
`state/mixer_position`, which the simulator applies to `mixer.floor`.

## Real firmware

Switch to the bench board at any time:

```bash
HPN_MODE=hpn HPN_URL=http://<bench-ip> docker compose up -d
```

The mock publishes the same topics, so Home Assistant does not change.
Running `esp32dev_sim` inside QEMU is a separate task: the firmware's Wi-Fi
PHY init is not emulated.

## Adapter

`adapters/heatpumpsn/main.py` bridges any controller that only speaks REST. It
drives simulator devices that are **not** bound to the controller and injects
temperatures. With the scenario bindings above, the adapter only handles the
temperature injection; pump/boiler/mixer mirroring comes straight from MQTT.
