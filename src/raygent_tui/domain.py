from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Mapping


Severity = Literal["info", "warning", "error"]
SessionSource = Literal["replay", "live", "demo"]
TimelineKind = Literal[
    "session.metadata",
    "message.user",
    "message.assistant",
    "message.system",
    "message.tool",
    "message.other",
    "compact_boundary",
    "content_replacement",
    "tombstone",
    "stream_event",
    "runtime_event",
    "runtime.terminal",
    "runtime.tool_progress",
    "runtime.task_notification",
    "runtime.permission",
]
TaskState = Literal["pending", "running", "completed", "failed", "killed", "unknown"]
DecisionState = Literal["pending", "allowed", "resolved", "denied", "unknown"]


@dataclass(frozen=True)
class TimelineEvent:
    """Operator-facing event derived from a Raygent runtime or transcript fact."""

    id: str
    kind: TimelineKind
    title: str
    created_at: float | None = None
    detail: str = ""
    severity: Severity = "info"
    agent_id: str | None = None
    source_type: str = ""
    source_id: str | None = None
    debug: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TaskOrWorkerSummary:
    """Read model for Raygent task, worker, teammate, or remote-agent state."""

    id: str
    label: str
    state: TaskState
    kind: str = "task"
    detail: str = ""
    agent_id: str | None = None
    started_at: float | None = None
    ended_at: float | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class DecisionSummary:
    """Read model for human decisions Raygent asks an operator to make."""

    id: str
    prompt: str
    state: DecisionState = "pending"
    kind: str = "permission"
    detail: str = ""
    source_id: str | None = None
    agent_id: str | None = None
    reason: str = ""
    tool_name: str | None = None
    tool_input: Mapping[str, Any] = field(default_factory=dict)
    affected_scope: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionSummary:
    """Compact operator view of one Raygent session."""

    id: str
    source: SessionSource
    label: str | None = None
    cwd: str | None = None
    mode: str | None = None
    started_at: float | None = None
    updated_at: float | None = None
    message_count: int = 0
    compact_boundary_count: int = 0
    stream_event_count: int = 0
    content_replacement_count: int = 0
    tombstone_count: int = 0
    sidechain_agent_ids: tuple[str, ...] = ()
    warning_count: int = 0


@dataclass(frozen=True)
class OperatorSession:
    """Full read-only operator view for a session."""

    summary: SessionSummary
    timeline: tuple[TimelineEvent, ...] = ()
    tasks: tuple[TaskOrWorkerSummary, ...] = ()
    decisions: tuple[DecisionSummary, ...] = ()
    warnings: tuple[str, ...] = ()
