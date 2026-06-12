from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from textual.widgets import Static

from raygent_tui.control import (
    ControlActivityItem,
    ControlConversationMessage,
    ControlObjectRef,
    ControlSessionRow,
    control_actions,
    control_model_option,
    control_model_options,
)
from raygent_tui.live_control import LiveControlSnapshot


@dataclass(frozen=True)
class ControlAttentionState:
    kind: str
    label: str
    live_position: str


def live_session_row(
    snapshot: LiveControlSnapshot,
    *,
    repo: str,
    attached: object | None,
    provider_model: str | None,
) -> ControlSessionRow:
    repo_label = Path(repo).name if repo else "live"
    transcript_path = getattr(attached, "transcript_path", None)
    return ControlSessionRow(
        repo=repo,
        repo_label=repo_label,
        session_id=snapshot.session_id,
        title=snapshot.label,
        last_prompt=snapshot.active_prompt,
        status=snapshot.state,
        provider_model=provider_model or live_provider_model(None, attached=attached),
        last_used=live_last_used(snapshot),
        updated_at=snapshot.session.summary.updated_at,
        transcript_path=Path(str(transcript_path or "")),
    )


def live_provider_model(
    preferred_provider: str | None,
    *,
    attached: object | None,
) -> str:
    attached_model = getattr(attached, "model", None)
    if isinstance(attached_model, str) and attached_model:
        provider = getattr(attached, "provider_profile", None)
        if isinstance(provider, str) and provider and provider != "custom":
            return f"{provider}/{attached_model}"
        return attached_model
    selected = control_model_option(preferred_provider)
    if selected.profile == "custom":
        return selected.default_model
    return f"{selected.profile}/{selected.default_model}"


def live_last_used(snapshot: LiveControlSnapshot) -> str:
    updated_at = snapshot.session.summary.updated_at
    if updated_at is None:
        return "live"
    return str(updated_at)


def permission_summary_id(summary: object) -> str:
    value = getattr(summary, "id", None)
    return str(value) if value else f"permission:{id(summary)}"


def permission_summary_label(summary: object) -> str:
    tool_name = getattr(summary, "tool_name", None) or "tool"
    state = getattr(summary, "state", None) or "pending"
    scope = getattr(summary, "affected_scope", None) or ""
    choices = getattr(summary, "choices", ()) or ()
    parts = [f"Permission {state}: {tool_name}"]
    if scope:
        parts.append(f"scope={scope}")
    if choices:
        parts.append(f"choices={', '.join(str(choice) for choice in choices)}")
    return " | ".join(parts)


def session_row_text(session: ControlSessionRow) -> str:
    badge = session_badge(session.status)
    return "\n".join(
        (
            f"[{badge}] {session.title}",
            session.last_prompt or "(no prompt)",
            f"{session.status} | {session.provider_model}",
            session.last_used,
        )
    )


def session_row_classes(session: ControlSessionRow) -> str:
    return (
        "control-session-row "
        f"control-session-{css_safe_fragment(session_badge(session.status))}"
    )


def session_badge(status: str) -> str:
    normalized = status.strip().lower()
    if normalized in {"live", "running", "active"}:
        return "live"
    if normalized in {"waiting", "pending", "permission", "blocked"}:
        return "waiting"
    if normalized in {"ready", "complete", "completed"}:
        return "complete"
    if normalized in {"aborted", "aborted_closed", "cancelled", "canceled"}:
        return "aborted"
    if normalized in {"error", "failed", "failure"}:
        return "error"
    return "replay"


def inspector_target_for_activity(
    item: ControlActivityItem,
    section: str,
) -> str:
    ref = item.object_ref
    if ref is not None:
        return inspector_target_for_ref(ref, section)
    if item.kind == "tool":
        return "tools"
    if item.kind == "artifact":
        return "artifacts"
    if item.kind == "goal":
        return "goals"
    if item.kind == "permission":
        return "permissions"
    if item.kind == "agent-loop":
        return "agent-loop"
    return section


