from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from .limits import snap
from .models import (
    BoilerDecision,
    Event,
    EventKind,
    Reason,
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
    lagging = any(decision.lagging for decision in heated.values())
    ok = all(
        temperatures.get(room_id) is None
        or temperatures[room_id] >= decision.heat_target - settings.room_ok_margin
        for room_id, decision in heated.items()
    )

    if lagging:
        ok_since = None
        lag_since = lag_since or now
        can_raise = base + settings.boiler_step * (boost + 1) <= settings.boiler_max
        if now - lag_since >= settings.boiler_lag_time and can_raise:
            boost += 1
            lag_since = now
    elif ok:
        lag_since = None
        ok_since = ok_since or now
        if boost > 0 and now - ok_since >= settings.boiler_lag_time:
            boost -= 1
            ok_since = now
    else:
        lag_since = None
        ok_since = None

    desired = coolant(settings, base + settings.boiler_step * boost)
    reason = Reason.WEATHER_CURVE_BOOST if boost else Reason.WEATHER_CURVE
    events: tuple[Event, ...] = ()
    if (
        setpoint is not None
        and desired != setpoint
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
        BoilerDecision(True, desired, reason),
        base,
        desired,
        setpoint_since,
        boost,
        lag_since,
        ok_since,
        events,
    )
