# What Anthropic's Claude clients require from a remote MCP server (OAuth) — as of December 2026

Scope: verifying whether Home Assistant's built-in `mcp_server` integration, reached through a Home Assistant Cloud / Nabu Casa URL (`https://<id>.ui.nabu.casa/api/mcp`) or a custom domain, can be used from claude.ai (web/mobile), Claude Desktop, and Claude Code with OAuth.

Confidence legend: **[documented]** = stated in Anthropic / MCP / Home Assistant official docs or fetched live from a canonical URL; **[user-reported]** = GitHub issue / forum report; **[inferred]** = my reading of several sources together.

Research date: 2026-12-21.

---

## 0. Priority answer: CIMD (Client ID Metadata Documents) support in Anthropic clients

Context from the live HA instance (supplied by the coordinator): HA's authorization-server metadata has **no `registration_endpoint`** (no RFC 7591 DCR), advertises `"client_id_metadata_document_supported": true`, PKCE `S256`, `token_endpoint_auth_methods_supported: ["none"]`, and grants `authorization_code` + `refresh_token`. This matches HA core PR #166220, "Add client_id_metadata_document_supported to the OAuth Authorization Server Metadata", shipped in HA 2026.5 **[documented]** (https://www.home-assistant.io/changelogs/core-2026.5).

So the decisive question is whether Claude clients can act as a CIMD client. **Answer: yes, on every Claude surface, with conditions HA already meets.**

### (a) claude.ai custom connectors (web, mobile, Cowork, and Claude Desktop's Connectors UI — they share one OAuth client)

- **CIMD is supported and is the recommended option.** The "Add custom connector" dialog's **OAuth client** setting offers three choices: **"Claude's OAuth client (CIMD)"** (a.k.a. "Use Claude's published identity") — "the recommended option. The server reads Claude's client details from a Client ID Metadata Document that Anthropic hosts"; **"Automatic registration (DCR)"**; and **"Your own OAuth client"**. **[documented]** https://claude.com/docs/connectors/custom/add-unlisted#choose-authentication-settings
- **The `client_id` Claude presents (public client):** `https://claude.ai/oauth/mcp-oauth-client-metadata`. Fetched live 2026-12-21 **[documented]**:

  ```json
  {
    "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "client_name": "Claude",
    "client_uri": "https://claude.ai",
    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
    "grant_types": ["authorization_code", "refresh_token", "urn:ietf:params:oauth:grant-type:jwt-bearer"],
    "response_types": ["code"],
    "token_endpoint_auth_method": "none"
  }
  ```

  A second, confidential variant exists at `https://claude.ai/oauth/mcp-oauth-client-metadata/confidential_client` (`token_endpoint_auth_method: "private_key_jwt"`, `ES256`, `jwks_uri: https://claude.ai/v1/mcp/jwks`). Claude uses it only when the AS lists `private_key_jwt` in `token_endpoint_auth_methods_supported`; HA lists only `none`, so the public document is the one HA will see. **[documented]** https://claude.com/docs/connectors/building/authentication#dcr-and-cimd-details
- **Redirect URI:** `https://claude.ai/api/mcp/auth_callback` (exactly one, for all hosted surfaces). **[documented]** Same page, "Callback URLs". Because this redirect_uri shares scheme+host with the `client_id` URL, HA's IndieAuth-style check ("the redirect URI shares the client ID's scheme and domain") passes. **[inferred, consistent with HA docs]** https://www.home-assistant.io/integrations/mcp_server/
- **Selection rule Anthropic applies:** "Claude normally selects CIMD only when your authorization server metadata advertises both `"client_id_metadata_document_supported": true` and `"none"` in `token_endpoint_auth_methods_supported`, and otherwise falls back to DCR." HA advertises both. **[documented]** https://claude.com/docs/connectors/building/authentication#dcr-and-cimd-details
- **Is DCR required?** No. DCR is one of three options; CIMD or a user-supplied client ID both work without a `registration_endpoint`. **[documented]**
- **Client secret:** HA issues none. The dialog says "Leave the secret blank unless your authorization server requires one"; HA docs say "If a client requires one, enter any text; if optional, leave it blank." **[documented]**
- **Microsoft's Entra CIMD page independently lists** `https://claude.ai/oauth/mcp-oauth-client-metadata` (Claude) and `https://claude.ai/oauth/claude-code-client-metadata` (Claude Code) as supported CIMD clients. **[documented, third party]** https://docs.azure.cn/en-us/entra/agent-id/client-id-metadata-documents

