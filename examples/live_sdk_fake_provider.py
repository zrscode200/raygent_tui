"""No-network provider for local `raygent-tui live-sdk` smoke runs.

Usage from the repo root after installing the optional local Raygent SDK group:

    .venv/bin/python -m raygent_tui live-sdk \
      --provider examples.live_sdk_fake_provider:build_provider \
      --model demo-model \
      --prompt "Say hello" \
      --cwd . \
      --tools none \
      --context none

The provider imports Raygent model types only when Raygent calls a method, so
the module itself remains importable before the optional SDK dependency is
installed. It does not use network clients, credentials, or provider SDKs.
"""

from __future__ import annotations


class StaticFakeProvider:
    """Small Raygent ModelProvider-shaped fake with deterministic replies."""

    def __init__(self, reply_prefix: str = "Hello from the no-network fake provider") -> None:
        self.reply_prefix = reply_prefix

    async def complete(self, request: object) -> object:
        from raygent_harness.core.messages import (
            assistant_message,
            model_response_from_message_param,
        )

        message_count = len(getattr(request, "messages", ()))
        return model_response_from_message_param(
            assistant_message(f"{self.reply_prefix}. I saw {message_count} message(s).")
        )

    def stream(self, request: object) -> object:
        _ = request
        return self._empty_stream()

    async def _empty_stream(self) -> object:
        if False:
            yield None  # pragma: no cover

    async def count_tokens(self, request: object) -> int:
        total = 0
        for message in getattr(request, "messages", ()):
            total += len(str(getattr(message, "provider_payload", None) or message))
        return total

    def resolve_model(self, requested: str, context: object) -> str:
        _ = context
        return requested

    def model_info(self, model: str) -> object:
        from raygent_harness.core.model_types import ModelInfo

        return ModelInfo(
            model=model,
            context_window=128_000,
            max_output_tokens_default=4096,
        )

    def classify_error(self, error: BaseException) -> object:
        from raygent_harness.core.model_provider import classify_exception_by_name

        return classify_exception_by_name(error)


def build_provider() -> StaticFakeProvider:
    return StaticFakeProvider()


provider = StaticFakeProvider()
