"""RTUIH-001A gateway session lifecycle tests."""

from __future__ import annotations

import json
import asyncio
import os
import stat
import sys
import threading
import tempfile
import time
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping
from unittest.mock import patch

from raygent_harness.core.task import AppStateStore
from raygent_harness.core.tasks.local_agent import LocalAgentState
from raygent_harness.services.runtime_tasks import (
    JsonRuntimeTaskStore,
    RuntimeTaskRecord,
    RuntimeTaskScope,
)
from raygent_harness.services.state_paths import task_output_state_dir
from raygent_harness.services.task_output import FileTaskOutputStore
from raygent_harness.services.display import (
    DisplayChildSettledPayload,
    DisplayChildStartedPayload,
    DisplayCapabilities,
    DisplayCapability,
    DisplayReplay,
    DisplayScope,
    DisplayToolQueuedPayload,
    DisplayToolSettledPayload,
    DisplayTranscriptAnchor,
    create_display_event,
    create_display_session,
)
from raygent_harness.services.mcp import McpToolCallRequest
from raygent_harness.services.mcp.models import McpToolIdentity
from raygent_harness.tools import AgentToolInput
from raygent_harness.sdk import RaygentSessionBusyError
from tui_gateway.mcp_gateway import (
    McpGatewayServerConfig,
    StdioMcpGatewayClient,
    _StdioMcpSession,
    load_mcp_server_configs,
    mcp_status_payload_from_snapshot,
    mcp_trust_payload,
)

from tui_gateway.permissions import GatewayPermissionBridge
from tui_gateway.server import GatewayServer, event_frame, SESSION_BUSY_ERROR_CODE
from tui_gateway.session import (
    GatewaySessionManager,
    StaticGatewayProvider,
    _assert_recovery_store_cohesion,
)
from tui_gateway.session_catalog import (
    CATALOG_SCHEMA_VERSION,
    SessionCatalogRecord,
    SessionCatalogStore,
    new_catalog_record,
    to_json_dict,
)
from tui_gateway.state_paths import (
    permission_record_dir,
    runtime_event_dir,
    runtime_task_dir,
    transcript_dir,
    tui_export_dir,
    tui_state_dir,
)


