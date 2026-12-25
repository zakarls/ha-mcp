"""Config flow (one click) and options flow (house rules text).

Which clients may use the tools is decided by Home Assistant's MCP Server integration
(require-admin, read-only, API selection) and by HA user permissions, not here.
"""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig

from .const import API_NAME, CONF_INSTRUCTIONS, DOMAIN


class HaMcpConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create the single entry."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title=API_NAME, data={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HaMcpOptionsFlow:
        """Return the options flow."""
        return HaMcpOptionsFlow()


class HaMcpOptionsFlow(OptionsFlow):
    """Let the user add house rules to the prompt every client receives."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the instructions."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_INSTRUCTIONS, "")
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        CONF_INSTRUCTIONS, description={"suggested_value": current}
                    ): TextSelector(TextSelectorConfig(multiline=True)),
                }
            ),
        )
