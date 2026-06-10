from __future__ import annotations

import unittest
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from raygent_tui.adapters.live import LiveEventAdapter


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True)
class PermissionDenial:
    tool_use_id: str
    tool_name: str
    tool_input: dict[str, Any]
    reason: str


@dataclass(frozen=True)
class FakeTerminal:
    reason: str
    message: str | None = None
    turn_count: int = 0


@dataclass(frozen=True)
class FakeTerminalEvent:
    type: Literal["terminal"] = "terminal"
    session_id: str = "sess-live"
    terminal: FakeTerminal = FakeTerminal(reason="completed")
    created_at: float = 0.0


@dataclass(frozen=True)
class FrozenStreamEvent:
    event: object
    type: Literal["model_stream_event"] = "model_stream_event"
    session_id: str = "sess-live"
    created_at: float = 0.0


class LiveEventAdapterTests(unittest.TestCase):
    def test_maps_query_engine_sdk_messages_to_operator_session(self) -> None:
        adapter = LiveEventAdapter(
            [
                {
                    "type": "system",
                    "subtype": "init",
                    "session_id": "sess-live",
                    "model": "claude-opus-4-7",
                    "permission_mode": "default",
                    "tools": ["Read", "Write"],
                    "created_at": 1.0,
                },
                {
                    "type": "assistant",
                    "session_id": "sess-live",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": "I will inspect the repo."},
                            {"type": "tool_use", "name": "Read"},
                        ],
                    },
                    "created_at": 2.0,
                },
                {
                    "type": "system",
                    "subtype": "compact_boundary",
                    "session_id": "sess-live",
                    "kind": "autocompact",
                    "summary": "Older work summarized.",
                    "created_at": 3.0,
                },
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "sess-live",
                    "is_error": False,
                    "num_turns": 2,
                    "result": "done",
                    "usage": Usage(input_tokens=10, output_tokens=4, cost_usd=0.02),
                    "permission_denials": [
                        PermissionDenial(
                            tool_use_id="tu-write",
                            tool_name="Write",
                            tool_input={"path": "README.md"},
                            reason="operator denied",
                        )
                    ],
                    "created_at": 4.0,
                },
            ],
            label="Live run",
        )

        session = adapter.get_session("sess-live")

        self.assertEqual(session.summary.source, "live")
        self.assertEqual(session.summary.label, "Live run")
        self.assertEqual(session.summary.message_count, 1)
        self.assertEqual(session.summary.compact_boundary_count, 1)
        self.assertEqual(session.summary.started_at, 1.0)
        self.assertEqual(session.summary.updated_at, 4.0)
        self.assertEqual(
            [event.kind for event in session.timeline],
            [
                "runtime_event",
                "message.assistant",
                "compact_boundary",
                "runtime.terminal",
                "runtime.permission",
            ],
        )
        self.assertIn("model=claude-opus-4-7", session.timeline[0].detail)
        self.assertIn("tool_use:Read", session.timeline[1].detail)
        self.assertIn("Older work summarized", session.timeline[2].detail)
        self.assertIn("usage input=10 output=4", session.timeline[3].detail)
        self.assertEqual(session.timeline[3].debug["usage"]["cost_usd"], 0.02)
        self.assertEqual(len(session.decisions), 1)
        self.assertEqual(session.decisions[0].state, "denied")
        self.assertIn("operator denied", session.decisions[0].detail)
        self.assertIn("README.md", session.decisions[0].detail)

    def test_maps_lower_level_query_events(self) -> None:
        adapter = LiveEventAdapter(
            [
                {
                    "type": "tool_progress",
                    "session_id": "sess-live",
                    "tool_use_id": "tu-read",
                    "tool_name": "Read",
                    "message": "reading README.md",
                    "data": {"path": "README.md"},
                    "created_at": 1.0,
                },
                {
                    "type": "task_notifications",
                    "session_id": "sess-live",
                    "message": {
                        "role": "user",
                        "content": (
                            "<task_notification><task_id>task-1</task_id>"
                            "<status>completed</status></task_notification>"
                        ),
                    },
                    "created_at": 2.0,
                },
                FakeTerminalEvent(
                    session_id="sess-live",
                    terminal=FakeTerminal(
                        reason="completed",
                        message=None,
                        turn_count=3,
                    ),
                    created_at=3.0,
                ),
            ]
        )

        session = adapter.get_session("sess-live")

        self.assertEqual(
            [event.kind for event in session.timeline],
            [
                "runtime.tool_progress",
                "runtime.task_notification",
                "runtime.terminal",
            ],
        )
        self.assertEqual(session.timeline[0].title, "Tool progress: Read")
        self.assertEqual(session.timeline[0].detail, "reading README.md")
        self.assertEqual(
            session.timeline[1].detail,
            "<task_notification><task_id>task-1</task_id>"
            "<status>completed</status></task_notification>",
        )
        self.assertEqual(len(session.tasks), 1)
        self.assertEqual(session.tasks[0].id, "task-1")
        self.assertEqual(session.tasks[0].state, "completed")
        self.assertEqual(session.timeline[2].title, "Terminal completed")
        self.assertEqual(session.timeline[2].debug["terminal_reason"], "completed")

    def test_maps_current_raygent_task_notification_message_shape(self) -> None:
        adapter = LiveEventAdapter(
            [
                {
                    "type": "task_notifications",
                    "session_id": "sess-live",
                    "message": {
                        "role": "user",
                        "content": (
                            "[background task signals]\n"
                            "task=task_1 kind=completed tool_use_id=toolu_1\n"
                            "background work done"
                        ),
                    },
                    "created_at": 2.0,
                },
            ]
        )

        session = adapter.get_session("sess-live")

        self.assertEqual(len(session.tasks), 1)
        self.assertEqual(session.tasks[0].id, "task_1")
        self.assertEqual(session.tasks[0].state, "completed")
        self.assertIn("background work done", session.tasks[0].detail)
        self.assertIn("task=task_1 kind=completed", session.timeline[0].detail)

    def test_async_stream_constructor_collects_query_engine_events(self) -> None:
        async def events():
            yield {"type": "assistant", "session_id": "sess-live", "message": {"role": "assistant", "content": "hello"}}
            yield {"type": "result", "subtype": "success", "session_id": "sess-live", "usage": {"input_tokens": 1}}

        adapter = self.run_async(LiveEventAdapter.from_async_events(events()))

        session = adapter.get_session("sess-live")
        self.assertEqual(session.summary.message_count, 1)
        self.assertEqual(session.timeline[-1].kind, "runtime.terminal")
        self.assertEqual(session.timeline[-1].debug["usage"]["input_tokens"], 1)

    def test_dataclass_events_accept_frozen_raygent_json(self) -> None:
        adapter = LiveEventAdapter(
            [
                FrozenStreamEvent(
                    event=MappingProxyType(
                        {
                            "type": "message_delta",
                            "delta": MappingProxyType({"text": "hello"}),
                        }
                    )
                )
            ]
        )

        session = adapter.get_session("sess-live")

        self.assertEqual(session.timeline[0].kind, "stream_event")
        self.assertEqual(session.timeline[0].title, "Stream message_delta")
        self.assertEqual(session.timeline[0].debug["event"]["delta"]["text"], "hello")

    def test_unsupported_events_are_warning_timeline_entries(self) -> None:
        session = LiveEventAdapter([{"type": "surprise", "session_id": "sess-live"}]).get_session(
            "sess-live"
        )

        self.assertEqual(session.summary.warning_count, 1)
        self.assertEqual(session.timeline[0].kind, "runtime_event")
        self.assertEqual(session.timeline[0].severity, "warning")
        self.assertIn("unsupported live event type surprise", session.warnings[0])

    def run_async(self, awaitable):
        import asyncio

        return asyncio.run(awaitable)


if __name__ == "__main__":
    unittest.main()
