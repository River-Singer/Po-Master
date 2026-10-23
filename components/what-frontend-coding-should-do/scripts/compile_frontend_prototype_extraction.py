#!/usr/bin/env python3
"""Compile / check the two prototype extraction outputs.

A prototype (原型图) is design evidence, not a production page spec. Per
outputs/archive/discussions/log-20260731.md section 4, it MUST be compiled into a
Screen Blueprint before any code is written, and the aspects a prototype fails to
express (permission / error / loading / empty data / concurrency / keyboard /
API / audit) MUST be closed explicitly rather than inherited as silence.

PoMaster splits that compilation into TWO artifacts, matching the UX layer model
(Jesse James Garrett, Elements of User Experience):

  outputs/frontend/10_planned/prototype-ux-content-spec.yaml
      scope (范围层) + structure (结构层) + skeleton (框架层)
  outputs/frontend/10_planned/prototype-visual-spec.yaml
      surface (表现层)

The split is the point: ``style_adoption`` in the visual spec lets a project
reject the prototype's look entirely (``reference-only``) while still being held
to every UX element the prototype expressed. Adopting the styling and adopting
the content become two independent, explicit decisions instead of one implicit
habit. The strategy layer (战略层) is deliberately absent - it is BP product
truth and lives under outputs/bp/**.

This compiler is CONDITIONAL. Both artifacts are required only when the project
declares its design baseline as prototype-derived, i.e.
``style-ownership-registry.yaml`` has
``design_baseline.baseline_source == "prototype-derived"``. For every other
baseline source (skill-derived / framework-default / copied-css / design-system /
manual) the gate stays silent, because there is no prototype to extract from.

Two modes, mirroring compile_frontend_style_entry.py:
- ``--scaffold`` derives skeletons for both artifacts from the existing Screen
  Blueprints (one ``pages[]`` entry per blueprint, each pre-seeded with the full
  missed-aspects checklist set to ``addressed: false``), then writes them with
  ``--confirm``.
- default / ``--check`` validates both artifacts against document-contracts.json
  and runs the cross-checks below, writing nothing.

Cross-checks (fail-closed):
- Both artifacts exist when the baseline is prototype-derived.
- Every ``pages[].page_id`` resolves to a Screen Blueprint, and every Screen
  Blueprint is covered by a page extraction (no silently skipped page).
- Every page is ``status: READY`` with all three layers extracted.
- Every ``missed_aspects_checklist`` item is ``addressed: true`` with a
  substantive ``resolution`` - the no-lost-UX-content guarantee. PR-8a grows
  the checklist to FOURTEEN aspects (hidden_surfaces / in_page_forms /
  in_page_tables added): dialogs, drawers, swipe panels and in-page views must
  all be registered as surfaces, in-page form fields must all reach
  form-governance, in-page table columns must all reach the data-model grid
  layer (scenarios S10/S11).
- Every ``pages[].surfaces[]`` entry declares a valid surface_type; a non-page
  surface_type without a non-TODO ``entry_trigger`` is a DANGLING surface and
  blocks (there is no denominator entry to reconcile against).
- ``style_adoption`` is declared; when it is ``copy`` or ``adapt`` the
  ``token_chain_ref`` MUST match the project's declared token chain, so extracted
  visuals land in the token source of truth instead of page-local CSS.
- Both artifacts cite the same ``prototype_ref``, and it matches the confirmed
  ``design_baseline.source_ref``.
- PR-8a denominator reconciliation: when ``prototype_ref`` resolves to local
  HTML, ``reconcile_prototype_denominators.py`` counts the DOM features
  (surfaces / form fields / tables) per page-scoped file and fails closed when
  the counts diverge from the registrations (S10/S11). Without local HTML the
  behaviour is byte-identical to the pre-8a gate (PRD 12.3).

``--scaffold --confirm`` is merge-preserving on re-run: an existing ux-content
file keeps every human-filled field and only gains checklist aspects that the
current gate requires but the file lacks (a legacy 11-aspect file gains exactly
the three PR-8a aspects, unaddressed). It never rewrites a file that needs
nothing, so a completed extraction stays byte-identical.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compile_frontend_style_entry import _load_style_ownership  # noqa: E402
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
STYLE_OWNERSHIP_PATH = "outputs/frontend/10_planned/style-ownership-registry.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
UX_CONTENT_PATH = "outputs/frontend/10_planned/prototype-ux-content-spec.yaml"
VISUAL_PATH = "outputs/frontend/10_planned/prototype-visual-spec.yaml"

PROTOTYPE_DERIVED = "prototype-derived"
SPEC_DERIVED = "spec-derived"
DESIGN_EVIDENCE_SOURCES = {PROTOTYPE_DERIVED, SPEC_DERIVED}
EXTRACTION_SOURCES = {"prototype", "spec"}

# The aspects a prototype typically fails to express (log-20260731.md section 4,
# plus the PR-8a extraction-completeness aspects for scenarios S10/S11). Every
# one MUST be explicitly closed before a page is READY.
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
    # PR-8a (08-23 PRD chapter 4): 弹窗/抽屉/侧滑/页内视图全部登记为 surfaces；
    # 页内表单字段全进 form-governance；页内表格列全进 data-model grid 层。
    "hidden_surfaces",
    "in_page_forms",
    "in_page_tables",
)

# PR-8a Surface 一等化 vocabulary (shared with application-surface-registry).
SURFACE_TYPES = ("modal", "drawer", "in-page-view", "swipe-panel", "page")
INTERACTIVE_SURFACE_TYPES = frozenset({"modal", "drawer", "in-page-view", "swipe-panel"})

# Token categories of universal:design-system (21-design-system-protocol).
TOKEN_CATEGORIES = (
    "color",
    "typography",
    "spacing",
    "radius",
    "shadow",
    "elevation",
    "motion",
    "breakpoint",
)

STYLE_ADOPTION_VALUES = ("copy", "adapt", "reference-only")
# copy/adapt land prototype values in the project's tokens, so the derivation
# chain must be bound; reference-only adopts nothing and needs no chain.
ADOPTION_REQUIRING_TOKEN_CHAIN = ("copy", "adapt")

_TODO_PREFIX = "TODO"


class PrototypeExtractionError(ValueError):
    """Raised when prototype extraction derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PrototypeExtractionError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PrototypeExtractionError(f"{path} 根节点必须是对象")
    return value


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise PrototypeExtractionError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 原型提取产出物绑定蓝图"
    )


