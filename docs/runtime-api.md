# Raygent TUI Runtime API

This document describes the active RTUIH runtime boundary: an Ink/TypeScript UI
talks to a thin Python gateway over newline-delimited JSON-RPC, and the gateway
wraps Raygent SDK sessions.

The old RTUIR/Textual runtime contract is superseded on this branch. It remains
recoverable from git history, not as the active API.

## Boundary

Raygent owns:

- runtime session creation and execution;
- model provider behavior;
- tool execution and permission policy;
- transcript, task-output, goal, recovery, and future runtime identity truth.

Raygent TUI owns:

- terminal presentation and local UI state;
- prompt submission UI;
- JSON-RPC transport to the gateway;
- no-network fake-provider development fixtures;
- safe shell metadata such as transient session titles and active-list rows;
- workspace-scoped product catalog records for UI session selection.

The gateway may translate current Raygent SDK session facts into UI events. It
must not become a Raygent recovery engine, provider credential store, tool
runner, or permission-policy owner. Its TUI-owned catalog records are product
metadata over Raygent facts, not Raygent kernel state.

## Transport

The UI spawns:

```bash
python -m tui_gateway.entry
```

The gateway emits one `gateway.ready` event, then reads one JSON-RPC request per
stdin line and writes responses/events to stdout. Prompt RPCs are dispatched as
long-running worker-backed handlers so the stdin reader can continue accepting
fast control RPCs such as `session.interrupt` and `session.abort` while a turn is
running. Stderr is captured by the UI as diagnostic log input; malformed stdout
is treated as protocol noise. Response and event writes are newline-delimited
JSON frames guarded by the gateway transport lock.

## Local Diagnostics

`raygent doctor` is a local CLI preflight outside the JSON-RPC transport. It
runs without a TTY and checks the TUI app root, Raygent workspace cwd, Node 20+,
the built Ink bundle, gateway Python, `tui_gateway`, and `raygent_harness`
importability. It does not start the TUI, install dependencies, call providers,
execute tools, read credentials, mutate permission policy, or edit Raygent
source.

## Implemented RPC Surface

Core process:

- `gateway.ping`
- `gateway.info`
- `setup.status`, reporting fake-provider availability plus bounded
  real-provider readiness rows. Readiness may include provider slug/name,
  `ready`, `credential_status`, `dependency_status`,
  `provider_import_status`, `key_env`, and `setup_hint`; it never includes
  secret values or raw `.env` contents. It also includes bounded
  `workspace_profile` and `workspace_capabilities` facts for the gateway
  process workspace cwd.

Configuration and startup compatibility:

- `config.get` with `key: "full"` for safe display defaults;
- `config.get` with `key: "mtime"` for a stable synthetic timestamp;
- scalar `config.get` keys used by local slash/status commands, returning safe
  display/value defaults;
- `config.set` with `key: "model"` to update the current gateway session's
  shell-facing model/profile metadata. This does not rebuild a Raygent session,
  instantiate provider clients, read credentials, or call a model;
- other scalar `config.set` keys return local display metadata only and may
  include a staged warning;
- `commands.catalog`, returning workspace skill command rows when the selected
  workspace profile enables safe user-invocable skills. Built-in slash
  commands are owned locally by the Ink UI;
- `command.dispatch`, rendering an enabled workspace skill command into
  bounded prompt text for the current session. Dispatch never invokes tools,
  creates a Raygent session, calls a provider, mutates files, or exposes raw
  absolute paths or secret values;
- `terminal.resize`, acknowledgement only;
- `reload.mcp`, a side-effect-free refresh of workspace MCP configuration for
  future sessions. It returns active-session rows and newly configured rows as
  separate fields, never starts MCP, and never patches the active session;
- `tools.configure`, an explicit `unsupported` result for live `enable` or
  `disable` requests. Raygent owns the active catalog, so this RPC performs no
  discovery or mutation and returns no changed names.

