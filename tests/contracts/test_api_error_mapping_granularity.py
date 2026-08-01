"""Contract tests for API error mapping granularity (Phase 5).

Verifies that api-error-mapping.schema.json exposes the full granular UI-state
enum needed by the error-to-ui-state chain.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"

_GRANULAR_STATES = {
    "invalid-credentials", "unauthenticated", "forbidden", "not-found", "deleted",
    "validation-error", "partial-success", "stale-version", "locked", "rate-limited",
    "offline", "timeout", "service-unavailable", "origin-rejected", "session-expired",
}


class ApiErrorMappingGranularityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "api-error-mapping.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_granular_ui_states_present(self) -> None:
        states = set(self.schema["$defs"]["ui-state"]["enum"])
        self.assertTrue(_GRANULAR_STATES.issubset(states))

    def test_error_mapping_requires_error_code_and_ui_state(self) -> None:
        required = set(self.schema["$defs"]["error-mapping"]["required"])
        self.assertEqual(required, {"error_code", "ui_state"})

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("api-error-mapping", self.contracts["document_types"])
        states = set(self.contracts["document_types"]["api-error-mapping"]["enum_paths"]["mappings[].ui_state"])
        self.assertTrue(_GRANULAR_STATES.issubset(states))


if __name__ == "__main__":
    unittest.main()
