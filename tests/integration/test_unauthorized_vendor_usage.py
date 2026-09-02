"""Integration tests for scan_unauthorized_vendor_usage.py (Phase 1).

Vendor Adapter 强制分层: business pages (src/features/**, src/pages/**,
src/views/**) must not import high-risk third-party libraries directly - they
import the project wrapper (Master*). Only the declared adapter_dir may import
the vendor. This scanner is the maintain-phase enforcement of that rule.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
SCANNER_SCRIPT = SCRIPTS / "scan_unauthorized_vendor_usage.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _VendorFixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        planned = tmp / "outputs/frontend/10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        (planned / "vendor-adapter-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "vendor-adapter-registry",
            "blueprint_sha256": "a" * 64,
            "libraries": [
                {"library": "ag-grid", "adapter_dir": "src/shared/grid",
                 "direct_usage_in_business_pages": "forbidden"},
            ],
        }), encoding="utf-8")
        (tmp / "src/features/orders").mkdir(parents=True, exist_ok=True)
        (tmp / "src/shared/grid").mkdir(parents=True, exist_ok=True)

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class UnauthorizedVendorUsageScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _VendorFixture(Path(self.tmp.name))
        self.scanner = _load_module("scan_unauthorized_vendor_usage", SCANNER_SCRIPT)

    def test_direct_vendor_import_in_business_page_is_violation(self) -> None:
        self.fixture.write("src/features/orders/OrderGrid.vue", (
            "<script setup lang=\"ts\">\n"
            "import { Grid } from 'ag-grid-community'\n"
            "import { ref } from 'vue'\n"
            "</script>\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0]["vendor"], "ag-grid")
        self.assertIn("ag-grid-community", violations[0]["specifier"])
        self.assertEqual(violations[0]["file"], "src/features/orders/OrderGrid.vue")

    def test_adapter_dir_is_exempt(self) -> None:
        # The adapter dir is the one place allowed to import the vendor directly.
        self.fixture.write("src/shared/grid/MasterEditableGrid.ts", (
            "import { Grid } from 'ag-grid-community'\n"
            "export class MasterEditableGrid {}\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertEqual(violations, [])

    def test_non_vendor_import_is_not_a_violation(self) -> None:
        self.fixture.write("src/features/orders/OrderGrid.vue", (
            "import { ref } from 'vue'\n"
            "import { useRoute } from 'vue-router'\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertEqual(violations, [])

    def test_scoped_and_subpath_imports_caught(self) -> None:
        self.fixture.write("src/pages/Report.vue", (
            "import { useECharts } from 'echarts/core'\n"
            "import 'echarts/charts/LineChart'\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertTrue(any(v["vendor"] == "echarts" for v in violations), violations)

    def test_test_files_are_excluded(self) -> None:
        # 复盘 §7.4：测试文件 import vendor 正是其职责（测适配器就得引原库），
        # 统一按 scan_shared.is_test_path 口径排除（文件名 + __tests__ 目录段）。
        self.fixture.write("src/features/__tests__/grid.spec.ts", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        self.fixture.write("src/features/orders/grid.test.ts", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertEqual(violations, [])
        # 排除口径不得过宽：非测试业务文件仍必须报。
        self.fixture.write("src/features/orders/OrderGrid.vue", (
            "import { Grid } from 'ag-grid-community'\n"
        ))
        violations = self.scanner.scan_unauthorized_vendor_usage(self.fixture.root)
        self.assertEqual(len(violations), 1, violations)

    def test_no_business_source_yields_no_violations(self) -> None:
        self.assertEqual(self.scanner.scan_unauthorized_vendor_usage(self.fixture.root), [])


if __name__ == "__main__":
    unittest.main()