### (b) Claude Code (`claude mcp add --transport http|sse`)

- **CIMD supported, auto-discovered:** "Claude Code also supports servers that use a Client ID Metadata Document (CIMD) instead of Dynamic Client Registration, and discovers these automatically." **[documented]** https://code.claude.com/docs/en/mcp
- **Its `client_id`:** `https://claude.ai/oauth/claude-code-client-metadata`. Fetched live **[documented]**:

  ```json
  {
    "client_id": "https://claude.ai/oauth/claude-code-client-metadata",
    "client_name": "Claude Code",
    "client_uri": "https://claude.ai",
    "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
    "grant_types": ["authorization_code", "refresh_token"],
    "response_types": ["code"],
    "application_type": "native",
    "token_endpoint_auth_method": "none"
  }
  ```

- **Redirect URI at runtime:** a loopback URL on an **ephemeral port**, e.g. `http://localhost:3118/callback`. Anthropic tells server authors: "match both with the port component ignored" (RFC 8252 §7.3 for `127.0.0.1`; apply the same to `localhost`). **[documented]** https://claude.com/docs/connectors/building/authentication#callback-urls
  - **HA-specific risk:** HA's CIMD redirect_uri validation must do a port-agnostic loopback match for Claude Code to work. Home Assistant's own docs show the `claude mcp add --transport http home-assistant <url>` + `claude mcp login home-assistant` recipe as a supported path, which implies HA handles this, but I found no explicit statement of HA's loopback matching rule. **[inferred; verify on the live instance]** https://www.home-assistant.io/integrations/mcp_server/
  - Known regression: Claude Code v2.1.229 sent `http://127.0.0.1:PORT/callback` instead of `localhost`; v2.1.231 restored the `localhost` form. Both are in the CIMD doc anyway. **[documented]**
- Both `--transport http` and `--transport sse` support OAuth (`--client-id`/`--callback-port` flags "only apply to HTTP and SSE transports"). **[documented]**

### (c) Claude Desktop

- Remote servers are added through **Settings > Connectors > Add > Add custom connector**, which is the **same connectors system as claude.ai** (same dialog, same CIMD option, same `https://claude.ai/oauth/mcp-oauth-client-metadata` client and `https://claude.ai/api/mcp/auth_callback` redirect). "claude.ai on the web, Desktop, mobile, and Cowork share this client." **[documented]** https://claude.com/docs/connectors/building/authentication#anthropic-held-client-credentials
- `claude_desktop_config.json` is for **local stdio servers only**; Anthropic's help article states Claude Desktop will not connect to remote servers configured directly there. **[documented]** https://support.claude.com/en/articles/11503834
- The connection to the MCP server **originates from Anthropic's servers**, not the user's machine, even in Desktop. HA docs repeat this: "Claude connects to your MCP server from the cloud, also when you use Claude Desktop." **[documented]**

### (d) Home Assistant community reports (2025–2026) of Claude connecting via OAuth

