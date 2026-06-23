from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from importlib import import_module
from inspect import isawaitable
from os import environ
from pathlib import Path
from typing import Any


class ProviderFactoryError(RuntimeError):
    """Base error for optional provider factory setup failures."""


class ProviderDependencyError(ProviderFactoryError):
    """Raised when an optional provider SDK dependency is missing."""


class ProviderCredentialError(ProviderFactoryError):
    """Raised when a provider factory needs an API key that was not supplied."""


def require_api_key(
    explicit: str | None,
    *,
    env_var: str,
    provider_label: str,
) -> str:
    api_key = explicit or environ.get(env_var) or dotenv_value(env_var)
    if api_key:
        return api_key
    raise ProviderCredentialError(
        f"{provider_label} provider requires api_key, {env_var}, or .env {env_var}."
    )


def dotenv_value(env_var: str) -> str | None:
    """Return one value from the local dotenv file without mutating os.environ."""

    path = _dotenv_path()
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        parsed = _parse_dotenv_assignment(line)
        if parsed is None:
            continue
        key, value = parsed
        if key == env_var and value:
            return value
    return None


def api_key_configured(env_var: str) -> bool:
    """Return whether an env var or local dotenv file has a non-empty value."""

    if environ.get(env_var):
        return True
    return dotenv_value(env_var) is not None


def _dotenv_path() -> Path:
    configured = environ.get("RAYGENT_TUI_ENV_FILE")
    if configured:
        return Path(configured).expanduser()
    return Path.cwd() / ".env"


def _parse_dotenv_assignment(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped.removeprefix("export ").lstrip()
    key, separator, raw_value = stripped.partition("=")
    if not separator:
        return None
    key = key.strip()
    if not key:
        return None
    value = _clean_dotenv_value(raw_value)
    return key, value


def _clean_dotenv_value(raw_value: str) -> str:
    value = raw_value.strip()
    if not value:
        return ""
    if value[0] in {"'", '"'}:
        quote = value[0]
        end = value.find(quote, 1)
        if end != -1:
            return value[1:end]
        return value[1:]
    comment_start = value.find(" #")
    if comment_start != -1:
        value = value[:comment_start].rstrip()
    return value


def optional_import(module_name: str, *, package_name: str) -> object:
    try:
        return import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            raise ProviderDependencyError(
                f"Install optional dependency {package_name!r} to use this provider."
            ) from exc
        raise


def response_to_mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        dumped = dump(mode="json")
        if isinstance(dumped, Mapping):
            return dumped
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        dumped = to_dict()
        if isinstance(dumped, Mapping):
            return dumped
    raise TypeError(
        "Provider SDK response must be a mapping or expose model_dump()/to_dict()."
    )


async def maybe_await(value: object) -> object:
    if isawaitable(value):
        return await value
    return value


def estimate_token_count(value: object) -> int:
    text = repr(value)
    return max(1, len(text) // 4)


class CompleteFallbackProvider:
    """ModelProvider wrapper that serves stream requests via complete(...).

    Raygent's query loop currently consumes `stream(...)`. These optional
    factories deliberately start with non-streaming SDK calls to keep the live
    provider pack small and deterministic; Raygent receives explicit fallback
    events with the replacement response.
    """

    def __init__(self, provider: object, *, reason: str) -> None:
        self._provider = provider
        self._reason = reason

    async def complete(self, request: object) -> object:
        complete = getattr(self._provider, "complete")
        return await complete(request)

    async def stream(self, request: object) -> AsyncIterator[object]:
        from raygent_harness.core.model_types import ModelStreamEvent, StreamIdentity

        identity = StreamIdentity(attempt_id="rtui-complete-fallback")
        yield ModelStreamEvent.streaming_transport_fallback_started(
            identity,
            reason=self._reason,
        )
        response = await self.complete(request)
        yield ModelStreamEvent.streaming_transport_fallback_completed(
            identity,
            reason="non-streaming provider completion succeeded",
            replacement_response=response,
        )

    async def count_tokens(self, request: object) -> object:
        count_tokens = getattr(self._provider, "count_tokens")
        return await count_tokens(request)

    def resolve_model(self, requested: str, context: object) -> str:
        return self._provider.resolve_model(requested, context)

    def model_info(self, model: str) -> object:
        return self._provider.model_info(model)

    def classify_error(self, error: BaseException) -> object:
        return self._provider.classify_error(error)


class NoStreamingTransport:
    async def stream(self, request: object) -> AsyncIterator[object]:
        _ = request
        raise RuntimeError("streaming transport is not implemented")
        if False:
            yield  # pragma: no cover


def provider_transport_request_body(request: object) -> dict[str, Any]:
    from raygent_harness.core.messages import thaw_json

    prepared = getattr(request, "prepared_request")
    body = thaw_json(getattr(prepared, "body"))
    if not isinstance(body, dict):
        raise TypeError("Prepared provider request body must be a mapping.")
    return body
