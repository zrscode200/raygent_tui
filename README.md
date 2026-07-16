# Raygent TUI

Raygent TUI is a Hermes-style terminal UI for the Raygent headless agent
harness. The active product direction is the RTUIH line on the current
development branch: an Ink/TypeScript terminal interface backed by a thin
Python gateway over the Raygent SDK.

For the operator walkthrough, launch flow, provider setup, preset workflow, and
troubleshooting, see [the user manual](docs/user-manual.md).

The TUI is a product shell. Raygent remains the runtime/kernel owner for model
calls, sessions, tools, permissions, transcripts, task output, and future
runtime identity facts. The gateway translates between the Ink UI protocol and
Raygent-owned runtime APIs; it does not turn this repository into a Raygent
fork or a parallel runtime.

## Current State

The active Hermes-adapted shell has completed the RTUIH-017 session-start and
transcript-hydration arc:

- `ui-tui/` contains the Ink/React terminal UI adapted from Hermes under the
  retained MIT attribution.
- `tui_gateway/` is the Python stdio JSON-RPC gateway spawned by the UI.
- Cold launch opens an idle workspace-ready shell. It does not create a
  fake/default Raygent backend session or write an empty workspace catalog row
  until the operator sends a first prompt, explicitly creates a new session, or
  asks to recover/resume a session.
- The gateway can create a fake-provider-safe Raygent SDK session with safe
  defaults, or a deliberate new-session Raygent preset selected by the
  operator. The curated preset choices are `minimal`, `chat`,
  `durable_session`, `developer`, and `full_agent`.
- The UI can create a session, submit prompts with Enter, and render ordered
  user/assistant turns in the main transcript. If no backend session exists
  yet, the first prompt creates exactly one session from the current workspace
  profile plus draft provider/model/preset/runtime settings, then submits the
  prompt.
- The gateway exposes the minimal core-chat compatibility RPCs the current
  shell calls during startup and prompt flow: `config.get`, `config.set`,
  `commands.catalog`, `setup.status`, `session.create`,
  `prompt.submit`/`session.prompt`,
  `session.interrupt`/`session.abort`, `session.close`,
  `session.active_list`, `session.activate`, `session.list`,
  `session.most_recent`, `session.resume`, `session.delete`,
  `session.title`, `approval.respond`, `complete.slash`, `complete.path`,
  `input.detect_drop`, `image.attach`, `clipboard.paste`, `paste.collapse`,
  and `terminal.resize`.
- Prompt RPCs are dispatched as long-running gateway work so the stdin reader
  stays live. `session.interrupt` and `session.abort` can reach Raygent's
  cooperative abort hook while a prompt is still running.
- `setup.status` reports fake-provider dev mode plus safe real-provider
  readiness facts. It can say which built-in provider profiles have env/`.env`
  credentials and optional SDK availability without exposing secret values. It
  also reports bounded workspace profile facts when a workspace has
  `.raygent/project.toml` or known instruction files.
- Launching from a workspace can detect a TUI-owned `.raygent/project.toml`
  profile. Valid profile defaults can fill missing `session.create` fields for
  provider profile, model, Raygent preset/overlays, or manual runtime profile.
  Explicit operator choices always win. Invalid profiles fail visibly before
  provider resolution or Raygent session construction.
- The compact identity rail keeps the active session visible without occupying
  transcript space. `/status`, or selecting that rail, opens the on-demand
  session inspector with Workspace Profile, Workspace Capabilities, tool, MCP,
  model, preset, and session facts.
- Workspaces can opt into project-local skills and agents through
  `.raygent/project.toml`. The gateway resolves bounded metadata only:
  names, descriptions, relative metadata paths, disabled reasons, and safe
  policy hints. It does not expose prompt bodies, system prompts, absolute
  paths, or secrets.
- Enabled workspace skills are listed in `/help` as slash commands and can be
  invoked intentionally as `/<skill-name> [arguments]`. The rendered skill
  prompt is sent into the current session as user input. Tool-capable sessions
  can also attach compatible workspace skills through Raygent's public
  `Skill` catalog provider. `tools=none`, `chat`, `durable_session`,
  disabled/secret-like skills, non-model-invocable skills, and `context: fork`
  skills stay runtime-skill-tool-free.
