"""Adapter between the HeatpumpsN controller and the heating simulator.

HeatpumpsN remains the owner of the boiler, pumps and mixer. This process:

1. reads HeatpumpsN outputs (relays, mixer motion/direction),
2. writes them to the simulator actuators,
3. reads simulator temperatures and feeds them back to HeatpumpsN,
4. turns circuit demand from HA into HeatpumpsN demand intents.

Two HeatpumpsN transports are supported:

* ``hpn``  - the real firmware contract (``esp32dev_sim`` over REST + MQTT),
* ``mock`` - the built-in controller double (``mock_hpn.py``), for demos and
  tests without an ESP32 bench.

The mapping is explicit because HeatpumpsN firmware versions expose slightly
different key names.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from typing import Any

import httpx

log = logging.getLogger("hpn-adapter")

HPN_URL = os.getenv("HPN_URL", "http://192.168.1.50").rstrip("/")
HPN_MODE = os.getenv("HPN_MODE", "hpn").strip().lower()
SIM_URL = os.getenv("SIM_URL", "http://simulator:8088").rstrip("/")
SIM_TOKEN = os.getenv("SIM_API_TOKEN", "")
MQTT_URL = os.getenv("MQTT_URL", "")
MQTT_BASE = os.getenv("MQTT_BASE", "m2z").strip("/")
INTERVAL = float(os.getenv("ADAPTER_INTERVAL_S", "1"))
DEFAULT_FLOOR_SETPOINT = float(os.getenv("HPN_FLOOR_SETPOINT", "35"))

# HeatpumpsN circuit key -> (relay in /api/state, demand intent key)
HPN_CIRCUITS: dict[str, dict[str, str]] = {
    "rad1": {"relay": "rad1", "demand": "heating_loop_1"},
    "rad2": {"relay": "rad2", "demand": "heating_loop_2"},
    "floor": {"relay": "floor", "demand": "floor_heating"},
}

# HeatpumpsN circuit key -> simulator circuit id (overridable).
CIRCUIT_MAP: dict[str, str] = {
    "rad1": "circuit.ground",
    "rad2": "circuit.upstairs",
    "floor": "circuit.floor",
}


def _json_env(name: str) -> dict[str, str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        log.warning("invalid JSON in %s: %s", name, exc)
        return {}


CIRCUIT_MAP.update(_json_env("HPN_CIRCUIT_MAP"))

_mqtt_client: Any = None
_mqtt_connected = threading.Event()
_last_floor_setpoint: float | None = None
# Latched demand per simulator circuit, refreshed as a keep-alive every pass.
_demand_last: dict[str, str] = {}


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "on", "true", "yes", "heat", "open"}
    return False


def _resolve_sim_mapping(sim: dict[str, Any]) -> dict[str, str]:
    """Map HeatpumpsN circuits to simulator circuits that actually exist."""
    sim_circuits = set(sim.get("circuits", {}).keys())
    mapping = {key: circuit for key, circuit in CIRCUIT_MAP.items() if circuit in sim_circuits}
    if "rad1" not in mapping:
        for circuit in sorted(sim_circuits):
            if circuit not in mapping.values():
                mapping["rad1"] = circuit
                break
    if "rad2" not in mapping:
        for circuit in sorted(sim_circuits):
            if circuit not in mapping.values() and "floor" not in circuit:
                mapping["rad2"] = circuit
                break
    return mapping


# --------------------------------------------------------------------- HPN I/O


async def _hpn_state(client: httpx.AsyncClient) -> dict[str, Any] | None:
    try:
        response = await client.get(f"{HPN_URL}/api/state")
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001
        log.debug("HeatpumpsN state unavailable: %s", exc)
        return None


async def _hpn_preflight(client: httpx.AsyncClient) -> None:
    try:
        response = await client.get(f"{HPN_URL}/api/status")
        response.raise_for_status()
        info = response.json()
        log.info(
            "HeatpumpsN %s: version %s, emulation %s",
            HPN_URL,
            info.get("version"),
            (info.get("portal") or {}).get("emulation"),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("HeatpumpsN preflight failed (%s); continuing anyway", exc)


async def _hpn_set_temperatures(client: httpx.AsyncClient, sim: dict[str, Any]) -> None:
    boilers = sim.get("boilers", {})
    if not boilers:
        return
    boiler = next(iter(boilers.values()))
    circuits = sim.get("circuits", {})

    def clip(value: float | None) -> float | None:
        if value is None:
            return None
        return max(15.0, min(85.0, float(value)))

    relay_circuits = {
        key: circuits.get(cid) for key, cid in _resolve_sim_mapping(sim).items()
    }
    mix_circuit = relay_circuits.get("floor") or next(iter(relay_circuits.values()), None) or {}

    roles = {
        "boiler": clip(boiler.get("flow_temperature")),
        "return": clip(boiler.get("return_temperature")),
        "mix": clip((mix_circuit or {}).get("flow_temperature")),
    }
    payload = {role: value for role, value in roles.items() if value is not None}
    if not payload:
        return

    if HPN_MODE == "mock":
        try:
            response = await client.post(f"{HPN_URL}/api/sim/intent", json={"keepalive": True})
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            log.debug("demand keepalive failed: %s", exc)

    for role, value in payload.items():
        try:
            response = await client.post(
                f"{HPN_URL}/api/sim/temperature", json={"role": role, "value": value}
            )
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            log.debug("temperature injection %s failed: %s", role, exc)


async def _sim_state(client: httpx.AsyncClient) -> dict[str, Any] | None:
    headers = {"Authorization": f"Bearer {SIM_TOKEN}"} if SIM_TOKEN else {}
    try:
        response = await client.get(f"{SIM_URL}/api/v1/state", headers=headers)
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001
        log.debug("simulator state unavailable: %s", exc)
        return None


async def _sim_patch(client: httpx.AsyncClient, path: str, body: dict[str, Any]) -> None:
    headers = {"Authorization": f"Bearer {SIM_TOKEN}"} if SIM_TOKEN else {}
    try:
        response = await client.patch(f"{SIM_URL}{path}", headers=headers, json=body)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        log.warning("simulator command %s failed: %s", path, exc)


def _controlled(device: dict[str, Any]) -> bool:
    return device.get("controlled_by") == "heatpumpsn"


def _controller_circuits(sim: dict[str, Any]) -> set[str]:
    """Circuits whose pump is bound to the external controller."""
    controls = {name for name, pump in (sim.get("pumps") or {}).items() if _controlled(pump)}
    owned = set()
    for circuit_id, circuit in (sim.get("circuits") or {}).items():
        if controls and circuit.get("pump_on") is not None:
            # Match by the circuit's pump device when the ids line up.
            slug = circuit_id.split(".")[-1]
            if any(name.endswith(slug) for name in controls):
                owned.add(circuit_id)
    return owned


async def _apply_outputs(
    client: httpx.AsyncClient,
    sim: dict[str, Any],
    hpn: dict[str, Any],
) -> None:
    """Mirror HeatpumpsN outputs onto simulator devices it does not own.

    Scenarios can bind a pump, boiler or mixer to the controller (see
    ``HeatpumpsNLink``). Those devices are updated from the controller's MQTT
    state by the simulator itself; the adapter only drives the plain devices.
    """
    mapping = _resolve_sim_mapping(sim)
    relays = hpn.get("circuits") or {}

    pumps = sim.get("pumps", {})
    for key, circuit_id in mapping.items():
        info = relays.get(key) or {}
        on = _truthy(info.get("phys"))
        # A circuit whose pump is owned by the controller is already mirrored
        # by the simulator (controller link in the scenario).
        owned = circuit_id in _controller_circuits(sim)
        if not owned:
            await _sim_patch(client, f"/api/v1/circuits/{circuit_id}/pump", {"on": on})

    # Boiler output: the heater relay is on when any circuit is served.
    boilers = sim.get("boilers", {})
    boiler = next(iter(boilers.items()), None)
    if boiler is not None and not _controlled(boiler[1]):
        heater = _truthy((hpn.get("heater") or {}).get("phys"))
        await _sim_patch(client, f"/api/v1/boilers/{boiler[0]}", {"enabled": heater})

    # Mixer: HeatpumpsN owns the floor mixer; drive every mixer-bearing circuit.
    # An absent mixerMotion key means the firmware has no mixer on that output,
    # so the simulator mixer stays where it is.
    floor = relays.get("floor") or {}
    if "mixerMotion" not in floor:
        return
    motion = _truthy(floor.get("mixerMotion"))
    direction = floor.get("mixerDir")
    if not motion:
        command = "stop"
    elif _truthy(direction):
        command = "open"
    else:
        command = "close"
    mixers = sim.get("mixers", {})
    for circuit_id, circuit in sim.get("circuits", {}).items():
        if circuit.get("mixer_position") is None:
            continue
        if any(_controlled(mixer) for mixer in mixers.values()):
            continue
        await _sim_patch(client, f"/api/v1/circuits/{circuit_id}/mixer", {"command": command})


# --------------------------------------------------------------------- demands


def _demand_on(value: str) -> bool:
    return value.strip().lower() in {"1", "on", "true", "yes", "heat"}


def _on_demand(circuit_id: str, value: str) -> None:
    """Latch a demand message for a simulator circuit.

    The latched value is re-sent on every adapter pass, which doubles as the
    HeatpumpsN keep-alive: the controller drops a demand that is not refreshed.
    """
    key = next((k for k, cid in CIRCUIT_MAP.items() if cid == circuit_id), None)
    if key is None:
        log.debug("ignoring demand for unmapped circuit %s", circuit_id)
        return
    _demand_last[circuit_id] = "ON" if _demand_on(value) else "OFF"
    log.info("demand %s -> %s", circuit_id, _demand_last[circuit_id])
    # Push immediately; the adapter loop refreshes it every second afterwards.
    threading.Thread(target=_push_demands, daemon=True).start()


def _push_demands() -> None:
    """Send every latched demand to HeatpumpsN (called from the MQTT thread)."""
    if HPN_MODE == "mock":
        body: dict[str, Any] = {"keepalive": True}
        for circuit_id, value in _demand_last.items():
            key = next(k for k, cid in CIRCUIT_MAP.items() if cid == circuit_id)
            body[HPN_CIRCUITS[key]["demand"]] = _demand_on(value)
        _post_mock_intent(body)
        return

    if _mqtt_client is not None:
        for circuit_id, value in _demand_last.items():
            key = next(k for k, cid in CIRCUIT_MAP.items() if cid == circuit_id)
            _mqtt_client.publish(f"{MQTT_BASE}/cmd/{HPN_CIRCUITS[key]['demand']}", value)


def _on_setpoint(value: str) -> None:
    """Forward HA's floor setpoint to HeatpumpsN on the firmware topic."""
    global _last_floor_setpoint
    try:
        setpoint = float(value)
    except ValueError:
        return
    _last_floor_setpoint = setpoint
    if HPN_MODE == "mock":
        _post_mock_intent({"floor_setpoint": setpoint})
        return
    # The real controller listens on <base>/cmd/floor_setpoint (retained).
    if _mqtt_client is not None:
        _mqtt_client.publish(f"{MQTT_BASE}/cmd/floor_setpoint", f"{setpoint:.1f}", retain=True)


