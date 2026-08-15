from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
VALIDATOR_PATH = COMPONENT / "scripts/validate_frontend_delivery.py"
SPEC = importlib.util.spec_from_file_location("frontend_delivery_validator", VALIDATOR_PATH)
assert SPEC and SPEC.loader
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)
from frontend_backend_contract import (  # noqa: E402
    ContractModelError,
    canonical_bytes,
    load_object,
)


class FrontendDeliveryV3ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.index = json.loads((SCHEMA_ROOT / "contract-index.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        cls.bundle = json.loads((SCHEMA_ROOT / "frontend-delivery.schema.json").read_text(encoding="utf-8"))

    def lifecycle(self) -> dict:
        return {
            "schema_version": 3,
            "document_type": "frontend-lifecycle",
            "blueprint_sha256": "a" * 64,
            "implementation_mode": "undecided",
            "tracks": {
                "planning": {"state": "intake"},
                "implementation": {"state": "not-started"},
                "backend_contract": {"state": "proposal-drafting"},
                "anatomy": {"state": "absent"},
            },
            "gates": {
                "P0": {"state": "passed"},
                **{f"P{number}": {"state": "pending"} for number in range(1, 8)},
            },
        }

    def test_contract_index_locks_v3_tree_and_all_document_types(self) -> None:
        errors = VALIDATOR.validate_contract_index(self.index, self.contracts, self.bundle)
        self.assertEqual([], errors)
        path_types = {item["path"]: item["document_type"] for item in self.index["machine_source_paths"]}
        self.assertEqual("frontend-lifecycle", path_types["outputs/frontend/10_planned/00_lifecycle.yaml"])
        self.assertEqual("frontend-implementation-plan", path_types["outputs/frontend/10_planned/09_implementation-plan.yaml"])
        self.assertEqual("frontend-verification-snapshot", path_types["outputs/frontend/20_verified/00_verification-snapshot.yaml"])
        self.assertEqual(
            "frontend-anatomy-sync-receipt",
            path_types["outputs/frontend/20_verified/lane-receipts/anatomy/<task-id>.yaml"],
        )
        self.assertEqual(
            "frontend-maintenance-receipt",
            path_types["outputs/frontend/20_verified/receipts/<task-id>.maintenance.yaml"],
        )

    def test_lifecycle_uses_four_orthogonal_tracks_and_all_gates(self) -> None:
        lifecycle = self.lifecycle()
        self.assertEqual([], VALIDATOR.validate_document("frontend-lifecycle", lifecycle, self.contracts))
        legacy_key = self.lifecycle()
        legacy_key["tracks"]["backend-contract"] = legacy_key["tracks"].pop("backend_contract")
        self.assertEqual([], VALIDATOR.validate_document("frontend-lifecycle", legacy_key, self.contracts))

        authorized = self.lifecycle()
        authorized["implementation_mode"] = "contract-first-parallel"
        authorized["tracks"]["planning"]["state"] = "implementation-authorized"
        authorized["tracks"]["backend_contract"]["state"] = "proposal-synced"
        authorized["implementation_authorization"] = {
            "state": "authorized",
            "task_id": "TASK-ORDER-1",
            "hard_spec_context": {
                "schema_version": 1,
                "document_type": "trellis-hard-spec-context-attestation",
                "task_id": "TASK-ORDER-1",
                "semantic_ids": ["universal:security-protocol"],
                "mode_semantic_ids": {
                    "implement": ["universal:security-protocol"],
                    "check": ["universal:security-protocol"],
                },
                "digest": "b" * 64,
            },
        }
        for gate in ("P0", "P1", "P2"):
            authorized["gates"][gate]["state"] = "passed"
        self.assertEqual([], VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts))

        authorized["implementation_authorization"]["hard_spec_context"]["path"] = (
            ".trellis/spec/frontend/04-security-protocol.md"
        )
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("hard_spec_context.path" in error for error in errors), errors)
        authorized["implementation_authorization"]["hard_spec_context"].pop("path")

        authorized["implementation_authorization"]["hard_spec_context"]["digest"] = "invalid"
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("hard_spec_context.digest" in error for error in errors), errors)
        authorized["implementation_authorization"]["hard_spec_context"]["digest"] = "b" * 64

        authorized["implementation_authorization"]["hard_spec_context"]["mode_semantic_ids"][
            "check"
        ] = []
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("两种模式" in error for error in errors), errors)
        authorized["implementation_authorization"]["hard_spec_context"]["mode_semantic_ids"][
            "check"
        ] = ["universal:security-protocol"]

        authorized["implementation_authorization"]["hard_spec_context"]["task_id"] = "OTHER-TASK"
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("hard_spec_context.task_id" in error for error in errors), errors)
        authorized["implementation_authorization"]["hard_spec_context"]["task_id"] = "TASK-ORDER-1"

        # 未注入空态（hard-spec 校验可选时）应合法：semantic_ids/digest/mode 全空。
        authorized["implementation_authorization"]["hard_spec_context"] = {
            "schema_version": 1,
            "document_type": "trellis-hard-spec-context-attestation",
            "task_id": "TASK-ORDER-1",
            "semantic_ids": [],
            "mode_semantic_ids": {"implement": [], "check": []},
            "digest": "",
        }
        self.assertEqual([], VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts))

        # 半空态（有 semantic_ids 但 digest 空）仍应被拒：确保放宽只针对精确空态。
        authorized["implementation_authorization"]["hard_spec_context"]["semantic_ids"] = [
            "universal:security-protocol"
        ]
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("digest" in error for error in errors), errors)

        authorized["tracks"]["backend_contract"]["state"] = "proposal-drafting"
        errors = VALIDATOR.validate_document("frontend-lifecycle", authorized, self.contracts)
        self.assertTrue(any("proposal" in error for error in errors), errors)

    def test_planned_artifacts_reject_repository_coordinates(self) -> None:
        plan = {
            "schema_version": 3,
            "document_type": "traceability-plan",
            "blueprint_sha256": "a" * 64,
            "nodes": [{"id": "TASK-ONE", "coordinate_state": "planned", "file_path": "src/page.tsx"}],
            "edges": [],
        }
        errors = VALIDATOR.validate_document("traceability-plan", plan, self.contracts)
        self.assertTrue(any("file_path" in error for error in errors), errors)
        plan["nodes"][0].pop("file_path")
        plan["nodes"][0]["coordinate_state"] = "verified"
        errors = VALIDATOR.validate_document("traceability-plan", plan, self.contracts)
        self.assertTrue(any("verified" in error for error in errors), errors)

    def test_backend_proposal_allows_null_authority_but_baseline_does_not(self) -> None:
        feature = {
            "schema_version": 3,
            "document_type": "frontend-backend-feature-source",
            "blueprint_sha256": "a" * 64,
            "feature_id": "FEATURE-ORDER",
            "capability": {
                "id": "CAPABILITY-ORDER",
                "summary": "Place an order",
                "requested_owner": "backend-api-owner",
                "business_task_ids": ["TASK-ORDER"],
                "page_scene_ids": ["SCENE-ORDER"],
                "acceptance_ids": ["ACCEPTANCE-ORDER"],
            },
            "authority_state": "proposal",
            "implementation_state": "planned",
            "transport": {
                "protocol": "http-openapi-3.1",
                "operations": [{
                    "id": "OPERATION-PLACE-ORDER",
                    "summary": "Place an order",
                    "method": "POST",
                    "path": "/orders",
                    "request_fields": [],
                    "response_fields": [],
                    "enums": [],
                    "errors": [{
                        "id": "ERROR-ORDER",
                        "code": "ORDER_FAILED",
                        "http_status": 400,
                        "meaning": "Order could not be placed",
                        "frontend_recovery": "Keep the form available",
                    }],
                    "auth": {"policy": "authenticated"},
                    "permission": {"policy": "order:create"},
                    "idempotency": {"strategy": "request key"},
                    "concurrency": {"strategy": "optimistic"},
                }],
            },
            "frontend_usage": [{
                "id": "USAGE-PLACE-ORDER",
                "operation_id": "OPERATION-PLACE-ORDER",
                "state": "planned",
                "planned_ref": "PLAN-ORDER",
            }],
            "backend_authority_ref": None,
            "integration_evidence": [],
            "drift": [],
        }
        self.assertEqual([], VALIDATOR.validate_document("frontend-backend-feature-source", feature, self.contracts))
        feature["authority_state"] = "baseline"
        errors = VALIDATOR.validate_document("frontend-backend-feature-source", feature, self.contracts)
        self.assertTrue(any("backend_authority_ref" in error for error in errors), errors)
        feature["authority_state"] = "proposal"

        duplicate_route = deepcopy(feature)
        second = deepcopy(duplicate_route["transport"]["operations"][0])
        second["id"] = "OPERATION-PLACE-ORDER-SECOND"
        duplicate_route["transport"]["operations"].append(second)
        errors = VALIDATOR.validate_document(
            "frontend-backend-feature-source", duplicate_route, self.contracts
        )
        self.assertTrue(any("duplicate method/path" in error for error in errors), errors)

        duplicate_field = deepcopy(feature)
        duplicate_field["transport"]["operations"][0]["request_fields"] = [
            {
                "id": "FIELD-ORDER-ONE", "name": "orderId", "semantic": "Order ID",
                "type": "string", "nullable": False,
            },
            {
                "id": "FIELD-ORDER-TWO", "name": "orderId", "semantic": "Order ID alias",
                "type": "string", "nullable": False,
            },
        ]
        errors = VALIDATOR.validate_document(
            "frontend-backend-feature-source", duplicate_field, self.contracts
        )
        self.assertTrue(any("duplicate transport field names" in error for error in errors), errors)

    def test_safe_yaml_and_json_have_one_canonical_value_model(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            json_path = root / "document.json"
            yaml_path = root / "document.yaml"
            json_path.write_text('{"enabled":true,"label":"yes","legacy":"012","value":12.5}\n', encoding="utf-8")
            yaml_path.write_text(
                "enabled: true\nlabel: yes\nlegacy: 012\nvalue: 12.5\n", encoding="utf-8"
            )
            self.assertEqual(load_object(json_path), load_object(yaml_path))
            self.assertEqual(canonical_bytes(load_object(json_path)), canonical_bytes(load_object(yaml_path)))
            self.assertEqual("yes", load_object(yaml_path)["label"])
            self.assertEqual("012", load_object(yaml_path)["legacy"])

            invalid_documents = {
                "duplicate.json": '{"value":1,"value":2}\n',
                "duplicate.yaml": "value: 1\nvalue: 2\n",
                "merge.yaml": "value:\n  <<: {nested: 1}\n",
                "anchor.yaml": "value: &shared 1\ncopy: *shared\n",
                "tag.yaml": "value: !!python/object:builtins.str {}\n",
                "multi.yaml": "value: 1\n---\nvalue: 2\n",
                "nan.json": '{"value":NaN}\n',
                "infinity.yaml": "value: .inf\n",
            }
            for name, payload in invalid_documents.items():
                path = root / name
                path.write_text(payload, encoding="utf-8")
                with self.subTest(name=name), self.assertRaises(ContractModelError):
                    load_object(path)

    def test_handoff_index_uses_the_shared_id_and_uniqueness_rules(self) -> None:
        index = {
            "schema_version": 3,
            "document_type": "frontend-backend-handoff-index",
            "blueprint_sha256": "a" * 64,
            "feature_ids": ["FEATURE-ORDER", "FEATURE-ORDER"],
            "source_digest": "b" * 64,
            "contract_id": "bad",
            "proposal_version": "1.0.0",
        }
        errors = VALIDATOR.validate_document(
            "frontend-backend-handoff-index", index, self.contracts
        )
        self.assertTrue(any("duplicate IDs" in error or "stable ID" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
