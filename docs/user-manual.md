# Raygent TUI User Manual

This manual covers the current RTUIH Raygent TUI: an Ink terminal UI backed by
a thin Python gateway over the Raygent SDK.

The TUI is a product shell. Raygent owns the agent runtime, model calls, tool
execution, permission policy, transcripts, task output, and future durable
runtime identity. The TUI owns the terminal interaction model, local session
selection, prompt composer, picker overlays, and safe display of Raygent events.

The TUI supports both a source-checkout workflow and a local wheel workflow.
Published registry releases, CI, and hosted clean-machine install checks remain
separate release work.

## Quick Start

From the Raygent TUI repository:

```bash
cd /path/to/raygent_TUI
cd ui-tui
npm install
npm run build
cd ..
.venv/bin/raygent doctor
scripts/install-raygent-path.sh
```

If the Python environment is missing or stale, refresh it from the repository
root:

```bash
uv sync --group sdk-smoke --python 3.12
```

The `sdk-smoke` group expects Raygent to be available from the sibling checkout
configured in `pyproject.toml` (`../raygent`) unless your environment already
provides `raygent_harness`.

The path installer adds the checkout's `.venv/bin` directory to your shell
startup file so `raygent` works from any directory. Reload the shell config or
open a new terminal, then verify:

```bash
source ~/.zshrc
command -v raygent
raygent doctor
```

Open the TUI from the project directory you want Raygent to operate in:

```bash
cd /path/to/your/workspace
raygent
```

If you prefer to edit your shell config by hand, add this PATH line instead of
running the installer:

```bash
export PATH="/path/to/raygent_TUI/.venv/bin:$PATH"
```

You can also select the workspace explicitly:

```bash
raygent --cwd /path/to/your/workspace
```

`raygent doctor` does not start the TUI. It checks the app root, workspace cwd,
Node version, built Ink bundle, gateway Python, `tui_gateway`, and
`raygent_harness` importability.

## Local Wheel Install

Build the Ink bundle before building the Python wheel:

```bash
cd /path/to/raygent_TUI
cd ui-tui
npm install
npm run build
cd ..
uv build --wheel
```

`npm run build` writes the source-checkout bundle to `ui-tui/dist/entry.js` and
also stages the same bundle as Python package data. The wheel therefore does
not need `node_modules` or the `ui-tui/` source tree at runtime, but it still
requires Node 20+ to execute the bundled Ink app.

The package declares `raygent-harness==0.1.0`. For a local sibling-kernel
smoke before hosted packages exist, build the kernel wheel too and install both
from local artifacts:

```bash
cd /path/to/raygent
uv build --wheel

cd /path/to/raygent_TUI
python -m pip install --find-links ../raygent/dist dist/raygent_tui-0.1.0-py3-none-any.whl
raygent doctor
```

For a global tool-style install, use the same built wheel with your preferred
tool installer once its dependency source is available. Publishing to a package
registry and running external clean-machine network checks are outside this
local packaging workflow.

## Workspace Profile

Raygent TUI can read a workspace-local profile at `.raygent/project.toml`.
This is a TUI product-layer file for safe defaults and display, not a Raygent
kernel config file and not a credential store.

Create one from the workspace root:

```bash
mkdir -p .raygent
$EDITOR .raygent/project.toml
```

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

When a profile is detected, `/status` shows a compact Workspace Profile
summary. When workspace skills or agents are enabled, the same inspector shows
Workspace Capabilities. Select the identity rail or enter `/status` to open it.
New sessions use valid profile defaults only for fields you did not choose
explicitly. Picker selections and typed command flags always win.

Supported profile keys:

- `[workspace].name`: display label only.
- `[session].provider_profile`: `deepseek`, `openai`, `anthropic`, or `custom`.
- `[session].model`: model id string, such as `deepseek-v4-pro`.
- `[session].preset`: compatibility shorthand for `minimal`, `chat`,
  `durable_session`, or `developer`.
- `[session].overlays`: safe overlays such as `task_output` or `session_index`,
  only when `preset` is set.
- `[preset].base`: structured Raygent preset-spec base. Use this top-level
  table instead of `[session].preset` when the workspace default needs the
  kernel preset-spec contract, including acknowledged `full_agent`.
- `[preset].overlays`: structured preset overlays.
- `[preset].prompt_fragment` and `[preset].disable_prompt_fragment`:
  creation-time Raygent preset prompt controls. Prompt text is not exposed in
  public workspace-profile payloads.
- `[preset].enable_session_index`, `[preset].enable_runtime_events`,
  `[preset].enable_runtime_tasks`, and `[preset].enable_compaction`: booleans
  for Raygent preset options.
