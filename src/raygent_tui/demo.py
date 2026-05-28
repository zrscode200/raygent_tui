from __future__ import annotations

from .models import (
    Objective,
    PendingQuestion,
    RuntimeEvent,
    RuntimeSnapshot,
    TaskSummary,
    ThreadSummary,
    WorkerSummary,
    Workspace,
)
from .runtime import RuntimeCommand


class DemoRuntimeClient:
    """Deterministic runtime fixture used before a real Raygent adapter exists."""

    def __init__(self) -> None:
        self._events = [
            RuntimeEvent(
                id="evt-001",
                kind="session.resumed",
                title="Workspace resumed",
                detail="Loaded the long-term-work operator console.",
                ts="09:02",
            ),
            RuntimeEvent(
                id="evt-002",
                kind="worker.running",
                title="Research worker running",
                detail="Collecting evidence for the current objective.",
                ts="09:05",
            ),
            RuntimeEvent(
                id="evt-003",
                kind="question.requested",
                title="Decision needed",
                detail="Choose whether to prefer local-first runtime attach.",
                severity="warning",
                ts="09:11",
            ),
        ]

    def snapshot(self) -> RuntimeSnapshot:
        return RuntimeSnapshot(
            workspace=Workspace(
                id="ws-demo",
                name="Raygent long-term work",
                root="/workspaces/raygent-demo",
                runtime="demo",
            ),
            objective=Objective(
                id="obj-001",
                title="Design a general long-term-work operator console",
                status="running",
                summary=(
                    "Keep Raygent headless while exposing sessions, tasks, "
                    "workers, questions, and evidence to a human operator."
                ),
                current_thread_id="thr-operator-api",
            ),
            threads=(
                ThreadSummary(
                    id="thr-operator-api",
                    title="Runtime API boundary",
                    status="running",
                    updated_at="09:12",
                ),
                ThreadSummary(
                    id="thr-ui",
                    title="TUI layout sketch",
                    status="idle",
                    updated_at="08:44",
                ),
            ),
            tasks=(
                TaskSummary(
                    id="task-001",
                    title="Define snapshot/event/command contract",
                    status="active",
                    owner="main",
                    detail="Foundation before framework choice.",
                ),
                TaskSummary(
                    id="task-002",
                    title="Prototype operator timeline",
                    status="pending",
                    owner="tui",
                ),
                TaskSummary(
                    id="task-003",
                    title="Map Raygent events to operator events",
                    status="blocked",
                    owner="adapter",
                    detail="Waiting for event-bus shape.",
                ),
            ),
            workers=(
                WorkerSummary(
                    id="worker-main",
                    label="Main agent",
                    status="running",
                    current_action="Drafting runtime boundary",
                ),
                WorkerSummary(
                    id="worker-research",
                    label="Reference scout",
                    status="idle",
                    current_action="Waiting for next prompt",
                ),
            ),
            pending_questions=(
                PendingQuestion(
                    id="q-001",
                    prompt="Should the first adapter be local import or daemon attach?",
                    source="runtime-api",
                ),
            ),
            recent_events=tuple(self._events),
        )

    def events(self, after_id: str | None = None) -> tuple[RuntimeEvent, ...]:
        if after_id is None:
            return tuple(self._events)
        for index, event in enumerate(self._events):
            if event.id == after_id:
                return tuple(self._events[index + 1 :])
        return tuple(self._events)

    def dispatch(self, command: RuntimeCommand) -> RuntimeEvent:
        event = RuntimeEvent(
            id=f"evt-{len(self._events) + 1:03d}",
            kind=f"command.{command.name}",
            title=f"Command accepted: {command.name}",
            detail=f"target={command.target_id or '-'}",
            ts="now",
        )
        self._events.append(event)
        return event

