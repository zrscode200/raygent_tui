# Raygent Runtime Adapter Contract

This document describes the first real Raygent TUI adapter direction. The
existing demo runtime is a proof-of-life fixture only; its model names and CLI
shape are not authoritative.

Raygent owns runtime truth. Raygent TUI reads Raygent facts through adapters and
turns them into operator views.

## Current Wave Status

The replay/discovery foundation wave, first live observation spike, and
operator decision flow V0 are complete:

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
- `raygent-tui control` now exposes a permission/autonomy center over those
  seams: pending and recent permission asks become selectable inspector queue
  rows, Raygent-shaped suggestions become safe modal choices, live attention
  state is summarized in the cockpit pulse, and goal lifecycle facts render in
  a status-only Goals inspector.

This foundation does not attach to a daemon, mutate Raygent state, execute real
tools, or bypass permission policy. Rich has been adopted for enhanced CLI
rendering and Textual for the interactive TUI surface, including workspace
home, session review, live SDK screens, and the control cockpit.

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
- runtime handles such as `output_dir` and `transcript_path` when Raygent
  exposes them;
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

`SDKSessionAdapter` still does not create a provider, read credentials, select
models, run network calls, start a daemon, execute tools itself, or bypass
Raygent permission policy. `create_raygent_sdk_session(...)` can assemble a
session only when the caller supplies Raygent-compatible provider/config
objects; if `raygent_harness` is unavailable, it raises a clear optional SDK
availability error. A future CLI/TUI attach command should only expose real
operator control after provider/auth/dependency policy is explicit.

The optional `sdk-smoke` dependency group points to the sibling stable Raygent
checkout at `../raygent` for local integration checks. Those tests use a fake
model provider, `tools="none"`, and `context="none"`; they prove the real SDK
factory/session contract without network calls, credentials, daemon transport,
or real tool execution.

## Live SDK Console V0

`raygent-tui live-sdk` is the first real local SDK control surface. It opens a
Textual screen, creates a Raygent SDK session through
`create_raygent_sdk_session(...)`, runs an initial prompt, streams SDK messages
into the operator timeline as they arrive, accepts follow-up prompts after each
turn finishes, and delegates abort/close to the Raygent session.

The V0 command requires explicit operator inputs:

```sh
raygent-tui live-sdk \
  --provider my_provider:build_provider \
  --model demo-model \
  --prompt "Inspect this project" \
  --cwd .
```

The provider import must resolve to a Raygent `ModelProvider` instance or a
zero-argument factory/class returning one. Provider profiles can supply a
default optional factory path; `--provider` remains the explicit override for
operator-owned providers. Raygent TUI does not install provider SDK packages,
discover endpoints, own account policy, bypass permission policy, or execute
tools itself. Built-in optional factories lazily create SDK clients only when
selected and only from explicit environment credentials. The working directory
is required so project-context runs do not silently attach to whatever process
cwd happened to launch the TUI.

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

Example profile-default launch:

```sh
raygent-tui live-sdk \
  --provider-profile deepseek \
  --prompt "Inspect this project" \
  --cwd .
```

Example explicit override:

```sh
raygent-tui live-sdk \
  --provider my_deepseek:build_provider \
  --provider-profile deepseek \
  --prompt "Inspect this project" \
  --cwd .
```

The supported provider object is structural: it must expose `complete(...)`,
`stream(...)`, `count_tokens(...)`, `resolve_model(...)`, `model_info(...)`,
and `classify_error(...)` with Raygent-compatible behavior. The import target
may be an already-created provider, a provider class, or a zero-argument
factory. `examples/live_sdk_fake_provider.py` is a no-network example operators
can copy for local smoke usage:

```sh
uv sync --group sdk-smoke --python .venv/bin/python
.venv/bin/python -m raygent_tui live-sdk \
  --provider examples.live_sdk_fake_provider:build_provider \
  --model demo-model \
  --prompt "Say hello" \
  --cwd . \
  --tools none \
  --context none
```

`raygent_harness` is still optional for replay/demo workflows and required only
when creating a real SDK session or running the optional SDK smoke tests. The
TUI does not vendor Raygent, make provider SDKs core dependencies, or own credential
configuration.

V0 keeps the runtime boundary conservative:

- `--tools none` is the default and installs no SDK-owned tools.
- `--tools file` and `--tools project` forward Raygent SDK-owned tool profiles
  into `create_raygent_sdk_session(...)`.
- `--enable-bash` is accepted only with `--tools project`; Bash remains off by
  default.
- `--context` can select `none`, `environment`, or `project`.
- non-`none` tool profiles install `OperatorPermissionDecisionFlow` as the SDK
  `permission_handler`.
- Raygent permission asks open modal `PermissionDecisionDialog` prompts inside
  the live SDK screen, and allow/deny decisions are returned to Raygent.
- `--permission-mode` accepts `default`, `acceptEdits`, `dontAsk`, and `plan`;
  `bypassPermissions` is not exposed by this TUI command.
- follow-up prompts run in the same attached SDK session and keep previous
  timeline rows visible.
- abort maps to `SDKAttachedSession.abort()`;
- an aborted turn closes the attached SDK session clearly because Raygent's
  current abort signal is session-scoped.
