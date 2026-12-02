from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir

from custom_components.xserg_therm.const import DOMAIN

from .common import ENTRY_ID, make_entry, mock_services, set_winter_states


def _assert_no_issues(hass: HomeAssistant) -> None:
    issues = [
        issue
        for (domain, issue_id), issue in ir.async_get(hass).issues.items()
        if domain == DOMAIN
        or (
            domain == "homeassistant"
            and (
                DOMAIN in issue_id
                or DOMAIN in str(issue.translation_placeholders or {})
            )
        )
    ]
    assert issues == []


async def test_setup_and_unload_entry(hass: HomeAssistant) -> None:
    set_winter_states(hass)
    await mock_services(hass)
    entry = make_entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    _assert_no_issues(hass)

    registry = dr.async_get(hass)
    hub = registry.async_get_device_by_identifier((DOMAIN, ENTRY_ID), ENTRY_ID)
    assert hub is not None
    room = registry.async_get_device_by_identifier((DOMAIN, "living"), ENTRY_ID)
    assert room is not None
    assert room.via_device_id == hub.id
    assert room.name == "Living"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    _assert_no_issues(hass)


async def test_setup_without_states(hass: HomeAssistant) -> None:
    await mock_services(hass)
    entry = make_entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("climate.living").attributes["current_temperature"] is None
