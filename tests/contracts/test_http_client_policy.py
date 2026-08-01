"""Contract tests for the HTTP client policy (Phase 5).

Verifies authClient/appClient separation and policy schema shape.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"


class HttpClientPolicySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "http-client-policy.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_clients_are_required(self) -> None:
        self.assertIn("clients", self.schema["required"])

    def test_client_schema_allows_recovery_policy(self) -> None:
        props = self.schema["$defs"]["client"]["properties"]
        self.assertIn("recovery", props)
        recovery_props = props["recovery"]["properties"]
        for field in ("401_policy", "403_policy", "single_flight_refresh",
                      "excluded_from_business_recovery", "max_replay_per_request"):
            self.assertIn(field, recovery_props)

    def test_global_policy_allows_abort_controller(self) -> None:
        props = self.schema["$defs"]["global-policy"]["properties"]
        self.assertIn("abort_controller", props)
        self.assertEqual(set(props["abort_controller"]["enum"]), {"required", "optional", "none"})

    def test_registered_in_document_contracts(self) -> None:
        self.assertIn("http-client-policy", self.contracts["document_types"])


if __name__ == "__main__":
    unittest.main()
