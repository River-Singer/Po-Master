"""Contract tests for API requirement aggregation (Phase 5).

Verifies that api-requirement-registry.schema.json supports the 8-class
classification and the extended traceability/aggregation fields.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"

_CANONICAL_CLASSES = {
    "QUERY", "COMMAND", "AUTH", "SESSION_REFRESH",
    "FILE_UPLOAD", "FILE_DOWNLOAD", "ASYNC_JOB", "STREAM",
}


class ApiRequirementAggregationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "api-requirement-registry.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_classification_enum_is_eight_classes(self) -> None:
        classes = set(self.schema["$defs"]["request-class"]["enum"])
        self.assertEqual(classes, _CANONICAL_CLASSES)

    def test_legacy_type_enum_preserved(self) -> None:
        types = set(self.schema["$defs"]["requirement-type"]["enum"])
        self.assertTrue({"query", "command", "async_task", "file", "realtime"}.issubset(types))

    def test_aggregation_fields_present(self) -> None:
        props = self.schema["$defs"]["api-requirement"]["properties"]
        for field in ("capability_id", "aggregation_key", "demanded_by_screens",
                      "demanded_by_actions", "consistency_boundary", "permission_boundary",
                      "performance_budget", "command_payload", "success_effect", "traceability"):
            self.assertIn(field, props)

    def test_expected_errors_field_present(self) -> None:
        props = self.schema["$defs"]["api-requirement"]["properties"]
        self.assertIn("expected_errors", props)

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("api-requirement-registry", self.contracts["document_types"])
        enum = set(self.contracts["document_types"]["api-requirement-registry"]["enum_paths"]["requirements[].classification"])
        self.assertEqual(enum, _CANONICAL_CLASSES)


if __name__ == "__main__":
    unittest.main()
