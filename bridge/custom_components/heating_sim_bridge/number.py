"""Number platform for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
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
        SimNumber(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "number"
    ]
    async_add_entities(entities)


class SimNumber(SimEntity, NumberEntity):
    """A writable simulator number."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        extra = entry.get("extra") or {}
        self._attr_native_min_value = float(extra.get("min", 0))
        self._attr_native_max_value = float(extra.get("max", 100))
        self._attr_native_step = float(extra.get("step", 1))
        self._attr_native_unit_of_measurement = entry.get("unit")

    @property
    def native_value(self) -> float | None:
        value = self.sim_value
        return float(value) if value is not None else None

    async def async_set_native_value(self, value: float) -> None:
        await self.async_write(value)
