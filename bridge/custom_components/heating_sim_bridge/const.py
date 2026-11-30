"""Constants for the heating simulator bridge."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "heating_sim_bridge"

CONF_URL: Final = "url"
CONF_TOKEN: Final = "token"
CONF_PREFIX: Final = "prefix"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_URL: Final = "http://simulator:8088"
DEFAULT_PREFIX: Final = "hsim"
DEFAULT_SCAN_INTERVAL: Final = 2

PLATFORMS: Final = [
    "sensor",
    "binary_sensor",
    "switch",
    "number",
    "valve",
    "climate",
    "select",
]

SERVICE_LOAD_SCENARIO: Final = "load_scenario"
SERVICE_SAVE_SCENARIO: Final = "save_scenario"
SERVICE_SET_TIME_SCALE: Final = "set_time_scale"
SERVICE_PAUSE: Final = "pause"
SERVICE_ADVANCE: Final = "advance"
SERVICE_INJECT_FAULT: Final = "inject_fault"
SERVICE_CLEAR_FAULTS: Final = "clear_faults"
SERVICE_SNAPSHOT_HA: Final = "snapshot_ha"
SERVICE_RESTORE_HA: Final = "restore_ha"
