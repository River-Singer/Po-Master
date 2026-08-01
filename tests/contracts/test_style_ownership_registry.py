"""Contract tests for the style-ownership registry and default seed.

Phase 2 establishes the global style entry, Token source-of-truth, and style
ownership matrix. These tests pin the seed asset
(assets/default-libraries/default-style-ownership.yaml) and the
style-ownership-registry schema so the "全局样式唯一入口 / Token 事实源 / 样式
所有权矩阵" contract has a concrete, validated starting point.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
ASSETS_DIR = COMPONENT / "assets/default-libraries"


class DefaultStyleOwnershipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = yaml.safe_load((ASSETS_DIR / "default-style-ownership.yaml").read_text(encoding="utf-8"))

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-style-ownership")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_global_entry_is_declared(self) -> None:
        self.assertEqual(self.seed["global_entry"], "src/styles/index.css")

    def test_token_source_and_generation_command_declared(self) -> None:
        self.assertEqual(self.seed["token_source"], "src/styles/tokens.json")
        self.assertEqual(self.seed["token_entry"], "src/styles/tokens.css")
        self.assertTrue(self.seed["token_generation_command"])

    def test_load_order_matches_canonical_order(self) -> None:
        self.assertEqual(
            self.seed["load_order"],
            ["tokens", "reset", "base", "typography", "layout", "vendors", "utilities", "overrides"],
        )

    def test_style_entries_cover_all_required_layers(self) -> None:
        layers = {entry["layer"] for entry in self.seed["style_entries"]}
        self.assertTrue({"tokens", "reset", "base"}.issubset(layers))
        for entry in self.seed["style_entries"]:
            self.assertIn("layer", entry)
            self.assertIn("file", entry)
            self.assertIn(entry["layer"], self.seed["load_order"])

    def test_layers_have_unique_non_todo_owners(self) -> None:
        owners = []
        for layer in self.seed["layers"]:
            self.assertIn("scope", layer)
            self.assertIn("owner", layer)
            self.assertNotEqual(layer["owner"].strip().upper(), "TODO")
            owners.append(layer["owner"])
        self.assertEqual(len(owners), len(set(owners)), "style ownership owners must be unique")


class StyleOwnershipRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "style-ownership-registry.schema.json").read_text(encoding="utf-8"))

    def test_schema_requires_global_entry_and_layers(self) -> None:
        self.assertEqual(set(self.schema["required"]), {"document_type", "schema_version", "global_entry", "layers"})

    def test_schema_supports_token_source_and_load_order(self) -> None:
        props = self.schema["properties"]
        for field in ("token_source", "token_entry", "token_generation_command", "load_order", "style_entries"):
            self.assertIn(field, props)

    def test_schema_layer_requires_owner(self) -> None:
        layer_def = self.schema["$defs"]["style-layer"]
        self.assertIn("owner", layer_def["required"])

    def test_schema_style_entry_requires_layer_and_file(self) -> None:
        entry_def = self.schema["$defs"]["style-entry"]
        self.assertEqual(set(entry_def["required"]), {"layer", "file"})


if __name__ == "__main__":
    unittest.main()
