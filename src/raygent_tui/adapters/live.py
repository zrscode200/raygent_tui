from __future__ import annotations

from collections.abc import AsyncIterable, Iterable, Mapping, Sequence
from dataclasses import fields, is_dataclass
from typing import Any

from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TaskOrWorkerSummary,
    TimelineEvent,
)


class LiveEventAdapter:
    """Read-only adapter over in-process Raygent SDK or query-event streams."""

    def __init__(
        self,
        events: Iterable[object],
        *,
        session_id: str | None = None,
        label: str | None = None,
        warnings: Sequence[str] = (),
    ) -> None:
        self._default_session_id = session_id or "live"
        self._label = label
        self._warnings = tuple(warnings)
        self._observations = tuple(
            _observe_event(event, index, default_session_id=self._default_session_id)
            for index, event in enumerate(events)
        )

    @classmethod
    async def from_async_events(
        cls,
        events: AsyncIterable[object],
        *,
        session_id: str | None = None,
        label: str | None = None,
        warnings: Sequence[str] = (),
    ) -> LiveEventAdapter:
        collected: list[object] = []
        async for event in events:
            collected.append(event)
        return cls(collected, session_id=session_id, label=label, warnings=warnings)

    def list_sessions(self) -> tuple[SessionSummary, ...]:
        return tuple(self._summary_for(session_id) for session_id in self._session_ids())

    def get_session(self, session_id: str) -> OperatorSession:
        return OperatorSession(
            summary=self._summary_for(session_id),
            timeline=self.timeline(session_id),
            tasks=self.tasks(session_id),
            decisions=self.decisions(session_id),
            warnings=self._warnings_for(session_id),
        )

    def timeline(self, session_id: str) -> tuple[TimelineEvent, ...]:
        return tuple(
            event
            for observation in self._observations
            if observation.session_id == session_id
            for event in observation.timeline_events
        )

    def tasks(self, session_id: str) -> tuple[TaskOrWorkerSummary, ...]:
        return tuple(
            task
            for observation in self._observations
            if observation.session_id == session_id
            for task in observation.tasks
        )

    def decisions(self, session_id: str) -> tuple[DecisionSummary, ...]:
        return tuple(
            decision
            for observation in self._observations
            if observation.session_id == session_id
            for decision in observation.decisions
        )

    def raw_entries(self, session_id: str) -> tuple[Mapping[str, object], ...]:
        return tuple(
            observation.raw
            for observation in self._observations
            if observation.session_id == session_id
        )

    def _session_ids(self) -> tuple[str, ...]:
        ids = {observation.session_id for observation in self._observations}
        return tuple(sorted(ids or {self._default_session_id}))

    def _summary_for(self, session_id: str) -> SessionSummary:
        timeline = self.timeline(session_id)
        created_values = tuple(
            event.created_at for event in timeline if event.created_at is not None
        )
        sidechains = tuple(
            sorted({event.agent_id for event in timeline if event.agent_id is not None})
        )
        return SessionSummary(
            id=session_id,
            source="live",
            label=self._label,
            started_at=min(created_values) if created_values else None,
            updated_at=max(created_values) if created_values else None,
            message_count=sum(1 for event in timeline if event.kind.startswith("message.")),
            compact_boundary_count=sum(1 for event in timeline if event.kind == "compact_boundary"),
            stream_event_count=sum(1 for event in timeline if event.kind == "stream_event"),
            content_replacement_count=sum(
                1 for event in timeline if event.kind == "content_replacement"
            ),
            tombstone_count=sum(1 for event in timeline if event.kind == "tombstone"),
            sidechain_agent_ids=sidechains,
            warning_count=len(self._warnings_for(session_id)),
        )

    def _warnings_for(self, session_id: str) -> tuple[str, ...]:
        event_warnings = tuple(
            observation.warning
            for observation in self._observations
            if observation.session_id == session_id and observation.warning
        )
        return (*self._warnings, *event_warnings)


class _Observation:
    def __init__(
        self,
        *,
        session_id: str,
        raw: Mapping[str, object],
        timeline_events: tuple[TimelineEvent, ...] = (),
        tasks: tuple[TaskOrWorkerSummary, ...] = (),
        decisions: tuple[DecisionSummary, ...] = (),
        warning: str | None = None,
    ) -> None:
        self.session_id = session_id
        self.raw = raw
        self.timeline_events = timeline_events
        self.tasks = tasks
        self.decisions = decisions
        self.warning = warning


