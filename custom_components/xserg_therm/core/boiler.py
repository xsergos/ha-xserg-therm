from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from .limits import snap
from .models import (
    BoilerDecision,
    Event,
    EventKind,
    Reason,
    Regulation,
    RoomDecision,
    Season,
    Settings,
)


@dataclass(frozen=True, slots=True)
class BoilerResult:
    decision: BoilerDecision
    base: float | None
    setpoint: float | None
    setpoint_since: datetime | None
    boost: int
    lag_since: datetime | None
    ok_since: datetime | None
    events: tuple[Event, ...]


def coolant(settings: Settings, value: float) -> float:
    return snap(value, settings.boiler_min, settings.boiler_max, settings.boiler_step)


def curve_setpoint(settings: Settings, outdoor: float) -> float:
    setpoint = settings.boiler_min
    for threshold, level in settings.boiler_curve:
        if outdoor <= threshold:
            setpoint = max(setpoint, level)
    return coolant(settings, setpoint)


def _floor(settings: Settings, base: float) -> int:
    return -math.floor((base - settings.boiler_min) / settings.boiler_step + 1e-9) - 1


def evaluate_boiler(
    settings: Settings,
    season: Season,
    outdoor: float | None,
    gas_alarm: bool,
    rooms: Mapping[str, RoomDecision],
    temperatures: Mapping[str, float | None],
    now: datetime,
    base: float | None,
    setpoint: float | None,
    setpoint_since: datetime | None,
    boost: int,
    lag_since: datetime | None,
    ok_since: datetime | None,
) -> BoilerResult:
    off_reason: Reason | None = None
    if gas_alarm:
        off_reason = Reason.GAS_ALARM
    elif settings.boiler_ban:
        off_reason = Reason.BOILER_BAN
    elif season is not Season.WINTER:
        off_reason = Reason.NOT_WINTER
    if off_reason is not None:
        return BoilerResult(
            BoilerDecision(False, None, off_reason),
            base,
            setpoint,
            setpoint_since,
            0,
            None,
            None,
            (),
        )

    if outdoor is not None:
        base = curve_setpoint(settings, outdoor)
    elif base is None:
        base = coolant(settings, settings.boiler_min + settings.boiler_step)

    heated = {
        room_id: decision
        for room_id, decision in rooms.items()
        if decision.heat_target is not None
    }
    known = {
        room_id: (temperatures[room_id], decision.heat_target)
        for room_id, decision in heated.items()
        if temperatures.get(room_id) is not None
    }
    regulate = settings.regulation is Regulation.BOILER
    floor = _floor(settings, base) if regulate else 0
    boost = max(boost, floor)
    lagging = any(decision.lagging for decision in heated.values())
    if regulate:
        settled = bool(known) and all(
            temperature >= target + settings.room_warm_margin
            for temperature, target in known.values()
        )
    else:
        settled = all(
            temperature >= target - settings.room_ok_margin
            for temperature, target in known.values()
        )
    cold = any(temperature < target for temperature, target in known.values())

    if regulate and boost == floor and cold:
        lag_since = now if lagging else None
        ok_since = None
        boost += 1
    elif lagging:
        ok_since = None
        lag_since = lag_since or now
        can_raise = base + settings.boiler_step * (boost + 1) <= settings.boiler_max
        if now - lag_since >= settings.boiler_lag_time and can_raise:
            boost += 1
            lag_since = now
    elif settled:
        lag_since = None
        ok_since = ok_since or now
        if boost > floor and now - ok_since >= settings.boiler_lag_time:
            boost -= 1
            ok_since = now
    else:
        lag_since = None
        ok_since = None

    desired: float | None = coolant(settings, base + settings.boiler_step * boost)
    if boost > 0:
        reason = Reason.WEATHER_CURVE_BOOST
    elif boost < 0:
        reason = Reason.WEATHER_CURVE_CUT
    else:
        reason = Reason.WEATHER_CURVE
    if regulate and boost == floor:
        desired = None
        reason = Reason.ROOMS_WARM
    events: tuple[Event, ...] = ()
    if (
        desired != setpoint
        and setpoint_since is not None
        and now - setpoint_since < settings.boiler_change_interval
    ):
        desired = setpoint
        reason = Reason.RATE_LIMIT
    elif desired != setpoint:
        events = (
            Event(
                EventKind.BOILER_SETPOINT_CHANGED,
                {"from": setpoint, "to": desired, "boost": boost},
            ),
        )
        setpoint_since = now

    return BoilerResult(
        BoilerDecision(desired is not None, desired, reason),
        base,
        desired,
        setpoint_since,
        boost,
        lag_since,
        ok_since,
        events,
    )
