"""Integration tests for PR6 性能工程全量: scan_frontend_performance.py +
the _cross_check_performance gate in validate_frontend_delivery.py.

Covers:
- the 5 performance test classes (bundle measurable; browser-runtime / memory /
  big-data / weak-network are NOT_RUN placeholders that return a structured
  result, not an unrunnable stub);
- bundle measurement reads dist/ and compares against performance-budget.yaml
  (BLOCKED on over-budget raw, WARNING on raw-vs-gzip caveat, NOT_RUN when no
  build output);
- the gate fail-closes on status=BLOCKED and stays silent on NOT_RUN;
- --confirm writes a document-contracts-valid performance-test-results.yaml;
- the HTML report template carries the performanceReport field.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCRIPT = COMPONENT / "scripts/scan_frontend_performance.py"
VALIDATOR = COMPONENT / "scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = COMPONENT / "references/schemas"
REPORT_TEMPLATE = (
    PACKAGE_ROOT
    / "components/what-tester-should-do/skills/quality-architecture-gate"
    / "templates/report-data.example.json"
)
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
BASELINE_SHA = "a" * 64


def _load_scanner():
    spec = importlib.util.spec_from_file_location("scan_frontend_performance", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_frontend_delivery_perf", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


class _Fixture:
    """Minimal consumer project tree with a blueprint baseline + optional budget/dist."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)
        (tmp / "outputs/frontend/20_verified").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha, "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_budget(self, js_max: str = "500KB", unit: str = "gzip") -> None:
        (self.root / "outputs/frontend/10_planned/performance-budget.yaml").write_text(json.dumps({
            "schema_version": 1,
            "document_type": "performance-budget",
            "blueprint_sha256": BASELINE_SHA,
            "initial_load": {"js": {"max": js_max, "unit": unit}},
            "route": [],
            "runtime": {"first_contentful_paint": {"target": "< 1.5s"}},
            "page_type_budgets": [],
            "pages": [],
        }), encoding="utf-8")

    def write_dist(self, js_bytes: int) -> Path:
        dist = self.root / "dist" / "assets"
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "index-abc.js").write_text("x" * js_bytes, encoding="utf-8")
        (dist / "vendor-def.js").write_text("y" * 100, encoding="utf-8")
        return dist

    def write_results(self, results: dict) -> None:
        path = self.root / "outputs/frontend/20_verified/performance-test-results.yaml"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class SizeParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = _load_scanner()

    def test_parse_size_handles_units_and_bare_numbers(self) -> None:
        self.assertEqual(512000, self.module.parse_size_to_bytes("500KB"))
        self.assertEqual(2097152, self.module.parse_size_to_bytes("2MB"))
        self.assertEqual(1572864, self.module.parse_size_to_bytes("1.5MB"))
        self.assertEqual(300, self.module.parse_size_to_bytes("300"))
        self.assertEqual(512000, self.module.parse_size_to_bytes("500kb"))
        self.assertIsNone(self.module.parse_size_to_bytes("TODO: 确认"))
        self.assertIsNone(self.module.parse_size_to_bytes(""))

    def test_format_bytes_compact(self) -> None:
        self.assertEqual("512B", self.module.format_bytes(512))
        self.assertTrue(self.module.format_bytes(512000).endswith("KB"))
        self.assertTrue(self.module.format_bytes(2097152).endswith("MB"))


class PerformanceScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.fixture = _Fixture(Path(self.temp.name))
        self.module = _load_scanner()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.fixture.root), *args],
            capture_output=True, text=True, encoding="utf-8", check=False, env=UTF8_ENV,
        )

    def test_no_dist_no_budget_reports_not_run(self) -> None:
        results = self.module.scan_frontend_performance(self.fixture.root)
        by_id = {c["id"]: c for c in results["categories"]}
        self.assertEqual(results["overall_status"], "NOT_RUN")
        self.assertEqual(by_id["bundle"]["status"], "NOT_RUN")
        self.assertIn("未构建", by_id["bundle"]["note"])
        # The 4 browser-driven classes are NOT_RUN placeholders with a real note
        # explaining which tool to wire in - not unrunnable stubs.
        for cid in ("browser-runtime", "memory", "big-data", "weak-network"):
            self.assertEqual(by_id[cid]["status"], "NOT_RUN", cid)
            self.assertIn("需接入", by_id[cid]["note"], cid)
        # All 5 canonical ids present.
        self.assertEqual(
            {"bundle", "browser-runtime", "memory", "big-data", "weak-network"},
            set(by_id),
        )

    def test_dist_without_budget_reports_pass_measured(self) -> None:
        self.fixture.write_dist(js_bytes=5000)
        results = self.module.scan_frontend_performance(self.fixture.root)
        bundle = next(c for c in results["categories"] if c["id"] == "bundle")
        self.assertEqual(bundle["status"], "PASS")
        self.assertTrue(bundle["metrics"]["dist_present"])
        self.assertEqual(bundle["metrics"]["chunk_count"], 2)
        self.assertGreater(bundle["metrics"]["total_js_bytes"], 0)

    def test_dist_over_raw_budget_reports_blocked(self) -> None:
        # raw budget of 1KB; dist ships ~5KB -> over budget -> BLOCKED.
        self.fixture.write_budget(js_max="1KB", unit="raw")
        self.fixture.write_dist(js_bytes=5000)
        results = self.module.scan_frontend_performance(self.fixture.root)
        bundle = next(c for c in results["categories"] if c["id"] == "bundle")
        self.assertEqual(bundle["status"], "BLOCKED")
        self.assertEqual(results["overall_status"], "BLOCKED")
        # budget_comparison row mirrors the bundle status.
        self.assertEqual(results["budget_comparison"][0]["status"], "BLOCKED")

    def test_dist_over_gzip_budget_reports_warning_not_blocked(self) -> None:
        # gzip budget; we measure raw -> apples-to-oranges -> WARNING (no fail-close).
        self.fixture.write_budget(js_max="1KB", unit="gzip")
        self.fixture.write_dist(js_bytes=5000)
        results = self.module.scan_frontend_performance(self.fixture.root)
        bundle = next(c for c in results["categories"] if c["id"] == "bundle")
        self.assertEqual(bundle["status"], "WARNING")
        self.assertEqual(results["overall_status"], "WARNING")

    def test_dist_within_budget_reports_pass(self) -> None:
        self.fixture.write_budget(js_max="10KB", unit="raw")
        self.fixture.write_dist(js_bytes=5000)
        results = self.module.scan_frontend_performance(self.fixture.root)
        bundle = next(c for c in results["categories"] if c["id"] == "bundle")
        self.assertEqual(bundle["status"], "PASS")

    def test_no_baseline_raises(self) -> None:
        self.fixture.baseline.unlink()
        with self.assertRaises(self.module.PerformanceScanError):
            self.module.scan_frontend_performance(self.fixture.root)

    def test_confirm_writes_valid_results_file(self) -> None:
        self.fixture.write_budget(js_max="10KB", unit="raw")
        self.fixture.write_dist(js_bytes=5000)
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        path = self.fixture.root / "outputs/frontend/20_verified/performance-test-results.yaml"
        self.assertTrue(path.is_file())
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["document_type"], "performance-test-results")
        self.assertEqual(doc["blueprint_sha256"], BASELINE_SHA)
        # Validates against document-contracts.json.
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        validator = _load_validator()
        errors = validator.validate_document("performance-test-results", doc, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_blocked_exit_code_is_nonzero(self) -> None:
        self.fixture.write_budget(js_max="1KB", unit="raw")
        self.fixture.write_dist(js_bytes=5000)
        result = self._run()
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["overall_status"], "BLOCKED")

    def test_dry_run_writes_nothing(self) -> None:
        self.fixture.write_dist(js_bytes=5000)
        result = self._run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse(
            (self.fixture.root / "outputs/frontend/20_verified/performance-test-results.yaml").is_file()
        )


class PerformanceGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.fixture = _Fixture(Path(self.temp.name))
        self.validator = _load_validator()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _results(self, categories: list[dict]) -> dict:
        return {
            "schema_version": 1,
            "document_type": "performance-test-results",
            "blueprint_sha256": BASELINE_SHA,
            "overall_status": "BLOCKED" if any(c["status"] == "BLOCKED" for c in categories) else "NOT_RUN",
            "categories": categories,
            "budget_comparison": [],
        }

    def test_silent_when_no_results(self) -> None:
        # Budget present but no test results -> NOT_RUN -> does not block.
        self.fixture.write_budget(js_max="1KB", unit="raw")
        documents = {"budget.yaml": {
            "document_type": "performance-budget",
            "initial_load": {"js": {"max": "1KB", "unit": "raw"}},
        }}
        errors = self.validator._cross_check_performance(self.fixture.root, documents)
        self.assertEqual(errors, [])

    def test_fail_closed_on_blocked_category(self) -> None:
        results = self._results([
            {"id": "bundle", "status": "BLOCKED", "metrics": {"total_js_bytes": 5000}, "note": "超预算"},
            {"id": "browser-runtime", "status": "NOT_RUN", "metrics": {}, "note": "..."},
        ])
        documents = {"results.yaml": results}
        errors = self.validator._cross_check_performance(self.fixture.root, documents)
        self.assertTrue(any("bundle" in e and "BLOCKED" in e for e in errors), errors)

    def test_not_run_does_not_block(self) -> None:
        results = self._results([
            {"id": "bundle", "status": "NOT_RUN", "metrics": {}, "note": "未构建"},
            {"id": "browser-runtime", "status": "NOT_RUN", "metrics": {}, "note": "..."},
        ])
        documents = {"results.yaml": results}
        errors = self.validator._cross_check_performance(self.fixture.root, documents)
        self.assertEqual(errors, [])

    def test_belt_and_suspenders_catches_stale_pass(self) -> None:
        # Results say bundle PASS, but the budget was tightened so the measured
        # bytes now exceed it. The gate re-evaluates and fail-closes.
        results = self._results([
            {"id": "bundle", "status": "PASS", "metrics": {"total_js_bytes": 5000}, "note": "within budget"},
        ])
        documents = {
            "budget.yaml": {
                "document_type": "performance-budget",
                "initial_load": {"js": {"max": "1KB", "unit": "raw"}},
            },
            "results.yaml": results,
        }
        errors = self.validator._cross_check_performance(self.fixture.root, documents)
        self.assertTrue(any("超预算" in e for e in errors), errors)


class ReportTemplateTests(unittest.TestCase):
    def test_report_data_example_carries_performance_report(self) -> None:
        payload = json.loads(REPORT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("performanceReport", payload)
        block = payload["performanceReport"]
        self.assertEqual(block["status"], "NOT_RUN")
        ids = [s["id"] for s in block["sections"]]
        # 6 sections per doc/log-20260806.md §六.
        self.assertEqual(
            ["bundle", "page-load", "browser-runtime", "memory", "big-data", "weak-network"],
            ids,
        )
        # effectiveCode still present (not clobbered).
        self.assertIn("effectiveCode", payload)


if __name__ == "__main__":
    unittest.main()
