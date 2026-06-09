from __future__ import annotations

import asyncio
import importlib
import sys
import tempfile
import textwrap
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from textual.widgets import DataTable

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow
from raygent_tui.adapters.sdk import SDKSessionAdapter
from raygent_tui.live_sdk import (
    LivePermissionController,
    LiveSDKLaunchConfig,
    ProviderLoadError,
    create_live_sdk_session,
    load_provider,
)
from raygent_tui.tui import LiveSDKApp
from raygent_tui.views.decisions import PermissionDecisionDialog
from raygent_tui.views.live_sdk import LiveSDKScreen


class _FakeSDKSession:
    session_id = "live-sdk-test"
    config = SimpleNamespace(model="demo-model")

    def __init__(self, events: list[object], *, delay: float = 0.0) -> None:
        self.events = events
        self.delay = delay
        self.prompts: list[str] = []

    async def run(self, prompt: str, *, callbacks: object | None = None):
        self.prompts.append(prompt)
        for event in self.events:
            if self.delay:
                await asyncio.sleep(self.delay)
            on_message = getattr(callbacks, "on_message", None)
            if callable(on_message):
                on_message(event)
            yield event


class _FakeAttachedSession:
    session_id = "live-sdk-test"
    output_dir = "/tmp/raygent-output"
    transcript_path = "/tmp/raygent-transcript.jsonl"

    def __init__(
        self,
        events: list[object],
        *,
        delay: float = 0.0,
        permission_flow: object | None = None,
    ) -> None:
        self._events = events
        self._delay = delay
        self.permission_flow = permission_flow
        self.is_closed = False
        self.abort_called = False
        self.close_kwargs: dict[str, object] | None = None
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
            _FakeSDKSession(self._events, delay=self._delay),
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
        self.is_closed = True
        return True


def _events() -> list[object]:
    return [
        {
            "type": "system",
            "subtype": "init",
            "session_id": "live-sdk-test",
            "model": "demo-model",
            "tools": [],
            "created_at": 1.0,
        },
        {
            "type": "assistant",
            "session_id": "live-sdk-test",
            "message": {"role": "assistant", "content": "live sdk reply"},
            "created_at": 2.0,
        },
        {
            "type": "result",
            "subtype": "success",
            "session_id": "live-sdk-test",
            "result": "done",
            "usage": {"input_tokens": 3, "output_tokens": 2},
            "created_at": 3.0,
        },
    ]


@dataclass(frozen=True)
class _PermissionTool:
    name: str = "Write"


@dataclass(frozen=True)
class _PermissionInput:
    path: str = "README.md"
    content: str = "updated"

    def model_dump(self):
        return {"path": self.path, "content": self.content}


@dataclass(frozen=True)
class _PermissionContext:
    mode: str = "default"


@dataclass(frozen=True)
class _ToolUseContext:
    session_id: str = "live-sdk-test"
    agent_id: str | None = "agent-main"
    cwd: str = "/repo"


@dataclass(frozen=True)
class _AskDecision:
    behavior: str = "ask"
    message: str = "Permission required."
    decision_reason: str = "test reason"
    suggestions: tuple[object, ...] = ()


@dataclass(frozen=True)
class _PermissionRequest:
    tool: object = _PermissionTool()
    input: object = _PermissionInput()
    tool_use_context: object = _ToolUseContext()
    permission_context: object = _PermissionContext()
    decision: object = _AskDecision()
    description: str = "Write README.md"
    tool_use_id: str = "tu-write"