def inspector_target_for_ref(ref: ControlObjectRef, section: str) -> str:
    if ref.kind == "tool_call":
        return "tools"
    if ref.kind == "artifact":
        return "artifacts"
    if ref.kind == "goal":
        return "goals"
    if ref.kind == "permission":
        return "permissions"
    return section


def update_inspector_target(
    target: str,
    text: str,
    *,
    events_panel: Static,
    agent_loop_panel: Static | None,
    permissions_panel: Static | None,
    goals_panel: Static | None,
    tools_panel: Static | None,
    artifacts_panel: Static | None,
) -> None:
    if target == "tools" and tools_panel is not None:
        tools_panel.update(text)
    elif target == "artifacts" and artifacts_panel is not None:
        artifacts_panel.update(text)
    elif target == "permissions" and permissions_panel is not None:
        permissions_panel.update(text)
    elif target == "goals" and goals_panel is not None:
        goals_panel.update(text)
    elif target == "agent-loop" and agent_loop_panel is not None:
        agent_loop_panel.update(text)
    else:
        events_panel.update(text)


def message_text(message: ControlConversationMessage) -> str:
    label = {
        "user": "You",
        "agent": "Raygent",
        "assistant": "Raygent",
        "system": "System",
    }.get(message.role, message.role.title())
    return f"{label}: {message.text}"


def message_classes(message: ControlConversationMessage) -> str:
    role = css_safe_fragment(message.role or "message")
    return f"control-message control-chat-message control-message-{role}"


def mini_timeline_title(activity: tuple[ControlActivityItem, ...]) -> str:
    count = len(activity)
    label = "1 live update" if count == 1 else f"{count} live updates"
    return f"Activity timeline - {label}"


def activity_chip_text(item: ControlActivityItem) -> str:
    parts = [activity_kind_label(item.kind)]
    if item.kind == "tool" and item.tool_name:
        parts.append(item.tool_name)
    elif item.title:
        parts.append(item.title)
    if item.input_summary:
        parts.append(f"input {item.input_summary}")
    if item.output_summary:
        parts.append(f"output {item.output_summary}")
    if item.permission_decision:
        parts.append(item.permission_decision)
    if item.duration:
        parts.append(item.duration)
    if item.detail and item.detail not in parts:
        parts.append(item.detail)
    return " | ".join(parts)


def activity_kind_label(kind: str) -> str:
    labels = {
        "agent-loop": "Agent loop",
        "artifact": "Artifact",
        "finalization": "Result",
        "goal": "Goal",
        "permission": "Permission",
        "retry": "Retry",
        "tool": "Tool",
    }
    return labels.get(kind, kind.replace("-", " ").title())


def activity_chip_classes(item: ControlActivityItem) -> str:
    kind = css_safe_fragment(item.kind)
    classes = [
        "control-activity-row",
        "control-activity-chip",
        f"control-activity-{kind}",
    ]
    if item.permission_decision:
        classes.append(
            f"control-permission-{css_safe_fragment(item.permission_decision)}"
        )
    return " ".join(classes)


def css_safe_fragment(value: str) -> str:
    safe = "".join(
        character.lower() if character.isalnum() else "-"
        for character in value.strip()
    ).strip("-")
    return safe or "item"


def composer_placeholder(preferred_provider: str | None) -> str:
    if preferred_provider:
        return f"Message Raygent with {preferred_provider} or type /model"
    return "Message Raygent or type /model"


def composer_hint_text(preferred_provider: str | None) -> str:
    selected = control_model_option(preferred_provider)
    provider = selected.profile if selected.profile != "custom" else "custom"
    return (
        f"Prompt first | provider: {provider} | "
        "/model /sessions /details /abort /settings"
    )


def command_center_status_text() -> str:
    commands = ", ".join(
        f"/{action.slash_names[0]}"
        for action in control_actions()
        if action.slash_names
    )
    return f"Command center: {commands}"


