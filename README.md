# Raygent TUI

Raygent TUI is a separate operator surface for the Raygent headless agent
harness. The goal is not to turn Raygent into a product UI. The goal is to give
humans a terminal console for long-term work while Raygent remains a reusable
runtime for scripts, daemons, web UIs, evals, and tests.

## Current Wave

The replay/discovery foundation, live in-process observation spike, operator
decision flow V0, and RaygentFactory-backed live SDK console are complete. The
project uses a repo-local Python 3.12 virtual environment and keeps the runtime
boundary intentionally small:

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
- a basic CLI and Textual-backed TUI entrypoint for the interactive surface;
- a RaygentFactory-first runtime builder with `create_raygent(...)` fallback;
- TUI-side runtime/provider profile metadata for operator display;
- optional lazy provider factories for DeepSeek, OpenAI, and Anthropic;
- an embedded `raygent-tui control` operator cockpit with repo-grouped session
  rail, live pulse, chat-forward conversation center, mini activity timelines,
  selected-object inspector, composer command center, and in-place live SDK
  runs;
- a permission/autonomy center inside the control cockpit with pending/recent
  permission queue rows, safe Raygent-shaped suggestion choices, unified live
  attention states, and staged goal-status affordances;
- safe artifact/replay export summaries for sessions and selected artifacts,
  including diff/test/lint metadata without reading raw artifact content by
  default;
- runtime API and design notes for the real Raygent adapter.

When stdout is a terminal, `status`, `review`, and `sessions` use Rich-enhanced
formatting with colors, tables, and panels. Piped or redirected output falls
back to plain text automatically.

A Textual-based interactive TUI is available for workspace session browsing,
review, live mission-control demo, and a conservative real SDK live console:

```sh
.venv/bin/python -m raygent_tui tui path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui control --base-dir path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui live
.venv/bin/python -m raygent_tui live-sdk --provider my_provider:build_provider --model demo-model --prompt "Inspect this project" --cwd .
.venv/bin/python -m raygent_tui live-sdk --provider-profile deepseek --prompt "Inspect this project" --cwd .
```

The TUI shows a session list (workspace home) with keyboard navigation.
Press `o` to open a session review, `r` to refresh, `q` to quit.
Escape returns to the home screen from review.

`raygent-tui live` opens a fake-backed live mission-control demo with
streaming conversation, tool progress, task notifications, terminal
results, and permission denials — all from Raygent-shaped event data.

`raygent-tui control` opens the operator cockpit. It groups discovered sessions
by repo, sorts recent work first, keeps event logs and reasoning/runtime traces
out of the main chat, and can start a live Raygent SDK run inside the same
workspace. The center stays chat-forward: `You` and `Raygent` messages remain
primary, while tool calls, permission waits, compaction or agent-loop updates,
and artifact/status events appear as compact activity timeline chips under the
assistant answer. Selecting a chip opens the right inspector wedge and routes
details to Events, Agent Loop, Goals, Permissions, Tools, or Artifacts.
Goal events route to a Goals inspector section when Raygent transcripts expose
goal lifecycle data.

The inspector is collapsed by default so the chat remains the workspace. It
opens when the operator selects an activity chip, asks for details, opens the
event log, or a permission wait needs attention. The inspector can be closed
again from the wedge. The command deck is also quiet by default and expands
only when the operator opens Commands.

Select a provider profile either with `/model deepseek`, `/model openai`, or
`/model anthropic`, or by opening Settings and choosing a profile from the
Provider selector. The selector and slash command share the same metadata-only
profile state: they update the composer hint, model settings summary, and live
pulse, but they do not read credentials or construct provider clients by
themselves. Choose tools/context/permission mode in the same settings strip,
then submit a normal prompt in the composer. The composer remains prompt-first
but surfaces common slash commands such as `/model`, `/sessions`, `/details`,
`/abort`, and `/settings`. The live run stays in the control workspace:
follow-up prompts reuse the attached session, `/abort` delegates to Raygent's
session abort, the live pulse shows repo/session/provider/run state, and the
mouse-selectable Jump to live affordance clears stale live-position state.
Pending permission asks are visible in the permission inspector before the
allow/deny modal is answered. The inspector keeps pending asks and recent
decisions as selectable queue rows, and the live pulse gives permission waits
priority over lower-urgency states. When Raygent supplies permission
suggestions, the modal renders supported choices for rule updates, mode
changes, and working-directory updates while keeping allow/deny as the baseline;
unsupported suggestions are staged and `bypassPermissions` is never exposed.
Structured tool, artifact, and permission payloads are summarized by shape
rather than raw values in the control inspector.

Artifact summaries are now first-class replay/control objects. When transcripts
or live read models expose artifact, diff, test-result, lint-result, or
task-output metadata, the Artifacts inspector shows safe fields such as kind,
owner, status, path/URI, diff counts, and test/lint counts. It does not read
artifact URIs or raw artifact bodies by default.

The live pulse is the cockpit attention surface for permission waits, failed
runs, abort requested/aborted runs, completed runs, running state, ready state,
and stale-scroll Jump to live state. It does not send OS/global notifications.

The Goals inspector is status-only for now. It can show Raygent goal status,
continuation, terminal state, token usage/budget, blocked counts, latest event,
artifact refs, and safe metadata when those facts appear in the transcript or
live read model. `/goal` and selected-goal actions remain staged until the
attached session exposes a stable Raygent-owned `GoalRuntime` handle.

