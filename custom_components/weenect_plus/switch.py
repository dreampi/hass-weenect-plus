"""Switches: the built-in dog automations, Wi-Fi airplane mode and Weenect's own notification settings."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .automations import signal
from .const import DOMAIN, NAME, TRACKER_ADDED
from .entity import WeenectEntity

# per collar automation switches: key -> (name, icon, default for a new install, setter)
DOG_AUTOMATIONS = {
    "escape_alarm": ("Escape Alarm", "mdi:dog-side", False, "set_escape_enabled"),
    "collar_alerts": ("Collar Alerts", "mdi:bell-alert", True, "set_alerts_enabled"),
}
# account automation switches
HUB_AUTOMATIONS = {
    "walk_mode": ("Walk Mode", "mdi:walk", False, "set_walk_mode"),
    "battery_saver": ("Battery Saver", "mdi:battery-heart-variant", False, "set_battery_saver"),
    "auto_mode": ("Automatic Update Mode", "mdi:refresh-auto", False, "set_auto_mode"),
}

DEEP_SLEEP_DESCRIPTION = SwitchEntityDescription(
    key="enable_deep_sleep_wifi",
    name="Airplane Mode on Wi-Fi",
    icon="mdi:airplane",
    entity_category=EntityCategory.CONFIG,
)

# Weenect notification settings: (category key, label) x (channel key, label); app ones on by default
CATEGORIES = (
    ("area", "Zone"), ("battery", "Battery"), ("wifi_zone", "Wi-Fi Zone"), ("sos", "SOS"), ("button", "Button"),
)
CHANNELS = (("appli", "App"), ("mail", "Email"), ("sms", "SMS"))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    @callback
    def add(added: list[str]) -> None:
        entities: list = []
        for tid in added:
            for key, (name, icon, default, setter) in DOG_AUTOMATIONS.items():
                entities.append(
                    DogAutomationSwitch(
                        coordinator, tid, SwitchEntityDescription(key=key, name=name, icon=icon), default, setter
                    )
                )
            entities.append(WeenectDeepSleepSwitch(coordinator, tid, DEEP_SLEEP_DESCRIPTION))
            for cat, cat_label in CATEGORIES:
                for chan, chan_label in CHANNELS:
                    entities.append(
                        WeenectNotificationSwitch(
                            coordinator,
                            tid,
                            SwitchEntityDescription(
                                key=f"{cat}_{chan}_notification",
                                name=f"Weenect {cat_label} Alerts by {chan_label}",
                                icon="mdi:bell-cog",
                                entity_category=EntityCategory.CONFIG,
                                entity_registry_enabled_default=(chan == "appli"),
                            ),
                        )
                    )
        async_add_entities(entities)

    entry.async_on_unload(async_dispatcher_connect(hass, f"{entry.entry_id}_{TRACKER_ADDED}", add))
    async_add_entities(
        [HubAutomationSwitch(coordinator, entry, key, *spec) for key, spec in HUB_AUTOMATIONS.items()]
    )
    if coordinator.data:
        add(list(coordinator.data))


class WeenectDeepSleepSwitch(WeenectEntity, SwitchEntity):
    """Let the collar go into airplane mode (deep sleep) while it rests on a Wi-Fi battery saver zone."""

    @property
    def is_on(self) -> bool | None:
        value = (self.coordinator.data.get(self.id) or {}).get("enable_deep_sleep_wifi")
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.set_deep_sleep_wifi(self.id, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.set_deep_sleep_wifi(self.id, False)


class WeenectNotificationSwitch(WeenectEntity, SwitchEntity):
    """One of Weenect's own alert settings (sent by Weenect, not Home Assistant)."""

    @property
    def available(self) -> bool:
        return super().available and self.entity_description.key in self.coordinator.notif_prefs.get(self.id, {})

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.notif_prefs.get(self.id, {}).get(self.entity_description.key)

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.set_notification(self.id, self.entity_description.key, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.set_notification(self.id, self.entity_description.key, False)


class DogAutomationSwitch(WeenectEntity, SwitchEntity, RestoreEntity):
    """Turns one of a collar's built-in automations on or off (remembered across restarts)."""

    def __init__(self, coordinator, tid, description, default: bool, setter: str) -> None:
        super().__init__(coordinator, tid, description)
        self._default = default
        self._setter = setter
        self._attr_is_on = default

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._attr_is_on = (last.state == "on") if last and last.state in ("on", "off") else self._default
        getattr(self.coordinator.automations, self._setter)(self.id, self._attr_is_on)
        self.async_on_remove(
            async_dispatcher_connect(self.hass, signal(self.coordinator.config_entry.entry_id), self.async_write_ha_state)
        )

    async def async_turn_on(self, **kwargs) -> None:
        self._attr_is_on = True
        getattr(self.coordinator.automations, self._setter)(self.id, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self._attr_is_on = False
        getattr(self.coordinator.automations, self._setter)(self.id, False)
        self.async_write_ha_state()


class HubAutomationSwitch(SwitchEntity, RestoreEntity):
    """An account-wide automation switch (walk mode, battery saver, automatic update mode)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key: str, name: str, icon: str, default: bool, setter: str) -> None:
        self.coordinator = coordinator
        self._key = key
        self._default = default
        self._setter = setter
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=NAME, manufacturer="Weenect", model="Dog automations"
        )

    @property
    def is_on(self) -> bool:
        return bool(getattr(self.coordinator.automations, self._key))

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        on = (last.state == "on") if last and last.state in ("on", "off") else self._default
        getattr(self.coordinator.automations, self._setter)(on)
        # walk mode and battery saver also switch themselves off; follow those changes
        self.async_on_remove(
            async_dispatcher_connect(self.hass, signal(self.coordinator.config_entry.entry_id), self.async_write_ha_state)
        )

    async def async_turn_on(self, **kwargs) -> None:
        getattr(self.coordinator.automations, self._setter)(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        getattr(self.coordinator.automations, self._setter)(False)
        self.async_write_ha_state()
