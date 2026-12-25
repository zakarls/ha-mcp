"""Shared test setup.

Windows dev loop only: Home Assistant core is POSIX-only and the harness blocks socket
creation, which on Windows also blocks the event loop's own self-pipe (socketpair is
AF_INET there, AF_UNIX on Linux). We neutralise the socket guard on Windows so tests can
run locally; the real guard applies on Linux, where CI is the gate. Together with the
fcntl/resource stub modules in the local .venv this is a development convenience, not
part of the shipped code.
"""

from __future__ import annotations

import sys

if sys.platform == "win32":  # pragma: no cover - Linux CI never takes this branch
    import pytest_socket

    pytest_socket.disable_socket = lambda allow_unix_socket=False: None  # type: ignore[assignment]


# ---------------------------------------------------------------------------------------
# Integration fixtures
# ---------------------------------------------------------------------------------------

import pytest  # noqa: E402
from homeassistant.core import Context, HomeAssistant  # noqa: E402
from homeassistant.helpers import llm  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from pytest_homeassistant.common import MockConfigEntry, MockUser  # noqa: E402

from custom_components.ha_mcp.const import DOMAIN  # noqa: E402


@pytest.fixture
async def setup_ha_mcp(hass: HomeAssistant) -> MockConfigEntry:
    """Set up core pieces the tools depend on, then our config entry."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "automation", {"automation": []})
    assert await async_setup_component(hass, "script", {"script": {}})
    entry = MockConfigEntry(domain=DOMAIN, title="HA MCP admin tools", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def make_llm_context(user: MockUser | None) -> llm.LLMContext:
    """Build the LLMContext the MCP server would build for this user."""
    return llm.LLMContext(
        platform="mcp_server",
        context=Context(user_id=user.id) if user else Context(),
        language="*",
        assistant="conversation",
        device_id=None,
    )


@pytest.fixture
def admin_context(hass_admin_user: MockUser) -> llm.LLMContext:
    return make_llm_context(hass_admin_user)


@pytest.fixture
def read_only_context(hass_read_only_user: MockUser) -> llm.LLMContext:
    return make_llm_context(hass_read_only_user)


@pytest.fixture
async def api_instance(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry, admin_context: llm.LLMContext
) -> llm.APIInstance:
    """Our API instance, as core would hand it to the MCP server for an admin."""
    return await llm.async_get_api(hass, DOMAIN, admin_context)


async def call_tool(instance: llm.APIInstance, tool: str, /, **args: object) -> llm.ToolResult:
    """Call a tool the way core does: by name with raw (unvalidated) arguments."""
    return await instance.async_call_tool(
        llm.ToolInput(tool_name=f"{DOMAIN}__{tool}", tool_args=dict(args))
    )
