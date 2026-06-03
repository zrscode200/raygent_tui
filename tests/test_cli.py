from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from raygent_tui.cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> str:
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = main(list(args))
        self.assertEqual(code, 0)
        return stream.getvalue()

    def test_status_default(self) -> None:
        output = self.run_cli("status", "--width", "72")
        self.assertIn("RAYGENT OPERATOR", output)
        self.assertIn("Workspace", output)

    def test_events_json(self) -> None:
        output = self.run_cli("events", "--json")
        first = json.loads(output.splitlines()[0])
        self.assertEqual(first["id"], "evt-001")
        self.assertEqual(first["kind"], "session.resumed")

    def test_command_receipt(self) -> None:
        output = self.run_cli("command", "checkpoint.create", "--target-id", "obj-001")
        receipt = json.loads(output)
        self.assertEqual(receipt["kind"], "command.checkpoint.create")
        self.assertIn("obj-001", receipt["detail"])

    def test_review_transcript_renders_summary_and_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "tr-meta",
                            "session_id": "sess-1",
                            "created_at": 1.0,
                            "label": "Operator run",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "tr-user",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "review this session"},
                        },
                        {
                            "type": "compact_boundary",
                            "entry_id": "tr-compact",
                            "session_id": "sess-1",
                            "created_at": 3.0,
                            "boundary": {
                                "kind": "autocompact",
                                "summary": "older context summarized",
                            },
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "tr-terminal",
                            "session_id": "sess-1",
                            "created_at": 4.0,
                            "event": {"type": "terminal_result", "reason": "completed"},
                        },
                        {
                            "type": "tombstone",
                            "entry_id": "tr-tombstone",
                            "session_id": "sess-1",
                            "created_at": 5.0,
                            "reason": "discarded fallback stream",
                        },
                        {
                            "type": "debug_snapshot",
                            "entry_id": "tr-debug",
                            "session_id": "sess-1",
                            "created_at": 6.0,
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli(
                "review",
                str(transcript_path),
                "--width",
                "140",
                "--debug",
            )

        self.assertIn("RAYGENT SESSION REVIEW", output)
        self.assertIn("Session: Operator run [sess-1]", output)
        self.assertIn("Counts: 1 messages, 1 compactions, 1 stream events", output)
        self.assertIn("message.user", output)
        self.assertIn("review this session", output)
        self.assertIn("compact_boundary", output)
        self.assertIn("older context summarized", output)
        self.assertIn("Stream terminal_result - completed", output)
        self.assertIn("Tombstone - discarded fallback stream", output)
        self.assertIn("runtime_event", output)
        self.assertIn("source_id=tr-debug", output)
        self.assertIn("unsupported transcript entry type debug_snapshot", output)

        self.assertLess(output.index("message.user"), output.index("compact_boundary"))
        self.assertLess(output.index("compact_boundary"), output.index("Stream terminal_result"))

    def test_review_transcript_requires_session_id_for_multiple_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "sessions.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {"type": "message", "entry_id": "a", "session_id": "sess-a"},
                        {"type": "message", "entry_id": "b", "session_id": "sess-b"},
                    )
                ),
                encoding="utf-8",
            )

            stream = io.StringIO()
            error_stream = io.StringIO()
            with redirect_stdout(stream), redirect_stderr(error_stream):
                code = main(["review", str(transcript_path)])

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("multiple sessions found", error_stream.getvalue())

    def test_review_transcript_accepts_session_id_for_multiple_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "sessions.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "message",
                            "entry_id": "a",
                            "session_id": "sess-a",
                            "message": {"role": "user", "content": "session a"},
                        },
                        {
                            "type": "message",
                            "entry_id": "b",
                            "session_id": "sess-b",
                            "message": {"role": "user", "content": "session b"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli("review", str(transcript_path), "--session-id", "sess-b")

        self.assertIn("Session: (unlabeled) [sess-b]", output)
        self.assertIn("session b", output)
        self.assertNotIn("session a", output)

    def test_sessions_command_lists_transcript_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-1",
                            "created_at": 1.0,
                            "label": "Operator run",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "start"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli("sessions", tmpdir, "--width", "120")

        self.assertIn("RAYGENT SESSIONS", output)
        self.assertIn("Session: Operator run [sess-1]", output)
        self.assertIn("Counts: 1 messages", output)
        self.assertIn("session.jsonl", output)


if __name__ == "__main__":
    unittest.main()
