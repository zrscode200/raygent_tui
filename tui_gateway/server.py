"""Request dispatch for the Raygent TUI gateway (RTUIH-000 handshake skeleton).

Answers `gateway.ping` and `gateway.info` so the Ink UI can confirm the gateway
is alive, and rejects unknown methods with JSON-RPC "method not found". No
Raygent SDK is attached yet — session attach and typed event streaming are
RTUIH-001.
"""

from __future__ import annotations

from typing import Any, Optional

from tui_gateway import __version__ as GATEWAY_VERSION

GATEWAY_NAME = "raygent"
PROTOCOL_VERSION = "0"


def ready_event() -> dict[str, Any]:
    """The first frame the gateway emits, mirroring the UI's expected shape."""
    return {
        "jsonrpc": "2.0",
        "method": "event",
        "params": {
            "type": "gateway.ready",
            "payload": {
                "gateway": GATEWAY_NAME,
                "protocol": PROTOCOL_VERSION,
                "version": GATEWAY_VERSION,
                "capabilities": [],  # no Raygent session attached in the skeleton
            },
        },
    }


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": req_id}


def dispatch(req: Any) -> Optional[dict[str, Any]]:
    """Handle one parsed JSON-RPC request.

    Returns a response dict, or None for notifications (requests without `id`),
    which by JSON-RPC must not be answered.
    """
    if not isinstance(req, dict):
        return _error(None, -32600, "invalid request")

    method = req.get("method")
    req_id = req.get("id")
    is_notification = "id" not in req

    if method == "gateway.ping":
        return None if is_notification else _result(req_id, {"pong": True, "gateway": GATEWAY_NAME})

    if method == "gateway.info":
        return None if is_notification else _result(
            req_id,
            {
                "gateway": GATEWAY_NAME,
                "protocol": PROTOCOL_VERSION,
                "version": GATEWAY_VERSION,
                "attached": False,  # no Raygent session yet (RTUIH-001)
                "capabilities": [],
            },
        )

    if is_notification:
        return None
    return _error(req_id, -32601, f"method not found: {method!r}")
