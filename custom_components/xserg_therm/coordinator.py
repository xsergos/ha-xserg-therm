from __future__ import annotations

import asyncio
import logging
import math
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.components.climate import ATTR_CURRENT_TEMPERATURE, HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    BOILER_STEP_FALLBACK,
    CONF_AC,
    CONF_AWAY,
    CONF_BOILER,
    CONF_CORRIDOR_NEIGHBOR,
    CONF_CORRIDOR_SCHEDULE,
    CONF_CORRIDOR_TEMPERATURE,
    CONF_EXTERNAL_TEMPERATURE,
    CONF_GAS,
    CONF_HAS_AC,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_OUTDOOR_FALLBACK,
    CONF_SCHEDULE,
    CONF_SENSOR_SELECT,
    CONF_TEMPERATURE,
    CONF_TRV,
    DOMAIN,
    EVENT_NAME,
    EXTERNAL_OPTION,
    EXTERNAL_PRECISION,
    INTERNAL_OPTION,
    REFRESH_COOLDOWN,
    SAVE_DELAY,
    SCHEDULE_PRESET_ATTR,
    STORAGE_VERSION,
    SUBENTRY_ROOM,
    TARGET_STEP_FALLBACK,
)
from .core import (
    AcDecision,
    AcInput,
    AcMode,
    BoilerDecision,
    Config,
    ControllerState,
    CorridorConfig,
    CorridorInput,
    Decision,
    EventKind,
    Preset,
    Regulation,
    RoomConfig,
    RoomDecision,
    RoomInput,
    Season,
    Snapshot,
    clamp,
    decide,
    snap,
)
from .persistence import (
    KIND_COOL,
    KIND_HEAT,
    KIND_PRESET,
    KIND_WEIGHT,
    RUNTIME_DEFAULTS,
    add_sample,
    build_settings,
    dump_samples,
    dump_state,
    json_safe,
    load_samples,
    load_state,
    merge_room_presets,
    merge_settings,
    outdoor_average,
)

_LOGGER = logging.getLogger(__name__)

UNAVAILABLE_STATES = frozenset({STATE_UNAVAILABLE, STATE_UNKNOWN})
AC_HVAC_MODES = {
    HVACMode.OFF: AcMode.OFF,
    HVACMode.FAN_ONLY: AcMode.OFF,
    HVACMode.HEAT: AcMode.HEAT,
    HVACMode.COOL: AcMode.COOL,
    HVACMode.DRY: AcMode.COOL,
}

type XsergThermConfigEntry = ConfigEntry[XsergThermCoordinator]


@dataclass(frozen=True, slots=True)
class RoomEntities:
    room_id: str
    name: str
    temperature: str
    trv: str
    schedule: str | None
    sensor_select: str
    external_temperature: str
    corridor_neighbor: bool
    has_ac: bool


def _object_id(entity_id: str) -> str:
    return entity_id.split(".", 1)[-1]


def room_entities(room_id: str, data: Mapping[str, Any]) -> RoomEntities:
    trv = data[CONF_TRV]
    return RoomEntities(
        room_id=room_id,
        name=data[CONF_NAME],
        temperature=data[CONF_TEMPERATURE],
        trv=trv,
        schedule=data.get(CONF_SCHEDULE) or None,
        sensor_select=data.get(CONF_SENSOR_SELECT)
        or f"select.{_object_id(trv)}_sensor",
        external_temperature=data.get(CONF_EXTERNAL_TEMPERATURE)
        or f"number.{_object_id(trv)}_external_temperature_input",
        corridor_neighbor=bool(data.get(CONF_CORRIDOR_NEIGHBOR, False)),
        has_ac=bool(data.get(CONF_HAS_AC, False)),
    )


def _available(state: State | None) -> bool:
    return state is not None and state.state not in UNAVAILABLE_STATES


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except TypeError, ValueError:
        return None
    return result if math.isfinite(result) else None


@dataclass(frozen=True, slots=True)
class Limits:
    low: float | None
    high: float | None
    step: float | None


def state_limits(state: State | None, fallback_step: float) -> Limits:
    attributes = state.attributes if state is not None else {}
    step = _as_float(attributes.get("target_temp_step"))
    return Limits(
        _as_float(attributes.get("min_temp")),
        _as_float(attributes.get("max_temp")),
        step if step is not None and step > 0 else fallback_step,
    )


def _differs(current: float | None, wanted: float) -> bool:
    return current is None or abs(current - wanted) >= 0.01


