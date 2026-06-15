from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TaskOrWorkerSummary,
    TimelineEvent,
)
from raygent_tui.product.events import (
    ApprovalRequestEvent,
    ApprovalResultEvent,
    AssistantResultEvent,
    ArtifactAvailableEvent,
    EventSeverity,
    GatewayLogEvent,
    GatewayReadyEvent,
    Metadata,
    MetadataValue,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    RuntimeObjectEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    UserMessageEvent,
)
from raygent_tui.product.metadata_safety import is_unsafe_metadata_key


ReplayCapabilities = tuple[str, ...]

DEFAULT_REPLAY_CAPABILITIES: ReplayCapabilities = (
    "session.replay",
    "summary.export",
    "artifact.export",
)


def replay_session_to_events(
    session: OperatorSession,
    *,
    seq_start: int = 1,
    capabilities: ReplayCapabilities = DEFAULT_REPLAY_CAPABILITIES,
) -> tuple[ProductEvent, ...]:
    """Map a read-only replay session into product events."""

    summary = session.summary
    session_id = summary.id
    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"replay-{seq_start:03d}",
            seq=seq_start,
            session_id=session_id,
            repo=summary.cwd,
            provider_profile=summary.mode,
            capabilities=capabilities,
        ),
        SessionInfoEvent(
            event_id=f"replay-{seq_start + 1:03d}",
            seq=seq_start + 1,
            session_id=session_id,
            title=_session_title(summary),
            repo=summary.cwd,
            cwd=summary.cwd,
            provider_profile=summary.mode,
            metadata=_session_summary_metadata(summary),
        ),
    ]
    next_seq = seq_start + 2

    if session.warnings:
        events.append(
            StatusNoticeEvent(
                event_id=f"replay-{next_seq:03d}",
                seq=next_seq,
                title="Replay loaded with warnings",
                detail=f"{len(session.warnings)} warning(s)",
                severity="warning",
            )
        )
        next_seq += 1

    for timeline in session.timeline:
        for event in _timeline_event_to_product_events(
            timeline,
            session_id=session_id,
            seq_start=next_seq,
        ):
            events.append(event)
            next_seq += 1

    for task in session.tasks:
        events.append(
            _runtime_object_event_from_summary(
                task,
                session_id=session_id,
                seq=next_seq,
            )
        )
        next_seq += 1

    for decision in session.decisions:
        events.append(
            _decision_to_product_event(
                decision,
                session_id=session_id,
                seq=next_seq,
            )
        )
        next_seq += 1

    for index, warning in enumerate(session.warnings, start=1):
        events.append(
            GatewayLogEvent(
                event_id=f"replay-{next_seq:03d}",
                seq=next_seq,
                message=warning,
                source=f"replay.warning.{index}",
                severity="warning",
            )
        )
        next_seq += 1

    return tuple(events)


def discovered_session_to_events(
    discovered: DiscoveredSession,
    *,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    """Map one discovered transcript session into product events."""

    summary = discovered.summary
    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"discovery-{seq_start:03d}",
            seq=seq_start,
            session_id=summary.id,
            repo=summary.cwd,
            provider_profile=summary.mode,
            capabilities=("session.open", "session.replay", "summary.export"),
        ),
        SessionInfoEvent(
            event_id=f"discovery-{seq_start + 1:03d}",
            seq=seq_start + 1,
            session_id=summary.id,
            title=_session_title(summary),
            repo=summary.cwd,
            cwd=summary.cwd,
            provider_profile=summary.mode,
            metadata=_session_summary_metadata(
                summary,
                {
                    "index_source": "replay.discovery",
                    "transcript_path": str(discovered.transcript_path),
                    "warning_count": len(discovered.warnings),
                },
            ),
        ),
        StatusNoticeEvent(
            event_id=f"discovery-{seq_start + 2:03d}",
            seq=seq_start + 2,
            title="Session discovered",
            detail=str(discovered.transcript_path),
        ),
    ]
    next_seq = seq_start + 3
    for index, warning in enumerate(discovered.warnings, start=1):
        events.append(
            GatewayLogEvent(
                event_id=f"discovery-{next_seq:03d}",
                seq=next_seq,
                message=warning,
                source=f"session.warning.{index}",
                severity="warning",
            )
        )
        next_seq += 1
    return tuple(events)


