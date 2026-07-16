# Raygent TUI

React + Ink terminal UI for Raygent. TypeScript owns the screen. The Python
gateway owns the bridge to Raygent SDK sessions; Raygent owns model calls, tool
execution, permission policy, and runtime truth.

Operator setup and daily-use guidance live in
[`../docs/user-manual.md`](../docs/user-manual.md). This file focuses on the
Ink UI architecture and protocol details.

Preferred local launch is through the Python package after building the Ink
bundle:

```bash
cd ui-tui
npm run build
cd ..
.venv/bin/raygent doctor
cd /path/to/your/project
/path/to/raygent_TUI/.venv/bin/raygent
```

## What runs

The client entrypoint is `src/entry.tsx`. It exits early if `stdin` is not a TTY, starts `GatewayClient`, then renders `App`.

`GatewayClient` spawns:

```text
python -m tui_gateway.entry
```

Interpreter resolution order is: `RAYGENT_PYTHON` → `PYTHON` → `$VIRTUAL_ENV/bin/python` → `./.venv/bin/python` → `./venv/bin/python` → `python3` (or `python` on Windows).

The transport is newline-delimited JSON-RPC over stdio:

```text
ui-tui/src                  tui_gateway/
-----------                 -------------
entry.tsx                   entry.py
  -> GatewayClient            -> request loop
  -> App                      -> server.py RPC handlers

stdin/stdout: JSON-RPC requests, responses, events
stderr: captured into an in-memory log ring
```

Malformed stdout lines are treated as protocol noise and surfaced as `gateway.protocol_error`. Stderr lines become `gateway.stderr`. Neither writes directly into the terminal.

Current Raygent SDK attach status:

- the Python gateway creates a headless Raygent session through the SDK with
  fake-provider-safe defaults;
- cold `gateway.ready` opens an idle workspace-ready shell instead of creating
  a fake/default backend session. The first prompt or explicit new-session
  flow creates the Raygent session from workspace/profile/draft settings;
- `session.create` emits `session.info` with the minimal Ink `SessionInfo`
  payload (`model`, `skills`, `tools`) plus optional safe scalar facts, bounded
  workspace metadata, and a strict display descriptor containing schema
  version, transport, and named capability reasons;
- provider injection is optional and supports either an import string or
  `{ ref, config }` mapping; omitting it uses the no-network fake provider;
- `prompt.submit` and `session.prompt` run prompts through that session and
  emit `status.update`, `message.start`, and `message.complete`;
- prompt RPCs run as long gateway handlers so the stdin reader can still accept
  `session.interrupt` / `session.abort` while a turn is running;
- every attached Raygent session owns one persistent public display
  subscription on the gateway async runtime. The gateway forwards strict
  schema-v1 events through session-scoped `display.event` envelopes and emits
  only bounded `display.diagnostic` codes when that optional consumer fails;
- `gateway.ready` and `gateway.info` advertise `display.typed_v1` in their
  capability list. Session-specific `session.info.display.capabilities`
  describes tool previews, result excerpts, mutation diffs, child streams,
  live reasoning, reasoning persistence, and settled replay without inferring
  support from a preset;
- compact boundaries and SDK errors retain their narrow status/error paths,
  and metadata-only/redacted kernel events remain Activity-compatible
  `status.update` events. Canonical final assistant text remains
  `message.complete`; the typed display subscription is the sole source for
  rich live chronology;
- same-session multi-turn prompt flow is covered by Python and Node-to-Python
  stdio tests;
- `session.interrupt` and `session.abort` signal Raygent's cooperative abort
  hook and are covered by a mid-turn gateway dispatch regression test;
- the gateway answers the core-chat compatibility RPCs the Hermes-derived UI
  calls at startup and during prompt flow: `config.get`, `commands.catalog`,
  `input.detect_drop`, `terminal.resize`, `session.close`,
  `session.active_list`, `session.activate`, `session.list`,
  `session.most_recent`, `session.resume`, `session.delete`, and
  `session.title`;
