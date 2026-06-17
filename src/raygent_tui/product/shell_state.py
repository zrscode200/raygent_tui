from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import PurePath
from shlex import quote as shell_quote
from typing import Literal

from raygent_tui.product.commands import product_object_key
from raygent_tui.product.events import (
    ApprovalRequestEvent,
    ApprovalResultEvent,
    ArtifactAvailableEvent,
    AssistantDeltaEvent,
    AssistantResultEvent,
    ErrorEvent,
    GatewayLogEvent,
    GatewayReadyEvent,
    GoalRuntimeEvent,
    GoalStatusEvent,
    KernelEventObservedEvent,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductEvent,
    RuntimeObjectEvent,
    SessionInfoEvent,
    StatusNoticeEvent,
    ToolFinishedEvent,
    ToolStartedEvent,
    ToolUpdatedEvent,
    TranscriptSearchMatchEvent,
    UserMessageEvent,
)
from raygent_tui.product.metadata_safety import is_unsafe_metadata_key
from raygent_tui.profiles import PROVIDER_PROFILES


TranscriptRole = Literal["user", "assistant"]
TranscriptStatus = Literal["sent", "streaming", "complete", "failed", "cancelled"]
ActivityTone = Literal["info", "waiting", "success", "error"]
ActionTone = Literal["primary", "normal", "danger", "disabled"]
CommandPaletteGroupId = Literal[
    "model",
    "session",
    "search",
    "artifacts",
    "permissions",
    "selected",
]
SearchMatchKind = Literal[
    "session",
    "action",
    "artifact",
    "goal",
    "task",
    "worker",
    "transcript",
    "activity",
    "diagnostic",
    "detail",
]
SessionKind = Literal["live", "replay", "discovery"]

_RUNTIME_IDENTITY_METADATA_KEYS = frozenset(
    {
        "runtime_identity",
        "runtime_identity_session_id",
        "runtime_identity_schema_version",
        "runtime_identity_descriptor_count",
        "runtime_identity_descriptor_kinds",
        "runtime_identity_truncated",
        "runtime_identity_warning_count",
        "runtime_identity_warnings",
        "runtime_identity_reference_ids",
        "runtime_descriptor_type",
        "runtime_ref_kind",
        "runtime_ref_id",
        "runtime_lifecycle_category",
        "runtime_native_status",
        "runtime_source",
        "runtime_session_id",
        "runtime_agent_id",
    }
)
_RUNTIME_IDENTITY_METADATA_PREFIXES = ("runtime_provenance_",)
_RECOVERY_DESCRIPTOR_METADATA_KEYS = frozenset(
    {
        "transcript_path_present",
        "warning_count",
        "restored_route_count",
        "task_output_status_count",
        "improvement_chain_status",
    }
)
_ARTIFACT_CATALOG_METADATA_KEYS = frozenset(
    {
        "artifact_kind",
        "metadata_only",
        "uri_present",
        "path_present",
        "store_kind",
        "bytes_total",
        "start_offset",
        "bytes_read",
        "next_offset",
        "truncated_before",
        "truncated_after",
    }
)


@dataclass(frozen=True)
class TranscriptRow:
    object_id: str
    role: TranscriptRole
    text: str
    event_id: str
    streaming: bool = False
    status: TranscriptStatus = "complete"
    session_id: str = ""
    turn_id: str = ""

    @property
    def object_key(self) -> str:
        return _object_key("message", self.object_id, session_id=self.session_id)


@dataclass(frozen=True)
class ActivityRow:
    object_id: str
    label: str
    detail: str
    event_id: str
    tone: ActivityTone = "info"
    object_key: str = ""
    session_id: str = ""
    turn_id: str = ""
    source: str = "activity"


@dataclass(frozen=True)
class TurnTrailItem:
    object_id: str
    object_key: str
    label: str
    detail: str
    event_id: str
    source: str
    tone: ActivityTone = "info"
    session_id: str = ""
    turn_id: str = ""


@dataclass(frozen=True)
class TurnTrailRow:
    session_id: str
    turn_id: str
    event_id: str
    message_object_keys: tuple[str, ...] = ()
    items: tuple[TurnTrailItem, ...] = ()

    @property
    def object_id(self) -> str:
        return self.turn_id

    @property
    def object_key(self) -> str:
        return _object_key("turn", self.turn_id, session_id=self.session_id)

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def label(self) -> str:
        return f"turn: {self.turn_id}"

    @property
    def summary(self) -> str:
        if not self.items:
            return "conversation turn"
        labels = tuple(item.label for item in self.items[:3])
        suffix = "" if len(self.items) <= 3 else f" +{len(self.items) - 3}"
        return ", ".join(labels) + suffix


@dataclass(frozen=True)
class DiagnosticRow:
    object_id: str
    source: str
    message: str
    event_id: str

    @property
    def object_key(self) -> str:
        return _object_key("diagnostic", self.object_id)


@dataclass(frozen=True)
class ArtifactRow:
    artifact_id: str
    kind: str
    status: str
    summary: str
    event_id: str
    owner_id: str = ""
    path: str = ""
    uri: str = ""
    metadata: tuple[tuple[str, object], ...] = ()
    session_id: str = ""

    @property
    def object_key(self) -> str:
        return _object_key("artifact", self.artifact_id, session_id=self.session_id)


@dataclass(frozen=True)
class ArtifactCatalogRow:
    artifact_id: str
    object_key: str
    session_id: str
    kind: str
    status: str
    summary: str
    event_id: str
    owner_id: str = ""
    descriptor_type: str = ""
    runtime_ref: str = ""
    lifecycle: str = ""
    descriptor_backed: bool = False
    source_label: str = "fallback"
    path_present: bool | None = None
    uri_present: bool | None = None
    store_kind: str = ""
    bytes_total: int | None = None
    start_offset: int | None = None
    bytes_read: int | None = None
    next_offset: int | None = None
    truncated_before: bool | None = None
    truncated_after: bool | None = None
    facets: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatalogGroupRow:
    group_id: str
    label: str
    count: int
    summary: str
    facets: tuple[str, ...] = ()


@dataclass(frozen=True)
class GoalRow:
    goal_id: str
    session_id: str
    status: str
    objective: str
    detail: str
    event_id: str
    turn_count: int | None = None
    tokens_used: int | None = None
    token_budget: int | None = None
    blocked_turn_count: int | None = None
    metadata: tuple[tuple[str, object], ...] = ()

    @property
    def object_key(self) -> str:
        return _object_key("goal", self.goal_id, session_id=self.session_id)


@dataclass(frozen=True)
class TaskRow:
    task_id: str
    session_id: str
    state: str
    label: str
    detail: str
    event_id: str
    owner_id: str = ""
    source_id: str = ""
    metadata: tuple[tuple[str, object], ...] = ()

    @property
    def object_key(self) -> str:
        return _object_key("task", self.task_id, session_id=self.session_id)


@dataclass(frozen=True)
class WorkerRow:
    worker_id: str
    session_id: str
    state: str
    label: str
    detail: str
    event_id: str
    owner_id: str = ""
    source_id: str = ""
    metadata: tuple[tuple[str, object], ...] = ()

    @property
    def object_key(self) -> str:
        return _object_key("worker", self.worker_id, session_id=self.session_id)


@dataclass(frozen=True)
class SessionRow:
    session_id: str
    title: str
    repo: str
    provider_model: str
    event_id: str
    kind: SessionKind = "replay"
    status: str = ""
    cwd: str = ""
    capabilities: tuple[str, ...] = ()
    metadata: tuple[tuple[str, object], ...] = ()

    @property
    def object_key(self) -> str:
        return _object_key("session", self.session_id)


@dataclass(frozen=True)
class SessionContinuityRow:
    session_id: str
    object_key: str
    title: str
    kind: SessionKind
    status: str
    source_label: str
    continuity_status: str
    event_id: str
    replay_openable: bool = False
    transcript_path_present: bool | None = None
    runtime_identity: bool = False
    recovery_present: bool = False
    warning_count: int = 0
    sidechain_agent_count: int = 0
    restored_route_count: int = 0
    task_output_status_count: int = 0
    improvement_chain_status: str = ""
    facets: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionRow:
    action_id: str
    label: str
    detail: str
    command: str
    enabled: bool = True
    tone: ActionTone = "normal"

    @property
    def object_key(self) -> str:
        return _object_key("action", self.action_id)


@dataclass(frozen=True)
class CommandPaletteRow:
    group_id: str
    action_id: str
    label: str
    detail: str
    command: str = ""
    enabled: bool = True
    tone: ActionTone = "normal"
    source_action_id: str = ""
    selected: bool = False

    @property
    def object_id(self) -> str:
        return f"palette.{self.group_id}.{self.action_id}"

    @property
    def object_key(self) -> str:
        return _object_key("action", self.object_id)


@dataclass(frozen=True)
class ObjectDetail:
    object_id: str
    kind: str
    title: str
    lines: tuple[str, ...]
    event_id: str
    session_id: str = ""
    object_key: str = ""


@dataclass(frozen=True)
class ModelProviderProfileRow:
    profile_id: str
    label: str
    default_model: str
    default_provider: str
    credential_hint: str
    sdk_policy: str
    selected: bool = False
    current: bool = False

    @property
    def command(self) -> str:
        return f"/model {self.profile_id}"

    @property
    def summary(self) -> str:
        return (
            f"default model: {self.default_model}; "
            f"credential: {self.credential_hint}; sdk: {self.sdk_policy}"
        )


@dataclass(frozen=True)
class InspectorSummary:
    object_id: str
    object_key: str
    kind: str
    title: str
    summary: str
    facts: tuple[str, ...]


@dataclass(frozen=True)
class SearchMatch:
    object_id: str
    kind: SearchMatchKind
    title: str
    excerpt: str
    event_id: str
    object_key: str = ""


@dataclass(frozen=True)
class NavigationRow:
    object_id: str
    object_key: str
    kind: str
    title: str
    summary: str
    event_id: str
    selected: bool = False


@dataclass(frozen=True)
class ShellSearchResult:
    query: str
    state: ProductShellState
    matches: tuple[SearchMatch, ...]

    @property
    def active(self) -> bool:
        return bool(self.query)

    @property
    def match_count(self) -> int:
        return len(self.matches)


@dataclass(frozen=True)
class ProductShellState:
    session_id: str
    title: str
    repo: str
    provider_model: str
    status: str
    sessions: tuple[SessionRow, ...]
    actions: tuple[ActionRow, ...]
    goals: tuple[GoalRow, ...]
    tasks: tuple[TaskRow, ...]
    workers: tuple[WorkerRow, ...]
    artifacts: tuple[ArtifactRow, ...]
    transcript: tuple[TranscriptRow, ...]
    activity: tuple[ActivityRow, ...]
    diagnostics: tuple[DiagnosticRow, ...]
    object_details: tuple[ObjectDetail, ...]
    selected_object_id: str | None = None

    @property
    def diagnostic_count(self) -> int:
        return len(self.diagnostics)

    @property
    def workspace_label(self) -> str:
        active = next(
            (row for row in self.sessions if row.session_id == self.session_id),
            None,
        )
        if active is not None:
            if active.kind == "live":
                return "Live SDK workspace"
            if active.kind == "discovery":
                return "Replay discovery workspace"
            return "Replay session workspace"
        if self.session_id == "session-index":
            return "Replay discovery workspace"
        return "Demo workspace"

    @property
    def selected_detail(self) -> ObjectDetail | None:
        if self.selected_object_id is None:
            return None
        return object_detail_for_id(self, self.selected_object_id)

    @property
    def inspector_title(self) -> str:
        selected = self.selected_detail
        if selected is not None:
            return selected.title
        return "Diagnostics" if self.diagnostics else "Selection"

    @property
    def inspector_lines(self) -> tuple[str, ...]:
        selected = self.selected_detail
        if selected is not None:
            return selected.lines
        if self.diagnostics:
            return tuple(
                f"{row.source}: {row.message}"
                for row in self.diagnostics[:4]
            )
        return ("Select a workspace, action, activity, or transcript row for details.",)

    @property
    def object_navigation(self) -> tuple[NavigationRow, ...]:
        return object_navigation_rows(self)

    @property
    def session_continuity(self) -> tuple[SessionContinuityRow, ...]:
        return session_continuity_rows(self)

    @property
    def artifact_catalog(self) -> tuple[ArtifactCatalogRow, ...]:
        return artifact_catalog_rows(self)

    @property
    def turn_trails(self) -> tuple[TurnTrailRow, ...]:
        return turn_trail_rows(self)

    @property
    def catalog_groups(self) -> tuple[CatalogGroupRow, ...]:
        return catalog_group_rows(self)

    @property
    def inspector_summary(self) -> InspectorSummary | None:
        selected = self.selected_detail
        if selected is None:
            return None
        return inspector_summary_for_detail(selected)