Active tool inventory is event-derived. Session creation reports it as pending
without invoking `tool_catalog_provider`. A validated, session-matched
`tool.catalog.completed` kernel event updates `session.info` with Raygent's
authoritative `output_tool_count` and at most 80 deduplicated display names.
Provider-failure events report the fallback catalog Raygent actually used with
a generic bounded warning.

Delegation and replay controls are session-scoped:

- `delegation.status`, `delegation.pause`, and `subagent.interrupt` accept and
  return `session_id`; agent rows include `agent_type` when available, and stop
  responses report the post-stop task status rather than assuming a kill;
- `spawn_tree.list` and `spawn_tree.load` accept and return `session_id`.
  Snapshots live under external TUI state; list returns bounded opaque tokens,
  and load accepts only a token scoped to that selected session, never a
  physical or workspace-relative path. Snapshot labels and replay text are
  path- and secret-redacted before persistence and again on read;
- the Ink client applies delegation responses only when request, response,
  delegation-store, and active UI session ids agree. Replay/history/diff views
  are filtered to that session and retain at most ten in-memory snapshots per
  session.

Model/provider metadata:

- `model.options`, returning bounded static provider/profile rows for
  `custom`, `deepseek`, `openai`, and `anthropic`;
- provider rows may expose credential env-var names such as
  `DEEPSEEK_API_KEY`, but never secret values or raw `.env` contents;
- provider rows include safe readiness fields such as `ready`,
  `authenticated`, `credential_status`, `dependency_status`,
  `provider_import_status`, and `setup_hint`. These are derived from env/`.env`
  presence, optional SDK package availability, and provider-import syntax
  without instantiating provider clients or making network calls;
- `model.save_key` and `model.disconnect` are intentionally unsupported by the
  gateway. Credential changes must happen outside the picker.

Workspace profile metadata:

- the gateway resolves `.raygent/project.toml` from the selected workspace cwd
  and ancestor roots;
- `workspace_profile` payloads may include `config_present`, `config_relpath`,
  `valid`, `name`, `instruction_files`, `session_defaults`, `warnings`, and
  `errors`;
- `instruction_files` is presence-only metadata for known files/directories
  such as `AGENTS.md`, `CLAUDE.md`, `AGENTS.local.md`, `CLAUDE.local.md`, and
  `.claude/rules`; profile resolution does not read instruction bodies;
- profile payloads do not include raw API keys, provider payloads, tool
  inputs/results, transcript bodies, task-output bodies, or absolute workspace
  path facts;
- supported profile defaults are bounded to provider profile, model, simple
  `[session].preset` shorthand for `minimal`/`chat`/`durable_session`/
  `developer`, structured kernel-validated `[preset]` specs, or the same
  manual runtime profile fields accepted by `session.create`;
- structured `[preset]` specs may include `base`, `overlays`,
  `prompt_fragment`, `disable_prompt_fragment`, `enable_session_index`,
  `enable_runtime_events`, `enable_runtime_tasks`, `enable_compaction`, and
  `[preset.acknowledgements]`; acknowledged `full_agent` defaults are valid
  only through this structured path and still require the gateway permission
  bridge before Raygent construction;
- public `workspace_profile` payloads redact structured preset prompt bodies
  and expose only bounded presence metadata; repository authority declarations
  are labeled `requested_acknowledgements`, not applied acknowledgements;
- workspace profiles do not support preset `memory_dir`; that remains an
  explicit session-create option;
- legacy `long_running_task` and `full_developer` profile values are mapped at
  read time to `durable_session` and `developer`, respectively; repository
  acknowledgement fields are capability requests and do not grant executable
  authority;
- `[session].preset`, structured `[preset]`, and manual `[runtime]` defaults
  cannot be combined in one profile.
