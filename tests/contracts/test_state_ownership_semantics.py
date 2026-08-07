"""Contract tests for the state-ownership matrix (Phase 4).

Verifies the 10-class state ownership model and the extended optional fields.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"


class StateOwnershipSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "state-ownership-matrix.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_ten_categories_in_schema(self) -> None:
        categories = set(self.schema["$defs"]["state-category"]["enum"])
        self.assertEqual(
            categories,
            {"server", "editing", "ui", "form", "permission", "workflow", "async", "authentication", "route", "configuration"},
        )

    def test_owner_is_required(self) -> None:
        self.assertIn("owner", self.schema["$defs"]["state"]["required"])

    def test_optional_extended_fields_present(self) -> None:
        props = self.schema["$defs"]["state"]["properties"]
        for field in ("allowed_modifiers", "persistence", "url_sync", "cleanup_timing", "relations"):
            self.assertIn(field, props)

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("state-ownership-matrix", self.contracts["document_types"])
        categories = set(self.contracts["document_types"]["state-ownership-matrix"]["enum_paths"]["states[].category"])
        self.assertTrue({"authentication", "route", "configuration"}.issubset(categories))

    # --- PR5 structural YAML governance extensions --------------------------

    def test_pr5_extended_state_fields_present(self) -> None:
        props = self.schema["$defs"]["state"]["properties"]
        for field in ("isolation_key", "persistence_boundary", "derived_from", "max_size_estimate", "memoization_scope", "recovery_point"):
            self.assertIn(field, props, field)

    def test_pr5_state_enum_definitions_present(self) -> None:
        self.assertEqual(
            set(self.schema["$defs"]["isolation-key"]["enum"]),
            {"per_route", "per_user", "global", "per_entity"},
        )
        self.assertEqual(
            set(self.schema["$defs"]["persistence-boundary"]["enum"]),
            {"ephemeral", "session", "local", "server"},
        )
        self.assertEqual(
            set(self.schema["$defs"]["memoization-scope"]["enum"]),
            {"none", "component", "page", "global"},
        )

    def test_pr5_document_contracts_enum_paths_cover_state_fields(self) -> None:
        contract_enums = self.contracts["document_types"]["state-ownership-matrix"]["enum_paths"]
        self.assertEqual(
            set(contract_enums["states[].isolation_key"]),
            set(self.schema["$defs"]["isolation-key"]["enum"]),
        )
        self.assertEqual(
            set(contract_enums["states[].persistence_boundary"]),
            set(self.schema["$defs"]["persistence-boundary"]["enum"]),
        )
        self.assertEqual(
            set(contract_enums["states[].memoization_scope"]),
            set(self.schema["$defs"]["memoization-scope"]["enum"]),
        )


if __name__ == "__main__":
    unittest.main()
