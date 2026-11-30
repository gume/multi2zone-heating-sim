from __future__ import annotations

import dataclasses
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def test_health_and_state(settings: Settings) -> None:
    with client(settings) as api:
        health = api.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["scenario"] == "demo-basic"

        state = api.get("/api/v1/state").json()
        assert state["scenario"]["id"] == "demo-basic"
        assert "boiler.main" in state["boilers"]
        # The default demo binds its boiler and pumps to the HeatpumpsN controller.
        assert len(state["rooms"]) == 6
        assert state["boilers"]["boiler.main"]["controlled_by"] == "heatpumpsn"
        assert state["pumps"]["pump.rad1"]["controlled_by"] == "heatpumpsn"
        assert state["time"]["scale"] == 60


def test_manifest_contains_device_entities(settings: Settings) -> None:
    with client(settings) as api:
        manifest = api.get("/api/v1/manifest").json()
        entries = {(e["sim_id"], e["signal"]): e for e in manifest["entries"]}
        assert ("boiler.main", "enabled") in entries
        assert entries[("boiler.main", "enabled")]["writable"] is True
        assert entries[("boiler.main", "enabled")]["write"]["path"] == "/api/v1/boilers/boiler.main"
        assert entries[("boiler.main", "enabled")]["object_id"] == "hsim_boiler_main_enable"
        assert entries[("sensor.living_temp", "temperature")]["object_id"] == "hsim_sensor_living_temp"
        assert ("valve.living", "on") in entries
        assert entries[("valve.living", "on")]["platform"] == "switch"
        assert ("sensor.living_temp", "temperature") in entries
        assert entries[("time", "sim_time")]["platform"] == "sensor"


def test_advance_and_actuators(settings: Settings) -> None:
    with client(settings) as api:
        before = api.get("/api/v1/state").json()
        after = api.post("/api/v1/time/advance", json={"seconds": 600}).json()
        assert after["time"]["sim_time"] > before["time"]["sim_time"]
        assert after["rooms"]["room.living"]["temperature"] != before["rooms"]["room.living"]["temperature"]

        result = api.patch("/api/v1/boilers/boiler.main", json={"enabled": False, "setpoint": 50}).json()
        assert result["enabled"] is False
        assert result["setpoint"] == 50

        result = api.patch("/api/v1/circuits/circuit.rad1/pump", json={"on": False}).json()
        assert result["pump_on"] is False

        result = api.patch("/api/v1/radiator-valves/valve.living", json={"on": False}).json()
        assert result["on"] is False

        result = api.patch("/api/v1/radiator-valves/valve.living", json={"on": True}).json()
        assert result["on"] is True

        result = api.patch("/api/v1/sensors/sensor.living_temp", json={"value": 17.5}).json()
        assert result["value"] == 17.5


def test_fault_lifecycle(settings: Settings) -> None:
    with client(settings) as api:
        created = api.post(
            "/api/v1/faults",
            json={"target": "boiler.main", "type": "boiler_fault"},
        )
        assert created.status_code == 200
        fault_id = created.json()["id"]
        api.post("/api/v1/time/advance", json={"seconds": 30})
        assert api.get("/api/v1/state").json()["boilers"]["boiler.main"]["fault"] is True

        removed = api.delete(f"/api/v1/faults/{fault_id}")
        assert removed.status_code == 200
        api.post("/api/v1/time/advance", json={"seconds": 30})
        assert api.get("/api/v1/state").json()["boilers"]["boiler.main"]["fault"] is False