- `[mcp]` profile entries are parsed as bounded local MCP status metadata.
  The current gateway accepts stdio server entries and reports configured,
  disabled, or failed rows. Acknowledged tool-capable sessions can attach live
  MCP tools through Raygent's MCP catalog-provider seam only after a
  current-session operator confirmation names and binds the exact server
  command/argument set. Missing or stale trust is rejected before process
  start, and provider credentials are not inherited by MCP subprocesses. Stdio
  MCP process launch fails closed on Windows until Job Object tree cleanup is
  supported.

Workspace capability metadata:

- `.raygent/project.toml` may opt into `[skills]` and `[agents]` sections with
  `enabled = true` and contained relative `directories` entries;
- `workspace_capabilities` payloads may include `valid`, `warnings`, `errors`,
  safe skill/agent directory relpaths, and bounded item rows;
- skill rows may include name, display name, description, aliases,
  allowed-tool hints, `user_invocable`, `model_invocable`, context, source,
  relative metadata path, and disabled reason. They do not include the skill
  prompt body;
- agent rows may include agent type, description, context policy, permission
  mode, safe tool/skill hints, system-prompt presence, source, relative
  metadata path, and disabled reason. They do not include the system prompt
  body;
- disabled, secret-like, duplicate, or unsafe-path skill and agent definitions
  remain visible as bounded metadata where possible but are not invocable or
  runtime attached;
- workspace skill commands are prompt helpers by default. Only tool-capable
  sessions (`tools=file`, `tools=project`, or acknowledged `developer`)
  attach compatible workspace skills through Raygent's public Skill catalog
  provider. No-tool sessions, `chat`, `durable_session`,
  non-model-invocable skills, and `context: fork` skills stay runtime-skill-
  tool-free;
- workspace agents are attached to tool-capable sessions through a fail-closed
  Raygent `Agent` adapter. The TUI keeps descriptor payloads redacted and does
  not invent durable task truth; restart-surviving runtime-task rows come from
  Raygent SDK runtime-task handles when available.

Session lifecycle:

- cold `gateway.ready` without a startup prompt, explicit resume target, or
  recoverable crash target leaves the UI in an idle workspace-ready state. The
  UI may call `setup.status` for bounded setup/workspace facts, but it must not
  call `session.create` or write a catalog row merely because the TUI opened;
- `session.create`, accepting safe local creation fields such as `model`,
  `provider_profile`, explicit `provider`, `cwd`, and `session_id`. If `cwd` is
  omitted, the UI injects the launcher workspace cwd from
  `RAYGENT_TUI_WORKSPACE_CWD`, falling back to legacy `RAYGENT_CWD` and then the
  gateway process cwd for attached/no-launch cases. If `provider_profile` names
  a built-in profile and explicit `provider` is omitted, the gateway resolves
  that profile's default provider factory for the new session. Explicit
  `provider` values still win. Before runtime-profile/preset/provider
  resolution, the gateway resolves the workspace profile for that `cwd` and
  merges valid profile defaults only for absent request fields. Explicit
  operator choices for provider, provider profile, model, preset, overlays, and
  runtime profile remain authoritative. Invalid workspace profiles fail with a
  bounded validation error before provider resolution or Raygent factory
  construction. Missing credentials or optional SDK dependencies can fail the
  create call; prompt-created sessions surface those failures as bounded
  transcript and Activity errors before prompt submission;
- `session.close`;
- `session.active_list`;
- `session.activate`;
- `session.list`, returning workspace rows for the selected cwd. Each row
  separates TUI catalog ownership (`catalog_backed`), deletion authority
  (`deletable`), and replay eligibility (`recoverable` plus
  `recovery_status`). Listing combines the bounded Raygent session index with
  static catalog-snapshot validation; bounded catalog ids are supplied to the
  index ahead of global discovery, and per-record transcript warnings produce
  `recoverable_with_warnings`. Listing does not run a second transcript replay
  probe for every row;
- `session.activity`, returning bounded, cursor-pageable Raygent runtime-event
  rows for a selected session from Raygent's per-user state root. Repo-local
  `.raygent/runtime-events` rows are ignored;
