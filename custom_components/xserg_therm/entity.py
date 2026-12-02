from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, HUB_NAME, MANUFACTURER
from .coordinator import XsergThermCoordinator


class XsergThermEntity(CoordinatorEntity[XsergThermCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: XsergThermCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=HUB_NAME,
            manufacturer=MANUFACTURER,
            entry_type=DeviceEntryType.SERVICE,
        )


class XsergThermRoomEntity(CoordinatorEntity[XsergThermCoordinator]):
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: XsergThermCoordinator, room_id: str, key: str
    ) -> None:
        super().__init__(coordinator)
        room = coordinator.rooms[room_id]
        self._room_id = room_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{room_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, room_id)},
            name=room.name,
            manufacturer=MANUFACTURER,
            model="Room",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=coordinator.hub_device_id,
        )
