from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from xserg_therm_core import (
    AcInput,
    AcMode,
    AwayBoiler,
    Config,
    ControllerState,
    CorridorConfig,
    CorridorInput,
    DateWindow,
    EventKind,
    Override,
    Preset,
    Reason,
    Regulation,
    RoomConfig,
    RoomInput,
    Season,
    SeasonMode,
    Settings,
    Snapshot,
    StepTiming,
    TargetSource,
    TrvTarget,
    curve_setpoint,
    decide,
    effective_temperature,
    snap,
    trv_setpoint,
)

WINTER_DAY = datetime(2026, 12, 1, 19, 40, tzinfo=UTC)
AUTUMN_DAY = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
SUMMER_DAY = datetime(2026, 7, 10, 15, 0, tzinfo=UTC)

HEAT = {Preset.COMFORT: 22.0, Preset.ECO: 20.0, Preset.SLEEP: 19.0, Preset.AWAY: 16.0}
COOL = {Preset.COMFORT: 24.0, Preset.ECO: 26.0, Preset.SLEEP: 25.0}

CONFIG = Config(
    settings=Settings(step_timing=StepTiming.FIXED),
    rooms={
        "living": RoomConfig("living", HEAT, COOL, corridor_neighbor=True),
        "kitchen": RoomConfig(
            "kitchen",
            {
                Preset.COMFORT: 22.0,
                Preset.ECO: 19.0,
                Preset.SLEEP: 18.0,
                Preset.AWAY: 16.0,
            },
        ),
        "bath": RoomConfig(
            "bath",
            {
                Preset.COMFORT: 24.0,
                Preset.ECO: 21.0,
                Preset.SLEEP: 22.0,
                Preset.AWAY: 17.0,
            },
            corridor_neighbor=True,
        ),
    },
    corridor=CorridorConfig(min_comfort=20.0, min_sleep=18.0),
    ac_room="living",
)


def with_settings(**changes) -> Config:
    return replace(CONFIG, settings=replace(CONFIG.settings, **changes))


def snapshot(
    now: datetime = WINTER_DAY,
    outdoor: float | None = -8.4,
    outdoor_avg: float | None = -6.1,
    away: bool = False,
    gas: bool = False,
    temps: dict[str, float | None] | None = None,
    presets: dict[str, Preset | None] | None = None,
    manual: dict[str, float] | None = None,
    corridor: tuple[float | None, Preset | None] | None = (21.0, Preset.COMFORT),
    ac: AcInput | None = None,
) -> Snapshot:
    temps = {"living": 21.6, "kitchen": 22.3, "bath": 23.8, **(temps or {})}
    presets = {
        "living": Preset.COMFORT,
        "kitchen": Preset.ECO,
        "bath": Preset.COMFORT,
        **(presets or {}),
    }
    manual = manual or {}
    return Snapshot(
        now=now,
        outdoor=outdoor,
        outdoor_avg=outdoor_avg,
        away=away,
        gas_alarm=gas,
        rooms=tuple(
            RoomInput(room_id, temps[room_id], presets[room_id], manual.get(room_id))
            for room_id in ("living", "kitchen", "bath")
        ),
        corridor=None if corridor is None else CorridorInput(*corridor),
        ac=ac or AcInput("living", AcMode.OFF),
    )


def winter_state(**changes) -> ControllerState:
    return replace(
        ControllerState(
            season=Season.WINTER,
            season_since=WINTER_DAY - timedelta(days=30),
            boiler_base=50,
            boiler_setpoint=50,
            boiler_setpoint_since=WINTER_DAY - timedelta(days=1),
        ),
        **changes,
    )


class TestSeason:
    @pytest.mark.parametrize(
        ("mode", "expected"),
        [
            (SeasonMode.WINTER, Season.WINTER),
            (SeasonMode.SHOULDER, Season.SHOULDER),
            (SeasonMode.SUMMER, Season.SUMMER),
            (SeasonMode.OFF, Season.NEUTRAL),
        ],
    )
    def test_manual_mode(self, mode, expected):
        decision = decide(
            with_settings(season_mode=mode), snapshot(outdoor_avg=30), ControllerState()
        )
        assert decision.season is expected
        assert decision.season_reason is Reason.MANUAL_SEASON

    @pytest.mark.parametrize(
        ("now", "avg", "expected", "reason"),
        [
            (WINTER_DAY, -6.1, Season.WINTER, Reason.BELOW_WINTER),
            (AUTUMN_DAY, 7.0, Season.SHOULDER, Reason.SHOULDER_WINDOW),
            (AUTUMN_DAY, 4.0, Season.WINTER, Reason.BELOW_WINTER),
            (SUMMER_DAY, 20.0, Season.SUMMER, Reason.ABOVE_SUMMER),
            (SUMMER_DAY, 11.0, Season.NEUTRAL, Reason.BETWEEN),
            (
                datetime(2026, 5, 15, 23, 0, tzinfo=UTC),
                9.0,
                Season.SHOULDER,
                Reason.SHOULDER_WINDOW,
            ),
            (
                datetime(2026, 5, 16, 1, 0, tzinfo=UTC),
                9.0,
                Season.NEUTRAL,
                Reason.BETWEEN,
            ),
        ],
    )
    def test_auto_from_scratch(self, now, avg, expected, reason):
        decision = decide(
            CONFIG, snapshot(now=now, outdoor=avg, outdoor_avg=avg), ControllerState()
        )
        assert (decision.season, decision.season_reason) == (expected, reason)

    def test_shoulder_requires_ac_heating_allowed(self):
        for config in (
            with_settings(ac_heat_enabled=False),
            with_settings(ac_ban=True),
        ):
            decision = decide(
                config,
                snapshot(now=AUTUMN_DAY, outdoor=10, outdoor_avg=7.0),
                ControllerState(),
            )
            assert decision.season is Season.WINTER

    def test_hysteresis_keeps_current_season(self):
        stays_winter = decide(CONFIG, snapshot(outdoor_avg=8.2), winter_state())
        assert stays_winter.season is Season.WINTER
        neutral = ControllerState(
            season=Season.NEUTRAL, season_since=WINTER_DAY - timedelta(days=1)
        )
        stays_neutral = decide(CONFIG, snapshot(outdoor_avg=7.8), neutral)
        assert stays_neutral.season is Season.NEUTRAL

    def test_hold_delays_change(self):
        recent = winter_state(season_since=WINTER_DAY - timedelta(hours=1))
        held = decide(CONFIG, snapshot(outdoor_avg=11), recent)
        assert (held.season, held.season_reason) == (Season.WINTER, Reason.SEASON_HOLD)
        old = winter_state(season_since=WINTER_DAY - timedelta(hours=13))
        changed = decide(CONFIG, snapshot(outdoor_avg=11), old)
        assert changed.season is Season.NEUTRAL
        assert changed.state.season_since == WINTER_DAY
        assert [e.kind for e in changed.events] == [EventKind.SEASON_CHANGED]

    def test_disabling_ac_heating_leaves_shoulder_at_once(self):
        state = ControllerState(
            season=Season.SHOULDER, season_since=AUTUMN_DAY - timedelta(minutes=5)
        )
        decision = decide(
            with_settings(ac_heat_enabled=False),
            snapshot(now=AUTUMN_DAY, outdoor=6, outdoor_avg=6.0),
            state,
        )
        assert decision.season is Season.WINTER

    def test_missing_outdoor_keeps_season(self):
        summer = ControllerState(season=Season.SUMMER, season_since=SUMMER_DAY)
        assert (
            decide(CONFIG, snapshot(outdoor=None, outdoor_avg=None), summer).season
            is Season.SUMMER
        )
        first = decide(
            CONFIG, snapshot(outdoor=None, outdoor_avg=None), ControllerState()
        )
        assert (first.season, first.season_reason) == (
            Season.WINTER,
            Reason.NO_OUTDOOR_DATA,
        )

    def test_date_window_wraps_new_year(self):
        window = DateWindow((12, 20), (1, 10))
        assert window.contains(date(2026, 12, 31))
        assert window.contains(date(2027, 1, 5))
        assert not window.contains(date(2027, 2, 1))


