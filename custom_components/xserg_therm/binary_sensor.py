from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import XsergThermConfigEntry, XsergThermCoordinator
from .core import Reason
from .entity import XsergThermEntity

PARALLEL_UPDATES = 0

AC_BLOCK_REASONS = frozenset(
    {
        Reason.AC_BAN,
        Reason.AC_SEASON,
        Reason.AC_HEAT_DISABLED,
        Reason.AC_OUTDOOR_COLD,
        Reason.AC_NO_OUTDOOR,
        Reason.AC_BOILER_ON,
        Reason.AC_AWAY,
    }
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            XsergThermHeatDemandSensor(coordinator),
            XsergThermAcBlockedSensor(coordinator),
        ]
    )


class XsergThermHeatDemandSensor(XsergThermEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.HEAT

    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "heat_demand")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.heat_demand


class XsergThermAcBlockedSensor(XsergThermEntity, BinarySensorEntity):
    def __init__(self, coordinator: XsergThermCoordinator) -> None:
        super().__init__(coordinator, "ac_blocked")

    @property
    def is_on(self) -> bool | None:
        ac = self.coordinator.data.ac
        return None if ac is None else ac.reason in AC_BLOCK_REASONS
