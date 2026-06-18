from __future__ import annotations

from dataclasses import dataclass
from difflib import get_close_matches
from typing import Literal


CommandAvailability = Literal["available", "staged"]
CommandScope = Literal["local", "live", "local-live", "staged"]


@dataclass(frozen=True, slots=True)
class ProductCommandDefinition:
    name: str
    category: str
    summary: str
    usage: str
    aliases: tuple[str, ...] = ()
    scope: CommandScope = "local"
    availability: CommandAvailability = "available"
    staged_reason: str = ""
    completion: str = ""

    @property
    def enabled(self) -> bool:
        return self.availability == "available"

    @property
    def completion_text(self) -> str:
        return self.completion or self.usage


@dataclass(frozen=True, slots=True)
class CommandCompletionRow:
    command_id: str
    label: str
    detail: str
    completion_text: str
    enabled: bool = True
    tone: Literal["normal", "primary", "disabled"] = "normal"


PRODUCT_COMMAND_REGISTRY: tuple[ProductCommandDefinition, ...] = (
    ProductCommandDefinition(
        "help",
        "Info",
        "Show local Raygent TUI commands.",
        "/help",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "commands",
        "Info",
        "Show the same command registry as /help.",
        "/commands",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "model",
        "Configuration",
        "Show or select the local provider profile preference.",
        "/model [profile]",
        scope="local-live",
        completion="/model ",
    ),
    ProductCommandDefinition(
        "sessions",
        "Navigation",
        "List safe session rows.",
        "/sessions",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "objects",
        "Navigation",
        "List selectable product objects.",
        "/objects",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "matches",
        "Navigation",
        "Show current safe search matches.",
        "/matches",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "select",
        "Navigation",
        "Select an object by product key or unique display id.",
        "/select <object-key|display-id>",
        scope="local-live",
        completion="/select ",
    ),
    ProductCommandDefinition(
        "search",
        "Search",
        "Search the currently rendered safe product state.",
        "/search <query>",
        scope="local-live",
        completion="/search ",
    ),
    ProductCommandDefinition(
        "artifacts",
        "Artifacts",
        "List safe artifact rows.",
        "/artifacts",
        scope="local-live",
    ),
    ProductCommandDefinition(
        "export",
        "Artifacts",
        "Export a safe summary for the selected object or artifact.",
        "/export [selected|artifact <id>]",
        scope="local-live",
        completion="/export ",
    ),
    ProductCommandDefinition(
        "open",
        "Session",
        "Show a replay-open handoff for a selected or named session.",
        "/open <session-id|selected>",
        scope="local-live",
        completion="/open ",
    ),
    ProductCommandDefinition(
        "resume",
        "Session",
        "Show a non-executing resume handoff when recovery facts are present.",
        "/resume <session-id|selected>",
        scope="local-live",
        completion="/resume ",
    ),
    ProductCommandDefinition(
        "jump-live",
        "Session",
        "Resume local follow-live behavior.",
        "/jump-live",
        aliases=("jump live",),
        scope="local-live",
    ),
    ProductCommandDefinition(
        "panel close",
        "Session",
        "Close the prompt-adjacent panel locally.",
        "/panel close",
        aliases=("close-panel", "close panel"),
        scope="local-live",
    ),
    ProductCommandDefinition(
        "reset",
        "Session",
        "Clear local selection and filters.",
        "/reset",
        aliases=("replay reset",),
        scope="local-live",
    ),
    ProductCommandDefinition(
        "refresh",
        "Live",
        "Refresh an attached live Raygent session.",
        "/refresh",
        scope="live",
    ),
    ProductCommandDefinition(
        "abort",
        "Live",
        "Request abort on the attached live Raygent turn.",
        "/abort",
        scope="live",
    ),
    ProductCommandDefinition(
        "transcript search",
        "Live",
        "Run bounded attached transcript search.",
        "/transcript search <query>",
        scope="live",
        completion="/transcript search ",
    ),
    ProductCommandDefinition(
        "task-output inspect",
        "Live",
        "Inspect bounded task output for a task id or selected task-output row.",
        "/task-output inspect <task-id|selected>",
        scope="live",
        completion="/task-output inspect ",
    ),
    ProductCommandDefinition(
        "goal",
        "Goals",
        "Run safe attached GoalRuntime commands when Raygent exposes the handle.",
        "/goal <status|start|resume|pause|cancel|run>",
        scope="live",
        completion="/goal ",
    ),
    ProductCommandDefinition(
        "allow",
        "Permissions",
        "Allow a pending Raygent permission request through the existing seam.",
        "/allow <request-id|selected> [reason]",
        scope="live",
        completion="/allow ",
    ),
    ProductCommandDefinition(
        "deny",
        "Permissions",
        "Deny a pending Raygent permission request through the existing seam.",
        "/deny <request-id|selected> [reason]",
        scope="live",
        completion="/deny ",
    ),
    ProductCommandDefinition(
        "tools",
        "Staged",
        "Tool management is staged until Raygent exposes a stable operator seam.",
        "/tools",
        scope="staged",
        availability="staged",
        staged_reason="Raygent owns tool execution and tool policy.",
    ),
    ProductCommandDefinition(
        "skills",
        "Staged",
        "Skill management is staged until Raygent exposes a stable operator seam.",
        "/skills",
        scope="staged",
        availability="staged",
        staged_reason="Raygent owns skill/runtime integration.",
    ),
    ProductCommandDefinition(
        "usage",
        "Staged",
        "Usage summaries are staged until attached sessions expose stable usage facts.",
        "/usage",
        scope="staged",
        availability="staged",
        staged_reason="Usage is shown only when supplied by Raygent facts.",
    ),
    ProductCommandDefinition(
        "compress",
        "Staged",
        "Context compression is staged until Raygent exposes an operator seam.",
        "/compress",
        scope="staged",
        availability="staged",
        staged_reason="Raygent owns memory and compaction semantics.",
    ),
    ProductCommandDefinition(
        "new",
        "Staged",
        "New-session creation is staged until Raygent exposes session lifecycle APIs.",
        "/new",
        scope="staged",
        availability="staged",
        staged_reason="Raygent TUI does not own session lifecycle creation.",
    ),
    ProductCommandDefinition(
        "retry",
        "Staged",
        "Retry is staged until Raygent exposes a safe turn replay seam.",
        "/retry",
        scope="staged",
        availability="staged",
        staged_reason="Raygent owns turn execution and replay semantics.",
    ),
    ProductCommandDefinition(
        "undo",
        "Staged",
        "Undo is staged until Raygent exposes a safe rollback seam.",
        "/undo",
        scope="staged",
        availability="staged",
        staged_reason="Raygent owns runtime and worktree mutation semantics.",
    ),
    ProductCommandDefinition(
        "doctor",
        "Staged",
        "Diagnostics are staged until there is a stable Raygent TUI diagnostic contract.",
        "/doctor",
        scope="staged",
        availability="staged",
        staged_reason="No product diagnostic runner is installed yet.",
    ),
)


