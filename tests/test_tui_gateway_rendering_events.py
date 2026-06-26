"""RTUIH-003A safe gateway rendering-event mapper tests."""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from tui_gateway.rendering_events import (
    kernel_event_to_ui_events,
    rendering_capabilities_payload,
    sdk_message_to_ui_events,
    stream_event_to_ui_events,
)


@dataclass(frozen=True)
class MessageLike:
    type: str
    session_id: str = "session-1"
    message: dict[str, Any] | None = None
    subtype: str = ""
    kind: str = ""
    summary: str = ""
    is_error: bool = False
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class KernelEventLike:
    type: str
    session_id: str = "session-1"
    source: str = "query"
    content_policy: str = "metadata_only"
    iteration: int | None = None
    data: dict[str, Any] | None = None


class RenderingEventMapperTests(unittest.TestCase):
    def test_assistant_message_extracts_only_display_safe_text_blocks(self) -> None:
        [started, completed] = sdk_message_to_ui_events(
            MessageLike(
                type="assistant",
                message={
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "text": "SECRET_THINKING"},
                        {"type": "text", "text": "visible"},
                        {"type": "tool_use", "input": {"path": "/tmp/SECRET_PATH"}},
                        {"text": " legacy-text"},
                    ],
                },
            )
        )

        self.assertEqual(started.type, "message.start")
        self.assertEqual(completed.type, "message.complete")
        self.assertEqual(completed.payload, {"text": "visible"})

    def test_assistant_message_requires_explicit_text_block_type(self) -> None:
        [_started, completed] = sdk_message_to_ui_events(
            MessageLike(
                type="assistant",
                message={
                    "role": "assistant",
                    "content": [
                        {"text": "typeless text must stay hidden"},
                        {"type": "", "text": "empty type must stay hidden"},
                    ],
                },
            )
        )

        self.assertEqual(completed.payload, {"text": ""})

    def test_assistant_mapping_content_is_not_treated_as_iterable_text(self) -> None:
        [_started, completed] = sdk_message_to_ui_events(
            {
                "type": "assistant",
                "session_id": "session-1",
                "message": {
                    "role": "assistant",
                    "content": {"type": "text", "text": "mapped text"},
                },
            }
        )
        [_ignored_start, ignored_complete] = sdk_message_to_ui_events(
            {
                "type": "assistant",
                "session_id": "session-1",
                "message": {
                    "role": "assistant",
                    "content": {"type": "thinking", "text": "SECRET_THINKING"},
                },
            }
        )

        self.assertEqual(completed.payload, {"text": "mapped text"})
        self.assertEqual(ignored_complete.payload, {"text": ""})

    def test_compact_boundary_and_error_result_map_to_bounded_status(self) -> None:
        [compact] = sdk_message_to_ui_events(
            MessageLike(
                type="system",
                subtype="compact_boundary",
                kind="autocompact",
                summary="older transcript summarized",
            )
        )
        [error] = sdk_message_to_ui_events(
            MessageLike(
                type="result",
                subtype="error_aborted",
                is_error=True,
                errors=("abort signaled",),
            )
        )

        self.assertEqual(compact.type, "status.update")
        self.assertEqual(compact.payload["kind"], "compressing")
        self.assertIn("autocompact", compact.payload["text"])
        self.assertEqual(error.type, "error")
        self.assertEqual(error.payload, {"message": "abort signaled"})

    def test_kernel_events_ignore_data_and_require_safe_content_policy(self) -> None:
        [activity] = kernel_event_to_ui_events(
            KernelEventLike(
                type="model.stream.event",
                iteration=3,
                data={"payload": "SECRET_PROVIDER_PAYLOAD"},
            )
        )
        unsafe = kernel_event_to_ui_events(
            KernelEventLike(
                type="model.stream.raw",
                content_policy="content_opt_in",
                data={"payload": "SECRET_CONTENT"},
            )
        )

        self.assertEqual(activity.type, "status.update")
        self.assertEqual(activity.payload["kind"], "activity")
        self.assertEqual(activity.payload["text"], "model stream activity - iter 3")
        self.assertNotIn("SECRET_PROVIDER_PAYLOAD", activity.payload["text"])
        self.assertEqual(unsafe, ())

    def test_kernel_event_labels_are_operator_readable_without_source_dump(self) -> None:
        [turn_started] = kernel_event_to_ui_events(
            KernelEventLike(type="query.turn.started", source="query")
        )
        [unknown] = kernel_event_to_ui_events(
            KernelEventLike(type="runtime.private_event.completed", source="internal")
        )

        self.assertEqual(turn_started.payload["text"], "turn started")
        self.assertEqual(unknown.payload["text"], "private event completed")
        self.assertNotIn("internal:", unknown.payload["text"])

    def test_unsupported_rich_stream_messages_and_unknown_messages_are_noops(self) -> None:
        self.assertEqual(
            sdk_message_to_ui_events({"type": "model_stream_event", "payload": "secret"}),
            (),
        )
        self.assertEqual(sdk_message_to_ui_events({"type": "tool_progress"}), ())
        self.assertEqual(sdk_message_to_ui_events({"type": "unexpected"}), ())

    def test_rendering_capabilities_are_truthful_about_public_surface(self) -> None:
        caps = rendering_capabilities_payload()

        self.assertTrue(caps["assistant_complete"])
        self.assertTrue(caps["kernel_metadata_activity"])
        # RTUIH-011: Raygent's opt-in display-safe stream surface is now live.
        self.assertTrue(caps["message_delta"])
        self.assertTrue(caps["tool_start"])
        self.assertTrue(caps["tool_progress"])
        self.assertTrue(caps["tool_complete"])
        self.assertTrue(caps["reasoning_available"])
        # reasoning CONTENT/deltas remain gated (availability only, no hidden CoT)
        self.assertFalse(caps["reasoning_delta"])