- `session.most_recent`, reflecting only current live gateway state;
- `session.resume`, which activates an already-live session or explicitly
  recovers an eligible catalog-only row into a new replay-backed Raygent
  runtime and returns bounded visible transcript rows when Raygent replay facts
  are available;
- `session.delete`, which refuses live sessions and removes non-live TUI catalog
  rows;
- `session.title`;
- `session.usage`, returning Raygent usage/cost/budget facts plus context-meter
  fields when the gateway has received safe model-request budget metadata;
- `session.compress`, applying Raygent-owned `CompactionResult` data to an idle
  live session when Raygent's advanced compaction handles are available. Busy
  sessions return the typed busy error; unavailable compaction returns an
  explicit no-op response;
- `session.save`, exporting the current Raygent transcript to Markdown. The
  gateway reads Raygent transcript-store rows when available, falls back to
  bounded live rows, redacts local paths and secret-like content, and does not
  include raw tool/provider payloads;
- `session.last_assistant`, returning the last persisted visible assistant
  message for copy/review affordances. The gateway reads Raygent transcript
  rows without truncating the message, redacts local paths and secret-like
  content, and excludes hidden reasoning, tool-use blocks, provider payloads,
  and internal stream payloads;
- `session.copy_text`, resolving a recovered assistant's stable hydrated
  ordinal to its complete already-redacted persisted text before `/copy N`.
  Live client-held rows without that ordinal use the same structural
  path/secret redaction before the local fallback writes them to the clipboard;
- `artifact.list` and `artifact.open`, listing and opening bounded
  Raygent-owned task-output artifacts and checkpoint-diff artifacts for the
  active session. Task output opens read through Raygent task-output stores with
  byte bounds and offsets; checkpoint diff opens reuse the same preview path as
  `rollback.diff`;
- `session.interrupt`;
- `session.abort`.

`session.interrupt` and `session.abort` signal Raygent's cooperative abort hook.
The gateway keeps these control RPCs on the reader thread while prompt work runs
in a long-handler worker, so they can be processed mid-turn.

Prompt flow:

- `prompt.submit`;
- `session.prompt`;
- `approval.respond`, resolving a pending gateway permission approval request;
- `complete.slash`, returning bounded workspace-skill slash completions from
  the same catalog as `/help`;
- `complete.path`, returning bounded filesystem path completions;
- `input.detect_drop`, validating local file paths and returning bounded prompt
  text plus file/image metadata when a single dropped path is detected; its
  delayed result remains pinned to the session that requested detection and is
  discarded if the operator switches sessions before submission;
- `image.attach`, returning bounded local image path metadata and prompt text;
- `clipboard.paste`, returning an honest unsupported/no-image response until a
  real prompt-media clipboard contract exists;
- `paste.collapse`, storing long pasted text in a temp trace file for UI
  reference while the submitted prompt still expands from the in-memory paste
  snippet.

Permission bridge:

- gateway-created Raygent sessions install a `PermissionHandler`-compatible
  approval bridge;
- if Raygent calls the handler, the gateway emits an `approval.request` event
  with `request_id`, a bounded description, the authoritative redacted Bash or
  MCP operation, and only the choices supported by Raygent's suggestions;
- the Ink approval prompt preserves `request_id` and the originating session id
  and sends both back through `approval.respond`;
- pending approval payloads remain gateway-owned and are replayed when their
  already-live session is selected again, so switching away cannot strand a
  blocked turn;
- replay/event payloads use bounded safe request ids, redacted bounded
  descriptions and rule previews, known bare-token patterns, and split secret
  arguments, plus a 64 KiB serialized payload ceiling; Raygent's full rule
  objects remain private to the bridge decision;
- every resolved or canceled ask emits a session-bound `approval.retired`
  event with its monotonic revision so visible and hidden queues can remove the
  exact request without waiting for another activation snapshot;
- wrong-session responses are rejected, and operations above 4096 characters
  are denied rather than displayed incompletely;
