"""Machine-readable capability description."""

from __future__ import annotations

from typing import Any


def describe() -> dict[str, Any]:
    return {
        "api_version": "v1",
        "schema_version": 1,
        "name": "Multi2Zone Heating Simulator",
        "role": "device-and-physics-simulator",
        "features": {
            "continuous_time": True,
            "pause_resume": True,
            "step": True,
            "advance": True,
            "deterministic": True,
            "scenarios": True,
            "faults": True,
            "mqtt": True,
            "rest": True,
            "websocket": True,
            "ha_bridge": True,
            "passive_cooling": True,
            "active_cooling": False,
            "vtherm": "optional_external",
            "room_controller": False,
            "demand_control": False,
        },
        "time": {
            "min_scale": 1,
            "max_scale": 300,
            "default_scale": 60,
            "default_step_s": 1,
            "modes": ["continuous", "manual"],
        },
        "device_types": {
            "boiler": {
                "commands": ["enabled", "setpoint"],
                "feedback": ["firing", "flow_temperature", "return_temperature", "fault"],
                "local_behaviour": ["setpoint_regulation", "min_on_off", "thermal_mass"],
            },
            "pump": {
                "commands": ["on"],
                "feedback": ["feedback", "fault"],
                "local_behaviour": ["overrun"],
            },
            "mixer": {
                "commands": ["open", "close", "stop", "position"],
                "feedback": ["position", "moving", "fault"],
                "local_behaviour": ["fixed_travel_speed"],
            },
            "radiator_valve": {
                "commands": ["on"],
                "feedback": ["feedback", "fault"],
                "local_behaviour": ["two_state"],
            },
            "ac": {
                "commands": ["mode", "target"],
                "feedback": ["current_temperature", "heating", "fault"],
                "local_behaviour": ["thermostat", "sensor_offset"],
            },
            "temperature_sensor": {
                "commands": ["value_override", "available", "offset", "frozen"],
                "feedback": ["value", "available", "fault"],
            },
            "room": {
                "commands": [],
                "feedback": ["temperature", "heat_input_kw"],
                "local_behaviour": ["thermal_mass", "outdoor_loss", "room_coupling"],
            },
            "level": {
                "commands": [],
                "feedback": [],
                "local_behaviour": ["grouping"],
            },
        },
        "fault_types": [
            "boiler_off",
            "boiler_fault",
            "boiler_feedback_mismatch",
            "boiler_slow_response",
            "pump_fault",
            "pump_feedback_mismatch",
            "mixer_stuck",
            "mixer_unreachable",
            "radiator_valve_stuck_open",
            "radiator_valve_stuck_closed",
            "radiator_valve_unreachable",
            "ac_fault",
            "sensor_unavailable",
            "sensor_frozen",
            "sensor_offset",
        ],
        "limits": {
            "max_rooms": 64,
            "max_circuits": 16,
            "max_boilers": 8,
            "max_faults": 256,
            "max_advance_s": 2592000,
        },
        "schemas": {
            "scenario": "/api/v1/schemas/scenario.json",
            "manifest": "/api/v1/schemas/manifest.json",
            "openapi": "/openapi.json",
        },
        "integration": {
            "ha_bridge": "heating_sim_bridge",
            "demand_layer": "multizone_heating",
            "controller": "heatpumpsn_esp32dev_sim",
            "thermostats": "optional_vtherm",
        },
    }