- Workspace agents are discovered as product metadata and, in tool-capable
  sessions, converted into Raygent `Agent` tool definitions through a
  fail-closed gateway adapter. The TUI does not expose system prompt bodies;
  unsupported or unsafe agent definitions stay visible with disabled reasons
  instead of silently enabling subagent authority. `/agents` shows live
  task-backed status and cancel controls plus restart-surviving runtime-task
  rows when the Raygent SDK exposes runtime-task handles; replay snapshots are
  bounded TUI artifacts.
- Provider injection is optional and supports either an import string or a
  structured `{ ref, config }` mapping. Omitting it uses the no-network fake
  provider unless a built-in `provider_profile` with a default provider factory
  is selected at session creation.
- The model picker can read safe static provider/profile metadata through
  `model.options` for `custom`, `deepseek`, `openai`, and `anthropic`.
  Provider rows include readiness fields such as credential/dependency/import
  status and remain no-secret.
  Selecting a model/profile in the prompt-session flow sends the selected
  `model` and `provider_profile` into the next `session.create`. Running
  `/model` while the shell is idle with no backend session stages draft
  provider/model settings for the first prompt or next explicit new session.
  Running `/model` while the current session is still empty recreates that
  empty session with the selected provider/model. Running `/model` after real
  user/assistant conversation has started updates shell metadata only; it does
  not rebuild the attached Raygent session or swap provider clients.
- The sessions overlay `+new` row selects a Raygent-owned preset after
  provider/model selection. `minimal` is model/provider only, `chat` is
  no-tools/no-project-context, `durable_session` carries durable
  transcript/task-artifact/session-index intent, `developer` exposes a
  read-only developer floor with an explicit acknowledgement ladder for
  mutation, shell, agents, MCP, and worktree readiness, and `full_agent`
  exposes the acknowledged full-agent capability ceiling plus required wiring
  facts such as optional `memory_dir`.
- The gateway exposes safe Raygent preset metadata through `model.options` and
  `preset.options`, backed by Raygent public preset list/describe/resolve APIs
  when available. The picker exposes the curated
  `minimal`/`chat`/`durable_session`/`developer`/`full_agent` subset, including
  descriptor-provided acknowledgement text, developer authority ladder facts,
  and the full-agent capability manifest. Legacy preset names accepted at the
  current creation boundary are mapped visibly; old or unversioned catalog rows
  are not migrated and cannot be recovered.
- `/preset_agent` opens a preset-only picker, or accepts typed preset names such
  as `/preset_agent chat`. Empty sessions are recreated with create-before-close
  behavior. Sessions that already have user/assistant conversation start a new
  live Raygent runtime boundary while keeping the previous live session
  available. Only the current model, workspace cwd, and built-in provider
  profile are replayed; custom/non-built-in provider profiles are blocked with
  a visible message.
- Delegation status, pause, interrupt, and spawn-tree replay requests are bound
  to the active session. Delayed responses from a prior session are ignored,
  session switches clear request-scoped overlays, and `/agents` displays the
  runtime-provided agent type when available. In-memory replay history keeps a
  separate bounded window for each live session.
- The sessions overlay can switch among already-live gateway sessions and
  restores bounded in-memory prompt/assistant summaries for those live
  sessions. It also reads the TUI-owned workspace session catalog from the
  Raygent state root and shows catalog rows from the current workspace after
  restart. Catalog rows are visibly not current-process live sessions:
  Enter/click explicitly asks the gateway to recover eligible rows through
  `session.resume`, creating a new replay-backed Raygent runtime when the
  workspace transcript and safe creation snapshot are available. Recovered rows
  hydrate bounded visible chat history from Raygent transcript facts into the
  main transcript while skipping hidden reasoning, raw tool/provider payloads,
  raw paths, secrets, and task-output/artifact bodies.
  `session.most_recent` remains live-only, no provider/network turn runs during
  recovery, and `session.delete` only removes non-live catalog rows.
