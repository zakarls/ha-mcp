"""Smoke test: the official pytest-homeassistant harness runs on this machine.

Proves the `hass` fixture boots, the `llm` component sets up, and the built-in
mcp_server/llm plumbing we build on is importable â€” before any integration code exists.
"""

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component


async def test_hass_boots_and_llm_sets_up(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "llm", {})
    assert hass.state is CoreState.running
    # Setting up `llm` registers core's two built-in APIs: Assist (device control) and the
    # admin "Home Assistant" API. Ours will sit beside them (research/llm_api.md section 1).
    assert {api.id for api in llm.async_get_apis(hass)} == {"assist", "homeassistant"}


async def test_llm_contract_surface() -> None:
    # The 2026.10+ contract we code against (see research/llm_api.md Âsection 3).
    assert hasattr(llm, "ToolResult")
    assert hasattr(llm, "ToolAnnotations")
    assert hasattr(llm, "async_register_api")
    assert hasattr(llm.Tool, "integration")
