"""Strict Raygent display transport and safe product-event mapping."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, cast

from raygent_harness.services.display import (
    DisplayCapabilities,
    DisplayCapability,
    DisplayEvent,
    DisplayReplay,
    DisplayTranscriptAnchor,
    display_anchor_to_dict,
    display_event_to_dict,
)

_CAPABILITY_NAMES = (
    "tool_previews",
    "result_excerpts",
    "mutation_diffs",
    "child_streams",
    "live_reasoning",
    "reasoning_persistence",
    "settled_replay",
)
_MAX_TEXT_CHARS = 4000
_MAX_ACTIVITY_CHARS = 160
_SAFE_KERNEL_POLICIES = {"metadata_only", "redacted"}
_UNSUPPORTED_SDK_TYPES = {
    "model_stream_event",
    "stream_event",
    "tool_progress",
    "tool_result_message",
    "tool_orchestration_complete",
}
_KERNEL_EVENT_LABELS = {
    "context.post_tool.completed": "post-tool context ready",
    "model.stream.completed": "model stream completed",
    "model.stream.event": "model stream activity",
    "model.stream.started": "model stream started",
    "query.turn.completed": "turn completed",
    "query.turn.failed": "turn failed",
    "query.turn.started": "turn started",
    "query.turn.surface.completed": "turn surface ready",
    "query.turn.surface.started": "turn surface started",
}


@dataclass(frozen=True)
class GatewayProductEvent:
    """One non-display gateway event derived from public Raygent facts."""

    type: str
    payload: Mapping[str, Any] | None = None
    session_id: str | None = None


def display_event_payload(event: object) -> dict[str, Any]:
    """Serialize only a typed public display event."""

    if not isinstance(event, DisplayEvent):
        raise TypeError("display event must be a typed Raygent DisplayEvent")
    return cast(dict[str, Any], display_event_to_dict(event))


def display_capabilities_payload(
    capabilities: DisplayCapabilities,
) -> dict[str, dict[str, object]]:
    """Preserve every named capability descriptor without flattening truth."""

    if not isinstance(capabilities, DisplayCapabilities):
        raise TypeError("display capabilities must be a DisplayCapabilities value")
    return {
        name: _display_capability_payload(getattr(capabilities, name))
        for name in _CAPABILITY_NAMES
    }


def display_replay_payload(replay: DisplayReplay) -> dict[str, Any]:
    """Serialize bounded replay chronology, anchors, and warning metadata."""

    if not isinstance(replay, DisplayReplay):
        raise TypeError("display replay must be a DisplayReplay value")

    chronology: list[dict[str, object]] = []
    for entry in replay.chronology:
        if isinstance(entry, DisplayTranscriptAnchor):
            chronology.append(
                {"kind": "anchor", "anchor": display_anchor_to_dict(entry)}
            )
            continue
        if isinstance(entry, DisplayEvent):
            chronology.append({"kind": "event", "event": display_event_payload(entry)})
            continue
        raise TypeError("display replay contains an unknown chronology entry")

    warnings: list[dict[str, object]] = []
    for warning in replay.warnings:
        payload: dict[str, object] = {"code": warning.code}
        if warning.record_index is not None:
            payload["record_index"] = warning.record_index
        if warning.record_type is not None:
            payload["record_type"] = warning.record_type
        warnings.append(payload)

    return {
        "root_session_id": replay.root_session_id,
        "chronology": chronology,
        "complete": replay.complete,
        "warnings": warnings,
        "high_watermark": replay.high_watermark,
        "record_count": replay.record_count,
    }


def sdk_message_to_ui_events(message: object) -> tuple[GatewayProductEvent, ...]:
    """Map a public Raygent SDK message to safe product events."""

    message_type = _string_field(message, "type")
    if message_type in _UNSUPPORTED_SDK_TYPES:
        return ()

    session_id = _session_id(message)
    if message_type == "assistant":
        return (
            GatewayProductEvent("message.start", session_id=session_id),
            GatewayProductEvent(
                "message.complete",
                {"text": _display_text_from_message(message)},
                session_id=session_id,
            ),
        )

    subtype = _string_field(message, "subtype")
    if message_type == "system" and subtype == "compact_boundary":
        return (
            GatewayProductEvent(
                "status.update",
                {"kind": "compressing", "text": _compact_boundary_text(message)},
                session_id=session_id,
            ),
        )

    if message_type == "result" and bool(_field(message, "is_error")):
        return (
            GatewayProductEvent(
                "error",
                {"message": _result_error_text(message)},
                session_id=session_id,
            ),
        )

    return ()


def kernel_event_to_ui_events(event: object) -> tuple[GatewayProductEvent, ...]:
    """Map a metadata-only or redacted kernel event to safe activity."""

    policy = _string_field(event, "content_policy") or "metadata_only"
    event_type = _string_field(event, "type")
    if policy not in _SAFE_KERNEL_POLICIES or not event_type:
        return ()

    label = _kernel_activity_label(event, event_type)
    if not label:
        return ()
    return (
        GatewayProductEvent(
            "status.update",
            {"kind": "activity", "text": label},
            session_id=_session_id(event),
        ),
    )


def _display_capability_payload(capability: DisplayCapability) -> dict[str, object]:
    payload: dict[str, object] = {
        "supported": capability.supported,
        "available": capability.available,
        "enabled": capability.enabled,
    }
    if capability.reason is not None:
        payload["reason"] = capability.reason
    return payload


def _display_text_from_message(message: object) -> str:
    payload = _field(message, "message")
    content = _field(payload, "content")
    if isinstance(content, str):
        return _bounded_text(content, _MAX_TEXT_CHARS)
    if isinstance(content, Mapping):
        return _display_text_from_block(content)
    if isinstance(content, Iterable) and not isinstance(content, (bytes, bytearray, str)):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, Mapping):
                text = _display_text_from_block(item)
                if text:
                    chunks.append(text)
        return _bounded_text("".join(chunks), _MAX_TEXT_CHARS)
    return ""


def _display_text_from_block(block: Mapping[str, object]) -> str:
    if block.get("type") != "text":
        return ""
    text = block.get("text")
    return text if isinstance(text, str) else ""


def _compact_boundary_text(message: object) -> str:
    kind = _bounded_text(_string_field(message, "kind") or "compact", 40)
    summary = _bounded_text(_string_field(message, "summary") or "", 100)
    if summary:
        return f"compact boundary: {kind} - {summary}"
    return f"compact boundary: {kind}"


def _result_error_text(message: object) -> str:
    errors = _field(message, "errors")
    if isinstance(errors, Iterable) and not isinstance(errors, (bytes, bytearray, str)):
        parts = [
            _bounded_text(str(item), 120)
            for item in errors
            if str(item).strip()
        ]
        if parts:
            return "; ".join(parts)[:_MAX_ACTIVITY_CHARS]
    subtype = _string_field(message, "subtype") or "error"
    return _bounded_text(f"Raygent run ended with {subtype}", _MAX_ACTIVITY_CHARS)


def _kernel_activity_label(event: object, event_type: str) -> str:
    label = _human_kernel_event_label(event_type)
    iteration = _field(event, "iteration")
    if isinstance(iteration, int):
        label = f"{label} - iter {iteration}"
    return _bounded_text(label, _MAX_ACTIVITY_CHARS)


def _human_kernel_event_label(event_type: str) -> str:
    label = _KERNEL_EVENT_LABELS.get(event_type)
    if label:
        return label
    normalized = event_type.replace("_", ".").replace("-", ".")
    parts = [part for part in normalized.split(".") if part]
    if not parts:
        return "kernel activity"
    return " ".join(parts[-3:]).replace("_", " ") or "kernel activity"


def _session_id(value: object) -> str | None:
    return _string_field(value, "session_id") or None


def _string_field(value: object, name: str) -> str | None:
    field = _field(value, name)
    return field if isinstance(field, str) and field else None


def _field(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _bounded_text(value: str, limit: int) -> str:
    text = value.strip()
    if len(text) <= limit:
        return text
    return f"{text[: max(0, limit - 3)]}..."


__all__ = [
    "GatewayProductEvent",
    "display_capabilities_payload",
    "display_event_payload",
    "display_replay_payload",
    "kernel_event_to_ui_events",
    "sdk_message_to_ui_events",
]
