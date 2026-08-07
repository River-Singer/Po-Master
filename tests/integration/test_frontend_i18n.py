"""Integration tests for PR3 i18n: i18n-requirements factsource +
scan_frontend_i18n.py + _cross_check_i18n gate in validate_frontend_delivery.py.

Covers:
- i18n-requirements.yaml is derived from Screen Blueprints (per page + action +
  API + component + shared) and validates against document-contracts.json.
- merge-preserving keeps a human's owner/priority/status on re-prepare.
- scan_frontend_i18n.py returns 45 placeholder categories, all NOT_RUN,
  with structured metrics + note.
- --confirm writes a document-contracts-valid i18n-scan-results.yaml.
- validate_frontend_delivery._cross_check_i18n fails closed only on BLOCKED and
  stays silent on NOT_RUN / absent file.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCANNER = COMPONENT / "scripts/scan_frontend_i18n.py"
PRODUCER = COMPONENT / "scripts/compile_frontend_governance_factsources.py"
VALIDATOR = COMPONENT / "scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = COMPONENT / "references/schemas"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
BASELINE_SHA = "a" * 64


def _load_scanner():
    spec = importlib.util.spec_from_file_location("scan_frontend_i18n", SCANNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _load_producer():
    spec = importlib.util.spec_from_file_location("compile_frontend_governance_factsources_i18n", PRODUCER)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_frontend_delivery_i18n", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


class _Fixture:
    """Minimal consumer project tree with baseline + optional screen-blueprints."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)
        (tmp / "outputs/frontend/20_verified").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha, "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_screen_blueprint(self, page_id: str, *, actions=None, api_requirements=None) -> None:
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        page = {
            "id": page_id, "status": "APPROVED",
            "template": {"id": "PAGE.DETAIL"},
            "regions": [{"id": "REGION.CONTENT"}],
            "states": ["ready"],
            "actions": [{"action": a} for a in (actions or [])],
            "api_requirements": api_requirements if api_requirements is not None else [],
        }
        (sb_dir / f"{page_id}.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA, "page": page,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_results(self, categories: list[dict]) -> None:
        doc = {
            "schema_version": 1, "document_type": "i18n-scan-results",
            "blueprint_sha256": BASELINE_SHA,
            "overall_status": "BLOCKED" if any(c["status"] == "BLOCKED" for c in categories) else "NOT_RUN",
            "categories": categories,
        }
        (self.root / "outputs/frontend/20_verified/i18n-scan-results.yaml").write_text(
            json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


class I18nProducerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_producer()

    def test_i18n_requirements_derived_from_screen_blueprint(self) -> None:
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            actions=["ACTION.EDIT", "ACTION.DELETE"],
            api_requirements=[{"id": "API_REQ.X.GET"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = docs["outputs/frontend/10_planned/i18n-requirements.yaml"]
        self.assertEqual(req_doc["document_type"], "i18n-requirements")
        self.assertEqual(req_doc["blueprint_sha256"], BASELINE_SHA)
        ids = {r["id"] for r in req_doc["requirements"]}
        self.assertIn("I18N.PAGE.PAGE.X.LOCALE", ids)
        self.assertIn("I18N.PAGE.PAGE.X.KEYS", ids)
        self.assertIn("I18N.PAGE.PAGE.X.DATETIME", ids)
        self.assertIn("I18N.PAGE.PAGE.X.RTL", ids)
        self.assertIn("I18N.PAGE.PAGE.X.LAYOUT", ids)
        self.assertIn("I18N.PAGE.PAGE.X.WORKFLOW", ids)
        self.assertIn("I18N.PAGE.PAGE.X.SSR", ids)
        self.assertIn("I18N.PAGE.PAGE.X.VENDOR", ids)
        self.assertIn("I18N.PAGE.PAGE.X.CULTURE", ids)
        self.assertIn("I18N.ACTION.ACTION.EDIT.KEYS", ids)
        self.assertIn("I18N.ACTION.ACTION.EDIT.ICU", ids)
        self.assertIn("I18N.ACTION.ACTION.EDIT.LIST", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.DATETIME", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.NUMBER", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.LIST", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.VENDOR", ids)
        self.assertIn("I18N.SHARED.LOCALE_IDENTIFICATION", ids)
        self.assertIn("I18N.COMPONENT.LOCALE_IDENTIFICATION", ids)

    def test_i18n_requirements_merge_preserves_human_fields(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", actions=["ACTION.EDIT"])
        first = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = first["outputs/frontend/10_planned/i18n-requirements.yaml"]
        for r in req_doc["requirements"]:
            if r["id"] == "I18N.PAGE.PAGE.X.LOCALE":
                r["owner"] = "alice"
                r["priority"] = "P0"
                r["status"] = "APPROVED"
        (self.fixture.root / "outputs/frontend/10_planned/i18n-requirements.yaml").write_text(
            json.dumps(req_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {r["id"]: r for r in second["outputs/frontend/10_planned/i18n-requirements.yaml"]["requirements"]}
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["owner"], "alice")
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["priority"], "P0")
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["status"], "APPROVED")

    def test_i18n_requirements_validate_against_contracts(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        validator = _load_validator()
        doc = docs["outputs/frontend/10_planned/i18n-requirements.yaml"]
        errors = validator.validate_document("i18n-requirements", doc, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_i18n_requirements_empty_without_screen_blueprints(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = docs["outputs/frontend/10_planned/i18n-requirements.yaml"]
        self.assertEqual(req_doc["document_type"], "i18n-requirements")
        # With no screen-blueprints, only component + shared rows are scaffolded.
        categories = {r["category"] for r in req_doc["requirements"]}
        self.assertEqual(
            categories,
            {
                "locale-identification",
                "copy-key-management",
                "icu-messageformat",
                "datetime-timezone",
                "number-currency-unit",
                "list-collator-search",
                "rtl-bidi",
                "text-expansion-layout",
                "cultural-adaptation",
                "translation-workflow",
                "ssr-hydration",
                "third-party-sdk",
            },
        )
        self.assertTrue(all(r["scope"] in ("component", "shared") for r in req_doc["requirements"]))


class I18nScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_scanner()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCANNER), "--project-root", str(self.fixture.root), *args],
            capture_output=True, text=True, encoding="utf-8", check=False, env=UTF8_ENV,
        )

    def test_all_categories_not_run_placeholder(self) -> None:
        results = self.module.scan_frontend_i18n(self.fixture.root)
        by_id = {c["id"]: c for c in results["categories"]}
        self.assertEqual(results["overall_status"], "NOT_RUN")
        self.assertEqual(len(results["categories"]), 45)
        self.assertIn("I18N-01-locale-hardcoded", by_id)
        self.assertIn("I18N-12-vendor-browser-native-text", by_id)
        for cat_id in by_id:
            self.assertEqual(by_id[cat_id]["status"], "NOT_RUN", cat_id)
            self.assertIn("metrics", by_id[cat_id])
            self.assertIn("note", by_id[cat_id])

    def test_confirm_writes_valid_results_file(self) -> None:
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        path = self.fixture.root / "outputs/frontend/20_verified/i18n-scan-results.yaml"
        self.assertTrue(path.is_file())
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["document_type"], "i18n-scan-results")
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        validator = _load_validator()
        errors = validator.validate_document("i18n-scan-results", doc, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_dry_run_writes_nothing(self) -> None:
        result = self._run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse(
            (self.fixture.root / "outputs/frontend/20_verified/i18n-scan-results.yaml").is_file()
        )

    def test_no_baseline_raises(self) -> None:
        self.fixture.baseline.unlink()
        with self.assertRaises(self.module.I18nScanError):
            self.module.scan_frontend_i18n(self.fixture.root)


class I18nGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_validator()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_silent_when_no_results(self) -> None:
        documents: dict[str, Any] = {}
        errors = self.validator._cross_check_i18n(self.fixture.root, documents)
        self.assertEqual(errors, [])

    def test_not_run_does_not_block(self) -> None:
        self.fixture.write_results([
            {"id": "I18N-01-locale-hardcoded", "status": "NOT_RUN", "metrics": {}, "note": "..."},
        ])
        documents = {"i18n.yaml": json.loads((self.fixture.root / "outputs/frontend/20_verified/i18n-scan-results.yaml").read_text(encoding="utf-8"))}
        errors = self.validator._cross_check_i18n(self.fixture.root, documents)
        self.assertEqual(errors, [])

    def test_fail_closed_on_blocked_category(self) -> None:
        self.fixture.write_results([
            {"id": "I18N-01-locale-hardcoded", "status": "BLOCKED", "metrics": {}, "note": "hardcoded locale"},
            {"id": "I18N-02-copy-hardcoded-literal", "status": "NOT_RUN", "metrics": {}, "note": "..."},
        ])
        documents = {"i18n.yaml": json.loads((self.fixture.root / "outputs/frontend/20_verified/i18n-scan-results.yaml").read_text(encoding="utf-8"))}
        errors = self.validator._cross_check_i18n(self.fixture.root, documents)
        self.assertTrue(any("I18N-01-locale-hardcoded" in e and "BLOCKED" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