def _wait_for_response(frames: list[dict[str, Any]], req_id: int, timeout: float = 2.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for frame in frames:
            if frame.get("id") == req_id:
                return frame
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for response id {req_id}: {frames!r}")


def _wait_for_event(frames: list[dict[str, Any]], event_type: str, timeout: float = 2.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for frame in frames:
            if frame.get("method") == "event" and frame.get("params", {}).get("type") == event_type:
                return frame
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for event {event_type}: {frames!r}")


@dataclass
class FakeConfig:
    model: str
    cwd: str
    budget: object | None = None


@dataclass(frozen=True)
class FakeBudget:
    max_turns: int = 100
    max_budget_usd: float | None = None


@dataclass(frozen=True)
class FakeUsageTotals:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cost_usd: float | None = None
    cost_status: str | None = None
    cost_source: str | None = None


@dataclass(frozen=True)
class FakeKernelEvent:
    type: str
    session_id: str
    agent_id: str | None = None
    source: str = "query_engine"
    content_policy: str = "metadata_only"
    iteration: int | None = None
    data: dict[str, Any] | None = None


class FakeRaygentSession:
    def __init__(
        self,
        *,
        session_id: str,
        model: str,
        cwd: str,
        assistant_text: str | None = None,
        callback_messages: list[object] | None = None,
        kernel_events: list[object] | None = None,
        budget: object | None = None,
        failure: BaseException | None = None,
        close_failure: BaseException | None = None,
        result_num_turns: int | None = None,
        result_sequence: list[object] | None = None,
        result_subtype: str = "success",
        result_usage: object | None = None,
        ctx: object | None = None,
        deps: object | None = None,
        engine: object | None = None,
        handles: object | None = None,
        transcript_scope: object | None = None,
        transcript_store: object | None = None,
    ) -> None:
        self.session_id = session_id
        self.config = FakeConfig(model=model, cwd=cwd, budget=budget)
        if ctx is not None:
            self.ctx = ctx
        if deps is not None:
            self.deps = deps
        if engine is not None:
            self.engine = engine
        if handles is not None:
            self.handles = handles
        if transcript_scope is not None:
            self.transcript_scope = transcript_scope
        if transcript_store is not None:
            self.transcript_store = transcript_store
        self.assistant_text = assistant_text
        self.callback_messages = callback_messages or []
        self.kernel_events = kernel_events or []
        self.failure = failure
        self.close_failure = close_failure
        self.result_num_turns = result_num_turns
        self.result_sequence = list(result_sequence or [])
        self.result_subtype = result_subtype
        self.result_usage = result_usage
        self.prompts: list[str] = []
        self.aborted = False
        self.closed = False
        self.loop_ids: list[int] = []

    async def run_until_result(self, prompt: str, *, callbacks: object | None = None) -> object:
        self.loop_ids.append(id(asyncio.get_running_loop()))
        self.prompts.append(prompt)
        if self.failure is not None:
            raise self.failure
        if callbacks is not None:
            on_kernel_event = getattr(callbacks, "on_kernel_event", None)
            if callable(on_kernel_event):
                for event in self.kernel_events:
                    on_kernel_event(event)
            on_message = getattr(callbacks, "on_message", None)
            if callable(on_message):
                for message in self.callback_messages:
                    on_message(message)
        if self.assistant_text is not None and callbacks is not None:
            on_message = getattr(callbacks, "on_message", None)
            if callable(on_message):
                on_message(
                    {
                        "type": "assistant",
                        "session_id": self.session_id,
                        "message": {
                            "role": "assistant",
                            "content": self.assistant_text,
                        },
                    }
                )

        if self.result_sequence:
            return self.result_sequence.pop(0)

        return SimpleNamespace(
            num_turns=self.result_num_turns,
            result="fake result",
            subtype=self.result_subtype,
            type="result",
            usage=self.result_usage,
        )

    def abort(self) -> None:
        self.aborted = True

    def close(self) -> None:
        if self.close_failure is not None:
            raise self.close_failure
        self.closed = True


class FakeDisplayRaygentSession(FakeRaygentSession):
    def __init__(self, *, late_child: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._display_session = create_display_session(
            root_session_id=self.session_id,
            workspace_root=self.config.cwd,
        )
        self.late_child = late_child
        self.late_child_started = threading.Event()
        self.late_child_release = threading.Event()
        self.late_child_release.set()
        self.subscribe_count = 0

    @property
    def display_session(self) -> object:
        return self._display_session

    @property
    def display_capabilities(self) -> object:
        return self._display_session.capabilities

    def subscribe_display_events(self, *, max_queue_size: int | None = None) -> object:
        self.subscribe_count += 1
        return self._display_session.subscribe(max_queue_size=max_queue_size)

    async def read_display_replay(self, options: object | None = None) -> object:
        return await self._display_session.read_replay(options)

    async def run_until_result(self, prompt: str, *, callbacks: object | None = None) -> object:
        self._display_session.publish_from(
            self._display_session.root_scope,
            DisplayToolQueuedPayload(tool_use_id="tool-1", tool_name="Read"),
        )
        self._display_session.publish_from(
            self._display_session.root_scope,
            DisplayToolSettledPayload(
                tool_use_id="tool-1",
                tool_name="Read",
                status="completed",
                duration_ms=12,
            ),
        )
        if self.late_child:
            asyncio.create_task(self._publish_late_child())
        return await super().run_until_result(prompt, callbacks=callbacks)

    async def _publish_late_child(self) -> None:
        await asyncio.sleep(0.02)
        self.late_child_started.set()
        while not self.late_child_release.is_set():
            await asyncio.sleep(0.001)
        self._display_session.publish_from(
            self._display_session.root_scope,
            DisplayChildStartedPayload(child_id="child-1", name="reviewer"),
        )
        self._display_session.publish_from(
            self._display_session.root_scope,
            DisplayChildSettledPayload(
                child_id="child-1",
                name="reviewer",
                status="completed",
                duration_ms=20,
            ),
        )
        await self._display_session.drain()


class FakeReplayDisplayRaygentSession(FakeDisplayRaygentSession):
    def __init__(self, *, replay: DisplayReplay, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.replay = replay
        self.replay_options: object | None = None

    @property
    def display_capabilities(self) -> DisplayCapabilities:
        return DisplayCapabilities.wave_7_3(
            settled_replay=DisplayCapability(
                supported=True,
                available=True,
                enabled=True,
            )
        )

    async def read_display_replay(self, options: object | None = None) -> DisplayReplay:
        self.replay_options = options
        return self.replay


class FakeAbortEvent:
    def is_set(self) -> bool:
        return False


class FakeManualCompactEngine:
    def __init__(
        self,
        messages: list[dict[str, Any]],
        usage: FakeUsageTotals | None = None,
    ) -> None:
        self._messages = list(messages)
        self._compact_boundaries: tuple[object, ...] = ()
        self._total_usage = usage or FakeUsageTotals()
        self.recorded_boundaries: list[object] = []
        self.recorded_messages: list[object] = []
        self.flushed = False

    def _track_usage(self, delta: object) -> None:
        current = self._total_usage
        current_cost = current.cost_usd or 0.0
        delta_cost = getattr(delta, "cost_usd", None) or 0.0
        self._total_usage = FakeUsageTotals(
            input_tokens=current.input_tokens + (getattr(delta, "input_tokens", 0) or 0),
            output_tokens=current.output_tokens + (getattr(delta, "output_tokens", 0) or 0),
            cache_creation_input_tokens=current.cache_creation_input_tokens
            + (getattr(delta, "cache_creation_input_tokens", 0) or 0),
            cache_read_input_tokens=current.cache_read_input_tokens
            + (getattr(delta, "cache_read_input_tokens", 0) or 0),
            cost_usd=current_cost + delta_cost,
            cost_status=getattr(delta, "cost_status", None) or current.cost_status,
            cost_source=getattr(delta, "cost_source", None) or current.cost_source,
        )

    async def _record_compact_boundary(self, event: object) -> None:
        self.recorded_boundaries.append(event)

    async def _record_transcript_message(self, message: object) -> None:
        self.recorded_messages.append(message)

    async def _flush_transcript_store(self) -> None:
        self.flushed = True


class FakeTranscriptStore:
    def __init__(self, entries: tuple[object, ...], warnings: tuple[str, ...] = ()) -> None:
        self.entries = entries
        self.warnings = warnings

    async def read_result(self, _scope: object) -> object:
        return SimpleNamespace(entries=self.entries, warnings=self.warnings)


@dataclass
class FakeTaskState:
    id: str
    status: str = "completed"
    type: str = "local_bash"
    description: str = "run command"
    tool_use_id: str | None = "tool-1"
    output_artifact_id: str | None = None
    output_file: str | None = None
    output_offset: int | None = 0
    output_store_kind: str | None = "filesystem"


class FakeTaskOutputStore:
    def __init__(self, outputs: dict[str, bytes]) -> None:
        self.outputs = outputs
        self.tail_calls: list[dict[str, Any]] = []
        self.range_calls: list[dict[str, Any]] = []

    def artifact_id_for_task(self, task_id: str) -> str:
        return f"task-output:test-session:{task_id}"

    async def size(self, task_id: str) -> int:
        return len(self.outputs.get(task_id, b""))

    async def read_tail(self, task_id: str, *, max_bytes: int) -> object:
        content = self.outputs.get(task_id, b"")
        start = max(0, len(content) - max_bytes)
        self.tail_calls.append({"max_bytes": max_bytes, "task_id": task_id})
        return SimpleNamespace(
            bytes_read=len(content[start:]),
            bytes_total=len(content),
            content=content[start:],
            next_offset=len(content),
            start_offset=start,
            task_id=task_id,
            truncated_after=False,
            truncated_before=start > 0,
        )

    async def read_range(self, task_id: str, *, offset: int, max_bytes: int) -> object:
        content = self.outputs.get(task_id, b"")
        end = min(len(content), offset + max_bytes)
        self.range_calls.append({"max_bytes": max_bytes, "offset": offset, "task_id": task_id})
        return SimpleNamespace(
            bytes_read=len(content[offset:end]),
            bytes_total=len(content),
            content=content[offset:end],
            next_offset=end,
            start_offset=offset,
            task_id=task_id,
            truncated_after=end < len(content),
            truncated_before=offset > 0,
        )


def _developer_acknowledgements() -> dict[str, dict[str, bool]]:
    return {
        "acknowledgements": {
            "agents": True,
            "filesystem_mutation": True,
            "mcp": True,
            "shell": True,
            "worktree": True,
        }
    }


def _full_agent_acknowledgements() -> dict[str, dict[str, bool]]:
    acknowledgements = _developer_acknowledgements()["acknowledgements"].copy()
    acknowledgements["full_agent"] = True
    return {"acknowledgements": acknowledgements}


def _mcp_trust_digest(root: Path) -> str:
    payload = mcp_trust_payload(root)
    assert payload is not None
    return str(payload["config_digest"])


class AbortAwareSlowSession(FakeRaygentSession):
    def __init__(
        self,
        *,
        session_id: str,
        model: str,
        cwd: str,
    ) -> None:
        super().__init__(session_id=session_id, model=model, cwd=cwd)
        self.prompt_started = threading.Event()
        self.prompt_finished = threading.Event()

    async def run_until_result(self, prompt: str, *, callbacks: object | None = None) -> object:
        _ = callbacks
        self.prompts.append(prompt)
        self.prompt_started.set()
        deadline = time.monotonic() + 2
        while not self.aborted and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        if not self.aborted:
            raise TimeoutError("abort was not delivered while prompt was running")
        self.prompt_finished.set()

        @dataclass(frozen=True)
        class Result:
            type: str = "result"
            subtype: str = "error_aborted"
            result: str = "interrupted"

        return Result()


@dataclass(frozen=True)
class FakePermissionTool:
    name: str = "Write"


@dataclass(frozen=True)
class FakePermissionInput:
    path: str = "README.md"

    def model_dump(self) -> dict[str, str]:
        return {"path": self.path}


@dataclass(frozen=True)
class FakeToolUseContext:
    session_id: str
    cwd: str = "/repo"


@dataclass(frozen=True)
class FakePermissionContext:
    mode: str = "default"


@dataclass(frozen=True)
class FakePermissionRuleSuggestion:
    tool_name: str = "Write"
    rule_content: str | None = "README.md"


@dataclass(frozen=True)
class FakeAddPermissionRulesSuggestion:
    rules: tuple[FakePermissionRuleSuggestion, ...]
    type: str = "addRules"


def _write_rule_suggestions() -> tuple[FakeAddPermissionRulesSuggestion, ...]:
    return (FakeAddPermissionRulesSuggestion(rules=(FakePermissionRuleSuggestion(),)),)


@dataclass(frozen=True)
class FakePermissionAskDecision:
    message: str = "Permission required to use Write."
    blocked_path: str | None = "README.md"
    behavior: str = "ask"
    suggestions: tuple[object, ...] = ()


@dataclass(frozen=True)
class FakePermissionRequest:
    tool: FakePermissionTool
    input: FakePermissionInput
    tool_use_context: FakeToolUseContext
    permission_context: FakePermissionContext
    decision: FakePermissionAskDecision
    description: str
    tool_use_id: str


class PermissionAskingSession(FakeRaygentSession):
    def __init__(
        self,
        *,
        permission_handler: object,
        session_id: str,
        model: str,
        cwd: str,
    ) -> None:
        super().__init__(session_id=session_id, model=model, cwd=cwd)
        self.permission_handler = permission_handler
        self.decisions: list[object] = []

    async def run_until_result(self, prompt: str, *, callbacks: object | None = None) -> object:
        _ = callbacks
        self.prompts.append(prompt)
        ask = getattr(self.permission_handler, "ask")
        decision = await ask(
            FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id=self.session_id),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(suggestions=_write_rule_suggestions()),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
        )
        self.decisions.append(decision)

        @dataclass(frozen=True)
        class Result:
            type: str = "result"
            subtype: str = "success"
            result: str = "permission resolved"

        return Result()


@dataclass(frozen=True)
class FakeCheckpointRecord:
    checkpoint_id: str
    created_at: float = 1_700_000_000.0
    label: str = "before Write"
    status: str = "active"
    sequence: int = 1


@dataclass(frozen=True)
class FakeCheckpointChange:
    path: str
    status: str


@dataclass(frozen=True)
class FakeCheckpointPreview:
    checkpoint_id: str
    changes: tuple[FakeCheckpointChange, ...]
    patch: str
    delete_created: bool = False


@dataclass(frozen=True)
class FakeCheckpointStatus:
    store_exists: bool = True
    active_count: int = 1
    pruned_count: int = 0
    warning_count: int = 0
    warnings: tuple[str, ...] = ()


class FakeCheckpointService:
    def __init__(self) -> None:
        self.records = (
            FakeCheckpointRecord(
                checkpoint_id="checkpoint-1",
                created_at=1_700_000_100.0,
                label="before Edit",
                sequence=2,
            ),
            FakeCheckpointRecord(checkpoint_id="checkpoint-0"),
        )
        self.preview_calls: list[dict[str, Any]] = []
        self.restore_calls: list[dict[str, Any]] = []
        self.list_limits: list[int | None] = []

    async def list_checkpoints(self, *, limit: int | None = None) -> tuple[FakeCheckpointRecord, ...]:
        self.list_limits.append(limit)
        return self.records if limit is None else self.records[:limit]

    async def checkpoint_status(self) -> FakeCheckpointStatus:
        return FakeCheckpointStatus(active_count=len(self.records))

    async def preview_restore(
        self,
        checkpoint_id: str,
        *,
        paths: tuple[str, ...] = (),
        context: int = 3,
        delete_created: bool = False,
    ) -> FakeCheckpointPreview | None:
        self.preview_calls.append(
            {
                "checkpoint_id": checkpoint_id,
                "context": context,
                "delete_created": delete_created,
                "paths": paths,
            }
        )
        if checkpoint_id not in {record.checkpoint_id for record in self.records}:
            return None
        return FakeCheckpointPreview(
            checkpoint_id=checkpoint_id,
            changes=(
                FakeCheckpointChange(path="README.md", status="modified"),
                FakeCheckpointChange(path="notes.txt", status="added"),
            ),
            patch="diff --git a/README.md b/README.md\n",
            delete_created=delete_created,
        )

    async def restore_paths(
        self,
        checkpoint_id: str,
        *,
        paths: tuple[str, ...] = (),
        delete_created: bool = False,
    ) -> bool:
        self.restore_calls.append(
            {
                "checkpoint_id": checkpoint_id,
                "delete_created": delete_created,
                "paths": paths,
            }
        )
        return checkpoint_id in {record.checkpoint_id for record in self.records}


class GatewaySessionLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._state_tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.dict(os.environ, {"RAYGENT_STATE_DIR": self._state_tmp.name})
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._state_tmp.cleanup()

    def test_setup_status_reports_workspace_profile_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [workspace]
                name = "Clean Space"

                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"
                preset = "chat"

                [skills]
                enabled = true
                directories = [".raygent/skills"]

                [agents]
                enabled = true
                directories = [".raygent/agents"]
                """,
            )
            (root / "AGENTS.md").write_text("project rules\n", encoding="utf-8")
            _write_workspace_skill(
                root,
                "brief",
                "description: Brief the workspace.",
                "Write a brief.",
            )
            _write_workspace_agent(root, "reviewer", "Review changes before commit")
            with patch("tui_gateway.session.Path.cwd", return_value=root):
                server = GatewayServer()
                response = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "setup.status",
                        "params": {},
                    }
                )

        profile = response["result"]["workspace_profile"]
        self.assertTrue(profile["valid"])
        self.assertTrue(profile["config_present"])
        self.assertEqual(profile["name"], "Clean Space")
        self.assertEqual(profile["instruction_files"], ["AGENTS.md"])
        self.assertEqual(
            profile["session_defaults"],
            {
                "model": "deepseek-v4-pro",
                "preset": "chat",
                "provider_profile": "deepseek",
            },
        )
        capabilities = response["result"]["workspace_capabilities"]
        self.assertTrue(capabilities["valid"])
        self.assertTrue(capabilities["skills"]["enabled"])
        self.assertTrue(capabilities["agents"]["enabled"])
        self.assertEqual(capabilities["skills"]["items"][0]["name"], "brief")
        self.assertEqual(capabilities["agents"]["items"][0]["agent_type"], "reviewer")
        self.assertNotIn(str(root), str(capabilities))
        self.assertNotIn("Write a brief", str(capabilities))

    def test_setup_status_reports_bounded_mcp_server_rows(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "github"
                command = "gh"
                args = ["mcp", "serve"]

                [[mcp.servers]]
                name = "linear"
                enabled = false
                command = "linear-mcp"

                [[mcp.servers]]
                name = "remote"
                transport = "http"
                command = "remote"

                [[mcp.servers]]
                name = "escape"
                command = "../outside-server"
                """,
            )
            with patch("tui_gateway.session.Path.cwd", return_value=root):
                server = GatewayServer()
                response = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "setup.status",
                        "params": {},
                    }
                )

        rows = response["result"]["mcp_servers"]
        self.assertEqual([row["name"] for row in rows], ["github", "linear", "remote", "escape"])
        self.assertEqual(rows[0]["status"], "configured")
        self.assertFalse(rows[0]["connected"])
        self.assertEqual(rows[0]["transport"], "stdio")
        self.assertEqual(rows[1]["status"], "disabled")
        self.assertTrue(rows[1]["disabled"])
        self.assertEqual(rows[2]["status"], "failed")
        self.assertIn("stdio", rows[2]["warning"])
        self.assertEqual(rows[3]["status"], "failed")
        self.assertIn("command", rows[3]["warning"])
        self.assertNotIn("mcp serve", str(rows))
        self.assertNotIn(str(root), str(rows))

    def test_session_create_emits_ui_session_info_with_safe_raygent_defaults(self) -> None:
        frames: list[dict[str, Any]] = []
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-tui",
                    "model": "demo-model",
                    "provider": {
                        "config": {"response_text": "configured fake provider"},
                        "ref": "tui_gateway.session:StaticGatewayProvider",
                    },
                    "provider_profile": "fake",
                    "session_id": "session-1",
                },
            }
        )

        self.assertEqual(response["id"], 1)
        self.assertEqual(response["result"]["session_id"], "session-1")
        self.assertEqual(response["result"]["info"]["model"], "demo-model")
        self.assertEqual(response["result"]["info"]["skills"], {})
        self.assertEqual(response["result"]["info"]["tools"], {})
        self.assertIn("workspace_capabilities", response["result"]["info"])
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "none",
                "enable_bash": False,
                "enable_goal_runtime": False,
                "goal_runtime_install_on_create": False,
                "permission_mode": "default",
                "recovery_blocked_reason": (
                    "explicit provider configuration is not safely replayable"
                ),
                "tools": "none",
            },
        )
        self.assertEqual(captured["tools"], "none")
        self.assertEqual(captured["context"], "none")
        self.assertIsInstance(captured["provider"], StaticGatewayProvider)
        self.assertEqual(captured["provider"].response_text, "configured fake provider")

        [event] = frames
        self.assertEqual(event["method"], "event")
        self.assertEqual(event["params"]["type"], "session.info")
        self.assertEqual(event["params"]["session_id"], "session-1")
        self.assertEqual(event["params"]["payload"]["model"], "demo-model")
        self.assertEqual(event["params"]["payload"]["profile_name"], "fake")

    def test_session_create_leaves_runtime_tool_inventory_pending_without_discovery(self) -> None:
        provider_calls = 0

        async def tool_catalog_provider(
            _config: object,
            _ctx: object,
            _skills: object,
        ) -> tuple[object, ...]:
            nonlocal provider_calls
            provider_calls += 1
            return (
                SimpleNamespace(name="Read"),
                SimpleNamespace(name="Glob"),
                SimpleNamespace(name="Grep"),
            )

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                ctx=SimpleNamespace(),
                deps=SimpleNamespace(tool_catalog_provider=tool_catalog_provider),
            )

        server = GatewayServer(
            event_sink=lambda _frame: None,
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "model": "demo-model",
                    "runtime_profile": {"tools": "project", "context": "project"},
                    "session_id": "tool-session",
                },
            }
        )

        info = response["result"]["info"]
        self.assertEqual(provider_calls, 0)
        self.assertEqual(info["tools"], {})
        self.assertEqual(info["tool_inventory"]["available"], False)
        self.assertIsNone(info["tool_inventory"]["count"])
        self.assertEqual(info["tool_inventory"]["source"], "raygent_event")

    def test_tool_catalog_event_updates_matching_session_with_authoritative_count(self) -> None:
        names = [f"Tool{index}" for index in range(85)]
        event = FakeKernelEvent(
            type="tool.catalog.completed",
            session_id="tool-session",
            data={
                "failed": False,
                "output_tool_count": 85,
                "tool_names": names,
            },
        )
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="tool-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            kernel_events=[event],
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "tool-session", "model": "demo-model"},
            }
        )

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "tool-session", "text": "hello"},
            }
        )

        info_events = [
            frame["params"]["payload"]
            for frame in frames
            if frame.get("method") == "event"
            and frame.get("params", {}).get("type") == "session.info"
        ]
        self.assertEqual(len(info_events), 2)
        inventory = info_events[-1]["tool_inventory"]
        self.assertEqual(inventory["available"], True)
        self.assertEqual(inventory["count"], 85)
        self.assertEqual(inventory["names"], names[:80])
        self.assertEqual(inventory["source"], "raygent_event")
        self.assertEqual(inventory["truncated"], True)
        self.assertEqual(info_events[-1]["tools"], {"runtime": names[:80]})

    def test_tool_catalog_event_rejects_wrong_policy_malformed_or_unknown_session(self) -> None:
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
        )
        manager.create_session({"session_id": "tool-session", "model": "demo-model"})
        events = (
            {
                "type": "tool.catalog.completed",
                "session_id": "tool-session",
                "data": {"output_tool_count": 1, "tool_names": ["Read"]},
            },
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                content_policy="raw",
                data={"output_tool_count": 1, "tool_names": ["Read"]},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={"output_tool_count": -1, "tool_names": []},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={"output_tool_count": "1", "tool_names": ["Read"]},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={"output_tool_count": 1, "tool_names": [1]},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={
                    "failed": "yes",
                    "output_tool_count": 1,
                    "tool_names": ["Read"],
                },
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={"output_tool_count": 1, "tool_names": ["Read", "Glob"]},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="missing-session",
                agent_id=None,
                data={"output_tool_count": 1, "tool_names": ["Read"]},
            ),
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                agent_id="child-agent",
                data={
                    "failed": False,
                    "output_tool_count": 1,
                    "tool_names": ["ChildTool"],
                },
            ),
            FakeKernelEvent(
                type="tool.catalog.started",
                session_id="tool-session",
                data={"output_tool_count": 1, "tool_names": ["Read"]},
            ),
        )

        for event in events:
            self.assertIsNone(manager.record_tool_catalog_event(event))

        activated = manager.activate({"session_id": "tool-session"})
        self.assertEqual(activated["info"]["tool_inventory"]["available"], False)
        self.assertEqual(activated["info"]["tools"], {})

    def test_tool_catalog_failure_reports_the_fallback_catalog_without_raw_error(self) -> None:
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
        )
        manager.create_session({"session_id": "tool-session", "model": "demo-model"})

        update = manager.record_tool_catalog_event(
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="tool-session",
                data={
                    "error": "token=SECRET /Users/alice/private",
                    "failed": True,
                    "output_tool_count": 1,
                    "tool_names": ["Read", "Read"],
                },
            )
        )

        self.assertIsNotNone(update)
        assert update is not None
        inventory = update[1]["tool_inventory"]
        self.assertEqual(inventory["count"], 1)
        self.assertEqual(inventory["names"], ["Read"])
        self.assertIn("fallback catalog", inventory["warning"])
        self.assertNotIn("SECRET", str(inventory))
        self.assertNotIn("/Users/alice", str(inventory))

    def test_reload_mcp_and_tools_configure_are_side_effect_free_and_honest(self) -> None:
        provider_calls = 0

        async def tool_catalog_provider(
            _config: object,
            _ctx: object,
            _skills: object,
        ) -> tuple[object, ...]:
            nonlocal provider_calls
            provider_calls += 1
            return (SimpleNamespace(name="Read"),)

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                ctx=SimpleNamespace(),
                deps=SimpleNamespace(tool_catalog_provider=tool_catalog_provider),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_fake_mcp_server(root)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "github"
                command = "./fake_mcp_server.py"

                [[mcp.servers]]
                name = "remote"
                transport = "http"
                command = "remote"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            created = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "mcp_trust_digest": _mcp_trust_digest(root),
                        "preset": "developer",
                        "preset_options": {"mcp": True},
                        "session_id": "mcp-session",
                    },
                }
            )
            with patch("tui_gateway.session.build_mcp_gateway_client") as build_client:
                reloaded = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "reload.mcp",
                        "params": {"session_id": "mcp-session"},
                    }
                )
                configured = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools.configure",
                        "params": {
                            "action": "enable",
                            "names": ["github:search", "github:search", "missing:search"],
                            "session_id": "mcp-session",
                        },
                    }
                )
                build_client.assert_not_called()
            activated = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "session.activate",
                    "params": {"session_id": "mcp-session"},
                }
            )

        self.assertEqual(created["result"]["info"]["mcp_servers"][0]["name"], "github")
        self.assertEqual(provider_calls, 0)
        self.assertEqual(reloaded["result"]["status"], "configuration_refreshed")
        self.assertEqual(reloaded["result"]["scope"], "next_session")
        self.assertIn("active session is unchanged", reloaded["result"]["message"])
        self.assertEqual(
            reloaded["result"]["active_mcp_servers"],
            created["result"]["info"]["mcp_servers"],
        )
        configured_by_name = {
            row["name"]: row for row in reloaded["result"]["configured_mcp_servers"]
        }
        self.assertEqual(configured_by_name["github"]["status"], "configured")
        self.assertEqual(configured_by_name["remote"]["status"], "failed")
        self.assertEqual(created["result"]["info"]["tools"], {})
        self.assertEqual(
            activated["result"]["info"]["tool_inventory"],
            created["result"]["info"]["tool_inventory"],
        )
        self.assertEqual(
            activated["result"]["info"]["tools"],
            created["result"]["info"]["tools"],
        )
        self.assertEqual(configured["result"]["status"], "unsupported")
        self.assertEqual(configured["result"]["changed"], [])
        self.assertEqual(
            configured["result"]["requested"],
            ["github:search", "missing:search"],
        )
        self.assertIn("Raygent owns the live catalog", configured["result"]["message"])

    def test_reload_mcp_does_not_launch_a_failing_server(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_failing_mcp_server(root)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "failing"
                command = "./failing_mcp_server.py"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "mcp_trust_digest": _mcp_trust_digest(root),
                        "preset": "developer",
                        "preset_options": {"mcp": True},
                        "session_id": "mcp-session",
                    },
                }
            )
            with patch("tui_gateway.session.build_mcp_gateway_client") as build_client:
                reloaded = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "reload.mcp",
                        "params": {"session_id": "mcp-session"},
                    }
                )
                build_client.assert_not_called()

        [row] = reloaded["result"]["configured_mcp_servers"]
        self.assertEqual(row["status"], "configured")
        self.assertNotIn("warning", row)

    def test_mcp_status_payload_redacts_common_secret_and_path_forms(self) -> None:
        snapshot = SimpleNamespace(
            servers=(
                SimpleNamespace(
                    error=(
                        "Authorization: Bearer AUTH123 token=SECRET123 bearer PLAIN456 "
                        "OPENAI_API_KEY=OPENAI123 GITHUB_TOKEN=GITHUB123 "
                        "AWS_SECRET_ACCESS_KEY=AWS123 ANTHROPIC_API_KEY=ANTHROPIC123 "
                        "token=\"alpha beta gamma\" /workspace/project/key /opt/app/config "
                        "/home/alice/.raygent ~/.raygent/.env C:/Users/Alice/key.txt "
                        "/Users/alice/key.txt"
                    ),
                    metadata={"transport": "stdio"},
                    name="failing",
                    status="pending",
                    tools=(),
                ),
            )
        )

        [row] = mcp_status_payload_from_snapshot(snapshot)

        self.assertEqual(row["status"], "failed")
        warning = str(row["warning"])
        self.assertIn("Authorization=[redacted]", warning)
        self.assertIn("token=[redacted]", warning)
        self.assertIn("bearer [redacted]", warning)
        self.assertIn("OPENAI_API_KEY=[redacted]", warning)
        self.assertIn("GITHUB_TOKEN=[redacted]", warning)
        self.assertIn("AWS_SECRET_ACCESS_KEY=[redacted]", warning)
        self.assertIn("ANTHROPIC_API_KEY=[redacted]", warning)
        self.assertNotIn("AUTH123", warning)
        self.assertNotIn("SECRET123", warning)
        self.assertNotIn("PLAIN456", warning)
        self.assertNotIn("OPENAI123", warning)
        self.assertNotIn("GITHUB123", warning)
        self.assertNotIn("AWS123", warning)
        self.assertNotIn("ANTHROPIC123", warning)
        self.assertNotIn("alpha beta gamma", warning)
        self.assertNotIn("/workspace/project", warning)
        self.assertNotIn("/opt/app", warning)
        self.assertNotIn("/home/alice", warning)
        self.assertNotIn("~/.raygent", warning)
        self.assertNotIn("C:/Users/Alice", warning)
        self.assertNotIn("/Users/alice", warning)

    def test_mcp_status_payload_marks_timeout_failure_failed(self) -> None:
        snapshot = SimpleNamespace(
            servers=(
                SimpleNamespace(
                    error=TimeoutError("MCP request timed out after 0.01s"),
                    metadata={"transport": "stdio"},
                    name="timeout",
                    status="pending",
                    tools=(),
                ),
            )
        )

        [row] = mcp_status_payload_from_snapshot(snapshot)

        self.assertEqual(row["status"], "failed")
        self.assertIn("MCP request timed out", row["warning"])

    def test_reload_mcp_refreshes_next_session_config_without_acknowledgement(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_fake_mcp_server(root)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "github"
                command = "./fake_mcp_server.py"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "mcp-no-ack"},
                }
            )
            reloaded = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "reload.mcp",
                    "params": {"session_id": "mcp-no-ack"},
                }
            )

        self.assertEqual(reloaded["result"]["status"], "configuration_refreshed")
        self.assertEqual(reloaded["result"]["scope"], "next_session")
        self.assertEqual(
            reloaded["result"]["configured_mcp_servers"][0]["status"],
            "configured",
        )

    def test_stdio_mcp_client_lists_and_calls_tools(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_fake_mcp_server(root)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "github"
                command = "./fake_mcp_server.py"
                """,
            )
            configs = load_mcp_server_configs(root)
            client = StdioMcpGatewayClient(configs, workspace_root=root)
            snapshot = asyncio.run(client.registry_snapshot())
            identity = McpToolIdentity.from_names(
                "github",
                "search",
                server_normalized_name="github",
                tool_normalized_name="search",
                raygent_name="mcp__github__search",
            )
            result = asyncio.run(
                client.call_tool(
                    McpToolCallRequest(
                        identity=identity,
                        arguments={"query": "demo"},
                    ),
                    SimpleNamespace(abort_event=None),
                )
            )

        self.assertEqual(snapshot.connected_servers()[0].name, "github")
        self.assertEqual(snapshot.available_tools()[0].raygent_name, "mcp__github__search")
        self.assertEqual(snapshot.available_tools()[0].input_schema["properties"]["query"]["type"], "string")
        self.assertEqual(result.content[0]["text"], "result:demo")

    def test_stdio_mcp_session_request_timeout_is_whole_request_deadline(self) -> None:
        session = _StdioMcpSession.__new__(_StdioMcpSession)
        session._config = McpGatewayServerConfig(
            name="noisy",
            command="noop",
            request_timeout_s=0.01,
        )
        session._next_id = 1
        session._timeout = 0.01
        reads = 0

        async def fake_write(_payload: Mapping[str, object]) -> None:
            return None

        async def fake_read() -> Mapping[str, object]:
            nonlocal reads
            reads += 1
            await asyncio.sleep(0.001)
            return {"id": 999, "result": {}}

        session._write = fake_write  # type: ignore[method-assign]
        session._read = fake_read  # type: ignore[method-assign]

        async def run() -> None:
            session._deadline = asyncio.get_running_loop().time() + 0.01
            with self.assertRaisesRegex(TimeoutError, "MCP request timed out"):
                await session.request("tools/list", {})

        asyncio.run(run())

        self.assertGreater(reads, 1)

    def test_session_create_composes_mcp_catalog_provider_when_acknowledged(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_fake_mcp_server(root)
            _write_workspace_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "github"
                command = "./fake_mcp_server.py"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "mcp_trust_digest": _mcp_trust_digest(root),
                        "preset": "developer",
                        "preset_options": {"mcp": True},
                        "session_id": "mcp-provider-session",
                    },
                }
            )
            provider = captured["tool_catalog_provider"]
            tools = asyncio.run(
                provider(SimpleNamespace(tools=()), SimpleNamespace(runtime=None), ())
            )

        self.assertEqual(captured["preset"], "developer")
        self.assertEqual([getattr(tool, "name", "") for tool in tools], ["mcp__github__search"])

    def test_session_create_reports_workspace_capability_inventory(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]

                [agents]
                enabled = true
                directories = [".raygent/agents"]
                """,
            )
            _write_workspace_skill(
                root,
                "notes",
                "description: Summarize notes.",
                "Summarize these notes.",
            )
            _write_workspace_agent(root, "researcher", "Research one topic")
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "session_id": "workspace-caps",
                    },
                }
            )

        caps = response["result"]["info"]["workspace_capabilities"]
        self.assertTrue(caps["valid"])
        self.assertEqual(caps["skills"]["directories"], [".raygent/skills"])
        self.assertEqual(caps["agents"]["directories"], [".raygent/agents"])
        self.assertEqual(caps["skills"]["items"][0]["name"], "notes")
        self.assertEqual(caps["agents"]["items"][0]["agent_type"], "researcher")
        self.assertNotIn(str(root), str(caps))
        self.assertNotIn("Summarize these notes", str(caps))

    def test_session_create_merges_workspace_profile_defaults(self) -> None:
        captured: dict[str, Any] = {}
        provider_specs: list[object | None] = []

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            provider_specs.append(spec)
            return StaticGatewayProvider()

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"
                preset = "chat"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=fake_provider_resolver,
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "session_id": "workspace-defaults",
                    },
                }
            )

        self.assertEqual(captured["model"], "deepseek-v4-pro")
        self.assertEqual(captured["preset"], "chat")
        self.assertEqual(
            provider_specs,
            ["raygent_tui.providers.deepseek:build_provider"],
        )
        info = response["result"]["info"]
        self.assertEqual(info["profile_name"], "deepseek")
        self.assertEqual(info["runtime_profile"]["preset"], "chat")
        self.assertTrue(info["workspace_profile"]["config_present"])

    def test_session_create_merges_structured_workspace_preset_spec_defaults(self) -> None:
        captured: dict[str, Any] = {}
        provider_specs: list[object | None] = []
        bridge = object()

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            provider_specs.append(spec)
            return StaticGatewayProvider()

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"

                [preset]
                base = "developer"
                overlays = ["session_index"]
                prompt_fragment = "Persist useful local facts."
                disable_prompt_fragment = true
                enable_session_index = false
                enable_runtime_events = false
                enable_runtime_tasks = false
                enable_compaction = false

                [preset.acknowledgements]
                filesystem_mutation = true
                shell = true
                agents = true
                mcp = true
                worktree = true
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    permission_handler=bridge,
                    provider_resolver=fake_provider_resolver,
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "session_id": "workspace-preset-spec",
                    },
                }
            )

        self.assertEqual(captured["model"], "deepseek-v4-pro")
        self.assertEqual(captured["preset"], "developer")
        self.assertEqual(captured["overlays"], ("session_index",))
        self.assertNotIn("permission_handler", captured)
        self.assertEqual(
            provider_specs,
            ["raygent_tui.providers.deepseek:build_provider"],
        )
        preset_options = captured["preset_options"]
        acknowledgements = getattr(preset_options, "acknowledgements")
        for key in _developer_acknowledgements()["acknowledgements"]:
            self.assertFalse(getattr(acknowledgements, key))
        self.assertEqual(getattr(preset_options, "prompt_fragment"), "Persist useful local facts.")
        self.assertTrue(getattr(preset_options, "disable_prompt_fragment"))
        self.assertFalse(getattr(preset_options, "enable_session_index"))
        self.assertFalse(getattr(preset_options, "enable_runtime_events"))
        self.assertFalse(getattr(preset_options, "enable_runtime_tasks"))
        self.assertFalse(getattr(preset_options, "enable_compaction"))
        info = response["result"]["info"]
        self.assertEqual(info["runtime_profile"]["preset"], "developer")
        self.assertFalse(info["runtime_profile"]["preset_options"]["enable_runtime_tasks"])
        self.assertNotIn("Persist useful local facts", json.dumps(info["workspace_profile"]))
        self.assertTrue(
            info["workspace_profile"]["session_defaults"]["preset_options"]["prompt_fragment_present"]
        )

    def test_session_create_explicit_params_win_over_workspace_profile_defaults(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                model = "profile-model"
                preset = "long_running_task"
                overlays = ["recovery"]
                provider_profile = "deepseek"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=lambda spec: StaticGatewayProvider(),
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "model": "explicit-model",
                        "preset": "chat",
                        "session_id": "explicit-wins",
                    },
                }
            )

        self.assertEqual(captured["model"], "explicit-model")
        self.assertEqual(captured["preset"], "chat")
        self.assertEqual(captured["overlays"], ())
        self.assertEqual(response["result"]["info"]["runtime_profile"]["preset"], "chat")

    def test_session_create_explicit_preset_wins_over_workspace_preset_spec_default(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                model = "profile-model"

                [preset]
                base = "full_agent"

                [preset.acknowledgements]
                full_agent = true
                filesystem_mutation = true
                shell = true
                agents = true
                mcp = true
                worktree = true
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=lambda spec: StaticGatewayProvider(),
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "preset": "chat",
                        "session_id": "explicit-preset-wins",
                    },
                }
            )

        self.assertEqual(captured["model"], "profile-model")
        self.assertEqual(captured["preset"], "chat")
        self.assertEqual(captured["overlays"], ())
        self.assertEqual(response["result"]["info"]["runtime_profile"]["preset"], "chat")

    def test_workspace_full_agent_preset_spec_requires_permission_handler_before_provider(self) -> None:
        calls = 0
        provider_calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            nonlocal provider_calls
            provider_calls += 1
            return StaticGatewayProvider(response_text="should not resolve")

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"

                [preset]
                base = "full_agent"

                [preset.acknowledgements]
                full_agent = true
                filesystem_mutation = true
                shell = true
                agents = true
                mcp = true
                worktree = true
                """,
            )
            response = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=fake_provider_resolver,
                ),
            ).dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "session_id": "workspace-full-agent-no-handler",
                    },
                }
            )

        self.assertEqual(calls, 0)
        self.assertEqual(provider_calls, 0)
        self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("requires acknowledgements", response["error"]["message"])

    def test_session_create_explicit_runtime_wins_over_workspace_preset_default(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                model = "profile-model"
                preset = "chat"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=lambda spec: StaticGatewayProvider(),
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "context": "project",
                        "cwd": str(root),
                        "session_id": "runtime-wins",
                        "tools": "file",
                    },
                }
            )

        self.assertNotIn("preset", captured)
        self.assertEqual(captured["tools"], "file")
        self.assertEqual(captured["context"], "project")
        self.assertEqual(response["result"]["info"]["model"], "profile-model")
        self.assertNotIn("preset", response["result"]["info"]["runtime_profile"])
        self.assertEqual(response["result"]["info"]["runtime_profile"]["tools"], "file")

    def test_session_create_explicit_provider_wins_over_workspace_provider_profile(self) -> None:
        captured: dict[str, Any] = {}
        provider_specs: list[object | None] = []

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            provider_specs.append(spec)
            return StaticGatewayProvider()

        provider_spec = {
            "config": {"response_text": "custom"},
            "ref": "tui_gateway.session:StaticGatewayProvider",
        }
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                provider_profile = "deepseek"
                model = "deepseek-v4-pro"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=fake_provider_resolver,
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "provider": provider_spec,
                        "session_id": "explicit-provider",
                    },
                }
            )
            _write_transcript(
                root,
                "explicit-provider",
                (_message_entry("m1", "explicit-provider", "user", "hello"),),
            )
            catalog_record = SessionCatalogStore(root).get("explicit-provider")
            resumed = GatewayServer().dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.resume",
                    "params": {
                        "cwd": str(root),
                        "session_id": "explicit-provider",
                    },
                }
            )

        self.assertEqual(provider_specs, [provider_spec])
        self.assertEqual(captured["model"], "deepseek-v4-pro")
        self.assertNotIn("profile_name", response["result"]["info"])
        self.assertIsNotNone(catalog_record)
        assert catalog_record is not None
        self.assertIn(
            "explicit provider configuration",
            str(catalog_record.runtime_profile.get("recovery_blocked_reason")),
        )
        self.assertIn("unsupported_catalog", resumed["error"]["message"])
        self.assertIn("explicit provider configuration", resumed["error"]["message"])

    def test_invalid_workspace_profile_blocks_session_create_before_factory(self) -> None:
        calls = 0
        provider_calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            nonlocal provider_calls
            provider_calls += 1
            return StaticGatewayProvider()

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_workspace_profile(
                root,
                """
                [session]
                api_key = "sk-123456789"
                model = "demo-model"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    provider_resolver=fake_provider_resolver,
                ),
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "invalid-profile"},
                }
            )

        self.assertEqual(calls, 0)
        self.assertEqual(provider_calls, 0)
        self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("invalid workspace profile", response["error"]["message"])

    def test_session_create_accepts_valid_runtime_profile(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "model": "demo-model",
                    "runtime_profile": {
                        "context": "project",
                        "enable_bash": True,
                        "enable_goal_runtime": True,
                        "goal_runtime_install_on_create": True,
                        "permission_mode": "plan",
                        "tools": "project",
                    },
                    "session_id": "profiled-session",
                },
            }
        )

        self.assertEqual(captured["tools"], "project")
        self.assertEqual(captured["context"], "project")
        self.assertTrue(getattr(captured["tool_profile_options"], "enable_bash"))
        self.assertEqual(getattr(captured["permission_context"], "mode"), "plan")
        self.assertTrue(
            getattr(captured["goal_runtime_options"], "install_on_create")
        )
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "project",
                "enable_bash": True,
                "enable_goal_runtime": True,
                "goal_runtime_install_on_create": True,
                "permission_mode": "plan",
                "tools": "project",
            },
        )

    def test_session_create_wires_checkpoint_service_for_mutation_profile(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manager = GatewaySessionManager(create_raygent=fake_create_raygent)
            server = GatewayServer(session_manager=manager)

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "runtime_profile": {"tools": "file"},
                        "session_id": "checkpoint-session",
                    },
                }
            )

        self.assertEqual(response["result"]["session_id"], "checkpoint-session")
        persistence_options = captured["persistence_options"]
        service = getattr(persistence_options, "snapshot_service", None)
        self.assertIsNotNone(service)
        self.assertEqual(type(service).__name__, "GitSnapshotService")
        self.assertIs(manager._sessions["checkpoint-session"].checkpoint_service, service)

    def test_session_create_leaves_checkpoints_disabled_for_read_only_session(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        create = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "read-only-session"},
            }
        )
        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "rollback.list",
                "params": {"session_id": "read-only-session"},
            }
        )

        self.assertEqual(create["result"]["session_id"], "read-only-session")
        self.assertFalse(response["result"]["enabled"])
        self.assertEqual(response["result"]["checkpoints"], [])
        self.assertIn("checkpoints are not enabled", response["result"]["warning"])

    def test_rollback_rpcs_use_checkpoint_service(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        manager = GatewaySessionManager(create_raygent=fake_create_raygent)
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "rollback-session"},
            }
        )
        service = FakeCheckpointService()
        manager._sessions["rollback-session"].checkpoint_service = service

        listed = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "rollback.list",
                "params": {"limit": 1, "session_id": "rollback-session"},
            }
        )
        diffed = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "rollback.diff",
                "params": {
                    "context": 7,
                    "delete_created": True,
                    "file_path": "README.md",
                    "hash": "checkpoint-1",
                    "session_id": "rollback-session",
                },
            }
        )
        restored = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "rollback.restore",
                "params": {
                    "delete_created": True,
                    "hash": "checkpoint-1",
                    "paths": ["README.md", "README.md"],
                    "session_id": "rollback-session",
                },
            }
        )
        undone = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "rollback.undo",
                "params": {"session_id": "rollback-session"},
            }
        )

        self.assertTrue(listed["result"]["enabled"])
        self.assertEqual(listed["result"]["checkpoints"][0]["hash"], "checkpoint-1")
        self.assertEqual(listed["result"]["status"]["active_count"], 2)
        self.assertEqual(service.list_limits[:1], [1])
        self.assertTrue(diffed["result"]["found"])
        self.assertEqual(diffed["result"]["changes"][0]["path"], "README.md")
        self.assertIn("modified", diffed["result"]["stat"])
        self.assertEqual(
            service.preview_calls[0],
            {
                "checkpoint_id": "checkpoint-1",
                "context": 7,
                "delete_created": True,
                "paths": ("README.md",),
            },
        )
        self.assertTrue(restored["result"]["success"])
        self.assertEqual(restored["result"]["restored_to"], "checkpoint-1")
        self.assertEqual(
            service.restore_calls[0],
            {
                "checkpoint_id": "checkpoint-1",
                "delete_created": True,
                "paths": ("README.md",),
            },
        )
        self.assertTrue(undone["result"]["success"])
        self.assertTrue(undone["result"]["latest"])
        self.assertEqual(undone["result"]["restored_to"], "checkpoint-1")
        self.assertEqual(service.list_limits[-1], 1)

    def test_artifact_list_combines_task_outputs_and_checkpoint_diffs(self) -> None:
        task_store = SimpleNamespace(
            tasks={
                "task-1": FakeTaskState(
                    id="task-1",
                    description="run tests from /tmp/private-plan",
                    output_artifact_id="task-output:test-session:task-1",
                    output_file="/tmp/private-plan/output.txt",
                    tool_use_id="tool-1",
                )
            }
        )
        output_store = FakeTaskOutputStore({"task-1": b"test output"})
        handles = SimpleNamespace(
            task_output_store=output_store,
            task_store=task_store,
        )

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=handles,
            )

        manager = GatewaySessionManager(create_raygent=fake_create_raygent)
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-session"},
            }
        )
        manager._sessions["artifact-session"].checkpoint_service = FakeCheckpointService()

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.list",
                "params": {"limit": 10, "session_id": "artifact-session"},
            }
        )
        empty = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "artifact.list",
                "params": {"limit": 0, "session_id": "artifact-session"},
            }
        )

        result = response["result"]
        self.assertEqual(empty["result"]["entries"], [])
        self.assertTrue(result["enabled"])
        self.assertTrue(result["sources"]["task_output"])
        self.assertTrue(result["sources"]["checkpoints"])
        entries = result["entries"]
        self.assertEqual(entries[0]["id"], "task-output:test-session:task-1")
        self.assertEqual(entries[0]["kind"], "task_output")
        self.assertEqual(entries[0]["bytes_total"], 11)
        self.assertIn("[path]", entries[0]["label"])
        self.assertEqual(entries[1]["id"], "checkpoint:checkpoint-1")
        self.assertEqual(entries[1]["kind"], "checkpoint_diff")
        rendered = repr(result)
        self.assertNotIn("/tmp/private-plan", rendered)
        self.assertNotIn("output.txt", rendered)

    def test_artifact_list_ignores_tasks_without_output_references(self) -> None:
        task_store = SimpleNamespace(
            tasks={
                "task-1": FakeTaskState(
                    id="task-1",
                    description="no output task",
                    output_artifact_id=None,
                    output_file=None,
                    output_offset=0,
                )
            }
        )
        output_store = FakeTaskOutputStore({})
        handles = SimpleNamespace(task_output_store=output_store, task_store=task_store)
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=handles,
            )
        )
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-empty-task"},
            }
        )

        listed = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.list",
                "params": {"session_id": "artifact-empty-task"},
            }
        )
        opened = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "artifact.open",
                "params": {
                    "artifact_id": "task-1",
                    "session_id": "artifact-empty-task",
                },
            }
        )

        self.assertTrue(listed["result"]["enabled"])
        self.assertEqual(listed["result"]["entries"], [])
        self.assertFalse(opened["result"]["found"])
        self.assertIn("unknown artifact id", opened["result"]["message"])

    def test_artifact_open_reads_task_output_tail_with_redaction(self) -> None:
        task_store = SimpleNamespace(
            tasks={
                "task-1": FakeTaskState(
                    id="task-1",
                    description="run task",
                    output_artifact_id="task-output:test-session:task-1",
                )
            }
        )
        output_store = FakeTaskOutputStore(
            {"task-1": b"first line\npath /tmp/private.log\nlast line"}
        )
        handles = SimpleNamespace(task_output_store=output_store, task_store=task_store)

        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=handles,
            )
        )
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-tail"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.open",
                "params": {
                    "artifact_id": "task-output:test-session:task-1",
                    "bytes": 64,
                    "session_id": "artifact-tail",
                },
            }
        )

        result = response["result"]
        self.assertTrue(result["found"])
        self.assertEqual(result["kind"], "task_output")
        self.assertEqual(result["mode"], "tail")
        self.assertIn("path [path]", result["text"])
        self.assertNotIn("/tmp/private.log", result["text"])
        self.assertEqual(output_store.tail_calls[0], {"max_bytes": 64, "task_id": "task-1"})

    def test_artifact_open_reads_task_output_range_for_paging(self) -> None:
        task_store = SimpleNamespace(tasks={"task-1": FakeTaskState(id="task-1")})
        output_store = FakeTaskOutputStore({"task-1": b"abcdefghi"})
        handles = SimpleNamespace(task_output_store=output_store, task_store=task_store)
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=handles,
            )
        )
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-range"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.open",
                "params": {
                    "artifact_id": "task-1",
                    "bytes": 3,
                    "offset": 2,
                    "session_id": "artifact-range",
                },
            }
        )

        result = response["result"]
        self.assertEqual(result["mode"], "range")
        self.assertEqual(result["text"], "cde")
        self.assertEqual(result["start_offset"], 2)
        self.assertEqual(result["next_offset"], 5)
        self.assertTrue(result["truncated_after"])
        self.assertEqual(
            output_store.range_calls[0],
            {"max_bytes": 3, "offset": 2, "task_id": "task-1"},
        )

    def test_artifact_open_delegates_checkpoint_diff_preview(self) -> None:
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
        )
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-checkpoint"},
            }
        )
        service = FakeCheckpointService()
        manager._sessions["artifact-checkpoint"].checkpoint_service = service

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.open",
                "params": {
                    "artifact_id": "checkpoint:checkpoint-1",
                    "context": 5,
                    "file_path": "README.md",
                    "session_id": "artifact-checkpoint",
                },
            }
        )

        result = response["result"]
        self.assertTrue(result["found"])
        self.assertEqual(result["kind"], "checkpoint_diff")
        self.assertEqual(result["id"], "checkpoint:checkpoint-1")
        self.assertIn("diff --git", result["rendered"])
        self.assertEqual(
            service.preview_calls[0],
            {
                "checkpoint_id": "checkpoint-1",
                "context": 5,
                "delete_created": False,
                "paths": ("README.md",),
            },
        )

    def test_artifact_open_reports_unknown_task_output_id(self) -> None:
        output_store = FakeTaskOutputStore({})
        handles = SimpleNamespace(
            task_output_store=output_store,
            task_store=SimpleNamespace(tasks={}),
        )
        manager = GatewaySessionManager(
            create_raygent=lambda **kwargs: FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=handles,
            )
        )
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "artifact-missing"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "artifact.open",
                "params": {
                    "artifact_id": "missing-artifact",
                    "session_id": "artifact-missing",
                },
            }
        )

        self.assertTrue(response["result"]["enabled"])
        self.assertFalse(response["result"]["found"])
        self.assertIn("unknown artifact id", response["result"]["message"])

    def test_rollback_restore_and_undo_are_blocked_while_session_runs(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        manager = GatewaySessionManager(create_raygent=fake_create_raygent)
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "busy-rollback-session"},
            }
        )
        service = FakeCheckpointService()
        record = manager._sessions["busy-rollback-session"]
        record.checkpoint_service = service
        record.running = True

        restored = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "rollback.restore",
                "params": {
                    "hash": "checkpoint-1",
                    "session_id": "busy-rollback-session",
                },
            }
        )
        undone = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "rollback.undo",
                "params": {"session_id": "busy-rollback-session"},
            }
        )

        self.assertFalse(restored["result"]["success"])
        self.assertTrue(restored["result"]["busy"])
        self.assertFalse(undone["result"]["success"])
        self.assertTrue(undone["result"]["busy"])
        self.assertEqual(service.preview_calls, [])
        self.assertEqual(service.restore_calls, [])

    def test_rollback_restore_blocks_prompt_until_restore_finishes(self) -> None:
        case = self
        preview_started = threading.Event()
        release_restore = threading.Event()

        class BlockingCheckpointService(FakeCheckpointService):
            async def preview_restore(
                self,
                checkpoint_id: str,
                *,
                paths: tuple[str, ...] = (),
                context: int = 3,
                delete_created: bool = False,
            ) -> FakeCheckpointPreview | None:
                preview_started.set()
                case.assertTrue(release_restore.wait(2), "restore was not released")
                return await super().preview_restore(
                    checkpoint_id,
                    paths=paths,
                    context=context,
                    delete_created=delete_created,
                )

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        manager = GatewaySessionManager(create_raygent=fake_create_raygent)
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "restore-race-session"},
            }
        )
        service = BlockingCheckpointService()
        record = manager._sessions["restore-race-session"]
        record.checkpoint_service = service
        restore_response: list[dict[str, Any] | None] = []

        def run_restore() -> None:
            restore_response.append(
                server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "rollback.restore",
                        "params": {
                            "hash": "checkpoint-1",
                            "session_id": "restore-race-session",
                        },
                    }
                )
            )

        restore_thread = threading.Thread(target=run_restore)
        restore_thread.start()
        try:
            self.assertTrue(preview_started.wait(2), "restore did not start")
            prompt = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "session.prompt",
                    "params": {
                        "prompt": "start while restore mutates files",
                        "session_id": "restore-race-session",
                    },
                }
            )
        finally:
            release_restore.set()
            restore_thread.join(2)

        self.assertFalse(restore_thread.is_alive())
        self.assertEqual(prompt["error"]["code"], -32000)
        self.assertIn("checkpoint restore in progress", prompt["error"]["message"])
        self.assertEqual(record.session.prompts, [])
        self.assertTrue(restore_response[0]["result"]["success"])

    def test_session_create_accepts_top_level_runtime_profile_fields(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "context": "environment",
                    "permission_mode": "dontAsk",
                    "session_id": "top-level-profile",
                    "tools": "file",
                },
            }
        )

        self.assertEqual(captured["tools"], "file")
        self.assertEqual(captured["context"], "environment")
        self.assertEqual(getattr(captured["permission_context"], "mode"), "dontAsk")
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "environment",
                "enable_bash": False,
                "enable_goal_runtime": False,
                "goal_runtime_install_on_create": False,
                "permission_mode": "dontAsk",
                "tools": "file",
            },
        )

    def test_session_create_keeps_default_runtime_factory_options_absent(self) -> None:
        captured: dict[str, Any] = {}
        bridge = object()

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                permission_handler=bridge,
            ),
        )

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "default-runtime"},
            }
        )

        self.assertEqual(captured["tools"], "none")
        self.assertEqual(captured["context"], "none")
        self.assertNotIn("permission_handler", captured)
        self.assertNotIn("permission_context", captured)
        self.assertNotIn("tool_profile_options", captured)
        self.assertNotIn("goal_runtime_options", captured)
        self.assertNotIn("agent_options", captured)
        self.assertNotIn("tool_catalog_provider", captured)

    def test_session_create_does_not_attach_workspace_skills_to_no_tool_session(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "brief",
                "description: Brief a topic.",
                "Brief the topic.",
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "no-tool-skills"},
                }
            )

        self.assertEqual(response["result"]["session_id"], "no-tool-skills")
        self.assertEqual(captured["tools"], "none")
        self.assertNotIn("agent_options", captured)
        self.assertNotIn("tool_catalog_provider", captured)
        self.assertNotIn("persistence_options", captured)

    def test_session_create_does_not_attach_workspace_skills_to_chat_preset(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "brief",
                "description: Brief a topic.",
                "Brief the topic.",
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "preset": "chat",
                        "session_id": "chat-no-runtime-skills",
                    },
                }
            )

        self.assertEqual(response["result"]["session_id"], "chat-no-runtime-skills")
        self.assertEqual(captured["preset"], "chat")
        self.assertNotIn("agent_options", captured)
        self.assertNotIn("tool_catalog_provider", captured)

    def test_session_create_attaches_workspace_skills_to_tool_capable_session(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "brief",
                "description: Brief a topic.",
                "Brief the topic.",
            )
            _write_workspace_skill(
                root,
                "forked",
                "description: Fork a topic.\ncontext: fork",
                "Fork the topic.",
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "runtime_profile": {"tools": "file"},
                        "session_id": "tool-skill-session",
                    },
                }
            )

        self.assertEqual(response["result"]["session_id"], "tool-skill-session")
        self.assertEqual(captured["tools"], "file")
        self.assertIn("agent_options", captured)
        self.assertIn("tool_catalog_provider", captured)
        self.assertTrue(callable(captured["tool_catalog_provider"]))
        skill_provider = getattr(captured["agent_options"], "skill_provider")
        skills = asyncio.run(skill_provider(object(), object()))
        self.assertEqual([skill.name for skill in skills], ["brief"])

    def test_session_create_does_not_attach_workspace_agents_to_no_tool_session(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [agents]
                enabled = true
                directories = [".raygent/agents"]
                """,
            )
            _write_workspace_agent(root, "reviewer", "Review changes before commit")
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "no-tool-agents"},
                }
            )

        self.assertEqual(response["result"]["session_id"], "no-tool-agents")
        self.assertEqual(captured["tools"], "none")
        self.assertNotIn("agent_options", captured)
        self.assertNotIn("tool_catalog_provider", captured)

    def test_session_create_attaches_workspace_agents_to_tool_capable_session(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [agents]
                enabled = true
                directories = [".raygent/agents"]
                """,
            )
            _write_workspace_agent(root, "reviewer", "Review changes before commit")
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "runtime_profile": {"tools": "file"},
                        "session_id": "tool-agent-session",
                    },
                }
            )

        self.assertEqual(response["result"]["session_id"], "tool-agent-session")
        self.assertEqual(captured["tools"], "file")
        self.assertIn("agent_options", captured)
        self.assertIn("tool_catalog_provider", captured)
        self.assertTrue(getattr(captured["persistence_options"], "enable_runtime_tasks"))
        provider = captured["tool_catalog_provider"]
        tools = asyncio.run(provider(SimpleNamespace(tools=()), SimpleNamespace(runtime=None), ()))
        self.assertEqual([getattr(tool, "name", "") for tool in tools], ["Agent"])
        validation = asyncio.run(
            tools[0].validate_input(
                AgentToolInput(prompt="review this", subagent_type="reviewer"),
                SimpleNamespace(runtime=None),
            )
        )
        self.assertEqual(getattr(validation, "result"), "error")
        self.assertIn("active Raygent runtime context", getattr(validation, "message"))
        self.assertNotIn("Private agent prompt", str(response["result"]["info"]))

    def test_delegation_status_pause_and_interrupt_use_live_task_state(self) -> None:
        task_store = AppStateStore()
        task_store.register_task(
            LocalAgentState(
                id="agent-one",
                type="local_agent",
                description="Review changes",
                status="running",
                start_time=123.0,
                agent_type="reviewer",
                model="demo-model",
                tool_names=("Read", "Grep"),
            )
        )

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=SimpleNamespace(task_store=task_store),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "delegation-session"},
            }
        )

        status = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "delegation.status",
                "params": {},
            }
        )["result"]
        self.assertFalse(status["durable"])
        self.assertFalse(status["pause_supported"])
        self.assertEqual(status["active"][0]["subagent_id"], "agent-one")
        self.assertEqual(status["active"][0]["agent_type"], "reviewer")
        self.assertEqual(status["active"][0]["tool_count"], 2)

        paused = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "delegation.pause",
                "params": {"paused": True},
            }
        )["result"]
        self.assertFalse(paused["pause_supported"])
        self.assertIn("not supported", paused["warning"])

        stopped = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "subagent.interrupt",
                "params": {"subagent_id": "agent-one"},
            }
        )["result"]
        self.assertTrue(stopped["found"])
        self.assertTrue(stopped["stopped"])
        self.assertEqual(stopped["status"], "killed")
        self.assertEqual(task_store.tasks["agent-one"].status, "killed")

    def test_delegation_status_terminal_memory_state_evicts_stale_durable_row(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            runtime_task_store = JsonRuntimeTaskStore(runtime_task_dir(root))
            runtime_task_scope = RuntimeTaskScope(session_id="terminal-reconcile")
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="agent-terminal",
                        task_type="local_agent",
                        session_id="terminal-reconcile",
                        status="running",
                        description="Stale durable state",
                        agent_id="agent-terminal",
                        metadata={"agent_type": "reviewer"},
                    )
                )
            )
            task_store = AppStateStore()
            task_store.register_task(
                LocalAgentState(
                    id="agent-terminal",
                    type="local_agent",
                    description="Finished in memory",
                    status="completed",
                    start_time=123.0,
                    agent_type="reviewer",
                )
            )

            def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
                return FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                    handles=SimpleNamespace(
                        task_store=task_store,
                        runtime_task_store=runtime_task_store,
                        runtime_task_scope=runtime_task_scope,
                    ),
                )

            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "terminal-reconcile"},
                }
            )
            status = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "delegation.status",
                    "params": {"session_id": "terminal-reconcile"},
                }
            )["result"]

        self.assertEqual(status["active"], [])

    def test_subagent_interrupt_reports_actual_post_stop_state(self) -> None:
        task_store = AppStateStore()
        task_store.register_task(
            LocalAgentState(
                id="agent-race",
                type="local_agent",
                description="Completes while stopping",
                status="running",
                start_time=123.0,
                agent_type="reviewer",
            )
        )

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                handles=SimpleNamespace(task_store=task_store),
            )

        async def complete_instead_of_kill(task_id: str, store: AppStateStore) -> None:
            store.tasks[task_id].status = "completed"

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "stop-race"},
            }
        )
        with patch(
            "raygent_harness.core.tasks.stop_task.stop_task",
            side_effect=complete_instead_of_kill,
        ):
            stopped = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "subagent.interrupt",
                    "params": {
                        "session_id": "stop-race",
                        "subagent_id": "agent-race",
                    },
                }
            )["result"]

        self.assertTrue(stopped["found"])
        self.assertFalse(stopped["stopped"])
        self.assertEqual(stopped["status"], "completed")

    def test_delegation_status_includes_durable_runtime_task_rows(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            runtime_task_store = JsonRuntimeTaskStore(runtime_task_dir(root))
            runtime_task_scope = RuntimeTaskScope(session_id="durable-delegation")
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="task-durable",
                        task_type="local_agent",
                        session_id="durable-delegation",
                        status="running",
                        description="Review durable state",
                        agent_id="task-durable",
                        query_depth=1,
                        metadata={"agent_type": "reviewer"},
                        created_at=123.0,
                        updated_at=124.0,
                    )
                )
            )
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="task-terminal",
                        task_type="local_agent",
                        session_id="durable-delegation",
                        status="auto_blocked",
                        description="Terminal durable state",
                        agent_id="task-terminal",
                        metadata={"agent_type": "reviewer"},
                        created_at=125.0,
                    )
                )
            )

            def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
                return FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                    handles=SimpleNamespace(
                        task_store=AppStateStore(),
                        runtime_task_store=runtime_task_store,
                        runtime_task_scope=runtime_task_scope,
                    ),
                )

            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "session_id": "durable-delegation",
                    },
                }
            )

            status = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "delegation.status",
                    "params": {"session_id": "durable-delegation"},
                }
            )["result"]
            stopped = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "subagent.interrupt",
                    "params": {
                        "session_id": "durable-delegation",
                        "subagent_id": "task-durable",
                    },
                }
            )["result"]
            cancelled = asyncio.run(
                runtime_task_store.get(runtime_task_scope, "task-durable")
            )

        self.assertTrue(status["durable"])
        self.assertEqual(len(status["active"]), 1)
        self.assertEqual(status["active"][0]["subagent_id"], "task-durable")
        self.assertTrue(status["active"][0]["durable"])
        self.assertEqual(status["active"][0]["agent_type"], "reviewer")
        self.assertEqual(status["active"][0]["goal"], "Review durable state")
        self.assertEqual(status["active"][0]["depth"], 2)
        self.assertTrue(stopped["found"])
        self.assertTrue(stopped["stopped"])
        self.assertEqual(stopped["status"], "killed")
        self.assertEqual(cancelled.status, "killed")
        self.assertEqual(cancelled.cancellation_reason, "explicit_stop")

    def test_spawn_tree_replay_snapshots_use_external_session_tokens(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            explicit_label = (
                "Authorization: Bearer abcdefghijklmnop "
                "/Users/alice/private.txt"
            )
            derived_goal = (
                "Inspect API_KEY=goal-secret-value at /private/tmp/agent-plan.txt"
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "replay-session"},
                }
            )
            saved = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "spawn_tree.save",
                    "params": {
                        "finished_at": 200.0,
                        "label": explicit_label,
                        "subagents": [
                            {
                                "goal": "Review changes",
                                "id": "agent-one",
                                "index": 0,
                                "filesRead": ["/Users/example/project/private.py", "relative.py"],
                                "outputTail": [
                                    {
                                        "preview": "opened /private/tmp/secret.txt",
                                        "tool": "Read",
                                    }
                                ],
                                "status": "completed",
                                "system_prompt": "must drop",
                            }
                        ],
                    },
                }
            )["result"]
            derived_saved = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 21,
                    "method": "spawn_tree.save",
                    "params": {
                        "finished_at": 201.0,
                        "subagents": [
                            {
                                "goal": derived_goal,
                                "id": "agent-two",
                                "status": "completed",
                            }
                        ],
                    },
                }
            )["result"]

            snapshot_files = {
                path.stem: path
                for path in (tui_state_dir(root) / "spawn-trees").glob("*/st1_*.json")
            }
            self.assertEqual(set(snapshot_files), {saved["token"], derived_saved["token"]})
            for path in snapshot_files.values():
                persisted = path.read_text(encoding="utf-8")
                self.assertNotIn("abcdefghijklmnop", persisted)
                self.assertNotIn("goal-secret-value", persisted)
                self.assertNotIn("/Users/alice/private.txt", persisted)
                self.assertNotIn("/private/tmp/agent-plan.txt", persisted)

            legacy_payload = json.loads(
                snapshot_files[saved["token"]].read_text(encoding="utf-8")
            )
            legacy_payload["label"] = explicit_label
            snapshot_files[saved["token"]].write_text(
                json.dumps(legacy_payload, sort_keys=True),
                encoding="utf-8",
            )
            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "spawn_tree.list",
                    "params": {},
                }
            )["result"]
            derived_loaded = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 41,
                    "method": "spawn_tree.load",
                    "params": {"token": derived_saved["token"]},
                }
            )["result"]
            loaded = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "spawn_tree.load",
                    "params": {"token": saved["token"]},
                }
            )["result"]

            malformed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "spawn_tree.load",
                    "params": {"token": "../../workspace-secret"},
                }
            )["result"]
            absolute = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "spawn_tree.load",
                    "params": {"token": "/tmp/snapshot.json"},
                }
            )["result"]

            self.assertTrue(
                snapshot_files[saved["token"]].is_relative_to(tui_state_dir(root))
            )
            self.assertFalse((root / ".raygent" / "tui" / "spawn-trees").exists())

        self.assertTrue(saved["saved"])
        self.assertRegex(saved["token"], r"^st1_[0-9]{13}_[0-9a-f]{16}$")
        listed_by_token = {entry["token"]: entry for entry in listed["entries"]}
        self.assertEqual(set(listed_by_token), {saved["token"], derived_saved["token"]})
        self.assertTrue(loaded["found"])
        self.assertTrue(derived_loaded["found"])
        self.assertEqual(loaded["subagents"][0]["goal"], "Review changes")
        self.assertIn("API_KEY=[redacted]", derived_loaded["label"])
        self.assertIn("[path]", derived_loaded["label"])
        self.assertEqual(loaded["subagents"][0]["filesRead"], ["[path]", "relative.py"])
        self.assertEqual(loaded["subagents"][0]["outputTail"][0]["preview"], "opened [path]")
        self.assertNotIn("system_prompt", loaded["subagents"][0])
        for payload in (listed_by_token[saved["token"]], loaded):
            rendered = json.dumps(payload, sort_keys=True)
            self.assertNotIn("abcdefghijklmnop", rendered)
            self.assertNotIn("/Users/alice/private.txt", rendered)
        self.assertFalse(malformed["found"])
        self.assertFalse(absolute["found"])

    def test_spawn_tree_tokens_cannot_cross_sessions(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as tmp:
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            for session_id in ("tenant/a", "tenant_a"):
                server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": session_id,
                        "method": "session.create",
                        "params": {"cwd": tmp, "session_id": session_id},
                    }
                )
            saved = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "spawn_tree.save",
                    "params": {
                        "session_id": "tenant/a",
                        "subagents": [{"goal": "Review", "id": "agent-a"}],
                    },
                }
            )["result"]
            cross_session = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "spawn_tree.load",
                    "params": {
                        "session_id": "tenant_a",
                        "token": saved["token"],
                    },
                }
            )["result"]

        self.assertFalse(cross_session["found"])
        self.assertEqual(cross_session["session_id"], "tenant_a")

    def test_session_create_accepts_chat_preset(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-chat",
                    "model": "demo-model",
                    "preset": "chat",
                    "session_id": "preset-chat",
                },
            }
        )

        self.assertEqual(captured["preset"], "chat")
        self.assertEqual(captured["overlays"], ())
        self.assertNotIn("tools", captured)
        self.assertNotIn("context", captured)
        preset_options = captured["preset_options"]
        self.assertEqual(str(getattr(preset_options, "project_root")), "/tmp/raygent-chat")
        self.assertIsNone(getattr(preset_options, "task_output_dir"))
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "none",
                "preset": "chat",
                "preset_capabilities": ["transcripts", "session_index", "compaction"],
                "preset_options": _catalog_preset_options(),
                "preset_snapshot_version": 1,
                "tools": "none",
            },
        )

    def test_session_create_accepts_minimal_preset(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-minimal",
                    "model": "demo-model",
                    "preset": "minimal",
                    "session_id": "preset-minimal",
                },
            }
        )

        self.assertEqual(captured["preset"], "minimal")
        self.assertEqual(captured["overlays"], ())
        self.assertNotIn("permission_handler", captured)
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "none",
                "preset": "minimal",
                "preset_capabilities": [],
                "preset_options": _catalog_preset_options(),
                "preset_snapshot_version": 1,
                "tools": "none",
            },
        )

    def test_session_create_accepts_durable_session_preset_with_safe_options(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-long",
                    "model": "demo-model",
                    "overlays": ["task_output", "session_index", "task_output"],
                    "preset": "durable_session",
                    "session_id": "preset-long",
                },
            }
        )

        self.assertEqual(captured["preset"], "durable_session")
        self.assertEqual(captured["overlays"], ("task_output", "session_index"))
        preset_options = captured["preset_options"]
        self.assertEqual(str(getattr(preset_options, "project_root")), "/tmp/raygent-long")
        self.assertIsNone(getattr(preset_options, "task_output_dir"))
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "none",
                "preset": "durable_session",
                "preset_capabilities": [
                    "transcripts",
                    "events",
                    "runtime_tasks",
                    "compaction",
                    "artifacts",
                    "session_index",
                ],
                "preset_overlays": ["task_output", "session_index"],
                "preset_options": _catalog_preset_options(),
                "preset_snapshot_version": 1,
                "tools": "none",
            },
        )

    def test_session_create_passes_runtime_task_preset_option(self) -> None:
        captured: dict[str, Any] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-runtime-tasks-off",
                    "model": "demo-model",
                    "preset": "durable_session",
                    "preset_options": {"enable_runtime_tasks": False},
                    "session_id": "runtime-tasks-off",
                },
            }
        )

        self.assertFalse(getattr(captured["preset_options"], "enable_runtime_tasks"))
        self.assertFalse(
            response["result"]["info"]["runtime_profile"]["preset_options"][
                "enable_runtime_tasks"
            ]
        )

    def test_session_create_rejects_unsafe_preset_inputs_before_factory(self) -> None:
        calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        unknown = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"preset": "repo_maintainer", "session_id": "bad-preset"},
            }
        )
        overlay = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.create",
                "params": {
                    "overlays": ["bash"],
                    "preset": "chat",
                    "session_id": "bad-overlay",
                },
            }
        )
        mixed = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.create",
                "params": {
                    "preset": "chat",
                    "runtime_profile": {"tools": "file"},
                    "session_id": "bad-mix",
                },
            }
        )

        self.assertEqual(calls, 0)
        self.assertEqual(unknown["error"]["code"], -32602)
        self.assertIn("Raygent preset must be one of", unknown["error"]["message"])
        self.assertEqual(overlay["error"]["code"], -32602)
        self.assertIn("preset overlays must be one of", overlay["error"]["message"])
        self.assertNotIn("bash", overlay["error"]["message"])
        self.assertEqual(mixed["error"]["code"], -32602)
        self.assertIn("cannot be combined with runtime_profile", mixed["error"]["message"])

    def test_session_create_requires_permission_handler_for_developer_authority(self) -> None:
        calls = 0
        provider_calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            nonlocal provider_calls
            provider_calls += 1
            return StaticGatewayProvider(response_text="should not resolve")

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                provider_resolver=fake_provider_resolver,
            ),
        )
        missing_handler = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "preset": "developer",
                    "preset_options": _developer_acknowledgements(),
                    "session_id": "missing-handler",
                },
            }
        )

        self.assertEqual(calls, 0)
        self.assertEqual(provider_calls, 0)
        self.assertEqual(missing_handler["error"]["code"], -32602)
        self.assertIn("requires a permission handler", missing_handler["error"]["message"])

    def test_session_create_rejects_full_agent_without_required_inputs(self) -> None:
        calls = 0
        provider_calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        def fake_provider_resolver(spec: object | None) -> StaticGatewayProvider:
            nonlocal provider_calls
            provider_calls += 1
            return StaticGatewayProvider(response_text="should not resolve")

        missing_ack = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                provider_resolver=fake_provider_resolver,
            ),
        ).dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"preset": "full_agent", "session_id": "missing-full-agent-ack"},
            }
        )
        missing_handler = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                provider_resolver=fake_provider_resolver,
            ),
        ).dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.create",
                "params": {
                    "preset": "full_agent",
                    "preset_options": _full_agent_acknowledgements(),
                    "session_id": "missing-full-agent-handler",
                },
            }
        )

        self.assertEqual(calls, 0)
        self.assertEqual(provider_calls, 0)
        self.assertEqual(missing_ack["error"]["code"], -32602)
        self.assertIn("full_agent preset requires acknowledgements", missing_ack["error"]["message"])
        self.assertEqual(missing_handler["error"]["code"], -32602)
        self.assertIn("requires a permission handler", missing_handler["error"]["message"])

    def test_session_create_accepts_guarded_developer_preset(self) -> None:
        captured: dict[str, Any] = {}
        bridge = object()

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                permission_handler=bridge,
            ),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "cwd": "/tmp/raygent-dev",
                    "model": "demo-model",
                    "preset": "developer",
                    "preset_options": _developer_acknowledgements(),
                    "session_id": "preset-dev",
                },
            }
        )

        self.assertEqual(captured["preset"], "developer")
        self.assertIs(captured["permission_handler"], bridge)
        preset_options = captured["preset_options"]
        acknowledgements = getattr(preset_options, "acknowledgements")
        for key in _developer_acknowledgements()["acknowledgements"]:
            self.assertTrue(getattr(acknowledgements, key))
        self.assertIsNone(getattr(preset_options, "task_output_dir"))
        self.assertEqual(
            response["result"]["info"]["runtime_profile"],
            {
                "context": "project",
                "preset": "developer",
                "preset_capabilities": [
                    "project_context",
                    "transcripts",
                    "events",
                    "artifacts",
                    "session_index",
                    "project_tools",
                    "file_mutation_policy",
                    "bash",
                    "agents_ready",
                    "mcp_ready",
                    "worktree_ready",
                ],
                "preset_options": _catalog_preset_options(
                    acknowledgements=_developer_acknowledgements()["acknowledgements"],
                ),
                "preset_snapshot_version": 1,
                "tools": "project",
            },
        )

    def test_session_create_accepts_guarded_full_agent_preset_with_memory_dir(self) -> None:
        captured: dict[str, Any] = {}
        bridge = object()

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                permission_handler=bridge,
            ),
        )

        with tempfile.TemporaryDirectory() as tmp:
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": tmp,
                        "model": "demo-model",
                        "preset": "full_agent",
                        "preset_options": {
                            **_full_agent_acknowledgements(),
                            "memory_dir": "memory",
                        },
                        "session_id": "preset-full-agent",
                    },
                }
            )

            self.assertEqual(captured["preset"], "full_agent")
            self.assertIs(captured["permission_handler"], bridge)
            preset_options = captured["preset_options"]
            acknowledgements = getattr(preset_options, "acknowledgements")
            for key in _full_agent_acknowledgements()["acknowledgements"]:
                self.assertTrue(getattr(acknowledgements, key))
            self.assertEqual(
                str(getattr(preset_options, "memory_dir")),
                str(Path(tmp) / "memory"),
            )
            runtime_profile = response["result"]["info"]["runtime_profile"]
            self.assertEqual(runtime_profile["preset"], "full_agent")
            self.assertEqual(runtime_profile["tools"], "project")
            self.assertIn("project_tools", runtime_profile["preset_capabilities"])
            self.assertIn("bash", runtime_profile["preset_capabilities"])
            self.assertEqual(runtime_profile["preset_options"]["memory_dir"], "memory")
            self.assertNotIn(tmp, json.dumps(runtime_profile))

    def test_session_create_attaches_permission_bridge_for_tool_profiles(self) -> None:
        captured: dict[str, Any] = {}
        bridge = object()

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                permission_handler=bridge,
            ),
        )

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "runtime_profile": {"tools": "file"},
                    "session_id": "tool-runtime",
                },
            }
        )

        self.assertIs(captured["permission_handler"], bridge)
        self.assertNotIn("permission_context", captured)

    def test_session_create_rejects_unsafe_runtime_profile_before_factory(self) -> None:
        calls = 0

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            nonlocal calls
            calls += 1
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )

        bypass = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "runtime_profile": {"permission_mode": "bypassPermissions"},
                    "session_id": "bad-bypass",
                },
            }
        )
        bash_without_project = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.create",
                "params": {
                    "runtime_profile": {"enable_bash": True, "tools": "file"},
                    "session_id": "bad-bash",
                },
            }
        )
        goal_install_without_goal_runtime = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.create",
                "params": {
                    "runtime_profile": {"goal_runtime_install_on_create": True},
                    "session_id": "bad-goal",
                },
            }
        )

        self.assertEqual(calls, 0)
        self.assertEqual(bypass["error"]["code"], -32602)
        self.assertIn("permission_mode", bypass["error"]["message"])
        self.assertNotIn("bypassPermissions", bypass["error"]["message"])
        self.assertEqual(bash_without_project["error"]["code"], -32602)
        self.assertIn("enable_bash requires tools='project'", bash_without_project["error"]["message"])
        self.assertEqual(goal_install_without_goal_runtime["error"]["code"], -32602)
        self.assertIn(
            "goal_runtime_install_on_create requires enable_goal_runtime=true",
            goal_install_without_goal_runtime["error"]["message"],
        )

    def test_session_create_resolves_provider_profile_default_provider(self) -> None:
        captured: dict[str, Any] = {}
        resolved_specs: list[object | None] = []

        def fake_resolver(spec: object | None) -> StaticGatewayProvider:
            resolved_specs.append(spec)
            return StaticGatewayProvider(response_text="profile provider")

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            captured.update(kwargs)
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                provider_resolver=fake_resolver,
            ),
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "provider_profile": "deepseek",
                    "session_id": "profile-session",
                },
            }
        )

        self.assertEqual(
            resolved_specs,
            ["raygent_tui.providers.deepseek:build_provider"],
        )
        self.assertIsInstance(captured["provider"], StaticGatewayProvider)
        self.assertEqual(captured["model"], "deepseek-v4-flash")
        self.assertEqual(response["result"]["info"]["model"], "deepseek-v4-flash")
        self.assertEqual(response["result"]["info"]["profile_name"], "deepseek")

    def test_session_create_explicit_provider_wins_over_profile_default(self) -> None:
        resolved_specs: list[object | None] = []

        def fake_resolver(spec: object | None) -> StaticGatewayProvider:
            resolved_specs.append(spec)
            return StaticGatewayProvider(response_text="explicit provider")

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=lambda **kwargs: FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                ),
                provider_resolver=fake_resolver,
            ),
        )
        explicit_provider = {
            "config": {"response_text": "explicit"},
            "ref": "tui_gateway.session:StaticGatewayProvider",
        }

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "model": "demo-model",
                    "provider": explicit_provider,
                    "provider_profile": "deepseek",
                    "session_id": "explicit-provider-session",
                },
            }
        )

        self.assertEqual(resolved_specs, [explicit_provider])

    def test_prompt_submit_runs_session_and_emits_busy_then_idle(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-2",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )

        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-2", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-2", "text": "hello"},
            }
        )

        self.assertEqual(response["result"]["ok"], True)
        self.assertEqual(response["result"]["subtype"], "success")
        self.assertEqual(session.prompts, ["hello"])
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            ["session.info", "status.update", "status.update"],
        )
        self.assertEqual(frames[1]["params"]["payload"]["kind"], "busy")
        self.assertEqual(frames[2]["params"]["payload"]["kind"], "idle")
        self.assertEqual(frames[1]["params"]["session_id"], "session-2")
        self.assertEqual(frames[2]["params"]["session_id"], "session-2")

    def test_prompt_submit_records_usage_and_emits_usage_update(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="usage-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            budget=FakeBudget(max_turns=12, max_budget_usd=2.5),
            result_num_turns=2,
            result_usage=FakeUsageTotals(
                input_tokens=120,
                output_tokens=80,
                cache_creation_input_tokens=10,
                cache_read_input_tokens=30,
                cost_usd=0.1234,
                cost_status="estimated",
                cost_source="provider_usage",
            ),
        )

        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "usage-session", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "usage-session", "text": "hello"},
            }
        )

        usage = response["result"]["usage"]
        self.assertEqual(
            usage,
            {
                "budget_exceeded": False,
                "budget_max_turns": 12,
                "budget_max_usd": 2.5,
                "cache_read": 30,
                "cache_write": 10,
                "calls": 2,
                "cost_source": "provider_usage",
                "cost_status": "estimated",
                "cost_usd": 0.1234,
                "input": 120,
                "last_result_subtype": "success",
                "model": "demo-model",
                "output": 80,
                "total": 240,
            },
        )
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            ["session.info", "status.update", "usage.update", "status.update"],
        )
        self.assertEqual(frames[2]["params"]["payload"], usage)
        self.assertEqual(frames[2]["params"]["session_id"], "usage-session")

        usage_rpc = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.usage",
                "params": {"session_id": "usage-session"},
            }
        )
        self.assertEqual(usage_rpc["result"], usage)

        activated = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.activate",
                "params": {"session_id": "usage-session"},
            }
        )
        self.assertEqual(activated["result"]["info"]["usage"], usage)

        model_update = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "config.set",
                "params": {
                    "key": "model",
                    "session_id": "usage-session",
                    "value": "updated-model",
                },
            }
        )
        self.assertEqual(
            model_update["result"]["info"]["usage"]["model"],
            "updated-model",
        )

    def test_sessionless_prompt_pins_target_before_concurrent_activation(self) -> None:
        frames: list[dict[str, Any]] = []
        sessions: dict[str, FakeRaygentSession] = {}

        def create(**kwargs: Any) -> FakeRaygentSession:
            session_id = str(kwargs["session_id"])
            session = FakeRaygentSession(
                session_id=session_id,
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
            sessions[session_id] = session
            return session

        manager = GatewaySessionManager(create_raygent=create)
        server = GatewayServer(event_sink=frames.append, session_manager=manager)
        for session_id in ("session-a", "session-b"):
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": session_id,
                    "method": "session.create",
                    "params": {"model": "demo-model", "session_id": session_id},
                }
            )
        manager.activate({"session_id": "session-a"})
        resolve_target = manager.resolve_target_session_id

        def resolve_and_switch(params: Mapping[str, Any] | None) -> str:
            target = resolve_target(params)
            manager.activate({"session_id": "session-b"})
            return target

        manager.resolve_target_session_id = resolve_and_switch  # type: ignore[method-assign]

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prompt.submit",
                "params": {"text": "pin this turn"},
            }
        )

        self.assertTrue(response["result"]["ok"])
        self.assertEqual(sessions["session-a"].prompts, ["pin this turn"])
        self.assertEqual(sessions["session-b"].prompts, [])
        prompt_frames = [
            frame
            for frame in frames
            if frame["params"]["type"] == "status.update"
        ]
        self.assertEqual(
            [frame["params"]["session_id"] for frame in prompt_frames],
            ["session-a", "session-a"],
        )

    def test_budget_exceeded_result_subtype_surfaces_in_usage(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="budget-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            budget=FakeBudget(max_turns=5, max_budget_usd=0.01),
            result_num_turns=1,
            result_subtype="error_max_budget_usd",
            result_usage={
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
                "cost_source": "turn_budget",
                "cost_status": "actual",
                "cost_usd": 0.02,
                "input_tokens": 100,
                "output_tokens": 40,
            },
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "budget-session", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "budget-session", "text": "hello"},
            }
        )

        usage = response["result"]["usage"]
        self.assertTrue(usage["budget_exceeded"])
        self.assertEqual(usage["last_result_subtype"], "error_max_budget_usd")
        self.assertEqual(usage["budget_max_usd"], 0.01)
        self.assertEqual(usage["cost_status"], "actual")
        self.assertEqual(usage["cost_source"], "turn_budget")
        usage_event = next(
            frame for frame in frames if frame["params"]["type"] == "usage.update"
        )
        self.assertTrue(usage_event["params"]["payload"]["budget_exceeded"])

    def test_usage_tracks_latest_budget_subtype_and_explicit_zero_turns(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="budget-clear-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            budget=FakeBudget(max_turns=5, max_budget_usd=0.05),
            result_sequence=[
                SimpleNamespace(
                    num_turns=1,
                    result="budget hit",
                    subtype="error_max_budget_usd",
                    type="result",
                    usage=FakeUsageTotals(
                        input_tokens=100,
                        output_tokens=40,
                        cost_status="actual",
                        cost_usd=0.06,
                    ),
                ),
                SimpleNamespace(
                    num_turns=0,
                    result="no provider call",
                    subtype="success",
                    type="result",
                    usage=FakeUsageTotals(
                        input_tokens=100,
                        output_tokens=40,
                        cost_status="actual",
                        cost_usd=0.06,
                    ),
                ),
            ],
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "budget-clear-session", "model": "demo-model"},
            }
        )

        first = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "budget-clear-session", "text": "first"},
            }
        )
        second = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prompt.submit",
                "params": {"session_id": "budget-clear-session", "text": "second"},
            }
        )

        self.assertTrue(first["result"]["usage"]["budget_exceeded"])
        self.assertEqual(first["result"]["usage"]["calls"], 1)
        self.assertFalse(second["result"]["usage"]["budget_exceeded"])
        self.assertEqual(second["result"]["usage"]["calls"], 1)
        self.assertEqual(second["result"]["usage"]["last_result_subtype"], "success")

        usage_rpc = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.usage",
                "params": {"session_id": "budget-clear-session"},
            }
        )
        self.assertFalse(usage_rpc["result"]["budget_exceeded"])
        self.assertEqual(usage_rpc["result"]["calls"], 1)

        usage_events = [
            frame for frame in frames if frame["params"]["type"] == "usage.update"
        ]
        self.assertEqual(len(usage_events), 2)
        self.assertTrue(usage_events[0]["params"]["payload"]["budget_exceeded"])
        self.assertFalse(usage_events[1]["params"]["payload"]["budget_exceeded"])

    def test_kernel_budget_event_updates_context_meter_usage(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="context-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            kernel_events=[
                FakeKernelEvent(
                    type="model.request.started",
                    session_id="context-session",
                    data={
                        "budget": {
                            "context_window": 128_000,
                            "input_token_count": 64_000,
                        }
                    },
                )
            ],
            result_usage=FakeUsageTotals(input_tokens=10, output_tokens=5),
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "context-session", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "context-session", "text": "hello"},
            }
        )

        usage = response["result"]["usage"]
        self.assertEqual(usage["context_used"], 64_000)
        self.assertEqual(usage["context_max"], 128_000)
        self.assertEqual(usage["context_percent"], 50)
        usage_events = [
            frame for frame in frames if frame.get("method") == "event" and frame["params"]["type"] == "usage.update"
        ]
        self.assertGreaterEqual(len(usage_events), 2)
        self.assertEqual(usage_events[0]["params"]["payload"]["context_percent"], 50)
        self.assertEqual(usage_events[-1]["params"]["payload"]["context_used"], 64_000)

        usage_rpc = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.usage",
                "params": {"session_id": "context-session"},
            }
        )
        self.assertEqual(usage_rpc["result"]["context_max"], 128_000)

    def test_kernel_budget_event_ignores_content_opt_in_payload(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="unsafe-context-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            kernel_events=[
                FakeKernelEvent(
                    type="model.request.started",
                    session_id="unsafe-context-session",
                    content_policy="content_opt_in",
                    data={
                        "budget": {
                            "context_window": 128_000,
                            "input_token_count": 64_000,
                        }
                    },
                )
            ],
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "unsafe-context-session", "model": "demo-model"},
            }
        )

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "unsafe-context-session", "text": "hello"},
            }
        )

        self.assertFalse(
            [
                frame
                for frame in frames
                if frame.get("method") == "event" and frame["params"]["type"] == "usage.update"
            ]
        )

    def test_session_compress_applies_raygent_compaction_result(self) -> None:
        async def compact(messages: list[object], state: object, config: object, ctx: object) -> object:
            self.assertEqual(len(messages), 3)
            self.assertEqual(len(getattr(state, "messages")), 3)
            self.assertEqual(getattr(config, "model"), "demo-model")
            self.assertIsInstance(getattr(ctx, "abort_event"), FakeAbortEvent)
            return SimpleNamespace(
                boundary=SimpleNamespace(
                    kind="autocompact",
                    message_index=2,
                    summary="older context summarized",
                ),
                compaction_usage=FakeUsageTotals(
                    input_tokens=5,
                    output_tokens=3,
                    cost_status="actual",
                    cost_source="provider_usage",
                    cost_usd=0.01,
                ),
                hook_results=[],
                messages_to_keep=[{"role": "assistant", "content": "recent answer"}],
                post_compact_token_count=20,
                pre_compact_token_count=100,
                summary_messages=[{"role": "user", "content": "summary of earlier context"}],
                true_post_compact_token_count=18,
                user_display_message="session transcript compressed",
            )

        engine = FakeManualCompactEngine(
            [
                {"role": "user", "content": "old question"},
                {"role": "assistant", "content": "old answer"},
                {"role": "user", "content": "recent question"},
            ],
            usage=FakeUsageTotals(input_tokens=100, output_tokens=40, cost_usd=0.2),
        )
        session = FakeRaygentSession(
            session_id="compress-session",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            ctx=SimpleNamespace(abort_event=FakeAbortEvent()),
            deps=SimpleNamespace(reactive_compact=compact),
            engine=engine,
        )
        server = GatewayServer(
            event_sink=lambda _frame: None,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "compress-session", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.compress",
                "params": {"session_id": "compress-session", "focus_topic": "planning"},
            }
        )

        result = response["result"]
        self.assertEqual(result["before_messages"], 3)
        self.assertEqual(result["after_messages"], 2)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(result["before_tokens"], 100)
        self.assertEqual(result["after_tokens"], 18)
        self.assertFalse(result["summary"]["noop"])
        self.assertIn("focus topic", result["summary"]["note"])
        self.assertEqual(result["usage"]["compressions"], 1)
        self.assertEqual(result["usage"]["input"], 105)
        self.assertEqual(result["usage"]["output"], 43)
        self.assertEqual(result["usage"]["calls"], 1)
        self.assertEqual(
            engine._messages,
            [
                {"role": "user", "content": "summary of earlier context"},
                {"role": "assistant", "content": "recent answer"},
            ],
        )
        self.assertEqual(
            result["messages"],
            [
                {"role": "user", "text": "summary of earlier context"},
                {
                    "assistant_ordinal": 1,
                    "role": "assistant",
                    "text": "recent answer",
                },
            ],
        )
        self.assertEqual(len(engine._compact_boundaries), 1)
        self.assertEqual(len(engine.recorded_boundaries), 1)
        self.assertEqual(engine.recorded_messages, engine._messages)
        self.assertTrue(engine.flushed)

        activated = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.activate",
                "params": {"session_id": "compress-session"},
            }
        )
        self.assertEqual(activated["result"]["messages"], result["messages"])
        self.assertEqual(activated["result"]["info"]["usage"]["compressions"], 1)

    def test_session_compress_returns_honest_noop_when_unavailable(self) -> None:
        session = FakeRaygentSession(
            session_id="compress-noop",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            event_sink=lambda _frame: None,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "compress-noop", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.compress",
                "params": {"session_id": "compress-noop"},
            }
        )

        self.assertTrue(response["result"]["summary"]["noop"])
        self.assertIn("not available", response["result"]["summary"]["headline"])

    def test_session_compress_busy_returns_typed_busy_error(self) -> None:
        manager = GatewaySessionManager(
            create_raygent=lambda **_kwargs: FakeRaygentSession(
                session_id="compress-busy",
                model="demo-model",
                cwd="/tmp/raygent-tui",
            )
        )
        record = manager.create_session({"session_id": "compress-busy", "model": "demo-model"})
        record.running = True
        server = GatewayServer(event_sink=lambda _frame: None, session_manager=manager)

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.compress",
                "params": {"session_id": "compress-busy"},
            }
        )

        self.assertEqual(response["error"]["code"], SESSION_BUSY_ERROR_CODE)
        self.assertEqual(response["error"]["data"]["kind"], "session_busy")

        record.running = False
        record.checkpoint_restore_running = True
        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.compress",
                "params": {"session_id": "compress-busy"},
            }
        )

        self.assertEqual(response["error"]["code"], SESSION_BUSY_ERROR_CODE)
        self.assertEqual(response["error"]["data"]["kind"], "session_busy")

    def test_session_save_exports_markdown_from_transcript_store_with_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FakeTranscriptStore(
                (
                    SimpleNamespace(
                        message={
                            "role": "user",
                            "content": "open /tmp/private-plan.md",
                        }
                    ),
                    SimpleNamespace(
                        message={
                            "role": "assistant",
                            "content": [
                                {"type": "text", "text": "visible answer"},
                                {"type": "tool_use", "input": {"token": "SECRET"}},
                            ],
                        }
                    ),
                    SimpleNamespace(
                        message={
                            "role": "user",
                            "content": "header Authorization: Bearer abcdefghijklmnop",
                        }
                    ),
                    SimpleNamespace(
                        message={
                            "role": "assistant",
                            "content": "keys sk-proj-1234567890abcdef ghp_1234567890abcdef",
                        }
                    ),
                    SimpleNamespace(
                        message={
                            "role": "tool",
                            "content": "SECRET_TOOL_PAYLOAD",
                            "name": "read_file",
                        }
                    ),
                )
            )
            session = FakeRaygentSession(
                session_id="export-session",
                model="demo-model",
                cwd=tmpdir,
                transcript_scope=object(),
                transcript_store=store,
            )
            server = GatewayServer(
                event_sink=lambda _frame: None,
                session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"session_id": "export-session", "model": "demo-model"},
                }
            )

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.save",
                    "params": {"session_id": "export-session", "format": "markdown"},
                }
            )

            result = response["result"]
            path = Path(result["file"])
            self.assertEqual(result["format"], "markdown")
            self.assertEqual(result["message_count"], 5)
            self.assertEqual(result["source"], "raygent_transcript")
            self.assertTrue(path.exists())
            self.assertEqual(path.parent, tui_export_dir(tmpdir))
            content = path.read_text(encoding="utf-8")
            self.assertIn("# Raygent Transcript Export", content)
            self.assertIn("open [path]", content)
            self.assertIn("visible answer", content)
            self.assertIn("header Authorization: [redacted]", content)
            self.assertIn("keys [redacted] [redacted]", content)
            self.assertIn("Tool result recorded: `read_file`", content)
            self.assertNotIn("/tmp/private-plan.md", content)
            self.assertNotIn("Bearer abcdefghijklmnop", content)
            self.assertNotIn("sk-proj-1234567890abcdef", content)
            self.assertNotIn("ghp_1234567890abcdef", content)
            self.assertNotIn("SECRET_TOOL_PAYLOAD", content)

    def test_session_last_assistant_returns_full_visible_text_from_transcript_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            long_text = "visible " * 700
            store = FakeTranscriptStore(
                (
                    SimpleNamespace(
                        message={
                            "role": "assistant",
                            "content": [
                                {"type": "thinking", "thinking": "internal trace"},
                                {"type": "text", "text": long_text},
                            ],
                        }
                    ),
                )
            )
            session = FakeRaygentSession(
                session_id="last-session",
                model="demo-model",
                cwd=tmpdir,
                transcript_scope=object(),
                transcript_store=store,
            )
            server = GatewayServer(
                event_sink=lambda _frame: None,
                session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"session_id": "last-session", "model": "demo-model"},
                }
            )

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.last_assistant",
                    "params": {"session_id": "last-session"},
                }
            )

            result = response["result"]
            self.assertTrue(result["available"])
            self.assertEqual(result["source"], "raygent_transcript")
            self.assertEqual(result["text"], long_text.strip())
            self.assertNotIn("internal trace", json.dumps(result))

    def test_session_last_assistant_preserves_benign_security_vocabulary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            visible = (
                "Discuss token budgets, password managers, credential rotation, and secret "
                "storage. API_KEY=actual-value, OPENAI_API_KEY=openai-value, "
                "AWS_SECRET_ACCESS_KEY=aws-value, and DATABASE_PASSWORD=db-value "
                "must be hidden.\nAuthorization: Basic dXNlcjpwYXNz\n"
                "Authorization: Token token-credential-value"
            )
            store = FakeTranscriptStore(
                (SimpleNamespace(message={"role": "assistant", "content": visible}),)
            )
            session = FakeRaygentSession(
                session_id="benign-security-words",
                model="demo-model",
                cwd=tmpdir,
                transcript_scope=object(),
                transcript_store=store,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "session_id": "benign-security-words",
                        "model": "demo-model",
                    },
                }
            )

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.last_assistant",
                    "params": {"session_id": "benign-security-words"},
                }
            )

            text = response["result"]["text"]
            self.assertIn("token budgets", text)
            self.assertIn("password managers", text)
            self.assertIn("credential rotation", text)
            self.assertIn("secret storage", text)
            self.assertIn("API_KEY=[redacted]", text)
            self.assertIn("OPENAI_API_KEY=[redacted]", text)
            self.assertIn("AWS_SECRET_ACCESS_KEY=[redacted]", text)
            self.assertIn("DATABASE_PASSWORD=[redacted]", text)
            self.assertEqual(text.count("Authorization: [redacted]"), 2)
            for secret_value in (
                "actual-value",
                "openai-value",
                "aws-value",
                "db-value",
                "dXNlcjpwYXNz",
                "token-credential-value",
            ):
                self.assertNotIn(secret_value, text)

    def test_session_copy_text_uses_transcript_redaction_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            long_text = "visible " * 700
            manager = GatewaySessionManager(
                create_raygent=lambda **kwargs: FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                )
            )
            server = GatewayServer(session_manager=manager)
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": tmpdir,
                        "model": "demo-model",
                        "session_id": "copy-redaction",
                    },
                }
            )

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.copy_text",
                    "params": {
                        "session_id": "copy-redaction",
                        "text": (
                            long_text
                            + "Token budgets are benign. "
                            "Authorization: Bearer abcdefghijklmnop\n"
                            "API_KEY=actual-value"
                        ),
                    },
                }
            )

        result = response["result"]
        self.assertTrue(result["available"])
        self.assertEqual(result["session_id"], "copy-redaction")
        self.assertTrue(result["text"].startswith(long_text))
        self.assertGreater(len(result["text"]), 3000)
        self.assertIn("Token budgets are benign.", result["text"])
        self.assertIn("Authorization: [redacted]", result["text"])
        self.assertIn("API_KEY=[redacted]", result["text"])
        self.assertNotIn("abcdefghijklmnop", result["text"])
        self.assertNotIn("actual-value", result["text"])

    def test_recovery_store_cohesion_rejects_mismatched_engine_dependencies(self) -> None:
        shared = {
            "observability": object(),
            "runtime_event_store": object(),
            "runtime_task_store": object(),
            "task_store": object(),
            "transcript_store": object(),
        }
        output_dir = Path(self._state_tmp.name) / "task-output"
        deps = SimpleNamespace(**shared, output_dir=str(output_dir))
        handles = SimpleNamespace(**shared, output_dir=output_dir)

        _assert_recovery_store_cohesion(deps, handles)
        for field_name in shared:
            with self.subTest(field_name=field_name):
                mismatched = SimpleNamespace(**vars(deps))
                setattr(mismatched, field_name, object())
                with self.assertRaisesRegex(RuntimeError, field_name):
                    _assert_recovery_store_cohesion(mismatched, handles)

        mismatched_output = SimpleNamespace(
            **shared,
            output_dir=str(Path(self._state_tmp.name) / "other-output"),
        )
        with self.assertRaisesRegex(RuntimeError, "output_dir"):
            _assert_recovery_store_cohesion(mismatched_output, handles)

    def test_prompt_forwards_strict_typed_display_events(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeDisplayRaygentSession(
            session_id="session-stream",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            assistant_text="canonical answer",
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0", "id": 1, "method": "session.create",
                "params": {"session_id": "session-stream", "model": "demo-model"},
            }
        )
        server.dispatch(
            {
                "jsonrpc": "2.0", "id": 2, "method": "prompt.submit",
                "params": {"session_id": "session-stream", "text": "hi"},
            }
        )
        deadline = time.monotonic() + 2
        while (
            sum(frame["params"]["type"] == "display.event" for frame in frames) < 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)

        types = [frame["params"]["type"] for frame in frames]
        self.assertEqual(types[0], "session.info")
        info = frames[0]["params"]["payload"]
        self.assertEqual(info["display"]["transport"], "typed_v1")
        self.assertTrue(info["display"]["capabilities"]["tool_previews"]["enabled"])
        display_frames = [
            frame for frame in frames if frame["params"]["type"] == "display.event"
        ]
        self.assertEqual(
            [frame["params"]["payload"]["type"] for frame in display_frames],
            ["tool.queued", "tool.settled"],
        )
        self.assertEqual(display_frames[0]["params"]["payload"]["sequence"], 1)
        self.assertEqual(display_frames[1]["params"]["payload"]["sequence"], 2)
        self.assertNotIn("raw_tool_input", str(display_frames))
        self.assertLess(types.index("display.event"), types.index("message.start"))
        self.assertLess(
            max(index for index, event_type in enumerate(types) if event_type == "display.event"),
            types.index("message.complete"),
        )
        activation = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.activate",
                "params": {"session_id": session.session_id},
            }
        )
        self.assertEqual(
            activation["result"]["display_replay"],
            {"available": False, "reason": "disabled"},
        )
        self.assertEqual(session.subscribe_count, 1)
        server.close()
        self.assertTrue(session._display_session.is_closed)

    def test_display_consumer_survives_prompt_for_late_child_events(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeDisplayRaygentSession(
            session_id="session-late-child",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            late_child=True,
        )
        session.late_child_release.clear()
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": session.session_id, "model": "demo-model"},
            }
        )
        prompt_finished = threading.Event()
        prompt_result: dict[str, Any] = {}

        def submit_prompt() -> None:
            try:
                prompt_result["response"] = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "prompt.submit",
                        "params": {"session_id": session.session_id, "text": "hi"},
                    }
                )
            except BaseException as exc:
                prompt_result["error"] = exc
            finally:
                prompt_finished.set()

        prompt_thread = threading.Thread(target=submit_prompt)
        prompt_thread.start()
        try:
            self.assertTrue(session.late_child_started.wait(timeout=1))
            self.assertTrue(
                prompt_finished.wait(timeout=1),
                "prompt completion waited for late child settlement",
            )
            self.assertFalse(
                any(
                    frame["params"]["type"] == "display.event"
                    and frame["params"]["payload"]["type"].startswith("child.")
                    for frame in frames
                )
            )
        finally:
            session.late_child_release.set()
            prompt_thread.join(timeout=2)

        self.assertFalse(prompt_thread.is_alive())
        if "error" in prompt_result:
            raise prompt_result["error"]
        response = prompt_result["response"]
        self.assertTrue(response["result"]["ok"])
        deadline = time.monotonic() + 2
        while not any(
            frame["params"]["type"] == "display.event"
            and frame["params"]["payload"]["type"] == "child.settled"
            for frame in frames
        ) and time.monotonic() < deadline:
            time.sleep(0.01)

        child_types = [
            frame["params"]["payload"]["type"]
            for frame in frames
            if frame["params"]["type"] == "display.event"
            and frame["params"]["payload"]["type"].startswith("child.")
        ]
        self.assertEqual(child_types, ["child.started", "child.settled"])
        server.close()

    def test_activation_returns_bounded_typed_display_replay(self) -> None:
        scope = DisplayScope(
            root_session_id="session-replay",
            runtime_session_id="runtime-replay",
            turn_id="turn-1",
        )
        event = create_display_event(
            DisplayToolSettledPayload(
                tool_use_id="tool-replay",
                tool_name="Read",
                status="completed",
            ),
            event_id="event-replay",
            sequence=1,
            occurred_at=1.0,
            scope=scope,
        )
        anchor = DisplayTranscriptAnchor(
            anchor_id="anchor-replay",
            scope=scope,
            entry_id="entry-replay",
            role="assistant",
            after_sequence=1,
            occurred_at=2.0,
        )
        session = FakeReplayDisplayRaygentSession(
            session_id="session-replay",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            replay=DisplayReplay(
                root_session_id="session-replay",
                chronology=(event, anchor),
                complete=True,
                warnings=(),
                high_watermark=1,
                record_count=2,
            ),
        )
        server = GatewayServer(
            event_sink=lambda _frame: None,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": session.session_id, "model": "demo-model"},
            }
        )
        activation = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.activate",
                "params": {"session_id": session.session_id},
            }
        )

        replay = activation["result"]["display_replay"]
        self.assertTrue(replay["available"])
        self.assertEqual(replay["chronology"][0]["event"]["type"], "tool.settled")
        self.assertEqual(replay["chronology"][1]["anchor"]["entry_id"], "entry-replay")
        self.assertEqual(getattr(session.replay_options, "max_records", None), 5_000)
        self.assertEqual(getattr(session.replay_options, "max_bytes", None), 4 * 1024 * 1024)
        self.assertEqual(getattr(session.replay_options, "max_warnings", None), 32)
        server.close()

    def test_display_sink_failure_does_not_fail_prompt(self) -> None:
        frames: list[dict[str, Any]] = []

        def sink(frame: dict[str, Any]) -> None:
            frames.append(frame)
            if frame["params"]["type"] == "display.event":
                raise RuntimeError("sink failure with private detail")

        session = FakeDisplayRaygentSession(
            session_id="session-display-failure",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            event_sink=sink,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": session.session_id, "model": "demo-model"},
            }
        )
        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": session.session_id, "text": "hi"},
            }
        )
        self.assertTrue(response["result"]["ok"])
        diagnostic = _wait_for_event(frames, "display.diagnostic")
        self.assertEqual(
            diagnostic["params"]["payload"],
            {"code": "consumer_callback_failed"},
        )
        self.assertNotIn("private detail", str(diagnostic))
        server.close()

    def test_two_prompts_share_one_session_and_update_active_list(self) -> None:
        session = FakeRaygentSession(
            session_id="session-two-turns",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-two-turns", "model": "demo-model"},
            }
        )

        first = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-two-turns", "text": "first"},
            }
        )
        second = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prompt.submit",
                "params": {"session_id": "session-two-turns", "text": "second"},
            }
        )
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.active_list",
                "params": {"current_session_id": "session-two-turns"},
            }
        )

        self.assertEqual(first["result"]["ok"], True)
        self.assertEqual(second["result"]["ok"], True)
        self.assertEqual(session.prompts, ["first", "second"])
        self.assertEqual(len(set(session.loop_ids)), 1)
        [item] = active_list["result"]["sessions"]
        self.assertEqual(item["id"], "session-two-turns")
        self.assertEqual(item["message_count"], 4)
        self.assertTrue(item["current"])
        server.close()

    def test_session_prompt_and_abort_aliases_are_supported(self) -> None:
        session = FakeRaygentSession(
            session_id="session-3",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-3", "model": "demo-model"},
            }
        )

        prompt_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.prompt",
                "params": {"session_id": "session-3", "prompt": "hello alias"},
            }
        )
        abort_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.abort",
                "params": {"session_id": "session-3"},
            }
        )

        self.assertEqual(prompt_response["result"]["ok"], True)
        self.assertEqual(session.prompts, ["hello alias"])
        self.assertEqual(abort_response["result"], {"ok": True, "session_id": "session-3"})
        self.assertTrue(session.aborted)

    def test_async_prompt_dispatch_allows_mid_turn_interrupt(self) -> None:
        frames: list[dict[str, Any]] = []
        session = AbortAwareSlowSession(
            session_id="session-interrupt",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            event_sink=frames.append,
            response_sink=frames.append,
            async_long_handlers=True,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        self.addCleanup(server.close)

        create_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-interrupt", "model": "demo-model"},
            }
        )
        prompt_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.prompt",
                "params": {"session_id": "session-interrupt", "prompt": "please wait"},
            }
        )

        self.assertEqual(create_response["result"]["session_id"], "session-interrupt")
        self.assertIsNone(prompt_response)
        self.assertTrue(session.prompt_started.wait(2), "prompt did not start")

        active_while_running = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.active_list",
                "params": {"current_session_id": "session-interrupt"},
            }
        )
        interrupt_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.interrupt",
                "params": {"session_id": "session-interrupt"},
            }
        )

        self.assertEqual(
            active_while_running["result"]["sessions"][0]["status"],
            "working",
        )
        self.assertEqual(
            interrupt_response["result"],
            {"ok": True, "session_id": "session-interrupt"},
        )
        self.assertTrue(session.aborted)
        self.assertTrue(session.prompt_finished.wait(2), "prompt did not observe abort")

        completed_response = _wait_for_response(frames, 2)
        self.assertEqual(completed_response["result"]["subtype"], "error_aborted")
        self.assertEqual(completed_response["result"]["result"], "interrupted")

    def test_async_prompt_dispatch_rejects_same_session_concurrent_prompt(self) -> None:
        frames: list[dict[str, Any]] = []
        session = AbortAwareSlowSession(
            session_id="session-concurrent",
            model="demo-model",
            cwd="/tmp/raygent-tui",
        )
        server = GatewayServer(
            event_sink=frames.append,
            response_sink=frames.append,
            async_long_handlers=True,
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        self.addCleanup(server.close)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-concurrent", "model": "demo-model"},
            }
        )

        first = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.prompt",
                "params": {"session_id": "session-concurrent", "prompt": "first"},
            }
        )
        self.assertIsNone(first)
        self.assertTrue(session.prompt_started.wait(2), "prompt did not start")
        second = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.prompt",
                "params": {"session_id": "session-concurrent", "prompt": "second"},
            }
        )
        self.assertIsNone(second)

        second_response = _wait_for_response(frames, 3)
        self.assertEqual(second_response["error"]["code"], SESSION_BUSY_ERROR_CODE)
        self.assertEqual(second_response["error"]["data"]["kind"], "session_busy")
        self.assertEqual(second_response["error"]["data"]["retryable"], True)
        self.assertIn("active turn", second_response["error"]["message"])
        status_payloads = [
            frame["params"]["payload"]
            for frame in frames
            if frame.get("method") == "event" and frame.get("params", {}).get("type") == "status.update"
        ]
        self.assertNotIn({"kind": "idle", "text": "ready"}, status_payloads)

        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.abort",
                "params": {"session_id": "session-concurrent"},
            }
        )
        self.assertTrue(session.prompt_finished.wait(2), "prompt did not finish")
        _wait_for_response(frames, 2)

    def test_default_permission_bridge_emits_approval_requests(self) -> None:
        frames: list[dict[str, Any]] = []
        server = GatewayServer(event_sink=frames.append)
        self.addCleanup(server.close)

        async def run() -> None:
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(suggestions=_write_rule_suggestions()),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
            ask_task = asyncio.create_task(server._permission_bridge.ask(request))
            try:
                while not frames:
                    await asyncio.sleep(0.01)
                approval = frames[0]
                payload = approval["params"]["payload"]
                self.assertEqual(approval["params"]["type"], "approval.request")
                self.assertEqual(approval["params"]["session_id"], "session-permission")
                self.assertEqual(payload["request_id"], "tool-use-1")
                server._permission_bridge.respond(
                    {
                        "request_id": "tool-use-1",
                        "choice": "deny",
                        "session_id": "session-permission",
                    }
                )
                await ask_task
            finally:
                if not ask_task.done():
                    ask_task.cancel()

        asyncio.run(run())

    def test_permission_bridge_round_trips_approval_response(self) -> None:
        frames: list[dict[str, Any]] = []
        captured: dict[str, object] = {}

        bridge = GatewayPermissionBridge(
            lambda event_type, payload, session_id: frames.append(
                event_frame(event_type, payload, session_id=session_id)
            )
        )

        def fake_create_raygent(**kwargs: Any) -> PermissionAskingSession:
            captured.update(kwargs)
            session = PermissionAskingSession(
                permission_handler=kwargs["permission_handler"],
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
            captured["session"] = session
            return session

        server = GatewayServer(
            event_sink=frames.append,
            response_sink=frames.append,
            async_long_handlers=True,
            permission_bridge=bridge,
            session_manager=GatewaySessionManager(
                create_raygent=fake_create_raygent,
                permission_handler=bridge,
            ),
        )
        self.addCleanup(server.close)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {
                    "model": "demo-model",
                    "runtime_profile": {"tools": "project"},
                    "session_id": "session-permission",
                },
            }
        )
        prompt_response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-permission", "text": "needs write"},
            }
        )

        self.assertIsNone(prompt_response)
        approval = _wait_for_event(frames, "approval.request")
        payload = approval["params"]["payload"]
        self.assertIs(captured["permission_handler"], bridge)
        self.assertEqual(approval["params"]["session_id"], "session-permission")
        self.assertEqual(payload["request_id"], "tool-use-1")
        self.assertEqual(payload["approval_revision"], 1)
        self.assertEqual(payload["command"], "Write README.md")
        self.assertEqual(payload["description"], "Write README.md")
        self.assertTrue(payload["allow_permanent"])
        self.assertTrue(payload["allow_session"])
        self.assertEqual(
            [choice["id"] for choice in payload["choices"]],
            [
                "once",
                "session",
                "always",
                "deny",
                "deny_always",
                "deny_with_feedback",
            ],
        )

        activated = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "session.activate",
                "params": {"session_id": "session-permission"},
            }
        )
        self.assertEqual(activated["result"]["status"], "waiting")
        self.assertEqual(activated["result"]["approval_revision"], 1)
        self.assertEqual(activated["result"]["pending_approvals"], [payload])
        self.assertEqual(bridge.pending_requests("another-session"), ())
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 22,
                "method": "session.active_list",
                "params": {},
            }
        )
        [active] = active_list["result"]["sessions"]
        self.assertEqual(active["status"], "waiting")
        self.assertEqual(active["pending_approval_count"], 1)

        decision = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "approval.respond",
                "params": {
                    "choice": "session",
                    "request_id": "tool-use-1",
                    "session_id": "session-permission",
                },
            }
        )
        completed = _wait_for_response(frames, 2)
        retired = _wait_for_event(frames, "approval.retired")

        self.assertEqual(decision["result"]["decision"], "allow")
        self.assertEqual(decision["result"]["approval_revision"], 2)
        self.assertEqual(decision["result"]["reply_kind"], "allow_session")
        self.assertEqual(decision["result"]["scope"], "session")
        self.assertEqual(retired["params"]["session_id"], "session-permission")
        self.assertEqual(retired["params"]["payload"], {
            "approval_revision": 2,
            "request_id": "tool-use-1",
        })
        self.assertEqual(completed["result"]["result"], "permission resolved")
        received = captured["session"].decisions[0]
        reply = getattr(received, "permission_reply", None)
        self.assertEqual(getattr(reply, "kind", None), "allow_session")
        self.assertEqual(getattr(reply, "rules", ())[0].tool_name, "Write")
        self.assertEqual(getattr(reply, "rules", ())[0].rule_content, "README.md")

        activated_after = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 23,
                "method": "session.activate",
                "params": {"session_id": "session-permission"},
            }
        )
        self.assertEqual(activated_after["result"]["pending_approvals"], [])
        self.assertGreater(activated_after["result"]["approval_revision"], 1)

    def test_permission_bridge_requires_suggested_rules_for_durable_choices(self) -> None:
        frames: list[dict[str, Any]] = []

        async def run() -> None:
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
            task = asyncio.create_task(bridge.ask(request))
            try:
                while not frames:
                    await asyncio.sleep(0.01)
                payload = frames[0]["params"]["payload"]

                self.assertFalse(payload["allow_permanent"])
                self.assertFalse(payload["allow_session"])
                self.assertEqual(
                    [choice["id"] for choice in payload["choices"]],
                    ["once", "deny", "deny_with_feedback"],
                )
                with self.assertRaisesRegex(ValueError, "not available"):
                    bridge.respond(
                        {
                            "choice": "session",
                            "request_id": "tool-use-1",
                            "session_id": "session-permission",
                        }
                    )
                self.assertEqual(bridge.pending_count, 1)

                bridge.respond(
                    {
                        "choice": "once",
                        "request_id": "tool-use-1",
                        "session_id": "session-permission",
                    }
                )
                decision = await task
            finally:
                bridge.close()

            reply = getattr(decision, "permission_reply", None)
            self.assertEqual(getattr(reply, "kind", None), "allow_once")
            self.assertEqual(getattr(reply, "rules", ()), ())

        asyncio.run(run())

    def test_approval_respond_reports_missing_pending_request(self) -> None:
        server = GatewayServer()

        result = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "approval.respond",
                "params": {"choice": "deny", "request_id": "missing"},
            }
        )

        self.assertEqual(result["error"]["code"], -32004)
        self.assertIn("no pending approval request", result["error"]["message"])

    def test_approval_invalid_response_keeps_pending_request(self) -> None:
        frames: list[dict[str, Any]] = []

        async def run() -> None:
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
            task = asyncio.create_task(bridge.ask(request))
            try:
                while not frames:
                    await asyncio.sleep(0.01)

                with self.assertRaisesRegex(ValueError, "requires feedback"):
                    bridge.respond(
                        {
                            "choice": "deny_with_feedback",
                            "request_id": "tool-use-1",
                            "session_id": "session-permission",
                        }
                    )

                self.assertEqual(bridge.pending_count, 1)
                bridge.respond(
                    {
                        "choice": "deny_with_feedback",
                        "feedback": "Please narrow the target file.",
                        "request_id": "tool-use-1",
                        "session_id": "session-permission",
                    }
                )
                decision = await task
            finally:
                bridge.close()

            reply = getattr(decision, "permission_reply", None)
            self.assertEqual(getattr(reply, "kind", None), "deny_with_feedback")
            self.assertEqual(getattr(reply, "feedback", None), "Please narrow the target file.")

        asyncio.run(run())

    def test_permission_rule_rpc_reads_kernel_policy_store(self) -> None:
        from raygent_harness.services.permission_records import PermissionPolicyRecord

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bridge = GatewayPermissionBridge()
            captured: dict[str, Any] = {}

            def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
                session = FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                )
                session.deps = SimpleNamespace(
                    permission_policy_store=None,
                    permission_request_store=None,
                )
                captured["session"] = session
                return session

            server = GatewayServer(
                permission_bridge=bridge,
                session_manager=GatewaySessionManager(
                    create_raygent=fake_create_raygent,
                    permission_handler=bridge,
                ),
            )
            self.addCleanup(server.close)
            create = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "model": "demo-model",
                        "runtime_profile": {"tools": "project"},
                        "session_id": "session-permission-rules",
                    },
                }
            )

            self.assertEqual(create["result"]["session_id"], "session-permission-rules")
            session = captured["session"]
            policy_store = session.deps.permission_policy_store
            self.assertIsNotNone(policy_store)
            self.assertIsNotNone(session.deps.permission_request_store)
            self.assertEqual(Path(policy_store.base_dir), permission_record_dir(root))
            asyncio.run(
                policy_store.save_rule(
                    PermissionPolicyRecord(
                        session_id="session-permission-rules",
                        scope="session",
                        behavior="allow",
                        rule="Write(README.md)",
                    )
                )
            )

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "permission.rules",
                    "params": {"session_id": "session-permission-rules"},
                }
            )

        result = response["result"]
        self.assertTrue(result["enabled"])
        self.assertFalse(result["revoke_supported"])
        self.assertEqual(result["rules"][0]["behavior"], "allow")
        self.assertEqual(result["rules"][0]["rule"], "Write(README.md)")

    def test_permission_rule_revoke_reports_kernel_limitation(self) -> None:
        server = GatewayServer()
        self.addCleanup(server.close)
        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "permission.rule.revoke",
                "params": {"policy_id": "permpol_1"},
            }
        )

        self.assertFalse(response["result"]["ok"])
        self.assertFalse(response["result"]["supported"])
        self.assertIn("does not expose revoke", response["result"]["message"])

    def test_permission_bridge_keeps_duplicate_request_ids_unique(self) -> None:
        frames: list[dict[str, Any]] = []

        async def run() -> None:
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
            first = asyncio.create_task(bridge.ask(request))
            second = asyncio.create_task(bridge.ask(request))

            deadline = time.monotonic() + 2
            while len(frames) < 2 and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            self.assertEqual(len(frames), 2)
            request_ids = [
                frame["params"]["payload"]["request_id"]
                for frame in frames
                if frame.get("method") == "event"
            ]
            self.assertEqual(request_ids[0], "tool-use-1")
            self.assertNotEqual(request_ids[1], "tool-use-1")

            bridge.respond(
                {
                    "choice": "deny",
                    "request_id": request_ids[0],
                    "session_id": "session-permission",
                }
            )
            bridge.respond(
                {
                    "choice": "deny",
                    "request_id": request_ids[1],
                    "session_id": "session-permission",
                }
            )
            decisions = await asyncio.gather(first, second)
            self.assertEqual([getattr(decision, "behavior", None) for decision in decisions], ["deny", "deny"])

        asyncio.run(run())

    def test_permission_bridge_close_advances_revision_per_removed_request(self) -> None:
        async def run() -> None:
            frames: list[dict[str, Any]] = []
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(),
                description="Write README.md",
                tool_use_id="tool-use-1",
            )
            first = asyncio.create_task(bridge.ask(request))
            second = asyncio.create_task(bridge.ask(request))
            while bridge.pending_count < 2:
                await asyncio.sleep(0)

            before_revision, pending = bridge.pending_snapshot("session-permission")
            self.assertEqual(len(pending), 2)
            bridge.close()
            after_revision, after_pending = bridge.pending_snapshot("session-permission")
            self.assertEqual(after_revision, before_revision + 2)
            self.assertEqual(after_pending, ())
            retired = [
                frame["params"]
                for frame in frames
                if frame.get("params", {}).get("type") == "approval.retired"
            ]
            self.assertEqual(len(retired), 2)
            self.assertEqual(
                [item["payload"]["approval_revision"] for item in retired],
                [before_revision + 1, before_revision + 2],
            )
            await asyncio.gather(first, second, return_exceptions=True)

        asyncio.run(run())

    def test_permission_bridge_cancellation_emits_request_retirement(self) -> None:
        async def run() -> None:
            frames: list[dict[str, Any]] = []
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = FakePermissionRequest(
                tool=FakePermissionTool(),
                input=FakePermissionInput(),
                tool_use_context=FakeToolUseContext(session_id="session-permission"),
                permission_context=FakePermissionContext(),
                decision=FakePermissionAskDecision(),
                description="Write README.md",
                tool_use_id="tool-use-cancelled",
            )
            task = asyncio.create_task(bridge.ask(request))
            while bridge.pending_count < 1:
                await asyncio.sleep(0)

            before_revision, pending = bridge.pending_snapshot("session-permission")
            self.assertEqual(len(pending), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

            after_revision, after_pending = bridge.pending_snapshot("session-permission")
            self.assertEqual(after_revision, before_revision + 1)
            self.assertEqual(after_pending, ())
            retired = [
                frame["params"]
                for frame in frames
                if frame.get("params", {}).get("type") == "approval.retired"
            ]
            self.assertEqual(
                retired,
                [
                    {
                        "payload": {
                            "approval_revision": after_revision,
                            "request_id": "tool-use-cancelled",
                        },
                        "session_id": "session-permission",
                        "type": "approval.retired",
                    }
                ],
            )

        asyncio.run(run())

    def test_core_chat_config_catalog_drop_and_resize_rpcs_are_safe_defaults(self) -> None:
        server = GatewayServer()

        full_config = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "config.get",
                "params": {"key": "full"},
            }
        )
        catalog = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "commands.catalog",
                "params": {},
            }
        )
        dropped = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "input.detect_drop",
                "params": {"text": "/tmp/example"},
            }
        )
        resized = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "terminal.resize",
                "params": {"cols": 100},
            }
        )
        clipboard = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "clipboard.paste",
                "params": {},
            }
        )
        mtime = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "config.get",
                "params": {"key": "mtime"},
            }
        )
        indicator = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "config.get",
                "params": {"key": "indicator"},
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp),
                ):
                    with patch(
                        "tui_gateway.session.importlib.util.find_spec",
                        return_value=object(),
                    ):
                        setup = server.dispatch(
                            {
                                "jsonrpc": "2.0",
                                "id": 7,
                                "method": "setup.status",
                                "params": {},
                            }
                        )

        display = full_config["result"]["config"]["display"]
        self.assertFalse(display["tui_auto_resume_recent"])
        self.assertFalse(display["tui_agents_nudge"])
        self.assertTrue(display["streaming"])
        self.assertEqual(catalog["result"]["pairs"], [])
        self.assertEqual(catalog["result"]["categories"], [])
        self.assertEqual(dropped["result"], {"matched": False})
        self.assertEqual(resized["result"], {"ok": True})
        self.assertFalse(clipboard["result"]["attached"])
        self.assertIn("not supported", clipboard["result"]["message"])
        self.assertEqual(mtime["result"], {"mtime": 0})
        self.assertEqual(indicator["result"], {"display": "dots", "value": "dots"})
        self.assertTrue(setup["result"]["provider_configured"])
        self.assertEqual(setup["result"]["provider_mode"], "fake")
        self.assertFalse(setup["result"]["real_provider_configured"])
        self.assertEqual(setup["result"]["ready_provider_profiles"], [])
        readiness = {
            provider["slug"]: provider
            for provider in setup["result"]["provider_readiness"]
        }
        self.assertEqual(readiness["deepseek"]["credential_status"], "missing")
        self.assertEqual(readiness["deepseek"]["dependency_status"], "available")
        self.assertFalse(readiness["deepseek"]["ready"])

    def test_commands_catalog_lists_enabled_workspace_skills(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "review-notes",
                "description: Turn notes into review findings.",
                "Use the notes.",
            )
            catalog = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "commands.catalog",
                    "params": {"cwd": str(root)},
                }
            )

        result = catalog["result"]
        self.assertEqual(result["skill_count"], 1)
        self.assertEqual(result["pairs"], [["/review-notes", "Turn notes into review findings."]])
        self.assertEqual(result["canon"], {"/review-notes": "/review-notes"})
        self.assertEqual(result["categories"][0]["name"], "Workspace Skills")

    def test_complete_slash_lists_workspace_skill_commands_with_bounds(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "review-notes",
                "description: Turn notes into review findings.",
                "Use the notes.",
            )
            _write_workspace_skill(
                root,
                "deploy-secret",
                "description: deploy\nsecret: sk-123456789",
                "Deploy.",
            )

            prefix = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "complete.slash",
                    "params": {"cwd": str(root), "word": "rev"},
                }
            )
            empty = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "complete.slash",
                    "params": {"cwd": str(root), "word": ""},
                }
            )
            arg = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "complete.slash",
                    "params": {"cwd": str(root), "word": "review notes"},
                }
            )

        expected = [
            {
                "display": "/review-notes",
                "meta": "Turn notes into review findings.",
                "text": "review-notes",
            }
        ]
        self.assertEqual(prefix["result"], {"items": expected})
        self.assertEqual(empty["result"], {"items": expected})
        self.assertEqual(arg["result"], {"items": []})

    def test_command_dispatch_renders_workspace_skill_without_absolute_path(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "brief",
                "description: Brief a topic.",
                "Topic: $ARGUMENTS\nSession: ${CLAUDE_SESSION_ID}\nDir: ${CLAUDE_SKILL_DIR}",
            )
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "command.dispatch",
                    "params": {
                        "arg": "runtime catalogs",
                        "cwd": str(root),
                        "name": "brief",
                        "session_id": "sid-123",
                    },
                }
            )

        result = response["result"]
        self.assertEqual(result["type"], "skill")
        self.assertEqual(result["name"], "brief")
        self.assertIn("Topic: runtime catalogs", result["message"])
        self.assertIn("Session: sid-123", result["message"])
        self.assertIn("Base directory for this skill: .raygent/skills/brief", result["message"])
        self.assertIn("Dir: .raygent/skills/brief", result["message"])
        self.assertNotIn(str(root), result["message"])

    def test_disabled_workspace_skills_are_not_cataloged_or_dispatched(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_workspace_profile(
                root,
                """
                [skills]
                enabled = true
                directories = [".raygent/skills"]
                """,
            )
            _write_workspace_skill(
                root,
                "deploy",
                "description: deploy\nsecret: sk-123456789",
                "Deploy.",
            )
            catalog = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "commands.catalog",
                    "params": {"cwd": str(root)},
                }
            )
            dispatch = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "command.dispatch",
                    "params": {"cwd": str(root), "name": "deploy"},
                }
            )

        self.assertEqual(catalog["result"]["skill_count"], 0)
        self.assertEqual(catalog["result"]["pairs"], [])
        self.assertEqual(dispatch["error"]["code"], -32004)
        self.assertIn("not found or disabled", dispatch["error"]["message"])

    def test_complete_path_lists_matching_directory_entries_with_bounds(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "alpha.txt").write_text("a", encoding="utf-8")
            (root / "apple").mkdir()
            (root / "beta.txt").write_text("b", encoding="utf-8")
            (root / ".hidden").write_text("h", encoding="utf-8")

            result = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "complete.path",
                    "params": {"cwd": tmp, "word": "./a"},
                }
            )

        self.assertEqual(
            result["result"],
            {
                "items": [
                    {"display": "alpha.txt", "meta": "", "text": "./alpha.txt"},
                    {"display": "apple/", "meta": "dir", "text": "./apple/"},
                ]
            },
        )

    def test_model_options_returns_safe_static_provider_metadata(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp),
                ):
                    with patch(
                        "tui_gateway.session.importlib.util.find_spec",
                        return_value=object(),
                    ):
                        result = server.dispatch(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "model.options",
                                "params": {},
                            }
                        )

        providers = {provider["slug"]: provider for provider in result["result"]["providers"]}
        self.assertEqual(set(providers), {"custom", "deepseek", "openai", "anthropic"})
        self.assertEqual(result["result"]["model"], "raygent-gateway-fake")
        self.assertEqual(providers["deepseek"]["models"], ["deepseek-v4-flash", "deepseek-v4-pro"])
        self.assertEqual(providers["deepseek"]["total_models"], 2)
        self.assertEqual(providers["deepseek"]["key_env"], "DEEPSEEK_API_KEY")
        self.assertEqual(providers["deepseek"]["auth_type"], "external")
        self.assertFalse(providers["deepseek"]["ready"])
        self.assertFalse(providers["deepseek"]["authenticated"])
        self.assertEqual(providers["deepseek"]["credential_status"], "missing")
        self.assertEqual(providers["deepseek"]["dependency_status"], "available")
        self.assertEqual(providers["deepseek"]["provider_import_status"], "available")
        self.assertIn("configure DEEPSEEK_API_KEY", providers["deepseek"]["warning"])
        self.assertFalse(providers["custom"]["ready"])
        self.assertEqual(providers["custom"]["credential_status"], "not_required")
        self.assertIn("explicit model/provider", providers["custom"]["setup_hint"])
        rendered = json.dumps(result["result"])
        self.assertNotIn("api-key", rendered)
        self.assertNotIn("SECRET", rendered)

    def test_model_options_returns_safe_raygent_preset_descriptors(self) -> None:
        server = GatewayServer()

        result = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "model.options",
                "params": {},
            }
        )

        presets = {preset["id"]: preset for preset in result["result"]["presets"]}
        self.assertIn("minimal", presets)
        self.assertIn("chat", presets)
        self.assertIn("developer", presets)
        self.assertIn("durable_session", presets)
        self.assertIn("full_agent", presets)
        self.assertTrue(presets["minimal"]["supported"])
        self.assertEqual(presets["minimal"]["create_flags"], "--preset minimal")
        self.assertTrue(presets["chat"]["supported"])
        self.assertEqual(presets["chat"]["source"], "raygent")
        self.assertEqual(presets["chat"]["create_flags"], "--preset chat")
        self.assertTrue(presets["developer"]["supported"])
        self.assertEqual(
            presets["developer"]["create_flags"],
            "--preset developer --ack filesystem_mutation --ack shell "
            "--ack agents --ack mcp --ack worktree",
        )
        self.assertTrue(presets["developer"]["requires_acknowledgement"])
        self.assertTrue(presets["developer"]["requires_explicit_permission_options"])
        self.assertIn("project_tools", presets["developer"]["resolved_capabilities"])
        self.assertIn("shell", presets["developer"]["acknowledgement_descriptions"])
        self.assertTrue(presets["developer"]["developer_authority_ladder"])
        self.assertTrue(presets["full_agent"]["requires_acknowledgement"])
        self.assertIn("--ack full_agent", presets["full_agent"]["create_flags"])
        self.assertIn("full_agent", presets["full_agent"]["acknowledgements"])
        self.assertIn("full_agent", presets["full_agent"]["acknowledgement_descriptions"])
        self.assertIn("project_tools", presets["full_agent"]["resolved_capabilities"])
        self.assertEqual(presets["full_agent"]["full_agent_manifest"]["version"], "2026-07-07")
        self.assertIn(
            "memory_dir for memdir prompt/recall",
            presets["full_agent"]["full_agent_manifest"]["requires_wiring"],
        )
        rendered = json.dumps(result["result"])
        self.assertNotIn("factory_kwargs", rendered)
        self.assertNotIn("dotenv-secret", rendered)
        self.assertNotIn("DEEPSEEK_API_KEY=", rendered)
        self.assertNotIn(str(Path.cwd()), rendered)

    def test_preset_options_rpc_returns_safe_descriptors(self) -> None:
        server = GatewayServer()

        result = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "preset.options",
                "params": {},
            }
        )

        presets = result["result"]["presets"]
        self.assertGreaterEqual(len(presets), 3)
        self.assertIn("summary", presets[0])
        rendered = json.dumps(result["result"])
        self.assertNotIn("factory_kwargs", rendered)
        self.assertNotIn("provider_payload", rendered)

    def test_preset_descriptor_requirement_reason_is_sanitized(self) -> None:
        server = GatewayServer()

        def fake_import_module(name: str) -> object:
            if name != "raygent_harness.sdk":
                raise ModuleNotFoundError(name)

            def list_presets() -> tuple[str, ...]:
                return ("chat",)

            def describe_preset(preset: str) -> object:
                return SimpleNamespace(
                    capabilities=("transcripts",),
                    context_policy='context="none"',
                    required_options=(),
                    safety_notes=(),
                    summary="Chat preset",
                    tool_policy='tools="none"',
                )

            def resolve_preset(preset: str, *, options: object | None = None) -> object:
                raise RuntimeError(
                    "missing api_key at /Users/example/project/.raygent/task-output"
                )

            return SimpleNamespace(
                RaygentPresetOptions=lambda **kwargs: SimpleNamespace(**kwargs),
                describe_raygent_preset=describe_preset,
                list_raygent_presets=list_presets,
                resolve_raygent_preset=resolve_preset,
            )

        with patch("tui_gateway.session.importlib.import_module", side_effect=fake_import_module):
            result = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "preset.options",
                    "params": {},
                }
            )

        preset = result["result"]["presets"][0]
        self.assertFalse(preset["compatible"])
        self.assertEqual(
            preset["requirement_reason"],
            "preset requires additional configuration",
        )
        rendered = json.dumps(result["result"])
        self.assertNotIn("api_key", rendered)
        self.assertNotIn("/Users/example", rendered)
        self.assertNotIn("task-output", rendered)

    def test_model_options_marks_dotenv_configured_provider_ready_without_secret_values(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "DEEPSEEK_API_KEY='dotenv-secret'\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp),
                ):
                    with patch(
                        "tui_gateway.session.importlib.util.find_spec",
                        return_value=object(),
                    ):
                        result = server.dispatch(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "model.options",
                                "params": {},
                            }
                        )
                        setup = server.dispatch(
                            {
                                "jsonrpc": "2.0",
                                "id": 2,
                                "method": "setup.status",
                                "params": {},
                            }
                        )

        providers = {provider["slug"]: provider for provider in result["result"]["providers"]}
        self.assertTrue(providers["deepseek"]["ready"])
        self.assertTrue(providers["deepseek"]["authenticated"])
        self.assertEqual(providers["deepseek"]["credential_status"], "present")
        self.assertEqual(providers["deepseek"]["dependency_status"], "available")
        self.assertEqual(providers["deepseek"]["warning"], "")
        self.assertEqual(setup["result"]["provider_mode"], "real")
        self.assertEqual(setup["result"]["ready_provider_profiles"], ["deepseek"])
        rendered = json.dumps({"setup": setup["result"], "options": result["result"]})
        self.assertNotIn("dotenv-secret", rendered)

    def test_model_options_reports_missing_optional_sdk_separately_from_credentials(self) -> None:
        server = GatewayServer()

        def fake_find_spec(name: str) -> object | None:
            if name == "openai":
                return None
            return object()

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"OPENAI_API_KEY": "secret-openai"}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp),
                ):
                    with patch(
                        "tui_gateway.session.importlib.util.find_spec",
                        side_effect=fake_find_spec,
                    ):
                        result = server.dispatch(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "model.options",
                                "params": {},
                            }
                        )

        providers = {provider["slug"]: provider for provider in result["result"]["providers"]}
        self.assertTrue(providers["openai"]["authenticated"])
        self.assertFalse(providers["openai"]["ready"])
        self.assertEqual(providers["openai"]["credential_status"], "present")
        self.assertEqual(providers["openai"]["dependency_status"], "missing")
        self.assertIn("optional dependency 'openai'", providers["openai"]["warning"])
        self.assertNotIn("secret-openai", json.dumps(result["result"]))

    def test_config_set_model_updates_session_metadata_without_rebuilding_provider(self) -> None:
        create_calls: list[dict[str, Any]] = []
        provider_calls = 0

        async def tool_catalog_provider(
            _config: object,
            _ctx: object,
            _skills: object,
        ) -> tuple[object, ...]:
            nonlocal provider_calls
            provider_calls += 1
            return (SimpleNamespace(name="Read"), SimpleNamespace(name="Glob"))

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            create_calls.append(dict(kwargs))
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                ctx=SimpleNamespace(),
                deps=SimpleNamespace(tool_catalog_provider=tool_catalog_provider),
            )

        manager = GatewaySessionManager(create_raygent=fake_create_raygent)
        server = GatewayServer(session_manager=manager)
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-model", "model": "demo-model"},
            }
        )
        manager.record_tool_catalog_event(
            FakeKernelEvent(
                type="tool.catalog.completed",
                session_id="session-model",
                data={
                    "failed": False,
                    "output_tool_count": 2,
                    "tool_names": ["Read", "Glob"],
                },
            )
        )
        switched = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "config.set",
                "params": {
                    "key": "model",
                    "session_id": "session-model",
                    "value": "deepseek-v4-flash --provider deepseek --tui-session-model",
                },
            }
        )
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.active_list",
                "params": {"current_session_id": "session-model"},
            }
        )
        options = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "model.options",
                "params": {"session_id": "session-model"},
            }
        )

        self.assertEqual(len(create_calls), 1)
        self.assertEqual(provider_calls, 0)
        self.assertEqual(switched["result"]["value"], "deepseek-v4-flash")
        self.assertEqual(switched["result"]["info"]["model"], "deepseek-v4-flash")
        self.assertEqual(switched["result"]["info"]["profile_name"], "deepseek")
        self.assertEqual(
            switched["result"]["info"]["tools"],
            {"runtime": ["Read", "Glob"]},
        )
        self.assertEqual(switched["result"]["info"]["tool_inventory"]["count"], 2)
        self.assertEqual(
            active_list["result"]["sessions"][0]["model"],
            "deepseek-v4-flash",
        )
        deepseek = next(
            provider
            for provider in options["result"]["providers"]
            if provider["slug"] == "deepseek"
        )
        self.assertTrue(deepseek["is_current"])

    def test_config_set_model_accepts_profile_shortcut_and_warns_unknown_provider(self) -> None:
        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=lambda **kwargs: FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                )
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-profile", "model": "demo-model"},
            }
        )

        profile = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "config.set",
                "params": {
                    "key": "model",
                    "session_id": "session-profile",
                    "value": "openai",
                },
            }
        )
        unknown = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "config.set",
                "params": {
                    "key": "model",
                    "session_id": "session-profile",
                    "value": "kimi-k2 --provider openrouter",
                },
            }
        )

        self.assertEqual(profile["result"]["value"], "gpt-5.5")
        self.assertEqual(profile["result"]["info"]["profile_name"], "openai")
        self.assertEqual(unknown["result"]["value"], "kimi-k2")
        self.assertIn("not in the built-in metadata catalog", unknown["result"]["warning"])

    def test_model_credential_mutation_rpcs_are_explicitly_unsupported(self) -> None:
        server = GatewayServer()

        save_key = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "model.save_key",
                "params": {"api_key": "SECRET", "slug": "deepseek"},
            }
        )
        disconnect = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "model.disconnect",
                "params": {"slug": "deepseek"},
            }
        )

        self.assertEqual(save_key["error"]["code"], -32000)
        self.assertIn("credential changes are not supported", save_key["error"]["message"])
        self.assertNotIn("SECRET", save_key["error"]["message"])
        self.assertEqual(disconnect["error"]["code"], -32000)
        self.assertIn("credential changes are not supported", disconnect["error"]["message"])

    def test_complete_path_handles_missing_and_context_tokens_without_tracebacks(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            missing = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "complete.path",
                    "params": {"cwd": tmp, "word": "./missing/file"},
                }
            )
            context = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "complete.path",
                    "params": {"cwd": tmp, "word": "@file"},
                }
            )

        self.assertEqual(missing["result"], {"items": []})
        self.assertEqual(context["result"], {"items": []})

    def test_complete_path_caps_result_count(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(35):
                (root / f"match-{i:02d}.txt").write_text("x", encoding="utf-8")

            result = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "complete.path",
                    "params": {"cwd": tmp, "word": "./match"},
                }
            )

        self.assertEqual(len(result["result"]["items"]), 30)

    def test_detect_drop_and_image_attach_return_bounded_local_path_facts(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "Screenshot 2026.png"
            image.write_bytes(
                b"\x89PNG\r\n\x1a\n"
                b"\x00\x00\x00\rIHDR"
                b"\x00\x00\x00\x02\x00\x00\x00\x03"
                b"\x08\x02\x00\x00\x00"
            )
            text_file = root / "notes.txt"
            text_file.write_text("notes", encoding="utf-8")

            image_drop = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "input.detect_drop",
                    "params": {"cwd": str(root), "text": "./Screenshot\\ 2026.png please inspect"},
                }
            )
            file_uri = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "input.detect_drop",
                    "params": {
                        "cwd": str(root),
                        "text": f"{text_file.as_uri()} summarize",
                    },
                }
            )
            attached = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "image.attach",
                    "params": {"cwd": str(root), "path": str(image)},
                }
            )

        image_result = image_drop["result"]
        self.assertTrue(image_result["matched"])
        self.assertTrue(image_result["is_image"])
        self.assertEqual(image_result["name"], "Screenshot 2026.png")
        self.assertEqual(image_result["width"], 2)
        self.assertEqual(image_result["height"], 3)
        self.assertIn("Attached image path: Screenshot 2026.png", image_result["text"])
        self.assertIn("Operator note: please inspect", image_result["text"])

        file_result = file_uri["result"]
        self.assertTrue(file_result["matched"])
        self.assertFalse(file_result["is_image"])
        self.assertEqual(file_result["name"], "notes.txt")
        self.assertIn("Attached file path:", file_result["text"])
        self.assertIn("Operator note: summarize", file_result["text"])

        attach_result = attached["result"]
        self.assertEqual(attach_result["name"], "Screenshot 2026.png")
        self.assertEqual(attach_result["width"], 2)
        self.assertEqual(attach_result["height"], 3)
        self.assertIn("Attached image path: Screenshot 2026.png", attach_result["remainder"])

    def test_paste_collapse_writes_trace_file_to_configured_temp_dir(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"RAYGENT_TUI_PASTE_DIR": tmp}):
                collapsed = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "paste.collapse",
                        "params": {"text": "line one\nline two"},
                    }
                )
                path = Path(collapsed["result"]["path"])
                self.assertTrue(path.exists())
                self.assertEqual(path.read_text(encoding="utf-8"), "line one\nline two")

    def test_detect_drop_bounds_operator_note_text(self) -> None:
        server = GatewayServer()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file_path = root / "notes.txt"
            file_path.write_text("notes", encoding="utf-8")
            long_note = " ".join(["detail"] * 400)

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "input.detect_drop",
                    "params": {"cwd": str(root), "text": f"./notes.txt {long_note}"},
                }
            )

        result = response["result"]
        self.assertTrue(result["matched"])
        self.assertIn("Operator note:", result["text"])
        self.assertIn("[truncated]", result["text"])
        self.assertLess(len(result["text"]), 1200)

    def test_session_title_active_list_and_close_are_in_memory_shell_metadata(self) -> None:
        sessions: dict[str, FakeRaygentSession] = {}

        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            session = FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )
            sessions[session.session_id] = session
            return session

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-meta", "model": "demo-model"},
            }
        )

        initial_title = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.title",
                "params": {"session_id": "session-meta"},
            }
        )
        set_title = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.title",
                "params": {"session_id": "session-meta", "title": "Core chat"},
            }
        )
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.active_list",
                "params": {"current_session_id": "session-meta"},
            }
        )
        close = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "session.close",
                "params": {"session_id": "session-meta"},
            }
        )
        after_close = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "session.active_list",
                "params": {},
            }
        )

        self.assertEqual(initial_title["result"]["title"], "")
        self.assertEqual(set_title["result"]["title"], "Core chat")
        self.assertFalse(set_title["result"]["pending"])

        [item] = active_list["result"]["sessions"]
        self.assertEqual(item["id"], "session-meta")
        self.assertEqual(item["session_key"], "session-meta")
        self.assertEqual(item["title"], "Core chat")
        self.assertEqual(item["model"], "demo-model")
        self.assertEqual(item["status"], "idle")
        self.assertTrue(item["current"])

        self.assertEqual(close["result"], {"ok": True, "closed": True})
        self.assertTrue(sessions["session-meta"].closed)
        self.assertEqual(after_close["result"], {"sessions": []})

    def test_session_close_keeps_record_when_attached_close_fails(self) -> None:
        session = FakeRaygentSession(
            session_id="session-close-fails",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            close_failure=RuntimeError("close failed"),
        )
        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=lambda **_kwargs: session),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-close-fails", "model": "demo-model"},
            }
        )

        close = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.close",
                "params": {"session_id": "session-close-fails"},
            }
        )
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "session.active_list",
                "params": {},
            }
        )

        self.assertEqual(close["error"]["code"], -32000)
        self.assertIn("close failed", close["error"]["message"])
        [item] = active_list["result"]["sessions"]
        self.assertEqual(item["id"], "session-close-fails")

    def test_session_activate_switches_live_session_with_bounded_messages(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
                assistant_text=f"answer for {kwargs['session_id']}",
            )

        server = GatewayServer(
            session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-a", "model": "model-a"},
            }
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "session.create",
                "params": {"session_id": "session-b", "model": "model-b"},
            }
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prompt.submit",
                "params": {"session_id": "session-a", "text": "prompt a"},
            }
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "prompt.submit",
                "params": {"session_id": "session-b", "text": "prompt b"},
            }
        )

        activated = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "session.activate",
                "params": {"session_id": "session-a"},
            }
        )
        active_list = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "session.active_list",
                "params": {},
            }
        )

        result = activated["result"]
        self.assertEqual(result["session_id"], "session-a")
        self.assertEqual(result["session_key"], "session-a")
        self.assertEqual(result["info"]["model"], "model-a")
        self.assertEqual(result["status"], "idle")
        self.assertFalse(result["running"])
        self.assertIsNone(result["inflight"])
        self.assertEqual(
            result["messages"],
            [
                {"role": "user", "text": "prompt a"},
                {"role": "assistant", "text": "answer for session-a"},
            ],
        )
        self.assertEqual(result["message_count"], 2)
        sessions = {item["id"]: item for item in active_list["result"]["sessions"]}
        self.assertTrue(sessions["session-a"]["current"])
        self.assertFalse(sessions["session-b"]["current"])
        self.assertEqual(sessions["session-a"]["preview"], "answer for session-a")

    def test_session_history_rpcs_keep_live_resume_and_empty_catalog_default(self) -> None:
        server = GatewayServer(
            session_manager=GatewaySessionManager(
                create_raygent=lambda **kwargs: FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                )
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "live-session", "model": "demo-model"},
            }
        )

        listed = server.dispatch(
            {"jsonrpc": "2.0", "id": 2, "method": "session.list", "params": {"limit": 200}}
        )
        recent = server.dispatch(
            {"jsonrpc": "2.0", "id": 3, "method": "session.most_recent", "params": {}}
        )
        resumed = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "session.resume",
                "params": {"session_id": "live-session"},
            }
        )
        missing_resume = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "session.resume",
                "params": {"session_id": "missing-session"},
            }
        )
        live_delete = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "session.delete",
                "params": {"session_id": "live-session"},
            }
        )
        with tempfile.TemporaryDirectory() as raw:
            missing_delete = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "session.delete",
                    "params": {"cwd": raw, "session_id": "missing-session"},
                }
            )

        self.assertEqual(listed["result"]["sessions"], [])
        self.assertEqual(recent["result"]["session_id"], "live-session")
        self.assertEqual(recent["result"]["source"], "live")
        self.assertEqual(resumed["result"]["session_id"], "live-session")
        self.assertEqual(resumed["result"]["resumed"], "live-session")
        self.assertEqual(resumed["result"]["messages"], [])
        self.assertEqual(missing_resume["error"]["code"], -32004)
        self.assertIn("current workspace catalog", missing_resume["error"]["message"])
        self.assertEqual(live_delete["error"]["code"], -32000)
        self.assertIn("must be closed with session.close", live_delete["error"]["message"])
        self.assertEqual(missing_delete["error"]["code"], -32004)
        self.assertIn("catalog row not found", missing_delete["error"]["message"])

    def test_session_catalog_lists_closed_workspace_rows_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)

            def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
                return FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                    assistant_text="catalog answer",
                )

            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "model": "demo-model",
                        "provider_profile": "custom",
                        "session_id": "catalog-session",
                    },
                }
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "prompt.submit",
                    "params": {"session_id": "catalog-session", "text": "hello"},
                }
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "session.title",
                    "params": {"session_id": "catalog-session", "title": "Catalog title"},
                }
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "config.set",
                    "params": {
                        "key": "model",
                        "session_id": "catalog-session",
                        "value": "updated-model",
                    },
                }
            )
            close = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "session.close",
                    "params": {"session_id": "catalog-session"},
                }
            )

            restarted = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            listed = restarted.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )
            recent = restarted.dispatch(
                {"jsonrpc": "2.0", "id": 7, "method": "session.most_recent", "params": {}}
            )
            resume = restarted.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "session.resume",
                    "params": {"cwd": str(root), "session_id": "catalog-session"},
                }
            )
            delete = restarted.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "session.delete",
                    "params": {"cwd": str(root), "session_id": "catalog-session"},
                }
            )
            after_delete = restarted.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        self.assertEqual(close["result"], {"ok": True, "closed": True})
        [row] = listed["result"]["sessions"]
        self.assertEqual(row["id"], "catalog-session")
        self.assertEqual(row["session_key"], "catalog-session")
        self.assertEqual(row["title"], "Catalog title")
        self.assertEqual(row["preview"], "catalog answer")
        self.assertEqual(row["message_count"], 2)
        self.assertEqual(row["model"], "updated-model")
        self.assertEqual(row["provider_profile"], "custom")
        self.assertEqual(row["source"], "catalog")
        self.assertEqual(row["status"], "closed")
        self.assertTrue(row["catalog_backed"])
        self.assertTrue(row["deletable"])
        self.assertFalse(row["recoverable"])
        self.assertEqual(row["recovery_status"], "missing_transcript")
        self.assertEqual(recent["result"]["session_id"], None)
        self.assertEqual(recent["result"]["source"], "live")
        self.assertEqual(resume["error"]["code"], -32004)
        self.assertIn("catalog session recovery unavailable", resume["error"]["message"])
        self.assertIn("missing_transcript", resume["error"]["message"])
        self.assertEqual(delete["result"]["deleted"], "catalog-session")
        self.assertEqual(after_delete["result"]["sessions"], [])

    def test_session_catalog_preview_redacts_secret_structures(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)

            def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
                return FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                    assistant_text=(
                        "Authorization: Bearer abcdefghijklmnop\n"
                        "API_KEY=actual-value"
                    ),
                )

            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(root),
                        "model": "demo-model",
                        "provider_profile": "custom",
                        "session_id": "secret-preview",
                    },
                }
            )
            prompt = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "prompt.submit",
                    "params": {"session_id": "secret-preview", "text": "hello"},
                }
            )
            catalog_record = SessionCatalogStore(root).get("secret-preview")

        self.assertTrue(prompt["result"]["ok"])
        self.assertIsNotNone(catalog_record)
        assert catalog_record is not None
        self.assertIn("Authorization: [redacted]", catalog_record.preview)
        self.assertNotIn("abcdefghijklmnop", catalog_record.preview)
        self.assertNotIn("actual-value", catalog_record.preview)

    def test_session_delete_ignores_repo_local_catalog_without_mutating_it(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            legacy_path = root / ".raygent" / "tui" / "session-catalog.json"
            legacy_path.parent.mkdir(parents=True)
            legacy_path.write_text(
                json.dumps(
                    {
                        "schema_version": CATALOG_SCHEMA_VERSION,
                        "sessions": [
                            to_json_dict(
                                new_catalog_record(
                                    session_id="legacy-delete-session",
                                    created_at=1.0,
                                    last_active_at=2.0,
                                    status="closed",
                                    title="Legacy row",
                                )
                            )
                        ],
                    }
                ),
                encoding="utf-8",
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )
            delete = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.delete",
                    "params": {"cwd": str(root), "session_id": "legacy-delete-session"},
                }
            )
            after_delete = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

            self.assertEqual(listed["result"]["sessions"], [])
            self.assertEqual(delete["error"]["code"], -32004)
            self.assertEqual(after_delete["result"]["sessions"], [])
            self.assertTrue(legacy_path.exists())

    def test_session_resume_recovers_catalog_row_with_real_raygent_replay(self) -> None:
        with (
            tempfile.TemporaryDirectory() as raw,
            tempfile.TemporaryDirectory() as state_raw,
            patch.dict(os.environ, {"RAYGENT_STATE_DIR": state_raw}),
        ):
            root = Path(raw)
            external_state_root = Path(state_raw).resolve()
            _write_transcript(
                root,
                "recoverable-session",
                (
                    _message_entry("m1", "recoverable-session", "user", "hello"),
                    _message_entry(
                        "m2",
                        "recoverable-session",
                        "assistant",
                        "old answer",
                        parent_entry_id="m1",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            _write_runtime_events(
                root,
                "recoverable-session",
                (
                    _runtime_event(
                        1,
                        "recoverable-session",
                        "runtime-1",
                        "tool.started",
                        payload={"tool_name": "Read", "tool_use_id": "tool-recovered"},
                    ),
                ),
            )
            now = time.time()
            runtime_task_store = JsonRuntimeTaskStore(runtime_task_dir(root))
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="durable-recovered-agent",
                        task_type="local_agent",
                        session_id="recoverable-session",
                        runtime_session_id="runtime-1",
                        status="running",
                        description="Review recovered external state",
                        agent_id="durable-recovered-agent",
                        query_depth=1,
                        metadata={"agent_type": "reviewer"},
                        owner_id="pre-recovery-owner",
                        claim_token="pre-recovery-claim",
                        claim_expires_at=now + 3600.0,
                        last_progress_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
            )
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="recovered-output-task",
                        task_type="local_agent",
                        session_id="recoverable-session",
                        runtime_session_id="runtime-1",
                        status="completed",
                        description="Inspect recovered artifacts",
                        tool_use_id="tool-recovered-output",
                        created_at=now,
                        updated_at=now,
                    )
                )
            )
            task_output_store = FileTaskOutputStore(
                base_dir=task_output_state_dir(root),
                session_id="recoverable-session",
            )
            output_reference = asyncio.run(
                task_output_store.init_task_output("recovered-output-task")
            )
            asyncio.run(
                task_output_store.append_task_output(
                    "recovered-output-task",
                    b"recovered task output",
                )
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="recoverable-session",
                    created_at=1.0,
                    last_active_at=2.0,
                    status="closed",
                    title="Recovered title",
                    preview="old answer",
                    message_count=2,
                    model="raygent-gateway-fake",
                    provider_profile="custom",
                    runtime_profile=_catalog_preset_profile("durable_session"),
                )
            )
            manager = GatewaySessionManager()
            server = GatewayServer(session_manager=manager)

            resume = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.resume",
                    "params": {"cwd": str(root), "session_id": "recoverable-session"},
                }
            )
            recovered_record = manager._record_for("recoverable-session")
            recovered_handles = recovered_record.session.handles
            durable_records = asyncio.run(
                recovered_handles.runtime_task_store.list_records(
                    recovered_handles.runtime_task_scope
                )
            ).records
            recovered_output_size = asyncio.run(
                recovered_handles.task_output_store.size("recovered-output-task")
            )
            activity = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.activity",
                    "params": {
                        "cwd": str(root),
                        "runtime_session_id": "runtime-1",
                        "session_id": "recoverable-session",
                    },
                }
            )
            agents = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "delegation.status",
                    "params": {"session_id": "recoverable-session"},
                }
            )
            artifacts = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "artifact.list",
                    "params": {"session_id": "recoverable-session"},
                }
            )
            opened_artifact = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 41,
                    "method": "artifact.open",
                    "params": {
                        "artifact_id": output_reference.artifact_id,
                        "session_id": "recoverable-session",
                    },
                }
            )
            exported = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "session.save",
                    "params": {
                        "format": "markdown",
                        "session_id": "recoverable-session",
                    },
                }
            )
            active_list = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "session.active_list",
                    "params": {},
                }
            )
            catalog_list = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "session.list",
                    "params": {"cwd": str(root)},
                }
            )
            prompt = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "prompt.submit",
                    "params": {
                        "session_id": "recoverable-session",
                        "text": "continue",
                    },
                }
            )
            active_after_prompt = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "session.active_list",
                    "params": {},
                }
            )
            catalog_after_prompt = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "session.list",
                    "params": {"cwd": str(root)},
                }
            )
            persisted_catalog = SessionCatalogStore(root).get("recoverable-session")

            export_path = Path(exported["result"]["file"])
            export_content = export_path.read_text(encoding="utf-8")
            expected_export_dir = tui_export_dir(root)
            repo_local_state_present = (root / ".raygent").exists()
            server.close()

        result = resume["result"]
        self.assertEqual(result["session_id"], "recoverable-session")
        self.assertTrue(result["recovered"])
        self.assertTrue(result["recovery"]["replay_backed"])
        self.assertEqual(result["recovery"]["status"], "recovered")
        self.assertEqual(result["recovery"]["message_count"], 2)
        self.assertEqual(result["message_count"], 2)
        self.assertEqual(result["started_at"], 1.0)
        self.assertEqual(recovered_record.created_at, 1.0)
        self.assertEqual(
            persisted_catalog.created_at if persisted_catalog is not None else None,
            1.0,
        )
        self.assertEqual(
            recovered_handles.transcript_scope.runtime_session_id,
            "runtime-1",
        )
        self.assertEqual(
            recovered_handles.runtime_event_scope.runtime_session_id,
            "runtime-1",
        )
        self.assertEqual(
            recovered_handles.runtime_task_scope.runtime_session_id,
            "runtime-1",
        )
        self.assertIn(
            "recovered-output-task",
            {record.task_id for record in durable_records},
        )
        self.assertEqual(recovered_output_size, 21)
        self.assertIs(recovered_record.session.deps.task_store, recovered_handles.task_store)
        self.assertIs(
            recovered_record.session.deps.runtime_event_store,
            recovered_handles.runtime_event_store,
        )
        self.assertIs(
            recovered_record.session.deps.runtime_task_store,
            recovered_handles.runtime_task_store,
        )
        self.assertIs(
            recovered_record.session.deps.transcript_store,
            recovered_handles.transcript_store,
        )
        self.assertEqual(
            result["messages"],
            [
                {"role": "user", "text": "hello"},
                {"assistant_ordinal": 1, "role": "assistant", "text": "old answer"},
            ],
        )

        self.assertIn(
            "rev-test-1",
            {row["event_id"] for row in activity["result"]["events"]},
        )
        self.assertEqual(activity["result"]["runtime_session_id"], "runtime-1")

        agent_rows = {
            row["subagent_id"]: row for row in agents["result"]["active"]
        }
        self.assertTrue(agents["result"]["durable"])
        self.assertEqual(agents["result"]["session_id"], "recoverable-session")
        self.assertTrue(agent_rows["durable-recovered-agent"]["durable"])
        self.assertEqual(
            agent_rows["durable-recovered-agent"]["agent_type"],
            "reviewer",
        )
        self.assertNotIn("recovered-output-task", agent_rows)

        self.assertTrue(artifacts["result"]["enabled"])
        self.assertTrue(artifacts["result"]["sources"]["task_output"])
        artifact_rows = {
            row["task_id"]: row for row in artifacts["result"]["entries"]
        }
        self.assertIn("recovered-output-task", artifact_rows, artifacts["result"])
        self.assertEqual(
            artifact_rows["recovered-output-task"]["artifact_id"],
            output_reference.artifact_id,
        )
        self.assertEqual(artifact_rows["recovered-output-task"]["bytes_total"], 21)
        self.assertTrue(opened_artifact["result"]["found"])
        self.assertEqual(opened_artifact["result"]["text"], "recovered task output")

        self.assertEqual(exported["result"]["source"], "raygent_transcript")
        self.assertEqual(exported["result"]["message_count"], 2)
        self.assertEqual(export_path.parent, expected_export_dir)
        self.assertTrue(export_path.is_relative_to(external_state_root))
        self.assertIn("old answer", export_content)
        self.assertFalse(repo_local_state_present)

        [active] = active_list["result"]["sessions"]
        self.assertEqual(active["id"], "recoverable-session")
        self.assertEqual(active["message_count"], 2)
        self.assertEqual(active["preview"], "old answer")
        self.assertEqual(active["title"], "Recovered title")

        [catalog] = catalog_list["result"]["sessions"]
        self.assertEqual(catalog["id"], "recoverable-session")
        self.assertEqual(catalog["status"], "live")
        self.assertEqual(catalog["message_count"], 2)

        self.assertEqual(prompt["result"]["ok"], True)
        self.assertIn("Raygent gateway session is connected", prompt["result"]["result"])
        [active_after] = active_after_prompt["result"]["sessions"]
        self.assertEqual(active_after["message_count"], 4)
        self.assertIn("Raygent gateway session is connected", active_after["preview"])
        [catalog_after] = catalog_after_prompt["result"]["sessions"]
        self.assertEqual(catalog_after["message_count"], 4)
        self.assertIn("Raygent gateway session is connected", catalog_after["preview"])

    def test_session_resume_hydrates_only_safe_visible_transcript_rows(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "safe-history-session",
                (
                    _message_entry(
                        "m1",
                        "safe-history-session",
                        "user",
                        "inspect /Users/example/project/file.txt",
                    ),
                    _message_entry(
                        "m2",
                        "safe-history-session",
                        "assistant",
                        [
                            {"signature": "hidden", "text": "private chain", "type": "thinking"},
                            {"text": "visible answer", "type": "text"},
                            {"input": {"api_key": "sk-nope"}, "type": "tool_use"},
                        ],
                        parent_entry_id="m1",
                        runtime_session_id="runtime-1",
                    ),
                    _message_entry(
                        "m3",
                        "safe-history-session",
                        "tool",
                        "raw tool result API_KEY=secret",
                        parent_entry_id="m2",
                        runtime_session_id="runtime-1",
                    ),
                    _message_entry(
                        "m4",
                        "safe-history-session",
                        "assistant",
                        "after tool",
                        parent_entry_id="m3",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="safe-history-session",
                    created_at=1.0,
                    last_active_at=2.0,
                    status="closed",
                    title="Safe history",
                    preview="after tool",
                    message_count=4,
                    model="raygent-gateway-fake",
                    provider_profile="custom",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            server = GatewayServer()

            resume = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.resume",
                    "params": {"cwd": str(root), "session_id": "safe-history-session"},
                }
            )
            server.close()

        messages = resume["result"]["messages"]
        self.assertEqual(
            messages,
            [
                {"role": "user", "text": "inspect [path]"},
                {
                    "assistant_ordinal": 1,
                    "role": "assistant",
                    "text": "visible answer",
                },
                {"context": "tool result recorded", "name": "tool", "role": "tool"},
                {"assistant_ordinal": 2, "role": "assistant", "text": "after tool"},
            ],
        )
        rendered = json.dumps(messages, sort_keys=True)
        self.assertNotIn("private chain", rendered)
        self.assertNotIn("raw tool result", rendered)
        self.assertNotIn("api_key", rendered.lower())
        self.assertNotIn(str(root), rendered)

    def test_session_copy_text_uses_hydrated_ordinal_for_full_persisted_message(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            long_text = (
                ("complete persisted assistant text " * 240)
                + "Authorization: Bearer abcdefghijklmnop\n"
                + "API_KEY=actual-value"
            )
            session_id = "full-numbered-copy"
            _write_transcript(
                root,
                session_id,
                (
                    _message_entry("m1", session_id, "user", "first"),
                    _message_entry(
                        "m2",
                        session_id,
                        "assistant",
                        long_text,
                        parent_entry_id="m1",
                        runtime_session_id="runtime-1",
                    ),
                    _message_entry(
                        "m3",
                        session_id,
                        "user",
                        "second",
                        parent_entry_id="m2",
                        runtime_session_id="runtime-1",
                    ),
                    _message_entry(
                        "m4",
                        session_id,
                        "assistant",
                        "second answer",
                        parent_entry_id="m3",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id=session_id,
                    message_count=4,
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            server = GatewayServer()

            resumed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.resume",
                    "params": {"cwd": str(root), "session_id": session_id},
                }
            )
            copied = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.copy_text",
                    "params": {
                        "assistant_ordinal": 1,
                        "session_id": session_id,
                    },
                }
            )
            server.close()

        assistant_rows = [
            row for row in resumed["result"]["messages"] if row["role"] == "assistant"
        ]
        self.assertEqual(
            [row["assistant_ordinal"] for row in assistant_rows],
            [1, 2],
        )
        self.assertLessEqual(len(assistant_rows[0]["text"]), 3000)
        self.assertTrue(assistant_rows[0]["text"].endswith("…"))
        result = copied["result"]
        self.assertTrue(result["available"])
        self.assertEqual(result["assistant_ordinal"], 1)
        self.assertEqual(result["source"], "raygent_transcript_replay")
        self.assertGreater(len(result["text"]), 3000)
        self.assertTrue(result["text"].startswith("complete persisted assistant text"))
        self.assertIn("Authorization: [redacted]", result["text"])
        self.assertIn("API_KEY=[redacted]", result["text"])
        self.assertNotIn("abcdefghijklmnop", result["text"])
        self.assertNotIn("actual-value", result["text"])

    def test_session_resume_failure_does_not_register_or_mark_catalog_live(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="missing-transcript-session",
                    created_at=1.0,
                    last_active_at=2.0,
                    status="closed",
                    title="Missing transcript",
                    preview="old answer",
                    message_count=2,
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            server = GatewayServer()

            resume = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.resume",
                    "params": {
                        "cwd": str(root),
                        "session_id": "missing-transcript-session",
                    },
                }
            )
            active_list = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.active_list",
                    "params": {},
                }
            )
            catalog_list = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "session.list",
                    "params": {"cwd": str(root)},
                }
            )

        self.assertEqual(resume["error"]["code"], -32004)
        self.assertIn("missing_transcript", resume["error"]["message"])
        self.assertEqual(active_list["result"]["sessions"], [])
        [catalog] = catalog_list["result"]["sessions"]
        self.assertEqual(catalog["status"], "closed")

    def test_session_catalog_write_failure_is_nonfatal_and_bounded(self) -> None:
        class FailingCatalogStore:
            def __init__(self, _workspace: str | Path) -> None:
                pass

            def upsert(self, _record: object) -> object:
                raise OSError("/tmp/not-for-display/token=secret")

        server = GatewayServer(
            session_manager=GatewaySessionManager(
                catalog_store_factory=FailingCatalogStore,  # type: ignore[arg-type]
                create_raygent=lambda **kwargs: FakeRaygentSession(
                    session_id=str(kwargs["session_id"]),
                    model=str(kwargs["model"]),
                    cwd=str(kwargs["cwd"]),
                ),
            ),
        )

        with tempfile.TemporaryDirectory() as raw:
            create = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": raw, "session_id": "catalog-warning"},
                }
            )
            active = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.active_list",
                    "params": {},
                }
            )

        self.assertEqual(create["result"]["session_id"], "catalog-warning")
        [warning] = create["result"]["catalog_warnings"]
        self.assertIn("session catalog warning", warning)
        self.assertNotIn("/tmp/not-for-display", warning)
        self.assertNotIn("token=secret", warning)
        [item] = active["result"]["sessions"]
        self.assertEqual(item["id"], "catalog-warning")

    def test_session_catalog_stale_live_rows_list_as_recovery_staged(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)

            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=lambda **kwargs: FakeRaygentSession(
                        session_id=str(kwargs["session_id"]),
                        model=str(kwargs["model"]),
                        cwd=str(kwargs["cwd"]),
                    )
                ),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "stale-live"},
                }
            )

            restarted = GatewayServer()
            listed = restarted.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        [row] = listed["result"]["sessions"]
        self.assertEqual(row["id"], "stale-live")
        self.assertEqual(row["status"], "recovery_staged")

    def test_session_list_uses_raygent_index_with_catalog_decoration_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "indexed-session",
                (
                    _message_entry(
                        "m1",
                        "indexed-session",
                        "user",
                        "find the needle",
                        created_at=1.0,
                        runtime_session_id="runtime-1",
                    ),
                    _message_entry(
                        "m2",
                        "indexed-session",
                        "assistant",
                        "needle answer",
                        created_at=2.0,
                        parent_entry_id="m1",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            _write_runtime_events(
                root,
                "indexed-session",
                (
                    _runtime_event(
                        1,
                        "indexed-session",
                        "runtime-1",
                        "model.stream_started",
                        payload={"effective_model": "model-from-index"},
                    ),
                    _runtime_event(
                        2,
                        "indexed-session",
                        "runtime-1",
                        "terminal",
                        payload={
                            "reason": "completed",
                            "usage": {
                                "cache_creation_input_tokens": 2,
                                "cache_read_input_tokens": 1,
                                "cost_source": "provider_usage",
                                "cost_status": "actual",
                                "cost_usd": 0.25,
                                "input_tokens": 10,
                                "output_tokens": 3,
                            },
                        },
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="indexed-session",
                    created_at=0.5,
                    last_active_at=3.0,
                    status="closed",
                    title="Catalog title",
                    preview="catalog preview",
                    message_count=99,
                    model="catalog-model",
                    provider_profile="custom",
                    runtime_profile=_catalog_preset_profile("durable_session"),
                )
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )
            searched = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.list",
                    "params": {"cwd": str(root), "query": "needle"},
                }
            )

        [row] = listed["result"]["sessions"]
        self.assertEqual(row["source"], "index")
        self.assertEqual(row["index_status"], "indexed")
        self.assertEqual(row["id"], "indexed-session")
        self.assertEqual(row["title"], "Catalog title")
        self.assertEqual(row["preview"], "catalog preview")
        self.assertEqual(row["message_count"], 2)
        self.assertEqual(row["model"], "model-from-index")
        self.assertEqual(row["provider_profile"], "custom")
        self.assertEqual(row["runtime_profile"]["preset"], "durable_session")
        self.assertEqual(row["runtime_events"]["last_terminal_reason"], "completed")
        self.assertEqual(row["usage"]["input"], 10)
        self.assertEqual(row["usage"]["output"], 3)
        self.assertEqual(row["usage"]["cache_write"], 2)
        self.assertEqual(row["usage"]["cache_read"], 1)
        self.assertEqual(row["usage"]["total"], 16)
        self.assertEqual(row["usage"]["cost_status"], "actual")

        [match_row] = searched["result"]["sessions"]
        self.assertEqual(searched["result"]["query"], "needle")
        self.assertEqual(match_row["id"], "indexed-session")
        self.assertGreaterEqual(match_row["search_match_count"], 1)
        self.assertIn("needle", match_row["search_matches"][0]["snippet"])

    def test_session_activity_pages_bounded_runtime_events(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_runtime_events(
                root,
                "activity-session",
                (
                    _runtime_event(
                        1,
                        "activity-session",
                        "runtime-1",
                        "model.stream_started",
                        payload={
                            "effective_model": "model-a",
                            "provider_payload": {"secret": "TOKEN=not-for-ui"},
                        },
                    ),
                    _runtime_event(
                        2,
                        "activity-session",
                        "runtime-1",
                        "tool.started",
                        payload={
                            "path": "/tmp/not-for-display",
                            "tool_input": {"command": "cat /tmp/secret"},
                            "tool_name": "Bash",
                            "tool_use_id": "toolu_1",
                        },
                    ),
                    _runtime_event(
                        3,
                        "activity-session",
                        "runtime-1",
                        "terminal",
                        payload={
                            "reason": "completed",
                            "usage": {
                                "cost_status": "actual",
                                "cost_usd": 0.25,
                                "input_tokens": 10,
                                "output_tokens": 3,
                            },
                        },
                    ),
                ),
            )
            server = GatewayServer()

            first = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.activity",
                    "params": {
                        "cwd": str(root),
                        "limit": 2,
                        "session_id": "activity-session",
                    },
                }
            )
            second = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.activity",
                    "params": {
                        "after_sequence": first["result"]["last_sequence"],
                        "cwd": str(root),
                        "limit": 2,
                        "session_id": "activity-session",
                    },
                }
            )

        rows = first["result"]["events"]
        self.assertEqual([row["sequence"] for row in rows], [1, 2])
        self.assertTrue(first["result"]["truncated"])
        self.assertEqual(first["result"]["last_sequence"], 2)
        self.assertEqual(rows[0]["payload"]["effective_model"], "model-a")
        self.assertNotIn("provider_payload", rows[0]["payload"])
        self.assertEqual(rows[1]["payload"]["tool_name"], "Bash")
        self.assertEqual(rows[1]["payload"]["tool_use_id"], "toolu_1")
        self.assertNotIn("tool_input", rows[1]["payload"])
        self.assertNotIn("path", rows[1]["payload"])
        self.assertNotIn("/tmp/not-for-display", json.dumps(first["result"]))

        [terminal] = second["result"]["events"]
        self.assertFalse(second["result"]["truncated"])
        self.assertEqual(terminal["kind"], "terminal")
        self.assertEqual(terminal["payload"]["reason"], "completed")
        self.assertEqual(terminal["payload"]["usage"]["input_tokens"], 10)
        self.assertEqual(terminal["payload"]["usage"]["output_tokens"], 3)

    def test_session_activity_uses_live_session_workspace_when_cwd_omitted(self) -> None:
        def fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
            return FakeRaygentSession(
                session_id=str(kwargs["session_id"]),
                model=str(kwargs["model"]),
                cwd=str(kwargs["cwd"]),
            )

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            session_root = root / "session-workspace"
            wrong_root = root / "wrong-workspace"
            session_root.mkdir()
            wrong_root.mkdir()
            _write_runtime_events(
                session_root,
                "activity-live-session",
                (
                    _runtime_event(
                        1,
                        "activity-live-session",
                        "runtime-1",
                        "terminal",
                        payload={"reason": "completed"},
                    ),
                ),
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=fake_create_raygent),
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(session_root),
                        "model": "demo-model",
                        "session_id": "activity-live-session",
                    },
                }
            )
            with patch("tui_gateway.session.Path.cwd", return_value=wrong_root):
                response = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "session.activity",
                        "params": {"session_id": "activity-live-session"},
                    }
                )

        [event] = response["result"]["events"]
        self.assertEqual(event["sequence"], 1)
        self.assertEqual(event["payload"]["reason"], "completed")

    def test_session_activity_rejects_non_advancing_limit(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            server = GatewayServer()
            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.activity",
                    "params": {
                        "cwd": str(root),
                        "limit": 0,
                        "session_id": "activity-session",
                    },
                }
            )

        self.assertIn("error", response)
        self.assertIn("limit must be at least 1", response["error"]["message"])

    def test_session_activity_reports_bounded_warning_for_malformed_events(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = runtime_event_dir(root) / "broken-session.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("{not-json token=secret}\n", encoding="utf-8")
            server = GatewayServer()

            response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.activity",
                    "params": {"cwd": str(root), "session_id": "broken-session"},
                }
            )

        self.assertEqual(response["result"]["events"], [])
        self.assertIn("session activity unavailable", response["result"]["warning"])
        self.assertNotIn("token=secret", response["result"]["warning"])

    def test_session_list_marks_index_only_main_rows_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "index-only-session",
                (
                    _message_entry(
                        "m1",
                        "index-only-session",
                        "user",
                        "catalog metadata is missing",
                        created_at=1.0,
                    ),
                ),
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        [row] = listed["result"]["sessions"]
        self.assertEqual(row["source"], "index")
        self.assertEqual(row["index_status"], "indexed")
        self.assertEqual(row["status"], "indexed")
        self.assertFalse(row["catalog_backed"])
        self.assertFalse(row["deletable"])
        self.assertFalse(row["recoverable"])
        self.assertEqual(row["recovery_status"], "index_only")

    def test_session_list_joins_catalog_before_limit_and_sorts_catalog_cache(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "indexed-old",
                (
                    _message_entry(
                        "m1",
                        "indexed-old",
                        "user",
                        "needle in older recoverable transcript",
                        created_at=1.0,
                    ),
                ),
            )
            catalog = SessionCatalogStore(root)
            catalog.upsert(
                new_catalog_record(
                    session_id="indexed-old",
                    created_at=0.5,
                    last_active_at=1.5,
                    status="closed",
                    title="Recoverable indexed session",
                    preview="catalog recovery metadata",
                    message_count=9,
                    model="catalog-model",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            catalog.upsert(
                new_catalog_record(
                    session_id="catalog-new",
                    created_at=2.0,
                    last_active_at=9.0,
                    status="closed",
                    title="Recent catalog cache",
                    preview="not indexed yet",
                    message_count=1,
                    model="catalog-only-model",
                )
            )
            server = GatewayServer()

            searched = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 1, "query": "needle"},
                }
            )
            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 1},
                }
            )

        [match] = searched["result"]["sessions"]
        self.assertEqual(match["id"], "indexed-old")
        self.assertTrue(match["catalog_backed"])
        self.assertTrue(match["deletable"])
        self.assertTrue(match["recoverable"])
        self.assertEqual(match["recovery_status"], "recoverable")
        self.assertEqual(match["title"], "Recoverable indexed session")
        self.assertEqual(match["preview"], "catalog recovery metadata")

        [recent] = listed["result"]["sessions"]
        self.assertEqual(recent["id"], "catalog-new")
        self.assertEqual(recent["index_status"], "not_indexed")
        self.assertEqual(recent["source"], "catalog")
        self.assertTrue(recent["catalog_backed"])
        self.assertTrue(recent["deletable"])
        self.assertFalse(recent["recoverable"])
        self.assertEqual(recent["recovery_status"], "missing_transcript")

    def test_session_list_marks_unversioned_catalog_row_not_recoverable(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "unversioned-session",
                (
                    _message_entry(
                        "m1",
                        "unversioned-session",
                        "user",
                        "legacy catalog metadata",
                        created_at=1.0,
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="unversioned-session",
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                    creation_snapshot_version=0,
                )
            )

            listed = GatewayServer().dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        row = next(
            item
            for item in listed["result"]["sessions"]
            if item["id"] == "unversioned-session"
        )
        self.assertTrue(row["catalog_backed"])
        self.assertTrue(row["deletable"])
        self.assertFalse(row["recoverable"])
        self.assertEqual(row["recovery_status"], "unsupported_catalog")

    def test_session_list_uses_index_facts_without_replanning_transcripts(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "indexed-catalog-session",
                (
                    _message_entry(
                        "m1",
                        "indexed-catalog-session",
                        "user",
                        "recoverable history",
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="indexed-catalog-session",
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            server = GatewayServer()

            with patch(
                "tui_gateway.session.plan_session_recovery",
                side_effect=AssertionError("session.list must not reparse transcripts"),
            ):
                first = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "session.list",
                        "params": {"cwd": str(root), "limit": 200},
                    }
                )
                second = server.dispatch(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "session.list",
                        "params": {"cwd": str(root), "limit": 200},
                    }
                )

        for response in (first, second):
            [row] = response["result"]["sessions"]
            self.assertTrue(row["recoverable"])
            self.assertEqual(row["recovery_status"], "recoverable")

    def test_session_list_indexes_catalog_ids_before_global_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for index in range(201):
                session_id = f"bounded-session-{index:03d}"
                _write_transcript(
                    root,
                    session_id,
                    (
                        _message_entry(
                            f"m-{index}",
                            session_id,
                            "user",
                            f"history {index}",
                            created_at=float(index + 1),
                        ),
                    ),
                )

            target = "bounded-session-200"
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id=target,
                    created_at=1.0,
                    last_active_at=999.0,
                    status="closed",
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )

            listed = GatewayServer().dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        row = next(item for item in listed["result"]["sessions"] if item["id"] == target)
        self.assertTrue(row["recoverable"])
        self.assertEqual(row["recovery_status"], "recoverable")
        self.assertTrue(listed["result"]["truncated"])

    def test_session_list_catalog_prefix_does_not_consume_global_index_budget(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            catalog = SessionCatalogStore(root)
            for index in range(20):
                catalog.upsert(
                    SessionCatalogRecord(
                        session_id=f"catalog-only-{index:03d}",
                        created_at=float(index + 1),
                        last_active_at=float(index + 1),
                    )
                )

            for index in range(189):
                distractor_id = f"global-index-{index:03d}"
                _write_transcript(
                    root,
                    distractor_id,
                    (
                        _message_entry(
                            f"distractor-{index}",
                            distractor_id,
                            "user",
                            f"ordinary global history {index}",
                            created_at=float(100 + index),
                        ),
                    ),
                )

            session_id = "index-only-global"
            _write_transcript(
                root,
                session_id,
                (
                    _message_entry(
                        "main",
                        session_id,
                        "user",
                        "ordinary main history",
                        created_at=10_000.0,
                    ),
                ),
            )
            _write_sidechain_transcript(
                root,
                session_id,
                "agent-search",
                (
                    _message_entry(
                        "sidechain",
                        session_id,
                        "assistant",
                        "sole-index-needle",
                        agent_id="agent-search",
                        created_at=10_001.0,
                        is_sidechain=True,
                        runtime_session_id="child-runtime",
                    ),
                ),
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )
            searched = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.list",
                    "params": {
                        "cwd": str(root),
                        "limit": 200,
                        "query": "sole-index-needle",
                    },
                }
            )

        index_rows = [
            row
            for row in listed["result"]["sessions"]
            if row["session_key"] == session_id
        ]
        self.assertEqual(
            {row["index"]["branch_kind"] for row in index_rows},
            {"main", "sidechain"},
        )
        self.assertTrue(listed["result"]["truncated"])
        [search_match] = searched["result"]["sessions"]
        self.assertEqual(search_match["session_key"], session_id)
        self.assertEqual(search_match["index"]["branch_kind"], "sidechain")
        self.assertFalse(search_match["catalog_backed"])
        self.assertFalse(search_match["recoverable"])
        self.assertEqual(search_match["search_match_count"], 1)

    def test_session_list_preserves_index_recovery_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            session_id = "warning-session"
            _write_transcript(
                root,
                session_id,
                (_message_entry("m1", session_id, "user", "recoverable history"),),
            )
            path = transcript_dir(root) / f"{session_id}.jsonl"
            with path.open("a", encoding="utf-8") as handle:
                handle.write("{not-json}\n")
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id=session_id,
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )

            listed = GatewayServer().dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        row = next(
            item for item in listed["result"]["sessions"] if item["id"] == session_id
        )
        self.assertTrue(row["recoverable"])
        self.assertEqual(row["recovery_status"], "recoverable_with_warnings")

    def test_session_list_distinguishes_sidechain_index_rows(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "parent-session",
                (
                    _message_entry(
                        "main",
                        "parent-session",
                        "user",
                        "parent",
                        created_at=1.0,
                    ),
                ),
            )
            _write_sidechain_transcript(
                root,
                "parent-session",
                "agent-one",
                (
                    _message_entry(
                        "child",
                        "parent-session",
                        "assistant",
                        "sidechain result",
                        agent_id="agent-one",
                        created_at=2.0,
                        is_sidechain=True,
                        runtime_session_id="child-runtime",
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="parent-session",
                    model="raygent-gateway-fake",
                    runtime_profile=_catalog_preset_profile("chat"),
                )
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        rows = listed["result"]["sessions"]
        by_kind = {row["index"]["branch_kind"]: row for row in rows}
        self.assertEqual(by_kind["main"]["id"], "parent-session")
        self.assertTrue(by_kind["main"]["catalog_backed"])
        sidechain = by_kind["sidechain"]
        self.assertEqual(sidechain["id"], "parent-session:sidechain:agent-one")
        self.assertEqual(sidechain["session_key"], "parent-session")
        self.assertEqual(sidechain["index"]["parent_session_id"], "parent-session")
        self.assertEqual(sidechain["index"]["agent_id"], "agent-one")
        self.assertEqual(sidechain["status"], "indexed_sidechain")
        self.assertFalse(sidechain["catalog_backed"])
        self.assertFalse(sidechain["deletable"])
        self.assertFalse(sidechain["recoverable"])
        self.assertEqual(sidechain["recovery_status"], "index_only")

    def test_session_list_keeps_sidechain_status_when_parent_is_live(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "live-parent",
                (
                    _message_entry(
                        "main",
                        "live-parent",
                        "user",
                        "parent",
                        created_at=1.0,
                    ),
                ),
            )
            _write_sidechain_transcript(
                root,
                "live-parent",
                "agent-one",
                (
                    _message_entry(
                        "child",
                        "live-parent",
                        "assistant",
                        "sidechain result",
                        agent_id="agent-one",
                        created_at=2.0,
                        is_sidechain=True,
                    ),
                ),
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(
                    create_raygent=lambda **kwargs: FakeRaygentSession(
                        session_id=str(kwargs["session_id"]),
                        model=str(kwargs["model"]),
                        cwd=str(kwargs["cwd"]),
                    )
                )
            )
            server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "live-parent"},
                }
            )
            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        rows = listed["result"]["sessions"]
        by_kind = {row["index"]["branch_kind"]: row for row in rows}
        self.assertEqual(by_kind["main"]["status"], "live")
        self.assertEqual(by_kind["sidechain"]["status"], "indexed_sidechain")
        self.assertFalse(by_kind["sidechain"]["recoverable"])

    def test_session_list_includes_runtime_task_summary(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "runtime-task-session",
                (
                    _message_entry(
                        "main",
                        "runtime-task-session",
                        "user",
                        "parent",
                        created_at=1.0,
                    ),
                ),
            )
            runtime_task_store = JsonRuntimeTaskStore(runtime_task_dir(root))
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="runtime-task-one",
                        task_type="local_agent",
                        session_id="runtime-task-session",
                        status="killed",
                        description="Review old state",
                        agent_id="reviewer",
                        created_at=2.0,
                    )
                )
            )
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="runtime-task-two",
                        task_type="local_agent",
                        session_id="runtime-task-session",
                        status="auto_blocked",
                        description="Blocked old state",
                        agent_id="reviewer",
                        created_at=3.0,
                    )
                )
            )
            asyncio.run(
                runtime_task_store.upsert(
                    RuntimeTaskRecord(
                        task_id="runtime-task-three",
                        task_type="local_agent",
                        session_id="runtime-task-session",
                        status="reclaimed",
                        description="Reclaimed state",
                        agent_id="reviewer",
                        created_at=4.0,
                    )
                )
            )
            server = GatewayServer()

            listed = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.list",
                    "params": {"cwd": str(root), "limit": 200},
                }
            )

        [row] = listed["result"]["sessions"]
        runtime_tasks = row["runtime_tasks"]
        self.assertEqual(runtime_tasks["blocked_count"], 1)
        self.assertEqual(runtime_tasks["task_count"], 3)
        self.assertEqual(runtime_tasks["terminal_count"], 2)
        self.assertEqual(
            runtime_tasks["status_counts"],
            {"killed": 1, "auto_blocked": 1, "reclaimed": 1},
        )
        self.assertEqual(
            runtime_tasks["task_ids"],
            ["runtime-task-one", "runtime-task-two", "runtime-task-three"],
        )

    def test_session_resume_surfaces_runtime_event_settlement_facts(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_transcript(
                root,
                "settlement-session",
                (
                    _message_entry(
                        "m1",
                        "settlement-session",
                        "user",
                        "hello",
                        runtime_session_id="runtime-1",
                    ),
                ),
            )
            _write_runtime_events(
                root,
                "settlement-session",
                (
                    _runtime_event(
                        1,
                        "settlement-session",
                        "runtime-1",
                        "tool.started",
                        payload={"tool_name": "Bash", "tool_use_id": "toolu_1"},
                    ),
                    _runtime_event(
                        2,
                        "settlement-session",
                        "runtime-1",
                        "tool.started",
                        payload={"tool_name": "Bash"},
                    ),
                ),
            )
            SessionCatalogStore(root).upsert(
                new_catalog_record(
                    session_id="settlement-session",
                    created_at=1.0,
                    last_active_at=2.0,
                    status="closed",
                    model="raygent-gateway-fake",
                    provider_profile="custom",
                    runtime_profile=_catalog_preset_profile("durable_session"),
                )
            )
            server = GatewayServer()

            resume = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.resume",
                    "params": {"cwd": str(root), "session_id": "settlement-session"},
                }
            )
            server.close()

        runtime_events = resume["result"]["recovery"]["runtime_events"]
        self.assertGreaterEqual(runtime_events["event_count"], 3)
        self.assertEqual(runtime_events["settlement_events_written_count"], 1)
        self.assertEqual(runtime_events["existing_settlement_count"], 1)
        self.assertEqual(runtime_events["interrupted_tool_count"], 0)
        self.assertEqual(runtime_events["interrupted_work_count"], 0)
        self.assertGreaterEqual(runtime_events["warning_count"], 1)
        self.assertIn("missing tool_use_id", "; ".join(runtime_events["warnings"]))

    def test_prompt_submit_forwards_assistant_message_events(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-4",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            assistant_text="streamed through callback",
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-4", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-4", "text": "hello"},
            }
        )

        self.assertEqual(response["result"]["ok"], True)
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            [
                "session.info",
                "status.update",
                "message.start",
                "message.complete",
                "status.update",
            ],
        )
        self.assertEqual(
            frames[3]["params"]["payload"]["text"],
            "streamed through callback",
        )

    def test_prompt_submit_forwards_compact_and_kernel_metadata_events(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-rendering",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            callback_messages=[
                {
                    "type": "system",
                    "subtype": "compact_boundary",
                    "session_id": "session-rendering",
                    "kind": "microcompact",
                    "summary": "old context summarized",
                },
            ],
            kernel_events=[
                FakeKernelEvent(
                    type="query.turn.started",
                    session_id="session-rendering",
                    iteration=2,
                ),
            ],
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-rendering", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-rendering", "text": "hello"},
            }
        )

        self.assertEqual(response["result"]["ok"], True)
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            [
                "session.info",
                "status.update",
                "status.update",
                "status.update",
                "status.update",
            ],
        )
        self.assertEqual(frames[2]["params"]["payload"]["kind"], "activity")
        self.assertEqual(
            frames[2]["params"]["payload"]["text"],
            "turn started - iter 2",
        )
        self.assertEqual(frames[3]["params"]["payload"]["kind"], "compressing")
        self.assertIn("microcompact", frames[3]["params"]["payload"]["text"])

    def test_prompt_submit_redacts_hidden_blocks_and_internal_stream_payloads(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-safe-rendering",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            callback_messages=[
                {
                    "type": "assistant",
                    "session_id": "session-safe-rendering",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "text": "SECRET_THINKING", "signature": "SECRET_SIG"},
                            {"type": "text", "text": "visible answer"},
                            {
                                "type": "tool_use",
                                "name": "Read",
                                "input": {"path": "/tmp/SECRET_PATH"},
                            },
                        ],
                    },
                },
                {
                    "type": "model_stream_event",
                    "session_id": "session-safe-rendering",
                    "event": {
                        "type": "content_block_delta",
                        "payload": {
                            "provider_metadata": {"trace": "SECRET_PROVIDER"},
                            "thinking": "SECRET_STREAM_THINKING",
                        },
                    },
                },
            ],
            kernel_events=[
                {
                    "type": "model.stream.event",
                    "session_id": "session-safe-rendering",
                    "source": "query",
                    "content_policy": "metadata_only",
                    "data": {"payload": "SECRET_KERNEL_PAYLOAD"},
                },
                {
                    "type": "model.stream.raw",
                    "session_id": "session-safe-rendering",
                    "source": "query",
                    "content_policy": "content_opt_in",
                    "data": {"payload": "SECRET_CONTENT_OPT_IN"},
                },
            ],
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-safe-rendering", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-safe-rendering", "text": "hello"},
            }
        )

        self.assertEqual(response["result"]["ok"], True)
        rendered = json.dumps(frames, sort_keys=True)
        self.assertIn("visible answer", rendered)
        self.assertIn("model stream activity", rendered)
        self.assertNotIn("SECRET_THINKING", rendered)
        self.assertNotIn("SECRET_SIG", rendered)
        self.assertNotIn("SECRET_PATH", rendered)
        self.assertNotIn("SECRET_PROVIDER", rendered)
        self.assertNotIn("SECRET_STREAM_THINKING", rendered)
        self.assertNotIn("SECRET_KERNEL_PAYLOAD", rendered)
        self.assertNotIn("SECRET_CONTENT_OPT_IN", rendered)

    def test_prompt_submit_emits_error_event_on_run_failure(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-5",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            failure=RuntimeError("provider failed"),
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-5", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-5", "text": "hello"},
            }
        )

        self.assertEqual(response["error"]["code"], -32000)
        self.assertIn("provider failed", response["error"]["message"])
        self.assertNotIn("data", response["error"])
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            ["session.info", "status.update", "error", "status.update"],
        )
        self.assertEqual(frames[2]["params"]["payload"]["message"], "provider failed")
        self.assertEqual(
            [frame["params"]["session_id"] for frame in frames[1:]],
            ["session-5", "session-5", "session-5"],
        )

    def test_prompt_submit_maps_raygent_busy_error_to_typed_rpc_error(self) -> None:
        frames: list[dict[str, Any]] = []
        session = FakeRaygentSession(
            session_id="session-busy",
            model="demo-model",
            cwd="/tmp/raygent-tui",
            failure=RaygentSessionBusyError("RaygentSession already has an active turn"),
        )
        server = GatewayServer(
            event_sink=frames.append,
            session_manager=GatewaySessionManager(
                create_raygent=lambda **_kwargs: session,
            ),
        )
        server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "session.create",
                "params": {"session_id": "session-busy", "model": "demo-model"},
            }
        )

        response = server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompt.submit",
                "params": {"session_id": "session-busy", "text": "hello"},
            }
        )

        self.assertEqual(response["error"]["code"], SESSION_BUSY_ERROR_CODE)
        self.assertEqual(response["error"]["data"], {"kind": "session_busy", "retryable": True})
        self.assertIn("active turn", response["error"]["message"])
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            ["session.info", "status.update", "error"],
        )
        self.assertEqual(frames[2]["params"]["payload"]["message"], "RaygentSession already has an active turn")
        self.assertEqual(
            [frame["params"]["session_id"] for frame in frames[1:]],
            ["session-busy", "session-busy"],
        )

    def test_real_raygent_fake_provider_round_trip_uses_no_network_or_tools(self) -> None:
        frames: list[dict[str, Any]] = []
        server = GatewayServer(event_sink=frames.append)

        with tempfile.TemporaryDirectory() as tmp:
            create_response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {
                        "cwd": str(Path(tmp)),
                        "model": "demo-model",
                        "session_id": "real-fake-session",
                    },
                }
            )
            prompt_response = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "prompt.submit",
                    "params": {"session_id": "real-fake-session", "text": "hello"},
                }
            )
            server.close()

        self.assertEqual(create_response["result"]["session_id"], "real-fake-session")
        self.assertEqual(prompt_response["result"]["ok"], True)
        self.assertEqual(prompt_response["result"]["subtype"], "success")
        self.assertIn("Raygent gateway session is connected", prompt_response["result"]["result"])
        types = [frame["params"]["type"] for frame in frames]
        self.assertEqual(types[0], "session.info")
        self.assertEqual(types[1], "status.update")
        self.assertIn("message.start", types)
        self.assertIn("message.complete", types)
        self.assertEqual(types[-1], "status.update")

        message_start_index = types.index("message.start")
        message_complete_index = types.index("message.complete")
        self.assertLess(message_start_index, message_complete_index)
        complete_frame = frames[message_complete_index]
        self.assertIn(
            "Raygent gateway session is connected",
            complete_frame["params"]["payload"]["text"],
        )
        self.assertTrue(
            any(
                frame["params"]["type"] == "status.update"
                and frame["params"].get("payload", {}).get("kind") == "activity"
                for frame in frames
            )
        )