def _is_todo(value: Any) -> bool:
    """True when a string is absent, blank, or still a TODO placeholder."""
    if not isinstance(value, str):
        return True
    stripped = value.strip()
    return not stripped or stripped.upper().startswith(_TODO_PREFIX)


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrototypeExtractionError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise PrototypeExtractionError("document-contracts.json 根节点必须是对象")
    return contracts


def _design_baseline(root: Path) -> dict[str, Any]:
    """Return the style-ownership design_baseline block (empty dict when absent)."""
    try:
        registry = _load_style_ownership(root)
    except ValueError:
        return {}
    baseline = registry.get("design_baseline")
    return baseline if isinstance(baseline, dict) else {}


def is_prototype_derived(root: Path) -> bool:
    """True when the project's confirmed design baseline came from a prototype.

    This is the single trigger for the whole prototype-extraction gate. A project
    whose baseline is skill-derived / framework-default / copied-css /
    design-system / manual has no prototype to extract, so the gate stays silent
    rather than demanding artifacts that cannot exist.
    """
    return _design_baseline(root).get("baseline_source") == PROTOTYPE_DERIVED


def is_spec_derived(root: Path) -> bool:
    """True when the project's confirmed design baseline came from a written SPEC."""
    return _design_baseline(root).get("baseline_source") == SPEC_DERIVED


def _requires_extraction(root: Path) -> bool:
    """True when the design baseline demands UX-content extraction (prototype or spec)."""
    return _design_baseline(root).get("baseline_source") in DESIGN_EVIDENCE_SOURCES


def _screen_blueprint_pages(root: Path) -> dict[str, str]:
    """Return {page_id: repo-relative blueprint path} for every Screen Blueprint."""
    directory = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not directory.is_dir():
        return {}
    pages: dict[str, str] = {}
    for path in sorted(directory.glob("*.yaml")):
        document = _load_json(path)
        if not isinstance(document, dict):
            continue
        page = document.get("page")
        if not isinstance(page, dict):
            continue
        page_id = page.get("id")
        if isinstance(page_id, str) and page_id:
            pages[page_id] = f"{SCREEN_BLUEPRINTS_DIR}/{path.name}"
    return pages


