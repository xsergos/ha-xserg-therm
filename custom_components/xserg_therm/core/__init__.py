from __future__ import annotations

from dataclasses import replace

from .ac import evaluate_ac
from .boiler import curve_setpoint, evaluate_boiler
from .limits import clamp, snap
from .models import (
    AcDecision,
    AcInput,
    AcMode,
    AwayBoiler,
    BoilerDecision,
    Config,
    ControllerState,
    CorridorConfig,
    CorridorInput,
    DateWindow,
    Decision,
    Event,
    EventKind,
    Override,
    Preset,
    Reason,
    Regulation,
    RoomConfig,
    RoomDecision,
    RoomInput,
    Season,
    SeasonMode,
    Settings,
    Snapshot,
    StepTiming,
    TargetSource,
    TrvTarget,
)
from .rooms import (
    effective_temperature,
    evaluate_corridor_boost,
    evaluate_rooms,
    trv_setpoint,
)
from .season import evaluate_season
from .trend import slope, update_history

__all__ = [
    "AcDecision",
    "AcInput",
    "AcMode",
    "AwayBoiler",
    "BoilerDecision",
    "Config",
    "ControllerState",
    "CorridorConfig",
    "CorridorInput",
    "DateWindow",
    "Decision",
    "Event",
    "EventKind",
    "Override",
    "Preset",
    "Reason",
    "Regulation",
    "RoomConfig",
    "RoomDecision",
    "RoomInput",
    "Season",
    "SeasonMode",
    "Settings",
    "Snapshot",
    "StepTiming",
    "TargetSource",
    "TrvTarget",
    "clamp",
    "curve_setpoint",
    "decide",
    "effective_temperature",
    "snap",
    "trv_setpoint",
]


def decide(config: Config, snapshot: Snapshot, state: ControllerState) -> Decision:
    settings = config.settings
    now = snapshot.now
    events: list[Event] = []

    season, season_reason = evaluate_season(settings, now, snapshot.outdoor_avg, state)
    season_since = state.season_since
    if season is not state.season:
        season_since = now
        if state.season is not None:
            events.append(
                Event(
                    EventKind.SEASON_CHANGED,
                    {"from": state.season, "to": season, "reason": season_reason},
                )
            )

    corridor_boost = evaluate_corridor_boost(
        settings,
        config.corridor,
        snapshot.corridor,
        season,
        snapshot.away,
        state.corridor_boost,
    )
    if corridor_boost != state.corridor_boost:
        kind = (
            EventKind.CORRIDOR_BOOST_STARTED
            if corridor_boost
            else EventKind.CORRIDOR_BOOST_ENDED
        )
        events.append(Event(kind, {}))

    rooms, overrides, trv_targets, room_events = evaluate_rooms(
        settings,
        config.rooms,
        snapshot.rooms,
        season,
        snapshot.away,
        corridor_boost,
        state.overrides,
        state.trv_targets,
        now,
    )
    events.extend(room_events)
    temperatures = {room_id: room.temperature for room_id, room in rooms.items()}
    history = update_history(
        state.room_history, temperatures, now, settings.trend_window
    )
    trends = {
        room_id: slope(history[room_id], settings.trend_window) for room_id in rooms
    }
    rooms = {
        room_id: replace(room, trend=trends[room_id]) for room_id, room in rooms.items()
    }

    boiler = evaluate_boiler(
        settings,
        season,
        snapshot.outdoor,
        snapshot.gas_alarm,
        rooms,
        temperatures,
        now,
        state.boiler_base,
        state.boiler_setpoint,
        state.boiler_setpoint_since,
        state.boiler_boost,
        state.lag_since,
        state.ok_since,
        snapshot.force_boiler_step,
        trends,
        snapshot.away,
    )
    events.extend(boiler.events)

    ac_decision: AcDecision | None = None
    ac_mode, ac_since, ac_override = state.ac_mode, state.ac_since, state.ac_override
    if snapshot.ac is not None and snapshot.ac.room_id in rooms:
        ac = evaluate_ac(
            settings,
            snapshot.ac,
            rooms[snapshot.ac.room_id],
            temperatures.get(snapshot.ac.room_id),
            season,
            snapshot.outdoor,
            snapshot.away,
            boiler.decision.heating,
            now,
            state.ac_mode,
            state.ac_since,
            state.ac_override,
        )
        ac_decision = ac.decision
        ac_mode, ac_since, ac_override = ac.mode, ac.since, ac.override
        events.extend(ac.events)

    new_state = replace(
        state,
        season=season,
        season_since=season_since,
        overrides=overrides,
        ac_override=ac_override,
        corridor_boost=corridor_boost,
        ac_mode=ac_mode,
        ac_since=ac_since,
        boiler_base=boiler.base,
        boiler_setpoint=boiler.setpoint,
        boiler_setpoint_since=boiler.setpoint_since,
        boiler_boost=boiler.boost,
        lag_since=boiler.lag_since,
        ok_since=boiler.ok_since,
        trv_targets=trv_targets,
        room_history=history,
    )
    heat_demand = corridor_boost or any(room.lagging for room in rooms.values())
    return Decision(
        season=season,
        season_reason=season_reason,
        rooms=rooms,
        ac=ac_decision,
        boiler=boiler.decision,
        corridor_boost=corridor_boost,
        heat_demand=heat_demand,
        events=tuple(events),
        state=new_state,
    )
