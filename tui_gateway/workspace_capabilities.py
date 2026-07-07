"""Workspace skill and agent discovery for the Raygent TUI product layer.

This module is intentionally discovery-only. It reads workspace-local metadata
and returns bounded UI/gateway facts; it does not create Raygent sessions,
dispatch commands, invoke tools, import providers, read credentials, or mutate
workspace state.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tui_gateway.workspace_profile import WorkspaceProfile, resolve_workspace_profile

DEFAULT_SKILL_DIRS = (".raygent/skills", ".claude/skills")
DEFAULT_AGENT_DIRS = (".raygent/agents",)
MAX_ITEMS = 100
MAX_TEXT = 300
MAX_RENDERED_SKILL_CHARS = 24_000
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|credential|password|secret|token)", re.I)
_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*=|token\s*=|password\s*=|secret\s*=)",
    re.I,
)
_AGENT_KEYS = frozenset(
    {
        "agent_type",
        "context_policy",
        "description",
        "disallowed_tools",
        "model",
        "permission_mode",
        "skills",
        "system_prompt",
        "tools",
    }
)
_AGENT_PERMISSION_MODES = frozenset({"acceptEdits", "default", "dontAsk", "plan"})
_AGENT_CONTEXT_POLICIES = frozenset(
    {"inherit", "minimal", "omit_git", "omit_project_instructions"}
)
_SUPPORTED_AGENT_TOOLS = frozenset({"*", "Read", "Glob", "Grep", "ToolSearch", "Skill"})


@dataclass(frozen=True)
class WorkspaceSkillSummary:
    name: str
    description: str
    relpath: str
    aliases: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    context: str | None = None
    disabled_reason: str | None = None
    display_name: str | None = None
    model_invocable: bool = True
    source: str = "projectSettings"
    user_invocable: bool = True
    when_to_use: str | None = None

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "aliases": list(self.aliases),
            "allowed_tools": list(self.allowed_tools),
            "description": self.description,
            "model_invocable": self.model_invocable,
            "name": self.name,
            "relpath": self.relpath,
            "source": self.source,
            "user_invocable": self.user_invocable,
        }
        if self.context:
            payload["context"] = self.context
        if self.disabled_reason:
            payload["disabled_reason"] = self.disabled_reason
        if self.display_name:
            payload["display_name"] = self.display_name
        if self.when_to_use:
            payload["when_to_use"] = self.when_to_use
        return payload


@dataclass(frozen=True)
class WorkspaceAgentSummary:
    agent_type: str
    description: str
    relpath: str
    context_policy: str = "inherit"
    disabled_reason: str | None = None
    disallowed_tools: tuple[str, ...] = ()
    model: str | None = None
    permission_mode: str | None = None
    skills: tuple[str, ...] = ()
    source: str = "project"
    system_prompt_present: bool = False
    tools: tuple[str, ...] = ()

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "agent_type": self.agent_type,
            "context_policy": self.context_policy,
            "description": self.description,
            "disallowed_tools": list(self.disallowed_tools),
            "relpath": self.relpath,
            "skills": list(self.skills),
            "source": self.source,
            "system_prompt_present": self.system_prompt_present,
            "tools": list(self.tools),
        }
        if self.disabled_reason:
            payload["disabled_reason"] = self.disabled_reason
        if self.model:
            payload["model"] = self.model
        if self.permission_mode:
            payload["permission_mode"] = self.permission_mode
        return payload


@dataclass(frozen=True)
class WorkspaceCapabilities:
    workspace_root: str
    skills_enabled: bool = False
    agents_enabled: bool = False
    skill_directories: tuple[str, ...] = ()
    agent_directories: tuple[str, ...] = ()
    skills: tuple[WorkspaceSkillSummary, ...] = ()
    agents: tuple[WorkspaceAgentSummary, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors

    def payload(self) -> dict[str, object]:
        return {
            "agents": {
                "directories": list(self.agent_directories),
                "enabled": self.agents_enabled,
                "items": [agent.payload() for agent in self.agents],
            },
            "errors": list(self.errors),
            "skills": {
                "directories": list(self.skill_directories),
                "enabled": self.skills_enabled,
                "items": [skill.payload() for skill in self.skills],
            },
            "valid": self.valid,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class WorkspaceSkillCommand:
    name: str
    message: str
    warning: str | None = None

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "message": self.message,
            "name": self.name,
            "type": "skill",
        }
        if self.warning:
            payload["warning"] = self.warning
        return payload


@dataclass(frozen=True)
class WorkspaceSkillRuntime:
    provider: object
    skill_names: tuple[str, ...]
    excluded_skill_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class WorkspaceAgentRuntime:
    agent_definitions: tuple[object, ...]
    agent_types: tuple[str, ...]
    excluded_agent_types: tuple[str, ...] = ()


def resolve_workspace_capabilities(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> WorkspaceCapabilities:
    """Resolve bounded workspace-local skill and agent metadata."""

    workspace_profile = profile or resolve_workspace_profile(cwd)
    root = Path(workspace_profile.workspace_root).expanduser().resolve()
    defaults = dict(workspace_profile.capability_defaults)
    errors = list(workspace_profile.errors)
    warnings = list(workspace_profile.warnings)

    skill_cfg = _capability_config(defaults.get("skills"), default_dirs=DEFAULT_SKILL_DIRS)
    agent_cfg = _capability_config(defaults.get("agents"), default_dirs=DEFAULT_AGENT_DIRS)

    skill_dirs, skill_path_errors = _contained_dirs(root, skill_cfg.directories, "skills")
    agent_dirs, agent_path_errors = _contained_dirs(root, agent_cfg.directories, "agents")
    errors.extend(skill_path_errors)
    errors.extend(agent_path_errors)

    skills: tuple[WorkspaceSkillSummary, ...] = ()
    agents: tuple[WorkspaceAgentSummary, ...] = ()
    if skill_cfg.enabled and not skill_path_errors:
        skills, skill_warnings = _load_workspace_skills(root, skill_dirs)
        warnings.extend(skill_warnings)
    if agent_cfg.enabled and not agent_path_errors:
        agents, agent_warnings = _load_workspace_agents(root, agent_dirs)
        warnings.extend(agent_warnings)

    return WorkspaceCapabilities(
        workspace_root=str(root),
        skills_enabled=skill_cfg.enabled,
        agents_enabled=agent_cfg.enabled,
        skill_directories=tuple(_relpath(root, path) for path in skill_dirs),
        agent_directories=tuple(_relpath(root, path) for path in agent_dirs),
        skills=skills,
        agents=agents,
        warnings=tuple(_bounded_text(item) for item in warnings[:50]),
        errors=tuple(_bounded_text(item) for item in errors[:50]),
    )


def build_workspace_skill_runtime(
    cwd: str | Path,
    *,
    include_fork: bool = False,
    profile: WorkspaceProfile | None = None,
) -> WorkspaceSkillRuntime | None:
    """Build a session-scoped Raygent skill provider for safe workspace skills."""

    workspace_profile = profile or resolve_workspace_profile(cwd)
    caps = resolve_workspace_capabilities(cwd, profile=workspace_profile)
    if caps.errors:
        raise ValueError("workspace capability profile is invalid: " + "; ".join(caps.errors[:3]))
    if not caps.skills_enabled:
        return None

    attachable_names: set[str] = set()
    excluded_names: list[str] = []
    for summary in caps.skills:
        if (
            summary.disabled_reason
            or not summary.user_invocable
            or not summary.model_invocable
            or (summary.context == "fork" and not include_fork)
        ):
            excluded_names.append(summary.name)
            continue
        attachable_names.add(summary.name)

    if not attachable_names:
        return None

    root = Path(workspace_profile.workspace_root).expanduser().resolve()
    skills = tuple(
        skill
        for skill in _load_skill_objects(root, caps.skill_directories)
        if getattr(skill, "name", None) in attachable_names
    )
    if not skills:
        return None

    async def provider(_config: object, _ctx: object) -> tuple[object, ...]:
        return skills

    return WorkspaceSkillRuntime(
        provider=provider,
        skill_names=tuple(str(getattr(skill, "name", "")) for skill in skills),
        excluded_skill_names=tuple(excluded_names),
    )


def build_workspace_agent_runtime(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> WorkspaceAgentRuntime | None:
    """Build internal Raygent agent definitions for safe workspace agents."""

    workspace_profile = profile or resolve_workspace_profile(cwd)
    caps = resolve_workspace_capabilities(cwd, profile=workspace_profile)
    if caps.errors:
        raise ValueError("workspace capability profile is invalid: " + "; ".join(caps.errors[:3]))
    if not caps.agents_enabled:
        return None

    try:
        from raygent_harness.agents.models import AgentContextPolicy, AgentDefinition
    except ModuleNotFoundError as exc:
        raise ValueError(
            "raygent_harness is required for runtime workspace agents"
        ) from exc

    root = Path(workspace_profile.workspace_root).expanduser().resolve()
    definitions: list[object] = []
    excluded: list[str] = []
    for summary in caps.agents:
        if summary.disabled_reason:
            excluded.append(summary.agent_type)
            continue
        descriptor = _runtime_agent_descriptor(root, summary)
        if descriptor is None:
            excluded.append(summary.agent_type)
            continue
        definitions.append(
            AgentDefinition(
                agent_type=summary.agent_type,
                description=summary.description,
                system_prompt=descriptor["system_prompt"],
                tools=summary.tools or None,
                disallowed_tools=summary.disallowed_tools,
                model=summary.model,
                permission_mode=summary.permission_mode,
                skills=summary.skills,
                context_policy=_agent_context_policy(
                    summary.context_policy,
                    context_policy_type=AgentContextPolicy,
                ),
                source="project",
            )
        )
    if not definitions:
        return None
    return WorkspaceAgentRuntime(
        agent_definitions=tuple(definitions),
        agent_types=tuple(str(getattr(definition, "agent_type", "")) for definition in definitions),
        excluded_agent_types=tuple(excluded),
    )


def render_workspace_skill_command(
    cwd: str | Path,
    *,
    arg: str = "",
    name: str,
    profile: WorkspaceProfile | None = None,
    session_id: str | None = None,
) -> WorkspaceSkillCommand:
    """Render one enabled workspace skill as prompt text for command dispatch."""

    command_name = name[1:] if name.startswith("/") else name
    workspace_profile = profile or resolve_workspace_profile(cwd)
    caps = resolve_workspace_capabilities(cwd, profile=workspace_profile)
    if caps.errors:
        raise LookupError("workspace capability profile is invalid: " + "; ".join(caps.errors[:3]))
    if not caps.skills_enabled:
        raise LookupError("workspace skills are not enabled")

    summary_by_command: dict[str, WorkspaceSkillSummary] = {}
    for skill in caps.skills:
        if skill.disabled_reason or not skill.user_invocable:
            continue
        summary_by_command[skill.name] = skill
        for alias in skill.aliases:
            summary_by_command[alias] = skill

    summary = summary_by_command.get(command_name)
    if summary is None:
        raise LookupError(f"workspace skill not found or disabled: {command_name}")

    root = Path(workspace_profile.workspace_root).expanduser().resolve()
    skill = _load_skill_for_command(root, caps.skill_directories, summary.name)
    if skill is None:
        raise LookupError(f"workspace skill not found or disabled: {command_name}")

    message = _render_skill_prompt_relative(
        skill,
        root=root,
        args=arg,
        session_id=session_id,
    )
    warning: str | None = None
    if len(message) > MAX_RENDERED_SKILL_CHARS:
        message = message[: MAX_RENDERED_SKILL_CHARS - 1] + "..."
        warning = f"workspace skill output truncated to {MAX_RENDERED_SKILL_CHARS} characters"
    return WorkspaceSkillCommand(name=summary.name, message=message, warning=warning)


@dataclass(frozen=True)
class _CapabilityConfig:
    enabled: bool
    directories: tuple[str, ...]


def _capability_config(value: object, *, default_dirs: tuple[str, ...]) -> _CapabilityConfig:
    if not isinstance(value, Mapping):
        return _CapabilityConfig(enabled=False, directories=default_dirs)
    enabled = value.get("enabled") is True
    raw_dirs = value.get("directories")
    if isinstance(raw_dirs, Sequence) and not isinstance(raw_dirs, str):
        directories = tuple(str(item) for item in raw_dirs if isinstance(item, str))
    else:
        directories = default_dirs
    return _CapabilityConfig(enabled=enabled, directories=directories)


def _load_skill_for_command(
    root: Path,
    directories: Sequence[str],
    name: str,
) -> object | None:
    try:
        from raygent_harness.skills import load_skill_directories
    except Exception:
        return None

    skill_dirs, errors = _contained_dirs(root, directories, "skills")
    if errors:
        return None
    for item in load_skill_directories(skill_dirs, source="projectSettings"):
        skill = item.skill
        if skill.name == name and _valid_name(skill.name):
            return skill
    return None


def _load_skill_objects(root: Path, directories: Sequence[str]) -> tuple[object, ...]:
    try:
        from raygent_harness.skills import load_skill_directories
    except Exception as exc:
        raise RuntimeError(f"workspace skills unavailable: {_bounded_text(str(exc))}") from exc

    skill_dirs, errors = _contained_dirs(root, directories, "skills")
    if errors:
        raise ValueError("; ".join(errors[:3]))
    return tuple(
        item.skill
        for item in load_skill_directories(skill_dirs, source="projectSettings")
        if _valid_name(item.skill.name)
    )


def _render_skill_prompt_relative(
    skill: object,
    *,
    args: str,
    root: Path,
    session_id: str | None,
) -> str:
    content = str(getattr(skill, "markdown_content", "") or "")
    skill_root = getattr(skill, "skill_root", None)
    if skill_root is not None:
        relative_root = _relpath(root, Path(skill_root))
        content = f"Base directory for this skill: {relative_root}\n\n{content}"
        content = content.replace("${CLAUDE_SKILL_DIR}", relative_root)
    content = content.replace("$ARGUMENTS", args)
    if session_id is not None:
        content = content.replace("${CLAUDE_SESSION_ID}", session_id)
    return content


def _contained_dirs(
    root: Path,
    directories: Sequence[str],
    label: str,
) -> tuple[tuple[Path, ...], list[str]]:
    resolved: list[Path] = []
    errors: list[str] = []
    for index, rel in enumerate(directories):
        normalized = rel.strip().replace("\\", "/")
        if not normalized:
            errors.append(f"{label}.directories[{index}] must not be empty")
            continue
        path = Path(normalized)
        if path.is_absolute() or ".." in path.parts:
            errors.append(f"{label}.directories[{index}] must stay inside the workspace")
            continue
        target = (root / path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            errors.append(f"{label}.directories[{index}] must stay inside the workspace")
            continue
        if target not in resolved:
            resolved.append(target)
    return tuple(resolved), errors


def _load_workspace_skills(
    root: Path,
    directories: tuple[Path, ...],
) -> tuple[tuple[WorkspaceSkillSummary, ...], list[str]]:
    try:
        from raygent_harness.skills import load_skill_directories, parse_markdown_frontmatter
    except Exception as exc:
        return (), [f"workspace skills unavailable: {_bounded_text(str(exc))}"]

    loaded = load_skill_directories(directories, source="projectSettings")
    warnings: list[str] = []
    summaries: list[WorkspaceSkillSummary] = []
    for item in loaded[:MAX_ITEMS]:
        skill = item.skill
        file_path = Path(item.file_path)
        secret_findings = _skill_frontmatter_secret_findings(
            file_path,
            parse_markdown_frontmatter=parse_markdown_frontmatter,
        )
        content_finding = _skill_content_secret_finding(skill)
        disabled_findings = [*secret_findings[:2]]
        if content_finding:
            disabled_findings.append(content_finding)
        disabled_reason = "; ".join(disabled_findings[:3]) if disabled_findings else None
        if not _valid_name(skill.name):
            disabled_reason = "skill name must start with a letter and use letters, numbers, '-' or '_'"
        aliases = tuple(alias for alias in skill.aliases if _valid_name(alias))
        summaries.append(
            WorkspaceSkillSummary(
                name=skill.name,
                description=_bounded_text(skill.description),
                relpath=_relpath(root, file_path),
                aliases=aliases,
                allowed_tools=tuple(str(tool) for tool in skill.allowed_tools[:20]),
                context=skill.context,
                disabled_reason=disabled_reason,
                display_name=_bounded_optional(skill.display_name),
                model_invocable=not bool(skill.disable_model_invocation),
                source=str(skill.source),
                user_invocable=not skill.is_hidden,
                when_to_use=_bounded_optional(skill.when_to_use),
            )
        )
    summaries, duplicate_warnings = _disable_duplicate_skill_commands(tuple(summaries))
    warnings.extend(duplicate_warnings)
    if len(loaded) > MAX_ITEMS:
        warnings.append(f"workspace skill list truncated to {MAX_ITEMS} item(s)")
    return tuple(summaries), warnings


def _skill_frontmatter_secret_findings(
    file_path: Path,
    *,
    parse_markdown_frontmatter: object,
) -> tuple[str, ...]:
    try:
        raw = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        return (f"could not re-read skill metadata: {_bounded_text(str(exc))}",)
    if not callable(parse_markdown_frontmatter):
        return ()
    try:
        parsed = parse_markdown_frontmatter(raw)
    except Exception:
        return ()
    frontmatter = getattr(parsed, "frontmatter", {})
    return _secret_findings(frontmatter, path=f"skill {file_path.parent.name}")


def _skill_content_secret_finding(skill: object) -> str | None:
    content = str(getattr(skill, "markdown_content", "") or "")
    if _SECRET_VALUE_RE.search(content):
        return f"skill {getattr(skill, 'name', 'unknown')} content looks like a secret value"
    return None


def _disable_duplicate_skill_commands(
    skills: tuple[WorkspaceSkillSummary, ...],
) -> tuple[tuple[WorkspaceSkillSummary, ...], list[str]]:
    commands: list[str] = []
    for skill in skills:
        commands.append(skill.name)
        commands.extend(skill.aliases)
    duplicates = {name for name, count in Counter(commands).items() if count > 1}
    if not duplicates:
        return skills, []
    disabled: list[WorkspaceSkillSummary] = []
    for skill in skills:
        if skill.name in duplicates or any(alias in duplicates for alias in skill.aliases):
            reason = "duplicate skill command alias"
            if skill.disabled_reason:
                reason = f"{skill.disabled_reason}; {reason}"
            disabled.append(replace(skill, disabled_reason=reason))
        else:
            disabled.append(skill)
    warnings = [f"duplicate skill command alias: {name}" for name in sorted(duplicates)]
    return tuple(disabled), warnings


def _load_workspace_agents(
    root: Path,
    directories: tuple[Path, ...],
) -> tuple[tuple[WorkspaceAgentSummary, ...], list[str]]:
    warnings: list[str] = []
    agents: list[WorkspaceAgentSummary] = []
    for directory in directories:
        try:
            files = sorted(path for path in directory.iterdir() if path.suffix == ".toml")
        except OSError:
            continue
        for file_path in files[:MAX_ITEMS]:
            agent, agent_warnings = _load_agent_file(root, file_path)
            warnings.extend(agent_warnings)
            if agent is not None:
                agents.append(agent)
    agents, duplicate_warnings = _disable_duplicate_agents(tuple(agents))
    warnings.extend(duplicate_warnings)
    if len(agents) > MAX_ITEMS:
        warnings.append(f"workspace agent list truncated to {MAX_ITEMS} item(s)")
        agents = agents[:MAX_ITEMS]
    return tuple(agents), warnings


def _load_agent_file(
    root: Path,
    file_path: Path,
) -> tuple[WorkspaceAgentSummary | None, list[str]]:
    warnings: list[str] = []
    try:
        raw = tomllib.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return None, [f"could not read agent descriptor {_relpath(root, file_path)}: {exc}"]
    if not isinstance(raw, Mapping):
        return None, [f"agent descriptor {_relpath(root, file_path)} must be a TOML table"]

    unknown = sorted(str(key) for key in raw if key not in _AGENT_KEYS)
    secret_findings = list(_secret_findings(raw, path=f"agent {file_path.stem}"))
    disabled_reasons = list(secret_findings)
    if unknown:
        disabled_reasons.append("unsupported agent field(s): " + ", ".join(unknown))

    agent_type = _optional_string(raw.get("agent_type")) or file_path.stem
    description = _optional_string(raw.get("description")) or ""
    system_prompt = _optional_string(raw.get("system_prompt"))
    tools = _string_tuple(raw.get("tools"))
    disallowed_tools = _string_tuple(raw.get("disallowed_tools"))
    skills = _string_tuple(raw.get("skills"))
    model = _optional_string(raw.get("model"))
    permission_mode = _optional_string(raw.get("permission_mode"))
    context_policy = _optional_string(raw.get("context_policy")) or "inherit"

    if not _valid_name(agent_type):
        disabled_reasons.append(
            "agent_type must start with a letter and use letters, numbers, '-' or '_'"
        )
    if not description:
        disabled_reasons.append("description is required")
    if not system_prompt:
        disabled_reasons.append("system_prompt is required")
    if permission_mode and permission_mode not in _AGENT_PERMISSION_MODES:
        disabled_reasons.append("permission_mode is unsupported")
    if context_policy not in _AGENT_CONTEXT_POLICIES:
        disabled_reasons.append("context_policy is unsupported")
    unsupported_tools = tuple(tool for tool in tools if tool not in _SUPPORTED_AGENT_TOOLS)
    if unsupported_tools:
        disabled_reasons.append(
            "agent requests unsupported tool(s): " + ", ".join(sorted(unsupported_tools))
        )

    return (
        WorkspaceAgentSummary(
            agent_type=agent_type,
            description=_bounded_text(description),
            relpath=_relpath(root, file_path),
            context_policy=context_policy,
            disabled_reason="; ".join(disabled_reasons[:4]) or None,
            disallowed_tools=tuple(disallowed_tools[:20]),
            model=_bounded_optional(model),
            permission_mode=permission_mode,
            skills=tuple(skills[:20]),
            system_prompt_present=bool(system_prompt),
            tools=tuple(tools[:20]),
        ),
        warnings,
    )


def _disable_duplicate_agents(
    agents: tuple[WorkspaceAgentSummary, ...],
) -> tuple[tuple[WorkspaceAgentSummary, ...], list[str]]:
    duplicates = {
        name for name, count in Counter(agent.agent_type for agent in agents).items() if count > 1
    }
    if not duplicates:
        return agents, []
    disabled: list[WorkspaceAgentSummary] = []
    for agent in agents:
        if agent.agent_type in duplicates:
            reason = "duplicate agent_type"
            if agent.disabled_reason:
                reason = f"{agent.disabled_reason}; {reason}"
            disabled.append(replace(agent, disabled_reason=reason))
        else:
            disabled.append(agent)
    return tuple(disabled), [
        f"duplicate workspace agent_type: {name}" for name in sorted(duplicates)
    ]


def _runtime_agent_descriptor(
    root: Path,
    summary: WorkspaceAgentSummary,
) -> dict[str, Any] | None:
    try:
        path = (root / summary.relpath).resolve()
        path.relative_to(root)
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return None
    if not isinstance(raw, Mapping):
        return None
    if list(_secret_findings(raw, path=f"agent {path.stem}")):
        return None
    system_prompt = _optional_string(raw.get("system_prompt"))
    if not system_prompt:
        return None
    return {"system_prompt": system_prompt}


def _agent_context_policy(policy: str, *, context_policy_type: Any) -> object:
    if policy == "minimal":
        return context_policy_type.minimal()
    if policy == "omit_git":
        return context_policy_type.omit_git()
    if policy == "omit_project_instructions":
        return context_policy_type.omit_project_instructions()
    return context_policy_type.inherit()


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if not isinstance(value, Sequence):
        return ()
    items: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            normalized = item.strip()
            if normalized not in items:
                items.append(normalized)
    return tuple(items)


def _optional_string(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized or _SECRET_VALUE_RE.search(normalized):
        return None
    return normalized


def _secret_findings(value: object, *, path: str) -> tuple[str, ...]:
    findings: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_text = str(key)
            child_path = f"{path}.{key_text}"
            if _SECRET_KEY_RE.search(key_text):
                findings.append(f"{child_path} looks like a secret field")
            findings.extend(_secret_findings(child, path=child_path))
    elif isinstance(value, Sequence) and not isinstance(value, str):
        for index, child in enumerate(value):
            findings.extend(_secret_findings(child, path=f"{path}[{index}]"))
    elif isinstance(value, str) and _SECRET_VALUE_RE.search(value):
        findings.append(f"{path} looks like a secret value")
    return tuple(findings)


def _relpath(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def _valid_name(value: str) -> bool:
    return bool(_NAME_RE.fullmatch(value))


def _bounded_optional(value: str | None) -> str | None:
    return _bounded_text(value) if value else None


def _bounded_text(value: object, limit: int = MAX_TEXT) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "..."


__all__ = [
    "WorkspaceAgentRuntime",
    "WorkspaceAgentSummary",
    "WorkspaceCapabilities",
    "WorkspaceSkillCommand",
    "WorkspaceSkillRuntime",
    "WorkspaceSkillSummary",
    "build_workspace_agent_runtime",
    "build_workspace_skill_runtime",
    "render_workspace_skill_command",
    "resolve_workspace_capabilities",
]
