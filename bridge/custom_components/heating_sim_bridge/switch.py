"""Switch platform for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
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
        SimSwitch(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "switch"
    ]
    async_add_entities(entities)


class SimSwitch(SimEntity, SwitchEntity):
    """A writable simulator switch."""

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        self._attr_is_on = False

    @property
    def is_on(self) -> bool:
        return bool(self.sim_value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_write(False)
