"""Regression tests for merge-preserving clobber fixes (audit category 1).

Verifies that re-running a compiler preserves human-filled fields instead of
clobbering them back to TODO placeholders. Covers the shared ``merge_preserving``
helper, the page-composition screen-blueprint / registry merge, and two
representative single-output compilers (api-requirements + error-to-ui-state,
the latter of which previously read the wrong upstream file).

These lock in the behavior that previously made ``--confirm`` destroy a human's
completed composition (doc/pomaster-maintenance-increment-defects-audit.md
category 1).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
PC_SCRIPT = SCRIPTS / "compile_frontend_page_composition.py"
AR_SCRIPT = SCRIPTS / "compile_frontend_api_requirements.py"
EU_SCRIPT = SCRIPTS / "compile_frontend_error_to_ui_state.py"
MERGE_SCRIPT = SCRIPTS / "merge_preserving.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _Fixture:
    """Minimal blueprint-baseline + process-interface fixture for compiler tests."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def write_baseline(self) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2, "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": BASELINE_SHA,
                          "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_process_interface(self, pages=None, states=None) -> None:
        doc = {
            "schema_version": 3, "document_type": "process-task-interface-model",
            "blueprint_sha256": BASELINE_SHA, "processes": [], "tasks": [],
            "pages": pages if pages is not None else [{"id": "PAGE.BUC_DETAIL"}],
            "scenes": [],
            "states": states if states is not None else [
                {"id": "UISTATE-idle", "page_id": "PAGE.BUC_DETAIL", "dimension": "request", "value": "idle"},
                {"id": "UISTATE-ready", "page_id": "PAGE.BUC_DETAIL", "dimension": "request", "value": "ready"},
            ],
            "transitions": [],
        }
        (self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml").write_text(
            json.dumps(doc), encoding="utf-8")

    def write_json(self, relative: str, doc: dict) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def read_json(self, relative: str) -> dict:
        return json.loads((self.root / relative).read_text(encoding="utf-8"))


class MergePreservingUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.merge = _load_module("merge_test", MERGE_SCRIPT).merge_preserving

    def test_preserves_existing_entries_and_adds_new(self) -> None:
        existing = {"a": 1, "items": [{"id": "X", "human": "keep"}]}
        derived = {"a": 2, "items": [{"id": "X", "human": "seed"}, {"id": "Y", "human": "new"}]}
        result = self.merge(existing, derived, {"items": "id"})
        self.assertEqual(result["a"], 1)  # existing scalar wins, derived scalar ignored
        self.assertEqual(result["items"], [
            {"id": "X", "human": "keep"},   # existing entry wins whole
            {"id": "Y", "human": "new"},    # new derived entry appended
        ])

    def test_none_existing_returns_derived(self) -> None:
        derived = {"schema_version": 1, "items": [{"id": "X"}]}
        self.assertEqual(self.merge(None, derived, {"items": "id"}), derived)

    def test_refreshes_envelope_fields(self) -> None:
        existing = {"schema_version": 1, "document_type": "t", "blueprint_sha256": "old", "items": []}
        derived = {"schema_version": 2, "document_type": "t", "blueprint_sha256": "new", "items": []}
        result = self.merge(existing, derived, {"items": "id"})
        self.assertEqual(result["blueprint_sha256"], "new")
        self.assertEqual(result["schema_version"], 2)

    def test_backfill_missing_seed_fields(self) -> None:
        # An older compiler dropped spec_source/stability -> backfill from seed.
        existing = {"items": [{"id": "X", "name_zh": "keep"}]}
        derived = {"items": [{"id": "X", "name_zh": "seed", "spec_source": "vendor_ref", "stability": "stable"}]}
        result = self.merge(existing, derived, {"items": "id"}, {"items": {"spec_source", "stability"}})
        self.assertEqual(result["items"][0]["spec_source"], "vendor_ref")
        self.assertEqual(result["items"][0]["stability"], "stable")
        self.assertEqual(result["items"][0]["name_zh"], "keep")  # human field survives

    def test_backfill_preserves_human_value(self) -> None:
        # A human already wrote the field -> their value wins, seed does not overwrite.
        existing = {"items": [{"id": "X", "spec_source": "human_val"}]}
        derived = {"items": [{"id": "X", "spec_source": "seed_val"}]}
        result = self.merge(existing, derived, {"items": "id"}, {"items": {"spec_source"}})
        self.assertEqual(result["items"][0]["spec_source"], "human_val")


class PageCompositionMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("pc_merge", PC_SCRIPT)

    def test_screen_blueprint_preserves_human_composition(self) -> None:
        # A human completed the composition: template, regions, actions filled.
        self.fixture.write_process_interface()
        self.fixture.write_json("outputs/frontend/10_planned/screen-blueprints/PAGE.BUC_DETAIL.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint", "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.BUC_DETAIL", "status": "APPROVED",
                "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.PAGE_HEADER", "slots": {"main": "PAGE_SLOT.CONTENT"}}],
                "states": ["loading", "ready", "error"],
                "actions": [{"action": "ACTION.VIEW_DETAIL"}],
                "api_requirements": ["API_REQ.BUC_DETAIL.VIEW_DETAIL"],
                "unresolved": [],
            },
        })
        docs = self.module.compile_page_composition(self.fixture.root)
        sb = docs["outputs/frontend/10_planned/screen-blueprints/PAGE.BUC_DETAIL.yaml"]
        # Human fields must survive; the compiler must NOT clobber them back to TODO.
        self.assertEqual(sb["page"]["template"]["id"], "PAGE.DETAIL")
        self.assertEqual(sb["page"]["actions"], [{"action": "ACTION.VIEW_DETAIL"}])
        self.assertEqual(sb["page"]["api_requirements"], ["API_REQ.BUC_DETAIL.VIEW_DETAIL"])
        self.assertEqual(sb["page"]["unresolved"], [])

    def test_registry_preserves_human_override(self) -> None:
        # A human deleted a template and edited another in page-template-registry.
        self.fixture.write_process_interface()
        self.fixture.write_json("outputs/frontend/10_planned/page-template-registry.yaml", {
            "schema_version": 1, "document_type": "page-template-registry",
            "blueprint_sha256": BASELINE_SHA,
            "templates": [{"id": "PAGE.CUSTOM", "name_zh": "自定义模板", "regions": []}],
        })
        docs = self.module.compile_page_composition(self.fixture.root)
        templates = docs["outputs/frontend/10_planned/page-template-registry.yaml"]["templates"]
        by_id = {t["id"]: t for t in templates}
        # Human's custom template must be preserved; seed templates appended.
        self.assertIn("PAGE.CUSTOM", by_id)
        self.assertEqual(by_id["PAGE.CUSTOM"]["name_zh"], "自定义模板")


class ApiRequirementMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("ar_merge", AR_SCRIPT)

    def test_preserves_human_name_zh(self) -> None:
        self.fixture.write_json("outputs/frontend/10_planned/screen-blueprints/PAGE.BUC_DETAIL.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint", "blueprint_sha256": BASELINE_SHA,
            "page": {"id": "PAGE.BUC_DETAIL", "actions": [{"action": "ACTION.VIEW_DETAIL"}]},
        })
        # Human renamed the requirement and marked it ACCEPTED.
        self.fixture.write_json("outputs/frontend/10_planned/api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{
                "id": "API_REQ.BUC_DETAIL.VIEW_DETAIL", "name_zh": "查看详情",
                "type": "query", "classification": "QUERY", "status": "ACCEPTED",
            }],
        })
        docs = self.module.compile_api_requirements(self.fixture.root)
        reqs = {r["id"]: r for r in docs["outputs/frontend/10_planned/api-requirement-registry.yaml"]["requirements"]}
        self.assertEqual(reqs["API_REQ.BUC_DETAIL.VIEW_DETAIL"]["name_zh"], "查看详情")
        self.assertEqual(reqs["API_REQ.BUC_DETAIL.VIEW_DETAIL"]["status"], "ACCEPTED")


class ErrorToUiStateMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("eu_merge", EU_SCRIPT)

    def test_preserves_human_recovery_action_from_own_output(self) -> None:
        self.fixture.write_json("outputs/frontend/10_planned/api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{
                "id": "API_REQ.A.X", "type": "query", "classification": "QUERY",
                "expected_errors": ["VALIDATION_FAILED"],
            }],
        })
        # Human wrote a recovery action directly into error-to-ui-state.yaml
        # (the old code read api-error-mapping instead, so this edit was lost).
        self.fixture.write_json("outputs/frontend/10_planned/error-to-ui-state.yaml", {
            "schema_version": 1, "document_type": "error-to-ui-state",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "id": "ERR.VALIDATION_FAILED", "backend_code": "VALIDATION_FAILED",
                "frontend_error_type": "validation-error", "ui_state": "validation-error",
                "recovery_action": "human-edit-here",
            }],
        })
        docs = self.module.compile_error_to_ui_state(self.fixture.root)
        mappings = {m["id"]: m for m in docs["outputs/frontend/10_planned/error-to-ui-state.yaml"]["mappings"]}
        self.assertEqual(mappings["ERR.VALIDATION_FAILED"]["recovery_action"], "human-edit-here")


if __name__ == "__main__":
    unittest.main()
