# Raygent TUI

Raygent TUI is a Hermes-style terminal UI for the Raygent headless agent
harness. The active product direction is the `epic/hermes_tui_adaption` branch:
an Ink/TypeScript terminal interface backed by a thin Python gateway over the
Raygent SDK.

The TUI is a product shell. Raygent remains the runtime/kernel owner for model
calls, sessions, tools, permissions, transcripts, task output, and future
runtime identity facts. The gateway translates between the Ink UI protocol and
Raygent-owned runtime APIs; it does not turn this repository into a Raygent
fork or a parallel runtime.

## Current State

RTUIH-002 establishes the first usable core-chat shell:

- `ui-tui/` contains the Ink/React terminal UI adapted from Hermes under the
  retained MIT attribution.
- `tui_gateway/` is the Python stdio JSON-RPC gateway spawned by the UI.
- The gateway can create a fake-provider-safe Raygent SDK session with
  `tools="none"` and `context="none"`.
- The UI can create a session, submit prompts with Enter, and render ordered
  user/assistant turns in the main transcript.
- The gateway exposes the minimal core-chat compatibility RPCs the current
  shell calls during startup and prompt flow: `config.get`, `commands.catalog`,
  `setup.status`, `session.create`, `prompt.submit`/`session.prompt`,
  `session.interrupt`/`session.abort`, `session.close`,
  `session.active_list`, `session.title`, `input.detect_drop`, and
  `terminal.resize`.
- Provider injection is optional and supports either an import string or a
  structured `{ ref, config }` mapping. Omitting it uses the no-network fake
  provider.

Still staged for later RTUIH groups:

- token-level deltas, reasoning display, tool progress, and richer kernel
  events;
- real provider credential paths and provider SDK ownership decisions;
- permission prompts and model/session overlays;
- completion, paste/path ergonomics, `$EDITOR`, launcher, packaging, and visual
  polish.

## Running Locally

From the repository root:

```bash
cd ui-tui
npm run dev
```

The built entrypoint is:

```bash
cd ui-tui
npm run build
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
.venv/bin/python -B -m unittest tests.test_tui_gateway_session tests.test_tui_gateway_handshake -v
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

- No Raygent source edits are required for RTUIH-002.
- No provider/network calls happen in the default test path.
- No credentials are read or stored by the core gateway.
- The fake provider is for local no-network development only.
- The TUI does not own Raygent tool execution or permission policy.
- Hermes attribution remains in the adapted UI tree where required.
