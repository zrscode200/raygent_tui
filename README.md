# Raygent TUI

Raygent TUI is a separate operator surface for the Raygent headless agent
harness. The goal is not to turn Raygent into a product UI. The goal is to give
humans a terminal console for long-term work while Raygent remains a reusable
runtime for scripts, daemons, web UIs, evals, and tests.

## Current Wave

This branch is `epic/renewed`. RTUIR-001 intentionally removed the old
interactive Textual product layer so the renewed product surface can be rebuilt
without preserving the previous cockpit assumptions. The old UI remains
recoverable from earlier branch history; it is not a compatibility target on
this branch.

The repo keeps the useful Raygent-facing foundation:

- a typed runtime-client protocol;
- a deterministic demo runtime;
- a replay adapter for Raygent-shaped transcript JSONL;
- a transcript review CLI for a single Raygent transcript file;
- a transcript directory scanner for Raygent's current `.raygent/transcripts`
  layout;
- a live in-process observation adapter spike for fake Raygent SDK/query events;
- an operator permission decision handler over Raygent's `PermissionHandler`
  seam;
- text renderers for an operator console, session review, and discovered
  sessions;
- a RaygentFactory-first runtime builder with `create_raygent(...)` fallback;
- TUI-side runtime/provider profile metadata for operator display;
- optional lazy provider factories for DeepSeek, OpenAI, and Anthropic;
- safe artifact/replay export summaries for sessions and selected artifacts,
  including diff/test/lint metadata without reading raw artifact content by
  default;
- a renewed product contract under `raygent_tui.product` with typed
  gateway/product events, operator commands, diagnostic log isolation, and
  deterministic fake gateway fixtures for the next UI wave;
- a renewed live SDK attach path that maps a local Raygent SDK session through
  `LiveSDKController` and `ProductLiveGateway` into the product shell;
- a safe runtime-handle snapshot over attached Raygent SDK sessions, exposing
  scalar capability facts such as transcript/task-output stores,
  observability, abort event, goal runtime, cwd, output path, and task count
  without leaking raw Raygent handles;
- a hardened live operator loop with nonblocking prompt submit, `/refresh`,
  `/abort`, safe rendered-state search/reset, and explicit allow/deny
  permission decisions through Raygent's permission handler seam;
- explicit live runtime-service commands for `/transcript search <query>` and
  `/task-output inspect <task-id|selected>` over attached Raygent-owned
  transcript/task-output handles;
- runtime identity descriptor integration over Raygent's
  `raygent_harness.services.runtime_identity` snapshot helpers, mapping safe
  descriptor/provenance/lifecycle facts into existing product rows and
  inspector details without treating Raygent refs as TUI action capabilities;
- descriptor-backed artifact catalog rows and catalog group summaries that make
  runtime identity, ownership, lifecycle, bounded task-output facts, and
  descriptor-backed versus fallback source visible through safe product search
  and inspector details;
- session continuity rows and recovery descriptor surfacing that make live,
  replayable, recoverable, and descriptor-backed session facts visible without
  running Raygent recovery or owning runtime lifecycle truth;
- rich turn-flow rows that attach supplied per-turn tool, permission, artifact,
  kernel-event, and task-output summaries to assistant progress as selectable
  safe agent-loop details, with response boxes, bounded user previews, and
  turn-boundary markers without guessing lineage or rendering raw payload
  bodies;
- composer overlay command-palette rows for model, session, search, artifact,
  permission, and selected-object operations, routed through existing local
  command/action paths;
- a Raygent TUI visual-system layer with frozen semantic theme tokens,
  generated Textual CSS, compact/roomy terminal hooks, and ASCII-safe fallback
  policy for shell chrome and long labels;
- product-grade mounted visual QA for the renewed shell across fake,
  replay/control, and live-like states, including desktop and narrow terminal
  sizes, long streaming conversations, jump-to-live behavior, compact overlay
  density, and resize-safe composer preservation;
- productized live workspace rows, visible live controls, clearer
  permission-decision details, and live/replay/demo workspace framing in the
  renewed shell;
- product-owned goal commands/events over Raygent's opt-in
  `session.handles.goal_runtime` handle, with Raygent still owning goal
  lifecycle, store state, continuation, tools, and context;
- a product replay-gateway adapter that maps replay sessions, discovered
  transcript sessions, safe export summaries, and artifact summaries into the
  product contract without reading raw artifact files or artifact URIs;
- stable product-object navigation, selected-object inspector summaries, and
  safe search-result flows in the renewed shell;
- runtime API and design notes for the renewed Raygent adapter/product boundary.

When stdout is a terminal, `status`, `review`, and `sessions` use Rich-enhanced
formatting with colors, tables, and panels. Piped or redirected output falls
back to plain text automatically.

