from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "components/what-frontend-coding-should-do/scripts"
sys.path.insert(0, str(SCRIPTS))

from compile_frontend_technical_audit import AuditError, DIMENSIONS, compile_audit  # noqa: E402
from compile_uiux_functional_spec import compile_spec, validate_spec  # noqa: E402
from manage_blueprint_feedback import (  # noqa: E402
    ContractError,
    apply_delta_to_register,
    build_delta_acceptance_receipt,
    build_feedback_register,
    feedback_set_sha256,
    import_batch_responses,
    reset_mode,
    select_mode,
)
from manage_frontend_lifecycle import LifecycleError, authorize, maintenance_receipt, reconcile  # noqa: E402


SHA = "a" * 64


def baseline() -> dict:
    return {
        "schema_version": 2,
        "document_type": "blueprint-baseline",
        "blueprint": {
            "id": "BP-ORDER", "version": "1", "sha256": SHA, "source_ref": "outputs/bp/blueprint.yaml",
            "issued_by": "BP-OWNER", "issued_at": "2026-07-15T08:00:00+08:00",
            "approval_state": "approved", "effective_state": "effective",
        },
        "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"},
        "scope_ids": ["MODULE-ORDER"],
        "semantic_model": {"processes": [{"id": "MODULE-ORDER"}]},
    }


def findings() -> dict:
    items = []
    for index, dimension in enumerate(DIMENSIONS):
        disposition = "bp-feedback" if dimension == "rule-state" else "no-action"
        items.append(
            {
                "id": f"AUDIT-{index + 1:02d}",
                "dimension": dimension,
                "scope_ids": ["MODULE-ORDER"],
                "current_evidence": [f"blueprint:{dimension}"],
                "technical_conflict": "未发现冲突" if disposition == "no-action" else "撤回后审批行为未定义",
                "business_consequence": "保持当前范围" if disposition == "no-action" else "可能产生无效状态变化",
                "why_bp_needed": "无需 BP 裁决" if disposition == "no-action" else "状态口径属于业务事实",
                "options": [
                    {"id": f"OPT-{index + 1:02d}-A", "label": "维持", "business_consequence": "保持现状"},
                    {"id": f"OPT-{index + 1:02d}-B", "label": "调整", "business_consequence": "改变行为"},
                ],
                "recommended_option_id": f"OPT-{index + 1:02d}-A",
                "recommendation": "采用证据最充分方案",
                "blocking_role": "bp" if disposition == "bp-feedback" else "none",
                "priority": "blocker" if disposition == "bp-feedback" else "low",
                "dependency_ids": [],
                "disposition": disposition,
                "risk_domain": "authorization" if disposition == "bp-feedback" else "usability",
            }
        )
    return {"schema_version": 1, "document_type": "frontend-technical-audit-findings", "blueprint_sha256": SHA, "findings": items}