def _post_mock_intent(body: dict[str, Any]) -> None:
    """Fire-and-forget REST call for mock mode (called from the MQTT thread)."""

    def run() -> None:
        try:
            httpx.post(f"{HPN_URL}/api/sim/intent", json=body, timeout=5.0).raise_for_status()
        except Exception as exc:  # noqa: BLE001
            log.debug("mock intent failed: %s", exc)

    threading.Thread(target=run, daemon=True).start()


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
        client.subscribe(f"{MQTT_BASE}/setpoint/#")
        client.subscribe(f"{MQTT_BASE}/command/#")
        _mqtt_connected.set()
        log.info("adapter MQTT connected (%s/demand/#, %s/setpoint/#, %s/command/#)", MQTT_BASE, MQTT_BASE, MQTT_BASE)

    def on_disconnect(client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        _mqtt_connected.clear()
        log.warning("adapter MQTT disconnected: %s", reason_code)

    def on_message(client: Any, userdata: Any, message: Any) -> None:
        parts = message.topic.split("/")
        if len(parts) < 4 or parts[0] != MQTT_BASE:
            return
        value = message.payload.decode("utf-8", errors="replace")
        log.info("mqtt message %s = %s", message.topic, value)
        if parts[1] == "demand":
            _on_demand(parts[-1], value)
        elif parts[1] == "setpoint":
            _on_setpoint(value)
        elif parts[1] == "command":
            _on_command("/".join(parts[2:-1]), parts[-1], value)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="m2z-hpn-adapter")
    client.on_log = lambda c, u, level, buf: log.info("mqtt: %s", buf)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    try:
        client.connect(parsed.hostname or "localhost", parsed.port or 1883, keepalive=30)
        client.loop_start()
        _mqtt_client = client
    except Exception as exc:  # noqa: BLE001
        log.warning("adapter MQTT connection failed: %s", exc)

    def watch() -> None:
        while True:
            time.sleep(5)
            log.info(
                "mqtt state: connected=%s client=%s base=%s",
                _mqtt_connected.is_set(),
                _mqtt_client is not None,
                MQTT_BASE,
            )

    threading.Thread(target=watch, name="mqtt-watch", daemon=True).start()


