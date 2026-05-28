# Raygent Runtime API For Operator Clients

This document sketches the boundary Raygent TUI expects from a Raygent runtime
adapter. It is deliberately protocol-level rather than framework-level.

## Snapshot

The TUI needs a current snapshot that can be rendered without replaying the full
history.

```python
RuntimeSnapshot(
    workspace=Workspace(...),
    objective=Objective(...),
    threads=(ThreadSummary(...), ...),
    tasks=(TaskSummary(...), ...),
    workers=(WorkerSummary(...), ...),
    pending_questions=(PendingQuestion(...), ...),
    recent_events=(RuntimeEvent(...), ...),
)
```

The snapshot should be cheap enough to poll and complete enough to recover UI
state after reconnect.

## Event Stream

The TUI should subscribe to append-only provider-neutral events:

- `model.started`, `model.delta`, `model.completed`, `model.failed`;
- `tool.started`, `tool.progress`, `tool.completed`, `tool.failed`;
- `permission.requested`, `permission.resolved`;
- `task.created`, `task.started`, `task.updated`, `task.completed`,
  `task.failed`;
- `worker.started`, `worker.idle`, `worker.blocked`, `worker.completed`;
- `compaction.started`, `compaction.completed`;
- `memory.recalled`, `memory.extracted`;
- `transcript.persisted`, `replay.loaded`;
- `question.requested`, `question.resolved`;
- `handoff.warning`, `checkpoint.created`.

Events should have stable ids so clients can resume from `after_id`.

## Commands

Operator commands should be explicit and auditable:

- `session.start`;
- `session.resume`;
- `session.cancel`;
- `worker.background`;
- `worker.stop`;
- `permission.approve`;
- `permission.reject`;
- `question.answer`;
- `checkpoint.create`;
- `artifact.annotate`;
- `memory.pin`;
- `export.create`.

The command response should be an event or command receipt, not direct UI text.

## Transport

The first real adapter can be local Python imports for fast iteration. The
longer-term boundary should support an attachable daemon:

- snapshot over request/response;
- events over SSE, WebSocket, or newline-delimited JSON;
- commands over request/response;
- local auth or socket permissions owned by the adapter.

The TUI should not require Raygent to know about terminal layout or keymaps.

