from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from typing import Literal, TypeAlias, Union


EventChannel: TypeAlias = Literal[
    "transcript",
    "activity",
    "approval",
    "artifact",
    "status",
    "diagnostic",
]
EventSeverity: TypeAlias = Literal["info", "warning", "error"]
ToolStatus: TypeAlias = Literal["running", "succeeded", "failed", "cancelled"]
DecisionKind: TypeAlias = Literal["allow", "deny", "approve", "reject"]
MetadataValue: TypeAlias = str | int | float | bool | None
Metadata: TypeAlias = tuple[tuple[str, MetadataValue], ...]


@dataclass(frozen=True)
class DecisionChoice:
    id: str
    label: str
    style: Literal["primary", "normal", "danger"] = "normal"


@dataclass(frozen=True)
class GatewayReadyEvent:
    event_id: str
    seq: int
    session_id: str
    repo: str | None = None
    provider_profile: str | None = None
    model: str | None = None
    capabilities: tuple[str, ...] = ()
    type: Literal["gateway.ready"] = field(default="gateway.ready", init=False)
    channel: Literal["status"] = field(default="status", init=False)


@dataclass(frozen=True)
class SessionInfoEvent:
    event_id: str
    seq: int
    session_id: str
    title: str
    repo: str | None = None
    cwd: str | None = None
    provider_profile: str | None = None
    model: str | None = None
    metadata: Metadata = ()
    type: Literal["session.info"] = field(default="session.info", init=False)
    channel: Literal["status"] = field(default="status", init=False)


@dataclass(frozen=True)
class UserMessageEvent:
    event_id: str
    seq: int
    message_id: str
    text: str
    session_id: str
    turn_id: str | None = None
    type: Literal["message.user"] = field(default="message.user", init=False)
    channel: Literal["transcript"] = field(default="transcript", init=False)


@dataclass(frozen=True)
class AssistantDeltaEvent:
    event_id: str
    seq: int
    message_id: str
    text: str
    session_id: str
    turn_id: str | None = None
    type: Literal["assistant.delta"] = field(default="assistant.delta", init=False)
    channel: Literal["transcript"] = field(default="transcript", init=False)


@dataclass(frozen=True)
class AssistantResultEvent:
    event_id: str
    seq: int
    message_id: str
    text: str
    session_id: str
    turn_id: str | None = None
    status: Literal["complete", "failed", "cancelled"] = "complete"
    type: Literal["assistant.result"] = field(default="assistant.result", init=False)
    channel: Literal["transcript"] = field(default="transcript", init=False)


