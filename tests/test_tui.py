from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from textual.widgets import DataTable, Input, ListView, Static

from raygent_tui.adapters.sdk import SDKSessionAdapter
from raygent_tui.adapters.sdk import RaygentSDKUnavailableError
from raygent_tui.live_sdk import LiveSDKLaunchConfig
from raygent_tui.tui import ControlApp, RaygentTuiApp
from raygent_tui.views.control import ControlScreen
from raygent_tui.views.home import HomeScreen
from raygent_tui.views.live_sdk import LiveSDKScreen
from raygent_tui.views.review import ReviewScreen


def _write_jsonl(path: Path, entries: tuple[dict[str, object], ...]) -> None:
    path.write_text(
        "\n".join(json.dumps(entry, sort_keys=True) for entry in entries),
        encoding="utf-8",
    )


class _ControlFakeSDKSession:
    session_id = "control-live-test"

    async def run(self, prompt: str, *, callbacks: object | None = None):
        for event in (
            {
                "type": "assistant",
                "session_id": self.session_id,
                "message": {"role": "assistant", "content": f"reply to {prompt}"},
                "created_at": 1.0,
            },
            {
                "type": "result",
                "subtype": "success",
                "session_id": self.session_id,
                "result": "done",
                "created_at": 2.0,
            },
        ):
            on_message = getattr(callbacks, "on_message", None)
            if callable(on_message):
                on_message(event)
            yield event


class _ControlFakeAttachedSession:
    session_id = "control-live-test"
    output_dir = "/tmp/control-live-output"
    transcript_path = "/tmp/control-live-transcript.jsonl"
    cwd = "/workspace/repo"
    tool_profile = "none"
    context_profile = "none"
    factory_mode = "RaygentFactory"
    is_closed = False

    def __init__(self) -> None:
        self.run_prompts: list[str] = []

    async def run_prompt(
        self,
        prompt: str,
        *,
        callbacks: object | None = None,
        session_id: str | None = None,
        label: str | None = None,
        warnings: tuple[str, ...] = (),
    ) -> SDKSessionAdapter:
        self.run_prompts.append(prompt)
        return await SDKSessionAdapter.run_prompt(
            _ControlFakeSDKSession(),
            prompt,
            callbacks=callbacks,
            session_id=session_id or self.session_id,
            label=label,
            warnings=warnings,
        )

    async def close(self, **kwargs: object) -> bool:
        self.is_closed = True
        return True


