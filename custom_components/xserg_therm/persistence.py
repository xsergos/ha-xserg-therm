from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any

from .core import (
    AcMode,
    AwayBoiler,
    ControllerState,
    CorridorConfig,
    DateWindow,
    Override,
    Preset,
    Regulation,
    Season,
    SeasonMode,
    Settings,
    StepTiming,
    TrvTarget,
)

HEAT_PRESETS = (Preset.COMFORT, Preset.ECO, Preset.SLEEP, Preset.AWAY)
COOL_PRESETS = (Preset.COMFORT, Preset.ECO, Preset.SLEEP)
HEAT_DEFAULTS = {
    Preset.COMFORT: 22.0,
    Preset.ECO: 20.0,
    Preset.SLEEP: 19.0,
    Preset.AWAY: 16.0,
}
COOL_DEFAULTS = {Preset.COMFORT: 24.0, Preset.ECO: 26.0, Preset.SLEEP: 25.0}
CURVE_STEPS = (1, 2, 3)
WINDOW_KEYS = ("spring_start", "spring_end", "autumn_start", "autumn_end")
LEGACY_CURVE_KEYS = {
    "boiler_curve_50": "boiler_curve_1_outdoor",
    "boiler_curve_60": "boiler_curve_2_outdoor",
    "boiler_curve_70": "boiler_curve_3_outdoor",
}
RUNTIME_DEFAULTS: dict[str, float] = {
    "update_interval": 60.0,
    "external_push_interval": 10.0,
    "outdoor_window": 24.0,
    "outdoor_sample_interval": 10.0,
    "outdoor_min_samples": 3.0,
}

KIND_HEAT = "heat"
KIND_COOL = "cool"
KIND_WEIGHT = "trv_weight"
KIND_PRESET = "preset"
DEFAULT_ROOM_PRESET = Preset.COMFORT


def _minutes(value: timedelta) -> float:
    return value.total_seconds() / 60


def _hours(value: timedelta) -> float:
    return value.total_seconds() / 3600


def curve_key(step: int, part: str) -> str:
    return f"boiler_curve_{step}_{part}"


def default_settings() -> dict[str, Any]:
    base = Settings()
    corridor = CorridorConfig()
    spring, autumn = base.shoulder_windows
    curve = {
        key: value
        for step, (threshold, level) in zip(CURVE_STEPS, base.boiler_curve, strict=True)
        for key, value in (
            (curve_key(step, "outdoor"), threshold),
            (curve_key(step, "coolant"), level),
        )
    }
    return {
        "auto": False,
        "season_mode": base.season_mode.value,
        "winter_below": base.winter_below,
        "summer_above": base.summer_above,
        "shoulder_min": base.shoulder_min,
        "season_hysteresis": base.season_hysteresis,
        "season_min_hold": _hours(base.season_min_hold),
        "spring_start": list(spring.start),
        "spring_end": list(spring.end),
        "autumn_start": list(autumn.start),
        "autumn_end": list(autumn.end),
        "ac_heat_enabled": base.ac_heat_enabled,
        "ac_ban": base.ac_ban,
        "boiler_ban": base.boiler_ban,
        "ac_heat_min_outdoor": base.ac_heat_min_outdoor,
        "ac_cool_min_outdoor": base.ac_cool_min_outdoor,
        "ac_hysteresis": base.ac_hysteresis,
        "ac_min_on": _minutes(base.ac_min_on),
        "ac_min_off": _minutes(base.ac_min_off),
        **curve,
        "boiler_min": base.boiler_min,
        "boiler_max": base.boiler_max,
        "boiler_change_interval": _minutes(base.boiler_change_interval),
        "room_ok_margin": base.room_ok_margin,
        "room_warm_margin": base.room_warm_margin,
        "regulation": base.regulation.value,
        "away_boiler": base.away_boiler.value,
        "boiler_lag": base.boiler_lag,
        "boiler_lag_time": _minutes(base.boiler_lag_time),
        "step_timing": base.step_timing.value,
        "boiler_horizon": _minutes(base.boiler_horizon),
        "trend_window": _minutes(base.trend_window),
        "corridor_raise": base.corridor_raise,
        "corridor_cap": base.corridor_cap,
        "corridor_hysteresis": base.corridor_hysteresis,
        "corridor_min_comfort": corridor.min_comfort,
        "corridor_min_sleep": corridor.min_sleep,
        "trv_deadband": base.trv_deadband,
        "trv_offset_interval": _minutes(base.trv_offset_interval),
        **RUNTIME_DEFAULTS,
    }


