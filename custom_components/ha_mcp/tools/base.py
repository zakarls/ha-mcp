"""Shared tool base: argument validation, admin re-check, uniform error results.

Home Assistant's LLM framework does NOT validate tool arguments against `parameters`
(research/llm_api.md section 3.1), and admin enforcement happens at the API level. Every tool
therefore goes through `HaMcpTool.async_call`, which validates, re-checks that the calling
user is an active administrator, and converts expected failures into `ToolResult(error=True)`
so the model gets a readable message instead of a JSON-RPC error.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, override

import probatio
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers.llm import LLMContext, Tool, ToolAnnotations, ToolInput, ToolResult
from homeassistant.helpers.validation_errors import (
    ValidationErrors,
    validation_errors_as_dicts,
)
from homeassistant.util.json import JsonObjectType

from ..const import DOMAIN

READ_ONLY = ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)
WRITE = ToolAnnotations(read_only=False, destructive=False, idempotent=True, open_world=False)
DESTRUCTIVE = ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False)

CONFIRM_FIELD = probatio.Optional(
    "confirm",
    description="Must be true to perform this destructive action.",
    default=False,
)


def error_result(message: str, **extra: Any) -> ToolResult:
    """Return an error ToolResult the model can act on."""
    data: JsonObjectType = {"error": message}
    data.update(extra)
    return ToolResult(data=data, error=True)


async def async_require_admin(hass: HomeAssistant, llm_context: LLMContext) -> None:
    """Raise Unauthorized unless the request comes from an active admin user.

    The API is registered with requires_admin=True, so core already enforces this; the
    re-check costs one dict lookup and protects against being merged into a non-admin API.
    """
    context = llm_context.context
    if context is None or not context.user_id:
        raise Unauthorized(context=context)
    user = await hass.auth.async_get_user(context.user_id)
    if user is None or not user.is_admin or not user.is_active:
        raise Unauthorized(context=context)


class HaMcpTool(Tool):
    """Base class for every ha_mcp tool."""

    integration = DOMAIN
    annotations = READ_ONLY

    @abstractmethod
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        """Run the tool with validated arguments."""

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult:
        """Validate, authorise, run, and translate expected errors."""
        try:
            args = self.parameters(tool_input.tool_args)
        except probatio.Invalid as err:
            return error_result(f"Invalid arguments: {err}")
        await async_require_admin(hass, llm_context)
        if self.annotations.destructive and not args.get("confirm", False):
            return error_result(
                "This action is destructive. Call again with confirm=true to proceed."
            )
        try:
            return await self.async_run(hass, args, llm_context)
        except ValidationErrors as err:
            return error_result(
                "Configuration is not valid.",
                validation_errors=validation_errors_as_dicts(err),
            )
        except Unauthorized:
            raise
        except HomeAssistantError as err:
            return error_result(str(err) or type(err).__name__)
