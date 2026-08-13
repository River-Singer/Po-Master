"""Integration tests for validate_frontend_delivery page-composition cross-checks.

Phase 3 fail-closed gate: Screen Blueprints must reference registered templates,
slots, and actions; navigation transitions must reference known pages.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self._write_lifecycle()
        self._write_baseline()
        self._write_process_interface()
        self._write_index()

    def _write_lifecycle(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/00_lifecycle.yaml",
            {"schema_version": 3, "document_type": "frontend-lifecycle", "blueprint_sha256": BASELINE_SHA, "tracks": {}},
        )

    def _write_baseline(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/00_input/blueprint-baseline.yaml",
            {"schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"sha256": BASELINE_SHA}},
        )

    def _write_process_interface(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml",
            {
                "schema_version": 3,
                "document_type": "process-task-interface-model",
                "blueprint_sha256": BASELINE_SHA,
                "pages": [{"id": "PAGE.A", "name": "A"}, {"id": "PAGE.B", "name": "B"}],
                "processes": [], "tasks": [], "scenes": [], "states": [], "transitions": [],
            },
        )

    def _write_index(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/index.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-output-index",
                "machine_source_paths": [
                    {"path": "outputs/frontend/10_planned/00_lifecycle.yaml", "document_type": "frontend-lifecycle"},
                    {"path": "outputs/frontend/00_input/blueprint-baseline.yaml", "document_type": "blueprint-baseline"},
                    {"path": "outputs/frontend/10_planned/02_process-task-interface.yaml", "document_type": "process-task-interface-model"},
                    {"path": "outputs/frontend/10_planned/page-template-registry.yaml", "document_type": "page-template-registry"},
                    {"path": "outputs/frontend/10_planned/page-anatomy-registry.yaml", "document_type": "page-anatomy-registry"},
                    {"path": "outputs/frontend/10_planned/action-placement-registry.yaml", "document_type": "action-placement-registry"},
                    {"path": "outputs/frontend/10_planned/navigation-transition-registry.yaml", "document_type": "navigation-transition-registry"},
                    {"path": "outputs/frontend/10_planned/screen-blueprints/<page-id>.yaml", "document_type": "screen-blueprint"},
                ],
            },
        )

    def write_registries(self, templates=None, slots=None, actions=None, transitions=None) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/page-template-registry.yaml",
            {"schema_version": 1, "document_type": "page-template-registry", "blueprint_sha256": BASELINE_SHA, "templates": templates or []},
        )
        _write_yaml(
            self.root / "outputs/frontend/10_planned/page-anatomy-registry.yaml",
            {"schema_version": 1, "document_type": "page-anatomy-registry", "blueprint_sha256": BASELINE_SHA, "slots": slots or []},
        )
        _write_yaml(
            self.root / "outputs/frontend/10_planned/action-placement-registry.yaml",
            {"schema_version": 1, "document_type": "action-placement-registry", "blueprint_sha256": BASELINE_SHA, "actions": actions or []},
        )
        _write_yaml(
            self.root / "outputs/frontend/10_planned/navigation-transition-registry.yaml",
            {"schema_version": 1, "document_type": "navigation-transition-registry", "blueprint_sha256": BASELINE_SHA, "transitions": transitions or []},
        )

    def write_screen_blueprint(self, page_id: str, template_id: str, slots: dict | None = None, actions: list | None = None) -> None:
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        _write_yaml(
            sb_dir / f"{page_id}.yaml",
            {
                "schema_version": 1,
                "document_type": "screen-blueprint",
                "blueprint_sha256": BASELINE_SHA,
                "page": {
                    "id": page_id,
                    "status": "APPROVED",
                    "template": {"id": template_id},
                    "regions": [{"id": "REGION.PAGE_HEADER", "slots": slots or {}}],
                    "states": ["ready"],
                    "actions": actions or [],
                    "api_requirements": [],
                },
            },
        )


class PageCompositionValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_module("vf_pc", VALIDATOR)
        self.contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))

    def _validate(self) -> list[str]:
        index = yaml.safe_load((self.fixture.root / "outputs/frontend/index.yaml").read_text(encoding="utf-8"))
        return self.validator.validate_project(self.fixture.root, index, self.contracts).errors

    def test_no_page_composition_registries_is_silent(self) -> None:
        # Remove registry files so gate is silent
        for name in ("page-template-registry", "page-anatomy-registry", "action-placement-registry", "navigation-transition-registry"):
            path = self.fixture.root / f"outputs/frontend/10_planned/{name}.yaml"
            if path.is_file():
                path.unlink()
        errors = self._validate()
        self.assertFalse(any("page-template" in e for e in errors))

    def test_valid_screen_blueprint_passes(self) -> None:
        self.fixture.write_registries(
            templates=[{"id": "PAGE.LIST", "name_zh": "列表页", "regions": ["REGION.PAGE_HEADER"], "slot_order": ["PAGE_SLOT.TITLE"]}],
            slots=[{"id": "PAGE_SLOT.TITLE", "name_zh": "标题", "allowed_component_categories": ["typography"]}],
            actions=[{"id": "ACTION.CREATE", "default_slot": "PAGE_SLOT.PRIMARY_ACTIONS", "priority": "primary", "forbidden_slots": []}],
        )
        self.fixture.write_screen_blueprint("PAGE.A", "PAGE.LIST", slots={"PAGE_SLOT.TITLE": {}}, actions=[{"action": "ACTION.CREATE"}])
        errors = [e for e in self._validate() if "screen-blueprints/PAGE.A.yaml" in e]
        self.assertEqual(errors, [])

    def test_unregistered_template_is_rejected(self) -> None:
        self.fixture.write_registries(templates=[])
        self.fixture.write_screen_blueprint("PAGE.A", "PAGE.UNKNOWN")
        errors = [e for e in self._validate() if "page.template.id" in e]
        self.assertTrue(errors)
        self.assertIn("PAGE.UNKNOWN", errors[0])

    def test_unregistered_slot_is_rejected(self) -> None:
        self.fixture.write_registries(slots=[])
        self.fixture.write_screen_blueprint("PAGE.A", "TODO:", slots={"PAGE_SLOT.UNKNOWN": {}})
        errors = [e for e in self._validate() if "未登记 slot" in e]
        self.assertTrue(errors)
        self.assertIn("PAGE_SLOT.UNKNOWN", errors[0])

    def test_unregistered_action_is_rejected(self) -> None:
        self.fixture.write_registries(actions=[])
        self.fixture.write_screen_blueprint("PAGE.A", "TODO:", actions=[{"action": "ACTION.UNKNOWN"}])
        errors = [e for e in self._validate() if "未登记 action" in e]
        self.assertTrue(errors)
        self.assertIn("ACTION.UNKNOWN", errors[0])

    def test_forbidden_slot_override_is_rejected(self) -> None:
        self.fixture.write_registries(
            actions=[{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION", "priority": "secondary", "forbidden_slots": ["PAGE_SLOT.PRIMARY_ACTIONS"]}],
        )
        self.fixture.write_screen_blueprint("PAGE.A", "TODO:", actions=[{"action": "ACTION.BACK", "slot": "PAGE_SLOT.PRIMARY_ACTIONS"}])
        errors = [e for e in self._validate() if "禁止使用 slot" in e]
        self.assertTrue(errors)

    def test_todo_values_are_skipped(self) -> None:
        self.fixture.write_registries()
        self.fixture.write_screen_blueprint("PAGE.A", "TODO: template", actions=[{"action": "TODO: action"}])
        errors = [e for e in self._validate() if "screen-blueprints/PAGE.A.yaml" in e]
        self.assertEqual(errors, [])

    def test_navigation_transition_unknown_page_is_rejected(self) -> None:
        self.fixture.write_registries(
            transitions=[{"id": "NAV.A_TO_C", "from": "PAGE.A", "to": "PAGE.UNKNOWN", "trigger": "ACTION.VIEW", "back_behavior": "restore-source-context"}],
        )
        errors = [e for e in self._validate() if "navigation-transition" in e]
        self.assertTrue(errors)
        self.assertIn("PAGE.UNKNOWN", errors[0])


if __name__ == "__main__":
    unittest.main()
