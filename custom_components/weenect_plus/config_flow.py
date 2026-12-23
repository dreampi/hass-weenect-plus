"""Config and options flow for Weenect Plus."""

import logging

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api_v5 import UPDATE_MODES, WeenectV5
from .const import (
    CONF_COUNTDOWN,
    CONF_ESCALATE_MINUTES,
    CONF_ESCAPE_DELAY,
    CONF_FALSE_ALARM,
    CONF_HOME_MODE,
    CONF_LOW_BATTERY,
    CONF_NOTIFY_TARGETS,
    CONF_NOTIFY_URL,
    CONF_OFFLINE_MINUTES,
    CONF_PASSWORD,
    CONF_TILE_RELAY,
    CONF_USERNAME,
    CONF_WALK_MODE,
    CONF_WALK_TIMEOUT,
    DEFAULT_OPTIONS,
    DOMAIN,
    REPO_URL,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)


class WeenectFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for weenect."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return WeenectOptionsFlow()

    def __init__(self):
        """Initialize."""
        self._errors = {}

    async def async_step_user(self, user_input=None):
        """Handle a flow initialized by the user."""
        self._errors = {}

        if user_input is not None:
            if self._is_already_configured(user_input):
                return self.async_abort(reason="already_configured")

            valid = await self._test_credentials(user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
            if valid:
                return self.async_create_entry(
                    title=user_input[CONF_USERNAME],
                    data=user_input,
                )
            self._errors["base"] = "auth"

        return await self._show_config_form(user_input)

    def _is_already_configured(self, user_input) -> bool:
        """Check if an entry for these credentials already exists."""
        entries = self._async_current_entries()
        for entry in entries:
            if (
                entry.data[CONF_USERNAME] == user_input[CONF_USERNAME]
                and entry.data[CONF_PASSWORD] == user_input[CONF_PASSWORD]
            ):
                return True
        return False

    async def _show_config_form(self, user_input) -> FlowResult:
        """Show the configuration form."""
        return self.async_show_form(  # type: ignore
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): str}),
            errors=self._errors,
            description_placeholders={"docs_url": REPO_URL},
        )

    async def _test_credentials(self, username, password) -> bool:
        """Return true if credentials is valid."""
        try:
            session = async_create_clientsession(self.hass)
            await WeenectV5(session, username, password).token()
            return True
        except Exception as exception:  # pylint: disable=broad-except
            _LOGGER.debug(exception)
        return False


def _seconds(lo: int, hi: int, step: int = 5):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=lo, max=hi, step=step, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
    )


def _minutes(lo: int, hi: int):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=lo, max=hi, step=1, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
    )


class WeenectOptionsFlow(config_entries.OptionsFlow):
    """Settings for the built-in dog automations."""

    async def async_step_init(self, user_input=None) -> FlowResult:
        if user_input is not None:
            for key in (CONF_ESCAPE_DELAY, CONF_FALSE_ALARM, CONF_COUNTDOWN, CONF_ESCALATE_MINUTES,
                        CONF_WALK_TIMEOUT, CONF_OFFLINE_MINUTES, CONF_LOW_BATTERY):
                user_input[key] = int(user_input[key])
            return self.async_create_entry(title="", data=user_input)

        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        phones = sorted(f"notify.{s}" for s in self.hass.services.async_services().get("notify", {}))
        modes = [m for m in UPDATE_MODES if m != "eco_plus"]
        schema = vol.Schema(
            {
                vol.Optional(CONF_NOTIFY_TARGETS, default=current[CONF_NOTIFY_TARGETS]): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=phones, multiple=True, custom_value=True)
                ),
                vol.Optional(CONF_NOTIFY_URL, default=current[CONF_NOTIFY_URL]): selector.TextSelector(),
                vol.Required(CONF_ESCAPE_DELAY, default=current[CONF_ESCAPE_DELAY]): _seconds(0, 300),
                vol.Required(CONF_FALSE_ALARM, default=current[CONF_FALSE_ALARM]): _seconds(0, 300),
                vol.Required(CONF_COUNTDOWN, default=current[CONF_COUNTDOWN]): _seconds(0, 600),
                vol.Required(CONF_ESCALATE_MINUTES, default=current[CONF_ESCALATE_MINUTES]): _minutes(0, 120),
                vol.Required(CONF_HOME_MODE, default=current[CONF_HOME_MODE]): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=modes, translation_key="update_mode")
                ),
                vol.Required(CONF_WALK_MODE, default=current[CONF_WALK_MODE]): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=modes, translation_key="update_mode")
                ),
                vol.Required(CONF_WALK_TIMEOUT, default=current[CONF_WALK_TIMEOUT]): _minutes(5, 240),
                vol.Required(CONF_OFFLINE_MINUTES, default=current[CONF_OFFLINE_MINUTES]): _minutes(1, 120),
                vol.Required(CONF_LOW_BATTERY, default=current[CONF_LOW_BATTERY]): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=50, step=5, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(CONF_TILE_RELAY, default=current[CONF_TILE_RELAY]): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
