"""Optional MQTT publisher and command listener.

The simulator can publish telemetry and, in ``mqtt`` bridge mode, Home
Assistant discovery configs. In ``both`` mode discovery is disabled so the
custom integration remains the only owner of the entities.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)


def _topic_slug(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value)


class MqttPublisher:
    def __init__(
        self,
        url: str,
        base: str,
        mode: str,
        on_command: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self.url = url
        self.base = base.strip("/") or "m2z"
        self.mode = mode
        self.on_command = on_command
        self._client: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_publish = 0.0
        self._last_manifest: str = ""
        self.connected = False
        self.last_error: str | None = None

    # ------------------------------------------------------------------ setup
    def start(self) -> None:
        if not self.url or self.mode not in {"mqtt", "both"}:
            return
        try:
            import paho.mqtt.client as mqtt  # type: ignore
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"paho-mqtt not available: {exc}"
            log.warning(self.last_error)
            return

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="m2z-simulator")
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        self._client = client

        def run() -> None:
            while not self._stop.is_set():
                try:
                    host, port = _parse_url(self.url)
                    client.connect(host, port, keepalive=30)
                    client.loop_forever(retry_first_connection=False)
                except Exception as exc:  # noqa: BLE001
                    self.last_error = str(exc)
                    log.warning("MQTT connection failed: %s", exc)
                self.connected = False
                if self._stop.wait(5.0):
                    break

        self._thread = threading.Thread(target=run, name="mqtt", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    # --------------------------------------------------------------- callbacks
    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self.connected = True
        self.last_error = None
        client.subscribe(f"{self.base}/command/#")
        client.publish(f"{self.base}/availability", "online", retain=True)

    def _on_disconnect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self.connected = False

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        if self.on_command is None:
            return
        parts = message.topic.split("/")
        if len(parts) < 4 or parts[0] != self.base or parts[1] != "command":
            return
        sim_id = "/".join(parts[2:-1])
        signal = parts[-1]
        payload = message.payload.decode("utf-8", errors="replace")
        try:
            self.on_command(sim_id, signal, payload)
        except Exception as exc:  # noqa: BLE001
            log.warning("MQTT command failed: %s", exc)

    # --------------------------------------------------------------- publishing
    def publish_state(self, snapshot: dict[str, Any], manifest: dict[str, Any], force: bool = False) -> None:
        if self._client is None or not self.connected:
            return
        now = time.monotonic()
        if not force and now - self._last_publish < 1.0:
            return
        self._last_publish = now

        self._client.publish(f"{self.base}/state", json.dumps(snapshot), retain=False)
        for entry in manifest.get("entries", []):
            path = entry.get("state_path")
            value = _resolve(snapshot, path) if path else None
            if value is None:
                continue
            topic = f"{self.base}/state/{entry['sim_id']}/{entry['signal']}"
            self._client.publish(topic, _encode(value), retain=True)

        if self.mode == "mqtt":
            self.publish_discovery(manifest)

    def publish_discovery(self, manifest: dict[str, Any]) -> None:
        if self._client is None or not self.connected:
            return
        payload = json.dumps(manifest, sort_keys=True)
        if payload == self._last_manifest:
            return
        self._last_manifest = payload
        node = _topic_slug(manifest.get("entity_prefix", "hsim"))
        for entry in manifest.get("entries", []):
            platform = entry["platform"]
            object_id = entry["object_id"]
            state_topic = f"{self.base}/state/{entry['sim_id']}/{entry['signal']}"
            config: dict[str, Any] = {
                "name": entry["name"],
                "object_id": object_id,
                "unique_id": f"m2z_{object_id}",
                "state_topic": state_topic,
                "availability_topic": f"{self.base}/availability",
                "device": {
                    "identifiers": [f"m2z_{(entry.get('device') or {}).get('id', 'simulator')}"],
                    "name": (entry.get("device") or {}).get("name", "Heating simulator"),
                    "manufacturer": "Heating Simulator",
                    "model": (entry.get("device") or {}).get("model", "simulator"),
                },
            }
            if entry.get("device_class"):
                config["device_class"] = entry["device_class"]
            if entry.get("unit"):
                config["unit_of_measurement"] = entry["unit"]
            if entry.get("writable"):
                config["command_topic"] = f"{self.base}/command/{entry['sim_id']}/{entry['signal']}"
            extra = entry.get("extra") or {}
            if platform == "climate":
                config.update(
                    {
                        "current_temperature_topic": f"{self.base}/state/{entry['sim_id']}/temperature",
                        "temperature_command_topic": config.get("command_topic", ""),
                        "modes": extra.get("modes", ["off", "heat"]),
                        "min_temp": extra.get("min_temp", 5),
                        "max_temp": extra.get("max_temp", 35),
                    }
                )
            if platform == "number":
                config.update(
                    {
                        "min": extra.get("min", 0),
                        "max": extra.get("max", 100),
                        "step": extra.get("step", 1),
                    }
                )
            if platform == "select":
                config["options"] = extra.get("options", [])
            topic = f"homeassistant/{platform}/{node}/{object_id}/config"
            self._client.publish(topic, json.dumps(config), retain=True)


def _parse_url(url: str) -> tuple[str, int]:
    from urllib.parse import urlparse

    if "://" not in url:
        url = "mqtt://" + url
    parsed = urlparse(url)
    return parsed.hostname or "localhost", parsed.port or 1883


def _resolve(data: Any, path: list[str] | None) -> Any:
    if not path:
        return None
    value = data
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _encode(value: Any) -> str:
    if isinstance(value, bool):
        return "ON" if value else "OFF"
    if isinstance(value, (int, float)):
        return f"{value:g}" if isinstance(value, float) else str(value)
    return str(value)
