from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .core import Reason, Season
from .entity import XsergThermEntity, XsergThermRoomEntity

PARALLEL_UPDATES = 0

BOILER_REASONS = (
    Reason.GAS_ALARM,
    Reason.BOILER_BAN,
    Reason.NOT_WINTER,
    Reason.WEATHER_CURVE,
    Reason.WEATHER_CURVE_BOOST,
    Reason.WEATHER_CURVE_CUT,
    Reason.ROOMS_WARM,
    Reason.AWAY_OFF,
    Reason.AWAY_FIXED,
    Reason.RATE_LIMIT,
)
TREND_UNIT = "°C/h"
AC_REASONS = tuple(reason for reason in Reason if reason.value.startswith("ac_"))


@dataclass(frozen=True, kw_only=True)
class XsergThermSensorDescription(SensorEntityDescription):
    value_fn: Callable[[XsergThermCoordinator], Any]
    attributes_fn: Callable[[XsergThermCoordinator], dict[str, Any]] | None = None


def _outdoor(coordinator: XsergThermCoordinator) -> float | None:
    snapshot = coordinator.snapshot
    return None if snapshot is None else snapshot.outdoor


def _outdoor_avg(coordinator: XsergThermCoordinator) -> float | None:
    snapshot = coordinator.snapshot
    if snapshot is None or snapshot.outdoor_avg is None:
        return None
    return round(snapshot.outdoor_avg, 1)


def _boiler_setpoint(coordinator: XsergThermCoordinator) -> int | None:
    boiler = coordinator.data.boiler
    return boiler.setpoint if boiler.heating else None


def _boiler_next(coordinator: XsergThermCoordinator) -> dict[str, Any]:
    boiler = coordinator.data.boiler
    if boiler.next_at is None:
        return {}
    return {"heating": boiler.next_heating, "setpoint": boiler.next_setpoint}


def _ac_reason(coordinator: XsergThermCoordinator) -> str | None:
    ac = coordinator.data.ac
    return None if ac is None else ac.reason.value


SENSORS: tuple[XsergThermSensorDescription, ...] = (
    XsergThermSensorDescription(
        key="season",
        translation_key="season",
        device_class=SensorDeviceClass.ENUM,
        options=[season.value for season in Season],
        value_fn=lambda coordinator: coordinator.data.season.value,
        attributes_fn=lambda coordinator: {
            "reason": coordinator.data.season_reason.value
        },
    ),
    XsergThermSensorDescription(
        key="outdoor_temperature",
        translation_key="outdoor_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_outdoor,
    ),
    XsergThermSensorDescription(
        key="outdoor_average",
        translation_key="outdoor_average",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_outdoor_avg,
    ),
    XsergThermSensorDescription(
        key="boiler_setpoint",
        translation_key="boiler_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_boiler_setpoint,
    ),
    XsergThermSensorDescription(
        key="boiler_reason",
        translation_key="boiler_reason",
        device_class=SensorDeviceClass.ENUM,
        options=[reason.value for reason in BOILER_REASONS],
        value_fn=lambda coordinator: coordinator.data.boiler.reason.value,
    ),
    XsergThermSensorDescription(
        key="boiler_next_step",
        translation_key="boiler_next_step",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda coordinator: coordinator.data.boiler.next_at,
        attributes_fn=_boiler_next,
    ),
    XsergThermSensorDescription(
        key="ac_reason",
        translation_key="ac_reason",
        device_class=SensorDeviceClass.ENUM,
        options=[reason.value for reason in AC_REASONS],
        value_fn=_ac_reason,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        XsergThermSensor(coordinator, description) for description in SENSORS
    )
    for room_id in coordinator.rooms:
        async_add_entities(
            [XsergThermTrendSensor(coordinator, room_id)],
            config_subentry_id=room_id,
        )


class XsergThermSensor(XsergThermEntity, SensorEntity):
    entity_description: XsergThermSensorDescription

    def __init__(
        self,
        coordinator: XsergThermCoordinator,
        description: XsergThermSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attributes_fn = self.entity_description.attributes_fn
        return None if attributes_fn is None else attributes_fn(self.coordinator)


class XsergThermTrendSensor(XsergThermRoomEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = TREND_UNIT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: XsergThermCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "temperature_trend")

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        decision = None if data is None else data.rooms.get(self._room_id)
        if decision is None or decision.trend is None:
            return None
        return round(decision.trend, 2)
