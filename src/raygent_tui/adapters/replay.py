from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from raygent_tui.domain import OperatorSession, SessionSummary, TimelineEvent


class ReplayAdapter:
    """Read-only adapter over Raygent-shaped transcript JSON objects."""

    def __init__(
        self,
        entries: Iterable[Mapping[str, object]],
        warnings: Sequence[str] = (),
    ) -> None:
        self._entries = tuple(dict(entry) for entry in entries)
        self._warnings = tuple(warnings)

    @classmethod
    def from_jsonl_lines(cls, lines: Iterable[str]) -> ReplayAdapter:
        entries: list[Mapping[str, object]] = []
        warnings: list[str] = []
        for line_number, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                decoded = json.loads(stripped)
            except json.JSONDecodeError as exc:
                warnings.append(f"line {line_number}: malformed JSON: {exc.msg}")
                continue
            if not isinstance(decoded, dict):
                warnings.append(f"line {line_number}: transcript entry is not an object")
                continue
            entries.append(decoded)
        return cls(entries, warnings=warnings)

    @classmethod
    def from_path(cls, path: str | Path) -> ReplayAdapter:
        return cls.from_jsonl_lines(Path(path).read_text(encoding="utf-8").splitlines())

    def list_sessions(self) -> tuple[SessionSummary, ...]:
        return tuple(
            self._summary_for(session_id)
            for session_id in sorted(self._session_ids())
        )

    def get_session(self, session_id: str) -> OperatorSession:
        return OperatorSession(
            summary=self._summary_for(session_id),
            timeline=self.timeline(session_id),
            warnings=self._warnings_for(session_id),
        )

    def timeline(self, session_id: str) -> tuple[TimelineEvent, ...]:
        indexed_events = [
            (entry_index, event)
            for entry_index, entry in enumerate(self.raw_entries(session_id))
            for event in _timeline_events_from_entry(entry)
        ]
        return tuple(
            event
            for _entry_index, event in sorted(
                indexed_events,
                key=lambda item: (
                    item[1].created_at is None,
                    item[1].created_at if item[1].created_at is not None else 0,
                    item[0],
                ),
            )
        )

    def raw_entries(self, session_id: str) -> tuple[Mapping[str, object], ...]:
        return tuple(
            entry
            for entry in self._entries
            if _str(entry.get("session_id")) == session_id
        )

    def _session_ids(self) -> tuple[str, ...]:
        ids = {
            session_id
            for entry in self._entries
            for session_id in [_str(entry.get("session_id"))]
            if session_id is not None
        }
        return tuple(ids)

    def _summary_for(self, session_id: str) -> SessionSummary:
        entries = self.raw_entries(session_id)
        metadata = _last_entry_of_type(entries, "session_metadata")
        sidechains = sorted(
            {
                agent_id
                for entry in entries
                for agent_id in [_str(entry.get("agent_id"))]
                if agent_id is not None
            }
        )
        created_values = tuple(
            value
            for entry in entries
            for value in [_float(entry.get("created_at"))]
            if value is not None
        )
        return SessionSummary(
            id=session_id,
            source="replay",
            label=_str(metadata.get("label")) if metadata else None,
            cwd=_str(metadata.get("cwd")) if metadata else None,
            mode=_str(metadata.get("mode")) if metadata else None,
            started_at=min(created_values) if created_values else None,
            updated_at=max(created_values) if created_values else None,
            message_count=_count_type(entries, "message"),
            compact_boundary_count=_count_type(entries, "compact_boundary"),
            stream_event_count=_count_type(entries, "stream_event"),
            content_replacement_count=_count_type(entries, "content_replacement"),
            tombstone_count=_count_type(entries, "tombstone"),
            sidechain_agent_ids=tuple(sidechains),
            warning_count=len(self._warnings_for(session_id)),
        )

    def _warnings_for(self, session_id: str) -> tuple[str, ...]:
        entry_warnings = [
            f"session {session_id}: unsupported transcript entry type {entry_type}"
            for entry in self.raw_entries(session_id)
            for entry_type in [_str(entry.get("type"))]
            if entry_type not in _SUPPORTED_ENTRY_TYPES
        ]
        return (*self._warnings, *entry_warnings)


_SUPPORTED_ENTRY_TYPES = frozenset(
    {
        "message",
        "compact_boundary",
        "content_replacement",
        "tombstone",
        "session_metadata",
        "stream_event",
    }
)