The first renewed interactive shell is available through the fake product
gateway and read-only replay workspace. `tui` opens the deterministic fake
event stream; `control` opens the same renewed product app frame, feeds
session-discovery events from a Raygent transcript directory, and can open a
selected replay session by id:

```sh
.venv/bin/python -m raygent_tui tui path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui control --base-dir path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui control --base-dir path/to/.raygent/transcripts --session-id session-123
```

This shell renders the RTUIR-001B product contract through the renewed
conversation-first Textual surface. The default mounted shape is a compact
one-line status strip, dominant selectable conversation scrollback, and a composer dock
around a multiline `#composer` TextArea. Selected details, search matches, and
overlay commands stay hidden until explicitly opened, then render in a
prompt-adjacent panel above the composer with a local title, context class, and
clickable `/panel close` affordance. Message rows carry visible user/Raygent
streaming, complete, failed, and cancelled rhythm. Submitted user messages
render as bounded prompt previews, assistant messages render as response boxes,
and supplied turn activity renders as safe agent-loop rows with tool progress,
reasoning-preview summaries from public kernel/activity facts, and explicit
turn-boundary markers. The composer dock adds short live/replay placeholders,
context-aware status, overlay hook chips for model, session, search, artifact,
permission, and selected-object groups, plus prompt-local `Send` and `Clear`
buttons so multiline text stays composer text until the operator explicitly
submits it.
RTUIR-002A made the app frame reusable with explicit product events or prebuilt
shell state; RTUIR-002B feeds safe replay-discovery events into that frame.
RTUIR-002C adds an internal command-runner seam for fake-gateway prompt submit
and abort event flow. It does not attach to Raygent or create provider/session
clients yet. RTUIR-002D adds safe selected-object details for sessions,
messages, tools, permissions, artifacts, status notices, errors, and
diagnostics. These details use product summaries only; they do not read raw
artifact bodies or show hidden model reasoning. RTUIR-003A opens selected
replay sessions through the replay adapter and product mapper while keeping
missing or unreadable sessions as safe status/diagnostic events. RTUIR-003B
makes rendered session, transcript, and activity rows selectable in the renewed
Textual app, with clicks updating details through stable product object ids.
RTUIR-003C adds safe search/filter read models over already-rendered shell
state. Search does not inspect raw payloads, raw artifact bodies, unsafe
metadata, hidden reasoning, or credential-like values. RTUIR-003D adds
replay-only shell command actions for `/sessions`, `/search <query>`, `/export`,
and `/reset`; selected-object export emits safe detail payloads.
RTUIR-004 reconnects live prompt submit and abort through `live-sdk`.
RTUIR-005 hardens that live loop with nonblocking prompt submit, `/refresh`,
live `/search` and `/reset`, selectable permission details, `/allow` and
`/deny`, and composer `/goal` commands over Raygent's attached goal runtime.
RTUIR-006A-D productizes the live workspace surface: live SDK snapshots now
render a first-class live workspace row with repo/cwd, provider/model,
capabilities, and status; the shell shows visible Controls for refresh, reset,
abort, selected allow/deny, and goal status when those capabilities are
available; permission details show pending/resolved state, affected scope,
stable choices, and action hints; and the status/composer context distinguishes
demo, live SDK, replay discovery, and opened replay workspaces without
restoring header/footer chrome. These controls still route through the existing
product command runner and gateway seams. They do not add provider clients,
credential reads, direct tool execution, permission-policy mutation,
transcript persistence, daemon transport, or TUI-owned goal lifecycle.
RTUIR-007 adds the runtime-backed session/index and artifact layer: live,
discovered replay, opened replay, and export summary sessions share safe
`SessionRow` metadata; replay-open handoff commands are copyable without
launching subprocesses; safe `ArtifactRow` objects support rendered-state
search and summary export; and compound credential-like metadata keys such as
`access_token` are filtered before inspector, search, and export surfaces.
RTUIR-008 promotes long-horizon runtime objects into the renewed shell:
`GoalRow` entries merge goal status updates, `RuntimeObjectEvent` feeds safe
`TaskRow` and `WorkerRow` read models, live Raygent goal `pending_task_ids`
and replay/live task summaries can surface task rows, and selected live goal
rows expose visible actions through existing `/goal ...` commands. Task and
worker rows intentionally show disabled lifecycle affordances until Raygent
exposes runtime-owned task/worker action seams.
RTUIR-009 hardens product object identity for the renewed shell. Rows, object
details, search matches, selected state, Textual click targets, selected
permission/goal actions, and artifact export use stable product object keys
internally so same display ids from different sessions or object kinds do not
collapse. Display ids remain readable in the UI and public event payloads, and
the key format is a Raygent TUI product-layer concern rather than a Raygent
kernel object reference.
RTUIR-010 adds operator workspace navigation over that identity contract. The
shell now exposes a compact object list plus local `/objects` and
`/select <object-key|unique-display-id>` commands. Stable product keys select
exact objects; display-id selection is only a convenience when the id is
unique, and ambiguous display ids return an error. Selected-object inspector
summaries show compact safe facts such as kind, id, key, session, state, and
command context while preserving the safe detail lines underneath. Safe search
now renders selectable match rows and a local `/matches` summary command, all
from rendered shell state rather than raw transcripts, artifact bodies,
provider payloads, or hidden reasoning. These local commands also stay local in
`live-sdk`; they are not sent to Raygent as prompts.
RTUIR-011 aligns the product layer with Raygent's public runtime service
surfaces. Attached SDK sessions now publish safe runtime capability metadata
from `session.handles`; bounded Raygent transcript search results can become
status, diagnostic, and selectable activity rows; Raygent task-output
references can become metadata-only artifact rows with optional bounded,
redacted previews; and Raygent kernel-event callbacks can become safe
observability activity rows. These are product facts over Raygent-owned
runtime services, not a TUI-owned session registry, transcript store,
task-output store, artifact store, daemon, or runtime event schema.
RTUIR-012 turns those service facts into explicit live workflows:
`/refresh` drains newly observed Raygent kernel callbacks into safe activity
rows; `/transcript search <query>` runs bounded search only when the attached
session exposes a Raygent transcript store and scope; and
`/task-output inspect <task-id|selected>` reads a capped tail from the attached
Raygent task-output store and maps it back to safe `task_output` artifact/task
metadata. `/search` remains local rendered-state filtering, and none of these
commands create a TUI-owned store, daemon, session registry, raw-output pane,
or runtime lifecycle action.
RTUIR-013 consumes Raygent's runtime identity descriptor layer. When an
attached session exposes `raygent_harness.services.runtime_identity`, the TUI
builds a bounded optional snapshot summary, maps descriptor records into the
existing session/task/goal/artifact/task-output/event product rows, and renders
compact runtime identity, lifecycle, and provenance facts in selected-object
details. Raygent owns descriptor construction, object references, lifecycle
truth, transcript/task-output stores, and recovery semantics. Raygent TUI owns
product keys, grouping, display labels, search ranking, and operator
navigation. Descriptor refs remain provenance metadata only; they are not
permission tokens, store handles, resume handles, or action capabilities.
RTUIR-014 deepens the descriptor-backed artifact/search/catalog surface.
`ArtifactCatalogRow` summarizes each safe artifact row with catalog facets such
as descriptor type, source, owner, lifecycle, path/URI presence, store kind, and
bounded task-output byte/range facts. `CatalogGroupRow` summarizes the current
in-memory session, task, and artifact groups from rendered product state. Search
and object navigation use those catalog summaries, and fallback artifacts are
explicitly labeled as product fallback rows when no runtime identity descriptor
is available. This remains a TUI-owned read model over existing product rows; it
does not scan Raygent stores, read artifact bodies, dereference URIs, persist a
catalog database, or treat descriptor refs as action authority.
RTUIR-015 adds session continuity and recovery handoff read models. Exported
`SessionContinuityRow` values summarize safe `SessionRow` metadata such as
source, status, transcript-path presence, runtime-identity support, warning
counts, sidechain hints, recovery counts, and replay-open availability.
Runtime identity `recovery` descriptors become safe session metadata and
selected-session detail lines when Raygent supplies them, but the TUI does not
invoke recovery, read stores, expose raw paths, or claim lifecycle authority.
`/open <session-id|selected>` remains the replay-open handoff and returns a
copyable `raygent-tui control --base-dir ... --session-id ...` command only
when a transcript path is already present in safe session metadata.
`/resume <session-id|selected>` is intentionally a non-executing product
handoff: it reports that Raygent resume is not attached in the shell and shows
safe recovery counts such as warnings, restored routes, task-output statuses,
and improvement-chain status. It stays local in live shells and is not sent to
Raygent as a prompt or gateway command.
RTUIR-017 adds turn trails for assistant progress. `TranscriptRow` and
`ActivityRow` preserve supplied session/turn attachment facts, and exported
`TurnTrailItem` / `TurnTrailRow` summaries group only by supplied session id
and turn id. The shell renders collapsed `.turn-trail` summaries beneath the
latest assistant message for a turn, and selecting one opens a prompt-adjacent
detail panel with bounded session, turn, message count, item count, and safe
item source/label/detail lines. Unscoped activity remains ordinary activity
rather than guessed assistant lineage. Trail details are product summaries
only; they do not expose hidden reasoning, raw tool payloads, raw
artifact/task-output bodies, Raygent store reads, or runtime authority.
RTUIR-018 turns the composer overlay chips into selectable command-palette
groups. Palette rows expose safe labels, descriptions, command text,
enabled/disabled state, and selected/current markers. Enabled rows route
through existing local composer commands or selected-object action commands;
disabled or commandless rows are explanatory and inert. The model overlay lists
metadata-only provider profiles and uses local `/model` / `/model <profile>`
preferences without reading credentials, creating provider clients, or changing
an already attached Raygent session. Session, search, artifact, permission, and
selected-object overlays expose bounded direct rows over `/select`, `/matches`,
`/artifacts`, `/export`, `/allow`, `/deny`, and selected action paths. Direct
live permission allow/deny rows appear only when the shell has an attached live
command runner plus permission-decision capability.
RTUIR-019 defines the Raygent TUI visual-system contract for this renewed
shell. `RaygentThemeColors`, `RaygentProductTheme`, and
`RaygentTerminalFallbackPolicy` provide frozen semantic tokens for surfaces,
roles, statuses, composer context, overlay groups, palette rows, focus,
selection, and terminal-safe fallback text. RTUIR-022F extends that contract
with `RaygentTerminalSkin`, `RaygentSkinColors`, `RAYGENT_DEFAULT_SKIN`, and
`RAYGENT_BUILTIN_SKINS`: product-owned prompt symbols, response labels, status
strip colors, completion menu colors, spinner words, tool prefixes, and
built-in Raygent palettes. `raygent_product_css(...)` generates the shell CSS
from those tokens, including message, turn-trail, composer, overlay,
prompt-panel, completion, status-strip, compact, and roomy terminal hooks.
Long shell chrome, palette/search labels, message role labels, and turn-trail
summaries are bounded with ASCII fallback strings, while message bodies and
exact inspector facts/details remain visible for operator copyability. This is
a product visual layer only: it does not add provider clients, credential
reads, network calls, new gateway commands, runtime lifecycle ownership,
permission-policy changes, Raygent SDK behavior changes, Raygent source edits,
terminal probing, user-loaded skin files, Hermes branding/glyphs, or a
required Nerd Font/private-use glyph dependency.
RTUIR-020 hardens that renewed shell with product-grade mounted visual QA and
polish. Tests now mount fake, replay/search, selected replay artifact, and
live-like permission states at desktop `(120, 36)` and narrow `(64, 18)`
Textual sizes. Long streaming conversations preserve the conversation-first
hierarchy, visible Raygent/user rhythm, attached turn trails, and local
follow-live behavior. `Jump to live` is a product-local affordance and command:
it resumes local scroll-follow state without submitting prompts, dispatching a
gateway command, or mutating Raygent runtime state. Compact/roomy terminal
frame classes are selected from Textual viewport width; at 80 columns or
narrower the shell uses compact overlay/palette density, focusable/clickable
rows, ASCII fallback labels, and in-place resize updates that preserve composer
input state. This QA layer uses mounted structure/state assertions rather than
screenshots or pixel checks, and it still does not add terminal probing,
provider clients, credential reads, network calls, new runtime authority,
permission-policy changes, Raygent source edits, or raw hidden-content
rendering.
RTUIR-021 resets the remaining terminal layout silhouette toward a
scrollback-first Hermes-style shell. The app-owned header/footer/hotkey chrome,
old `#workspace`, persistent `#secondary-shelf`, and peer activity/inspector
regions stay absent. Turn trails now render as `.turn-flow` rows under the
assistant answer with source/tone-driven labels such as `Agent work` or
`Permission waiting`. Prompt-adjacent panels remain transient and local:
panel close, search, jump-live, selected actions, and permission decisions
remain product-visible command results rather than injected Raygent transcript
messages.
RTUIR-022A starts the Hermes function/feel translation by replacing the
single-line composer posture with a multiline TextArea prompt stack. The
visible `Send` button submits through the existing product command runner,
`Clear` resets only the local composer, and ordinary text or newlines do not
trigger app-wide actions.
RTUIR-022B adds a central product command registry for the renewed shell.
`/help` and `/commands` render bounded local help from that registry, staged
Hermes-style commands such as `/tools` and `/skills` are visible but disabled
with Raygent-boundary reasons, and unknown slash-looking input stays a local
product error instead of being submitted to live Raygent as a prompt. When the
composer starts with `/`, the prompt stack can show mouse-selectable completion
rows that seed composer text without executing commands or adding app-wide
hotkeys.
RTUIR-022C turns the old two-line status block into a one-line Hermes-style
status strip. The strip keeps Raygent identity, live/replay mode, workspace or
session context, repo/cwd label, provider/model or preferred provider, current
status, permission waits, supplied usage/context facts, and attached
capabilities visible in bounded form. It derives only from product state and
Raygent-supplied safe facts; it does not create provider clients, read
credentials, invent usage counts, expand raw paths, or mutate Raygent runtime
state.
RTUIR-022D adds Hermes-style prompt-adjacent decision panels. The model overlay
now renders as a model picker with current/preferred markers and local-only
`/model <profile>` choices. Selected pending permissions render as bounded
decision panels with visible Allow/Deny rows that use only the existing
`/allow selected` and `/deny selected` paths when a live permission runner is
attached; without that runner, the rows are disabled and explanatory. Approval
requests and staged slash-confirm/clarify-style commands render as visible
non-executing panels until Raygent exposes a stable decision seam. Setup and
secret warnings are copy-only hints around local `.env` or process-env setup;
the TUI does not read, write, collect, or display secret values.
RTUIR-022E adds Hermes-inspired streaming transcript richness. The renewed
shell now renders submitted user previews, assistant response boxes, safe
agent-loop/reasoning-preview rows from already admitted public summaries, tool
progress rows with duration when supplied, and turn-boundary/interrupted
markers. Long lines and markdown-table-like content are bounded for terminal
fit. The TUI still does not expose hidden reasoning, raw tool output, raw
artifact/task-output bodies, provider clients, credentials, or new Raygent
runtime authority.
RTUIR-022F adds the Raygent-owned skin vocabulary behind that terminal feel.
The default prompt placeholder now includes the ASCII `raygent>` prompt symbol,
assistant/user labels and turn-flow labels come from `RaygentTerminalSkin`,
completion/status/prompt/response colors come from `RaygentSkinColors`, and
the product exports three built-in Raygent skins: focused dark, day/light, and
high-contrast. This translates Hermes' data-driven skin shape without copying
Hermes branding, glyphs, YAML/user-skin loading, provider stack, gateway, tool
emoji system, or runtime authority.
The `tui` transcript path is still accepted for command compatibility and
ignored by the fake-gateway shell.

