from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.domain import OperatorSession, TimelineEvent
from raygent_tui.profiles import PROVIDER_PROFILES


ControlObjectKind = Literal[
    "repo",
    "session",
    "goal",
    "run",
    "turn",
    "message",
    "activity",
    "tool_call",
    "permission",
    "artifact",
    "model_profile",
    "runtime_event",
]


@dataclass(frozen=True)
class ControlObjectRef:
    kind: ControlObjectKind
    id: str
    label: str = ""
    parent_id: str | None = None


@dataclass(frozen=True)
class ControlRepoObject:
    ref: ControlObjectRef
    path: str
    label: str
    updated_at: float | None = None


@dataclass(frozen=True)
class ControlSessionObject:
    ref: ControlObjectRef
    repo_ref: ControlObjectRef
    session_id: str
    title: str
    status: str
    provider_model: str
    transcript_path: Path
    updated_at: float | None = None
    model_profile_ref: ControlObjectRef | None = None


@dataclass(frozen=True)
class ControlRuntimeEvent:
    ref: ControlObjectRef
    event_type: str
    title: str
    detail: str = ""
    severity: str = "info"
    created_at: float | None = None
    source_type: str = ""
    source_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ControlArtifact:
    ref: ControlObjectRef
    kind: str
    description: str = ""
    uri: str = ""
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ControlGoalSnapshot:
    ref: ControlObjectRef
    goal_id: str
    session_id: str
    status: str
    updated_at: float | None = None
    turn_count: int | None = None
    tokens_used: int | None = None
    token_budget: int | None = None
    time_used_s: float | None = None
    blocked_turn_count: int | None = None
    summary: str = ""
    events: tuple[ControlRuntimeEvent, ...] = ()
    artifacts: tuple[ControlArtifact, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ControlToolCall:
    ref: ControlObjectRef
    name: str
    input_summary: str = ""
    output_summary: str = ""
    permission_decision: str = ""
    duration: str = ""
    runtime_event_ref: ControlObjectRef | None = None


@dataclass(frozen=True)
class ControlPermission:
    ref: ControlObjectRef
    title: str
    decision: str = "pending"
    tool_name: str | None = None
    scope: str = ""
    runtime_event_ref: ControlObjectRef | None = None


@dataclass(frozen=True)
class ControlTurnObject:
    ref: ControlObjectRef
    role: str
    text: str
    message_ref: ControlObjectRef | None = None
    activity_refs: tuple[ControlObjectRef, ...] = ()


@dataclass(frozen=True)
class ControlRunObject:
    ref: ControlObjectRef
    session_ref: ControlObjectRef
    status: str
    turns: tuple[ControlTurnObject, ...] = ()
    events: tuple[ControlRuntimeEvent, ...] = ()
    goal_refs: tuple[ControlObjectRef, ...] = ()
    started_at: float | None = None
    updated_at: float | None = None


@dataclass(frozen=True)
class ControlModelProfile:
    ref: ControlObjectRef
    profile: str
    label: str
    default_model: str
    provider_import: str
    credential_hint: str
    sdk_policy: str


@dataclass(frozen=True)
class ControlObjectSpine:
    repo: ControlRepoObject | None = None
    session: ControlSessionObject | None = None
    run: ControlRunObject | None = None
    turns: tuple[ControlTurnObject, ...] = ()
    activities: tuple[ControlActivityItem, ...] = ()
    tool_calls: tuple[ControlToolCall, ...] = ()
    permissions: tuple[ControlPermission, ...] = ()
    goals: tuple[ControlGoalSnapshot, ...] = ()
    artifacts: tuple[ControlArtifact, ...] = ()
    events: tuple[ControlRuntimeEvent, ...] = ()
    model_profiles: tuple[ControlModelProfile, ...] = ()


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
    object_ref: ControlObjectRef | None = None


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
    object_ref: ControlObjectRef | None = None
    runtime_event: ControlRuntimeEvent | None = None
    tool_call: ControlToolCall | None = None
    permission: ControlPermission | None = None
    goal: ControlGoalSnapshot | None = None
    artifact: ControlArtifact | None = None
    artifacts: tuple[ControlArtifact, ...] = ()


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
class ControlAction:
    id: str
    label: str
    description: str
    slash_names: tuple[str, ...] = ()
    object_kinds: tuple[ControlObjectKind, ...] = ()
    staged: bool = False


@dataclass(frozen=True)
class ControlSessionDetail:
    messages: tuple[ControlConversationMessage, ...] = ()
    selected_activity: ControlActivityItem | None = None
    at_live_bottom: bool = True
    spine: ControlObjectSpine = field(default_factory=ControlObjectSpine)


@dataclass(frozen=True)
class ControlInspectorDetail:
    section: Literal["events", "agent-loop", "permissions", "goals"]
    text: str
    object_ref: ControlObjectRef | None = None


@dataclass(frozen=True)
class ControlUiState:
    selected_repo: str | None = None
    selected_session_id: str | None = None
    inspector_open: bool = False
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
            inspector_open=bool(decoded.get("inspector_open", False)),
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
            profile=profile.profile,
            label=profile.label,
            default_model=profile.default_model,
            provider_import=profile.provider_import,
            credential_hint=profile.credential_hint,
            sdk_policy=profile.sdk_policy,
        )
        for profile in control_model_profiles()
    )


