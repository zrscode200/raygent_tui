# Raygent Runtime Adapter Contract

This document describes the first real Raygent TUI adapter direction. The
existing demo runtime is a proof-of-life fixture only; its model names and CLI
shape are not authoritative.

Raygent owns runtime truth. Raygent TUI reads Raygent facts through adapters and
turns them into operator views.

## Current Wave Status

This branch is `epic/renewed`. RTUIR-001 removed the old interactive Textual
product layer so the renewed product surface can be rebuilt from a clean
contract. The removed cockpit and screen-level tests remain recoverable from
earlier branch history, but they are not a compatibility target here.

The replay/discovery foundation wave, first live observation spike, operator
decision flow V0, SDK attach seam, provider metadata, and safe artifact export
work remain available as adapter/read-model foundation:

- `ReplayAdapter` maps Raygent-shaped transcript JSONL into operator read
  models.
- `raygent-tui review` renders one transcript session with summary, timeline,
  warnings, and optional debug source ids.
- `raygent-tui sessions` lists parent sessions from Raygent's current
  `.raygent/transcripts` filesystem layout.
- Nested sidechain transcript files are not listed as parent sessions, but their
  agent ids are merged into the parent session summary.
- `LiveEventAdapter` maps fake in-process Raygent SDK/query-event streams into
  the same operator read models without starting or controlling Raygent.
- `OperatorPermissionDecisionFlow` maps Raygent permission asks into operator
  decision read models and returns the operator response through Raygent's
  `PermissionHandler` seam.
- `create_raygent_sdk_session(...)` now prefers Raygent's
  `RaygentFactory.create_session(...)` grouped config surface while keeping a
  fallback for SDK checkouts that still expose only `create_raygent(...)`.
- `RaygentRuntimeProfile` records TUI-side operator metadata for provider
  profile, model, tools, context, permissions, persistence, memory/coordinator
  presence, and observability without owning those runtime services.
- `raygent-tui export` emits safe replay session and artifact summaries from
  transcript JSONL without reading raw artifact content or artifact URIs.
- `raygent_tui.product` defines the renewed UI-independent product contract:
  typed events for transcript messages, assistant streams/results, tool
  lifecycle, permission/approval prompts, artifacts, status/errors, and
  diagnostic gateway logs; typed commands for prompt submit, abort, goal
  actions, decisions, resume, selection, summary export, and model/profile
  metadata; and
  deterministic fake gateway fixtures for the next UI wave.
- `ProductLiveGateway` maps preserved live SDK controller snapshots plus
  prompt, refresh, abort, permission-decision, and goal product commands into
  product events. Its tests use fakes only and keep provider clients,
  credentials, network calls, tool execution, and permission policy outside
  the TUI.
- `replay_session_to_events(...)`, `session_discovery_to_events(...)`,
  `replay_workspace_to_events(...)`, and `export_summary_to_events(...)` map
  replay sessions, discovered transcript sessions, selected replay workspaces,
  safe export payloads, and artifact summaries into the renewed product event
  stream without reading raw artifact files or artifact URIs.

Replay and fake-gateway workflows do not attach to a daemon, mutate Raygent
state, execute real tools, or bypass permission policy. The local `live-sdk`
workflow attaches to Raygent only through the SDK session/factory boundary.
Rich remains the enhanced CLI renderer.
The old Textual product screens were removed in RTUIR-001A. RTUIR-001C added
the first renewed fake-gateway shell for `raygent-tui tui`; RTUIR-001D/E added
live and replay product-gateway seams. RTUIR-004 reconnects `raygent-tui
live-sdk` through the renewed product shell and consumes Raygent's opt-in
`session.handles.goal_runtime` seam without moving goal lifecycle ownership
into the TUI. RTUIR-005 adds the nonblocking live loop, permission decision
bridge, live activity/inspector affordances, and composer `/goal` commands on
top of that attach seam. RTUIR-006A-D productizes that live shell into a
clearer local control-console workspace: live SDK snapshots produce selectable
live workspace rows, visible controls expose existing command paths,
permission details show pending/resolved state plus affected scope and stable
choice ids, and status/composer-context text distinguishes demo, live SDK,
replay discovery, and opened replay session workspaces without restoring
header/footer chrome.
RTUIR-010 builds on the stable product object key contract from RTUIR-009 with
safe object navigation, selected-object inspector summaries, and visible
search-result flows. These remain product-shell features over rendered state;
they do not create a Raygent object registry, artifact store, search engine, or
runtime action surface.
RTUIR-011 aligns the renewed product layer with current public Raygent runtime
services: attached SDK runtime handles, bounded transcript search/store
results, task-output references and bounded read results, and kernel-event
callback payloads. The TUI turns those into safe product facts only; Raygent
continues to own sessions, stores, callbacks, tools, permissions, goal/task
lifecycle, memory, provider execution, and continuation.
RTUIR-013 consumes Raygent runtime identity descriptors from
`raygent_harness.services.runtime_identity`. The TUI treats those descriptors
as Raygent-owned kernel facts and maps bounded, filtered descriptor records
into existing product rows and selected-object details. Raygent
`RuntimeObjectReference` values remain provenance metadata; `ProductObjectKey`
remains the TUI selection/navigation identity.
RTUIR-014 adds a descriptor-backed artifact catalog read model over existing
product rows. `ArtifactCatalogRow` exposes safe catalog facets for artifacts
and task-output rows, while `CatalogGroupRow` summarizes the current in-memory
sessions, tasks, and artifacts. The catalog is product-owned presentation
state; it is not a Raygent object catalog, persistent store, raw search index,
artifact reader, or lifecycle authority.
RTUIR-015 adds session continuity and recovery handoff read models over those
same product rows. `SessionContinuityRow` summarizes safe `SessionRow` metadata
for source, status, transcript-path presence, runtime identity support, warning
counts, sidechain hints, recovery counts, and replay-open availability.
Runtime identity `recovery` descriptors become safe session metadata, selected
session detail lines, local search facets, and visible handoff actions when
Raygent supplies them. The shell still does not run recovery, resume sessions,
read transcript/task-output stores, expose raw paths, or claim lifecycle truth.

## Renewed Product Contract

The RTUIR-001B product contract is the presentation boundary that later UI
waves consume. It is intentionally separate from both the Raygent SDK adapter
and any Textual screen:

- event classes describe Raygent-shaped facts and UI routing channels without
  starting runtime work;
- transcript events are separate from live activity, approval, artifact,
  status, and diagnostic channels;
- `GatewayLogEvent` is diagnostic by default and is not transcript-visible;
- command classes describe operator intent, such as prompt submission,
  abort/interrupt, goal lifecycle actions, permission or approval decisions,
  session resume, object selection, summary export, and
  model/provider-profile metadata changes;
- deterministic fake gateway fixtures provide ordered events for shell and
  product-contract tests.

This contract does not import Raygent, Textual, provider SDKs, read credentials,
run network calls, execute tools, mutate permission policy, persist
transcripts, or add daemon/socket transport.

## Renewed Fake-Gateway Shell

`raygent-tui tui` now opens the first renewed product shell when a terminal is
available. `raygent-tui control` routes to the same reusable product app frame
and feeds read-only replay-discovery product events from `--base-dir`; with
`--session-id`, it also opens the selected replay transcript in the same
workspace. The shell can render:

- a one-line status strip with Raygent identity, live/replay mode,
  workspace/session context, repo/cwd label, provider/model or preferred
  provider, current status, permission waits, supplied usage/context facts, and
  attached capability summary;