`live-sdk` now opens the renewed product shell around a local Raygent SDK
session. It constructs `LiveSDKLaunchConfig`, creates the session through the
existing SDK attach helper, feeds an initial `ProductLiveGateway` snapshot into
the shell, and routes composer prompts plus `/refresh`, `/abort`, `/allow`,
`/deny`, `/help`, `/commands`, `/model`, `/objects`, `/matches`, `/select`,
`/search`, `/transcript search <query>`, `/task-output inspect <task-id|selected>`,
`/resume`, `/reset`, and `/goal` through the live product layer. `/resume`
remains a local non-executing handoff command, and unknown slash commands are
not forwarded to Raygent:

```sh
.venv/bin/python -m raygent_tui live-sdk --provider my_provider:build_provider --model demo-model --prompt "Inspect this project" --cwd .
```

Goal runtime attach is explicit and opt-in:

```sh
.venv/bin/python -m raygent_tui live-sdk --provider my_provider:build_provider --model demo-model --enable-goal-runtime
```

When enabled, the TUI passes Raygent's `RaygentGoalRuntimeOptions` through the
SDK factory path and exposes product `goal.action`, `goal.status`, and
`goal.event` records only if the attached session has
`session.handles.goal_runtime`. `/goal status`, `/goal start <objective>`,
`/goal resume <id> [reason]`, `/goal pause [reason]`,
`/goal cancel <id> [reason]`, and bounded `/goal run --max N` are
product-layer commands over the attached Raygent runtime handle. They do not
make the TUI a second goal lifecycle owner and they do not add a product
`/goal` parser to Raygent core.
When a live goal exposes pending task ids, the renewed shell renders them as
safe task rows. Selecting a goal can reveal visible resume, pause, cancel, and
bounded-run affordances. Resume/cancel target the selected goal id, while
pause/run stay scoped to the active Raygent goal runtime; selecting a task or
worker only explains that Raygent has not exposed a runtime-owned action seam
yet.
When the attached Raygent SDK session exposes runtime handles, `live-sdk`
surfaces their presence as safe metadata and capability labels such as
`runtime.handle.transcript`, `runtime.handle.task_output`,
`runtime.handle.observability`, `runtime.handle.abort_event`, and
`runtime.handle.goal_runtime`. These labels report what Raygent exposed; they
do not grant new TUI-owned actions or expose raw store/handle objects.

