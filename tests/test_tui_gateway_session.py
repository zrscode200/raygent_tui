"""RTUIH-001A gateway session lifecycle tests."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tui_gateway.server import GatewayServer
from tui_gateway.session import GatewaySessionManager, StaticGatewayProvider


@dataclass
class FakeConfig:
    model: str
    cwd: str


class FakeRaygentSession:
    def __init__(
        self,
        *,
        session_id: str,
        model: str,
        cwd: str,
        assistant_text: str | None = None,
        failure: BaseException | None = None,
        close_failure: BaseException | None = None,
    ) -> None:
        self.session_id = session_id
        self.config = FakeConfig(model=model, cwd=cwd)
        self.assistant_text = assistant_text
        self.failure = failure
        self.close_failure = close_failure
        self.prompts: list[str] = []
        self.aborted = False
        self.closed = False

    async def run_until_result(self, prompt: str, *, callbacks: object | None = None) -> object:
        self.prompts.append(prompt)
        if self.failure is not None:
            raise self.failure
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

        @dataclass(frozen=True)
        class Result:
            type: str = "result"
            subtype: str = "success"
            result: str = "fake result"

        return Result()

    def abort(self) -> None:
        self.aborted = True

    def close(self) -> None:
        if self.close_failure is not None:
            raise self.close_failure
        self.closed = True


class GatewaySessionLifecycleTests(unittest.TestCase):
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
        [item] = active_list["result"]["sessions"]
        self.assertEqual(item["id"], "session-two-turns")
        self.assertEqual(item["message_count"], 4)
        self.assertTrue(item["current"])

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

        display = full_config["result"]["config"]["display"]
        self.assertFalse(display["tui_auto_resume_recent"])
        self.assertFalse(display["tui_agents_nudge"])
        self.assertTrue(display["streaming"])
        self.assertEqual(catalog["result"]["pairs"], [])
        self.assertEqual(catalog["result"]["categories"], [])
        self.assertEqual(dropped["result"], {"matched": False})
        self.assertEqual(resized["result"], {"ok": True})
        self.assertEqual(mtime["result"], {"mtime": 0})
        self.assertEqual(indicator["result"], {"display": "dots", "value": "dots"})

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
        self.assertEqual(
            [frame["params"]["type"] for frame in frames],
            ["session.info", "status.update", "error", "status.update"],
        )
        self.assertEqual(frames[2]["params"]["payload"]["message"], "provider failed")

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

        self.assertEqual(create_response["result"]["session_id"], "real-fake-session")
        self.assertEqual(prompt_response["result"]["ok"], True)
        self.assertEqual(prompt_response["result"]["subtype"], "success")
        self.assertIn("Raygent gateway session is connected", prompt_response["result"]["result"])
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


if __name__ == "__main__":
    unittest.main()
