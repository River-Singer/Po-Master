"""Contract tests for the six-layer page-composition registries.

Phase 3 establishes Application Shell → Page Template → Page Anatomy → Action
Placement → Navigation Transition → Screen Blueprint. These tests pin the seed
assets and schemas so the page-composition contract has a concrete, validated
starting point.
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


class DefaultPageTemplatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = yaml.safe_load((ASSETS_DIR / "default-page-templates.yaml").read_text(encoding="utf-8"))

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-page-templates")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_ten_standard_templates_present(self) -> None:
        expected = {
            "PAGE.LIST", "PAGE.DETAIL", "PAGE.FORM", "PAGE.DASHBOARD",
            "PAGE.EDITABLE_WORKSPACE", "PAGE.MASTER_DETAIL", "PAGE.WIZARD",
            "PAGE.COMPARE", "PAGE.IMPORT", "PAGE.TASK_CENTER",
        }
        ids = {t["id"] for t in self.seed["templates"]}
        self.assertEqual(ids, expected)

    def test_each_template_has_regions_and_slot_order(self) -> None:
        for template in self.seed["templates"]:
            self.assertIn("regions", template)
            self.assertIn("slot_order", template)
            self.assertTrue(template["regions"])
            self.assertTrue(template["slot_order"])
            self.assertIn("REGION.PAGE_HEADER", template["regions"])


class DefaultPageAnatomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = yaml.safe_load((ASSETS_DIR / "default-page-anatomy.yaml").read_text(encoding="utf-8"))

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-page-anatomy")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_standard_slots_present(self) -> None:
        required = {
            "PAGE_SLOT.BREADCRUMB", "PAGE_SLOT.BACK_NAVIGATION", "PAGE_SLOT.TITLE",
            "PAGE_SLOT.SUBTITLE", "PAGE_SLOT.STATUS", "PAGE_SLOT.PRIMARY_ACTIONS",
            "PAGE_SLOT.SECONDARY_ACTIONS", "PAGE_SLOT.CONTEXT_ACTIONS",
            "PAGE_SLOT.FILTERS", "PAGE_SLOT.SUMMARY", "PAGE_SLOT.CONTENT",
            "PAGE_SLOT.SIDEBAR", "PAGE_SLOT.FOOTER_ACTIONS", "PAGE_SLOT.SAVE_STATUS",
            "PAGE_SLOT.FEEDBACK",
        }
        ids = {s["id"] for s in self.seed["slots"]}
        self.assertTrue(required.issubset(ids))

    def test_each_slot_has_allowed_component_categories(self) -> None:
        for slot in self.seed["slots"]:
            self.assertIn("allowed_component_categories", slot)
            self.assertTrue(slot["allowed_component_categories"])


class DefaultActionPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = yaml.safe_load((ASSETS_DIR / "default-action-placement.yaml").read_text(encoding="utf-8"))

    def test_seed_envelope(self) -> None:
        self.assertEqual(self.seed["document_type"], "default-action-placement")
        self.assertEqual(self.seed["schema_version"], 1)

    def test_standard_actions_present(self) -> None:
        required = {
            "ACTION.BACK", "ACTION.CREATE", "ACTION.IMPORT", "ACTION.EXPORT",
            "ACTION.EDIT", "ACTION.DELETE", "ACTION.SAVE", "ACTION.SUBMIT",
            "ACTION.VIEW", "ACTION.CANCEL", "ACTION.REFRESH", "ACTION.BULK_ACTION",
        }
        ids = {a["id"] for a in self.seed["actions"]}
        self.assertTrue(required.issubset(ids))

    def test_back_action_forbids_primary_actions_slot(self) -> None:
        back = next(a for a in self.seed["actions"] if a["id"] == "ACTION.BACK")
        self.assertIn("PAGE_SLOT.PRIMARY_ACTIONS", back["forbidden_slots"])


class PageCompositionSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))

    def _schema(self, name: str) -> dict:
        return json.loads((SCHEMA_ROOT / f"{name}.schema.json").read_text(encoding="utf-8"))

    def test_page_template_schema_has_id_name_regions(self) -> None:
        schema = self._schema("page-template-registry")
        self.assertIn("id", schema["$defs"]["page-template"]["required"])
        self.assertIn("regions", schema["$defs"]["page-template"]["required"])

    def test_page_anatomy_schema_requires_allowed_component_categories(self) -> None:
        schema = self._schema("page-anatomy-registry")
        slot_def = schema["$defs"]["page-slot"]
        self.assertIn("allowed_component_categories", slot_def["required"])

    def test_action_placement_schema_requires_forbidden_slots(self) -> None:
        schema = self._schema("action-placement-registry")
        action_def = schema["$defs"]["action-rule"]
        self.assertIn("forbidden_slots", action_def["required"])

    def test_navigation_transition_schema_registered_in_contracts(self) -> None:
        self.assertIn("navigation-transition-registry", self.contracts["document_types"])

    def test_screen_blueprint_schema_registered_in_contracts(self) -> None:
        self.assertIn("screen-blueprint", self.contracts["document_types"])


if __name__ == "__main__":
    unittest.main()
