"""PR-5: maintain plan-phase decision lane + F14 decision projection tests.

Covers (PRD ch.10 / §3.3 / §12.3):
- F6 effective -> overall_verdict adopted verbatim (never re-judged), F7
  permit type rides along (B linkage);
- F6 missing / not effective -> honest verdict_source=none, nothing fabricated;
- stack-baseline revisit_trigger hit -> EVOLUTION_REQUIRED with ACR routing
  (D linkage, PR-3 _trigger_matches reused by import);
- admission classes coexist with the five states (orthogonality, never merged);
- the seven-category vocabulary (five states + BLOCKED) is read from F1,
  never hardcoded;
- F14 projection: written at transaction finalization, faithful to the event
  payload, idempotent under same-event replay, absent for legacy
  (decision-less) transactions, and a write failure never blocks the
  committed transaction;
- backward compatibility: a legacy project (no F6, no stack-baseline) keeps
  the exact pre-PR-5 root event bytes (byte-exact fixture) and no projection.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

import yaml  # noqa: E402

from maintain_decision import (  # noqa: E402
    DECISION_PROJECTION_PATH,
    DecisionLaneError,
    load_maintain_decision_vocabulary,
    plan_maintenance_decision,
    verify_decision_projection,
)
from pomaster_transaction import canonical, event_id, sha256  # noqa: E402

_POMASTER_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_decision_lane_tests", PACKAGE_ROOT / "scripts/pomaster.py"
)
assert _POMASTER_SPEC is not None and _POMASTER_SPEC.loader is not None
_POMASTER_MODULE = importlib.util.module_from_spec(_POMASTER_SPEC)
_POMASTER_SPEC.loader.exec_module(_POMASTER_MODULE)

POMASTER_CLI = PACKAGE_ROOT / "scripts/pomaster.py"
F6_DIR = "outputs/frontend/10_planned/existing-truth"
STACK_BASELINE_REL = "outputs/frontend/10_planned/stack-baseline.yaml"
ROOT_EVENT_REL = "outputs/audit/maintenance-events"
MAINTAINED_AT = "2026-08-24T10:00:00+08:00"
TASK = "TASK-DECIDE"

LEGACY_ROOT_EVENT_KEYS = {
    "schema_version", "document_type", "subject_id", "previous_event_id",
    "task_id", "review_range", "actor", "reason", "maintained_at",
    "components", "provenance_sha256", "event_id",
}


def _write_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(document))


def _f6_report(*, effective: bool = True, verdict: str = "GAP") -> dict:
    return {
        "schema_version": 1,
        "document_type": "existing-truth-report",
        "task_id": TASK,
        "generated_at": "2026-08-24T09:00:00+08:00",
        "initiated_by_lane": "frontend",
        "requirement": {"text": "support bulk order export", "source": "cli"},
        "ack_policy": {"ai_ack_required_lanes": ["frontend"]},
        "sources_adopted": ["frontend-gap-checklist"],
        "judgments": [
            {
                "judgment_id": "JT-gap-checklist-orders", "subject": "gap-checklist:orders",
                "verdict": "GAP", "source": "machine", "todo_confirm": False,
                "evidence": [
                    {"file": "outputs/frontend/10_planned/frontend-gap-checklist.yaml",
                     "field": "items[].id=orders-export", "value": "not_filled"},
                ],
                "note": "1 not_filled", "ack": {"status": "not_required", "by": "", "at": ""},
            },
            {
                "judgment_id": "JT-assumption-report-engine", "subject": "assumption:report-engine",
                "verdict": "UNCERTAIN", "source": "ai", "todo_confirm": True,
                "evidence": [
                    {"file": STACK_BASELINE_REL,
                     "field": "entries[report-engine].assumptions", "value": "fixed formulas"},
                ],
                "note": "machine cannot close", "ack": {"status": "pending", "by": "", "at": ""},
            },
        ],
        "overall_verdict": verdict,
        "effective": effective,
        "mutation_permit": {
            "id": f"MP-{TASK}",
            "type": {"GAP": "LIMITED", "CONFLICT": "CORRECTION"}.get(verdict, "NONE"),
            "holder": "frontend",
            "reason": "GAP", "bound_to": TASK,
            "scope": {"allowed": ["outputs/frontend/10_planned/frontend-gap-checklist.yaml"],
                      "denied": ["outputs/** (scope.allowed 之外)"]},
            "granted_by": "existing-truth-gate:auto", "expires_when": f"task-closeout:{TASK}",
            "status": "ACTIVE" if effective else "PENDING_ACK",
        },
        "notes": [],
    }


def _stack_baseline() -> dict:
    return {
        "schema_version": 1,
        "document_type": "stack-baseline",
        "entries": [
            {
                "capability_id": "formula-engine", "technology": "fixed-formula-kit",
                "technology_version": "1.0", "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["formulas are fixed at design time"],
                "revisit_triggers": ["custom formula function"],
            },
        ],
    }


class MaintainDecisionLaneTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.addCleanup(self._temporary.cleanup)

    def maintain(
        self, *, task_id: str = TASK, reason: str | None = None,
        review_range: str = "base..head", expected: int = 0,
    ) -> dict:
        command = [
            sys.executable, str(POMASTER_CLI),
            "--project-root", str(self.root), "--task-id", task_id,
            "--review-range", review_range, "--reviewed-path", "docs/README.md",
            "--maintained-at", MAINTAINED_AT,
        ]
        if reason is not None:
            command += ["--reason", reason]
        command += ["--confirm", "maintain"]
        completed = subprocess.run(
            command, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(expected, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    # helpers -------------------------------------------------------------
    @property
    def projection_path(self) -> Path:
        return self.root / DECISION_PROJECTION_PATH

    def root_event_path(self, event_id_value: str) -> Path:
        return self.root / ROOT_EVENT_REL / f"{event_id_value}.yaml"

    def read_projection(self) -> dict:
        return json.loads(self.projection_path.read_text(encoding="utf-8"))


class F6AdoptionTests(MaintainDecisionLaneTestBase):
    def test_effective_f6_verdict_is_adopted_not_re_judged(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report())
        report = self.maintain()
        decision = report["maintenance_decision"]
        self.assertEqual("GAP", decision["verdict"])
        self.assertEqual("f6-report", decision["verdict_source"])
        # five-state execution pair comes from F1 (GAP -> development BLOCKED)
        self.assertEqual("BLOCKED", decision["development"])
        # B linkage: the F7 permit type rides along for downstream consumers
        self.assertEqual("LIMITED", decision["permit"]["type"])
        self.assertEqual("ACTIVE", decision["permit"]["status"])
        # pending ai acknowledgements surface as unresolved TODO_CONFIRM slots
        self.assertEqual(["JT-assumption-report-engine"], decision["unresolved"])
        # evidence cites the real F6 positions
        self.assertEqual(
            f"{F6_DIR}/{TASK}.yaml", decision["evidence"][0]["file"]
        )
        # the decision section rides the immutable root event
        event = report["root_event"]
        self.assertEqual("GAP", event["decision"]["verdict"])
        self.assertTrue(decision["embedded_in_event"])
        self.assertEqual(event["event_id"], decision["source_event_id"])

    def test_f6_projection_is_written_and_matches_the_event_payload(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report())
        report = self.maintain()
        self.assertTrue(self.projection_path.is_file())
        projection = self.read_projection()
        event = report["root_event"]
        self.assertEqual(event["event_id"], projection["source_event_id"])
        self.assertEqual(
            f"{ROOT_EVENT_REL}/{event['event_id']}.yaml", projection["source_event_ref"]
        )
        self.assertEqual(
            sha256(self.root_event_path(event["event_id"]).read_bytes()),
            projection["source_event_sha256"],
        )
        # faithful projection: the embedded decision is copied verbatim
        self.assertEqual(event["decision"], projection["decision"])
        self.assertEqual("maintain-decision", projection["document_type"])
        self.assertTrue(report["maintenance_decision"]["projection_written"])
        self.assertIsNone(report["maintenance_decision"]["projection_warning"])
        self.assertEqual(
            {"ok": True, "path": DECISION_PROJECTION_PATH, "errors": []},
            verify_decision_projection(self.root),
        )


class HonestNoneVerdictTests(MaintainDecisionLaneTestBase):
    def test_missing_f6_reports_verdict_source_none_without_fabrication(self) -> None:
        report = self.maintain()
        decision = report["maintenance_decision"]
        self.assertIsNone(decision["verdict"])
        self.assertEqual("none", decision["verdict_source"])
        self.assertEqual([], decision["evidence"])
        self.assertIsNone(decision["permit"])
        self.assertFalse(decision["embedded_in_event"])
        # no decision section in the event, no projection on disk
        self.assertNotIn("decision", report["root_event"])
        self.assertFalse(self.projection_path.exists())

    def test_not_effective_f6_is_not_adopted(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report(effective=False))
        report = self.maintain()
        decision = report["maintenance_decision"]
        self.assertEqual("none", decision["verdict_source"])
        self.assertIsNone(decision["verdict"])
        self.assertTrue(
            any("未生效" in note for note in decision["notes"]), decision["notes"]
        )
        self.assertFalse(decision["embedded_in_event"])
        self.assertFalse(self.projection_path.exists())

    def test_legacy_root_event_bytes_are_unchanged(self) -> None:
        """Backward compatibility (PRD §12.3): byte-exact legacy event shape."""

        report = self.maintain()
        self.assertTrue(report["committed"])
        # the transaction decision stays intact (no metadata key clobbering)
        self.assertEqual("changed", report["decision"])
        event_path = self.root_event_path(report["root_event"]["event_id"])
        persisted = json.loads(event_path.read_text(encoding="utf-8"))
        self.assertEqual(LEGACY_ROOT_EVENT_KEYS, set(persisted))
        # rebuild the exact legacy envelope field by field and compare bytes
        components: list[dict[str, str]] = []
        expected: dict = {
            "schema_version": 1,
            "document_type": "pomaster-maintenance-event",
            "subject_id": "pomaster-delivery-current-state",
            "previous_event_id": None,
            "task_id": TASK,
            "review_range": "base..head",
            "actor": f"trellis-task:{TASK}",
            "reason": "maintain current verified delivery facts",
            "maintained_at": MAINTAINED_AT,
            "components": components,
            "provenance_sha256": sha256(canonical({
                "task_id": TASK, "review_range": "base..head",
                "actor": f"trellis-task:{TASK}",
                "reason": "maintain current verified delivery facts",
                "maintained_at": MAINTAINED_AT, "components": components,
            })),
        }
        expected["event_id"] = event_id(expected)
        self.assertEqual(canonical(expected), event_path.read_bytes())


class StackBaselineTriggerTests(MaintainDecisionLaneTestBase):
    def test_trigger_hit_routes_evolution_required_to_the_acr(self) -> None:
        _write_json(self.root / STACK_BASELINE_REL, _stack_baseline())
        report = self.maintain(reason="support custom formula functions in reports")
        decision = report["maintenance_decision"]
        self.assertEqual("EVOLUTION_REQUIRED", decision["verdict"])
        self.assertEqual("stack-baseline-trigger", decision["verdict_source"])
        self.assertEqual("BLOCKED", decision["development"])
        # D linkage: routing text points at the ACR, not a dead end
        self.assertEqual(1, len(decision["routing"]))
        self.assertIn("ACR", decision["routing"][0])
        # deterministic evidence cites the matched trigger and the technology
        self.assertEqual(
            STACK_BASELINE_REL, decision["evidence"][0]["file"]
        )
        self.assertEqual("custom formula function", decision["evidence"][0]["value"])
        self.assertTrue(decision["embedded_in_event"])
        self.assertEqual(
            "EVOLUTION_REQUIRED",
            self.read_projection()["decision"]["verdict"],
        )

    def test_no_trigger_hit_stays_none(self) -> None:
        _write_json(self.root / STACK_BASELINE_REL, _stack_baseline())
        report = self.maintain(reason="fix the login page copy")
        decision = report["maintenance_decision"]
        self.assertEqual("none", decision["verdict_source"])
        self.assertIsNone(decision["verdict"])
        self.assertFalse(self.projection_path.exists())

    def test_trigger_hit_survives_an_ineffective_f6(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report(effective=False))
        _write_json(self.root / STACK_BASELINE_REL, _stack_baseline())
        report = self.maintain(reason="support custom formula functions in reports")
        decision = report["maintenance_decision"]
        self.assertEqual("EVOLUTION_REQUIRED", decision["verdict"])
        self.assertEqual("stack-baseline-trigger", decision["verdict_source"])


class ProjectionIdempotencyTests(MaintainDecisionLaneTestBase):
    def test_same_event_replay_keeps_an_identical_projection(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report())
        first = self.maintain()
        self.assertTrue(first["maintenance_decision"]["projection_written"])
        projection_bytes = self.projection_path.read_bytes()
        projection_mtime = self.projection_path.stat().st_mtime_ns

        second = self.maintain()  # same intent: same task/review/actor/reason/time
        self.assertFalse(second["root_event_created"])
        self.assertTrue(second["maintenance_decision"]["embedded_in_event"])
        # byte-identical, untouched projection: no duplicate, no drift
        self.assertEqual(projection_bytes, self.projection_path.read_bytes())
        self.assertEqual(projection_mtime, self.projection_path.stat().st_mtime_ns)
        self.assertFalse(second["maintenance_decision"]["projection_written"])
        self.assertEqual(1, len(list((self.root / ROOT_EVENT_REL).glob("*.yaml"))))

    def test_decision_less_transaction_writes_no_projection(self) -> None:
        report = self.maintain()
        self.assertTrue(report["committed"])
        self.assertFalse(self.projection_path.exists())


class ProjectionFailureToleranceTests(MaintainDecisionLaneTestBase):
    def test_projection_write_failure_never_blocks_the_committed_transaction(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report())
        payloads, metadata = _POMASTER_MODULE._plan(
            _decision_lane_args(self.root)
        )
        _POMASTER_MODULE.commit(
            self.root, task_id=TASK, review_range="base..head",
            payloads=payloads,
            source_generation_sha256=metadata["source_generation_sha256"],
            read_set_sha256=metadata["read_set_sha256"],
        )
        self.assertTrue(metadata["maintenance_decision"]["embedded_in_event"])
        with mock.patch.object(
            _POMASTER_MODULE,
            "write_decision_projection",
            side_effect=RuntimeError("injected projection failure"),
        ):
            _POMASTER_MODULE._finalize_decision_projection(
                self.root, metadata, confirm=True
            )  # must not raise
        report = metadata["maintenance_decision"]
        self.assertFalse(report["projection_written"])
        self.assertIn("injected projection failure", report["projection_warning"])
        # the committed transaction artifacts are intact
        self.assertTrue(
            self.root_event_path(metadata["root_event"]["event_id"]).is_file()
        )
        self.assertTrue(
            (self.root / "outputs/audit/maintenance-current-state.yaml").is_file()
        )
        self.assertFalse(self.projection_path.exists())

    def test_dry_run_never_writes_the_projection(self) -> None:
        _write_json(self.root / F6_DIR / f"{TASK}.yaml", _f6_report())
        payloads, metadata = _POMASTER_MODULE._plan(
            _decision_lane_args(self.root)
        )
        self.assertEqual(payloads, payloads)
        _POMASTER_MODULE._finalize_decision_projection(
            self.root, metadata, confirm=False
        )
        self.assertIsNone(metadata["maintenance_decision"]["projection_written"])
        self.assertFalse(self.projection_path.exists())


class DecisionVocabularyTests(unittest.TestCase):
    """The seven-category vocabulary and the admission classes come from F1."""

    def test_vocabulary_is_five_states_plus_blocked_read_from_f1(self) -> None:
        loaded = load_maintain_decision_vocabulary()
        self.assertEqual(
            ["SATISFIED", "GAP", "CONFLICT", "UNCERTAIN", "EVOLUTION_REQUIRED", "BLOCKED"],
            loaded["vocabulary"],
        )
        # cross-check against the F1 file itself (never hardcoded)
        document = yaml.safe_load(
            (PACKAGE_ROOT / "references/decision-vocabulary.yaml").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            list(document["decision_states"].keys()), loaded["five_states"]
        )
        self.assertIn("blocked", document["mapping"]["maintain_receipt"]["vocabulary"])

    def test_admission_classes_are_the_f1_classes(self) -> None:
        loaded = load_maintain_decision_vocabulary()
        self.assertEqual(
            [
                "provenance-advance", "rebind", "takeover", "legacy-baseline-observed",
                "evidence-advance", "initial-publish",
            ],
            loaded["admission_classes"],
        )
        self.assertEqual(
            {"facts-change": "evidence-advance", "facts-changed": "evidence-advance"},
            loaded["admission_aliases"],
        )

    def test_backend_prefixed_and_bp_legacy_types_normalize_to_f1_classes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            decision = plan_maintenance_decision(
                Path(temporary), task_id=TASK, review_range="base..head",
                explicit_requirement=None,
                component_admissions={
                    "what-backend-coding-should-do": "backend-maintain:facts-change",
                    "what-bp-should-do": "facts-changed",
                    "what-frontend-coding-should-do": "provenance-advance",
                },
            )
        self.assertEqual(
            {
                "what-backend-coding-should-do": "evidence-advance",
                "what-bp-should-do": "evidence-advance",
                "what-frontend-coding-should-do": "provenance-advance",
            },
            decision["admission"],
        )

    def test_normalize_admission_strips_lane_prefix_only(self) -> None:
        from maintain_decision import normalize_admission

        self.assertEqual("rebind", normalize_admission("backend-rebind:rebind"))
        self.assertEqual("initial-publish", normalize_admission("initial-publish"))
        self.assertEqual("evidence-advance", normalize_admission("backend-closeout:facts-change"))
        self.assertEqual("self-approved", normalize_admission("self-approved"))
        self.assertEqual("x:provenance-advance", normalize_admission("x:provenance-advance"))

    def test_plan_decision_rejects_admissions_outside_f1(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(DecisionLaneError):
                plan_maintenance_decision(
                    root, task_id=TASK, review_range="base..head",
                    explicit_requirement="anything",
                    component_admissions={"what-frontend-coding-should-do": "self-approved"},
                )

    def test_admission_coexists_with_the_five_states_never_merged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write_json(root / F6_DIR / f"{TASK}.yaml", _f6_report())
            decision = plan_maintenance_decision(
                root, task_id=TASK, review_range="base..head",
                explicit_requirement="anything",
                component_admissions={
                    "what-frontend-coding-should-do": "provenance-advance",
                    "what-bp-should-do": "legacy-baseline-observed",
                },
            )
            # both live side by side: the admission answers the write path,
            # the verdict answers existing-truth sufficiency (orthogonality)
            self.assertEqual("GAP", decision["verdict"])
            self.assertEqual(
                {
                    "what-bp-should-do": "legacy-baseline-observed",
                    "what-frontend-coding-should-do": "provenance-advance",
                },
                decision["admission"],
            )

    def test_conflict_verdict_notes_the_correction_merge(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write_json(
                root / F6_DIR / f"{TASK}.yaml",
                _f6_report(verdict="CONFLICT"),
            )
            decision = plan_maintenance_decision(
                root, task_id=TASK, review_range="base..head",
                explicit_requirement="anything", component_admissions={},
            )
            self.assertEqual("CONFLICT", decision["verdict"])
            self.assertEqual("CORRECTION", decision["permit"]["type"])
            self.assertTrue(
                any("CORRECTION_REQUIRED" in note for note in decision["notes"]),
                decision["notes"],
            )


def _decision_lane_args(root: Path) -> "argparse.Namespace":  # type: ignore[name-defined]
    import argparse

    return argparse.Namespace(
        project_root=root, command="maintain", task_id=TASK,
        review_range="base..head", lane="frontend",
        reviewed_path=["docs/README.md"],
        actor=f"trellis-task:{TASK}",
        reason="maintain current verified delivery facts",
        maintained_at=MAINTAINED_AT, reviewed_at=None, compile_indexes=False,
    )


if __name__ == "__main__":
    unittest.main()
