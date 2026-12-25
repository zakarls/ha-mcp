"""HA MCP admin tools.

Registers an admin-only LLM API with Home Assistant so the built-in MCP Server integration
serves our tools at POST /api/mcp/ha_mcp (and inside /api/mcp when "Expose all AI tools" is on).
Authentication and transport are Home Assistant's own (OAuth 2.1 + PKCE); this integration
contains no credentials and opens no ports.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .llm_api import HaMcpAPI

type HaMcpConfigEntry = ConfigEntry[None]


async def async_setup_entry(hass: HomeAssistant, entry: HaMcpConfigEntry) -> bool:
    """Register the LLM API; unregister when the entry unloads."""
    entry.async_on_unload(llm.async_register_api(hass, HaMcpAPI(hass, entry)))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HaMcpConfigEntry) -> bool:
    """Unload the entry (the on_unload callback removes the API)."""
    return True
