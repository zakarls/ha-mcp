"""The LLM API that Home Assistant's MCP Server serves for this integration.

Named llm_api.py on purpose: a module called llm.py would be imported by core as a tools
platform and must then define async_get_tools (research/llm_api.md section 1.5).
"""

from __future__ import annotations

from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .const import API_ID, API_NAME, API_PROMPT, CONF_INSTRUCTIONS
from .tools import build_tools


def build_prompt(instructions: str | None) -> str:
    """Generic prompt plus the user's own house rules, if any."""
    extra = (instructions or "").strip()
    return f"{API_PROMPT} House rules: {extra}" if extra else API_PROMPT


class HaMcpAPI(llm.API):
    """Admin-only API exposing the ha_mcp tools."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass=hass, id=API_ID, name=API_NAME, requires_admin=True)
        self._entry = entry
        self._tools = build_tools()

    @override
    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        """Return the tools; called per request, so keep it cheap."""
        return llm.APIInstance(
            api=self,
            api_prompt=build_prompt(self._entry.options.get(CONF_INSTRUCTIONS)),
            llm_context=llm_context,
            tools=list(self._tools),
            custom_serializer=llm.selector_serializer,
        )
