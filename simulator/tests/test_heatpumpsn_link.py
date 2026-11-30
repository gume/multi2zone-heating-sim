"""Controller ownership: HeatpumpsN drives the pumps, boiler and mixer."""

from __future__ import annotations

import yaml
from pathlib import Path

import pytest

from app.models import Scenario
from app.plant import Plant

REPO = Path(__file__).resolve().parents[2]
SCENARIO = REPO / "scenarios" / "demo-heatpumpsn.yaml"


@pytest.fixture()
def scenario() -> Scenario:
    return Scenario.model_validate(yaml.safe_load(SCENARIO.read_text(encoding="utf-8")))


def test_controller_devices_are_marked_observed(scenario: Scenario) -> None:
    plant = Plant(scenario)
    assert plant.boilers["boiler.main"].observed is True
    assert all(pump.observed for pump in plant.pumps.values())
    assert plant.mixers["mixer.floor"].observed is True

    state = plant.snapshot()
    assert state["boilers"]["boiler.main"]["controlled_by"] == "heatpumpsn"
    assert state["pumps"]["pump.rad1"]["controlled_by"] == "heatpumpsn"


def test_controller_relays_drive_pumps_and_boiler(scenario: Scenario) -> None:
    plant = Plant(scenario)
    lived_before = plant.rooms["room.living"].temperature

    plant.apply_controller("heater_physical", "ON")
    plant.apply_controller("pump_1_physical", "ON")
    plant.advance(1800)

    state = plant.snapshot()
    assert state["boilers"]["boiler.main"]["enabled"] is True
    assert state["boilers"]["boiler.main"]["firing"] is True
    assert state["circuits"]["circuit.rad1"]["pump_on"] is True
    assert state["circuits"]["circuit.rad2"]["pump_on"] is False
    assert plant.rooms["room.living"].temperature > lived_before

    plant.apply_controller("pump_1_physical", "OFF")
    plant.advance(60)
    assert plant.snapshot()["circuits"]["circuit.rad1"]["pump_on"] is False


def test_controller_mixer_position_is_mirrored(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.apply_controller("mixer_position", "37")
    plant.advance(2)
    assert plant.snapshot()["mixers"]["mixer.floor"]["position"] == pytest.approx(37.0, abs=0.5)


def test_floor_loop_without_valve_heats_with_the_pump(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.apply_controller("heater_physical", "ON")
    plant.apply_controller("floor_pump_physical", "ON")
    plant.advance(1800)
    # No valve on the floor loop: the pump alone gates the heat.
    assert plant.rooms["room.hall"].heat_input_kw > 0
    baseline = Plant(scenario.model_copy(deep=True))
    baseline.advance(1800)
    assert plant.rooms["room.hall"].temperature > baseline.rooms["room.hall"].temperature


def test_controller_setpoint_reaches_the_circuit(scenario: Scenario) -> None:
    plant = Plant(scenario)
    plant.apply_controller("floor_setpoint", "28.5")
    assert plant.circuits["circuit.floor"].cfg.supply_setpoint == 28.5
