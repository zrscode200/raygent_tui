from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from raygent_tui.product.command_registry import (
    resolve_command_definition,
    staged_command_detail,
)
from raygent_tui.product.shell_state import (
    ActionRow,
    ModelProviderProfileRow,
    ObjectDetail,
    ProductShellState,
    model_provider_profile_rows,
)


DecisionPanelKind = Literal[
    "model",
    "permission",
    "approval",
    "setup",
    "clarify",
    "slash-confirm",
]
DecisionPanelTone = Literal["normal", "primary", "danger", "disabled"]


@dataclass(frozen=True, slots=True)
class DecisionPanelChoice:
    label: str
    detail: str
    command: str = ""
    enabled: bool = True
    tone: DecisionPanelTone = "normal"
    selected: bool = False


@dataclass(frozen=True, slots=True)
class DecisionPanel:
    panel_id: str
    kind: DecisionPanelKind
    title: str
    summary: str
    detail_lines: tuple[str, ...] = ()
    choices: tuple[DecisionPanelChoice, ...] = ()
    footer: str = ""
    modifiers: tuple[DecisionPanelKind, ...] = ()


def decision_panel_for_context(
    state: ProductShellState,
    *,
    active_overlay_group: str | None = None,
    preferred_provider_profile: str | None = None,
    allow_live_permission_commands: bool = False,
    composer_text: str = "",
) -> DecisionPanel | None:
    if active_overlay_group == "model":
        return model_decision_panel(
            state,
            preferred_provider_profile=preferred_provider_profile,
        )
    selected = state.selected_detail
    if selected is not None and active_overlay_group in {None, "permissions", "selected"}:
        panel = selected_decision_panel(
            state,
            selected,
            allow_live_permission_commands=allow_live_permission_commands,
        )
        if panel is not None:
            return panel
    if active_overlay_group is not None:
        return None
    return staged_slash_decision_panel(composer_text)


def model_decision_panel(
    state: ProductShellState,
    *,
    preferred_provider_profile: str | None = None,
) -> DecisionPanel:
    rows = model_provider_profile_rows(
        state,
        preferred_provider_profile=preferred_provider_profile,
    )
    choices = tuple(_model_choice(row) for row in rows)
    current = next((row for row in rows if row.current), None)
    preferred = next((row for row in rows if row.selected), None)
    detail_lines = _clean_lines(
        f"current: {current.label if current else state.provider_model}",
        f"preferred: {preferred.label if preferred else 'none'}",
        "setup: credentials stay in local .env or process env; this panel never reads secrets",
    )
    return DecisionPanel(
        panel_id="model-picker",
        kind="model",
        title="Model picker",
        summary="Choose a local Raygent TUI provider preference.",
        detail_lines=detail_lines,
        choices=choices,
        footer="Selection changes local TUI preference metadata only.",
        modifiers=("setup",),
    )


def selected_decision_panel(
    state: ProductShellState,
    selected: ObjectDetail,
    *,
    allow_live_permission_commands: bool,
) -> DecisionPanel | None:
    if selected.kind == "permission" and "state: pending" in selected.lines:
        return _permission_decision_panel(
            state,
            selected,
            allow_live_permission_commands=allow_live_permission_commands,
        )
    if selected.kind == "approval" and selected.title.startswith("Approval:"):
        return _approval_decision_panel(selected)
    return None


def staged_slash_decision_panel(composer_text: str) -> DecisionPanel | None:
    text = composer_text.strip()
    if not text.startswith("/"):
        return None
    definition = resolve_command_definition(text)
    if definition is None or definition.enabled:
        return None
    detail = staged_command_detail(definition)
    return DecisionPanel(
        panel_id=f"slash-confirm:{definition.name}",
        kind="slash-confirm",
        title=f"Command staged: /{definition.name}",
        summary="This command is visible for discovery but is not executable yet.",
        detail_lines=(detail,),
        choices=(
            DecisionPanelChoice(
                "Show commands",
                "Open local registry help.",
                command="/commands",
                tone="primary",
            ),
            DecisionPanelChoice(
                "Keep draft",
                "No hidden confirmation or staged execution will run.",
                enabled=False,
                tone="disabled",
            ),
        ),
        footer="Raygent TUI will not execute staged commands without a stable Raygent seam.",
        modifiers=("clarify",),
    )


