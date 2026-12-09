from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import async_capture_events

from custom_components.xserg_therm.const import DOMAIN, EVENT_NAME

from .common import (
    AC,
    BOILER,
    ENTRY_ID,
    WEATHER,
    call_list,
    calls_for,
    entity_id,
    get_entity,
    make_entry,
    mock_services,
    set_winter_states,
    setup_entry,
)

STORAGE_KEY = f"{DOMAIN}.{ENTRY_ID}"


@pytest.fixture
async def calls(hass: HomeAssistant) -> list[Any]:
    set_winter_states(hass)
    return await mock_services(hass)


async def test_entities_created(hass: HomeAssistant, calls: list[Any]) -> None:
    entry = make_entry()
    await setup_entry(hass, entry)

    entries = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    by_platform: dict[str, int] = {}
    for item in entries:
        by_platform[item.domain] = by_platform.get(item.domain, 0) + 1
    assert by_platform == {
        "climate": 3,
        "number": 37 + 5 * 3 + 3,
        "date": 4,
        "select": 5,
        "switch": 4,
        "sensor": 7 + 3,
        "binary_sensor": 2,
        "button": 4,
    }
    room_entities = [item for item in entries if item.config_subentry_id == "living"]
    assert len(room_entities) == 1 + 5 + 3 + 1 + 1

    season = hass.states.get(entity_id(hass, "sensor", f"{ENTRY_ID}_season"))
    assert season.state == "winter"
    assert season.attributes["reason"] == "no_outdoor_data"
    outdoor = hass.states.get(
        entity_id(hass, "sensor", f"{ENTRY_ID}_outdoor_temperature")
    )
    assert float(outdoor.state) == -8.4
    setpoint = hass.states.get(entity_id(hass, "sensor", f"{ENTRY_ID}_boiler_setpoint"))
    assert float(setpoint.state) == 50
    boiler_reason = hass.states.get(
        entity_id(hass, "sensor", f"{ENTRY_ID}_boiler_reason")
    )
    assert boiler_reason.state == "weather_curve"
    ac_reason = hass.states.get(entity_id(hass, "sensor", f"{ENTRY_ID}_ac_reason"))
    assert ac_reason.state == "ac_season"
    blocked = hass.states.get(
        entity_id(hass, "binary_sensor", f"{ENTRY_ID}_ac_blocked")
    )
    assert blocked.state == "on"
    mode = hass.states.get(entity_id(hass, "select", f"{ENTRY_ID}_season_mode"))
    assert mode.state == "auto"
    spring = hass.states.get(entity_id(hass, "date", f"{ENTRY_ID}_spring_start"))
    assert spring.state.endswith("-04-01")

    living = hass.states.get("climate.living")
    assert living.state == "heat"
    assert living.attributes["temperature"] == 22
    assert living.attributes["current_temperature"] == 21.6
    assert living.attributes["preset_mode"] == "comfort"
    assert living.attributes["source"] == "schedule"
    assert living.attributes["override"] is False
    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["temperature"] == 20
    assert kitchen.attributes["preset_mode"] == "eco"
    assert kitchen.attributes["hvac_action"] == "idle"
    assert living.attributes["hvac_action"] == "heating"
    bath = hass.states.get("climate.bath")
    assert bath.attributes["temperature"] == 19
    assert bath.attributes["hvac_action"] == "idle"
    reset = entity_id(hass, "button", "kitchen_reset_override")
    assert hass.states.get(reset).state == "unavailable"


async def test_winter_apply(hass: HomeAssistant, calls: list[Any]) -> None:
    events = async_capture_events(hass, EVENT_NAME)
    await setup_entry(hass, make_entry())

    assert call_list(calls) == [
        ("climate", "set_hvac_mode", BOILER, {"hvac_mode": "heat"}),
        ("climate", "set_temperature", BOILER, {"temperature": 50}),
        ("select", "select_option", "select.ts_living_sensor", {"option": "external"}),
        (
            "number",
            "set_value",
            "number.ts_living_external_temperature_input",
            {"value": 21.6},
        ),
        ("climate", "set_hvac_mode", "climate.ts_living", {"hvac_mode": "heat"}),
        ("climate", "set_temperature", "climate.ts_living", {"temperature": 22.0}),
        (
            "number",
            "set_value",
            "number.ts_kitchen_external_temperature_input",
            {"value": 22.3},
        ),
        (
            "number",
            "set_value",
            "number.ts_bath_external_temperature_input",
            {"value": 23.8},
        ),
        ("climate", "set_temperature", "climate.ts_bath", {"temperature": 19.0}),
    ]
    assert len({call.context.id for call in calls}) == 1
    assert [event.data for event in events] == [
        {"kind": "boiler_setpoint_changed", "from": None, "to": 50, "boost": 0}
    ]