The RTUIR-001E replay-gateway adapter is also available for the renewed product
layer: it translates `OperatorSession`, transcript discovery rows, safe session
export payloads, and artifact summaries into the same product event stream.
Artifact summaries carry only safe scalar metadata, path/URI references, and
counts/status fields; raw bodies, prompts, inputs, outputs, payloads,
credentials, tokens, and API keys are excluded.
RTUIR-011 extends that replay-side contract for public Raygent services:
`TranscriptSearchService` results map to safe search activity and diagnostics,
and `TaskOutputReference` plus bounded read-result data can map to
`task_output` artifact metadata. The default product surface still does not
render raw task-output bodies or search raw transcript payloads. RTUIR-012
uses those same mappers from `live-sdk` commands only when the attached
Raygent session exposes the required handles.
RTUIR-013 adds Raygent runtime identity descriptor consumption on top of those
service seams. `RuntimeIdentitySnapshotSummary` is lazy and optional, so older
or fake sessions still use runtime-handle metadata. Descriptor records are
bounded, scalar, and filtered before entering product rows. The inspector shows
runtime identity/provenance/lifecycle facts as readable detail lines, while
raw paths, transcript bodies, task-output bodies, tool input/output, provider
objects, store objects, credential-like values, and descriptor metadata bodies
remain outside default rendering.
RTUIR-014 builds a safe artifact catalog read model on top of those descriptor
facts. Descriptor-backed artifacts and task-output rows can expose compact
catalog facets, search excerpts, and selected-object detail lines; legacy or
descriptor-unavailable artifacts keep fallback catalog rows with source labels
such as `source:fallback` and `descriptor:unavailable`. Catalog grouping is
derived from the current `ProductShellState` only and stays in memory.

