from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from raygent_tui.cli import main
from raygent_tui.ink_launcher import InkLaunchError, create_ink_launch_plan, launch_ink_tui


def _fake_probe_run(*, missing_raygent: bool = False, node_version: str = "v20.0.0"):
    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv == ["/fake/node", "--version"]:
            return subprocess.CompletedProcess(argv, 0, stdout=f"{node_version}\n", stderr="")

        if argv == ["/fake/python", "--version"]:
            return subprocess.CompletedProcess(argv, 0, stdout="Python 3.12.12\n", stderr="")

        if len(argv) >= 3 and argv[:2] == ["/fake/python", "-c"]:
            code = argv[2]
            if "raygent_harness" in code and missing_raygent:
                return subprocess.CompletedProcess(
                    argv,
                    1,
                    stdout="missing\n",
                    stderr="ModuleNotFoundError: No module named raygent_harness\n",
                )

            return subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr="")

        return subprocess.CompletedProcess(argv, 127, stdout="", stderr=f"unexpected probe: {argv!r}")

    return run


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

    def test_staged_interactive_commands_are_disabled(self) -> None:
        cases = (
            ["live"],
            ["decisions"],
        )
        for argv in cases:
            with self.subTest(command=argv[0]):
                stream = io.StringIO()
                error_stream = io.StringIO()
                with redirect_stdout(stream), redirect_stderr(error_stream):
                    code = main(argv)

                self.assertEqual(code, 2)
                self.assertEqual(stream.getvalue(), "")
                self.assertIn("active Raygent Ink TUI", error_stream.getvalue())
                self.assertIn("command remains staged", error_stream.getvalue())

    def test_tui_requires_terminal_before_launching(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(error_stream):
            code = main(["tui"])

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("The TUI requires a terminal.", error_stream.getvalue())

    def test_tui_routes_to_ink_launcher_when_terminal_is_available(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main(["tui", "/tmp/transcripts"])

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd=None)

    def test_raygent_command_defaults_to_ink_launcher_when_terminal_is_available(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main([], prog="raygent")

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd=None)

    def test_raygent_command_cwd_option_routes_to_ink_launcher(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main(["--cwd", "/tmp/workspace"], prog="raygent")

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd="/tmp/workspace")

    def test_tui_cwd_option_routes_to_ink_launcher(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main(["tui", "--cwd", "/tmp/workspace"])

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd="/tmp/workspace")

    def test_control_requires_terminal_before_launching(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(error_stream):
            code = main(["control"])

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("The TUI requires a terminal.", error_stream.getvalue())

    def test_control_routes_to_ink_launcher_when_terminal_is_available(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main(["control", "--base-dir", "/tmp/transcripts"])

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd=None)

    def test_control_ignores_legacy_selected_session_id_for_ink_launcher(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch("raygent_tui.ink_launcher.launch_ink_tui", return_value=0) as launch_ink_tui,
        ):
            code = main(
                [
                    "control",
                    "--base-dir",
                    "/tmp/transcripts",
                    "--session-id",
                    "sess-open",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        launch_ink_tui.assert_called_once_with(workspace_cwd=None)

    def test_ink_launch_plan_reports_missing_node(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(InkLaunchError, "Node.js is required"):
                create_ink_launch_plan(env={"PATH": ""}, repo_root=Path(tmpdir))

    def test_ink_launch_plan_reports_missing_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(InkLaunchError, "npm run build"):
                create_ink_launch_plan(
                    env={"PATH": "", "RAYGENT_TUI_NODE": "/opt/local/bin/node"},
                    repo_root=Path(tmpdir),
                )

    def test_ink_launch_plan_uses_built_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as workspace_dir:
            root = Path(tmpdir).resolve()
            workspace = Path(workspace_dir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")

            plan = create_ink_launch_plan(
                env={"PATH": "", "RAYGENT_TUI_NODE": "/opt/local/bin/node"},
                repo_root=root,
                workspace_cwd=workspace,
            )

        self.assertEqual(plan.node, "/opt/local/bin/node")
        self.assertEqual(plan.entry, entry)
        self.assertEqual(plan.app_root, root)
        self.assertEqual(plan.workspace_cwd, workspace)
        self.assertEqual(plan.cwd, root)
        self.assertEqual(plan.argv, ["/opt/local/bin/node", str(entry)])
        self.assertEqual(plan.env["RAYGENT_TUI_APP_ROOT"], str(root))
        self.assertEqual(plan.env["RAYGENT_TUI_WORKSPACE_CWD"], str(workspace))
        self.assertEqual(plan.env["RAYGENT_CWD"], str(workspace))

    def test_ink_launch_plan_resolves_relative_workspace_against_invocation_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            root = base / "app"
            workspace = base / "work"
            workspace.mkdir()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")

            plan = create_ink_launch_plan(
                env={"PATH": "", "RAYGENT_TUI_NODE": "/opt/local/bin/node"},
                repo_root=root,
                workspace_cwd="work",
                invocation_cwd=base,
            )

        self.assertEqual(plan.workspace_cwd, workspace)

    def test_ink_launch_plan_rejects_missing_workspace_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")

            with self.assertRaisesRegex(InkLaunchError, "workspace cwd does not exist"):
                create_ink_launch_plan(
                    env={"PATH": "", "RAYGENT_TUI_NODE": "/opt/local/bin/node"},
                    repo_root=root,
                    workspace_cwd=root / "missing",
                )

    def test_ink_launch_plan_rejects_file_workspace_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            workspace_file = root / "not-a-dir"
            workspace_file.write_text("x", encoding="utf-8")

            with self.assertRaisesRegex(InkLaunchError, "workspace cwd is not a directory"):
                create_ink_launch_plan(
                    env={"PATH": "", "RAYGENT_TUI_NODE": "/opt/local/bin/node"},
                    repo_root=root,
                    workspace_cwd=workspace_file,
                )

    def test_ink_launcher_overrides_stale_raygent_cwd_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as workspace_dir:
            root = Path(tmpdir).resolve()
            workspace = Path(workspace_dir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")

            with patch("raygent_tui.ink_launcher.subprocess.call", return_value=0) as call:
                code = launch_ink_tui(
                    env={
                        "PATH": "",
                        "RAYGENT_TUI_NODE": "/opt/local/bin/node",
                        "RAYGENT_TUI_REPO_ROOT": str(root),
                        "RAYGENT_CWD": "/stale/workspace",
                    },
                    workspace_cwd=workspace,
                )

        self.assertEqual(code, 0)
        call.assert_called_once()
        _, kwargs = call.call_args
        self.assertEqual(kwargs["cwd"], str(root))
        launched_env = kwargs["env"]
        self.assertEqual(launched_env["RAYGENT_TUI_APP_ROOT"], str(root))
        self.assertEqual(launched_env["RAYGENT_TUI_WORKSPACE_CWD"], str(workspace))
        self.assertEqual(launched_env["RAYGENT_CWD"], str(workspace))

    def test_ink_launcher_points_gateway_at_app_root_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as workspace_dir:
            root = Path(tmpdir).resolve()
            workspace = Path(workspace_dir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            (root / ".env").write_text("DEEPSEEK_API_KEY='secret'\n", encoding="utf-8")

            with patch("raygent_tui.ink_launcher.subprocess.call", return_value=0) as call:
                code = launch_ink_tui(
                    env={
                        "PATH": "",
                        "RAYGENT_TUI_NODE": "/opt/local/bin/node",
                        "RAYGENT_TUI_REPO_ROOT": str(root),
                    },
                    workspace_cwd=workspace,
                )

        self.assertEqual(code, 0)
        _, kwargs = call.call_args
        launched_env = kwargs["env"]
        self.assertEqual(launched_env["RAYGENT_TUI_ENV_FILE"], str(root / ".env"))
        self.assertEqual(launched_env["RAYGENT_TUI_WORKSPACE_CWD"], str(workspace))

    def test_ink_launcher_preserves_explicit_dotenv_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as workspace_dir:
            root = Path(tmpdir).resolve()
            workspace = Path(workspace_dir).resolve()
            explicit_env = workspace / ".env.raygent"
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            (root / ".env").write_text("DEEPSEEK_API_KEY='app-secret'\n", encoding="utf-8")
            explicit_env.write_text("DEEPSEEK_API_KEY='workspace-secret'\n", encoding="utf-8")

            with patch("raygent_tui.ink_launcher.subprocess.call", return_value=0) as call:
                code = launch_ink_tui(
                    env={
                        "PATH": "",
                        "RAYGENT_TUI_NODE": "/opt/local/bin/node",
                        "RAYGENT_TUI_REPO_ROOT": str(root),
                        "RAYGENT_TUI_ENV_FILE": str(explicit_env),
                    },
                    workspace_cwd=workspace,
                )

        self.assertEqual(code, 0)
        _, kwargs = call.call_args
        self.assertEqual(kwargs["env"]["RAYGENT_TUI_ENV_FILE"], str(explicit_env))

    def test_ink_launcher_prints_missing_build_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            error_stream = io.StringIO()
            with redirect_stderr(error_stream):
                code = launch_ink_tui(
                    env={
                        "PATH": "",
                        "RAYGENT_TUI_NODE": "/opt/local/bin/node",
                        "RAYGENT_TUI_REPO_ROOT": tmpdir,
                    }
                )

        self.assertEqual(code, 2)
        self.assertIn("could not launch Raygent Ink TUI", error_stream.getvalue())
        self.assertIn("npm run build", error_stream.getvalue())

    def test_ink_launcher_reports_invalid_configured_node(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            error_stream = io.StringIO()

            with redirect_stderr(error_stream):
                code = launch_ink_tui(
                    env={
                        "PATH": "",
                        "RAYGENT_TUI_NODE": str(root / "missing-node"),
                        "RAYGENT_TUI_REPO_ROOT": str(root),
                    }
                )

        self.assertEqual(code, 2)
        self.assertIn("failed to start node executable", error_stream.getvalue())

    def test_doctor_reports_successful_local_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")

            with (
                patch.dict(
                    "os.environ",
                    {
                        "RAYGENT_TUI_NODE": "/fake/node",
                        "RAYGENT_PYTHON": "/fake/python",
                    },
                    clear=True,
                ),
                patch("raygent_tui.ink_launcher.subprocess.run", side_effect=_fake_probe_run()),
            ):
                output = self.run_cli("doctor", "--repo-root", str(root))

        self.assertIn("Raygent Ink TUI diagnostics", output)
        self.assertIn("OK node: /fake/node (v20.0.0)", output)
        self.assertIn("OK app root:", output)
        self.assertIn("OK workspace cwd:", output)
        self.assertIn("OK ink bundle:", output)
        self.assertIn("OK gateway python: /fake/python (Python 3.12.12)", output)
        self.assertIn("OK tui_gateway: import ok", output)
        self.assertIn("OK raygent_harness: import ok", output)

    def test_doctor_reports_missing_bundle_without_starting_tui(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            stream = io.StringIO()

            with (
                redirect_stdout(stream),
                patch.dict(
                    "os.environ",
                    {
                        "RAYGENT_TUI_NODE": "/fake/node",
                        "RAYGENT_PYTHON": "/fake/python",
                    },
                    clear=True,
                ),
                patch("raygent_tui.ink_launcher.subprocess.run", side_effect=_fake_probe_run()),
            ):
                code = main(["doctor", "--repo-root", str(root)])

        self.assertEqual(code, 2)
        self.assertIn("FAIL ink bundle:", stream.getvalue())
        self.assertIn("npm run build", stream.getvalue())

    def test_doctor_reports_missing_raygent_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            stream = io.StringIO()

            with (
                redirect_stdout(stream),
                patch.dict(
                    "os.environ",
                    {
                        "RAYGENT_TUI_NODE": "/fake/node",
                        "RAYGENT_PYTHON": "/fake/python",
                    },
                    clear=True,
                ),
                patch(
                    "raygent_tui.ink_launcher.subprocess.run",
                    side_effect=_fake_probe_run(missing_raygent=True),
                ),
            ):
                code = main(["doctor", "--repo-root", str(root)])

        self.assertEqual(code, 2)
        self.assertIn("FAIL raygent_harness:", stream.getvalue())
        self.assertIn("No module named raygent_harness", stream.getvalue())
        self.assertIn("RAYGENT_PYTHON", stream.getvalue())

    def test_doctor_requires_node_twenty_or_newer(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            entry = (root / "ui-tui" / "dist" / "entry.js").resolve()
            entry.parent.mkdir(parents=True)
            entry.write_text("console.log('ok')\n", encoding="utf-8")
            stream = io.StringIO()

            with (
                redirect_stdout(stream),
                patch.dict(
                    "os.environ",
                    {
                        "RAYGENT_TUI_NODE": "/fake/node",
                        "RAYGENT_PYTHON": "/fake/python",
                    },
                    clear=True,
                ),
                patch(
                    "raygent_tui.ink_launcher.subprocess.run",
                    side_effect=_fake_probe_run(node_version="v18.19.0"),
                ),
            ):
                code = main(["doctor", "--repo-root", str(root)])

        self.assertEqual(code, 2)
        self.assertIn("FAIL node:", stream.getvalue())
        self.assertIn("Node 20+ is required", stream.getvalue())

    def test_live_sdk_requires_terminal_before_loading_provider_or_session(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(error_stream):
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
                    "/work",
                ]
            )

        self.assertEqual(code, 2)
        self.assertEqual(stream.getvalue(), "")
        self.assertIn("The TUI requires a terminal.", error_stream.getvalue())
        self.assertNotIn("could not load provider", error_stream.getvalue())

    def test_live_sdk_routes_to_renewed_shell_when_terminal_is_available(self) -> None:
        stream = io.StringIO()
        error_stream = io.StringIO()
        captured: dict[str, object] = {}
        attached = SimpleNamespace(model="demo-model")

        def fake_create_live_sdk_session(config: object, **kwargs: object) -> object:
            captured["config"] = config
            captured.update(kwargs)
            return attached

        with (
            redirect_stdout(stream),
            redirect_stderr(error_stream),
            patch("raygent_tui.cli._terminal_available", return_value=True),
            patch(
                "raygent_tui.live_sdk.create_live_sdk_session",
                side_effect=fake_create_live_sdk_session,
            ),
            patch("raygent_tui.tui.run_live_sdk", return_value=0) as run_live_sdk,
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
                    "session-live",
                    "--enable-goal-runtime",
                    "--goal-runtime-install-on-create",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(error_stream.getvalue(), "")
        config = captured["config"]
        self.assertEqual(getattr(config, "provider"), "provider_module:build_provider")
        self.assertEqual(getattr(config, "model"), "demo-model")
        self.assertEqual(getattr(config, "prompt"), "hello")
        self.assertEqual(getattr(config, "cwd"), "/work")
        self.assertEqual(getattr(config, "session_id"), "session-live")
        self.assertTrue(getattr(config, "enable_goal_runtime"))
        self.assertTrue(getattr(config, "goal_runtime_install_on_create"))
        self.assertIsNone(captured["permission_responder"])
        run_live_sdk.assert_called_once_with(
            attached,
            "hello",
            label="Raygent SDK: demo-model",
            session_id="session-live",
            permission_controller=None,
        )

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
            "--enable-goal-runtime",
            "--goal-runtime-install-on-create",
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
