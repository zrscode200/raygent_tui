from __future__ import annotations

import sys

from textual.app import App

from .live_sdk import LivePermissionController
from .views.control import ControlScreen, LiveSessionFactory
from .views.decisions import DecisionScreen
from .views.home import HomeScreen
from .views.live import LiveScreen
from .views.live_sdk import LiveSDKScreen


class RaygentTuiApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Operator Workspace"

    def __init__(self, base_dir: str) -> None:
        super().__init__()
        self._base_dir = base_dir

    def on_mount(self) -> None:
        self.push_screen(HomeScreen(self._base_dir))


class LiveDemoApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Live Mission Control"

    def __init__(self) -> None:
        super().__init__()

    def on_mount(self) -> None:
        events = _fake_live_events()
        self.push_screen(LiveScreen(events, label="Live Demo"))


class ControlApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Control Console"

    def __init__(
        self,
        base_dir: str = ".raygent/transcripts",
        *,
        state_path: str | None = None,
        live_session_factory: LiveSessionFactory | None = None,
    ) -> None:
        super().__init__()
        self._base_dir = base_dir
        self._state_path = state_path
        self._live_session_factory = live_session_factory

    def on_mount(self) -> None:
        self.push_screen(
            ControlScreen(
                self._base_dir,
                state_path=self._state_path,
                live_session_factory=self._live_session_factory,
            )
        )


class LiveSDKApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Live SDK Control"

    def __init__(
        self,
        attached: object,
        prompt: str,
        *,
        label: str | None = None,
        session_id: str | None = None,
        permission_controller: LivePermissionController | None = None,
    ) -> None:
        super().__init__()
        self._attached = attached
        self._prompt = prompt
        self._label = label
        self._session_id = session_id
        self._permission_controller = permission_controller

    def on_mount(self) -> None:
        self.push_screen(
            LiveSDKScreen(
                self._attached,
                self._prompt,
                label=self._label,
                session_id=self._session_id,
                permission_controller=self._permission_controller,
            )
        )


def run_tui(base_dir: str) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = RaygentTuiApp(base_dir)
    app.run()
    return 0


def run_live() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = LiveDemoApp()
    app.run()
    return 0


def run_control(
    base_dir: str = ".raygent/transcripts",
    *,
    state_path: str | None = None,
) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = ControlApp(base_dir, state_path=state_path)
    app.run()
    return 0


def run_live_sdk(
    attached: object,
    prompt: str,
    *,
    label: str | None = None,
    session_id: str | None = None,
    permission_controller: LivePermissionController | None = None,
) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = LiveSDKApp(
        attached,
        prompt,
        label=label,
        session_id=session_id,
        permission_controller=permission_controller,
    )
    app.run()
    return 0


class DecisionsDemoApp(App):
    TITLE = "Raygent TUI"
    SUB_TITLE = "Operator Decisions"

    def __init__(self) -> None:
        super().__init__()

    def on_mount(self) -> None:
        self.push_screen(
            DecisionScreen(_fake_decision_requests(), label="Decision Demo")
        )


def run_decisions() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("The TUI requires a terminal.", file=sys.stderr)
        return 2
    app = DecisionsDemoApp()
    app.run()
    return 0