- the bridge carries Raygent-owned current-request, session, or durable rule
  replies when offered; it does not expose `bypassPermissions`.

## Emitted Events

Current gateway emissions are intentionally narrow and capability-labeled:

- `gateway.ready`;
- `session.info`;
- `display.event`, carrying one strict public schema-v1 Raygent display event;
- `display.diagnostic`, carrying a bounded fixed diagnostic code;
- `status.update`;
- `message.start`;
- `message.complete`;
- `usage.update`;
- `skin.changed`;
- `approval.request`, when the installed permission bridge is called;
- `approval.retired`, when that exact ask is resolved, canceled, or closed;
- `error`.

`gateway.ready` and `gateway.info` advertise `display.typed_v1` in their
capability list. The session-specific `session.info.display` object contains
`schema_version: 1`, `transport: "typed_v1"`, and named descriptors for tool
previews, result excerpts, mutation diffs, child streams, live reasoning,
reasoning persistence, and settled replay. Each descriptor reports
`supported`, `available`, `enabled`, and an optional bounded reason; the TUI
does not infer these facts from the selected preset.

One detachable display subscription is attached to each live or recovered
session on the gateway's persistent async runtime. Its consumer survives
prompt completion so public child events may settle later. The gateway wraps
Raygent's strict serialized event in a session-scoped `display.event` envelope
without reclassifying, enriching, or falling back to raw content. The closed
nested event union is `assistant.delta`, `reasoning.started`,
`reasoning.delta`, `reasoning.settled`, `tool.queued`, `tool.prepared`,
`tool.running`, `tool.progress`, `tool.settled`, `child.started`,
`child.settled`, and `stream.gap`.

Display subscription or consumer failures detach that optional path and emit a
bounded diagnostic without failing the Raygent session or active prompt.
Canonical final assistant text remains `message.complete`; compact/result
status and metadata-only/redacted kernel activity retain their existing narrow
paths rather than becoming a second rich chronology source.

`status.update` is used for status bar updates and bounded Activity rows.
Compact-boundary events use `kind: "compressing"` and metadata-only kernel
events use `kind: "activity"`. The Ink client routes those rows into turn
Activity rather than main-chat transcript `sys(...)` lines.

`session.activity` is the durable activity view. It reads Raygent-owned
runtime-event storage by `session_id` plus optional `agent_id` and
`runtime_session_id`, supports `after_sequence` and `limit`, and returns
redacted activity rows rather than raw event JSON. It must not expose provider
payloads, hidden reasoning, tool inputs/results, file contents, raw env, raw
local paths, or secret-like values. Known live sessions use the workspace bound
to the session record when `cwd` is omitted. Limits below 1 are rejected so
cursor paging always advances.

The Ink display reducer validates schema, session scope, monotonic sequence,
and lifecycle identity before accepting an event. Prepared revisions replace
proposed facts, running is never synthesized, terminal stages settle visibly,
and exact mutation evidence remains distinct from an explicit unavailable
reason. Hidden reasoning, arbitrary SDK blocks, and raw provider/tool/
transcript payloads have no fallback renderer.

## Session Metadata

`GatewaySessionManager` keeps an in-memory map of currently attached sessions
and, for explicit-workspace sessions, updates a TUI-owned workspace catalog. The
live session record stores:

- session id;
- safe `SessionInfo` facts;
- bounded `workspace_profile` facts when supplied by the gateway;
- bounded `workspace_capabilities` facts when supplied by the gateway;
- created/last-active timestamps;
- bounded prompt/assistant transcript summaries for live-session switching;
- approximate message count and preview for UI listing;
- transient title;
- running status for the current in-process prompt.

The workspace catalog lives under Raygent's per-user state root, keyed by
workspace path:

```text
$RAYGENT_STATE_DIR/workspaces/<workspace-name-hash>/tui/session-catalog.json
```

Mutations hold a path-scoped thread lock and OS file lock across the complete
read/merge/temporary-write/replace transaction, with a five-second acquisition
bound. Deleting a non-live row removes it; a later session may reuse that id.