class TestRooms:
    def test_targets_follow_schedule_and_eco_outside_blocks(self):
        decision = decide(CONFIG, snapshot(presets={"kitchen": None}), winter_state())
        assert decision.rooms["living"].heat_target == 22.0
        assert decision.rooms["kitchen"].preset is Preset.ECO
        assert decision.rooms["kitchen"].heat_target == 19.0
        assert decision.rooms["bath"].source is TargetSource.SCHEDULE

    def test_away_uses_away_preset(self):
        decision = decide(CONFIG, snapshot(away=True), winter_state())
        assert {r.heat_target for r in decision.rooms.values()} == {16.0, 17.0}
        assert all(r.source is TargetSource.AWAY for r in decision.rooms.values())

    def test_summer_turns_heads_off_and_cools_living_only(self):
        decision = decide(
            CONFIG,
            snapshot(now=SUMMER_DAY, outdoor=28, outdoor_avg=22),
            ControllerState(),
        )
        living, kitchen = decision.rooms["living"], decision.rooms["kitchen"]
        assert living.heat_target is None
        assert living.cool_target == 24.0
        assert kitchen.heat_target is None
        assert kitchen.cool_target is None
        assert kitchen.source is TargetSource.OFF

    def test_manual_override_lasts_until_next_period(self):
        first = decide(CONFIG, snapshot(manual={"kitchen": 21.0}), winter_state())
        assert first.rooms["kitchen"].heat_target == 21.0
        assert first.rooms["kitchen"].source is TargetSource.OVERRIDE
        assert [e.kind for e in first.events] == [EventKind.OVERRIDE_STARTED]

        same_period = decide(CONFIG, snapshot(), first.state)
        assert same_period.rooms["kitchen"].heat_target == 21.0

        next_period = decide(
            CONFIG, snapshot(presets={"kitchen": Preset.SLEEP}), same_period.state
        )
        assert next_period.rooms["kitchen"].heat_target == 18.0
        assert "kitchen" not in next_period.state.overrides
        assert [e.kind for e in next_period.events] == [EventKind.OVERRIDE_ENDED]

    def test_manual_change_to_schedule_target_is_not_override(self):
        decision = decide(CONFIG, snapshot(manual={"living": 22.0}), winter_state())
        assert decision.rooms["living"].source is TargetSource.SCHEDULE
        assert decision.state.overrides == {}
        assert decision.events == ()

    def test_manual_change_back_to_schedule_ends_override(self):
        first = decide(CONFIG, snapshot(manual={"living": 24.0}), winter_state())
        back = decide(CONFIG, snapshot(manual={"living": 22.0}), first.state)
        assert back.rooms["living"].source is TargetSource.SCHEDULE
        assert back.rooms["living"].heat_target == 22.0
        assert back.state.overrides == {}
        assert [e.kind for e in back.events] == [EventKind.OVERRIDE_ENDED]

    def test_manual_change_to_raised_target_is_not_override(self):
        decision = decide(
            CONFIG,
            snapshot(corridor=(19.4, Preset.COMFORT), manual={"living": 23.0}),
            winter_state(),
        )
        assert decision.rooms["living"].source is TargetSource.SCHEDULE
        assert decision.rooms["living"].corridor_raise == 1.0

    def test_override_ends_when_leaving_home(self):
        first = decide(CONFIG, snapshot(manual={"living": 25.0}), winter_state())
        away = decide(CONFIG, snapshot(away=True), first.state)
        assert away.rooms["living"].heat_target == 16.0
        assert away.state.overrides == {}

    def test_manual_change_ignored_outside_heating(self):
        decision = decide(
            CONFIG,
            snapshot(
                now=SUMMER_DAY, outdoor=28, outdoor_avg=22, manual={"kitchen": 21.0}
            ),
            ControllerState(),
        )
        assert decision.state.overrides == {}


