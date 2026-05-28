from __future__ import annotations

import unittest

from raygent_tui.demo import DemoRuntimeClient
from raygent_tui.render import progress_bar, render_snapshot, truncate


class RenderTests(unittest.TestCase):
    def test_truncate_respects_width(self) -> None:
        self.assertEqual(truncate("abcdef", 4), "a...")
        self.assertEqual(truncate("abcdef", 1), ".")
        self.assertEqual(truncate("abcdef", 0), "")

    def test_progress_bar(self) -> None:
        self.assertEqual(progress_bar(1, 2, width=4), "[##  ]")

    def test_render_snapshot_contains_operator_sections(self) -> None:
        output = render_snapshot(DemoRuntimeClient().snapshot(), width=80)
        self.assertIn("RAYGENT OPERATOR", output)
        self.assertIn("Pending Questions", output)
        self.assertIn("Recent Events", output)
        self.assertIn("Define snapshot/event/command contract", output)


if __name__ == "__main__":
    unittest.main()
