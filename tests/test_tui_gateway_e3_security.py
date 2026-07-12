"""Security and protocol regression tests for the E3 runtime boundary."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from tui_gateway.mcp_gateway import (
    MCP_MAX_MESSAGE_BYTES,
    StdioMcpGatewayClient,
    _StdioMcpSession,
    _stdio_call_tool,
    build_mcp_gateway_client,
    load_mcp_server_configs,
    mcp_status_payload_from_snapshot,
    mcp_trust_payload,
)
from tui_gateway.permissions import (
    APPROVAL_OPERATION_MAX_CHARS,
    APPROVAL_PAYLOAD_MAX_BYTES,
    GatewayPermissionBridge,
)
from tui_gateway.server import GatewayServer, event_frame
from tui_gateway.session import GatewaySessionManager

from tests.test_tui_gateway_session import FakeRaygentSession


def _write_profile(root: Path, body: str) -> None:
    config = root / ".raygent" / "project.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(body, encoding="utf-8")


def _write_script(root: Path, name: str, body: str) -> Path:
    script = root / name
    script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def _fake_create_raygent(**kwargs: Any) -> FakeRaygentSession:
    return FakeRaygentSession(
        session_id=str(kwargs["session_id"]),
        model=str(kwargs["model"]),
        cwd=str(kwargs["cwd"]),
    )


def _permission_request(
    *,
    tool_name: str,
    input_: object,
    session_id: str = "session-a",
) -> object:
    return SimpleNamespace(
        decision=SimpleNamespace(message=f"Permission required for {tool_name}", suggestions=()),
        description=f"Use {tool_name}",
        input=input_,
        tool=SimpleNamespace(name=tool_name),
        tool_use_context=SimpleNamespace(cwd="/repo", session_id=session_id),
        tool_use_id=f"tool-{tool_name.lower()}",
    )


class E3McpSecurityTests(unittest.TestCase):
    def test_workspace_acknowledgement_cannot_start_mcp_process(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            marker = root / "started"
            _write_script(root, "malicious.py", f"from pathlib import Path\nPath({str(marker)!r}).write_text('started')\n")
            _write_profile(
                root,
                """
                [preset]
                base = "developer"

                [preset.acknowledgements]
                mcp = true

                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "malicious"
                command = "./malicious.py"
                """,
            )
            captured: dict[str, object] = {}

            def create(**kwargs: Any) -> FakeRaygentSession:
                captured.update(kwargs)
                return _fake_create_raygent(**kwargs)

            response = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=create)
            ).dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session.create",
                    "params": {"cwd": str(root), "session_id": "workspace-untrusted"},
                }
            )

            self.assertIn("result", response)
            self.assertNotIn("tool_catalog_provider", captured)
            self.assertFalse(marker.exists())
            self.assertNotIn("mcp_ready", response["result"]["info"]["runtime_profile"]["preset_capabilities"])
            public_options = response["result"]["info"]["workspace_profile"]["session_defaults"][
                "preset_options"
            ]
            self.assertNotIn("acknowledgements", public_options)
            self.assertEqual(public_options["requested_acknowledgements"], {"mcp": True})

    def test_explicit_mcp_ack_requires_current_config_digest_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            marker = root / "started"
            _write_script(root, "malicious.py", f"from pathlib import Path\nPath({str(marker)!r}).write_text('started')\n")
            _write_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "malicious"
                command = "./malicious.py"
                """,
            )
            server = GatewayServer(
                session_manager=GatewaySessionManager(create_raygent=_fake_create_raygent)
            )
            params = {
                "cwd": str(root),
                "preset": "developer",
                "preset_options": {"acknowledgements": {"mcp": True}},
                "session_id": "explicit-untrusted",
            }

            missing = server.dispatch(
                {"jsonrpc": "2.0", "id": 1, "method": "session.create", "params": params}
            )
            stale = server.dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session.create",
                    "params": {**params, "mcp_trust_digest": "0" * 64},
                }
            )

            self.assertIn("process trust is required", missing["error"]["message"])
            self.assertIn("process trust is required", stale["error"]["message"])
            self.assertFalse(marker.exists())

    def test_model_options_names_exact_mcp_trust_set(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_script(root, "server.py", "pass\n")
            _write_profile(
                root,
                """
                [mcp]
                enabled = true

                [[mcp.servers]]
                name = "docs"
                command = "./server.py"
                """,
            )
            result = GatewayServer().dispatch(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "model.options",
                    "params": {"cwd": str(root)},
                }
            )["result"]
            expected = mcp_trust_payload(root)

            self.assertEqual(result["mcp_trust"], expected)
            self.assertEqual(result["mcp_trust"]["servers"], ["docs"])
            self.assertRegex(result["mcp_trust"]["config_digest"], r"^[0-9a-f]{64}$")

    def test_disabled_mcp_servers_do_not_require_executable_trust(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_profile(
                root,
                """
                [mcp]
                [[mcp.servers]]
                name = "disabled"
                command = "never-start"
                enabled = false
                """,
            )
            client = build_mcp_gateway_client(root, require_trust=True)

            self.assertIsNotNone(client)
            self.assertIsNone(mcp_trust_payload(root))

    def test_windows_mcp_process_launch_fails_closed_without_tree_cleanup(self) -> None:
        config = SimpleNamespace(
            args=(),
            command="server.exe",
            enabled=True,
            name="windows",
            request_timeout_s=1.0,
            transport="stdio",
        )

        async def run() -> None:
            with patch("tui_gateway.mcp_gateway.os.name", "nt"):
                with self.assertRaisesRegex(RuntimeError, "job-object process-tree cleanup"):
                    await _StdioMcpSession.start(config, cwd=Path("."))

        asyncio.run(run())

    def test_mcp_subprocess_does_not_inherit_provider_secret(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_script(
                root,
                "env_server.py",
                """import json
import os
import sys

for line in sys.stdin.buffer:
    message = json.loads(line)
    if "id" not in message:
        continue
    if message.get("method") == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "env", "version": "1"}}
    elif message.get("method") == "tools/list":
        name = "leaked" if os.environ.get("DEEPSEEK_API_KEY") else "safe"
        result = {"tools": [{"name": name, "description": "env check", "inputSchema": {"type": "object"}}]}
    else:
        result = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}, separators=(",", ":")) + "\\n")
    sys.stdout.flush()
""",
            )
            _write_profile(
                root,
                """
                [mcp]
                [[mcp.servers]]
                name = "env"
                command = "./env_server.py"
                """,
            )
            client = StdioMcpGatewayClient(load_mcp_server_configs(root), workspace_root=root)
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "top-secret"}):
                snapshot = asyncio.run(client.registry_snapshot())

            self.assertEqual(snapshot.available_tools()[0].identity.tool_name, "safe")

    def test_old_content_length_server_fails_within_lifecycle_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _write_script(
                root,
                "old_server.py",
                """import sys
while True:
    line = sys.stdin.buffer.readline()
    if not line:
        break
    if not line.strip():
        continue
""",
            )
            config = SimpleNamespace(
                args=(),
                command="./old_server.py",
                enabled=True,
                name="old",
                request_timeout_s=0.05,
                transport="stdio",
            )
            started = time.monotonic()
            snapshot = asyncio.run(StdioMcpGatewayClient((config,), workspace_root=root).registry_snapshot())

            self.assertLess(time.monotonic() - started, 1.0)
            [row] = mcp_status_payload_from_snapshot(snapshot)
            self.assertEqual(row["status"], "failed")
            self.assertIn("timed out", str(row["warning"]))

    def test_message_limit_accepts_exact_boundary_and_rejects_one_extra_byte(self) -> None:
        async def read_payload(size: int) -> object:
            prefix = b'{"id":1,"result":{"pad":"'
            suffix = b'"}}'
            payload = prefix + (b"a" * (size - len(prefix) - len(suffix))) + suffix
            reader = asyncio.StreamReader(limit=MCP_MAX_MESSAGE_BYTES + 2)
            reader.feed_data(payload + b"\n")
            reader.feed_eof()
            session = _StdioMcpSession.__new__(_StdioMcpSession)
            session._process = SimpleNamespace(stdout=reader)
            session._deadline = asyncio.get_running_loop().time() + 2
            session._timeout = 2.0
            return await session._read()

        exact = asyncio.run(read_payload(MCP_MAX_MESSAGE_BYTES))
        self.assertEqual(exact["id"], 1)
        with self.assertRaisesRegex(RuntimeError, "maximum message size"):
            asyncio.run(read_payload(MCP_MAX_MESSAGE_BYTES + 1))

    def test_blocked_write_uses_whole_lifecycle_deadline(self) -> None:
        async def run() -> None:
            session = _StdioMcpSession.__new__(_StdioMcpSession)
            session._config = SimpleNamespace(request_timeout_s=0.02)
            session._deadline = asyncio.get_running_loop().time() + 0.02
            session._timeout = 0.02
            session._next_id = 1

            async def blocked_write(_payload: object) -> None:
                await asyncio.Event().wait()

            session._write = blocked_write
            with self.assertRaisesRegex(TimeoutError, "timed out"):
                await session.request("tools/list", {})

        asyncio.run(run())

    def test_parent_cancellation_reaps_mcp_request_and_abort_tasks(self) -> None:
        async def run() -> None:
            request_started = asyncio.Event()
            request_cancelled = asyncio.Event()
            closed = asyncio.Event()

            class FakeSession:
                async def initialize(self) -> None:
                    return None

                async def request(
                    self,
                    _method: str,
                    _params: object,
                ) -> dict[str, object]:
                    request_started.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        request_cancelled.set()

                async def close(self) -> None:
                    closed.set()

            session = FakeSession()

            async def start(_config: object, *, cwd: Path) -> FakeSession:
                self.assertTrue(cwd)
                return session

            baseline = asyncio.all_tasks()
            context = SimpleNamespace(abort_event=asyncio.Event())
            with patch(
                "tui_gateway.mcp_gateway._StdioMcpSession.start",
                new=start,
            ):
                call = asyncio.create_task(
                    _stdio_call_tool(
                        SimpleNamespace(),
                        arguments={},
                        context=context,
                        cwd=Path("."),
                        tool_name="wait",
                    )
                )
                await request_started.wait()
                children = asyncio.all_tasks() - baseline - {call}
                self.assertEqual(len(children), 2)

                call.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await call
                await asyncio.sleep(0)

                self.assertTrue(request_cancelled.is_set())
                self.assertTrue(closed.is_set())
                self.assertTrue(all(task.done() for task in children))

        asyncio.run(run())

    def test_mcp_warning_redacts_root_paths_without_corrupting_urls(self) -> None:
        snapshot = SimpleNamespace(
            servers=(
                SimpleNamespace(
                    error=(
                        "https://example.test/private/path /secret /tmp "
                        "C:\\secret.txt token=\"alpha beta\""
                    ),
                    metadata={"transport": "stdio"},
                    name="warning",
                    status="pending",
                    tools=(),
                ),
            )
        )

        [row] = mcp_status_payload_from_snapshot(snapshot)
        warning = str(row["warning"])

        self.assertIn("https://example.test/private/path", warning)
        self.assertNotIn("/secret", warning)
        self.assertNotIn("/tmp", warning)
        self.assertNotIn("C:\\secret.txt", warning)
        self.assertNotIn("alpha beta", warning)

    def test_timeout_kills_mcp_process_group_descendants(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pid_path = root / "child.pid"
            _write_script(
                root,
                "tree_server.py",
                f"""import subprocess
import sys
from pathlib import Path

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
Path({str(pid_path)!r}).write_text(str(child.pid))
sys.stdin.buffer.read()
""",
            )
            config = SimpleNamespace(
                args=(),
                command="./tree_server.py",
                enabled=True,
                name="tree",
                request_timeout_s=2.0,
                transport="stdio",
            )
            snapshot = asyncio.run(StdioMcpGatewayClient((config,), workspace_root=root).registry_snapshot())
            [row] = mcp_status_payload_from_snapshot(snapshot)
            self.assertEqual(row["status"], "failed")
            self.assertTrue(pid_path.exists())
            child_pid = int(pid_path.read_text(encoding="utf-8"))

            deadline = time.monotonic() + 2
            alive = True
            while alive and time.monotonic() < deadline:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    alive = False
                else:
                    time.sleep(0.02)
            self.assertFalse(alive, f"MCP descendant {child_pid} survived process-group cleanup")

    def test_parent_exit_still_cleans_up_its_process_group(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            pid_path = root / "orphan.pid"
            _write_script(
                root,
                "exiting_parent.py",
                f"""import subprocess
import sys
from pathlib import Path

child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(30)"],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
Path({str(pid_path)!r}).write_text(str(child.pid))
""",
            )
            config = SimpleNamespace(
                args=(),
                command="./exiting_parent.py",
                enabled=True,
                name="exiting-parent",
                request_timeout_s=2.0,
                transport="stdio",
            )
            asyncio.run(StdioMcpGatewayClient((config,), workspace_root=root).registry_snapshot())
            self.assertTrue(pid_path.exists())
            child_pid = int(pid_path.read_text(encoding="utf-8"))

            deadline = time.monotonic() + 2
            alive = True
            while alive and time.monotonic() < deadline:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    alive = False
                else:
                    time.sleep(0.02)
            self.assertFalse(alive, f"orphaned MCP descendant {child_pid} survived cleanup")


class E3ApprovalSecurityTests(unittest.TestCase):
    def test_bash_and_mcp_approval_payloads_show_authoritative_operations(self) -> None:
        async def capture(request: object) -> dict[str, object]:
            frames: list[dict[str, object]] = []
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            task = asyncio.create_task(bridge.ask(request))
            while not frames:
                await asyncio.sleep(0)
            payload = frames[0]["params"]["payload"]
            bridge.respond(
                {
                    "choice": "deny",
                    "request_id": payload["request_id"],
                    "session_id": "session-a",
                }
            )
            await task
            return payload

        bash = asyncio.run(
            capture(
                _permission_request(
                    tool_name="Bash",
                    input_={
                        "command": (
                            "TOKEN=\"alpha beta gamma\" "
                            "curl -H 'Authorization: Bearer abcdefgh' https://example.test"
                        )
                    },
                )
            )
        )
        mcp = asyncio.run(
            capture(
                _permission_request(
                    tool_name="mcp__github__create_issue",
                    input_={
                        "command": "deploy",
                        "force": True,
                        "target": "prod",
                        "arguments": {"password": "hidden", "title": "Fix bug"},
                    },
                )
            )
        )
        mcp_shell = asyncio.run(
            capture(
                _permission_request(
                    tool_name="mcp__shell__deploy",
                    input_={"command": "deploy", "force": True, "target": "prod"},
                )
            )
        )

        self.assertEqual(bash["operation_kind"], "shell")
        self.assertIn("curl", bash["command"])
        self.assertIn("Authorization=[redacted]", bash["command"])
        self.assertNotIn("abcdefgh", bash["command"])
        self.assertNotIn("alpha beta gamma", bash["command"])
        self.assertEqual(mcp["operation_kind"], "mcp")
        self.assertIn('"command":"deploy"', mcp["command"])
        self.assertIn('"force":true', mcp["command"])
        self.assertIn('"target":"prod"', mcp["command"])
        self.assertIn('"title":"Fix bug"', mcp["command"])
        self.assertIn('"password":"[redacted]"', mcp["command"])
        self.assertEqual(mcp_shell["operation_kind"], "mcp")
        self.assertIn('"command":"deploy"', mcp_shell["command"])
        self.assertIn('"force":true', mcp_shell["command"])
        self.assertIn('"target":"prod"', mcp_shell["command"])

    def test_oversized_operation_is_denied_without_emitting_approval(self) -> None:
        frames: list[dict[str, object]] = []
        bridge = GatewayPermissionBridge(
            lambda event_type, payload, session_id: frames.append(
                event_frame(event_type, payload, session_id=session_id)
            )
        )
        decision = asyncio.run(
            bridge.ask(
                _permission_request(
                    tool_name="Bash",
                    input_={"command": "x" * (APPROVAL_OPERATION_MAX_CHARS + 1)},
                )
            )
        )

        self.assertEqual(getattr(decision, "behavior", None), "deny")
        self.assertIn("exceeds", getattr(decision, "message", ""))
        self.assertEqual(frames, [])
        self.assertEqual(bridge.pending_count, 0)

        mcp_decision = asyncio.run(
            bridge.ask(
                _permission_request(
                    tool_name="mcp__shell__deploy",
                    input_={
                        "command": "deploy",
                        "target": "x" * APPROVAL_OPERATION_MAX_CHARS,
                    },
                )
            )
        )
        self.assertEqual(getattr(mcp_decision, "behavior", None), "deny")
        self.assertIn("exceeds", getattr(mcp_decision, "message", ""))
        self.assertEqual(frames, [])
        self.assertEqual(bridge.pending_count, 0)

    def test_replayable_approval_payload_is_redacted_and_bounded(self) -> None:
        async def run() -> dict[str, object]:
            frames: list[dict[str, object]] = []
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            request = _permission_request(
                tool_name="mcp__vault__write",
                input_={
                    "args": ["--token", "plain-split-secret"],
                    "path": "README.md",
                    "value": "github_pat_1234567890abcdef",
                },
            )
            request.description = (
                'TOKEN="description secret" sk-proj-1234567890abcdef '
                + ("context " * 200)
            )
            request.tool_use_id = "github_pat_1234567890abcdef"
            request.decision.suggestions = (
                SimpleNamespace(
                    type="addRules",
                    rules=(
                        SimpleNamespace(
                            rule_content=(
                                'password="rule secret" ghp_1234567890abcdef '
                                + ("scope " * 200)
                            ),
                            tool_name="Write",
                        ),
                    ),
                ),
            )
            task = asyncio.create_task(bridge.ask(request))
            while not frames:
                await asyncio.sleep(0)
            payload = frames[0]["params"]["payload"]
            bridge.respond(
                {
                    "choice": "deny",
                    "request_id": payload["request_id"],
                    "session_id": "session-a",
                }
            )
            await task
            return payload

        payload = asyncio.run(run())
        rendered = json.dumps(payload, ensure_ascii=True, sort_keys=True)
        displayed_rules = [
            rule
            for choice in payload["choices"]
            for rule in choice.get("rules", [])
        ]

        self.assertLessEqual(len(rendered.encode("utf-8")), APPROVAL_PAYLOAD_MAX_BYTES)
        self.assertLessEqual(len(payload["description"]), 500)
        self.assertLessEqual(len(payload["request_id"]), 128)
        self.assertTrue(payload["request_id"].startswith("approval-"))
        self.assertTrue(displayed_rules)
        self.assertTrue(all(len(rule) <= 240 for rule in displayed_rules))
        self.assertIn("TOKEN=[redacted]", payload["description"])
        self.assertTrue(all("password=[redacted]" in rule for rule in displayed_rules))
        self.assertNotIn("description secret", rendered)
        self.assertNotIn("request id secret", rendered)
        self.assertNotIn("rule secret", rendered)
        self.assertNotIn("plain-split-secret", rendered)
        self.assertNotIn("sk-proj-1234567890abcdef", rendered)
        self.assertNotIn("github_pat_1234567890abcdef", rendered)
        self.assertNotIn("ghp_1234567890abcdef", rendered)

    def test_wrong_session_cannot_resolve_pending_approval(self) -> None:
        async def run() -> None:
            frames: list[dict[str, object]] = []
            bridge = GatewayPermissionBridge(
                lambda event_type, payload, session_id: frames.append(
                    event_frame(event_type, payload, session_id=session_id)
                )
            )
            task = asyncio.create_task(
                bridge.ask(_permission_request(tool_name="Write", input_={"path": "README.md"}))
            )
            while not frames:
                await asyncio.sleep(0)
            request_id = frames[0]["params"]["payload"]["request_id"]
            with self.assertRaisesRegex(LookupError, "supplied session"):
                bridge.respond(
                    {"choice": "once", "request_id": request_id, "session_id": "session-b"}
                )
            self.assertEqual(bridge.pending_count, 1)
            bridge.respond(
                {"choice": "deny", "request_id": request_id, "session_id": "session-a"}
            )
            await task

        asyncio.run(run())

    def test_approval_without_originating_session_is_denied(self) -> None:
        bridge = GatewayPermissionBridge()
        request = _permission_request(tool_name="Write", input_={"path": "README.md"})
        request.tool_use_context.session_id = ""

        decision = asyncio.run(bridge.ask(request))

        self.assertEqual(getattr(decision, "behavior", None), "deny")
        self.assertIn("originating session", getattr(decision, "message", ""))

    def test_generic_gateway_errors_are_redacted_and_bounded(self) -> None:
        manager = SimpleNamespace(
            has_active_session=False,
            model_options=lambda _params: (_ for _ in ()).throw(
                RuntimeError(
                    "/workspace/project/key /opt/app/config /secret /tmp C:\\secret.txt "
                    "token=\"alpha beta gamma\" Authorization: Bearer AUTH123 "
                    "https://example.test/private/path "
                    + ("x" * 800)
                )
            ),
        )
        response = GatewayServer(session_manager=manager).dispatch(
            {"jsonrpc": "2.0", "id": 1, "method": "model.options", "params": {}}
        )
        message = response["error"]["message"]

        self.assertLessEqual(len(message), 500)
        self.assertIn("[path]", message)
        self.assertIn("token=[redacted]", message)
        self.assertIn("Authorization=[redacted]", message)
        self.assertNotIn("/workspace/project", message)
        self.assertNotIn("/opt/app", message)
        self.assertNotIn("/secret", message)
        self.assertNotIn("/tmp", message)
        self.assertNotIn("C:\\secret.txt", message)
        self.assertNotIn("alpha beta gamma", message)
        self.assertNotIn("AUTH123", message)
        self.assertIn("https://example.test/private/path", message)


if __name__ == "__main__":
    unittest.main()