class TestCorridor:
    def test_cold_corridor_raises_neighbours(self):
        decision = decide(
            CONFIG, snapshot(corridor=(19.4, Preset.COMFORT)), winter_state()
        )
        assert decision.corridor_boost
        assert decision.heat_demand
        assert decision.rooms["living"].heat_target == 23.0
        assert decision.rooms["living"].corridor_raise == 1.0
        assert decision.rooms["bath"].heat_target == 25.0
        assert decision.rooms["kitchen"].heat_target == 19.0
        assert [e.kind for e in decision.events] == [EventKind.CORRIDOR_BOOST_STARTED]

    def test_raise_is_capped(self):
        decision = decide(
            with_settings(corridor_cap=24.5),
            snapshot(corridor=(19.0, Preset.COMFORT)),
            winter_state(),
        )
        assert decision.rooms["bath"].heat_target == 24.5
        assert decision.rooms["bath"].corridor_raise == 0.5

    def test_override_is_not_raised(self):
        decision = decide(
            CONFIG,
            snapshot(corridor=(19.0, Preset.COMFORT), manual={"living": 21.0}),
            winter_state(),
        )
        assert decision.rooms["living"].heat_target == 21.0

    def test_night_minimum_and_hysteresis(self):
        assert not decide(
            CONFIG, snapshot(corridor=(18.5, Preset.SLEEP)), winter_state()
        ).corridor_boost
        active = winter_state(corridor_boost=True)
        assert decide(
            CONFIG, snapshot(corridor=(20.2, Preset.COMFORT)), active
        ).corridor_boost
        ended = decide(CONFIG, snapshot(corridor=(20.3, Preset.COMFORT)), active)
        assert not ended.corridor_boost
        assert [e.kind for e in ended.events] == [EventKind.CORRIDOR_BOOST_ENDED]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"away": True},
            {"now": SUMMER_DAY, "outdoor": 25, "outdoor_avg": 20},
            {"corridor": (None, Preset.COMFORT)},
            {"corridor": None},
        ],
    )
    def test_no_boost(self, kwargs):
        params = {"corridor": (15.0, Preset.COMFORT), **kwargs}
        assert not decide(CONFIG, snapshot(**params), ControllerState()).corridor_boost


