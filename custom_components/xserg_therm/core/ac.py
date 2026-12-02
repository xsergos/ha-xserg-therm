from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import (
    AcDecision,
    AcInput,
    AcMode,
    Event,
    EventKind,
    Override,
    Reason,
    RoomDecision,
    Season,
    Settings,
)

SEASON_MODES = {Season.SHOULDER: AcMode.HEAT, Season.SUMMER: AcMode.COOL}


@dataclass(frozen=True, slots=True)
class AcResult:
    decision: AcDecision
    mode: AcMode
    since: datetime | None
    override: Override | None
    events: tuple[Event, ...]


def _block_reason(
    settings: Settings,
    wanted: AcMode,
    outdoor: float | None,
    away: bool,
    boiler_heating: bool,
) -> Reason | None:
    if settings.ac_ban:
        return Reason.AC_BAN
    if wanted is AcMode.OFF:
        return Reason.AC_SEASON
    if wanted is AcMode.HEAT and not settings.ac_heat_enabled:
        return Reason.AC_HEAT_DISABLED
    if outdoor is None:
        return Reason.AC_NO_OUTDOOR
    if wanted is AcMode.HEAT:
        if outdoor < settings.ac_heat_min_outdoor:
            return Reason.AC_OUTDOOR_COLD
        if boiler_heating:
            return Reason.AC_BOILER_ON
    if wanted is AcMode.COOL:
        if outdoor < settings.ac_cool_min_outdoor:
            return Reason.AC_OUTDOOR_COLD
        if away:
            return Reason.AC_AWAY
    return None


def _switch(
    current: AcMode, since: datetime | None, desired: AcMode, now: datetime
) -> tuple[AcMode, datetime | None]:
    if desired is current:
        return current, since
    return desired, now


def evaluate_ac(
    settings: Settings,
    ac: AcInput,
    room: RoomDecision,
    room_temperature: float | None,
    season: Season,
    outdoor: float | None,
    away: bool,
    boiler_heating: bool,
    now: datetime,
    state_mode: AcMode,
    state_since: datetime | None,
    state_override: Override | None,
) -> AcResult:
    wanted = SEASON_MODES.get(season, AcMode.OFF)
    blocked = _block_reason(settings, wanted, outdoor, away, boiler_heating)
    if blocked is not None:
        events: tuple[Event, ...] = ()
        if ac.manual_mode not in (None, AcMode.OFF):
            events = (
                Event(
                    EventKind.AC_BLOCKED,
                    {"room": ac.room_id, "mode": ac.manual_mode, "reason": blocked},
                ),
            )
        mode, since = _switch(state_mode, state_since, AcMode.OFF, now)
        return AcResult(
            AcDecision(AcMode.OFF, None, blocked), mode, since, None, events
        )

    target = room.heat_target if wanted is AcMode.HEAT else room.cool_target

    override = state_override
    if override is not None and (
        override.preset is not room.preset or override.away != away
    ):
        override = None
    if ac.manual_mode is not None:
        override = Override(
            target=ac.manual_target
            if ac.manual_target is not None
            else (target or 0.0),
            preset=room.preset,
            away=away,
            mode=ac.manual_mode,
        )
    if override is not None and override.mode is not None:
        mode, since = _switch(state_mode, state_since, override.mode, now)
        override_target = None if override.mode is AcMode.OFF else override.target
        return AcResult(
            AcDecision(override.mode, override_target, Reason.AC_OVERRIDE),
            mode,
            since,
            override,
            (),
        )

    if target is None:
        mode, since = _switch(state_mode, state_since, AcMode.OFF, now)
        return AcResult(
            AcDecision(AcMode.OFF, None, Reason.AC_SEASON), mode, since, None, ()
        )
    if room_temperature is None:
        mode, since = _switch(state_mode, state_since, AcMode.OFF, now)
        return AcResult(
            AcDecision(AcMode.OFF, None, Reason.AC_NO_ROOM_TEMP), mode, since, None, ()
        )

    h = settings.ac_hysteresis
    running = state_mode is wanted
    if wanted is AcMode.HEAT:
        needed = (
            room_temperature < target + h if running else room_temperature <= target - h
        )
    else:
        needed = (
            room_temperature > target - h if running else room_temperature >= target + h
        )
    desired = wanted if needed else AcMode.OFF
    reason = Reason.AC_NEEDED if needed else Reason.AC_REACHED

    if desired is not state_mode and state_since is not None:
        hold = settings.ac_min_off if state_mode is AcMode.OFF else settings.ac_min_on
        if now - state_since < hold:
            desired = state_mode
            reason = Reason.AC_HOLD

    mode, since = _switch(state_mode, state_since, desired, now)
    decision_target = target if desired is not AcMode.OFF else None
    return AcResult(AcDecision(desired, decision_target, reason), mode, since, None, ())
