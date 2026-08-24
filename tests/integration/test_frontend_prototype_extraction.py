"""Integration tests for compile_frontend_prototype_extraction.py.

Covers the two-artifact prototype extraction gate (UX layer model):

- The gate is conditional on design_baseline.baseline_source == prototype-derived;
  every other baseline source leaves it silent.
- Both artifacts are required when it does activate.
- Every page must be READY with all three layers (scope/structure/skeleton) filled.
- Every missed_aspects_checklist item must be addressed with a resolution - the
  guarantee that a prototype's silence does not become the implementation's.
- style_adoption must be declared; copy/adapt must bind the project's token chain,
  reference-only must justify itself.
- Screen Blueprint coverage must be bidirectional (no skipped page either way).
- --scaffold derives both skeletons and never overwrites human work.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
PROTOTYPE_SCRIPT = SCRIPTS / "compile_frontend_prototype_extraction.py"

BASELINE_SHA = "a" * 64
PROTOTYPE_REF = "doc/prototype/order-detail.html"

MISSED_ASPECTS = (
    "permission",
    "error",
    "loading",
    "empty_data",
    "concurrent_conflict",
    "save_failure",
    "partial_success",
    "real_data_volume",
    "keyboard_behavior",
    "api_contract",
    "audit",
    # PR-8a (S10/S11): hidden_surfaces / in_page_forms / in_page_tables.
    "hidden_surfaces",
    "in_page_forms",
    "in_page_tables",
)
LEGACY_MISSED_ASPECTS = MISSED_ASPECTS[:11]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _PrototypeFixture:
    """A project whose design baseline is prototype-derived, with one page."""

    def __init__(self, tmp: Path, baseline_source: str = "prototype-derived"):
        self.root = tmp
        self.planned = tmp / "outputs/frontend/10_planned"
        self.planned.mkdir(parents=True, exist_ok=True)

        _write(tmp / "outputs/frontend/00_input/blueprint-baseline.yaml", {
            "schema_version": 1,
            "document_type": "blueprint-baseline",
            "blueprint": {"sha256": BASELINE_SHA},
        })
        self.write_style_ownership(baseline_source)
        self.write_screen_blueprint("PAGE.ORDER_DETAIL")

    def write_style_ownership(self, baseline_source: str) -> None:
        _write(self.planned / "style-ownership-registry.yaml", {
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
            ],
            "layers": [{"scope": "design-token", "owner": "src/styles/tokens.css"}],
            "third_party_style_owners": [],
            "design_baseline": {
                "status": "confirmed",
                "baseline_source": baseline_source,
                "source_ref": PROTOTYPE_REF,
                "confirmed_by": "test",
                "confirmed_at": "2026-08-05T00:00:00+00:00",
                "notes": "",
            },
        })

    def write_screen_blueprint(self, page_id: str) -> None:
        safe = page_id.replace("/", "-").replace(":", "-")
        _write(self.planned / "screen-blueprints" / f"{safe}.yaml", {
            "schema_version": 1,
            "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": page_id,
                "status": "APPROVED",
                "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.PAGE_HEADER", "slots": {}}],
                "states": ["ready"],
                "actions": [],
                "api_requirements": [],
            },
        })

    def write_ux_content(self, **overrides) -> dict:
        """A complete, gate-passing scope+structure+skeleton extraction."""
        page = {
            "page_id": "PAGE.ORDER_DETAIL",
            "status": "READY",
            "prototype_frame_ref": "frames/order-detail.png",
            "screen_blueprint_ref": "outputs/frontend/10_planned/screen-blueprints/PAGE.ORDER_DETAIL.yaml",
            "scope_extraction": {
                "content_elements": ["订单标题", "状态标签", "明细表格", "导出按钮"],
                "functional_requirements": ["用户可导出当前订单明细"],
                "out_of_scope": [],
                "business_document_crosscheck": "已对照 BP 订单域，无冲突",
            },
            "structure_extraction": {
                "information_architecture": ["摘要区在上，明细 Tabs 在下"],
                "interaction_flows": [],
                "navigation_relations": ["从 PAGE.ORDER_LIST 行点击进入"],
                "state_transitions": ["ready"],
            },
            "skeleton_extraction": {
                "layout_regions": [
                    {"id": "REGION.PAGE_HEADER", "slot": "PAGE_SLOT.HEADER", "contains": ["订单标题"]},
                ],
                "action_placements": [],
                "matched_page_template": "PAGE.DETAIL",
                "matched_components": [],
                "responsive_notes": [],
            },
            "missed_aspects_checklist": [
                {
                    "aspect": aspect,
                    "addressed": True,
                    "resolution": f"{aspect} 已在页面蓝图/注册表声明",
                    "resolved_in": "outputs/frontend/10_planned/screen-blueprints/PAGE.ORDER_DETAIL.yaml",
                }
                for aspect in MISSED_ASPECTS
            ],
        }
        document = {
            "schema_version": 1,
            "document_type": "prototype-ux-content-spec",
            "blueprint_sha256": BASELINE_SHA,
            "prototype_ref": PROTOTYPE_REF,
            "extracted_layers": ["scope", "structure", "skeleton"],
            "pages": [page],
            "completeness_attestation": {
                "confirmed": True,
                "confirmed_by": "test",
                "confirmed_at": "2026-08-05T00:00:00+00:00",
                "notes": "",
            },
            "unresolved": [],
        }
        document.update(overrides)
        _write(self.planned / "prototype-ux-content-spec.yaml", document)
        return document

    def write_visual(self, **overrides) -> dict:
        """A complete, gate-passing surface extraction (style_adoption: copy)."""
        document = {
            "schema_version": 1,
            "document_type": "prototype-visual-spec",
            "blueprint_sha256": BASELINE_SHA,
            "prototype_ref": PROTOTYPE_REF,
            "extracted_layers": ["surface"],
            "style_adoption": "copy",
            "adoption_rationale": "原型即视觉权威，项目无既有设计系统",
            "token_chain_ref": {
                "token_source": "src/styles/tokens.json",
                "token_entry": "src/styles/tokens.css",
                "token_generation_command": "pnpm run tokens:build",
                "written_to_source": True,
            },
            "visual_tokens": {
                "color": [{"name": "color.brand.primary", "value": "#1F6FEB", "adopted": True}],
                "typography": [],
                "spacing": [{"name": "spacing.md", "value": "16px", "adopted": True}],
                "radius": [],
                "shadow": [],
                "elevation": [],
                "motion": [],
                "breakpoint": [],
            },
            "component_visual_treatment": [],
            "design_baseline_ref": {
                "baseline_source": "prototype-derived",
                "source_ref": PROTOTYPE_REF,
                "confirmed_by": "test",
                "confirmed_at": "2026-08-05T00:00:00+00:00",
            },
            "rejected_visuals": [],
            "extraction_notes": [],
            "unresolved": [],
        }
        document.update(overrides)
        _write(self.planned / "prototype-visual-spec.yaml", document)
        return document


class PrototypeExtractionGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_prototype_extraction", PROTOTYPE_SCRIPT)

    def fixture(self, baseline_source: str = "prototype-derived") -> _PrototypeFixture:
        return _PrototypeFixture(Path(self.tmp.name), baseline_source=baseline_source)

    def check(self, fixture: _PrototypeFixture) -> dict:
        return self.module.check_prototype_extraction(fixture.root)

    # --- trigger condition -------------------------------------------------

    def test_non_prototype_baseline_leaves_gate_silent(self) -> None:
        fixture = self.fixture(baseline_source="design-system")
        report = self.check(fixture)
        self.assertFalse(report["applicable"])
        self.assertEqual([], report["errors"])

    def test_prototype_baseline_activates_gate(self) -> None:
        fixture = self.fixture()
        report = self.check(fixture)
        self.assertTrue(report["applicable"])
        self.assertTrue(report["errors"])

    def test_spec_baseline_activates_gate(self) -> None:
        """PR-08: spec-derived baseline also triggers the extraction gate."""
        fixture = self.fixture(baseline_source="spec-derived")
        report = self.check(fixture)
        self.assertTrue(report["applicable"])
        self.assertTrue(report["errors"])

    # --- both artifacts required ------------------------------------------

    def test_missing_both_artifacts_blocks(self) -> None:
        fixture = self.fixture()
        report = self.check(fixture)
        joined = " ".join(report["errors"])
        self.assertIn("prototype-ux-content-spec.yaml", joined)
        self.assertIn("prototype-visual-spec.yaml", joined)

    def test_missing_visual_artifact_alone_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        report = self.check(fixture)
        self.assertTrue(any("prototype-visual-spec.yaml" in e for e in report["errors"]))

    def test_complete_pair_passes(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual()
        report = self.check(fixture)
        self.assertEqual([], report["errors"])
        self.assertEqual("copy", report["style_adoption"])

    def test_complete_pair_without_local_html_keeps_reconciliation_silent(self) -> None:
        """PR-8a backward compat (PRD 12.3): prototype_ref points at no local
        HTML file, so the reconciliation sub-report key is OMITTED entirely -
        the report's key set (hence stdout) is byte-identical to the pre-8a
        gate, with zero added errors."""
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual()
        report = self.check(fixture)
        self.assertEqual([], report["errors"])
        self.assertNotIn("denominator_reconciliation", report)
        # Exact pre-8a key set ("ok" is added by main(), not by the check).
        self.assertEqual(
            {
                "applicable", "baseline_source", "ux_content_path", "visual_path",
                "errors", "warnings", "ux_content_exists", "visual_exists",
                "screen_blueprint_pages", "prototype_ref", "style_adoption",
            },
            set(report),
        )

    # --- the no-lost-UX-content guarantee ---------------------------------

    def test_unaddressed_missed_aspect_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["missed_aspects_checklist"][0]["addressed"] = False
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("未闭环原型缺失项: permission" in e for e in report["errors"]))

    def test_addressed_without_resolution_counts_as_unaddressed(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["missed_aspects_checklist"][1]["resolution"] = ""
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("没有 resolution 说明" in e for e in report["errors"]))

    def test_dropped_aspect_from_checklist_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["missed_aspects_checklist"] = [
            item for item in document["pages"][0]["missed_aspects_checklist"]
            if item["aspect"] != "audit"
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("缺少必查项: audit" in e for e in report["errors"]))

    # --- PR-8a: the three new extraction-completeness aspects (S10/S11) -----

    def test_new_aspect_unaddressed_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        next(
            item for item in document["pages"][0]["missed_aspects_checklist"]
            if item["aspect"] == "hidden_surfaces"
        )["addressed"] = False
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("未闭环原型缺失项: hidden_surfaces" in e for e in report["errors"]))

    def test_dropped_new_aspect_blocks(self) -> None:
        """A legacy 11-aspect file now fails the 14-aspect gate until backfilled."""
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["missed_aspects_checklist"] = [
            item for item in document["pages"][0]["missed_aspects_checklist"]
            if item["aspect"] in LEGACY_MISSED_ASPECTS
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        joined = " ".join(report["errors"])
        self.assertIn("缺少必查项: hidden_surfaces", joined)
        self.assertIn("缺少必查项: in_page_forms", joined)
        self.assertIn("缺少必查项: in_page_tables", joined)

    # --- PR-8a Surface 一等化: page-level surface registrations -------------

    def test_dangling_page_surface_blocks(self) -> None:
        """surface_type 非 page 而无 entry_trigger = 悬空交互面，fail-closed."""
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = [
            {"id": "SURFACE.ORDER_DETAIL.ADJUST", "surface_type": "modal", "description": "调差弹窗"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("缺少 entry_trigger" in e for e in report["errors"]))
        self.assertTrue(any("悬空" in e for e in report["errors"]))

    def test_invalid_page_surface_type_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = [
            {"id": "SURFACE.X", "surface_type": "popup", "entry_trigger": "打开"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("surface_type" in e and "非法" in e for e in report["errors"]))

    def test_duplicate_page_surface_ids_block(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = [
            {"id": "SURFACE.ORDER_DETAIL.ADJUST", "surface_type": "modal",
             "entry_trigger": "action=ADJUST 打开"},
            {"id": "SURFACE.ORDER_DETAIL.ADJUST", "surface_type": "drawer",
             "entry_trigger": "action=ADJUST 打开"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("surfaces id 重复" in e for e in report["errors"]))

    def test_registered_page_surfaces_pass(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = [
            {"id": "SURFACE.ORDER_DETAIL.ADJUST", "surface_type": "modal",
             "entry_trigger": "PAGE.ORDER_DETAIL 的 action=ADJUST 打开",
             "description": "订单调差弹窗"},
            {"id": "SURFACE.ORDER_DETAIL.FILTER", "surface_type": "drawer",
             "entry_trigger": "PAGE.ORDER_DETAIL 的 action=FILTER 打开",
             "description": "筛选侧滑"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertEqual([], report["errors"])

    # --- three-layer substance --------------------------------------------

    def test_draft_page_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["status"] = "DRAFT"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("未 READY" in e for e in report["errors"]))

    def test_todo_placeholder_layer_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["structure_extraction"]["information_architecture"] = [
            "TODO: 描述原型的信息分组与层级"
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("结构层缺少 information_architecture" in e for e in report["errors"]))

    def test_unmatched_page_template_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["skeleton_extraction"]["matched_page_template"] = "TODO: 匹配模板"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("未匹配 page-template-registry" in e for e in report["errors"]))

    def test_component_gap_without_record_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["skeleton_extraction"]["matched_components"] = [
            {"prototype_element": "自定义状态胶囊", "match_status": "gap", "gap_ref": ""}
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("禁止自造组件" in e for e in report["errors"]))

    # --- bidirectional Screen Blueprint coverage ---------------------------

    def test_uncovered_screen_blueprint_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_screen_blueprint("PAGE.ORDER_LIST")
        fixture.write_ux_content()
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("PAGE.ORDER_LIST 缺少原型提取记录" in e for e in report["errors"]))

    def test_extraction_page_without_blueprint_blocks(self) -> None:
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["page_id"] = "PAGE.GHOST"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        joined = " ".join(report["errors"])
        self.assertIn("PAGE.GHOST 没有对应的 Screen Blueprint", joined)

    # --- style_adoption: the adopt-or-not decision ------------------------

    def test_undeclared_style_adoption_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(style_adoption="TODO: 选择 copy / adapt / reference-only")
        report = self.check(fixture)
        self.assertTrue(any("未声明 style_adoption" in e for e in report["errors"]))

    def test_reference_only_passes_without_tokens(self) -> None:
        """Declining the prototype's visuals is legitimate when justified."""
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(
            style_adoption="reference-only",
            adoption_rationale="项目已有品牌规范，原型仅作交互参考",
            token_chain_ref={"token_source": "", "token_entry": "",
                             "token_generation_command": "", "written_to_source": False},
            visual_tokens={"color": [], "typography": [], "spacing": [], "radius": [],
                           "shadow": [], "elevation": [], "motion": [], "breakpoint": []},
        )
        report = self.check(fixture)
        self.assertEqual([], report["errors"])
        self.assertEqual("reference-only", report["style_adoption"])

    def test_reference_only_without_rationale_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(
            style_adoption="reference-only",
            adoption_rationale="",
            visual_tokens={"color": [], "typography": [], "spacing": [], "radius": [],
                           "shadow": [], "elevation": [], "motion": [], "breakpoint": []},
        )
        report = self.check(fixture)
        self.assertTrue(any("必须说明理由" in e for e in report["errors"]))

    def test_copy_with_mismatched_token_chain_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(token_chain_ref={
            "token_source": "src/styles/other-tokens.json",
            "token_entry": "src/styles/tokens.css",
            "token_generation_command": "pnpm run tokens:build",
            "written_to_source": True,
        })
        report = self.check(fixture)
        self.assertTrue(any("token_chain_ref.token_source" in e for e in report["errors"]))

    def test_copy_not_written_to_source_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(token_chain_ref={
            "token_source": "src/styles/tokens.json",
            "token_entry": "src/styles/tokens.css",
            "token_generation_command": "pnpm run tokens:build",
            "written_to_source": False,
        })
        report = self.check(fixture)
        self.assertTrue(any("written_to_source" in e for e in report["errors"]))

    def test_copy_without_any_token_blocks(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(visual_tokens={
            "color": [], "typography": [], "spacing": [], "radius": [],
            "shadow": [], "elevation": [], "motion": [], "breakpoint": [],
        })
        report = self.check(fixture)
        self.assertTrue(any("visual_tokens 全为空" in e for e in report["errors"]))

    # --- same-prototype consistency ---------------------------------------

    def test_divergent_prototype_refs_block(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content()
        fixture.write_visual(prototype_ref="doc/prototype/other.html")
        report = self.check(fixture)
        self.assertTrue(any("引用了不同原型" in e for e in report["errors"]))

    def test_prototype_ref_must_match_design_baseline(self) -> None:
        fixture = self.fixture()
        fixture.write_ux_content(prototype_ref="doc/prototype/stale.html")
        fixture.write_visual(prototype_ref="doc/prototype/stale.html")
        report = self.check(fixture)
        self.assertTrue(any("design_baseline.source_ref" in e for e in report["errors"]))

    # --- scaffolding -------------------------------------------------------

    def test_scaffold_derives_both_artifacts_and_fails_its_own_gate(self) -> None:
        fixture = self.fixture()
        documents = self.module.scaffold_prototype_extraction(fixture.root)
        self.assertEqual(
            {
                "outputs/frontend/10_planned/prototype-ux-content-spec.yaml",
                "outputs/frontend/10_planned/prototype-visual-spec.yaml",
            },
            set(documents),
        )
        ux = documents["outputs/frontend/10_planned/prototype-ux-content-spec.yaml"]
        page = ux["pages"][0]
        self.assertEqual("PAGE.ORDER_DETAIL", page["page_id"])
        self.assertEqual("DRAFT", page["status"])
        # The full checklist is pre-seeded unaddressed: the scaffold deliberately
        # does not pretend the prototype's omissions have been resolved.
        self.assertEqual(len(MISSED_ASPECTS), len(page["missed_aspects_checklist"]))
        self.assertTrue(all(not i["addressed"] for i in page["missed_aspects_checklist"]))
        # PR-8a: every scaffolded page carries an empty surfaces skeleton so
        # in-page interactive surfaces have a registration slot.
        self.assertEqual([], page["surfaces"])
        # style_adoption is left undecided: a human must choose it.
        visual = documents["outputs/frontend/10_planned/prototype-visual-spec.yaml"]
        self.assertTrue(visual["style_adoption"].startswith("TODO"))

    def test_scaffold_is_silent_for_non_prototype_baseline(self) -> None:
        fixture = self.fixture(baseline_source="framework-default")
        self.assertEqual({}, self.module.scaffold_prototype_extraction(fixture.root))

    def test_scaffold_derives_spec_source_when_baseline_is_spec(self) -> None:
        """PR-08: spec-derived scaffold marks pages source=spec with a TODO spec_ref."""
        fixture = self.fixture(baseline_source="spec-derived")
        documents = self.module.scaffold_prototype_extraction(fixture.root)
        ux = documents["outputs/frontend/10_planned/prototype-ux-content-spec.yaml"]
        page = ux["pages"][0]
        self.assertEqual("spec", page["source"])
        self.assertFalse(page["html_present"])
        self.assertTrue(page["spec_ref"].startswith("TODO"))

    def test_spec_page_missing_spec_ref_blocks(self) -> None:
        """PR-08: source=spec without spec_ref is a fail-closed blocker."""
        fixture = self.fixture(baseline_source="spec-derived")
        document = fixture.write_ux_content()
        document["pages"][0]["source"] = "spec"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("缺少 spec_ref" in e for e in report["errors"]))

    def test_scaffold_never_overwrites_completed_extraction(self) -> None:
        fixture = self.fixture()
        completed = fixture.write_ux_content()
        target = fixture.planned / "prototype-ux-content-spec.yaml"
        before = target.read_bytes()
        exit_code = self.module.main([
            "--project-root", str(fixture.root), "--scaffold", "--confirm",
        ])
        self.assertEqual(0, exit_code)
        self.assertEqual(before, target.read_bytes())
        self.assertEqual("READY", completed["pages"][0]["status"])
        # The absent sibling is created by the same run.
        self.assertTrue((fixture.planned / "prototype-visual-spec.yaml").is_file())

    def test_scaffold_backfills_legacy_eleven_aspect_file(self) -> None:
        """PR-8a merge-preserving re-run: a legacy 11-aspect extraction gains
        exactly the three new unaddressed aspects; every human field survives."""
        fixture = self.fixture()
        document = fixture.write_ux_content()
        document["pages"][0]["missed_aspects_checklist"] = [
            item for item in document["pages"][0]["missed_aspects_checklist"]
            if item["aspect"] in LEGACY_MISSED_ASPECTS
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        target = fixture.planned / "prototype-ux-content-spec.yaml"

        exit_code = self.module.main([
            "--project-root", str(fixture.root), "--scaffold", "--confirm",
        ])
        self.assertEqual(0, exit_code)
        backfilled = json.loads(target.read_text(encoding="utf-8"))
        checklist = backfilled["pages"][0]["missed_aspects_checklist"]
        self.assertEqual(14, len(checklist))
        appended = [item for item in checklist if item["aspect"] not in LEGACY_MISSED_ASPECTS]
        self.assertEqual(
            {"hidden_surfaces", "in_page_forms", "in_page_tables"},
            {item["aspect"] for item in appended},
        )
        self.assertTrue(all(item["addressed"] is False for item in appended))
        # Human content is untouched: legacy resolutions, scope elements, refs.
        legacy_items = [item for item in checklist if item["aspect"] in LEGACY_MISSED_ASPECTS]
        self.assertTrue(all(item["addressed"] is True for item in legacy_items))
        self.assertEqual(
            document["pages"][0]["scope_extraction"]["content_elements"],
            backfilled["pages"][0]["scope_extraction"]["content_elements"],
        )
        self.assertEqual(
            document["pages"][0]["screen_blueprint_ref"],
            backfilled["pages"][0]["screen_blueprint_ref"],
        )
        # A second re-run changes nothing (byte-identical idempotence).
        after_first = target.read_bytes()
        self.assertEqual(0, self.module.main([
            "--project-root", str(fixture.root), "--scaffold", "--confirm",
        ]))
        self.assertEqual(after_first, target.read_bytes())
        # The backfilled aspects now fail the 14-aspect gate until a human
        # closes them - the scaffold never pretends they were resolved.
        fixture.write_visual()
        report = self.check(fixture)
        self.assertTrue(any("未闭环原型缺失项: hidden_surfaces" in e for e in report["errors"]))


class PrototypeExtractionValidatorWiringTests(unittest.TestCase):
    """The validator and P2 gate must both route through the same check."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_validator_gate_is_silent_for_non_prototype_baseline(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator

        _PrototypeFixture(self.root, baseline_source="manual")
        self.assertEqual([], validator._cross_check_prototype_extraction(self.root))

    def test_validator_gate_blocks_for_prototype_baseline(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator

        _PrototypeFixture(self.root, baseline_source="prototype-derived")
        errors = validator._cross_check_prototype_extraction(self.root)
        self.assertTrue(errors)
        self.assertTrue(all(e.startswith("prototype-extraction: ") for e in errors))


    def test_validator_gate_blocks_for_spec_baseline(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator

        _PrototypeFixture(self.root, baseline_source="spec-derived")
        errors = validator._cross_check_prototype_extraction(self.root)
        self.assertTrue(errors)
        self.assertTrue(all(e.startswith("prototype-extraction: ") for e in errors))


if __name__ == "__main__":
    unittest.main()
