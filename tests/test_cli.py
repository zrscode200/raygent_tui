from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from raygent_tui.adapters.sdk import RaygentSDKUnavailableError
from raygent_tui.cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> str:
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = main(list(args))
        self.assertEqual(code, 0)
        return stream.getvalue()

    def test_status_default(self) -> None:
        output = self.run_cli("status", "--width", "72")
        self.assertIn("RAYGENT OPERATOR", output)
        self.assertIn("Workspace", output)

    def test_events_json(self) -> None:
        output = self.run_cli("events", "--json")
        first = json.loads(output.splitlines()[0])
        self.assertEqual(first["id"], "evt-001")
        self.assertEqual(first["kind"], "session.resumed")

    def test_live_sdk_reports_invalid_provider(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "missing-provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    ".",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("could not load provider", error_stream.getvalue())

    def test_live_sdk_requires_terminal_before_creating_session(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli.create_live_sdk_session") as create_session,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    ".",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("The TUI requires a terminal.", error_stream.getvalue())
        create_session.assert_not_called()

    def test_control_requires_terminal_before_opening_tui(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli.run_control") as run_control,
        ):
            code = main(["control"])

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("The TUI requires a terminal.", error_stream.getvalue())
        run_control.assert_not_called()

    def test_control_routes_to_control_tui(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.cli.run_control", return_value=0) as run_control,
        ):
            code = main(["control"])

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        run_control.assert_called_once_with(
            ".raygent/transcripts",
            state_path=None,
        )

    def test_control_accepts_session_base_and_state_path(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.cli.run_control", return_value=0) as run_control,
        ):
            code = main(
                [
                    "control",
                    "--base-dir",
                    "/work/.raygent/transcripts",
                    "--state-path",
                    "/tmp/raygent-state.json",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        run_control.assert_called_once_with(
            "/work/.raygent/transcripts",
            state_path="/tmp/raygent-state.json",
        )

    def test_live_sdk_reports_sdk_unavailable(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch(
                "raygent_tui.cli.create_live_sdk_session",
                side_effect=RaygentSDKUnavailableError("raygent_harness missing"),
            ),
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("could not create live SDK session", error_stream.getvalue())
        self.assertIn("raygent_harness missing", error_stream.getvalue())

    def test_live_sdk_hands_created_session_to_tui(self) -> None:
        attached = object()
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch(
                "raygent_tui.cli.create_live_sdk_session",
                return_value=attached,
            ) as create_session,
            patch("raygent_tui.cli.run_live_sdk", return_value=0) as run_live_sdk,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                    "--session-id",
                    "session-1",
                    "--context",
                    "project",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        create_session.assert_called_once()
        config = create_session.call_args.args[0]
        self.assertEqual(config.provider, "provider_module:build_provider")
        self.assertEqual(config.model, "demo-model")
        self.assertEqual(config.prompt, "hello")
        self.assertEqual(config.cwd, "/work")
        self.assertEqual(config.session_id, "session-1")
        self.assertEqual(config.context, "project")
        self.assertEqual(config.tools, "none")
        self.assertFalse(config.enable_bash)
        self.assertEqual(config.permission_mode, "default")
        self.assertEqual(config.provider_profile, "custom")
        run_live_sdk.assert_called_once_with(
            attached,
            "hello",
            label="Raygent SDK: demo-model",
            session_id="session-1",
            permission_controller=None,
        )

    def test_live_sdk_hands_tool_profile_to_tui_with_permission_controller(self) -> None:
        attached = object()
        with (
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch(
                "raygent_tui.cli.create_live_sdk_session",
                return_value=attached,
            ) as create_session,
            patch("raygent_tui.cli.run_live_sdk", return_value=0) as run_live_sdk,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                    "--tools",
                    "project",
                    "--enable-bash",
                    "--permission-mode",
                    "acceptEdits",
                ]
            )

        self.assertEqual(code, 0)
        config = create_session.call_args.args[0]
        self.assertEqual(config.tools, "project")
        self.assertTrue(config.enable_bash)
        self.assertEqual(config.permission_mode, "acceptEdits")
        permission_responder = create_session.call_args.kwargs["permission_responder"]
        self.assertTrue(callable(permission_responder))
        permission_controller = run_live_sdk.call_args.kwargs["permission_controller"]
        self.assertIsNotNone(permission_controller)

    def test_live_sdk_rejects_bash_without_project_tools(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.cli.create_live_sdk_session") as create_session,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                    "--tools",
                    "file",
                    "--enable-bash",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("--enable-bash requires --tools project", error_stream.getvalue())
        create_session.assert_not_called()

    def test_live_sdk_requires_model_for_custom_provider_profile(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.cli.create_live_sdk_session") as create_session,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "provider_module:build_provider",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("--model is required", error_stream.getvalue())
        create_session.assert_not_called()

    def test_live_sdk_requires_provider_for_custom_provider_profile(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.cli.create_live_sdk_session") as create_session,
        ):
            code = main(
                [
                    "live-sdk",
                    "--model",
                    "demo-model",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("--provider is required", error_stream.getvalue())
        create_session.assert_not_called()

    def test_live_sdk_deepseek_profile_supplies_default_model(self) -> None:
        attached = object()
        with (
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch(
                "raygent_tui.cli.create_live_sdk_session",
                return_value=attached,
            ) as create_session,
            patch("raygent_tui.cli.run_live_sdk", return_value=0) as run_live_sdk,
        ):
            code = main(
                [
                    "live-sdk",
                    "--provider",
                    "deepseek_provider:build_provider",
                    "--provider-profile",
                    "deepseek",
                    "--prompt",
                    "hello",
                    "--cwd",
                    "/work",
                ]
            )

        self.assertEqual(code, 0)
        config = create_session.call_args.args[0]
        self.assertEqual(config.provider_profile, "deepseek")
        self.assertEqual(config.model, "deepseek-v4-flash")
        run_live_sdk.assert_called_once()
        self.assertEqual(
            run_live_sdk.call_args.kwargs["label"],
            "Raygent SDK: deepseek-v4-flash",
        )

    def test_live_sdk_provider_profiles_supply_default_provider(self) -> None:
        cases = (
            (
                "deepseek",
                "raygent_tui.providers.deepseek:build_provider",
                "deepseek-v4-flash",
            ),
            (
                "openai",
                "raygent_tui.providers.openai:build_provider",
                "gpt-5.5",
            ),
            (
                "anthropic",
                "raygent_tui.providers.anthropic:build_provider",
                "claude-sonnet-4-6",
            ),
        )
        for profile, provider, model in cases:
            with self.subTest(profile=profile):
                attached = object()
                with (
                    redirect_stdout(io.StringIO()),
                    redirect_stderr(io.StringIO()),
                    patch("raygent_tui.cli._terminal_available", return_value=True),
                    patch(
                        "raygent_tui.cli.create_live_sdk_session",
                        return_value=attached,
                    ) as create_session,
                    patch("raygent_tui.cli.run_live_sdk", return_value=0) as run_live_sdk,
                ):
                    code = main(
                        [
                            "live-sdk",
                            "--provider-profile",
                            profile,
                            "--prompt",
                            "hello",
                            "--cwd",
                            "/work",
                        ]
                    )

                self.assertEqual(code, 0)
                config = create_session.call_args.args[0]
                self.assertEqual(config.provider, provider)
                self.assertEqual(config.provider_profile, profile)
                self.assertEqual(config.model, model)
                run_live_sdk.assert_called_once()

    def test_live_sdk_does_not_expose_bypass_permissions_mode(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(error_stream):
            with self.assertRaises(SystemExit):
                main(
                    [
                        "live-sdk",
                        "--provider",
                        "provider_module:build_provider",
                        "--model",
                        "demo-model",
                        "--prompt",
                        "hello",
                        "--cwd",
                        "/work",
                        "--permission-mode",
                        "bypassPermissions",
                    ]
                )
        self.assertIn("invalid choice", error_stream.getvalue())

    def test_live_sdk_help_lists_final_operator_options(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(error_stream):
            with self.assertRaises(SystemExit) as raised:
                main(["live-sdk", "--help"])

        self.assertEqual(raised.exception.code, 0)
        output = stream.getvalue()
        self.assertEqual(error_stream.getvalue(), "")
        for option in (
            "--provider",
            "--provider-profile",
            "--model",
            "--prompt",
            "--cwd",
            "--session-id",
            "--context",
            "--tools",
            "--enable-bash",
            "--permission-mode",
        ):
            self.assertIn(option, output)
        self.assertIn("bypassPermissions is not exposed", output)

    def test_command_receipt(self) -> None:
        output = self.run_cli("command", "checkpoint.create", "--target-id", "obj-001")
        receipt = json.loads(output)
        self.assertEqual(receipt["kind"], "command.checkpoint.create")
        self.assertIn("obj-001", receipt["detail"])

    def test_review_transcript_renders_summary_and_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "tr-meta",
                            "session_id": "sess-1",
                            "created_at": 1.0,
                            "label": "Operator run",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "tr-user",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "review this session"},
                        },
                        {
                            "type": "compact_boundary",
                            "entry_id": "tr-compact",
                            "session_id": "sess-1",
                            "created_at": 3.0,
                            "boundary": {
                                "kind": "autocompact",
                                "summary": "older context summarized",
                            },
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "tr-terminal",
                            "session_id": "sess-1",
                            "created_at": 4.0,
                            "event": {"type": "terminal_result", "reason": "completed"},
                        },
                        {
                            "type": "tombstone",
                            "entry_id": "tr-tombstone",
                            "session_id": "sess-1",
                            "created_at": 5.0,
                            "reason": "discarded fallback stream",
                        },
                        {
                            "type": "debug_snapshot",
                            "entry_id": "tr-debug",
                            "session_id": "sess-1",
                            "created_at": 6.0,
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli(
                "review",
                str(transcript_path),
                "--width",
                "140",
                "--debug",
            )

        self.assertIn("RAYGENT SESSION REVIEW", output)
        self.assertIn("Session: Operator run [sess-1]", output)
        self.assertIn("Counts: 1 messages, 1 compactions, 1 stream events", output)
        self.assertIn("message.user", output)
        self.assertIn("review this session", output)
        self.assertIn("compact_boundary", output)
        self.assertIn("older context summarized", output)
        self.assertIn("Stream terminal_result - completed", output)
        self.assertIn("Tombstone - discarded fallback stream", output)
        self.assertIn("runtime_event", output)
        self.assertIn("source_id=tr-debug", output)
        self.assertIn("unsupported transcript entry type debug_snapshot", output)

        self.assertLess(output.index("message.user"), output.index("compact_boundary"))
        self.assertLess(output.index("compact_boundary"), output.index("Stream terminal_result"))

    def test_review_transcript_requires_session_id_for_multiple_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "sessions.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {"type": "message", "entry_id": "a", "session_id": "sess-a"},
                        {"type": "message", "entry_id": "b", "session_id": "sess-b"},
                    )
                ),
                encoding="utf-8",
            )

            stream = io.StringIO()
            error_stream = io.StringIO()
            with redirect_stdout(stream), redirect_stderr(error_stream):
                code = main(["review", str(transcript_path)])

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("multiple sessions found", error_stream.getvalue())

    def test_review_transcript_accepts_session_id_for_multiple_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "sessions.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "message",
                            "entry_id": "a",
                            "session_id": "sess-a",
                            "message": {"role": "user", "content": "session a"},
                        },
                        {
                            "type": "message",
                            "entry_id": "b",
                            "session_id": "sess-b",
                            "message": {"role": "user", "content": "session b"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli("review", str(transcript_path), "--session-id", "sess-b")

        self.assertIn("Session: (unlabeled) [sess-b]", output)
        self.assertIn("session b", output)
        self.assertNotIn("session a", output)

    def test_sessions_command_lists_transcript_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-1",
                            "created_at": 1.0,
                            "label": "Operator run",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "start"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli("sessions", tmpdir, "--width", "120")

        self.assertIn("RAYGENT SESSIONS", output)
        self.assertIn("Session: Operator run [sess-1]", output)
        self.assertIn("Counts: 1 messages", output)
        self.assertIn("session.jsonl", output)

    def test_export_session_summary_redacts_artifact_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-export",
                            "created_at": 1.0,
                            "label": "Exported run",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "user",
                            "session_id": "sess-export",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "export this"},
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "artifact",
                            "session_id": "sess-export",
                            "created_at": 3.0,
                            "event": {
                                "type": "artifact_created",
                                "artifact_id": "artifact-1",
                                "kind": "diff",
                                "description": "planned diff",
                                "uri": "raygent://artifact/1",
                                "status": "ready",
                                "path": "artifacts/diff.json",
                                "content": "raw diff body",
                                "output": "raw command output",
                                "metadata": {
                                    "line_count": 8,
                                    "content": "raw metadata body",
                                },
                            },
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "artifact-list",
                            "session_id": "sess-export",
                            "created_at": 4.0,
                            "event": {
                                "type": "artifact_batch",
                                "artifacts": [
                                    {
                                        "artifact_id": "artifact-2",
                                        "kind": "lint_result",
                                        "description": "ruff summary",
                                        "metadata": {
                                            "status": "passed",
                                            "warning_count": 0,
                                        },
                                    },
                                    {
                                        "artifact_id": "artifact-3",
                                        "kind": "test_result",
                                        "description": "pytest summary",
                                        "metadata": {
                                            "status": "passed",
                                            "passed": 10,
                                        },
                                    },
                                ],
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = self.run_cli("export", str(transcript_path))

        payload = json.loads(output)
        self.assertEqual(payload["schema"], "raygent_tui.session_export.v1")
        self.assertEqual(payload["session"]["id"], "sess-export")
        self.assertEqual(payload["counts"]["artifacts"], 3)
        artifact = payload["artifacts"][0]
        self.assertEqual(artifact["id"], "artifact-1")
        self.assertEqual(artifact["kind"], "diff")
        self.assertEqual(artifact["metadata"]["line_count"], 8)
        self.assertEqual(artifact["metadata"]["status"], "ready")
        self.assertEqual(artifact["metadata"]["path"], "artifacts/diff.json")
        self.assertEqual(payload["artifacts"][1]["id"], "artifact-2")
        self.assertEqual(payload["artifacts"][1]["kind"], "lint_result")
        self.assertEqual(payload["artifacts"][2]["id"], "artifact-3")
        self.assertEqual(payload["artifacts"][2]["kind"], "test_result")
        rendered = json.dumps(payload, sort_keys=True)
        self.assertNotIn("raw diff body", rendered)
        self.assertNotIn("raw command output", rendered)
        self.assertNotIn("raw metadata body", rendered)

    def test_export_artifact_summary_to_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            output_path = Path(tmpdir) / "artifact-export.json"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-export",
                            "created_at": 1.0,
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "artifact",
                            "session_id": "sess-export",
                            "created_at": 2.0,
                            "event": {
                                "type": "test_result_artifact",
                                "artifact_id": "pytest-summary",
                                "kind": "test_result",
                                "description": "pytest summary",
                                "status": "failed",
                                "metadata": {"passed": 9, "failed": 1},
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )

            stream = io.StringIO()
            error_stream = io.StringIO()
            with redirect_stdout(stream), redirect_stderr(error_stream):
                code = main(
                    [
                        "export",
                        str(transcript_path),
                        "--artifact-id",
                        "pytest-summary",
                        "--output",
                        str(output_path),
                    ]
                )

            self.assertEqual(code, 0)
            self.assertEqual(stream.getvalue(), "")
            self.assertEqual(error_stream.getvalue(), "")
            payload = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(payload["schema"], "raygent_tui.artifact_export.v1")
        self.assertEqual(payload["session"]["id"], "sess-export")
        self.assertEqual(payload["artifact"]["id"], "pytest-summary")
        self.assertEqual(payload["artifact"]["kind"], "test_result")
        self.assertEqual(payload["artifact"]["metadata"]["failed"], 1)

    def test_export_artifact_reports_unknown_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                json.dumps(
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-export",
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            stream = io.StringIO()
            error_stream = io.StringIO()
            with redirect_stdout(stream), redirect_stderr(error_stream):
                code = main(
                    [
                        "export",
                        str(transcript_path),
                        "--artifact-id",
                        "missing-artifact",
                    ]
                )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("unknown artifact id: missing-artifact", error_stream.getvalue())


if __name__ == "__main__":
    unittest.main()
