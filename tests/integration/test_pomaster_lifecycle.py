from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from aggregate_maintenance_receipts import FIXED_COMPONENT_IDS, _digest_value, aggregate  # noqa: E402


V3_MARKERS = ["`prepare`", "`maintain`", "P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]


class PoMasterLifecycleTests(unittest.TestCase):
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
        self.assertTrue(result["committed"], result)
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
        self.assertTrue(blocked["committed"])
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


if __name__ == "__main__":
    unittest.main()
