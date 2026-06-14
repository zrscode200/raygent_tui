from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from raygent_tui.product.events import (
    ApprovalRequestEvent,
    ApprovalResultEvent,
    ArtifactAvailableEvent,
    AssistantDeltaEvent,
    AssistantResultEvent,
    ErrorEvent,
    GatewayLogEvent,
    GatewayReadyEvent,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    ToolStartedEvent,
    ToolUpdatedEvent,
    UserMessageEvent,
)


TranscriptRole = Literal["user", "assistant"]
ActivityTone = Literal["info", "waiting", "success", "error"]


@dataclass(frozen=True)
class TranscriptRow:
    object_id: str
    role: TranscriptRole
    text: str
    event_id: str
    streaming: bool = False


@dataclass(frozen=True)
class ActivityRow:
    object_id: str
    label: str
    detail: str
    event_id: str
    tone: ActivityTone = "info"


@dataclass(frozen=True)
class DiagnosticRow:
    object_id: str
    source: str
    message: str
    event_id: str


@dataclass(frozen=True)
class SessionRow:
    session_id: str
    title: str
    repo: str
    provider_model: str
    event_id: str


@dataclass(frozen=True)
class ProductShellState:
    session_id: str
    title: str
    repo: str
    provider_model: str
    status: str
    sessions: tuple[SessionRow, ...]
    transcript: tuple[TranscriptRow, ...]
    activity: tuple[ActivityRow, ...]
    diagnostics: tuple[DiagnosticRow, ...]

    @property
    def diagnostic_count(self) -> int:
        return len(self.diagnostics)

    @property
    def inspector_title(self) -> str:
        return "Diagnostics" if self.diagnostics else "Selection"

    @property
    def inspector_lines(self) -> tuple[str, ...]:
        if self.diagnostics:
            return tuple(
                f"{row.source}: {row.message}"
                for row in self.diagnostics[:4]
            )
        return ("Select an activity or transcript row for details.",)


def build_shell_state(events: tuple[ProductEvent, ...]) -> ProductShellState:
    session_id = "renewed"
    title = "Renewed Raygent Session"
    repo = "(no repo)"
    provider_model = "demo"
    status = "ready"
    discovery_mode = False
    sessions: list[SessionRow] = []
    session_indexes: dict[str, int] = {}
    transcript: list[TranscriptRow] = []
    activity: list[ActivityRow] = []
    diagnostics: list[DiagnosticRow] = []

    for event in events:
        if isinstance(event, GatewayReadyEvent):
            if event.session_id == "session-index":
                discovery_mode = True
                session_id = event.session_id
                title = "Session Discovery"
                repo = event.repo or repo
                provider_model = _provider_model(event.provider_profile, event.model)
                status = "session discovery"
            elif not discovery_mode:
                session_id = event.session_id
                repo = event.repo or repo
                provider_model = _provider_model(event.provider_profile, event.model)
                status = "gateway ready"
        elif isinstance(event, SessionInfoEvent):
            row_repo = event.repo or event.cwd or "(no repo)"
            row_provider_model = _provider_model(event.provider_profile, event.model)
            _upsert_session_row(
                sessions,
                session_indexes,
                SessionRow(
                    session_id=event.session_id,
                    title=event.title,
                    repo=row_repo,
                    provider_model=row_provider_model,
                    event_id=event.event_id,
                ),
            )
            if not discovery_mode:
                session_id = event.session_id
                title = event.title
                repo = row_repo
                provider_model = row_provider_model
        elif isinstance(event, UserMessageEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="user",
                    text=event.text,
                    event_id=event.event_id,
                )
            )
        elif isinstance(event, AssistantDeltaEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="assistant",
                    text=event.text,
                    event_id=event.event_id,
                    streaming=True,
                )
            )
        elif isinstance(event, AssistantResultEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="assistant",
                    text=event.text,
                    event_id=event.event_id,
                    streaming=False,
                )
            )
            status = event.status
        elif isinstance(event, ToolStartedEvent):
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label=f"tool: {event.name}",
                    detail=event.input_summary or "started",
                    event_id=event.event_id,
                )
            )
            status = f"{event.name} running"
        elif isinstance(event, ToolUpdatedEvent):
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label="tool update",
                    detail=event.output_summary or event.status,
                    event_id=event.event_id,
                    tone=_tool_tone(event.status),
                )
            )
        elif isinstance(event, ToolFinishedEvent):
            detail = event.output_summary or event.status
            if event.duration_ms is not None:
                detail = f"{detail} in {event.duration_ms}ms"
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label=f"tool: {event.name}",
                    detail=detail,
                    event_id=event.event_id,
                    tone=_tool_tone(event.status),
                )
            )
        elif isinstance(event, PermissionRequestEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label=f"permission: {event.tool_name}",
                    detail=event.reason,
                    event_id=event.event_id,
                    tone="waiting",
                )
            )
            status = "waiting for permission"
        elif isinstance(event, PermissionResultEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label="permission result",
                    detail=event.decision,
                    event_id=event.event_id,
                    tone="success" if event.decision == "allow" else "error",
                )
            )
        elif isinstance(event, ApprovalRequestEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label=f"approval: {event.title}",
                    detail=event.reason,
                    event_id=event.event_id,
                    tone="waiting",
                )
            )
            status = "waiting for approval"
        elif isinstance(event, ApprovalResultEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label="approval result",
                    detail=event.decision,
                    event_id=event.event_id,
                    tone="success" if event.decision == "approve" else "error",
                )
            )
        elif isinstance(event, ArtifactAvailableEvent):
            activity.append(
                ActivityRow(
                    object_id=event.artifact_id,
                    label=f"artifact: {event.kind}",
                    detail=event.summary or event.status,
                    event_id=event.event_id,
                )
            )
        elif isinstance(event, StatusNoticeEvent):
            status = event.title
            activity.append(
                ActivityRow(
                    object_id=event.event_id,
                    label="status",
                    detail=event.detail or event.title,
                    event_id=event.event_id,
                    tone="error" if event.severity == "error" else "info",
                )
            )
        elif isinstance(event, ErrorEvent):
            status = event.title
            activity.append(
                ActivityRow(
                    object_id=event.event_id,
                    label=f"error: {event.code}",
                    detail=event.detail or event.title,
                    event_id=event.event_id,
                    tone="error",
                )
            )
        elif isinstance(event, GatewayLogEvent):
            diagnostics.append(
                DiagnosticRow(
                    object_id=event.event_id,
                    source=event.source,
                    message=event.message,
                    event_id=event.event_id,
                )
            )

    return ProductShellState(
        session_id=session_id,
        title=title,
        repo=repo,
        provider_model=provider_model,
        status=status,
        sessions=tuple(sessions),
        transcript=tuple(transcript),
        activity=tuple(activity),
        diagnostics=tuple(diagnostics),
    )


def _upsert_session_row(
    sessions: list[SessionRow],
    indexes: dict[str, int],
    row: SessionRow,
) -> None:
    existing = indexes.get(row.session_id)
    if existing is None:
        indexes[row.session_id] = len(sessions)
        sessions.append(row)
        return
    sessions[existing] = row


def _provider_model(provider_profile: str | None, model: str | None) -> str:
    provider = provider_profile or "custom"
    return f"{provider}:{model}" if model else provider


def _tool_tone(status: str) -> ActivityTone:
    if status == "failed":
        return "error"
    if status in {"succeeded", "cancelled"}:
        return "success"
    return "info"


__all__ = [
    "ActivityRow",
    "DiagnosticRow",
    "ProductShellState",
    "SessionRow",
    "TranscriptRow",
    "build_shell_state",
]
