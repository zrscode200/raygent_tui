from __future__ import annotations

import unittest

from raygent_tui.product import (
    GatewayLogEvent,
    ProductShellState,
    UserMessageEvent,
    build_shell_state,
    default_fake_events,
)
from raygent_tui.product.shell import RenewedProductApp


class ProductShellTests(unittest.TestCase):
    def test_shell_state_maps_fake_gateway_into_chat_and_activity(self) -> None:
        state = build_shell_state(default_fake_events())

        self.assertEqual(state.session_id, "demo-session")
        self.assertEqual(state.title, "Renewed Raygent session")
        self.assertEqual(state.provider_model, "demo:demo-model")
        self.assertEqual(state.status, "complete")
        self.assertEqual(tuple(row.role for row in state.transcript), ("user", "assistant", "assistant"))
        self.assertIn("Review this project", state.transcript[0].text)
        self.assertTrue(state.transcript[1].streaming)
        self.assertFalse(state.transcript[2].streaming)
        self.assertIn("permission: edit_file", tuple(row.label for row in state.activity))
        self.assertIn("artifact: summary", tuple(row.label for row in state.activity))

    def test_diagnostic_logs_do_not_enter_transcript(self) -> None:
        events = (
            UserMessageEvent(
                event_id="evt-user",
                seq=1,
                message_id="msg-user",
                text="hello",
                session_id="session-1",
            ),
            GatewayLogEvent(
                event_id="evt-log",
                seq=2,
                message="rpc heartbeat",
                source="gateway.rpc",
            ),
        )

        state = build_shell_state(events)

        self.assertEqual(tuple(row.text for row in state.transcript), ("hello",))
        self.assertEqual(state.diagnostic_count, 1)
        self.assertEqual(state.inspector_title, "Diagnostics")
        self.assertEqual(state.inspector_lines, ("gateway.rpc: rpc heartbeat",))

    def test_shell_state_has_stable_object_ids_for_selection(self) -> None:
        state = build_shell_state(default_fake_events())

        transcript_ids = tuple(row.object_id for row in state.transcript)
        activity_ids = tuple(row.object_id for row in state.activity)

        self.assertIn("msg-user-001", transcript_ids)
        self.assertIn("msg-assistant-001", transcript_ids)
        self.assertIn("tool-001", activity_ids)
        self.assertIn("perm-001", activity_ids)
        self.assertIn("artifact-001", activity_ids)

    def test_empty_shell_state_uses_safe_placeholders(self) -> None:
        state = build_shell_state(())

        self.assertIsInstance(state, ProductShellState)
        self.assertEqual(state.session_id, "renewed")
        self.assertEqual(state.title, "Renewed Raygent Session")
        self.assertEqual(state.transcript, ())
        self.assertEqual(state.activity, ())
        self.assertEqual(state.inspector_lines, ("Select an activity or transcript row for details.",))

    def test_renewed_app_accepts_explicit_events_and_mode_label(self) -> None:
        events = (
            UserMessageEvent(
                event_id="evt-custom",
                seq=1,
                message_id="msg-custom",
                text="custom event stream",
                session_id="session-custom",
            ),
        )

        app = RenewedProductApp(events=events, mode_label="replay")

        self.assertEqual(app.mode_label, "replay")
        self.assertEqual(tuple(row.text for row in app.state.transcript), ("custom event stream",))

    def test_renewed_app_accepts_prebuilt_state(self) -> None:
        state = build_shell_state(())

        app = RenewedProductApp(state=state, mode_label="state")

        self.assertIs(app.state, state)
        self.assertEqual(app.mode_label, "state")

    def test_renewed_app_preserves_explicit_empty_events(self) -> None:
        app = RenewedProductApp(events=(), mode_label="empty")

        self.assertEqual(app.state.transcript, ())
        self.assertEqual(app.state.activity, ())
        self.assertEqual(app.mode_label, "empty")

    def test_renewed_app_rejects_state_and_events_together(self) -> None:
        state = build_shell_state(())

        with self.assertRaises(ValueError):
            RenewedProductApp(state=state, events=default_fake_events())


class ProductShellTextualTests(unittest.IsolatedAsyncioTestCase):
    async def test_renewed_product_app_mounts_headlessly(self) -> None:
        app = RenewedProductApp()

        async with app.run_test():
            self.assertEqual(app.query_one("#status-rule").id, "status-rule")
            self.assertEqual(app.query_one("#transcript").id, "transcript")
            self.assertEqual(app.query_one("#activity").id, "activity")
            self.assertEqual(app.query_one("#composer").id, "composer")


if __name__ == "__main__":
    unittest.main()