- `[preset.acknowledgements]`: acknowledgement booleans such as `full_agent`,
  `filesystem_mutation`, `shell`, `agents`, `mcp`, and `worktree`.
- `[runtime].tools`: `none`, `file`, or `project`.
- `[runtime].context`: `none`, `environment`, or `project`.
- `[runtime].permission_mode`: `default`, `acceptEdits`, `dontAsk`, or `plan`.
- `[runtime].enable_bash`, `[runtime].enable_goal_runtime`, and
  `[runtime].goal_runtime_install_on_create`: booleans.
- `[skills].enabled`: boolean opt-in for workspace-local skills.
- `[skills].directories`: relative directories such as `.raygent/skills` or
  `.claude/skills`.
- `[agents].enabled`: boolean opt-in for workspace-local agent metadata.
- `[agents].directories`: relative directories such as `.raygent/agents`.
- `[mcp].enabled`: boolean opt-in for workspace MCP status parsing.
- `[[mcp.servers]]`: bounded local MCP server metadata. The current gateway
  accepts `name`, `enabled`, `transport = "stdio"`, `command`, and string
  `args`; it exposes configured/disabled/failed status rows, and acknowledged
  tool-capable sessions can attach live MCP tools through Raygent's MCP
  catalog-provider seam. Workspace config requests capability but cannot grant
  executable trust: the preset confirmation names the exact server set for the
  current session, and stale or missing trust is rejected before launch.
  The active tool inventory remains pending until Raygent emits a
  `tool.catalog.completed` event for a turn. Bare `/tools` displays that
  observed inventory; live `enable`/`disable` mutation is unsupported.
  `/reload-mcp` re-reads workspace configuration for new sessions and does not
  reload or replace active-session state. Actual MCP traffic uses bounded
  newline-delimited JSON-RPC. The whole lifecycle defaults to 8 seconds (capped
  at 60 seconds when configured), messages are capped at 8 MiB, subprocesses do
  not inherit provider credentials, and process groups are cleaned up on exit.
  Windows stdio MCP launch currently fails closed until equivalent Job Object
  process-tree cleanup is supported.

Use one runtime-default path: `[session].preset`, structured `[preset]`, or
manual `[runtime]`. `[preset]` may combine with `[session].provider_profile`
and `[session].model`, but not with `[session].preset`, `[session].overlays`,
or `[runtime]`.
Legacy stored preset values `long_running_task` and `full_developer` are mapped
at read time to `durable_session` and `developer`, respectively, with visible
workspace-profile warnings. Authority acknowledgements still require the
current-session operator flow.

Structured workspace preset example:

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

Workspace profiles do not support `memory_dir`; pass `--memory-dir` explicitly
when creating a full-agent session. Personal preset authoring and storage are
still staged work; the profile uses the same Raygent spec shape but does not
add a preset-management UI.

Do not put API keys, tokens, passwords, provider payloads, tool inputs/results,
or other secrets in `.raygent/project.toml`. Invalid profiles block session
creation before provider setup or Raygent construction.

The TUI also detects known instruction files such as `AGENTS.md`, `CLAUDE.md`,
`AGENTS.local.md`, `CLAUDE.local.md`, and `.claude/rules` by presence only. It
does not read their bodies during profile resolution.

## Workspace Skills And Agents

Workspace skills use Raygent-compatible directory-format skills:

```text
.raygent/skills/<skill-name>/SKILL.md
```

When `[skills].enabled = true`, enabled user-invocable skills appear in
`/help` as slash commands, for example `/brief research notes`. Calling a skill
command renders that skill's prompt text and sends it into the current chat as
user input. This path does not run tools, call providers, mutate files, or
create a new Raygent session by itself.

For tool-capable Raygent sessions, compatible workspace skills can also be
attached through Raygent's public `Skill` catalog provider. Tool-capable means
a manual runtime profile with `tools = "file"` or `tools = "project"`, an
explicitly acknowledged `developer` preset, or an acknowledged `full_agent`
preset. Sessions whose runtime tool profile is `none`, plus the `minimal`,
`chat`, and `durable_session` presets, keep workspace skills as slash-command
prompt helpers only.

Skills are excluded from runtime attachment when they are disabled, hidden,
secret-like, non-model-invocable, duplicate, or marked with `context: fork`.
The TUI shows disabled reasons when it can do so safely. It does not expose
skill prompt bodies, raw absolute paths, provider payloads, or secrets in setup
or session metadata.

Workspace agents are product metadata that can be attached to tool-capable
sessions as Raygent `Agent` tool definitions:

```text
.raygent/agents/<agent-type>.toml
```

