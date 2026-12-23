"""Minimal client for Weenect's v5 API (the one my.weenect.com uses).

Used for polling, the live event stream, position history, settings and the ring,
vibrate, flashlight and super live commands (which take a duration on v5).
"""

from __future__ import annotations

import logging
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__package__)

API = "https://api.weenect.com/v5"
EVENTS_URL = f"{API}/user/events"

RING_SECONDS = [1, 3, 5, 10, 30]
VIBRATE_SECONDS = [1, 3, 5, 10, 30]
FLASH_MINUTES = [1, 2, 5, 10, 30]
# 10 and 30 min need Weenect premium
SUPERLIVE_MINUTES = [1, 2, 5, 10, 30]
FLASH_MODES = {"flashing": "wink", "steady": "continuous"}
# v5 update modes and how often the collar reports in each (0 = only on request)
UPDATE_MODES = {"active_plus": 10, "active": 30, "smart": 60, "eco": 300, "eco_plus": 0}


class WeenectV5Error(Exception):
    """A v5 request failed."""

    def __init__(self, status: int, body: Any) -> None:
        super().__init__(status, body)
        self.status = status


class WeenectV5:
    """Logs in lazily and refreshes its token as needed."""

    def __init__(self, session: aiohttp.ClientSession, email: str, password: str) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._access: str | None = None
        self._refresh: str | None = None
        self._expires = 0.0

    async def _raw(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["authorization"] = f"Bearer {token}"
        async with self._session.request(
            method, API + path, json=body, headers=headers, timeout=aiohttp.ClientTimeout(total=20)
        ) as resp:
            text = await resp.text()
            if resp.status >= 400:
                raise WeenectV5Error(resp.status, text[:300])
            return await resp.json(content_type=None) if text else None

    def _store(self, data: dict[str, Any]) -> None:
        self._access = data["access_token"]
        self._refresh = data.get("refresh_token", self._refresh)
        # refresh a minute early, like the web app
        self._expires = time.monotonic() + float(data.get("expires_in", 3600)) - 60

    async def _login(self) -> None:
        self._store(await self._raw("POST", "/auth/login", {"email": self._email, "password": self._password}))

    async def _token(self) -> str:
        if self._access and time.monotonic() < self._expires:
            return self._access
        if self._refresh:
            try:
                self._store(await self._raw("POST", "/auth/refresh", {"refresh_token": self._refresh}))
                return self._access  # type: ignore[return-value]
            except WeenectV5Error as err:
                _LOGGER.debug("Weenect v5 token refresh failed (%s), logging in again", err)
        await self._login()
        return self._access  # type: ignore[return-value]

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        try:
            return await self._raw(method, path, body, await self._token())
        except WeenectV5Error as err:
            if err.status != 401:
                raise
            self._access = None
            self._refresh = None
            return await self._raw(method, path, body, await self._token())

    async def token(self) -> str:
        """A valid access token (for the live event stream)."""
        return await self._token()

    def invalidate(self) -> None:
        self._access = None
        self._refresh = None

    async def _post(self, path: str, body: Any = None) -> Any:
        return await self._call("POST", path, body)

    async def get_trackers(self) -> list[dict[str, Any]]:
        """All trackers with their latest position."""
        return await self._call("GET", "/user/trackers")

    async def get_geofences(self, tracker_id: str) -> list[dict[str, Any]]:
        """The tracker's Weenect geofences (circles Weenect alerts on by itself)."""
        return await self._call("GET", f"/user/tracker/{tracker_id}/geofences") or []

    async def get_wifi_zones(self, tracker_id: str) -> list[dict[str, Any]]:
        """Wi-Fi battery saver zones: circles where the collar rests on a known Wi-Fi network."""
        zones = await self._call("GET", f"/user/tracker/{tracker_id}/wifi-zones") or []
        return zones if isinstance(zones, list) else [zones]

    async def get_history(self, tracker_id: str, start: str, end: str) -> dict[str, Any]:
        """Positions between two ISO times (UTC, ...Z), plus distance (m) and speed (km/h) statistics."""
        return await self._call("GET", f"/geo/tracker/{tracker_id}/history?from={start}&to={end}") or {}

    async def get_tracker(self, tracker_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/user/tracker/{tracker_id}") or {}

    async def patch_tracker(self, tracker_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        """Change tracker settings, e.g. {"enable_deep_sleep_wifi": False}."""
        return await self._call("PATCH", f"/user/tracker/{tracker_id}", fields) or {}

    async def get_notification_prefs(self, tracker_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/user/tracker/{tracker_id}/notifications_preferences") or {}

    async def set_notification_prefs(self, tracker_id: str, fields: dict[str, bool]) -> dict[str, Any]:
        return await self._call("PATCH", f"/user/tracker/{tracker_id}/notifications_preferences", fields) or {}

    async def get_alert_contacts(self, tracker_id: str) -> dict[str, Any]:
        """SOS SMS/mail contacts and the collar's button messages."""
        out: dict[str, Any] = {}
        for key, path in (("sms", "smscontacts"), ("mail", "mailcontact"), ("buttons", "buttons")):
            try:
                out[key] = await self._call("GET", f"/user/tracker/{tracker_id}/{path}") or []
            except WeenectV5Error:
                out[key] = None
        return out

    async def get_mode(self, tracker_id: str) -> str | None:
        return ((await self._call("GET", f"/user/tracker/{tracker_id}/mode")) or {}).get("name")

    async def set_mode(self, tracker_id: str, mode: str) -> None:
        await self._call("PATCH", f"/user/tracker/{tracker_id}/mode", {"name": mode})

    async def refresh_location(self, tracker_id: str) -> None:
        await self._post(f"/user/tracker/{tracker_id}/refresh")

    async def superlive(self, tracker_id: str, minutes: int) -> None:
        await self._post(f"/user/tracker/{tracker_id}/superlive", {"duration": minutes * 60})

    async def superlive_stop(self, tracker_id: str) -> None:
        await self._post(f"/user/tracker/{tracker_id}/superlive/stop")

    async def ring(self, tracker_id: str, seconds: int) -> None:
        await self._post(f"/user/tracker/{tracker_id}/ring", {"duration": seconds})

    async def ring_stop(self, tracker_id: str) -> None:
        await self._post(f"/user/tracker/{tracker_id}/ring/stop")

    async def vibrate(self, tracker_id: str, seconds: int) -> None:
        # the app sends one-second pulses, one per second chosen
        await self._post(
            f"/user/tracker/{tracker_id}/vibrate", {"vibration_duration": 1, "vibration_count": seconds}
        )

    async def vibrate_stop(self, tracker_id: str) -> None:
        await self._post(f"/user/tracker/{tracker_id}/vibrate/stop")

    async def flashlight(self, tracker_id: str, minutes: int, mode: str) -> None:
        await self._post(
            f"/user/tracker/{tracker_id}/light", {"duration": minutes, "mode": FLASH_MODES[mode]}
        )

    async def flashlight_stop(self, tracker_id: str) -> None:
        await self._post(f"/user/tracker/{tracker_id}/light/stop")
