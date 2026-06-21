"""Newline-delimited JSON framing for the Raygent TUI gateway's stdout side.

One JSON object per line, matching the wire shape the Ink UI's GatewayClient
expects. Kept deliberately small for the RTUIH-000 skeleton: no contextvars,
no WebSocket/Tee transports — those arrive when the gateway grows real event
streaming (RTUIH-001+).
"""

from __future__ import annotations

import json
import sys
import threading
from typing import Any, Optional

_stdout_lock = threading.Lock()


def write_json(obj: dict[str, Any], stream: Optional[Any] = None) -> bool:
    """Write one JSON frame plus a newline. Return False only when the peer is gone.

    A False return is the dispatcher's "stdout pipe closed" signal — the entry
    loop exits cleanly on it. Real I/O bugs (encoding, ENOSPC, ...) re-raise so
    they surface as tracebacks instead of masquerading as a clean disconnect.
    """
    out = stream if stream is not None else sys.stdout
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with _stdout_lock:
        try:
            out.write(line)
            out.flush()
        except BrokenPipeError:
            return False
        except ValueError as exc:  # "I/O operation on closed file"
            if "closed file" not in str(exc):
                raise
            return False
    return True
