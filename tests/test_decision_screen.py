from __future__ import annotations

import asyncio
import unittest
from dataclasses import dataclass

from textual.widgets import Button, DataTable, Static

from raygent_tui.tui import DecisionsDemoApp
from raygent_tui.views.decisions import DecisionScreen, PermissionDecisionDialog


@dataclass(frozen=True)
class _TestTool:
    name: str


@dataclass(frozen=True)
class _TestInput:
    path: str
    content: str = ""

    def model_dump(self):
        return {"path": self.path, "content": self.content}


@dataclass(frozen=True)
class _TestToolUseContext:
    session_id: str = "live"
    agent_id: str | None = "agent-main"
    cwd: str = "/repo"


@dataclass(frozen=True)
class _TestPermissionContext:
    mode: str = "default"


@dataclass(frozen=True)
class _TestAskDecision:
    behavior: str = "ask"
    message: str = ""
    decision_reason: str = ""
    suggestions: tuple[object, ...] = ()
    blocked_path: str | None = None


@dataclass(frozen=True)
class _TestPermissionRequest:
    tool: object
    input: object
    tool_use_context: object
    permission_context: object
    decision: object
    description: str
    tool_use_id: str


def _make_request(tool_use_id: str, tool_name: str, path: str) -> _TestPermissionRequest:
    return _TestPermissionRequest(
        tool=_TestTool(tool_name),
        input=_TestInput(path=path),
        tool_use_context=_TestToolUseContext(),
        permission_context=_TestPermissionContext(),
        decision=_TestAskDecision(
            message="Permission required.",
            decision_reason="test reason",
            suggestions=("allow", "deny"),
        ),
        description=f"{tool_name} {path}",
        tool_use_id=tool_use_id,
    )


class DecisionScreenTests(unittest.TestCase):
    def test_decision_screen_loads_with_requests(self) -> None:
        requests = [_make_request("tu-1", "Write", "README.md")]

        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = DecisionScreen(requests, label="Test")
                await app.push_screen(screen)
                await pilot.pause()
                self.assertIsInstance(app.screen, PermissionDecisionDialog)

        asyncio.run(_run())

    def test_decision_screen_allows_and_audits(self) -> None:
        requests = [_make_request("tu-1", "Write", "README.md")]

        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = DecisionScreen(requests, label="Test")
                await app.push_screen(screen)
                await pilot.pause()
                await pilot.press("a")
                await pilot.pause()

                self.assertIs(app.screen, screen)
                audit = screen.query_one("#dec-audit", DataTable)
                self.assertTrue(audit.row_count > 0)

        asyncio.run(_run())

    def test_decision_screen_denies_and_audits(self) -> None:
        requests = [_make_request("tu-1", "Bash", "rm -rf")]

        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = DecisionScreen(requests, label="Test")
                await app.push_screen(screen)
                await pilot.pause()
                await pilot.press("d")
                await pilot.pause()

                self.assertIs(app.screen, screen)
                audit = screen.query_one("#dec-audit", DataTable)
                self.assertTrue(audit.row_count > 0)

        asyncio.run(_run())

    def test_permission_dialog_renders_safe_suggestion_choices(self) -> None:
        @dataclass(frozen=True)
        class _Summary:
            source_id: str = "tu-write"
            tool_name: str = "Write"
            reason: str = "test reason"
            prompt: str = "Permission required."
            tool_input: object = None
            affected_scope: str = "README.md"
            choices: tuple[str, ...] = ()

        summary = _Summary(
            tool_input={
                "path": "README.md",
                "content": "secret draft",
                "command": "echo $DEEPSEEK_API_KEY",
            },
            choices=(
                "allow",
                "deny",
                "add allow rule: Write(README.md) [session]",
                "allow once",
                "set mode bypassPermissions [session]",
            ),
        )

        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                loop = asyncio.get_running_loop()
                decision_future: asyncio.Future[object] = loop.create_future()

                def _resolve(decision: object | None) -> None:
                    if not decision_future.done():
                        decision_future.set_result(decision)

                await app.push_screen(
                    PermissionDecisionDialog(summary),
                    callback=_resolve,
                )
                await pilot.pause()

                detail = app.screen.query_one("#dec-dialog-detail", Static)
                rendered_detail = str(detail.render())
                self.assertIn("Input: path=README.md", rendered_detail)
                self.assertNotIn("secret draft", rendered_detail)
                self.assertNotIn("DEEPSEEK", rendered_detail)

                supported = app.screen.query_one(
                    "#dec-dialog-choice-suggestion-0",
                    Button,
                )
                staged = app.screen.query_one(
                    "#dec-dialog-choice-suggestion-1",
                    Button,
                )
                self.assertFalse(supported.disabled)
                self.assertTrue(staged.disabled)
                choice_text = "\n".join(
                    str(button.render())
                    for button in app.screen.query(".dec-dialog-choice")
                )
                self.assertIn("add allow rule", choice_text)
                self.assertIn("Staged: allow once", choice_text)
                self.assertNotIn("bypassPermissions", choice_text)

                self.assertTrue(await pilot.click("#dec-dialog-choice-suggestion-0"))
                decision = await asyncio.wait_for(decision_future, timeout=1.0)
                self.assertEqual(getattr(decision, "behavior", None), "allow")
                self.assertEqual(
                    getattr(decision, "accept_feedback", None),
                    "add allow rule: Write(README.md) [session]",
                )
                self.assertEqual(
                    getattr(decision, "decision_reason", None),
                    "operator selected permission suggestion",
                )

        asyncio.run(_run())

    def test_decisions_demo_app_mounts(self) -> None:
        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                await pilot.pause()
                self.assertIsInstance(app.screen, PermissionDecisionDialog)

        asyncio.run(_run())

    def test_decision_screen_handles_empty_requests(self) -> None:
        async def _run() -> None:
            app = DecisionsDemoApp()
            async with app.run_test(size=(120, 30)) as pilot:
                screen = DecisionScreen([], label="Empty")
                await app.push_screen(screen)
                await pilot.pause()
                self.assertIsInstance(app.screen, DecisionScreen)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
