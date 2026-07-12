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
from tui_gateway.session_recovery import (
    catalog_recovery_metadata_supported,
    plan_session_recovery,
)
from tui_gateway.state_paths import transcript_dir


class SessionRecoveryPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._state_tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.dict(os.environ, {"RAYGENT_STATE_DIR": self._state_tmp.name})
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._state_tmp.cleanup()

    def test_plans_recoverable_current_preset_session_from_external_transcript(self) -> None:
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
                    **_preset_runtime_profile("durable_session"),
                    "preset_capabilities": ["transcripts", "recovery"],
                    "preset_overlays": ["task_output", "session_index"],
                    "tools": "none",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertTrue(plan.recoverable)
            self.assertEqual(plan.status, "recoverable")
            self.assertEqual(payload["session_id"], "session-1")
            self.assertEqual(payload["create_params"]["model"], "deepseek-v4-flash")
            self.assertEqual(payload["create_params"]["provider_profile"], "deepseek")
            self.assertEqual(payload["create_params"]["preset"], "durable_session")
            self.assertEqual(
                payload["create_params"]["overlays"],
                ["task_output", "session_index"],
            )
            self.assertEqual(plan.warnings, ())
            self.assertTrue(payload["transcript"]["available"])
            self.assertEqual(payload["transcript"]["message_count"], 2)
            self.assertTrue(payload["transcript"]["runtime_session_id_present"])
            self.assertTrue(payload["transcript"]["path_present"])
            self.assertNotIn(str(root), str(payload))

    def test_legacy_preset_name_is_not_recovered(self) -> None:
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
                    "preset_options": _preset_options(),
                    "preset_snapshot_version": 1,
                    "tools": "project",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertNotIn("preset", payload["create_params"])
            self.assertIn("cannot be recovered", " ".join(plan.warnings))

    def test_missing_transcript_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            record = new_catalog_record(
                session_id="missing-session",
                model="raygent-gateway-fake",
                runtime_profile=_preset_runtime_profile("chat"),
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=raw))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "missing_transcript")
            self.assertFalse(plan.payload()["transcript"]["available"])

    def test_unversioned_catalog_row_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "old-session",
                (_message_entry("m1", "old-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="old-session",
                model="raygent-gateway-fake",
                runtime_profile=_preset_runtime_profile("chat"),
                creation_snapshot_version=0,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("creation snapshot version", " ".join(plan.warnings))

    def test_incomplete_preset_snapshot_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "incomplete-session",
                (_message_entry("m1", "incomplete-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="incomplete-session",
                model="raygent-gateway-fake",
                runtime_profile={
                    "preset": "chat",
                    "preset_options": {"enable_compaction": True},
                    "preset_snapshot_version": 1,
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("snapshot is incomplete", " ".join(plan.warnings))

    def test_full_agent_requires_complete_acknowledgement_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "partial-full-agent",
                (_message_entry("m1", "partial-full-agent", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("full_agent")
            runtime_profile["preset_options"]["acknowledgements"] = {"shell": True}
            record = new_catalog_record(
                session_id="partial-full-agent",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("acknowledgement snapshot", " ".join(plan.warnings))

    def test_developer_shell_requires_filesystem_acknowledgement(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "partial-developer",
                (_message_entry("m1", "partial-developer", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("developer")
            runtime_profile["preset_options"]["acknowledgements"] = {"shell": True}
            record = new_catalog_record(
                session_id="partial-developer",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("acknowledgement snapshot", " ".join(plan.warnings))

    def test_non_privileged_preset_rejects_acknowledgement_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "acknowledged-chat",
                (_message_entry("m1", "acknowledged-chat", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("chat")
            runtime_profile["preset_options"]["acknowledgements"] = {
                "filesystem_mutation": True
            }
            record = new_catalog_record(
                session_id="acknowledged-chat",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("acknowledgement snapshot", " ".join(plan.warnings))

    def test_malformed_or_unknown_overlay_snapshot_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "bad-overlays",
                (_message_entry("m1", "bad-overlays", "user", "hello"),),
            )
            for overlays in (
                ["events", 7],
                ["events", "events"],
                ["unknown"],
                "events",
            ):
                with self.subTest(overlays=overlays):
                    runtime_profile = _preset_runtime_profile("durable_session")
                    runtime_profile["preset_overlays"] = overlays
                    record = new_catalog_record(
                        session_id="bad-overlays",
                        model="raygent-gateway-fake",
                        runtime_profile=runtime_profile,
                    )

                    plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

                    self.assertFalse(plan.recoverable)
                    self.assertEqual(plan.status, "unsupported_catalog")
                    self.assertIn("overlay snapshot is incomplete", " ".join(plan.warnings))

    def test_safe_memory_option_round_trips_without_physical_paths(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "memory-session",
                (_message_entry("m1", "memory-session", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("full_agent")
            runtime_profile["preset_options"][
                "acknowledgements"
            ] = _full_agent_acknowledgements()
            runtime_profile["preset_options"]["memory_dir"] = "memory/agent"
            record = new_catalog_record(
                session_id="memory-session",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertTrue(plan.recoverable)
            self.assertEqual(
                plan.create_params["preset_options"]["memory_dir"],
                "memory/agent",
            )
            self.assertNotIn(str(root), str(plan.payload()))

    def test_memory_option_is_rejected_outside_full_agent(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "chat-memory-session",
                (_message_entry("m1", "chat-memory-session", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("chat")
            runtime_profile["preset_options"]["memory_dir"] = "memory/chat"
            record = new_catalog_record(
                session_id="chat-memory-session",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("only replayable for full_agent", " ".join(plan.warnings))

    def test_prompt_fragment_snapshot_blocks_recovery_without_persisting_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "prompt-session",
                (_message_entry("m1", "prompt-session", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("chat")
            runtime_profile["preset_options"]["prompt_fragment_present"] = True
            record = new_catalog_record(
                session_id="prompt-session",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("prompt fragment", " ".join(plan.warnings))
            self.assertNotIn("prompt_fragment", plan.create_params["preset_options"])
            self.assertNotIn(
                "prompt_fragment_present",
                plan.create_params["preset_options"],
            )

    def test_missing_transcript_status_is_not_overridden_by_provider_warning(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            record = new_catalog_record(
                session_id="missing-custom-session",
                model="custom-model",
                provider_profile="custom",
                runtime_profile=_preset_runtime_profile("chat"),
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
            path = transcript_dir(root) / "corrupt-session.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("{not-json token=secret /tmp/raw-path\n", encoding="utf-8")
            record = new_catalog_record(
                session_id="corrupt-session",
                model="raygent-gateway-fake",
                runtime_profile=_preset_runtime_profile("chat"),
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
                runtime_profile=_preset_runtime_profile("chat"),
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
                runtime_profile=_preset_runtime_profile("chat"),
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertTrue(plan.recoverable)
            self.assertEqual(plan.status, "recoverable")

    def test_minimal_preset_is_not_advertised_as_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "minimal-session",
                (_message_entry("m1", "minimal-session", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="minimal-session",
                model="raygent-gateway-fake",
                runtime_profile=_preset_runtime_profile("minimal"),
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertFalse(catalog_recovery_metadata_supported(record))
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("durable transcript contract", " ".join(plan.warnings))

    def test_complete_manual_runtime_profile_is_not_advertised_as_recoverable(self) -> None:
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
                    "enable_goal_runtime": False,
                    "goal_runtime_install_on_create": False,
                    "permission_mode": "default",
                    "tools": "file",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))
            payload = plan.payload()

            self.assertFalse(plan.recoverable)
            self.assertFalse(catalog_recovery_metadata_supported(record))
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertNotIn("runtime_profile", payload["create_params"])
            self.assertIn(
                "durable transcript contract",
                " ".join(plan.warnings),
            )

    def test_invalid_manual_runtime_profiles_are_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "invalid-manual-session",
                (_message_entry("m1", "invalid-manual-session", "user", "hello"),),
            )
            base_profile = {
                "context": "project",
                "enable_bash": False,
                "enable_goal_runtime": False,
                "goal_runtime_install_on_create": False,
                "permission_mode": "default",
                "tools": "file",
            }
            invalid_updates = (
                {"context": "invalid"},
                {"permission_mode": "bypassPermissions"},
                {"enable_bash": True, "tools": "file"},
                {
                    "enable_goal_runtime": False,
                    "goal_runtime_install_on_create": True,
                },
            )
            for updates in invalid_updates:
                with self.subTest(updates=updates):
                    runtime_profile = {**base_profile, **updates}
                    record = new_catalog_record(
                        session_id="invalid-manual-session",
                        model="raygent-gateway-fake",
                        runtime_profile=runtime_profile,
                    )

                    plan = asyncio.run(
                        plan_session_recovery(record, workspace_root=root)
                    )

                    self.assertFalse(plan.recoverable)
                    self.assertFalse(catalog_recovery_metadata_supported(record))
                    self.assertEqual(plan.status, "unsupported_catalog")
                    self.assertIn("manual runtime snapshot", " ".join(plan.warnings))

    def test_incomplete_manual_runtime_snapshot_is_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "manual-incomplete",
                (_message_entry("m1", "manual-incomplete", "user", "hello"),),
            )
            record = new_catalog_record(
                session_id="manual-incomplete",
                model="raygent-gateway-fake",
                runtime_profile={
                    "context": "project",
                    "enable_bash": False,
                    "permission_mode": "default",
                    "tools": "file",
                },
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("manual runtime snapshot is incomplete", " ".join(plan.warnings))

    def test_missing_prompt_presence_flag_makes_preset_snapshot_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "missing-prompt-flag",
                (_message_entry("m1", "missing-prompt-flag", "user", "hello"),),
            )
            runtime_profile = _preset_runtime_profile("chat")
            del runtime_profile["preset_options"]["prompt_fragment_present"]
            record = new_catalog_record(
                session_id="missing-prompt-flag",
                model="raygent-gateway-fake",
                runtime_profile=runtime_profile,
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "unsupported_catalog")
            self.assertIn("preset snapshot is incomplete", " ".join(plan.warnings))

    def test_repo_local_transcript_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            legacy_path = root / ".raygent" / "transcripts" / "legacy-session.jsonl"
            legacy_path.parent.mkdir(parents=True)
            legacy_path.write_text(
                json.dumps(_message_entry("m1", "legacy-session", "user", "hello"))
                + "\n",
                encoding="utf-8",
            )
            record = new_catalog_record(
                session_id="legacy-session",
                model="raygent-gateway-fake",
                runtime_profile=_preset_runtime_profile("chat"),
            )

            plan = asyncio.run(plan_session_recovery(record, workspace_root=root))

            self.assertFalse(plan.recoverable)
            self.assertEqual(plan.status, "missing_transcript")
            self.assertTrue(legacy_path.exists())


def _write_transcript(
    root: Path,
    session_id: str,
    entries: tuple[dict[str, Any], ...],
) -> None:
    path = transcript_dir(root) / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "".join(json.dumps(entry, sort_keys=True) + "\n" for entry in entries),
        encoding="utf-8",
    )


def _preset_runtime_profile(preset: str) -> dict[str, Any]:
    return {
        "preset": preset,
        "preset_options": _preset_options(),
        "preset_snapshot_version": 1,
    }


def _preset_options() -> dict[str, Any]:
    return {
        "disable_prompt_fragment": False,
        "enable_compaction": True,
        "enable_runtime_events": True,
        "enable_session_index": True,
        "enable_runtime_tasks": True,
        "prompt_fragment_present": False,
    }


def _full_agent_acknowledgements() -> dict[str, bool]:
    return {
        "agents": True,
        "filesystem_mutation": True,
        "full_agent": True,
        "mcp": True,
        "shell": True,
        "worktree": True,
    }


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
