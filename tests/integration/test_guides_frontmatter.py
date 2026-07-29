"""Verify stage-1 YAML frontmatter emitted by the three living-manual compilers.

Covers:
- render_frontmatter / parse_frontmatter roundtrip
- validate_output_ownership --project-root scans guides subdirs
- authority / status value outside allowed set reports the correct error
- missing frontmatter block reports the correct error
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]  # -> po-master repo root


def _load_frontmatter_helper(project_root: Path):
    fm_path = (
        project_root
        / "pomaster"
        / "components"
        / "what-frontend-coding-should-do"
        / "scripts"
        / "_guide_frontmatter.py"
    )
    spec = importlib.util.spec_from_file_location("_guide_frontmatter", fm_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FrontmatterHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fm = _load_frontmatter_helper(REPO_ROOT)

    def test_render_roundtrip(self) -> None:
        block = self.fm.render_frontmatter(
            guide_id="guide:test:x",
            owner="test-component",
            authority="canonical",
            status="verified",
        )
        self.assertTrue(block.startswith("---\n"))
        self.assertTrue(block.endswith("---\n"))
        parsed = self.fm.parse_frontmatter(block + "body\n")
        self.assertEqual(parsed["id"], "guide:test:x")
        self.assertEqual(parsed["owner"], "test-component")
        self.assertEqual(parsed["authority"], "canonical")
        self.assertEqual(parsed["status"], "verified")

    def test_reject_bad_authority(self) -> None:
        with self.assertRaises(ValueError):
            self.fm.render_frontmatter(
                guide_id="x", owner="x", authority="invalid", status="verified"
            )

    def test_reject_bad_status(self) -> None:
        with self.assertRaises(ValueError):
            self.fm.render_frontmatter(
                guide_id="x", owner="x", authority="canonical", status="ok"
            )

    def test_parse_returns_none_for_no_frontmatter(self) -> None:
        self.assertIsNone(self.fm.parse_frontmatter("no frontmatter here\n"))
        self.assertIsNone(self.fm.parse_frontmatter("---\nno close"))


class GuidesFrontmatterValidatorTests(unittest.TestCase):
    """Run validate_output_ownership.py --project-root and check exit."""

    def test_validator_passes_when_no_guides_written_yet(self) -> None:
        # po-master itself has not run compilers, so guides/product & guides/frontend
        # subdirs are empty. Validator must succeed anyway.
        result = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "pomaster" / "scripts" / "validate_output_ownership.py"),
                "--manifest",
                str(REPO_ROOT / "pomaster" / "manifests" / "components.lock.yaml"),
                "--project-root",
                str(REPO_ROOT),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(
            0, result.returncode, msg=result.stdout + result.stderr
        )
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"], msg=data)


if __name__ == "__main__":
    unittest.main()
