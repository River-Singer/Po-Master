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


if __name__ == "__main__":
    unittest.main()
