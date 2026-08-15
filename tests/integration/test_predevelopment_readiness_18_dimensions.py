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

    def test_stale_report_is_ignored_and_re_derived(self) -> None:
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
        self.assertEqual("UNASSESSED", report["dimensions"]["component"])
        self.assertEqual("DRAFT", report["dimensions"]["delivery"])
        self.assertEqual("UNASSESSED", report["dimensions"]["consistency"])

    def test_find_artifact_prefers_primary_type_not_alphabetical(self) -> None:
        planned = self.root / "outputs" / "frontend" / "10_planned"
        # Scope primary (sorts AFTER 02_process-task-interface, so alphabetical would lose).
        self._write(planned / "screen-scene-action-denominator.yaml", {
            "schema_version": 1, "document_type": "screen-scene-action-denominator",
            "blueprint_sha256": "a" * 64,
            "dimensions": [{"id": "D1", "status": "APPROVED"}],
        })
        # Component primary + a decoy fallback that sorts earlier and would mis-score.
        self._write(planned / "component-selection-register.yaml", {
            "schema_version": 1, "document_type": "component-selection-register",
            "blueprint_sha256": "a" * 64,
            "component_selections": [{"capability_id": "C1", "name_zh": "按钮", "category": "control", "status": "APPROVED"}],
            "component_gaps": [],
        })
        self._write(planned / "component-registry.yaml", {
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": "a" * 64,
            "components": [],
        })
        # State primary + a decoy fallback that sorts earlier and would mis-score.
        self._write(planned / "state-ownership-matrix.yaml", {
            "schema_version": 1, "document_type": "state-ownership-matrix",
            "blueprint_sha256": "a" * 64,
            "states": [{"state_id": "S1", "owner": "pages/t", "category": "ui"}],
        })
        self._write(planned / "state-machine-registry.yaml", {
            "schema_version": 1, "document_type": "state-machine-registry",
            "blueprint_sha256": "a" * 64,
            "machines": [],
        })
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        report = json.loads(result.stdout)
        self.assertEqual("APPROVED", report["dimensions"]["scope"])
        self.assertEqual("APPROVED", report["dimensions"]["component"])
        self.assertEqual("APPROVED", report["dimensions"]["state"])

    def test_planned_slice_is_not_delivery_approved(self) -> None:
        report = json.loads(subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        ).stdout)
        self.assertEqual("DRAFT", report["dimensions"]["delivery"])


    def test_all_ten_dimensions_can_reach_approved(self) -> None:
        """PR-01: with the new producers + populated artifacts all 10 dims APPROVED."""
        planned = self.root / "outputs" / "frontend" / "10_planned"
        # scope: process-task-interface pages APPROVED
        self._write(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": "a" * 64,
            "tasks": [{"id": "TASK-T", "page_id": "PAGE-T", "action_ids": ["ACTION-T"], "acceptance_ids": ["AC-T"]}],
            "pages": [{"id": "PAGE-T", "status": "APPROVED"}],
            "scenes": [{"id": "SCENE-T", "task_id": "TASK-T", "page_id": "PAGE-T", "acceptance_id": "AC-T", "given": "g", "when": "w", "then": "t"}],
        })
        # decision: decision-closure-register with APPROVED decision
        # _find_artifact now deterministically prefers decision-closure-register
        # (the primary type); the engineering-decision-log file is kept only as
        # an upstream fallback.
        self._write(planned / "05_engineering-decisions.yaml", {
            "schema_version": 3,
            "document_type": "engineering-decision-log",
            "blueprint_sha256": "a" * 64,
            "decisions": [{"id": "DEC-T", "status": "accepted", "decision": "Q"}],
        })
        self._write(planned / "decision-closure-register.yaml", {
            "schema_version": 1,
            "document_type": "decision-closure-register",
            "blueprint_sha256": "a" * 64,
            "decisions": [{"id": "DEC-T", "status": "APPROVED", "question": "Q"}],
        })
        # component: selection register with APPROVED selection, no gaps
        self._write(planned / "component-selection-register.yaml", {
            "schema_version": 1,
            "document_type": "component-selection-register",
            "blueprint_sha256": "a" * 64,
            "component_selections": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control", "status": "APPROVED"}],
            "component_gaps": [],
            "component_demand": [],
        })
        # state: ownership matrix with owner + category
        self._write(planned / "state-ownership-matrix.yaml", {
            "schema_version": 1,
            "document_type": "state-ownership-matrix",
            "blueprint_sha256": "a" * 64,
            "states": [{"state_id": "S-T", "owner": "pages/t", "category": "ui"}],
        })
        # data_api: api requirements ACCEPTED
        self._write(planned / "06_api-requirement-registry.yaml", {
            "schema_version": 1,
            "document_type": "api-requirement-registry",
            "blueprint_sha256": "a" * 64,
            "requirements": [{"id": "API-1", "type": "query", "status": "APPROVED", "classification": "QUERY"}],
        })
        # runtime: capability envelope APPROVED
        self._write(planned / "runtime-capability-envelope.yaml", {
            "schema_version": 1,
            "document_type": "runtime-capability-envelope",
            "blueprint_sha256": "a" * 64,
            "capabilities": [{"id": "RUNTIME.WEB", "name": "Web", "status": "APPROVED", "support_level": "supported"}],
        })
        # quality: test fixtures APPROVED
        self._write(planned / "test-fixture-plan.yaml", {
            "schema_version": 1,
            "document_type": "test-fixture-plan",
            "blueprint_sha256": "a" * 64,
            "fixtures": [{"id": "FX-1", "status": "APPROVED"}],
        })
        # delivery: implementation plan slices APPROVED
        self._write(planned / "09_implementation-plan.yaml", {
            "schema_version": 3,
            "document_type": "frontend-implementation-plan",
            "blueprint_sha256": "a" * 64,
            "implementation_mode": "integrated",
            "scope_ids": [],
            "slices": [{"id": "SLICE-T", "status": "APPROVED", "page_ids": ["PAGE-T"], "goal": "g"}],
            "acceptance_plan": [],
            "hard_spec_semantic_ids": [],
            "blockers": [],
        })
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root), "--confirm"],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual("APPROVED", report["overall_status"])
        for dim_id in ("scope", "decision", "screen", "component", "state", "data_api", "runtime", "quality", "delivery", "consistency"):
            self.assertEqual("APPROVED", report["dimensions"][dim_id], dim_id)


if __name__ == "__main__":
    unittest.main()
