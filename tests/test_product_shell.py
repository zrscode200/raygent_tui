from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import patch

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.domain import SessionSummary
from raygent_tui.product import (
    AbortTurnCommand,
    AssistantResultEvent,
    GatewayLogEvent,
    ProductShellState,
    StatusNoticeEvent,
    SubmitPromptCommand,
    UserMessageEvent,
    build_shell_state,
    default_fake_events,
    session_discovery_to_events,
)
from raygent_tui.product.shell import ProductShellCommandRunner, RenewedProductApp
from raygent_tui.tui import run_control


class ProductShellTests(unittest.TestCase):
    def test_shell_state_maps_fake_gateway_into_chat_and_activity(self) -> None:
        state = build_shell_state(default_fake_events())

        self.assertEqual(state.session_id, "demo-session")
        self.assertEqual(state.title, "Renewed Raygent session")
        self.assertEqual(state.provider_model, "demo:demo-model")
        self.assertEqual(state.status, "complete")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("demo-session",))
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
        self.assertEqual(state.sessions, ())
        self.assertEqual(state.transcript, ())
        self.assertEqual(state.activity, ())
        self.assertEqual(state.inspector_lines, ("Select an activity or transcript row for details.",))

    def test_shell_state_maps_discovered_sessions_to_workspace_rows(self) -> None:
        events = session_discovery_to_events(
            SessionDiscovery(
                base_dir=Path("/repo/.raygent/transcripts"),
                sessions=(
                    DiscoveredSession(
                        summary=SessionSummary(
                            id="sess-1",
                            source="replay",
                            label="Replay session",
                            cwd="/repo",
                            mode="debug",
                        ),
                        transcript_path=Path("/repo/.raygent/transcripts/session.jsonl"),
                    ),
                ),
            )
        )

        state = build_shell_state(events)

        self.assertEqual(state.session_id, "session-index")
        self.assertEqual(state.title, "Session Discovery")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("sess-1",))
        self.assertEqual(state.sessions[0].title, "Replay session")
        self.assertEqual(state.sessions[0].repo, "/repo")
        self.assertEqual(state.sessions[0].provider_model, "debug")
        self.assertEqual(state.transcript, ())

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

    def test_run_control_feeds_discovery_events_to_shell(self) -> None:
        with patch("raygent_tui.tui.run_renewed_product_shell", return_value=0) as run_shell:
            code = run_control("/missing/transcripts")

        self.assertEqual(code, 0)
        kwargs = run_shell.call_args.kwargs
        self.assertEqual(kwargs["mode_label"], "control replay discovery")
        state = build_shell_state(kwargs["events"])
        self.assertEqual(state.session_id, "session-index")
        self.assertEqual(state.title, "Session Discovery")
        self.assertEqual(state.sessions, ())


class FakeCommandGateway:
    def __init__(self) -> None:
        self.commands: list[object] = []

    async def handle_command(
        self,
        command: object,
        *,
        seq_start: int,
    ) -> tuple[object, ...]:
        self.commands.append(command)
        if isinstance(command, SubmitPromptCommand):
            return (
                UserMessageEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    message_id=f"user-{seq_start:03d}",
                    text=command.prompt,
                    session_id=command.session_id or "session",
                ),
                AssistantResultEvent(
                    event_id=f"fake-{seq_start + 1:03d}",
                    seq=seq_start + 1,
                    message_id=f"assistant-{seq_start + 1:03d}",
                    text="fake response",
                    session_id=command.session_id or "session",
                ),
            )
        if isinstance(command, AbortTurnCommand):
            return (
                StatusNoticeEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    title="aborted",
                    detail=command.reason,
                ),
            )
        return ()


class ProductShellCommandRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_prompt_appends_gateway_events_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(gateway=gateway)

        events = await runner.submit_prompt("hello")

        self.assertIsInstance(gateway.commands[0], SubmitPromptCommand)
        self.assertEqual(len(events), 2)
        self.assertEqual(
            tuple(row.text for row in runner.state.transcript),
            ("hello", "fake response"),
        )

    async def test_abort_appends_gateway_status_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(gateway=gateway, events=default_fake_events())

        events = await runner.abort_turn(reason="stop")

        self.assertIsInstance(gateway.commands[0], AbortTurnCommand)
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(runner.state.status, "aborted")
        self.assertIn("stop", runner.state.activity[-1].detail)

    async def test_runner_requires_gateway_command_handler(self) -> None:
        runner = ProductShellCommandRunner(gateway=object())

        with self.assertRaises(TypeError):
            await runner.submit_prompt("hello")


class ProductShellTextualTests(unittest.IsolatedAsyncioTestCase):
    async def test_renewed_product_app_mounts_headlessly(self) -> None:
        app = RenewedProductApp()

        async with app.run_test():
            self.assertEqual(app.query_one("#status-rule").id, "status-rule")
            self.assertEqual(app.query_one("#sessions").id, "sessions")
            self.assertEqual(app.query_one("#transcript").id, "transcript")
            self.assertEqual(app.query_one("#activity").id, "activity")
            self.assertEqual(app.query_one("#composer").id, "composer")


if __name__ == "__main__":
    unittest.main()
