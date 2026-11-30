# VTherm (optional)

VTherm is a Home Assistant integration, not part of the simulator. It is
optional: the simulator, the bridge and HeatpumpsN work without it.

The simulator does not create room targets, demand entities or virtual room
climates. Those belong to HA-side logic.

## Recommended topology

```
VTherm (one per room)
  │ room target, presets, schedules
  ▼
multizone_heating (extended)
  │ room demand → circuit demand → boiler demand
  ▼
HeatpumpsN
  │ boiler, pumps, mixer
  ▼
Simulator devices and physics
```

## Using VTherm directly (no demand layer)

This is the quickest demo and is useful for single-room experiments.

1. Install VTherm in HA (HACS or manual).
2. Create one VTherm per room.
3. Set the room temperature sensor to the simulator sensor:
   - `sensor.hsim_sensor_living_temp`
   - `sensor.hsim_sensor_kitchen_temp`
   - and so on.
4. Choose an actuator:
   - **over_switch** with `switch.hsim_valve_living_enable` for a radiator, or
   - **over_climate** with `climate.hsim_ac_living` for an AC.
5. Set the cycle period to a value that matches the demo time scale.

In this mode VTherm owns the radiator valve or the AC. Do not also let
`multizone_heating` control the same valve.

## Using VTherm with the demand layer

Once `multizone_heating` is extended, each room exposes a demand switch or
binary sensor. Configure VTherm as **over_switch** on that demand entity.

The demand layer then:

- opens and closes the radiator valves,
- aggregates room demand into circuit demand,
- publishes boiler/circuit demand to HeatpumpsN,
- keeps pump overrun and valve sequencing in one place.

This is the recommended topology because it avoids two components fighting
over the same actuator.

## Time-scale caveat

VTherm uses real-time cycles, HA timers and real-time history. The simulator
can run at 60x or 300x, but VTherm still thinks in wall-clock time.

| Simulator scale | VTherm suitability |
|---|---|
| 1x | Good, real-time comparison |
| 10x | Acceptable for demos |
| 60x | VTherm may oscillate; use short cycles |
| 100x–300x | Not recommended for VTherm; use device/physics demos |

The simulator exposes `sensor.hsim_sim_time`, time scale and pause state. A
future VTherm integration could consume simulated time; that is out of scope
for v1.

## Minimal VTherm checklist

- Room sensor points at the simulator sensor.
- Actuator points at a valve switch, an AC climate entity, or a demand switch.
- Only one component owns each actuator.
- VTherm is not required by the simulator or the bridge.
- At high simulator scale, expect VTherm timing inaccuracies.
