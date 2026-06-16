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
    TranscriptSearchMatchEvent,
    UserMessageEvent,
)
from raygent_tui.product.metadata_safety import is_unsafe_metadata_key


ReplayCapabilities = tuple[str, ...]

DEFAULT_REPLAY_CAPABILITIES: ReplayCapabilities = (
    "session.replay",
    "summary.export",
    "artifact.export",
)
TRANSCRIPT_SEARCH_CAPABILITIES: ReplayCapabilities = (
    "transcript.search",
    "session.replay",
)
_MAX_TRANSCRIPT_SEARCH_SNIPPET_CHARS = 320
_MAX_TASK_OUTPUT_PREVIEW_CHARS = 240
_TASK_OUTPUT_PREVIEW_SENSITIVE_MARKERS = (
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "private_key",
    "secret",
    "token",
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


def transcript_search_result_to_events(
    result: object,
    *,
    session_id: str | None = None,
    seq_start: int = 1,
    capabilities: ReplayCapabilities = TRANSCRIPT_SEARCH_CAPABILITIES,
) -> tuple[ProductEvent, ...]:
    """Map a bounded Raygent transcript search result into product events.

    The mapper intentionally accepts Raygent-shaped objects by attribute rather
    than importing the Raygent package in core TUI paths.
    """

    matches = _sequence_items(_object_attr(result, "matches"))
    warnings = _text_sequence(_object_attr(result, "warnings"))
    scopes = _sequence_items(_object_attr(result, "scopes_searched"))
    read_stats = _sequence_items(_object_attr(result, "read_stats"))
    resolved_session_id = (
        session_id
        or _session_id_from_matches(matches)
        or _session_id_from_scopes(scopes)
        or "transcript-search"
    )
    matched_entry_count = _int_attr(result, "matched_entry_count")
    scanned_entry_count = _int_attr(result, "scanned_entry_count")
    dropped_match_count = _int_attr(result, "dropped_match_count")
    truncated = _bool_attr(result, "truncated")
    result_count = len(matches)
    severity: EventSeverity = (
        "warning" if warnings or dropped_match_count or truncated else "info"
    )
    summary = _transcript_search_summary(
        result_count=result_count,
        scanned_entry_count=scanned_entry_count,
        matched_entry_count=matched_entry_count,
        dropped_match_count=dropped_match_count,
        truncated=truncated,
    )
    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"transcript-search-{seq_start:03d}",
            seq=seq_start,
            session_id=resolved_session_id,
            capabilities=capabilities,
        ),
        StatusNoticeEvent(
            event_id=f"transcript-search-{seq_start + 1:03d}",
            seq=seq_start + 1,
            title="Transcript search complete",
            detail=summary,
            severity=severity,
        ),
        GatewayLogEvent(
            event_id=f"transcript-search-{seq_start + 2:03d}",
            seq=seq_start + 2,
            message=summary,
            source="transcript.search.stats",
            severity=severity,
            metadata=_safe_metadata(
                {
                    "source": "transcript.search",
                    "result_count": result_count,
                    "scanned_entry_count": scanned_entry_count,
                    "matched_entry_count": matched_entry_count,
                    "dropped_match_count": dropped_match_count,
                    "scope_count": len(scopes),
                    "warning_count": len(warnings),
                    "truncated": truncated,
                    **_read_stats_metadata(read_stats),
                }
            ),
        ),
    ]
    next_seq = seq_start + 3

    for index, match in enumerate(matches, start=1):
        event, next_seq = _transcript_search_match_to_event(
            match,
            seq=next_seq,
            fallback_session_id=resolved_session_id,
            fallback_match_id=f"match-{index}",
        )
        events.append(event)

    for index, warning in enumerate(warnings, start=1):
        events.append(
            GatewayLogEvent(
                event_id=f"transcript-search-{next_seq:03d}",
                seq=next_seq,
                message=warning,
                source=f"transcript.search.warning.{index}",
                severity="warning",
            )
        )
        next_seq += 1

    return tuple(events)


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


