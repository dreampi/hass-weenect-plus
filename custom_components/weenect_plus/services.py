"""weenect services."""

import logging

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .api_v5 import FLASH_MINUTES, FLASH_MODES, RING_SECONDS, SUPERLIVE_MINUTES, VIBRATE_SECONDS
from .const import (
    ATTR_DURATION,
    ATTR_MODE,
    DEFAULT_COMMAND_SETTINGS,
    DOMAIN,
    SETTING_FLASH_MINUTES,
    SETTING_FLASH_MODE,
    SETTING_RING_SECONDS,
    SETTING_SUPERLIVE_MINUTES,
    SETTING_VIBRATE_SECONDS,
    UPDATE_INTERVAL,
)

DOMAIN_SERVICES = f"{DOMAIN}_services"

SERVICE_SET_UPDATE_INTERVAL_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Optional(UPDATE_INTERVAL, default="10M"): cv.string,
    }
)

SERVICE_SCHEMA = cv.make_entity_service_schema({})

GEOFENCE_ALERTS = {"none": 0, "enter": 1, "exit": 2, "enter_and_exit": 3}
SERVICE_ADD_GEOFENCE_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required("name"): cv.string,
        vol.Required("latitude"): cv.latitude,
        vol.Required("longitude"): cv.longitude,
        vol.Optional("radius", default=100): vol.All(vol.Coerce(int), vol.Range(min=50, max=5000)),
        vol.Optional("alerts", default="enter_and_exit"): vol.In(list(GEOFENCE_ALERTS)),
        vol.Optional("address", default=""): cv.string,
    }
)
SERVICE_REMOVE_GEOFENCE_SCHEMA = cv.make_entity_service_schema({vol.Required("name"): cv.string})

SERVICE_RING_SCHEMA = cv.make_entity_service_schema(
    {vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.In(RING_SECONDS))}
)
SERVICE_VIBRATE_SCHEMA = cv.make_entity_service_schema(
    {vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.In(VIBRATE_SECONDS))}
)
SERVICE_SUPER_LIVE_SCHEMA = cv.make_entity_service_schema(
    {vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.In(SUPERLIVE_MINUTES))}
)
SERVICE_FLASHLIGHT_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.In(FLASH_MINUTES)),
        vol.Optional(ATTR_MODE): vol.In(list(FLASH_MODES)),
    }
)

_LOGGER: logging.Logger = logging.getLogger(__package__)


def _is_valid_tracker_id(hass, tracker_id, config_entry) -> bool:
    """Determine whether the config_entry is valid this tracker_id."""
    if tracker_id in hass.data[DOMAIN][config_entry].data:
        return True
    _LOGGER.warning(
        "Could not find a registered integration for tracker with id: %s",
        tracker_id,
    )
    return False


async def async_set_update_interval(hass: HomeAssistant, tracker_id: str, update_interval: str):
    """Set the update interval for this tracker id."""

    for config_entry in hass.data[DOMAIN]:
        if _is_valid_tracker_id(hass, tracker_id, config_entry):
            coordinator = hass.data[DOMAIN][config_entry]
            await coordinator.client.set_update_interval(tracker_id, update_interval)
            coordinator.note_update_rate(tracker_id, update_interval)


async def async_activate_super_live(hass: HomeAssistant, tracker_id: str, minutes: int | None = None):
    """Super live for `minutes` (default: the collar's Super Live Duration setting)."""
    if c := _coordinator(hass, tracker_id):
        await c.v5.superlive(tracker_id, minutes or _setting(c, tracker_id, SETTING_SUPERLIVE_MINUTES))


async def async_stop_super_live(hass: HomeAssistant, tracker_id: str):
    if c := _coordinator(hass, tracker_id):
        await c.v5.superlive_stop(tracker_id)


async def async_refresh_location(hass: HomeAssistant, tracker_id: str):
    """Request a position refresh for this tracker id."""

    for config_entry in hass.data[DOMAIN]:
        if _is_valid_tracker_id(hass, tracker_id, config_entry):
            await hass.data[DOMAIN][config_entry].v5.refresh_location(tracker_id)


