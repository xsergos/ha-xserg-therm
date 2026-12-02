from __future__ import annotations

from datetime import datetime

from .models import ControllerState, Reason, Season, SeasonMode, Settings

MANUAL_SEASONS = {
    SeasonMode.WINTER: Season.WINTER,
    SeasonMode.SHOULDER: Season.SHOULDER,
    SeasonMode.SUMMER: Season.SUMMER,
    SeasonMode.OFF: Season.NEUTRAL,
}


def shoulder_allowed(settings: Settings) -> bool:
    return settings.ac_heat_enabled and not settings.ac_ban


def _candidate(
    settings: Settings, now: datetime, avg: float, current: Season | None
) -> tuple[Season, Reason]:
    h = settings.season_hysteresis
    shoulder_min = settings.shoulder_min + (-h if current is Season.SHOULDER else h)
    winter_below = settings.winter_below + (h if current is Season.WINTER else -h)
    summer_above = settings.summer_above + (-h if current is Season.SUMMER else h)
    in_window = any(window.contains(now.date()) for window in settings.shoulder_windows)
    if in_window and shoulder_allowed(settings) and avg >= shoulder_min:
        return Season.SHOULDER, Reason.SHOULDER_WINDOW
    if avg < winter_below:
        return Season.WINTER, Reason.BELOW_WINTER
    if avg > summer_above:
        return Season.SUMMER, Reason.ABOVE_SUMMER
    return Season.NEUTRAL, Reason.BETWEEN


def evaluate_season(
    settings: Settings, now: datetime, outdoor_avg: float | None, state: ControllerState
) -> tuple[Season, Reason]:
    if settings.season_mode is not SeasonMode.AUTO:
        return MANUAL_SEASONS[settings.season_mode], Reason.MANUAL_SEASON

    current = state.season
    if outdoor_avg is None:
        return current or Season.WINTER, Reason.NO_OUTDOOR_DATA

    candidate, reason = _candidate(settings, now, outdoor_avg, current)
    if current is None or candidate is current:
        return candidate, reason
    if current is Season.SHOULDER and not shoulder_allowed(settings):
        return candidate, reason
    if (
        state.season_since is not None
        and now - state.season_since < settings.season_min_hold
    ):
        return current, Reason.SEASON_HOLD
    return candidate, reason
