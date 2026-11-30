"""The mock controller's MQTT surface, tested through the simulator adapter.

The mock publishes the same topics as the real ``esp32dev_sim`` firmware, so
Home Assistant's MQTT integration discovers a HeatpumpsN controller without a
custom component. These tests use the in-process heatpumpsn-mock broker
"client" (the real MqttBridge against a fake paho client).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "adapters" / "heatpumpsn"))

import mock_hpn  # noqa: E402


class FakePublish:
    def __init__(self, rc: int = 0) -> None:
        self.rc = rc


class FakeClient:
    """Minimal paho stand-in that records publishes."""

    def __init__(self) -> None:
        self.messages: list[tuple[str, str, bool]] = []
        self.subscriptions: list[str] = []
        self.will: tuple[str, str, bool] | None = None

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> FakePublish:
        self.messages.append((topic, payload, retain))
        return FakePublish()

    def subscribe(self, topic: str) -> None:
        self.subscriptions.append(topic)

    def will_set(self, topic: str, payload: str, retain: bool = False, qos: int = 0) -> None:
        self.will = (topic, payload, retain)

    def connect_async(self, host: str, port: int, keepalive: int = 60) -> None:
        self.host = host
        self.port = port

    def loop_start(self) -> None:
        pass

    def loop_stop(self) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def username_pw_set(self, user: str, password: str | None = None) -> None:
        self.user = user

    def reconnect_delay_set(self, min_delay: int, max_delay: int) -> None:
        pass


@pytest.fixture()
def bridge(monkeypatch) -> tuple[mock_hpn.MqttBridge, FakeClient, mock_hpn.MockController]:
    fake = FakeClient()
    fake_module = type(sys)("paho")
    client_module = type(sys)("paho.mqtt.client")
    client_module.CallbackAPIVersion = type("CallbackAPIVersion", (), {"VERSION2": 2})
    client_module.Client = lambda *args, **kwargs: fake
    monkeypatch.setitem(sys.modules, "paho", fake_module)
    monkeypatch.setitem(sys.modules, "paho.mqtt", type(sys)("paho.mqtt"))
    monkeypatch.setitem(sys.modules, "paho.mqtt.client", client_module)

    controller = mock_hpn.MockController()
    mqtt = mock_hpn.MqttBridge(controller, broker="mqtt://broker:1883")
    mqtt.start()
    # The fake never connects by itself: simulate a successful connection.
    mqtt.connected = True
    mqtt._on_connect(fake, None, None, type("RC", (), {"is_failure": False})())
    return mqtt, fake, controller


def _topics(client: FakeClient) -> dict[str, str]:
    return {topic: payload for topic, payload, _retain in client.messages}


def test_discovery_matches_the_firmware_contract(bridge) -> None:
    _mqtt, fake, _controller = bridge
    topics = _topics(fake)

    entity = "homeassistant/switch/hpn_000000000000/heating_loop_1/config"
    assert entity in topics
    config = json.loads(topics[entity])
    assert config["command_topic"] == "heatpumpsn/controller/cmd/heating_loop_1"
    assert config["state_topic"] == "heatpumpsn/controller/state/heating_loop_1"
    assert config["availability_topic"] == "heatpumpsn/controller/status"
    assert config["device"]["manufacturer"] == "HeatpumpsN"

    assert "homeassistant/binary_sensor/hpn_000000000000/heater/config" in topics
    assert "homeassistant/sensor/hpn_000000000000/mixer_position/config" in topics
    assert "homeassistant/sensor/hpn_000000000000/temp_boiler/config" in topics
    number = json.loads(topics["homeassistant/number/hpn_000000000000/floor_setpoint/config"])
    assert number["command_topic"] == "heatpumpsn/controller/cmd/floor_setpoint"
    assert number["min"] == 5.0 and number["max"] == 80.0

    assert fake.subscriptions == ["heatpumpsn/controller/cmd/#"]
    assert fake.will == ("heatpumpsn/controller/status", "offline", True)
    assert topics["heatpumpsn/controller/status"] == "online"


def test_demands_and_setpoint_arrive_over_mqtt(bridge) -> None:
    mqtt, fake, controller = bridge
    mqtt._on_message(
        fake,
        None,
        type("Msg", (), {"topic": "heatpumpsn/controller/cmd/heating_loop_1", "payload": b"ON"})(),
    )
    state = controller.state()
    assert state["circuits"]["rad1"]["intended"] == 1
    assert state["circuits"]["rad2"]["intended"] == 0
    assert state["heater"]["phys"] == 1

    mqtt._on_message(
        fake,
        None,
        type("Msg", (), {"topic": "heatpumpsn/controller/cmd/floor_setpoint", "payload": b"41.5"})(),
    )
    assert controller.setpoint == 41.5


def test_out_of_range_setpoint_is_rejected(bridge) -> None:
    mqtt, fake, controller = bridge
    before = controller.setpoint
    mqtt._on_message(
        fake,
        None,
        type("Msg", (), {"topic": "heatpumpsn/controller/cmd/floor_setpoint", "payload": b"120"})(),
    )
    assert controller.setpoint == before


def test_states_follow_the_model(bridge) -> None:
    mqtt, fake, controller = bridge
    controller.set_intent({"floor_heating": True})
    controller.set_temperature("mix", 30.0)
    mqtt._publish_states(force=True)
    topics = _topics(fake)
    assert topics["heatpumpsn/controller/state/floor_heating"] == "ON"
    assert topics["heatpumpsn/controller/state/pump_1_physical"] == "OFF"
    # Running pump power is published as watts.
    assert topics["heatpumpsn/controller/state/power_floor"] in {"10.0", "10.00"}
