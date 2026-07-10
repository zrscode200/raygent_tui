from __future__ import annotations

import asyncio
import os
import unittest
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow
from raygent_tui.adapters.sdk import create_raygent_sdk_session
from examples.live_sdk_fake_provider import build_provider

try:
    from raygent_harness.core.messages import (
        assistant_message,
        model_response_from_message_param,
    )
    from raygent_harness.core.model_provider import classify_exception_by_name
    from raygent_harness.core.model_types import (
        ModelInfo,
        ModelRequest,
        ModelResolveContext,
        ModelResponse,
        ModelStreamEvent,
        ProviderError,
        TokenCountRequest,
    )
    from raygent_harness.sdk import RaygentRunCallbacks
    from raygent_harness.services.state_paths import task_output_state_dir
except ModuleNotFoundError as exc:  # pragma: no cover - depends on optional group
    if exc.name != "raygent_harness" and not (
        exc.name is not None and exc.name.startswith("raygent_harness.")
    ):
        raise
    RAYGENT_IMPORT_ERROR: ModuleNotFoundError | None = exc
else:
    RAYGENT_IMPORT_ERROR = None


@dataclass
class StaticModelProvider:
    async def complete(self, request: "ModelRequest") -> "ModelResponse":
        return model_response_from_message_param(
            assistant_message(
                f"Hello from Raygent SDK. I saw {len(request.messages)} message(s)."
            )
        )

    def stream(self, request: "ModelRequest") -> "AsyncIterator[ModelStreamEvent]":
        _ = request
        return self._empty_stream()

    async def _empty_stream(self) -> "AsyncIterator[ModelStreamEvent]":
        if False:
            yield  # pragma: no cover

    async def count_tokens(self, request: "TokenCountRequest") -> int:
        return sum(
            len(str(message.provider_payload or message.message))
            for message in request.messages
        )

    def resolve_model(self, requested: str, context: "ModelResolveContext") -> str:
        _ = context
        return requested

    def model_info(self, model: str) -> "ModelInfo":
        return ModelInfo(
            model=model,
            context_window=128_000,
            max_output_tokens_default=4096,
        )

    def classify_error(self, error: BaseException) -> "ProviderError":
        return classify_exception_by_name(error)


@unittest.skipIf(
    RAYGENT_IMPORT_ERROR is not None,
    "install optional sdk-smoke group to run real Raygent SDK integration tests",
)
class RaygentSDKIntegrationTests(unittest.TestCase):
    def test_example_fake_provider_contract_methods_use_raygent_types(self) -> None:
        provider = build_provider()

        info = provider.model_info("demo-model")
        classified = provider.classify_error(RuntimeError("boom"))

        self.assertIsInstance(info, ModelInfo)
        self.assertEqual(info.model, "demo-model")
        self.assertIsInstance(classified, ProviderError)

    def test_real_raygent_sdk_stream_maps_into_operator_session(self) -> None:
        async def run() -> None:
            seen_messages: list[str] = []

            with (
                TemporaryDirectory() as tmp_dir,
                TemporaryDirectory() as state_dir,
                patch.dict(os.environ, {"RAYGENT_STATE_DIR": state_dir}),
            ):
                attached = create_raygent_sdk_session(
                    provider=StaticModelProvider(),
                    model="demo-model",
                    cwd=tmp_dir,
                    session_id="rtui-smoke",
                    tools="none",
                    context="none",
                )

                adapter = await attached.run_prompt(
                    "Say hello.",
                    callbacks=RaygentRunCallbacks(
                        on_message=lambda message: seen_messages.append(
                            type(message).__name__
                        )
                    ),
                )

                self.assertEqual(attached.session_id, "rtui-smoke")
                self.assertEqual(
                    attached.output_dir,
                    task_output_state_dir(tmp_dir),
                )
                self.assertIsNone(attached.transcript_path)

                operator_session = adapter.get_session("rtui-smoke")
                self.assertEqual(
                    [event.kind for event in operator_session.timeline],
                    ["runtime_event", "message.assistant", "runtime.terminal"],
                )
                self.assertIn(
                    "Hello from Raygent SDK",
                    operator_session.timeline[1].detail,
                )
                self.assertIn(
                    "Hello from Raygent SDK",
                    operator_session.timeline[2].detail,
                )
                self.assertIn("usage input=", operator_session.timeline[2].detail)
                self.assertIn("SDKSystemInit", seen_messages)
                self.assertIn("SDKAssistantMessage", seen_messages)
                self.assertIn("SDKResult", seen_messages)
                self.assertTrue(
                    await attached.close(drain_memory_extractions_timeout_s=0.1)
                )

        asyncio.run(run())

    def test_permission_responder_installs_operator_flow_on_real_session(self) -> None:
        async def run() -> None:
            async def responder(_summary: object, _request: object) -> object:
                raise AssertionError("permission responder should not be called")

            with TemporaryDirectory() as tmp_dir:
                attached = create_raygent_sdk_session(
                    provider=StaticModelProvider(),
                    model="demo-model",
                    cwd=tmp_dir,
                    session_id="rtui-permissions",
                    tools="none",
                    context="none",
                    permission_responder=responder,
                )

                self.assertIsInstance(
                    attached.permission_flow,
                    OperatorPermissionDecisionFlow,
                )
                self.assertIs(
                    attached.session.deps.permission_handler,
                    attached.permission_flow,
                )
                self.assertTrue(
                    await attached.close(drain_memory_extractions_timeout_s=0.1)
                )

        asyncio.run(run())

    def test_example_fake_provider_runs_with_real_raygent_sdk(self) -> None:
        async def run() -> None:
            with TemporaryDirectory() as tmp_dir:
                attached = create_raygent_sdk_session(
                    provider=build_provider(),
                    model="demo-model",
                    cwd=tmp_dir,
                    session_id="rtui-example-provider",
                    tools="none",
                    context="none",
                )

                adapter = await attached.run_prompt("Say hello.")

                operator_session = adapter.get_session("rtui-example-provider")
                self.assertIn(
                    "Hello from the no-network fake provider",
                    operator_session.timeline[1].detail,
                )
                self.assertTrue(
                    await attached.close(drain_memory_extractions_timeout_s=0.1)
                )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
