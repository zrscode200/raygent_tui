"""External-only TUI state-path contract tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tui_gateway.server import GatewayServer
from tui_gateway.session import GatewaySessionManager
from tui_gateway.state_paths import (
    StatePathServiceUnavailable,
    permission_record_dir,
    runtime_event_dir,
    runtime_task_dir,
    session_catalog_path,
    snapshot_dir,
    transcript_dir,
    tui_export_dir,
    tui_state_dir,
    workspace_state_root,
)


class ExternalStatePathTests(unittest.TestCase):
    def test_all_runtime_output_paths_resolve_outside_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as state_raw, tempfile.TemporaryDirectory() as root_raw:
            state_root = Path(state_raw).resolve()
            workspace_root = Path(root_raw).resolve()
            with patch.dict(os.environ, {"RAYGENT_STATE_DIR": state_raw}):
                paths = (
                    workspace_state_root(workspace_root),
                    transcript_dir(workspace_root),
                    runtime_event_dir(workspace_root),
                    runtime_task_dir(workspace_root),
                    snapshot_dir(workspace_root),
                    tui_export_dir(workspace_root),
                    tui_state_dir(workspace_root),
                    session_catalog_path(workspace_root),
                    permission_record_dir(workspace_root),
                )

            self.assertTrue(all(path.is_relative_to(state_root) for path in paths))
            self.assertTrue(all(not path.is_relative_to(workspace_root) for path in paths))
            self.assertFalse((workspace_root / ".raygent").exists())

    def test_session_creation_fails_before_factory_when_state_service_is_missing(self) -> None:
        calls = 0

        def factory(**_kwargs: object) -> object:
            nonlocal calls
            calls += 1
            raise AssertionError("session factory must not run")

        with tempfile.TemporaryDirectory() as raw:
            workspace_root = Path(raw).resolve()
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=factory),
            )
            with patch(
                "tui_gateway.state_paths.importlib.import_module",
                side_effect=ModuleNotFoundError("raygent state paths unavailable"),
            ):
                response = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "session.create",
                        "params": {
                            "cwd": str(workspace_root),
                            "session_id": "fail-closed",
                        },
                    }
                )

            self.assertEqual(calls, 0)
            self.assertIn("error", response)
            self.assertIn(
                "external state-path service is unavailable",
                response["error"]["message"],
            )
            self.assertFalse((workspace_root / ".raygent").exists())

    def test_missing_raygent_state_path_service_fails_closed_without_file_creation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            workspace_root = Path(raw).resolve()
            resolvers = (
                workspace_state_root,
                transcript_dir,
                runtime_event_dir,
                runtime_task_dir,
                snapshot_dir,
                tui_export_dir,
                tui_state_dir,
                session_catalog_path,
                permission_record_dir,
            )
            with patch(
                "tui_gateway.state_paths.importlib.import_module",
                side_effect=ModuleNotFoundError("raygent state paths unavailable"),
            ):
                for resolver in resolvers:
                    with self.subTest(resolver=resolver.__name__):
                        with self.assertRaisesRegex(
                            StatePathServiceUnavailable,
                            "external state-path service is unavailable",
                        ):
                            resolver(workspace_root)

            self.assertFalse((workspace_root / ".raygent").exists())

    def test_workspace_local_kernel_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            workspace_root = Path(raw).resolve()
            fake_module = SimpleNamespace(
                workspace_state_root=lambda root: root / ".raygent" / "state"
            )
            with patch(
                "tui_gateway.state_paths.importlib.import_module",
                return_value=fake_module,
            ):
                with self.assertRaisesRegex(
                    StatePathServiceUnavailable,
                    "returned a workspace-local path",
                ):
                    workspace_state_root(workspace_root)

            self.assertFalse((workspace_root / ".raygent").exists())


if __name__ == "__main__":
    unittest.main()
