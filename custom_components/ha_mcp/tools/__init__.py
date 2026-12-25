"""All ha_mcp tools, in the order clients list them."""

from __future__ import annotations

from homeassistant.helpers.llm import Tool

from .automations import (
    DeleteAutomationTool,
    DeleteScriptTool,
    WriteAutomationTool,
    WriteScriptTool,
)
from .backups import CreateBackupTool, ListBackupsTool
from .dashboards import GetDashboardTool, ListDashboardsTool, SaveDashboardTool
from .states import GetHistoryTool, GetLogbookTool, GetStatesTool
from .system import CheckConfigTool, RestartTool


def build_tools() -> list[Tool]:
    """Return fresh tool instances (tools are stateless)."""
    return [
        WriteAutomationTool(),
        DeleteAutomationTool(),
        WriteScriptTool(),
        DeleteScriptTool(),
        ListDashboardsTool(),
        GetDashboardTool(),
        SaveDashboardTool(),
        CreateBackupTool(),
        ListBackupsTool(),
        CheckConfigTool(),
        RestartTool(),
        GetStatesTool(),
        GetHistoryTool(),
        GetLogbookTool(),
    ]
