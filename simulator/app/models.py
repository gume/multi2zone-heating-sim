"""Pydantic models for scenarios and API payloads."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def slug(value: str) -> str:
    """Return a Home Assistant friendly object id fragment."""
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


class TimeConfig(BaseModel):
    start: str = "2026-11-30T06:00:00+01:00"
    scale: float = Field(default=60.0, ge=1.0, le=300.0)
    paused: bool = False
    step_s: float = Field(default=1.0, gt=0.0, le=60.0)

    @field_validator("start")
    @classmethod
    def _valid_start(cls, value: str) -> str:
        datetime.fromisoformat(value)
        return value


class OutdoorProfile(BaseModel):
    mean: float = 4.0
    amplitude: float = 4.0
    peak_hour: float = Field(default=15.0, ge=0.0, le=24.0)


class OutdoorConfig(BaseModel):
    mode: Literal["fixed", "profile"] = "profile"
    temperature: float = 4.0
    profile: OutdoorProfile = Field(default_factory=OutdoorProfile)
    override: float | None = None


class LevelConfig(BaseModel):
    id: str
    name: str
    rooms: list[str] = Field(default_factory=list)


class HeatpumpsNLink(BaseModel):
    """Optional HeatpumpsN controller bound to a circuit.

    When a circuit declares a controller output, the boiler/pump/mixer for that
    circuit become *observed*: the controller owns them and the simulator
    mirrors its relays and mixer. The simulator still models the physics.
    """

    controller: str = "heatpumpsn"
    pump_relay: str | None = None
    heater_relay: str | None = None
    mixer_output: bool = False


class BoilerConfig(BaseModel):
    id: str
    name: str
    controller: HeatpumpsNLink | None = None
    power_kw: float = Field(default=24.0, gt=0.0)
    setpoint: float = 65.0
    thermal_capacity_kj_per_k: float = Field(default=120.0, gt=0.0)
    initial_flow_temperature: float = 55.0
    initial_return_temperature: float = 45.0
    initial_enabled: bool = False
    min_on_s: float = Field(default=0.0, ge=0.0)
    min_off_s: float = Field(default=0.0, ge=0.0)
    standby_loss_w_per_k: float = Field(default=8.0, ge=0.0)
    efficiency: float = Field(default=0.9, gt=0.0, le=1.0)


class CircuitConfig(BaseModel):
    id: str
    name: str
    boiler: str
    pump: str | None = None
    mixer: str | None = None
    # Optional HeatpumpsN ownership of this circuit's mixer.
    controller: HeatpumpsNLink | None = None
    supply_setpoint: float = 45.0
    pipe_thermal_capacity_kj_per_k: float = Field(default=30.0, gt=0.0)
    initial_flow_temperature: float = 45.0
    initial_return_temperature: float = 35.0


class PumpConfig(BaseModel):
    id: str
    name: str
    circuit: str
    power_w: float = Field(default=45.0, ge=0.0)
    initial_on: bool = False
    overrun_s: float = Field(default=0.0, ge=0.0)
    controller: HeatpumpsNLink | None = None


class MixerConfig(BaseModel):
    id: str
    name: str
    circuit: str
    travel_s: float = Field(default=60.0, gt=0.0)
    initial_position: float = Field(default=0.0, ge=0.0, le=100.0)
    min_position: float = Field(default=0.0, ge=0.0, le=100.0)
    max_position: float = Field(default=100.0, ge=0.0, le=100.0)


class RadiatorValveConfig(BaseModel):
    id: str
    name: str
    room: str
    initial_on: bool = False


class RadiatorConfig(BaseModel):
    id: str
    # None means a floor loop / manifold without a valve: heat follows the pump.
    valve: str | None = None
    power_kw_at_dt50: float = Field(default=1.0, ge=0.0)
    thermal_mass_kj_per_k: float = Field(default=0.0, ge=0.0)


class ACConfig(BaseModel):
    id: str
    name: str
    room: str
    power_kw: float = Field(default=2.5, gt=0.0)
    target: float = 21.0
    sensor_offset_c: float = -1.0
    hysteresis_c: float = Field(default=0.3, ge=0.0)
    initial_on: bool = True


class SensorConfig(BaseModel):
    id: str
    name: str
    room: str | None = None
    kind: Literal["room", "outdoor"] = "room"
    offset_c: float = 0.0
    noise_c: float = Field(default=0.0, ge=0.0)
    initial_available: bool = True


class CouplingConfig(BaseModel):
    room: str
    ua_w_per_k: float = Field(default=10.0, ge=0.0)


class RoomConfig(BaseModel):
    id: str
    name: str
    level: str
    circuit: str
    volume_m3: float = Field(default=50.0, gt=0.0)
    ua_w_per_k: float = Field(default=80.0, ge=0.0)
    thermal_capacity_kj_per_k: float = Field(default=8000.0, gt=0.0)
    initial_temperature: float = 20.0
    internal_gain_kw: float = Field(default=0.0, ge=0.0)
    radiators: list[RadiatorConfig] = Field(default_factory=list)
    acs: list[str] = Field(default_factory=list)
    sensors: list[str] = Field(default_factory=list)
    couplings: list[CouplingConfig] = Field(default_factory=list)


class FaultConfig(BaseModel):
    id: str
    target: str
    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class HAConfig(BaseModel):
    thermostats: str = "optional_vtherm"
    demand_layer: str = "multizone_heating"
    controller: str = "heatpumpsn_sil"
    entity_prefix: str = "hsim"


class Scenario(BaseModel):
    schema_version: int = 1
    id: str
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    time: TimeConfig = Field(default_factory=TimeConfig)
    outdoor: OutdoorConfig = Field(default_factory=OutdoorConfig)
    levels: list[LevelConfig] = Field(default_factory=list)
    boilers: list[BoilerConfig] = Field(default_factory=list)
    circuits: list[CircuitConfig] = Field(default_factory=list)
    pumps: list[PumpConfig] = Field(default_factory=list)
    mixers: list[MixerConfig] = Field(default_factory=list)
    radiator_valves: list[RadiatorValveConfig] = Field(default_factory=list)
    acs: list[ACConfig] = Field(default_factory=list)
    sensors: list[SensorConfig] = Field(default_factory=list)
    rooms: list[RoomConfig] = Field(default_factory=list)
    faults: list[FaultConfig] = Field(default_factory=list)
    ha: HAConfig = Field(default_factory=HAConfig)

    def validate_refs(self) -> list[str]:
        """Return a list of reference/consistency errors."""
        errors: list[str] = []
        raw_ids: dict[str, list[str]] = {
            "level": [x.id for x in self.levels],
            "boiler": [x.id for x in self.boilers],
            "circuit": [x.id for x in self.circuits],
            "pump": [x.id for x in self.pumps],
            "mixer": [x.id for x in self.mixers],
            "valve": [x.id for x in self.radiator_valves],
            "ac": [x.id for x in self.acs],
            "sensor": [x.id for x in self.sensors],
            "room": [x.id for x in self.rooms],
            "radiator": [r.id for room in self.rooms for r in room.radiators],
        }
        ids: dict[str, set[str]] = {}
        for kind, values in raw_ids.items():
            ids[kind] = set(values)
            seen: set[str] = set()
            for value in values:
                if value in seen:
                    errors.append(f"duplicate {kind} id: {value}")
                seen.add(value)

        if not self.boilers:
            errors.append("scenario has no boiler")
        if not self.circuits:
            errors.append("scenario has no circuit")
        if not self.rooms:
            errors.append("scenario has no rooms")

        boiler_ids = ids["boiler"]
        circuit_ids = ids["circuit"]
        room_ids = ids["room"]
        valve_ids = ids["valve"]
        ac_ids = ids["ac"]
        sensor_ids = ids["sensor"]

        for circuit in self.circuits:
            if circuit.boiler not in boiler_ids:
                errors.append(f"circuit {circuit.id}: unknown boiler {circuit.boiler}")
            if circuit.pump and circuit.pump not in ids["pump"]:
                errors.append(f"circuit {circuit.id}: unknown pump {circuit.pump}")
            if circuit.mixer and circuit.mixer not in ids["mixer"]:
                errors.append(f"circuit {circuit.id}: unknown mixer {circuit.mixer}")

        for pump in self.pumps:
            if pump.circuit not in circuit_ids:
                errors.append(f"pump {pump.id}: unknown circuit {pump.circuit}")
        for mixer in self.mixers:
            if mixer.circuit not in circuit_ids:
                errors.append(f"mixer {mixer.id}: unknown circuit {mixer.circuit}")

        for valve in self.radiator_valves:
            if valve.room not in room_ids:
                errors.append(f"valve {valve.id}: unknown room {valve.room}")
        for ac in self.acs:
            if ac.room not in room_ids:
                errors.append(f"ac {ac.id}: unknown room {ac.room}")
        for sensor in self.sensors:
            if sensor.kind == "room" and sensor.room not in room_ids:
                errors.append(f"sensor {sensor.id}: unknown room {sensor.room}")

        for room in self.rooms:
            if room.level not in ids["level"]:
                errors.append(f"room {room.id}: unknown level {room.level}")
            if room.circuit not in circuit_ids:
                errors.append(f"room {room.id}: unknown circuit {room.circuit}")
            for radiator in room.radiators:
                if radiator.valve is not None and radiator.valve not in valve_ids:
                    errors.append(f"radiator {radiator.id}: unknown valve {radiator.valve}")
            for ac_id in room.acs:
                if ac_id not in ac_ids:
                    errors.append(f"room {room.id}: unknown ac {ac_id}")
            for sensor_id in room.sensors:
                if sensor_id not in sensor_ids:
                    errors.append(f"room {room.id}: unknown sensor {sensor_id}")
            for coupling in room.couplings:
                if coupling.room not in room_ids:
                    errors.append(f"room {room.id}: unknown coupled room {coupling.room}")

        return errors


# --- API payloads ---------------------------------------------------------


class TimeUpdate(BaseModel):
    scale: float | None = Field(default=None, ge=1.0, le=300.0)
    paused: bool | None = None
    mode: Literal["continuous", "manual"] | None = None


class TimeAdvance(BaseModel):
    seconds: float = Field(gt=0.0, le=86400.0 * 30)


class BoilerCommand(BaseModel):
    enabled: bool | None = None
    setpoint: float | None = Field(default=None, ge=5.0, le=90.0)


class PumpCommand(BaseModel):
    on: bool


class MixerCommand(BaseModel):
    command: Literal["open", "close", "stop", "position"] | None = None
    position: float | None = Field(default=None, ge=0.0, le=100.0)


class ValveCommand(BaseModel):
    on: bool


class ACCommand(BaseModel):
    mode: Literal["off", "heat"] | None = None
    target: float | None = Field(default=None, ge=5.0, le=35.0)


class SensorCommand(BaseModel):
    value: float | None = None
    available: bool | None = None
    offset: float | None = None
    frozen: bool | None = None


class FaultCreate(BaseModel):
    target: str
    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    id: str | None = None


class ScenarioCreate(BaseModel):
    template: str | None = None
    id: str
    name: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    scenario: Scenario | None = None


class ScenarioSaveActive(BaseModel):
    id: str
    name: str | None = None


class ScenarioValidate(BaseModel):
    scenario: Scenario


class WaitRequest(BaseModel):
    condition: str
    timeout_sim_s: float = Field(default=3600.0, gt=0.0)
    poll_sim_s: float = Field(default=10.0, gt=0.0)


class SettleRequest(BaseModel):
    path: str
    tolerance: float = Field(default=0.05, gt=0.0)
    stable_sim_s: float = Field(default=300.0, gt=0.0)
    timeout_sim_s: float = Field(default=7200.0, gt=0.0)


class Assertion(BaseModel):
    condition: str
    message: str = "assertion failed"


class AssertRequest(BaseModel):
    assertions: list[Assertion]
