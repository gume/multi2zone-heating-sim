"""Binary sensor platform for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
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
        SimBinarySensor(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "binary_sensor"
    ]
    async_add_entities(entities)


class SimBinarySensor(SimEntity, BinarySensorEntity):
    """A read-only simulator binary sensor."""

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        device_class = entry.get("device_class")
        if device_class:
            try:
                self._attr_device_class = BinarySensorDeviceClass(device_class)
            except ValueError:
                self._attr_device_class = None

    @property
    def is_on(self) -> bool:
        return bool(self.sim_value)

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if self.entry.get("signal") == "available":
            return True
        return True
