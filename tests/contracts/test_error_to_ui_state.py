"""Contract tests for the error-to-ui-state mapping chain (Phase 5).

Verifies the full error mapping schema and its registration in document-contracts.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"


class ErrorToUiStateSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "error-to-ui-state.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_mappings_are_required(self) -> None:
        self.assertIn("mappings", self.schema["required"])

    def test_mapping_requires_id_backend_code_frontend_error_type_ui_state(self) -> None:
        required = set(self.schema["$defs"]["error-mapping"]["required"])
        self.assertEqual(required, {"id", "backend_code", "frontend_error_type", "ui_state"})

    def test_mapping_id_pattern(self) -> None:
        import re
        pattern = self.schema["$defs"]["error-mapping"]["properties"]["id"]["pattern"]
        self.assertIsNotNone(re.match(pattern, "ERR.VALIDATION_FAILED"))
        self.assertIsNotNone(re.match(pattern, "ERR.AUTH.INVALID_CREDENTIALS"))
        self.assertIsNone(re.match(pattern, "err.lowercase"))

    def test_user_message_ref_present(self) -> None:
        props = self.schema["$defs"]["error-mapping"]["properties"]
        self.assertIn("user_message_ref", props)

    def test_refresh_session_boolean_present(self) -> None:
        props = self.schema["$defs"]["error-mapping"]["properties"]
        self.assertIn("refresh_session", props)
        self.assertEqual(props["refresh_session"]["type"], "boolean")

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("error-to-ui-state", self.contracts["document_types"])


if __name__ == "__main__":
    unittest.main()
