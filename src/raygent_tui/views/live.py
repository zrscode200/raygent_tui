from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from raygent_tui.adapters.live import LiveEventAdapter
from raygent_tui.domain import OperatorSession


class LiveScreen(Screen):
    BINDINGS = [
        Binding("escape", "pop_screen", "Back"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        events: list[object],
        *,
        label: str | None = None,
        session_id: str = "live",
    ) -> None:
        super().__init__()
        self._raw_events = events
        self._label = label
        self._session_id = session_id
        self._adapter: LiveEventAdapter | None = None
        self._session: OperatorSession | None = None
        self._revealed: int = 0
        self._timer: object | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Initializing live session...", id="live-status"),
            Static(id="live-meta"),
            ScrollableContainer(
                DataTable(id="live-timeline"),
            ),
            Static(id="live-footer"),
        )
        yield Footer()

    def on_mount(self) -> None:
        self._adapter = LiveEventAdapter(
            self._raw_events,
            session_id=self._session_id,
            label=self._label,
        )
        self._session = self._adapter.get_session(self._session_id)

        summary = self._session.summary
        meta_lines = [
            f"Session: {summary.label or '(unlabeled)'} [{summary.id}]",
            f"Source: {summary.source}",
        ]
        if summary.started_at is not None:
            meta_lines.append(f"Started: {_fmt(summary.started_at)}")
        meta_lines.append(
            f"Messages: {summary.message_count}  "
            f"Compactions: {summary.compact_boundary_count}  "
            f"Stream events: {summary.stream_event_count}"
        )
        self.query_one("#live-meta", Static).update("\n".join(meta_lines))

        table = self.query_one("#live-timeline", DataTable)
        table.cursor_type = "row"
        table.add_columns("Time", "Sev", "Kind", "Event")

        self._revealed = 0
        self._reveal_next_batch()
        self._timer = self.set_interval(0.25, self._reveal_next_batch)

    def _reveal_next_batch(self) -> None:
        if self._session is None:
            return
        table = self.query_one("#live-timeline", DataTable)
        timeline = self._session.timeline

        batch_size = max(1, len(timeline) // 20) if timeline else 1
        next_revealed = min(self._revealed + batch_size, len(timeline))

        for event in timeline[self._revealed : next_revealed]:
            stamp = _fmt(event.created_at) if event.created_at else ""
            agent = f" @{event.agent_id}" if event.agent_id else ""
            detail = f" - {event.detail}" if event.detail else ""
            table.add_row(
                stamp,
                event.severity.upper(),
                event.kind,
                event.title + agent + detail,
            )

        self._revealed = next_revealed

        status = self.query_one("#live-status", Static)
        total = len(timeline)
        label = f"{self._label or 'Live'}"

        if self._revealed >= total:
            if self._timer is not None:
                self._timer.stop()
            status.update(f"{label} — {total} events")
            decisions = self._session.decisions
            tasks = self._session.tasks
            footer = self.query_one("#live-footer", Static)
            footer_parts: list[str] = []
            if tasks:
                footer_parts.append(
                    f"Tasks: {', '.join(f'{t.id}={t.state}' for t in tasks)}"
                )
            if decisions:
                footer_parts.append(
                    f"Decisions: {', '.join(f'{d.id}={d.state}' for d in decisions)}"
                )
            footer.update("  |  ".join(footer_parts) if footer_parts else "")
        else:
            status.update(f"{label} — {self._revealed}/{total} events")

        table.move_cursor(row=table.row_count - 1)


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"
