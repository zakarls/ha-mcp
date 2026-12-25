"""ha-mcp — standalone Model Context Protocol server for a Home Assistant instance.

Gives Claude read / control / edit access to Home Assistant over its REST + WebSocket APIs.

Modes
  stdio (default)      python server.py                       — Claude Code / Claude Desktop on a PC
  http                 python server.py --http PORT --host H  — streamable-HTTP at /mcp (bearer-token protected)
Where HA is
  as a HAOS add-on     SUPERVISOR_TOKEN is present -> talks to http://supervisor/core (no long-lived token needed)
  standalone           .env next to this file: HA_TOKEN, HA_URL_LOCAL, HA_URL_REMOTE (local first, remote fallback),
                       optional HA_MCP_INSTRUCTIONS (house rules appended to the server instructions)
Auth for http mode
  MCP_TOKEN env, or add-on option "mcp_token" (/data/options.json). Empty token = refuse to start in http mode.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import websockets
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

# Standalone: .env next to this file, else the repo-root .env (one file for the whole project).
load_dotenv(Path(__file__).parent / ".env")
load_dotenv(Path(__file__).parent.parent / ".env")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keep request chatter off the stdio channel
logging.getLogger("websockets").setLevel(logging.WARNING)

# --- add-on options (HAOS mounts them at /data/options.json) ---
_OPTIONS: dict[str, Any] = {}
try:
    _OPTIONS = json.loads(Path("/data/options.json").read_text())
except Exception:
    pass

SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
HA_TOKEN = SUPERVISOR_TOKEN or os.environ.get("HA_TOKEN", "")
HA_URL_LOCAL = os.environ.get("HA_URL_LOCAL", "http://homeassistant.local:8123").rstrip("/")
HA_URL_REMOTE = os.environ.get("HA_URL_REMOTE", "").rstrip("/")
MCP_TOKEN = os.environ.get("MCP_TOKEN") or str(_OPTIONS.get("mcp_token") or "")

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


# ---------------------------------------------------------------------------
# Connection: Supervisor proxy when running as an add-on; else local first, remote fallback
# ---------------------------------------------------------------------------


class HAConnection:
    def __init__(self) -> None:
        self.base: str | None = None
        self.mode: str = "unknown"
        self._probed_at: float = 0.0

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}

    def ws_url(self, base: str) -> str:
        if self.mode == "supervisor":
            return "ws://supervisor/core/websocket"
        return base.replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"

    async def _try(self, base: str, timeout: float) -> bool:
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.get(f"{base}/api/", headers=self.headers)
                return r.status_code == 200
        except Exception:
            return False

    async def probe(self, force: bool = False) -> str:
        if not force and self.base and (time.time() - self._probed_at) < 300:
            return self.base
        if SUPERVISOR_TOKEN:
            self.base, self.mode = "http://supervisor/core", "supervisor"
        elif await self._try(HA_URL_LOCAL, 2.0):
            self.base, self.mode = HA_URL_LOCAL, "local"
        elif HA_URL_REMOTE and await self._try(HA_URL_REMOTE, 10.0):
            self.base, self.mode = HA_URL_REMOTE, "remote"
        else:
            self.base, self.mode = None, "unreachable"
            raise RuntimeError(
                f"Home Assistant unreachable: local {HA_URL_LOCAL} and remote {HA_URL_REMOTE or '(none)'} both failed."
            )
        self._probed_at = time.time()
        return self.base

    async def rest(self, method: str, path: str, body: Any = None, timeout: float = 30.0) -> Any:
        base = await self.probe()
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.request(
                    method,
                    f"{base}{path}",
                    headers=self.headers,
                    content=json.dumps(body) if body is not None else None,
                )
        except httpx.HTTPError as e:
            self._probed_at = 0.0  # force re-probe next call
            raise RuntimeError(f"HA request failed ({self.mode}): {e}") from e
        if r.status_code >= 400:
            raise RuntimeError(f"HA {method} {path} -> {r.status_code}: {r.text[:400]}")
        if not r.content:
            return None
        try:
            return r.json()
        except ValueError:
            return r.text

    async def ws(self, commands: list[dict[str, Any]], timeout: float = 60.0) -> list[Any]:
        """Run WebSocket API commands sequentially on one authenticated connection; return each result."""
        base = await self.probe()
        url = self.ws_url(base)
        kw: dict[str, Any] = {"max_size": 64 * 1024 * 1024, "open_timeout": 20}
        if url.startswith("wss://"):
            kw["ssl"] = ssl.create_default_context()
        results: list[Any] = []
        last_err: Exception | None = None
        for attempt in range(3):  # the remote proxy occasionally resets the first TLS handshake
            try:
                async with websockets.connect(url, **kw) as ws:
                    await ws.recv()  # auth_required
                    await ws.send(json.dumps({"type": "auth", "access_token": HA_TOKEN}))
                    auth = json.loads(await ws.recv())
                    if auth.get("type") != "auth_ok":
                        raise RuntimeError(f"WebSocket auth failed: {auth}")
                    for i, cmd in enumerate(commands, start=1):
                        await ws.send(json.dumps({"id": i, **cmd}))
                        while True:
                            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                            if msg.get("id") == i and msg.get("type") == "result":
                                break
                        if not msg.get("success"):
                            raise RuntimeError(f"WS {cmd.get('type')} failed: {msg.get('error')}")
                        results.append(msg.get("result"))
                    return results
            except (ConnectionResetError, OSError) as e:
                last_err = e
                results = []
                await asyncio.sleep(1.5)
        raise RuntimeError(f"WebSocket unreachable after retries: {last_err}")


ha = HAConnection()


def J(obj: Any) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False, default=str)


def _iso_hours_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

server = MCPServer(
    name="ha-mcp",
    title="Home Assistant",
    log_level="WARNING",
    instructions=os.environ.get(
        "HA_MCP_INSTRUCTIONS",
        "Tools for a Home Assistant instance. Before edits that are hard to undo (deleting "
        "automations/integrations, bulk renames), call create_backup. call_service is the "
        "universal control tool; prefer the specific edit tools for configuration changes.",
    ),
)


# ----------------------------- status / read -------------------------------


@server.tool(annotations=READ)
async def ha_status() -> str:
    """Connectivity check: how HA is reached (supervisor/local/remote), HA version, location, entity counts."""
    await ha.probe(force=True)
    cfg = await ha.rest("GET", "/api/config")
    states = await ha.rest("GET", "/api/states")
    unavailable = sum(1 for s in states if s["state"] == "unavailable")
    return J(
        {
            "mode": ha.mode,
            "url": ha.base,
            "version": cfg.get("version"),
            "location": cfg.get("location_name"),
            "time_zone": cfg.get("time_zone"),
            "entities": len(states),
            "unavailable": unavailable,
        }
    )


@server.tool(annotations=READ)
async def list_entities(
    domain: str | None = None,
    search: str | None = None,
    area: str | None = None,
    include_attributes: bool = False,
    limit: int = 200,
) -> str:
    """List entities with current state. Filter by domain (e.g. 'light'), substring search on id/name, and/or area id/name.
    Returns compact rows: entity_id, state, name, area. Set include_attributes for full attribute dicts."""
    states = await ha.rest("GET", "/api/states")
    ents, devs, areas = await ha.ws(
        [
            {"type": "config/entity_registry/list"},
            {"type": "config/device_registry/list"},
            {"type": "config/area_registry/list"},
        ]
    )
    area_names = {a["area_id"]: a["name"] for a in areas}
    dev_area = {d["id"]: d.get("area_id") for d in devs}
    area_of = {
        e["entity_id"]: (e.get("area_id") or dev_area.get(e.get("device_id") or "")) for e in ents
    }
    want_area = (area or "").lower()
    rows = []
    for s in states:
        eid = s["entity_id"]
        if domain and not eid.startswith(domain + "."):
            continue
        name = (s.get("attributes") or {}).get("friendly_name", "")
        if search and search.lower() not in eid.lower() and search.lower() not in name.lower():
            continue
        aid = area_of.get(eid)
        aname = area_names.get(aid or "", "")
        if want_area and want_area not in (aid or "").lower() and want_area not in aname.lower():
            continue
        row: dict[str, Any] = {
            "entity_id": eid,
            "state": s["state"],
            "name": name,
            "area": aname or None,
        }
        if include_attributes:
            row["attributes"] = s.get("attributes")
        rows.append(row)
        if len(rows) >= limit:
            break
    return J({"count": len(rows), "truncated": len(rows) >= limit, "entities": rows})


@server.tool(annotations=READ)
async def get_state(entity_id: str) -> str:
    """Full state of one entity: state, all attributes, last_changed/last_updated."""
    return J(await ha.rest("GET", f"/api/states/{entity_id}"))


@server.tool(annotations=READ)
async def get_history(entity_id: str, hours: float = 24) -> str:
    """State-change history for an entity over the last N hours (compact: time + state). Timestamps are UTC."""
    data = await ha.rest(
        "GET",
        f"/api/history/period/{_iso_hours_ago(hours)}?filter_entity_id={entity_id}&minimal_response&no_attributes",
    )
    series = data[0] if data else []
    return J([{"t": p.get("last_changed"), "state": p.get("state")} for p in series])


@server.tool(annotations=READ)
async def get_logbook(hours: float = 24, entity_id: str | None = None, limit: int = 200) -> str:
    """Logbook entries (who/what changed) for the last N hours, optionally for one entity."""
    q = f"?entity={entity_id}" if entity_id else ""
    data = await ha.rest("GET", f"/api/logbook/{_iso_hours_ago(hours)}{q}")
    return J(data[-limit:])


@server.tool(annotations=READ)
async def render_template(template: str) -> str:
    """Render a Jinja2 template on the HA instance (e.g. "{{ states('sensor.x') }}")."""
    out = await ha.rest("POST", "/api/template", {"template": template})
    return out if isinstance(out, str) else J(out)


@server.tool(annotations=READ)
async def list_areas() -> str:
    """Areas and floors, with each area's floor and the devices/entities assigned to it (counts)."""
    areas, floors, devs, ents = await ha.ws(
        [
            {"type": "config/area_registry/list"},
            {"type": "config/floor_registry/list"},
            {"type": "config/device_registry/list"},
            {"type": "config/entity_registry/list"},
        ]
    )
    floor_name = {f["floor_id"]: f["name"] for f in floors}
    dev_count: dict[str, int] = {}
    for d in devs:
        if d.get("area_id"):
            dev_count[d["area_id"]] = dev_count.get(d["area_id"], 0) + 1
    ent_count: dict[str, int] = {}
    dev_area = {d["id"]: d.get("area_id") for d in devs}
    for e in ents:
        aid = e.get("area_id") or dev_area.get(e.get("device_id") or "")
        if aid:
            ent_count[aid] = ent_count.get(aid, 0) + 1
    return J(
        {
            "floors": [{"floor_id": f["floor_id"], "name": f["name"]} for f in floors],
            "areas": [
                {
                    "area_id": a["area_id"],
                    "name": a["name"],
                    "floor": floor_name.get(a.get("floor_id") or ""),
                    "devices": dev_count.get(a["area_id"], 0),
                    "entities": ent_count.get(a["area_id"], 0),
                }
                for a in areas
            ],
        }
    )