class TestBoiler:
    @pytest.mark.parametrize(
        ("outdoor", "expected"),
        [
            (5.0, 40),
            (0.1, 40),
            (0.0, 50),
            (-8.4, 50),
            (-10.0, 60),
            (-19.9, 60),
            (-25.0, 70),
        ],
    )
    def test_weather_curve(self, outdoor, expected):
        assert curve_setpoint(CONFIG.settings, outdoor) == expected

    def test_winter_always_heats_even_away(self):
        decision = decide(CONFIG, snapshot(away=True, outdoor=3), winter_state())
        assert decision.boiler.heating
        assert decision.boiler.setpoint == 40

    @pytest.mark.parametrize(
        ("kwargs", "config", "reason"),
        [
            ({"gas": True}, CONFIG, Reason.GAS_ALARM),
            ({}, with_settings(boiler_ban=True), Reason.BOILER_BAN),
            (
                {"now": AUTUMN_DAY, "outdoor": 9, "outdoor_avg": 7},
                CONFIG,
                Reason.NOT_WINTER,
            ),
        ],
    )
    def test_boiler_off(self, kwargs, config, reason):
        decision = decide(config, snapshot(**kwargs), ControllerState())
        assert not decision.boiler.heating
        assert decision.boiler.reason is reason

    def test_gas_overrides_manual_winter(self):
        decision = decide(
            with_settings(season_mode=SeasonMode.WINTER),
            snapshot(gas=True),
            winter_state(),
        )
        assert not decision.boiler.heating

    def test_step_up_after_lag_and_back_down(self):
        cold = {"bath": 22.5}
        state = winter_state(
            boiler_base=50,
            boiler_setpoint=50,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=5),
        )
        start = decide(CONFIG, snapshot(temps=cold), state)
        assert start.boiler.setpoint == 50
        assert start.state.lag_since == WINTER_DAY

        before = decide(
            CONFIG,
            snapshot(now=WINTER_DAY + timedelta(minutes=59), temps=cold),
            start.state,
        )
        assert before.boiler.setpoint == 50

        raised = decide(
            CONFIG,
            snapshot(now=WINTER_DAY + timedelta(minutes=60), temps=cold),
            before.state,
        )
        assert raised.boiler.setpoint == 60
        assert raised.boiler.reason is Reason.WEATHER_CURVE_BOOST
        assert [e.kind for e in raised.events] == [EventKind.BOILER_SETPOINT_CHANGED]

        warm = {"living": 22.0, "kitchen": 22.0, "bath": 24.0}
        ok_start = WINTER_DAY + timedelta(hours=2)
        settled = decide(CONFIG, snapshot(now=ok_start, temps=warm), raised.state)
        assert settled.boiler.setpoint == 60
        lowered = decide(
            CONFIG,
            snapshot(now=ok_start + timedelta(minutes=60), temps=warm),
            settled.state,
        )
        assert lowered.boiler.setpoint == 50
        assert lowered.state.boiler_boost == 0

    def test_boost_capped_at_max(self):
        state = winter_state(
            boiler_base=70,
            boiler_setpoint=70,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=5),
            lag_since=WINTER_DAY - timedelta(hours=2),
        )
        decision = decide(CONFIG, snapshot(outdoor=-25, temps={"bath": 20.0}), state)
        assert decision.boiler.setpoint == 70
        assert decision.state.boiler_boost == 0

    def test_rate_limit(self):
        state = winter_state(
            boiler_base=50,
            boiler_setpoint=50,
            boiler_setpoint_since=WINTER_DAY - timedelta(minutes=10),
        )
        held = decide(CONFIG, snapshot(outdoor=-12), state)
        assert (held.boiler.setpoint, held.boiler.reason) == (50, Reason.RATE_LIMIT)
        later = decide(
            CONFIG,
            snapshot(now=WINTER_DAY + timedelta(minutes=25), outdoor=-12),
            held.state,
        )
        assert later.boiler.setpoint == 60

    def test_unknown_outdoor_keeps_last_step(self):
        state = winter_state(
            boiler_base=60,
            boiler_setpoint=60,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=1),
        )
        assert decide(CONFIG, snapshot(outdoor=None), state).boiler.setpoint == 60
        fresh = decide(
            CONFIG, snapshot(outdoor=None, outdoor_avg=None), ControllerState()
        )
        assert fresh.boiler.setpoint == 50

    def test_boiler_regulation_steps_down_to_off_and_back(self):
        config = with_settings(regulation=Regulation.BOILER)
        warm = {"living": 22.6, "kitchen": 19.6, "bath": 24.6}
        state = winter_state(boiler_setpoint_since=WINTER_DAY - timedelta(hours=5))
        start = decide(config, snapshot(temps=warm), state)
        assert (start.boiler.setpoint, start.state.ok_since) == (50, WINTER_DAY)

        cut = decide(
            config,
            snapshot(now=WINTER_DAY + timedelta(minutes=60), temps=warm),
            start.state,
        )
        assert (cut.boiler.setpoint, cut.boiler.reason) == (
            40,
            Reason.WEATHER_CURVE_CUT,
        )

        off_at = WINTER_DAY + timedelta(minutes=120)
        off = decide(config, snapshot(now=off_at, temps=warm), cut.state)
        assert not off.boiler.heating
        assert off.boiler.reason is Reason.ROOMS_WARM
        assert off.state.boiler_setpoint is None

        cold = {"living": 21.9}
        held = decide(
            config,
            snapshot(now=off_at + timedelta(minutes=5), temps=cold),
            off.state,
        )
        assert not held.boiler.heating
        assert held.boiler.reason is Reason.RATE_LIMIT

        back = decide(
            config,
            snapshot(now=off_at + timedelta(minutes=30), temps=cold),
            held.state,
        )
        assert back.boiler.heating
        assert back.boiler.setpoint == 40

    def test_boiler_regulation_holds_inside_band(self):
        config = with_settings(regulation=Regulation.BOILER)
        band = {"living": 22.2, "kitchen": 19.0, "bath": 24.0}
        state = winter_state(boiler_setpoint_since=WINTER_DAY - timedelta(hours=5))
        first = decide(config, snapshot(temps=band), state)
        later = decide(
            config,
            snapshot(now=WINTER_DAY + timedelta(hours=3), temps=band),
            first.state,
        )
        assert later.boiler.setpoint == 50
        assert later.state.boiler_boost == 0

    def test_next_step_forecast_and_force(self):
        cold = {"bath": 22.5}
        state = winter_state(boiler_setpoint_since=WINTER_DAY - timedelta(hours=5))
        start = decide(CONFIG, snapshot(temps=cold), state)
        assert start.boiler.next_at == WINTER_DAY + timedelta(minutes=60)
        assert (start.boiler.next_heating, start.boiler.next_setpoint) == (True, 60)

        pressed = WINTER_DAY + timedelta(minutes=5)
        forced = decide(
            CONFIG,
            replace(snapshot(now=pressed, temps=cold), force_boiler_step=True),
            start.state,
        )
        assert forced.boiler.setpoint == 60
        assert [e.kind for e in forced.events] == [EventKind.BOILER_SETPOINT_CHANGED]
        assert forced.boiler.next_at == pressed + timedelta(minutes=60)
        assert forced.boiler.next_setpoint == 70

        band = {"living": 22.0, "kitchen": 20.0, "bath": 23.9}
        idle = decide(CONFIG, snapshot(now=pressed, temps=band), state)
        assert idle.boiler.next_at is None
        same = decide(
            CONFIG,
            replace(snapshot(now=pressed, temps=band), force_boiler_step=True),
            state,
        )
        assert same.boiler.setpoint == 50

    def test_rate_limited_step_forecast_and_force(self):
        state = winter_state(boiler_setpoint_since=WINTER_DAY - timedelta(minutes=10))
        held = decide(CONFIG, snapshot(outdoor=-12), state)
        assert held.boiler.next_at == WINTER_DAY + timedelta(minutes=20)
        assert held.boiler.next_setpoint == 60
        forced = decide(
            CONFIG, replace(snapshot(outdoor=-12), force_boiler_step=True), state
        )
        assert (forced.boiler.setpoint, forced.boiler.reason) == (
            60,
            Reason.WEATHER_CURVE,
        )

    def test_boiler_regulation_forecasts_off(self):
        config = with_settings(regulation=Regulation.BOILER)
        warm = {"living": 22.6, "kitchen": 19.6, "bath": 24.6}
        state = winter_state(
            boiler_setpoint=40,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=5),
            boiler_boost=-1,
            ok_since=WINTER_DAY - timedelta(minutes=10),
        )
        decision = decide(config, snapshot(temps=warm), state)
        assert decision.boiler.next_at == WINTER_DAY + timedelta(minutes=50)
        assert decision.boiler.next_heating is False
        assert decision.boiler.next_setpoint is None

    def test_trv_regulation_drops_negative_boost(self):
        state = winter_state(boiler_boost=-1, boiler_setpoint=40)
        decision = decide(CONFIG, snapshot(), state)
        assert decision.boiler.setpoint == 50
        assert decision.state.boiler_boost == 0


SHOULDER_STATE = ControllerState(
    season=Season.SHOULDER, season_since=AUTUMN_DAY - timedelta(days=3)
)


def shoulder(**kwargs) -> Snapshot:
    return snapshot(**{"now": AUTUMN_DAY, "outdoor": 6.0, "outdoor_avg": 7.0, **kwargs})


