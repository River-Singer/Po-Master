"""Contract tests for the default component library seed and component-registry schema.

Phase 1 establishes the four-layer registries with a real initial component set
instead of a TODO placeholder. These tests pin the seed asset
(assets/default-libraries/default-component-library.yaml) and the
component-registry schema so the "先设计组件 -> 再取组件 -> 禁止自造" contract
has a concrete, validated starting dictionary.
"""
from __future__ import annotations

import importlib.util
import json
import re
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
ASSETS_DIR = COMPONENT / "assets/default-libraries"

CAPABILITY_RE = re.compile(r"^[A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+$")
ALLOWED_CATEGORIES = {
    "control", "data", "chart", "typography", "content", "feedback",
    "overlay", "layout", "nav", "form", "pattern", "grid", "a11y", "system", "vendor",
}


def _load_seed(name: str) -> dict:
    return yaml.safe_load((ASSETS_DIR / name).read_text(encoding="utf-8"))


def _load_schema(name: str) -> dict:
    return json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))


class DefaultComponentLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = _load_seed("default-component-library.yaml")
        cls.components = cls.seed["components"]
        cls.by_id = {c["capability_id"]: c for c in cls.components}

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-component-library")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_library_meets_minimum_coverage(self) -> None:
        # The plan committed to ~35; the seed is intentionally comprehensive.
        self.assertGreaterEqual(len(self.components), 35)
        # Covers every standard category used by the schema enum.
        present = {c["category"] for c in self.components}
        self.assertTrue({"control", "data", "chart", "typography", "overlay", "feedback", "layout", "nav", "form"} <= present)

    def test_every_capability_id_matches_pattern_and_is_unique(self) -> None:
        ids = [c["capability_id"] for c in self.components]
        for cid in ids:
            self.assertRegex(cid, CAPABILITY_RE, f"bad capability_id shape: {cid}")
        self.assertEqual(len(ids), len(set(ids)), "duplicate capability_id in default library")

    def test_every_entry_has_required_fields_and_valid_category(self) -> None:
        for component in self.components:
            for field in ("capability_id", "name_zh", "category", "canonical_implementation"):
                self.assertIn(field, component, f"{component.get('capability_id')} missing {field}")
            self.assertIn(component["category"], ALLOWED_CATEGORIES)
            impl = component["canonical_implementation"]
            self.assertIn("component", impl)
            self.assertIn("file", impl)

    def test_high_risk_components_present(self) -> None:
        high_risk = _load_seed("high-risk-component-list.yaml")["high_risk_capabilities"]
        for entry in high_risk:
            self.assertIn(entry["capability_id"], self.by_id, "high-risk capability missing from default library")

    def test_multi_implementation_entry_is_well_formed(self) -> None:
        badge = self.by_id["DATA.STATUS_BADGE"]
        self.assertIn("implementations", badge)
        impls = badge["implementations"]
        self.assertGreaterEqual(len(impls), 2)
        contexts = {impl["context"] for impl in impls}
        self.assertIn("default", contexts)
        self.assertIn("grid_cell", contexts)
        for impl in impls:
            for field in ("context", "component", "file"):
                self.assertIn(field, impl)

    def test_seed_includes_pr5_dual_path_fields(self) -> None:
        # PR5: every seed component must declare spec_source and vendor_api_ref.
        for component in self.components:
            with self.subTest(cid=component["capability_id"]):
                self.assertIn("spec_source", component)
                self.assertIn(component["spec_source"], {"vendor_ref", "self_built_spec"})
                if component["spec_source"] == "vendor_ref":
                    refs = component.get("vendor_api_ref")
                    self.assertIsInstance(refs, list)
                    self.assertTrue(refs, f"{component['capability_id']} vendor_ref requires vendor_api_ref")
                    for ref in refs:
                        self.assertTrue(ref.startswith("http"), ref)
                self.assertIn("stability", component)
                self.assertIn(component["stability"], {"stable", "beta", "experimental", "deprecated"})
                self.assertIsInstance(component.get("anti_patterns"), list)

    def test_canonical_implementation_uses_master_wrapper_naming(self) -> None:
        # All standard components are project wrappers (Master*); business pages
        # import these, never the vendor directly.
        for component in self.components:
            self.assertTrue(
                component["canonical_implementation"]["component"].startswith("Master"),
                f"{component['capability_id']} canonical implementation not a Master* wrapper",
            )


