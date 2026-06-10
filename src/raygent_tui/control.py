from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.domain import TimelineEvent
from raygent_tui.profiles import PROVIDER_PROFILES


@dataclass(frozen=True)
class ControlSessionRow:
    repo: str
    repo_label: str
    session_id: str
    title: str
    last_prompt: str
    status: str
    provider_model: str
    last_used: str
    updated_at: float | None
    transcript_path: Path


@dataclass(frozen=True)
class ControlRepoGroup:
    repo: str
    updated_at: float | None
    sessions: tuple[ControlSessionRow, ...]


@dataclass(frozen=True)
class ControlConversationMessage:
    role: str
    text: str
    activity: tuple[ControlActivityItem, ...] = ()


@dataclass(frozen=True)
class ControlActivityItem:
    kind: str
    title: str
    detail: str = ""
    tool_name: str | None = None
    input_summary: str = ""
    output_summary: str = ""
    permission_decision: str = ""
    duration: str = ""


@dataclass(frozen=True)
class ControlModelOption:
    profile: str
    label: str
    default_model: str
    provider_import: str
    credential_hint: str
    sdk_policy: str


@dataclass(frozen=True)
class ControlComposerCommand:
    name: str
    argument: str = ""


@dataclass(frozen=True)
class ControlSessionDetail:
    messages: tuple[ControlConversationMessage, ...] = ()
    selected_activity: ControlActivityItem | None = None
    at_live_bottom: bool = True


@dataclass(frozen=True)
class ControlUiState:
    selected_repo: str | None = None
    selected_session_id: str | None = None
    inspector_open: bool = True
    preferred_provider: str | None = None
    at_live_bottom: bool = True

    @classmethod
    def load(cls, path: str | Path | None) -> ControlUiState:
        if path is None:
            return cls()
        state_path = Path(path)
        try:
            decoded = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(decoded, dict):
            return cls()
        preferred_provider = _optional_str(decoded.get("preferred_provider"))
        if preferred_provider not in PROVIDER_PROFILES:
            preferred_provider = None
        return cls(
            selected_repo=_optional_str(decoded.get("selected_repo")),
            selected_session_id=_optional_str(decoded.get("selected_session_id")),
            inspector_open=bool(decoded.get("inspector_open", True)),
            preferred_provider=preferred_provider,
            at_live_bottom=bool(decoded.get("at_live_bottom", True)),
        )

    def save(self, path: str | Path | None) -> None:
        if path is None:
            return
        state_path = Path(path)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(
                {
                    "selected_repo": self.selected_repo,
                    "selected_session_id": self.selected_session_id,
                    "inspector_open": self.inspector_open,
                    "preferred_provider": self.preferred_provider,
                    "at_live_bottom": self.at_live_bottom,
                    },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )


def control_state_path() -> Path:
    return Path.home() / ".raygent-tui" / "control-state.json"


def control_model_options() -> tuple[ControlModelOption, ...]:
    return tuple(
        ControlModelOption(
            profile=profile.id,
            label=profile.label,
            default_model=profile.default_model or "operator supplied",
            provider_import=profile.default_provider or "operator supplied",
            credential_hint=profile.credential_hint or "operator supplied",
            sdk_policy=profile.provider_sdk_policy,
        )
        for profile in PROVIDER_PROFILES.values()
    )


def control_model_option(profile_id: str | None) -> ControlModelOption:
    options = {option.profile: option for option in control_model_options()}
    return options.get(profile_id or "custom", options["custom"])


def parse_control_composer_command(text: str) -> ControlComposerCommand | None:
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    command, _, argument = stripped[1:].partition(" ")
    return ControlComposerCommand(command.lower(), argument.strip())


def group_discovered_sessions(
    discovery: SessionDiscovery,
) -> tuple[ControlRepoGroup, ...]:
    rows = tuple(_session_row(item) for item in discovery.sessions)
    groups: dict[str, list[ControlSessionRow]] = {}
    for row in rows:
        groups.setdefault(row.repo, []).append(row)

    repo_groups = [
        ControlRepoGroup(
            repo=repo,
            updated_at=_latest_updated_at(sessions),
            sessions=tuple(sorted(sessions, key=_session_sort_key)),
        )
        for repo, sessions in groups.items()
    ]
    return tuple(sorted(repo_groups, key=_group_sort_key))