class TestAc:
    def test_winter_blocks_and_reverts_manual_start(self):
        decision = decide(
            CONFIG,
            snapshot(ac=AcInput("living", AcMode.COOL, manual_mode=AcMode.COOL)),
            winter_state(),
        )
        assert decision.ac.mode is AcMode.OFF
        assert decision.ac.reason is Reason.AC_SEASON
        assert [e.kind for e in decision.events] == [EventKind.AC_BLOCKED]

    @pytest.mark.parametrize(
        ("config", "kwargs", "reason"),
        [
            (with_settings(ac_ban=True), {}, Reason.AC_BAN),
            (CONFIG, {"outdoor": -1.0}, Reason.AC_OUTDOOR_COLD),
            (CONFIG, {"outdoor": None}, Reason.AC_NO_OUTDOOR),
            (CONFIG, {"temps": {"living": None}}, Reason.AC_NO_ROOM_TEMP),
        ],
    )
    def test_shoulder_blocks(self, config, kwargs, reason):
        decision = decide(config, shoulder(**kwargs), SHOULDER_STATE)
        assert decision.ac.mode is AcMode.OFF
        assert decision.ac.reason is reason

    def test_shoulder_heats_living_with_hysteresis(self):
        cold = decide(CONFIG, shoulder(temps={"living": 21.4}), SHOULDER_STATE)
        assert (cold.ac.mode, cold.ac.target) == (AcMode.HEAT, 22.0)
        assert not cold.boiler.heating

        later = AUTUMN_DAY + timedelta(minutes=30)
        running = decide(
            CONFIG, shoulder(now=later, temps={"living": 22.3}), cold.state
        )
        assert running.ac.mode is AcMode.HEAT
        reached = decide(
            CONFIG, shoulder(now=later, temps={"living": 22.5}), running.state
        )
        assert (reached.ac.mode, reached.ac.reason) == (AcMode.OFF, Reason.AC_REACHED)

        idle = decide(
            CONFIG, shoulder(now=later, temps={"living": 21.7}), reached.state
        )
        assert idle.ac.mode is AcMode.OFF

    def test_minimum_run_and_rest(self):
        on = decide(CONFIG, shoulder(temps={"living": 20.0}), SHOULDER_STATE)
        early = decide(
            CONFIG,
            shoulder(now=AUTUMN_DAY + timedelta(minutes=5), temps={"living": 23.0}),
            on.state,
        )
        assert (early.ac.mode, early.ac.reason) == (AcMode.HEAT, Reason.AC_HOLD)
        off = decide(
            CONFIG,
            shoulder(now=AUTUMN_DAY + timedelta(minutes=11), temps={"living": 23.0}),
            early.state,
        )
        assert off.ac.mode is AcMode.OFF
        rest = decide(
            CONFIG,
            shoulder(now=AUTUMN_DAY + timedelta(minutes=13), temps={"living": 20.0}),
            off.state,
        )
        assert (rest.ac.mode, rest.ac.reason) == (AcMode.OFF, Reason.AC_HOLD)

    def test_block_ignores_minimum_run(self):
        on = decide(CONFIG, shoulder(temps={"living": 20.0}), SHOULDER_STATE)
        blocked = decide(
            with_settings(ac_ban=True),
            shoulder(now=AUTUMN_DAY + timedelta(minutes=1), temps={"living": 20.0}),
            on.state,
        )
        assert blocked.ac.mode is AcMode.OFF

    def test_summer_cooling_and_away(self):
        summer_state = ControllerState(
            season=Season.SUMMER, season_since=SUMMER_DAY - timedelta(days=5)
        )
        hot = decide(
            CONFIG,
            snapshot(
                now=SUMMER_DAY, outdoor=29, outdoor_avg=22, temps={"living": 25.0}
            ),
            summer_state,
        )
        assert (hot.ac.mode, hot.ac.target) == (AcMode.COOL, 24.0)
        away = decide(
            CONFIG,
            snapshot(
                now=SUMMER_DAY,
                outdoor=29,
                outdoor_avg=22,
                temps={"living": 27.0},
                away=True,
            ),
            summer_state,
        )
        assert (away.ac.mode, away.ac.reason) == (AcMode.OFF, Reason.AC_AWAY)
        cool_evening = decide(
            CONFIG,
            snapshot(
                now=SUMMER_DAY, outdoor=13, outdoor_avg=22, temps={"living": 27.0}
            ),
            summer_state,
        )
        assert cool_evening.ac.reason is Reason.AC_OUTDOOR_COLD

    def test_manual_change_when_allowed_holds_until_next_period(self):
        manual = AcInput(
            "living", AcMode.HEAT, manual_mode=AcMode.HEAT, manual_target=25.0
        )
        first = decide(
            CONFIG, shoulder(temps={"living": 24.0}, ac=manual), SHOULDER_STATE
        )
        assert (first.ac.mode, first.ac.target, first.ac.reason) == (
            AcMode.HEAT,
            25.0,
            Reason.AC_OVERRIDE,
        )
        kept = decide(CONFIG, shoulder(temps={"living": 24.9}), first.state)
        assert kept.ac.reason is Reason.AC_OVERRIDE
        next_period = decide(
            CONFIG,
            shoulder(temps={"living": 24.9}, presets={"living": Preset.SLEEP}),
            kept.state,
        )
        assert next_period.ac.reason is not Reason.AC_OVERRIDE
        assert next_period.state.ac_override is None


def test_full_winter_evening():
    decision = decide(
        CONFIG,
        snapshot(manual={"kitchen": 21.0}, corridor=(19.4, Preset.COMFORT)),
        winter_state(
            boiler_base=50,
            boiler_setpoint=50,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=3),
        ),
    )
    assert decision.season is Season.WINTER
    assert decision.rooms["living"].heat_target == 23.0
    assert decision.rooms["kitchen"].heat_target == 21.0
    assert decision.rooms["bath"].heat_target == 25.0
    assert decision.boiler.heating
    assert decision.boiler.setpoint == 50
    assert decision.ac.mode is AcMode.OFF
    assert decision.ac.reason is Reason.AC_SEASON
    assert decision.state.overrides["kitchen"] == Override(21.0, Preset.ECO, False)
    assert {e.kind for e in decision.events} == {
        EventKind.CORRIDOR_BOOST_STARTED,
        EventKind.OVERRIDE_STARTED,
    }


def weighted(**weights: float) -> Config:
    return replace(
        CONFIG,
        rooms={
            room_id: replace(room, trv_weight=weights.get(room_id, 0.0))
            for room_id, room in CONFIG.rooms.items()
        },
    )


