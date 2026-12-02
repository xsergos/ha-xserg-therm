from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .core import SeasonMode
from .entity import XsergThermEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([XsergThermSeasonModeSelect(entry.runtime_data)])


class XsergThermSeasonModeSelect(XsergThermEntity, SelectEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "season_mode")
        self._attr_options = [mode.value for mode in SeasonMode]

    @property
    def current_option(self) -> str:
        return self.coordinator.settings["season_mode"]

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_setting(
            "season_mode", SeasonMode(option).value
        )
