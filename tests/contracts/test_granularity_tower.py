"""Contract tests for the seven-level granularity tower (PR-7a/7b).

Pins the shipped tower document independently of the validator:
- identity fields and exactly-seven-levels L0..L6 in order;
- per-level content: name/object/governance_points/status vocabulary;
- the carrier anchors for every level match the research conclusion
  (L0 bp-blueprint; L1 bp modules/objects + entity-registry domains - NOT the
  PRD's nonexistent "business_views" wording, whose correction must be
  recorded; L2 component-registry + entity-registry + authority-map +
  stack-baseline; L3/L4 architecture-constraints; L5 the PR-7b delivered
  code-unit registry pair; L6 scan projections);
- every cited carrier path exists inside the package (the tower may not
  decorate itself with files that are not there);
- the tower vs rule-tier namespace disambiguation note is present.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
TOWER_PATH = PACKAGE_ROOT / "references" / "granularity-tower.yaml"

EXPECTED_LEVEL_IDS = ["L0", "L1", "L2", "L3", "L4", "L5", "L6"]
PINNED_STATUSES = {
    "L0": "existing",
    "L1": "existing",
    "L2": "existing",
    "L3": "partial",
    "L4": "partial",
    "L5": "existing",
    "L6": "existing",
}
# Every non-reserved level must carry at least one of these anchor mentions.
REQUIRED_CARRIER_SUBSTRINGS = {
    "L0": ("bp_contract.py",),
    "L1": ("bp_contract.py", "entity-registry.schema.json"),
    "L2": (
        "component-registry.schema.json",
        "entity-registry.schema.json",
        "authority-map.schema.json",
        "stack-baseline.schema.json",
    ),
    "L3": ("architecture-constraints.schema.json", "validate_architecture_baseline.py"),
    "L4": ("architecture-constraints.schema.json",),
    "L5": ("code-unit-registry.schema.json", "analyze_change_localization.py"),
    "L6": ("scan_repository_impact.py",),
}


def _load() -> dict:
    return yaml.safe_load(TOWER_PATH.read_text(encoding="utf-8"))


class GranularityTowerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tower = _load()
        cls.levels = cls.tower["levels"]
        cls.by_level = {level["level"]: level for level in cls.levels}

    def test_schema_identity(self) -> None:
        self.assertEqual("granularity-tower", self.tower["document_type"])
        self.assertEqual(1, self.tower["schema_version"])
        self.assertTrue(str(self.tower.get("description", "")).strip())

    def test_exactly_seven_levels_in_order(self) -> None:
        self.assertEqual(EXPECTED_LEVEL_IDS, [level["level"] for level in self.levels])

    def test_level_names_are_unique_and_uppercase(self) -> None:
        names = [level["name"] for level in self.levels]
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertEqual(name, name.upper(), name)

    def test_pinned_statuses(self) -> None:
        for level_id, status in PINNED_STATUSES.items():
            self.assertEqual(status, self.by_level[level_id]["status"], level_id)

    def test_every_level_has_object_and_governance_points(self) -> None:
        for level in self.levels:
            self.assertTrue(str(level["object"]).strip(), level["level"])
            governance = level["governance_points"]
            points = governance if isinstance(governance, list) else [governance]
            self.assertTrue(all(str(point).strip() for point in points), level["level"])

    def test_carrier_paths_exist_inside_the_package(self) -> None:
        """The reality check the validator enforces, pinned here too."""
        checked = 0
        for level in self.levels:
            carriers = level["carrier"]
            self.assertIsInstance(carriers, list)
            if level["status"] == "reserved":
                self.assertEqual([], carriers, f"{level['level']} reserved carrier must be empty")
                continue
            self.assertGreater(len(carriers), 0, level["level"])
            for carrier in carriers:
                relative = str(carrier["path"]).replace("\\", "/")
                self.assertNotIn("..", relative.split("/"))
                self.assertFalse(Path(relative).is_absolute())
                target = PACKAGE_ROOT.joinpath(*Path(relative).parts)
                self.assertTrue(target.is_file(), f"{level['level']}: missing carrier {relative}")
                self.assertTrue(str(carrier["role"]).strip())
                checked += 1
        self.assertGreaterEqual(checked, 14)

    def test_l5_delivered_by_pr7b(self) -> None:
        """PR-7b flipped L5 from reserved to existing with real carriers."""
        l5 = self.by_level["L5"]
        self.assertEqual("existing", l5["status"])
        paths = [str(carrier["path"]).replace("\\", "/") for carrier in l5["carrier"]]
        self.assertIn(
            "components/what-frontend-coding-should-do/references/schemas/code-unit-registry.schema.json",
            paths,
        )
        self.assertIn(
            "components/what-frontend-coding-should-do/scripts/analyze_change_localization.py",
            paths,
        )
        note = str(l5.get("prd_note", ""))
        self.assertIn("PR-7b", note)
        self.assertIn("opt-in", note)
        # The old reserved discipline (empty carrier) must not leak back.
        self.assertNotEqual([], l5["carrier"])

    def test_nonreserved_carriers_cover_the_research_anchors(self) -> None:
        for level_id, substrings in REQUIRED_CARRIER_SUBSTRINGS.items():
            joined = "\n".join(
                str(carrier["path"]) + " " + str(carrier.get("role", ""))
                for carrier in self.by_level[level_id]["carrier"]
            )
            for substring in substrings:
                self.assertIn(substring, joined, f"{level_id} misses carrier anchor {substring}")

    def test_prd_business_views_wording_correction_recorded(self) -> None:
        l1_text = "\n".join(str(value) for value in self.by_level["L1"].values())
        header_text = str(self.tower.get("description", ""))
        # The tower documents the mapping correction somewhere user-visible.
        combined = l1_text + header_text
        self.assertIn("business_views", combined)
        self.assertIn("modules", l1_text)
        self.assertIn("objects", l1_text)

    def test_tower_vs_rule_tier_namespace_disambiguation(self) -> None:
        text = TOWER_PATH.read_text(encoding="utf-8")
        self.assertIn("同形异义", text)
        self.assertIn("rule-tier-registry", text)


if __name__ == "__main__":
    unittest.main()