def merge_settings(stored: Mapping[str, Any] | None) -> dict[str, Any]:
    values = default_settings()
    stored = dict(stored or {})
    for legacy, key in LEGACY_CURVE_KEYS.items():
        if legacy in stored and key not in stored:
            stored[key] = stored[legacy]
    for key, value in stored.items():
        if key in values and type(value) is type(values[key]):
            values[key] = value
        elif (
            key in values
            and isinstance(values[key], float)
            and isinstance(value, int)
            and not isinstance(value, bool)
        ):
            values[key] = float(value)
    try:
        SeasonMode(values["season_mode"])
    except ValueError:
        values["season_mode"] = Settings().season_mode.value
    try:
        Regulation(values["regulation"])
    except ValueError:
        values["regulation"] = Settings().regulation.value
    try:
        AwayBoiler(values["away_boiler"])
    except ValueError:
        values["away_boiler"] = Settings().away_boiler.value
    try:
        StepTiming(values["step_timing"])
    except ValueError:
        values["step_timing"] = Settings().step_timing.value
    defaults = default_settings()
    for key in WINDOW_KEYS:
        if window_day(values[key]) is None:
            values[key] = defaults[key]
    return values


def window_day(value: Any) -> tuple[int, int] | None:
    if not isinstance(value, list | tuple) or len(value) != 2:
        return None
    month, day = value
    if not isinstance(month, int) or not isinstance(day, int):
        return None
    try:
        date(2000, month, day)
    except ValueError:
        return None
    return month, day


def window_date(value: Any, year: int) -> date:
    month, day = window_day(value) or (1, 1)
    try:
        return date(year, month, day)
    except ValueError:
        return date(year, month, 28)


