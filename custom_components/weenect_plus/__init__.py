"""Weenect Plus: Weenect GPS trackers in Home Assistant, with live updates and built-in dog automations.

Based on hass-weenect by @eifinger (MIT): https://github.com/eifinger/hass-weenect
"""

# pyright: reportGeneralTypeIssues=false
import asyncio
import json
import logging
import re
import time
from datetime import timedelta
from typing import Any

from aioweenect import AioWeenect
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

import aiohttp

from .api_v5 import EVENTS_URL, WeenectV5
from .const import (
    CONF_TILE_RELAY,
    DEFAULT_OPTIONS,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    PLATFORMS,
    STARTUP_MESSAGE,
    TRACKER_ADDED,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)

DEFAULT_UPDATE_RATE = 30

# Polling goes through Weenect's v5 API (the one the Weenect app uses). The v4 API, which
# rate-limits each account to roughly 30 requests an hour, is only used for setting the
# update rate and for a slow refresh of details v5 doesn't return (subscription, firmware,
# sensor mode, satellites...).
# v5's limit isn't published. A test on 2026-12-21 polled it every 30 s for an hour
# (123 requests) with no 429, so the budget allows 30 s polling indefinitely; the bucket
# only guards against runaway polling, and a 429 still backs off for 10 min.
POLL_BUDGET_PER_HOUR = 130
POLL_BURST = 10
MIN_POLL_SECONDS = 30
RATE_LIMIT_BACKOFF = timedelta(minutes=10)
# v4 now only supplies subscription dates, firmware and the requested update rate
V4_DETAILS_EVERY = 6 * 3600
# geofences decide whether a dog has escaped, so pick up edits made in the Weenect app quickly
GEOFENCE_REFRESH_EVERY = 15 * 60
# geofences moved in the app are picked up within this time (one GET per collar)
GEOFENCE_WATCH_SECONDS = 10 * 60
# today's distance/speed from the position history, and the slower-changing settings
HISTORY_EVERY = 15 * 60
SETTINGS_EVERY = 6 * 3600
# while the live event stream is connected, polling is only a safety net
STREAM_POLL_INTERVAL = timedelta(minutes=10)
# the server pings every 15 s; treat 90 s of silence as a dead connection (as the app does)
STREAM_READ_TIMEOUT = 90
STREAM_EVENTS = ("position", "offline_tracker", "keep_alive_tracker")
# fields a pushed event may carry that the entities read
PUSH_FIELDS = (
    "battery", "gsm", "latitude", "longitude", "radius", "is_online", "off_reason",
    "valid_signal", "accuracy_state", "gsm_state", "battery_state", "is_in_deep_sleep",
    "charging", "geofence_name", "wifi_zone_id", "type",
)
V4_BLOCKED_BACKOFF = 30 * 60
# keep showing the last data through a 429 for this long before entities go unavailable
STALE_GRACE_SECONDS = 20 * 60


def _freq_string(seconds: Any) -> str | None:
    """120 -> '2M', 30 -> '30S', as v4 reports update rates."""
    try:
        sec = int(seconds)
    except (TypeError, ValueError):
        return None
    if sec and sec % 3600 == 0:
        return f"{sec // 3600}H"
    if sec and sec % 60 == 0:
        return f"{sec // 60}M"
    return f"{sec}S"