- For tool-enabled runtime profiles, the gateway installs a Raygent
  `PermissionHandler`-compatible approval bridge and the UI carries
  `approval.request` request and session ids back through `approval.respond`.
  Prompts show the authoritative Bash command or MCP operation with secret
  values redacted. Operations above 4096 characters are denied instead of
  being approved from a truncated preview, and a response from another session
  cannot resolve the request. Pending asks remain gateway-owned and are replayed
  when their already-live session is selected again; revisioned request and
  retirement events prevent stale snapshots or delayed callbacks from reviving
  or dismissing a different ask.
- `gateway.ready` and `gateway.info` advertise `display.typed_v1`. Each
  `session.info` carries the strict schema version, transport name, and named
  capability descriptors for tool previews, result excerpts, mutation diffs,
  child streams, live reasoning, reasoning persistence, and settled replay.
- Every attached session has one persistent public display subscription. The
  gateway forwards Raygent's schema-v1 chronology unchanged through
  session-scoped `display.event` envelopes while canonical assistant completion,
  compact/result status, and metadata-only kernel activity keep their existing
  narrow event paths. Display-consumer failures are isolated as bounded
  diagnostics instead of failing the turn.
- Live turns render typed assistant deltas, honest queued/prepared/running/
  progress/settled tool stages, effective fields and targets, exact mutations
  or explicit unavailable reasons, provider-displayable reasoning, public
  child activity, and stream gaps in kernel sequence order. Revisions update a
  stable block instead of reordering the transcript.
- Activation and recovery return a bounded typed settled replay when the
  session capability allows it. Transcript anchors place replayed blocks among
  canonical prose; missing or incomplete evidence remains an explicit gap and
  old sessions receive no synthesized rich history.
- Compact-boundary and metadata-only kernel activity render as turn Activity
  detail, not main-chat transcript log spam.
- `session.activity` and `/activity [session-id] [--after N] [--limit N]`
  provide a bounded durable "what happened" view over Raygent-owned
  runtime-event rows without exposing raw provider payloads, tool inputs/results,
  local paths, env, or secrets.
- `/skin` lists the gateway-owned `Auto`, `Raygent Dark`, `Raygent Light`,
  `High Contrast`, `Profile`, and `Iris` choices. The selection persists in
  Raygent's external TUI state root. `/terminal-setup` remains the local keymap
  surface for IDE terminal multiline and undo/redo bindings.
- Long-running tool hints remain in-app Activity messages. OS/system completion
  notifications are intentionally staged until there is an explicit operator
  permission path for external notification delivery.
- Rich transcript rows consume only the closed typed display union. The TUI
  does not parse raw SDK/provider/tool/transcript payloads, infer lifecycle or
  mutation facts, or fall back to arbitrary content rendering. Hidden
  reasoning remains private; only reasoning content explicitly approved by the
  kernel display policy can enter the public chronology.

Still staged after the current session and typed-display work:

- credential storage/mutation or provider SDK ownership decisions beyond the
  existing optional factories;
- raw tool-result body browsing beyond bounded task-output artifacts and
  checkpoint diff previews;
- exact in-flight process resurrection, mid-token resume, and mid-tool-call
  resume after the old process exited;
- personal preset authoring;
- publishing/release automation and hosted registry install checks beyond the
  local wheel path.

## Running Locally

The complete operator path is in [docs/user-manual.md](docs/user-manual.md).
The short source-checkout path is:

From the repository root:

```bash
cd ui-tui
npm run build
cd ..
.venv/bin/raygent doctor
scripts/install-raygent-path.sh
cd /path/to/your/project
raygent
```

`raygent` is the local source-checkout / editable-install command. Run it
without a subcommand to open the active Ink shell. The launcher requires a real
TTY, finds `node`, runs `ui-tui/dist/entry.js` from the TUI app root, and keeps
the Raygent workspace cwd separate from that app root. By default, the workspace
cwd is the directory where the operator invoked `raygent`; pass `--cwd <path>`
to select a different project directory. `--cwd` must point to an existing
readable directory.
If `raygent` is not found after running the path installer, reload your shell
config or open a new terminal.

## Runtime State

Workspace profiles may still live under `.raygent/project.toml`, but Raygent
runtime state no longer defaults to the source repository. Transcripts,
runtime-events, runtime-tasks, task output, snapshots, permission records, TUI
session catalog rows, and Markdown exports are stored under Raygent's per-user
state root, keyed by workspace path.