@server.tool(annotations=READ)
async def list_labels() -> str:
    """Labels in the label registry (id, name, icon, color)."""
    (labels,) = await ha.ws([{"type": "config/label_registry/list"}])
    return J(labels)


@server.tool(annotations=READ)
async def list_devices(
    area: str | None = None,
    search: str | None = None,
    integration: str | None = None,
    limit: int = 200,
) -> str:
    """Devices from the device registry: id, name, manufacturer/model, area, integration(s), labels, entity count."""
    devs, ents, areas, entries = await ha.ws(
        [
            {"type": "config/device_registry/list"},
            {"type": "config/entity_registry/list"},
            {"type": "config/area_registry/list"},
            {"type": "config_entries/get"},
        ]
    )
    area_names = {a["area_id"]: a["name"] for a in areas}
    entry_domain = {e["entry_id"]: e["domain"] for e in entries}
    ecount: dict[str, int] = {}
    for e in ents:
        if e.get("device_id"):
            ecount[e["device_id"]] = ecount.get(e["device_id"], 0) + 1
    rows = []
    for d in devs:
        name = d.get("name_by_user") or d.get("name") or ""
        doms = sorted({entry_domain.get(c, "?") for c in (d.get("config_entries") or [])})
        aname = area_names.get(d.get("area_id") or "", "")
        if (
            area
            and area.lower() not in aname.lower()
            and area.lower() != (d.get("area_id") or "").lower()
        ):
            continue
        if (
            search
            and search.lower() not in name.lower()
            and search.lower() not in (d.get("model") or "").lower()
        ):
            continue
        if integration and integration not in doms:
            continue
        rows.append(
            {
                "device_id": d["id"],
                "name": name,
                "manufacturer": d.get("manufacturer"),
                "model": d.get("model"),
                "area": aname or None,
                "integrations": doms,
                "labels": d.get("labels") or [],
                "entities": ecount.get(d["id"], 0),
            }
        )
        if len(rows) >= limit:
            break
    return J({"count": len(rows), "devices": rows})


