"""Contract tests for the L0-L4 rule tier registry (F2).

Pins the registry's structural contract independently of the validator:
- schema fields and tier definitions with the enforcement matrix;
- full 45-protocol coverage against the real universal directory;
- per-entry priority consistency with index.md's protocol map;
- default mapping bands and override discipline;
- the human-judgment tier assignments made in PR-1.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = PACKAGE_ROOT / "references" / "rule-tier-registry.yaml"
UNIVERSAL_DIR = PACKAGE_ROOT / "components" / "frontend-hard-spec" / "assets" / "universal"

INDEX_MAP_ROW_RE = re.compile(
    r"^\|\s*(\d{2})\s*\|\s*(P[012])\s*\|\s*`([^`]+)`\s*\|\s*`([^`\s]+\.md)`\s*\|"
)

EXPECTED_TIER_NAMES = {
    "L0": "GOVERNANCE_INVARIANT",
    "L1": "CURRENT_BASELINE",
    "L2": "DOMAIN_CONTRACT",
    "L3": "ENGINEERING_POLICY",
    "L4": "TASK_LOCAL",
}
# PR-1 人工判断的分层覆盖（防未来无理由漂移）。
PINNED_TIERS = {
    "01-development-checklist-protocol.md": "L0",
    "02-ai-generated-code-protocol.md": "L0",
    "04-security-protocol.md": "L0",
    "44-privacy-data-lifecycle-protocol.md": "L0",
    "06-change-governance-protocol.md": "L1",
    "09-module-boundary-protocol.md": "L1",
    "11-dependency-package-management-protocol.md": "L1",
    "18-state-management-protocol.md": "L1",
    "33-release-versioning-protocol.md": "L3",
    "39-copywriting-protocol.md": "L3",
}


def _load() -> dict:
    return yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))


def _index_priorities() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in (UNIVERSAL_DIR / "index.md").read_text(encoding="utf-8").splitlines():
        match = INDEX_MAP_ROW_RE.match(line)
        if match:
            _, priority, _doc_id, filename = match.groups()
            mapping[filename] = priority
    return mapping


class RuleTierRegistryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = _load()
        cls.entries = cls.registry["protocol_tiers"]
        cls.by_file = {entry["file"]: entry for entry in cls.entries}
        cls.index_priorities = _index_priorities()

    def test_schema_fields(self) -> None:
        self.assertEqual("rule-tier-registry", self.registry["document_type"])
        self.assertEqual(1, self.registry["schema_version"])

    def test_tiers_complete_with_enforcement_matrix(self) -> None:
        tiers = self.registry["tiers"]
        self.assertEqual(set(EXPECTED_TIER_NAMES), set(tiers))
        for tier_id, name in EXPECTED_TIER_NAMES.items():
            self.assertEqual(name, tiers[tier_id]["name"])
            self.assertTrue(str(tiers[tier_id]["meaning"]).strip())
            if tier_id in ("L0", "L1", "L2"):
                self.assertEqual("blocks_write", tiers[tier_id]["enforcement"])
                self.assertNotEqual(True, tiers[tier_id].get("never_blocks_write"))
                self.assertTrue(str(tiers[tier_id]["exemption"]).strip())
            else:
                self.assertEqual("never_blocks_write", tiers[tier_id]["enforcement"])
                self.assertIs(True, tiers[tier_id]["never_blocks_write"])

    def test_l3_escalation_rule(self) -> None:
        escalation = self.registry["tiers"]["L3"]["escalation"]
        self.assertEqual(3, escalation["violation_threshold"])
        self.assertEqual("L2", escalation["target_tier"])
        self.assertIs(True, escalation["requires_human_confirmation"])

    def test_default_priority_mapping_bands(self) -> None:
        mapping = self.registry["default_priority_mapping"]
        self.assertEqual(["L0", "L1"], mapping["P0"]["tiers"])
        self.assertEqual("L1", mapping["P0"]["default_tier"])
        self.assertEqual(["L1", "L2"], mapping["P1"]["tiers"])
        self.assertEqual("L2", mapping["P1"]["default_tier"])
        self.assertEqual(["L3"], mapping["P2"]["tiers"])
        self.assertEqual("L3", mapping["P2"]["default_tier"])

    def test_full_coverage_of_universal_protocols(self) -> None:
        actual_files = {
            entry.name
            for entry in UNIVERSAL_DIR.iterdir()
            if entry.is_file() and entry.name != "index.md" and entry.name.endswith(".md")
        }
        self.assertEqual(45, len(actual_files))
        self.assertEqual(actual_files, set(self.by_file))
        self.assertEqual(45, len(self.entries), "duplicate entries inflate the list")
        self.assertEqual(45, len(self.index_priorities))

    def test_entry_priorities_match_index_map(self) -> None:
        for filename, entry in self.by_file.items():
            declared = self.index_priorities.get(filename)
            self.assertIsNotNone(declared, f"{filename} missing from index.md map")
            self.assertEqual(declared, entry["priority"], filename)

    def test_override_discipline(self) -> None:
        bands = self.registry["default_priority_mapping"]
        overridden = []
        for filename, entry in self.by_file.items():
            band = bands[entry["priority"]]
            self.assertIn(entry["tier"], band["tiers"], f"{filename} tier outside its priority band")
            if entry["tier"] != band["default_tier"]:
                reason = entry.get("override_reason", "")
                self.assertTrue(str(reason).strip(), f"{filename} deviates from default without override_reason")
                overridden.append(filename)
        self.assertEqual(6, len(overridden), "PR-1 ships exactly six in-band overrides")

    def test_enforcement_matrix_on_entries(self) -> None:
        for filename, entry in self.by_file.items():
            if entry["tier"] in ("L3", "L4"):
                self.assertIs(True, entry.get("never_blocks_write"), filename)
            else:
                self.assertNotEqual(True, entry.get("never_blocks_write"), filename)

    def test_pinned_human_judgment_tiers(self) -> None:
        for filename, tier in PINNED_TIERS.items():
            self.assertEqual(tier, self.by_file[filename]["tier"], filename)

    def test_all_p2_protocols_land_in_l3(self) -> None:
        p2 = {filename for filename, priority in self.index_priorities.items() if priority == "P2"}
        self.assertEqual(8, len(p2))
        for filename in p2:
            self.assertEqual("L3", self.by_file[filename]["tier"], filename)


if __name__ == "__main__":
    unittest.main()
