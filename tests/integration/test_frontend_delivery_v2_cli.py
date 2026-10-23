from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "legacy" / "scripts" / "validate_frontend_delivery_v2.py"
FIXTURES = PACKAGE_ROOT / "tests" / "fixtures" / "frontend-delivery-v2"


class FrontendDeliveryV2CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )

    def test_contract_and_good_document_pass(self) -> None:
        result = self.run_cli(
            "--document-type",
            "blueprint-baseline",
            "--document",
            str(FIXTURES / "good-blueprint-baseline.json"),
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn('"ok": true', result.stdout)

    def test_bad_documents_fail_closed(self) -> None:
        cases = {
            "bad-blueprint-no-version.json": "blueprint-baseline",
            "bad-feedback-status.json": "bp-feedback-register",
            "bad-exception-redline.json": "frontend-readiness-audit",
            "bad-backend-unconfirmed-baseline.json": "backend-capability-api-proposal",
        }
        for filename, document_type in cases.items():
            with self.subTest(filename=filename):
                result = self.run_cli(
                    "--document-type", document_type, "--document", str(FIXTURES / filename)
                )
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertIn('"ok": false', result.stdout)

    def test_project_mode_detects_missing_profile_output_and_bad_cross_reference(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_root = root / "outputs/frontend/00_input"
            working = root / "outputs/frontend/10_working"
            input_root.mkdir(parents=True)
            working.mkdir(parents=True)
            shutil.copy2(FIXTURES / "good-blueprint-baseline.json", input_root / "blueprint-baseline.yaml")
            shutil.copy2(FIXTURES / "good-working-status.json", working / "00_working-status.yaml")
            baseline = json.loads((input_root / "blueprint-baseline.yaml").read_text(encoding="utf-8"))
            (working / "06_traceability-impact-graph.yaml").write_text(json.dumps({
                "schema_version": 2,
                "document_type": "traceability-impact-graph",
                "blueprint_sha256": baseline["blueprint"]["sha256"],
                "nodes": [{"id": "RULE-ORDER", "kind": "rule", "coordinate_state": "planned", "repository_coordinate": None}],
                "edges": [{"id": "EDGE-BAD-REF", "source_id": "RULE-ORDER", "relation": "invokes", "target_id": "CODE-MISSING", "evidence_state": "unknown"}],
            }), encoding="utf-8")
            result = self.run_cli("--project-root", str(root))
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(any("profile" in error for error in report["errors"]), report)
            self.assertTrue(any("orphan endpoint" in error for error in report["errors"]), report)



class MaintenanceReceiptDigestTests(unittest.TestCase):
    """P3-7 (PM-OUT-06): maintenance receipts are re-checked by value, not by format."""

    TASK = "07-15-order"

    def setUp(self) -> None:
        scripts = Path(__file__).resolve().parents[2] / "components/what-frontend-coding-should-do/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import delivery_truth_contract  # noqa: PLC0415
        import validate_frontend_delivery  # noqa: PLC0415

        self.digests = delivery_truth_contract.maintenance_receipt_digests
        self.check = validate_frontend_delivery._cross_check_receipt_digests
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.anatomy = {"document_type": "frontend-anatomy-sync-receipt", "task_id": self.TASK, "decision": "changed"}
        self.handoff = {"document_type": "frontend-backend-sync-receipt", "task_id": self.TASK, "decision": "no_relevant_impact"}
        reconciliation = {"state": "verified", "task_id": self.TASK, "modules": ["MODULE-ORDER"]}
        digests = self.digests(reconciliation, self.anatomy, self.handoff)
        self.lifecycle = {
            "document_type": "frontend-lifecycle",
            "verification_reconciliation": reconciliation,
            "tracks": {"anatomy": {"state": "current", "review_range": "base..head",
                                   "receipt_sha256": digests["anatomy_receipt_sha256"]}},
        }
        self.receipt = {
            "document_type": "frontend-maintenance-receipt", "task_id": self.TASK, "review_range": "base..head",
            "source_digest": digests["source_digest"],
            "anatomy_lane": {"decision": "changed", "receipt_sha256": digests["anatomy_receipt_sha256"]},
            "handoff_lane": {"decision": "no_relevant_impact", "receipt_sha256": digests["handoff_receipt_sha256"]},
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def documents(self, **overrides) -> dict:
        documents = {
            "outputs/frontend/10_planned/00_lifecycle.yaml": self.lifecycle,
            f"outputs/frontend/20_verified/receipts/{self.TASK}.maintenance.yaml": self.receipt,
            f"outputs/frontend/20_verified/lane-receipts/anatomy/{self.TASK}.yaml": self.anatomy,
            f"outputs/handoffs/frontend-to-backend/sync-receipts/{self.TASK}.yaml": self.handoff,
        }
        documents.update(overrides)
        return {key: value for key, value in documents.items() if value is not None}

    def test_current_receipt_recomputes_clean(self) -> None:
        self.assertEqual([], self.check(self.root, self.documents()))

    def test_maintenance_receipt_digest_tampered(self) -> None:
        forged = {**self.receipt, "source_digest": "f" * 64}
        errors = self.check(self.root, self.documents(**{
            f"outputs/frontend/20_verified/receipts/{self.TASK}.maintenance.yaml": forged,
        }))
        self.assertTrue(any("source_digest" in item for item in errors), errors)

        edited_lane = {**self.handoff, "decision": "changed"}
        errors = self.check(self.root, self.documents(**{
            f"outputs/handoffs/frontend-to-backend/sync-receipts/{self.TASK}.yaml": edited_lane,
        }))
        self.assertTrue(any("handoff_lane" in item for item in errors), errors)

    def test_historical_receipt_only_needs_its_lane_files(self) -> None:
        stale_lifecycle = {**self.lifecycle, "tracks": {"anatomy": {"state": "reconciling"}}}
        edited_lane = {**self.handoff, "decision": "changed"}
        self.assertEqual([], self.check(self.root, self.documents(**{
            "outputs/frontend/10_planned/00_lifecycle.yaml": stale_lifecycle,
            f"outputs/handoffs/frontend-to-backend/sync-receipts/{self.TASK}.yaml": edited_lane,
        })))
        errors = self.check(self.root, self.documents(**{
            "outputs/frontend/10_planned/00_lifecycle.yaml": stale_lifecycle,
            f"outputs/frontend/20_verified/lane-receipts/anatomy/{self.TASK}.yaml": None,
        }))
        self.assertTrue(any("anatomy_lane" in item and "不存在" in item for item in errors), errors)

if __name__ == "__main__":
    unittest.main()