Set `RAYGENT_STATE_DIR=/path/to/state` to override that root. Without an
override, macOS uses `~/Library/Application Support/Raygent`, Linux honors
`XDG_STATE_HOME` before `~/.local/state/raygent`, and Windows uses
`LOCALAPPDATA\\Raygent`. Existing repo-local `.raygent/transcripts`,
`.raygent/runtime-events`, `.raygent/runtime-tasks`, and
`.raygent/tui/session-catalog.json` files are ignored; Raygent TUI does not
migrate, merge, mutate, or delete them. Catalog mutations serialize the
complete read/merge/replace transaction across threads and gateway processes.
Deleting a non-live catalog row removes it, and that session id may be reused.
If Raygent's external state-path service is unavailable, the gateway fails
closed instead of writing runtime output beneath the workspace.

Session rows distinguish catalog ownership, deletion authority, and replay
eligibility. Unrecoverable catalog rows remain deletable; index-only lineage
rows are read-only. Catalog previews and all assistant-message clipboard paths
use the gateway's structural path and secret redaction.

Restart recovery requires a transcript-backed preset (`chat`,
`durable_session`, `developer`, or `full_agent`) and a replayable built-in
provider profile. Manual runtime profiles, `minimal`, and explicit provider
objects remain usable live but are recorded as unavailable for recovery rather
than being reconstructed with changed behavior. Durable runtime-task output is
discovered from external task state after recovery.

`raygent doctor` runs without a TTY and checks the TUI app root, workspace cwd,
Node 20+, the built Ink bundle, gateway Python, `tui_gateway`, and
`raygent_harness` imports before launch. If the bundle is missing, rebuild it
with `cd ui-tui && npm run build`.

Local wheel packaging is supported after the Ink bundle has been built:

```bash
cd ui-tui
npm run build
cd ..
uv build --wheel
# Works directly once raygent-harness==0.1.0 is available from your package index.
python -m pip install dist/raygent_tui-0.1.0-py3-none-any.whl
raygent doctor
```

`npm run build` writes the development bundle to `ui-tui/dist/entry.js` and
stages the same bundle as Python package data, so the built wheel can launch
outside the source checkout. Published registry releases, CI, and networked
clean-machine install checks remain separate release work.

The wheel pins `raygent-harness==0.1.0`. Before hosted packages exist, build the
sibling kernel wheel and install with a local find-links path:

```bash
cd ../raygent
uv build --wheel
cd ../raygent_TUI
python -m pip install --find-links ../raygent/dist dist/raygent_tui-0.1.0-py3-none-any.whl
```

## Workspace Profiles

Workspaces may define safe TUI-owned defaults in `.raygent/project.toml`.
Profile files are product-layer metadata, not Raygent kernel state and not
credential stores. The gateway reads only bounded session defaults,
instruction-file presence, and enabled workspace skill/agent metadata; it must
not accept or expose provider tokens, call providers, start tools, mutate
files, or create durable session history while resolving the profile.

Minimal example:

```toml
[workspace]
name = "Clean Space"

[session]
provider_profile = "deepseek"
model = "deepseek-v4-flash"
preset = "chat"

[skills]
enabled = true
directories = [".raygent/skills"]

[agents]
enabled = true
directories = [".raygent/agents"]

[mcp]
enabled = true

[[mcp.servers]]
name = "github"
command = "gh"
args = ["mcp", "serve"]
```

