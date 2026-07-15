"""RTUIH-000 gateway handshake tests (stdlib only; no npm, no Raygent attach).

Covers the dispatch contract directly and the full `python -m tui_gateway.entry`
loop over a real subprocess, proving the gateway emits `gateway.ready` and
answers a ping before any Raygent SDK work exists.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from tui_gateway.server import dispatch, ready_event

_REPO_ROOT = Path(__file__).resolve().parent.parent


class DispatchHandshakeTests(unittest.TestCase):
    def test_ping_returns_pong(self) -> None:
        resp = dispatch({"jsonrpc": "2.0", "method": "gateway.ping", "id": 1})
        self.assertEqual(resp["id"], 1)
        self.assertTrue(resp["result"]["pong"])

    def test_info_reports_unattached(self) -> None:
        resp = dispatch({"jsonrpc": "2.0", "method": "gateway.info", "id": 2})
        self.assertEqual(resp["result"]["gateway"], "raygent")
        self.assertFalse(resp["result"]["attached"])
        self.assertTrue(resp["result"]["rendering"]["assistant_complete"])
        self.assertTrue(resp["result"]["rendering"]["message_delta"])
        self.assertTrue(resp["result"]["rendering"]["tool_progress"])
        self.assertTrue(resp["result"]["rendering"]["reasoning_available"])
        # reasoning CONTENT/deltas stay gated: Raygent exposes availability only
        self.assertFalse(resp["result"]["rendering"]["reasoning_delta"])

    def test_unknown_method_is_method_not_found(self) -> None:
        resp = dispatch({"jsonrpc": "2.0", "method": "nope", "id": 3})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_invalid_params_returns_json_rpc_error(self) -> None:
        resp = dispatch(
            {
                "jsonrpc": "2.0",
                "method": "gateway.ping",
                "params": "not-an-object",
                "id": 4,
            }
        )
        self.assertEqual(resp["id"], 4)
        self.assertEqual(resp["error"]["code"], -32602)

    def test_notification_gets_no_response(self) -> None:
        self.assertIsNone(dispatch({"jsonrpc": "2.0", "method": "gateway.ping"}))

    def test_ready_event_shape(self) -> None:
        ev = ready_event()
        self.assertEqual(ev["method"], "event")
        self.assertEqual(ev["params"]["type"], "gateway.ready")
        self.assertTrue(ev["params"]["payload"]["rendering"]["assistant_complete"])
        self.assertTrue(ev["params"]["payload"]["rendering"]["message_delta"])
        self.assertEqual(ev["params"]["payload"]["skin"]["schema_version"], 1)
        self.assertIn(ev["params"]["payload"]["skin"]["selection"], {"auto", "high_contrast", "iris", "profile", "raygent_dark", "raygent_light"})


class EntrySubprocessHandshakeTests(unittest.TestCase):
    def test_entry_emits_ready_then_answers_ping(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "tui_gateway.entry"],
            input='{"jsonrpc":"2.0","method":"gateway.ping","id":7}\n',
            capture_output=True,
            text=True,
            cwd=str(_REPO_ROOT),
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 2, proc.stdout)
        ready = json.loads(lines[0])
        self.assertEqual(ready["params"]["type"], "gateway.ready")
        self.assertEqual(ready["params"]["payload"]["skin"]["schema_version"], 1)
        pong = json.loads(lines[1])
        self.assertEqual(pong["id"], 7)
        self.assertTrue(pong["result"]["pong"])


if __name__ == "__main__":
    unittest.main()