def _write_transcript(
    root: Path,
    session_id: str,
    entries: tuple[dict[str, Any], ...],
) -> None:
    path = transcript_dir(root) / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(entry, sort_keys=True) + "\n" for entry in entries),
        encoding="utf-8",
    )


def _write_sidechain_transcript(
    root: Path,
    session_id: str,
    agent_id: str,
    entries: tuple[dict[str, Any], ...],
) -> None:
    path = (
        transcript_dir(root)
        / session_id
        / "subagents"
        / f"agent-{agent_id}.jsonl"
    )
    path.parent.mkdir(parents=True)
    path.write_text(
        "".join(json.dumps(entry, sort_keys=True) + "\n" for entry in entries),
        encoding="utf-8",
    )


def _write_runtime_events(
    root: Path,
    session_id: str,
    entries: tuple[dict[str, Any], ...],
) -> None:
    path = runtime_event_dir(root) / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "".join(json.dumps(entry, sort_keys=True) + "\n" for entry in entries),
        encoding="utf-8",
    )


def _catalog_preset_options(
    *,
    acknowledgements: Mapping[str, bool] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "disable_prompt_fragment": False,
        "enable_compaction": True,
        "enable_runtime_events": True,
        "enable_session_index": True,
        "enable_runtime_tasks": True,
        "prompt_fragment_present": False,
    }
    if acknowledgements:
        payload["acknowledgements"] = dict(acknowledgements)
    return payload