def with_trv(
    snap: Snapshot,
    trv: dict[str, float | None],
    manual_trv: dict[str, float] | None = None,
) -> Snapshot:
    manual_trv = manual_trv or {}
    return replace(
        snap,
        rooms=tuple(
            replace(
                room,
                trv_temperature=trv.get(room.room_id),
                manual_trv_target=manual_trv.get(room.room_id),
                trv_min=5.0,
                trv_max=30.0,
                trv_step=0.5,
            )
            for room in snap.rooms
        ),
    )


HALF = RoomConfig("living", HEAT, trv_weight=0.5)
LIMITS = (5.0, 30.0, 0.5)


class TestTrvWeight:
    @pytest.mark.parametrize(
        ("room", "trv", "weight", "expected"),
        [
            (21.0, 19.0, 0.5, 20.0),
            (21.0, 19.0, 0.25, 20.5),
            (None, 19.0, 0.5, 19.0),
            (21.0, None, 0.5, 21.0),
            (21.0, 19.0, 0.0, 21.0),
            (None, 19.0, 0.0, None),
            (21.0, 19.0, 1.0, 19.0),
        ],
    )
    def test_effective_temperature(self, room, trv, weight, expected):
        assert effective_temperature(room, trv, weight) == pytest.approx(expected)

    def test_weight_zero_unchanged(self):
        decision = decide(
            CONFIG, with_trv(snapshot(), {"living": 18.0}), winter_state()
        )
        living = decision.rooms["living"]
        assert living.temperature == 21.6
        assert living.trv_target == living.heat_target == 22.0
        assert decision.state.trv_targets == {}

    def test_offset_target(self):
        decision = decide(
            weighted(living=0.5),
            with_trv(snapshot(), {"living": 20.0}),
            winter_state(),
        )
        living = decision.rooms["living"]
        assert living.temperature == pytest.approx(20.8)
        assert living.heat_target == 22.0
        assert living.trv_target == 21.0
        assert decision.state.trv_targets["living"] == TrvTarget(21.0, 22.0, WINTER_DAY)

    def test_offset_rounds_half_up(self):
        decision = decide(
            weighted(living=0.5),
            with_trv(snapshot(), {"living": 20.2}),
            winter_state(),
        )
        assert decision.rooms["living"].trv_target == 21.5

    def test_missing_trv_reading_uses_room(self):
        decision = decide(
            weighted(living=0.5),
            with_trv(snapshot(), {"living": None}),
            winter_state(),
        )
        assert decision.rooms["living"].temperature == 21.6
        assert decision.rooms["living"].trv_target == 22.0

    @pytest.mark.parametrize(
        ("heat", "trv", "room", "expected"),
        [(29.5, 25.0, 20.0, 30.0), (6.0, 10.0, 20.0, 5.0)],
    )
    def test_offset_clamped(self, heat, trv, room, expected):
        target, stored = trv_setpoint(
            CONFIG.settings, HALF, heat, trv, room, None, WINTER_DAY, *LIMITS
        )
        assert target == expected
        assert stored == TrvTarget(expected, heat, WINTER_DAY)

    def test_small_change_ignored(self):
        stored = TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(hours=1))
        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, 20.6, 21.3, stored, WINTER_DAY, *LIMITS
        )
        assert target == 21.0
        assert kept is stored

    def test_drift_held_for_interval(self):
        stored = TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(minutes=5))
        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, 21.0, 21.0, stored, WINTER_DAY, *LIMITS
        )
        assert target == 21.0
        assert kept is stored

        stored = replace(stored, since=WINTER_DAY - timedelta(minutes=10))
        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, 21.0, 21.0, stored, WINTER_DAY, *LIMITS
        )
        assert target == 22.0
        assert kept == TrvTarget(22.0, 22.0, WINTER_DAY)

    def test_missing_reading_keeps_stored(self):
        stored = TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(hours=1))
        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, None, 21.6, stored, WINTER_DAY, *LIMITS
        )
        assert target == 21.0
        assert kept is stored

        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 24.0, None, 21.6, stored, WINTER_DAY, *LIMITS
        )
        assert target == 23.0
        assert kept == TrvTarget(23.0, 24.0, WINTER_DAY)

        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, None, 21.6, None, WINTER_DAY, *LIMITS
        )
        assert target == 22.0
        assert kept is None

    @pytest.mark.parametrize(("high", "expected"), [(28.0, 28.0), (None, 30.0)])
    def test_boiler_regulation_opens_trv(self, high, expected):
        settings = replace(CONFIG.settings, regulation=Regulation.BOILER)
        stored = TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(hours=1))
        for config in (HALF, CONFIG.rooms["bath"]):
            target, kept = trv_setpoint(
                settings, config, 22.0, 20.0, 21.6, stored, WINTER_DAY, 5.0, high, 0.5
            )
            assert (target, kept) == (expected, None)
        assert trv_setpoint(settings, HALF, None, 20.0, 21.6, None, WINTER_DAY) == (
            None,
            None,
        )

    def test_base_change_immediate(self):
        stored = TrvTarget(19.0, 20.0, WINTER_DAY - timedelta(minutes=1))
        target, kept = trv_setpoint(
            CONFIG.settings, HALF, 22.0, 20.0, 21.0, stored, WINTER_DAY, *LIMITS
        )
        assert target == 21.0
        assert kept == TrvTarget(21.0, 22.0, WINTER_DAY)

    def test_manual_trv_target_converted(self):
        state = winter_state(
            trv_targets={
                "living": TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(hours=1))
            }
        )
        decision = decide(
            weighted(living=0.5),
            with_trv(snapshot(), {"living": 20.0}, {"living": 22.5}),
            state,
        )
        living = decision.rooms["living"]
        assert living.heat_target == 23.5
        assert living.source is TargetSource.OVERRIDE
        assert living.trv_target == 22.5
        assert decision.state.overrides["living"].target == 23.5
        assert any(
            e.kind is EventKind.OVERRIDE_STARTED and e.data["target"] == 23.5
            for e in decision.events
        )

    def test_manual_trv_target_without_stored_offset(self):
        decision = decide(
            CONFIG,
            with_trv(snapshot(), {}, {"kitchen": 21.5}),
            winter_state(),
        )
        assert decision.rooms["kitchen"].heat_target == 21.5
        assert decision.rooms["kitchen"].trv_target == 21.5

    def test_manual_target_wins_over_trv(self):
        decision = decide(
            CONFIG,
            with_trv(snapshot(manual={"kitchen": 23.0}), {}, {"kitchen": 21.5}),
            winter_state(),
        )
        assert decision.rooms["kitchen"].heat_target == 23.0

    def test_boiler_lag_uses_effective_temperature(self):
        snap = with_trv(snapshot(), {"living": 19.6})
        plain = decide(CONFIG, snap, winter_state())
        assert not plain.rooms["living"].lagging
        assert plain.state.lag_since is None

        decision = decide(weighted(living=0.5), snap, winter_state())
        assert decision.rooms["living"].lagging
        assert decision.heat_demand
        assert decision.state.lag_since == WINTER_DAY

    def test_ac_uses_effective_temperature(self):
        snap = with_trv(shoulder(temps={"living": 22.0}), {"living": 20.0})
        plain = decide(CONFIG, snap, ControllerState())
        assert plain.season is Season.SHOULDER
        assert plain.ac.mode is AcMode.OFF

        decision = decide(weighted(living=0.5), snap, ControllerState())
        assert decision.ac.mode is AcMode.HEAT
        assert decision.ac.reason is Reason.AC_NEEDED