def _observe_event(event: object, index: int, *, default_session_id: str) -> _Observation:
    raw = _raw_mapping(event)
    event_type = _str(_get(event, "type")) or type(event).__name__
    subtype = _str(_get(event, "subtype"))
    session_id = _str(_get(event, "session_id")) or default_session_id
    created_at = _first_float(_get(event, "created_at"), _get(event, "ts"))
    agent_id = _str(_get(event, "agent_id"))
    source_id = _event_id(event, index)
    base = _base_event(
        event,
        index,
        created_at=created_at,
        agent_id=agent_id,
        source_type=_source_type(event_type, subtype),
        source_id=source_id,
        debug=raw,
    )

    if event_type == "system" and subtype == "init":
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime_event",
                    title="SDK init",
                    detail=_init_detail(event),
                ),
            ),
        )

    if event_type == "system" and subtype == "compact_boundary":
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="compact_boundary",
                    title=f"Compaction boundary{_kind_suffix(event)}",
                    detail=_str(_get(event, "summary")) or "",
                ),
            ),
        )

    if event_type in {"assistant", "user", "assistant_message", "tool_result_message"}:
        message = _message_from_event(event, default_role=event_type)
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                _message_event(
                    message,
                    base=base,
                    fallback_role="assistant" if "assistant" in event_type else "user",
                ),
            ),
        )

    if event_type in {
        "post_compact_message",
        "memory_recall_message",
        "stop_hook_message",
        "coordinator_runtime",
    }:
        message = _message_from_event(event, default_role="user")
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                _message_event(message, base=base, fallback_role="user"),
            ),
        )

    if event_type in {"task_notifications", "task_notification"}:
        tasks = _tasks_from_event(event, source_id=source_id)
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime.task_notification",
                    title="Task notification",
                    detail=_task_notification_detail(event),
                ),
            ),
            tasks=tasks,
        )

    if event_type == "tool_progress":
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime.tool_progress",
                    title=f"Tool progress{_tool_suffix(event)}",
                    detail=_str(_get(event, "message")) or "",
                ),
            ),
        )

    if event_type == "model_stream_event":
        stream_event = _mapping(_get(event, "event"))
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="stream_event",
                    title=f"Stream {_str(stream_event.get('type')) or 'event'}",
                    detail=_stream_detail(stream_event),
                    severity="error" if "error" in (_str(stream_event.get("type")) or "") else "info",
                ),
            ),
        )

    if event_type == "compact_boundary":
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="compact_boundary",
                    title=f"Compaction boundary{_kind_suffix(event)}",
                    detail=_str(_get(event, "summary")) or "",
                ),
            ),
        )

    if event_type == "content_replacement_records":
        replacements = _sequence(_get(event, "replacements"))
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="content_replacement",
                    title="Tool result replacement",
                    detail=f"{len(replacements)} replacement record{'s' if len(replacements) != 1 else ''}",
                ),
            ),
        )

    if event_type == "tombstone":
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="tombstone",
                    title="Tombstone",
                    detail=_str(_get(event, "reason")) or "",
                    severity="warning",
                ),
            ),
        )

    if event_type == "tool_orchestration_complete":
        denials = _permission_denials(event)
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime_event",
                    title="Tool orchestration complete",
                    detail=_orchestration_detail(event, denials),
                ),
                *_permission_events(denials, base=base),
            ),
            decisions=_decision_summaries(denials, source_id=source_id),
        )

    if event_type == "terminal":
        terminal = _get(event, "terminal")
        reason = _str(_get(terminal, "reason")) or "unknown"
        message = _str(_get(terminal, "message"))
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime.terminal",
                    title=f"Terminal {reason}",
                    detail=_terminal_detail(terminal),
                    severity="info" if reason == "completed" else "warning",
                    debug={**raw, "terminal_reason": reason, "terminal_message": message},
                ),
            ),
        )

    if event_type == "result":
        denials = _permission_denials(event)
        subtype = _str(_get(event, "subtype")) or "unknown"
        is_error = _bool(_get(event, "is_error"))
        return _Observation(
            session_id=session_id,
            raw=raw,
            timeline_events=(
                base(
                    kind="runtime.terminal",
                    title=f"SDK result {subtype}",
                    detail=_sdk_result_detail(event),
                    severity="error" if is_error else "info",
                    debug={**raw, "usage": _usage_payload(_get(event, "usage"))},
                ),
                *_permission_events(denials, base=base),
            ),
            decisions=_decision_summaries(denials, source_id=source_id),
        )

    warning = f"unsupported live event type {event_type}"
    return _Observation(
        session_id=session_id,
        raw=raw,
        timeline_events=(
            base(
                kind="runtime_event",
                title=f"Unsupported live event: {event_type}",
                severity="warning",
            ),
        ),
        warning=warning,
    )


