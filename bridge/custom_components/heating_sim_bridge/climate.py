"""Climate platform for simulated heating-only ACs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_TEMPERATURE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HeatingSimCoordinator
from .entity import SimEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HeatingSimCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        SimAC(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "climate"
    ]
    async_add_entities(entities)


class SimAC(SimEntity, ClimateEntity):
    """A simulated heating-only AC with its own thermostat."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_target_temperature_step = 0.5
    _enable_turn_on_off_backwards_compat = False

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        extra = entry.get("extra") or {}
        self._attr_min_temp = float(extra.get("min_temp", 5))
        self._attr_max_temp = float(extra.get("max_temp", 35))

    @property
    def current_temperature(self) -> float | None:
        value = self.coordinator.extra_value(self.entry, "current_temperature_path")
        return float(value) if value is not None else None

    @property
    def target_temperature(self) -> float | None:
        value = self.coordinator.extra_value(self.entry, "target_temperature_path")
        return float(value) if value is not None else None

    @property
    def hvac_mode(self) -> HVACMode:
        value = self.coordinator.extra_value(self.entry, "hvac_mode_path")
        return HVACMode.OFF if value == "off" else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction:
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        active = bool(self.coordinator.extra_value(self.entry, "action_path"))
        return HVACAction.HEATING if active else HVACAction.IDLE

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        write = self.entry.get("write") or {}
        await self.coordinator.async_call(
            write.get("method", "PATCH"),
            write["path"],
            {"target": float(temperature)},
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        write = self.entry.get("write") or {}
        mode = "off" if hvac_mode == HVACMode.OFF else "heat"
        await self.coordinator.async_call(
            write.get("method", "PATCH"),
            write["path"],
            {"mode": mode},
        )
