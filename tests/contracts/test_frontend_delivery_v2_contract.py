from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do"
SCRIPTS = COMPONENT / "scripts"
LEGACY_SCRIPTS = COMPONENT / "legacy" / "scripts"
SCHEMAS = COMPONENT / "legacy" / "references" / "schemas-v2"
FIXTURES = PACKAGE_ROOT / "tests" / "fixtures" / "frontend-delivery-v2"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(LEGACY_SCRIPTS))

from validate_frontend_delivery_v2 import (  # noqa: E402
    _load_json,
    validate_contract_index,
    validate_document,
    validate_manifest_ownership,
    validate_schema_bundle,
)


class FrontendDeliveryV2ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.index = _load_json(SCHEMAS / "contract-index.json")
        cls.contracts = _load_json(SCHEMAS / "document-contracts.json")
        cls.bundle = _load_json(SCHEMAS / "frontend-delivery-v2.schema.json")
        cls.manifest = _load_json(PACKAGE_ROOT / "manifests" / "components.lock.yaml")

    def test_contract_index_schema_profile_and_manifest_ownership_are_consistent(self) -> None:
        self.assertEqual([], validate_contract_index(self.index, self.contracts))
        self.assertEqual([], validate_manifest_ownership(self.index, self.manifest))
        self.assertEqual([], validate_schema_bundle(self.index, self.bundle, self.contracts))

    def test_schema_bundle_is_real_and_missing_definition_fails(self) -> None:
        candidate = copy.deepcopy(self.bundle)
        del candidate["$defs"]["traceability-impact-graph"]
        errors = validate_schema_bundle(self.index, candidate, self.contracts)
        self.assertTrue(any("traceability-impact-graph" in error for error in errors), errors)

    def test_all_good_fixtures_validate(self) -> None:
        fixture_types = {
            "good-blueprint-baseline.json": "blueprint-baseline",
            "good-working-status.json": "working-status",
            "good-feedback-register.json": "bp-feedback-register",
            "good-readiness-audit.json": "frontend-readiness-audit",
            "good-backend-proposal.json": "backend-capability-api-proposal",
        }
        for filename, document_type in fixture_types.items():
            with self.subTest(filename=filename):
                self.assertEqual([], validate_document(document_type, _load_json(FIXTURES / filename), self.contracts))

    def test_blueprint_without_version_is_rejected(self) -> None:
        errors = validate_document(
            "blueprint-baseline", _load_json(FIXTURES / "bad-blueprint-no-version.json"), self.contracts
        )
        self.assertTrue(any("blueprint.version" in error for error in errors), errors)

    def test_unknown_feedback_status_is_rejected(self) -> None:
        errors = validate_document(
            "bp-feedback-register", _load_json(FIXTURES / "bad-feedback-status.json"), self.contracts
        )
        self.assertTrue(any("silently-assumed" in error for error in errors), errors)

    def test_redline_exception_is_never_waivable(self) -> None:
        errors = validate_document(
            "frontend-readiness-audit", _load_json(FIXTURES / "bad-exception-redline.json"), self.contracts
        )
        self.assertTrue(any("不可豁免红线" in error for error in errors), errors)

    def test_backend_baseline_requires_backend_owner_approval(self) -> None:
        errors = validate_document(
            "backend-capability-api-proposal",
            _load_json(FIXTURES / "bad-backend-unconfirmed-baseline.json"),
            self.contracts,
        )
        self.assertTrue(any("backend baseline 缺少 owner" in error for error in errors), errors)

    def test_profile_cannot_remove_a_logical_view(self) -> None:
        candidate = copy.deepcopy(self.index)
        candidate["profiles"]["light"]["logical_delivery_views"].remove("uiux-spec")
        errors = validate_contract_index(candidate, self.contracts)
        self.assertTrue(any("删除或改变了交付语义" in error for error in errors), errors)

    def test_ownership_overlap_fixture_is_rejected(self) -> None:
        candidate = copy.deepcopy(self.index)
        candidate["ownership"] = _load_json(FIXTURES / "bad-ownership-overlap.json")
        errors = validate_contract_index(candidate, self.contracts)
        self.assertTrue(any("所有权与禁写根重叠" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