The TUI can show agent names, descriptions, safe tool hints, context policy,
permission mode, skills, and whether a system prompt exists. It does not show
the system prompt body. Tool-capable sessions attach valid enabled agents
through a fail-closed Raygent `Agent` adapter; unsupported tools, unsafe paths,
duplicate definitions, and secret-like content stay visible as disabled
reasons instead of silently enabling agent authority. `/agents` shows live
task-backed status and cancel controls for active in-memory tasks, plus
restart-surviving rows from Raygent runtime-task handles when available. Replay
snapshots persist as bounded TUI artifacts. Agent rows show their configured
agent type when the runtime provides it. Status refreshes are authoritative:
terminal rows from the current turn remain visible, while absent active rows
are removed. Status, pause, interrupt, replay, and disk-load operations remain
bound to the selected session, and delayed responses from another session are
ignored.

## Provider Setup

By default, Raygent TUI uses a no-network fake provider for local development.
For a real provider, keep credentials outside the UI.

From the Raygent TUI repository:

```bash
cp .env.example .env
```

Fill only the key you need:

```text
DEEPSEEK_API_KEY=...
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
```

`.env` is ignored by git. The `raygent` launcher points the gateway at the TUI
repo `.env` even when you launch from another workspace directory. To use a
different env file:

```bash
RAYGENT_TUI_ENV_FILE=/path/to/private.env /path/to/raygent_TUI/.venv/bin/raygent
```

The picker may show env-var names and missing/present readiness state, but it
does not display secret values or save/delete provider keys.

## Starting A Real Session

The preferred flow is picker-first:

1. Launch `raygent` from the workspace directory.
2. The TUI opens an idle workspace-ready shell. It has not created a Raygent
   backend session yet.
3. Enter `/sessions`.
4. Choose the `+new` row in the sessions overlay.
5. Pick a provider, such as DeepSeek, OpenAI, or Anthropic.
6. Pick a model.
7. Pick a Raygent preset.
8. Send a normal chat prompt with `Enter`.

The typed equivalent is:

```text
/sessions new deepseek-v4-flash --provider deepseek --preset chat
```

DeepSeek currently advertises `deepseek-v4-flash` and `deepseek-v4-pro`. To use
Pro directly:

```text
/sessions new deepseek-v4-pro --provider deepseek --preset chat
```

After the new session is created, type your prompt normally and press `Enter`.

Important command detail:

- Bare `/sessions` opens the overlay.
- The overlay has a visible `+new` row.
- The typed command is `/sessions new ...`, not `/sessions +new`.

## Sessions And Catalog Rows

Raygent TUI keeps a workspace-scoped product catalog for sessions it creates
from an explicit workspace cwd. The catalog file lives under Raygent's
per-user state root, keyed by workspace path:

```text
$RAYGENT_STATE_DIR/workspaces/<workspace-name-hash>/tui/session-catalog.json
```

This file is TUI product state, not Raygent kernel state. It stores bounded
metadata such as session id, title/preview, message count, provider profile,
model, preset/runtime profile facts, workspace profile hash, timestamps, and
safe runtime-identity summary facts when Raygent exposes them. It must not
store API keys, provider payloads, raw prompts, hidden reasoning, tool
inputs/results, task-output bytes, or broad raw local paths.

If `RAYGENT_STATE_DIR` is unset, macOS uses
`~/Library/Application Support/Raygent`, Linux honors `XDG_STATE_HOME` before
`~/.local/state/raygent`, and Windows uses `LOCALAPPDATA\\Raygent`. Existing
repo-local `.raygent/tui/session-catalog.json`, `.raygent/transcripts`,
`.raygent/runtime-events`, and `.raygent/runtime-tasks` are ignored. The TUI
does not migrate, merge, mutate, or delete them. Workspace configuration can
still live at `.raygent/project.toml`; that profile file is separate from
runtime state. If Raygent's external state-path service is unavailable, the
gateway fails closed instead of selecting a workspace-local output path.

Catalog writes lock the complete read/merge/replace transaction across threads
and gateway processes. Deleting a non-live row removes it, and the session id
may be reused by a later session.

When you reopen `raygent` in the same workspace, `/sessions` can show catalog
rows from prior TUI runs. Those rows are labeled as cataloged or as recovery
candidates, not as current-process live sessions. Enter/click on a
catalog-only row explicitly asks the gateway to recover it. When the workspace
transcript and safe creation snapshot are available, the gateway creates a new
live replay-backed Raygent runtime for that session and future prompts append
through the recovered transcript chain. Eligible recovered sessions also hydrate
bounded visible user/assistant/tool-summary rows from Raygent transcript facts
into the main transcript, so the chat pane is not empty after recovery.