@server.tool(annotations=READ)
async def list_integrations() -> str:
    """Config entries (integrations): entry_id, domain, title, state, and failure reason if not loaded."""
    entries = await ha.rest("GET", "/api/config/config_entries/entry")
    return J(
        [
            {
                "entry_id": e["entry_id"],
                "domain": e["domain"],
                "title": e.get("title"),
                "state": e.get("state"),
                "reason": e.get("reason"),
            }
            for e in entries
        ]
    )


@server.tool(annotations=READ)
async def list_automations() -> str:
    """All automations: entity_id, config id (use with get_automation), name, on/off, last_triggered."""
    states = await ha.rest("GET", "/api/states")
    rows = []
    for s in states:
        if s["entity_id"].startswith("automation."):
            a = s.get("attributes") or {}
            rows.append(
                {
                    "entity_id": s["entity_id"],
                    "id": a.get("id"),
                    "name": a.get("friendly_name"),
                    "state": s["state"],
                    "last_triggered": a.get("last_triggered"),
                }
            )
    return J(rows)


@server.tool(annotations=READ)
async def get_automation(automation_id: str) -> str:
    """Full configuration (triggers/conditions/actions) of an automation by its config id (not entity_id)."""
    return J(await ha.rest("GET", f"/api/config/automation/config/{automation_id}"))