def _catalog_preset_profile(preset: str) -> dict[str, Any]:
    return {
        "preset": preset,
        "preset_options": _catalog_preset_options(),
        "preset_snapshot_version": 1,
    }


def _runtime_event(
    sequence: int,
    session_id: str,
    runtime_session_id: str,
    kind: str,
    *,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "agent_id": None,
        "created_at": float(sequence),
        "event_id": f"rev-test-{sequence}",
        "iteration": None,
        "kind": kind,
        "parent_event_id": None,
        "payload": payload or {},
        "runtime_session_id": runtime_session_id,
        "sequence": sequence,
        "session_id": session_id,
        "turn_id": f"turn-{sequence}",
        "turn_index": sequence,
        "version": 1,
    }


def _message_entry(
    entry_id: str,
    session_id: str,
    role: str,
    content: Any,
    *,
    agent_id: str | None = None,
    created_at: float = 1.0,
    is_sidechain: bool = False,
    parent_entry_id: str | None = None,
    runtime_session_id: str | None = None,
) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "created_at": created_at,
        "cwd": None,
        "entry_id": entry_id,
        "is_sidechain": is_sidechain,
        "logical_parent_entry_id": None,
        "message": {"content": content, "role": role},
        "parent_entry_id": parent_entry_id,
        "runtime_session_id": runtime_session_id,
        "session_id": session_id,
        "type": "message",
        "version": None,
    }


