from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


ProviderProfileId = Literal["custom", "deepseek"]
RuntimeContextProfile = Literal["none", "environment", "project"]
RuntimeToolProfile = Literal["none", "file", "project"]
RuntimePermissionMode = Literal["default", "acceptEdits", "dontAsk", "plan"]


@dataclass(frozen=True)
class ProviderProfile:
    id: ProviderProfileId
    label: str
    default_model: str | None = None
    credential_hint: str | None = None
    provider_sdk_policy: str = "operator-owned"


PROVIDER_PROFILES: dict[ProviderProfileId, ProviderProfile] = {
    "custom": ProviderProfile(
        id="custom",
        label="Custom provider",
        default_model=None,
    ),
    "deepseek": ProviderProfile(
        id="deepseek",
        label="DeepSeek",
        default_model="deepseek-v4-flash",
        credential_hint="DEEPSEEK_API_KEY",
        provider_sdk_policy="operator-owned import path, SDK, credentials, and network",
    ),
}


@dataclass(frozen=True)
class RaygentRuntimeProfile:
    """TUI-owned runtime profile for one live Raygent session.

    This is product/operator metadata. It describes how the TUI wants to wire a
    session; Raygent still owns the actual runtime objects and execution.
    """

    provider_import: str
    provider_profile: ProviderProfileId
    model: str
    prompt: str
    cwd: str | Path
    session_id: str | None = None
    context: RuntimeContextProfile = "none"
    tools: RuntimeToolProfile = "none"
    enable_bash: bool = False
    permission_mode: RuntimePermissionMode = "default"

    @property
    def provider_profile_info(self) -> ProviderProfile:
        return PROVIDER_PROFILES[self.provider_profile]

    @property
    def provider_label(self) -> str:
        return self.provider_profile_info.label

    @property
    def permission_label(self) -> str:
        if self.tools == "none":
            return f"mode={self.permission_mode}; no live tool handler"
        return f"mode={self.permission_mode}; modal handler"

    @property
    def persistence_label(self) -> str:
        return "Raygent default task outputs; transcript if configured"

    @property
    def memory_label(self) -> str:
        return "not configured"

    @property
    def coordinator_label(self) -> str:
        return "not configured"

    @property
    def observability_label(self) -> str:
        return "Raygent event bus + SDK callbacks"

    @property
    def config_style(self) -> str:
        return "RaygentFactoryConfig grouped options"

    def runtime_metadata(self) -> dict[str, object]:
        return {
            "provider_profile": self.provider_label,
            "provider_profile_id": self.provider_profile,
            "provider_import": self.provider_import,
            "provider_sdk_policy": self.provider_profile_info.provider_sdk_policy,
            "credential_hint": self.provider_profile_info.credential_hint or "operator-owned",
            "model": self.model,
            "tools": self.tools,
            "context": self.context,
            "permissions": self.permission_label,
            "persistence": self.persistence_label,
            "memory": self.memory_label,
            "coordinator": self.coordinator_label,
            "observability": self.observability_label,
            "config_style": self.config_style,
        }


def resolve_model_for_profile(
    provider_profile: ProviderProfileId,
    model: str | None,
) -> str:
    if model:
        return model
    default_model = PROVIDER_PROFILES[provider_profile].default_model
    if default_model is None:
        raise ValueError("--model is required for custom provider profiles")
    return default_model


def provider_profile_choices() -> tuple[str, ...]:
    return tuple(PROVIDER_PROFILES)
