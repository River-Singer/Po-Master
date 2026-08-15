"""Integration tests for compile_frontend_page_spec.py.

Covers the per-page tech spec (PAGE_SPEC_READY) governance layer:

- Opt-in via file presence: gate silent when registry absent.
- Coverage: every Screen Blueprint page must have a READY/CONDITIONAL entry.
- Readiness booleans derived (composition from screen-blueprint; interaction
  from interaction-contract-registry when adopted).
- Scaffold is merge-preserving (never clobbers human status/non-derived booleans).
- BRIEF per-page section becomes a TOC when the registry is adopted.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
PAGE_SPEC_SCRIPT = SCRIPTS / "compile_frontend_page_spec.py"
BRIEF_SCRIPT = SCRIPTS / "compile_frontend_preimplementation.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _PageSpecFixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.planned = tmp / "outputs/frontend/10_planned"
        self.planned.mkdir(parents=True, exist_ok=True)
        _write(tmp / "outputs/frontend/00_input/blueprint-baseline.yaml", {
            "schema_version": 1, "document_type": "blueprint-baseline",
            "blueprint": {"sha256": BASELINE_SHA},
        })
        self.write_screen_blueprint("PAGE.X", template_id="PAGE.DETAIL", actions=["ACTION.EDIT"])

    def write_screen_blueprint(self, page_id: str, template_id: str = "PAGE.DETAIL",
                               actions: list[str] | None = None, regions: list | None = None,
                               api_requirements: list | None = None,
                               states: list[str] | None = None) -> None:
        safe = page_id.replace("/", "-").replace(":", "-")
        _write(self.planned / "screen-blueprints" / f"{safe}.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": page_id, "status": "APPROVED", "template": {"id": template_id},
                "regions": regions if regions is not None else [{"id": "REGION.CONTENT", "slots": {}}],
                "states": states if states is not None else ["ready"],
                "actions": [{"action": a} for a in (actions or [])],
                "api_requirements": api_requirements if api_requirements is not None else [],
            },
        })

    def write_registry(self, pages: list[dict]) -> dict:
        document = {
            "schema_version": 1, "document_type": "page-readiness-registry",
            "blueprint_sha256": BASELINE_SHA, "pages": pages,
        }
        _write(self.planned / "page-readiness-registry.yaml", document)
        return document

    def write_component_registry(self, capability_ids: list[str]) -> None:
        _write(self.planned / "component-registry.yaml", {
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": BASELINE_SHA,
            "components": [{"capability_id": cid} for cid in capability_ids],
        })

    def write_state_ownership(self, rows: list[dict]) -> None:
        _write(self.planned / "state-ownership-matrix.yaml", {
            "schema_version": 1, "document_type": "state-ownership-matrix",
            "blueprint_sha256": BASELINE_SHA, "states": rows,
        })

    def write_page_template_registry(self, templates: list[dict]) -> None:
        _write(self.planned / "page-template-registry.yaml", {
            "schema_version": 1, "document_type": "page-template-registry",
            "blueprint_sha256": BASELINE_SHA, "templates": templates,
        })

    def write_data_model(self, models: list[dict], fields: list[dict]) -> None:
        _write(self.planned / "data-model-registry.yaml", {
            "schema_version": 1, "document_type": "data-model-registry",
            "blueprint_sha256": BASELINE_SHA, "models": models,
        })
        _write(self.planned / "field-semantic-registry.yaml", {
            "schema_version": 1, "document_type": "field-semantic-registry",
            "blueprint_sha256": BASELINE_SHA, "fields": fields,
        })

    def write_interaction_registry(self, interactions: list[dict]) -> None:
        _write(self.planned / "interaction-contract-registry.yaml", {
            "schema_version": 1, "document_type": "interaction-contract-registry",
            "blueprint_sha256": BASELINE_SHA, "interactions": interactions,
        })

    # PR4 page-level registry writers (the page-spec MD renderer reads these by page_id).
    def write_bp_business_contract(self, contracts: list[dict]) -> None:
        _write(self.planned / "bp-business-contract.yaml", {
            "schema_version": 1, "document_type": "bp-business-contract",
            "blueprint_sha256": BASELINE_SHA, "contracts": contracts,
        })

    def write_fixture_plan(self, fixtures: list[dict]) -> None:
        _write(self.planned / "test-fixture-plan.yaml", {
            "schema_version": 1, "document_type": "test-fixture-plan",
            "blueprint_sha256": BASELINE_SHA, "fixtures": fixtures,
        })

    def write_implementation_boundary_plan(self, boundaries: list[dict]) -> None:
        _write(self.planned / "implementation-boundary-plan.yaml", {
            "schema_version": 1, "document_type": "implementation-boundary-plan",
            "blueprint_sha256": BASELINE_SHA, "boundaries": boundaries,
        })

    def write_negative_constraint(self, constraints: list[dict]) -> None:
        _write(self.planned / "negative-constraint.yaml", {
            "schema_version": 1, "document_type": "negative-constraint",
            "blueprint_sha256": BASELINE_SHA, "constraints": constraints,
        })

    def write_issue_register(self, issues: list[dict]) -> None:
        _write(self.planned / "issue-register.yaml", {
            "schema_version": 1, "document_type": "issue-register",
            "blueprint_sha256": BASELINE_SHA, "issues": issues,
        })

    def write_business_rule_registry(self, rules: list[dict]) -> None:
        _write(self.planned / "business-rule-registry.yaml", {
            "schema_version": 1, "document_type": "business-rule-registry",
            "blueprint_sha256": BASELINE_SHA, "rules": rules,
        })

    def write_permission_registry(self, capabilities: list[dict]) -> None:
        _write(self.planned / "permission-registry.yaml", {
            "schema_version": 1, "document_type": "permission-registry",
            "blueprint_sha256": BASELINE_SHA, "capabilities": capabilities,
        })

    def write_observability_requirements(self, requirements: list[dict]) -> None:
        _write(self.planned / "observability-requirements.yaml", {
            "schema_version": 1, "document_type": "observability-requirements",
            "blueprint_sha256": BASELINE_SHA,
            "protocol_sources": [
                "universal:performance-protocol",
                "universal:monitoring-logging-protocol",
                "universal:analytics-protocol",
            ],
            "requirements": requirements,
        })

    def write_security_requirements(self, requirements: list[dict]) -> None:
        _write(self.planned / "security-requirements.yaml", {
            "schema_version": 1, "document_type": "security-requirements",
            "blueprint_sha256": BASELINE_SHA, "requirements": requirements,
        })

    def write_i18n_requirements(self, requirements: list[dict]) -> None:
        _write(self.planned / "i18n-requirements.yaml", {
            "schema_version": 1, "document_type": "i18n-requirements",
            "blueprint_sha256": BASELINE_SHA, "requirements": requirements,
        })

    def write_a11y_requirements(self, requirements: list[dict]) -> None:
        _write(self.planned / "a11y-requirements.yaml", {
            "schema_version": 1, "document_type": "a11y-requirements",
            "blueprint_sha256": BASELINE_SHA, "requirements": requirements,
        })

    def write_application_surface_registry(self, surfaces: list[dict]) -> None:
        _write(self.planned / "application-surface-registry.yaml", {
            "schema_version": 1, "document_type": "application-surface-registry",
            "blueprint_sha256": BASELINE_SHA, "surfaces": surfaces,
        })

    def write_gap_checklist(self, items: list[dict]) -> None:
        _write(self.planned / "frontend-gap-checklist.yaml", {
            "schema_version": 1, "document_type": "frontend-gap-checklist",
            "blueprint_sha256": BASELINE_SHA, "items": items,
        })

    @staticmethod
    def entry(page_id: str, status: str = "READY", booleans: dict | None = None,
              p0: int = 0, p1: int = 0) -> dict:
        defaults = {dim: True for dim in (
            "business_complete", "scene_denominator_complete", "composition_complete", "interaction_complete",
            "component_complete", "state_complete", "data_complete", "api_complete",
            "permission_complete", "nonfunctional_complete", "test_material_ready",
            "implementation_boundary_complete",
        )}
        if booleans:
            defaults.update(booleans)
        safe = page_id.replace("/", "-").replace(":", "-")
        return {
            "page_id": page_id, "status": status, "readiness": defaults,
            "unresolved_p0": p0, "unresolved_p1": p1,
            "spec_md_path": f"outputs/frontend/30_generated/page-specs/{safe}.md",
        }


class PageSpecGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_page_spec", PAGE_SPEC_SCRIPT)
        self.fixture = _PageSpecFixture(Path(self.tmp.name))

    def check(self) -> dict:
        return self.module.check_page_spec(self.fixture.root)

    # --- opt-in via presence ----------------------------------------------

    def test_absent_registry_leaves_gate_silent(self) -> None:
        report = self.check()
        self.assertFalse(report["applicable"])
        self.assertEqual([], report["errors"])

    def test_present_registry_activates_gate(self) -> None:
        # Empty pages list -> PAGE.X uncovered
        self.fixture.write_registry([])
        report = self.check()
        self.assertTrue(report["applicable"])
        self.assertTrue(any("PAGE.X" in e and "缺少" in e for e in report["errors"]))

    # --- coverage ---------------------------------------------------------

    def test_complete_coverage_passes(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X")])
        report = self.check()
        self.assertEqual([], report["errors"])

    def test_uncovered_page_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X")])
        self.fixture.write_screen_blueprint("PAGE.Y", actions=["ACTION.VIEW"])
        report = self.check()
        self.assertTrue(any("PAGE.Y" in e and "缺少" in e for e in report["errors"]))

    def test_entry_for_nonexistent_page_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.entry("PAGE.X"),
            self.fixture.entry("PAGE.GHOST"),
        ])
        report = self.check()
        self.assertTrue(any("PAGE.GHOST" in e and "没有对应的 Screen Blueprint" in e for e in report["errors"]))

    # --- status / readiness consistency -----------------------------------

    def test_draft_status_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="DRAFT")])
        report = self.check()
        self.assertTrue(any("status=DRAFT" in e for e in report["errors"]))

    def test_blocked_status_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="BLOCKED")])
        report = self.check()
        self.assertTrue(any("status=BLOCKED" in e for e in report["errors"]))

    def test_ready_with_false_boolean_blocks(self) -> None:
        # READY status but a boolean is False -> inconsistency
        self.fixture.write_registry([self.fixture.entry("PAGE.X", booleans={"component_complete": False})])
        report = self.check()
        self.assertTrue(any("component_complete" in e and "不一致" in e for e in report["errors"]))

    def test_ready_with_p0_unresolved_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", p0=1)])
        report = self.check()
        self.assertTrue(any("P0" in e for e in report["errors"]))

    def test_conditional_status_passes(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="CONDITIONAL")])
        report = self.check()
        self.assertEqual([], report["errors"])

    # --- GAP-POM-001 dual-denominator coverage ----------------------------

    def test_absent_surface_registry_leaves_gate_silent(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X")])
        report = self.check()
        self.assertIsNone(report.get("application_surface_count"))
        self.assertEqual([], report["errors"])

    def test_surface_page_mapped_to_ready_passes(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
        ])
        report = self.check()
        self.assertEqual(1, report["application_surface_count"])
        self.assertEqual([], report["errors"])

    def test_surface_page_missing_page_id_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.X", "name": "X", "kind": "page"},
        ])
        report = self.check()
        self.assertTrue(any("page_id" in e for e in report["errors"]))

    def test_surface_page_missing_screen_blueprint_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.GHOST", "name": "Ghost", "kind": "page", "page_id": "PAGE.GHOST"},
        ])
        report = self.check()
        self.assertTrue(any("PAGE.GHOST" in e and "Screen Blueprint" in e for e in report["errors"]))

    def test_surface_page_missing_readiness_entry_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_screen_blueprint("PAGE.Y", actions=["ACTION.VIEW"])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.Y", "name": "Y", "kind": "page", "page_id": "PAGE.Y"},
        ])
        report = self.check()
        self.assertTrue(any("PAGE.Y" in e and "page-readiness" in e for e in report["errors"]))

    def test_surface_page_draft_status_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="DRAFT")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.X", "name": "X", "kind": "page", "page_id": "PAGE.X"},
        ])
        report = self.check()
        self.assertTrue(any("SURFACE.X" in e and "READY/CONDITIONAL" in e for e in report["errors"]))

    def test_non_page_surface_missing_disposition_blocks(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.WIDGET", "name": "Widget", "kind": "widget"},
        ])
        report = self.check()
        self.assertTrue(any("disposition" in e for e in report["errors"]))

    def test_non_page_surface_with_disposition_passes(self) -> None:
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.fixture.write_application_surface_registry([
            {"id": "SURFACE.WIDGET", "name": "Widget", "kind": "widget",
             "disposition": "embedded in PAGE.X"},
        ])
        report = self.check()
        self.assertEqual([], report["errors"])

    # --- derivation -------------------------------------------------------

    def test_scaffold_derives_composition_complete_from_blueprint(self) -> None:
        # PAGE.X has a valid template + regions -> composition_complete=True
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        entry = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")
        self.assertTrue(entry["readiness"]["composition_complete"])
        self.assertEqual("DRAFT", entry["status"])  # scaffold never auto-READY

    def test_scaffold_marks_composition_incomplete_for_todo_template(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", template_id="TODO: pick")
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        entry = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")
        self.assertFalse(entry["readiness"]["composition_complete"])

    def test_scaffold_renders_md_view_per_page(self) -> None:
        result = self.module.scaffold_page_spec(self.fixture.root)
        md_paths = [p for p in result["md"]]
        self.assertEqual(1, len(md_paths))
        md_content = result["md"][md_paths[0]].decode("utf-8")
        self.assertIn("PAGE.X", md_content)
        self.assertIn("## 0. 权威来源与反臆想约束", md_content)
        self.assertIn("## 18. 页面开发就绪门禁", md_content)
        self.assertIn("## 19. AI Coding 执行协议", md_content)

    def test_scaffold_renders_full_section_skeleton(self) -> None:
        # The MD view must render the FULL template skeleton (§0-§20 + 附录A/B/C)
        # with no section gap - placeholder/reference sections are kept, not omitted.
        result = self.module.scaffold_page_spec(self.fixture.root)
        md_content = result["md"][next(iter(result["md"]))].decode("utf-8")
        import re
        heads = re.findall(r"^## (.+)$", md_content, re.M)
        numbered = [int(h.split(".")[0]) for h in heads if h[0].isdigit()]
        for section in range(0, 22):
            self.assertIn(section, numbered, f"section §{section} missing from rendered MD")
        for appendix in ("附录A", "附录B", "附录C"):
            self.assertTrue(any(h.startswith(appendix) for h in heads), f"{appendix} missing")

    def test_scaffold_is_merge_preserving(self) -> None:
        # Human sets status=READY + fills booleans; re-scaffold must not clobber.
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        entry = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")
        # Human READY preserved; composition_complete refreshed (still True).
        self.assertEqual("READY", entry["status"])
        self.assertTrue(entry["readiness"]["composition_complete"])

    def test_scaffold_silent_without_baseline(self) -> None:
        (self.fixture.root / "outputs/frontend/00_input/blueprint-baseline.yaml").unlink()
        self.assertEqual({}, self.module.scaffold_page_spec(self.fixture.root))

    def test_scaffold_preserves_human_registry_and_adds_new_pages(self) -> None:
        # Human sets PAGE.X to READY; re-scaffold must preserve READY + add new
        # pages (the bug was: main() skipped writing when registry existed,
        # so new pages never got added). Fix: write the merge-preserving result.
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        # Add a second page AFTER the registry was created.
        self.fixture.write_screen_blueprint("PAGE.Y", actions=["ACTION.VIEW"])
        exit_code = self.module.main([
            "--project-root", str(self.fixture.root), "--scaffold", "--confirm",
        ])
        self.assertEqual(0, exit_code)
        # Re-read the registry: PAGE.X READY preserved, PAGE.Y added as DRAFT.
        import json
        registry = json.loads(
            (self.fixture.planned / "page-readiness-registry.yaml").read_text(encoding="utf-8")
        )
        by_page = {e["page_id"]: e for e in registry["pages"]}
        self.assertEqual("READY", by_page["PAGE.X"]["status"])  # human preserved
        self.assertIn("PAGE.Y", by_page)  # new page added
        self.assertEqual("DRAFT", by_page["PAGE.Y"]["status"])  # new page is DRAFT
        # MD views for both pages.
        self.assertTrue((self.fixture.root / "outputs/frontend/30_generated/page-specs/PAGE.X.md").is_file())
        self.assertTrue((self.fixture.root / "outputs/frontend/30_generated/page-specs/PAGE.Y.md").is_file())


class PageSpecDerivationTests(unittest.TestCase):
    """A-layer: §5/§6/§7/§8 bind REAL ids from registries + blueprint, not TODO.

    §7 reads the page's own screen-blueprint api_requirements (upstream bug #1);
    §5 reads component demand (blueprint regions) checked against component-registry;
    §6 reads data-model-registry by page_id; §8 reads state-ownership-matrix by
    page_id. The four readiness booleans derive from the same rows. Pages with no
    rows keep an honest TODO placeholder + a 'no entries' note (§0 anti-臆想).
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_page_spec_derive", PAGE_SPEC_SCRIPT)
        self.fixture = _PageSpecFixture(Path(self.tmp.name))

    def _scaffold_md(self) -> str:
        result = self.module.scaffold_page_spec(self.fixture.root)
        md_path = next(iter(result["md"]))
        return result["md"][md_path].decode("utf-8")

    def test_section_7_renders_real_api_rows_from_blueprint(self) -> None:
        # Bug #1: §7 must read page.api_requirements (object form), not TODO.
        self.fixture.write_screen_blueprint("PAGE.X", api_requirements=[
            {"id": "API_REQ.X.GET", "type": "query", "operation_id": "OP_X_LIST",
             "method": "GET", "path": "/api/v1/x", "status": "ACCEPTED"},
        ])
        md = self._scaffold_md()
        self.assertIn("`API_REQ.X.GET`", md)
        self.assertIn("OP_X_LIST", md)
        self.assertIn("GET", md)
        self.assertIn("/api/v1/x", md)
        # The §7 TODO placeholder row must NOT appear (real rows present).
        self.assertNotIn("| TODO | TODO | TODO | TODO | TODO | PROPOSED |", md)

    def test_section_7_string_form_api_requirements(self) -> None:
        # api_requirements may be a list of ID strings (schema is dual-shape).
        self.fixture.write_screen_blueprint("PAGE.X", api_requirements=["API_REQ.X.GET"])
        md = self._scaffold_md()
        self.assertIn("`API_REQ.X.GET`", md)
        self.assertNotIn("| TODO | TODO | TODO | TODO | TODO | PROPOSED |", md)

    def test_section_5_renders_registered_component(self) -> None:
        self.fixture.write_component_registry(["DATA.TABLE"])
        self.fixture.write_screen_blueprint(
            "PAGE.X", regions=[{"id": "REGION.CONTENT", "component": "DATA.TABLE"}]
        )
        md = self._scaffold_md()
        self.assertIn("`DATA.TABLE`", md)
        self.assertIn("✓", md)  # registered marker

    def test_section_8_renders_state_with_owner(self) -> None:
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X.READY", "page_id": "PAGE.X", "category": "server", "owner": "store"},
        ])
        md = self._scaffold_md()
        self.assertIn("`STATE.X.READY`", md)
        self.assertIn("store", md)

    def test_section_6_renders_data_model(self) -> None:
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X.DTO", "page_id": "PAGE.X", "layer": "api_dto",
                     "fields": [{"field_id": "F.X.NAME"}]}],
            fields=[{"id": "F.X.NAME", "business_meaning": "名称", "type": "string"}],
        )
        md = self._scaffold_md()
        self.assertIn("`MODEL.X.DTO`", md)
        self.assertIn("api_dto", md)

    def test_section_4_renders_interaction_binding_table(self) -> None:
        # PR3 item 9: §4 renders an Action -> INTERACTION.* binding table from
        # interaction-contract-registry (grouped by scope.page_id), not just a
        # "见 interaction-contract-registry" pointer.
        self.fixture.write_interaction_registry([
            {"id": "INTERACTION.PAGE.X.EDIT", "status": "APPROVED",
             "scope": {"page_id": "PAGE.X", "region_id": "REGION.CONTENT"},
             "trigger": {"type": "click", "target": "button"},
             "action_id": "ACTION.EDIT", "api_requirement_ids": []},
        ])
        md = self._scaffold_md()
        self.assertIn("`ACTION.EDIT`", md)
        self.assertIn("`INTERACTION.PAGE.X.EDIT`", md)
        self.assertIn("click (button)", md)
        self.assertIn("APPROVED", md)
        # The "not adopted" note must NOT appear (registry IS adopted).
        self.assertNotIn("interaction governance not adopted", md)

    def test_section_4_notes_not_adopted_when_registry_absent(self) -> None:
        # PR3 item 9: absent interaction-contract-registry -> "not adopted" note.
        md = self._scaffold_md()
        self.assertIn("interaction governance not adopted", md)

    def test_section_4_todo_placeholder_when_adopted_but_no_rows(self) -> None:
        # Adopted registry but no interactions for this page -> honest TODO row.
        self.fixture.write_interaction_registry([
            {"id": "INTERACTION.PAGE.OTHER.X", "status": "APPROVED",
             "scope": {"page_id": "PAGE.OTHER"}, "trigger": {"type": "click"},
             "action_id": "ACTION.VIEW", "api_requirement_ids": []},
        ])
        md = self._scaffold_md()
        self.assertIn("已启用，但本页暂无 INTERACTION 绑定条目", md)
        self.assertNotIn("interaction governance not adopted", md)

    def test_section_3_actions_sorted_by_group_then_order(self) -> None:
        """PR-06: page spec renders actions in (group, order) order."""
        self.fixture.write_screen_blueprint(
            "PAGE.X", actions=[],  # clear default
        )
        # Rewrite blueprint with full action entries including group/order.
        safe = "PAGE.X"
        _write(self.fixture.planned / "screen-blueprints" / f"{safe}.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.X", "status": "APPROVED", "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.CONTENT", "slots": {}}],
                "states": ["ready"],
                "actions": [
                    {"action": "ACTION.SAVE", "group": "GROUP.PRIMARY", "order": 2},
                    {"action": "ACTION.CANCEL", "group": "GROUP.SECONDARY", "order": 1},
                    {"action": "ACTION.CREATE", "group": "GROUP.PRIMARY", "order": 1},
                    {"action": "ACTION.DELETE", "group": "GROUP.PRIMARY", "order": 3},
                ],
                "api_requirements": [],
            },
        })
        md = self._scaffold_md()
        actions_line = next(line for line in md.splitlines() if line.startswith("- Actions："))
        # Primary group (alphabetically before SECONDARY) ordered 1,2,3; then secondary.
        self.assertLess(
            actions_line.index("ACTION.CREATE"),
            actions_line.index("ACTION.SAVE"),
        )
        self.assertLess(
            actions_line.index("ACTION.SAVE"),
            actions_line.index("ACTION.DELETE"),
        )
        self.assertLess(
            actions_line.index("ACTION.DELETE"),
            actions_line.index("ACTION.CANCEL"),
        )

    def test_section_3_renders_modal_overview(self) -> None:
        """PR-07: page spec §3 renders modals with trigger and inner actions."""
        self.fixture.write_screen_blueprint("PAGE.X", actions=[])
        _write(self.fixture.planned / "screen-blueprints" / "PAGE.X.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.X", "status": "APPROVED", "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.CONTENT", "slots": {}}],
                "states": ["ready"],
                "actions": [{"action": "ACTION.DELETE"}],
                "modals": [{
                    "id": "MODAL.CONFIRM_DELETE",
                    "trigger_action": "ACTION.DELETE",
                    "actions": [{"action": "ACTION.CONFIRM_DELETE"}, {"action": "ACTION.CANCEL_DELETE"}],
                }],
                "api_requirements": [],
            },
        })
        md = self._scaffold_md()
        self.assertIn("MODAL.CONFIRM_DELETE", md)
        self.assertIn("ACTION.DELETE", md)
        self.assertIn("ACTION.CONFIRM_DELETE", md)
        self.assertIn("ACTION.CANCEL_DELETE", md)

    def test_section_6_renders_field_detail_subtable(self) -> None:
        # PR3 item 10: §6 renders each model's field明细 (field_id + business_meaning
        # + type + nullable + unit/precision) from field-semantic-registry, not
        # just a field count.
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X.DTO", "page_id": "PAGE.X", "layer": "api_dto",
                     "fields": [{"field_id": "F.X.AMOUNT"}, {"field_id": "F.X.NAME"}]}],
            fields=[
                {"id": "F.X.AMOUNT", "business_meaning": "金额", "type": "money",
                 "nullable": False, "unit": "CNY", "precision": 2},
                {"id": "F.X.NAME", "business_meaning": "名称", "type": "string",
                 "nullable": True},
            ],
        )
        md = self._scaffold_md()
        self.assertIn("字段明细：`MODEL.X.DTO`", md)
        self.assertIn("`F.X.AMOUNT`", md)
        self.assertIn("金额", md)
        self.assertIn("money", md)
        # nullable rendering: 必填 for False, 可空 for True.
        self.assertIn("✗ 必填", md)
        self.assertIn("✓ 可空", md)
        # unit·precision cell: "CNY / p=2".
        self.assertIn("CNY / p=2", md)

    def test_section_6_field_detail_nullable_todo_when_absent(self) -> None:
        # When field-semantic-registry has no nullable for a field, §6 renders
        # "TODO" (the value is genuinely undeclared, not fabricated).
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X", "page_id": "PAGE.X", "layer": "view",
                     "fields": [{"field_id": "F.X"}]}],
            fields=[{"id": "F.X", "business_meaning": "名", "type": "string"}],
        )
        md = self._scaffold_md()
        self.assertIn("字段明细：`MODEL.X`", md)

    def test_data_complete_requires_field_detail_rendered(self) -> None:
        # PR3 item 14: data_complete now requires has_field_detail (§6 field明细
        # rendered with non-TODO content), not just fields_complete. A model
        # whose fields all have TODO business_meaning -> data_complete=False.
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X", "page_id": "PAGE.X", "layer": "api_dto",
                     "fields": [{"field_id": "F.X"}]}],
            fields=[{"id": "F.X", "business_meaning": "TODO: fill", "type": "string"}],
        )
        result = self.module.scaffold_page_spec(self.fixture.root)
        readiness = next(e for e in result["registry"][
            "outputs/frontend/10_planned/page-readiness-registry.yaml"]["pages"]
            if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["data_complete"])

    def test_readiness_booleans_derive_from_registries(self) -> None:
        # A page with complete component/api/state/data -> 4 booleans True.
        # PR2: state_complete now also requires lifecycle non-empty + page.states
        # covering expected (the query API infers loading/success/error/empty).
        self.fixture.write_component_registry(["DATA.TABLE"])
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            regions=[{"id": "REGION.CONTENT", "component": "DATA.TABLE"}],
            api_requirements=[{"id": "API_REQ.X.GET", "type": "query", "method": "GET",
                               "path": "/x", "status": "ACCEPTED"}],
            states=["loading", "success", "error", "empty"],
        )
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X", "page_id": "PAGE.X", "category": "server",
             "owner": "store", "lifecycle": "invalidated on save"},
        ])
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X", "page_id": "PAGE.X", "layer": "api_dto",
                     "fields": [{"field_id": "F.X"}]}],
            fields=[{"id": "F.X", "business_meaning": "名", "type": "string"}],
        )
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        readiness = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")["readiness"]
        self.assertTrue(readiness["component_complete"])
        self.assertTrue(readiness["api_complete"])
        self.assertTrue(readiness["state_complete"])
        self.assertTrue(readiness["data_complete"])

    def test_page_without_rows_keeps_todo_and_false_booleans(self) -> None:
        # §0 anti-臆想: no rows -> honest TODO + False booleans (not fabricated ready).
        md = self._scaffold_md()
        # All four bound sections show their TODO placeholder.
        for needle in ("| TODO | TODO | TODO |", "| TODO | TODO | TODO | TODO |"):
            self.assertIn(needle, md)
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        readiness = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["component_complete"])
        self.assertFalse(readiness["api_complete"])
        self.assertFalse(readiness["state_complete"])
        self.assertFalse(readiness["data_complete"])

    def test_permission_complete_derives_from_page_permission(self) -> None:
        self.fixture.write_permission_registry([{
            "id": "PERM.ORDER.VIEW", "status": "APPROVED",
            "capability": "CAPABILITY.ORDER_VIEW", "resource": "order", "action": "view",
            "page_id": "PAGE.X",
        }])
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        readiness = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")["readiness"]
        self.assertTrue(readiness["permission_complete"])

    def test_permission_complete_false_for_deprecated_only(self) -> None:
        self.fixture.write_permission_registry([{
            "id": "PERM.ORDER.VIEW", "status": "DEPRECATED",
            "capability": "CAPABILITY.ORDER_VIEW", "resource": "order", "action": "view",
            "page_id": "PAGE.X",
        }])
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        readiness = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["permission_complete"])

    def test_permission_complete_false_when_no_page_permission(self) -> None:
        # 只有全局权限（无 page_id）不算本页权限完成。
        self.fixture.write_permission_registry([{
            "id": "PERM.SESSION.REFRESH", "status": "APPROVED",
            "capability": "CAPABILITY.SESSION_REFRESH", "resource": "session", "action": "refresh",
        }])
        result = self.module.scaffold_page_spec(self.fixture.root)
        registry = result["registry"]["outputs/frontend/10_planned/page-readiness-registry.yaml"]
        readiness = next(e for e in registry["pages"] if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["permission_complete"])

    def test_section_21_renders_gap_checklist_with_todo_marker(self) -> None:
        # PR7: §21 renders per-page gap checklist from frontend-gap-checklist.yaml.
        self.fixture.write_gap_checklist([
            {"id": "page.PAGE.X.PAGE.X.composition", "page_id": "PAGE.X", "scope_type": "page",
             "scope_id": "PAGE.X", "dimension": "composition", "status": "not_filled",
             "decision": "", "owner": "", "due_date": "", "rationale": "", "ai_drafted": True},
            {"id": "page.PAGE.X.PAGE.X.api", "page_id": "PAGE.X", "scope_type": "page",
             "scope_id": "PAGE.X", "dimension": "api", "status": "filled",
             "decision": "accept", "owner": "alice", "due_date": "", "rationale": "ok", "ai_drafted": True},
        ])
        md = self._scaffold_md()
        self.assertIn("## 21. GAP Checklist", md)
        self.assertIn("frontend-gap-checklist", md)
        self.assertIn("composition", md)
        self.assertIn("**TODO**", md)
        self.assertIn("filled", md)
        self.assertIn("accept", md)
        self.assertIn("alice", md)

    def test_section_21_todo_placeholder_when_gap_checklist_absent(self) -> None:
        md = self._scaffold_md()
        self.assertIn("## 21. GAP Checklist", md)
        self.assertIn("frontend-gap-checklist 暂无本页条目", md)

    # --- PR2: state_complete tightening + state pruning (items 6, 7) --------

    def test_state_complete_requires_lifecycle_non_empty(self) -> None:
        # PR2 item 6: a state row with owner but no lifecycle -> state_complete=False.
        self.fixture.write_screen_blueprint(
            "PAGE.X", states=["ready"],
            api_requirements=[{"id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED"}],
        )
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X", "page_id": "PAGE.X", "category": "server", "owner": "store"},
        ])
        result = self.module.scaffold_page_spec(self.fixture.root)
        readiness = next(e for e in result["registry"][
            "outputs/frontend/10_planned/page-readiness-registry.yaml"]["pages"]
            if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["state_complete"])

    def test_state_complete_requires_page_states_cover_expected(self) -> None:
        # PR2 item 7: a query API infers {loading,success,error,empty}; a page
        # whose page.states is missing them -> state_complete=False even with
        # owner+lifecycle filled.
        self.fixture.write_screen_blueprint(
            "PAGE.X", states=["ready"],  # missing loading/success/error/empty
            api_requirements=[{"id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED"}],
        )
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X", "page_id": "PAGE.X", "category": "server",
             "owner": "store", "lifecycle": "invalidated on save"},
        ])
        result = self.module.scaffold_page_spec(self.fixture.root)
        readiness = next(e for e in result["registry"][
            "outputs/frontend/10_planned/page-readiness-registry.yaml"]["pages"]
            if e["page_id"] == "PAGE.X")["readiness"]
        self.assertFalse(readiness["state_complete"])

    def test_state_complete_passes_when_page_states_cover_expected(self) -> None:
        # Same page but page.states covers the inferred expected set -> True.
        self.fixture.write_screen_blueprint(
            "PAGE.X", states=["loading", "success", "error", "empty"],
            api_requirements=[{"id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED"}],
        )
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X", "page_id": "PAGE.X", "category": "server",
             "owner": "store", "lifecycle": "invalidated on save"},
        ])
        result = self.module.scaffold_page_spec(self.fixture.root)
        readiness = next(e for e in result["registry"][
            "outputs/frontend/10_planned/page-readiness-registry.yaml"]["pages"]
            if e["page_id"] == "PAGE.X")["readiness"]
        self.assertTrue(readiness["state_complete"])

    def test_action_prefix_infers_required_states(self) -> None:
        # PR2 rule library: ACTION.EDIT infers {dirty,saving,save_failed,conflict};
        # ACTION.DELETE infers {confirm,saving,save_failed}. The fixture page
        # starts with ACTION.EDIT (from __init__); verify the inference directly.
        self.assertEqual(
            self.module._action_required_states("ACTION.EDIT"),
            {"dirty", "saving", "save_failed", "conflict"},
        )
        self.assertEqual(
            self.module._action_required_states("ACTION.QUERY_DETAIL"),
            {"loading", "success", "error", "empty"},
        )
        self.assertEqual(
            self.module._action_required_states("ACTION.DELETE"),
            {"confirm", "saving", "save_failed"},
        )
        self.assertEqual(
            self.module._action_required_states("ACTION.EXPORT_ALL"),
            {"saving", "save_failed"},
        )
        # Unmatched action infers nothing.
        self.assertEqual(self.module._action_required_states("ACTION.WEIRD"), set())

    def test_action_required_states_strips_instance_suffix(self) -> None:
        # PR3 item 11: blueprint_action_id may return 'ACTION.EXPORT:all' (instanced);
        # state inference must strip the ':instance' suffix before matching the
        # prefix rule library, so an instanced EXPORT still infers {saving,save_failed}.
        self.assertEqual(
            self.module._action_required_states("ACTION.EXPORT:all"),
            {"saving", "save_failed"},
        )
        self.assertEqual(
            self.module._action_required_states("ACTION.EDIT:selected"),
            {"dirty", "saving", "save_failed", "conflict"},
        )

    def test_section_3_renders_instanced_action_id(self) -> None:
        # PR3 item 11: a blueprint action with instance_id renders as
        # 'ACTION.X:instance_id' in the §3 Actions list.
        self.fixture.write_screen_blueprint(
            "PAGE.X", actions=[],  # clear default ACTION.EDIT
        )
        # Rewrite the blueprint with an instanced action (write_screen_blueprint
        # takes plain action strings, so write the file directly).
        import json as _json
        safe = "PAGE.X"
        (self.fixture.planned / "screen-blueprints" / f"{safe}.yaml").write_text(
            _json.dumps({
                "schema_version": 1, "document_type": "screen-blueprint",
                "blueprint_sha256": BASELINE_SHA,
                "page": {
                    "id": "PAGE.X", "status": "APPROVED", "template": {"id": "PAGE.DETAIL"},
                    "regions": [{"id": "REGION.CONTENT", "slots": {}}],
                    "states": ["ready"],
                    "actions": [{"action": "ACTION.EXPORT", "instance_id": "all"}],
                    "api_requirements": [],
                },
            }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        md = self._scaffold_md()
        self.assertIn("`ACTION.EXPORT:all`", md)

    def test_template_expected_states_form_baseline(self) -> None:
        # PR2 item 7: page-template expected_states is the baseline; union with
        # action/API inference. Here the template declares expected_states and
        # the page covers them (no query API) -> state_complete True.
        self.fixture.write_page_template_registry([
            {"id": "PAGE.DETAIL", "name_zh": "详情页",
             "regions": ["REGION.CONTENT"], "expected_states": ["loading", "success", "error"]},
        ])
        self.fixture.write_screen_blueprint(
            "PAGE.X", template_id="PAGE.DETAIL", states=["loading", "success", "error", "ready"],
        )
        self.fixture.write_state_ownership([
            {"state_id": "STATE.X", "page_id": "PAGE.X", "category": "server",
             "owner": "store", "lifecycle": "invalidated on save"},
        ])
        result = self.module.scaffold_page_spec(self.fixture.root)
        readiness = next(e for e in result["registry"][
            "outputs/frontend/10_planned/page-readiness-registry.yaml"]["pages"]
            if e["page_id"] == "PAGE.X")["readiness"]
        self.assertTrue(readiness["state_complete"])

    def test_state_coverage_warnings_for_missing_and_extra(self) -> None:
        # PR2: check_page_spec surfaces missing (blocking) + extra (non-blocking)
        # state coverage as warnings. The fixture page has ACTION.EDIT (infers
        # dirty/saving/save_failed/conflict) but page.states=["ready"].
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="DRAFT")])
        report = self.module.check_page_spec(self.fixture.root)
        missing_warning = any("缺少 expected" in w and "PAGE.X" in w for w in report["warnings"])
        extra_warning = any("多出 expected" in w and "PAGE.X" in w for w in report["warnings"])
        self.assertTrue(missing_warning, f"expected missing-state warning, got: {report['warnings']}")
        self.assertTrue(extra_warning, f"expected extra-state warning, got: {report['warnings']}")

    def test_state_coverage_silent_when_no_expected_derivable(self) -> None:
        # No actions/APIs that match the rule library + no template expected_states
        # -> no expected set -> no coverage warnings (state_complete degrades to
        # owner+lifecycle only).
        self.fixture.write_screen_blueprint("PAGE.X", actions=[], states=["ready"])
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="DRAFT")])
        report = self.module.check_page_spec(self.fixture.root)
        self.assertFalse(any("expected" in w for w in report["warnings"]))

    def test_data_model_producer_wired_into_governance_orchestrator(self) -> None:
        # B-layer: compile_governance_factsources now produces §6 registries.
        governance = _load_module(
            "compile_frontend_governance_factsources",
            SCRIPTS / "compile_frontend_governance_factsources.py",
        )
        docs = governance.compile_governance_factsources(self.fixture.root)
        self.assertIn("outputs/frontend/10_planned/data-model-registry.yaml", docs)
        self.assertIn("outputs/frontend/10_planned/field-semantic-registry.yaml", docs)
        self.assertEqual(docs["outputs/frontend/10_planned/data-model-registry.yaml"]["document_type"],
                         "data-model-registry")

    def test_component_demand_dual_track_in_governance(self) -> None:
        # Bug #4 C: component-selection-register now carries a derived per-page
        # component_demand track (alongside the global component_selections catalog).
        self.fixture.write_component_registry(["DATA.TABLE"])
        self.fixture.write_screen_blueprint(
            "PAGE.X", regions=[{"id": "REGION.CONTENT", "component": "DATA.TABLE"}]
        )
        governance = _load_module(
            "compile_frontend_governance_factsources_dual",
            SCRIPTS / "compile_frontend_governance_factsources.py",
        )
        docs = governance.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/component-selection-register.yaml"]
        self.assertIn("component_demand", reg)
        demand = reg["component_demand"]
        self.assertEqual(len(demand), 1)
        self.assertEqual(demand[0]["page_id"], "PAGE.X")
        self.assertEqual(demand[0]["component_ref"], "DATA.TABLE")
        self.assertTrue(demand[0]["registered"])

    def test_attest_cross_check_flags_true_dim_with_todo_md(self) -> None:
        # P0-3 六.1: READY page with business_complete=true but §1 MD all-TODO
        # -> attest cross-check must flag the false attestation.
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        # Regenerate MD views (§1 is a TODO placeholder - no BP-business-contract).
        self.module.main(["--project-root", str(self.fixture.root), "--scaffold", "--confirm"])
        report = self.module.check_page_spec(self.fixture.root)
        self.assertTrue(
            any("虚假 attest" in e and "business_complete" in e for e in report["errors"]),
            f"expected attest error for business_complete, got: {report['errors']}",
        )

    def test_attest_cross_check_silent_when_md_absent(self) -> None:
        # No MD generated -> cannot cross-check -> no attest error (skip, not block).
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        report = self.module.check_page_spec(self.fixture.root)
        self.assertFalse(any("虚假 attest" in e for e in report["errors"]))

    def test_normalize_api_requirement_ids_migrates_hyphen_to_dot(self) -> None:
        # Bug #3 B: --normalize-ids migrates API-REQ-X-Y -> API_REQ.X.Y across
        # api-requirement-registry + screen-blueprints + data-model + interaction.
        api_req = _load_module(
            "compile_frontend_api_requirements",
            SCRIPTS / "compile_frontend_api_requirements.py",
        )
        # Existing registry with a hyphen-form id + human-filled field (preserved).
        _write(self.fixture.planned / "api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API-REQ-AUTHENTICATE-1", "type": "query",
                              "name_zh": "登录", "status": "ACCEPTED"}],
        })
        # Screen blueprint references the same id (object form).
        self.fixture.write_screen_blueprint("PAGE.X", api_requirements=[
            {"id": "API-REQ-AUTHENTICATE-1", "type": "query", "method": "POST",
             "path": "/auth/login", "status": "ACCEPTED"}])
        # data-model references it via source_requirement_id.
        self.fixture.write_data_model(
            models=[{"id": "MODEL.X.DTO", "page_id": "PAGE.X", "layer": "api_dto",
                     "source_requirement_id": "API-REQ-AUTHENTICATE-1", "fields": []}],
            fields=[],
        )
        changed = api_req.normalize_api_requirement_ids(self.fixture.root)
        # All three files changed; ids now dot-form.
        self.assertIn("outputs/frontend/10_planned/api-requirement-registry.yaml", changed)
        reg = changed["outputs/frontend/10_planned/api-requirement-registry.yaml"]
        self.assertEqual(reg["requirements"][0]["id"], "API_REQ.AUTHENTICATE.1")
        self.assertEqual(reg["requirements"][0]["name_zh"], "登录")  # human field preserved
        sb = changed["outputs/frontend/10_planned/screen-blueprints/PAGE.X.yaml"]
        self.assertEqual(sb["page"]["api_requirements"][0]["id"], "API_REQ.AUTHENTICATE.1")
        dm = changed["outputs/frontend/10_planned/data-model-registry.yaml"]
        self.assertEqual(dm["models"][0]["source_requirement_id"], "API_REQ.AUTHENTICATE.1")

    def test_normalize_api_requirement_ids_idempotent(self) -> None:
        api_req = _load_module("compile_frontend_api_requirements_idem",
                               SCRIPTS / "compile_frontend_api_requirements.py")
        _write(self.fixture.planned / "api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.X.Y", "type": "query", "status": "ACCEPTED"}],
        })
        # Already dot-form -> nothing to normalize.
        self.assertEqual({}, api_req.normalize_api_requirement_ids(self.fixture.root))