Catalog rows are schema-versioned TUI product records. They store bounded
metadata such as Raygent session id, title, preview, message count,
started/last-active/closed timestamps, provider profile, model,
preset/runtime-profile facts, a versioned safe creation snapshot, workspace
profile hash, and safe runtime-identity summary facts when public Raygent
descriptors are available. The catalog must
not store secret values, raw provider payloads, raw prompt bodies, hidden
reasoning, raw tool input/result bodies, task-output bytes, or broad raw local
paths.

If `RAYGENT_STATE_DIR` is unset, macOS uses
`~/Library/Application Support/Raygent`, Linux honors `XDG_STATE_HOME` before
`~/.local/state/raygent`, and Windows uses `LOCALAPPDATA\\Raygent`. Existing
repo-local `.raygent/tui/session-catalog.json`, `.raygent/transcripts`,
`.raygent/runtime-events`, and `.raygent/runtime-tasks` are ignored and are
never migrated, merged, mutated, or deleted by the TUI. Workspace profiles
under `.raygent/project.toml` are product configuration, not runtime state.
Missing Raygent external state-path support fails closed before runtime output
is created.

`session.activate` can switch to already-live gateway sessions. If that
session is blocked on Raygent permission asks, activation returns the ordered
redacted `pending_approvals` and reports `waiting`; the Ink client rebuilds the
approval prompt for that selected session instead of retaining or displaying a
hidden session's UI state. The response's monotonic `approval_revision` lets
the client reject older snapshots, reject stale or duplicate delivery events
for the same request, preserve distinct out-of-order post-snapshot requests,
and reconcile request-specific retirement events. `session.active_list` reports the
corresponding `pending_approval_count`. `session.list` returns current-workspace
rows sorted by last use. Catalog-backed rows remain
deletable even when their creation snapshot or transcript makes them
unrecoverable; index-only lineage rows remain read-only. Catalog recovery
probes and global transcript discovery use separate bounded
index reads, then deduplicate before the final response limit, so catalog rows
cannot consume the discovery budget for index-only sessions or sidechains.
Catalog rows whose
recorded status is `live` but are not live in the current gateway process are
reported with the protocol status `recovery_staged`, displayed to operators as
recovery candidates when `recoverable` is true and as unavailable otherwise.
Catalog preview text is structurally redacted before persistence.
`session.most_recent` reports live sessions only.
`session.resume` preserves already-live activation for live rows. For eligible
catalog-only rows, it runs a bounded recovery plan, probes Raygent transcript
availability from external state, reconstructs versioned safe creation facts
from the catalog, calls Raygent public recovery/replay primitives, and
registers the new
live gateway session only after recovery succeeds. This is a new replay-backed
runtime boundary; it is not exact process resurrection, mid-token resume, or
mid-tool-call resume. Eligible recovered rows also hydrate bounded visible
`user`, `assistant`, `system`, and safe `tool` summary rows from Raygent replay
facts into the activation payload. Hydration reads no task-output bodies,
artifact bodies, or provider payloads, skips hidden reasoning and tool-use
payload blocks, redacts secret values and assignment/header substrings, and
replaces raw local paths with `[path]` while preserving benign security
vocabulary. Missing/corrupt/unreadable transcripts, old or incomplete creation
snapshots, unsupported provider/profile facts, unsafe preset/permission
mismatches, and Raygent recovery warnings are
returned as bounded errors or warnings without raw transcript bodies, raw
paths, provider payloads, or secrets. `session.delete` can remove non-live
catalog rows while live rows still require `session.close`.

Activation and recovery include `display_replay` when the session exposes the
typed display contract. Available replay contains a bounded chronology of
settled public events and transcript anchors plus completeness, high-watermark,
record-count, root-session, gap, and warning facts. The client places rich
blocks among canonical messages only through those typed anchors. Missing,
mismatched, unavailable, or incomplete evidence produces an explicit gap; the
gateway never reconstructs rich history from raw transcripts or legacy event
shapes.

