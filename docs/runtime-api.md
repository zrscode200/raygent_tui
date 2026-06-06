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

This foundation does not attach to a daemon, mutate Raygent state, execute real
tools, bypass permission policy, or choose a TUI framework. Rich has been
adopted for enhanced CLI rendering and Textual for the interactive TUI surface
(workspace home, session review, keyboard navigation via `raygent-tui tui`).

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

The next product step after this slice is deciding the richer TUI framework and
operator workspace layout. Daemon or socket transport should wait until replay,
in-process observation, and decision flow prove what must cross a process
boundary.
