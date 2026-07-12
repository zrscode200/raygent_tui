"""State path helpers shared by the TUI gateway."""

from __future__ import annotations

import importlib
from pathlib import Path


class StatePathServiceUnavailable(RuntimeError):
    """Raised when Raygent cannot provide its external state-path contract."""


def workspace_state_root(workspace_root: str | Path) -> Path:
    return _external_state_path("workspace_state_root", workspace_root)


def transcript_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("transcript_state_dir", workspace_root)


def runtime_event_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("runtime_event_state_dir", workspace_root)


def runtime_task_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("runtime_task_state_dir", workspace_root)


def snapshot_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("snapshot_state_dir", workspace_root)


def tui_export_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("tui_export_dir", workspace_root)


def tui_state_dir(workspace_root: str | Path) -> Path:
    return _external_state_path("tui_state_dir", workspace_root)


def session_catalog_path(workspace_root: str | Path) -> Path:
    return _external_state_path("tui_session_catalog_path", workspace_root)


def _external_state_path(resolver_name: str, workspace_root: str | Path) -> Path:
    workspace = _workspace_root(workspace_root)
    try:
        module = importlib.import_module("raygent_harness.services.state_paths")
        resolver = getattr(module, resolver_name)
        resolved = resolver(workspace)
    except Exception as exc:
        raise StatePathServiceUnavailable(
            "Raygent external state-path service is unavailable"
        ) from exc
    path = Path(resolved).expanduser().resolve()
    try:
        path.relative_to(workspace)
    except ValueError:
        return path
    raise StatePathServiceUnavailable(
        "Raygent external state-path service returned a workspace-local path"
    )


def permission_record_dir(workspace_root: str | Path) -> Path:
    return workspace_state_root(workspace_root) / "permission-records"


def _workspace_root(workspace_root: str | Path) -> Path:
    return Path(workspace_root).expanduser().resolve()


__all__ = [
    "permission_record_dir",
    "runtime_event_dir",
    "runtime_task_dir",
    "session_catalog_path",
    "snapshot_dir",
    "StatePathServiceUnavailable",
    "transcript_dir",
    "tui_export_dir",
    "tui_state_dir",
    "workspace_state_root",
]