The remaining old interactive commands still return an explicit staged-state
message instead of launching the removed Textual UI:

```sh
.venv/bin/python -m raygent_tui live
.venv/bin/python -m raygent_tui decisions
```

The product contract underneath the shell remains UI-framework independent. It
models transcript events, live activity, permission/approval prompts,
artifacts, status notices, errors, and diagnostic gateway logs separately from
operator commands such as prompt submission, abort, goal actions, permission
decisions, session resume, object selection, summary export, and model/profile
metadata changes. The contract does not import Raygent, Textual, provider
SDKs, or credentials.

The adapter modules for live Raygent SDK attach remain conservative. Provider
imports must resolve to a Raygent `ModelProvider` instance, class, or
zero-argument factory.
`--provider-profile custom` requires an explicit `--model` and `--provider`.
`--provider-profile deepseek`, `openai`, and `anthropic` supply default model
and provider-factory imports for code paths that call the adapter directly:

| Profile | Default provider | Credential | SDK package |
| --- | --- | --- | --- |
| `deepseek` | `raygent_tui.providers.deepseek:build_provider` | `DEEPSEEK_API_KEY` | `anthropic` |
| `openai` | `raygent_tui.providers.openai:build_provider` | `OPENAI_API_KEY` | `openai` |
| `anthropic` | `raygent_tui.providers.anthropic:build_provider` | `ANTHROPIC_API_KEY` | `anthropic` |

