from __future__ import annotations

from types import SimpleNamespace
import unittest

from raygent_tui.adapters.sdk import RuntimeIdentitySnapshotSummary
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
    has_kernel_event_callback = False
    runtime_identity_snapshot = RuntimeIdentitySnapshotSummary(
        available=True,
        session_id="sdk-live",
        descriptor_count=1,
        descriptor_kinds=("session",),
        schema_version=1,
    )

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
        self.assertEqual(
            tuple(row.detail for row in snapshot.session.timeline),
            ("hello", "response"),
        )
        self.assertIs(
            snapshot.runtime_identity_snapshot,
            attached.runtime_identity_snapshot,
        )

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


class CallbackHandle:
    def __init__(self, callbacks: list[object], callback: object) -> None:
        self.callbacks = callbacks
        self.callback = callback
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.callbacks.remove(self.callback)


class KernelCallbackAttachedSession(FakeAttachedSession):
    has_kernel_event_callback = True

    def __init__(self) -> None:
        super().__init__()
        self.kernel_callbacks: list[object] = []
        self.callback_handle: CallbackHandle | None = None
        self.closed_with: dict[str, object] | None = None

    def add_kernel_event_callback(self, callback: object) -> CallbackHandle:
        self.kernel_callbacks.append(callback)
        self.callback_handle = CallbackHandle(self.kernel_callbacks, callback)
        return self.callback_handle

    async def close(self, **kwargs: object) -> bool:
        self.closed_with = kwargs
        self.is_closed = True
        return True


class LiveSDKControllerKernelCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_registers_and_drains_kernel_event_callbacks(self) -> None:
        attached = KernelCallbackAttachedSession()
        controller = LiveSDKController(
            attached,  # type: ignore[arg-type]
            "",
            session_id="sdk-live",
        )

        self.assertEqual(len(attached.kernel_callbacks), 1)
        callback = attached.kernel_callbacks[0]
        callback(SimpleNamespace(id="event-1"))  # type: ignore[operator]
        callback(SimpleNamespace(id="event-2"))  # type: ignore[operator]

        drained = controller.drain_kernel_events()

        self.assertEqual(tuple(event.id for event in drained), ("event-1", "event-2"))
        self.assertEqual(controller.drain_kernel_events(), ())

    async def test_closes_kernel_event_callback_handle_with_attached_session(self) -> None:
        attached = KernelCallbackAttachedSession()
        controller = LiveSDKController(
            attached,  # type: ignore[arg-type]
            "",
            session_id="sdk-live",
        )
        assert attached.callback_handle is not None

        error = await controller.close_attached()

        self.assertIsNone(error)
        self.assertTrue(attached.callback_handle.closed)
        self.assertEqual(attached.kernel_callbacks, [])
        self.assertEqual(
            attached.closed_with,
            {"drain_memory_extractions_timeout_s": 0.1},
        )


if __name__ == "__main__":
    unittest.main()
