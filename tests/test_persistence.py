from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from custom_components.xserg_therm.core import (
    AcMode,
    ControllerState,
    DateWindow,
    EventKind,
    Override,
    Preset,
    Reason,
    Season,
    SeasonMode,
    Settings,
    TrvTarget,
)
from custom_components.xserg_therm.persistence import (
    add_sample,
    build_settings,
    default_settings,
    dump_samples,
    dump_state,
    json_safe,
    load_samples,
    load_state,
    merge_room_presets,
    merge_settings,
    outdoor_average,
    window_date,
)

NOW = datetime(2026, 12, 1, 19, 40, tzinfo=UTC)
WINDOW = timedelta(hours=24)
INTERVAL = timedelta(minutes=10)


def test_default_settings_match_core() -> None:
    assert build_settings(default_settings()) == Settings()


def test_merge_settings_ignores_garbage() -> None:
    values = merge_settings(
        {
            "auto": False,
            "winter_below": 6,
            "summer_above": "hot",
            "season_mode": "bogus",
            "spring_start": [2, 30],
            "unknown": 1,
        }
    )
    assert values["auto"] is False
    assert values["winter_below"] == 6.0
    assert values["summer_above"] == Settings().summer_above
    assert values["season_mode"] == "auto"
    assert values["spring_start"] == [4, 1]
    assert "unknown" not in values


def test_build_settings_converts_units() -> None:
    values = merge_settings(
        {
            "season_mode": "summer",
            "ac_min_on": 15.0,
            "boiler_lag_time": 90.0,
            "boiler_curve_60": -12.0,
            "autumn_start": [9, 1],
        }
    )
    settings = build_settings(values)
    assert settings.season_mode is SeasonMode.SUMMER
    assert settings.ac_min_on == timedelta(minutes=15)
    assert settings.boiler_lag_time == timedelta(minutes=90)
    assert (-12.0, 60) in settings.boiler_curve
    assert settings.shoulder_windows[1] == DateWindow((9, 1), (10, 31))


def test_window_date_handles_leap_day() -> None:
    assert window_date([2, 29], 2027) == date(2027, 2, 28)
    assert window_date([2, 29], 2028) == date(2028, 2, 29)


def test_room_presets_merge() -> None:
    presets = merge_room_presets(
        {"heat": {"comfort": 23, "eco": True}, "cool": None, "trv_weight": 50}
    )
    assert presets["trv_weight"] == 50.0
    assert merge_room_presets({"trv_weight": 150})["trv_weight"] == 0.0
    assert presets["preset"] == "comfort"
    assert merge_room_presets({"preset": "sleep"})["preset"] == "sleep"
    assert merge_room_presets({"preset": "party"})["preset"] == "comfort"
    assert presets["heat"]["comfort"] == 23.0
    assert presets["heat"]["eco"] == 20.0
    assert presets["cool"] == {"comfort": 24.0, "eco": 26.0, "sleep": 25.0}


def test_state_round_trip() -> None:
    state = ControllerState(
        season=Season.WINTER,
        season_since=NOW - timedelta(days=3),
        overrides={"kitchen": Override(23.5, Preset.ECO, False)},
        ac_override=Override(22.0, Preset.COMFORT, False, AcMode.COOL),
        corridor_boost=True,
        ac_mode=AcMode.COOL,
        ac_since=NOW,
        boiler_base=50,
        boiler_setpoint=60,
        boiler_setpoint_since=NOW,
        boiler_boost=1,
        lag_since=NOW,
        ok_since=None,
        trv_targets={"living": TrvTarget(21.0, 22.0, NOW)},
        room_history={"living": ((NOW - timedelta(minutes=1), 21.5), (NOW, 21.6))},
    )
    stored = json.loads(json.dumps(dump_state(state)))
    assert load_state(stored) == state


def test_load_state_tolerates_garbage() -> None:
    assert load_state(None) == ControllerState()
    assert load_state({"season": "spring"}) == ControllerState()
    state = load_state(
        {
            "season": "summer",
            "overrides": {"bath": {"target": "x"}, "living": None},
            "boiler_setpoint": True,
            "season_since": "yesterday",
            "trv_targets": {"living": {"target": 21, "base": "x", "since": None}},
        }
    )
    assert state.trv_targets == {}
    assert state.season is Season.SUMMER
    assert state.overrides == {}
    assert state.boiler_setpoint is None
    assert state.season_since is None