`[session].preset` is the compatibility shorthand for simple preset defaults:
`minimal`, `chat`, `durable_session`, and `developer`. Legacy stored values
`long_running_task` and `full_developer` are mapped at read time to
`durable_session` and `developer`, respectively; authority acknowledgements
must be supplied by the current-session operator flow.
Workspace MCP server entries are status-parsed first: the current gateway
reports configured/disabled/failed stdio rows, and acknowledged tool-capable
sessions can attach live MCP tools through Raygent's MCP catalog-provider seam.
Repository configuration may request MCP capability but cannot grant executable
trust. The preset confirmation names the exact configured server set and binds
the current-session decision to a digest of its commands and arguments; missing
or stale trust is rejected before process start. MCP subprocesses receive only a
small non-secret environment allowlist.
The active tool count and bounded names remain pending until Raygent emits the
first `tool.catalog.completed` event for a turn. The TUI does not invoke the
catalog provider merely to populate chrome. Bare `/tools` displays that
observed active inventory; `/tools enable` and `/tools disable` are explicitly
unsupported until Raygent exposes live-session catalog mutation.
`/reload-mcp` re-reads workspace MCP configuration for new sessions and leaves
the active session unchanged. Actual MCP stdio uses newline-delimited UTF-8
JSON-RPC. One deadline covers process start, initialize, write, read, tool call,
and close (8 seconds by default, configured values capped at 60 seconds);
messages are capped at 8 MiB and process groups are terminated on failure or
cancellation.
Stdio MCP process launch currently fails closed on Windows until equivalent
Job Object process-tree cleanup is available.

For structured Raygent preset specs, use a top-level `[preset]` table. This
table is validated through the Raygent kernel's preset-spec helper. Its
acknowledgements describe requested capability only; executable authority must
be confirmed explicitly for the current session. A repository-authored
`full_agent` default therefore cannot start without a separate operator choice:

```toml
[session]
provider_profile = "deepseek"
model = "deepseek-v4-pro"

[preset]
base = "full_agent"
overlays = ["session_index"]
enable_runtime_events = false
enable_runtime_tasks = false

[preset.acknowledgements]
full_agent = true
filesystem_mutation = true
shell = true
agents = true
mcp = true
worktree = true
```

Supported `[preset]` fields are `base`, `overlays`, `prompt_fragment`,
`disable_prompt_fragment`, `enable_session_index`, `enable_runtime_events`,
`enable_runtime_tasks`, `enable_compaction`, and `[preset.acknowledgements]`. Prompt fragments are
passed only as creation-time Raygent preset options; public workspace-profile
payloads expose only a presence flag, not the raw prompt text. Workspace
profiles do not support `memory_dir`; pass `--memory-dir` explicitly when
creating a full-agent session. A profile cannot combine `[preset]` with
`[session].preset`, `[session].overlays`, or manual `[runtime]` defaults. Do
not put API keys, tokens, passwords, provider payloads, raw tool bodies, or
secret-like values in the profile file.

The profile may also use a manual `[runtime]` default instead of a
`[session].preset`, with supported values matching the gateway runtime profile
contract: `tools` (`none`, `file`, `project`), `context` (`none`,
`environment`, `project`), `permission_mode` (`default`, `acceptEdits`,
`dontAsk`, `plan`), `enable_bash`, `enable_goal_runtime`, and
`goal_runtime_install_on_create`. A profile cannot combine preset mode and
manual runtime defaults.

Workspace skill directories use Raygent-compatible `SKILL.md` directory-format
skills. Enabled, user-invocable skills appear as slash commands. Invoking a
skill command renders bounded prompt text into the current chat; it does not
run shell commands or provider calls by itself. Tool-capable sessions
(`tools=file`, `tools=project`, an explicitly acknowledged `developer`
runtime, or an acknowledged `full_agent` runtime) can additionally pass
compatible skills to Raygent through the public Skill tool provider. No-tool
sessions and the `minimal`/`chat`/`durable_session` presets keep workspace
skills as slash-command prompt helpers only.

Workspace agent files under `[agents].directories` are displayed as
product-layer metadata and attached to tool-capable sessions as Raygent
`Agent` tool definitions. They may declare names, descriptions, safe tool
hints, context policy, permission mode, skills, and a private system prompt.
The TUI does not expose the prompt body. Unsupported tools, duplicate
definitions, unsafe paths, and secret-like content are shown as disabled
reasons and are not attached. `/agents` shows live task-backed status and
cancel controls for active in-memory tasks, plus restart-surviving
runtime-task rows when Raygent runtime-task handles are available; replay
snapshots are TUI artifacts, not durable runtime-task truth. Durable runtime
task rows render the selected agent type when Raygent records it.

## Provider Setup

Default local execution uses the no-network fake provider. For a real provider
profile, configure credentials outside the TUI before creating the session:

```bash
cp .env.example .env
```

