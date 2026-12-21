# ha-mcp — Design

Status: **in progress** — research phase. Sections marked ⏳ are filled in from `research/*.md` once verified.

## 1. Goal

Claude (Claude.ai web/mobile, Claude Code, Claude Desktop) controls and administers the Home Assistant instance
from anywhere, with the **HA box itself as the MCP server** and **HA's own OAuth as the login**. No VPN,
no extra ports, no token files: the existing remote URL (`ha.example.com`, Nabu Casa) is the endpoint.

## 2. Decision log

| # | Decision | Why | Status |
|---|---|---|---|
| D1 | External stdio MCP server on the laptop (Python, `mcp` SDK, REST+WS client) | Fastest path to "Claude Code can operate HA"; verified working | Shipped 2026-12-21, kept as a dev/fallback tool |
| D2 | Package D1 as a HAOS add-on (streamable-HTTP + bearer + TLS) | Always-on on the box; LAN use | Built, **never run on HAOS** (Supervisor API rejects long-lived tokens, so remote install was impossible). Parked. |
| D3 | **Custom integration registering an LLM API, served by HA's built-in MCP Server integration** | Only route where the Nabu Casa URL *is* the MCP endpoint, with HA OAuth → works from Claude.ai (which connects from Anthropic's cloud, so LAN/VPN endpoints can never work for it) | **Chosen 2026-12-21.** Research first. |