class TestConfigurable:
    @pytest.mark.parametrize(
        ("value", "low", "high", "step", "expected"),
        [
            (55.0, 40.0, 70.0, 10.0, 60.0),
            (54.9, 40.0, 70.0, 10.0, 50.0),
            (74.0, 40.0, 70.0, 10.0, 70.0),
            (75.0, 40.0, 75.0, 10.0, 70.0),
            (33.0, 45.0, 70.0, 10.0, 50.0),
            (21.24, None, None, None, 21.24),
            (21.24, None, 21.0, None, 21.0),
            (21.3, 5.0, 30.0, 0.5, 21.5),
        ],
    )
    def test_snap(self, value, low, high, step, expected):
        assert snap(value, low, high, step) == expected

    def test_trv_max_from_device_clamps(self):
        target, _ = trv_setpoint(
            CONFIG.settings, HALF, 29.5, 25.0, 20.0, None, WINTER_DAY, 5.0, 28.0, 0.5
        )
        assert target == 28.0

    def test_trv_deadband_setting(self):
        stored = TrvTarget(21.0, 22.0, WINTER_DAY - timedelta(hours=1))
        settings = replace(CONFIG.settings, trv_deadband=0.2)
        target, kept = trv_setpoint(
            settings, HALF, 22.0, 20.6, 21.3, stored, WINTER_DAY, *LIMITS
        )
        assert target == 21.5
        assert kept == TrvTarget(21.5, 22.0, WINTER_DAY)

    def test_curve_level_snapped_to_boiler_step(self):
        config = with_settings(boiler_curve=((0.0, 55.0), (-10.0, 60.0), (-20.0, 70.0)))
        assert curve_setpoint(config.settings, -5.0) == 60.0
        decision = decide(config, snapshot(outdoor=-5.0), ControllerState())
        assert decision.boiler.setpoint == 60.0

    @pytest.mark.parametrize(("maximum", "expected"), [(70.0, 70.0), (60.0, 60.0)])
    def test_boiler_max_caps_boost(self, maximum, expected):
        state = winter_state(
            boiler_base=60.0,
            boiler_setpoint=60.0,
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=3),
            lag_since=WINTER_DAY - timedelta(hours=2),
        )
        decision = decide(
            with_settings(boiler_max=maximum),
            snapshot(outdoor=-10.0, temps={"living": 20.0}),
            state,
        )
        assert decision.rooms["living"].lagging
        assert decision.boiler.setpoint == expected

    @pytest.mark.parametrize(
        ("hold", "expected"),
        [(timedelta(hours=12), Season.WINTER), (timedelta(hours=1), Season.SUMMER)],
    )
    def test_season_hold_setting(self, hold, expected):
        state = ControllerState(
            season=Season.WINTER, season_since=SUMMER_DAY - timedelta(hours=2)
        )
        decision = decide(
            with_settings(season_min_hold=hold),
            snapshot(now=SUMMER_DAY, outdoor=25.0, outdoor_avg=20.0),
            state,
        )
        assert decision.season is expected

    def test_coolant_minimum_setting(self):
        config = with_settings(boiler_min=50.0)
        assert curve_setpoint(config.settings, 5.0) == 50.0


def trend_history(
    end: dict[str, float], rate: dict[str, float] | None = None, minutes: int = 30
) -> dict[str, tuple[tuple[datetime, float], ...]]:
    rate = rate or {}
    return {
        room_id: tuple(
            (
                WINTER_DAY - timedelta(minutes=minutes - step),
                value - rate.get(room_id, 0.0) * (minutes - step) / 60,
            )
            for step in range(minutes)
        )
        for room_id, value in end.items()
    }


TREND = with_settings(step_timing=StepTiming.TREND)
TREND_BOILER = with_settings(step_timing=StepTiming.TREND, regulation=Regulation.BOILER)
TEMPS = {"living": 21.6, "kitchen": 22.3, "bath": 23.8}