| Date | Source | Client | Outcome |
|---|---|---|---|
| Oct 2025 – Nov 2026 | core issue #153820 (open) | claude.ai / Desktop / ChatGPT | Nov 2025: Claude Desktop worked on 2025.11 via `/api/mcp` using `https://claude.ai/api/mcp/auth_callback` as client_id (pre-CIMD IndieAuth style). Remote claude.ai failed for many. May 2026: maintainer allenporter notes CIMD in beta; could not get remote connectors working when internal and external URLs matched (WWW-Authenticate mismatch). Jun 2026: a user found a custom domain broke redirects and switching to the Nabu Casa URL fixed it. Oct–Nov 2026: users still report 401 on `/api/mcp` from Anthropic IPs on 2026.10. No fix merged. **[user-reported]** https://github.com/home-assistant/core/issues/153820 |
| Feb 2026 | community thread 986623 | claude.ai Connectors | Authorization URL went to `/authorize` instead of `/auth/authorize` because the request hostname did not match HA's configured URL, so `.well-known` returned relative paths without `issuer`. Setting Settings > System > Network URL fixed the redirect; HA login page then appeared and authorized, but Claude reported "Your account was authorized but the integration rejected the credentials." Not completed. **[user-reported]** https://community.home-assistant.io/t/home-assistant-mcp-server-oauth-redirect-missing-auth-in-authorization-url/986623 |
| Jun 2026 | community thread 1013421 | claude.ai | `/api/mcp` via Cloudflare tunnel; "Authorization with the MCP server failed"; HA logs showed a refresh token issued then "invalid authentication" from Anthropic IP 160.79.106.37 — i.e. the HA login page appeared and OAuth completed, but the resulting token was rejected on `/api/mcp`. One reply: use the Nabu Casa public endpoint. Another user said "that worked" after a reverse-proxy fix without detail. **[user-reported]** https://community.home-assistant.io/t/cannot-connect-claude-ai-to-mcp-server/1013421 |
| Jul–Oct 2026 | home-assistant.io issue #47091 (closed) | claude.ai | OAuth only worked when the `*.ui.nabu.casa` URL was entered in Claude; a custom alias returned relative endpoint paths and no `issuer`. Maintainers: hostname must match the configured Internal/External URL; docs updated Oct 10, 2026 to say which hostname to use. **[user-reported, maintainer-confirmed]** https://github.com/home-assistant/home-assistant.io/issues/47091 |

**Net:** I found no public report explicitly confirming an end-to-end success with the **"Use Claude's published identity" (CIMD)** option on HA 2026.5+. The official HA docs present it as the supported path and HA 2026.5 added the metadata flag; failures reported after that are dominated by hostname/`issuer` mismatches and token-audience rejection rather than CIMD itself. Treat "works" as **plausible but unverified** until tested. **[inferred]**

### Redirect-URI mismatch reports relevant to HA's CIMD validation

- HA validates the requested `redirect_uri` against the fetched CIMD document and (IndieAuth style) requires same scheme+domain as `client_id`. claude.ai: `client_id` host `claude.ai`, redirect host `claude.ai` → match. Claude Code: `client_id` host `claude.ai`, redirect `http://localhost:PORT/callback` → **only passes if HA exempts loopback redirects from the same-origin rule and ignores the port**. No HA-specific mismatch report found for Claude Code; the Cursor forum thread shows the failure shape (AS fetches CIMD, gets an empty/oversized redirect list → "redirect_uri not allowed"). **[inferred / user-reported]** https://forum.cursor.com/t/grok-bot-custom-mcp-oauth-fails-before-sign-in-redirect-uri-not-allowed/171877
- Pre-CIMD HA docs wrongly told users to set client_id to the HA URL; that guarantees failure. Current docs: client_id must be the AI app's base URL (`https://claude.ai`) — moot when CIMD is selected because Claude supplies its own URL. **[documented]**

---

## 1. claude.ai (web + mobile) custom connectors

**Transports** **[documented]**
- Streamable HTTP is the recommended/primary transport. The legacy HTTP+SSE transport is still accepted: the dialog's **Advanced > Transport** option exists and "A URL ending in `/sse` selects the older SSE transport." Anthropic's building guide describes SSE as "being deprecated in favor of Streamable HTTP"; no hard removal date published. https://claude.com/docs/connectors/custom/add-unlisted, https://claude.com/docs/connectors/building
- Server must be reachable from the public internet over **HTTPS on port 443**; "Claude can't connect to a URL that specifies another port." https://support.claude.com/en/articles/11175166
- Connections originate from Anthropic's egress ranges `160.79.104.0/21` and `153.61.216.0/21` (part of `153.61.208.0/20`). Connectors are **IPv4-only**; hostnames resolving to private, CGNAT (`100.64.0.0/10`), loopback, or mixed public/private addresses are rejected before any request is sent. https://platform.claude.com/docs/en/api/ip-addresses, https://claude.com/docs/connectors/building/troubleshooting

