"""Integration tests for reconcile_prototype_denominators.py (PR-8a).

Scenario S10 (原型交互面漏提取): an HTML prototype carries four interactive-
surface features (dialog tag / role="dialog" / modal class word / drawer class
word). With zero registered surfaces the reconciliation must expose EXACTLY
four blockers (one per unregistered feature); registering the four surfaces
with entry triggers must zero them out.

Scenario S11 (表单字段/表格设计丢失): form fields (<input>/<select>/<textarea>)
and tables (<table>) that were never registered in form-governance /
data-model-registry must block; completing the registrations must zero them.

Plus: determinism (same HTML -> same counts), comment noise guard, the
explicit denominator_exceptions mechanism (fail-closed on over-exemption and
malformed entries), page scoping, backward compatibility (no local HTML ->
not applicable, byte-identical silence), and the wiring into
compile_frontend_prototype_extraction.py --check.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
RECONCILE_SCRIPT = SCRIPTS / "reconcile_prototype_denominators.py"
PROTOTYPE_SCRIPT = SCRIPTS / "compile_frontend_prototype_extraction.py"

BASELINE_SHA = "a" * 64
PROTOTYPE_REF = "doc/prototype/order-detail.html"

MISSED_ASPECTS = (
    "permission", "error", "loading", "empty_data", "concurrent_conflict",
    "save_failure", "partial_success", "real_data_volume", "keyboard_behavior",
    "api_contract", "audit", "hidden_surfaces", "in_page_forms", "in_page_tables",
)

# S10 fixture: exactly four interactive-surface DOM features, nothing else.
S10_HTML = """<!DOCTYPE html>
<html><head><title>订单详情</title></head>
<body>
<main class="page">
  <!-- 注释掉的模板不计入分母: <dialog id="ghost"></dialog>
       <div class="modal-mask"></div> <input name="ghost"> <table></table> -->
  <h1>订单详情</h1>
  <dialog id="adjust-cost"><p>调差弹窗</p></dialog>
  <div role="dialog" id="reject-confirm"><p>驳回确认</p></div>
  <div class="modal-mask" id="export-modal">导出弹窗</div>
  <aside class="drawer right" id="filter-drawer">筛选侧滑</aside>
</main>
</body></html>
"""

# S11 fixture: 4 input + 1 select + 1 textarea = 6 form fields, 2 tables,
# plus one commented-out input that must NOT count.
S11_HTML = """<!DOCTYPE html>
<html><head><title>成本明细</title></head>
<body>
<form>
  <input name="order-no">
  <input name="amount" type="number">
  <input name="currency">
  <input name="owner">
  <select name="status"><option>PAID</option></select>
  <textarea name="remark"></textarea>
  <!-- <input name="commented-out"> -->
</form>
<table id="items"><tr><th>物料</th></tr></table>
<table id="fees"><tr><th>费用</th></tr></table>
</body></html>
"""

# Exceptions fixture: 5 real inputs where one is a global search box noise.
EXCEPTIONS_HTML = """<!DOCTYPE html>
<html><body>
<header><input name="global-search"></header>
<form>
  <input name="a">
  <input name="b">
  <input name="c">
  <input name="d">
