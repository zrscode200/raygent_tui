from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass, replace
from inspect import isawaitable
from typing import Any

from raygent_tui.domain import DecisionSummary, OperatorSession, SessionSummary, TimelineEvent


PermissionDecisionResponder = Callable[[DecisionSummary, object], object]


@dataclass(frozen=True)
class OperatorAllowDecision:
    behavior: str = "allow"
    message: str = "operator allowed"
    decision_reason: str = "operator"
    updated_input: object = None
    tool_use_id: str | None = None
    accept_feedback: str | None = None


@dataclass(frozen=True)
class OperatorDenyDecision:
    behavior: str = "deny"
    message: str = "operator denied"
    decision_reason: str = "operator"


class OperatorPermissionDecisionFlow:
    """Raygent PermissionHandler-compatible adapter for operator decisions.

    Raygent still owns permission resolution. This class is the interactive
    handler seam: Raygent calls ``ask(request)``, the TUI presents the request
    as a ``DecisionSummary``, and the injected responder returns a Raygent
    ``PermissionDecision``-shaped object back to Raygent.
    """

    def __init__(
        self,
        responder: PermissionDecisionResponder,
        *,
        session_id: str | None = None,
        label: str | None = None,
        clock: Callable[[], float | None] | None = None,
    ) -> None:
        self._responder = responder
        self._default_session_id = session_id or "live"
        self._label = label
        self._clock = clock or (lambda: None)
        self._timeline: list[TimelineEvent] = []
        self._decisions: dict[str, DecisionSummary] = {}
        self._decision_sessions: dict[str, str] = {}
        self._raw_entries: list[Mapping[str, object]] = []
        self._sequence = 0

    async def ask(self, request: object) -> object:
        """Handle Raygent's permission ``ask`` request and return its decision."""

        sequence = self._next_sequence()
        source_id = _request_source_id(request, sequence)
        session_id = _request_session_id(request, self._default_session_id)
        pending = decision_summary_from_permission_request(
            request,
            source_id=source_id,
            state="pending",
        )
        self._decisions[pending.id] = pending
        self._decision_sessions[pending.id] = session_id
        self._timeline.append(
            _timeline_event(
                pending,
                phase="request",
                title=f"Permission requested{_tool_suffix(pending.tool_name)}",
                severity="warning",
                created_at=self._clock(),
                session_id=session_id,
                debug={
                    "phase": "request",
                    "request": _raw_mapping(request),
                },
            )
        )
        self._raw_entries.append(
            {
                "type": "permission_request",
                "session_id": session_id,
                "decision_id": pending.id,
                "source_id": source_id,
                "request": _raw_mapping(request),
            }
        )

        response = self._responder(pending, request)
        if isawaitable(response):
            response = await response
        behavior = _decision_behavior(response)
        if not _is_raygent_permission_decision(response, behavior):
            raise TypeError(
                "operator permission responder must return a Raygent "
                "PermissionDecision-shaped allow or deny object"
            )

        resolved = _resolved_summary(pending, response, behavior=behavior)
        self._decisions[resolved.id] = resolved
        self._decision_sessions[resolved.id] = session_id
        self._timeline.append(
            _timeline_event(
                resolved,
                phase="decision",
                title=f"Permission {resolved.state}{_tool_suffix(resolved.tool_name)}",
                severity="warning" if resolved.state == "denied" else "info",
                created_at=self._clock(),
                session_id=session_id,
                debug={
                    "phase": "decision",
                    "request": _raw_mapping(request),
                    "response": _raw_mapping(response),
                },
            )
        )
        self._raw_entries.append(
            {
                "type": "permission_decision",
                "session_id": session_id,
                "decision_id": resolved.id,
                "source_id": source_id,
                "behavior": behavior,
                "response": _raw_mapping(response),
            }
        )
        return response

    def list_sessions(self) -> tuple[SessionSummary, ...]:
        return tuple(self._summary_for(session_id) for session_id in self._session_ids())

    def get_session(self, session_id: str) -> OperatorSession:
        return OperatorSession(
            summary=self._summary_for(session_id),
            timeline=self.timeline(session_id),
            decisions=self.decisions(session_id),
        )

    def timeline(self, session_id: str) -> tuple[TimelineEvent, ...]:
        return tuple(
            event
            for event in self._timeline
            if event.debug.get("session_id", self._default_session_id) == session_id
        )

    def decisions(self, session_id: str) -> tuple[DecisionSummary, ...]:
        return tuple(
            decision
            for decision in self._decisions.values()
            if self._decision_sessions.get(decision.id, self._default_session_id)
            == session_id
        )

    def raw_entries(self, session_id: str) -> tuple[Mapping[str, object], ...]:
        return tuple(
            entry
            for entry in self._raw_entries
            if entry.get("session_id") == session_id
        )

    def _summary_for(self, session_id: str) -> SessionSummary:
        timeline = self.timeline(session_id)
        created_values = tuple(
            event.created_at for event in timeline if event.created_at is not None
        )
        return SessionSummary(
            id=session_id,
            source="live",
            label=self._label,
            started_at=min(created_values) if created_values else None,
            updated_at=max(created_values) if created_values else None,
        )

    def _session_ids(self) -> tuple[str, ...]:
        session_ids = set(self._decision_sessions.values())
        return tuple(sorted(session_ids or {self._default_session_id}))

    def _next_sequence(self) -> int:
        current = self._sequence
        self._sequence += 1
        return current


