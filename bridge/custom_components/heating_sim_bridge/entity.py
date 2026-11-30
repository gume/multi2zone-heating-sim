"""Base entity for heating simulator bridge entities."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HeatingSimCoordinator


def _short_name(name: str, device: dict[str, Any]) -> str:
    device_name = str(device.get("name", ""))
    if device_name and name.lower().startswith(device_name.lower() + " "):
        return name[len(device_name) + 1 :]
    return name


class SimEntity(CoordinatorEntity[HeatingSimCoordinator]):
    """An entity created from a simulator manifest entry."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HeatingSimCoordinator, entry: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{DOMAIN}_{entry['key']}"
        # Short names avoid HA's "<device name> <entity name>" duplication when
        # the entity already lives on its simulator device.
        self._attr_name = _short_name(entry.get("name", ""), entry.get("device") or {})

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def sim_value(self) -> Any:
        return self.coordinator.value(self.entry)

    @property
    def extra_sim_value(self) -> Any:
        return self.coordinator.value(self.entry)

    @property
    def device_info(self) -> DeviceInfo:
        device = self.entry.get("device") or {}
        info = DeviceInfo(
            identifiers={(DOMAIN, str(device.get("id", "simulator")))},
            name=str(device.get("name", "Heating simulator")),
            manufacturer="Heating Simulator",
            model=str(device.get("model", "simulator")),
        )
        room = device.get("room")
        if isinstance(room, dict) and room.get("name"):
            info["suggested_area"] = room["name"]
        return info

    async def async_write(self, value: Any) -> None:
        await self.coordinator.async_write(self.entry, value)