def _fake_live_events() -> list[object]:
    return [
        {
            "type": "system",
            "subtype": "init",
            "session_id": "live",
            "model": "claude-opus-4-7",
            "permission_mode": "default",
            "tools": ["Read", "Write", "Bash"],
            "created_at": 1.0,
        },
        {
            "type": "assistant",
            "session_id": "live",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "I will inspect the codebase."},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "id": "tu-read-1",
                        "input": {"path": "src/main.py"},
                    },
                ],
            },
            "created_at": 2.0,
        },
        {
            "type": "tool_progress",
            "session_id": "live",
            "tool_use_id": "tu-read-1",
            "tool_name": "Read",
            "message": "reading src/main.py",
            "data": {"path": "src/main.py"},
            "created_at": 3.0,
        },
        {
            "type": "assistant",
            "session_id": "live",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "I see the issue. Let me fix it."},
                    {
                        "type": "tool_use",
                        "name": "Write",
                        "id": "tu-write-1",
                        "input": {"path": "src/main.py", "content": "fixed"},
                    },
                ],
            },
            "created_at": 4.0,
        },
        {
            "type": "system",
            "subtype": "compact_boundary",
            "session_id": "live",
            "kind": "autocompact",
            "summary": "Context window approaching limit; summarizing earlier turns.",
            "created_at": 5.0,
        },
        {
            "type": "task_notifications",
            "session_id": "live",
            "message": {
                "role": "user",
                "content": (
                    "[background task signals]\n"
                    "task=task_compiler kind=completed\n"
                    "compilation passed"
                ),
            },
            "created_at": 6.0,
        },
        {
            "type": "system",
            "subtype": "permission_denial",
            "session_id": "live",
            "tool_use_id": "tu-write-1",
            "tool_name": "Write",
            "tool_input": {"path": "src/main.py"},
            "reason": "operator denied write to src/main.py",
            "created_at": 7.0,
        },
        {
            "type": "result",
            "subtype": "success",
            "session_id": "live",
            "is_error": False,
            "num_turns": 4,
            "result": "Task completed with 1 permission denial.",
            "usage": {
                "input_tokens": 2500,
                "output_tokens": 800,
                "cost_usd": 0.05,
            },
            "permission_denials": [
                {
                    "tool_use_id": "tu-write-1",
                    "tool_name": "Write",
                    "tool_input": {"path": "src/main.py"},
                    "reason": "operator denied write to src/main.py",
                }
            ],
            "created_at": 8.0,
        },
    ]


def _fake_decision_requests() -> list[object]:
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class _Tool:
        name: str

    @dataclass(frozen=True)
    class _Input:
        path: str
        content: str = ""

        def model_dump(self):
            return {"path": self.path, "content": self.content}

    @dataclass(frozen=True)
    class _ToolUseContext:
        session_id: str = "live"
        agent_id: str | None = "agent-main"
        cwd: str = "/repo"

    @dataclass(frozen=True)
    class _PermissionContext:
        mode: str = "default"

    @dataclass(frozen=True)
    class _AskDecision:
        behavior: str = "ask"
        message: str = ""
        decision_reason: str = ""
        suggestions: tuple[object, ...] = ()
        blocked_path: str | None = None

    @dataclass(frozen=True)
    class _PermissionRequest:
        tool: object
        input: object
        tool_use_context: object
        permission_context: object
        decision: object
        description: str
        tool_use_id: str

    return [
        _PermissionRequest(
            tool=_Tool("Write"),
            input=_Input(path="src/main.py", content="fixed code"),
            tool_use_context=_ToolUseContext(),
            permission_context=_PermissionContext(),
            decision=_AskDecision(
                message="Permission required to use Write.",
                decision_reason="Path is outside allowed working directories",
                suggestions=("allow", "allow once"),
                blocked_path="/repo/src/main.py",
            ),
            description="Write src/main.py",
            tool_use_id="tu-write",
        ),
        _PermissionRequest(
            tool=_Tool("Bash"),
            input=_Input(path=".", content="pip install requests"),
            tool_use_context=_ToolUseContext(),
            permission_context=_PermissionContext(),
            decision=_AskDecision(
                message="Permission required to run Bash.",
                decision_reason="Command installs a new dependency",
                suggestions=("allow", "deny"),
            ),
            description="Bash: pip install requests",
            tool_use_id="tu-bash",
        ),
        _PermissionRequest(
            tool=_Tool("Read"),
            input=_Input(path="/etc/passwd"),
            tool_use_context=_ToolUseContext(),
            permission_context=_PermissionContext(),
            decision=_AskDecision(
                message="Permission required to read sensitive file.",
                decision_reason="Path is outside project directory",
                suggestions=("deny",),
                blocked_path="/etc/passwd",
            ),
            description="Read /etc/passwd",
            tool_use_id="tu-read",
        ),
    ]