def session_discovery_to_events(
    discovery: SessionDiscovery,
    *,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    """Map a discovery scan result into product events without reading sessions."""

    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"discovery-{seq_start:03d}",
            seq=seq_start,
            session_id="session-index",
            repo=str(discovery.base_dir),
            capabilities=("session.open", "session.replay"),
        ),
        StatusNoticeEvent(
            event_id=f"discovery-{seq_start + 1:03d}",
            seq=seq_start + 1,
            title="Session discovery complete",
            detail=f"{len(discovery.sessions)} session(s)",
            severity="warning" if discovery.warnings else "info",
        ),
    ]
    next_seq = seq_start + 2
    for discovered in discovery.sessions:
        for event in discovered_session_to_events(discovered, seq_start=next_seq):
            events.append(event)
            next_seq += 1
    for index, warning in enumerate(discovery.warnings, start=1):
        events.append(
            GatewayLogEvent(
                event_id=f"discovery-{next_seq:03d}",
                seq=next_seq,
                message=warning,
                source=f"discovery.warning.{index}",
                severity="warning",
            )
        )
        next_seq += 1
    return tuple(events)


def replay_workspace_to_events(
    discovery: SessionDiscovery,
    *,
    selected_session_id: str | None = None,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    """Map discovery plus an optional selected replay session into product events."""

    events = list(session_discovery_to_events(discovery, seq_start=seq_start))
    if selected_session_id is None:
        return tuple(events)

    selected = _discovered_session_by_id(discovery, selected_session_id)
    next_seq = _next_seq(events)
    if selected is None:
        return (
            *events,
            *_workspace_problem_events(
                seq_start=next_seq,
                title="Replay session not found",
                detail=f"unknown session id: {selected_session_id}",
                severity="error",
            ),
        )

    try:
        adapter = ReplayAdapter.from_path(selected.transcript_path)
    except (OSError, UnicodeDecodeError) as exc:
        return (
            *events,
            *_workspace_problem_events(
                seq_start=next_seq,
                title="Replay session could not be opened",
                detail=f"{selected.transcript_path}: {exc}",
                severity="error",
            ),
        )

    available = tuple(summary.id for summary in adapter.list_sessions())
    if selected_session_id not in available:
        return (
            *events,
            *_workspace_problem_events(
                seq_start=next_seq,
                title="Replay session not found",
                detail=f"{selected_session_id} missing from {selected.transcript_path}",
                severity="error",
            ),
        )

    session = adapter.get_session(selected_session_id)
    opened = StatusNoticeEvent(
        event_id=f"workspace-{next_seq:03d}",
        seq=next_seq,
        title="Replay session opened",
        detail=str(selected.transcript_path),
        severity="info",
    )
    replay_events = replay_session_to_events(session, seq_start=next_seq + 1)
    return (*events, opened, *replay_events)


def export_summary_to_events(
    payload: Mapping[str, object],
    *,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    """Map a safe export JSON payload into product events."""

    session = _mapping_value(payload.get("session"))
    session_id = _str(session.get("id")) or "export"
    title = _str(session.get("label")) or f"Export {session_id}"
    repo = _str(session.get("cwd"))
    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"export-{seq_start:03d}",
            seq=seq_start,
            session_id=session_id,
            repo=repo,
            provider_profile=_str(session.get("mode")),
            capabilities=("summary.export", "artifact.export"),
        ),
        SessionInfoEvent(
            event_id=f"export-{seq_start + 1:03d}",
            seq=seq_start + 1,
            session_id=session_id,
            title=title,
            repo=repo,
            cwd=repo,
            provider_profile=_str(session.get("mode")),
            metadata=_safe_metadata(
                {
                    "index_source": "export.summary",
                    "schema": _str(payload.get("schema")),
                    "export_type": _str(payload.get("type")),
                    "artifact_count": len(_export_artifact_payloads(payload)),
                },
                session,
            ),
        ),
    ]
    next_seq = seq_start + 2
    artifact_payloads = _export_artifact_payloads(payload)
    for artifact in artifact_payloads:
        event = artifact_summary_to_event(
            artifact,
            session_id=session_id,
            seq=next_seq,
            event_id=f"export-{next_seq:03d}",
        )
        if event is None:
            continue
        events.append(event)
        next_seq += 1
    return tuple(events)