The provider factories read credentials from an explicit factory argument, the
process environment, or the repo-local `.env` file. Copy `.env.example` to
`.env` and fill in only the providers you use; `.env` is ignored by git.

The DeepSeek factory uses DeepSeek's Anthropic-compatible endpoint and default
model `deepseek-v4-flash`. OpenAI defaults to `gpt-5.5`; Anthropic defaults to
`claude-sonnet-4-6`. The renewed CLI constructs those clients only when the
operator launches `live-sdk` with a matching provider profile or explicit
provider import; replay/help/core import paths still do not read credentials or
create provider clients.

For a no-network local SDK smoke run, install the optional local SDK group and
use the copyable fake provider through the test suite:

```sh
uv sync --group sdk-smoke --python .venv/bin/python
.venv/bin/python -B -m unittest tests.test_sdk_integration
```

`raygent_harness` remains an optional local SDK dependency for real attach and
smoke tests. Raygent TUI does not vendor Raygent and does not make provider
SDKs part of the core install; operators install `openai` and/or `anthropic` in
their own environment when moving beyond the fake provider.

The replay/discovery commands can run before a Raygent daemon/API exists:

```sh
.venv/bin/python -m raygent_tui status
.venv/bin/python -m raygent_tui events --json
.venv/bin/python -m raygent_tui review path/to/transcript.jsonl
.venv/bin/python -m raygent_tui sessions path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui export path/to/transcript.jsonl
.venv/bin/python -m raygent_tui export path/to/transcript.jsonl --artifact-id artifact-1 --output artifact.json
```

From a checkout before installing the package in editable mode:

```sh
PYTHONPATH=src .venv/bin/python -m raygent_tui status
PYTHONPATH=src .venv/bin/python -m raygent_tui review path/to/transcript.jsonl --debug
PYTHONPATH=src .venv/bin/python -m raygent_tui sessions path/to/.raygent/transcripts
PYTHONPATH=src .venv/bin/python -m raygent_tui export path/to/transcript.jsonl
```

## Development Environment

Use Python 3.12 through the repo-local virtual environment:

```sh
uv sync --python .venv/bin/python
.venv/bin/python -B -m unittest discover -s tests
```

To run the real local Raygent SDK smoke tests, keep the sibling stable Raygent
checkout at `../raygent` and include the optional smoke group:

