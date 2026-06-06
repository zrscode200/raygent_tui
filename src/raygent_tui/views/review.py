from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.domain import OperatorSession


class ReviewScreen(Screen):
    BINDINGS = [
        Binding("escape", "pop_screen", "Back"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, transcript_path: str, session_id: str | None = None) -> None:
        super().__init__()
        self._transcript_path = transcript_path
        self._requested_session_id = session_id

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Loading session...", id="review-status"),
            ScrollableContainer(
                Static(id="review-meta"),
                DataTable(id="review-timeline"),
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        try:
            adapter = ReplayAdapter.from_path(self._transcript_path)
        except OSError as exc:
            self.query_one("#review-status", Static).update(
                f"Error reading transcript: {exc}"
            )
            return

        summaries = adapter.list_sessions()
        if self._requested_session_id:
            session_id = (
                self._requested_session_id
                if self._requested_session_id in {s.id for s in summaries}
                else None
            )
        elif len(summaries) == 1:
            session_id = summaries[0].id
        else:
            session_id = None

        if session_id is None:
            available = ", ".join(s.id for s in summaries)
            self.query_one("#review-status", Static).update(
                f"Could not resolve session. Available: {available}"
            )
            return

        session = adapter.get_session(session_id)
        self._render_session(session)

    def _render_session(self, session: OperatorSession) -> None:
        summary = session.summary
        meta_lines = [
            f"Session: {summary.label or '(unlabeled)'} [{summary.id}]",
            f"Source: {summary.source}",
        ]
        if summary.cwd:
            meta_lines.append(f"Cwd: {summary.cwd}")
        if summary.mode:
            meta_lines.append(f"Mode: {summary.mode}")
        meta_lines.append(f"Started: {_fmt(summary.started_at)}")
        meta_lines.append(f"Updated: {_fmt(summary.updated_at)}")
        meta_lines.append(
            f"Messages: {summary.message_count}  "
            f"Compactions: {summary.compact_boundary_count}  "
            f"Stream events: {summary.stream_event_count}  "
            f"Warnings: {summary.warning_count}"
        )
        if summary.sidechain_agent_ids:
            meta_lines.append(
                f"Sidechains: {', '.join(summary.sidechain_agent_ids)}"
            )

        self.query_one("#review-status", Static).update(
            f"Session: {summary.label or summary.id}"
        )
        self.query_one("#review-meta", Static).update("\n".join(meta_lines))

        table = self.query_one("#review-timeline", DataTable)
        table.cursor_type = "row"
        table.add_columns("Time", "Sev", "Kind", "Event")
        if not session.timeline:
            table.add_row("-", "", "", "(no events)")
        for event in session.timeline:
            stamp = _fmt(event.created_at) if event.created_at else ""
            agent = f" @{event.agent_id}" if event.agent_id else ""
            detail = f" - {event.detail}" if event.detail else ""
            table.add_row(
                stamp,
                event.severity.upper(),
                event.kind,
                event.title + agent + detail,
            )

        status = self.query_one("#review-status", Static)
        if session.warnings:
            status.update(
                status.renderable.plain
                + f"  ({len(session.warnings)} warning(s))"
            )


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"