class TestTrendTiming:
    def ready_state(self, **changes) -> ControllerState:
        return winter_state(
            boiler_setpoint_since=WINTER_DAY - timedelta(hours=5), **changes
        )

    def test_flat_lagging_room_steps_now(self):
        temps = {**TEMPS, "bath": 22.5}
        state = self.ready_state(room_history=trend_history(temps))
        decision = decide(TREND, snapshot(temps=temps), state)
        assert decision.boiler.setpoint == 60
        assert decision.boiler.reason is Reason.WEATHER_CURVE_BOOST
        assert decision.rooms["bath"].trend == pytest.approx(0.0, abs=1e-6)
        assert decision.boiler.next_at == WINTER_DAY + timedelta(minutes=30)

    def test_warming_room_waits(self):
        temps = {**TEMPS, "bath": 22.5}
        history = trend_history(temps, {"bath": 1.2})
        decision = decide(
            TREND, snapshot(temps=temps), self.ready_state(room_history=history)
        )
        assert decision.boiler.setpoint == 50
        assert decision.boiler.next_at is None
        assert decision.rooms["bath"].trend == pytest.approx(1.2, abs=0.05)

    def test_cooling_room_steps_ahead(self):
        temps = {**TEMPS, "bath": 23.4}
        history = trend_history(temps, {"bath": -0.6})
        decision = decide(
            TREND, snapshot(temps=temps), self.ready_state(room_history=history)
        )
        assert decision.boiler.setpoint == 60

    def test_forecast_time_and_force(self):
        temps = {**TEMPS, "bath": 23.6}
        state = self.ready_state(room_history=trend_history(temps, {"bath": -0.4}))
        waiting = decide(TREND, snapshot(temps=temps), state)
        assert waiting.boiler.setpoint == 50
        assert waiting.boiler.next_at == pytest.approx(
            WINTER_DAY + timedelta(minutes=30), abs=timedelta(minutes=2)
        )
        assert waiting.boiler.next_setpoint == 60
        forced = decide(
            TREND,
            replace(snapshot(temps=temps), force_boiler_step=True),
            state,
        )
        assert forced.boiler.setpoint == 60

    def test_near_flat_trend_never_crosses(self):
        temps = {**TEMPS, "bath": 23.6}
        history = trend_history(temps)
        first, *rest = history["bath"]
        history["bath"] = ((first[0], first[1] + 1e-13), *rest)
        state = self.ready_state(room_history=history)
        decision = decide(TREND, snapshot(temps=temps), state)
        assert decision.rooms["bath"].trend < 0
        assert decision.boiler.setpoint == 50
        assert decision.boiler.next_at is None

    def test_no_trend_yet_no_step(self):
        temps = {**TEMPS, "bath": 22.5}
        decision = decide(TREND, snapshot(temps=temps), self.ready_state())
        assert decision.boiler.setpoint == 50
        assert decision.boiler.next_at is None
        assert decision.rooms["bath"].trend is None
        assert len(decision.state.room_history["bath"]) == 1

    def test_pause_between_changes(self):
        temps = {**TEMPS, "bath": 22.5}
        state = winter_state(
            boiler_setpoint_since=WINTER_DAY - timedelta(minutes=10),
            room_history=trend_history(temps),
        )
        held = decide(TREND, snapshot(temps=temps), state)
        assert held.boiler.setpoint == 50
        assert held.boiler.next_at == WINTER_DAY + timedelta(minutes=20)

    def test_boiler_regulation_steps_down_unless_cooling(self):
        warm = {"living": 22.6, "kitchen": 19.6, "bath": 24.6}
        flat = decide(
            TREND_BOILER,
            snapshot(temps=warm),
            self.ready_state(room_history=trend_history(warm)),
        )
        assert (flat.boiler.setpoint, flat.boiler.reason) == (
            40,
            Reason.WEATHER_CURVE_CUT,
        )
        cooling = decide(
            TREND_BOILER,
            snapshot(temps=warm),
            self.ready_state(room_history=trend_history(warm, {"living": -0.3})),
        )
        assert cooling.boiler.setpoint == 50

    def test_history_trimmed_to_window(self):
        old = {
            "bath": ((WINTER_DAY - timedelta(hours=2), 20.0),),
            "living": (),
            "kitchen": (),
        }
        decision = decide(TREND, snapshot(), self.ready_state(room_history=old))
        assert decision.state.room_history["bath"] == ((WINTER_DAY, 23.8),)


class TestAwayBoiler:
    def test_maintain_keeps_regulating(self):
        decision = decide(CONFIG, snapshot(away=True), winter_state())
        assert decision.boiler.reason is not Reason.AWAY_OFF
        assert decision.boiler.reason is not Reason.AWAY_FIXED

    def test_off_turns_boiler_off(self):
        config = with_settings(away_boiler=AwayBoiler.OFF)
        decision = decide(config, snapshot(away=True), winter_state())
        assert decision.boiler.heating is False
        assert decision.boiler.setpoint is None
        assert decision.boiler.reason is Reason.AWAY_OFF
        assert decision.boiler.next_at is None

    @pytest.mark.parametrize(
        ("mode", "expected"),
        [
            (AwayBoiler.COOLANT_40, 40),
            (AwayBoiler.COOLANT_60, 60),
            (AwayBoiler.COOLANT_70, 70),
        ],
    )
    def test_fixed_setpoint_ignores_rate_limit(self, mode, expected):
        config = with_settings(away_boiler=mode)
        state = winter_state(boiler_setpoint_since=WINTER_DAY - timedelta(minutes=1))
        decision = decide(config, snapshot(away=True), state)
        assert decision.boiler.heating is True
        assert decision.boiler.setpoint == expected
        assert decision.boiler.reason is Reason.AWAY_FIXED
        assert decision.state.boiler_setpoint == expected

    def test_fixed_setpoint_clamped_to_maximum(self):
        config = with_settings(away_boiler=AwayBoiler.COOLANT_70, boiler_max=60.0)
        decision = decide(config, snapshot(away=True), winter_state())
        assert decision.boiler.setpoint == 60

    def test_home_ignores_away_mode(self):
        config = with_settings(away_boiler=AwayBoiler.OFF)
        decision = decide(config, snapshot(), winter_state())
        assert decision.boiler.reason is not Reason.AWAY_OFF

    def test_gas_alarm_wins(self):
        config = with_settings(away_boiler=AwayBoiler.COOLANT_60)
        decision = decide(config, snapshot(away=True, gas=True), winter_state())
        assert decision.boiler.reason is Reason.GAS_ALARM