- a dominant selectable conversation surface for user and Raygent messages,
  including visible streaming, complete, failed, and cancelled assistant
  treatment, bounded submitted-user previews, response boxes, safe agent-loop
  rows, and explicit turn-boundary markers;
- prompt-adjacent panels for explicitly opened selected-object details,
  selected-context actions, safe search matches, and command-palette rows, with
  local panel title/context styling plus a clickable `/panel close` affordance;
- a composer dock around a multiline `#composer` TextArea with short
  live/replay placeholders and context for live mode, replay mode, active
  search, selected objects, and pending permissions;
- prompt-local `Send` and `Clear` buttons in `#composer-actions`; `Send`
  submits the current multiline composer text through the existing command
  runner, and `Clear` resets only the local composer;
- a product-owned command registry that drives `/help`, `/commands`,
  slash-command completion rows, staged/disabled command descriptions, and
  unknown-command suggestions;
- selectable overlay hook chips for model, session, search, artifact,
  permission, and selected-object command-palette groups;
- generated visual-system styling from frozen semantic tokens for roles,
  statuses, composer context, overlay groups, palette rows, selection, focus,
  compact terminals, and roomy terminals;
- product-owned rendered-state search and selection over safe rows.

This shell can be constructed from explicit product events or a prebuilt shell
state. The `control` path uses `replay_workspace_to_events(...)` over
`discover_transcript_sessions(base_dir)` and remains read-only replay. The
`live-sdk` path creates a local Raygent SDK session through
`create_live_sdk_session(...)`, wraps it in `LiveSDKController`, and gives the
shell a `ProductLiveGateway` for prompt submit, refresh, abort, permission
decisions, and goal commands. Neither path adds daemon/socket transport, and
the TUI still does not execute tools directly or mutate Raygent permission
policy.

The visible controls are product-shell affordances over existing commands; they
do not create a second runtime controller. Enabled controls route through the
same composer command handler and `ProductLiveGateway` command path as slash
commands. Disabled controls explain missing context, such as no selected
pending permission request. Search remains a rendered-state filter, and reset
clears selection/search while preserving the active live or replay workspace
identity.

RTUIR-022B centralizes the shell command surface in a product registry.
`/help` and `/commands` render categorized local help from that registry in
fake, replay, and live shells. Staged commands such as `/tools`, `/skills`,
`/usage`, `/compress`, `/new`, `/retry`, `/undo`, and `/doctor` are visible as
disabled entries with Raygent-boundary reasons instead of executable claims.
Unknown slash-looking input returns a local suggestion/error result and is not
submitted to an attached Raygent session as a prompt. Slash completion rows are
prompt-adjacent and mouse-selectable; selecting one seeds composer text without
executing the command.

RTUIR-022C replaces the old two-line status block with a single bounded status
strip. The strip derives from `ProductShellState`, local shell mode, preferred
provider preference, pending permission count, active session capabilities, and
Raygent-supplied safe session/goal metadata. It displays usage/context only when
those facts are already present, compacts long repo/cwd/model/session labels,
and avoids raw local path expansion, raw task/tool output, hidden reasoning,
secrets, provider/client construction, Raygent source edits, runtime lifecycle
mutation, or permission-policy changes.

RTUIR-016 removes the old peer-dashboard silhouette from the renewed Textual
default view. It does not add provider clients, credential reads, network
calls, runtime lifecycle ownership, raw transcript/artifact/task-output/tool
body rendering, modal overlay behavior, daemon transport, Raygent source edits,
or a stack change. RTUIR-016 introduced the overlay hook positions as stable
presentation affordances; RTUIR-018 turns them into local shell behavior.

RTUIR-017 adds progressive turn trails to that conversation-first shell.
`TranscriptRow` and `ActivityRow` preserve supplied session/turn attachment
facts, and `ProductShellState.turn_trails` derives exported `TurnTrailItem` /
`TurnTrailRow` summaries from already admitted product rows. RTUIR-022E renders
those rows as safe multiline agent-loop blocks under the latest assistant
message for a turn: supplied tool progress, permission waits, public
kernel/activity summaries, and turn-boundary status are visible without
opening a dashboard panel. Selecting the row opens a synthetic `ObjectDetail`
in the prompt-adjacent panel with bounded session id, turn id, message count,
item count, and safe item source/label/detail lines. Trails group only by
supplied session id and turn id; unscoped activity remains ordinary activity
and is not guessed into assistant lineage. Turn trails do not expose hidden
reasoning, raw tool payloads, raw artifact/task-output bodies, new Raygent
store reads, or runtime authority.

RTUIR-018 makes the composer overlay hooks operational without turning them
into a second runtime controller. `CommandPaletteRow` and
`command_palette_rows(...)` expose grouped rows for model, session, search,
artifact, permission, and selected-object overlays. Rows carry safe labels,
detail text, command text when available, enabled/disabled state, and
selected/current markers. Enabled rows execute only through existing local
composer commands or selected-object `ActionRow` command strings; disabled or
commandless rows are explanatory and inert. `ModelProviderProfileRow` and
`model_provider_profile_rows(...)` expose metadata-only provider profile rows
for custom, DeepSeek, OpenAI, and Anthropic. Local `/model` and
`/model <profile>` update TUI preference state only; they do not read
credentials, instantiate provider SDK clients, mutate the attached Raygent
session, or send prompts to Raygent.

Session, search, artifact, permission, and selected-object overlays add bounded
direct rows over existing command paths. Session rows select current sessions
through `/select <product-object-key>`. Search rows select current safe matches
from the rendered-state search result. Artifact rows select safe artifact rows
and keep list/export affordances on `/artifacts` and `/export`. Permission rows
select pending permission details, and direct live `/allow <request-id>` /
`/deny <request-id>` rows are emitted only when the mounted shell has both an
attached live command runner and permission-decision capability. Selected
object rows reuse the selected `ActionRow` commands. The overlay surface does
not add new gateway commands, provider/client construction, credential reads,
network/model calls, runtime lifecycle ownership, daemon/socket transport, raw
body rendering, or Raygent source behavior.

RTUIR-019 adds the Raygent TUI visual-system layer for the renewed shell.
`RaygentThemeColors`, `RaygentProductTheme`, and
`RaygentTerminalFallbackPolicy` are frozen product contracts. RTUIR-022F adds
`RaygentTerminalSkin`, `RaygentSkinColors`, `RAYGENT_DEFAULT_SKIN`, and
`RAYGENT_BUILTIN_SKINS` for product-owned prompt symbols, response labels,
status strip colors, completion menu colors, spinner words, tool prefixes, and
built-in Raygent palettes. `raygent_product_css(...)` derives
`RenewedProductApp.CSS` from those semantic tokens instead of scattered inline
styling. The contract covers message, turn-trail, composer, overlay, palette,
prompt-panel, selected, focus, completion, status-strip, compact, and roomy
terminal states. Terminal fallback behavior is explicit and portable: control
labels and fallback strings are ASCII-safe, long chrome and row labels are
bounded, message bodies and exact inspector facts/details remain visible, and
the shell does not require Nerd Font/private-use glyphs or runtime terminal
probing. This is presentation behavior only; it does not change command
routing, provider/client construction, credential handling, network/model
calls, permission policy, runtime lifecycle semantics, attached Raygent SDK
behavior, Raygent source, daemon/socket transport, raw body rendering, hidden
reasoning exposure, user-loaded skin files, or Hermes branding/glyphs.

