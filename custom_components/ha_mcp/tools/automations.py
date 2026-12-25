"""Automation and script configuration writes.

Core's admin API can read automation/script configuration but not change it. These tools
use the same validator the UI editor uses (`async_validate_config_item`), write through the
editor's YAML path, and reload exactly what changed.
"""

from __future__ import annotations

import uuid
from typing import Any, override

import probatio
from homeassistant.components.automation import DOMAIN as AUTOMATION_DOMAIN
from homeassistant.components.automation.config import (
    async_validate_config_item as async_validate_automation,
)
from homeassistant.components.script import DOMAIN as SCRIPT_DOMAIN
from homeassistant.components.script.config import (
    async_validate_config_item as async_validate_script,
)
from homeassistant.config import AUTOMATION_CONFIG_PATH, SCRIPT_CONFIG_PATH
from homeassistant.const import CONF_ID, SERVICE_RELOAD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.llm import LLMContext, ToolResult
from homeassistant.util.json import JsonObjectType

from ..const import DOMAIN
from .base import CONFIRM_FIELD, DESTRUCTIVE, WRITE, HaMcpTool, error_result
from .config_store import AutomationsFile, ScriptsFile

_DRY_RUN = probatio.Optional(
    "dry_run",
    description="Validate only; report what would change without writing anything.",
    default=False,
)


def _entity_id(hass: HomeAssistant, domain: str, config_id: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, domain, config_id)


class WriteAutomationTool(HaMcpTool):
    """Create or replace an automation in automations.yaml."""

    name = f"{DOMAIN}__write_automation"
    title = "Write automation"
    description = (
        "Create or replace an automation in automations.yaml and reload it. Omit id to create "
        "a new automation; pass the id of an existing one (from automation__get_config) to "
        "replace its configuration completely. The config object uses the same keys as the "
        "UI editor: alias, description, triggers, conditions, actions, mode. The config is "
        "validated with Home Assistant's own validator before anything is written."
    )
    annotations = WRITE
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "id", description="Existing automation id to replace. Omit to create."
            ): cv.string,
            probatio.Required(
                "config",
                description="Automation configuration (alias, triggers, conditions, actions, ...).",
            ): dict,
            _DRY_RUN: bool,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config: dict[str, Any] = dict(args["config"])
        config.pop(CONF_ID, None)
        config_id: str = args.get("id") or uuid.uuid4().hex
        # Raises ValidationErrors (handled by the base class) when invalid.
        await async_validate_automation(hass, config_id, config)
        store = AutomationsFile(hass, hass.config.path(AUTOMATION_CONFIG_PATH))
        existing = _entity_id(hass, AUTOMATION_DOMAIN, config_id)
        result: JsonObjectType = {
            "id": config_id,
            "action": "update" if existing else "create",
            "valid": True,
        }
        if args["dry_run"]:
            result["dry_run"] = True
            return ToolResult(data=result)
        await store.async_upsert(config_id, config)
        await hass.services.async_call(
            AUTOMATION_DOMAIN,
            SERVICE_RELOAD,
            {CONF_ID: config_id},
            blocking=True,
            context=llm_context.context,
        )
        if entity_id := _entity_id(hass, AUTOMATION_DOMAIN, config_id):
            result["entity_id"] = entity_id
        return ToolResult(data=result)


class DeleteAutomationTool(HaMcpTool):
    """Delete an automation from automations.yaml."""

    name = f"{DOMAIN}__delete_automation"
    title = "Delete automation"
    description = (
        "Delete an automation from automations.yaml by id and remove its entity. "
        "Irreversible: create a backup first. Requires confirm=true."
    )
    annotations = DESTRUCTIVE
    parameters = probatio.Schema(
        {
            probatio.Required("id", description="The automation id."): cv.string,
            CONFIRM_FIELD: bool,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config_id: str = args["id"]
        store = AutomationsFile(hass, hass.config.path(AUTOMATION_CONFIG_PATH))
        if not await store.async_delete(config_id):
            return error_result(f"Automation '{config_id}' not found in automations.yaml.")
        entity_id = _entity_id(hass, AUTOMATION_DOMAIN, config_id)
        if entity_id:
            er.async_get(hass).async_remove(entity_id)
        await hass.services.async_call(
            AUTOMATION_DOMAIN, SERVICE_RELOAD, blocking=True, context=llm_context.context
        )
        result: JsonObjectType = {"id": config_id, "deleted": True}
        if entity_id:
            result["entity_id"] = entity_id
        return ToolResult(data=result)


class WriteScriptTool(HaMcpTool):
    """Create or replace a script in scripts.yaml."""

    name = f"{DOMAIN}__write_script"
    title = "Write script"
    description = (
        "Create or replace a script in scripts.yaml and reload scripts. id is the script's "
        "object id (slug, becomes script.<id>). The config object uses the same keys as the "
        "UI editor: alias, description, sequence, fields, mode. Validated with Home "
        "Assistant's own validator before anything is written."
    )
    annotations = WRITE
    parameters = probatio.Schema(
        {
            probatio.Required(
                "id", description="Script object id (slug), e.g. 'goodnight'."
            ): probatio.All(cv.string, cv.slug),
            probatio.Required(
                "config", description="Script configuration (alias, sequence, ...)."
            ): dict,
            _DRY_RUN: bool,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config_id: str = args["id"]
        config: dict[str, Any] = dict(args["config"])
        await async_validate_script(hass, config_id, config)
        existing = _entity_id(hass, SCRIPT_DOMAIN, config_id)
        result: JsonObjectType = {
            "id": config_id,
            "action": "update" if existing else "create",
            "valid": True,
        }
        if args["dry_run"]:
            result["dry_run"] = True
            return ToolResult(data=result)
        store = ScriptsFile(hass, hass.config.path(SCRIPT_CONFIG_PATH))
        await store.async_upsert(config_id, config)
        await hass.services.async_call(
            SCRIPT_DOMAIN, SERVICE_RELOAD, blocking=True, context=llm_context.context
        )
        if entity_id := _entity_id(hass, SCRIPT_DOMAIN, config_id):
            result["entity_id"] = entity_id
        return ToolResult(data=result)


class DeleteScriptTool(HaMcpTool):
    """Delete a script from scripts.yaml."""

    name = f"{DOMAIN}__delete_script"
    title = "Delete script"
    description = (
        "Delete a script from scripts.yaml by object id and remove its entity. "
        "Irreversible: create a backup first. Requires confirm=true."
    )
    annotations = DESTRUCTIVE
    parameters = probatio.Schema(
        {
            probatio.Required("id", description="The script object id (slug)."): probatio.All(
                cv.string, cv.slug
            ),
            CONFIRM_FIELD: bool,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config_id: str = args["id"]
        store = ScriptsFile(hass, hass.config.path(SCRIPT_CONFIG_PATH))
        if not await store.async_delete(config_id):
            return error_result(f"Script '{config_id}' not found in scripts.yaml.")
        entity_id = _entity_id(hass, SCRIPT_DOMAIN, config_id)
        if entity_id:
            er.async_get(hass).async_remove(entity_id)
        await hass.services.async_call(
            SCRIPT_DOMAIN, SERVICE_RELOAD, blocking=True, context=llm_context.context
        )
        result: JsonObjectType = {"id": config_id, "deleted": True}
        if entity_id:
            result["entity_id"] = entity_id
        return ToolResult(data=result)
