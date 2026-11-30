"""End-to-end test: mock HeatpumpsN <- adapter -> simulator.

Runs the real simulator and the real adapter code against the in-process
HeatpumpsN controller double, so the whole controller loop is exercised
without an ESP32 bench.
"""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "simulator"))
sys.path.insert(0, str(REPO / "adapters" / "heatpumpsn"))

import main as adapter  # noqa: E402
import mock_hpn  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

HPN_URL = "http://hpn"
SIM_URL = "http://sim"


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        scenarios_dir=REPO / "scenarios",
        data_dir=tmp_path / "data",
        api_token="",
        ha_url="http://localhost:8123",
        ha_token="",
        mqtt_url="",
        mqtt_base="m2z",
        bridge_mode="rest",
    )


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def simulator(settings: Settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=SIM_URL)
        try:
            yield client
        finally:
            await client.aclose()


@asynccontextmanager
async def mock_controller():
    app = mock_hpn.create_app()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HPN_URL)
    try:
        yield client
    finally:
        await client.aclose()


def _wire(monkeypatch, sim: httpx.AsyncClient) -> None:
    """Point the adapter at the in-process simulator."""

    async def sim_state(client):
        response = await sim.get("/api/v1/state")
        response.raise_for_status()
        return response.json()

    async def sim_patch(client, path, body):
        response = await sim.patch(path, json=body)
        response.raise_for_status()

    monkeypatch.setattr(adapter, "HPN_URL", HPN_URL)
    monkeypatch.setattr(adapter, "_sim_state", sim_state)
    monkeypatch.setattr(adapter, "_sim_patch", sim_patch)


@pytest.mark.anyio
async def test_adapter_drives_simulator_from_mock_controller(settings, monkeypatch) -> None:
    async with simulator(settings) as sim, mock_controller() as hpn:
        _wire(monkeypatch, sim)
        monkeypatch.setattr(adapter, "HPN_MODE", "mock")

        # No demand: adapter releases every output.
        await adapter._apply_outputs(hpn, await adapter._sim_state(None), (await hpn.get("/api/state")).json())
        await adapter._hpn_set_temperatures(hpn, await adapter._sim_state(None))

        state = (await sim.get("/api/v1/state")).json()
        assert state["circuits"]["circuit.ground"]["pump_on"] is False
        assert state["boilers"]["boiler.main"]["enabled"] is False
        # The mock reports no mixer on the floor output, so the mixer is left alone.
        assert state["mixers"]["mixer.ground"]["position"] == 100.0

        # Inject a demand on heating_loop_1 (circuit.ground).
        await hpn.post("/api/sim/intent", json={"heating_loop_1": True})
        await adapter._apply_outputs(hpn, await adapter._sim_state(None), (await hpn.get("/api/state")).json())

        state = (await sim.get("/api/v1/state")).json()
        assert state["circuits"]["circuit.ground"]["pump_on"] is True
        assert state["circuits"]["circuit.upstairs"]["pump_on"] is False
        assert state["boilers"]["boiler.main"]["enabled"] is True

        # Simulator temperatures flow back into the controller.
        await adapter._hpn_set_temperatures(hpn, state)
        roles = {t["role"]: t["value"] for t in (await hpn.get("/api/sim")).json()["temperatures"]}
        assert roles["boiler"] == pytest.approx(state["boilers"]["boiler.main"]["flow_temperature"], abs=0.01)
        assert 15.0 <= roles["mix"] <= 85.0
        assert 15.0 <= roles["return"] <= 85.0


@pytest.mark.anyio
async def test_mixer_is_driven_when_firmware_reports_motion(settings, monkeypatch) -> None:
    async with simulator(settings) as sim, mock_controller() as hpn:
        _wire(monkeypatch, sim)
        monkeypatch.setattr(adapter, "HPN_MODE", "mock")

        # Make the simulator mixer start closed, then ask the controller to open it.
        await sim.patch("/api/v1/mixers/mixer.ground", json={"position": 0})

        state = (await hpn.get("/api/state")).json()
        state["circuits"]["floor"].update(mixerMotion=True, mixerDir=1)
        await adapter._apply_outputs(hpn, await adapter._sim_state(None), state)

        mixer = (await sim.get("/api/v1/state")).json()["mixers"]["mixer.ground"]
        assert mixer["target_position"] == 100.0


@pytest.mark.anyio
async def test_demand_message_routing(monkeypatch) -> None:
    async with mock_controller() as hpn:
        monkeypatch.setattr(adapter, "HPN_URL", HPN_URL)
        monkeypatch.setattr(adapter, "HPN_MODE", "mock")

        seen: dict = {}
        monkeypatch.setattr(adapter, "_post_mock_intent", lambda body: seen.update(body))
        adapter._on_demand("circuit.upstairs", "ON")
        # The push also carries the keep-alive flag the mock uses to refresh
        # demand timestamps.
        assert seen == {"keepalive": True, "heating_loop_2": True}

        seen.clear()
        adapter._on_demand("circuit.unknown", "ON")
        assert seen == {}

        adapter._on_setpoint("42.5")
        assert adapter._last_floor_setpoint == 42.5
