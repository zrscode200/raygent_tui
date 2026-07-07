from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr


class LegacyTuiStubTests(unittest.TestCase):
    def test_legacy_tui_module_imports_without_product_package(self) -> None:
        from raygent_tui import tui

        retired_module = ".".join(("raygent_tui", "product"))
        self.assertNotIn(retired_module, sys.modules)
        self.assertTrue(callable(tui.run_control))

    def test_legacy_helpers_fail_closed(self) -> None:
        from raygent_tui import tui

        calls = (
            lambda: tui.run_tui("/tmp/transcripts"),
            tui.run_live,
            lambda: tui.run_control("/tmp/transcripts", session_id="old-session"),
            lambda: tui.run_live_sdk(object(), "hello", session_id="old-session"),
            tui.run_decisions,
        )

        for call in calls:
            with self.subTest(call=call):
                stream = io.StringIO()
                with redirect_stderr(stream):
                    code = call()

                self.assertEqual(code, 2)
                self.assertIn("legacy Raygent Rich/Textual product shell has been retired", stream.getvalue())
                self.assertIn("active Raygent Ink TUI", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
