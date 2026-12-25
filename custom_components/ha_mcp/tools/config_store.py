"""Read-modify-write access to automations.yaml and scripts.yaml.

Mirrors the UI editor's own write path (homeassistant/components/config/view.py): YAML load
and atomic write in the executor, one asyncio.Lock per file so concurrent edits serialise, and
the same key ordering the editor produces so diffs stay readable.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

from homeassistant.const import CONF_ID
from homeassistant.core import HomeAssistant
from homeassistant.util.file import write_utf8_file_atomic
from homeassistant.util.yaml import dump, load_yaml

_LOCKS: dict[str, asyncio.Lock] = {}

# The editor writes these first, in this order, then any remaining keys.
_AUTOMATION_KEY_ORDER = (
    "alias",
    "description",
    "triggers",
    "trigger",
    "conditions",
    "condition",
    "actions",
    "action",
)


def _lock(path: str) -> asyncio.Lock:
    return _LOCKS.setdefault(path, asyncio.Lock())


def _read(path: str) -> Any:
    if not os.path.isfile(path):
        return None
    return load_yaml(path)


def _write(path: str, data: Any) -> None:
    contents = dump(data)  # dump first so a serialisation error cannot truncate the file
    write_utf8_file_atomic(path, contents)


def ordered_automation(config_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Return the automation config with `id` first and the editor's key order."""
    value: dict[str, Any] = {CONF_ID: config_id}
    for key in _AUTOMATION_KEY_ORDER:
        if key in config:
            value[key] = config[key]
    for key, item in config.items():
        if key != CONF_ID:
            value.setdefault(key, item)
    return value


class AutomationsFile:
    """automations.yaml: a list of dicts keyed by `id`."""

    def __init__(self, hass: HomeAssistant, path: str) -> None:
        self.hass = hass
        self.path = path

    async def async_read(self) -> list[dict[str, Any]]:
        data = await self.hass.async_add_executor_job(_read, self.path)
        return data if isinstance(data, list) else []

    async def async_upsert(self, config_id: str, config: dict[str, Any]) -> bool:
        """Insert or replace the automation; return True if it already existed."""
        async with _lock(self.path):
            data = await self.async_read()
            new_value = ordered_automation(config_id, config)
            existed = False
            for index, current in enumerate(data):
                if CONF_ID not in current:
                    # Hand-copied automations without ids: the editor assigns one, so do we.
                    current[CONF_ID] = uuid.uuid4().hex
                elif str(current[CONF_ID]) == config_id:
                    data[index] = new_value
                    existed = True
            if not existed:
                data.append(new_value)
            await self.hass.async_add_executor_job(_write, self.path, data)
            return existed

    async def async_delete(self, config_id: str) -> bool:
        """Remove the automation; return False if it was not in the file."""
        async with _lock(self.path):
            data = await self.async_read()
            kept = [item for item in data if str(item.get(CONF_ID)) != config_id]
            if len(kept) == len(data):
                return False
            await self.hass.async_add_executor_job(_write, self.path, kept)
            return True


class ScriptsFile:
    """scripts.yaml: a dict keyed by script id (slug)."""

    def __init__(self, hass: HomeAssistant, path: str) -> None:
        self.hass = hass
        self.path = path

    async def async_read(self) -> dict[str, dict[str, Any]]:
        data = await self.hass.async_add_executor_job(_read, self.path)
        return data if isinstance(data, dict) else {}

    async def async_upsert(self, config_id: str, config: dict[str, Any]) -> bool:
        async with _lock(self.path):
            data = await self.async_read()
            existed = config_id in data
            data[config_id] = config
            await self.hass.async_add_executor_job(_write, self.path, data)
            return existed

    async def async_delete(self, config_id: str) -> bool:
        async with _lock(self.path):
            data = await self.async_read()
            if config_id not in data:
                return False
            del data[config_id]
            await self.hass.async_add_executor_job(_write, self.path, data)
            return True
