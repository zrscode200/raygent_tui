"""RTUIH-015A session recovery planner tests."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from tui_gateway.session_catalog import new_catalog_record
from tui_gateway.session_recovery import plan_session_recovery


class SessionRecoveryPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._state_tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.dict(os.environ, {"RAYGENT_STATE_DIR": self._state_tmp.name})
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._state_tmp.cleanup()

    def test_plans_recoverable_preset_session_from_workspace_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "session-1",
                (
                    _message_entry("m1", "session-1", "user", "hello"),
                    _message_entry(
                        "m2",
                        "session-1",
                        "assistant",
                        "answer",
                        parent_entry_id="m1",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            record = new_catalog_record(
                session_id="session-1",
                model="deepseek-v4-flash",
                provider_profile="deepseek",
                runtime_profile={
                    "preset": "long_running_task",
                    "preset_capabilities": ["transcripts", "recovery"],
                    "preset_overlays": ["task_output", "recovery"],
                    "tools": "none",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertTrue(plan.recoverable)
            self.assertEqual(plan.status, "recoverable_with_warnings")
            self.assertEqual(payload["session_id"], "session-1")
            self.assertEqual(payload["create_params"]["model"], "deepseek-v4-flash")
            self.assertEqual(payload["create_params"]["provider_profile"], "deepseek")
            self.assertEqual(payload["create_params"]["preset"], "durable_session")
            self.assertEqual(
                payload["create_params"]["overlays"],
                ["task_output", "session_index"],
            )
            self.assertIn(
                "legacy preset long_running_task mapped to durable_session",
                plan.warnings,
            )
            self.assertTrue(payload["transcript"]["available"])
            self.assertEqual(payload["transcript"]["message_count"], 2)
            self.assertTrue(payload["transcript"]["runtime_session_id_present"])
            self.assertTrue(payload["transcript"]["path_present"])
            self.assertNotIn(str(root), str(payload))

    def test_legacy_full_developer_catalog_session_recovers_with_acks(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "full-dev-session",
                (_message_entry("m1", "full-dev-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="full-dev-session",
                model="raygent-gateway-fake",
                provider_profile="custom",
                runtime_profile={
                    "preset": "full_developer",
                    "preset_capabilities": ["project_tools", "shell"],
                    "preset_options": {"allow_shell": True},
                    "tools": "project",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertTrue(plan.recoverable)
            self.assertEqual(plan.status, "recoverable_with_warnings")
            self.assertEqual(payload["create_params"]["preset"], "developer")
            self.assertEqual(
                payload["create_params"]["preset_options"],
                {
                    "acknowledgements": {
                        "agents": True,
                        "filesystem_mutation": True,
                        "mcp": True,
                        "shell": True,
                        "worktree": True,
                    }
                },
            )
            self.assertIn(
                "legacy preset full_developer mapped to developer",
                plan.warnings,
            )
            self.assertIn(
                "developer recovery requires the permission bridge and explicit safety acknowledgement",
                plan.warnings,
            )

    def test_missing_transcript_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            record = new_catalog_record(
                session_id="missing-session",
                model="raygent-gateway-fake",
                runtime_profile={"preset": "chat"},
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=raw))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "missing_transcript")
            self.assertFalse(plan.payload()["transcript"]["available"])

    def test_missing_transcript_status_is_not_overridden_by_provider_warning(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            record = new_catalog_record(
                session_id="missing-custom-session",
                model="custom-model",
                provider_profile="custom",
                runtime_profile={"preset": "chat"},
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=raw))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "missing_transcript")
            self.assertIn(
                "custom provider profile cannot be recovered",
                " ".join(plan.warnings),
            )

    def test_corrupt_transcript_warning_is_bounded_and_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = root / ".raygent" / "transcripts" / "corrupt-session.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("{not-json token=secret /tmp/raw-path\n", encoding="utf-8")
            record = new_catalog_record(
                session_id="corrupt-session",
                model="raygent-gateway-fake",
                runtime_profile={"preset": "chat"},
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unreadable_transcript")
            rendered = str(plan.payload())
            self.assertIn("[path]", rendered)
            self.assertNotIn("token=secret", rendered)
            self.assertNotIn("/tmp/raw-path", rendered)

    def test_custom_provider_profile_blocks_non_fake_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "custom-session",
                (_message_entry("m1", "custom-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="custom-session",
                model="custom-model",
                provider_profile="custom",
                runtime_profile={"preset": "chat"},
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn(
                "custom provider profile cannot be recovered",
                " ".join(plan.warnings),
            )

    def test_custom_provider_profile_allows_fake_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "fake-custom-session",
                (_message_entry("m1", "fake-custom-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="fake-custom-session",
                model="raygent-gateway-fake",
                provider_profile="custom",
                runtime_profile={"preset": "chat"},
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertTrue(plan.recoverable)
            self.assertEqual(plan.status, "recoverable")

    def test_manual_runtime_profile_is_reconstructed_without_session_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "manual-session",
                (_message_entry("m1", "manual-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="manual-session",
                model="raygent-gateway-fake",
                runtime_profile={
                    "context": "project",
                    "enable_bash": False,
                    "permission_mode": "default",
                    "tools": "file",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertTrue(plan.recoverable)
            self.assertEqual(
                payload["create_params"]["runtime_profile"],
                {
                    "context": "project",
                    "enable_bash": False,
                    "permission_mode": "default",
                    "tools": "file",
                },
            )


def _write_transcript(
    root: Path,
    session_id: str,
    entries: tuple[dict[str, Any], ...],
) -> None:
    path = root / ".raygent" / "transcripts" / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "".join(json.dumps(entry, sort_keys=True) + "\n" for entry in entries),
        encoding="utf-8",
    )


def _message_entry(
    entry_id: str,
    session_id: str,
    role: str,
    content: str,
    *,
    parent_entry_id: str | None = None,
    runtime_session_id: str | None = None,
) -> dict[str, Any]:
    return {
        "agent_id": None,
        "created_at": 1.0,
        "cwd": None,
        "entry_id": entry_id,
        "is_sidechain": False,
        "logical_parent_entry_id": None,
        "message": {"content": content, "role": role},
        "parent_entry_id": parent_entry_id,
        "runtime_session_id": runtime_session_id,
        "session_id": session_id,
        "type": "message",
        "version": None,
    }


if __name__ == "__main__":
    unittest.main()