class LiveSDKTests(unittest.TestCase):
    def test_provider_loader_accepts_factory_import_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            module_path = Path(tmp_dir) / "provider_module.py"
            module_path.write_text(
                textwrap.dedent(
                    """
                    class Provider:
                        async def complete(self, request): ...
                        def stream(self, request): ...
                        async def count_tokens(self, request): ...
                        def resolve_model(self, requested, context): ...
                        def model_info(self, model): ...
                        def classify_error(self, error): ...

                    def build_provider():
                        return Provider()
                    """
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, tmp_dir)
            try:
                importlib.invalidate_caches()
                provider = load_provider("provider_module:build_provider")
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

        self.assertTrue(callable(getattr(provider, "complete", None)))
        self.assertTrue(callable(getattr(provider, "stream", None)))

    def test_provider_loader_rejects_invalid_import_syntax(self) -> None:
        with self.assertRaisesRegex(ProviderLoadError, "module:attribute"):
            load_provider("provider_module")

    def test_create_live_sdk_session_uses_tools_none(self) -> None:
        sentinel = object()
        with tempfile.TemporaryDirectory() as tmp_dir:
            module_path = Path(tmp_dir) / "provider_module.py"
            module_path.write_text(
                textwrap.dedent(
                    """
                    class Provider:
                        async def complete(self, request): ...
                        def stream(self, request): ...
                        async def count_tokens(self, request): ...
                        def resolve_model(self, requested, context): ...
                        def model_info(self, model): ...
                        def classify_error(self, error): ...

                    provider = Provider()
                    """
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, tmp_dir)
            try:
                importlib.invalidate_caches()
                with patch(
                    "raygent_tui.live_sdk.create_raygent_sdk_session",
                    return_value=sentinel,
                ) as create_session:
                    attached = create_live_sdk_session(
                        LiveSDKLaunchConfig(
                            provider="provider_module:provider",
                            model="demo-model",
                            prompt="hello",
                            cwd="/work",
                            session_id="session-1",
                            context="project",
                        )
                    )
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

        self.assertIs(attached, sentinel)
        create_session.assert_called_once()
        _, kwargs = create_session.call_args
        self.assertTrue(callable(getattr(kwargs["provider"], "complete", None)))
        self.assertEqual(kwargs["model"], "demo-model")
        self.assertEqual(kwargs["cwd"], "/work")
        self.assertEqual(kwargs["session_id"], "session-1")
        self.assertEqual(kwargs["tools"], "none")
        self.assertEqual(kwargs["context"], "project")

    def test_create_live_sdk_session_forwards_tool_profile_and_permissions(self) -> None:
        sentinel = object()
        profile_options = object()
        permission_context = object()
        permission_responder = object()
        with tempfile.TemporaryDirectory() as tmp_dir:
            module_path = Path(tmp_dir) / "provider_module.py"
            module_path.write_text(
                textwrap.dedent(
                    """
                    class Provider:
                        async def complete(self, request): ...
                        def stream(self, request): ...
                        async def count_tokens(self, request): ...
                        def resolve_model(self, requested, context): ...
                        def model_info(self, model): ...
                        def classify_error(self, error): ...

                    provider = Provider()
                    """
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, tmp_dir)
            try:
                importlib.invalidate_caches()
                with (
                    patch(
                        "raygent_tui.live_sdk.create_raygent_sdk_session",
                        return_value=sentinel,
                    ) as create_session,
                    patch(
                        "raygent_tui.live_sdk._tool_profile_options",
                        return_value=profile_options,
                    ) as tool_profile_options,
                    patch(
                        "raygent_tui.live_sdk._permission_context",
                        return_value=permission_context,
                    ) as permission_context_factory,
                ):
                    attached = create_live_sdk_session(
                        LiveSDKLaunchConfig(
                            provider="provider_module:provider",
                            model="demo-model",
                            prompt="hello",
                            cwd="/work",
                            tools="project",
                            enable_bash=True,
                            permission_mode="acceptEdits",
                        ),
                        permission_responder=permission_responder,
                    )
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

        self.assertIs(attached, sentinel)
        tool_profile_options.assert_called_once_with(enable_bash=True)
        permission_context_factory.assert_called_once_with(mode="acceptEdits")
        _, kwargs = create_session.call_args
        self.assertEqual(kwargs["tools"], "project")
        self.assertIs(kwargs["tool_profile_options"], profile_options)
        self.assertIs(kwargs["permission_context"], permission_context)
        self.assertIs(kwargs["permission_responder"], permission_responder)

    def test_live_sdk_app_runs_prompt_and_renders_timeline(self) -> None:
        attached = _FakeAttachedSession(_events())

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.pause(0.5)
                self.assertIsInstance(app.screen, LiveSDKScreen)
                timeline = app.screen.query_one("#sdk-live-timeline", DataTable)
                self.assertEqual(timeline.row_count, 3)

        asyncio.run(_run())

        self.assertEqual(attached.run_prompts, ["Say hello"])
        self.assertTrue(attached.is_closed)
        self.assertEqual(
            attached.close_kwargs,
            {"drain_memory_extractions_timeout_s": 0.1},
        )

    def test_live_sdk_screen_abort_calls_attached_session(self) -> None:
        attached = _FakeAttachedSession(_events(), delay=0.2)

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.press("a")
                await pilot.pause()

        asyncio.run(_run())

        self.assertTrue(attached.abort_called)

    def test_live_sdk_screen_routes_permission_ask_to_modal(self) -> None:
        controller = LivePermissionController()
        flow = OperatorPermissionDecisionFlow(
            controller.respond,
            session_id="live-sdk-test",
            label="SDK Live Test",
        )
        attached = _FakeAttachedSession(
            _events(),
            delay=0.2,
            permission_flow=flow,
        )

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
                permission_controller=controller,
            )
            async with app.run_test(size=(120, 30)) as pilot:
                ask_task = asyncio.create_task(flow.ask(_PermissionRequest()))
                await pilot.pause()
                self.assertIsInstance(app.screen, PermissionDecisionDialog)
                await pilot.press("a")
                decision = await asyncio.wait_for(ask_task, timeout=1.0)
                await pilot.pause()
                self.assertEqual(getattr(decision, "behavior", None), "allow")
                self.assertIsInstance(app.screen, LiveSDKScreen)
                session = flow.get_session("live-sdk-test")
                self.assertEqual(session.decisions[0].state, "allowed")

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
