"""Integration tests for validate_frontend_delivery PR5 structural YAML gates.

Covers the two new cross-document checks added in PR5:

- component-registry spec-source dual-path check (vendor_ref needs vendor_api_ref;
  self_built_spec needs self_built_spec_url).
- api-requirement-registry migration-path check for deprecated/sunset lifecycles.

Both are opt-in via file presence: the functions accept a documents dict and are
silent when the relevant registry is absent.
"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ValidateFrontendDeliveryPR5Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.validator = _load_module("validate_frontend_delivery_pr5", VALIDATOR_SCRIPT)

    # --- component spec-source dual-path -----------------------------

    def test_vendor_ref_without_vendor_api_ref_blocks(self) -> None:
        docs = {
            "outputs/frontend/10_planned/component-registry.yaml": {
                "document_type": "component-registry",
                "schema_version": 1,
                "components": [
                    {"capability_id": "CONTROL.BUTTON", "spec_source": "vendor_ref"},
                ],
            },
        }
        errors = self.validator._cross_check_component_vendor_path(docs)
        self.assertTrue(errors)
        self.assertTrue(any("CONTROL.BUTTON" in e and "vendor_api_ref" in e for e in errors), errors)

    def test_vendor_ref_with_vendor_api_ref_passes(self) -> None:
        docs = {
            "outputs/frontend/10_planned/component-registry.yaml": {
                "document_type": "component-registry",
                "schema_version": 1,
                "components": [
                    {
                        "capability_id": "CONTROL.BUTTON",
                        "spec_source": "vendor_ref",
                        "vendor_api_ref": ["https://example.com/button"],
                    },
                ],
            },
        }
        errors = self.validator._cross_check_component_vendor_path(docs)
        self.assertEqual(errors, [], errors)

    def test_self_built_spec_without_url_blocks(self) -> None:
        docs = {
            "outputs/frontend/10_planned/component-registry.yaml": {
                "document_type": "component-registry",
                "schema_version": 1,
                "components": [
                    {"capability_id": "CONTROL.CUSTOM", "spec_source": "self_built_spec"},
                ],
            },
        }
        errors = self.validator._cross_check_component_vendor_path(docs)
        self.assertTrue(errors)
        self.assertTrue(any("CONTROL.CUSTOM" in e and "self_built_spec_url" in e for e in errors), errors)

    def test_self_built_spec_with_url_passes(self) -> None:
        docs = {
            "outputs/frontend/10_planned/component-registry.yaml": {
                "document_type": "component-registry",
                "schema_version": 1,
                "components": [
                    {
                        "capability_id": "CONTROL.CUSTOM",
                        "spec_source": "self_built_spec",
                        "self_built_spec_url": "doc/spec.md",
                    },
                ],
            },
        }
        errors = self.validator._cross_check_component_vendor_path(docs)
        self.assertEqual(errors, [], errors)

    def test_component_vendor_path_silent_when_registry_absent(self) -> None:
        errors = self.validator._cross_check_component_vendor_path({})
        self.assertEqual(errors, [])

    def test_pre_pr5_component_without_spec_source_is_silent(self) -> None:
        # Backward compatibility: entries that do not declare spec_source are skipped.
        docs = {
            "outputs/frontend/10_planned/component-registry.yaml": {
                "document_type": "component-registry",
                "schema_version": 1,
                "components": [
                    {"capability_id": "CONTROL.LEGACY"},
                ],
            },
        }
        errors = self.validator._cross_check_component_vendor_path(docs)
        self.assertEqual(errors, [], errors)

    # --- api migration path for deprecated/sunset lifecycles -------------

    def test_deprecated_api_without_migration_path_blocks(self) -> None:
        docs = {
            "outputs/frontend/10_planned/api-requirement-registry.yaml": {
                "document_type": "api-requirement-registry",
                "schema_version": 1,
                "requirements": [
                    {"id": "API_REQ.X.GET", "api_lifecycle": "deprecated"},
                ],
            },
        }
        errors = self.validator._cross_check_api_migration_path(docs)
        self.assertTrue(errors)
        self.assertTrue(any("API_REQ.X.GET" in e and "migration_path" in e for e in errors), errors)

    def test_sunset_api_without_migration_path_blocks(self) -> None:
        docs = {
            "outputs/frontend/10_planned/api-requirement-registry.yaml": {
                "document_type": "api-requirement-registry",
                "schema_version": 1,
                "requirements": [
                    {"id": "API_REQ.X.POST", "api_lifecycle": "sunset"},
                ],
            },
        }
        errors = self.validator._cross_check_api_migration_path(docs)
        self.assertTrue(errors)
        self.assertTrue(any("API_REQ.X.POST" in e and "migration_path" in e for e in errors), errors)

    def test_deprecated_api_with_migration_path_passes(self) -> None:
        docs = {
            "outputs/frontend/10_planned/api-requirement-registry.yaml": {
                "document_type": "api-requirement-registry",
                "schema_version": 1,
                "requirements": [
                    {"id": "API_REQ.X.GET", "api_lifecycle": "deprecated", "migration_path": "Migrate to V2"},
                ],
            },
        }
        errors = self.validator._cross_check_api_migration_path(docs)
        self.assertEqual(errors, [], errors)

    def test_proposed_api_does_not_require_migration_path(self) -> None:
        docs = {
            "outputs/frontend/10_planned/api-requirement-registry.yaml": {
                "document_type": "api-requirement-registry",
                "schema_version": 1,
                "requirements": [
                    {"id": "API_REQ.X.GET", "api_lifecycle": "proposed"},
                ],
            },
        }
        errors = self.validator._cross_check_api_migration_path(docs)
        self.assertEqual(errors, [], errors)

    def test_api_migration_path_silent_when_registry_absent(self) -> None:
        errors = self.validator._cross_check_api_migration_path({})
        self.assertEqual(errors, [])


class ValidateSchemaPatternTests(unittest.TestCase):
    """JSON Schema pattern/format enforcement (batch 3) — the capability_id
    hyphen hole from the component-provenance audit."""

    def setUp(self) -> None:
        self.validator = _load_module("validate_schema_pattern", VALIDATOR_SCRIPT)
        contracts_path = (
            PACKAGE_ROOT
            / "components/what-frontend-coding-should-do/references/schemas/document-contracts.json"
        )
        self.contracts = json.loads(contracts_path.read_text(encoding="utf-8"))

    def _component_doc(self, capability_id: str) -> dict:
        return {
            "document_type": "component-registry",
            "schema_version": 1,
            "blueprint_sha256": "a" * 64,
            "components": [{"capability_id": capability_id, "name_zh": "x", "category": "system"}],
        }

    def test_capability_id_hyphen_blocked_by_pattern(self) -> None:
        doc = self._component_doc("SYSTEM.APP-CLIENT")
        errors = self.validator.validate_document("component-registry", doc, self.contracts)
        self.assertTrue(any("does not match" in e for e in errors), errors)

    def test_capability_id_underscore_passes(self) -> None:
        doc = self._component_doc("SYSTEM.APP_CLIENT")
        errors = self.validator.validate_document("component-registry", doc, self.contracts)
        self.assertFalse(any("does not match" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
