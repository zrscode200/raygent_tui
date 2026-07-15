"""`python -m tui_gateway.entry` — the Raygent TUI gateway process.

Emit `gateway.ready`, then read newline-delimited JSON-RPC requests from stdin,
dispatch each against a stateful Raygent gateway server, and write responses or
events. Signal handling, crash logging, and a WebSocket transport are
deliberately deferred.
"""

from __future__ import annotations

import json
import sys

from tui_gateway.server import GatewayServer
from tui_gateway.transport import write_json

_PARSE_ERROR = {"jsonrpc": "2.0", "error": {"code": -32700, "message": "parse error"}, "id": None}


def main() -> None:
    server = GatewayServer(
        event_sink=write_json,
        response_sink=write_json,
        async_long_handlers=True,
    )
    try:
        if not write_json(server.ready_event()):
            return

        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                if not write_json(_PARSE_ERROR):
                    return
                continue
            resp = server.dispatch(req)
            if resp is not None and not write_json(resp):
                return
    finally:
        server.close()


if __name__ == "__main__":
    main()
