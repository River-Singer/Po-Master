"""Contract tests for the F5 entity-registry schema (PR-4).

Pins the structural contract of entity-registry.schema.json: one unified
schema shared by the five file dimensions (D7 - components is NOT a file
dimension, it references the existing component-registry), the unified
skeleton fields, the architecture-object status enum (REJECTED excluded),
the created_via enum, the ten-question record (nine answer rows + the
REUSE/EXTEND/CONFIGURE/NEW conclusion), real Draft 2020-12 validation, and
the contract-index / document-contracts registration (five per-dimension
value files + directory path).
"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
SCHEMA_PATH = SCHEMA_ROOT / "entity-registry.schema.json"
VALIDATOR_PATH = COMPONENT / "scripts/validate_frontend_delivery.py"

FILE_DIMENSIONS = ["apis", "domains", "features", "stores", "permissions"]
LANES = ["frontend", "backend", "bp", "architect", "designer", "documenter"]
STATUSES = ["PROPOSED", "CURRENT", "CHALLENGED", "MIGRATING", "DEPRECATED", "RETIRED"]
CREATED_VIA = ["new_entity_gate", "seed", "migration"]
CONCLUSIONS = ["REUSE", "EXTEND", "CONFIGURE", "NEW"]
QUESTION_IDS = [
    "existing_search",
    "semantic_difference",
    "behavioral_difference",
    "lifecycle",
    "permission",
    "state",
    "contract",
    "why_variant_config_composition_insufficient",
    "duplication_risk",
]


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _registry_document(**overrides) -> dict:
    document = {
        "document_type": "entity-registry",
        "schema_version": 1,
        "dimension": "apis",
        "entities": [
            {
                "id": "API.ORDER.LIST",
                "name": "订单列表查询",
                "dimension": "apis",
                "owner_lane": "frontend",
                "status": "CURRENT",
                "summary": "分页查询订单列表（含筛选与排序）",
                "created_via": "new_entity_gate",
                "ten_question_record": {
                    "answers": [
                        {"question": "existing_search", "answer": "搜索过，无同类"},
                        {"question": "semantic_difference", "answer": "NONE"},
                    ],
                    "conclusion": "NEW",
                },
                # dimension-specific fields are allowed (additionalProperties)
                "endpoint": "/api/orders",
                "method": "GET",
            }
        ],
    }
    document.update(overrides)
    return document


class EntityRegistrySchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - requirements.txt pins jsonschema
            raise unittest.SkipTest("jsonschema not installed")
        cls.jsonschema = jsonschema
        cls.validator = jsonschema.Draft202012Validator(cls.schema)

    def test_schema_identity(self) -> None:
        self.assertEqual("https://json-schema.org/draft/2020-12/schema", self.schema["$schema"])
        self.assertEqual(
            "https://pomaster.local/schemas/entity-registry.schema.json", self.schema["$id"]
        )
        self.assertEqual("entity-registry", self.schema["properties"]["document_type"]["const"])
        self.assertEqual(1, self.schema["properties"]["schema_version"]["const"])
        for field in ("document_type", "schema_version", "dimension", "entities"):
            self.assertIn(field, self.schema["required"], field)

    def test_file_dimensions_enum_excludes_components(self) -> None:
        """D7：统一 schema 只覆盖五个文件维度；components 引用 component-registry 不建文件。"""
        for holder in (
            self.schema["properties"]["dimension"],
            self.schema["$defs"]["entity"]["properties"]["dimension"],
        ):
            self.assertEqual(FILE_DIMENSIONS, holder["enum"])
            self.assertNotIn("components", holder["enum"])

    def test_entity_skeleton_required_fields(self) -> None:
        entity = self.schema["$defs"]["entity"]
        self.assertEqual(
            ["id", "name", "dimension", "owner_lane", "status", "summary", "created_via"],
            entity["required"],
        )
        self.assertEqual(LANES, entity["properties"]["owner_lane"]["enum"])
        self.assertEqual(STATUSES, entity["properties"]["status"]["enum"])
        self.assertNotIn("REJECTED", entity["properties"]["status"]["enum"])
        self.assertEqual(CREATED_VIA, entity["properties"]["created_via"]["enum"])
        self.assertTrue(entity.get("additionalProperties", True),
                        "维度特化字段必须放开（additionalProperties=true）")

    def test_ten_question_record_shape(self) -> None:
        record = self.schema["$defs"]["ten_question_record"]
        self.assertEqual(["answers", "conclusion"], record["required"])
        self.assertEqual(CONCLUSIONS, record["properties"]["conclusion"]["enum"])
        answer = self.schema["$defs"]["answer"]
        self.assertEqual(["question", "answer"], answer["required"])
        question = answer["properties"]["question"]["enum"]
        self.assertEqual(QUESTION_IDS, question)
        self.assertNotIn("conclusion", question, "⑩ 是 conclusion 字段，不是 answer 行")
        evidence = self.schema["$defs"]["evidence"]
        self.assertEqual(["file", "field", "value"], evidence["required"])
        self.assertFalse(evidence.get("additionalProperties", True))

    def test_valid_document_passes_draft202012(self) -> None:
        self.assertEqual([], list(self.validator.iter_errors(_registry_document())))

    def test_bad_dimension_fails(self) -> None:
        document = _registry_document(dimension="components")
        self.assertTrue(list(self.validator.iter_errors(document)))

    def test_rejected_status_fails(self) -> None:
        document = _registry_document()
        document["entities"][0]["status"] = "REJECTED"
        errors = list(self.validator.iter_errors(document))
        self.assertTrue(errors)

    def test_bad_created_via_and_conclusion_fail(self) -> None:
        document = _registry_document()
        document["entities"][0]["created_via"] = "manual"
        self.assertTrue(list(self.validator.iter_errors(document)))
        document = _registry_document()
        document["entities"][0]["ten_question_record"]["conclusion"] = "BUILD"
        self.assertTrue(list(self.validator.iter_errors(document)))

    def test_new_entity_gate_via_requires_ten_question_record(self) -> None:
        """jsonschema if/then：created_via=new_entity_gate 必带十问记录。"""
        document = _registry_document()
        del document["entities"][0]["ten_question_record"]
        errors = list(self.validator.iter_errors(document))
        self.assertTrue(
            errors and all("ten_question_record" in e.message for e in errors),
            [e.message for e in errors],
        )
        # seed/migration entries carry no gate record (legal).
        document["entities"][0]["created_via"] = "seed"
        self.assertEqual([], list(self.validator.iter_errors(document)))

    def test_registered_in_contract_index_and_document_contracts(self) -> None:
        index = json.loads((SCHEMA_ROOT / "contract-index.json").read_text(encoding="utf-8"))
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        path_types = {
            item["path"]: item["document_type"] for item in index["machine_source_paths"]
        }
        for dimension in FILE_DIMENSIONS:
            self.assertEqual(
                "entity-registry",
                path_types[f"outputs/frontend/10_planned/entity-registry/{dimension}.yaml"],
            )
        self.assertIn("outputs/frontend/10_planned/entity-registry", index["directory_paths"])
        contract = contracts["document_types"]["entity-registry"]
        self.assertEqual(1, contract["schema_version"])
        self.assertEqual(
            ["schema_version", "document_type", "dimension", "entities"],
            contract["required_paths"],
        )
        self.assertEqual(FILE_DIMENSIONS, contract["enum_paths"]["dimension"])
        self.assertEqual(STATUSES, contract["enum_paths"]["entities[].status"])
        self.assertEqual(CREATED_VIA, contract["enum_paths"]["entities[].created_via"])
        self.assertEqual(CONCLUSIONS, contract["enum_paths"]["entities[].ten_question_record.conclusion"])

    def test_validate_document_accepts_registry_without_blueprint_hash(self) -> None:
        """entity-registry 是跨任务累积的 registry，非 blueprint 绑定——validate_document
        不得要求 blueprint_sha256（与 existing-truth-report 同一豁免）。"""
        module = _load_validator()
        contracts = json.loads(
            (SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8")
        )
        document = _registry_document()
        self.assertNotIn("blueprint_sha256", document)
        errors = list(module.validate_document("entity-registry", document, contracts))
        self.assertEqual([], errors, errors)
        document["dimension"] = "components"
        errors = list(module.validate_document("entity-registry", document, contracts))
        self.assertTrue(any("dimension" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
