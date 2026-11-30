"""Sensor platform for the heating simulator bridge."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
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
        SimSensor(coordinator, item)
        for item in coordinator.manifest.get("entries", [])
        if item.get("platform") == "sensor"
    ]
    async_add_entities(entities)


class SimSensor(SimEntity, SensorEntity):
    """A read-only simulator sensor."""

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator, entry)
        self._attr_native_unit_of_measurement = entry.get("unit")
        device_class = entry.get("device_class")
        if device_class:
            try:
                self._attr_device_class = SensorDeviceClass(device_class)
            except ValueError:
                self._attr_device_class = None

    @property
    def native_value(self) -> Any:
        value = self.sim_value
        if value is None:
            return None
        if self._attr_device_class == SensorDeviceClass.TIMESTAMP and isinstance(value, str):
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return None
        return value