async def test_no_repeat_calls_when_in_sync(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    hass.states.async_set("select.ts_living_sensor", "external", {"options": []})
    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 22, "min_temp": 5}
    )
    hass.states.async_set("climate.ts_bath", "heat", {"temperature": 19})
    for room_id, value in (("living", 21.6), ("kitchen", 22.3), ("bath", 23.8)):
        hass.states.async_set(
            f"number.ts_{room_id}_external_temperature_input", str(value)
        )
    hass.states.async_set(BOILER, "heat", {"temperature": 50})
    entry = make_entry()
    await setup_entry(hass, entry)

    assert [call[1] for call in call_list(calls)] == ["set_value"] * 3
    calls.clear()
    await entry.runtime_data.async_refresh()
    assert calls == []


async def test_boiler_off_on_gas_alarm(hass: HomeAssistant, calls: list[Any]) -> None:
    hass.states.async_set("binary_sensor.gas_ecto_cab", "on")
    hass.states.async_set(BOILER, "heat", {"temperature": 50})
    await setup_entry(hass, make_entry())

    assert calls_for(calls, BOILER) == [("set_hvac_mode", {"hvac_mode": "off"})]
    reason = hass.states.get(entity_id(hass, "sensor", f"{ENTRY_ID}_boiler_reason"))
    assert reason.state == "gas_alarm"


async def test_manual_ac_start_reverted(hass: HomeAssistant, calls: list[Any]) -> None:
    await setup_entry(hass, make_entry())
    events = async_capture_events(hass, EVENT_NAME)
    calls.clear()

    hass.states.async_set(
        AC, "cool", {"min_temp": 16, "max_temp": 30, "temperature": 22}
    )
    await hass.async_block_till_done()

    assert calls_for(calls, AC) == [("set_hvac_mode", {"hvac_mode": "off"})]
    assert [event.data for event in events] == [
        {"kind": "ac_blocked", "room": "living", "mode": "cool", "reason": "ac_season"}
    ]


async def test_manual_trv_change_becomes_override(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    entry = make_entry()
    await setup_entry(hass, entry)
    events = async_capture_events(hass, EVENT_NAME)
    calls.clear()

    hass.states.async_set(
        "climate.ts_kitchen", "heat", {"temperature": 23.5, "hvac_action": "heating"}
    )
    await hass.async_block_till_done()

    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["temperature"] == 23.5
    assert kitchen.attributes["override"] is True
    assert kitchen.attributes["source"] == "override"
    assert kitchen.attributes["hvac_action"] == "heating"
    assert calls_for(calls, "climate.ts_kitchen") == []
    assert {"kind": "override_started", "room": "kitchen", "target": 23.5} in [
        event.data for event in events
    ]

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("climate.kitchen").attributes["override"] is True

    calls.clear()
    button = entity_id(hass, "button", "kitchen_reset_override")
    assert hass.states.get(button).state != "unavailable"
    await get_entity(hass, button).async_press()
    await hass.async_block_till_done()
    assert hass.states.get(button).state == "unavailable"

    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["temperature"] == 20
    assert kitchen.attributes["override"] is False
    assert calls_for(calls, "climate.ts_kitchen") == [
        ("set_temperature", {"temperature": 20.0})
    ]
    assert {"kind": "override_ended", "room": "kitchen"} in [
        event.data for event in events
    ]


async def test_own_trv_change_is_not_override(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    await setup_entry(hass, make_entry())
    living_call = next(
        call
        for call in calls
        if call.service == "set_temperature"
        and call.data["entity_id"] in ("climate.ts_living", ["climate.ts_living"])
    )
    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 22}, context=living_call.context
    )
    hass.states.async_set("climate.ts_living", "heat", {"temperature": 21})
    await hass.async_block_till_done()
    assert hass.states.get("climate.living").attributes["override"] is True

    hass.states.async_set("climate.ts_bath", "heat", {"temperature": 19})
    await hass.async_block_till_done()
    assert hass.states.get("climate.bath").attributes["override"] is False


