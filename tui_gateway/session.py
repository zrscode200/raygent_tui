"""Raygent SDK session lifecycle for the TUI gateway.

The gateway owns a small in-memory shell-facing session registry around
Raygent SDK sessions. Raygent still owns runtime behavior; this layer only
translates the current session facts the Ink shell needs for core chat.
"""

from __future__ import annotations

import asyncio
import inspect
import importlib
import importlib.util
import json
import re
import shlex
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from raygent_harness.services.display import (
    DISPLAY_SCHEMA_VERSION,
    DisplayCapabilities,
    DisplayReplay,
    DisplayReplayOptions,
)

from tui_gateway.async_runtime import GatewayAsyncRuntime, gateway_async_runtime
from tui_gateway.display_protocol import (
    display_capabilities_payload,
    display_replay_payload,
)

from tui_gateway.session_catalog import (
    MAX_CATALOG_ITEMS,
    PRESET_SNAPSHOT_VERSION,
    SessionCatalogRecord,
    SessionCatalogStore,
    new_catalog_record,
)
from tui_gateway.session_recovery import (
    SessionRecoveryPlan,
    catalog_recovery_metadata_supported,
    plan_session_recovery,
)
from tui_gateway.state_paths import (
    permission_record_dir,
    runtime_event_dir,
    runtime_task_dir,
    snapshot_dir,
    transcript_dir,
    tui_export_dir,
    tui_state_dir,
    workspace_state_root,
)
from tui_gateway.preset_migration import (
    ACKNOWLEDGEMENT_NAMES,
    CURATED_OVERLAYS,
    CURATED_PRESETS,
    DEVELOPER_ACKNOWLEDGEMENT_NAMES,
    LEGACY_ACKNOWLEDGEMENT_FLAGS,
    LEGACY_FULL_DEVELOPER_FLAG,
    acknowledgement_payload,
    coerce_acknowledgements,
    full_developer_acknowledgements,
    migrate_overlays,
    migrate_preset_name,
)
from tui_gateway.mcp_gateway import (
    build_mcp_gateway_client,
    mcp_trust_payload,
    resolve_mcp_gateway_status,
)
from tui_gateway.workspace_capabilities import (
    build_workspace_agent_runtime,
    build_workspace_skill_runtime,
    resolve_workspace_capabilities,
)
from tui_gateway.workspace_profile import WorkspaceProfile, resolve_workspace_profile

ProviderResolver = Callable[[object | None], object]
RaygentCreateFactory = Callable[..., object]
SDKMessageCallback = Callable[[object], None]
KernelEventCallback = Callable[[object], None]
DisplayEventCallback = Callable[[str, object], None]
DisplayDiagnosticCallback = Callable[[str, str], None]
CatalogStoreFactory = Callable[[str | Path], SessionCatalogStore]


class GatewaySessionBusyError(RuntimeError):
    """Raised when the gateway's session guard rejects a concurrent turn."""


_FALLBACK_PROVIDER_PROFILES: dict[str, dict[str, object]] = {
    "custom": {
        "credential_hint": None,
        "default_model": None,
        "default_provider": None,
        "label": "Custom provider",
        "models": (),
        "provider_sdk_policy": "operator-owned",
    },
    "deepseek": {
        "credential_hint": "DEEPSEEK_API_KEY",
        "default_model": "deepseek-v4-flash",
        "default_provider": "raygent_tui.providers.deepseek:build_provider",
        "label": "DeepSeek",
        "models": ("deepseek-v4-flash", "deepseek-v4-pro"),
        "provider_sdk_policy": "optional RTUI factory; lazy Anthropic-compatible SDK client",
    },
    "openai": {
        "credential_hint": "OPENAI_API_KEY",
        "default_model": "gpt-5.5",
        "default_provider": "raygent_tui.providers.openai:build_provider",
        "label": "OpenAI",
        "models": ("gpt-5.5",),
        "provider_sdk_policy": "optional RTUI factory; lazy OpenAI SDK client",
    },
    "anthropic": {
        "credential_hint": "ANTHROPIC_API_KEY",
        "default_model": "claude-sonnet-4-6",
        "default_provider": "raygent_tui.providers.anthropic:build_provider",
        "label": "Anthropic",
        "models": ("claude-sonnet-4-6",),
        "provider_sdk_policy": "optional RTUI factory; lazy Anthropic SDK client",
    },
}
_MAX_LIVE_TRANSCRIPT_MESSAGES = 200
_MAX_HYDRATED_TRANSCRIPT_MESSAGES = 80
_MAX_HYDRATED_MESSAGE_CHARS = 3000
_MAX_ARTIFACT_ENTRIES = 100
_MAX_ARTIFACT_TASK_CANDIDATES = 400
_MAX_ARTIFACT_OUTPUT_BYTES = 64 * 1024
_DEFAULT_ARTIFACT_OUTPUT_BYTES = 8 * 1024
_MAX_ARTIFACT_OUTPUT_CHARS = 20_000
_MAX_SPAWN_TREE_SNAPSHOTS = 100
_MAX_SPAWN_TREE_SUBAGENTS = 200
_MAX_SPAWN_TREE_TEXT = 2_000
_MAX_ACTIVITY_ROWS = 200
_DEFAULT_ACTIVITY_ROWS = 80
_MAX_ACTIVITY_LABEL_CHARS = 160
_MAX_ACTIVITY_PAYLOAD_TEXT = 240
_MAX_TOOL_INVENTORY_NAMES = 80
_SENSITIVE_ACTIVITY_KEY_PARTS = (
    "api_key",
    "body",
    "content",
    "credential",
    "env",
    "input",
    "output",
    "payload",
    "provider",
    "result",
    "secret",
    "token",
)
_SAFE_ACTIVITY_PAYLOAD_KEYS = {
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "completed_tool_count",
    "cost_source",
    "cost_status",
    "cost_usd",
    "effective_model",
    "error_type",
    "existing_settlement_count",
    "input_tokens",
    "interrupted_work_count",
    "message_count",
    "model",
    "output_tokens",
    "permission_behavior",
    "reason",
    "request_id",
    "status",
    "tool_name",
    "tool_use_id",
    "usage",
}
_OPTIONAL_PROVIDER_DEPENDENCIES = {
    "anthropic": "anthropic",
    "deepseek": "anthropic",
    "openai": "openai",
}
_RUNTIME_PROFILE_KEYS = frozenset(
    {
        "context",
        "enable_bash",
        "enable_goal_runtime",
        "goal_runtime_install_on_create",
        "permission_mode",
        "tools",
    }
)
_TOOL_PROFILES = frozenset({"file", "none", "project"})
_CONTEXT_PROFILES = frozenset({"environment", "none", "project"})
_PERMISSION_MODES = frozenset({"acceptEdits", "default", "dontAsk", "plan"})
_CURATED_PRESETS = CURATED_PRESETS
_PRESET_CREATE_FLAGS: dict[str, str] = {
    "minimal": "--preset minimal",
    "chat": "--preset chat",
    "durable_session": "--preset durable_session",
    "developer": (
        "--preset developer --ack filesystem_mutation --ack shell "
        "--ack agents --ack mcp --ack worktree"
    ),
    "full_agent": (
        "--preset full_agent --ack full_agent --ack filesystem_mutation "
        "--ack shell --ack agents --ack mcp --ack worktree"
    ),
}
_ACKNOWLEDGEMENT_KEYS = frozenset(ACKNOWLEDGEMENT_NAMES)
_LEGACY_ACK_KEYS = frozenset((*LEGACY_ACKNOWLEDGEMENT_FLAGS, LEGACY_FULL_DEVELOPER_FLAG))
_PRESET_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "minimal": (),
    "chat": ("transcripts", "session_index", "compaction"),
    "durable_session": (
        "transcripts",
        "events",
        "runtime_tasks",
        "compaction",
        "artifacts",
        "session_index",
    ),
    "developer": (
        "readonly_tools",
        "project_context",
        "transcripts",
        "events",
        "artifacts",
        "session_index",
    ),
    "full_agent": (
        "project_tools",
        "file_mutation_policy",
        "project_context",
        "transcripts",
        "events",
        "runtime_tasks",
        "compaction",
        "bash",
        "artifacts",
        "session_index",
    ),
}
_PRESET_CONTEXT_PROFILE = {
    "minimal": "none",
    "chat": "none",
    "durable_session": "none",
    "developer": "project",
    "full_agent": "project",
}
_PRESET_TOOL_PROFILE = {
    "minimal": "none",
    "chat": "none",
    "durable_session": "none",
    "developer": "readonly",
    "full_agent": "project",
}
_FULL_AGENT_ACKNOWLEDGEMENT_NAMES = (
    "full_agent",
    *DEVELOPER_ACKNOWLEDGEMENT_NAMES,
)
_LOCAL_PATH_RE = re.compile(r"(?:~|/Users/|/private/|/tmp/|/var/|[A-Za-z]:\\)[^\s;:,]+")
_SECRET_MARKERS = frozenset(
    {"api_key", "apikey", "credential", "password", "secret", "token"}
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(?:"
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}\b"
    r"|\bgh[pousr]_[A-Za-z0-9_]{8,}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{16,}\b"
    r"|\b(?:authorization\s*:\s*)?bearer\s+[A-Za-z0-9._~+/=-]{8,}\b"
    r"|\bAKIA[0-9A-Z]{12,}\b"
    r"|\bAIza[0-9A-Za-z_-]{20,}\b"
    r")"
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)((?<![A-Za-z0-9_-])(?:[A-Za-z0-9]+[_-])*(?:api[_-]?key|apikey|"
    r"access[_-]?token|auth[_-]?token|credential|password|passwd|secret|token)"
    r"(?:[_-][A-Za-z0-9]+)*\s*[:=]\s*)"
    r"(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,;]+)"
)
_AUTHORIZATION_HEADER_RE = re.compile(
    r"(?im)(\bauthorization\s*:\s*)[^\r\n]*"
)
_SPAWN_TREE_TOKEN_RE = re.compile(r"st1_[0-9]{13}_[0-9a-f]{16}")
_MCP_TRUST_DIGEST_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class GatewaySessionInfo:
    """Small UI-facing session facts matching the Ink `SessionInfo` contract."""

    session_id: str
    model: str
    cwd: str | None = None
    display: dict[str, Any] | None = None
    version: str | None = None
    profile_name: str | None = None
    mcp_servers: list[dict[str, object]] | None = None
    runtime_profile: dict[str, Any] | None = None
    tool_inventory: dict[str, Any] | None = None
    tools: dict[str, list[str]] | None = None
    usage: dict[str, Any] | None = None
    workspace_capabilities: dict[str, object] | None = None
    workspace_profile: dict[str, object] | None = None

    def payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "skills": {},
            "tools": dict(self.tools or {}),
        }
        if self.cwd:
            payload["cwd"] = self.cwd
        if self.display:
            payload["display"] = dict(self.display)
        if self.version:
            payload["version"] = self.version
        if self.profile_name:
            payload["profile_name"] = self.profile_name
        if self.mcp_servers:
            payload["mcp_servers"] = [dict(row) for row in self.mcp_servers]
        if self.runtime_profile:
            payload["runtime_profile"] = dict(self.runtime_profile)
        if self.tool_inventory:
            payload["tool_inventory"] = dict(self.tool_inventory)
        if self.usage:
            payload["usage"] = dict(self.usage)
        if self.workspace_capabilities:
            payload["workspace_capabilities"] = dict(self.workspace_capabilities)
        if self.workspace_profile:
            payload["workspace_profile"] = dict(self.workspace_profile)
        return payload


@dataclass
class GatewaySessionRecord:
    session_id: str
    session: object
    info: GatewaySessionInfo
    created_at: float
    last_active_at: float
    message_count: int = 0
    messages: list[dict[str, Any]] = field(default_factory=list)
    title: str = ""
    preview: str = ""
    message_count_base: int = 0
    running: bool = False
    catalog_warnings: tuple[str, ...] = ()
    catalog_enabled: bool = False
    checkpoint_service: object | None = None
    checkpoint_restore_running: bool = False
    session_operation_running: bool = False
    usage: dict[str, Any] | None = None
    usage_call_count: int = 0
    last_result_subtype: str | None = None
    compressions: int = 0
    mcp_trust_digest: str | None = None
    display_subscription: object | None = None
    display_consumer: Future[None] | None = None


@dataclass(frozen=True)
class _SessionIndexRead:
    records: tuple[object, ...] = ()
    matches_by_branch_key: Mapping[str, tuple[object, ...]] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    truncated: bool = False
    searched: bool = False


@dataclass(frozen=True)
class _CatalogRecoveryAvailability:
    recoverable: bool
    status: str


@dataclass(frozen=True)
class _ParsedModelSelection:
    model: str
    provider: str | None = None
    warning: str | None = None


@dataclass(frozen=True)
class GatewayRuntimeProfile:
    """Validated Raygent runtime profile requested by the renewed TUI."""

    tools: str = "none"
    context: str = "none"
    permission_mode: str = "default"
    enable_bash: bool = False
    enable_goal_runtime: bool = False
    goal_runtime_install_on_create: bool = False

    def payload(self) -> dict[str, Any]:
        return {
            "context": self.context,
            "enable_bash": self.enable_bash,
            "enable_goal_runtime": self.enable_goal_runtime,
            "goal_runtime_install_on_create": self.goal_runtime_install_on_create,
            "permission_mode": self.permission_mode,
            "tools": self.tools,
        }


@dataclass(frozen=True)
class GatewayPresetProfile:
    """Validated Raygent SDK preset requested by the renewed TUI."""

    preset: str | None = None
    overlays: tuple[str, ...] = ()
    safety_acknowledgements: Mapping[str, bool] = field(default_factory=dict)
    memory_dir: str | None = None
    prompt_fragment: str | None = None
    disable_prompt_fragment: bool = False
    enable_session_index: bool = True
    enable_runtime_events: bool = True
    enable_runtime_tasks: bool = True
    enable_compaction: bool = True
    legacy_preset: str | None = None
    mapping_notes: tuple[str, ...] = ()
    mcp_trust_digest: str | None = None

    @property
    def enabled(self) -> bool:
        return self.preset is not None

    @property
    def requires_permission_handler(self) -> bool:
        return self.preset == "full_agent" or (
            self.preset == "developer"
            and (
                self.safety_acknowledgements.get("filesystem_mutation") is True
                or self.safety_acknowledgements.get("shell") is True
            )
        )

    def payload(self) -> dict[str, Any]:
        if self.preset is None:
            return {}
        tools = _PRESET_TOOL_PROFILE[self.preset]
        capabilities = list(_PRESET_CAPABILITIES[self.preset])
        if self.preset == "developer" and (
            self.safety_acknowledgements.get("filesystem_mutation") is True
            or self.safety_acknowledgements.get("shell") is True
        ):
            tools = "project"
            capabilities = [
                capability
                for capability in capabilities
                if capability != "readonly_tools"
            ]
            capabilities.extend(("project_tools", "file_mutation_policy"))
        if self.safety_acknowledgements.get("shell") is True:
            capabilities.append("bash")
        if self.safety_acknowledgements.get("agents") is True:
            capabilities.append("agents_ready")
        if self.safety_acknowledgements.get("mcp") is True:
            capabilities.append("mcp_ready")
        if self.safety_acknowledgements.get("worktree") is True:
            capabilities.append("worktree_ready")

        payload: dict[str, Any] = {
            "context": _PRESET_CONTEXT_PROFILE[self.preset],
            "preset": self.preset,
            "preset_capabilities": list(dict.fromkeys(capabilities)),
            "preset_snapshot_version": PRESET_SNAPSHOT_VERSION,
            "tools": tools,
        }
        if self.overlays:
            payload["preset_overlays"] = list(self.overlays)
        preset_options = acknowledgement_payload(self.safety_acknowledgements)
        preset_options.update(
            {
                "disable_prompt_fragment": self.disable_prompt_fragment,
                "enable_compaction": self.enable_compaction,
                "enable_runtime_events": self.enable_runtime_events,
                "enable_session_index": self.enable_session_index,
                "enable_runtime_tasks": self.enable_runtime_tasks,
                "prompt_fragment_present": self.prompt_fragment is not None,
            }
        )
        blocked_reasons: list[str] = []
        if self.memory_dir is not None:
            safe_memory_dir = _catalog_memory_dir(self.memory_dir)
            if safe_memory_dir is None:
                blocked_reasons.append("memory directory is not safely replayable")
            else:
                preset_options["memory_dir"] = safe_memory_dir
        if self.prompt_fragment is not None and not self.disable_prompt_fragment:
            blocked_reasons.append("custom prompt fragment is not safely replayable")
        if self.mcp_trust_digest is not None:
            blocked_reasons.append("MCP trust is session-bound and must be approved again")
        payload["preset_options"] = preset_options
        if blocked_reasons:
            payload["recovery_blocked_reason"] = "; ".join(blocked_reasons)
        if self.legacy_preset:
            payload["preset_legacy_name"] = self.legacy_preset
        if self.mapping_notes:
            payload["preset_mapping_notes"] = list(self.mapping_notes)
        return payload


@dataclass(frozen=True)
class _ParsedPresetOptions:
    acknowledgements: dict[str, bool] = field(default_factory=dict)
    memory_dir: str | None = None
    prompt_fragment: str | None = None
    disable_prompt_fragment: bool = False
    enable_session_index: bool = True
    enable_runtime_events: bool = True
    enable_runtime_tasks: bool = True
    enable_compaction: bool = True

    @property
    def enabled(self) -> bool:
        return (
            bool(self.acknowledgements)
            or self.memory_dir is not None
            or self.prompt_fragment is not None
            or self.disable_prompt_fragment
            or not self.enable_session_index
            or not self.enable_runtime_events
            or not self.enable_runtime_tasks
            or not self.enable_compaction
        )


class StaticGatewayProvider:
    """No-network local provider used until callers inject a real provider."""

    def __init__(self, response_text: str | None = None) -> None:
        self.response_text = response_text.strip() if isinstance(response_text, str) else ""

    async def complete(self, request: object) -> object:
        from raygent_harness.core.messages import (
            assistant_message,
            model_response_from_message_param,
        )

        count = len(getattr(request, "messages", ()) or ())
        return model_response_from_message_param(
            assistant_message(
                self.response_text
                or f"Raygent gateway session is connected. I saw {count} message(s)."
            )
        )

    def stream(self, request: object) -> AsyncIterator[object]:
        _ = request
        return self._empty_stream()

    async def _empty_stream(self) -> AsyncIterator[object]:
        if False:
            yield None

    async def count_tokens(self, request: object) -> int:
        return sum(
            len(
                str(
                    getattr(message, "provider_payload", None)
                    or getattr(message, "message", message)
                )
            )
            for message in (getattr(request, "messages", ()) or ())
        )

    def resolve_model(self, requested: str, context: object) -> str:
        _ = context
        return requested

    def model_info(self, model: str) -> object:
        from raygent_harness.core.model_types import ModelInfo

        return ModelInfo(model=model, context_window=128_000, max_output_tokens_default=4096)

    def classify_error(self, error: BaseException) -> object:
        from raygent_harness.core.model_provider import classify_exception_by_name

        return classify_exception_by_name(error)