`raygent-tui live-sdk` opens a real Raygent SDK live console. The command starts
one SDK session with an explicit initial prompt and working directory. Provider
profiles can supply a default optional factory path, or the operator can pass
an explicit `module:factory` provider import path with `--provider`. Session
creation prefers Raygent's `RaygentFactory.create_session(...)` grouped config
surface and keeps a fallback for older `create_raygent(...)` SDK checkouts.
After a turn finishes, the operator can submit follow-up prompts from the
Textual screen; timeline rows accumulate until the screen exits and closes the
attached SDK session. Abort stops the active turn and leaves the attached SDK
session clearly closed. A compact inspector shows safe Raygent-owned state such
as factory mode, config style, provider profile/import, model, cwd,
output/transcript paths, closed state, tool/context profile, permissions,
persistence, memory/coordinator presence, observability, and task/decision
counts without showing raw payloads by default. It defaults to `--tools none`;
`--tools file` and `--tools project` forward Raygent SDK-owned tool profiles
and route Raygent permission asks into modal operator dialogs. Bash remains off
unless `--tools project --enable-bash` is passed. The TUI does not install
provider dependencies, bypass permissions, or execute tools itself. Optional
built-in provider factories lazily create SDK clients only when selected and
only from explicit environment credentials.

Provider imports must resolve to a Raygent `ModelProvider` instance, class, or
zero-argument factory. `--provider-profile custom` requires an explicit
`--model` and `--provider`. `--provider-profile deepseek`, `openai`, and
`anthropic` supply default model and provider-factory imports:

| Profile | Default provider | Credential | SDK package |
| --- | --- | --- | --- |
| `deepseek` | `raygent_tui.providers.deepseek:build_provider` | `DEEPSEEK_API_KEY` | `anthropic` |
| `openai` | `raygent_tui.providers.openai:build_provider` | `OPENAI_API_KEY` | `openai` |
| `anthropic` | `raygent_tui.providers.anthropic:build_provider` | `ANTHROPIC_API_KEY` | `anthropic` |

The DeepSeek factory uses DeepSeek's Anthropic-compatible endpoint and default
model `deepseek-v4-flash`. OpenAI defaults to `gpt-5.5`; Anthropic defaults to
`claude-sonnet-4-6`. Pass `--provider` to override any profile's default
factory with your own provider object/factory. For a no-network local smoke
run, install the optional local SDK group and use the copyable fake provider:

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

`raygent_harness` remains an optional local SDK dependency for real attach and
smoke tests. Raygent TUI does not vendor Raygent and does not make provider
SDKs part of the core install; operators install `openai` and/or `anthropic` in
their own environment when moving beyond the fake provider.

`raygent-tui decisions` opens an operator decision demo where permission
asks surface as interactive dialogs. Press `a` to allow, `d` to deny.
Decisions route through `OperatorPermissionDecisionFlow` and are audited.

The replay/discovery commands can run before a Raygent daemon/API exists:

```sh
.venv/bin/python -m raygent_tui status
.venv/bin/python -m raygent_tui events --json
.venv/bin/python -m raygent_tui review path/to/transcript.jsonl
.venv/bin/python -m raygent_tui sessions path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui export path/to/transcript.jsonl
.venv/bin/python -m raygent_tui export path/to/transcript.jsonl --artifact-id artifact-1 --output artifact.json
.venv/bin/python -m raygent_tui tui path/to/.raygent/transcripts
.venv/bin/python -m raygent_tui control --base-dir path/to/.raygent/transcripts
```

From a checkout before installing the package in editable mode:

```sh
PYTHONPATH=src .venv/bin/python -m raygent_tui status
PYTHONPATH=src .venv/bin/python -m raygent_tui review path/to/transcript.jsonl --debug
PYTHONPATH=src .venv/bin/python -m raygent_tui sessions path/to/.raygent/transcripts
PYTHONPATH=src .venv/bin/python -m raygent_tui export path/to/transcript.jsonl
PYTHONPATH=src .venv/bin/python -m raygent_tui control --base-dir path/to/.raygent/transcripts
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
- CLI commands for status, attach, export, and replay.

See [docs/runtime-api.md](docs/runtime-api.md) for the intended adapter boundary.

## Roadmap

1. Complete the replay/discovery foundation. Done for V0.
2. Add a live in-process observation adapter over Raygent runtime events. Done
   as an adapter/test spike.
3. Add operator decision flow through Raygent-owned permission seams. Done for
   fake-backed V0.
4. Decide whether to keep simple terminal rendering or adopt a richer TUI
   framework after the adapter workflows prove the needed surface. Rich added
   for enhanced CLI; Textual adopted for interactive TUI (workspace home +
   session review).
5. Replace the demo runtime with local/daemon attach modes only when Raygent has
   a stable service boundary. A conservative RaygentFactory-backed local SDK
   live-console V0 is available through `live-sdk`, and the `control` workspace
   can host live SDK runs in-place.
6. Add richer TUI navigation for objectives, tasks, decisions, artifacts, and
   long-running workers. The control workspace now has operator-cockpit
   navigation with session badges, chat mini timelines, inspector-backed
   runtime/tool/permission/artifact details, live status, abort, and permission
   queue visibility.
7. Add exports and replay tools for long-term work review. Safe session and
   artifact JSON summary export is available for replay transcripts; richer
   search and runtime-backed artifact stores remain future work.
