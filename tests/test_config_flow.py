"""Setup and settings screens."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.weenect_plus.const import DOMAIN


async def test_user_flow_creates_entry(hass):
    with (
        patch("custom_components.weenect_plus.config_flow.WeenectV5.token", AsyncMock(return_value="t")),
        patch("custom_components.weenect_plus.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "test@example.com", "password": "pw"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["username"] == "test@example.com"


async def test_user_flow_bad_login(hass):
    with patch("custom_components.weenect_plus.config_flow.WeenectV5.token", AsyncMock(side_effect=Exception("401"))):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "test@example.com", "password": "bad"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "auth"}


async def test_options_flow(hass, setup):
    entry = setup[0]
    with patch("custom_components.weenect_plus.async_reload_entry", AsyncMock()):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "notify_targets": ["notify.mobile_app_test_phone"], "notify_url": "/map/map", "escape_delay": 20, "false_alarm_seconds": 45,
                "countdown_seconds": 60, "escalate_minutes": 10, "home_mode": "smart", "walk_mode": "active",
                "walk_timeout_minutes": 30, "offline_alert_minutes": 5, "low_battery_percent": 20,
                "map_tile_relay": False,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["escape_delay"] == 20
    assert entry.options["notify_url"] == "/map/map"
    assert hass.data[DOMAIN][entry.entry_id].automations.notify_targets() == ["mobile_app_test_phone"]
