"""Permission bridge for Raygent-owned tool approval asks.

The bridge implements Raygent's ``PermissionHandler`` shape while keeping the
TUI a thin operator prompt. Raygent still owns tool execution and permission
semantics; this module only carries a bounded ask/answer over the gateway.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from typing import Any

PermissionEventSink = Callable[[str, Mapping[str, Any], str | None], None]

_ALLOW_CHOICES = frozenset({"allow", "always", "once", "session"})
_DENY_CHOICES = frozenset({"deny", "no"})
_TEXT_LIMIT = 500


@dataclass(frozen=True)
class _FallbackAllowDecision:
    decision_reason: object | None = None
    updated_input: Mapping[str, Any] | None = None
    behavior: str = "allow"


@dataclass(frozen=True)
class _FallbackDenyDecision:
    message: str
    decision_reason: object
    behavior: str = "deny"


@dataclass(frozen=True)
class _FallbackDecisionReason:
    reason: str
    type: str = "other"


@dataclass
class _PendingPermission:
    request_id: str
    session_id: str | None
    loop: asyncio.AbstractEventLoop
    future: asyncio.Future[str]


class GatewayPermissionBridge:
    """Raygent PermissionHandler-compatible gateway prompt bridge."""

    def __init__(self, event_sink: PermissionEventSink | None = None) -> None:
        self._event_sink = event_sink
        self._pending: dict[str, _PendingPermission] = {}
        self._sequence = 0
        self._lock = threading.RLock()

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    async def ask(self, request: object) -> object:
        loop = asyncio.get_running_loop()
        request_id = _request_id(request, self._next_sequence())
        session_id = _request_session_id(request)
        future: asyncio.Future[str] = loop.create_future()
        with self._lock:
            request_id = self._unique_request_id_locked(request_id)
            pending = _PendingPermission(
                request_id=request_id,
                session_id=session_id,
                loop=loop,
                future=future,
            )
            self._pending[request_id] = pending

        self._emit_request(request, request_id=request_id, session_id=session_id)
        try:
            choice = await future
        finally:
            with self._lock:
                self._pending.pop(request_id, None)
        return _decision_for_choice(choice)

    def respond(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = params or {}
        choice = _choice(params.get("choice"))
        request_id = _str(params.get("request_id"))
        session_id = _str(params.get("session_id"))

        with self._lock:
            pending = self._pending.pop(request_id, None) if request_id else None
            if pending is None and request_id is None:
                pending = self._single_pending_for_session(session_id)
                if pending is not None:
                    self._pending.pop(pending.request_id, None)

        if pending is None:
            target = request_id or session_id or "request"
            raise LookupError(f"no pending approval request for {target}")

        def resolve() -> None:
            if not pending.future.done():
                pending.future.set_result(choice)

        pending.loop.call_soon_threadsafe(resolve)
        decision = "deny" if choice in _DENY_CHOICES else "allow"
        response: dict[str, Any] = {
            "choice": choice,
            "decision": decision,
            "ok": True,
            "request_id": pending.request_id,
            "scope": "current_request",
        }
        if decision == "allow" and choice != "once":
            response["warning"] = (
                "approval is current-request only; durable rule persistence is staged"
            )
        return response

    def close(self) -> None:
        with self._lock:
            pending = tuple(self._pending.values())
            self._pending.clear()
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
            candidate = f"{request_id}-{self._sequence}"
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
        request: object,
        *,
        request_id: str,
        session_id: str | None,
    ) -> None:
        if self._event_sink is None:
            return
        self._event_sink(
            "approval.request",
            _approval_payload(request, request_id=request_id),
            session_id,
        )


def _approval_payload(request: object, *, request_id: str) -> dict[str, Any]:
    tool_name = _tool_name(request)
    scope = _affected_scope(request)
    command = _bounded(f"{tool_name} {scope}".strip() or tool_name)
    description = _bounded(
        _str(_get(request, "description"))
        or _str(_get(_get(request, "decision"), "message"))
        or f"Permission required for {tool_name}"
    )
    return {
        "allow_permanent": False,
        "allow_session": False,
        "command": command,
        "description": description,
        "request_id": request_id,
    }


def _decision_for_choice(choice: str) -> object:
    reason = _decision_reason(
        "operator denied through Raygent TUI"
        if choice in _DENY_CHOICES
        else "operator allowed current request through Raygent TUI"
    )
    if choice in _DENY_CHOICES:
        return _deny_decision(reason)
    return _allow_decision(reason)


def _allow_decision(reason: object) -> object:
    try:
        from raygent_harness.core.permissions import PermissionAllowDecision
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackAllowDecision(decision_reason=reason)
    return PermissionAllowDecision(decision_reason=reason)


def _deny_decision(reason: object) -> object:
    try:
        from raygent_harness.core.permissions import PermissionDenyDecision
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackDenyDecision(
            message="operator denied through Raygent TUI",
            decision_reason=reason,
        )
    return PermissionDenyDecision(
        message="operator denied through Raygent TUI",
        decision_reason=reason,
    )


def _decision_reason(reason: str) -> object:
    try:
        from raygent_harness.core.permissions import OtherPermissionDecisionReason
    except ImportError:  # pragma: no cover - fallback for isolated gateway tests
        return _FallbackDecisionReason(reason=reason)
    return OtherPermissionDecisionReason(reason=reason)


def _request_id(request: object, sequence: int) -> str:
    return (
        _str(_get(request, "tool_use_id"))
        or _str(_get(request, "id"))
        or _str(_get(request, "request_id"))
        or f"approval-{sequence:04d}"
    )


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


def _choice(value: object) -> str:
    choice = (_str(value) or "").strip().lower()
    if choice in _ALLOW_CHOICES or choice in _DENY_CHOICES:
        return choice
    raise ValueError("approval choice must be one of once, session, always, or deny")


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
    squashed = " ".join(value.split())
    if len(squashed) <= _TEXT_LIMIT:
        return squashed
    return squashed[: _TEXT_LIMIT - 3] + "..."


__all__ = ["GatewayPermissionBridge"]
