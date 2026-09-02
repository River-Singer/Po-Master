"""Integration tests for scan_css_violations.py (Phase 2).

Verifies the CSS/style governance scanner catches:
- !important usage.
- Hardcoded px values.
- Hardcoded hex / rgb colors.
- Global class definitions in page/feature files.
- Non-scoped <style> blocks in page Vue files.

Exempts src/styles/** and declared adapter dirs.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
SCANNER_SCRIPT = SCRIPTS / "scan_css_violations.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _CssFixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        planned = tmp / "outputs/frontend/10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        self._write(planned / "style-ownership-registry.yaml", {
            "schema_version": 1,
            "document_type": "style-ownership-registry",
            "blueprint_sha256": BASELINE_SHA,
            "global_entry": "src/styles/index.css",
            "token_entry": "src/styles/tokens.css",
            "token_source": "src/styles/tokens.json",
            "token_generation_command": "pnpm run tokens:build",
            "scoped_style_rule": "Vue <style scoped> only for page-local",
            "load_order": ["tokens", "reset", "base"],
            "style_entries": [],
            "layers": [
                {"scope": "design-token", "owner": "src/styles/tokens.css", "entry": "src/styles/tokens.css"},
            ],
            "third_party_style_owners": [],
        })
        self._write(planned / "vendor-adapter-registry.yaml", {
            "schema_version": 1,
            "document_type": "vendor-adapter-registry",
            "blueprint_sha256": BASELINE_SHA,
            "libraries": [
                {"library": "element-plus", "adapter_dir": "src/shared/element", "direct_usage_in_business_pages": "forbidden"},
            ],
        })

    @staticmethod
    def _write(path: Path, doc: dict) -> None:
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class CssViolationsScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _CssFixture(Path(self.tmp.name))
        self.scanner = _load_module("scan_css_violations", SCANNER_SCRIPT)

    def test_important_in_page_is_violation(self) -> None:
        self.fixture.write("src/pages/Home.vue", "<style scoped>\n.foo { color: red !important; }\n</style>\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertTrue(any(v["rule"] == "no-important" for v in violations), violations)

    def test_hardcoded_px_in_page_is_violation(self) -> None:
        self.fixture.write("src/features/orders/OrderList.vue", "<style scoped>\n.item { margin: 12px; }\n</style>\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertTrue(any(v["rule"] == "no-hardcoded-px" for v in violations), violations)

    def test_hardcoded_hex_in_page_is_violation(self) -> None:
        self.fixture.write("src/pages/Report.vue", "<style scoped>\n.bar { color: #ff0000; }\n</style>\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertTrue(any(v["rule"] == "no-hardcoded-hex" for v in violations), violations)

    def test_global_class_in_page_is_violation(self) -> None:
        # Non-scoped <style> in a page defines a real global class.
        self.fixture.write("src/pages/About.vue", "<style>\n.global-about { color: var(--color-text); }\n</style>\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertTrue(any(v["rule"] == "no-global-class-in-page" for v in violations), violations)

    def test_non_scoped_style_in_page_is_violation(self) -> None:
        self.fixture.write("src/pages/Legacy.vue", "<style>\n.global { color: red; }\n</style>\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertTrue(any(v["rule"] == "style-scoped-required" for v in violations), violations)

    def test_src_styles_is_exempt(self) -> None:
        self.fixture.write("src/styles/utilities.css", ".u-m-12 { margin: 12px !important; }\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertEqual(violations, [])

    def test_adapter_dir_is_exempt(self) -> None:
        self.fixture.write("src/shared/element/theme.css", ".el-button { color: #409eff; }\n")
        violations = self.scanner.scan_css_violations(self.fixture.root)
        self.assertEqual(violations, [])

    def test_violation_line_numbers_are_absolute_in_file(self) -> None:
        """PR-05: line numbers must be absolute file lines, not block-relative."""
        self.fixture.write("src/pages/Home.vue", (
            "<template>\n"
            "  <div class=\"foo\">Home</div>\n"
            "</template>\n"
            "<style scoped>\n"
            ".foo { color: red !important; }\n"
            ".bar { margin: 12px; }\n"
            ".baz { color: #ff0000; }\n"
            "</style>\n"
        ))
        violations = self.scanner.scan_css_violations(self.fixture.root)
        by_rule = {v["rule"]: v for v in violations}
        self.assertIn("no-important", by_rule)
        self.assertEqual(5, by_rule["no-important"]["line"])
        self.assertEqual(".foo { color: red !important; }", by_rule["no-important"]["excerpt"])
        self.assertIn("no-hardcoded-px", by_rule)
        self.assertEqual(6, by_rule["no-hardcoded-px"]["line"])
        self.assertEqual(".bar { margin: 12px; }", by_rule["no-hardcoded-px"]["excerpt"])
        self.assertIn("no-hardcoded-hex", by_rule)
        self.assertEqual(7, by_rule["no-hardcoded-hex"]["line"])
        self.assertEqual(".baz { color: #ff0000; }", by_rule["no-hardcoded-hex"]["excerpt"])

    def test_global_class_violation_line_is_absolute(self) -> None:
        """PR-05: global-class rule also reports absolute file line."""
        self.fixture.write("src/pages/About.vue", (
            "<template>\n"
            "  <div>About</div>\n"
            "</template>\n"
            "<style>\n"
            ".global-about { color: var(--color-text); }\n"
            "</style>\n"
        ))
        violations = self.scanner.scan_css_violations(self.fixture.root)
        violation = next(v for v in violations if v["rule"] == "no-global-class-in-page")
        self.assertEqual(5, violation["line"])
        self.assertEqual(".global-about { color: var(--color-text); }", violation["excerpt"])


class CommentBlindSpotRegressionTests(unittest.TestCase):
    """复盘 §7.2：样式 token 扫描器必须剥离注释/字符串后再匹配。

    样本取自 2026-08-31 授权链扫描的 30 项假阳性（11/11 抽样全命中注释），
    逐条固化为反例夹具；并配正例夹具防止剥离器过宽（去注释保护必须复现报错）。
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _CssFixture(Path(self.tmp.name))
        self.scanner = _load_module("scan_css_violations_cbs", SCANNER_SCRIPT)

    def _scan(self) -> list[dict]:
        return self.scanner.scan_css_violations(self.fixture.root)

    # ---- 反例：注释/字符串中的字面量不得报 ----

    def test_comment_declaring_token_use_not_reported(self) -> None:
        # 样本 ExpertModelDrawer.vue:1024（自反例）：被举报的注释正是在声明
        # 该处使用 --size-320 token 的合规性说明。
        self.fixture.write("src/pages/ExpertModelDrawer.vue", (
            "<style scoped>\n"
            "/* 两栏布局：左栏 320px 定宽（--size-320），右栏自适应 */\n"
            ".left { width: var(--size-320); }\n"
            "</style>\n"
        ))
        violations = [v for v in self._scan() if v["rule"] == "no-hardcoded-px"]
        self.assertEqual(violations, [])

    def test_multiline_block_comment_with_px_and_hex_not_reported(self) -> None:
        # 样本 RollbackHistoryDialog.vue:447 / RoleMgmtPage.vue:1005-1023：
        # 多行块注释记录原型色值与宽度算术。
        self.fixture.write("src/pages/RollbackHistoryDialog.vue", (
            "<style scoped>\n"
            ".row {\n"
            "  /* 当前记录行蓝底（原型 #EFF6FF）+ 加粗；\n"
            "   * 宽度算术：140+160+按钮≈59+gap 3×12+搜索 min 240 ≈ 635px，\n"
            "   * 1366 内容区 ~1054px 仍单行 */\n"
            "  color: var(--color-text);\n"
            "}\n"
            "</style>\n"
        ))
        self.assertEqual(self._scan(), [])

    def test_line_comment_with_px_not_reported(self) -> None:
        # 样本 BucAnalysePage.vue:926：行注释记录原型 mono 11px。
        self.fixture.write("src/pages/BucAnalysePage.vue", (
            "<template><div>ok</div></template>\n"
            "<script setup lang=\"ts\">\n"
            "// 更新时间等宽字体（原型 mono 11px；跟随 token）\n"
            "const updated = 1;\n"
            "</script>\n"
            "<style scoped>\n"
            ".u { color: var(--c); }\n"
            "</style>\n"
        ))
        self.assertEqual(self._scan(), [])

    def test_jsdoc_with_px_in_ts_not_reported(self) -> None:
        # 样本 copy.ts:99：ts 文件 JSDoc 注释记录弹窗宽度。
        self.fixture.write("src/pages/copy.ts", (
            "/** 弹窗标题（新增/编辑零件结构 640px；导入 CSV 520px；导入预览） */\n"
            "export const title = 'title';\n"
        ))
        self.assertEqual(self._scan(), [])

    def test_string_literal_with_px_in_ts_not_reported(self) -> None:
        # 复盘修改意见：字符串字面量与注释一并剥离（ts 源文件词法）。
        self.fixture.write("src/pages/literals.ts", (
            "export const style = \"margin: 12px\";\n"
            "export const color = '#EFF6FF';\n"
        ))
        self.assertEqual(self._scan(), [])

    def test_scanned_files_stripped_offsets_keep_absolute_lines(self) -> None:
        # 等长剥离的行号回归锚：注释行在先，真实违规行号不受影响。
        self.fixture.write("src/pages/Lines.vue", (
            "<style scoped>\n"
            "/* 第一行注释 320px */\n"
            "/* 第二行注释 #EFF6FF */\n"
            ".a { margin: 12px; }\n"
            "</style>\n"
        ))
        violations = [v for v in self._scan() if v["rule"] == "no-hardcoded-px"]
        self.assertEqual(1, len(violations), violations)
        self.assertEqual(4, violations[0]["line"])
        self.assertEqual(".a { margin: 12px; }", violations[0]["excerpt"])

    # ---- 正例：去注释保护必须复现报错（防剥离器过宽）----

    def test_real_declaration_still_reported(self) -> None:
        self.fixture.write("src/pages/Real.vue", (
            "<style scoped>\n"
            "/* 注释里说宽 320px */\n"
            ".left { width: 320px; }\n"
            "</style>\n"
        ))
        violations = [v for v in self._scan() if v["rule"] == "no-hardcoded-px"]
        self.assertEqual(1, len(violations), violations)
        self.assertEqual(3, violations[0]["line"])

    def test_real_hex_declaration_still_reported(self) -> None:
        self.fixture.write("src/pages/RealHex.vue", (
            "<style scoped>\n"
            ".bar { color: #ff0000; } /* 原型 #EFF6FF */\n"
            "</style>\n"
        ))
        violations = [v for v in self._scan() if v["rule"] == "no-hardcoded-hex"]
        self.assertEqual(1, len(violations), violations)

    def test_important_still_reported_around_comments(self) -> None:
        self.fixture.write("src/pages/RealImportant.vue", (
            "<style scoped>\n"
            "/* !important 出现在这里不算 */\n"
            ".foo { color: red !important; }\n"
            "</style>\n"
        ))
        violations = [v for v in self._scan() if v["rule"] == "no-important"]
        self.assertEqual(1, len(violations), violations)
        self.assertEqual(3, violations[0]["line"])

    # ---- 测试文件排除（复盘 §7.2 修改意见第 2 条）----

    def test_test_files_excluded_from_style_scan(self) -> None:
        self.fixture.write("src/features/__tests__/grid.spec.ts", "const s = \"margin: 12px\";\n")
        self.fixture.write("src/pages/scanner.test.ts", "const s = '#EFF6FF';\n")
        self.fixture.write("src/pages/Home.vue", "<style scoped>\n.a { margin: 12px; }\n</style>\n")
        included = {
            p.relative_to(self.fixture.root).as_posix()
            for p in self.scanner._style_source_files(self.fixture.root, [])
        }
        self.assertIn("src/pages/Home.vue", included)
        self.assertNotIn("src/features/__tests__/grid.spec.ts", included)
        self.assertNotIn("src/pages/scanner.test.ts", included)


if __name__ == "__main__":
    unittest.main()
