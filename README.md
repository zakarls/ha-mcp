# ha-mcp

MCP server that lets Claude read, control, and edit the Home Assistant instance — at home or away.

- **Local/remote automatic**: probes `HA_URL_LOCAL` (2 s), falls back to `HA_URL_REMOTE`, re-probes on failure.
- **Transport**: stdio by default (Claude Code / Claude Desktop). `--http [port]` serves streamable-HTTP on
  127.0.0.1 — it has no auth of its own, so only use it behind a tunnel/VPN you trust.
- **Config**: `.env` next to `server.py` (`HA_TOKEN`, `HA_URL_LOCAL`, `HA_URL_REMOTE`). Never commit `.env`.

## Setup

```bash
python -m pip install "mcp[cli]" httpx websockets python-dotenv
cp .env.example .env   # then paste a long-lived access token (HA profile > Security)
python server.py       # should start silently and wait on stdio
```

### Claude Code (user scope — available in every project)

```bash
claude mcp add --scope user ha-mcp -- python <local-path>
```

### Claude Desktop

Add to `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "ha-mcp": {
      "command": "python",
      "args": ["/path/to/ha-mcp\\server.py"]
    }
  }
}
```

## Tools

| tier | tools |
|---|---|
| read | `ha_status`, `list_entities`, `get_state`, `get_history`, `get_logbook`, `render_template`, `list_areas`, `list_labels`, `list_devices`, `list_integrations`, `list_automations`, `get_automation`, `get_script`, `list_automation_traces`, `list_services`, `get_error_log`, `list_repairs`, `list_dashboards`, `get_dashboard`, `check_config` |
| control | `call_service` (any action), `set_entity` (on/off/toggle) |
| edit | `upsert_automation`, `delete_automation`, `upsert_script`, `delete_script`, `update_entity` (rename / area / labels / enable / hide), `update_device`, `create_area`, `delete_area`, `create_label`, `reload_integration`, `delete_integration`, `save_dashboard`, `create_backup`, `restart_ha` (needs `confirm=true`) |

Destructive tools are annotated as such so clients can ask before running them. The server's instructions
carry the house naming convention and the "never lock the front door" rule.

## Not covered (yet)

Integration *setup* flows that need credentials (OAuth, passwords) are intentionally left to the HA UI.
Helpers (template sensors, input_*) can be created through config flows — ask and they can be added as tools.
