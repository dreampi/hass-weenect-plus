"""Binary_sensor platform for weenect."""

from __future__ import annotations


from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .automations import signal
from .const import DOMAIN, TRACKER_ADDED
from .entity import WeenectEntity

BINARY_SENSOR_ENTITY_DESCRIPTIONS: tuple[BinarySensorEntityDescription, ...] = (
    BinarySensorEntityDescription(
        name="Valid Signal",
        key="valid_signal",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BinarySensorEntityDescription(
        name="Is Online",
        key="is_online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BinarySensorEntityDescription(
        name="Charging",
        key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BinarySensorEntityDescription(
        name="Deep Sleep",
        key="is_in_deep_sleep",
        icon="mdi:sleep",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(hass, config_entry: ConfigEntry, async_add_entities):
    """Set up the weenect binary_sensors."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]

    @callback
    def async_add_binary_sensors(
        added: list[str],
    ) -> None:
        """Add binary_sensors callback."""

        sensors: list = []
        for tracker_id in added:
            for binary_sensor_description in BINARY_SENSOR_ENTITY_DESCRIPTIONS:
                sensors.append(WeenectBinarySensor(coordinator, tracker_id, binary_sensor_description))
            sensors.append(WeenectEscapedSensor(coordinator, tracker_id, ESCAPED_DESCRIPTION))

        async_add_entities(sensors, True)

    unsub_dispatcher = async_dispatcher_connect(
        hass,
        f"{config_entry.entry_id}_{TRACKER_ADDED}",
        async_add_binary_sensors,
    )
    config_entry.async_on_unload(unsub_dispatcher)
    if len(coordinator.data) > 0:
        async_add_binary_sensors(list(coordinator.data))
    async_add_entities([WeenectLiveStreamSensor(coordinator, config_entry.entry_id)])


class WeenectBinarySensor(WeenectEntity, BinarySensorEntity):
    """weenect binary_sensor."""

    def __init__(
        self,
        coordinator: DataUpdateCoordinator,
        tracker_id: str,
        entity_description: BinarySensorEntityDescription,
    ):
        super().__init__(coordinator, tracker_id, entity_description)

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if self.entity_description.key in ["valid_signal"]:
            return (
                super().available
                and bool(self.coordinator.data[self.id]["position"])
                and bool(self.coordinator.data[self.id]["position"][0]["is_online"])
            )
        return super().available and bool(self.coordinator.data[self.id]["position"])

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is on."""
        if self.id in self.coordinator.data:
            if self.coordinator.data[self.id]["position"]:
                return bool(self.coordinator.data[self.id]["position"][0].get(self.entity_description.key))
        return None


class WeenectLiveStreamSensor(CoordinatorEntity, BinarySensorEntity):
    """Whether the Weenect v5 live event stream is connected (one per account)."""

    _attr_name = "Weenect Live Stream"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:access-point-network"

    def __init__(self, coordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_live_stream"

    @property
    def available(self) -> bool:
        # report the stream even while polling is failing
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.stream_connected)

    @property
    def extra_state_attributes(self):
        c = self.coordinator
        return {
            # connected_since while on, disconnected_since while off
            ("connected_since" if c.stream_connected else "disconnected_since"): c.stream_since,
            "last_event": c.stream_last_event,
            "events_received": c.stream_event_count,
            "disconnects": c.stream_disconnects,
            "safety_poll_interval": str(c.update_interval),
        }


ESCAPED_DESCRIPTION = BinarySensorEntityDescription(key="escaped", name="Escaped", icon="mdi:dog-side")


class WeenectEscapedSensor(WeenectEntity, BinarySensorEntity):
    """On while the dog is outside every Weenect geofence on its collar (after the escape delay)."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, signal(self.coordinator.config_entry.entry_id), self.async_write_ha_state)
        )

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.automations.escaped.get(self.id))

    @property
    def extra_state_attributes(self):
        auto = self.coordinator.automations
        return {
            **(self._attr_extra_state_attributes or {}),
            "weenect_zone": auto.zone.get(self.id),
            "alarm_running": self.id in auto.alarm_since,
            "walk_mode": auto.walk_mode,
        }
