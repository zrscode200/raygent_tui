from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from raygent_tui.adapters.discovery import (
    DiscoveredSession,
    SessionDiscovery,
)
from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.demo import DemoRuntimeClient
from raygent_tui.domain import (
    OperatorSession,
    SessionSummary,
    TimelineEvent,
)
from raygent_tui.rich_render import (
    rich_render_session_list,
    rich_render_session_review,
    rich_render_snapshot,
)


def _capture(renderable) -> str:
    from rich.console import Console

    stream = io.StringIO()
    console = Console(file=stream, force_terminal=False, width=120)
    console.print(renderable)
    return stream.getvalue()


def _strip_ansi(text: str) -> str:
    import re

    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class RichRenderSnapshotTests(unittest.TestCase):
    def test_renders_without_error(self) -> None:
        snapshot = DemoRuntimeClient().snapshot()
        renderable = rich_render_snapshot(snapshot, width=80)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("RAYGENT OPERATOR", stripped)
        self.assertIn("Workspace", stripped)
        self.assertIn("Tasks", stripped)

    def test_handles_empty_tasks_and_workers(self) -> None:
        from raygent_tui.models import (
            Objective,
            RuntimeSnapshot,
            Workspace,
        )

        snapshot = RuntimeSnapshot(
            workspace=Workspace(id="ws", name="empty"),
            objective=Objective(id="obj", title="none", status="idle"),
            tasks=(),
            workers=(),
            pending_questions=(),
            recent_events=(),
        )
        renderable = rich_render_snapshot(snapshot, width=80)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("(none)", stripped)
        self.assertIn("Progress", stripped)


class RichRenderSessionReviewTests(unittest.TestCase):
    def test_renders_review_without_error(self) -> None:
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
                            "label": "Review Test",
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
            adapter = ReplayAdapter.from_path(transcript_path)
            session = adapter.get_session("sess-1")

        renderable = rich_render_session_review(session, width=100)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("RAYGENT SESSION REVIEW", stripped)
        self.assertIn("Review Test", stripped)
        self.assertIn("Timeline", stripped)
        self.assertIn("Warnings", stripped)

    def test_renders_with_debug(self) -> None:
        session = OperatorSession(
            summary=SessionSummary(
                id="sess-x",
                source="replay",
                label="Debug Session",
            ),
            timeline=(
                TimelineEvent(
                    id="evt-1",
                    kind="message.user",
                    title="User sent a message",
                    created_at=1.0,
                    source_type="replay",
                    source_id="entry-1",
                ),
            ),
        )
        renderable = rich_render_session_review(
            session, width=100, show_debug=True
        )
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("source_type=replay", stripped)
        self.assertIn("source_id=entry-1", stripped)

    def test_handles_empty_timeline(self) -> None:
        session = OperatorSession(
            summary=SessionSummary(
                id="sess-y",
                source="replay",
                label="Empty Session",
            ),
            timeline=(),
        )
        renderable = rich_render_session_review(session, width=100)
        output = _capture(renderable)
        self.assertIn("(none)", _strip_ansi(output))


class RichRenderSessionListTests(unittest.TestCase):
    def test_renders_session_list_without_error(self) -> None:
        discovery = SessionDiscovery(
            base_dir=Path("/tmp/transcripts"),
            sessions=(
                DiscoveredSession(
                    summary=SessionSummary(
                        id="sess-a",
                        source="replay",
                        label="First Session",
                        cwd="/repo",
                        mode="default",
                        updated_at=1000.0,
                        message_count=5,
                        compact_boundary_count=2,
                        stream_event_count=1,
                        sidechain_agent_ids=("agent-1",),
                    ),
                    transcript_path=Path("/tmp/transcripts/sess-a.jsonl"),
                ),
            ),
            warnings=(),
        )
        renderable = rich_render_session_list(discovery, width=100)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("RAYGENT SESSIONS", stripped)
        self.assertIn("First Session", stripped)
        self.assertIn("sess-a.jsonl", stripped)

    def test_handles_empty_discovery(self) -> None:
        discovery = SessionDiscovery(
            base_dir=Path("/tmp/missing"),
            sessions=(),
            warnings=(),
        )
        renderable = rich_render_session_list(discovery, width=100)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("(none)", stripped)

    def test_surfaces_scanner_warnings(self) -> None:
        discovery = SessionDiscovery(
            base_dir=Path("/tmp/transcripts"),
            sessions=(),
            warnings=("directory not found",),
        )
        renderable = rich_render_session_list(discovery, width=100)
        output = _capture(renderable)
        stripped = _strip_ansi(output)
        self.assertIn("directory not found", stripped)


if __name__ == "__main__":
    unittest.main()
