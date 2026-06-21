from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from inspect import Parameter, isawaitable, signature
from types import SimpleNamespace
from typing import Literal, TypeAlias

from raygent_tui.adapters.permissions import OperatorAllowDecision, OperatorDenyDecision
from raygent_tui.adapters.replay import (
    RaygentTranscriptServiceUnavailableError,
    read_raygent_task_output_tail,
    search_raygent_transcripts,
)
from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    TaskOrWorkerSummary,
    TimelineEvent,
)
from raygent_tui.product.commands import (
    AbortTurnCommand,
    ApprovalDecisionCommand,
    GoalActionCommand,
    PermissionDecisionCommand,
    ProductCommand,
    RefreshLiveCommand,
    SubmitPromptCommand,
    TaskOutputInspectCommand,
    TranscriptSearchCommand,
)
from raygent_tui.product.events import (
    ApprovalRequestEvent,
    ApprovalResultEvent,
    ArtifactAvailableEvent,
    DecisionChoice,
    GatewayLogEvent,
    GatewayReadyEvent,
    GoalRuntimeEvent,
    GoalStatusEvent,
    KernelEventObservedEvent,
    Metadata,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    RuntimeObjectEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    UserMessageEvent,
    AssistantResultEvent,
)
from raygent_tui.product.metadata_safety import is_unsafe_metadata_key
from raygent_tui.product.replay_gateway import (
    task_output_reference_to_event,
    transcript_search_result_to_events,
)


LiveGatewayCommandResult: TypeAlias = tuple[ProductEvent, ...]
GoalInvokeResult: TypeAlias = tuple[str, object | None]
TranscriptFingerprint: TypeAlias = tuple[str, str, str, str, str]
_MAX_TRANSCRIPT_SEARCH_RESULTS = 25
_MAX_TASK_OUTPUT_INSPECT_BYTES = 64 * 1024
_MAX_TASK_OUTPUT_PREVIEW_CHARS = 1_000
_RUNTIME_IDENTITY_METADATA_KEYS = frozenset(
    {
        "runtime_descriptor_type",
        "runtime_ref_kind",
        "runtime_ref_id",
        "runtime_lifecycle_category",
        "runtime_native_status",
        "runtime_source",
        "runtime_session_id",
        "runtime_agent_id",
        "runtime_provenance_task_id",
        "runtime_provenance_goal_id",
        "runtime_provenance_tool_use_id",
        "runtime_provenance_transcript_entry_id",
        "runtime_provenance_event_id",
        "cwd_path_present",
        "transcript_path_present",
        "output_dir_path_present",
        "task_store_present",
        "task_output_store_present",
        "transcript_store_present",
        "observability_present",
        "goal_runtime_attached",
        "task_type",
        "tool_use_id",
        "output_file_present",
        "output_reference_present",
        "task_id",
        "store_kind",
        "path_present",
        "bytes_total",
        "start_offset",
        "bytes_read",
        "next_offset",
        "truncated_before",
        "truncated_after",
        "native_goal_status",
        "turn_count",
        "tokens_used",
        "pending_task_count",
        "artifact_count",
        "artifact_kind",
        "uri_present",
        "metadata_only",
        "event_type",
        "sequence",
        "event_source",
        "content_policy",
        "data_present",
        "entry_type",
        "role",
        "source_path_present",
        "is_sidechain",
        "message_fields_present",
        "warning_count",
        "restored_route_count",
        "task_output_status_count",
        "improvement_chain_status",
    }
)


@dataclass(frozen=True)
class LiveGatewayCapabilities:
    can_submit: bool = True
    can_abort: bool = True
    can_answer_permissions: bool = True
    can_goal_actions: bool = False

    def as_tuple(self) -> tuple[str, ...]:
        values: list[str] = []
        if self.can_submit:
            values.append("prompt.submit")
        if self.can_abort:
            values.append("turn.abort")
        if self.can_answer_permissions:
            values.append("permission.decide")
        if self.can_goal_actions:
            values.append("goal.action")
        return tuple(values)


