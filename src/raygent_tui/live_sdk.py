from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from inspect import isclass, signature
from pathlib import Path
from typing import Literal

from raygent_tui.adapters.permissions import OperatorDenyDecision
from raygent_tui.adapters.sdk import SDKAttachedSession, create_raygent_sdk_session
from raygent_tui.profiles import (
    ProviderProfileId,
    RaygentRuntimeProfile,
    resolve_model_for_profile,
    resolve_provider_for_profile,
)

LiveSDKContextProfile = Literal["none", "environment", "project"]
LiveSDKToolProfile = Literal["none", "file", "project"]
LiveSDKPermissionMode = Literal["default", "acceptEdits", "dontAsk", "plan"]
LiveSDKPermissionResponder = Callable[[object, object], object]


class ProviderLoadError(ValueError):
    """Raised when an operator-supplied provider import cannot be used."""


@dataclass(frozen=True)
class LiveSDKLaunchConfig:
    provider: str | None
    model: str | None
    prompt: str
    cwd: str | Path = "."
    session_id: str | None = None
    context: LiveSDKContextProfile = "none"
    tools: LiveSDKToolProfile = "none"
    enable_bash: bool = False
    permission_mode: LiveSDKPermissionMode = "default"
    provider_profile: ProviderProfileId = "custom"
    enable_goal_runtime: bool = False
    goal_runtime_install_on_create: bool = False


@dataclass
class LivePermissionAsk:
    summary: object
    request: object
    future: asyncio.Future[object]


@dataclass
class LivePermissionController:
    """Bridge Raygent permission asks into the renewed product surface."""

    _queue: asyncio.Queue[LivePermissionAsk | None] = field(
        default_factory=asyncio.Queue,
        init=False,
        repr=False,
    )
    _pending: set[asyncio.Future[object]] = field(
        default_factory=set,
        init=False,
        repr=False,
    )
    _closed: bool = field(default=False, init=False, repr=False)

    async def respond(self, summary: object, request: object) -> object:
        if self._closed:
            return OperatorDenyDecision(
                message="operator denied because live permission controller closed"
            )
        loop = asyncio.get_running_loop()
        future: asyncio.Future[object] = loop.create_future()
        self._pending.add(future)
        await self._queue.put(LivePermissionAsk(summary, request, future))
        try:
            return await future
        finally:
            self._pending.discard(future)

    async def next_ask(self) -> LivePermissionAsk | None:
        return await self._queue.get()

    def next_ask_nowait(self) -> LivePermissionAsk | None:
        try:
            ask = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None
        return ask

    def resolve(self, ask: LivePermissionAsk, decision: object | None) -> None:
        if not ask.future.done():
            ask.future.set_result(decision or OperatorDenyDecision())

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        denial = OperatorDenyDecision(
            message="operator denied because live permission controller closed"
        )
        for future in tuple(self._pending):
            if not future.done():
                future.set_result(denial)
        self._queue.put_nowait(None)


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


def create_live_sdk_session(
    config: LiveSDKLaunchConfig,
    *,
    permission_responder: LiveSDKPermissionResponder | None = None,
) -> SDKAttachedSession:
    runtime_profile = runtime_profile_from_launch(config)
    provider = load_provider(runtime_profile.provider_import)
    factory_kwargs: dict[str, object] = {
        "provider": provider,
        "model": runtime_profile.model,
        "cwd": config.cwd,
        "session_id": config.session_id,
        "tools": config.tools,
        "context": config.context,
    }
    if config.enable_bash:
        factory_kwargs["tool_profile_options"] = _tool_profile_options(
            enable_bash=True
        )
    if config.permission_mode != "default":
        factory_kwargs["permission_context"] = _permission_context(
            mode=config.permission_mode
        )
    if config.enable_goal_runtime:
        factory_kwargs["goal_runtime_options"] = _goal_runtime_options(
            install_on_create=config.goal_runtime_install_on_create
        )
    if permission_responder is not None and config.tools != "none":
        factory_kwargs["permission_responder"] = permission_responder
    runtime_metadata = runtime_profile.runtime_metadata()
    runtime_metadata["goal_runtime"] = (
        "enabled" if config.enable_goal_runtime else "disabled"
    )
    runtime_metadata["goal_runtime_install_on_create"] = (
        config.enable_goal_runtime and config.goal_runtime_install_on_create
    )
    return create_raygent_sdk_session(
        **factory_kwargs,
        tool_profile=config.tools,
        context_profile=config.context,
        runtime_metadata=runtime_metadata,
    )


def runtime_profile_from_launch(config: LiveSDKLaunchConfig) -> RaygentRuntimeProfile:
    model = resolve_model_for_profile(config.provider_profile, config.model)
    provider = resolve_provider_for_profile(config.provider_profile, config.provider)
    return RaygentRuntimeProfile(
        provider_import=provider,
        provider_profile=config.provider_profile,
        model=model,
        prompt=config.prompt,
        cwd=config.cwd,
        session_id=config.session_id,
        context=config.context,
        tools=config.tools,
        enable_bash=config.enable_bash,
        permission_mode=config.permission_mode,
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
    if not _factory_accepts_no_arguments(factory):
        raise ProviderLoadError(
            f"Provider factory {spec!r} must be callable with no arguments."
        )
    try:
        return factory()  # type: ignore[misc]
    except Exception as exc:
        raise ProviderLoadError(f"Provider factory {spec!r} failed: {exc}") from exc


def _factory_accepts_no_arguments(factory: object) -> bool:
    try:
        signature(factory).bind()
    except TypeError:
        return False
    except ValueError:
        return True
    return True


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


def _tool_profile_options(*, enable_bash: bool) -> object:
    try:
        sdk_module = import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        raise ProviderLoadError(
            "raygent_harness.sdk is required for Raygent tool profile options."
        ) from exc
    options = getattr(sdk_module, "RaygentToolProfileOptions", None)
    if not callable(options):
        raise ProviderLoadError(
            "raygent_harness.sdk does not expose RaygentToolProfileOptions."
        )
    return options(enable_bash=enable_bash)


def _permission_context(*, mode: LiveSDKPermissionMode) -> object:
    try:
        permissions_module = import_module("raygent_harness.core.permissions")
    except ModuleNotFoundError as exc:
        raise ProviderLoadError(
            "raygent_harness.core.permissions is required for permission mode options."
        ) from exc
    context = getattr(permissions_module, "ToolPermissionContext", None)
    if not callable(context):
        raise ProviderLoadError(
            "raygent_harness.core.permissions does not expose ToolPermissionContext."
        )
    return context(mode=mode)


def _goal_runtime_options(*, install_on_create: bool) -> object:
    try:
        sdk_module = import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        raise ProviderLoadError(
            "raygent_harness.sdk is required for Raygent goal runtime options."
        ) from exc
    options = getattr(sdk_module, "RaygentGoalRuntimeOptions", None)
    if not callable(options):
        raise ProviderLoadError(
            "raygent_harness.sdk does not expose RaygentGoalRuntimeOptions."
        )
    return options(install_on_create=install_on_create)
