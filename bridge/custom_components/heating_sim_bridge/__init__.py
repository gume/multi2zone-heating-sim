"""Home Assistant bridge for the Multi2Zone heating simulator."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    PLATFORMS,
    SERVICE_ADVANCE,
    SERVICE_CLEAR_FAULTS,
    SERVICE_INJECT_FAULT,
    SERVICE_LOAD_SCENARIO,
    SERVICE_PAUSE,
    SERVICE_RESTORE_HA,
    SERVICE_SAVE_SCENARIO,
    SERVICE_SET_TIME_SCALE,
    SERVICE_SNAPSHOT_HA,
)
from .coordinator import HeatingSimCoordinator, SimulatorAuthError, SimulatorUnavailable

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the bridge from a config entry."""
    coordinator = HeatingSimCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except SimulatorAuthError as err:
        # A stale token is a configuration problem: surfacing it lets HA show
        # "Reconfigure" on the integration instead of retrying forever.
        raise ConfigEntryError(str(err)) from err
    except SimulatorUnavailable as err:
        raise ConfigEntryNotReady(str(err)) from err

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _coordinator(hass: HomeAssistant) -> HeatingSimCoordinator:
    entries: dict[str, HeatingSimCoordinator] = hass.data.get(DOMAIN, {})
    if not entries:
        raise HomeAssistantError("heating_sim_bridge is not configured")
    return next(iter(entries.values()))


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_LOAD_SCENARIO):
        return

    async def load_scenario(call: ServiceCall) -> None:
        scenario_id = call.data["scenario_id"]
        await _coordinator(hass).async_call(
            "POST", f"/api/v1/scenarios/{quote(str(scenario_id), safe='')}/load"
        )

    async def save_scenario(call: ServiceCall) -> None:
        body: dict[str, Any] = {"id": call.data["scenario_id"]}
        if call.data.get("name"):
            body["name"] = call.data["name"]
        await _coordinator(hass).async_call("POST", "/api/v1/scenarios/save-active", body)

    async def set_time_scale(call: ServiceCall) -> None:
        await _coordinator(hass).async_call("POST", "/api/v1/time", {"scale": call.data["scale"]})

    async def pause(call: ServiceCall) -> None:
        await _coordinator(hass).async_call("POST", "/api/v1/time", {"paused": call.data["paused"]})

    async def advance(call: ServiceCall) -> None:
        await _coordinator(hass).async_call(
            "POST", "/api/v1/time/advance", {"seconds": call.data["seconds"]}
        )

    async def inject_fault(call: ServiceCall) -> None:
        await _coordinator(hass).async_call(
            "POST",
            "/api/v1/faults",
            {
                "target": call.data["target"],
                "type": call.data["fault_type"],
                "params": call.data.get("params", {}),
            },
        )

    async def clear_faults(call: ServiceCall) -> None:
        await _coordinator(hass).async_call("DELETE", "/api/v1/faults")

    async def snapshot_ha(call: ServiceCall) -> None:
        await _coordinator(hass).async_call(
            "POST", "/api/v1/ha/snapshots", {"note": call.data.get("note", "")}
        )

    async def restore_ha(call: ServiceCall) -> None:
        snapshot_id = quote(str(call.data["snapshot_id"]), safe="")
        await _coordinator(hass).async_call(
            "POST", f"/api/v1/ha/snapshots/{snapshot_id}/restore"
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_LOAD_SCENARIO,
        load_scenario,
        schema=vol.Schema({vol.Required("scenario_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SAVE_SCENARIO,
        save_scenario,
        schema=vol.Schema(
            {vol.Required("scenario_id"): cv.string, vol.Optional("name"): cv.string}
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_TIME_SCALE,
        set_time_scale,
        schema=vol.Schema({vol.Required("scale"): vol.All(vol.Coerce(float), vol.Range(min=1, max=300))}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE,
        pause,
        schema=vol.Schema({vol.Required("paused"): cv.boolean}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADVANCE,
        advance,
        schema=vol.Schema({vol.Required("seconds"): vol.All(vol.Coerce(float), vol.Range(min=0.001))}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_INJECT_FAULT,
        inject_fault,
        schema=vol.Schema(
            {
                vol.Required("target"): cv.string,
                vol.Required("fault_type"): cv.string,
                vol.Optional("params", default={}): dict,
            }
        ),
    )
    hass.services.async_register(DOMAIN, SERVICE_CLEAR_FAULTS, clear_faults)
    hass.services.async_register(
        DOMAIN,
        SERVICE_SNAPSHOT_HA,
        snapshot_ha,
        schema=vol.Schema({vol.Optional("note", default=""): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RESTORE_HA,
        restore_ha,
        schema=vol.Schema({vol.Required("snapshot_id"): cv.string}),
    )
