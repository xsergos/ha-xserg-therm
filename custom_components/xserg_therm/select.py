from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .core import AwayBoiler, Preset, Regulation, SeasonMode, StepTiming
from .entity import XsergThermEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            XsergThermSeasonModeSelect(coordinator),
            XsergThermAllRoomsPresetSelect(coordinator),
            XsergThermRegulationSelect(coordinator),
            XsergThermStepTimingSelect(coordinator),
            XsergThermAwayBoilerSelect(coordinator),
        ]
    )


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


class XsergThermAllRoomsPresetSelect(XsergThermEntity, SelectEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "all_rooms_preset")
        self._attr_options = [preset.value for preset in Preset]

    @property
    def current_option(self) -> str | None:
        coordinator = self.coordinator
        selected = {
            coordinator.selected_preset(room_id) for room_id in coordinator.rooms
        }
        return selected.pop().value if len(selected) == 1 else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_presets(
            list(self.coordinator.rooms), Preset(option)
        )


class XsergThermRegulationSelect(XsergThermEntity, SelectEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "regulation")
        self._attr_options = [regulation.value for regulation in Regulation]

    @property
    def current_option(self) -> str:
        return self.coordinator.settings["regulation"]

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_setting("regulation", Regulation(option).value)


class XsergThermStepTimingSelect(XsergThermEntity, SelectEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "step_timing")
        self._attr_options = [timing.value for timing in StepTiming]

    @property
    def current_option(self) -> str:
        return self.coordinator.settings["step_timing"]

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_setting(
            "step_timing", StepTiming(option).value
        )


class XsergThermAwayBoilerSelect(XsergThermEntity, SelectEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "away_boiler")
        self._attr_options = [mode.value for mode in AwayBoiler]

    @property
    def current_option(self) -> str:
        return self.coordinator.settings["away_boiler"]

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_setting(
            "away_boiler", AwayBoiler(option).value
        )