def _model_choice(row: ModelProviderProfileRow) -> DecisionPanelChoice:
    markers: list[str] = []
    if row.current:
        markers.append("current")
    if row.selected:
        markers.append("preferred")
    marker = f" ({', '.join(markers)})" if markers else ""
    detail = (
        f"{row.summary}; selection is local metadata only"
        if row.credential_hint
        else row.summary
    )
    return DecisionPanelChoice(
        f"{row.label}{marker}",
        detail,
        command=row.command,
        tone="primary" if row.selected else "normal",
        selected=row.selected or row.current,
    )


def _permission_decision_panel(
    state: ProductShellState,
    selected: ObjectDetail,
    *,
    allow_live_permission_commands: bool,
) -> DecisionPanel:
    action_rows = _permission_actions(state.actions)
    choices = tuple(
        _permission_choice(row, allow_live_permission_commands)
        for row in action_rows
    )
    if not choices:
        choices = (
            DecisionPanelChoice(
                "Permission unavailable",
                "The active session does not expose a permission decision command.",
                enabled=False,
                tone="disabled",
            ),
        )
    return DecisionPanel(
        panel_id=selected.object_key or f"permission:{selected.object_id}",
        kind="permission",
        title=selected.title,
        summary="Raygent is waiting for an operator permission decision.",
        detail_lines=_detail_lines_without_actions(selected.lines),
        choices=choices,
        footer=(
            "Type /allow selected or /deny selected, or click an enabled row."
            if any(choice.enabled for choice in choices)
            else "Open an attached live session with permission.decide to act."
        ),
    )


def _approval_decision_panel(selected: ObjectDetail) -> DecisionPanel:
    return DecisionPanel(
        panel_id=selected.object_key or f"approval:{selected.object_id}",
        kind="approval",
        title=selected.title,
        summary="Approval request observed; execution is not attached in Raygent TUI.",
        detail_lines=_detail_lines_without_choices(selected.lines),
        choices=_approval_choices(selected.lines),
        footer="Decision execution is staged until Raygent exposes an approval decision seam.",
        modifiers=("clarify",),
    )


def _permission_actions(actions: tuple[ActionRow, ...]) -> tuple[ActionRow, ...]:
    return tuple(
        row
        for row in actions
        if row.action_id in {"action.permission.allow", "action.permission.deny"}
    )


def _permission_choice(
    row: ActionRow,
    allow_live_permission_commands: bool,
) -> DecisionPanelChoice:
    enabled = row.enabled and allow_live_permission_commands
    return DecisionPanelChoice(
        row.label,
        row.detail if enabled else "Decision row is inert without an attached live runner.",
        command=row.command if enabled else "",
        enabled=enabled,
        tone=row.tone if enabled else "disabled",
    )


def _approval_choices(lines: tuple[str, ...]) -> tuple[DecisionPanelChoice, ...]:
    choice_line = next(
        (
            line.removeprefix("choices:").strip()
            for line in lines
            if line.startswith("choices:")
        ),
        "",
    )
    if not choice_line:
        return (
            DecisionPanelChoice(
                "Decision unavailable",
                "No approval choices were supplied.",
                enabled=False,
                tone="disabled",
            ),
        )
    return tuple(
        DecisionPanelChoice(
            label=part.strip(),
            detail="Displayed only; approval execution is staged.",
            enabled=False,
            tone=_approval_choice_tone(part),
        )
        for part in choice_line.split(",")
        if part.strip()
    )


def _approval_choice_tone(text: str) -> DecisionPanelTone:
    lowered = text.casefold()
    if "reject" in lowered or "deny" in lowered or "cancel" in lowered:
        return "danger"
    if "approve" in lowered or "allow" in lowered or "continue" in lowered:
        return "primary"
    return "disabled"


def _detail_lines_without_actions(lines: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(line for line in lines if not line.startswith("actions:"))[:6]


def _detail_lines_without_choices(lines: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(line for line in lines if not line.startswith("choices:"))[:6]


def _clean_lines(*lines: str | None) -> tuple[str, ...]:
    return tuple(line for line in lines if line)