def _merge(
    v4: dict[str, Any] | None, v5: dict[str, Any], current: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A tracker in the v4 shape the entities read, with live fields from v5."""
    base: dict[str, Any] = {
        "firmware": None, "sim": None, "imei": None, "freq_mode": None, "sensor_mode": None,
        "last_sensor_mode": None, "sos_phone": None, "remaining_days": None,
        "expiration_date": None, "valid_signal": None, "subscription": None, "user": None,
    }
    if v4:
        base.update({k: v for k, v in v4.items() if k != "position"})
    old_pos = dict(v4["position"][0]) if v4 and v4.get("position") else {}
    if current and current.get("position"):
        old_pos.update(current["position"][0])
    for key in ("id", "name", "call_usage", "call_max_threshold", "features", "enable_deep_sleep_wifi"):
        if key in v5:
            base[key] = v5[key]
    base["id"] = v5["id"]
    base.setdefault("type", v5.get("type"))
    if rate := _freq_string(v5.get("last_freq_mode_sec")):
        base["last_freq_mode"] = rate
    if base.get("freq_mode") is None:
        base["freq_mode"] = base.get("last_freq_mode")
    if base.get("user") and "sms" in v5:
        base["user"] = {**base["user"], "sms": v5["sms"]}
    pos = v5.get("position")
    if pos and _newer(old_pos.get("date_server"), pos.get("server_date")):
        # the live stream already delivered a newer position than this poll
        pos = None
        base["position"] = [old_pos]
        base["valid_signal"] = old_pos.get("valid_signal")
    elif pos:
        merged = {
            "charging": None, "off_reason": None,
            **old_pos,
        }
        merged.update({
            "id": pos.get("id"),
            "battery": pos.get("battery"),
            "gsm": pos.get("gsm"),
            "latitude": pos.get("latitude"),
            "longitude": pos.get("longitude"),
            "radius": pos.get("radius"),
            "type": pos.get("type"),
            "geofence_name": pos.get("geofence_name"),
            "is_online": pos.get("is_online"),
            "date_server": pos.get("server_date"),
            "date_tracker": pos.get("tracker_date"),
            "last_message": pos.get("server_date"),
            "accuracy_state": pos.get("accuracy_state"),
            "off_reason": pos.get("off_reason"),
            "battery_state": pos.get("battery_state"),
            "gsm_state": pos.get("gsm_state"),
            "is_in_deep_sleep": pos.get("is_in_deep_sleep"),
            "wifi_zone_id": pos.get("wifi_zone_id"),
        })
        # polled data has no GPS-fix flag; keep the pushed one, else judge by accuracy
        if "signal" not in old_pos:
            merged["valid_signal"] = str(pos.get("accuracy_state") or "").upper() not in ("", "LOW", "BAD")
        base["valid_signal"] = merged.get("valid_signal")
        base["position"] = [merged]
    elif "position" not in base:
        base["position"] = [old_pos] if old_pos else []
    return base


def _newer(a: str | None, b: str | None) -> bool:
    """True if timestamp a is later than b."""
    from datetime import datetime  # pylint: disable=import-outside-toplevel

    try:
        return bool(a and b and datetime.fromisoformat(a) > datetime.fromisoformat(b))
    except ValueError:
        return False


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    """Set up this integration using UI."""
    if hass.data.get(DOMAIN) is None:
        hass.data.setdefault(DOMAIN, {})
        _LOGGER.info(STARTUP_MESSAGE)
    # optional: cached map tiles from Home Assistant's own address, for custom map cards behind web filters
    if {**DEFAULT_OPTIONS, **entry.options}.get(CONF_TILE_RELAY):
        from .tiles import register as register_tiles  # pylint: disable=import-outside-toplevel

        register_tiles(hass)

    username = entry.data.get(CONF_USERNAME)
    password = entry.data.get(CONF_PASSWORD)

    session = async_get_clientsession(hass)
    client = AioWeenect(username=username, password=password, session=session)

    coordinator = WeenectDataUpdateCoordinator(
        hass, config_entry=entry, client=client, v5=WeenectV5(session, username, password)
    )
    # per-collar durations chosen in the select entities: {tracker_id: {key: value}}
    coordinator.command_settings = {}
    # last good tracker data, so a rate-limited start still sets up entities (and the v5
    # ring/vibrate/flashlight controls) instead of HA retrying setup every minute
    coordinator.cache = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.trackers")
    blocked_for = hass.data.get(f"{DOMAIN}_blocked_until", 0) - time.monotonic()
    if blocked_for > 0 and not await coordinator.cache.async_load():
        # don't spend a request on every setup retry while Weenect is rate-limiting us
        raise ConfigEntryNotReady(f"Weenect rate limit; next try in about {int(blocked_for)} s")
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        cached = await coordinator.cache.async_load()
        if not cached:
            raise
        _LOGGER.warning("Weenect unreachable at startup; using saved tracker data until it answers")
        coordinator.data = cached
        coordinator.v4_details = cached
        coordinator.update_interval = RATE_LIMIT_BACKOFF

    hass.data[DOMAIN][entry.entry_id] = coordinator
    entry.async_create_background_task(hass, coordinator.stream_events(), "weenect live stream")
    entry.async_create_background_task(hass, coordinator.watch_geofences(), "weenect geofence watch")
    entry.async_create_background_task(hass, coordinator.watch_extras(), "weenect history and settings")
    from .tracks import register as register_tracks  # pylint: disable=import-outside-toplevel

    register_tracks(hass)

    # built-in dog automations (escape alarm, walk mode, collar alerts...); the switch entities restore
    # their on/off state into it as they are added
    from .automations import DogAutomations  # pylint: disable=import-outside-toplevel

    coordinator.automations = DogAutomations(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.automations.start()

    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


class WeenectDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the API."""

    def __init__(
        self, hass: HomeAssistant, config_entry: ConfigEntry, client: AioWeenect, v5: WeenectV5
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_UPDATE_RATE),
        )
        self.client = client
        self.v5 = v5
        self.config_entry = config_entry
        # last v4 trackers (by id) for the fields v5 lacks, and when to fetch them next
        self.v4_details: dict[str, Any] = {}
        self._v4_next = 0.0
        self.stream_connected = False
        # live stream health, shown by the "Weenect Live Stream" binary sensor
        self.stream_since: Any = None
        self.stream_last_event: Any = None
        self.stream_event_count = 0
        self.stream_disconnects = 0
        # Weenect geofences by tracker id, refreshed with the v4 details and after changes
        self.geofences: dict[str, list[dict[str, Any]]] = {}
        self.wifi_zones: dict[str, list[dict[str, Any]]] = {}
        # v5 update mode by tracker id (active_plus / active / smart / eco / eco_plus)
        self.modes: dict[str, str | None] = {}
        self._geo_next = 0.0
        # today's walk statistics from /geo history, Weenect's own notification settings,
        # and SOS contacts / button messages (names only), all by tracker id
        self.history: dict[str, dict[str, Any]] = {}
        self.notif_prefs: dict[str, dict[str, bool]] = {}
        self.alert_contacts: dict[str, dict[str, Any]] = {}
        self._collar_rate = timedelta(seconds=DEFAULT_UPDATE_RATE)
        self.data: dict[str, Any] = {}
        self._tokens = float(POLL_BURST)
        self._tokens_at = time.monotonic()
        self._last_success = 0.0
        self._desired_rate = timedelta(seconds=DEFAULT_UPDATE_RATE)

    def _refill(self) -> None:
        now = time.monotonic()
        self._tokens = min(
            float(POLL_BURST), self._tokens + (now - self._tokens_at) * POLL_BUDGET_PER_HOUR / 3600
        )
        self._tokens_at = now

    def _paced_interval(self) -> timedelta:
        """The collar rate, stretched when the hourly request budget is running low."""
        self._refill()
        wait = 0.0 if self._tokens >= 1 else (1 - self._tokens) * 3600 / POLL_BUDGET_PER_HOUR
        return max(self._desired_rate, timedelta(seconds=max(wait, MIN_POLL_SECONDS)))

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via library."""
        self._refill()
        self._tokens -= 1
        try:
            trackers = await self.v5.get_trackers()
            _LOGGER.debug("v5 data received: %s", trackers)
            await self._refresh_v4_details()
            current = self.data or {}
            data = {
                str(t["id"]): _merge(self.v4_details.get(str(t["id"])), t, current.get(str(t["id"])))
                for t in trackers
            }
            if missing := [tid for tid in data if tid not in self.geofences]:
                await self.refresh_geofences(missing)
                self._geo_next = time.monotonic() + GEOFENCE_REFRESH_EVERY
            elif time.monotonic() >= self._geo_next:
                self._geo_next = time.monotonic() + GEOFENCE_REFRESH_EVERY
                await self.refresh_geofences(list(data))
            for tid, tracker in data.items():
                tracker["geofences"] = self.geofences.get(tid, [])
                tracker["wifi_zones"] = self.wifi_zones.get(tid, [])
                tracker["mode"] = self.modes.get(tid)
            self._detect_added_and_removed_trackers(data)
            self._adjust_update_rate(data)
            self._last_success = time.monotonic()
            if cache := getattr(self, "cache", None):
                cache.async_delay_save(lambda: data, 300)
            return data
        except Exception as exception:
            if getattr(exception, "status", None) == 429:
                self.update_interval = RATE_LIMIT_BACKOFF
                self._tokens = 0.0
                self.hass.data[f"{DOMAIN}_blocked_until"] = (
                    time.monotonic() + RATE_LIMIT_BACKOFF.total_seconds()
                )
                if self.data and time.monotonic() - self._last_success < STALE_GRACE_SECONDS:
                    _LOGGER.warning(
                        "Weenect rate limit hit; keeping last data and retrying in %s", RATE_LIMIT_BACKOFF
                    )
                    return self.data
                _LOGGER.warning("Weenect rate limit hit; retrying in %s", RATE_LIMIT_BACKOFF)
            else:
                self.update_interval = self._paced_interval()
            _LOGGER.debug(
                "Failed to update weenect data: %s",
                exception,
                exc_info=True,
                stack_info=True,
            )
            raise UpdateFailed(exception) from exception

    def _apply_rate(self) -> None:
        """Poll at the collar rate, or only as a safety net while the stream is live."""
        rate = STREAM_POLL_INTERVAL if self.stream_connected else self._collar_rate
        self._desired_rate = max(rate, timedelta(seconds=MIN_POLL_SECONDS))
        self.update_interval = self._paced_interval()

    async def stream_events(self) -> None:
        """Keep the v5 live event stream open; positions are applied as they arrive."""
        session = self.v5._session  # pylint: disable=protected-access
        backoff = 5
        while True:
            try:
                token = await self.v5.token()
                async with session.get(
                    EVENTS_URL,
                    headers={"authorization": f"JWT {token}", "accept": "text/event-stream"},
                    timeout=aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=STREAM_READ_TIMEOUT),
                ) as resp:
                    if resp.status in (401, 403):
                        self.v5.invalidate()
                        raise RuntimeError(f"stream rejected the session ({resp.status})")
                    if resp.status != 200:
                        raise RuntimeError(f"stream handshake failed ({resp.status})")
                    _LOGGER.info("Weenect live stream connected")
                    self.stream_connected = True
                    self.stream_since = dt_util.utcnow()
                    backoff = 5
                    self._apply_rate()
                    self.async_update_listeners()
                    event, lines = None, []
                    async for raw in resp.content:
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        if not line:
                            if event and lines:
                                self._handle_event(event, "\n".join(lines))
                            event, lines = None, []
                        elif line.startswith(":"):
                            continue
                        elif line.startswith("event:"):
                            event = line[6:].strip()
                        elif line.startswith("data:"):
                            lines.append(line[5:].lstrip())
                raise RuntimeError("stream closed by the server")
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                if self.stream_connected:
                    _LOGGER.warning("Weenect live stream dropped (%s); polling until it reconnects", err)
                else:
                    _LOGGER.debug("Weenect live stream unavailable: %s", err)
            if self.stream_connected:
                self.stream_connected = False
                self.stream_disconnects += 1
                self.stream_since = dt_util.utcnow()
                self._apply_rate()
                self.async_update_listeners()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120)

    def _handle_event(self, event: str, raw: str) -> None:
        if event not in STREAM_EVENTS and self.data:
            # not seen yet: log it, and re-read geofences straight away if it looks like a zone change
            _LOGGER.info("Weenect stream event %r not handled: %s", event, raw[:300])
            if "geofence" in event.lower() or "zone" in event.lower():
                self.hass.async_create_task(self.check_geofences())
            return
        if not self.data:
            return
        try:
            payload = json.loads(raw)
        except ValueError:
            return
        tracker = self.data.get(str(payload.get("tracker_id")))
        if tracker is None:
            return
        _LOGGER.debug("Weenect %s event: %s", event, payload)
        self.stream_event_count += 1
        self.stream_last_event = dt_util.utcnow()
        pos = dict(tracker["position"][0]) if tracker.get("position") else {}
        for key in PUSH_FIELDS:
            if key in payload:
                pos[key] = payload[key]
        if event == "offline_tracker" and "is_online" not in payload:
            pos["is_online"] = False
        if "signal" in payload:
            pos["signal"] = payload["signal"]
        if payload.get("server_date"):
            pos["date_server"] = pos["last_message"] = payload["server_date"]
        if payload.get("tracker_date"):
            pos["date_tracker"] = payload["tracker_date"]
        if tracker.get("valid_signal") is not None or "valid_signal" in payload:
            tracker["valid_signal"] = pos.get("valid_signal")
        data = dict(self.data)
        data[str(payload["tracker_id"])] = {**tracker, "position": [pos]}
        self._last_success = time.monotonic()
        # async_set_updated_data also pushes the next safety-net poll back
        self.async_set_updated_data(data)
        self._apply_rate()

    async def watch_geofences(self) -> None:
        """Re-read the geofences every couple of minutes, so a geofence moved in the app is picked up."""
        while True:
            await asyncio.sleep(GEOFENCE_WATCH_SECONDS)
            if self.hass.data.get(f"{DOMAIN}_blocked_until", 0) > time.monotonic():
                continue
            try:
                await self.check_geofences()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Weenect geofence check failed: %s", err)

    async def watch_extras(self) -> None:
        """Every 15 min: today's distance and speeds. Every 6 h: notification settings and contacts."""
        await asyncio.sleep(30)
        settings_next = 0.0
        while True:
            if self.hass.data.get(f"{DOMAIN}_blocked_until", 0) <= time.monotonic():
                try:
                    await self.refresh_history()
                    if time.monotonic() >= settings_next:
                        await self.refresh_settings()
                        settings_next = time.monotonic() + SETTINGS_EVERY
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Weenect history/settings refresh failed: %s", err)
            await asyncio.sleep(HISTORY_EVERY)

    async def history_between(self, tid: str, start, end) -> dict[str, Any]:
        fmt = "%Y-%m-%dT%H:%M:%S.000Z"
        return await self.v5.get_history(
            tid, dt_util.as_utc(start).strftime(fmt), dt_util.as_utc(end).strftime(fmt)
        )

    async def refresh_history(self) -> None:
        """Today's distance (km), top and average speed (km/h) and battery range, since local midnight."""
        now = dt_util.now()
        for tid in list((self.data or {}).keys()):
            try:
                hist = await self.history_between(tid, dt_util.start_of_local_day(), now)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not read Weenect history for %s: %s", tid, err)
                continue
            stats = hist.get("statistics") or {}
            positions = hist.get("positions") or []
            batteries = [p["battery"] for p in positions if isinstance(p.get("battery"), (int, float))]
            self.history[tid] = {
                "distance_km": round((stats.get("distance") or 0) / 1000, 2),
                "speed_max": stats.get("speed_max"),
                "speed_avg": round(stats["speed_avg"], 1) if stats.get("speed_avg") is not None else None,
                "positions": len(positions),
                "battery_high": max(batteries) if batteries else None,
                "battery_low": min(batteries) if batteries else None,
                "updated": now.isoformat(),
            }
        self.async_update_listeners()

    async def refresh_settings(self, tracker_ids=None) -> None:
        for tid in tracker_ids or list((self.data or {}).keys()):
            try:
                self.notif_prefs[tid] = await self.v5.get_notification_prefs(tid)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not read Weenect notification settings for %s: %s", tid, err)
            try:
                raw = await self.v5.get_alert_contacts(tid)
                # names and on/off only: phone numbers and addresses stay out of Home Assistant
                self.alert_contacts[tid] = {
                    "sms": [c.get("name") or f"Contact {c.get('number')}" for c in raw.get("sms") or []],
                    "mail": [c.get("name") or f"Contact {c.get('number')}" for c in raw.get("mail") or []],
                    "buttons": [
                        {"number": b.get("number"), "active": b.get("active"), "message": b.get("message")}
                        for b in raw.get("buttons") or []
                    ],
                }
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not read Weenect contacts for %s: %s", tid, err)
        self.async_update_listeners()

    async def set_notification(self, tid: str, key: str, on: bool) -> None:
        self.notif_prefs[tid] = await self.v5.set_notification_prefs(tid, {key: on}) or {
            **self.notif_prefs.get(tid, {}), key: on
        }
        self.async_update_listeners()

    async def set_deep_sleep_wifi(self, tid: str, on: bool) -> None:
        result = await self.v5.patch_tracker(tid, {"enable_deep_sleep_wifi": on})
        if self.data and tid in self.data:
            self.data[tid]["enable_deep_sleep_wifi"] = result.get("enable_deep_sleep_wifi", on)
        self.async_update_listeners()

    async def check_geofences(self) -> None:
        """Fetch each collar's geofences and apply them only if they changed."""
        changed = False
        for tid in list((self.data or {}).keys()):
            try:
                fences = await self.v5.get_geofences(tid)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not read Weenect geofences for %s: %s", tid, err)
                continue
            if fences == self.geofences.get(tid):
                continue
            old = {g.get("name") for g in self.geofences.get(tid) or []}
            _LOGGER.info(
                "Weenect geofences changed for tracker %s: %s -> %s",
                tid, sorted(old), sorted(g.get("name") for g in fences),
            )
            self.geofences[tid] = fences
            if self.data and tid in self.data:
                self.data[tid]["geofences"] = fences
            self.hass.bus.async_fire(
                f"{DOMAIN}_geofence_changed",
                {"tracker_id": tid, "geofences": [g.get("name") for g in fences]},
            )
            changed = True
        for tid in list((self.data or {}).keys()):
            if await self._read_wifi_zones(tid):
                changed = True
        if changed:
            self.async_update_listeners()

    async def _read_wifi_zones(self, tid: str) -> bool:
        """Re-read the Wi-Fi battery saver zones; True if they changed. The MAC address is left out."""
        try:
            raw = await self.v5.get_wifi_zones(tid)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not read Weenect Wi-Fi zones for %s: %s", tid, err)
            return False
        zones = [
            {
                "id": z.get("id"),
                "name": z.get("name"),
                "latitude": z.get("latitude"),
                "longitude": z.get("longitude"),
                "radius": z.get("radius"),
                "active": z.get("is_active"),
            }
            for z in raw
        ]
        if zones == self.wifi_zones.get(tid):
            return False
        self.wifi_zones[tid] = zones
        if self.data and tid in self.data:
            self.data[tid]["wifi_zones"] = zones
        return True

    async def refresh_geofences(self, tracker_ids=None) -> None:
        """Re-read Weenect geofences (v5) and push them to the entities."""
        for tid in tracker_ids or list((self.data or {}).keys()) or list(self.v4_details.keys()):
            try:
                self.geofences[tid] = await self.v5.get_geofences(tid)
                self.modes[tid] = await self.v5.get_mode(tid)
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("Could not read Weenect geofences/mode for %s: %s", tid, err)
                self.geofences.setdefault(tid, [])  # retried with the next details refresh
                continue
            if self.data and tid in self.data:
                self.data[tid]["geofences"] = self.geofences[tid]
                self.data[tid]["mode"] = self.modes.get(tid)
            await self._read_wifi_zones(tid)
        if self.data:
            self.async_update_listeners()

    async def _refresh_v4_details(self) -> None:
        """Fetch v4 trackers now and then for details v5 doesn't return. Never fails the poll."""
        if time.monotonic() < self._v4_next:
            return
        try:
            self.v4_details = self.transform_data(await self.client.get_trackers())
            self._v4_next = time.monotonic() + V4_DETAILS_EVERY
        except Exception as err:  # noqa: BLE001
            self._v4_next = time.monotonic() + V4_BLOCKED_BACKOFF
            _LOGGER.info("Weenect v4 details unavailable (%s); retrying in %s min", err, V4_BLOCKED_BACKOFF // 60)

    def note_mode(self, tracker_id: str, mode: str) -> None:
        self.modes[tracker_id] = mode
        if self.data and tracker_id in self.data:
            self.data[tracker_id]["mode"] = mode
        self.async_update_listeners()

    def note_update_rate(self, tracker_id: str, rate: str) -> None:
        """Show a rate set from HA straight away (v4 details only refresh every 30 min)."""
        for store in (self.v4_details, self.data or {}):
            if tracker_id in store:
                store[tracker_id]["freq_mode"] = rate
        self.async_update_listeners()

    def _detect_added_and_removed_trackers(self, data: dict[str, Any]) -> None:
        """Detect if trackers were added or removed."""
        added = set(data.keys()) - set(self.data.keys())
        async_dispatcher_send(self.hass, f"{self.config_entry.entry_id}_{TRACKER_ADDED}", added)  # type: ignore

    def _adjust_update_rate(self, data: dict[str, Any]) -> None:
        """Set the update rate to the shortest update rate of all trackers."""
        # poll as often as the fastest collar reports; polling faster only burns the budget
        rates = [self.parse_duration(t.get("last_freq_mode")) for t in data.values()]
        rates = [r for r in rates if r]
        update_rate = min(rates) if rates else timedelta(seconds=DEFAULT_UPDATE_RATE)
        self._collar_rate = update_rate
        self._apply_rate()
        _LOGGER.debug(
            "Collar rate %s, polling in %s (%.1f requests left in budget)",
            update_rate,
            self.update_interval,
            self._tokens,
        )

    @staticmethod
    def transform_data(data: Any) -> dict[str, Any]:
        """Extract trackers from list and put them in a dict by tracker id."""
        result = {}
        for tracker in data["items"]:
            result[str(tracker["id"])] = tracker
        return result

    @staticmethod
    def parse_duration(duration: str | None) -> timedelta | None:
        """Parse a timedelta from a weenect duration."""
        pattern = re.compile(r"^[0-9]+[SMH]$")

        if duration is not None:
            if pattern.match(duration) is not None:
                if duration.endswith("S"):
                    return timedelta(seconds=float(duration[:-1]))
                if duration.endswith("M"):
                    return timedelta(minutes=float(duration[:-1]))
                if duration.endswith("H"):
                    return timedelta(hours=float(duration[:-1]))
        return None


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok: bool = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        if automations := getattr(coordinator, "automations", None):
            automations.stop()

    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
