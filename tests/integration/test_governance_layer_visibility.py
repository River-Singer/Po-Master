from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"

_SPEC = importlib.util.spec_from_file_location("vf_visibility_test", VALIDATOR)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules["vf_visibility_test"] = _MODULE
_SPEC.loader.exec_module(_MODULE)


class OptInVisibilityTests(unittest.TestCase):
    """任务2 PR2: opt-in 治理层非阻断可见性通道（按 phase 区分）。"""

    def test_expected_layers_cumulative(self) -> None:
        """应采纳层按 phase 累积：当前 phase 及其之前所有 phase 的层并集。"""
        planning = _MODULE._expected_opt_in_layers("planning")
        self.assertEqual(planning, {
            "readiness_dimensions", "page_spec", "interaction_contracts",
            "style_governance", "api_migration_path",
        })
        # trellis-implementation = planning + component_vendor_path + gap_checklist
        impl = _MODULE._expected_opt_in_layers("trellis-implementation")
        self.assertEqual(impl, planning | {"component_vendor_path", "gap_checklist"})
        # COMPLETED = 全部 13 个 opt-in 层
        completed = _MODULE._expected_opt_in_layers("COMPLETED")
        self.assertEqual(len(completed), 13)
        # 未知 phase 保守视为 planning
        self.assertEqual(_MODULE._expected_opt_in_layers("nonexistent-phase"), planning)

    def test_completed_all_absent_reports_all(self) -> None:
        """COMPLETED + 全部 opt-in artifact 缺失 -> 13 条 warning，不阻断。"""
        with tempfile.TemporaryDirectory() as tmp:
            warnings = _MODULE._collect_opt_in_visibility(Path(tmp), {}, "COMPLETED")
            self.assertEqual(len(warnings), 13)
            self.assertTrue(all("应采纳未采纳" in w for w in warnings))

    def test_planning_reports_only_planning_layers(self) -> None:
        """planning 阶段只报 planning 期缺失层，不报 maintain 期层。"""
        with tempfile.TemporaryDirectory() as tmp:
            warnings = _MODULE._collect_opt_in_visibility(Path(tmp), {}, "planning")
            self.assertEqual(len(warnings), 5)
            for layer in ("readiness_dimensions", "page_spec", "interaction_contracts", "style_governance", "api_migration_path"):
                self.assertTrue(any(layer in w for w in warnings), f"{layer} 应上报")
            # maintain 期层在 planning 阶段不报（合法早期）
            self.assertFalse(any("observability" in w for w in warnings))
            self.assertFalse(any("security" in w for w in warnings))

    def test_artifact_present_suppresses_warning(self) -> None:
        """artifact 存在（采纳）则不报 warning；同 phase 其他缺失层仍报。"""
        with tempfile.TemporaryDirectory() as tmp:
            docs = {"x": {"document_type": "component-registry"}}
            warnings = _MODULE._collect_opt_in_visibility(Path(tmp), docs, "trellis-implementation")
            # component-registry 在 -> component_vendor_path 不报
            self.assertFalse(any("component_vendor_path" in w for w in warnings), warnings)
            # gap_checklist 仍缺失 -> 报
            self.assertTrue(any("gap_checklist" in w for w in warnings))

    def test_file_based_artifact_presence(self) -> None:
        """文件类 artifact（page-readiness-registry.yaml）存在则不报。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "outputs" / "frontend" / "10_planned").mkdir(parents=True)
            (root / "outputs" / "frontend" / "10_planned" / "page-readiness-registry.yaml").write_text("{}", encoding="utf-8")
            warnings = _MODULE._collect_opt_in_visibility(root, {}, "planning")
            self.assertFalse(any("page_spec" in w for w in warnings), warnings)
            # 其他 planning 层仍缺失 -> 报
            self.assertTrue(any("readiness_dimensions" in w for w in warnings))

    def test_visibility_non_blocking(self) -> None:
        """warnings 不进 errors：ValidationResult.errors 与 warnings 分离，warnings 不影响 ok。"""
        result = _MODULE.ValidationResult(errors=["e1"], warnings=["w1"])
        self.assertEqual(result.errors, ["e1"])
        self.assertEqual(result.warnings, ["w1"])
        self.assertFalse(result.ok)  # errors 存在 -> not ok
        result_clean = _MODULE.ValidationResult(errors=[], warnings=["w1", "w2"])
        self.assertTrue(result_clean.ok)  # warnings 不影响 ok
        self.assertEqual(len(result_clean.warnings), 2)


if __name__ == "__main__":
    unittest.main()
