# Raygent TUI

Raygent TUI is a separate operator surface for the Raygent headless agent
harness. The goal is not to turn Raygent into a product UI. The goal is to give
humans a terminal console for long-term work while Raygent remains a reusable
runtime for scripts, daemons, web UIs, evals, and tests.

## Current Slice

This initial foundation is dependency-free and intentionally small:

- a typed runtime-client protocol;
- a deterministic demo runtime;
- a replay adapter for Raygent-shaped transcript JSONL;
- a text renderer for an operator console;
- a basic CLI and curses-backed TUI entrypoint;
- runtime API and design notes for the real Raygent adapter.

The demo can run before a Raygent daemon/API exists.

```sh
python3 -m raygent_tui status
python3 -m raygent_tui events --json
python3 -m raygent_tui review path/to/transcript.jsonl
python3 -m raygent_tui tui
```

From a checkout without installing the package:

```sh
PYTHONPATH=src python3 -m raygent_tui status
PYTHONPATH=src python3 -m raygent_tui review path/to/transcript.jsonl --debug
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

1. Stabilize the runtime API shape against Raygent's existing events and state.
2. Add an adapter that can read a Raygent snapshot and event stream.
3. Replace the demo runtime with local/daemon attach modes.
4. Add richer TUI navigation for objectives, tasks, decisions, artifacts, and
   long-running workers.
5. Add exports and replay tools for long-term work review.
