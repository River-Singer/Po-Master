"""Contract tests for the governance concept ledger (PRD §1.7).

Pins the budget ceiling, the 32-entry accounting, the required fields, and the
PR-1 delivery statuses (five states + L0-L4 delivered, everything else planned).
"""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
LEDGER_PATH = PACKAGE_ROOT / "references" / "governance-concept-ledger.yaml"


class GovernanceConceptLedgerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ledger = yaml.safe_load(LEDGER_PATH.read_text(encoding="utf-8"))

    def test_schema_and_budget_limit(self) -> None:
        self.assertEqual("governance-concept-ledger", self.ledger["document_type"])
        self.assertEqual(1, self.ledger["schema_version"])
        self.assertEqual(32, self.ledger["budget_limit"])

    def test_accounting_totals_hit_the_budget_exactly(self) -> None:
        concepts = self.ledger["concepts"]
        total = sum(int(concept["count"]) for concept in concepts)
        self.assertEqual(32, total, "PRD §1.7 fixes the named-concept total at 32")
        self.assertLessEqual(total, self.ledger["budget_limit"])

    def test_entries_carry_required_fields(self) -> None:
        for concept in self.ledger["concepts"]:
            for field in ("name", "count", "introduced_by_pr", "status"):
                self.assertIn(field, concept, concept.get("name"))
            self.assertIn(concept["status"], {"planned", "delivered"}, concept["name"])
            self.assertGreaterEqual(int(concept["count"]), 1, concept["name"])

    def test_pr1_marks_five_states_and_tiers_delivered(self) -> None:
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        delivered = [name for name, concept in by_name.items() if concept["status"] == "delivered"]
        self.assertEqual(2, len(delivered), "PR-1 delivers exactly the five-state vocabulary and L0-L4 tiers")
        self.assertTrue(any("五态判定词汇" in name for name in delivered))
        self.assertTrue(any("L0-L4" in name for name in delivered))
        for name, concept in by_name.items():
            if concept["status"] != "delivered":
                self.assertEqual("planned", concept["status"], name)

    def test_two_pr_review_rule_present(self) -> None:
        rule = str(self.ledger["rule"])
        self.assertIn("连续两个 PR", rule)
        self.assertIn("设计复审", rule)


if __name__ == "__main__":
    unittest.main()
