"""check_config and the gated restart."""

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.helpers.check_config import HomeAssistantConfig
from pytest_homeassistant.common import async_mock_service

from .conftest import call_tool

_TOOL_CHECK = "custom_components.ha_mcp.tools.system.async_check_ha_config_file"


def _config(errors: list[str] = (), warnings: list[str] = ()) -> HomeAssistantConfig:
    result = HomeAssistantConfig()
    for message in errors:
        result.add_error(message, "automation")
    for message in warnings:
        result.add_warning(message, "sensor")
    return result


async def test_check_config_valid(api_instance: llm.APIInstance) -> None:
    with patch(_TOOL_CHECK, AsyncMock(return_value=_config(warnings=["deprecated key"]))):
        result = await call_tool(api_instance, "check_config")
    assert result.error is False
    assert result.data == {
        "valid": True,
        "errors": [],
        "warnings": [{"message": "deprecated key", "domain": "sensor"}],
    }


async def test_check_config_invalid(api_instance: llm.APIInstance) -> None:
    with patch(_TOOL_CHECK, AsyncMock(return_value=_config(errors=["bad trigger"]))):
        result = await call_tool(api_instance, "check_config")
    assert result.data["valid"] is False
    assert result.data["errors"][0]["message"] == "bad trigger"


async def test_restart_requires_confirm(hass: HomeAssistant, api_instance: llm.APIInstance) -> None:
    calls = async_mock_service(hass, "homeassistant", "restart")
    result = await call_tool(api_instance, "restart")
    assert result.error is True
    assert calls == []


async def test_restart_refuses_on_config_errors(
    hass: HomeAssistant, api_instance: llm.APIInstance
) -> None:
    calls = async_mock_service(hass, "homeassistant", "restart")
    with patch(_TOOL_CHECK, AsyncMock(return_value=_config(errors=["broken"]))):
        result = await call_tool(api_instance, "restart", confirm=True)
    assert result.error is True
    assert result.data["errors"][0]["message"] == "broken"
    assert calls == []


async def test_restart_calls_service_when_clean(
    hass: HomeAssistant, api_instance: llm.APIInstance
) -> None:
    calls = async_mock_service(hass, "homeassistant", "restart")
    with patch(_TOOL_CHECK, AsyncMock(return_value=_config())):
        result = await call_tool(api_instance, "restart", confirm=True)
        await hass.async_block_till_done()
    assert result.error is False
    assert result.data["restarting"] is True
    assert len(calls) == 1
    assert calls[0].context.user_id == api_instance.llm_context.context.user_id
