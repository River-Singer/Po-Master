from __future__ import annotations

import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

from router import route  # noqa: E402


class RouterEndToEndTests(unittest.TestCase):
    """End-to-end: each pilot skill wins on its canonical intent."""

    def test_intent_repo_audit_recommends_check_project_structure(self) -> None:
        result = route("帮我审查一下这个仓库的目录结构")
        self.assertTrue(result["recommended_skills"], result)
        top = result["recommended_skills"][0]
        self.assertEqual(top["id"], "check-project-structure")
        self.assertEqual(top["sop_node"], "N0")
        self.assertEqual(top["owner_component"], "what-architect-should-do")
        self.assertEqual(top["execution_hint"], "manual_invoke_only")
        # Top SOP node should be N0
        self.assertEqual(result["top_sop_nodes"][0]["sop_node"], "N0")

    def test_intent_prerelease_gate_recommends_quality_gate(self) -> None:
        result = route("前端提测前跑一下质量门禁，把测试范围过一遍")
        self.assertTrue(result["recommended_skills"], result)
        top = result["recommended_skills"][0]
        self.assertEqual(top["id"], "frontend-quality-architecture-gate")
        self.assertEqual(top["sop_node"], "N5")
        self.assertEqual(top["owner_component"], "what-tester-should-do")
        self.assertIn("Node.js", top["external_dependencies"])

    def test_intent_debug_recommends_debug_mode(self) -> None:
        result = route("这个 bug 反复复现，我需要走假设驱动的调试流程")
        self.assertTrue(result["recommended_skills"], result)
        top = result["recommended_skills"][0]
        self.assertEqual(top["id"], "debug-mode")
        self.assertEqual(top["sop_node"], "X-DBG")
        self.assertEqual(top["owner_component"], "what-tester-should-do")

    def test_english_intent_matches_english_triggers(self) -> None:
        result = route("run the frontend quality gate before release")
        self.assertTrue(result["recommended_skills"], result)
        top = result["recommended_skills"][0]
        self.assertEqual(top["id"], "frontend-quality-architecture-gate")
        self.assertEqual(top["owner_component"], "what-tester-should-do")

    def test_skill_paths_point_into_role_components(self) -> None:
        """v5 role-slot invariant: every pilot skill lives under
        components/<role>/skills/<skill-name>/, not references/skills/."""
        result = route("bug 反复 目录结构 提测前")
        self.assertGreaterEqual(len(result["recommended_skills"]), 2)
        for item in result["recommended_skills"]:
            self.assertTrue(
                item["path"].startswith("components/what-"),
                f"{item['id']} path {item['path']} not under components/<role>/",
            )
            self.assertIn("/skills/", item["path"])

    def test_ambiguous_intent_returns_multiple_candidates_sorted(self) -> None:
        # Intent that touches both audit and testing themes; scoring rule
        # is deterministic (count of matched triggers), so we just assert
        # order is by score desc.
        result = route("目录结构审查 提测前 也顺便看看质量门禁")
        ids = [item["id"] for item in result["recommended_skills"]]
        self.assertGreaterEqual(len(ids), 2)
        scores = [item["score"] for item in result["recommended_skills"]]
        self.assertEqual(scores, sorted(scores, reverse=True))


if __name__ == "__main__":
    unittest.main()
