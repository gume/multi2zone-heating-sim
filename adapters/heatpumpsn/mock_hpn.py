"""HeatpumpsN controller double with the real controller's MQTT surface.

Two ways to use it:

* REST only (``python mock_hpn.py --port 8089``): the adapter drives the
  controller through ``/api/state`` and ``/api/sim/*``.
* MQTT (``--mqtt mqtt://mosquitto:1883``): the double additionally behaves like
  the real firmware on the broker, so Home Assistant's MQTT integration sees a
  HeatpumpsN controller without any custom component:

  publishes (retained where the firmware retains)
    homeassistant/<component>/hpn_<mac>/<object>/config   discovery
    heatpumpsn/controller/status                          online/offline
    heatpumpsn/controller/state/...                       entity states
  subscribes
    heatpumpsn/controller/cmd/heating_loop_1|2            ON/OFF
    heatpumpsn/controller/cmd/floor_heating               ON/OFF
    heatpumpsn/controller/cmd/floor_setpoint              5-80 C

The demand control is the same crude model as HeatpumpsN's floor_simulator
mock: a demanded circuit runs its pump, any demand calls the heater, and the
mixer is a deadband P controller on the injected ``mix`` temperature. It is a
contract double, not a model of the real L2/MPC control.
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request

log = logging.getLogger("hpn-mock")

TRAVEL_S = 120.0
DEMAND_TIMEOUT_S = 600.0
RELAY_KEYS = ("floor", "rad1", "rad2")

DEFAULT_BASE_TOPIC = "heatpumpsn/controller"
DEFAULT_DEVICE_ID = "heatpumpsn_000000000000"
DEFAULT_NODE_ID = "hpn_000000000000"
FIRMWARE_VERSION = "mock"
FLOOR_SETPOINT_MIN = 5.0
FLOOR_SETPOINT_MAX = 80.0


class MockController:
    """Stateful controller double, thread-safe for uvicorn and the MQTT loop."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.temps = {"boiler": 45.0, "return": 30.0, "mix": 35.0}
        self.intent = {"heating_loop_1": False, "heating_loop_2": False, "floor_heating": False}
        self.intent_ts = {k: time.time() for k in self.intent}
        self.dhw = False
        self.setpoint = 35.0
        self.pos = 0.0  # 0..1
        self.motion = False
        self.dir = 0
        self.follow = True
        self.manual = {k: False for k in RELAY_KEYS}
        self.last = time.time()
        self.boot = time.time()
        self.cycles = {k: 0 for k in ("heater", "rad1", "rad2", "floor", "mix_open", "mix_close")}
        self.relays = {k: False for k in RELAY_KEYS}
        self.heater = False
        self.revision = 0
        self.grad_trips = 0
        self._last_mix = (time.time(), 35.0)
        self.error_code = 0
        # MQTT bridge (set by MqttBridge)
        self.on_change = None

    # ------------------------------------------------------------------ model
    def demand(self, key: str) -> bool:
        return self.intent[key] and time.time() - self.intent_ts[key] < DEMAND_TIMEOUT_S

    def advance(self) -> None:
        with self._lock:
            now = time.time()
            dt = now - self.last
            self.last = now
            changed = False
            if self.follow:
                relays = {
                    "floor": self.demand("floor_heating"),
                    "rad1": self.demand("heating_loop_1"),
                    "rad2": self.demand("heating_loop_2"),
                }
            else:
                relays = dict(self.manual)
            relays["heater"] = any(relays.values())
            if relays != self.relays:
                changed = True
            for key in RELAY_KEYS:
                if relays[key] and not self.relays[key]:
                    self.cycles[key] += 1
            self.relays = relays
            self.heater = relays["heater"]

            before = (self.pos, self.motion, self.dir)
            if self.follow and relays["floor"]:
                error = self.setpoint - self.temps["mix"]
                low, high = 0.20, 0.85
                if error > 1.0 and self.pos < high:
                    self.motion, self.dir = True, 1
                elif error < -1.0 and self.pos > low:
                    self.motion, self.dir = True, -1
                elif abs(error) < 0.3:
                    self.motion, self.dir = False, 0
            elif self.follow:
                self.motion, self.dir = (self.pos > 0.0), (-1 if self.pos > 0.0 else 0)
            if self.motion:
                self.pos = min(max(self.pos + self.dir * dt / TRAVEL_S, 0.0), 1.0)
            if before != (self.pos, self.motion, self.dir):
                changed = True
            if changed:
                self.revision += 1
                if self.on_change is not None:
                    try:
                        self.on_change(self)
                    except Exception:  # noqa: BLE001
                        log.exception("state change callback failed")

    def state(self) -> dict[str, Any]:
        with self._lock:
            self.advance()
            demand_age = {k: int(time.time() - self.intent_ts[k]) for k in self.intent}

            def circuit(key: str, relay: str) -> dict[str, Any]:
                active = int(self.demand(key))
                return {
                    "intended": active,
                    "demand": active,
                    "cmd": int(self.relays[relay]),
                    "phys": int(self.relays[relay]),
                    "demandAge": demand_age[key],
                    "afterRun": 300,
                }

            floor = circuit("floor_heating", "floor")
            floor.update(
                mixerPos=round(self.pos * 100, 1),
                mixerTarget=0,
                mixerMotion=self.motion,
                mixerDir=self.dir,
            )
            return {
                "uptime": int(time.time() - self.boot),
                "mqtt": {"connected": False},
                "circuits": {
                    "rad1": circuit("heating_loop_1", "rad1"),
                    "rad2": circuit("heating_loop_2", "rad2"),
                    "floor": floor,
                },
                "temps": {
                    "boilerSupply": self.temps["boiler"],
                    "mixerForward": self.temps["mix"],
                    "return": self.temps["return"],
                },
                "heater": {"phys": int(self.heater)},
                "safety": {
                    "flags": [],
                    "errorCode": self.error_code,
                    "errorText": "No error" if not self.error_code else "gradient cutoff",
                },
                "system": {
                    "errorCode": self.error_code,
                    "errorText": "No error" if not self.error_code else "gradient cutoff",
                    "dhwActive": self.dhw,
                    "mixerIntegrator": 0,
                },
                "power": {
                    "floor": 10.0 * self.relays["floor"],
                    "rad1": 10.0 * self.relays["rad1"],
                    "rad2": 10.0 * self.relays["rad2"],
                    "mixer": 2.0 * self.motion,
                },
            }

    def sim_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self.advance()
            return {
                "enabled": True,
                "revision": self.revision,
                "temperatures": [
                    {"role": role, "value": value, "valid": True}
                    for role, value in self.temps.items()
                ],
                "relays": dict(self.relays),
                "mixer": {"motion": self.motion, "open": self.dir > 0, "position": round(self.pos, 4)},
            }

    # --------------------------------------------------------------- setters
    def set_temperature(self, role: str, value: float) -> None:
        with self._lock:
            if role not in self.temps:
                raise HTTPException(400, "unknown temperature role")
            if not isinstance(value, (int, float)) or not 15.0 <= value <= 85.0:
                raise HTTPException(400, "temperature out of range (15-85 C)")
            if role == "mix":
                t0, v0 = self._last_mix
                now = time.time()
                if now - t0 > 0.5 and abs(value - v0) / (now - t0) > 0.3:
                    self.grad_trips += 1
                    self.error_code = 102
                self._last_mix = (now, value)
            self.temps[role] = float(value)
            self.revision += 1

    def set_demand(self, key: str, on: bool) -> None:
        with self._lock:
            if key in self.intent:
                self.intent[key] = bool(on)
                self.intent_ts[key] = time.time()
            self.advance()

    def set_floor_setpoint(self, value: float) -> bool:
        if not FLOOR_SETPOINT_MIN <= value <= FLOOR_SETPOINT_MAX:
            return False
        with self._lock:
            self.setpoint = round(float(value), 1)
            self.advance()
        return True

    def set_intent(self, body: dict[str, Any]) -> None:
        with self._lock:
            for key in self.intent:
                if isinstance(body.get(key), bool):
                    self.intent[key] = body[key]
                    self.intent_ts[key] = time.time()
            if isinstance(body.get("floor_setpoint"), (int, float)):
                self.setpoint = float(body["floor_setpoint"])
            if isinstance(body.get("dhw_active"), bool):
                self.dhw = body["dhw_active"]
            if body.get("keepalive"):
                for key in self.intent_ts:
                    self.intent_ts[key] = time.time()
            self.advance()