def control_model_profiles() -> tuple[ControlModelProfile, ...]:
    return tuple(
        ControlModelProfile(
            ref=ControlObjectRef(
                "model_profile",
                f"model-profile:{profile.id}",
                profile.label,
            ),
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


def control_actions() -> tuple[ControlAction, ...]:
    return _CONTROL_ACTIONS


def control_action_for_id(action_id: str) -> ControlAction | None:
    return _CONTROL_ACTIONS_BY_ID.get(action_id)


def control_action_for_command(command_name: str) -> ControlAction | None:
    return _CONTROL_ACTIONS_BY_COMMAND.get(command_name.lower())


def control_action_status(
    action: ControlAction,
    *,
    selected_ref: ControlObjectRef | None,
) -> str:
    if action.id == "sessions":
        return "Sessions are available in the left rail."
    if action.id == "search":
        return "Search is not available yet."
    if action.id == "export":
        if selected_ref is None:
            return "Select a session, run, goal, or artifact before exporting."
        if selected_ref.kind == "artifact":
            return (
                "Export available: use `raygent-tui export <transcript.jsonl> "
                f"--artifact-id {selected_ref.id}` for a safe JSON summary."
            )
        if selected_ref.kind in {"session", "run", "goal"}:
            return (
                "Export available: use `raygent-tui export <transcript.jsonl>` "
                "for a safe session JSON summary."
            )
        return "Select a session, run, goal, or artifact before exporting."
    if action.id == "abort":
        return "No active live Raygent run to abort."
    if action.id == "goal":
        if selected_ref is not None and selected_ref.kind == "goal":
            return (
                "Goal actions staged: no attached Raygent GoalRuntime handle is "
                "available to the TUI."
            )
        return "Select a goal object before running goal actions."
    if action.object_kinds and (
        selected_ref is None or selected_ref.kind not in action.object_kinds
    ):
        return f"Select a supported object before running {action.label}."
    return f"Selected command: {action.label}"


def control_goal_snapshot_from_event(
    event_data: Mapping[str, object],
    *,
    runtime_event: ControlRuntimeEvent | None = None,
) -> ControlGoalSnapshot | None:
    event_type = _optional_str(event_data.get("type")) or ""
    if not _is_goal_event_type(event_type):
        return None

    data = _mapping_value(event_data.get("data"))
    goal_id = _optional_str(event_data.get("goal_id")) or _optional_str(
        data.get("goal_id")
    )
    session_id = _optional_str(event_data.get("session_id")) or _optional_str(
        data.get("session_id")
    )
    if not goal_id or not session_id:
        return None

    status = (
        _optional_str(event_data.get("status"))
        or _optional_str(data.get("status"))
        or "active"
    )
    metadata = {
        **_safe_goal_metadata(data),
        **_safe_goal_metadata(
            {
                "event_type": event_type,
                "sequence": event_data.get("sequence"),
                "version": event_data.get("version"),
            }
        ),
    }
    artifacts = _goal_artifacts_from_payload(data.get("artifacts"), goal_id=goal_id)
    return ControlGoalSnapshot(
        ref=ControlObjectRef("goal", goal_id, f"Goal {goal_id}"),
        goal_id=goal_id,
        session_id=session_id,
        status=status,
        updated_at=_optional_float(event_data.get("created_at")),
        turn_count=_optional_int(data.get("turn_count")),
        tokens_used=_optional_int(data.get("tokens_used")),
        token_budget=_optional_int(data.get("token_budget")),
        time_used_s=_optional_float(data.get("time_used_s")),
        blocked_turn_count=_optional_int(data.get("blocked_turn_count")),
        events=(runtime_event,) if runtime_event is not None else (),
        artifacts=artifacts,
        metadata=metadata,
    )


def control_messages_from_spine(
    spine: ControlObjectSpine,
) -> tuple[ControlConversationMessage, ...]:
    activities_by_id = {
        item.object_ref.id: item
        for item in spine.activities
        if item.object_ref is not None
    }
    messages: list[ControlConversationMessage] = []
    for turn in spine.turns:
        activities = tuple(
            activities_by_id[activity_ref.id]
            for activity_ref in turn.activity_refs
            if activity_ref.id in activities_by_id
        )
        messages.append(
            ControlConversationMessage(
                role=turn.role,
                text=turn.text,
                activity=activities,
                object_ref=turn.message_ref,
            )
        )
    return tuple(messages) or (
        ControlConversationMessage("system", "No conversation yet."),
    )


def control_inspector_detail_for_activity(
    spine: ControlObjectSpine,
    activity: ControlActivityItem,
) -> ControlInspectorDetail:
    ref = activity.object_ref
    if ref is None:
        return ControlInspectorDetail(
            section=_section_for_activity(activity),
            text=_activity_inspector_text(activity),
        )
    return control_inspector_detail_for_ref(
        spine,
        ref,
        fallback_activity=activity,
    )


def control_inspector_detail_for_ref(
    spine: ControlObjectSpine,
    ref: ControlObjectRef,
    *,
    fallback_activity: ControlActivityItem | None = None,
) -> ControlInspectorDetail:
    section = _section_for_ref(ref, fallback_activity=fallback_activity)
    text = _object_inspector_text(spine, ref, fallback_activity=fallback_activity)
    return ControlInspectorDetail(section=section, text=text, object_ref=ref)


def control_export_session_summary(
    row: ControlSessionRow,
    session: OperatorSession,
) -> dict[str, object]:
    """Build a safe, machine-readable summary for a replay session export."""

    detail = control_session_detail_from_operator_session(row, session)
    spine = detail.spine
    summary = session.summary
    run = spine.run
    return {
        "schema": "raygent_tui.session_export.v1",
        "type": "session",
        "session": {
            "id": summary.id,
            "label": summary.label,
            "source": summary.source,
            "cwd": summary.cwd,
            "mode": summary.mode,
            "started_at": summary.started_at,
            "updated_at": summary.updated_at,
            "transcript_path": str(row.transcript_path),
            "status": spine.session.status if spine.session is not None else row.status,
        },
        "run": {
            "id": run.ref.id if run is not None else None,
            "status": run.status if run is not None else row.status,
            "turns": len(run.turns) if run is not None else 0,
            "events": len(run.events) if run is not None else len(session.timeline),
            "goals": len(run.goal_refs) if run is not None else 0,
        },
        "counts": {
            "messages": summary.message_count,
            "compact_boundaries": summary.compact_boundary_count,
            "stream_events": summary.stream_event_count,
            "content_replacements": summary.content_replacement_count,
            "tombstones": summary.tombstone_count,
            "warnings": summary.warning_count,
            "artifacts": len(spine.artifacts),
        },
        "artifacts": [
            control_export_artifact_summary(artifact) for artifact in spine.artifacts
        ],
        "warnings": list(session.warnings),
    }


def control_export_artifact_from_session(
    row: ControlSessionRow,
    session: OperatorSession,
    artifact_id: str,
) -> dict[str, object] | None:
    """Return one safe artifact export from a replay session, if present."""

    detail = control_session_detail_from_operator_session(row, session)
    artifact = next(
        (item for item in detail.spine.artifacts if item.ref.id == artifact_id),
        None,
    )
    if artifact is None:
        return None
    return {
        "schema": "raygent_tui.artifact_export.v1",
        "type": "artifact",
        "session": {
            "id": session.summary.id,
            "transcript_path": str(row.transcript_path),
        },
        "artifact": control_export_artifact_summary(artifact),
    }


def control_export_artifact_summary(artifact: ControlArtifact) -> dict[str, object]:
    return {
        "id": artifact.ref.id,
        "label": artifact.ref.label,
        "kind": artifact.kind,
        "description": artifact.description,
        "uri": artifact.uri,
        "owner_id": artifact.ref.parent_id,
        "metadata": dict(artifact.metadata),
    }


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
        spine = _control_spine_for_row(
            row,
            messages=(ControlConversationMessage("system", "Session could not be loaded."),),
            runtime_events=(),
            activities=(),
            tool_calls=(),
            permissions=(),
            goals=(),
            artifacts=(),
        )
        return ControlSessionDetail(
            messages=(ControlConversationMessage("system", "Session could not be loaded."),),
            selected_activity=ControlActivityItem("error", "Session load failed"),
            spine=spine,
        )
    return control_session_detail_from_operator_session(row, session)


def control_session_detail_from_operator_session(
    row: ControlSessionRow,
    session: OperatorSession,
    *,
    prompt: str | None = None,
    prompts: tuple[str, ...] = (),
) -> ControlSessionDetail:
    """Build a control-console read model from an in-memory operator session."""

    messages: list[ControlConversationMessage] = []
    runtime_events: list[ControlRuntimeEvent] = []
    activities: list[ControlActivityItem] = []
    tool_calls: list[ControlToolCall] = []
    permissions: list[ControlPermission] = []
    goals_by_id: dict[str, ControlGoalSnapshot] = {}
    artifacts_by_id: dict[str, ControlArtifact] = {}
    injected_prompts = tuple(prompts) or ((prompt,) if prompt else ())
    prompt_index = 0
    for event in session.timeline:
        runtime_event = _runtime_event_from_timeline_event(event)
        runtime_events.append(runtime_event)
        if event.kind == "message.user":
            messages.append(
                ControlConversationMessage(
                    role="user",
                    text=_event_preview(event) or event.title,
                    object_ref=ControlObjectRef(
                        "message",
                        event.id,
                        event.title,
                    ),
                )
            )
            prompt_index += 1
        elif event.kind == "message.assistant":
            if prompt_index < len(injected_prompts):
                messages.append(
                    _injected_prompt_message(
                        row.session_id,
                        prompt_index,
                        injected_prompts[prompt_index],
                    )
                )
                prompt_index += 1
            messages.append(
                ControlConversationMessage(
                    role="agent",
                    text=_event_preview(event) or event.title,
                    object_ref=ControlObjectRef(
                        "message",
                        event.id,
                        event.title,
                    ),
                )
            )
        elif event.kind == "message.system":
            item = ControlActivityItem(
                "agent-loop",
                "System message",
                object_ref=_activity_ref(event, "agent-loop"),
                runtime_event=runtime_event,
            )
            messages = _append_activity(messages, item)
            activities.append(item)
        elif event.kind == "compact_boundary":
            item = ControlActivityItem(
                "agent-loop",
                event.title,
                _safe_summary(event.detail),
                object_ref=_activity_ref(event, "agent-loop"),
                runtime_event=runtime_event,
            )
            messages = _append_activity(messages, item)
            activities.append(item)
        elif event.kind == "stream_event":
            item = _stream_activity_item(event, runtime_event=runtime_event)
            if item is not None:
                messages = _append_activity(messages, item)
                _collect_activity_objects(
                    item,
                    activities=activities,
                    tool_calls=tool_calls,
                    permissions=permissions,
                    goals_by_id=goals_by_id,
                    artifacts_by_id=artifacts_by_id,
                )
        elif event.kind == "runtime.tool_progress":
            item = _tool_activity_item(event, runtime_event=runtime_event)
            messages = _append_activity(messages, item)
            _collect_activity_objects(
                item,
                activities=activities,
                tool_calls=tool_calls,
                permissions=permissions,
                goals_by_id=goals_by_id,
                artifacts_by_id=artifacts_by_id,
            )
        elif event.kind == "runtime.permission":
            item = _permission_activity_item(event, runtime_event=runtime_event)
            messages = _append_activity(messages, item)
            _collect_activity_objects(
                item,
                activities=activities,
                tool_calls=tool_calls,
                permissions=permissions,
                goals_by_id=goals_by_id,
                artifacts_by_id=artifacts_by_id,
            )
        elif event.kind == "runtime.terminal":
            item = ControlActivityItem(
                "finalization",
                event.title,
                object_ref=_activity_ref(event, "finalization"),
                runtime_event=runtime_event,
            )
            messages = _append_activity(messages, item)
            activities.append(item)
        elif event.kind in ("content_replacement", "tombstone"):
            item = ControlActivityItem(
                "retry",
                event.title,
                object_ref=_activity_ref(event, "retry"),
                runtime_event=runtime_event,
            )
            messages = _append_activity(messages, item)
            activities.append(item)

    while prompt_index < len(injected_prompts):
        messages.append(
            _injected_prompt_message(
                row.session_id,
                prompt_index,
                injected_prompts[prompt_index],
            )
        )
        prompt_index += 1

    normalized_messages = tuple(messages) or (
        ControlConversationMessage("system", "No conversation yet."),
    )
    spine = _control_spine_for_row(
        row,
        messages=normalized_messages,
        runtime_events=tuple(runtime_events),
        activities=tuple(activities),
        tool_calls=tuple(tool_calls),
        permissions=tuple(permissions),
        goals=tuple(goals_by_id.values()),
        artifacts=tuple(artifacts_by_id.values()),
    )
    rendered_messages = control_messages_from_spine(spine)
    selected_activity = _selected_activity_from_messages(rendered_messages)
    return ControlSessionDetail(
        messages=rendered_messages,
        selected_activity=selected_activity,
        spine=spine,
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
                object_ref=message.object_ref,
            )
            return messages
    messages.append(ControlConversationMessage("agent", "Activity", activity=(item,)))
    return messages


def _injected_prompt_message(
    session_id: str,
    prompt_index: int,
    prompt: str,
) -> ControlConversationMessage:
    return ControlConversationMessage(
        role="user",
        text=prompt,
        object_ref=ControlObjectRef(
            "message",
            f"{session_id}:prompt:{prompt_index + 1}",
            "Prompt",
        ),
    )


def _selected_activity_from_messages(
    messages: tuple[ControlConversationMessage, ...],
) -> ControlActivityItem | None:
    return next(
        (
            item
            for message in reversed(messages)
            if message.role == "agent"
            for item in message.activity[:1]
        ),
        None,
    )


def _control_spine_for_row(
    row: ControlSessionRow,
    *,
    messages: tuple[ControlConversationMessage, ...],
    runtime_events: tuple[ControlRuntimeEvent, ...],
    activities: tuple[ControlActivityItem, ...],
    tool_calls: tuple[ControlToolCall, ...],
    permissions: tuple[ControlPermission, ...],
    goals: tuple[ControlGoalSnapshot, ...],
    artifacts: tuple[ControlArtifact, ...],
) -> ControlObjectSpine:
    repo = ControlRepoObject(
        ref=ControlObjectRef("repo", row.repo, row.repo_label or row.repo),
        path=row.repo,
        label=row.repo_label,
        updated_at=row.updated_at,
    )
    model_profile_ref = _model_profile_ref_for(row.provider_model)
    session = ControlSessionObject(
        ref=ControlObjectRef(
            "session",
            row.session_id,
            row.title,
            parent_id=repo.ref.id,
        ),
        repo_ref=repo.ref,
        session_id=row.session_id,
        title=row.title,
        status=row.status,
        provider_model=row.provider_model,
        transcript_path=row.transcript_path,
        updated_at=row.updated_at,
        model_profile_ref=model_profile_ref,
    )
    turns = _turns_from_messages(row.session_id, messages)
    run = ControlRunObject(
        ref=ControlObjectRef(
            "run",
            f"{row.session_id}:run",
            row.title,
            parent_id=session.ref.id,
        ),
        session_ref=session.ref,
        status=row.status,
        turns=turns,
        events=runtime_events,
        goal_refs=tuple(goal.ref for goal in goals),
        started_at=_first_created_at(runtime_events),
        updated_at=row.updated_at,
    )
    return ControlObjectSpine(
        repo=repo,
        session=session,
        run=run,
        turns=turns,
        activities=activities,
        tool_calls=tool_calls,
        permissions=permissions,
        goals=goals,
        artifacts=artifacts,
        events=runtime_events,
        model_profiles=control_model_profiles(),
    )


def _turns_from_messages(
    session_id: str,
    messages: tuple[ControlConversationMessage, ...],
) -> tuple[ControlTurnObject, ...]:
    turns: list[ControlTurnObject] = []
    for index, message in enumerate(messages, start=1):
        activity_refs = tuple(
            item.object_ref for item in message.activity if item.object_ref is not None
        )
        turns.append(
            ControlTurnObject(
                ref=ControlObjectRef(
                    "turn",
                    f"{session_id}:turn:{index}",
                    message.role,
                    parent_id=session_id,
                ),
                role=message.role,
                text=message.text,
                message_ref=message.object_ref,
                activity_refs=activity_refs,
            )
        )
    return tuple(turns)


def _runtime_event_from_timeline_event(event: TimelineEvent) -> ControlRuntimeEvent:
    event_type = _event_field(event, "type") if event.kind == "stream_event" else ""
    event_type = event_type or event.kind
    metadata = _safe_runtime_metadata(event)
    if event.kind == "stream_event":
        metadata = {**metadata, "stream_type": event_type}
    return ControlRuntimeEvent(
        ref=ControlObjectRef(
            "runtime_event",
            event.id,
            event.title,
        ),
        event_type=event_type,
        title=event.title,
        detail=_safe_summary(event.detail),
        severity=event.severity,
        created_at=event.created_at,
        source_type=event.source_type,
        source_id=event.source_id,
        metadata=metadata,
    )


def _activity_ref(event: TimelineEvent, kind: str) -> ControlObjectRef:
    return ControlObjectRef(
        "activity",
        f"{event.id}:activity:{kind}",
        event.title,
        parent_id=event.id,
    )


def _tool_activity_item(
    event: TimelineEvent,
    *,
    runtime_event: ControlRuntimeEvent,
) -> ControlActivityItem:
    tool_name = _event_field(event, "name") or _event_field(event, "tool_name")
    tool_call = ControlToolCall(
        ref=ControlObjectRef(
            "tool_call",
            f"{event.id}:tool",
            tool_name or "Tool activity",
            parent_id=runtime_event.ref.id,
        ),
        name=tool_name or "tool",
        input_summary=_safe_summary(_redacted_event_field(event, "input") or ""),
        output_summary=_safe_summary(_redacted_event_field(event, "output") or ""),
        permission_decision=_event_field(event, "permission_decision") or "",
        duration=_event_field(event, "duration") or "",
        runtime_event_ref=runtime_event.ref,
    )
    return ControlActivityItem(
        "tool",
        "Tool activity",
        tool_name=tool_name,
        input_summary=tool_call.input_summary,
        output_summary=tool_call.output_summary,
        permission_decision=tool_call.permission_decision,
        duration=tool_call.duration,
        object_ref=tool_call.ref,
        runtime_event=runtime_event,
        tool_call=tool_call,
    )


def _permission_activity_item(
    event: TimelineEvent,
    *,
    runtime_event: ControlRuntimeEvent,
) -> ControlActivityItem:
    decision = _permission_decision_state(event)
    tool_name = _event_field(event, "tool_name") or _event_field(event, "name")
    permission = ControlPermission(
        ref=ControlObjectRef(
            "permission",
            f"{event.id}:permission",
            event.title,
            parent_id=runtime_event.ref.id,
        ),
        title="Permission update",
        decision=decision,
        tool_name=tool_name or None,
        scope=_redacted_event_field(event, "scope") or "",
        runtime_event_ref=runtime_event.ref,
    )
    return ControlActivityItem(
        "permission",
        "Permission update",
        tool_name=permission.tool_name,
        permission_decision=permission.decision,
        object_ref=permission.ref,
        runtime_event=runtime_event,
        permission=permission,
    )


def _collect_activity_objects(
    item: ControlActivityItem,
    *,
    activities: list[ControlActivityItem],
    tool_calls: list[ControlToolCall],
    permissions: list[ControlPermission],
    goals_by_id: dict[str, ControlGoalSnapshot],
    artifacts_by_id: dict[str, ControlArtifact],
) -> None:
    activities.append(item)
    if item.tool_call is not None:
        tool_calls.append(item.tool_call)
    if item.permission is not None:
        permissions.append(item.permission)
    if item.goal is not None:
        goals_by_id[item.goal.goal_id] = _merge_goal_snapshot(
            goals_by_id.get(item.goal.goal_id),
            item.goal,
        )
        for artifact in item.goal.artifacts:
            artifacts_by_id[artifact.ref.id] = artifact
    if item.artifact is not None:
        artifacts_by_id[item.artifact.ref.id] = item.artifact
    for artifact in item.artifacts:
        artifacts_by_id[artifact.ref.id] = artifact


def _section_for_activity(
    activity: ControlActivityItem,
) -> Literal["events", "agent-loop", "permissions", "goals"]:
    if activity.kind == "goal":
        return "goals"
    if activity.kind == "permission":
        return "permissions"
    if activity.kind == "agent-loop":
        return "agent-loop"
    return "events"


def _section_for_ref(
    ref: ControlObjectRef,
    *,
    fallback_activity: ControlActivityItem | None = None,
) -> Literal["events", "agent-loop", "permissions", "goals"]:
    if ref.kind == "goal":
        return "goals"
    if ref.kind == "permission":
        return "permissions"
    if fallback_activity is not None:
        return _section_for_activity(fallback_activity)
    if ref.kind == "activity":
        return "agent-loop"
    return "events"


def _object_inspector_text(
    spine: ControlObjectSpine,
    ref: ControlObjectRef,
    *,
    fallback_activity: ControlActivityItem | None = None,
) -> str:
    if ref.kind == "repo" and spine.repo is not None and spine.repo.ref.id == ref.id:
        return "\n".join(
            (
                "Type: repo",
                f"Path: {spine.repo.path}",
                f"Label: {spine.repo.label}",
                f"Updated: {_fmt_time(spine.repo.updated_at)}",
            )
        )
    if (
        ref.kind == "session"
        and spine.session is not None
        and spine.session.ref.id == ref.id
    ):
        return "\n".join(
            (
                "Type: session",
                f"Title: {spine.session.title}",
                f"Session: {spine.session.session_id}",
                f"Status: {spine.session.status}",
                f"Model: {spine.session.provider_model}",
                f"Transcript: {spine.session.transcript_path}",
            )
        )
    if ref.kind == "run" and spine.run is not None and spine.run.ref.id == ref.id:
        return "\n".join(
            (
                "Type: run",
                f"Status: {spine.run.status}",
                f"Turns: {len(spine.run.turns)}",
                f"Events: {len(spine.run.events)}",
                f"Goals: {len(spine.run.goal_refs)}",
            )
        )
    if ref.kind == "turn":
        turn = _find_by_ref(spine.turns, ref)
        if turn is not None:
            return "\n".join(
                (
                    "Type: turn",
                    f"Role: {turn.role}",
                    f"Text: {turn.text}",
                    f"Activities: {len(turn.activity_refs)}",
                )
            )
    if ref.kind == "message":
        turn = next(
            (item for item in spine.turns if item.message_ref == ref),
            None,
        )
        if turn is not None:
            return "\n".join(
                (
                    "Type: message",
                    f"Role: {turn.role}",
                    f"Text: {turn.text}",
                    f"Activities: {len(turn.activity_refs)}",
                )
            )
    if ref.kind == "activity" and fallback_activity is not None:
        return _activity_inspector_text(fallback_activity)
    if ref.kind == "tool_call":
        tool_call = _find_by_ref(spine.tool_calls, ref)
        if tool_call is not None:
            return _tool_call_inspector_text(tool_call, fallback_activity)
    if ref.kind == "permission":
        permission = _find_by_ref(spine.permissions, ref)
        if permission is not None:
            return _permission_inspector_text(permission, fallback_activity)
    if ref.kind == "goal":
        goal = _find_by_ref(spine.goals, ref)
        if goal is not None:
            return _goal_inspector_text(goal)
    if ref.kind == "artifact":
        artifact = _find_by_ref(spine.artifacts, ref)
        if artifact is not None:
            return _artifact_inspector_text(artifact)
    if ref.kind == "runtime_event":
        runtime_event = _find_by_ref(spine.events, ref)
        if runtime_event is not None:
            return _runtime_event_inspector_text(runtime_event)
    if ref.kind == "model_profile":
        profile = _find_by_ref(spine.model_profiles, ref)
        if profile is not None:
            return "\n".join(
                (
                    "Type: model_profile",
                    f"Profile: {profile.profile}",
                    f"Label: {profile.label}",
                    f"Default model: {profile.default_model}",
                    f"Provider factory: {profile.provider_import}",
                    f"Credential: {profile.credential_hint}",
                    f"SDK policy: {profile.sdk_policy}",
                )
            )
    if fallback_activity is not None:
        return _activity_inspector_text(fallback_activity)
    return "\n".join((f"Type: {ref.kind}", f"Title: {ref.label or ref.id}"))


def _activity_inspector_text(item: ControlActivityItem) -> str:
    lines = [
        f"Type: {item.kind}",
        f"Title: {item.title}",
    ]
    if item.object_ref is not None:
        lines.append(f"Object: {item.object_ref.kind}")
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


def _tool_call_inspector_text(
    tool_call: ControlToolCall,
    fallback_activity: ControlActivityItem | None,
) -> str:
    lines = [
        f"Type: {fallback_activity.kind if fallback_activity else 'tool_call'}",
        "Object: tool_call",
        f"Tool: {tool_call.name}",
    ]
    if tool_call.input_summary:
        lines.append(f"Input: {tool_call.input_summary}")
    if tool_call.output_summary:
        lines.append(f"Output: {tool_call.output_summary}")
    if tool_call.permission_decision:
        lines.append(f"Permission: {tool_call.permission_decision}")
    if tool_call.duration:
        lines.append(f"Duration: {tool_call.duration}")
    return "\n".join(lines)


def _permission_inspector_text(
    permission: ControlPermission,
    fallback_activity: ControlActivityItem | None,
) -> str:
    lines = [
        f"Type: {fallback_activity.kind if fallback_activity else 'permission'}",
        "Object: permission",
        f"Title: {permission.title}",
        f"Permission: {permission.decision}",
    ]
    if permission.tool_name:
        lines.append(f"Tool: {permission.tool_name}")
    if permission.scope:
        lines.append(f"Scope: {permission.scope}")
    return "\n".join(lines)


def _goal_inspector_text(goal: ControlGoalSnapshot) -> str:
    lines = [
        "Type: goal",
        f"Goal: {goal.goal_id}",
        f"Status: {goal.status}",
        f"Session: {goal.session_id}",
        f"Continuation: {_goal_continuation_label(goal.status)}",
        f"Terminal: {_goal_terminal_label(goal.status)}",
    ]
    if goal.turn_count is not None:
        lines.append(f"Turns: {goal.turn_count}")
    if goal.tokens_used is not None or goal.token_budget is not None:
        lines.append(
            "Token budget: "
            f"{_fmt_count(goal.tokens_used)} / {_fmt_count(goal.token_budget)}"
        )
    if goal.time_used_s is not None:
        lines.append(f"Time used: {goal.time_used_s}")
    if goal.blocked_turn_count is not None:
        lines.append(f"Blocked turns: {goal.blocked_turn_count}")
    lines.append(f"Events: {len(goal.events)}")
    lines.append(f"Artifacts: {len(goal.artifacts)}")
    if goal.events:
        latest = goal.events[-1]
        lines.append(f"Latest event: {latest.event_type or latest.title}")
    if goal.artifacts:
        lines.append(
            "Artifact refs: "
            + ", ".join(artifact.ref.id for artifact in goal.artifacts[:3])
        )
    lines.append(
        "Actions: status only; pause/resume/cancel disabled until an attached "
        "Raygent GoalRuntime handle is available."
    )
    if goal.metadata:
        lines.append("Metadata: " + _metadata_summary(goal.metadata))
    return "\n".join(lines)


def _goal_continuation_label(status: str) -> str:
    normalized = status.strip().lower()
    if normalized == "active":
        return "can continue"
    if normalized in {"paused", "blocked"}:
        return "resume available through Raygent GoalRuntime only"
    if normalized in {"usage_limited", "budget_limited"}:
        return "stopped by usage or budget policy"
    return "not continuing"


def _goal_terminal_label(status: str) -> str:
    normalized = status.strip().lower()
    return (
        "yes"
        if normalized in {"complete", "cancelled", "failed", "budget_limited"}
        else "no"
    )


def _fmt_count(value: int | None) -> str:
    return str(value) if value is not None else "-"


def _artifact_inspector_text(artifact: ControlArtifact) -> str:
    lines = [
        "Type: artifact",
        f"Artifact: {artifact.ref.id}",
        f"Kind: {artifact.kind}",
    ]
    if artifact.ref.parent_id:
        lines.append(f"Owner: {artifact.ref.parent_id}")
    if artifact.description:
        lines.append(f"Description: {artifact.description}")
    if artifact.uri:
        lines.append(f"URI: {artifact.uri}")
    status = _artifact_metadata_text(artifact, "status")
    if status:
        lines.append(f"Status: {status}")
    path = _artifact_metadata_text(artifact, "path")
    if path:
        lines.append(f"Path: {path}")
    output_file = _artifact_metadata_text(artifact, "output_file")
    if output_file:
        lines.append(f"Output file: {output_file}")
    result_line = _artifact_result_line(artifact)
    if result_line:
        lines.append(result_line)
    metadata = _artifact_display_metadata(artifact)
    if metadata:
        lines.append("Metadata: " + _metadata_summary(metadata))
    return "\n".join(lines)


def _artifact_metadata_text(artifact: ControlArtifact, key: str) -> str:
    value = artifact.metadata.get(key)
    return str(value) if value is not None else ""


def _artifact_result_line(artifact: ControlArtifact) -> str:
    kind = artifact.kind.strip().lower()
    if kind == "diff":
        additions = _artifact_metadata_text(artifact, "additions")
        deletions = _artifact_metadata_text(artifact, "deletions")
        files = _artifact_metadata_text(artifact, "file_count")
        parts = []
        if additions:
            parts.append(f"+{additions}")
        if deletions:
            parts.append(f"-{deletions}")
        if files:
            parts.append(f"{files} files")
        return "Diff: " + ", ".join(parts) if parts else ""
    if kind == "test_result":
        parts = [
            part
            for part in (
                _artifact_count_part(artifact, "passed"),
                _artifact_count_part(artifact, "failed"),
                _artifact_count_part(artifact, "skipped"),
                _artifact_count_part(artifact, "total"),
            )
            if part
        ]
        return "Tests: " + ", ".join(parts) if parts else ""
    if kind == "lint_result":
        parts = [
            part
            for part in (
                _artifact_count_part(artifact, "errors"),
                _artifact_count_part(artifact, "warnings"),
                _artifact_count_part(artifact, "warning_count"),
            )
            if part
        ]
        return "Lint: " + ", ".join(parts) if parts else ""
    return ""


def _artifact_count_part(artifact: ControlArtifact, key: str) -> str:
    value = artifact.metadata.get(key)
    return f"{key}={value}" if value is not None else ""


def _artifact_display_metadata(artifact: ControlArtifact) -> Mapping[str, object]:
    promoted = {
        "additions",
        "deletions",
        "errors",
        "failed",
        "file_count",
        "output_file",
        "passed",
        "path",
        "skipped",
        "status",
        "total",
        "warning_count",
        "warnings",
    }
    return {
        key: value
        for key, value in artifact.metadata.items()
        if key not in promoted
    }


def _runtime_event_inspector_text(runtime_event: ControlRuntimeEvent) -> str:
    lines = [
        "Type: runtime_event",
        f"Event: {runtime_event.event_type}",
        f"Title: {runtime_event.title}",
        f"Severity: {runtime_event.severity}",
    ]
    if runtime_event.detail:
        lines.append(f"Detail: {runtime_event.detail}")
    if runtime_event.metadata:
        lines.append("Metadata: " + _metadata_summary(runtime_event.metadata))
    return "\n".join(lines)


def _metadata_summary(metadata: Mapping[str, object]) -> str:
    parts = [
        f"{key}={value}"
        for key, value in sorted(metadata.items())
        if value is not None
    ]
    return ", ".join(parts) if parts else "(empty)"


def _find_by_ref(items: tuple[Any, ...], ref: ControlObjectRef) -> Any | None:
    return next(
        (item for item in items if getattr(item, "ref", None) == ref),
        None,
    )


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


def _stream_activity_item(
    event: TimelineEvent,
    *,
    runtime_event: ControlRuntimeEvent,
) -> ControlActivityItem | None:
    stream_type = _event_field(event, "type").lower()
    title = event.title.lower()
    if _is_goal_event_type(stream_type):
        goal = control_goal_snapshot_from_event(
            _raw_stream_event(event),
            runtime_event=runtime_event,
        )
        if goal is None:
            return ControlActivityItem(
                "agent-loop",
                "Goal event",
                object_ref=_activity_ref(event, "goal"),
                runtime_event=runtime_event,
            )
        return ControlActivityItem(
            "goal",
            "Goal update",
            f"{goal.status} | {goal.goal_id}",
            object_ref=goal.ref,
            runtime_event=runtime_event,
            goal=goal,
        )
    artifacts = _artifacts_from_timeline_event(event, runtime_event=runtime_event)
    if artifacts:
        artifact = artifacts[0]
        return ControlActivityItem(
            "artifact",
            "Artifact update",
            _artifact_activity_detail(artifact),
            object_ref=artifact.ref,
            runtime_event=runtime_event,
            artifact=artifact,
            artifacts=artifacts,
        )
    if "permission" in stream_type or "permission" in title:
        return _permission_activity_item(event, runtime_event=runtime_event)
    if "tool" in stream_type or "tool" in title:
        return _tool_activity_item(event, runtime_event=runtime_event)
    if "terminal" in title or "result" in title:
        return ControlActivityItem(
            "finalization",
            "Run finalized",
            object_ref=_activity_ref(event, "finalization"),
            runtime_event=runtime_event,
        )
    if "error" in title:
        return ControlActivityItem(
            "error",
            "Runtime error",
            object_ref=_activity_ref(event, "error"),
            runtime_event=runtime_event,
        )
    if "delta" in title or "content" in title or "token" in title:
        return None
    return ControlActivityItem(
        "agent-loop",
        "Runtime milestone",
        object_ref=_activity_ref(event, "agent-loop"),
        runtime_event=runtime_event,
    )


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


def _redacted_event_field(event: TimelineEvent, key: str) -> str:
    raw_event = event.debug.get("event")
    if isinstance(raw_event, dict) and key in raw_event:
        return _redacted_value_summary(raw_event.get(key))
    if key in event.debug:
        return _redacted_value_summary(event.debug.get(key))
    decision = event.debug.get("decision")
    if isinstance(decision, Mapping) and key in decision:
        return _redacted_value_summary(decision.get(key))
    return ""


def _permission_decision_state(event: TimelineEvent) -> str:
    decision = event.debug.get("decision")
    if isinstance(decision, Mapping):
        state = decision.get("state")
        if isinstance(state, str) and state:
            return state
    direct = _event_field(event, "decision")
    if direct:
        return direct
    if event.source_type == "permission.request":
        return "pending"
    if event.source_type == "permission.decision":
        title = event.title.lower()
        if "denied" in title:
            return "denied"
        if "allowed" in title:
            return "allowed"
        if "resolved" in title:
            return "resolved"
    return "pending"


def _redacted_value_summary(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        keys = ", ".join(str(key) for key in sorted(value.keys(), key=str)[:5])
        suffix = ", ..." if len(value) > 5 else ""
        return f"[mapping: {keys}{suffix}]" if keys else "[mapping]"
    if isinstance(value, (list, tuple)):
        suffix = "s" if len(value) != 1 else ""
        return f"[sequence: {len(value)} item{suffix}]"
    if value is None:
        return ""
    return str(value)


_CONTROL_ACTIONS: tuple[ControlAction, ...] = (
    ControlAction(
        "model",
        "Model",
        "Open model/provider settings.",
        slash_names=("model",),
    ),
    ControlAction(
        "details",
        "Details",
        "Show details for the selected object.",
        slash_names=("details", "detail"),
        object_kinds=(
            "repo",
            "session",
            "goal",
            "run",
            "turn",
            "message",
            "activity",
            "tool_call",
            "permission",
            "artifact",
            "model_profile",
            "runtime_event",
        ),
    ),
    ControlAction(
        "event-log",
        "Event Log",
        "Focus the event log inspector.",
        slash_names=("events", "event-log", "event"),
    ),
    ControlAction(
        "sessions",
        "Sessions",
        "Focus the session rail.",
        slash_names=("sessions", "session"),
    ),
    ControlAction(
        "search",
        "Search",
        "Search sessions and runtime objects.",
        slash_names=("search", "find"),
        staged=True,
    ),
    ControlAction(
        "export",
        "Export",
        "Export selected session or artifact summary data.",
        slash_names=("export",),
        object_kinds=("session", "artifact", "run", "goal"),
    ),
    ControlAction(
        "abort",
        "Abort",
        "Abort the active live run.",
        slash_names=("abort", "stop"),
        object_kinds=("run",),
    ),
    ControlAction(
        "goal",
        "Goal",
        "Run goal actions for a selected goal object.",
        slash_names=("goal",),
        object_kinds=("goal",),
        staged=True,
    ),
    ControlAction(
        "settings",
        "Settings",
        "Open model/provider settings.",
        slash_names=("settings",),
    ),
)
_CONTROL_ACTIONS_BY_ID = {action.id: action for action in _CONTROL_ACTIONS}
_CONTROL_ACTIONS_BY_COMMAND = {
    slash_name: action
    for action in _CONTROL_ACTIONS
    for slash_name in action.slash_names
}

_GOAL_EVENT_TYPES = frozenset(
    {
        "goal_created",
        "goal_updated",
        "goal_resumed",
        "goal_continuation_started",
        "goal_turn_started",
        "goal_turn_accounted",
        "goal_budget_limited",
        "goal_usage_limited",
        "goal_blocked",
        "goal_completed",
        "goal_paused",
        "goal_cancelled",
        "goal_failed",
    }
)
_GOAL_SENSITIVE_KEYS = frozenset(
    {
        "content",
        "file",
        "file_content",
        "file_path",
        "files",
        "input",
        "output",
        "prompt",
        "prompts",
        "provider",
        "provider_payload",
        "raw",
        "raw_payload",
        "request",
        "response",
        "tool",
        "tool_args",
        "tool_input",
        "tool_name",
        "transcript",
    }
)
_GOAL_SENSITIVE_PARTS = ("payload", "secret", "credential", "api_key")
_RUNTIME_METADATA_OMIT_KEYS = frozenset(
    {
        "boundary",
        "chain_of_thought",
        "content",
        "cot",
        "delta",
        "event",
        "hidden_cot",
        "input",
        "message",
        "output",
        "raw",
        "reasoning",
        "reasoning_content",
        "replacements",
        "request",
        "response",
        "text",
        "thinking",
        "thought",
    }
)
_RUNTIME_METADATA_SENSITIVE_PARTS = (
    "chain_of_thought",
    "chain-of-thought",
    "hidden_cot",
    "reasoning",
    "thinking",
    "thought",
)


def _is_goal_event_type(event_type: str) -> bool:
    return event_type in _GOAL_EVENT_TYPES or event_type.startswith("goal_")


def _raw_stream_event(event: TimelineEvent) -> Mapping[str, object]:
    raw_event = event.debug.get("event")
    return raw_event if isinstance(raw_event, Mapping) else {}


def _safe_runtime_metadata(event: TimelineEvent) -> Mapping[str, object]:
    source = _raw_stream_event(event) if event.kind == "stream_event" else event.debug
    metadata: dict[str, object] = {}
    for key, value in source.items():
        key_text = str(key)
        if _is_sensitive_runtime_metadata_key(key_text):
            continue
        safe_value = _safe_metadata_scalar(value)
        if safe_value is not _MISSING:
            metadata[key_text] = safe_value
    return metadata


def _safe_goal_metadata(raw: Mapping[str, object]) -> Mapping[str, object]:
    metadata: dict[str, object] = {}
    for key, value in raw.items():
        key_text = str(key)
        if _is_sensitive_goal_metadata_key(key_text):
            continue
        safe_value = _safe_metadata_scalar(value)
        if safe_value is not _MISSING:
            metadata[key_text] = safe_value
    return metadata


def _is_sensitive_runtime_metadata_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _RUNTIME_METADATA_OMIT_KEYS:
        return True
    return any(part in lowered for part in _RUNTIME_METADATA_SENSITIVE_PARTS)


def _is_sensitive_goal_metadata_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _GOAL_SENSITIVE_KEYS:
        return True
    return any(part in lowered for part in _GOAL_SENSITIVE_PARTS)


def _goal_artifacts_from_payload(
    raw_artifacts: object,
    *,
    goal_id: str,
) -> tuple[ControlArtifact, ...]:
    return _artifacts_from_payload(raw_artifacts, parent_id=goal_id)


def _artifacts_from_timeline_event(
    event: TimelineEvent,
    *,
    runtime_event: ControlRuntimeEvent,
) -> tuple[ControlArtifact, ...]:
    raw_event = _raw_stream_event(event)
    if not raw_event:
        return ()
    payloads = list(_artifact_payloads_from_event(raw_event))
    direct_kind = _artifact_kind_from_event_type(_event_field(event, "type"))
    if not payloads and direct_kind is not None:
        payloads.append(raw_event)
    artifacts: list[ControlArtifact] = []
    for index, payload in enumerate(payloads, start=1):
        artifact = _artifact_from_payload(
            payload,
            parent_id=runtime_event.ref.id,
            fallback_id=f"{event.id}:artifact:{index}",
            fallback_kind=direct_kind,
            fallback_description=event.title,
            context_metadata={
                "session_id": event.debug.get("session_id"),
                "source_event_id": event.id,
                "source_event_type": _event_field(event, "type") or event.kind,
            },
        )
        if artifact is not None:
            artifacts.append(artifact)
    return tuple(artifacts)


def _artifact_payloads_from_event(
    raw_event: Mapping[str, object],
) -> tuple[Mapping[str, object], ...]:
    payloads: list[Mapping[str, object]] = []
    raw_artifacts = raw_event.get("artifacts")
    if isinstance(raw_artifacts, (list, tuple)):
        payloads.extend(item for item in raw_artifacts if isinstance(item, Mapping))
    raw_artifact = raw_event.get("artifact")
    if isinstance(raw_artifact, Mapping):
        payloads.append(raw_artifact)
    return tuple(payloads)


def _artifacts_from_payload(
    raw_artifacts: object,
    *,
    parent_id: str,
) -> tuple[ControlArtifact, ...]:
    if not isinstance(raw_artifacts, (list, tuple)):
        return ()
    artifacts = [
        artifact
        for index, raw in enumerate(raw_artifacts, start=1)
        if isinstance(raw, Mapping)
        for artifact in [
            _artifact_from_payload(
                raw,
                parent_id=parent_id,
                fallback_id=f"{parent_id}:artifact:{index}",
            )
        ]
        if artifact is not None
    ]
    return tuple(artifacts)


def _artifact_from_payload(
    raw: Mapping[str, object],
    *,
    parent_id: str,
    fallback_id: str = "",
    fallback_kind: str | None = None,
    fallback_description: str = "",
    context_metadata: Mapping[str, object] | None = None,
) -> ControlArtifact | None:
    artifact_id = (
        _optional_str(raw.get("artifact_id"))
        or _optional_str(raw.get("id"))
        or _optional_str(raw.get("output_id"))
        or fallback_id
    )
    kind = _optional_str(raw.get("kind")) or fallback_kind
    if not artifact_id or not kind:
        return None
    description = (
        _optional_str(raw.get("description"))
        or _optional_str(raw.get("title"))
        or fallback_description
    )
    metadata = {
        **_safe_artifact_metadata(_mapping_value(raw.get("metadata"))),
        **_safe_artifact_metadata(raw),
        **_safe_artifact_metadata(context_metadata or {}),
    }
    return ControlArtifact(
        ref=ControlObjectRef(
            "artifact",
            artifact_id,
            description or kind,
            parent_id=parent_id,
        ),
        kind=kind,
        description=description,
        uri=_optional_str(raw.get("uri")) or "",
        metadata=metadata,
    )


def _artifact_kind_from_event_type(event_type: str) -> str | None:
    lowered = event_type.strip().lower()
    if not lowered:
        return None
    if "diff" in lowered:
        return "diff"
    if "test" in lowered and "result" in lowered:
        return "test_result"
    if "lint" in lowered and "result" in lowered:
        return "lint_result"
    if "task_output" in lowered or "task-output" in lowered:
        return "task_output"
    if "artifact" in lowered:
        return "artifact"
    return None


_ARTIFACT_METADATA_OMIT_KEYS = frozenset(
    {
        "artifact",
        "artifact_id",
        "artifacts",
        "authorization",
        "content",
        "credential",
        "description",
        "id",
        "input",
        "kind",
        "message",
        "metadata",
        "output",
        "payload",
        "prompt",
        "raw",
        "raw_payload",
        "request",
        "response",
        "secret",
        "text",
        "token",
        "tool_args",
        "tool_input",
        "type",
        "uri",
    }
)
_ARTIFACT_METADATA_SENSITIVE_PARTS = (
    "api_key",
    "authorization",
    "credential",
    "payload",
    "secret",
    "token",
)


def _safe_artifact_metadata(raw: Mapping[str, object]) -> Mapping[str, object]:
    metadata: dict[str, object] = {}
    for key, value in raw.items():
        key_text = str(key)
        if _is_sensitive_artifact_metadata_key(key_text):
            continue
        safe_value = _safe_metadata_scalar(value)
        if safe_value is not _MISSING:
            metadata[key_text] = safe_value
    return metadata


def _is_sensitive_artifact_metadata_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _ARTIFACT_METADATA_OMIT_KEYS:
        return True
    return any(part in lowered for part in _ARTIFACT_METADATA_SENSITIVE_PARTS)


def _artifact_activity_detail(artifact: ControlArtifact) -> str:
    parts = [artifact.kind]
    status = artifact.metadata.get("status")
    if status is not None:
        parts.append(f"status={status}")
    path = artifact.metadata.get("path") or artifact.metadata.get("output_file")
    if path is not None:
        parts.append(str(path))
    elif artifact.uri:
        parts.append(artifact.uri)
    return " | ".join(parts)


def _merge_goal_snapshot(
    previous: ControlGoalSnapshot | None,
    current: ControlGoalSnapshot,
) -> ControlGoalSnapshot:
    if previous is None:
        return current
    artifacts = {
        artifact.ref.id: artifact
        for artifact in (*previous.artifacts, *current.artifacts)
    }
    metadata = {**previous.metadata, **current.metadata}
    return ControlGoalSnapshot(
        ref=current.ref,
        goal_id=current.goal_id,
        session_id=current.session_id,
        status=current.status,
        updated_at=current.updated_at or previous.updated_at,
        turn_count=current.turn_count
        if current.turn_count is not None
        else previous.turn_count,
        tokens_used=current.tokens_used
        if current.tokens_used is not None
        else previous.tokens_used,
        token_budget=current.token_budget
        if current.token_budget is not None
        else previous.token_budget,
        time_used_s=current.time_used_s
        if current.time_used_s is not None
        else previous.time_used_s,
        blocked_turn_count=current.blocked_turn_count
        if current.blocked_turn_count is not None
        else previous.blocked_turn_count,
        summary=current.summary or previous.summary,
        events=(*previous.events, *current.events),
        artifacts=tuple(artifacts.values()),
        metadata=metadata,
    )


class _MissingValue:
    pass


_MISSING = _MissingValue()


def _safe_metadata_scalar(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return _MISSING


def _mapping_value(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _model_profile_ref_for(provider_model: str) -> ControlObjectRef | None:
    profile_id = provider_model.split("/", 1)[0]
    profile = PROVIDER_PROFILES.get(profile_id)
    if profile is None:
        return None
    return ControlObjectRef(
        "model_profile",
        f"model-profile:{profile.id}",
        profile.label,
    )


def _first_created_at(events: tuple[ControlRuntimeEvent, ...]) -> float | None:
    values = [event.created_at for event in events if event.created_at is not None]
    return min(values) if values else None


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


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None