Manual runtime-profile sessions and the `minimal` preset are not recovery
candidates because those creation paths do not install Raygent's durable
transcript contract. Use `chat`, `durable_session`, `developer`, or
`full_agent` for restart recovery. Rows created with an explicit `provider`
override are also blocked because the provider object or configuration is not
persisted and replaying only the profile could silently select a different
provider.

Recovered artifact browsing combines current in-memory task state with bounded
Raygent runtime-task records, then resolves output through the attached
external task-output store. This keeps task output created before restart
listable and openable without copying output bodies into TUI state.

Only one prompt may run per gateway session at a time. A second prompt submitted
for the same session while one is running is rejected instead of racing two
Raygent runs through one session object.

## Display Safety

The gateway display bridge consumes only Raygent's public typed display
session, serializer, capabilities, and replay API. It does not parse transcript
stores, task-output stores, raw tool result bodies, provider payloads, private
reasoning, or content-opt-in kernel event data to construct rich chronology.

Default UI events must not expose:

- raw hidden reasoning or thinking signatures;
- raw tool input/result bodies;
- provider metadata or payloads;
- content-opt-in kernel event data;
- raw local paths.

Unknown or malformed display events fail closed. Unknown SDK or kernel events
remain safe no-ops or bounded metadata activity, never raw payload dumps.

## Safety Defaults

Default local execution uses `StaticGatewayProvider`, which makes no network
calls. Gateway-created Raygent sessions default to:

```text
tools="none"
context="none"
```

The renewed Ink `session.create` path now accepts Raygent-owned preset fields
for new sessions: `preset`, optional safe `overlays`, and bounded
`preset_options`. The curated TUI preset subset is `minimal`, `chat`,
`durable_session`, `developer`, and `full_agent`. Preset mode does not pass
manual `tools` or `context`; Raygent's preset resolver owns those runtime
defaults. `developer` supports an explicit `RaygentAcknowledgements` ladder;
mutation or shell authority requires the permission bridge before Raygent
construction. `full_agent` additionally requires
`acknowledgements.full_agent=True` plus the developer acknowledgements and a
permission bridge; optional `preset_options.memory_dir` is passed to
`RaygentPresetOptions.memory_dir`. Structured workspace `[preset]` defaults
are normalized and validated through Raygent's preset-spec helper, then mapped
to the same `preset`, `overlays`, and `RaygentPresetOptions` creation fields.
Workspace `[preset]` may pass prompt-fragment controls and the
session-index/runtime-events/compaction booleans, but not `memory_dir`.

For compatibility, `session.create` still accepts a bounded `runtime_profile`
object for manual typed sessions. Supported fields are `tools` (`none`, `file`,
`project`), `context` (`none`, `environment`, `project`), `permission_mode`
(`default`, `acceptEdits`, `dontAsk`, `plan`), `enable_bash`,
`enable_goal_runtime`, and `goal_runtime_install_on_create`. The gateway rejects
`bypassPermissions`, restricted Bash without `tools="project"`, GoalRuntime
install without GoalRuntime attachment, and any attempt to combine
`runtime_profile` or manual tool/context fields with preset mode before Raygent
construction.

The gateway maps accepted preset fields to public Raygent SDK factory kwargs:
`preset`, `overlays`, and `RaygentPresetOptions`. Manual runtime profiles still
map to `tools`, `context`, `ToolPermissionContext`,
`RaygentToolProfileOptions`, and `RaygentGoalRuntimeOptions`. These are
creation-time options for new sessions. The `/model` picker can recreate an
empty current TUI session with the selected provider/model/preset before
conversation starts. Once a session has real user/assistant conversation,
`/model` remains shell metadata only and does not rebuild provider clients or
runtime substrates.

