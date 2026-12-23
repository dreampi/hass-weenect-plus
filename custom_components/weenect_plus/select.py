"""Support for weenect select entities."""

from __future__ import annotations


from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .services import async_set_mode

from .api_v5 import FLASH_MINUTES, FLASH_MODES, RING_SECONDS, SUPERLIVE_MINUTES, UPDATE_MODES, VIBRATE_SECONDS
from .const import (
    DEFAULT_COMMAND_SETTINGS,
    DOMAIN,
    SETTING_FLASH_MINUTES,
    SETTING_FLASH_MODE,
    SETTING_RING_SECONDS,
    SETTING_SUPERLIVE_MINUTES,
    SETTING_VIBRATE_SECONDS,
    TRACKER_ADDED,
)
from .entity import WeenectEntity

# v5 update modes: active_plus 10 s, active 30 s, smart 60 s, eco 5 min, eco_plus on request
SELECT_OPTIONS = list(UPDATE_MODES)

SELECT_ENTITY_DESCRIPTIONS: tuple[SelectEntityDescription, ...] = (
    SelectEntityDescription(
        name="Update Mode",
        key="freq_mode",
        entity_category=EntityCategory.CONFIG,
    ),
)


def _seconds(values):
    return {f"{v} s": v for v in values}


# label shown in HA -> value sent to Weenect
COMMAND_SELECTS = {
    SETTING_RING_SECONDS: (
        SelectEntityDescription(key=SETTING_RING_SECONDS, name="Ring Duration", icon="mdi:timer-music",
                                entity_category=EntityCategory.CONFIG),
        _seconds(RING_SECONDS),
    ),
    SETTING_VIBRATE_SECONDS: (
        SelectEntityDescription(key=SETTING_VIBRATE_SECONDS, name="Vibrate Duration", icon="mdi:timer",
                                entity_category=EntityCategory.CONFIG),
        _seconds(VIBRATE_SECONDS),
    ),
    SETTING_FLASH_MINUTES: (
        SelectEntityDescription(key=SETTING_FLASH_MINUTES, name="Flashlight Duration", icon="mdi:timer-outline",
                                entity_category=EntityCategory.CONFIG),
        {f"{v} min": v for v in FLASH_MINUTES},
    ),
    SETTING_SUPERLIVE_MINUTES: (
        SelectEntityDescription(key=SETTING_SUPERLIVE_MINUTES, name="Super Live Duration",
                                icon="mdi:lightning-bolt-circle", entity_category=EntityCategory.CONFIG),
        {f"{v} min": v for v in SUPERLIVE_MINUTES},
    ),
    SETTING_FLASH_MODE: (
        SelectEntityDescription(key=SETTING_FLASH_MODE, name="Flashlight Mode", icon="mdi:flashlight",
                                entity_category=EntityCategory.CONFIG),
        {m.capitalize(): m for m in FLASH_MODES},
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the weenect selects."""

    coordinator = hass.data[DOMAIN][entry.entry_id]

    @callback
    def async_add_selects(
        added: list[str],
    ) -> None:
        """Add selects callback."""

        selects: list = []
        for tracker_id in added:
            for select_description in SELECT_ENTITY_DESCRIPTIONS:
                selects.append(WeenectSelect(coordinator, tracker_id, select_description))

            for key, (description, options) in COMMAND_SELECTS.items():
                selects.append(WeenectCommandSelect(coordinator, tracker_id, description, options))

        async_add_entities(selects, True)

    unsub_dispatcher = async_dispatcher_connect(
        hass,
        f"{entry.entry_id}_{TRACKER_ADDED}",
        async_add_selects,
    )
    entry.async_on_unload(unsub_dispatcher)
    if len(coordinator.data) > 0:
        async_add_selects(coordinator.data.keys())


class WeenectSelect(WeenectEntity, SelectEntity):
    """Representation of a weenect select."""

    def __init__(
        self,
        coordinator: DataUpdateCoordinator,
        tracker_id: str,
        entity_description: SelectEntityDescription,
    ):
        super().__init__(coordinator, tracker_id, entity_description)
        self._attr_options = SELECT_OPTIONS

    @property
    def current_option(self) -> str | None:
        """The collar's v5 update mode."""
        mode = self.coordinator.data.get(self.id, {}).get("mode")
        return mode if mode in UPDATE_MODES else None

    @property
    def extra_state_attributes(self):
        attrs = dict(self._attr_extra_state_attributes or {})
        attrs["report_seconds"] = {k: v for k, v in UPDATE_MODES.items()}
        return attrs

    async def async_select_option(self, option: str) -> None:
        """Change the update mode (v5 API)."""
        await async_set_mode(self.hass, self.id, option)


class WeenectCommandSelect(WeenectEntity, SelectEntity, RestoreEntity):
    """How long ring / vibrate / flashlight run, kept in HA (Weenect stores nothing)."""

    def __init__(self, coordinator, tracker_id, entity_description, options: dict) -> None:
        super().__init__(coordinator, tracker_id, entity_description)
        self._values = options
        self._attr_options = list(options)
        default = DEFAULT_COMMAND_SETTINGS[entity_description.key]
        self._attr_current_option = next(k for k, v in options.items() if v == default)

    @property
    def available(self) -> bool:
        # a setting, so usable even while Weenect polling is failing
        return True

    def _apply(self) -> None:
        self.coordinator.command_settings.setdefault(self.id, {})[self.entity_description.key] = self._values[
            self._attr_current_option
        ]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state in self._values:
            self._attr_current_option = last.state
        self._apply()

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self._apply()
        self.async_write_ha_state()