async def test_virtual_climate_targets(hass: HomeAssistant, calls: list[Any]) -> None:
    await setup_entry(hass, make_entry())
    calls.clear()

    living = get_entity(hass, "climate.living")
    await living.async_set_temperature(temperature=23.0)
    await hass.async_block_till_done()
    state = hass.states.get("climate.living")
    assert state.attributes["temperature"] == 23
    assert state.attributes["override"] is True
    assert state.attributes["preset_mode"] is None
    assert calls_for(calls, "climate.ts_living")[-1] == (
        "set_temperature",
        {"temperature": 23.0},
    )

    bath = get_entity(hass, "climate.bath")
    await bath.async_set_preset_mode("away")
    await hass.async_block_till_done()
    bath_state = hass.states.get("climate.bath")
    assert bath_state.attributes["temperature"] == 16
    assert bath_state.attributes["preset_mode"] == "away"

    with pytest.raises(ServiceValidationError):
        await bath.async_set_hvac_mode("off")


async def test_observation_mode(
    hass: HomeAssistant, calls: list[Any], hass_storage: dict[str, Any]
) -> None:
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {"settings": {"auto": False}},
    }
    events = async_capture_events(hass, EVENT_NAME)
    await setup_entry(hass, make_entry())

    assert calls == []
    assert len(events) == 1
    assert hass.states.get("climate.living").attributes["temperature"] == 22

    hass.states.async_set("climate.ts_kitchen", "heat", {"temperature": 25})
    await hass.async_block_till_done()
    assert hass.states.get("climate.kitchen").attributes["override"] is False

    switch = entity_id(hass, "switch", f"{ENTRY_ID}_auto")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "on"
    assert ("set_temperature", {"temperature": 20.0}) in calls_for(
        calls, "climate.ts_kitchen"
    )


async def test_settings_persist_through_reload(
    hass: HomeAssistant, calls: list[Any], hass_storage: dict[str, Any]
) -> None:
    entry = make_entry()
    await setup_entry(hass, entry)
    calls.clear()

    comfort = entity_id(hass, "number", "living_heat_comfort")
    await get_entity(hass, comfort).async_set_native_value(23.5)
    await hass.async_block_till_done()
    assert calls_for(calls, "climate.ts_living")[-1] == (
        "set_temperature",
        {"temperature": 23.5},
    )
    curve = entity_id(hass, "number", f"{ENTRY_ID}_boiler_curve_1_outdoor")
    await get_entity(hass, curve).async_set_native_value(-10.0)
    spring = entity_id(hass, "date", f"{ENTRY_ID}_spring_start")
    await get_entity(hass, spring).async_set_value(date(2026, 3, 20))
    await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["settings"]["spring_start"] == [3, 20]

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert float(hass.states.get(comfort).state) == 23.5
    assert float(hass.states.get(curve).state) == -10
    assert hass.states.get(spring).state.endswith("-03-20")
    assert hass.states.get("climate.living").attributes["temperature"] == 23.5
    setpoint = hass.states.get(entity_id(hass, "sensor", f"{ENTRY_ID}_boiler_setpoint"))
    assert float(setpoint.state) == 50


async def test_unavailable_entities(hass: HomeAssistant, calls: list[Any]) -> None:
    hass.states.async_set("climate.ts_living", "unavailable")
    hass.states.async_set("sensor.th_living_temperature", "unavailable")
    hass.states.async_set("select.ts_living_sensor", "unavailable")
    hass.states.async_set(BOILER, "unavailable")
    hass.states.async_set(AC, "unavailable")
    hass.states.async_set("schedule.living", "unavailable")
    await setup_entry(hass, make_entry())

    targets = {call[2] for call in call_list(calls)}
    assert "climate.ts_living" not in targets
    assert "select.ts_living_sensor" not in targets
    assert "number.ts_living_external_temperature_input" not in targets
    assert BOILER not in targets
    living = hass.states.get("climate.living")
    assert living.attributes["current_temperature"] is None
    assert living.attributes["preset_mode"] == "eco"
    assert living.attributes["temperature"] == 20

    calls.clear()
    hass.states.async_set("climate.ts_living", "off", {"temperature": 17})
    await hass.async_block_till_done()
    assert calls_for(calls, "climate.ts_living") == [
        ("set_hvac_mode", {"hvac_mode": "heat"}),
        ("set_temperature", {"temperature": 20.0}),
    ]