def decision_summary_from_permission_request(
    request: object,
    *,
    source_id: str | None = None,
    state: str = "pending",
) -> DecisionSummary:
    decision = _get(request, "decision")
    tool = _get(request, "tool")
    tool_name = _str(_get(tool, "name")) or _str(_get(request, "tool_name")) or "tool"
    tool_input = _input_mapping(_get(request, "input"))
    tool_use_context = _get(request, "tool_use_context")
    permission_context = _get(request, "permission_context")
    request_source_id = source_id or _request_source_id(request, 0)
    prompt = (
        _str(_get(decision, "message"))
        or _str(_get(request, "description"))
        or f"Permission required for {tool_name}"
    )
    reason = _decision_reason(decision)
    affected_scope = (
        _str(_get(decision, "blocked_path"))
        or _str(tool_input.get("path"))
        or _str(_get(tool_use_context, "cwd"))
        or ""
    )
    mode = _str(_get(permission_context, "mode"))
    detail_parts = [
        _str(_get(request, "description")) or "",
        f"reason={reason}" if reason else "",
        f"scope={affected_scope}" if affected_scope else "",
        f"mode={mode}" if mode else "",
    ]
    return DecisionSummary(
        id=f"permission:{request_source_id}",
        prompt=prompt,
        state=state,  # type: ignore[arg-type]
        kind="permission",
        detail=", ".join(part for part in detail_parts if part),
        source_id=request_source_id,
        agent_id=_str(_get(tool_use_context, "agent_id")),
        reason=reason,
        tool_name=tool_name,
        tool_input=tool_input,
        affected_scope=affected_scope,
        choices=_permission_choices(decision),
    )


def _resolved_summary(
    pending: DecisionSummary,
    response: object,
    *,
    behavior: str,
) -> DecisionSummary:
    response_message = _str(_get(response, "message")) or ""
    response_reason = _decision_reason(response)
    state = _state_from_behavior(behavior)
    detail_parts = [
        pending.detail,
        f"response={behavior}",
        response_message,
        f"reason={response_reason}" if response_reason else "",
    ]
    updated_input = _input_mapping(_get(response, "updated_input"))
    if updated_input:
        detail_parts.append(f"updated_input={dict(updated_input)}")
    return replace(
        pending,
        state=state,  # type: ignore[arg-type]
        detail=", ".join(part for part in detail_parts if part),
    )


def _timeline_event(
    summary: DecisionSummary,
    *,
    phase: str,
    title: str,
    severity: str,
    created_at: float | None,
    session_id: str,
    debug: Mapping[str, object],
) -> TimelineEvent:
    return TimelineEvent(
        id=f"{summary.id}:{phase}",
        kind="runtime.permission",
        title=title,
        detail=summary.detail,
        severity=severity,  # type: ignore[arg-type]
        created_at=created_at,
        agent_id=summary.agent_id,
        source_type=f"permission.{phase}",
        source_id=summary.source_id,
        debug={
            **debug,
            "session_id": session_id,
            "decision": {
                "id": summary.id,
                "state": summary.state,
                "tool_name": summary.tool_name,
                "tool_input": dict(summary.tool_input),
                "affected_scope": summary.affected_scope,
                "choices": summary.choices,
            },
        },
    )


def _request_source_id(request: object, sequence: int) -> str:
    return (
        _str(_get(request, "tool_use_id"))
        or _str(_get(request, "id"))
        or _str(_get(request, "request_id"))
        or f"permission-{sequence:04d}"
    )


def _request_session_id(request: object, fallback: str) -> str:
    tool_use_context = _get(request, "tool_use_context")
    return (
        _str(_get(tool_use_context, "session_id"))
        or _str(_get(request, "session_id"))
        or fallback
    )


def _permission_choices(decision: object) -> tuple[str, ...]:
    choices = ["allow", "deny"]
    for suggestion in _sequence(_get(decision, "suggestions")):
        text = _permission_choice_label(suggestion)
        if text and not _is_bypass_permission_choice(text):
            choices.append(text)
    return tuple(dict.fromkeys(choices))


def _permission_choice_label(suggestion: object) -> str:
    text = (
        _str(suggestion)
        or _str(_get(suggestion, "label"))
        or _str(_get(suggestion, "title"))
    )
    if text:
        return text

    suggestion_type = _str(_get(suggestion, "type"))
    destination = _str(_get(suggestion, "destination"))
    if suggestion_type == "addRules":
        return _rule_update_label("add", suggestion, destination)
    if suggestion_type == "replaceRules":
        return _rule_update_label("replace", suggestion, destination)
    if suggestion_type == "removeRules":
        return _rule_update_label("remove", suggestion, destination)
    if suggestion_type == "setMode":
        mode = _str(_get(suggestion, "mode")) or "unknown"
        return _with_destination(f"set mode {mode}", destination)
    if suggestion_type == "addDirectories":
        return _directory_update_label("add directory", suggestion, destination)
    if suggestion_type == "removeDirectories":
        return _directory_update_label("remove directory", suggestion, destination)
    return _squash(str(suggestion))


