# Prior-art evaluation: SoulSolistice/ha-llm-admin-tools (and ha-mcp's `ha_mcp_tools`)

Date: 2026-12-21. Method: `git clone` of https://github.com/SoulSolistice/ha-llm-admin-tools
into `<scratch>\prior_art\ha-llm-admin-tools`
(HEAD = tip of `main` as of 2026-12-21, tagged 0.8.5 on 2026-12-20 plus 11 later commits).
Code was read, never executed. GitHub metadata via the public REST API (no `gh` installed).
Paths below are relative to the clone root unless absolute.

Decision context: we need admin/config tools served by HA's built-in MCP Server (an `llm.API`
registered with `llm.async_register_api`, HA 2026.12.2) for the gaps core does not cover:
automations/scripts CRUD, dashboards (Lovelace storage) read/write, backups, check_config +
restart, raw state history/logbook, arbitrary entity state reads.

---

## 0. Recommendation (summary)

**Adopt it as-is (pinned to a release tag) and build a small companion `llm.API` of our own
for what it does not cover. Do not fork yet; keep a fork trigger.**

Why adopt: it already does, with better engineering than a fresh build would reach quickly,
most of what we want: automations/scripts/scenes CRUD using core's own `async_validate_config_item`,
atomic writes, per-id reload; dashboards through core's own Lovelace websocket handlers; raw
state history straight from the recorder; unrestricted entity reads; YAML file edits with a
`check_config` before/after diff and automatic rollback; `dry_run` on every write; audit journal;
rate limits; 657 tests at a 100 % branch-coverage gate; strict mypy; hassfest/HACS CI; already
patched for 2026.12.

Why not fork (yet): the project is 7 weeks old with a bus factor of one and zero community
(0 stars, 0 forks, 0 issues ever), and is moving fast (16 releases in 7 weeks). Forking now
means carrying a 14k-LOC, heavily opinionated privacy/policy layer and losing upstream fixes.
Pin a tag, run its test suite against our HA version on upgrade, and fork only if upstream goes
quiet or the policy layer gets in our way.

What still needs our own code (companion API): **backups** (not covered at all), a **standalone
`check_config` tool** (it only runs check_config internally inside `write_yaml_file`), a
**restart tool** (only reachable by allow-listing `homeassistant.restart` for `call_service`;
no check-config gate), and **general logbook entries** (it exposes only Action-history calls).

---

## 1. Vitals

| Item | Value | Evidence |
| --- | --- | --- |
| License | Apache-2.0 | `LICENSE`; GitHub API `license.spdx_id = Apache-2.0` |
| First commit | 2026-11-03 ("Initial commit") | `git log --reverse` |
| Last commit | 2026-12-21 | `git log -1` |
| Commit count | 63 | `git rev-list --count HEAD` |
| Contributors | 1 (one email, two name spellings "SoulSolistice"/"SoulSolstice") | `git shortlog -sne` |
| Tags / releases | 16 tags, 0.1.0 (2026-11) to 0.8.5 (2026-12-20) | `git tag`; GitHub releases API |
| Stars / forks / watchers | 0 / 0 / 0 | GitHub API 2026-12-21 |
| Issues / PRs | 0 open, 0 closed, 0 PRs ever | GitHub issues API (`state=all` returns empty) |
| HACS | `hacs.json` present (`"homeassistant": "2026.10.0"`); **not** in the HACS default list (grep of `hacs/default/master/integration` = 0 hits). Install as HACS custom repo or 2026.11 Marketplace "Add from link". | `hacs.json`; `README.md:52-72` |
| Declared min HA | 2026.10 | `hacs.json`; `README.md:52` |
| Python | 3.14 (mypy/ruff target, CI) | `pyproject.toml`; `.github/workflows/validate.yaml:48` |
| Runtime deps | none (`"requirements": []`) | `custom_components/llm_admin_tools/manifest.json` |
| Test deps | `pytest-homeassistant-custom-component==0.13.375` (the 2026.10 pin), `habluetooth==7.1.2`, pytest-cov, mypy 2.4.1, ruff 0.17.3, pre-commit | `requirements_test.txt` |
| Size | 14,250 LOC integration Python; 17,450 LOC tests; 191 tracked files | `wc -l` over `git ls-files` |
| Manifest | `integration_type: service`, `config_flow: true`, `single_config_entry: true`, `iot_class: calculated`, `after_dependencies` on automation/config/energy/frontend/hassio/http/lovelace/recorder/scene/script/system_log/websocket_api | `manifest.json` |
| Extras in repo | A Claude Code plugin (`plugin/`, Node MCP proxy + hooks + skills) and `.claude-plugin/marketplace.json`; a custom sidebar panel (`custom_components/llm_admin_tools/panel/llm-admin-tools-panel.js`) | file tree |

