"""Contract tests for the governance decision vocabulary registry (F1).

Pins the registry's structural contract independently of the validator:
- schema fields and the five-state enumeration with the PRD §1.1 execution pairs;
- noop_note is SATISFIED-only;
- the three mapping columns cover all five states with real vocabulary words;
- the three load-bearing receipt pairings from PRD §1.1.1;
- orthogonality lists all four maintain admission classes.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = PACKAGE_ROOT / "references" / "decision-vocabulary.yaml"

FIVE_STATES = ("SATISFIED", "GAP", "CONFLICT", "UNCERTAIN", "EVOLUTION_REQUIRED")
EXPECTED_STATE_CONTRACT = {
    "SATISFIED": {"document_mutation": "DENIED", "development": "ALLOWED"},
    "GAP": {"document_mutation": "LIMITED", "development": "BLOCKED"},
    "CONFLICT": {"document_mutation": "GOVERNANCE", "development": "BLOCKED"},
    "UNCERTAIN": {"document_mutation": "DENIED", "development": "BLOCKED"},
    "EVOLUTION_REQUIRED": {"document_mutation": "ACR-route", "development": "BLOCKED"},
}
GAP_CHECKLIST_STATUSES = {"filled", "not_filled", "na"}
RECEIPT_DECISIONS = {"changed", "already_current", "no_relevant_impact", "blocked"}
ADMISSION_CLASSES = {
    "provenance-advance", "rebind", "takeover", "legacy-baseline-observed",
    "evidence-advance", "initial-publish",
}


def _load() -> dict:
    return yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))


class DecisionVocabularyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = _load()

    def test_schema_fields(self) -> None:
        self.assertEqual("decision-vocabulary", self.registry["document_type"])
        self.assertEqual(1, self.registry["schema_version"])

    def test_five_states_complete_with_pinned_execution_pairs(self) -> None:
        states = self.registry["decision_states"]
        self.assertEqual(set(FIVE_STATES), set(states))
        for state in FIVE_STATES:
            definition = states[state]
            self.assertTrue(str(definition["meaning"]).strip(), f"{state}.meaning empty")
            expected = EXPECTED_STATE_CONTRACT[state]
            self.assertEqual(expected["document_mutation"], definition["document_mutation"], state)
            self.assertEqual(expected["development"], definition["development"], state)

    def test_noop_note_is_satisfied_only_and_required_there(self) -> None:
        states = self.registry["decision_states"]
        self.assertTrue(str(states["SATISFIED"]["noop_note"]).strip())
        for state in FIVE_STATES:
            if state != "SATISFIED":
                self.assertNotIn("noop_note", states[state], f"{state} must not carry noop_note")

    def test_mapping_columns_cover_all_five_states(self) -> None:
        mapping = self.registry["mapping"]
        for column in ("gap_checklist", "page_readiness", "maintain_receipt"):
            self.assertIn(column, mapping)
            by_state = mapping[column]["by_state"]
            self.assertEqual(set(FIVE_STATES), set(by_state), column)

    def test_mapping_values_stay_inside_real_vocabularies(self) -> None:
        mapping = self.registry["mapping"]
        self.assertEqual(GAP_CHECKLIST_STATUSES, set(mapping["gap_checklist"]["vocabulary"]))
        self.assertEqual(RECEIPT_DECISIONS, set(mapping["maintain_receipt"]["vocabulary"]))
        self.assertEqual([True, False, None], sorted(mapping["page_readiness"]["dimension_vocabulary"], key=lambda v: (v is None, v is False, v is True)))
        for column in ("gap_checklist", "page_readiness", "maintain_receipt"):
            vocab = {
                "gap_checklist": GAP_CHECKLIST_STATUSES,
                "page_readiness": {True, False, None},
                "maintain_receipt": RECEIPT_DECISIONS,
            }[column]
            for state, cell in mapping[column]["by_state"].items():
                if cell.get("no_equivalent") is True:
                    self.assertIsNone(cell["value"], f"{column}.{state} no_equivalent cell must be value: null")
                    self.assertTrue(str(cell["note"]).strip(), f"{column}.{state} no_equivalent note empty")
                else:
                    self.assertTrue(cell["values"], f"{column}.{state} mapped cell has empty values")
                    for value in cell["values"]:
                        self.assertIn(value, vocab, f"{column}.{state} value {value!r} outside real vocabulary")

    def test_receipt_pairings_match_prd_mapping_table(self) -> None:
        by_state = self.registry["mapping"]["maintain_receipt"]["by_state"]
        self.assertEqual(["already_current"], by_state["SATISFIED"]["values"])
        self.assertEqual(["changed"], by_state["GAP"]["values"])
        self.assertEqual(["blocked"], by_state["CONFLICT"]["values"])
        for state in ("UNCERTAIN", "EVOLUTION_REQUIRED"):
            self.assertTrue(by_state[state].get("no_equivalent"), state)

    def test_satisfied_is_expressible_in_every_column(self) -> None:
        for column in ("gap_checklist", "page_readiness", "maintain_receipt"):
            cell = self.registry["mapping"][column]["by_state"]["SATISFIED"]
            self.assertNotEqual(True, cell.get("no_equivalent"), column)

    def test_orthogonality_lists_all_admission_classes(self) -> None:
        orthogonality = self.registry["orthogonality"]
        self.assertTrue(str(orthogonality["statement"]).strip())
        self.assertTrue(orthogonality["merge_forbidden"])
        ids = {entry["id"] for entry in orthogonality["admission_classes"]}
        self.assertEqual(ADMISSION_CLASSES, ids)
        for point in ("five_state_decision", "maintain_admission", "receipt_decision"):
            self.assertTrue(str(orthogonality["decision_points"][point]).strip(), point)


if __name__ == "__main__":
    unittest.main()