class StreamEventMapperTests(unittest.TestCase):
    """RTUIH-011A: map Raygent's opt-in display-safe SDK stream events."""

    def test_message_delta_maps_to_text_frame(self) -> None:
        events = stream_event_to_ui_events(
            {"type": "message.delta", "session_id": "s1", "text": "Hel", "is_final": False}
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].type, "message.delta")
        self.assertEqual(events[0].payload, {"text": "Hel"})
        self.assertEqual(events[0].session_id, "s1")

    def test_empty_message_delta_is_noop(self) -> None:
        self.assertEqual(stream_event_to_ui_events({"type": "message.delta", "text": ""}), ())

    def test_reasoning_available_marks_availability_without_content(self) -> None:
        events = stream_event_to_ui_events(
            {"type": "reasoning.available", "available": True, "char_count": 1200}
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].type, "reasoning.available")
        # availability only — no fabricated reasoning content
        self.assertEqual(events[0].payload, {"text": "reasoning available", "verbose": True})

    def test_reasoning_unavailable_is_noop(self) -> None:
        self.assertEqual(
            stream_event_to_ui_events({"type": "reasoning.available", "available": False}), ()
        )

    def test_tool_start_forwards_id_and_name(self) -> None:
        events = stream_event_to_ui_events(
            {"type": "tool.start", "tool_use_id": "t1", "tool_name": "patch", "started_at_s": 1.0}
        )
        self.assertEqual(events[0].type, "tool.start")
        self.assertEqual(events[0].payload, {"tool_id": "t1", "name": "patch"})

    def test_tool_progress_forwards_bounded_preview_keyed_by_id(self) -> None:
        events = stream_event_to_ui_events(
            {"type": "tool.progress", "tool_use_id": "t1", "tool_name": "patch", "message": "writing file"}
        )
        self.assertEqual(events[0].type, "tool.progress")
        self.assertEqual(events[0].payload, {"tool_id": "t1", "name": "patch", "preview": "writing file"})

    def test_tool_complete_ok_has_no_error(self) -> None:
        events = stream_event_to_ui_events(
            {
                "type": "tool.complete", "tool_use_id": "t1", "tool_name": "patch",
                "status": "completed", "summary": "done", "duration_s": 0.5,
            }
        )
        self.assertEqual(
            events[0].payload, {"tool_id": "t1", "name": "patch", "summary": "done", "duration_s": 0.5}
        )
        self.assertNotIn("error", events[0].payload)

    def test_tool_complete_failure_surfaces_error_type(self) -> None:
        events = stream_event_to_ui_events(
            {
                "type": "tool.complete", "tool_use_id": "t1", "tool_name": "bash",
                "status": "failed", "error_type": "NonZeroExit",
            }
        )
        self.assertEqual(events[0].payload["error"], "NonZeroExit")

    def test_missing_tool_id_is_noop(self) -> None:
        self.assertEqual(stream_event_to_ui_events({"type": "tool.start", "tool_name": "x"}), ())

    def test_unknown_stream_type_is_noop(self) -> None:
        self.assertEqual(stream_event_to_ui_events({"type": "model.raw_chunk", "text": "x"}), ())

    def test_text_and_preview_are_bounded(self) -> None:
        delta = stream_event_to_ui_events({"type": "message.delta", "text": "x" * 9000})[0]
        # _bounded_text truncates to (cap - 1) then appends a "..." marker.
        self.assertTrue(delta.payload["text"].endswith("..."))
        self.assertLessEqual(len(delta.payload["text"]), 4000 + 2)
        prog = stream_event_to_ui_events(
            {"type": "tool.progress", "tool_use_id": "t1", "tool_name": "x", "message": "y" * 2000}
        )[0]
        self.assertLessEqual(len(prog.payload["preview"]), 512 + 2)

    def test_raw_extra_fields_are_never_forwarded(self) -> None:
        # Even if a fixture supplies raw internal fields, the mapper forwards
        # only whitelisted display-safe payload keys.
        events = stream_event_to_ui_events(
            {
                "type": "tool.complete", "tool_use_id": "t1", "tool_name": "bash", "status": "completed",
                "raw_tool_input": "rm -rf /", "provider_payload": {"key": "secret"}, "thinking": "hidden",
            }
        )
        self.assertEqual(set(events[0].payload.keys()), {"tool_id", "name"})

    def test_attribute_object_events_also_map(self) -> None:
        # Duck-typed: real SDKStreamEvent dataclasses use attribute access.
        ev = SimpleNamespace(type="message.delta", session_id="s9", text="hi")
        events = stream_event_to_ui_events(ev)
        self.assertEqual(events[0].payload, {"text": "hi"})
        self.assertEqual(events[0].session_id, "s9")


if __name__ == "__main__":
    unittest.main()
