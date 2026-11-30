"""Entity manifest shared by the REST API, MQTT and the HA bridge."""

from __future__ import annotations

from typing import Any

from .models import Scenario, slug


def _entry(
    *,
    sim_id: str,
    signal: str,
    platform: str,
    object_id: str,
    name: str,
    state_path: list[str] | None,
    device_class: str | None = None,
    unit: str | None = None,
    writable: bool = False,
    write: dict[str, Any] | None = None,
    device: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "key": f"{sim_id}.{signal}",
        "sim_id": sim_id,
        "signal": signal,
        "platform": platform,
        "object_id": object_id,
        "name": name,
        "state_path": state_path,
        "device_class": device_class,
        "unit": unit,
        "writable": writable,
        "write": write,
        "device": device,
        "extra": extra or {},
    }


API_BASE = "/api/v1"

_ID_PREFIXES = ("boiler.", "circuit.", "pump.", "mixer.", "valve.", "ac.", "sensor.", "room.", "level.")


def sid(value: str) -> str:
    """Short, HA-friendly id fragment without the type prefix."""
    for prefix in _ID_PREFIXES:
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    return slug(value)


def build_manifest(scenario: Scenario, revision: int = 0) -> dict[str, Any]:
    prefix = scenario.ha.entity_prefix or "hsim"
    entries: list[dict[str, Any]] = []

    levels = {level.id: level for level in scenario.levels}
    rooms = {room.id: room for room in scenario.rooms}

    def room_device(room_id: str) -> dict[str, Any] | None:
        room = rooms.get(room_id)
        if room is None:
            return None
        level = levels.get(room.level)
        return {
            "id": room.id,
            "name": room.name,
            "model": "room",
            "level": level.name if level else room.level,
        }

    def device(device_id: str, name: str, model: str, room_id: str | None = None) -> dict[str, Any]:
        base = room_device(room_id) if room_id else None
        if base:
            return {
                "id": device_id,
                "name": name,
                "model": model,
                "room": base,
            }
        return {"id": device_id, "name": name, "model": model}

    # Outdoor and time.
    entries.append(
        _entry(
            sim_id="outdoor",
            signal="temperature",
            platform="sensor",
            object_id=f"{prefix}_outdoor_temperature",
            name="Outdoor temperature",
            state_path=["outdoor", "temperature"],
            device_class="temperature",
            unit="°C",
            device={"id": "outdoor", "name": "Outdoor", "model": "weather"},
        )
    )
    entries.append(
        _entry(
            sim_id="time",
            signal="sim_time",
            platform="sensor",
            object_id=f"{prefix}_sim_time",
            name="Simulator time",
            state_path=["time", "sim_time"],
            device_class="timestamp",
            device={"id": "simulator", "name": "Heating simulator", "model": "simulator"},
        )
    )
    entries.append(
        _entry(
            sim_id="time",
            signal="scale",
            platform="number",
            object_id=f"{prefix}_time_scale",
            name="Time scale",
            state_path=["time", "scale"],
            unit="x",
            writable=True,
            write={"method": "POST", "path": "/api/v1/time", "field": "scale"},
            device={"id": "simulator", "name": "Heating simulator", "model": "simulator"},
            extra={"min": 1, "max": 300, "step": 1},
        )
    )
    entries.append(
        _entry(
            sim_id="time",
            signal="paused",
            platform="switch",
            object_id=f"{prefix}_paused",
            name="Simulator paused",
            state_path=["time", "paused"],
            writable=True,
            write={"method": "POST", "path": "/api/v1/time", "field": "paused"},
            device={"id": "simulator", "name": "Heating simulator", "model": "simulator"},
        )
    )
    entries.append(
        _entry(
            sim_id="scenario",
            signal="active",
            platform="select",
            object_id=f"{prefix}_scenario",
            name="Scenario",
            state_path=["scenario", "id"],
            writable=True,
            write={"method": "POST", "path": "/api/v1/scenarios/{value}/load"},
            device={"id": "simulator", "name": "Heating simulator", "model": "simulator"},
        )
    )

    # Boilers.
    for boiler in scenario.boilers:
        dev = device(f"boiler.{boiler.id}", boiler.name, "boiler")
        base = f"{prefix}_boiler_{sid(boiler.id)}"
        entries.extend(
            [
                _entry(
                    sim_id=boiler.id,
                    signal="enabled",
                    platform="switch",
                    object_id=f"{base}_enable",
                    name=f"{boiler.name} enable",
                    state_path=["boilers", boiler.id, "enabled"],
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/boilers/{boiler.id}", "field": "enabled"},
                    device=dev,
                ),
                _entry(
                    sim_id=boiler.id,
                    signal="setpoint",
                    platform="number",
                    object_id=f"{base}_setpoint",
                    name=f"{boiler.name} setpoint",
                    state_path=["boilers", boiler.id, "setpoint"],
                    unit="°C",
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/boilers/{boiler.id}", "field": "setpoint"},
                    device=dev,
                    extra={"min": 5, "max": 90, "step": 0.5},
                ),
                _entry(
                    sim_id=boiler.id,
                    signal="flow_temperature",
                    platform="sensor",
                    object_id=f"{base}_flow_temperature",
                    name=f"{boiler.name} flow temperature",
                    state_path=["boilers", boiler.id, "flow_temperature"],
                    device_class="temperature",
                    unit="°C",
                    device=dev,
                ),
                _entry(
                    sim_id=boiler.id,
                    signal="return_temperature",
                    platform="sensor",
                    object_id=f"{base}_return_temperature",
                    name=f"{boiler.name} return temperature",
                    state_path=["boilers", boiler.id, "return_temperature"],
                    device_class="temperature",
                    unit="°C",
                    device=dev,
                ),
                _entry(
                    sim_id=boiler.id,
                    signal="firing",
                    platform="binary_sensor",
                    object_id=f"{base}_firing",
                    name=f"{boiler.name} firing",
                    state_path=["boilers", boiler.id, "firing"],
                    device_class="running",
                    device=dev,
                ),
                _entry(
                    sim_id=boiler.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{base}_fault",
                    name=f"{boiler.name} fault",
                    state_path=["boilers", boiler.id, "fault"],
                    device_class="problem",
                    device=dev,
                ),
            ]
        )

    # Circuits, pumps, mixers.
    for circuit in scenario.circuits:
        cbase = f"{prefix}_circuit_{sid(circuit.id)}"
        cdev = device(f"circuit.{circuit.id}", circuit.name, "circuit")
        entries.extend(
            [
                _entry(
                    sim_id=circuit.id,
                    signal="flow_temperature",
                    platform="sensor",
                    object_id=f"{cbase}_flow_temperature",
                    name=f"{circuit.name} flow temperature",
                    state_path=["circuits", circuit.id, "flow_temperature"],
                    device_class="temperature",
                    unit="°C",
                    device=cdev,
                ),
                _entry(
                    sim_id=circuit.id,
                    signal="return_temperature",
                    platform="sensor",
                    object_id=f"{cbase}_return_temperature",
                    name=f"{circuit.name} return temperature",
                    state_path=["circuits", circuit.id, "return_temperature"],
                    device_class="temperature",
                    unit="°C",
                    device=cdev,
                ),
            ]
        )

    for pump in scenario.pumps:
        pbase = f"{prefix}_pump_{sid(pump.id)}"
        pdev = device(f"pump.{pump.id}", pump.name, "pump")
        entries.extend(
            [
                _entry(
                    sim_id=pump.id,
                    signal="on",
                    platform="switch",
                    object_id=f"{pbase}_enable",
                    name=f"{pump.name} enable",
                    state_path=["pumps", pump.id, "on"],
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/pumps/{pump.id}", "field": "on"},
                    device=pdev,
                ),
                _entry(
                    sim_id=pump.id,
                    signal="feedback",
                    platform="binary_sensor",
                    object_id=f"{pbase}_feedback",
                    name=f"{pump.name} feedback",
                    state_path=["pumps", pump.id, "feedback"],
                    device_class="running",
                    device=pdev,
                ),
                _entry(
                    sim_id=pump.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{pbase}_fault",
                    name=f"{pump.name} fault",
                    state_path=["pumps", pump.id, "fault"],
                    device_class="problem",
                    device=pdev,
                ),
            ]
        )

    for mixer in scenario.mixers:
        mbase = f"{prefix}_mixer_{sid(mixer.id)}"
        mdev = device(f"mixer.{mixer.id}", mixer.name, "mixer")
        entries.extend(
            [
                _entry(
                    sim_id=mixer.id,
                    signal="position",
                    platform="valve",
                    object_id=f"{mbase}",
                    name=mixer.name,
                    state_path=["mixers", mixer.id, "position"],
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/mixers/{mixer.id}", "field": "position"},
                    device=mdev,
                    extra={"min": 0, "max": 100},
                ),
                _entry(
                    sim_id=mixer.id,
                    signal="position_sensor",
                    platform="sensor",
                    object_id=f"{mbase}_position",
                    name=f"{mixer.name} position",
                    state_path=["mixers", mixer.id, "position"],
                    unit="%",
                    device=mdev,
                ),
                _entry(
                    sim_id=mixer.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{mbase}_fault",
                    name=f"{mixer.name} fault",
                    state_path=["mixers", mixer.id, "fault"],
                    device_class="problem",
                    device=mdev,
                ),
            ]
        )

    # Radiator valves.
    for valve in scenario.radiator_valves:
        vbase = f"{prefix}_valve_{sid(valve.id)}"
        vdev = device(f"valve.{valve.id}", valve.name, "radiator_valve", valve.room)
        entries.extend(
            [
                _entry(
                    sim_id=valve.id,
                    signal="on",
                    platform="switch",
                    object_id=f"{vbase}_enable",
                    name=f"{valve.name} open",
                    state_path=["radiator_valves", valve.id, "on"],
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/radiator-valves/{valve.id}", "field": "on"},
                    device=vdev,
                ),
                _entry(
                    sim_id=valve.id,
                    signal="feedback",
                    platform="binary_sensor",
                    object_id=f"{vbase}_feedback",
                    name=f"{valve.name} feedback",
                    state_path=["radiator_valves", valve.id, "feedback"],
                    device_class="opening",
                    device=vdev,
                ),
                _entry(
                    sim_id=valve.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{vbase}_fault",
                    name=f"{valve.name} fault",
                    state_path=["radiator_valves", valve.id, "fault"],
                    device_class="problem",
                    device=vdev,
                ),
            ]
        )

    # ACs.
    for ac in scenario.acs:
        abase = f"{prefix}_ac_{sid(ac.id)}"
        adev = device(f"ac.{ac.id}", ac.name, "ac", ac.room)
        entries.extend(
            [
                _entry(
                    sim_id=ac.id,
                    signal="climate",
                    platform="climate",
                    object_id=abase,
                    name=ac.name,
                    state_path=["acs", ac.id, "current_temperature"],
                    writable=True,
                    write={"method": "PATCH", "path": f"/api/v1/acs/{ac.id}"},
                    device=adev,
                    extra={
                        "current_temperature_path": ["acs", ac.id, "current_temperature"],
                        "target_temperature_path": ["acs", ac.id, "target"],
                        "hvac_mode_path": ["acs", ac.id, "mode"],
                        "action_path": ["acs", ac.id, "heating"],
                        "modes": ["off", "heat"],
                        "min_temp": 5,
                        "max_temp": 35,
                    },
                ),
                _entry(
                    sim_id=ac.id,
                    signal="temperature",
                    platform="sensor",
                    object_id=f"{abase}_temperature",
                    name=f"{ac.name} temperature",
                    state_path=["acs", ac.id, "current_temperature"],
                    device_class="temperature",
                    unit="°C",
                    device=adev,
                ),
                _entry(
                    sim_id=ac.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{abase}_fault",
                    name=f"{ac.name} fault",
                    state_path=["acs", ac.id, "fault"],
                    device_class="problem",
                    device=adev,
                ),
            ]
        )

    # Room sensors.
    for sensor in scenario.sensors:
        if sensor.kind != "room":
            continue
        sbase = f"{prefix}_sensor_{sid(sensor.id)}"
        sdev = device(f"sensor.{sensor.id}", sensor.name, "temperature_sensor", sensor.room)
        entries.extend(
            [
                _entry(
                    sim_id=sensor.id,
                    signal="temperature",
                    platform="sensor",
                    object_id=sbase,
                    name=sensor.name,
                    state_path=["sensors", sensor.id, "value"],
                    device_class="temperature",
                    unit="°C",
                    device=sdev,
                ),
                _entry(
                    sim_id=sensor.id,
                    signal="available",
                    platform="binary_sensor",
                    object_id=f"{sbase}_available",
                    name=f"{sensor.name} available",
                    state_path=["sensors", sensor.id, "available"],
                    device_class="connectivity",
                    device=sdev,
                ),
                _entry(
                    sim_id=sensor.id,
                    signal="fault",
                    platform="binary_sensor",
                    object_id=f"{sbase}_fault",
                    name=f"{sensor.name} fault",
                    state_path=["sensors", sensor.id, "fault"],
                    device_class="problem",
                    device=sdev,
                ),
            ]
        )

    return {
        "api_version": "v1",
        "schema_version": 1,
        "scenario": {"id": scenario.id, "name": scenario.name, "revision": revision},
        "entity_prefix": prefix,
        "entries": entries,
    }
