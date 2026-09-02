"""Unit tests for scan_shared.py (test exclusion + comment/string stripping).

回归 doc/pomaster-retrospective.md §7：扫描器假阳性的两类共性根因——测试文件
未排除、注释/字符串未剥离——的共享修复层。等长性（len 与换行数不变）是
「剥离后 offset/行号仍有效」的硬前提，单独成组测试。
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "components/what-frontend-coding-should-do/scripts/scan_shared.py"
)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCAN_SHARED = _load_module("scan_shared_test", SCRIPT)


class IsTestPathTests(unittest.TestCase):
    def test_testish_file_names(self) -> None:
        for path in (
            "src/a/foo.test.ts",
            "src/a/bar.spec.tsx",
            "src/a/test-utils.ts",
            "src/a/utils.test.js",
            "src/a/Grid.spec.vue",
            "src/a/spec.config.mts",
        ):
            self.assertTrue(SCAN_SHARED.is_test_path(path), path)

    def test_plain_file_names_are_not_test(self) -> None:
        for path in (
            "src/a/testing.ts",
            "src/a/contest.ts",
            "src/a/specification.ts",
            "src/pages/Home.vue",
            "src/styles/tokens.css",
        ):
            self.assertFalse(SCAN_SHARED.is_test_path(path), path)

    def test_test_dir_segments(self) -> None:
        for path in (
            "src/features/__tests__/helpers.ts",
            "src/x/__snapshots__/a.ts",
            "src/y/__mocks__/b.ts",
        ):
            self.assertTrue(SCAN_SHARED.is_test_path(path), path)

    def test_windows_separators_normalized(self) -> None:
        self.assertTrue(SCAN_SHARED.is_test_path("src\\features\\__tests__\\helpers.ts"))


class LengthPreservationTests(unittest.TestCase):
    """等长不变式：len 与换行数在三种语言下都不变（行号正确性的前提）。"""

    _SAMPLES = {
        "css": (
            "/* 注释 320px */\n"
            ".a { margin: 12px; } /* 尾注 #EFF6FF */\n"
            '.b { content: "640px"; }\n'
            "/* 未终止注释 12px"
        ),
        "js": (
            "// 行注释 12px\n"
            "const a = 1; /* 块注释 #EFF6FF */\n"
            'const s = "margin: 12px";\n'
            "const t = `模板\n串 320px`;\n"
            'const u = "http://x/y"; // 真注释 640px\n'
            "const v = '未终止\nconst keep = 1;"
        ),
        "vue": (
            "<template>\n"
            "  <!-- 注释 320px -->\n"
            '  <div class="a">keep</div>\n'
            "</template>\n"
            "<script setup lang=\"ts\">\n"
            "// margin: 12px\n"
            "const w = 1;\n"
            "</script>\n"
            "<style scoped>\n"
            "/* #EFF6FF */\n"
            ".a { margin: 12px; }\n"
            "</style>\n"
        ),
    }

    def test_length_and_newlines_preserved(self) -> None:
        for language, text in self._SAMPLES.items():
            stripped = SCAN_SHARED.strip_comments_and_strings(text, language)
            self.assertEqual(len(text), len(stripped), language)
            self.assertEqual(text.count("\n"), stripped.count("\n"), language)

    def test_unknown_language_rejected(self) -> None:
        with self.assertRaises(ValueError):
            SCAN_SHARED.strip_comments_and_strings("x", "python")


class JsStrippingTests(unittest.TestCase):
    def test_line_comment_blanked_code_kept(self) -> None:
        text = "const a = 1; // 12px\nconst keep = 2;"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertNotIn("12px", stripped)
        self.assertIn("const keep = 2;", stripped)

    def test_block_comment_blanked(self) -> None:
        text = "const a = /* 320px note */ 1;"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertNotIn("320px", stripped)
        self.assertIn("const a = ", stripped)

    def test_strings_blanked_including_delimiters(self) -> None:
        text = 'const s = "12px";'
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertNotIn("12px", stripped)

    def test_url_slashes_not_treated_as_comment(self) -> None:
        # 字符串内的 // 不得当作行注释把后续代码吞掉。
        text = 'const u = "http://x";\nconst keep = 1;'
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertIn("const keep = 1;", stripped)

    def test_backslash_escape_inside_string(self) -> None:
        text = 'const s = "a \\" b";\nconst keep = 1;'
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertIn("const keep = 1;", stripped)
        self.assertNotIn(" b", stripped.replace("const keep = 1;", ""))

    def test_unterminated_string_stops_at_newline(self) -> None:
        text = "const s = 'abc\nconst keep = 1;"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertIn("const keep = 1;", stripped)

    def test_template_literal_spans_newlines(self) -> None:
        text = "const s = `a\nb 12px`;\nconst keep = 1;"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertNotIn("12px", stripped)
        self.assertIn("const keep = 1;", stripped)

    def test_css_like_comment_inside_string_not_comment(self) -> None:
        text = 'const s = "/* not a comment */";\nconst keep = 1;'
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "js")
        self.assertIn("const keep = 1;", stripped)


class CssStrippingTests(unittest.TestCase):
    def test_block_comment_blanked_declaration_kept(self) -> None:
        text = ".a { /* 320px */ margin: 12px; }"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "css")
        self.assertNotIn("320px", stripped)
        self.assertIn("margin: 12px;", stripped)

    def test_string_value_blanked(self) -> None:
        text = '.a { content: "12px"; }'
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "css")
        self.assertNotIn("12px", stripped)

    def test_double_slash_is_not_a_css_comment(self) -> None:
        # CSS 没有行注释；url(http://x) 里的 // 不得触发剥离。
        text = ".a { background: url(http://x/img); }"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "css")
        self.assertIn("url(http://x/img);", stripped)

    def test_unterminated_comment_blanks_to_end(self) -> None:
        text = ".a { color: red; }\n/* 12px"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "css")
        self.assertNotIn("12px", stripped)
        self.assertIn("color: red;", stripped)


class VueStrippingTests(unittest.TestCase):
    _SFC = (
        "<template>\n"
        "  <!-- 布局 320px -->\n"
        '  <div class="a">keep</div>\n'
        "</template>\n"
        "<script setup lang=\"ts\">\n"
        "// margin: 12px\n"
        "const w = 1;\n"
        "</script>\n"
        "<style scoped>\n"
        "/* #EFF6FF */\n"
        ".a { margin: 12px; }\n"
        "</style>\n"
    )

    def test_per_block_rules(self) -> None:
        stripped = SCAN_SHARED.strip_comments_and_strings(self._SFC, "vue")
        self.assertNotIn("320px", stripped)
        self.assertNotIn("#EFF6FF", stripped)
        self.assertNotIn("// margin", stripped)
        self.assertIn("<div class=\"a\">keep</div>", stripped)
        self.assertIn("const w = 1;", stripped)
        self.assertIn(".a { margin: 12px; }", stripped)

    def test_text_outside_blocks_untouched(self) -> None:
        text = "<!-- 顶层注释 -->\n<style>/* x */ .a { top: 1px; }</style>\n尾部落单 2px"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "vue")
        self.assertIn("尾部落单 2px", stripped)
        self.assertNotIn("/* x */", stripped)


class SemanticAnchorTests(unittest.TestCase):
    """语义锚：剥离后注释/字符串内容不可再被字面匹配（对齐复盘 §7.2 修改意见）。"""

    def test_blanked_spaces_not_letters(self) -> None:
        text = "/* 320px */"
        stripped = SCAN_SHARED.strip_comments_and_strings(text, "css")
        self.assertEqual(" " * len("/* 320px */"), stripped)


if __name__ == "__main__":
    unittest.main()
