"""Sensor platform for weenect."""

from __future__ import annotations

from datetime import datetime, UTC

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS, UnitOfLength, UnitOfSpeed, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt

from .const import DOMAIN, TRACKER_ADDED
from .entity import WeenectEntity
from .geo import geofence as _geofence, zone_of

SENSOR_ENTITY_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        name="Last Update Rate",
        key="last_freq_mode",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="Subscription Remaining Days",
        key="remaining_days",
        icon="mdi:currency-usd-off",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="Subscription Expiration Date",
        key="expiration_date",
        icon="mdi:currency-usd-off",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

LOCATION_SENSOR_ENTITY_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        name="Battery",
        key="battery",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="GSM Strength",
        key="gsm",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="Location Accuracy",
        key="accuracy_state",
        icon="mdi:crosshairs-question",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="Offline Reason",
        key="off_reason",
        icon="mdi:power-plug-off",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        name="Last Message Received",
        key="last_message",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

ZONE_SENSOR_DESCRIPTION = SensorEntityDescription(
    name="Weenect Zone",
    key="geofence_name",
    icon="mdi:map-marker-radius",
)

SUBSCRIPTION_SENSOR_ENTITY_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        name="Next Charge",
        key="next_charge_at",
        icon="mdi:currency-usd",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

USER_SENSOR_ENTITY_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        name="SMS Available",
        key="sms",
        icon="mdi:message-processing",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the weenect sensors."""

    coordinator = hass.data[DOMAIN][entry.entry_id]

    @callback
    def async_add_sensors(
        added: list[str],
    ) -> None:
        """Add sensors callback."""

        sensors: list = []
        for tracker_id in added:
            for sensor_description in SENSOR_ENTITY_DESCRIPTIONS:
                sensors.append(WeenectSensor(coordinator, tracker_id, sensor_description))
            for location_sensor_description in LOCATION_SENSOR_ENTITY_DESCRIPTIONS:
                sensors.append(WeenectLocationSensor(coordinator, tracker_id, location_sensor_description))
            sensors.append(WeenectZoneSensor(coordinator, tracker_id, ZONE_SENSOR_DESCRIPTION))
            for desc in HISTORY_SENSOR_DESCRIPTIONS:
                sensors.append(WeenectHistorySensor(coordinator, tracker_id, desc))
            sensors.append(WeenectStatusSensor(coordinator, tracker_id, STATUS_SENSOR_DESCRIPTION))
            sensors.append(WeenectContactsSensor(coordinator, tracker_id, CONTACTS_SENSOR_DESCRIPTION))
            for subscription_sensor_description in SUBSCRIPTION_SENSOR_ENTITY_DESCRIPTIONS:
                sensors.append(WeenectSubscriptionSensor(coordinator, tracker_id, subscription_sensor_description))
            for user_sensor_description in USER_SENSOR_ENTITY_DESCRIPTIONS:
                sensors.append(WeenectUserSensor(coordinator, tracker_id, user_sensor_description))

        async_add_entities(sensors, True)

    unsub_dispatcher = async_dispatcher_connect(
        hass,
        f"{entry.entry_id}_{TRACKER_ADDED}",
        async_add_sensors,
    )
    entry.async_on_unload(unsub_dispatcher)
    if len(coordinator.data) > 0:
        async_add_sensors(coordinator.data.keys())


class WeenectSensor(WeenectEntity, SensorEntity):
    """weenect sensor for general information."""

    def _get_call_available(self) -> int | None:
        """Return remaining call time."""
        if "call_usage" in self.coordinator.data[self.id] and "call_max_threshold" in self.coordinator.data[self.id]:
            return int(
                self.coordinator.data[self.id]["call_max_threshold"] - self.coordinator.data[self.id]["call_usage"]
            )
        else:
            return None

    @property
    def native_value(self) -> StateType | datetime:
        """Return the state of the resources if it has been received yet."""
        if self.id in self.coordinator.data:
            if self.entity_description.key == "call_available":
                return self._get_call_available()
            value = self.coordinator.data[self.id][self.entity_description.key]
            if self.device_class == str(SensorDeviceClass.TIMESTAMP):
                if value:
                    value = dt.parse_datetime(value)
                    if value and value.tzinfo is None:
                        value = value.replace(tzinfo=UTC)
                    return value  # type: ignore
            return value  # type: ignore
        return None


class WeenectLocationSensor(WeenectSensor):
    """weenect sensor for location information."""

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if self.entity_description.key in ["battery", "gsm", "accuracy_state"]:
            return (
                super().available
                and bool(self.coordinator.data[self.id]["position"])
                and bool(self.coordinator.data[self.id]["position"][0]["is_online"])
            )
        return super().available and bool(self.coordinator.data[self.id]["position"])

    @property
    def native_value(self) -> StateType:
        """Return the state of the resources if it has been received yet."""
        if self.id in self.coordinator.data:
            if self.coordinator.data[self.id]["position"]:
                value = self.coordinator.data[self.id]["position"][0].get(self.entity_description.key)
                if self.device_class == str(SensorDeviceClass.TIMESTAMP):
                    if value:
                        value = dt.parse_datetime(value)
                        if value and value.tzinfo is None:
                            value = value.replace(tzinfo=UTC)
                return value  # type: ignore
        return None


class WeenectSubscriptionSensor(WeenectSensor):
    """weenect sensor for subscription information."""

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return super().available and bool(self.coordinator.data[self.id]["subscription"])

    @property
    def native_value(self) -> StateType:
        """Return the state of the resources if it has been received yet."""
        if self.id in self.coordinator.data:
            if self.coordinator.data[self.id]["subscription"]:
                value = self.coordinator.data[self.id]["subscription"][self.entity_description.key]
                if self.device_class == str(SensorDeviceClass.TIMESTAMP):
                    if value:
                        value = dt.parse_datetime(value)
                        if value and value.tzinfo is None:
                            value = value.replace(tzinfo=UTC)
                return value  # type: ignore
        return None


class WeenectUserSensor(WeenectSensor):
    """weenect sensor for user information."""

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return super().available and bool(self.coordinator.data[self.id]["user"])

    @property
    def native_value(self) -> StateType:
        """Return the state of the resources if it has been received yet."""
        if self.id in self.coordinator.data:
            if self.coordinator.data[self.id]["user"]:
                value = self.coordinator.data[self.id]["user"][self.entity_description.key]
                return value  # type: ignore
        return None


class WeenectZoneSensor(WeenectEntity, SensorEntity):
    """Which Weenect geofence the collar is in; the geofences are in the attributes."""

    @property
    def native_value(self) -> StateType:
        # Weenect only fills geofence_name some of the time; zone_of works it out from the shapes
        return zone_of(self.coordinator.data.get(self.id, {}))

    @property
    def extra_state_attributes(self):
        attrs = dict(self._attr_extra_state_attributes or {})
        attrs["geofences"] = [_geofence(g) for g in self.coordinator.data.get(self.id, {}).get("geofences") or []]
        # Wi-Fi battery saver zones (circles); the collar saves battery while on that network
        attrs["wifi_zones"] = self.coordinator.data.get(self.id, {}).get("wifi_zones") or []
        return attrs


# today's figures from Weenect's position history (refreshed every 15 min, reset at local midnight)
HISTORY_SENSOR_DESCRIPTIONS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="distance_km", name="Distance Today", icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE, native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="speed_max", name="Top Speed Today", icon="mdi:speedometer",
        device_class=SensorDeviceClass.SPEED, native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="speed_avg", name="Average Speed Today", icon="mdi:speedometer-medium",
        device_class=SensorDeviceClass.SPEED, native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
    ),
)


class WeenectHistorySensor(WeenectEntity, SensorEntity):
    """Today's distance / speed from the Weenect position history."""

    @property
    def available(self) -> bool:
        return super().available and self.id in self.coordinator.history

    @property
    def native_value(self) -> StateType:
        return (self.coordinator.history.get(self.id) or {}).get(self.entity_description.key)

    @property
    def extra_state_attributes(self):
        attrs = dict(self._attr_extra_state_attributes or {})
        h = self.coordinator.history.get(self.id) or {}
        if self.entity_description.key == "distance_km":
            attrs.update({k: h.get(k) for k in ("positions", "battery_high", "battery_low", "updated")})
        return attrs


