"""Run the QA gate's Node render test as part of ``pytest tests`` (PM-TEST-02).

``render-final-report.test.mjs`` used to run only when someone remembered to
call node by hand.  Missing node is a failure by default; set
``POMASTER_ALLOW_MISSING_NODE=1`` to turn it into an explicit skip on machines
that genuinely have no Node runtime.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
NODE_TEST = (
    PACKAGE_ROOT
    / "components"
    / "what-tester-should-do"
    / "skills"
    / "quality-architecture-gate"
    / "scripts"
    / "render-final-report.test.mjs"
)


class QualityGateRenderReportTests(unittest.TestCase):
    def test_render_final_report_node_suite_passes(self) -> None:
        node = shutil.which("node")
        if node is None:
            if os.environ.get("POMASTER_ALLOW_MISSING_NODE") == "1":
                self.skipTest("node not found and POMASTER_ALLOW_MISSING_NODE=1")
            self.fail("node is required for render-final-report.test.mjs (set POMASTER_ALLOW_MISSING_NODE=1 to skip)")
        completed = subprocess.run(
            [node, str(NODE_TEST)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("PASS", completed.stdout)


if __name__ == "__main__":
    unittest.main()