RTUIR-020 adds the product-grade mounted visual QA and polish contract on top
of that visual system. The shell is mounted through deterministic Textual tests
for fake, replay/search, selected replay artifact, and live-like permission
states at desktop `(120, 36)` and narrow `(64, 18)` sizes. Long-content tests
verify that streaming assistant rows, completed rows, turn trails, and message
bodies stay in the conversation stream. Follow-live and `Jump to live` are
local product state and local command handling; they do not submit prompts,
dispatch gateway commands, or mutate Raygent runtime/session state. Compact
mode is selected from viewport width at 80 columns or narrower, adds bounded
overlay/palette density, keeps rows focusable and clickable for mouse and
keyboard fallback, and updates density classes in place on resize so composer
input state is preserved. The QA contract uses mounted structure/state checks,
not screenshots, pixel assertions, terminal probing, special glyphs, provider
clients, credential reads, network/model calls, runtime authority changes,
permission-policy changes, Raygent source edits, raw body rendering, or hidden
reasoning exposure.

RTUIR-021 resets the terminal layout away from the v1 control-plane silhouette.
The product shell has no default Textual header/footer, app-owned global
hotkey, old `#workspace`, persistent `#secondary-shelf`, or peer
activity/inspector regions. Prompt-adjacent panels own temporary overlay,
search, selected-object, and permission details. Turn-trail rows now also carry
`.turn-flow` state classes and copy such as `Agent work`, `Needs attention`,
or `Permission waiting` under the relevant assistant answer, derived only from
existing safe item source/tone facts. Panel close, search, jump-live, selected
actions, and permission decisions remain local/product command results instead
of Raygent transcript messages.
RTUIR-022A replaces the single-line composer posture with a bounded multiline
TextArea prompt stack. Ordinary letters and newlines remain composer text until
the operator uses the prompt-local submit affordance; no app-owned global
shortcut is added.
RTUIR-022B adds the registry-backed command/help/completion layer on top of
that prompt stack. It keeps command discovery local to the product shell and
does not add provider clients, credential reads, Raygent source changes,
runtime lifecycle authority, or permission-policy changes.
RTUIR-022C adds the single-line status strip for Raygent-native session
context. It keeps live/replay mode, workspace/session identity, repo/cwd leaf
labels, provider/model or preferred provider, permission waits, supplied
usage/context facts, and attached capability summaries visible in bounded form
without restoring header/footer chrome, expanding raw paths, inventing usage
counts, or mutating Raygent runtime state.
RTUIR-022D turns those prompt-adjacent decision moments into a product read
model. Model selection renders as a bounded model-picker panel over
metadata-only provider profile rows and local `/model` preference commands.
Selected pending permissions render as decision panels with Allow/Deny rows
that execute only through the existing attached live `/allow selected` and
`/deny selected` command path; no-runner rows are disabled and inert. Approval
requests, staged slash confirmations, and clarify-style choices are visible
non-executing panels until a Raygent-owned decision seam exists. Setup/secret
warnings can point to local `.env` or process-env configuration, but the TUI
does not read, write, store, collect, or display secret values.
RTUIR-022E adds the Hermes-inspired streaming transcript rhythm. Submitted user
messages render as bounded prompt previews, assistant messages render as
response boxes with streaming/complete/failed/cancelled labels, and turn-flow
rows render safe agent-loop/reasoning-preview summaries from public facts only.
Tool progress rows can show supplied name, input/output summary, status tone,
and duration. Turn-boundary markers show complete, streaming, waiting,
needs-attention, or interrupted states. Long lines and markdown-table-like
content are bounded for terminal fit. The TUI does not create a hidden
reasoning channel, expose raw tool output, read artifact/task-output bodies,
construct provider clients, handle credentials, mutate Raygent runtime state,
or change permission policy.
RTUIR-022F adds the Raygent skin vocabulary used by that terminal rhythm. The
default shell uses the ASCII `raygent>` prompt symbol, visible user/assistant
labels and turn-flow labels are owned by `RaygentTerminalSkin`, and
status/completion/prompt/response colors are owned by `RaygentSkinColors`.
Three built-in Raygent skins are exported as product data: focused dark,
day/light, and high-contrast. This translates Hermes' data-driven skin shape
without copying Hermes branding, glyphs, YAML/user-skin loading, provider
stack, gateway behavior, tool emoji system, or runtime authority.

Session handoff controls are also product-shell affordances. `Open Replay`
calls `/open selected`, which returns a copyable replay command only when the
selected session already carries a safe transcript path in metadata. `Resume
Handoff` calls `/resume selected`, which is intentionally non-executing until
Raygent exposes a public attached-session resume seam. It reports that Raygent
resume is not attached and summarizes safe recovery counts from
`SessionContinuityRow`. In live-sdk mode, `/resume` stays local and is not sent
to `ProductLiveGateway` or Raygent as a prompt.

RTUIR-002C added `ProductShellCommandRunner`, a small product-layer seam for
testing prompt-submit and abort flow against a gateway object that exposes
`handle_command(...)`. RTUIR-004 now uses the same seam for public local
`live-sdk` sessions. It appends returned product events and rebuilds shell
state; Raygent still owns provider execution, tool execution, permission asks,
transcripts, abort semantics, close semantics, and goal lifecycle state.
RTUIR-012 extends the same seam with explicit runtime-service commands:
`TranscriptSearchCommand` for attached-session bounded transcript search and
`TaskOutputInspectCommand` for capped task-output tail inspection. Both
commands append normal product events back into shell state; neither command
creates a TUI-owned transcript store, task-output store, artifact store, raw
output pane, or session registry.

RTUIR-002D adds safe selected-object detail models for the inspector. Shell
state can select sessions, transcript messages, tools, permissions, approvals,
artifacts, status/error notices, and diagnostics. Detail lines are built from
product summaries and safe scalar metadata only. Gateway logs stay out of the
transcript, raw artifact bodies and URI/file contents are not read, and hidden
model reasoning is not represented.

RTUIR-009 hardens selected-object identity inside the product shell. Product
rows, object details, search matches, and Textual click targets carry a stable
product object key encoded from object kind, session scope, and display id. The
key is used for selection, search filtering, selected-object export, replay
artifact disambiguation, and visible permission/goal action targeting. Display
ids remain the user-facing labels and stay in public event payloads; direct
display-id lookup remains only as a compatibility fallback when the id is
unique. This is a Raygent TUI product-layer identity format, not a Raygent
kernel object reference or a new runtime API requirement.

RTUIR-010 adds object navigation and visible search flows over those product
keys. `ProductShellState.object_navigation` returns compact safe navigation
rows for sessions, actions, artifacts, goals, tasks, workers, transcript rows,
activity rows, and diagnostics. `/objects` lists those rows, and
`/select <object-key|unique-display-id>` selects by exact stable product key or
by a unique display id only; ambiguous display ids return an error instead of
selecting arbitrarily. `ProductShellState.inspector_summary` adds compact safe
summary facts for the selected detail, including the product key and session
scope where useful, while preserving the underlying safe detail lines.
`/matches` summarizes the current safe search result set, and active search
renders selectable match rows. In `live-sdk` mode, `/objects`, `/matches`, and
`/select` are local shell commands rather than prompts submitted to Raygent.
All of these surfaces operate on existing rendered product rows and
`ObjectDetail` / `SearchMatch` data; they do not search raw transcript
payloads, read raw artifact files, dereference URIs, expose hidden reasoning,
or mutate Raygent runtime state.

