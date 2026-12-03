from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .core import TargetSource
from .entity import XsergThermRoomEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    for room_id in coordinator.rooms:
        async_add_entities(
            [XsergThermResetOverrideButton(coordinator, room_id)],
            config_subentry_id=room_id,
        )


class XsergThermResetOverrideButton(XsergThermRoomEntity, ButtonEntity):
    def __init__(self, coordinator: XsergThermCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "reset_override")

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        decision = None if data is None else data.rooms.get(self._room_id)
        return (
            super().available
            and decision is not None
            and decision.source is TargetSource.OVERRIDE
        )

    async def async_press(self) -> None:
        await self.coordinator.async_reset_override(self._room_id)
