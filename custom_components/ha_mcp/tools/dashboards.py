"""Lovelace dashboard read/write (storage-mode dashboards).

Uses the same objects the frontend's websocket commands use: `LovelaceConfig.async_load` and
`async_save` on the entries in `hass.data[LOVELACE_DATA].dashboards`. Creating or deleting a
dashboard is deliberately out of scope for now: the DashboardsCollection that registers side
panels is a local in lovelace's setup, so a dashboard created behind its back would not get a
panel until restart. Create the dashboard once in the UI; edit it here.
"""

from __future__ import annotations

from typing import Any, override

import probatio
from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.components.lovelace.const import ConfigNotFound
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.llm import LLMContext, ToolResult
from homeassistant.util.json import JsonObjectType, JsonValueType

from ..const import DOMAIN
from .base import READ_ONLY, WRITE, HaMcpTool, error_result

DEFAULT_URL_PATH = "lovelace"

_URL_PATH = probatio.Optional(
    "url_path",
    description=(
        "Dashboard url_path as shown in the sidebar link, e.g. 'home-main'. Omit or pass "
        "'lovelace' for the default Overview dashboard."
    ),
    default=DEFAULT_URL_PATH,
)


def _dashboards(hass: HomeAssistant) -> dict[str | None, LovelaceConfig]:
    if LOVELACE_DATA not in hass.data:
        raise HomeAssistantError("The lovelace integration is not loaded.")
    return hass.data[LOVELACE_DATA].dashboards


def _resolve(hass: HomeAssistant, url_path: str) -> LovelaceConfig | None:
    dashboards = _dashboards(hass)
    if url_path == DEFAULT_URL_PATH:
        # Recent HA registers the default Overview both under None and under "lovelace".
        return dashboards.get(DEFAULT_URL_PATH) or dashboards.get(None)
    return dashboards.get(url_path)


def _iter_dashboards(hass: HomeAssistant) -> list[tuple[str, LovelaceConfig]]:
    """Dashboards keyed by their public url_path, the default one listed once."""
    dashboards = _dashboards(hass)
    items: dict[str, LovelaceConfig] = {}
    for key, config in dashboards.items():
        items.setdefault(key or DEFAULT_URL_PATH, config)
    return sorted(items.items(), key=lambda kv: (kv[0] != DEFAULT_URL_PATH, kv[0]))


class ListDashboardsTool(HaMcpTool):
    """List dashboards."""

    name = f"{DOMAIN}__list_dashboards"
    title = "List dashboards"
    description = (
        "List the dashboards with their url_path, mode (storage dashboards are editable, "
        "yaml ones are read-only), title and icon."
    )
    annotations = READ_ONLY

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        items: list[JsonValueType] = []
        for url_path, config in _iter_dashboards(hass):
            info = await config.async_get_info()
            item: JsonObjectType = {
                "url_path": url_path,
                "mode": config.mode,
                "editable": config.mode == "storage",
            }
            for field in ("title", "icon", "views"):
                if (value := info.get(field)) is not None:
                    item[field] = value
            if config.config and (title := config.config.get("title")):
                item.setdefault("title", title)
            items.append(item)
        return ToolResult(data={"dashboards": items})


class GetDashboardTool(HaMcpTool):
    """Read a dashboard configuration."""

    name = f"{DOMAIN}__get_dashboard"
    title = "Get dashboard"
    description = (
        "Get a dashboard's full configuration (views, sections, cards), or a single view by "
        "index to keep the result small. Use ha_mcp__list_dashboards to find url_path."
    )
    annotations = READ_ONLY
    parameters = probatio.Schema(
        {
            _URL_PATH: str,
            probatio.Optional(
                "view", description="Zero-based index of a single view to return."
            ): probatio.All(probatio.Coerce(int), probatio.Range(min=0)),
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config = _resolve(hass, args["url_path"])
        if config is None:
            return error_result(f"Dashboard '{args['url_path']}' not found.")
        result: JsonObjectType = {"url_path": args["url_path"], "mode": config.mode}
        try:
            data = await config.async_load(False)
        except ConfigNotFound:
            # Never saved: HA auto-generates it from areas/entities at render time.
            result["auto_generated"] = True
            result["config"] = None
            return ToolResult(data=result)
        if (view := args.get("view")) is not None:
            views = data.get("views") or []
            if view >= len(views):
                return error_result(
                    f"Dashboard has {len(views)} views; index {view} is out of range."
                )
            result["view"] = view
            result["config"] = views[view]
        else:
            result["config"] = data
        return ToolResult(data=result)


class SaveDashboardTool(HaMcpTool):
    """Replace a storage dashboard's configuration."""

    name = f"{DOMAIN}__save_dashboard"
    title = "Save dashboard"
    description = (
        "Replace the whole configuration of a storage-mode dashboard. Read it first with "
        "ha_mcp__get_dashboard, change what you need, and send the complete config back "
        "(a partial config would remove the rest). The frontend validates cards when it "
        "renders them, so prefer dry_run=true then a visual check for anything large."
    )
    annotations = WRITE
    parameters = probatio.Schema(
        {
            _URL_PATH: str,
            probatio.Required(
                "config", description="Complete dashboard configuration object."
            ): dict,
            probatio.Optional(
                "dry_run",
                description="Check shape and target only; do not save.",
                default=False,
            ): bool,
        }
    )

    @override
    async def async_run(
        self, hass: HomeAssistant, args: dict[str, Any], llm_context: LLMContext
    ) -> ToolResult:
        config = _resolve(hass, args["url_path"])
        if config is None:
            return error_result(f"Dashboard '{args['url_path']}' not found.")
        if config.mode != "storage":
            return error_result(
                f"Dashboard '{args['url_path']}' is a YAML dashboard and cannot be saved here."
            )
        new_config: dict[str, Any] = args["config"]
        views = new_config.get("views")
        if "strategy" not in new_config and not isinstance(views, list):
            return error_result("config must contain a 'views' list (or a 'strategy').")
        result: JsonObjectType = {
            "url_path": args["url_path"],
            "views": len(views) if isinstance(views, list) else 0,
        }
        if args["dry_run"]:
            result["dry_run"] = True
            return ToolResult(data=result)
        await config.async_save(new_config)
        result["saved"] = True
        return ToolResult(data=result)
