"""Map tile relay for the dashboard map card (local addition).

Serves OpenStreetMap tiles from Home Assistant's own address at /api/weenect_plus/tiles/{z}/{x}/{y}.png,
so the map works on networks whose web filter blocks tile.openstreetmap.org. Tiles are cached on disk
for a week, which also keeps requests to OSM low (per their tile usage policy).
"""

from __future__ import annotations

import logging
import os
import time

import aiohttp
from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__package__)

UPSTREAM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "HomeAssistant-weenect_plus/0.1 (cached tile relay for one home dashboard)"
MAX_ZOOM = 19
CACHE_SECONDS = 7 * 24 * 3600


class TileView(HomeAssistantView):
    """Map images can't send HA's login token, so this view is open; it only ever returns OSM tiles."""

    url = "/api/weenect_plus/tiles/{z}/{x}/{y}.png"
    name = "api:weenect_plus:tiles"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._dir = hass.config.path(".cache", "map_tiles")

    async def get(self, request: web.Request, z: str, x: str, y: str) -> web.Response:
        try:
            zi, xi, yi = int(z), int(x), int(y)
        except ValueError:
            return web.Response(status=400)
        if not (0 <= zi <= MAX_ZOOM and 0 <= xi < 2**zi and 0 <= yi < 2**zi):
            return web.Response(status=404)
        path = os.path.join(self._dir, str(zi), str(xi), f"{yi}.png")
        data = await self._hass.async_add_executor_job(_read_fresh, path)
        if data is None:
            try:
                session = async_get_clientsession(self._hass)
                async with session.get(
                    UPSTREAM.format(z=zi, x=xi, y=yi),
                    headers={"User-Agent": USER_AGENT},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status != 200:
                        return web.Response(status=resp.status)
                    data = await resp.read()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Tile %s/%s/%s failed: %s", zi, xi, yi, err)
                # fall back to a stale copy if there is one
                data = await self._hass.async_add_executor_job(_read_any, path)
                if data is None:
                    return web.Response(status=502)
            else:
                await self._hass.async_add_executor_job(_write, path, data)
        return web.Response(
            body=data, content_type="image/png", headers={"Cache-Control": "public, max-age=86400"}
        )


def _read_fresh(path: str) -> bytes | None:
    try:
        if time.time() - os.path.getmtime(path) > CACHE_SECONDS:
            return None
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _read_any(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def register(hass: HomeAssistant) -> None:
    """Register the view once per HA run."""
    if hass.data.get("weenect_plus_tiles_registered"):
        return
    hass.http.register_view(TileView(hass))
    hass.data["weenect_plus_tiles_registered"] = True
