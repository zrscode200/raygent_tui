from __future__ import annotations

import sys

from textual.app import App

from .views.home import HomeScreen


class RaygentTuiApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Operator Workspace"

    def __init__(self, base_dir: str) -> None:
        super().__init__()
        self._base_dir = base_dir

    def on_mount(self) -> None:
        self.push_screen(HomeScreen(self._base_dir))


def run_tui(base_dir: str) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = RaygentTuiApp(base_dir)
    app.run()
    return 0