class ProductLiveGateway:
    """Product-contract adapter over preserved live SDK controller seams."""

    def __init__(
        self,
        controller: object,
        *,
        capabilities: LiveGatewayCapabilities | None = None,
    ) -> None:
        self.controller = controller
        self.capabilities = capabilities or LiveGatewayCapabilities(
            can_goal_actions=_controller_has_goal_runtime(controller)
        )
        self._active_turn: asyncio.Future[object] | None = None
        self._active_state = "ready"
        self._pending_permission_asks: dict[str, object] = {}
        self._emitted_user_prompts: list[str] = []
        self._emitted_transcript_fingerprints: set[TranscriptFingerprint] = set()

    def snapshot_events(
        self,
        *,
        state: str = "ready",
        seq_start: int = 1,
    ) -> tuple[ProductEvent, ...]:
        snapshot = self._snapshot(state=state)
        return live_snapshot_to_events(
            snapshot,
            capabilities=self.capabilities,
            seq_start=seq_start,
        )

    async def handle_command(
        self,
        command: ProductCommand,
        *,
        seq_start: int = 1,
    ) -> LiveGatewayCommandResult:
        if isinstance(command, SubmitPromptCommand):
            turn_was_active = self._active_turn is not None
            try:
                snapshot = await self._submit_prompt(command)
            except Exception as exc:
                return _command_error_event(exc, command_type=command.type, seq=seq_start)
            else:
                events = self._snapshot_to_incremental_events(
                    snapshot,
                    seq_start=seq_start,
                )
                has_prompt_event = any(
                    isinstance(event, UserMessageEvent)
                    and event.text == command.prompt
                    for event in events
                )
                if (
                    not turn_was_active
                    and self._active_turn is not None
                    and not has_prompt_event
                ):
                    user_event = UserMessageEvent(
                        event_id=f"live-{seq_start + len(events):03d}",
                        seq=seq_start + len(events),
                        message_id=f"{command.command_id}-user",
                        text=command.prompt,
                        session_id=command.session_id
                        or str(_snapshot_value(snapshot, "session_id", "live-sdk")),
                    )
                    self._emitted_user_prompts.append(command.prompt)
                    self._remember_transcript_event(user_event)
                    return (*events, user_event)
                return events
        if isinstance(command, AbortTurnCommand):
            try:
                snapshot = self._abort(command)
            except Exception as exc:
                return _command_error_event(exc, command_type=command.type, seq=seq_start)
            else:
                return live_snapshot_to_events(
                    snapshot,
                    capabilities=self.capabilities,
                    seq_start=seq_start,
                )
        if isinstance(command, RefreshLiveCommand):
            try:
                return self.refresh_events(seq_start=seq_start)
            except Exception as exc:
                return _command_error_event(exc, command_type=command.type, seq=seq_start)
        if isinstance(command, TranscriptSearchCommand):
            return await self._handle_transcript_search(command, seq_start=seq_start)
        if isinstance(command, TaskOutputInspectCommand):
            return await self._handle_task_output_inspect(command, seq_start=seq_start)
        if isinstance(command, PermissionDecisionCommand):
            try:
                return self._handle_permission_decision(command, seq_start=seq_start)
            except Exception as exc:
                return _command_error_event(exc, command_type=command.type, seq=seq_start)
        if isinstance(command, ApprovalDecisionCommand):
            return (
                StatusNoticeEvent(
                    event_id=f"live-approval-{seq_start:03d}",
                    seq=seq_start,
                    title="Approval decisions are not wired",
                    detail="Raygent live approval decisions are not available in this gateway yet.",
                    severity="warning",
                ),
            )
        if isinstance(command, GoalActionCommand):
            return await self._handle_goal_action(command, seq_start=seq_start)
        return (
            StatusNoticeEvent(
                event_id=f"live-command-{seq_start:03d}",
                seq=seq_start,
                title="Unsupported live command",
                detail=command.type,
                severity="warning",
            ),
        )

    def refresh_events(
        self,
        *,
        seq_start: int = 1,
    ) -> LiveGatewayCommandResult:
        if self._active_turn is None:
            snapshot = self._snapshot(state="ready")
            kernel_events = self._drain_kernel_event_events(
                snapshot,
                seq_start=seq_start,
            )
            permission_events = self._drain_permission_ask_events(
                snapshot,
                seq_start=seq_start + len(kernel_events),
            )
            if kernel_events or permission_events:
                return (*kernel_events, *permission_events)
            return (
                StatusNoticeEvent(
                    event_id=f"live-refresh-{seq_start:03d}",
                    seq=seq_start,
                    title="Live turn idle",
                    detail="No live turn is running.",
                ),
            )
        if not self._active_turn.done():
            snapshot = self._snapshot(state=self._active_state)
            events = list(
                self._snapshot_to_incremental_events(
                    snapshot,
                    seq_start=seq_start,
                )
            )
            events.extend(
                self._drain_kernel_event_events(
                    snapshot,
                    seq_start=seq_start + len(events),
                )
            )
            events.extend(
                self._drain_permission_ask_events(
                    snapshot,
                    seq_start=seq_start + len(events),
                )
            )
            return tuple(events)
        task = self._active_turn
        self._active_turn = None
        self._active_state = "ready"
        try:
            snapshot = task.result()
        except Exception as exc:
            events = list(
                _command_error_event(
                    exc,
                    command_type="live.refresh",
                    seq=seq_start,
                )
            )
            try:
                snapshot = self._snapshot(state="failed")
                events.extend(
                    live_snapshot_to_events(
                        snapshot,
                        capabilities=self.capabilities,
                        seq_start=seq_start + len(events),
                    )
                )
                events.extend(
                    self._drain_kernel_event_events(
                        snapshot,
                        seq_start=seq_start + len(events),
                    )
                )
                events.extend(
                    self._drain_permission_ask_events(
                        snapshot,
                        seq_start=seq_start + len(events),
                    )
                )
            except Exception:
                pass
            return tuple(events)
        events = list(
            self._snapshot_to_incremental_events(
                snapshot,
                seq_start=seq_start,
            )
        )
        self._emitted_user_prompts = []
        events.extend(
            self._drain_kernel_event_events(
                snapshot,
                seq_start=seq_start + len(events),
            )
        )
        events.extend(
            self._drain_permission_ask_events(
                snapshot,
                seq_start=seq_start + len(events),
            )
        )
        return tuple(events)

    def _snapshot_to_incremental_events(
        self,
        snapshot: object,
        *,
        seq_start: int,
    ) -> tuple[ProductEvent, ...]:
        events = live_snapshot_to_events(
            snapshot,
            capabilities=self.capabilities,
            seq_start=seq_start,
        )
        return self._filter_incremental_transcript_events(events)

    def _filter_incremental_transcript_events(
        self,
        events: tuple[ProductEvent, ...],
    ) -> tuple[ProductEvent, ...]:
        filtered: list[ProductEvent] = []
        pending_prompts = list(self._emitted_user_prompts)
        for event in events:
            if isinstance(event, UserMessageEvent) and event.text in pending_prompts:
                pending_prompts.remove(event.text)
                self._remember_transcript_event(event)
                continue
            fingerprint = _transcript_fingerprint(event)
            if fingerprint is not None:
                if fingerprint in self._emitted_transcript_fingerprints:
                    continue
                self._emitted_transcript_fingerprints.add(fingerprint)
            filtered.append(event)
        self._emitted_user_prompts = pending_prompts
        return tuple(filtered)

    def _remember_transcript_event(self, event: ProductEvent) -> None:
        fingerprint = _transcript_fingerprint(event)
        if fingerprint is not None:
            self._emitted_transcript_fingerprints.add(fingerprint)

    def _handle_permission_decision(
        self,
        command: PermissionDecisionCommand,
        *,
        seq_start: int,
    ) -> LiveGatewayCommandResult:
        ask = self._pending_permission_asks.get(command.request_id)
        if ask is None:
            return (
                StatusNoticeEvent(
                    event_id=f"live-permission-{seq_start:03d}",
                    seq=seq_start,
                    title="Permission request not found",
                    detail=command.request_id,
                    severity="warning",
                ),
            )
        decision: object
        if command.decision == "allow":
            decision = OperatorAllowDecision(
                message=command.reason or "operator allowed",
                accept_feedback=command.choice_id,
            )
        else:
            decision = OperatorDenyDecision(
                message=command.reason or "operator denied",
            )
        resolver = getattr(self.controller, "resolve_permission_ask", None)
        if not callable(resolver):
            return (
                StatusNoticeEvent(
                    event_id=f"live-permission-{seq_start:03d}",
                    seq=seq_start,
                    title="Permission resolver unavailable",
                    detail=command.request_id,
                    severity="error",
                ),
            )
        resolver(ask, decision)
        self._pending_permission_asks.pop(command.request_id, None)
        return (
            PermissionResultEvent(
                event_id=f"live-permission-{seq_start:03d}",
                seq=seq_start,
                request_id=command.request_id,
                decision=command.decision,
                session_id=str(getattr(self.controller, "session_id", "live-sdk")),
                reason=command.reason,
                choice_id=command.choice_id,
            ),
        )

    async def _handle_goal_action(
        self,
        command: GoalActionCommand,
        *,
        seq_start: int,
    ) -> LiveGatewayCommandResult:
        runtime = _controller_goal_runtime(self.controller)
        if runtime is None:
            return (
                StatusNoticeEvent(
                    event_id=f"live-goal-{seq_start:03d}",
                    seq=seq_start,
                    title="Goal runtime unavailable",
                    detail="Attach the Raygent GoalRuntime handle before using goals.",
                    severity="warning",
                ),
            )
        session_id = command.session_id or str(
            getattr(self.controller, "session_id", "live-sdk")
        )
        if command.action == "start" and not (command.objective or "").strip():
            return (
                StatusNoticeEvent(
                    event_id=f"live-goal-{seq_start:03d}",
                    seq=seq_start,
                    title="Goal objective required",
                    detail="Goal start requires an objective.",
                    severity="error",
                ),
            )
        missing_goal_id = (
            command.action in {"resume", "cancel"}
            and not (command.goal_id or "").strip()
        )
        if missing_goal_id:
            return (
                StatusNoticeEvent(
                    event_id=f"live-goal-{seq_start:03d}",
                    seq=seq_start,
                    title="Goal id required",
                    detail=f"Goal {command.action} requires a goal id.",
                    severity="error",
                ),
            )
        if (
            command.action == "run_until_idle"
            and (command.max_continuations is None or command.max_continuations < 1)
        ):
            return (
                StatusNoticeEvent(
                    event_id=f"live-goal-{seq_start:03d}",
                    seq=seq_start,
                    title="Goal run limit required",
                    detail="Use a positive max continuation limit before running a goal.",
                    severity="error",
                ),
            )
        try:
            detail, state_hint = await _invoke_goal_action(runtime, command)
            return _goal_runtime_snapshot_events(
                runtime,
                session_id=session_id,
                seq_start=seq_start,
                detail=detail,
                state_hint=state_hint,
            )
        except Exception as exc:
            return _command_error_event(exc, command_type=command.type, seq=seq_start)

    async def _handle_transcript_search(
        self,
        command: TranscriptSearchCommand,
        *,
        seq_start: int,
    ) -> LiveGatewayCommandResult:
        query = command.query.strip()
        if not query:
            return (
                StatusNoticeEvent(
                    event_id=f"live-transcript-search-{seq_start:03d}",
                    seq=seq_start,
                    title="Transcript search query required",
                    detail="Use /transcript search <query>.",
                    severity="error",
                ),
            )
        store, scope = _controller_transcript_search_handles(self.controller)
        if store is None or scope is None:
            return (
                StatusNoticeEvent(
                    event_id=f"live-transcript-search-{seq_start:03d}",
                    seq=seq_start,
                    title="Transcript search unavailable",
                    detail=(
                        "The attached Raygent session does not expose a "
                        "transcript store and scope."
                    ),
                    severity="warning",
                ),
            )
        session_id = (
            command.session_id
            or _optional_str(getattr(scope, "session_id", None))
            or str(getattr(self.controller, "session_id", "live-sdk"))
        )
        try:
            result = await search_raygent_transcripts(
                store,
                query=query,
                session_id=session_id,
                transcript_scope=scope,
                include_all_sidechains=command.include_all_sidechains,
                max_results=min(
                    _MAX_TRANSCRIPT_SEARCH_RESULTS,
                    max(1, command.max_results),
                ),
            )
        except RaygentTranscriptServiceUnavailableError as exc:
            return (
                StatusNoticeEvent(
                    event_id=f"live-transcript-search-{seq_start:03d}",
                    seq=seq_start,
                    title="Transcript service unavailable",
                    detail=str(exc),
                    severity="warning",
                ),
            )
        except Exception as exc:
            return _command_error_event(
                exc,
                command_type=command.type,
                seq=seq_start,
            )
        return transcript_search_result_to_events(
            result,
            session_id=session_id,
            seq_start=seq_start,
        )

    async def _handle_task_output_inspect(
        self,
        command: TaskOutputInspectCommand,
        *,
        seq_start: int,
    ) -> LiveGatewayCommandResult:
        task_id = command.task_id.strip()
        if not task_id:
            return (
                StatusNoticeEvent(
                    event_id=f"live-task-output-{seq_start:03d}",
                    seq=seq_start,
                    title="Task output id required",
                    detail="Use /task-output inspect <task-id|selected>.",
                    severity="error",
                ),
            )
        store = _controller_task_output_store(self.controller)
        if store is None:
            return (
                StatusNoticeEvent(
                    event_id=f"live-task-output-{seq_start:03d}",
                    seq=seq_start,
                    title="Task output store unavailable",
                    detail=(
                        "The attached Raygent session does not expose a "
                        "task-output store."
                    ),
                    severity="warning",
                ),
            )
        session_id = command.session_id or str(
            getattr(self.controller, "session_id", "live-sdk")
        )
        try:
            read_result = await read_raygent_task_output_tail(
                store,
                task_id,
                max_bytes=min(
                    _MAX_TASK_OUTPUT_INSPECT_BYTES,
                    max(1, command.max_bytes),
                ),
            )
        except Exception as exc:
            return _command_error_event(
                exc,
                command_type=command.type,
                seq=seq_start,
            )
        event = task_output_reference_to_event(
            SimpleNamespace(
                task_id=task_id,
                store_kind=_task_output_store_kind(store),
            ),
            session_id=session_id,
            seq=seq_start,
            owner_id=task_id,
            read_result=read_result,
            include_preview=command.include_preview,
            max_preview_chars=min(
                _MAX_TASK_OUTPUT_PREVIEW_CHARS,
                max(16, command.max_preview_chars),
            ),
        )
        if event is None:
            return (
                StatusNoticeEvent(
                    event_id=f"live-task-output-{seq_start:03d}",
                    seq=seq_start,
                    title="Task output unavailable",
                    detail=task_id,
                    severity="warning",
                ),
            )
        return (event,)

    def _snapshot(self, *, state: str) -> object:
        snapshot = getattr(self.controller, "snapshot", None)
        if not callable(snapshot):
            raise TypeError("live controller must expose snapshot(state=...)")
        return snapshot(state=state)

    async def _submit_prompt(self, command: SubmitPromptCommand) -> object:
        if self._active_turn is not None:
            title = (
                "Live turn result pending"
                if self._active_turn.done()
                else "Live turn already running"
            )
            detail = (
                "Refresh before submitting another prompt."
                if self._active_turn.done()
                else "Refresh or abort the current turn before submitting another prompt."
            )
            return _status_snapshot(
                self.controller,
                state="running" if not self._active_turn.done() else "ready",
                title=title,
                detail=detail,
            )
        run_turn = getattr(self.controller, "run_turn", None)
        if callable(run_turn):
            turn_started = False
            if _accepts_keyword(run_turn, "record_turn"):
                begin_turn = getattr(self.controller, "begin_turn", None)
                if callable(begin_turn):
                    begin_turn(command.prompt)
                    turn_started = True
            result = (
                run_turn(command.prompt, record_turn=False)
                if turn_started
                else run_turn(command.prompt)
            )
            if isawaitable(result):
                self._active_turn = asyncio.ensure_future(result)
                self._active_state = "running"
                return self._snapshot(state="running")
            return result
        begin_turn = getattr(self.controller, "begin_turn", None)
        if callable(begin_turn):
            begin_turn(command.prompt)
        return self._snapshot(state="running")

    def _abort(self, _command: AbortTurnCommand) -> object:
        request_abort = getattr(self.controller, "request_abort", None)
        if callable(request_abort):
            request_abort()
        else:
            abort_attached = getattr(self.controller, "abort_attached", None)
            if callable(abort_attached):
                abort_attached()
        if self._active_turn is not None and not self._active_turn.done():
            self._active_state = "aborted"
        return self._snapshot(state="aborted")

    def _drain_permission_ask_events(
        self,
        snapshot: object,
        *,
        seq_start: int,
    ) -> tuple[ProductEvent, ...]:
        next_ask = getattr(self.controller, "next_permission_ask_nowait", None)
        if not callable(next_ask):
            return ()
        snapshot_decision_ids = _snapshot_decision_ids(snapshot)
        session_id = str(_snapshot_value(snapshot, "session_id", "live-sdk"))
        events: list[ProductEvent] = []
        seq = seq_start
        while True:
            ask = next_ask()
            if ask is None:
                break
            summary = getattr(ask, "summary", None)
            if not isinstance(summary, DecisionSummary):
                continue
            self._pending_permission_asks[summary.id] = ask
            if summary.id in snapshot_decision_ids:
                continue
            events.append(
                _decision_to_product_event(
                    summary,
                    session_id=session_id,
                    seq=seq,
                )
            )
            seq += 1
        return tuple(events)

    def _drain_kernel_event_events(
        self,
        snapshot: object,
        *,
        seq_start: int,
    ) -> tuple[ProductEvent, ...]:
        drain = getattr(self.controller, "drain_kernel_events", None)
        if not callable(drain):
            return ()
        raw_events = tuple(drain())
        if not raw_events:
            return ()
        session_id = str(_snapshot_value(snapshot, "session_id", "live-sdk"))
        return tuple(
            kernel_event_to_product_event(
                event,
                seq=seq_start + index,
                session_id=session_id,
                event_id_prefix="live-kernel",
            )
            for index, event in enumerate(raw_events)
        )