# --------------------------------------------------------------------- MQTT


class MqttBridge:
    """Publish the firmware's MQTT topics and subscribe to its commands."""

    def __init__(
        self,
        controller: MockController,
        broker: str,
        base_topic: str = DEFAULT_BASE_TOPIC,
        device_id: str = DEFAULT_DEVICE_ID,
        node_id: str = DEFAULT_NODE_ID,
        publish_interval: float = 1.0,
        user: str | None = None,
        password: str | None = None,
    ) -> None:
        self.controller = controller
        self.broker = broker
        self.base = base_topic.rstrip("/")
        self.device_id = device_id
        self.node_id = node_id
        self.interval = publish_interval
        self.user = user
        self.password = password
        self.client: Any = None
        self.connected = False
        self.published = 0
        self.last_error = ""
        self._stop = threading.Event()
        self._state_cache: dict[str, Any] = {}
        controller.on_change = lambda _c: self._schedule_publish()

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        import paho.mqtt.client as mqtt

        from urllib.parse import urlparse

        url = self.broker if "://" in self.broker else "mqtt://" + self.broker
        parsed = urlparse(url)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"hpn-{self.node_id}")
        if self.user:
            client.username_pw_set(self.user, self.password or None)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        # The firmware registers an LWT so an offline controller is obvious.
        client.will_set(self._topic("status"), "offline", retain=True, qos=1)
        client.connect_async(parsed.hostname or "localhost", parsed.port or 1883, keepalive=30)
        client.loop_start()
        self.client = client
        threading.Thread(target=self._publish_loop, name="hpn-mqtt-publish", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self.client is not None:
            try:
                self.client.publish(self._topic("status"), "offline", retain=True, qos=1)
                time.sleep(0.2)
            finally:
                self.client.loop_stop()
                self.client.disconnect()

    @property
    def status(self) -> dict[str, Any]:
        return {"connected": self.connected, "broker": self.broker, "base_topic": self.base,
                "published": self.published, "last_error": self.last_error}

    # ------------------------------------------------------------ callbacks
    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self.connected = not reason_code.is_failure
        if not self.connected:
            log.warning("MQTT connect refused: %s", reason_code)
            return
        log.info("MQTT connected to %s", self.broker)
        client.subscribe(f"{self.base}/cmd/#")
        self._publish_discovery()
        client.publish(self._topic("status"), "online", retain=True, qos=1)
        self._publish_states(force=True)

    def _on_disconnect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self.connected = False

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        suffix = message.topic[len(self.base) + 1 :]
        value = message.payload.decode("utf-8", errors="replace").strip()
        if suffix in ("cmd/heating_loop_1", "cmd/heating_loop_2", "cmd/floor_heating"):
            on = value.upper() in ("ON", "1", "TRUE")
            self.controller.set_demand(suffix.split("/")[-1], on)
            self._publish_states(force=True)
        elif suffix == "cmd/floor_setpoint":
            try:
                setpoint = float(value)
            except ValueError:
                log.warning("rejected floor setpoint %r", value)
                return
            if not self.controller.set_floor_setpoint(setpoint):
                log.warning("floor setpoint %s out of range", setpoint)
                return
            self._publish_states(force=True)

    # ----------------------------------------------------------- publishing
    def _topic(self, suffix: str) -> str:
        return f"{self.base}/{suffix}"

    def _pub(self, suffix: str, payload: str, retain: bool = True) -> None:
        if self.client is None or not self.connected:
            return
        info = self.client.publish(self._topic(suffix), payload, qos=1, retain=retain)
        if info.rc != 0:
            self.last_error = f"publish {suffix} rc={info.rc}"
        else:
            self.published += 1

    def _config(self, component: str, object_id: str, payload: dict[str, Any]) -> None:
        if self.client is None or not self.connected:
            return
        topic = f"homeassistant/{component}/{self.node_id}/{object_id}/config"
        info = self.client.publish(topic, json.dumps(payload), qos=1, retain=True)
        if info.rc != 0:
            self.last_error = f"discovery {object_id} rc={info.rc}"
        else:
            self.published += 1

    def _entity(self, name: str, object_id: str) -> dict[str, Any]:
        return {
            "name": name,
            "unique_id": f"{self.device_id}_{object_id}",
            "object_id": object_id,
            "availability_topic": self._topic("status"),
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": {
                "identifiers": [self.device_id],
                "name": "HeatpumpsN Controller",
                "manufacturer": "HeatpumpsN",
                "model": "mock double",
                "sw_version": FIRMWARE_VERSION,
            },
        }

    def _publish_discovery(self) -> None:
        for object_id, name in (
            ("heating_loop_1", "Heating loop 1"),
            ("heating_loop_2", "Heating loop 2"),
            ("floor_heating", "Floor heating"),
        ):
            entity = self._entity(name, object_id)
            entity.update(
                state_topic=self._topic(f"state/{object_id}"),
                command_topic=self._topic(f"cmd/{object_id}"),
                payload_on="ON",
                payload_off="OFF",
                state_on="ON",
                state_off="OFF",
                icon="mdi:radiator",
            )
            self._config("switch", object_id, entity)

        for object_id, name, state_topic, device_class in (
            ("pump_1", "Pump 1", "state/pump_1_physical", "running"),
            ("pump_2", "Pump 2", "state/pump_2_physical", "running"),
            ("floor_pump", "Floor pump", "state/floor_pump_physical", "running"),
            ("heater", "Heater", "state/heater_physical", "heat"),
        ):
            entity = self._entity(name, object_id)
            entity.update(
                state_topic=self._topic(state_topic),
                payload_on="ON",
                payload_off="OFF",
                device_class=device_class,
            )
            self._config("binary_sensor", object_id, entity)

        for object_id, name, state_topic in (
            ("power_floor", "Floor pump power", "state/power_floor"),
            ("power_rad1", "Pump 1 power", "state/power_rad1"),
            ("power_rad2", "Pump 2 power", "state/power_rad2"),
            ("power_mixer", "Mixer motor power", "state/power_mixer"),
        ):
            entity = self._entity(name, object_id)
            entity.update(
                state_topic=self._topic(state_topic),
                device_class="power",
                unit_of_measurement="W",
                state_class="measurement",
                suggested_display_precision=1,
                icon="mdi:flash",
            )
            self._config("sensor", object_id, entity)

        mixer = self._entity("Mixer position", "mixer_position")
        mixer.update(
            state_topic=self._topic("state/mixer_position"),
            unit_of_measurement="%",
            state_class="measurement",
            suggested_display_precision=0,
            icon="mdi:valve",
        )
        self._config("sensor", "mixer_position", mixer)

        for object_id, name, state_topic in (
            ("temp_boiler", "Boiler supply temperature", "state/temp_boiler"),
            ("temp_return", "Floor return temperature", "state/temp_return"),
            ("temp_mix", "Mixer forward temperature", "state/temp_mix"),
        ):
            entity = self._entity(name, object_id)
            entity.update(
                state_topic=self._topic(state_topic),
                device_class="temperature",
                unit_of_measurement="°C",
                state_class="measurement",
                suggested_display_precision=1,
            )
            self._config("sensor", object_id, entity)

        setpoint = self._entity("Floor setpoint", "floor_setpoint")
        setpoint.update(
            state_topic=self._topic("state/floor_setpoint"),
            command_topic=self._topic("cmd/floor_setpoint"),
            min=FLOOR_SETPOINT_MIN,
            max=FLOOR_SETPOINT_MAX,
            step=0.5,
            unit_of_measurement="°C",
            mode="box",
            icon="mdi:thermostat",
            retain=True,
        )
        self._config("number", "floor_setpoint", setpoint)

        for object_id, name, state_topic in (
            ("system_error_code", "System error code", "state/system_error_code"),
            ("system_error_text", "System error text", "state/system_error_text"),
        ):
            entity = self._entity(name, object_id)
            entity.update(
                state_topic=self._topic(state_topic),
                entity_category="diagnostic",
                icon="mdi:alert-circle-outline",
            )
            self._config("sensor", object_id, entity)

    def _publish_states(self, force: bool = False) -> None:
        if self.client is None or not self.connected:
            return
        state = self.controller.state()
        circuits = state["circuits"]
        values: dict[str, Any] = {
            "heating_loop_1": "ON" if circuits["rad1"]["intended"] else "OFF",
            "heating_loop_2": "ON" if circuits["rad2"]["intended"] else "OFF",
            "floor_heating": "ON" if circuits["floor"]["intended"] else "OFF",
            "pump_1_physical": "ON" if circuits["rad1"]["phys"] else "OFF",
            "pump_2_physical": "ON" if circuits["rad2"]["phys"] else "OFF",
            "floor_pump_physical": "ON" if circuits["floor"]["phys"] else "OFF",
            "heater_physical": "ON" if state["heater"]["phys"] else "OFF",
            "power_floor": state["power"]["floor"],
            "power_rad1": state["power"]["rad1"],
            "power_rad2": state["power"]["rad2"],
            "power_mixer": state["power"]["mixer"],
            "mixer_position": int(round(state["circuits"]["floor"]["mixerPos"])),
            "temp_boiler": state["temps"]["boilerSupply"],
            "temp_return": state["temps"]["return"],
            "temp_mix": state["temps"]["mixerForward"],
            "floor_setpoint": self.controller.setpoint,
            "system_error_code": state["system"]["errorCode"],
            "system_error_text": state["system"]["errorText"],
        }
        for suffix, value in values.items():
            key = f"state/{suffix}"
            if not force and self._state_cache.get(key) == value:
                continue
            self._state_cache[key] = value
            if isinstance(value, bool):
                payload = "ON" if value else "OFF"
            elif isinstance(value, float):
                payload = f"{value:.1f}"
            else:
                payload = str(value)
            self._pub(key, payload)

    def _schedule_publish(self) -> None:
        # Called from the controller lock; publishing is cheap enough to run
        # inline (paho queues it) and the cache avoids redundant traffic.
        self._publish_states()

    def _publish_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._publish_states()
            except Exception:  # noqa: BLE001
                log.exception("publishing failed")
            self._stop.wait(self.interval)


