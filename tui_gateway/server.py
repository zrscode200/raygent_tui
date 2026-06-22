"""Request dispatch for the Raygent TUI gateway.

Answers gateway handshake requests, owns the small RTUIH-001 Raygent SDK
session lifecycle, and bridges assistant callback messages into UI events.
Richer tool/reasoning streaming is layered on this session boundary later.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Optional

from tui_gateway import __version__ as GATEWAY_VERSION
from tui_gateway.session import GatewaySessionManager

GATEWAY_NAME = "raygent"
PROTOCOL_VERSION = "0"
GatewayEventSink = Callable[[dict[str, Any]], None]


def event_frame(
    event_type: str,
    payload: Mapping[str, Any] | None = None,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"type": event_type}
    if payload is not None:
        params["payload"] = dict(payload)
    if session_id:
        params["session_id"] = session_id
    return {"jsonrpc": "2.0", "method": "event", "params": params}


def ready_event() -> dict[str, Any]:
    """The first frame the gateway emits, mirroring the UI's expected shape."""
    return event_frame(
        "gateway.ready",
        {
            "gateway": GATEWAY_NAME,
            "protocol": PROTOCOL_VERSION,
            "version": GATEWAY_VERSION,
            "capabilities": ["session.lifecycle", "assistant.message_events"],
        },
    )


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": req_id}


class GatewayServer:
    """Stateful gateway request dispatcher."""

    def __init__(
        self,
        *,
        event_sink: GatewayEventSink | None = None,
        session_manager: GatewaySessionManager | None = None,
    ) -> None:
        self._event_sink = event_sink
        self._session_manager = session_manager or GatewaySessionManager()

    def dispatch(self, req: Any) -> Optional[dict[str, Any]]:
        """Handle one parsed JSON-RPC request.

        Returns a response dict, or None for notifications (requests without
        `id`), which by JSON-RPC must not be answered.
        """
        if not isinstance(req, dict):
            return _error(None, -32600, "invalid request")

        method = req.get("method")
        req_id = req.get("id")
        is_notification = "id" not in req

        try:
            response = self._dispatch_method(method, _params(req))
        except ValueError as exc:
            return None if is_notification else _error(req_id, -32602, str(exc))
        except LookupError as exc:
            return None if is_notification else _error(req_id, -32004, str(exc))
        except Exception as exc:
            return None if is_notification else _error(req_id, -32000, str(exc))

        if response is None:
            if is_notification:
                return None
            return _error(req_id, -32601, f"method not found: {method!r}")
        if is_notification:
            return None
        return _result(req_id, response)

    def _dispatch_method(
        self,
        method: object,
        params: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        if method == "gateway.ping":
            return {"pong": True, "gateway": GATEWAY_NAME}

        if method == "gateway.info":
            return {
                "gateway": GATEWAY_NAME,
                "protocol": PROTOCOL_VERSION,
                "version": GATEWAY_VERSION,
                "attached": self._session_manager.has_active_session,
                "capabilities": ["session.lifecycle", "assistant.message_events"],
            }

        if method == "setup.status":
            return {"provider_configured": True}

        if method == "session.create":
            record = self._session_manager.create_session(params)
            payload = record.info.payload()
            self._emit("session.info", payload, session_id=record.session_id)
            return {"session_id": record.session_id, "info": payload}

        if method in {"session.prompt", "prompt.submit"}:
            self._emit("status.update", {"kind": "busy", "text": "running"})
            try:
                return self._session_manager.prompt(
                    params,
                    on_message=self._handle_sdk_message,
                )
            except Exception as exc:
                self._emit("error", {"message": str(exc)})
                raise
            finally:
                self._emit("status.update", {"kind": "idle", "text": "ready"})

        if method in {"session.abort", "session.interrupt"}:
            return self._session_manager.abort(params)

        return None

    def _emit(
        self,
        event_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        session_id: str | None = None,
    ) -> None:
        if self._event_sink is not None:
            self._event_sink(event_frame(event_type, payload, session_id=session_id))

    def _handle_sdk_message(self, message: object) -> None:
        if _message_type(message) != "assistant":
            return
        text = _assistant_text(message)
        self._emit("message.start", session_id=_message_session_id(message))
        self._emit(
            "message.complete",
            {"text": text},
            session_id=_message_session_id(message),
        )


_DEFAULT_SERVER = GatewayServer()


def _params(req: Mapping[str, Any]) -> Mapping[str, Any]:
    params = req.get("params", {})
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise ValueError("params must be an object")
    return params


def _message_type(message: object) -> str | None:
    if isinstance(message, Mapping):
        value = message.get("type")
    else:
        value = getattr(message, "type", None)
    return value if isinstance(value, str) else None


def _message_session_id(message: object) -> str | None:
    if isinstance(message, Mapping):
        value = message.get("session_id")
    else:
        value = getattr(message, "session_id", None)
    return value if isinstance(value, str) and value else None


def _assistant_text(message: object) -> str:
    payload: object
    if isinstance(message, Mapping):
        payload = message.get("message", {})
    else:
        payload = getattr(message, "message", {})

    content: object
    if isinstance(payload, Mapping):
        content = payload.get("content", "")
    else:
        content = getattr(payload, "content", "")

    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, Mapping):
                text = item.get("text")
                if isinstance(text, str):
                    chunks.append(text)
            elif isinstance(item, str):
                chunks.append(item)
        return "".join(chunks)
    return str(content) if content is not None else ""


def dispatch(req: Any) -> Optional[dict[str, Any]]:
    """Compatibility wrapper over the process-global gateway server."""

    return _DEFAULT_SERVER.dispatch(req)


__all__ = ["GatewayServer", "dispatch", "event_frame", "ready_event"]
