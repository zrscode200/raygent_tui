from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from textual.widgets import DataTable

from raygent_tui.tui import RaygentTuiApp
from raygent_tui.views.home import HomeScreen
from raygent_tui.views.review import ReviewScreen


class TuiAppTests(unittest.TestCase):
    def test_app_creates_home_screen_with_sessions(self) -> None:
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
                            "label": "Test Session",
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

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, HomeScreen)
                    table = screen.query_one("#sessions", DataTable)
                    self.assertEqual(table.row_count, 1)

            asyncio.run(_run())

    def test_app_home_screen_shows_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, HomeScreen)
                    table = screen.query_one("#sessions", DataTable)
                    self.assertEqual(table.row_count, 0)

            asyncio.run(_run())


class ReviewScreenTests(unittest.TestCase):
    def test_review_screen_loads_session(self) -> None:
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
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "review me"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    review_screen = ReviewScreen(str(transcript_path))
                    await app.push_screen(review_screen)
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, ReviewScreen)
                    timeline = screen.query_one("#review-timeline", DataTable)
                    self.assertTrue(timeline.row_count > 0)

            asyncio.run(_run())

    def test_app_navigates_from_home_to_review(self) -> None:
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
                            "label": "Nav Test",
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "navigate here"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    self.assertIsInstance(app.screen, HomeScreen)
                    await pilot.press("o")
                    await pilot.pause()
                    self.assertIsInstance(app.screen, ReviewScreen)

            asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
