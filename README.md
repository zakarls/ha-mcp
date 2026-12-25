# ha-mcp

Claude (claude.ai, the mobile app, Claude Code, Claude Desktop) administers a Home Assistant
instance **from anywhere**, with the HA box itself as the MCP server and HA's own OAuth as the
login. No VPN, no extra ports, no token files.

It is two things:

| Part | What it is | When to use it |
|---|---|---|
| `custom_components/ha_mcp` | A Home Assistant custom integration that registers an **admin-only tool API** with HA's built-in [MCP Server](https://www.home-assistant.io/integrations/mcp_server/). Fills the gaps in core's admin tools: automation/script writes, dashboards, backups, config check, gated restart, raw history/logbook, unrestricted state reads. | Production. Install via HACS, connect every Claude client to `https://<your-ha>/api/mcp`. |
| `ha_mcp/server.py` | A standalone MCP server (Python, `mcp` SDK) that talks to HA over REST/WebSocket with a long-lived token. 36 tools. | Development and fallback: works against any HA, including ones without the integration. |

The design, the research it rests on, and the decision log are in [DESIGN.md](DESIGN.md) and
[research/](research/).

## How it works

```
Claude client ──HTTPS + OAuth 2.1 (PKCE, Client ID Metadata Documents)──▶ Home Assistant
                                                                           ├─ mcp_server (core): POST /api/mcp
                                                                           │    tools from: Assist API + core admin API + ha_mcp
                                                                           └─ custom_components/ha_mcp: llm.async_register_api(...)
```

- Home Assistant core is the OAuth authorization server. Anthropic's clients support HA's
  no-registration OAuth style (CIMD), so sign-in is the normal HA login page.
- Tools run inside HA as the signed-in user. The API is `requires_admin=True`, and every tool
  re-checks that the caller is an active administrator.
- Destructive tools need `confirm=true`; write tools support `dry_run=true`; everything that is
  hard to undo tells the model to call `ha_mcp__create_backup` first.

## Tools

| Tool | Kind | Purpose |
|---|---|---|
| `ha_mcp__write_automation` | write | Create or replace an automation in `automations.yaml`, validated with HA's own validator, reloaded by id |
| `ha_mcp__delete_automation` | destructive | Remove an automation and its entity |
| `ha_mcp__write_script` / `ha_mcp__delete_script` | write / destructive | Same for `scripts.yaml` |
| `ha_mcp__list_dashboards` / `ha_mcp__get_dashboard` | read | Dashboards, full config or a single view |
| `ha_mcp__save_dashboard` | write | Replace a storage dashboard's configuration |
| `ha_mcp__create_backup` / `ha_mcp__list_backups` | write / read | Start a backup with the automatic-backup settings; list backups and manager state |
| `ha_mcp__check_config` | read | Validate configuration on disk |
| `ha_mcp__restart` | destructive | Restart after a passing config check |
| `ha_mcp__get_states` | read | Any entity's state, filterable by domain/area/state, paginated |
| `ha_mcp__get_history` | read | Recorded state changes for up to 10 entities |
| `ha_mcp__get_logbook` | read | Logbook entries with their cause (context) |

Core's own admin API already covers registries, config entries and flows, service calls, repairs,
statistics, templates, logs, traces and automation/script **reads**; this integration does not
duplicate them.

## Install

**Without HACS (one line, in the Terminal & SSH add-on or any shell with `/config`):**

```sh
curl -fsSL https://raw.githubusercontent.com/zakarls/ha-mcp/main/install.sh | sh
```

Pin a release with `HA_MCP_REF=v0.1.0 sh -c "$(curl -fsSL .../install.sh)"`. Re-run to update. Then
restart Home Assistant and continue at step 3 below.

**With HACS:**


1. HACS → Integrations → ⋮ → Custom repositories → add this repo URL, category *Integration*.
2. Install **HA MCP admin tools**, restart Home Assistant.
3. Settings → Devices & services → Add integration → **HA MCP admin tools** (one click, no options).
4. Settings → Devices & services → **Model Context Protocol Server**: enable it if you haven't;
   with *Expose all AI tools* on, the new API is served automatically. *Require admin* should stay on.

## Connect a Claude client

Use the hostname Home Assistant knows itself by (for Nabu Casa, the `*.ui.nabu.casa` one — a
custom alias can break the OAuth issuer check).

- **claude.ai / mobile / Claude Desktop**: Settings → Connectors → Add custom connector →
  URL `https://<your-ha>/api/mcp` → *Use Claude's published identity* → sign in on the HA page.
- **Claude Code**: `claude mcp add --transport http ha https://<your-ha>/api/mcp`, then `/mcp` → sign in.

## Development

See [docs/DEVELOPING.md](docs/DEVELOPING.md). Tests use the official `pytest-homeassistant`
harness; Home Assistant core is POSIX-only, so CI (Linux) is the gate and Windows runs with
documented dev-only shims.

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python pytest-homeassistant==2026.12.3
uv pip install --python .venv/bin/python -r requirements_test.txt \
  -c .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt
.venv/bin/python -m pytest
```

## Standalone server (dev/fallback)

```sh
cp .env.example .env   # HA_TOKEN, HA_URL_LOCAL, HA_URL_REMOTE
claude mcp add --scope user ha-mcp -- python /path/to/ha-mcp/server.py
```

It probes the local URL first and falls back to the remote one. It is a developer tool: it needs
a long-lived token and only runs while the machine running Claude is on.