def test_scenario_crud_and_export(settings: Settings) -> None:
    with client(settings) as api:
        listing = api.get("/api/v1/scenarios").json()
        assert listing["active"] == "demo-basic"
        assert any(s["id"] == "demo-basic" for s in listing["scenarios"])

        exported = api.get("/api/v1/scenarios/demo-basic/export")
        assert exported.status_code == 200
        data = yaml.safe_load(exported.text)
        data["id"] = "imported-demo"
        data["name"] = "Imported demo"
        imported = api.post(
            "/api/v1/scenarios/import",
            content=yaml.safe_dump(data),
            headers={"Content-Type": "application/x-yaml"},
        )
        assert imported.status_code == 200
        assert imported.json()["id"] == "imported-demo"

        loaded = api.post("/api/v1/scenarios/imported-demo/load")
        assert loaded.status_code == 200
        assert loaded.json()["scenario"]["id"] == "imported-demo"

        saved = api.post("/api/v1/scenarios/save-active", json={"id": "saved-demo"})
        assert saved.status_code == 200
        assert (settings.scenarios_dir / "saved-demo.yaml").exists()

        refused = api.delete("/api/v1/scenarios/imported-demo")
        assert refused.status_code == 400
        assert "active" in refused.json()["detail"]

        api.post("/api/v1/scenarios/demo-basic/load")
        deleted = api.delete("/api/v1/scenarios/imported-demo")
        assert deleted.status_code == 200


def test_scenario_template(settings: Settings) -> None:
    with client(settings) as api:
        created = api.post(
            "/api/v1/scenarios",
            json={"template": "basic", "id": "template-demo", "name": "From template"},
        )
        assert created.status_code == 200
        assert (settings.scenarios_dir / "template-demo.yaml").exists()


def test_validation_reports_errors(settings: Settings, scenario_data: dict) -> None:
    broken = yaml.safe_load(yaml.safe_dump(scenario_data))
    broken["circuits"][0]["boiler"] = "boiler.missing"
    with client(settings) as api:
        result = api.post("/api/v1/scenarios/validate", json={"scenario": broken}).json()
        assert result["valid"] is False
        assert any("unknown boiler" in error for error in result["errors"])


def test_test_hooks(settings: Settings, plain_scenario) -> None:
    # The test hooks are plant-level checks: run them on the controller-free
    # fixture so the boiler behaves on its own.
    with client(settings) as api:
        imported = api.post(
            "/api/v1/scenarios/import",
            content=yaml.safe_dump(plain_scenario.model_dump(mode="json")),
            headers={"Content-Type": "application/x-yaml"},
        )
        assert imported.status_code == 200, imported.text
        assert api.post("/api/v1/scenarios/test-basic/load").status_code == 200
        waited = api.post(
            "/api/v1/test/wait",
            json={
                "condition": "rooms['room.living']['temperature'] > 20.0",
                "timeout_sim_s": 3600,
                "poll_sim_s": 30,
            },
        ).json()
        assert waited["ok"] is True

        settled = api.post(
            "/api/v1/test/settle",
            json={
                "path": "rooms.room.living.temperature",
                "tolerance": 10.0,
                "stable_sim_s": 10,
                "timeout_sim_s": 60,
            },
        ).json()
        assert settled["ok"] is True

        asserted = api.post(
            "/api/v1/test/assert",
            json={
                "assertions": [
                    {"condition": "len(rooms) == 5", "message": "five rooms"},
                    {"condition": "circuits['circuit.ground']['pump_on'] == True", "message": "ground pump runs"},
                    {"condition": "boilers['boiler.main']['controlled_by'] == 'simulator'", "message": "plain plant"},
                ]
            },
        ).json()
        assert asserted["ok"] is True


def test_token_auth(settings: Settings) -> None:
    protected = dataclasses.replace(settings, api_token="secret")
    with client(protected) as api:
        assert api.get("/api/v1/state").status_code == 401
        assert api.get("/api/v1/state", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert api.get("/api/v1/state", headers={"Authorization": "Bearer secret"}).status_code == 200
        assert api.get("/api/v1/health").status_code == 200


def test_ha_token_storage(settings: Settings) -> None:
    with client(settings) as api:
        assert api.get("/api/v1/ha/token").json()["configured"] is False
        stored = api.post("/api/v1/ha/token", json={"token": "abc123"})
        assert stored.status_code == 200
        info = api.get("/api/v1/ha/token").json()
        assert info["configured"] is True
        assert info["token"] == "abc123"
        assert (Path(settings.data_dir) / "ha_token.json").exists()
