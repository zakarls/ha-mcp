"""Automation and script writes: real YAML files in a temp config dir, real validators,
real reload (configuration.yaml is mocked to include the files we write)."""

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.util.yaml import load_yaml

from .conftest import call_tool

VALID_AUTOMATION = {
    "alias": "Porch on at sunset",
    "description": "Test automation",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.porch_motion", "to": "on"}],
    "conditions": [],
    "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}],
    "mode": "single",
}

VALID_SCRIPT = {
    "alias": "Goodnight",
    "sequence": [{"action": "light.turn_off", "target": {"entity_id": "light.den_lamp"}}],
    "mode": "single",
}


@pytest.fixture
def config_dir(hass: HomeAssistant, tmp_path: Path) -> Path:
    """Point HA's config dir at a temp folder and make reloads read the files we write."""
    hass.config.config_dir = str(tmp_path)

    def _load_yaml_config_file(path: str, secrets=None):  # noqa: ANN001
        automations = tmp_path / "automations.yaml"
        scripts = tmp_path / "scripts.yaml"
        return {
            "automation": load_yaml(str(automations)) if automations.exists() else [],
            "script": load_yaml(str(scripts)) if scripts.exists() else {},
        }

    with patch("homeassistant.config.load_yaml_config_file", side_effect=_load_yaml_config_file):
        yield tmp_path


async def test_write_automation_creates_file_entity_and_reloads(
    hass: HomeAssistant, api_instance: llm.APIInstance, config_dir: Path
) -> None:
    result = await call_tool(api_instance, "write_automation", config=VALID_AUTOMATION)
    assert result.error is False, result.data
    assert result.data["action"] == "create"
    config_id = result.data["id"]
    assert len(config_id) == 32  # uuid4 hex

    on_disk = load_yaml(str(config_dir / "automations.yaml"))
    assert on_disk[0]["id"] == config_id
    assert list(on_disk[0])[:3] == ["id", "alias", "description"]  # editor key order

    await hass.async_block_till_done()
    assert result.data["entity_id"] == "automation.porch_on_at_sunset"
    assert hass.states.get("automation.porch_on_at_sunset") is not None


async def test_write_automation_replaces_existing_by_id(
    hass: HomeAssistant, api_instance: llm.APIInstance, config_dir: Path
) -> None:
    first = await call_tool(api_instance, "write_automation", config=VALID_AUTOMATION)
    config_id = first.data["id"]
    await hass.async_block_till_done()

    changed = {**VALID_AUTOMATION, "alias": "Porch on at dusk"}
    second = await call_tool(api_instance, "write_automation", id=config_id, config=changed)
    assert second.error is False, second.data
    assert second.data["action"] == "update"

    on_disk = load_yaml(str(config_dir / "automations.yaml"))
    assert len(on_disk) == 1
    assert on_disk[0]["alias"] == "Porch on at dusk"


async def test_write_automation_dry_run_writes_nothing(
    api_instance: llm.APIInstance, config_dir: Path
) -> None:
    result = await call_tool(
        api_instance, "write_automation", config=VALID_AUTOMATION, dry_run=True
    )
    assert result.error is False
    assert result.data["dry_run"] is True and result.data["valid"] is True
    assert not (config_dir / "automations.yaml").exists()


async def test_write_automation_invalid_config_is_reported_structurally(
    api_instance: llm.APIInstance, config_dir: Path
) -> None:
    bad = {"alias": "Broken", "triggers": [{"trigger": "no_such_trigger"}], "actions": []}
    result = await call_tool(api_instance, "write_automation", config=bad)
    assert result.error is True
    assert result.data["error"] == "Configuration is not valid."
    assert result.data["validation_errors"]  # located errors from HA's validator
    assert not (config_dir / "automations.yaml").exists()


async def test_delete_automation(
    hass: HomeAssistant, api_instance: llm.APIInstance, config_dir: Path
) -> None:
    created = await call_tool(api_instance, "write_automation", config=VALID_AUTOMATION)
    config_id = created.data["id"]
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get_entity_id("automation", "automation", config_id)

    result = await call_tool(api_instance, "delete_automation", id=config_id, confirm=True)
    assert result.error is False, result.data
    assert result.data["deleted"] is True
    assert load_yaml(str(config_dir / "automations.yaml")) == []
    assert er.async_get(hass).async_get_entity_id("automation", "automation", config_id) is None

    missing = await call_tool(api_instance, "delete_automation", id="nope", confirm=True)
    assert missing.error is True


async def test_write_and_delete_script(
    hass: HomeAssistant, api_instance: llm.APIInstance, config_dir: Path
) -> None:
    result = await call_tool(api_instance, "write_script", id="goodnight", config=VALID_SCRIPT)
    assert result.error is False, result.data
    assert result.data == {
        "id": "goodnight",
        "action": "create",
        "valid": True,
        "entity_id": "script.goodnight",
    }
    assert load_yaml(str(config_dir / "scripts.yaml")) == {"goodnight": VALID_SCRIPT}
    await hass.async_block_till_done()
    assert hass.states.get("script.goodnight") is not None

    update = await call_tool(
        api_instance, "write_script", id="goodnight", config={**VALID_SCRIPT, "alias": "Night"}
    )
    assert update.data["action"] == "update"

    deleted = await call_tool(api_instance, "delete_script", id="goodnight", confirm=True)
    assert deleted.error is False
    assert load_yaml(str(config_dir / "scripts.yaml")) == {}


async def test_write_script_rejects_bad_id_and_config(
    api_instance: llm.APIInstance, config_dir: Path
) -> None:
    bad_id = await call_tool(api_instance, "write_script", id="Not A Slug", config=VALID_SCRIPT)
    assert bad_id.error is True and "Invalid arguments" in bad_id.data["error"]

    bad_config = await call_tool(
        api_instance, "write_script", id="ok", config={"sequence": [{"action": 42}]}
    )
    assert bad_config.error is True
    assert bad_config.data["error"] == "Configuration is not valid."
