from __future__ import annotations

import copy

from app.models import Scenario
from app.plant import Plant


def test_scenario_references_are_valid(scenario: Scenario) -> None:
    assert scenario.validate_refs() == []


def test_duplicate_ids_are_reported(scenario: Scenario) -> None:
    broken = scenario.model_copy(deep=True)
    broken.rooms.append(copy.deepcopy(broken.rooms[0]))
    errors = broken.validate_refs()
    assert any("duplicate room id" in error for error in errors)


def test_boiler_heats_flow_and_rooms(scenario: Scenario) -> None:
    plant = Plant(scenario)
    start_living = plant.rooms["room.living"].temperature
    plant.advance(1800)
    assert plant.boilers["boiler.main"].flow_temp > scenario.boilers[0].initial_flow_temperature
    assert plant.rooms["room.living"].temperature > start_living
    assert plant.rooms["room.living"].heat_input_kw > 0


def test_closed_valve_stops_radiator_heat(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.set_valve("valve.living", False)
    plant.set_ac("ac.living", "off", None)
    plant.advance(600)
    assert plant.rooms["room.living"].heat_input_kw == 0


def test_pump_off_stops_circuit_heat(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.set_pump("pump.ground", False)
    plant.set_ac("ac.living", "off", None)
    plant.advance(600)
    assert plant.rooms["room.living"].heat_input_kw == 0
    assert plant.rooms["room.kitchen"].heat_input_kw == 0


def test_ac_regulates_with_offset(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.set_ac("ac.living", "heat", 22.0)
    plant.advance(1800)
    ac = plant.acs["ac.living"]
    measured = plant.rooms["room.living"].temperature + ac.cfg.sensor_offset_c
    assert measured < 22.0 + ac.cfg.hysteresis_c + 0.6


def test_deterministic_advance(scenario: Scenario) -> None:
    first = Plant(scenario.model_copy(deep=True))
    second = Plant(scenario.model_copy(deep=True))
    first.advance(3600)
    second.advance(3600)
    assert first.snapshot()["rooms"] == second.snapshot()["rooms"]
    assert first.snapshot()["boilers"] == second.snapshot()["boilers"]


def test_fault_forces_boiler_off(scenario: Scenario) -> None:
    from app.models import FaultConfig

    plant = Plant(scenario)
    plant.add_fault(FaultConfig(id="f1", target="boiler.main", type="boiler_off"))
    plant.advance(60)
    assert plant.boilers["boiler.main"].firing is False
    assert plant.boilers["boiler.main"].fault is False
    plant.remove_fault("f1")
    plant.advance(60)
    assert plant.boilers["boiler.main"].firing is True


def test_sensor_faults(scenario: Scenario) -> None:
    from app.models import FaultConfig

    plant = Plant(scenario)
    plant.add_fault(FaultConfig(id="f1", target="sensor.living_temp", type="sensor_unavailable"))
    plant.advance(10)
    assert plant.sensors["sensor.living_temp"].available is False
    plant.remove_fault("f1")
    plant.advance(10)
    assert plant.sensors["sensor.living_temp"].available is True


def test_time_scale_and_pause(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.set_time(300, True, None)
    assert plant.clock.scale == 300
    assert plant.clock.paused is True
    before = plant.clock.now
    plant.advance(10)
    assert (plant.clock.now - before).total_seconds() == 10
