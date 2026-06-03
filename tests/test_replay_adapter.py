from __future__ import annotations

import json
import unittest

from raygent_tui.adapters.replay import ReplayAdapter


def _entry(**values: object) -> dict[str, object]:
    return values


class ReplayAdapterTests(unittest.TestCase):
    def test_builds_session_summary_from_raygent_transcript_entries(self) -> None:
        adapter = ReplayAdapter(
            [
                _entry(
                    type="session_metadata",
                    entry_id="tr-meta",
                    session_id="sess-1",
                    created_at=1.0,
                    label="Operator run",
                    cwd="/repo",
                    mode="default",
                ),
                _entry(
                    type="message",
                    entry_id="tr-user",
                    session_id="sess-1",
                    created_at=2.0,
                    message={"role": "user", "content": "start"},
                ),
                _entry(
                    type="message",
                    entry_id="tr-child",
                    session_id="sess-1",
                    agent_id="agent-a",
                    created_at=3.0,
                    message={"role": "assistant", "content": "working"},
                ),
                _entry(
                    type="compact_boundary",
                    entry_id="tr-compact",
                    session_id="sess-1",
                    created_at=4.0,
                    boundary={
                        "kind": "autocompact",
                        "message_index": 2,
                        "summary": "Older work summarized.",
                    },
                ),
                _entry(
                    type="stream_event",
                    entry_id="tr-stream",
                    session_id="sess-1",
                    created_at=5.0,
                    event={"type": "message_delta", "text": "hello"},
                ),
                _entry(
                    type="content_replacement",
                    entry_id="tr-replace",
                    session_id="sess-1",
                    created_at=6.0,
                    replacements=[{"tool_use_id": "tool-1"}],
                ),
                _entry(
                    type="tombstone",
                    entry_id="tr-tombstone",
                    session_id="sess-1",
                    created_at=7.0,
                    reason="discarded fallback stream",
                ),
            ]
        )

        session = adapter.get_session("sess-1")

        self.assertEqual(session.summary.id, "sess-1")
        self.assertEqual(session.summary.label, "Operator run")
        self.assertEqual(session.summary.cwd, "/repo")
        self.assertEqual(session.summary.message_count, 2)
        self.assertEqual(session.summary.compact_boundary_count, 1)
        self.assertEqual(session.summary.stream_event_count, 1)
        self.assertEqual(session.summary.content_replacement_count, 1)
        self.assertEqual(session.summary.tombstone_count, 1)
        self.assertEqual(session.summary.sidechain_agent_ids, ("agent-a",))
        self.assertEqual(session.summary.started_at, 1.0)
        self.assertEqual(session.summary.updated_at, 7.0)

    def test_timeline_maps_raygent_entries_to_operator_events(self) -> None:
        adapter = ReplayAdapter(
            [
                _entry(
                    type="stream_event",
                    entry_id="tr-stream-error",
                    session_id="sess-1",
                    created_at=4.0,
                    event={"type": "provider_error", "error": "rate limited"},
                ),
                _entry(
                    type="message",
                    entry_id="tr-message",
                    session_id="sess-1",
                    created_at=2.0,
                    message={
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": "I will inspect the repo."},
                            {"type": "tool_use", "name": "Read"},
                        ],
                    },
                ),
                _entry(
                    type="compact_boundary",
                    entry_id="tr-compact",
                    session_id="sess-1",
                    created_at=3.0,
                    boundary={"kind": "autocompact", "summary": "condensed"},
                ),
            ]
        )

        timeline = adapter.timeline("sess-1")

        self.assertEqual([event.id for event in timeline], ["tr-message", "tr-compact", "tr-stream-error"])
        self.assertEqual(timeline[0].kind, "message.assistant")
        self.assertIn("I will inspect the repo", timeline[0].detail)
        self.assertIn("tool_use:Read", timeline[0].detail)
        self.assertEqual(timeline[1].kind, "compact_boundary")
        self.assertEqual(timeline[1].detail, "condensed")
        self.assertEqual(timeline[2].kind, "stream_event")
        self.assertEqual(timeline[2].severity, "error")
        self.assertEqual(timeline[2].detail, "rate limited")

    def test_timeline_preserves_transcript_order_for_equal_timestamps(self) -> None:
        adapter = ReplayAdapter(
            [
                _entry(
                    type="stream_event",
                    entry_id="tr-z",
                    session_id="sess-1",
                    created_at=1.0,
                    event={"type": "content_block_delta", "text": "first"},
                ),
                _entry(
                    type="stream_event",
                    entry_id="tr-a",
                    session_id="sess-1",
                    created_at=1.0,
                    event={"type": "content_block_delta", "text": "second"},
                ),
            ]
        )

        timeline = adapter.timeline("sess-1")

        self.assertEqual([event.id for event in timeline], ["tr-z", "tr-a"])
        self.assertEqual([event.detail for event in timeline], ["first", "second"])

    def test_accepts_real_raygent_jsonl_entry_shapes(self) -> None:
        lines = [
            json.dumps(
                {
                    "type": "session_metadata",
                    "entry_id": "tr-meta",
                    "session_id": "sess-1",
                    "created_at": 1.0,
                    "cwd": "/repo",
                    "version": "0.1.0",
                    "label": "Raygent run",
                    "mode": "default",
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "type": "message",
                    "entry_id": "tr-msg",
                    "parent_entry_id": None,
                    "logical_parent_entry_id": None,
                    "session_id": "sess-1",
                    "runtime_session_id": None,
                    "agent_id": None,
                    "is_sidechain": False,
                    "created_at": 2.0,
                    "cwd": "/repo",
                    "version": "0.1.0",
                    "message": {"role": "user", "content": "review the session"},
                    "provider_message_id": "provider-1",
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "type": "compact_boundary",
                    "entry_id": "tr-compact",
                    "session_id": "sess-1",
                    "agent_id": None,
                    "created_at": 3.0,
                    "boundary": {
                        "message_index": 4,
                        "kind": "autocompact",
                        "summary": "summary text",
                    },
                    "post_compact_message_count": 2,
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "type": "content_replacement",
                    "entry_id": "tr-replacement",
                    "session_id": "sess-1",
                    "agent_id": None,
                    "created_at": 4.0,
                    "replacements": [
                        {
                            "tool_use_id": "tool-1",
                            "replacement": "<tool result replaced>",
                            "path": ".raygent/replaced/tool-1.txt",
                            "original_size_chars": 10000,
                        }
                    ],
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "type": "stream_event",
                    "entry_id": "tr-stream",
                    "session_id": "sess-1",
                    "agent_id": None,
                    "created_at": 5.0,
                    "event": {"type": "message_delta", "text": "delta text"},
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "type": "tombstone",
                    "entry_id": "tr-tombstone",
                    "session_id": "sess-1",
                    "agent_id": None,
                    "created_at": 6.0,
                    "target_entry_id": "tr-stream-old",
                    "target_message_id": None,
                    "reason": "stream fallback discarded",
                    "event": {"type": "provider_error"},
                },
                sort_keys=True,
            ),
        ]

        session = ReplayAdapter.from_jsonl_lines(lines).get_session("sess-1")

        self.assertEqual(session.summary.label, "Raygent run")
        self.assertEqual(session.summary.message_count, 1)
        self.assertEqual(session.summary.compact_boundary_count, 1)
        self.assertEqual(session.summary.content_replacement_count, 1)
        self.assertEqual(session.summary.stream_event_count, 1)
        self.assertEqual(session.summary.tombstone_count, 1)
        self.assertEqual(
            [event.kind for event in session.timeline],
            [
                "session.metadata",
                "message.user",
                "compact_boundary",
                "content_replacement",
                "stream_event",
                "tombstone",
            ],
        )

    def test_jsonl_parser_skips_malformed_lines_and_reports_warnings(self) -> None:
        adapter = ReplayAdapter.from_jsonl_lines(
            [
                json.dumps(
                    {
                        "type": "session_metadata",
                        "entry_id": "tr-meta",
                        "session_id": "sess-1",
                        "created_at": 1.0,
                    }
                ),
                "not-json",
                json.dumps(["not", "an", "object"]),
                json.dumps(
                    {
                        "type": "unexpected",
                        "entry_id": "tr-unknown",
                        "session_id": "sess-1",
                        "created_at": 2.0,
                    }
                ),
            ]
        )

        session = adapter.get_session("sess-1")

        self.assertEqual(session.summary.warning_count, 3)
        self.assertIn("malformed JSON", session.warnings[0])
        self.assertIn("not an object", session.warnings[1])
        self.assertIn("unsupported transcript entry type unexpected", session.warnings[2])
        self.assertEqual(adapter.timeline("sess-1")[-1].kind, "runtime_event")


if __name__ == "__main__":
    unittest.main()
