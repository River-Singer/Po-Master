"""Contract tests for the governance concept ledger (PRD §1.7).

Pins the budget ceiling, the 32-entry accounting, the required fields, and the
PR-1..PR-9 delivery statuses (five states + L0-L4 + Authority Map +
stack-baseline + assumptions/revisit_triggers schema fields + NO-OP receipt
persistence + existing-truth report + all three Permit-family members + ACR
+ Surface 类型 + 分母对账 + entity-registry + Gate pipeline + maintain-decision
projection + Architecture Challenge + verify checkpoint + Governed Code Unit +
Change Localization Chain delivered; Evidence Level and 语义角色 stay planned
for PR-8b).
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
        (15 -> 17). PR-7a additionally delivers the granularity tower AND
        flips the unified-state-machine row to delivered by completing its
        third specialization, the Layer lifecycle (17 -> 19). PR-7b flips the
        three remaining kernel rows - Code Mutation Permit + Governed Code Unit
        + Change Localization Chain - to delivered (19 -> 22). PR-8b flips the
        final two planned rows - Evidence Level + 语义角色 - to delivered
        (22 -> 24), clearing the planned set entirely."""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        delivered = [name for name, concept in by_name.items() if concept["status"] == "delivered"]
        self.assertEqual(24, len(delivered), delivered)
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
        self.assertTrue(any(name.startswith("Gate pipeline") for name in delivered))
        self.assertTrue(any("maintain-decision" in name for name in delivered))
        self.assertTrue(any(name.startswith("Architecture Challenge") for name in delivered))
        self.assertTrue(any(name.startswith("verify checkpoint") for name in delivered))
        # PR-7a: the third state-machine specialization completes and the
        # granularity tower ships - both rows flip to delivered.
        machine_row = next(
            concept for name, concept in by_name.items()
            if "统一治理状态机骨架" in name
        )
        self.assertEqual("delivered", machine_row["status"])
        self.assertIn("Layer 生命周期特化", str(machine_row["carrier"]))
        tower_row = next(
            concept for name, concept in by_name.items() if "七级粒度塔" in name
        )
        self.assertEqual("delivered", tower_row["status"])
        self.assertIn("granularity-tower.yaml", str(tower_row["carrier"]))
        # PR-7b: L5 trio flips to delivered with concrete carriers.
        code_unit = next(
            concept for name, concept in by_name.items() if name.startswith("Governed Code Unit")
        )
        self.assertEqual("delivered", code_unit["status"])
        self.assertIn("code-unit-registry.schema.json", str(code_unit["carrier"]))
        chain = next(
            concept for name, concept in by_name.items() if name.startswith("Change Localization Chain")
        )
        self.assertEqual("delivered", chain["status"])
        self.assertIn("analyze_change_localization.py", str(chain["carrier"]))
        code_permit = next(
            concept for name, concept in by_name.items() if name.startswith("Code Mutation Permit")
        )
        self.assertEqual("delivered", code_permit["status"])
        self.assertIn("F6 报告", str(code_permit["carrier"]))
        # PR-8b: the final two planned rows flip to delivered with concrete carriers.
        evidence = next(
            concept for name, concept in by_name.items() if name.startswith("Evidence Level")
        )
        self.assertEqual("delivered", evidence["status"])
        self.assertIn("field-semantic-registry", str(evidence["carrier"]))
        semantic = next(
            concept for name, concept in by_name.items() if name.startswith("语义角色")
        )
        self.assertEqual("delivered", semantic["status"])
        self.assertIn("semantic_role", str(semantic["carrier"]))
        self.assertIn("scan_prototype_style_leakage.py", str(semantic["carrier"]))
        for name, concept in by_name.items():
            if concept["status"] != "delivered":
                self.assertEqual("planned", concept["status"], name)

    def test_pr7a_business_views_wording_correction_is_recorded(self) -> None:
        """PRD 写的 L1 载体 "bp-blueprint business_views" 在代码中不存在——
        调研结论要求按现实锚定（bp modules/objects），且措辞纠正须留痕。
        同段留痕 Promotion 阈值执行口径：按 PRD 第 8 章「6 条件中 ≥4」六选 ≥4
        （任务简报曾笔误 ≥3，复核改回 PRD 原文——账本记录追溯线）。"""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        tower_row = next(
            concept for name, concept in by_name.items() if "七级粒度塔" in name
        )
        carrier = str(tower_row["carrier"])
        self.assertIn("business_views", carrier)
        self.assertIn("modules", carrier)
        self.assertIn("objects", carrier)
        # Promotion threshold trace: the PRD clause wins over the briefing typo.
        self.assertIn("Promotion 阈值按 PRD 第 8 章", carrier)
        self.assertIn("≥4", carrier)
        self.assertIn("笔误为 ≥3", carrier)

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
        PR-6 further splits Deviation into its own DELIVERED row; PR-7b flips
        Code Mutation Permit to delivered - the family ships as THREE
        delivered rows over one shared public field family, budget accounting
        unchanged (3 rows still sum to 3)."""
        by_name = {concept["name"]: concept for concept in self.ledger["concepts"]}
        mutation = next(name for name in by_name if name.startswith("Mutation Permit"))
        deviation = next(name for name in by_name if name.startswith("Deviation Permit"))
        code = next(name for name in by_name if name.startswith("Code Mutation Permit"))
        self.assertEqual(1, by_name[mutation]["count"])
        self.assertEqual(1, by_name[deviation]["count"])
        self.assertEqual(1, by_name[code]["count"])
        self.assertEqual("delivered", by_name[mutation]["status"])
        self.assertEqual("delivered", by_name[deviation]["status"])
        self.assertEqual("delivered", by_name[code]["status"])

    def test_two_pr_review_rule_present(self) -> None:
        rule = str(self.ledger["rule"])
        self.assertIn("连续两个 PR", rule)
        self.assertIn("设计复审", rule)


if __name__ == "__main__":
    unittest.main()