def live_snapshot_to_events(
    snapshot: object,
    *,
    capabilities: LiveGatewayCapabilities | None = None,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    caps = capabilities or LiveGatewayCapabilities()
    capability_labels = _merge_capabilities(
        _merge_capabilities(
            caps.as_tuple(),
            _runtime_snapshot_capabilities(snapshot),
        ),
        _runtime_identity_snapshot_capabilities(snapshot),
    )
    session_id = str(_snapshot_value(snapshot, "session_id", "live-sdk"))
    label = str(_snapshot_value(snapshot, "label", "Raygent SDK Live"))
    repo = _optional_str(
        _snapshot_value(snapshot, "repo", None)
        or _summary_value(snapshot, "cwd")
        or _line_value(snapshot, "Cwd")
    )
    provider_profile = _optional_str(
        _snapshot_value(snapshot, "provider_profile", None)
        or _line_value(snapshot, "Provider")
    )
    model = _optional_str(
        _snapshot_value(snapshot, "model", None)
        or _line_value(snapshot, "Model")
    )
    status = str(_snapshot_value(snapshot, "status", _snapshot_value(snapshot, "state", "ready")))

    events: list[ProductEvent] = [
        GatewayReadyEvent(
            event_id=f"live-{seq_start:03d}",
            seq=seq_start,
            session_id=session_id,
            repo=repo,
            provider_profile=provider_profile,
            model=model,
            capabilities=capability_labels,
        ),
        SessionInfoEvent(
            event_id=f"live-{seq_start + 1:03d}",
            seq=seq_start + 1,
            session_id=session_id,
            title=label,
            repo=repo,
            cwd=repo,
            provider_profile=provider_profile,
            model=model,
            metadata=_live_session_metadata(snapshot, status=status),
        ),
        StatusNoticeEvent(
            event_id=f"live-{seq_start + 2:03d}",
            seq=seq_start + 2,
            title=status,
            detail=str(_snapshot_value(snapshot, "state", "")),
        ),
    ]
    next_seq = seq_start + 3
    session = _snapshot_value(snapshot, "session", None)
    if isinstance(session, OperatorSession):
        for timeline in session.timeline:
            mapped = _timeline_event_to_product(
                timeline,
                session_id=session_id,
                seq=next_seq,
            )
            if mapped is not None:
                events.append(mapped)
                next_seq += 1
        for task in session.tasks:
            events.append(
                _runtime_object_event_from_summary(
                    task,
                    session_id=session_id,
                    seq=next_seq,
                    event_prefix="live",
                )
            )
            next_seq += 1
        for decision in session.decisions:
            events.append(
                _decision_to_product_event(
                    decision,
                    session_id=session_id,
                    seq=next_seq,
                )
            )
            next_seq += 1

    descriptor_events = runtime_identity_snapshot_to_events(
        snapshot,
        seq_start=next_seq,
    )
    events.extend(descriptor_events)
    next_seq += len(descriptor_events)

    inspector = _optional_str(_snapshot_value(snapshot, "inspector", None))
    if inspector:
        events.append(
            GatewayLogEvent(
                event_id=f"live-{next_seq:03d}",
                seq=next_seq,
                message=inspector,
                source="live.inspector",
            )
        )
    return tuple(events)


def runtime_identity_snapshot_to_events(
    snapshot: object,
    *,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    """Map safe runtime identity descriptor records to existing product events."""

    identity_snapshot = _snapshot_value(snapshot, "runtime_identity_snapshot", None)
    records = tuple(getattr(identity_snapshot, "records", ()) or ())
    if not records:
        return ()
    default_session_id = str(_snapshot_value(snapshot, "session_id", "live-sdk"))
    events: list[ProductEvent] = []
    for offset, record in enumerate(records):
        mapped = _runtime_identity_record_to_event(
            record,
            seq=seq_start + offset,
            default_session_id=default_session_id,
        )
        if mapped is not None:
            events.append(mapped)
    return tuple(events)


def kernel_event_to_product_event(
    event: object,
    *,
    seq: int,
    session_id: str | None = None,
    event_id_prefix: str = "kernel",
) -> KernelEventObservedEvent:
    """Map one Raygent kernel event envelope into a safe product event."""

    event_type = _required_str(getattr(event, "type", "")) or "kernel.event"
    source = _required_str(getattr(event, "source", "")) or "kernel"
    resolved_session_id = (
        session_id
        or _optional_str(getattr(event, "session_id", None))
        or "live-sdk"
    )
    kernel_event_id = (
        _optional_str(getattr(event, "id", None))
        or f"{event_type}:{_optional_int(getattr(event, 'sequence', None)) or seq}"
    )
    content_policy = getattr(event, "content_policy", None)
    metadata = _merge_metadata(
        _safe_metadata(
            ("content_policy", content_policy),
            ("version", getattr(event, "version", None)),
            ("parent_agent_id", getattr(event, "parent_agent_id", None)),
            ("iteration", getattr(event, "iteration", None)),
            ("span_id", getattr(event, "span_id", None)),
            ("parent_span_id", getattr(event, "parent_span_id", None)),
        ),
        _kernel_event_data_metadata(event, content_policy=content_policy),
    )
    return KernelEventObservedEvent(
        event_id=f"{event_id_prefix}-{seq:03d}",
        seq=seq,
        kernel_event_id=kernel_event_id,
        session_id=resolved_session_id,
        event_type=event_type,
        source=source,
        summary=f"{event_type} from {source}",
        severity=_kernel_event_severity(event_type),
        runtime_session_id=_optional_str(getattr(event, "runtime_session_id", None)),
        agent_id=_optional_str(getattr(event, "agent_id", None)),
        turn_id=_optional_str(getattr(event, "turn_id", None)),
        sequence=_optional_int(getattr(event, "sequence", None)),
        created_at=_optional_float(getattr(event, "created_at", None)),
        metadata=metadata,
    )


def _runtime_identity_record_to_event(
    record: object,
    *,
    seq: int,
    default_session_id: str,
) -> ProductEvent | None:
    kind = _safe_runtime_identity_kind(getattr(record, "kind", ""))
    object_id = _safe_runtime_identity_id(getattr(record, "object_id", ""))
    if not kind or not object_id:
        return None
    session_id = (
        _safe_runtime_identity_id(getattr(record, "session_id", ""))
        or _safe_runtime_identity_id(default_session_id)
        or "live-sdk"
    )
    agent_id = _safe_runtime_identity_id(getattr(record, "agent_id", None))
    runtime_session_id = _safe_runtime_identity_id(
        getattr(record, "runtime_session_id", None)
    )
    state = (
        _safe_runtime_identity_label(getattr(record, "native_status", None))
        or _safe_runtime_identity_label(getattr(record, "lifecycle_category", None))
        or "unknown"
    )
    metadata = _record_metadata(record)
    event_id = f"runtime-identity-{seq:03d}"
    if kind == "session":
        return SessionInfoEvent(
            event_id=event_id,
            seq=seq,
            session_id=session_id,
            title=f"Runtime Identity: {object_id}",
            metadata=metadata,
        )
    if kind == "recovery":
        return SessionInfoEvent(
            event_id=event_id,
            seq=seq,
            session_id=session_id,
            title=f"Runtime Recovery: {session_id}",
            metadata=metadata,
        )
    if kind == "task":
        return RuntimeObjectEvent(
            event_id=event_id,
            seq=seq,
            object_kind="task",
            object_id=object_id,
            session_id=session_id,
            state=state,
            label=f"Task {object_id}",
            detail="runtime identity task descriptor",
            owner_id=agent_id,
            source_id=_safe_runtime_identity_id(_metadata_value(metadata, "tool_use_id")),
            metadata=metadata,
        )
    if kind == "agent":
        return RuntimeObjectEvent(
            event_id=event_id,
            seq=seq,
            object_kind="worker",
            object_id=object_id,
            session_id=session_id,
            state=state,
            label=f"Agent {object_id}",
            detail="runtime identity agent descriptor",
            source_id=runtime_session_id,
            metadata=metadata,
        )
    if kind == "goal":
        return GoalStatusEvent(
            event_id=event_id,
            seq=seq,
            goal_id=object_id,
            session_id=session_id,
            status=state,
            detail="runtime identity goal descriptor",
            turn_count=_optional_int(_metadata_value(metadata, "turn_count")),
            tokens_used=_optional_int(_metadata_value(metadata, "tokens_used")),
            metadata=metadata,
        )
    if kind in {"artifact", "task_output"}:
        artifact_kind = _safe_runtime_identity_label(
            _metadata_value(metadata, "artifact_kind")
        )
        if artifact_kind is None:
            artifact_kind = "task_output" if kind == "task_output" else "artifact"
        owner_id = _safe_runtime_identity_id(
            _metadata_value(metadata, "runtime_provenance_task_id")
        ) or _safe_runtime_identity_id(_metadata_value(metadata, "task_id"))
        return ArtifactAvailableEvent(
            event_id=event_id,
            seq=seq,
            artifact_id=object_id,
            kind=artifact_kind,
            session_id=session_id,
            owner_id=owner_id,
            status=state,
            summary=f"runtime identity {artifact_kind}",
            metadata=metadata,
        )
    if kind == "event":
        event_type = _safe_runtime_identity_label(_metadata_value(metadata, "event_type"))
        event_source = _safe_runtime_identity_label(
            _metadata_value(metadata, "event_source")
        )
        return KernelEventObservedEvent(
            event_id=event_id,
            seq=seq,
            kernel_event_id=object_id,
            session_id=session_id,
            event_type=event_type or "runtime.event",
            source=event_source or "runtime_identity",
            summary="runtime identity event descriptor",
            severity="info",
            runtime_session_id=runtime_session_id,
            agent_id=agent_id,
            sequence=_optional_int(_metadata_value(metadata, "sequence")),
            metadata=metadata,
        )
    return GatewayLogEvent(
        event_id=event_id,
        seq=seq,
        message=f"runtime identity {kind}: {object_id}",
        source="runtime.identity",
        metadata=metadata,
    )


def _record_metadata(record: object) -> Metadata:
    metadata = getattr(record, "metadata", ())
    base = _safe_metadata(
        (
            "runtime_descriptor_type",
            _safe_runtime_identity_kind(getattr(record, "descriptor_type", None)),
        ),
        ("runtime_ref_kind", _safe_runtime_identity_kind(getattr(record, "kind", None))),
        ("runtime_ref_id", _safe_runtime_identity_id(getattr(record, "object_id", None))),
        (
            "runtime_lifecycle_category",
            _safe_runtime_identity_label(getattr(record, "lifecycle_category", None)),
        ),
        (
            "runtime_native_status",
            _safe_runtime_identity_label(getattr(record, "native_status", None)),
        ),
        ("runtime_source", _safe_runtime_identity_label(getattr(record, "source", None))),
        (
            "runtime_session_id",
            _safe_runtime_identity_id(getattr(record, "runtime_session_id", None)),
        ),
        ("runtime_agent_id", _safe_runtime_identity_id(getattr(record, "agent_id", None))),
    )
    if not isinstance(metadata, tuple):
        return base
    return _merge_metadata(base, _safe_runtime_identity_metadata(*metadata))


def _metadata_value(metadata: Metadata, key: str) -> object | None:
    return next((value for item_key, value in metadata if item_key == key), None)


def _safe_runtime_identity_kind(value: object) -> str | None:
    text = _required_str(value)
    if not text or len(text) > 40:
        return None
    if not all(char.isalnum() or char in {"_", "-"} for char in text):
        return None
    return text


def _safe_runtime_identity_id(value: object) -> str | None:
    text = _required_str(value)
    if not text:
        return None
    lowered = text.casefold()
    if len(text) > 80 or "://" in text or "/" in text or "\\" in text:
        return None
    if any(
        marker in lowered
        for marker in ("token", "secret", "api_key", "api-key", "apikey", "password")
    ):
        return None
    if any(char.isspace() for char in text):
        return None
    return text


def _safe_runtime_identity_label(value: object) -> str | None:
    text = _required_str(value)
    if not text:
        return None
    lowered = text.casefold()
    if len(text) > 80 or "://" in text or "/" in text or "\\" in text:
        return None
    if any(
        marker in lowered
        for marker in ("token", "secret", "api_key", "api-key", "apikey", "password")
    ):
        return None
    return text


def _safe_runtime_identity_metadata(*items: tuple[str, object]) -> Metadata:
    safe_items: list[tuple[str, object]] = []
    for key, value in items:
        if not isinstance(key, str):
            continue
        if key not in _RUNTIME_IDENTITY_METADATA_KEYS:
            continue
        if is_unsafe_metadata_key(key):
            continue
        if isinstance(value, str) and _safe_runtime_identity_label(value) is None:
            continue
        safe_items.append((key, value))
    return _safe_metadata(*safe_items)


def _command_error_event(
    exc: Exception,
    *,
    command_type: str,
    seq: int,
) -> LiveGatewayCommandResult:
    return (
        StatusNoticeEvent(
            event_id=f"live-command-{seq:03d}",
            seq=seq,
            title="Live command failed",
            detail=f"{command_type}: {exc}",
            severity="error",
        ),
    )


def _status_snapshot(
    controller: object,
    *,
    state: str,
    title: str,
    detail: str,
) -> object:
    return SimpleNamespace(
        session_id=str(getattr(controller, "session_id", "live-sdk")),
        label=str(getattr(controller, "label", "Raygent SDK Live")),
        state=state,
        status=title,
        inspector=detail,
        session=None,
    )


def _accepts_keyword(callable_value: object, name: str) -> bool:
    try:
        parameters = signature(callable_value).parameters.values()
    except (TypeError, ValueError):
        return False
    for parameter in parameters:
        if parameter.name == name:
            return True
        if parameter.kind == Parameter.VAR_KEYWORD:
            return True
    return False


async def _invoke_goal_action(
    runtime: object,
    command: GoalActionCommand,
) -> GoalInvokeResult:
    if command.action == "status":
        return ("goal status refreshed", None)
    if command.action == "start":
        result = await _call_goal_method(
            runtime,
            "start",
            (command.objective or "").strip(),
            goal_id=command.goal_id,
        )
        return ("goal started", result)
    if command.action == "resume":
        result = await _call_goal_method(
            runtime,
            "resume",
            command.goal_id,
            reason=command.reason or None,
        )
        return ("goal resumed", result)
    if command.action == "pause":
        result = await _call_goal_method(
            runtime,
            "pause",
            reason=command.reason or None,
        )
        return ("goal paused", result)
    if command.action == "cancel":
        result = await _call_goal_method(
            runtime,
            "cancel",
            command.goal_id,
            reason=command.reason or None,
        )
        return ("goal cancelled", result)
    if command.action == "run_until_idle":
        result = await _call_goal_method(
            runtime,
            "run_until_idle",
            max_continuations=command.max_continuations,
        )
        return (
            f"goal continued: {getattr(result, 'stop_reason', 'unknown')}",
            getattr(result, "state", None),
        )
    raise ValueError(f"unsupported goal action: {command.action}")


async def _call_goal_method(
    runtime: object,
    name: str,
    *args: object,
    **kwargs: object,
) -> object:
    method = getattr(runtime, name, None)
    if not callable(method):
        raise TypeError(f"goal runtime must expose {name}(...)")
    clean_kwargs = {
        key: value
        for key, value in kwargs.items()
        if value is not None
    }
    result = method(*args, **clean_kwargs)
    if isawaitable(result):
        return await result
    return result


def _goal_runtime_snapshot_events(
    runtime: object,
    *,
    session_id: str,
    seq_start: int,
    detail: str,
    state_hint: object | None,
) -> LiveGatewayCommandResult:
    states = _goal_states_for_session(runtime, session_id, state_hint=state_hint)
    if not states:
        return (
            StatusNoticeEvent(
                event_id=f"live-goal-{seq_start:03d}",
                seq=seq_start,
                title="No goals for session",
                detail=session_id,
            ),
        )

    events: list[ProductEvent] = []
    seq = seq_start
    for index, state in enumerate(states):
        events.append(
            _goal_state_event(
                state,
                seq=seq,
                detail=detail if index == 0 else "",
            )
        )
        seq += 1
        for task_id in tuple(getattr(state, "pending_task_ids", ()) or ()):
            events.append(
                RuntimeObjectEvent(
                    event_id=f"live-task-{seq:03d}",
                    seq=seq,
                    object_kind="task",
                    object_id=str(task_id),
                    session_id=_required_str(getattr(state, "session_id", session_id)),
                    state="pending",
                    label=str(task_id),
                    detail="pending goal task",
                    owner_id=_required_str(getattr(state, "goal_id", "")),
                    source_id=_required_str(getattr(state, "goal_id", "")),
                    metadata=_safe_metadata(("source", "goal.pending_task_ids")),
                )
            )
            seq += 1
        for goal_event in _goal_events_for_state(runtime, state)[-5:]:
            events.append(_goal_runtime_event(goal_event, seq=seq))
            seq += 1
    return tuple(events)


def _goal_states_for_session(
    runtime: object,
    session_id: str,
    *,
    state_hint: object | None,
) -> tuple[object, ...]:
    store = getattr(runtime, "store", None)
    states: list[object] = []
    if state_hint is not None:
        states.append(state_hint)
    active = _store_call(store, "get_active_for_session", session_id)
    if active is not None:
        states.append(active)
    listed = _store_call(store, "list_for_session", session_id)
    if listed is not None:
        states.extend(tuple(listed))
    by_goal_id: dict[str, object] = {}
    for state in states:
        goal_id = _required_str(getattr(state, "goal_id", ""))
        if goal_id:
            by_goal_id[goal_id] = state
    return tuple(by_goal_id.values())


def _goal_events_for_state(runtime: object, state: object) -> tuple[object, ...]:
    store = getattr(runtime, "store", None)
    goal_id = _required_str(getattr(state, "goal_id", ""))
    listed = _store_call(store, "list_events", goal_id)
    return tuple(listed or ())


def _store_call(store: object, name: str, *args: object) -> object | None:
    method = getattr(store, name, None)
    if not callable(method):
        return None
    return method(*args)


def _runtime_object_event_from_summary(
    summary: TaskOrWorkerSummary,
    *,
    session_id: str,
    seq: int,
    event_prefix: str,
) -> RuntimeObjectEvent:
    object_kind = _runtime_object_kind(summary.kind)
    return RuntimeObjectEvent(
        event_id=f"{event_prefix}-runtime-object-{seq:03d}",
        seq=seq,
        object_kind=object_kind,
        object_id=summary.id,
        session_id=session_id,
        state=summary.state,
        label=summary.label,
        detail=summary.detail,
        owner_id=summary.agent_id,
        source_id=summary.source_id,
        metadata=_safe_metadata(
            ("kind", summary.kind),
            ("source", "session.task_summary"),
            ("started_at", summary.started_at),
            ("ended_at", summary.ended_at),
        ),
    )


def _runtime_object_kind(value: str) -> Literal["task", "worker"]:
    if value in {"worker", "agent", "local_agent", "remote_agent", "teammate"}:
        return "worker"
    return "task"


def _goal_state_event(
    state: object,
    *,
    seq: int,
    detail: str,
) -> GoalStatusEvent:
    goal_id = _required_str(getattr(state, "goal_id", "goal"))
    session_id = _required_str(getattr(state, "session_id", "live-sdk"))
    status = _required_str(getattr(state, "status", "unknown"))
    return GoalStatusEvent(
        event_id=f"live-goal-{seq:03d}",
        seq=seq,
        goal_id=goal_id,
        session_id=session_id,
        status=status,
        objective=_short_goal_text(_goal_objective(state)),
        detail=detail or _required_str(getattr(state, "last_reason", "")),
        turn_count=_optional_int(getattr(state, "turn_count", None)),
        tokens_used=_optional_int(getattr(state, "tokens_used", None)),
        token_budget=_optional_int(getattr(state, "token_budget", None)),
        blocked_turn_count=_optional_int(getattr(state, "blocked_turn_count", None)),
        metadata=_safe_metadata(
            ("time_used_s", getattr(state, "time_used_s", None)),
            ("last_reason", getattr(state, "last_reason", None)),
            ("artifact_count", len(tuple(getattr(state, "artifacts", ()) or ()))),
            (
                "pending_task_count",
                len(tuple(getattr(state, "pending_task_ids", ()) or ())),
            ),
        ),
    )


def _goal_runtime_event(event: object, *, seq: int) -> GoalRuntimeEvent:
    data = getattr(event, "data", {})
    metadata = _metadata_from_mapping(data if isinstance(data, Mapping) else {})
    return GoalRuntimeEvent(
        event_id=f"live-goal-event-{seq:03d}",
        seq=seq,
        goal_id=_required_str(getattr(event, "goal_id", "goal")),
        session_id=_required_str(getattr(event, "session_id", "live-sdk")),
        event_type=_required_str(getattr(event, "type", "goal_event")),
        status=_required_str(getattr(event, "status", "unknown")),
        detail=f"sequence {getattr(event, 'sequence', seq)}",
        metadata=metadata,
    )


def _controller_has_goal_runtime(controller: object) -> bool:
    return _controller_goal_runtime(controller) is not None


def _controller_goal_runtime(controller: object) -> object | None:
    runtime = getattr(controller, "goal_runtime", None)
    if runtime is not None:
        return runtime
    if bool(getattr(controller, "has_goal_runtime", False)):
        return runtime
    return None


def _controller_transcript_search_handles(
    controller: object,
) -> tuple[object | None, object | None]:
    attached = getattr(controller, "attached", None)
    handles = getattr(attached, "handles", None)
    if handles is None:
        session = getattr(controller, "session", None)
        handles = getattr(session, "handles", None)
    return (
        getattr(handles, "transcript_store", None),
        getattr(handles, "transcript_scope", None),
    )


def _controller_task_output_store(controller: object) -> object | None:
    attached = getattr(controller, "attached", None)
    handles = getattr(attached, "handles", None)
    if handles is None:
        session = getattr(controller, "session", None)
        handles = getattr(session, "handles", None)
    return getattr(handles, "task_output_store", None)


def _task_output_store_kind(store: object) -> str:
    name = type(store).__name__
    return name if name and name != "object" else "unknown"


def _live_session_metadata(snapshot: object, *, status: str) -> Metadata:
    return _safe_metadata(
        ("index_source", "live.sdk"),
        ("status", status),
        ("cwd", _summary_value(snapshot, "cwd") or _line_value(snapshot, "Cwd")),
        ("output_dir", _snapshot_value(snapshot, "output_dir", None)),
        ("transcript_path", _snapshot_value(snapshot, "transcript_path", None)),
        ("tool_profile", _snapshot_value(snapshot, "tool_profile", None)),
        ("context_profile", _snapshot_value(snapshot, "context_profile", None)),
        ("factory_mode", _snapshot_value(snapshot, "factory_mode", None)),
        ("closed", _snapshot_value(snapshot, "is_closed", None)),
        ("task_count", _snapshot_count(snapshot, "tasks")),
        ("decision_count", _snapshot_count(snapshot, "decisions")),
        *_runtime_snapshot_metadata(snapshot),
        *_runtime_identity_snapshot_metadata(snapshot),
    )


def _runtime_snapshot_capabilities(snapshot: object) -> tuple[str, ...]:
    runtime_snapshot = _snapshot_value(snapshot, "runtime_snapshot", None)
    labels = getattr(runtime_snapshot, "capability_labels", None)
    if not callable(labels):
        return ()
    values = labels()
    if not isinstance(values, tuple):
        return ()
    return tuple(value for value in values if isinstance(value, str) and value)


def _runtime_snapshot_metadata(snapshot: object) -> Metadata:
    runtime_snapshot = _snapshot_value(snapshot, "runtime_snapshot", None)
    metadata = getattr(runtime_snapshot, "metadata", None)
    if not callable(metadata):
        return ()
    values = metadata()
    if not isinstance(values, tuple):
        return ()
    return _safe_metadata(*values)


def _runtime_identity_snapshot_capabilities(snapshot: object) -> tuple[str, ...]:
    identity_snapshot = _snapshot_value(snapshot, "runtime_identity_snapshot", None)
    labels = getattr(identity_snapshot, "capability_labels", None)
    if not callable(labels):
        return ()
    values = labels()
    if not isinstance(values, tuple):
        return ()
    return tuple(value for value in values if isinstance(value, str) and value)


def _runtime_identity_snapshot_metadata(snapshot: object) -> Metadata:
    identity_snapshot = _snapshot_value(snapshot, "runtime_identity_snapshot", None)
    metadata = getattr(identity_snapshot, "metadata", None)
    if not callable(metadata):
        return ()
    values = metadata()
    if not isinstance(values, tuple):
        return ()
    return _safe_metadata(*values)


def _merge_capabilities(
    first: tuple[str, ...],
    second: tuple[str, ...],
) -> tuple[str, ...]:
    values: list[str] = []
    seen: set[str] = set()
    for value in (*first, *second):
        if value in seen:
            continue
        seen.add(value)
        values.append(value)
    return tuple(values)


def _goal_objective(state: object) -> str:
    spec = getattr(state, "spec", None)
    return _required_str(getattr(spec, "objective", ""))


def _short_goal_text(value: str, *, limit: int = 160) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)] + "..."