def artifact_summary_to_event(
    summary: Mapping[str, object],
    *,
    session_id: str,
    seq: int,
    event_id: str | None = None,
    owner_id: str | None = None,
) -> ArtifactAvailableEvent | None:
    """Build an artifact event from an already safe summary mapping."""

    artifact_id = (
        _str(summary.get("artifact_id"))
        or _str(summary.get("id"))
        or _str(summary.get("output_id"))
    )
    kind = _str(summary.get("kind"))
    if not artifact_id or not kind:
        return None

    nested_metadata = _mapping_value(summary.get("metadata"))
    metadata = _safe_metadata(
        nested_metadata,
        summary,
    )
    artifact_path = _str(summary.get("path")) or _str(nested_metadata.get("path"))
    uri = _str(summary.get("uri"))
    status = (
        _str(summary.get("status"))
        or _str(nested_metadata.get("status"))
        or "available"
    )
    description = (
        _str(summary.get("description"))
        or _str(summary.get("label"))
        or kind
    )
    return ArtifactAvailableEvent(
        event_id=event_id or f"artifact-{seq:03d}",
        seq=seq,
        artifact_id=artifact_id,
        kind=kind,
        session_id=session_id,
        owner_id=owner_id or _str(summary.get("owner_id")),
        status=status,
        summary=description,
        path=artifact_path,
        uri=uri,
        metadata=metadata,
    )


def _timeline_event_to_product_events(
    event: TimelineEvent,
    *,
    session_id: str,
    seq_start: int,
) -> tuple[ProductEvent, ...]:
    if event.kind == "message.user":
        return (
            UserMessageEvent(
                event_id=f"replay-{seq_start:03d}",
                seq=seq_start,
                message_id=event.id,
                text=event.detail or event.title,
                session_id=session_id,
            ),
        )
    if event.kind == "message.assistant":
        return (
            AssistantResultEvent(
                event_id=f"replay-{seq_start:03d}",
                seq=seq_start,
                message_id=event.id,
                text=event.detail or event.title,
                session_id=session_id,
            ),
        )
    if event.kind in {"message.tool", "runtime.tool_progress"}:
        return (
            ToolFinishedEvent(
                event_id=f"replay-{seq_start:03d}",
                seq=seq_start,
                tool_call_id=event.source_id or event.id,
                name=(
                    _event_field(event, "name")
                    or _event_field(event, "tool_name")
                    or event.title
                ),
                session_id=session_id,
                output_summary=event.detail,
                status="failed" if event.severity == "error" else "succeeded",
            ),
        )
    if event.kind == "runtime.permission":
        return (
            _permission_timeline_event_to_product(
                event,
                session_id=session_id,
                seq=seq_start,
            ),
        )

    artifact_events: list[ProductEvent] = []
    for index, artifact in enumerate(
        _artifact_payloads_from_timeline_event(event),
        start=0,
    ):
        mapped = artifact_summary_to_event(
            artifact,
            session_id=session_id,
            seq=seq_start + index,
            event_id=f"replay-{seq_start + index:03d}",
            owner_id=event.id,
        )
        if mapped is not None:
            artifact_events.append(mapped)
    if artifact_events:
        return tuple(artifact_events)

    if event.kind in {
        "session.metadata",
        "message.system",
        "message.other",
        "compact_boundary",
        "content_replacement",
        "tombstone",
        "stream_event",
        "runtime_event",
        "runtime.terminal",
        "runtime.task_notification",
    }:
        return (
            GatewayLogEvent(
                event_id=f"replay-{seq_start:03d}",
                seq=seq_start,
                message=event.detail or event.title,
                source=event.kind,
                severity=event.severity,
                metadata=_safe_metadata(_event_metadata(event)),
            ),
        )
    return ()


def _runtime_object_event_from_summary(
    summary: TaskOrWorkerSummary,
    *,
    session_id: str,
    seq: int,
) -> RuntimeObjectEvent:
    object_kind = _runtime_object_kind(summary.kind)
    return RuntimeObjectEvent(
        event_id=f"replay-runtime-object-{seq:03d}",
        seq=seq,
        object_kind=object_kind,
        object_id=summary.id,
        session_id=session_id,
        state=summary.state,
        label=summary.label,
        detail=summary.detail,
        owner_id=summary.agent_id,
        source_id=summary.source_id,
        metadata=_safe_metadata(
            {
                "kind": summary.kind,
                "source": "session.task_summary",
                "started_at": summary.started_at,
                "ended_at": summary.ended_at,
            }
        ),
    )