def test_outdoor_samples() -> None:
    samples: list[tuple[datetime, float]] = []
    samples = add_sample(samples, NOW, -6.0, WINDOW, INTERVAL)
    samples = add_sample(samples, NOW + timedelta(minutes=5), -7.0, WINDOW, INTERVAL)
    assert len(samples) == 1
    assert outdoor_average(samples, NOW, WINDOW, 3) is None
    samples = add_sample(samples, NOW + timedelta(minutes=10), -8.0, WINDOW, INTERVAL)
    samples = add_sample(samples, NOW + timedelta(minutes=20), None, WINDOW, INTERVAL)
    samples = add_sample(samples, NOW + timedelta(minutes=30), -10.0, WINDOW, INTERVAL)
    assert outdoor_average(samples, NOW + timedelta(minutes=30), WINDOW, 3) == -8.0
    later = NOW + timedelta(hours=24, minutes=5)
    assert outdoor_average(samples, later, WINDOW, 3) is None
    restored = load_samples(json.loads(json.dumps(dump_samples(samples))))
    assert restored == samples
    assert add_sample(samples, later, 1.0, WINDOW, INTERVAL) == [
        *[sample for sample in samples if later - sample[0] <= timedelta(hours=24)],
        (later, 1.0),
    ]


def test_json_safe() -> None:
    data = json_safe(
        {
            "from": Season.WINTER,
            "reason": Reason.AC_SEASON,
            "kind": EventKind.AC_BLOCKED,
            "at": NOW,
            "values": (1, Preset.ECO),
        }
    )
    assert data == {
        "from": "winter",
        "reason": "ac_season",
        "kind": "ac_blocked",
        "at": NOW.isoformat(),
        "values": [1, "eco"],
    }
    json.dumps(data)


def test_outdoor_sampling_parameters() -> None:
    samples: list[tuple[datetime, float]] = []
    for minutes, value in ((0, 1.0), (2, 2.0), (4, 3.0), (6, 4.0)):
        samples = add_sample(
            samples,
            NOW + timedelta(minutes=minutes),
            value,
            timedelta(minutes=5),
            timedelta(minutes=2),
        )
    assert samples == [
        (NOW + timedelta(minutes=2), 2.0),
        (NOW + timedelta(minutes=4), 3.0),
        (NOW + timedelta(minutes=6), 4.0),
    ]
    later = NOW + timedelta(minutes=6)
    assert outdoor_average(samples, later, timedelta(minutes=5), 2) == 3.0
    assert outdoor_average(samples, later, timedelta(minutes=5), 4) is None


def test_legacy_curve_keys_migrated() -> None:
    values = merge_settings({"boiler_curve_50": 2.0, "boiler_curve_70": -18})
    assert values["boiler_curve_1_outdoor"] == 2.0
    assert values["boiler_curve_3_outdoor"] == -18.0
    assert values["boiler_curve_2_outdoor"] == -10.0
    assert "boiler_curve_50" not in values


def test_new_settings_reach_core() -> None:
    values = merge_settings(
        {
            "season_hysteresis": 1.0,
            "season_min_hold": 2,
            "boiler_min": 45.0,
            "boiler_max": 60.0,
            "boiler_curve_2_coolant": 55.0,
            "boiler_change_interval": 15.0,
            "room_ok_margin": 0.5,
            "corridor_hysteresis": 0.4,
            "trv_deadband": 0.3,
            "trv_offset_interval": 20.0,
        }
    )
    settings = build_settings(values)
    assert settings.season_hysteresis == 1.0
    assert settings.season_min_hold == timedelta(hours=2)
    assert (settings.boiler_min, settings.boiler_max) == (45.0, 60.0)
    assert settings.boiler_curve[1] == (-10.0, 55.0)
    assert settings.boiler_change_interval == timedelta(minutes=15)
    assert settings.room_ok_margin == 0.5
    assert settings.corridor_hysteresis == 0.4
    assert settings.trv_deadband == 0.3
    assert settings.trv_offset_interval == timedelta(minutes=20)
