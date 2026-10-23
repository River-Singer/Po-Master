"""Legal-advance contract (P1-1/P1-2): pure judgement helpers and admission delegation."""

from __future__ import annotations

import sys
import unittest
from copy import deepcopy
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

import legal_advance as la  # noqa: E402
from pomaster_transaction import MaintenanceError, classify_maintenance_admission  # noqa: E402


LEGACY_KEYS = frozenset({"task_id", "review_range", "repository_revision", "verified_at"})


def legacy_without_artifact_provenance(value):
    """Verbatim copy of the pre-contract pomaster._without_artifact_provenance."""

    if isinstance(value, dict):
        return {
            key: legacy_without_artifact_provenance(item)
            for key, item in value.items()
            if key not in LEGACY_KEYS
        }
    if isinstance(value, list):
        return [legacy_without_artifact_provenance(item) for item in value]
    return value


ARTIFACT_SAMPLE = {
    "task_id": "T-1",
    "review_range": "a..b",
    "document_type": "frontend-anatomy",
    "items": [
        {"id": "CODE-1", "task_id": "T-1", "nested": [{"verified_at": "x", "keep": 1}, [{"review_range": "r"}]]},
        {"id": "CODE-2", "repository_revision": "rev", "value": None},
    ],
    "meta": {"verified_at": "2026", "deep": {"deeper": {"task_id": "T", "x": True}}},
}

H = "a" * 64
H2 = "b" * 64
H3 = "c" * 64


def anchor(a=H, f=H, r=H, versions=None):
    return {
        "authority_sha256": a,
        "facts_sha256": f,
        "artifact_sha256": r,
        "fingerprint_versions": versions or {"authority": 1, "facts": 1, "artifact": 1},
    }


def valid_advance(event, previous_after):
    return la.build_advance(
        basis="explicit-evidence",
        actor=event["actor"],
        reason=event["reason"],
        evidence_refs=["outputs/evidence/frontend.json#sha256=" + H3],
        evidence_sha256=H3,
        old_anchor=la.anchor_of(previous_after),
        new_anchor=la.anchor_of(event["after"]),
        affected_ids=["CODE-0123456789ABCDEF"],
        rejudge=la.build_rejudge([{"gate": gate, "result": "PASS"} for gate in la.REJUDGE_GATES["frontend"]]),
    )