def _on_command(sim_id: str, signal: str, value: str) -> None:
    """Accept HA/MQTT boiler or circuit-pump commands.

    HeatpumpsN normally owns these outputs, so a command is treated as an
    explicit override and appears in the log. It is intentionally not latched.
    """
    log.info("command %s/%s = %s (HeatpumpsN owns this output)", sim_id, signal, value)


async def run() -> None:
    _start_mqtt()
    log.info("adapter started: mode=%s HPN=%s SIM=%s MQTT=%s", HPN_MODE, HPN_URL, SIM_URL, MQTT_URL or "-")
    async with httpx.AsyncClient(timeout=5.0) as client:
        await _hpn_preflight(client)
        if _last_floor_setpoint is None and HPN_MODE == "mock":
            _post_mock_intent({"floor_setpoint": DEFAULT_FLOOR_SETPOINT, "keepalive": True})
        while True:
            if _mqtt_connected.is_set():
                # Refresh latched demands once per second (controller keep-alive).
                await asyncio.to_thread(_push_demands)
            sim = await _sim_state(client)
            if sim is not None:
                hpn = await _hpn_state(client)
                if hpn is not None:
                    await _apply_outputs(client, sim, hpn)
                await _hpn_set_temperatures(client, sim)
            await asyncio.sleep(INTERVAL)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    log.info("HeatpumpsN adapter: mode=%s HPN=%s SIM=%s", HPN_MODE, HPN_URL, SIM_URL)
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
