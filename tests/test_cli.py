from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from raygent_tui.cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> str:
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = main(list(args))
        self.assertEqual(code, 0)
        return stream.getvalue()

    def test_status_default(self) -> None:
        output = self.run_cli("status", "--width", "72")
        self.assertIn("RAYGENT OPERATOR", output)
        self.assertIn("Workspace", output)

    def test_events_json(self) -> None:
        output = self.run_cli("events", "--json")
        first = json.loads(output.splitlines()[0])
        self.assertEqual(first["id"], "evt-001")
        self.assertEqual(first["kind"], "session.resumed")

    def test_command_receipt(self) -> None:
        output = self.run_cli("command", "checkpoint.create", "--target-id", "obj-001")
        receipt = json.loads(output)
        self.assertEqual(receipt["kind"], "command.checkpoint.create")
        self.assertIn("obj-001", receipt["detail"])


if __name__ == "__main__":
    unittest.main()

