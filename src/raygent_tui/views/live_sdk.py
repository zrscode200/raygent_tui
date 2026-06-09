from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from raygent_tui.adapters.live import LiveEventAdapter
from raygent_tui.adapters.sdk import SDKAttachedSession
from raygent_tui.live_sdk import LivePermissionController
from raygent_tui.domain import OperatorSession
from raygent_tui.views.decisions import PermissionDecisionDialog


class LiveSDKScreen(Screen):
    BINDINGS = [
        Binding("a", "abort", "Abort"),
        Binding("escape", "pop_screen", "Back"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        attached: SDKAttachedSession,
        prompt: str,
        *,
        label: str | None = None,
        session_id: str | None = None,
        permission_controller: LivePermissionController | None = None,
        close_on_complete: bool = True,
    ) -> None:
        super().__init__()
        self._attached = attached
        self._prompt = prompt
        self._label = label or "Raygent SDK Live"
        self._session_id = session_id or attached.session_id or "live-sdk"
        self._close_on_complete = close_on_complete
        self._permission_controller = permission_controller
        self._events: list[object] = []
        self._run_task: asyncio.Task[None] | None = None
        self._permission_task: asyncio.Task[None] | None = None
        self._aborted = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Starting Raygent SDK session...", id="sdk-live-status"),
            Static(id="sdk-live-meta"),
            ScrollableContainer(
                DataTable(id="sdk-live-timeline"),
            ),
            Static(id="sdk-live-footer"),
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#sdk-live-timeline", DataTable)
        table.cursor_type = "row"
        table.add_columns("Time", "Sev", "Kind", "Event")
        self._update_meta(None)
        self._run_task = asyncio.create_task(self._run_prompt())
        if self._permission_controller is not None:
            self._permission_task = asyncio.create_task(self._pump_permissions())

    def on_unmount(self) -> None:
        if self._run_task is not None and not self._run_task.done():
            self._run_task.cancel()
            self._abort_attached()
        if self._permission_task is not None and not self._permission_task.done():
            self._permission_task.cancel()
        if self._permission_controller is not None:
            self._permission_controller.close()

    def action_abort(self) -> None:
        self._aborted = True
        self._abort_attached()
        self._update_status("Abort requested - waiting for Raygent to stop.")

    async def _run_prompt(self) -> None:
        callbacks = SimpleNamespace(
            on_message=self._record_message,
            on_result=None,
            on_kernel_event=None,
        )
        try:
            self._update_status("Running Raygent SDK session - press A to abort.")
            adapter = await self._attached.run_prompt(
                self._prompt,
                callbacks=callbacks,
                session_id=self._session_id,
                label=self._label,
            )
            session = adapter.get_session(self._session_id)
            self._render_session(session, state="aborted" if self._aborted else "complete")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - exercised through UI tests indirectly
            self._update_status(f"Raygent SDK session failed: {exc}")
        finally:
            if self._close_on_complete:
                await self._close_attached()
            if self._permission_controller is not None:
                self._permission_controller.close()

    def _record_message(self, message: object) -> None:
        self._events.append(message)
        self._render_events(state="running")

    async def _pump_permissions(self) -> None:
        if self._permission_controller is None:
            return
        while True:
            ask = await self._permission_controller.next_ask()
            if ask is None:
                return
            self._render_permission_flow(state="running")
            loop = asyncio.get_running_loop()
            decision_future: asyncio.Future[object | None] = loop.create_future()

            def _resolve(decision: object | None) -> None:
                if not decision_future.done():
                    decision_future.set_result(decision)

            await self.app.push_screen(
                PermissionDecisionDialog(ask.summary),
                callback=_resolve,
            )
            decision = await decision_future
            self._permission_controller.resolve(ask, decision)
            await asyncio.sleep(0)
            self._render_permission_flow(state="running")

    def _render_events(self, *, state: str) -> None:
        adapter = LiveEventAdapter(
            self._events,
            session_id=self._session_id,
            label=self._label,
        )
        self._render_session(adapter.get_session(self._session_id), state=state)

    def _render_permission_flow(self, *, state: str) -> None:
        adapter = LiveEventAdapter(
            self._events,
            session_id=self._session_id,
            label=self._label,
        )
        self._render_session(adapter.get_session(self._session_id), state=state)

    def _render_session(self, session: OperatorSession, *, state: str) -> None:
        session = self._with_permission_session(session)
        self._update_meta(session)
        table = self.query_one("#sdk-live-timeline", DataTable)
        table.clear(columns=False)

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

        if table.row_count > 0:
            table.move_cursor(row=table.row_count - 1)

        footer_parts: list[str] = []
        if session.tasks:
            footer_parts.append(
                f"Tasks: {', '.join(f'{task.id}={task.state}' for task in session.tasks)}"
            )
        if session.decisions:
            footer_parts.append(
                "Decisions: "
                + ", ".join(
                    f"{decision.id}={decision.state}" for decision in session.decisions
                )
            )
        self.query_one("#sdk-live-footer", Static).update(
            "  |  ".join(footer_parts) if footer_parts else ""
        )

        event_count = len(session.timeline)
        if state == "running":
            self._update_status(f"{self._label} running - {event_count} events")
        elif state == "aborted":
            self._update_status(f"{self._label} aborted - {event_count} events")
        else:
            self._update_status(f"{self._label} complete - {event_count} events")

    def _update_meta(self, session: OperatorSession | None) -> None:
        summary = session.summary if session is not None else None
        meta_lines = [
            f"Session: {self._session_id}",
            f"Prompt: {_shorten(self._prompt, 120)}",
            f"Output: {_display(getattr(self._attached, 'output_dir', None))}",
            f"Transcript: {_display(getattr(self._attached, 'transcript_path', None))}",
        ]
        if summary is not None:
            meta_lines.append(
                f"Messages: {summary.message_count}  "
                f"Compactions: {summary.compact_boundary_count}  "
                f"Stream events: {summary.stream_event_count}"
            )
            if summary.started_at is not None:
                meta_lines.append(f"Started: {_fmt(summary.started_at)}")
        closed = getattr(self._attached, "is_closed", None)
        if closed is not None:
            meta_lines.append(f"Closed: {closed}")
        self.query_one("#sdk-live-meta", Static).update("\n".join(meta_lines))

    def _update_status(self, message: str) -> None:
        self.query_one("#sdk-live-status", Static).update(message)

    def _abort_attached(self) -> None:
        abort = getattr(self._attached, "abort", None)
        if callable(abort):
            abort()

    async def _close_attached(self) -> None:
        close = getattr(self._attached, "close", None)
        if not callable(close):
            return
        try:
            result = close(drain_memory_extractions_timeout_s=0.1)
            if hasattr(result, "__await__"):
                await result
        except Exception as exc:
            self._update_status(f"Raygent SDK session close failed: {exc}")

    def _with_permission_session(self, session: OperatorSession) -> OperatorSession:
        flow = getattr(self._attached, "permission_flow", None)
        if flow is None:
            return session
        try:
            permission_session = flow.get_session(self._session_id)
        except Exception:
            return session
        timeline = tuple(
            sorted(
                (*session.timeline, *permission_session.timeline),
                key=_event_sort_key,
            )
        )
        decisions = {
            decision.id: decision
            for decision in (*session.decisions, *permission_session.decisions)
        }
        summary = replace(
            session.summary,
            warning_count=(
                session.summary.warning_count
                + permission_session.summary.warning_count
            ),
        )
        return replace(
            session,
            summary=summary,
            timeline=timeline,
            decisions=tuple(decisions.values()),
        )


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"


def _display(value: object) -> str:
    return str(value) if value not in (None, "") else "-"


def _shorten(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)] + "..."


def _event_sort_key(event: object) -> tuple[int, float, str]:
    created_at = getattr(event, "created_at", None)
    return (
        1 if created_at is None else 0,
        float(created_at or 0),
        str(getattr(event, "id", "")),
    )