# the same states, in the same order, as the Weenect app/web "tracker state" label
STATUS_SENSOR_DESCRIPTION = SensorEntityDescription(
    key="collar_status", name="Collar Status", icon="mdi:access-point",
    device_class=SensorDeviceClass.ENUM,
    options=["Power saving area", "Connected", "Airplane mode", "No more battery", "Manually off",
             "Out of GSM network", "Subscription expired", "Disconnected"],
)


class WeenectStatusSensor(WeenectEntity, SensorEntity):
    """Weenect's own collar state (power saving area / connected / airplane mode / why it is offline)."""

    @property
    def native_value(self) -> StateType:
        pos = (self.coordinator.data.get(self.id, {}).get("position") or [None])[0]
        if pos:
            if pos.get("is_online") and pos.get("wifi_zone_id"):
                return "Power saving area"
            if pos.get("is_online") and not pos.get("off_reason"):
                return "Connected"
            if pos.get("is_in_deep_sleep"):
                return "Airplane mode"
            reason = pos.get("off_reason")
            if reason == "ALM-OFF-BAT":
                return "No more battery"
            if reason == "ALM-OFF":
                return "Manually off"
            if reason == "ALM-TIMEOUT":
                return "Out of GSM network"
            if reason == "EXPIRED":
                return "Subscription expired"
        return "Disconnected"


CONTACTS_SENSOR_DESCRIPTION = SensorEntityDescription(
    key="alert_contacts", name="Alert Contacts", icon="mdi:card-account-phone",
    entity_category=EntityCategory.DIAGNOSTIC,
)


class WeenectContactsSensor(WeenectEntity, SensorEntity):
    """How many SOS SMS + email contacts the collar has; names and button messages in the attributes."""

    @property
    def available(self) -> bool:
        return super().available and self.id in self.coordinator.alert_contacts

    @property
    def native_value(self) -> StateType:
        c = self.coordinator.alert_contacts.get(self.id) or {}
        return len(c.get("sms") or []) + len(c.get("mail") or [])

    @property
    def extra_state_attributes(self):
        attrs = dict(self._attr_extra_state_attributes or {})
        c = self.coordinator.alert_contacts.get(self.id) or {}
        attrs.update({"sms_contacts": c.get("sms"), "email_contacts": c.get("mail"), "buttons": c.get("buttons")})
        return attrs
