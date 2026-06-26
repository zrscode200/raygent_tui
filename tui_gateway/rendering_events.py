"""Safe Raygent SDK/kernel event mapping for the gateway UI contract.

This module is deliberately pure and duck-typed. It translates only facts the
current public Raygent SDK exposes to embedders: SDK messages, metadata-only
kernel events, and the opt-in display-safe SDK stream surface. Internal/raw
model-stream, tool payload, provider payload, and hidden-reasoning data remain
unsupported.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

RICH_STREAM_CAPABILITY_STATUS: dict[str, bool] = {
    "assistant_complete": True,
    "compact_boundary": True,
    "result_status": True,
    "kernel_metadata_activity": True,
    "message_delta": True,
    # Raygent's stream surface exposes reasoning AVAILABILITY, not reasoning
    # content/deltas — keep `reasoning_delta` false and report availability
    # separately so the capability map stays truthful.
    "reasoning_delta": False,
    "reasoning_available": True,
    "tool_start": True,
    "tool_progress": True,
    "tool_complete": True,
}

_MAX_TEXT_CHARS = 4000
_MAX_ACTIVITY_CHARS = 160
_MAX_TOOL_PREVIEW_CHARS = 512
_SAFE_KERNEL_POLICIES = {"metadata_only", "redacted"}
_UNSUPPORTED_STREAM_TYPES = {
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
class GatewayRenderingEvent:
    """One gateway UI event produced by safe public Raygent facts."""

    type: str
    payload: Mapping[str, Any] | None = None
    session_id: str | None = None


def rendering_capabilities_payload() -> dict[str, bool]:
    """Return a JSON-compatible snapshot of current rendering capability."""

    return dict(RICH_STREAM_CAPABILITY_STATUS)


def stream_event_to_ui_events(event: object) -> tuple[GatewayRenderingEvent, ...]:
    """Map a public, display-safe Raygent SDK stream event to gateway UI events.

    Raygent's opt-in stream surface (`on_stream_event`) is already display-safe
    and bounded: text deltas carry display text only, reasoning is
    availability-only (no hidden chain-of-thought), and tool lifecycle events
    carry a stable `tool_use_id` plus bounded public fields. This forwards those
    facts onto the existing UI event contract; it never reads raw provider
    payloads, tool input/result bodies, or hidden reasoning, and re-bounds text
    defensively even though the SDK already caps it.
    """

    event_type = _string_field(event, "type")
    session_id = _session_id(event)

    if event_type == "message.delta":
        text = _field(event, "text")
        if not isinstance(text, str) or not text:
            return ()
        return (
            GatewayRenderingEvent(
                "message.delta",
                {"text": _bounded_text(text, _MAX_TEXT_CHARS)},
                session_id=session_id,
            ),
        )

    if event_type == "reasoning.available":
        if not bool(_field(event, "available")):
            return ()
        # Availability marker only: Raygent exposes no reasoning content here,
        # so forward a generic label rather than fabricate a summary. The UI
        # uses the text-bearing marker to paint a live thinking indicator.
        return (
            GatewayRenderingEvent(
                "reasoning.available",
                {"text": "reasoning available", "verbose": True},
                session_id=session_id,
            ),
        )

    if event_type == "tool.start":
        tool_id = _string_field(event, "tool_use_id")
        if not tool_id:
            return ()
        return (
            GatewayRenderingEvent(
                "tool.start",
                {"tool_id": tool_id, "name": _string_field(event, "tool_name") or "tool"},
                session_id=session_id,
            ),
        )

    if event_type == "tool.progress":
        tool_id = _string_field(event, "tool_use_id")
        message = _string_field(event, "message")
        if not tool_id or not message:
            return ()
        return (
            GatewayRenderingEvent(
                "tool.progress",
                {
                    "tool_id": tool_id,
                    "name": _string_field(event, "tool_name") or "",
                    "preview": _bounded_text(message, _MAX_TOOL_PREVIEW_CHARS),
                },
                session_id=session_id,
            ),
        )

    if event_type == "tool.complete":
        tool_id = _string_field(event, "tool_use_id")
        if not tool_id:
            return ()
        status = _string_field(event, "status") or "completed"
        payload: dict[str, Any] = {
            "tool_id": tool_id,
            "name": _string_field(event, "tool_name") or "",
        }
        if status != "completed":
            payload["error"] = _string_field(event, "error_type") or status
        summary = _string_field(event, "summary")
        if summary:
            payload["summary"] = _bounded_text(summary, _MAX_ACTIVITY_CHARS)
        duration = _field(event, "duration_s")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            payload["duration_s"] = duration
        return (GatewayRenderingEvent("tool.complete", payload, session_id=session_id),)

    return ()


def sdk_message_to_ui_events(message: object) -> tuple[GatewayRenderingEvent, ...]:
    """Map a public Raygent SDK message to gateway UI events."""

    message_type = _string_field(message, "type")
    if message_type in _UNSUPPORTED_STREAM_TYPES:
        return ()

    session_id = _session_id(message)

    if message_type == "assistant":
        return (
            GatewayRenderingEvent("message.start", session_id=session_id),
            GatewayRenderingEvent(
                "message.complete",
                {"text": _display_text_from_message(message)},
                session_id=session_id,
            ),
        )

    subtype = _string_field(message, "subtype")
    if message_type == "system" and subtype == "compact_boundary":
        return (
            GatewayRenderingEvent(
                "status.update",
                {
                    "kind": "compressing",
                    "text": _compact_boundary_text(message),
                },
                session_id=session_id,
            ),
        )

    if message_type == "result" and bool(_field(message, "is_error")):
        return (
            GatewayRenderingEvent(
                "error",
                {"message": _result_error_text(message)},
                session_id=session_id,
            ),
        )

    return ()


def kernel_event_to_ui_events(event: object) -> tuple[GatewayRenderingEvent, ...]:
    """Map a metadata-only/redacted Raygent kernel event to UI activity."""

    policy = _string_field(event, "content_policy") or "metadata_only"
    event_type = _string_field(event, "type")
    if policy not in _SAFE_KERNEL_POLICIES or not event_type:
        return ()

    label = _kernel_activity_label(event, event_type)
    if not label:
        return ()

    return (
        GatewayRenderingEvent(
            "status.update",
            {"kind": "activity", "text": label},
            session_id=_session_id(event),
        ),
    )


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
                continue
            if not isinstance(item, Mapping):
                continue
            text = _display_text_from_block(item)
            if text:
                chunks.append(text)
        return _bounded_text("".join(chunks), _MAX_TEXT_CHARS)
    return ""


def _display_text_from_block(block: Mapping[str, object]) -> str:
    block_type = block.get("type")
    if block_type != "text":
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
    parts = parts[-3:]
    return " ".join(parts).replace("_", " ") or "kernel activity"


def _session_id(value: object) -> str | None:
    session_id = _string_field(value, "session_id")
    return session_id or None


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
    return f"{text[: max(0, limit - 1)]}..."


__all__ = [
    "GatewayRenderingEvent",
    "RICH_STREAM_CAPABILITY_STATUS",
    "kernel_event_to_ui_events",
    "rendering_capabilities_payload",
    "sdk_message_to_ui_events",
    "stream_event_to_ui_events",
]
