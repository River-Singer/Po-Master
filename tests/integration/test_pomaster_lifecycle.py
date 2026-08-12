from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from aggregate_maintenance_receipts import FIXED_COMPONENT_IDS, _digest_value, aggregate  # noqa: E402
from pomaster_transaction import MAINTENANCE_ERROR_CODES  # noqa: E402

_POMASTER_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_lifecycle_tests", PACKAGE_ROOT / "scripts/pomaster.py"
)
assert _POMASTER_SPEC is not None and _POMASTER_SPEC.loader is not None
_POMASTER_MODULE = importlib.util.module_from_spec(_POMASTER_SPEC)
_POMASTER_SPEC.loader.exec_module(_POMASTER_MODULE)
_classify_maintenance_components = _POMASTER_MODULE._classify_maintenance_components


V3_MARKERS = ["`prepare`", "`maintain`", "P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]


class PoMasterLifecycleTests(unittest.TestCase):
    @staticmethod
    def _no_impact_args(root: Path, task_id: str, review_range: str) -> argparse.Namespace:
        return argparse.Namespace(
            project_root=root,
            command="maintain",
            task_id=task_id,
            review_range=review_range,
            lane="frontend",
            reviewed_path=["docs/README.md"],
            actor="POMASTER-OWNER",
            reason="no-impact root maintenance",
            maintained_at="2026-08-11T10:00:00+08:00",
            reviewed_at=None,
            compile_indexes=False,
        )

    def test_root_no_relevant_impact_commits_only_empty_aggregate_event(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            command = [
                sys.executable, str(PACKAGE_ROOT / "scripts/pomaster.py"),
                "--project-root", str(root), "--task-id", "TASK-DOCS-ONLY",
                "--review-range", "docs-only", "--reviewed-path", "docs/README.md",
                "--maintained-at", "2026-08-11T10:00:00+08:00",
                "--confirm", "maintain",
            ]
            result = subprocess.run(
                command, cwd=root, text=True, encoding="utf-8", errors="replace",
                capture_output=True, check=False,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual([], report["relevant_components"])
            self.assertEqual([], report["root_event"]["components"])
            self.assertEqual(
                "2026-08-11T10:00:00+08:00",
                report["root_event"]["maintained_at"],
            )
            self.assertTrue(report["component_aggregate"]["execution_ok"])
            self.assertFalse(report["component_aggregate"]["committed"])
            self.assertTrue(report["committed"])
            self.assertFalse((root / "outputs/frontend").exists())
            self.assertFalse((root / "outputs/backend").exists())
            self.assertFalse((root / "outputs/bp").exists())

    def test_root_plan_binds_current_state_and_immutable_history_for_cas(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads_a, metadata_a = _POMASTER_MODULE._plan(
                self._no_impact_args(root, "TASK-ROOT-A", "base..a")
            )
            _POMASTER_MODULE.commit(
                root,
                task_id="TASK-ROOT-A",
                review_range="base..a",
                payloads=payloads_a,
                source_generation_sha256=metadata_a["source_generation_sha256"],
                read_set_sha256=metadata_a["read_set_sha256"],
            )

            payloads_b, metadata_b = _POMASTER_MODULE._plan(
                self._no_impact_args(root, "TASK-ROOT-B", "a..b")
            )
            previous_event = metadata_a["root_event"]
            previous_event_path = (
                f"outputs/audit/maintenance-events/{previous_event['event_id']}.yaml"
            )
            self.assertIn(previous_event_path, metadata_b["read_set_sha256"])
            state_path = root / "outputs/audit/maintenance-current-state.yaml"
            state_path.write_bytes(b"concurrent root state\n")

            with self.assertRaises(_POMASTER_MODULE.MaintenanceError) as captured:
                _POMASTER_MODULE.commit(
                    root,
                    task_id="TASK-ROOT-B",
                    review_range="a..b",
                    payloads=payloads_b,
                    source_generation_sha256=metadata_b["source_generation_sha256"],
                    read_set_sha256=metadata_b["read_set_sha256"],
                )

            self.assertEqual("MAINTAIN_CONTENT_CONFLICT", captured.exception.code)
            self.assertEqual(
                "outputs/audit/maintenance-current-state.yaml",
                captured.exception.conflict_object,
            )

    def test_read_only_relevance_classification_supports_mixed_lanes(self) -> None:
        args = argparse.Namespace(
            lane="frontend",
            reviewed_path=[
                "outputs/bp/10_working/05_decision-register.yaml",
                "outputs/frontend/20_verified/00_verification-snapshot.yaml",
                "outputs/backend/20_verified/00-verification-snapshot.md",
                ".trellis/spec/backend/stacks/python/index.md",
            ],
        )
        self.assertEqual(
            {
                "what-bp-should-do",
                "what-frontend-coding-should-do",
                "what-backend-coding-should-do",
                "backend-hard-spec",
            },
            _classify_maintenance_components(args),
        )

    def test_relevance_classification_does_not_drop_product_source_paths(self) -> None:
        self.assertEqual(
            {"what-frontend-coding-should-do"},
            _classify_maintenance_components(argparse.Namespace(
                lane="frontend", reviewed_path=["src/pages/Order.tsx"],
            )),
        )
        self.assertEqual(
            {"what-backend-coding-should-do"},
            _classify_maintenance_components(argparse.Namespace(
                lane="backend", reviewed_path=["server/order_service.py"],
            )),
        )
        self.assertEqual(
            {"what-frontend-coding-should-do", "what-backend-coding-should-do"},
            _classify_maintenance_components(argparse.Namespace(
                lane="all", reviewed_path=["src/shared/domain.ts"],
            )),
        )
        self.assertEqual(
            set(),
            _classify_maintenance_components(argparse.Namespace(
                lane="frontend", reviewed_path=["docs/README.md"],
            )),
        )

    def test_root_mixed_lane_envelope_references_three_typed_component_events(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads: dict[str, bytes] = {}
            component_plans = {}
            for index, component_id in enumerate((
                "what-bp-should-do",
                "what-frontend-coding-should-do",
                "what-backend-coding-should-do",
            ), start=1):
                hashes = {
                    "authority_sha256": str(index) * 64,
                    "facts_sha256": str(index + 3) * 64,
                    "artifact_sha256": str(index + 6) * 64,
                }
                event = _POMASTER_MODULE.build_maintenance_event(
                    component_id=component_id,
                    subject_id=f"{component_id}-current-state",
                    previous_event_id=None,
                    task_id="TASK-MIXED",
                    review_range="base..head",
                    actor="ROOT-TEST",
                    reason="mixed maintenance",
                    maintained_at="2026-08-11T10:00:00+08:00",
                    event_type="legacy-baseline-observed",
                    before=hashes,
                    after=hashes,
                    evidence=[],
                    changed_outputs=[f"outputs/mixed/{index}.yaml"],
                    compatibility_view=f"outputs/mixed/{index}.compat.yaml",
                )
                event_path = f"outputs/mixed/events/{event['event_id']}.yaml"
                event_payload = _POMASTER_MODULE.canonical(event)
                receipt = {
                    "schema_version": 1,
                    "document_type": f"{component_id}-maintenance-event-receipt",
                    "component_id": component_id,
                    "load_state": "loaded",
                    "task_id": "TASK-MIXED",
                    "review_range": "base..head",
                    "decision": "changed",
                    "subject_id": event["subject_id"],
                    "event_id": event["event_id"],
                    "event_ref": event_path,
                    "event_sha256": _POMASTER_MODULE.digest_bytes(event_payload),
                    "hashes": {**hashes, "provenance_sha256": event["provenance_sha256"]},
                    "reviewed_paths": [],
                    "affected_stable_ids": [],
                    "changed_outputs": [f"outputs/mixed/{index}.yaml"],
                    "validations": ["typed-event-current"],
                    "evidence": [],
                    "reason": "mixed maintenance",
                    "blockers": [],
                }
                receipt_path = f"outputs/mixed/events/{event['event_id']}.receipt.yaml"
                receipt_payload = _POMASTER_MODULE.canonical(receipt)
                payloads[event_path] = event_payload
                payloads[receipt_path] = receipt_payload
                component_plans[component_id] = {
                    "aggregate_receipt": receipt,
                    "component_event_path": event_path,
                    "component_event_payload": event_payload,
                    "component_receipt_path": receipt_path,
                    "component_receipt_payload": receipt_payload,
                }
            args = argparse.Namespace(
                task_id="TASK-MIXED",
                review_range="base..head",
                actor="ROOT-TEST",
                reason="mixed maintenance",
                maintained_at="2026-08-11T10:00:00+08:00",
                reviewed_at=None,
            )
            metadata = _POMASTER_MODULE._plan_root_maintenance_event(
                root, args, payloads, component_plans
            )
            self.assertEqual(3, len(metadata["root_event"]["components"]))
            self.assertEqual(
                {
                    "what-bp-should-do",
                    "what-frontend-coding-should-do",
                    "what-backend-coding-should-do",
                },
                {item["component_id"] for item in metadata["root_event"]["components"]},
            )
            self.assertTrue(metadata["component_aggregate"]["execution_ok"])
            self.assertEqual(5, len(metadata["component_aggregate"]["components"]))

    def test_component_exposes_v3_prepare_maintain_lifecycle_and_tool_surface(self) -> None:
        skill = (PACKAGE_ROOT / "components/what-frontend-coding-should-do/SKILL.md").read_text(encoding="utf-8")
        workflow = (PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/workflow.md").read_text(
            encoding="utf-8"
        )
        for marker in V3_MARKERS:
            self.assertIn(marker, skill)
            self.assertIn(marker, workflow)
        for script in (
            "manage_blueprint_feedback.py",
            "compile_frontend_preimplementation.py",
            "compile_frontend_backend_handoff.py",
            "scan_frontend_implementation.py",
            "reconcile_frontend_verification.py",
            "compile_frontend_anatomy.py",
        ):
            self.assertIn(script, skill)
            self.assertTrue((PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts" / script).is_file())
        self.assertIn("migrate_frontend_delivery_v2_to_v3.py", skill)
        self.assertTrue(
            (
                PACKAGE_ROOT
                / "components/what-frontend-coding-should-do/legacy/scripts/migrate_frontend_delivery_v2_to_v3.py"
            ).is_file()
        )
        self.assertIn("frontend-hard-spec", skill)
        self.assertIn("do not copy its content", skill)

    def test_v3_consumer_output_tree_and_v2_migration_contract_are_locked(self) -> None:
        schema_root = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
        index = json.loads((schema_root / "contract-index.json").read_text(encoding="utf-8"))
        serialized = json.dumps(index, ensure_ascii=False)
        for path in (
            "outputs/frontend/00_input",
            "outputs/frontend/10_planned",
            "outputs/frontend/20_verified",
            "outputs/frontend/30_generated",
            "outputs/frontend/90_archive/v2",
            "outputs/handoffs/frontend-to-bp",
            "outputs/handoffs/frontend-to-backend/source",
            ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
        ):
            self.assertIn(path, serialized)
        legacy = json.loads((
            PACKAGE_ROOT
            / "components/what-frontend-coding-should-do/legacy/references/schemas-v2/contract-index.json"
        ).read_text(encoding="utf-8"))
        self.assertIn("outputs/frontend/10_working", json.dumps(legacy, ensure_ascii=False))

    def test_five_component_receipts_aggregate_maintenance_without_authorizing_closeout(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            loaded = component_id in {"frontend-hard-spec", "what-bp-should-do", "what-frontend-coding-should-do"}
            receipts.append(
                {
                    "schema_version": 1,
                    "task_id": "07-15-consumer-smoke",
                    "review_range": "base..head",
                    "component_id": component_id,
                    "load_state": "loaded" if loaded else "not_applicable",
                    "decision": "already_current" if loaded else None,
                    "reviewed_paths": ["outputs/frontend"] if component_id == "what-frontend-coding-should-do" else [],
                    "affected_stable_ids": [],
                    "changed_outputs": [],
                    "validations": ["contract-ok"] if loaded else [],
                    "evidence": ["task:07-15-consumer-smoke"],
                    "reason": "consumer lifecycle smoke",
                    "blockers": [],
                }
            )
        result = aggregate(receipts)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["execution_ok"], result)
        self.assertFalse(result["committed"], result)
        self.assertEqual("maintenance_complete", result["delivery_state"])
        self.assertTrue(result["maintenance_complete"])
        self.assertFalse(result["closeout_authorized"])
        self.assertEqual("07-15-consumer-smoke", result["task_id"])
        self.assertEqual("base..head", result["review_range"])
        self.assertEqual(FIXED_COMPONENT_IDS, [item["component_id"] for item in result["components"]])
        self.assertNotIn("placeholder", {item["load_state"] for item in result["components"]})

        waiver = {
            "schema_version": 1,
            "document_type": "pomaster-closeout-waiver",
            "check_id": "tester-quality",
            "task_id": "07-15-consumer-smoke",
            "review_range": "base..head",
            "repository_revision": "abc123",
            "owner": "QA accountable owner",
            "reason": "typed test fixture waiver",
        }
        closeout_receipt = {
            "schema_version": 1,
            "document_type": "pomaster-closeout-receipt",
            "task_id": "07-15-consumer-smoke",
            "review_range": "base..head",
            "repository_revision": "abc123",
            "decision": "allow-closeout",
            "semantic_completeness_sha256": "a" * 64,
            "blocked_conditions": [],
            "blockers": [],
            "checks": {
                "tester-quality": {"status": "waived"},
                "spec-replay": {"status": "passed"},
                "spec-intrusion": {"status": "passed"},
                "spec-content-guard": {"status": "passed"},
            },
            "waivers": [waiver],
            "evidence_bindings": [{
                "type": "waiver",
                "check_id": "tester-quality",
                "sha256": _digest_value(waiver),
            }],
        }
        closed = aggregate(receipts, closeout_receipt)
        self.assertEqual("complete", closed["delivery_state"])
        self.assertTrue(closed["closeout_authorized"])

        blocked_receipts = json.loads(json.dumps(receipts))
        blocked_receipts[0]["decision"] = "blocked"
        blocked_receipts[0]["blockers"] = ["component blocker"]
        blocked_receipts[0]["changed_outputs"] = []
        blocked = aggregate(blocked_receipts, closeout_receipt)
        self.assertEqual("blocked", blocked["delivery_state"])
        self.assertFalse(blocked["closeout_authorized"])

        missing_waiver = json.loads(json.dumps(closeout_receipt))
        missing_waiver["waivers"] = []
        missing_waiver["evidence_bindings"] = []
        invalid = aggregate(receipts, missing_waiver)
        self.assertEqual("invalid", invalid["delivery_state"])
        self.assertFalse(invalid["closeout_authorized"])

        root_skill = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("pomaster maintain", root_skill)
        self.assertIn("trellis-update-spec", root_skill)
        self.assertIn("trellis-finish-work", root_skill)

    def test_blocked_receipt_requires_evidence_and_blocks_aggregate(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            receipts.append(
                {
                    "schema_version": 1,
                    "task_id": "07-15-consumer-smoke",
                    "review_range": "base..head",
                    "component_id": component_id,
                    "load_state": "loaded" if component_id == "what-frontend-coding-should-do" else "not_applicable",
                    "decision": "blocked" if component_id == "what-frontend-coding-should-do" else None,
                    "reviewed_paths": [],
                    "affected_stable_ids": [],
                    "changed_outputs": [],
                    "validations": [],
                    "evidence": [],
                    "reason": "smoke",
                    "blockers": [],
                }
            )
        result = aggregate(receipts)
        self.assertFalse(result["ok"])
        self.assertFalse(result["execution_ok"])
        self.assertFalse(result["committed"])
        self.assertEqual("invalid", result["delivery_state"])
        self.assertTrue(result["summary"].startswith("本轮未完成"))
        self.assertTrue(result["blocked"])
        self.assertTrue(any("blocked requires blockers" in error for error in result["errors"]), result)

    def test_aggregate_rejects_mixed_task_or_review_and_separates_blocked_delivery(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            receipts.append({
                "schema_version": 1,
                "task_id": "TASK-A",
                "review_range": "base..head",
                "component_id": component_id,
                "load_state": "loaded",
                "decision": "already_current",
                "reviewed_paths": [],
                "affected_stable_ids": [],
                "changed_outputs": [],
                "validations": [],
                "evidence": [],
                "reason": "same review",
                "blockers": [],
            })
        receipts[-1]["task_id"] = "TASK-B"
        mixed = aggregate(receipts)
        self.assertFalse(mixed["execution_ok"])
        self.assertFalse(mixed["committed"])
        self.assertEqual("invalid", mixed["delivery_state"])
        self.assertTrue(any("mixed task_id" in error for error in mixed["errors"]), mixed)

        receipts[-1]["task_id"] = "TASK-A"
        receipts[-1]["decision"] = "blocked"
        receipts[-1]["blockers"] = ["missing backend approval"]
        blocked = aggregate(receipts)
        self.assertTrue(blocked["execution_ok"])
        self.assertFalse(blocked["committed"])
        self.assertEqual("blocked", blocked["delivery_state"])
        self.assertTrue(blocked["summary"].startswith("本轮未完成"))

    def test_backend_lane_uses_loaded_provider_and_lifecycle_receipts(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            loaded = component_id in {
                "backend-hard-spec",
                "what-backend-coding-should-do",
            }
            receipts.append({
                "schema_version": 1,
                "task_id": "TASK-BACKEND",
                "review_range": "base..head",
                "component_id": component_id,
                "load_state": "loaded" if loaded else "not_applicable",
                "decision": "already_current" if loaded else None,
                "reviewed_paths": [".trellis/spec/backend"] if component_id == "backend-hard-spec" else [],
                "affected_stable_ids": [],
                "changed_outputs": [],
                "validations": ["backend-current"] if loaded else [],
                "evidence": [],
                "reason": "backend lifecycle review",
                "blockers": [],
            })

        result = aggregate(receipts)

        self.assertTrue(result["ok"], result)
        by_id = {item["component_id"]: item for item in result["components"]}
        self.assertEqual("loaded", by_id["backend-hard-spec"]["load_state"])
        self.assertEqual("loaded", by_id["what-backend-coding-should-do"]["load_state"])
        self.assertEqual("not_applicable", by_id["frontend-hard-spec"]["load_state"])

    def test_placeholder_load_state_is_rejected_after_backend_activation(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            receipts.append({
                "schema_version": 1,
                "task_id": "TASK-BACKEND",
                "review_range": "base..head",
                "component_id": component_id,
                "load_state": "placeholder" if component_id == "backend-hard-spec" else "not_applicable",
                "decision": None,
                "reviewed_paths": [],
                "affected_stable_ids": [],
                "changed_outputs": [],
                "validations": [],
                "evidence": [],
                "reason": "activation regression",
                "blockers": [],
            })

        result = aggregate(receipts)

        self.assertFalse(result["execution_ok"])
        self.assertTrue(
            any("backend-hard-spec: invalid load_state" in error for error in result["errors"]),
            result,
        )

    def test_event_receipts_require_layered_hashes_and_unique_output_ownership(self) -> None:
        receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            receipts.append({
                "schema_version": 1,
                "task_id": "TASK-EVENT",
                "review_range": "base..head",
                "component_id": component_id,
                "load_state": "not_applicable",
                "decision": None,
                "reviewed_paths": [],
                "affected_stable_ids": [],
                "changed_outputs": [],
                "validations": [],
                "evidence": [],
                "reason": "event aggregation",
                "blockers": [],
            })
        receipts[-1].update({
            "load_state": "loaded",
            "decision": "changed",
            "event_id": "ME-" + "A" * 32,
            "event_ref": "outputs/backend/maintenance-events/event.yaml",
            "event_sha256": "b" * 64,
            "hashes": {
                "authority_sha256": "c" * 64,
                "facts_sha256": "d" * 64,
                "artifact_sha256": "e" * 64,
                "provenance_sha256": "f" * 64,
            },
            "changed_outputs": ["outputs/backend/current.yaml"],
        })
        current = aggregate(receipts)
        self.assertTrue(current["execution_ok"], current)
        self.assertFalse(current["committed"], current)

        receipts[-1]["hashes"]["facts_sha256"] = "not-a-hash"
        invalid = aggregate(receipts)
        self.assertFalse(invalid["execution_ok"], invalid)
        self.assertTrue(any("facts_sha256" in error for error in invalid["errors"]), invalid)

        receipts[-1]["hashes"]["facts_sha256"] = "d" * 64
        receipts[-2].update({
            "load_state": "loaded",
            "decision": "changed",
            "changed_outputs": ["outputs/backend/current.yaml"],
        })
        collision = aggregate(receipts)
        self.assertFalse(collision["execution_ok"], collision)
        self.assertTrue(any("output ownership conflict" in error for error in collision["errors"]), collision)


class MaintenanceErrorContractTests(unittest.TestCase):
    """Every reachable raise site must yield the stable five-code contract.

    A missing keyword-only argument makes the site raise ``TypeError`` instead,
    which still fails closed but is not programmatically handleable.  These
    tests drive the real raise sites, not a hand-built ``MaintenanceError``.
    """

    MaintenanceError = _POMASTER_MODULE.MaintenanceError

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _assert_contract(
        self,
        error: object,
        *,
        code: str,
        hash_type: str,
        conflict_object: str,
    ) -> dict[str, object]:
        self.assertIsInstance(error, self.MaintenanceError)
        assert isinstance(error, self.MaintenanceError)
        value = error.as_dict()
        self.assertEqual(code, value["code"])
        self.assertEqual(hash_type, value["hash_type"])
        self.assertEqual(conflict_object, value["conflict_object"])
        self.assertIsInstance(value["retryable"], bool)
        self.assertTrue(str(value["recovery_action"]).strip())
        return value

    def test_unreadable_frontend_artifact_json_reports_the_stable_contract(self) -> None:
        relative = "outputs/frontend/20_verified/00_verification-snapshot.yaml"
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._semantic_frontend_artifact_binding(
                self.root, relative, {relative: b"{ not json\n"}
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="artifact_sha256",
            conflict_object=relative,
        )
        self.assertIn("JSON-compatible", str(value["expected"]))
        self.assertIn("line 1", str(value["actual"]))

    def test_non_utf8_frontend_markdown_artifact_reports_the_stable_contract(self) -> None:
        relative = ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._semantic_frontend_artifact_binding(
                self.root, relative, {relative: b"\xff\xfe not utf-8"}
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="artifact_sha256",
            conflict_object=relative,
        )
        self.assertIn("UTF-8", str(value["expected"]))
        self.assertIn("utf-8", str(value["actual"]))

    def test_unreadable_frontend_fact_reports_the_stable_contract(self) -> None:
        relative = "outputs/frontend/20_verified/01_code-anatomy.yaml"
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._semantic_frontend_fact_binding(
                self.root, relative, {relative: b"{ not json\n"}
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object=relative,
        )
        self.assertIn("JSON-compatible", str(value["expected"]))
        self.assertIn("line 1", str(value["actual"]))

    def test_non_object_frontend_fact_root_reports_both_sides(self) -> None:
        relative = "outputs/frontend/20_verified/01_code-anatomy.yaml"
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._semantic_frontend_fact_binding(
                self.root, relative, {relative: b"[]\n"}
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object=relative,
        )
        # The observed root type is in scope at the raise site, so both sides of
        # the comparison must be real values rather than None.
        self.assertEqual("object", value["expected"])
        self.assertEqual("list", value["actual"])

    def test_missing_project_evidence_file_reports_the_stable_contract(self) -> None:
        requested = Path("frontend-verification-evidence.json")
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._load_project_evidence(
                self.root, requested, "frontend verification evidence"
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object=str(requested),
        )
        self.assertIn("project-local", str(value["expected"]))
        self.assertTrue(str(value["actual"]).strip())

    def test_unreadable_project_evidence_reports_the_stable_contract(self) -> None:
        requested = self.root / "frontend-content-evidence.json"
        requested.write_bytes(b"{ not json\n")
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._load_project_evidence(
                self.root, requested, "frontend content truth evidence"
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object="frontend-content-evidence.json",
        )
        self.assertIn("JSON-compatible", str(value["expected"]))
        self.assertIn("line 1", str(value["actual"]))

    def test_non_object_project_evidence_root_reports_both_sides(self) -> None:
        requested = self.root / "frontend-content-evidence.json"
        requested.write_bytes(b"[]\n")
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._load_project_evidence(
                self.root, requested, "frontend content truth evidence"
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object="frontend-content-evidence.json",
        )
        self.assertEqual("object", value["expected"])
        self.assertEqual("list", value["actual"])

    @staticmethod
    def _reusable_sidecars(*, verification_snapshot: object) -> dict[str, dict]:
        def record(identity: str) -> dict:
            value = {
                "id": identity,
                "file_path": "src/App.tsx",
                "file_sha256": "a" * 64,
                "evidence_state": "verified",
            }
            if verification_snapshot is not None:
                value["verification_snapshot"] = verification_snapshot
            return value

        return {
            "01_code-anatomy.yaml": {
                "coordinates": [record("CODE-APP")],
                "routes": [record("ROUTE-ORDERS")],
            },
            "02_runtime-build-map.yaml": {"entries": [record("RUNTIME-BUILD")]},
            "03_api-integration-map.yaml": {"operations": [record("API-ORDERS")]},
            "04_test-acceptance-map.yaml": {"acceptances": [record("TEST-ORDERS")]},
        }

    def test_reusable_evidence_without_a_verification_snapshot_reports_both_sides(self) -> None:
        sidecars = self._reusable_sidecars(verification_snapshot=None)
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._reusable_frontend_evidence(
                sidecars,
                self._reusable_sidecars(verification_snapshot=None),
                task_id="TASK-CONTRACT",
                review_range="base..head",
                verified_at="2026-08-12T10:00:00+08:00",
            )
        value = self._assert_contract(
            captured.exception,
            code="MAINTAIN_EVIDENCE_DRIFT",
            hash_type="facts_sha256",
            conflict_object="CODE-APP",
        )
        self.assertEqual("verification_snapshot object", value["expected"])
        self.assertEqual("NoneType", value["actual"])

    def test_reusable_evidence_with_a_wrongly_typed_snapshot_names_the_observed_type(self) -> None:
        with self.assertRaises(self.MaintenanceError) as captured:
            _POMASTER_MODULE._reusable_frontend_evidence(
                self._reusable_sidecars(verification_snapshot=["EVIDENCE-APP"]),
                self._reusable_sidecars(verification_snapshot=["EVIDENCE-APP"]),
                task_id="TASK-CONTRACT",
                review_range="base..head",
                verified_at="2026-08-12T10:00:00+08:00",
            )
        self.assertEqual("list", captured.exception.as_dict()["actual"])

    def test_every_maintenance_error_construction_passes_the_full_contract(self) -> None:
        """AST guard: no raise site may omit a required keyword-only field.

        The original ten-site defect survived because nothing checked the
        construction shape; only execution did, and eight of the ten sites had
        no test reaching them.
        """

        import ast

        required = {
            "hash_type", "conflict_object", "expected", "actual",
            "retryable", "recovery_action",
        }
        codes = MAINTENANCE_ERROR_CODES
        sources = sorted(
            path
            for path in PACKAGE_ROOT.rglob("*.py")
            if "__pycache__" not in path.parts
        )
        self.assertTrue(sources)
        incomplete: list[str] = []
        unknown_codes: list[str] = []
        constructions = 0
        for path in sources:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                function = node.func
                name = (
                    function.id if isinstance(function, ast.Name)
                    else function.attr if isinstance(function, ast.Attribute)
                    else None
                )
                if name != "MaintenanceError":
                    continue
                constructions += 1
                location = f"{path.relative_to(PACKAGE_ROOT).as_posix()}:{node.lineno}"
                keywords = {keyword.arg: keyword.value for keyword in node.keywords}
                missing = sorted(required - set(keywords))
                if missing:
                    incomplete.append(f"{location} missing {missing}")
                # `code` is positional at every current site; accept the keyword
                # form too so the guard itself has no blind spot.
                code_node = node.args[0] if node.args else keywords.get("code")
                if isinstance(code_node, ast.Constant) and code_node.value not in codes:
                    unknown_codes.append(f"{location} code={code_node.value!r}")
        self.assertEqual([], incomplete)
        self.assertEqual([], unknown_codes)
        # Guard the guard: a scan that finds nothing must not look like a pass.
        self.assertGreaterEqual(constructions, 60, constructions)


if __name__ == "__main__":
    unittest.main()
