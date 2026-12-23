"""Shared fixtures: a Weenect Plus entry set up from a sanitized tracker snapshot, with the Weenect API mocked."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.weenect_plus import automations
from custom_components.weenect_plus.const import DOMAIN

pytest_plugins = "pytest_homeassistant_custom_component"

TRACKERS = json.loads((Path(__file__).parent / "fixtures" / "trackers.json").read_text())
V5_METHODS = (
    "superlive", "superlive_stop", "ring", "ring_stop", "vibrate", "vibrate_stop", "flashlight",
    "flashlight_stop", "set_mode", "get_geofences", "get_wifi_zones", "get_mode", "get_history",
    "get_notification_prefs", "get_alert_contacts", "patch_tracker", "set_notification_prefs",
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fast_alarm(monkeypatch):
    """Shrink the alarm's fixed waits so a full alarm runs in about a second."""
    for name, value in {"COMMAND_GAP": 0, "FLASH_DELAY": 0, "RING_SECONDS": 0.2, "BURST_GAP": 0,
                        "ONLINE_SETTLE": 0.1, "MODE_AFTER_ALARM": 0}.items():
        monkeypatch.setattr(automations, name, value)


class Collars:
    """Moves the fake collars and pushes the change to the coordinator, like the live stream does."""

    def __init__(self, hass, coordinator):
        self.hass = hass
        self.coordinator = coordinator

    def pos(self, tid):
        return self.coordinator.data[tid]["position"][0]

    async def move(self, tid, dlat=0.0, online=True):
        data = copy.deepcopy(self.coordinator.data)
        pos = data[tid]["position"][0]
        pos["latitude"] = TRACKERS[tid]["position"][0]["latitude"] + dlat
        pos["geofence_name"] = None
        pos["is_online"] = online
        pos["off_reason"] = None if online else "ALM-TIMEOUT"
        self.coordinator.async_set_updated_data(data)
        await self.hass.async_block_till_done()

    async def outside(self, tid):
        await self.move(tid, dlat=0.01)  # about 1 km north

    async def home(self, tid):
        await self.move(tid, 0.0)


@pytest.fixture
async def setup(hass):
    """Set up the integration; returns (entry, coordinator, v5 mocks, notify calls, collars)."""
    notify_calls = async_mock_service(hass, "notify", "mobile_app_test_phone")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "test@example.com", "password": "x"},
        options={"escape_delay": 0, "false_alarm_seconds": 1, "countdown_seconds": 1, "escalate_minutes": 0},
    )
    entry.add_to_hass(hass)
    mocks = {m: AsyncMock(return_value={} if m.startswith(("get_h", "get_n", "get_a", "patch", "set_n")) else None)
             for m in V5_METHODS}
    mocks["get_geofences"].return_value = TRACKERS["1001"]["geofences"]
    mocks["get_wifi_zones"].return_value = []
    noop = AsyncMock(return_value=None)
    with (
        patch.multiple("custom_components.weenect_plus.api_v5.WeenectV5", **mocks),
        patch("custom_components.weenect_plus.WeenectDataUpdateCoordinator._async_update_data",
              AsyncMock(return_value=copy.deepcopy(TRACKERS))),
        patch("custom_components.weenect_plus.WeenectDataUpdateCoordinator.stream_events", noop),
        patch("custom_components.weenect_plus.WeenectDataUpdateCoordinator.watch_geofences", noop),
        patch("custom_components.weenect_plus.WeenectDataUpdateCoordinator.watch_extras", noop),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]
        yield entry, coordinator, mocks, notify_calls, Collars(hass, coordinator)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


@pytest.fixture
def mock_bluetooth_adapters():
    """Not used here; the harness's own version breaks with some habluetooth releases."""
    yield
