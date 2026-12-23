"""The built-in dog automations, driven through Home Assistant with the Weenect API mocked."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

REX = "1001"


async def _switch(hass, entity_id, on=True):
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


async def _run(hass, seconds):
    """Let real time pass (the alarm's waits use the event loop clock)."""
    await asyncio.sleep(seconds)
    await hass.async_block_till_done()


def _titles(calls):
    return [c.data.get("title") for c in calls]


async def test_entities_created(hass, setup):
    for entity_id in (
        "switch.weenect_plus_walk_mode", "switch.weenect_plus_battery_saver", "switch.weenect_plus_automatic_update_mode",
        "switch.rex_test_escape_alarm", "switch.rex_test_collar_alerts", "binary_sensor.rex_test_escaped",
        "sensor.rex_test_collar_status", "switch.rex_test_airplane_mode_on_wi_fi",
    ):
        assert hass.states.get(entity_id) is not None, entity_id
    assert hass.states.get("switch.rex_test_escape_alarm").state == "off"  # opt-in
    assert hass.states.get("switch.rex_test_collar_alerts").state == "on"
    assert hass.states.get("binary_sensor.rex_test_escaped").state == "off"
    assert hass.states.get("sensor.rex_test_weenect_zone").state == "The Home"


async def test_escaped_sensor_without_alarm(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await collars.outside(REX)
    await _run(hass, 0.1)
    assert hass.states.get("binary_sensor.rex_test_escaped").state == "on"
    v5["superlive"].assert_not_called()  # escape alarm switch is off
    await collars.home(REX)
    assert hass.states.get("binary_sensor.rex_test_escaped").state == "off"


async def test_false_alarm_is_silent(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_escape_alarm")
    await collars.outside(REX)
    await _run(hass, 0.2)
    v5["superlive"].assert_awaited()  # super live straight away
    await collars.home(REX)  # GPS drift corrected inside the false-alarm check
    await _run(hass, 1.2)
    v5["superlive_stop"].assert_awaited()
    assert not notify
    v5["ring"].assert_not_called()


async def test_full_alarm_and_stop(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_escape_alarm")
    await collars.outside(REX)
    await _run(hass, 2.6)  # false-alarm check (1 s) + countdown (1 s) + first ring
    assert "🚨 Rex has escaped" in _titles(notify)
    assert "url" not in notify[0].data["data"]  # no dashboard configured
    actions = [a["action"] for a in notify[0].data["data"]["actions"]]
    assert actions == ["WEENECT_PLUS_WALK", f"WEENECT_PLUS_ALARM_NOW_{REX}"]
    v5["flashlight"].assert_awaited()
    v5["ring"].assert_awaited()
    assert hass.states.get("binary_sensor.rex_test_escaped").attributes["alarm_running"] is True
    await collars.home(REX)
    await _run(hass, 0.5)
    for stop in ("ring_stop", "vibrate_stop", "flashlight_stop", "superlive_stop"):
        v5[stop].assert_awaited()
    assert hass.states.get("binary_sensor.rex_test_escaped").attributes["alarm_running"] is False


async def test_out_with_dogs_action_stops_alarm(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_escape_alarm")
    await collars.outside(REX)
    await _run(hass, 1.3)
    assert notify
    hass.bus.async_fire("mobile_app_notification_action", {"action": "WEENECT_PLUS_WALK"})
    await _run(hass, 0.3)
    assert hass.states.get("switch.weenect_plus_walk_mode").state == "on"
    v5["flashlight_stop"].assert_awaited()  # cancelled during the countdown
    v5["superlive_stop"].assert_awaited()
    v5["ring"].assert_not_called()


async def test_walk_mode_pauses_alarm_and_switches_off_when_back(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_escape_alarm")
    await _switch(hass, "switch.weenect_plus_walk_mode")
    await collars.outside(REX)
    await _run(hass, 1.5)
    v5["superlive"].assert_not_called()
    assert not notify
    await collars.home(REX)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=125))
    await hass.async_block_till_done()
    assert hass.states.get("switch.weenect_plus_walk_mode").state == "off"


async def test_walk_mode_times_out_if_nobody_left(hass, setup):
    _entry, _coord, _v5, notify, _collars = setup
    await _switch(hass, "switch.weenect_plus_walk_mode")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=31))
    await hass.async_block_till_done()
    assert hass.states.get("switch.weenect_plus_walk_mode").state == "off"
    assert "🐕 Walk mode turned off" in _titles(notify)


async def test_offline_during_check_holds_the_alert(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_collar_alerts", on=False)
    await _switch(hass, "switch.rex_test_escape_alarm")
    await collars.outside(REX)
    await _run(hass, 0.2)
    await collars.move(REX, dlat=0.01, online=False)  # drops offline straight after leaving
    await _run(hass, 1.5)
    assert not notify  # held while offline
    await collars.move(REX, dlat=0.01, online=True)  # back online, still out
    await _run(hass, 1.5)
    assert "🚨 Rex has escaped" in _titles(notify)
    await collars.home(REX)
    await _run(hass, 0.5)


async def test_offline_hold_back_inside_is_silent(hass, setup):
    _entry, _coord, v5, notify, collars = setup
    await _switch(hass, "switch.rex_test_collar_alerts", on=False)
    await _switch(hass, "switch.rex_test_escape_alarm")
    await collars.outside(REX)
    await _run(hass, 0.2)
    await collars.move(REX, dlat=0.01, online=False)
    await _run(hass, 1.2)
    await collars.move(REX, 0.0, online=True)  # reconnects inside the geofence
    await _run(hass, 0.5)
    assert not notify
    v5["superlive_stop"].assert_awaited()


async def test_automatic_update_mode(hass, setup):
    _entry, coord, v5, _notify, _collars = setup
    coord.modes = {"1001": "smart", "1002": "smart"}
    await _switch(hass, "switch.weenect_plus_automatic_update_mode")
    v5["set_mode"].assert_not_called()  # already on the home mode
    await _switch(hass, "switch.weenect_plus_walk_mode")
    await _run(hass, 0.1)
    assert {c.args[-1] for c in v5["set_mode"].await_args_list} == {"active"}
    await _switch(hass, "switch.weenect_plus_walk_mode", on=False)
    await _run(hass, 0.1)
    assert v5["set_mode"].await_args_list[-1].args[-1] == "smart"


async def test_collar_offline_alert(hass, setup):
    _entry, coord, _v5, notify, collars = setup
    coord.update_interval = None  # no scheduled poll during the clock jump (it would bring the collar back)
    await collars.move(REX, 0.0, online=False)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
    await hass.async_block_till_done()
    offline = [c for c in notify if c.data.get("title") == "⚠️ Rex's collar is offline"]
    assert offline and "out of GSM network" in offline[0].data["message"]
    await collars.home(REX)
    assert "✅ Rex's collar is back online" in _titles(notify)