</form>
</body></html>
"""


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _checklist(addressed: bool = True) -> list[dict]:
    return [
        {
            "aspect": aspect,
            "addressed": addressed,
            "resolution": f"{aspect} 已闭环" if addressed else "",
            "resolved_in": "outputs/frontend/10_planned/screen-blueprints/PAGE.ORDER_DETAIL.yaml",
        }
        for aspect in MISSED_ASPECTS
    ]


class _ReconcileFixture:
    """A prototype-derived project with one page and a local HTML prototype.

    ``html=None`` skips writing the prototype file (for directory prototypes
    the test assembles itself, and for URL refs no local file may exist).
    """

    def __init__(self, tmp: Path, html: str | None = S10_HTML, prototype_ref: str = PROTOTYPE_REF):
        self.root = tmp
        self.planned = tmp / "outputs/frontend/10_planned"
        self.planned.mkdir(parents=True, exist_ok=True)
        _write(tmp / "outputs/frontend/00_input/blueprint-baseline.yaml", {
            "schema_version": 1,
            "document_type": "blueprint-baseline",
            "blueprint": {"sha256": BASELINE_SHA},
        })
        _write(self.planned / "style-ownership-registry.yaml", {
            "schema_version": 1,
            "document_type": "style-ownership-registry",
            "blueprint_sha256": BASELINE_SHA,
            "global_entry": "src/styles/index.css",
            "token_entry": "src/styles/tokens.css",
            "token_source": "src/styles/tokens.json",
            "token_generation_command": "pnpm run tokens:build",
            "design_baseline": {
                "status": "confirmed",
                "baseline_source": "prototype-derived",
                "source_ref": prototype_ref,
                "confirmed_by": "test",
                "confirmed_at": "2026-08-23T00:00:00+00:00",
            },
        })
        _write(self.planned / "screen-blueprints/PAGE.ORDER_DETAIL.yaml", {
            "schema_version": 1,
            "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.ORDER_DETAIL",
                "status": "APPROVED",
                "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.PAGE_HEADER", "slots": {}}],
                "states": ["ready"],
                "actions": [],
                "api_requirements": [],
            },
        })
        if html is not None:
            self.write_prototype_html(html, prototype_ref)
        self.write_ux_content()
        self.write_visual()

    def write_prototype_html(self, html: str, prototype_ref: str) -> None:
        target = self.root.joinpath(*Path(prototype_ref.replace("\\", "/")).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")

    def write_ux_content(self, **overrides) -> dict:
        page = {
            "page_id": "PAGE.ORDER_DETAIL",
            "status": "READY",
            "prototype_frame_ref": PROTOTYPE_REF,
            "screen_blueprint_ref": "outputs/frontend/10_planned/screen-blueprints/PAGE.ORDER_DETAIL.yaml",
            "source": "prototype",
            "scope_extraction": {
                "content_elements": ["订单标题", "状态标签"],
                "functional_requirements": [],
                "out_of_scope": [],
                "business_document_crosscheck": "已对照 BP，无冲突",
            },
            "structure_extraction": {
                "information_architecture": ["摘要在上"],
                "interaction_flows": [],
                "navigation_relations": [],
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
            "missed_aspects_checklist": _checklist(),
            "surfaces": [],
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
                "confirmed_at": "2026-08-23T00:00:00+00:00",
                "notes": "",
            },
            "unresolved": [],
        }
        document.update(overrides)
        _write(self.planned / "prototype-ux-content-spec.yaml", document)
        return document

    def write_visual(self, **overrides) -> None:
        document = {
            "schema_version": 1,
            "document_type": "prototype-visual-spec",
            "blueprint_sha256": BASELINE_SHA,
            "prototype_ref": PROTOTYPE_REF,
            "extracted_layers": ["surface"],
            "style_adoption": "reference-only",
            "adoption_rationale": "项目已有品牌规范，原型仅作交互参考",
            "token_chain_ref": {
                "token_source": "", "token_entry": "",
                "token_generation_command": "", "written_to_source": False,
            },
            "visual_tokens": {category: [] for category in (
                "color", "typography", "spacing", "radius",
                "shadow", "elevation", "motion", "breakpoint")},
            "component_visual_treatment": [],
            "design_baseline_ref": {
                "baseline_source": "prototype-derived",
                "source_ref": PROTOTYPE_REF,
                "confirmed_by": "test",
                "confirmed_at": "2026-08-23T00:00:00+00:00",
            },
            "rejected_visuals": [],
            "extraction_notes": [],
            "unresolved": [],
        }
        document.update(overrides)
        _write(self.planned / "prototype-visual-spec.yaml", document)

    def write_form_governance(self, fields: list[str], *, status: str = "APPROVED") -> None:
        _write(self.planned / "form-governance.yaml", {
            "schema_version": 1,
            "document_type": "form-governance",
            "blueprint_sha256": BASELINE_SHA,
            "forms": [{
                "id": "FORM.ORDER_DETAIL",
                "status": status,
                "name": "订单详情表单",
                "fields": [{"id": field, "label": field} for field in fields],
            }],
        })

    def write_data_model(self, grid_count: int) -> None:
        _write(self.planned / "data-model-registry.yaml", {
            "schema_version": 1,
            "document_type": "data-model-registry",
            "blueprint_sha256": BASELINE_SHA,
            "models": [
                {
                    "id": f"MODEL.ORDER_DETAIL.GRID.{index}",
                    "layer": "grid_row",
                    "page_id": "PAGE.ORDER_DETAIL",
                    "fields": [{"field_id": f"COL.{index}.{column}"} for column in ("a", "b")],
                }
                for index in range(grid_count)
            ],
        })

    def write_surface_registry(self, surfaces: list[dict]) -> None:
        _write(self.planned / "application-surface-registry.yaml", {
            "schema_version": 1,
            "document_type": "application-surface-registry",
            "blueprint_sha256": BASELINE_SHA,
            "surfaces": surfaces,
        })


S10_SURFACES = [
    {
        "id": "SURFACE.ORDER_DETAIL.ADJUST_COST",
        "surface_type": "modal",
        "entry_trigger": "PAGE.ORDER_DETAIL 的 action=ADJUST_COST 打开",
        "description": "调差弹窗",
    },
    {
        "id": "SURFACE.ORDER_DETAIL.REJECT",
        "surface_type": "modal",
        "entry_trigger": "PAGE.ORDER_DETAIL 的 action=REJECT 打开",
        "description": "驳回确认",
    },
    {
        "id": "SURFACE.ORDER_DETAIL.EXPORT",
        "surface_type": "modal",
        "entry_trigger": "PAGE.ORDER_DETAIL 的 action=EXPORT 打开",
        "description": "导出弹窗",
    },
    {
        "id": "SURFACE.ORDER_DETAIL.FILTER",
        "surface_type": "drawer",
        "entry_trigger": "PAGE.ORDER_DETAIL 的 action=FILTER 打开",
        "description": "筛选侧滑",
    },
]


class ReconcilePrototypeDenominatorsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("reconcile_prototype_denominators", RECONCILE_SCRIPT)

    def fixture(self, html: str = S10_HTML, prototype_ref: str = PROTOTYPE_REF) -> _ReconcileFixture:
        return _ReconcileFixture(Path(self.tmp.name), html=html, prototype_ref=prototype_ref)

    def reconcile(self, fixture: _ReconcileFixture) -> dict:
        return self.module.reconcile_prototype_denominators(fixture.root)

    # --- S10: interactive surfaces exposed then closed ----------------------

    def test_s10_four_surface_features_zero_registered_first_round(self) -> None:
        """S10 first round: 4 DOM surface features, 0 registered -> 4 blockers."""
        fixture = self.fixture(html=S10_HTML)
        report = self.reconcile(fixture)
        self.assertTrue(report["applicable"])
        self.assertFalse(report["ok"])
        surface_blockers = [b for b in report["blockers"] if b["feature_type"] == "surface"]
        self.assertEqual(4, len(surface_blockers))
        self.assertEqual(4, surface_blockers[0]["dom_count"])
        self.assertEqual(0, surface_blockers[0]["registered_count"])
        self.assertEqual("PAGE.ORDER_DETAIL", surface_blockers[0]["page"])
        for blocker in surface_blockers:
            self.assertEqual(
                {"feature_type", "dom_count", "registered_count", "page", "detail"},
                set(blocker),
            )

    def test_s10_registering_all_surfaces_zeros_blockers(self) -> None:
        """S10 second round: register the 4 surfaces with entry triggers -> 0."""
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = S10_SURFACES
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])
        self.assertTrue(report["ok"])

    def test_s10_partial_registration_leaves_deficit_blockers(self) -> None:
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = S10_SURFACES[:3]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        surface_blockers = [b for b in report["blockers"] if b["feature_type"] == "surface"]
        self.assertEqual(1, len(surface_blockers))
        self.assertEqual(3, surface_blockers[0]["registered_count"])

    def test_s10_registry_surfaces_count_toward_the_page(self) -> None:
        """application-surface-registry interactive surfaces attributed via
        page_id count as registrations; deprecated ones do not."""
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = S10_SURFACES[:2]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_surface_registry([
            {"id": "SURFACE.EXPORT", "name": "导出弹窗", "kind": "widget",
             "disposition": "embedded", "surface_type": "modal",
             "entry_trigger": "action=EXPORT 打开", "page_id": "PAGE.ORDER_DETAIL",
             "status": "approved"},
            {"id": "SURFACE.FILTER", "name": "筛选侧滑", "kind": "widget",
             "disposition": "embedded", "surface_type": "drawer",
             "entry_trigger": "action=FILTER 打开", "page_id": "PAGE.ORDER_DETAIL",
             "status": "deprecated"},
        ])
        report = self.reconcile(fixture)
        surface_blockers = [b for b in report["blockers"] if b["feature_type"] == "surface"]
        # 4 DOM - (2 page surfaces + 1 active registry modal; deprecated 不计) = 1
        self.assertEqual(1, len(surface_blockers))
        self.assertEqual(3, surface_blockers[0]["registered_count"])

    # --- DEF-A: type <-> DOM-signature mapping (no reverse false blockers) ---

    def _write_surfaces(self, fixture: _ReconcileFixture, surfaces: list[dict]) -> None:
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = surfaces
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)

    def test_in_page_view_registration_never_blocks(self) -> None:
        """假阳性 #1: in-page-view 无 DOM 签名，合法登记不得出反向 blocker."""
        fixture = self.fixture(
            html='<div class="page"><section class="tab-pane"><p>页内新界面</p></section></div>'
        )
        self._write_surfaces(fixture, [
            {"id": "SURFACE.ORDER_DETAIL.DETAIL_VIEW", "surface_type": "in-page-view",
             "entry_trigger": "PAGE.ORDER_DETAIL 的 action=SHOW_DETAIL 打开",
             "description": "三级菜单内页内新界面"},
        ])
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])
        self.assertTrue(report["ok"])

    def test_swipe_panel_schema_spelling_class_aligns(self) -> None:
        """假阳性 #2: schema 拼法 swipe-panel 与 regex 词表对齐（slider-panel 兼容）."""
        for class_word in ("swipe-panel", "slider-panel", "swiper", "carousel"):
            with self.subTest(class_word=class_word):
                fixture = self.fixture(html=f'<div class="{class_word}">x</div>')
                self._write_surfaces(fixture, [
                    {"id": "SURFACE.ORDER_DETAIL.SWIPE", "surface_type": "swipe-panel",
                     "entry_trigger": "PAGE.ORDER_DETAIL 的 action=SWIPE 打开",
                     "description": "侧滑面板"},
                ])
                report = self.reconcile(fixture)
                self.assertEqual(1, report["pages"]["PAGE.ORDER_DETAIL"]["dom"]["surface"])
                self.assertEqual(0, report["blocker_count"])

    def test_page_typed_surface_registration_never_blocks(self) -> None:
        """假阳性 #3: schema 明文邀请的 page 型子视图登记不得出反向 blocker."""
        fixture = self.fixture(html='<div class="page"><p>普通内容</p></div>')
        self._write_surfaces(fixture, [
            {"id": "SURFACE.ORDER_DETAIL.SUB_VIEW", "surface_type": "page",
             "description": "页内子视图（页面分母由 coverage gate 把守）"},
        ])
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])

    def test_signature_type_mapping_is_pinned(self) -> None:
        """钉死 类型↔DOM 词表 映射：签名类型的 DOM 特征逐一对账（漏登记仍爆
        blocker），非签名类型既不进分母也不进分子（不能吸收分母）。"""
        signature_snippets = {
            "modal": ('<dialog id="a"></dialog>', '<div role="dialog">b</div>',
                      '<div class="modal">c</div>'),
            "drawer": ('<aside class="drawer right">d</aside>',),
            "swipe-panel": ('<div class="swiper">e</div>', '<div class="slider-panel">f</div>',
                            '<div class="swipe-panel">g</div>', '<div class="carousel">h</div>'),
        }
        non_signature_types = ("in-page-view", "page")
        for surface_type, snippets in signature_snippets.items():
            for snippet in snippets:
                with self.subTest(surface_type=surface_type, snippet=snippet):
                    fixture = self.fixture(html=snippet)
                    report = self.reconcile(fixture)
                    self.assertEqual(1, report["pages"]["PAGE.ORDER_DETAIL"]["dom"]["surface"])
                    # Zero signature registrations -> one forward blocker.
                    self.assertEqual(1, report["blocker_count"])
                    # One registration of the matching signature type -> zero.
                    self._write_surfaces(fixture, [
                        {"id": "SURFACE.ORDER_DETAIL.X", "surface_type": surface_type,
                         "entry_trigger": f"action=OPEN_{surface_type.replace('-', '_')} 打开"},
                    ])
                    report = self.reconcile(fixture)
                    self.assertEqual(0, report["blocker_count"], report["blockers"])
                    # A non-signature registration cannot absorb the denominator.
                    for non_signature in non_signature_types:
                        with self.subTest(absorbed_by=non_signature):
                            self._write_surfaces(fixture, [
                                {"id": "SURFACE.ORDER_DETAIL.X", "surface_type": non_signature,
                                 "entry_trigger": "action=OPEN 打开"},
                            ])
                            report = self.reconcile(fixture)
                            self.assertEqual(1, report["blocker_count"])

    def test_s10_forward_path_survives_the_mapping(self) -> None:
        """(d) S10 正向链路不回退：modal/drawer 特征漏登记仍逐项爆 blocker."""
        fixture = self.fixture(html=S10_HTML)
        report = self.reconcile(fixture)
        surface_blockers = [b for b in report["blockers"] if b["feature_type"] == "surface"]
        self.assertEqual(4, len(surface_blockers))

    # --- 放行条件 2: unscoped pages are visible as compiler warnings ---------

    def _directory_fixture_without_frame_ref(self) -> _ReconcileFixture:
        root = Path(self.tmp.name)
        prototype_dir = root / "doc/prototype"
        prototype_dir.mkdir(parents=True, exist_ok=True)
        (prototype_dir / "order-detail.html").write_text(
            "<div class='page'><p>详情</p></div>", encoding="utf-8"
        )
        (prototype_dir / "order-list.html").write_text(
            "<div class='page'><p>列表</p></div>", encoding="utf-8"
        )
        fixture = _ReconcileFixture(root, html=None, prototype_ref="doc/prototype")
        document = fixture.write_ux_content()
        document["prototype_ref"] = "doc/prototype"
        # No resolvable prototype_frame_ref -> the page cannot be scoped.
        document["pages"][0]["prototype_frame_ref"] = "frames/order-detail.png"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual(
            prototype_ref="doc/prototype",
            design_baseline_ref={
                "baseline_source": "prototype-derived",
                "source_ref": "doc/prototype",
                "confirmed_by": "test",
                "confirmed_at": "2026-08-23T00:00:00+00:00",
            },
        )
        return fixture

    def test_unscoped_pages_surface_as_compiler_warning(self) -> None:
        module = _load_module("compile_frontend_prototype_extraction", PROTOTYPE_SCRIPT)
        fixture = self._directory_fixture_without_frame_ref()
        report = module.check_prototype_extraction(fixture.root)
        self.assertEqual([], report["errors"])
        self.assertTrue(any("PAGE.ORDER_DETAIL" in w and "未参与计数对账" in w
                            for w in report["warnings"]))

    # --- OBS-3: structural exception validation runs for every page ----------

    def test_malformed_exception_on_unscoped_page_blocks(self) -> None:
        """畸形豁免不得藏身不可对账页：结构校验先于 scope continue 执行."""
        fixture = self._directory_fixture_without_frame_ref()
        document = json.loads(
            (fixture.planned / "prototype-ux-content-spec.yaml").read_text(encoding="utf-8")
        )
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "form_field", "count": 1},  # no reason
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        exception_blockers = [b for b in report["blockers"] if b["feature_type"] == "exception"]
        self.assertEqual(1, len(exception_blockers))
        self.assertEqual("PAGE.ORDER_DETAIL", exception_blockers[0]["page"])

    def test_malformed_exception_on_html_absent_page_blocks(self) -> None:
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["html_present"] = False
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "*", "count": 3, "reason": "整类豁免"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        exception_blockers = [b for b in report["blockers"] if b["feature_type"] == "exception"]
        self.assertEqual(1, len(exception_blockers))

    # --- S11: form fields and table designs exposed then closed -------------

    def test_s11_missing_form_fields_and_tables_block(self) -> None:
        fixture = self.fixture(html=S11_HTML)
        fixture.write_form_governance(fields=["order-no", "amount"])
        fixture.write_data_model(grid_count=1)
        report = self.reconcile(fixture)
        field_blockers = [b for b in report["blockers"] if b["feature_type"] == "form_field"]
        table_blockers = [b for b in report["blockers"] if b["feature_type"] == "table"]
        self.assertEqual(4, len(field_blockers))  # 6 DOM - 2 registered
        self.assertEqual(6, field_blockers[0]["dom_count"])
        self.assertEqual(2, field_blockers[0]["registered_count"])
        self.assertEqual(1, len(table_blockers))  # 2 DOM - 1 grid model

    def test_s11_completing_registrations_zeros_blockers(self) -> None:
        fixture = self.fixture(html=S11_HTML)
        fixture.write_form_governance(
            fields=["order-no", "amount", "currency", "owner", "status", "remark"]
        )
        fixture.write_data_model(grid_count=2)
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])
        self.assertTrue(report["ok"])

    def test_s11_deprecated_form_does_not_count(self) -> None:
        fixture = self.fixture(html=S11_HTML)
        fixture.write_form_governance(
            fields=["order-no", "amount", "currency", "owner", "status", "remark"],
            status="DEPRECATED",
        )
        report = self.reconcile(fixture)
        field_blockers = [b for b in report["blockers"] if b["feature_type"] == "form_field"]
        self.assertEqual(6, len(field_blockers))
        self.assertEqual(0, field_blockers[0]["registered_count"])

    def test_s11_grid_model_of_another_page_does_not_count(self) -> None:
        """按页作用域裁剪：他页的 grid_row 模型不混入本页分母."""
        fixture = self.fixture(html=S11_HTML)
        fixture.write_form_governance(
            fields=["order-no", "amount", "currency", "owner", "status", "remark"]
        )
        fixture.write_data_model(grid_count=0)
        _write(fixture.planned / "data-model-registry.yaml", {
            "schema_version": 1,
            "document_type": "data-model-registry",
            "blueprint_sha256": BASELINE_SHA,
            "models": [
                {"id": "MODEL.OTHER.GRID.0", "layer": "grid_row", "page_id": "PAGE.OTHER"},
                {"id": "MODEL.ORDER_DETAIL.GRID.0", "layer": "grid_row", "page_id": "PAGE.ORDER_DETAIL"},
                {"id": "MODEL.ORDER_DETAIL.GRID.1", "layer": "grid_row", "page_id": "PAGE.ORDER_DETAIL"},
                {"id": "MODEL.ORDER_DETAIL.DTO", "layer": "api_dto", "page_id": "PAGE.ORDER_DETAIL"},
            ],
        })
        report = self.reconcile(fixture)
        table_blockers = [b for b in report["blockers"] if b["feature_type"] == "table"]
        self.assertEqual(0, len(table_blockers))

    # --- determinism + noise guards -----------------------------------------

    def test_same_html_yields_identical_counts_on_every_run(self) -> None:
        fixture = self.fixture(html=S11_HTML)
        first = self.reconcile(fixture)
        second = self.reconcile(fixture)
        self.assertEqual(first, second)
        self.assertEqual({"surface": 0, "form_field": 6, "table": 2},
                         first["pages"]["PAGE.ORDER_DETAIL"]["dom"])

    def test_commented_out_tags_never_count(self) -> None:
        """S10/S11 fixtures embed commented <dialog>/<input>/<table> - the
        expected counts above already prove they are ignored; this pins it."""
        fixture = self.fixture(html=S10_HTML)
        report = self.reconcile(fixture)
        self.assertEqual({"surface": 4, "form_field": 0, "table": 0},
                         report["pages"]["PAGE.ORDER_DETAIL"]["dom"])

    def test_class_word_matching_uses_word_boundaries(self) -> None:
        html = (
            '<div class="modality-chart">x</div>'       # no match (no boundary)
            '<div class="primary-drawer-handle">y</div>'  # drawer matches (boundary at -)
            '<div class="swiper-container">z</div>'       # swiper matches
        )
        fixture = self.fixture(html=html)
        report = self.reconcile(fixture)
        self.assertEqual(2, report["pages"]["PAGE.ORDER_DETAIL"]["dom"]["surface"])

    # --- denominator_exceptions (explicit, fail-closed) ----------------------

    def test_legitimate_exception_closes_the_gap(self) -> None:
        fixture = self.fixture(html=EXCEPTIONS_HTML)
        fixture.write_form_governance(fields=["a", "b", "c", "d"])
        document = fixture.write_ux_content()
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "form_field", "count": 1, "reason": "全局搜索框，非本页表单字段"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])
        page = report["pages"]["PAGE.ORDER_DETAIL"]
        self.assertEqual(5, page["dom"]["form_field"])
        self.assertEqual(1, page["exempted"]["form_field"])
        self.assertEqual(4, page["registered"]["form_field"])

    def test_over_exemption_is_a_blocker(self) -> None:
        fixture = self.fixture(html=EXCEPTIONS_HTML)
        fixture.write_form_governance(fields=["a", "b", "c", "d"])
        document = fixture.write_ux_content()
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "form_field", "count": 6, "reason": "全部豁免"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        exception_blockers = [b for b in report["blockers"] if b["feature_type"] == "exception"]
        self.assertEqual(1, len(exception_blockers))
        self.assertIn("超过", exception_blockers[0]["detail"])

    def test_malformed_exception_is_a_blocker(self) -> None:
        fixture = self.fixture(html=EXCEPTIONS_HTML)
        fixture.write_form_governance(fields=["a", "b", "c", "d"])
        document = fixture.write_ux_content()
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "form_field", "count": 1},  # no reason
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        exception_blockers = [b for b in report["blockers"] if b["feature_type"] == "exception"]
        self.assertEqual(1, len(exception_blockers))
        self.assertIn("reason", exception_blockers[0]["detail"])

    def test_wildcard_feature_type_is_rejected(self) -> None:
        """整类豁免不存在：feature_type 只能逐类声明，无通配."""
        fixture = self.fixture(html=EXCEPTIONS_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["denominator_exceptions"] = [
            {"feature_type": "*", "count": 1, "reason": "全部豁免"},
        ]
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        exception_blockers = [b for b in report["blockers"] if b["feature_type"] == "exception"]
        self.assertEqual(1, len(exception_blockers))

    # --- page scoping --------------------------------------------------------

    def test_frame_ref_scopes_a_page_inside_a_directory_prototype(self) -> None:
        root = Path(self.tmp.name)
        prototype_dir = root / "doc/prototype"
        prototype_dir.mkdir(parents=True, exist_ok=True)
        (prototype_dir / "order-detail.html").write_text(S11_HTML, encoding="utf-8")
        (prototype_dir / "order-list.html").write_text(
            "<table></table><input name='x'>", encoding="utf-8"
        )
        fixture = _ReconcileFixture(root, html=None, prototype_ref="doc/prototype")
        document = fixture.write_ux_content()
        document["prototype_ref"] = "doc/prototype"
        document["pages"][0]["prototype_frame_ref"] = "doc/prototype/order-detail.html"
        document["pages"][0]["surfaces"] = []
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        fixture.write_visual()
        fixture.write_form_governance(
            fields=["order-no", "amount", "currency", "owner", "status", "remark"]
        )
        fixture.write_data_model(grid_count=2)
        report = self.module.reconcile_prototype_denominators(root)
        # Only order-detail.html's features count (order-list.html not mixed in).
        page = report["pages"]["PAGE.ORDER_DETAIL"]
        self.assertEqual("doc/prototype/order-detail.html", page["html"])
        self.assertEqual({"surface": 0, "form_field": 6, "table": 2}, page["dom"])
        self.assertEqual(0, report["blocker_count"])

    def test_spec_page_without_html_is_skipped(self) -> None:
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["html_present"] = False
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.reconcile(fixture)
        self.assertEqual(0, report["blocker_count"])
        self.assertIn("跳过对账", report["pages"]["PAGE.ORDER_DETAIL"]["note"])

    # --- backward compatibility (PRD 12.3) ------------------------------------

    def test_missing_ux_spec_is_not_applicable(self) -> None:
        fixture = self.fixture()
        (fixture.planned / "prototype-ux-content-spec.yaml").unlink()
        report = self.reconcile(fixture)
        self.assertFalse(report["applicable"])
        self.assertTrue(report["ok"])
        self.assertEqual(0, report["blocker_count"])

    def test_url_prototype_ref_is_not_applicable(self) -> None:
        root = Path(self.tmp.name)
        fixture = _ReconcileFixture(root, html=None, prototype_ref="https://figma.com/file/x")
        document = fixture.write_ux_content()
        document["prototype_ref"] = "https://figma.com/file/x"
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        report = self.module.reconcile_prototype_denominators(root)
        self.assertFalse(report["applicable"])
        self.assertEqual(0, report["blocker_count"])

    # --- CLI -------------------------------------------------------------------

    def test_cli_exit_codes_and_output_contract(self) -> None:
        fixture = self.fixture(html=S10_HTML)
        document = fixture.write_ux_content()
        document["pages"][0]["surfaces"] = S10_SURFACES
        _write(fixture.planned / "prototype-ux-content-spec.yaml", document)
        passing = subprocess.run(
            [sys.executable, str(RECONCILE_SCRIPT), "--project-root", str(fixture.root), "--check"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(0, passing.returncode, passing.stderr)
        report = json.loads(passing.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(0, report["blocker_count"])

        fixture.write_ux_content()  # zero surfaces again
        failing = subprocess.run(
            [sys.executable, str(RECONCILE_SCRIPT), "--project-root", str(fixture.root), "--check"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(1, failing.returncode)
        report = json.loads(failing.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(4, report["blocker_count"])
        for blocker in report["blockers"]:
            self.assertEqual(
                {"feature_type", "dom_count", "registered_count", "page", "detail"},
                set(blocker),
            )


class CompilerLinkageTests(unittest.TestCase):
    """compile_frontend_prototype_extraction --check runs the reconciliation
    whenever the cited prototype resolves to local HTML (one entry point)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_check_report_carries_reconciliation_blockers(self) -> None:
        module = _load_module("compile_frontend_prototype_extraction", PROTOTYPE_SCRIPT)
        fixture = _ReconcileFixture(Path(self.tmp.name), html=S10_HTML)
        report = module.check_prototype_extraction(fixture.root)
        self.assertTrue(report["denominator_reconciliation"]["applicable"])
        joined = " ".join(report["errors"])
        self.assertIn("分母对账", joined)
        self.assertIn("surface", joined)

    def test_validator_cross_check_exposes_blockers(self) -> None:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator

        fixture = _ReconcileFixture(Path(self.tmp.name), html=S10_HTML)
        errors = validator._cross_check_prototype_extraction(fixture.root)
        self.assertTrue(errors)
        self.assertTrue(any("分母对账" in e for e in errors))
        self.assertTrue(all(e.startswith("prototype-extraction: ") for e in errors))

    def test_check_without_local_html_keeps_pre_8a_silence(self) -> None:
        module = _load_module("compile_frontend_prototype_extraction", PROTOTYPE_SCRIPT)
        fixture = _ReconcileFixture(Path(self.tmp.name), html=S10_HTML)
        prototype_html = fixture.root / PROTOTYPE_REF
        prototype_html.unlink()
        report = module.check_prototype_extraction(fixture.root)
        # OBS-2: the reconciliation sub-report key is omitted entirely, so the
        # key set (and hence stdout) matches the pre-8a gate byte for byte.
        self.assertNotIn("denominator_reconciliation", report)
        self.assertEqual([], report["errors"])
        self.assertEqual([], report["warnings"])


if __name__ == "__main__":
    unittest.main()
