from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from typing import Literal, TypeAlias, Union
from urllib.parse import quote

from raygent_tui.product.events import Metadata


ObjectKind: TypeAlias = Literal[
    "action",
    "activity",
    "session",
    "turn",
    "message",
    "tool",
    "permission",
    "approval",
    "artifact",
    "run",
    "goal",
    "task",
    "worker",
    "status",
    "error",
    "diagnostic",
]
GoalAction: TypeAlias = Literal[
    "start",
    "resume",
    "pause",
    "cancel",
    "status",
    "run_until_idle",
]


@dataclass(frozen=True)
class ProductObjectKey:
    kind: str
    object_id: str
    session_id: str = ""

    @property
    def value(self) -> str:
        return product_object_key(
            self.kind,
            self.object_id,
            session_id=self.session_id,
        )

    def __str__(self) -> str:
        return self.value


def product_object_key(
    kind: str,
    object_id: str,
    *,
    session_id: str = "",
) -> str:
    """Encode the stable product-layer object identity used by the shell."""
    return "pok:" + ":".join(
        quote(part, safe="")
        for part in (kind, session_id, object_id)
    )


@dataclass(frozen=True)
class SubmitPromptCommand:
    command_id: str
    prompt: str
    session_id: str | None = None
    cwd: str | None = None
    context_refs: tuple[str, ...] = ()
    type: Literal["prompt.submit"] = field(default="prompt.submit", init=False)


@dataclass(frozen=True)
class AbortTurnCommand:
    command_id: str
    session_id: str
    turn_id: str | None = None
    reason: str = ""
    type: Literal["turn.abort"] = field(default="turn.abort", init=False)


@dataclass(frozen=True)
class RefreshLiveCommand:
    command_id: str
    session_id: str | None = None
    type: Literal["live.refresh"] = field(default="live.refresh", init=False)


@dataclass(frozen=True)
class TranscriptSearchCommand:
    command_id: str
    query: str
    session_id: str | None = None
    max_results: int = 5
    include_all_sidechains: bool = False
    type: Literal["transcript.search"] = field(default="transcript.search", init=False)


@dataclass(frozen=True)
class TaskOutputInspectCommand:
    command_id: str
    task_id: str
    session_id: str | None = None
    max_bytes: int = 4096
    include_preview: bool = True
    max_preview_chars: int = 240
    type: Literal["task_output.inspect"] = field(
        default="task_output.inspect",
        init=False,
    )


@dataclass(frozen=True)
class GoalActionCommand:
    command_id: str
    action: GoalAction
    session_id: str | None = None
    objective: str | None = None
    goal_id: str | None = None
    reason: str = ""
    max_continuations: int | None = None
    type: Literal["goal.action"] = field(default="goal.action", init=False)


@dataclass(frozen=True)
class PermissionDecisionCommand:
    command_id: str
    request_id: str
    decision: Literal["allow", "deny"]
    reason: str = ""
    choice_id: str | None = None
    type: Literal["permission.decide"] = field(default="permission.decide", init=False)


@dataclass(frozen=True)
class ApprovalDecisionCommand:
    command_id: str
    request_id: str
    decision: Literal["approve", "reject"]
    reason: str = ""
    choice_id: str | None = None
    type: Literal["approval.decide"] = field(default="approval.decide", init=False)


@dataclass(frozen=True)
class ResumeSessionCommand:
    command_id: str
    session_id: str
    type: Literal["session.resume"] = field(default="session.resume", init=False)


@dataclass(frozen=True)
class SelectObjectCommand:
    command_id: str
    object_id: str
    object_kind: ObjectKind
    type: Literal["object.select"] = field(default="object.select", init=False)


@dataclass(frozen=True)
class ExportSummaryCommand:
    command_id: str
    object_id: str
    object_kind: ObjectKind
    destination: str | None = None
    type: Literal["summary.export"] = field(default="summary.export", init=False)


@dataclass(frozen=True)
class SetModelProfileCommand:
    command_id: str
    provider_profile: str
    model: str | None = None
    provider_ref: str | None = None
    metadata: Metadata = ()
    type: Literal["model_profile.set"] = field(default="model_profile.set", init=False)


ProductCommand: TypeAlias = Union[
    SubmitPromptCommand,
    AbortTurnCommand,
    RefreshLiveCommand,
    TranscriptSearchCommand,
    TaskOutputInspectCommand,
    GoalActionCommand,
    PermissionDecisionCommand,
    ApprovalDecisionCommand,
    ResumeSessionCommand,
    SelectObjectCommand,
    ExportSummaryCommand,
    SetModelProfileCommand,
]


def command_to_dict(command: ProductCommand) -> dict[str, object]:
    if not is_dataclass(command):
        raise TypeError(f"expected dataclass instance, got {type(command).__name__}")
    result: dict[str, object] = {}
    for field in fields(command):
        raw_value = getattr(command, field.name)
        if field.name == "metadata":
            result[field.name] = _metadata_to_dict(raw_value)
        else:
            result[field.name] = _to_jsonish(raw_value)
    return result


def _to_jsonish(value: object) -> object:
    if is_dataclass(value):
        return {field.name: _to_jsonish(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, tuple):
        return [_to_jsonish(item) for item in value]
    if isinstance(value, list):
        return [_to_jsonish(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_jsonish(item_value) for key, item_value in value.items()}
    return value


def _metadata_to_dict(value: object) -> dict[str, object]:
    if not isinstance(value, tuple):
        return {}
    return {
        str(key): _to_jsonish(item_value)
        for key, item_value in value
        if isinstance(key, str)
    }


__all__ = [
    "AbortTurnCommand",
    "ApprovalDecisionCommand",
    "ExportSummaryCommand",
    "GoalAction",
    "GoalActionCommand",
    "ObjectKind",
    "PermissionDecisionCommand",
    "ProductCommand",
    "ProductObjectKey",
    "RefreshLiveCommand",
    "ResumeSessionCommand",
    "SelectObjectCommand",
    "SetModelProfileCommand",
    "SubmitPromptCommand",
    "TaskOutputInspectCommand",
    "TranscriptSearchCommand",
    "command_to_dict",
    "product_object_key",
]