- `session.active_list`, `session.activate`, and `session.title` use live
  gateway metadata. `session.list` reads the TUI-owned workspace catalog from
  Raygent's external per-user state root. `session.resume` activates live rows
  or explicitly recovers eligible catalog-only rows into new replay-backed
  Raygent runtimes. Activation and recovery include bounded typed settled
  display replay when supported; transcript anchors place those records among
  canonical prose, and incomplete or mismatched evidence remains a visible
  gap. Catalog rows can be deleted without touching live sessions;
- `setup.status` reports fake-provider dev mode plus bounded real-provider
  readiness rows derived from env/`.env` key presence, optional SDK package
  availability, and provider import availability without exposing secret
  values. It also reports bounded workspace profile facts for the gateway
  workspace cwd;
- `.raygent/project.toml` is a TUI-owned workspace profile file. Valid
  provider/model/preset/runtime defaults are applied by the Python gateway only
  when the operator did not provide explicit session-create fields. TypeScript
  renders the resulting `workspace_profile` summary but does not parse the
  profile file or merge defaults;
- `model.options` returns safe static provider/profile metadata for
  `custom`, `deepseek`, `openai`, and `anthropic`, including no-secret
  readiness fields such as credential/dependency/import status;
- prompt-session model/profile selections are passed into the next
  `session.create`, so a ready selected provider can back the new Raygent
  session;
- `/model` on the idle no-session shell stages draft provider/model settings
  without creating a backend session. The first prompt or next explicit
  new-session flow consumes those settings;
- the sessions overlay `+new` flow can select a new-session Raygent preset
  after provider/model selection. The selected preset is passed to
  `session.create` as Raygent-owned `preset`, safe `overlays`, and bounded
  `preset_options`. Manual typed runtime flags remain accepted for compatibility
  but are no longer the picker surface;
- `model.options` and `preset.options` expose safe Raygent preset descriptors
  for the picker. Descriptor rows are bounded, no-secret, and mark unsupported
  or incompatible presets as disabled instead of pretending they can be started;
- `/preset_agent` switches presets by creating a new Raygent runtime boundary.
  Empty sessions are replaced through create-before-close. Sessions with real
  conversation start a new live gateway session and leave the previous live
  session available. The switch replays only model, workspace cwd, and built-in
  provider profile facts that are visible to the TUI;
- provider-backed prompt-session create failures are shown as bounded
  transcript and Activity errors before prompt submission;
- `config.set key=model` updates only the current gateway session's
  shell-facing model/profile metadata. It does not rebuild the live Raygent
  session, create provider clients, read credentials, or call a model;
- the gateway installs a Raygent `PermissionHandler`-compatible approval bridge
  and the UI carries `approval.request.request_id` back through
  `approval.respond`. Bridge prompts set `allow_session: false`; allow choices
  resolve the current request only, with no durable rule mutation or
  `bypassPermissions` path exposed;
- default sessions keep `tools="none"` and `context="none"`. Tool-enabled
  runtime profiles explicitly attach the permission bridge and remain guarded
  by Raygent permission prompts.

Not implemented yet: credential save/delete from the TUI, provider/runtime
rebuilds for already-live sessions, exact in-flight process resurrection,
mid-token resume, mid-tool-call resume, unrestricted task-output/tool-result
browsing, personal preset authoring, and published install/release packaging
beyond the local source-checkout launch path. Public display events must not
expose hidden reasoning, raw provider or transcript payloads, arbitrary tool
input/result bodies, content-opt-in kernel data, secrets, or raw local paths.

## Running it

Preferred local source-checkout launch after building the bundle:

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
without a subcommand to open the active Ink shell. The Python CLI launches
`node ui-tui/dist/entry.js` from the TUI app root, and the Ink app starts the
Python gateway over stdio. The Raygent workspace cwd is separate: by default it
is the directory where the operator invoked `raygent`, and `--cwd <path>`
selects another existing readable project directory.
If `raygent` is not found after running the path installer, reload your shell
config or open a new terminal.