RTUIR-017 extends selected-object detail behavior with turn-trail details.
`object_detail_for_id(...)` can synthesize a safe `turn` detail for a
`TurnTrailRow` product key, while normal object details remain authoritative
for sessions, messages, actions, artifacts, goals, tasks, workers, activities,
and diagnostics. The synthetic detail is bounded to the first trail items and
uses only the same safe labels/details already present in product activity
rows; it does not read Raygent stores or recover hidden/raw event payloads.

RTUIR-003A connects replay discovery to selected replay opening. The selected
session keeps discovery rows visible, opens the matching transcript through the
read-only replay adapter, and maps the resulting `OperatorSession` through
`replay_session_to_events(...)`. Missing, malformed, or unreadable selections
become status/diagnostic events instead of crashes or transcript rows.

RTUIR-003B makes the rendered session rail, transcript rows, activity rows, and
current inspector details selectable in the Textual app. Clicks update
`selected_object_id` through stable product object ids and refresh the
inspector. Hotkeys remain secondary, and the behavior stays inside the
presentation shell without creating live runtime authority.

RTUIR-003C adds `search_shell_state(...)` and app-level search state as a safe
read-model transform over rendered product-shell rows. It filters sessions,
transcript rows, activity rows, diagnostics, and object details using visible
text and safe inspector detail lines only. It does not inspect raw transcript
payloads, raw artifact bodies, hidden reasoning, unsafe metadata, credentials,
tokens, or provider state.

RTUIR-003D adds replay-only shell command actions for `/sessions`,
`/search <query>`, `/export`, and `/reset`; RTUIR-010 extends that local
surface with `/objects`, `/matches`, and `/select`; RTUIR-018 adds local
`/model` preference commands plus overlay rows over the same local command
paths. These actions list current replay sessions, summarize safe object/search
rows, apply the safe search transform, export the selected object as a safe
detail payload, update local provider-profile preference state, or clear replay
selection/search state. In replay mode, unknown text still returns a
replay-command error. In live-sdk mode, non-command composer text submits a
prompt through `ProductLiveGateway`, `/refresh` polls live state, `/abort`
delegates to the attached SDK session abort seam, `/allow` and `/deny` answer
pending permission asks, `/model`, local object/search/select commands, and
overlay rows stay inside the shell, and `/goal ...` emits product goal commands
over the attached Raygent `GoalRuntime` handle when enabled. RTUIR-012 adds
`/transcript search <query>` as an attached Raygent transcript-service search
and `/task-output inspect <task-id|selected>` as a capped task-output tail
inspection workflow. RTUIR-015 adds `/resume <session-id|selected>` as a local
non-executing recovery handoff status command. `/search <query>` remains the
local rendered-state filter.

## Product Live Gateway

`ProductLiveGateway` is the RTUIR-001D adapter seam between preserved live SDK
controller objects and the renewed product contract. It can:

- convert live controller snapshots into gateway ready, session info, status,
  transcript, permission/approval, tool, and diagnostic product events;
- merge attached-session runtime handle snapshots into gateway capability
  labels and scalar metadata without exposing raw Raygent store, observability,
  abort event, or goal runtime handles;
- translate product prompt-submit commands into one active nonblocking live
  turn, and return completion or failure snapshots through refresh;
- translate product refresh commands into running, completed, failed, idle, or
  pending-decision product events;
- drain observed Raygent kernel-event callbacks into safe activity rows during
  refresh without duplicating already drained payloads;
- translate product abort commands by delegating to `request_abort(...)` or
  `abort_attached(...)`;
- translate product transcript-search commands into bounded Raygent transcript
  service calls only when the attached session exposes both transcript store
  and scope;
- translate product task-output inspect commands into capped Raygent
  task-output tail reads and safe `task_output` artifact/task metadata only
  when the attached session exposes a task-output store;
- drain queued Raygent permission asks through the live controller seam and
  resolve matching `permission.decide` commands with Raygent-shaped allow/deny
  decisions;
- translate product goal action commands to an attached Raygent
  `GoalRuntime` handle when `session.handles.goal_runtime` exists;
- convert Raygent goal state and redacted goal events into `goal.status` and
  `goal.event` activity records for the shell inspector;
- map Raygent-shaped kernel-event callback payloads into safe activity rows
  with event type, source, ids, severity, sequence, timestamps, and scalar
  metadata;
- keep provider/model/profile values as metadata-only session/status facts;
- keep runtime and inspector diagnostics out of transcript events.

The adapter does not create providers, read credentials, execute tools, mutate
permission rules, persist transcripts, or introduce daemon/socket transport.
It delegates only to the live controller/attached Raygent session seams it was
given. Kernel-event mapping is observability-only and is not a product event
schema, mutation hook, or late-attachment backlog. Goal actions remain
product-layer commands over Raygent-owned lifecycle methods; Raygent core does
not parse product `/goal` text. Runtime transcript search and task-output
inspect commands are also product-layer commands over attached Raygent-owned
service handles; they do not make the TUI a store owner or lifecycle manager.

Permission request events now carry both a safe `input_summary` and explicit
`affected_scope` when Raygent exposes one. The shell inspector renders pending
permission state, affected scope, stable choice ids, direct allow/deny command
hints, and resolved decision state. Resolver failures keep the pending ask in
the gateway cache so the operator can retry through the same permission
decision path.

## Product Replay Gateway

The RTUIR-001E replay gateway reconnects safe session/replay/artifact summaries
to the renewed product contract. It can:

- convert an `OperatorSession` into gateway ready, session info, transcript,
  tool, permission/approval, artifact, status, and diagnostic product events;
- convert `DiscoveredSession` and `SessionDiscovery` scan results into product
  session/status/log events without reading transcript files during mapping;
- convert a replay workspace into discovery events plus an optional selected
  replay session, preserving the session rail while replacing the active
  transcript with the opened session;
- convert bounded Raygent transcript search results into status, diagnostic,
  and selectable activity rows without exposing raw JSONL entries or hidden
  reasoning;
- convert safe `raygent-tui export` session or artifact JSON summaries into
  product `ArtifactAvailableEvent` rows;
- convert Raygent task-output references plus optional bounded read-result
  metadata into `task_output` artifact rows, with raw bodies omitted by default;
- keep gateway logs, unsupported transcript facts, warnings, and protocol noise
  out of transcript events;
- carry only safe scalar artifact metadata plus path/URI references, without
  dereferencing those references.

The mapper excludes raw artifact bodies, prompts, inputs, outputs, payloads,
credentials, secrets, tokens, API keys, and other non-scalar metadata from
product metadata. Transcript search matches use bounded snippets from
Raygent-shaped search results; task-output previews are opt-in, bounded, and
redacted when they look credential-like. It does not create an artifact store,
transcript store, task-output store, read artifact content, read artifact URIs,
persist transcripts, call Raygent by default, or execute tools. Missing or
unreadable selected replay sessions are represented as status and diagnostic
product events.

## First Adapter Mode: Replay

The first adapter is read-only and transcript-backed. It consumes Raygent-shaped
transcript entries as dictionaries or JSONL lines and builds operator read
models:

- `SessionSummary`
- `OperatorSession`
- `TimelineEvent`
- future task/worker and decision summaries

The replay adapter is intentionally independent of direct `raygent_harness`
imports. This keeps the TUI testable while matching Raygent's transcript event
schema.

## Raygent Transcript Facts