Preset metadata is exposed through bounded gateway metadata, not by leaking
Raygent factory internals. `model.options` includes `presets`, and
`preset.options` returns the same descriptor rows. Where the installed Raygent
SDK exposes public preset helpers, the gateway reads
`list_raygent_presets()`, `describe_raygent_preset(...)`, and
`resolve_raygent_preset(...)`. Rows may include id, label, summary, source,
tool/context policy, capabilities, required options, safety notes, resolved
tool names, context profile, Bash enablement, support state, and disabled or
requirement reason. Developer rows may include bounded authority-ladder facts;
full-agent rows may include the bounded full-agent capability manifest. The
gateway keeps rows bounded and must not return raw
`factory_kwargs`, service objects, provider payloads, local paths, transcript
paths, task-output paths, or secret-like option values.

Provider injection is opt-in through an import string or structured
`{ ref, config }` mapping. Provider SDKs, credentials, clients, and real network
calls remain outside the default RTUIH path.

Built-in provider profiles can read API-key presence from process env or a
local `.env` file through the provider helper. The `.venv/bin/raygent` launcher
points the gateway at the TUI app-root `.env` by default, even when launched
from another workspace directory; operators may point `RAYGENT_TUI_ENV_FILE` at
another local file. Readiness and model metadata may report the env-var name and
missing/present state, but not the secret value or raw file contents.

The prompt-session model picker path can pass selected `model`,
`provider_profile`, and Raygent preset facts into a new `session.create`. The
idle no-session `/model` picker path updates TUI-local draft create settings
without creating a backend session; the first prompt or next explicit
new-session flow consumes those settings. The empty-live-session `/model`
picker path uses the same create-before-close contract so operators can start
an empty session, choose a provider/model/preset, and then chat against the
selected Raygent runtime. After conversation starts, `/model` updates only
shell-facing metadata and does not rebuild the attached Raygent session, swap
provider clients, or change presets. The typed
`/sessions new <model> --provider <profile> --preset <preset>` path uses the
same new-session creation contract for operators who want to avoid the overlay
picker. High-authority full-agent typed sessions must also provide
`--ack full_agent,filesystem_mutation,shell,agents,mcp,worktree` and may pass
`--memory-dir <path>`. Manual real-provider/tool smoke is operator-run only; automated
verification must remain fake/no-network.

`/preset_agent` is the live-session preset switch surface. It does not mutate a
Raygent runtime in place. Bare `/preset_agent` opens a preset-only picker that
uses the descriptor-backed preset rows. Typed forms such as `/preset_agent chat`
build the same `session.create` preset fields directly. Empty TUI sessions are
replaced through the existing create-before-close flow. Sessions with real
user/assistant conversation create a new live Raygent runtime boundary and keep
the previous live session available through the session switcher. The TUI
replays only the current model, workspace cwd, and built-in provider profile
when those facts are present. Custom or non-built-in provider profiles are
blocked because `SessionInfo` does not carry a safe replayable provider spec.
Memory, task-output ownership, permission decisions, artifacts, and tool-call
provenance are not carried automatically across the boundary.

The permission bridge is attached to Raygent only when a tool-enabled runtime
profile is requested. Default sessions do not pass a permission handler,
permission context, tool-profile options, or GoalRuntime options.

## Verification Anchors

Focused checks:

```bash
.venv/bin/python -B -m unittest tests.test_tui_gateway_rendering_events tests.test_tui_gateway_session tests.test_tui_gateway_handshake -v
cd ui-tui && npx vitest run src/__tests__/raygentGatewayHandshake.test.ts src/__tests__/createGatewayEventHandler.test.ts
```

Group closeout checks:

```bash
.venv/bin/python -B -m unittest discover -s tests
cd ui-tui && npm run typecheck
cd ui-tui && npm run build
cd ui-tui && npx vitest run
git diff --check
```

Optional SDK smoke against the editable sibling Raygent kernel:

```bash
uv sync --group sdk-smoke --python .venv/bin/python
.venv/bin/python -B -m unittest tests.test_sdk_integration
```
