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
    CURATED_PRESETS,
    acknowledgement_payload,
    coerce_acknowledgements,
    full_developer_acknowledgements,
    migrate_overlays,
    migrate_preset_name,
)
from tui_gateway.session_catalog import SessionCatalogRecord
from tui_gateway.state_paths import (
    legacy_runtime_event_dir,
    legacy_runtime_task_dir,
    legacy_transcript_dir,
    runtime_event_dir,
    runtime_task_dir,
    transcript_dir,
)

_TRANSCRIPT_RELATIVE_DIR = Path(".raygent") / "transcripts"
_REPLAYABLE_PROVIDER_PROFILES = frozenset({"", "anthropic", "deepseek", "fake", "openai"})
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
    transcript_path: Path | None = None
    transcript_base_dir: Path | None = None
    runtime_event_base_dir: Path | None = None
    runtime_task_base_dir: Path | None = None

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
    transcript, transcript_path, transcript_base_dir = await _probe_transcript(
        record.session_id,
        workspace_root,
        warnings,
    )
    status = _plan_status(transcript, warnings)
    recoverable = status in {"recoverable", "recoverable_with_warnings"}
    runtime_event_base_dir, runtime_task_base_dir = _matching_runtime_state_dirs(
        workspace_root,
        transcript_base_dir,
    )
    return SessionRecoveryPlan(
        session_id=record.session_id,
        status=status,
        recoverable=recoverable,
        create_params=create_params,
        transcript=transcript,
        warnings=tuple(warnings),
        transcript_path=transcript_path,
        transcript_base_dir=transcript_base_dir,
        runtime_event_base_dir=runtime_event_base_dir,
        runtime_task_base_dir=runtime_task_base_dir,
    )


def _create_params_from_catalog(
    record: SessionCatalogRecord,
    warnings: list[str],
) -> dict[str, Any]:
    params: dict[str, Any] = {"session_id": record.session_id}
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
    preset = _str_or_none(runtime_profile.get("preset"))
    if preset:
        migration = migrate_preset_name(preset)
        if migration.preset not in CURATED_PRESETS:
            warnings.append(
                f"stored preset {preset} cannot be recovered by this TUI/kernel contract"
            )
            return _json_mapping(params)
        if migration.note:
            warnings.append(migration.note)
        params["preset"] = migration.preset
        overlays = _string_list(runtime_profile.get("preset_overlays"))
        overlay_migration = migrate_overlays(overlays)
        warnings.extend(overlay_migration.notes)
        if overlays:
            params["overlays"] = list(overlay_migration.overlays)
        preset_options = _mapping_or_none(runtime_profile.get("preset_options"))
        acknowledgements = coerce_acknowledgements(preset_options)
        if preset == "full_developer":
            merged = full_developer_acknowledgements()
            merged.update(acknowledgements)
            acknowledgements = merged
        if acknowledgements:
            params["preset_options"] = acknowledgement_payload(acknowledgements)
        if migration.preset == "developer" and (
            acknowledgements.get("filesystem_mutation") is True
            or acknowledgements.get("shell") is True
        ):
            warnings.append(
                "developer recovery requires the permission bridge and explicit safety acknowledgement"
            )
    else:
        manual_profile = {
            key: runtime_profile[key]
            for key in sorted(_RUNTIME_KEYS)
            if key in runtime_profile
        }
        if manual_profile:
            params["runtime_profile"] = manual_profile

    return _json_mapping(params)


async def _probe_transcript(
    session_id: str,
    workspace_root: str | Path,
    warnings: list[str],
) -> tuple[dict[str, Any], Path | None, Path | None]:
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
        }, None, None

    scope = TranscriptScope(session_id=session_id)
    dirs = [transcript_dir(root), legacy_transcript_dir(root)]
    unique_dirs = list(dict.fromkeys(dirs))
    path_present = False
    last_missing_path: Path | None = None
    collected_warnings: list[str] = []
    for directory in unique_dirs:
        store = JsonlTranscriptStore(directory)
        path = Path(store.path_for(scope))
        last_missing_path = path
        path_present = path_present or path.exists()
        try:
            result = await store.read_result(scope)
        except Exception as exc:
            collected_warnings.append(_safe_warning(f"transcript probe failed: {exc}"))
            continue

        entries = tuple(result.entries)
        transcript_warnings = tuple(getattr(result, "warnings", ()) or ())
        collected_warnings.extend(
            _safe_warning(str(warning)) for warning in transcript_warnings[:5]
        )
        if entries or transcript_warnings:
            warnings.extend(collected_warnings)
            return (
                _transcript_probe_payload(
                    entries,
                    transcript_warnings=transcript_warnings,
                    path_present=path.exists(),
                ),
                path if entries else None,
                directory if entries else None,
            )
    warnings.extend(collected_warnings[:5])
    path = last_missing_path or root / _TRANSCRIPT_RELATIVE_DIR / f"{session_id}.jsonl"
    return {
        "available": False,
        "entry_count": 0,
        "message_count": 0,
        "path_present": path_present or path.exists(),
        "probe_status": "missing" if not collected_warnings else "unreadable",
        "store_kind": "jsonl",
        "workspace_default_store": True,
    }, None, None


def _matching_runtime_state_dirs(
    workspace_root: str | Path,
    transcript_base_dir: Path | None,
) -> tuple[Path | None, Path | None]:
    if transcript_base_dir is None:
        return None, None
    root = Path(workspace_root).expanduser().resolve()
    if transcript_base_dir == legacy_transcript_dir(root):
        return legacy_runtime_event_dir(root), legacy_runtime_task_dir(root)
    return runtime_event_dir(root), runtime_task_dir(root)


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
    blocking = [
        warning
        for warning in warnings
        if "cannot be recovered" in warning
        or "not replayable" in warning
        or "has no model" in warning
    ]
    if blocking:
        return "unsupported_catalog"
    if warnings:
        return "recoverable_with_warnings"
    return "recoverable"


def _str_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_list(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip() and item.strip() not in result:
            result.append(item.strip())
    return result


def _mapping_or_none(value: object) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    return None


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
    "plan_session_recovery",
]
