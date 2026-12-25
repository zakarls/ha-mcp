"""Backup tools against the real BackupManager object with its I/O mocked out."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.backup import async_get_manager
from homeassistant.components.backup.manager import BackupManagerState, NewBackup
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component

from .conftest import call_tool


@pytest.fixture
async def backup(hass: HomeAssistant, hass_storage: dict) -> None:
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()


async def test_create_backup_uses_automatic_settings_and_returns_job(
    hass: HomeAssistant, api_instance: llm.APIInstance, backup: None
) -> None:
    manager = async_get_manager(hass)
    manager.config.data.create_backup.agent_ids = ["backup.local", "cloud.cloud"]
    with patch.object(
        manager, "async_initiate_backup", AsyncMock(return_value=NewBackup(backup_job_id="job1"))
    ) as initiate:
        result = await call_tool(api_instance, "create_backup", name="before rewrite")
    assert result.error is False
    assert result.data["backup_job_id"] == "job1"
    assert result.data["agents"] == ["backup.local", "cloud.cloud"]
    kwargs = initiate.await_args.kwargs
    assert kwargs["name"] == "before rewrite"
    assert kwargs["include_homeassistant"] is True
    assert kwargs["include_database"] is True


async def test_create_backup_defaults_to_local_agent(
    hass: HomeAssistant, api_instance: llm.APIInstance, backup: None
) -> None:
    manager = async_get_manager(hass)
    manager.config.data.create_backup.agent_ids = []
    with patch.object(
        manager, "async_initiate_backup", AsyncMock(return_value=NewBackup(backup_job_id="j"))
    ) as initiate:
        result = await call_tool(api_instance, "create_backup")
    assert result.error is False
    assert initiate.await_args.kwargs["agent_ids"] == ["backup.local"]


async def test_create_backup_refuses_when_busy(
    hass: HomeAssistant, api_instance: llm.APIInstance, backup: None
) -> None:
    manager = async_get_manager(hass)
    with (
        patch.object(type(manager), "state", new=BackupManagerState.CREATE_BACKUP),
        patch.object(manager, "async_initiate_backup", AsyncMock()) as initiate,
    ):
        result = await call_tool(api_instance, "create_backup")
    assert result.error is True
    assert "busy" in result.data["error"]
    initiate.assert_not_called()


async def test_list_backups(
    hass: HomeAssistant, api_instance: llm.APIInstance, backup: None
) -> None:
    manager = async_get_manager(hass)
    older = MagicMock(
        backup_id="b1",
        name="Old",
        date="2026-12-01T05:16:00+00:00",
        agents={"backup.local": 1},
        with_automatic_settings=True,
        failed_agent_ids=[],
    )
    newer = MagicMock(
        backup_id="b2",
        name="New",
        date="2026-12-20T09:33:00+00:00",
        agents={"backup.local": 1, "cloud.cloud": 1},
        with_automatic_settings=None,
        failed_agent_ids=["cloud.cloud"],
    )
    with patch.object(
        manager,
        "async_get_backups",
        AsyncMock(return_value=({"b1": older, "b2": newer}, {"cloud.cloud": Exception("offline")})),
    ):
        result = await call_tool(api_instance, "list_backups", limit=1)
    assert result.error is False
    assert result.data["total"] == 2
    assert [b["backup_id"] for b in result.data["backups"]] == ["b2"]
    assert result.data["backups"][0]["failed_agents"] == ["cloud.cloud"]
    assert result.data["agent_errors"] == {"cloud.cloud": "offline"}
    assert result.data["state"] == "idle"


async def test_backup_tools_report_missing_integration(api_instance: llm.APIInstance) -> None:
    result = await call_tool(api_instance, "list_backups")
    assert result.error is True
    assert "not available" in result.data["error"]
