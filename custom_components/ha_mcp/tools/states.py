"""Unrestricted reads: current states, recorded history, and the logbook.

Core's Assist tools only see entities exposed to Assist, and core's history tool returns
long-term statistics (numeric sensors with a state class). An administrator fixing automations
needs the raw picture: any entity, any state, recent changes, and the logbook's "why".
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, override

import probatio
from homeassistant.components.logbook.helpers import (
    async_determine_event_types,
    async_filter_entities,
)
from homeassistant.components.logbook.processor import EventProcessor
from homeassistant.components.recorder import get_instance, history
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.llm import LLMContext, ToolResult
from homeassistant.util import dt as dt_util
from homeassistant.util.json import JsonObjectType, JsonValueType

from ..const import DOMAIN, HISTORY_ROW_LIMIT, LIST_LIMIT, LOGBOOK_LIMIT, MAX_HISTORY_ENTITIES
from .base import READ_ONLY, HaMcpTool, error_result

_ENTITY_IDS = probatio.All(probatio.EnsureList(), [cv.entity_id], probatio.Length(min=1))
_OFFSET = probatio.Optional(
    "offset", description="Number of items to skip (use next_offset).", default=0
)
_OFFSET_SCHEMA = probatio.All(probatio.Coerce(int), probatio.Range(min=0))


def _parse_time(value: str | None, default: datetime) -> datetime | None:
    if value is None:
        return default
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(parsed)


def _require_recorder(hass: HomeAssistant) -> None:
    if "recorder" not in hass.config.components:
        raise HomeAssistantError("The recorder integration is not loaded.")


def _json_safe(value: Any) -> JsonValueType:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class GetStatesTool(HaMcpTool):
    """Read current states of any entities."""

    name = f"{DOMAIN}__get_states"
    title = "Get states"
    description = (
        "Read the current state of entities regardless of Assist exposure. Filter by "
        "entity_ids, domain, area_id, or state (e.g. 'unavailable' to list everything "
        f"offline). Returns at most {LIST_LIMIT} entities per call, sorted by entity_id."
    )
    annotations = READ_ONLY
    parameters = probatio.Schema(
        {
            probatio.Optional("entity_ids", description="Specific entity ids."): _ENTITY_IDS,
            probatio.Optional("domain", description="Only this domain, e.g. 'light'."): str,
            probatio.Optional("area_id", description="Only entities in this area."): str,
            probatio.Optional(
                "state", description="Only entities whose state equals this value."
            ): str,
            probatio.Optional(
                "include_attributes",
                description="Include each entity's attributes (larger result).",
                default=False,
            ): bool,
            _OFFSET: _OFFSET_SCHEMA,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        if entity_ids := args.get("entity_ids"):
            states = [s for e in entity_ids if (s := hass.states.get(e)) is not None]
            missing = [e for e in entity_ids if hass.states.get(e) is None]
        else:
            states = hass.states.async_all(args.get("domain"))
            missing = []
        if area_id := args.get("area_id"):
            ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
            if ar.async_get(hass).async_get_area(area_id) is None:
                return error_result(f"Area '{area_id}' not found.")

            def in_area(state: State) -> bool:
                entry = ent_reg.async_get(state.entity_id)
                if entry is None:
                    return False
                if entry.area_id:
                    return entry.area_id == area_id
                device = dev_reg.async_get(entry.device_id) if entry.device_id else None
                return device is not None and device.area_id == area_id

            states = [s for s in states if in_area(s)]
        if (wanted := args.get("state")) is not None:
            states = [s for s in states if s.state == wanted]
        states.sort(key=lambda s: s.entity_id)
        offset: int = args["offset"]
        page = states[offset : offset + LIST_LIMIT]
        items: list[JsonValueType] = []
        for state in page:
            item: JsonObjectType = {
                "entity_id": state.entity_id,
                "name": state.name,
                "state": state.state,
                "last_changed": state.last_changed.isoformat(),
            }
            if args["include_attributes"]:
                item["attributes"] = _json_safe(dict(state.attributes))
            items.append(item)
        result: JsonObjectType = {"states": items, "total": len(states)}
        if missing:
            result["missing"] = list[JsonValueType](missing)
        if (next_offset := offset + LIST_LIMIT) < len(states):
            result["next_offset"] = next_offset
        return ToolResult(data=result)


class GetHistoryTool(HaMcpTool):
    """Recorded state changes for entities."""

    name = f"{DOMAIN}__get_history"
    title = "Get state history"
    description = (
        "Recorded state changes (not statistics) for up to "
        f"{MAX_HISTORY_ENTITIES} entities in a time window, oldest first, at most "
        f"{HISTORY_ROW_LIMIT} rows. Works for any entity, including binary sensors, locks and "
        "automations. Default window: the last 24 hours. Times are ISO 8601; naive times are "
        "interpreted in Home Assistant's time zone."
    )
    annotations = READ_ONLY
    parameters = probatio.Schema(
        {
            probatio.Required("entity_ids", description="Entity ids to query."): probatio.All(
                _ENTITY_IDS, probatio.Length(max=MAX_HISTORY_ENTITIES)
            ),
            probatio.Optional("start_time", description="Window start (ISO 8601)."): str,
            probatio.Optional("end_time", description="Window end (ISO 8601), default now."): str,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        now = dt_util.utcnow()
        end = _parse_time(args.get("end_time"), now)
        start = _parse_time(args.get("start_time"), (end or now) - timedelta(hours=24))
        if start is None or end is None:
            return error_result("start_time/end_time must be ISO 8601 datetimes.")
        if start >= end:
            return error_result("start_time must be before end_time.")
        entity_ids: list[str] = args["entity_ids"]
        _require_recorder(hass)
        states = await get_instance(hass).async_add_executor_job(
            lambda: history.get_significant_states(
                hass,
                start,
                end,
                entity_ids,
                include_start_time_state=True,
                significant_changes_only=False,  # every state change, not just "significant"
                minimal_response=True,
                no_attributes=True,
            )
        )
        rows: list[JsonValueType] = []
        truncated = False
        for entity_id in entity_ids:
            for item in states.get(entity_id, []):
                if len(rows) >= HISTORY_ROW_LIMIT:
                    truncated = True
                    break
                if isinstance(item, State):
                    rows.append(
                        {
                            "entity_id": entity_id,
                            "state": item.state,
                            "last_changed": item.last_changed.isoformat(),
                        }
                    )
                else:  # minimal_response dicts after the first row
                    rows.append(
                        {
                            "entity_id": entity_id,
                            "state": item.get("state"),
                            "last_changed": _json_safe(item.get("last_changed") or item.get("lc")),
                        }
                    )
        result: JsonObjectType = {
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "rows": rows,
        }
        if truncated:
            result["truncated"] = True
        return ToolResult(data=result)


class GetLogbookTool(HaMcpTool):
    """Logbook entries: what happened and what caused it."""

    name = f"{DOMAIN}__get_logbook"
    title = "Get logbook"
    description = (
        "Logbook entries for a time window, oldest first: state changes with the automation, "
        "script, or user that caused them (context). Optionally filter to entity_ids. At most "
        f"{LOGBOOK_LIMIT} entries. Default window: the last 24 hours."
    )
    annotations = READ_ONLY
    parameters = probatio.Schema(
        {
            probatio.Optional("start_time", description="Window start (ISO 8601)."): str,
            probatio.Optional("end_time", description="Window end (ISO 8601), default now."): str,
            probatio.Optional("entity_ids", description="Only these entities."): _ENTITY_IDS,
            _OFFSET: _OFFSET_SCHEMA,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        if "logbook" not in hass.config.components:
            return error_result("The logbook integration is not loaded.")
        _require_recorder(hass)
        now = dt_util.utcnow()
        end = _parse_time(args.get("end_time"), now)
        start = _parse_time(args.get("start_time"), (end or now) - timedelta(hours=24))
        if start is None or end is None:
            return error_result("start_time/end_time must be ISO 8601 datetimes.")
        if start >= end:
            return error_result("start_time must be before end_time.")
        entity_ids = args.get("entity_ids")
        if entity_ids:
            entity_ids = async_filter_entities(hass, entity_ids)
            if not entity_ids:
                return ToolResult(data={"entries": [], "total": 0})
        event_types = async_determine_event_types(hass, entity_ids, None)
        processor = EventProcessor(
            hass, event_types, entity_ids, None, None, timestamp=True, include_entity_name=True
        )
        events = await get_instance(hass).async_add_executor_job(processor.get_events, start, end)
        offset: int = args["offset"]
        page = events[offset : offset + LOGBOOK_LIMIT]
        entries: list[JsonValueType] = []
        for event in page:
            entry: JsonObjectType = {}
            for key in (
                "when",
                "entity_id",
                "name",
                "state",
                "message",
                "domain",
                "context_event_type",
                "context_domain",
                "context_entity_id",
                "context_name",
                "context_user_id",
                "context_message",
            ):
                if (value := event.get(key)) not in (None, ""):
                    entry[key] = _json_safe(value)
            if isinstance(when := event.get("when"), (int, float)):
                entry["when"] = dt_util.utc_from_timestamp(when).isoformat()
            entries.append(entry)
        result: JsonObjectType = {
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "entries": entries,
            "total": len(events),
        }
        if (next_offset := offset + LOGBOOK_LIMIT) < len(events):
            result["next_offset"] = next_offset
        return ToolResult(data=result)