def _base_event(
    event: object,
    index: int,
    *,
    created_at: float | None,
    agent_id: str | None,
    source_type: str,
    source_id: str,
    debug: Mapping[str, object],
):
    raw_debug = dict(debug)

    def build(
        *,
        kind: str,
        title: str,
        detail: str = "",
        severity: str = "info",
        debug: Mapping[str, object] | None = None,
    ) -> TimelineEvent:
        return TimelineEvent(
            id=_event_id(event, index, kind=kind),
            kind=kind,  # type: ignore[arg-type]
            title=title,
            detail=_squash(detail),
            severity=severity,  # type: ignore[arg-type]
            created_at=created_at,
            agent_id=agent_id,
            source_type=source_type,
            source_id=source_id,
            debug=debug or raw_debug,
        )

    return build


def _message_event(message: Mapping[str, object], *, base: Any, fallback_role: str) -> TimelineEvent:
    role = _str(message.get("role")) or fallback_role
    kind = {
        "user": "message.user",
        "assistant": "message.assistant",
        "system": "message.system",
        "tool": "message.tool",
    }.get(role, "message.other")
    title = f"{role.title()} message" if role != "other" else "Message"
    return base(kind=kind, title=title, detail=_message_preview(message))


def _permission_events(
    denials: Sequence[Mapping[str, object]],
    *,
    base: Any,
) -> tuple[TimelineEvent, ...]:
    return tuple(
        base(
            kind="runtime.permission",
            title=f"Permission denied{_permission_tool_suffix(denial)}",
            detail=_permission_detail(denial),
            severity="warning",
            debug=denial,
        )
        for denial in denials
    )


def _decision_summaries(
    denials: Sequence[Mapping[str, object]],
    *,
    source_id: str,
) -> tuple[DecisionSummary, ...]:
    decisions: list[DecisionSummary] = []
    for index, denial in enumerate(denials):
        tool_use_id = _str(denial.get("tool_use_id")) or f"{source_id}:denial:{index}"
        tool_name = _str(denial.get("tool_name")) or "tool"
        decisions.append(
            DecisionSummary(
                id=f"permission:{tool_use_id}",
                prompt=f"Permission denied for {tool_name}",
                state="denied",
                kind="permission",
                detail=_permission_detail(denial),
                source_id=source_id,
            )
        )
    return tuple(decisions)


def _tasks_from_event(event: object, *, source_id: str) -> tuple[TaskOrWorkerSummary, ...]:
    task_id = _str(_get(event, "task_id"))
    status = _str(_get(event, "status")) or _str(_get(event, "kind"))
    tasks: list[TaskOrWorkerSummary] = []
    if task_id is not None:
        tasks.append(_task_summary(task_id, status, event, source_id=source_id))

    if task_id is None:
        message = _message_from_event(event, default_role="user")
        tasks.extend(
            _task_summary(task_id, status, event, source_id=source_id)
            for task_id, status in _task_fields_from_message(message)
        )
    return tuple(tasks)


def _task_summary(
    task_id: str,
    status: str | None,
    event: object,
    *,
    source_id: str,
) -> TaskOrWorkerSummary:
    return TaskOrWorkerSummary(
        id=task_id,
        label=task_id,
        state=_task_state(status),
        kind="task",
        detail=_task_notification_detail(event),
        source_id=source_id,
    )


def _task_fields_from_message(message: Mapping[str, object]) -> tuple[tuple[str, str | None], ...]:
    content = _str(message.get("content")) or ""
    tagged_task_id = _tag_value(content, "task_id")
    if tagged_task_id is not None:
        return ((tagged_task_id, _tag_value(content, "status")),)

    tasks: list[tuple[str, str | None]] = []
    for line in content.splitlines():
        fields = _key_value_fields(line)
        task_id = fields.get("task")
        if task_id:
            tasks.append((task_id, fields.get("kind") or fields.get("status")))
    return tuple(tasks)


