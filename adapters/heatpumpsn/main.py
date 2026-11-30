"""Adapter between the HeatpumpsN controller and the heating simulator.

HeatpumpsN remains the owner of the boiler, pumps and mixer. This process:

1. reads HeatpumpsN outputs (relays, mixer direction),
2. writes them to the simulator actuators,
3. reads simulator temperatures and feeds them back to HeatpumpsN,
4. forwards circuit demands from MQTT to HeatpumpsN demand topics.

The mapping is explicit and configurable because HeatpumpsN firmware versions
expose slightly different key names.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import httpx

log = logging.getLogger("hpn-adapter")

HPN_URL = os.getenv("HPN_URL", "http://192.168.1.50").rstrip("/")
SIM_URL = os.getenv("SIM_URL", "http://simulator:8088").rstrip("/")
SIM_TOKEN = os.getenv("SIM_API_TOKEN", "")
MQTT_URL = os.getenv("MQTT_URL", "")
MQTT_BASE = os.getenv("MQTT_BASE", "m2z").strip("/")
INTERVAL = float(os.getenv("ADAPTER_INTERVAL_S", "1"))

HPN_BOILER_KEY = os.getenv("HPN_BOILER_KEY", "heater")
HPN_MIXER_MOTION = os.getenv("HPN_MIXER_MOTION", "mixerMotion")
HPN_MIXER_DIR = os.getenv("HPN_MIXER_DIR", "mixerDir")
HPN_PUMPS = [p.strip() for p in os.getenv("HPN_PUMPS", "pump_floor,pump_rad1,pump_rad2").split(",") if p.strip()]
def _json_env(name: str) -> dict[str, str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        log.warning("invalid JSON in %s: %s", name, exc)
        return {}


HPN_CIRCUIT_MAP: dict[str, str] = _json_env("HPN_CIRCUIT_MAP")
HPN_DEMANDS: dict[str, str] = _json_env("HPN_DEMANDS")

SIM_HEADERS = {"Authorization": f"Bearer {SIM_TOKEN}"} if SIM_TOKEN else {}

_mqtt_client: Any = None


def _find(data: Any, key: str) -> Any:
    """Find a key in a nested JSON object."""
    if isinstance(data, dict):
        if key in data:
            return data[key]
        for value in data.values():
            found = _find(value, key)
            if found is not None:
                return found
    elif isinstance(data, list):
        for value in data:
            found = _find(value, key)
            if found is not None:
                return found
    return None


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "on", "true", "yes", "heat", "open"}
    return False


async def _sim_state(client: httpx.AsyncClient) -> dict[str, Any] | None:
    try:
        response = await client.get(f"{SIM_URL}/api/v1/state", headers=SIM_HEADERS)
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001
        log.debug("simulator state unavailable: %s", exc)
        return None


async def _sim_patch(client: httpx.AsyncClient, path: str, body: dict[str, Any]) -> None:
    try:
        response = await client.patch(f"{SIM_URL}{path}", headers=SIM_HEADERS, json=body)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        log.warning("simulator command %s failed: %s", path, exc)


def _circuit_pump_map(sim: dict[str, Any]) -> dict[str, str]:
    circuits = sorted(sim.get("circuits", {}).keys())
    mapping: dict[str, str] = {}
    pumps = sorted(HPN_PUMPS)
    for index, circuit in enumerate(circuits):
        if circuit in HPN_CIRCUIT_MAP:
            mapping[circuit] = HPN_CIRCUIT_MAP[circuit]
        elif index < len(pumps):
            mapping[circuit] = pumps[index]
    return mapping


async def _apply_outputs(
    client: httpx.AsyncClient,
    sim: dict[str, Any],
    hpn: dict[str, Any],
) -> None:
    boilers = list(sim.get("boilers", {}).keys())
    if boilers:
        enabled = _truthy(_find(hpn, HPN_BOILER_KEY))
        await _sim_patch(client, f"/api/v1/boilers/{boilers[0]}", {"enabled": enabled})

    pump_map = _circuit_pump_map(sim)
    for circuit, pump_key in pump_map.items():
        on = _truthy(_find(hpn, pump_key))
        await _sim_patch(client, f"/api/v1/circuits/{circuit}/pump", {"on": on})

    for circuit in sim.get("circuits", {}):
        if sim["circuits"][circuit].get("mixer_position") is None:
            continue
        moving = _truthy(_find(hpn, HPN_MIXER_MOTION))
        direction = _find(hpn, HPN_MIXER_DIR)
        if not moving:
            command = "stop"
        elif _truthy(direction):
            command = "open"
        else:
            command = "close"
        await _sim_patch(client, f"/api/v1/circuits/{circuit}/mixer", {"command": command})


async def _feedback_temperatures(
    client: httpx.AsyncClient,
    sim: dict[str, Any],
) -> None:
    boilers = sim.get("boilers", {})
    if not boilers:
        return
    boiler = next(iter(boilers.values()))
    circuits = sim.get("circuits", {})
    first_circuit = next(iter(circuits.values()), {})
    payload = {
        "boiler": boiler.get("flow_temperature"),
        "return": boiler.get("return_temperature"),
        "mix": first_circuit.get("flow_temperature"),
        "outdoor": sim.get("outdoor", {}).get("temperature"),
    }
    try:
        response = await client.post(f"{HPN_URL}/api/sim/temperature", json=payload)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        log.debug("HeatpumpsN temperature injection failed: %s", exc)


async def _read_hpn(client: httpx.AsyncClient) -> dict[str, Any] | None:
    try:
        response = await client.get(f"{HPN_URL}/api/state")
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001
        log.debug("HeatpumpsN state unavailable: %s", exc)
        return None


def _start_mqtt() -> None:
    global _mqtt_client
    if not MQTT_URL:
        return
    try:
        import paho.mqtt.client as mqtt  # type: ignore
    except Exception as exc:  # noqa: BLE001
        log.warning("paho-mqtt unavailable: %s", exc)
        return

    from urllib.parse import urlparse

    url = MQTT_URL if "://" in MQTT_URL else "mqtt://" + MQTT_URL
    parsed = urlparse(url)

    def on_connect(client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        client.subscribe(f"{MQTT_BASE}/demand/#")
        log.info("adapter MQTT connected, listening on %s/demand/#", MQTT_BASE)

    def on_message(client: Any, userdata: Any, message: Any) -> None:
        parts = message.topic.split("/")
        circuit = parts[-1]
        demand = HPN_DEMANDS.get(circuit)
        if not demand:
            return
        value = message.payload.decode("utf-8", errors="replace")
        client.publish(f"{MQTT_BASE}/cmd/{demand}", value)
        log.info("demand %s -> %s = %s", circuit, demand, value)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="m2z-hpn-adapter")
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(parsed.hostname or "localhost", parsed.port or 1883, keepalive=30)
        client.loop_start()
        _mqtt_client = client
    except Exception as exc:  # noqa: BLE001
        log.warning("adapter MQTT connection failed: %s", exc)


async def run() -> None:
    _start_mqtt()
    async with httpx.AsyncClient(timeout=5.0) as client:
        while True:
            sim = await _sim_state(client)
            if sim is not None:
                hpn = await _read_hpn(client)
                if hpn is not None:
                    await _apply_outputs(client, sim, hpn)
                await _feedback_temperatures(client, sim)
            await asyncio.sleep(INTERVAL)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log.info("HeatpumpsN adapter: HPN=%s SIM=%s", HPN_URL, SIM_URL)
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
