from __future__ import annotations

import unittest
from dataclasses import dataclass
from types import SimpleNamespace

from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TimelineEvent,
)
from raygent_tui.product import (
    AbortTurnCommand,
    GoalActionCommand,
    ProductLiveGateway,
    SubmitPromptCommand,
    build_shell_state,
    event_to_dict,
    live_snapshot_to_events,
    transcript_events,
)


@dataclass(frozen=True)
class FakeSnapshot:
    session_id: str = "sdk-session"
    label: str = "Raygent SDK: demo-model"
    state: str = "ready"
    status: str = "ready - 2 events"
    repo: str = "/repo"
    provider_profile: str = "deepseek"
    model: str = "deepseek-v4-flash"
    session: OperatorSession = OperatorSession(
        summary=SessionSummary(
            id="sdk-session",
            source="live",
            label="Raygent SDK",
            cwd="/repo",
        ),
        timeline=(
            TimelineEvent(
                id="msg-user",
                kind="message.user",
                title="User",
                detail="Inspect this project",
            ),
            TimelineEvent(
                id="msg-assistant",
                kind="message.assistant",
                title="Assistant",
                detail="I inspected the project.",
            ),
            TimelineEvent(
                id="runtime-1",
                kind="runtime_event",
                title="SDK",
                detail="provider heartbeat",
            ),
        ),
        decisions=(
            DecisionSummary(
                id="perm-1",
                prompt="Allow Write?",
                state="pending",
                kind="permission",
                reason="Write requires approval",
                tool_name="Write",
                affected_scope="README.md",
            ),
        ),
    )
    inspector: str = "Provider: deepseek | Model: deepseek-v4-flash"


class FakeLiveController:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.aborted = False
        self.snapshot_states: list[str] = []

    def snapshot(self, *, state: str) -> FakeSnapshot:
        self.snapshot_states.append(state)
        return FakeSnapshot(state=state, status=f"{state} - fake status")

    async def run_turn(self, prompt: str) -> FakeSnapshot:
        self.prompts.append(prompt)
        return FakeSnapshot(state="ready", status="ready after prompt")

    def request_abort(self) -> None:
        self.aborted = True


class FailingLiveController(FakeLiveController):
    async def run_turn(self, prompt: str) -> FakeSnapshot:
        raise RuntimeError(f"failed prompt: {prompt}")


@dataclass(frozen=True)
class FakeGoalSpec:
    objective: str


@dataclass(frozen=True)
class FakeGoalState:
    goal_id: str
    session_id: str
    status: str
    spec: FakeGoalSpec
    turn_count: int = 0
    tokens_used: int = 0
    token_budget: int | None = None
    blocked_turn_count: int = 0
    time_used_s: float = 0.0
    last_reason: str | None = None
    artifacts: tuple[object, ...] = ()
    pending_task_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FakeGoalEvent:
    goal_id: str
    session_id: str
    type: str = "goal_created"
    status: str = "active"
    sequence: int = 1
    data: dict[str, object] | None = None


class FakeGoalStore:
    def __init__(self) -> None:
        self.states: list[FakeGoalState] = []
        self.events: list[FakeGoalEvent] = []

    def get_active_for_session(self, session_id: str) -> FakeGoalState | None:
        return next(
            (
                state
                for state in self.states
                if state.session_id == session_id and state.status == "active"
            ),
            None,
        )

    def list_for_session(self, session_id: str) -> tuple[FakeGoalState, ...]:
        return tuple(state for state in self.states if state.session_id == session_id)

    def list_events(self, goal_id: str | None = None) -> tuple[FakeGoalEvent, ...]:
        if goal_id is None:
            return tuple(self.events)
        return tuple(event for event in self.events if event.goal_id == goal_id)


class FakeGoalRuntime:
    def __init__(self) -> None:
        self.store = FakeGoalStore()
        self.started: list[str] = []
        self.max_continuations: int | None = None

    def start(self, objective: str, *, goal_id: str | None = None) -> FakeGoalState:
        self.started.append(objective)
        state = FakeGoalState(
            goal_id=goal_id or "goal-1",
            session_id="sdk-session",
            status="active",
            spec=FakeGoalSpec(objective),
            turn_count=1,
            tokens_used=42,
        )
        self.store.states.append(state)
        self.store.events.append(
            FakeGoalEvent(
                goal_id=state.goal_id,
                session_id=state.session_id,
                data={
                    "turn_count": state.turn_count,
                    "tokens_used": state.tokens_used,
                    "prompt": "raw objective must stay out",
                },
            )
        )
        return state

    async def run_until_idle(
        self,
        *,
        max_continuations: int | None = None,
    ) -> object:
        self.max_continuations = max_continuations
        state = self.store.get_active_for_session("sdk-session")
        return SimpleNamespace(
            state=state,
            stop_reason="max_continuations_reached",
        )


class FakeGoalController(FakeLiveController):
    session_id = "sdk-session"

    def __init__(self, runtime: FakeGoalRuntime) -> None:
        super().__init__()
        self.goal_runtime = runtime
        self.has_goal_runtime = True


class ProductLiveGatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_live_snapshot_maps_runtime_facts_to_product_events(self) -> None:
        events = live_snapshot_to_events(FakeSnapshot(), seq_start=10)
        payloads = tuple(event_to_dict(event) for event in events)

        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertEqual(payloads[0]["seq"], 10)
        self.assertEqual(payloads[0]["provider_profile"], "deepseek")
        self.assertEqual(payloads[1]["type"], "session.info")
        self.assertEqual(payloads[2]["type"], "status.notice")
        self.assertEqual(
            tuple(event.type for event in transcript_events(events)),
            ("message.user", "assistant.result"),
        )
        self.assertIn("permission.request", tuple(payload["type"] for payload in payloads))
        self.assertIn("gateway.log", tuple(payload["type"] for payload in payloads))

    async def test_submit_prompt_delegates_to_controller_run_turn(self) -> None:
        controller = FakeLiveController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-1", prompt="hello"),
            seq_start=1,
        )

        self.assertEqual(controller.prompts, ["hello"])
        self.assertEqual(events[0].type, "gateway.ready")
        self.assertEqual(events[2].type, "status.notice")

    async def test_abort_delegates_to_controller_request_abort(self) -> None:
        controller = FakeLiveController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            AbortTurnCommand(command_id="cmd-2", session_id="sdk-session"),
            seq_start=20,
        )

        self.assertTrue(controller.aborted)
        self.assertEqual(controller.snapshot_states[-1], "aborted")
        self.assertEqual(events[0].seq, 20)

    async def test_controller_errors_become_status_events(self) -> None:
        gateway = ProductLiveGateway(FailingLiveController())

        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-err", prompt="hello"),
            seq_start=30,
        )

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].seq, 30)
        self.assertEqual(events[0].severity, "error")
        self.assertIn("prompt.submit", events[0].detail)

    async def test_goal_action_without_runtime_returns_warning(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            GoalActionCommand(command_id="goal-status", action="status"),
            seq_start=40,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("unavailable", events[0].title.lower())

    async def test_goal_start_maps_runtime_state_and_events(self) -> None:
        runtime = FakeGoalRuntime()
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        events = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-start",
                action="start",
                objective="ship RTUIR-004",
                session_id="sdk-session",
            ),
            seq_start=50,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        shell_state = build_shell_state(events)

        self.assertEqual(runtime.started, ["ship RTUIR-004"])
        self.assertIn("goal.action", gateway.capabilities.as_tuple())
        self.assertIn("goal.status", tuple(payload["type"] for payload in payloads))
        self.assertIn("goal.event", tuple(payload["type"] for payload in payloads))
        goal_event_payload = next(
            payload for payload in payloads if payload["type"] == "goal.event"
        )
        self.assertNotIn("prompt", goal_event_payload["metadata"])
        self.assertEqual(shell_state.transcript, ())
        self.assertIn("goal: active", tuple(row.label for row in shell_state.activity))

    async def test_goal_run_until_idle_is_explicit_and_bounded(self) -> None:
        runtime = FakeGoalRuntime()
        runtime.start("ship RTUIR-004")
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        events = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-idle",
                action="run_until_idle",
                session_id="sdk-session",
                max_continuations=2,
            ),
            seq_start=60,
        )

        self.assertEqual(runtime.max_continuations, 2)
        status = next(event for event in events if event.type == "goal.status")
        self.assertIn("continued", status.detail)

    def test_permission_results_map_to_allow_or_deny(self) -> None:
        snapshot = FakeSnapshot(
            session=OperatorSession(
                summary=SessionSummary(id="sdk-session", source="live"),
                decisions=(
                    DecisionSummary(
                        id="perm-deny",
                        prompt="Allow Write?",
                        state="denied",
                        kind="permission",
                        reason="outside scope",
                        tool_name="Write",
                    ),
                ),
            )
        )

        payloads = tuple(event_to_dict(event) for event in live_snapshot_to_events(snapshot))

        permission_result = next(
            payload for payload in payloads if payload["type"] == "permission.result"
        )
        self.assertEqual(permission_result["decision"], "deny")
        self.assertEqual(permission_result["reason"], "outside scope")

    def test_approval_decisions_keep_approval_event_shape(self) -> None:
        snapshot = FakeSnapshot(
            session=OperatorSession(
                summary=SessionSummary(id="sdk-session", source="live"),
                decisions=(
                    DecisionSummary(
                        id="approval-1",
                        prompt="Continue run?",
                        state="pending",
                        kind="approval",
                        reason="operator confirmation required",
                    ),
                    DecisionSummary(
                        id="approval-2",
                        prompt="Continue another run?",
                        state="resolved",
                        kind="approval",
                        reason="operator approved",
                    ),
                ),
            )
        )

        payloads = tuple(event_to_dict(event) for event in live_snapshot_to_events(snapshot))

        approval_request = next(
            payload for payload in payloads if payload["type"] == "approval.request"
        )
        approval_result = next(
            payload for payload in payloads if payload["type"] == "approval.result"
        )
        self.assertEqual(approval_request["title"], "Continue run?")
        self.assertEqual(approval_result["decision"], "approve")


if __name__ == "__main__":
    unittest.main()
