# Raygent TUI Runtime API

This document describes the active `epic/hermes_tui_adaption` runtime boundary:
an Ink/TypeScript UI talks to a thin Python gateway over newline-delimited
JSON-RPC, and the gateway wraps Raygent SDK sessions.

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
- safe shell metadata such as transient session titles and active-list rows.

The gateway may translate current Raygent SDK session facts into UI events. It
must not become a durable catalog, recovery engine, provider credential store,
tool runner, or permission-policy owner.

## Transport

The UI spawns:

```bash
python -m tui_gateway.entry
```

The gateway emits one `gateway.ready` event, then reads one JSON-RPC request per
stdin line and writes responses/events to stdout. Stderr is captured by the UI
as diagnostic log input; malformed stdout is treated as protocol noise.

## Implemented RPC Surface

Core process:

- `gateway.ping`
- `gateway.info`
- `setup.status`

Configuration and startup compatibility:

- `config.get` with `key: "full"` for safe display defaults;
- `config.get` with `key: "mtime"` for a stable synthetic timestamp;
- scalar `config.get` keys used by local slash/status commands, returning safe
  display/value defaults;
- `commands.catalog`, returning an empty catalog for now;
- `terminal.resize`, acknowledgement only.

Session lifecycle:

- `session.create`;
- `session.close`;
- `session.active_list`;
- `session.title`;
- `session.interrupt`;
- `session.abort`.

Prompt flow:

- `prompt.submit`;
- `session.prompt`;
- `input.detect_drop`, returning `matched: false` until file/drop handling is
  intentionally implemented.

## Emitted Events

RTUIH-002 gateway emissions are intentionally narrow:

- `gateway.ready`;
- `session.info`;
- `status.update`;
- `message.start`;
- `message.complete`;
- `error`.

The Ink client still contains handlers for richer Hermes-seeded events such as
token deltas, reasoning, tool progress, approvals, clarify prompts, and
background tasks. Those are client capabilities, not claims that the current
Raygent gateway emits them yet.

## Session Metadata

`GatewaySessionManager` keeps an in-memory map of currently attached sessions.
It records:

- session id;
- safe `SessionInfo` facts;
- created/last-active timestamps;
- approximate message count for UI listing;
- transient title.

This is not a durable session index. It is only the current gateway process's
view of sessions it created. `session.resume`, `session.activate`, and durable
most-recent recovery are intentionally not implemented in RTUIH-002.

## Safety Defaults

Default local execution uses `StaticGatewayProvider`, which makes no network
calls. Gateway-created Raygent sessions pass:

```text
tools="none"
context="none"
```

Provider injection is opt-in through an import string or structured
`{ ref, config }` mapping. Provider SDKs, credentials, clients, and real network
calls remain outside the default RTUIH-002 path.

## Verification Anchors

Focused checks:

```bash
.venv/bin/python -B -m unittest tests.test_tui_gateway_session tests.test_tui_gateway_handshake -v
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
