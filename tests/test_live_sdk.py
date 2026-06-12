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

from textual.widgets import DataTable, Input, Static

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow
from raygent_tui.adapters.sdk import SDKSessionAdapter
from raygent_tui.live_sdk import (
    LivePermissionController,
    LiveSDKLaunchConfig,
    ProviderLoadError,
    create_live_sdk_session,
    load_provider,
    runtime_profile_from_launch,
)
from raygent_tui.live_control import LiveSDKController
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
        events_by_prompt: dict[str, list[object]] | None = None,
        cwd: str = "/repo",
        tool_profile: str = "project",
        context_profile: str = "project",
        runtime_metadata: dict[str, object] | None = None,
        factory_mode: str = "RaygentFactory",
        close_error: Exception | None = None,
    ) -> None:
        self._events = events
        self._delay = delay
        self._events_by_prompt = events_by_prompt or {}
        self.permission_flow = permission_flow
        self.cwd = cwd
        self.tool_profile = tool_profile
        self.context_profile = context_profile
        self.runtime_metadata = runtime_metadata or {}
        self.factory_mode = factory_mode
        self.is_closed = False
        self.abort_called = False
        self.close_kwargs: dict[str, object] | None = None
        self.close_error = close_error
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
        events = self._events_by_prompt.get(prompt, self._events)
        return await SDKSessionAdapter.run_prompt(
            _FakeSDKSession(events, delay=self._delay),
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


def _untimed_events(reply: str) -> list[object]:
    return [
        {
            "type": "system",
            "subtype": "init",
            "session_id": "live-sdk-test",
            "model": "demo-model",
            "tools": [],
        },
        {
            "type": "assistant",
            "session_id": "live-sdk-test",
            "message": {"role": "assistant", "content": reply},
        },
        {
            "type": "result",
            "subtype": "success",
            "session_id": "live-sdk-test",
            "result": f"{reply} done",
            "usage": {"input_tokens": 3, "output_tokens": 2},
        },
    ]


def _inspector_events() -> list[object]:
    return [
        *_events()[:2],
        {
            "type": "task_notifications",
            "session_id": "live-sdk-test",
            "message": {
                "role": "user",
                "content": (
                    "[background task signals]\n"
                    "task=task-review kind=completed\n"
                    "review finished"
                ),
            },
            "created_at": 2.5,
        },
        {
            "type": "result",
            "subtype": "success",
            "session_id": "live-sdk-test",
            "result": "done",
            "permission_denials": [
                {
                    "tool_use_id": "tu-write",
                    "tool_name": "Write",
                    "tool_input": {"path": "secret.txt", "content": "raw"},
                    "reason": "operator denied",
                }
            ],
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

    def test_provider_loader_rejects_factory_that_requires_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            module_path = Path(tmp_dir) / "provider_module.py"
            module_path.write_text(
                textwrap.dedent(
                    """
                    def build_provider(required):
                        return required
                    """
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, tmp_dir)
            try:
                importlib.invalidate_caches()
                with self.assertRaisesRegex(
                    ProviderLoadError,
                    "must be callable with no arguments",
                ):
                    load_provider("provider_module:build_provider")
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

    def test_provider_loader_wraps_factory_setup_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            module_path = Path(tmp_dir) / "provider_module.py"
            module_path.write_text(
                textwrap.dedent(
                    """
                    def build_provider():
                        raise RuntimeError("missing API key")
                    """
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, tmp_dir)
            try:
                importlib.invalidate_caches()
                with self.assertRaisesRegex(
                    ProviderLoadError,
                    "Provider factory 'provider_module:build_provider' failed: missing API key",
                ):
                    load_provider("provider_module:build_provider")
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

    def test_example_fake_provider_satisfies_provider_contract(self) -> None:
        provider = load_provider("examples.live_sdk_fake_provider:build_provider")

        self.assertTrue(callable(getattr(provider, "complete", None)))
        self.assertTrue(callable(getattr(provider, "stream", None)))
        self.assertEqual(provider.resolve_model("demo-model", object()), "demo-model")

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
        self.assertEqual(kwargs["tool_profile"], "none")
        self.assertEqual(kwargs["context_profile"], "project")
        self.assertEqual(kwargs["runtime_metadata"]["provider_profile"], "Custom provider")
        self.assertEqual(
            kwargs["runtime_metadata"]["config_style"],
            "RaygentFactoryConfig grouped options",
        )

    def test_create_live_sdk_session_uses_deepseek_profile_default_model(self) -> None:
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
                            model=None,
                            prompt="hello",
                            cwd="/work",
                            provider_profile="deepseek",
                        )
                    )
            finally:
                sys.path.remove(tmp_dir)
                sys.modules.pop("provider_module", None)

        self.assertIs(attached, sentinel)
        _, kwargs = create_session.call_args
        self.assertEqual(kwargs["model"], "deepseek-v4-flash")
        self.assertEqual(kwargs["runtime_metadata"]["provider_profile"], "DeepSeek")
        self.assertEqual(kwargs["runtime_metadata"]["provider_profile_id"], "deepseek")
        self.assertEqual(kwargs["runtime_metadata"]["credential_hint"], "DEEPSEEK_API_KEY")

    def test_runtime_profile_uses_provider_profile_default_provider(self) -> None:
        runtime_profile = runtime_profile_from_launch(
            LiveSDKLaunchConfig(
                provider=None,
                model=None,
                prompt="hello",
                cwd="/work",
                provider_profile="deepseek",
            )
        )

        self.assertEqual(
            runtime_profile.provider_import,
            "raygent_tui.providers.deepseek:build_provider",
        )
        self.assertEqual(runtime_profile.model, "deepseek-v4-flash")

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
        self.assertEqual(kwargs["context"], "none")
        self.assertEqual(kwargs["tool_profile"], "project")
        self.assertEqual(kwargs["context_profile"], "none")
        self.assertIs(kwargs["tool_profile_options"], profile_options)
        self.assertIs(kwargs["permission_context"], permission_context)
        self.assertIs(kwargs["permission_responder"], permission_responder)

    def test_live_sdk_controller_runs_prompt_and_emits_snapshot(self) -> None:
        attached = _FakeAttachedSession(_events())
        controller = LiveSDKController(
            attached,
            "Say hello",
            label="SDK Live Test",
            session_id="live-sdk-test",
        )
        recorded: list[object] = []

        async def _run() -> None:
            turn_number = controller.begin_turn("Say hello")
            self.assertEqual(turn_number, 1)

            snapshot = await controller.run_turn(
                "Say hello",
                on_recorded=recorded.append,
            )

            self.assertEqual(attached.run_prompts, ["Say hello"])
            self.assertEqual(len(recorded), 3)
            self.assertEqual(snapshot.session_id, "live-sdk-test")
            self.assertEqual(snapshot.state, "ready")
            self.assertEqual(snapshot.event_count, 3)
            self.assertEqual(snapshot.session.summary.message_count, 1)
            self.assertIn("SDK Live Test ready - 3 events", snapshot.status)
            self.assertIn("Turn: 1", snapshot.meta_lines)
            self.assertIn("Session: live-sdk-test", snapshot.inspector)

        asyncio.run(_run())

    def test_live_sdk_controller_abort_and_close_delegate_to_session(self) -> None:
        attached = _FakeAttachedSession(_events())
        controller = LiveSDKController(
            attached,
            "Say hello",
            label="SDK Live Test",
            session_id="live-sdk-test",
        )

        async def _run() -> None:
            controller.request_abort()
            self.assertTrue(controller.turn_aborted)
            self.assertTrue(attached.abort_called)

            error = await controller.close_after_abort()

            self.assertIsNone(error)
            self.assertFalse(controller.accepting_prompts)
            self.assertTrue(controller.attached_closed)
            self.assertTrue(attached.is_closed)
            self.assertEqual(
                attached.close_kwargs,
                {"drain_memory_extractions_timeout_s": 0.1},
            )

        asyncio.run(_run())

    def test_live_sdk_controller_run_turn_reports_abort_before_close(self) -> None:
        attached = _FakeAttachedSession(_events())
        controller = LiveSDKController(
            attached,
            "Say hello",
            label="SDK Live Test",
            session_id="live-sdk-test",
        )

        async def _run() -> None:
            controller.begin_turn("Say hello")

            def _request_abort(_message: object) -> None:
                if not controller.turn_aborted:
                    controller.request_abort()

            snapshot = await controller.run_turn(
                "Say hello",
                on_recorded=_request_abort,
            )

            self.assertEqual(snapshot.state, "aborted")
            self.assertFalse(snapshot.attached_closed)
            self.assertTrue(snapshot.accepting_prompts)
            self.assertFalse(attached.is_closed)
            self.assertTrue(attached.abort_called)

            close_error = await controller.close_after_abort()
            self.assertIsNone(close_error)
            closed_snapshot = controller.snapshot(state="aborted_closed")
            self.assertEqual(closed_snapshot.state, "aborted_closed")
            self.assertTrue(closed_snapshot.attached_closed)
            self.assertFalse(closed_snapshot.accepting_prompts)
            self.assertTrue(attached.is_closed)

        asyncio.run(_run())

    def test_live_sdk_controller_resolves_permission_asks(self) -> None:
        permission_controller = LivePermissionController()
        attached = _FakeAttachedSession(_events())
        controller = LiveSDKController(
            attached,
            "Say hello",
            label="SDK Live Test",
            session_id="live-sdk-test",
            permission_controller=permission_controller,
        )
        expected_decision = object()

        async def _run() -> None:
            response_task = asyncio.create_task(
                permission_controller.respond("Allow write?", object())
            )
            ask = await asyncio.wait_for(controller.next_permission_ask(), timeout=1.0)
            self.assertIsNotNone(ask)
            controller.resolve_permission_ask(ask, expected_decision)

            decision = await asyncio.wait_for(response_task, timeout=1.0)
            self.assertIs(decision, expected_decision)

        asyncio.run(_run())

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
                prompt_input = app.screen.query_one("#sdk-live-input", Input)
                self.assertFalse(prompt_input.disabled)
                self.assertFalse(attached.is_closed)

        asyncio.run(_run())

        self.assertEqual(attached.run_prompts, ["Say hello"])
        self.assertTrue(attached.is_closed)
        self.assertEqual(
            attached.close_kwargs,
            {"drain_memory_extractions_timeout_s": 0.1},
        )

    def test_live_sdk_screen_submits_follow_up_prompt_in_same_session(self) -> None:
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
                prompt_input = app.screen.query_one("#sdk-live-input", Input)
                timeline = app.screen.query_one("#sdk-live-timeline", DataTable)
                self.assertEqual(timeline.row_count, 3)

                prompt_input.focus()
                prompt_input.value = "Follow up"
                await pilot.press("enter")
                await pilot.pause(0.5)

                self.assertEqual(attached.run_prompts, ["Say hello", "Follow up"])
                self.assertEqual(timeline.row_count, 6)
                self.assertFalse(prompt_input.disabled)
                self.assertFalse(attached.is_closed)

        asyncio.run(_run())

        self.assertTrue(attached.is_closed)
        self.assertEqual(
            attached.close_kwargs,
            {"drain_memory_extractions_timeout_s": 0.1},
        )

    def test_live_sdk_screen_preserves_untimed_turn_order(self) -> None:
        attached = _FakeAttachedSession(
            [],
            events_by_prompt={
                "Say hello": _untimed_events("first reply"),
                "Follow up": _untimed_events("second reply"),
            },
        )

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.pause(0.5)
                timeline = app.screen.query_one("#sdk-live-timeline", DataTable)
                self.assertIn("first reply", str(timeline.get_row_at(1)))

                prompt_input = app.screen.query_one("#sdk-live-input", Input)
                prompt_input.focus()
                prompt_input.value = "Follow up"
                await pilot.press("enter")
                await pilot.pause(0.5)

                self.assertEqual(timeline.row_count, 6)
                self.assertIn("first reply", str(timeline.get_row_at(1)))
                self.assertIn("second reply", str(timeline.get_row_at(4)))

        asyncio.run(_run())

    def test_live_sdk_screen_renders_compact_runtime_inspector(self) -> None:
        attached = _FakeAttachedSession(
            _inspector_events(),
            cwd="/repo",
            tool_profile="project",
            context_profile="environment",
            runtime_metadata={
                "config_style": "RaygentFactoryConfig grouped options",
                "provider_profile": "DeepSeek",
                "provider_import": "my_deepseek:build_provider",
                "model": "deepseek-v4-flash",
                "permissions": "mode=plan; modal handler",
                "persistence": "Raygent default task outputs; transcript if configured",
                "memory": "not configured",
                "coordinator": "not configured",
                "observability": "Raygent event bus + SDK callbacks",
            },
        )

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(140, 32)) as pilot:
                await pilot.pause(0.5)
                inspector = app.screen.query_one("#sdk-live-inspector", Static)
                rendered = str(inspector.render())
                self.assertIn("Session: live-sdk-test", rendered)
                self.assertIn("Factory: RaygentFactory", rendered)
                self.assertIn("Config: RaygentFactoryConfig grouped options", rendered)
                self.assertIn("Provider: DeepSeek", rendered)
                self.assertIn("Provider import: my_deepseek:build_provider", rendered)
                self.assertIn("Model: deepseek-v4-flash", rendered)
                self.assertIn("Cwd: /repo", rendered)
                self.assertIn("Output: /tmp/raygent-output", rendered)
                self.assertIn(
                    "Transcript: /tmp/raygent-transcript.jsonl",
                    rendered,
                )
                self.assertIn("Closed: False", rendered)
                self.assertIn("Tools: project", rendered)
                self.assertIn("Context: environment", rendered)
                self.assertIn("Permissions: mode=plan; modal handler", rendered)
                self.assertIn("Persistence: Raygent default task outputs", rendered)
                self.assertIn("Memory: not configured", rendered)
                self.assertIn("Coordinator: not configured", rendered)
                self.assertIn("Observability: Raygent event bus", rendered)
                self.assertIn("Tasks: 1", rendered)
                self.assertIn("Decisions: 1", rendered)
                self.assertNotIn("secret.txt", rendered)
                self.assertNotIn("content", rendered)

        asyncio.run(_run())

    def test_live_sdk_screen_abort_calls_attached_session(self) -> None:
        attached = _FakeAttachedSession(_events(), delay=0.05)

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.press("a")
                await pilot.pause(0.4)
                status = app.screen.query_one("#sdk-live-status", Static)
                prompt_input = app.screen.query_one("#sdk-live-input", Input)
                self.assertIn("aborted and closed", str(status.render()))
                self.assertTrue(prompt_input.disabled)
                self.assertTrue(attached.is_closed)

        asyncio.run(_run())

        self.assertTrue(attached.abort_called)

    def test_live_sdk_screen_abort_reports_close_failure(self) -> None:
        attached = _FakeAttachedSession(
            _events(),
            delay=0.05,
            close_error=RuntimeError("close exploded"),
        )

        async def _run() -> None:
            app = LiveSDKApp(
                attached,
                "Say hello",
                label="SDK Live Test",
                session_id="live-sdk-test",
            )
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.press("a")
                await pilot.pause(0.4)
                status = app.screen.query_one("#sdk-live-status", Static)
                prompt_input = app.screen.query_one("#sdk-live-input", Input)
                self.assertIn("close exploded", str(status.render()))
                self.assertNotIn("aborted and closed", str(status.render()))
                self.assertTrue(prompt_input.disabled)
                self.assertFalse(attached.is_closed)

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
