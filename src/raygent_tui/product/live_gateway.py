from __future__ import annotations

from dataclasses import dataclass
from inspect import isawaitable
from typing import TypeAlias

from raygent_tui.domain import DecisionSummary, OperatorSession, TimelineEvent
from raygent_tui.product.commands import AbortTurnCommand, ProductCommand, SubmitPromptCommand
from raygent_tui.product.events import (
    ApprovalRequestEvent,
    ApprovalResultEvent,
    GatewayLogEvent,
    GatewayReadyEvent,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    UserMessageEvent,
    AssistantResultEvent,
)


LiveGatewayCommandResult: TypeAlias = tuple[ProductEvent, ...]


@dataclass(frozen=True)
class LiveGatewayCapabilities:
    can_submit: bool = True
    can_abort: bool = True
    can_answer_permissions: bool = True

    def as_tuple(self) -> tuple[str, ...]:
        values: list[str] = []
        if self.can_submit:
            values.append("prompt.submit")
        if self.can_abort:
            values.append("turn.abort")
        if self.can_answer_permissions:
            values.append("permission.decide")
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
        self.capabilities = capabilities or LiveGatewayCapabilities()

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
            snapshot = await self._submit_prompt(command)
            return live_snapshot_to_events(
                snapshot,
                capabilities=self.capabilities,
                seq_start=seq_start,
            )
        if isinstance(command, AbortTurnCommand):
            snapshot = self._abort(command)
            return live_snapshot_to_events(
                snapshot,
                capabilities=self.capabilities,
                seq_start=seq_start,
            )
        return (
            StatusNoticeEvent(
                event_id=f"live-command-{seq_start:03d}",
                seq=seq_start,
                title="Unsupported live command",
                detail=command.type,
                severity="warning",
            ),
        )

    def _snapshot(self, *, state: str) -> object:
        snapshot = getattr(self.controller, "snapshot", None)
        if not callable(snapshot):
            raise TypeError("live controller must expose snapshot(state=...)")
        return snapshot(state=state)

    async def _submit_prompt(self, command: SubmitPromptCommand) -> object:
        run_turn = getattr(self.controller, "run_turn", None)
        if callable(run_turn):
            result = run_turn(command.prompt)
            if isawaitable(result):
                return await result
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
        return self._snapshot(state="aborted")


def live_snapshot_to_events(
    snapshot: object,
    *,
    capabilities: LiveGatewayCapabilities | None = None,
    seq_start: int = 1,
) -> tuple[ProductEvent, ...]:
    caps = capabilities or LiveGatewayCapabilities()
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
            capabilities=caps.as_tuple(),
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
        for decision in session.decisions:
            events.append(
                _decision_to_product_event(
                    decision,
                    session_id=session_id,
                    seq=next_seq,
                )
            )
            next_seq += 1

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
            input_summary=decision.affected_scope or decision.detail,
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
    "live_snapshot_to_events",
]
