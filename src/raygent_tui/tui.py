from __future__ import annotations

import curses
import sys
import time

from .render import render_snapshot
from .runtime import RuntimeClient


def run_tui(client: RuntimeClient, *, width: int | None = None, refresh_s: float = 1.0) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(render_snapshot(client.snapshot(), width=width or 100))
        return 0

    def _loop(screen: curses.window) -> int:
        curses.curs_set(0)
        screen.nodelay(True)
        while True:
            screen.erase()
            max_y, max_x = screen.getmaxyx()
            rendered = render_snapshot(client.snapshot(), width=width or max_x)
            for row, text in enumerate(rendered.splitlines()[: max_y - 1]):
                screen.addnstr(row, 0, text, max_x - 1)
            footer = "q quit | r refresh"
            screen.addnstr(max_y - 1, 0, footer, max_x - 1, curses.A_REVERSE)
            screen.refresh()
            started = time.monotonic()
            while time.monotonic() - started < refresh_s:
                key = screen.getch()
                if key in (ord("q"), ord("Q")):
                    return 0
                if key in (ord("r"), ord("R")):
                    break
                time.sleep(0.05)
        return 0

    return curses.wrapper(_loop)