def _weighted_storage(hass_storage: dict[str, Any], weight: float) -> None:
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {
            "settings": {"auto": True},
            "rooms": {"living": {"trv_weight": weight}},
        },
    }


async def test_weighted_room_uses_internal_sensor(
    hass: HomeAssistant, calls: list[Any], hass_storage: dict[str, Any]
) -> None:
    _weighted_storage(hass_storage, 50)
    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 17, "current_temperature": 20.0}
    )
    await setup_entry(hass, make_entry())

    assert calls_for(calls, "select.ts_living_sensor") == []
    assert calls_for(calls, "number.ts_living_external_temperature_input") == []
    assert calls_for(calls, "climate.ts_living") == [
        ("set_temperature", {"temperature": 21.0})
    ]
    living = hass.states.get("climate.living")
    assert living.attributes["current_temperature"] == 20.8
    assert living.attributes["temperature"] == 22
    assert living.attributes["room_temperature"] == 21.6
    assert living.attributes["trv_temperature"] == 20.0
    assert living.attributes["trv_weight"] == 50
    assert living.attributes["trv_target"] == 21.0
    weight = entity_id(hass, "number", "living_trv_weight")
    assert float(hass.states.get(weight).state) == 50

    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["trv_temperature"] is None
    assert kitchen.attributes["trv_target"] == 20


async def test_weighted_room_follows_trv_reading(
    hass: HomeAssistant, calls: list[Any], hass_storage: dict[str, Any]
) -> None:
    _weighted_storage(hass_storage, 50)
    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 21, "current_temperature": 20.0}
    )
    await setup_entry(hass, make_entry())
    assert calls_for(calls, "climate.ts_living") == []

    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 21, "current_temperature": 19.0}
    )
    await hass.async_block_till_done()
    assert hass.states.get("climate.living").attributes["current_temperature"] == 20.3
    assert hass.states.get("climate.living").attributes["override"] is False


async def test_weight_switch_flips_select(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    hass.states.async_set(
        "select.ts_living_sensor", "external", {"options": ["internal", "external"]}
    )
    await setup_entry(hass, make_entry())
    assert calls_for(calls, "select.ts_living_sensor") == []
    calls.clear()

    weight = entity_id(hass, "number", "living_trv_weight")
    await get_entity(hass, weight).async_set_native_value(50.0)
    await hass.async_block_till_done()

    assert calls_for(calls, "select.ts_living_sensor") == [
        ("select_option", {"option": "internal"})
    ]
    assert calls_for(calls, "number.ts_living_external_temperature_input") == []
    assert float(hass.states.get(weight).state) == 50


async def test_manual_trv_change_with_offset(
    hass: HomeAssistant, calls: list[Any], hass_storage: dict[str, Any]
) -> None:
    _weighted_storage(hass_storage, 50)
    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 21, "current_temperature": 20.0}
    )
    entry = make_entry()
    await setup_entry(hass, entry)
    events = async_capture_events(hass, EVENT_NAME)
    calls.clear()

    hass.states.async_set(
        "climate.ts_living", "heat", {"temperature": 22.5, "current_temperature": 20.0}
    )
    await hass.async_block_till_done()

    living = hass.states.get("climate.living")
    assert living.attributes["temperature"] == 23.5
    assert living.attributes["override"] is True
    assert living.attributes["trv_target"] == 22.5
    assert calls_for(calls, "climate.ts_living") == []
    assert {"kind": "override_started", "room": "living", "target": 23.5} in [
        event.data for event in events
    ]
    stored = entry.runtime_data.controller_state.trv_targets["living"]
    assert (stored.target, stored.base) == (22.5, 23.5)


