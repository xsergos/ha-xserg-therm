from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any


class Season(StrEnum):
    WINTER = "winter"
    SHOULDER = "shoulder"
    SUMMER = "summer"
    NEUTRAL = "neutral"


class SeasonMode(StrEnum):
    AUTO = "auto"
    WINTER = "winter"
    SHOULDER = "shoulder"
    SUMMER = "summer"
    OFF = "off"


class Preset(StrEnum):
    COMFORT = "comfort"
    ECO = "eco"
    SLEEP = "sleep"
    AWAY = "away"


class AcMode(StrEnum):
    OFF = "off"
    HEAT = "heat"
    COOL = "cool"


class Regulation(StrEnum):
    TRV = "trv"
    BOILER = "boiler"


class AwayBoiler(StrEnum):
    MAINTAIN = "maintain"
    OFF = "off"
    COOLANT_40 = "40"
    COOLANT_50 = "50"
    COOLANT_60 = "60"
    COOLANT_70 = "70"


class StepTiming(StrEnum):
    FIXED = "fixed"
    TREND = "trend"


class TargetSource(StrEnum):
    SCHEDULE = "schedule"
    OVERRIDE = "override"
    AWAY = "away"
    OFF = "off"


class Reason(StrEnum):
    MANUAL_SEASON = "manual_season"
    NO_OUTDOOR_DATA = "no_outdoor_data"
    SHOULDER_WINDOW = "shoulder_window"
    BELOW_WINTER = "below_winter"
    ABOVE_SUMMER = "above_summer"
    BETWEEN = "between"
    SEASON_HOLD = "season_hold"
    GAS_ALARM = "gas_alarm"
    BOILER_BAN = "boiler_ban"
    NOT_WINTER = "not_winter"
    WEATHER_CURVE = "weather_curve"
    WEATHER_CURVE_BOOST = "weather_curve_boost"
    WEATHER_CURVE_CUT = "weather_curve_cut"
    ROOMS_WARM = "rooms_warm"
    AWAY_OFF = "away_off"
    AWAY_FIXED = "away_fixed"
    RATE_LIMIT = "rate_limit"
    AC_BAN = "ac_ban"
    AC_HEAT_DISABLED = "ac_heat_disabled"
    AC_SEASON = "ac_season"
    AC_OUTDOOR_COLD = "ac_outdoor_cold"
    AC_NO_OUTDOOR = "ac_no_outdoor"
    AC_BOILER_ON = "ac_boiler_on"
    AC_AWAY = "ac_away"
    AC_NO_ROOM_TEMP = "ac_no_room_temp"
    AC_REACHED = "ac_reached"
    AC_NEEDED = "ac_needed"
    AC_HOLD = "ac_hold"
    AC_OVERRIDE = "ac_override"


class EventKind(StrEnum):
    SEASON_CHANGED = "season_changed"
    OVERRIDE_STARTED = "override_started"
    OVERRIDE_ENDED = "override_ended"
    AC_BLOCKED = "ac_blocked"
    CORRIDOR_BOOST_STARTED = "corridor_boost_started"
    CORRIDOR_BOOST_ENDED = "corridor_boost_ended"
    BOILER_SETPOINT_CHANGED = "boiler_setpoint_changed"


@dataclass(frozen=True, slots=True)
class DateWindow:
    start: tuple[int, int]
    end: tuple[int, int]

    def contains(self, day: date) -> bool:
        current = (day.month, day.day)
        if self.start <= self.end:
            return self.start <= current <= self.end
        return current >= self.start or current <= self.end


@dataclass(frozen=True, slots=True)
class Settings:
    season_mode: SeasonMode = SeasonMode.AUTO
    winter_below: float = 8.0
    summer_above: float = 15.0
    shoulder_min: float = 5.0
    season_hysteresis: float = 0.5
    season_min_hold: timedelta = timedelta(hours=12)
    shoulder_windows: tuple[DateWindow, ...] = (
        DateWindow((4, 1), (5, 15)),
        DateWindow((9, 15), (10, 31)),
    )
    ac_heat_enabled: bool = True
    ac_ban: bool = False
    boiler_ban: bool = False
    ac_heat_min_outdoor: float = 0.0
    ac_cool_min_outdoor: float = 15.0
    ac_hysteresis: float = 0.5
    ac_min_on: timedelta = timedelta(minutes=10)
    ac_min_off: timedelta = timedelta(minutes=5)
    boiler_min: float = 40.0
    boiler_max: float = 70.0
    boiler_step: float = 10.0
    boiler_curve: tuple[tuple[float, float], ...] = (
        (0.0, 50.0),
        (-10.0, 60.0),
        (-20.0, 70.0),
    )
    boiler_lag: float = 1.0
    boiler_lag_time: timedelta = timedelta(minutes=60)
    step_timing: StepTiming = StepTiming.TREND
    boiler_horizon: timedelta = timedelta(minutes=60)
    trend_window: timedelta = timedelta(minutes=30)
    boiler_change_interval: timedelta = timedelta(minutes=30)
    room_ok_margin: float = 0.3
    room_warm_margin: float = 0.5
    regulation: Regulation = Regulation.TRV
    away_boiler: AwayBoiler = AwayBoiler.MAINTAIN
    corridor_raise: float = 1.0
    corridor_cap: float = 25.0
    corridor_hysteresis: float = 0.3
    trv_deadband: float = 0.5
    trv_offset_interval: timedelta = timedelta(minutes=10)


