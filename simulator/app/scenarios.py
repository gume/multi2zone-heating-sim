"""Scenario storage and templates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from .models import Scenario


class ScenarioError(ValueError):
    pass


class ScenarioStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.templates_dir = directory / "templates"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self._scenarios: dict[str, Scenario] = {}
        self.active_id: str | None = None
        self.reload()

    def reload(self) -> None:
        self._scenarios.clear()
        for path in sorted(self.directory.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                if not data:
                    continue
                scenario = Scenario.model_validate(data)
                self._scenarios[scenario.id] = scenario
            except Exception as exc:  # noqa: BLE001
                raise ScenarioError(f"{path.name}: {exc}") from exc

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "id": s.id,
                "name": s.name,
                "description": s.description,
                "tags": s.tags,
                "active": s.id == self.active_id,
                "rooms": len(s.rooms),
                "circuits": len(s.circuits),
            }
            for s in sorted(self._scenarios.values(), key=lambda x: x.id)
        ]

    def get(self, scenario_id: str) -> Scenario:
        try:
            return self._scenarios[scenario_id]
        except KeyError as exc:
            raise ScenarioError(f"unknown scenario: {scenario_id}") from exc

    def save(self, scenario: Scenario) -> Scenario:
        errors = scenario.validate_refs()
        if errors:
            raise ScenarioError("; ".join(errors))
        path = self.directory / f"{scenario.id}.yaml"
        path.write_text(
            yaml.safe_dump(scenario.model_dump(mode="json"), sort_keys=False),
            encoding="utf-8",
        )
        self._scenarios[scenario.id] = scenario
        return scenario

    def delete(self, scenario_id: str) -> None:
        if scenario_id == self.active_id:
            raise ScenarioError("cannot delete the active scenario")
        path = self.directory / f"{scenario_id}.yaml"
        if not path.exists():
            raise ScenarioError(f"unknown scenario: {scenario_id}")
        path.unlink()
        self._scenarios.pop(scenario_id, None)

    def template(self, name: str) -> dict[str, Any]:
        path = self.templates_dir / f"{name}.yaml"
        if not path.exists():
            raise ScenarioError(f"unknown template: {name}")
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def create_from_template(
        self, template: str, scenario_id: str, name: str | None, overrides: dict[str, Any]
    ) -> Scenario:
        data = self.template(template)
        data["id"] = scenario_id
        if name:
            data["name"] = name
        _deep_merge(data, overrides)
        scenario = Scenario.model_validate(data)
        return self.save(scenario)

    def import_text(self, text: str) -> Scenario:
        if text.lstrip().startswith("{"):
            data = json.loads(text)
        else:
            data = yaml.safe_load(text)
        scenario = Scenario.model_validate(data)
        return self.save(scenario)

    def export_text(self, scenario_id: str) -> str:
        scenario = self.get(scenario_id)
        return yaml.safe_dump(scenario.model_dump(mode="json"), sort_keys=False)


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> None:
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
