from __future__ import annotations

import asyncio
from contextlib import suppress

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Input, Static

from raygent_tui.adapters.sdk import SDKAttachedSession
from raygent_tui.live_control import (
    LiveControlSnapshot,
    LiveRunState,
    LiveSDKController,
)
from raygent_tui.live_sdk import LivePermissionController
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
    ) -> None:
        super().__init__()
        self._attached = attached
        self._controller = LiveSDKController(
            attached,
            prompt,
            label=label,
            session_id=session_id,
            permission_controller=permission_controller,
        )
        self._prompt = prompt
        self._run_task: asyncio.Task[None] | None = None
        self._permission_task: asyncio.Task[None] | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Starting Raygent SDK session...", id="sdk-live-status"),
            Static(id="sdk-live-meta"),
            Static(id="sdk-live-inspector"),
            ScrollableContainer(
                DataTable(id="sdk-live-timeline"),
            ),
            Input(
                placeholder="Send follow-up prompt",
                id="sdk-live-input",
                disabled=True,
            ),
            Static(id="sdk-live-footer"),
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#sdk-live-timeline", DataTable)
        table.cursor_type = "row"
        table.add_columns("Time", "Sev", "Kind", "Event")
        self._render_snapshot(self._controller.snapshot(state="ready"))
        self._start_prompt(self._prompt)
        if self._controller.permission_controller is not None:
            self._permission_task = asyncio.create_task(self._pump_permissions())

    async def on_unmount(self) -> None:
        if self._run_task is not None and not self._run_task.done():
            self._run_task.cancel()
            self._controller.abort_attached()
            with suppress(asyncio.CancelledError):
                await self._run_task
        self._controller.close_permission_controller()
        if self._permission_task is not None and not self._permission_task.done():
            self._permission_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._permission_task
        await self._close_attached(update_status=False)

    def action_abort(self) -> None:
        if self._run_task is None or self._run_task.done():
            self._update_status("No active Raygent SDK turn to abort.")
            return
        self._controller.request_abort()
        self._update_status("Abort requested - waiting for Raygent to stop.")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "sdk-live-input":
            return
        prompt = event.value.strip()
        if not prompt:
            self._update_status("Enter a follow-up prompt before submitting.")
            return
        if not self._controller.accepting_prompts:
            self._update_status("Raygent SDK session is closed.")
            return
        if self._run_task is not None and not self._run_task.done():
            self._update_status("Raygent SDK turn is still running.")
            return
        event.input.value = ""
        self._start_prompt(prompt)

    def _start_prompt(self, prompt: str) -> None:
        turn_number = self._controller.begin_turn(prompt)
        self._set_input_enabled(False)
        self._run_task = asyncio.create_task(self._run_prompt(prompt, turn_number))

    async def _run_prompt(self, prompt: str, turn_number: int) -> None:
        try:
            self._update_status(self._controller.running_status(turn_number))
            snapshot = await self._controller.run_turn(
                prompt,
                on_recorded=self._record_message,
            )
            if self._controller.turn_aborted:
                close_error = await self._controller.close_after_abort()
                if close_error is None:
                    snapshot = self._controller.snapshot(state="aborted_closed")
                else:
                    snapshot = self._controller.snapshot(state="aborted")
            self._render_snapshot(snapshot)
            if self._controller.turn_aborted and close_error is not None:
                self._update_status(close_error)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - exercised through UI tests indirectly
            state: LiveRunState = "failed"
            close_error = None
            self._controller.capture_active_events_as_completed()
            if self._controller.turn_aborted:
                close_error = await self._controller.close_after_abort()
                if close_error is None:
                    state = "aborted_closed"
                else:
                    state = "aborted"
            self._render_combined_session(state=state)
            if close_error is not None:
                self._update_status(close_error)
            elif state != "aborted_closed":
                self._update_status(f"Raygent SDK session failed: {exc}")
        finally:
            if asyncio.current_task() is self._run_task:
                self._run_task = None
            self._set_input_enabled(self._controller.accepting_prompts)

    def _record_message(self, message: object) -> None:
        self._render_combined_session(state="running")

    async def _pump_permissions(self) -> None:
        while True:
            ask = await self._controller.next_permission_ask()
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
            self._controller.resolve_permission_ask(ask, decision)
            await asyncio.sleep(0)
            self._render_permission_flow(state="running")

    def _render_events(self, *, state: LiveRunState) -> None:
        self._render_combined_session(state=state)

    def _render_permission_flow(self, *, state: LiveRunState) -> None:
        self._render_combined_session(state=state)

    def _render_combined_session(self, *, state: LiveRunState) -> None:
        self._render_snapshot(self._controller.snapshot(state=state))

    def _render_snapshot(self, snapshot: LiveControlSnapshot) -> None:
        self._update_meta(snapshot)
        self._update_inspector(snapshot)
        table = self.query_one("#sdk-live-timeline", DataTable)
        table.clear(columns=False)

        for event in snapshot.session.timeline:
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

        self.query_one("#sdk-live-footer", Static).update(snapshot.footer)
        self._update_status(snapshot.status)

    def _update_meta(self, snapshot: LiveControlSnapshot) -> None:
        self.query_one("#sdk-live-meta", Static).update("\n".join(snapshot.meta_lines))

    def _update_inspector(self, snapshot: LiveControlSnapshot) -> None:
        self.query_one("#sdk-live-inspector", Static).update(snapshot.inspector)

    def _update_status(self, message: str) -> None:
        self.query_one("#sdk-live-status", Static).update(message)

    def _set_input_enabled(self, enabled: bool) -> None:
        with suppress(Exception):
            self.query_one("#sdk-live-input", Input).disabled = not enabled

    async def _close_after_abort(self) -> None:
        await self._controller.close_after_abort()

    async def _close_attached(self, *, update_status: bool = True) -> None:
        error = await self._controller.close_attached()
        if error is not None and update_status:
            self._update_status(error)


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"
