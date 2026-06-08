from __future__ import annotations

import sys

from textual.app import App

from .views.home import HomeScreen
from .views.live import LiveScreen


class RaygentTuiApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Operator Workspace"

    def __init__(self, base_dir: str) -> None:
        super().__init__()
        self._base_dir = base_dir

    def on_mount(self) -> None:
        self.push_screen(HomeScreen(self._base_dir))


class LiveDemoApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Live Mission Control"

    def __init__(self) -> None:
        super().__init__()

    def on_mount(self) -> None:
        events = _fake_live_events()
        self.push_screen(LiveScreen(events, label="Live Demo"))


def run_tui(base_dir: str) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = RaygentTuiApp(base_dir)
    app.run()
    return 0


def run_live() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = LiveDemoApp()
    app.run()
    return 0


def _fake_live_events() -> list[object]:
    return [
        {
            "type": "system",
            "subtype": "init",
            "session_id": "live",
            "model": "claude-opus-4-7",
            "permission_mode": "default",
            "tools": ["Read", "Write", "Bash"],
            "created_at": 1.0,
        },
        {
            "type": "assistant",
            "session_id": "live",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "I will inspect the codebase."},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "id": "tu-read-1",
                        "input": {"path": "src/main.py"},
                    },
                ],
            },
            "created_at": 2.0,
        },
        {
            "type": "tool_progress",
            "session_id": "live",
            "tool_use_id": "tu-read-1",
            "tool_name": "Read",
            "message": "reading src/main.py",
            "data": {"path": "src/main.py"},
            "created_at": 3.0,
        },
        {
            "type": "assistant",
            "session_id": "live",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "I see the issue. Let me fix it."},
                    {
                        "type": "tool_use",
                        "name": "Write",
                        "id": "tu-write-1",
                        "input": {"path": "src/main.py", "content": "fixed"},
                    },
                ],
            },
            "created_at": 4.0,
        },
        {
            "type": "system",
            "subtype": "compact_boundary",
            "session_id": "live",
            "kind": "autocompact",
            "summary": "Context window approaching limit; summarizing earlier turns.",
            "created_at": 5.0,
        },
        {
            "type": "task_notifications",
            "session_id": "live",
            "message": {
                "role": "user",
                "content": (
                    "[background task signals]\n"
                    "task=task_compiler kind=completed\n"
                    "compilation passed"
                ),
            },
            "created_at": 6.0,
        },
        {
            "type": "system",
            "subtype": "permission_denial",
            "session_id": "live",
            "tool_use_id": "tu-write-1",
            "tool_name": "Write",
            "tool_input": {"path": "src/main.py"},
            "reason": "operator denied write to src/main.py",
            "created_at": 7.0,
        },
        {
            "type": "result",
            "subtype": "success",
            "session_id": "live",
            "is_error": False,
            "num_turns": 4,
            "result": "Task completed with 1 permission denial.",
            "usage": {
                "input_tokens": 2500,
                "output_tokens": 800,
                "cost_usd": 0.05,
            },
            "permission_denials": [
                {
                    "tool_use_id": "tu-write-1",
                    "tool_name": "Write",
                    "tool_input": {"path": "src/main.py"},
                    "reason": "operator denied write to src/main.py",
                }
            ],
            "created_at": 8.0,
        },
    ]
