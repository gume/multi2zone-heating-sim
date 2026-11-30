# Features and device model

## Simulation features

- Continuous simulation at 1x–300x.
- Pause, resume, step and deterministic advance.
- Fixed simulated step, independent of wall-clock jitter.
- Scenario load/save/delete/export/import.
- Fault injection and clearing.
- Event log with source and timestamps.
- Health endpoint and bridge status.
- Web UI for live control and scenario management.

## Devices

### Boiler

- On/off enable.
- Flow temperature setpoint.
- Local regulation around the setpoint.
- Thermal mass, standing loss, flow/return temperatures.
- Optional min-on/min-off timers.
- Fault: forced off, feedback mismatch, slow response.

HA interface: `switch`, `number` setpoint, flow/return sensors, firing/fault
binary sensors.

### Pump

- On/off.
- Single speed/power.
- Feedback and fault state.
- Optional pump overrun as local device behaviour.

HA interface: `switch`, feedback/fault binary sensors.

### Mixer

- Motorised valve on a circuit.
- Fixed open/close speed.
- Position feedback.
- Mixes boiler forward with circuit return.
- Fault: stuck, unreachable.

HA interface: `valve`, position sensor, fault binary sensor.

### Radiator valve

- Two-state on/off.
- Feedback and fault state.

HA interface: `switch`, feedback/fault binary sensors.

### AC

- Heating only in v1.
- Local thermostat with target temperature.
- Internal temperature sensor with configurable offset.
- Hysteresis and heating power.
- Fault: unavailable, stuck.

HA interface: `climate`, internal temperature sensor, fault binary sensor.

### Temperature sensor

- Room sensor with offset and optional noise.
- Faults: unavailable, frozen, offset.
- One or more sensors per room.

HA interface: `sensor`.

### Room

- Thermal capacitance.
- Outdoor loss.
- Optional coupling to adjacent rooms.
- Radiators and/or ACs.
- One or more temperature sensors.
- Belongs to one circuit.
- Belongs to one level.

### Level

- Groups rooms.
- Used for HA areas/floors and dashboards.

## Passive cooling

v1 supports passive cooling only:

- heat loss to outdoor,
- optional night purge,
- no active chiller.

Active AC/heat-pump cooling is reserved behind the `cooling_source` interface.
## Scene view

The simulator page draws the active scenario as a schematic:

- one box per room, grouped by level, one column per circuit;
- the boiler on the left with firing state, flow, return and setpoint;
- a supply/return trunk pair per circuit, header pipes coloured by live
  temperature, pump state and mixer position;
- radiators with their 2-state valves on the room floor line;
- ACs inside the room with mode, heating state and target;
- wireless temperature sensors as dots (red on fault, hollow when offline);
- dashed couplings between rooms and the outdoor temperature.

The drawing is rebuilt only when the topology changes; values and colours
update on every poll. Radiator valve colours mean actual valve state, not the
command. All colours come from `schematic.css`.
