"""Integration test: coverage-gate.mjs executable coverage dimension.

Constructs a coverage-summary.json + config with executableThresholds,
invokes coverage-gate.mjs via node, and asserts:
  1. output contains an `executable coverage:` line;
  2. when executable thresholds are unmet the process exits non-zero;
  3. when executableThresholds is absent, the script falls back to
     legacy total/group behavior (backward compatible).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    PACKAGE_ROOT
    / "components/what-tester-should-do/skills/quality-architecture-gate"
    / "scripts/coverage-gate.mjs"
)


def _run_node(summary: Path, config: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "node",
            str(SCRIPT),
            "--summary",
            str(summary),
            "--config",
            str(config),
        ],
        capture_output=True,
        text=True,
        cwd=summary.parent,
    )


def _make_summary(passing: bool) -> dict:
    """Build a minimal coverage-summary.json.

    Includes:
      - one runtime file (src/foo.ts) with 100 statements, coverage varies;
      - one declaration file (src/types.ts) with 100 statements, 100% covered
        (drags total UP but should be excluded from executable).

    When passing=False, runtime file has low coverage; total is still high
    (thanks to declaration file), but executable coverage should fail.
    """
    if passing:
        # runtime file 90/100 covered; types.ts 100/100.
        # total = (90 + 100) / 200 = 95%
        # executable = 90/100 = 90%
        runtime = {
            "lines": {"total": 100, "covered": 90, "skipped": 0, "pct": 90},
            "statements": {"total": 100, "covered": 90, "skipped": 0, "pct": 90},
            "functions": {"total": 10, "covered": 9, "skipped": 0, "pct": 90},
            "branches": {"total": 10, "covered": 9, "skipped": 0, "pct": 90},
        }
    else:
        # runtime file 50/100 covered; types.ts 100/100.
        # total = (50 + 100) / 200 = 75% (passes 75 total threshold)
        # executable = 50/100 = 50% (fails 80 executable threshold)
        runtime = {
            "lines": {"total": 100, "covered": 50, "skipped": 0, "pct": 50},
            "statements": {"total": 100, "covered": 50, "skipped": 0, "pct": 50},
            "functions": {"total": 10, "covered": 5, "skipped": 0, "pct": 50},
            "branches": {"total": 10, "covered": 5, "skipped": 0, "pct": 50},
        }
    types_file = {
        "lines": {"total": 100, "covered": 100, "skipped": 0, "pct": 100},
        "statements": {"total": 100, "covered": 100, "skipped": 0, "pct": 100},
        "functions": {"total": 5, "covered": 5, "skipped": 0, "pct": 100},
        "branches": {"total": 0, "covered": 0, "skipped": 0, "pct": 100},
    }
    return {
        "src/foo.ts": runtime,
        "src/types.ts": types_file,
    }


def _make_config(with_executable: bool) -> dict:
    cov = {
        "total": {
            "lines": 75,
            "statements": 75,
            "functions": 65,
            "branches": 65,
        },
        "groups": [],
        "exclude": [],
    }
    if with_executable:
        cov["executableExclude"] = ["**/*.d.ts", "**/types.ts", "**/index.ts"]
        cov["executableThresholds"] = {
            "total": {
                "lines": 80,
                "statements": 80,
                "functions": 70,
                "branches": 70,
            },
            "groups": [],
        }
    return {"coverage": cov}


class CoverageGateExecutableTests(unittest.TestCase):
    """coverage-gate.mjs executable coverage dimension."""

    def setUp(self) -> None:
        self.assertTrue(SCRIPT.is_file(), f"missing script: {SCRIPT}")
        # Skip if node is unavailable
        if shutil.which("node") is None:
            self.skipTest("node not available")
        self.tmpdir = Path(tempfile.mkdtemp(prefix="cov-gate-exec-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_fixtures(self, passing: bool, with_executable: bool) -> tuple[Path, Path]:
        summary = self.tmpdir / "coverage-summary.json"
        config = self.tmpdir / "quality-gate.json"
        summary.write_text(json.dumps(_make_summary(passing)), encoding="utf-8")
        config.write_text(json.dumps(_make_config(with_executable)), encoding="utf-8")
        return summary, config

    def test_output_contains_executable_coverage_line_when_configured(self) -> None:
        summary, config = self._write_fixtures(passing=True, with_executable=True)
        result = _run_node(summary, config)
        self.assertIn("executable coverage:", result.stdout, result.stdout + result.stderr)
        self.assertEqual(
            result.returncode,
            0,
            f"expected pass, got exit={result.returncode}\nstdout={result.stdout}\nstderr={result.stderr}",
        )

    def test_executable_threshold_failure_causes_nonzero_exit(self) -> None:
        summary, config = self._write_fixtures(passing=False, with_executable=True)
        result = _run_node(summary, config)
        # total should pass (75% >= 75%), but executable should fail (50% < 80%)
        self.assertIn("executable coverage:", result.stdout)
        self.assertNotEqual(
            result.returncode,
            0,
            f"expected fail, got exit=0\nstdout={result.stdout}\nstderr={result.stderr}",
        )

    def test_backward_compatible_when_executable_thresholds_absent(self) -> None:
        """Config without executableThresholds -> only total/group is checked."""
        summary, config = self._write_fixtures(passing=True, with_executable=False)
        result = _run_node(summary, config)
        # no executable line at all
        self.assertNotIn("executable coverage:", result.stdout)
        self.assertEqual(
            result.returncode,
            0,
            f"expected pass, got exit={result.returncode}\nstdout={result.stdout}\nstderr={result.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