def session_detail_for_row(row: ControlSessionRow) -> ControlSessionDetail:
    try:
        session = ReplayAdapter.from_path(row.transcript_path).get_session(row.session_id)
    except (OSError, UnicodeDecodeError):
        return ControlSessionDetail(
            messages=(ControlConversationMessage("system", "Session could not be loaded."),),
            selected_activity=ControlActivityItem("error", "Session load failed"),
        )

    messages: list[ControlConversationMessage] = []
    pending_activity: list[ControlActivityItem] = []
    for event in session.timeline:
        if event.kind in ("message.user", "message.assistant"):
            if event.kind == "message.user":
                pending_activity = []
            messages.append(
                ControlConversationMessage(
                    role="user" if event.kind == "message.user" else "agent",
                    text=_event_preview(event) or event.title,
                    activity=tuple(pending_activity)
                    if event.kind == "message.assistant"
                    else (),
                )
            )
            if event.kind == "message.assistant":
                pending_activity = []
        elif event.kind == "message.system":
            messages = _append_activity(
                messages,
                ControlActivityItem("agent-loop", "System message"),
            )
        elif event.kind == "compact_boundary":
            messages = _append_activity(
                messages,
                ControlActivityItem("agent-loop", event.title, _safe_summary(event.detail)),
            )
        elif event.kind == "stream_event":
            item = _stream_activity_item(event)
            if item is not None:
                messages = _append_activity(messages, item)
        elif event.kind == "runtime.tool_progress":
            messages = _append_activity(messages, ControlActivityItem("tool", event.title))
        elif event.kind == "runtime.permission":
            messages = _append_activity(messages, ControlActivityItem("permission", event.title))
        elif event.kind == "runtime.terminal":
            messages = _append_activity(messages, ControlActivityItem("finalization", event.title))
        elif event.kind in ("content_replacement", "tombstone"):
            messages = _append_activity(messages, ControlActivityItem("retry", event.title))

    selected_activity = next(
        (
            item
            for message in reversed(messages)
            if message.role == "agent"
            for item in message.activity[:1]
        ),
        None,
    )
    return ControlSessionDetail(
        messages=tuple(messages) or (ControlConversationMessage("system", "No conversation yet."),),
        selected_activity=selected_activity,
    )


def _append_activity(
    messages: list[ControlConversationMessage],
    item: ControlActivityItem,
) -> list[ControlConversationMessage]:
    if not messages:
        return [ControlConversationMessage("agent", "Activity", activity=(item,))]
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.role == "agent":
            messages[index] = ControlConversationMessage(
                role=message.role,
                text=message.text,
                activity=(*message.activity, item),
            )
            return messages
    messages.append(ControlConversationMessage("agent", "Activity", activity=(item,)))
    return messages


def _session_row(item: DiscoveredSession) -> ControlSessionRow:
    summary = item.summary
    return ControlSessionRow(
        repo=_repo_key(summary.cwd),
        repo_label=_repo_label(summary.cwd),
        session_id=summary.id,
        title=summary.label or summary.id,
        last_prompt=_last_user_prompt(item),
        status=_session_status(item),
        provider_model=summary.mode or "unknown",
        last_used=_fmt_time(summary.updated_at),
        updated_at=summary.updated_at,
        transcript_path=item.transcript_path,
    )


def _last_user_prompt(item: DiscoveredSession) -> str:
    try:
        session = ReplayAdapter.from_path(item.transcript_path).get_session(
            item.summary.id
        )
    except (OSError, UnicodeDecodeError):
        return ""
    for event in reversed(session.timeline):
        if event.kind == "message.user":
            return _event_preview(event)
    return ""


def _event_preview(event: TimelineEvent) -> str:
    detail = event.detail.strip()
    if not detail:
        return ""
    return detail if len(detail) <= 72 else detail[:69].rstrip() + "..."


def _stream_activity_item(event: TimelineEvent) -> ControlActivityItem | None:
    title = event.title.lower()
    if "permission" in title:
        return ControlActivityItem(
            "permission",
            "Permission update",
            permission_decision=_event_field(event, "decision") or "pending",
        )
    if "tool" in title:
        tool_name = _event_field(event, "name") or _event_field(event, "tool_name")
        return ControlActivityItem(
            "tool",
            "Tool activity",
            tool_name=tool_name,
            input_summary=_safe_summary(_event_field(event, "input") or ""),
            output_summary=_safe_summary(_event_field(event, "output") or ""),
            permission_decision=_event_field(event, "permission_decision") or "",
            duration=_event_field(event, "duration") or "",
        )
    if "terminal" in title or "result" in title:
        return ControlActivityItem("finalization", "Run finalized")
    if "error" in title:
        return ControlActivityItem("error", "Runtime error")
    if "delta" in title or "content" in title or "token" in title:
        return None
    return ControlActivityItem("agent-loop", "Runtime milestone")


def _event_field(event: TimelineEvent, key: str) -> str:
    raw_event = event.debug.get("event")
    if isinstance(raw_event, dict):
        value = raw_event.get(key)
        if isinstance(value, str):
            return value
        if value is not None:
            return str(value)
    value = event.debug.get(key)
    if isinstance(value, str):
        return value
    if value is not None:
        return str(value)
    return ""


def _safe_summary(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    return value if len(value) <= 80 else value[:77].rstrip() + "..."


def _session_status(item: DiscoveredSession) -> str:
    if item.warnings:
        return "warning"
    return "replay"


def _repo_key(cwd: str | None) -> str:
    return cwd or "(unknown repo)"


def _repo_label(cwd: str | None) -> str:
    if not cwd:
        return "(unknown repo)"
    name = Path(cwd).name
    if not name or name == cwd:
        return cwd
    return f"{name} ({cwd})"


def _latest_updated_at(sessions: list[ControlSessionRow]) -> float | None:
    values = [session.updated_at for session in sessions if session.updated_at is not None]
    return max(values) if values else None


def _session_sort_key(session: ControlSessionRow) -> tuple[bool, float, str]:
    return (
        session.updated_at is None,
        -(session.updated_at or 0.0),
        session.session_id,
    )


def _group_sort_key(group: ControlRepoGroup) -> tuple[bool, float, str]:
    return (
        group.updated_at is None,
        -(group.updated_at or 0.0),
        group.repo,
    )


def _fmt_time(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