def _runtime_object_kind(value: str) -> Literal["task", "worker"]:
    if value in {"worker", "agent", "local_agent", "remote_agent", "teammate"}:
        return "worker"
    return "task"


def _permission_timeline_event_to_product(
    event: TimelineEvent,
    *,
    session_id: str,
    seq: int,
) -> ProductEvent:
    state = _event_field(event, "state") or _event_field(event, "decision")
    request_id = _event_field(event, "request_id") or event.source_id or event.id
    tool_name = _event_field(event, "tool_name") or _event_field(event, "name") or "permission"
    if state in {"allowed", "allow", "resolved"}:
        return PermissionResultEvent(
            event_id=f"replay-{seq:03d}",
            seq=seq,
            request_id=request_id,
            decision="allow",
            session_id=session_id,
            reason=event.detail or event.title,
        )
    if state in {"denied", "deny", "rejected", "reject"}:
        return PermissionResultEvent(
            event_id=f"replay-{seq:03d}",
            seq=seq,
            request_id=request_id,
            decision="deny",
            session_id=session_id,
            reason=event.detail or event.title,
        )
    return PermissionRequestEvent(
        event_id=f"replay-{seq:03d}",
        seq=seq,
        request_id=request_id,
        tool_name=tool_name,
        reason=_event_field(event, "reason") or event.detail or event.title,
        session_id=session_id,
        input_summary=_event_field(event, "scope") or "",
    )


def _decision_to_product_event(
    decision: DecisionSummary,
    *,
    session_id: str,
    seq: int,
) -> ProductEvent:
    if decision.kind == "approval":
        if decision.state == "pending":
            return ApprovalRequestEvent(
                event_id=f"replay-{seq:03d}",
                seq=seq,
                request_id=decision.id,
                title=decision.prompt,
                reason=decision.reason or decision.detail,
                session_id=session_id,
            )
        return ApprovalResultEvent(
            event_id=f"replay-{seq:03d}",
            seq=seq,
            request_id=decision.id,
            decision="reject" if decision.state == "denied" else "approve",
            session_id=session_id,
            reason=decision.reason or decision.detail,
        )
    if decision.state == "pending":
        return PermissionRequestEvent(
            event_id=f"replay-{seq:03d}",
            seq=seq,
            request_id=decision.id,
            tool_name=decision.tool_name or decision.kind,
            reason=decision.reason or decision.prompt,
            session_id=session_id,
            input_summary=decision.detail or decision.affected_scope,
            affected_scope=decision.affected_scope,
        )
    return PermissionResultEvent(
        event_id=f"replay-{seq:03d}",
        seq=seq,
        request_id=decision.id,
        decision="deny" if decision.state == "denied" else "allow",
        session_id=session_id,
        reason=decision.reason or decision.detail,
    )


def _session_summary_metadata(
    summary: SessionSummary,
    extra: Mapping[str, object] | None = None,
) -> Metadata:
    values: dict[str, object] = {
        "index_source": "replay.session",
        "source": summary.source,
        "started_at": summary.started_at,
        "updated_at": summary.updated_at,
        "message_count": summary.message_count,
        "compact_boundary_count": summary.compact_boundary_count,
        "stream_event_count": summary.stream_event_count,
        "content_replacement_count": summary.content_replacement_count,
        "tombstone_count": summary.tombstone_count,
        "sidechain_agent_count": len(summary.sidechain_agent_ids),
        "warning_count": summary.warning_count,
    }
    if extra:
        values.update(extra)
    return _safe_metadata(values)


def _discovered_session_by_id(
    discovery: SessionDiscovery,
    session_id: str,
) -> DiscoveredSession | None:
    return next(
        (
            discovered
            for discovered in discovery.sessions
            if discovered.summary.id == session_id
        ),
        None,
    )


def _next_seq(events: Sequence[ProductEvent]) -> int:
    if not events:
        return 1
    return max(event.seq for event in events) + 1


def _workspace_problem_events(
    *,
    seq_start: int,
    title: str,
    detail: str,
    severity: EventSeverity,
) -> tuple[ProductEvent, ProductEvent]:
    return (
        StatusNoticeEvent(
            event_id=f"workspace-{seq_start:03d}",
            seq=seq_start,
            title=title,
            detail=detail,
            severity=severity,
        ),
        GatewayLogEvent(
            event_id=f"workspace-{seq_start + 1:03d}",
            seq=seq_start + 1,
            message=detail,
            source="replay.workspace",
            severity=severity,
        ),
    )


