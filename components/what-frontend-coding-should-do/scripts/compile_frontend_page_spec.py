#!/usr/bin/env python3
"""Compile / check the per-page tech spec (page-readiness-registry + MD view).

This is the page-level aggregation layer between the macro governance (UX
five-layer, interaction contracts, component/style/state registries) and the
task-level FRONTEND-IMPLEMENTATION-BRIEF. It gives each page a single
"development-ready" gate (PAGE_SPEC_READY) and a human-readable spec MD view,
so a developer or coding agent can see - per page - what to build, which
components, which states, which APIs, before code.

Two artifacts (research 08-05-per-page-tech-spec-governance, Approach A v2):

  outputs/frontend/10_planned/page-readiness-registry.yaml
      machine-readable readiness (§18), gate-checkable, single file with one
      entry per page. Booleans + IDs only (no real repo paths -> respects the
      planned-only constraint).
  outputs/frontend/30_generated/page-specs/<page-id>.md
      compiled human-readable MD view that renders the FULL template skeleton
      (§0-§20 + 附录A/B/C) so a developer/AI never sees a section gap. Sections
      backed by an existing factsource render a reference pointer (§5 components,
      §6 data, §7 API, §8 state, ...) - they bind the stable ID, never rewrite
      the factsource body, per template 附录B. Sections with no derivable data
      render an explicit placeholder (TODO row / guidance note) instead of being
      omitted. MD is never a compiler input (output-path-policy); it carries the
      real repo paths that §14 needs (which 10_planned forbids).

Adoption is opt-in via file presence (same pattern as prototype-extraction and
interaction-contract-registry): the gate is silent when the registry is absent
(existing projects are not retroactively blocked), fail-closed once a project
creates it.

The readiness booleans are DERIVED from existing per-page factsources
(screen-blueprint, interaction-contract-registry, etc.) - NOT re-gated
per-concern. The gate checks COVERAGE (every Screen Blueprint page has an
entry) and final_status (READY/CONDITIONAL), never re-implementing the 11
existing P2 collectors. scene_denominator_complete is absent (§2 deferred).

§14 absorbs the orphan implementation-boundary-plan factsource (which had a
schema but no producer/consumer).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import blueprint_action_id, validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
INTERACTION_REGISTRY_PATH = "outputs/frontend/10_planned/interaction-contract-registry.yaml"
PAGE_READINESS_PATH = "outputs/frontend/10_planned/page-readiness-registry.yaml"
PAGE_SPECS_MD_DIR = "outputs/frontend/30_generated/page-specs"

# Readiness dimensions (template §18.1, minus scene_denominator_complete which
# is deferred with §2). Order matches the schema's required list.
READINESS_DIMENSIONS = (
    "business_complete",
    "composition_complete",
    "interaction_complete",
    "component_complete",
    "state_complete",
    "data_complete",
    "api_complete",
    "permission_complete",
    "nonfunctional_complete",
    "test_material_ready",
    "implementation_boundary_complete",
)

# Statuses that satisfy the P2 gate (page is development-ready).
_READY_STATUSES = {"READY", "CONDITIONAL"}


class PageSpecError(ValueError):
    """Raised when page-spec derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PageSpecError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PageSpecError(f"{path} 根节点必须是对象")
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
    raise PageSpecError("blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 页面 spec 绑定蓝图")


def _is_todo(value: Any) -> bool:
    if not isinstance(value, str):
        return True
    stripped = value.strip()
    return not stripped or stripped.upper().startswith("TODO")


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PageSpecError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise PageSpecError("document-contracts.json 根节点必须是对象")
    return contracts


def _screen_blueprint_pages(root: Path) -> dict[str, dict[str, Any]]:
    """Return {page_id: blueprint_document} for every Screen Blueprint."""
    directory = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not directory.is_dir():
        return {}
    pages: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.yaml")):
        document = _load_json(path)
        if not isinstance(document, dict):
            continue
        page = document.get("page")
        if not isinstance(page, dict):
            continue
        page_id = page.get("id")
        if isinstance(page_id, str) and page_id:
            pages[page_id] = document
    return pages


