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

# Option: free-text house rules appended to the prompt (naming conventions, devices that must
# never be driven a certain way, ...). Set in the integration's Configure dialog.
CONF_INSTRUCTIONS = "instructions"

# Prompt fragment served to every client that selects this API. Generic on purpose: anything
# specific to one home belongs in CONF_INSTRUCTIONS, not in code.
API_PROMPT = (
    "HA MCP admin tools extend Home Assistant's built-in admin tools with configuration "
    "writes: automations and scripts (create/update/delete), dashboards (read/save), backups, "
    "config check, and a gated restart, plus unrestricted state/history/logbook reads. "
    "Before deleting or rewriting anything that is hard to undo, create a backup with "
    "ha_mcp__create_backup. Use dry_run=true to validate a change without applying it. "
    "Destructive tools require confirm=true."
)
