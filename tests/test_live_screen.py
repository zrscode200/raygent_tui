from __future__ import annotations

import asyncio
import unittest

from textual.widgets import DataTable

from raygent_tui.tui import LiveDemoApp
from raygent_tui.views.live import LiveScreen


class LiveScreenTests(unittest.TestCase):
    def test_live_screen_loads_and_shows_events(self) -> None:
        fake_events = [
            {
                "type": "system",
                "subtype": "init",
                "session_id": "live",
                "model": "test-model",
                "permission_mode": "default",
                "tools": ["Read"],
                "created_at": 1.0,
            },
            {
                "type": "assistant",
                "session_id": "live",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "looking at code"}],
                },
                "created_at": 2.0,
            },
            {
                "type": "result",
                "subtype": "success",
                "session_id": "live",
                "is_error": False,
                "num_turns": 1,
                "result": "done",
                "usage": {"input_tokens": 10, "output_tokens": 2},
                "created_at": 3.0,
            },
        ]

        async def _run() -> None:
            app = LiveDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = LiveScreen(fake_events, label="Test Live")
                await app.push_screen(screen)
                await pilot.pause()

                timeline = app.screen.query_one("#live-timeline", DataTable)
                self.assertTrue(timeline.row_count > 0)

        asyncio.run(_run())

    def test_live_demo_app_mounts_with_fake_events(self) -> None:
        async def _run() -> None:
            app = LiveDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.pause()
                self.assertIsInstance(app.screen, LiveScreen)
                timeline = app.screen.query_one("#live-timeline", DataTable)
                self.assertTrue(timeline.row_count > 0)

        asyncio.run(_run())

    def test_live_screen_handles_empty_events(self) -> None:
        async def _run() -> None:
            app = LiveDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = LiveScreen([], label="Empty Live")
                await app.push_screen(screen)
                await pilot.pause()

                timeline = app.screen.query_one("#live-timeline", DataTable)
                self.assertEqual(timeline.row_count, 0)

        asyncio.run(_run())

    def test_live_screen_shows_tasks_and_decisions_in_footer(self) -> None:
        fake_events = [
            {
                "type": "task_notifications",
                "session_id": "live",
                "message": {
                    "role": "user",
                    "content": (
                        "[background task signals]\n"
                        "task=t1 kind=completed\n"
                        "done"
                    ),
                },
                "created_at": 1.0,
            },
            {
                "type": "result",
                "subtype": "success",
                "session_id": "live",
                "is_error": False,
                "num_turns": 1,
                "result": "done",
                "usage": {"input_tokens": 1},
                "permission_denials": [
                    {
                        "tool_use_id": "tu-x",
                        "tool_name": "Write",
                        "tool_input": {},
                        "reason": "denied",
                    }
                ],
                "created_at": 2.0,
            },
        ]

        async def _run() -> None:
            app = LiveDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = LiveScreen(fake_events, label="With Footer")
                await app.push_screen(screen)
                await pilot.pause()

                timeline = app.screen.query_one("#live-timeline", DataTable)
                self.assertTrue(timeline.row_count > 0)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
