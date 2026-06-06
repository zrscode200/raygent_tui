from __future__ import annotations

from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from raygent_tui.adapters.discovery import (
    SessionDiscovery,
    discover_transcript_sessions,
)


class HomeScreen(Screen):
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("o", "open_session", "Open Session"),
    ]

    def __init__(self, base_dir: str) -> None:
        super().__init__()
        self._base_dir = Path(base_dir)
        self._discovery: SessionDiscovery | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Loading sessions...", id="status"),
            DataTable(id="sessions"),
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#sessions", DataTable)
        table.cursor_type = "row"
        table.add_columns(
            "Session",
            "Context",
            "Updated",
            "Msgs",
            "Cmps",
            "Warn",
            "Sidechains",
        )
        self._refresh_sessions()

    def _refresh_sessions(self) -> None:
        self._discovery = discover_transcript_sessions(self._base_dir)
        table = self.query_one("#sessions", DataTable)
        table.clear()
        status = self.query_one("#status", Static)

        if not self._discovery.sessions:
            status.update("No sessions found.")
        else:
            status.update(
                f"{len(self._discovery.sessions)} session(s) "
                f"in {self._base_dir}"
            )

        for item in self._discovery.sessions:
            summary = item.summary
            label = f"{summary.label or '(unlabeled)'} [{summary.id}]"
            context = (
                ", ".join(
                    p
                    for p in (
                        f"mode={summary.mode}" if summary.mode else "",
                        f"cwd={summary.cwd}" if summary.cwd else "",
                    )
                    if p
                )
                or "-"
            )
            table.add_row(
                label,
                context,
                _fmt(summary.updated_at),
                str(summary.message_count),
                str(summary.compact_boundary_count),
                str(summary.warning_count),
                ", ".join(summary.sidechain_agent_ids)
                if summary.sidechain_agent_ids
                else "",
                key=str(item.transcript_path),
            )

        if self._discovery.warnings:
            status.update(
                status.renderable.plain
                + f"  ({len(self._discovery.warnings)} warning(s))"
            )

    def action_refresh(self) -> None:
        self._refresh_sessions()

    def action_open_session(self) -> None:
        table = self.query_one("#sessions", DataTable)
        cursor_row = table.cursor_row
        if cursor_row < 0 or cursor_row >= len(table.ordered_rows):
            return
        row = table.ordered_rows[cursor_row]
        transcript_path = row.key.value if row.key is not None else None
        if transcript_path is None:
            return
        from .review import ReviewScreen

        self.app.push_screen(ReviewScreen(transcript_path))


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"