Community thread (https://community.home-assistant.io/t/llm-admin-tools/1032077): posted
2026-11-03 by "Soulstyle (Tom)", 1 like, no replies as of fetch.

---

## 2. Architecture

### 2.1 Registration

- Own `llm.API` subclass `LlmAdminToolsAPI`, registered with `llm.async_register_api(hass, LlmAdminToolsAPI(hass=hass, id=DOMAIN, name=LLM_API_NAME, runtime=runtime))` from `async_setup_entry`; unregistered on unload. `id = "llm_admin_tools"`, so the MCP endpoint is `/api/mcp/llm_admin_tools` (`README.md:82`).
  Evidence: `custom_components/llm_admin_tools/llm_api.py:59-111`, `__init__.py:75`.
- `requires_admin: bool = True` on the API (core enforces from 2026.11); `async_get_api_instance` additionally returns an empty tool list for non-admins, and **every tool call re-checks** admin via `hass.auth.async_get_user(...).is_admin` (`policy/access.py`, called in `tools/base.py:131`). Requests with no user (voice pipeline) are refused.
- No `llm.py` platform; no entities/services/devices; single config entry; options flow + custom panel for settings.
- Tools are built once per runtime (`tools/__init__.py:build_tools`): read tools are offered when enabled in exposure settings; write tools only when the owner enables one of their "subjects" (`tools/catalog.py`).
- "Passthrough": optionally re-serves tools of *other* registered LLM APIs under its own guard (redaction, audit, admin check) with name-collision handling (`tools/passthrough.py`).

### 2.2 Tool list (38 names) with annotations

All tools derive from `GuardedTool(llm.Tool)` with `integration = DOMAIN` (`tools/base.py:40`).
Read tools: `llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)` (`tools/base.py:28`).
Write tools: `ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False)` (`tools/write_base.py:31`).

Read (always offered unless the owner disables): `get_capabilities`, `get_system_info`, `get_health_report`,
`list_repairs`, `list_entities`, `get_entity`, `get_entity_history`, `get_extended_history`, `list_devices`,
`list_areas`, `list_registry_items`, `list_integrations`, `list_definitions`, `get_definition`,
`get_automation_trace`, `get_action_history`, `find_references`, `list_helpers`, `list_dashboards`,
`get_dashboard`, `get_system_log`, `summarize_log`, `get_full_log`, `renew_connection`.
One-liners: `README.md:813-836`.

Write (gated per subject): `call_service`, `write_definition` (automation/script/scene create/update/patch/delete),
`update_entity`, `recreate_entity_ids`, `replace_references`, `update_device`, `write_registry_item`
(area/floor/label/category), `write_helper`, `write_computed_helper`, `write_dashboard`,
`manage_config_entry`, `write_yaml_file`; plus write-gated reads `find_services`, `read_yaml_file`.
One-liners: `README.md:845-855`; class list `tools/catalog.py`.

### 2.3 Coverage of OUR gap items

| Gap item | Covered? | How / evidence |
| --- | --- | --- |
| Create/update/delete automations | **Yes** | `write_definition` kind=automation; `tools/write_definitions.py`, `actions/definitions.py` |
| Create/update/delete scripts | **Yes** (+ scenes) | same tool, kind=script/scene |
| Dashboards (Lovelace storage) read | **Yes** | `list_dashboards`, `get_dashboard` via `lovelace/dashboards/list`, `lovelace/config` ws commands (`tools/dashboards.py`, `core_commands.py:65-71`) |
| Dashboards write | **Yes** | `write_dashboard`: save_config / patch_config / delete_config / create / update / delete; also panel settings via `frontend/set_system_data` (`tools/write_dashboards.py`). YAML-mode dashboards and `lovelace/resources` are refused by design. |
| Backups | **No** | No tool; no `backup/*` or `hassio/*` command in `ALLOWED_COMMANDS`; `backups/` is in `NEVER_YAML_FOLDERS` (`policy/yaml_paths.py:33-45`) |
| check_config | **Partial (internal only)** | `async_check_ha_config_file` is run before and after every `write_yaml_file` and the write is rolled back if new problems appear (`actions/yaml_files.py:225-277`). No standalone check_config tool. |
| Restart | **Indirect only** | Not a tool. `homeassistant.stop` is in `NEVER_SERVICES` but `homeassistant.restart` is not; `homeassistant` is a "named services only" domain, so the owner must allow-list `homeassistant.restart` explicitly and then `call_service` can call it (`policy/writes.py:32-62`). `write_yaml_file` results report `restart_needed` domains (`actions/yaml_files.py:286-296`). |
| Raw state history | **Yes** | `get_entity_history` (<=10 entities, <=7 d, buckets busy sensors to ~100 points) and `get_extended_history` (exact states, up to 10,000 points, requires `reason`); reads `recorder.history.get_significant_states`/statistics in the recorder executor (`queries/history.py:8-19,65,83`, `policy/limits.py:17-34,54-57`) |
| Logbook | **Partial** | `get_action_history` wraps `logbook/get_action_calls` (2026.11+) for service calls; no general logbook-entries tool (`queries/action_history.py:14`, `core_commands.py:72`) |
| Arbitrary entity state reads | **Yes** | `list_entities`/`get_entity`: "By default, everything is readable except what is always withheld" (`README.md:88`); exclusions are owner opt-in (`policy/settings.py:59-72`). Credentials/location/personal values are redacted (`policy/redaction.py`, `credential_states.py`, `location_states.py`). |

Beyond our list it also covers: helpers (incl. computed helpers via their config flows), registries,
config-entry enable/disable/reload/delete, traces, system log (+ Supervisor log on 2026.12), repairs,
health report, cross-reference search/replace, recreate-entity-IDs, YAML package/blueprint editing.

### 2.4 How it writes automations.yaml / scripts.yaml / scenes.yaml

`custom_components/llm_admin_tools/actions/definitions.py`:
- Reads the file in an executor with core's `load_yaml` (`_read_file`, lines 77-89); refuses to edit a file that holds `!include`/`!secret` tags because `load_yaml` would inline them (line 87-88).
- Validates with core: `homeassistant.components.automation.config.async_validate_config_item` and `script.config.async_validate_config_item`; scenes with `scene.PLATFORM_SCHEMA` (lines 13-18, 132-139). Validation happens in `async_plan` *before* the write, so `dry_run` gets the real answer (`tools/write_definitions.py:151-152`).
- Writes atomically with `homeassistant.util.file.write_utf8_file_atomic(path, dump(content))` (line 92-94), under a shared `asyncio.Lock` with the YAML-file editor (`__init__.py:62`), in an executor (line 147-150).
- Preserves UI key order (`id`, `alias`, `description`, `triggers`, `conditions`, `actions`) so the file stays human-readable (lines 38-48, 97-103).
- Reload: `automation.reload` with `{"id": key}` (per-id); `script.reload`/`scene.reload` whole-domain (lines 162-170). On delete it also removes the entity-registry entry (lines 196-209). Paths come from core constants `AUTOMATION_CONFIG_PATH` etc.
- It does **not** reuse core's `EditIdBasedConfigView` HTTP views; it re-implements their logic (docstring lines 1-5). It also refuses blueprints and (by default) templates in definitions (`policy/definition_guard.py`).

### 2.5 How it writes dashboards

`custom_components/llm_admin_tools/tools/write_dashboards.py` + `core_commands.py`:
- It does not touch `LovelaceStorage`/`DashboardsCollection` directly. It constructs a synthetic websocket `ActiveConnection` for the calling admin user and dispatches core's own websocket commands (`lovelace/config/save`, `lovelace/config/delete`, `lovelace/dashboards/create|update|delete`, `frontend/set_system_data`), so core's schema, permission check and `LovelaceStorage.async_save` run unchanged (`core_commands.py:119-157`; allow-list at lines 44-76; docstring 1-6).
- Command schema is checked up front (`check_command`) so a `dry_run` returns the same validation result the real write would.
- `patch_config` applies JSON-path changes to the current config (`policy/patching.py`) and sends the full config back.
- Guards: no external URLs, buttons may only call allow-listed services, `custom:` cards refused unless enabled, `[[[ ]]]` always refused (`policy/definition_guard.check_dashboard`, `README.md:311-329`).

### 2.6 dry_run / allow-list / rate-limit mechanics

- `WriteTool.async_perform` (`tools/write_base.py:189-251`): require subject enabled -> require delete permission for delete ops -> refuse args containing the `**REDACTED**` marker (unless "keep withheld") -> `async_plan()` does *all* checks and returns a `WritePlan(summary, apply, before, after, affects, warnings)` -> if `dry_run`, return the plan outcome -> else journal capacity check, `plan.apply()`, journal record (with HA `Context.id` so logbook/Action history correlate).
- Every write requires `reason` (10-200 chars) (`write_base.py:35-47`).
- Allow-list layers: 15 write "subjects" (`policy/writes.py:18-34`), `allow_delete`, `allow_templates`, `allow_custom_cards`, `allowed_services` (`light`, `light.turn_on`, or `*`), protected domains/entities/areas/labels/integrations, hard `NEVER_DOMAINS` (shell_command, python_script, pyscript, command_line, mcp, mcp_server, itself) and `NEVER_SERVICES` (hassio.addon_stdin/host_reboot/host_shutdown, homeassistant.stop) (`policy/writes.py:36-62`). Allowed services also constrain what an automation/script may *do* (`README.md:293-309`).
- Rate limits: `RateLimit` sliding deque (`policy/rate.py`); 300 calls/min total (audit) and 60 writes/min (journal) (`policy/limits.py:46-50`); result size cap 200,000 chars (`limits.py:36`).
- Audit (recent calls) and journal (changes) persist in HA `Store` (`audit.py:9,45`, `journal.py:7,29`).

### 2.7 Event-loop hygiene

No blocking I/O on the loop found. All file reads/writes/walks go through `hass.async_add_executor_job`
(`actions/definitions.py:144,150`; `actions/yaml_files.py:209-223,282-284`; `queries/full_log.py:88-97`);
redaction + JSON sizing of results runs in an executor (`tools/base.py:141`); history reads run in the
recorder's executor (`queries/history.py:11`). The `open(...)`/`os.walk` hits from grep are all inside
executor-run helper functions.

---

## 3. Quality

- **Tests**: 54 files, 657 `test_*` functions, 17.4k LOC (more than the source). Framework:
  `pytest-homeassistant-custom-component` (`tests/conftest.py:8-15`). They are real: e.g.
  `tests/test_write_definitions.py:84-120` creates an automation through the tool, fires the trigger,
  asserts the mocked service was called, asserts key order in `automations.yaml` on disk, updates and
  checks `before`; `tests/test_mcp_end_to_end.py` sets up the real `mcp_server` integration and speaks
  JSON-RPC over HTTP to `/api/mcp/llm_admin_tools`, asserting the tool list and `readOnlyHint`.
  An autouse fixture fails any test in which HA logs a deprecated-API report for the integration
  (`conftest.py:46-60`). CI enforces `--cov-fail-under=100` with branch coverage (`validate.yaml:53`).
- **Typing/lint**: mypy `strict = true`, py3.14 (`pyproject.toml`); ruff rule sets B,D,E,F,I,PL,RUF,SIM,UP,W;
  pre-commit with ruff, codespell, json/yaml/toml checks (`.pre-commit-config.yaml`); `quality_scale.yaml`
  filled in through Silver.
- **CI**: `validate.yaml` runs hassfest, HACS action, Node plugin tests, pre-commit, mypy, pytest on push/PR
  and nightly; `compatibility.yaml` runs weekly against the *newest* HA release. CodeQL is also enabled
  (seen in run list). Run history 2026-12-21: scheduled Validate and Compatibility failed (pytest and
  hassfest steps), then two push commits ("Pin habluetooth for the tests", "Find the Supervisor's log on
  Home Assistant 2026.12") and the latest Validate on `main` is green.
- **Dangerous code**: none found. Grep for `subprocess|os.system|eval(|exec(|aiohttp|requests|urllib|socket`
  in `custom_components/` returned nothing but the quality-scale comment "makes no web requests".
  `manifest.requirements` is empty. File writes are confined to owner-listed YAML paths, resolved with
  realpath checks and hard-excluded folders/files (`policy/yaml_paths.py`, `actions/yaml_files.py:159-186`).
  `os.remove` only deletes a listed YAML file on an explicit delete. No telemetry. The Node plugin only
  `fetch`es the user-configured HA endpoint (`plugin/server/home-assistant.mjs:81-91`).
- `SECURITY.md` has a private-disclosure process and a "not a bug" list (token scoping, templates).
- Concerns: single maintainer; prose-heavy code comments in an idiosyncratic style (readable but dense);
  very high change velocity (API surface renamed/extended weekly); tests are pinned to the 2026.10
  test harness with `HA_2026_11`/`CORE_CHECKS_ADMIN` version switches (`conftest.py:27-33`), so 2026.12
  behaviour is covered only by the weekly "newest HA" job.

---

## 4. Compatibility with HA 2026.12

| Check | Result | Evidence |
| --- | --- | --- |
| `llm.ToolResult` | Yes, `llm.ToolResult(data=result, error=failed)` | `tools/base.py:121,143`; passthrough handles both ToolResult and legacy dict (`tools/passthrough.py:80`) |
| `llm.ToolAnnotations` | Yes, on every tool | `tools/base.py:28`, `tools/write_base.py:31` |
| `integration=` attribute | Yes, `integration = DOMAIN` | `tools/base.py:40`; passthrough copies `tool.integration` |
| `<domain>__` prefixed names | **No.** Tool names are bare (`write_definition`, `list_entities`...). Relies on core's merge logic to prefix only on conflict (2026.11+). | `tools/*.py` `name =`; `tests/test_mcp_end_to_end.py:33-34`; `tools/passthrough.py:175-178` |
| Schema library | `probatio` everywhere (39 files), zero `voluptuous` | grep |
| `requires_admin` | Yes (`= True`) | `llm_api.py:65` |
| 2026.12-specific fixes | Supervisor log client lookup changed in 2026.12 (`get_supervisor_passthrough_client`) handled on 2026-12-21 | `queries/full_log.py:55-67`; commit "Find the Supervisor's log on Home Assistant 2026.12" |
| Open issues about 2026.11/2026.12 | None (repo has zero issues of any kind) | GitHub issues API |
| Known version shims | Admin check behaviour before/after 2026.11, exposure read without default, Action history 2026.11+, repairs with foreign entry 2026.11+ | `llm_api.py:64,82`; `policy/exposure.py:25`; `queries/action_history.py:24`; `queries/repairs.py:71` |

Net: it is written against the current `llm` helper API and was touched for 2026.12 on the day of this
review. The missing `llm_admin_tools__` prefix matters only if we merge it with other APIs at `/api/mcp`
and a name collides; at its dedicated `/api/mcp/llm_admin_tools` endpoint it is irrelevant.

---

## 5. homeassistant-ai/ha-mcp and its `ha_mcp_tools` component

Repo: https://github.com/homeassistant-ai/ha-mcp (MIT, 8,525 stars, 453 forks, 21 open issues, pushed
2026-12-21). Component: `custom_components/ha_mcp_tools` (~100 Python modules plus bundled deps
`_bundled/`, `bundled_beartype.py`, `bundled_server.py`).

What it is (docs https://homeassistant-ai.github.io/ha-mcp/ and
https://github.com/homeassistant-ai/ha-mcp/blob/master/docs/in-process-server.md; code fetched to
`...\scratchpad\prior_art\hamcp_llm_api.py`, `hamcp___init__.py`):

- It runs the **full external ha-mcp FastMCP server in-process on its own worker thread**, listening on a
  loopback HTTP port (default 9584) and exposed to remote clients through an **HA webhook** forwarder
  (and optional cloudhook, with its own OAuth modules). The server talks to HA over **loopback REST/WS
  with an admin long-lived token**, not the internal Python API (docs: "Connects to Home Assistant's own
  listener ... using an administrator account's long-lived access token").
- It **does also register `llm.API`s** (`HaMcpLlmApi(llm.API)`, ids `ha_mcp_tools-<entry_id>` and
  `...-toolsearch`, via `llm.async_register_api`) but those tools are **proxies**: each `async_call`
  opens a loopback MCP session to the embedded server and forwards the call (`hamcp_llm_api.py:608-660,
  740-813`; "One ha-mcp tool, called over loopback MCP"). Default exposure mode is "tool search"
  (two meta-tools `ha_search_tools` / `ha_call_tool`), not the full list.
- Conclusion: it is **not a native in-HA `llm.API`** in the sense we need; it is an embedded copy of
  their external server plus a proxy LLM API. HA's MCP Server *could* serve that proxy API, but you would
  be routing MCP -> HA -> loopback MCP -> loopback REST -> HA. Heavy (OAuth, DCR, cloudhook, bundled
  packages, 87 tools), token-based, and not designed around HA's `llm` helper. Useful as a *feature*
  reference (it does cover backups, check_config, restart, logbook), not as a base for our build.

---

## 6. Recommendation (detail)

**Adopt ha-llm-admin-tools unmodified, pinned to a tag; build a thin companion `llm.API` for the rest.**

Reasons to adopt rather than build:
1. Automations/scripts/scenes CRUD is done the right way: core `async_validate_config_item`, atomic write,
   lock, per-id automation reload, registry cleanup, UI-compatible key order (`actions/definitions.py`).
2. Dashboards go through core's own websocket handlers as the calling user, so storage format, permission
   and schema stay core's problem (`core_commands.py`).
3. `write_yaml_file` already gives us check_config-with-rollback for packages/blueprints/templates.
4. Raw history, entity reads, traces, logs, repairs, references, helpers, registries come for free.
5. `dry_run`, `reason`, journal with context IDs, rate limits, admin re-check per call, result size caps.
6. Test depth (657 tests, 100 % branch gate, real MCP-server e2e) exceeds what we would write for v1.
7. Apache-2.0, no runtime deps, no network, no telemetry; hassfest + HACS validation green.

Reasons not to fork now:
- Bus factor 1, 7 weeks old, zero external users visible; weekly breaking-ish releases. A fork today
  would diverge immediately from a fast-moving upstream for little gain.
- The redaction/withholding layer is deep in every tool (`GuardedTool.async_call` is `@final`). Ripping it
  out is a rewrite, and keeping it means we accept `**REDACTED**` markers, "hidden looks like nonexistent",
  `recreate_entity_ids` refused when anything is hidden, 200k result cap, 10-entity history limit, etc.
  For admin-only use on our own instance these are acceptable defaults, not blockers.

Fork triggers: upstream silent > 2 months on a breaking HA release; a policy rule we cannot configure
around; need for a `llm_admin_tools__`-prefixed merged tool set.

Companion API we still write (own domain, own `llm.API`, served at `/api/mcp/<ours>` or merged at
`/api/mcp` with both selected):
1. **Backups**: list / create / (restore) via `backup` integration manager or `hassio` backup websocket
   commands. Not present upstream (`backups/` even hard-excluded from YAML editing).
2. **check_config** as a standalone tool: `homeassistant.helpers.check_config.async_check_ha_config_file`,
   returning errors/warnings (upstream only uses it internally in `write_yaml_file`).
3. **restart**: `homeassistant.restart` gated on a clean check_config (upstream only via
   `call_service` + explicit allow-list of `homeassistant.restart`, no gate).
4. **Logbook entries**: `logbook` websocket `logbook/get_events` / `async_get_events` for arbitrary
   entities/time windows (upstream has Action-history only).
5. Optional: template rendering (upstream refuses by default; core's `homeassistant__render_template`
   at `/api/mcp/homeassistant` already covers it for admins).

Operational notes for adoption:
- Install as HACS custom repo / Marketplace link (not in HACS default). Connect clients to
  `/api/mcp/llm_admin_tools` (`README.md:82`); reconnect after each upgrade (tool list changes).
- Enable write subjects deliberately (defaults to read-only); set `allowed_services`; enable
  `allow_delete` and `allow_templates` only if needed; list YAML paths.
- On each HA upgrade, run `pytest tests` from the clone against the matching
  `pytest-homeassistant-custom-component` (upstream pins 2026.10; their weekly job covers newest).
- Watch: bare tool names (collision risk if merged at `/api/mcp`), and the release cadence.
