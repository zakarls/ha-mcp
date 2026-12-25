"""Configuration check and gated restart."""

from __future__ import annotations

from typing import Any, override

import probatio
from homeassistant.components.homeassistant import (
    DOMAIN as HOMEASSISTANT_DOMAIN,
    SERVICE_HOMEASSISTANT_RESTART,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.check_config import async_check_ha_config_file
from homeassistant.helpers.llm import LLMContext, ToolResult
from homeassistant.util.json import JsonObjectType, JsonValueType

from ..const import DOMAIN
from .base import CONFIRM_FIELD, DESTRUCTIVE, READ_ONLY, HaMcpTool, error_result


def _format(errors: list[Any]) -> list[JsonValueType]:
    items: list[JsonValueType] = []
    for err in errors:
        item: JsonObjectType = {"message": err.message}
        if err.domain:
            item["domain"] = err.domain
        items.append(item)
    return items


async def _check(hass: HomeAssistant) -> JsonObjectType:
    result = await async_check_ha_config_file(hass)
    return {
        "valid": not result.errors,
        "errors": _format(result.errors),
        "warnings": _format(result.warnings),
    }


class CheckConfigTool(HaMcpTool):
    """Validate configuration.yaml and included files."""

    name = f"{DOMAIN}__check_config"
    title = "Check configuration"
    description = (
        "Validate the Home Assistant configuration on disk (configuration.yaml and everything "
        "it includes, such as automations.yaml) without applying it. Run this before a restart "
        "or after editing YAML. Warnings do not block a restart; errors do."
    )
    annotations = READ_ONLY

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        return ToolResult(data=await _check(hass))


class RestartTool(HaMcpTool):
    """Restart Home Assistant after a successful config check."""

    name = f"{DOMAIN}__restart"
    title = "Restart Home Assistant"
    description = (
        "Restart Home Assistant. Runs the configuration check first and refuses if it reports "
        "errors, so a restart cannot strand the instance on a broken config. Everything is "
        "unavailable for about a minute. Requires confirm=true."
    )
    annotations = DESTRUCTIVE
    parameters = probatio.Schema({CONFIRM_FIELD: bool})

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        check = await _check(hass)
        if not check["valid"]:
            return error_result(
                "Configuration check failed; not restarting.", errors=check["errors"]
            )
        await hass.services.async_call(
            HOMEASSISTANT_DOMAIN,
            SERVICE_HOMEASSISTANT_RESTART,
            blocking=False,
            context=llm_context.context,
        )
        return ToolResult(data={"restarting": True, "warnings": check["warnings"]})