class DefaultH5ComponentLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = _load_seed("default-h5-component-library.yaml")
        cls.components = cls.seed["components"]
        cls.by_id = {c["capability_id"]: c for c in cls.components}

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-h5-component-library")
        self.assertEqual(self.seed["schema_version"], 1)
        self.assertIn("Vant", self.seed["description"])

    def test_library_meets_minimum_coverage(self) -> None:
        self.assertGreaterEqual(len(self.components), 25)
        present = {c["category"] for c in self.components}
        self.assertTrue(present <= ALLOWED_CATEGORIES)

    def test_every_capability_id_matches_pattern_and_is_unique(self) -> None:
        ids = [c["capability_id"] for c in self.components]
        for cid in ids:
            self.assertRegex(cid, CAPABILITY_RE, f"bad capability_id shape: {cid}")
            self.assertTrue(cid.startswith("H5."), f"H5 capability_id must start with H5.: {cid}")
        self.assertEqual(len(ids), len(set(ids)), "duplicate capability_id in H5 default library")

    def test_every_entry_has_required_fields_and_valid_category(self) -> None:
        for component in self.components:
            for field in ("capability_id", "name_zh", "category", "canonical_implementation"):
                self.assertIn(field, component, f"{component.get('capability_id')} missing {field}")
            self.assertIn(component["category"], ALLOWED_CATEGORIES)
            impl = component["canonical_implementation"]
            self.assertIn("component", impl)
            self.assertIn("file", impl)
            self.assertIn("import", impl)

    def test_seed_includes_pr5_dual_path_fields(self) -> None:
        for component in self.components:
            with self.subTest(cid=component["capability_id"]):
                self.assertIn("spec_source", component)
                self.assertEqual(component["spec_source"], "vendor_ref")
                refs = component.get("vendor_api_ref")
                self.assertIsInstance(refs, list)
                self.assertTrue(refs, f"{component['capability_id']} vendor_ref requires vendor_api_ref")
                for ref in refs:
                    self.assertTrue(ref.startswith("https://vant-ui.github.io/vant/"), ref)
                self.assertIn("stability", component)
                self.assertIn(component["stability"], {"stable", "beta", "experimental", "deprecated"})
                self.assertIsInstance(component.get("anti_patterns"), list)

    def test_canonical_implementation_uses_h5_master_wrapper_naming(self) -> None:
        for component in self.components:
            self.assertTrue(
                component["canonical_implementation"]["component"].startswith("MasterH5"),
                f"{component['capability_id']} H5 canonical implementation not a MasterH5* wrapper",
            )
            self.assertIn("h5-ui", component["canonical_implementation"]["file"])


class ComponentRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = _load_schema("component-registry.schema.json")

    def test_schema_supports_implementations_array(self) -> None:
        # Phase 1 criterion #7: one semantic id -> multiple implementations by context.
        props = self.schema["$defs"]["component-entry"]["properties"]
        self.assertIn("implementations", props)
        self.assertEqual(
            props["implementations"]["items"]["$ref"],
            "#/$defs/implementation",
        )
        impl_def = self.schema["$defs"]["implementation"]
        self.assertEqual(set(impl_def["required"]), {"context", "component", "file"})
        # context is a $ref to implementation-context (the enum lives there).
        self.assertEqual(impl_def["properties"]["context"]["$ref"], "#/$defs/implementation-context")
        context_enum = self.schema["$defs"]["implementation-context"]["enum"]
        self.assertIn("default", context_enum)
        self.assertIn("grid_cell", context_enum)

    def test_schema_keeps_component_entry_backward_compatible(self) -> None:
        # required stays {capability_id, name_zh, category}; implementations is optional.
        required = self.schema["$defs"]["component-entry"]["required"]
        self.assertEqual(set(required), {"capability_id", "name_zh", "category"})

    def test_schema_supports_pr5_dual_path_fields(self) -> None:
        props = self.schema["$defs"]["component-entry"]["properties"]
        for field in ("vendor_api_ref", "spec_source", "self_built_spec_url", "stability", "anti_patterns"):
            self.assertIn(field, props, field)
        impl_props = self.schema["$defs"]["implementation"]["properties"]
        for field in ("vendor_api_ref", "spec_source", "self_built_spec_url"):
            self.assertIn(field, impl_props, field)


if __name__ == "__main__":
    unittest.main()