```sh
uv sync --group sdk-smoke --python .venv/bin/python
.venv/bin/python -B -m unittest tests.test_sdk_integration
```

## Design Boundary

Raygent owns the runtime:

- model calls and provider abstractions;
- tool execution and permissions;
- memory, transcript persistence, replay, and compaction;
- task lifecycle, background agents, teammate routing, and remote seams;
- provider-neutral runtime events.

Raygent TUI owns the operator experience:

- workspace/session/objective navigation;
- timeline, task, worker, memory, decision, and artifact views;
- approval/rejection dialogs and pending-question flow;
- keymaps, layout, search, filters, and notifications;
- CLI commands for status, export, and replay.

See [docs/runtime-api.md](docs/runtime-api.md) for the intended adapter boundary.

## Roadmap

1. Complete the replay/discovery foundation. Done for V0.
2. Add a live in-process observation adapter over Raygent runtime events. Done
   as an adapter/test spike.
3. Add operator decision flow through Raygent-owned permission seams. Done for
   fake-backed V0.
4. Remove the old product layer on `epic/renewed`. Done for RTUIR-001A.
5. Define the renewed product/gateway contract from Raygent runtime facts and
   Hermes-style product references. Done for RTUIR-001B.
6. Rebuild richer TUI navigation for objectives, tasks, decisions, artifacts,
   and long-running workers on the renewed contract. RTUIR-002 completed the
   reusable app frame, replay-discovery rail, command-runner seam, and safe
   inspector detail models. RTUIR-003 completed replay workspace navigation:
   `control --session-id` opens selected replay sessions, rows are selectable,
   search/filtering is safe, and replay-only command actions cover sessions,
   search, selected-object export, and reset.
7. Add exports and replay tools for long-term work review. Safe session and
   artifact JSON summary export is available for replay transcripts, and
   RTUIR-001E maps those summaries into renewed product events. RTUIR-003 adds
   selected-object safe detail export inside the renewed shell; runtime-backed
   artifact stores remain future work.
8. Reconnect and harden local live Raygent execution through the renewed shell.
   Done for RTUIR-004/005: `live-sdk` launches the renewed product shell,
   composer prompts run nonblocking through `ProductLiveGateway`, `/refresh`
   polls live state, `/abort` delegates to Raygent, `/allow` and `/deny`
   resolve Raygent permission asks, and opt-in `/goal` commands map to
   Raygent's attached `GoalRuntime` handle.
9. Productize live sessions, runtime-backed search/artifacts, and
   goals/tasks/workers as first-class operator objects. Done for RTUIR-006
   through RTUIR-008: live workspace rows and controls are visible; session,
   artifact, and goal/task/worker read models are searchable and selectable;
   selected goal actions route through Raygent-owned goal runtime commands; and
   task/worker lifecycle controls remain disabled until Raygent exposes those
   seams.
10. Harden product object identity before further runtime-object expansion.
    Done for RTUIR-009: product rows, object details, search matches,
    selection, click targets, exports, and visible action targeting use stable
    TUI product-layer object keys internally while preserving readable display
    ids and public event compatibility.
11. Prepare the next renewed product group around operator workspace polish and
    object navigation. Done for RTUIR-010: `/objects`, `/select`, stable
    object navigation rows, selected-object inspector summaries, safe
    `/matches`, and visible search-result rows now build on the RTUIR-009
    product key contract. Deeper artifact/search APIs and real session
    discovery should still begin with a fresh Raygent SDK/API check rather than
    a TUI-owned store or daemon.
12. Align the renewed product layer with Raygent's public runtime service
    handles. Done for RTUIR-011: live sessions expose safe runtime-handle
    capability metadata, transcript search and task-output references map
    through bounded Raygent-shaped service results, and kernel events map to
    safe observability activity rows while Raygent keeps ownership of sessions,
    stores, callbacks, tools, tasks, goals, permissions, and continuation.
13. Turn runtime-service facts into explicit operator workflows. Done for
    RTUIR-012: live `/refresh` drains kernel callback observations,
    `/transcript search <query>` runs attached-session bounded transcript
    search, and `/task-output inspect <task-id|selected>` reads capped
    Raygent-owned task-output tails into safe artifact/task metadata.
14. Consume Raygent runtime identity descriptors as product facts. Done for
    RTUIR-013: live attached sessions can expose bounded descriptor snapshots;
    descriptor-backed session, task, goal, artifact/task-output, and event
    facts map into existing product rows; selected-object details show compact
    runtime identity/provenance/lifecycle facts; and `ProductObjectKey` remains
    the TUI navigation identity while Raygent `RuntimeObjectReference` values
    remain provenance metadata only.
