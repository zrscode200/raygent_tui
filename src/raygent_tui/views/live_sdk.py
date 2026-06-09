from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import replace
from types import SimpleNamespace

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Input, Static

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
    ) -> None:
        super().__init__()
        self._attached = attached
        self._prompt = prompt
        self._label = label or "Raygent SDK Live"
        self._session_id = session_id or attached.session_id or "live-sdk"
        self._permission_controller = permission_controller
        self._completed_sessions: list[OperatorSession] = []
        self._active_events: list[object] = []
        self._run_task: asyncio.Task[None] | None = None
        self._permission_task: asyncio.Task[None] | None = None
        self._turn_aborted = False
        self._active_prompt = prompt
        self._turn_count = 0
        self._attached_closed = False
        self._accepting_prompts = True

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
        self._update_meta(None)
        self._update_inspector(None)
        self._start_prompt(self._prompt)
        if self._permission_controller is not None:
            self._permission_task = asyncio.create_task(self._pump_permissions())

    async def on_unmount(self) -> None:
        if self._run_task is not None and not self._run_task.done():
            self._run_task.cancel()
            self._abort_attached()
            with suppress(asyncio.CancelledError):
                await self._run_task
        if self._permission_controller is not None:
            self._permission_controller.close()
        if self._permission_task is not None and not self._permission_task.done():
            self._permission_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._permission_task
        await self._close_attached(update_status=False)

    def action_abort(self) -> None:
        if self._run_task is None or self._run_task.done():
            self._update_status("No active Raygent SDK turn to abort.")
            return
        self._turn_aborted = True
        self._abort_attached()
        self._update_status("Abort requested - waiting for Raygent to stop.")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "sdk-live-input":
            return
        prompt = event.value.strip()
        if not prompt:
            self._update_status("Enter a follow-up prompt before submitting.")
            return
        if not self._accepting_prompts:
            self._update_status("Raygent SDK session is closed.")
            return
        if self._run_task is not None and not self._run_task.done():
            self._update_status("Raygent SDK turn is still running.")
            return
        event.input.value = ""
        self._start_prompt(prompt)

    def _start_prompt(self, prompt: str) -> None:
        self._active_prompt = prompt
        self._turn_aborted = False
        self._turn_count += 1
        self._active_events.clear()
        self._set_input_enabled(False)
        self._run_task = asyncio.create_task(self._run_prompt(prompt, self._turn_count))

    async def _run_prompt(self, prompt: str, turn_number: int) -> None:
        callbacks = SimpleNamespace(
            on_message=self._record_message,
            on_result=None,
            on_kernel_event=None,
        )
        try:
            self._update_status(
                f"Running Raygent SDK turn {turn_number} - press A to abort."
            )
            adapter = await self._attached.run_prompt(
                prompt,
                callbacks=callbacks,
                session_id=self._session_id,
                label=self._label,
            )
            session = adapter.get_session(self._session_id)
            self._completed_sessions.append(session)
            self._active_events.clear()
            if self._turn_aborted:
                await self._close_after_abort()
            self._render_combined_session(
                state="aborted_closed" if self._turn_aborted else "ready"
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - exercised through UI tests indirectly
            state = "failed"
            if self._active_events:
                self._completed_sessions.append(
                    self._session_from_events(self._active_events)
                )
                self._active_events.clear()
            if self._turn_aborted:
                await self._close_after_abort()
                state = "aborted_closed"
            self._render_combined_session(state=state)
            if state != "aborted_closed":
                self._update_status(f"Raygent SDK session failed: {exc}")
        finally:
            if asyncio.current_task() is self._run_task:
                self._run_task = None
            self._set_input_enabled(self._accepting_prompts)

    def _record_message(self, message: object) -> None:
        self._active_events.append(message)
        self._render_combined_session(state="running")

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
        self._render_combined_session(state=state)

    def _render_permission_flow(self, *, state: str) -> None:
        self._render_combined_session(state=state)

    def _render_combined_session(self, *, state: str) -> None:
        active_session = self._session_from_events(self._active_events)
        self._render_session(
            self._combine_sessions((*self._completed_sessions, active_session)),
            state=state,
        )

    def _session_from_events(self, events: list[object]) -> OperatorSession:
        adapter = LiveEventAdapter(
            events,
            session_id=self._session_id,
            label=self._label,
        )
        return adapter.get_session(self._session_id)

    def _combine_sessions(self, sessions: tuple[OperatorSession, ...]) -> OperatorSession:
        if not sessions:
            return self._session_from_events([])
        timeline = tuple(event for session in sessions for event in session.timeline)
        task_by_id = {
            task.id: task for session in sessions for task in session.tasks
        }
        decision_by_id = {
            decision.id: decision
            for session in sessions
            for decision in session.decisions
        }
        warnings = tuple(
            warning for session in sessions for warning in session.warnings
        )
        started_values = tuple(
            session.summary.started_at
            for session in sessions
            if session.summary.started_at is not None
        )
        updated_values = tuple(
            session.summary.updated_at
            for session in sessions
            if session.summary.updated_at is not None
        )
        sidechains = tuple(
            sorted(
                {
                    agent_id
                    for session in sessions
                    for agent_id in session.summary.sidechain_agent_ids
                }
            )
        )
        summary = replace(
            sessions[-1].summary,
            id=self._session_id,
            label=self._label,
            started_at=min(started_values) if started_values else None,
            updated_at=max(updated_values) if updated_values else None,
            message_count=sum(session.summary.message_count for session in sessions),
            compact_boundary_count=sum(
                session.summary.compact_boundary_count for session in sessions
            ),
            stream_event_count=sum(
                session.summary.stream_event_count for session in sessions
            ),
            content_replacement_count=sum(
                session.summary.content_replacement_count for session in sessions
            ),
            tombstone_count=sum(
                session.summary.tombstone_count for session in sessions
            ),
            sidechain_agent_ids=sidechains,
            warning_count=len(warnings),
        )
        return OperatorSession(
            summary=summary,
            timeline=timeline,
            tasks=tuple(task_by_id.values()),
            decisions=tuple(decision_by_id.values()),
            warnings=warnings,
        )

    def _render_session(self, session: OperatorSession, *, state: str) -> None:
        session = self._with_permission_session(session)
        self._update_meta(session)
        self._update_inspector(session)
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
            self._update_status(
                f"{self._label} aborted - {event_count} events; submit a follow-up or quit"
            )
        elif state == "aborted_closed":
            self._update_status(
                f"{self._label} aborted and closed - {event_count} events; start a new live-sdk session to continue"
            )
        elif state == "ready":
            self._update_status(
                f"{self._label} ready - {event_count} events; submit a follow-up or quit"
            )
        elif state == "failed":
            self._update_status(
                f"{self._label} failed - {event_count} events; submit a follow-up or quit"
            )
        else:
            self._update_status(f"{self._label} complete - {event_count} events")

    def _update_meta(self, session: OperatorSession | None) -> None:
        summary = session.summary if session is not None else None
        meta_lines = [
            f"Session: {self._session_id}",
            f"Turn: {self._turn_count}",
            f"Prompt: {_shorten(self._active_prompt, 120)}",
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

    def _update_inspector(self, session: OperatorSession | None) -> None:
        task_count = len(session.tasks) if session is not None else 0
        decision_count = len(session.decisions) if session is not None else 0
        rows = (
            ("Session", self._session_id),
            ("Factory", _runtime_value(self._attached, "factory_mode")),
            ("Config", _metadata_value(self._attached, "config_style")),
            ("Provider", _metadata_value(self._attached, "provider_profile")),
            ("Provider import", _metadata_value(self._attached, "provider_import")),
            (
                "Model",
                _runtime_value(self._attached, "model")
                or _metadata_value(self._attached, "model"),
            ),
            ("Cwd", _runtime_value(self._attached, "cwd")),
            ("Output", getattr(self._attached, "output_dir", None)),
            ("Transcript", getattr(self._attached, "transcript_path", None)),
            ("Closed", getattr(self._attached, "is_closed", None)),
            ("Tools", _runtime_value(self._attached, "tool_profile")),
            ("Context", _runtime_value(self._attached, "context_profile")),
            ("Permissions", _metadata_value(self._attached, "permissions")),
            ("Persistence", _metadata_value(self._attached, "persistence")),
            ("Memory", _metadata_value(self._attached, "memory")),
            ("Coordinator", _metadata_value(self._attached, "coordinator")),
            ("Observability", _metadata_value(self._attached, "observability")),
            ("Tasks", task_count),
            ("Decisions", decision_count),
        )
        rendered = "  |  ".join(f"{label}: {_display(value)}" for label, value in rows)
        self.query_one("#sdk-live-inspector", Static).update(rendered)

    def _update_status(self, message: str) -> None:
        self.query_one("#sdk-live-status", Static).update(message)

    def _abort_attached(self) -> None:
        abort = getattr(self._attached, "abort", None)
        if callable(abort):
            abort()

    def _set_input_enabled(self, enabled: bool) -> None:
        with suppress(Exception):
            self.query_one("#sdk-live-input", Input).disabled = not enabled

    async def _close_after_abort(self) -> None:
        self._accepting_prompts = False
        if self._permission_controller is not None:
            self._permission_controller.close()
        await self._close_attached(update_status=False)

    async def _close_attached(self, *, update_status: bool = True) -> None:
        if self._attached_closed:
            return
        close = getattr(self._attached, "close", None)
        if not callable(close):
            return
        try:
            result = close(drain_memory_extractions_timeout_s=0.1)
            if hasattr(result, "__await__"):
                await result
            self._attached_closed = True
        except Exception as exc:
            if update_status:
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


def _runtime_value(value: object, name: str) -> object | None:
    with suppress(Exception):
        return getattr(value, name, None)
    return None


def _metadata_value(value: object, name: str) -> object | None:
    accessor = getattr(value, "runtime_metadata_value", None)
    if callable(accessor):
        with suppress(Exception):
            return accessor(name)
    metadata = getattr(value, "runtime_metadata", None)
    if isinstance(metadata, Mapping):
        return metadata.get(name)
    return None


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