def resolve_command_definition(text: str) -> ProductCommandDefinition | None:
    normalized = _normalize_input(text)
    if not normalized:
        return None
    for key, definition in _command_lookup_items():
        if normalized == key or normalized.startswith(f"{key} "):
            return definition
    return None


def command_help_lines(
    *,
    include_staged: bool = True,
) -> tuple[str, ...]:
    lines: list[str] = []
    categories = tuple(dict.fromkeys(definition.category for definition in PRODUCT_COMMAND_REGISTRY))
    for category in categories:
        rows = [
            definition
            for definition in PRODUCT_COMMAND_REGISTRY
            if definition.category == category
            and (include_staged or definition.availability != "staged")
        ]
        if not rows:
            continue
        lines.append(f"{category}:")
        for definition in rows:
            detail = definition.summary
            if definition.availability == "staged":
                detail = f"{detail} ({definition.staged_reason})"
            alias_text = _alias_text(definition)
            lines.append(f"  {definition.usage} - {detail}{alias_text}")
    return tuple(lines)


def command_help_text(*, include_staged: bool = True) -> str:
    return "\n".join(command_help_lines(include_staged=include_staged))


def command_completion_rows(
    text: str,
    *,
    limit: int = 8,
    include_staged: bool = True,
) -> tuple[CommandCompletionRow, ...]:
    raw = text.strip()
    if "\n" in raw:
        return ()
    if not raw.startswith("/"):
        return ()
    query = raw.casefold()
    rows: list[CommandCompletionRow] = []
    for definition in PRODUCT_COMMAND_REGISTRY:
        if definition.availability == "staged" and not include_staged:
            continue
        if _matches_completion(query, definition):
            rows.append(_completion_row(definition))
        if len(rows) >= limit:
            break
    return tuple(rows)