`raygent doctor` runs without a TTY and checks the TUI app root, workspace cwd,
Node 20+, the built Ink bundle, gateway Python, `tui_gateway`, and
`raygent_harness` imports before launch. Published wheel/pipx-style packaging
that embeds or locates the Ink bundle outside the source checkout remains
staged.

For real provider smoke, keep credentials outside the UI. Copy `.env.example`
to `.env`, fill only the provider keys you use, or set `RAYGENT_TUI_ENV_FILE`
to another local env file before launch. The picker can show safe readiness
state from env/`.env` presence and optional SDK availability, but it does not
save, delete, display, or transmit secret values as UI metadata. Automated test
runs stay fake/no-network.

For direct UI development:

```bash
cd ui-tui
npm start
```

Local package commands:

```bash
npm run dev
npm start
npm run build
npm run lint
npm run fmt
npm run fix
```

Tests use vitest:

```bash
npm test         # single run
npm run test:watch
```

## App model

`src/app.tsx` is the center of the UI. Heavy logic is split into `src/app/`:

- `createGatewayEventHandler.ts` — maps gateway events to state updates
- `createSlashHandler.ts` — local slash command dispatch
- `useComposerState.ts` — draft, multiline buffer, queue editing
- `useInputHandlers.ts` — keypress routing
- `useTurnState.ts` — agent turn lifecycle
- `overlayStore.ts` / `uiStore.ts` — nanostores for overlay and UI state
- `gatewayContext.tsx` — React context for the gateway client
- `constants.ts`, `helpers.ts`, `interfaces.ts`

The top-level `app.tsx` composes these into the Ink tree with `Static` transcript output, a live streaming assistant row, prompt overlays, queue preview, status rule, input line, and completion list.

State managed at the top level includes:

- transcript and streaming state
- queued messages and input history
- session lifecycle
- tool progress and reasoning text
- prompt flows for approval, clarify, sudo, and secret input
- slash command routing
- tab completion and path completion
- theme state from gateway skin data

The UI renders as a normal Ink tree with `Static` transcript output, a live streaming assistant row, prompt overlays, queue preview, status rule, input line, and completion list.

The intro panel is driven by `session.info` and rendered through `branding.tsx`.

## Hotkeys and interactions

Current input behavior is split across `app.tsx`, `components/textInput.tsx`, and the prompt/picker components.

### Main chat input

