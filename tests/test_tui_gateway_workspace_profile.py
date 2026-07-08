from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tui_gateway.workspace_profile import resolve_workspace_profile


class WorkspaceProfileTests(unittest.TestCase):
    def test_missing_profile_returns_safe_empty_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / ".git").mkdir()
            profile = resolve_workspace_profile(root)

        self.assertTrue(profile.valid)
        self.assertFalse(profile.config_present)
        self.assertEqual(profile.session_defaults, {})
        self.assertEqual(profile.instruction_files, ())
        self.assertEqual(profile.payload()["valid"], True)

    def test_invalid_workspace_cwd_error_does_not_expose_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            missing = Path(raw) / "missing-workspace"
            profile = resolve_workspace_profile(missing)

        self.assertFalse(profile.valid)
        self.assertIn("workspace cwd is not a directory", profile.errors)
        self.assertNotIn(str(missing), str(profile.payload()))

    def test_workspace_profile_read_error_does_not_expose_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            config = root / ".raygent" / "project.toml"
            config.parent.mkdir(parents=True)
            config.write_text("[session]\npreset = \"chat\"\n", encoding="utf-8")
            with patch.object(
                Path,
                "read_text",
                side_effect=OSError(f"denied while reading {config}"),
            ):
                profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn("could not read workspace profile: OSError", profile.errors)
        self.assertNotIn(str(config), str(profile.payload()))

    def test_valid_preset_profile_resolves_session_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [workspace]
                name = "Clean Space"

                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"
                preset = "long_running_task"
                overlays = ["task_output", "recovery"]
                """,
            )
            (root / "AGENTS.md").write_text("project instructions\n", encoding="utf-8")
            nested = root / "subdir"
            nested.mkdir()
            profile = resolve_workspace_profile(nested)

        self.assertTrue(profile.valid, profile.errors)
        self.assertEqual(profile.name, "Clean Space")
        self.assertEqual(
            profile.session_defaults,
            {
                "model": "deepseek-v4-pro",
                "overlays": ["task_output", "session_index"],
                "preset": "durable_session",
                "provider_profile": "deepseek",
            },
        )
        self.assertIn(
            "legacy preset long_running_task mapped to durable_session",
            profile.warnings,
        )
        self.assertIn(
            "legacy overlay recovery mapped to session_index",
            profile.warnings,
        )
        self.assertEqual(profile.instruction_files, ("AGENTS.md",))
        self.assertEqual(profile.payload()["config_relpath"], ".raygent/project.toml")

    def test_full_agent_session_shorthand_stays_invalid_without_preset_spec(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                preset = "full_agent"
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertEqual(profile.session_defaults, {})
        self.assertIn(
            "session.preset must be one of: chat, developer, durable_session, minimal",
            profile.errors,
        )

    def test_structured_preset_spec_resolves_full_agent_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"

                [preset]
                base = "full_agent"
                overlays = ["session_index"]
                prompt_fragment = "Persist useful local facts."
                disable_prompt_fragment = true
                enable_session_index = false
                enable_runtime_events = false
                enable_runtime_tasks = false
                enable_compaction = false

                [preset.acknowledgements]
                full_agent = true
                filesystem_mutation = true
                shell = true
                agents = true
                mcp = true
                worktree = true
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertTrue(profile.valid, profile.errors)
        self.assertEqual(profile.session_defaults["provider_profile"], "deepseek")
        self.assertEqual(profile.session_defaults["model"], "deepseek-v4-pro")
        self.assertEqual(profile.session_defaults["preset"], "full_agent")
        self.assertEqual(profile.session_defaults["overlays"], ["session_index"])
        preset_options = profile.session_defaults["preset_options"]
        self.assertEqual(
            preset_options["acknowledgements"],
            {
                "agents": True,
                "filesystem_mutation": True,
                "full_agent": True,
                "mcp": True,
                "shell": True,
                "worktree": True,
            },
        )
        self.assertEqual(preset_options["prompt_fragment"], "Persist useful local facts.")
        self.assertTrue(preset_options["disable_prompt_fragment"])
        self.assertFalse(preset_options["enable_session_index"])
        self.assertFalse(preset_options["enable_runtime_events"])
        self.assertFalse(preset_options["enable_runtime_tasks"])
        self.assertFalse(preset_options["enable_compaction"])

        public_defaults = profile.payload()["session_defaults"]
        public_options = public_defaults["preset_options"]
        self.assertTrue(public_options["prompt_fragment_present"])
        self.assertFalse(public_options["enable_runtime_tasks"])
        self.assertNotIn("prompt_fragment", public_options)
        self.assertNotIn("Persist useful local facts", str(profile.payload()))

    def test_structured_preset_spec_surfaces_kernel_validation_issues(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [preset]
                base = "minimal"
                overlays = ["bash"]
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertEqual(profile.session_defaults, {})
        self.assertIn(
            "preset spec: bash requires acknowledgements.shell=True",
            profile.errors,
        )

    def test_empty_structured_preset_spec_surfaces_kernel_validation_issue(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [preset]
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertEqual(profile.session_defaults, {})
        self.assertIn("preset spec: base must be a preset name", profile.errors)

    def test_structured_preset_spec_rejects_runtime_and_session_preset_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                preset = "chat"
                overlays = ["session_index"]

                [preset]
                base = "minimal"

                [runtime]
                tools = "file"
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn(
            "workspace profile cannot combine [preset] with session.preset",
            profile.errors,
        )
        self.assertIn(
            "workspace profile cannot combine [preset] with session.overlays",
            profile.errors,
        )
        self.assertIn(
            "workspace profile cannot combine [preset] with manual runtime defaults",
            profile.errors,
        )

    def test_valid_capability_profile_resolves_safe_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills", ".claude/skills"]

                [agents]
                enabled = true
                directories = [".raygent/agents"]
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertTrue(profile.valid, profile.errors)
        self.assertEqual(
            profile.capability_defaults,
            {
                "agents": {
                    "directories": [".raygent/agents"],
                    "enabled": True,
                },
                "skills": {
                    "directories": [".raygent/skills", ".claude/skills"],
                    "enabled": True,
                },
            },
        )
        self.assertEqual(profile.payload()["capability_defaults"], profile.capability_defaults)

    def test_valid_manual_runtime_profile_resolves_nested_runtime_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                provider_profile = "openai"
                model = "gpt-5.5"

                [runtime]
                tools = "project"
                context = "project"
                permission_mode = "plan"
                enable_bash = true
                enable_goal_runtime = true
                goal_runtime_install_on_create = true
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertTrue(profile.valid, profile.errors)
        self.assertEqual(
            profile.session_defaults,
            {
                "model": "gpt-5.5",
                "provider_profile": "openai",
                "runtime_profile": {
                    "context": "project",
                    "enable_bash": True,
                    "enable_goal_runtime": True,
                    "goal_runtime_install_on_create": True,
                    "permission_mode": "plan",
                    "tools": "project",
                },
            },
        )
        self.assertIn(
            "workspace profile enables Raygent tools for new sessions",
            profile.warnings,
        )

    def test_preset_and_manual_runtime_conflict_is_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                preset = "chat"

                [runtime]
                context = "project"
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn(
            "workspace profile cannot combine session.preset with manual runtime defaults",
            profile.errors,
        )

    def test_unsupported_keys_are_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                temperature = 0.2
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn("session contains unsupported key: temperature", profile.errors)

    def test_overlays_require_preset(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                overlays = ["recovery"]
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn("session.overlays requires session.preset", profile.errors)

    def test_secret_like_fields_and_values_are_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                api_key = "sk-123456789"
                model = "sk-abcdefgh"
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn("profile.session.api_key looks like a secret field", profile.errors)
        self.assertIn("profile.session.api_key looks like a secret value", profile.errors)
        self.assertIn("profile.session.model looks like a secret value", profile.errors)

    def test_capability_directories_must_stay_relative(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [skills]
                enabled = true
                directories = ["/tmp/skills", "../secrets"]
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertFalse(profile.valid)
        self.assertIn("skills.directories[0] must stay inside the workspace", profile.errors)
        self.assertIn("skills.directories[1] must stay inside the workspace", profile.errors)

    def test_instruction_file_presence_detects_local_files_and_rule_dir(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / ".git").mkdir()
            (root / "AGENTS.md").write_text("rules\n", encoding="utf-8")
            (root / "CLAUDE.local.md").write_text("local\n", encoding="utf-8")
            (root / ".claude" / "rules").mkdir(parents=True)
            nested = root / "nested"
            nested.mkdir()

            profile = resolve_workspace_profile(nested)

        self.assertTrue(profile.valid)
        self.assertEqual(
            profile.instruction_files,
            ("AGENTS.md", "CLAUDE.local.md", ".claude/rules"),
        )

    def test_legacy_full_developer_workspace_default_maps_to_developer_with_acks(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [session]
                preset = "full_developer"
                """,
            )
            profile = resolve_workspace_profile(root)

        self.assertTrue(profile.valid, profile.errors)
        self.assertEqual(profile.session_defaults["preset"], "developer")
        self.assertEqual(
            profile.session_defaults["preset_options"],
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
            profile.warnings,
        )


def _write_profile(root: Path, text: str) -> None:
    profile_dir = root / ".raygent"
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "project.toml").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