- screen exit closes the SDK session through `SDKAttachedSession.close(...)`;
- the default inspector shows safe runtime facts only: session id, factory mode,
  config style, provider profile/import, model, cwd when available, output dir,
  transcript path, closed state, tool/context profile, permissions,
  persistence, memory/coordinator presence, observability, task count, and
  decision count.
- the TUI still does not create provider clients, read credentials, bypass
  permission policy, execute tools directly, or expose raw payloads in the
  default inspector.

## Embedded Control Workspace

`raygent-tui control` is the power-user control surface built on the same
adapter boundary. It starts from transcript discovery, groups sessions by repo,
sorts recent work first, and renders a chat-first operator cockpit with:

- a repo-grouped session rail with compact state badges and mouse selection;
- a live pulse for run state, selected repo/session, provider/model, and
  permission-wait count;
- a chat-forward conversation center where `You` and `Raygent` messages stay
  primary;
- compact activity timelines under assistant answers for tool calls, permission
  waits, agent-loop/reasoning summaries, artifacts, and runtime status events;
- a collapsed-by-default selected-object inspector wedge with sections for
  Events, Reasoning / Agent Loop, Goals, Permissions, Tools, and Artifacts;
- a quiet command deck that expands only when opened, while the composer
  remains prompt-first and still supports slash commands plus metadata-only
  model profile selection;
- a settings drawer with a Provider selector backed by the same profile
  metadata as `/model`, plus safe tools/context/permission mode controls.

Unlike the raw `live-sdk` screen, the control workspace can host a live SDK run
in place. A normal composer prompt starts a `LiveSDKController` when a provider
profile and repo context are selected. The existing control layout remains
available while the run is active:

- follow-up prompts reuse the same attached Raygent SDK session;
- visible conversation turns preserve user prompt history and assistant output;
- activity chips and selected-object details are built through the same
  `ControlObjectSpine` used for replay sessions and live snapshots;
- live status is shown in the workspace live pulse rather than only in a modal
  screen;
- stale live-position state surfaces as a mouse-selectable Jump to live
  affordance;
- `/abort` and the Abort command delegate to Raygent's `abort()` through the
  attached session wrapper;
- pending permission asks open the permission inspector/status before the
  allow/deny modal is answered;
- pending asks and recent decisions render as selectable inspector queue rows
  with safe tool name, scope, input-summary, and decision/status copy;
- recent permission decisions remain visible after resolution;
- Raygent goal events route to a Goals inspector section with status,
  continuation, terminal state, token usage/budget, blocked counts, latest
  event, artifact refs, and safe metadata where available.

The control workspace still does not own runtime policy. Provider profiles are
metadata and factory defaults; provider construction still happens only through
explicit optional factories or operator imports. The settings Provider selector
and `/model` command update the same persisted profile metadata and
model-settings summary; neither path reads credentials, creates SDK clients, or
changes account policy inside the TUI. Tools, context, permission modes, abort,
close, transcript/output handles, and yielded SDK events remain Raygent-owned.
The TUI only renders state, asks the operator for supported permission
decisions, and returns Raygent-shaped decisions through the installed permission
handler.

The cockpit live pulse uses one attention model for permission waits, failed
runs, abort requested/aborted runs, completed runs, running state, ready state,
and stale-scroll Jump to live state. It is an in-workspace status surface only:
it does not send OS/global notifications, start background daemons, or create
external alert channels.

Raygent-provided permission suggestions are exposed conservatively. Allow and
deny remain baseline choices. Supported suggestions can carry rule updates,
permission-mode changes, or working-directory updates back as
Raygent-compatible accept feedback; unsupported suggestions are displayed as
staged/disabled options instead of being treated as allow. Any suggestion that
would expose `bypassPermissions` is filtered out before operator rendering.

Goal actions are explicitly staged. `/goal` and selected-goal action status
copy report that pause/resume/cancel are disabled until the attached TUI
session exposes a stable Raygent-owned `GoalRuntime` handle. The control
workspace does not create a shadow goal runtime, parse product goal commands,
or decide continuation policy.

The control inspector deliberately avoids raw payload display by default.
Structured tool input/output and permission debug payload values are summarized
by shape instead of value. This preserves enough operator context to understand
what kind of request is pending without exposing file contents, prompt payloads,
provider payloads, or raw tool input values in the main workspace.
Artifact details follow the same rule: artifact metadata is summarized, while
raw artifact content remains outside the default inspector text.
Artifact, diff, test-result, lint-result, and task-output metadata can be
promoted into the `ControlObjectSpine` as first-class artifact objects when
Raygent-shaped stream events expose safe scalar fields. The Artifacts inspector
shows owner, status, path or URI, diff counts, test/lint counts, and remaining
safe metadata. It does not dereference artifact URIs or read raw artifact files.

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

- the control workspace is local-process SDK attach, not a daemon/socket client;
- search remains staged until its backing runtime/product surface is wired;
- goal action commands are status-only until a stable attached `GoalRuntime`
  handle is available;
- the raw `raygent-tui live-sdk` command remains the fallback for inspecting the
  lower-level live SDK screen directly.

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

The next product steps are richer runtime-backed artifact/search surfaces,
session discovery when Raygent exposes a stable index, and eventually more
Raygent-owned runtime handles in the operator cockpit once their SDK surfaces
stabilize. Goal runner controls remain parked until a stable attached
`GoalRuntime` handle or equivalent SDK/factory seam exists. Daemon or socket
transport should still wait until the local control workspace proves which
facts and actions must cross a process boundary.
