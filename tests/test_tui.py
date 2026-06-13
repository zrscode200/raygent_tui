from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from textual.containers import Vertical
from textual.widgets import DataTable, Input, ListView, Select, Static

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow
from raygent_tui.adapters.sdk import SDKSessionAdapter
from raygent_tui.adapters.sdk import RaygentSDKUnavailableError
from raygent_tui.control import (
    ControlObjectSpine,
    ControlSessionRow,
    control_action_for_id,
    control_action_status,
    control_goal_snapshot_from_event,
    control_inspector_detail_for_ref,
    control_messages_from_spine,
    session_detail_for_row,
)
from raygent_tui.live_sdk import LiveSDKLaunchConfig
from raygent_tui.tui import ControlApp, RaygentTuiApp
from raygent_tui.views.decisions import PermissionDecisionDialog
from raygent_tui.views.control import ControlScreen, _safe_permission_input_summary
from raygent_tui.views.home import HomeScreen
from raygent_tui.views.review import ReviewScreen


def _write_jsonl(path: Path, entries: tuple[dict[str, object], ...]) -> None:
    path.write_text(
        "\n".join(json.dumps(entry, sort_keys=True) for entry in entries),
        encoding="utf-8",
    )


def _write_visual_control_session(root: Path) -> None:
    _write_jsonl(
        root / "visual-session.jsonl",
        (
            {
                "type": "session_metadata",
                "entry_id": "visual-meta",
                "session_id": "sess-visual",
                "created_at": 1.0,
                "label": "Visual QA",
                "cwd": "/workspace/visual",
                "mode": "deepseek/deepseek-v4-flash",
            },
            {
                "type": "message",
                "entry_id": "visual-user",
                "session_id": "sess-visual",
                "created_at": 2.0,
                "message": {"role": "user", "content": "inspect the cockpit"},
            },
            {
                "type": "message",
                "entry_id": "visual-agent",
                "session_id": "sess-visual",
                "created_at": 3.0,
                "message": {"role": "assistant", "content": "I will inspect it."},
            },
            {
                "type": "stream_event",
                "entry_id": "visual-tool",
                "session_id": "sess-visual",
                "created_at": 4.0,
                "event": {
                    "type": "tool_call",
                    "name": "Read",
                    "input": "src/raygent_tui/views/control.py",
                    "output": "control shell",
                    "permission_decision": "allowed",
                    "duration": "8ms",
                },
            },
            {
                "type": "stream_event",
                "entry_id": "visual-delta",
                "session_id": "sess-visual",
                "created_at": 4.5,
                "event": {"type": "message_delta", "text": "raw stream token"},
            },
            {
                "type": "compact_boundary",
                "entry_id": "visual-plan",
                "session_id": "sess-visual",
                "created_at": 5.0,
                "boundary": {
                    "kind": "manual",
                    "summary": "visible plan summarized",
                },
            },
            {
                "type": "stream_event",
                "entry_id": "visual-permission",
                "session_id": "sess-visual",
                "created_at": 6.0,
                "event": {
                    "type": "permission_request",
                    "decision": "allowed",
                },
            },
        ),
    )


class _ControlFakeSDKSession:
    session_id = "control-live-test"

    def __init__(self, *, delay: float = 0.0) -> None:
        self.delay = delay
        self.permission_flow: object | None = None
        self.permission_request: object | None = None

    async def run(self, prompt: str, *, callbacks: object | None = None):
        events = (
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
        )
        for index, event in enumerate(events):
            if self.delay:
                await asyncio.sleep(self.delay)
            on_message = getattr(callbacks, "on_message", None)
            if callable(on_message):
                on_message(event)
            yield event
            if index == 0 and self.permission_flow is not None:
                ask = getattr(self.permission_flow, "ask", None)
                if callable(ask) and self.permission_request is not None:
                    await ask(self.permission_request)


class _ControlFakeAttachedSession:
    session_id = "control-live-test"
    output_dir = "/tmp/control-live-output"
    transcript_path = "/tmp/control-live-transcript.jsonl"
    cwd = "/workspace/repo"
    tool_profile = "none"
    context_profile = "none"
    factory_mode = "RaygentFactory"
    is_closed = False

    def __init__(
        self,
        *,
        delay: float = 0.0,
        provider_profile: str = "deepseek",
        model: str = "deepseek-v4-flash",
        run_error: Exception | None = None,
        close_error: Exception | None = None,
    ) -> None:
        self.run_prompts: list[str] = []
        self.abort_called = False
        self.close_kwargs: dict[str, object] | None = None
        self._delay = delay
        self.provider_profile = provider_profile
        self.model = model
        self.run_error = run_error
        self.close_error = close_error
        self.permission_flow: object | None = None
        self.permission_request: object | None = None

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
        if self.run_error is not None:
            raise self.run_error
        session = _ControlFakeSDKSession(delay=self._delay)
        session.permission_flow = self.permission_flow
        session.permission_request = self.permission_request
        return await SDKSessionAdapter.run_prompt(
            session,
            prompt,
            callbacks=callbacks,
            session_id=session_id or self.session_id,
            label=label,
            warnings=warnings,
        )

    def abort(self) -> None:
        self.abort_called = True

    async def close(self, **kwargs: object) -> bool:
        self.close_kwargs = kwargs
        if self.close_error is not None:
            raise self.close_error
        self.is_closed = True
        return True


@dataclass(frozen=True)
class _ControlPermissionTool:
    name: str = "Write"


@dataclass(frozen=True)
class _ControlPermissionInput:
    path: str = "README.md"
    content: str = "updated"

    def model_dump(self):
        return {"path": self.path, "content": self.content}


@dataclass(frozen=True)
class _ControlPermissionContext:
    mode: str = "plan"


@dataclass(frozen=True)
class _ControlToolUseContext:
    session_id: str = "control-live-test"
    agent_id: str | None = "agent-main"
    cwd: str = "/workspace/repo"


