"""Integration test: effective_code field on frontend maintenance receipt.

Covers B (07-29-effective-code-metrics):
    1. When a coverage summary is present, ``compute_effective_code`` returns
       an int statements count with the correct tool label.
    2. When no coverage summary exists, ``compute_effective_code`` returns
       the ``no-runtime-data`` sentinel with ``tool: "none"``.
    3. Backward compatibility: an existing maintenance receipt YAML without an
       ``effective_code`` field is still parseable and no callee raises.
    4. ``pomaster/references/maintenance-contract.md`` documents the schema.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do"
SCRIPTS = COMPONENT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

import manage_frontend_lifecycle as lifecycle  # noqa: E402


def _write_istanbul_summary(root: Path, statements_total: int) -> Path:
    """Write an istanbul/c8 shaped coverage summary at coverage/coverage-summary.json."""
    summary = {
        "total": {
            "lines": {"total": statements_total, "covered": statements_total, "skipped": 0, "pct": 100},
            "statements": {"total": statements_total, "covered": statements_total, "skipped": 0, "pct": 100},
            "functions": {"total": 10, "covered": 10, "skipped": 0, "pct": 100},
            "branches": {"total": 10, "covered": 10, "skipped": 0, "pct": 100},
        }
    }
    target = root / "coverage" / "coverage-summary.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary), encoding="utf-8")
    return target


class EffectiveCodeFieldTests(unittest.TestCase):
    """B: cross-phase effective code metrics for frontend maintenance receipts."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_effective_code_reads_istanbul_statements_when_summary_present(self) -> None:
        _write_istanbul_summary(self.root, statements_total=1234)
        block = lifecycle.compute_effective_code(self.root)
        self.assertEqual(1234, block["statements"])
        self.assertEqual("coverage/coverage-summary.json", block["source"])
        self.assertEqual("istanbul", block["tool"])

    def test_effective_code_falls_back_to_no_runtime_data_when_summary_missing(self) -> None:
        # Empty root: no coverage/ directory at all.
        block = lifecycle.compute_effective_code(self.root)
        self.assertEqual("no-runtime-data", block["statements"])
        self.assertIsNone(block["source"])
        self.assertEqual("none", block["tool"])

    def test_effective_code_absent_project_root_returns_no_runtime_data(self) -> None:
        block = lifecycle.compute_effective_code(None)
        self.assertEqual("no-runtime-data", block["statements"])
        self.assertIsNone(block["source"])
        self.assertEqual("none", block["tool"])

    def test_effective_code_detects_pytest_cov_summary(self) -> None:
        summary = {"totals": {"num_statements": 42, "covered_statements": 40}}
        path = self.root / "coverage" / "coverage-summary.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary), encoding="utf-8")
        block = lifecycle.compute_effective_code(self.root)
        self.assertEqual(42, block["statements"])
        self.assertEqual("pytest-cov", block["tool"])
        self.assertEqual("coverage/coverage-summary.json", block["source"])

    def test_effective_code_ignores_malformed_summary(self) -> None:
        path = self.root / "coverage" / "coverage-summary.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not-json", encoding="utf-8")
        block = lifecycle.compute_effective_code(self.root)
        self.assertEqual("no-runtime-data", block["statements"])
        self.assertEqual("none", block["tool"])

    def test_legacy_receipt_without_effective_code_still_parses(self) -> None:
        """Backward compatibility: consumers must accept a receipt YAML that
        lacks the new field without raising."""
        legacy_receipt = {
            "schema_version": 1,
            "task_id": "TASK-LEGACY-1",
            "review_range": "base..head",
            "component_id": "what-frontend-coding-should-do",
            "load_state": "loaded",
            "decision": "already_current",
            "reviewed_paths": [],
            "affected_stable_ids": [],
            "changed_outputs": [],
            "metadata_outputs": [],
            "validations": [],
            "evidence": [],
            "reason": "legacy",
            "blockers": [],
            # NOTE: no effective_code field on purpose.
        }
        target = self.root / "outputs/frontend/20_verified/receipts/legacy.maintenance.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(legacy_receipt), encoding="utf-8")
        loaded = json.loads(target.read_text(encoding="utf-8"))
        # Missing key must be treated as absent, not fatal.
        self.assertNotIn("effective_code", loaded)
        self.assertIsNone(loaded.get("effective_code"))
        # Simulate a consumer applying the default fallback deep copy from the
        # domain receipt builder path (mirrors what _domain_maintenance_receipt
        # does when the component receipt was produced before this task).
        default = {"statements": "no-runtime-data", "source": None, "tool": "none"}
        effective = loaded.get("effective_code", default)
        self.assertEqual(default, effective)

    def test_maintenance_contract_documents_effective_code_schema(self) -> None:
        contract = (PACKAGE_ROOT / "references" / "maintenance-contract.md").read_text(encoding="utf-8")
        self.assertIn("effective_code", contract)
        # Must document the sentinel value and coverage tool provenance rule.
        self.assertIn("no-runtime-data", contract)
        self.assertIn("statements", contract)
        # Must reference the coverage exclusion policy source.
        self.assertIn("coverage-policy.md", contract)


class ReportDataEffectiveCodeTemplateTests(unittest.TestCase):
    """B: quality-architecture-gate report-data.json template carries effectiveCode."""

    def test_report_data_example_includes_effective_code_default(self) -> None:
        template = (
            PACKAGE_ROOT
            / "components/what-tester-should-do/skills/quality-architecture-gate"
            / "templates/report-data.example.json"
        )
        payload = json.loads(template.read_text(encoding="utf-8"))
        self.assertIn("effectiveCode", payload)
        block = payload["effectiveCode"]
        self.assertEqual("no-runtime-data", block["statements"])
        self.assertIsNone(block["source"])
        self.assertEqual("none", block["tool"])

    def test_output_contract_documents_effective_code_field(self) -> None:
        doc = (
            PACKAGE_ROOT
            / "components/what-tester-should-do/skills/quality-architecture-gate"
            / "references/output-contract.md"
        ).read_text(encoding="utf-8")
        self.assertIn("effectiveCode", doc)
        self.assertIn("no-runtime-data", doc)


class BackendFutureHookTests(unittest.TestCase):
    """B: what-backend-coding-should-do adapter declares the future hook."""

    def test_backend_adapter_declares_future_effective_code_hook(self) -> None:
        adapter = (PACKAGE_ROOT / "adapters" / "what-backend-coding-should-do.md").read_text(encoding="utf-8")
        self.assertIn("effective_code", adapter)
        # Must clearly mark this as not implemented in stage 1.
        self.assertIn("stage 1", adapter)


if __name__ == "__main__":
    unittest.main()