def _required_str(value: object) -> str:
    return str(value) if value not in (None, "") else ""


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _safe_metadata(*items: tuple[str, object]) -> Metadata:
    return tuple(
        (key, value)
        for key, value in items
        if isinstance(value, str | int | float | bool) or value is None
    )


def _metadata_from_mapping(
    mapping: Mapping[str, object],
) -> Metadata:
    return _safe_metadata(
        *(
            (str(key), value)
            for key, value in mapping.items()
            if isinstance(key, str) and not is_unsafe_metadata_key(key)
        )
    )


def _kernel_event_data_metadata(
    event: object,
    *,
    content_policy: object,
) -> Metadata:
    if content_policy not in (None, "metadata_only"):
        return ()
    data = getattr(event, "data", {})
    if not isinstance(data, Mapping):
        return ()
    return _safe_metadata(
        *(
            (str(key), value)
            for key, value in data.items()
            if (
                isinstance(key, str)
                and not is_unsafe_metadata_key(key)
                and key.lower() not in _KERNEL_EVENT_DATA_OMIT_KEYS
            )
        )
    )


def _merge_metadata(first: Metadata, second: Metadata) -> Metadata:
    values: dict[str, object] = {}
    for key, value in (*first, *second):
        if is_unsafe_metadata_key(key):
            continue
        values[key] = value
    return tuple(values.items())