class AuditUiuxLifecycleGateTests(unittest.TestCase):
    def test_audit_coverage_is_computed_and_feedback_rejects_tampering(self) -> None:
        assessment = compile_audit(baseline(), findings())
        self.assertTrue(assessment["audit_complete"])
        self.assertEqual(len(DIMENSIONS), len(assessment["coverage_receipt"]["coverage_units"]))
        register = build_feedback_register(baseline(), assessment)
        self.assertEqual(1, len(register["questions"]))

        tampered = json.loads(json.dumps(assessment))
        tampered["coverage_receipt"]["coverage_units"].pop()
        with self.assertRaises(ContractError):
            build_feedback_register(baseline(), tampered)
        incomplete = findings()
        incomplete["findings"].pop()
        with self.assertRaises(AuditError):
            compile_audit(baseline(), incomplete)

    def test_partial_batch_preserves_valid_answer_and_reports_invalid_entries(self) -> None:
        register = select_mode(build_feedback_register(baseline(), compile_audit(baseline(), findings())), "batch")
        question = register["questions"][0]
        response = {
            "schema_version": 1,
            "document_type": "bp-feedback-response",
            "feedback_register_sha256": feedback_set_sha256(register),
            "responses": [
                {"question_id": question["id"], "option_id": question["options"][0]["id"]},
                {"question_id": "FB-UNKNOWN", "option_id": "OPT-NO"},
            ],
        }
        updated = import_batch_responses(register, response, allow_partial=True)
        self.assertEqual([question["id"]], updated["last_batch_report"]["applied"])
        self.assertEqual(["FB-UNKNOWN"], updated["last_batch_report"]["unknown"])
        self.assertEqual("answered-pending-normalization", updated["questions"][0]["status"])
        reset = reset_mode(updated)
        self.assertEqual("unselected", reset["response_mode"])
        self.assertEqual("open", reset["questions"][0]["status"])

    def test_approved_delta_emits_receipt_and_resolves_same_register(self) -> None:
        register = build_feedback_register(baseline(), compile_audit(baseline(), findings()))
        question_id = register["questions"][0]["id"]
        delta = {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-01", "version": "1.0.0", "base_blueprint_version": "1",
                "base_blueprint_sha256": SHA, "owner": "BP-OWNER", "approved_at": "2026-07-15T12:00:00+08:00",
                "approval_state": "approved", "approval_ref": "APR-ORDER-01", "affected_ids": ["MODULE-ORDER"],
                "changes": [{"id": "CHANGE-ORDER-01", "target_id": "MODULE-ORDER", "decision": "撤回后拒绝审批", "resolves_feedback_ids": [question_id]}],
                "exceptions": [], "supersedes": [],
            },
        }
        receipt = build_delta_acceptance_receipt(baseline(), delta, register)
        self.assertEqual([question_id], receipt["resolved_feedback_ids"])
        updated = apply_delta_to_register(register, delta)
        self.assertEqual("resolved", updated["questions"][0]["status"])
        self.assertIn("DELTA-ORDER-01", updated["questions"][0]["decision_ref"])

        unauthorized = json.loads(json.dumps(delta))
        unauthorized["authority"] = "frontend"
        with self.assertRaises(ContractError):
            build_delta_acceptance_receipt(baseline(), unauthorized, register)

    def test_uiux_machine_source_is_complete_even_when_branding_is_absent(self) -> None:
        assessment = compile_audit(baseline(), findings())
        process = {
            "schema_version": 2,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": SHA,
            "pages": [{"id": "PAGE-ORDER", "name": "订单", "permissions": ["ROLE-APPROVER"]}],
        }
        spec = compile_spec(baseline(), process, assessment)
        self.assertEqual([], validate_spec(spec))
        self.assertTrue(spec["provider_neutral"])
        self.assertFalse(spec["provider_overlay"]["required"])
        self.assertEqual("gap", spec["page_contracts"][0]["visual_hierarchy"]["status"])
        self.assertEqual("proposed", spec["page_contracts"][0]["permissions"]["status"])
        self.assertEqual("frontend-engineering-proposal", spec["page_contracts"][0]["permissions"]["authority"])

    def test_only_ready_modules_authorize_and_reconciliation_requires_four_evidence_kinds(self) -> None:
        status = {
            "schema_version": 2, "document_type": "working-status", "phase": "readiness",
            "blueprint_sha256": SHA, "scope_ids": ["MODULE-ORDER"],
            "profile_confirmation": {"state": "confirmed", "recommended_profile": "full", "selected_profile": "full"},
            "compile_authorized": True,
            "implementation_authorization": {"state": "not-authorized"},
            "verification_reconciliation": {"state": "not-started"},
        }
        readiness = {
            "schema_version": 2, "document_type": "frontend-readiness-audit", "blueprint_sha256": SHA,
            "modules": [{"id": "MODULE-ORDER", "gates": [{"role": "frontend", "readiness": "fully-ready", "state": "ready"}]}],
            "exceptions": [],
        }
        uiux = {
            "schema_version": 2, "document_type": "uiux-functional-spec", "blueprint_sha256": SHA,
            "page_contracts": [{
                "id": "PAGE-ORDER", "module_ids": ["MODULE-ORDER"],
                **{field: {"status": "confirmed", "value": [field], "evidence": ["BP"]}
                   for field in ("information_architecture", "work_context", "layout_regions", "business_states", "request_states", "edit_states", "mode_states", "permissions", "feedback_recovery", "keyboard_accessibility", "acceptance")},
            }],
        }
        authorized = authorize(status, readiness, uiux, "USER-OWNER", "2026-07-15T10:00:00+08:00", ["MODULE-ORDER"], [], "2026-07-16T10:00:00+08:00", ["blueprint changes"])
        self.assertEqual("authorized", authorized["implementation_authorization"]["state"])
        bad_readiness = json.loads(json.dumps(readiness))
        bad_readiness["modules"][0]["gates"][0]["state"] = "blocked"
        with self.assertRaises(LifecycleError):
            authorize(status, bad_readiness, uiux, "USER-OWNER", "2026-07-15T10:00:00+08:00", ["MODULE-ORDER"], [], "2026-07-16T10:00:00+08:00", ["blueprint changes"])
        gap_uiux = json.loads(json.dumps(uiux))
        gap_uiux["page_contracts"][0]["acceptance"] = {"status": "gap", "value": None, "gap_reason": "missing"}
        with self.assertRaises(LifecycleError):
            authorize(status, readiness, gap_uiux, "USER-OWNER", "2026-07-15T10:00:00+08:00", ["MODULE-ORDER"], [], "2026-07-16T10:00:00+08:00", ["blueprint changes"])

        evidence = {
            "schema_version": 1, "document_type": "frontend-verification-evidence", "blueprint_sha256": SHA,
            "module_results": [{"id": "MODULE-ORDER", "outcome": "verified", "evidence": {"code": ["src/order.ts#OrderPage"], "api": ["GET /orders trace"], "test": ["test:order-pass"], "runtime": ["runtime:order-smoke"]}}],
        }
        reconciled = reconcile(authorized, evidence, "USER-OWNER", "2026-07-15T12:00:00+08:00")
        self.assertEqual("verified", reconciled["verification_reconciliation"]["state"])
        receipt = maintenance_receipt(reconciled, "07-15-order", "base..head")
        self.assertEqual("changed", receipt["decision"])

        incomplete = json.loads(json.dumps(evidence))
        del incomplete["module_results"][0]["evidence"]["runtime"]
        with self.assertRaises(LifecycleError):
            reconcile(authorized, incomplete, "USER-OWNER", "2026-07-15T12:00:00+08:00")


    def test_technical_audit_output_allowed_in_10_planned(self) -> None:
        """PR-04: technical audit may write to 10_planned during migration."""
        import os
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline_path = root / "baseline.yaml"
            findings_path = root / "findings.yaml"
            baseline_path.write_text(json.dumps(baseline()), encoding="utf-8")
            findings_path.write_text(json.dumps(findings()), encoding="utf-8")
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            result = subprocess.run(
                [
                    sys.executable, str(SCRIPTS / "compile_frontend_technical_audit.py"),
                    "--project-root", str(root),
                    "--baseline", str(baseline_path),
                    "--findings", str(findings_path),
                    "--output", "outputs/frontend/10_planned/03_technical-assessment.yaml",
                    "--confirm",
                ],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(
                (root / "outputs/frontend/10_planned/03_technical-assessment.yaml").is_file()
            )


if __name__ == "__main__":
    unittest.main()