def _timeline_events_from_entry(entry: Mapping[str, object]) -> tuple[TimelineEvent, ...]:
    entry_type = _str(entry.get("type")) or "unknown"
    entry_id = _str(entry.get("entry_id")) or _fallback_event_id(entry)
    created_at = _float(entry.get("created_at"))
    agent_id = _str(entry.get("agent_id"))

    if entry_type == "session_metadata":
        label = _str(entry.get("label"))
        mode = _str(entry.get("mode"))
        cwd = _str(entry.get("cwd"))
        detail = ", ".join(part for part in (mode, cwd) if part)
        return (
            TimelineEvent(
                id=entry_id,
                kind="session.metadata",
                title=label or "Session metadata",
                detail=detail,
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    if entry_type == "message":
        message = _mapping(entry.get("message"))
        role = _str(message.get("role")) or "other"
        kind = {
            "user": "message.user",
            "assistant": "message.assistant",
            "system": "message.system",
            "tool": "message.tool",
        }.get(role, "message.other")
        title = f"{role.title()} message" if role != "other" else "Message"
        return (
            TimelineEvent(
                id=entry_id,
                kind=kind,  # type: ignore[arg-type]
                title=title,
                detail=_message_preview(message),
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    if entry_type == "compact_boundary":
        boundary = _mapping(entry.get("boundary"))
        summary = _str(boundary.get("summary")) or ""
        kind = _str(boundary.get("kind"))
        return (
            TimelineEvent(
                id=entry_id,
                kind="compact_boundary",
                title=f"Compaction boundary{f' ({kind})' if kind else ''}",
                detail=summary,
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    if entry_type == "content_replacement":
        replacements = entry.get("replacements")
        count = len(replacements) if isinstance(replacements, list) else 0
        return (
            TimelineEvent(
                id=entry_id,
                kind="content_replacement",
                title="Tool result replacement",
                detail=f"{count} replacement record{'s' if count != 1 else ''}",
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    if entry_type == "tombstone":
        reason = _str(entry.get("reason")) or "Transcript entry was tombstoned"
        return (
            TimelineEvent(
                id=entry_id,
                kind="tombstone",
                title="Tombstone",
                detail=reason,
                severity="warning",
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    if entry_type == "stream_event":
        event = _mapping(entry.get("event"))
        stream_type = _str(event.get("type")) or "event"
        severity = "error" if "error" in stream_type else "info"
        return (
            TimelineEvent(
                id=entry_id,
                kind="stream_event",
                title=f"Stream {stream_type}",
                detail=_stream_event_detail(event),
                severity=severity,  # type: ignore[arg-type]
                created_at=created_at,
                agent_id=agent_id,
                source_type=entry_type,
                source_id=entry_id,
                debug=entry,
            ),
        )

    return (
        TimelineEvent(
            id=entry_id,
            kind="runtime_event",
            title=f"Unsupported transcript entry: {entry_type}",
            severity="warning",
            created_at=created_at,
            agent_id=agent_id,
            source_type=entry_type,
            source_id=entry_id,
            debug=entry,
        ),
    )


def _message_preview(message: Mapping[str, object]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return _squash(content)
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, Mapping):
                block_type = _str(block.get("type"))
                if block_type == "text":
                    parts.append(_str(block.get("text")) or "")
                elif block_type == "tool_use":
                    parts.append(f"tool_use:{_str(block.get('name')) or '-'}")
                elif block_type == "tool_result":
                    parts.append(f"tool_result:{_str(block.get('tool_use_id')) or '-'}")
                elif block_type:
                    parts.append(block_type)
            else:
                parts.append(str(block))
        return _squash(" ".join(part for part in parts if part))
    if content is None:
        return ""
    return _squash(str(content))


def _stream_event_detail(event: Mapping[str, object]) -> str:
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


def _count_type(entries: Sequence[Mapping[str, object]], entry_type: str) -> int:
    return sum(1 for entry in entries if entry.get("type") == entry_type)


def _last_entry_of_type(
    entries: Sequence[Mapping[str, object]],
    entry_type: str,
) -> Mapping[str, object] | None:
    for entry in reversed(entries):
        if entry.get("type") == entry_type:
            return entry
    return None


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _squash(value: str, limit: int = 160) -> str:
    squashed = " ".join(value.split())
    if len(squashed) <= limit:
        return squashed
    return squashed[: limit - 3] + "..."


def _fallback_event_id(entry: Mapping[str, object]) -> str:
    session_id = _str(entry.get("session_id")) or "unknown"
    entry_type = _str(entry.get("type")) or "entry"
    created_at = entry.get("created_at")
    return f"{session_id}:{entry_type}:{created_at}"