def _kernel_event_severity(event_type: str) -> Literal["info", "warning", "error"]:
    lowered = event_type.casefold()
    if any(marker in lowered for marker in ("error", "failed", "exception")):
        return "error"
    if any(marker in lowered for marker in ("warning", "stalled", "retry")):
        return "warning"
    return "info"


_KERNEL_EVENT_DATA_OMIT_KEYS = frozenset(
    {
        "body",
        "content",
        "message",
        "messages",
        "raw",
        "text",
    }
)


def _timeline_event_to_product(
    event: TimelineEvent,
    *,
    session_id: str,
    seq: int,
) -> ProductEvent | None:
    if event.kind == "message.user":
        return UserMessageEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            message_id=event.id,
            text=event.detail or event.title,
            session_id=session_id,
        )
    if event.kind == "message.assistant":
        return AssistantResultEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            message_id=event.id,
            text=event.detail or event.title,
            session_id=session_id,
        )
    if event.kind in {"message.tool", "runtime.tool_progress"}:
        return ToolFinishedEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            tool_call_id=event.source_id or event.id,
            name=event.title or "tool",
            session_id=session_id,
            output_summary=event.detail,
            status="failed" if event.severity == "error" else "succeeded",
        )
    if event.kind in {"runtime_event", "stream_event", "runtime.terminal"}:
        return GatewayLogEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            message=event.detail or event.title,
            source=event.kind,
            severity=event.severity,
        )
    return None