class XsergThermCoordinator(DataUpdateCoordinator[Decision]):
    config_entry: XsergThermConfigEntry

    def __init__(self, hass: HomeAssistant, entry: XsergThermConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=RUNTIME_DEFAULTS["update_interval"]),
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=REFRESH_COOLDOWN, immediate=True
            ),
        )
        data = entry.data
        self.outdoor_entity: str = data[CONF_OUTDOOR]
        self.outdoor_fallback: str | None = data.get(CONF_OUTDOOR_FALLBACK) or None
        self.away_entity: str | None = data.get(CONF_AWAY) or None
        self.gas_entity: str | None = data.get(CONF_GAS) or None
        self.boiler_entity: str | None = data.get(CONF_BOILER) or None
        self.ac_entity: str | None = data.get(CONF_AC) or None
        self.corridor_temperature: str | None = (
            data.get(CONF_CORRIDOR_TEMPERATURE) or None
        )
        self.corridor_schedule: str | None = data.get(CONF_CORRIDOR_SCHEDULE) or None
        self.rooms: dict[str, RoomEntities] = {
            subentry_id: room_entities(subentry_id, subentry.data)
            for subentry_id, subentry in entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_ROOM
        }
        self.ac_room: str | None = (
            next((room.room_id for room in self.rooms.values() if room.has_ac), None)
            if self.ac_entity
            else None
        )
        self.hub_device_id: str | None = None
        self.settings: dict[str, Any] = merge_settings(None)
        self.room_presets: dict[str, dict[str, Any]] = {}
        self.config = Config()
        self.snapshot: Snapshot | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._state = ControllerState()
        self._samples: list[tuple[datetime, float]] = []
        self._manual_rooms: dict[str, float] = {}
        self._manual_trvs: dict[str, float] = {}
        self._manual_ac: tuple[AcMode, float | None] | None = None
        self._force_boiler = False
        self._contexts: deque[str] = deque(maxlen=64)
        self._expected: dict[tuple[str, str], Any] = {}
        self._external_pushed: dict[str, tuple[datetime, float]] = {}
        self._lock = asyncio.Lock()
        self._trv_rooms = {room.trv: room.room_id for room in self.rooms.values()}

    @property
    def auto(self) -> bool:
        return bool(self.settings["auto"])

    @property
    def controller_state(self) -> ControllerState:
        return self._state

    async def _async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self.settings = merge_settings(stored.get("settings"))
        stored_rooms = stored.get("rooms")
        if not isinstance(stored_rooms, Mapping):
            stored_rooms = {}
        self.room_presets = {
            room_id: merge_room_presets(stored_rooms.get(room_id))
            for room_id in self.rooms
        }
        self._state = load_state(stored.get("state"))
        self._samples = load_samples(stored.get("samples"))
        self.config = self._build_config()
        self.update_interval = timedelta(seconds=self.settings["update_interval"])

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "settings": self.settings,
            "rooms": self.room_presets,
            "state": dump_state(self._state),
            "samples": dump_samples(self._samples),
        }

    async def async_save(self) -> None:
        await self._store.async_save(self._data_to_save())

    def _build_config(self) -> Config:
        rooms = {
            room_id: RoomConfig(
                room_id=room_id,
                presets={
                    Preset(key): value
                    for key, value in self.room_presets[room_id][KIND_HEAT].items()
                },
                cool_presets=(
                    {
                        Preset(key): value
                        for key, value in self.room_presets[room_id][KIND_COOL].items()
                    }
                    if room_id == self.ac_room
                    else None
                ),
                corridor_neighbor=room.corridor_neighbor,
                trv_weight=self.trv_weight(room_id),
            )
            for room_id, room in self.rooms.items()
        }
        corridor = (
            CorridorConfig(
                min_comfort=self.settings["corridor_min_comfort"],
                min_sleep=self.settings["corridor_min_sleep"],
            )
            if self.corridor_temperature
            else None
        )
        return Config(
            settings=build_settings(self.settings),
            rooms=rooms,
            corridor=corridor,
            ac_room=self.ac_room,
        )

    @callback
    def async_start(self) -> None:
        inputs = [
            entity_id
            for entity_id in (
                self.outdoor_entity,
                self.outdoor_fallback,
                self.away_entity,
                self.gas_entity,
                self.corridor_temperature,
                self.corridor_schedule,
                *(room.temperature for room in self.rooms.values()),
                *(room.schedule for room in self.rooms.values()),
            )
            if entity_id
        ]
        devices = [room.trv for room in self.rooms.values()]
        if self.ac_entity:
            devices.append(self.ac_entity)
        entry = self.config_entry
        entry.async_on_unload(
            async_track_state_change_event(self.hass, inputs, self._handle_input)
        )
        entry.async_on_unload(
            async_track_state_change_event(self.hass, devices, self._handle_device)
        )

    @callback
    def _request_refresh(self) -> None:
        self.config_entry.async_create_task(
            self.hass, self.async_request_refresh(), eager_start=True
        )

    @callback
    def _handle_input(self, event: Event[EventStateChangedData]) -> None:
        self._request_refresh()

    @callback
    def _handle_device(self, event: Event[EventStateChangedData]) -> None:
        old = event.data["old_state"]
        new = event.data["new_state"]
        self.async_update_listeners()
        if not _available(new):
            return
        if not _available(old):
            self._request_refresh()
            return
        entity_id = event.data["entity_id"]
        room_id = self._trv_rooms.get(entity_id)
        if (
            room_id is not None
            and self.trv_weight(room_id) > 0
            and old.attributes.get(ATTR_CURRENT_TEMPERATURE)
            != new.attributes.get(ATTR_CURRENT_TEMPERATURE)
        ):
            self._request_refresh()
        if not self.auto or self._is_ours(new.context):
            return
        if entity_id == self.ac_entity:
            manual = self._detect_ac(old, new)
        elif room_id is not None:
            manual = self._detect_trv(room_id, old, new)
        else:
            manual = False
        if manual:
            self._request_refresh()

    def _is_ours(self, context: Context) -> bool:
        return context.id in self._contexts or (
            context.parent_id is not None and context.parent_id in self._contexts
        )

    def _detect_trv(self, room_id: str, old: State, new: State) -> bool:
        if old.state != HVACMode.HEAT or new.state != HVACMode.HEAT:
            return False
        new_target = _as_float(new.attributes.get(ATTR_TEMPERATURE))
        old_target = _as_float(old.attributes.get(ATTR_TEMPERATURE))
        if new_target is None or old_target is None:
            return False
        if not _differs(old_target, new_target):
            return False
        expected = self._expected.get((new.entity_id, ATTR_TEMPERATURE))
        if expected is not None and not _differs(expected, new_target):
            return False
        if self.config.settings.regulation is Regulation.BOILER:
            return True
        self._manual_trvs[room_id] = new_target
        return True

    def _ac_mode(self, state: State) -> AcMode:
        if state.state == HVACMode.AUTO:
            season = self.data.season if self.data else None
            return AcMode.HEAT if season is Season.SHOULDER else AcMode.COOL
        return AC_HVAC_MODES.get(state.state, AcMode.OFF)

    def _detect_ac(self, old: State, new: State) -> bool:
        old_mode = self._ac_mode(old)
        new_mode = self._ac_mode(new)
        new_target = _as_float(new.attributes.get(ATTR_TEMPERATURE))
        expected_mode = self._expected.get((new.entity_id, "mode"))
        if new_mode is not old_mode:
            if new_mode is expected_mode:
                return False
            self._manual_ac = (
                new_mode,
                None if new_mode is AcMode.OFF else new_target,
            )
            return True
        if new_mode is AcMode.OFF or new_target is None:
            return False
        old_target = _as_float(old.attributes.get(ATTR_TEMPERATURE))
        if not _differs(old_target, new_target):
            return False
        expected = self._expected.get((new.entity_id, ATTR_TEMPERATURE))
        if expected is not None and not _differs(expected, new_target):
            return False
        self._manual_ac = (new_mode, new_target)
        return True

    def _float_state(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if not _available(state):
            return None
        return _as_float(state.state)

    def _is_on(self, entity_id: str | None) -> bool:
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == STATE_ON

    def _outdoor_value(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if not _available(state):
            return None
        if state.domain == "weather":
            return _as_float(state.attributes.get(ATTR_TEMPERATURE))
        return _as_float(state.state)

    def _schedule_preset(self, entity_id: str | None) -> Preset | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if not _available(state):
            return None
        if state.state != STATE_ON:
            return Preset.ECO
        value = state.attributes.get(SCHEDULE_PRESET_ATTR)
        try:
            return Preset(str(value).strip().lower())
        except ValueError:
            return Preset.COMFORT

    def trv_weight(self, room_id: str) -> float:
        presets = self.room_presets.get(room_id)
        if presets is None:
            return 0.0
        return min(max(presets[KIND_WEIGHT] / 100, 0.0), 1.0)

    def _trv_reading(self, room: RoomEntities) -> float | None:
        if self.trv_weight(room.room_id) <= 0:
            return None
        select = self.hass.states.get(room.sensor_select)
        trv = self.hass.states.get(room.trv)
        if not _available(select) or select.state != INTERNAL_OPTION:
            return None
        if not _available(trv):
            return None
        return _as_float(trv.attributes.get(ATTR_CURRENT_TEMPERATURE))

    def snapshot_trv_temperature(self, room_id: str) -> float | None:
        if self.snapshot is None:
            return None
        return next(
            (
                room.trv_temperature
                for room in self.snapshot.rooms
                if room.room_id == room_id
            ),
            None,
        )

    def room_temperature(self, room_id: str) -> float | None:
        room = self.rooms.get(room_id)
        return None if room is None else self._float_state(room.temperature)

    def device_limits(self, entity_id: str | None, fallback_step: float) -> Limits:
        state = self.hass.states.get(entity_id) if entity_id else None
        return state_limits(state, fallback_step)

    def _room_input(self, room: RoomEntities) -> RoomInput:
        limits = self.device_limits(room.trv, TARGET_STEP_FALLBACK)
        return RoomInput(
            room_id=room.room_id,
            temperature=self._float_state(room.temperature),
            schedule_preset=(
                self._schedule_preset(room.schedule)
                if room.schedule
                else self.selected_preset(room.room_id)
            ),
            manual_target=self._manual_rooms.get(room.room_id),
            trv_temperature=self._trv_reading(room),
            manual_trv_target=self._manual_trvs.get(room.room_id),
            trv_min=limits.low,
            trv_max=limits.high,
            trv_step=limits.step,
        )

    def _cycle_config(self) -> Config:
        settings = self.config.settings
        if not self.boiler_entity:
            return self.config
        limits = self.device_limits(self.boiler_entity, BOILER_STEP_FALLBACK)
        low = settings.boiler_min
        high = settings.boiler_max
        if limits.low is not None:
            low = max(low, limits.low)
        if limits.high is not None:
            high = min(high, limits.high)
        return replace(
            self.config,
            settings=replace(
                settings,
                boiler_min=low,
                boiler_max=high,
                boiler_step=limits.step or settings.boiler_step,
            ),
        )

    def _build_snapshot(self, now: datetime) -> Snapshot:
        outdoor = self._outdoor_value(self.outdoor_entity)
        if outdoor is None:
            outdoor = self._outdoor_value(self.outdoor_fallback)
        window = timedelta(hours=self.settings["outdoor_window"])
        self._samples = add_sample(
            self._samples,
            now,
            outdoor,
            window,
            timedelta(minutes=self.settings["outdoor_sample_interval"]),
        )
        rooms = tuple(self._room_input(room) for room in self.rooms.values())
        corridor = (
            CorridorInput(
                temperature=self._float_state(self.corridor_temperature),
                schedule_preset=self._schedule_preset(self.corridor_schedule),
            )
            if self.corridor_temperature
            else None
        )
        ac: AcInput | None = None
        if self.ac_entity and self.ac_room:
            ac_state = self.hass.states.get(self.ac_entity)
            manual_mode, manual_target = self._manual_ac or (None, None)
            ac = AcInput(
                room_id=self.ac_room,
                mode=self._ac_mode(ac_state) if _available(ac_state) else AcMode.OFF,
                available=_available(ac_state),
                manual_mode=manual_mode,
                manual_target=manual_target,
            )
        return Snapshot(
            now=now,
            outdoor=outdoor,
            outdoor_avg=outdoor_average(
                self._samples,
                now,
                window,
                round(self.settings["outdoor_min_samples"]),
            ),
            away=self._is_on(self.away_entity),
            gas_alarm=self._is_on(self.gas_entity),
            rooms=rooms,
            corridor=corridor,
            ac=ac,
            force_boiler_step=self._force_boiler,
        )

    async def _async_update_data(self) -> Decision:
        async with self._lock:
            now = dt_util.now()
            snapshot = self._build_snapshot(now)
            self._manual_rooms.clear()
            self._manual_trvs.clear()
            self._manual_ac = None
            self._force_boiler = False
            decision = decide(self._cycle_config(), snapshot, self._state)
            self._state = decision.state
            self.snapshot = snapshot
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
            for event in decision.events:
                self._fire(event.kind, event.data)
            if self.auto:
                await self._async_apply(decision, snapshot, now)
            return decision

    def _fire(self, kind: EventKind, data: Mapping[str, Any]) -> None:
        payload = json_safe(data)
        self.hass.bus.async_fire(EVENT_NAME, {**payload, "kind": kind.value})

    async def _async_call(
        self,
        domain: str,
        service: str,
        entity_id: str,
        data: dict[str, Any],
        context: Context,
    ) -> None:
        try:
            await self.hass.services.async_call(
                domain,
                service,
                {ATTR_ENTITY_ID: entity_id, **data},
                blocking=True,
                context=context,
            )
        except (HomeAssistantError, vol.Invalid) as err:
            _LOGGER.warning("%s.%s for %s failed: %s", domain, service, entity_id, err)

    async def _async_apply(
        self, decision: Decision, snapshot: Snapshot, now: datetime
    ) -> None:
        context = Context()
        self._contexts.append(context.id)
        if self.boiler_entity:
            await self._async_apply_boiler(self.boiler_entity, decision.boiler, context)
        temperatures = {room.room_id: room.temperature for room in snapshot.rooms}
        for room in self.rooms.values():
            await self._async_apply_sensor(
                room, temperatures.get(room.room_id), now, context
            )
            if (room_decision := decision.rooms.get(room.room_id)) is not None:
                await self._async_apply_trv(room, room_decision, context)
        if self.ac_entity and decision.ac is not None:
            await self._async_apply_ac(self.ac_entity, decision.ac, context)

    async def _async_apply_sensor(
        self,
        room: RoomEntities,
        temperature: float | None,
        now: datetime,
        context: Context,
    ) -> None:
        weighted = self.trv_weight(room.room_id) > 0
        option = INTERNAL_OPTION if weighted else EXTERNAL_OPTION
        select = self.hass.states.get(room.sensor_select)
        if (
            _available(select)
            and select.state != option
            and option in select.attributes.get("options", [option])
        ):
            await self._async_call(
                "select",
                "select_option",
                room.sensor_select,
                {"option": option},
                context,
            )
        if weighted:
            self._external_pushed.pop(room.room_id, None)
            return
        number = self.hass.states.get(room.external_temperature)
        if temperature is None or number is None or number.state == STATE_UNAVAILABLE:
            return
        low = _as_float(number.attributes.get("min"))
        high = _as_float(number.attributes.get("max"))
        value = round(clamp(temperature, low, high), EXTERNAL_PRECISION)
        last = self._external_pushed.get(room.room_id)
        current = _as_float(number.state)
        if current is None and last is not None:
            current = last[1]
        if (
            _differs(current, value)
            or last is None
            or now - last[0]
            >= timedelta(minutes=self.settings["external_push_interval"])
        ):
            self._external_pushed[room.room_id] = (now, value)
            await self._async_call(
                "number",
                "set_value",
                room.external_temperature,
                {"value": value},
                context,
            )

    async def _async_apply_trv(
        self, room: RoomEntities, decision: RoomDecision, context: Context
    ) -> None:
        state = self.hass.states.get(room.trv)
        if not _available(state):
            return
        if decision.trv_target is None:
            if state.state != HVACMode.OFF:
                await self._async_call(
                    "climate",
                    "set_hvac_mode",
                    room.trv,
                    {"hvac_mode": HVACMode.OFF},
                    context,
                )
            return
        limits = state_limits(state, TARGET_STEP_FALLBACK)
        target = snap(decision.trv_target, limits.low, limits.high, limits.step)
        self._expected[(room.trv, ATTR_TEMPERATURE)] = target
        if state.state != HVACMode.HEAT:
            await self._async_call(
                "climate",
                "set_hvac_mode",
                room.trv,
                {"hvac_mode": HVACMode.HEAT},
                context,
            )
        if _differs(_as_float(state.attributes.get(ATTR_TEMPERATURE)), target):
            await self._async_call(
                "climate",
                "set_temperature",
                room.trv,
                {ATTR_TEMPERATURE: target},
                context,
            )

    async def _async_apply_ac(
        self, entity_id: str, decision: AcDecision, context: Context
    ) -> None:
        state = self.hass.states.get(entity_id)
        if not _available(state):
            return
        self._expected[(entity_id, "mode")] = decision.mode
        if decision.mode is AcMode.OFF:
            if state.state != HVACMode.OFF:
                await self._async_call(
                    "climate",
                    "set_hvac_mode",
                    entity_id,
                    {"hvac_mode": HVACMode.OFF},
                    context,
                )
            return
        if self._ac_mode(state) is not decision.mode:
            await self._async_call(
                "climate",
                "set_hvac_mode",
                entity_id,
                {"hvac_mode": HVACMode(decision.mode.value)},
                context,
            )
        if decision.target is None:
            return
        limits = state_limits(state, TARGET_STEP_FALLBACK)
        target = snap(decision.target, limits.low, limits.high, limits.step)
        self._expected[(entity_id, ATTR_TEMPERATURE)] = target
        if _differs(_as_float(state.attributes.get(ATTR_TEMPERATURE)), target):
            await self._async_call(
                "climate",
                "set_temperature",
                entity_id,
                {ATTR_TEMPERATURE: target},
                context,
            )

    async def _async_apply_boiler(
        self, entity_id: str, decision: BoilerDecision, context: Context
    ) -> None:
        state = self.hass.states.get(entity_id)
        if not _available(state):
            return
        if not decision.heating or decision.setpoint is None:
            if state.state != HVACMode.OFF:
                await self._async_call(
                    "climate",
                    "set_hvac_mode",
                    entity_id,
                    {"hvac_mode": HVACMode.OFF},
                    context,
                )
            return
        limits = state_limits(state, BOILER_STEP_FALLBACK)
        setpoint = snap(decision.setpoint, limits.low, limits.high, limits.step)
        if state.state != HVACMode.HEAT:
            await self._async_call(
                "climate",
                "set_hvac_mode",
                entity_id,
                {"hvac_mode": HVACMode.HEAT},
                context,
            )
        if _differs(_as_float(state.attributes.get(ATTR_TEMPERATURE)), setpoint):
            await self._async_call(
                "climate",
                "set_temperature",
                entity_id,
                {ATTR_TEMPERATURE: setpoint},
                context,
            )

    async def async_set_setting(self, key: str, value: Any) -> None:
        self.settings[key] = value
        self.config = self._build_config()
        self.update_interval = timedelta(seconds=self.settings["update_interval"])
        await self.async_save()
        await self.async_refresh()

    async def async_set_room_preset(
        self, room_id: str, kind: str, preset: Preset, value: float
    ) -> None:
        self.room_presets[room_id][kind][preset.value] = value
        self.config = self._build_config()
        await self.async_save()
        await self.async_refresh()

    def room_preset(self, room_id: str, kind: str, preset: Preset) -> float | None:
        return self.room_presets.get(room_id, {}).get(kind, {}).get(preset.value)

    def selected_preset(self, room_id: str) -> Preset:
        return Preset(self.room_presets[room_id][KIND_PRESET])

    async def async_select_presets(
        self, room_ids: Iterable[str], preset: Preset
    ) -> None:
        overrides = dict(self._state.overrides)
        for room_id in room_ids:
            self.room_presets[room_id][KIND_PRESET] = preset.value
            self._manual_rooms.pop(room_id, None)
            self._manual_trvs.pop(room_id, None)
            if overrides.pop(room_id, None) is not None:
                self._fire(EventKind.OVERRIDE_ENDED, {"room": room_id})
        self._state = replace(self._state, overrides=overrides)
        await self.async_save()
        await self.async_refresh()

    async def async_set_trv_weight(self, room_id: str, value: float) -> None:
        self.room_presets[room_id][KIND_WEIGHT] = value
        self.config = self._build_config()
        await self.async_save()
        await self.async_refresh()

    async def async_set_room_target(self, room_id: str, target: float) -> None:
        self._manual_rooms[room_id] = target
        await self.async_refresh()

    async def async_force_boiler_step(self) -> None:
        self._force_boiler = True
        await self.async_refresh()

    async def async_set_ac_target(self, mode: AcMode, target: float) -> None:
        self._manual_ac = (mode, target)
        await self.async_refresh()

    async def async_reset_override(self, room_id: str) -> None:
        overrides = dict(self._state.overrides)
        removed = overrides.pop(room_id, None) is not None
        ac_override = self._state.ac_override
        if room_id == self.ac_room and ac_override is not None:
            ac_override = None
            removed = True
        self._state = replace(self._state, overrides=overrides, ac_override=ac_override)
        self._manual_rooms.pop(room_id, None)
        self._manual_trvs.pop(room_id, None)
        if room_id == self.ac_room:
            self._manual_ac = None
        if removed:
            self._fire(EventKind.OVERRIDE_ENDED, {"room": room_id})
        await self.async_refresh()
