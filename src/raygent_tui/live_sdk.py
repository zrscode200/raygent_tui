from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from inspect import isclass
from pathlib import Path
from typing import Literal

from raygent_tui.adapters.sdk import SDKAttachedSession, create_raygent_sdk_session

LiveSDKContextProfile = Literal["none", "environment", "project"]


class ProviderLoadError(ValueError):
    """Raised when an operator-supplied provider import cannot be used."""


@dataclass(frozen=True)
class LiveSDKLaunchConfig:
    provider: str
    model: str
    prompt: str
    cwd: str | Path = "."
    session_id: str | None = None
    context: LiveSDKContextProfile = "none"


def load_provider(spec: str) -> object:
    """Load a Raygent ModelProvider from `module:attribute` syntax.

    The TUI intentionally does not own provider clients or credentials. Operators
    pass an import path to a provider instance, class, or zero-argument factory
    supplied by their own environment.
    """

    target = _load_import_target(spec)
    if isclass(target):
        provider = _call_factory(target, spec)
    elif _looks_like_model_provider(target):
        provider = target
    elif callable(target):
        provider = _call_factory(target, spec)
    else:
        provider = target

    if not _looks_like_model_provider(provider):
        raise ProviderLoadError(
            "Provider import must resolve to a Raygent ModelProvider instance "
            "or a zero-argument factory/class that returns one."
        )
    return provider


def create_live_sdk_session(config: LiveSDKLaunchConfig) -> SDKAttachedSession:
    provider = load_provider(config.provider)
    return create_raygent_sdk_session(
        provider=provider,
        model=config.model,
        cwd=config.cwd,
        session_id=config.session_id,
        tools="none",
        context=config.context,
    )


def _load_import_target(spec: str) -> object:
    if ":" not in spec:
        raise ProviderLoadError("Provider must use module:attribute import syntax.")
    module_name, attr_path = spec.split(":", 1)
    if not module_name or not attr_path:
        raise ProviderLoadError("Provider must include both module and attribute.")
    try:
        module = import_module(module_name)
    except Exception as exc:
        raise ProviderLoadError(f"Could not import provider module {module_name!r}.") from exc

    current: object = module
    for part in attr_path.split("."):
        if not part:
            raise ProviderLoadError("Provider attribute path contains an empty segment.")
        try:
            current = getattr(current, part)
        except AttributeError as exc:
            raise ProviderLoadError(
                f"Provider module {module_name!r} does not expose {attr_path!r}."
            ) from exc
    return current


def _call_factory(factory: object, spec: str) -> object:
    try:
        return factory()  # type: ignore[misc]
    except TypeError as exc:
        raise ProviderLoadError(
            f"Provider factory {spec!r} must be callable with no arguments."
        ) from exc


def _looks_like_model_provider(value: object) -> bool:
    required = (
        "complete",
        "stream",
        "count_tokens",
        "resolve_model",
        "model_info",
        "classify_error",
    )
    return all(callable(getattr(value, name, None)) for name in required)
