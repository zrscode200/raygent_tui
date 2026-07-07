"""Workspace profile resolution for the Raygent TUI product layer.

This module reads TUI-owned workspace metadata only. It must not create
Raygent sessions, load provider clients, read credentials, or invoke tools.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tui_gateway.preset_migration import (
    CURATED_PRESETS,
    acknowledgement_payload,
    full_developer_acknowledgements,
    migrate_overlays,
    migrate_preset_name,
)

PROFILE_RELATIVE_PATH = Path(".raygent") / "project.toml"

_TOP_LEVEL_SECTIONS = frozenset({"agents", "runtime", "session", "skills", "workspace"})
_WORKSPACE_KEYS = frozenset({"name"})
_SESSION_KEYS = frozenset({"model", "overlays", "preset", "provider_profile"})
_CAPABILITY_KEYS = frozenset({"directories", "enabled"})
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
_PROVIDER_PROFILES = frozenset({"anthropic", "custom", "deepseek", "openai"})
_PROFILE_PRESETS = CURATED_PRESETS - {"full_agent"}
_OVERLAYS = frozenset(
    {"artifacts", "compaction", "events", "session_index", "task_output", "transcripts"}
)
_TOOLS = frozenset({"file", "none", "project"})
_CONTEXTS = frozenset({"environment", "none", "project"})
_PERMISSION_MODES = frozenset({"acceptEdits", "default", "dontAsk", "plan"})
_INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", "AGENTS.local.md", "CLAUDE.local.md")
_INSTRUCTION_DIRS = (Path(".claude") / "rules",)
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|credential|password|secret|token)", re.I)
_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*=|token\s*=|password\s*=|secret\s*=)",
    re.I,
)


@dataclass(frozen=True)
class WorkspaceProfile:
    """Resolved workspace profile facts safe to expose to the Ink gateway/UI."""

    workspace_cwd: str
    workspace_root: str
    config_present: bool
    config_relpath: str | None = None
    name: str | None = None
    session_defaults: Mapping[str, object] = field(default_factory=dict)
    capability_defaults: Mapping[str, object] = field(default_factory=dict)
    instruction_files: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "config_present": self.config_present,
            "instruction_files": list(self.instruction_files),
            "valid": self.valid,
            "warnings": list(self.warnings),
        }
        if self.config_relpath:
            payload["config_relpath"] = self.config_relpath
        if self.name:
            payload["name"] = self.name
        if self.session_defaults:
            payload["session_defaults"] = dict(self.session_defaults)
        if self.capability_defaults:
            payload["capability_defaults"] = dict(self.capability_defaults)
        if self.errors:
            payload["errors"] = list(self.errors)
        return payload


def resolve_workspace_profile(cwd: str | Path) -> WorkspaceProfile:
    """Resolve safe TUI-owned workspace profile facts for ``cwd``."""

    workspace_cwd = Path(cwd).expanduser().resolve()
    root = _workspace_root(workspace_cwd)
    config_path = root / PROFILE_RELATIVE_PATH
    instruction_files = _instruction_files(root)
    errors: list[str] = []
    warnings: list[str] = []
    name: str | None = None
    session_defaults: dict[str, object] = {}
    capability_defaults: dict[str, object] = {}

    if not workspace_cwd.exists() or not workspace_cwd.is_dir():
        errors.append(f"workspace cwd is not a directory: {workspace_cwd}")

    if config_path.is_file():
        try:
            raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"could not read workspace profile: {_bounded(str(exc))}")
        else:
            parsed = _parse_profile(raw)
            name = parsed.name
            session_defaults = parsed.session_defaults
            capability_defaults = parsed.capability_defaults
            errors.extend(parsed.errors)
            warnings.extend(parsed.warnings)

    return WorkspaceProfile(
        workspace_cwd=str(workspace_cwd),
        workspace_root=str(root),
        config_present=config_path.is_file(),
        config_relpath=str(PROFILE_RELATIVE_PATH) if config_path.is_file() else None,
        name=name,
        session_defaults=session_defaults,
        capability_defaults=capability_defaults,
        instruction_files=instruction_files,
        warnings=tuple(warnings),
        errors=tuple(errors),
    )


@dataclass(frozen=True)
class _ParsedProfile:
    name: str | None
    session_defaults: dict[str, object]
    capability_defaults: dict[str, object]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]


def _parse_profile(raw: Mapping[str, object]) -> _ParsedProfile:
    errors: list[str] = []
    warnings: list[str] = []
    session_defaults: dict[str, object] = {}

    if not isinstance(raw, Mapping):
        return _ParsedProfile(
            name=None,
            session_defaults={},
            capability_defaults={},
            warnings=(),
            errors=("workspace profile must be a TOML table",),
        )

    errors.extend(_unsupported_keys("profile", raw, _TOP_LEVEL_SECTIONS))
    errors.extend(_secret_findings(raw))

    workspace = _table(raw.get("workspace"), "workspace", errors)
    session = _table(raw.get("session"), "session", errors)
    runtime = _table(raw.get("runtime"), "runtime", errors)
    skills = _table(raw.get("skills"), "skills", errors)
    agents = _table(raw.get("agents"), "agents", errors)

    name = _optional_str(workspace.get("name"), "workspace.name", errors)

    errors.extend(_unsupported_keys("workspace", workspace, _WORKSPACE_KEYS))
    errors.extend(_unsupported_keys("session", session, _SESSION_KEYS))
    errors.extend(_unsupported_keys("runtime", runtime, _RUNTIME_KEYS))
    errors.extend(_unsupported_keys("skills", skills, _CAPABILITY_KEYS))
    errors.extend(_unsupported_keys("agents", agents, _CAPABILITY_KEYS))

    provider_profile = _choice(
        session.get("provider_profile"),
        "session.provider_profile",
        _PROVIDER_PROFILES,
        errors,
    )
    model = _optional_str(session.get("model"), "session.model", errors)
    preset, preset_legacy = _preset_choice(
        session.get("preset"),
        "session.preset",
        _PROFILE_PRESETS,
        errors,
        warnings,
    )
    overlays = _string_list(
        session.get("overlays"),
        "session.overlays",
        _OVERLAYS,
        errors,
        warnings,
    )
    runtime_profile = _runtime_profile(runtime, errors, warnings)

    if provider_profile is not None:
        session_defaults["provider_profile"] = provider_profile
    if model is not None:
        session_defaults["model"] = model
    if preset is not None:
        session_defaults["preset"] = preset
        if preset_legacy == "full_developer":
            session_defaults["preset_options"] = acknowledgement_payload(
                full_developer_acknowledgements()
            )
    if overlays:
        session_defaults["overlays"] = list(overlays)
        if preset is None:
            errors.append("session.overlays requires session.preset")
    if preset is not None and runtime_profile:
        errors.append(
            "workspace profile cannot combine session.preset with manual runtime defaults"
        )
    elif runtime_profile:
        session_defaults["runtime_profile"] = runtime_profile

    capability_defaults: dict[str, object] = {}
    skills_profile = _capability_profile("skills", skills, errors, warnings)
    agents_profile = _capability_profile("agents", agents, errors, warnings)
    if skills_profile:
        capability_defaults["skills"] = skills_profile
    if agents_profile:
        capability_defaults["agents"] = agents_profile

    return _ParsedProfile(
        name=name,
        session_defaults=session_defaults,
        capability_defaults=capability_defaults,
        warnings=tuple(warnings),
        errors=tuple(errors),
    )


def _workspace_root(cwd: Path) -> Path:
    for candidate in (cwd, *cwd.parents):
        if (candidate / PROFILE_RELATIVE_PATH).is_file():
            return candidate
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists():
            return candidate
    return cwd


def _instruction_files(root: Path) -> tuple[str, ...]:
    found: list[str] = []
    for name in _INSTRUCTION_FILES:
        if (root / name).is_file():
            found.append(name)
    for relpath in _INSTRUCTION_DIRS:
        if (root / relpath).is_dir():
            found.append(str(relpath))
    return tuple(found)


def _table(value: object, field: str, errors: list[str]) -> Mapping[str, object]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return value
    errors.append(f"{field} must be a TOML table")
    return {}


def _unsupported_keys(
    scope: str,
    data: Mapping[str, object],
    allowed: frozenset[str],
) -> tuple[str, ...]:
    return tuple(
        f"{scope} contains unsupported key: {key}"
        for key in sorted(str(key) for key in data if key not in allowed)
    )


def _optional_str(value: object, field: str, errors: list[str]) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        errors.append(f"{field} must be a string")
        return None
    normalized = value.strip()
    if not normalized:
        errors.append(f"{field} must not be empty")
        return None
    if _SECRET_VALUE_RE.search(normalized):
        errors.append(f"{field} looks like a secret value")
        return None
    return normalized


def _choice(
    value: object,
    field: str,
    allowed: frozenset[str],
    errors: list[str],
) -> str | None:
    normalized = _optional_str(value, field, errors)
    if normalized is None:
        return None
    if normalized not in allowed:
        choices = ", ".join(sorted(allowed))
        errors.append(f"{field} must be one of: {choices}")
        return None
    return normalized


def _preset_choice(
    value: object,
    field: str,
    allowed: frozenset[str],
    errors: list[str],
    warnings: list[str],
) -> tuple[str | None, str | None]:
    normalized = _optional_str(value, field, errors)
    if normalized is None:
        return None, None
    migration = migrate_preset_name(normalized)
    if migration.note:
        warnings.append(migration.note)
    if migration.preset not in allowed:
        choices = ", ".join(sorted(allowed))
        errors.append(f"{field} must be one of: {choices}")
        return None, None
    return migration.preset, migration.legacy_preset


def _string_list(
    value: object,
    field: str,
    allowed: frozenset[str],
    errors: list[str],
    warnings: list[str],
) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        errors.append(f"{field} must be an array of strings")
        return ()
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            errors.append(f"{field}[{index}] must be a string")
            continue
        migrated = migrate_overlays((item,))
        warnings.extend(migrated.notes)
        normalized = _choice(migrated.overlays[0] if migrated.overlays else item, f"{field}[{index}]", allowed, errors)
        if normalized is not None:
            items.append(normalized)
    return tuple(items)


def _runtime_profile(
    runtime: Mapping[str, object],
    errors: list[str],
    warnings: list[str],
) -> dict[str, object]:
    profile: dict[str, object] = {}
    tools = _choice(runtime.get("tools"), "runtime.tools", _TOOLS, errors)
    context = _choice(runtime.get("context"), "runtime.context", _CONTEXTS, errors)
    permission_mode = _choice(
        runtime.get("permission_mode"),
        "runtime.permission_mode",
        _PERMISSION_MODES,
        errors,
    )
    enable_bash = _optional_bool(runtime.get("enable_bash"), "runtime.enable_bash", errors)
    enable_goal_runtime = _optional_bool(
        runtime.get("enable_goal_runtime"),
        "runtime.enable_goal_runtime",
        errors,
    )
    install_goal_runtime = _optional_bool(
        runtime.get("goal_runtime_install_on_create"),
        "runtime.goal_runtime_install_on_create",
        errors,
    )

    if tools is not None:
        profile["tools"] = tools
        if tools != "none":
            warnings.append("workspace profile enables Raygent tools for new sessions")
    if context is not None:
        profile["context"] = context
    if permission_mode is not None:
        profile["permission_mode"] = permission_mode
    if enable_bash is not None:
        profile["enable_bash"] = enable_bash
        if enable_bash:
            warnings.append("workspace profile requests Bash enablement for new sessions")
    if enable_goal_runtime is not None:
        profile["enable_goal_runtime"] = enable_goal_runtime
    if install_goal_runtime is not None:
        profile["goal_runtime_install_on_create"] = install_goal_runtime

    if enable_bash and tools != "project":
        errors.append("runtime.enable_bash requires runtime.tools = 'project'")
    if install_goal_runtime and not enable_goal_runtime:
        errors.append(
            "runtime.goal_runtime_install_on_create requires runtime.enable_goal_runtime = true"
        )

    return profile


def _optional_bool(value: object, field: str, errors: list[str]) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    errors.append(f"{field} must be a boolean")
    return None


def _capability_profile(
    section_name: str,
    section: Mapping[str, object],
    errors: list[str],
    warnings: list[str],
) -> dict[str, object]:
    if not section:
        return {}

    enabled = _optional_bool(section.get("enabled"), f"{section_name}.enabled", errors)
    directories = _relative_path_list(
        section.get("directories"),
        f"{section_name}.directories",
        errors,
    )
    profile: dict[str, object] = {}
    if enabled is not None:
        profile["enabled"] = enabled
    elif directories:
        profile["enabled"] = True
        warnings.append(f"{section_name}.enabled defaults to true when directories are set")
    if directories:
        profile["directories"] = list(directories)
    if profile and "enabled" not in profile:
        profile["enabled"] = False
    return profile


def _relative_path_list(
    value: object,
    field: str,
    errors: list[str],
) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        errors.append(f"{field} must be an array of relative paths")
        return ()
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            errors.append(f"{field}[{index}] must be a string")
            continue
        normalized = item.strip().replace("\\", "/")
        if not normalized:
            errors.append(f"{field}[{index}] must not be empty")
            continue
        if _SECRET_VALUE_RE.search(normalized):
            errors.append(f"{field}[{index}] looks like a secret value")
            continue
        path = Path(normalized)
        if path.is_absolute() or ".." in path.parts:
            errors.append(f"{field}[{index}] must stay inside the workspace")
            continue
        if normalized not in items:
            items.append(normalized)
    return tuple(items)


def _secret_findings(value: object, path: str = "profile") -> tuple[str, ...]:
    findings: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_text = str(key)
            child_path = f"{path}.{key_text}"
            if _SECRET_KEY_RE.search(key_text):
                findings.append(f"{child_path} looks like a secret field")
            findings.extend(_secret_findings(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            findings.extend(_secret_findings(child, f"{path}[{index}]"))
    elif isinstance(value, str) and _SECRET_VALUE_RE.search(value):
        findings.append(f"{path} looks like a secret value")
    return tuple(findings)


def _bounded(value: str, limit: int = 180) -> str:
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 1] + "..."


__all__ = ["PROFILE_RELATIVE_PATH", "WorkspaceProfile", "resolve_workspace_profile"]
