from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .entity import XsergThermEntity

PARALLEL_UPDATES = 0

SWITCH_KEYS = ("auto", "ac_heat_enabled", "ac_ban", "boiler_ban")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(XsergThermSettingSwitch(coordinator, key) for key in SWITCH_KEYS)


class XsergThermSettingSwitch(XsergThermEntity, SwitchEntity):
    def __init__(self, coordinator: XsergThermCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._key = key

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.settings[self._key])

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_setting(self._key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_setting(self._key, False)
