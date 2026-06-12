from __future__ import annotations

import asyncio
import unittest
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow


@dataclass(frozen=True)
class FakeTool:
    name: str = "Write"


@dataclass(frozen=True)
class FakeInput:
    path: str
    content: str

    def model_dump(self) -> dict[str, str]:
        return {"path": self.path, "content": self.content}


@dataclass(frozen=True)
class FakeToolUseContext:
    session_id: str = "sess-live"
    agent_id: str | None = "agent-main"
    cwd: str = "/repo"


@dataclass(frozen=True)
class FakePermissionContext:
    mode: str = "default"


@dataclass(frozen=True)
class FakeAskDecision:
    behavior: Literal["ask"] = "ask"
    message: str = "Permission required to use Write."
    decision_reason: str = "Path is outside allowed working directories"
    suggestions: tuple[object, ...] = ("allow once",)
    blocked_path: str | None = "/repo/README.md"


@dataclass(frozen=True)
class FakeAllowDecision:
    behavior: Literal["allow"] = "allow"
    message: str = "operator allowed"
    updated_input: dict[str, Any] | None = None
    decision_reason: str = "operator"


@dataclass(frozen=True)
class FakeDenyDecision:
    behavior: Literal["deny"] = "deny"
    message: str = "operator denied"
    decision_reason: str = "operator"


@dataclass(frozen=True)
class FakePermissionRequest:
    tool: FakeTool
    input: FakeInput
    tool_use_context: FakeToolUseContext
    permission_context: FakePermissionContext
    decision: FakeAskDecision
    description: str
    tool_use_id: str


@dataclass(frozen=True)
class FakePermissionRuleValue:
    tool_name: str
    rule_content: str | None = None


@dataclass(frozen=True)
class FakeAddPermissionRules:
    destination: str
    rules: tuple[FakePermissionRuleValue, ...]
    behavior: str
    type: Literal["addRules"] = "addRules"


@dataclass(frozen=True)
class FakeReplacePermissionRules:
    destination: str
    rules: tuple[FakePermissionRuleValue, ...]
    behavior: str
    type: Literal["replaceRules"] = "replaceRules"


@dataclass(frozen=True)
class FakeRemovePermissionRules:
    destination: str
    rules: tuple[FakePermissionRuleValue, ...]
    behavior: str
    type: Literal["removeRules"] = "removeRules"


@dataclass(frozen=True)
class FakeAddWorkingDirectories:
    destination: str
    directories: tuple[str, ...]
    type: Literal["addDirectories"] = "addDirectories"


@dataclass(frozen=True)
class FakeRemoveWorkingDirectories:
    destination: str
    directories: tuple[str, ...]
    type: Literal["removeDirectories"] = "removeDirectories"


@dataclass(frozen=True)
class FakeSetPermissionMode:
    destination: str
    mode: str
    type: Literal["setMode"] = "setMode"


def _request() -> FakePermissionRequest:
    return FakePermissionRequest(
        tool=FakeTool("Write"),
        input=FakeInput(path="README.md", content="updated"),
        tool_use_context=FakeToolUseContext(),
        permission_context=FakePermissionContext(mode="default"),
        decision=FakeAskDecision(),
        description="Write README.md",
        tool_use_id="tu-write",
    )