class SemanticFingerprintTests(unittest.TestCase):
    def test_artifact_v1_profile_equals_legacy_function(self) -> None:
        for sample in (ARTIFACT_SAMPLE, [ARTIFACT_SAMPLE, {"task_id": 1}], {"a": [[{"verified_at": 1}]]}, 3, "x", None):
            self.assertEqual(
                legacy_without_artifact_provenance(sample),
                la.strip_paths(sample, la.PROFILES["frontend-artifact"][1]),
            )
        self.assertEqual(
            la.digest_value(legacy_without_artifact_provenance(ARTIFACT_SAMPLE)),
            la.semantic_fingerprint("frontend-artifact", ARTIFACT_SAMPLE, version=1),
        )

    def test_pomaster_wrapper_is_the_v1_profile(self) -> None:
        import pomaster

        self.assertEqual(
            legacy_without_artifact_provenance(ARTIFACT_SAMPLE),
            pomaster._without_artifact_provenance(ARTIFACT_SAMPLE),
        )

    def test_bp_profile_strips_document_lifecycle_not_claim_status(self) -> None:
        document = {
            "blueprint": {
                "id": "BP-ORDER", "version": "3", "sha256": H,
                "artifact_state": "published", "approval_state": "approved",
                "effective_state": "effective", "issued_at": "2026-10-01T00:00:00+08:00",
            },
            "provenance": {"working_sources": ["a"], "compiler": "bp/2"},
            "scope_ids": ["SCOPE-A"],
            "claims": [{"id": "CLAIM-A", "approval_state": "approved", "statement": "x"}],
        }
        promoted = deepcopy(document)
        promoted["blueprint"].update(artifact_state="compiled", approval_state="pending", sha256=H2)
        promoted["provenance"]["working_sources"] = ["b"]
        self.assertEqual(
            la.semantic_fingerprint("bp-blueprint", document, version=2),
            la.semantic_fingerprint("bp-blueprint", promoted, version=2),
        )
        claim_changed = deepcopy(document)
        claim_changed["claims"][0]["approval_state"] = "rejected"
        self.assertNotEqual(
            la.semantic_fingerprint("bp-blueprint", document, version=2),
            la.semantic_fingerprint("bp-blueprint", claim_changed, version=2),
        )
        self.assertNotEqual(
            la.semantic_fingerprint("bp-blueprint", document, version=1),
            la.semantic_fingerprint("bp-blueprint", promoted, version=1),
            "v1 is the raw projection and must still see the lifecycle change",
        )

    def test_frontend_facts_v2_ignores_revision_verified_at_keeps_file_sha(self) -> None:
        facts = {
            "coordinates": [{
                "id": "CODE-1", "file_sha256": H,
                "line_snapshot": {"start_line": 4, "repository_revision": "r1", "file_sha256": H},
                "verification_snapshot": {"verified_at": "t1", "repository_revision": "r1", "evidence_refs": ["x"]},
            }],
            "task_id": "T-1",
        }
        moved = deepcopy(facts)
        moved["coordinates"][0]["line_snapshot"]["repository_revision"] = "r2"
        moved["coordinates"][0]["verification_snapshot"].update(verified_at="t2", repository_revision="r2")
        moved["task_id"] = "T-2"
        self.assertEqual(
            la.semantic_fingerprint("frontend-facts", facts, version=2),
            la.semantic_fingerprint("frontend-facts", moved, version=2),
        )
        edited = deepcopy(facts)
        edited["coordinates"][0]["file_sha256"] = H2
        self.assertNotEqual(
            la.semantic_fingerprint("frontend-facts", facts, version=2),
            la.semantic_fingerprint("frontend-facts", edited, version=2),
        )
        line_moved = deepcopy(facts)
        line_moved["coordinates"][0]["line_snapshot"]["start_line"] = 5
        self.assertNotEqual(
            la.semantic_fingerprint("frontend-facts", facts, version=2),
            la.semantic_fingerprint("frontend-facts", line_moved, version=2),
        )

    def test_path_patterns_are_validated(self) -> None:
        for pattern in ("", "a..b", "items[]", "[].x"):
            with self.assertRaises(ValueError):
                la.strip_paths({}, [pattern])
        with self.assertRaises(ValueError):
            la.semantic_fingerprint("no-such-profile", {}, version=1)
        with self.assertRaises(ValueError):
            la.semantic_fingerprint("frontend-artifact", {}, version=9)
        self.assertEqual({"x": {"b": 1}}, la.strip_paths({"x": {"a": 1, "b": 1}}, ["*.a"]))
        self.assertEqual({"a": 1}, la.strip_paths({"a": 1, "x": [{"a": 2}]}, ["x"]))

    def test_fingerprint_version_downgrade_rejected(self) -> None:
        self.assertEqual([], la.check_fingerprint_versions(None, {"facts": 2}))
        self.assertEqual([], la.check_fingerprint_versions({"facts": 2}, {"facts": 2}))
        errors = la.check_fingerprint_versions({"facts": 2}, {"facts": 1})
        self.assertEqual(["fingerprint_versions.facts downgraded from 2 to 1"], errors)
        self.assertTrue(la.check_fingerprint_versions(None, {"facts": 0}))


