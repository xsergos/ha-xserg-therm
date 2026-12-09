from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from .limits import snap
from .models import (
    AwayBoiler,
    BoilerDecision,
    Event,
    EventKind,
    Reason,
    Regulation,
    RoomDecision,
    Season,
    Settings,
    StepTiming,
)

MAX_WAIT_HOURS = 24.0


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


def _level(
    settings: Settings, base: float, boost: int, floor: int, regulate: bool
) -> float | None:
    if regulate and boost == floor:
        return None
    return coolant(settings, base + settings.boiler_step * boost)


def _due(since: datetime | None, delay: timedelta) -> datetime | None:
    return None if since is None else since + delay


def _within(wait: float) -> float | None:
    return wait if wait <= MAX_WAIT_HOURS else None


def _wait_below(
    temperature: float, trend: float, threshold: float, horizon: float
) -> float | None:
    if temperature + trend * horizon <= threshold:
        return 0.0
    if trend >= 0:
        return None
    return _within((threshold - temperature) / trend - horizon)


def _wait_above(
    temperature: float, trend: float, threshold: float, horizon: float
) -> float | None:
    if temperature + trend * horizon >= threshold:
        return 0.0
    if trend <= 0:
        return None
    return _within((threshold - temperature) / trend - horizon)


def _trend_plan(
    settings: Settings,
    known: Mapping[str, tuple[float, float, float | None]],
    base: float,
    boost: int,
    floor: int,
    regulate: bool,
) -> tuple[int, float | None]:
    horizon = settings.boiler_horizon.total_seconds() / 3600
    trended = [
        (temperature, target, trend)
        for temperature, target, trend in known.values()
        if trend is not None
    ]
    up: float | None = None
    off = regulate and boost == floor
    if off or base + settings.boiler_step * (boost + 1) <= settings.boiler_max:
        margin = 0.0 if off else settings.boiler_lag
        waits = [
            wait
            for temperature, target, trend in trended
            if (wait := _wait_below(temperature, trend, target - margin, horizon))
            is not None
        ]
        up = min(waits, default=None)
    down: float | None = None
    if boost > floor and trended and len(trended) == len(known):
        margin = settings.room_warm_margin if regulate else -settings.room_ok_margin
        waits = [
            _wait_above(temperature, trend, target + margin, horizon)
            for temperature, target, trend in trended
        ]
        if all(wait is not None for wait in waits):
            down = max(wait for wait in waits if wait is not None)
    if up is not None and (down is None or up <= down):
        return 1, up
    if down is not None:
        return -1, down
    return 0, None


def _away_result(
    settings: Settings,
    base: float | None,
    setpoint: float | None,
    setpoint_since: datetime | None,
    now: datetime,
) -> BoilerResult:
    if settings.away_boiler is AwayBoiler.OFF:
        return BoilerResult(
            BoilerDecision(False, None, Reason.AWAY_OFF),
            base,
            setpoint,
            setpoint_since,
            0,
            None,
            None,
            (),
        )
    desired = coolant(settings, float(settings.away_boiler.value))
    events: tuple[Event, ...] = ()
    if desired != setpoint:
        events = (
            Event(
                EventKind.BOILER_SETPOINT_CHANGED,
                {"from": setpoint, "to": desired, "boost": 0},
            ),
        )
        setpoint_since = now
    return BoilerResult(
        BoilerDecision(True, desired, Reason.AWAY_FIXED),
        base,
        desired,
        setpoint_since,
        0,
        None,
        None,
        events,
    )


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
    force: bool = False,
    trends: Mapping[str, float | None] | None = None,
    away: bool = False,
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
    if away and settings.away_boiler is not AwayBoiler.MAINTAIN:
        return _away_result(settings, base, setpoint, setpoint_since, now)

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
    by_trend = settings.step_timing is StepTiming.TREND
    trends = trends or {}
    forecast = {
        room_id: (temperature, target, trends.get(room_id))
        for room_id, (temperature, target) in known.items()
    }
    ready_at = _due(setpoint_since, settings.boiler_change_interval)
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

    if by_trend:
        lag_since = None
        ok_since = None
        direction, wait = _trend_plan(settings, forecast, base, boost, floor, regulate)
        ready = ready_at is None or now >= ready_at
        if direction and (force or (wait == 0 and ready)):
            boost += direction
    elif regulate and boost == floor and cold:
        lag_since = now if lagging else None
        ok_since = None
        boost += 1
    elif lagging:
        ok_since = None
        lag_since = lag_since or now
        can_raise = base + settings.boiler_step * (boost + 1) <= settings.boiler_max
        if can_raise and (force or now - lag_since >= settings.boiler_lag_time):
            boost += 1
            lag_since = now
    elif settled:
        lag_since = None
        ok_since = ok_since or now
        if boost > floor and (force or now - ok_since >= settings.boiler_lag_time):
            boost -= 1
            ok_since = now
    else:
        lag_since = None
        ok_since = None

    desired = _level(settings, base, boost, floor, regulate)
    if boost > 0:
        reason = Reason.WEATHER_CURVE_BOOST
    elif boost < 0:
        reason = Reason.WEATHER_CURVE_CUT
    else:
        reason = Reason.WEATHER_CURVE
    if desired is None:
        reason = Reason.ROOMS_WARM
    wanted = desired
    events: tuple[Event, ...] = ()
    if (
        desired != setpoint
        and setpoint_since is not None
        and not force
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

    next_at: datetime | None = None
    next_level: float | None = None
    if reason is Reason.RATE_LIMIT:
        next_at, next_level = now, wanted
    elif by_trend:
        direction, wait = _trend_plan(settings, forecast, base, boost, floor, regulate)
        if direction and wait is not None:
            next_at = now + timedelta(hours=wait)
            next_level = _level(settings, base, boost + direction, floor, regulate)
    elif lagging and base + settings.boiler_step * (boost + 1) <= settings.boiler_max:
        next_at = _due(lag_since, settings.boiler_lag_time)
        next_level = _level(settings, base, boost + 1, floor, regulate)
    elif settled and boost > floor:
        next_at = _due(ok_since, settings.boiler_lag_time)
        next_level = _level(settings, base, boost - 1, floor, regulate)
    limit = _due(setpoint_since, settings.boiler_change_interval)
    if next_at is not None and limit is not None:
        next_at = max(next_at, limit)

    return BoilerResult(
        BoilerDecision(
            desired is not None,
            desired,
            reason,
            next_at,
            next_at is not None and next_level is not None,
            next_level,
        ),
        base,
        desired,
        setpoint_since,
        boost,
        lag_since,
        ok_since,
        events,
    )