**Auth modes** **[documented]** (https://claude.com/docs/connectors/building/authentication#supported-authentication-types)
- `oauth_cimd` — OAuth 2.1 with Client ID Metadata Document (default-supported).
- `oauth_dcr` — OAuth 2.1 with RFC 7591 DCR (default-supported).
- Pre-registered client: user enters client ID (and optional secret) under **"Your own OAuth client"**; register redirect `https://claude.ai/api/mcp/auth_callback`.
- `static_headers` — API key / bearer token in a request header (Authorization, x-api-key, x-auth-token, or an Anthropic-approved custom name; up to 4 headers). Cannot set `Authorization` as a static header on an OAuth connection.
- `none` — authless; plus **"Sign in when needed"** (lazy auth: server returns 401 only for protected tool calls).
- `client_credentials` (machine-to-machine) is **not** supported.

**Is DCR required?** No (see §0). **[documented]**

**Redirect URI:** `https://claude.ai/api/mcp/auth_callback`. **[documented]**

**OAuth specifics Claude enforces** **[documented]**
- PKCE `S256` on every authorization request; AS should advertise `code_challenge_methods_supported: ["S256"]`.
- Sends RFC 8707 `resource` = canonical MCP URL (lowercase scheme/host, no trailing slash, includes path) on authorize and token requests.
- Scope selection: `scope` from the 401 `WWW-Authenticate` header, else PRM `scopes_supported`; appends `offline_access` if the AS lists it in `scopes_supported` (needed for refresh tokens).
- Sign-in starts **only** on an HTTP **401** with `WWW-Authenticate: Bearer resource_metadata="..."`; a `WWW-Authenticate` on a 200 is ignored. Fallback probing: `/.well-known/oauth-protected-resource/<mcp-path>` then `/.well-known/oauth-protected-resource`.
- Uses only the **first** entry of `authorization_servers`.
- AS metadata: tries `/.well-known/oauth-authorization-server` then `/.well-known/openid-configuration`.
- Timeouts: 10 s for discovery/registration/token, 30 s for refresh. Token endpoint must accept `application/x-www-form-urlencoded`.
- Refresh: reactive on 401 and proactive 5 min before expiry; expects `invalid_grant` on dead refresh tokens; rotate refresh tokens for public clients.
- Discovery metadata is cached globally per server URL for ~5 minutes.
- Auth settings can't be edited after adding; remove and re-add.

**Plan tiers** **[documented]** https://support.claude.com/en/articles/11175166
- Free (1 custom connector), Pro, Max, Ultra, Team, Enterprise. Team: Owners/Primary Owners add connectors; Enterprise: Owners or custom roles with library management. MCP tunnels (private-network servers) are Enterprise-only.
- Mobile: setup is in the web/desktop connectors page; mobile apps use the same Anthropic-originated connection. **[documented, mobile setup implied]**

## 2. Claude Code

**Transports** **[documented]** https://code.claude.com/docs/en/mcp
- `--transport http` (recommended; Streamable HTTP), `--transport sse` (deprecated: "The SSE (Server-Sent Events) transport is deprecated. Use HTTP servers instead"), `stdio`, and `ws` via JSON config (no OAuth on ws). From v2.1.265, Claude Code tries HTTP first and auto-falls back to SSE.
- Connects **directly from the user's machine** (so LAN/VPN hosts work; HA docs: "Claude Code connects to MCP servers over HTTPS only").
- OAuth credentials are sent only to a token endpoint over HTTPS or at `localhost`/`127.0.0.1`/`::1` (v2 MCP runtime); `MCP_SDK_GENERATION=v1` lifts this.

**OAuth** **[documented]**
- Triggered by 401/403; sign in with `/mcp` or `claude mcp login <name>` (`--no-browser` prints the URL for SSH). Headless `claude -p` cannot run OAuth; authenticate interactively first.
- Discovery: RFC 9728 PRM at `/.well-known/oauth-protected-resource`, then RFC 8414 at `/.well-known/oauth-authorization-server`; override with `oauth.authServerMetadataUrl` (must be `https://`). `oauth.scopes` pins scopes; `offline_access` appended if advertised.
- **CIMD:** supported and auto-discovered; client_id `https://claude.ai/oauth/claude-code-client-metadata`, redirect `http://localhost:<ephemeral>/callback` (see §0b).
- **No DCR + no CIMD:** error "Incompatible auth server: does not support dynamic client registration"; then use pre-registered credentials:
  `claude mcp add --transport http --client-id <id> --client-secret --callback-port 8080 my-server https://.../mcp` (secret prompted or via `MCP_CLIENT_SECRET`), or `claude mcp add-json` with `"oauth":{"clientId":"...","callbackPort":8080}`. Register `http://localhost:8080/callback`.
  - **[user-reported]** bugs: #68853 (`clientId` camelCase written, SDK reads `client_id` → DCR error), #67258 (still attempts DCR with pre-configured client), #59460 (re-registers via DCR on every auth), #46623 (silent DCR failure). https://github.com/anthropics/claude-code/issues/68853 etc.
- **Static headers:** `--header "Authorization: Bearer <token>"` or `"headers"` in `.mcp.json` with `${VAR}` / `${VAR:-default}` expansion (Anthropic/cloud credential env names expand to empty). If a static `Authorization` header is rejected, Claude Code reports failure and does **not** fall back to OAuth.
- **Token storage:** "stored securely and refreshed automatically"; client secret "in your system keychain (macOS) or a credentials file". Server config in `~/.claude.json` (local/user scope) or `.mcp.json` (project). `claude mcp remove` deletes tokens locally but does not revoke at the AS; `claude mcp logout <name>` revokes. **[documented]**
- HA's documented recipe: `claude mcp add --transport http home-assistant <url>` then `claude mcp login home-assistant`. **[documented]**

## 3. Claude Desktop

- Remote MCP = **Connectors** (Settings > Connectors), identical to claude.ai: same transports (Streamable HTTP, legacy SSE via `/sse`), same auth modes (CIMD / DCR / own client / request headers / none), same client_id `https://claude.ai/oauth/mcp-oauth-client-metadata`, same redirect `https://claude.ai/api/mcp/auth_callback`, same plan rules, and the connection **originates from Anthropic's cloud**. **[documented]** https://claude.com/docs/connectors/custom/add-unlisted, https://claude.com/docs/connectors/building/authentication
- `claude_desktop_config.json` = local stdio servers only; not available to claude.ai or cloud Cowork; advanced research cannot call them. **[documented]** https://support.claude.com/en/articles/11503834
- Local **desktop extensions (.mcpb)** are the sanctioned way to run something on-device; they can bridge to a LAN HA, but that is not the OAuth/connector path. **[documented]**
- **[user-reported]** An org-managed custom connector in Desktop attempted DCR against a server without it; the same server worked via a local `mcp-remote` stdio bridge. https://github.com/anthropics/claude-ai-mcp/issues/402

## 4. MCP spec authorization flow (current spec 2026-07-28; 2025-11-25 and 2025-06-18 also checked)

Sources: https://modelcontextprotocol.io/specification/latest/basic/authorization, .../authorization/authorization-server-discovery, .../authorization/client-registration **[documented]**

Step by step:
1. Client sends an MCP request without a token → server returns **401** with `WWW-Authenticate: Bearer resource_metadata="<PRM URL>"` (optionally `scope="..."`). Server MUST use the header; clients MUST parse it and MUST fall back to `/.well-known/oauth-protected-resource/<path>` then `/.well-known/oauth-protected-resource`.
2. Client GETs the **Protected Resource Metadata** (RFC 9728). Document MUST include `authorization_servers` (≥1). `resource` must match the MCP URL (Claude: exactly as the user entered it).
3. Client fetches **Authorization Server Metadata**. AS MUST provide RFC 8414 or OIDC Discovery; clients MUST try both. Issuer without path: `/.well-known/oauth-authorization-server` then `/.well-known/openid-configuration`. Issuer with path: RFC 8414 path-insertion, OIDC path-insertion, OIDC path-append. Client MUST reject a document whose `issuer` ≠ the issuer used to build the URL (this is exactly what bit HA when it returned relative paths and no `issuer`).
4. **Client registration** — priority: pre-registered creds → **CIMD** if `client_id_metadata_document_supported: true` → DCR if `registration_endpoint` → prompt user. AS/clients SHOULD support CIMD; DCR is **deprecated as of 2026-07-28** (retained ≥12 months). AS MUST fetch the CIMD URL, verify `client_id` equals the URL, validate `redirect_uri` against `redirect_uris`.
5. Client generates **PKCE S256**, includes `resource=<canonical MCP URL>` (RFC 8707, MUST), selects scopes (401 `scope` → PRM `scopes_supported` → none), records expected `issuer`, opens the browser to `authorization_endpoint`.
6. User authenticates/consents; AS redirects to the registered callback with `code` (+ `iss`, RFC 9207; SHOULD). Client validates `iss` if present.
7. Client POSTs to `token_endpoint` with `code`, `code_verifier`, `resource`, `client_id` (form-urlencoded) → access token (+ refresh token; AS MUST rotate refresh tokens for public clients).
8. Client sends `Authorization: Bearer <token>` on **every** request; server MUST validate audience (token issued for this MCP resource) and return 401 on invalid/expired, 403 + `WWW-Authenticate: Bearer error="insufficient_scope", scope="..."` for step-up.

What a server may omit and still work with Claude clients **[documented + inferred]**:
- **DCR (`registration_endpoint`)** — omit if CIMD is advertised (HA's case) or users enter a client ID.
- **`WWW-Authenticate` `resource_metadata` pointer** — Claude falls back to well-known probing on the MCP origin, but only if those paths are served. Spec says server MUST do one or the other.
- **OIDC discovery** — one of RFC 8414 / OIDC is enough.
- **`scope` in the 401** — Claude then requests PRM `scopes_supported` (may be empty).
- **`offline_access`** — optional; without it in AS `scopes_supported` Claude won't get refresh tokens via that mechanism (HA issues refresh tokens via `refresh_token` grant regardless).
- **`iss` in authorization response** — SHOULD, not MUST.
- **Resource-indicator enforcement at the AS** — client still sends `resource`; AS may ignore it, but the RS must still verify audience somehow.
- Cannot omit: 401 status for sign-in start (Claude ignores `WWW-Authenticate` on 200), HTTPS, PKCE S256, absolute URLs and `issuer` in AS metadata, exact redirect-URI registration, form-urlencoded token endpoint.

## 5. Gotchas reported by self-hosters (2025–2026)

1. **Claude.ai connects from Anthropic's cloud, not your device** — the HA endpoint must be publicly routable (IPv4 A record, no private/CGNAT/loopback results, no split-horizon DNS giving a private IP). "Works in Claude Code / curl but not claude.ai" is the signature. **[documented]** https://claude.com/docs/connectors/building/troubleshooting
2. **HTTPS on 443 only** for claude.ai; non-443 ports refused. Claude Code allows http only for localhost token endpoints. **[documented]**
3. **Hostname must equal HA's configured Internal/External URL** or HA's `/.well-known/oauth-authorization-server` returns **relative** endpoints without `issuer`; Claude then redirects to `https://host/authorize` (404) or rejects the metadata. Entering the `*.ui.nabu.casa` URL avoids this; a custom alias/Cloudflare tunnel breaks it unless HA's network URL matches. **[user-reported, maintainer-confirmed]** #47091, #153820, thread 986623.
4. **Redirects drop `Authorization`** — if the registered URL 3xx-redirects to another host (apex→www, CDN), Claude follows and drops the header → "Authorization with the MCP server failed." **[documented]**
5. **Reverse proxies** must forward `X-Forwarded-Host`/`X-Forwarded-Proto` and be listed in HA `http: trusted_proxies`, or discovery/redirects break. Cloudflare bot rules / WAF 403s block Anthropic's IPs — allowlist `160.79.104.0/21` and `153.61.216.0/21`. **[documented + user-reported]** HA mcp_server docs; ha-mcp issue #1669.
6. **Token audience / `resource` mismatch** — Claude sends `resource` = canonical URL including path; HA must accept tokens for that resource. Users saw HA issue a refresh token then return "invalid authentication" on `/api/mcp` (OAuth completed, token rejected). Internal URL == external URL also produced a `WWW-Authenticate`/PRM `resource` mismatch for the maintainer. **[user-reported]** #153820, thread 1013421.
7. **Client ID pitfalls (pre-CIMD)** — using the HA URL as client_id fails IndieAuth same-origin check; `https://claude.ai` or `https://claude.ai/api/mcp/auth_callback` worked for Desktop in late 2025. With CIMD selected this is irrelevant. **[documented + user-reported]**
8. **Scopes** — Claude requests whatever the 401 `scope` / PRM `scopes_supported` says and adds `offline_access` if advertised; over-broad `scopes_supported` yields an ugly consent screen. HA advertises no scopes → Claude omits `scope`. **[documented / inferred]**
9. **SSE deprecation** — MCP spec: HTTP+SSE (2024-11-05) deprecated since 2025-03-26, "eligible for removal in a future revision" (SEP-2596). Claude.ai still accepts `/sse` URLs; Claude Code marks SSE deprecated with auto-fallback. HA's current main endpoint is Streamable HTTP at `/api/mcp` (added PR #153779, HA 2025.11); the old `/mcp_server/sse` path is no longer mentioned in HA docs — **use `/api/mcp`**. **[documented]**
10. **Legacy Streamable HTTP mechanics** — spec 2026-07-28 removed `Mcp-Session-Id`, GET streams and `Last-Event-ID`; servers on 2025-xx revisions (HA) interoperate via version negotiation. Requires `MCP-Protocol-Version` header and `Accept: application/json, text/event-stream`. **[documented]**
11. **Lazy auth needs a transport-level 401** — a 200 with `isError:true` never triggers sign-in. **[documented]**
12. **Timeouts** — 10 s on discovery/token; slow HA behind a proxy can intermittently fail. **[documented]**
13. **Can't edit connector auth after adding** — remove and re-add. **[documented]**
14. **Error reference IDs** — claude.ai failures carry `ofid_...` in the URL; include it when filing at https://github.com/anthropics/claude-ai-mcp/issues. **[documented]**
15. **HA security notice** — HA 2026.12.2+ is required after the orjson CVEs; Nabu Casa cut remote access for ≤2026.12.1, which would also break the Claude connector. **[documented]** https://www.home-assistant.io/blog/2026/12/11/critical-security-update-in-home-assistant-2026-12-2/

---

## Sources

Anthropic
- https://support.claude.com/en/articles/11175166 (custom connectors help article)
- https://support.claude.com/en/articles/11503834 (Claude Desktop remote MCP)
- https://claude.com/docs/connectors/custom/add-unlisted
- https://claude.com/docs/connectors/building/authentication
- https://claude.com/docs/connectors/building/lazy-authentication
- https://claude.com/docs/connectors/building/troubleshooting
- https://code.claude.com/docs/en/mcp
- https://platform.claude.com/docs/en/api/ip-addresses
- https://claude.ai/oauth/mcp-oauth-client-metadata (live)
- https://claude.ai/oauth/mcp-oauth-client-metadata/confidential_client (live)
- https://claude.ai/oauth/claude-code-client-metadata (live)

MCP specification
- https://modelcontextprotocol.io/specification/latest/basic/authorization (2026-07-28)
- https://modelcontextprotocol.io/specification/latest/basic/authorization/authorization-server-discovery
- https://modelcontextprotocol.io/specification/latest/basic/authorization/client-registration
- https://modelcontextprotocol.io/specification/latest/basic/transports/streamable-http
- https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization

Home Assistant
- https://www.home-assistant.io/integrations/mcp_server/
- https://www.home-assistant.io/changelogs/core-2026.5 (PR #166220)
- https://github.com/home-assistant/core/issues/153820
- https://github.com/home-assistant/home-assistant.io/issues/47091
- https://community.home-assistant.io/t/cannot-connect-claude-ai-to-mcp-server/1013421
- https://community.home-assistant.io/t/home-assistant-mcp-server-oauth-redirect-missing-auth-in-authorization-url/986623
- https://www.home-assistant.io/blog/2026/12/11/critical-security-update-in-home-assistant-2026-12-2/

Other
- https://docs.azure.cn/en-us/entra/agent-id/client-id-metadata-documents (lists Claude CIMD URLs)
- https://github.com/anthropics/claude-code/issues/68853, /67258, /59460, /46623
- https://github.com/anthropics/claude-ai-mcp/issues/402, /227, /215
- https://forum.cursor.com/t/grok-bot-custom-mcp-oauth-fails-before-sign-in-redirect-uri-not-allowed/171877