class TuiAppTests(unittest.TestCase):
    def test_app_creates_home_screen_with_sessions(self) -> None:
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
                            "label": "Test Session",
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

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, HomeScreen)
                    table = screen.query_one("#sessions", DataTable)
                    self.assertEqual(table.row_count, 1)

            asyncio.run(_run())

    def test_app_home_screen_shows_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, HomeScreen)
                    table = screen.query_one("#sessions", DataTable)
                    self.assertEqual(table.row_count, 0)

            asyncio.run(_run())

    def test_control_app_creates_static_control_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-1",
                        "created_at": 1.0,
                        "label": "Control Test",
                        "cwd": "/work/raygent_TUI",
                        "mode": "deepseek/deepseek-v4-flash",
                    },
                    {
                        "type": "message",
                        "entry_id": "msg",
                        "session_id": "sess-1",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "build shell"},
                    },
                ),
            )
            state_path = root / "control-state.json"

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, ControlScreen)
                    self.assertIsNotNone(screen.query_one("#control-session-rail"))
                    self.assertIsNotNone(screen.query_one("#control-main"))
                    self.assertIsNotNone(screen.query_one("#control-inspector"))
                    self.assertIsNotNone(screen.query_one("#control-composer", Input))
                    repo_headers = [str(item.render()) for item in screen.query(".control-repo-header")]
                    session_rows = [
                        str(item.content) for item in screen.query(".control-session-row")
                    ]
                    rendered_rows = "\n".join((*repo_headers, *session_rows))
                    self.assertIn("Repo: raygent_TUI (/work/raygent_TUI)", rendered_rows)
                    self.assertIn("Control Test", rendered_rows)
                    self.assertIn("build shell", rendered_rows)

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["selected_repo"], "/work/raygent_TUI")
            self.assertEqual(saved["selected_session_id"], "sess-1")
            self.assertTrue(saved["inspector_open"])

    def test_control_shell_keeps_event_log_out_of_main_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-1",
                        "created_at": 1.0,
                        "label": "Boundary Test",
                        "cwd": "/work/repo",
                        "mode": "default",
                    },
                    {
                        "type": "message",
                        "entry_id": "msg",
                        "session_id": "sess-1",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "check boundary"},
                    },
                ),
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(root / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    session_list = screen.query_one("#control-session-rail-list", ListView)
                    title = screen.query_one("#control-title", Static)
                    tabs = screen.query_one("#control-tabs", Static)
                    conversation = screen.query_one("#control-conversation")

                    self.assertGreaterEqual(len(session_list.children), 1)
                    self.assertIn("Raygent Control Console", str(title.render()))
                    self.assertIn("Events", str(tabs.render()))
                    self.assertIn("Agent Loop", str(tabs.render()))
                    self.assertIn("Permissions", str(tabs.render()))
                    self.assertNotIn("event log", str(conversation.render()))

            asyncio.run(_run())

    def test_control_shell_handles_empty_session_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            async def _run() -> None:
                app = ControlApp(tmpdir, state_path=str(Path(tmpdir) / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    session_list = screen.query_one("#control-session-rail-list", ListView)
                    status = screen.query_one("#control-session-rail-status", Static)

                    self.assertEqual(len(session_list.children), 0)
                    self.assertIn("No sessions found", str(status.render()))

            asyncio.run(_run())

    def test_control_shell_groups_sessions_by_repo_and_latest_use(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "old-a.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "old-meta",
                        "session_id": "sess-old",
                        "created_at": 1.0,
                        "label": "Old A",
                        "cwd": "/workspace/repo-a",
                        "mode": "openai/gpt-5.5",
                    },
                    {
                        "type": "message",
                        "entry_id": "old-msg",
                        "session_id": "sess-old",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "older prompt"},
                    },
                ),
            )
            _write_jsonl(
                root / "new-a.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "new-meta",
                        "session_id": "sess-new",
                        "created_at": 5.0,
                        "label": "New A",
                        "cwd": "/workspace/repo-a",
                        "mode": "anthropic/claude",
                    },
                    {
                        "type": "message",
                        "entry_id": "new-msg",
                        "session_id": "sess-new",
                        "created_at": 6.0,
                        "message": {"role": "user", "content": "newer prompt"},
                    },
                ),
            )
            _write_jsonl(
                root / "repo-b.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "b-meta",
                        "session_id": "sess-b",
                        "created_at": 3.0,
                        "label": "Repo B",
                        "cwd": "/workspace/repo-b",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "b-msg",
                        "session_id": "sess-b",
                        "created_at": 4.0,
                        "message": {"role": "user", "content": "middle prompt"},
                    },
                ),
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(root / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    rows = [
                        str(item.render())
                        for item in app.screen.query(
                            ".control-repo-header"
                        )
                    ]
                    rows.extend(
                        str(item.content)
                        for item in app.screen.query(".control-session-row")
                    )

                    rendered = "\n".join(rows)
                    repo_a = "Repo: repo-a (/workspace/repo-a)"
                    repo_b = "Repo: repo-b (/workspace/repo-b)"
                    self.assertIn(repo_a, rendered)
                    self.assertIn(repo_b, rendered)
                    self.assertLess(rows.index(repo_a), rows.index(repo_b))
                    self.assertLess(rendered.index("New A"), rendered.index("Old A"))
                    self.assertIn("newer prompt", rendered)
                    self.assertIn("anthropic/claude", rendered)

            asyncio.run(_run())

    def test_control_shell_keeps_same_basename_repos_separate(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "api-one.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "one-meta",
                        "session_id": "sess-one",
                        "created_at": 1.0,
                        "label": "API One",
                        "cwd": "/workspace/one/api",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "one-msg",
                        "session_id": "sess-one",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "one"},
                    },
                ),
            )
            _write_jsonl(
                root / "api-two.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "two-meta",
                        "session_id": "sess-two",
                        "created_at": 3.0,
                        "label": "API Two",
                        "cwd": "/workspace/two/api",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "two-msg",
                        "session_id": "sess-two",
                        "created_at": 4.0,
                        "message": {"role": "user", "content": "two"},
                    },
                ),
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(root / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    headers = [
                        str(item.render())
                        for item in app.screen.query(".control-repo-header")
                    ]
                    self.assertEqual(
                        headers,
                        [
                            "Repo: api (/workspace/two/api)",
                            "Repo: api (/workspace/one/api)",
                        ],
                    )

            asyncio.run(_run())

    def test_control_shell_restores_ui_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "first.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "first-meta",
                        "session_id": "sess-first",
                        "created_at": 1.0,
                        "label": "First",
                        "cwd": "/workspace/repo-a",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "first-msg",
                        "session_id": "sess-first",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "first"},
                    },
                ),
            )
            _write_jsonl(
                root / "second.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "second-meta",
                        "session_id": "sess-second",
                        "created_at": 3.0,
                        "label": "Second",
                        "cwd": "/workspace/repo-b",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "second-msg",
                        "session_id": "sess-second",
                        "created_at": 4.0,
                        "message": {"role": "user", "content": "second"},
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo-a",
                        "selected_session_id": "sess-first",
                        "inspector_open": False,
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    session_list = screen.query_one("#control-session-rail-list", ListView)
                    tabs = screen.query_one("#control-tabs", Static)
                    composer = screen.query_one("#control-composer", Input)

                    self.assertEqual(session_list.index, 3)
                    self.assertIn("Inspector closed", str(tabs.render()))
                    self.assertIn("deepseek", composer.placeholder)

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["selected_repo"], "/workspace/repo-a")
            self.assertEqual(saved["selected_session_id"], "sess-first")
            self.assertFalse(saved["inspector_open"])
            self.assertEqual(saved["preferred_provider"], "deepseek")

    def test_control_shell_exposes_model_settings_and_command_palette(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-settings",
                        "created_at": 1.0,
                        "label": "Settings",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(root / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    model_settings = screen.query_one("#control-model-settings", Static)
                    palette = screen.query_one("#control-command-palette")
                    palette_status = screen.query_one(
                        "#control-command-palette-status", Static
                    )

                    self.assertIn("Model: Custom provider (custom)", str(model_settings.render()))
                    self.assertIn("Profiles: custom, deepseek, openai, anthropic", str(model_settings.render()))
                    self.assertIn("Command palette closed.", str(palette_status.render()))
                    self.assertTrue(await pilot.click("#control-command-palette-button"))
                    command_labels = [
                        str(button.label)
                        for button in screen.query("#control-command-palette Button")
                    ]
                    self.assertEqual(
                        command_labels,
                        [
                            "Model",
                            "Event Log",
                            "Sessions",
                            "Search",
                            "Export",
                            "Abort",
                            "Settings",
                        ],
                    )
                    self.assertTrue(await pilot.click("#control-command-sessions"))
                    palette_status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    self.assertIn("Selected command: Sessions", str(palette_status.render()))
                    self.assertTrue(await pilot.click("#control-model-button"))
                    self.assertIn("Provider factory: operator supplied", str(model_settings.render()))
                    self.assertTrue(await pilot.click("#control-command-event-log"))
                    events_panel = screen.query_one("#control-inspector-events", Static)
                    self.assertIn("Event log selected.", str(events_panel.render()))

            asyncio.run(_run())

    def test_control_shell_model_command_updates_metadata_only_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-model",
                        "created_at": 1.0,
                        "label": "Model",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            state_path = root / "state.json"

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    model_settings = screen.query_one("#control-model-settings", Static)

                    composer.value = "/model deepseek"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))

                    self.assertEqual(composer.value, "")
                    self.assertIn("deepseek", composer.placeholder)
                    rendered_settings = str(model_settings.render())
                    self.assertIn("Model: DeepSeek (deepseek)", rendered_settings)
                    self.assertIn("Default model: deepseek-v4-flash", rendered_settings)
                    self.assertIn(
                        "Provider factory: raygent_tui.providers.deepseek:build_provider",
                        rendered_settings,
                    )
                    self.assertIn("Credential: DEEPSEEK_API_KEY", rendered_settings)

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["preferred_provider"], "deepseek")

    def test_control_shell_discards_unknown_persisted_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-invalid-provider",
                        "created_at": 1.0,
                        "label": "Invalid Provider",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo",
                        "selected_session_id": "sess-invalid-provider",
                        "preferred_provider": "unknown-provider",
                    }
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    model_settings = screen.query_one("#control-model-settings", Static)

                    self.assertNotIn("unknown-provider", composer.placeholder)
                    self.assertIn(
                        "Model: Custom provider (custom)",
                        str(model_settings.render()),
                    )

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIsNone(saved["preferred_provider"])

    def test_control_shell_requires_provider_profile_before_live_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-no-provider",
                        "created_at": 1.0,
                        "label": "No Provider",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            created: list[LiveSDKLaunchConfig] = []

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                created.append(config)
                return _ControlFakeAttachedSession()

            async def _run() -> None:
                app = ControlApp(
                    str(root),
                    state_path=str(root / "state.json"),
                    live_session_factory=_factory,
                )
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    status = screen.query_one("#control-command-palette-status", Static)

                    composer.value = "start live"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertEqual(created, [])
                    self.assertIn("Select a provider profile", str(status.render()))

            asyncio.run(_run())

    def test_control_shell_requires_selected_repo_before_live_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps({"preferred_provider": "deepseek"}),
                encoding="utf-8",
            )
            created: list[LiveSDKLaunchConfig] = []

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                created.append(config)
                return _ControlFakeAttachedSession()

            async def _run() -> None:
                app = ControlApp(
                    str(root),
                    state_path=str(state_path),
                    live_session_factory=_factory,
                )
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    status = screen.query_one("#control-command-palette-status", Static)

                    composer.value = "start live"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertEqual(created, [])
                    self.assertIn("Select a repo session", str(status.render()))

            asyncio.run(_run())

    def test_control_shell_starts_live_sdk_screen_from_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live",
                        "created_at": 1.0,
                        "label": "Live",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo",
                        "selected_session_id": "sess-live",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            created: list[LiveSDKLaunchConfig] = []
            attached = _ControlFakeAttachedSession()

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                created.append(config)
                return attached

            async def _run() -> None:
                app = ControlApp(
                    str(root),
                    state_path=str(state_path),
                    live_session_factory=_factory,
                )
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)

                    composer.value = "run the agent"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)

                    self.assertIsInstance(app.screen, LiveSDKScreen)
                    self.assertEqual(composer.value, "")
                    self.assertEqual(len(created), 1)
                    config = created[0]
                    self.assertIsNone(config.provider)
                    self.assertIsNone(config.model)
                    self.assertEqual(config.provider_profile, "deepseek")
                    self.assertEqual(config.prompt, "run the agent")
                    self.assertEqual(str(config.cwd), "/workspace/repo")
                    self.assertEqual(config.tools, "none")
                    self.assertEqual(config.context, "none")
                    self.assertEqual(attached.run_prompts, ["run the agent"])

            asyncio.run(_run())

    def test_control_shell_reports_sdk_unavailable_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-sdk-missing",
                        "created_at": 1.0,
                        "label": "SDK Missing",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo",
                        "selected_session_id": "sess-sdk-missing",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                raise RaygentSDKUnavailableError("raygent_harness missing")

            async def _run() -> None:
                app = ControlApp(
                    str(root),
                    state_path=str(state_path),
                    live_session_factory=_factory,
                )
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    status = screen.query_one("#control-command-palette-status", Static)

                    composer.value = "run the agent"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertIn("raygent_harness missing", str(status.render()))

            asyncio.run(_run())

    def test_control_shell_forwards_guarded_tool_profile_with_permission_handler(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-tools",
                        "created_at": 1.0,
                        "label": "Tools",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo",
                        "selected_session_id": "sess-tools",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            created: list[LiveSDKLaunchConfig] = []
            responders: list[object | None] = []
            attached = _ControlFakeAttachedSession()

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                created.append(config)
                responders.append(permission_responder)
                return attached

            async def _run() -> None:
                app = ControlApp(
                    str(root),
                    state_path=str(state_path),
                    live_session_factory=_factory,
                )
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    composer = screen.query_one("#control-composer", Input)
                    tools = screen.query_one("#control-tools")
                    context = screen.query_one("#control-context")
                    permission_mode = screen.query_one("#control-permission-mode")

                    tools.value = "project"
                    context.value = "project"
                    permission_mode.value = "plan"
                    composer.value = "run with tools"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)

                    self.assertIsInstance(app.screen, LiveSDKScreen)
                    self.assertEqual(created[0].tools, "project")
                    self.assertEqual(created[0].context, "project")
                    self.assertEqual(created[0].permission_mode, "plan")
                    self.assertIsNotNone(responders[0])

            asyncio.run(_run())

    def test_control_shell_renders_conversation_and_activity_stream(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-activity",
                        "created_at": 1.0,
                        "label": "Activity",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "user",
                        "session_id": "sess-activity",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "build the UI"},
                    },
                    {
                        "type": "message",
                        "entry_id": "assistant",
                        "session_id": "sess-activity",
                        "created_at": 3.0,
                        "message": {"role": "assistant", "content": "I will plan first."},
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "tool",
                        "session_id": "sess-activity",
                        "created_at": 4.0,
                        "event": {
                            "type": "tool_call",
                            "name": "Read",
                            "input": "README.md",
                            "permission_decision": "allowed",
                            "duration": "12ms",
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "delta",
                        "session_id": "sess-activity",
                        "created_at": 4.5,
                        "event": {"type": "message_delta", "text": "raw token"},
                    },
                    {
                        "type": "compact_boundary",
                        "entry_id": "compact",
                        "session_id": "sess-activity",
                        "created_at": 5.0,
                        "boundary": {
                            "kind": "manual",
                            "summary": "visible plan summarized",
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "permission",
                        "session_id": "sess-activity",
                        "created_at": 6.0,
                        "event": {
                            "type": "permission_request",
                            "decision": "denied",
                        },
                    },
                ),
            )
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/repo",
                        "selected_session_id": "sess-activity",
                        "at_live_bottom": False,
                    }
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    conversation = "\n".join(
                        str(item.content) for item in screen.query(".control-message")
                    )
                    activity = "\n".join(
                        str(item.content) for item in screen.query(".control-activity-row")
                    )
                    conversation_items = [
                        str(item.content)
                        for item in screen.query(
                            ".control-message, .control-activity-row"
                        )
                    ]
                    live_position = screen.query_one("#control-live-position", Static)
                    tabs = screen.query_one("#control-tabs", Static)
                    inspector = screen.query_one("#control-inspector-events", Static)
                    agent_loop_panel = screen.query_one(
                        "#control-inspector-agent-loop", Static
                    )
                    permissions_panel = screen.query_one(
                        "#control-inspector-permissions", Static
                    )

                    self.assertIn("User: build the UI", conversation)
                    self.assertIn("Agent: I will plan first.", conversation)
                    self.assertNotIn("entry_id", conversation)
                    self.assertLess(
                        conversation_items.index("Agent: I will plan first."),
                        conversation_items.index("tool: Tool activity"),
                    )
                    self.assertIn("tool: Tool activity", activity)
                    self.assertIn("agent-loop: Compaction boundary", activity)
                    self.assertIn("permission: Permission update", activity)
                    self.assertNotIn("raw token", activity)
                    self.assertIn("Events", str(tabs.render()))
                    self.assertIn("Agent Loop", str(tabs.render()))
                    self.assertIn("Permissions", str(tabs.render()))
                    self.assertIn("Type: tool", str(inspector.render()))
                    self.assertIn("Tool: Read", str(inspector.render()))
                    self.assertIn("Input: README.md", str(inspector.render()))
                    self.assertIn("Permission: allowed", str(inspector.render()))
                    self.assertIn("Duration: 12ms", str(inspector.render()))
                    self.assertIn("Jump to live", str(live_position.render()))
                    self.assertTrue(await pilot.click("#control-activity-1"))
                    self.assertIn("Type: agent-loop", str(agent_loop_panel.render()))
                    self.assertIn(
                        "Title: Compaction boundary", str(agent_loop_panel.render())
                    )
                    await pilot.click("#control-activity-2")
                    self.assertIn("Type: permission", str(permissions_panel.render()))
                    self.assertIn(
                        "Permission: denied", str(permissions_panel.render())
                    )

            asyncio.run(_run())


class ReviewScreenTests(unittest.TestCase):
    def test_review_screen_loads_session(self) -> None:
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
                            "label": "Review Test",
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "review me"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    review_screen = ReviewScreen(str(transcript_path))
                    await app.push_screen(review_screen)
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, ReviewScreen)
                    timeline = screen.query_one("#review-timeline", DataTable)
                    self.assertTrue(timeline.row_count > 0)

            asyncio.run(_run())

    def test_app_navigates_from_home_to_review(self) -> None:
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
                            "label": "Nav Test",
                        },
                        {
                            "type": "message",
                            "entry_id": "msg",
                            "session_id": "sess-1",
                            "created_at": 2.0,
                            "message": {"role": "user", "content": "navigate here"},
                        },
                    )
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = RaygentTuiApp(tmpdir)
                async with app.run_test(size=(120, 30)) as pilot:
                    await pilot.pause()
                    self.assertIsInstance(app.screen, HomeScreen)
                    await pilot.press("o")
                    await pilot.pause()
                    self.assertIsInstance(app.screen, ReviewScreen)

            asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
