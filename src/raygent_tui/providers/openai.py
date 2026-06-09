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

OPENAI_PROVIDER_IMPORT = "raygent_tui.providers.openai:build_provider"
DEFAULT_OPENAI_MODEL = "gpt-5.5"


@dataclass
class OpenAIResponsesTransport(NoStreamingTransport):
    client: object

    async def complete(self, request: object) -> object:
        body = provider_transport_request_body(request)
        body["stream"] = False
        responses = getattr(self.client, "responses")
        create = getattr(responses, "create")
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
    """Build an OpenAI Responses-backed Raygent ModelProvider.

    Passing `client` is intended for tests or callers that own SDK client
    construction. Without `client`, this lazily imports `openai.AsyncOpenAI`.
    """

    from raygent_harness.adapters.model_protocols import OpenAIResponsesAdapter
    from raygent_harness.adapters.model_runtime import (
        ProtocolModelProvider,
        ProviderModelCatalog,
        ProviderModelEntry,
    )

    if client is None:
        openai_module = optional_import("openai", package_name="openai")
        api_key = require_api_key(
            api_key,
            env_var="OPENAI_API_KEY",
            provider_label="OpenAI",
        )
        client_factory = getattr(openai_module, "AsyncOpenAI")
        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url is not None:
            kwargs["base_url"] = base_url
        client = client_factory(**kwargs)

    catalog = ProviderModelCatalog(
        provider_id="openai",
        protocol_id="openai_responses",
        models=(
            ProviderModelEntry(
                provider_id="openai",
                protocol_id="openai_responses",
                model_id=DEFAULT_OPENAI_MODEL,
                display_name="OpenAI GPT-5.5",
                input_modalities=("text", "image"),
                output_modalities=("text",),
            ),
        ),
    )
    provider = ProtocolModelProvider(
        adapter=OpenAIResponsesAdapter(),
        transport=OpenAIResponsesTransport(client),
        catalogs=(catalog,),
        timeout_s=timeout_s,
    )
    return CompleteFallbackProvider(
        provider,
        reason="OpenAI provider factory uses non-streaming Responses calls first",
    )