15. Deepen descriptor-backed artifact, search, and catalog workflows. Done for
    RTUIR-014: artifact rows expose safe `ArtifactCatalogRow` facets,
    descriptor-backed versus fallback source labels, task-output bounds, and
    catalog-aware search/navigation summaries; `CatalogGroupRow` summarizes
    current sessions, tasks, and artifacts from in-memory product state without
    adding a TUI-owned store, raw search engine, or Raygent lifecycle authority.
16. Remove the v1/control-plane silhouette and establish the conversation shell.
    Done for RTUIR-016 and hardened by RTUIR-021: the default shell uses a
    one-line status strip, dominant selectable conversation rows, a terminal
    frame, a composer dock, and prompt-adjacent panels for opened details. This
    did not add Raygent source edits, provider/client construction, credential
    reads, network calls, runtime lifecycle ownership, raw body rendering,
    modal overlay behavior, daemon transport, or a stack change.
17. Attach progressive turn trails to assistant answers. Done for RTUIR-017:
    `TurnTrailItem` / `TurnTrailRow` preserve supplied turn attachment facts,
    collapsed `.turn-trail` summaries appear under assistant messages, and
    selected trail details open in the prompt-adjacent panel with bounded safe item
    facts. This does not expose hidden reasoning, raw tool/artifact/task-output
    bodies, unscoped activity lineage guesses, Raygent store reads, runtime
    lifecycle authority, provider/network calls, daemon transport, or a stack
    change.
18. Make composer overlays operational. Done for RTUIR-018: overlay chips open
    grouped command-palette rows for model/session/search/artifact/permission/
    selected operations, provider profile choices are metadata-only local
    `/model` preferences, and direct operation rows stay bounded and routed
    through existing local command/action paths. This does not add provider
    clients, credential reads, network calls, new gateway commands, runtime
    lifecycle ownership, raw body rendering, hidden reasoning exposure, daemon
    transport, Raygent source edits, or a stack change.
19. Define the renewed Raygent visual system and terminal fallback layer. Done
    for RTUIR-019: semantic theme tokens generate the product shell CSS,
    message/trail/composer/overlay/prompt-panel states share one visual contract,
    compact and roomy terminal hooks constrain layout, ASCII-safe fallbacks
    bound shell chrome and long labels, and exact inspector facts/details stay
    copyable. RTUIR-022F adds a Raygent-owned terminal skin vocabulary for
    prompt symbols, response labels, status/completion colors, spinner words,
    tool prefixes, and built-in palettes. This does not add command routing,
    provider/client construction, credential reads, network calls,
    permission-policy changes, runtime lifecycle ownership, Raygent SDK
    behavior changes, Raygent source edits, terminal probing, user skin loading,
    Hermes branding/glyph copying, or required special glyphs/fonts.
20. Harden the renewed shell with product-grade visual QA and polish. Done for
    RTUIR-020: mounted fake/replay/live-like fixtures cover desktop and narrow
    Textual sizes; long streaming conversations preserve role rhythm, turn
    trails, and follow-live behavior; jump-to-live remains local UI state;
    compact/roomy density is viewport-driven and resize-safe; compact overlays
    remain focusable, clickable, bounded, and ASCII-safe; and old peer
    dashboard regions stay absent. This does not add screenshots, pixel visual
    regression tooling, terminal probing, provider/client construction,
    credential reads, network calls, command/gateway authority expansion,
    runtime lifecycle ownership, permission-policy changes, Raygent source
    edits, raw body rendering, or hidden reasoning exposure.
21. Reset the terminal layout away from the v1 control-plane silhouette. Done
    for RTUIR-021: default header/footer/hotkey chrome, old `#workspace`,
    persistent `#secondary-shelf`, and peer dashboard regions stay absent;
    prompt-adjacent panels own temporary details, and turn trails read as
    assistant turn flow. RTUIR-022D then upgrades decision moments into
    Hermes-style prompt-adjacent panels for model choice, permission decisions,
    approval requests, setup hints, and staged slash confirmations. This does
    not add provider/client
    construction, credential reads, network/model calls, command/gateway
    authority expansion, runtime lifecycle ownership, permission-policy
    changes, Raygent source edits, raw body rendering, or hidden reasoning
    exposure.
22. Translate Hermes function and feel into Raygent-native terminal behavior.
    Done for RTUIR-022: the shell now has a multiline prompt stack, local
    command registry/help/completion, one-line live/replay status strip,
    prompt-adjacent decision panels, rich streaming transcript rhythm, and a
    Raygent-owned terminal skin vocabulary. This translates the product
    behavior, not Hermes code, branding, glyphs, provider stack, gateway,
    skills system, or hotkey model, and it does not add provider/client
    construction, credential reads, network/model calls, permission-policy
    changes, Raygent source edits, daemon ownership, raw body rendering, or
    hidden reasoning exposure.