def _interaction_coverage(root: Path) -> dict[str, bool]:
    """Return {page_id: interaction_complete} from interaction-contract-registry.

    If the registry is absent (not adopted), every page is treated as complete
    (interaction governance is opt-in; its absence is not a page-spec blocker).
    If adopted, a page is complete only if the registry has at least one
    APPROVED interaction for it AND every action has a trigger - but the
    interaction-contract gate already enforces that, so here we only check the
    page has any APPROVED entry.
    """
    registry = _load_json(root.joinpath(*Path(INTERACTION_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return {}  # absent -> caller treats as True
    covered: set[str] = set()
    for interaction in registry.get("interactions", []) or []:
        if not isinstance(interaction, dict):
            continue
        if interaction.get("status") in _READY_STATUSES:
            scope = interaction.get("scope")
            if isinstance(scope, dict) and isinstance(scope.get("page_id"), str):
                covered.add(scope["page_id"])
    return {page_id: True for page_id in covered}


def _derive_composition_complete(blueprint_doc: dict[str, Any]) -> bool:
    """Derive composition_complete from a screen-blueprint (mirrors SCREEN_BLUEPRINT_NOT_READY)."""
    page = blueprint_doc.get("page")
    if not isinstance(page, dict):
        return False
    template = page.get("template")
    template_id = template.get("id") if isinstance(template, dict) else None
    if _is_todo(template_id):
        return False
    regions = page.get("regions")
    if not isinstance(regions, list) or not regions:
        return False
    return True


def _derive_readiness(page_id: str, blueprint_doc: dict[str, Any], interaction_cov: dict[str, bool]) -> dict[str, bool]:
    """Derive the 11 readiness booleans for a page.

    Only composition_complete and interaction_complete are machine-derivable
    per-page today; the rest default False (TODO) for the human to fill. This
    is intentional: the gate checks coverage + final_status, not individual
    booleans, so a page with False booleans is DRAFT (not READY) until the
    human confirms and sets status.
    """
    values = {dim: False for dim in READINESS_DIMENSIONS}
    values["composition_complete"] = _derive_composition_complete(blueprint_doc)
    # interaction_complete: True if interaction-registry absent (opt-in not
    # adopted) OR the page has APPROVED coverage. If adopted but the page is
    # uncovered, the interaction gate already fails; here we reflect coverage.
    values["interaction_complete"] = interaction_cov.get(page_id, True) if interaction_cov else True
    return values


def _readiness_block(values: dict[str, bool], unresolved_p0: int, unresolved_p1: int) -> dict[str, Any]:
    return {
        **values,
        "unresolved_p0": unresolved_p0,
        "unresolved_p1": unresolved_p1,
    }


def _render_page_spec_md(page_id: str, blueprint_doc: dict[str, Any], readiness: dict[str, Any]) -> str:
    """Render the per-page spec MD view as the FULL template skeleton.

    Every section §0-§20 + 附录A/B/C is rendered so a developer/AI never sees a
    section gap. Three tiers, per template 附录B ("只引用/绑定 ID，不重写正文"):

      derived     - backed by a per-page factsource this compiler reads
                    (screen-blueprint, page-readiness-registry): §3/§18.
      reference   - backed by an existing factsource the human owns: §5/§6/§7/
                    §8/§9/§10/§11/§12/§13/§15/§16 render a pointer to that
                    factsource (bind the stable ID), NOT its body.
      placeholder - a section with no derivable data yet renders an explicit
                    TODO row / guidance note instead of being omitted.

    The MD is a compiled view (never a compiler input). It carries the real
    repo paths §14 needs (which 10_planned forbids) because it lives at
    30_generated, not 10_planned.
    """
    page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
    template_id = (page.get("template") or {}).get("id", "TODO") if isinstance(page.get("template"), dict) else "TODO"
    states = page.get("states", []) or []
    actions = [blueprint_action_id(a) for a in (page.get("actions") or []) if isinstance(a, dict)]
    actions = [a for a in actions if a]
    regions = [r.get("id") for r in (page.get("regions") or []) if isinstance(r, dict) and r.get("id")]

    def _fmt(items: list[str]) -> str:
        return ", ".join(f"`{i}`" for i in items) or "TODO"

    lines = [
        f"# Page Tech Spec：{page_id}",
        "",
        "> 本文档是编译视图（由 compile_frontend_page_spec.py 从 page-readiness-registry.yaml + 既有 factsource 生成）。",
        "> 机器可读的就绪度事实源是 page-readiness-registry.yaml；本 MD 仅供人/AI 阅读，不作为其他 compiler 的输入。",
        "> 全章节骨架 §0-§20 完整渲染；`（引用）`章节绑定既有 factsource 的稳定 ID、不重写其正文（模板附录B），",
        "> `（占位）`章节暂无派生数据、以 TODO/引导注记占位——章节必须保留，不得删除。",
        "",
        "## 0. 权威来源与反臆想约束",
        "",
        "- 只允许记录：已发布业务事实、已接受 Delta、已批准注册表、已接受 API 契约、核验代码事实、已批准工程决策。",
        "- 禁止 AI 臆想；未支持内容必须登记为 UNRESOLVED/PROPOSED/BLOCKED，不得伪装成已确认事实。",
        "- 关键结论须绑定 source_refs（BP/Hard Spec/Registry 的稳定 ID）。",
        "",
        "## 1. 页面业务合同（占位）",
        "",
        "| 项 | 内容 | source_refs | 状态 |",
        "|---|---|---|---|",
        "| 页面业务目标 | TODO | TODO | UNRESOLVED |",
        "| 用户与权限角色 | TODO | TODO | UNRESOLVED |",
        "| 主要/次要任务 | TODO | TODO | UNRESOLVED |",
        "| 范围与排除项 | TODO | TODO | UNRESOLVED |",
        "",
        "> 业务目标/Actor/任务/范围须来自 BP Blueprint 稳定 ID（template §1）。",
        "",
        "## 2. 页面场景分母（占位，设计上 defer）",
        "",
        "> §2 scene denominator 在 page-spec MVP 中明确 deferred（registry 无 scene_denominator_complete 维度）。",
        "> 落地前本页仅含正常场景，须在此显式登记 LOADING/EMPTY/ERROR/FORBIDDEN/... 等场景的适用性（template §2）。",
        "",
        "| Scene ID | 渲染状态 | source_refs | 状态 |",
        "|---|---|---|---|",
        "| `SCENE.<PAGE>.READY` | ready | TODO | UNRESOLVED |",
        "",
        "## 3. 页面构图（引用 Screen Blueprint）",
        "",
        f"- Page Template：`{template_id}`（见 screen-blueprints/{page_id}.yaml）",
        f"- Regions：{_fmt(regions)}",
        f"- States：{_fmt(states)}",
        f"- Actions：{_fmt(actions)}",
        "",
        "## 4. 动作与交互（引用 interaction-contract-registry）",
        "",
        "- 每个 Action 的触发方式绑定 `INTERACTION.*` ID（见 interaction-contract-registry.yaml），不在此重述 trigger。",
        "- interaction-contract-registry 未启用时，本节标注 `interaction governance not adopted`。",
        "",
        "## 5. 组件、Pattern 与专业能力绑定（引用 component/pattern-registry）",
        "",
        "> 只绑定 component-registry / pattern-registry 的稳定 ID，不重写组件正文。阻断级 Component Gap 时本页 `PAGE_DEVELOPMENT_BLOCKED`。",
        "",
        "| 页面能力 | Semantic Component/Pattern ID | 项目正式实现 | 唯一导入路径 | 状态 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | PROPOSED | TODO |",
        "",
        "## 6. 数据模型与字段语义（引用 data-model + field-semantic-registry）",
        "",
        "> 字段语义、类型、空值、单位、精度、枚举绑定 data-model-registry + field-semantic-registry 的稳定 ID。",
        "",
        "| 字段 ID/路径 | 业务含义 | 来源模型 | 类型 | 可空 | 可编辑 | source_refs |",
        "|---|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        "",
        "## 7. API Requirement 与正式契约（引用 api-requirement-registry）",
        "",
        "> `PROPOSED` 仅允许原型/受控 Mock；正式联调必须绑定 Backend-owned Contract（api-requirement-registry）。",
        "",
        "| Requirement ID | 类型 | 业务能力 | 状态 | Contract ID |",
        "|---|---|---|---|---|",
        "| TODO | query/command | TODO | PROPOSED | PENDING |",
        "",
        "## 8. 状态所有权与状态机（引用 state-ownership-matrix）",
        "",
        "> 状态归属/Owner/生命周期/清理绑定 state-ownership-matrix 的稳定 ID；禁止默认全部进 Pinia/Redux。",
        "",
        "| State ID | 分类 | Owner | 生命周期 | 清理时机 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | server/ui/form/... | TODO | TODO | TODO | TODO |",
        "",
        "## 9. 权限与数据可见性（引用 capability/permission registry）",
        "",
        "> 前端权限只影响体验，后端必须最终授权；hidden/disabled/readonly 须有统一规则。",
        "",
        "| Capability ID | 作用对象 | 控制层级 | 前端表现 | source_refs |",
        "|---|---|---|---|---|",
        "| TODO | 页面/动作/字段/数据 | route/action/field/data | hidden/disabled/readonly | TODO |",
        "",
        "## 10. 业务规则与边界条件（引用 business-rule registry）",
        "",
        "| Rule ID | 业务规则/边界 | 适用场景 | 前端责任 | 后端责任 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | TODO | TODO |",
        "",
        "## 11. 文案与内容合同（引用 copy registry）",
        "",
        "| Copy ID | 使用位置 | 中文文案 | 风险级别 | 可由 AI 改写 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | normal | NO | TODO |",
        "",
        "## 12. 非功能需求与运行边界（引用 non-functional registry）",
        "",
        "| 维度 | 要求 | 量化指标 | 验证方式 | source_refs |",
        "|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | TODO |",
        "",
        "## 13. Mock、测试数据与受控并行开发（引用 fixture-plan）",
        "",
        "| Scenario ID | API Requirement/Contract | Schema Version | Fixture | 状态 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | PROVISIONAL | TODO |",
        "",
        "## 14. 实现边界与代码计划",
        "",
        "> 本节吸收 implementation-boundary-plan 孤儿 factsource 的职责。真实路径允许出现在本 MD（30_generated），",
        "> 但不得出现在 10_planned 的 factsource 中（planned-only 约束）。",
        "",
        "### 14.1 允许修改范围",
        "```text",
        "TODO: 项目相对路径列表",
        "```",
        "### 14.2 受保护范围",
        "```text",
        "TODO: 未经独立决策不得修改的公共组件、HTTP Client、Router、Design Token、基础配置",
        "```",
        "### 14.3 必须复用",
        "| 类型 | ID/路径 | 复用要求 |",
        "|---|---|---|",
        "| TODO | TODO | TODO |",
        "### 14.4 计划新增、修改、删除",
        "| 变更类型 | 路径/符号 | 原因 | 关联稳定ID | 风险 |",
        "|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | TODO |",
        "",
        "## 15. 页面级负面约束（引用 Hard Spec 协议）",
        "",
        "> 项目级通用禁止事项通过 Hard Spec 稳定 ID 引用（universal:ai-generated-code-protocol / component-protocol /",
        "> page-structure-protocol / state-management-protocol / request-api-protocol / error-handling-protocol 等）。",
        "",
        "- TODO: 当前页面专属禁止事项",
        "",
        "## 16. 验收与测试合同（引用 acceptance/test registry）",
        "",
        "| Acceptance ID | BP/业务来源 | Scene | Action | 测试类型 | 断言 |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | unit/e2e/... | TODO |",
        "",
        "## 17. 未决问题、冲突与阻断登记",
        "",
        "| Issue ID | 类型 | 问题 | 影响范围 | 需要谁回答 | 状态 |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | TODO | UNRESOLVED |",
        "",
        "## 18. 页面开发就绪门禁（来自 page-readiness-registry.yaml）",
        "",
        "| 维度 | 就绪 |",
        "|---|---|",
    ]
    for dim in READINESS_DIMENSIONS:
        lines.append(f"| {dim} | {'✓' if readiness.get(dim) else '✗'} |")
    lines.extend([
        f"| unresolved_p0 | {readiness.get('unresolved_p0', 0)} |",
        f"| unresolved_p1 | {readiness.get('unresolved_p1', 0)} |",
        "",
        "## 19. AI Coding 执行协议",
        "",
        "### 19.1 实现前必须输出",
        "1. 本次实现对应哪些 BP/Task/Scene/Acceptance；2. 使用哪个 Page Template 及 Region/Slot；",
        "3. 使用哪些已批准组件/Pattern；4. 涉及哪些状态及 Owner；5. 调用哪些 API Requirement/Contract；",
        "6. 哪些请求可重试/可取消/终止条件；7. 修改/增删哪些文件；8. 是否涉及公共组件/全局样式/依赖/架构；",
        "9. 是否有未决问题/Component Gap/Backend 依赖；10. 本次明确不做什么。",
        "若答案与本 Spec 不一致，停止并报告，不得自行修正 Spec。",
        "",
        "## 20. 开发后核对与漂移（引用 anatomy/verified-map）",
        "",
        "> 开发完成后本 Spec 进入 VERIFYING，核对计划事实与真实代码证据；偏差进入 Drift Register，不得改文档掩盖。",
        "",
        "| 计划事实 | 实际证据 | 状态 | Drift ID |",
        "|---|---|---|---|",
        "| Page/Route | TODO | VERIFIED/MISSING/CONFLICTING/MOVED | TODO |",
        "",
        "## 附录A：最小事实追踪链",
        "",
        "```text",
        "BP Requirement -> User Task -> Screen -> Scene -> Region/Slot -> Action",
        "-> Component/Pattern -> State/State Machine -> API Requirement",
        "-> Backend Contract -> Acceptance/Test -> Implementation Evidence",
        "```",
        "任意断链都必须进入 Readiness Blocker。",
        "",
        "## 附录B：页面Spec与其他事实源的职责边界",
        "",
        "| 文档/注册表 | 负责什么 | 本页如何使用 |",
        "|---|---|---|",
        "| BP Blueprint | 业务事实 | 只引用，不改写 |",
        "| Frontend Hard Spec | 通用规则 | 引用 semantic ID |",
        "| Page Template / Anatomy / Action Placement Registry | 标准页面构图 | 绑定 Template/Slot/Action→Slot ID |",
        "| Component / Pattern Registry | 合法组件与组合模式 | 绑定 Component/Pattern ID |",
        "| State Ownership Matrix | 状态治理 | 绑定 State Owner |",
        "| API Requirement Registry | 前端后端能力需求 | 绑定 API_REQ ID |",
        "| Backend Contract/OpenAPI | 正式接口事实 | 绑定 Contract ID/version |",
        "| Test Fixture Plan | 可复现测试材料 | 绑定 Fixture ID |",
        "| Anatomy/Verified Map | 开发后真实代码事实 | 用于核对和漂移 |",
        "",
        "## 附录C：模板完成标准",
        "",
        "> 任何开发者或 Coding Agent 读取后，不需要再自行决定页面为什么存在、有哪些场景、用什么构图、操作放哪、",
        "> 组件如何选、状态归谁、需要什么 API、失败如何恢复、怎样验收、允许改哪些代码。仍需 AI 自行决定任一关键问题时，本页面 Spec 尚未完成。",
        "",
    ])
    return "\n".join(lines)


def scaffold_page_spec(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the page-readiness-registry + per-page MD views.

    Returns {repo-relative path -> document/content}. Returns ``{}`` when no
    blueprint baseline is present (page-spec is blueprint-bound). The registry
    is merge-preserving: an existing entry's human-set status/booleans are kept
    (the scaffold only ADDS entries for new pages and refreshes derivable
    booleans where the human hasn't overridden).
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)

    blueprint_pages = _screen_blueprint_pages(root)
    if not blueprint_pages:
        # No screen-blueprints yet (page-composition compiler hasn't run) ->
        # nothing to scaffold. Producing an empty pages[] registry would fail
        # document-contract validation (pages[].page_id required when pages
        # is non-empty, but empty pages[] also fails the required-path check).
        return {}
    interaction_cov = _interaction_coverage(root)

    # Load existing registry to preserve human decisions (merge-preserving).
    existing = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    existing_by_page: dict[str, dict[str, Any]] = {}
    if isinstance(existing, dict):
        for entry in existing.get("pages", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("page_id"), str):
                existing_by_page[entry["page_id"]] = entry

    pages: list[dict[str, Any]] = []
    md_payloads: dict[str, bytes] = {}
    for page_id, blueprint_doc in sorted(blueprint_pages.items()):
        prior = existing_by_page.get(page_id)
        derived = _derive_readiness(page_id, blueprint_doc, interaction_cov)
        if isinstance(prior, dict):
            # Preserve human status + non-derived booleans; refresh derivable ones.
            entry = dict(prior)
            entry.setdefault("readiness", {})
            # Only overwrite the two derivable booleans; keep human's other values.
            entry["readiness"]["composition_complete"] = derived["composition_complete"]
            entry["readiness"]["interaction_complete"] = derived["interaction_complete"]
            # Ensure all required dimensions present.
            for dim in READINESS_DIMENSIONS:
                entry["readiness"].setdefault(dim, False)
        else:
            entry = {
                "page_id": page_id,
                "status": "DRAFT",
                "readiness": _readiness_block(derived, 0, 0),
                "spec_md_path": f"{PAGE_SPECS_MD_DIR}/{page_id.replace('/', '-').replace(':', '-')}.md",
                "last_updated_by": "",
                "notes": "TODO: 人工确认各维度就绪后置 status=READY",
            }
        pages.append(entry)

        # Render MD view per page.
        safe = page_id.replace("/", "-").replace(":", "-")
        md_rel = f"{PAGE_SPECS_MD_DIR}/{safe}.md"
        md_payloads[md_rel] = _render_page_spec_md(page_id, blueprint_doc, entry.get("readiness", {})).encode("utf-8")

    registry = {
        "schema_version": 1,
        "document_type": "page-readiness-registry",
        "blueprint_sha256": baseline_sha,
        "pages": pages,
    }
    contracts = _load_contracts()
    errors = list(validate_document("page-readiness-registry", registry, contracts))
    if errors:
        raise PageSpecError("page-readiness-registry 校验失败: " + "; ".join(errors))

    payloads: dict[str, dict[str, Any]] = {PAGE_READINESS_PATH: registry}
    # MD payloads stored as bytes for atomic write.
    return {"registry": payloads, "md": md_payloads}


def _check_coverage(document: dict[str, Any], blueprint_pages: dict[str, dict[str, Any]], errors: list[str]) -> None:
    pages = document.get("pages")
    if not isinstance(pages, list):
        errors.append("page-readiness-registry 缺少 pages 数组")
        return
    seen: set[str] = set()
    for index, entry in enumerate(pages):
        if not isinstance(entry, dict):
            errors.append(f"pages[{index}] 必须是对象")
            continue
        page_id = entry.get("page_id")
        label = page_id if isinstance(page_id, str) and page_id else f"pages[{index}]"
        if not isinstance(page_id, str) or not page_id:
            errors.append(f"{label} 缺少 page_id")
            continue
        if page_id in seen:
            errors.append(f"{label} page_id 重复")
        seen.add(page_id)
        if blueprint_pages and page_id not in blueprint_pages:
            errors.append(f"页面 {page_id} 没有对应的 Screen Blueprint")
        status = entry.get("status")
        if status not in _READY_STATUSES:
            errors.append(
                f"页面 {page_id} status={status} 未达成 READY/CONDITIONAL - 页面 spec 未就绪"
            )
        readiness = entry.get("readiness")
        if not isinstance(readiness, dict):
            errors.append(f"页面 {page_id} 缺少 readiness")
        else:
            for dim in READINESS_DIMENSIONS:
                if readiness.get(dim) is not True and status in _READY_STATUSES:
                    errors.append(
                        f"页面 {page_id} status={status} 但 readiness.{dim} 非 true - 就绪与状态不一致"
                    )
        if entry.get("unresolved_p0", 0) > 0 and status in _READY_STATUSES:
            errors.append(f"页面 {page_id} status={status} 但有 {entry['unresolved_p0']} 个 P0 未决")
    # Coverage: every Screen Blueprint page must have an entry.
    if blueprint_pages:
        for page_id in sorted(set(blueprint_pages) - seen):
            errors.append(f"Screen Blueprint 页面 {page_id} 缺少 page-readiness 条目（覆盖不完整）")


def check_page_spec(root: Path) -> dict[str, Any]:
    """Return a page-spec coverage check report.

    Silent (``applicable: False``) when the registry is absent - adoption is
    opt-in via file presence. Fail-closed once the registry exists: every
    Screen Blueprint page must have a READY/CONDITIONAL entry with consistent
    readiness booleans.
    """
    root = root.resolve()
    document = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    report: dict[str, Any] = {
        "applicable": document is not None,
        "registry_path": PAGE_READINESS_PATH,
        "errors": [],
        "warnings": [],
    }
    if document is None:
        report["note"] = (
            "page-readiness-registry 不存在 - 页面级 spec 治理未启用（opt-in）。"
            "运行 compile_frontend_page_spec.py --scaffold --confirm 启用。"
        )
        return report

    errors: list[str] = report["errors"]
    if document.get("document_type") != "page-readiness-registry":
        errors.append(f"{PAGE_READINESS_PATH} 的 document_type 必须是 page-readiness-registry")
        return report

    contracts = _load_contracts()
    for error in validate_document("page-readiness-registry", document, contracts):
        errors.append(f"{PAGE_READINESS_PATH}: {error}")

    blueprint_pages = _screen_blueprint_pages(root)
    report["screen_blueprint_pages"] = sorted(blueprint_pages)
    _check_coverage(document, blueprint_pages, errors)
    report["page_count"] = len(document.get("pages", []) or [])
    return report


def _atomic_write(target: Path, payload: bytes) -> bool:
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


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise PageSpecError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--scaffold", action="store_true", help="Derive registry + MD views (dry-run unless --confirm).")
    parser.add_argument("--check", action="store_true", help="Run the page-spec coverage check (default).")
    parser.add_argument("--confirm", action="store_true", help="Write the scaffold (only with --scaffold).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.scaffold:
            result = scaffold_page_spec(root)
            if not result:
                payload = {
                    "ok": True, "dry_run": not args.confirm, "changes": [],
                    "note": "no blueprint baseline present - page-spec is blueprint-bound",
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            registry_docs = result["registry"]
            md_payloads = result["md"]
            changes: list[dict[str, Any]] = []
            # Registry: merge-preserving (never clobber a human-edited registry).
            for relative, document in sorted(registry_docs.items()):
                target = _resolve_target(root, relative)
                payload_bytes = _canonical(document)
                if not target.is_file():
                    status = "added"
                elif target.read_bytes() == payload_bytes:
                    status = "unchanged"
                else:
                    status = "changed"
                changes.append({"path": relative, "status": status, "kind": "registry",
                                "sha256": hashlib.sha256(payload_bytes).hexdigest()})
            # MD views: always regenerated (compiled view, never hand-edited).
            for relative, md_bytes in sorted(md_payloads.items()):
                target = _resolve_target(root, relative)
                if not target.is_file():
                    status = "added"
                elif target.read_bytes() == md_bytes:
                    status = "unchanged"
                else:
                    status = "changed"
                changes.append({"path": relative, "status": status, "kind": "md-view",
                                "sha256": hashlib.sha256(md_bytes).hexdigest()})
            if args.confirm:
                # Registry: write the merge-preserving result. scaffold_page_spec
                # already read the existing registry, preserved human status/
                # booleans, and added new pages -- so writing the merged result
                # is safe (won't clobber human data, WILL add new pages). The
                # _atomic_write idempotency check skips if bytes are identical.
                for relative, document in sorted(registry_docs.items()):
                    target = _resolve_target(root, relative)
                    _atomic_write(target, _canonical(document))
                # MD views: always regenerated (compiled view, never hand-edited).
                for relative, md_bytes in sorted(md_payloads.items()):
                    target = _resolve_target(root, relative)
                    _atomic_write(target, md_bytes)
            print(json.dumps(
                {"ok": True, "dry_run": not args.confirm, "changes": changes},
                ensure_ascii=False, indent=2, sort_keys=True,
            ))
            return 0

        report = check_page_spec(root)
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (PageSpecError, OutputPathError, OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
