"""Valve platform for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.config_entries import ConfigEntry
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
        SimValve(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "valve"
    ]
    async_add_entities(entities)


class SimValve(SimEntity, ValveEntity):
    """A motorised mixer valve with position feedback."""

    _attr_reports_position = True
    _attr_supported_features = (
        ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE | ValveEntityFeature.SET_POSITION
    )

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        self._attr_current_valve_position = 0

    @property
    def current_valve_position(self) -> int | None:
        value = self.sim_value
        return int(round(float(value))) if value is not None else None

    @property
    def is_closed(self) -> bool:
        value = self.sim_value
        return value is not None and float(value) <= 0.5

    @property
    def is_opening(self) -> bool:
        return False

    @property
    def is_closing(self) -> bool:
        return False

    async def async_open_valve(self) -> None:
        await self.async_write(100)

    async def async_close_valve(self) -> None:
        await self.async_write(0)

    async def async_set_valve_position(self, position: int) -> None:
        await self.async_write(float(position))