def task_output_reference_to_event(
    reference: object,
    *,
    session_id: str,
    seq: int,
    event_id: str | None = None,
    owner_id: str | None = None,
    read_result: object | None = None,
    include_preview: bool = False,
    max_preview_chars: int = _MAX_TASK_OUTPUT_PREVIEW_CHARS,
) -> ArtifactAvailableEvent | None:
    """Build a safe task-output artifact event from Raygent-shaped objects."""

    task_id = _coerce_non_empty_str(_object_attr(reference, "task_id"))
    if not task_id:
        return None
    read_metadata = _task_output_read_metadata(
        read_result,
        include_preview=include_preview,
        max_preview_chars=max_preview_chars,
    )
    metadata = _safe_metadata(
        {
            "source": "task_output.reference",
            "task_id": task_id,
            "store_kind": _coerce_non_empty_str(
                _object_attr(reference, "store_kind")
            )
            or "unknown",
        },
        read_metadata,
    )
    return ArtifactAvailableEvent(
        event_id=event_id or f"task-output-{seq:03d}",
        seq=seq,
        artifact_id=_task_output_artifact_id(reference, task_id),
        kind="task_output",
        session_id=session_id,
        owner_id=owner_id or task_id,
        status=_task_output_status(read_result),
        summary=_task_output_summary(task_id, read_result),
        path=_coerce_non_empty_str(_object_attr(reference, "path")),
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


def _task_output_artifact_id(reference: object, task_id: str) -> str:
    return (
        _coerce_non_empty_str(_object_attr(reference, "artifact_id"))
        or _coerce_non_empty_str(_object_attr(reference, "output_id"))
        or _coerce_non_empty_str(_object_attr(reference, "id"))
        or f"task-output-{task_id}"
    )


def _task_output_status(read_result: object | None) -> str:
    if read_result is None:
        return "available"
    if _int_attr(read_result, "bytes_total") <= 0:
        return "empty"
    if _bool_attr(read_result, "truncated_before") or _bool_attr(
        read_result,
        "truncated_after",
    ):
        return "truncated"
    return "available"


def _task_output_summary(task_id: str, read_result: object | None) -> str:
    if read_result is None:
        return f"task output: {task_id}"
    bytes_total = _int_attr(read_result, "bytes_total")
    bytes_read = _int_attr(read_result, "bytes_read")
    if bytes_total <= 0:
        return f"task output: {task_id} (empty)"
    return f"task output: {task_id} ({bytes_read}/{bytes_total} bytes)"


def _task_output_read_metadata(
    read_result: object | None,
    *,
    include_preview: bool,
    max_preview_chars: int,
) -> Mapping[str, object]:
    if read_result is None:
        return {}
    metadata: dict[str, object] = {
        "bytes_read": _int_attr(read_result, "bytes_read"),
        "bytes_total": _int_attr(read_result, "bytes_total"),
        "start_offset": _int_attr(read_result, "start_offset"),
        "next_offset": _int_attr(read_result, "next_offset"),
        "truncated_before": _bool_attr(read_result, "truncated_before"),
        "truncated_after": _bool_attr(read_result, "truncated_after"),
    }
    if include_preview:
        preview, redacted, truncated = _task_output_preview(
            _object_attr(read_result, "content"),
            max_chars=max_preview_chars,
        )
        metadata["preview_redacted"] = redacted
        metadata["preview_truncated"] = truncated
        metadata["preview_char_count"] = len(preview)
        if preview:
            metadata["preview"] = preview
    return metadata


def _task_output_preview(
    content: object,
    *,
    max_chars: int,
) -> tuple[str, bool, bool]:
    text = _decode_task_output_content(content)
    normalized = " ".join(text.split())
    if not normalized:
        return "", False, False
    if _task_output_preview_has_sensitive_marker(normalized):
        return "", True, False
    if max_chars < 1:
        return "", False, bool(normalized)
    if max_chars <= 3 and len(normalized) > max_chars:
        return normalized[:max_chars], False, True
    if len(normalized) <= max_chars:
        return normalized, False, False
    return f"{normalized[: max_chars - 3]}...", False, True


def _decode_task_output_content(content: object) -> str:
    if isinstance(content, bytes | bytearray):
        return bytes(content).decode("utf-8", errors="replace")
    if isinstance(content, str):
        return content
    return ""


def _task_output_preview_has_sensitive_marker(text: str) -> bool:
    lowered = text.casefold()
    return any(marker in lowered for marker in _TASK_OUTPUT_PREVIEW_SENSITIVE_MARKERS)


def _transcript_search_match_to_event(
    match: object,
    *,
    seq: int,
    fallback_session_id: str,
    fallback_match_id: str,
) -> tuple[TranscriptSearchMatchEvent, int]:
    match_id = (
        _coerce_non_empty_str(_object_attr(match, "entry_id"))
        or _coerce_non_empty_str(_object_attr(match, "match_id"))
        or fallback_match_id
    )
    session_id = (
        _coerce_non_empty_str(_object_attr(match, "session_id"))
        or fallback_session_id
    )
    raw_snippet = _coerce_str(_object_attr(match, "snippet"))
    snippet, clipped = _bounded_snippet(raw_snippet)
    source_path = _coerce_non_empty_str(_object_attr(match, "source_path"))
    runtime_session_id = _coerce_non_empty_str(
        _object_attr(match, "runtime_session_id")
    )
    agent_id = _coerce_non_empty_str(_object_attr(match, "agent_id"))
    role = _coerce_non_empty_str(_object_attr(match, "role")) or "unknown"
    event = TranscriptSearchMatchEvent(
        event_id=f"transcript-search-{seq:03d}",
        seq=seq,
        match_id=match_id,
        session_id=session_id,
        role=role,
        snippet=snippet,
        score=_int_or_none(_object_attr(match, "score")),
        order=_int_or_none(_object_attr(match, "order")),
        created_at=_float_or_none(_object_attr(match, "created_at")),
        runtime_session_id=runtime_session_id,
        agent_id=agent_id,
        is_sidechain=_bool_value(_object_attr(match, "is_sidechain")),
        source_path=source_path,
        snippet_truncated=_bool_value(_object_attr(match, "snippet_truncated"))
        or clipped,
        metadata=_safe_metadata(
            {
                "source": "transcript.search",
                "entry_id": match_id,
                "source_path": source_path,
                "runtime_session_id": runtime_session_id,
                "agent_id": agent_id,
                "is_sidechain": _bool_value(_object_attr(match, "is_sidechain")),
                "snippet_truncated": _bool_value(
                    _object_attr(match, "snippet_truncated")
                )
                or clipped,
            }
        ),
    )
    return event, seq + 1


def _transcript_search_summary(
    *,
    result_count: int,
    scanned_entry_count: int,
    matched_entry_count: int,
    dropped_match_count: int,
    truncated: bool,
) -> str:
    parts = [
        f"{result_count} result(s)",
        f"{matched_entry_count} matched",
        f"{scanned_entry_count} scanned",
    ]
    if dropped_match_count:
        parts.append(f"{dropped_match_count} dropped by bounds")
    if truncated:
        parts.append("truncated")
    return ", ".join(parts)


def _session_id_from_matches(matches: Sequence[object]) -> str | None:
    for match in matches:
        session_id = _coerce_non_empty_str(_object_attr(match, "session_id"))
        if session_id:
            return session_id
    return None


def _session_id_from_scopes(scopes: Sequence[object]) -> str | None:
    for scope in scopes:
        session_id = _coerce_non_empty_str(_object_attr(scope, "session_id"))
        if session_id:
            return session_id
    return None


def _read_stats_metadata(read_stats: Sequence[object]) -> dict[str, object]:
    if not read_stats:
        return {}
    return {
        "read_total_lines_scanned": _sum_int_attr(
            read_stats,
            "total_lines_scanned",
        ),
        "read_entries_decoded": _sum_int_attr(read_stats, "decoded_entries"),
        "read_entries_retained": _sum_int_attr(read_stats, "entries_retained"),
        "read_entries_skipped_precompact": _sum_int_attr(
            read_stats,
            "entries_skipped_before_active_compact_boundary",
        ),
        "read_used_precompact_skip": any(
            _bool_value(_object_attr(item, "used_precompact_skip"))
            for item in read_stats
        ),
        "read_used_full_read_fallback": any(
            _bool_value(_object_attr(item, "used_full_read_fallback"))
            for item in read_stats
        ),
    }


def _sequence_items(value: object) -> tuple[object, ...]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return tuple(value)
    return ()


def _text_sequence(value: object) -> tuple[str, ...]:
    return tuple(
        item
        for item in (
            _coerce_non_empty_str(raw_item)
            for raw_item in _sequence_items(value)
        )
        if item
    )


def _object_attr(value: object, name: str) -> object:
    return getattr(value, name, None)


def _int_attr(value: object, name: str) -> int:
    return _int_or_none(_object_attr(value, name)) or 0


def _bool_attr(value: object, name: str) -> bool:
    return _bool_value(_object_attr(value, name))


def _sum_int_attr(items: Sequence[object], name: str) -> int:
    return sum(_int_attr(item, name) for item in items)


def _bounded_snippet(
    value: str,
    *,
    max_chars: int = _MAX_TRANSCRIPT_SEARCH_SNIPPET_CHARS,
) -> tuple[str, bool]:
    normalized = " ".join(value.split())
    if len(normalized) <= max_chars:
        return normalized, False
    return f"{normalized[: max_chars - 3]}...", True


def _coerce_str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _coerce_non_empty_str(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _float_or_none(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _bool_value(value: object) -> bool:
    return value if isinstance(value, bool) else False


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
    "task_output_reference_to_event",
    "transcript_search_result_to_events",
]
