from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from .limits import clamp, snap
from .models import (
    CorridorConfig,
    CorridorInput,
    Event,
    EventKind,
    Override,
    Preset,
    Regulation,
    RoomConfig,
    RoomDecision,
    RoomInput,
    Season,
    Settings,
    TargetSource,
    TrvTarget,
)

HEATING_SEASONS = frozenset({Season.WINTER, Season.SHOULDER})
TRV_OPEN = 30.0
SAME_TARGET = 0.05


def corridor_minimum(
    config: CorridorConfig, preset: Preset | None, away: bool
) -> float | None:
    if away:
        return None
    if preset is Preset.COMFORT:
        return config.min_comfort
    return config.min_sleep


def evaluate_corridor_boost(
    settings: Settings,
    config: CorridorConfig | None,
    corridor: CorridorInput | None,
    season: Season,
    away: bool,
    active: bool,
) -> bool:
    if config is None or corridor is None or season not in HEATING_SEASONS:
        return False
    minimum = corridor_minimum(config, corridor.schedule_preset, away)
    if minimum is None or corridor.temperature is None:
        return False
    if active:
        return corridor.temperature < minimum + settings.corridor_hysteresis
    return corridor.temperature < minimum


def effective_temperature(
    room: float | None, trv: float | None, weight: float
) -> float | None:
    if weight <= 0 or trv is None:
        return room
    if room is None:
        return trv
    weight = min(weight, 1.0)
    return (1 - weight) * room + weight * trv


def trv_setpoint(
    settings: Settings,
    config: RoomConfig,
    heat_target: float | None,
    trv_temperature: float | None,
    temperature: float | None,
    stored: TrvTarget | None,
    now: datetime,
    low: float | None = None,
    high: float | None = None,
    step: float | None = None,
) -> tuple[float | None, TrvTarget | None]:
    if heat_target is None:
        return None, None
    if settings.regulation is Regulation.BOILER:
        return (TRV_OPEN if high is None else high), None
    if config.trv_weight <= 0:
        return heat_target, None
    if trv_temperature is None or temperature is None:
        if stored is None:
            return snap(clamp(heat_target, low, high), low, high, step), None
        if abs(stored.base - heat_target) <= 1e-9:
            return stored.target, stored
        offset = stored.target - stored.base
        target = snap(clamp(heat_target + offset, low, high), low, high, step)
        return target, TrvTarget(target, heat_target, now)
    raw = clamp(heat_target + trv_temperature - temperature, low, high)
    target = snap(raw, low, high, step)
    if stored is None or abs(stored.base - heat_target) > 1e-9:
        return target, TrvTarget(target, heat_target, now)
    if abs(raw - stored.target) < settings.trv_deadband:
        return stored.target, stored
    if now - stored.since < settings.trv_offset_interval:
        return stored.target, stored
    return target, TrvTarget(target, heat_target, now)


def _manual_target(room: RoomInput, stored: TrvTarget | None) -> float | None:
    if room.manual_target is not None:
        return room.manual_target
    if room.manual_trv_target is None:
        return None
    offset = 0.0 if stored is None else stored.target - stored.base
    return room.manual_trv_target - offset


def _scheduled_target(
    settings: Settings,
    config: RoomConfig,
    preset: Preset,
    corridor_boost: bool,
    away: bool,
) -> tuple[float, float]:
    target = config.presets[preset]
    if corridor_boost and config.corridor_neighbor and not away:
        raised = min(target + settings.corridor_raise, settings.corridor_cap)
        raise_by = max(raised - target, 0.0)
        return max(target, raised), raise_by
    return target, 0.0


def _base_preset(room: RoomInput, away: bool) -> Preset:
    if away:
        return Preset.AWAY
    return room.schedule_preset or Preset.ECO


def evaluate_rooms(
    settings: Settings,
    configs: Mapping[str, RoomConfig],
    rooms: tuple[RoomInput, ...],
    season: Season,
    away: bool,
    corridor_boost: bool,
    overrides: Mapping[str, Override],
    trv_targets: Mapping[str, TrvTarget],
    now: datetime,
) -> tuple[
    dict[str, RoomDecision], dict[str, Override], dict[str, TrvTarget], list[Event]
]:
    decisions: dict[str, RoomDecision] = {}
    new_overrides: dict[str, Override] = {}
    new_trv_targets: dict[str, TrvTarget] = {}
    events: list[Event] = []
    heating = season in HEATING_SEASONS

    for room in rooms:
        config = configs.get(room.room_id)
        if config is None:
            continue
        preset = _base_preset(room, away)

        override = overrides.get(room.room_id)
        if override is not None and (
            override.preset is not preset or override.away != away
        ):
            events.append(Event(EventKind.OVERRIDE_ENDED, {"room": room.room_id}))
            override = None
        scheduled, scheduled_raise = _scheduled_target(
            settings, config, preset, corridor_boost, away
        )
        stored = trv_targets.get(room.room_id)
        manual_target = _manual_target(room, stored)
        if manual_target is not None and heating:
            if abs(manual_target - scheduled) < SAME_TARGET:
                if override is not None:
                    events.append(
                        Event(EventKind.OVERRIDE_ENDED, {"room": room.room_id})
                    )
                override = None
            else:
                override = Override(target=manual_target, preset=preset, away=away)
                events.append(
                    Event(
                        EventKind.OVERRIDE_STARTED,
                        {"room": room.room_id, "target": manual_target},
                    )
                )
        if override is not None:
            new_overrides[room.room_id] = override

        raise_by = 0.0
        heat_target: float | None = None
        source = TargetSource.AWAY if away else TargetSource.SCHEDULE
        if heating:
            if override is not None:
                heat_target = override.target
                source = TargetSource.OVERRIDE
            else:
                heat_target, raise_by = scheduled, scheduled_raise

        cool_target: float | None = None
        if season is Season.SUMMER and config.cool_presets is not None and not away:
            cool_target = config.cool_presets.get(preset)

        if heat_target is None and cool_target is None and not away:
            source = TargetSource.OFF

        temperature = effective_temperature(
            room.temperature, room.trv_temperature, config.trv_weight
        )
        trv_target, trv_state = trv_setpoint(
            settings,
            config,
            heat_target,
            room.trv_temperature,
            temperature,
            stored,
            now,
            room.trv_min,
            room.trv_max,
            room.trv_step,
        )
        if trv_state is not None:
            new_trv_targets[room.room_id] = trv_state

        lagging = (
            heat_target is not None
            and temperature is not None
            and temperature <= heat_target - settings.boiler_lag
        )
        decisions[room.room_id] = RoomDecision(
            room_id=room.room_id,
            preset=preset,
            source=source,
            heat_target=heat_target,
            cool_target=cool_target,
            corridor_raise=raise_by,
            lagging=lagging,
            temperature=temperature,
            trv_target=trv_target,
        )
    return decisions, new_overrides, new_trv_targets, events
