"""Constants for Weenect Plus."""

from __future__ import annotations

from homeassistant.const import Platform

# Base component constants
NAME = "Weenect Plus"
DOMAIN = "weenect_plus"
VERSION = "0.1.4"
ATTRIBUTION = "Data provided by https://my.weenect.com/"
REPO_URL = "https://github.com/dreampi/hass-weenect-plus"
ISSUE_URL = f"{REPO_URL}/issues"

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

UPDATE_INTERVAL = "update_interval"

SERVICE_ACTIVATE_SUPER_LIVE = "activate_super_live"
SERVICE_REFRESH_LOCATION = "refresh_location"
SERVICE_RING = "ring"
SERVICE_VIBRATE = "vibrate"
SERVICE_SET_UPDATE_INTERVAL = "set_update_interval"
SERVICE_STOP_RING = "stop_ring"
SERVICE_ADD_GEOFENCE = "add_geofence"
SERVICE_REMOVE_GEOFENCE = "remove_geofence"
SERVICE_STOP_SUPER_LIVE = "stop_super_live"
SERVICE_STOP_VIBRATE = "stop_vibrate"
SERVICE_FLASHLIGHT = "flashlight"
SERVICE_FLASHLIGHT_OFF = "flashlight_off"

# command settings (select entities) and their defaults
SETTING_RING_SECONDS = "ring_seconds"
SETTING_VIBRATE_SECONDS = "vibrate_seconds"
SETTING_FLASH_MINUTES = "flash_minutes"
SETTING_FLASH_MODE = "flash_mode"
SETTING_SUPERLIVE_MINUTES = "superlive_minutes"
DEFAULT_COMMAND_SETTINGS = {
    SETTING_RING_SECONDS: 10,
    SETTING_VIBRATE_SECONDS: 5,
    SETTING_FLASH_MINUTES: 5,
    SETTING_FLASH_MODE: "flashing",
    SETTING_SUPERLIVE_MINUTES: 5,
}
ATTR_DURATION = "duration"
ATTR_MODE = "mode"

# Configuration and options
CONF_USERNAME = "username"
CONF_PASSWORD = "password"  # nosec
CONF_UPDATE_RATE = "update_rate"

# Built-in dog automations (options flow); every automation also has an on/off switch
CONF_NOTIFY_TARGETS = "notify_targets"          # notify services; empty = every phone with the HA app
CONF_NOTIFY_URL = "notify_url"                  # dashboard path opened when a notification is tapped
CONF_ESCAPE_DELAY = "escape_delay"              # s outside the geofences before a dog counts as escaped
CONF_FALSE_ALARM = "false_alarm_seconds"        # super live first; tell people only if still out after this
CONF_COUNTDOWN = "countdown_seconds"            # notification -> ring/buzz loop
CONF_ESCALATE_MINUTES = "escalate_minutes"      # still out after this: a second, critical notification (0 = off)
CONF_HOME_MODE = "home_mode"                    # update mode inside a geofence
CONF_WALK_MODE = "walk_mode"                    # update mode on a walk
CONF_WALK_TIMEOUT = "walk_timeout_minutes"      # walk mode switches off if nobody left within this
CONF_OFFLINE_MINUTES = "offline_alert_minutes"  # collar offline this long -> notify
CONF_LOW_BATTERY = "low_battery_percent"        # notify once when the battery drops to this (0 = off)
CONF_TILE_RELAY = "map_tile_relay"              # serve cached OSM tiles at /api/weenect_plus/tiles (for map cards)
DEFAULT_OPTIONS = {
    CONF_NOTIFY_TARGETS: [],
    CONF_NOTIFY_URL: "",
    CONF_ESCAPE_DELAY: 15,
    CONF_FALSE_ALARM: 30,
    CONF_COUNTDOWN: 60,
    CONF_ESCALATE_MINUTES: 10,
    CONF_HOME_MODE: "smart",
    CONF_WALK_MODE: "active",
    CONF_WALK_TIMEOUT: 30,
    CONF_OFFLINE_MINUTES: 5,
    CONF_LOW_BATTERY: 20,
    CONF_TILE_RELAY: False,
}

# notification actions (long-press on the phone notification)
ACTION_WALK = "WEENECT_PLUS_WALK"
ACTION_ALARM_NOW = "WEENECT_PLUS_ALARM_NOW_"  # + tracker id

# Dispatcher identifiers
TRACKER_ADDED = "tracker_added"


STARTUP_MESSAGE = f"""
-------------------------------------------------------------------
{NAME}
Version: {VERSION}
This is a custom integration!
If you have any issues with this you need to open an issue here:
{ISSUE_URL}
-------------------------------------------------------------------
"""
