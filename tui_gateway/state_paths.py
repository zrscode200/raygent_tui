"""State path helpers shared by the TUI gateway."""

from __future__ import annotations

from pathlib import Path


def workspace_state_root(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import workspace_state_root as resolve
    except Exception:
        return legacy_workspace_state_root(root)
    return resolve(root)


def legacy_workspace_state_root(workspace_root: str | Path) -> Path:
    return (_workspace_root(workspace_root) / ".raygent").resolve()


def transcript_dir(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import transcript_state_dir
    except Exception:
        return legacy_transcript_dir(root)
    return transcript_state_dir(root)


def legacy_transcript_dir(workspace_root: str | Path) -> Path:
    return legacy_workspace_state_root(workspace_root) / "transcripts"


def runtime_event_dir(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import runtime_event_state_dir
    except Exception:
        return legacy_runtime_event_dir(root)
    return runtime_event_state_dir(root)


def legacy_runtime_event_dir(workspace_root: str | Path) -> Path:
    return legacy_workspace_state_root(workspace_root) / "runtime-events"


def runtime_task_dir(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import runtime_task_state_dir
    except Exception:
        return legacy_runtime_task_dir(root)
    return runtime_task_state_dir(root)


def legacy_runtime_task_dir(workspace_root: str | Path) -> Path:
    return legacy_workspace_state_root(workspace_root) / "runtime-tasks"


def snapshot_dir(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import snapshot_state_dir
    except Exception:
        return legacy_workspace_state_root(root) / "snapshots"
    return snapshot_state_dir(root)


def tui_export_dir(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import tui_export_dir as resolve
    except Exception:
        return legacy_workspace_state_root(root) / "tui" / "exports"
    return resolve(root)


def session_catalog_path(workspace_root: str | Path) -> Path:
    root = _workspace_root(workspace_root)
    try:
        from raygent_harness.services.state_paths import tui_session_catalog_path
    except Exception:
        return legacy_session_catalog_path(root)
    return tui_session_catalog_path(root)


def legacy_session_catalog_path(workspace_root: str | Path) -> Path:
    return legacy_workspace_state_root(workspace_root) / "tui" / "session-catalog.json"


def permission_record_dir(workspace_root: str | Path) -> Path:
    return workspace_state_root(workspace_root) / "permission-records"


def _workspace_root(workspace_root: str | Path) -> Path:
    return Path(workspace_root).expanduser().resolve()


__all__ = [
    "legacy_runtime_event_dir",
    "legacy_runtime_task_dir",
    "legacy_session_catalog_path",
    "legacy_transcript_dir",
    "legacy_workspace_state_root",
    "permission_record_dir",
    "runtime_event_dir",
    "runtime_task_dir",
    "session_catalog_path",
    "snapshot_dir",
    "transcript_dir",
    "tui_export_dir",
    "workspace_state_root",
]
