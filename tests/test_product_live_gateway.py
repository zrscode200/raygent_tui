from __future__ import annotations

import unittest
from dataclasses import dataclass

from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TimelineEvent,
)
from raygent_tui.product import (
    AbortTurnCommand,
    ProductLiveGateway,
    SubmitPromptCommand,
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