def build_shell_state(
    events: tuple[ProductEvent, ...],
    *,
    selected_object_id: str | None = None,
) -> ProductShellState:
    session_id = "renewed"
    title = "Renewed Raygent Session"
    repo = "(no repo)"
    provider_model = "demo"
    status = "ready"
    discovery_mode = False
    gateway_capabilities: dict[str, tuple[str, ...]] = {}
    sessions: list[SessionRow] = []
    session_indexes: dict[str, int] = {}
    object_details: list[ObjectDetail] = []
    object_detail_indexes: dict[str, int] = {}
    transcript: list[TranscriptRow] = []
    activity: list[ActivityRow] = []
    diagnostics: list[DiagnosticRow] = []
    goals: list[GoalRow] = []
    goal_indexes: dict[str, int] = {}
    tasks: list[TaskRow] = []
    task_indexes: dict[str, int] = {}
    workers: list[WorkerRow] = []
    worker_indexes: dict[str, int] = {}
    artifacts: list[ArtifactRow] = []
    artifact_indexes: dict[str, int] = {}

    for event in events:
        if isinstance(event, GatewayReadyEvent):
            gateway_capabilities[event.session_id] = event.capabilities
            if event.session_id == "session-index":
                discovery_mode = True
                session_id = event.session_id
                title = "Session Discovery"
                repo = event.repo or repo
                provider_model = _provider_model(event.provider_profile, event.model)
                status = "session discovery"
            elif not discovery_mode or "session.open" not in event.capabilities:
                discovery_mode = False
                session_id = event.session_id
                repo = event.repo or repo
                provider_model = _provider_model(event.provider_profile, event.model)
                status = "gateway ready"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.session_id,
                    kind="session",
                    title=f"Session: {event.session_id}",
                    lines=_clean_lines(
                        f"repo: {event.repo or '(no repo)'}",
                        f"provider: {_provider_model(event.provider_profile, event.model)}",
                        f"workspace: {_session_kind(event.capabilities, discovery_mode=False)}",
                        f"capabilities: {', '.join(event.capabilities) or 'none'}",
                    ),
                    event_id=event.event_id,
                ),
            )
        elif isinstance(event, SessionInfoEvent):
            existing_session = _existing_session_row(
                sessions,
                session_indexes,
                event.session_id,
            )
            recovery_update = _is_recovery_session_update(event.metadata)
            row_repo = event.repo or event.cwd or "(no repo)"
            row_provider_model = _provider_model(event.provider_profile, event.model)
            capabilities = gateway_capabilities.get(event.session_id, ())
            if not capabilities and not discovery_mode:
                capabilities = gateway_capabilities.get(session_id, ())
            row_kind = _session_kind(capabilities, discovery_mode=discovery_mode)
            row_status = _session_status(row_kind=row_kind, state_status=status)
            metadata = _merged_session_metadata_for(
                sessions,
                session_indexes,
                event.session_id,
                event.metadata,
            )
            row_title = event.title
            row_cwd = event.cwd or row_repo
            if recovery_update and existing_session is not None:
                row_title = existing_session.title
                row_repo = event.repo or event.cwd or existing_session.repo
                row_cwd = event.cwd or existing_session.cwd
                if event.provider_profile is None and event.model is None:
                    row_provider_model = existing_session.provider_model
                if not capabilities:
                    capabilities = existing_session.capabilities
                row_kind = existing_session.kind
                row_status = existing_session.status
            session_row = SessionRow(
                session_id=event.session_id,
                title=row_title,
                repo=row_repo,
                provider_model=row_provider_model,
                event_id=event.event_id,
                kind=row_kind,
                status=row_status,
                cwd=row_cwd,
                capabilities=capabilities,
                metadata=metadata,
            )
            continuity = _session_continuity_row(session_row)
            _upsert_session_row(
                sessions,
                session_indexes,
                session_row,
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.session_id,
                    kind="session",
                    title=f"Session: {row_title}",
                    lines=_clean_lines(
                        f"id: {event.session_id}",
                        f"workspace: {row_kind}",
                        f"status: {row_status}",
                        f"repo: {row_repo}",
                        f"cwd: {event.cwd or row_repo}",
                        f"provider: {row_provider_model}",
                        f"capabilities: {', '.join(capabilities) or 'none'}",
                        *_session_continuity_detail_lines(continuity),
                        *_metadata_lines(metadata),
                        _session_handoff_line(session_row),
                    ),
                    event_id=event.event_id,
                ),
            )
            if not discovery_mode:
                session_id = event.session_id
                title = row_title
                repo = row_repo
                provider_model = row_provider_model
        elif isinstance(event, UserMessageEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="user",
                    text=event.text,
                    event_id=event.event_id,
                    status="sent",
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                _message_detail(
                    object_id=event.message_id,
                    role="user",
                    text=event.text,
                    event_id=event.event_id,
                    turn_id=event.turn_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, AssistantDeltaEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="assistant",
                    text=event.text,
                    event_id=event.event_id,
                    streaming=True,
                    status="streaming",
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                _message_detail(
                    object_id=event.message_id,
                    role="assistant streaming",
                    text=event.text,
                    event_id=event.event_id,
                    turn_id=event.turn_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, AssistantResultEvent):
            transcript.append(
                TranscriptRow(
                    object_id=event.message_id,
                    role="assistant",
                    text=event.text,
                    event_id=event.event_id,
                    streaming=False,
                    status=event.status,
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                )
            )
            status = event.status
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                _message_detail(
                    object_id=event.message_id,
                    role=f"assistant {event.status}",
                    text=event.text,
                    event_id=event.event_id,
                    turn_id=event.turn_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, ToolStartedEvent):
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label=f"tool: {event.name}",
                    detail=event.input_summary or "started",
                    event_id=event.event_id,
                    object_key=_object_key(
                        "tool",
                        event.tool_call_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="tool",
                )
            )
            status = f"{event.name} running"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.tool_call_id,
                    kind="tool",
                    title=f"Tool: {event.name}",
                    lines=_clean_lines(
                        f"status: running",
                        f"input: {event.input_summary or 'not provided'}",
                        f"turn: {event.turn_id or 'unknown'}",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, ToolUpdatedEvent):
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label="tool update",
                    detail=event.output_summary or event.status,
                    event_id=event.event_id,
                    tone=_tool_tone(event.status),
                    object_key=_object_key(
                        "tool",
                        event.tool_call_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="tool",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.tool_call_id,
                    kind="tool",
                    title="Tool Update",
                    lines=_clean_lines(
                        f"status: {event.status}",
                        f"output: {event.output_summary or 'not provided'}",
                        f"turn: {event.turn_id or 'unknown'}",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, ToolFinishedEvent):
            detail = event.output_summary or event.status
            if event.duration_ms is not None:
                detail = f"{detail} in {event.duration_ms}ms"
            activity.append(
                ActivityRow(
                    object_id=event.tool_call_id,
                    label=f"tool: {event.name}",
                    detail=detail,
                    event_id=event.event_id,
                    tone=_tool_tone(event.status),
                    object_key=_object_key(
                        "tool",
                        event.tool_call_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="tool",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.tool_call_id,
                    kind="tool",
                    title=f"Tool: {event.name}",
                    lines=_clean_lines(
                        f"status: {event.status}",
                        f"output: {event.output_summary or 'not provided'}",
                        _duration_line(event.duration_ms),
                        f"turn: {event.turn_id or 'unknown'}",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, PermissionRequestEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label=f"permission: {event.tool_name}",
                    detail=event.reason or "operator decision required",
                    event_id=event.event_id,
                    tone="waiting",
                    object_key=_object_key(
                        "permission",
                        event.request_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="permission",
                )
            )
            status = "waiting for permission"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.request_id,
                    kind="permission",
                    title=f"Permission: {event.tool_name}",
                    lines=_clean_lines(
                        f"request: {event.request_id}",
                        "state: pending",
                        f"tool: {event.tool_name}",
                        f"reason: {event.reason}",
                        f"input: {event.input_summary or 'not provided'}",
                        f"affected scope: {event.affected_scope or 'not provided'}",
                        _choices_line(event.choices),
                        _permission_action_line(event.request_id),
                        "visible controls: select this request, then Allow Selected or Deny Selected",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, PermissionResultEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label="permission result",
                    detail=event.decision,
                    event_id=event.event_id,
                    tone="success" if event.decision == "allow" else "error",
                    object_key=_object_key(
                        "permission",
                        event.request_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="permission",
                )
            )
            status = f"permission {event.decision}"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.request_id,
                    kind="permission",
                    title="Permission Result",
                    lines=_clean_lines(
                        f"request: {event.request_id}",
                        "state: resolved",
                        f"decision: {event.decision}",
                        f"reason: {event.reason or 'not provided'}",
                        f"choice: {event.choice_id or 'not provided'}",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, ApprovalRequestEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label=f"approval: {event.title}",
                    detail=event.reason,
                    event_id=event.event_id,
                    tone="waiting",
                    object_key=_object_key(
                        "approval",
                        event.request_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="approval",
                )
            )
            status = "waiting for approval"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.request_id,
                    kind="approval",
                    title=f"Approval: {event.title}",
                    lines=_clean_lines(
                        f"request: {event.request_id}",
                        event.reason,
                        _choices_line(event.choices),
                        "action: approval decisions are gateway-dependent",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, ApprovalResultEvent):
            activity.append(
                ActivityRow(
                    object_id=event.request_id,
                    label="approval result",
                    detail=event.decision,
                    event_id=event.event_id,
                    tone="success" if event.decision == "approve" else "error",
                    object_key=_object_key(
                        "approval",
                        event.request_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="approval",
                )
            )
            status = f"approval {event.decision}"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.request_id,
                    kind="approval",
                    title="Approval Result",
                    lines=_clean_lines(
                        f"request: {event.request_id}",
                        f"decision: {event.decision}",
                        f"reason: {event.reason or 'not provided'}",
                        f"choice: {event.choice_id or 'not provided'}",
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, GoalStatusEvent):
            row = GoalRow(
                goal_id=event.goal_id,
                session_id=event.session_id,
                status=event.status,
                objective=event.objective,
                detail=event.detail,
                event_id=event.event_id,
                turn_count=event.turn_count,
                tokens_used=event.tokens_used,
                token_budget=event.token_budget,
                blocked_turn_count=event.blocked_turn_count,
                metadata=_safe_metadata(event.metadata),
            )
            _upsert_goal_row(goals, goal_indexes, row)
            goal_row = goals[goal_indexes[row.object_key]]
            activity.append(
                ActivityRow(
                    object_id=event.goal_id,
                    label=f"goal: {event.status}",
                    detail=event.detail or event.objective or event.goal_id,
                    event_id=event.event_id,
                    tone=_goal_tone(event.status),
                    object_key=row.object_key,
                    session_id=event.session_id,
                    turn_id=_metadata_turn_id(event.metadata),
                    source="goal",
                )
            )
            status = f"goal {event.status}"
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.goal_id,
                    kind="goal",
                    title=f"Goal: {event.goal_id}",
                    lines=_clean_lines(
                        f"status: {goal_row.status}",
                        f"objective: {goal_row.objective or 'not provided'}",
                        f"detail: {goal_row.detail or 'not provided'}",
                        _count_line("turns", goal_row.turn_count),
                        _count_line("tokens used", goal_row.tokens_used),
                        _count_line("token budget", goal_row.token_budget),
                        _count_line("blocked turns", goal_row.blocked_turn_count),
                        *_metadata_lines(goal_row.metadata),
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, GoalRuntimeEvent):
            object_id = event.event_id
            activity.append(
                ActivityRow(
                    object_id=object_id,
                    label=f"goal event: {event.event_type}",
                    detail=event.detail or event.status,
                    event_id=event.event_id,
                    tone=_goal_tone(event.status),
                    object_key=_object_key(
                        "goal",
                        object_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=_metadata_turn_id(event.metadata),
                    source="goal",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=object_id,
                    kind="goal",
                    title=f"Goal Event: {event.event_type}",
                    lines=_clean_lines(
                        f"goal: {event.goal_id}",
                        f"status: {event.status}",
                        event.detail,
                        *_metadata_lines(event.metadata),
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                ),
            )
        elif isinstance(event, RuntimeObjectEvent):
            metadata = _safe_metadata(event.metadata)
            if event.object_kind == "task":
                row = TaskRow(
                    task_id=event.object_id,
                    session_id=event.session_id,
                    state=event.state,
                    label=event.label or event.object_id,
                    detail=event.detail,
                    event_id=event.event_id,
                    owner_id=event.owner_id or "",
                    source_id=event.source_id or "",
                    metadata=metadata,
                )
                _upsert_task_row(tasks, task_indexes, row)
                _upsert_object_detail(
                    object_details,
                    object_detail_indexes,
                    _task_detail(row),
                )
                activity.append(
                    ActivityRow(
                        object_id=row.task_id,
                        label=f"task: {row.state}",
                        detail=row.detail or row.label or row.task_id,
                        event_id=event.event_id,
                        tone=_task_tone(row.state),
                        object_key=row.object_key,
                        session_id=event.session_id,
                        turn_id=_metadata_turn_id(metadata),
                        source="task",
                    )
                )
            elif event.object_kind == "worker":
                row = WorkerRow(
                    worker_id=event.object_id,
                    session_id=event.session_id,
                    state=event.state,
                    label=event.label or event.object_id,
                    detail=event.detail,
                    event_id=event.event_id,
                    owner_id=event.owner_id or "",
                    source_id=event.source_id or "",
                    metadata=metadata,
                )
                _upsert_worker_row(workers, worker_indexes, row)
                _upsert_object_detail(
                    object_details,
                    object_detail_indexes,
                    _worker_detail(row),
                )
                activity.append(
                    ActivityRow(
                        object_id=row.worker_id,
                        label=f"worker: {row.state}",
                        detail=row.detail or row.label or row.worker_id,
                        event_id=event.event_id,
                        tone=_task_tone(row.state),
                        object_key=row.object_key,
                        session_id=event.session_id,
                        turn_id=_metadata_turn_id(metadata),
                        source="worker",
                    )
                )
        elif isinstance(event, KernelEventObservedEvent):
            metadata = _safe_metadata(event.metadata)
            object_key = _object_key(
                "kernel_event",
                event.kernel_event_id,
                session_id=event.session_id,
            )
            activity.append(
                ActivityRow(
                    object_id=event.kernel_event_id,
                    label=f"kernel: {event.event_type}",
                    detail=event.summary,
                    event_id=event.event_id,
                    tone=_notice_tone(event.severity),
                    object_key=object_key,
                    session_id=event.session_id,
                    turn_id=event.turn_id or "",
                    source="kernel_event",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.kernel_event_id,
                    kind="kernel_event",
                    title=f"Kernel Event: {event.event_type}",
                    lines=_clean_lines(
                        f"session: {event.session_id}",
                        f"source: {event.source}",
                        f"severity: {event.severity}",
                        _count_line("sequence", event.sequence),
                        (
                            "runtime session: "
                            f"{event.runtime_session_id or 'not provided'}"
                        ),
                        f"agent: {event.agent_id or 'not provided'}",
                        f"turn: {event.turn_id or 'unknown'}",
                        f"summary: {event.summary}",
                        *_metadata_lines(metadata),
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                    object_key=object_key,
                ),
            )
        elif isinstance(event, ArtifactAvailableEvent):
            artifact_metadata = _safe_metadata(event.metadata)
            artifact_row = ArtifactRow(
                artifact_id=event.artifact_id,
                kind=event.kind,
                status=event.status,
                summary=event.summary or event.kind,
                event_id=event.event_id,
                session_id=event.session_id,
                owner_id=event.owner_id or "",
                path=event.path or "",
                uri=event.uri or "",
                metadata=artifact_metadata,
            )
            _upsert_artifact_row(
                artifacts,
                artifact_indexes,
                artifact_row,
            )
            artifact_row = artifacts[artifact_indexes[artifact_row.object_key]]
            if artifact_row.kind == "task_output":
                task_id = _task_id_from_artifact(event, artifact_row.metadata)
                if task_id:
                    task_row = TaskRow(
                        task_id=task_id,
                        session_id=artifact_row.session_id,
                        state=artifact_row.status,
                        label=artifact_row.summary or task_id,
                        detail=f"task output: {artifact_row.summary or artifact_row.kind}",
                        event_id=artifact_row.event_id,
                        owner_id=artifact_row.owner_id,
                        source_id=artifact_row.artifact_id,
                        metadata=_task_output_task_row_metadata(artifact_row.metadata),
                    )
                    _upsert_task_row(tasks, task_indexes, task_row)
                    task_row = tasks[task_indexes[task_row.object_key]]
                    _upsert_object_detail(
                        object_details,
                        object_detail_indexes,
                        _task_detail(task_row),
                    )
            activity.append(
                ActivityRow(
                    object_id=event.artifact_id,
                    label=f"artifact: {event.kind}",
                    detail=event.summary or event.status,
                    event_id=event.event_id,
                    object_key=_object_key(
                        "artifact",
                        event.artifact_id,
                        session_id=event.session_id,
                    ),
                    session_id=event.session_id,
                    turn_id=_metadata_turn_id(artifact_metadata),
                    source="artifact",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                _artifact_detail(artifact_row),
            )
        elif isinstance(event, TranscriptSearchMatchEvent):
            metadata = _safe_metadata(event.metadata)
            object_key = _object_key(
                "transcript_search",
                event.match_id,
                session_id=event.session_id,
            )
            activity.append(
                ActivityRow(
                    object_id=event.match_id,
                    label=f"search: {event.role}",
                    detail=event.snippet,
                    event_id=event.event_id,
                    object_key=object_key,
                    session_id=event.session_id,
                    turn_id=_metadata_turn_id(metadata),
                    source="transcript_search",
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.match_id,
                    kind="transcript_search",
                    title=f"Transcript Search: {event.role}",
                    lines=_clean_lines(
                        f"session: {event.session_id}",
                        f"role: {event.role}",
                        _count_line("score", event.score),
                        _count_line("order", event.order),
                        f"source: {event.source_path or 'not provided'}",
                        (
                            "runtime session: "
                            f"{event.runtime_session_id or 'not provided'}"
                        ),
                        f"agent: {event.agent_id or 'not provided'}",
                        f"sidechain: {event.is_sidechain}",
                        f"snippet truncated: {event.snippet_truncated}",
                        f"snippet: {event.snippet or 'not provided'}",
                        *_metadata_lines(metadata),
                    ),
                    event_id=event.event_id,
                    session_id=event.session_id,
                    object_key=object_key,
                ),
            )
        elif isinstance(event, StatusNoticeEvent):
            status = _status_from_notice(event)
            _update_session_status(
                sessions,
                session_indexes,
                session_id=session_id,
                status=status,
            )
            activity.append(
                ActivityRow(
                    object_id=event.event_id,
                    label=f"status: {event.severity}",
                    detail=event.detail or event.title,
                    event_id=event.event_id,
                    tone=_notice_tone(event.severity),
                    object_key=_object_key("status", event.event_id),
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.event_id,
                    kind="status",
                    title=f"Status: {event.title}",
                    lines=_clean_lines(
                        f"severity: {event.severity}",
                        f"title: {event.title}",
                        event.detail,
                    ),
                    event_id=event.event_id,
                ),
            )
        elif isinstance(event, ErrorEvent):
            status = "failed"
            activity.append(
                ActivityRow(
                    object_id=event.event_id,
                    label=f"error: {event.code}",
                    detail=event.detail or event.title,
                    event_id=event.event_id,
                    tone="error",
                    object_key=_object_key("error", event.event_id),
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.event_id,
                    kind="error",
                    title=f"Error: {event.title}",
                    lines=_clean_lines(
                        f"code: {event.code}",
                        f"recoverable: {event.recoverable}",
                        event.detail,
                    ),
                    event_id=event.event_id,
                ),
            )
        elif isinstance(event, GatewayLogEvent):
            diagnostics.append(
                DiagnosticRow(
                    object_id=event.event_id,
                    source=event.source,
                    message=event.message,
                    event_id=event.event_id,
                )
            )
            _upsert_object_detail(
                object_details,
                object_detail_indexes,
                ObjectDetail(
                    object_id=event.event_id,
                    kind="diagnostic",
                    title=f"Diagnostic: {event.source}",
                    lines=_clean_lines(
                        f"severity: {event.severity}",
                        event.message,
                        *_metadata_lines(event.metadata),
                    ),
                    event_id=event.event_id,
                ),
            )

    rendered_sessions = tuple(sessions)
    base_object_details = tuple(object_details)
    resolved_selected_object_id = _resolve_object_key(
        base_object_details,
        selected_object_id,
    )
    actions = _action_rows(
        session_id=session_id,
        status=status,
        sessions=rendered_sessions,
        selected_object_id=resolved_selected_object_id,
        object_details=base_object_details,
    )
    rendered_object_details = (
        *base_object_details,
        *(_action_detail(row) for row in actions),
    )
    resolved_selected_object_id = _resolve_object_key(
        rendered_object_details,
        selected_object_id,
    )

    return ProductShellState(
        session_id=session_id,
        title=title,
        repo=repo,
        provider_model=provider_model,
        status=status,
        sessions=rendered_sessions,
        actions=actions,
        goals=tuple(goals),
        tasks=tuple(tasks),
        workers=tuple(workers),
        artifacts=tuple(artifacts),
        transcript=tuple(transcript),
        activity=tuple(activity),
        diagnostics=tuple(diagnostics),
        object_details=rendered_object_details,
        selected_object_id=resolved_selected_object_id,
    )


def select_shell_object(
    state: ProductShellState,
    object_id: str | None,
) -> ProductShellState:
    if object_id is None:
        return _replace_selection(state, None)
    detail = object_detail_for_id(state, object_id)
    if detail is None:
        return _replace_selection(state, None)
    return _replace_selection(state, detail.object_key)


def search_shell_state(
    state: ProductShellState,
    query: str | None,
) -> ShellSearchResult:
    normalized_query = _normalize_search_query(query)
    if not normalized_query:
        return ShellSearchResult(query="", state=state, matches=())

    matches: list[SearchMatch] = []
    matched_object_keys: set[str] = set()
    matched_action_ids: set[str] = set()

    for row in state.sessions:
        object_key = row.object_key
        continuity = _session_continuity_row(row)
        if _search_match(
            normalized_query,
            row.title,
            row.repo,
            row.provider_model,
            row.session_id,
            *_session_continuity_search_values(row),
            *_metadata_search_values(row.metadata),
        ):
            matches.append(
                SearchMatch(
                    object_id=row.session_id,
                    kind="session",
                    title=row.title,
                    excerpt=_session_search_excerpt(continuity),
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.actions:
        object_key = row.object_key
        if _search_match(
            normalized_query,
            row.label,
            row.detail,
            row.command,
            row.action_id,
        ):
            matches.append(
                SearchMatch(
                    object_id=row.action_id,
                    kind="action",
                    title=row.label,
                    excerpt=row.detail,
                    event_id=row.action_id,
                    object_key=object_key,
                )
            )
            matched_action_ids.add(row.action_id)
            matched_object_keys.add(object_key)

    for row in state.artifacts:
        object_key = row.object_key
        catalog = _artifact_catalog_row(row)
        if _search_match(
            normalized_query,
            row.artifact_id,
            row.kind,
            row.status,
            row.summary,
            row.owner_id,
            row.path,
            row.uri,
            *_artifact_catalog_search_values(row),
            *_metadata_search_values(row.metadata),
        ):
            matches.append(
                SearchMatch(
                    object_id=row.artifact_id,
                    kind="artifact",
                    title=_artifact_search_title(catalog),
                    excerpt=_artifact_search_excerpt(catalog),
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.goals:
        object_key = row.object_key
        if _search_match(
            normalized_query,
            row.goal_id,
            row.session_id,
            row.status,
            row.objective,
            row.detail,
            row.turn_count,
            row.tokens_used,
            row.token_budget,
            row.blocked_turn_count,
            *_metadata_search_values(row.metadata),
        ):
            matches.append(
                SearchMatch(
                    object_id=row.goal_id,
                    kind="goal",
                    title=f"Goal: {row.goal_id}",
                    excerpt=row.detail or row.objective or row.status,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.tasks:
        object_key = row.object_key
        if _search_match(
            normalized_query,
            row.task_id,
            row.session_id,
            row.state,
            row.label,
            row.detail,
            row.owner_id,
            row.source_id,
            *_metadata_search_values(row.metadata),
        ):
            matches.append(
                SearchMatch(
                    object_id=row.task_id,
                    kind="task",
                    title=f"Task: {row.task_id}",
                    excerpt=row.detail or row.label or row.state,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.workers:
        object_key = row.object_key
        if _search_match(
            normalized_query,
            row.worker_id,
            row.session_id,
            row.state,
            row.label,
            row.detail,
            row.owner_id,
            row.source_id,
            *_metadata_search_values(row.metadata),
        ):
            matches.append(
                SearchMatch(
                    object_id=row.worker_id,
                    kind="worker",
                    title=f"Worker: {row.worker_id}",
                    excerpt=row.detail or row.label or row.state,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.transcript:
        object_key = row.object_key
        if _search_match(normalized_query, row.role, row.text, row.object_id):
            matches.append(
                SearchMatch(
                    object_id=row.object_id,
                    kind="transcript",
                    title=f"Transcript: {row.role}",
                    excerpt=row.text,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.activity:
        object_key = _activity_object_key(row)
        if _search_match(normalized_query, row.label, row.detail, row.object_id):
            matches.append(
                SearchMatch(
                    object_id=row.object_id,
                    kind="activity",
                    title=row.label,
                    excerpt=row.detail,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for row in state.diagnostics:
        object_key = row.object_key
        if _search_match(normalized_query, row.source, row.message, row.object_id):
            matches.append(
                SearchMatch(
                    object_id=row.object_id,
                    kind="diagnostic",
                    title=f"Diagnostic: {row.source}",
                    excerpt=row.message,
                    event_id=row.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    for detail in state.object_details:
        object_key = detail.object_key
        if _search_match(normalized_query, detail.title, detail.object_id, *detail.lines):
            matches.append(
                SearchMatch(
                    object_id=detail.object_id,
                    kind="detail",
                    title=detail.title,
                    excerpt=_first_matching_line(normalized_query, detail.lines)
                    or detail.title,
                    event_id=detail.event_id,
                    object_key=object_key,
                )
            )
            matched_object_keys.add(object_key)

    filtered_state = replace(
        state,
        sessions=tuple(
            row for row in state.sessions if row.object_key in matched_object_keys
        ),
        actions=tuple(
            row for row in state.actions if row.action_id in matched_action_ids
        ),
        goals=tuple(row for row in state.goals if row.object_key in matched_object_keys),
        tasks=tuple(row for row in state.tasks if row.object_key in matched_object_keys),
        workers=tuple(
            row for row in state.workers if row.object_key in matched_object_keys
        ),
        artifacts=tuple(
            row for row in state.artifacts if row.object_key in matched_object_keys
        ),
        transcript=tuple(
            row for row in state.transcript if row.object_key in matched_object_keys
        ),
        activity=tuple(
            row for row in state.activity if _activity_object_key(row) in matched_object_keys
        ),
        diagnostics=tuple(
            row for row in state.diagnostics if row.object_key in matched_object_keys
        ),
        object_details=tuple(
            detail
            for detail in state.object_details
            if detail.object_key in matched_object_keys
        ),
    )
    if (
        filtered_state.selected_object_id is not None
        and object_detail_for_id(filtered_state, filtered_state.selected_object_id)
        is None
    ):
        filtered_state = replace(filtered_state, selected_object_id=None)

    return ShellSearchResult(
        query=query.strip() if query else "",
        state=filtered_state,
        matches=tuple(matches),
    )


def object_detail_for_id(
    state: ProductShellState,
    object_id: str,
) -> ObjectDetail | None:
    detail = next(
        (item for item in state.object_details if item.object_key == object_id),
        None,
    )
    if detail is not None:
        return detail
    matches = tuple(
        item for item in state.object_details if item.object_id == object_id
    )
    if len(matches) == 1:
        return matches[0]
    trail = next(
        (item for item in state.turn_trails if item.object_key == object_id),
        None,
    )
    if trail is not None:
        return _turn_trail_detail(trail)
    trail_matches = tuple(
        item for item in state.turn_trails if item.object_id == object_id
    )
    if len(trail_matches) == 1:
        return _turn_trail_detail(trail_matches[0])
    return None


def object_navigation_rows(state: ProductShellState) -> tuple[NavigationRow, ...]:
    rows: list[NavigationRow] = []
    seen: set[str] = set()
    for detail in state.object_details:
        if detail.object_key in seen:
            continue
        seen.add(detail.object_key)
        rows.append(
            NavigationRow(
                object_id=detail.object_id,
                object_key=detail.object_key,
                kind=detail.kind,
                title=detail.title,
                summary=_navigation_summary(detail),
                event_id=detail.event_id,
                selected=detail.object_key == state.selected_object_id,
            )
        )
    return tuple(rows)


def session_continuity_rows(state: ProductShellState) -> tuple[SessionContinuityRow, ...]:
    return tuple(_session_continuity_row(row) for row in state.sessions)


def artifact_catalog_rows(state: ProductShellState) -> tuple[ArtifactCatalogRow, ...]:
    return tuple(_artifact_catalog_row(row) for row in state.artifacts)


def turn_trail_rows(state: ProductShellState) -> tuple[TurnTrailRow, ...]:
    trail_order: list[tuple[str, str]] = []
    message_keys: dict[tuple[str, str], list[str]] = {}
    trail_items: dict[tuple[str, str], list[TurnTrailItem]] = {}
    trail_event_ids: dict[tuple[str, str], str] = {}

    def ensure_key(session_id: str, turn_id: str, event_id: str) -> tuple[str, str]:
        key = (session_id, turn_id)
        if key not in trail_event_ids:
            trail_order.append(key)
            trail_event_ids[key] = event_id
        else:
            trail_event_ids[key] = event_id
        return key

    for row in state.transcript:
        if not row.turn_id:
            continue
        key = ensure_key(row.session_id, row.turn_id, row.event_id)
        message_keys.setdefault(key, []).append(row.object_key)

    for row in state.activity:
        if not row.turn_id:
            continue
        key = ensure_key(row.session_id, row.turn_id, row.event_id)
        trail_items.setdefault(key, []).append(
            TurnTrailItem(
                object_id=row.object_id,
                object_key=_activity_object_key(row),
                label=row.label,
                detail=row.detail,
                event_id=row.event_id,
                source=row.source,
                tone=row.tone,
                session_id=row.session_id,
                turn_id=row.turn_id,
            )
        )

    return tuple(
        TurnTrailRow(
            session_id=session_id,
            turn_id=turn_id,
            event_id=trail_event_ids[(session_id, turn_id)],
            message_object_keys=tuple(message_keys.get((session_id, turn_id), ())),
            items=tuple(trail_items.get((session_id, turn_id), ())),
        )
        for session_id, turn_id in trail_order
    )


def _turn_trail_detail(trail: TurnTrailRow) -> ObjectDetail:
    item_lines = tuple(_turn_trail_item_line(item) for item in trail.items[:8])
    omitted = trail.item_count - len(item_lines)
    return ObjectDetail(
        object_id=trail.object_id,
        kind="turn",
        title=f"Turn Trail: {trail.turn_id}",
        lines=_clean_lines(
            f"session: {trail.session_id or 'not provided'}",
            f"turn: {trail.turn_id}",
            f"items: {trail.item_count}",
            f"messages: {len(trail.message_object_keys)}",
            *item_lines,
            (
                f"more: {omitted} item(s) omitted"
                if omitted > 0
                else None
            ),
        ),
        event_id=trail.event_id,
        session_id=trail.session_id,
        object_key=trail.object_key,
    )


def _turn_trail_item_line(item: TurnTrailItem) -> str:
    source = item.source or "activity"
    label = item.label or item.object_id or "activity"
    detail = item.detail.strip()
    if detail:
        return f"{source}: {label} | {detail}"
    return f"{source}: {label}"


def catalog_group_rows(state: ProductShellState) -> tuple[CatalogGroupRow, ...]:
    rows: list[CatalogGroupRow] = []
    if state.sessions:
        session_kinds = _count_by(row.kind for row in state.sessions)
        rows.append(
            CatalogGroupRow(
                group_id="sessions",
                label="Sessions",
                count=len(state.sessions),
                summary=_group_summary("session", len(state.sessions), session_kinds),
                facets=_group_facets("session", session_kinds),
            )
        )
    if state.tasks:
        task_states = _count_by(row.state for row in state.tasks if row.state)
        rows.append(
            CatalogGroupRow(
                group_id="tasks",
                label="Tasks",
                count=len(state.tasks),
                summary=_group_summary("task", len(state.tasks), task_states),
                facets=_group_facets("task", task_states),
            )
        )
    artifact_catalog = artifact_catalog_rows(state)
    if artifact_catalog:
        artifact_facets = _count_by(
            (
                "descriptor"
                if row.descriptor_backed
                else "fallback"
            )
            for row in artifact_catalog
        )
        rows.append(
            CatalogGroupRow(
                group_id="artifacts",
                label="Artifacts",
                count=len(artifact_catalog),
                summary=_group_summary(
                    "artifact",
                    len(artifact_catalog),
                    artifact_facets,
                ),
                facets=(
                    *_group_facets(
                        "artifact",
                        _count_by(row.kind for row in artifact_catalog),
                    ),
                    *_group_facets("artifact_source", artifact_facets),
                ),
            )
        )
    return tuple(rows)


def command_palette_rows(
    state: ProductShellState,
    group_id: str | None,
    *,
    search_query: str = "",
    search_matches: tuple[SearchMatch, ...] = (),
    preferred_provider_profile: str | None = None,
    allow_live_permission_commands: bool = False,
) -> tuple[CommandPaletteRow, ...]:
    group = group_id if group_id in _COMMAND_PALETTE_GROUPS else ""
    if not group:
        return ()
    if group == "model":
        return _model_palette_rows(
            state,
            preferred_provider_profile=preferred_provider_profile,
        )
    if group == "session":
        return _session_palette_rows(state, search_query=search_query)
    if group == "search":
        return _search_palette_rows(
            state,
            search_query=search_query,
            search_matches=search_matches,
        )
    if group == "artifacts":
        return _artifact_palette_rows(state)
    if group == "permissions":
        return _permission_palette_rows(
            state,
            allow_live_permission_commands=allow_live_permission_commands,
        )
    if group == "selected":
        return _selected_palette_rows(state)
    return ()


def model_provider_profile_rows(
    state: ProductShellState,
    preferred_provider_profile: str | None = None,
) -> tuple[ModelProviderProfileRow, ...]:
    selected_profile = _selected_model_profile_id(
        state,
        preferred_provider_profile=preferred_provider_profile,
    )
    current_profile = _selected_model_profile_id(state, preferred_provider_profile=None)
    rows: list[ModelProviderProfileRow] = []
    for profile_id, profile in PROVIDER_PROFILES.items():
        rows.append(
            ModelProviderProfileRow(
                profile_id=profile_id,
                label=profile.label,
                default_model=profile.default_model or "operator supplied",
                default_provider=profile.default_provider or "operator supplied",
                credential_hint=profile.credential_hint or "operator-owned",
                sdk_policy=profile.provider_sdk_policy,
                selected=profile_id == selected_profile,
                current=profile_id == current_profile,
            )
        )
    return tuple(rows)


def inspector_summary_for_detail(detail: ObjectDetail) -> InspectorSummary:
    return InspectorSummary(
        object_id=detail.object_id,
        object_key=detail.object_key,
        kind=detail.kind,
        title=detail.title,
        summary=_inspector_summary_line(detail),
        facts=_inspector_fact_lines(detail),
    )


def _object_key(
    kind: str,
    object_id: str,
    *,
    session_id: str = "",
) -> str:
    return product_object_key(kind, object_id, session_id=session_id)


def _activity_object_key(row: ActivityRow) -> str:
    return row.object_key or _object_key("activity", row.object_id)


def _resolve_object_key(
    details: tuple[ObjectDetail, ...],
    object_id: str | None,
) -> str | None:
    if object_id is None:
        return None
    if any(detail.object_key == object_id for detail in details):
        return object_id
    matches = tuple(detail for detail in details if detail.object_id == object_id)
    if len(matches) == 1:
        return matches[0].object_key
    return None


def _replace_selection(
    state: ProductShellState,
    selected_object_id: str | None,
) -> ProductShellState:
    selected_action_detail = next(
        (
            detail
            for detail in state.object_details
            if detail.kind == "action" and detail.object_key == selected_object_id
        ),
        None,
    )
    base_object_details = tuple(
        detail for detail in state.object_details if detail.kind != "action"
    )
    actions = _action_rows(
        session_id=state.session_id,
        status=state.status,
        sessions=state.sessions,
        selected_object_id=selected_object_id,
        object_details=base_object_details,
    )
    action_details = tuple(_action_detail(row) for row in actions)
    if (
        selected_action_detail is not None
        and all(
            detail.object_key != selected_action_detail.object_key
            for detail in action_details
        )
    ):
        action_details = (*action_details, selected_action_detail)
    return replace(
        state,
        selected_object_id=selected_object_id,
        actions=actions,
        object_details=(
            *base_object_details,
            *action_details,
        ),
    )


def _navigation_summary(detail: ObjectDetail) -> str:
    if detail.kind == "artifact":
        return _artifact_navigation_summary(detail)
    if not detail.lines:
        return detail.object_id
    first = detail.lines[0]
    if len(detail.lines) == 1:
        return first
    return f"{first} | {detail.lines[1]}"


def _artifact_navigation_summary(detail: ObjectDetail) -> str:
    catalog = _line_value(detail.lines, "catalog:")
    bounds = _line_value(detail.lines, "task output bounds:")
    source = _line_value(detail.lines, "catalog source:")
    status = _line_value(detail.lines, "status:")
    summary = _line_value(detail.lines, "summary:")
    parts = tuple(
        value for value in (catalog, bounds or source, status or summary) if value
    )
    if parts:
        return " | ".join(parts[:2])
    if detail.lines:
        return detail.lines[0]
    return detail.object_id


def _count_by(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        counts[value] = counts.get(value, 0) + 1
    return counts


def _group_summary(label: str, count: int, counts: dict[str, int]) -> str:
    noun = label if count == 1 else f"{label}s"
    parts = [f"{count} {noun}"]
    parts.extend(f"{key}={value}" for key, value in sorted(counts.items()))
    return " | ".join(parts)


def _group_facets(prefix: str, counts: dict[str, int]) -> tuple[str, ...]:
    return tuple(f"{prefix}:{key}={value}" for key, value in sorted(counts.items()))


def _inspector_summary_line(detail: ObjectDetail) -> str:
    for prefix in (
        "summary:",
        "detail:",
        "objective:",
        "reason:",
        "output:",
        "input:",
        "status:",
        "state:",
    ):
        value = _line_value(detail.lines, prefix)
        if value:
            return value
    if detail.lines:
        return detail.lines[0]
    return detail.object_id


def _inspector_fact_lines(detail: ObjectDetail) -> tuple[str, ...]:
    facts = [
        f"kind: {detail.kind}",
        f"id: {detail.object_id}",
        f"key: {detail.object_key}",
    ]
    session = detail.session_id or _line_value(detail.lines, "session:")
    if session:
        facts.append(f"session: {session}")
    seen = set(facts)
    for prefix in (
        "state:",
        "status:",
        "workspace:",
        "decision:",
        "command:",
        "tool:",
        "affected scope:",
        "owner:",
        "source:",
        "turn:",
    ):
        line = _line_with_prefix(detail.lines, prefix)
        if line and line not in seen:
            facts.append(line)
            seen.add(line)
    return tuple(facts)


def _line_value(lines: tuple[str, ...], prefix: str) -> str:
    line = _line_with_prefix(lines, prefix)
    if line is None:
        return ""
    return line[len(prefix):].strip()


def _line_with_prefix(lines: tuple[str, ...], prefix: str) -> str | None:
    normalized_prefix = prefix.casefold()
    return next(
        (line for line in lines if line.casefold().startswith(normalized_prefix)),
        None,
    )


def _upsert_session_row(
    sessions: list[SessionRow],
    indexes: dict[str, int],
    row: SessionRow,
) -> None:
    existing = indexes.get(row.session_id)
    if existing is None:
        indexes[row.session_id] = len(sessions)
        sessions.append(row)
        return
    sessions[existing] = row


def _existing_session_row(
    sessions: list[SessionRow],
    indexes: dict[str, int],
    session_id: str,
) -> SessionRow | None:
    existing = indexes.get(session_id)
    if existing is None:
        return None
    return sessions[existing]


def _is_recovery_session_update(metadata: tuple[tuple[str, object], ...]) -> bool:
    values = dict(_safe_metadata(metadata))
    return (
        _metadata_str(values, "runtime_descriptor_type") == "recovery"
        or _metadata_str(values, "runtime_ref_kind") == "recovery"
    )


def _merged_session_metadata_for(
    sessions: list[SessionRow],
    indexes: dict[str, int],
    session_id: str,
    metadata: tuple[tuple[str, object], ...],
) -> tuple[tuple[str, object], ...]:
    safe_metadata = _safe_metadata(metadata)
    existing = indexes.get(session_id)
    if existing is None:
        return safe_metadata
    return _merge_metadata(sessions[existing].metadata, safe_metadata)


def _merge_metadata(
    first: tuple[tuple[str, object], ...],
    second: tuple[tuple[str, object], ...],
) -> tuple[tuple[str, object], ...]:
    values: dict[str, object] = {}
    for key, value in (*_safe_metadata(first), *_safe_metadata(second)):
        values[key] = value
    return tuple(values.items())


def _update_session_status(
    sessions: list[SessionRow],
    indexes: dict[str, int],
    *,
    session_id: str,
    status: str,
) -> None:
    existing = indexes.get(session_id)
    if existing is None:
        return
    row = sessions[existing]
    sessions[existing] = replace(row, status=status)


def _upsert_artifact_row(
    artifacts: list[ArtifactRow],
    indexes: dict[str, int],
    row: ArtifactRow,
) -> None:
    existing = indexes.get(row.object_key)
    if existing is None:
        indexes[row.object_key] = len(artifacts)
        artifacts.append(row)
        return
    previous = artifacts[existing]
    artifacts[existing] = replace(
        previous,
        kind=row.kind or previous.kind,
        status=row.status or previous.status,
        summary=row.summary or previous.summary,
        event_id=row.event_id,
        owner_id=row.owner_id or previous.owner_id,
        path=row.path or previous.path,
        uri=row.uri or previous.uri,
        session_id=row.session_id or previous.session_id,
        metadata=_merge_metadata(previous.metadata, row.metadata),
    )


def _upsert_goal_row(
    goals: list[GoalRow],
    indexes: dict[str, int],
    row: GoalRow,
) -> None:
    existing = indexes.get(row.object_key)
    if existing is None:
        indexes[row.object_key] = len(goals)
        goals.append(row)
        return
    previous = goals[existing]
    goals[existing] = replace(
        previous,
        session_id=row.session_id or previous.session_id,
        status=row.status or previous.status,
        objective=row.objective or previous.objective,
        detail=row.detail or previous.detail,
        event_id=row.event_id,
        turn_count=row.turn_count if row.turn_count is not None else previous.turn_count,
        tokens_used=row.tokens_used if row.tokens_used is not None else previous.tokens_used,
        token_budget=row.token_budget if row.token_budget is not None else previous.token_budget,
        blocked_turn_count=(
            row.blocked_turn_count
            if row.blocked_turn_count is not None
            else previous.blocked_turn_count
        ),
        metadata=_merge_metadata(previous.metadata, row.metadata),
    )


def _upsert_task_row(
    tasks: list[TaskRow],
    indexes: dict[str, int],
    row: TaskRow,
) -> None:
    existing = indexes.get(row.object_key)
    if existing is None:
        indexes[row.object_key] = len(tasks)
        tasks.append(row)
        return
    previous = tasks[existing]
    if _is_task_descriptor_row(previous) and _is_task_output_support_row(row):
        tasks[existing] = replace(
            previous,
            metadata=_merge_metadata(previous.metadata, row.metadata),
        )
        return
    tasks[existing] = replace(
        previous,
        session_id=row.session_id or previous.session_id,
        state=row.state or previous.state,
        label=row.label or previous.label,
        detail=row.detail or previous.detail,
        event_id=row.event_id,
        owner_id=row.owner_id or previous.owner_id,
        source_id=row.source_id or previous.source_id,
        metadata=_merge_metadata(previous.metadata, row.metadata),
    )


def _is_task_descriptor_row(row: TaskRow) -> bool:
    return _metadata_value(row.metadata, "runtime_descriptor_type") == "task"


def _is_task_output_support_row(row: TaskRow) -> bool:
    return row.detail.startswith("task output:")


def _upsert_worker_row(
    workers: list[WorkerRow],
    indexes: dict[str, int],
    row: WorkerRow,
) -> None:
    existing = indexes.get(row.object_key)
    if existing is None:
        indexes[row.object_key] = len(workers)
        workers.append(row)
        return
    previous = workers[existing]
    workers[existing] = replace(
        previous,
        session_id=row.session_id or previous.session_id,
        state=row.state or previous.state,
        label=row.label or previous.label,
        detail=row.detail or previous.detail,
        event_id=row.event_id,
        owner_id=row.owner_id or previous.owner_id,
        source_id=row.source_id or previous.source_id,
        metadata=_merge_metadata(previous.metadata, row.metadata),
    )


def _task_detail(row: TaskRow) -> ObjectDetail:
    return ObjectDetail(
        object_id=row.task_id,
        kind="task",
        title=f"Task: {row.task_id}",
        lines=_clean_lines(
            f"state: {row.state}",
            f"label: {row.label or 'not provided'}",
            f"detail: {row.detail or 'not provided'}",
            f"session: {row.session_id}",
            f"owner: {row.owner_id or 'not provided'}",
            f"source: {row.source_id or 'not provided'}",
            *_metadata_lines(row.metadata),
        ),
        event_id=row.event_id,
        session_id=row.session_id,
    )


def _worker_detail(row: WorkerRow) -> ObjectDetail:
    return ObjectDetail(
        object_id=row.worker_id,
        kind="worker",
        title=f"Worker: {row.worker_id}",
        lines=_clean_lines(
            f"state: {row.state}",
            f"label: {row.label or 'not provided'}",
            f"detail: {row.detail or 'not provided'}",
            f"session: {row.session_id}",
            f"owner: {row.owner_id or 'not provided'}",
            f"source: {row.source_id or 'not provided'}",
            *_metadata_lines(row.metadata),
        ),
        event_id=row.event_id,
        session_id=row.session_id,
    )


def _session_continuity_row(row: SessionRow) -> SessionContinuityRow:
    values = dict(_safe_metadata(row.metadata))
    source_label = (
        _metadata_str(values, "index_source")
        or _metadata_str(values, "source")
        or row.kind
    )
    handoff_command = session_replay_handoff_command(row) or ""
    transcript_path_present = _session_transcript_path_present(values)
    runtime_identity = (
        values.get("runtime_identity") is True
        or _metadata_int(values, "runtime_identity_descriptor_count") is not None
    )
    warning_count = (
        _metadata_int(values, "warning_count")
        or _metadata_int(values, "runtime_identity_warning_count")
        or 0
    )
    sidechain_agent_count = _metadata_int(values, "sidechain_agent_count") or 0
    if _metadata_bool(values, "is_sidechain") is True and sidechain_agent_count == 0:
        sidechain_agent_count = 1
    restored_route_count = _metadata_int(values, "restored_route_count") or 0
    task_output_status_count = _metadata_int(values, "task_output_status_count") or 0
    improvement_chain_status = _metadata_str(values, "improvement_chain_status") or ""
    recovery_present = (
        _metadata_str(values, "runtime_descriptor_type") == "recovery"
        or restored_route_count > 0
        or task_output_status_count > 0
        or bool(improvement_chain_status)
    )
    continuity_status = _session_continuity_status(
        row,
        recovery_present=recovery_present,
        replay_openable=bool(handoff_command),
        values=values,
    )
    facets = _session_continuity_facets(
        row,
        source_label=source_label,
        continuity_status=continuity_status,
        replay_openable=bool(handoff_command),
        transcript_path_present=transcript_path_present,
        runtime_identity=runtime_identity,
        recovery_present=recovery_present,
        warning_count=warning_count,
        sidechain_agent_count=sidechain_agent_count,
        restored_route_count=restored_route_count,
        task_output_status_count=task_output_status_count,
        improvement_chain_status=improvement_chain_status,
    )
    return SessionContinuityRow(
        session_id=row.session_id,
        object_key=row.object_key,
        title=row.title,
        kind=row.kind,
        status=row.status,
        source_label=source_label,
        continuity_status=continuity_status,
        event_id=row.event_id,
        replay_openable=bool(handoff_command),
        transcript_path_present=transcript_path_present,
        runtime_identity=runtime_identity,
        recovery_present=recovery_present,
        warning_count=warning_count,
        sidechain_agent_count=sidechain_agent_count,
        restored_route_count=restored_route_count,
        task_output_status_count=task_output_status_count,
        improvement_chain_status=improvement_chain_status,
        facets=facets,
    )


def _session_transcript_path_present(values: dict[str, object]) -> bool | None:
    explicit = _metadata_bool(values, "transcript_path_present")
    if explicit is not None:
        return explicit
    for key in ("transcript_path", "runtime_transcript_path"):
        value = _metadata_str(values, key)
        if value:
            return True
    return None


def _session_continuity_status(
    row: SessionRow,
    *,
    recovery_present: bool,
    replay_openable: bool,
    values: dict[str, object],
) -> str:
    if recovery_present:
        return "recoverable"
    if (
        _metadata_bool(values, "closed") is True
        or _metadata_bool(values, "runtime_closed") is True
    ):
        return "closed"
    if replay_openable:
        return "replayable"
    if row.status:
        return row.status
    return row.kind


def _session_continuity_facets(
    row: SessionRow,
    *,
    source_label: str,
    continuity_status: str,
    replay_openable: bool,
    transcript_path_present: bool | None,
    runtime_identity: bool,
    recovery_present: bool,
    warning_count: int,
    sidechain_agent_count: int,
    restored_route_count: int,
    task_output_status_count: int,
    improvement_chain_status: str,
) -> tuple[str, ...]:
    facets = [
        f"session:{row.kind}",
        f"status:{continuity_status}",
        f"source:{source_label}",
    ]
    if replay_openable:
        facets.append("handoff:replay_open")
    if transcript_path_present is not None:
        facets.append(
            f"transcript:{'present' if transcript_path_present else 'missing'}"
        )
    if runtime_identity:
        facets.append("runtime_identity:present")
    if recovery_present:
        facets.append("recovery:present")
    if warning_count:
        facets.append(f"warnings:{warning_count}")
    if sidechain_agent_count:
        facets.append(f"sidechains:{sidechain_agent_count}")
    if restored_route_count:
        facets.append(f"restored_routes:{restored_route_count}")
    if task_output_status_count:
        facets.append(f"task_outputs:{task_output_status_count}")
    if improvement_chain_status:
        facets.append(f"improvement:{improvement_chain_status}")
    return tuple(dict.fromkeys(facets))


def _session_continuity_detail_lines(
    continuity: SessionContinuityRow,
) -> tuple[str, ...]:
    lines = [
        (
            "continuity: "
            f"{continuity.continuity_status}, source={continuity.source_label}"
        )
    ]
    if continuity.transcript_path_present is not None:
        lines.append(
            "transcript: "
            f"{'present' if continuity.transcript_path_present else 'missing'}"
        )
    if continuity.replay_openable:
        lines.append("handoff: replay open available")
    if continuity.runtime_identity:
        lines.append("runtime identity: present")
    if continuity.recovery_present:
        parts: list[str] = []
        if continuity.warning_count:
            parts.append(f"warnings={continuity.warning_count}")
        if continuity.restored_route_count:
            parts.append(f"routes={continuity.restored_route_count}")
        if continuity.task_output_status_count:
            parts.append(f"task_outputs={continuity.task_output_status_count}")
        if continuity.improvement_chain_status:
            parts.append(f"improvement={continuity.improvement_chain_status}")
        lines.append(f"recovery: {', '.join(parts) if parts else 'present'}")
    if continuity.sidechain_agent_count:
        lines.append(f"lineage: sidechains={continuity.sidechain_agent_count}")
    if continuity.facets:
        lines.append(f"continuity facets: {', '.join(continuity.facets)}")
    return tuple(lines)


def _session_continuity_search_values(row: SessionRow) -> tuple[object, ...]:
    continuity = _session_continuity_row(row)
    return (
        continuity.source_label,
        continuity.continuity_status,
        continuity.warning_count,
        continuity.sidechain_agent_count,
        continuity.restored_route_count,
        continuity.task_output_status_count,
        continuity.improvement_chain_status,
        *continuity.facets,
    )


def _session_search_excerpt(continuity: SessionContinuityRow) -> str:
    parts = [
        continuity.continuity_status,
        f"source={continuity.source_label}",
    ]
    if continuity.replay_openable:
        parts.append("handoff=replay_open")
    if continuity.recovery_present:
        parts.append("recovery=present")
    if continuity.warning_count:
        parts.append(f"warnings={continuity.warning_count}")
    if continuity.sidechain_agent_count:
        parts.append(f"sidechains={continuity.sidechain_agent_count}")
    return " | ".join(parts)


def _artifact_detail(row: ArtifactRow) -> ObjectDetail:
    catalog = _artifact_catalog_row(row)
    return ObjectDetail(
        object_id=row.artifact_id,
        kind="artifact",
        title=f"Artifact: {row.kind}",
        lines=_clean_lines(
            f"status: {row.status}",
            f"summary: {row.summary or 'not provided'}",
            f"session: {row.session_id or 'not provided'}",
            f"owner: {catalog.owner_id or 'not provided'}",
            _artifact_location_line("path", row.path, catalog.path_present),
            _artifact_location_line("uri", row.uri, catalog.uri_present),
            *_artifact_catalog_detail_lines(catalog),
            *_artifact_metadata_lines(row.metadata),
        ),
        event_id=row.event_id,
        session_id=row.session_id,
        object_key=row.object_key,
    )


def _artifact_catalog_row(row: ArtifactRow) -> ArtifactCatalogRow:
    metadata = _safe_metadata(row.metadata)
    values = dict(metadata)
    descriptor_type = _metadata_str(values, "runtime_descriptor_type") or ""
    ref_kind = _metadata_str(values, "runtime_ref_kind") or ""
    ref_id = _metadata_str(values, "runtime_ref_id") or ""
    runtime_ref = f"{ref_kind}:{ref_id}" if ref_kind and ref_id else ref_kind or ref_id
    descriptor_backed = bool(descriptor_type or runtime_ref)
    source_label = "runtime_identity" if descriptor_backed else "fallback"
    lifecycle = (
        _metadata_str(values, "runtime_native_status")
        or _metadata_str(values, "runtime_lifecycle_category")
        or row.status
    )
    owner_id = (
        _metadata_str(values, "runtime_provenance_task_id")
        or _metadata_str(values, "task_id")
        or row.owner_id
    )
    store_kind = _metadata_str(values, "store_kind") or ""
    path_present = _metadata_bool(values, "path_present")
    if path_present is None and row.path:
        path_present = True
    uri_present = _metadata_bool(values, "uri_present")
    if uri_present is None and row.uri:
        uri_present = True
    bytes_total = _metadata_int(values, "bytes_total")
    start_offset = _metadata_int(values, "start_offset")
    bytes_read = _metadata_int(values, "bytes_read")
    next_offset = _metadata_int(values, "next_offset")
    truncated_before = _metadata_bool(values, "truncated_before")
    truncated_after = _metadata_bool(values, "truncated_after")
    facets = _artifact_catalog_facets(
        row,
        descriptor_type=descriptor_type,
        runtime_ref_kind=ref_kind,
        descriptor_backed=descriptor_backed,
        source_label=source_label,
        lifecycle=lifecycle,
        owner_id=owner_id,
        path_present=path_present,
        uri_present=uri_present,
        store_kind=store_kind,
        bytes_total=bytes_total,
        start_offset=start_offset,
        next_offset=next_offset,
        truncated_before=truncated_before,
        truncated_after=truncated_after,
    )
    return ArtifactCatalogRow(
        artifact_id=row.artifact_id,
        object_key=row.object_key,
        session_id=row.session_id,
        kind=row.kind,
        status=row.status,
        summary=row.summary,
        event_id=row.event_id,
        owner_id=owner_id or "",
        descriptor_type=descriptor_type,
        runtime_ref=runtime_ref,
        lifecycle=lifecycle,
        descriptor_backed=descriptor_backed,
        source_label=source_label,
        path_present=path_present,
        uri_present=uri_present,
        store_kind=store_kind,
        bytes_total=bytes_total,
        start_offset=start_offset,
        bytes_read=bytes_read,
        next_offset=next_offset,
        truncated_before=truncated_before,
        truncated_after=truncated_after,
        facets=facets,
    )


def _artifact_catalog_facets(
    row: ArtifactRow,
    *,
    descriptor_type: str,
    runtime_ref_kind: str,
    descriptor_backed: bool,
    source_label: str,
    lifecycle: str,
    owner_id: str,
    path_present: bool | None,
    uri_present: bool | None,
    store_kind: str,
    bytes_total: int | None,
    start_offset: int | None,
    next_offset: int | None,
    truncated_before: bool | None,
    truncated_after: bool | None,
) -> tuple[str, ...]:
    facets: list[str] = [
        f"artifact:{row.kind}",
        f"status:{row.status}",
    ]
    if row.session_id:
        facets.append(f"session:{row.session_id}")
    if owner_id:
        facets.append(f"owner:{owner_id}")
    if descriptor_type:
        facets.append(f"descriptor:{descriptor_type}")
    elif not descriptor_backed:
        facets.append("descriptor:unavailable")
    facets.append(f"source:{source_label}")
    if runtime_ref_kind:
        facets.append(f"runtime:{runtime_ref_kind}")
    if lifecycle:
        facets.append(f"lifecycle:{lifecycle}")
    if path_present is not None:
        facets.append(f"path:{'present' if path_present else 'missing'}")
    if uri_present is not None:
        facets.append(f"uri:{'present' if uri_present else 'missing'}")
    if store_kind:
        facets.append(f"store:{store_kind}")
    if bytes_total is not None:
        facets.append(f"bytes:{bytes_total}")
    if start_offset is not None or next_offset is not None:
        start = "?" if start_offset is None else str(start_offset)
        next_value = "?" if next_offset is None else str(next_offset)
        facets.append(f"range:{start}-{next_value}")
    if truncated_before is True:
        facets.append("truncated:before")
    if truncated_after is True:
        facets.append("truncated:after")
    return tuple(dict.fromkeys(facets))


def _artifact_catalog_detail_lines(
    catalog: ArtifactCatalogRow,
) -> tuple[str, ...]:
    parts = [f"{catalog.kind} artifact"]
    if catalog.owner_id:
        parts.append(f"owner={catalog.owner_id}")
    if catalog.descriptor_type:
        parts.append(f"descriptor={catalog.descriptor_type}")
    if catalog.lifecycle:
        parts.append(f"lifecycle={catalog.lifecycle}")
    lines = [
        f"catalog: {', '.join(parts)}",
        f"catalog source: {_artifact_catalog_source_label(catalog)}",
    ]
    if catalog.facets:
        lines.append(f"catalog facets: {', '.join(catalog.facets)}")
    bounds = _task_output_bounds_line(catalog)
    if bounds:
        lines.append(bounds)
    return tuple(lines)


def _artifact_search_title(catalog: ArtifactCatalogRow) -> str:
    if catalog.descriptor_type:
        return f"Artifact: {catalog.kind} descriptor"
    return f"Artifact: {catalog.kind} fallback"


def _artifact_search_excerpt(catalog: ArtifactCatalogRow) -> str:
    parts: list[str] = []
    if catalog.summary:
        parts.append(catalog.summary)
    if catalog.owner_id:
        parts.append(f"owner={catalog.owner_id}")
    parts.append(f"source={catalog.source_label}")
    if catalog.lifecycle:
        parts.append(f"lifecycle={catalog.lifecycle}")
    bounds = _task_output_bounds_line(catalog)
    if bounds:
        parts.append(bounds.removeprefix("task output bounds: "))
    if catalog.path_present is True:
        parts.append("path=present")
    if catalog.uri_present is True:
        parts.append("uri=present")
    if parts:
        return " | ".join(parts)
    return catalog.status or catalog.kind


def _artifact_catalog_source_label(catalog: ArtifactCatalogRow) -> str:
    if catalog.descriptor_backed:
        return "runtime identity descriptor"
    return "product fallback"


def _task_output_bounds_line(catalog: ArtifactCatalogRow) -> str | None:
    values: list[str] = []
    if catalog.bytes_read is not None:
        values.append(f"read={catalog.bytes_read}")
    if catalog.bytes_total is not None:
        values.append(f"total={catalog.bytes_total}")
    if catalog.start_offset is not None or catalog.next_offset is not None:
        start = "?" if catalog.start_offset is None else str(catalog.start_offset)
        next_value = "?" if catalog.next_offset is None else str(catalog.next_offset)
        values.append(f"range={start}..{next_value}")
    if catalog.truncated_before is True:
        values.append("truncated_before")
    if catalog.truncated_after is True:
        values.append("truncated_after")
    if not values:
        return None
    return f"task output bounds: {', '.join(values)}"


def _artifact_location_line(
    label: str,
    value: str,
    present: bool | None,
) -> str:
    if value:
        return f"{label}: {value}"
    if present is True:
        return f"{label}: present"
    if present is False:
        return f"{label}: not present"
    return f"{label}: not provided"


def _artifact_metadata_lines(metadata: tuple[tuple[str, object], ...]) -> tuple[str, ...]:
    lines: list[str] = []
    safe_metadata = _safe_metadata(metadata)
    lines.extend(_runtime_identity_detail_lines(safe_metadata))
    for key, value in safe_metadata:
        if _is_runtime_identity_metadata_key(key):
            continue
        if key in _ARTIFACT_CATALOG_METADATA_KEYS:
            continue
        lines.append(f"{key}: {value}")
    return tuple(lines)


def _task_output_task_row_metadata(
    metadata: tuple[tuple[str, object], ...],
) -> tuple[tuple[str, object], ...]:
    return tuple(
        (key, value)
        for key, value in _safe_metadata(metadata)
        if not _is_runtime_identity_metadata_key(key)
    )


def _task_id_from_artifact(
    event: ArtifactAvailableEvent,
    metadata: tuple[tuple[str, object], ...],
) -> str:
    for key in ("runtime_provenance_task_id", "task_id", "task", "owner_task_id"):
        value = _metadata_value(metadata, key)
        if isinstance(value, str) and value:
            return value
    return event.owner_id or event.artifact_id


def _metadata_value(
    metadata: tuple[tuple[str, object], ...],
    key: str,
) -> object | None:
    return next((value for item_key, value in metadata if item_key == key), None)


def _action_rows(
    *,
    session_id: str,
    status: str,
    sessions: tuple[SessionRow, ...],
    selected_object_id: str | None,
    object_details: tuple[ObjectDetail, ...],
) -> tuple[ActionRow, ...]:
    active = next((row for row in sessions if row.session_id == session_id), None)
    if active is None or active.kind != "live":
        return _replay_action_rows(
            selected_object_id=selected_object_id,
            sessions=sessions,
            object_details=object_details,
        )
    capabilities = active.capabilities
    rows: list[ActionRow] = [
        ActionRow(
            action_id="action.refresh",
            label="Refresh",
            detail="Pull the latest live Raygent state.",
            command="/refresh",
            tone="primary",
        ),
        ActionRow(
            action_id="action.search",
            label="Search",
            detail="Type /search <query> in the composer.",
            command="/search ",
            enabled=False,
            tone="disabled",
        ),
        ActionRow(
            action_id="action.reset",
            label="Reset View",
            detail="Clear selection and search filters.",
            command="/reset",
        ),
    ]
    if "turn.abort" in capabilities:
        running = status == "running"
        rows.append(
            ActionRow(
                action_id="action.abort",
                label="Abort",
                detail="Request abort for the active live turn.",
                command="/abort",
                enabled=running,
                tone="danger" if running else "disabled",
            )
        )
    selected_permission = _selected_pending_permission_id(
        selected_object_id,
        object_details,
        session_id=session_id,
    )
    if "permission.decide" in capabilities:
        detail = (
            f"Resolve selected request {selected_permission}."
            if selected_permission
            else "Select a pending permission request first."
        )
        rows.extend(
            (
                ActionRow(
                    action_id="action.permission.allow",
                    label="Allow Selected",
                    detail=detail,
                    command="/allow selected",
                    enabled=selected_permission is not None,
                    tone="primary" if selected_permission else "disabled",
                ),
                ActionRow(
                    action_id="action.permission.deny",
                    label="Deny Selected",
                    detail=detail,
                    command="/deny selected",
                    enabled=selected_permission is not None,
                    tone="danger" if selected_permission else "disabled",
                ),
            )
        )
    if "goal.action" in capabilities:
        rows.append(
            ActionRow(
                action_id="action.goal.status",
                label="Goal Status",
                detail="Refresh Raygent-owned goal runtime state.",
                command="/goal status",
            )
        )
        selected_goal = _selected_detail_id(
            selected_object_id,
            object_details,
            kind="goal",
            title_prefix="Goal:",
            session_id=session_id,
        )
        if selected_goal is not None:
            rows.extend(
                (
                    ActionRow(
                        action_id="action.goal.resume",
                        label="Resume Goal",
                        detail=f"Resume selected Raygent goal {selected_goal}.",
                        command=f"/goal resume {selected_goal}",
                        tone="primary",
                    ),
                    ActionRow(
                        action_id="action.goal.pause",
                        label="Pause Active Goal",
                        detail=(
                            "Pause the Raygent-owned active goal runtime. "
                            f"Selected goal is {selected_goal}."
                        ),
                        command="/goal pause",
                    ),
                    ActionRow(
                        action_id="action.goal.cancel",
                        label="Cancel Goal",
                        detail=f"Cancel selected Raygent goal {selected_goal}.",
                        command=f"/goal cancel {selected_goal}",
                        tone="danger",
                    ),
                    ActionRow(
                        action_id="action.goal.run_once",
                        label="Run Goal Once",
                        detail="Continue Raygent-owned goal runtime once.",
                        command="/goal run --max 1",
                    ),
                )
            )
    rows.extend(_runtime_object_action_rows(selected_object_id, object_details))
    rows.extend(_session_handoff_action_rows(selected_object_id, sessions))
    return tuple(rows)


def _replay_action_rows(
    *,
    selected_object_id: str | None,
    sessions: tuple[SessionRow, ...],
    object_details: tuple[ObjectDetail, ...],
) -> tuple[ActionRow, ...]:
    rows: list[ActionRow] = []
    rows.extend(
        _session_handoff_action_rows(
            selected_object_id,
            sessions,
            open_replay_tone="primary",
        )
    )
    rows.extend(_runtime_object_action_rows(selected_object_id, object_details))
    return tuple(rows)


def _session_handoff_action_rows(
    selected_object_id: str | None,
    sessions: tuple[SessionRow, ...],
    *,
    open_replay_tone: ActionTone = "normal",
) -> tuple[ActionRow, ...]:
    row = _selected_session_row(selected_object_id, sessions)
    if row is None:
        return ()
    continuity = _session_continuity_row(row)
    rows: list[ActionRow] = []
    if continuity.replay_openable:
        rows.append(
            ActionRow(
                action_id="action.open_replay",
                label="Open Replay",
                detail="Show the replay-open handoff command for the selected session.",
                command="/open selected",
                tone=open_replay_tone,
            )
        )
    if continuity.recovery_present:
        rows.append(
            ActionRow(
                action_id="action.resume_session",
                label="Resume Handoff",
                detail=(
                    "Show recovery/resume handoff status; Raygent resume is "
                    "not attached in this shell."
                ),
                command="/resume selected",
            )
        )
    return tuple(rows)


def _runtime_object_action_rows(
    selected_object_id: str | None,
    object_details: tuple[ObjectDetail, ...],
) -> tuple[ActionRow, ...]:
    selected_task = _selected_detail_id(
        selected_object_id,
        object_details,
        kind="task",
        title_prefix="Task:",
    )
    if selected_task is not None:
        return (
            ActionRow(
                action_id="action.task.unavailable",
                label="Task Actions Unavailable",
                detail=(
                    "Raygent has not exposed a runtime-owned task action seam "
                    f"for {selected_task}."
                ),
                command="",
                enabled=False,
                tone="disabled",
            ),
        )
    selected_worker = _selected_detail_id(
        selected_object_id,
        object_details,
        kind="worker",
        title_prefix="Worker:",
    )
    if selected_worker is not None:
        return (
            ActionRow(
                action_id="action.worker.unavailable",
                label="Worker Actions Unavailable",
                detail=(
                    "Raygent has not exposed a runtime-owned worker action seam "
                    f"for {selected_worker}."
                ),
                command="",
                enabled=False,
                tone="disabled",
            ),
        )
    return ()


_COMMAND_PALETTE_GROUPS = frozenset(
    ("model", "session", "search", "artifacts", "permissions", "selected")
)
_COMMAND_PALETTE_PREVIEW_LIMIT = 4


def _model_palette_rows(
    state: ProductShellState,
    *,
    preferred_provider_profile: str | None,
) -> tuple[CommandPaletteRow, ...]:
    rows: list[CommandPaletteRow] = [
        _palette_row(
            "model",
            "current",
            "Current Model",
            f"Current metadata-only provider/model is {state.provider_model}.",
            enabled=False,
            tone="disabled",
        ),
    ]
    for profile in model_provider_profile_rows(
        state,
        preferred_provider_profile=preferred_provider_profile,
    ):
        detail = profile.summary
        if profile.current:
            detail = f"current session profile; {detail}"
        elif profile.selected:
            detail = f"local preference; {detail}"
        rows.append(
            _palette_row(
                "model",
                profile.profile_id,
                profile.label,
                detail,
                command=profile.command,
                tone="primary" if profile.selected else "normal",
                selected=profile.selected,
            )
        )
    return tuple(rows)


def _session_palette_rows(
    state: ProductShellState,
    *,
    search_query: str,
) -> tuple[CommandPaletteRow, ...]:
    action_rows = _actions_by_id(state.actions)
    rows: list[CommandPaletteRow] = [
        _palette_row(
            "session",
            "sessions",
            "Sessions",
            f"List {len(state.sessions)} session row(s).",
            command="/sessions",
            enabled=bool(state.sessions),
            tone="primary" if state.sessions else "disabled",
        ),
        _palette_row(
            "session",
            "objects",
            "Objects",
            f"List {len(state.object_details)} selectable object(s).",
            command="/objects",
            enabled=bool(state.object_details),
        ),
    ]
    for index, session in enumerate(
        state.sessions[:_COMMAND_PALETTE_PREVIEW_LIMIT],
        1,
    ):
        rows.append(
            _palette_row(
                "session",
                f"session_{index}",
                f"Select {session.title}",
                _session_palette_detail(session),
                command=_select_command(session.object_key),
                tone="primary" if session.session_id == state.session_id else "normal",
                selected=session.session_id == state.session_id,
            )
        )
    for action_id in (
        "action.refresh",
        "action.abort",
        "action.open_replay",
        "action.resume_session",
    ):
        row = action_rows.get(action_id)
        if row is not None:
            rows.append(_palette_row_from_action("session", row))
    rows.append(_reset_palette_row("session", state, search_query=search_query))
    return tuple(rows)


def _search_palette_rows(
    state: ProductShellState,
    *,
    search_query: str,
    search_matches: tuple[SearchMatch, ...],
) -> tuple[CommandPaletteRow, ...]:
    search_active = bool(search_query.strip())
    rows: list[CommandPaletteRow] = [
        _palette_row(
            "search",
            "query",
            "Search",
            "Type /search <query> in the composer.",
            command="/search ",
            enabled=False,
            tone="disabled",
        ),
        _palette_row(
            "search",
            "matches",
            "Show Matches",
            (
                f"Show current safe matches for {search_query.strip()}."
                if search_active
                else "Run a safe search first."
            ),
            command="/matches",
            enabled=search_active,
            tone="primary" if search_active else "disabled",
        ),
    ]
    for index, match in enumerate(
        search_matches[:_COMMAND_PALETTE_PREVIEW_LIMIT],
        1,
    ):
        rows.append(
            _palette_row(
                "search",
                f"match_{index}",
                match.title,
                _compact_detail(match.excerpt),
                command=_select_command(match.object_key),
            )
        )
    rows.append(_reset_palette_row("search", state, search_query=search_query))
    return tuple(rows)


def _artifact_palette_rows(state: ProductShellState) -> tuple[CommandPaletteRow, ...]:
    selected = state.selected_detail
    selected_artifact = selected if selected is not None and selected.kind == "artifact" else None
    rows: list[CommandPaletteRow] = [
        _palette_row(
            "artifacts",
            "list",
            "Artifacts",
            f"List {len(state.artifacts)} artifact row(s).",
            command="/artifacts",
            enabled=bool(state.artifacts),
            tone="primary" if state.artifacts else "disabled",
        ),
        _palette_row(
            "artifacts",
            "export_selected",
            "Export Selected Artifact",
            (
                f"Export safe summary for {selected_artifact.object_id}."
                if selected_artifact is not None
                else "Select an artifact first."
            ),
            command="/export selected",
            enabled=selected_artifact is not None,
            tone="primary" if selected_artifact is not None else "disabled",
        ),
    ]
    for index, artifact in enumerate(
        state.artifacts[:_COMMAND_PALETTE_PREVIEW_LIMIT],
        1,
    ):
        selected_row = (
            state.selected_detail is not None
            and state.selected_detail.object_key == artifact.object_key
        )
        rows.append(
            _palette_row(
                "artifacts",
                f"artifact_{index}",
                f"Select {artifact.kind}: {artifact.artifact_id}",
                _artifact_palette_detail(artifact),
                command=_select_command(artifact.object_key),
                tone="primary" if selected_row else "normal",
                selected=selected_row,
            )
        )
    return tuple(rows)


def _permission_palette_rows(
    state: ProductShellState,
    *,
    allow_live_permission_commands: bool,
) -> tuple[CommandPaletteRow, ...]:
    rows = [
        _palette_row_from_action("permissions", row)
        for row in state.actions
        if row.action_id in {
            "action.permission.allow",
            "action.permission.deny",
        }
    ]
    can_decide = (
        allow_live_permission_commands
        and _active_session_has_capability(state, "permission.decide")
    )
    for index, detail in enumerate(
        _pending_permission_details(state)[:_COMMAND_PALETTE_PREVIEW_LIMIT],
        1,
    ):
        selected_row = state.selected_object_id == detail.object_key
        rows.append(
            _palette_row(
                "permissions",
                f"permission_{index}",
                f"Select Permission {detail.object_id}",
                _permission_palette_detail(detail),
                command=_select_command(detail.object_key),
                tone="primary" if selected_row else "normal",
                selected=selected_row,
            )
        )
        if can_decide and detail.session_id == state.session_id:
            rows.extend(
                (
                    _palette_row(
                        "permissions",
                        f"allow_{index}",
                        f"Allow {detail.object_id}",
                        "Route through existing /allow command path.",
                        command=f"/allow {detail.object_id}",
                        tone="primary",
                    ),
                    _palette_row(
                        "permissions",
                        f"deny_{index}",
                        f"Deny {detail.object_id}",
                        "Route through existing /deny command path.",
                        command=f"/deny {detail.object_id}",
                        tone="danger",
                    ),
                )
            )
    if rows:
        return tuple(rows)
    return (
        _palette_row(
            "permissions",
            "unavailable",
            "Permission Decisions",
            "No active permission decision action is available.",
            enabled=False,
            tone="disabled",
        ),
    )


def _selected_palette_rows(state: ProductShellState) -> tuple[CommandPaletteRow, ...]:
    selected = state.selected_detail
    if selected is None:
        return (
            _palette_row(
                "selected",
                "none",
                "Selected Object",
                "Select a message, trail, session, artifact, task, or permission first.",
                enabled=False,
                tone="disabled",
            ),
        )
    rows: list[CommandPaletteRow] = [
        _palette_row(
            "selected",
            "current",
            "Selected Detail",
            f"{selected.kind}: {selected.object_id} is open in the shelf.",
            enabled=False,
            tone="disabled",
        ),
        _palette_row(
            "selected",
            "export",
            "Export Selected",
            f"Export safe summary for {selected.kind}: {selected.object_id}.",
            command="/export selected",
            tone="primary",
        ),
    ]
    for action in state.actions:
        if _action_targets_selected(action):
            rows.append(_palette_row_from_action("selected", action))
    return tuple(rows)


def _select_command(object_key: str) -> str:
    return f"/select {object_key}"


def _session_palette_detail(row: SessionRow) -> str:
    parts = (
        row.kind,
        row.status or "unknown",
        row.repo or row.provider_model or row.session_id,
    )
    return " | ".join(part for part in parts if part)


def _artifact_palette_detail(row: ArtifactRow) -> str:
    parts = (
        row.status or "unknown",
        row.summary or row.owner_id or row.session_id,
    )
    return _compact_detail(" | ".join(part for part in parts if part))


def _permission_palette_detail(detail: ObjectDetail) -> str:
    state_line = next(
        (line for line in detail.lines if line.startswith("state: ")),
        "",
    )
    tool_line = next(
        (line for line in detail.lines if line.startswith("tool: ")),
        "",
    )
    return _compact_detail(
        " | ".join(line for line in (state_line, tool_line) if line)
    )


def _active_session_has_capability(
    state: ProductShellState,
    capability: str,
) -> bool:
    active = next(
        (row for row in state.sessions if row.session_id == state.session_id),
        None,
    )
    return active is not None and capability in active.capabilities


def _pending_permission_details(state: ProductShellState) -> tuple[ObjectDetail, ...]:
    return tuple(
        detail
        for detail in state.object_details
        if detail.kind == "permission" and "state: pending" in detail.lines
    )


def _compact_detail(value: str, *, max_length: int = 96) -> str:
    if len(value) <= max_length:
        return value
    return f"{value[: max_length - 3]}..."


def _reset_palette_row(
    group_id: str,
    state: ProductShellState,
    *,
    search_query: str,
) -> CommandPaletteRow:
    has_context = bool(search_query.strip()) or state.selected_detail is not None
    return _palette_row(
        group_id,
        "reset",
        "Reset View",
        (
            "Clear selection and safe search filters."
            if has_context
            else "No selection or safe search filter is active."
        ),
        command="/reset",
        enabled=has_context,
        tone="normal" if has_context else "disabled",
    )


def _actions_by_id(rows: tuple[ActionRow, ...]) -> dict[str, ActionRow]:
    return {row.action_id: row for row in rows}


def _action_targets_selected(row: ActionRow) -> bool:
    text = f"{row.label} {row.detail} {row.command}".casefold()
    return "selected" in text


def _palette_row_from_action(
    group_id: str,
    row: ActionRow,
) -> CommandPaletteRow:
    return _palette_row(
        group_id,
        row.action_id,
        row.label,
        row.detail,
        command=row.command,
        enabled=row.enabled,
        tone=row.tone,
        source_action_id=row.action_id,
    )


def _palette_row(
    group_id: str,
    action_id: str,
    label: str,
    detail: str,
    *,
    command: str = "",
    enabled: bool = True,
    tone: ActionTone = "normal",
    source_action_id: str = "",
    selected: bool = False,
) -> CommandPaletteRow:
    return CommandPaletteRow(
        group_id=group_id,
        action_id=action_id,
        label=label,
        detail=detail,
        command=command,
        enabled=enabled,
        tone=tone if enabled else "disabled",
        source_action_id=source_action_id,
        selected=selected,
    )


def _action_detail(row: ActionRow) -> ObjectDetail:
    return ObjectDetail(
        object_id=row.action_id,
        kind="action",
        title=f"Action: {row.label}",
        lines=_clean_lines(
            f"state: {'enabled' if row.enabled else 'disabled'}",
            f"command: {row.command or 'not available'}",
            f"detail: {row.detail}",
        ),
        event_id=row.action_id,
        object_key=row.object_key,
    )


def _selected_replay_handoff_command(
    selected_object_id: str | None,
    sessions: tuple[SessionRow, ...],
) -> str | None:
    row = _selected_session_row(selected_object_id, sessions)
    if row is None:
        return None
    return session_replay_handoff_command(row)


def _selected_session_row(
    selected_object_id: str | None,
    sessions: tuple[SessionRow, ...],
) -> SessionRow | None:
    if selected_object_id is None:
        return None
    return next(
        (session for session in sessions if session.object_key == selected_object_id),
        None,
    )


def _selected_pending_permission_id(
    selected_object_id: str | None,
    object_details: tuple[ObjectDetail, ...],
    *,
    session_id: str,
) -> str | None:
    return _selected_detail_id(
        selected_object_id,
        object_details,
        kind="permission",
        title_prefix="Permission:",
        session_id=session_id,
    )


def _selected_detail_id(
    selected_object_id: str | None,
    object_details: tuple[ObjectDetail, ...],
    *,
    kind: str,
    title_prefix: str,
    session_id: str | None = None,
) -> str | None:
    if selected_object_id is None:
        return None
    detail = next(
        (item for item in object_details if item.object_key == selected_object_id),
        None,
    )
    if detail is None or detail.kind != kind:
        return None
    if session_id is not None and detail.session_id != session_id:
        return None
    if not detail.title.startswith(title_prefix):
        return None
    return detail.object_id


def _upsert_object_detail(
    details: list[ObjectDetail],
    indexes: dict[str, int],
    detail: ObjectDetail,
) -> None:
    resolved_detail = _detail_with_key(detail)
    existing = indexes.get(resolved_detail.object_key)
    if existing is None:
        indexes[resolved_detail.object_key] = len(details)
        details.append(resolved_detail)
        return
    details[existing] = resolved_detail


def _detail_with_key(detail: ObjectDetail) -> ObjectDetail:
    if detail.object_key:
        return detail
    return replace(
        detail,
        object_key=_object_key(
            detail.kind,
            detail.object_id,
            session_id=detail.session_id,
        ),
    )


def _message_detail(
    *,
    object_id: str,
    role: str,
    text: str,
    event_id: str,
    turn_id: str | None,
    session_id: str,
) -> ObjectDetail:
    return ObjectDetail(
        object_id=object_id,
        kind="message",
        title=f"Message: {role}",
        lines=_clean_lines(
            f"turn: {turn_id or 'unknown'}",
            text,
        ),
        event_id=event_id,
        session_id=session_id,
    )


def _clean_lines(*lines: str | None) -> tuple[str, ...]:
    return tuple(line for line in lines if line)


def _duration_line(duration_ms: int | None) -> str | None:
    if duration_ms is None:
        return None
    return f"duration: {duration_ms}ms"


def _count_line(label: str, value: int | None) -> str | None:
    if value is None:
        return None
    return f"{label}: {value}"


def _choices_line(choices: tuple[object, ...]) -> str | None:
    values: list[str] = []
    for choice in choices:
        label = str(getattr(choice, "label", "") or "").strip()
        choice_id = str(getattr(choice, "id", "") or "").strip()
        if not label and not choice_id:
            continue
        if choice_id and label:
            values.append(f"{label} [{choice_id}]")
        else:
            values.append(label or choice_id)
    if not values:
        return None
    return f"choices: {', '.join(values)}"


def _permission_action_line(request_id: str) -> str:
    return f"actions: /allow {request_id} [reason] | /deny {request_id} [reason]"


def _session_handoff_line(row: SessionRow) -> str | None:
    command = session_replay_handoff_command(row)
    if command is None:
        return None
    return f"open replay: {command}"


def session_replay_handoff_command(row: SessionRow) -> str | None:
    transcript_path = _metadata_value(row.metadata, "transcript_path")
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    parent = str(PurePath(transcript_path).parent)
    if not parent or parent == ".":
        return None
    return (
        "raygent-tui control "
        f"--base-dir {shell_quote(parent)} "
        f"--session-id {shell_quote(row.session_id)}"
    )


def _metadata_value(
    metadata: tuple[tuple[str, object], ...],
    key: str,
) -> object | None:
    return next((value for item_key, value in metadata if item_key == key), None)


def _notice_tone(severity: str) -> ActivityTone:
    if severity == "error":
        return "error"
    if severity == "warning":
        return "waiting"
    return "info"


def _status_from_notice(event: StatusNoticeEvent) -> str:
    text = f"{event.title} {event.detail}".casefold()
    if "waiting for permission" in text:
        return "waiting for permission"
    if "waiting for approval" in text:
        return "waiting for approval"
    if "aborted" in text:
        return "aborted"
    if "failed" in text:
        return "failed"
    if "running" in text:
        return "running"
    if "ready" in text:
        return "ready"
    return event.title


def _metadata_lines(metadata: tuple[tuple[str, object], ...]) -> tuple[str, ...]:
    lines: list[str] = []
    safe_metadata = _safe_metadata(metadata)
    recovery_descriptor = _is_recovery_session_update(safe_metadata)
    lines.extend(_runtime_identity_detail_lines(safe_metadata))
    for key, value in safe_metadata:
        if _is_runtime_identity_metadata_key(key):
            continue
        if recovery_descriptor and key in _RECOVERY_DESCRIPTOR_METADATA_KEYS:
            continue
        lines.append(f"{key}: {value}")
    return tuple(lines)


def _runtime_identity_detail_lines(
    metadata: tuple[tuple[str, object], ...],
) -> tuple[str, ...]:
    values = dict(metadata)
    lines: list[str] = []
    descriptor_count = _metadata_int(values, "runtime_identity_descriptor_count")
    descriptor_kinds = _metadata_str(values, "runtime_identity_descriptor_kinds")
    schema_version = _metadata_int(values, "runtime_identity_schema_version")
    if values.get("runtime_identity") is True or descriptor_count is not None:
        summary_parts: list[str] = []
        if descriptor_count is not None:
            summary_parts.append(f"{descriptor_count} descriptor(s)")
        else:
            summary_parts.append("available")
        if descriptor_kinds:
            summary_parts.append(f"kinds={descriptor_kinds}")
        if schema_version is not None:
            summary_parts.append(f"schema={schema_version}")
        if values.get("runtime_identity_truncated") is True:
            summary_parts.append("truncated")
        lines.append(f"runtime identity: {', '.join(summary_parts)}")
        warnings = _metadata_str(values, "runtime_identity_warnings")
        warning_count = _metadata_int(values, "runtime_identity_warning_count")
        if warnings:
            lines.append(f"runtime identity warnings: {warnings}")
        elif warning_count:
            lines.append(f"runtime identity warnings: {warning_count}")
        reference_ids = _metadata_str(values, "runtime_identity_reference_ids")
        if reference_ids:
            lines.append(f"runtime identity refs: {reference_ids}")

    descriptor_type = _metadata_str(values, "runtime_descriptor_type")
    ref_kind = _metadata_str(values, "runtime_ref_kind")
    ref_id = _metadata_str(values, "runtime_ref_id")
    if descriptor_type or ref_kind or ref_id:
        if ref_kind and ref_id:
            ref = f"{ref_kind}:{ref_id}"
        else:
            ref = ref_kind or ref_id or "unknown"
        label = descriptor_type or ref_kind or "object"
        lines.append(f"runtime descriptor: {label} ({ref})")
        native_status = _metadata_str(values, "runtime_native_status")
        lifecycle = _metadata_str(values, "runtime_lifecycle_category")
        if native_status and lifecycle and native_status != lifecycle:
            lines.append(f"runtime lifecycle: {native_status} ({lifecycle})")
        elif native_status or lifecycle:
            lines.append(f"runtime lifecycle: {native_status or lifecycle}")
        provenance = _runtime_identity_provenance_parts(values)
        if provenance:
            lines.append(f"runtime provenance: {', '.join(provenance)}")
        if descriptor_type == "recovery" or ref_kind == "recovery":
            recovery = _runtime_identity_recovery_parts(values)
            lines.append(
                f"runtime recovery: {', '.join(recovery) if recovery else 'present'}"
            )
    return tuple(lines)


def _runtime_identity_recovery_parts(values: dict[str, object]) -> tuple[str, ...]:
    parts: list[str] = []
    transcript_path_present = _metadata_bool(values, "transcript_path_present")
    if transcript_path_present is not None:
        parts.append(f"transcript={'present' if transcript_path_present else 'missing'}")
    warning_count = _metadata_int(values, "warning_count")
    if warning_count:
        parts.append(f"warnings={warning_count}")
    restored_route_count = _metadata_int(values, "restored_route_count")
    if restored_route_count:
        parts.append(f"routes={restored_route_count}")
    task_output_status_count = _metadata_int(values, "task_output_status_count")
    if task_output_status_count:
        parts.append(f"task_outputs={task_output_status_count}")
    improvement_chain_status = _metadata_str(values, "improvement_chain_status")
    if improvement_chain_status:
        parts.append(f"improvement={improvement_chain_status}")
    return tuple(parts)


def _runtime_identity_provenance_parts(values: dict[str, object]) -> tuple[str, ...]:
    parts: list[str] = []
    for label, key in (
        ("task", "runtime_provenance_task_id"),
        ("goal", "runtime_provenance_goal_id"),
        ("tool_use", "runtime_provenance_tool_use_id"),
        ("tool_use", "tool_use_id"),
        ("entry", "runtime_provenance_transcript_entry_id"),
        ("event", "runtime_provenance_event_id"),
        ("runtime_session", "runtime_session_id"),
        ("agent", "runtime_agent_id"),
    ):
        value = _metadata_str(values, key)
        if value:
            parts.append(f"{label}={value}")
    return tuple(dict.fromkeys(parts))


def _metadata_str(values: dict[str, object], key: str) -> str | None:
    value = values.get(key)
    return value if isinstance(value, str) and value else None


def _metadata_int(values: dict[str, object], key: str) -> int | None:
    value = values.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def _metadata_bool(values: dict[str, object], key: str) -> bool | None:
    value = values.get(key)
    return value if isinstance(value, bool) else None


def _is_runtime_identity_metadata_key(key: str) -> bool:
    return key in _RUNTIME_IDENTITY_METADATA_KEYS or any(
        key.startswith(prefix) for prefix in _RUNTIME_IDENTITY_METADATA_PREFIXES
    )


def _artifact_catalog_search_values(row: ArtifactRow) -> tuple[object, ...]:
    catalog = _artifact_catalog_row(row)
    return (
        catalog.descriptor_type,
        catalog.runtime_ref,
        catalog.lifecycle,
        catalog.source_label,
        catalog.owner_id,
        catalog.store_kind,
        catalog.bytes_total,
        catalog.start_offset,
        catalog.bytes_read,
        catalog.next_offset,
        *catalog.facets,
    )


def _metadata_search_values(metadata: tuple[tuple[str, object], ...]) -> tuple[object, ...]:
    values: list[object] = []
    for key, value in _safe_metadata(metadata):
        values.extend((key, value))
    return tuple(values)


def _safe_metadata(
    metadata: tuple[tuple[str, object], ...],
) -> tuple[tuple[str, object], ...]:
    values: list[tuple[str, object]] = []
    for key, value in metadata:
        if is_unsafe_metadata_key(key):
            continue
        if isinstance(value, str | int | float | bool) or value is None:
            values.append((key, value))
    return tuple(values)


def _metadata_turn_id(metadata: tuple[tuple[str, object], ...]) -> str:
    for key, value in _safe_metadata(metadata):
        if key in {"turn_id", "runtime_provenance_turn_id"} and isinstance(value, str):
            return value
    return ""


def _normalize_search_query(query: str | None) -> str:
    return " ".join((query or "").casefold().split())


def _search_match(query: str, *values: object) -> bool:
    return any(query in str(value).casefold() for value in values if value)


def _first_matching_line(query: str, lines: tuple[str, ...]) -> str | None:
    return next((line for line in lines if query in line.casefold()), None)


def _provider_model(provider_profile: str | None, model: str | None) -> str:
    provider = provider_profile or "custom"
    return f"{provider}:{model}" if model else provider


def _selected_model_profile_id(
    state: ProductShellState,
    *,
    preferred_provider_profile: str | None,
) -> str:
    if preferred_provider_profile in PROVIDER_PROFILES:
        return preferred_provider_profile
    provider = state.provider_model.split(":", 1)[0].strip().casefold()
    for profile_id, profile in PROVIDER_PROFILES.items():
        if provider in {profile_id.casefold(), profile.label.casefold()}:
            return profile_id
    return ""


def _session_kind(
    capabilities: tuple[str, ...],
    *,
    discovery_mode: bool,
) -> SessionKind:
    if "prompt.submit" in capabilities or "turn.abort" in capabilities:
        return "live"
    if discovery_mode and "session.open" in capabilities:
        return "discovery"
    if "session.open" in capabilities:
        return "discovery"
    return "replay"


def _session_status(
    *,
    row_kind: SessionKind,
    state_status: str,
) -> str:
    if row_kind == "live":
        if state_status and state_status not in {"gateway ready", "session discovery"}:
            return state_status
        return "live"
    if row_kind == "discovery":
        return "discovered"
    return "replay"


def _tool_tone(status: str) -> ActivityTone:
    if status == "failed":
        return "error"
    if status in {"succeeded", "cancelled"}:
        return "success"
    return "info"


def _goal_tone(status: str) -> ActivityTone:
    if status in {"failed", "blocked", "cancelled"}:
        return "error"
    if status in {"complete", "paused", "budget_limited", "usage_limited"}:
        return "success"
    return "info"


def _task_tone(state: str) -> ActivityTone:
    if state in {"failed", "killed", "blocked", "error"}:
        return "error"
    if state in {"completed", "complete", "done", "succeeded"}:
        return "success"
    if state in {"pending", "waiting"}:
        return "waiting"
    return "info"


__all__ = [
    "ActionRow",
    "ActivityRow",
    "ArtifactCatalogRow",
    "ArtifactRow",
    "CatalogGroupRow",
    "CommandPaletteRow",
    "DiagnosticRow",
    "GoalRow",
    "InspectorSummary",
    "ModelProviderProfileRow",
    "ObjectDetail",
    "ProductShellState",
    "SearchMatch",
    "SessionKind",
    "SessionContinuityRow",
    "SessionRow",
    "ShellSearchResult",
    "TaskRow",
    "TurnTrailItem",
    "TurnTrailRow",
    "TranscriptRow",
    "TranscriptStatus",
    "WorkerRow",
    "artifact_catalog_rows",
    "build_shell_state",
    "catalog_group_rows",
    "command_palette_rows",
    "inspector_summary_for_detail",
    "model_provider_profile_rows",
    "object_detail_for_id",
    "object_navigation_rows",
    "search_shell_state",
    "select_shell_object",
    "session_continuity_rows",
    "session_replay_handoff_command",
    "turn_trail_rows",
]