Rejected: Tailscale/VPN (not needed for D3; only helped D2), port-forwarded add-on with static bearer
(works for Claude Code/Desktop only — Claude.ai connectors require OAuth, and a static token on a public
port is weaker than HA's auth).

## 3. Architecture (D3)

```
Claude.ai / Claude Code / Claude Desktop
        │  HTTPS + OAuth 2.1 (HA is the authorization server)
        ▼
ha.example.com  ──Nabu Casa tunnel──▶  HA core :8123
                                           ├── mcp_server integration  (built-in; serves selected LLM APIs)
                                           │       └── tools from: Assist API (built-in) + ha_mcp_tools API (ours)
                                           └── custom_components/ha_mcp_tools   ← this repo
                                                   registers llm.API → tools implemented on HA internals
                                                   (registries, config entries, automation/script YAML,
                                                    dashboards, backups, repairs, traces, history, services)
```

Key property: tools run **inside HA core** as the OAuth-authenticated user. Admin-only tools must check
`user.is_admin`; HA's permission model, not a bearer string, is the security boundary.

## 4. Platform facts

**Verified on the live instance (2026-12-21, HA 2026.12.2)** — `research/ha_oauth_metadata.md`:
- HA core is an OAuth 2.1 authorization server: auth-code + refresh grants, PKCE S256, public clients only.
- **No Dynamic Client Registration.** Clients use **Client ID Metadata Documents** (`client_id` = HTTPS URL
  of a JSON doc declaring `redirect_uris`). → The only compatibility gate for Claude clients is CIMD support.
- `/.well-known/oauth-protected-resource` is served by core; issuer/resource follow the request host, so
  via Nabu Casa they become `https://ha.example.com`.
- `llm` helper is loaded. **Nabu Casa tunnel is back up** (`remote_connected: true`, verified by fetching
  through `<id>.ui.nabu.casa` on 2026-12-21) — the UniFi block that killed it from
  2026-12-09 is no longer in effect. No custom alias configured; HA has no Internal/External URL set.

**Claude clients — `research/claude_clients_oauth.md` (documented unless noted):**
- **CIMD is supported by every Claude surface**, so HA's no-DCR authorization server is compatible on paper.
  claude.ai / Desktop / mobile present `client_id https://claude.ai/oauth/mcp-oauth-client-metadata`
  (redirect `https://claude.ai/api/mcp/auth_callback`); Claude Code presents
  `https://claude.ai/oauth/claude-code-client-metadata` with loopback redirects on an ephemeral port.
  Anthropic selects CIMD when the AS advertises `client_id_metadata_document_supported: true` and
  `"none"` auth — HA does (flag added HA 2026.5). DCR is deprecated in the spec (2026-07-28) and not required.
- claude.ai connectors connect **from Anthropic's cloud** (egress 160.79.104.0/21, 153.61.216.0/21) → the
  endpoint must be public HTTPS:443. Nabu Casa qualifies; LAN/VPN never can. Claude Code connects from the
  user's machine, so it can test on the LAN.
- Endpoint is **`/api/mcp` (Streamable HTTP, since HA 2025.11)**; `/mcp_server/sse` is legacy.
- **Gotcha 1 — issuer/hostname:** the hostname Claude uses must match HA's configured External URL or the
  well-known metadata comes back relative/without `issuer` and the flow 404s at `/authorize`. Reports say
  the `*.ui.nabu.casa` URL works; custom aliases and Cloudflare tunnels broke it (core #153820, open Nov 2026).
  → Decision pending measurement: use the raw `*.ui.nabu.casa` hostname for the connector, not `ha.example.com`.
- **Gotcha 2 — unverified end-to-end:** users report HA's login page appearing and then
  "integration rejected the credentials" / HA logging "invalid authentication" from Anthropic IPs on `/api/mcp`
  (token/resource-audience mismatch). No confirmed success report yet with CIMD on HA ≥ 2026.5.
  → **This is the project's main risk and must be measured on the live box before any integration code.**
- Operational constraints: 10 s timeout on discovery/token endpoints; discovery cached ~5 min; connector auth
  settings are immutable after creation (remove + re-add); HA must be ≥ 2026.12.2 for Nabu Casa remote (orjson CVEs) — we are on 2026.12.2.

**Validation plan (Step 0, before building anything):**
1. Enable the built-in MCP Server integration (Assist API only) — doable via the config-flow API.
2. Claude Code on the LAN: `claude mcp add --transport http ha http://<ha-lan-ip>:8123/api/mcp`, run the
   OAuth login (the admin signs in; HA login page) → prove CIMD + PKCE + token audience work locally.
3. After the UniFi fix restores the tunnel: repeat from claude.ai via the `*.ui.nabu.casa` URL → proves the
   cloud-egress path. Only then does the custom integration get built; it inherits a proven auth path.

**MCP Server integration — `research/mcp_server_integration.md` (source-verified unless noted):**
- Stateless Streamable HTTP at `/api/mcp` (all selected APIs) and `/api/mcp/<api_id>` (one API); POST-only,
  JSON responses, 60 s per call, no sessions/notifications/sampling. Legacy SSE still in code, undocumented.
- Long-lived bearer tokens are accepted on the same endpoints (useful for tests/CI; OAuth for real clients).
- One config entry per instance; options: multi-select of every registered `llm.API` (2026.10),
  "Expose all AI tools" default ON, **"Require admin" default ON**, "Read-only" toggle (2026.11).
  A custom integration's `llm.async_register_api` API appears in that list automatically.
- **HA 2026.11/12 ships a built-in admin LLM API** ("Home Assistant"): reads automations/scripts/scenes/traces;
  writes config entries, areas/devices/entities/labels/floors, energy, repairs, any service call —
  but **cannot create/edit/delete automations or scripts**, and has no dashboard/backup tools.
  → Our integration is the **gap only** (see §6), served through the same endpoint and OAuth.
- RFC 7591 DCR: explicitly not supported "and won't be". CIMD since 2026.5; path-aware RFC 9728 +
  `WWW-Authenticate` on 401 since 2026.12 (PR #192728) — the fix for most 2025 field failures.

**Validated on the live box, 2026-12-21 (Step 0, parts 1–2):**
- `mcp_server` entry created via config-flow API (title "All LLM APIs").
- Through `https://<id>.ui.nabu.casa`: `issuer` absolute and correct,
  `client_id_metadata_document_supported: true`, protected-resource metadata correct, and `POST /api/mcp`
  → `401` + `WWW-Authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource/api/mcp"`.
  HA has no External URL configured, so metadata follows the request host — which is why the custom-alias
  pitfall does not bite as long as clients use the `*.ui.nabu.casa` hostname.
- Remaining unverified: the OAuth login completing from (a) Claude Code and (b) claude.ai's cloud egress.
- LLM API contract: `llm.API` / `APIInstance` / `Tool`, schema conversion, LLMContext user — `research/llm_api.md`
- Claude client requirements: transports, OAuth flow, redirect URIs, DCR, gotchas — `research/claude_clients_oauth.md`

## 5. Prior art (⏳)

What exists: HA's built-in Assist LLM API (control only); community MCP servers (external, token-based);
any custom integrations registering config-editing LLM tools — to be listed with what they cover and why
we are or aren't reusing them.

## 6. Tool surface — gap analysis (measured 2026-12-21)

With the `mcp_server` entry on "All LLM APIs", the box already serves **74 tools**: the Assist control set
(24: lights, climate, media, vacuum, locks via HassTurnOn/Off, broadcast) and the 2026.11/12 admin API
("Home Assistant": search, config entries + flows, core config, entity/device/area/floor/label CRUD, energy
prefs, **any service call with templates**, repairs + fix flows, long-term statistics, templates, system log,
Supervisor logs/apps, system health, automation/script/scene/blueprint **read**, traces).

Measured against the 36 tools of `ha_mcp/server.py`, the built-in set does **not** provide:

| Gap | Our tool(s) | Notes |
|---|---|---|
| Automation create/update/delete | `upsert_automation`, `delete_automation` | the headline gap — "edit automations" is the user's core ask |
| Script create/update/delete | `upsert_script`, `delete_script` | same storage mechanism (`config/` component) |
| Dashboard list/read/write | `list_dashboards`, `get_dashboard`, `save_dashboard` | Lovelace storage collection |
| Backups | `create_backup` | blast-radius control before edits |
| Config validation + restart | `check_config`, `restart_ha(confirm)` | needed after YAML-level changes |
| Raw state history / logbook | `get_history`, `get_logbook` | built-in `history__get_history` is **long-term statistics only** (numeric sensors with state_class); non-numeric and short-term state changes are not covered |
| Arbitrary entity state read | `get_state` (+ `list_entities` filters) | `GetLiveContext` is limited to entities exposed to Assist; `render_template` works but is clumsy for bulk reads |

**Not** rebuilt (already served, equal or better): registries, config entries/reload/flows, service calls,
repairs, statistics, templates, logs, traces, search, automation/script read.

Tiers: read / control / edit, with destructive tools gated on admin + an explicit `confirm` parameter.

## 7. Security model

- Auth: HA OAuth (D3). No static secrets in the integration.
- Authorization: every edit/destructive tool verifies the calling user is an HA **admin**; read tools
  respect entity exposure where HA does (⏳ confirm how LLMContext exposes the user).
- Blast radius controls: `create_backup` tool; destructive tools require `confirm=true`; no `lock.lock`
  on `lock.front_door` (hardware constraint) enforced in code, not just prompt text.

## 8. Testing

`pytest` + `pytest-homeassistant-custom-component`: each tool exercised against a real in-memory `hass`
(registries, config entries, states). No tests → not merged.

## 9. Delivery

HACS custom repository (public GitHub: `zakarls/ha-mcp`) → install → restart → enable the MCP Server
integration selecting the `ha_mcp_tools` API → connect Claude clients to `https://ha.example.com/mcp_server/...`.
Endpoint for every client: `https://<id>.ui.nabu.casa/api/mcp` (the raw Nabu Casa
hostname, not `ha.example.com`, until the custom-alias issuer bug — core #153820 — is confirmed fixed).

## 10. Open questions

- Does Claude.ai complete HA's OAuth flow (DCR? redirect URI allowlist?) — research track 3.
- Does the MCP Server integration serve streamable-HTTP or only SSE on 2026.12 — track 1.
- How large may tool results be (dashboard JSON, entity lists) before the transport/clients choke — tracks 1+3.
