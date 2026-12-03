from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    DEFAULT_MAX_VALUE,
    DEFAULT_MIN_VALUE,
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TARGET_STEP_FALLBACK
from .coordinator import Limits, XsergThermConfigEntry, XsergThermCoordinator
from .core import Preset
from .entity import XsergThermEntity, XsergThermRoomEntity
from .persistence import (
    COOL_PRESETS,
    CURVE_STEPS,
    HEAT_PRESETS,
    KIND_COOL,
    KIND_HEAT,
    KIND_WEIGHT,
    curve_key,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class XsergThermNumberDescription(NumberEntityDescription):
    mode: NumberMode = NumberMode.BOX
    entity_category: EntityCategory | None = EntityCategory.CONFIG


def _temperature(
    key: str, low: float, high: float, step: float
) -> XsergThermNumberDescription:
    return XsergThermNumberDescription(
        key=key,
        translation_key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=step,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
    )


def _delta(
    key: str, low: float, high: float, step: float
) -> XsergThermNumberDescription:
    return XsergThermNumberDescription(
        key=key,
        translation_key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=step,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    )


def _duration(
    key: str, low: float, high: float, step: float, unit: UnitOfTime
) -> XsergThermNumberDescription:
    return XsergThermNumberDescription(
        key=key,
        translation_key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=step,
        native_unit_of_measurement=unit,
        device_class=NumberDeviceClass.DURATION,
    )


def _minutes(
    key: str, low: float, high: float, step: float
) -> XsergThermNumberDescription:
    return _duration(key, low, high, step, UnitOfTime.MINUTES)


def _hours(
    key: str, low: float, high: float, step: float
) -> XsergThermNumberDescription:
    return _duration(key, low, high, step, UnitOfTime.HOURS)


def _count(key: str, low: float, high: float) -> XsergThermNumberDescription:
    return XsergThermNumberDescription(
        key=key,
        translation_key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=1.0,
    )


SETTING_NUMBERS: tuple[XsergThermNumberDescription, ...] = (
    _temperature("corridor_min_comfort", 0.0, 35.0, 0.5),
    _temperature("corridor_min_sleep", 0.0, 35.0, 0.5),
    _delta("corridor_raise", 0.0, 5.0, 0.5),
    _temperature("corridor_cap", 0.0, 35.0, 0.5),
    _delta("corridor_hysteresis", 0.0, 3.0, 0.1),
    _temperature("winter_below", -20.0, 25.0, 0.5),
    _temperature("summer_above", 0.0, 35.0, 0.5),
    _temperature("shoulder_min", -20.0, 25.0, 0.5),
    _delta("season_hysteresis", 0.0, 5.0, 0.1),
    _hours("season_min_hold", 0.0, 168.0, 1.0),
    _temperature("ac_heat_min_outdoor", -25.0, 25.0, 1.0),
    _temperature("ac_cool_min_outdoor", 0.0, 40.0, 1.0),
    _delta("ac_hysteresis", 0.1, 3.0, 0.1),
    _minutes("ac_min_on", 0.0, 120.0, 1.0),
    _minutes("ac_min_off", 0.0, 120.0, 1.0),
    _temperature("boiler_min", 20.0, 90.0, 1.0),
    _temperature("boiler_max", 20.0, 90.0, 1.0),
    *(
        description
        for step in CURVE_STEPS
        for description in (
            _temperature(curve_key(step, "outdoor"), -40.0, 20.0, 1.0),
            _temperature(curve_key(step, "coolant"), 20.0, 90.0, 1.0),
        )
    ),
    _minutes("boiler_change_interval", 0.0, 240.0, 5.0),
    _delta("room_ok_margin", 0.0, 3.0, 0.1),
    _delta("room_warm_margin", 0.0, 3.0, 0.1),
    _delta("boiler_lag", 0.1, 5.0, 0.1),
    _minutes("boiler_lag_time", 5.0, 240.0, 5.0),
    _minutes("boiler_horizon", 10.0, 240.0, 5.0),
    _minutes("trend_window", 10.0, 120.0, 5.0),
    _delta("trv_deadband", 0.0, 3.0, 0.1),
    _minutes("trv_offset_interval", 0.0, 120.0, 1.0),
    _minutes("external_push_interval", 1.0, 60.0, 1.0),
    _hours("outdoor_window", 1.0, 168.0, 1.0),
    _minutes("outdoor_sample_interval", 1.0, 120.0, 1.0),
    _count("outdoor_min_samples", 1.0, 100.0),
    _duration("update_interval", 10.0, 600.0, 5.0, UnitOfTime.SECONDS),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        XsergThermSettingNumber(coordinator, description)
        for description in SETTING_NUMBERS
    )
    for room_id in coordinator.rooms:
        entities: list[NumberEntity] = [
            XsergThermPresetNumber(coordinator, room_id, KIND_HEAT, preset)
            for preset in HEAT_PRESETS
        ]
        if room_id == coordinator.ac_room:
            entities.extend(
                XsergThermPresetNumber(coordinator, room_id, KIND_COOL, preset)
                for preset in COOL_PRESETS
            )
        entities.append(XsergThermTrvWeightNumber(coordinator, room_id))
        async_add_entities(entities, config_subentry_id=room_id)


class XsergThermSettingNumber(XsergThermEntity, NumberEntity):
    entity_description: XsergThermNumberDescription

    def __init__(
        self,
        coordinator: XsergThermCoordinator,
        description: XsergThermNumberDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float:
        return self.coordinator.settings[self.entity_description.key]

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_setting(
            self.entity_description.key, float(value)
        )


class XsergThermPresetNumber(XsergThermRoomEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(
        self,
        coordinator: XsergThermCoordinator,
        room_id: str,
        kind: str,
        preset: Preset,
    ) -> None:
        super().__init__(coordinator, room_id, f"{kind}_{preset.value}")
        self._kind = kind
        self._preset = preset

    @property
    def _limits(self) -> Limits:
        coordinator = self.coordinator
        entity_id = (
            coordinator.ac_entity
            if self._kind == KIND_COOL
            else coordinator.rooms[self._room_id].trv
        )
        return coordinator.device_limits(entity_id, TARGET_STEP_FALLBACK)

    @property
    def native_min_value(self) -> float:
        low = self._limits.low
        return DEFAULT_MIN_VALUE if low is None else low

    @property
    def native_max_value(self) -> float:
        high = self._limits.high
        return DEFAULT_MAX_VALUE if high is None else high

    @property
    def native_step(self) -> float:
        return self._limits.step or TARGET_STEP_FALLBACK

    @property
    def native_value(self) -> float | None:
        return self.coordinator.room_preset(self._room_id, self._kind, self._preset)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_room_preset(
            self._room_id, self._kind, self._preset, float(value)
        )


class XsergThermTrvWeightNumber(XsergThermRoomEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0.0
    _attr_native_max_value = 100.0
    _attr_native_step = 5.0

    def __init__(self, coordinator: XsergThermCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, KIND_WEIGHT)

    @property
    def native_value(self) -> float:
        return self.coordinator.room_presets[self._room_id][KIND_WEIGHT]

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_trv_weight(self._room_id, float(value))