| Key                             | Behavior                                                                                                                                                |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Enter`                         | Submit the current draft                                                                                                                                |
| empty `Enter` twice             | If queued messages exist and the agent is busy, interrupt the current run. If queued messages exist and the agent is idle, send the next queued message |
| `Shift+Enter` / `Alt+Enter`     | Insert a newline in the current draft                                                                                                                   |
| `\` + `Enter`                   | Append the line to the multiline buffer (fallback for terminals without modifier support)                                                               |
| `Ctrl+C`                        | Interrupt active run, or clear the current draft, or exit if nothing is pending                                                                         |
| `Ctrl+D`                        | Exit only when the composer is empty                                                                                                                    |
| `Ctrl+V` / `Alt+V`              | Paste text first, then fall back to image/path attachment when applicable                                                                               |
| `Tab`                           | Apply the active completion                                                                                                                             |
| `Up/Down`                       | Cycle completions if the completion list is open; otherwise edit queued messages first, then walk input history                                         |
| `PgUp` / `PgDn`                 | Scroll the transcript by half a viewport                                                                                                                |
| `Left/Right`                    | Move the cursor                                                                                                                                         |
| modified `Left/Right`           | Move by word when the terminal sends `Ctrl` or `Meta` with the arrow key                                                                                |
| `Home` / `Ctrl+A`               | Start of line                                                                                                                                           |
| `End` / `Ctrl+E`                | End of line                                                                                                                                             |
| `Backspace`                     | Delete the character to the left of the cursor                                                                                                          |
| `Delete`                        | Delete the character to the right of the cursor                                                                                                         |
| modified `Backspace`            | Delete the previous word                                                                                                                                |
| modified `Delete`               | Delete the next word                                                                                                                                    |
| `Ctrl+W`                        | Delete the previous word                                                                                                                                |
| `Ctrl+U`                        | Delete from the cursor back to the start of the line                                                                                                    |
| `Ctrl+K`                        | Delete from the cursor to the end of the line                                                                                                           |
| `Meta+B` / `Meta+F`             | Move by word                                                                                                                                            |
| `/editor` / `/compose`          | Compose a prompt in `$EDITOR`                                                                                                                          |
| `/sessions`                     | Open the live session switcher                                                                                                                          |
| `/queue list/drop/clear`        | Inspect or manage queued messages                                                                                                                       |
| `/redraw`                       | Redraw / repaint the screen                                                                                                                             |
| `!cmd`                          | Run a shell command through the gateway                                                                                                                 |
| `{!cmd}`                        | Inline shell interpolation before send; queued drafts keep the raw text until they are sent                                                            |

Notes:

- `Tab` only applies completions when completions are present and you are not in multiline mode.
- Queue/history navigation only applies when you are not in multiline mode.
- Global app-action shortcuts are idle-only. Once the composer has text, a multiline buffer, or an actively edited queued message, normal text editing owns the keyboard.

### Prompt and picker modes

| Context                     | Keys                | Behavior                                          |
| --------------------------- | ------------------- | ------------------------------------------------- |
| approval prompt             | `Up/Down`, `Enter`  | Move and confirm the selected approval choice     |
| approval prompt             | `o`, `s`, `a`, `d`  | Quick-pick `once`, `session`, `always`, `deny`    |
| approval prompt             | `Esc`, `Ctrl+C`     | Deny                                              |
| clarify prompt with choices | `Up/Down`, `Enter`  | Move and confirm the selected choice              |
| clarify prompt with choices | single-digit number | Quick-pick the matching numbered choice           |
| clarify prompt with choices | `Enter` on "Other"  | Switch into free-text entry                       |
| clarify free-text mode      | `Enter`             | Submit typed answer                               |
| sudo / secret prompt        | `Enter`             | Submit typed value                                |
| sudo / secret prompt        | `Ctrl+C`            | Cancel by sending an empty response               |
| sessions overlay            | `Up/Down`, `Enter`  | Move/switch live rows; recover catalog rows |
| sessions overlay            | `d`                 | Delete a selected non-live catalog row with confirmation |
| sessions overlay            | `Esc`, `Ctrl+C`     | Close the overlay                                 |

Notes:

- Clarify free-text mode and masked prompts use `ink-text-input`, so text editing there follows the library's default bindings rather than `components/textInput.tsx`.
- When a blocking prompt is open, the main chat input hotkeys are suspended.
- Clarify mode has no dedicated cancel shortcut in the current client. Sudo and secret prompts only expose `Ctrl+C` cancellation from the app-level blocked handler.

### Interaction rules

- Plain text entered while the agent is busy is queued instead of sent immediately.
- Slash commands and `!cmd` do not queue; they execute immediately even while a run is active.
- Queue auto-drains after each assistant response, unless a queued item is currently being edited.
- `Up/Down` prioritizes queued-message editing over history. History only activates when there is no queue to edit.
- Use `/queue list`, `/queue drop <n>`, and `/queue clear` for explicit queue management.
- Queued drafts keep their original `!cmd` and `{!cmd}` text while you edit them. Shell commands and interpolation run when the queued item is actually sent.
- If you load a queued item into the input and resubmit plain text, that queue item is replaced, removed from the queue preview, and promoted to send next. If the agent is still busy, the edited item is moved to the front of the queue and sent after the current run completes.
- Path completion requests are debounced by 60 ms and use gateway `complete.path` for trailing path-like tokens. Slash command completion is local to the TUI command registry; `/model` keeps its dedicated picker flow.
- `/model` opens the provider/model picker. The picker reads metadata through
  `model.options` and sends selected values through the existing
  `/model <model> --provider <profile> --tui-session` command path.
  Credentials stay external; set provider API keys in the environment or repo
  `.env` before creating real provider-backed sessions. In the prompt-session
  flow, selected model/profile values are carried into the next
  `session.create`; on an already-live session, `/model` remains metadata-only
  and does not rebuild the attached Raygent provider.
- In the sessions overlay, selecting a model for the `+new` row continues to a
  Raygent preset step. The selected preset is shown beside the draft prompt and
  carried into the next new prompt session. Existing live sessions are not
  rebuilt by these picker choices. `full_developer` requires a second explicit
  acknowledgement in the picker before the preset flags are emitted.
- The sessions overlay also displays current-workspace catalog rows from
  Raygent's per-user external state root, keyed by workspace path. Repo-local
  `.raygent/tui/session-catalog.json` files are ignored. These rows are
  cataloged product records, not current-process live sessions. Enter/click on
  a catalog-only row calls `session.resume`; eligible rows recover into a new
  replay-backed Raygent runtime, while ineligible rows return bounded recovery
  errors.
- `/preset_agent` opens a preset-only picker using the same descriptor-backed
  rows and full-developer acknowledgement path. Typed forms such as
  `/preset_agent chat` are accepted; unsupported typed presets surface the
  gateway validation error. Custom or non-built-in provider profiles are not
  replayed because the UI does not hold a safe provider-reference contract.
- Text pastes are inserted inline directly into the draft. Nothing is newline-flattened.
- Use slash commands such as `/sessions`, `/redraw`, `/voice`, and `/model` instead of relying on global chords while composing.
- Input history is stored in `~/.raygent/.raygent_history` or under `RAYGENT_HOME`.

## Rendering

Assistant output is rendered in one of two ways:

- if the payload already contains ANSI, `messageLine.tsx` prints it directly
- otherwise `components/markdown.tsx` renders a small Markdown subset into Ink components

The Markdown renderer handles headings, lists, block quotes, tables, fenced code blocks, diff coloring, inline code, emphasis, links, and plain URLs.

Tool/status activity is shown in a live activity lane. Transcript rows stay focused on user/assistant turns.

## Prompt flows

The Python gateway can pause the main loop and request structured input:

- `approval.request`: request-id-scoped allow or deny, answered by
  `approval.respond`
- `clarify.request`: pick from choices or type a custom answer
- `sudo.request`: masked password entry
- `secret.request`: masked value entry for a named env var
- `session.list`: used by `/sessions` to show workspace catalog rows

These are stateful UI branches in `app.tsx`, not separate screens.

## Commands

The local slash handler covers the built-ins that need direct client behavior:

- `/help`
- `/quit`, `/exit`, `/q`
- `/clear`
- `/new`
- `/compact`
- `/resume`
- `/copy`
- `/paste`
- `/details`
- `/logs`
- `/statusbar`, `/sb`
- `/queue`
- `/undo`
- `/retry`

Notes:

- `/copy` sends the selected assistant response through OSC 52.
- `/paste` with no args asks the gateway to attach a clipboard image.
- Text paste remains inline-only; `Cmd+V` / `Ctrl+V` handle layered text/OSC52/image fallback before `/paste` is needed.
- `/details [hidden|collapsed|expanded|cycle]` controls thinking/tool-detail visibility.
- `/statusbar` toggles the status rule on/off.

Anything else falls through to:

1. `slash.exec`
2. `command.dispatch`

Those calls are reserved for a future gateway command registry. The current
Raygent gateway returns bounded local defaults rather than claiming Python-owned
aliases, plugins, skills, or registry-backed commands.

## Event surface

Primary event types the client handles today:

| Event                    | Payload                                         |
| ------------------------ | ----------------------------------------------- |
| `gateway.ready`          | `{ skin, capabilities }`                        |
| `session.info`           | session metadata + named display capabilities   |
| `display.event`          | strict schema-v1 public chronology event        |
| `display.diagnostic`     | `{ code }`                                      |
| `message.start`          | canonical assistant response started            |
| `message.complete`       | `{ text, usage?, status? }`                     |
| `status.update`          | `{ kind, text }`                                |
| `usage.update`           | bounded session usage facts                     |
| `skin.changed`           | gateway-owned resolved skin descriptor          |
| `clarify.request`        | `{ question, choices?, request_id }`            |
| `approval.request`       | `{ request_id, command, description, allow_session? }` |
| `approval.retired`       | `{ request_id, revision }`                      |
| `sudo.request`           | `{ request_id }`                                |
| `secret.request`         | `{ prompt, env_var, request_id }`               |
| `background.complete`    | `{ task_id, text }`                             |
| `error`                  | `{ message }`                                   |
| `gateway.stderr`         | synthesized from child stderr                   |
| `gateway.protocol_error` | synthesized from malformed stdout               |

The `display.event` payload is the closed kernel-owned union:
`assistant.delta`, `reasoning.started`, `reasoning.delta`,
`reasoning.settled`, `tool.queued`, `tool.prepared`, `tool.running`,
`tool.progress`, `tool.settled`, `child.started`, `child.settled`, and
`stream.gap`. Every event retains kernel sequence, scope, provenance, bounds,
and typed effective facts. Lifecycle revisions update one stable transcript
block, and malformed or conflicting events fail display handling closed
without failing prompt/result handling.

The gateway also emits `gateway.ready`, `session.info`, `status.update`,
`usage.update`, `message.start`, canonical `message.complete`,
`approval.request`/`approval.retired` when the permission bridge is used,
`skin.changed`, and `error`. Clarify, sudo, secret, and background events are
separate product-control surfaces; they are not alternate sources of rich
tool or reasoning history.

## Theme model

The client starts with `DEFAULT_THEME` from `theme.ts`, then merges in gateway skin data from `gateway.ready`.

Current branding overrides:

- agent name
- prompt symbol
- welcome text
- goodbye text

Current color overrides:

- banner title, accent, border, body, dim
- label, ok, error, warn

`branding.tsx` uses those values for the logo, session panel, and update notice.

## File map

```text
ui-tui/
  packages/raygent-ink/   forked Ink renderer (local dep)
  src/
    entry.tsx            TTY gate + render()
    app.tsx              top-level Ink tree, composes src/app/*
    gatewayClient.ts     child process + JSON-RPC bridge
    theme.ts             default palette + skin merge
    constants.ts         display constants, hotkeys, tool labels
    types.ts             shared client-side types
    banner.ts            ASCII art data

    app/
      createGatewayEventHandler.ts  event → state mapping
      createSlashHandler.ts         local slash dispatch
      useComposerState.ts           draft + multiline + queue editing
      useInputHandlers.ts           keypress routing
      useTurnState.ts               agent turn lifecycle
      overlayStore.ts               nanostores for overlays
      uiStore.ts                    nanostores for UI flags
      gatewayContext.tsx             React context for gateway client
      constants.ts                  app-level constants
      helpers.ts                    pure helpers
      interfaces.ts                 internal interfaces

    components/
      appChrome.tsx      status bar, input row, completions
      appLayout.tsx      top-level layout composition
      appOverlays.tsx    overlay routing (pickers, prompts)
      branding.tsx       banner + session summary
      markdown.tsx       Markdown-to-Ink renderer
      maskedPrompt.tsx   masked input for sudo / secrets
      messageLine.tsx    transcript rows
      modelPicker.tsx    model switch picker
      prompts.tsx        approval + clarify flows
      queuedMessages.tsx queued input preview
      sessionPicker.tsx  future/cold-session picker support
      textInput.tsx      custom line editor
      thinking.tsx       spinner, reasoning, tool activity

    hooks/
      useCompletion.ts   tab completion (slash + path)
      useInputHistory.ts persistent history navigation
      useQueue.ts        queued message management
      useVirtualHistory.ts in-memory history for pickers

    lib/
      history.ts         persistent input history
      messages.ts        message formatting helpers
      osc52.ts           OSC 52 clipboard copy
      rpc.ts             JSON-RPC type helpers
      text.ts            text helpers, ANSI detection, previews

    types/
      raygent-ink.d.ts    type declarations for @raygent/ink

    __tests__/           vitest suite
```

Related Python side:

```text
tui_gateway/
  entry.py               stdio entrypoint
  server.py              JSON-RPC handlers and event framing
  session.py             Raygent SDK session lifecycle and fake provider
```
