"""Contract tests for the governance concept ledger (PRD §1.7).

Pins the budget ceiling, the 32-entry accounting, the required fields, and the
PR-1..PR-9 delivery statuses (five states + L0-L4 + Authority Map +
stack-baseline + assumptions/revisit_triggers schema fields + NO-OP receipt
persistence + existing-truth report + Mutation Permit + Deviation Permit + ACR
+ Surface 类型 + 分母对账 + entity-registry + Gate pipeline + maintain-decision
projection + Architecture Challenge + verify checkpoint delivered; Code
Mutation Permit and the unified state machine row stay planned).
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

    def test_delivered_set_matches_pr1_through_pr9(self) -> None:
        """PR-1 delivers 五态 + L0-L4; PR-2 additionally delivers Authority Map,
        stack-baseline and the assumptions/revisit_triggers schema fields;
        PR-3 additionally delivers NO-OP (persisted receipt), the existing-truth
        report and Mutation Permit; PR-8a additionally delivers Surface 类型 and
        分母对账 (delivered count 8 -> 10). PR-4 additionally delivers
        entity-registry and Gate pipeline (10 -> 12). PR-5 additionally
        delivers the maintain-decision projection (12 -> 13). PR-6 additionally
        delivers the ACR ledger and Deviation Permit (13 -> 15). PR-9
        additionally delivers Architecture Challenge and verify checkpoint
        (15 -> 17); Code Mutation Permit stays planned in PR-7b and the unified
        state machine row stays planned until PR-7a completes its third
        specialization."""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        delivered = [name for name, concept in by_name.items() if concept["status"] == "delivered"]
        self.assertEqual(17, len(delivered), delivered)
        self.assertTrue(any("五态判定词汇" in name for name in delivered))
        self.assertTrue(any("L0-L4" in name for name in delivered))
        self.assertTrue(any("Authority Map" == name for name in delivered))
        self.assertTrue(any("stack-baseline" == name for name in delivered))
        self.assertTrue(any("assumptions/revisit_triggers" in name for name in delivered))
        self.assertTrue(any("NO-OP" in name for name in delivered))
        self.assertTrue(any("existing-truth-report" in name for name in delivered))
        self.assertTrue(any("Mutation Permit" in name for name in delivered))
        self.assertTrue(any(name.startswith("Deviation Permit") for name in delivered))
        self.assertTrue(any(name.startswith("ACR") for name in delivered))
        self.assertTrue(any("Surface 类型" in name for name in delivered))
        self.assertTrue(any("分母对账" in name for name in delivered))
        self.assertTrue(any("entity-registry" == name for name in delivered))
        self.assertTrue(any("Gate pipeline" in name for name in delivered))
        self.assertTrue(any("maintain-decision" in name for name in delivered))
        self.assertTrue(any(name.startswith("Architecture Challenge") for name in delivered))
        self.assertTrue(any(name.startswith("verify checkpoint") for name in delivered))
        for name, concept in by_name.items():
            if concept["status"] != "delivered":
                self.assertEqual("planned", concept["status"], name)

    def test_acr_deferred_closeout_consumption_is_explicit(self) -> None:
        """closeout 消费不得静默丢弃：PR-6 的 DEFERRED 记账必须指向 PR-9，
        且 PR-9 已兑现（挂载点写进 carrier，保留 DEFERRED/PR-9 追溯线）。"""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        deviation = next(
            concept for name, concept in by_name.items() if name.startswith("Deviation Permit")
        )
        self.assertIn("DEFERRED", str(deviation["carrier"]))
        self.assertIn("PR-9", str(deviation["carrier"]))
        # The deferred bookkeeping is now RESOLVED: both mount points named.
        self.assertIn("deviation-permit-expiry", str(deviation["carrier"]))
        self.assertIn("reconcile_three_way", str(deviation["carrier"]))

    def test_permit_family_accounting_survives_the_pr3_and_pr6_splits(self) -> None:
        """PR-3 splits Mutation (delivered) from Deviation/Code (planned);
        PR-6 further splits Deviation into its own DELIVERED row without
        changing the 32-entry budget accounting (3 rows still sum to 3)."""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        mutation = next(name for name in by_name if name.startswith("Mutation Permit"))
        deviation = next(name for name in by_name if name.startswith("Deviation Permit"))
        code = next(name for name in by_name if name.startswith("Code Mutation Permit"))
        self.assertEqual(1, by_name[mutation]["count"])
        self.assertEqual(1, by_name[deviation]["count"])
        self.assertEqual(1, by_name[code]["count"])
        self.assertEqual("delivered", by_name[mutation]["status"])
        self.assertEqual("delivered", by_name[deviation]["status"])
        self.assertEqual("planned", by_name[code]["status"])

    def test_two_pr_review_rule_present(self) -> None:
        rule = str(self.ledger["rule"])
        self.assertIn("连续两个 PR", rule)
        self.assertIn("设计复审", rule)


if __name__ == "__main__":
    unittest.main()