async def test_trv_limits_from_device(hass: HomeAssistant, calls: list[Any]) -> None:
    hass.states.async_set(
        "climate.ts_living",
        "heat",
        {"min_temp": 5, "max_temp": 28, "target_temp_step": 0.5, "temperature": 20},
    )
    entry = make_entry()
    await setup_entry(hass, entry)
    calls.clear()

    comfort = entity_id(hass, "number", "living_heat_comfort")
    number = hass.states.get(comfort)
    assert number.attributes["max"] == 28
    assert number.attributes["step"] == 0.5
    await get_entity(hass, comfort).async_set_native_value(29.5)
    await hass.async_block_till_done()
    assert calls_for(calls, "climate.ts_living") == [
        ("set_temperature", {"temperature": 28.0})
    ]
    living = hass.states.get("climate.living")
    assert living.attributes["max_temp"] == 28
    assert living.attributes["target_temp_step"] == 0.5


async def test_boiler_level_rounded_to_device_step(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    entry = make_entry()
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    calls.clear()

    coolant = entity_id(hass, "number", f"{ENTRY_ID}_boiler_curve_1_coolant")
    await get_entity(hass, coolant).async_set_native_value(55.0)
    interval = entity_id(hass, "number", f"{ENTRY_ID}_boiler_change_interval")
    await get_entity(hass, interval).async_set_native_value(0.0)
    await hass.async_block_till_done()

    assert coordinator.data.boiler.setpoint == 60
    assert calls_for(calls, BOILER)[-1] == ("set_temperature", {"temperature": 60})


async def test_boiler_max_setting_caps_setpoint(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    hass.states.async_set(WEATHER, "cloudy", {"temperature": -25.0})
    entry = make_entry()
    await setup_entry(hass, entry)
    assert entry.runtime_data.data.boiler.setpoint == 70
    calls.clear()

    maximum = entity_id(hass, "number", f"{ENTRY_ID}_boiler_max")
    await get_entity(hass, maximum).async_set_native_value(60.0)
    interval = entity_id(hass, "number", f"{ENTRY_ID}_boiler_change_interval")
    await get_entity(hass, interval).async_set_native_value(0.0)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.boiler.setpoint == 60
    assert calls_for(calls, BOILER)[-1] == ("set_temperature", {"temperature": 60})


async def test_cycle_interval_setting(hass: HomeAssistant, calls: list[Any]) -> None:
    entry = make_entry()
    await setup_entry(hass, entry)
    coordinator = entry.runtime_data
    assert coordinator.update_interval == timedelta(seconds=60)

    cycle = entity_id(hass, "number", f"{ENTRY_ID}_update_interval")
    await get_entity(hass, cycle).async_set_native_value(120.0)
    await hass.async_block_till_done()
    assert coordinator.update_interval == timedelta(seconds=120)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=120)


@pytest.mark.fresh_install
async def test_fresh_install_starts_in_observation_mode(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    await setup_entry(hass, make_entry())

    assert calls == []
    switch = entity_id(hass, "switch", f"{ENTRY_ID}_auto")
    assert hass.states.get(switch).state == "off"


async def test_manual_presets_without_schedule(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    entry = make_entry(schedules=False)
    await setup_entry(hass, entry)
    all_rooms = entity_id(hass, "select", f"{ENTRY_ID}_all_rooms_preset")
    for room_id in ("living", "kitchen", "bath"):
        state = hass.states.get(f"climate.{room_id}")
        assert state.attributes["preset_mode"] == "comfort"
        assert state.attributes["temperature"] == 22
    assert hass.states.get(all_rooms).state == "comfort"

    await get_entity(hass, "climate.kitchen").async_set_preset_mode("sleep")
    await hass.async_block_till_done()
    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["preset_mode"] == "sleep"
    assert kitchen.attributes["temperature"] == 19
    assert kitchen.attributes["override"] is False
    assert hass.states.get(all_rooms).state == "unknown"

    await get_entity(hass, "climate.living").async_set_temperature(temperature=23.5)
    await hass.async_block_till_done()
    assert hass.states.get("climate.living").attributes["override"] is True

    await get_entity(hass, all_rooms).async_select_option("eco")
    await hass.async_block_till_done()
    assert hass.states.get(all_rooms).state == "eco"
    for room_id in ("living", "kitchen", "bath"):
        state = hass.states.get(f"climate.{room_id}")
        assert state.attributes["preset_mode"] == "eco"
        assert state.attributes["temperature"] == 20
        assert state.attributes["override"] is False

    hass.states.async_set("input_boolean.global_away", "on")
    await hass.async_block_till_done()
    await get_entity(hass, all_rooms).coordinator.async_refresh()
    assert hass.states.get("climate.living").attributes["preset_mode"] == "away"
    assert hass.states.get("climate.living").attributes["temperature"] == 16

    hass.states.async_set("input_boolean.global_away", "off")
    await hass.async_block_till_done()
    await get_entity(hass, all_rooms).coordinator.async_refresh()
    assert hass.states.get("climate.living").attributes["preset_mode"] == "eco"

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("climate.bath").attributes["preset_mode"] == "eco"


async def test_external_push_when_number_unknown(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    hass.states.async_set(
        "number.ts_bath_external_temperature_input",
        "unknown",
        {"min": 0, "max": 55, "step": 1},
    )
    entry = make_entry()
    await setup_entry(hass, entry)
    bath = "number.ts_bath_external_temperature_input"
    assert calls_for(calls, bath) == [("set_value", {"value": 23.8})]

    calls.clear()
    await entry.runtime_data.async_refresh()
    assert calls_for(calls, bath) == []

    hass.states.async_set("sensor.th_bath_temperature", "22.9")
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    assert calls_for(calls, bath) == [("set_value", {"value": 22.9})]


async def test_boiler_regulation_opens_trvs(
    hass: HomeAssistant, calls: list[Any]
) -> None:
    await setup_entry(hass, make_entry())
    regulation = entity_id(hass, "select", f"{ENTRY_ID}_regulation")
    assert hass.states.get(regulation).state == "trv"
    calls.clear()

    await get_entity(hass, regulation).async_select_option("boiler")
    await hass.async_block_till_done()
    assert hass.states.get(regulation).state == "boiler"
    for trv in ("climate.ts_living", "climate.ts_kitchen", "climate.ts_bath"):
        assert ("set_temperature", {"temperature": 30.0}) in calls_for(calls, trv)
    assert hass.states.get("climate.living").attributes["trv_target"] == 30

    calls.clear()
    hass.states.async_set("climate.ts_kitchen", "heat", {"temperature": 22})
    await hass.async_block_till_done()
    kitchen = hass.states.get("climate.kitchen")
    assert kitchen.attributes["override"] is False
    assert kitchen.attributes["temperature"] == 20
    assert calls_for(calls, "climate.ts_kitchen") == [
        ("set_temperature", {"temperature": 30.0})
    ]


async def test_boiler_step_button(hass: HomeAssistant, calls: list[Any]) -> None:
    hass.states.async_set("sensor.th_bath_temperature", "17.5")
    await setup_entry(hass, make_entry())
    timing = entity_id(hass, "select", f"{ENTRY_ID}_step_timing")
    assert hass.states.get(timing).state == "trend"
    await get_entity(hass, timing).async_select_option("fixed")
    await hass.async_block_till_done()
    step = entity_id(hass, "button", f"{ENTRY_ID}_boiler_step")
    upcoming = entity_id(hass, "sensor", f"{ENTRY_ID}_boiler_next_step")
    assert hass.states.get(step).state != "unavailable"
    assert hass.states.get(upcoming).attributes["setpoint"] == 60
    calls.clear()

    await get_entity(hass, step).async_press()
    await hass.async_block_till_done()
    assert ("set_temperature", {"temperature": 60}) in calls_for(calls, BOILER)
    assert hass.states.get(upcoming).attributes["setpoint"] == 70


async def test_room_trend_sensor(hass: HomeAssistant, calls: list[Any]) -> None:
    await setup_entry(hass, make_entry())
    trend = entity_id(hass, "sensor", "living_temperature_trend")
    assert hass.states.get(trend).state == "unknown"
    assert hass.states.get(trend).attributes["unit_of_measurement"] == "°C/h"
    assert hass.states.get("climate.living").attributes["temperature_trend"] is None