def _is_bypass_permission_choice(label: str) -> bool:
    return "bypasspermissions" in label.replace("_", "").lower()


def _rule_update_label(action: str, suggestion: object, destination: str | None) -> str:
    behavior = _str(_get(suggestion, "behavior"))
    rule_action = f"{action} {behavior} rule" if behavior else f"{action} rule"
    rules = tuple(_rule_value_label(rule) for rule in _sequence(_get(suggestion, "rules")))
    detail = ", ".join(rule for rule in rules if rule)
    return _with_destination(
        f"{rule_action}: {detail}" if detail else rule_action,
        destination,
    )


def _rule_value_label(rule: object) -> str:
    tool_name = _str(_get(rule, "tool_name")) or "tool"
    rule_content = _str(_get(rule, "rule_content"))
    return f"{tool_name}({rule_content})" if rule_content else tool_name


def _directory_update_label(
    action: str,
    suggestion: object,
    destination: str | None,
) -> str:
    directories = tuple(
        value
        for value in (
            _str(item)
            for item in _sequence(_get(suggestion, "directories"))
        )
        if value
    )
    detail = ", ".join(directories)
    return _with_destination(
        f"{action}: {detail}" if detail else action,
        destination,
    )


def _with_destination(label: str, destination: str | None) -> str:
    return f"{label} [{destination}]" if destination else label


def _decision_behavior(response: object) -> str | None:
    behavior = _str(_get(response, "behavior"))
    if behavior in {"allow", "deny", "ask"}:
        return behavior
    return None


def _is_raygent_permission_decision(response: object, behavior: str | None) -> bool:
    if behavior == "allow":
        return _has_field(response, "updated_input")
    if behavior == "deny":
        return _str(_get(response, "message")) is not None and _get(
            response,
            "decision_reason",
        ) is not None
    return False


def _has_field(value: object, key: str) -> bool:
    if isinstance(value, Mapping):
        return key in value
    return hasattr(value, key)


def _state_from_behavior(behavior: str) -> str:
    if behavior == "allow":
        return "allowed"
    if behavior == "deny":
        return "denied"
    return "resolved"


def _decision_reason(decision: object) -> str:
    reason = _get(decision, "decision_reason")
    if reason is None:
        reason = _get(decision, "reason")
    if reason is None:
        return ""
    if isinstance(reason, str):
        return reason
    mapped = _mapping(reason)
    parts = [
        _str(mapped.get("type")) or "",
        _str(mapped.get("reason")) or "",
        _str(mapped.get("mode")) or "",
    ]
    rule = mapped.get("rule")
    if rule is not None:
        parts.append(str(rule))
    return " ".join(part for part in parts if part) or type(reason).__name__


def _input_mapping(value: object) -> Mapping[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump()
        return dict(dumped) if isinstance(dumped, Mapping) else {"value": dumped}
    mapped = _mapping(value)
    if mapped:
        return dict(mapped)
    return {"repr": repr(value)}


def _raw_mapping(value: object) -> Mapping[str, object]:
    mapped = _mapping(value)
    if mapped:
        return mapped
    return {"repr": repr(value)}


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return _plain_mapping(value)
    if _is_dataclass_instance(value):
        return _dataclass_mapping(value)
    attrs = getattr(value, "__dict__", None)
    if isinstance(attrs, Mapping):
        return {
            str(key): _plain_value(item)
            for key, item in attrs.items()
            if not str(key).startswith("_")
        }
    return {}


def _is_dataclass_instance(value: object) -> bool:
    return is_dataclass(value) and not isinstance(value, type)


def _dataclass_mapping(value: object) -> Mapping[str, object]:
    return {
        field.name: _plain_value(getattr(value, field.name))
        for field in fields(value)
    }


def _plain_mapping(value: Mapping[object, object]) -> Mapping[str, object]:
    return {str(key): _plain_value(item) for key, item in value.items()}


def _plain_value(value: object) -> object:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Mapping):
        return _plain_mapping(value)
    if _is_dataclass_instance(value):
        return _dataclass_mapping(value)
    if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        return [_plain_value(item) for item in value]
    return value


def _sequence(value: object) -> tuple[object, ...]:
    if value is None or isinstance(value, (str, bytes)):
        return ()
    if isinstance(value, Sequence):
        return tuple(value)
    return ()


def _get(value: object, key: str) -> object:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _tool_suffix(tool_name: str | None) -> str:
    return f": {tool_name}" if tool_name else ""


def _squash(value: str, limit: int = 80) -> str:
    squashed = " ".join(value.split())
    if len(squashed) <= limit:
        return squashed
    return squashed[: limit - 3] + "..."