Recovery is not exact process resurrection. It does not resume mid-token,
mid-tool-call, hidden provider state, or arbitrary in-memory state from the old
process. Recovery can fail with bounded messages for missing/corrupt/unreadable
transcripts, old or incomplete creation snapshots, unsupported
provider/profile facts, unsafe preset or permission mismatches, or Raygent
recovery warnings. New preset catalog rows carry a versioned safe creation
snapshot; raw prompt fragments and absolute memory paths are not persisted.
Manual runtime-profile sessions and the `minimal` preset do not install the
durable transcript contract required for restart recovery. Use `chat`,
`durable_session`, `developer`, or `full_agent` when continuity matters. An
explicit `provider` override also makes a row unavailable because its object or
configuration is not persisted; built-in provider profiles remain the
replayable provider path.
Hydration is bounded and excludes hidden reasoning, raw tool inputs/results,
provider payloads, raw local paths, secret values, task-output bodies, and
artifact bodies. Ordinary words such as `token`, `password`, `credential`, and
`secret` remain visible when they are not part of a secret value or assignment.
An unavailable catalog row cannot be replayed but can still be deleted. An
index-only lineage row is read-only because no TUI catalog record owns it.
Deleting a catalog-only row removes that TUI catalog record; live sessions
still use live close behavior. Catalog previews are redacted before they are
persisted.

`/copy N` uses the stable ordinal attached to a recovered assistant row so the
gateway can return the complete already-redacted persisted message rather than
the shorter hydration display. Live rows without a persisted ordinal and the
local fallback used by bare `/copy` still send client-held assistant text
through the same transcript redaction before writing it to the clipboard. Bare
`/copy` prefers the already-redacted persisted assistant message.

Recovered artifact rows include output referenced by durable Raygent runtime
tasks, so output written before a restart remains available through the
Artifacts browser when its external retention window has not expired.

## Presets

Raygent presets are creation-time runtime shapes owned by Raygent. The current
TUI exposes them as session choices.

Useful presets today:

- `minimal`: model/provider only, no tools or persistence.
- `chat`: normal chat, no project tools by default.
- `durable_session`: durable transcript, task-artifact, and session-index
  substrate for longer work.
- `developer`: developer preset with a read-only floor plus explicit
  acknowledgements for mutation, shell, agents, MCP, and worktree readiness
  before higher authority is constructed.
- `full_agent`: acknowledged full-agent ceiling with project tools, Bash,
  agents, MCP, worktree readiness, and required wiring facts. Optional
  `--memory-dir <path>` supplies the Raygent memory directory for memdir
  prompt/recall.

Use `/preset_agent` to change the Raygent preset after a session exists:

```text
/preset_agent
```

or:

```text
/preset_agent chat
```

The typed full-agent path must include explicit acknowledgements:

```text
/sessions new deepseek-v4-flash --provider deepseek --preset full_agent --ack full_agent,filesystem_mutation,shell,agents,mcp,worktree --memory-dir .raygent/memory
```

Preset switching does not mutate a live Raygent runtime in place. It creates a
new runtime boundary. Empty sessions are replaced with create-before-close
behavior. Sessions that already have real user/assistant conversation create a
new live Raygent session while keeping the previous live session available in
the session switcher.

The switch only replays facts the TUI safely knows: model, workspace cwd, and
built-in provider profile. It does not automatically carry memory, task-output
ownership, permission decisions, artifacts, or tool-call provenance.

## Changing Models

Use:

```text
/model
```

On an empty current session, selecting a provider/model can recreate that empty
session with the selected runtime configuration.

On the idle startup shell before any backend session exists, `/model` stages
draft provider/model settings instead of creating a session immediately. The
first prompt or the next explicit new-session flow consumes those draft
settings.

After real user/assistant conversation has started, `/model` is metadata-only.
It updates the shell-facing label but does not rebuild the Raygent runtime,
swap provider clients, or change the preset. Start a new session when you need
a different provider/model attached to Raygent.

## Daily Operation

Main chat:

