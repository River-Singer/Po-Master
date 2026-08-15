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


if __name__ == "__main__":
    unittest.main()
