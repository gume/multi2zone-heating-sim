from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from app.config import Settings
from app.models import Scenario

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = REPO_ROOT / "scenarios"


@pytest.fixture()
def scenario_data() -> dict:
    return yaml.safe_load((SCENARIOS / "demo-basic.yaml").read_text(encoding="utf-8"))


@pytest.fixture()
def scenario(scenario_data: dict) -> Scenario:
    return Scenario.model_validate(scenario_data)


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    scenarios = tmp_path / "scenarios"
    shutil.copytree(SCENARIOS, scenarios)
    data = tmp_path / "data"
    return Settings(
        scenarios_dir=scenarios,
        data_dir=data,
        api_token="",
        ha_url="http://localhost:8123",
        ha_token="",
        mqtt_url="",
        mqtt_base="m2z",
        bridge_mode="rest",
    )