def _task_state(value: str | None) -> str:
    if value in {"pending", "running", "completed", "failed", "killed"}:
        return value
    if value == "done":
        return "completed"
    if value == "error":
        return "failed"
    return "unknown"


def _message_from_event(event: object, *, default_role: str) -> Mapping[str, object]:
    message = _mapping(_get(event, "message"))
    if message:
        return message
    content = _get(event, "content")
    if content is not None:
        return {"role": default_role, "content": content}
    return {"role": default_role, "content": ""}


def _init_detail(event: object) -> str:
    parts = [
        f"model={_str(_get(event, 'model'))}" if _str(_get(event, "model")) else "",
        (
            f"permission={_str(_get(event, 'permission_mode'))}"
            if _str(_get(event, "permission_mode"))
            else ""
        ),
    ]
    tools = _sequence(_get(event, "tools"))
    if tools:
        parts.append("tools=" + ",".join(str(tool) for tool in tools))
    return ", ".join(part for part in parts if part)


def _task_notification_detail(event: object) -> str:
    message = _message_from_event(event, default_role="user")
    return _message_preview(message) or _str(_get(event, "message")) or ""


def _terminal_detail(terminal: object) -> str:
    parts = []
    message = _str(_get(terminal, "message"))
    turn_count = _int(_get(terminal, "turn_count"))
    if message:
        parts.append(message)
    if turn_count is not None:
        parts.append(f"turns={turn_count}")
    return ", ".join(parts)


def _sdk_result_detail(event: object) -> str:
    parts = []
    errors = tuple(_sequence(_get(event, "errors")))
    result = _str(_get(event, "result"))
    usage = _usage_detail(_get(event, "usage"))
    if errors:
        parts.append("; ".join(str(error) for error in errors if error))
    elif result:
        parts.append(result)
    if usage:
        parts.append(usage)
    denials = _permission_denials(event)
    if denials:
        parts.append(f"{len(denials)} permission denial{'s' if len(denials) != 1 else ''}")
    return ", ".join(parts)


def _orchestration_detail(
    event: object,
    denials: Sequence[Mapping[str, object]],
) -> str:
    parts = []
    prevent_reason = _str(_get(event, "prevent_reason"))
    abort_reason = _str(_get(event, "abort_reason"))
    if prevent_reason:
        parts.append(f"prevented={prevent_reason}")
    if abort_reason:
        parts.append(f"aborted={abort_reason}")
    if denials:
        parts.append(f"{len(denials)} permission denial{'s' if len(denials) != 1 else ''}")
    return ", ".join(parts)


def _permission_denials(event: object) -> tuple[Mapping[str, object], ...]:
    return tuple(
        _mapping(denial)
        for denial in _sequence(_get(event, "permission_denials"))
        if _mapping(denial)
    )


def _permission_detail(denial: Mapping[str, object]) -> str:
    reason = _str(denial.get("reason")) or "denied"
    tool_input = denial.get("tool_input")
    if isinstance(tool_input, Mapping) and tool_input:
        return f"{reason}; input={dict(tool_input)}"
    return reason


def _usage_detail(usage: object) -> str:
    payload = _usage_payload(usage)
    if not payload:
        return ""
    parts = [
        f"input={payload['input_tokens']}" if "input_tokens" in payload else "",
        f"output={payload['output_tokens']}" if "output_tokens" in payload else "",
        (
            f"cache_create={payload['cache_creation_input_tokens']}"
            if "cache_creation_input_tokens" in payload
            else ""
        ),
        (
            f"cache_read={payload['cache_read_input_tokens']}"
            if "cache_read_input_tokens" in payload
            else ""
        ),
        f"cost={payload['cost_usd']}" if "cost_usd" in payload else "",
    ]
    return "usage " + " ".join(part for part in parts if part)


def _usage_payload(usage: object) -> Mapping[str, object]:
    if usage is None:
        return {}
    value = _mapping(usage)
    return {
        key: value[key]
        for key in (
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
            "cost_usd",
        )
        if key in value and value[key] is not None
    }


