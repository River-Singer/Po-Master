"""Integration tests for compile_frontend_style_entry.py (Phase 2).

Verifies the global style entry gate:
- Missing style-ownership-registry blocks.
- Missing global entry blocks.
- Wrong @import order blocks.
- Missing required layer files block.
- --confirm generates the correct file.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
STYLE_ENTRY_SCRIPT = SCRIPTS / "compile_frontend_style_entry.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _StyleEntryFixture:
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
            "style_entries": [
                {"layer": "tokens", "file": "src/styles/tokens.css", "required": True},
                {"layer": "reset", "file": "src/styles/reset.css", "required": True},
                {"layer": "base", "file": "src/styles/base.css", "required": True},
            ],
            "layers": [
                {"scope": "design-token", "owner": "src/styles/tokens.css", "entry": "src/styles/tokens.css"},
                {"scope": "global-reset", "owner": "src/styles", "entry": "src/styles/reset.css"},
                {"scope": "shared-component", "owner": "src/shared/ui", "entry": "src/shared/ui/index.css"},
            ],
            "third_party_style_owners": [],
        })

    @staticmethod
    def _write(path: Path, doc: dict) -> None:
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_style_file(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class FrontendStyleEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _StyleEntryFixture(Path(self.tmp.name))
        self.style_entry = _load_module("compile_frontend_style_entry", STYLE_ENTRY_SCRIPT)

    def test_missing_global_entry_blocks(self) -> None:
        report = self.style_entry.compile_style_entry(self.fixture.root)
        self.assertFalse(report["entry_exists"])
        self.assertTrue(any("全局样式入口缺失" in e for e in report["errors"]))

    def test_correct_global_entry_passes(self) -> None:
        self.fixture.write_style_file(
            "src/styles/index.css",
            "@import 'src/styles/tokens.css';\n"
            "@import 'src/styles/reset.css';\n"
            "@import 'src/styles/base.css';\n",
        )
        self.fixture.write_style_file("src/styles/tokens.css", "")
        self.fixture.write_style_file("src/styles/reset.css", "")
        self.fixture.write_style_file("src/styles/base.css", "")
        report = self.style_entry.compile_style_entry(self.fixture.root)
        self.assertEqual(report["errors"], [])
        self.assertTrue(report["entry_exists"])

    def test_wrong_order_blocks(self) -> None:
        self.fixture.write_style_file(
            "src/styles/index.css",
            "@import 'src/styles/reset.css';\n"
            "@import 'src/styles/tokens.css';\n"
            "@import 'src/styles/base.css';\n",
        )
        self.fixture.write_style_file("src/styles/tokens.css", "")
        self.fixture.write_style_file("src/styles/reset.css", "")
        self.fixture.write_style_file("src/styles/base.css", "")
        report = self.style_entry.compile_style_entry(self.fixture.root)
        self.assertTrue(any("顺序错误" in e for e in report["errors"]))

    def test_missing_required_layer_file_blocks(self) -> None:
        self.fixture.write_style_file(
            "src/styles/index.css",
            "@import 'src/styles/tokens.css';\n"
            "@import 'src/styles/reset.css';\n"
            "@import 'src/styles/base.css';\n",
        )
        report = self.style_entry.compile_style_entry(self.fixture.root)
        self.assertTrue(any("required 样式层文件缺失" in e for e in report["errors"]))

    def test_confirm_generates_global_entry(self) -> None:
        result = self.style_entry.generate_style_entry(self.fixture.root)
        self.assertTrue(result["changed"])
        generated = (self.fixture.root / "src/styles/index.css").read_text(encoding="utf-8")
        self.assertIn("./tokens.css", generated)
        self.assertIn("./reset.css", generated)
        self.assertIn("./base.css", generated)

    def test_relative_import_paths_pass(self) -> None:
        # Vite-idiomatic relative @import paths (./tokens.css) resolve against the
        # global entry and must match the registry's full-path style_entries.
        self.fixture.write_style_file(
            "src/styles/index.css",
            "@import './tokens.css';\n"
            "@import './reset.css';\n"
            "@import './base.css';\n",
        )
        self.fixture.write_style_file("src/styles/tokens.css", "")
        self.fixture.write_style_file("src/styles/reset.css", "")
        self.fixture.write_style_file("src/styles/base.css", "")
        report = self.style_entry.compile_style_entry(self.fixture.root)
        self.assertEqual(report["errors"], [], report["errors"])


if __name__ == "__main__":
    unittest.main()