def live_pulse_text(
    *,
    preferred_provider: str | None,
    repo: str | None,
    session_id: str | None,
    provider_model: str,
    status: str | None,
    permission_count: int,
    attention: ControlAttentionState | None = None,
) -> str:
    attention = attention or live_attention_state(
        status=status,
        permission_count=permission_count,
        at_live_bottom=True,
    )
    selected = control_model_option(preferred_provider)
    provider_label = selected.profile if selected.profile != "custom" else "custom"
    repo_label = Path(repo).name if repo else "no repo selected"
    session_label = session_id or "no session selected"
    model_label = provider_model or selected.default_model
    permission_label = (
        f"{permission_count} permission wait"
        if permission_count == 1
        else f"{permission_count} permission waits"
    )
    return "\n".join(
        (
            f"Live pulse: {attention.label}",
            f"Repo: {repo_label} | Session: {session_label}",
            f"Provider: {provider_label} | Model: {model_label} | {permission_label}",
        )
    )


def live_attention_state(
    *,
    status: str | None,
    permission_count: int,
    at_live_bottom: bool,
) -> ControlAttentionState:
    if permission_count:
        label = (
            "Permission wait - 1 pending"
            if permission_count == 1
            else f"Permission wait - {permission_count} pending"
        )
        return ControlAttentionState("permission", label, "Permission pending")

    status_text = (status or "").strip()
    normalized = status_text.lower()
    if "failed" in normalized or "error" in normalized:
        return ControlAttentionState(
            "failed",
            "Run failed - review required",
            "Run failed",
        )
    if "abort requested" in normalized:
        return ControlAttentionState(
            "aborted",
            "Abort requested - waiting",
            "Abort pending",
        )
    if "aborted" in normalized:
        if "closed" in normalized:
            return ControlAttentionState(
                "aborted",
                "Run aborted and closed",
                "Run aborted",
            )
        return ControlAttentionState("aborted", "Run aborted", "Run aborted")
    if "running" in normalized:
        if not at_live_bottom:
            return ControlAttentionState(
                "stale",
                "Running - jump to live",
                "Jump to live",
            )
        return ControlAttentionState("running", "Running", "Live")
    if "ready" in normalized or "complete" in normalized:
        if not at_live_bottom:
            return ControlAttentionState(
                "stale",
                "New run output - jump to live",
                "Jump to live",
            )
        return ControlAttentionState(
            "complete",
            "Run complete - ready for follow-up",
            "Live",
        )
    if not at_live_bottom:
        return ControlAttentionState(
            "stale",
            "Reviewing history - jump to live",
            "Jump to live",
        )
    return ControlAttentionState("ready", status_text or "Ready", "Live")


def model_settings_text(preferred_provider: str | None, *, note: str = "") -> str:
    selected = control_model_option(preferred_provider)
    option_lines = ", ".join(option.profile for option in control_model_options())
    lines = [
        f"Model: {selected.label} ({selected.profile})",
        f"Default model: {selected.default_model}",
        f"Provider factory: {selected.provider_import}",
        f"Credential: {selected.credential_hint}",
        f"Profiles: {option_lines}",
    ]
    if note:
        lines.append(note)
    return "\n".join(lines)


def provider_profile_choices() -> tuple[tuple[str, str], ...]:
    return tuple(
        (f"{option.label} ({option.profile})", option.profile)
        for option in control_model_options()
    )


def selected_provider_profile(preferred_provider: str | None) -> str:
    return control_model_option(preferred_provider).profile


def palette_action_label(action: str) -> str:
    if action == "event-log":
        return "Event Log"
    return action.replace("-", " ").title()


def inspector_detail(item: object) -> str:
    lines = [
        f"Type: {item.kind}",
        f"Title: {item.title}",
    ]
    if item.tool_name:
        lines.append(f"Tool: {item.tool_name}")
    if item.input_summary:
        lines.append(f"Input: {item.input_summary}")
    if item.output_summary:
        lines.append(f"Output: {item.output_summary}")
    if item.permission_decision:
        lines.append(f"Permission: {item.permission_decision}")
    if item.duration:
        lines.append(f"Duration: {item.duration}")
    if item.detail:
        lines.append(f"Detail: {item.detail}")
    return "\n".join(lines)