@server.tool(annotations=READ)
async def get_script(script_id: str) -> str:
    """Full configuration of a script by its id (the part after 'script.')."""
    return J(await ha.rest("GET", f"/api/config/script/config/{script_id}"))


@server.tool(annotations=READ)
async def list_automation_traces(automation_id: str) -> str:
    """Recent run traces of an automation (what triggered each run, when, and any error)."""
    (traces,) = await ha.ws(
        [{"type": "trace/list", "domain": "automation", "item_id": automation_id}]
    )
    return J(
        [
            {
                "run_id": t.get("run_id"),
                "start": (t.get("timestamp") or {}).get("start"),
                "finish": (t.get("timestamp") or {}).get("finish"),
                "trigger": t.get("trigger"),
                "state": t.get("state"),
                "error": t.get("error"),
            }
            for t in traces
        ]
    )


@server.tool(annotations=READ)
async def list_services(domain: str | None = None) -> str:
    """Available services (actions), optionally for one domain, with their field names — the catalog for call_service."""
    data = await ha.rest("GET", "/api/services")
    out = {}
    for d in data:
        if domain and d["domain"] != domain:
            continue
        out[d["domain"]] = {
            name: list((svc.get("fields") or {}).keys()) for name, svc in d["services"].items()
        }
    return J(out)


@server.tool(annotations=READ)
async def get_error_log(limit: int = 50) -> str:
    """Recent errors/warnings from HA's system log (most recent last)."""
    (entries,) = await ha.ws([{"type": "system_log/list"}])
    rows = [
        {
            "level": e.get("level"),
            "source": e.get("name"),
            "count": e.get("count"),
            "last": datetime.fromtimestamp(e.get("timestamp", 0), tz=timezone.utc).isoformat(),
            "message": (e.get("message") or [""])[0][:300],
        }
        for e in entries
    ]
    return J(rows[-limit:])