@dataclass(frozen=True, slots=True)
class RoomConfig:
    room_id: str
    presets: Mapping[Preset, float]
    cool_presets: Mapping[Preset, float] | None = None
    corridor_neighbor: bool = False
    trv_weight: float = 0.0


@dataclass(frozen=True, slots=True)
class CorridorConfig:
    min_comfort: float = 20.0
    min_sleep: float = 18.0


@dataclass(frozen=True, slots=True)
class RoomInput:
    room_id: str
    temperature: float | None
    schedule_preset: Preset | None
    manual_target: float | None = None
    trv_temperature: float | None = None
    manual_trv_target: float | None = None
    trv_min: float | None = None
    trv_max: float | None = None
    trv_step: float | None = None


@dataclass(frozen=True, slots=True)
class CorridorInput:
    temperature: float | None
    schedule_preset: Preset | None


@dataclass(frozen=True, slots=True)
class AcInput:
    room_id: str
    mode: AcMode
    available: bool = True
    manual_mode: AcMode | None = None
    manual_target: float | None = None


@dataclass(frozen=True, slots=True)
class Snapshot:
    now: datetime
    outdoor: float | None
    outdoor_avg: float | None
    away: bool
    gas_alarm: bool
    rooms: tuple[RoomInput, ...] = ()
    corridor: CorridorInput | None = None
    ac: AcInput | None = None
    force_boiler_step: bool = False


@dataclass(frozen=True, slots=True)
class Config:
    settings: Settings = field(default_factory=Settings)
    rooms: Mapping[str, RoomConfig] = field(default_factory=dict)
    corridor: CorridorConfig | None = None
    ac_room: str | None = None


@dataclass(frozen=True, slots=True)
class Override:
    target: float
    preset: Preset
    away: bool
    mode: AcMode | None = None


@dataclass(frozen=True, slots=True)
class TrvTarget:
    target: float
    base: float
    since: datetime


@dataclass(frozen=True, slots=True)
class ControllerState:
    season: Season | None = None
    season_since: datetime | None = None
    overrides: Mapping[str, Override] = field(default_factory=dict)
    ac_override: Override | None = None
    corridor_boost: bool = False
    ac_mode: AcMode = AcMode.OFF
    ac_since: datetime | None = None
    boiler_base: float | None = None
    boiler_setpoint: float | None = None
    boiler_setpoint_since: datetime | None = None
    boiler_boost: int = 0
    lag_since: datetime | None = None
    ok_since: datetime | None = None
    trv_targets: Mapping[str, TrvTarget] = field(default_factory=dict)
    room_history: Mapping[str, tuple[tuple[datetime, float], ...]] = field(
        default_factory=dict
    )


@dataclass(frozen=True, slots=True)
class Event:
    kind: EventKind
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoomDecision:
    room_id: str
    preset: Preset
    source: TargetSource
    heat_target: float | None
    cool_target: float | None
    corridor_raise: float
    lagging: bool
    temperature: float | None = None
    trv_target: float | None = None
    trend: float | None = None


@dataclass(frozen=True, slots=True)
class AcDecision:
    mode: AcMode
    target: float | None
    reason: Reason


@dataclass(frozen=True, slots=True)
class BoilerDecision:
    heating: bool
    setpoint: float | None
    reason: Reason
    next_at: datetime | None = None
    next_heating: bool = True
    next_setpoint: float | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    season: Season
    season_reason: Reason
    rooms: Mapping[str, RoomDecision]
    ac: AcDecision | None
    boiler: BoilerDecision
    corridor_boost: bool
    heat_demand: bool
    events: tuple[Event, ...]
    state: ControllerState
