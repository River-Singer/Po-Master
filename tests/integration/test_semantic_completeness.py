from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_ROOT = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPT_ROOT))
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"))

from evaluate_semantic_completeness import (  # noqa: E402
    FRONTEND_BLUEPRINT_BASELINE,
    BACKEND_BP_REFERENCE,
    BACKEND_RESPONSE_PATH,
    evaluate_semantic_completeness,
)


from evaluate_backend_gates import GateEvalError  # noqa: E402


SHA = "a" * 64
OTHER_SHA = "b" * 64


def complete_frontend_state() -> dict:
    return {
        "schema_version": 3,
        "document_type": "frontend-current-state",
        "delivery_state": "complete",
        "conditions": [
            {"id": "business_scope", "state": "passed", "reason_code": "BLUEPRINT-CURRENT"},
            {"id": "frontend_development", "state": "passed", "reason_code": "FRONTEND-VERIFIED"},
            {"id": "backend_responsibility_coverage", "state": "passed", "reason_code": "RESPONSIBILITY-COMPLETE"},
            {"id": "backend_approval", "state": "passed", "reason_code": "BACKEND-APPROVED"},
            {"id": "integration", "state": "passed", "reason_code": "INTEGRATION-VERIFIED"},
            {"id": "release", "state": "passed", "reason_code": "RELEASE-PASSED"},
            {"id": "documentation_closeout", "state": "passed", "reason_code": "DOCUMENTATION-CLOSED"},
        ],
    }


def blocked_frontend_state() -> dict:
    return {
        "schema_version": 3,
        "document_type": "frontend-current-state",
        "delivery_state": "blocked",
        "conditions": [
            {"id": "business_scope", "state": "blocked", "reason_code": "BLUEPRINT-MISSING"},
            {"id": "frontend_development", "state": "pending", "reason_code": "FRONTEND-NOT-VERIFIED"},
            {"id": "backend_responsibility_coverage", "state": "blocked", "reason_code": "RESPONSIBILITY-STALE-OR-INCOMPLETE"},
            {"id": "backend_approval", "state": "pending", "reason_code": "BACKEND-NOT-APPROVED"},
            {"id": "integration", "state": "pending", "reason_code": "INTEGRATION-NOT-VERIFIED"},
            {"id": "release", "state": "pending", "reason_code": "RELEASE-BLOCKED"},
            {"id": "documentation_closeout", "state": "pending", "reason_code": "DOCUMENTATION-NOT-CLOSED"},
        ],
    }


def passing_backend_gates() -> dict:
    return {
        "schema_version": 1,
        "document_type": "backend-gate-evaluation",
        "ok": True,
        "blocked_gates": [],
        "passed_gates": ["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7"],
        "gates": [
            {"id": "B0", "state": "passed", "blockers": []},
            {"id": "B1", "state": "passed", "blockers": []},
            {"id": "B2", "state": "passed", "blockers": []},
            {"id": "B3", "state": "passed", "blockers": []},
            {"id": "B4", "state": "passed", "blockers": []},
            {"id": "B5", "state": "passed", "blockers": []},
            {"id": "B6", "state": "passed", "blockers": []},
            {"id": "B7", "state": "passed", "blockers": []},
        ],
        "semantic_blockers": [],
    }


def blocked_backend_gates() -> dict:
    return {
        "schema_version": 1,
        "document_type": "backend-gate-evaluation",
        "ok": False,
        "blocked_gates": ["B0", "B1", "B2"],
        "passed_gates": [],
        "gates": [
            {"id": "B0", "state": "blocked", "blockers": ["missing BP baseline"]},
            {"id": "B1", "state": "blocked", "blockers": ["missing plan files"]},
            {"id": "B2", "state": "blocked", "blockers": ["missing authorization"]},
        ],
        "semantic_blockers": ["missing BP baseline", "missing plan files", "missing authorization"],
    }


def b7_blocked_backend_gates() -> dict:
    gates = passing_backend_gates()
    gates["ok"] = False
    gates["blocked_gates"] = ["B7"]
    gates["passed_gates"] = ["B0", "B1", "B2", "B3", "B4", "B5", "B6"]
    for gate in gates["gates"]:
        if gate["id"] == "B7":
            gate["state"] = "blocked"
            gate["blockers"] = ["drift register open"]
    gates["semantic_blockers"] = ["drift register open"]
    return gates


class SemanticCompletenessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)

    @staticmethod
    def _write_json(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def _seed_all_pass(self, bp_sha: str = SHA) -> None:
        self._write_json(self.root / FRONTEND_BLUEPRINT_BASELINE, {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": bp_sha},
        })
        (self.root / BACKEND_BP_REFERENCE).parent.mkdir(parents=True, exist_ok=True)
        (self.root / BACKEND_BP_REFERENCE).write_text(
            f"# BP baseline reference\n\n- SHA-256：`{bp_sha}`\n",
            encoding="utf-8",
            newline="\n",
        )
        self._write_json(self.root / BACKEND_RESPONSE_PATH, {
            "schema_version": 1,
            "document_type": "backend-contract-response",
            "outcome": "confirmed",
        })

    def _patch_all(self, frontend_state: dict | None, backend_gates: dict | None, anatomy_current: bool) -> None:
        mocks = {
            "pomaster.build_current_state": mock.patch(
                "pomaster.build_current_state", return_value=frontend_state
            ),
            "evaluate_semantic_completeness.evaluate_backend_gates": mock.patch(
                "evaluate_semantic_completeness.evaluate_backend_gates", return_value=backend_gates
            ),
            "evaluate_semantic_completeness.compile_guide": mock.patch(
                "evaluate_semantic_completeness.compile_guide",
                return_value={"status": "current" if anatomy_current else "drift"},
            ),
        }
        for patch in mocks.values():
            patch.start()
            self.addCleanup(patch.stop)

    def test_empty_project_is_blocked(self) -> None:
        self._patch_all(blocked_frontend_state(), blocked_backend_gates(), False)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("frontend_delivery_complete", result["blocked_conditions"])
        self.assertIn("frontend_p7_documentation_closeout", result["blocked_conditions"])
        self.assertIn("backend_gates_passed", result["blocked_conditions"])
        self.assertIn("backend_b7_documentation_closeout", result["blocked_conditions"])
        self.assertIn("frontend_blueprint_baseline_hash", result["blocked_conditions"])
        self.assertIn("backend_bp_reference_hash", result["blocked_conditions"])
        self.assertIn("backend_response_exists", result["blocked_conditions"])
        self.assertIn("backend_anatomy_current", result["blocked_conditions"])
        self.assertEqual("semantic-completeness-evaluation", result["document_type"])

    def test_frontend_complete_backend_blocked(self) -> None:
        self._seed_all_pass()
        self._patch_all(complete_frontend_state(), blocked_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_gates_passed", result["blocked_conditions"])
        self.assertIn("backend_b7_documentation_closeout", result["blocked_conditions"])
        self.assertNotIn("frontend_delivery_complete", result["blocked_conditions"])
        self.assertNotIn("frontend_p7_documentation_closeout", result["blocked_conditions"])
        self.assertTrue(result["bp_baseline_alignment"]["aligned"])
        self.assertEqual("confirmed", result["backend_response"]["outcome"])

    def test_b7_blocked_but_other_gates_pass(self) -> None:
        self._seed_all_pass()
        self._patch_all(complete_frontend_state(), b7_blocked_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_gates_passed", result["blocked_conditions"])
        self.assertIn("backend_b7_documentation_closeout", result["blocked_conditions"])

    def test_bp_hash_mismatch_blocks(self) -> None:
        self._seed_all_pass(bp_sha=SHA)
        # Override backend reference to a different hash.
        (self.root / BACKEND_BP_REFERENCE).write_text(
            f"# BP baseline reference\n\n- SHA-256：`{OTHER_SHA}`\n",
            encoding="utf-8",
            newline="\n",
        )
        self._patch_all(complete_frontend_state(), passing_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("bp_baseline_aligned", result["blocked_conditions"])
        self.assertFalse(result["bp_baseline_alignment"]["aligned"])

    def test_backend_response_missing_blocks(self) -> None:
        self._seed_all_pass()
        (self.root / BACKEND_RESPONSE_PATH).unlink()
        self._patch_all(complete_frontend_state(), passing_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_response_exists", result["blocked_conditions"])

    def test_backend_response_unapproved_outcome_blocks(self) -> None:
        self._seed_all_pass()
        self._write_json(self.root / BACKEND_RESPONSE_PATH, {
            "schema_version": 1,
            "document_type": "backend-contract-response",
            "outcome": "rejected",
        })
        self._patch_all(complete_frontend_state(), passing_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_response_outcome", result["blocked_conditions"])

    def test_backend_anatomy_drift_blocks(self) -> None:
        self._seed_all_pass()
        self._patch_all(complete_frontend_state(), passing_backend_gates(), False)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_anatomy_current", result["blocked_conditions"])

    def test_all_pass(self) -> None:
        self._seed_all_pass()
        self._patch_all(complete_frontend_state(), passing_backend_gates(), True)
        result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertTrue(result["ok"], result)
        self.assertEqual([], result["blocked_conditions"])
        self.assertEqual([], result["blockers"])
        self.assertTrue(result["bp_baseline_alignment"]["aligned"])
        self.assertEqual("confirmed", result["backend_response"]["outcome"])
        self.assertEqual("current", result["backend_anatomy"]["status"])
        self.assertEqual("semantic-completeness-evaluation", result["document_type"])

    def test_evaluator_catches_backend_gate_eval_error(self) -> None:
        self._seed_all_pass()
        with mock.patch("pomaster.build_current_state", return_value=complete_frontend_state()):
            with mock.patch("evaluate_semantic_completeness.evaluate_backend_gates", side_effect=GateEvalError("disk failure")):
                with mock.patch("evaluate_semantic_completeness.compile_guide", return_value={"status": "current"}):
                    result = evaluate_semantic_completeness(self.root, "task-1", "base..head")
        self.assertFalse(result["ok"])
        self.assertIn("backend_gates_available", result["blocked_conditions"])
        self.assertTrue(any("disk failure" in blocker for blocker in result["blockers"]))


if __name__ == "__main__":
    unittest.main()
