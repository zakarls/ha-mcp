# ha-mcp — Design

Status: **built, awaiting deployment** (D5). Integration + 38 tests committed; repo pushed to https://github.com/zakarls/ha-mcp (public, MIT) 2026-12-25. Research: `research/*.md`.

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

**LLM API framework — `research/llm_api.md` (read from `dev` source; probatio behaviour probed locally):**
- 2026.8–2026.11 overhaul: tools return `llm.ToolResult`; `Tool` has `title`, `annotations: ToolAnnotations`,
  required `integration = DOMAIN`; names must be `<domain>__<name>`; validation lib is **probatio**
  (`import probatio as vol`; never list `voluptuous` in requirements). Min HA for a clean build: **2026.10**.
- Register with `llm.async_register_api(hass, api)` in `async_setup_entry`, `entry.async_on_unload(unreg)`;
  stable API id = domain, `single_config_entry: true`. No manifest dependency on `llm`/`mcp_server`: the
  server resolves APIs per request and serves ours at `POST /api/mcp/<domain>` (admin-only) and inside `/api/mcp`.
- **The framework does not validate `tool_args`** — every tool must call `self.parameters(tool_args)` itself.
- MCP user = the OAuth-authenticated HA user (`llm_context.context.user_id`); `requires_admin=True` on the
  API is enforced by core, and tools re-check admin for defence in depth.
- Blocking I/O (YAML) via `hass.async_add_executor_job`; results through HA's `json_dumps` (normalise first);
  self-paginate (core uses 50 items / 500 rows / 10 KB).
- Testing: **`pytest-homeassistant`** (official, Python ≥ 3.14) — `pytest-homeassistant-custom-component`
  is deprecated/broken. End-to-end pattern: `mcp` client SDK against `hass_client` as in core's
  `tests/components/mcp_server/test_http.py`.

## 5. Prior art

| Project | What it is | Relevance |
|---|---|---|
| HA core `homeassistant` admin LLM API (2026.11+) | 50+ admin tools shipped in core (see §6) | Baseline; we build only what it lacks |
| **SoulSolistice/ha-llm-admin-tools** | Custom integration, own admin `llm.API` at `/api/mcp/llm_admin_tools`: write automations/scripts/scenes, dashboards, helpers, registry, config entries, YAML files; dry_run, allowlists, rate limits; HA 2026.10+ | **Closest prior art — covers most of our gap.** Being evaluated for adopt / fork / build: `research/prior_art_eval.md` |
| homeassistant-ai/ha-mcp | External MCP server (87 tools) over REST/WS + optional companion component | Richest tool catalogue to borrow designs from; not an in-HA API |
| headtr1ck/homeslice, Shulyaka/powerllm, FaserF/ha-openwrt | Smaller integrations registering LLM APIs | Migration notes for the 2026.8–11 changes; review pitfalls (`requires_admin`, unregister on unload, `llm.py` import trap) |

Decision rule: adopt if the integration is maintained, tested, 2026.12-compatible, and its write paths use
HA's own validators and atomic writes; fork if the code is sound but stale; build only the remainder.

**Evaluation result (`research/prior_art_eval.md`, code read from a clone, 2026-12-21):**
- ha-llm-admin-tools passes every line of the rule: Apache-2.0; 38 tools with `ToolAnnotations`;
  automations/scripts/scenes written through core's `async_validate_config_item` + atomic write + lock +
  per-id reload; dashboards through core's own Lovelace websocket handlers as the calling admin; raw history
  from the recorder executor; YAML edits with `check_config` before/after and rollback; `requires_admin` plus
  per-call re-check; writes need a `reason` and support `dry_run`; allow-lists, hard never-lists
  (shell_command, python_script, homeassistant.stop, its own entries); rate limits; audit journal.
- Quality: 657 behavioural tests, CI with 100 % branch coverage, mypy strict, ruff, hassfest, CodeQL,
  nightly newest-HA job; no subprocess/eval/network/telemetry; already fixed for 2026.12 (commit 2026-12-21).
- **Risks:** 7 weeks old, one contributor, zero stars/issues, weekly releases; redaction layer not removable;
  tool names not `<domain>__`-prefixed (collision risk only if merged at `/api/mcp`); not in HACS default list.
- Does **not** cover: backups, a standalone `check_config`, restart (only via allow-listed service call),
  general logbook.

| # | Decision | Status |
|---|---|---|
| D4 | Adopt ha-llm-admin-tools + thin companion | **Rejected by the owner 2026-12-25**: single pseudonymous maintainer, 7 weeks old, no community; he prefers owning the security-critical code. Kept as a design reference (Apache-2.0) — we borrow *ideas* (dry-run, validate-before-apply, per-id reload), not code. |
| D5 | **Build our own integration `ha_mcp`** covering the full gap (§6), to the same bar the audit measured upstream against: HA's own validators, atomic writes, admin re-check per call, dry-run on writes, confirm on destructive, behavioural tests, CI gates. | **Chosen 2026-12-25.** |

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

`pytest` + the official **`pytest-homeassistant`** (2026.12.3, Python 3.14): each tool exercised against a
real in-memory `hass` (registries, config entries, states), plus an end-to-end test through the real
`mcp_server` HTTP view with the `mcp` client SDK. No tests → not merged.

**Measured constraint (2026-12-21):** HA core is POSIX-only — `homeassistant.runner` imports `fcntl`, so the
harness cannot load on Windows (`.venv` here installs fine but pytest fails at plugin import). Tests therefore
run on Linux: GitHub Actions (`.github/workflows/test.yml`, ubuntu + uv + Python 3.14) is the gate, and the
local dev loop needs WSL (not installed on this machine) or an equivalent Linux environment.

## 9. Delivery

HACS custom repository (public GitHub: `zakarls/ha-mcp`) → install → restart → add the **HA MCP admin tools**
integration (one click) → the already-enabled MCP Server serves it ("Expose all AI tools" is on) → connect Claude
clients to `/api/mcp` on the Nabu Casa hostname.
Endpoint for every client: `https://<id>.ui.nabu.casa/api/mcp` (the raw Nabu Casa
hostname, not `ha.example.com`, until the custom-alias issuer bug — core #153820 — is confirmed fixed).

## 10. Open questions

- Does Claude.ai complete HA's OAuth flow (DCR? redirect URI allowlist?) — research track 3.
- Does the MCP Server integration serve streamable-HTTP or only SSE on 2026.12 — track 1.
- How large may tool results be (dashboard JSON, entity lists) before the transport/clients choke — tracks 1+3.