The replay adapter is grounded in Raygent transcript entry types:

- `session_metadata`
- `message`
- `compact_boundary`
- `content_replacement`
- `tombstone`
- `stream_event`

Unsupported transcript entry types become warning timeline events rather than
crashing the operator view.

## Timeline Mapping

Transcript entries map into operator timeline events:

| Raygent entry | Operator event |
| --- | --- |
| `session_metadata` | session metadata event with label, mode, and cwd |
| `message` | user, assistant, system, tool, or other message event |
| `compact_boundary` | compaction boundary event with summary |
| `content_replacement` | tool-result replacement event |
| `tombstone` | warning event for discarded or superseded transcript facts |
| `stream_event` | provider/runtime stream event |

The adapter preserves raw entry data on each timeline event for debugger and
inspector views.

## Transcript Review CLI

The provisional `review` command is a replay-only operator view:

```sh
raygent-tui review path/to/transcript.jsonl
```

It renders a session summary, chronological timeline, replay warnings, and
optional source entry ids via `--debug`. When a transcript contains multiple
sessions, the caller must pass `--session-id`.

This command is not a live attach surface. It does not poll Raygent, execute
commands, or alter runtime state.

## Transcript Session Discovery

The provisional `sessions` command scans a Raygent transcript base directory for
top-level parent transcript files:

```sh
raygent-tui sessions path/to/.raygent/transcripts
```

It loads only top-level `*.jsonl` files through `ReplayAdapter`, lists discovered
parent sessions in deterministic order, and does not treat nested sidechain
transcript files as parent sessions. Sidechain agent ids from the parent
transcript and from `<session>/subagents/agent-*.jsonl` files are merged into the
session summary.

This scanner is intentionally a TUI-side prototype over Raygent's current
filesystem layout. It should be replaced by a Raygent-owned session index once
the workspace proves the summary fields, ordering, and scale behavior it needs.

## Adapter Boundary

The adapter protocol exposes:

- list sessions;
- load one operator session;
- return a chronological timeline;
- return raw entries for debug inspection.

It does not own:

- model calls;
- tool execution;
- permissions policy;
- memory writes;
- compaction;
- task lifecycle;
- daemon transport.

Those remain Raygent runtime concerns.

## Live In-Process Observation Spike

Replay comes first because it is durable and easy to verify from fixtures or
real transcript files. The live adapter follows that replay shape and remains
observation-only.

`LiveEventAdapter` consumes in-process
`QueryEngine.submit_message()` SDK messages or lower-level query-event-shaped
objects and maps them into the same operator read models used by replay.

The live adapter preserves:

- SDK init, assistant/user messages, compact boundaries, and SDK terminal
  results;
- lower-level terminal events, model stream events, tool progress, task
  notifications, content replacement records, and tombstones;
- usage totals, terminal result details, raw event payloads, and permission
  denial details for debugger/inspector views.

This is intentionally observation-only. It does not start Raygent, call
`submit_message()` itself, choose a daemon/socket transport, or route operator
permission decisions back to Raygent.

## Raygent SDK Session Attach V0

`SDKSessionAdapter` is the first narrow attach adapter over the stable Raygent
SDK surface. It consumes an existing `raygent_harness.sdk.RaygentSession`-
shaped object, runs one prompt through `run(...)` or `submit_message(...)`, and
collects the yielded SDK messages into the same operator read models through
`LiveEventAdapter`.

The adapter is dependency-light by design when wrapping an existing session:

- it does not import `raygent_harness` directly;
- it accepts any object with Raygent's `run(prompt, callbacks=...)` shape;
- it falls back to `submit_message(prompt, callbacks=...)` for lower-level
  session-like objects;
- it passes optional SDK callback objects through to Raygent without owning
  their concrete type.

For embedders that want the TUI side to create the Raygent session,
`create_raygent_sdk_session(...)` is the explicit factory boundary. It lazy
imports `raygent_harness.sdk`, prefers `RaygentFactory.create_session(...)`,
builds `RaygentFactoryConfig` from grouped Raygent option objects when keyword
launch fields are supplied, and keeps a fallback for older SDK checkouts that
still expose only `create_raygent(...)`. It returns an `SDKAttachedSession`
wrapper with operator-facing access to:

- `session_id`;
- `runtime_snapshot`, a scalar-only `RuntimeHandleSnapshot` over public
  `session.handles` facts such as cwd, output dir, transcript path/store,
  transcript scope, task store, task-output store, observability, abort event,
  goal runtime, task count, closed state, and TUI-side profile labels;
- `goal_runtime` / `has_goal_runtime`, which read
  `session.handles.goal_runtime` when Raygent attaches an opt-in
  `GoalRuntime`;
- `has_kernel_event_callback` and `add_kernel_event_callback(...)` delegation
  when Raygent exposes `RaygentSession.add_kernel_event_callback(...)`;
- `abort()` and `close(...)` delegation;
- `run_prompt(...)`, which returns an `SDKSessionAdapter`.
- factory/runtime metadata that is safe to render in the operator inspector.

When passed a `permission_responder`, `create_raygent_sdk_session(...)` builds
an `OperatorPermissionDecisionFlow` and installs it as Raygent's
`permission_handler`. The permission flow still returns Raygent-shaped
allow/deny decisions unchanged; the TUI does not manufacture permission policy
or execute tools. A prebuilt `permission_handler` may also be passed directly,
but callers cannot pass both forms at once.

This makes the attach seam testable with fake providers and fake SDK messages
while still matching Raygent's stable SDK contract:

- `RaygentSession.run(...)` / `submit_message(...)` remain the primary stream;
- `RaygentFactory`, `RaygentFactoryConfig`, and grouped `Raygent*Options`
  remain Raygent-owned construction surfaces;
- `RaygentRunCallbacks` and kernel-event callback helpers are adapter
  conveniences, not a TUI-owned product event schema;
- `RaygentRuntimeHandles`, transcript/output paths, `abort()`, and `close()`
  remain Raygent-owned lifecycle surfaces.
- `RaygentGoalRuntimeOptions` is passed through only when the operator enables
  goal runtime attach, and Raygent remains owner of `GoalRuntime` lifecycle,
  store semantics, continuation, tools, and context.

`SDKSessionAdapter` still does not create a provider, read credentials, select
models, run network calls, start a daemon, execute tools itself, or bypass
Raygent permission policy. `create_raygent_sdk_session(...)` can assemble a
session only when the caller supplies Raygent-compatible provider/config
objects; if `raygent_harness` is unavailable, it raises a clear optional SDK
availability error. `raygent-tui live-sdk` now exposes local operator control
through this boundary; provider/auth/dependency policy is still owned by the
operator environment.

The optional `sdk-smoke` dependency group points to the sibling stable Raygent
checkout at `../raygent` for local integration checks. Those tests use a fake
model provider, `tools="none"`, and `context="none"`; they prove the real SDK
factory/session contract without network calls, credentials, daemon transport,
or real tool execution.

## Renewed Live SDK Attach

The old `raygent-tui live-sdk` Textual screen was removed on `epic/renewed`.
RTUIR-004/005 reconnect and harden the command through the renewed product
shell instead of reviving the removed screen. `LiveSDKLaunchConfig`,
`load_provider(...)`, `runtime_profile_from_launch(...)`,
`create_live_sdk_session(...)`, `LivePermissionController`, and
`LiveSDKController` preserve the useful attach boundary while the shell
consumes product events through `ProductLiveGateway`.

