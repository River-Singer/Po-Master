from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_preimplementation.py"
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"
SOURCE_MANAGER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/manage_frontend_backend_source.py"
HANDOFF_COMPILER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_backend_handoff.py"
sys.path.insert(0, str(SCRIPT.parent))
from compile_frontend_preimplementation import (  # noqa: E402
    PreparationError,
    verify_trellis_hard_spec_context,
)
from delivery_truth_contract import pretty_bytes as truth_pretty_bytes, reconcile_matrix  # noqa: E402
DIMENSIONS = (
    "background", "actor", "object", "process", "rule-state",
    "page-ui", "engineering", "backend", "acceptance-nfr",
)
HARD_SPEC_ASSETS = PACKAGE_ROOT / "components/frontend-hard-spec/assets/universal"
HARD_SPEC_FILES = {
    "universal:security-protocol": "04-security-protocol.md",
    "universal:frontend-backend-communication-protocol": "07-frontend-backend-communication-protocol.md",
}
TASK_ID = "frontend-prepare"


def canonical_sha256(value: dict) -> str:
    payload = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class FrontendPreimplementationTests(unittest.TestCase):
    def baseline(self) -> dict:
        semantic_ids = ["ACTOR-OPS", "OBJ-ORDER", "ACTION-REVIEW", "PROCESS-ORDER-REVIEW", "TASK-ORDER-REVIEW"]
        return {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {
                "id": "BP-ORDER", "version": "1.0.0", "sha256": "c" * 64,
                "source_ref": "outputs/bp/30_publish/bp-blueprint.yaml", "issued_by": "bp-owner",
                "issued_at": "2026-07-15T08:00:00+08:00", "artifact_state": "published",
                "approval_state": "approved",
                "effective_state": "effective",
            },
            "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"},
            "scope_ids": semantic_ids,
            "inherited_statuses": [
                {
                    "id": item_id, "coverage_status": "complete", "evidence_status": "confirmed",
                    "applicability": "required", "maturity": "blueprint", "approval_state": "approved",
                    "effective_state": "effective",
                }
                for item_id in semantic_ids
            ],
            "semantic_model": {
                "actors": [{"id": "ACTOR-OPS", "name": "运营人员"}],
                "objects": [{"id": "OBJ-ORDER", "name": "订单"}],
                "actions": [{"id": "ACTION-REVIEW", "name": "复核订单"}],
                "acceptances": [{"id": "AC-ORDER-REVIEW", "given": "订单存在", "when": "运营人员复核", "then": "展示复核结果"}],
                "processes": [{"id": "PROCESS-ORDER-REVIEW", "name": "订单复核"}],
                "tasks": [{
                    "id": "TASK-ORDER-REVIEW", "process_id": "PROCESS-ORDER-REVIEW", "kind": "user",
                    "name": "复核订单", "actor_ids": ["ACTOR-OPS"], "object_ids": ["OBJ-ORDER"],
                    "action_ids": ["ACTION-REVIEW"], "acceptance_ids": ["AC-ORDER-REVIEW"],
                    "purpose": "完成订单复核",
                }],
            },
        }

    def assessment(self, bp_feedback_dimension: str | None = None) -> dict:
        scope_ids = sorted(self.baseline()["scope_ids"])
        assessments = []
        for dimension in DIMENSIONS:
            item = {
                "id": f"AUDIT-{dimension.upper()}",
                "dimension": dimension,
                "scope_ids": scope_ids,
                "affected_ids": scope_ids,
                "current_evidence": [f"blueprint:{dimension}"],
                "disposition": "no-action",
                "priority": "low",
                "technical_conflict": "no blocking conflict",
                "scenario": f"audit {dimension}",
                "business_consequence": "no blocking consequence",
                "why_bp_needed": "BP decision is not required",
                "options": [
                    {"id": f"OPT-{dimension.upper()}-A", "label": "keep", "business_consequence": "keep"},
                    {"id": f"OPT-{dimension.upper()}-B", "label": "change", "business_consequence": "change"},
                ],
                "recommended_option_id": f"OPT-{dimension.upper()}-A",
                "recommendation": "keep the blueprint behavior",
                "recommendation_reason": "no conflict found",
                "blocking_role": "none",
                "dependency_ids": [],
                "readiness_impact": "none",
                "risk_domain": "usability",
            }
            if dimension == bp_feedback_dimension:
                item.update(
                    {
                        "disposition": "bp-feedback",
                        "priority": "blocker",
                        "technical_conflict": "BP decision is required",
                        "scenario": "concurrent order review",
                        "business_consequence": "submission behavior is ambiguous",
                        "why_bp_needed": "only BP can choose the business outcome",
                        "recommendation": "choose option A",
                        "recommendation_reason": "option A preserves consistency",
                        "blocking_role": "bp",
                        "readiness_impact": "blocks implementation readiness",
                    }
                )
            assessments.append(item)
        document = {
            "schema_version": 2,
            "document_type": "technical-assessment",
            "blueprint_sha256": "c" * 64,
            "audit_complete": True,
            "coverage_receipt": {
                "scope_ids": scope_ids,
                "dimensions": list(DIMENSIONS),
                "coverage_units": sorted(
                    f"{scope_id}::{dimension}"
                    for scope_id in scope_ids
                    for dimension in DIMENSIONS
                ),
            },
            "assessments": assessments,
        }
        self.refresh_coverage_digest(document)
        return document

    def backend_proposal(self) -> dict:
        return {
            "schema_version": 3,
            "document_type": "frontend-backend-contract",
            "blueprint_sha256": "c" * 64,
            "source_digest": "e" * 64,
            "contract_id": "CONTRACT-ORDER-REVIEW",
            "proposal_version": "1.0.0",
            "proposal_binding": {
                "contract_id": "CONTRACT-ORDER-REVIEW",
                "version": "1.0.0",
                "sha256": "f" * 64,
            },
            "candidate_openapi": {
                "path": "outputs/handoffs/frontend-to-backend/candidate-openapi.yaml",
                "sha256": "d" * 64,
                "state": "proposal",
            },
            "feature_ids": ["FEATURE-ORDER-REVIEW"],
            "authority_state": "proposal",
            "implementation_state": "planned",
            "backend_authority_ref": None,
        }

    def write(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def compile_backend_proposal(self, project: Path) -> tuple[Path, dict]:
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        baseline = self.baseline()
        baseline["semantic_model"]["tasks"][0]["backend_capability_ids"] = ["CAPABILITY-ORDER-REVIEW"]
        baseline["semantic_model"]["backend_dependencies"] = [{
            "id": "CAPABILITY-ORDER-REVIEW", "status": "proposal",
        }]
        self.write(project / "outputs/frontend/00_input/blueprint-baseline.yaml", baseline)
        planned = project / "outputs/frontend/10_planned"
        self.write(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": "c" * 64,
            "tasks": [{
                "id": "TASK-ORDER-REVIEW",
                "module_ids": ["MODULE-ORDER-REVIEW"],
                "page_id": "PAGE-ORDER-REVIEW",
                "action_ids": ["ACTION-REVIEW"],
                "acceptance_ids": ["AC-ORDER-REVIEW"],
                "backend_capability_ids": ["CAPABILITY-ORDER-REVIEW"],
            }],
            "pages": [{"id": "PAGE-ORDER-REVIEW"}],
            "scenes": [{
                "id": "SCENE-ORDER-REVIEW",
                "task_id": "TASK-ORDER-REVIEW",
                "page_id": "PAGE-ORDER-REVIEW",
                "acceptance_id": "AC-ORDER-REVIEW",
                "given": "订单存在",
                "when": "运营人员复核",
                "then": "展示复核结果",
            }],
        })
        self.write(planned / "08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": "c" * 64,
            "page_contracts": [{
                "id": "PAGE-ORDER-REVIEW",
                "action_surfaces": [{"action_id": "ACTION-REVIEW"}],
            }],
        })
        matrix = reconcile_matrix(project)
        responsibility_id = matrix["rows"][0]["id"]
        matrix["rows"][0]["disposition"] = {
            "kind": "backend-api",
            "accountable_owner": "Order API owner",
            "reason": "Authoritative order review",
            "review_trigger": "scope-or-contract-change",
            "backend_capability_ids": ["CAPABILITY-ORDER-REVIEW"],
            "local_rule_refs": [],
            "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-REVIEW"],
        }
        matrix = reconcile_matrix(project, matrix)
        (planned / "10_action-responsibility-matrix.yaml").write_bytes(truth_pretty_bytes(matrix))
        init_command = [
                sys.executable, str(SOURCE_MANAGER), "--project-root", str(project), "--confirm", "init",
                "--contract-id", "CONTRACT-ORDER-REVIEW", "--proposal-version", "1.0.0",
                "--blueprint-sha256", "c" * 64, "--feature-id", "FEATURE-ORDER-REVIEW",
                "--capability-id", "CAPABILITY-ORDER-REVIEW", "--business-task-id", "TASK-ORDER-REVIEW",
                "--page-scene-id", "SCENE-ORDER-REVIEW", "--acceptance-id", "ACCEPTANCE-ORDER-REVIEW",
                "--operation-id", "OPERATION-ORDER-REVIEW", "--summary", "Review an order",
                "--operation-summary", "Read an order", "--requested-owner", "Order API owner",
                "--method", "GET", "--path", "/orders/{orderId}",
            ]
        result = subprocess.run(
            init_command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=False, env=env,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        feature_path = project / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-REVIEW.yaml"
        feature = json.loads(feature_path.read_text(encoding="utf-8"))
        feature["responsibility_bindings"] = [{
            "id": "BINDING-ORDER-REVIEW",
            "responsibility_id": responsibility_id,
            "action_id": "ACTION-REVIEW",
            "capability_id": "CAPABILITY-ORDER-REVIEW",
            "operation_ids": ["OPERATION-ORDER-REVIEW"],
        }]
        self.write(feature_path, feature)
        commands = [
            [sys.executable, str(SOURCE_MANAGER), "--project-root", str(project), "--confirm", "reconcile"],
            [
                sys.executable, str(HANDOFF_COMPILER), "--project-root", str(project),
                "--task-id", TASK_ID, "--review-range", "base..proposal", "--confirm",
            ],
        ]
        for command in commands:
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                check=False, env=env,
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        path = project / "outputs/handoffs/frontend-to-backend/contract.yaml"
        return path, json.loads(path.read_text(encoding="utf-8"))

    def refresh_coverage_digest(self, assessment: dict) -> None:
        receipt = assessment["coverage_receipt"]
        receipt["assessment_hashes"] = sorted(
            ({"id": item["id"], "sha256": canonical_sha256(item)} for item in assessment["assessments"]),
            key=lambda item: (item["id"], item["sha256"]),
        )
        payload = {
            "blueprint_sha256": assessment["blueprint_sha256"],
            "scope_ids": receipt["scope_ids"],
            "dimensions": receipt["dimensions"],
            "coverage_units": receipt["coverage_units"],
            "assessment_ids": [item["id"] for item in assessment["assessments"]],
            "assessment_hashes": receipt["assessment_hashes"],
        }
        receipt["digest"] = canonical_sha256(payload)

    def feedback_register(
        self, assessment: dict, status: str = "resolved", delta_sha256: str | None = None
    ) -> dict:
        accepted_ref = "DELTA-ORDER-001@1.0.0#BP-APPROVAL-001"
        source = next(item for item in assessment["assessments"] if item["disposition"] == "bp-feedback")
        result = {
            "schema_version": 2,
            "document_type": "bp-feedback-register",
            "blueprint_sha256": "c" * 64,
            "assessment_sha256": canonical_sha256(assessment),
            "audit_complete": True,
            "list_complete": True,
            "response_mode": "unselected",
            "dialog_cursor": {"last_question_id": None},
            "questions": [
                {
                    "id": f"FB-{source['id']}",
                    "source_assessment_id": source["id"],
                    "order": 1,
                    "status": status,
                    "priority": source["priority"],
                    "scenario": source["scenario"],
                    "business_consequence": source["business_consequence"],
                    "options": source["options"],
                    "recommended_option_id": source["recommended_option_id"],
                    "recommendation_reason": source["recommendation_reason"],
                    "affected_ids": source["affected_ids"],
                    "dependency_ids": [],
                    "readiness_impact": source["readiness_impact"],
                    "risk_domain": source["risk_domain"],
                    "raw_response": None,
                    "decision_ref": accepted_ref if status in {"resolved", "accepted-risk", "superseded"} else None,
                }
            ],
        }
        if status in {"resolved", "accepted-risk", "superseded"}:
            result["accepted_delta_ref"] = accepted_ref
            result["accepted_delta_sha256"] = delta_sha256
        return result

    def decision_delta(self, feedback_id: str) -> dict:
        return {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-001",
                "version": "1.0.0",
                "base_blueprint_version": "1.0.0",
                "base_blueprint_sha256": "c" * 64,
                "owner": "bp-owner",
                "approved_at": "2026-07-15T09:00:00+08:00",
                "approval_state": "approved",
                "approval_ref": "BP-APPROVAL-001",
                "affected_ids": ["TASK-ORDER-REVIEW"],
                "changes": [
                    {
                        "id": "CHANGE-ORDER-001",
                        "target_id": "TASK-ORDER-REVIEW",
                        "decision": "use option A",
                        "resolves_feedback_ids": [feedback_id],
                    }
                ],
                "exceptions": [],
                "supersedes": [],
            },
        }

    def delta_receipt(self, delta: dict, feedback_id: str) -> dict:
        return {
            "schema_version": 2,
            "document_type": "blueprint-delta-acceptance-receipt",
            "delta_id": "DELTA-ORDER-001",
            "delta_version": "1.0.0",
            "delta_sha256": canonical_sha256(delta),
            "base_blueprint_sha256": "c" * 64,
            "authority": "bp-owner",
            "owner": "bp-owner",
            "approval_ref": "BP-APPROVAL-001",
            "approved_at": "2026-07-15T09:00:00+08:00",
            "affected_ids": ["TASK-ORDER-REVIEW"],
            "resolved_feedback_ids": [feedback_id],
            "supersedes": [],
        }

    def make_trellis_context(self, project: Path, semantic_ids: list[str]) -> Path:
        task_dir = project / ".trellis/tasks/07-15-frontend-prepare"
        task_dir.mkdir(parents=True, exist_ok=True)
        self.write(task_dir / "task.json", {"id": TASK_ID, "status": "in_progress"})
        entries = []
        for semantic_id in semantic_ids:
            filename = HARD_SPEC_FILES[semantic_id]
            relative = f".trellis/spec/frontend/{filename}"
            installed = project / relative
            installed.parent.mkdir(parents=True, exist_ok=True)
            installed.write_bytes((HARD_SPEC_ASSETS / filename).read_bytes())
            entries.append(
                {
                    "file": relative,
                    "reason": f"frontend-hard-spec task match: {semantic_id}",
                }
            )
        payload = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries)
        for name in ("implement.jsonl", "check.jsonl"):
            (task_dir / name).write_text(payload, encoding="utf-8")
        return task_dir

    def run_cli(self, project: Path, baseline: Path, assessment: Path, *extra: str, expect: int = 0) -> dict:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(project), "--blueprint-baseline", str(baseline), "--technical-assessment", str(assessment), *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout if result.returncode == 0 else result.stderr)

    def test_prepare_is_dry_run_deterministic_and_never_creates_anatomy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            self.write(baseline, self.baseline())
            self.write(assessment, self.assessment())
            args = (
                "--implementation-mode", "contract-first-parallel", "--backend-not-applicable",
                "--hard-spec-id", "universal:security-protocol",
            )
            preview = self.run_cli(project, baseline, assessment, *args)
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / "outputs").exists())

            written = self.run_cli(project, baseline, assessment, *args, "--confirm")
            self.assertFalse(written["dry_run"])
            planned = project / "outputs/frontend/10_planned"
            self.assertEqual(
                {
                    "00_lifecycle.yaml", "01_domain-projection.yaml", "02_process-task-interface.yaml",
                    "03_technical-assessment.yaml", "04_bp-feedback-register.yaml", "05_engineering-decisions.yaml",
                    "06_traceability-plan.yaml", "07_readiness.yaml", "08_uiux-functional-spec.yaml",
                    "09_implementation-plan.yaml",
                },
                {path.name for path in planned.iterdir() if path.is_file()},
            )
            self.assertFalse((project / "outputs/FRONTEND-ANATOMY.md").exists())
            graph = json.loads((planned / "06_traceability-plan.yaml").read_text(encoding="utf-8"))
            forbidden = {"path", "file_path", "symbol", "line", "line_start", "line_end", "commit", "blob_hash", "file_sha256", "repository_revision", "verification_snapshot"}
            self.assertFalse(forbidden.intersection({key for node in graph["nodes"] for key in node}))
            brief = (project / ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md").read_text(encoding="utf-8")
            brief_bytes = (project / ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md").read_bytes()
            self.assertFalse((project / "outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md").exists())
            self.assertIn("POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3", brief)
            self.assertIn("universal:security-protocol", brief)
            import re as _re
            self.assertRegex(brief, r"(?m)^<!-- Source-Digest: [0-9a-f]{64} -->$")
            body_match = _re.search(r"(?m)^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", brief)
            self.assertIsNotNone(body_match)
            body_start = body_match.end() + 1
            body = brief[body_start:]
            self.assertEqual(
                hashlib.sha256(body.encode("utf-8")).hexdigest(), body_match.group(1)
            )
            self.assertEqual("pending", written["lifecycle"]["gates"]["P2"]["state"])
            self.assertEqual(
                "not-authorized", written["lifecycle"]["implementation_authorization"]["state"]
            )
            plan = json.loads((planned / "09_implementation-plan.yaml").read_text(encoding="utf-8"))
            self.assertTrue(all(item["status"] == "planned" for item in plan["slices"]))

            before = {path.relative_to(project).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) for path in (project / "outputs").rglob("*") if path.is_file()}
            rerun = self.run_cli(project, baseline, assessment, *args, "--confirm")
            self.assertTrue(all(item["status"] == "unchanged" for item in rerun["changes"]))
            after = {path.relative_to(project).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) for path in (project / "outputs").rglob("*") if path.is_file()}
            self.assertEqual(before, after)

            # Idempotency: second compile must produce identical brief bytes
            brief_path = project / ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md"
            self.assertEqual(brief_bytes, brief_path.read_bytes())

            validation = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", str(project)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            self.assertEqual(0, validation.returncode, validation.stdout + validation.stderr)
            self.assertEqual(json.loads(validation.stdout)["errors"], [])

    def test_optional_provider_absence_does_not_block_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            self.write(baseline, self.baseline())
            self.write(assessment, self.assessment())
            report = self.run_cli(project, baseline, assessment)
            self.assertEqual("plan-ready", report["lifecycle"]["tracks"]["planning"]["state"])
            self.assertEqual("undecided", report["lifecycle"]["implementation_mode"])
            self.assertEqual("absent", report["lifecycle"]["tracks"]["anatomy"]["state"])

    def test_unresolved_bp_feedback_blocks_plan_ready(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            self.write(baseline, self.baseline())
            self.write(assessment, self.assessment("background"))
            report = self.run_cli(
                project, baseline, assessment,
                "--implementation-mode", "contract-first-parallel", "--backend-not-applicable",
                "--hard-spec-id", "universal:security-protocol",
            )
            self.assertEqual("needs-bp", report["lifecycle"]["tracks"]["planning"]["state"])
            self.assertEqual("blocked", report["lifecycle"]["gates"]["P1"]["state"])
            self.assertEqual("pending", report["lifecycle"]["gates"]["P2"]["state"])

    def test_parallel_proposal_prepares_frontend_but_does_not_authorize(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment, proposal = project / "bp.yaml", project / "assessment.yaml", project / "backend.yaml"
            value = self.baseline()
            value["semantic_model"]["tasks"][0]["backend_capability_ids"] = ["CAPABILITY-ORDER-REVIEW"]
            value["semantic_model"]["backend_dependencies"] = [{"id": "CAPABILITY-ORDER-REVIEW", "status": "proposal"}]
            self.write(baseline, value)
            self.write(assessment, self.assessment())
            self.write(proposal, self.backend_proposal())
            report = self.run_cli(
                project, baseline, assessment,
                "--backend-contract", str(proposal), "--implementation-mode", "contract-first-parallel",
                "--hard-spec-id", "universal:frontend-backend-communication-protocol",
                "--confirm",
            )
            self.assertEqual("plan-ready", report["lifecycle"]["tracks"]["planning"]["state"])
            self.assertEqual("pending", report["lifecycle"]["gates"]["P2"]["state"])
            readiness = json.loads((project / "outputs/frontend/10_planned/07_readiness.yaml").read_text(encoding="utf-8"))
            self.assertTrue(readiness["modules"][0]["frontend_implementation_allowed"])
            self.assertFalse(readiness["modules"][0]["integration_release_allowed"])

            rejected = self.run_cli(
                project, baseline, assessment,
                "--backend-contract", str(proposal), "--implementation-mode", "contract-first-parallel",
                "--hard-spec-id", "universal:frontend-backend-communication-protocol",
                "--authorization-ref", "USER-AUTH-003", expect=1,
            )
            self.assertIn("preflight-only", rejected["error"])

    def test_exact_backend_response_is_aggregated_without_frontend_self_approval(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline = project / "bp.yaml"
            assessment = project / "assessment.yaml"
            response_path = project / "backend-response.yaml"
            value = self.baseline()
            value["semantic_model"]["tasks"][0]["backend_capability_ids"] = [
                "CAPABILITY-ORDER-REVIEW"
            ]
            value["semantic_model"]["backend_dependencies"] = [{
                "id": "CAPABILITY-ORDER-REVIEW",
                "status": "proposal",
            }]
            proposal_path, proposal = self.compile_backend_proposal(project)
            self.write(baseline, value)
            self.write(assessment, self.assessment())
            response = {
                "schema_version": 1,
                "document_type": "backend-contract-response",
                "response_id": "RESPONSE-ORDER-REVIEW",
                "proposal_binding": proposal["proposal_binding"],
                "proposal_artifact_sha256": hashlib.sha256(
                    proposal_path.read_bytes()
                ).hexdigest(),
                "candidate_openapi_sha256": proposal["candidate_openapi"]["sha256"],
                "outcome": "confirmed",
                "accountable_owner": {
                    "role": "api-owner",
                    "id": "OWNER-BACKEND-API",
                    "evidence_ref": "REVIEW-ORDER-001",
                    "recorded_at": "2026-07-20T10:00:00+08:00",
                },
                "scope": {
                    "contract_scope": "full",
                    "feature_ids": ["FEATURE-ORDER-REVIEW"],
                    "operation_ids": ["OPERATION-ORDER-REVIEW"],
                    "architecture_decision_ids": [],
                },
                "decision_ref": "ADR-ORDER-API-001",
                "business_truth_effect": "none",
                "architecture_decisions": [],
            }
            self.write(response_path, response)

            report = self.run_cli(
                project,
                baseline,
                assessment,
                "--backend-contract",
                str(proposal_path),
                "--backend-response",
                str(response_path),
                "--implementation-mode",
                "contract-first-parallel",
                "--hard-spec-id",
                "universal:frontend-backend-communication-protocol",
            )
            self.assertEqual(
                "confirmed",
                report["lifecycle"]["tracks"]["backend_contract"]["state"],
            )
            self.assertFalse((project / "outputs/handoffs/backend-to-frontend").exists())

    def test_tampered_audit_coverage_receipt_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            self.write(baseline, self.baseline())
            tampered = self.assessment()
            tampered["coverage_receipt"]["digest"] = "0" * 64
            self.write(assessment, tampered)
            report = self.run_cli(project, baseline, assessment, expect=1)
            self.assertIn("coverage receipt validation failed", report["error"])
            self.assertFalse((project / "outputs").exists())

    def test_coverage_receipt_rejects_authorization_semantic_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            self.write(baseline, self.baseline())
            tampered = self.assessment()
            original_digest = tampered["coverage_receipt"]["digest"]
            tampered["assessments"][0]["disposition"] = "bp-feedback"
            tampered["assessments"][0]["priority"] = "blocker"
            tampered["assessments"][0]["technical_conflict"] = "forged conflict"
            self.assertEqual(original_digest, tampered["coverage_receipt"]["digest"])
            self.write(assessment, tampered)
            report = self.run_cli(project, baseline, assessment, expect=1)
            self.assertIn("assessment_hashes", report["error"])

    def test_terminal_feedback_requires_matching_authoritative_delta_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            feedback_path = project / "feedback.yaml"
            receipt_path, delta_path = project / "receipt.yaml", project / "delta.yaml"
            audit = self.assessment("backend")
            feedback_id = "FB-AUDIT-BACKEND"
            delta = self.decision_delta(feedback_id)
            receipt = self.delta_receipt(delta, feedback_id)
            self.write(baseline, self.baseline())
            self.write(assessment, audit)
            self.write(receipt_path, receipt)
            self.write(delta_path, delta)

            for status in ("resolved", "accepted-risk", "superseded"):
                with self.subTest(status=status, case="missing-delta-chain"):
                    self.write(
                        feedback_path,
                        self.feedback_register(audit, status, receipt["delta_sha256"]),
                    )
                    report = self.run_cli(
                        project, baseline, assessment,
                        "--bp-feedback-register", str(feedback_path), expect=1,
                    )
                    self.assertIn("requires both blueprint-decision-delta", report["error"])

            feedback = self.feedback_register(audit, "resolved", receipt["delta_sha256"])
            self.write(feedback_path, feedback)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path),
                "--bp-delta-acceptance-receipt", str(receipt_path), expect=1,
            )
            self.assertIn("must be supplied together", report["error"])

            forged_receipt = dict(receipt)
            forged_receipt["delta_sha256"] = "0" * 64
            self.write(receipt_path, forged_receipt)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path),
                "--bp-decision-delta", str(delta_path),
                "--bp-delta-acceptance-receipt", str(receipt_path), expect=1,
            )
            self.assertIn("canonical receipt recomputed", report["error"])

            self.write(receipt_path, receipt)
            feedback = self.feedback_register(audit, "resolved", receipt["delta_sha256"])
            feedback["questions"][0]["decision_ref"] = "DELTA-FORGED@1#FORGED"
            self.write(feedback_path, feedback)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path),
                "--bp-decision-delta", str(delta_path),
                "--bp-delta-acceptance-receipt", str(receipt_path), expect=1,
            )
            self.assertIn("decision_ref must match", report["error"])

            self.write(feedback_path, self.feedback_register(audit, "resolved", receipt["delta_sha256"]))
            accepted = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path),
                "--bp-decision-delta", str(delta_path),
                "--bp-delta-acceptance-receipt", str(receipt_path),
            )
            self.assertEqual("plan-ready", accepted["lifecycle"]["tracks"]["planning"]["state"])

    def test_external_feedback_is_bound_to_current_assessment_and_question_set(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
            feedback_path = project / "feedback.yaml"
            audit = self.assessment("backend")
            self.write(baseline, self.baseline())
            self.write(assessment, audit)

            detached = self.feedback_register(audit, "open")
            detached["assessment_sha256"] = "0" * 64
            self.write(feedback_path, detached)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path), expect=1,
            )
            self.assertIn("assessment_sha256", report["error"])

            incomplete = self.feedback_register(audit, "open")
            incomplete["questions"] = []
            self.write(feedback_path, incomplete)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path), expect=1,
            )
            self.assertIn("exactly cover", report["error"])

            mutated = self.feedback_register(audit, "open")
            mutated["questions"][0]["business_consequence"] = "different consequence"
            self.write(feedback_path, mutated)
            report = self.run_cli(
                project, baseline, assessment,
                "--bp-feedback-register", str(feedback_path), expect=1,
            )
            self.assertIn("business_consequence differs", report["error"])

    def test_hard_spec_context_binds_task_catalog_filename_and_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            semantic_ids = ["universal:security-protocol"]
            task_dir = self.make_trellis_context(project, semantic_ids)
            receipt = verify_trellis_hard_spec_context(
                project, task_dir, semantic_ids, expected_task_id=TASK_ID
            )
            self.assertEqual(TASK_ID, receipt["task_id"])
            self.assertEqual(
                ".trellis/spec/frontend/04-security-protocol.md",
                receipt["modes"]["implement"][0]["path"],
            )

            with self.assertRaisesRegex(PreparationError, "task.json.id"):
                verify_trellis_hard_spec_context(
                    project, task_dir, semantic_ids, expected_task_id="other-task"
                )

            (task_dir / "check.jsonl").write_text("", encoding="utf-8")
            with self.assertRaisesRegex(PreparationError, "check.jsonl is missing"):
                verify_trellis_hard_spec_context(
                    project, task_dir, semantic_ids, expected_task_id=TASK_ID
                )

            task_dir = self.make_trellis_context(project, ["universal:security-protocol"])
            installed = project / ".trellis/spec/frontend/04-security-protocol.md"
            installed.write_text("# forged security protocol\n", encoding="utf-8")
            with self.assertRaisesRegex(PreparationError, "missing canonical structure"):
                verify_trellis_hard_spec_context(
                    project, task_dir, semantic_ids, expected_task_id=TASK_ID
                )

            # Project-enriched spec (canonical content + project-specific rules)
            # must PASS with project_enriched=True (defect B fix).
            task_dir = self.make_trellis_context(project, ["universal:security-protocol"])
            canonical_bytes = (HARD_SPEC_ASSETS / "04-security-protocol.md").read_bytes()
            enriched = canonical_bytes.decode("utf-8") + "\n### 项目强制规则\n\n项目专属安全要求...\n"
            installed.write_text(enriched, encoding="utf-8")
            receipt = verify_trellis_hard_spec_context(
                project, task_dir, semantic_ids, expected_task_id=TASK_ID
            )
            self.assertTrue(receipt["modes"]["implement"][0]["project_enriched"])
            self.assertEqual(
                receipt["modes"]["implement"][0]["canonical_sha256"],
                hashlib.sha256(canonical_bytes).hexdigest(),
            )

            task_dir = self.make_trellis_context(project, ["universal:security-protocol"])
            wrong = project / ".trellis/spec/frontend/not-security.md"
            wrong.write_bytes((HARD_SPEC_ASSETS / "04-security-protocol.md").read_bytes())
            entry = json.dumps(
                {
                    "file": ".trellis/spec/frontend/not-security.md",
                    "reason": "claimed universal:security-protocol",
                }
            ) + "\n"
            for mode in ("implement", "check"):
                (task_dir / f"{mode}.jsonl").write_text(entry, encoding="utf-8")
            with self.assertRaisesRegex(PreparationError, "missing universal:security-protocol"):
                verify_trellis_hard_spec_context(
                    project, task_dir, semantic_ids, expected_task_id=TASK_ID
                )

    def test_fixed_prepare_targets_reject_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project, outside = root / "consumer", root / "outside"
            project.mkdir()
            outside.mkdir()
            try:
                os.symlink(outside, project / "outputs", target_is_directory=True)
            except OSError as exc:
                if os.name != "nt":
                    self.skipTest(f"directory symlink unavailable: {exc}")
                junction = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(project / "outputs"), str(outside)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                )
                if junction.returncode != 0:
                    self.skipTest(f"directory junction unavailable: {junction.stdout}{junction.stderr}")
            link = project / "outputs"
            try:
                baseline, assessment = project / "bp.yaml", project / "assessment.yaml"
                self.write(baseline, self.baseline())
                self.write(assessment, self.assessment())
                report = self.run_cli(project, baseline, assessment, "--confirm", expect=1)
                self.assertIn("outputs/frontend/00_input/blueprint-baseline.yaml", report["error"])
                self.assertEqual([], list(outside.rglob("*")))
            finally:
                if link.is_symlink():
                    link.unlink()
                elif link.exists():
                    os.rmdir(link)


if __name__ == "__main__":
    unittest.main()
