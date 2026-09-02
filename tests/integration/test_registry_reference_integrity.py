"""Integration tests for registry reference-integrity gates (复盘 §二.1).

覆盖 validate_frontend_delivery 三个引用完整性检查：
- _cross_check_registry_reference_integrity: field-semantic-registry 的
  API_REQ.* 字段 id 前缀悬挂、data-model-registry 的 source_requirement_id /
  source_model_id 悬挂（引用完整性口径，裁定 D2）。
- _cross_check_component_demand: component-selection-register.component_demand
  的键重复 / 未登记 component_ref / 实现名冒用。
- _cross_check_page_composition 扩展: 蓝图 slot 必须登记在模板 slot_order。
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
BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _Fixture:
    """最小 v3 delivery fixture：lifecycle + baseline + index（按需挂文档）。"""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.entries: list[dict[str, str]] = []
        _write_yaml(
            self.root / "outputs/frontend/10_planned/00_lifecycle.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-lifecycle",
                "blueprint_sha256": BASELINE_SHA,
                "implementation_mode": "undecided",
                "tracks": {
                    "planning": {"state": "intake"},
                    "implementation": {"state": "not-started"},
                    "backend_contract": {"state": "not-applicable"},
                    "anatomy": {"state": "absent"},
                },
                "gates": {f"P{i}": {"state": "pending"} for i in range(8)},
            },
        )
        _write_json(
            self.root / "outputs/frontend/00_input/blueprint-baseline.yaml",
            {"schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"sha256": BASELINE_SHA, "id": "BP-1", "version": "1.0.0", "approval_state": "approved", "effective_state": "effective"}, "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"}, "scope_ids": [], "semantic_model": {}},
        )
        self.entries.append({"path": "outputs/frontend/00_input/blueprint-baseline.yaml", "document_type": "blueprint-baseline"})
        self._flush_index()

    def _flush_index(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/index.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-output-index",
                "machine_source_paths": self.entries,
            },
        )

    def add(self, relative: str, document_type: str, document: dict) -> None:
        document.setdefault("blueprint_sha256", BASELINE_SHA)
        _write_yaml(self.root / relative, document)
        self.entries.append({"path": relative, "document_type": document_type})
        self._flush_index()


class RegistryReferenceIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_module("vf_rri", VALIDATOR)

    def _validate(self) -> list[str]:
        index = yaml.safe_load((self.fixture.root / "outputs/frontend/index.yaml").read_text(encoding="utf-8"))
        contracts = json.loads(
            (PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas/document-contracts.json")
            .read_text(encoding="utf-8")
        )
        return self.validator.validate_project(self.fixture.root, index, contracts).errors

    def _write_api_registry(self, requirement_ids: list[str]) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/api-requirement-registry.yaml",
            "api-requirement-registry",
            {"schema_version": 1, "document_type": "api-requirement-registry",
             "requirements": [{"id": req_id} for req_id in requirement_ids]},
        )

    # ---- field-semantic-registry：API_REQ.* 前缀必须解析 ----

    def test_dangling_api_req_field_prefix_is_rejected(self) -> None:
        self._write_api_registry(["API_REQ.EQUIPMENT.LIST"])
        self.fixture.add(
            "outputs/frontend/10_planned/field-semantic-registry.yaml",
            "field-semantic-registry",
            {"schema_version": 1, "document_type": "field-semantic-registry",
             "fields": [{"id": "API_REQ.EQUIPMENT.FAKE.NAME"}, {"id": "API_REQ.EQUIPMENT.LIST.NAME"}]},
        )
        errors = [e for e in self._validate() if "前缀悬挂" in e]
        self.assertEqual(1, len(errors), errors)
        self.assertIn("API_REQ.EQUIPMENT.FAKE.NAME", errors[0])

    def test_field_prefix_and_field_shapes_are_accepted(self) -> None:
        self._write_api_registry(["API_REQ.EQUIPMENT.LIST_1"])
        self.fixture.add(
            "outputs/frontend/10_planned/field-semantic-registry.yaml",
            "field-semantic-registry",
            {"schema_version": 1, "document_type": "field-semantic-registry",
             "fields": [
                 {"id": "API_REQ.EQUIPMENT.LIST_1.NAME"},   # 带实例后缀的 requirement
                 {"id": "FIELD.EQUIPMENT.NAME"},            # 非 API_REQ 形态直接通过
             ]},
        )
        errors = [e for e in self._validate() if "前缀悬挂" in e]
        self.assertEqual(errors, [])

    def test_field_check_silent_when_api_registry_missing(self) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/field-semantic-registry.yaml",
            "field-semantic-registry",
            {"schema_version": 1, "document_type": "field-semantic-registry",
             "fields": [{"id": "API_REQ.NOPE.X.NAME"}]},
        )
        errors = [e for e in self._validate() if "前缀悬挂" in e]
        self.assertEqual(errors, [])

    # ---- data-model-registry：source_requirement_id / source_model_id ----

    def test_dangling_source_requirement_id_is_rejected(self) -> None:
        self._write_api_registry(["API_REQ.EQUIPMENT.LIST"])
        self.fixture.add(
            "outputs/frontend/10_planned/data-model-registry.yaml",
            "data-model-registry",
            {"schema_version": 1, "document_type": "data-model-registry",
             "models": [
                 {"id": "API_REQ.EQUIPMENT.LIST.DTO", "source_requirement_id": "API_REQ.EQUIPMENT.LIST"},
                 {"id": "M.1", "source_requirement_id": "API_REQ.GHOST.GET"},
             ]},
        )
        errors = [e for e in self._validate() if "source_requirement_id" in e and "悬挂" in e]
        self.assertEqual(1, len(errors), errors)
        self.assertIn("M.1", errors[0])

    def test_source_requirement_id_spec_and_model_shapes_accepted(self) -> None:
        self._write_api_registry([])
        self.fixture.add(
            "outputs/frontend/10_planned/data-model-registry.yaml",
            "data-model-registry",
            {"schema_version": 1, "document_type": "data-model-registry",
             "models": [
                 {"id": "M.SPEC", "source_requirement_id": "SPEC.EQUIPMENT.CH3"},
                 {"id": "M.NESTED", "source_requirement_id": "MODEL.EQUIPMENT.MAIN"},
                 {"id": "M.CHILD", "source_requirement_id": "M.SPEC"},
             ]},
        )
        errors = [e for e in self._validate() if "source_requirement_id" in e and "悬挂" in e]
        self.assertEqual(errors, [])

    def test_dangling_source_model_id_is_rejected(self) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/data-model-registry.yaml",
            "data-model-registry",
            {"schema_version": 1, "document_type": "data-model-registry",
             "models": [
                 {"id": "M.DOMAIN", "source_model_id": "M.MISSING.DTO"},
             ]},
        )
        errors = [e for e in self._validate() if "source_model_id" in e]
        self.assertEqual(1, len(errors), errors)

    def test_resolved_source_model_id_accepted(self) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/data-model-registry.yaml",
            "data-model-registry",
            {"schema_version": 1, "document_type": "data-model-registry",
             "models": [
                 {"id": "M.DTO"},
                 {"id": "M.DOMAIN", "source_model_id": "M.DTO"},
             ]},
        )
        errors = [e for e in self._validate() if "source_model_id" in e]
        self.assertEqual(errors, [])

    # ---- component_demand：重复 / 未登记 / 实现名冒用 ----

    def _write_registries_for_demand(self) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/component-registry.yaml",
            "component-registry",
            {"schema_version": 1, "document_type": "component-registry",
             "components": [
                 {"capability_id": "ACTION.BUTTON", "canonical_implementation": {"component": "MasterButton", "file": "src/shared/ui/MasterButton.vue"}},
             ]},
        )
        self.fixture.add(
            "outputs/frontend/10_planned/pattern-registry.yaml",
            "pattern-registry",
            {"schema_version": 1, "document_type": "pattern-registry",
             "patterns": [{"id": "PATTERN.FILTER_BAR"}]},
        )

    def _write_demand(self, rows: list[dict]) -> None:
        self.fixture.add(
            "outputs/frontend/10_planned/component-selection-register.yaml",
            "component-selection-register",
            {"schema_version": 1, "document_type": "component-selection-register", "component_demand": rows},
        )

    def test_duplicated_demand_key_is_rejected(self) -> None:
        self._write_registries_for_demand()
        row = {"page_id": "PAGE.A", "region_id": "REGION.TOOLBAR", "component_ref": "ACTION.BUTTON", "registered": True}
        self._write_demand([row, dict(row)])
        errors = [e for e in self._validate() if "重复条目" in e]
        self.assertEqual(1, len(errors), errors)

    def test_unregistered_component_ref_is_rejected(self) -> None:
        self._write_registries_for_demand()
        # 复盘 §二.1：协议 24 逐字禁止的臆造前缀（从未登记）。
        self._write_demand([
            {"page_id": "PAGE.A", "region_id": "REGION.GRID", "component_ref": "GRID.MASTER_EDITABLE_GRID", "registered": False},
        ])
        errors = [e for e in self._validate() if "未登记 component_ref" in e]
        self.assertEqual(1, len(errors), errors)
        self.assertIn("GRID.MASTER_EDITABLE_GRID", errors[0])

    def test_implementation_name_ref_is_rejected(self) -> None:
        self._write_registries_for_demand()
        self._write_demand([
            {"page_id": "PAGE.B", "region_id": "REGION.FORM", "component_ref": "MasterButton", "registered": False},
        ])
        errors = [e for e in self._validate() if "实现名而非 capability_id" in e]
        self.assertEqual(1, len(errors), errors)

    def test_registered_capability_and_pattern_refs_accepted(self) -> None:
        self._write_registries_for_demand()
        self._write_demand([
            {"page_id": "PAGE.A", "region_id": "REGION.TOOLBAR", "component_ref": "ACTION.BUTTON", "registered": True},
            {"page_id": "PAGE.A", "region_id": "REGION.FILTERS", "component_ref": "PATTERN.FILTER_BAR", "registered": True},
        ])
        errors = [
            e for e in self._validate()
            if "component_demand" in e and ("重复条目" in e or "未登记" in e or "实现名" in e)
        ]
        self.assertEqual(errors, [])

    def test_demand_check_silent_without_component_registry(self) -> None:
        # component-registry / pattern-registry 缺失（登记集为空）→ 未登记/冒用段静默。
        self._write_demand([
            {"page_id": "PAGE.A", "region_id": "REGION.GRID", "component_ref": "GRID.MASTER_EDITABLE_GRID", "registered": False},
        ])
        errors = [e for e in self._validate() if "未登记 component_ref" in e or "实现名" in e]
        self.assertEqual(errors, [])

    # ---- 蓝图 slot ⊆ 模板 slot_order（裁定 D4：slot_order 缺失静默）----

    def _write_template_and_blueprint(self, slot_order, slots: dict) -> None:
        template: dict = {"id": "PAGE.MASTER_DETAIL", "name_zh": "主从", "regions": ["REGION.PAGE_HEADER"]}
        if slot_order is not None:
            template["slot_order"] = slot_order
        self.fixture.add(
            "outputs/frontend/10_planned/page-template-registry.yaml",
            "page-template-registry",
            {"schema_version": 1, "document_type": "page-template-registry", "templates": [template]},
        )
        self.fixture.add(
            "outputs/frontend/10_planned/screen-blueprints/equipment.yaml",
            "screen-blueprint",
            {"schema_version": 1, "document_type": "screen-blueprint",
             "page": {"id": "PAGE.EQUIPMENT", "template": {"id": "PAGE.MASTER_DETAIL"},
                      "regions": [{"id": "REGION.MAIN", "slots": slots}]}},
        )

    def test_blueprint_slot_missing_from_template_slot_order_is_rejected(self) -> None:
        self._write_template_and_blueprint(
            ["PAGE_SLOT.TOOLBAR"],
            {"PAGE_SLOT.TOOLBAR": {"component": "ACTION.BUTTON"}, "PAGE_SLOT.STATUS": {"component": "ACTION.BUTTON"}},
        )
        errors = [e for e in self._validate() if "slot_order 中登记" in e]
        self.assertEqual(1, len(errors), errors)
        self.assertIn("PAGE_SLOT.STATUS", errors[0])

    def test_blueprint_slot_within_slot_order_accepted(self) -> None:
        self._write_template_and_blueprint(
            ["PAGE_SLOT.TOOLBAR"],
            {"PAGE_SLOT.TOOLBAR": {"component": "ACTION.BUTTON"}},
        )
        errors = [e for e in self._validate() if "slot_order 中登记" in e]
        self.assertEqual(errors, [])

    def test_template_without_slot_order_is_silent(self) -> None:
        self._write_template_and_blueprint(
            None,
            {"PAGE_SLOT.ANYTHING": {"component": "ACTION.BUTTON"}},
        )
        errors = [e for e in self._validate() if "slot_order 中登记" in e]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
