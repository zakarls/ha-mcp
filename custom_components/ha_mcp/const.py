"""Constants for the HA MCP admin tools integration."""

from __future__ import annotations

DOMAIN = "ha_mcp"
API_ID = DOMAIN
API_NAME = "HA MCP admin tools"

# Mirrors core's self-pagination (automation/script list tools use 50; history uses 500 rows).
LIST_LIMIT = 50
HISTORY_ROW_LIMIT = 500
LOGBOOK_LIMIT = 200
MAX_HISTORY_ENTITIES = 10

# Prompt fragment served to every client that selects this API. Keep it short: it is sent
# with every request. House-specific constraints live here because the tools below cannot
# enforce them (service calls happen through core's homeassistant__call_action).
API_PROMPT = (
    "HA MCP admin tools extend Home Assistant's built-in admin tools with configuration "
    "writes: automations and scripts (create/update/delete), dashboards (read/save), backups, "
    "config check, and a gated restart, plus unrestricted state/history/logbook reads. "
    "Before deleting or rewriting anything that is hard to undo, create a backup with "
    "ha_mcp__create_backup. Use dry_run=true to validate a change without applying it. "
    "Destructive tools require confirm=true. "
    "Naming convention for anything you create or rename: entity_id = "
    "<domain>.<area>_<thing>_<function>; names that already imply a location (porch_light, "
    "front_door) skip the area prefix. The front door lock cannot lock itself (misaligned "
    "strike plate): never call lock.lock on lock.front_door; automations may only notify."
)
