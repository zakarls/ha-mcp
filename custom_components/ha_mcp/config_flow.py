"""Config flow: a single click, no options.

There is nothing to configure. Which clients may use the tools is decided by Home Assistant's
MCP Server integration (require-admin, read-only, API selection) and by HA user permissions.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import API_NAME, DOMAIN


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
