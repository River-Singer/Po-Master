"""Integration tests for external-truth alignment + provenance warnings (批次5).

覆盖：
- _cross_check_external_truth（复盘 §二.4）：opt-in by file existence × 机制内
  fail-closed——索引缺失静默、不可解析/结构不符阻断、mock-contract 端点必须
  命中 openapi-index 的 path/operation_id。
- _collect_provenance_warnings（复盘 §二.5）：无出处/低置信字段如实上报
  warnings 通道。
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
INDEX_PATH = "outputs/frontend/00_input/external-truth/openapi-index.yaml"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExternalTruthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.validator = _load_module("vf_et", VALIDATOR)

    def _write_index(self, text: str | None = None, data: dict | None = None) -> None:
        path = self.root / INDEX_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            path.write_text(text, encoding="utf-8")
        else:
            path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def _write_mock_contract(self, endpoints: list[str]) -> None:
        path = self.root / "outputs/frontend/10_planned/mock-contract.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.dump({
            "schema_version": 1,
            "document_type": "mock-contract",
            "blueprint_sha256": BASELINE_SHA,
            "scenarios": [
                {"endpoint": endpoint, "scenario_id": f"s{i}", "contract_version": "1.0.0", "status": "active"}
                for i, endpoint in enumerate(endpoints)
            ],
        }, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def _documents(self) -> dict:
        path = self.root / "outputs/frontend/10_planned/mock-contract.yaml"
        if not path.is_file():
            return {}
        return {path.relative_to(self.root).as_posix(): yaml.safe_load(path.read_text(encoding="utf-8"))}

    def test_silent_when_index_absent(self) -> None:
        self._write_mock_contract(["/api/v1/ghost"])
        self.assertEqual([], self.validator._cross_check_external_truth(self.root, self._documents()))

    def test_unparseable_index_fails_closed(self) -> None:
        self._write_index(text = "endpoints: [oops\n  bad: : :")
        errors = self.validator._cross_check_external_truth(self.root, {})
        self.assertEqual(1, len(errors), errors)
        self.assertIn("不可解析", errors[0])

    def test_bad_structure_fails_closed(self) -> None:
        self._write_index(data={"not_endpoints": []})
        errors = self.validator._cross_check_external_truth(self.root, {})
        self.assertEqual(1, len(errors), errors)
        self.assertIn("结构不符", errors[0])

    def test_endpoint_entry_without_path_fails_closed(self) -> None:
        self._write_index(data={"endpoints": [{"method": "get"}]})
        errors = self.validator._cross_check_external_truth(self.root, {})
        self.assertTrue(any("缺少 path" in e for e in errors), errors)

    def test_duplicate_path_fails_closed(self) -> None:
        self._write_index(data={"endpoints": [{"path": "/a"}, {"path": "/a"}]})
        errors = self.validator._cross_check_external_truth(self.root, {})
        self.assertTrue(any("重复登记" in e for e in errors), errors)

    def test_mock_endpoint_matching_path_or_operation_id_passes(self) -> None:
        self._write_index(data={"endpoints": [
            {"path": "/api/v1/equipment/list", "method": "get", "operation_id": "listEquipment"},
            {"path": "/api/v1/buc/detail", "method": "post"},
        ]})
        self._write_mock_contract(["/api/v1/equipment/list", "listEquipment", "/api/v1/buc/detail"])
        self.assertEqual([], self.validator._cross_check_external_truth(self.root, self._documents()))

    def test_fabricated_mock_endpoint_is_rejected(self) -> None:
        self._write_index(data={"endpoints": [{"path": "/api/v1/equipment/list", "operation_id": "listEquipment"}]})
        self._write_mock_contract(["/partlist/import/buc", "listEquipment"])
        errors = self.validator._cross_check_external_truth(self.root, self._documents())
        self.assertEqual(1, len(errors), errors)
        self.assertIn("/partlist/import/buc", errors[0])
        self.assertIn("臆造端点", errors[0])

    def test_todo_endpoint_placeholder_skipped(self) -> None:
        self._write_index(data={"endpoints": [{"path": "/a"}]})
        self._write_mock_contract(["TODO: declare endpoint"])
        self.assertEqual([], self.validator._cross_check_external_truth(self.root, self._documents()))


class ProvenanceWarningsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.validator = _load_module("vf_pw", VALIDATOR)

    def _check(self, fields: list[dict]) -> list[str]:
        document = {"document_type": "field-semantic-registry", "fields": fields}
        return self.validator._collect_provenance_warnings({"f.yaml": document})

    def test_filled_meaning_without_evidence_warns(self) -> None:
        warnings = self._check([{"id": "FIELD.A.NAME", "business_meaning": "设备名称"}])
        self.assertEqual(1, len(warnings), warnings)
        self.assertIn("无出处条目", warnings[0])

    def test_inferred_and_question_levels_warn(self) -> None:
        warnings = self._check([
            {"id": "FIELD.A.X", "business_meaning": "x", "evidence_level": "I"},
            {"id": "FIELD.A.Y", "business_meaning": "y", "evidence_level": "Q"},
        ])
        self.assertEqual(2, len(warnings), warnings)
        self.assertTrue(all("低置信条目" in w for w in warnings))

    def test_spec_evidence_and_todo_meaning_stay_silent(self) -> None:
        warnings = self._check([
            {"id": "FIELD.A.OK", "business_meaning": "ok", "evidence_level": "S"},
            {"id": "FIELD.A.TODO", "business_meaning": "TODO: declare business meaning"},
            {"id": "FIELD.A.EMPTY_MEANING", "business_meaning": "", "evidence_level": ""},
        ])
        self.assertEqual(warnings, [])

    def test_other_documents_ignored(self) -> None:
        warnings = self.validator._collect_provenance_warnings({
            "x.yaml": {"document_type": "data-model-registry", "fields": [{"id": "F"}]},
        })
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
