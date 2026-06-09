from __future__ import annotations

from dataclasses import dataclass

from raygent_tui.providers.common import (
    CompleteFallbackProvider,
    NoStreamingTransport,
    estimate_token_count,
    maybe_await,
    optional_import,
    provider_transport_request_body,
    require_api_key,
    response_to_mapping,
)

ANTHROPIC_PROVIDER_IMPORT = "raygent_tui.providers.anthropic:build_provider"
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-6"


@dataclass
class AnthropicMessagesTransport(NoStreamingTransport):
    client: object

    async def complete(self, request: object) -> object:
        body = provider_transport_request_body(request)
        body.pop("stream", None)
        messages = getattr(self.client, "messages")
        create = getattr(messages, "create")
        response = await maybe_await(create(**body))
        return response_to_mapping(response)

    async def count_tokens(self, request: object) -> int:
        return estimate_token_count(provider_transport_request_body(request))


def build_provider(
    *,
    api_key: str | None = None,
    client: object | None = None,
    base_url: str | None = None,
    timeout_s: float | None = None,
) -> object:
    """Build an Anthropic Messages-backed Raygent ModelProvider."""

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
            env_var="ANTHROPIC_API_KEY",
            provider_label="Anthropic",
        )
        client_factory = getattr(anthropic_module, "AsyncAnthropic")
        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url is not None:
            kwargs["base_url"] = base_url
        client = client_factory(**kwargs)

    catalog = ProviderModelCatalog(
        provider_id="anthropic",
        protocol_id="anthropic_messages",
        models=(
            ProviderModelEntry(
                provider_id="anthropic",
                protocol_id="anthropic_messages",
                model_id=DEFAULT_ANTHROPIC_MODEL,
                display_name="Claude Sonnet 4.6",
                input_modalities=("text", "image"),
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
        reason="Anthropic provider factory uses non-streaming Messages calls first",
    )