Fill only the keys you use, such as `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, or
`ANTHROPIC_API_KEY`. `.env` is ignored by git. The `.venv/bin/raygent` launcher
points the gateway at the TUI app-root `.env` by default, even when launched
from another workspace directory. To use another env file, set
`RAYGENT_TUI_ENV_FILE` to its path before launching the TUI.

The model picker reads safe provider readiness metadata. It may show env-var
names, missing-key state, missing optional SDK state, and setup hints, but it
never displays secret values or raw `.env` contents. Selecting a provider/model
for a prompt-created session passes the selected `model` and
`provider_profile` into `session.create`. On the idle startup shell, `/model`
stages draft provider/model settings without creating a backend session; the
first prompt or next explicit new session consumes those settings. Running
`/model` after real user/assistant conversation has started remains
metadata-only and does not rebuild that Raygent session.
Use the sessions overlay `+new` row to choose a Raygent preset for the next new
prompt session. Use `/preset_agent` to switch presets after a session exists:
it creates a new Raygent runtime boundary instead of mutating the current
runtime in place. Preset switching does not carry memory, task-output
ownership, permission decisions, artifacts, or tool-call provenance across the
boundary. Running `/model` after real conversation has started still updates
shell metadata only.

The typed equivalent for a new provider-backed session is:

```text
/sessions new deepseek-v4-flash --provider deepseek --preset chat
```

High-authority full-agent sessions must be explicit:

```text
/sessions new deepseek-v4-flash --provider deepseek --preset full_agent --ack full_agent,filesystem_mutation,shell,agents,mcp,worktree --memory-dir .raygent/memory
```

DeepSeek currently advertises both `deepseek-v4-flash` and `deepseek-v4-pro`;
use the same command shape with `deepseek-v4-pro` when you want the Pro model.

After that command creates the new live session, enter the prompt normally.
The manual typed runtime flags (`--tools`, `--context`, `--permission-mode`,
`--enable-bash`, and GoalRuntime flags) remain accepted for compatibility, but
the picker now presents Raygent-owned presets rather than TUI-owned tool/context
bundles.

Manual real-provider smoke is operator-run only: build the UI, run
`raygent doctor`, launch `raygent` from the target project directory, choose a
ready provider/model, and send a small prompt. Automated project verification
stays fake/no-network and must not call provider APIs.

For UI development, run the Ink entrypoint directly:

```bash
cd ui-tui
npm start
```

The UI spawns:

```bash
python -m tui_gateway.entry
```

Interpreter resolution is handled in `ui-tui/src/gatewayClient.ts` and prefers
`RAYGENT_PYTHON`, `PYTHON`, an active virtualenv, and then the repo-local
`.venv/bin/python`.

## Verification

Focused gateway and UI checks:

```bash
.venv/bin/python -B -m unittest tests.test_tui_gateway_rendering_events tests.test_tui_gateway_session tests.test_tui_gateway_handshake -v
cd ui-tui && npx vitest run src/__tests__/raygentGatewayHandshake.test.ts src/__tests__/createGatewayEventHandler.test.ts
```

Broader checks used for group closeout:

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

## Layout

```text
ui-tui/
  src/                    Ink UI, app state, event handling, tests
  packages/raygent-ink/   local Ink renderer package
  README.md               UI protocol and interaction details

tui_gateway/
  entry.py                stdio process entrypoint
  server.py               JSON-RPC dispatch and event framing
  session.py              Raygent SDK session manager and fake provider

tests/
  test_tui_gateway_*.py   Python gateway coverage
```

## Boundary Rules

- No Raygent source edits are required for the current RTUIH gateway/UI work.
- No provider/network calls happen in the default test path.
- No credentials are read, stored, written, or deleted by the core gateway.
- The fake provider is for local no-network development only.
- The TUI does not own Raygent tool execution or permission policy.
- Default events do not expose raw hidden reasoning, tool input/result bodies,
  provider payloads, content-opt-in kernel data, or raw local paths.
- Hermes attribution remains in the adapted UI tree where required.

## License

Raygent TUI is licensed under the MIT License. The adapted Ink UI subtree keeps
its upstream MIT license and attribution in `ui-tui/LICENSE` and
`ui-tui/NOTICE.md`.