def _scaffold_ux_content(
    baseline_sha: str,
    prototype_ref: str,
    pages: dict[str, str],
    *,
    default_source: str = "prototype",
) -> dict[str, Any]:
    """Scaffold the scope+structure+skeleton extraction, one entry per page.

    Every page starts at DRAFT with the full missed-aspects checklist unaddressed:
    the scaffold deliberately fails the gate until a human actually reads the
    prototype and closes each aspect.

    PR-08: a page may be extracted from a written SPEC instead of a visual
    prototype. Each entry carries ``source`` (prototype/spec), ``html_present``,
    and ``spec_ref`` so reviewers know which evidence layer the extraction came
    from.
    """
    page_entries: list[dict[str, Any]] = []
    for page_id, blueprint_path in sorted(pages.items()):
        page_entries.append({
            "page_id": page_id,
            "status": "DRAFT",
            "source": default_source,
            "html_present": False,
            "spec_ref": "TODO: 指向 SPEC 文档路径/URL" if default_source == "spec" else "",
            "prototype_frame_ref": "TODO: 指向该页面对应的原型帧/画板",
            "screen_blueprint_ref": blueprint_path,
            "scope_extraction": {
                "content_elements": ["TODO: 从原型/SPEC 识别内容与功能元素（标题/按钮/输入框/表格/Tabs/卡片/弹窗）"],
                "functional_requirements": [],
                "out_of_scope": [],
                "business_document_crosscheck": "TODO: 说明如何对照业务/BP 文档核对范围（冲突以 BP 为准）",
            },
            "structure_extraction": {
                "information_architecture": ["TODO: 描述信息分组与层级"],
                "interaction_flows": [],
                "navigation_relations": [],
                "state_transitions": [],
            },
            "skeleton_extraction": {
                "layout_regions": [
                    {
                        "id": "REGION.PAGE_HEADER",
                        "slot": "TODO: 对齐 page-anatomy-registry 的 PAGE_SLOT.*",
                        "contains": [],
                        "position_notes": "TODO: 线框级位置说明（不含样式）",
                    }
                ],
                "action_placements": [],
                "matched_page_template": "TODO: 匹配 page-template-registry 的 PAGE.* 模板 id",
                "matched_components": [],
                "responsive_notes": [],
            },
            "missed_aspects_checklist": [
                {"aspect": aspect, "addressed": False, "resolution": "", "resolved_in": ""}
                for aspect in MISSED_ASPECTS
            ],
            # PR-8a: in-page interactive surfaces (modal/drawer/in-page-view/
            # swipe-panel) register here so the denominator reconciliation has
            # a per-page numerator. Empty skeleton = no surface claimed yet.
            "surfaces": [],
        })
    return {
        "schema_version": 1,
        "document_type": "prototype-ux-content-spec",
        "blueprint_sha256": baseline_sha,
        "prototype_ref": prototype_ref,
        "extracted_layers": ["scope", "structure", "skeleton"],
        "pages": page_entries,
        "completeness_attestation": {"confirmed": False, "confirmed_by": "", "confirmed_at": "", "notes": ""},
        "unresolved": ["prototype-ux-extraction-not-completed"],
    }


def _scaffold_visual(root: Path, baseline_sha: str, prototype_ref: str) -> dict[str, Any]:
    """Scaffold the surface-layer extraction.

    ``style_adoption`` is left as a TODO placeholder on purpose: whether to adopt
    the prototype's look is a decision a human MUST make, not a default the
    compiler picks. The token chain is pre-filled from the project's declared
    chain so a ``copy``/``adapt`` choice lands in the token source of truth.
    """
    try:
        registry = _load_style_ownership(root)
    except ValueError:
        registry = {}
    baseline = _design_baseline(root)
    return {
        "schema_version": 1,
        "document_type": "prototype-visual-spec",
        "blueprint_sha256": baseline_sha,
        "prototype_ref": prototype_ref,
        "extracted_layers": ["surface"],
        "style_adoption": "TODO: 选择 copy / adapt / reference-only（是否照搬原型样式）",
        "adoption_rationale": "TODO: 说明为何这样取舍（adapt / reference-only 必填）",
        "token_chain_ref": {
            "token_source": registry.get("token_source", ""),
            "token_entry": registry.get("token_entry", ""),
            "token_generation_command": registry.get("token_generation_command", ""),
            "written_to_source": False,
        },
        "visual_tokens": {category: [] for category in TOKEN_CATEGORIES},
        "component_visual_treatment": [],
        "design_baseline_ref": {
            "baseline_source": PROTOTYPE_DERIVED,
            "source_ref": baseline.get("source_ref", ""),
            "confirmed_by": baseline.get("confirmed_by", ""),
            "confirmed_at": baseline.get("confirmed_at", ""),
        },
        "rejected_visuals": [],
        "extraction_notes": [],
        "unresolved": ["style-adoption-not-decided"],
    }


