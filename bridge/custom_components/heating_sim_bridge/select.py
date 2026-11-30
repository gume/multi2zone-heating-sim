"""Select platform for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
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
        SimSelect(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "select"
    ]
    async_add_entities(entities)


class SimSelect(SimEntity, SelectEntity):
    """A select entity, used for scenario switching."""

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        self._attr_options: list[str] = []

    @property
    def options(self) -> list[str]:
        extra = (self.entry.get("extra") or {}).get("options")
        if extra:
            return list(extra)
        return [item["id"] for item in self.coordinator.scenarios]

    @property
    def current_option(self) -> str | None:
        value = self.sim_value
        return str(value) if value is not None else None

    async def async_select_option(self, option: str) -> None:
        await self.async_write(option)
