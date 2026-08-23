"""Contract tests for the F3/F4 architecture-baseline schemas (PR-2).

Pins the structural contract of authority-map.schema.json and
stack-baseline.schema.json: document identities, lane enum alignment with
pomaster.py, the 12-word fact_type vocabulary, the architecture-object state
specialization (6 states, REJECTED absent), and the conditional requirement
that baseline-holding entries carry assumptions + revisit_triggers.
"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = PACKAGE_ROOT / "components/what-architect-should-do/references/schemas"
AUTHORITY_MAP_SCHEMA = SCHEMA_DIR / "authority-map.schema.json"
STACK_BASELINE_SCHEMA = SCHEMA_DIR / "stack-baseline.schema.json"
VALIDATOR = PACKAGE_ROOT / "components/what-architect-should-do/scripts/validate_architecture_baseline.py"

LANES = ["frontend", "backend", "bp", "architect", "designer", "documenter"]
KNOWN_FACT_TYPES = [
    "api_contract",
    "business_fields",
    "business_rules",
    "frontend_technology",
    "backend_technology",
    "technology_selection",
    "component_identity",
    "visual_tokens",
    "architecture_baseline",
    "state_model",
    "permission_model",
    "error_model",
]
STACK_STATUSES = ["PROPOSED", "CURRENT", "CHALLENGED", "MIGRATING", "DEPRECATED", "RETIRED"]


def _load_validator_module():
    spec = importlib.util.spec_from_file_location("validate_architecture_baseline", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AuthorityMapSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(AUTHORITY_MAP_SCHEMA.read_text(encoding="utf-8"))

    def test_schema_identity(self) -> None:
        self.assertEqual("https://json-schema.org/draft/2020-12/schema", self.schema["$schema"])
        self.assertEqual("https://pomaster.local/schemas/authority-map.schema.json", self.schema["$id"])
        self.assertEqual("authority-map", self.schema["properties"]["document_type"]["const"])
        self.assertEqual(1, self.schema["properties"]["schema_version"]["const"])
        self.assertIn("fact_types", self.schema["required"])

    def test_owner_lane_enum_matches_pomaster_lanes(self) -> None:
        self.assertEqual(LANES, self.schema["$defs"]["owner_lane"]["enum"])

    def test_fact_type_row_contract(self) -> None:
        row = self.schema["$defs"]["fact_type"]
        self.assertEqual(["fact_type", "owner_lane", "source_pattern"], row["required"])
        # Machine-enforced format (repo policy: only pattern/format are hard
        # jsonschema errors), open membership - vocabulary grows via controlled
        # schema revision.
        self.assertEqual("^[a-z][a-z0-9]*(_[a-z0-9]+)*$", row["properties"]["fact_type"]["pattern"])
        self.assertEqual(1, row["properties"]["source_pattern"]["minLength"])

    def test_fact_type_vocabulary_documented_and_validator_pinned(self) -> None:
        description = self.schema["$defs"]["fact_type"]["properties"]["fact_type"]["description"]
        for fact_type in KNOWN_FACT_TYPES:
            self.assertIn(fact_type, description)
        module = _load_validator_module()
        self.assertEqual(tuple(KNOWN_FACT_TYPES), module.KNOWN_FACT_TYPES)
        # Membership is intentionally OPEN (vocabulary grows via controlled
        # schema revision): the open-membership behaviour itself is proven in
        # test_validate_architecture_baseline.py (unknown word with valid shape
        # is accepted; proposals referencing ungoverned words fail closed).


class StackBaselineSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(STACK_BASELINE_SCHEMA.read_text(encoding="utf-8"))

    def test_schema_identity(self) -> None:
        self.assertEqual("https://json-schema.org/draft/2020-12/schema", self.schema["$schema"])
        self.assertEqual("https://pomaster.local/schemas/stack-baseline.schema.json", self.schema["$id"])
        self.assertEqual("stack-baseline", self.schema["properties"]["document_type"]["const"])
        self.assertEqual(1, self.schema["properties"]["schema_version"]["const"])
        self.assertIn("entries", self.schema["required"])

    def test_status_is_the_architecture_object_specialization(self) -> None:
        status = self.schema["$defs"]["status"]
        self.assertEqual(STACK_STATUSES, status["enum"])
        # REJECTED is an ACR-process state and must never appear on entries.
        self.assertNotIn("REJECTED", status["enum"])
        # The transition rules text pins the validator contract.
        self.assertIn("PROPOSED", status["description"])
        self.assertIn("RETIRED", status["description"])
        self.assertIn("supersedes", status["description"])

    def test_owner_lane_enum_matches_pomaster_lanes(self) -> None:
        self.assertEqual(LANES, self.schema["$defs"]["owner_lane"]["enum"])

    def test_entry_contract_fields(self) -> None:
        entry = self.schema["$defs"]["entry"]
        self.assertEqual(
            ["capability_id", "technology", "owner_lane", "status"],
            entry["required"],
        )
        for optional in ("version_constraint", "assumptions", "revisit_triggers", "introduced_by", "supersedes"):
            self.assertIn(optional, entry["properties"], optional)

    def test_baseline_holding_entries_require_failure_conditions(self) -> None:
        """CURRENT/CHALLENGED/MIGRATING entries must carry assumptions + revisit_triggers."""
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - requirements.txt pins jsonschema
            self.skipTest("jsonschema not installed")
        validator = jsonschema.Draft202012Validator(self.schema)
        base = {
            "document_type": "stack-baseline",
            "schema_version": 1,
            "entries": [],
        }
        for status in ("CURRENT", "CHALLENGED", "MIGRATING"):
            document = dict(base)
            document["entries"] = [{
                "capability_id": "DATA.EDITABLE_GRID",
                "technology": "ag-grid",
                "owner_lane": "architect",
                "status": status,
            }]
            errors = list(validator.iter_errors(document))
            self.assertTrue(
                any("required" in str(error.validator) for error in errors),
                f"{status} entry without assumptions/revisit_triggers must fail the schema's if/then",
            )
            document["entries"][0]["assumptions"] = ["enterprise-virtualization-required"]
            document["entries"][0]["revisit_triggers"] = ["licensing-unacceptable"]
            self.assertEqual([], list(validator.iter_errors(document)), status)
        # PROPOSED / DEPRECATED / RETIRED entries are exempt (not baseline-holding).
        for status in ("PROPOSED", "DEPRECATED", "RETIRED"):
            document = dict(base)
            document["entries"] = [{
                "capability_id": "DATA.EDITABLE_GRID",
                "technology": "ag-grid",
                "owner_lane": "architect",
                "status": status,
            }]
            self.assertEqual([], list(validator.iter_errors(document)), status)


if __name__ == "__main__":
    unittest.main()
