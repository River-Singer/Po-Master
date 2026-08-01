"""Contract tests for the default pattern library seed and pattern-registry schema.

Patterns are the composition layer between single components and page templates
(doc/.archive/log-20260730.md section 3). A Screen Blueprint region.component
referencing ``PATTERN.*`` MUST exist in the pattern-registry. These tests pin the
seed (assets/default-libraries/default-pattern-library.yaml) and verify every
pattern composes capabilities that exist in the default component library.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
ASSETS_DIR = COMPONENT / "assets/default-libraries"

PATTERN_RE = re.compile(r"^PATTERN\.[A-Z0-9_]+(?:\.[A-Z0-9_]+)*$")


def _load_seed(name: str) -> dict:
    return yaml.safe_load((ASSETS_DIR / name).read_text(encoding="utf-8"))


class DefaultPatternLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = _load_seed("default-pattern-library.yaml")
        cls.patterns = cls.seed["patterns"]
        cls.component_ids = {
            c["capability_id"] for c in _load_seed("default-component-library.yaml")["components"]
        }

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-pattern-library")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_twelve_patterns_with_valid_unique_ids(self) -> None:
        self.assertEqual(len(self.patterns), 12)
        ids = [p["id"] for p in self.patterns]
        for pid in ids:
            self.assertRegex(pid, PATTERN_RE, f"bad pattern id: {pid}")
        self.assertEqual(len(ids), len(set(ids)), "duplicate pattern id")

    def test_every_pattern_composes_registered_capabilities(self) -> None:
        # 禁止自造组件 extends to patterns: a pattern may only compose capabilities
        # that exist in the component-registry seed.
        for pattern in self.patterns:
            self.assertIn("composes", pattern)
            self.assertGreaterEqual(len(pattern["composes"]), 1)
            for capability_id in pattern["composes"]:
                self.assertIn(
                    capability_id, self.component_ids,
                    f"{pattern['id']} composes unregistered capability {capability_id}",
                )

    def test_every_pattern_has_canonical_implementation(self) -> None:
        for pattern in self.patterns:
            impl = pattern.get("canonical_implementation")
            self.assertIsInstance(impl, dict)
            self.assertTrue(impl.get("component", "").startswith("Master"))


class PatternRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "pattern-registry.schema.json").read_text(encoding="utf-8"))

    def test_pattern_entry_requires_id_name_composes(self) -> None:
        required = self.schema["$defs"]["pattern-entry"]["required"]
        self.assertEqual(set(required), {"id", "name_zh", "composes"})
        self.assertRegex(self.schema["$defs"]["pattern-entry"]["properties"]["id"]["pattern"], r"\^PATTERN")


if __name__ == "__main__":
    unittest.main()