class GatewaySessionManager:
    """Owns the gateway's attached Raygent sessions."""

    def __init__(
        self,
        *,
        create_raygent: RaygentCreateFactory | None = None,
        catalog_store_factory: CatalogStoreFactory | None = None,
        async_runtime: GatewayAsyncRuntime | None = None,
        display_diagnostic_callback: DisplayDiagnosticCallback | None = None,
        display_event_callback: DisplayEventCallback | None = None,
        permission_handler: object | None = None,
        provider_resolver: ProviderResolver | None = None,
    ) -> None:
        self._create_raygent = create_raygent
        self._async_runtime = async_runtime or gateway_async_runtime
        self._catalog_store_factory = catalog_store_factory or SessionCatalogStore
        self._display_diagnostic_callback = display_diagnostic_callback
        self._display_event_callback = display_event_callback
        self._permission_handler = permission_handler
        self._provider_resolver = provider_resolver or resolve_provider
        self._sessions: dict[str, GatewaySessionRecord] = {}
        self._active_session_id: str | None = None
        self._lock = threading.RLock()

    def set_display_callbacks(
        self,
        *,
        on_diagnostic: DisplayDiagnosticCallback | None,
        on_event: DisplayEventCallback | None,
    ) -> None:
        """Set the product display sinks and attach any existing sessions."""

        with self._lock:
            self._display_diagnostic_callback = on_diagnostic
            self._display_event_callback = on_event
            records = tuple(self._sessions.values())
        if on_event is not None:
            for record in records:
                self._attach_display_subscription(record)

    @property
    def has_active_session(self) -> bool:
        return self._active_session_id is not None

    def resolve_target_session_id(self, params: Mapping[str, Any] | None) -> str:
        params = params or {}
        with self._lock:
            return self._record_for(_non_empty_str(params.get("session_id"))).session_id

    def create_session(self, params: Mapping[str, Any] | None) -> GatewaySessionRecord:
        record = self._build_session_record(params or {})
        record.catalog_warnings = self._upsert_catalog_record(record, status="live")
        self._register_session_record(record)
        return record

    def _build_session_record(
        self,
        params: Mapping[str, Any],
        *,
        apply_workspace_defaults: bool = True,
    ) -> GatewaySessionRecord:
        raw_params = params or {}
        requested_cwd = _non_empty_str(raw_params.get("cwd"))
        cwd = requested_cwd or str(Path.cwd())
        workspace_profile = resolve_workspace_profile(cwd)
        params = (
            _session_params_with_workspace_defaults(raw_params, workspace_profile)
            if apply_workspace_defaults
            else dict(raw_params)
        )
        runtime_profile = _runtime_profile_from_params(params)
        preset_profile = _preset_profile_from_params(params)
        _validate_runtime_profile_preset_boundary(params, preset_profile)
        profile_name = _non_empty_str(params.get("provider_profile"))
        model = (
            _non_empty_str(params.get("model"))
            or _default_model_for_provider_profile(profile_name)
            or "raygent-gateway-fake"
        )
        cwd = _non_empty_str(params.get("cwd")) or cwd
        workspace_state_root(cwd)
        requested_session_id = _non_empty_str(params.get("session_id"))
        session_id = requested_session_id or f"raygent-tui-{uuid.uuid4().hex}"
        workspace_capabilities = resolve_workspace_capabilities(
            cwd,
            profile=workspace_profile,
        )
        if preset_profile.requires_permission_handler and self._permission_handler is None:
            raise ValueError(
                f"Raygent preset '{preset_profile.preset}' with tool authority "
                "requires a permission handler"
            )
        provider = self._provider_resolver(_session_create_provider_spec(params, profile_name))
        factory_kwargs: dict[str, object] = {
            "provider": provider,
            "model": model,
            "session_id": session_id,
            "cwd": cwd,
        }
        if preset_profile.enabled:
            if preset_profile.requires_permission_handler:
                factory_kwargs["permission_handler"] = self._permission_handler
            factory_kwargs.update(_preset_factory_options(preset_profile, cwd=cwd))
        else:
            factory_kwargs.update(
                {
                    "tools": runtime_profile.tools,
                    "context": runtime_profile.context,
                }
            )
            factory_kwargs.update(_runtime_factory_options(runtime_profile))
            if runtime_profile.tools != "none" and self._permission_handler is not None:
                factory_kwargs["permission_handler"] = self._permission_handler

        workspace_agent_runtime_tasks = _session_uses_workspace_agent_runtime(
            cwd,
            workspace_profile=workspace_profile,
            runtime_profile=runtime_profile,
            preset_profile=preset_profile,
        )
        factory_kwargs.update(
            _workspace_skill_factory_options(
                cwd,
                workspace_profile=workspace_profile,
                runtime_profile=runtime_profile,
                preset_profile=preset_profile,
            )
        )
        checkpoint_service = None
        if (
            _session_supports_checkpoints(runtime_profile, preset_profile)
            or workspace_agent_runtime_tasks
        ):
            checkpoint_options, checkpoint_service = _checkpoint_persistence_options(
                cwd=cwd,
                enable_runtime_tasks=workspace_agent_runtime_tasks,
            )
            if checkpoint_options is not None:
                factory_kwargs["persistence_options"] = checkpoint_options
        session = self._raygent_factory()(
            **factory_kwargs,
        )
        if "permission_handler" in factory_kwargs:
            _install_permission_record_stores(session, cwd=cwd)
        resolved_session_id = _session_id(session) or session_id
        runtime_profile_payload = _session_runtime_profile_payload(
            runtime_profile,
            preset_profile,
        )
        if "provider" in params:
            runtime_profile_payload = _runtime_profile_with_recovery_block(
                runtime_profile_payload,
                "explicit provider configuration is not safely replayable",
            )
        tool_inventory = _pending_session_tool_inventory()
        info = GatewaySessionInfo(
            session_id=resolved_session_id,
            model=_session_model(session) or model,
            cwd=_session_cwd(session) or cwd,
            display=_session_display_info(session),
            version=_raygent_version(),
            profile_name=profile_name,
            mcp_servers=resolve_mcp_gateway_status(cwd, profile=workspace_profile),
            runtime_profile=runtime_profile_payload,
            tool_inventory=tool_inventory,
            tools=_tool_inventory_tools(tool_inventory),
            workspace_capabilities=workspace_capabilities.payload(),
            workspace_profile=workspace_profile.payload(),
        )
        now = time.time()
        record = GatewaySessionRecord(
            resolved_session_id,
            session,
            info,
            created_at=now,
            last_active_at=now,
            catalog_enabled=requested_cwd is not None,
            checkpoint_service=checkpoint_service,
            mcp_trust_digest=preset_profile.mcp_trust_digest,
        )
        return record

    def _register_session_record(self, record: GatewaySessionRecord) -> None:
        with self._lock:
            self._sessions[record.session_id] = record
            self._active_session_id = record.session_id
        self._attach_display_subscription(record)

    def _attach_display_subscription(self, record: GatewaySessionRecord) -> None:
        with self._lock:
            if self._display_event_callback is None:
                return
            if record.display_subscription is not None:
                return
        subscribe = getattr(record.session, "subscribe_display_events", None)
        if not callable(subscribe):
            return
        try:
            subscription = subscribe(max_queue_size=256)
        except Exception:
            self._report_display_diagnostic(record.session_id, "subscribe_failed")
            return
        with self._lock:
            if self._sessions.get(record.session_id) is not record:
                _close_display_subscription(subscription)
                return
            if record.display_subscription is not None:
                _close_display_subscription(subscription)
                return
            record.display_subscription = subscription
            record.display_consumer = self._async_runtime.submit(
                self._consume_display_events(record, subscription)
            )

    async def _consume_display_events(
        self,
        record: GatewaySessionRecord,
        subscription: object,
    ) -> None:
        failure_code: str | None = None
        try:
            async for event in subscription:  # type: ignore[attr-defined]
                with self._lock:
                    if self._sessions.get(record.session_id) is not record:
                        break
                    callback = self._display_event_callback
                if callback is None:
                    break
                try:
                    callback(record.session_id, event)
                except Exception:
                    failure_code = "consumer_callback_failed"
                    break
        except Exception:
            failure_code = "subscription_failed"
        finally:
            _close_display_subscription(subscription)
            with self._lock:
                if record.display_subscription is subscription:
                    record.display_subscription = None
                    record.display_consumer = None
            if failure_code is not None:
                self._report_display_diagnostic(record.session_id, failure_code)

    def _report_display_diagnostic(self, session_id: str, code: str) -> None:
        callback = self._display_diagnostic_callback
        if callback is None:
            return
        try:
            callback(session_id, code)
        except Exception:
            pass

    def _drain_display_delivery(self, record: GatewaySessionRecord) -> None:
        with self._lock:
            subscription = record.display_subscription
        if subscription is None:
            return
        try:
            self._async_runtime.run(
                _drain_attached_display_delivery(record.session, subscription)
            )
        except Exception:
            self._detach_display_subscription(record)
            self._report_display_diagnostic(record.session_id, "subscription_failed")

    def _activation_with_display_replay(
        self,
        record: GatewaySessionRecord,
    ) -> dict[str, Any]:
        self._refresh_record_display_info(record)
        payload = _activation_payload(record)
        if record.info.display is not None:
            payload["display_replay"] = self._read_display_replay(record)
        return payload

    def _refresh_record_display_info(self, record: GatewaySessionRecord) -> None:
        display = _session_display_info(record.session)
        with self._lock:
            current = self._sessions.get(record.session_id)
            if current is None or current is record:
                record.info = replace(record.info, display=display)

    def _read_display_replay(self, record: GatewaySessionRecord) -> dict[str, Any]:
        capabilities = getattr(record.session, "display_capabilities", None)
        settled_replay = getattr(capabilities, "settled_replay", None)
        if not bool(getattr(settled_replay, "enabled", False)):
            return {
                "available": False,
                "reason": getattr(settled_replay, "reason", None) or "not_yet_wired",
            }
        read_replay = getattr(record.session, "read_display_replay", None)
        if not callable(read_replay):
            return {"available": False, "reason": "not_yet_wired"}
        try:
            pending = read_replay(
                DisplayReplayOptions(
                    max_records=5_000,
                    max_bytes=4 * 1024 * 1024,
                    max_warnings=32,
                )
            )
            if not inspect.isawaitable(pending):
                raise TypeError("display replay reader must return an awaitable")
            replay = cast(
                DisplayReplay,
                self._async_runtime.run(cast(Awaitable[object], pending)),
            )
            return {"available": True, **display_replay_payload(replay)}
        except Exception:
            self._refresh_record_display_info(record)
            capabilities = getattr(record.session, "display_capabilities", None)
            settled_replay = getattr(capabilities, "settled_replay", None)
            return {
                "available": False,
                "reason": getattr(settled_replay, "reason", None) or "writer_failed",
            }

    def prompt(
        self,
        params: Mapping[str, Any] | None,
        *,
        on_message: SDKMessageCallback | None = None,
        on_kernel_event: KernelEventCallback | None = None,
    ) -> dict[str, Any]:
        params = params or {}
        text = _non_empty_str(params.get("text")) or _non_empty_str(params.get("prompt"))
        if not text:
            raise ValueError("prompt text is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            if record.running:
                raise GatewaySessionBusyError(
                    "RaygentSession already has an active turn; wait for the "
                    "current run to finish before submitting another prompt."
                )
            if record.session_operation_running:
                raise GatewaySessionBusyError(
                    "RaygentSession has an active session operation; wait for "
                    "it to finish before submitting another prompt."
                )
            if record.checkpoint_restore_running:
                raise RuntimeError("session has a checkpoint restore in progress")
            _append_transcript_message(record, "user", text)
            record.running = True
        deferred_assistant_messages: list[object] = []

        def route_message(message: object) -> None:
            if _field_value(message, "type") == "assistant":
                deferred_assistant_messages.append(message)
            elif on_message is not None:
                on_message(message)

        callbacks = _run_callbacks(
            route_message if on_message is not None else None,
            on_kernel_event,
        )
        try:
            result = self._async_runtime.run(
                _run_until_result(record.session, text, callbacks=callbacks)
            )
            self._drain_display_delivery(record)
            if on_message is not None:
                for message in deferred_assistant_messages:
                    on_message(message)
            with self._lock:
                if not record.messages or record.messages[-1].get("role") == "user":
                    _append_transcript_message(record, "assistant", getattr(result, "result", None))
                usage = _update_record_usage(record, result)
            response = {
                "ok": True,
                "session_id": record.session_id,
                "subtype": getattr(result, "subtype", None),
                "result": getattr(result, "result", None),
            }
            if usage is not None:
                response["usage"] = usage
            return response
        finally:
            catalog_record: GatewaySessionRecord | None = None
            with self._lock:
                record.running = False
                record.last_active_at = time.time()
                catalog_record = record
            if catalog_record is not None:
                catalog_record.catalog_warnings = self._upsert_catalog_record(
                    catalog_record,
                    status="live",
                )

    def abort(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        abort = getattr(record.session, "abort", None)
        if callable(abort):
            abort()
        else:
            handles = getattr(record.session, "handles", None)
            abort_event = getattr(handles, "abort_event", None)
            set_abort = getattr(abort_event, "set", None)
            if not callable(set_abort):
                raise TypeError("attached Raygent session does not expose abort()")
            set_abort()
        return {"ok": True, "session_id": record.session_id}

    def delegation_status(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            active = _active_subagent_rows(record)
        return {
            "active": active,
            "durable": _runtime_task_store(record) is not None,
            "pause_supported": False,
            "paused": False,
            "session_id": record.session_id,
        }

    def delegation_pause(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        paused = _bool_param(params.get("paused"))
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        return {
            "ok": False,
            "pause_supported": False,
            "paused": False,
            "requested_paused": paused,
            "session_id": record.session_id,
            "warning": "delegation pause is not supported by this Raygent runtime",
        }

    def subagent_interrupt(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        subagent_id = _non_empty_str(params.get("subagent_id")) or _non_empty_str(
            params.get("task_id")
        )
        if subagent_id is None:
            raise ValueError("subagent_id is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        result = _stop_subagent_task(record, subagent_id)
        result["session_id"] = record.session_id
        return result

    def spawn_tree_save(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        return _save_spawn_tree_snapshot(record, params)

    def spawn_tree_list(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        return _list_spawn_tree_snapshots(record, limit=_limit(params.get("limit"), default=30))

    def spawn_tree_load(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        token = _non_empty_str(params.get("token"))
        if token is None:
            raise ValueError("spawn-tree token is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        return _load_spawn_tree_snapshot(record, token)

    def record_assistant_message(self, session_id: str | None, text: object) -> None:
        if not session_id:
            return
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return
            _append_transcript_message(record, "assistant", text)

    def close(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            target = _non_empty_str(params.get("session_id")) or self._active_session_id
            record = self._sessions.get(target) if target else None
        if not target:
            return {"ok": True, "closed": False}
        if record is None:
            return {"ok": True, "closed": False}
        self._async_runtime.run(_close_attached_session(record.session))
        self._detach_display_subscription(record)
        closed_at = time.time()
        with self._lock:
            record.last_active_at = closed_at
        catalog_warnings = self._upsert_catalog_record(
            record,
            status="closed",
            closed_at=closed_at,
        )
        with self._lock:
            self._sessions.pop(target, None)
            if self._active_session_id == target:
                self._active_session_id = next(iter(self._sessions), None)
        response: dict[str, Any] = {"ok": True, "closed": True}
        if catalog_warnings:
            response["catalog_warnings"] = list(catalog_warnings)
        return response

    def close_all(self) -> None:
        """Best-effort close for every live session owned by the gateway."""

        with self._lock:
            session_ids = tuple(self._sessions)
        for session_id in session_ids:
            try:
                self.close({"session_id": session_id})
            except Exception:
                self._report_display_diagnostic(session_id, "session_close_failed")

    def _detach_display_subscription(self, record: GatewaySessionRecord) -> None:
        with self._lock:
            subscription = record.display_subscription
            consumer = record.display_consumer
        if subscription is not None:
            _close_display_subscription(subscription)
        if consumer is not None and not consumer.done():
            try:
                consumer.result(timeout=5)
            except Exception:
                consumer.cancel()
        with self._lock:
            if record.display_subscription is subscription:
                record.display_subscription = None
                record.display_consumer = None

    def active_list(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            current = _non_empty_str(params.get("current_session_id")) or self._active_session_id
            sessions = [
                {
                    "current": record.session_id == current,
                    "id": record.session_id,
                    "last_active": record.last_active_at,
                    "message_count": record.message_count,
                    "model": record.info.model,
                    "preview": _session_preview(record),
                    "session_key": record.session_id,
                    "started_at": record.created_at,
                    "status": "working" if record.running else "idle",
                    "title": record.title,
                }
                for record in sorted(
                    self._sessions.values(),
                    key=lambda item: item.last_active_at,
                    reverse=True,
                )
            ]
        return {"sessions": sessions}

    def activate(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            self._active_session_id = record.session_id
            record.last_active_at = time.time()
        payload = self._activation_with_display_replay(record)
        record.catalog_warnings = self._upsert_catalog_record(record, status="live")
        return payload

    def list_sessions(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        cwd = _non_empty_str(params.get("cwd")) or str(Path.cwd())
        limit = _limit_from_params(params.get("limit"))
        query = _non_empty_str(params.get("query")) or _non_empty_str(params.get("search"))
        result = self._catalog_store(cwd).list_records(limit=MAX_CATALOG_ITEMS)
        catalog_session_ids = tuple(record.session_id for record in result.records)
        with self._lock:
            live_ids = frozenset(self._sessions)
        index = _run_blocking(
            _read_session_index(
                cwd,
                limit=MAX_CATALOG_ITEMS,
                query=query,
                session_ids=catalog_session_ids,
            )
        )
        catalog_by_id = {record.session_id: record for record in result.records}
        indexed_main_ids = frozenset(
            session_id
            for record in index.records
            if (_non_empty_str(getattr(record, "branch_kind", None)) or "main") == "main"
            if _session_index_record_has_entries(record)
            if (session_id := _non_empty_str(getattr(record, "session_id", None)))
            is not None
        )
        indexed_main_warning_ids = frozenset(
            session_id
            for record in index.records
            if (_non_empty_str(getattr(record, "branch_kind", None)) or "main") == "main"
            if _session_index_record_has_entries(record)
            if tuple(getattr(record, "warnings", ()) or ())
            if (session_id := _non_empty_str(getattr(record, "session_id", None)))
            is not None
        )
        indexed_main_unreadable_ids = frozenset(
            session_id
            for record in index.records
            if (_non_empty_str(getattr(record, "branch_kind", None)) or "main") == "main"
            if not _session_index_record_has_entries(record)
            if tuple(getattr(record, "warnings", ()) or ())
            if (session_id := _non_empty_str(getattr(record, "session_id", None)))
            is not None
        )
        recovery_by_id = _catalog_recovery_availability(
            result.records,
            live_ids=live_ids,
            indexed_main_ids=indexed_main_ids,
            indexed_main_warning_ids=indexed_main_warning_ids,
            indexed_main_unreadable_ids=indexed_main_unreadable_ids,
        )
        display_index_records = tuple(
            record
            for record in index.records
            if not (
                (_non_empty_str(getattr(record, "branch_kind", None)) or "main") == "main"
                and (_non_empty_str(getattr(record, "session_id", None)) or "")
                in catalog_by_id
                and not _session_index_record_has_entries(record)
            )
        )
        indexed_session_ids = {
            _non_empty_str(getattr(record, "session_id", None))
            for record in display_index_records
            if (_non_empty_str(getattr(record, "branch_kind", None)) or "main") == "main"
            if _non_empty_str(getattr(record, "session_id", None)) is not None
        }
        sessions = [
            _session_index_list_item(
                record,
                catalog_record=catalog_by_id.get(
                    _non_empty_str(getattr(record, "session_id", None)) or ""
                ),
                live_ids=live_ids,
                recovery=recovery_by_id.get(
                    _non_empty_str(getattr(record, "session_id", None)) or ""
                ),
                matches=index.matches_by_branch_key.get(
                    _non_empty_str(getattr(record, "branch_key", None)) or ""
                )
                or (),
            )
            for record in display_index_records
        ]
        if query is None:
            sessions.extend(
                _session_list_item(
                    record,
                    live_ids=live_ids,
                    recovery=recovery_by_id.get(record.session_id),
                    index_status="not_indexed",
                )
                for record in result.records
                if record.session_id not in indexed_session_ids
            )
        sessions.sort(key=_session_list_sort_key)
        response_truncated = index.truncated or len(sessions) > limit
        sessions = sessions[:limit]
        response: dict[str, Any] = {
            "sessions": sessions,
        }
        warnings = (*result.warnings, *index.warnings)
        if warnings:
            response["warning"] = "; ".join(warnings[:3])
        if response_truncated:
            response["truncated"] = True
        if query is not None:
            response["query"] = query
        return response

    def activity(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        requested_cwd = _non_empty_str(params.get("cwd"))
        requested_session_id = _non_empty_str(params.get("session_id"))
        session_id = requested_session_id
        record: GatewaySessionRecord | None = None
        if not session_id:
            with self._lock:
                record = (
                    self._sessions.get(self._active_session_id)
                    if self._active_session_id
                    else None
                )
                session_id = record.session_id if record is not None else None
        else:
            with self._lock:
                record = self._sessions.get(session_id)
        if not session_id:
            raise ValueError("session_id is required")
        cwd = (
            record.info.cwd
            if record is not None and record.info.cwd
            else requested_cwd or str(Path.cwd())
        )
        agent_id = _non_empty_str(params.get("agent_id"))
        runtime_session_id = _non_empty_str(params.get("runtime_session_id"))
        after_sequence = _activity_after_sequence(params.get("after_sequence"))
        limit = _activity_limit_from_params(params.get("limit"))
        return _run_blocking(
            _read_session_activity(
                cwd,
                session_id=session_id,
                agent_id=agent_id,
                runtime_session_id=runtime_session_id,
                after_sequence=after_sequence,
                limit=limit,
            )
        )

    def most_recent(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        _ = params
        with self._lock:
            record = (
                self._sessions.get(self._active_session_id)
                if self._active_session_id
                else None
            )
            if record is None:
                return {"session_id": None, "source": "live"}
            return {
                "session_id": record.session_id,
                "source": "live",
                "started_at": record.created_at,
                "title": record.title,
            }

    def resume(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        session_id = _non_empty_str(params.get("session_id"))
        cwd = _non_empty_str(params.get("cwd")) or str(Path.cwd())
        if not session_id:
            raise ValueError("session_id is required")
        with self._lock:
            record = self._sessions.get(session_id)
            if record is not None:
                self._active_session_id = record.session_id
                record.last_active_at = time.time()
        if record is not None:
            payload = self._activation_with_display_replay(record)
            payload["resumed"] = record.session_id
            return payload
        catalog_record = self._catalog_store(cwd).get(session_id)
        if catalog_record is None:
            raise LookupError(
                "session not found in live gateway sessions or the current "
                "workspace catalog"
            )
        plan = _run_blocking(plan_session_recovery(catalog_record, workspace_root=cwd))
        if not plan.recoverable:
            raise LookupError(_recovery_unavailable_message(plan))
        record, recovery_payload = self._recover_catalog_record(
            catalog_record,
            cwd=cwd,
            plan=plan,
        )
        with self._lock:
            existing = self._sessions.get(session_id)
            if existing is None:
                self._sessions[record.session_id] = record
                self._active_session_id = record.session_id
                record.last_active_at = time.time()
            else:
                self._active_session_id = existing.session_id
                existing.last_active_at = time.time()
        if existing is not None:
            self._async_runtime.run(_close_attached_session(record.session))
            payload = self._activation_with_display_replay(existing)
            payload["resumed"] = existing.session_id
            return payload
        self._attach_display_subscription(record)
        payload = self._activation_with_display_replay(record)
        catalog_warnings = self._upsert_catalog_record(record, status="live")
        record.catalog_warnings = catalog_warnings
        payload["resumed"] = record.session_id
        payload["recovered"] = True
        payload["recovery"] = recovery_payload
        if catalog_warnings:
            payload["catalog_warnings"] = list(catalog_warnings)
        return payload

    def delete(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        session_id = _non_empty_str(params.get("session_id"))
        if not session_id:
            raise ValueError("session_id is required")
        with self._lock:
            if session_id in self._sessions:
                raise PermissionError(
                    "live gateway sessions must be closed with session.close"
                )
        cwd = _non_empty_str(params.get("cwd")) or str(Path.cwd())
        result = self._catalog_store(cwd).delete(session_id)
        if not result.ok:
            raise LookupError("session catalog row not found")
        response: dict[str, Any] = {"deleted": session_id}
        if result.warnings:
            response["warning"] = "; ".join(result.warnings[:3])
        return response

    def model_options(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._sessions.get(
                _non_empty_str(params.get("session_id")) or self._active_session_id or ""
            )
            current_model = record.info.model if record is not None else "raygent-gateway-fake"
            current_profile = record.info.profile_name if record is not None else None

        cwd = (
            record.info.cwd
            if record is not None and record.info.cwd
            else _non_empty_str(params.get("cwd")) or str(Path.cwd())
        )
        workspace_profile = resolve_workspace_profile(cwd)
        response: dict[str, Any] = {
            "model": current_model,
            "provider": current_profile or "",
            "providers": _model_option_providers(
                current_model=current_model,
                current_profile=current_profile,
            ),
            "presets": _raygent_preset_descriptors(),
        }
        trust = mcp_trust_payload(cwd, profile=workspace_profile)
        if trust is not None:
            response["mcp_trust"] = trust
        return response

    def preset_options(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        _ = params
        return {"presets": _raygent_preset_descriptors()}

    def permission_rules(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        store = _permission_policy_store(record.session)
        if store is None:
            return {
                "enabled": False,
                "revoke_supported": False,
                "rules": [],
                "session_id": record.session_id,
                "warning": "permission policy store is not available for this session",
            }
        records = _run_blocking(
            store.list_rules(
                session_id=record.session_id,
                include_persistent=True,
            )
        )
        return {
            "enabled": True,
            "revoke_supported": False,
            "revoke_unavailable_reason": (
                "Raygent permission policy store does not expose revoke yet"
            ),
            "rules": [_permission_policy_record_payload(item) for item in records],
            "session_id": record.session_id,
        }

    def permission_revoke(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        _ = _non_empty_str(params.get("policy_id")) or _non_empty_str(params.get("rule"))
        return {
            "ok": False,
            "supported": False,
            "message": "Raygent permission policy store does not expose revoke yet",
        }

    def usage(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            return _usage_response_payload(record)

    def compress(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        focus_topic = _non_empty_str(params.get("focus_topic"))
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            if record.running:
                raise GatewaySessionBusyError(
                    "RaygentSession already has an active turn; wait for the "
                    "current run to finish before compacting the session."
                )
            if record.session_operation_running:
                raise GatewaySessionBusyError(
                    "RaygentSession already has an active session operation."
                )
            if record.checkpoint_restore_running:
                raise GatewaySessionBusyError("session has a checkpoint restore in progress")
            record.session_operation_running = True
        try:
            return self._compress_record(record, focus_topic=focus_topic)
        finally:
            with self._lock:
                record.session_operation_running = False
                record.last_active_at = time.time()

    def save(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        export_format = (_non_empty_str(params.get("format")) or "markdown").lower()
        if export_format not in {"markdown", "md"}:
            raise ValueError("only markdown transcript export is supported")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        return _export_record_markdown(record)

    def last_assistant(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        row, source, warnings = _last_assistant_export_row(record)
        if row is None:
            response: dict[str, Any] = {
                "available": False,
                "session_id": record.session_id,
                "source": source,
            }
        else:
            response = {
                "available": True,
                "session_id": record.session_id,
                "source": source,
                "text": row["text"],
            }
        if warnings:
            response["warnings"] = warnings[:8]
        return response

    def copy_text(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        if "assistant_ordinal" in params:
            assistant_ordinal = _optional_int(params.get("assistant_ordinal"))
            if assistant_ordinal is None or assistant_ordinal < 1:
                raise ValueError("session.copy_text assistant_ordinal must be a positive integer")
            row, source, warnings = _assistant_export_row_by_ordinal(
                record,
                assistant_ordinal,
            )
            response: dict[str, Any] = {
                "assistant_ordinal": assistant_ordinal,
                "available": row is not None,
                "session_id": record.session_id,
                "source": source,
            }
            if row is not None:
                response["text"] = row["text"]
            if warnings:
                response["warnings"] = warnings[:8]
            return response
        raw_text = params.get("text")
        if not isinstance(raw_text, str):
            raise ValueError("session.copy_text text must be a string")
        text = _safe_transcript_text(raw_text, max_chars=None)
        return {
            "available": bool(text),
            "session_id": record.session_id,
            "text": text,
        }

    def artifact_list(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        limit = _artifact_limit(params.get("limit"))
        task_entries, task_enabled, task_warnings = _task_output_artifact_entries(
            record,
            limit=limit,
        )
        remaining = max(0, limit - len(task_entries))
        checkpoint_entries, checkpoint_enabled, checkpoint_warnings = (
            _checkpoint_artifact_entries(record, limit=remaining)
            if remaining
            else ([], _checkpoint_service(record) is not None, [])
        )
        entries = [*task_entries, *checkpoint_entries]
        warnings = [*task_warnings, *checkpoint_warnings]
        enabled = task_enabled or checkpoint_enabled
        response: dict[str, Any] = {
            "enabled": enabled,
            "entries": entries,
            "session_id": record.session_id,
            "sources": {
                "checkpoints": checkpoint_enabled,
                "task_output": task_enabled,
            },
            "truncated": len(entries) >= limit,
        }
        if warnings:
            response["warnings"] = warnings[:8]
            response["warning"] = warnings[0]
        elif enabled and not entries:
            response["warning"] = "no artifacts found for this session yet"
        elif not enabled:
            response["warning"] = "artifact browsing is not available for this session"
        return response

    def artifact_open(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        artifact_id = _artifact_id_from_params(params)
        if artifact_id is None:
            raise ValueError("artifact id is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        if artifact_id.startswith("checkpoint:"):
            checkpoint_id = artifact_id.split(":", 1)[1]
            return _open_checkpoint_artifact(record, checkpoint_id, params=params)
        checkpoint_id = _non_empty_str(params.get("checkpoint_id"))
        if checkpoint_id:
            return _open_checkpoint_artifact(record, checkpoint_id, params=params)
        return _open_task_output_artifact(record, artifact_id, params=params)

    def record_context_usage_event(
        self, event: object
    ) -> tuple[str, dict[str, Any]] | None:
        update = _context_usage_payload_from_kernel_event(event)
        if update is None:
            return None
        session_id = _non_empty_str(_field_value(event, "session_id"))
        if session_id is None:
            return None
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return None
            usage = _apply_record_usage_update(record, update)
            return record.session_id, usage

    def record_tool_catalog_event(
        self, event: object
    ) -> tuple[str, dict[str, Any]] | None:
        inventory = _tool_inventory_payload_from_kernel_event(event)
        if inventory is None:
            return None
        session_id = _non_empty_str(_field_value(event, "session_id"))
        if session_id is None:
            return None
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return None
            if _non_empty_str(_field_value(event, "agent_id")) != _session_root_agent_id(
                record.session
            ):
                return None
            record.info = replace(
                record.info,
                tool_inventory=inventory,
                tools=_tool_inventory_tools(inventory),
            )
            return record.session_id, record.info.payload()

    def _compress_record(
        self,
        record: GatewaySessionRecord,
        *,
        focus_topic: str | None,
    ) -> dict[str, Any]:
        engine = getattr(record.session, "engine", None)
        deps = getattr(record.session, "deps", None)
        config = getattr(record.session, "config", None)
        ctx = getattr(record.session, "ctx", None)
        compactor = getattr(deps, "reactive_compact", None)
        messages = list(getattr(engine, "_messages", ()) or ())
        before_messages = len(messages)
        if engine is None or deps is None or config is None or ctx is None or not callable(compactor):
            return _compress_noop_response(
                record,
                "manual compaction is not available for this Raygent session",
                note="Raygent did not expose the advanced compaction handles this session.",
                before_messages=before_messages,
                focus_topic=focus_topic,
            )
        if before_messages < 2:
            return _compress_noop_response(
                record,
                "nothing to compress yet",
                before_messages=before_messages,
                focus_topic=focus_topic,
            )

        try:
            pending = compactor(
                list(messages),
                _manual_compaction_state(engine, messages),
                config,
                ctx,
            )
            if not inspect.isawaitable(pending):
                raise TypeError("manual compactor must return an awaitable")
            result = self._async_runtime.run(cast(Awaitable[object], pending))
        except Exception as exc:
            return _compress_noop_response(
                record,
                "manual compaction did not run",
                note=_safe_transcript_text(str(exc)) or type(exc).__name__,
                before_messages=before_messages,
                focus_topic=focus_topic,
            )
        if result is None:
            return _compress_noop_response(
                record,
                "manual compaction is unavailable",
                note="Raygent did not return a compaction result; compaction may be disabled for this session.",
                before_messages=before_messages,
                focus_topic=focus_topic,
            )

        post_messages = _post_compact_messages(result)
        if not post_messages:
            return _compress_noop_response(
                record,
                "manual compaction produced no retained messages",
                before_messages=before_messages,
                focus_topic=focus_topic,
            )

        _apply_manual_compaction_to_engine(
            engine,
            result,
            post_messages,
            run_awaitable=self._async_runtime.run,
        )
        hydrated = _hydrate_transcript_messages(
            post_messages,
            limit=_MAX_LIVE_TRANSCRIPT_MESSAGES,
        )
        with self._lock:
            record.messages = list(hydrated)
            record.message_count_base = 0
            record.message_count = len(record.messages)
            if record.messages:
                record.preview = _session_preview(record)
            record.compressions += 1
            usage = _usage_payload_after_compaction(record, engine, result)
            record.last_active_at = time.time()
            info = _activation_payload(record)["info"]

        before_tokens = _optional_int(_field_value(result, "pre_compact_token_count"))
        after_tokens = (
            _optional_int(_field_value(result, "true_post_compact_token_count"))
            or _optional_int(_field_value(result, "post_compact_token_count"))
        )
        token_line = None
        if before_tokens is not None and after_tokens is not None:
            token_line = f"{before_tokens:,} -> {after_tokens:,} tokens"
        note = (
            "focus topic is recorded as operator context only; Raygent's current "
            "manual compactor does not accept a focus-topic parameter."
            if focus_topic
            else None
        )
        headline = (
            _non_empty_str(_field_value(result, "user_display_message"))
            or _non_empty_str(_field_value(_field_value(result, "boundary"), "summary"))
            or "session transcript compressed"
        )
        return {
            "after_messages": len(post_messages),
            "after_tokens": after_tokens,
            "before_messages": before_messages,
            "before_tokens": before_tokens,
            "info": info,
            "messages": [dict(row) for row in record.messages],
            "removed": max(before_messages - len(post_messages), 0),
            "session_id": record.session_id,
            "summary": {
                "headline": headline,
                "noop": False,
                "note": note,
                "token_line": token_line,
            },
            "usage": usage,
        }

    def rollback_list(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        service = _checkpoint_service(record)
        if service is None:
            return _rollback_disabled(record.session_id)
        limit = _limit_from_params(params.get("limit"))
        checkpoints = _run_blocking(service.list_checkpoints(limit=limit))
        status = _run_blocking(service.checkpoint_status())
        return {
            "enabled": True,
            "checkpoints": [
                _checkpoint_record_payload(checkpoint)
                for checkpoint in tuple(checkpoints)
            ],
            "session_id": record.session_id,
            "status": _checkpoint_status_payload(status),
        }

    def rollback_diff(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        checkpoint_id = _checkpoint_id_from_params(params)
        if not checkpoint_id:
            raise ValueError("checkpoint hash is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        service = _checkpoint_service(record)
        if service is None:
            return _rollback_disabled(record.session_id)
        preview = _run_blocking(
            service.preview_restore(
                checkpoint_id,
                paths=_rollback_paths(params),
                context=_rollback_context(params.get("context")),
                delete_created=_bool_param(params.get("delete_created")),
            )
        )
        if preview is None:
            return {
                "enabled": True,
                "found": False,
                "hash": checkpoint_id,
                "message": "checkpoint not found or preview unavailable",
                "session_id": record.session_id,
            }
        return _rollback_preview_payload(preview, session_id=record.session_id)

    def rollback_restore(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        checkpoint_id = _checkpoint_id_from_params(params)
        if not checkpoint_id:
            raise ValueError("checkpoint hash is required")
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            if record.running or record.checkpoint_restore_running:
                return _rollback_running(record.session_id)
            record.checkpoint_restore_running = True
        try:
            return self._restore_checkpoint(record, checkpoint_id, params=params)
        finally:
            with self._lock:
                if self._sessions.get(record.session_id) is record:
                    record.checkpoint_restore_running = False

    def rollback_undo(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            if record.running or record.checkpoint_restore_running:
                return _rollback_running(record.session_id)
            record.checkpoint_restore_running = True
        try:
            service = _checkpoint_service(record)
            if service is None:
                return {
                    **_rollback_disabled(record.session_id),
                    "success": False,
                    "message": "checkpoints are not enabled for this session",
                }
            checkpoints = tuple(_run_blocking(service.list_checkpoints(limit=1)))
            if not checkpoints:
                return {
                    "enabled": True,
                    "success": False,
                    "message": "no checkpoints found",
                    "session_id": record.session_id,
                }
            return self._restore_checkpoint(
                record,
                str(getattr(checkpoints[0], "checkpoint_id", "")),
                params=params,
                latest=True,
            )
        finally:
            with self._lock:
                if self._sessions.get(record.session_id) is record:
                    record.checkpoint_restore_running = False

    def _restore_checkpoint(
        self,
        record: GatewaySessionRecord,
        checkpoint_id: str,
        *,
        params: Mapping[str, Any],
        latest: bool = False,
    ) -> dict[str, Any]:
        service = _checkpoint_service(record)
        if service is None:
            return {
                **_rollback_disabled(record.session_id),
                "success": False,
                "message": "checkpoints are not enabled for this session",
            }
        paths = _rollback_paths(params)
        delete_created = _bool_param(params.get("delete_created"))
        preview = _run_blocking(
            service.preview_restore(
                checkpoint_id,
                paths=paths,
                delete_created=delete_created,
            )
        )
        if preview is None:
            return {
                "enabled": True,
                "success": False,
                "hash": checkpoint_id,
                "message": "checkpoint not found or restore unavailable",
                "session_id": record.session_id,
            }
        ok = bool(
            _run_blocking(
                service.restore_paths(
                    checkpoint_id,
                    paths=paths,
                    delete_created=delete_created,
                )
            )
        )
        response = _rollback_preview_payload(preview, session_id=record.session_id)
        response.update(
            {
                "history_removed": 0,
                "latest": latest,
                "message": (
                    "restored latest checkpoint"
                    if latest and ok
                    else "restored checkpoint"
                    if ok
                    else "checkpoint restore failed"
                ),
                "restored_to": checkpoint_id if ok else None,
                "success": ok,
            }
        )
        return response

    def setup_status(self) -> dict[str, Any]:
        workspace_profile = resolve_workspace_profile(Path.cwd())
        workspace_capabilities = resolve_workspace_capabilities(
            Path.cwd(),
            profile=workspace_profile,
        )
        provider_rows = _model_option_providers(
            current_model="raygent-gateway-fake",
            current_profile=None,
        )
        readiness = [
            _setup_readiness_row(provider)
            for provider in provider_rows
            if provider.get("slug") != "custom"
        ]
        ready_profiles = [
            str(provider["slug"])
            for provider in readiness
            if provider.get("ready") is True
        ]
        return {
            "provider_configured": True,
            "provider_mode": "real" if ready_profiles else "fake",
            "real_provider_configured": bool(ready_profiles),
            "ready_provider_profiles": ready_profiles,
            "provider_readiness": readiness,
            "mcp_servers": resolve_mcp_gateway_status(
                Path.cwd(),
                profile=workspace_profile,
            ),
            "workspace_capabilities": workspace_capabilities.payload(),
            "workspace_profile": workspace_profile.payload(),
        }

    def reload_mcp(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        cwd = record.info.cwd or str(Path.cwd())
        workspace_profile = resolve_workspace_profile(cwd)
        configured_rows = resolve_mcp_gateway_status(cwd, profile=workspace_profile)
        active_rows = [dict(row) for row in record.info.mcp_servers or ()]
        return {
            "active_mcp_servers": active_rows,
            "configured_mcp_servers": configured_rows,
            "message": (
                "Workspace MCP configuration refreshed for new sessions; "
                "the active session is unchanged."
            ),
            "scope": "next_session",
            "session_id": record.session_id,
            "status": "configuration_refreshed",
        }

    def tools_configure(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        action = _non_empty_str(params.get("action"))
        if action not in {"disable", "enable"}:
            raise ValueError("tools.configure action must be 'enable' or 'disable'")
        raw_names = params.get("names")
        names = [
            item.strip()
            for item in raw_names
            if isinstance(item, str) and item.strip()
        ] if isinstance(raw_names, list) else []
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
        requested = list(dict.fromkeys(names))
        return {
            "action": action,
            "changed": [],
            "message": (
                "Active tool mutation is not supported. Raygent owns the "
                "live catalog; change workspace configuration or preset and "
                "start a new session."
            ),
            "requested": requested,
            "reset": False,
            "session_id": record.session_id,
            "status": "unsupported",
        }

    def set_model(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        parsed = _parse_model_selection(params.get("value"))
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            if record.usage is not None:
                record.usage = {**record.usage, "model": parsed.model}
            record.info = replace(
                record.info,
                model=parsed.model,
                profile_name=parsed.provider or record.info.profile_name,
                usage=record.usage,
            )
            record.last_active_at = time.time()
            payload = record.info.payload()
        record.catalog_warnings = self._upsert_catalog_record(record, status="live")

        response: dict[str, Any] = {
            "info": payload,
            "value": parsed.model,
        }
        if parsed.warning:
            response["warning"] = parsed.warning
        return response

    def title(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        with self._lock:
            record = self._record_for(_non_empty_str(params.get("session_id")))
            title = _non_empty_str(params.get("title"))
            if title is not None:
                record.title = title
                record.last_active_at = time.time()
            response = {
                "pending": False,
                "session_key": record.session_id,
                "title": record.title,
            }
        if title is not None:
            record.catalog_warnings = self._upsert_catalog_record(
                record,
                status="live",
            )
        return response

    def _catalog_store(self, workspace_root: str | Path) -> SessionCatalogStore:
        return self._catalog_store_factory(workspace_root)

    def _recover_catalog_record(
        self,
        catalog_record: SessionCatalogRecord,
        *,
        cwd: str | Path,
        plan: SessionRecoveryPlan,
    ) -> tuple[GatewaySessionRecord, dict[str, Any]]:
        create_params = dict(plan.create_params)
        create_params["cwd"] = str(cwd)
        create_params["session_id"] = catalog_record.session_id
        record = self._build_session_record(
            create_params,
            apply_workspace_defaults=False,
        )
        record.created_at = catalog_record.created_at
        record.title = catalog_record.title
        record.preview = catalog_record.preview
        record.message_count_base = catalog_record.message_count
        record.message_count = catalog_record.message_count
        try:
            recovered_session, recovery_payload, hydrated = self._async_runtime.run(
                _resume_raygent_session(
                    record.session,
                    session_id=catalog_record.session_id,
                    plan=plan,
                )
            )
        except Exception as exc:
            try:
                self._async_runtime.run(_close_attached_session(record.session))
            finally:
                raise RuntimeError(_recovery_failure_message(exc)) from exc
        record.session = recovered_session
        record.info = replace(
            record.info,
            display=_session_display_info(recovered_session),
        )
        record.messages = list(hydrated)
        record.message_count_base = max(catalog_record.message_count - len(record.messages), 0)
        record.message_count = record.message_count_base + len(record.messages)
        return record, recovery_payload

    def _upsert_catalog_record(
        self,
        record: GatewaySessionRecord,
        *,
        status: str,
        closed_at: float | None = None,
    ) -> tuple[str, ...]:
        if not record.catalog_enabled:
            return ()
        try:
            catalog_record = _catalog_record_from_gateway_record(
                record,
                status=status,
                closed_at=closed_at,
            )
            result = self._catalog_store(record.info.cwd or Path.cwd()).upsert(catalog_record)
            return result.warnings
        except Exception as exc:  # catalog failures must not break live sessions
            return (_catalog_warning(exc),)

    def _record_for(self, session_id: str | None) -> GatewaySessionRecord:
        selected = session_id or self._active_session_id
        if not selected or selected not in self._sessions:
            raise LookupError("no active Raygent session")
        return self._sessions[selected]

    def _raygent_factory(self) -> RaygentCreateFactory:
        if self._create_raygent is not None:
            return self._create_raygent
        try:
            from raygent_harness.sdk import create_raygent
        except ImportError as exc:  # pragma: no cover - environment guard
            raise RuntimeError(
                "raygent_harness.sdk is unavailable; install or expose the sibling "
                "Raygent checkout before creating a gateway session"
            ) from exc
        return create_raygent


def _install_permission_record_stores(session: object, *, cwd: str) -> None:
    deps = getattr(session, "deps", None)
    if deps is None:
        return
    try:
        from raygent_harness.services.permission_records import (
            JsonlPermissionPolicyStore,
            JsonlPermissionRequestStore,
        )
    except Exception:
        return
    if getattr(deps, "permission_request_store", None) is None:
        try:
            deps.permission_request_store = JsonlPermissionRequestStore(
                base_dir=permission_record_dir(cwd)
            )
        except Exception:
            pass
    if getattr(deps, "permission_policy_store", None) is None:
        try:
            deps.permission_policy_store = JsonlPermissionPolicyStore(
                base_dir=permission_record_dir(cwd)
            )
        except Exception:
            pass


def _permission_policy_store(session: object) -> object | None:
    deps = getattr(session, "deps", None)
    if deps is None:
        return None
    store = getattr(deps, "permission_policy_store", None)
    return store if callable(getattr(store, "list_rules", None)) else None


def _permission_policy_record_payload(record: object) -> dict[str, Any]:
    return {
        "behavior": _non_empty_str(getattr(record, "behavior", None)) or "",
        "created_at": getattr(record, "created_at", None),
        "policy_id": _non_empty_str(getattr(record, "policy_id", None)) or "",
        "request_id": _non_empty_str(getattr(record, "request_id", None)) or "",
        "rule": _bounded_policy_text(getattr(record, "rule", "")),
        "scope": _non_empty_str(getattr(record, "scope", None)) or "",
        "source": _non_empty_str(getattr(record, "source", None)) or "",
    }


def _update_record_usage(
    record: GatewaySessionRecord,
    result: object,
) -> dict[str, Any] | None:
    subtype = _non_empty_str(_field_value(result, "subtype"))
    if subtype is not None:
        record.last_result_subtype = subtype

    usage = _field_value(result, "usage")
    if usage is None:
        return None

    input_tokens = max(0, _optional_int(_field_value(usage, "input_tokens")) or 0)
    output_tokens = max(0, _optional_int(_field_value(usage, "output_tokens")) or 0)
    cache_write_tokens = max(
        0,
        _optional_int(_field_value(usage, "cache_creation_input_tokens")) or 0,
    )
    cache_read_tokens = max(
        0,
        _optional_int(_field_value(usage, "cache_read_input_tokens")) or 0,
    )
    cost_usd = _optional_float(_field_value(usage, "cost_usd"))
    cost_status = _non_empty_str(_field_value(usage, "cost_status"))
    cost_source = _non_empty_str(_field_value(usage, "cost_source"))
    usage_present = (
        bool(input_tokens or output_tokens or cache_write_tokens or cache_read_tokens)
        or cost_usd is not None
        or cost_status is not None
        or cost_source is not None
    )
    turns = _optional_int(_field_value(result, "num_turns"))
    if turns is None:
        turns = 1 if usage_present else 0
    else:
        turns = max(0, turns)
    record.usage_call_count += turns

    budget_exceeded = record.last_result_subtype == "error_max_budget_usd"
    payload: dict[str, Any] = {
        "budget_exceeded": budget_exceeded,
        "cache_read": cache_read_tokens,
        "cache_write": cache_write_tokens,
        "calls": record.usage_call_count,
        "input": input_tokens,
        "model": record.info.model,
        "output": output_tokens,
        "total": input_tokens + output_tokens + cache_write_tokens + cache_read_tokens,
    }
    if cost_usd is not None:
        payload["cost_usd"] = cost_usd
    if cost_status is not None:
        payload["cost_status"] = cost_status
    if cost_source is not None:
        payload["cost_source"] = cost_source
    if record.last_result_subtype is not None:
        payload["last_result_subtype"] = record.last_result_subtype
    _carry_record_usage_fields(record, payload)
    _add_budget_config_payload(payload, record)

    record.usage = payload
    record.info = replace(record.info, usage=payload)
    return dict(payload)


def _usage_response_payload(record: GatewaySessionRecord) -> dict[str, Any]:
    payload = dict(
        record.usage
        or {
            "budget_exceeded": False,
            "cache_read": 0,
            "cache_write": 0,
            "calls": record.usage_call_count,
            "input": 0,
            "model": record.info.model,
            "output": 0,
            "total": 0,
        }
    )
    payload["calls"] = record.usage_call_count
    payload["model"] = record.info.model
    if record.last_result_subtype is not None:
        payload["last_result_subtype"] = record.last_result_subtype
        payload["budget_exceeded"] = record.last_result_subtype == "error_max_budget_usd"
    else:
        payload.setdefault("budget_exceeded", False)
    _carry_record_usage_fields(record, payload)
    _add_budget_config_payload(payload, record)
    return payload


def _apply_record_usage_update(
    record: GatewaySessionRecord,
    update: Mapping[str, Any],
) -> dict[str, Any]:
    payload = _usage_response_payload(record)
    for key, value in update.items():
        if value is not None:
            payload[key] = value
    _carry_record_usage_fields(record, payload)
    _add_budget_config_payload(payload, record)
    record.usage = payload
    record.info = replace(record.info, usage=payload)
    return dict(payload)


def _carry_record_usage_fields(
    record: GatewaySessionRecord,
    payload: dict[str, Any],
) -> None:
    current = record.usage or {}
    for key in ("context_max", "context_percent", "context_used"):
        if key in current and key not in payload:
            payload[key] = current[key]
    if record.compressions > 0:
        payload["compressions"] = record.compressions


def _context_usage_payload_from_kernel_event(event: object) -> dict[str, int] | None:
    if _field_value(event, "type") != "model.request.started":
        return None
    policy = _non_empty_str(_field_value(event, "content_policy")) or "metadata_only"
    if policy not in {"metadata_only", "redacted"}:
        return None
    data = _field_value(event, "data")
    if not isinstance(data, Mapping):
        return None
    budget = data.get("budget")
    if not isinstance(budget, Mapping):
        return None
    context_max = _optional_int(budget.get("context_window"))
    context_used = _optional_int(budget.get("input_token_count"))
    if context_max is None or context_max <= 0 or context_used is None or context_used < 0:
        return None
    return {
        "context_max": context_max,
        "context_percent": round((context_used / context_max) * 100),
        "context_used": context_used,
    }


def _compress_noop_response(
    record: GatewaySessionRecord,
    headline: str,
    *,
    before_messages: int,
    focus_topic: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    usage = _usage_response_payload(record)
    if focus_topic and note is None:
        note = "focus topic was not used because no compaction ran."
    return {
        "after_messages": before_messages,
        "before_messages": before_messages,
        "info": _activation_payload(record)["info"],
        "messages": [dict(row) for row in record.messages],
        "removed": 0,
        "session_id": record.session_id,
        "summary": {
            "headline": headline,
            "noop": True,
            "note": note,
            "token_line": None,
        },
        "usage": usage,
    }


def _manual_compaction_state(engine: object, messages: list[object]) -> object:
    try:
        state_module = importlib.import_module("raygent_harness.core.state")
        state_type = getattr(state_module, "State")
        return state_type(
            messages=list(messages),
            usage=getattr(engine, "_total_usage", None),
            compact_boundaries=tuple(getattr(engine, "_compact_boundaries", ()) or ()),
        )
    except Exception:
        return SimpleNamespace(
            messages=list(messages),
            error_watermark=SimpleNamespace(tried_reduce_context=False),
            compact_boundaries=tuple(getattr(engine, "_compact_boundaries", ()) or ()),
        )


def _post_compact_messages(result: object) -> list[object]:
    try:
        compact_models = importlib.import_module("raygent_harness.services.compact.models")
        build_post_compact_messages = getattr(compact_models, "build_post_compact_messages")
        return list(build_post_compact_messages(result))
    except Exception:
        return [
            *list(_field_value(result, "summary_messages") or ()),
            *list(_field_value(result, "messages_to_keep") or ()),
            *list(_field_value(result, "attachments") or ()),
            *list(_field_value(result, "hook_results") or ()),
        ]


def _apply_manual_compaction_to_engine(
    engine: object,
    result: object,
    post_messages: list[object],
    *,
    run_awaitable: Callable[[Any], object],
) -> None:
    boundary_event = _field_value(result, "boundary")
    if boundary_event is not None:
        compact_boundary = _compact_boundary_from_result(boundary_event)
        if compact_boundary is not None:
            existing = tuple(getattr(engine, "_compact_boundaries", ()) or ())
            setattr(engine, "_compact_boundaries", (*existing, compact_boundary))
        record_boundary = getattr(engine, "_record_compact_boundary", None)
        if callable(record_boundary):
            run_awaitable(record_boundary(boundary_event))

    setattr(engine, "_messages", list(post_messages))
    track_usage = getattr(engine, "_track_usage", None)
    compaction_usage = _field_value(result, "compaction_usage")
    if callable(track_usage) and compaction_usage is not None:
        track_usage(compaction_usage)

    record_message = getattr(engine, "_record_transcript_message", None)
    if callable(record_message):
        for message in post_messages:
            run_awaitable(record_message(message))
    flush = getattr(engine, "_flush_transcript_store", None)
    if callable(flush):
        run_awaitable(flush())


def _compact_boundary_from_result(boundary_event: object) -> object | None:
    try:
        state_module = importlib.import_module("raygent_harness.core.state")
        compact_boundary_type = getattr(state_module, "CompactBoundary")
        return compact_boundary_type(
            message_index=_optional_int(_field_value(boundary_event, "message_index")) or 0,
            kind=_non_empty_str(_field_value(boundary_event, "kind")) or "autocompact",
            summary=_non_empty_str(_field_value(boundary_event, "summary")) or "",
        )
    except Exception:
        return None


def _usage_payload_after_compaction(
    record: GatewaySessionRecord,
    engine: object,
    result: object,
) -> dict[str, Any]:
    compaction_usage = _field_value(result, "compaction_usage")
    if compaction_usage is not None:
        record.usage_call_count += 1
    total_usage = getattr(engine, "_total_usage", None) or compaction_usage
    if total_usage is None:
        return _apply_record_usage_update(record, {})
    payload = _usage_payload_from_totals(record, total_usage)
    _carry_record_usage_fields(record, payload)
    _add_budget_config_payload(payload, record)
    record.usage = payload
    record.info = replace(record.info, usage=payload)
    return dict(payload)


def _usage_payload_from_totals(
    record: GatewaySessionRecord,
    usage: object,
) -> dict[str, Any]:
    input_tokens = max(0, _optional_int(_field_value(usage, "input_tokens")) or 0)
    output_tokens = max(0, _optional_int(_field_value(usage, "output_tokens")) or 0)
    cache_write_tokens = max(
        0,
        _optional_int(_field_value(usage, "cache_creation_input_tokens")) or 0,
    )
    cache_read_tokens = max(
        0,
        _optional_int(_field_value(usage, "cache_read_input_tokens")) or 0,
    )
    payload: dict[str, Any] = {
        "budget_exceeded": record.last_result_subtype == "error_max_budget_usd",
        "cache_read": cache_read_tokens,
        "cache_write": cache_write_tokens,
        "calls": record.usage_call_count,
        "input": input_tokens,
        "model": record.info.model,
        "output": output_tokens,
        "total": input_tokens + output_tokens + cache_write_tokens + cache_read_tokens,
    }
    cost_usd = _optional_float(_field_value(usage, "cost_usd"))
    cost_status = _non_empty_str(_field_value(usage, "cost_status"))
    cost_source = _non_empty_str(_field_value(usage, "cost_source"))
    if cost_usd is not None:
        payload["cost_usd"] = cost_usd
    if cost_status is not None:
        payload["cost_status"] = cost_status
    if cost_source is not None:
        payload["cost_source"] = cost_source
    if record.last_result_subtype is not None:
        payload["last_result_subtype"] = record.last_result_subtype
    return payload


def _export_record_markdown(record: GatewaySessionRecord) -> dict[str, Any]:
    rows, warnings, source = _export_transcript_rows(record)
    path = _default_markdown_export_path(record)
    body = _render_markdown_export(record, rows, warnings=warnings, source=source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return {
        "file": str(path),
        "format": "markdown",
        "message_count": len(rows),
        "source": source,
        "warnings": warnings,
    }


def _export_transcript_rows(
    record: GatewaySessionRecord,
) -> tuple[list[dict[str, str]], list[str], str]:
    warnings: list[str] = []
    store = getattr(record.session, "transcript_store", None)
    scope = getattr(record.session, "transcript_scope", None)
    if store is not None and scope is not None:
        try:
            if callable(getattr(store, "read_result", None)):
                result = _run_blocking(store.read_result(scope))
                entries = tuple(getattr(result, "entries", ()) or ())
                warnings.extend(
                    _safe_export_warning(item)
                    for item in tuple(getattr(result, "warnings", ()) or ())
                    if _safe_export_warning(item)
                )
            else:
                entries = tuple(_run_blocking(store.read_entries(scope)))
            rows = _rows_from_transcript_entries(entries, max_chars=None)
            if rows:
                return rows, warnings, "raygent_transcript"
        except Exception as exc:
            warning = _safe_export_warning(f"transcript store export failed: {exc}")
            if warning:
                warnings.append(warning)
    rows = [_safe_live_export_row(row, max_chars=None) for row in record.messages]
    return [row for row in rows if row is not None], warnings, "live_record"


def _last_assistant_export_row(
    record: GatewaySessionRecord,
) -> tuple[dict[str, str] | None, str, list[str]]:
    rows, warnings, source = _export_transcript_rows(record)
    for row in reversed(rows):
        if row.get("role") == "assistant" and row.get("text"):
            return row, source, warnings
    return None, source, warnings


def _assistant_export_row_by_ordinal(
    record: GatewaySessionRecord,
    assistant_ordinal: int,
) -> tuple[dict[str, Any] | None, str, list[str]]:
    store = getattr(record.session, "transcript_store", None)
    scope = getattr(record.session, "transcript_scope", None)
    if store is None or scope is None:
        return None, "unavailable", []
    try:
        from raygent_harness.services.transcript import load_session_replay

        replay = _run_blocking(load_session_replay(store, scope))
    except Exception as exc:
        warning = _safe_export_warning(f"transcript replay copy failed: {exc}")
        return None, "raygent_transcript_replay", [warning] if warning else []

    warnings = [
        warning
        for item in tuple(getattr(replay, "warnings", ()) or ())
        if (warning := _safe_export_warning(item))
    ]
    current_ordinal = 0
    for message in tuple(getattr(replay, "messages", ()) or ()):
        row = _visible_transcript_row(message, max_chars=None)
        if row is None or row.get("role") != "assistant" or not row.get("text"):
            continue
        current_ordinal += 1
        if current_ordinal == assistant_ordinal:
            return row, "raygent_transcript_replay", warnings
    return None, "raygent_transcript_replay", warnings


def _rows_from_transcript_entries(
    entries: tuple[object, ...],
    *,
    max_chars: int | None = _MAX_HYDRATED_MESSAGE_CHARS,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for entry in entries:
        row = _visible_transcript_row(
            _field_value(entry, "message"),
            max_chars=max_chars,
        )
        if row is not None:
            rows.append(row)
    return rows


def _safe_live_export_row(
    row: Mapping[str, Any],
    *,
    max_chars: int | None = _MAX_HYDRATED_MESSAGE_CHARS,
) -> dict[str, str] | None:
    role = _non_empty_str(row.get("role"))
    if role not in {"assistant", "system", "tool", "user"}:
        return None
    if role == "tool":
        return {
            "context": "tool result recorded",
            "name": _non_empty_str(row.get("name")) or "tool",
            "role": "tool",
        }
    text = _safe_transcript_text(str(row.get("text") or ""), max_chars=max_chars)
    if not text:
        return None
    return {"role": role, "text": text}


def _default_markdown_export_path(record: GatewaySessionRecord) -> Path:
    cwd = Path(record.info.cwd or ".").expanduser()
    name = _safe_filename_component(record.session_id)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return tui_export_dir(cwd) / f"{name}-{stamp}.md"


def _render_markdown_export(
    record: GatewaySessionRecord,
    rows: list[dict[str, str]],
    *,
    warnings: list[str],
    source: str,
) -> str:
    exported_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        "# Raygent Transcript Export",
        "",
        f"- Session: `{_markdown_inline(record.session_id)}`",
        f"- Model: `{_markdown_inline(record.info.model)}`",
        f"- Source: `{_markdown_inline(source)}`",
        f"- Exported: {exported_at}",
    ]
    if record.info.cwd:
        lines.append(f"- Workspace: `{_markdown_inline(_safe_transcript_text(record.info.cwd))}`")
    lines.extend(["", "## Conversation", ""])
    if not rows:
        lines.extend(["No transcript messages available.", ""])
    for index, row in enumerate(rows, start=1):
        role = row.get("role", "system")
        label = {
            "assistant": "Raygent",
            "system": "System",
            "tool": "Tool",
            "user": "User",
        }.get(role, "Message")
        lines.extend([f"### {index}. {label}", ""])
        if role == "tool":
            tool_name = _markdown_inline(row.get("name") or "tool")
            text = f"Tool result recorded: `{tool_name}`"
        else:
            text = row.get("text") or ""
        lines.extend([text, ""])
    if warnings:
        lines.extend(["## Warnings", ""])
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _safe_filename_component(value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")
    return safe or f"session-{uuid.uuid4().hex[:8]}"


def _markdown_inline(value: str) -> str:
    return value.replace("`", "'")


def _safe_export_warning(value: object) -> str:
    return _safe_transcript_text(str(value))[:300]


def _add_budget_config_payload(
    payload: dict[str, Any],
    record: GatewaySessionRecord,
) -> None:
    config = getattr(record.session, "config", None)
    budget = _field_value(config, "budget")
    if budget is None:
        return
    max_turns = _optional_int(_field_value(budget, "max_turns"))
    if max_turns is not None:
        payload["budget_max_turns"] = max_turns
    max_budget_usd = _optional_float(_field_value(budget, "max_budget_usd"))
    if max_budget_usd is not None:
        payload["budget_max_usd"] = max_budget_usd


def _field_value(value: object, key: str) -> object:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip():
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _session_supports_checkpoints(
    runtime_profile: GatewayRuntimeProfile,
    preset_profile: GatewayPresetProfile,
) -> bool:
    if preset_profile.enabled:
        return preset_profile.requires_permission_handler
    return runtime_profile.tools in {"file", "project"}


def _checkpoint_persistence_options(
    *,
    cwd: str,
    enable_runtime_tasks: bool = False,
) -> tuple[object | None, object | None]:
    service = _build_checkpoint_service(cwd)
    if service is None and not enable_runtime_tasks:
        return None, None
    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
    except Exception:
        return None, None
    options_factory = getattr(sdk_module, "RaygentPersistenceOptions", None)
    if not callable(options_factory):
        return None, None
    try:
        kwargs: dict[str, object] = {}
        if service is not None:
            kwargs["snapshot_service"] = service
        if enable_runtime_tasks:
            kwargs["enable_runtime_tasks"] = True
        return options_factory(**kwargs), service
    except Exception:
        return None, None


def _build_checkpoint_service(cwd: str) -> object | None:
    try:
        from raygent_harness.services.snapshot import GitSnapshotService
    except Exception:
        return None
    try:
        return GitSnapshotService(
            project_root=cwd,
            state_dir=snapshot_dir(cwd),
        )
    except Exception:
        return None


def _checkpoint_service(record: GatewaySessionRecord) -> object | None:
    if record.checkpoint_service is not None:
        return record.checkpoint_service
    handles = getattr(record.session, "handles", None)
    service = getattr(handles, "snapshot_service", None)
    if callable(getattr(service, "list_checkpoints", None)):
        return service
    return None


def _rollback_disabled(session_id: str) -> dict[str, Any]:
    return {
        "checkpoints": [],
        "enabled": False,
        "session_id": session_id,
        "warning": "checkpoints are not enabled for this session",
    }


def _rollback_running(session_id: str) -> dict[str, Any]:
    return {
        "busy": True,
        "enabled": True,
        "message": "cannot restore checkpoints while the session is running",
        "session_id": session_id,
        "success": False,
    }


def _checkpoint_record_payload(record: object) -> dict[str, Any]:
    checkpoint_id = _non_empty_str(getattr(record, "checkpoint_id", None)) or ""
    return {
        "checkpoint_id": checkpoint_id,
        "created_at": getattr(record, "created_at", None),
        "hash": checkpoint_id,
        "message": _bounded_policy_text(getattr(record, "label", "")),
        "sequence": getattr(record, "sequence", None),
        "status": _non_empty_str(getattr(record, "status", None)) or "",
        "timestamp": _timestamp_utc(getattr(record, "created_at", None)),
    }


def _checkpoint_status_payload(status: object) -> dict[str, Any]:
    warnings = [
        _catalog_warning_text(str(warning))
        for warning in tuple(getattr(status, "warnings", ()) or ())[:5]
    ]
    return {
        "active_count": getattr(status, "active_count", 0),
        "pruned_count": getattr(status, "pruned_count", 0),
        "store_exists": bool(getattr(status, "store_exists", False)),
        "warning_count": getattr(status, "warning_count", len(warnings)),
        "warnings": warnings,
    }


def _checkpoint_id_from_params(params: Mapping[str, Any]) -> str | None:
    return (
        _non_empty_str(params.get("hash"))
        or _non_empty_str(params.get("checkpoint_id"))
        or _non_empty_str(params.get("id"))
    )


def _rollback_paths(params: Mapping[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    raw_paths = params.get("paths", params.get("file_paths"))
    if isinstance(raw_paths, str):
        values.append(raw_paths)
    elif isinstance(raw_paths, (list, tuple)):
        values.extend(str(item) for item in raw_paths if _non_empty_str(item))
    for key in ("file_path", "path"):
        value = _non_empty_str(params.get(key))
        if value:
            values.append(value)
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _non_empty_str(value)
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
    return tuple(deduped)


def _rollback_context(value: object) -> int:
    if isinstance(value, bool):
        return 3
    try:
        parsed = int(value) if value is not None else 3
    except (TypeError, ValueError):
        return 3
    return max(0, min(parsed, 20))


def _bool_param(value: object, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "y", "on"}:
            return True
        if lowered in {"0", "false", "no", "n", "off"}:
            return False
    return default


def _rollback_preview_payload(
    preview: object,
    *,
    session_id: str,
) -> dict[str, Any]:
    checkpoint_id = _non_empty_str(getattr(preview, "checkpoint_id", None)) or ""
    changes = [_checkpoint_change_payload(change) for change in getattr(preview, "changes", ())]
    patch = str(getattr(preview, "patch", "") or "")
    return {
        "changes": changes,
        "checkpoint_id": checkpoint_id,
        "delete_created": bool(getattr(preview, "delete_created", False)),
        "diff": patch,
        "enabled": True,
        "found": True,
        "hash": checkpoint_id,
        "rendered": patch,
        "session_id": session_id,
        "stat": _rollback_stat(changes),
    }


def _checkpoint_change_payload(change: object) -> dict[str, str]:
    return {
        "path": _bounded_policy_text(getattr(change, "path", "")),
        "status": _non_empty_str(getattr(change, "status", None)) or "",
    }


def _rollback_stat(changes: list[dict[str, str]]) -> str:
    if not changes:
        return ""
    counts: dict[str, int] = {}
    for change in changes:
        status = change.get("status") or "changed"
        counts[status] = counts.get(status, 0) + 1
    parts = [f"{count} {status}" for status, count in sorted(counts.items())]
    file_word = "file" if len(changes) == 1 else "files"
    return f"{len(changes)} {file_word}: {', '.join(parts)}"


def _artifact_id_from_params(params: Mapping[str, Any]) -> str | None:
    return (
        _non_empty_str(params.get("artifact_id"))
        or _non_empty_str(params.get("id"))
        or _non_empty_str(params.get("task_id"))
        or _non_empty_str(params.get("checkpoint_id"))
        or _non_empty_str(params.get("hash"))
    )


def _artifact_limit(value: object) -> int:
    if isinstance(value, bool):
        return 50
    try:
        parsed = int(value) if value is not None else 50
    except (TypeError, ValueError):
        return 50
    return max(0, min(parsed, _MAX_ARTIFACT_ENTRIES))


def _artifact_max_bytes(value: object) -> int:
    if isinstance(value, bool):
        return _DEFAULT_ARTIFACT_OUTPUT_BYTES
    try:
        parsed = int(value) if value is not None else _DEFAULT_ARTIFACT_OUTPUT_BYTES
    except (TypeError, ValueError):
        return _DEFAULT_ARTIFACT_OUTPUT_BYTES
    return max(0, min(parsed, _MAX_ARTIFACT_OUTPUT_BYTES))


def _artifact_offset(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, parsed)


def _runtime_handles(record: GatewaySessionRecord) -> object | None:
    return getattr(record.session, "handles", None) or getattr(record.session, "_handles", None)


def _active_subagent_rows(record: GatewaySessionRecord) -> list[dict[str, Any]]:
    tasks = _task_store_tasks(record)
    rows_by_id: dict[str, dict[str, Any]] = {
        row["subagent_id"]: row
        for row in _durable_subagent_rows(record)
        if isinstance(row.get("subagent_id"), str)
    }
    if tasks is None:
        rows = list(rows_by_id.values())
        rows.sort(key=lambda row: float(row.get("started_at") or 0.0), reverse=True)
        return rows
    for task in tasks.values():
        if _non_empty_str(getattr(task, "type", None)) != "local_agent":
            continue
        task_id = _non_empty_str(getattr(task, "id", None))
        if task_id is None:
            continue
        status = _non_empty_str(getattr(task, "status", None)) or "unknown"
        if status in {"completed", "failed", "killed"}:
            rows_by_id.pop(task_id, None)
            continue
        row = _subagent_task_payload(task)
        rows_by_id[task_id] = row
    rows = list(rows_by_id.values())
    rows.sort(key=lambda row: float(row.get("started_at") or 0.0), reverse=True)
    return rows


def _durable_subagent_rows(record: GatewaySessionRecord) -> list[dict[str, Any]]:
    store = _runtime_task_store(record)
    scope = _runtime_task_scope(record)
    if store is None or scope is None:
        return []
    try:
        result = _run_blocking(store.list_records(scope))
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for task in tuple(getattr(result, "records", ()) or ()):
        if _non_empty_str(getattr(task, "task_type", None)) != "local_agent":
            continue
        if not _runtime_task_is_active(getattr(task, "status", None)):
            continue
        rows.append(_runtime_task_payload(task))
    return rows


def _subagent_task_payload(task: object) -> dict[str, Any]:
    task_id = _non_empty_str(getattr(task, "id", None)) or "local_agent"
    tool_names = tuple(str(name) for name in getattr(task, "tool_names", ()) if str(name))
    payload: dict[str, Any] = {
        "agent_type": _non_empty_str(getattr(task, "agent_type", None)),
        "depth": 1 if _non_empty_str(getattr(task, "parent_agent_id", None)) is None else 2,
        "goal": _bounded_ui_text(getattr(task, "description", "")),
        "model": _non_empty_str(getattr(task, "model", None)),
        "parent_id": _non_empty_str(getattr(task, "parent_agent_id", None)),
        "started_at": _optional_float(getattr(task, "start_time", None)),
        "status": _non_empty_str(getattr(task, "status", None)) or "unknown",
        "subagent_id": task_id,
        "task_id": task_id,
        "tool_count": len(tool_names),
        "toolsets": list(tool_names[:20]),
    }
    return {
        key: value
        for key, value in payload.items()
        if value is not None and value != ""
    }


def _runtime_task_payload(task: object) -> dict[str, Any]:
    task_id = _non_empty_str(getattr(task, "task_id", None)) or "local_agent"
    status = _runtime_task_status_for_ui(getattr(task, "status", None))
    payload: dict[str, Any] = {
        "agent_type": _runtime_task_agent_type(task),
        "depth": (_optional_int(getattr(task, "query_depth", None)) or 0) + 1,
        "durable": True,
        "goal": _bounded_ui_text(getattr(task, "description", "")),
        "parent_id": _non_empty_str(getattr(task, "parent_task_id", None))
        or _non_empty_str(getattr(task, "parent_agent_id", None)),
        "started_at": _optional_float(getattr(task, "created_at", None)),
        "status": status,
        "subagent_id": task_id,
        "task_id": task_id,
        "tool_count": 0,
        "toolsets": [],
        "updated_at": _optional_float(getattr(task, "updated_at", None)),
    }
    return {
        key: value
        for key, value in payload.items()
        if value is not None and value != ""
    }


def _runtime_task_agent_type(task: object) -> str | None:
    metadata = getattr(task, "metadata", None)
    if isinstance(metadata, Mapping):
        selected = _non_empty_str(metadata.get("agent_type"))
        if selected is not None:
            return selected
    return _non_empty_str(getattr(task, "agent_id", None))


def _runtime_task_status_for_ui(value: object) -> str:
    status = _non_empty_str(value) or "running"
    if status == "killed":
        return "interrupted"
    if status in {"auto_blocked", "blocked"}:
        return "failed"
    return status


def _runtime_task_is_active(value: object) -> bool:
    status = _non_empty_str(value) or "running"
    return status in {"pending", "running"}


def _stop_subagent_task(record: GatewaySessionRecord, subagent_id: str) -> dict[str, Any]:
    tasks = _task_store_tasks(record)
    if tasks is None:
        return _cancel_runtime_task(record, subagent_id)
    task = tasks.get(subagent_id)
    if task is None or _non_empty_str(getattr(task, "type", None)) != "local_agent":
        return _cancel_runtime_task(record, subagent_id)
    try:
        from raygent_harness.core.tasks.stop_task import stop_task
    except ModuleNotFoundError:
        return {
            "found": True,
            "subagent_id": subagent_id,
            "stopped": False,
            "warning": "raygent_harness task stop support is unavailable",
        }
    status = _non_empty_str(getattr(task, "status", None)) or "unknown"
    if status in {"completed", "failed", "killed"}:
        return {
            "found": True,
            "status": status,
            "subagent_id": subagent_id,
            "stopped": False,
        }
    store = _task_store(record)
    if store is None:
        return {"found": True, "subagent_id": subagent_id, "stopped": False}
    try:
        _run_blocking(stop_task(subagent_id, store))
    except Exception as exc:
        current = _task_store_tasks(record)
        current_task = current.get(subagent_id) if current is not None else None
        current_status = (
            _non_empty_str(getattr(current_task, "status", None)) or status
        )
        return {
            "found": True,
            "message": _bounded_ui_text(str(exc)),
            "status": current_status,
            "subagent_id": subagent_id,
            "stopped": current_status == "killed",
        }
    current = _task_store_tasks(record)
    current_task = current.get(subagent_id) if current is not None else None
    current_status = _non_empty_str(getattr(current_task, "status", None)) or "unknown"
    return {
        "found": True,
        "status": current_status,
        "subagent_id": subagent_id,
        "stopped": current_status == "killed",
    }


def _cancel_runtime_task(record: GatewaySessionRecord, task_id: str) -> dict[str, Any]:
    store = _runtime_task_store(record)
    scope = _runtime_task_scope(record)
    cancel = getattr(store, "cancel", None)
    if store is None or scope is None or not callable(cancel):
        return {"found": False, "subagent_id": task_id, "stopped": False}
    try:
        result = _run_blocking(cancel(scope, task_id, reason="explicit_stop"))
    except Exception as exc:
        return {
            "found": True,
            "message": _bounded_ui_text(str(exc)),
            "subagent_id": task_id,
            "stopped": False,
        }
    task = getattr(result, "record", None)
    outcome = _non_empty_str(getattr(result, "outcome", None)) or "unknown"
    if outcome == "not_found":
        return {"found": False, "subagent_id": task_id, "stopped": False}
    status = _non_empty_str(getattr(task, "status", None))
    return {
        "found": True,
        "status": status or "unknown",
        "subagent_id": task_id,
        "stopped": outcome == "settled",
    }


def _task_output_store(record: GatewaySessionRecord) -> object | None:
    handles = _runtime_handles(record)
    store = getattr(handles, "task_output_store", None)
    if store is None:
        store = getattr(record.session, "task_output_store", None)
    if callable(getattr(store, "read_tail", None)) or callable(getattr(store, "read_range", None)):
        return store
    return None


def _task_store_tasks(record: GatewaySessionRecord) -> Mapping[object, object] | None:
    task_store = _task_store(record)
    tasks = getattr(task_store, "tasks", None)
    return tasks if isinstance(tasks, Mapping) else None


def _task_store(record: GatewaySessionRecord) -> object | None:
    handles = _runtime_handles(record)
    task_store = getattr(handles, "task_store", None)
    if task_store is None:
        task_store = getattr(record.session, "task_store", None)
    return task_store


def _runtime_task_store(record: GatewaySessionRecord) -> object | None:
    handles = _runtime_handles(record)
    return getattr(handles, "runtime_task_store", None)


def _runtime_task_scope(record: GatewaySessionRecord) -> object | None:
    handles = _runtime_handles(record)
    return getattr(handles, "runtime_task_scope", None)


def _save_spawn_tree_snapshot(
    record: GatewaySessionRecord,
    params: Mapping[str, Any],
) -> dict[str, Any]:
    subagents = _bounded_spawn_subagents(params.get("subagents"))
    if not subagents:
        return {"ok": False, "saved": False, "session_id": record.session_id}
    now = time.time()
    finished_at = _optional_float(params.get("finished_at")) or now
    started_at = _optional_float(params.get("started_at"))
    label = _safe_spawn_tree_text(params.get("label") or _spawn_tree_label(subagents))
    payload = {
        "finished_at": finished_at,
        "label": label,
        "session_id": record.session_id,
        "started_at": started_at,
        "subagents": subagents,
    }
    directory = _spawn_tree_dir(record)
    directory.mkdir(parents=True, exist_ok=True)
    token_millis = int(now * 1000) % 10_000_000_000_000
    token = f"st1_{token_millis:013d}_{uuid.uuid4().hex[:16]}"
    path = directory / f"{token}.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return {
        "count": len(subagents),
        "ok": True,
        "saved": True,
        "session_id": record.session_id,
        "token": token,
    }


def _list_spawn_tree_snapshots(record: GatewaySessionRecord, *, limit: int) -> dict[str, Any]:
    directory = _spawn_tree_dir(record)
    entries: list[dict[str, Any]] = []
    if not directory.exists():
        return {"entries": entries, "session_id": record.session_id}
    for path in sorted(directory.glob("st1_*.json"), reverse=True)[:limit]:
        token = path.stem
        if _SPAWN_TREE_TOKEN_RE.fullmatch(token) is None:
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        subagents = raw.get("subagents") if isinstance(raw, Mapping) else None
        count = len(subagents) if isinstance(subagents, list) else 0
        entries.append(
            {
                "count": count,
                "finished_at": _optional_float(raw.get("finished_at")),
                "label": _safe_spawn_tree_text(raw.get("label") or f"{count} subagents"),
                "session_id": record.session_id,
                "started_at": _optional_float(raw.get("started_at")),
                "token": token,
            }
        )
    return {"entries": entries, "session_id": record.session_id}


def _load_spawn_tree_snapshot(record: GatewaySessionRecord, token: str) -> dict[str, Any]:
    if _SPAWN_TREE_TOKEN_RE.fullmatch(token) is None:
        return {"found": False, "session_id": record.session_id, "subagents": []}
    try:
        directory = _spawn_tree_dir(record)
        path = directory / f"{token}.json"
        if path.parent != directory:
            raise ValueError("spawn-tree token escaped its session directory")
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {"found": False, "session_id": record.session_id, "subagents": []}
    if not isinstance(raw, Mapping):
        return {"found": False, "session_id": record.session_id, "subagents": []}
    if raw.get("session_id") != record.session_id:
        return {"found": False, "session_id": record.session_id, "subagents": []}
    return {
        "finished_at": _optional_float(raw.get("finished_at")),
        "found": True,
        "label": _safe_spawn_tree_text(raw.get("label") or ""),
        "session_id": record.session_id,
        "started_at": _optional_float(raw.get("started_at")),
        "subagents": _bounded_spawn_subagents(raw.get("subagents")),
        "token": token,
    }


def _spawn_tree_dir(record: GatewaySessionRecord) -> Path:
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", record.session_id).strip("._-")
    safe_prefix = safe_prefix[:40] or "session"
    digest = sha256(record.session_id.encode("utf-8")).hexdigest()[:16]
    return tui_state_dir(record.info.cwd) / "spawn-trees" / f"{safe_prefix}-{digest}"


def _bounded_spawn_subagents(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    rows: list[dict[str, Any]] = []
    for raw in value[:_MAX_SPAWN_TREE_SUBAGENTS]:
        if not isinstance(raw, Mapping):
            continue
        row: dict[str, Any] = {}
        for key, item in raw.items():
            if key not in {
                "apiCalls",
                "costUsd",
                "depth",
                "durationSeconds",
                "filesRead",
                "filesWritten",
                "goal",
                "id",
                "index",
                "inputTokens",
                "iteration",
                "model",
                "notes",
                "outputTail",
                "outputTokens",
                "parentId",
                "reasoningTokens",
                "startedAt",
                "status",
                "summary",
                "taskCount",
                "thinking",
                "toolCount",
                "tools",
                "toolsets",
            }:
                continue
            row[str(key)] = _bounded_spawn_value(item)
        if row:
            rows.append(row)
    return rows


def _bounded_spawn_value(value: object) -> object:
    if isinstance(value, str):
        return _safe_spawn_tree_text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_bounded_spawn_value(item) for item in value[:20]]
    if isinstance(value, Mapping):
        return {
            str(key): _bounded_spawn_value(item)
            for key, item in list(value.items())[:20]
            if isinstance(key, str)
        }
    return _bounded_ui_text(value)


def _safe_spawn_tree_text(value: object) -> str:
    text = _bounded_ui_text(value, limit=_MAX_SPAWN_TREE_TEXT * 4)
    if not text:
        return ""
    return _safe_transcript_text(text, max_chars=_MAX_SPAWN_TREE_TEXT)


def _spawn_tree_label(subagents: list[dict[str, Any]]) -> str:
    for row in subagents:
        goal = _non_empty_str(row.get("goal"))
        if goal:
            return goal
    return f"{len(subagents)} subagents"


def _bounded_ui_text(value: object, *, limit: int = _MAX_SPAWN_TREE_TEXT) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "..."


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _limit(value: object, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(1, min(value, _MAX_SPAWN_TREE_SNAPSHOTS))
    return default


def _task_output_artifact_entries(
    record: GatewaySessionRecord,
    *,
    limit: int,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    store = _task_output_store(record)
    candidates, candidate_source_available, warnings = _task_output_candidates(record)
    if store is None and not candidate_source_available:
        return [], False, []
    if store is None:
        return [], False, ["task-output store is not available for this session"]
    if not candidate_source_available:
        return [], True, ["task state is not available for this session"]
    if limit <= 0:
        return [], True, warnings

    entries: list[dict[str, Any]] = []
    for task in candidates:
        entry = _task_output_artifact_entry(task, store=store)
        if entry is None:
            continue
        entries.append(entry)
        if len(entries) >= limit:
            break
    return entries, True, warnings


def _task_output_candidates(
    record: GatewaySessionRecord,
) -> tuple[tuple[object, ...], bool, list[str]]:
    durable_by_id: dict[str, object] = {}
    live_by_id: dict[str, object] = {}
    warnings: list[str] = []
    runtime_store = _runtime_task_store(record)
    runtime_scope = _runtime_task_scope(record)
    source_available = False
    if runtime_store is not None and runtime_scope is not None:
        source_available = True
        try:
            result = _run_blocking(runtime_store.list_records(runtime_scope))
            durable_records = tuple(getattr(result, "records", ()) or ())
        except Exception as exc:
            warnings.append(
                _catalog_warning_text(f"durable task artifacts unavailable: {exc}")
            )
            durable_records = ()
        for task in durable_records:
            task_id = _non_empty_str(getattr(task, "task_id", None))
            if task_id is not None:
                durable_by_id[task_id] = task

    tasks = _task_store_tasks(record)
    if tasks is not None:
        source_available = True
        for task in tasks.values():
            task_id = _non_empty_str(getattr(task, "id", None))
            if task_id is not None:
                live_by_id[task_id] = task

    candidates = (
        *live_by_id.values(),
        *(task for task_id, task in durable_by_id.items() if task_id not in live_by_id),
    )
    if len(candidates) > _MAX_ARTIFACT_TASK_CANDIDATES:
        warnings.append("task artifact candidates truncated")
        candidates = candidates[:_MAX_ARTIFACT_TASK_CANDIDATES]
    return candidates, source_available, warnings


def _task_output_artifact_entry(task: object, *, store: object) -> dict[str, Any] | None:
    task_id = _non_empty_str(getattr(task, "id", None)) or _non_empty_str(
        getattr(task, "task_id", None)
    )
    if task_id is None:
        return None
    artifact_id = _non_empty_str(getattr(task, "output_artifact_id", None))
    has_output = _task_has_output_reference(task, store=store)
    if artifact_id is None and not has_output:
        return None
    if artifact_id is None:
        artifact_id_for_task = getattr(store, "artifact_id_for_task", None)
        if callable(artifact_id_for_task):
            try:
                artifact_id = _non_empty_str(artifact_id_for_task(task_id))
            except Exception:
                artifact_id = None
    entry_id = artifact_id or f"task-output:{task_id}"
    description = _safe_artifact_label(getattr(task, "description", ""))
    status = _non_empty_str(getattr(task, "status", None)) or "unknown"
    entry: dict[str, Any] = {
        "id": entry_id,
        "kind": "task_output",
        "label": description or f"task output {task_id}",
        "status": status,
        "task_id": task_id,
        "tool_use_id": _non_empty_str(getattr(task, "tool_use_id", None)),
    }
    if artifact_id is not None:
        entry["artifact_id"] = artifact_id
    task_type = _non_empty_str(getattr(task, "type", None)) or _non_empty_str(
        getattr(task, "task_type", None)
    )
    if task_type:
        entry["task_type"] = task_type
    store_kind = _non_empty_str(getattr(task, "output_store_kind", None))
    if store_kind:
        entry["store_kind"] = store_kind
    size = _task_output_size(store, task_id)
    if size is not None:
        entry["bytes_total"] = size
    return {key: value for key, value in entry.items() if value is not None}


def _task_has_output_reference(task: object, *, store: object) -> bool:
    if _non_empty_str(getattr(task, "output_file", None)) is not None:
        return True
    if _non_empty_str(getattr(task, "output_artifact_id", None)) is not None:
        return True
    task_id = _non_empty_str(getattr(task, "id", None)) or _non_empty_str(
        getattr(task, "task_id", None)
    )
    size = _task_output_size(store, task_id or "")
    return size is not None and size > 0


def _task_output_size(store: object, task_id: str) -> int | None:
    size = getattr(store, "size", None)
    if not callable(size) or not task_id:
        return None
    try:
        value = _run_blocking(size(task_id))
    except Exception:
        return None
    return _optional_int(value)


def _checkpoint_artifact_entries(
    record: GatewaySessionRecord,
    *,
    limit: int,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    service = _checkpoint_service(record)
    if service is None:
        return [], False, []
    try:
        checkpoints = tuple(_run_blocking(service.list_checkpoints(limit=limit)))
    except Exception as exc:
        return [], True, [_catalog_warning_text(f"checkpoint artifacts unavailable: {exc}")]
    entries = [_checkpoint_artifact_entry(checkpoint) for checkpoint in checkpoints]
    return entries, True, []


def _checkpoint_artifact_entry(checkpoint: object) -> dict[str, Any]:
    payload = _checkpoint_record_payload(checkpoint)
    checkpoint_id = payload.get("hash") or payload.get("checkpoint_id") or ""
    label = payload.get("message") or f"checkpoint {str(checkpoint_id)[:10]}"
    return {
        "checkpoint_id": checkpoint_id,
        "id": f"checkpoint:{checkpoint_id}",
        "kind": "checkpoint_diff",
        "label": label,
        "message": payload.get("message"),
        "sequence": payload.get("sequence"),
        "status": payload.get("status"),
        "timestamp": payload.get("timestamp"),
    }


def _open_checkpoint_artifact(
    record: GatewaySessionRecord,
    checkpoint_id: str,
    *,
    params: Mapping[str, Any],
) -> dict[str, Any]:
    service = _checkpoint_service(record)
    artifact_id = f"checkpoint:{checkpoint_id}"
    if service is None:
        return {
            "enabled": False,
            "found": False,
            "id": artifact_id,
            "kind": "checkpoint_diff",
            "session_id": record.session_id,
            "warning": "checkpoints are not enabled for this session",
        }
    preview = _run_blocking(
        service.preview_restore(
            checkpoint_id,
            paths=_rollback_paths(params),
            context=_rollback_context(params.get("context")),
            delete_created=_bool_param(params.get("delete_created")),
        )
    )
    if preview is None:
        return {
            "enabled": True,
            "found": False,
            "id": artifact_id,
            "kind": "checkpoint_diff",
            "message": "checkpoint artifact not found or preview unavailable",
            "session_id": record.session_id,
        }
    payload = _rollback_preview_payload(preview, session_id=record.session_id)
    payload.update(
        {
            "entry": _checkpoint_artifact_entry(
                SimpleNamespace(
                    checkpoint_id=payload.get("hash") or checkpoint_id,
                    label=f"checkpoint diff {str(payload.get('hash') or checkpoint_id)[:10]}",
                    status="active",
                )
            ),
            "id": artifact_id,
            "kind": "checkpoint_diff",
        }
    )
    return payload


def _open_task_output_artifact(
    record: GatewaySessionRecord,
    artifact_id: str,
    *,
    params: Mapping[str, Any],
) -> dict[str, Any]:
    store = _task_output_store(record)
    if store is None:
        return {
            "enabled": False,
            "found": False,
            "id": artifact_id,
            "kind": "task_output",
            "session_id": record.session_id,
            "warning": "task-output store is not available for this session",
        }
    match = _find_task_output_artifact(record, artifact_id)
    if match is None:
        return {
            "enabled": True,
            "found": False,
            "id": artifact_id,
            "kind": "task_output",
            "message": f"unknown artifact id: {artifact_id}",
            "session_id": record.session_id,
        }
    task, entry = match
    task_id = str(entry["task_id"])
    offset = _artifact_offset(params.get("offset"))
    max_bytes = _artifact_max_bytes(params.get("max_bytes", params.get("bytes")))
    try:
        if offset is None:
            result = _run_blocking(store.read_tail(task_id, max_bytes=max_bytes))
            mode = "tail"
        else:
            result = _run_blocking(
                store.read_range(task_id, offset=offset, max_bytes=max_bytes)
            )
            mode = "range"
    except Exception as exc:
        return {
            "enabled": True,
            "found": False,
            "id": artifact_id,
            "kind": "task_output",
            "message": _safe_artifact_label(f"could not read task output: {exc}"),
            "session_id": record.session_id,
        }
    return _task_output_read_payload(
        result,
        entry=entry,
        mode=mode,
        record=record,
        task=task,
    )


def _find_task_output_artifact(
    record: GatewaySessionRecord,
    artifact_id: str,
) -> tuple[object, dict[str, Any]] | None:
    store = _task_output_store(record)
    candidates, candidate_source_available, _warnings = _task_output_candidates(record)
    if store is None or not candidate_source_available:
        return None
    for task in candidates:
        entry = _task_output_artifact_entry(task, store=store)
        if entry is None:
            continue
        ids = {
            _non_empty_str(entry.get("id")),
            _non_empty_str(entry.get("artifact_id")),
            _non_empty_str(entry.get("task_id")),
            f"task-output:{entry.get('task_id')}",
        }
        if artifact_id in {value for value in ids if value}:
            return task, entry
    return None


def _task_output_read_payload(
    result: object,
    *,
    entry: dict[str, Any],
    mode: str,
    record: GatewaySessionRecord,
    task: object,
) -> dict[str, Any]:
    content = getattr(result, "content", b"")
    if isinstance(content, bytes):
        decoded = content.decode("utf-8", errors="replace")
    else:
        decoded = str(content or "")
    text = _safe_artifact_output_text(decoded)
    payload = {
        "bytes_read": _optional_int(getattr(result, "bytes_read", None)),
        "bytes_total": _optional_int(getattr(result, "bytes_total", None)),
        "enabled": True,
        "entry": dict(entry),
        "found": True,
        "id": entry["id"],
        "kind": "task_output",
        "mode": mode,
        "next_offset": _optional_int(getattr(result, "next_offset", None)),
        "session_id": record.session_id,
        "start_offset": _optional_int(getattr(result, "start_offset", None)),
        "status": _non_empty_str(getattr(task, "status", None)) or entry.get("status"),
        "task_id": entry.get("task_id"),
        "text": text,
        "truncated_after": bool(getattr(result, "truncated_after", False)),
        "truncated_before": bool(getattr(result, "truncated_before", False)),
    }
    return {key: value for key, value in payload.items() if value is not None}


def _safe_artifact_label(value: object, *, max_chars: int = 240) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    text = _LOCAL_PATH_RE.sub("[path]", text)
    if _contains_secret_like_text(text):
        return "[redacted artifact metadata]"
    if len(text) > max_chars:
        return text[: max(0, max_chars - 1)].rstrip() + "…"
    return text


def _safe_artifact_output_text(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    text = _LOCAL_PATH_RE.sub("[path]", text)
    if _contains_secret_like_text(text):
        return "[redacted artifact output]"
    if len(text) > _MAX_ARTIFACT_OUTPUT_CHARS:
        return text[: _MAX_ARTIFACT_OUTPUT_CHARS - 1].rstrip() + "…"
    return text


def _timestamp_utc(value: object) -> str:
    try:
        return (
            datetime.fromtimestamp(float(value), timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _bounded_policy_text(value: object) -> str:
    text = str(value or "")
    squashed = " ".join(text.split())
    return squashed[:300]


def _bounded_preview(value: object, *, max_chars: int = 240) -> str:
    text = str(value or "")
    squashed = " ".join(text.split())
    if len(squashed) <= max_chars:
        return squashed
    return squashed[: max(0, max_chars - 1)].rstrip() + "…"


def _catalog_record_from_gateway_record(
    record: GatewaySessionRecord,
    *,
    status: str,
    closed_at: float | None = None,
) -> SessionCatalogRecord:
    return new_catalog_record(
        session_id=record.session_id,
        created_at=record.created_at,
        last_active_at=record.last_active_at,
        status=status,
        title=record.title,
        preview=_session_preview(record),
        message_count=record.message_count,
        model=record.info.model,
        provider_profile=record.info.profile_name,
        runtime_profile=record.info.runtime_profile or {},
        workspace_profile=record.info.workspace_profile or {},
        runtime_identity=_runtime_identity_summary(record.session),
        closed_at=closed_at,
    )


def _catalog_recovery_availability(
    records: tuple[SessionCatalogRecord, ...],
    *,
    live_ids: frozenset[str],
    indexed_main_ids: frozenset[str],
    indexed_main_warning_ids: frozenset[str],
    indexed_main_unreadable_ids: frozenset[str],
) -> dict[str, _CatalogRecoveryAvailability]:
    availability: dict[str, _CatalogRecoveryAvailability] = {}
    for record in records:
        if record.session_id in live_ids:
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=True,
                status="live",
            )
        elif record.session_id in indexed_main_unreadable_ids:
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=False,
                status="unreadable_transcript",
            )
        elif record.session_id not in indexed_main_ids:
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=False,
                status="missing_transcript",
            )
        elif not catalog_recovery_metadata_supported(record):
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=False,
                status="unsupported_catalog",
            )
        elif record.session_id in indexed_main_warning_ids:
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=True,
                status="recoverable_with_warnings",
            )
        else:
            availability[record.session_id] = _CatalogRecoveryAvailability(
                recoverable=True,
                status="recoverable",
            )
    return availability


async def _read_session_index(
    workspace_root: str | Path,
    *,
    limit: int,
    query: str | None,
    session_ids: tuple[str, ...] = (),
) -> _SessionIndexRead:
    root = Path(workspace_root).expanduser().resolve()
    discovered = await _read_session_index_from_dirs(
        transcript_dir(root),
        runtime_event_dir(root),
        runtime_task_dir(root),
        limit=limit,
        query=query,
        session_ids=(),
        include_all_sessions=True,
    )
    if not session_ids:
        return discovered
    catalog = await _read_session_index_from_dirs(
        transcript_dir(root),
        runtime_event_dir(root),
        runtime_task_dir(root),
        limit=max(len(session_ids), 1),
        query=query,
        session_ids=session_ids,
        include_all_sessions=False,
    )
    return _merge_session_index_reads(discovered, catalog)


async def _read_session_index_from_dirs(
    transcript_base: Path,
    runtime_event_base: Path,
    runtime_task_base: Path,
    *,
    limit: int,
    query: str | None,
    session_ids: tuple[str, ...],
    include_all_sessions: bool,
) -> _SessionIndexRead:
    try:
        from raygent_harness.services.runtime_tasks import JsonRuntimeTaskStore
        from raygent_harness.services.runtime_events import JsonlRuntimeEventStore
        from raygent_harness.services.transcript import (
            JsonlTranscriptStore,
            TranscriptSessionIndexRequest,
            TranscriptSessionIndexScope,
            TranscriptSessionIndexSearchRequest,
            TranscriptSessionIndexService,
        )
    except Exception as exc:
        return _SessionIndexRead(warnings=(_session_index_warning(exc),))

    transcript_store = JsonlTranscriptStore(transcript_base)
    runtime_event_store = JsonlRuntimeEventStore(runtime_event_base)
    runtime_task_store = JsonRuntimeTaskStore(runtime_task_base)
    service = TranscriptSessionIndexService(
        transcript_store,
        runtime_event_store=runtime_event_store,
        runtime_task_store=runtime_task_store,
    )
    scope = TranscriptSessionIndexScope(
        session_ids=session_ids,
        include_all_sessions=include_all_sessions,
    )

    try:
        if query is not None:
            result = await service.search(
                TranscriptSessionIndexSearchRequest(
                    query=query,
                    scope=scope,
                    max_results_per_record=3,
                    max_total_matches=20,
                    max_snippet_chars=240,
                    max_total_snippet_chars=2_000,
                    max_sessions=limit,
                )
            )
            return _SessionIndexRead(
                records=tuple(record.record for record in result.records),
                matches_by_branch_key={
                    _non_empty_str(getattr(record.record, "branch_key", None)) or "": tuple(
                        record.matches
                    )
                    for record in result.records
                },
                warnings=tuple(_catalog_warning_text(warning) for warning in result.warnings),
                truncated=bool(getattr(result, "truncated", False)),
                searched=True,
            )

        result = await service.list(
            TranscriptSessionIndexRequest(
                scope=scope,
                order="updated_desc",
                max_sessions=limit,
                include_runtime_events=True,
                include_runtime_tasks=True,
            )
        )
        return _SessionIndexRead(
            records=tuple(result.records),
            warnings=tuple(_catalog_warning_text(warning) for warning in result.warnings),
            truncated=bool(getattr(result, "truncated", False)),
        )
    except Exception as exc:
        return _SessionIndexRead(warnings=(_session_index_warning(exc),), searched=query is not None)


def _merge_session_index_reads(
    *reads: _SessionIndexRead,
) -> _SessionIndexRead:
    records_by_key: dict[str, object] = {}
    matches_by_key: dict[str, tuple[object, ...]] = {}
    warnings: list[str] = []
    for read in reads:
        warnings.extend(read.warnings)
        for record in read.records:
            key = _session_index_record_key(record)
            if not key or key in records_by_key:
                continue
            records_by_key[key] = record
            matches_by_key[key] = tuple(read.matches_by_branch_key.get(key, ()))
    return _SessionIndexRead(
        records=tuple(records_by_key.values()),
        matches_by_branch_key=matches_by_key,
        warnings=tuple(dict.fromkeys(warnings)),
        truncated=any(read.truncated for read in reads),
        searched=any(read.searched for read in reads),
    )


def _session_index_record_key(record: object) -> str:
    branch_key = _non_empty_str(getattr(record, "branch_key", None))
    if branch_key:
        return branch_key
    session_id = _non_empty_str(getattr(record, "session_id", None))
    agent_id = _non_empty_str(getattr(record, "agent_id", None))
    if session_id and agent_id:
        return f"{session_id}:agent:{agent_id}"
    return session_id or ""


async def _read_session_activity(
    workspace_root: str | Path,
    *,
    session_id: str,
    agent_id: str | None,
    runtime_session_id: str | None,
    after_sequence: int | None,
    limit: int,
) -> dict[str, Any]:
    root = Path(workspace_root).expanduser().resolve()
    try:
        from raygent_harness.services.runtime_events import (
            JsonlRuntimeEventStore,
            RuntimeEventScope,
        )
    except Exception as exc:
        return {
            "events": [],
            "session_id": session_id,
            "truncated": False,
            "warning": _activity_warning(exc),
        }

    scope = RuntimeEventScope(
        session_id=session_id,
        agent_id=agent_id,
        runtime_session_id=runtime_session_id,
    )
    store = JsonlRuntimeEventStore(runtime_event_dir(root))
    try:
        read_limit = min(limit + 1, _MAX_ACTIVITY_ROWS + 1)
        result = await store.read_result(
            scope,
            after_sequence=after_sequence,
            limit=read_limit,
        )
    except Exception as exc:
        return {
            "events": [],
            "session_id": session_id,
            "truncated": False,
            "warning": _activity_warning(exc),
        }

    raw_entries = tuple(result.entries)
    truncated = len(raw_entries) > limit
    entries = raw_entries[:limit]
    events = [_runtime_activity_payload(entry) for entry in entries]
    response: dict[str, Any] = {
        "after_sequence": after_sequence,
        "agent_id": agent_id or "",
        "events": events,
        "last_sequence": events[-1]["sequence"] if events else after_sequence,
        "limit": limit,
        "runtime_session_id": runtime_session_id or "",
        "scanned": _optional_int(getattr(result, "total_lines_scanned", None)) or 0,
        "session_id": session_id,
        "truncated": truncated,
    }
    return response


def _runtime_activity_payload(entry: object) -> dict[str, Any]:
    kind = _non_empty_str(getattr(entry, "kind", None)) or "runtime.event"
    payload = _safe_activity_payload(getattr(entry, "payload", None))
    row: dict[str, Any] = {
        "agent_id": _non_empty_str(getattr(entry, "agent_id", None)) or "",
        "created_at": _optional_float(getattr(entry, "created_at", None)),
        "event_id": _non_empty_str(getattr(entry, "event_id", None)) or "",
        "iteration": _optional_int(getattr(entry, "iteration", None)),
        "kind": kind,
        "label": _runtime_activity_label(kind, payload),
        "parent_event_id": _non_empty_str(getattr(entry, "parent_event_id", None)) or "",
        "runtime_session_id": _non_empty_str(getattr(entry, "runtime_session_id", None)) or "",
        "sequence": _optional_int(getattr(entry, "sequence", None)) or 0,
        "session_id": _non_empty_str(getattr(entry, "session_id", None)) or "",
        "turn_id": _non_empty_str(getattr(entry, "turn_id", None)) or "",
        "turn_index": _optional_int(getattr(entry, "turn_index", None)),
    }
    if payload:
        row["payload"] = payload
    return row


def _runtime_activity_label(kind: str, payload: Mapping[str, Any]) -> str:
    base = kind.replace("_", ".").replace("-", ".")
    parts = [part for part in base.split(".") if part]
    label = " ".join(parts[-3:]).replace("_", " ") or "runtime event"
    detail = (
        _non_empty_str(payload.get("tool_name"))
        or _non_empty_str(payload.get("reason"))
        or _non_empty_str(payload.get("status"))
        or _non_empty_str(payload.get("effective_model"))
    )
    if detail:
        label = f"{label}: {detail}"
    return _bounded_preview(label, max_chars=_MAX_ACTIVITY_LABEL_CHARS)


def _safe_activity_payload(value: object, *, depth: int = 0) -> dict[str, Any]:
    if not isinstance(value, Mapping) or depth > 2:
        return {}
    safe: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key)
        if _activity_key_is_sensitive(key):
            continue
        if key not in _SAFE_ACTIVITY_PAYLOAD_KEYS and not isinstance(
            raw_value,
            (bool, int, float),
        ):
            continue
        normalized = _safe_activity_value(raw_value, depth=depth)
        if normalized is not None:
            safe[key[:80]] = normalized
    return safe


def _safe_activity_value(value: object, *, depth: int) -> object | None:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, str):
        return _safe_activity_text(value)
    if isinstance(value, Mapping):
        nested = _safe_activity_payload(value, depth=depth + 1)
        return nested or None
    if isinstance(value, (list, tuple)) and depth < 2:
        items: list[object] = []
        for item in value[:8]:
            normalized = _safe_activity_value(item, depth=depth + 1)
            if normalized is not None:
                items.append(normalized)
        return items or None
    return None


def _safe_activity_text(value: str) -> str:
    text = " ".join(value.split())
    if not text:
        return ""
    if _LOCAL_PATH_RE.search(text):
        text = _LOCAL_PATH_RE.sub("[path]", text)
    if _contains_secret_like_text(text):
        return "[redacted]"
    return _bounded_preview(text, max_chars=_MAX_ACTIVITY_PAYLOAD_TEXT)


def _activity_key_is_sensitive(key: str) -> bool:
    if key in _SAFE_ACTIVITY_PAYLOAD_KEYS:
        return False
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_ACTIVITY_KEY_PARTS)


def _activity_warning(exc: BaseException) -> str:
    return _catalog_warning_text(
        f"session activity unavailable: {type(exc).__name__}: {exc}"
    )


def _activity_after_sequence(value: object) -> int | None:
    parsed = _optional_int(value)
    if parsed is None:
        return None
    return max(0, parsed)


def _activity_limit_from_params(value: object) -> int:
    if isinstance(value, bool):
        return _DEFAULT_ACTIVITY_ROWS
    if isinstance(value, int):
        if value < 1:
            raise ValueError("session.activity limit must be at least 1")
        return min(value, _MAX_ACTIVITY_ROWS)
    return _DEFAULT_ACTIVITY_ROWS


def _session_index_warning(exc: BaseException) -> str:
    return _catalog_warning_text(
        f"session index unavailable: {type(exc).__name__}: {exc}"
    )


def _session_index_record_has_entries(record: object) -> bool:
    stats = getattr(record, "read_stats", None)
    if (_optional_int(getattr(stats, "entries_retained", None)) or 0) > 0:
        return True
    return any(
        (_optional_int(getattr(record, field_name, None)) or 0) > 0
        for field_name in (
            "compact_boundary_count",
            "content_replacement_count",
            "message_count",
            "session_metadata_count",
            "stream_event_count",
            "tombstone_count",
        )
    )


def _session_index_list_item(
    record: object,
    *,
    catalog_record: SessionCatalogRecord | None,
    live_ids: frozenset[str],
    recovery: _CatalogRecoveryAvailability | None = None,
    matches: tuple[object, ...] = (),
) -> dict[str, Any]:
    session_id = _non_empty_str(getattr(record, "session_id", None)) or ""
    branch_kind = _non_empty_str(getattr(record, "branch_kind", None)) or "main"
    branch_key = _non_empty_str(getattr(record, "branch_key", None)) or session_id
    is_main = branch_kind == "main"
    runtime_events = _session_index_runtime_events_payload(
        getattr(record, "runtime_events", None)
    )
    runtime_tasks = _session_index_runtime_tasks_payload(
        getattr(record, "runtime_tasks", None)
    )
    usage = _session_index_usage_payload(runtime_events.get("usage"))
    status = _session_index_status(
        record,
        catalog_record=catalog_record,
        live_ids=live_ids,
    )
    source_path = _non_empty_str(getattr(record, "source_path", None))
    first_entry_at = _optional_float(getattr(record, "first_entry_at", None))
    last_entry_at = _optional_float(getattr(record, "last_entry_at", None))
    title = (
        (catalog_record.title if catalog_record is not None and is_main else "")
        or _session_index_title(record)
    )
    preview = (
        (catalog_record.preview if catalog_record is not None and is_main else "")
        or _session_index_preview(matches)
    )
    model = (
        _non_empty_str(runtime_events.get("last_effective_model"))
        or (catalog_record.model if catalog_record is not None else None)
        or ""
    )
    payload: dict[str, Any] = {
        "catalog_backed": is_main and catalog_record is not None,
        "deletable": is_main
        and catalog_record is not None
        and session_id not in live_ids,
        "id": session_id if is_main else branch_key,
        "index": {
            "agent_id": _non_empty_str(getattr(record, "agent_id", None)) or "",
            "branch_key": branch_key,
            "branch_kind": branch_kind,
            "compact_boundary_count": _optional_int(
                getattr(record, "compact_boundary_count", None)
            )
            or 0,
            "content_replacement_count": _optional_int(
                getattr(record, "content_replacement_count", None)
            )
            or 0,
            "first_entry_at": first_entry_at,
            "last_entry_at": last_entry_at,
            "lineage_root_session_id": _non_empty_str(
                getattr(record, "lineage_root_session_id", None)
            )
            or session_id,
            "parent_session_id": _non_empty_str(
                getattr(record, "parent_session_id", None)
            )
            or "",
            "runtime_session_id": _non_empty_str(
                getattr(record, "runtime_session_id", None)
            )
            or "",
            "source": "raygent_session_index",
            "source_path_present": bool(source_path),
            "stream_event_count": _optional_int(getattr(record, "stream_event_count", None))
            or 0,
            "warning_count": len(tuple(getattr(record, "warnings", ()) or ())),
        },
        "index_status": "indexed",
        "last_active": last_entry_at
        or (catalog_record.last_active_at if catalog_record is not None else None),
        "message_count": _optional_int(getattr(record, "message_count", None))
        or (catalog_record.message_count if catalog_record is not None else 0),
        "model": model,
        "preview": preview,
        "provider_profile": catalog_record.provider_profile
        if catalog_record is not None and catalog_record.provider_profile
        else "",
        "recoverable": is_main
        and catalog_record is not None
        and recovery is not None
        and recovery.recoverable,
        "recovery_status": (
            recovery.status if is_main and recovery is not None else "index_only"
        ),
        "runtime_events": runtime_events,
        "runtime_tasks": runtime_tasks,
        "runtime_profile": _catalog_runtime_profile_payload(catalog_record.runtime_profile)
        if catalog_record is not None
        else {},
        "search_match_count": len(matches),
        "search_matches": [_session_index_match_payload(match) for match in matches],
        "session_key": session_id,
        "source": "index",
        "started_at": first_entry_at
        or (catalog_record.created_at if catalog_record is not None else 0),
        "status": status,
        "title": title,
        "usage": usage,
        "workspace_profile_hash": catalog_record.workspace_profile_hash
        if catalog_record is not None and catalog_record.workspace_profile_hash
        else "",
    }
    return payload


def _session_index_status(
    record: object,
    *,
    catalog_record: SessionCatalogRecord | None,
    live_ids: frozenset[str],
) -> str:
    session_id = _non_empty_str(getattr(record, "session_id", None)) or ""
    branch_kind = _non_empty_str(getattr(record, "branch_kind", None)) or "main"
    if branch_kind != "main":
        return "indexed_sidechain"
    if session_id in live_ids:
        return "live"
    if catalog_record is not None and catalog_record.status == "live":
        return "recovery_staged"
    return "indexed"


def _session_index_title(record: object) -> str:
    branch_kind = _non_empty_str(getattr(record, "branch_kind", None)) or "main"
    if branch_kind == "main":
        return _non_empty_str(getattr(record, "session_id", None)) or "(untitled)"
    agent_id = _non_empty_str(getattr(record, "agent_id", None)) or "sidechain"
    return f"Sidechain {agent_id}"


def _session_index_preview(matches: tuple[object, ...]) -> str:
    if not matches:
        return ""
    return _bounded_preview(getattr(matches[0], "snippet", ""))


def _session_index_runtime_events_payload(value: object) -> dict[str, Any]:
    if value is None:
        return {}
    payload = {
        "abort_count": _optional_int(getattr(value, "abort_count", None)) or 0,
        "compact_boundary_count": _optional_int(
            getattr(value, "compact_boundary_count", None)
        )
        or 0,
        "event_count": _optional_int(getattr(value, "event_count", None)) or 0,
        "first_event_at": _optional_float(getattr(value, "first_event_at", None)),
        "last_effective_model": _non_empty_str(
            getattr(value, "last_effective_model", None)
        )
        or "",
        "last_event_at": _optional_float(getattr(value, "last_event_at", None)),
        "last_terminal_reason": _non_empty_str(
            getattr(value, "last_terminal_reason", None)
        )
        or "",
        "model_stream_count": _optional_int(getattr(value, "model_stream_count", None))
        or 0,
        "terminal_count": _optional_int(getattr(value, "terminal_count", None)) or 0,
    }
    usage = getattr(value, "usage", None)
    if usage is not None:
        payload["usage"] = {
            "cache_read": _optional_int(
                getattr(usage, "cache_read_input_tokens", None)
            )
            or 0,
            "cache_write": _optional_int(
                getattr(usage, "cache_creation_input_tokens", None)
            )
            or 0,
            "cost_source": _non_empty_str(getattr(usage, "cost_source", None)) or "",
            "cost_status": _non_empty_str(getattr(usage, "cost_status", None)) or "",
            "cost_usd": _optional_float(getattr(usage, "cost_usd", None)),
            "input": _optional_int(getattr(usage, "input_tokens", None)) or 0,
            "output": _optional_int(getattr(usage, "output_tokens", None)) or 0,
        }
    return payload


def _session_index_runtime_tasks_payload(value: object) -> dict[str, Any]:
    if value is None:
        return {}
    status_counts = getattr(value, "status_counts", None)
    if not isinstance(status_counts, Mapping):
        status_counts = {}
    normalized_counts = {
        str(key): int(value)
        for key, value in status_counts.items()
        if isinstance(key, str) and isinstance(value, int) and value >= 0
    }
    active_count = sum(
        normalized_counts.get(status, 0) for status in ("pending", "running")
    )
    terminal_count = sum(
        normalized_counts.get(status, 0)
        for status in ("completed", "failed", "killed", "auto_blocked")
    )
    return {
        "active_count": active_count,
        "blocked_count": normalized_counts.get("auto_blocked", 0),
        "failed_count": normalized_counts.get("failed", 0),
        "running_count": normalized_counts.get("running", 0),
        "status_counts": normalized_counts,
        "task_count": _optional_int(getattr(value, "task_count", None)) or 0,
        "task_ids": [
            str(task_id)
            for task_id in tuple(getattr(value, "task_ids", ()) or ())[:20]
            if str(task_id)
        ],
        "terminal_count": terminal_count,
    }


def _session_index_usage_payload(value: object) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    input_tokens = _optional_int(value.get("input")) or 0
    output_tokens = _optional_int(value.get("output")) or 0
    cache_write = _optional_int(value.get("cache_write")) or 0
    cache_read = _optional_int(value.get("cache_read")) or 0
    payload: dict[str, Any] = {
        "cache_read": cache_read,
        "cache_write": cache_write,
        "calls": _optional_int(value.get("calls")) or 0,
        "input": input_tokens,
        "output": output_tokens,
        "total": input_tokens + output_tokens + cache_write + cache_read,
    }
    cost_usd = _optional_float(value.get("cost_usd"))
    cost_status = _non_empty_str(value.get("cost_status"))
    cost_source = _non_empty_str(value.get("cost_source"))
    if cost_usd is not None:
        payload["cost_usd"] = cost_usd
    if cost_status is not None:
        payload["cost_status"] = cost_status
    if cost_source is not None:
        payload["cost_source"] = cost_source
    return payload


def _session_index_match_payload(match: object) -> dict[str, Any]:
    return {
        "agent_id": _non_empty_str(getattr(match, "agent_id", None)) or "",
        "created_at": _optional_float(getattr(match, "created_at", None)),
        "entry_id": _non_empty_str(getattr(match, "entry_id", None)) or "",
        "is_sidechain": bool(getattr(match, "is_sidechain", False)),
        "role": _non_empty_str(getattr(match, "role", None)) or "",
        "score": _optional_int(getattr(match, "score", None)) or 0,
        "snippet": _bounded_preview(getattr(match, "snippet", "")),
        "snippet_truncated": bool(getattr(match, "snippet_truncated", False)),
    }


def _session_list_item(
    record: SessionCatalogRecord,
    *,
    live_ids: frozenset[str],
    recovery: _CatalogRecoveryAvailability | None,
    index_status: str = "catalog_cache",
) -> dict[str, Any]:
    status = record.status
    if status == "live" and record.session_id not in live_ids:
        status = "recovery_staged"
    return {
        "catalog_backed": True,
        "deletable": record.session_id not in live_ids,
        "id": record.session_id,
        "last_active": record.last_active_at,
        "message_count": record.message_count,
        "model": record.model or "",
        "preview": record.preview,
        "provider_profile": record.provider_profile or "",
        "runtime_profile": _catalog_runtime_profile_payload(record.runtime_profile),
        "index_status": index_status,
        "recoverable": bool(recovery and recovery.recoverable),
        "recovery_status": recovery.status if recovery is not None else "unavailable",
        "session_key": record.session_id,
        "source": "catalog",
        "started_at": record.created_at,
        "status": status,
        "title": record.title,
        "workspace_profile_hash": record.workspace_profile_hash or "",
    }


def _session_list_sort_key(row: Mapping[str, Any]) -> tuple[float, float, str]:
    return (
        -_sort_timestamp(row.get("last_active")),
        -_sort_timestamp(row.get("started_at")),
        str(row.get("id") or row.get("session_key") or ""),
    )


def _sort_timestamp(value: object) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


def _catalog_runtime_profile_payload(runtime_profile: Mapping[str, Any]) -> dict[str, Any]:
    payload = dict(runtime_profile)
    preset = _non_empty_str(payload.get("preset"))
    if preset is None:
        return payload
    migrated = migrate_preset_name(preset)
    if migrated.legacy_preset is not None:
        payload["preset"] = migrated.preset
        payload["preset_legacy_name"] = migrated.legacy_preset
        payload["preset_mapping_notes"] = [migrated.note] if migrated.note else []
    if migrated.preset not in _CURATED_PRESETS:
        payload["preset_disabled_reason"] = (
            f"stored preset {preset} is not supported by this TUI/kernel contract"
        )
    return payload


def _runtime_identity_summary(session: object) -> dict[str, Any]:
    if not hasattr(session, "handles"):
        return {}
    try:
        from raygent_harness.services.runtime_identity import describe_runtime_session
    except Exception:
        return {}
    try:
        snapshot = describe_runtime_session(session)
    except Exception as exc:
        return {
            "available": False,
            "warning": _catalog_warning(exc),
        }

    descriptors = tuple(getattr(snapshot, "descriptors", ()) or ())
    kinds: list[str] = []
    descriptor_types: list[str] = []
    refs: list[dict[str, Any]] = []
    for descriptor in descriptors[:20]:
        descriptor_type = type(descriptor).__name__
        if descriptor_type not in descriptor_types:
            descriptor_types.append(descriptor_type)
        ref = getattr(descriptor, "ref", None)
        kind = _non_empty_str(getattr(ref, "kind", None))
        if kind and kind not in kinds:
            kinds.append(kind)
        if kind:
            refs.append(
                {
                    "agent_id_present": bool(getattr(ref, "agent_id", None)),
                    "kind": kind,
                    "runtime_session_id_present": bool(
                        getattr(ref, "runtime_session_id", None)
                    ),
                    "session_id_present": bool(getattr(ref, "session_id", None)),
                }
            )

    warnings = [
        _catalog_warning_text(str(warning))
        for warning in tuple(getattr(snapshot, "warnings", ()) or ())[:5]
    ]
    return {
        "available": True,
        "descriptor_count": len(descriptors),
        "descriptor_kinds": kinds,
        "descriptor_refs": refs,
        "descriptor_types": descriptor_types,
        "schema": "raygent_runtime_identity",
        "session_id_present": bool(getattr(snapshot, "session_id", None)),
        "truncated": bool(getattr(snapshot, "truncated", False)),
        "warnings": warnings,
    }


def _limit_from_params(value: object) -> int:
    if isinstance(value, bool):
        return 200
    if isinstance(value, int):
        return max(0, min(value, 200))
    return 200


async def _resume_raygent_session(
    session: object,
    *,
    session_id: str,
    plan: SessionRecoveryPlan,
) -> tuple[object, dict[str, Any], tuple[dict[str, Any], ...]]:
    try:
        from raygent_harness.sdk import RaygentSession
        from raygent_harness.services.runtime_recovery import (
            RuntimeRecoveryRequest,
            resume_runtime_session,
        )
        from raygent_harness.services.transcript import TranscriptScope
    except ImportError as exc:  # pragma: no cover - environment guard
        raise RuntimeError(
            "raygent_harness recovery APIs are unavailable; install or expose the "
            "sibling Raygent checkout before recovering catalog sessions"
        ) from exc

    config = getattr(session, "config", None)
    deps = getattr(session, "deps", None)
    ctx = getattr(session, "ctx", None)
    if config is None or deps is None or ctx is None:
        raise TypeError("attached Raygent session does not expose recovery handles")
    handles = getattr(session, "handles", None)
    result = await resume_runtime_session(
        RuntimeRecoveryRequest(
            config=config,
            deps=deps,
            ctx=ctx,
            transcript_scope=TranscriptScope(session_id=session_id),
            task_output_store=getattr(handles, "task_output_store", None),
        )
    )
    engine = result.build_query_engine(config, deps, ctx)
    engine_deps = getattr(engine, "_deps", deps)
    if getattr(engine_deps, "transcript_store", None) is not getattr(
        deps,
        "transcript_store",
        None,
    ):
        raise RuntimeError("recovered Raygent engine changed the external transcript store")
    _assert_recovery_store_cohesion(engine_deps, handles)
    recovered_handles = handles
    if recovered_handles is not None:
        try:
            handle_updates: dict[str, object] = {
                "transcript_scope": result.transcript_scope,
                "transcript_store": getattr(engine_deps, "transcript_store", None),
            }
            for field_name in ("runtime_event_scope", "runtime_task_scope"):
                scope = getattr(handles, field_name, None)
                if scope is not None:
                    handle_updates[field_name] = _recovered_runtime_scope(
                        scope,
                        result.transcript_scope,
                    )
            recovered_handles = replace(
                recovered_handles,
                **handle_updates,
            )
        except TypeError:
            recovered_handles = handles
    _assert_recovery_scope_cohesion(recovered_handles, result.transcript_scope)
    recovered_session = RaygentSession(
        engine=engine,
        config=config,
        deps=engine_deps,
        ctx=ctx,
        _handles=recovered_handles,
    )
    superseded_engine = getattr(session, "engine", None)
    if superseded_engine is not None and superseded_engine is not engine:
        close_superseded = getattr(superseded_engine, "close", None)
        if callable(close_superseded):
            close_result = close_superseded()
            if inspect.isawaitable(close_result):
                await close_result
    return (
        recovered_session,
        _runtime_recovery_payload(result, plan=plan),
        _hydrated_transcript_messages(result),
    )


def _assert_recovery_store_cohesion(deps: object, handles: object | None) -> None:
    if handles is None:
        return
    for field_name in (
        "task_store",
        "transcript_store",
        "runtime_event_store",
        "runtime_task_store",
        "observability",
    ):
        deps_store = getattr(deps, field_name, None)
        handle_store = getattr(handles, field_name, None)
        if deps_store is not handle_store:
            raise RuntimeError(
                f"Raygent recovery handle mismatch for external {field_name}"
            )
    deps_output_dir = getattr(deps, "output_dir", None)
    handles_output_dir = getattr(handles, "output_dir", None)
    if deps_output_dir is not None and handles_output_dir is not None:
        if Path(deps_output_dir).expanduser().resolve() != Path(
            handles_output_dir
        ).expanduser().resolve():
            raise RuntimeError("Raygent recovery handle mismatch for external output_dir")


def _assert_recovery_scope_cohesion(
    handles: object | None,
    transcript_scope: object,
) -> None:
    if handles is None:
        return
    if getattr(handles, "transcript_scope", None) is not transcript_scope:
        raise RuntimeError("Raygent recovery handle mismatch for transcript_scope")
    session_id = _non_empty_str(getattr(transcript_scope, "session_id", None))
    runtime_session_id = _non_empty_str(
        getattr(transcript_scope, "runtime_session_id", None)
    )
    agent_id = _non_empty_str(getattr(transcript_scope, "agent_id", None))
    for field_name in ("runtime_event_scope", "runtime_task_scope"):
        scope = getattr(handles, field_name, None)
        scope_session_id = _non_empty_str(getattr(scope, "session_id", None))
        scope_runtime_session_id = _non_empty_str(
            getattr(scope, "runtime_session_id", None)
        )
        scope_agent_id = _non_empty_str(getattr(scope, "agent_id", None))
        if scope is not None and (
            scope_session_id != session_id
            or scope_runtime_session_id != runtime_session_id
            or (hasattr(scope, "agent_id") and scope_agent_id != agent_id)
        ):
            raise RuntimeError(
                f"Raygent recovery handle mismatch for external {field_name}"
            )


def _recovered_runtime_scope(scope: object, transcript_scope: object) -> object:
    updates = {
        field_name: getattr(transcript_scope, field_name, None)
        for field_name in ("session_id", "runtime_session_id", "agent_id")
        if hasattr(scope, field_name)
    }
    try:
        return replace(scope, **updates)
    except TypeError as exc:
        raise RuntimeError("Raygent recovery scope cannot be aligned") from exc


def _runtime_recovery_payload(
    result: object,
    *,
    plan: SessionRecoveryPlan,
) -> dict[str, Any]:
    replay = getattr(result, "replay", None)
    warnings = list(plan.warnings[:5])
    for warning in tuple(getattr(result, "warnings", ()) or ())[:8]:
        source = _non_empty_str(getattr(warning, "source", None)) or "recovery"
        reason = _non_empty_str(getattr(warning, "reason", None)) or str(warning)
        warnings.append(_catalog_warning_text(f"{source}: {reason}"))
    compact_boundaries = tuple(getattr(replay, "compact_boundaries", ()) or ())
    messages = tuple(getattr(replay, "messages", ()) or ())
    content_replacements = tuple(getattr(replay, "content_replacements", ()) or ())
    worktree_statuses = tuple(getattr(result, "worktree_statuses", ()) or ())
    task_output_statuses = tuple(getattr(result, "task_output_statuses", ()) or ())
    payload = {
        "compact_boundary_count": len(compact_boundaries),
        "content_replacement_count": len(content_replacements),
        "last_message_entry_present": bool(
            getattr(result, "last_message_entry_id", None)
        ),
        "message_count": len(messages),
        "plan_status": plan.status,
        "replay_backed": True,
        "status": "recovered",
        "task_output_status_count": len(task_output_statuses),
        "transcript_path_present": bool(getattr(result, "transcript_path", None)),
        "warning_count": len(warnings),
        "warnings": warnings[:10],
        "worktree_status_count": len(worktree_statuses),
    }
    runtime_event_replay = _runtime_event_replay_payload(
        getattr(result, "runtime_event_replay", None)
    )
    if runtime_event_replay:
        payload["runtime_events"] = runtime_event_replay
    return payload


def _runtime_event_replay_payload(value: object) -> dict[str, Any]:
    if value is None:
        return {}
    interrupted_tools = tuple(getattr(value, "interrupted_tools", ()) or ())
    pending_permissions = tuple(getattr(value, "pending_permissions", ()) or ())
    interrupted_streams = tuple(getattr(value, "interrupted_streams", ()) or ())
    warnings = [
        _catalog_warning_text(str(warning))
        for warning in tuple(getattr(value, "warnings", ()) or ())[:10]
    ]
    return {
        "compact_boundary_count": _optional_int(
            getattr(value, "compact_boundary_count", None)
        )
        or 0,
        "completed_tool_count": _optional_int(
            getattr(value, "completed_tool_count", None)
        )
        or 0,
        "event_count": _optional_int(getattr(value, "event_count", None)) or 0,
        "existing_settlement_count": _optional_int(
            getattr(value, "existing_settlement_count", None)
        )
        or 0,
        "interrupted_stream_count": len(interrupted_streams),
        "interrupted_tool_count": len(interrupted_tools),
        "interrupted_work_count": _optional_int(
            getattr(value, "interrupted_work_count", None)
        )
        or 0,
        "last_sequence": _optional_int(getattr(value, "last_sequence", None)),
        "last_terminal_reason": _non_empty_str(
            getattr(value, "last_terminal_reason", None)
        )
        or "",
        "pending_permission_count": len(pending_permissions),
        "settlement_events_written_count": _optional_int(
            getattr(value, "settlement_events_written_count", None)
        )
        or 0,
        "warning_count": len(tuple(getattr(value, "warnings", ()) or ())),
        "warnings": warnings,
    }


def _hydrated_transcript_messages(result: object) -> tuple[dict[str, Any], ...]:
    replay = getattr(result, "replay", None)
    messages = tuple(getattr(replay, "messages", ()) or ())
    return _hydrate_transcript_messages(
        messages,
        limit=_MAX_HYDRATED_TRANSCRIPT_MESSAGES,
    )


def _hydrate_transcript_messages(
    messages: Sequence[object],
    *,
    limit: int,
) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    assistant_ordinal = 0
    for message in messages:
        row = _visible_transcript_row(message)
        if row is None:
            continue
        if row.get("role") == "assistant":
            assistant_ordinal += 1
            row["assistant_ordinal"] = assistant_ordinal
        rows.append(row)
        if len(rows) > limit:
            rows.pop(0)
    return tuple(rows)


def _visible_transcript_row(
    message: object,
    *,
    max_chars: int | None = _MAX_HYDRATED_MESSAGE_CHARS,
) -> dict[str, Any] | None:
    if not isinstance(message, Mapping):
        return None

    role = _non_empty_str(message.get("role"))
    if role not in {"assistant", "system", "tool", "user"}:
        return None

    if role == "tool":
        return {
            "context": "tool result recorded",
            "name": _non_empty_str(message.get("name")) or "tool",
            "role": "tool",
        }

    text = _visible_message_text(message.get("content"), max_chars=max_chars)
    if not text:
        return None
    return {"role": role, "text": text}


def _visible_message_text(
    content: object,
    *,
    max_chars: int | None = _MAX_HYDRATED_MESSAGE_CHARS,
) -> str:
    if isinstance(content, str):
        return _safe_transcript_text(content, max_chars=max_chars)

    if not isinstance(content, (list, tuple)):
        return ""

    chunks: list[str] = []
    for block in content:
        if not isinstance(block, Mapping):
            continue
        if block.get("type") != "text":
            continue
        text = block.get("text")
        if isinstance(text, str) and text.strip():
            chunks.append(text)

    return _safe_transcript_text("\n".join(chunks), max_chars=max_chars)


def _safe_transcript_text(
    value: str,
    *,
    max_chars: int | None = _MAX_HYDRATED_MESSAGE_CHARS,
) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    text = _LOCAL_PATH_RE.sub("[path]", text)
    text = _redact_transcript_secrets(text)
    if max_chars is not None and len(text) > max_chars:
        return text[: max_chars - 1].rstrip() + "…"
    return text


def _redact_transcript_secrets(value: str) -> str:
    text = _AUTHORIZATION_HEADER_RE.sub(r"\1[redacted]", value)
    text = _SECRET_ASSIGNMENT_RE.sub(r"\1[redacted]", text)
    return _SECRET_VALUE_RE.sub("[redacted]", text)


def _contains_secret_like_text(value: str) -> bool:
    lowered = value.casefold()
    return any(marker in lowered for marker in _SECRET_MARKERS) or bool(
        _SECRET_VALUE_RE.search(value)
    )


def _recovery_unavailable_message(plan: SessionRecoveryPlan) -> str:
    payload = plan.payload()
    warnings = payload.get("warnings", [])
    warning_text = "; ".join(str(warning) for warning in warnings[:3])
    status = str(payload.get("status") or "unavailable")
    if warning_text:
        return f"catalog session recovery unavailable: {status}; {warning_text}"
    return f"catalog session recovery unavailable: {status}"


def _recovery_failure_message(exc: BaseException) -> str:
    return _catalog_warning_text(f"catalog session recovery failed: {exc}")


def _catalog_warning(exc: BaseException) -> str:
    return _catalog_warning_text(f"session catalog warning: {exc}")


def _catalog_warning_text(value: str) -> str:
    text = " ".join(str(value).split())
    if _LOCAL_PATH_RE.search(text):
        text = _LOCAL_PATH_RE.sub("[path]", text)
    if _contains_secret_like_text(text):
        return "session catalog warning redacted"
    return text[:300]


def _activation_payload(record: GatewaySessionRecord) -> dict[str, Any]:
    return {
        "session_id": record.session_id,
        "session_key": record.session_id,
        "info": record.info.payload(),
        "messages": [dict(message) for message in record.messages],
        "message_count": record.message_count,
        "running": record.running,
        "status": "working" if record.running else "idle",
        "started_at": record.created_at,
        "inflight": None,
    }


def _session_display_info(session: object) -> dict[str, Any] | None:
    try:
        capabilities = getattr(session, "display_capabilities", None)
    except Exception:
        return None
    if not isinstance(capabilities, DisplayCapabilities):
        return None
    return {
        "schema_version": DISPLAY_SCHEMA_VERSION,
        "transport": "typed_v1",
        "capabilities": display_capabilities_payload(capabilities),
    }


def _close_display_subscription(subscription: object) -> None:
    close = getattr(subscription, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def _raygent_preset_descriptors() -> list[dict[str, Any]]:
    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
        list_presets = getattr(sdk_module, "list_raygent_presets")
        describe_preset = getattr(sdk_module, "describe_raygent_preset")
        resolve_preset = getattr(sdk_module, "resolve_raygent_preset")
        preset_options_type = getattr(sdk_module, "RaygentPresetOptions", None)
        acknowledgements_type = getattr(sdk_module, "RaygentAcknowledgements", None)
        authority_ladder = getattr(
            sdk_module,
            "describe_raygent_developer_authority_ladder",
            None,
        )
        full_agent_manifest = getattr(
            sdk_module,
            "get_raygent_full_agent_capability_manifest",
            None,
        )
    except (AttributeError, ModuleNotFoundError):
        return [_fallback_preset_descriptor(preset) for preset in sorted(_CURATED_PRESETS)]

    descriptors: list[dict[str, Any]] = []
    for preset in list_presets():
        preset_id = str(preset)
        if preset_id not in _CURATED_PRESETS:
            continue
        description = describe_preset(preset)
        descriptor = _descriptor_from_preset_description(preset_id, description)
        inspection_options = _descriptor_inspection_options(
            preset_id,
            preset_options_type=preset_options_type,
            acknowledgements_type=acknowledgements_type,
        )
        try:
            resolution = resolve_preset(preset, options=inspection_options)
        except Exception as exc:  # compatibility errors stay row-local
            descriptor["compatible"] = False
            descriptor["requirement_reason"] = _preset_error_reason(exc)
        else:
            descriptor["compatible"] = True
            descriptor.update(_descriptor_resolution_facts(resolution))

        descriptor["supported"] = True
        descriptor["create_flags"] = _PRESET_CREATE_FLAGS[preset_id]
        if preset_id == "developer":
            descriptor["requires_acknowledgement"] = True
            descriptor["acknowledgements"] = list(DEVELOPER_ACKNOWLEDGEMENT_NAMES)
            descriptor["acknowledgement_descriptions"] = _acknowledgement_descriptions(
                acknowledgements_type,
                names=DEVELOPER_ACKNOWLEDGEMENT_NAMES,
            )
            descriptor["developer_authority_ladder"] = _developer_authority_ladder_payload(
                authority_ladder
            )
        if preset_id == "full_agent":
            descriptor["requires_acknowledgement"] = True
            descriptor["acknowledgements"] = list(_FULL_AGENT_ACKNOWLEDGEMENT_NAMES)
            descriptor["acknowledgement_descriptions"] = _acknowledgement_descriptions(
                acknowledgements_type,
                names=_FULL_AGENT_ACKNOWLEDGEMENT_NAMES,
            )
            descriptor["full_agent_manifest"] = _full_agent_manifest_payload(
                full_agent_manifest
            )

        descriptors.append(_bounded_descriptor(descriptor))

    return descriptors


def _fallback_preset_descriptor(preset: str) -> dict[str, Any]:
    return {
        "capabilities": list(_PRESET_CAPABILITIES.get(preset, ())),
        "context_policy": f'context="{_PRESET_CONTEXT_PROFILE.get(preset, "none")}"',
        "context_profile": _PRESET_CONTEXT_PROFILE.get(preset, "none"),
        "create_flags": _PRESET_CREATE_FLAGS.get(preset, ""),
        "id": preset,
        "label": _preset_label(preset),
        "source": "raygent",
        "supported": preset in _CURATED_PRESETS,
        "tool_names": (),
        "tool_policy": f'tools="{_PRESET_TOOL_PROFILE.get(preset, "none")}"',
        "tool_profile": _PRESET_TOOL_PROFILE.get(preset, "none"),
    }


def _descriptor_from_preset_description(preset: str, description: object) -> dict[str, Any]:
    return {
        "capabilities": list(getattr(description, "capabilities", ()) or ()),
        "context_policy": str(getattr(description, "context_policy", "") or ""),
        "id": preset,
        "label": _preset_label(preset),
        "required_options": list(getattr(description, "required_options", ()) or ()),
        "safety_notes": list(getattr(description, "safety_notes", ()) or ()),
        "source": "raygent",
        "summary": str(getattr(description, "summary", "") or ""),
        "tool_policy": str(getattr(description, "tool_policy", "") or ""),
    }


def _descriptor_inspection_options(
    preset: str,
    *,
    preset_options_type: object,
    acknowledgements_type: object | None = None,
) -> object | None:
    if not callable(preset_options_type):
        return None
    if preset in {"developer", "full_agent"} and callable(acknowledgements_type):
        acknowledgements = acknowledgements_type(
            agents=True,
            filesystem_mutation=True,
            full_agent=preset == "full_agent",
            mcp=True,
            shell=True,
            worktree=True,
        )
        return preset_options_type(acknowledgements=acknowledgements)
    return preset_options_type()


def _descriptor_resolution_facts(resolution: object) -> dict[str, Any]:
    return {
        "context_profile": str(getattr(resolution, "context_profile", "") or ""),
        "enable_bash": bool(getattr(resolution, "enable_bash", False)),
        "preset_overlays": list(getattr(resolution, "overlays", ()) or ()),
        "requires_explicit_permission_options": bool(
            getattr(resolution, "requires_explicit_permission_options", False)
        ),
        "resolved_capabilities": list(
            getattr(resolution, "wired", None)
            or getattr(resolution, "enabled_capabilities", ())
            or ()
        ),
        "resolved_required_options": list(
            getattr(resolution, "requires_wiring", None)
            or getattr(resolution, "required_options", ())
            or ()
        ),
        "recommended": list(getattr(resolution, "recommended", ()) or ()),
        "resolved_safety_notes": list(getattr(resolution, "safety_notes", ()) or ()),
        "tool_names": list(getattr(resolution, "tool_names", ()) or ()),
    }


def _acknowledgement_descriptions(
    acknowledgements_type: object | None,
    *,
    names: tuple[str, ...],
) -> dict[str, str]:
    if not callable(acknowledgements_type):
        return {}
    try:
        descriptions = getattr(acknowledgements_type(), "descriptions", {})
    except Exception:
        return {}
    if not isinstance(descriptions, Mapping):
        return {}
    result: dict[str, str] = {}
    for name in names:
        value = descriptions.get(name)
        if isinstance(value, str) and value.strip():
            result[name] = value.strip()
    return result


def _developer_authority_ladder_payload(ladder_factory: object | None) -> list[dict[str, Any]]:
    if not callable(ladder_factory):
        return []
    try:
        levels = tuple(ladder_factory())
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for level in levels[:12]:
        rows.append(
            {
                "acknowledgements": list(getattr(level, "acknowledgements", ()) or ()),
                "name": str(getattr(level, "name", "") or ""),
                "requires_wiring": list(getattr(level, "requires_wiring", ()) or ()),
                "safety_notes": list(getattr(level, "safety_notes", ()) or ()),
                "summary": str(getattr(level, "summary", "") or ""),
                "title": str(getattr(level, "title", "") or ""),
                "wired": list(getattr(level, "wired", ()) or ()),
            }
        )
    return rows


def _full_agent_manifest_payload(manifest_factory: object | None) -> dict[str, Any]:
    if not callable(manifest_factory):
        return {}
    try:
        manifest = manifest_factory()
    except Exception:
        return {}
    return {
        "excluded": list(getattr(manifest, "excluded", ()) or ()),
        "requires_wiring": list(getattr(manifest, "requires_wiring", ()) or ()),
        "version": str(getattr(manifest, "version", "") or ""),
        "wired": list(getattr(manifest, "wired", ()) or ()),
    }


def _preset_error_reason(exc: BaseException) -> str:
    issues = getattr(exc, "issues", None)
    if isinstance(issues, tuple) and issues:
        reason = "; ".join(_safe_descriptor_text(str(issue)) for issue in issues)
    else:
        reason = _safe_descriptor_text(str(exc))
    return reason or "preset requires additional options or services"


def _bounded_descriptor(descriptor: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in descriptor.items():
        if key == "factory_kwargs":
            continue
        bounded = _bounded_descriptor_value(value)
        if bounded is not None:
            safe[key] = bounded
    return safe


def _bounded_descriptor_value(value: object) -> object | None:
    if isinstance(value, str):
        return _safe_descriptor_text(value)[:500]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, (list, tuple)):
        bounded_items = []
        for item in value[:30]:
            bounded = _bounded_descriptor_value(item)
            if bounded is not None:
                bounded_items.append(bounded)
        return bounded_items
    if isinstance(value, Mapping):
        bounded_map: dict[str, object] = {}
        for item_key, item_value in value.items():
            if not isinstance(item_key, str):
                continue
            bounded = _bounded_descriptor_value(item_value)
            if bounded is not None:
                bounded_map[_safe_descriptor_text(str(item_key))[:100]] = bounded
        return bounded_map
    return None


def _safe_descriptor_text(value: str) -> str:
    text = " ".join(value.split())
    if _contains_secret_like_text(text):
        return "preset requires additional configuration"
    if _LOCAL_PATH_RE.search(text):
        return "preset requires additional local configuration"
    return text


def _preset_label(preset: str) -> str:
    return " ".join(part for part in preset.replace("-", "_").split("_") if part).title()


def _append_transcript_message(
    record: GatewaySessionRecord,
    role: str,
    text: object,
) -> None:
    if role not in {"assistant", "system", "tool", "user"}:
        return
    normalized = _non_empty_str(text)
    if normalized is None:
        return
    record.messages.append({"role": role, "text": normalized})
    if len(record.messages) > _MAX_LIVE_TRANSCRIPT_MESSAGES:
        del record.messages[: len(record.messages) - _MAX_LIVE_TRANSCRIPT_MESSAGES]
    record.preview = _safe_transcript_text(normalized, max_chars=120)
    record.message_count = record.message_count_base + len(record.messages)
    record.last_active_at = time.time()


def _session_preview(record: GatewaySessionRecord) -> str:
    for message in reversed(record.messages):
        text = _non_empty_str(message.get("text"))
        if text is not None:
            return _safe_transcript_text(text, max_chars=120)
    return _safe_transcript_text(record.preview, max_chars=120)


def resolve_provider(spec: object | None) -> object:
    if spec is None:
        return StaticGatewayProvider()
    if isinstance(spec, Mapping):
        ref = _provider_ref_from_mapping(spec)
        config = spec.get("config", {})
        if config is None:
            config = {}
        if not isinstance(config, Mapping):
            raise TypeError("provider config must be an object")
        if ref is None:
            return StaticGatewayProvider(**dict(config))
        return _provider_from_ref(ref, config)
    if not isinstance(spec, str):
        return spec

    ref = spec.strip()
    if not ref:
        return StaticGatewayProvider()
    return _provider_from_ref(ref, {})


def _session_create_provider_spec(
    params: Mapping[str, Any],
    provider_profile: str | None,
) -> object | None:
    if "provider" in params:
        return params.get("provider")
    if provider_profile:
        profile = _provider_profiles().get(provider_profile)
        if profile is not None:
            return _non_empty_str(profile.get("default_provider"))
    return None


def _default_model_for_provider_profile(provider_profile: str | None) -> str | None:
    if not provider_profile:
        return None
    profile = _provider_profiles().get(provider_profile)
    if profile is None:
        return None
    return _non_empty_str(profile.get("default_model"))


def _models_for_provider_profile(profile: Mapping[str, object]) -> list[str]:
    raw_models = profile.get("models")
    models: list[str] = []
    if isinstance(raw_models, (list, tuple)):
        for raw_model in raw_models:
            model = _non_empty_str(raw_model)
            if model and model not in models:
                models.append(model)
    default_model = _non_empty_str(profile.get("default_model"))
    if default_model and default_model not in models:
        models.insert(0, default_model)
    return models


def _provider_from_ref(ref: str, config: Mapping[str, Any]) -> object:
    target = _load_ref(ref)
    if isinstance(target, type):
        created = target(**dict(config))
        if _looks_like_provider(created):
            return created
    if _looks_like_provider(target):
        if config:
            raise TypeError(
                f"provider config cannot be applied to provider instance: {ref}"
            )
        return target
    if callable(target):
        created = target(**dict(config))
        if _looks_like_provider(created):
            return created
    raise TypeError(f"provider reference does not resolve to a Raygent model provider: {ref}")


async def _run_until_result(
    session: object,
    prompt: str,
    *,
    callbacks: object | None,
) -> object:
    run_until_result = getattr(session, "run_until_result", None)
    if callable(run_until_result):
        return await run_until_result(prompt, callbacks=callbacks)

    method = getattr(session, "run", None)
    if not callable(method):
        method = getattr(session, "submit_message", None)
    if not callable(method):
        raise TypeError(
            "attached Raygent session must expose run_until_result(), run(), "
            "or submit_message()"
        )

    result: object | None = None
    async for event in method(prompt, callbacks=callbacks):
        if getattr(event, "type", None) == "result":
            result = event
    if result is None:
        raise RuntimeError("Raygent run completed without a result event")
    return result


def _run_callbacks(
    on_message: SDKMessageCallback | None,
    on_kernel_event: KernelEventCallback | None,
) -> object | None:
    if on_message is None and on_kernel_event is None:
        return None
    try:
        from raygent_harness.sdk import RaygentRunCallbacks
    except ImportError:  # pragma: no cover - fallback for injected fake sessions
        return SimpleNamespace(
            on_message=on_message,
            on_kernel_event=on_kernel_event,
        )
    return RaygentRunCallbacks(
        on_message=on_message,
        on_kernel_event=on_kernel_event,
    )


def _run_blocking(coro: Any) -> object:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    raise RuntimeError("GatewaySessionManager cannot run blocking work inside an active event loop")


async def _close_attached_session(session: object) -> None:
    session_failure: Exception | None = None
    try:
        close = getattr(session, "close", None)
        if callable(close):
            result = close()
            if inspect.isawaitable(result):
                await result
        else:
            abort = getattr(session, "abort", None)
            if callable(abort):
                abort()
    except Exception as exc:
        session_failure = exc

    display_failure: Exception | None = None
    display_session = getattr(session, "display_session", None)
    try:
        drain = getattr(display_session, "drain", None)
        if callable(drain):
            result = drain()
            if inspect.isawaitable(result):
                await result
        close_display = getattr(display_session, "close", None)
        if callable(close_display):
            result = close_display()
            if inspect.isawaitable(result):
                await result
    except Exception as exc:
        display_failure = exc

    if session_failure is not None:
        raise session_failure
    if display_failure is not None:
        raise display_failure


async def _drain_attached_display_delivery(
    session: object,
    subscription: object,
) -> None:
    display_session = getattr(session, "display_session", None)
    drain = getattr(display_session, "drain", None)
    if callable(drain):
        result = drain()
        if inspect.isawaitable(result):
            await result

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 1.0
    while not bool(getattr(subscription, "empty", True)):
        if loop.time() >= deadline:
            raise TimeoutError("display subscription did not drain")
        await asyncio.sleep(0)

    # The consumer pops before invoking the product callback. Running on the
    # same loop means this yield cannot complete until that callback returns.
    await asyncio.sleep(0)


def _load_ref(ref: str) -> object:
    module_name, attr = _split_ref(ref)
    module = importlib.import_module(module_name)
    target: object = module
    for part in attr.split("."):
        target = getattr(target, part)
    return target


def _split_ref(ref: str) -> tuple[str, str]:
    module_name, sep, attr = ref.partition(":")
    if not sep:
        module_name, sep, attr = ref.rpartition(".")
    if not module_name or not attr:
        raise ValueError(f"provider reference must be 'module:attr' or 'module.attr': {ref}")
    return module_name, attr


def _provider_ref_from_mapping(spec: Mapping[str, Any]) -> str | None:
    for key in ("ref", "import", "import_path", "path"):
        value = spec.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _preset_profile_from_params(params: Mapping[str, Any]) -> GatewayPresetProfile:
    raw_preset = _non_empty_str(params.get("preset"))
    preset_migration = migrate_preset_name(raw_preset) if raw_preset is not None else None
    preset = preset_migration.preset if preset_migration is not None else None
    overlays = _preset_overlays_from_params(params.get("overlays"))
    parsed_options = _preset_options_from_params(params.get("preset_options"))
    safety_acknowledgements = parsed_options.acknowledgements
    mcp_trust_digest = _non_empty_str(params.get("mcp_trust_digest"))
    if mcp_trust_digest is not None and _MCP_TRUST_DIGEST_RE.fullmatch(mcp_trust_digest) is None:
        raise ValueError("mcp_trust_digest must be a lowercase SHA-256 digest")
    if preset is None:
        if overlays:
            raise ValueError("Raygent preset overlays require preset")
        if parsed_options.enabled:
            raise ValueError("Raygent preset_options require preset")
        return GatewayPresetProfile()

    if preset not in _CURATED_PRESETS:
        choices = ", ".join(sorted(_CURATED_PRESETS))
        raise ValueError(f"Raygent preset must be one of: {choices}")

    mapping_notes: list[str] = []
    if preset_migration and preset_migration.note:
        mapping_notes.append(preset_migration.note)
    if raw_preset == "full_developer":
        merged = full_developer_acknowledgements()
        merged.update(safety_acknowledgements)
        safety_acknowledgements = merged
    if safety_acknowledgements and preset not in {"developer", "full_agent"}:
        raise ValueError(
            "Raygent preset acknowledgements are only supported for developer and full_agent"
        )
    if mcp_trust_digest is not None and safety_acknowledgements.get("mcp") is not True:
        raise ValueError("mcp_trust_digest requires the current-session MCP acknowledgement")
    if parsed_options.memory_dir is not None and preset != "full_agent":
        raise ValueError("Raygent preset_options.memory_dir is only supported for full_agent")
    if (
        preset == "developer"
        and safety_acknowledgements.get("shell") is True
        and safety_acknowledgements.get("filesystem_mutation") is not True
    ):
        raise ValueError(
            "Raygent developer shell acknowledgement requires filesystem_mutation"
        )
    if preset == "full_agent":
        missing = [
            name
            for name in _FULL_AGENT_ACKNOWLEDGEMENT_NAMES
            if safety_acknowledgements.get(name) is not True
        ]
        if missing:
            raise ValueError(
                "Raygent full_agent preset requires acknowledgements: "
                + ", ".join(missing)
            )

    return GatewayPresetProfile(
        preset=preset,
        overlays=overlays,
        safety_acknowledgements=safety_acknowledgements,
        memory_dir=parsed_options.memory_dir,
        prompt_fragment=parsed_options.prompt_fragment,
        disable_prompt_fragment=parsed_options.disable_prompt_fragment,
        enable_session_index=parsed_options.enable_session_index,
        enable_runtime_events=parsed_options.enable_runtime_events,
        enable_runtime_tasks=parsed_options.enable_runtime_tasks,
        enable_compaction=parsed_options.enable_compaction,
        legacy_preset=(
            preset_migration.legacy_preset
            if preset_migration is not None
            else None
        ),
        mapping_notes=tuple(mapping_notes),
        mcp_trust_digest=mcp_trust_digest,
    )


def _preset_overlays_from_params(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        raw_values = tuple(part.strip() for part in value.split(",") if part.strip())
    elif isinstance(value, (list, tuple)):
        raw_values = tuple(value)
    else:
        raise ValueError("Raygent preset overlays must be an array or comma string")

    migrated = migrate_overlays(raw_values)
    overlays: list[str] = []
    for raw in raw_values:
        if not isinstance(raw, str):
            raise ValueError("Raygent preset overlays must be strings")
    for overlay in migrated.overlays:
        if not overlay:
            continue
        if overlay not in CURATED_OVERLAYS:
            choices = ", ".join(sorted(CURATED_OVERLAYS))
            raise ValueError(f"Raygent preset overlays must be one of: {choices}")
        if overlay not in overlays:
            overlays.append(overlay)
    return tuple(overlays)


def _preset_options_from_params(value: object) -> _ParsedPresetOptions:
    if value is None:
        return _ParsedPresetOptions()
    if not isinstance(value, Mapping):
        raise ValueError("Raygent preset_options must be an object")
    raw_acknowledgements = value.get("acknowledgements")
    nested_keys: set[str] = set()
    if raw_acknowledgements is not None:
        if not isinstance(raw_acknowledgements, Mapping):
            raise ValueError("Raygent preset_options.acknowledgements must be an object")
        nested_keys = {str(key) for key in raw_acknowledgements}
    allowed = _ACKNOWLEDGEMENT_KEYS | _LEGACY_ACK_KEYS | {
        "acknowledgements",
        "disable_prompt_fragment",
        "enable_compaction",
        "enable_runtime_events",
        "enable_session_index",
        "enable_runtime_tasks",
        "memory_dir",
        "prompt_fragment",
    }
    unknown = sorted(str(key) for key in value if key not in allowed)
    unknown.extend(sorted(key for key in nested_keys if key not in _ACKNOWLEDGEMENT_KEYS))
    if unknown:
        raise ValueError(
            "Raygent preset_options contains unsupported field(s): "
            + ", ".join(unknown)
        )

    for key, raw in value.items():
        if key in {"acknowledgements", "memory_dir", "prompt_fragment"}:
            continue
        if key in allowed and not isinstance(raw, bool):
            raise ValueError(f"Raygent preset_options.{key} must be a boolean")
    memory_dir = None
    if "memory_dir" in value:
        memory_dir = _non_empty_str(value.get("memory_dir"))
        if memory_dir is None:
            raise ValueError("Raygent preset_options.memory_dir must be a non-empty string")
    prompt_fragment = None
    if "prompt_fragment" in value:
        raw_prompt_fragment = value.get("prompt_fragment")
        if not isinstance(raw_prompt_fragment, str):
            raise ValueError("Raygent preset_options.prompt_fragment must be a string")
        prompt_fragment = raw_prompt_fragment
    if isinstance(raw_acknowledgements, Mapping):
        for key, raw in raw_acknowledgements.items():
            if not isinstance(raw, bool):
                raise ValueError(
                    f"Raygent preset_options.acknowledgements.{key} must be a boolean"
                )
    return _ParsedPresetOptions(
        acknowledgements=coerce_acknowledgements(value),
        memory_dir=memory_dir,
        prompt_fragment=prompt_fragment,
        disable_prompt_fragment=value.get("disable_prompt_fragment") is True,
        enable_session_index=value.get("enable_session_index", True) is not False,
        enable_runtime_events=value.get("enable_runtime_events", True) is not False,
        enable_runtime_tasks=value.get("enable_runtime_tasks", True) is not False,
        enable_compaction=value.get("enable_compaction", True) is not False,
    )


def _validate_runtime_profile_preset_boundary(
    params: Mapping[str, Any],
    preset_profile: GatewayPresetProfile,
) -> None:
    if not preset_profile.enabled:
        return
    if "runtime_profile" in params or any(key in params for key in _RUNTIME_PROFILE_KEYS):
        raise ValueError(
            "Raygent preset session.create cannot be combined with runtime_profile "
            "or manual tools/context fields"
        )


def _preset_factory_options(
    preset_profile: GatewayPresetProfile,
    *,
    cwd: str,
) -> dict[str, object]:
    if preset_profile.preset is None:
        return {}
    return {
        "overlays": preset_profile.overlays,
        "preset": preset_profile.preset,
        "preset_options": _raygent_preset_options(preset_profile, cwd=cwd),
    }


def _workspace_skill_factory_options(
    cwd: str,
    *,
    workspace_profile: WorkspaceProfile,
    runtime_profile: GatewayRuntimeProfile,
    preset_profile: GatewayPresetProfile,
) -> dict[str, object]:
    if not _session_runtime_supports_model_visible_skills(
        runtime_profile,
        preset_profile,
    ):
        return {}

    skill_runtime = build_workspace_skill_runtime(cwd, profile=workspace_profile)
    agent_runtime = build_workspace_agent_runtime(cwd, profile=workspace_profile)
    mcp_client = (
        build_mcp_gateway_client(
            cwd,
            profile=workspace_profile,
            trusted_config_digest=preset_profile.mcp_trust_digest,
            require_trust=True,
        )
        if _preset_acknowledged(preset_profile, "mcp")
        else None
    )
    if skill_runtime is None and agent_runtime is None and mcp_client is None:
        return {}

    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
        tools_module = importlib.import_module("raygent_harness.tools")
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness is required for runtime workspace skills"
        ) from exc

    agent_options_type = getattr(sdk_module, "RaygentAgentOptions", None)
    create_skill_catalog_provider = getattr(
        tools_module,
        "create_skill_catalog_provider",
        None,
    )
    create_mcp_tools_catalog_provider = getattr(
        tools_module,
        "create_mcp_tools_catalog_provider",
        None,
    )
    if not callable(agent_options_type):
        raise ValueError(
            "raygent_harness does not expose runtime workspace agent options"
        )
    if skill_runtime is not None and not callable(create_skill_catalog_provider):
        raise ValueError(
            "raygent_harness does not expose runtime workspace skill support"
        )
    if mcp_client is not None and not callable(create_mcp_tools_catalog_provider):
        raise ValueError("raygent_harness does not expose runtime MCP tool support")

    provider = None
    if skill_runtime is not None:
        provider = create_skill_catalog_provider(
            agent_definitions=(
                agent_runtime.agent_definitions if agent_runtime is not None else None
            ),
            upstream=provider,
        )
    if agent_runtime is not None:
        provider = _create_deferred_workspace_agent_catalog_provider(
            agent_runtime.agent_definitions,
            upstream=provider,
        )
    if mcp_client is not None:
        provider = create_mcp_tools_catalog_provider(
            client=mcp_client,
            upstream=provider,
        )

    options: dict[str, object] = {
        "agent_options": agent_options_type(
            skill_provider=skill_runtime.provider if skill_runtime is not None else None,
        )
    }
    if provider is not None:
        options["tool_catalog_provider"] = provider
    return options


def _session_uses_workspace_agent_runtime(
    cwd: str,
    *,
    workspace_profile: WorkspaceProfile,
    runtime_profile: GatewayRuntimeProfile,
    preset_profile: GatewayPresetProfile,
) -> bool:
    if not _session_runtime_supports_model_visible_skills(
        runtime_profile,
        preset_profile,
    ):
        return False
    if preset_profile.enabled and not preset_profile.enable_runtime_tasks:
        return False
    return build_workspace_agent_runtime(cwd, profile=workspace_profile) is not None


def _preset_acknowledged(preset_profile: GatewayPresetProfile, name: str) -> bool:
    return bool(preset_profile.safety_acknowledgements.get(name))


def _create_deferred_workspace_agent_catalog_provider(
    agent_definitions: tuple[object, ...],
    *,
    upstream: object | None = None,
) -> object:
    try:
        from raygent_harness.core.permissions import OtherPermissionDecisionReason
        from raygent_harness.core.tool import (
            ToolResult,
            ToolSpec,
            ValidationError,
            build_tool,
        )
        from raygent_harness.tools import (
            AGENT_TOOL_NAME,
            AgentToolInput,
            build_agent_tool,
        )
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness does not expose runtime workspace agent support"
        ) from exc

    agent_types = tuple(str(getattr(agent, "agent_type", "")) for agent in agent_definitions)

    def runtime_tool(ctx: object) -> object | None:
        runtime = getattr(ctx, "runtime", None)
        config = getattr(runtime, "config", None)
        deps = getattr(runtime, "deps", None)
        if config is None or deps is None:
            return None
        return build_agent_tool(
            parent_config=config,
            parent_deps=deps,
            agent_definitions=agent_definitions,
            allowed_agent_types=agent_types,
        )

    async def validate_input(input_: object, ctx: object) -> object:
        tool = runtime_tool(ctx)
        if tool is None:
            return ValidationError(
                message="Workspace Agent requires an active Raygent runtime context."
            )
        return await tool.validate_input(input_, ctx)

    async def check_permissions(
        input_: object,
        ctx: object,
        permission_context: object,
    ) -> object:
        tool = runtime_tool(ctx)
        if tool is None:
            from raygent_harness.core.permissions import PermissionDenyDecision

            return PermissionDenyDecision(
                message="Workspace Agent requires an active Raygent runtime context.",
                decision_reason=OtherPermissionDecisionReason(
                    reason="workspace_agent_runtime_unavailable"
                ),
            )
        return await tool.check_permissions(input_, ctx, permission_context)

    async def call(input_: object, ctx: object) -> AsyncIterator[object]:
        tool = runtime_tool(ctx)
        if tool is None:
            yield ToolResult(
                content="Workspace Agent unavailable: active Raygent runtime context missing.",
                is_error=True,
            )
            return
        async for event in tool.call(input_, ctx):
            yield event

    async def prompt(_ctx: object | None = None) -> str:
        rows = "\n".join(
            f"- {getattr(agent, 'agent_type', 'agent')}: {getattr(agent, 'description', '')}"
            for agent in agent_definitions
        )
        return (
            "Launch a Raygent workspace subagent. Use this when a task should be "
            "delegated to one of the workspace-defined agents.\n\n"
            f"Available workspace agents:\n{rows}"
        )

    async def describe(input_: object, ctx: object) -> str:
        tool = runtime_tool(ctx)
        if tool is None:
            return "Launch a Raygent workspace subagent."
        return await tool.describe(input_, ctx)

    def activity(input_: object) -> str | None:
        subagent_type = getattr(input_, "subagent_type", None) or "worker"
        return f"Launching workspace agent: {subagent_type}"

    deferred_tool = build_tool(
        ToolSpec(
            name=AGENT_TOOL_NAME,
            aliases=(),
            description="Launch a Raygent workspace subagent.",
            search_hint="delegate work to a workspace agent",
            input_model=AgentToolInput,
            call=call,
            prompt=prompt,
            validate_input=validate_input,
            check_permissions=check_permissions,
            describe=describe,
            is_concurrency_safe=False,
            is_read_only=False,
            is_destructive=True,
            is_open_world=True,
            should_defer=False,
            always_load=True,
            max_result_size_chars=100_000,
            get_activity_description=activity,
        )
    )

    async def provider(config: object, ctx: object, skills: object, /) -> object:
        tools = await upstream(config, ctx, skills) if callable(upstream) else getattr(config, "tools", ())
        if tools is None:
            tools = getattr(config, "tools", ())
        without_existing = tuple(tool for tool in tools if getattr(tool, "name", None) != AGENT_TOOL_NAME)
        return (*without_existing, deferred_tool)

    return provider


def _session_runtime_supports_model_visible_skills(
    runtime_profile: GatewayRuntimeProfile,
    preset_profile: GatewayPresetProfile,
) -> bool:
    if preset_profile.preset is not None:
        return _PRESET_TOOL_PROFILE.get(preset_profile.preset, "none") != "none"
    return runtime_profile.tools != "none"


def _raygent_preset_options(
    preset_profile: GatewayPresetProfile,
    *,
    cwd: str,
) -> object:
    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness.sdk is required for Raygent preset options"
        ) from exc
    options_type = getattr(sdk_module, "RaygentPresetOptions", None)
    acknowledgements_type = getattr(sdk_module, "RaygentAcknowledgements", None)
    if not callable(options_type):
        raise ValueError("raygent_harness.sdk does not expose RaygentPresetOptions")
    if not callable(acknowledgements_type):
        raise ValueError("raygent_harness.sdk does not expose RaygentAcknowledgements")

    acknowledgement_values = {
        name: bool(preset_profile.safety_acknowledgements.get(name))
        for name in ACKNOWLEDGEMENT_NAMES
    }
    kwargs: dict[str, object] = {
        "project_root": cwd,
        "acknowledgements": acknowledgements_type(**acknowledgement_values),
        "disable_prompt_fragment": preset_profile.disable_prompt_fragment,
        "enable_compaction": preset_profile.enable_compaction,
        "enable_runtime_events": preset_profile.enable_runtime_events,
        "enable_session_index": preset_profile.enable_session_index,
        "enable_runtime_tasks": preset_profile.enable_runtime_tasks,
    }
    if preset_profile.prompt_fragment is not None:
        kwargs["prompt_fragment"] = preset_profile.prompt_fragment
    if preset_profile.memory_dir is not None:
        memory_dir = Path(preset_profile.memory_dir).expanduser()
        if not memory_dir.is_absolute():
            memory_dir = Path(cwd).expanduser() / memory_dir
        kwargs["memory_dir"] = memory_dir
    return options_type(**kwargs)


def _session_runtime_profile_payload(
    runtime_profile: GatewayRuntimeProfile,
    preset_profile: GatewayPresetProfile,
) -> dict[str, Any]:
    if preset_profile.enabled:
        return preset_profile.payload()
    return runtime_profile.payload()


def _runtime_profile_with_recovery_block(
    runtime_profile: Mapping[str, Any],
    reason: str,
) -> dict[str, Any]:
    payload = dict(runtime_profile)
    existing = _non_empty_str(payload.get("recovery_blocked_reason"))
    payload["recovery_blocked_reason"] = "; ".join(
        item for item in (existing, reason) if item
    )
    return payload


def _catalog_memory_dir(value: str) -> str | None:
    path = Path(value.strip())
    if path.is_absolute() or ".." in path.parts:
        return None
    normalized = path.as_posix()
    if normalized in {"", "."}:
        return None
    return normalized


def _pending_session_tool_inventory() -> dict[str, Any]:
    return {
        "available": False,
        "count": None,
        "names": [],
        "source": "raygent_event",
        "truncated": False,
    }


def _session_root_agent_id(session: object) -> str | None:
    return (
        _non_empty_str(_field_value(_field_value(session, "ctx"), "agent_id"))
        or _non_empty_str(_field_value(_field_value(session, "config"), "agent_id"))
        or _non_empty_str(
            _field_value(_field_value(session, "transcript_scope"), "agent_id")
        )
    )


def _tool_inventory_payload_from_kernel_event(
    event: object,
) -> dict[str, Any] | None:
    if _field_value(event, "type") != "tool.catalog.completed":
        return None
    policy = _non_empty_str(_field_value(event, "content_policy"))
    if policy not in {"metadata_only", "redacted"}:
        return None
    data = _field_value(event, "data")
    if not isinstance(data, Mapping):
        return None
    count = data.get("output_tool_count")
    failed = data.get("failed")
    raw_names = data.get("tool_names")
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or count < 0
        or not isinstance(failed, bool)
        or not isinstance(raw_names, (list, tuple))
    ):
        return None

    names: list[str] = []
    seen: set[str] = set()
    for value in raw_names:
        if not isinstance(value, str) or not value.strip():
            return None
        name = value.strip()
        if name in seen:
            continue
        seen.add(name)
        names.append(name)
    if len(names) > count:
        return None

    shown = names[:_MAX_TOOL_INVENTORY_NAMES]
    inventory: dict[str, Any] = {
        "available": True,
        "count": count,
        "names": shown,
        "source": "raygent_event",
        "truncated": len(names) > len(shown) or count > len(shown),
    }
    if failed:
        inventory["warning"] = (
            "Raygent's tool catalog provider failed; showing the fallback "
            "catalog used for this turn."
        )
    return inventory


def _tool_inventory_tools(inventory: Mapping[str, Any]) -> dict[str, list[str]]:
    if inventory.get("available") is not True:
        return {}
    names = [
        name
        for name in (str(value).strip() for value in inventory.get("names", ()))
        if name
    ]
    return {"runtime": names} if names else {}


def _session_params_with_workspace_defaults(
    params: Mapping[str, Any],
    workspace_profile: WorkspaceProfile,
) -> dict[str, Any]:
    if workspace_profile.config_present and not workspace_profile.valid:
        raise ValueError(
            "invalid workspace profile: " + "; ".join(workspace_profile.errors[:3])
        )

    merged = dict(params)
    defaults = dict(workspace_profile.session_defaults)
    if not defaults:
        return merged

    if "model" not in merged and "model" in defaults:
        merged["model"] = defaults["model"]
    if (
        "provider_profile" not in merged
        and "provider" not in merged
        and "provider_profile" in defaults
    ):
        merged["provider_profile"] = defaults["provider_profile"]

    applied_profile_preset = False
    if (
        "preset" not in merged
        and "preset" in defaults
        and not _has_runtime_profile_request(merged)
    ):
        merged["preset"] = defaults["preset"]
        applied_profile_preset = True
    if applied_profile_preset and "overlays" not in merged and "overlays" in defaults:
        merged["overlays"] = defaults["overlays"]
    if (
        applied_profile_preset
        and "preset_options" not in merged
        and "preset_options" in defaults
    ):
        safe_options = _workspace_safe_preset_options(defaults["preset_options"])
        if safe_options:
            merged["preset_options"] = safe_options

    if (
        "runtime_profile" in defaults
        and "preset" not in merged
        and not _has_runtime_profile_request(merged)
    ):
        merged["runtime_profile"] = defaults["runtime_profile"]

    return merged


def _workspace_safe_preset_options(value: object) -> dict[str, object]:
    """Keep non-authority workspace defaults without accepting repo-authored trust."""

    if not isinstance(value, Mapping):
        return {}
    unsafe = _ACKNOWLEDGEMENT_KEYS | _LEGACY_ACK_KEYS | {"acknowledgements"}
    return {
        str(key): item
        for key, item in value.items()
        if str(key) not in unsafe
    }


def _has_runtime_profile_request(params: Mapping[str, Any]) -> bool:
    return "runtime_profile" in params or any(key in params for key in _RUNTIME_PROFILE_KEYS)


def _runtime_profile_from_params(params: Mapping[str, Any]) -> GatewayRuntimeProfile:
    raw_profile = params.get("runtime_profile")
    if raw_profile is None:
        profile_data: dict[str, Any] = {}
    elif isinstance(raw_profile, Mapping):
        unknown = sorted(str(key) for key in raw_profile if key not in _RUNTIME_PROFILE_KEYS)
        if unknown:
            raise ValueError(
                "runtime_profile contains unsupported field(s): " + ", ".join(unknown)
            )
        profile_data = dict(raw_profile)
    else:
        raise ValueError("runtime_profile must be an object")

    merged = {
        key: params[key]
        for key in _RUNTIME_PROFILE_KEYS
        if key in params and key not in profile_data
    }
    merged.update(profile_data)

    tools = _runtime_choice(
        merged.get("tools"),
        allowed=_TOOL_PROFILES,
        default="none",
        field="runtime_profile.tools",
    )
    context = _runtime_choice(
        merged.get("context"),
        allowed=_CONTEXT_PROFILES,
        default="none",
        field="runtime_profile.context",
    )
    permission_mode = _runtime_choice(
        merged.get("permission_mode"),
        allowed=_PERMISSION_MODES,
        default="default",
        field="runtime_profile.permission_mode",
    )
    enable_bash = _runtime_bool(
        merged.get("enable_bash"),
        default=False,
        field="runtime_profile.enable_bash",
    )
    enable_goal_runtime = _runtime_bool(
        merged.get("enable_goal_runtime"),
        default=False,
        field="runtime_profile.enable_goal_runtime",
    )
    goal_runtime_install_on_create = _runtime_bool(
        merged.get("goal_runtime_install_on_create"),
        default=False,
        field="runtime_profile.goal_runtime_install_on_create",
    )

    if enable_bash and tools != "project":
        raise ValueError("runtime_profile.enable_bash requires tools='project'")
    if goal_runtime_install_on_create and not enable_goal_runtime:
        raise ValueError(
            "runtime_profile.goal_runtime_install_on_create requires "
            "enable_goal_runtime=true"
        )

    return GatewayRuntimeProfile(
        tools=tools,
        context=context,
        permission_mode=permission_mode,
        enable_bash=enable_bash,
        enable_goal_runtime=enable_goal_runtime,
        goal_runtime_install_on_create=goal_runtime_install_on_create,
    )


def _runtime_choice(
    value: object,
    *,
    allowed: frozenset[str],
    default: str,
    field: str,
) -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    normalized = value.strip()
    if normalized not in allowed:
        choices = ", ".join(sorted(allowed))
        raise ValueError(f"{field} must be one of: {choices}")
    return normalized


def _runtime_bool(value: object, *, default: bool, field: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValueError(f"{field} must be a boolean")


def _runtime_factory_options(runtime_profile: GatewayRuntimeProfile) -> dict[str, object]:
    options: dict[str, object] = {}
    if runtime_profile.enable_bash:
        options["tool_profile_options"] = _tool_profile_options(enable_bash=True)
    if runtime_profile.permission_mode != "default":
        options["permission_context"] = _permission_context(
            mode=runtime_profile.permission_mode
        )
    if runtime_profile.enable_goal_runtime:
        options["goal_runtime_options"] = _goal_runtime_options(
            install_on_create=runtime_profile.goal_runtime_install_on_create
        )
    return options


def _tool_profile_options(*, enable_bash: bool) -> object:
    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness.sdk is required for Raygent tool profile options"
        ) from exc
    options = getattr(sdk_module, "RaygentToolProfileOptions", None)
    if not callable(options):
        raise ValueError("raygent_harness.sdk does not expose RaygentToolProfileOptions")
    return options(enable_bash=enable_bash)


def _permission_context(*, mode: str) -> object:
    try:
        permissions_module = importlib.import_module("raygent_harness.core.permissions")
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness.core.permissions is required for permission mode options"
        ) from exc
    context = getattr(permissions_module, "ToolPermissionContext", None)
    if not callable(context):
        raise ValueError(
            "raygent_harness.core.permissions does not expose ToolPermissionContext"
        )
    return context(mode=mode)


def _goal_runtime_options(*, install_on_create: bool) -> object:
    try:
        sdk_module = importlib.import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness.sdk is required for Raygent goal runtime options"
        ) from exc
    options = getattr(sdk_module, "RaygentGoalRuntimeOptions", None)
    if not callable(options):
        raise ValueError("raygent_harness.sdk does not expose RaygentGoalRuntimeOptions")
    return options(install_on_create=install_on_create)


def _model_option_providers(
    *,
    current_model: str,
    current_profile: str | None,
) -> list[dict[str, Any]]:
    providers: list[dict[str, Any]] = []
    for slug, profile in _provider_profiles().items():
        default_model = _non_empty_str(profile.get("default_model"))
        credential_hint = _non_empty_str(profile.get("credential_hint"))
        provider_import = _non_empty_str(profile.get("default_provider"))
        readiness = _provider_readiness(slug, profile)
        models = _models_for_provider_profile(profile)
        row: dict[str, Any] = {
            "authenticated": readiness["authenticated"],
            "credential_status": readiness["credential_status"],
            "dependency_status": readiness["dependency_status"],
            "is_current": slug == current_profile or (not current_profile and current_model in models),
            "models": models,
            "name": _non_empty_str(profile.get("label")) or slug,
            "provider_import_status": readiness["provider_import_status"],
            "ready": readiness["ready"],
            "setup_hint": readiness["setup_hint"],
            "slug": slug,
            "total_models": len(models),
        }
        if credential_hint:
            row["auth_type"] = "external"
            row["key_env"] = credential_hint
            row["warning"] = readiness["warning"]
        elif slug == "custom":
            row["warning"] = readiness["warning"]
        if provider_import:
            row["provider_import"] = provider_import
        sdk_policy = profile.get("provider_sdk_policy")
        if sdk_policy:
            row["provider_sdk_policy"] = sdk_policy
        providers.append(row)
    return providers


def _provider_readiness(
    slug: str,
    profile: Mapping[str, object],
) -> dict[str, Any]:
    credential_hint = _non_empty_str(profile.get("credential_hint"))
    provider_import = _non_empty_str(profile.get("default_provider"))
    credential_status = _credential_status(credential_hint)
    dependency_status = _dependency_status(slug)
    provider_import_status = _provider_import_status(provider_import)

    ready = (
        bool(provider_import)
        and credential_status in {"not_required", "present"}
        and dependency_status in {"available", "not_required"}
        and provider_import_status == "available"
    )
    authenticated = credential_status != "missing"

    if slug == "custom":
        setup_hint = "custom providers require explicit model/provider arguments"
    elif provider_import_status == "invalid":
        setup_hint = f"provider factory import is invalid: {provider_import}"
    elif provider_import_status == "missing":
        setup_hint = f"provider factory import is unavailable: {provider_import}"
    elif credential_status == "missing" and dependency_status == "missing" and credential_hint:
        package = _OPTIONAL_PROVIDER_DEPENDENCIES.get(slug, slug)
        setup_hint = (
            f"configure {credential_hint} in env or .env and install optional "
            f"dependency {package!r} before real runs"
        )
    elif credential_status == "missing" and credential_hint:
        setup_hint = f"configure {credential_hint} in env or .env before real runs"
    elif dependency_status == "missing":
        package = _OPTIONAL_PROVIDER_DEPENDENCIES.get(slug, slug)
        setup_hint = f"install optional dependency {package!r} before real runs"
    elif credential_status == "unknown" and credential_hint:
        setup_hint = f"could not inspect {credential_hint}; configure it outside the TUI"
    elif credential_hint:
        setup_hint = f"{credential_hint} is configured; credentials stay external"
    else:
        setup_hint = "provider readiness is operator-owned"

    return {
        "authenticated": authenticated,
        "credential_status": credential_status,
        "dependency_status": dependency_status,
        "provider_import_status": provider_import_status,
        "ready": ready,
        "setup_hint": setup_hint,
        "warning": "" if ready else setup_hint,
    }


def _setup_readiness_row(provider: Mapping[str, Any]) -> dict[str, Any]:
    keys = (
        "credential_status",
        "dependency_status",
        "key_env",
        "name",
        "provider_import_status",
        "ready",
        "setup_hint",
        "slug",
    )
    return {key: provider[key] for key in keys if key in provider}


def _credential_status(env_var: str | None) -> str:
    if not env_var:
        return "not_required"
    try:
        from raygent_tui.providers.common import api_key_configured
    except ImportError:
        return "unknown"
    return "present" if api_key_configured(env_var) else "missing"


def _dependency_status(slug: str) -> str:
    package = _OPTIONAL_PROVIDER_DEPENDENCIES.get(slug)
    if not package:
        return "not_required"
    return "available" if importlib.util.find_spec(package) is not None else "missing"


def _provider_import_status(provider_import: str | None) -> str:
    if not provider_import:
        return "operator_owned"
    try:
        module_name, _attr = _split_ref(provider_import)
    except ValueError:
        return "invalid"
    try:
        return "available" if importlib.util.find_spec(module_name) is not None else "missing"
    except (ImportError, ModuleNotFoundError, ValueError):
        return "missing"


def _provider_profiles() -> dict[str, dict[str, object]]:
    try:
        from raygent_tui.profiles import PROVIDER_PROFILES
    except ImportError:
        return _FALLBACK_PROVIDER_PROFILES

    profiles: dict[str, dict[str, object]] = {}
    for slug, profile in PROVIDER_PROFILES.items():
        profiles[slug] = {
            "credential_hint": profile.credential_hint,
            "default_model": profile.default_model,
            "default_provider": profile.default_provider,
            "label": profile.label,
            "models": profile.models,
            "provider_sdk_policy": profile.provider_sdk_policy,
        }
    return profiles


def _parse_model_selection(value: object) -> _ParsedModelSelection:
    raw = _non_empty_str(value)
    if raw is None:
        raise ValueError("model value is required")

    try:
        parts = shlex.split(raw)
    except ValueError as exc:
        raise ValueError(f"model value is not valid shell-style text: {exc}") from exc

    model: str | None = None
    provider: str | None = None
    skip_next = False
    for index, part in enumerate(parts):
        if skip_next:
            skip_next = False
            continue
        if part in {"--global", "--tui-session", "--tui-session-model"}:
            continue
        if part == "--provider":
            if index + 1 >= len(parts):
                raise ValueError("--provider requires a value")
            provider = parts[index + 1]
            skip_next = True
            continue
        if part.startswith("--provider="):
            provider = part.split("=", 1)[1].strip() or None
            continue
        if part.startswith("--"):
            continue
        if model is None:
            model = part

    profiles = _provider_profiles()
    if provider is None and model in profiles:
        default_model = _non_empty_str(profiles[model].get("default_model"))
        if default_model:
            provider = model
            model = default_model

    if not model:
        raise ValueError("model value is required")

    warning = None
    if provider and provider not in profiles:
        warning = (
            f"provider profile {provider!r} is not in the built-in metadata catalog; "
            "stored as session metadata only"
        )

    return _ParsedModelSelection(model=model, provider=provider, warning=warning)


def _looks_like_provider(value: object) -> bool:
    required = ("complete", "stream", "count_tokens")
    return all(callable(getattr(value, name, None)) for name in required)


def _non_empty_str(value: object) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _session_id(session: object) -> str | None:
    value = getattr(session, "session_id", None)
    return value if isinstance(value, str) and value else None


def _session_model(session: object) -> str | None:
    config = getattr(session, "config", None)
    value = getattr(config, "model", None)
    return value if isinstance(value, str) and value else None


def _session_cwd(session: object) -> str | None:
    handles = getattr(session, "handles", None)
    value = getattr(handles, "cwd", None)
    if value is None:
        config = getattr(session, "config", None)
        value = getattr(config, "cwd", None)
    if value is None:
        return None
    return str(value)


def _raygent_version() -> str | None:
    try:
        import raygent_harness
    except ImportError:  # pragma: no cover - environment guard
        return None
    return getattr(raygent_harness, "__version__", None)


__all__ = [
    "GatewaySessionInfo",
    "GatewaySessionBusyError",
    "GatewaySessionManager",
    "GatewaySessionRecord",
    "KernelEventCallback",
    "StaticGatewayProvider",
    "resolve_provider",
]
