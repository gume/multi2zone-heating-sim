"""Every writable manifest entry must produce a real simulator command."""

from __future__ import annotations

import dataclasses

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.manifest import build_manifest
from app.models import Scenario


def _sample_value(entry: dict) -> object:
    path = "/".join(entry.get("state_path") or [])
    if entry["platform"] == "switch":
        return not path.endswith(("paused",))
    if entry["platform"] == "number":
        return 45.0
    if entry["platform"] == "valve":
        return 50.0
    if entry["platform"] == "select":
        return "demo-basic"
    if entry["platform"] == "climate":
        return 21.5
    return True


def test_all_writable_entries_are_addressable(settings: Settings, scenario: Scenario) -> None:
    manifest = build_manifest(scenario)
    writable = [entry for entry in manifest["entries"] if entry["writable"]]
    assert writable, "expected writable entities"

    with TestClient(create_app(settings)) as api:
        for entry in writable:
            write = entry["write"]
            method = write["method"]
            path = write["path"]
            field = write.get("field")
            value = _sample_value(entry)

            if "{value}" in path:
                response = api.request(method, path.replace("{value}", str(value)))
            else:
                body = {field: value} if field else {}
                response = api.request(method, path, json=body)
            assert response.status_code < 400, f"{entry['key']} -> {method} {path}: {response.text}"


def test_writes_reach_the_plant(settings: Settings, scenario: Scenario) -> None:
    with TestClient(create_app(settings)) as api:
        manifest = api.get("/api/v1/manifest").json()
        entries = {entry["key"]: entry for entry in manifest["entries"]}

        api.patch(entries["boiler.main.setpoint"]["write"]["path"], json={"setpoint": 61.0})
        api.patch(entries["valve.living.on"]["write"]["path"], json={"on": False})
        api.patch(entries["ac.office.climate"]["write"]["path"], json={"target": 24.0})
        api.post(entries["time.scale"]["write"]["path"], json={"scale": 120.0})

        state = api.get("/api/v1/state").json()
        assert state["boilers"]["boiler.main"]["setpoint"] == 61.0
        assert state["radiator_valves"]["valve.living"]["on"] is False
        assert state["acs"]["ac.office"]["target"] == 24.0
        assert state["time"]["scale"] == 120.0

        # Reload resets the plant, so scenario switching must happen last.
        api.post(entries["scenario.active"]["write"]["path"].replace("{value}", "demo-basic"))
        state = api.get("/api/v1/state").json()
        assert state["scenario"]["id"] == "demo-basic"
