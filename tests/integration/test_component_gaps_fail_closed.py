"""Integration tests for the 禁止自造组件 fail-closed gate (Phase 1).

Verifies the three enforcement points all agree that a Screen Blueprint
referencing an unregistered component is blocking:

* compile_frontend_component_gaps.derive_component_gaps / find_unregistered_component_refs
* validate_frontend_delivery._cross_check_component_usage (no_unregistered_component_usage)
* manage_frontend_lifecycle._component_approval_errors (P2 authorization helper)

And that a high-risk referenced component that is registered but not APPROVED in
the component-selection-register is also blocking (the POC gate).
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
GAPS_SCRIPT = SCRIPTS / "compile_frontend_component_gaps.py"
VALIDATOR_SCRIPT = SCRIPTS / "validate_frontend_delivery.py"
LIFECYCLE_SCRIPT = SCRIPTS / "manage_frontend_lifecycle.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _GapFixture:
    """A project tree with a component-registry, pattern-registry, one screen
    blueprint referencing one registered pattern, one registered control, one
    unregistered control (gap), and one high-risk registered-but-not-approved grid."""

    def __init__(self, tmp: Path):
        self.root = tmp
        planned = tmp / "outputs/frontend/10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        (planned / "screen-blueprints").mkdir(parents=True, exist_ok=True)
        self._write(planned / "component-registry.yaml", {
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": BASELINE_SHA,
            "components": [
                {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control",
                 "canonical_implementation": {"component": "MasterButton", "import": "@/shared/ui", "file": "src/shared/ui/control/MasterButton.vue"}},
                {"capability_id": "DATA.EDITABLE_GRID", "name_zh": "可编辑表格", "category": "data",
                 "canonical_implementation": {"component": "MasterEditableGrid", "import": "@/shared/ui", "file": "src/shared/ui/data/MasterEditableGrid.vue"}},
            ],
        })
        self._write(planned / "pattern-registry.yaml", {
            "schema_version": 1, "document_type": "pattern-registry",
            "blueprint_sha256": BASELINE_SHA,
            "patterns": [
                {"id": "PATTERN.PAGE_HEADER", "name_zh": "页头", "composes": ["CONTROL.BUTTON"]},
            ],
        })
        self._write(planned / "component-selection-register.yaml", {
            "schema_version": 1, "document_type": "component-selection-register",
            "blueprint_sha256": BASELINE_SHA,
            "component_selections": [], "component_gaps": [],
        })
        self._write(planned / "screen-blueprints/PAGE.X.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.X",
                "template": {"id": "PAGE.LIST"},
                "regions": [
                    {"id": "REGION.PAGE_HEADER", "component": "PATTERN.PAGE_HEADER"},
                    {"id": "REGION.CONTENT", "component": "CONTROL.BUTTON"},
                    {"id": "REGION.GRID", "component": "DATA.EDITABLE_GRID"},
                    {"id": "REGION.FOOTER", "component": "CONTROL.MADE_UP"},
                ],
                "states": ["loading", "ready"],
            },
        })

    @staticmethod
    def _write(path: Path, doc: dict) -> None:
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class ComponentGapsFailClosedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _GapFixture(Path(self.tmp.name))
        self.gaps = _load_module("compile_frontend_component_gaps", GAPS_SCRIPT)
        self.validator = _load_module("validate_frontend_delivery_v3_for_gaps_test", VALIDATOR_SCRIPT)

    def test_derive_component_gaps_for_unregistered_reference(self) -> None:
        gaps = self.gaps.derive_component_gaps(self.fixture.root)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["requested_semantic"], "CONTROL.MADE_UP")
        self.assertEqual(gaps[0]["status"], "awaiting-design-system-review")
        self.assertIn("PAGE.X", gaps[0]["reason"])

    def test_registered_references_are_not_gaps(self) -> None:
        gaps = self.gaps.derive_component_gaps(self.fixture.root)
        semantics = {g["requested_semantic"] for g in gaps}
        self.assertNotIn("PATTERN.PAGE_HEADER", semantics)
        self.assertNotIn("CONTROL.BUTTON", semantics)
        self.assertNotIn("DATA.EDITABLE_GRID", semantics)

    def test_find_unregistered_component_refs_is_blocking(self) -> None:
        refs = self.gaps.find_unregistered_component_refs(self.fixture.root)
        self.assertEqual(len(refs), 1)
        self.assertIn("CONTROL.MADE_UP", refs[0])
        self.assertIn("禁止自造组件", refs[0])

    def test_compile_component_gaps_merges_into_selection_register(self) -> None:
        self.gaps.compile_component_gaps(self.fixture.root)
        register = json.loads(
            (self.fixture.root / "outputs/frontend/10_planned/component-selection-register.yaml").read_text(encoding="utf-8")
        )
        gap_semantics = {g["requested_semantic"] for g in register["component_gaps"]}
        self.assertIn("CONTROL.MADE_UP", gap_semantics)

    def test_validator_cross_check_flags_unregistered_component(self) -> None:
        documents = {
            f.relative_to(self.fixture.root).as_posix(): json.loads(f.read_text(encoding="utf-8"))
            for f in (self.fixture.root / "outputs/frontend/10_planned").rglob("*.yaml")
        }
        errors = self.validator._cross_check_component_usage(documents)
        self.assertTrue(any("CONTROL.MADE_UP" in e and "禁止自造组件" in e for e in errors), errors)

    def test_p2_gate_blocks_unregistered_and_unapproved_high_risk(self) -> None:
        lifecycle = _load_module("manage_frontend_lifecycle_for_gaps_test", LIFECYCLE_SCRIPT)
        errors = lifecycle._component_approval_errors(self.fixture.root)
        # Unregistered CONTROL.MADE_UP blocks.
        self.assertTrue(any("CONTROL.MADE_UP" in e for e in errors), errors)
        # High-risk DATA.EDITABLE_GRID referenced but not APPROVED blocks.
        self.assertTrue(any("DATA.EDITABLE_GRID" in e and "APPROVED" in e for e in errors), errors)

    def test_clean_fixture_has_no_blocking_errors(self) -> None:
        """When every reference is registered and high-risk components are APPROVED,
        the gate produces no blocking errors."""
        # Approve the grid in the selection register and drop the unregistered ref.
        planned = self.fixture.root / "outputs/frontend/10_planned"
        register = json.loads((planned / "component-selection-register.yaml").read_text(encoding="utf-8"))
        register["component_selections"] = [
            {"capability_id": "DATA.EDITABLE_GRID", "name_zh": "可编辑表格", "category": "data", "status": "APPROVED"},
        ]
        (planned / "component-selection-register.yaml").write_text(
            json.dumps(register, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        sb = json.loads((planned / "screen-blueprints/PAGE.X.yaml").read_text(encoding="utf-8"))
        sb["page"]["regions"] = [r for r in sb["page"]["regions"] if r["component"] != "CONTROL.MADE_UP"]
        (planned / "screen-blueprints/PAGE.X.yaml").write_text(
            json.dumps(sb, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        lifecycle = _load_module("manage_frontend_lifecycle_for_gaps_test_clean", LIFECYCLE_SCRIPT)
        errors = lifecycle._component_approval_errors(self.fixture.root)
        self.assertEqual([], errors, errors)

    # --- PR5: component spec-source dual-path P2 gate ---------------------

    def test_p2_gate_blocks_vendor_ref_without_vendor_api_ref(self) -> None:
        planned = self.fixture.root / "outputs/frontend/10_planned"
        reg = json.loads((planned / "component-registry.yaml").read_text(encoding="utf-8"))
        reg["components"] = [
            {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control",
             "spec_source": "vendor_ref",
             "canonical_implementation": {"component": "MasterButton", "import": "@/shared/ui", "file": "src/shared/ui/control/MasterButton.vue"}},
        ]
        (planned / "component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        lifecycle = _load_module("manage_frontend_lifecycle_pr5_vendor_missing_api", LIFECYCLE_SCRIPT)
        errors = lifecycle._component_approval_errors(self.fixture.root)
        self.assertTrue(
            any("CONTROL.BUTTON" in e and "vendor_api_ref" in e for e in errors),
            errors,
        )

    def test_p2_gate_blocks_self_built_without_self_built_spec_url(self) -> None:
        planned = self.fixture.root / "outputs/frontend/10_planned"
        reg = json.loads((planned / "component-registry.yaml").read_text(encoding="utf-8"))
        reg["components"] = [
            {"capability_id": "CONTROL.CUSTOM", "name_zh": "自定义", "category": "control",
             "spec_source": "self_built_spec",
             "canonical_implementation": {"component": "MasterCustom", "import": "@/shared/ui", "file": "src/shared/ui/control/MasterCustom.vue"}},
        ]
        (planned / "component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        lifecycle = _load_module("manage_frontend_lifecycle_pr5_self_built_missing_url", LIFECYCLE_SCRIPT)
        errors = lifecycle._component_approval_errors(self.fixture.root)
        self.assertTrue(
            any("CONTROL.CUSTOM" in e and "self_built_spec_url" in e for e in errors),
            errors,
        )


if __name__ == "__main__":
    unittest.main()
