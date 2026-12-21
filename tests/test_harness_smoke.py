"""Smoke test: the official pytest-homeassistant harness runs on this machine.

Proves the `hass` fixture boots, the `llm` component sets up, and the built-in
mcp_server/llm plumbing we build on is importable — before any integration code exists.
"""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component


async def test_hass_boots_and_llm_sets_up(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "llm", {})
    assert hass.state.name == "RUNNING"
    # Core registers nothing by itself until an integration does; the registry must exist.
    assert llm.async_get_apis(hass) == []


async def test_llm_contract_surface() -> None:
    # The 2026.10+ contract we code against (see research/llm_api.md §3).
    assert hasattr(llm, "ToolResult")
    assert hasattr(llm, "ToolAnnotations")
    assert hasattr(llm, "async_register_api")
    assert "integration" in llm.Tool.__annotations__