def _write_workspace_profile(root: Path, text: str) -> None:
    profile_dir = root / ".raygent"
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "project.toml").write_text(text, encoding="utf-8")


def _write_workspace_skill(
    root: Path,
    name: str,
    frontmatter: str,
    body: str,
) -> None:
    skill_root = root / ".raygent" / "skills" / name
    skill_root.mkdir(parents=True, exist_ok=True)
    (skill_root / "SKILL.md").write_text(
        f"---\n{frontmatter}\n---\n\n{body}\n",
        encoding="utf-8",
    )


def _write_workspace_agent(root: Path, agent_type: str, description: str) -> None:
    agent_dir = root / ".raygent" / "agents"
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / f"{agent_type}.toml").write_text(
        f'description = "{description}"\nsystem_prompt = "Private agent prompt."\ntools = ["Read"]\n',
        encoding="utf-8",
    )


def _write_fake_mcp_server(root: Path) -> None:
    script = root / "fake_mcp_server.py"
    body = """#!__PYTHON__
import json
import sys


def read_message():
    line = sys.stdin.buffer.readline()
    if not line:
        return None
    return json.loads(line.decode("utf-8"))


def write_message(message):
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    sys.stdout.buffer.write(body + b"\\n")
    sys.stdout.buffer.flush()


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method")
    if "id" not in message:
        continue
    if method == "initialize":
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}})
    elif method == "tools/list":
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {"tools": [{"name": "search", "description": "Search fake data", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}}]}})
    elif method == "tools/call":
        args = message.get("params", {}).get("arguments", {})
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {"content": [{"type": "text", "text": "result:" + str(args.get("query", ""))}]}})
    else:
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {}})
"""
    script.write_text(body.replace("__PYTHON__", sys.executable), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def _write_failing_mcp_server(root: Path) -> None:
    script = root / "failing_mcp_server.py"
    body = """#!__PYTHON__
import json
import sys


def read_message():
    line = sys.stdin.buffer.readline()
    if not line:
        return None
    return json.loads(line.decode("utf-8"))


def write_message(message):
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    sys.stdout.buffer.write(body + b"\\n")
    sys.stdout.buffer.flush()


while True:
    message = read_message()
    if message is None:
        break
    if "id" not in message:
        continue
    if message.get("method") == "initialize":
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}})
    elif message.get("method") == "tools/list":
        write_message({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32000, "message": "failed at __ROOT__/secrets.env token=SECRET123"}})
    else:
        write_message({"jsonrpc": "2.0", "id": message["id"], "result": {}})
"""
    script.write_text(
        body.replace("__PYTHON__", sys.executable).replace("__ROOT__", str(root)),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
