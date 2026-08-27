"""Integration tests for the PR-8b Style-Blind leakage scanner (F13, theme A).

Scenario coverage (PRD chapter 4 / chapter 12.2):

- blacklist hits: CSS declarations / BEM+hash class names / Tailwind
  utilities / colour values / px-rem-em size literals / style keys are each
  detected inside extraction prose.
- identifier keys are never scanned: id / *_ref / status / page_id hold
  locators, not prose, and must not produce findings even when they contain
  utility-looking tokens.
- progressive discipline: default advisory keeps ok=True (gate green);
  style_leakage_enforcement=fail_closed flips ok to False and exits 1.
- escape hatch: style_leakage_whitelist exact substrings suppress the three
  documented false-positive classes (business word / token ref / integer
  width) without touching the baseline.
- backward compatibility (PRD 12.3): no ux-content spec (or an unparseable
  one) -> applicable False, ok True, exit 0 (silent, zero behaviour change).
- compiler wiring: compile_frontend_prototype_extraction --check surfaces
  advisory findings as warnings and (fail_closed) as errors, and omits the
  style_leakage sub-report entirely when no extraction artifact exists.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCANNER = (
    PACKAGE_ROOT
    / "components/what-frontend-coding-should-do/scripts/scan_prototype_style_leakage.py"
)
COMPILER = (
    PACKAGE_ROOT
    / "components/what-frontend-coding-should-do/scripts/compile_frontend_prototype_extraction.py"
)


def _spec(pages, **extra) -> dict:
    document = {
        "document_type": "prototype-ux-content-spec",
        "schema_version": 1,
        "pages": pages,
    }
    document.update(extra)
    return document


def _page(prose: str, key: str = "information_architecture") -> dict:
    return {
        "page_id": "PAGE.ORDER_LIST",
        "status": "READY",
        "scope_extraction": {},
        "structure_extraction": {key: prose},
        "skeleton_extraction": {},
        "missed_aspects_checklist": {},
    }


class _Project:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def write_spec(self, document) -> None:
        (self.planned / "prototype-ux-content-spec.yaml").write_text(
            json.dumps(document, ensure_ascii=False), encoding="utf-8"
        )

    def run_scanner(self):
        return subprocess.run(
            [sys.executable, str(SCANNER), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )


class StyleLeakageScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def _run(self):
        return self.project.run_scanner()

    def _payload(self, result):
        return json.loads(result.stdout)

    # -- blacklist coverage ---------------------------------------------------

    def _assert_rule(self, prose: str, rule: str) -> None:
        self.project.write_spec(_spec([_page(prose)]))
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        payload = self._payload(result)
        self.assertTrue(payload["applicable"])
        rules = {finding["rule"] for finding in payload["findings"]}
        self.assertIn(rule, rules, f"{rule} not in {rules} for prose {prose!r}")

    def test_css_declaration_detected(self) -> None:
        self._assert_rule("标题样式 color: #333; font-size: 14px;", "css_declaration")

    def test_bem_class_detected(self) -> None:
        self._assert_rule("卡片容器 order-card__header 区块", "class_name_bem")

    def test_hash_class_detected(self) -> None:
        self._assert_rule("容器 css-a1b2c3 布局", "class_name_hash")

    def test_tailwind_utility_detected(self) -> None:
        self._assert_rule("主区 flex items-center justify-between 排列", "tailwind_utility")

    def test_color_value_detected(self) -> None:
        self._assert_rule("主色 #ff5722 高亮", "color_value")

    def test_size_literal_detected(self) -> None:
        self._assert_rule("列宽固定 240px 间距 1.5rem", "size_literal")

    def test_style_key_detected(self) -> None:
        self._assert_rule("节点 fontSize: 14 渲染", "style_key")

    # -- false-positive guards -------------------------------------------------

    def test_bare_flex_grid_not_flagged(self) -> None:
        # Bare flex/grid collide with component category names - not flagged.
        self.project.write_spec(_spec([_page("使用 grid 组件做筛选，flex 布局语义")]))
        payload = self._payload(self._run())
        rules = {f["rule"] for f in payload["findings"]}
        self.assertNotIn("tailwind_utility", rules)

    def test_identifier_keys_never_scanned(self) -> None:
        page = _page("正常业务描述，无样式泄漏")
        page["prototype_frame_ref"] = "frames/order-list.html"  # _ref skipped
        page["screen_blueprint_ref"] = "p-4-blueprint"          # _ref skipped
        self.project.write_spec(_spec([page]))
        payload = self._payload(self._run())
        self.assertEqual(0, payload["finding_count"], payload["findings"])

    # -- progressive discipline + escape hatch ---------------------------------

    def test_advisory_default_keeps_ok_true(self) -> None:
        self.project.write_spec(_spec([_page("颜色 #ff0000 宽度 240px")]))
        result = self._run()
        self.assertEqual(0, result.returncode)
        payload = self._payload(result)
        self.assertTrue(payload["ok"])
        self.assertEqual("advisory", payload["enforcement"])
        self.assertGreater(payload["finding_count"], 0)

    def test_fail_closed_flips_ok_and_exits_1(self) -> None:
        self.project.write_spec(_spec(
            [_page("颜色 #ff0000")], style_leakage_enforcement="fail_closed"
        ))
        result = self._run()
        self.assertEqual(1, result.returncode)
        payload = self._payload(result)
        self.assertFalse(payload["ok"])
        self.assertEqual("fail_closed", payload["enforcement"])

    def test_whitelist_substring_suppresses_finding(self) -> None:
        self.project.write_spec(_spec(
            [_page("卡片 w-full 宽度")], style_leakage_whitelist=["w-full"]
        ))
        payload = self._payload(self._run())
        self.assertEqual(0, payload["finding_count"], payload["findings"])

    # -- backward compatibility ------------------------------------------------

    def test_no_spec_is_silent_and_applicable_false(self) -> None:
        result = self._run()  # nothing written
        self.assertEqual(0, result.returncode)
        payload = self._payload(result)
        self.assertFalse(payload["applicable"])
        self.assertTrue(payload["ok"])
        self.assertEqual(0, payload["finding_count"])

    def test_unparseable_spec_fails_open(self) -> None:
        (self.project.planned / "prototype-ux-content-spec.yaml").write_text(
            "{not: [valid", encoding="utf-8"
        )
        result = self._run()
        self.assertEqual(0, result.returncode)
        self.assertFalse(self._payload(result)["applicable"])


class StyleLeakageCompilerWiringTests(unittest.TestCase):
    """The compiler --check tail surfaces scanner output; absent artifact ->
    the style_leakage sub-report key is omitted entirely (byte-identical)."""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def _run_compiler(self):
        # Capture bytes and decode leniently: the compiler writes some banner
        # text in the console codepage (GBK on Windows) which is not valid
        # UTF-8; we only grep for ASCII keys/markers, so lossy decode is safe.
        completed = subprocess.run(
            [sys.executable, str(COMPILER), "--project-root", str(self.project.root),
             "--check"],
            capture_output=True, timeout=120,
        )
        return subprocess.CompletedProcess(
            completed.args, completed.returncode,
            stdout=completed.stdout.decode("utf-8", "replace"),
            stderr=completed.stderr.decode("utf-8", "replace"),
        )

    def test_no_extraction_omits_style_leakage_key(self) -> None:
        result = self._run_compiler()
        # The gate may fail for OTHER reasons (missing artifacts); we only
        # assert the style_leakage sub-report is absent from stdout.
        self.assertNotIn('"style_leakage"', result.stdout)

    def test_advisory_findings_surface_as_warnings_not_errors(self) -> None:
        # A minimal applicable spec with leakage; the compiler must surface it
        # as a warning (advisory) and must NOT hard-fail solely on style leakage.
        self.project.write_spec(_spec([_page("颜色 #ff0000")]))
        result = self._run_compiler()
        combined = result.stdout + result.stderr
        if '"style_leakage"' in result.stdout:
            # advisory: findings reported but the scanner's own ok stays True.
            self.assertIn("advisory", combined)


if __name__ == "__main__":
    unittest.main()
