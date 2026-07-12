"""Recovery planning for workspace catalog sessions.

This module is the RTUIH-015A planning/probe layer. It turns a TUI-owned
catalog row into bounded recovery facts, but it does not construct a recovered
Raygent runtime or mutate gateway session state.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tui_gateway.preset_migration import (
    ACKNOWLEDGEMENT_NAMES,
    CURATED_OVERLAYS,
    CURATED_PRESETS,
    DEVELOPER_ACKNOWLEDGEMENT_NAMES,
    acknowledgement_payload,
    coerce_acknowledgements,
)
from tui_gateway.session_catalog import (
    CREATION_SNAPSHOT_VERSION,
    PRESET_SNAPSHOT_VERSION,
    SessionCatalogRecord,
)
from tui_gateway.state_paths import (
    transcript_dir,
)

_REPLAYABLE_PROVIDER_PROFILES = frozenset({"", "anthropic", "deepseek", "fake", "openai"})
_PRESET_OPTION_FLAGS = (
    "disable_prompt_fragment",
    "enable_compaction",
    "enable_runtime_events",
    "enable_session_index",
    "enable_runtime_tasks",
)
_PRESET_SNAPSHOT_FLAGS = (
    *_PRESET_OPTION_FLAGS,
    "prompt_fragment_present",
)
_PRESET_SNAPSHOT_KEYS = frozenset(
    (*_PRESET_SNAPSHOT_FLAGS, "acknowledgements", "memory_dir")
)
_FULL_AGENT_ACKNOWLEDGEMENT_NAMES = (
    "full_agent",
    *DEVELOPER_ACKNOWLEDGEMENT_NAMES,
)
_RUNTIME_KEYS = frozenset(
    {
        "context",
        "enable_bash",
        "enable_goal_runtime",
        "goal_runtime_install_on_create",
        "permission_mode",
        "tools",
    }
)
_MANUAL_TOOL_PROFILES = frozenset({"file", "none", "project"})
_MANUAL_CONTEXT_PROFILES = frozenset({"environment", "none", "project"})
_MANUAL_PERMISSION_MODES = frozenset({"acceptEdits", "default", "dontAsk", "plan"})
_LOCAL_PATH_RE = re.compile(r"(?:~|/Users/|/private/|/tmp/|/var/|[A-Za-z]:\\)[^\s;:,]+")
_SECRET_MARKERS = frozenset(
    {"api_key", "apikey", "credential", "password", "secret", "token"}
)


@dataclass(frozen=True)
class SessionRecoveryPlan:
    """Bounded recovery plan for one catalog row."""

    session_id: str
    status: str
    recoverable: bool
    create_params: Mapping[str, Any]
    transcript: Mapping[str, Any]
    warnings: tuple[str, ...] = ()

    def payload(self) -> dict[str, Any]:
        """Return a UI/RPC-safe JSON-compatible representation."""

        return {
            "create_params": _json_mapping(self.create_params),
            "recoverable": self.recoverable,
            "session_id": self.session_id,
            "status": self.status,
            "transcript": _json_mapping(self.transcript),
            "warnings": list(self.warnings),
        }


async def plan_session_recovery(
    record: SessionCatalogRecord,
    *,
    workspace_root: str | Path,
) -> SessionRecoveryPlan:
    """Build a bounded recovery plan for a catalog row.

    The plan probes transcript availability through Raygent's public transcript
    store API. It does not call runtime recovery, construct a session, call a
    provider, or update the catalog.
    """

    warnings: list[str] = []
    create_params = _create_params_from_catalog(record, warnings)
    transcript = await _probe_transcript(
        record.session_id,
        workspace_root,
        warnings,
    )
    status = _plan_status(transcript, warnings)
    recoverable = status in {"recoverable", "recoverable_with_warnings"}
    return SessionRecoveryPlan(
        session_id=record.session_id,
        status=status,
        recoverable=recoverable,
        create_params=create_params,
        transcript=transcript,
        warnings=tuple(warnings),
    )


def catalog_recovery_metadata_supported(record: SessionCatalogRecord) -> bool:
    """Return whether catalog metadata can reconstruct current create params."""

    warnings: list[str] = []
    _create_params_from_catalog(record, warnings)
    return not _blocking_recovery_warnings(warnings)


def _create_params_from_catalog(
    record: SessionCatalogRecord,
    warnings: list[str],
) -> dict[str, Any]:
    params: dict[str, Any] = {"session_id": record.session_id}
    if record.creation_snapshot_version != CREATION_SNAPSHOT_VERSION:
        warnings.append(
            "catalog creation snapshot version is unsupported; start a new session"
        )
    if record.model:
        params["model"] = record.model
    else:
        warnings.append("catalog row has no model; recovery cannot select a provider model")

    provider_profile = record.provider_profile or ""
    if provider_profile:
        params["provider_profile"] = provider_profile
    if provider_profile not in _REPLAYABLE_PROVIDER_PROFILES and provider_profile != "custom":
        warnings.append(
            "provider profile is not replayable without an explicit provider selection"
        )
    if provider_profile == "custom" and record.model != "raygent-gateway-fake":
        warnings.append(
            "custom provider profile cannot be recovered from catalog metadata alone"
        )

    runtime_profile = dict(record.runtime_profile)
    blocked_reason = _str_or_none(runtime_profile.get("recovery_blocked_reason"))
    if blocked_reason:
        warnings.append(f"catalog recovery is blocked: {blocked_reason}")
    preset = _str_or_none(runtime_profile.get("preset"))
    if preset:
        if preset not in CURATED_PRESETS:
            warnings.append(
                f"stored preset {preset} cannot be recovered by this TUI/kernel contract"
            )
            return _json_mapping(params)
        if runtime_profile.get("preset_snapshot_version") != PRESET_SNAPSHOT_VERSION:
            warnings.append(
                "catalog preset snapshot version is unsupported; start a new session"
            )
            return _json_mapping(params)
        params["preset"] = preset
        if preset == "minimal":
            warnings.append(
                "the minimal preset does not install the durable transcript contract "
                "required for recovery; start a new session with a transcript-backed preset"
            )
            return _json_mapping(params)
        overlays = _preset_overlay_snapshot(runtime_profile.get("preset_overlays"))
        if overlays is None:
            warnings.append("catalog preset overlay snapshot is incomplete; start a new session")
            return _json_mapping(params)
        if overlays:
            params["overlays"] = list(overlays)
        preset_options = _mapping_or_none(runtime_profile.get("preset_options"))
        if (
            preset_options is None
            or set(preset_options) - _PRESET_SNAPSHOT_KEYS
            or any(
                not isinstance(preset_options.get(flag), bool)
                for flag in _PRESET_SNAPSHOT_FLAGS
            )
            or not _complete_acknowledgement_snapshot(
                preset_options.get("acknowledgements")
            )
        ):
            warnings.append("catalog preset snapshot is incomplete; start a new session")
            return _json_mapping(params)
        acknowledgements = coerce_acknowledgements(preset_options)
        if not _valid_acknowledgement_snapshot(preset, acknowledgements):
            warnings.append(
                "catalog preset acknowledgement snapshot is incomplete; "
                "start a new session"
            )
            return _json_mapping(params)
        reconstructed_options = acknowledgement_payload(acknowledgements)
        reconstructed_options.update(
            {flag: bool(preset_options[flag]) for flag in _PRESET_OPTION_FLAGS}
        )
        raw_memory_dir = preset_options.get("memory_dir")
        if raw_memory_dir is not None and preset != "full_agent":
            warnings.append(
                "catalog memory directory is only replayable for full_agent; "
                "start a new session"
            )
            return _json_mapping(params)
        memory_dir = _safe_relative_memory_dir(raw_memory_dir)
        if raw_memory_dir is not None and memory_dir is None:
            warnings.append("catalog memory directory is not safely replayable")
        elif memory_dir is not None:
            reconstructed_options["memory_dir"] = memory_dir
        if preset_options.get("prompt_fragment_present") is True and not reconstructed_options[
            "disable_prompt_fragment"
        ]:
            warnings.append("catalog prompt fragment is not safely replayable")
        params["preset_options"] = reconstructed_options
        if preset == "developer" and (
            acknowledgements.get("filesystem_mutation") is True
            or acknowledgements.get("shell") is True
        ):
            warnings.append(
                "developer recovery requires the permission bridge and explicit safety acknowledgement"
            )
    else:
        if not _complete_manual_runtime_profile(runtime_profile):
            warnings.append("catalog manual runtime snapshot is incomplete; start a new session")
        else:
            warnings.append(
                "manual runtime sessions do not install the durable transcript contract "
                "required for recovery; start a new session with a Raygent preset"
            )

    return _json_mapping(params)


async def _probe_transcript(
    session_id: str,
    workspace_root: str | Path,
    warnings: list[str],
) -> dict[str, Any]:
    root = Path(workspace_root).expanduser().resolve()
    try:
        from raygent_harness.services.transcript import (
            JsonlTranscriptStore,
            TranscriptScope,
        )
    except Exception as exc:
        warnings.append(_safe_warning(f"raygent transcript API unavailable: {exc}"))
        return {
            "available": False,
            "entry_count": 0,
            "message_count": 0,
            "path_present": False,
            "probe_status": "unavailable",
            "store_kind": "jsonl",
            "workspace_default_store": True,
        }

    scope = TranscriptScope(session_id=session_id)
    store = JsonlTranscriptStore(transcript_dir(root))
    path = Path(store.path_for(scope))
    try:
        result = await store.read_result(scope)
    except Exception as exc:
        warnings.append(_safe_warning(f"transcript probe failed: {exc}"))
        return {
            "available": False,
            "entry_count": 0,
            "message_count": 0,
            "path_present": path.exists(),
            "probe_status": "unreadable",
            "store_kind": "jsonl",
            "workspace_default_store": True,
        }

    entries = tuple(result.entries)
    transcript_warnings = tuple(getattr(result, "warnings", ()) or ())
    warnings.extend(_safe_warning(str(warning)) for warning in transcript_warnings[:5])
    return _transcript_probe_payload(
        entries,
        transcript_warnings=transcript_warnings,
        path_present=path.exists(),
    )


def _transcript_probe_payload(
    entries: tuple[object, ...],
    *,
    transcript_warnings: tuple[object, ...],
    path_present: bool,
) -> dict[str, Any]:
    try:
        message_entries = [
            entry for entry in entries if getattr(entry, "type", None) == "message"
        ]
        compact_boundaries = [
            entry
            for entry in entries
            if getattr(entry, "type", None) == "compact_boundary"
        ]
    except Exception:
        message_entries = []
        compact_boundaries = []
    last_message_entry_present = bool(message_entries)
    runtime_session_id_present = any(
        bool(getattr(entry, "runtime_session_id", None)) for entry in message_entries
    )
    if entries:
        probe_status = "available"
    elif transcript_warnings:
        probe_status = "unreadable"
    else:
        probe_status = "missing"
    return {
        "available": bool(entries),
        "compact_boundary_count": len(compact_boundaries),
        "entry_count": len(entries),
        "last_message_entry_present": last_message_entry_present,
        "message_count": len(message_entries),
        "path_present": path_present,
        "probe_status": probe_status,
        "runtime_session_id_present": runtime_session_id_present,
        "store_kind": "jsonl",
        "warning_count": len(transcript_warnings),
        "workspace_default_store": True,
    }


def _plan_status(transcript: Mapping[str, Any], warnings: list[str]) -> str:
    if not transcript.get("available"):
        if transcript.get("probe_status") in {"unavailable", "unreadable"}:
            return "unreadable_transcript"
        return "missing_transcript"
    if _blocking_recovery_warnings(warnings):
        return "unsupported_catalog"
    if warnings:
        return "recoverable_with_warnings"
    return "recoverable"


def _blocking_recovery_warnings(warnings: list[str]) -> list[str]:
    return [
        warning
        for warning in warnings
        if "cannot be recovered" in warning
        or "not replayable" in warning
        or "safely replayable" in warning
        or "has no model" in warning
        or "snapshot" in warning
        or "recovery is blocked" in warning
        or "start a new session" in warning
    ]


def _str_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _preset_overlay_snapshot(value: object) -> tuple[str, ...] | None:
    if value is None:
        return ()
    if not isinstance(value, list):
        return None
    overlays: list[str] = []
    for item in value:
        if (
            not isinstance(item, str)
            or item != item.strip()
            or item not in CURATED_OVERLAYS
            or item in overlays
        ):
            return None
        overlays.append(item)
    return tuple(overlays)


def _mapping_or_none(value: object) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    return None


def _complete_manual_runtime_profile(value: Mapping[str, Any]) -> bool:
    if set(value) != _RUNTIME_KEYS:
        return False
    tools = value.get("tools")
    context = value.get("context")
    permission_mode = value.get("permission_mode")
    enable_bash = value.get("enable_bash")
    enable_goal_runtime = value.get("enable_goal_runtime")
    install_goal_runtime = value.get("goal_runtime_install_on_create")
    if not (
        isinstance(tools, str)
        and tools in _MANUAL_TOOL_PROFILES
        and isinstance(context, str)
        and context in _MANUAL_CONTEXT_PROFILES
        and isinstance(permission_mode, str)
        and permission_mode in _MANUAL_PERMISSION_MODES
        and isinstance(enable_bash, bool)
        and isinstance(enable_goal_runtime, bool)
        and isinstance(install_goal_runtime, bool)
    ):
        return False
    return (
        (not enable_bash or tools == "project")
        and (not install_goal_runtime or enable_goal_runtime)
    )


def _complete_acknowledgement_snapshot(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, Mapping):
        return False
    return all(
        isinstance(key, str)
        and key in ACKNOWLEDGEMENT_NAMES
        and isinstance(enabled, bool)
        for key, enabled in value.items()
    )


def _valid_acknowledgement_snapshot(
    preset: str,
    acknowledgements: Mapping[str, bool],
) -> bool:
    if acknowledgements and preset not in {"developer", "full_agent"}:
        return False
    if (
        preset == "developer"
        and acknowledgements.get("shell") is True
        and acknowledgements.get("filesystem_mutation") is not True
    ):
        return False
    if preset == "full_agent":
        return all(
            acknowledgements.get(name) is True
            for name in _FULL_AGENT_ACKNOWLEDGEMENT_NAMES
        )
    return True


def _safe_relative_memory_dir(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value.strip())
    if path.is_absolute() or ".." in path.parts:
        return None
    normalized = path.as_posix()
    if normalized in {"", "."}:
        return None
    return normalized


def _json_mapping(value: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            continue
        result[key.strip()] = _json_value(item)
    return result


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return _json_mapping(value)
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return str(value)


def _safe_warning(value: str) -> str:
    text = " ".join(str(value).split())
    if _LOCAL_PATH_RE.search(text):
        text = _LOCAL_PATH_RE.sub("[path]", text)
    lowered = text.casefold()
    if any(marker in lowered for marker in _SECRET_MARKERS):
        return "recovery warning redacted"
    return text[:300]


__all__ = [
    "SessionRecoveryPlan",
    "catalog_recovery_metadata_supported",
    "plan_session_recovery",
]
