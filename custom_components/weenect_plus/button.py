"""Support for weenect button entities."""

from __future__ import annotations


from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    DOMAIN,
    SERVICE_ACTIVATE_SUPER_LIVE,
    SERVICE_FLASHLIGHT,
    SERVICE_FLASHLIGHT_OFF,
    SERVICE_REFRESH_LOCATION,
    SERVICE_RING,
    SERVICE_STOP_RING,
    SERVICE_STOP_SUPER_LIVE,
    SERVICE_STOP_VIBRATE,
    SERVICE_VIBRATE,
    TRACKER_ADDED,
)
from .entity import WeenectEntity
from .services import (
    async_activate_super_live,
    async_flashlight,
    async_flashlight_off,
    async_refresh_location,
    async_ring,
    async_stop_ring,
    async_stop_super_live,
    async_stop_vibrate,
    async_vibrate,
)

V5_COMMANDS = {
    SERVICE_ACTIVATE_SUPER_LIVE,
    SERVICE_STOP_SUPER_LIVE,
    SERVICE_REFRESH_LOCATION,
    SERVICE_RING,
    SERVICE_STOP_RING,
    SERVICE_VIBRATE,
    SERVICE_STOP_VIBRATE,
    SERVICE_FLASHLIGHT,
    SERVICE_FLASHLIGHT_OFF,
}

PRESS_ACTIONS = {
    SERVICE_ACTIVATE_SUPER_LIVE: async_activate_super_live,
    SERVICE_REFRESH_LOCATION: async_refresh_location,
    SERVICE_RING: async_ring,
    SERVICE_STOP_RING: async_stop_ring,
    SERVICE_STOP_SUPER_LIVE: async_stop_super_live,
    SERVICE_VIBRATE: async_vibrate,
    SERVICE_STOP_VIBRATE: async_stop_vibrate,
    SERVICE_FLASHLIGHT: async_flashlight,
    SERVICE_FLASHLIGHT_OFF: async_flashlight_off,
}

BUTTON_ENTITY_DESCRIPTIONS: tuple[ButtonEntityDescription, ...] = (
    ButtonEntityDescription(
        key=SERVICE_ACTIVATE_SUPER_LIVE,
        name="Activate Super Live",
        icon="mdi:lightning-bolt",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_REFRESH_LOCATION,
        name="Refresh Location",
        icon="mdi:refresh",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_RING,
        name="Ring",
        icon="mdi:music-note",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_VIBRATE,
        name="Vibrate",
        icon="mdi:vibrate",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_STOP_SUPER_LIVE,
        name="Stop Super Live",
        icon="mdi:lightning-bolt-outline",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_STOP_RING,
        name="Stop Ring",
        icon="mdi:music-note-off",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_STOP_VIBRATE,
        name="Stop Vibrate",
        icon="mdi:vibrate-off",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_FLASHLIGHT,
        name="Flashlight",
        icon="mdi:flashlight",
        entity_category=EntityCategory.CONFIG,
    ),
    ButtonEntityDescription(
        key=SERVICE_FLASHLIGHT_OFF,
        name="Flashlight Off",
        icon="mdi:flashlight-off",
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the weenect buttons."""

    coordinator = hass.data[DOMAIN][entry.entry_id]

    @callback
    def async_add_buttons(
        added: list[str],
    ) -> None:
        """Add buttons callback."""

        selects: list = []
        for tracker_id in added:
            for button_description in BUTTON_ENTITY_DESCRIPTIONS:
                selects.append(WeenectButton(coordinator, tracker_id, button_description))

        async_add_entities(selects, True)

    unsub_dispatcher = async_dispatcher_connect(
        hass,
        f"{entry.entry_id}_{TRACKER_ADDED}",
        async_add_buttons,
    )
    entry.async_on_unload(unsub_dispatcher)
    if len(coordinator.data) > 0:
        async_add_buttons(coordinator.data.keys())


class WeenectButton(WeenectEntity, ButtonEntity):
    """Representation of a weenect button."""

    def __init__(
        self,
        coordinator: DataUpdateCoordinator,
        tracker_id: str,
        entity_description: ButtonEntityDescription,
    ):
        super().__init__(coordinator, tracker_id, entity_description)

    @property
    def available(self) -> bool:
        # these go through the v5 API, so keep working while v4 polling is rate-limited
        if self.entity_description.key in V5_COMMANDS:
            return True
        return super().available

    async def async_press(self) -> None:
        """Handle the button press."""
        await PRESS_ACTIONS[self.entity_description.key](self.hass, self.id)
