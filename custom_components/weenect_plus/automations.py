"""Built-in dog automations, all driven by the Weenect geofences set up in the Weenect app.

Per collar
- Escaped: outside every Weenect geofence on the collar for `escape_delay` seconds.
- Escape alarm (switch): super live at once; if the dog is still out after `false_alarm_seconds`, notify the
  phones and flash the light through a `countdown_seconds` countdown, then alternate ring and buzz (light and
  super live renewed every 30 min) until the dog is back inside a geofence or walk mode is turned on.
  If the collar drops offline during the false-alarm check, nobody is told until it reconnects and is still out.
- Collar alerts (switch): offline for `offline_alert_minutes` (and back online), low battery.

Per account
- Walk mode (switch): pauses the escape alarms and puts the collars on the walk update mode. Turns itself off
  2 min after every dog is back inside, or after `walk_timeout_minutes` if no dog ever left.
- Battery saver (switch): eco update mode; turns itself off once every dog is back inside.
- Automatic update mode (switch): home mode inside, walk mode on walks, eco with battery saver.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .const import (
    ACTION_ALARM_NOW,
    ACTION_WALK,
    CONF_COUNTDOWN,
    CONF_ESCALATE_MINUTES,
    CONF_ESCAPE_DELAY,
    CONF_FALSE_ALARM,
    CONF_HOME_MODE,
    CONF_LOW_BATTERY,
    CONF_NOTIFY_TARGETS,
    CONF_NOTIFY_URL,
    CONF_OFFLINE_MINUTES,
    CONF_WALK_MODE,
    CONF_WALK_TIMEOUT,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .geo import OUTSIDE, zone_of

_LOGGER = logging.getLogger(__name__)

COMMAND_GAP = 3  # s between collar commands; Weenect drops commands sent at the same moment
BACK_HOME_SETTLE = 120  # s every dog must be back inside before walk mode / battery saver switch off
MODE_AFTER_ALARM = 13  # s after the alarm stops before changing the update mode (lands after the stop commands)
OFFLINE_HOLD = 3600  # s to wait for an offline collar during the false-alarm check
SUPERLIVE_MINUTES = 30
FLASH_DELAY = 5  # s after super live before the countdown light (Weenect drops simultaneous commands)
RING_SECONDS = 30  # each ring / buzz burst
BURST_GAP = 5  # s pause after each burst
ONLINE_SETTLE = 20  # s for a fresh position after an offline collar reconnects


def signal(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_automations"


class DogAutomations:
    """State and logic for the built-in automations of one Weenect account (config entry)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        # switches (restored by the switch entities at startup)
        self.escape_enabled: dict[str, bool] = {}
        self.alerts_enabled: dict[str, bool] = {}
        self.walk_mode = False
        self.battery_saver = False
        self.auto_mode = False
        # per collar state
        self.zone: dict[str, str | None] = {}
        self.escaped: dict[str, bool] = {}
        self.alarm_since: dict[str, float] = {}
        self._escape_timer: dict[str, CALLBACK_TYPE] = {}
        self._alarm: dict[str, asyncio.Task] = {}
        self._alarm_now: dict[str, bool] = {}
        self._changed: dict[str, asyncio.Event] = {}
        self._online: dict[str, bool] = {}
        self._offline_timer: dict[str, CALLBACK_TYPE] = {}
        self._offline_alerted: dict[str, bool] = {}
        self._battery_alerted: dict[str, bool] = {}
        self._walk_timer: CALLBACK_TYPE | None = None
        self._settle_timer: CALLBACK_TYPE | None = None
        self._mode_timer: dict[str, CALLBACK_TYPE] = {}
        self._unsubs: list[Callable[[], None]] = []

    # ---------------------------------------------------------------- setup

    @property
    def options(self) -> dict[str, Any]:
        return {**DEFAULT_OPTIONS, **self.entry.options}

    def start(self) -> None:
        self._unsubs.append(self.coordinator.async_add_listener(self._on_update))
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._on_action))
        self._on_update()

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        for timer in [*self._escape_timer.values(), *self._offline_timer.values(), *self._mode_timer.values(),
                      self._walk_timer, self._settle_timer]:
            if timer:
                timer()
        for task in self._alarm.values():
            task.cancel()

    def _push(self) -> None:
        async_dispatcher_send(self.hass, signal(self.entry.entry_id))

    def _poke(self, tid: str) -> None:
        self._changed.setdefault(tid, asyncio.Event()).set()

    def _poke_all(self) -> None:
        for tid in list(self._changed):
            self._poke(tid)

    def name(self, tid: str) -> str:
        full = str((self.coordinator.data.get(tid) or {}).get("name") or tid)
        return full.split(" ")[0]

    def trackers(self) -> list[str]:
        return list((self.coordinator.data or {}).keys())

    def online(self, tid: str) -> bool:
        pos = ((self.coordinator.data.get(tid) or {}).get("position") or [{}])[0]
        return bool(pos.get("is_online"))

    # ---------------------------------------------------------------- collar updates

    @callback
    def _on_update(self) -> None:
        for tid in self.trackers():
            self._check_zone(tid)
            self._check_online(tid)
            self._check_battery(tid)
        self._push()

    def _check_zone(self, tid: str) -> None:
        zone = zone_of(self.coordinator.data.get(tid) or {})
        if zone is None:
            return  # position unknown (collar offline): keep the last answer
        self.zone[tid] = zone
        if zone == OUTSIDE:
            if not self.escaped.get(tid) and tid not in self._escape_timer:
                self._escape_timer[tid] = async_call_later(
                    self.hass, self.options[CONF_ESCAPE_DELAY], callback(lambda _now, t=tid: self._escape_delay_done(t))
                )
            return
        # inside a geofence, or no geofence set on this collar: not escaped, straight away
        if timer := self._escape_timer.pop(tid, None):
            timer()
        if self.escaped.get(tid):
            self._set_escaped(tid, False)

    @callback
    def _escape_delay_done(self, tid: str) -> None:
        self._escape_timer.pop(tid, None)
        if self.zone.get(tid) == OUTSIDE:
            self._set_escaped(tid, True)

    def _set_escaped(self, tid: str, value: bool) -> None:
        self.escaped[tid] = value
        _LOGGER.info("%s %s", self.name(tid), "is outside every Weenect geofence" if value else "is back inside")
        self._poke(tid)
        self._push()
        if value:
            self._maybe_start_alarm(tid)
        else:
            self._schedule_settle_check()
            self._schedule_mode(tid, MODE_AFTER_ALARM)

    def _check_online(self, tid: str) -> None:
        online = self.online(tid)
        was = self._online.get(tid)
        self._online[tid] = online
        if was is None or was == online:
            return
        self._poke(tid)
        if not online:
            minutes = self.options[CONF_OFFLINE_MINUTES]
            self._offline_timer[tid] = async_call_later(
                self.hass, minutes * 60, callback(lambda _now, t=tid: self._offline_alert(t))
            )
        else:
            if timer := self._offline_timer.pop(tid, None):
                timer()
            if self._offline_alerted.pop(tid, False) and self.alerts_enabled.get(tid):
                battery = self._battery(tid)
                extra = f" (battery {battery}%)" if battery is not None else ""
                self._notify(f"✅ {self.name(tid)}'s collar is back online",
                             f"{self.name(tid)}'s collar is connected again{extra}.", tag=f"collar-{tid}")

    @callback
    def _offline_alert(self, tid: str) -> None:
        self._offline_timer.pop(tid, None)
        if self.online(tid) or not self.alerts_enabled.get(tid):
            return
        self._offline_alerted[tid] = True
        reason = ((self.coordinator.data.get(tid) or {}).get("position") or [{}])[0].get("off_reason")
        why = {"ALM-TIMEOUT": "out of GSM network", "ALM-OFF-BAT": "out of battery", "ALM-OFF": "switched off"}.get(
            reason or "", "out of signal, switched off or out of battery"
        )
        self._notify(f"⚠️ {self.name(tid)}'s collar is offline",
                     f"{self.name(tid)}'s collar has been offline for {self.options[CONF_OFFLINE_MINUTES]} minutes "
                     f"({why}). Escape alerts won't work for {self.name(tid)} until it's back.", tag=f"collar-{tid}")

    def _battery(self, tid: str) -> int | None:
        value = ((self.coordinator.data.get(tid) or {}).get("position") or [{}])[0].get("battery")
        return int(value) if isinstance(value, (int, float)) else None

    def _check_battery(self, tid: str) -> None:
        threshold = self.options[CONF_LOW_BATTERY]
        battery = self._battery(tid)
        if not threshold or battery is None or not self.online(tid):
            return
        if battery > threshold + 5:
            self._battery_alerted[tid] = False
        elif battery <= threshold and not self._battery_alerted.get(tid) and self.alerts_enabled.get(tid):
            self._battery_alerted[tid] = True
            self._notify(f"🔋 {self.name(tid)}'s collar battery is low",
                         f"{self.name(tid)}'s collar is at {battery}%. Charge it soon: tracking and escape "
                         f"alerts stop when it runs out.", tag=f"battery-{tid}")

    # ---------------------------------------------------------------- switches

    def set_escape_enabled(self, tid: str, on: bool) -> None:
        self.escape_enabled[tid] = on
        self._poke(tid)
        if on:
            self._maybe_start_alarm(tid)
        self._push()

    def set_alerts_enabled(self, tid: str, on: bool) -> None:
        self.alerts_enabled[tid] = on
        self._push()

    def set_walk_mode(self, on: bool) -> None:
        if on == self.walk_mode:
            return
        self.walk_mode = on
        if self._walk_timer:
            self._walk_timer()
            self._walk_timer = None
        if on:
            self._walk_timer = async_call_later(
                self.hass, self.options[CONF_WALK_TIMEOUT] * 60, callback(lambda _now: self._walk_timeout())
            )
        self._poke_all()
        for tid in self.trackers():
            if not on:
                self._maybe_start_alarm(tid)
            self._schedule_mode(tid, 0)
        self._push()

    def set_battery_saver(self, on: bool) -> None:
        self.battery_saver = on
        for tid in self.trackers():
            self._schedule_mode(tid, 0)
        self._push()

    def set_auto_mode(self, on: bool) -> None:
        self.auto_mode = on
        if on:
            for tid in self.trackers():
                self._schedule_mode(tid, 0)
        self._push()

    @callback
    def _walk_timeout(self) -> None:
        self._walk_timer = None
        if self.walk_mode and not self._any_out():
            self.set_walk_mode(False)
            self._notify("🐕 Walk mode turned off",
                         f"It was on for {self.options[CONF_WALK_TIMEOUT]} minutes but no dog left its "
                         f"Weenect geofence, so escape alerts are back on.", tag="walk-mode")

    def _any_out(self) -> bool:
        """True if any collar that is online counts as escaped (offline collars don't hold things on)."""
        return any(self.escaped.get(t) and self.online(t) for t in self.trackers())

    def _schedule_settle_check(self) -> None:
        if self._settle_timer:
            self._settle_timer()
        self._settle_timer = async_call_later(self.hass, BACK_HOME_SETTLE, callback(lambda _now: self._settled()))

    @callback
    def _settled(self) -> None:
        self._settle_timer = None
        if self._any_out():
            return
        if self.walk_mode:
            self.set_walk_mode(False)
        if self.battery_saver:
            self.set_battery_saver(False)

    # ---------------------------------------------------------------- update mode

    def _schedule_mode(self, tid: str, delay: float) -> None:
        if not self.auto_mode:
            return
        if timer := self._mode_timer.pop(tid, None):
            timer()
        self._mode_timer[tid] = async_call_later(
            self.hass, delay, callback(lambda _now, t=tid: self.hass.async_create_task(self._apply_mode(t)))
        )

    def desired_mode(self, tid: str) -> str | None:
        if tid in self._alarm and not self._alarm[tid].done():
            return None  # the alarm runs super live; don't touch the mode
        if self.walk_mode:
            return self.options[CONF_WALK_MODE]
        if self.battery_saver:
            return "eco"
        if self.escaped.get(tid):
            return None
        return self.options[CONF_HOME_MODE]

    async def _apply_mode(self, tid: str) -> None:
        self._mode_timer.pop(tid, None)
        mode = self.desired_mode(tid)
        if not mode or not self.auto_mode or self.coordinator.modes.get(tid) == mode:
            return  # nothing to do, or the collar is already on that mode
        try:
            await self.coordinator.v5.set_mode(tid, mode)
            self.coordinator.note_mode(tid, mode)
            _LOGGER.info("%s's collar set to %s mode", self.name(tid), mode)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not set %s's collar to %s mode: %s", self.name(tid), mode, err)

    # ---------------------------------------------------------------- escape alarm

    def _stopped(self, tid: str) -> bool:
        return not self.escaped.get(tid) or self.walk_mode or not self.escape_enabled.get(tid)

    def _maybe_start_alarm(self, tid: str) -> None:
        if self._stopped(tid) or (tid in self._alarm and not self._alarm[tid].done()):
            return
        self._alarm_now[tid] = False
        self._alarm[tid] = self.entry.async_create_background_task(
            self.hass, self._run_alarm(tid), f"{DOMAIN} escape alarm {tid}"
        )

    async def _wait(self, tid: str, seconds: float, done: Callable[[], bool]) -> bool:
        """Wait up to `seconds` for `done()`; True if it happened."""
        deadline = time.monotonic() + seconds
        event = self._changed.setdefault(tid, asyncio.Event())
        while not done():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            event.clear()
            try:
                await asyncio.wait_for(event.wait(), remaining)
            except TimeoutError:
                pass
        return True

    async def _cmd(self, what: str, call) -> None:
        try:
            await call
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Escape alarm: %s failed: %s", what, err)

    async def _run_alarm(self, tid: str) -> None:
        v5, dog, opts = self.coordinator.v5, self.name(tid), self.options
        stopped = lambda: self._stopped(tid)  # noqa: E731
        self.alarm_since[tid] = time.monotonic()
        self._push()
        try:
            # 1. fast tracking at once; super live's better fixes also settle GPS drift near the geofence edge
            await self._cmd("super live", v5.superlive(tid, SUPERLIVE_MINUTES))
            live_until = time.monotonic() + SUPERLIVE_MINUTES * 60

            # 2. false-alarm check: back inside (or walk mode) in this time = say nothing
            await self._wait(tid, opts[CONF_FALSE_ALARM], lambda: stopped() or not self.online(tid))
            if not stopped() and not self.online(tid):
                # dropped offline straight after leaving: usually drift plus a lost connection. Wait for it.
                _LOGGER.info("Escape alarm: %s's collar went offline; waiting for it before alerting", dog)
                await self._wait(tid, OFFLINE_HOLD, lambda: stopped() or self.online(tid))
                if not self.online(tid) and not stopped():
                    return  # still offline after an hour: the collar alerts cover it
                await self._wait(tid, ONLINE_SETTLE, stopped)  # let a fresh position arrive
            if stopped():
                await self._cmd("stop super live", v5.superlive_stop(tid))
                return

            # 3. tell everyone, flash the light through the countdown
            countdown = opts[CONF_COUNTDOWN]
            self._notify(
                f"🚨 {dog} has escaped",
                f"Alarm starts in {countdown} seconds. Hold this notification and tap \"Out with dogs\" "
                f"if {dog} is with you.",
                tag=f"escape-{tid}",
                urgent=True,
                actions=[
                    {"action": ACTION_WALK, "title": "Out with dogs"},
                    {"action": f"{ACTION_ALARM_NOW}{tid}", "title": "Sound alarm now", "destructive": True},
                ],
            )
            await asyncio.sleep(FLASH_DELAY)
            await self._cmd("flashlight", v5.flashlight(tid, max(1, math.ceil(countdown / 60)), "flashing"))
            await self._wait(tid, countdown, lambda: stopped() or self._alarm_now.get(tid, False))
            if stopped():
                await self._cmd("flashlight off", v5.flashlight_stop(tid))
                await asyncio.sleep(COMMAND_GAP)
                await self._cmd("stop super live", v5.superlive_stop(tid))
                self._clear(f"escape-{tid}")
                return

            # 4. ring and buzz until back; light and super live renewed every 30 min; escalate once
            light_until = 0.0
            escalated = False
            started = time.monotonic()
            while not stopped():
                now = time.monotonic()
                if now >= light_until:
                    await self._cmd("flashlight", v5.flashlight(tid, 30, "flashing"))
                    light_until = now + 29 * 60
                    await asyncio.sleep(COMMAND_GAP)
                if now >= live_until - 60:
                    await self._cmd("super live", v5.superlive(tid, SUPERLIVE_MINUTES))
                    live_until = now + SUPERLIVE_MINUTES * 60
                    await asyncio.sleep(COMMAND_GAP)
                minutes = opts[CONF_ESCALATE_MINUTES]
                if minutes and not escalated and now - started >= minutes * 60:
                    escalated = True
                    self._notify(f"🚨 {dog} is still out", f"{dog} has been outside the Weenect geofence for "
                                 f"{minutes} minutes and the alarm is still sounding.", tag=f"escape-{tid}",
                                 critical=True)
                await self._cmd("ring", v5.ring(tid, RING_SECONDS))
                if await self._wait(tid, RING_SECONDS + BURST_GAP, stopped):
                    break
                await self._cmd("vibrate", v5.vibrate(tid, RING_SECONDS))
                await self._wait(tid, RING_SECONDS + BURST_GAP, stopped)

            # 5. back (or walk mode): stop everything, quickest first
            await self._cmd("stop ring", v5.ring_stop(tid))
            await asyncio.sleep(COMMAND_GAP)
            await self._cmd("stop vibrate", v5.vibrate_stop(tid))
            await asyncio.sleep(COMMAND_GAP)
            await self._cmd("flashlight off", v5.flashlight_stop(tid))
            await asyncio.sleep(COMMAND_GAP)
            await self._cmd("stop super live", v5.superlive_stop(tid))
            self._clear(f"escape-{tid}")
        finally:
            self.alarm_since.pop(tid, None)
            self._push()
            self._schedule_mode(tid, 1)

    # ---------------------------------------------------------------- notifications

    @callback
    def _on_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action == ACTION_WALK:
            self.set_walk_mode(True)
        elif action.startswith(ACTION_ALARM_NOW):
            tid = action[len(ACTION_ALARM_NOW):]
            if tid in self.trackers():
                self._alarm_now[tid] = True
                self._poke(tid)

    def notify_targets(self) -> list[str]:
        targets = self.options[CONF_NOTIFY_TARGETS]
        if targets:
            return [t.removeprefix("notify.") for t in targets]
        # default: every phone with the Home Assistant app
        return sorted(s for s in self.hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))

    def _notify(self, title: str, message: str, tag: str, urgent: bool = False, critical: bool = False,
                actions: list[dict] | None = None) -> None:
        data: dict[str, Any] = {"tag": tag}
        if url := self.options.get(CONF_NOTIFY_URL):
            data["url"] = data["clickAction"] = url  # iOS / Android: open this dashboard when tapped
        if actions:
            data["actions"] = actions
        if critical:
            data["push"] = {"sound": {"name": "default", "critical": 1, "volume": 1.0}}
            data["ttl"], data["priority"], data["channel"] = 0, "high", "alarm_stream"
        elif urgent:
            data["push"] = {"interruption-level": "time-sensitive"}
            data["ttl"], data["priority"] = 0, "high"
        for target in self.notify_targets():
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "notify", target, {"title": title, "message": message, "data": data}, blocking=False
                )
            )

    def _clear(self, tag: str) -> None:
        for target in self.notify_targets():
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "notify", target, {"message": "clear_notification", "data": {"tag": tag}}, blocking=False
                )
            )