def _transcript_fingerprint(event: ProductEvent) -> TranscriptFingerprint | None:
    if getattr(event, "channel", None) != "transcript":
        return None
    message_id = getattr(event, "message_id", None)
    if not isinstance(message_id, str) or not message_id:
        return None
    return (
        str(getattr(event, "type", "")),
        str(getattr(event, "session_id", "")),
        message_id,
        str(getattr(event, "status", "")),
        str(getattr(event, "text", "")),
    )


def _decision_to_product_event(
    decision: DecisionSummary,
    *,
    session_id: str,
    seq: int,
) -> ProductEvent:
    if decision.kind == "approval":
        if decision.state == "pending":
            return ApprovalRequestEvent(
                event_id=f"live-{seq:03d}",
                seq=seq,
                request_id=decision.id,
                title=decision.prompt,
                reason=decision.reason or decision.detail,
                session_id=session_id,
                choices=_decision_choices(decision.choices, kind="approval"),
            )
        return ApprovalResultEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            request_id=decision.id,
            decision="reject" if decision.state == "denied" else "approve",
            session_id=session_id,
            reason=decision.reason or decision.detail,
        )
    if decision.state == "pending":
        return PermissionRequestEvent(
            event_id=f"live-{seq:03d}",
            seq=seq,
            request_id=decision.id,
            tool_name=decision.tool_name or decision.kind,
            reason=decision.reason or decision.prompt,
            session_id=session_id,
            input_summary=decision.detail or decision.affected_scope,
            affected_scope=decision.affected_scope,
            choices=_decision_choices(decision.choices, kind="permission"),
        )
    return PermissionResultEvent(
        event_id=f"live-{seq:03d}",
        seq=seq,
        request_id=decision.id,
        decision="deny" if decision.state == "denied" else "allow",
        session_id=session_id,
        reason=decision.reason or decision.detail,
    )