@server.tool(annotations=READ)
async def list_repairs() -> str:
    """Open repair issues (including Spook's broken-reference findings)."""
    (data,) = await ha.ws([{"type": "repairs/list_issues"}])
    return J(
        [
            {
                "domain": i.get("domain"),
                "issue": i.get("translation_key"),
                "severity": i.get("severity"),
                "details": i.get("translation_placeholders"),
            }
            for i in data.get("issues", [])
        ]
    )


@server.tool(annotations=READ)
async def list_dashboards() -> str:
    """Dashboards (url_path, title, sidebar visibility). The default dashboard has url_path null."""
    (dash,) = await ha.ws([{"type": "lovelace/dashboards/list"}])
    return J(
        [{"url_path": None, "title": "Overview (default)"}]
        + [
            {
                "url_path": d["url_path"],
                "title": d.get("title"),
                "sidebar": d.get("show_in_sidebar"),
            }
            for d in dash
        ]
    )


@server.tool(annotations=READ)
async def get_dashboard(url_path: str | None = None) -> str:
    """Full stored config (views/sections/cards) of a dashboard; url_path null = default. Errors if the dashboard is auto-generated."""
    cmd: dict[str, Any] = {"type": "lovelace/config"}
    if url_path:
        cmd["url_path"] = url_path
    (cfg,) = await ha.ws([cmd])
    return J(cfg)


# ------------------------------- control -----------------------------------


@server.tool(annotations=WRITE)
async def call_service(
    domain: str,
    service: str,
    entity_id: str | list[str] | None = None,
    data: dict[str, Any] | None = None,
) -> str:
    """Call any HA service/action, e.g. domain='light', service='turn_on', entity_id='light.den_lamp', data={'brightness_pct': 40}.
    Returns the states that changed."""
    body: dict[str, Any] = dict(data or {})
    if entity_id is not None:
        body["entity_id"] = entity_id
    return J(await ha.rest("POST", f"/api/services/{domain}/{service}", body))


@server.tool(annotations=WRITE)
async def set_entity(entity_id: str, action: str) -> str:
    """Convenience: action is 'on', 'off' or 'toggle' for any switchable entity (light, switch, fan, media_player...)."""
    svc = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}.get(action)
    if not svc:
        raise ValueError("action must be 'on', 'off' or 'toggle'")
    return J(await ha.rest("POST", f"/api/services/homeassistant/{svc}", {"entity_id": entity_id}))


# -------------------------------- edit -------------------------------------


@server.tool(annotations=WRITE)
async def upsert_automation(config: dict[str, Any], automation_id: str | None = None) -> str:
    """Create or replace an automation. config = full automation dict (alias, description, mode, triggers, conditions, actions).
    Omit automation_id to create a new one (an id is generated). Replaces the whole config of an existing id."""
    aid = automation_id or str(int(time.time() * 1000))
    body = {"id": aid, **config}
    res = await ha.rest("POST", f"/api/config/automation/config/{aid}", body)
    return J({"automation_id": aid, "result": res})


@server.tool(annotations=DESTRUCTIVE)
async def delete_automation(automation_id: str) -> str:
    """Delete an automation by config id. Irreversible — consider create_backup first."""
    return J(await ha.rest("DELETE", f"/api/config/automation/config/{automation_id}"))


@server.tool(annotations=WRITE)
async def upsert_script(script_id: str, config: dict[str, Any]) -> str:
    """Create or replace a script (id = the part after 'script.'). config = alias, mode, sequence, fields..."""
    return J(await ha.rest("POST", f"/api/config/script/config/{script_id}", config))


@server.tool(annotations=DESTRUCTIVE)
async def delete_script(script_id: str) -> str:
    """Delete a script by id. Irreversible."""
    return J(await ha.rest("DELETE", f"/api/config/script/config/{script_id}"))


