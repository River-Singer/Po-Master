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
BP_ROOT = PACKAGE_ROOT / "components/what-bp-should-do/original"
FRONTEND_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
BP_COMPILE = BP_ROOT / "scripts/compile_bp_blueprint.py"
BP_DELTA = BP_ROOT / "scripts/validate_bp_decision_delta.py"
BP_APPROVAL = BP_ROOT / "scripts/emit_bp_approval_receipt.py"
FRONTEND_FLOW = FRONTEND_ROOT / "scripts/manage_blueprint_feedback.py"
FRONTEND_COMPILE = FRONTEND_ROOT / "scripts/compile_frontend_product_engineering.py"
TECHNICAL_AUDIT = FRONTEND_ROOT / "scripts/compile_frontend_technical_audit.py"
UIUX_COMPILE = FRONTEND_ROOT / "scripts/compile_uiux_functional_spec.py"
AUDIT_DIMENSIONS = (
    "background", "actor", "object", "process", "rule-state", "page-ui",
    "engineering", "backend", "acceptance-nfr",
)


def _load_bp_fixture_module():
    path = BP_ROOT / "tests/test_bp_machine_contract.py"
    spec = importlib.util.spec_from_file_location("vendored_bp_contract_fixture", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BP_FIXTURE = _load_bp_fixture_module()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


class BpToFrontendBoundaryV1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, script: Path, *args: str) -> dict:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, result.returncode, f"{script.name}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        return json.loads(result.stdout)

    def test_business_only_blueprint_delta_and_frontend_owned_representation_loop(self) -> None:
        bundle = BP_FIXTURE.working_bundle()
        self.assertNotIn("pages", bundle["business-semantic-model"]["semantic_model"])
        BP_FIXTURE.write_working_sources(self.root, bundle)

        self.run_cli(BP_COMPILE, "--project-root", str(self.root), "--confirm")
        blueprint_path = self.root / "outputs/bp/30_publish/bp-blueprint.yaml"
        blueprint = json.loads(blueprint_path.read_text(encoding="utf-8"))
        self.assertNotIn("pages", blueprint["semantic_model"])
        # Fixture upgrade (BP-01): the fixture authors a published baseline directly, so it is
        # approved after the fact; intake reads bp-approval-receipt.yaml next to the blueprint.
        self.run_cli(
            BP_APPROVAL, "--project-root", str(self.root),
            "--approval-id", "APR-ORDER-BOUNDARY", "--approver-authority", "BP-OWNER-ORDER",
            "--approver-ref", "APPROVAL-ORDER-1", "--scope-id", "MODULE-ORDER",
            "--evidence", "EVIDENCE-ORDER-1",
            "--approved-at", "2026-07-15T08:30:00+08:00", "--effective-from", "2026-07-15T08:30:00+08:00",
            "--retroactive", "--reason", "fixture: published baseline approved after the fact", "--confirm",
        )

        baseline_rel = "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.run_cli(
            FRONTEND_FLOW,
            "intake",
            "--project-root", str(self.root),
            "--blueprint", str(blueprint_path),
            "--source-ref", "outputs/bp/30_publish/bp-blueprint.yaml",
            "--output", baseline_rel,
            "--confirm",
        )
        baseline_path = self.root / baseline_rel
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        self.assertEqual(blueprint["blueprint"]["sha256"], baseline["blueprint"]["sha256"])
        self.assertNotEqual(baseline["blueprint"]["sha256"], baseline["blueprint"]["source_file_sha256"])

        self.run_cli(
            FRONTEND_COMPILE,
            "--project-root", str(self.root),
            "--blueprint-baseline", str(baseline_path),
            "--confirm",
        )
        process_path = self.root / "outputs/frontend/10_working/02_process-task-interface-model.yaml"
        process = json.loads(process_path.read_text(encoding="utf-8"))
        self.assertTrue(process["pages"])
        self.assertTrue(all(page["authority"] == "frontend-planned-candidate" for page in process["pages"]))
        self.assertFalse(any(page.get("legacy_compatibility_mode") for page in process["pages"]))

        assessment_path = self.root / "outputs/frontend/10_working/03_technical-assessment.yaml"
        findings = []
        for index, dimension in enumerate(AUDIT_DIMENSIONS, start=1):
            needs_bp = dimension == "rule-state"
            findings.append({
                "id": f"AUDIT-CROSS-{index:02d}",
                "dimension": dimension,
                "scope_ids": ["MODULE-ORDER"],
                "current_evidence": [f"bp-blueprint:{dimension}"],
                "technical_conflict": "审批授权变化需要 BP 裁决" if needs_bp else "未发现业务技术冲突",
                "business_consequence": "错误授权会改变业务结果" if needs_bp else "保持当前业务语义",
                "why_bp_needed": "授权口径属于业务事实" if needs_bp else "无需 BP 裁决",
                "options": [
                    {"id": f"OPTION-CROSS-{index:02d}-A", "label": "维持", "business_consequence": "保持当前口径"},
                    {"id": f"OPTION-CROSS-{index:02d}-B", "label": "调整", "business_consequence": "按正式决定更新"},
                ],
                "recommended_option_id": f"OPTION-CROSS-{index:02d}-B" if needs_bp else f"OPTION-CROSS-{index:02d}-A",
                "recommendation": "请 BP 明确授权口径" if needs_bp else "维持已确认语义",
                "blocking_role": "bp" if needs_bp else "none",
                "priority": "blocker" if needs_bp else "low",
                "dependency_ids": [],
                "disposition": "bp-feedback" if needs_bp else "no-action",
                "risk_domain": "authorization" if needs_bp else "usability",
            })
        findings_path = self.root / "inputs/frontend-technical-findings.json"
        write_json(findings_path, {
            "schema_version": 1,
            "document_type": "frontend-technical-audit-findings",
            "blueprint_sha256": baseline["blueprint"]["sha256"],
            "findings": findings,
        })
        self.run_cli(
            TECHNICAL_AUDIT,
            "--project-root", str(self.root),
            "--baseline", str(baseline_path),
            "--findings", str(findings_path),
            "--output", "outputs/frontend/10_working/03_technical-assessment.yaml",
            "--confirm",
        )
        feedback_rel = "outputs/frontend/10_working/04_bp-feedback-register.yaml"
        self.run_cli(
            FRONTEND_FLOW,
            "compile-feedback",
            "--project-root", str(self.root),
            "--baseline", str(baseline_path),
            "--assessment", str(assessment_path),
            "--register-output", feedback_rel,
            "--list-output", "outputs/handoffs/frontend-to-bp/feedback-list.md",
            "--template-output", "outputs/handoffs/frontend-to-bp/bp-response-template.md",
            "--confirm",
        )
        feedback_register = json.loads((self.root / feedback_rel).read_text(encoding="utf-8"))
        self.assertEqual(1, len(feedback_register["questions"]))
        feedback_id = feedback_register["questions"][0]["id"]
        uiux_path = self.root / "outputs/frontend/10_working/08_uiux-functional-spec.yaml"
        self.run_cli(
            UIUX_COMPILE,
            "--project-root", str(self.root),
            "--baseline", str(baseline_path),
            "--process-model", str(process_path),
            "--assessment", str(assessment_path),
            "--output", "outputs/frontend/10_working/08_uiux-functional-spec.yaml",
            "--confirm",
        )
        uiux = json.loads(uiux_path.read_text(encoding="utf-8"))
        self.assertTrue(all(page["authority"] == "frontend-planned-candidate" for page in uiux["page_contracts"]))
        self.assertTrue(all(page["layout_regions"]["status"] == "proposed" for page in uiux["page_contracts"]))

        delta = {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-2",
                "version": "1.0.0",
                "base_blueprint_version": blueprint["blueprint"]["version"],
                "base_blueprint_sha256": blueprint["blueprint"]["sha256"],
                "owner": "BP-OWNER-ORDER",
                "approved_at": "2026-07-15T16:00:00+08:00",
                "approval_state": "approved",
                "approval_ref": "APPROVAL-ORDER-DELTA-2",
                "affected_ids": ["RULE-ORDER-AUTHORITY"],
                "changes": [{
                    "id": "CHANGE-ORDER-AUTHORITY-2",
                    "target_id": "RULE-ORDER-AUTHORITY",
                    "decision": "按组织授权清单判断订单审批权",
                    "semantic_patch": {"name": "按组织授权清单授予订单审批权"},
                    "resolves_feedback_ids": [feedback_id],
                }],
                "exceptions": [],
                "supersedes": [],
            },
        }
        delta_input = self.root / "inputs/approved-delta.json"
        write_json(delta_input, delta)
        bp_delta_rel = "outputs/bp/30_publish/decision-deltas/DELTA-ORDER-2.yaml"
        self.run_cli(
            BP_DELTA,
            "--project-root", str(self.root),
            "--baseline", str(blueprint_path),
            "--delta", str(delta_input),
            "--output", bp_delta_rel,
            "--confirm",
        )
        frontend_delta_rel = "outputs/frontend/00_input/decision-deltas/DELTA-ORDER-2.yaml"
        self.run_cli(
            FRONTEND_FLOW,
            "accept-delta",
            "--project-root", str(self.root),
            "--baseline", str(baseline_path),
            "--delta", str(self.root / bp_delta_rel),
            "--output", frontend_delta_rel,
            "--confirm",
        )
        receipt_path = self.root / "outputs/frontend/00_input/decision-deltas/DELTA-ORDER-2.accepted-receipt.yaml"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(blueprint["blueprint"]["sha256"], receipt["base_blueprint_sha256"])
        self.assertEqual("bp-owner", receipt["authority"])

        self.run_cli(
            FRONTEND_COMPILE,
            "--project-root", str(self.root),
            "--blueprint-baseline", str(baseline_path),
            "--decision-delta", str(self.root / frontend_delta_rel),
            "--delta-acceptance-receipt", str(receipt_path),
            "--confirm",
        )
        projection = json.loads(
            (self.root / "outputs/frontend/10_working/01_frontend-domain-projection.yaml").read_text(encoding="utf-8")
        )
        rule = next(item for item in projection["projections"] if item["source_id"] == "RULE-ORDER-AUTHORITY")
        self.assertEqual("按组织授权清单授予订单审批权", rule["name"])


if __name__ == "__main__":
    unittest.main()