# ----------------------------------------------------------------- FastAPI


def create_app(mock: MockController | None = None) -> FastAPI:
    controller = mock or MockController()
    app = FastAPI(title="HeatpumpsN mock controller")
    app.state.controller = controller

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        return {
            "ok": True,
            "version": FIRMWARE_VERSION,
            "build": FIRMWARE_VERSION,
            "hostname": "mock",
            "portal": {"emulation": True},
            "ramp": False,
        }

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return controller.state()

    @app.get("/api/sim")
    def sim() -> dict[str, Any]:
        return controller.sim_snapshot()

    @app.post("/api/sim/temperature")
    async def temperature(request: Request) -> dict[str, Any]:
        body = await request.json()
        controller.set_temperature(str(body.get("role")), body.get("value"))
        return {"ok": True, "role": body.get("role"), "value": body.get("value")}

    @app.post("/api/sim/intent")
    async def intent(request: Request) -> dict[str, Any]:
        controller.set_intent(await request.json())
        return {"ok": True, **controller.intent, "dhw_active": controller.dhw}

    @app.post("/api/sim/mode")
    async def mode(request: Request) -> dict[str, Any]:
        body = await request.json()
        with controller._lock:
            if isinstance(body.get("follow_controller"), bool):
                controller.follow = body["follow_controller"]
        return {"ok": True, **body}

    @app.post("/api/sim/overrides/clear")
    def clear() -> dict[str, Any]:
        with controller._lock:
            controller.manual = {k: False for k in RELAY_KEYS}
            controller.follow = True
        return {"ok": True}

    @app.get("/api/counters")
    def counters() -> dict[str, Any]:
        with controller._lock:
            return {"counters": [{"id": k, "cycles": v} for k, v in controller.cycles.items()]}

    @app.get("/api/config/runtime")
    def runtime() -> dict[str, Any]:
        return {"ha": {"floor_setpoint_shadow": controller.setpoint}}

    @app.get("/api/config/network")
    def network() -> dict[str, Any]:
        return {"mqtt_base_topic": DEFAULT_BASE_TOPIC, "mqtt_host": "", "mqtt_port": 1883}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="HeatpumpsN mock controller")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8089)
    parser.add_argument("--mqtt", default="", help="broker URL, e.g. mqtt://mosquitto:1883")
    parser.add_argument("--mqtt-base", default=DEFAULT_BASE_TOPIC)
    parser.add_argument("--mqtt-user", default=None)
    parser.add_argument("--mqtt-password", default=None)
    parser.add_argument("--device-id", default=DEFAULT_DEVICE_ID)
    parser.add_argument("--node-id", default=DEFAULT_NODE_ID)
    parser.add_argument("--publish-interval", type=float, default=1.0)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    controller = MockController()
    bridge = None
    if args.mqtt:
        bridge = MqttBridge(
            controller,
            broker=args.mqtt,
            base_topic=args.mqtt_base,
            device_id=args.device_id,
            node_id=args.node_id,
            publish_interval=args.publish_interval,
            user=args.mqtt_user,
            password=args.mqtt_password,
        )
        bridge.start()
        log.info("HeatpumpsN MQTT bridge publishing on %s", args.mqtt)

    import uvicorn

    app = create_app(controller)
    app.state.bridge = bridge
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        if bridge is not None:
            bridge.stop()


if __name__ == "__main__":
    main()