@server.tool(annotations=WRITE)
async def update_entity(
    entity_id: str,
    new_entity_id: str | None = None,
    name: str | None = None,
    area_id: str | None = None,
    labels: list[str] | None = None,
    disabled: bool | None = None,
    hidden: bool | None = None,
) -> str:
    """Edit an entity's registry entry: rename its entity_id, set a display name (empty string clears to inherit from device),
    assign an area, replace its labels, enable/disable, hide/unhide. Renames propagate into UI automations/scripts."""
    cmd: dict[str, Any] = {"type": "config/entity_registry/update", "entity_id": entity_id}
    if new_entity_id:
        cmd["new_entity_id"] = new_entity_id
    if name is not None:
        cmd["name"] = name or None
    if area_id is not None:
        cmd["area_id"] = area_id or None
    if labels is not None:
        cmd["labels"] = labels
    if disabled is not None:
        cmd["disabled_by"] = "user" if disabled else None
    if hidden is not None:
        cmd["hidden_by"] = "user" if hidden else None
    (res,) = await ha.ws([cmd])
    return J(res)


@server.tool(annotations=WRITE)
async def update_device(
    device_id: str,
    name: str | None = None,
    area_id: str | None = None,
    labels: list[str] | None = None,
) -> str:
    """Edit a device: display name (name_by_user; empty string clears the override), area, labels (replaces the list)."""
    cmd: dict[str, Any] = {"type": "config/device_registry/update", "device_id": device_id}
    if name is not None:
        cmd["name_by_user"] = name or None
    if area_id is not None:
        cmd["area_id"] = area_id or None
    if labels is not None:
        cmd["labels"] = labels
    (res,) = await ha.ws([cmd])
    return J(res)


@server.tool(annotations=WRITE)
async def create_area(name: str, floor_id: str | None = None) -> str:
    """Create an area (optionally on a floor). Note: area ids are generated from the name and are permanent."""
    cmd: dict[str, Any] = {"type": "config/area_registry/create", "name": name}
    if floor_id:
        cmd["floor_id"] = floor_id
    (res,) = await ha.ws([cmd])
    return J(res)


@server.tool(annotations=DESTRUCTIVE)
async def delete_area(area_id: str) -> str:
    """Delete an area (devices/entities in it become area-less). Irreversible."""
    (res,) = await ha.ws([{"type": "config/area_registry/delete", "area_id": area_id}])
    return J(res)


@server.tool(annotations=WRITE)
async def create_label(name: str, icon: str | None = None, color: str | None = None) -> str:
    """Create a label (e.g. name='battery-powered', icon='mdi:battery', color='amber')."""
    cmd: dict[str, Any] = {"type": "config/label_registry/create", "name": name}
    if icon:
        cmd["icon"] = icon
    if color:
        cmd["color"] = color
    (res,) = await ha.ws([cmd])
    return J(res)


@server.tool(annotations=WRITE)
async def reload_integration(entry_id: str) -> str:
    """Reload a config entry (integration instance) — the usual first fix for a stuck integration."""
    return J(await ha.rest("POST", f"/api/config/config_entries/entry/{entry_id}/reload", {}))


@server.tool(annotations=DESTRUCTIVE)
async def delete_integration(entry_id: str) -> str:
    """Remove a config entry (integration instance) and all its devices/entities. Irreversible — create_backup first."""
    return J(await ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}"))


@server.tool(annotations=WRITE)
async def save_dashboard(config: dict[str, Any], url_path: str | None = None) -> str:
    """Replace a dashboard's full stored config (views...). url_path null = default dashboard. Read it first with get_dashboard."""
    cmd: dict[str, Any] = {"type": "lovelace/config/save", "config": config}
    if url_path:
        cmd["url_path"] = url_path
    (res,) = await ha.ws([cmd])
    return J({"saved": True, "url_path": url_path, "result": res})