def _coordinator(hass: HomeAssistant, tracker_id: str):
    for config_entry in hass.data[DOMAIN]:
        if _is_valid_tracker_id(hass, tracker_id, config_entry):
            return hass.data[DOMAIN][config_entry]
    return None


def _setting(coordinator, tracker_id: str, key: str):
    return coordinator.command_settings.get(tracker_id, {}).get(key, DEFAULT_COMMAND_SETTINGS[key])


async def async_ring(hass: HomeAssistant, tracker_id: str, seconds: int | None = None):
    """Ring the collar for `seconds` (default: its Ring Duration setting)."""
    if c := _coordinator(hass, tracker_id):
        await c.v5.ring(tracker_id, seconds or _setting(c, tracker_id, SETTING_RING_SECONDS))


async def async_stop_ring(hass: HomeAssistant, tracker_id: str):
    if c := _coordinator(hass, tracker_id):
        await c.v5.ring_stop(tracker_id)


async def async_vibrate(hass: HomeAssistant, tracker_id: str, seconds: int | None = None):
    """Vibrate the collar for `seconds` (default: its Vibrate Duration setting)."""
    if c := _coordinator(hass, tracker_id):
        await c.v5.vibrate(tracker_id, seconds or _setting(c, tracker_id, SETTING_VIBRATE_SECONDS))


async def async_stop_vibrate(hass: HomeAssistant, tracker_id: str):
    if c := _coordinator(hass, tracker_id):
        await c.v5.vibrate_stop(tracker_id)


async def async_flashlight(
    hass: HomeAssistant, tracker_id: str, minutes: int | None = None, mode: str | None = None
):
    """Turn on the collar light (defaults: its Flashlight Duration / Mode settings)."""
    if c := _coordinator(hass, tracker_id):
        await c.v5.flashlight(
            tracker_id,
            minutes or _setting(c, tracker_id, SETTING_FLASH_MINUTES),
            mode or _setting(c, tracker_id, SETTING_FLASH_MODE),
        )


async def async_flashlight_off(hass: HomeAssistant, tracker_id: str):
    if c := _coordinator(hass, tracker_id):
        await c.v5.flashlight_stop(tracker_id)


async def async_add_geofence(hass: HomeAssistant, tracker_id: str, data: dict):
    """Create a Weenect geofence (v4 API; changes are rare) and refresh the list."""
    from aioweenect.zone_modes import ZoneNotificationMode  # pylint: disable=import-outside-toplevel

    if c := _coordinator(hass, tracker_id):
        await c.client.add_zone(
            tracker_id,
            address=data.get("address") or data["name"],
            latitude=data["latitude"],
            longitude=data["longitude"],
            name=data["name"],
            distance=data["radius"],
            mode=ZoneNotificationMode(GEOFENCE_ALERTS[data["alerts"]]),
        )
        await c.refresh_geofences([tracker_id])


async def async_remove_geofence(hass: HomeAssistant, tracker_id: str, name: str):
    """Delete the Weenect geofence(s) with this name (or id)."""
    if c := _coordinator(hass, tracker_id):
        await c.refresh_geofences([tracker_id])
        matches = [g for g in c.geofences.get(tracker_id, []) if name in (g.get("name"), str(g.get("id")))]
        if not matches:
            raise ValueError(f"No Weenect geofence called {name!r} on this collar")
        for g in matches:
            await c.client.remove_zone(tracker_id, str(g["id"]))
        await c.refresh_geofences([tracker_id])


async def async_set_mode(hass: HomeAssistant, tracker_id: str, mode: str):
    """Set the v5 update mode (active_plus, active, smart, eco, eco_plus)."""
    if c := _coordinator(hass, tracker_id):
        await c.v5.set_mode(tracker_id, mode)
        c.note_mode(tracker_id, mode)
