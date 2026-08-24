"""Integration tests for compile_frontend_application_surface.py.

GAP-POM-001: the application-surface-registry is the official factsource for the
project-wide application surface denominator. It is derived from the project
manifest (not from process-task-interface) and consumed by the Page Spec coverage
gate as the second denominator.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_application_surface.py"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
BASELINE_SHA = "a" * 64


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.input_dir = tmp / "outputs/frontend/00_input"
        self.planned_dir = tmp / "outputs/frontend/10_planned"
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.planned_dir.mkdir(parents=True, exist_ok=True)
        self._write(self.input_dir / "blueprint-baseline.yaml", {
            "schema_version": 1,
            "document_type": "blueprint-baseline",
            "blueprint": {"sha256": BASELINE_SHA},
        })

    @staticmethod
    def _write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_manifest(self, surfaces: list[dict]) -> None:
        self._write(self.input_dir / "application-surface-manifest.yaml", {
            "schema_version": 1,
            "document_type": "application-surface-manifest",
            "surfaces": surfaces,
        })


class ApplicationSurfaceCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))

    def _run(self, *extra_args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.fixture.root), *extra_args],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )

    def test_absent_manifest_returns_empty_dry_run(self) -> None:
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual([], report["changes"])
        self.assertIn("opt-in", report["note"])

    def test_missing_baseline_returns_empty(self) -> None:
        (self.fixture.input_dir / "blueprint-baseline.yaml").unlink()
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("opt-in", json.loads(result.stdout)["note"])

    def test_valid_manifest_produces_registry(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.COST", "name": "成本工作台", "kind": "page",
             "page_id": "PAGE.BUC.COST_WORKSPACE", "owner": "UX", "source_ref": "DESIGN.v1"},
            {"id": "SURFACE.IMPORT", "name": "导入浮层", "kind": "widget",
             "disposition": "embedded in PAGE.BUC.COST_WORKSPACE", "owner": "FE"},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(1, len(report["changes"]))
        self.assertEqual("added", report["changes"][0]["status"])

    def test_confirm_writes_registry(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
        ])
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stderr)
        registry_path = self.fixture.planned_dir / "application-surface-registry.yaml"
        self.assertTrue(registry_path.is_file())
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        self.assertEqual("application-surface-registry", registry["document_type"])
        self.assertEqual(BASELINE_SHA, registry["blueprint_sha256"])
        self.assertEqual(1, registry["summary"]["page_count"])
        self.assertEqual(0, registry["summary"]["non_page_count"])

    def test_invalid_surface_missing_name(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "kind": "page"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("缺少非空 name", result.stderr)

    def test_invalid_kind(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "dialog"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("kind 必须是", result.stderr)

    def test_page_surface_requires_page_id(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("page_id", result.stderr)

    def test_non_page_surface_requires_disposition(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "widget"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("disposition", result.stderr)

    # --- PR-8a Surface 一等化 ----------------------------------------------

    def test_interactive_surface_type_without_entry_trigger_blocks(self) -> None:
        """S10 机器判据: surface_type 非 page 而无 entry_trigger = 悬空 surface."""
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
            {"id": "SURFACE.ADJUST", "name": "调差弹窗", "kind": "widget",
             "disposition": "embedded in PAGE.COST", "surface_type": "modal"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("entry_trigger", result.stderr)
        self.assertIn("悬空", result.stderr)

    def test_invalid_surface_type_blocks(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X",
             "surface_type": "popup"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("surface_type 必须", result.stderr)

    def test_interactive_surface_with_entry_trigger_normalizes_through(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
            {"id": "SURFACE.ADJUST", "name": "调差侧滑", "kind": "widget",
             "disposition": "embedded in PAGE.COST", "surface_type": "drawer",
             "entry_trigger": "PAGE.COST 的 action=ADJUST_COST 打开", "page_id": "PAGE.COST"},
        ])
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stderr)
        registry = json.loads(
            (self.fixture.planned_dir / "application-surface-registry.yaml").read_text(encoding="utf-8")
        )
        surface = next(s for s in registry["surfaces"] if s["id"] == "SURFACE.ADJUST")
        self.assertEqual("drawer", surface["surface_type"])
        self.assertEqual("PAGE.COST 的 action=ADJUST_COST 打开", surface["entry_trigger"])

    def test_explicit_page_surface_type_needs_no_entry_trigger(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X",
             "surface_type": "page"},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)

    def test_duplicate_surface_id(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X1", "kind": "page", "page_id": "PAGE.X"},
            {"id": "SURFACE.X", "name": "X2", "kind": "page", "page_id": "PAGE.Y"},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("重复", result.stderr)

    def test_second_run_is_unchanged(self) -> None:
        self.fixture.write_manifest([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
        ])
        self.assertEqual(0, self._run("--confirm").returncode)
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(1, len(report["changes"]))
        self.assertEqual("unchanged", report["changes"][0]["status"])


if __name__ == "__main__":
    unittest.main()