@server.tool(annotations=WRITE)
async def create_backup(wait: bool = True) -> str:
    """Start a backup with HA's configured automatic-backup settings (local + cloud agents). Waits for completion by default."""
    (res,) = await ha.ws([{"type": "backup/generate_with_automatic_settings"}])
    if not wait:
        return J({"started": True, "result": res})
    for _ in range(60):
        await asyncio.sleep(10)
        (info,) = await ha.ws([{"type": "backup/info"}])
        if info.get("state") == "idle":
            backups = sorted(info.get("backups", []), key=lambda b: b.get("date", ""))
            latest = backups[-1] if backups else None
            return J(
                {
                    "completed": True,
                    "date": latest.get("date") if latest else None,
                    "agents": list((latest.get("agents") or {}).keys()) if latest else [],
                }
            )
    return J(
        {
            "completed": False,
            "note": "still running after 10 minutes; check Settings > System > Backups",
        }
    )


@server.tool(annotations=READ)
async def check_config() -> str:
    """Run HA's configuration check (valid / errors) without restarting."""
    return J(await ha.rest("POST", "/api/config/core/check_config", {}, timeout=120))


@server.tool(annotations=DESTRUCTIVE)
async def restart_ha(confirm: bool = False) -> str:
    """Restart Home Assistant core (~1 minute of downtime). Requires confirm=true."""
    if not confirm:
        return J({"restarted": False, "note": "pass confirm=true to restart"})
    try:
        await ha.rest("POST", "/api/services/homeassistant/restart", {}, timeout=10)
    except RuntimeError:
        pass  # the connection drops as HA goes down; that is expected
    return J({"restarted": True, "note": "HA is restarting; tools will fail for ~30-60 s"})


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def _run_http(host: str, port: int) -> None:
    """Streamable-HTTP at /mcp, every request must carry  Authorization: Bearer <MCP_TOKEN>."""
    import uvicorn
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    if not MCP_TOKEN:
        print(
            "refusing to serve HTTP without MCP_TOKEN (env) / mcp_token (add-on option)",
            file=sys.stderr,
        )
        sys.exit(1)

    class BearerAuth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            if request.url.path.rstrip("/") == "/health":
                return JSONResponse({"ok": True})
            if request.headers.get("authorization") != f"Bearer {MCP_TOKEN}":
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            return await call_next(request)

    app = server.streamable_http_app()
    app.add_middleware(BearerAuth)

    # TLS: add-on options (ssl/certfile/keyfile under /ssl, as written by the Let's Encrypt add-on) or env MCP_SSL_CERT/KEY
    ssl_kw: dict[str, Any] = {}
    use_ssl = bool(_OPTIONS.get("ssl", False)) or bool(os.environ.get("MCP_SSL_CERT"))
    if use_ssl:
        cert = (
            os.environ.get("MCP_SSL_CERT") or f"/ssl/{_OPTIONS.get('certfile') or 'fullchain.pem'}"
        )
        key = os.environ.get("MCP_SSL_KEY") or f"/ssl/{_OPTIONS.get('keyfile') or 'privkey.pem'}"
        if not (Path(cert).exists() and Path(key).exists()):
            # Never silently downgrade: a forwarded port serving plain HTTP would expose the bearer token.
            print(
                f"ssl is enabled but cert/key not found: {cert} / {key}. Refusing to start. "
                "Install the Let's Encrypt add-on (writes /ssl/fullchain.pem + privkey.pem) or set ssl: false "
                "for LAN-only plain HTTP.",
                file=sys.stderr,
                flush=True,
            )
            sys.exit(1)
        ssl_kw = {"ssl_certfile": cert, "ssl_keyfile": key}
    scheme = "https" if ssl_kw else "http"
    print(
        f"ha-mcp: streamable-http on {scheme}://{host}:{port}/mcp (bearer-token protected)",
        file=sys.stderr,
        flush=True,
    )
    uvicorn.run(app, host=host, port=port, log_level="warning", **ssl_kw)


if __name__ == "__main__":
    if not HA_TOKEN:
        print(
            "no HA credentials: set HA_TOKEN in .env (standalone) or run as a HAOS add-on",
            file=sys.stderr,
        )
        sys.exit(1)
    if "--http" in sys.argv:
        i = sys.argv.index("--http")
        port = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 and sys.argv[i + 1].isdigit() else 8765
        host = sys.argv[sys.argv.index("--host") + 1] if "--host" in sys.argv else "127.0.0.1"
        _run_http(host, port)
    else:
        server.run("stdio")
