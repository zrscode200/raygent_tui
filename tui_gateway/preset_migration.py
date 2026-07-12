"""Read-boundary migration helpers for Raygent preset cutovers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

CURATED_PRESETS = frozenset({"minimal", "chat", "developer", "durable_session", "full_agent"})
CURATED_OVERLAYS = frozenset(
    {"artifacts", "compaction", "events", "session_index", "task_output", "transcripts"}
)
LEGACY_PRESET_MAP = {
    "long_running_task": "durable_session",
    "full_developer": "developer",
}
DEVELOPER_ACKNOWLEDGEMENT_NAMES = (
    "filesystem_mutation",
    "shell",
    "agents",
    "mcp",
    "worktree",
)
ACKNOWLEDGEMENT_NAMES = (
    *DEVELOPER_ACKNOWLEDGEMENT_NAMES,
    "full_agent",
)
LEGACY_ACKNOWLEDGEMENT_FLAGS = {
    "allow_filesystem_mutation": "filesystem_mutation",
    "allow_shell": "shell",
    "allow_agents": "agents",
    "allow_mcp": "mcp",
    "allow_worktree": "worktree",
}
LEGACY_FULL_DEVELOPER_FLAG = "allow_full_developer"
LEGACY_OVERLAY_MAP = {
    "observability": "events",
    "recovery": "session_index",
}


@dataclass(frozen=True)
class PresetMigration:
    preset: str
    legacy_preset: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class OverlayMigration:
    overlays: tuple[str, ...]
    notes: tuple[str, ...] = ()


def full_developer_acknowledgements() -> dict[str, bool]:
    """Return the successor acknowledgement set for legacy full_developer."""

    return {name: True for name in DEVELOPER_ACKNOWLEDGEMENT_NAMES}


def migrate_preset_name(preset: str) -> PresetMigration:
    """Normalize legacy stored preset names without changing persisted data."""

    if preset in LEGACY_PRESET_MAP:
        successor = LEGACY_PRESET_MAP[preset]
        return PresetMigration(
            preset=successor,
            legacy_preset=preset,
            note=f"legacy preset {preset} mapped to {successor}",
        )
    return PresetMigration(preset=preset)


def migrate_overlays(values: Iterable[object]) -> OverlayMigration:
    """Normalize legacy overlay names used by stored TUI rows."""

    overlays: list[str] = []
    notes: list[str] = []
    for raw in values:
        if not isinstance(raw, str):
            continue
        overlay = raw.strip()
        if not overlay:
            continue
        mapped = LEGACY_OVERLAY_MAP.get(overlay, overlay)
        if mapped != overlay:
            notes.append(f"legacy overlay {overlay} mapped to {mapped}")
        if mapped not in overlays:
            overlays.append(mapped)
    return OverlayMigration(overlays=tuple(overlays), notes=tuple(notes))


def coerce_acknowledgements(value: Mapping[str, Any] | None) -> dict[str, bool]:
    """Coerce new and legacy acknowledgement payloads into kernel names."""

    if not value:
        return {}
    raw_acknowledgements = value.get("acknowledgements")
    if isinstance(raw_acknowledgements, Mapping):
        source = raw_acknowledgements
    else:
        source = value

    acknowledgements: dict[str, bool] = {}
    if value.get(LEGACY_FULL_DEVELOPER_FLAG) is True:
        acknowledgements.update(full_developer_acknowledgements())
    for key, raw in source.items():
        if not isinstance(key, str):
            continue
        normalized = LEGACY_ACKNOWLEDGEMENT_FLAGS.get(key, key)
        if normalized in ACKNOWLEDGEMENT_NAMES and isinstance(raw, bool):
            acknowledgements[normalized] = raw
    return acknowledgements


def acknowledgement_payload(acknowledgements: Mapping[str, bool]) -> dict[str, object]:
    """Return the public TUI runtime_profile payload shape."""

    enabled = {
        name: bool(acknowledgements.get(name))
        for name in ACKNOWLEDGEMENT_NAMES
        if acknowledgements.get(name) is True
    }
    return {"acknowledgements": enabled} if enabled else {}


__all__ = [
    "ACKNOWLEDGEMENT_NAMES",
    "CURATED_OVERLAYS",
    "CURATED_PRESETS",
    "DEVELOPER_ACKNOWLEDGEMENT_NAMES",
    "LEGACY_ACKNOWLEDGEMENT_FLAGS",
    "LEGACY_FULL_DEVELOPER_FLAG",
    "LEGACY_OVERLAY_MAP",
    "LEGACY_PRESET_MAP",
    "OverlayMigration",
    "PresetMigration",
    "acknowledgement_payload",
    "coerce_acknowledgements",
    "full_developer_acknowledgements",
    "migrate_overlays",
    "migrate_preset_name",
]