def _message_preview(message: Mapping[str, object]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return _squash(content)
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            block_map = _mapping(block)
            if not block_map:
                parts.append(str(block))
                continue
            block_type = _str(block_map.get("type"))
            if block_type == "text":
                parts.append(_str(block_map.get("text")) or "")
            elif block_type == "tool_use":
                parts.append(f"tool_use:{_str(block_map.get('name')) or '-'}")
            elif block_type == "tool_result":
                parts.append(f"tool_result:{_str(block_map.get('tool_use_id')) or '-'}")
            elif block_type:
                parts.append(block_type)
        return _squash(" ".join(part for part in parts if part))
    if content is None:
        return ""
    return _squash(str(content))


def _stream_detail(event: Mapping[str, object]) -> str:
    for key in (
        "message",
        "text",
        "delta",
        "error",
        "name",
        "reason",
        "status",
        "terminal_reason",
        "finish_reason",
    ):
        value = _str(event.get(key))
        if value:
            return _squash(value)
    return ""


def _raw_mapping(event: object) -> Mapping[str, object]:
    if isinstance(event, Mapping):
        return _plain_mapping(event)
    if _is_dataclass_instance(event):
        return _dataclass_mapping(event)
    attrs = getattr(event, "__dict__", None)
    if isinstance(attrs, Mapping):
        return {
            str(key): _plain_value(value)
            for key, value in attrs.items()
            if not str(key).startswith("_")
        }
    return {"repr": repr(event)}


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return _plain_mapping(value)
    if _is_dataclass_instance(value):
        return _dataclass_mapping(value)
    attrs = getattr(value, "__dict__", None)
    if isinstance(attrs, Mapping):
        return {
            str(key): _plain_value(item)
            for key, item in attrs.items()
            if not str(key).startswith("_")
        }
    return {}


def _is_dataclass_instance(value: object) -> bool:
    return is_dataclass(value) and not isinstance(value, type)


def _dataclass_mapping(value: object) -> Mapping[str, object]:
    return {
        field.name: _plain_value(getattr(value, field.name))
        for field in fields(value)
    }


def _plain_mapping(value: Mapping[object, object]) -> Mapping[str, object]:
    return {str(key): _plain_value(item) for key, item in value.items()}


def _plain_value(value: object) -> object:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Mapping):
        return _plain_mapping(value)
    if _is_dataclass_instance(value):
        return _dataclass_mapping(value)
    if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        return [_plain_value(item) for item in value]
    return value


def _sequence(value: object) -> tuple[object, ...]:
    if value is None or isinstance(value, (str, bytes)):
        return ()
    if isinstance(value, Sequence):
        return tuple(value)
    return ()


def _get(value: object, key: str) -> object:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _event_id(event: object, index: int, *, kind: str | None = None) -> str:
    explicit = (
        _str(_get(event, "id"))
        or _str(_get(event, "event_id"))
        or _str(_get(event, "entry_id"))
    )
    base = explicit or f"live-{index:04d}"
    return f"{base}:{kind}" if kind else base


def _source_type(event_type: str, subtype: str | None) -> str:
    return f"{event_type}.{subtype}" if subtype else event_type


def _kind_suffix(event: object) -> str:
    kind = _str(_get(event, "kind"))
    return f" ({kind})" if kind else ""


def _tool_suffix(event: object) -> str:
    tool_name = _str(_get(event, "tool_name"))
    return f": {tool_name}" if tool_name else ""


def _permission_tool_suffix(denial: Mapping[str, object]) -> str:
    tool_name = _str(denial.get("tool_name"))
    return f": {tool_name}" if tool_name else ""


def _tag_value(content: str, tag: str) -> str | None:
    prefix = f"<{tag}>"
    suffix = f"</{tag}>"
    start = content.find(prefix)
    end = content.find(suffix)
    if start < 0 or end < 0 or end <= start:
        return None
    return content[start + len(prefix) : end]


def _key_value_fields(value: str) -> Mapping[str, str]:
    fields: dict[str, str] = {}
    for part in value.split():
        key, separator, item = part.partition("=")
        if not separator or not key or not item:
            continue
        fields[key] = item
    return fields


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _bool(value: object) -> bool:
    return bool(value) if isinstance(value, bool) else False


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def _float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _first_float(*values: object) -> float | None:
    for value in values:
        result = _float(value)
        if result is not None:
            return result
    return None


def _squash(value: str, limit: int = 160) -> str:
    squashed = " ".join(value.split())
    if len(squashed) <= limit:
        return squashed
    return squashed[: limit - 3] + "..."
