from __future__ import annotations

from dataclasses import dataclass, field

from raygent_tui.product.commands import ProductCommand
from raygent_tui.product.events import (
    ArtifactAvailableEvent,
    AssistantDeltaEvent,
    AssistantResultEvent,
    DecisionChoice,
    GatewayLogEvent,
    GatewayReadyEvent,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    ToolStartedEvent,
    UserMessageEvent,
)


def default_fake_events(
    *,
    session_id: str = "demo-session",
    repo: str = "/repo/raygent_TUI",
) -> tuple[ProductEvent, ...]:
    return (
        GatewayReadyEvent(
            event_id="evt-001",
            seq=1,
            session_id=session_id,
            repo=repo,
            provider_profile="demo",
            model="demo-model",
            capabilities=("prompt.submit", "turn.abort", "permission.decide"),
        ),
        SessionInfoEvent(
            event_id="evt-002",
            seq=2,
            session_id=session_id,
            title="Renewed Raygent session",
            repo=repo,
            cwd=repo,
            provider_profile="demo",
            model="demo-model",
        ),
        UserMessageEvent(
            event_id="evt-003",
            seq=3,
            message_id="msg-user-001",
            text="Review this project",
            session_id=session_id,
            turn_id="turn-001",
        ),
        StatusNoticeEvent(
            event_id="evt-004",
            seq=4,
            title="Planning",
            detail="Raygent is preparing a safe inspection plan.",
        ),
        AssistantDeltaEvent(
            event_id="evt-005",
            seq=5,
            message_id="msg-assistant-001",
            text="I will inspect the repo structure first.",
            session_id=session_id,
            turn_id="turn-001",
        ),
        ToolStartedEvent(
            event_id="evt-006",
            seq=6,
            tool_call_id="tool-001",
            name="list_files",
            session_id=session_id,
            turn_id="turn-001",
            input_summary="repo root",
        ),
        ToolFinishedEvent(
            event_id="evt-007",
            seq=7,
            tool_call_id="tool-001",
            name="list_files",
            session_id=session_id,
            turn_id="turn-001",
            output_summary="found source, tests, docs",
            duration_ms=37,
        ),
        PermissionRequestEvent(
            event_id="evt-008",
            seq=8,
            request_id="perm-001",
            tool_name="edit_file",
            reason="Editing requires operator confirmation.",
            session_id=session_id,
            turn_id="turn-001",
            input_summary="README.md",
            choices=(
                DecisionChoice("allow-once", "Allow once", "primary"),
                DecisionChoice("deny", "Deny", "danger"),
            ),
        ),
        PermissionResultEvent(
            event_id="evt-009",
            seq=9,
            request_id="perm-001",
            decision="allow",
            session_id=session_id,
            turn_id="turn-001",
            choice_id="allow-once",
        ),
        ArtifactAvailableEvent(
            event_id="evt-010",
            seq=10,
            artifact_id="artifact-001",
            kind="summary",
            session_id=session_id,
            owner_id="turn-001",
            summary="inspection summary",
            path="artifacts/summary.json",
            metadata=(("safe", True), ("line_count", 42)),
        ),
        GatewayLogEvent(
            event_id="evt-011",
            seq=11,
            message="received provider heartbeat",
            source="gateway.rpc",
            metadata=(("request_id", "rpc-001"),),
        ),
        AssistantResultEvent(
            event_id="evt-012",
            seq=12,
            message_id="msg-assistant-001",
            text="The project is ready for the next implementation wave.",
            session_id=session_id,
            turn_id="turn-001",
        ),
    )


@dataclass
class FakeProductGateway:
    events: tuple[ProductEvent, ...] = field(default_factory=default_fake_events)
    commands: list[ProductCommand] = field(default_factory=list)

    def stream(self, *, after_seq: int | None = None) -> tuple[ProductEvent, ...]:
        if after_seq is None:
            return self.events
        return tuple(event for event in self.events if event.seq > after_seq)

    def dispatch(self, command: ProductCommand) -> ProductEvent:
        self.commands.append(command)
        base_seq = self.events[-1].seq if self.events else 0
        return StatusNoticeEvent(
            event_id=f"evt-command-{len(self.commands):03d}",
            seq=base_seq + len(self.commands),
            title="Command queued",
            detail=command.type,
        )


__all__ = [
    "FakeProductGateway",
    "default_fake_events",
]
