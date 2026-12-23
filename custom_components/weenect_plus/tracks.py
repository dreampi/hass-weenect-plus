"""Walk tracks for the dashboard map card: /api/weenect_plus/track/{tracker_id}?hours=N (needs HA login)."""

from __future__ import annotations

import time
from datetime import timedelta

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN

CACHE_SECONDS = 60
MAX_HOURS = 72


class TrackView(HomeAssistantView):
    url = "/api/weenect_plus/track/{tracker_id}"
    name = "api:weenect_plus:track"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._cache: dict[tuple[str, int], tuple[float, dict]] = {}

    def _coordinator(self, tracker_id: str):
        for coord in (self.hass.data.get(DOMAIN) or {}).values():
            if hasattr(coord, "history_between") and tracker_id in (coord.data or {}):
                return coord
        return None

    async def get(self, request: web.Request, tracker_id: str) -> web.Response:
        try:
            hours = max(1, min(MAX_HOURS, int(request.query.get("hours", "3"))))
        except ValueError:
            return web.json_response({"error": "bad hours"}, status=400)
        coord = self._coordinator(tracker_id)
        if coord is None:
            return web.json_response({"error": "unknown tracker"}, status=404)
        key = (tracker_id, hours)
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return web.json_response(hit[1])
        now = dt_util.utcnow()
        try:
            hist = await coord.history_between(tracker_id, now - timedelta(hours=hours), now)
        except Exception as err:  # noqa: BLE001
            if hit:
                return web.json_response(hit[1])
            return web.json_response({"error": str(err)[:200]}, status=502)
        points = sorted(
            (
                [p["latitude"], p["longitude"], p.get("server_date"), p.get("speed")]
                for p in hist.get("positions") or []
                if p.get("latitude") is not None and p.get("longitude") is not None
            ),
            key=lambda p: p[2] or "",
        )
        body = {"tracker_id": tracker_id, "hours": hours, "statistics": hist.get("statistics") or {}, "points": points}
        self._cache[key] = (time.monotonic(), body)
        return web.json_response(body)


def register(hass: HomeAssistant) -> None:
    if hass.data.get("weenect_plus_tracks_registered"):
        return
    hass.http.register_view(TrackView(hass))
    hass.data["weenect_plus_tracks_registered"] = True