@dataclass(frozen=True)
class ToolStartedEvent:
    event_id: str
    seq: int
    tool_call_id: str
    name: str
    session_id: str
    turn_id: str | None = None
    input_summary: str = ""
    type: Literal["tool.started"] = field(default="tool.started", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class ToolUpdatedEvent:
    event_id: str
    seq: int
    tool_call_id: str
    session_id: str
    turn_id: str | None = None
    status: ToolStatus = "running"
    output_summary: str = ""
    type: Literal["tool.updated"] = field(default="tool.updated", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class ToolFinishedEvent:
    event_id: str
    seq: int
    tool_call_id: str
    name: str
    session_id: str
    turn_id: str | None = None
    status: ToolStatus = "succeeded"
    output_summary: str = ""
    duration_ms: int | None = None
    type: Literal["tool.finished"] = field(default="tool.finished", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class ApprovalRequestEvent:
    event_id: str
    seq: int
    request_id: str
    title: str
    reason: str
    session_id: str
    turn_id: str | None = None
    choices: tuple[DecisionChoice, ...] = ()
    type: Literal["approval.request"] = field(default="approval.request", init=False)
    channel: Literal["approval"] = field(default="approval", init=False)


@dataclass(frozen=True)
class ApprovalResultEvent:
    event_id: str
    seq: int
    request_id: str
    decision: Literal["approve", "reject"]
    session_id: str
    turn_id: str | None = None
    reason: str = ""
    choice_id: str | None = None
    type: Literal["approval.result"] = field(default="approval.result", init=False)
    channel: Literal["approval"] = field(default="approval", init=False)


@dataclass(frozen=True)
class PermissionRequestEvent:
    event_id: str
    seq: int
    request_id: str
    tool_name: str
    reason: str
    session_id: str
    turn_id: str | None = None
    input_summary: str = ""
    affected_scope: str = ""
    choices: tuple[DecisionChoice, ...] = ()
    type: Literal["permission.request"] = field(default="permission.request", init=False)
    channel: Literal["approval"] = field(default="approval", init=False)


@dataclass(frozen=True)
class PermissionResultEvent:
    event_id: str
    seq: int
    request_id: str
    decision: Literal["allow", "deny"]
    session_id: str
    turn_id: str | None = None
    reason: str = ""
    choice_id: str | None = None
    type: Literal["permission.result"] = field(default="permission.result", init=False)
    channel: Literal["approval"] = field(default="approval", init=False)


@dataclass(frozen=True)
class GoalStatusEvent:
    event_id: str
    seq: int
    goal_id: str
    session_id: str
    status: str
    objective: str = ""
    detail: str = ""
    turn_count: int | None = None
    tokens_used: int | None = None
    token_budget: int | None = None
    blocked_turn_count: int | None = None
    metadata: Metadata = ()
    type: Literal["goal.status"] = field(default="goal.status", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class GoalRuntimeEvent:
    event_id: str
    seq: int
    goal_id: str
    session_id: str
    event_type: str
    status: str
    detail: str = ""
    metadata: Metadata = ()
    type: Literal["goal.event"] = field(default="goal.event", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class ArtifactAvailableEvent:
    event_id: str
    seq: int
    artifact_id: str
    kind: str
    session_id: str
    owner_id: str | None = None
    status: str = "available"
    summary: str = ""
    path: str | None = None
    uri: str | None = None
    metadata: Metadata = ()
    type: Literal["artifact.available"] = field(default="artifact.available", init=False)
    channel: Literal["artifact"] = field(default="artifact", init=False)


@dataclass(frozen=True)
class RuntimeObjectEvent:
    event_id: str
    seq: int
    object_kind: Literal["task", "worker"]
    object_id: str
    session_id: str
    state: str
    label: str = ""
    detail: str = ""
    owner_id: str | None = None
    source_id: str | None = None
    metadata: Metadata = ()
    type: Literal["runtime.object"] = field(default="runtime.object", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class TranscriptSearchMatchEvent:
    event_id: str
    seq: int
    match_id: str
    session_id: str
    role: str
    snippet: str
    score: int | None = None
    order: int | None = None
    created_at: float | None = None
    runtime_session_id: str | None = None
    agent_id: str | None = None
    is_sidechain: bool = False
    source_path: str | None = None
    snippet_truncated: bool = False
    metadata: Metadata = ()
    type: Literal["transcript.search.match"] = field(
        default="transcript.search.match",
        init=False,
    )
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class KernelEventObservedEvent:
    event_id: str
    seq: int
    kernel_event_id: str
    session_id: str
    event_type: str
    source: str
    summary: str
    severity: EventSeverity = "info"
    runtime_session_id: str | None = None
    agent_id: str | None = None
    turn_id: str | None = None
    sequence: int | None = None
    created_at: float | None = None
    metadata: Metadata = ()
    type: Literal["kernel.event"] = field(default="kernel.event", init=False)
    channel: Literal["activity"] = field(default="activity", init=False)


@dataclass(frozen=True)
class StatusNoticeEvent:
    event_id: str
    seq: int
    title: str
    detail: str = ""
    severity: EventSeverity = "info"
    type: Literal["status.notice"] = field(default="status.notice", init=False)
    channel: Literal["status"] = field(default="status", init=False)


@dataclass(frozen=True)
class ErrorEvent:
    event_id: str
    seq: int
    title: str
    detail: str = ""
    code: str = "runtime_error"
    recoverable: bool = False
    type: Literal["error"] = field(default="error", init=False)
    channel: Literal["status"] = field(default="status", init=False)


@dataclass(frozen=True)
class GatewayLogEvent:
    event_id: str
    seq: int
    message: str
    source: str = "gateway"
    severity: EventSeverity = "info"
    metadata: Metadata = ()
    type: Literal["gateway.log"] = field(default="gateway.log", init=False)
    channel: Literal["diagnostic"] = field(default="diagnostic", init=False)
    transcript_visible: bool = field(default=False, init=False)


ProductEvent: TypeAlias = Union[
    GatewayReadyEvent,
    SessionInfoEvent,
    UserMessageEvent,
    AssistantDeltaEvent,
    AssistantResultEvent,
    ToolStartedEvent,
    ToolUpdatedEvent,
    ToolFinishedEvent,
    ApprovalRequestEvent,
    ApprovalResultEvent,
    PermissionRequestEvent,
    PermissionResultEvent,
    GoalStatusEvent,
    GoalRuntimeEvent,
    ArtifactAvailableEvent,
    RuntimeObjectEvent,
    TranscriptSearchMatchEvent,
    KernelEventObservedEvent,
    StatusNoticeEvent,
    ErrorEvent,
    GatewayLogEvent,
]


def event_to_dict(event: ProductEvent) -> dict[str, object]:
    return _dataclass_to_dict(event)


def is_transcript_event(event: ProductEvent) -> bool:
    return getattr(event, "channel", None) == "transcript"


def transcript_events(events: tuple[ProductEvent, ...]) -> tuple[ProductEvent, ...]:
    return tuple(event for event in events if is_transcript_event(event))


def diagnostic_events(events: tuple[ProductEvent, ...]) -> tuple[ProductEvent, ...]:
    return tuple(event for event in events if getattr(event, "channel", None) == "diagnostic")


def _dataclass_to_dict(value: object) -> dict[str, object]:
    if not is_dataclass(value):
        raise TypeError(f"expected dataclass instance, got {type(value).__name__}")
    result: dict[str, object] = {}
    for field in fields(value):
        raw_value = getattr(value, field.name)
        if field.name == "metadata":
            result[field.name] = _metadata_to_dict(raw_value)
        else:
            result[field.name] = _to_jsonish(raw_value)
    return result


def _to_jsonish(value: object) -> object:
    if is_dataclass(value):
        return _dataclass_to_dict(value)
    if isinstance(value, tuple):
        return [_to_jsonish(item) for item in value]
    if isinstance(value, list):
        return [_to_jsonish(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_jsonish(item_value) for key, item_value in value.items()}
    return value


def _metadata_to_dict(value: object) -> dict[str, object]:
    if not isinstance(value, tuple):
        return {}
    return {
        str(key): _to_jsonish(item_value)
        for key, item_value in value
        if isinstance(key, str)
    }


__all__ = [
    "ApprovalRequestEvent",
    "ApprovalResultEvent",
    "ArtifactAvailableEvent",
    "AssistantDeltaEvent",
    "AssistantResultEvent",
    "DecisionChoice",
    "ErrorEvent",
    "EventChannel",
    "EventSeverity",
    "GatewayLogEvent",
    "GatewayReadyEvent",
    "GoalRuntimeEvent",
    "GoalStatusEvent",
    "KernelEventObservedEvent",
    "Metadata",
    "MetadataValue",
    "PermissionRequestEvent",
    "PermissionResultEvent",
    "ProductEvent",
    "RuntimeObjectEvent",
    "SessionInfoEvent",
    "StatusNoticeEvent",
    "ToolFinishedEvent",
    "ToolStartedEvent",
    "ToolStatus",
    "ToolUpdatedEvent",
    "TranscriptSearchMatchEvent",
    "UserMessageEvent",
    "diagnostic_events",
    "event_to_dict",
    "is_transcript_event",
    "transcript_events",
]
