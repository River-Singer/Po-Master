"""Integration tests for the stack-baseline vendor-scan upgrade (PR-2, S3).

Backward-compat contract (PRD 12.3): without stack-baseline.yaml the scanner
output is byte-identical to the legacy behaviour (key set pinned here; the
pre-existing test_unauthorized_vendor_usage.py suite keeps running unchanged
as the behavioural proof). With a baseline present, grid/chart/editor vendor
imports are checked against capability ownership: an unregistered same-class
engine (baseline locks ag-grid, code imports mastergrid) and references to
DEPRECATED/RETIRED technologies become error-level baseline_findings.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
SCANNER_SCRIPT = SCRIPTS / "scan_unauthorized_vendor_usage.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("scan_unauthorized_vendor_usage_pr2", SCANNER_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Project:
    def __init__(self, tmp: Path):
        self.root = tmp
        planned = tmp / "outputs/frontend/10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        (planned / "vendor-adapter-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "vendor-adapter-registry",
            "blueprint_sha256": "a" * 64,
            "libraries": [
                {"library": "ag-grid", "adapter_dir": "src/shared/grid",
                 "direct_usage_in_business_pages": "forbidden"},
            ],
        }), encoding="utf-8")
        (tmp / "src/shared/grid").mkdir(parents=True, exist_ok=True)

    def write_stack_baseline(self, entries: list[dict]) -> Path:
        target = self.root / "outputs/frontend/10_planned/stack-baseline.yaml"
        target.write_text(json.dumps({
            "document_type": "stack-baseline",
            "schema_version": 1,
            "entries": entries,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _grid_locked_ag_grid(status: str = "CURRENT") -> list[dict]:
    entry = {
        "capability_id": "DATA.EDITABLE_GRID",
        "technology": "ag-grid",
        "owner_lane": "architect",
        "status": status,
    }
    if status in ("CURRENT", "CHALLENGED", "MIGRATING"):
        entry["assumptions"] = ["enterprise-virtualization-required"]
        entry["revisit_triggers"] = ["licensing-unacceptable"]
    return [entry]


class BackwardCompatibilityTests(unittest.TestCase):
    """PRD 12.3: no opt-in file -> zero behaviour change."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = _Project(Path(self.tmp.name))
        self.scanner = _load_module()

    def test_no_baseline_returns_none_findings(self) -> None:
        self.assertIsNone(self.scanner.scan_stack_baseline_findings(self.project.root))

    def test_main_output_keyset_is_exactly_legacy(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCANNER_SCRIPT), "--project-root", str(self.project.root)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual({"ok", "violation_count", "violations"}, set(payload.keys()))
        self.assertTrue(payload["ok"])
        self.assertEqual(0, payload["violation_count"])

    def test_legacy_violation_behaviour_unchanged_without_baseline(self) -> None:
        self.project.write("src/features/orders/OrderGrid.vue", (
            "<script setup lang=\"ts\">\n"
            "import { Grid } from 'ag-grid-community'\n"
            "</script>\n"
        ))
        # mastergrid is not a curated legacy vendor: no baseline -> no finding at all.
        self.project.write("src/features/orders/Rogue.vue", (
            "import { MasterGrid } from 'mastergrid'\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.project.root)
        self.assertEqual(1, len(violations))
        self.assertEqual("ag-grid", violations[0]["vendor"])
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertIsNone(findings)


class StackBaselineUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = _Project(Path(self.tmp.name))
        self.scanner = _load_module()

    def test_s3_unregistered_same_class_engine_is_an_error_finding(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid())
        self.project.write("src/features/orders/RogueGrid.vue", (
            "import { MasterGrid } from 'mastergrid'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual(1, len(findings), findings)
        finding = findings[0]
        self.assertEqual("unregistered-same-class-engine", finding["kind"])
        self.assertEqual("error", finding["severity"])
        self.assertEqual("mastergrid", finding["vendor"])
        self.assertEqual("grid", finding["family"])
        self.assertEqual(["DATA.EDITABLE_GRID"], finding["registered"])
        self.assertEqual(["ag-grid"], finding["registered_technologies"])
        self.assertIn("ACR", finding["reason"])

    def test_s3_scenario_full_scan_output_carries_baseline_findings(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid())
        self.project.write("src/features/orders/RogueGrid.vue", (
            "import { MasterGrid } from 'mastergrid'\n"
        ))
        result = subprocess.run(
            [sys.executable, str(SCANNER_SCRIPT), "--project-root", str(self.project.root)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(1, payload["baseline_finding_count"])
        self.assertEqual("outputs/frontend/10_planned/stack-baseline.yaml", payload["stack_baseline"])
        # mastergrid is not curated -> the legacy direct-usage violations stay at 0.
        self.assertEqual(0, payload["violation_count"])

    def test_registered_engine_import_produces_no_baseline_finding(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid())
        self.project.write("src/features/orders/OrderGrid.vue", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual([], findings)
        # The legacy direct-usage rule still fires unchanged for the same file.
        violations = self.scanner.scan_unauthorized_vendor_usage(self.project.root)
        self.assertEqual(1, len(violations))

    def test_proposed_entry_matching_import_is_not_a_finding(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid(status="PROPOSED"))
        self.project.write("src/features/orders/OrderGrid.vue", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        self.assertEqual([], self.scanner.scan_stack_baseline_findings(self.project.root))

    def test_deprecated_technology_reference_is_an_error_finding(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid(status="DEPRECATED"))
        self.project.write("src/features/orders/OrderGrid.vue", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual(1, len(findings), findings)
        finding = findings[0]
        self.assertEqual("deprecated-technology-referenced", finding["kind"])
        self.assertEqual("error", finding["severity"])
        self.assertEqual(["DEPRECATED"], finding["status"])
        self.assertIn("Deviation Permit", finding["reason"])

    def test_retired_technology_reference_is_an_error_finding(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid(status="RETIRED"))
        self.project.write("src/pages/Monitor.vue", (
            "import { Grid } from 'ag-grid-vue3'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual(1, len(findings), findings)
        self.assertEqual("deprecated-technology-referenced", findings[0]["kind"])

    def test_adapter_dir_is_exempt_from_baseline_findings(self) -> None:
        self.project.write_stack_baseline(_grid_locked_ag_grid(status="DEPRECATED"))
        self.project.write("src/shared/grid/MasterEditableGrid.ts", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        self.assertEqual([], self.scanner.scan_stack_baseline_findings(self.project.root))

    def test_ungoverned_family_produces_no_findings(self) -> None:
        # A baseline entry that classifies into no grid/chart/editor family.
        self.project.write_stack_baseline([{
            "capability_id": "RUNTIME.SSR",
            "technology": "nuxt",
            "owner_lane": "architect",
            "status": "CURRENT",
            "assumptions": ["seo-critical"],
            "revisit_triggers": ["spa-only-acceptable"],
        }])
        self.project.write("src/features/orders/RogueGrid.vue", (
            "import { MasterGrid } from 'mastergrid'\n"
        ))
        self.assertEqual([], self.scanner.scan_stack_baseline_findings(self.project.root))

    def test_chart_family_is_governed(self) -> None:
        self.project.write_stack_baseline([{
            "capability_id": "CHART.LINE",
            "technology": "echarts",
            "owner_lane": "architect",
            "status": "CURRENT",
            "assumptions": ["canvas-render-fast-enough"],
            "revisit_triggers": ["performance-target-missed"],
        }])
        self.project.write("src/features/dashboard/Trend.vue", (
            "import Highcharts from 'highcharts'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual(1, len(findings), findings)
        self.assertEqual("chart", findings[0]["family"])
        self.assertEqual("highcharts", findings[0]["vendor"])
        self.assertEqual("unregistered-same-class-engine", findings[0]["kind"])

    def test_editor_family_via_technology_token(self) -> None:
        # capability_id carries no family token; the technology token classifies it.
        self.project.write_stack_baseline([{
            "capability_id": "CONTROL.RICH_INPUT",
            "technology": "monaco-editor",
            "owner_lane": "architect",
            "status": "CURRENT",
            "assumptions": ["ide-grade-editing-required"],
            "revisit_triggers": ["bundle-size-unacceptable"],
        }])
        self.project.write("src/features/notes/Editor.vue", (
            "import { Quill } from 'quill'\n"
        ))
        findings = self.scanner.scan_stack_baseline_findings(self.project.root)
        self.assertEqual(1, len(findings), findings)
        self.assertEqual("editor", findings[0]["family"])

    def test_empty_baseline_file_behaves_like_absent(self) -> None:
        # A scaffolded baseline (TODO entry) classifies into no family: zero findings.
        self.project.write_stack_baseline([{
            "capability_id": "TODO-capability-id",
            "technology": "TODO-technology",
            "owner_lane": "TODO",
            "status": "PROPOSED",
            "assumptions": ["TODO"],
            "revisit_triggers": ["TODO"],
        }])
        self.project.write("src/features/orders/RogueGrid.vue", (
            "import { MasterGrid } from 'mastergrid'\n"
        ))
        self.assertEqual([], self.scanner.scan_stack_baseline_findings(self.project.root))

    def test_unparseable_baseline_fails_closed(self) -> None:
        (self.project.root / "outputs/frontend/10_planned/stack-baseline.yaml").write_text(
            "entries: [unclosed", encoding="utf-8")
        with self.assertRaises(self.scanner.VendorUsageError):
            self.scanner.scan_stack_baseline_findings(self.project.root)
        result = subprocess.run(
            [sys.executable, str(SCANNER_SCRIPT), "--project-root", str(self.project.root)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(1, result.returncode)
        self.assertIn("stack-baseline", result.stderr)


if __name__ == "__main__":
    unittest.main()
