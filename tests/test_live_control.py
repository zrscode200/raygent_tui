from __future__ import annotations

import unittest

from raygent_tui.domain import OperatorSession, SessionSummary, TimelineEvent
from raygent_tui.live_control import LiveSDKController


class FakeSDKAdapter:
    def get_session(self, session_id: str) -> OperatorSession:
        return OperatorSession(
            summary=SessionSummary(
                id=session_id,
                source="live",
                label="Raygent SDK",
                cwd="/repo",
                message_count=2,
            ),
            timeline=(
                TimelineEvent(
                    id="msg-user",
                    kind="message.user",
                    title="User",
                    detail="hello",
                ),
                TimelineEvent(
                    id="msg-assistant",
                    kind="message.assistant",
                    title="Assistant",
                    detail="response",
                ),
            ),
        )


class FakeAttachedSession:
    session_id = "sdk-live"
    model = "demo-model"
    cwd = "/repo"
    output_dir = "/tmp/raygent-tasks"
    transcript_path = "/tmp/raygent-transcript.jsonl"
    is_closed = False
    tool_profile = "none"
    context_profile = "none"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def run_prompt(self, prompt: str, **_kwargs: object) -> FakeSDKAdapter:
        self.prompts.append(prompt)
        return FakeSDKAdapter()


class LiveSDKControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_turn_records_prompt_and_updates_snapshot_state(self) -> None:
        attached = FakeAttachedSession()
        controller = LiveSDKController(
            attached,  # type: ignore[arg-type]
            "",
            label="Raygent SDK: demo-model",
            session_id="sdk-live",
        )

        snapshot = await controller.run_turn("hello")

        self.assertEqual(attached.prompts, ["hello"])
        self.assertEqual(controller.turn_count, 1)
        self.assertEqual(controller.submitted_prompts, ("hello",))
        self.assertEqual(controller.active_prompt, "hello")
        self.assertEqual(snapshot.state, "ready")
        self.assertEqual(snapshot.turn_count, 1)
        self.assertEqual(tuple(row.detail for row in snapshot.session.timeline), ("hello", "response"))

    async def test_run_turn_can_use_pre_recorded_turn(self) -> None:
        attached = FakeAttachedSession()
        controller = LiveSDKController(
            attached,  # type: ignore[arg-type]
            "",
            label="Raygent SDK: demo-model",
            session_id="sdk-live",
        )

        controller.begin_turn("hello")
        snapshot = await controller.run_turn("hello", record_turn=False)

        self.assertEqual(attached.prompts, ["hello"])
        self.assertEqual(controller.turn_count, 1)
        self.assertEqual(controller.submitted_prompts, ("hello",))
        self.assertEqual(snapshot.turn_count, 1)


if __name__ == "__main__":
    unittest.main()
