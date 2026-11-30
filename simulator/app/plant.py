"""Lumped plant and device models.

The simulator intentionally contains no room or circuit demand control. It
models devices and physics; the control side (HA, VTherm, multizone_heating,
HeatpumpsN) decides what the devices should do.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .clock import SimClock
from .events import EventLog
from .models import (
    ACConfig,
    BoilerConfig,
    CircuitConfig,
    FaultConfig,
    MixerConfig,
    PumpConfig,
    RadiatorValveConfig,
    RoomConfig,
    Scenario,
    SensorConfig,
    slug,
)


@dataclass
class BoilerState:
    cfg: BoilerConfig
    enabled: bool
    # True when a HeatpumpsN controller owns the boiler relay: the simulator
    # then mirrors the controller instead of running its own regulation.
    observed: bool = False
    firing: bool = False
    flow_temp: float = 55.0
    return_temp: float = 45.0
    fault: bool = False
    on_s: float = 0.0
    off_s: float = 0.0


@dataclass
class PumpState:
    cfg: PumpConfig
    observed: bool = False
    requested_on: bool = False
    on: bool = False
    feedback: bool = False
    fault: bool = False
    overrun_remaining: float = 0.0


@dataclass
class MixerState:
    cfg: MixerConfig
    observed: bool = False
    position: float = 0.0
    target_position: float = 0.0
    moving: bool = False
    fault: bool = False


@dataclass
class ValveState:
    cfg: RadiatorValveConfig
    requested_on: bool = False
    on: bool = False
    feedback: bool = False
    fault: bool = False


@dataclass
class ACState:
    cfg: ACConfig
    mode: str = "heat"
    target: float = 21.0
    heating: bool = False
    fault: bool = False


@dataclass
class SensorState:
    cfg: SensorConfig
    value: float | None = None
    available: bool = True
    frozen: bool = False
    forced_value: float | None = None
    offset: float = 0.0
    fault: bool = False


@dataclass
class RoomState:
    cfg: RoomConfig
    temperature: float = 20.0
    heat_input_kw: float = 0.0


@dataclass
class CircuitState:
    cfg: CircuitConfig
    flow_temp: float = 45.0
    return_temp: float = 35.0


class Plant:
    def __init__(self, scenario: Scenario, events: EventLog | None = None) -> None:
        self.events = events or EventLog()
        self.scenario = scenario
        self.clock = SimClock.from_iso(
            scenario.time.start,
            scenario.time.scale,
            scenario.time.paused,
            scenario.time.step_s,
        )
        self.rng = random.Random(1234)
        self.revision = 0
        self.outdoor_temperature = scenario.outdoor.temperature
        self.boilers: dict[str, BoilerState] = {}
        self.pumps: dict[str, PumpState] = {}
        self.mixers: dict[str, MixerState] = {}
        self.valves: dict[str, ValveState] = {}
        self.acs: dict[str, ACState] = {}
        self.sensors: dict[str, SensorState] = {}
        self.rooms: dict[str, RoomState] = {}
        self.circuits: dict[str, CircuitState] = {}
        self.faults: dict[str, FaultConfig] = {}
        # HeatpumpsN controller state mirrored from MQTT (state/# topics).
        self.controller: dict[str, Any] = {}
        self._build()

    # ------------------------------------------------------------------ setup
    def _build(self) -> None:
        s = self.scenario
        self.boilers = {
            b.id: BoilerState(
                cfg=b,
                enabled=b.initial_enabled,
                observed=b.controller is not None,
                flow_temp=b.initial_flow_temperature,
                return_temp=b.initial_return_temperature,
            )
            for b in s.boilers
        }
        self.pumps = {
            p.id: PumpState(
                cfg=p,
                observed=p.controller is not None,
                requested_on=p.initial_on,
                on=p.initial_on,
                feedback=p.initial_on,
            )
            for p in s.pumps
        }
        observed_mixers = {
            c.mixer for c in s.circuits if c.mixer and (c.controller and c.controller.mixer_output)
        }
        self.mixers = {
            m.id: MixerState(
                cfg=m,
                observed=m.id in observed_mixers,
                position=m.initial_position,
                target_position=m.initial_position,
            )
            for m in s.mixers
        }
        self.valves = {
            v.id: ValveState(
                cfg=v,
                requested_on=v.initial_on,
                on=v.initial_on,
                feedback=v.initial_on,
            )
            for v in s.radiator_valves
        }
        self.acs = {
            a.id: ACState(
                cfg=a,
                mode="heat" if a.initial_on else "off",
                target=a.target,
            )
            for a in s.acs
        }
        self.sensors = {
            sensor.id: SensorState(
                cfg=sensor,
                value=None,
                available=sensor.initial_available,
            )
            for sensor in s.sensors
        }
        self.rooms = {
            r.id: RoomState(cfg=r, temperature=r.initial_temperature) for r in s.rooms
        }
        self.circuits = {
            c.id: CircuitState(
                cfg=c,
                flow_temp=c.initial_flow_temperature,
                return_temp=c.initial_return_temperature,
            )
            for c in s.circuits
        }
        self.faults = {f.id: f for f in s.faults if f.active}
        self._update_outdoor()

    def load(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self.clock = SimClock.from_iso(
            scenario.time.start,
            scenario.time.scale,
            scenario.time.paused,
            scenario.time.step_s,
        )
        self.revision += 1
        self._build()
        self.events.add(
            "simulator",
            "scenario_loaded",
            {"scenario": scenario.id},
            sim_time=self.clock.iso(),
        )

    # ------------------------------------------------------------------ helpers
    def _faults_for(self, target: str) -> list[FaultConfig]:
        return [f for f in self.faults.values() if f.active and f.target == target]

    def _has_fault(self, target: str, fault_type: str) -> bool:
        return any(f.type == fault_type for f in self._faults_for(target))

    def _fault_param(self, target: str, fault_type: str, key: str, default: Any = None) -> Any:
        for f in self._faults_for(target):
            if f.type == fault_type:
                return f.params.get(key, default)
        return default

    def _update_outdoor(self) -> None:
        cfg = self.scenario.outdoor
        if cfg.override is not None:
            self.outdoor_temperature = cfg.override
            return
        if cfg.mode == "fixed":
            self.outdoor_temperature = cfg.temperature
            return
        hour = self.clock.hour_of_day()
        shift = cfg.profile.peak_hour - 6.0
        self.outdoor_temperature = cfg.profile.mean + cfg.profile.amplitude * math.sin(
            2.0 * math.pi * (hour - shift) / 24.0
        )

    def _average_circuit_return(self) -> float | None:
        values = [
            c.return_temp
            for c in self.circuits.values()
            if self._circuit_pump_on(c.cfg.id)
        ]
        if not values:
            return None
        return sum(values) / len(values)

    def _circuit_pump_on(self, circuit_id: str) -> bool:
        for pump in self.pumps.values():
            if pump.cfg.circuit == circuit_id:
                return pump.on
        return False

    def _room_circuit(self, room_id: str) -> str:
        return self.rooms[room_id].cfg.circuit

    # ------------------------------------------------------------------ physics
    def tick(self, dt: float | None = None) -> None:
        dt = dt or self.clock.step_s
        self.clock.advance(dt)
        self._update_outdoor()
        self._update_boilers(dt)
        self._update_pumps(dt)
        self._update_mixers(dt)
        self._update_valves(dt)
        self._update_acs(dt)
        self._update_circuits(dt)
        self._update_rooms(dt)
        self._update_sensors(dt)
        self.revision += 1

    def _update_boilers(self, dt: float) -> None:
        ambient = self.outdoor_temperature
        for boiler in self.boilers.values():
            fault = self._has_fault(boiler.cfg.id, "boiler_fault")
            forced_off = self._has_fault(boiler.cfg.id, "boiler_off")
            boiler.fault = fault
            if fault or forced_off:
                boiler.firing = False
            elif boiler.observed:
                # The controller decides firing; the plant only follows.
                boiler.firing = boiler.enabled
            else:
                desired = boiler.enabled and boiler.flow_temp < boiler.cfg.setpoint - 1.0
                if boiler.firing and boiler.flow_temp >= boiler.cfg.setpoint + 0.5:
                    desired = False
                if not desired and boiler.flow_temp <= boiler.cfg.setpoint - 1.0 and boiler.enabled:
                    desired = True
                if desired and not boiler.firing and boiler.off_s < boiler.cfg.min_off_s:
                    desired = False
                if not desired and boiler.firing and boiler.on_s < boiler.cfg.min_on_s:
                    desired = True
                boiler.firing = desired

            if boiler.firing:
                boiler.on_s += dt
                boiler.off_s = 0.0
            else:
                boiler.off_s += dt
                boiler.on_s = 0.0

            q_burner = boiler.cfg.power_kw * boiler.cfg.efficiency if boiler.firing else 0.0
            q_load = max(0.0, boiler.flow_temp - boiler.return_temp) * 0.18
            q_load += max(0.0, boiler.flow_temp - ambient) * 0.002
            boiler.flow_temp += (q_burner - q_load) * dt / boiler.cfg.thermal_capacity_kj_per_k
            boiler.flow_temp = max(5.0, min(95.0, boiler.flow_temp))

        # Return temperature follows the circuit returns once circuits updated last tick.
        avg_return = self._average_circuit_return()
        for boiler in self.boilers.values():
            target = avg_return if avg_return is not None else boiler.flow_temp - 5.0
            boiler.return_temp += (target - boiler.return_temp) * dt / 180.0
            boiler.return_temp = max(5.0, min(boiler.flow_temp, boiler.return_temp))

    def _update_pumps(self, dt: float) -> None:
        for pump in self.pumps.values():
            fault = self._has_fault(pump.cfg.id, "pump_fault")
            pump.fault = fault
            if fault:
                pump.on = False
                pump.feedback = False
                continue
            if pump.observed:
                pump.on = pump.requested_on
                pump.overrun_remaining = 0.0
            elif pump.requested_on:
                pump.on = True
                pump.overrun_remaining = pump.cfg.overrun_s
            elif pump.overrun_remaining > 0.0:
                pump.on = True
                pump.overrun_remaining = max(0.0, pump.overrun_remaining - dt)
            else:
                pump.on = False
            pump.feedback = pump.on
            if self._has_fault(pump.cfg.id, "pump_feedback_mismatch"):
                pump.feedback = not pump.on

    def _update_mixers(self, dt: float) -> None:
        for mixer in self.mixers.values():
            stuck = self._has_fault(mixer.cfg.id, "mixer_stuck")
            unreachable = self._has_fault(mixer.cfg.id, "mixer_unreachable")
            mixer.fault = stuck or unreachable
            if stuck or unreachable:
                mixer.moving = False
                continue
            if mixer.observed:
                mixer.moving = abs(mixer.target_position - mixer.position) > 0.5
                mixer.position = mixer.target_position
                continue
            delta = mixer.target_position - mixer.position
            if abs(delta) <= 0.05:
                mixer.position = mixer.target_position
                mixer.moving = False
                continue
            speed = 100.0 / mixer.cfg.travel_s
            step = min(abs(delta), speed * dt)
            mixer.position += math.copysign(step, delta)
            mixer.position = max(mixer.cfg.min_position, min(mixer.cfg.max_position, mixer.position))
            mixer.moving = True

    def _update_valves(self, dt: float) -> None:
        del dt
        for valve in self.valves.values():
            stuck_open = self._has_fault(valve.cfg.id, "radiator_valve_stuck_open")
            stuck_closed = self._has_fault(valve.cfg.id, "radiator_valve_stuck_closed")
            unreachable = self._has_fault(valve.cfg.id, "radiator_valve_unreachable")
            valve.fault = stuck_open or stuck_closed or unreachable
            if stuck_open:
                valve.on = True
                valve.feedback = True
            elif stuck_closed:
                valve.on = False
                valve.feedback = True
            elif unreachable:
                valve.on = False
                valve.feedback = False
            else:
                valve.on = valve.requested_on
                valve.feedback = valve.on

    def _update_acs(self, dt: float) -> None:
        del dt
        for ac in self.acs.values():
            fault = self._has_fault(ac.cfg.id, "ac_fault")
            ac.fault = fault
            if ac.mode == "off" or fault:
                ac.heating = False
                continue
            room = self.rooms.get(ac.cfg.room)
            if room is None:
                ac.heating = False
                continue
            measured = room.temperature + ac.cfg.sensor_offset_c
            if ac.heating:
                if measured >= ac.target + ac.cfg.hysteresis_c:
                    ac.heating = False
            else:
                if measured <= ac.target - ac.cfg.hysteresis_c:
                    ac.heating = True

    def _update_circuits(self, dt: float) -> None:
        for circuit in self.circuits.values():
            boiler = self.boilers.get(circuit.cfg.boiler)
            if boiler is None:
                continue
            mixer = self.mixers.get(circuit.cfg.mixer) if circuit.cfg.mixer else None
            if mixer is not None:
                supply = boiler.return_temp + (boiler.flow_temp - boiler.return_temp) * (
                    mixer.position / 100.0
                )
            else:
                supply = boiler.flow_temp
            pump_on = self._circuit_pump_on(circuit.cfg.id)
            if pump_on:
                circuit.flow_temp += (supply - circuit.flow_temp) * dt / 60.0
            else:
                circuit.flow_temp += (circuit.return_temp - circuit.flow_temp) * dt / 300.0

            room_temps = [
                room.temperature
                for room in self.rooms.values()
                if room.cfg.circuit == circuit.cfg.id
            ]
            if pump_on and room_temps:
                target_return = sum(room_temps) / len(room_temps) + 5.0
            else:
                target_return = circuit.flow_temp
            circuit.return_temp += (target_return - circuit.return_temp) * dt / 180.0
            circuit.flow_temp = max(5.0, min(95.0, circuit.flow_temp))
            circuit.return_temp = max(5.0, min(circuit.flow_temp, circuit.return_temp))

    def _update_rooms(self, dt: float) -> None:
        for room in self.rooms.values():
            circuit = self.circuits.get(room.cfg.circuit)
            pump_on = self._circuit_pump_on(room.cfg.circuit) if circuit else False
            flow_temp = circuit.flow_temp if circuit else room.temperature

            heat_kw = 0.0
            for radiator in room.cfg.radiators:
                valve = self.valves.get(radiator.valve) if radiator.valve else None
                # A radiator without a valve is a floor loop: the pump gates it.
                if not pump_on or (radiator.valve and valve is not None and not valve.on):
                    continue
                dt50 = max(0.0, flow_temp - room.temperature)
                heat_kw += radiator.power_kw_at_dt50 * min(1.5, dt50 / 50.0)

            for ac_id in room.cfg.acs:
                ac = self.acs.get(ac_id)
                if ac is not None and ac.heating:
                    heat_kw += ac.cfg.power_kw

            loss_kw = room.cfg.ua_w_per_k * (room.temperature - self.outdoor_temperature) / 1000.0
            for coupling in room.cfg.couplings:
                other = self.rooms.get(coupling.room)
                if other is not None:
                    loss_kw += coupling.ua_w_per_k * (
                        room.temperature - other.temperature
                    ) / 1000.0

            net_kw = heat_kw + room.cfg.internal_gain_kw - loss_kw
            room.heat_input_kw = heat_kw
            room.temperature += net_kw * dt / room.cfg.thermal_capacity_kj_per_k
            room.temperature = max(-20.0, min(60.0, room.temperature))

    def _update_sensors(self, dt: float) -> None:
        del dt
        for sensor in self.sensors.values():
            unavailable = self._has_fault(sensor.cfg.id, "sensor_unavailable")
            frozen = sensor.frozen or self._has_fault(sensor.cfg.id, "sensor_frozen")
            offset_fault = self._fault_param(sensor.cfg.id, "sensor_offset", "offset", None)
            sensor.fault = unavailable or frozen or offset_fault is not None
            if unavailable:
                sensor.available = False
                continue
            sensor.available = sensor.cfg.initial_available
            if frozen and sensor.value is not None:
                continue
            if sensor.forced_value is not None:
                sensor.value = sensor.forced_value
                continue
            room = self.rooms.get(sensor.cfg.room) if sensor.cfg.room else None
            base = room.temperature if room is not None else self.outdoor_temperature
            offset = sensor.cfg.offset_c + sensor.offset
            if offset_fault is not None:
                offset += float(offset_fault)
            noise = self.rng.gauss(0.0, sensor.cfg.noise_c) if sensor.cfg.noise_c else 0.0
            sensor.value = base + offset + noise

    # ------------------------------------------------------------------ commands
    def set_boiler(self, boiler_id: str, enabled: bool | None, setpoint: float | None) -> None:
        boiler = self._get(self.boilers, boiler_id, "boiler")
        if enabled is not None:
            boiler.enabled = enabled
        if setpoint is not None:
            boiler.cfg.setpoint = setpoint
        self.revision += 1

    def set_boiler_observed(self, boiler_id: str, firing: bool) -> None:
        """Mirror a controller's heater relay onto an observed boiler."""
        boiler = self._get(self.boilers, boiler_id, "boiler")
        boiler.enabled = firing
        boiler.firing = firing
        self.revision += 1

    def set_pump(self, pump_id: str, on: bool) -> None:
        pump = self._get(self.pumps, pump_id, "pump")
        pump.requested_on = on
        if on:
            pump.on = True
            pump.feedback = True
            pump.overrun_remaining = pump.cfg.overrun_s
        elif pump.cfg.overrun_s <= 0.0:
            pump.on = False
            pump.feedback = False
        self.revision += 1

    def set_mixer(
        self,
        mixer_id: str,
        command: str | None,
        position: float | None,
    ) -> None:
        mixer = self._get(self.mixers, mixer_id, "mixer")
        if command == "open":
            mixer.target_position = mixer.cfg.max_position
        elif command == "close":
            mixer.target_position = mixer.cfg.min_position
        elif command == "stop":
            mixer.target_position = mixer.position
        elif command == "position" and position is not None:
            mixer.target_position = max(
                mixer.cfg.min_position, min(mixer.cfg.max_position, position)
            )
        elif position is not None:
            mixer.target_position = max(
                mixer.cfg.min_position, min(mixer.cfg.max_position, position)
            )
        self.revision += 1

    def set_valve(self, valve_id: str, on: bool) -> None:
        valve = self._get(self.valves, valve_id, "radiator valve")
        valve.requested_on = on
        if not valve.fault:
            valve.on = on
            valve.feedback = on
        self.revision += 1

    def set_ac(self, ac_id: str, mode: str | None, target: float | None) -> None:
        ac = self._get(self.acs, ac_id, "AC")
        if mode is not None:
            ac.mode = mode
        if target is not None:
            ac.target = target
        self.revision += 1

    def set_sensor(
        self,
        sensor_id: str,
        value: float | None = None,
        available: bool | None = None,
        offset: float | None = None,
        frozen: bool | None = None,
    ) -> None:
        sensor = self._get(self.sensors, sensor_id, "sensor")
        if value is not None:
            sensor.forced_value = value
            sensor.value = value
        if available is not None:
            sensor.cfg.initial_available = available
            sensor.available = available
        if offset is not None:
            sensor.offset = offset
        if frozen is not None:
            sensor.frozen = frozen
        self.revision += 1

    def set_outdoor_override(self, value: float | None) -> None:
        self.scenario.outdoor.override = value
        self._update_outdoor()
        self.revision += 1

    def set_time(self, scale: float | None, paused: bool | None, mode: str | None) -> None:
        if scale is not None:
            self.clock.scale = scale
        if paused is not None:
            self.clock.paused = paused
            if paused:
                self.clock.mode = "manual"
        if mode is not None:
            self.clock.mode = mode
            if mode == "manual":
                self.clock.paused = True
            elif mode == "continuous":
                self.clock.paused = False
        self.revision += 1

    def advance(self, seconds: float) -> None:
        steps = max(1, int(round(seconds / self.clock.step_s)))
        for _ in range(steps):
            self.tick(self.clock.step_s)

    def reset(self) -> None:
        self.load(self.scenario)

    # ------------------------------------------------------------------ faults
    # ---------------------------------------------------------------- controller
    def apply_controller(self, suffix: str, payload: str) -> None:
        """Mirror a HeatpumpsN MQTT ``state/...`` message onto owned devices.

        The controller owns the relays and the mixer; the simulator maps them
        to the devices bound to it in the scenario and keeps modelling the
        physics (flow, rooms, sensors).
        """
        key = suffix.split("/")[-1]
        value = payload.strip()
        self.controller[key] = value
        on = value.upper() in {"ON", "1", "TRUE"}

        if key == "heater_physical":
            for boiler in self.boilers.values():
                if boiler.observed:
                    self.set_boiler_observed(boiler.cfg.id, on)
        elif key in {"pump_1_physical", "pump_2_physical", "floor_pump_physical"}:
            for pump in self.pumps.values():
                if not pump.observed:
                    continue
                relay = pump.cfg.controller.pump_relay if pump.cfg.controller else None
                if relay and relay == key:
                    pump.requested_on = on
                    pump.on = on
                    pump.feedback = on
        elif key == "mixer_position":
            try:
                position = float(value)
            except ValueError:
                return
            for mixer in self.mixers.values():
                if mixer.observed and not mixer.fault:
                    mixer.target_position = max(0.0, min(100.0, position))
        elif key == "floor_setpoint":
            for circuit in self.circuits.values():
                try:
                    circuit.cfg.supply_setpoint = float(value)
                except ValueError:
                    continue
        self.revision += 1

    def add_fault(self, fault: FaultConfig) -> FaultConfig:
        self.faults[fault.id] = fault
        self.events.add(
            "api",
            "fault_added",
            {"id": fault.id, "target": fault.target, "type": fault.type},
            sim_time=self.clock.iso(),
        )
        self.revision += 1
        return fault

    def remove_fault(self, fault_id: str) -> None:
        if fault_id not in self.faults:
            raise KeyError(fault_id)
        self.faults.pop(fault_id)
        self.events.add(
            "api",
            "fault_removed",
            {"id": fault_id},
            sim_time=self.clock.iso(),
        )
        self.revision += 1

    def clear_faults(self) -> None:
        self.faults.clear()
        self.revision += 1

    # ------------------------------------------------------------------ snapshot
    def _get(self, mapping: dict[str, Any], key: str, kind: str) -> Any:
        try:
            return mapping[key]
        except KeyError as exc:
            raise KeyError(f"unknown {kind}: {key}") from exc

    def snapshot(self) -> dict[str, Any]:
        return {
            "api_version": "v1",
            "scenario": {
                "id": self.scenario.id,
                "name": self.scenario.name,
                "revision": self.revision,
            },
            "time": self.clock.snapshot(),
            "outdoor": {
                "temperature": round(self.outdoor_temperature, 2),
                "mode": self.scenario.outdoor.mode,
                "override": self.scenario.outdoor.override,
                "profile": self.scenario.outdoor.profile.model_dump(),
            },
            "boilers": {
                bid: {
                    "enabled": b.enabled,
                    "controlled_by": "heatpumpsn" if b.observed else "simulator",
                    "firing": b.firing,
                    "setpoint": b.cfg.setpoint,
                    "flow_temperature": round(b.flow_temp, 2),
                    "return_temperature": round(b.return_temp, 2),
                    "fault": b.fault,
                }
                for bid, b in self.boilers.items()
            },
            "circuits": {
                cid: {
                    "pump_on": self._circuit_pump_on(cid),
                    "flow_temperature": round(c.flow_temp, 2),
                    "return_temperature": round(c.return_temp, 2),
                    "mixer_position": round(self.mixers[c.cfg.mixer].position, 1)
                    if c.cfg.mixer and c.cfg.mixer in self.mixers
                    else None,
                }
                for cid, c in self.circuits.items()
            },
            "pumps": {
                pid: {
                    "on": p.on,
                    "controlled_by": "heatpumpsn" if p.observed else "simulator",
                    "feedback": p.feedback,
                    "fault": p.fault,
                }
                for pid, p in self.pumps.items()
            },
            "mixers": {
                mid: {
                    "controlled_by": "heatpumpsn" if m.observed else "simulator",
                    "position": round(m.position, 1),
                    "target_position": round(m.target_position, 1),
                    "moving": m.moving,
                    "fault": m.fault,
                }
                for mid, m in self.mixers.items()
            },
            "radiator_valves": {
                vid: {
                    "on": v.on,
                    "feedback": v.feedback,
                    "fault": v.fault,
                }
                for vid, v in self.valves.items()
            },
            "acs": {
                aid: {
                    "mode": a.mode,
                    "target": a.target,
                    "current_temperature": round(
                        self.rooms[a.cfg.room].temperature + a.cfg.sensor_offset_c, 2
                    )
                    if a.cfg.room in self.rooms
                    else None,
                    "heating": a.heating,
                    "fault": a.fault,
                }
                for aid, a in self.acs.items()
            },
            "rooms": {
                rid: {
                    "name": r.cfg.name,
                    "level": r.cfg.level,
                    "circuit": r.cfg.circuit,
                    "temperature": round(r.temperature, 3),
                    "heat_input_kw": round(r.heat_input_kw, 3),
                }
                for rid, r in self.rooms.items()
            },
            "sensors": {
                sid: {
                    "value": round(s.value, 3) if s.value is not None else None,
                    "available": s.available,
                    "frozen": s.frozen,
                    "offset": s.offset,
                    "fault": s.fault,
                }
                for sid, s in self.sensors.items()
            },
            "controller": dict(self.controller),
            "faults": [
                {
                    "id": f.id,
                    "target": f.target,
                    "type": f.type,
                    "params": f.params,
                    "active": f.active,
                }
                for f in self.faults.values()
            ],
            "ha": self.scenario.ha.model_dump(),
        }

    def state_path(self, path: list[str]) -> Any:
        value: Any = self.snapshot()
        for key in path:
            if isinstance(value, dict):
                value = value.get(key)
            else:
                return None
        return value