The provider import must resolve to a Raygent `ModelProvider` instance or a
zero-argument factory/class returning one. Provider profiles can supply a
default optional factory path; `--provider` remains the explicit override for
operator-owned providers in adapter code. Raygent TUI does not install provider
SDK packages, discover endpoints, own account policy, bypass permission policy,
or execute tools itself. Built-in optional factories lazily create SDK clients
only when selected and only from explicit environment credentials.

Provider profiles are TUI-side operator wiring metadata:

- `--provider-profile custom` is the default and requires an explicit
  `--model` and `--provider`.
- `--provider-profile deepseek` supplies model `deepseek-v4-flash` and provider
  `raygent_tui.providers.deepseek:build_provider`.
- `--provider-profile openai` supplies model `gpt-5.5` and provider
  `raygent_tui.providers.openai:build_provider`.
- `--provider-profile anthropic` supplies model `claude-sonnet-4-6` and
  provider `raygent_tui.providers.anthropic:build_provider`.

The optional factories use `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, or
`ANTHROPIC_API_KEY` respectively. DeepSeek uses the Anthropic-compatible base
URL `https://api.deepseek.com/anthropic` through the `anthropic` SDK package;
OpenAI uses the `openai` SDK package; Anthropic uses the `anthropic` SDK
package. Those SDK packages are intentionally outside the core install.
Credential lookup checks an explicit factory argument first, then the process
environment, then the repo-local `.env` file. The checked-in `.env.example`
contains blank keys; the real `.env` is ignored by git and should stay local.

The supported provider object is structural: it must expose `complete(...)`,
`stream(...)`, `count_tokens(...)`, `resolve_model(...)`, `model_info(...)`,
and `classify_error(...)` with Raygent-compatible behavior. The import target
may be an already-created provider, a provider class, or a zero-argument
factory. `examples/live_sdk_fake_provider.py` is a no-network example used by
optional SDK smoke tests:

```sh
uv sync --group sdk-smoke --python .venv/bin/python
.venv/bin/python -B -m unittest tests.test_sdk_integration
```

`raygent_harness` is still optional for replay/demo workflows and required only
when creating a real SDK session or running the optional SDK smoke tests. The
TUI does not vendor Raygent, make provider SDKs core dependencies, or own credential
configuration.

The renewed attach path keeps the runtime boundary conservative:

- `--tools none` is the default and installs no SDK-owned tools.
- `--tools file` and `--tools project` forward Raygent SDK-owned tool profiles
  into `create_raygent_sdk_session(...)`.
- `--enable-bash` is accepted only with `--tools project`; Bash remains off by
  default.
- `--context` can select `none`, `environment`, or `project`.
- non-`none` tool profiles can install `OperatorPermissionDecisionFlow` as the SDK
  `permission_handler`.
- Raygent permission asks are represented as structured permission-controller
  requests for the renewed product surface; allow/deny decisions are returned
  to Raygent through the handler seam.
- `--permission-mode` accepts `default`, `acceptEdits`, `dontAsk`, and `plan`;
  `bypassPermissions` is not exposed by this TUI command.
- follow-up prompts route through the renewed shell composer and
  `ProductLiveGateway`; prompt submit returns promptly and `/refresh` polls
  running, complete, failed, idle, and pending-decision state.
- `/allow <request-id>` and `/deny <request-id>` resolve pending Raygent
  permission asks through the controller seam; `/allow selected` and
  `/deny selected` target the selected pending permission row.
- abort maps to `SDKAttachedSession.abort()`;
- an aborted turn closes the attached SDK session clearly because Raygent's
  current abort signal is session-scoped.
- session close still delegates to `SDKAttachedSession.close(...)`;
- safe runtime metadata remains available to future product views: session id,
  factory mode, config style, provider profile/import, model, cwd when
  available, output dir, transcript path, closed state, tool/context profile,
  permissions, persistence, memory/coordinator presence, observability, task
  count, decision count, and observed runtime handle capabilities.
- `--enable-goal-runtime` passes Raygent `RaygentGoalRuntimeOptions` through
  the SDK factory path and exposes `session.handles.goal_runtime` as a product
  capability.
- `--goal-runtime-install-on-create` requests Raygent-owned goal runtime
  install only when goal runtime attach is enabled.
- product `GoalActionCommand` supports start, resume, pause, cancel, status,
  and explicit bounded `run_until_idle` over the attached Raygent
  `GoalRuntime`; the live composer exposes these as `/goal status`,
  `/goal start <objective>`, `/goal resume <id> [reason]`,
  `/goal pause [reason]`, `/goal cancel <id> [reason]`, and
  `/goal run --max N`. Status/listing reads from `goal_runtime.store` scoped
  to the active session.
- the product shell exposes safe `GoalRow` entries from `GoalStatusEvent` and
  safe `TaskRow` / `WorkerRow` entries from `RuntimeObjectEvent`;
  `ProductLiveGateway` maps Raygent goal `pending_task_ids` and existing live
  task summaries into read-only runtime-object facts.
- selected live goal rows can show visible status, resume, pause, cancel, and
  bounded-run action rows. These rows submit existing `/goal ...` composer
  commands, so `ProductLiveGateway` and Raygent `GoalRuntime` still own the
  actual lifecycle transition. Resume/cancel target selected goal ids; pause
  and bounded run stay scoped to the active Raygent goal runtime.
- selected task and worker rows show disabled action affordances until Raygent
  exposes runtime-owned task/worker action seams. The TUI does not stop, kill,
  resume, schedule, or mutate tasks/workers.
- the TUI still does not create provider clients, read credentials, bypass
  permission policy, execute tools directly, or expose raw payloads in the
  default inspector.

## Raygent Runtime Service Alignment

RTUIR-011 consumes public Raygent runtime-service seams through bounded adapter
functions and product-event mappers:

- `RuntimeHandleSnapshot` summarizes `RaygentRuntimeHandles` into capability
  labels and scalar metadata. Product views can show that transcript,
  task-output, task-store, observability, abort-event, or goal-runtime handles
  exist, but they never receive raw handle objects.
- `search_raygent_transcripts(...)` is an optional lazy adapter over Raygent's
  transcript search service for callers that already have an explicit
  transcript store and scope. `transcript_search_result_to_events(...)` maps
  Raygent-shaped bounded search results into status, diagnostic, and selectable
  activity events.
- `read_raygent_task_output_tail(...)` and
  `read_raygent_task_output_range(...)` delegate bounded reads to a
  caller-supplied Raygent task-output store. `task_output_reference_to_event(...)`
  maps references and bounded read metadata into `task_output` artifact rows.
  Raw output bodies are not included by default; explicit previews are capped
  and redacted when they look sensitive.
- `SDKAttachedSession.add_kernel_event_callback(...)` delegates callback
  registration when the Raygent session supports it, and
  `kernel_event_to_product_event(...)` maps one callback payload into a safe
  observability activity event.
- `LiveSDKController` registers one callback sink when the attached Raygent
  session supports `add_kernel_event_callback(...)`, buffers callback payloads
  as observation-only facts, and closes the callback handle during attached
  session close. `ProductLiveGateway.refresh_events(...)` drains those facts
  into safe kernel activity rows.
- `TranscriptSearchCommand` / `/transcript search <query>` uses the attached
  session's `RaygentRuntimeHandles.transcript_store` and `transcript_scope`
  when both are present. Missing handles produce status warnings; the TUI does
  not fall back to raw transcript scanning in live mode.