class OperatorPermissionDecisionFlowTests(unittest.TestCase):
    def test_pending_request_is_visible_until_operator_resolves(self) -> None:
        async def run() -> None:
            seen_pending = asyncio.Event()
            release = asyncio.Event()
            allow = FakeAllowDecision(updated_input={"path": "README.md"})

            async def responder(summary, request):
                self.assertEqual(summary.id, "permission:tu-write")
                self.assertIs(request, permission_request)
                seen_pending.set()
                await release.wait()
                return allow

            flow = OperatorPermissionDecisionFlow(
                responder,
                session_id="sess-live",
                label="Live permissions",
                clock=lambda: 10.0,
            )
            task = asyncio.create_task(flow.ask(permission_request))
            await seen_pending.wait()

            pending_session = flow.get_session("sess-live")
            self.assertEqual([summary.id for summary in flow.list_sessions()], ["sess-live"])
            self.assertEqual(len(pending_session.decisions), 1)
            self.assertEqual(pending_session.decisions[0].state, "pending")
            self.assertEqual(pending_session.decisions[0].tool_name, "Write")
            self.assertEqual(
                pending_session.decisions[0].tool_input,
                {"path": "README.md", "content": "updated"},
            )
            self.assertEqual(
                pending_session.decisions[0].affected_scope,
                "/repo/README.md",
            )
            self.assertEqual(
                pending_session.decisions[0].choices,
                ("allow", "deny", "allow once"),
            )
            self.assertEqual(pending_session.timeline[0].kind, "runtime.permission")
            self.assertEqual(pending_session.timeline[0].title, "Permission requested: Write")

            release.set()
            returned = await task

            self.assertIs(returned, allow)
            resolved_session = flow.get_session("sess-live")
            self.assertEqual(len(resolved_session.decisions), 1)
            self.assertEqual(resolved_session.decisions[0].state, "allowed")
            self.assertIn("response=allow", resolved_session.decisions[0].detail)
            self.assertEqual(
                [event.title for event in resolved_session.timeline],
                ["Permission requested: Write", "Permission allowed: Write"],
            )
            self.assertEqual(resolved_session.timeline[1].source_type, "permission.decision")
            self.assertEqual(resolved_session.timeline[1].debug["response"]["behavior"], "allow")
            self.assertEqual(len(flow.raw_entries("sess-live")), 2)

        permission_request = _request()
        asyncio.run(run())

    def test_real_raygent_style_permission_suggestions_become_choices(self) -> None:
        request = _request()
        request = FakePermissionRequest(
            tool=request.tool,
            input=request.input,
            tool_use_context=request.tool_use_context,
            permission_context=request.permission_context,
            decision=FakeAskDecision(
                suggestions=(
                    FakeAddPermissionRules(
                        destination="session",
                        rules=(FakePermissionRuleValue("Write", "README.md"),),
                        behavior="allow",
                    ),
                    FakeReplacePermissionRules(
                        destination="projectSettings",
                        rules=(FakePermissionRuleValue("Read", "/repo"),),
                        behavior="ask",
                    ),
                    FakeRemovePermissionRules(
                        destination="localSettings",
                        rules=(FakePermissionRuleValue("Bash", "npm test"),),
                        behavior="deny",
                    ),
                    FakeAddWorkingDirectories(
                        destination="localSettings",
                        directories=("/repo",),
                    ),
                    FakeRemoveWorkingDirectories(
                        destination="session",
                        directories=("/tmp/old",),
                    ),
                    FakeSetPermissionMode(destination="session", mode="acceptEdits"),
                    FakeSetPermissionMode(
                        destination="session",
                        mode="bypassPermissions",
                    ),
                )
            ),
            description=request.description,
            tool_use_id=request.tool_use_id,
        )

        async def responder(summary, _request):
            self.assertEqual(
                summary.choices,
                (
                    "allow",
                    "deny",
                    "add allow rule: Write(README.md) [session]",
                    "replace ask rule: Read(/repo) [projectSettings]",
                    "remove deny rule: Bash(npm test) [localSettings]",
                    "add directory: /repo [localSettings]",
                    "remove directory: /tmp/old [session]",
                    "set mode acceptEdits [session]",
                ),
            )
            self.assertNotIn("bypassPermissions", " ".join(summary.choices))
            return FakeAllowDecision()

        flow = OperatorPermissionDecisionFlow(responder, session_id="sess-live")
        asyncio.run(flow.ask(request))

    def test_denial_response_is_auditable_in_timeline(self) -> None:
        deny = FakeDenyDecision()

        async def responder(_summary, _request):
            return deny

        flow = OperatorPermissionDecisionFlow(responder, session_id="sess-live")
        returned = asyncio.run(flow.ask(_request()))

        session = flow.get_session("sess-live")
        self.assertIs(returned, deny)
        self.assertEqual(session.decisions[0].state, "denied")
        self.assertIn("operator denied", session.decisions[0].detail)
        self.assertEqual(session.timeline[-1].title, "Permission denied: Write")
        self.assertEqual(session.timeline[-1].severity, "warning")
        self.assertEqual(session.timeline[-1].debug["response"]["behavior"], "deny")

    def test_permission_debug_accepts_frozen_raygent_json(self) -> None:
        request = _request()
        frozen_request = FakePermissionRequest(
            tool=request.tool,
            input=MappingProxyType({"path": "README.md", "content": "updated"}),
            tool_use_context=request.tool_use_context,
            permission_context=request.permission_context,
            decision=request.decision,
            description=request.description,
            tool_use_id=request.tool_use_id,
        )

        async def responder(_summary, _request):
            return FakeAllowDecision()

        flow = OperatorPermissionDecisionFlow(responder, session_id="sess-live")
        asyncio.run(flow.ask(frozen_request))

        session = flow.get_session("sess-live")
        self.assertEqual(
            session.timeline[0].debug["request"]["input"]["path"],
            "README.md",
        )

    def test_responder_must_return_raygent_allow_or_deny_decision_shape(self) -> None:
        async def responder(_summary, _request):
            return {"behavior": "allow"}

        flow = OperatorPermissionDecisionFlow(responder, session_id="sess-live")

        with self.assertRaisesRegex(TypeError, "allow or deny"):
            asyncio.run(flow.ask(_request()))

        session = flow.get_session("sess-live")
        self.assertEqual(session.decisions[0].state, "pending")
        self.assertEqual(len(session.timeline), 1)

    def test_responder_cannot_return_unresolved_ask_decision(self) -> None:
        async def responder(_summary, _request):
            return FakeAskDecision()

        flow = OperatorPermissionDecisionFlow(responder, session_id="sess-live")

        with self.assertRaisesRegex(TypeError, "allow or deny"):
            asyncio.run(flow.ask(_request()))


if __name__ == "__main__":
    unittest.main()
