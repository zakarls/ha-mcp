"""Backups: the blast-radius control every other write tool points at."""

from __future__ import annotations

from typing import Any, override

import probatio
from homeassistant.components.backup import async_get_manager
from homeassistant.components.backup.manager import BackupManagerState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.llm import LLMContext, ToolResult
from homeassistant.util.json import JsonObjectType, JsonValueType

from ..const import DOMAIN
from .base import READ_ONLY, WRITE, HaMcpTool, error_result

LOCAL_AGENT = "backup.local"


class CreateBackupTool(HaMcpTool):
    """Start a backup."""

    name = f"{DOMAIN}__create_backup"
    title = "Create backup"
    description = (
        "Start a full backup (Home Assistant settings and history, plus whatever the automatic "
        "backup settings include) to the configured backup locations. Returns immediately "
        "with a job id; check progress with ha_mcp__list_backups. Call this before deleting "
        "or rewriting anything that is hard to undo."
    )
    annotations = WRITE
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "name", description="Optional backup name, e.g. 'before outdoor lighting rewrite'."
            ): str,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        manager = async_get_manager(hass)
        if manager.state is not BackupManagerState.IDLE:
            return error_result(
                f"Backup manager is busy ({manager.state}). Try again when it is idle."
            )
        create = manager.config.data.create_backup
        agent_ids = list(create.agent_ids) or [LOCAL_AGENT]
        new_backup = await manager.async_initiate_backup(
            agent_ids=agent_ids,
            include_addons=create.include_addons,
            include_all_addons=create.include_all_addons,
            include_database=True,
            include_folders=create.include_folders,
            include_homeassistant=True,
            name=args.get("name"),
            password=create.password,
        )
        return ToolResult(
            data={
                "backup_job_id": new_backup.backup_job_id,
                "agents": agent_ids,
                "state": manager.state,
            }
        )


class ListBackupsTool(HaMcpTool):
    """List backups and the manager state."""

    name = f"{DOMAIN}__list_backups"
    title = "List backups"
    description = (
        "List existing backups (newest first) with their locations, and report whether a "
        "backup is currently in progress."
    )
    annotations = READ_ONLY
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "limit", description="Maximum number of backups to return.", default=10
            ): probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=100)),
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        manager = async_get_manager(hass)
        backups, agent_errors = await manager.async_get_backups()
        items: list[JsonValueType] = []
        for backup in sorted(backups.values(), key=lambda b: b.date, reverse=True)[: args["limit"]]:
            item: JsonObjectType = {
                "backup_id": backup.backup_id,
                "name": backup.name,
                "date": backup.date,
                "agents": sorted(backup.agents),
                "with_automatic_settings": bool(backup.with_automatic_settings),
            }
            if backup.failed_agent_ids:
                item["failed_agents"] = sorted(backup.failed_agent_ids)
            items.append(item)
        result: JsonObjectType = {
            "state": manager.state,
            "total": len(backups),
            "backups": items,
        }
        if agent_errors:
            result["agent_errors"] = {k: str(v) for k, v in agent_errors.items()}
        return ToolResult(data=result)