def unknown_command_detail(text: str, *, limit: int = 4) -> str:
    normalized = _normalize_input(text)
    suggestions = command_completion_rows(text, limit=limit)
    if not suggestions:
        suggestions = _close_command_rows(normalized, limit=limit)
    if suggestions:
        suggestion_text = ", ".join(row.completion_text.strip() for row in suggestions)
        return f"unknown command: /{normalized}. Try {suggestion_text} or /help."
    return f"unknown command: /{normalized}. Try /help or /commands."


def staged_command_detail(definition: ProductCommandDefinition) -> str:
    reason = definition.staged_reason or "command is staged"
    return f"{definition.usage} is staged: {reason}"


def _normalize_input(text: str) -> str:
    return " ".join(text.strip().lstrip("/").casefold().split())


def _command_lookup_items() -> tuple[tuple[str, ProductCommandDefinition], ...]:
    items: list[tuple[str, ProductCommandDefinition]] = []
    for definition in PRODUCT_COMMAND_REGISTRY:
        items.append((_normalize_input(definition.name), definition))
        for alias in definition.aliases:
            items.append((_normalize_input(alias), definition))
    return tuple(sorted(items, key=lambda item: len(item[0]), reverse=True))


def _matches_completion(
    query: str,
    definition: ProductCommandDefinition,
) -> bool:
    stems = (f"/{definition.name}", *(f"/{alias}" for alias in definition.aliases))
    if query == "/":
        return True
    for stem in stems:
        stem = stem.casefold()
        if stem.startswith(query) or query.startswith(f"{stem} "):
            return True
    return False


def _completion_row(definition: ProductCommandDefinition) -> CommandCompletionRow:
    enabled = definition.availability == "available"
    detail = definition.summary if enabled else staged_command_detail(definition)
    return CommandCompletionRow(
        command_id=f"command.{definition.name.replace(' ', '_')}",
        label=definition.usage,
        detail=detail,
        completion_text=definition.completion_text,
        enabled=enabled,
        tone="normal" if enabled else "disabled",
    )


def _close_command_rows(normalized: str, *, limit: int) -> tuple[CommandCompletionRow, ...]:
    names: dict[str, ProductCommandDefinition] = {}
    for definition in PRODUCT_COMMAND_REGISTRY:
        names[definition.name] = definition
        for alias in definition.aliases:
            names[alias] = definition
    matches = get_close_matches(normalized, tuple(names), n=limit, cutoff=0.45)
    rows: list[CommandCompletionRow] = []
    seen: set[str] = set()
    for match in matches:
        definition = names[match]
        if definition.name in seen:
            continue
        rows.append(_completion_row(definition))
        seen.add(definition.name)
    return tuple(rows)


def _alias_text(definition: ProductCommandDefinition) -> str:
    aliases = tuple(f"/{alias}" for alias in definition.aliases if " " not in alias)
    if not aliases:
        return ""
    return f" (alias: {', '.join(aliases)})"


__all__ = [
    "CommandAvailability",
    "CommandCompletionRow",
    "CommandScope",
    "PRODUCT_COMMAND_REGISTRY",
    "ProductCommandDefinition",
    "command_completion_rows",
    "command_help_lines",
    "command_help_text",
    "resolve_command_definition",
    "staged_command_detail",
    "unknown_command_detail",
]
