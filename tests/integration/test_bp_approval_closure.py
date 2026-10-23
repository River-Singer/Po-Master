"""BP-01 approval-receipt closure (P1-4): no published BP enters downstream without a current receipt."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
BP_ROOT = PACKAGE_ROOT / "components/what-bp-should-do/original"
BP_SCRIPTS = BP_ROOT / "scripts"
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BP_COMPILE = BP_SCRIPTS / "compile_bp_blueprint.py"
BP_APPROVAL = BP_SCRIPTS / "emit_bp_approval_receipt.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(BP_SCRIPTS))
sys.path.insert(0, str(FRONTEND_SCRIPTS))
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from bp_contract import (  # noqa: E402
    APPROVAL_RECEIPT_OUTPUT,
    BLUEPRINT_OUTPUT,
    ContractError,
    blueprint_semantic_sha256,
    build_approval_receipt,
    build_publish_outputs,
    plan_bp_maintenance,
    verify_approval_receipt,
)
from pomaster_transaction import MaintenanceError  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BP_FIXTURE = _load("bp_approval_closure_fixture", BP_ROOT / "tests/test_bp_machine_contract.py")
FLOW = _load("bp_approval_closure_frontend_flow", FRONTEND_SCRIPTS / "manage_blueprint_feedback.py")
APPROVAL_ARGS = (
    "--approver-authority", "BP-OWNER-ORDER", "--approver-ref", "APPROVAL-ORDER-1",
    "--scope-id", "MODULE-ORDER", "--evidence", "EVIDENCE-ORDER-1",
    "--approved-at", "2026-07-15T08:30:00+08:00", "--effective-from", "2026-07-15T08:30:00+08:00",
)
MAINTENANCE_KWARGS = {
    "task_id": "TASK-BP-APPROVAL",
    "review_range": "review-approval",
    "reviewed_at": "2026-07-15T15:00:00+08:00",
    "actor": "BP-OWNER-ORDER",
    "decision": "already_current",
    "reviewed_paths": ["outputs/bp/10_working/03_business-semantic-model.yaml"],
    "affected_ids": ["ACTOR-OPS"],
    "changed_outputs": [],
    "validations": ["bp-machine-contract-valid"],
    "evidence": ["EVIDENCE-ORDER-1"],
    "reason": "approval closure test",
    "blockers": [],
}


def compiled_bundle() -> dict:
    bundle = BP_FIXTURE.working_bundle()
    bundle["background-card"]["blueprint"].update(
        artifact_state="compiled", approval_state="pending_review", effective_state="not_effective",
    )
    return bundle


class BpApprovalClosureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def cli(self, script: Path, *args: str, expect: int = 0) -> dict:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root, text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def publish(self, bundle: dict | None = None) -> Path:
        BP_FIXTURE.write_working_sources(self.root, bundle or BP_FIXTURE.working_bundle())
        self.cli(BP_COMPILE, "--project-root", str(self.root), "--confirm")
        return self.root / BLUEPRINT_OUTPUT

    def approve(self, *extra: str, approval_id: str = "APR-ORDER-1") -> dict:
        return self.cli(
            BP_APPROVAL, "--project-root", str(self.root), "--approval-id", approval_id, *APPROVAL_ARGS, *extra,
            "--confirm",
        )

    def test_frontend_ingestion_rejects_published_blueprint_without_receipt(self) -> None:
        blueprint_path = self.publish()
        with self.assertRaises(FLOW.ContractError) as caught:
            FLOW.build_blueprint_baseline(blueprint_path, "outputs/bp/30_publish/bp-blueprint.yaml")
        self.assertIn("BP-01", str(caught.exception))

        self.approve("--retroactive", "--reason", "published before receipts existed")
        baseline = FLOW.build_blueprint_baseline(blueprint_path, "outputs/bp/30_publish/bp-blueprint.yaml")
        document = json.loads(blueprint_path.read_text(encoding="utf-8"))
        binding = baseline["blueprint"]["approval_receipt"]
        self.assertEqual("APR-ORDER-1", binding["approval_id"])
        self.assertEqual(blueprint_semantic_sha256(document), binding["blueprint_semantic_sha256"])

    def test_frontend_rejects_receipt_for_different_semantics(self) -> None:
        blueprint_path = self.publish()
        self.approve("--retroactive", "--reason", "baseline approved after the fact")
        changed = BP_FIXTURE.working_bundle()
        changed["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-changed"
        self.publish(changed)
        with self.assertRaises(FLOW.ContractError) as caught:
            FLOW.build_blueprint_baseline(blueprint_path, "outputs/bp/30_publish/bp-blueprint.yaml")
        self.assertIn("semantic fingerprint", str(caught.exception))

    def test_receipt_on_compiled_binds_same_semantic_after_promotion(self) -> None:
        BP_FIXTURE.write_working_sources(self.root, compiled_bundle())
        _files, compiled = build_publish_outputs(self.root)
        self.assertEqual("compiled", compiled["blueprint"]["artifact_state"])
        receipt = build_approval_receipt(
            compiled, approval_id="APR-ORDER-1", approver_authority="BP-OWNER-ORDER",
            approver_ref="APPROVAL-ORDER-1", scope_ids=["MODULE-ORDER"], evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T08:30:00+08:00", effective_from="2026-07-15T08:30:00+08:00",
        )
        self.assertEqual(2, receipt["schema_version"])
        self.assertNotIn("retroactive", receipt)

        promoted_bundle = BP_FIXTURE.working_bundle()
        BP_FIXTURE.write_working_sources(self.root, promoted_bundle)
        _files, published = build_publish_outputs(self.root)
        self.assertNotEqual(compiled["blueprint"]["sha256"], published["blueprint"]["sha256"])
        self.assertEqual(blueprint_semantic_sha256(compiled), blueprint_semantic_sha256(published))
        verify_approval_receipt(published, receipt, at="2026-07-16T00:00:00+08:00")
        with self.assertRaises(ContractError) as caught:
            verify_approval_receipt(published, receipt, at="2026-07-14T00:00:00+08:00")
        self.assertIn("not yet effective", str(caught.exception))

    def test_bp_maintain_requires_current_receipt(self) -> None:
        self.publish()
        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        error = caught.exception
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error.code)
        self.assertEqual("BP_APPROVAL_RECEIPT_REQUIRED", error.reason_code)
        self.assertIn("emit_bp_approval_receipt.py", error.recovery_commands[0])
        self.assertIn("--retroactive", error.recovery_commands[0])
        self.assertIn("--from-working-sources", error.recovery_commands[0])

        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        plan = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        self.assertIn(APPROVAL_RECEIPT_OUTPUT, plan["read_set_sha256"])

        changed = BP_FIXTURE.working_bundle()
        changed["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-changed"
        BP_FIXTURE.write_working_sources(self.root, changed)
        with self.assertRaises(MaintenanceError) as stale:
            plan_bp_maintenance(self.root, **{**MAINTENANCE_KWARGS, "decision": "changed",
                                               "changed_outputs": [BLUEPRINT_OUTPUT]})
        self.assertEqual("BP_APPROVAL_RECEIPT_REQUIRED", stale.exception.reason_code)

    def test_deleted_singleton_receipt_with_events_requires_takeover(self) -> None:
        """P2-1: deleting the singleton compatibility receipt orphans the BP event chain."""
        from bp_contract import EVENT_ROOT, RECEIPT_OUTPUT, publish_plan  # noqa: F401
        from pomaster_transaction import detect_orphan_events

        self.publish()
        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        emit = BP_SCRIPTS / "emit_bp_maintenance_receipt.py"
        args = (
            "--project-root", str(self.root), "--task-id", "TASK-BP-APPROVAL", "--review-range", "review-approval",
            "--reviewed-at", "2026-07-15T15:00:00+08:00", "--actor", "BP-OWNER-ORDER",
            "--decision", "already_current", "--reviewed-path", "outputs/bp/10_working/03_business-semantic-model.yaml",
            "--affected-id", "ACTOR-OPS", "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1", "--reason", "approval closure test",
        )
        self.cli(emit, *args, "--confirm")
        events = detect_orphan_events(self.root, EVENT_ROOT)
        self.assertEqual(1, len(events))
        (self.root / RECEIPT_OUTPUT).unlink()

        # The exact same intent re-derives the very same immutable event, so it
        # only restores the compatibility view; any other intent is orphaned.
        replay = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        self.assertEqual(events, [replay["event"]["event_id"]])
        followup = {**MAINTENANCE_KWARGS, "task_id": "TASK-BP-FOLLOWUP", "review_range": "review-followup"}
        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **followup)
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", caught.exception.code)
        self.assertEqual("ORPHAN_EVENTS", caught.exception.reason_code)
        self.assertEqual(events, caught.exception.details["orphaned_event_ids"])
        self.assertIn("--takeover", caught.exception.recovery_commands[-1])

        plan = plan_bp_maintenance(
            self.root, **{**followup, "reason": "restore lost compatibility receipt"},
            allow_takeover=True,
        )
        self.assertEqual("takeover", plan["event"]["event_type"])
        self.assertIsNone(plan["event"]["previous_event_id"])
        self.assertEqual(events, plan["event"]["orphaned_event_ids"])

    def test_receipt_scope_must_cover_blueprint_scope(self) -> None:
        self.publish()
        _files, document = build_publish_outputs(self.root)
        receipt = build_approval_receipt(
            document, approval_id="APR-ORDER-1", approver_authority="BP-OWNER-ORDER",
            approver_ref="APPROVAL-ORDER-1", scope_ids=["MODULE-OTHER"], evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T08:30:00+08:00", effective_from="2026-07-15T08:30:00+08:00",
            retroactive=True, retroactive_reason="scope test",
        )
        with self.assertRaises(ContractError) as caught:
            verify_approval_receipt(document, receipt, at="2026-07-16T00:00:00+08:00")
        self.assertIn("MODULE-ORDER", str(caught.exception))

    def test_schema1_receipt_is_undecidable_with_reissue_command(self) -> None:
        self.publish()
        _files, document = build_publish_outputs(self.root)
        receipt = build_approval_receipt(
            document, approval_id="APR-ORDER-1", approver_authority="BP-OWNER-ORDER",
            approver_ref="APPROVAL-ORDER-1", scope_ids=["MODULE-ORDER"], evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T08:30:00+08:00", effective_from="2026-07-15T08:30:00+08:00",
            retroactive=True, retroactive_reason="legacy",
        )
        legacy = deepcopy(receipt)
        legacy["schema_version"] = 1
        for key in ("blueprint_semantic_sha256", "semantic_profile", "retroactive", "retroactive_reason"):
            legacy.pop(key, None)
        (self.root / APPROVAL_RECEIPT_OUTPUT).write_text(json.dumps(legacy, indent=2) + "\n", encoding="utf-8")
        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        self.assertEqual("BP_APPROVAL_RECEIPT_REQUIRED", caught.exception.reason_code)
        self.assertTrue(any("schema_version=1" in item for item in caught.exception.details["errors"]))
        self.assertTrue(caught.exception.recovery_commands)

    def test_retroactive_requires_reason_and_a_published_blueprint(self) -> None:
        self.publish()
        _files, published = build_publish_outputs(self.root)
        common = dict(
            approval_id="APR-ORDER-1", approver_authority="BP-OWNER-ORDER", approver_ref="APPROVAL-ORDER-1",
            scope_ids=["MODULE-ORDER"], evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T08:30:00+08:00", effective_from="2026-07-15T08:30:00+08:00",
        )
        with self.assertRaises(ContractError):
            build_approval_receipt(published, **common)
        with self.assertRaises(ContractError):
            build_approval_receipt(published, retroactive=True, retroactive_reason=" ", **common)
        BP_FIXTURE.write_working_sources(self.root, compiled_bundle())
        _files, compiled = build_publish_outputs(self.root)
        with self.assertRaises(ContractError):
            build_approval_receipt(compiled, retroactive=True, retroactive_reason="not published", **common)
        result = self.cli(
            BP_APPROVAL, "--project-root", str(self.root), "--approval-id", "APR-ORDER-2", *APPROVAL_ARGS,
            "--from-working-sources",
        )
        self.assertTrue(result["dry_run"])
        self.assertFalse((self.root / APPROVAL_RECEIPT_OUTPUT).exists())


if __name__ == "__main__":
    unittest.main()
