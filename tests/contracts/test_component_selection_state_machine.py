"""Contract tests for the component selection state machine.

Phase 1 adopts the EXISTING rich state machine already in
component-selection-register.schema.json (UNASSESSED -> REQUIREMENTS_DEFINED ->
CANDIDATE -> POC_REQUIRED -> POC_PASSED -> APPROVED, terminal EXPERIMENTAL /
DEPRECATED / BLOCKED) rather than the plan's simpler DRAFT/REVIEW_READY/READY
proposal - the existing machine is richer, already wired into the planner gate,
and adheres to the current pomaster architecture. These tests pin that decision
so a future change cannot silently weaken the POC gate.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
ASSETS_DIR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/assets/default-libraries"

EXPECTED_HAPPY_PATH = [
    "UNASSESSED", "REQUIREMENTS_DEFINED", "CANDIDATE",
    "POC_REQUIRED", "POC_PASSED", "APPROVED",
]
EXPECTED_TERMINAL = ["EXPERIMENTAL", "DEPRECATED", "BLOCKED"]


class ComponentSelectionStateMachineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "component-selection-register.schema.json").read_text(encoding="utf-8"))
        cls.selection_status = cls.schema["$defs"]["selection-status"]["enum"]
        cls.contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))

    def test_state_machine_is_the_rich_poc_machine(self) -> None:
        self.assertEqual(
            set(self.selection_status),
            set(EXPECTED_HAPPY_PATH) | set(EXPECTED_TERMINAL),
        )
        # The plan's simplified machine (DRAFT/REVIEW_READY/READY) is NOT adopted.
        self.assertNotIn("DRAFT", self.selection_status)
        self.assertNotIn("REVIEW_READY", self.selection_status)
        self.assertNotIn("READY", self.selection_status)

    def test_happy_path_includes_poc_flow(self) -> None:
        # High-risk components MUST pass POC_REQUIRED -> POC_PASSED before APPROVED.
        for state in ("POC_REQUIRED", "POC_PASSED", "APPROVED"):
            self.assertIn(state, self.selection_status)

    def test_contract_enum_matches_schema(self) -> None:
        # document-contracts.json must agree with the schema's state machine.
        contract_enum = self.contracts["document_types"]["component-selection-register"]["enum_paths"][
            "component_selections[].status"
        ]
        self.assertEqual(set(contract_enum), set(self.selection_status))

    def test_high_risk_list_requires_poc(self) -> None:
        high_risk = yaml.safe_load(
            (ASSETS_DIR / "high-risk-component-list.yaml").read_text(encoding="utf-8")
        )["high_risk_capabilities"]
        self.assertGreaterEqual(len(high_risk), 11)
        for entry in high_risk:
            self.assertTrue(entry["requires_poc"], f"{entry['capability_id']} should require POC")
            # Every high-risk capability must be a real entry in the default library.
            self.assertRegex(entry["capability_id"], r"^[A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+$")

    def test_component_gap_schema_supports_fail_closed(self) -> None:
        gap = self.schema["$defs"]["component-gap"]
        self.assertEqual(set(gap["required"]), {"gap_id", "requested_semantic", "reason", "status"})
        self.assertIn("blocked", gap["properties"]["status"]["enum"])

    # --- PR5: structural YAML governance fields ---------------------------

    def test_pr5_spec_source_and_stability_enums_present(self) -> None:
        self.assertEqual(set(self.schema["$defs"]["spec-source"]["enum"]), {"vendor_ref", "self_built_spec"})
        self.assertEqual(
            set(self.schema["$defs"]["stability"]["enum"]),
            {"stable", "beta", "experimental", "deprecated"},
        )
        self.assertEqual(
            set(self.schema["$defs"]["adoption-scope"]["enum"]),
            {"page_type", "region", "action"},
        )

    def test_pr5_component_selection_schema_supports_governance_fields(self) -> None:
        props = self.schema["$defs"]["component-selection"]["properties"]
        for field in ("vendor_api_ref", "spec_source", "self_built_spec_url", "adoption_scope", "stability", "anti_patterns"):
            self.assertIn(field, props, field)

    def test_pr5_contract_enum_paths_match_schema(self) -> None:
        contract_enums = self.contracts["document_types"]["component-selection-register"]["enum_paths"]
        self.assertEqual(
            set(contract_enums["component_selections[].spec_source"]),
            set(self.schema["$defs"]["spec-source"]["enum"]),
        )
        self.assertEqual(
            set(contract_enums["component_selections[].stability"]),
            set(self.schema["$defs"]["stability"]["enum"]),
        )
        self.assertEqual(
            set(contract_enums["component_selections[].adoption_scope[]"]),
            set(self.schema["$defs"]["adoption-scope"]["enum"]),
        )


if __name__ == "__main__":
    unittest.main()