def build_settings(values: Mapping[str, Any]) -> Settings:
    base = Settings()
    spring, autumn = base.shoulder_windows
    return replace(
        base,
        season_mode=SeasonMode(values["season_mode"]),
        winter_below=values["winter_below"],
        summer_above=values["summer_above"],
        shoulder_min=values["shoulder_min"],
        season_hysteresis=values["season_hysteresis"],
        season_min_hold=timedelta(hours=values["season_min_hold"]),
        shoulder_windows=(
            DateWindow(
                window_day(values["spring_start"]) or spring.start,
                window_day(values["spring_end"]) or spring.end,
            ),
            DateWindow(
                window_day(values["autumn_start"]) or autumn.start,
                window_day(values["autumn_end"]) or autumn.end,
            ),
        ),
        ac_heat_enabled=values["ac_heat_enabled"],
        ac_ban=values["ac_ban"],
        boiler_ban=values["boiler_ban"],
        ac_heat_min_outdoor=values["ac_heat_min_outdoor"],
        ac_cool_min_outdoor=values["ac_cool_min_outdoor"],
        ac_hysteresis=values["ac_hysteresis"],
        ac_min_on=timedelta(minutes=values["ac_min_on"]),
        ac_min_off=timedelta(minutes=values["ac_min_off"]),
        boiler_min=values["boiler_min"],
        boiler_max=values["boiler_max"],
        boiler_curve=tuple(
            (values[curve_key(step, "outdoor")], values[curve_key(step, "coolant")])
            for step in CURVE_STEPS
        ),
        boiler_change_interval=timedelta(minutes=values["boiler_change_interval"]),
        room_ok_margin=values["room_ok_margin"],
        room_warm_margin=values["room_warm_margin"],
        regulation=Regulation(values["regulation"]),
        away_boiler=AwayBoiler(values["away_boiler"]),
        boiler_lag=values["boiler_lag"],
        boiler_lag_time=timedelta(minutes=values["boiler_lag_time"]),
        step_timing=StepTiming(values["step_timing"]),
        boiler_horizon=timedelta(minutes=values["boiler_horizon"]),
        trend_window=timedelta(minutes=values["trend_window"]),
        corridor_raise=values["corridor_raise"],
        corridor_cap=values["corridor_cap"],
        corridor_hysteresis=values["corridor_hysteresis"],
        trv_deadband=values["trv_deadband"],
        trv_offset_interval=timedelta(minutes=values["trv_offset_interval"]),
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def default_room_presets() -> dict[str, Any]:
    return {
        KIND_HEAT: {preset.value: value for preset, value in HEAT_DEFAULTS.items()},
        KIND_COOL: {preset.value: value for preset, value in COOL_DEFAULTS.items()},
        KIND_WEIGHT: 0.0,
        KIND_PRESET: DEFAULT_ROOM_PRESET.value,
    }


def merge_room_presets(stored: Any) -> dict[str, Any]:
    values = default_room_presets()
    if not isinstance(stored, Mapping):
        return values
    weight = stored.get(KIND_WEIGHT)
    if _is_number(weight) and 0 <= weight <= 100:
        values[KIND_WEIGHT] = float(weight)
    selected = stored.get(KIND_PRESET)
    if selected in {preset.value for preset in Preset}:
        values[KIND_PRESET] = selected
    for kind in (KIND_HEAT, KIND_COOL):
        presets = values[kind]
        stored_kind = stored.get(kind)
        if not isinstance(stored_kind, Mapping):
            continue
        for preset in presets:
            value = stored_kind.get(preset)
            if _is_number(value):
                presets[preset] = float(value)
    return values


def _dump_datetime(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _load_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _dump_override(override: Override | None) -> dict[str, Any] | None:
    if override is None:
        return None
    return {
        "target": override.target,
        "preset": override.preset.value,
        "away": override.away,
        "mode": None if override.mode is None else override.mode.value,
    }


def _load_override(data: Any) -> Override | None:
    if not isinstance(data, Mapping):
        return None
    try:
        return Override(
            target=float(data["target"]),
            preset=Preset(data["preset"]),
            away=bool(data["away"]),
            mode=None if data.get("mode") is None else AcMode(data["mode"]),
        )
    except KeyError, TypeError, ValueError:
        return None


def _load_trv_targets(data: Any) -> dict[str, TrvTarget]:
    targets: dict[str, TrvTarget] = {}
    if not isinstance(data, Mapping):
        return targets
    for room_id, item in data.items():
        if not isinstance(item, Mapping):
            continue
        target, base = item.get("target"), item.get("base")
        since = _load_datetime(item.get("since"))
        if _is_number(target) and _is_number(base) and since is not None:
            targets[str(room_id)] = TrvTarget(float(target), float(base), since)
    return targets


def _load_history(data: Any) -> dict[str, tuple[tuple[datetime, float], ...]]:
    if not isinstance(data, Mapping):
        return {}
    return {
        str(room_id): tuple(load_samples(samples)) for room_id, samples in data.items()
    }


def dump_state(state: ControllerState) -> dict[str, Any]:
    return {
        "season": None if state.season is None else state.season.value,
        "season_since": _dump_datetime(state.season_since),
        "overrides": {
            room_id: _dump_override(override)
            for room_id, override in state.overrides.items()
        },
        "ac_override": _dump_override(state.ac_override),
        "corridor_boost": state.corridor_boost,
        "ac_mode": state.ac_mode.value,
        "ac_since": _dump_datetime(state.ac_since),
        "boiler_base": state.boiler_base,
        "boiler_setpoint": state.boiler_setpoint,
        "boiler_setpoint_since": _dump_datetime(state.boiler_setpoint_since),
        "boiler_boost": state.boiler_boost,
        "lag_since": _dump_datetime(state.lag_since),
        "ok_since": _dump_datetime(state.ok_since),
        "trv_targets": {
            room_id: {
                "target": item.target,
                "base": item.base,
                "since": item.since.isoformat(),
            }
            for room_id, item in state.trv_targets.items()
        },
        "room_history": {
            room_id: dump_samples(list(samples))
            for room_id, samples in state.room_history.items()
        },
    }


def _load_float(value: Any) -> float | None:
    return float(value) if _is_number(value) else None


def _load_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def load_state(data: Any) -> ControllerState:
    if not isinstance(data, Mapping):
        return ControllerState()
    try:
        season = None if data.get("season") is None else Season(data["season"])
        ac_mode = AcMode(data.get("ac_mode") or AcMode.OFF.value)
    except ValueError:
        return ControllerState()
    raw_overrides = data.get("overrides")
    overrides = {
        str(room_id): override
        for room_id, raw in (
            raw_overrides.items() if isinstance(raw_overrides, Mapping) else ()
        )
        if (override := _load_override(raw)) is not None
    }
    return ControllerState(
        season=season,
        season_since=_load_datetime(data.get("season_since")),
        overrides=overrides,
        ac_override=_load_override(data.get("ac_override")),
        corridor_boost=bool(data.get("corridor_boost", False)),
        ac_mode=ac_mode,
        ac_since=_load_datetime(data.get("ac_since")),
        boiler_base=_load_float(data.get("boiler_base")),
        boiler_setpoint=_load_float(data.get("boiler_setpoint")),
        boiler_setpoint_since=_load_datetime(data.get("boiler_setpoint_since")),
        boiler_boost=_load_int(data.get("boiler_boost")) or 0,
        lag_since=_load_datetime(data.get("lag_since")),
        ok_since=_load_datetime(data.get("ok_since")),
        trv_targets=_load_trv_targets(data.get("trv_targets")),
        room_history=_load_history(data.get("room_history")),
    )


def dump_samples(samples: list[tuple[datetime, float]]) -> list[list[Any]]:
    return [[moment.isoformat(), value] for moment, value in samples]


def load_samples(data: Any) -> list[tuple[datetime, float]]:
    samples: list[tuple[datetime, float]] = []
    if not isinstance(data, list):
        return samples
    for item in data:
        if not isinstance(item, list | tuple) or len(item) != 2:
            continue
        moment = _load_datetime(item[0])
        value = item[1]
        if moment is None or isinstance(value, bool):
            continue
        if isinstance(value, int | float):
            samples.append((moment, float(value)))
    return samples


def add_sample(
    samples: list[tuple[datetime, float]],
    now: datetime,
    value: float | None,
    window: timedelta,
    interval: timedelta,
) -> list[tuple[datetime, float]]:
    recent = [(moment, v) for moment, v in samples if now - moment <= window]
    if value is not None and (not recent or now - recent[-1][0] >= interval):
        recent.append((now, value))
    return recent


def outdoor_average(
    samples: list[tuple[datetime, float]],
    now: datetime,
    window: timedelta,
    minimum: int,
) -> float | None:
    values = [value for moment, value in samples if now - moment <= window]
    if not values or len(values) < minimum:
        return None
    return sum(values) / len(values)


def json_safe(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [json_safe(item) for item in value]
    return value
