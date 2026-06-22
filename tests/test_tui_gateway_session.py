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
    ) -> None:
        self.session_id = session_id
        self.config = FakeConfig(model=model, cwd=cwd)
        self.assistant_text = assistant_text
        self.failure = failure
        self.prompts: list[str] = []
        self.aborted = False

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
