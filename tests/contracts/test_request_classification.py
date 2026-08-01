"""Contract tests for the 8-class request classification (Phase 5).

Verifies the canonical request classes and their machine-readable policy fields.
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


class RequestClassificationSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "request-classification.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_eight_canonical_classes_registered(self) -> None:
        classes = set(self.schema["$defs"]["request-class"]["properties"]["id"]["enum"])
        self.assertEqual(classes, _CANONICAL_CLASSES)

    def test_required_policy_fields(self) -> None:
        required = set(self.schema["$defs"]["request-class"]["required"])
        self.assertTrue(
            {"retryable", "idempotent", "max_retries", "automatic", "cancelable",
             "requires_idempotency_key", "auth_recovery"}.issubset(required),
        )

    def test_session_refresh_allows_single_flight(self) -> None:
        props = self.schema["$defs"]["request-class"]["properties"]
        self.assertIn("single_flight", props)
        self.assertEqual(props["single_flight"]["type"], "boolean")

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("request-classification", self.contracts["document_types"])
        enum = set(self.contracts["document_types"]["request-classification"]["enum_paths"]["classes[].id"])
        self.assertEqual(enum, _CANONICAL_CLASSES)


if __name__ == "__main__":
    unittest.main()
