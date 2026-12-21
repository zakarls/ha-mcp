# Home Assistant LLM API framework for custom integrations (HA 2026.12.x, verified 2026-12-21)

Scope: how a custom integration registers tools that conversation agents and the built-in
`mcp_server` integration serve, verified against the `dev` branch of `home-assistant/core`
and the developer docs. Every claim cites its source; "Confidence" notes flag anything read
from a summary rather than from the source text.

Primary sources read in full (raw text):

- `homeassistant/helpers/llm.py` (978 lines) — <https://github.com/home-assistant/core/blob/dev/homeassistant/helpers/llm.py>
- `homeassistant/components/llm/{__init__,llm,websocket_api,flow}.py`, `manifest.json`
- `homeassistant/components/mcp_server/{server,http,session,types,const}.py`, `manifest.json`
- `homeassistant/components/{automation,script,config,trace,system_log,history,repairs,homeassistant}/llm.py`
- `homeassistant/components/config/{view,automation,script}.py`
- Developer docs markdown: `docs/core/llm/index.md` in `home-assistant/developers.home-assistant`
  (served at <https://developers.home-assistant.io/docs/core/llm/>, which now 301s to
  <https://contributors.home-assistant.io/core/internals/llm-api/>)
- Dev-blog posts: <https://contributors.home-assistant.io/blog/2026/09/26/llm-tool-result/>,
  <https://contributors.home-assistant.io/blog/2026/09/30/probatio-validation-engine>
- Core tests: `tests/helpers/test_llm.py`, `tests/components/mcp_server/{conftest,test_http}.py`
- probatio 0.13.0 (the version HA pins in `package_constraints.txt`) installed locally and probed.

---

## 0. The 2026 landscape in one paragraph (read this first)

The framework changed substantially between HA 2026.8 and 2026.11, and most third-party
examples online predate it:

| Release | Change | Source |
|---|---|---|
| 2026.8 | Any loaded integration's `<domain>/llm.py` is imported lazily as an "LLM tools platform"; core calls `async_get_tools(hass, llm_context, api_id)` on it per request. | `components/llm/__init__.py`; homeslice issue #68 |
| 2026.9 | Validation library switched from voluptuous to **probatio** (`import voluptuous as vol` still works via a `sys.modules` shim). Platform tool names must be `<domain>__<name>` (warning now, hard failure 2027.3). | probatio blog post; `components/llm/__init__.py` `TOOL_PREFIX_BREAKS_IN_HA_VERSION = "2027.3"` |
| 2026.10 | Tools return `llm.ToolResult(data, error)`; plain dicts deprecated (break 2027.11). `Tool` gains `title`, `annotations: ToolAnnotations`, and a required `integration` (break 2027.10). | llm-tool-result blog; `helpers/llm.py` |
| 2026.11 | New built-in **admin-only `homeassistant` LLM API** ("Home Assistant" set) fed by core `llm.py` platforms (config entries, registries, flows, traces, logs, history, repairs, call_action, render_template). Assist API renamed "Device control". MCP Server gains "Read-only" and "Require admin" options and per-API endpoints `/api/mcp/<api id>`. | `components/llm/__init__.py` `HomeAssistantAPI`; `mcp_server/http.py`; <https://www.home-assistant.io/integrations/llm/> |

Consequence for this project: much of what the user wants (registry edits, config-entry
flows, reload, traces, logs, history, call any action) **already exists in core** behind the
`homeassistant` API. A custom integration should fill the gaps (write automations/scripts/
scenes config, dashboards, backups, logbook, YAML files, restart) — see section 6.3.

Confidence: high (all read from source); the exact release numbers for 2026.8/2026.11 come
from the homeslice issue and the home-assistant.io `llm` docs rather than release notes
(medium-high).

---

## 1. Registering an API

### 1.1 Signature and semantics

```python
# homeassistant/helpers/llm.py
@callback
def async_register_api(hass: HomeAssistant, api: API) -> Callable[[], None]:
    """Register an API to be exposed to LLMs."""
    apis = _async_get_apis(hass)          # @singleton(APIS_CACHE) dict[str, API]
    if api.id in apis:
        raise HomeAssistantError(f"API {api.id} is already registered")
    apis[api.id] = api

    @callback
    def unregister() -> None:
        apis.pop(api.id)                  # KeyError if called twice (tested)
    return unregister
```

- Sync `@callback`; must run in the event loop.
- Raises `HomeAssistantError` on duplicate `id`. The returned callable unregisters; calling it
  twice raises `KeyError` (`tests/helpers/test_llm.py::test_unregister_twice`).
- The registry is a `@singleton` on `hass.data` created on first access, so registration
  works even before the `llm` integration itself is set up.
- Companion lookups: `async_get_apis(hass) -> list[API]` (discovery; registration order) and
  `async_get_api(hass, api_id: str | Sequence[str | API], llm_context) -> APIInstance`
  (merges multiple ids into a `MergedAPI`, raises `HomeAssistantError("API {key} not found")`,
  then enforces `requires_admin` — see section 5).

Source: `helpers/llm.py` lines 72–150. Confidence: high.

### 1.2 Where to call it

The developer docs' canonical example registers in a config-entry setup and unregisters on
unload:

```python
async def async_setup_api(hass: HomeAssistant, entry: ConfigEntry) -> None:
    unreg = llm.async_register_api(
        hass,
        MyAPI(hass=hass, id=f"my_unique_key-{entry.entry_id}", name=entry.title),
    )
    entry.async_on_unload(unreg)
```

Source: `docs/core/llm/index.md` "API" section. Confidence: high.

Practical notes for this project:

- The API `id` is also the MCP URL path (`/api/mcp/<API ID>`, section 1.4) and the value
  stored in conversation agents' `CONF_LLM_HASS_API`. Use a **stable id** (e.g. the domain),
  not one containing `entry.entry_id`, and mark the integration `single_config_entry: true`
  in `manifest.json` so a second entry cannot collide (duplicate id raises). The
  ha-openwrt PR review (section 6) hit exactly this: it had to ref-count registration across
  entries and remove its `hass.data` handle on unload so reload could re-register.
- Registering in `async_setup` (YAML/no entry) is legal but then there is no unload hook;
  prefer `async_setup_entry` + `entry.async_on_unload(unreg)`.
- A `StaticAPI` instance is fine when prompt/tools never depend on context; for per-request
  filtering (e.g. by user) subclass `API`.

### 1.3 Ordering / manifest dependencies

- **No manifest dependency on `llm` or `mcp_server` is needed.** `mcp_server` resolves API
  ids at **request time**: `_entry_llm_api_ids()` reads `llm.async_get_apis(hass)` when
  "Expose all AI tools" (`CONF_ALL_LLM_APIS`) is on, and
  `ModelContextProtocolStreamableApiView.post` checks
  `api_id not in {api.id for api in llm.async_get_apis(hass)}` → 404 until registered.
  (`mcp_server/http.py`.) Confidence: high.
- `mcp_server/manifest.json`: `"dependencies": ["http", "conversation"]`; no
  `after_dependencies`. `conversation/manifest.json`: `"dependencies": ["http", "intent", "llm"]`.
  `conversation` is in `default_config`, so `llm` is set up on every normal install. The
  `llm` integration is `integration_type: system`, `CONFIG_SCHEMA = cv.empty_config_schema`.
  Confidence: high.
- The only place ordering matters is the `mcp_server` **config/options flow**: when "Expose all
  AI tools" is off, the multi-select lists only APIs registered at that moment
  (`config_flow.py::_llm_api_names`). With the default (all on, for new installs) nothing
  needs to be re-selected. Confidence: high (summary of `config_flow.py`; the selector is
  `SelectSelector(multiple=True, mode=LIST)` keyed by API id).
- If you also/instead contribute tools through an `llm.py` platform (section 1.5), the
  platform is only consulted for **loaded** integrations (`LazyIntegrationPlatforms` docstring:
  "only for integrations that are loaded"), so your config entry must be loaded; no other
  ordering constraints. The docs state: "The hook is only called once the `llm` integration is
  set up, so the platform does not need to depend on `llm` itself." Confidence: high.

### 1.4 How MCP exposes it (no extra work)

From `mcp_server/http.py` module docstring and code:

- `POST /api/mcp` — Streamable HTTP (stateless) serving the configured API set
  (all registered APIs, or the selected list), honouring `CONF_REQUIRE_ADMIN` and
  `CONF_READ_ONLY`.
- `POST /api/mcp/<api_id>` — same, for one API. **Requires an admin user unless
  `api_id == "assist"`**; `read_only=False` here. Unknown id → 404.
- Legacy SSE: `GET /mcp_server/sse` + `POST /mcp_server/messages/{session_id}`.
- All views are `HomeAssistantView` with default `requires_auth = True`; the authenticated
  HA user is `request["hass_user"]`.
- Auth for remote clients: HA is an OAuth 2.0 + PKCE (S256) authorization server with
  RFC 8414 metadata at `/.well-known/oauth-authorization-server`; client ids are URLs
  (IndieAuth / "OAuth Client ID Metadata Documents"), no client secret, refresh tokens expire
  after 90 days unused. The `mcp_server` user docs describe adding it to claude.ai /
  Claude Desktop via "Add custom connector" with "Use Claude's published identity".
  Sources: <https://www.home-assistant.io/integrations/mcp_server/>,
  <https://contributors.home-assistant.io/docs/auth_api/>. Confidence: medium-high (summaries).

### 1.5 The alternative: contribute tools to the built-in `homeassistant` API via `llm.py`

```python
# custom_components/<domain>/llm.py
from homeassistant.components.llm import LLMTools
from homeassistant.helpers.llm import LLM_API_HOME_ASSISTANT, LLMContext

@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    if api_id != LLM_API_HOME_ASSISTANT:
        return None
    return LLMTools(tools=[MyAdminTool()], prompt="optional prompt fragment")
```

- Protocol: `LLMToolsPlatformProtocol.async_get_tools(hass, llm_context, api_id) -> LLMTools | None`
  (a `@callback`, i.e. **synchronous**). `LLMTools(tools: list[Tool], prompt: str | None = None)`.
  Platforms are iterated sorted by domain; exceptions are logged and skipped
  (`components/llm/__init__.py::async_get_tools`).
- Tool names **must** start with `<domain>__` (warning today, breaks 2027.3) and set
  `integration = DOMAIN`.
- Pros: tools appear in the admin-gated built-in set alongside core tools (one URL
  `/api/mcp/homeassistant`); admin enforcement is inherited. Cons: no own prompt/URL, and
  "Read-only" MCP mode hides tools lacking `annotations.read_only=True`.
- **Trap:** if your integration has a module named `llm.py` that does *not* define
  `async_get_tools`, every tool-list build logs `Error getting tools from LLM platform
  <domain>` with a traceback (observed by homeslice #68, supernote-cloud #92, ha-ai-memory
  PR #10). Either implement the hook or name your module `llm_api.py`/`tools.py`. Also do
  not shadow HA's helper with a relative `llm` import (MailMCP issue #3).
- Both approaches can coexist (homeslice 0.3.0 does exactly that: own API for non-admins
  and older cores, platform tools in the `homeassistant` API for 2026.11+), and
  `MergedAPI` de-duplicates tools that compare equal by `__eq__`.

Confidence: high.

---

## 2. The `API` class and `APIInstance`

```python
@dataclass(slots=True, kw_only=True)
class API(ABC):
    hass: HomeAssistant
    id: str
    name: str
    requires_admin: bool = False

    @abstractmethod
    async def async_get_api_instance(self, llm_context: LLMContext) -> APIInstance: ...


@dataclass(slots=True, kw_only=True)
class StaticAPI(API):
    api_prompt: str
    tools: list[Tool]
    # __post_init__ raises ValueError if a tool's name doesn't start with "<integration>__"
    # (integration taken from tool.integration or the tool class's module path)


@dataclass
class APIInstance:
    api: API
    api_prompt: str
    llm_context: LLMContext
    tools: list[Tool]
    custom_serializer: Callable[[Any], Any] | None = None

    async def async_call_tool(self, tool_input: ToolInput) -> ToolResult: ...
```

Source: `helpers/llm.py` lines 196–340. Confidence: high.

Implementation requirements for a subclass:

- Construct with **keyword args only** (`kw_only=True`). Two idioms in core/tests:
  - plain subclass with `__init__(self, hass)` calling
    `super().__init__(hass=hass, id=..., name=..., requires_admin=True)` (as `HomeAssistantAPI`);
  - `@dataclass(slots=True, kw_only=True) class MockLLMAPI(llm.API): tools: list[llm.Tool] = field(default_factory=list)`
    (`tests/components/mcp_server/conftest.py`).
- Implement `async_get_api_instance(llm_context)` returning `APIInstance(api=self,
  api_prompt=..., llm_context=llm_context, tools=[...], custom_serializer=...)`.
  It is called **per request** (every MCP `tools/list` and `tools/call`), so it may filter
  tools by `llm_context` (user, device) but should be cheap and do no I/O.
- Set `requires_admin=True` for an admin API. Enforcement happens in
  `async_get_authorized_api_instance` (section 5), **not** in your class — but see 5.3 on why
  you should still check inside tools.
- Pass `custom_serializer=llm.selector_serializer` if any tool parameter uses `cv.*`
  validators or HA selectors; otherwise they render as `{}` in MCP schemas (section 4).
- `APIInstance.__post_init__` logs a deprecation for every tool whose `integration is None`
  (and then back-fills it from the module path). `async_call_tool`: appends a
  `ConversationTraceEventType.TOOL_CALL` trace event, finds the tool by **name** (first match),
  raises `HomeAssistantError('Tool "x" not found')` otherwise, awaits
  `tool.async_call(self.api.hass, tool_input, self.llm_context)`, and wraps a legacy dict return
  in `ToolResult` with a deprecation report (`breaks_in_ha_version="2027.11.0"`).
- `MergedAPI` (used when a client selects several APIs): id is slugified ids joined by `|`,
  `requires_admin = any(...)`, duplicate tool names are namespaced `"<api-slug>__<tool>"`
  via `NamespacedTool` unless the duplicates compare equal, prompts are concatenated with a
  per-API header, and serializers are chained.

---

## 3. The `Tool` class

```python
class Tool:
    name: str
    title: str | None = None
    description: str | None = None
    parameters: probatio.Schema = probatio.Schema({})
    annotations: ToolAnnotations = ToolAnnotations()
    integration: str | None = None

    @abstractmethod
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult | JsonObjectType: ...


@dataclass(slots=True)
class ToolInput:
    tool_name: str
    tool_args: dict[str, Any]
    id: str = field(default_factory=ulid_now)
    external: bool = False      # executed by the model provider, not dispatched to tools


@dataclass(slots=True)
class ToolResult:
    data: JsonObjectType        # must be a dict
    error: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolAnnotations:
    read_only: bool = False
    destructive: bool = True
    idempotent: bool = False
    open_world: bool = True     # defaults = least safe case
```

Source: `helpers/llm.py` lines 156–235. Confidence: high.

### 3.1 Argument validation — you must do it yourself

Despite the docs table saying tool args "are converted and validated using `parameters`
schema", **`APIInstance.async_call_tool` does not validate `tool_args`**; it passes the raw
dict straight to `async_call`. Every core tool therefore starts with
`args = self.parameters(tool_input.tool_args)` and relies on `mcp_server.call_tool` catching
`probatio.Invalid` (and `HomeAssistantError`) to return `is_error=True` with
`"Error calling tool: {e}"`. Independent confirmation: esphome-mcp-integration issue #8
("HA doesn't validate arguments against `parameters` in Core 2026.10"). Defaults, `Coerce`,
`Range` etc. only apply if you call the schema. Confidence: high.

Probatio specifics (probed locally with 0.13.0): `schema(data)` returns normalised data;
failures raise `MultipleInvalid`, which **is a subclass of `Invalid`**; unknown keys fail with
`not a valid option at 'bogus'` (default `PREVENT_EXTRA`). Error strings use a dotted/quoted
path rather than voluptuous' `@ data[...]`.

### 3.2 Result serialization

- MCP path (`mcp_server/server.py::call_tool`): `types.TextContent(text=json_dumps(tool_response.data))`
  using **`homeassistant.helpers.json.json_dumps`** (orjson + HA default encoder), with
  `is_error=tool_response.error`. Non-JSON-native values that HA's encoder cannot handle will
  raise inside the handler and surface as a JSON-RPC error, so normalise first. Core idioms:
  - `json_loads_object(json_dumps(config))` for config dicts (automation/script `GetConfigTool`);
  - `json.loads(json.dumps(result, cls=ExtendedJSONEncoder), parse_constant=lambda _: None, parse_int=...)`
    for arbitrary trace variables (`trace/llm.py`);
  - ISO strings for datetimes, `str()` for enums/Decimals (`homeassistant/llm.py`).
- Conversation path: `ToolResult` is stored on `ToolResultContent.result` in the chat log and
  serialized by the provider integration. Confidence: high.
- Error signalling: raise `HomeAssistantError` (framework words it) **or** return
  `ToolResult(data={"error": "..."}, error=True)` (you word it). Core uses the latter for
  user-facing validation failures and the former for "not found". Any other exception type
  propagates out of the MCP handler (JSON-RPC error, logged).

### 3.3 Size limits

- None enforced by `helpers/llm.py` or `mcp_server`. Core tools self-limit and paginate:
  `_LIMIT = 50` items with `next_offset` (automation/script/scene lists),
  `_SEARCH_LIMIT = 15/20`, `LOG_QUERY_MAX_CHARACTERS = 10000` and `_MAX_LIMIT = 50`
  (system_log), `_MAX_ROWS = 500` (history, returned as CSV to save tokens),
  `TEMPLATE_MAX_OUTPUT = 16 KiB`, `ACTION_DESCRIPTION_MAX_SIZE = 16 KiB`. Follow the same
  pattern (offset/limit + `next_offset`, compact ids via `llm.format_short_ids`).
  Confidence: high.
- Inbound request bodies are subject to HA's aiohttp `client_max_size` (not LLM-specific).

### 3.4 Other requirements

- `name` must be `<integration>__<something>` (enforced by `StaticAPI.__post_init__`
  with `ValueError`; warned for platform tools). MCP `MergedAPI` namespacing uses the same
  double underscore.
- Set `integration = DOMAIN`, `title`, accurate `annotations` (MCP "Read-only" mode drops
  tools without `read_only=True`; clients show `destructiveHint` etc.).
- Implement `__eq__` on stateless tools if the same tool may be returned by two APIs that a
  client merges (core `GetDateTimeTool` does this).
- `async_call` must be a coroutine; blocking I/O (YAML reads/writes) goes through
  `hass.async_add_executor_job` — homeslice got a "blocking call" warning for
  `Path.read_text()` on the loop.

---

## 4. Schema conversion (probatio → JSON Schema for MCP)

### 4.1 Mechanism

`mcp_server/server.py::_format_tool`:

```python
input_schema = probatio.to_openapi(tool.parameters, custom_serializer=custom_serializer, openapi_version="3.1.0")
mcp_schema = {"type": "object", "properties": input_schema.get("properties", {})}
if required := input_schema.get("required"):
    mcp_schema["required"] = required
types.Tool(name=tool.name, title=tool.title, description=tool.description or "",
           input_schema=mcp_schema,
           annotations=types.ToolAnnotations(read_only_hint=..., destructive_hint=..., idempotent_hint=..., open_world_hint=...))
```

`voluptuous_openapi` is **not** used anymore; probatio ships `to_openapi`, `to_json_schema`,
`from_openapi`. `custom_serializer` comes from the `APIInstance`. Note the wrapper copies
only `properties`/`required`, so the **top-level** `additionalProperties: false` that probatio
emits is dropped (top level is open); nested objects keep theirs. Confidence: high.

### 4.2 Construct → schema table (probed with probatio 0.13.0 via the exact call above)

| probatio / vol construct | Rendered property | Notes |
|---|---|---|
| `Required("k", description="d")` | in `required`; `"description": "d"` | `description` must be a **string**; a dict (HA options-flow `{"suggested_value": ...}`) is emitted verbatim and is invalid JSON Schema |
| `Optional("k", default=5): int` | `{"type":"integer","default":5}` | default only emitted if JSON-representable |
| `str` / `int` / `float` / `bool` | `string` / `integer` / `number` / `boolean` | |
| `In(["a","b"])` | `{"type":"string","enum":[...]}` | type inferred from values |
| `Any(str, [str])` | `{"anyOf":[{"type":"string"},{"type":"array","items":{"type":"string"}}]}` | |
| `Maybe(str)` | `anyOf [null, string]` | core test `test_mcp_tools_list_json_schema` asserts this |
| `All(Coerce(int), Range(min=0))` | `{"type":"integer","minimum":0}` | `Range(min_included=False)` → `exclusiveMinimum` (core test) |
| `All([str], Length(min=1))` | `{"type":"array","items":{"type":"string"},"minItems":1}` | `NonEmpty()` == `Length(min=1)` |
| nested `{Required("x"): int, Optional("y"): str}` | object with `properties`, `required`, `additionalProperties:false` | |
| bare `dict`, `{str: object}`, `Schema({}, extra=ALLOW_EXTRA)` | `{"type":"object","additionalProperties":true}` | the right way to accept free-form `data`/`target` (core `CallActionTool` uses `dict`) |
| `object` / `Any` type | `{}` | |
| `Boolean()` | open `{}` in `to_openapi` | core writes `All(Boolean(), bool)` so the type is pinned |
| `Lower`, `Strip`, `Upper` | `format: "lower"` etc. (3.1 output) | harmless; wrap with `All(str, Lower, In(...))` as core does |
| `EnsureList()` | `anyOf` of item and list | used by core for "single or list" params |
| `Match(r"...")` | `pattern` (ECMA-262 dialect, anchored) | |
| **unknown callable** (e.g. `cv.string`, `cv.entity_domain(...)`, your own function) | `{}` | unless `custom_serializer` returns a dict for it |

Confidence: high (direct output); the `Boolean`/`Lower`/`Match` rows are from the probatio
guide (medium-high).

### 4.3 `custom_serializer` and `llm.selector_serializer`

`custom_serializer(schema_node) -> dict | probatio.UNSUPPORTED` is called first for every
node; returning `UNSUPPORTED` defers to the default. HA's `llm.selector_serializer` handles:
`cv.string`, `intent.non_empty_string`, `cv.entity_id`, `cv.entity_id_or_uuid`,
`cv.strict_entity_id`, `cv.service`, `cv.boolean`, and every `homeassistant.helpers.selector`
Selector (Entity → `format: entity_id`, Select → `enum`, Number → min/max, Object →
properties/`additionalProperties`, Target → `cv.TARGET_ID_FIELDS`, Template →
`format: jinja2`, etc.). Both built-in APIs pass it; **a custom API must pass it explicitly**
(`APIInstance(..., custom_serializer=llm.selector_serializer)`) or use plain Python types.
`cv.entity_domain(DOMAIN)` (used by core `GetConfigTool`) is *not* special-cased and renders
`{}` — acceptable because the description explains it, but prefer `str` + in-tool validation
for anything the model must get right. Confidence: high.

### 4.4 Voluptuous compatibility

- Since 2026.9 HA does not install voluptuous; at startup it installs
  `probatio.compat.install_as_voluptuous()` so `import voluptuous as vol` resolves to probatio
  ("for as long as you like", blog). Core's own lint bans the import. Recommendation: write
  `import probatio as vol` (one-line change), set `homeassistant>=2026.10` (first release
  with `ToolResult`/`ToolAnnotations`/`Tool.integration`) in `hacs.json`, and **do not list
  `voluptuous` in `requirements`** (installing the real package can shadow the shim and
  triggers a `RuntimeWarning`). Sources: probatio blog, <https://probatio.frenck.dev/recipes/home-assistant/>.
  Confidence: high.
- Core style guide hints (pyproject `banned-api`): use `probatio.EnsureList()`, `probatio.Port()`,
  `probatio.AtLeastOne`, `probatio.AtMostOne` instead of the `cv.` equivalents.

---

## 5. Context and authorization

### 5.1 `LLMContext`

```python
@dataclass(slots=True)
class LLMContext:
    platform: str            # integration handling the request ("mcp_server", "openai_conversation", ...)
    context: Context | None  # homeassistant.core.Context; .user_id is the acting user (may be None)
    language: str | None     # "*" for MCP
    assistant: str           # exposure namespace; "conversation" today
    device_id: str | None    # requesting device
    agent_id: str | None = None   # conversation agent / AI task entity
```

Source: `helpers/llm.py` lines 154–175. Confidence: high.

### 5.2 What the MCP server puts in it

`mcp_server/http.py::create_mcp_server`:

```python
llm_context = llm.LLMContext(platform=DOMAIN, context=context, language="*",
                             assistant=conversation.DOMAIN, device_id=None)
```

where `context = self.context(request)` → `HomeAssistantView.context` (in
`homeassistant/helpers/http.py`): `Context(user_id=request["hass_user"].id)` when the
request is authenticated, else `Context()`. So **`llm_context.context.user_id` is the HA user
that owns the bearer token / OAuth session** — for a claude.ai connector, the admin who logged
in during the OAuth flow. `device_id` is later `dataclasses.replace`d per request from the
`X-HA-Device-ID`-style header (`HTTP_HEADER_HA_DEVICE_ID`) or JSON-RPC `_meta["io.home-assistant/device_id"]`
(`server.py::get_api_instance`). Confidence: high.

Conversation path: `ConversationInput.as_llm_context(domain)` copies `self.context`
(the conversation request's context — the speaking user, or no user for satellites),
`language`, `device_id`, `agent_id`; `assistant="conversation"`. Confidence: high.

### 5.3 Admin checks

Framework-level (`helpers/llm.py`):

```python
async def async_get_authorized_api_instance(api: API, llm_context: LLMContext) -> APIInstance:
    if api.requires_admin and (
        not llm_context.context
        or not llm_context.context.user_id
        or not (user := await api.hass.auth.async_get_user(llm_context.context.user_id))
        or not user.is_admin
    ):
        raise Unauthorized(context=llm_context.context)
    return await api.async_get_api_instance(llm_context)
```

So yes: `await hass.auth.async_get_user(user_id)` (it is a coroutine) then `user.is_admin` is
the canonical pattern, and no user (satellite) counts as not admin. `Unauthorized` subclasses
`HomeAssistantError`. Confidence: high.

HTTP-level (`mcp_server/http.py`): `/api/mcp/<id>` → `HTTPForbidden` unless admin or
`id == "assist"`; `/api/mcp` → `HTTPForbidden` when `CONF_REQUIRE_ADMIN` and user not admin.
`CONF_REQUIRE_ADMIN` defaults on for new installs (user docs). The user docs also say "If the
Home Assistant set is exposed, an administrator account is always required" — I did not find
that in `http.py`; it is probably implemented in the config flow or via `requires_admin` on
the merged API. Confidence: medium.

Inside tools, still pass `context=llm_context.context` to `hass.services.async_call(...)`
(all core tools do) so logbook attribution and entity-permission checks use the real user, and
re-check admin yourself for anything an `assist`-level path might reach (the ha-openwrt review
flagged a custom API that forgot `requires_admin`, exposing data to non-admin contexts).
`ha-llm-admin-tools` re-checks "active administrator" on every call in `tools/base.py`.

---

## 6. Prior art

### 6.1 Core's own admin tool set (HA 2026.11+, `homeassistant` API, admin-only)

Found by listing `homeassistant/components/*/llm.py` on `dev` (27 platforms). Admin-API
tools (names verified in source unless marked):

| Platform | Tools |
|---|---|
| `homeassistant` | `homeassistant__render_template`, `homeassistant__search_actions`, `homeassistant__call_action` (any action, templated target/data, `cv.SERVICE_SCHEMA`, returns response) |
| `config` (2,448 lines) | `config__get_config_entries`, `config__reload_config_entry`, `config__search_integrations`, `config__get_flows_in_progress`, `config__start_flow`, `config__configure_flow` (drives config/options/reconfigure/subentry flows via `components/llm/flow.py`), `config__get_core_config`, `config__update_core_config`, `config__get_entity_settings`, `config__update_entity_settings`, `config__remove_entity`, `config__get_entity_details`, floor/label/area `get_*_settings`/`update_*_settings`/`create_*`/`delete_*`, `config__get_device_settings`, `config__update_device_settings` |
| `automation` / `script` / `scene` | `*__list_*` (paged, 50) and `*__get_config` (read-only; **no write**) |
| `blueprint` | `blueprint__list_blueprints`, `blueprint__get_blueprint` |
| `trace` | `trace__list_traces`, `trace__get_trace` (short ids `automation:3f2a`) |
| `system_log` | `system_log__get_entries`, `system_log__get_logs` (file log, secret masking) |
| `hassio` | `hassio__get_apps`, `hassio__get_logs` |
| `history` | `history__get_history` (long-term statistics as CSV), `history__search_statistics` |
| `repairs` | `repairs__get_issues`, `repairs__start_fix_flow`, `repairs__configure_fix_flow` |
| `search` | `search__search` |
| `system_health` | `system_health__get_system_info` |
| `energy` | get/update energy preferences (names from user docs; file exists, not read) |
| `llm` | `llm__GetDateTime` (both APIs) |

Assist-API (`assist`) platforms: `intent`, `light`, `climate`, `fan`, `humidifier`,
`media_player`, `vacuum`, `lawn_mower`, `todo`, `calendar`, `assist_satellite`, `intent_script`,
`script` (one `ScriptTool` per exposed script), `homeassistant` (`GetLiveContext`). The
Assist API "cannot perform administrative tasks" (docs). Confidence: high.

### 6.2 Third-party integrations registering LLM APIs / tools

| Project | Mechanism | Admin/config tools? | Notes |
|---|---|---|---|
| **SoulSolistice/ha-llm-admin-tools** (<https://community.home-assistant.io/t/llm-admin-tools/1032077>) | Own API in `custom_components/llm_admin_tools/llm_api.py`, served at `/api/mcp/llm_admin_tools`; admin re-checked per call | **Yes**: `write_definition` (automations/scripts/scenes), `write_dashboard`, `write_helper`, `write_registry_item`, `update_entity`/`update_device`, `manage_config_entry`, `write_yaml_file`, `replace_references`, `call_service`; reads incl. `get_full_log`, `get_automation_trace`; `dry_run`, per-subject allowlists, reason required, rate limits | Requires HA 2026.10+; tests on pytest-homeassistant-custom-component. Closest prior art to this project. (Repo page summary — confidence medium.) |
| **headtr1ck/homeslice** (issue #68) | Own API + `llm.py` platform contributing to `homeassistant` API in 0.3.0 | Saves YAML "house" models (`homeslice__save_house`, admin-gated) | Good migration write-up for 2026.8–2026.11 changes |
| **Shulyaka/powerllm** | Own framework (`PowerLLMTool`, `@llm_tool`) + HTTP API; HA 2026.11+ | Python exec, script-writing tool, memory, web search; "Require administrator" option | No automation/dashboard editors |
| **FaserF/ha-openwrt** PR #321 | `_OpenWrtAPI(hass=hass, id=DOMAIN, name="OpenWrt")` via `async_register_api` in `async_setup_entry` | Read-only router health | Review notes: set `requires_admin=True`; ref-count unregister across entries |
| **foogar/ha-opencode-tools** | `llm.py` platform on `LLM_API_ASSIST`, HA 2026.8+ | `ha_dev_tools__find_entity_references`, `find_dangling_references` (read) | stdlib only; AST contract test for llm.py |
| **Kovirum/ha-llm-bridge** | Bridges registry to services; HA 2026.12+ | none of its own | shows `llm.async_get_apis` consumption |
| **jrigling/esphome-mcp-integration** (issue #8), **allenporter/home-assistant-supernote-cloud** (#92), **Riscue/ha-ai-memory** (PR #10), **mintert91/MailMCP** (#3), **acon96/home-llm** | various | — | All document the `llm.py`-platform import trap or ToolResult migration |
| **homeassistant-ai/ha-mcp** (<https://homeassistant-ai.github.io/ha-mcp/tools>) | **Standalone external MCP server** (Python, 87 tools) talking to HA over REST/WS, optional companion `ha_mcp_tools` component | `ha_config_set_automation`, `ha_config_remove_automation`, `ha_config_set_dashboard`, `ha_manage_blueprints`, `ha_manage_backup`, file read/write, registries, HACS, add-ons | Not an LLM-API integration, but the richest tool catalogue to borrow designs from |

Confidence: medium (GitHub page summaries; repos not cloned).

### 6.3 Gaps a custom integration should fill (relative to core 2026.12)

Core has **no write tools** for: automation/script/scene **configuration**, Lovelace
dashboards/resources, backups, logbook reads, YAML file editing, HA restart/`check_config`,
blueprint import, helper creation outside config flows. Core *does* already cover registries,
config entries/flows, traces, logs, history/statistics, repairs, call_action, templates — the
custom integration should not duplicate these (merged-API tool-name collisions are namespaced,
but duplicate capability wastes tokens). Confidence: high (from source listing).

---

## 7. Testing

### 7.1 Harness

- Use **`pytest-homeassistant`** (PyPI, published from `home-assistant/core`; current
  2026.12.3, 2026-12-19; Python ≥ 3.14.2). Core tests import
  `from pytest_homeassistant.common import MockConfigEntry, MockUser, mock_integration, setup_test_component_platform`
  and `from pytest_homeassistant.typing import ClientSessionGenerator`. It replaces
  `pytest-homeassistant-custom-component`, whose README now says it is broken; do not install
  both. Pin the release matching your HA target. Custom integrations are enabled by default
  (no `enable_custom_integrations` wrapper needed).
- `pyproject.toml`: `[tool.pytest.ini_options] asyncio_mode = "auto"`,
  `asyncio_default_fixture_loop_scope = "function"`, `addopts = "-p no:respx"`,
  `pythonpath = ["."]`, `testpaths = ["tests"]`.
- Fixtures seen in core LLM/MCP tests: `hass`, `hass_client`, `hass_client_no_auth`,
  `hass_ws_client`, `hass_admin_user`, `hass_read_only_user`, `hass_supervisor_access_token`,
  `hass_config`, `snapshot` (syrupy).

Sources: <https://pypi.org/project/pytest-homeassistant/>, core tests. Confidence: high for
names observed in core tests; medium for the exact pyproject recommendations (PyPI summary).

### 7.2 Unit-testing a tool (pattern from `tests/helpers/test_llm.py`)

```python
@pytest.fixture(autouse=True)
async def setup_llm(hass):                       # needed if your API pulls core tools
    assert await async_setup_component(hass, "llm", {})

@pytest.fixture
def llm_context() -> llm.LLMContext:
    return llm.LLMContext(platform="", context=None, language=None,
                          assistant="conversation", device_id=None)

async def test_tool(hass, llm_context):
    api = llm.StaticAPI(hass=hass, id="test-api", name="Test", api_prompt="p", tools=[MyTool()])
    instance = await llm.async_get_api(hass, [api], llm_context)      # unregistered API objects allowed
    result = await instance.async_call_tool(llm.ToolInput(tool_name="mydomain__my_tool", tool_args={}))
    assert result.data == {...}
```

- Call `tool.async_call(hass, llm.ToolInput(...), llm_context)` directly for pure unit tests.
- Admin enforcement: `admin_api = MyAPI(hass=hass, id="a", name="A", requires_admin=True)`;
  with `llm.LLMContext(..., context=Context(user_id=hass_read_only_user.id))` expect
  `pytest.raises(Unauthorized)` from `llm.async_get_api`; with `hass_admin_user.id` it succeeds
  (`test_get_api_requires_admin`).
- Config-entry lifecycle: `MockConfigEntry(domain=DOMAIN, data=...).add_to_hass(hass)`;
  `await hass.config_entries.async_setup(entry.entry_id)`; assert your API is in
  `llm.async_get_apis(hass)`; `await hass.config_entries.async_unload(entry.entry_id)`; assert
  it is gone.

### 7.3 End-to-end through MCP (pattern from `tests/components/mcp_server/`)

`conftest.py` builds a `MockConfigEntry(domain="mcp_server", data={CONF_ALL_LLM_APIS, CONF_LLM_HASS_API: [...], CONF_REQUIRE_ADMIN, CONF_READ_ONLY}, minor_version=4)`,
registers a `MockLLMAPI` via `llm.async_register_api`, then `test_http.py` opens
`mcp.client.streamable_http.streamable_http_client` against `hass_client().make_url("/api/mcp")`
with a bearer token (`hass_supervisor_access_token`) and calls `session.list_tools()` /
`session.call_tool(name=..., arguments=...)`. It asserts `tool.input_schema["properties"]`,
`tool.title`, `tool.annotations`, and `result.is_error`. Reuse this to prove the OAuth-free
path works; the OAuth flow itself is HA core's and needs no project tests. Confidence: high.

---

## 8. Internal APIs for the operations we need (canonical helpers, `dev` branch)

All registries are obtained with `module.async_get(hass)` (`@callback`, singleton). Methods
below are `@callback` sync unless marked `async`. Line numbers are from `dev` on 2026-12-21.

### 8.1 Registries

| Area | Module | Calls |
|---|---|---|
| Entities | `homeassistant.helpers.entity_registry as er` | `er.async_get(hass)`; `reg.async_get(entity_id_or_uuid)`; `reg.async_get_entity_id(domain, platform, unique_id)`; `reg.async_update_entity(entity_id, *, name=, icon=, area_id=, labels=, disabled_by=, hidden_by=, new_entity_id=, aliases=, categories=, device_class=, ...)` (l.2297); `reg.async_update_entity_options(entity_id, domain, options)` (l.2400); `reg.async_remove(entity_id)` (l.1852); module fns `er.async_entries_for_device/area/label/config_entry`, `er.async_get_effective_area_id(hass, entry)`, `er.async_get_entity_aliases(hass, entry)` |
| Devices | `homeassistant.helpers.device_registry as dr` | `dr.async_get(hass)`; `reg.async_get(device_id)`; `reg.async_update_device(device_id, *, name_by_user=, area_id=, labels=, disabled_by=, ...)` (l.4035) and `reg.async_update_child_device(...)` for `dr.ChildDeviceEntry`; `reg.async_remove_device(device_id)` (l.4487); `dr.async_entries_for_area`, `dr.async_get_effective_area_id(hass, device)` |
| Areas | `homeassistant.helpers.area_registry as ar` | `reg.async_get_area(area_id)`, `async_get_area_by_name(name)`, `async_get_or_create(name)`, `async_create(name, *, aliases=, floor_id=, icon=, labels=, picture=, ...)` (l.285), `async_update(area_id, *, aliases=, floor_id=, humidity_entity_id=, icon=, labels=, name=, occupancy_entity_id=, picture=, temperature_entity_id=)` (l.357), `async_delete(area_id)` (l.338) |
| Floors | `homeassistant.helpers.floor_registry as fr` | `async_get_floor`, `async_get_floor_by_name`, `async_list_floors`, `async_create(name, *, aliases=, icon=, level=)` (l.198), `async_update(floor_id, *, ...)` (l.247), `async_delete(floor_id)` (l.233) |
| Labels | `homeassistant.helpers.label_registry as lr` | `async_get_label`, `async_get_label_by_name`, `async_list_labels`, `async_create(name, *, color=, icon=, description=)` (l.136), `async_update(label_id, *, ...)` (l.183), `async_delete(label_id)` (l.169) |
| Categories | `homeassistant.helpers.category_registry as cr` | `reg.async_get_category(scope=, category_id=)` (used by automation list tool) |

Core already wraps all of these in `config/llm.py`; reuse that file as the reference
implementation (short ids, disabled-parent checks, error wording). Confidence: high.

### 8.2 Config entries

`hass.config_entries` (`homeassistant/config_entries.py`): `async_entries(domain=None, include_ignore=False, include_disabled=False)` (l.2432),
`async_get_entry(entry_id)` (l.2397), `async_loaded_entries(domain)` (l.2455),
`await async_reload(entry_id) -> bool` (l.2781; raises `OperationNotAllowed` in bad states),
`await async_unload(entry_id)` (l.2754), `await async_setup(entry_id)` (l.2695),
`await async_remove(entry_id) -> dict` (l.2486), `async_update_entry(entry, *, data=, options=, title=, unique_id=, pref_disable_new_entities=, pref_disable_polling=, version=, minor_version=) -> bool` (l.2860),
`async_set_disabled_by(entry_id, disabled_by)`. Flows: `hass.config_entries.flow/options/subentries.async_init / async_configure / async_progress / async_abort`
— see `config/llm.py::StartFlowTool/ConfigureFlowTool` and the shared helpers in
`homeassistant/components/llm/flow.py` (`async_configure_step`, `format_result`).
Confidence: high.

### 8.3 Service (action) calls

`await hass.services.async_call(domain, service, data, *, blocking=True, context=llm_context.context, return_response=...)`;
check `hass.services.has_service(domain, service)` and
`hass.services.supports_response(domain, service) is not SupportsResponse.NONE`; for
script-style dicts with `target`/`data` use `cv.SERVICE_SCHEMA(args)` then
`homeassistant.helpers.service.async_prepare_call_from_config(hass, config)` (templates allowed).
Reference: `homeassistant/llm.py::CallActionTool`. Descriptions:
`homeassistant.helpers.service.async_get_all_descriptions(hass)` /
`async_get_cached_service_description(hass, domain, service)`. Confidence: high.

### 8.4 Automations and scripts configuration (the editor's own write path)

`homeassistant/components/config/view.py`:

- `BaseEditConfigView(component, config_type, path, key_schema, *, post_write_hook=, data_schema=|data_validator=)`
  with `EditIdBasedConfigView` (list of dicts keyed by `id`, used for automations) and
  `EditKeyBasedConfigView` (dict keyed by slug, used for scripts). Internals worth reusing
  rather than re-inventing: `read_config(hass)` → executor `_read(path)` = `load_yaml(path)`;
  writes via executor `_write(path, data)` = `homeassistant.util.yaml.dump(data)` +
  `homeassistant.util.file.write_utf8_file_atomic(path, contents)`; a per-view
  `asyncio.Lock` (`mutation_lock`) around read-modify-write. These are module-private but
  trivial to copy.
- Automations (`config/automation.py`): path `hass.config.path(AUTOMATION_CONFIG_PATH)` with
  `homeassistant.config.AUTOMATION_CONFIG_PATH = "automations.yaml"`; key schema `cv.string`;
  validator `await homeassistant.components.automation.config.async_validate_config_item(hass, config_key, config) -> AutomationConfig | None`
  (raises `homeassistant.helpers.validation_errors.ValidationErrors` with located errors;
  `validation_errors_as_dicts(err)` serialises them). `_write_value` orders keys
  `alias, description, triggers/trigger, conditions/condition, actions/action` and assigns a
  `uuid.uuid4().hex` id to entries missing one. Post-write hook:
  `await hass.services.async_call("automation", AutomationService.RELOAD, {CONF_ID: config_key})`
  (reloads just that automation); on delete it removes the registry entry via
  `er.async_get(hass).async_get_entity_id("automation", "automation", config_key)` → `async_remove`.
- Scripts (`config/script.py`): `SCRIPT_CONFIG_PATH = "scripts.yaml"`, key schema `cv.slug`,
  validator `homeassistant.components.script.config.async_validate_config_item`, reload via
  `hass.services.async_call("script", ScriptService.RELOAD)`; same registry cleanup on delete.
- Scenes: `SCENE_CONFIG_PATH = "scenes.yaml"` (editor in `config/scene.py`, not read; same
  `EditIdBasedConfigView` pattern — confidence medium).
- Reading current raw config without files: automation/script entities expose `raw_config`
  and `raw_blueprint_inputs` via `hass.data[DATA_COMPONENT].get_entity(entity_id)`
  (automation) / `hass.data[DOMAIN]` `EntityComponent` (script) — exactly what core
  `GetConfigTool`s do.

Confidence: high.

### 8.5 Lovelace dashboards

`homeassistant/components/lovelace/`:

- `hass.data[LOVELACE_DATA]` (`LovelaceData` dataclass: `resource_mode`, `dashboards: dict[str | None, LovelaceConfig]`,
  `resources`, `yaml_dashboards`). Key `None` is the default dashboard; other keys are `url_path`.
- `LovelaceConfig` ABC: `await async_load(force) -> dict`, `await async_save(config)`,
  `await async_delete()`, `async_get_info()`, `.mode` (`"storage"`/`"yaml"`).
  `LovelaceStorage.async_save` raises `HomeAssistantError` in recovery mode and persists via
  `Store` (key `lovelace` or `lovelace.<id>`); `LovelaceYAML` is read-only. The websocket
  `lovelace/config/save` handler is literally `await config.async_save(msg["config"])`.
- Creating/deleting dashboards: `dashboard.DashboardsCollection(hass)` (a
  `collection.DictStorageCollection`, store key `lovelace_dashboards`) with
  `await async_create_item(data)`, `await async_update_item(item_id, updates)`,
  `await async_delete_item(item_id)`; create fields `STORAGE_DASHBOARD_CREATE_FIELDS`
  (`url_path` must contain a hyphen unless `allow_single_word`, `title`, `icon`,
  `show_in_sidebar`, `require_admin`, `mode="storage"`). **The collection instance is a local
  in `lovelace.async_setup` and is not stored on `hass.data`**, so a tool must either call the
  websocket command internally or instantiate a second `DashboardsCollection(hass)` and
  `async_load()` it (listeners on the original will not fire — the panel/`dashboards` dict is
  updated by `storage_dashboard_changed` only for the original collection). Safest: drive the
  existing `lovelace/dashboards/create` websocket handler or accept that a new dashboard needs
  a restart to register its panel. Confidence: high on structure; medium on the best
  workaround.
- Resources: `hass.data[LOVELACE_DATA].resources` (`ResourceStorageCollection` with the same
  `async_create_item`/`async_update_item`/`async_delete_item`).

### 8.6 Backups

`homeassistant.components.backup`: `async_get_manager(hass) -> BackupManager` (raises
`HomeAssistantError` if not loaded). `BackupManager` (`backup/manager.py`):
`await async_create_automatic_backup() -> NewBackup` (l.1130; uses configured agents/settings,
`with_automatic_settings=True`), `await async_create_backup(*, agent_ids, include_addons, include_all_addons, include_database, include_folders, include_homeassistant, name, password, extra_metadata=None, with_automatic_settings=False) -> NewBackup`
(l.1098; awaits completion), `await async_initiate_backup(...)` (l.1145; returns before
finish; raises `BackupManagerError("Backup manager busy")` if not idle),
`await async_get_backups()`, `await async_get_backup(backup_id)`,
`await async_delete_backup(backup_id, ...)`, `await async_restore_backup(...)`, `.state`
(`BackupManagerState`), `async_subscribe_events(...)`. The "local" agent id is
`backup.local`. Confidence: high (signatures read).

### 8.7 Repairs / issues

`homeassistant.helpers.issue_registry as ir`: `ir.async_get(hass).issues` (dict of
`IssueEntry` with `.active`, `.severity`, `.is_fixable`, `.dismissed_version`,
`.translation_key`, `.translation_placeholders`, `.learn_more_url`), `registry.async_is_hidden(issue)`,
`registry.async_ignore(domain, issue_id, ignore)`, module-level `ir.async_create_issue(hass, domain, issue_id, *, is_fixable, severity, translation_key, ...)`,
`ir.async_delete_issue(hass, domain, issue_id)`. Translated title/description:
`await homeassistant.helpers.translation.async_get_translations(hass, language, "issues", {domains})`
+ `llm.substitute_translation_placeholders`. Fix flows: `hass.data[DATA_REPAIRS].flow_manager`
(`RepairsFlowManager`). Reference: `repairs/llm.py`. Confidence: high.

### 8.8 System log

`homeassistant.components.system_log`: `handler: LogErrorHandler = hass.data["system_log"]`;
`handler.records.to_list()` → list of dicts (`name`, `message` list, `level`, `source`,
`timestamp`, `first_occurred`, `count`, `exception`); in-memory, WARNING+ only, deduped
(`DedupStore`, 50 by default). File log path via `hass.data[KEY_DATA_LOGGING]`; secret masking
regexes in `system_log/llm.py::_mask_secrets`. Confidence: high.

### 8.9 Traces

`homeassistant.components.trace.util`: `await async_restore_traces(hass)` (load stored traces
first), `await async_get_trace(hass, key, run_id) -> dict`, `await async_list_traces(hass, wanted_domain, wanted_key) -> list[dict]`,
`await async_list_contexts(hass, key)`. Raw buckets: `hass.data[DATA_TRACE][f"{domain}.{unique_id}"].all_traces()`
→ `BaseTrace.as_short_dict()` / `.as_extended_dict()`. Traces are keyed by the automation's
**unique id** (its `id:` in YAML), so resolve `er.async_get(hass).async_get(entity_id).unique_id`.
Confidence: high.

### 8.10 History / statistics

- States: `homeassistant.components.recorder.history.get_significant_states(hass, start_time, end_time=None, entity_ids=None, filters=None, include_start_time_state=True, significant_changes_only=True, minimal_response=False, no_attributes=False, compressed_state_format=False) -> dict[str, list[State | dict]]`
  — blocking; run with `await get_instance(hass).async_add_executor_job(...)`.
- Long-term statistics: `homeassistant.components.recorder.statistics.statistics_during_period(hass, start, end, statistic_ids, period, units, types)`,
  `statistics.get_metadata(hass, statistic_ids=set(...))`, `statistics.get_display_unit(...)`;
  `get_instance(hass).keep_days`. Reference: `history/llm.py`. Confidence: high.

### 8.11 Logbook

No public helper; the canonical in-process pattern (`logbook/websocket_api.py::ws_get_events`):
`event_types = logbook.helpers.async_determine_event_types(hass, entity_ids, device_ids)`;
`processor = logbook.processor.EventProcessor(hass, event_types, entity_ids=None, device_ids=None, context_id=None, timestamp=True, include_entity_name=False)`;
`events = await get_instance(hass).async_add_executor_job(processor.get_events, start_utc, end_utc)`.
Filter requested entity ids with `logbook.helpers.async_filter_entities(hass, entity_ids)`.
Requires the `logbook` integration to be loaded (`hass.data["logbook"]` is a `LogbookConfig`).
Confidence: high.

### 8.12 Misc

- Core config: `homeassistant.components.config.core.async_update_config(hass, data)` with
  `UPDATE_CONFIG_SCHEMA`.
- Exposure check for Assist-scoped tools:
  `homeassistant.components.homeassistant.exposed_entities.async_should_expose(hass, assistant, entity_id)`.
- Templates: `homeassistant.helpers.template.Template(text, hass)`;
  `await tpl.async_render_will_timeout(timeout, strict=True)` before rendering.
- YAML: `homeassistant.util.yaml.load_yaml/dump`, `homeassistant.util.file.write_utf8_file_atomic`.
- Short ids for tokens: `llm.format_short_ids(pairs)`, `llm.SHORT_ID_MIN_LENGTH = 4`.
- Name ranking for search tools: `llm.rank_name_match(query, names, aliases, other)`.

---

## Appendix A — Minimal compliant skeleton (2026.12)

```python
# custom_components/ha_mcp/llm_api.py   (NOT llm.py unless it defines async_get_tools)
import probatio as vol
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm
from .const import DOMAIN

class ListAutomationsConfigTool(llm.Tool):
    name = f"{DOMAIN}__write_automation"
    title = "Write automation"
    description = "Create or replace an automation in automations.yaml by id and reload it."
    integration = DOMAIN
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=True, open_world=False)
    parameters = vol.Schema({
        vol.Required("id", description="Automation id (stable key in automations.yaml)."): str,
        vol.Required("config", description="Automation config object (alias, triggers, conditions, actions)."): dict,
    })

    async def async_call(self, hass, tool_input, llm_context) -> llm.ToolResult:
        args = self.parameters(tool_input.tool_args)           # validate yourself
        ...                                                    # executor YAML read/modify/write + reload
        return llm.ToolResult(data={"id": args["id"], "entity_id": ...})

class HaMcpAPI(llm.API):
    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass=hass, id=DOMAIN, name="HA MCP admin tools", requires_admin=True)

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        return llm.APIInstance(api=self, api_prompt=PROMPT, llm_context=llm_context,
                               tools=TOOLS, custom_serializer=llm.selector_serializer)

# __init__.py
async def async_setup_entry(hass, entry):
    entry.async_on_unload(llm.async_register_api(hass, HaMcpAPI(hass)))
    return True
```

Served automatically at `POST /api/mcp/ha_mcp` (admin token/OAuth user required) and inside
`/api/mcp` when "Expose all AI tools" is on.
