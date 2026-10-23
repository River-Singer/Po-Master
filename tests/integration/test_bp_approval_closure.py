"""BP-01 approval-receipt closure (P1-4): no published BP enters downstream without a current receipt."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock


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

import bp_contract  # noqa: E402
from bp_contract import (  # noqa: E402
    APPROVAL_RECEIPT_OUTPUT,
    BLUEPRINT_OUTPUT,
    MANUAL_OUTPUT,
    WORKING_FILES,
    ContractError,
    atomic_write_set,
    blueprint_semantic_sha256,
    build_approval_receipt,
    build_publish_outputs,
    canonical_bytes,
    plan_bp_maintenance,
    render_manual,
    verify_approval_receipt,
)
from legal_advance import validate_advance  # noqa: E402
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


def commit(plan: dict) -> None:
    atomic_write_set(plan["files"], protect_generated=False, expected_sha256=plan["expected_sha256"])


LEGACY_VERSIONS = {"authority": 1, "facts": 1, "artifact": 1}
PROMOTE_AT = "2026-07-21T09:00:00+08:00"


class _BpProjectFixture(unittest.TestCase):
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


class BpApprovalClosureTests(_BpProjectFixture):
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


class BpPromotionTests(_BpProjectFixture):
    """P2-11 (PM-BP-02): promotion and the bp-blueprint v2 facts fingerprint."""

    def promote(self, receipt: str, *extra: str, expect: int = 0) -> dict:
        return self.cli(
            BP_COMPILE, "--project-root", str(self.root), "--promote", "--approval-receipt", receipt,
            "--at", PROMOTE_AT, *extra, expect=expect,
        )

    def card(self) -> dict:
        return json.loads((self.root / WORKING_FILES["background-card"]).read_text(encoding="utf-8"))

    def test_promote_requires_matching_receipt(self) -> None:
        BP_FIXTURE.write_working_sources(self.root, compiled_bundle())
        _files, compiled = build_publish_outputs(self.root)
        card_before = (self.root / WORKING_FILES["background-card"]).read_bytes()

        missing = self.promote(APPROVAL_RECEIPT_OUTPUT, "--confirm", expect=1)
        self.assertFalse(missing["ok"])
        self.assertTrue(any("emit_bp_approval_receipt.py" in item for item in missing["recovery_commands"]))

        other = compiled_bundle()
        other["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-other"
        BP_FIXTURE.write_working_sources(self.root, other)
        _files, other_document = build_publish_outputs(self.root)
        BP_FIXTURE.write_working_sources(self.root, compiled_bundle())
        foreign = build_approval_receipt(
            other_document, approval_id="APR-ORDER-9", approver_authority="BP-OWNER-ORDER",
            approver_ref="APPROVAL-ORDER-9", scope_ids=["MODULE-ORDER"], evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T08:30:00+08:00", effective_from="2026-07-15T08:30:00+08:00",
        )
        side = self.root / "outputs/bp/30_publish/side-receipt.yaml"
        side.parent.mkdir(parents=True, exist_ok=True)
        side.write_bytes(canonical_bytes(foreign))
        refused = self.promote("outputs/bp/30_publish/side-receipt.yaml", "--confirm", expect=1)
        self.assertTrue(any("semantic fingerprint" in item for item in refused["errors"]))
        self.assertEqual(card_before, (self.root / WORKING_FILES["background-card"]).read_bytes())
        self.assertFalse((self.root / BLUEPRINT_OUTPUT).exists())

        self.approve("--from-working-sources")
        early = self.cli(
            BP_COMPILE, "--project-root", str(self.root), "--promote", "--approval-receipt",
            APPROVAL_RECEIPT_OUTPUT, "--at", "2026-07-14T00:00:00+08:00", "--confirm", expect=1,
        )
        self.assertTrue(any("not yet effective" in item for item in early["errors"]))

        receipt_bytes = (self.root / APPROVAL_RECEIPT_OUTPUT).read_bytes()
        side.write_bytes(receipt_bytes)
        (self.root / APPROVAL_RECEIPT_OUTPUT).unlink()
        dry = self.promote("outputs/bp/30_publish/side-receipt.yaml")
        self.assertTrue(dry["ok"] and dry["dry_run"] and dry["promoted"])
        self.assertEqual(card_before, (self.root / WORKING_FILES["background-card"]).read_bytes())
        self.assertFalse((self.root / BLUEPRINT_OUTPUT).exists())

        done = self.promote("outputs/bp/30_publish/side-receipt.yaml", "--confirm")
        self.assertEqual(
            {WORKING_FILES["background-card"], BLUEPRINT_OUTPUT, MANUAL_OUTPUT, APPROVAL_RECEIPT_OUTPUT},
            set(done["written"]),
        )
        card = self.card()["blueprint"]
        self.assertEqual(
            ("published", "approved", "effective"),
            (card["artifact_state"], card["approval_state"], card["effective_state"]),
        )
        published_bytes = (self.root / BLUEPRINT_OUTPUT).read_bytes()
        published = json.loads(published_bytes)
        self.assertEqual("published", published["blueprint"]["artifact_state"])
        self.assertEqual(canonical_bytes(published), published_bytes)
        self.assertEqual(render_manual(published), (self.root / MANUAL_OUTPUT).read_bytes())
        self.assertEqual(receipt_bytes, (self.root / APPROVAL_RECEIPT_OUTPUT).read_bytes())
        self.assertEqual(blueprint_semantic_sha256(compiled), blueprint_semantic_sha256(published))
        self.assertEqual(blueprint_semantic_sha256(published), done["blueprint_semantic_sha256"])
        verify_approval_receipt(published, json.loads(receipt_bytes), at=PROMOTE_AT)

        again = self.promote(APPROVAL_RECEIPT_OUTPUT, "--confirm")
        self.assertEqual([], again["written"])
        plan = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        self.assertEqual("legacy-baseline-observed", plan["event"]["event_type"])

    def test_bp_facts_v2_unchanged_across_promotion_is_provenance_advance(self) -> None:
        self.publish()
        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        first = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        commit(first)
        self.assertEqual(2, first["event"]["fingerprint_versions"]["facts"])
        original = json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))
        self.assertEqual(blueprint_semantic_sha256(original), first["event"]["after"]["facts_sha256"])

        # Re-approval cycle: back to a compiled candidate re-issued on a new date,
        # a fresh (non-retroactive) receipt, then promotion.  Business meaning is
        # untouched, so only provenance moved.
        reissued = compiled_bundle()
        reissued["background-card"]["blueprint"]["issued_at"] = "2026-07-20T09:00:00+08:00"
        BP_FIXTURE.write_working_sources(self.root, reissued)
        self.approve("--from-working-sources", "--supersedes", "APR-ORDER-1", approval_id="APR-ORDER-2")
        self.promote(APPROVAL_RECEIPT_OUTPUT, "--confirm")
        promoted = json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))
        self.assertNotEqual(original["blueprint"]["sha256"], promoted["blueprint"]["sha256"])

        followup = {**MAINTENANCE_KWARGS, "task_id": "TASK-BP-PROMOTED", "review_range": "review-promoted",
                    "reviewed_at": "2026-07-22T09:00:00+08:00"}
        plan = plan_bp_maintenance(self.root, **followup)
        event = plan["event"]
        self.assertEqual("provenance-advance", event["event_type"])
        self.assertEqual({"kind": "provenance-rewrite", "checked_against": "previous-event-after"}, event["boundary"])
        self.assertEqual(first["event"]["event_id"], event["previous_event_id"])
        self.assertEqual(first["event"]["after"]["facts_sha256"], event["before"]["facts_sha256"])
        self.assertEqual(event["before"]["facts_sha256"], event["after"]["facts_sha256"])
        self.assertNotEqual(
            first["event"]["after"]["blueprint_artifact_sha256"], event["before"]["blueprint_artifact_sha256"]
        )
        self.assertNotIn("transition", event)

    def test_legacy_v1_bp_chain_transitions_to_v2_only_when_v1_matches(self) -> None:
        self.publish()
        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        with mock.patch.object(bp_contract, "BP_FINGERPRINT_VERSIONS", LEGACY_VERSIONS):
            legacy = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        commit(legacy)
        document = json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))
        self.assertEqual(document["blueprint"]["sha256"], legacy["event"]["after"]["facts_sha256"])

        # A provenance-only rewrite of the published pair: v2 would call it equal,
        # but the legacy v1 anchor no longer matches, so it is never laundered.
        tampered = deepcopy(document)
        tampered["blueprint"]["issued_at"] = "2026-07-19T09:00:00+08:00"
        tampered["blueprint"]["sha256"] = bp_contract.blueprint_fingerprint(tampered)
        pristine = {path: (self.root / path).read_bytes() for path in (BLUEPRINT_OUTPUT, MANUAL_OUTPUT)}
        (self.root / BLUEPRINT_OUTPUT).write_bytes(canonical_bytes(tampered))
        (self.root / MANUAL_OUTPUT).write_bytes(render_manual(tampered))
        followup = {**MAINTENANCE_KWARGS, "task_id": "TASK-BP-V2", "review_range": "review-v2"}
        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **followup)
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", caught.exception.code)
        self.assertEqual("facts_sha256", caught.exception.hash_type)
        for path, payload in pristine.items():
            (self.root / path).write_bytes(payload)

        plan = plan_bp_maintenance(self.root, **followup)
        event = plan["event"]
        self.assertEqual("provenance-advance", event["event_type"])
        self.assertEqual({
            "layer": "facts", "from": 1, "to": 2,
            "v1_anchor": document["blueprint"]["sha256"], "v1_matched": True,
        }, event["transition"])
        self.assertEqual(blueprint_semantic_sha256(document), event["after"]["facts_sha256"])
        self.assertEqual(2, event["fingerprint_versions"]["facts"])
        commit(plan)

        with mock.patch.object(bp_contract, "BP_FINGERPRINT_VERSIONS", LEGACY_VERSIONS):
            with self.assertRaises(MaintenanceError) as downgrade:
                plan_bp_maintenance(self.root, **{**followup, "task_id": "TASK-BP-OLD"})
        self.assertEqual("MAINTAIN_EVENT_COLLISION", downgrade.exception.code)
        self.assertEqual("FINGERPRINT_DOWNGRADE", downgrade.exception.reason_code)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def changed_bundle(base: dict | None = None) -> dict:
    bundle = deepcopy(base) if base is not None else BP_FIXTURE.working_bundle()
    bundle["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-changed"
    return bundle


FOLLOWUP = {
    **MAINTENANCE_KWARGS,
    "task_id": "TASK-BP-RULE",
    "review_range": "review-rule",
    "reviewed_at": "2026-07-16T15:00:00+08:00",
    "affected_ids": ["RULE-ORDER-AUTHORITY"],
    "reason": "rule wording formally changed",
}


class BpLegalAdvanceTests(_BpProjectFixture):
    """P2-12 (PM-BP-03, PM-BP-07): three-class judgement, candidate events, renderer versions."""

    def baseline_chain(self) -> dict:
        self.publish()
        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        first = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        commit(first)
        return first["event"]

    def assert_valid_advance(self, event: dict, previous: dict) -> dict:
        advance = event["advance"]
        self.assertEqual([], validate_advance(
            advance, event=event, previous_after=previous["after"], lane="bp",
            previous_fingerprint_versions=previous.get("fingerprint_versions"),
        ))
        self.assertEqual("PASS", advance["rejudge"]["verdict"])
        self.assertEqual(previous["after"]["facts_sha256"], advance["old_anchor"]["facts_sha256"])
        self.assertEqual(event["after"]["facts_sha256"], advance["new_anchor"]["facts_sha256"])
        self.assertNotEqual(advance["old_anchor"]["facts_sha256"], advance["new_anchor"]["facts_sha256"])
        return advance

    def test_official_compile_confirm_then_maintain_is_legal_change_with_advance(self) -> None:
        tip = self.baseline_chain()
        BP_FIXTURE.write_working_sources(self.root, changed_bundle())
        self.cli(BP_COMPILE, "--project-root", str(self.root), "--confirm")
        self.approve("--from-working-sources", "--retroactive", "--reason", "rule wording approved",
                     approval_id="APR-ORDER-2")

        with self.assertRaises(MaintenanceError) as undecided:
            plan_bp_maintenance(self.root, **FOLLOWUP, actor_explicit=False)
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", undecided.exception.code)
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", undecided.exception.reason_code)
        self.assertTrue(any("--actor" in item for item in undecided.exception.recovery_commands))

        plan = plan_bp_maintenance(self.root, **FOLLOWUP)
        event = plan["event"]
        self.assertEqual("evidence-advance", event["event_type"])
        self.assertEqual({"kind": "recompute-equal", "checked_against": "previous-event-after"}, event["boundary"])
        self.assertEqual([], event["changed_outputs"])
        advance = self.assert_valid_advance(event, tip)
        self.assertEqual("deterministic-recompute", advance["basis"])
        self.assertIn(
            f"{APPROVAL_RECEIPT_OUTPUT}#sha256={_sha(self.root / APPROVAL_RECEIPT_OUTPUT)}", advance["evidence_refs"]
        )
        self.assertEqual(["RULE-ORDER-AUTHORITY"], advance["affected_ids"])
        commit(plan)
        receipt = json.loads((self.root / "outputs/bp/30_publish/bp-maintenance-receipt.yaml").read_text("utf-8"))
        self.assertEqual("evidence-advance", receipt["event_type"])

    def test_bp_advance_rejudge_rejects_ready_with_blocker(self) -> None:
        """P3-3: a BP facts advance re-runs the BP content gates (compile chain, readiness, receipt)."""
        self.baseline_chain()
        bundle = changed_bundle()
        bundle["gap-conflict-register"]["gaps"][0]["blocking"] = True
        bundle["business-readiness"]["scopes"] = [{"id": "MODULE-ORDER", "state": "ready", "blocker_ids": []}]
        BP_FIXTURE.write_working_sources(self.root, bundle)
        with self.assertRaisesRegex(ContractError, "derive_business_readiness.py --confirm"):
            plan_bp_maintenance(self.root, **{**FOLLOWUP, "decision": "changed",
                                              "changed_outputs": [BLUEPRINT_OUTPUT, MANUAL_OUTPUT]})
        self.cli(BP_SCRIPTS / "derive_business_readiness.py", "--project-root", str(self.root), "--confirm")
        self.approve("--from-working-sources", "--retroactive", "--reason", "rule and readiness approved",
                     approval_id="APR-ORDER-2")
        plan = plan_bp_maintenance(self.root, **{**FOLLOWUP, "decision": "changed",
                                                 "changed_outputs": [BLUEPRINT_OUTPUT, MANUAL_OUTPUT]})
        rejudge = plan["event"]["advance"]["rejudge"]
        gates = {row["gate"]: row["result"] for row in rejudge["gates_run"]}
        self.assertEqual(
            {"bp.compile.validate": "PASS", "bp.readiness.derived": "PASS", "bp.approval-receipt.current": "PASS"},
            gates,
        )
        self.assertEqual("rejudge-rules-v1", rejudge["selection"]["rules_version"])

    def test_working_source_change_maintained_directly_diffs_affected_ids(self) -> None:
        tip = self.baseline_chain()
        BP_FIXTURE.write_working_sources(self.root, changed_bundle())
        self.approve("--from-working-sources", "--retroactive", "--reason", "rule wording approved",
                     approval_id="APR-ORDER-2")
        plan = plan_bp_maintenance(self.root, **{
            **FOLLOWUP, "affected_ids": [], "decision": "changed",
            "changed_outputs": [BLUEPRINT_OUTPUT, MANUAL_OUTPUT],
        })
        event = plan["event"]
        self.assertEqual("evidence-advance", event["event_type"])
        self.assertNotIn("boundary", event)
        advance = self.assert_valid_advance(event, tip)
        self.assertIn("RULE-ORDER-AUTHORITY", advance["affected_ids"])

    def test_hand_edited_publish_not_equal_compile_is_tamper(self) -> None:
        tip = self.baseline_chain()
        pristine = {path: (self.root / path).read_bytes() for path in (BLUEPRINT_OUTPUT, MANUAL_OUTPUT)}
        document = json.loads(pristine[BLUEPRINT_OUTPUT])
        document["semantic_model"]["rules"][0]["name"] += "-hand-edited"
        document["blueprint"]["sha256"] = bp_contract.blueprint_fingerprint(document)
        (self.root / BLUEPRINT_OUTPUT).write_bytes(canonical_bytes(document))
        (self.root / MANUAL_OUTPUT).write_bytes(render_manual(document))

        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **FOLLOWUP)
        error = caught.exception
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error.code)
        self.assertEqual("TAMPER_SUSPECTED", error.reason_code)
        self.assertEqual(tip["after"]["facts_sha256"], error.details["previous_facts_sha256"])
        self.assertEqual(blueprint_semantic_sha256(document), error.details["disk_facts_sha256"])
        self.assertEqual(tip["after"]["facts_sha256"], error.details["compiled_facts_sha256"])
        self.assertTrue(error.recovery_commands[0].startswith(f"git checkout -- {BLUEPRINT_OUTPUT}"))
        self.assertTrue(any("compile_bp_blueprint.py" in item for item in error.recovery_commands))

        for path, payload in pristine.items():
            (self.root / path).write_bytes(payload)
        restored = plan_bp_maintenance(self.root, **{**FOLLOWUP, "affected_ids": []})
        self.assertEqual("provenance-advance", restored["event"]["event_type"])

    def test_compiled_candidate_maintain_appends_candidate_event(self) -> None:
        BP_FIXTURE.write_working_sources(self.root, compiled_bundle())
        plan = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        event = plan["event"]
        self.assertEqual(bp_contract.CANDIDATE_SUBJECT_ID, event["subject_id"])
        self.assertEqual("initial-publish", event["event_type"])
        self.assertTrue(plan["event_path"].startswith(bp_contract.CANDIDATE_EVENT_ROOT + "/"))
        self.assertEqual(bp_contract.CANDIDATE_RECEIPT_OUTPUT, plan["receipt_path"])
        self.assertFalse(any(
            path.startswith("outputs/bp/30_publish/") or path == MANUAL_OUTPUT for path in plan["payloads"]
        ))
        self.assertNotIn(APPROVAL_RECEIPT_OUTPUT, plan["read_set_sha256"])
        commit(plan)

        BP_FIXTURE.write_working_sources(self.root, changed_bundle(compiled_bundle()))
        semantic_path = WORKING_FILES["business-semantic-model"]
        self.assertEqual([semantic_path], bp_contract.candidate_changed_sources(self.root))
        claim = {**FOLLOWUP, "decision": "changed", "changed_outputs": [semantic_path]}
        with self.assertRaises(MaintenanceError) as undecided:
            plan_bp_maintenance(self.root, **claim, actor_explicit=False)
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", undecided.exception.reason_code)
        with self.assertRaises(ContractError):
            plan_bp_maintenance(self.root, **{**claim, "changed_outputs": [WORKING_FILES["claim-register"]]})
        second = plan_bp_maintenance(self.root, **claim)
        candidate_event = second["event"]
        self.assertEqual("evidence-advance", candidate_event["event_type"])
        self.assertEqual(event["event_id"], candidate_event["previous_event_id"])
        self.assert_valid_advance(candidate_event, event)
        self.assertIn(
            f"{semantic_path}#sha256={_sha(self.root / semantic_path)}", candidate_event["advance"]["evidence_refs"]
        )
        commit(second)
        self.assertFalse((self.root / bp_contract.EVENT_ROOT).exists())

        # Approval + promotion open the published chain from the approved candidate.
        self.approve("--from-working-sources")
        self.cli(BP_COMPILE, "--project-root", str(self.root), "--promote", "--approval-receipt",
                 APPROVAL_RECEIPT_OUTPUT, "--at", PROMOTE_AT, "--confirm")
        published = plan_bp_maintenance(self.root, **{**FOLLOWUP, "task_id": "TASK-BP-PUBLISH",
                                                       "reviewed_at": "2026-07-22T09:00:00+08:00"})
        self.assertEqual(bp_contract.SUBJECT_ID, published["event"]["subject_id"])
        self.assertEqual("initial-publish", published["event"]["event_type"])
        self.assertEqual(candidate_event["event_id"], published["event"]["candidate_event_id"])
        self.assertIsNone(published["event"]["previous_event_id"])

    def test_renderer_upgrade_is_provenance_advance_not_takeover(self) -> None:
        BP_FIXTURE.write_working_sources(self.root, BP_FIXTURE.working_bundle())
        self.approve("--from-working-sources", "--retroactive", "--reason", "baseline approved after the fact")
        with mock.patch.object(bp_contract, "GUIDE_RENDERER", "bp-guide/1"):
            files, _document = build_publish_outputs(self.root)
            atomic_write_set(files)
            legacy = plan_bp_maintenance(self.root, **MAINTENANCE_KWARGS)
        commit(legacy)
        legacy_guide = (self.root / MANUAL_OUTPUT).read_bytes()
        self.assertNotIn(b"<!-- Renderer:", legacy_guide)
        followup = {**FOLLOWUP, "affected_ids": []}

        rerender = plan_bp_maintenance(self.root, **{**followup, "decision": "changed",
                                                      "changed_outputs": [MANUAL_OUTPUT]})
        self.assertEqual("provenance-advance", rerender["event"]["event_type"])
        self.assertNotIn("boundary", rerender["event"])
        self.assertEqual([MANUAL_OUTPUT], rerender["event"]["changed_outputs"])
        self.assertIn(b"<!-- Renderer: bp-guide/2 -->", rerender["payloads"][MANUAL_OUTPUT])

        self.cli(BP_COMPILE, "--project-root", str(self.root), "--confirm")
        upgraded = plan_bp_maintenance(self.root, **followup)
        event = upgraded["event"]
        self.assertEqual("provenance-advance", event["event_type"])
        self.assertEqual({
            "kind": "renderer-upgrade", "checked_against": "previous-event-after",
            "from": "bp-guide/1", "to": "bp-guide/2",
        }, event["boundary"])
        self.assertEqual(legacy["event"]["event_id"], event["previous_event_id"])
        self.assertEqual(legacy["event"]["after"]["facts_sha256"], event["after"]["facts_sha256"])

        unknown = (self.root / MANUAL_OUTPUT).read_bytes().replace(b"bp-guide/2", b"bp-guide/9")
        (self.root / MANUAL_OUTPUT).write_bytes(unknown)
        with self.assertRaises(MaintenanceError) as caught:
            plan_bp_maintenance(self.root, **followup)
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