- Type a prompt and press `Enter` to send.
- Use `Shift+Enter`, `Alt+Enter`, or `\` followed by `Enter` for multiline
  input.
- Use `Ctrl+C` to interrupt an active run, clear a draft, or exit when idle.
- Use `Ctrl+D` to exit only when the composer is empty.

Useful slash commands:

```text
/help
/sessions
/model
/preset_agent
/details
/logs
/history
/compress
/save
/usage
/status
/activity [session-id] [--after N] [--limit N]
/artifacts
/artifact <id> [--offset n] [--bytes n]
/queue list
/queue drop <n>
/queue clear
/editor
/skin [auto|raygent_dark|raygent_light|high_contrast|profile|iris]
/terminal-setup [auto|vscode|cursor|windsurf]
/redraw
```

`/history` pages the current visible chat. `/save` exports the current Raygent
transcript to Markdown through the gateway. `/compress` asks Raygent to compact
the session when compaction is available; if the current Raygent session cannot
compact, it returns an explicit no-op instead of inventing a summary.
`/artifacts` lists bounded Raygent-owned task-output and checkpoint-diff
artifacts for the active session. `/artifact <id>` opens one listed artifact;
task output reads are bounded and pageable, and checkpoint artifacts reuse the
same read-only diff preview path as `/rollback diff`.
`/activity [session-id] [--after N] [--limit N]` opens a bounded durable
activity page over Raygent-owned runtime-event rows. It is for "what happened"
inspection after or outside a turn; live streaming status still appears in the
turn Activity lane. Use the displayed `more after sequence N` cursor with
`--after N` to page forward. `--limit` must be at least 1.
`/skin` lists the gateway-owned curated choices and `/skin <name>` applies one
through the gateway. The selection persists in Raygent's external TUI state
root, and `Profile` follows the active preset accent. `/terminal-setup` is the
keymap surface for IDE terminal multiline and undo/redo bindings.
Long-running tool hints stay inside the Activity lane. OS/system completion
notifications are not enabled by default and remain staged until there is an
explicit operator permission path for external notification delivery.

Workspace skills, when enabled by the current workspace profile, appear in
`/help` as additional slash commands named after the skill, such as
`/brief <topic>`.

The event/activity lane is separate from the main chat. Main chat should stay
focused on user prompts and assistant answers. Raygent activity such as
streaming status, reasoning availability markers, compact-boundary notices, and
tool lifecycle updates appears as turn activity.

## Tools And Permissions

The `Tools` section in `/status` distinguishes preset policy from observed
runtime truth. Before the first turn catalog event, a tool-capable profile is
shown as pending. Afterward, the count comes from Raygent's authoritative event
even when the displayed name list is bounded. Bare `/tools` shows the same
observed state. Preset capability rows describe policy only; they are not proof
that a tool is active.

When a tool-enabled runtime asks for permission, the TUI can show a permission
prompt backed by Raygent's permission handler. Raygent may offer choices for
the current request, the current session, or a persistent rule; the TUI relays
only the choices and rule values Raygent supplies. Raygent remains responsible
for applying and persisting those decisions. The TUI does not expose a
`bypassPermissions` path.

## Troubleshooting

`raygent: command not found`

Your shell cannot find the source-checkout launcher. From the Raygent TUI
repository, run:

```bash
scripts/install-raygent-path.sh
```

Then reload your shell config or open a new terminal:

```bash
source ~/.zshrc
command -v raygent
raygent doctor
```

The installer appends the checkout `.venv/bin` directory to PATH. If you do not
want to modify shell config, use the full local path:

```bash
/path/to/raygent_TUI/.venv/bin/raygent
```

`doctor` says the Ink bundle is missing

Rebuild:

```bash
cd /path/to/raygent_TUI/ui-tui
npm run build
```

Provider row says the API key is missing

Confirm the key is in the Raygent TUI repo `.env`, or set
`RAYGENT_TUI_ENV_FILE` to the env file you want. Restart the TUI after changing
the file.

The session still uses the fake provider

Provider/model choices must reach `session.create`. Use `/sessions`, choose
`+new`, select the provider/model/preset, then chat. If the current session
already has conversation, `/model` is metadata-only and will not rebuild the
runtime.

`/sessions` does not create a new session immediately

That is expected. Bare `/sessions` opens the overlay. Select the `+new` row, or
use typed `/sessions new <model> --provider <profile> --preset <preset>`.

`full_developer` is blocked

That legacy name was replaced by `developer`. Use the picker path and confirm
the developer acknowledgement descriptions when you want mutation or shell
authority.

## Verification Commands

For source contributors:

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

Automated verification should remain fake/no-network unless a human operator
explicitly runs a real-provider smoke.

## Staged Work

Still staged after RTUIH-017:

- published registry release automation and external clean-machine install
  checks beyond the local wheel workflow;
- exact in-flight process resurrection, mid-token resume, and mid-tool-call
  resume after the old process exited;
- raw tool-result body browsing beyond bounded task-output artifacts and
  checkpoint diff previews;
- live hidden reasoning content or reasoning deltas beyond Raygent's safe
  availability marker;
- provider credential save/delete UI;
- personal preset authoring/storage.
