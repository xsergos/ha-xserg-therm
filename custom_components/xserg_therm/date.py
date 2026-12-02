from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .entity import XsergThermEntity
from .persistence import WINDOW_KEYS, window_date

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(XsergThermWindowDate(coordinator, key) for key in WINDOW_KEYS)


class XsergThermWindowDate(XsergThermEntity, DateEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: XsergThermCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._key = key

    @property
    def native_value(self) -> date:
        return window_date(self.coordinator.settings[self._key], dt_util.now().year)

    async def async_set_value(self, value: date) -> None:
        await self.coordinator.async_set_setting(self._key, [value.month, value.day])
