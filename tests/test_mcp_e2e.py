"""End to end: the real mcp_server HTTP view serving our API to the real `mcp` client SDK.

This is the path every Claude client takes (minus OAuth, which is core's and is exercised
by core's own tests): POST /api/mcp/ha_mcp with a bearer token, initialize, list tools,
call a tool, and get a structured error back from an invalid call.
"""

import json

import httpx2
import pytest
from homeassistant.components.mcp_server.const import (
    CONF_ALL_LLM_APIS,
    CONF_READ_ONLY,
    CONF_REQUIRE_ADMIN,
    DOMAIN as MCP_SERVER_DOMAIN,
)
from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ha_mcp.const import API_ID, DOMAIN
from custom_components.ha_mcp.tools import build_tools


@pytest.fixture
async def mcp_server(hass: HomeAssistant, setup_ha_mcp: MockConfigEntry) -> MockConfigEntry:
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(
        domain=MCP_SERVER_DOMAIN,
        data={
            CONF_ALL_LLM_APIS: True,
            CONF_LLM_HASS_API: [],
            CONF_REQUIRE_ADMIN: True,
            CONF_READ_ONLY: False,
        },
        minor_version=4,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _session(url: str, token: str):
    """Open an MCP session against `url` as the token's user."""
    http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
    transport = streamable_http_client(url, http_client=http_client)
    return transport, http_client


async def test_tools_served_over_mcp_http(
    hass: HomeAssistant,
    mcp_server: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    hass_access_token: str,
) -> None:
    client = await hass_client()
    url = str(client.make_url(f"/api/mcp/{API_ID}"))
    transport, http_client = await _session(url, hass_access_token)
    async with transport as (read, write), ClientSession(read, write) as session:
        init = await session.initialize()
        assert init.server_info.name == "home-assistant"

        listed = await session.list_tools()
        names = {tool.name for tool in listed.tools}
        assert names == {tool.name for tool in build_tools()}

        # Schemas render: destructive tools expose `confirm`, writes expose `dry_run`.
        by_name = {tool.name: tool for tool in listed.tools}
        delete = by_name[f"{DOMAIN}__delete_automation"]
        assert delete.annotations.destructive_hint is True
        assert "confirm" in delete.input_schema["properties"]
        write = by_name[f"{DOMAIN}__write_automation"]
        assert write.annotations.destructive_hint is False
        assert set(write.input_schema["properties"]) == {"id", "config", "dry_run"}
        assert write.input_schema["required"] == ["config"]
        assert write.input_schema["properties"]["config"]["type"] == "object"
        get_states = by_name[f"{DOMAIN}__get_states"]
        assert get_states.annotations.read_only_hint is True

        # A real call through the whole stack.
        hass.states.async_set("light.porch", "on")
        result = await session.call_tool(f"{DOMAIN}__get_states", {"entity_ids": ["light.porch"]})
        assert result.is_error is False
        payload = json.loads(result.content[0].text)
        assert payload["states"][0] == {
            "entity_id": "light.porch",
            "name": "porch",
            "state": "on",
            "last_changed": hass.states.get("light.porch").last_changed.isoformat(),
        }

        # Destructive without confirm comes back as a structured tool error, not a crash.
        refused = await session.call_tool(f"{DOMAIN}__delete_automation", {"id": "x"})
        assert refused.is_error is True
        assert "confirm=true" in json.loads(refused.content[0].text)["error"]
    await http_client.aclose()


async def test_non_admin_cannot_reach_our_api(
    hass: HomeAssistant,
    mcp_server: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    hass_read_only_access_token: str,
) -> None:
    client = await hass_client()
    resp = await client.post(
        f"/api/mcp/{API_ID}",
        headers={
            "Authorization": f"Bearer {hass_read_only_access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        },
    )
    assert resp.status == 403
