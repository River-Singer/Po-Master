"""Integration tests for PR7 GAP checklist + AI drafting.

Covers:
- frontend-gap-checklist.yaml is derived from Screen Blueprints + component demand +
  state-ownership-matrix + interaction-contract-registry.
- merge-preserving keeps human status/decision/owner/due_date/rationale on re-prepare.
- validate_frontend_delivery._cross_check_gap_checklist fails closed only when
  status=not_filled lacks a decision, or decision=defer lacks due_date.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
PRODUCER = COMPONENT / "scripts/compile_frontend_governance_factsources.py"
VALIDATOR = COMPONENT / "scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = COMPONENT / "references/schemas"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
BASELINE_SHA = "a" * 64


def _load_producer():
    spec = importlib.util.spec_from_file_location("compile_frontend_governance_factsources_gap", PRODUCER)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_frontend_delivery_gap", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


class _Fixture:
    """Minimal consumer project tree with baseline + optional upstream facts."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha, "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_screen_blueprint(
        self,
        page_id: str,
        *,
        actions: list[str] | None = None,
        api_requirements: list | None = None,
        regions: list | None = None,
    ) -> None:
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        page = {
            "id": page_id, "status": "APPROVED",
            "template": {"id": "PAGE.DETAIL"},
            "regions": regions if regions is not None else [{"id": "REGION.CONTENT", "slots": {}}],
            "states": ["ready"],
            "actions": [{"action": a} for a in (actions or [])],
            "api_requirements": api_requirements if api_requirements is not None else [],
        }
        (sb_dir / f"{page_id}.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA, "page": page,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_component_registry(self, capability_ids: list[str]) -> None:
        (self.root / "outputs/frontend/10_planned/component-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": BASELINE_SHA,
            "components": [{"capability_id": cid} for cid in capability_ids],
        }), encoding="utf-8")

    def write_pattern_registry(self, pattern_ids: list[str]) -> None:
        (self.root / "outputs/frontend/10_planned/pattern-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "pattern-registry",
            "blueprint_sha256": BASELINE_SHA,
            "patterns": [{"id": pid} for pid in pattern_ids],
        }), encoding="utf-8")

    def write_state_ownership(self, rows: list[dict]) -> None:
        (self.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "state-ownership-matrix",
            "blueprint_sha256": BASELINE_SHA, "states": rows,
        }), encoding="utf-8")

    def write_interaction_registry(self, interactions: list[dict]) -> None:
        (self.root / "outputs/frontend/10_planned/interaction-contract-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "interaction-contract-registry",
            "blueprint_sha256": BASELINE_SHA, "interactions": interactions,
        }), encoding="utf-8")

    def write_gap_checklist(self, items: list[dict]) -> None:
        (self.root / "outputs/frontend/10_planned/frontend-gap-checklist.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "frontend-gap-checklist",
            "blueprint_sha256": BASELINE_SHA, "items": items,
        }), encoding="utf-8")


class GapChecklistProducerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_producer()

    def test_gap_checklist_derived_from_screen_blueprints(self) -> None:
        self.fixture.write_component_registry(["DATA.TABLE"])
        self.fixture.write_pattern_registry(["PATTERN.LIST"])
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            actions=["ACTION.EDIT"],
            api_requirements=[{"id": "API_REQ.X.GET"}],
            regions=[{"id": "REGION.CONTENT", "component": "DATA.TABLE"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        doc = docs["outputs/frontend/10_planned/frontend-gap-checklist.yaml"]
        self.assertEqual(doc["document_type"], "frontend-gap-checklist")
        self.assertEqual(doc["blueprint_sha256"], BASELINE_SHA)
        by_id = {item["id"]: item for item in doc["items"]}
        # page scope
        self.assertIn("page.PAGE.X.PAGE.X.composition", by_id)
        self.assertEqual(by_id["page.PAGE.X.PAGE.X.composition"]["ai_drafted"], True)
        # component scope
        self.assertIn("component.PAGE.X.DATA.TABLE.spec_source", by_id)
        self.assertEqual(by_id["component.PAGE.X.DATA.TABLE.spec_source"]["scope_type"], "component")
        # api scope
        self.assertIn("api.PAGE.X.API_REQ.X.GET.request_schema", by_id)
        # cross_cutting scope
        self.assertIn("cross_cutting.PAGE.X.PAGE.X.observability", by_id)

    def test_gap_checklist_merge_preserving_human_decision(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X")
        first = self.module.compile_governance_factsources(self.fixture.root)
        doc = first["outputs/frontend/10_planned/frontend-gap-checklist.yaml"]
        item = next(i for i in doc["items"] if i["id"] == "page.PAGE.X.PAGE.X.composition")
        item["status"] = "filled"
        item["decision"] = "accept"
        item["owner"] = "alice"
        item["due_date"] = "2026-08-15"
        item["rationale"] = "confirmed"
        self.fixture.write_gap_checklist(doc["items"])
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {i["id"]: i for i in second["outputs/frontend/10_planned/frontend-gap-checklist.yaml"]["items"]}
        self.assertEqual(by_id["page.PAGE.X.PAGE.X.composition"]["status"], "filled")
        self.assertEqual(by_id["page.PAGE.X.PAGE.X.composition"]["decision"], "accept")
        self.assertEqual(by_id["page.PAGE.X.PAGE.X.composition"]["owner"], "alice")
        # A new derived item (e.g. from a new page) is added on re-prepare.
        self.fixture.write_screen_blueprint("PAGE.Y")
        third = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {i["id"]: i for i in third["outputs/frontend/10_planned/frontend-gap-checklist.yaml"]["items"]}
        self.assertEqual(by_id["page.PAGE.X.PAGE.X.composition"]["owner"], "alice")
        self.assertIn("page.PAGE.Y.PAGE.Y.composition", by_id)


class GapChecklistGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_validator()

    def _check(self, items: list[dict]) -> list[str]:
        documents = {"gap.yaml": {
            "schema_version": 1, "document_type": "frontend-gap-checklist",
            "blueprint_sha256": BASELINE_SHA, "items": items,
        }}
        return self.validator._cross_check_gap_checklist(self.fixture.root, documents)

    def test_gap_checklist_gate_blocks_unfilled_without_decision(self) -> None:
        errors = self._check([
            {"id": "page.PAGE.X.PAGE.X.composition", "status": "not_filled", "decision": ""},
        ])
        self.assertTrue(any("not_filled" in e and "缺少 decision" in e for e in errors), errors)

    def test_gap_checklist_gate_blocks_defer_without_due_date(self) -> None:
        errors = self._check([
            {"id": "page.PAGE.X.PAGE.X.composition", "status": "not_filled", "decision": "defer"},
        ])
        self.assertTrue(any("defer" in e and "缺少 due_date" in e for e in errors), errors)

    def test_gap_checklist_gate_allows_na(self) -> None:
        errors = self._check([
            {"id": "page.PAGE.X.PAGE.X.composition", "status": "na", "decision": ""},
        ])
        self.assertEqual(errors, [])

    def test_gap_checklist_gate_allows_filled(self) -> None:
        errors = self._check([
            {"id": "page.PAGE.X.PAGE.X.composition", "status": "filled", "decision": "accept"},
        ])
        self.assertEqual(errors, [])

    def test_gap_checklist_gate_silent_when_absent(self) -> None:
        errors = self.validator._cross_check_gap_checklist(self.fixture.root, {})
        self.assertEqual(errors, [])

    def test_gap_checklist_gate_allows_defer_with_due_date(self) -> None:
        errors = self._check([
            {"id": "page.PAGE.X.PAGE.X.composition", "status": "not_filled", "decision": "defer", "due_date": "2026-08-15"},
        ])
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