class PageSpecPR4SectionBindingTests(unittest.TestCase):
    """PR4: §1/§13/§14/§15/§17/§10 render the per-page slice from their registry
    (no longer hardcoded TODO). When the registry has rows for the page, the
    section renders a real table bound to stable ids; when it has no rows, the
    section renders an explicit TODO + '无本页条目' note (§0 anti-臆想).
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_page_spec_pr4", PAGE_SPEC_SCRIPT)
        self.fixture = _PageSpecFixture(Path(self.tmp.name))

    def _scaffold_md(self) -> str:
        result = self.module.scaffold_page_spec(self.fixture.root)
        md_path = next(iter(result["md"]))
        return result["md"][md_path].decode("utf-8")

    def test_section_1_renders_business_contract_from_registry(self) -> None:
        self.fixture.write_bp_business_contract([{
            "page_id": "PAGE.X", "status": "PROPOSED",
            "business_goal": ["查看订单"], "actors": ["运营"],
            "primary_task": ["筛选订单"], "secondary_tasks": ["导出"],
        }])
        md = self._scaffold_md()
        self.assertIn("查看订单", md)
        self.assertIn("运营", md)
        self.assertIn("筛选订单", md)
        self.assertIn("PROPOSED", md)
        # The §1 "无本页条目" note must NOT appear (data is present).
        self.assertNotIn("bp-business-contract 暂无本页条目", md)

    def test_section_1_todo_placeholder_when_no_contract(self) -> None:
        md = self._scaffold_md()
        self.assertIn("bp-business-contract 暂无本页条目", md)
        self.assertIn("| 页面业务目标 | TODO | UNRESOLVED |", md)

    def test_section_13_renders_fixture_plan_from_registry(self) -> None:
        self.fixture.write_fixture_plan([{
            "id": "FIXTURE.API_REQ.X.GET", "status": "DRAFT",
            "name": "查询X", "scenario": "API_REQ.X.GET", "page_id": "PAGE.X",
        }])
        md = self._scaffold_md()
        self.assertIn("`FIXTURE.API_REQ.X.GET`", md)
        self.assertIn("API_REQ.X.GET", md)
        self.assertIn("查询X", md)
        self.assertNotIn("test-fixture-plan 暂无本页条目", md)

    def test_section_14_renders_boundary_allowed_and_protected(self) -> None:
        self.fixture.write_implementation_boundary_plan([{
            "id": "BOUNDARY.PAGE.X", "page_id": "PAGE.X", "status": "PROPOSED",
            "scope": "PAGE.X",
            "allowed_layers": ["region:REGION.CONTENT", "action:ACTION.EDIT"],
            "forbidden_layers": ["HTTP Client", "Router"],
        }])
        md = self._scaffold_md()
        self.assertIn("`BOUNDARY.PAGE.X`", md)
        self.assertIn("region:REGION.CONTENT", md)
        self.assertIn("action:ACTION.EDIT", md)
        self.assertIn("HTTP Client", md)
        self.assertNotIn("implementation-boundary-plan 暂无本页条目", md)

    def test_section_14_renders_must_reuse_and_planned_changes(self) -> None:
        self.fixture.write_implementation_boundary_plan([{
            "id": "BOUNDARY.PAGE.X", "page_id": "PAGE.X", "status": "PROPOSED",
            "scope": "PAGE.X",
            "allowed_layers": ["region:REGION.CONTENT"],
            "forbidden_layers": ["HTTP Client"],
            "must_reuse": [{"type": "component", "path": "CONTROL.BUTTON", "requirement": "按钮必须复用"}],
            "planned_changes": [{"change_type": "add", "path": "src/pages/x/index.vue", "reason": "新增页面"}],
        }])
        md = self._scaffold_md()
        self.assertIn("CONTROL.BUTTON", md)
        self.assertIn("按钮必须复用", md)
        self.assertIn("src/pages/x/index.vue", md)
        self.assertIn("### 14.3 必须复用", md)
        self.assertIn("### 14.4 计划新增、修改、删除", md)

    def test_section_14_empty_reuse_renders_note_not_todo(self) -> None:
        self.fixture.write_implementation_boundary_plan([{
            "id": "BOUNDARY.PAGE.X", "page_id": "PAGE.X", "status": "PROPOSED",
            "scope": "PAGE.X",
            "allowed_layers": ["region:REGION.CONTENT"],
            "forbidden_layers": ["HTTP Client"],
        }])
        md = self._scaffold_md()
        self.assertIn("本页无额外必须复用项", md)
        self.assertIn("本页无计划变更", md)
        # 关键：§14 空态（boundary 存在但 must_reuse/planned_changes 空）不被
        # _md_section_is_todo 判定为 TODO（attest 交叉检查不误报）。
        self.assertFalse(self.module._md_section_is_todo(md, 14))

    def test_section_15_renders_negative_constraints(self) -> None:
        self.fixture.write_negative_constraint([{
            "id": "NEG.PAGE.X.DELETE", "page_id": "PAGE.X", "status": "PROPOSED",
            "description": "禁止未经二次确认执行删除", "severity": "blocker",
            "source_refs": ["ACTION.DELETE"],
        }])
        md = self._scaffold_md()
        self.assertIn("`NEG.PAGE.X.DELETE`", md)
        self.assertIn("禁止未经二次确认执行删除", md)
        self.assertIn("blocker", md)
        self.assertIn("`ACTION.DELETE`", md)
        self.assertNotIn("negative-constraint 暂无本页条目", md)

    def test_section_17_renders_issue_register(self) -> None:
        self.fixture.write_issue_register([{
            "id": "ISSUE.PAGE.X.1", "page_id": "PAGE.X", "status": "UNRESOLVED",
            "type": "QUESTION", "description": "权限模型未定",
        }])
        md = self._scaffold_md()
        self.assertIn("`ISSUE.PAGE.X.1`", md)
        self.assertIn("权限模型未定", md)
        self.assertIn("UNRESOLVED", md)
        self.assertNotIn("issue-register 暂无本页条目", md)

    def test_section_10_renders_business_rules(self) -> None:
        self.fixture.write_business_rule_registry([{
            "id": "RULE.PAGE.X.1", "page_id": "PAGE.X", "status": "PROPOSED",
            "description": "金额不可为负", "scenario": "保存订单",
            "frontend_responsibility": "表单校验", "backend_responsibility": "最终校验",
            "source_refs": ["FIELD.AMOUNT"],
        }])
        md = self._scaffold_md()
        self.assertIn("`RULE.PAGE.X.1`", md)
        self.assertIn("金额不可为负", md)
        self.assertIn("表单校验", md)
        self.assertNotIn("business-rule-registry 暂无本页条目", md)

    def test_section_9_renders_permission_registry(self) -> None:
        self.fixture.write_permission_registry([{
            "id": "PERM.ORDER.VIEW", "status": "APPROVED",
            "capability": "CAPABILITY.ORDER_VIEW",
            "resource": "order", "action": "view",
        }])
        md = self._scaffold_md()
        self.assertIn("CAPABILITY.ORDER_VIEW", md)
        self.assertIn("order", md)
        self.assertIn("view", md)
        self.assertIn("`PERM.ORDER.VIEW`", md)

    def test_section_9_todo_when_no_permission(self) -> None:
        md = self._scaffold_md()
        # 无 permission-registry 时 §9 回退 TODO 行（非 capability 数据）。
        self.assertIn(
            "| TODO | 页面/动作/字段/数据 | route/action/field/data | hidden/disabled/readonly | TODO |",
            md,
        )

    def test_section_9_renders_page_and_global_permission(self) -> None:
        self.fixture.write_permission_registry([
            {"id": "PERM.ORDER.VIEW", "status": "APPROVED",
             "capability": "CAPABILITY.ORDER_VIEW", "resource": "order", "action": "view",
             "page_id": "PAGE.X"},
            {"id": "PERM.SESSION.REFRESH", "status": "APPROVED",
             "capability": "CAPABILITY.SESSION_REFRESH", "resource": "session", "action": "refresh"},
        ])
        md = self._scaffold_md()
        self.assertIn("CAPABILITY.ORDER_VIEW", md)       # 本页权限（page_id 匹配）
        self.assertIn("CAPABILITY.SESSION_REFRESH", md)  # 全局权限（无 page_id）
        self.assertIn("本页权限 1 条 + 全局权限 1 条", md)

    def test_section_12_renders_observability_requirements(self) -> None:
        self.fixture.write_observability_requirements([
            {"id": "OBS.PAGE.PAGE.X", "page_id": "PAGE.X", "status": "PROPOSED",
             "scope": "page", "scope_id": "PAGE.X", "category": "analytics",
             "description": "页面须声明 page-view 事件", "priority": "P0", "owner": "alice"},
            {"id": "OBS.PAGE.PAGE.X.METRICS", "page_id": "PAGE.X", "status": "PROPOSED",
             "scope": "page", "scope_id": "PAGE.X", "category": "metrics",
             "description": "采集核心性能指标", "priority": "P1", "owner": "bob"},
        ])
        md = self._scaffold_md()
        self.assertIn("`OBS.PAGE.PAGE.X`", md)
        self.assertIn("analytics", md)
        self.assertIn("alice", md)
        self.assertIn("核心性能指标", md)
        self.assertIn("`universal:monitoring-logging-protocol`（运行诊断）", md)
        self.assertIn("`universal:analytics-protocol`（业务行为分析）", md)
        self.assertIn("`universal:performance-protocol`（性能预算与 RUM 统计口径）", md)
        self.assertNotIn("observability-requirements 暂无本页条目", md)

    def test_section_12_todo_when_no_observability_rows(self) -> None:
        md = self._scaffold_md()
        self.assertIn("observability-requirements 暂无本页条目", md)
        self.assertIn("`universal:monitoring-logging-protocol`（运行诊断）", md)
        self.assertIn("| TODO | TODO | TODO | TODO | TODO | TODO | TODO |", md)

    def test_sections_show_no_entry_note_for_other_page(self) -> None:
        # A registry with entries for a DIFFERENT page -> this page shows 无本页条目.
        self.fixture.write_issue_register([{
            "id": "ISSUE.OTHER.1", "page_id": "PAGE.OTHER", "status": "UNRESOLVED",
            "type": "QUESTION", "description": "x",
        }])
        md = self._scaffold_md()
        self.assertIn("issue-register 暂无本页条目", md)

    def test_section_12_renders_security_requirements_from_registry(self) -> None:
        # PR2: §12.2 renders security requirements bound to the page.
        self.fixture.write_security_requirements([
            {"id": "SEC.PAGE.PAGE.X.CSP", "scope": "page", "scope_id": "PAGE.X",
             "category": "csp-security-headers", "description": "CSP",
             "status": "PROPOSED", "priority": "P0", "owner": "sec-owner"},
        ])
        md = self._scaffold_md()
        self.assertIn("### 12.2 安全治理", md)
        self.assertIn("`SEC.PAGE.PAGE.X.CSP`", md)
        self.assertIn("csp-security-headers", md)
        self.assertIn("sec-owner", md)

    def test_section_12_security_todo_when_registry_absent(self) -> None:
        md = self._scaffold_md()
        self.assertIn("### 12.2 安全治理", md)
        self.assertIn("security-requirements 暂无本页条目", md)

    def test_section_12_renders_i18n_requirements_from_registry(self) -> None:
        # PR3: §12.3 renders i18n requirements bound to the page.
        self.fixture.write_i18n_requirements([
            {"id": "I18N.PAGE.PAGE.X.LOCALE", "scope": "page", "scope_id": "PAGE.X",
             "category": "locale-identification", "description": "Locale policy",
             "status": "PROPOSED", "priority": "P0", "owner": "i18n-owner"},
        ])
        md = self._scaffold_md()
        self.assertIn("### 12.3 国际化治理", md)
        self.assertIn("`I18N.PAGE.PAGE.X.LOCALE`", md)
        self.assertIn("locale-identification", md)
        self.assertIn("i18n-owner", md)

    def test_section_12_i18n_todo_when_registry_absent(self) -> None:
        md = self._scaffold_md()
        self.assertIn("### 12.3 国际化治理", md)
        self.assertIn("i18n-requirements 暂无本页条目", md)

    def test_section_12_renders_a11y_requirements_from_registry(self) -> None:
        # PR4: §12.4 renders a11y requirements bound to the page (scope=page).
        self.fixture.write_a11y_requirements([
            {"id": "A11Y.PAGE.PAGE.X.SEMANTICS_HTML", "scope": "page", "scope_id": "PAGE.X",
             "category": "semantics-html", "description": "语义 HTML",
             "status": "PROPOSED", "priority": "P0", "owner": "a11y-owner"},
            {"id": "A11Y.PAGE.PAGE.X.KEYBOARD_FOCUS", "scope": "page", "scope_id": "PAGE.X",
             "category": "keyboard-focus", "description": "键盘焦点",
             "status": "PROPOSED", "priority": "P1", "owner": "a11y-owner"},
        ])
        md = self._scaffold_md()
        self.assertIn("### 12.4 可访问性治理", md)
        self.assertIn("`A11Y.PAGE.PAGE.X.SEMANTICS_HTML`", md)
        self.assertIn("semantics-html", md)
        self.assertIn("a11y-owner", md)
        self.assertIn("`A11Y.PAGE.PAGE.X.KEYBOARD_FOCUS`", md)
        self.assertNotIn("a11y-requirements 暂无本页条目", md)

    def test_section_12_a11y_todo_when_registry_absent(self) -> None:
        md = self._scaffold_md()
        self.assertIn("### 12.4 可访问性治理", md)
        self.assertIn("a11y-requirements 暂无本页条目", md)

        # §0-§20 + appendices all present after the PR4 restructuring.
        md = self._scaffold_md()
        import re
        heads = re.findall(r"^## (.+)$", md, re.M)
        numbered = [int(h.split(".")[0]) for h in heads if h[0].isdigit()]
        for section in range(0, 22):
            self.assertIn(section, numbered, f"section §{section} missing")
        for appendix in ("附录A", "附录B", "附录C"):
            self.assertTrue(any(h.startswith(appendix) for h in heads), f"{appendix} missing")

    def test_attest_cross_check_flags_business_true_with_todo_section_1(self) -> None:
        # READY page, business_complete=true, but no bp-business-contract -> §1 is
        # TODO -> attest cross-check flags the false attestation (unchanged behavior).
        self.fixture.write_registry([self.fixture.entry("PAGE.X", status="READY")])
        self.module.main(["--project-root", str(self.fixture.root), "--scaffold", "--confirm"])
        report = self.module.check_page_spec(self.fixture.root)
        self.assertTrue(
            any("虚假 attest" in e and "business_complete" in e for e in report["errors"]),
            f"expected attest error for business_complete, got: {report['errors']}",
        )


class PageSpecValidatorWiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_validator_gate_silent_when_registry_absent(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator
        _PageSpecFixture(self.root)
        self.assertEqual([], validator._cross_check_page_spec(self.root))

    def test_validator_gate_blocks_when_registry_present(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator
        fixture = _PageSpecFixture(self.root)
        fixture.write_registry([])  # uncovered
        errors = validator._cross_check_page_spec(self.root)
        self.assertTrue(errors)
        self.assertTrue(all(e.startswith("page-spec: ") for e in errors))


class BriefPageSpecTocTests(unittest.TestCase):
    """When page-readiness-registry is adopted, BRIEF per-page section -> TOC."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_brief_falls_back_when_registry_absent(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import compile_frontend_preimplementation as preimp
        # No page-readiness-registry -> TOC helper returns []
        self.assertEqual([], preimp._page_spec_toc_lines(self.root))

    def test_brief_toc_when_registry_present(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import compile_frontend_preimplementation as preimp
        fixture = _PageSpecFixture(self.root)
        fixture.write_registry([fixture.entry("PAGE.X", status="READY")])
        toc = preimp._page_spec_toc_lines(self.root)
        self.assertEqual(1, len(toc))
        self.assertIn("PAGE.X", toc[0])
        self.assertIn("READY", toc[0])
        self.assertIn("page-specs/PAGE.X.md", toc[0])


class PageSpecPR5StructuralYamlTests(unittest.TestCase):
    """PR5: structural YAML governance enrichment renders in the per-page spec MD.

    The page-spec renderer binds the new PR5 fields from component-registry,
    data-model-registry, api-requirement-registry, state-ownership-matrix and
    interaction-contract-registry without rewriting the factsource bodies.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_page_spec_pr5", PAGE_SPEC_SCRIPT)
        self.fixture = _PageSpecFixture(Path(self.tmp.name))

    def _scaffold_md(self) -> str:
        result = self.module.scaffold_page_spec(self.fixture.root)
        md_path = next(iter(result["md"]))
        return result["md"][md_path].decode("utf-8")

    def test_section_5_renders_component_pr5_columns(self) -> None:
        _write(self.fixture.planned / "component-registry.yaml", {
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": BASELINE_SHA,
            "components": [{
                "capability_id": "DATA.TABLE",
                "spec_source": "vendor_ref",
                "vendor_api_ref": ["https://example.com/table"],
                "stability": "stable",
                "anti_patterns": ["raw_vendor_import"],
            }],
        })
        self.fixture.write_screen_blueprint(
            "PAGE.X", regions=[{"id": "REGION.CONTENT", "component": "DATA.TABLE"}]
        )
        md = self._scaffold_md()
        self.assertIn("vendor_ref", md)
        self.assertIn("stable", md)
        self.assertIn("raw_vendor_import", md)
        self.assertIn("[1]", md)

    def test_section_6_renders_data_model_pr5_columns(self) -> None:
        _write(self.fixture.planned / "data-model-registry.yaml", {
            "schema_version": 1, "document_type": "data-model-registry",
            "blueprint_sha256": BASELINE_SHA,
            "models": [{
                "id": "MODEL.X.DTO", "page_id": "PAGE.X", "layer": "api_dto",
                "immutability": "immutable",
                "transform_function": "mapDtoToDomain",
                "mapping_rules": [{"source": "raw", "target": "domain", "field_id": "F.X"}],
                "fields": [{"field_id": "F.X"}],
            }],
        })
        _write(self.fixture.planned / "field-semantic-registry.yaml", {
            "schema_version": 1, "document_type": "field-semantic-registry",
            "blueprint_sha256": BASELINE_SHA,
            "fields": [{"id": "F.X", "business_meaning": "名", "type": "string", "sensitivity": "internal"}],
        })
        md = self._scaffold_md()
        self.assertIn("immutable", md)
        self.assertIn("mapDtoToDomain", md)
        self.assertIn("1 rules", md)
        self.assertIn("internal", md)

    def test_section_7_renders_api_lifecycle_columns(self) -> None:
        _write(self.fixture.planned / "api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{
                "id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED",
                "contract_drift_status": "aligned", "api_lifecycle": "deprecated",
                "migration_path": "Migrate to API_REQ.X.GET_V2",
            }],
        })
        self.fixture.write_screen_blueprint("PAGE.X", api_requirements=[
            {"id": "API_REQ.X.GET", "type": "query", "operation_id": "OP_X_LIST",
             "method": "GET", "path": "/api/v1/x", "status": "ACCEPTED"},
        ])
        md = self._scaffold_md()
        self.assertIn("aligned", md)
        self.assertIn("deprecated", md)
        self.assertIn("Migrate to API_REQ.X.GET_V2", md)

    def test_section_8_renders_state_pr5_columns(self) -> None:
        _write(self.fixture.planned / "state-ownership-matrix.yaml", {
            "schema_version": 1, "document_type": "state-ownership-matrix",
            "blueprint_sha256": BASELINE_SHA,
            "states": [{
                "state_id": "STATE.X.READY", "page_id": "PAGE.X", "category": "server",
                "owner": "store", "lifecycle": "load on mount",
                "isolation_key": "per_user", "persistence_boundary": "session",
                "derived_from": ["url.query"], "memoization_scope": "page",
                "recovery_point": True,
            }],
        })
        md = self._scaffold_md()
        self.assertIn("isolation", md)
        self.assertIn("per_user", md)
        self.assertIn("session", md)
        self.assertIn("url.query", md)
        self.assertIn("page", md)
        self.assertIn("✓", md)

    def test_section_4_renders_interaction_pr5_columns(self) -> None:
        self.fixture.write_interaction_registry([
            {"id": "INTERACTION.PAGE.X.EDIT", "status": "APPROVED",
             "scope": {"page_id": "PAGE.X", "region_id": "REGION.CONTENT"},
             "trigger": {"type": "click", "target": "button"},
             "action_id": "ACTION.EDIT", "api_requirement_ids": [],
             "interaction_mode": "single",
             "feedback": {"loading": True, "success": True},
             "debounce_ms": 150,
             "abort_on_retrigger": True,
             "platform_inputs": ["mouse", "keyboard"],
             "vendor_api_ref": ["https://example.com/click"]},
        ])
        md = self._scaffold_md()
        self.assertIn("single", md)
        self.assertIn("150ms", md)
        self.assertIn("`mouse`, `keyboard`", md)
        self.assertIn("loading, success", md)
        self.assertIn("[1]", md)


if __name__ == "__main__":
    unittest.main()
