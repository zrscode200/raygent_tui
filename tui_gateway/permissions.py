"""Permission bridge for Raygent-owned tool approval asks.

The bridge implements Raygent's ``PermissionHandler`` shape while keeping the
TUI a thin operator prompt. Raygent still owns tool execution and permission
semantics; this module only carries a bounded ask/answer over the gateway.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from typing import Any

PermissionEventSink = Callable[[str, Mapping[str, Any], str | None], None]

_CHOICE_ALIASES = {
    "allow": "once",
    "always": "always",
    "deny": "deny",
    "deny-always": "deny_always",
    "deny-with-feedback": "deny_with_feedback",
    "deny_always": "deny_always",
    "deny_with_feedback": "deny_with_feedback",
    "feedback": "deny_with_feedback",
    "no": "deny",
    "once": "once",
    "session": "session",
}
_TEXT_LIMIT = 500
_FEEDBACK_LIMIT = 1000
APPROVAL_OPERATION_MAX_CHARS = 4096
APPROVAL_PAYLOAD_MAX_BYTES = 64 * 1024
_APPROVAL_REQUEST_ID_MAX_CHARS = 128
_APPROVAL_RULE_TEXT_MAX_CHARS = 240
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
_SECRET_KEY_RE = re.compile(r"(?i)(api[_-]?key|authorization|credential|password|secret|token)")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b([a-z0-9_-]*(?:api[_-]?key|authorization|credential|password|secret|token)[a-z0-9_-]*)"
    r"\s*[:=]\s*(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\s,;]+)"
)
_BEARER_RE = re.compile(
    r"(?i)\bbearer\s+(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\s,;]+)"
)
_AUTHORIZATION_RE = re.compile(
    r"(?i)\bauthorization\s*[:=]\s*(?:"
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|(?:bearer\s+)?[^\s,;]+)"
)
_SECRET_ARGUMENT_RE = re.compile(
    r"(?i)((?:^|\s)--?(?:api[_-]?key|authorization|credential|password|passwd|"
    r"secret|token|access[_-]?token|auth[_-]?token)\s+)"
    r"(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\s,;]+)"
)
_SECRET_FLAG_RE = re.compile(
    r"(?i)^--?(?:api[_-]?key|authorization|credential|password|passwd|secret|"
    r"token|access[_-]?token|auth[_-]?token)$"
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(?:"
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}\b"
    r"|\bgh[pousr]_[A-Za-z0-9_]{8,}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{16,}\b"
    r"|\bAKIA[0-9A-Z]{12,}\b"
    r"|\bAIza[0-9A-Za-z_-]{20,}\b"
    r")"
)


@dataclass(frozen=True)
class _FallbackAllowDecision:
    decision_reason: object | None = None
    updated_input: Mapping[str, Any] | None = None
    permission_reply: object | None = None
    behavior: str = "allow"


@dataclass(frozen=True)
class _FallbackDenyDecision:
    message: str
    decision_reason: object
    permission_reply: object | None = None
    behavior: str = "deny"


@dataclass(frozen=True)
class _FallbackDecisionReason:
    reason: str
    type: str = "other"


@dataclass(frozen=True)
class _FallbackPermissionReply:
    kind: str
    rules: tuple[object, ...] = ()
    feedback: str | None = None


@dataclass(frozen=True)
class _FallbackPermissionRuleValue:
    tool_name: str
    rule_content: str | None = None


@dataclass(frozen=True)
class _PermissionChoice:
    id: str
    label: str
    reply_kind: str
    decision: str
    scope: str
    rules: tuple[object, ...] = ()
    requires_feedback: bool = False

    def payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "kind": self.reply_kind,
            "label": self.label,
            "scope": self.scope,
        }
        if self.requires_feedback:
            payload["requires_feedback"] = True
        if self.rules:
            payload["rule_count"] = len(self.rules)
            payload["rules"] = [
                _transport_text(
                    _rule_value_to_string(rule),
                    limit=_APPROVAL_RULE_TEXT_MAX_CHARS,
                )
                for rule in self.rules[:8]
            ]
        return payload


@dataclass(frozen=True)
class _PermissionResponse:
    choice: str
    feedback: str | None = None


@dataclass
class _PendingPermission:
    request_id: str
    session_id: str | None
    choices: Mapping[str, _PermissionChoice]
    payload: Mapping[str, Any]
    loop: asyncio.AbstractEventLoop
    future: asyncio.Future[_PermissionResponse]


class GatewayPermissionBridge:
    """Raygent PermissionHandler-compatible gateway prompt bridge."""

    def __init__(self, event_sink: PermissionEventSink | None = None) -> None:
        self._event_sink = event_sink
        self._pending: dict[str, _PendingPermission] = {}
        self._revision = 0
        self._sequence = 0
        self._lock = threading.RLock()

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    async def ask(self, request: object) -> object:
        operation = _authoritative_operation(request)
        if len(operation) > APPROVAL_OPERATION_MAX_CHARS:
            reason = _decision_reason("approval operation exceeds the safe display limit")
            return _deny_decision(
                reason,
                message=(
                    "operator approval denied because the authoritative operation "
                    f"exceeds {APPROVAL_OPERATION_MAX_CHARS} characters"
                ),
                permission_reply=_permission_reply("deny"),
            )
        session_id = _request_session_id(request)
        if session_id is None:
            reason = _decision_reason("approval request is missing its originating session")
            return _deny_decision(
                reason,
                message="operator approval denied because the originating session is missing",
                permission_reply=_permission_reply("deny"),
            )
        loop = asyncio.get_running_loop()
        request_id = _request_id(request, self._next_sequence())
        choices = _permission_choices(request)
        payload = _approval_payload(
            request,
            request_id=request_id,
            choices=choices,
            command=operation,
        )
        future: asyncio.Future[_PermissionResponse] = loop.create_future()
        with self._lock:
            request_id = self._unique_request_id_locked(request_id)
            next_revision = self._revision + 1
            payload = {
                **payload,
                "approval_revision": next_revision,
                "request_id": request_id,
            }
            if _approval_payload_size(payload) > APPROVAL_PAYLOAD_MAX_BYTES:
                reason = _decision_reason("approval payload exceeds the safe display limit")
                return _deny_decision(
                    reason,
                    message=(
                        "operator approval denied because the bounded approval payload "
                        "is too large to display safely"
                    ),
                    permission_reply=_permission_reply("deny"),
                )
            self._revision = next_revision
            pending = _PendingPermission(
                request_id=request_id,
                session_id=session_id,
                choices=choices,
                payload=payload,
                loop=loop,
                future=future,
            )
            self._pending[request_id] = pending

        try:
            self._emit_request(
                payload,
                session_id=session_id,
            )
            response = await future
        finally:
            retired_revision: int | None = None
            with self._lock:
                if self._pending.pop(request_id, None) is not None:
                    self._revision += 1
                    retired_revision = self._revision
            if retired_revision is not None:
                self._emit_retired(
                    request_id,
                    revision=retired_revision,
                    session_id=session_id,
                )
        return _decision_for_response(response, pending.choices)

    def respond(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        choice = _choice(params.get("choice"))
        feedback = _feedback(params.get("feedback"))
        request_id = _str(params.get("request_id"))
        session_id = _str(params.get("session_id"))

        with self._lock:
            pending = self._pending.get(request_id) if request_id else None
            if pending is None and request_id is None:
                pending = self._single_pending_for_session(session_id)

            if pending is None:
                target = request_id or session_id or "request"
                raise LookupError(f"no pending approval request for {target}")
            if pending.session_id is not None and session_id != pending.session_id:
                raise LookupError("approval request does not belong to the supplied session")
            if choice not in pending.choices:
                raise ValueError(
                    "approval choice is not available for this request: "
                    f"{choice}"
                )
            selected = pending.choices[choice]
            if selected.requires_feedback and not feedback:
                raise ValueError("approval choice requires feedback")

            self._pending.pop(pending.request_id, None)
            self._revision += 1
            retired_revision = self._revision

        self._emit_retired(
            pending.request_id,
            revision=retired_revision,
            session_id=pending.session_id,
        )

        def resolve() -> None:
            if not pending.future.done():
                pending.future.set_result(
                    _PermissionResponse(choice=choice, feedback=feedback)
                )

        pending.loop.call_soon_threadsafe(resolve)
        response: dict[str, Any] = {
            "choice": choice,
            "decision": selected.decision,
            "ok": True,
            "approval_revision": retired_revision,
            "reply_kind": selected.reply_kind,
            "request_id": pending.request_id,
            "scope": selected.scope,
        }
        if selected.rules:
            response["rule_count"] = len(selected.rules)
        return response

    def pending_requests(self, session_id: str) -> tuple[dict[str, Any], ...]:
        _, pending = self.pending_snapshot(session_id)
        return pending

    def pending_snapshot(
        self,
        session_id: str,
    ) -> tuple[int, tuple[dict[str, Any], ...]]:
        if not session_id:
            with self._lock:
                return self._revision, ()
        with self._lock:
            return (
                self._revision,
                tuple(
                    dict(item.payload)
                    for item in self._pending.values()
                    if item.session_id == session_id
                ),
            )

    def pending_count_for_session(self, session_id: str) -> int:
        if not session_id:
            return 0
        with self._lock:
            return sum(item.session_id == session_id for item in self._pending.values())

    def close(self) -> None:
        retired: list[tuple[_PendingPermission, int]] = []
        with self._lock:
            pending = tuple(self._pending.values())
            self._pending.clear()
            for item in pending:
                self._revision += 1
                retired.append((item, self._revision))
        for item, revision in retired:
            self._emit_retired(
                item.request_id,
                revision=revision,
                session_id=item.session_id,
            )
        for item in pending:
            item.loop.call_soon_threadsafe(item.future.cancel)

    def _next_sequence(self) -> int:
        with self._lock:
            current = self._sequence
            self._sequence += 1
            return current

    def _unique_request_id_locked(self, request_id: str) -> str:
        if request_id not in self._pending:
            return request_id
        while True:
            candidate = f"approval-{self._sequence:04d}"
            self._sequence += 1
            if candidate not in self._pending:
                return candidate

    def _single_pending_for_session(self, session_id: str | None) -> _PendingPermission | None:
        matches = [
            item
            for item in self._pending.values()
            if session_id is None or item.session_id == session_id
        ]
        return matches[0] if len(matches) == 1 else None

    def _emit_request(
        self,
        payload: Mapping[str, Any],
        *,
        session_id: str | None,
    ) -> None:
        if self._event_sink is None:
            return
        self._event_sink(
            "approval.request",
            payload,
            session_id,
        )

    def _emit_retired(
        self,
        request_id: str,
        *,
        revision: int,
        session_id: str | None,
    ) -> None:
        if self._event_sink is None:
            return
        self._event_sink(
            "approval.retired",
            {
                "approval_revision": revision,
                "request_id": request_id,
            },
            session_id,
        )


def _approval_payload(
    request: object,
    *,
    request_id: str,
    choices: Mapping[str, _PermissionChoice],
    command: str | None = None,
) -> dict[str, Any]:
    tool_name = _tool_name(request)
    command = command or _authoritative_operation(request)
    description = _bounded(
        _redact_operation_text(
            _str(_get(request, "description"))
            or _str(_get(_get(request, "decision"), "message"))
            or f"Permission required for {tool_name}"
        )
    )
    return {
        "allow_permanent": "always" in choices,
        "allow_session": "session" in choices,
        "choices": [choice.payload() for choice in choices.values()],
        "command": command,
        "description": description,
        "operation_kind": _operation_kind(request),
        "request_id": request_id,
    }


def _approval_payload_size(payload: Mapping[str, Any]) -> int:
    return len(
        json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    )


def _decision_for_response(
    response: _PermissionResponse,
    choices: Mapping[str, _PermissionChoice],
) -> object:
    selected = choices[response.choice]
    reason = _decision_reason(
        "operator denied through Raygent TUI"
        if selected.decision == "deny"
        else f"operator allowed {selected.scope} through Raygent TUI"
    )
    reply = _permission_reply(
        selected.reply_kind,
        rules=selected.rules,
        feedback=response.feedback if selected.requires_feedback else None,
    )
    if selected.decision == "deny":
        message = response.feedback or "operator denied through Raygent TUI"
        return _deny_decision(reason, message=message, permission_reply=reply)
    return _allow_decision(reason, permission_reply=reply)


def _allow_decision(reason: object, *, permission_reply: object | None) -> object:
    try:
        from raygent_harness.core.permissions import PermissionAllowDecision
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackAllowDecision(
            decision_reason=reason,
            permission_reply=permission_reply,
        )
    return PermissionAllowDecision(
        decision_reason=reason,
        permission_reply=permission_reply,
    )


def _deny_decision(
    reason: object,
    *,
    message: str,
    permission_reply: object | None,
) -> object:
    try:
        from raygent_harness.core.permissions import PermissionDenyDecision
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackDenyDecision(
            message=message,
            decision_reason=reason,
            permission_reply=permission_reply,
        )
    return PermissionDenyDecision(
        message=message,
        decision_reason=reason,
        permission_reply=permission_reply,
    )


def _decision_reason(reason: str) -> object:
    try:
        from raygent_harness.core.permissions import OtherPermissionDecisionReason
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackDecisionReason(reason=reason)
    return OtherPermissionDecisionReason(reason=reason)


def _permission_reply(
    kind: str,
    *,
    rules: Sequence[object] = (),
    feedback: str | None = None,
) -> object:
    try:
        from raygent_harness.core.permissions import PermissionReply
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackPermissionReply(
            kind=kind,
            rules=tuple(rules),
            feedback=feedback,
        )
    return PermissionReply(kind=kind, rules=tuple(rules), feedback=feedback)


def _permission_rule_value(tool_name: str, rule_content: str | None = None) -> object:
    try:
        from raygent_harness.core.permissions import PermissionRuleValue
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackPermissionRuleValue(
            tool_name=tool_name,
            rule_content=rule_content,
        )
    return PermissionRuleValue(tool_name=tool_name, rule_content=rule_content)


def _permission_choices(request: object) -> dict[str, _PermissionChoice]:
    rules = _suggested_permission_rule_values(request)
    choices = [
        _PermissionChoice(
            id="once",
            label="Allow once",
            reply_kind="allow_once",
            decision="allow",
            scope="current_request",
        ),
        *(
            (
                _PermissionChoice(
                    id="session",
                    label="Allow this session",
                    reply_kind="allow_session",
                    decision="allow",
                    scope="session",
                    rules=rules,
                ),
                _PermissionChoice(
                    id="always",
                    label="Always allow",
                    reply_kind="allow_always",
                    decision="allow",
                    scope="persistent",
                    rules=rules,
                ),
            )
            if rules
            else ()
        ),
        _PermissionChoice(
            id="deny",
            label="Deny",
            reply_kind="deny",
            decision="deny",
            scope="current_request",
        ),
        *(
            (
                _PermissionChoice(
                    id="deny_always",
                    label="Always deny",
                    reply_kind="deny_always",
                    decision="deny",
                    scope="persistent",
                    rules=rules,
                ),
            )
            if rules
            else ()
        ),
        _PermissionChoice(
            id="deny_with_feedback",
            label="Deny with feedback",
            reply_kind="deny_with_feedback",
            decision="deny",
            scope="feedback",
            requires_feedback=True,
        ),
    ]
    return {choice.id: choice for choice in choices}


def _suggested_permission_rule_values(request: object) -> tuple[object, ...]:
    values: list[object] = []
    seen: set[tuple[str, str | None]] = set()
    decision = _get(request, "decision")
    for suggestion in _iterable(_get(decision, "suggestions")):
        if _str(_get(suggestion, "type")) != "addRules":
            continue
        for rule in _iterable(_get(suggestion, "rules")):
            tool_name = _str(_get(rule, "tool_name"))
            if not tool_name:
                continue
            rule_content = _str(_get(rule, "rule_content"))
            key = (tool_name, rule_content)
            if key in seen:
                continue
            seen.add(key)
            values.append(_permission_rule_value(tool_name, rule_content))
    return tuple(values)


def _rule_value_to_string(rule: object) -> str:
    try:
        from raygent_harness.core.permission_engine import (
            permission_rule_value_to_string,
        )
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        tool_name = _str(_get(rule, "tool_name")) or "tool"
        rule_content = _str(_get(rule, "rule_content"))
        return tool_name if not rule_content else f"{tool_name}({rule_content})"
    try:
        return permission_rule_value_to_string(rule)
    except Exception:
        tool_name = _str(_get(rule, "tool_name")) or "tool"
        rule_content = _str(_get(rule, "rule_content"))
        return tool_name if not rule_content else f"{tool_name}({rule_content})"


def _request_id(request: object, sequence: int) -> str:
    candidate = (
        _str(_get(request, "permission_request_id"))
        or _str(_get(request, "tool_use_id"))
        or _str(_get(request, "id"))
        or _str(_get(request, "request_id"))
    )
    if (
        candidate
        and len(candidate) <= _APPROVAL_REQUEST_ID_MAX_CHARS
        and _SAFE_REQUEST_ID_RE.fullmatch(candidate)
        and _redact_operation_text(candidate) == candidate
    ):
        return candidate
    return f"approval-{sequence:04d}"


def _request_session_id(request: object) -> str | None:
    tool_use_context = _get(request, "tool_use_context")
    return _str(_get(tool_use_context, "session_id")) or _str(_get(request, "session_id"))


def _tool_name(request: object) -> str:
    tool = _get(request, "tool")
    return _str(_get(tool, "name")) or _str(_get(request, "tool_name")) or "tool"


def _affected_scope(request: object) -> str:
    decision = _get(request, "decision")
    blocked_path = _str(_get(decision, "blocked_path"))
    if blocked_path:
        return blocked_path
    input_mapping = _input_mapping(_get(request, "input"))
    for key in ("path", "file_path", "cwd"):
        value = _str(input_mapping.get(key))
        if value:
            return value
    tool_use_context = _get(request, "tool_use_context")
    return _str(_get(tool_use_context, "cwd")) or ""


def _authoritative_operation(request: object) -> str:
    tool_name = _tool_name(request)
    input_mapping = _input_mapping(_get(request, "input"))
    if _operation_kind(request) == "mcp":
        safe_input = _redacted_json_value(input_mapping)
        rendered = json.dumps(
            safe_input,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )
        return f"{tool_name} {rendered}" if rendered != "{}" else tool_name

    for key in ("command", "cmd", "script"):
        value = _str(input_mapping.get(key))
        if value is not None:
            return _redact_operation_text(value)

    scope = _affected_scope(request)
    return f"{tool_name} {scope}".strip() or tool_name


def _operation_kind(request: object) -> str:
    tool_name = _tool_name(request).lower()
    if tool_name == "mcp" or tool_name.startswith("mcp__"):
        return "mcp"
    if tool_name == "bash" or "shell" in tool_name:
        return "shell"
    return "tool"


def _redacted_json_value(value: object, *, key: str = "") -> object:
    if key and _SECRET_KEY_RE.search(key):
        return "[redacted]"
    if isinstance(value, Mapping):
        return {
            str(child_key): _redacted_json_value(child, key=str(child_key))
            for child_key, child in value.items()
        }
    if isinstance(value, list | tuple):
        redacted: list[object] = []
        redact_next = False
        for child in value:
            if redact_next:
                redacted.append("[redacted]")
                redact_next = False
                continue
            redacted.append(_redacted_json_value(child))
            redact_next = isinstance(child, str) and bool(
                _SECRET_FLAG_RE.fullmatch(child.strip())
            )
        return redacted
    if isinstance(value, str):
        return _redact_operation_text(value)
    if isinstance(value, bool | int | float) or value is None:
        return value
    return str(value)


def _redact_operation_text(value: str) -> str:
    text = value.replace("\x00", "")
    text = _AUTHORIZATION_RE.sub("Authorization=[redacted]", text)
    text = _SECRET_ASSIGNMENT_RE.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _SECRET_ARGUMENT_RE.sub(lambda match: f"{match.group(1)}[redacted]", text)
    text = _BEARER_RE.sub("Bearer [redacted]", text)
    return _SECRET_VALUE_RE.sub("[redacted]", text)


def _choice(value: object) -> str:
    choice = (_str(value) or "").strip().lower()
    normalized = _CHOICE_ALIASES.get(choice)
    if normalized is not None:
        return normalized
    raise ValueError(
        "approval choice must be one of once, session, always, deny, "
        "deny_always, or deny_with_feedback"
    )


def _feedback(value: object) -> str | None:
    text = _str(value)
    if text is None:
        return None
    squashed = " ".join(text.split())
    if not squashed:
        return None
    if len(squashed) <= _FEEDBACK_LIMIT:
        return squashed
    return squashed[: _FEEDBACK_LIMIT - 3] + "..."


def _iterable(value: object) -> tuple[object, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes, Mapping)):
        return ()
    try:
        return tuple(value)  # type: ignore[arg-type]
    except TypeError:
        return ()


def _input_mapping(value: object) -> Mapping[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump()
        return dict(dumped) if isinstance(dumped, Mapping) else {}
    mapped = _mapping(value)
    return dict(mapped) if mapped else {}


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    attrs = getattr(value, "__dict__", None)
    if isinstance(attrs, Mapping):
        return {
            str(key): item
            for key, item in attrs.items()
            if not str(key).startswith("_")
        }
    return {}


def _get(value: object, key: str) -> object:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _bounded(value: str) -> str:
    return _bounded_to(value, limit=_TEXT_LIMIT)


def _transport_text(value: str, *, limit: int) -> str:
    redacted = _redact_operation_text(value)
    ascii_text = redacted.encode("ascii", errors="backslashreplace").decode("ascii")
    return _bounded_to(ascii_text, limit=limit)


def _bounded_to(value: str, *, limit: int) -> str:
    squashed = " ".join(value.split())
    if len(squashed) <= limit:
        return squashed
    return squashed[: limit - 3] + "..."


__all__ = [
    "APPROVAL_OPERATION_MAX_CHARS",
    "APPROVAL_PAYLOAD_MAX_BYTES",
    "GatewayPermissionBridge",
]
