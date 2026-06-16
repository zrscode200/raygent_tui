from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Literal

from raygent_tui.adapters.live import LiveEventAdapter
from raygent_tui.adapters.sdk import (
    RuntimeHandleSnapshot,
    RuntimeIdentitySnapshotSummary,
    SDKAttachedSession,
    SDKSessionAdapter,
)
from raygent_tui.domain import OperatorSession
from raygent_tui.live_sdk import LivePermissionAsk, LivePermissionController


LiveRunState = Literal[
    "running",
    "aborted",
    "aborted_closed",
    "ready",
    "failed",
    "complete",
]


@dataclass(frozen=True)
class LiveControlSnapshot:
    session_id: str
    label: str
    turn_count: int
    active_prompt: str
    submitted_prompts: tuple[str, ...]
    state: LiveRunState
    accepting_prompts: bool
    attached_closed: bool
    session: OperatorSession
    event_count: int
    status: str
    meta_lines: tuple[str, ...]
    inspector: str
    footer: str
    runtime_snapshot: RuntimeHandleSnapshot | None = None
    runtime_identity_snapshot: RuntimeIdentitySnapshotSummary | None = None


class LiveSDKController:
    """Reusable live Raygent SDK state and lifecycle controller.

    Raygent remains the runtime owner. This controller only manages the TUI-side
    prompt lifecycle, read-model snapshots, permission bridge hooks, and narrow
    abort/close delegation points needed by the renewed product surface.
    """

    def __init__(
        self,
        attached: SDKAttachedSession,
        prompt: str,
        *,
        label: str | None = None,
        session_id: str | None = None,
        permission_controller: LivePermissionController | None = None,
    ) -> None:
        self._attached = attached
        self._label = label or "Raygent SDK Live"
        self._session_id = session_id or attached.session_id or "live-sdk"
        self._permission_controller = permission_controller
        self._completed_sessions: list[OperatorSession] = []
        self._active_events: list[object] = []
        self._turn_aborted = False
        self._active_prompt = prompt
        self._submitted_prompts: list[str] = []
        self._turn_count = 0
        self._attached_closed = False
        self._accepting_prompts = True
        self._kernel_events: list[object] = []
        self._kernel_event_callback_handle: object | None = None
        self._register_kernel_event_callback()

    @property
    def attached(self) -> SDKAttachedSession:
        return self._attached

    @property
    def goal_runtime(self) -> object | None:
        return getattr(self._attached, "goal_runtime", None)

    @property
    def has_goal_runtime(self) -> bool:
        return self.goal_runtime is not None or bool(
            getattr(self._attached, "has_goal_runtime", False)
        )

    @property
    def permission_controller(self) -> LivePermissionController | None:
        return self._permission_controller

    @property
    def label(self) -> str:
        return self._label

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def turn_count(self) -> int:
        return self._turn_count

    @property
    def active_prompt(self) -> str:
        return self._active_prompt

    @property
    def accepting_prompts(self) -> bool:
        return self._accepting_prompts

    @property
    def submitted_prompts(self) -> tuple[str, ...]:
        return tuple(self._submitted_prompts)

    @property
    def turn_aborted(self) -> bool:
        return self._turn_aborted

    @property
    def attached_closed(self) -> bool:
        return self._attached_closed

    def begin_turn(self, prompt: str) -> int:
        self._active_prompt = prompt
        self._turn_aborted = False
        self._turn_count += 1
        self._submitted_prompts.append(prompt)
        self._active_events.clear()
        return self._turn_count

    async def run_turn(
        self,
        prompt: str,
        *,
        on_recorded: Callable[[object], None] | None = None,
        record_turn: bool = True,
    ) -> LiveControlSnapshot:
        if record_turn:
            self.begin_turn(prompt)
        adapter = await self._attached.run_prompt(
            prompt,
            callbacks=self.callbacks(on_recorded=on_recorded),
            session_id=self._session_id,
            label=self._label,
        )
        self.complete_turn(adapter)
        return self.snapshot(state="aborted" if self._turn_aborted else "ready")

    def callbacks(
        self,
        *,
        on_recorded: Callable[[object], None] | None = None,
    ) -> object:
        def _record(message: object) -> None:
            self.record_message(message)
            if on_recorded is not None:
                on_recorded(message)

        return SimpleNamespace(
            on_message=_record,
            on_result=None,
            on_kernel_event=None,
        )

    def record_message(self, message: object) -> None:
        self._active_events.append(message)

    def record_kernel_event(self, event: object) -> None:
        self._kernel_events.append(event)

    def drain_kernel_events(self) -> tuple[object, ...]:
        if not self._kernel_events:
            return ()
        events = tuple(self._kernel_events)
        self._kernel_events.clear()
        return events

    def complete_turn(self, adapter: SDKSessionAdapter) -> None:
        session = adapter.get_session(self._session_id)
        self._completed_sessions.append(session)
        self._active_events.clear()

    def capture_active_events_as_completed(self) -> bool:
        if not self._active_events:
            return False
        self._completed_sessions.append(self._session_from_events(self._active_events))
        self._active_events.clear()
        return True

    def snapshot(self, *, state: LiveRunState) -> LiveControlSnapshot:
        session = self._with_permission_session(self._combined_session())
        event_count = len(session.timeline)
        return LiveControlSnapshot(
            session_id=self._session_id,
            label=self._label,
            turn_count=self._turn_count,
            active_prompt=self._active_prompt,
            submitted_prompts=tuple(self._submitted_prompts),
            state=state,
            accepting_prompts=self._accepting_prompts,
            attached_closed=self._attached_closed,
            session=session,
            event_count=event_count,
            status=self.status_for_state(state, event_count),
            meta_lines=self.meta_lines(session),
            inspector=self.inspector(session),
            footer=self.footer(session),
            runtime_snapshot=getattr(self._attached, "runtime_snapshot", None),
            runtime_identity_snapshot=getattr(
                self._attached,
                "runtime_identity_snapshot",
                None,
            ),
        )

    def status_for_state(self, state: LiveRunState, event_count: int) -> str:
        if state == "running":
            return f"{self._label} running - {event_count} events"
        if state == "aborted":
            return (
                f"{self._label} aborted - {event_count} events; "
                "submit a follow-up or quit"
            )
        if state == "aborted_closed":
            return (
                f"{self._label} aborted and closed - {event_count} events; "
                "start a new live-sdk session to continue"
            )
        if state == "ready":
            return (
                f"{self._label} ready - {event_count} events; "
                "submit a follow-up or quit"
            )
        if state == "failed":
            return (
                f"{self._label} failed - {event_count} events; "
                "submit a follow-up or quit"
            )
        return f"{self._label} complete - {event_count} events"

    def running_status(self, turn_number: int) -> str:
        return f"Running Raygent SDK turn {turn_number} - press A to abort."

    def meta_lines(self, session: OperatorSession | None) -> tuple[str, ...]:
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
        return tuple(meta_lines)

    def inspector(self, session: OperatorSession | None) -> str:
        task_count = len(session.tasks) if session is not None else 0
        decision_count = len(session.decisions) if session is not None else 0
        runtime_snapshot = getattr(self._attached, "runtime_snapshot", None)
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
            (
                "Runtime handles",
                getattr(runtime_snapshot, "has_handles", None),
            ),
            (
                "Task output store",
                getattr(runtime_snapshot, "has_task_output_store", None),
            ),
            (
                "Transcript store",
                getattr(runtime_snapshot, "has_transcript_store", None),
            ),
            (
                "Kernel events",
                getattr(runtime_snapshot, "has_observability", None),
            ),
            ("Permissions", _metadata_value(self._attached, "permissions")),
            ("Persistence", _metadata_value(self._attached, "persistence")),
            ("Memory", _metadata_value(self._attached, "memory")),
            ("Coordinator", _metadata_value(self._attached, "coordinator")),
            ("Observability", _metadata_value(self._attached, "observability")),
            ("Tasks", task_count),
            ("Decisions", decision_count),
        )
        return "  |  ".join(f"{label}: {_display(value)}" for label, value in rows)

    def footer(self, session: OperatorSession) -> str:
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
        return "  |  ".join(footer_parts)

    def request_abort(self) -> None:
        self._turn_aborted = True
        self.abort_attached()

    def abort_attached(self) -> None:
        abort = getattr(self._attached, "abort", None)
        if callable(abort):
            abort()

    async def close_after_abort(self) -> str | None:
        self._accepting_prompts = False
        self.close_permission_controller()
        return await self.close_attached()

    async def close_attached(self) -> str | None:
        if self._attached_closed:
            return None
        callback_close_error = self._close_kernel_event_callback()
        close = getattr(self._attached, "close", None)
        if not callable(close):
            return callback_close_error
        try:
            result = close(drain_memory_extractions_timeout_s=0.1)
            if hasattr(result, "__await__"):
                await result
            self._attached_closed = True
            return callback_close_error
        except Exception as exc:
            return f"Raygent SDK session close failed: {exc}"

    async def next_permission_ask(self) -> LivePermissionAsk | None:
        if self._permission_controller is None:
            return None
        return await self._permission_controller.next_ask()

    def next_permission_ask_nowait(self) -> LivePermissionAsk | None:
        if self._permission_controller is None:
            return None
        return self._permission_controller.next_ask_nowait()

    def resolve_permission_ask(
        self,
        ask: LivePermissionAsk,
        decision: object | None,
    ) -> None:
        if self._permission_controller is not None:
            self._permission_controller.resolve(ask, decision)

    def close_permission_controller(self) -> None:
        if self._permission_controller is not None:
            self._permission_controller.close()

    def _register_kernel_event_callback(self) -> None:
        if not bool(getattr(self._attached, "has_kernel_event_callback", False)):
            return
        register = getattr(self._attached, "add_kernel_event_callback", None)
        if not callable(register):
            return
        with suppress(Exception):
            self._kernel_event_callback_handle = register(self.record_kernel_event)

    def _close_kernel_event_callback(self) -> str | None:
        handle = self._kernel_event_callback_handle
        if handle is None:
            return None
        self._kernel_event_callback_handle = None
        close = getattr(handle, "close", None)
        try:
            if callable(close):
                close()
            elif callable(handle):
                handle()
            return None
        except Exception as exc:
            return f"Raygent kernel event callback close failed: {exc}"

    def _combined_session(self) -> OperatorSession:
        active_session = self._session_from_events(self._active_events)
        return self._combine_sessions((*self._completed_sessions, active_session))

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
