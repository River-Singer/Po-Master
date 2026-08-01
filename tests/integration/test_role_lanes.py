from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
POMaster = PACKAGE_ROOT / "scripts/pomaster.py"


class RoleLaneTests(unittest.TestCase):
    def _run(self, *extra: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(
            [sys.executable, str(POMaster), "--project-root", str(PACKAGE_ROOT), *extra],
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
            env=env,
        )

    def test_architect_status_returns_no_relevant_impact(self) -> None:
        result = self._run("--lane", "architect", "status")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["dry_run"])
        self.assertEqual("architect", data["lane"])
        self.assertEqual("what-architect-should-do", data["component_id"])
        self.assertEqual("loaded", data["load_state"])
        self.assertEqual("no_relevant_impact", data["decision"])
        self.assertEqual([], data["active_roots"])
        self.assertEqual([], data["blockers"])

    def test_designer_status_returns_no_relevant_impact(self) -> None:
        result = self._run("--lane", "designer", "status")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual("designer", data["lane"])
        self.assertEqual("what-designer-should-do", data["component_id"])
        self.assertEqual("no_relevant_impact", data["decision"])

    def test_documenter_status_returns_no_relevant_impact(self) -> None:
        result = self._run("--lane", "documenter", "status")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual("documenter", data["lane"])
        self.assertEqual("what-documenter-should-do", data["component_id"])
        self.assertEqual("no_relevant_impact", data["decision"])

    def test_role_lanes_reject_prepare(self) -> None:
        for lane in ("architect", "designer", "documenter"):
            with self.subTest(lane=lane):
                result = self._run("--lane", lane, "prepare")
                self.assertNotEqual(0, result.returncode, result.stdout)
                data = json.loads(result.stdout)
                self.assertFalse(data["ok"])
                self.assertIn("only supports status", data["errors"][0])

    def test_role_lanes_reject_maintain(self) -> None:
        for lane in ("architect", "designer", "documenter"):
            with self.subTest(lane=lane):
                result = self._run("--lane", lane, "maintain")
                self.assertNotEqual(0, result.returncode, result.stdout)
                data = json.loads(result.stdout)
                self.assertFalse(data["ok"])
                self.assertIn("only supports status", data["errors"][0])

    def test_role_lanes_reject_closeout(self) -> None:
        for lane in ("architect", "designer", "documenter"):
            with self.subTest(lane=lane):
                result = self._run("--lane", lane, "closeout")
                self.assertNotEqual(0, result.returncode, result.stdout)
                data = json.loads(result.stdout)
                self.assertFalse(data["ok"])
                self.assertIn("only supports status", data["errors"][0])

    def test_role_lanes_reject_recover(self) -> None:
        for lane in ("architect", "designer", "documenter"):
            with self.subTest(lane=lane):
                result = self._run("--lane", lane, "recover")
                self.assertNotEqual(0, result.returncode, result.stdout)
                data = json.loads(result.stdout)
                self.assertFalse(data["ok"])
                self.assertIn("only supports status", data["errors"][0])


if __name__ == "__main__":
    unittest.main()