def _snapshot_value(snapshot: object, name: str, default: object) -> object:
    return getattr(snapshot, name, default)


def _snapshot_count(snapshot: object, name: str) -> int | None:
    value = _snapshot_value(snapshot, name, None)
    if value is None:
        session = _snapshot_value(snapshot, "session", None)
        if isinstance(session, OperatorSession):
            value = getattr(session, name, None)
    if value is None:
        return None
    try:
        return len(tuple(value))  # type: ignore[arg-type]
    except TypeError:
        return None


def _snapshot_decision_ids(snapshot: object) -> set[str]:
    session = _snapshot_value(snapshot, "session", None)
    if not isinstance(session, OperatorSession):
        return set()
    return {decision.id for decision in session.decisions}


def _decision_choices(
    values: tuple[str, ...],
    *,
    kind: str,
) -> tuple[DecisionChoice, ...]:
    if not values:
        values = (
            ("approve", "reject")
            if kind == "approval"
            else ("allow", "deny")
        )
    choices: list[DecisionChoice] = []
    for value in values:
        choice_id = _choice_id(value)
        if not choice_id:
            continue
        style = "normal"
        if choice_id in {"allow", "approve"}:
            style = "primary"
        elif choice_id in {"deny", "reject"}:
            style = "danger"
        choices.append(
            DecisionChoice(
                id=choice_id,
                label=value,
                style=style,  # type: ignore[arg-type]
            )
        )
    return tuple(choices)


def _choice_id(value: str) -> str:
    return (
        value.strip()
        .lower()
        .replace(" ", "-")
        .replace("_", "-")
    )


def _summary_value(snapshot: object, name: str) -> object | None:
    session = getattr(snapshot, "session", None)
    summary = getattr(session, "summary", None)
    return getattr(summary, name, None)


def _line_value(snapshot: object, label: str) -> str | None:
    lines = tuple(getattr(snapshot, "meta_lines", ()) or ())
    inspector = getattr(snapshot, "inspector", "")
    if inspector:
        lines = (*lines, *(part.strip() for part in str(inspector).split("|")))
    prefix = f"{label}:"
    for line in lines:
        text = str(line).strip()
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return None


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


__all__ = [
    "LiveGatewayCapabilities",
    "LiveGatewayCommandResult",
    "ProductLiveGateway",
    "kernel_event_to_product_event",
    "live_snapshot_to_events",
    "runtime_identity_snapshot_to_events",
]
