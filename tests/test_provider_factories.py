from __future__ import annotations

import asyncio
import importlib
import importlib.util
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from raygent_tui.providers.common import (
    ProviderCredentialError,
    ProviderDependencyError,
    api_key_configured,
    dotenv_value,
    optional_import,
    require_api_key,
)

RAYGENT_AVAILABLE = importlib.util.find_spec("raygent_harness") is not None


class _FakeResponses:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {"id": "resp-test", "output": []}


class _FakeOpenAIClient:
    def __init__(self) -> None:
        self.responses = _FakeResponses()


class _FakeMessages:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {"id": "msg-test", "content": []}


class _FakeAnthropicClient:
    def __init__(self) -> None:
        self.messages = _FakeMessages()


class _FakeClientFactory:
    def __init__(self, client: object) -> None:
        self.client = client
        self.calls: list[dict[str, object]] = []

    def __call__(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return self.client


def _transport_request(body: dict[str, object]) -> object:
    return SimpleNamespace(prepared_request=SimpleNamespace(body=body))


class ProviderFactoryTests(unittest.TestCase):
    def test_provider_modules_import_without_vendor_sdk_imports(self) -> None:
        module_names = (
            "raygent_tui.providers.openai",
            "raygent_tui.providers.anthropic",
            "raygent_tui.providers.deepseek",
        )
        for module_name in module_names:
            sys.modules.pop(module_name, None)

        with patch(
            "raygent_tui.providers.common.import_module",
            side_effect=AssertionError("vendor SDK import should be lazy"),
        ):
            for module_name in module_names:
                importlib.import_module(module_name)

    def test_require_api_key_accepts_explicit_or_environment_value(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": "env-key"}, clear=True):
            self.assertEqual(
                require_api_key(
                    None,
                    env_var="OPENAI_API_KEY",
                    provider_label="OpenAI",
                ),
                "env-key",
            )
            self.assertEqual(
                require_api_key(
                    "explicit-key",
                    env_var="OPENAI_API_KEY",
                    provider_label="OpenAI",
                ),
                "explicit-key",
            )

    def test_require_api_key_accepts_local_dotenv_value(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "\n".join(
                    (
                        "# local provider credentials",
                        "DEEPSEEK_API_KEY='dotenv-key'",
                        "OPENAI_API_KEY=openai-dotenv # inline comment",
                    )
                ),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp_dir),
                ):
                    self.assertEqual(dotenv_value("DEEPSEEK_API_KEY"), "dotenv-key")
                    self.assertEqual(
                        require_api_key(
                            None,
                            env_var="OPENAI_API_KEY",
                            provider_label="OpenAI",
                        ),
                        "openai-dotenv",
                    )

    def test_api_key_configured_checks_env_or_dotenv_without_returning_value(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "DEEPSEEK_API_KEY='dotenv-key'\nEMPTY_KEY=\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp_dir),
                ):
                    self.assertTrue(api_key_configured("DEEPSEEK_API_KEY"))
                    self.assertFalse(api_key_configured("EMPTY_KEY"))
                    self.assertFalse(api_key_configured("MISSING_KEY"))

            with patch.dict(os.environ, {"OPENAI_API_KEY": "env-key"}, clear=True):
                self.assertTrue(api_key_configured("OPENAI_API_KEY"))

    def test_require_api_key_reports_missing_credential(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp_dir),
                ):
                    with self.assertRaisesRegex(
                        ProviderCredentialError,
                        "OpenAI provider requires api_key, OPENAI_API_KEY, or .env",
                    ):
                        require_api_key(
                            None,
                            env_var="OPENAI_API_KEY",
                            provider_label="OpenAI",
                        )

    def test_optional_import_reports_missing_top_level_dependency(self) -> None:
        missing = ModuleNotFoundError("No module named 'openai'", name="openai")
        with patch(
            "raygent_tui.providers.common.import_module",
            side_effect=missing,
        ):
            with self.assertRaisesRegex(
                ProviderDependencyError,
                "Install optional dependency 'openai'",
            ):
                optional_import("openai", package_name="openai")

    def test_optional_import_reraises_nested_import_failures(self) -> None:
        missing = ModuleNotFoundError("No module named 'httpx'", name="httpx")
        with patch(
            "raygent_tui.providers.common.import_module",
            side_effect=missing,
        ):
            with self.assertRaises(ModuleNotFoundError):
                optional_import("openai", package_name="openai")

    @unittest.skipUnless(
        RAYGENT_AVAILABLE,
        "install optional sdk-smoke group to run provider factory tests",
    )
    def test_openai_transport_calls_responses_create_without_streaming(self) -> None:
        from raygent_tui.providers.openai import OpenAIResponsesTransport

        client = _FakeOpenAIClient()

        async def run() -> None:
            result = await OpenAIResponsesTransport(client).complete(
                _transport_request({"model": "gpt-5.5", "input": "hi"})
            )
            self.assertEqual(result["id"], "resp-test")
            self.assertEqual(
                client.responses.calls,
                [{"model": "gpt-5.5", "input": "hi", "stream": False}],
            )

        asyncio.run(run())

    @unittest.skipUnless(
        RAYGENT_AVAILABLE,
        "install optional sdk-smoke group to run provider factory tests",
    )
    def test_anthropic_transport_calls_messages_create_without_stream(self) -> None:
        from raygent_tui.providers.anthropic import AnthropicMessagesTransport

        client = _FakeAnthropicClient()

        async def run() -> None:
            result = await AnthropicMessagesTransport(client).complete(
                _transport_request(
                    {
                        "model": "claude-sonnet-4-6",
                        "messages": [],
                        "stream": True,
                    }
                )
            )
            self.assertEqual(result["id"], "msg-test")
            self.assertEqual(
                client.messages.calls,
                [{"model": "claude-sonnet-4-6", "messages": []}],
            )

        asyncio.run(run())

    @unittest.skipUnless(
        RAYGENT_AVAILABLE,
        "install optional sdk-smoke group to run provider factory tests",
    )
    def test_optional_provider_factories_build_model_provider_wrappers(self) -> None:
        from raygent_harness.core.model_types import ModelResolveContext
        from raygent_tui.providers import anthropic, deepseek, openai

        cases = (
            (
                openai.build_provider(client=_FakeOpenAIClient()),
                openai.DEFAULT_OPENAI_MODEL,
                "openai",
            ),
            (
                anthropic.build_provider(client=_FakeAnthropicClient()),
                anthropic.DEFAULT_ANTHROPIC_MODEL,
                "anthropic",
            ),
            (
                deepseek.build_provider(client=_FakeAnthropicClient()),
                deepseek.DEFAULT_DEEPSEEK_MODEL,
                "deepseek",
            ),
        )

        for provider, model, provider_id in cases:
            self.assertTrue(callable(getattr(provider, "stream", None)))
            self.assertEqual(
                provider.resolve_model(model, ModelResolveContext()),
                model,
            )
            self.assertEqual(provider.model_info(model).provider_id, provider_id)
            if provider_id == "deepseek":
                self.assertEqual(
                    provider.resolve_model(
                        deepseek.DEEPSEEK_PRO_MODEL,
                        ModelResolveContext(),
                    ),
                    deepseek.DEEPSEEK_PRO_MODEL,
                )
                self.assertEqual(
                    provider.model_info(deepseek.DEEPSEEK_PRO_MODEL).provider_id,
                    "deepseek",
                )

    @unittest.skipUnless(
        RAYGENT_AVAILABLE,
        "install optional sdk-smoke group to run provider factory tests",
    )
    def test_provider_factories_create_lazy_sdk_clients_from_env(self) -> None:
        from raygent_tui.providers import anthropic, deepseek, openai

        openai_factory = _FakeClientFactory(_FakeOpenAIClient())
        anthropic_factory = _FakeClientFactory(_FakeAnthropicClient())
        deepseek_factory = _FakeClientFactory(_FakeAnthropicClient())

        with patch.dict(os.environ, {"OPENAI_API_KEY": "openai-key"}, clear=True):
            with patch(
                "raygent_tui.providers.openai.optional_import",
                return_value=SimpleNamespace(AsyncOpenAI=openai_factory),
            ):
                openai.build_provider()
        self.assertEqual(openai_factory.calls, [{"api_key": "openai-key"}])

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "anthropic-key"}, clear=True):
            with patch(
                "raygent_tui.providers.anthropic.optional_import",
                return_value=SimpleNamespace(AsyncAnthropic=anthropic_factory),
            ):
                anthropic.build_provider()
        self.assertEqual(anthropic_factory.calls, [{"api_key": "anthropic-key"}])

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "deepseek-key"}, clear=True):
            with patch(
                "raygent_tui.providers.deepseek.optional_import",
                return_value=SimpleNamespace(AsyncAnthropic=deepseek_factory),
            ):
                deepseek.build_provider()
        self.assertEqual(
            deepseek_factory.calls,
            [
                {
                    "api_key": "deepseek-key",
                    "base_url": "https://api.deepseek.com/anthropic",
                }
            ],
        )

    @unittest.skipUnless(
        RAYGENT_AVAILABLE,
        "install optional sdk-smoke group to run provider factory tests",
    )
    def test_provider_factories_report_missing_credentials(self) -> None:
        from raygent_tui.providers import anthropic, deepseek, openai

        with TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {}, clear=True):
                with patch(
                    "raygent_tui.providers.common.Path.cwd",
                    return_value=Path(tmp_dir),
                ):
                    with patch(
                        "raygent_tui.providers.openai.optional_import",
                        return_value=SimpleNamespace(AsyncOpenAI=object),
                    ):
                        with self.assertRaisesRegex(
                            ProviderCredentialError,
                            "OPENAI_API_KEY",
                        ):
                            openai.build_provider()

                    with patch(
                        "raygent_tui.providers.anthropic.optional_import",
                        return_value=SimpleNamespace(AsyncAnthropic=object),
                    ):
                        with self.assertRaisesRegex(
                            ProviderCredentialError,
                            "ANTHROPIC_API_KEY",
                        ):
                            anthropic.build_provider()

                    with patch(
                        "raygent_tui.providers.deepseek.optional_import",
                        return_value=SimpleNamespace(AsyncAnthropic=object),
                    ):
                        with self.assertRaisesRegex(
                            ProviderCredentialError,
                            "DEEPSEEK_API_KEY",
                        ):
                            deepseek.build_provider()


if __name__ == "__main__":
    unittest.main()