- `TaskOutputInspectCommand` / `/task-output inspect <task-id|selected>` uses
  the attached `task_output_store.read_tail(...)` with a TUI-side byte cap and
  maps the result back through `task_output_reference_to_event(...)`. Preview
  text is bounded and redacted by the existing mapper.

These surfaces keep ownership with Raygent. They do not add a global session
registry, daemon/socket transport, TUI-owned transcript store, TUI-owned
task-output store, artifact store, runtime event schema, task runner, worker
scheduler, permission policy, provider client, or goal lifecycle.

## Runtime Identity Descriptor Integration

RTUIR-013 consumes Raygent's runtime identity descriptor layer through lazy,
optional adapter code. The integration starts from an attached Raygent session
or its handles and asks Raygent for a bounded
`describe_runtime_session(...)` snapshot when
`raygent_harness.services.runtime_identity` is available.

The TUI adapter exposes a product-facing `RuntimeIdentitySnapshotSummary`:

- descriptor support appears as `runtime.identity` capability labels;
- summary metadata includes descriptor counts/kinds, schema version,
  truncation/warning facts, and filtered reference labels;
- bounded `RuntimeIdentityDescriptorRecord` values carry safe
  descriptor/provenance/lifecycle facts for product mapping;
- missing or older Raygent checkouts return an unavailable summary and keep the
  existing runtime-handle fallback behavior.

Descriptor records map into existing product events rather than introducing a
new product schema:

- `session` descriptors enrich `SessionInfoEvent` metadata;
- `task` descriptors become `RuntimeObjectEvent` task rows;
- `goal` descriptors become `GoalStatusEvent` rows;
- `artifact` and `task_output` descriptors become metadata-only
  `ArtifactAvailableEvent` rows;
- `event` descriptors become safe `KernelEventObservedEvent` rows;
- unsupported descriptor kinds remain diagnostic gateway log facts until the
  product contract has a natural row type for them.

Selected-object details render compact runtime identity facts such as
descriptor type, reference kind/id, native/coarse lifecycle, and safe
provenance ids. Raw runtime-identity metadata keys are not dumped directly into
inspector lines, but row metadata remains available for product state and safe
rendered-state search.

The boundary is intentionally low authority:

- no raw transcript bodies, task-output bodies, tool input/output, descriptor
  metadata bodies, provider objects, store objects, or credential-like values
  are rendered by default;
- raw local paths stay hidden behind Raygent's descriptor path-disclosure
  policy and are not converted into product identity;
- descriptor refs are not permission tokens, store handles, resume handles, or
  action capabilities;
- the TUI does not scan stores, replay full transcripts, read task-output
  bodies, mutate lifecycle, start providers, invoke tools, or edit Raygent
  source;
- search ranking, session grouping, display labels, pins, persistence, and
  operator navigation remain product-owned TUI behavior.

### Descriptor-Backed Artifact Catalog

RTUIR-014 builds catalog/search depth on top of the RTUIR-013 descriptor
mapping without adding a new runtime authority surface.

`ArtifactCatalogRow` is a product read model derived from an existing
`ArtifactRow`. It preserves the artifact product object key and safe artifact
summary, then adds bounded catalog facts when present:

- descriptor type, runtime reference label, lifecycle/status, and owner/task
  provenance;
- descriptor-backed versus fallback source labels;
- path/URI presence booleans rather than raw path or URI reads;
- task-output store kind, total bytes, bounded read offsets, read size, and
  truncation flags when those facts already exist in safe metadata;
- searchable facets such as `descriptor:task_output`, `source:fallback`,
  `owner:<task-id>`, `path:present`, `range:<start>-<next>`, and
  `truncated:after`.

Descriptor-backed artifacts use `source_label="runtime_identity"`. Legacy,
export, replay, or otherwise descriptor-unavailable artifacts keep fallback
rows with `source_label="fallback"` and facets such as
`descriptor:unavailable`. Search and object navigation render catalog-aware
titles/excerpts from those rows, and selected-object details show compact
catalog lines plus bounded task-output facts when available.

`CatalogGroupRow` summarizes only the current `ProductShellState`: sessions by
session kind, tasks by task state, and artifacts by kind plus descriptor-backed
or fallback source. It does not scan Raygent stores, maintain a database, read
artifact bodies, dereference URIs, replay transcripts, rank global search
results, mutate lifecycle, or convert Raygent `RuntimeObjectReference` values
into TUI action capabilities.

## Renewed Control Workspace Status

The old `raygent-tui control` cockpit was removed on `epic/renewed`. The public
command now opens the renewed product shell instead of launching the old UI.
RTUIR-001 defined the Hermes-inspired gateway/product contract, fake shell,
live gateway seam, and replay/artifact gateway seam. RTUIR-002A added the
reusable app frame and command routing. RTUIR-002B feeds replay-discovery
events from `--base-dir` into a session/workspace rail. RTUIR-002C adds an
internal command-runner seam for fake-gateway prompt submit and abort event
flow. RTUIR-002D adds safe selected-object inspector details. RTUIR-003A opens
selected replay sessions through `control --session-id <id>` while preserving
diagnostic isolation and safe replay metadata. RTUIR-003B wires selectable
session, transcript, activity, and inspector rows so mouse clicks can drive the
inspector without changing runtime authority. RTUIR-003C adds safe
search/filter read models over rendered shell state without searching raw
payloads or unsafe metadata. RTUIR-003D adds replay-only command actions for
sessions, search, selected-object export, and replay reset. RTUIR-004
reconnects local live execution through `raygent-tui live-sdk`, routes composer
prompts and `/abort` through `ProductLiveGateway`, and adds opt-in goal action
events over Raygent's attached `GoalRuntime` handle. RTUIR-005 makes the live
loop nonblocking, adds `/refresh`, live search/reset, permission allow/deny
commands, selected permission targeting, clearer activity/inspector state, and
composer `/goal` commands. RTUIR-006 productizes the live workspace with a
first-class live session row, visible controls, permission decision detail, and
truthful live/replay/demo framing. RTUIR-007 adds a shared safe session/index
substrate, replay-open handoff actions, safe artifact rows, artifact listing
and export commands, and shared metadata redaction for credential-like keys.
RTUIR-008 adds safe goal rows, runtime-object task/worker rows, live goal
pending-task mapping, replay/live task-summary mapping, task-output artifact
task rows, selected-goal action affordances, and explicit disabled
task/worker action affordances.
RTUIR-009 adds the stable product object key substrate on top of those read
models and hardens mapper, search, export, and selected-action regressions for
same-id objects across sessions and object kinds.
RTUIR-010 adds product object navigation rows, local `/objects` and `/select`,
selected-object inspector summaries, local `/matches`, and visible search
match rows over safe rendered state.
RTUIR-011 adds runtime-service alignment over current public Raygent handles:
safe runtime capability metadata, bounded transcript search mapping,
metadata-only task-output visibility, and kernel-event observability.
RTUIR-012 turns those mappings into live operator workflows: refresh drains
kernel callbacks, `/transcript search <query>` runs attached bounded transcript
search, and `/task-output inspect <task-id|selected>` performs capped
task-output tail inspection.
RTUIR-013 adds runtime identity descriptor integration: bounded Raygent
descriptor snapshots can feed existing session/task/goal/artifact/event rows,
and selected-object details now show compact runtime identity, lifecycle, and
provenance facts without changing product row identity or runtime authority.
RTUIR-014 adds safe artifact catalog rows, fallback-source labeling,
catalog-aware search/navigation excerpts, and current-state catalog group
summaries for sessions, tasks, and artifacts.
RTUIR-015 adds session continuity and recovery handoff rows over descriptor and
recovery facts.
RTUIR-016 removes the old control-plane silhouette from the default Textual
surface, and RTUIR-021 hardens that reset around a terminal frame: compact
status, dominant selectable conversation scrollback, composer dock, short
placeholders, visible message status rhythm, overlay hook chips, and
prompt-adjacent panels for explicitly opened details.
RTUIR-017 adds turn trails under assistant messages, using supplied session/turn
ids to attach safe tool, permission, artifact, kernel-event, and task-output
summaries to the current answer without reviving a peer dashboard panel.
RTUIR-018 makes composer overlays operational: selectable overlay chips open
grouped command-palette rows for model, session, search, artifact, permission,
and selected-object operations; model/provider choices remain metadata-only
local preferences; and direct session/search/artifact/permission rows stay
bounded and routed through existing local command/action paths.
RTUIR-019 defines the renewed visual-system contract: semantic theme tokens
generate shell CSS; message/trail/composer/overlay/prompt-panel states share one
token vocabulary; compact/roomy terminal hooks constrain layout; ASCII-safe
fallback policy bounds shell chrome and long labels; exact inspector
facts/details stay copyable; and no special glyph/font, terminal probing,
runtime authority, provider, credential, permission, or Raygent SDK behavior
change is introduced.
RTUIR-020 closes the product-grade visual QA and polish pass: mounted
fake/replay/live-like fixtures cover desktop and narrow terminal sizes; long
streaming conversations preserve conversation-first hierarchy and follow-live
behavior; jump-to-live is local UI state; compact/roomy density is
viewport-driven and resize-safe; compact overlays remain bounded, focusable,
clickable, and ASCII-safe; and old peer dashboard regions stay absent.
RTUIR-021 then removes the remaining v1 layout silhouette: header/footer and
global hotkey chrome stay absent, the old workspace and persistent secondary
shelf stay gone, prompt panels are transient, turn trails read as assistant
turn flow, and RTUIR-022D decision panels render model, permission, approval,
setup, and staged slash-confirm moments next to the prompt without changing
Raygent runtime authority.
RTUIR-022A starts the Hermes function/feel translation by making the composer a
multiline TextArea prompt stack with explicit Send/Clear actions. RTUIR-022B
through RTUIR-022F complete that translation with local command registry/help/
completion, a one-line status strip, prompt-adjacent decision panels,
Hermes-inspired streaming transcript rhythm, and Raygent-owned terminal skin
vocabulary. This is a product-behavior translation only: Raygent TUI does not
copy Hermes code, branding, glyphs, provider stack, gateway, skills system, or
hotkey model, and it does not add provider clients, credential reads,
network/model calls, permission-policy changes, Raygent source edits, daemon
ownership, raw body rendering, or hidden reasoning exposure.

