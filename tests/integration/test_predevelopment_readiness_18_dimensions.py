from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_readiness.py"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


class PredevelopmentReadinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self._write_fixture()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _write_fixture(self) -> None:
        planned = self.root / "outputs" / "frontend" / "10_planned"
        (self.root / "outputs" / "frontend" / "00_input").mkdir(parents=True, exist_ok=True)
        self._write(self.root / "outputs" / "frontend" / "00_input" / "blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-T", "version": "1", "sha256": "a" * 64},
        })
        self._write(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": "a" * 64,
            "tasks": [{"id": "TASK-T", "page_id": "PAGE-T", "action_ids": ["ACTION-T"], "acceptance_ids": ["AC-T"]}],
            "pages": [{"id": "PAGE-T"}],
            "scenes": [{"id": "SCENE-T", "task_id": "TASK-T", "page_id": "PAGE-T", "acceptance_id": "AC-T", "given": "g", "when": "w", "then": "t"}],
        })
        self._write(planned / "08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": "a" * 64,
            "provider_neutral": True,
            "page_contracts": [{"id": "PAGE-T", "action_surfaces": [{"action_id": "ACTION-T"}]}],
            "acceptance_scenarios": [],
            "provider_overlay": {"required": False, "present": False},
        })
        self._write(planned / "05_engineering-decisions.yaml", {
            "schema_version": 3,
            "document_type": "engineering-decision-log",
            "blueprint_sha256": "a" * 64,
            "decisions": [],
        })
        self._write(planned / "09_implementation-plan.yaml", {
            "schema_version": 3,
            "document_type": "frontend-implementation-plan",
            "blueprint_sha256": "a" * 64,
            "implementation_mode": "integrated",
            "scope_ids": [],
            "slices": [{"id": "SLICE-T", "status": "planned", "page_ids": ["PAGE-T"], "goal": "g"}],
            "acceptance_plan": [],
            "hard_spec_semantic_ids": [],
            "blockers": [],
        })

    def test_compile_readiness_is_dry_run_by_default(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["dry_run"])
        self.assertEqual("UNASSESSED", report["overall_status"])
        self.assertIn("scope", report["dimensions"])
        self.assertFalse((self.root / "outputs" / "frontend" / "10_planned" / "predevelopment-consistency-report.yaml").exists())

    def test_compile_readiness_writes_report_on_confirm(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root), "--confirm"],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report_path = self.root / "outputs" / "frontend" / "10_planned" / "predevelopment-consistency-report.yaml"
        self.assertTrue(report_path.is_file())
        document = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual("predevelopment-consistency-report", document["document_type"])
        self.assertEqual(10, len(document["dimensions"]))
        self.assertEqual("a" * 64, document["blueprint_sha256"])

    def test_draft_api_requirement_prevents_data_api_approved(self) -> None:
        planned = self.root / "outputs" / "frontend" / "10_planned"
        self._write(planned / "06_api-requirement-registry.yaml", {
            "schema_version": 1,
            "document_type": "api-requirement-registry",
            "blueprint_sha256": "a" * 64,
            "requirements": [
                {"id": "API-1", "type": "query", "status": "DRAFT", "classification": "QUERY"},
            ],
        })
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        report = json.loads(result.stdout)
        self.assertEqual("DRAFT", report["dimensions"]["data_api"])

    def test_stale_authoritative_report_is_rejected(self) -> None:
        self._write(self.root / "outputs" / "frontend" / "10_planned" / "predevelopment-consistency-report.yaml", {
            "schema_version": 1,
            "document_type": "predevelopment-consistency-report",
            "blueprint_sha256": "b" * 64,
            "dimensions": [
                {"id": dim_id, "name": dim_id, "status": "APPROVED", "readiness_state": "APPROVED"}
                for dim_id in (
                    "scope", "decision", "screen", "component", "state",
                    "data_api", "runtime", "quality", "delivery", "consistency",
                )
            ],
            "overall_status": "APPROVED",
        })
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        report = json.loads(result.stdout)
        self.assertEqual("BLOCKED", report["dimensions"]["consistency"])
        self.assertTrue(any("blueprint_sha256" in b for b in report["document"]["dimensions"][-1]["blockers"]))

    def test_planned_slice_is_not_delivery_approved(self) -> None:
        report = json.loads(subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        ).stdout)
        self.assertEqual("DRAFT", report["dimensions"]["delivery"])


if __name__ == "__main__":
    unittest.main()
