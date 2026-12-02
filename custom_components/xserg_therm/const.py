from homeassistant.const import Platform

DOMAIN = "xserg_therm"
MANUFACTURER = "Xserg"
HUB_NAME = "Xserg Therm"

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.DATE,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
]

REFRESH_COOLDOWN = 2.0
SAVE_DELAY = 30
STORAGE_VERSION = 1

EVENT_NAME = f"{DOMAIN}_event"

CONF_OUTDOOR = "outdoor_entity"
CONF_OUTDOOR_FALLBACK = "outdoor_fallback_entity"
CONF_AWAY = "away_entity"
CONF_GAS = "gas_entity"
CONF_BOILER = "boiler_entity"
CONF_AC = "ac_entity"
CONF_CORRIDOR_TEMPERATURE = "corridor_temperature_entity"
CONF_CORRIDOR_SCHEDULE = "corridor_schedule_entity"

SUBENTRY_ROOM = "room"
CONF_NAME = "name"
CONF_TEMPERATURE = "temperature_entity"
CONF_TRV = "trv_entity"
CONF_SCHEDULE = "schedule_entity"
CONF_SENSOR_SELECT = "sensor_select_entity"
CONF_EXTERNAL_TEMPERATURE = "external_temperature_entity"
CONF_CORRIDOR_NEIGHBOR = "corridor_neighbor"
CONF_HAS_AC = "has_ac"

SCHEDULE_PRESET_ATTR = "preset"
EXTERNAL_OPTION = "external"
INTERNAL_OPTION = "internal"
EXTERNAL_PRECISION = 1

TARGET_STEP_FALLBACK = 0.5
BOILER_STEP_FALLBACK = 1.0