The removed cockpit is not a compatibility target. The renewed surface should
still keep these lessons:

- conversation-first transcript center;
- activity, tools, permissions, runtime status, artifacts, and visible
  reasoning summaries should attach as progressive secondary or turn-trail
  details instead of peer dashboard panels;
- structured approval/permission prompts outside the assistant text;
- gateway log/protocol-noise isolation;
- session picker/search/resume as product workflows;
- Raygent remains owner of providers, tools, permissions, transcripts, memory,
  compaction, goal runtime, abort/close semantics, and runtime truth.

Safe artifact details remain available in the non-interactive replay/export
read models. Artifact metadata is summarized, while raw artifact content stays
outside default output.
Artifact, diff, test-result, lint-result, and task-output metadata can be
promoted into the `ControlObjectSpine` as first-class artifact objects when
Raygent-shaped stream events expose safe scalar fields. The Artifacts inspector
shows owner, status, path or URI, diff counts, test/lint counts, and remaining
safe metadata. It does not dereference artifact URIs or read raw artifact files.
The descriptor-backed catalog layer adds searchable `ArtifactCatalogRow` facts
and `CatalogGroupRow` summaries over those same product rows. Fallback
artifacts remain visible when no descriptor exists, but they are labeled as
product fallback rows rather than Raygent runtime identity facts.

Replay export uses the same read-model boundary:

```sh
raygent-tui export path/to/transcript.jsonl
raygent-tui export path/to/transcript.jsonl --artifact-id artifact-1 --output artifact.json
```

Session export emits a JSON summary with session/run counts, warnings, and safe
artifact summaries. Artifact export emits one selected artifact summary. Both
operate from transcript JSONL data and do not create a TUI-owned artifact store,
test runner, linter, diff engine, provider client, or tool execution path.

Known current limits:

- the preserved SDK attach modules are local-process helpers, not a daemon/socket client;
- `control` remains replay-oriented by default; public local live attach uses
  `live-sdk`;
- search is a safe rendered-state transform, not a raw transcript or provider
  payload search engine;
- Raygent transcript search service results can be mapped when an explicit
  store/scope is supplied, but the TUI still does not own a global transcript
  index or session registry;
- goal action commands require explicit `--enable-goal-runtime` and an attached
  Raygent `GoalRuntime` handle;
- task-output references are safe metadata rows by default; raw body preview is
  opt-in, bounded, and redacted;
- artifact catalog rows and group rows are in-memory summaries over current
  product state, not a persistent catalog, global search service, artifact
  store, or Raygent lifecycle layer;
- task/worker rows are read models only; Raygent has not exposed runtime-owned
  task/worker lifecycle action seams through the renewed product contract;
- `live` and `decisions` still report the renewal state instead of launching
  old removed screens.

## Operator Decision Flow V0

`OperatorPermissionDecisionFlow` is a Raygent `PermissionHandler`-compatible
adapter for human decisions. Raygent still owns permission resolution and tool
execution. The TUI adapter only handles the interactive ask:

1. Raygent's permission engine decides that a tool use requires an ask.
2. Raygent calls `ask(request)` on the installed handler.
3. The TUI turns the Raygent-shaped request into a `DecisionSummary` with the
   reason, tool name, tool input, affected scope, and available choices.
4. The operator responder returns a Raygent `PermissionDecision`-shaped object.
5. The adapter returns that object to Raygent unchanged and records the
   allow/deny result as a `runtime.permission` timeline event.

The V0 tests use fake Raygent-shaped permission requests and decisions. They do
not execute real tools and do not import `raygent_harness`. The adapter rejects
non-`PermissionDecision`-shaped responses instead of manufacturing allow/deny
objects, so the UI cannot silently bypass Raygent policy.

Suggestion choices are a presentation layer over Raygent's ask data. The TUI
can label add/replace/remove rule suggestions, set-mode suggestions, and
add/remove directory suggestions. Selecting a supported suggestion returns an
allow-shaped decision with the original tool-use id and `accept_feedback`
label. The adapter does not persist permission rules, mutate permission modes,
or execute tools; Raygent decides what the returned feedback means.

`RTUIR-010` is implemented as product-shell polish over the stable product
object key contract from RTUIR-009. It improves session/object switching,
inspector ergonomics, safe search/filter refinement, and visible action flows
without changing Raygent's runtime ownership. Richer runtime-backed
artifact/search surfaces and real session discovery remain candidate follow-up
groups, but they should start with a fresh Raygent SDK/API check instead of
adding a TUI-owned artifact store, raw search engine, daemon, or socket
transport.