class ClassificationTests(unittest.TestCase):
    def test_judge_boundary_three_classes(self) -> None:
        exact = la.judge_boundary(previous_facts=H, disk_facts=H)
        self.assertEqual(("LEGAL_CHANGE", "exact"), (exact["class"], exact["kind"]))
        rewrite = la.judge_boundary(previous_facts=H, disk_facts=H, raw_equal=False)
        self.assertEqual(("LEGAL_CHANGE", "provenance-rewrite"), (rewrite["class"], rewrite["kind"]))
        pending = la.judge_boundary(previous_facts=H, disk_facts=H2)
        self.assertEqual(("UNDECIDABLE", "BOUNDARY_UNEXPLAINED"), (pending["class"], pending["reason_code"]))
        recomputed = la.judge_boundary(previous_facts=H, disk_facts=H2, recomputed_facts=H2)
        self.assertEqual(("LEGAL_CHANGE", "recompute-equal", "deterministic-recompute"),
                         (recomputed["class"], recomputed["kind"], recomputed["basis"]))
        tamper = la.judge_boundary(previous_facts=H, disk_facts=H2, recomputed_facts=H3)
        self.assertEqual(("TAMPER", "TAMPER_SUSPECTED"), (tamper["class"], tamper["reason_code"]))
        for verdict in (exact, rewrite, pending, recomputed, tamper):
            self.assertIn(verdict["class"], la.CHANGE_CLASSES)
            if verdict["reason_code"]:
                self.assertIn(verdict["reason_code"], la.REASON_CODES)

    def test_judge_change_requires_evidence_and_explicit_operator(self) -> None:
        self.assertEqual("provenance-advance", la.judge_change(
            anchor_facts=H, planned_facts=H, evidence_supplied=False, actor_explicit=False, reason_explicit=False,
        )["admission"])
        self.assertEqual("evidence-advance", la.judge_change(
            anchor_facts=H, planned_facts=H2, evidence_supplied=True, actor_explicit=True, reason_explicit=True,
        )["admission"])
        for evidence, actor, reason in ((False, True, True), (True, False, True), (True, True, False)):
            verdict = la.judge_change(anchor_facts=H, planned_facts=H2, evidence_supplied=evidence,
                                      actor_explicit=actor, reason_explicit=reason)
            self.assertEqual(("UNDECIDABLE", "ADVANCE_EVIDENCE_REQUIRED"), (verdict["class"], verdict["reason_code"]))
        takeover = la.judge_change(anchor_facts=H, planned_facts=H2, evidence_supplied=True,
                                   actor_explicit=True, reason_explicit=True, takeover=True)
        self.assertEqual("TAKEOVER_CANNOT_ADVANCE", takeover["reason_code"])


class AdvanceSectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_after = {"authority_sha256": H, "facts_sha256": H, "artifact_sha256": H}
        self.event = {
            "actor": "owner-allen",
            "reason": "copy.ts stub 化后显式退役",
            "after": {"authority_sha256": H, "facts_sha256": H2, "artifact_sha256": H2},
        }

    def test_valid_advance_passes(self) -> None:
        section = valid_advance(self.event, self.previous_after)
        self.assertEqual([], la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend"))

    def test_validate_advance_rejects_default_actor_reason_or_empty_evidence(self) -> None:
        cases = {
            "default actor": ({"actor": "trellis-task:T-1"}, "advance.actor must be an explicit operator"),
            "placeholder reason": ({"reason": "TODO 补充"}, "advance.reason must not be a placeholder"),
        }
        for label, (override, message) in cases.items():
            event = {**self.event, **override}
            section = valid_advance(event, self.previous_after)
            errors = la.validate_advance(section, event=event, previous_after=self.previous_after, lane="frontend")
            self.assertTrue(any(message in error for error in errors), (label, errors))
        section = valid_advance(self.event, self.previous_after)
        section["evidence_refs"] = []
        errors = la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend")
        self.assertIn("advance.evidence_refs must be non-empty for explicit-evidence", errors)
        section = valid_advance(self.event, self.previous_after)
        section["actor"] = "someone-else"
        errors = la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend")
        self.assertIn("advance.actor must equal the event actor", errors)

    def test_anchors_must_match_previous_after_and_event_after(self) -> None:
        section = valid_advance(self.event, self.previous_after)
        section["old_anchor"]["facts_sha256"] = H3
        section["new_anchor"]["facts_sha256"] = H3
        errors = la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend")
        self.assertIn("advance.old_anchor.facts_sha256 must equal the previous event after-state", errors)
        self.assertIn("advance.new_anchor.facts_sha256 must equal the event after-state", errors)

    def test_rejudge_must_pass_and_transition_cannot_launder(self) -> None:
        section = valid_advance(self.event, self.previous_after)
        section["rejudge"] = la.build_rejudge([{"gate": "fe.x", "result": "DENY"}])
        errors = la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend")
        self.assertIn("advance.rejudge.verdict must be PASS for a persisted ADVANCE", errors)
        section = valid_advance(self.event, self.previous_after)
        section["transition"] = {"layer": "facts", "from": 1, "to": 2, "v1_anchor": H, "v1_matched": False}
        errors = la.validate_advance(section, event=self.event, previous_after=self.previous_after, lane="frontend")
        self.assertTrue(any("v1_matched must be true" in error for error in errors), errors)

    def test_rejudge_verdict_is_the_worst_gate(self) -> None:
        self.assertEqual("PASS", la.build_rejudge([{"gate": "a", "result": "PASS"}])["verdict"])
        self.assertEqual("UNDECIDABLE", la.build_rejudge([{"gate": "a", "result": "UNDECIDABLE"}])["verdict"])
        self.assertEqual("DENY", la.build_rejudge([
            {"gate": "a", "result": "UNDECIDABLE"}, {"gate": "b", "result": "DENY"}, {"gate": "c", "result": "PASS"},
        ])["verdict"])


class RetirementLedgerTests(unittest.TestCase):
    def entry(self, **override):
        base = {
            "id": "CODE-0123456789ABCDEF",
            "kind": "missing_retired",
            "reason": "copy.ts 被 stub 化，该导出已删除",
            "actor": "owner-allen",
            "replacement_id": None,
            "last_anchor": {
                "category": "code", "file_path": "src/copy.ts", "symbol": "formatCopy",
                "last_verified_file_sha256": H,
            },
        }
        base.update(override)
        return base

    def candidates(self):
        return {"CODE-0123456789ABCDEF": {"file_path": "src/copy.ts", "symbol": "formatCopy", "evidence_state": "missing"}}

    def test_valid_missing_retirement(self) -> None:
        self.assertEqual([], la.validate_retirements(
            [self.entry()], lane="frontend", actor="owner-allen", candidates=self.candidates(),
        ))

    def test_validate_retirements_error_matrix(self) -> None:
        cases = {
            "missing reason": (self.entry(reason="  "), "reason must be explicit"),
            "placeholder reason": (self.entry(reason="TODO"), "reason must be explicit"),
            "not missing": (self.entry(id="CODE-FFFFFFFFFFFFFFFF"), "is not a current missing record"),
            "replacement equals id": (self.entry(replacement_id="CODE-0123456789ABCDEF"), "must differ from id"),
            "actor differs": (self.entry(actor="someone"), "must equal the event actor"),
            "wrong lane kind": (self.entry(kind="receipt_superseded"), "not allowed in the frontend lane"),
            "unknown kind": (self.entry(kind="vanished"), "kind must be one of"),
            "anchor missing key": (self.entry(last_anchor={"category": "code"}), "last_anchor.file_path is required"),
            "anchor differs": (
                self.entry(last_anchor={"category": "code", "file_path": "src/other.ts", "symbol": "formatCopy",
                                        "last_verified_file_sha256": H}),
                "differs from the missing record",
            ),
            "bad id": (self.entry(id="code-1"), "id must be a stable ID"),
        }
        for label, (entry, message) in cases.items():
            errors = la.validate_retirements([entry], lane="frontend", actor="owner-allen", candidates=self.candidates())
            self.assertTrue(any(message in error for error in errors), (label, errors))
        duplicated = la.validate_retirements([self.entry(), self.entry()], lane="frontend", actor="owner-allen",
                                             candidates=self.candidates())
        self.assertTrue(any("is duplicated" in error for error in duplicated), duplicated)
        self.assertEqual(["retirements must be a list"], la.validate_retirements({}, lane="frontend", actor=None))

    def test_receipt_superseded_needs_path_digest_replacement(self) -> None:
        entry = {
            "id": "RECEIPT-BACKEND-1", "kind": "receipt_superseded", "reason": "同 task 官方重编",
            "actor": "owner-allen", "replacement_id": "outputs/x.yaml",
            "last_anchor": {"path": "outputs/x.yaml", "sha256": H},
        }
        errors = la.validate_retirements([entry], lane="backend", actor="owner-allen")
        self.assertTrue(any("path#sha256=" in error for error in errors), errors)
        entry["replacement_id"] = "outputs/x.yaml#sha256=" + H2
        self.assertEqual([], la.validate_retirements([entry], lane="backend", actor="owner-allen"))


class ErrorEnvelopeTests(unittest.TestCase):
    def error(self, **extra):
        return MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT", "message", hash_type=None, conflict_object="x",
            expected=None, actual=None, retryable=False, recovery_action="do x", **extra,
        )

    def test_as_dict_backward_compatible_without_reason_code(self) -> None:
        self.assertEqual(
            {"code", "message", "hash_type", "conflict_object", "expected", "actual", "retryable", "recovery_action"},
            set(self.error().as_dict()),
        )

    def test_as_dict_adds_reason_details_and_commands_only_when_given(self) -> None:
        payload = self.error(
            reason_code="ADVANCE_EVIDENCE_REQUIRED", details={"changed_ids": ["CODE-1"]},
            recovery_commands=["python pomaster.py maintain --frontend-verification-evidence e.json"],
        ).as_dict()
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", payload["reason_code"])
        self.assertEqual({"changed_ids": ["CODE-1"]}, payload["details"])
        self.assertEqual(1, len(payload["recovery_commands"]))


class AdmissionDelegationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous = {
            "event_id": "ME-1",
            "after": {"authority_sha256": H, "facts_sha256": H, "artifact_sha256": H},
        }
        self.observed = {"authority_sha256": H, "facts_sha256": H2, "artifact_sha256": H2}
        self.candidate = {"actor": "owner-allen", "reason": "显式退役 copy.ts 符号", "after": dict(self.observed)}
        self.boundary = la.judge_boundary(previous_facts=H, disk_facts=H)

    def classify(self, **extra):
        return classify_maintenance_admission(
            subject_id="frontend-delivery-current-state",
            previous_event=self.previous,
            observed=self.observed,
            **extra,
        )

    def test_without_advance_facts_change_is_still_evidence_drift(self) -> None:
        with self.assertRaises(MaintenanceError) as caught:
            self.classify()
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", caught.exception.code)
        self.assertIsNone(caught.exception.reason_code)

    def test_valid_advance_admits_evidence_advance(self) -> None:
        advance = valid_advance(self.candidate, self.previous["after"])
        self.assertEqual("evidence-advance", self.classify(
            boundary=self.boundary, advance=advance, candidate_event=self.candidate, lane="frontend",
        ))

    def test_invalid_advance_is_refused_with_reason_code(self) -> None:
        advance = valid_advance(self.candidate, self.previous["after"])
        advance["rejudge"]["verdict"] = "DENY"
        with self.assertRaises(MaintenanceError) as caught:
            self.classify(boundary=self.boundary, advance=advance, candidate_event=self.candidate, lane="frontend")
        self.assertEqual("ADVANCE_INVALID", caught.exception.reason_code)
        self.assertTrue(caught.exception.details["errors"])

    def test_takeover_on_healthy_chain_never_advances_facts(self) -> None:
        advance = valid_advance(self.candidate, self.previous["after"])
        with self.assertRaises(MaintenanceError) as caught:
            self.classify(boundary=self.boundary, advance=advance, candidate_event=self.candidate, lane="frontend",
                          allow_takeover=True)
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", caught.exception.code)

    def test_rebind_may_carry_an_advance(self) -> None:
        self.observed["authority_sha256"] = H3
        self.candidate["after"] = dict(self.observed)
        advance = valid_advance(self.candidate, self.previous["after"])
        self.assertEqual("rebind", self.classify(
            allow_rebind=True, boundary=self.boundary, advance=advance, candidate_event=self.candidate, lane="frontend",
        ))

    def test_advance_requires_a_legal_boundary(self) -> None:
        advance = valid_advance(self.candidate, self.previous["after"])
        with self.assertRaises(ValueError):
            self.classify(advance=advance, candidate_event=self.candidate, lane="frontend")
        with self.assertRaises(ValueError):
            self.classify(boundary=la.judge_boundary(previous_facts=H, disk_facts=H2), advance=advance,
                          candidate_event=self.candidate, lane="frontend")

    def test_renderer_upgrade_boundary_is_provenance_only(self) -> None:
        self.observed = {"authority_sha256": H, "facts_sha256": H, "artifact_sha256": H2}
        boundary = dict(self.boundary, kind="renderer-upgrade")
        self.assertEqual("provenance-advance", self.classify(boundary=boundary))
        with self.assertRaises(MaintenanceError) as caught:
            self.classify()
        self.assertEqual("MAINTAIN_CONTENT_CONFLICT", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
