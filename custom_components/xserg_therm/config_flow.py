from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
)

from .const import (
    CONF_AC,
    CONF_AWAY,
    CONF_BOILER,
    CONF_CORRIDOR_NEIGHBOR,
    CONF_CORRIDOR_SCHEDULE,
    CONF_CORRIDOR_TEMPERATURE,
    CONF_EXTERNAL_TEMPERATURE,
    CONF_GAS,
    CONF_HAS_AC,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_OUTDOOR_FALLBACK,
    CONF_SCHEDULE,
    CONF_SENSOR_SELECT,
    CONF_TEMPERATURE,
    CONF_TRV,
    DOMAIN,
    HUB_NAME,
    SUBENTRY_ROOM,
)


def _entity(*domains: str) -> EntitySelector:
    return EntitySelector(EntitySelectorConfig(domain=list(domains)))


GLOBAL_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_OUTDOOR): _entity("weather", "sensor"),
        vol.Optional(CONF_OUTDOOR_FALLBACK): _entity("weather", "sensor"),
        vol.Optional(CONF_AWAY): _entity("input_boolean", "binary_sensor"),
        vol.Optional(CONF_GAS): _entity("binary_sensor"),
        vol.Required(CONF_BOILER): _entity("climate"),
        vol.Optional(CONF_AC): _entity("climate"),
        vol.Optional(CONF_CORRIDOR_TEMPERATURE): _entity("sensor"),
        vol.Optional(CONF_CORRIDOR_SCHEDULE): _entity("schedule"),
    }
)

ROOM_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): TextSelector(),
        vol.Required(CONF_TEMPERATURE): _entity("sensor"),
        vol.Required(CONF_TRV): _entity("climate"),
        vol.Optional(CONF_SCHEDULE): _entity("schedule"),
        vol.Optional(CONF_SENSOR_SELECT): _entity("select"),
        vol.Optional(CONF_EXTERNAL_TEMPERATURE): _entity("number"),
        vol.Optional(CONF_CORRIDOR_NEIGHBOR, default=False): BooleanSelector(),
        vol.Optional(CONF_HAS_AC, default=False): BooleanSelector(),
    }
)


class XsergThermConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ROOM: RoomSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=HUB_NAME, data=user_input)
        return self.async_show_form(step_id="user", data_schema=GLOBAL_SCHEMA)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            return self.async_update_and_abort(entry, data=user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(GLOBAL_SCHEMA, entry.data),
        )


class RoomSubentryFlow(ConfigSubentryFlow):
    def _validate(
        self, user_input: dict[str, Any], subentry_id: str | None
    ) -> dict[str, str]:
        if not user_input.get(CONF_HAS_AC):
            return {}
        entry = self._get_entry()
        if not entry.data.get(CONF_AC):
            return {CONF_HAS_AC: "no_ac_entity"}
        if any(
            subentry.data.get(CONF_HAS_AC)
            for other_id, subentry in entry.subentries.items()
            if other_id != subentry_id and subentry.subentry_type == SUBENTRY_ROOM
        ):
            return {CONF_HAS_AC: "multiple_ac"}
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input, None)
            if not errors:
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=user_input
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(ROOM_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input, subentry.subentry_id)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=user_input[CONF_NAME],
                    data=user_input,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                ROOM_SCHEMA, user_input or subentry.data
            ),
            errors=errors,
        )
