from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.xserg_therm.const import (
    CONF_AC,
    CONF_AWAY,
    CONF_BOILER,
    CONF_CORRIDOR_NEIGHBOR,
    CONF_CORRIDOR_SCHEDULE,
    CONF_CORRIDOR_TEMPERATURE,
    CONF_GAS,
    CONF_HAS_AC,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_SCHEDULE,
    CONF_TEMPERATURE,
    CONF_TRV,
    DOMAIN,
    SUBENTRY_ROOM,
)

ENTRY_ID = "xserg_entry"
BOILER = "climate.ectocontrol_v4_0_otoplenie_navien"
AC = "climate.lg_air_conditioner"
WEATHER = "weather.home_assistant"

ENTRY_DATA = {
    CONF_OUTDOOR: WEATHER,
    CONF_AWAY: "input_boolean.global_away",
    CONF_GAS: "binary_sensor.gas_ecto_cab",
    CONF_BOILER: BOILER,
    CONF_AC: AC,
    CONF_CORRIDOR_TEMPERATURE: "sensor.th_hall_temperature",
    CONF_CORRIDOR_SCHEDULE: "schedule.hall",
}

ROOMS = {
    "living": ("Living", True, True),
    "kitchen": ("Kitchen", False, False),
    "bath": ("Bath", True, False),
}


def room_data(room_id: str, schedule: bool = True) -> dict[str, Any]:
    name, neighbor, has_ac = ROOMS[room_id]
    data = {
        CONF_NAME: name,
        CONF_TEMPERATURE: f"sensor.th_{room_id}_temperature",
        CONF_TRV: f"climate.ts_{room_id}",
        CONF_CORRIDOR_NEIGHBOR: neighbor,
        CONF_HAS_AC: has_ac,
    }
    if schedule:
        data[CONF_SCHEDULE] = f"schedule.{room_id}"
    return data


def make_entry(
    data: dict[str, Any] | None = None, schedules: bool = True
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title="Xserg Therm",
        data=ENTRY_DATA if data is None else data,
        subentries_data=[
            {
                "subentry_id": room_id,
                "subentry_type": SUBENTRY_ROOM,
                "title": ROOMS[room_id][0],
                "unique_id": None,
                "data": room_data(room_id, schedules),
            }
            for room_id in ROOMS
        ],
    )


def set_winter_states(hass: HomeAssistant) -> None:
    hass.states.async_set(WEATHER, "cloudy", {"temperature": -8.4})
    hass.states.async_set("input_boolean.global_away", "off")
    hass.states.async_set("binary_sensor.gas_ecto_cab", "off")
    hass.states.async_set("sensor.th_hall_temperature", "21.0")
    hass.states.async_set("schedule.hall", "on", {"preset": "comfort"})
    hass.states.async_set("sensor.th_living_temperature", "21.6")
    hass.states.async_set("sensor.th_kitchen_temperature", "22.3")
    hass.states.async_set("sensor.th_bath_temperature", "23.8")
    hass.states.async_set("schedule.living", "on", {"preset": "comfort"})
    hass.states.async_set("schedule.kitchen", "off")
    hass.states.async_set("schedule.bath", "on", {"preset": "sleep"})
    trv = {"min_temp": 5, "max_temp": 30, "target_temp_step": 0.5}
    hass.states.async_set("climate.ts_living", "off", {**trv, "temperature": 17})
    hass.states.async_set(
        "climate.ts_kitchen",
        "heat",
        {**trv, "temperature": 20, "hvac_action": "idle"},
    )
    hass.states.async_set("climate.ts_bath", "heat", {**trv, "temperature": 22})
    options = {"options": ["internal", "external"]}
    hass.states.async_set("select.ts_living_sensor", "internal", options)
    hass.states.async_set("select.ts_kitchen_sensor", "external", options)
    hass.states.async_set("select.ts_bath_sensor", "external", options)
    number = {"min": 0, "max": 55, "step": 1}
    for room_id in ROOMS:
        hass.states.async_set(
            f"number.ts_{room_id}_external_temperature_input", "20", number
        )
    hass.states.async_set(
        BOILER,
        "off",
        {"min_temp": 40, "max_temp": 80, "target_temp_step": 10, "temperature": 40},
    )
    hass.states.async_set(
        AC,
        "off",
        {"min_temp": 16, "max_temp": 30, "target_temp_step": 1, "temperature": 24},
    )


SERVICES = (
    ("climate", "set_hvac_mode"),
    ("climate", "set_temperature"),
    ("select", "select_option"),
    ("number", "set_value"),
)


async def mock_services(hass: HomeAssistant) -> list[ServiceCall]:
    for domain in ("climate", "select", "number"):
        assert await async_setup_component(hass, domain, {})
    calls: list[ServiceCall] = []

    async def _record(call: ServiceCall) -> None:
        calls.append(call)

    for domain, service in SERVICES:
        hass.services.async_register(domain, service, _record)
    return calls


def call_list(calls: list[ServiceCall]) -> list[tuple[str, str, str, dict[str, Any]]]:
    return [
        (
            call.domain,
            call.service,
            call.data["entity_id"][0]
            if isinstance(call.data["entity_id"], list)
            else call.data["entity_id"],
            {key: value for key, value in call.data.items() if key != "entity_id"},
        )
        for call in calls
    ]


def calls_for(
    calls: list[ServiceCall], entity_id: str
) -> list[tuple[str, dict[str, Any]]]:
    return [
        (service, data)
        for _, service, target, data in call_list(calls)
        if target == entity_id
    ]


def entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str:
    result = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert result is not None, unique_id
    return result


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def get_entity(hass: HomeAssistant, entity_id: str) -> Any:
    domain = entity_id.split(".", 1)[0]
    entity = hass.data["entity_components"][domain].get_entity(entity_id)
    assert entity is not None, entity_id
    return entity