@dataclass(frozen=True)
class _ControlAskDecision:
    behavior: str = "ask"
    message: str = "Permission required."
    decision_reason: str = "test reason"
    suggestions: tuple[object, ...] = ()


@dataclass(frozen=True)
class _ControlPermissionRequest:
    tool: object = _ControlPermissionTool()
    input: object = _ControlPermissionInput()
    tool_use_context: object = _ControlToolUseContext()
    permission_context: object = _ControlPermissionContext()
    decision: object = _ControlAskDecision()
    description: str = "Write README.md"
    tool_use_id: str = "tu-control-write"


class TuiAppTests(unittest.TestCase):
    def test_live_permission_input_summary_redacts_command_values(self) -> None:
        @dataclass(frozen=True)
        class _Summary:
            tool_input: object

        self.assertEqual(
            _safe_permission_input_summary(
                _Summary({"command": "echo $DEEPSEEK_API_KEY"})
            ),
            "fields=command",
        )
        self.assertNotIn(
            "DEEPSEEK",
            _safe_permission_input_summary(
                _Summary({"command": "echo $DEEPSEEK_API_KEY", "cwd": "/repo"})
            ),
        )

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
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    repo_headers = [str(item.render()) for item in screen.query(".control-repo-header")]
                    session_rows = [
                        str(item.content) for item in screen.query(".control-session-row")
                    ]
                    first_session_row = screen.query_one(
                        "#control-session-row-sess-1", Static
                    )
                    rendered_rows = "\n".join((*repo_headers, *session_rows))
                    self.assertIn("Repo: raygent_TUI (/work/raygent_TUI)", rendered_rows)
                    self.assertIn("[replay] Control Test", rendered_rows)
                    self.assertIn("Control Test", rendered_rows)
                    self.assertIn("build shell", rendered_rows)
                    self.assertTrue(
                        first_session_row.has_class("control-session-replay")
                    )
                    self.assertIn("Live pulse: Ready", str(live_pulse.render()))
                    self.assertIn("Repo: raygent_TUI", str(live_pulse.render()))
                    self.assertIn("Session: sess-1", str(live_pulse.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-ready"))

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["selected_repo"], "/work/raygent_TUI")
            self.assertEqual(saved["selected_session_id"], "sess-1")
            self.assertFalse(saved["inspector_open"])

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
                    self.assertIn("Collapsed", str(tabs.render()))
                    self.assertNotIn("event log", str(conversation.render()))

            asyncio.run(_run())

    def test_control_shell_visual_surfaces_desktop_open_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_visual_control_session(root)
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/visual",
                        "selected_session_id": "sess-visual",
                        "inspector_open": True,
                        "preferred_provider": "deepseek",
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
                    self.assertIsInstance(screen, ControlScreen)

                    for widget_id in (
                        "#control-session-rail",
                        "#control-main",
                        "#control-live-pulse",
                        "#control-toolbar",
                        "#control-settings-strip",
                        "#control-command-palette",
                        "#control-conversation",
                        "#control-inspector",
                        "#control-composer",
                    ):
                        self.assertIsNotNone(screen.query_one(widget_id))

                    inspector = screen.query_one("#control-inspector")
                    settings = screen.query_one("#control-settings-strip")
                    command_deck = screen.query_one("#control-command-palette")
                    tabs = screen.query_one("#control-tabs", Static)
                    conversation = "\n".join(
                        str(item.content) for item in screen.query(".control-message")
                    )
                    activity = "\n".join(
                        str(item.content) for item in screen.query(".control-activity-row")
                    )

                    self.assertTrue(inspector.has_class("control-inspector-open"))
                    self.assertIn("Events | Agent Loop", str(tabs.render()))
                    self.assertTrue(settings.has_class("control-settings-closed"))
                    self.assertTrue(command_deck.has_class("control-command-palette-closed"))
                    self.assertIn("You: inspect the cockpit", conversation)
                    self.assertIn("Raygent: I will inspect it.", conversation)
                    self.assertNotIn("raw stream token", conversation)
                    self.assertNotIn("Tool | Read", conversation)
                    self.assertIn("Tool | Read", activity)
                    self.assertIn("Agent loop | Compaction boundary", activity)
                    self.assertIn("Permission | Permission update | allowed", activity)

                    self.assertTrue(await pilot.click("#control-settings-button"))
                    self.assertTrue(await pilot.click("#control-command-palette-button"))
                    await pilot.pause()
                    self.assertTrue(settings.has_class("control-settings-open"))
                    self.assertTrue(command_deck.has_class("control-command-palette-open"))
                    screenshot = app.export_screenshot()
                    self.assertIn("<svg", screenshot)
                    self.assertGreater(len(screenshot), 1000)
                    self.assertIn("Raygent", screenshot)

            asyncio.run(_run())

    def test_control_shell_visual_surfaces_narrow_closed_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_visual_control_session(root)
            state_path = root / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "selected_repo": "/workspace/visual",
                        "selected_session_id": "sess-visual",
                        "inspector_open": False,
                        "preferred_provider": "deepseek",
                        "at_live_bottom": False,
                    }
                ),
                encoding="utf-8",
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(84, 28)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    inspector = screen.query_one("#control-inspector")
                    settings = screen.query_one("#control-settings-strip")
                    command_deck = screen.query_one("#control-command-palette")
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)
                    composer = screen.query_one("#control-composer", Input)
                    hidden_sections = list(screen.query(".control-inspector-section"))

                    self.assertTrue(inspector.has_class("control-inspector-closed"))
                    self.assertTrue(settings.has_class("control-settings-closed"))
                    self.assertTrue(command_deck.has_class("control-command-palette-closed"))
                    self.assertTrue(all(not widget.display for widget in hidden_sections))
                    self.assertIn(
                        "Live pulse: Reviewing history - jump to live",
                        str(live_pulse.render()),
                    )
                    self.assertIn("Jump to live", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-stale"))
                    self.assertTrue(live_position.has_class("control-attention-stale"))
                    self.assertIn("deepseek", composer.placeholder)
                    self.assertGreaterEqual(len(screen.query(".control-message")), 2)
                    self.assertGreaterEqual(len(screen.query(".control-activity-row")), 3)

                    screenshot = app.export_screenshot()
                    self.assertIn("<svg", screenshot)
                    self.assertGreater(len(screenshot), 1000)
                    self.assertIn("Raygent", screenshot)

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

    def test_control_shell_mouse_selects_session_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "old.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "old-meta",
                        "session_id": "sess-old",
                        "created_at": 1.0,
                        "label": "Old",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "old-msg",
                        "session_id": "sess-old",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "old prompt"},
                    },
                ),
            )
            _write_jsonl(
                root / "new.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "new-meta",
                        "session_id": "sess-new",
                        "created_at": 3.0,
                        "label": "New",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                    {
                        "type": "message",
                        "entry_id": "new-msg",
                        "session_id": "sess-new",
                        "created_at": 4.0,
                        "message": {"role": "user", "content": "new prompt"},
                    },
                ),
            )
            state_path = root / "state.json"

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    live_pulse = screen.query_one("#control-live-pulse", Static)

                    conversation = "\n".join(
                        str(item.content) for item in screen.query(".control-message")
                    )
                    self.assertIn("new prompt", conversation)
                    self.assertIn("Session: sess-new", str(live_pulse.render()))
                    self.assertTrue(await pilot.click("#control-session-row-sess-old"))
                    await pilot.pause()

                    conversation = "\n".join(
                        str(item.content) for item in screen.query(".control-message")
                    )
                    self.assertIn("old prompt", conversation)
                    self.assertIn("Session: sess-old", str(live_pulse.render()))

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["selected_session_id"], "sess-old")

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
                    self.assertIn("Collapsed", str(tabs.render()))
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
            state_path = root / "state.json"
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
                app = ControlApp(str(root), state_path=str(state_path))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    model_settings = screen.query_one("#control-model-settings", Static)
                    provider_select = screen.query_one("#control-provider-profile", Select)
                    palette = screen.query_one("#control-command-palette")
                    settings = screen.query_one("#control-settings-strip")
                    palette_status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    composer_hint = screen.query_one("#control-composer-hint", Static)

                    self.assertIn("Model: Custom provider (custom)", str(model_settings.render()))
                    self.assertIn("Profiles: custom, deepseek, openai, anthropic", str(model_settings.render()))
                    self.assertIn("Command deck closed.", str(palette_status.render()))
                    self.assertIn("Prompt first", str(composer_hint.render()))
                    self.assertIn("provider: custom", str(composer_hint.render()))
                    self.assertIn("/model", str(composer_hint.render()))
                    self.assertTrue(settings.has_class("control-settings-closed"))
                    self.assertTrue(await pilot.click("#control-settings-button"))
                    await pilot.pause()
                    self.assertTrue(settings.has_class("control-settings-open"))
                    self.assertTrue(await pilot.click("#control-settings-button"))
                    await pilot.pause()
                    self.assertTrue(settings.has_class("control-settings-closed"))
                    self.assertTrue(await pilot.click("#control-command-palette-button"))
                    self.assertIn("Command center", str(palette_status.render()))
                    self.assertIn("/sessions", str(palette_status.render()))
                    command_labels = [
                        str(button.label)
                        for button in screen.query("#control-command-palette Button")
                    ]
                    self.assertEqual(
                        command_labels,
                        [
                            "Model",
                            "Details",
                            "Event Log",
                            "Sessions",
                            "Search",
                            "Export",
                            "Abort",
                            "Goal",
                            "Settings",
                        ],
                    )
                    self.assertTrue(await pilot.click("#control-command-sessions"))
                    palette_status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    self.assertIn("Sessions are available", str(palette_status.render()))
                    self.assertTrue(await pilot.click("#control-command-search"))
                    self.assertIn("Search is not available yet.", str(palette_status.render()))
                    self.assertTrue(await pilot.click("#control-model-button"))
                    self.assertTrue(settings.has_class("control-settings-open"))
                    self.assertIn("Provider factory: operator supplied", str(model_settings.render()))
                    self.assertEqual(provider_select.value, "custom")
                    screen.on_select_changed(Select.Changed(provider_select, "openai"))
                    self.assertEqual(provider_select.value, "openai")
                    self.assertIn("Model: OpenAI (openai)", str(model_settings.render()))
                    self.assertIn("provider: openai", str(composer_hint.render()))
                    self.assertIn(
                        "Selected provider profile: openai",
                        str(palette_status.render()),
                    )
                    self.assertTrue(await pilot.click("#control-command-event-log"))
                    events_panel = screen.query_one("#control-inspector-events", Static)
                    self.assertIn("Event log selected.", str(events_panel.render()))

            asyncio.run(_run())
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["preferred_provider"], "openai")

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
                    provider_select = screen.query_one("#control-provider-profile", Select)
                    composer_hint = screen.query_one("#control-composer-hint", Static)

                    composer.value = "/model deepseek"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))

                    self.assertEqual(composer.value, "")
                    self.assertEqual(provider_select.value, "deepseek")
                    self.assertIn("deepseek", composer.placeholder)
                    rendered_settings = str(model_settings.render())
                    self.assertIn("Model: DeepSeek (deepseek)", rendered_settings)
                    self.assertIn("Default model: deepseek-v4-flash", rendered_settings)
                    self.assertIn(
                        "Provider factory: raygent_tui.providers.deepseek:build_provider",
                        rendered_settings,
                    )
                    self.assertIn("Credential: DEEPSEEK_API_KEY", rendered_settings)
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    self.assertIn("Provider: deepseek", str(live_pulse.render()))
                    self.assertIn("provider: deepseek", str(composer_hint.render()))

                    composer.value = "/abort"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    status = screen.query_one("#control-command-palette-status", Static)
                    self.assertIn("No active live Raygent run", str(status.render()))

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
                    composer.value = "/model unknown-provider"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    status = screen.query_one("#control-command-palette-status", Static)
                    self.assertIn("Unknown provider profile", str(status.render()))
                    self.assertNotIn("Selected command: Model", str(status.render()))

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

    def test_control_shell_embeds_live_sdk_run_from_prompt(self) -> None:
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

                    self.assertIsInstance(app.screen, ControlScreen)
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
                    messages = [
                        str(item.render())
                        for item in screen.query(".control-message")
                    ]
                    self.assertIn("You: run the agent", messages)
                    self.assertIn("Raygent: reply to run the agent", messages)
                    status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)
                    self.assertIn("Raygent Control ready", str(status.render()))
                    self.assertIn(
                        "Live pulse: Run complete - ready for follow-up",
                        str(live_pulse.render()),
                    )
                    self.assertIn("Provider: deepseek", str(live_pulse.render()))
                    self.assertIn("Live", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-complete"))
                    self.assertTrue(live_position.has_class("control-attention-complete"))

            asyncio.run(_run())

    def test_control_shell_attention_reports_failed_live_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live-failed",
                        "created_at": 1.0,
                        "label": "Live Failed",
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
                        "selected_session_id": "sess-live-failed",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            attached = _ControlFakeAttachedSession(
                run_error=RuntimeError("provider failed"),
            )

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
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

                    composer.value = "run and fail"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)

                    status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)
                    self.assertIn("provider failed", str(status.render()))
                    self.assertIn(
                        "Live pulse: Run failed - review required",
                        str(live_pulse.render()),
                    )
                    self.assertIn("Run failed", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-failed"))
                    self.assertTrue(live_position.has_class("control-attention-failed"))

            asyncio.run(_run())

    def test_control_shell_embedded_live_follow_up_preserves_prompt_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live-follow-up",
                        "created_at": 1.0,
                        "label": "Live Follow",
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
                        "selected_session_id": "sess-live-follow-up",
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

                    composer.value = "first prompt"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)
                    composer.value = "second prompt"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertEqual(len(created), 1)
                    self.assertEqual(attached.run_prompts, ["first prompt", "second prompt"])
                    messages = [
                        str(item.render())
                        for item in screen.query(".control-message")
                    ]
                    self.assertEqual(
                        messages,
                        [
                            "You: first prompt",
                            "Raygent: reply to first prompt",
                            "You: second prompt",
                            "Raygent: reply to second prompt",
                        ],
                    )

            asyncio.run(_run())

    def test_control_shell_keeps_attached_provider_model_after_model_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live-model-sticky",
                        "created_at": 1.0,
                        "label": "Live Model",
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
                        "selected_session_id": "sess-live-model-sticky",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            attached = _ControlFakeAttachedSession(
                provider_profile="deepseek",
                model="deepseek-v4-flash",
            )

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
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

                    composer.value = "first prompt"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)
                    self.assertEqual(
                        screen._selected_detail.spine.session.provider_model,
                        "deepseek/deepseek-v4-flash",
                    )

                    composer.value = "/model openai"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    composer.value = "second prompt"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause(0.5)

                    self.assertEqual(attached.run_prompts, ["first prompt", "second prompt"])
                    self.assertEqual(
                        screen._selected_detail.spine.session.provider_model,
                        "deepseek/deepseek-v4-flash",
                    )

            asyncio.run(_run())

    def test_control_shell_abort_stops_embedded_live_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live-abort",
                        "created_at": 1.0,
                        "label": "Live Abort",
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
                        "selected_session_id": "sess-live-abort",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            attached = _ControlFakeAttachedSession(delay=0.2)

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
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
                    status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)

                    composer.value = "run and stop"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()
                    screen.on_input_submitted(Input.Submitted(composer, "/abort"))
                    await pilot.pause(0.05)
                    self.assertIn(
                        "Live pulse: Abort requested - waiting",
                        str(live_pulse.render()),
                    )
                    self.assertIn("Abort pending", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-aborted"))
                    self.assertTrue(live_position.has_class("control-attention-aborted"))
                    await pilot.pause(0.8)

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertTrue(attached.abort_called)
                    self.assertTrue(attached.is_closed)
                    self.assertIn("aborted and closed", str(status.render()))
                    self.assertIn(
                        "Live pulse: Run aborted and closed",
                        str(live_pulse.render()),
                    )
                    self.assertIn("Run aborted", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-aborted"))
                    self.assertTrue(live_position.has_class("control-attention-aborted"))

            asyncio.run(_run())

    def test_control_shell_abort_reports_close_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-live-close-fail",
                        "created_at": 1.0,
                        "label": "Live Close Fail",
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
                        "selected_session_id": "sess-live-close-fail",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            attached = _ControlFakeAttachedSession(
                delay=0.2,
                close_error=RuntimeError("close exploded"),
            )

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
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
                    status = screen.query_one(
                        "#control-command-palette-status", Static
                    )
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)

                    composer.value = "run and fail close"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()
                    screen.on_input_submitted(Input.Submitted(composer, "/abort"))
                    await pilot.pause(0.8)

                    self.assertTrue(attached.abort_called)
                    self.assertFalse(attached.is_closed)
                    self.assertIn("close exploded", str(status.render()))
                    self.assertNotIn("aborted and closed", str(status.render()))
                    self.assertIn("Live pulse: Run aborted", str(live_pulse.render()))
                    self.assertIn("Run aborted", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-aborted"))
                    self.assertTrue(live_position.has_class("control-attention-aborted"))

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

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertEqual(created[0].tools, "project")
                    self.assertEqual(created[0].context, "project")
                    self.assertEqual(created[0].permission_mode, "plan")
                    self.assertIsNotNone(responders[0])
                    self.assertEqual(attached.run_prompts, ["run with tools"])

            asyncio.run(_run())

    def test_control_shell_embedded_permission_ask_is_visible_and_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-permission",
                        "created_at": 1.0,
                        "label": "Permission",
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
                        "selected_session_id": "sess-permission",
                        "preferred_provider": "deepseek",
                    }
                ),
                encoding="utf-8",
            )
            attached = _ControlFakeAttachedSession()

            def _factory(
                config: LiveSDKLaunchConfig,
                *,
                permission_responder: object | None = None,
            ) -> object:
                assert callable(permission_responder)
                attached.permission_flow = OperatorPermissionDecisionFlow(
                    permission_responder,
                    session_id="control-live-test",
                    label="Raygent Control",
                )
                attached.permission_request = _ControlPermissionRequest()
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
                    permissions_panel = screen.query_one(
                        "#control-inspector-permissions", Static
                    )
                    permission_queue = screen.query_one(
                        "#control-permission-queue", Vertical
                    )
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)

                    tools.value = "project"
                    context.value = "project"
                    permission_mode.value = "plan"
                    composer.value = "run with permission"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    await pilot.pause()

                    self.assertIsInstance(app.screen, PermissionDecisionDialog)
                    self.assertIn(
                        "Pending live permissions",
                        str(permissions_panel.render()),
                    )
                    self.assertIn("Write", str(permissions_panel.render()))
                    self.assertIn("scope=README.md", str(permissions_panel.render()))
                    self.assertNotIn("content=updated", str(permissions_panel.render()))
                    pending_rows = list(permission_queue.query(".control-permission-row"))
                    self.assertEqual(len(pending_rows), 1)
                    self.assertIn("Pending", str(pending_rows[0].render()))
                    self.assertIn("Write", str(pending_rows[0].render()))
                    self.assertIn("scope=README.md", str(pending_rows[0].render()))
                    self.assertIn("input path=README.md", str(pending_rows[0].render()))
                    self.assertNotIn("content=updated", str(pending_rows[0].render()))
                    self.assertIn(
                        "Live pulse: Permission wait - 1 pending",
                        str(live_pulse.render()),
                    )
                    self.assertIn("1 permission wait", str(live_pulse.render()))
                    self.assertIn("Permission pending", str(live_position.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-permission"))
                    self.assertTrue(live_position.has_class("control-attention-permission"))

                    await pilot.press("a")
                    await pilot.pause(0.5)

                    self.assertIsInstance(app.screen, ControlScreen)
                    self.assertEqual(attached.run_prompts, ["run with permission"])
                    self.assertIn(
                        "Recent permission decisions",
                        str(permissions_panel.render()),
                    )
                    self.assertIn("allow", str(permissions_panel.render()))
                    recent_rows = list(permission_queue.query(".control-permission-row"))
                    self.assertEqual(len(recent_rows), 1)
                    self.assertIn("Recent", str(recent_rows[0].render()))
                    self.assertIn("decision=allow", str(recent_rows[0].render()))
                    self.assertNotIn("content=updated", str(recent_rows[0].render()))
                    row_id = recent_rows[0].id
                    assert row_id is not None
                    self.assertTrue(await pilot.click(f"#{row_id}"))
                    self.assertEqual(screen._selected_object_ref.kind, "permission")
                    self.assertIn("Type: permission", str(permissions_panel.render()))
                    self.assertIn("Object: permission", str(permissions_panel.render()))
                    self.assertIn("Decision: allow", str(permissions_panel.render()))
                    self.assertIn("Input: path=README.md", str(permissions_panel.render()))
                    self.assertNotIn("content=updated", str(permissions_panel.render()))
                    self.assertIn("Live pulse: Running", str(live_pulse.render()))
                    self.assertFalse(
                        live_pulse.has_class("control-attention-permission")
                    )
                    self.assertTrue(live_pulse.has_class("control-attention-running"))
                    self.assertTrue(live_position.has_class("control-attention-running"))
                    permission_session = attached.permission_flow.get_session(
                        "control-live-test"
                    )
                    self.assertEqual(permission_session.decisions[0].state, "allowed")
                    permission_detail = control_inspector_detail_for_ref(
                        screen._selected_detail.spine,
                        screen._selected_detail.spine.permissions[0].ref,
                    )
                    self.assertIn("Permission: allowed", permission_detail.text)
                    self.assertNotIn("content", permission_detail.text)
                    self.assertNotIn("updated", permission_detail.text)

            asyncio.run(_run())

    def test_control_session_detail_builds_runtime_object_spine(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            transcript_path = root / "session.jsonl"
            _write_jsonl(
                transcript_path,
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-spine",
                        "created_at": 1.0,
                        "label": "Spine",
                        "cwd": "/workspace/repo",
                        "mode": "deepseek/deepseek-v4-flash",
                    },
                    {
                        "type": "message",
                        "entry_id": "user",
                        "session_id": "sess-spine",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "inspect state"},
                    },
                    {
                        "type": "message",
                        "entry_id": "assistant",
                        "session_id": "sess-spine",
                        "created_at": 3.0,
                        "message": {"role": "assistant", "content": "Checking."},
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "tool",
                        "session_id": "sess-spine",
                        "created_at": 4.0,
                        "event": {
                            "type": "tool_call",
                            "name": "Read",
                            "input": {
                                "path": "README.md",
                                "content": "raw input secret",
                            },
                            "output": {
                                "summary": "summary",
                                "content": "raw output secret",
                            },
                            "permission_decision": "allowed",
                            "duration": "5ms",
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "permission",
                        "session_id": "sess-spine",
                        "created_at": 5.0,
                        "event": {
                            "type": "permission_request",
                            "decision": "denied",
                            "tool_name": "Write",
                            "scope": "repo",
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "thinking",
                        "session_id": "sess-spine",
                        "created_at": 5.5,
                        "event": {
                            "type": "thinking_delta",
                            "thinking": "hidden chain-of-thought",
                            "reasoning": "secret reasoning",
                            "cot": "secret cot",
                            "status": "internal",
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "goal",
                        "session_id": "sess-spine",
                        "created_at": 6.0,
                        "event": {
                            "type": "goal_turn_started",
                            "id": "goal-event-1",
                            "sequence": 1,
                            "goal_id": "goal-1",
                            "session_id": "sess-spine",
                            "status": "active",
                            "version": 1,
                            "data": {
                                "goal_id": "goal-1",
                                "session_id": "sess-spine",
                                "status": "active",
                                "turn_count": 2,
                                "tokens_used": 44,
                                "token_budget": 100,
                                "objective_char_count": 12,
                                "prompt": "raw prompt must not be surfaced",
                                "file_path": "/secret/source.py",
                                "provider_payload": {"raw": True},
                                "artifacts": [
                                    {
                                        "artifact_id": "artifact-1",
                                        "kind": "diff",
                                        "description": "planned diff",
                                        "uri": "raygent://artifact/1",
                                        "metadata": {
                                            "line_count": 3,
                                            "content": "raw file payload",
                                        },
                                    }
                                ],
                            },
                        },
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "artifact-event",
                        "session_id": "sess-spine",
                        "created_at": 7.0,
                        "event": {
                            "type": "artifact_created",
                            "artifact_id": "artifact-2",
                            "kind": "test_result",
                            "description": "pytest summary",
                            "uri": "raygent://artifact/2",
                            "status": "failed",
                            "path": "reports/pytest.json",
                            "output": "raw pytest output",
                            "prompt": "raw prompt",
                            "api_key": "secret-token",
                            "metadata": {
                                "passed": 9,
                                "failed": 1,
                                "content": "raw report body",
                                "credential": "secret",
                            },
                        },
                    },
                ),
            )
            row = ControlSessionRow(
                repo="/workspace/repo",
                repo_label="repo (/workspace/repo)",
                session_id="sess-spine",
                title="Spine",
                last_prompt="inspect state",
                status="replay",
                provider_model="deepseek/deepseek-v4-flash",
                last_used="6",
                updated_at=6.0,
                transcript_path=transcript_path,
            )

            detail = session_detail_for_row(row)

            self.assertEqual(detail.messages, control_messages_from_spine(detail.spine))
            self.assertEqual(detail.spine.repo.path, "/workspace/repo")
            self.assertEqual(detail.spine.session.session_id, "sess-spine")
            self.assertEqual(detail.spine.session.model_profile_ref.id, "model-profile:deepseek")
            self.assertEqual(detail.spine.run.status, "replay")
            self.assertEqual([turn.role for turn in detail.spine.turns], ["user", "agent"])
            self.assertEqual(detail.spine.tool_calls[0].name, "Read")
            self.assertEqual(
                detail.spine.tool_calls[0].input_summary,
                "[mapping: content, path]",
            )
            self.assertEqual(
                detail.spine.tool_calls[0].output_summary,
                "[mapping: content, summary]",
            )
            self.assertNotIn("raw input secret", detail.spine.tool_calls[0].input_summary)
            self.assertNotIn("raw output secret", detail.spine.tool_calls[0].output_summary)
            self.assertEqual(detail.spine.permissions[0].decision, "denied")
            self.assertEqual(detail.spine.permissions[0].tool_name, "Write")
            self.assertEqual(detail.spine.goals[0].goal_id, "goal-1")
            self.assertEqual(detail.spine.goals[0].turn_count, 2)
            self.assertEqual(detail.spine.goals[0].tokens_used, 44)
            self.assertEqual(detail.spine.artifacts[0].kind, "diff")
            self.assertEqual(detail.spine.artifacts[0].metadata["line_count"], 3)
            self.assertEqual(detail.spine.artifacts[1].kind, "test_result")
            self.assertEqual(detail.spine.artifacts[1].metadata["passed"], 9)
            self.assertEqual(detail.spine.artifacts[1].metadata["failed"], 1)
            self.assertEqual(detail.spine.artifacts[1].metadata["status"], "failed")
            self.assertEqual(
                detail.spine.artifacts[1].metadata["path"],
                "reports/pytest.json",
            )
            self.assertNotIn("prompt", detail.spine.goals[0].metadata)
            self.assertNotIn("file_path", detail.spine.goals[0].metadata)
            self.assertNotIn("provider_payload", detail.spine.goals[0].metadata)
            self.assertNotIn("content", detail.spine.artifacts[0].metadata)
            self.assertNotIn("content", detail.spine.artifacts[1].metadata)
            self.assertNotIn("output", detail.spine.artifacts[1].metadata)
            self.assertNotIn("prompt", detail.spine.artifacts[1].metadata)
            self.assertNotIn("api_key", detail.spine.artifacts[1].metadata)
            self.assertNotIn("credential", detail.spine.artifacts[1].metadata)
            self.assertIn(
                "deepseek",
                {profile.profile for profile in detail.spine.model_profiles},
            )
            self.assertIn(
                "goal",
                {item.kind for item in detail.spine.activities},
            )
            self.assertIn(
                "artifact",
                {item.kind for item in detail.spine.activities},
            )
            session_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.session.ref,
            )
            run_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.run.ref,
            )
            model_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.session.model_profile_ref,
            )
            goal_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.goals[0].ref,
            )
            artifact_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.artifacts[0].ref,
            )
            reasoning_event = next(
                event
                for event in detail.spine.events
                if event.event_type == "thinking_delta"
            )
            reasoning_detail = control_inspector_detail_for_ref(
                detail.spine,
                reasoning_event.ref,
            )
            runtime_event_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.events[-1].ref,
            )
            self.assertEqual(session_detail.section, "events")
            self.assertIn("Type: session", session_detail.text)
            self.assertIn("Type: run", run_detail.text)
            self.assertIn("Type: model_profile", model_detail.text)
            self.assertEqual(goal_detail.section, "goals")
            self.assertIn("Type: goal", goal_detail.text)
            self.assertIn("Continuation: can continue", goal_detail.text)
            self.assertIn("Terminal: no", goal_detail.text)
            self.assertIn("Token budget: 44 / 100", goal_detail.text)
            self.assertIn("Latest event: goal_turn_started", goal_detail.text)
            self.assertIn("Artifact refs: artifact-1", goal_detail.text)
            self.assertIn("pause/resume/cancel disabled", goal_detail.text)
            self.assertIn("objective_char_count=12", goal_detail.text)
            self.assertIn("Type: artifact", artifact_detail.text)
            self.assertIn("line_count=3", artifact_detail.text)
            artifact_activity_detail = control_inspector_detail_for_ref(
                detail.spine,
                detail.spine.artifacts[1].ref,
            )
            self.assertIn("Kind: test_result", artifact_activity_detail.text)
            self.assertIn("Status: failed", artifact_activity_detail.text)
            self.assertIn("Path: reports/pytest.json", artifact_activity_detail.text)
            self.assertIn("Tests: passed=9, failed=1", artifact_activity_detail.text)
            self.assertNotIn("raw pytest output", artifact_activity_detail.text)
            self.assertNotIn("secret-token", artifact_activity_detail.text)
            export_action = control_action_for_id("export")
            self.assertIsNotNone(export_action)
            assert export_action is not None
            export_status = control_action_status(
                export_action,
                selected_ref=detail.spine.artifacts[1].ref,
            )
            self.assertIn("raygent-tui export <transcript.jsonl>", export_status)
            self.assertIn("--artifact-id artifact-2", export_status)
            self.assertIn("Event: thinking_delta", reasoning_detail.text)
            self.assertNotIn("hidden chain-of-thought", reasoning_detail.text)
            self.assertNotIn("secret reasoning", reasoning_detail.text)
            self.assertNotIn("secret cot", reasoning_detail.text)
            self.assertNotIn("thinking=", reasoning_detail.text)
            self.assertNotIn("reasoning=", reasoning_detail.text)
            self.assertNotIn("cot=", reasoning_detail.text)
            self.assertIn("Type: runtime_event", runtime_event_detail.text)

    def test_control_goal_snapshot_from_event_rejects_raw_goal_payload_fields(self) -> None:
        snapshot = control_goal_snapshot_from_event(
            {
                "type": "goal_updated",
                "sequence": 3,
                "goal_id": "goal-safe",
                "session_id": "sess-safe",
                "status": "blocked",
                "created_at": 7.0,
                "data": {
                    "goal_id": "goal-safe",
                    "session_id": "sess-safe",
                    "status": "blocked",
                    "blocked_turn_count": 2,
                    "checkpoint_count": 1,
                    "tool_input": {"path": "secret.py"},
                    "request": "raw request",
                },
            }
        )

        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot.status, "blocked")
        self.assertEqual(snapshot.blocked_turn_count, 2)
        self.assertEqual(snapshot.metadata["checkpoint_count"], 1)
        self.assertNotIn("tool_input", snapshot.metadata)
        self.assertNotIn("request", snapshot.metadata)

    def test_control_goal_inspector_marks_budget_limited_terminal(self) -> None:
        snapshot = control_goal_snapshot_from_event(
            {
                "type": "goal_budget_limited",
                "goal_id": "goal-budget",
                "session_id": "sess-budget",
                "status": "budget_limited",
                "data": {
                    "goal_id": "goal-budget",
                    "session_id": "sess-budget",
                    "status": "budget_limited",
                    "tokens_used": 100,
                    "token_budget": 100,
                },
            }
        )

        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        detail = control_inspector_detail_for_ref(
            ControlObjectSpine(goals=(snapshot,)),
            snapshot.ref,
        )

        self.assertEqual(detail.section, "goals")
        self.assertIn("Continuation: stopped by usage or budget policy", detail.text)
        self.assertIn("Terminal: yes", detail.text)
        self.assertIn("Token budget: 100 / 100", detail.text)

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
                    message_widgets = list(screen.query(".control-message"))
                    timeline_titles = [
                        str(item.content)
                        for item in screen.query(".control-mini-timeline-title")
                    ]
                    tool_chip = screen.query_one("#control-activity-0", Static)
                    agent_loop_chip = screen.query_one("#control-activity-1", Static)
                    permission_chip = screen.query_one("#control-activity-2", Static)
                    live_pulse = screen.query_one("#control-live-pulse", Static)
                    live_position = screen.query_one("#control-live-position", Static)
                    tabs = screen.query_one("#control-tabs", Static)
                    inspector = screen.query_one("#control-inspector-events", Static)
                    agent_loop_panel = screen.query_one(
                        "#control-inspector-agent-loop", Static
                    )
                    permissions_panel = screen.query_one(
                        "#control-inspector-permissions", Static
                    )
                    composer = screen.query_one("#control-composer", Input)
                    palette_status = screen.query_one(
                        "#control-command-palette-status", Static
                    )

                    self.assertIn("You: build the UI", conversation)
                    self.assertIn("Raygent: I will plan first.", conversation)
                    self.assertTrue(
                        message_widgets[0].has_class("control-message-user")
                    )
                    self.assertTrue(
                        message_widgets[1].has_class("control-message-agent")
                    )
                    self.assertEqual(timeline_titles, ["Activity timeline - 3 live updates"])
                    self.assertNotIn("entry_id", conversation)
                    self.assertLess(
                        conversation_items.index("Raygent: I will plan first."),
                        conversation_items.index("Tool | Read | input README.md | allowed | 12ms"),
                    )
                    self.assertIn("Tool | Read | input README.md | allowed | 12ms", activity)
                    self.assertIn("Agent loop | Compaction boundary", activity)
                    self.assertIn("Permission | Permission update | denied", activity)
                    self.assertTrue(tool_chip.has_class("control-activity-chip"))
                    self.assertTrue(tool_chip.has_class("control-activity-tool"))
                    self.assertTrue(
                        agent_loop_chip.has_class("control-activity-agent-loop")
                    )
                    self.assertTrue(
                        permission_chip.has_class("control-activity-permission")
                    )
                    self.assertNotIn("raw token", activity)
                    self.assertIn("Collapsed", str(tabs.render()))
                    tools_panel = screen.query_one("#control-inspector-tools", Static)
                    artifacts_panel = screen.query_one(
                        "#control-inspector-artifacts", Static
                    )
                    self.assertIn("Type: tool", str(tools_panel.render()))
                    self.assertIn("Object: tool_call", str(tools_panel.render()))
                    self.assertIn("Tool: Read", str(tools_panel.render()))
                    self.assertIn("Input: README.md", str(tools_panel.render()))
                    self.assertIn("Permission: allowed", str(tools_panel.render()))
                    self.assertIn("Duration: 12ms", str(tools_panel.render()))
                    self.assertIn("No artifact selected", str(artifacts_panel.render()))
                    self.assertEqual(screen._selected_object_ref.kind, "tool_call")
                    screen._selected_object_ref = screen._selected_detail.spine.session.ref
                    composer.value = "/details"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    self.assertIn("Events", str(tabs.render()))
                    self.assertIn("Agent Loop", str(tabs.render()))
                    self.assertIn("Permissions", str(tabs.render()))
                    self.assertIn("Selected command: Details", str(palette_status.render()))
                    self.assertIn("Type: session", str(inspector.render()))
                    self.assertIn("Session: sess-activity", str(inspector.render()))
                    composer.value = "/details"
                    screen.on_input_submitted(Input.Submitted(composer, composer.value))
                    self.assertIn("Selected command: Details", str(palette_status.render()))
                    self.assertIn("Type: session", str(inspector.render()))
                    self.assertIn("Jump to live", str(live_position.render()))
                    self.assertIn(
                        "Live pulse: Reviewing history - jump to live",
                        str(live_pulse.render()),
                    )
                    self.assertTrue(live_pulse.has_class("control-attention-stale"))
                    self.assertTrue(live_position.has_class("control-attention-stale"))
                    self.assertTrue(await pilot.click("#control-live-position"))
                    self.assertIn("Live", str(live_position.render()))
                    self.assertIn("Live pulse: Ready", str(live_pulse.render()))
                    self.assertTrue(live_pulse.has_class("control-attention-ready"))
                    self.assertTrue(live_position.has_class("control-attention-ready"))
                    self.assertTrue(await pilot.click("#control-activity-1"))
                    self.assertIn("Events", str(tabs.render()))
                    self.assertEqual(screen._selected_object_ref.kind, "activity")
                    self.assertIn("Type: agent-loop", str(agent_loop_panel.render()))
                    self.assertIn(
                        "Title: Compaction boundary", str(agent_loop_panel.render())
                    )
                    await pilot.click("#control-activity-2")
                    self.assertEqual(screen._selected_object_ref.kind, "permission")
                    self.assertIn("Type: permission", str(permissions_panel.render()))
                    self.assertIn("Object: permission", str(permissions_panel.render()))
                    self.assertIn(
                        "Permission: denied", str(permissions_panel.render())
                    )

            asyncio.run(_run())

    def test_control_shell_routes_artifact_details_to_artifact_inspector(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-artifact",
                        "created_at": 1.0,
                        "label": "Artifact",
                        "cwd": "/workspace/repo",
                        "mode": "custom",
                    },
                    {
                        "type": "stream_event",
                        "entry_id": "goal",
                        "session_id": "sess-artifact",
                        "created_at": 2.0,
                        "event": {
                            "type": "goal_turn_started",
                            "sequence": 1,
                            "goal_id": "goal-artifact",
                            "session_id": "sess-artifact",
                            "status": "active",
                            "data": {
                                "goal_id": "goal-artifact",
                                "session_id": "sess-artifact",
                                "status": "active",
                                "artifacts": [
                                    {
                                        "artifact_id": "artifact-1",
                                        "kind": "diff",
                                        "description": "planned diff",
                                        "uri": "raygent://artifact/1",
                                        "metadata": {
                                            "line_count": 3,
                                            "content": "raw file payload",
                                        },
                                    }
                                ],
                            },
                        },
                    },
                ),
            )

            async def _run() -> None:
                app = ControlApp(str(root), state_path=str(root / "state.json"))
                async with app.run_test(size=(140, 36)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, ControlScreen)
                    composer = screen.query_one("#control-composer", Input)
                    goal_panel = screen.query_one("#control-inspector-goals", Static)
                    artifact_panel = screen.query_one(
                        "#control-inspector-artifacts", Static
                    )
                    status = screen.query_one(
                        "#control-command-palette-status", Static
                    )

                    goal_ref = screen._selected_detail.spine.goals[0].ref
                    screen._selected_object_ref = goal_ref
                    composer.value = "/details"
                    screen.on_input_submitted(
                        Input.Submitted(composer, composer.value)
                    )

                    rendered_goal = str(goal_panel.render())
                    self.assertIn("Type: goal", rendered_goal)
                    self.assertIn("Goal: goal-artifact", rendered_goal)
                    self.assertIn("Continuation: can continue", rendered_goal)
                    self.assertIn("pause/resume/cancel disabled", rendered_goal)

                    composer.value = "/goal"
                    screen.on_input_submitted(
                        Input.Submitted(composer, composer.value)
                    )
                    self.assertIn(
                        "no attached Raygent GoalRuntime handle",
                        str(status.render()),
                    )

                    artifact_ref = screen._selected_detail.spine.artifacts[0].ref
                    screen._selected_object_ref = artifact_ref
                    composer.value = "/details"
                    screen.on_input_submitted(
                        Input.Submitted(composer, composer.value)
                    )

                    rendered = str(artifact_panel.render())
                    self.assertIn("Type: artifact", rendered)
                    self.assertIn("Kind: diff", rendered)
                    self.assertIn("Description: planned diff", rendered)
                    self.assertIn("line_count=3", rendered)
                    self.assertNotIn("raw file payload", rendered)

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
