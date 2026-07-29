from __future__ import annotations

import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

from router import load_skills, route, score_skill  # noqa: E402


class RouterContractTests(unittest.TestCase):
    """Contract tests: index schema, output shape, and threshold behaviour."""

    def test_skill_index_loads_all_pilot_skills(self) -> None:
        skills = load_skills()
        ids = {skill["id"] for skill in skills}
        self.assertIn("check-project-structure", ids)
        self.assertIn("quality-architecture-gate", ids)
        self.assertIn("debug-mode", ids)
        self.assertIn("backend-lifecycle", ids)
        self.assertIn("backend-contract-review", ids)

    def test_every_skill_has_required_fields(self) -> None:
        required = {
            "id",
            "path",
            "sop_node",
            "triggers",
            "owner_component",
            "external_dependencies",
            "overlaps_with",
            "execution_hint",
            "summary_zh",
        }
        for skill in load_skills():
            missing = required - skill.keys()
            self.assertFalse(missing, f"{skill.get('id')} missing fields: {missing}")
            self.assertEqual(skill["execution_hint"], "manual_invoke_only")

    def test_route_returns_stable_schema(self) -> None:
        result = route("仓库审查一下")
        for key in ("ok", "intent", "top_sop_nodes", "recommended_skills", "fallback", "confidence"):
            self.assertIn(key, result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["intent"], "仓库审查一下")
        self.assertIn(result["confidence"], {"high", "medium", "low"})

    def test_fallback_when_no_triggers_match(self) -> None:
        result = route("this intent should not match anything meaningful zzzqqq")
        self.assertEqual(result["recommended_skills"], [])
        self.assertIsNotNone(result["fallback"])
        self.assertEqual(result["confidence"], "low")

    def test_score_is_number_of_matched_triggers(self) -> None:
        skills = load_skills()
        target = next(skill for skill in skills if skill["id"] == "check-project-structure")
        score, matched = score_skill("请帮我做一次仓库审查，看目录结构", target)
        self.assertGreaterEqual(score, 2)
        self.assertIn("仓库审查", matched)
        self.assertIn("目录结构", matched)

    def test_backend_routes_declare_stable_mode_and_dependencies(self) -> None:
        by_id = {skill["id"]: skill for skill in load_skills()}
        lifecycle = by_id["backend-lifecycle"]
        receiver = by_id["backend-contract-review"]

        self.assertEqual("backend-lifecycle", lifecycle["mode"])
        self.assertEqual(["backend-hard-spec"], lifecycle["required_dependencies"])
        self.assertEqual("receiver-only", receiver["mode"])
        self.assertEqual([], receiver["required_dependencies"])

        routed = route("后端开发和后端维护")
        self.assertEqual("backend-lifecycle", routed["recommended_skills"][0]["mode"])
        self.assertEqual(
            ["backend-hard-spec"],
            routed["recommended_skills"][0]["required_dependencies"],
        )


if __name__ == "__main__":
    unittest.main()
