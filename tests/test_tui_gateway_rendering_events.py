"""RTUIH-003A safe gateway rendering-event mapper tests."""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from typing import Any

from tui_gateway.rendering_events import (
    kernel_event_to_ui_events,
    rendering_capabilities_payload,
    sdk_message_to_ui_events,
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
        self.assertFalse(caps["message_delta"])
        self.assertFalse(caps["tool_progress"])


if __name__ == "__main__":
    unittest.main()
