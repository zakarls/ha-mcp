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
- `mcp_server` integration is **not yet set up** (its endpoints 404); `llm` helper is loaded; `cloud` remote
  is enabled but the tunnel is currently blocked by the UniFi gateway (since 2026-12-09).

⏳ From research (pending):
- MCP Server integration: transport(s), multi-API selection, limits — `research/mcp_server_integration.md`
- LLM API contract: `llm.API` / `APIInstance` / `Tool`, schema conversion, LLMContext user — `research/llm_api.md`
- Claude client requirements: transports, OAuth flow, redirect URIs, DCR, gotchas — `research/claude_clients_oauth.md`

## 5. Prior art (⏳)

What exists: HA's built-in Assist LLM API (control only); community MCP servers (external, token-based);
any custom integrations registering config-editing LLM tools — to be listed with what they cover and why
we are or aren't reusing them.

## 6. Tool surface

Port of the 36 tools from `ha_mcp/server.py` (proven against this instance over REST/WS) onto HA internals.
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
Prerequisite outside this repo: the UniFi rule blocking Nabu Casa's tunnel (down since 2026-12-09) must be fixed.

## 10. Open questions

- Does Claude.ai complete HA's OAuth flow (DCR? redirect URI allowlist?) — research track 3.
- Does the MCP Server integration serve streamable-HTTP or only SSE on 2026.12 — track 1.
- How large may tool results be (dashboard JSON, entity lists) before the transport/clients choke — tracks 1+3.
