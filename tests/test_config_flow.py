from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.xserg_therm.const import (
    CONF_AC,
    CONF_BOILER,
    CONF_HAS_AC,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_TEMPERATURE,
    CONF_TRV,
    DOMAIN,
    SUBENTRY_ROOM,
)

from .common import AC, BOILER, ENTRY_DATA, WEATHER, make_entry

NEW_ROOM = {
    CONF_NAME: "Bedroom",
    CONF_TEMPERATURE: "sensor.th_bedroom_temperature",
    CONF_TRV: "climate.ts_bedroom",
}


async def test_user_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_OUTDOOR: WEATHER, CONF_BOILER: BOILER}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Xserg Therm"
    assert result["data"] == {CONF_OUTDOOR: WEATHER, CONF_BOILER: BOILER}


async def test_single_instance(hass: HomeAssistant) -> None:
    make_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_reconfigure(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    data = {CONF_OUTDOOR: "sensor.outdoor", CONF_BOILER: BOILER, CONF_AC: AC}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert dict(entry.data) == data


async def test_add_room(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ROOM), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], NEW_ROOM
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Bedroom"
    rooms = [
        subentry
        for subentry in entry.subentries.values()
        if subentry.title == "Bedroom"
    ]
    assert len(rooms) == 1
    assert rooms[0].data[CONF_TRV] == "climate.ts_bedroom"
    assert rooms[0].data[CONF_HAS_AC] is False


async def test_second_ac_room_rejected(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ROOM), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**NEW_ROOM, CONF_HAS_AC: True}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HAS_AC: "multiple_ac"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**NEW_ROOM, CONF_HAS_AC: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_ac_room_needs_ac_entity(hass: HomeAssistant) -> None:
    data = {key: value for key, value in ENTRY_DATA.items() if key != CONF_AC}
    entry = make_entry(data)
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ROOM), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**NEW_ROOM, CONF_HAS_AC: True}
    )
    assert result["errors"] == {CONF_HAS_AC: "no_ac_entity"}


async def test_reconfigure_ac_room(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await entry.start_subentry_reconfigure_flow(hass, "living")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    data = {**entry.subentries["living"].data, CONF_NAME: "Hall room"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], data
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries["living"].title == "Hall room"
    assert entry.subentries["living"].data[CONF_HAS_AC] is True


async def test_reconfigure_room_to_second_ac_rejected(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await entry.start_subentry_reconfigure_flow(hass, "kitchen")
    data = {**entry.subentries["kitchen"].data, CONF_HAS_AC: True}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], data
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HAS_AC: "multiple_ac"}
