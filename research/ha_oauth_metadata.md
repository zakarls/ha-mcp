# HA OAuth metadata — captured from the live instance (HA 2026.12.2), 2026-12-21

Source: `GET http://<ha-lan-ip>:8123/.well-known/oauth-authorization-server` and
`/.well-known/oauth-protected-resource` (unauthenticated, served by HA core itself — not by the
`mcp_server` integration, which is **not** set up on this instance: `/mcp_server/sse` and
`/mcp_server/mcp` return 404). Confidence: **verified** (primary source).

## oauth-authorization-server

```json
{
 "authorization_endpoint": "http://<ha-lan-ip>:8123/auth/authorize",
 "token_endpoint": "http://<ha-lan-ip>:8123/auth/token",
 "revocation_endpoint": "http://<ha-lan-ip>:8123/auth/revoke",
 "grant_types_supported": ["authorization_code", "refresh_token"],
 "token_endpoint_auth_methods_supported": ["none"],
 "revocation_endpoint_auth_methods_supported": ["none"],
 "client_id_metadata_document_supported": true,
 "code_challenge_methods_supported": ["S256"],
 "response_types_supported": ["code"],
 "service_documentation": "https://contributors.home-assistant.io/core/internals/auth-api/",
 "issuer": "http://<ha-lan-ip>:8123"
}
```

## oauth-protected-resource

```json
{
 "resource": "http://<ha-lan-ip>:8123",
 "authorization_servers": ["http://<ha-lan-ip>:8123"],
 "resource_documentation": "https://contributors.home-assistant.io/core/internals/auth-api/"
}
```

## What this establishes

1. HA core is an **OAuth 2.1 authorization server**: authorization-code + refresh-token grants, **PKCE S256
   required**, **public clients only** (`token_endpoint_auth_methods_supported: ["none"]` — no client secrets).
2. **No Dynamic Client Registration** (no `registration_endpoint`). Clients identify themselves with
   **Client ID Metadata Documents** (`client_id_metadata_document_supported: true`): the `client_id` is an
   HTTPS URL that serves a JSON document declaring the client's name and `redirect_uris`. This is HA's
   long-standing IndieAuth-style model, now expressed in the OAuth 2.1 / MCP (SEP-991) vocabulary.
3. `issuer`/`resource` are derived from the request host, so through Nabu Casa they will read
   `https://ha.example.com` — consistent with the MCP authorization discovery flow
   (WWW-Authenticate → protected-resource metadata → authorization-server metadata).
4. Therefore the single compatibility gate for Claude.ai / Claude Code / Claude Desktop is:
   **does the client support Client ID Metadata Documents (rather than requiring DCR)?** —
   see `claude_clients_oauth.md`.
