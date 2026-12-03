from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    DEFAULT_MAX_TEMP,
    DEFAULT_MIN_TEMP,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, TARGET_STEP_FALLBACK
from .coordinator import Limits, XsergThermConfigEntry, XsergThermCoordinator
from .core import AcMode, Preset, RoomDecision, TargetSource
from .entity import XsergThermRoomEntity
from .persistence import KIND_COOL, KIND_HEAT

PARALLEL_UPDATES = 0

PRESET_MODES = [preset.value for preset in Preset]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: XsergThermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    for room_id in coordinator.rooms:
        async_add_entities(
            [XsergThermRoomClimate(coordinator, room_id)],
            config_subentry_id=room_id,
        )


class XsergThermRoomClimate(XsergThermRoomEntity, ClimateEntity):
    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_preset_modes = PRESET_MODES
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )

    def __init__(self, coordinator: XsergThermCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "room")
        self._attr_unique_id = f"{room_id}_climate"

    @property
    def _decision(self) -> RoomDecision | None:
        data = self.coordinator.data
        return None if data is None else data.rooms.get(self._room_id)

    @property
    def hvac_mode(self) -> HVACMode:
        decision = self._decision
        if decision is None:
            return HVACMode.OFF
        if decision.heat_target is not None:
            return HVACMode.HEAT
        if decision.cool_target is not None:
            return HVACMode.COOL
        return HVACMode.OFF

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [self.hvac_mode]

    @property
    def hvac_action(self) -> HVACAction | None:
        mode = self.hvac_mode
        if mode is HVACMode.OFF:
            return HVACAction.OFF
        coordinator = self.coordinator
        if mode is HVACMode.COOL:
            entity_id = coordinator.ac_entity
        else:
            entity_id = coordinator.rooms[self._room_id].trv
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return None
        action = state.attributes.get("hvac_action")
        if action in HVACAction.__members__.values():
            return HVACAction(action)
        if mode is HVACMode.COOL:
            return (
                HVACAction.COOLING if state.state == HVACMode.COOL else HVACAction.IDLE
            )
        decision = self._decision
        if (
            decision is None
            or decision.temperature is None
            or decision.heat_target is None
        ):
            return None
        if decision.temperature < decision.heat_target:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def native_current_temperature(self) -> float | None:
        decision = self._decision
        if decision is None:
            return self.coordinator.room_temperature(self._room_id)
        return None if decision.temperature is None else round(decision.temperature, 2)

    @property
    def native_target_temperature(self) -> float | None:
        decision = self._decision
        if decision is None:
            return None
        if decision.heat_target is not None:
            return decision.heat_target
        data = self.coordinator.data
        if (
            decision.cool_target is not None
            and self._room_id == self.coordinator.ac_room
            and data is not None
            and data.ac is not None
            and data.ac.mode is AcMode.COOL
            and data.ac.target is not None
        ):
            return data.ac.target
        return decision.cool_target

    @property
    def _limits(self) -> Limits:
        coordinator = self.coordinator
        entity_id = (
            coordinator.ac_entity
            if self.hvac_mode is HVACMode.COOL
            else coordinator.rooms[self._room_id].trv
        )
        return coordinator.device_limits(entity_id, TARGET_STEP_FALLBACK)

    @property
    def min_temp(self) -> float:
        low = self._limits.low
        return DEFAULT_MIN_TEMP if low is None else low

    @property
    def max_temp(self) -> float:
        high = self._limits.high
        return DEFAULT_MAX_TEMP if high is None else high

    @property
    def target_temperature_step(self) -> float:
        return self._limits.step or TARGET_STEP_FALLBACK

    @property
    def preset_mode(self) -> str | None:
        decision = self._decision
        if decision is None:
            return None
        if decision.source is not TargetSource.OVERRIDE:
            return decision.preset.value
        target = self.native_target_temperature
        kind = KIND_COOL if self.hvac_mode is HVACMode.COOL else KIND_HEAT
        candidates = [decision.preset, *(p for p in Preset if p is not decision.preset)]
        for preset in candidates:
            if self.coordinator.room_preset(self._room_id, kind, preset) == target:
                return preset.value
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        decision = self._decision
        if decision is None:
            return {}
        coordinator = self.coordinator
        return {
            "source": decision.source.value,
            "corridor_raise": decision.corridor_raise,
            "override": decision.source is TargetSource.OVERRIDE,
            "room_temperature": coordinator.room_temperature(self._room_id),
            "trv_temperature": coordinator.snapshot_trv_temperature(self._room_id),
            "trv_weight": round(coordinator.trv_weight(self._room_id) * 100),
            "trv_target": decision.trv_target,
            "temperature_trend": (
                None if decision.trend is None else round(decision.trend, 2)
            ),
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode != self.hvac_mode:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="hvac_mode_automatic",
            )

    async def _async_apply_target(self, target: float) -> None:
        mode = self.hvac_mode
        if mode is HVACMode.HEAT:
            await self.coordinator.async_set_room_target(self._room_id, target)
        elif mode is HVACMode.COOL and self._room_id == self.coordinator.ac_room:
            await self.coordinator.async_set_ac_target(AcMode.COOL, target)
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="room_inactive",
            )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._async_apply_target(float(temperature))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        preset = Preset(preset_mode)
        if self.coordinator.rooms[self._room_id].schedule is None:
            await self.coordinator.async_select_presets([self._room_id], preset)
            return
        kind = KIND_COOL if self.hvac_mode is HVACMode.COOL else KIND_HEAT
        target = self.coordinator.room_preset(self._room_id, kind, preset)
        if target is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="preset_unavailable",
                translation_placeholders={"preset": preset_mode},
            )
        await self._async_apply_target(target)
