"""Config entry lifecycle and admin gating."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import llm
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ha_mcp.const import API_PROMPT, DOMAIN
from custom_components.ha_mcp.tools import build_tools

from .conftest import make_llm_context


async def test_setup_registers_api_and_unload_removes_it(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry
) -> None:
    assert DOMAIN in {api.id for api in llm.async_get_apis(hass)}
    api = next(api for api in llm.async_get_apis(hass) if api.id == DOMAIN)
    assert api.requires_admin is True

    assert await hass.config_entries.async_unload(setup_ha_mcp.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in {api.id for api in llm.async_get_apis(hass)}


async def test_reload_reregisters_without_duplicate_error(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry
) -> None:
    assert await hass.config_entries.async_reload(setup_ha_mcp.entry_id)
    await hass.async_block_till_done()
    assert [api.id for api in llm.async_get_apis(hass)].count(DOMAIN) == 1


async def test_admin_gets_tools_and_prompt(api_instance: llm.APIInstance) -> None:
    names = {tool.name for tool in api_instance.tools}
    assert names == {tool.name for tool in build_tools()}
    assert all(name.startswith(f"{DOMAIN}__") for name in names)
    assert api_instance.api_prompt == API_PROMPT
    assert api_instance.custom_serializer is llm.selector_serializer


async def test_non_admin_is_rejected_by_core(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry, read_only_context: llm.LLMContext
) -> None:
    with pytest.raises(Unauthorized):
        await llm.async_get_api(hass, DOMAIN, read_only_context)


async def test_non_admin_is_rejected_inside_tool_too(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry, read_only_context: llm.LLMContext
) -> None:
    """Defence in depth: even if merged into a non-admin API, tools refuse non-admins."""
    tool = next(t for t in build_tools() if t.name == f"{DOMAIN}__check_config")
    with pytest.raises(Unauthorized):
        await tool.async_call(
            hass, llm.ToolInput(tool_name=tool.name, tool_args={}), read_only_context
        )


async def test_no_user_is_rejected(hass: HomeAssistant, setup_ha_mcp: MockConfigEntry) -> None:
    tool = next(t for t in build_tools() if t.name == f"{DOMAIN}__check_config")
    with pytest.raises(Unauthorized):
        await tool.async_call(
            hass, llm.ToolInput(tool_name=tool.name, tool_args={}), make_llm_context(None)
        )


async def test_every_tool_declares_contract(hass: HomeAssistant) -> None:
    for tool in build_tools():
        assert tool.integration == DOMAIN
        assert tool.title and tool.description
        assert tool.annotations.open_world is False
        if tool.annotations.destructive:
            assert "confirm" in tool.parameters.schema or any(
                getattr(k, "schema", None) == "confirm" for k in tool.parameters.schema
            )


async def test_invalid_arguments_return_error_result(api_instance: llm.APIInstance) -> None:
    result = await api_instance.async_call_tool(
        llm.ToolInput(tool_name=f"{DOMAIN}__get_dashboard", tool_args={"view": "not-an-int"})
    )
    assert result.error is True
    assert "Invalid arguments" in result.data["error"]


async def test_destructive_requires_confirm(api_instance: llm.APIInstance) -> None:
    result = await api_instance.async_call_tool(
        llm.ToolInput(tool_name=f"{DOMAIN}__delete_automation", tool_args={"id": "x"})
    )
    assert result.error is True
    assert "confirm=true" in result.data["error"]


async def test_house_rules_option_is_appended_to_prompt(
    hass: HomeAssistant, setup_ha_mcp: MockConfigEntry, admin_context: llm.LLMContext
) -> None:
    from custom_components.ha_mcp.const import CONF_INSTRUCTIONS

    before = await llm.async_get_api(hass, DOMAIN, admin_context)
    assert before.api_prompt == API_PROMPT

    hass.config_entries.async_update_entry(
        setup_ha_mcp, options={CONF_INSTRUCTIONS: "Never call lock.lock on lock.front_door."}
    )
    after = await llm.async_get_api(hass, DOMAIN, admin_context)
    assert after.api_prompt.startswith(API_PROMPT)
    assert after.api_prompt.endswith("House rules: Never call lock.lock on lock.front_door.")


async def test_options_flow_roundtrip(hass: HomeAssistant, setup_ha_mcp: MockConfigEntry) -> None:
    from custom_components.ha_mcp.const import CONF_INSTRUCTIONS

    flow = await hass.config_entries.options.async_init(setup_ha_mcp.entry_id)
    assert flow["type"] == "form" and flow["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_INSTRUCTIONS: "Entity ids are <domain>.<area>_<thing>."}
    )
    assert result["type"] == "create_entry"
    assert setup_ha_mcp.options[CONF_INSTRUCTIONS] == "Entity ids are <domain>.<area>_<thing>."