def _artifact_payloads_from_timeline_event(
    event: TimelineEvent,
) -> tuple[Mapping[str, object], ...]:
    raw_event = _raw_stream_event(event)
    if not raw_event:
        return ()
    payloads: list[Mapping[str, object]] = []
    raw_artifacts = raw_event.get("artifacts")
    if isinstance(raw_artifacts, Sequence) and not isinstance(
        raw_artifacts,
        (str, bytes),
    ):
        payloads.extend(item for item in raw_artifacts if isinstance(item, Mapping))
    raw_artifact = raw_event.get("artifact")
    if isinstance(raw_artifact, Mapping):
        payloads.append(raw_artifact)
    direct_kind = _artifact_kind_from_event_type(_str(raw_event.get("type")) or event.kind)
    if not payloads and direct_kind is not None:
        payloads.append(
            {**raw_event, "kind": _str(raw_event.get("kind")) or direct_kind}
        )
    return tuple(payloads)


def _raw_stream_event(event: TimelineEvent) -> Mapping[str, object]:
    debug = event.debug
    nested = debug.get("event") if isinstance(debug, Mapping) else None
    if isinstance(nested, Mapping):
        return nested
    if isinstance(debug, Mapping):
        return debug
    return {}


def _export_artifact_payloads(
    payload: Mapping[str, object],
) -> tuple[Mapping[str, object], ...]:
    artifact = payload.get("artifact")
    if isinstance(artifact, Mapping):
        return (artifact,)
    artifacts = payload.get("artifacts")
    if isinstance(artifacts, Sequence) and not isinstance(artifacts, (str, bytes)):
        return tuple(item for item in artifacts if isinstance(item, Mapping))
    return ()


def _event_metadata(event: TimelineEvent) -> Mapping[str, object]:
    raw_event = _raw_stream_event(event)
    if raw_event:
        return raw_event
    if isinstance(event.debug, Mapping):
        return event.debug
    return {}


def _event_field(event: TimelineEvent, key: str) -> str:
    raw_event = _raw_stream_event(event)
    for mapping in (raw_event, event.debug):
        if isinstance(mapping, Mapping):
            value = mapping.get(key)
            if isinstance(value, str) and value:
                return value
    return ""


def _session_title(summary: SessionSummary) -> str:
    return summary.label or f"Raygent replay {summary.id}"


def _artifact_kind_from_event_type(event_type: str) -> str | None:
    lowered = event_type.strip().lower()
    if not lowered:
        return None
    if "diff" in lowered:
        return "diff"
    if "test" in lowered and "result" in lowered:
        return "test_result"
    if "lint" in lowered and "result" in lowered:
        return "lint_result"
    if "task_output" in lowered or "task-output" in lowered:
        return "task_output"
    if "artifact" in lowered:
        return "artifact"
    return None


_ARTIFACT_METADATA_OMIT_KEYS = frozenset(
    {
        "artifact",
        "artifact_id",
        "artifacts",
        "authorization",
        "body",
        "content",
        "credential",
        "description",
        "id",
        "input",
        "kind",
        "message",
        "metadata",
        "output",
        "payload",
        "prompt",
        "raw",
        "raw_payload",
        "request",
        "response",
        "secret",
        "text",
        "token",
        "tool_args",
        "tool_input",
        "type",
        "uri",
    }
)
def _safe_metadata(*sources: Mapping[str, object]) -> Metadata:
    values: dict[str, MetadataValue] = {}
    for source in sources:
        for key, value in source.items():
            key_text = str(key)
            if _is_sensitive_metadata_key(key_text):
                continue
            safe_value = _safe_metadata_value(value)
            if safe_value is not _MISSING:
                values[key_text] = safe_value
    return tuple(sorted(values.items()))


def _is_sensitive_metadata_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _ARTIFACT_METADATA_OMIT_KEYS:
        return True
    return is_unsafe_metadata_key(key, allow_token_counters=False)


def _safe_metadata_value(value: object) -> MetadataValue | object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return _MISSING


class _MissingValue:
    pass


_MISSING = _MissingValue()


def _mapping_value(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


__all__ = [
    "DEFAULT_REPLAY_CAPABILITIES",
    "ReplayCapabilities",
    "artifact_summary_to_event",
    "discovered_session_to_events",
    "export_summary_to_events",
    "replay_session_to_events",
    "session_discovery_to_events",
]