def scaffold_prototype_extraction(root: Path) -> dict[str, dict[str, Any]]:
    """Derive scaffolds for both prototype extraction artifacts.

    Returns {repo-relative path -> document}. Returns ``{}`` when the project has
    no blueprint baseline (the artifacts are blueprint-bound) or when the design
    baseline is not prototype-derived/spec-derived (nothing to extract).
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    if not _requires_extraction(root):
        return {}
    baseline_sha = _baseline_sha(baseline)
    baseline_source = _design_baseline(root).get("baseline_source", PROTOTYPE_DERIVED)
    prototype_ref = _design_baseline(root).get("source_ref") or "TODO: 指向原型/SPEC 来源（路径/URL/导出目录）"
    default_source = "spec" if baseline_source == SPEC_DERIVED else "prototype"
    documents = {
        UX_CONTENT_PATH: _scaffold_ux_content(
            baseline_sha, prototype_ref, _screen_blueprint_pages(root), default_source=default_source
        ),
        VISUAL_PATH: _scaffold_visual(root, baseline_sha, prototype_ref),
    }
    contracts = _load_contracts()
    errors: list[str] = []
    for relative, document in documents.items():
        for error in validate_document(document["document_type"], document, contracts):
            errors.append(f"{relative}: {error}")
    if errors:
        raise PrototypeExtractionError("原型提取 factsource 校验失败: " + "; ".join(errors))
    return documents


def _check_ux_content(
    document: dict[str, Any], blueprint_pages: dict[str, str], errors: list[str]
) -> None:
    """Cross-check the scope+structure+skeleton extraction."""
    pages = document.get("pages")
    if not isinstance(pages, list) or not pages:
        errors.append("prototype-ux-content-spec 缺少 pages（至少一页提取记录）")
        return

    covered: set[str] = set()
    for index, page in enumerate(pages):
        if not isinstance(page, dict):
            errors.append(f"prototype-ux-content-spec pages[{index}] 必须是对象")
            continue
        page_id = page.get("page_id")
        label = page_id if isinstance(page_id, str) and page_id else f"pages[{index}]"
        if not isinstance(page_id, str) or not page_id:
            errors.append(f"prototype-ux-content-spec {label} 缺少 page_id")
            continue
        covered.add(page_id)

        # PR-08: extraction evidence source must be declared and consistent.
        source = page.get("source", "prototype")
        if source not in EXTRACTION_SOURCES:
            errors.append(
                f"原型提取页面 {page_id} source={source!r} 非法（仅允许 {', '.join(sorted(EXTRACTION_SOURCES))}）"
            )
        if source == "spec" and _is_todo(page.get("spec_ref")):
            errors.append(f"原型提取页面 {page_id} source=spec 但缺少 spec_ref（必须指向 SPEC 来源）")

        if blueprint_pages and page_id not in blueprint_pages:
            errors.append(
                f"原型提取页面 {page_id} 没有对应的 Screen Blueprint - 原型/SPEC 必须编译为页面蓝图后才能开发"
            )

        if page.get("status") != "READY":
            errors.append(f"原型提取页面 {page_id} 未 READY（三层提取与缺失项闭环未完成）")

        # All three layers must carry substance, not placeholders.
        scope = page.get("scope_extraction")
        if not isinstance(scope, dict) or not _has_substance(scope.get("content_elements")):
            errors.append(f"原型提取页面 {page_id} 范围层缺少 content_elements（未提取内容/功能元素）")
        structure = page.get("structure_extraction")
        if not isinstance(structure, dict) or not _has_substance(structure.get("information_architecture")):
            errors.append(f"原型提取页面 {page_id} 结构层缺少 information_architecture（未提取信息架构）")
        skeleton = page.get("skeleton_extraction")
        if not isinstance(skeleton, dict) or not isinstance(skeleton.get("layout_regions"), list) or not skeleton.get("layout_regions"):
            errors.append(f"原型提取页面 {page_id} 框架层缺少 layout_regions（未提取布局区域）")
        elif _is_todo(skeleton.get("matched_page_template")):
            errors.append(
                f"原型提取页面 {page_id} 框架层未匹配 page-template-registry 模板 - "
                "原型布局必须落到已注册模板，不得自由布局"
            )

        # A gap-status element must become a COMPONENT-GAP, not a bespoke build.
        if isinstance(skeleton, dict):
            for matched in skeleton.get("matched_components", []) or []:
                if not isinstance(matched, dict):
                    continue
                if matched.get("match_status") == "gap" and _is_todo(matched.get("gap_ref")):
                    element = matched.get("prototype_element", "<未命名元素>")
                    errors.append(
                        f"原型提取页面 {page_id} 元素 {element} 无匹配组件但未登记 COMPONENT-GAP - 禁止自造组件"
                    )

        _check_missed_aspects(page_id, page.get("missed_aspects_checklist"), errors)
        _check_surfaces(page_id, page.get("surfaces"), errors)

        unresolved = page.get("unresolved")
        if isinstance(unresolved, list) and unresolved and page.get("status") == "READY":
            errors.append(f"原型提取页面 {page_id} 已标记 READY 但仍有 unresolved: {', '.join(str(u) for u in unresolved)}")

    # Every Screen Blueprint must be covered: a prototype-derived project cannot
    # silently skip a page.
    for page_id in sorted(set(blueprint_pages) - covered):
        errors.append(f"Screen Blueprint 页面 {page_id} 缺少原型提取记录（不得遗漏页面的 UX 内容）")

    attestation = document.get("completeness_attestation")
    if not isinstance(attestation, dict) or attestation.get("confirmed") is not True:
        errors.append(
            "prototype-ux-content-spec 缺少 completeness_attestation.confirmed=true（提取者未确认三层提取与缺失项闭环）"
        )

    unresolved = document.get("unresolved")
    if isinstance(unresolved, list) and unresolved:
        errors.append("prototype-ux-content-spec 仍有 unresolved: " + ", ".join(str(u) for u in unresolved))


def _has_substance(value: Any) -> bool:
    """True when a list holds at least one non-TODO string."""
    if not isinstance(value, list) or not value:
        return False
    return any(not _is_todo(item) for item in value)


def _check_missed_aspects(page_id: str, checklist: Any, errors: list[str]) -> None:
    """Every aspect a prototype omits must be explicitly closed.

    This is the mechanism that makes "不会遗漏原型的 ux 内容" enforceable rather
    than aspirational: a prototype's silence on permissions or error states does
    not become the implementation's silence.
    """
    if not isinstance(checklist, list) or not checklist:
        errors.append(f"原型提取页面 {page_id} 缺少 missed_aspects_checklist（原型未表达项清单）")
        return
    seen: set[str] = set()
    for item in checklist:
        if not isinstance(item, dict):
            continue
        aspect = item.get("aspect")
        if not isinstance(aspect, str) or not aspect:
            continue
        seen.add(aspect)
        if item.get("addressed") is not True:
            errors.append(f"原型提取页面 {page_id} 未闭环原型缺失项: {aspect}")
        elif _is_todo(item.get("resolution")):
            # addressed=true with an empty resolution is treated as unaddressed.
            errors.append(f"原型提取页面 {page_id} 缺失项 {aspect} 标记已处理但没有 resolution 说明")
    for aspect in MISSED_ASPECTS:
        if aspect not in seen:
            errors.append(f"原型提取页面 {page_id} 的 missed_aspects_checklist 缺少必查项: {aspect}")


def _check_surfaces(page_id: str, surfaces: Any, errors: list[str]) -> None:
    """PR-8a Surface 一等化: in-page interactive surfaces must not dangle.

    Absent/empty ``surfaces`` is legal (a page with no dialog/drawer simply has
    none - the denominator reconciliation, not this check, catches a prototype
    whose DOM features outnumber the registrations). When surfaces ARE declared,
    each must be a well-formed entry with a unique id and a valid surface_type,
    and every non-page surface_type must carry a substantive ``entry_trigger``:
    a modal nobody opens is a dangling surface, the machine input for the
    Conflict Gate (PRD chapter 4), and it fails closed here.
    """
    if surfaces is None:
        return
    if not isinstance(surfaces, list):
        errors.append(f"原型提取页面 {page_id} 的 surfaces 必须是数组")
        return
    seen: set[str] = set()
    for index, surface in enumerate(surfaces):
        if not isinstance(surface, dict):
            errors.append(f"原型提取页面 {page_id} surfaces[{index}] 必须是对象")
            continue
        surface_id = surface.get("id")
        if not isinstance(surface_id, str) or not surface_id:
            errors.append(f"原型提取页面 {page_id} surfaces[{index}] 缺少非空 id")
        elif surface_id in seen:
            errors.append(f"原型提取页面 {page_id} surfaces id 重复: {surface_id}（重复登记会虚增分母分子）")
        else:
            seen.add(surface_id)
        surface_type = surface.get("surface_type")
        if surface_type not in SURFACE_TYPES:
            errors.append(
                f"原型提取页面 {page_id} surface {surface_id or '?'} surface_type={surface_type!r} 非法"
                f"（仅允许 {', '.join(SURFACE_TYPES)}）"
            )
            continue
        if surface_type in INTERACTIVE_SURFACE_TYPES and _is_todo(surface.get("entry_trigger")):
            errors.append(
                f"原型提取页面 {page_id} surface {surface_id or '?'} "
                f"surface_type={surface_type} 缺少 entry_trigger - 悬空交互面（无入口即无对账分母）"
            )


def _check_visual(
    document: dict[str, Any], root: Path, errors: list[str]
) -> None:
    """Cross-check the surface-layer extraction and the style_adoption decision."""
    adoption = document.get("style_adoption")
    if adoption not in STYLE_ADOPTION_VALUES:
        errors.append(
            "prototype-visual-spec 未声明 style_adoption（copy / adapt / reference-only）- "
            "是否照搬原型样式必须显式取舍"
        )
        return

    if adoption in ADOPTION_REQUIRING_TOKEN_CHAIN:
        try:
            registry = _load_style_ownership(root)
        except ValueError as exc:
            errors.append(f"无法加载 style-ownership-registry 以校验 token 链: {exc}")
            registry = {}
        chain = document.get("token_chain_ref")
        if not isinstance(chain, dict):
            errors.append(
                f"prototype-visual-spec style_adoption={adoption} 但缺少 token_chain_ref - "
                "提取的视觉值必须进入 token 事实源，不得写进页面级 CSS"
            )
        else:
            for field in ("token_source", "token_entry", "token_generation_command"):
                declared = registry.get(field, "")
                actual = chain.get(field, "")
                if _is_todo(actual):
                    errors.append(f"prototype-visual-spec token_chain_ref.{field} 未声明")
                elif declared and actual != declared:
                    errors.append(
                        f"prototype-visual-spec token_chain_ref.{field}={actual} "
                        f"与 style-ownership-registry 的 {declared} 不一致"
                    )
            if chain.get("written_to_source") is not True:
                errors.append(
                    f"prototype-visual-spec style_adoption={adoption} 但 token_chain_ref.written_to_source 非 true - "
                    "提取的 token 值尚未落入事实源"
                )
        if not _has_any_token(document.get("visual_tokens")):
            errors.append(
                f"prototype-visual-spec style_adoption={adoption} 但 visual_tokens 全为空 - 未提取任何表现层 token"
            )
    else:
        # reference-only: adopting nothing is legitimate, but it MUST be reasoned,
        # otherwise "we ignored the prototype" and "we chose our own look" are
        # indistinguishable in review.
        if _is_todo(document.get("adoption_rationale")):
            errors.append(
                "prototype-visual-spec style_adoption=reference-only 但缺少 adoption_rationale - "
                "不照搬原型样式必须说明理由"
            )

    if adoption == "adapt" and _is_todo(document.get("adoption_rationale")):
        errors.append("prototype-visual-spec style_adoption=adapt 但缺少 adoption_rationale")

    baseline = _design_baseline(root)
    reference = document.get("design_baseline_ref")
    if isinstance(reference, dict):
        declared_ref = baseline.get("source_ref", "")
        actual_ref = reference.get("source_ref", "")
        if declared_ref and actual_ref and actual_ref != declared_ref:
            errors.append(
                f"prototype-visual-spec design_baseline_ref.source_ref={actual_ref} "
                f"与 style-ownership-registry design_baseline.source_ref={declared_ref} 不一致"
            )

    unresolved = document.get("unresolved")
    if isinstance(unresolved, list) and unresolved:
        errors.append("prototype-visual-spec 仍有 unresolved: " + ", ".join(str(u) for u in unresolved))


def _has_any_token(tokens: Any) -> bool:
    if not isinstance(tokens, dict):
        return False
    return any(isinstance(values, list) and values for values in tokens.values())


def check_prototype_extraction(root: Path) -> dict[str, Any]:
    """Return a prototype-extraction check report.

    Fail-closed when the design baseline is prototype-derived or spec-derived:
    both artifacts must exist, validate, and pass the cross-checks. Silent
    (``applicable: False``) otherwise, since a non-derived baseline has nothing
    to extract.
    """
    root = root.resolve()
    applicable = _requires_extraction(root)
    report: dict[str, Any] = {
        "applicable": applicable,
        "baseline_source": _design_baseline(root).get("baseline_source", ""),
        "ux_content_path": UX_CONTENT_PATH,
        "visual_path": VISUAL_PATH,
        "errors": [],
        "warnings": [],
    }
    if not applicable:
        report["note"] = (
            "design_baseline.baseline_source 非 prototype-derived - 无原型可提取，原型提取门禁不适用"
        )
        return report

    ux_document = _load_json(root.joinpath(*Path(UX_CONTENT_PATH).parts))
    visual_document = _load_json(root.joinpath(*Path(VISUAL_PATH).parts))
    report["ux_content_exists"] = ux_document is not None
    report["visual_exists"] = visual_document is not None

    errors: list[str] = report["errors"]
    if ux_document is None:
        errors.append(
            f"design_baseline 为 prototype-derived 但缺少 {UX_CONTENT_PATH}"
            "（范围层+结构层+框架层提取记录）"
        )
    if visual_document is None:
        errors.append(
            f"design_baseline 为 prototype-derived 但缺少 {VISUAL_PATH}（表现层提取记录）"
        )
    if ux_document is None or visual_document is None:
        return report

    contracts = _load_contracts()
    for relative, document, document_type in (
        (UX_CONTENT_PATH, ux_document, "prototype-ux-content-spec"),
        (VISUAL_PATH, visual_document, "prototype-visual-spec"),
    ):
        if document.get("document_type") != document_type:
            errors.append(f"{relative} 的 document_type 必须是 {document_type}")
            continue
        for error in validate_document(document_type, document, contracts):
            errors.append(f"{relative}: {error}")

    blueprint_pages = _screen_blueprint_pages(root)
    report["screen_blueprint_pages"] = sorted(blueprint_pages)
    _check_ux_content(ux_document, blueprint_pages, errors)
    _check_visual(visual_document, root, errors)

    # Both extraction outputs must cite the same prototype, and that prototype
    # must be the one the design baseline was confirmed against.
    ux_ref = ux_document.get("prototype_ref", "")
    visual_ref = visual_document.get("prototype_ref", "")
    report["prototype_ref"] = ux_ref
    if _is_todo(ux_ref):
        errors.append("prototype-ux-content-spec 缺少 prototype_ref")
    if _is_todo(visual_ref):
        errors.append("prototype-visual-spec 缺少 prototype_ref")
    if not _is_todo(ux_ref) and not _is_todo(visual_ref) and ux_ref != visual_ref:
        errors.append(
            f"两份原型提取产出物引用了不同原型: UX 内容={ux_ref} / 表现层={visual_ref}"
        )
    baseline_ref = _design_baseline(root).get("source_ref", "")
    if not _is_todo(baseline_ref) and not _is_todo(ux_ref) and ux_ref != baseline_ref:
        errors.append(
            f"原型提取 prototype_ref={ux_ref} 与 design_baseline.source_ref={baseline_ref} 不一致"
        )

    report["style_adoption"] = visual_document.get("style_adoption", "")

    # PR-8a denominator reconciliation (S10/S11): runs only when the cited
    # prototype resolves to local HTML. Without HTML the sub-report key is
    # OMITTED entirely (not ``applicable: False``) so the stdout of a project
    # without prototype HTML stays byte-identical to the pre-8a gate (PRD 12.3).
    try:
        import reconcile_prototype_denominators as reconcile_module  # noqa: E402
    except ImportError as exc:
        errors.append(f"分母对账脚本不可用，无法校验原型提取完整性: {exc}")
    else:
        try:
            reconciliation = reconcile_module.reconcile_prototype_denominators(root)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"分母对账失败: {exc}")
        else:
            if reconciliation.get("applicable"):
                report["denominator_reconciliation"] = reconciliation
                for blocker in reconciliation.get("blockers", []):
                    errors.append(
                        "分母对账: "
                        + str(blocker.get("detail") or blocker.get("feature_type") or "blocker")
                    )
                # Visibility for the one fail-open point: a page that could not
                # be scoped to a denominator HTML file did not participate in
                # the counting. Warning (not error) - PRD 12.3 keeps projects
                # without per-page frame refs unblocked.
                for unscoped_page in reconciliation.get("unscoped_pages") or []:
                    report["warnings"].append(
                        f"分母对账: 页面 {unscoped_page} 无法定位到 HTML 分母"
                        "（目录多文件且缺 prototype_frame_ref）- 该页未参与计数对账"
                    )

    # PR-8b Style-Blind leakage scan (theme A): scans the extraction artifact's
    # prose for leaked implementation noise (CSS declarations / class names /
    # Tailwind utilities / colour values / px sizes / style keys). Advisory by
    # default (findings -> warnings, gate stays green); the spec's
    # style_leakage_enforcement=fail_closed promotes findings to errors (PRD
    # 12.2 progressive discipline). The sub-report key is OMITTED whenever
    # there are no findings, so a clean (or absent) extraction artifact keeps
    # the report key-set byte-identical to the pre-8b gate (PRD 12.3) - only a
    # spec WITH leakage gains the new key + advisory warnings.
    try:
        import scan_prototype_style_leakage as style_leakage_module  # noqa: E402
    except ImportError as exc:
        errors.append(f"Style-Blind 泄漏扫描脚本不可用: {exc}")
    else:
        try:
            leakage = style_leakage_module.scan_prototype_style_leakage(root)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Style-Blind 泄漏扫描失败: {exc}")
        else:
            findings = leakage.get("findings", []) if leakage.get("applicable") else []
            if findings:
                report["style_leakage"] = leakage
                if leakage.get("enforcement") == "fail_closed":
                    for finding in findings:
                        errors.append(
                            "Style-Blind 泄漏: "
                            + f"{finding.get('page')}/{finding.get('field_path')} "
                            + f"命中 {finding.get('rule')}: {finding.get('sample')!r}"
                        )
                else:
                    for finding in findings:
                        report["warnings"].append(
                            "Style-Blind 泄漏(advisory): "
                            + f"{finding.get('page')}/{finding.get('field_path')} "
                            + f"命中 {finding.get('rule')}: {finding.get('sample')!r} "
                            + "——提取产物应语义化、剥离样式；确认误报请加入 style_leakage_whitelist，"
                            "整改完毕可置 style_leakage_enforcement=fail_closed"
                        )
    return report


def _atomic_write(target: Path, payload: bytes) -> bool:
    """Stage to a temp file in the same parent, fsync, then os.replace."""
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _try_load_json(path: Path) -> dict[str, Any] | None:
    """Tolerant load for merge-preserving backfill (None on any parse failure).

    A corrupt existing file is left byte-identical: the scaffold never destroys
    evidence, and the --check mode is the place that reports the parse failure.
    """
    try:
        return _load_json(path)
    except (PrototypeExtractionError, OSError, ValueError):
        return None


def _backfill_missed_aspects(existing: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Merge-preserving backfill of required checklist aspects (PR-8a).

    A legacy 11-aspect extraction gains exactly the aspects the current
    (14-aspect) gate requires, each unaddressed; every human-filled field,
    entry, and aspect keeps its value untouched. Returns the document and
    whether anything was added. When nothing is missing the caller must NOT
    rewrite the file, so a completed extraction stays byte-identical.
    """
    pages = existing.get("pages")
    if not isinstance(pages, list):
        return existing, False
    changed = False
    for page in pages:
        if not isinstance(page, dict):
            continue
        checklist = page.get("missed_aspects_checklist")
        if not isinstance(checklist, list):
            continue
        seen = {
            item.get("aspect")
            for item in checklist
            if isinstance(item, dict) and isinstance(item.get("aspect"), str)
        }
        for aspect in MISSED_ASPECTS:
            if aspect in seen:
                continue
            checklist.append(
                {"aspect": aspect, "addressed": False, "resolution": "", "resolved_in": ""}
            )
            changed = True
    return existing, changed


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise PrototypeExtractionError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--scaffold",
        action="store_true",
        help="Derive skeletons for both prototype extraction artifacts (dry-run unless --confirm).",
    )
    parser.add_argument("--check", action="store_true", help="Run the prototype-extraction cross-checks (default).")
    parser.add_argument("--confirm", action="store_true", help="Write the scaffolds (only with --scaffold).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.scaffold:
            documents = scaffold_prototype_extraction(root)
            if not documents:
                payload = {
                    "ok": True,
                    "dry_run": not args.confirm,
                    "changes": [],
                    "note": (
                        "no blueprint baseline, or design_baseline is not prototype-derived - "
                        "nothing to scaffold"
                    ),
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            changes: list[dict[str, Any]] = []
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                payload_bytes = _canonical(document)
                if not target.is_file():
                    status = "added"
                else:
                    if relative == UX_CONTENT_PATH:
                        # Preview the merge-preserving backfill: --confirm never
                        # clobbers human work, it only adds missing required
                        # checklist aspects (PR-8a).
                        existing = _try_load_json(target)
                        if isinstance(existing, dict):
                            backfilled, changed = _backfill_missed_aspects(existing)
                            if changed:
                                payload_bytes = _canonical(backfilled)
                    status = "unchanged" if target.read_bytes() == payload_bytes else "changed"
                changes.append({
                    "path": relative,
                    "status": status,
                    "sha256": hashlib.sha256(payload_bytes).hexdigest(),
                })
            if args.confirm:
                for relative, document in sorted(documents.items()):
                    target = _resolve_target(root, relative)
                    if not target.is_file():
                        _atomic_write(target, _canonical(document))
                        continue
                    if relative == UX_CONTENT_PATH:
                        # Merge-preserving re-run (PR-8a): backfill missing
                        # required aspects only; never rewrite an already
                        # complete extraction, never drop human content.
                        existing = _try_load_json(target)
                        if isinstance(existing, dict):
                            backfilled, changed = _backfill_missed_aspects(existing)
                            if changed:
                                _atomic_write(target, _canonical(backfilled))
            print(json.dumps(
                {"ok": True, "dry_run": not args.confirm, "changes": changes},
                ensure_ascii=False, indent=2, sort_keys=True,
            ))
            return 0

        report = check_prototype_extraction(root)
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (PrototypeExtractionError, OutputPathError, OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
