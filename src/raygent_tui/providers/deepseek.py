from __future__ import annotations

from raygent_tui.providers.anthropic import AnthropicMessagesTransport
from raygent_tui.providers.common import (
    CompleteFallbackProvider,
    optional_import,
    require_api_key,
)

DEEPSEEK_PROVIDER_IMPORT = "raygent_tui.providers.deepseek:build_provider"
DEEPSEEK_ANTHROPIC_BASE_URL = "https://api.deepseek.com/anthropic"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"
DEEPSEEK_PRO_MODEL = "deepseek-v4-pro"


def build_provider(
    *,
    api_key: str | None = None,
    client: object | None = None,
    base_url: str = DEEPSEEK_ANTHROPIC_BASE_URL,
    timeout_s: float | None = None,
) -> object:
    """Build a DeepSeek provider through its Anthropic-compatible endpoint."""

    from raygent_harness.adapters.model_protocols import AnthropicMessagesAdapter
    from raygent_harness.adapters.model_runtime import (
        ProtocolModelProvider,
        ProviderModelCatalog,
        ProviderModelEntry,
    )

    if client is None:
        anthropic_module = optional_import("anthropic", package_name="anthropic")
        api_key = require_api_key(
            api_key,
            env_var="DEEPSEEK_API_KEY",
            provider_label="DeepSeek",
        )
        client_factory = getattr(anthropic_module, "AsyncAnthropic")
        client = client_factory(api_key=api_key, base_url=base_url)

    catalog = ProviderModelCatalog(
        provider_id="deepseek",
        protocol_id="anthropic_messages",
        models=(
            ProviderModelEntry(
                provider_id="deepseek",
                protocol_id="anthropic_messages",
                model_id=DEFAULT_DEEPSEEK_MODEL,
                display_name="DeepSeek V4 Flash",
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            ProviderModelEntry(
                provider_id="deepseek",
                protocol_id="anthropic_messages",
                model_id=DEEPSEEK_PRO_MODEL,
                display_name="DeepSeek V4 Pro",
                input_modalities=("text",),
                output_modalities=("text",),
            ),
        ),
    )
    provider = ProtocolModelProvider(
        adapter=AnthropicMessagesAdapter(),
        transport=AnthropicMessagesTransport(client),
        catalogs=(catalog,),
        timeout_s=timeout_s,
    )
    return CompleteFallbackProvider(
        provider,
        reason="DeepSeek provider factory uses non-streaming Messages-compatible calls first",
    )
