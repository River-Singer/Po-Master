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
        self.assertEqual(top["id"], "quality-architecture-gate")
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
        self.assertEqual(top["id"], "quality-architecture-gate")
        self.assertEqual(top["owner_component"], "what-tester-should-do")

    def test_verification_plan_and_control_data_flow_intents_route_to_quality_gate(self) -> None:
        for intent in (
            "请执行验证计划并做控件数据流审计",
            "run the verification plan and audit control data flow",
            "run pomaster plan run for this task",
        ):
            with self.subTest(intent=intent):
                result = route(intent)
                self.assertTrue(result["recommended_skills"], result)
                top = result["recommended_skills"][0]
                self.assertEqual(top["id"], "quality-architecture-gate")
                self.assertEqual(top["sop_node"], "N5")
                self.assertEqual(top["owner_component"], "what-tester-should-do")

    def test_replay_intents_route_in_chinese_and_english(self) -> None:
        for intent in ("请复盘代码对照 spec", "run a replay against spec"):
            with self.subTest(intent=intent):
                result = route(intent)
                self.assertTrue(result["recommended_skills"], result)
                top = result["recommended_skills"][0]
                self.assertEqual("replay-against-spec", top["id"])
                self.assertEqual("N5", top["sop_node"])
                self.assertEqual("what-tester-should-do", top["owner_component"])

    def test_backend_implementation_routes_to_lifecycle_with_provider(self) -> None:
        result = route("需要进行后端开发、后端实现和后端维护")
        top = result["recommended_skills"][0]

        self.assertEqual("backend-lifecycle", top["id"])
        self.assertEqual("backend-lifecycle", top["mode"])
        self.assertEqual(["backend-hard-spec"], top["required_dependencies"])
        self.assertEqual("N4", top["sop_node"])

    def test_frontend_proposal_review_routes_receiver_only(self) -> None:
        result = route("请做 frontend proposal review 和 backend contract intake")
        top = result["recommended_skills"][0]

        self.assertEqual("backend-contract-review", top["id"])
        self.assertEqual("receiver-only", top["mode"])
        self.assertEqual([], top["required_dependencies"])
        self.assertEqual("N6", top["sop_node"])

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

    def test_no_shadow_zh_md_files_remain(self) -> None:
        """v5 shadow-doc cleanup: after dropping the SKILL.zh.md model,
        no pilot skill directory may still carry a shadow doc."""
        shadows = list(PACKAGE_ROOT.rglob("SKILL.zh.md"))
        self.assertEqual(
            shadows, [], f"unexpected SKILL.zh.md files remaining: {shadows}"
        )

    def test_every_pilot_skill_md_declares_output_contract(self) -> None:
        """v5 output contract: each pilot skill's SKILL.md must declare an
        output-contract section pointing at outputs/skill-invocations/."""
        pilot_skill_mds = sorted(PACKAGE_ROOT.glob("components/*/skills/*/SKILL.md"))
        for md_path in pilot_skill_mds:
            self.assertTrue(md_path.is_file(), f"missing: {md_path}")
            text = md_path.read_text(encoding="utf-8")
            self.assertIn(
                "outputs/skill-invocations/",
                text,
                f"{md_path.name} does not declare output contract path",
            )
            self.assertIn(
                "输出契约",
                text,
                f"{md_path.name} missing 输出契约 section header",
            )

    def test_root_skill_exposes_physical_role_subskills_without_shadow_paths(self) -> None:
        root_text = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
        # The DIRECTORY_LOCK tree moved from SKILL.md to manifests/directory-lock.txt
        # (slimming, structure_version 23). Sub-skill names live there now.
        lock_text = (PACKAGE_ROOT / "manifests" / "directory-lock.txt").read_text(encoding="utf-8")
        self.assertNotIn("SKILL.zh.md", root_text)
        self.assertNotIn("fixed_component_ids` 五槽", root_text)
        self.assertIn("components/<role>/skills/<skill>/SKILL.md", root_text)
        self.assertIn("references/skills/<node>/<skill>/SKILL.md", root_text)
        for skill_md in sorted(PACKAGE_ROOT.glob("components/*/skills/*/SKILL.md")):
            skill_id = skill_md.parent.name
            role_text = (skill_md.parents[2] / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(skill_id, lock_text)
            self.assertIn(skill_id, role_text)


if __name__ == "__main__":
    unittest.main()
