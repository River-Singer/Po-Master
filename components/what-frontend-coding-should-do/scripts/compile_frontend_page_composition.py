#!/usr/bin/env python3
"""Compile the page-composition governance factsources.

The page-composition layer sits between business requirements and component
implementation (outputs/archive/discussions/log-20260731.md): it declares WHY a
page exists, WHICH template it uses, WHICH regions/slots/actions it has, and HOW
pages navigate to each other, before any production code is written.

This compiler derives + scaffolds six project-global registries plus one
Screen Blueprint per planned page:

  outputs/frontend/10_planned/application-shell-registry.yaml
  outputs/frontend/10_planned/page-template-registry.yaml
  outputs/frontend/10_planned/page-anatomy-registry.yaml
  outputs/frontend/10_planned/action-placement-registry.yaml
  outputs/frontend/10_planned/navigation-transition-registry.yaml
  outputs/frontend/10_planned/screen-blueprints/<page-id>.yaml   (one per page)

The five global registries are SCAFFOLDS with the canonical default content from
log-20260731 (standard shell slots, the ten page templates, the standard
PAGE_SLOT.* ids, the standard ACTION.* -> slot rules); project-specific owner /
layout fields are left as TODO placeholders. Navigation transitions are
best-effort DERIVED from the process-task-interface ``transitions[]``.
Screen Blueprints are DERIVED one per ``pages[]`` entry: states are mapped from
the planned states for that page, while template / regions / actions are left
as TODO so the gate fail-closes until the human completes the composition.

Derive + scaffold policy (mirrors compile_frontend_governance_factsources.py):
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}`` (page-composition factsources are blueprint-bound).
- Each document is validated against ``document-contracts.json`` before return.
- ``updated_at`` is omitted so re-runs are byte-identical.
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
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
PROCESS_INTERFACE_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"

# Canonical default content from log-20260731.md sections 2.1-2.5. These are the
# project-global rules every enterprise Web frontend should declare; the human
# fills owner / layout / project-specific details.
_STANDARD_SHELL_SLOTS = [
    ("SHELL.TOP_BAR", "顶部栏", "顶部全局栏，含面包屑或标题区"),
    ("SHELL.SIDE_NAV", "侧边导航", "侧边主导航"),
    ("SHELL.BREADCRUMB", "全局面包屑", "全局面包屑位置"),
    ("SHELL.MAIN_CONTENT", "主内容区", "页面主内容承载区"),
    ("SHELL.GLOBAL_MESSAGE", "全局消息区", "全局通知/消息出现位置"),
    ("SHELL.GLOBAL_TASK", "全局任务区", "异步任务进度展示位置"),
    ("SHELL.USER_MENU", "用户菜单", "用户菜单与个人操作"),
]

_STANDARD_PAGE_TEMPLATES = [
    ("PAGE.LIST", "列表页", ["REGION.PAGE_HEADER", "REGION.FILTERS", "REGION.CONTENT", "REGION.FOOTER_ACTIONS"]),
    ("PAGE.DETAIL", "详情页", ["REGION.PAGE_HEADER", "REGION.SUMMARY", "REGION.CONTENT_NAVIGATION", "REGION.CONTENT"]),
    ("PAGE.FORM", "独立表单页", ["REGION.PAGE_HEADER", "REGION.CONTENT", "REGION.FOOTER_ACTIONS"]),
    ("PAGE.EDITABLE_WORKSPACE", "复杂编辑工作台", ["REGION.PAGE_HEADER", "REGION.CONTENT", "REGION.FOOTER_ACTIONS"]),
    ("PAGE.MASTER_DETAIL", "主从页", ["REGION.PAGE_HEADER", "REGION.MASTER", "REGION.DETAIL"]),
    ("PAGE.DASHBOARD", "仪表盘", ["REGION.PAGE_HEADER", "REGION.CONTENT"]),
    ("PAGE.WIZARD", "多步骤向导", ["REGION.PAGE_HEADER", "REGION.STEPS", "REGION.CONTENT", "REGION.FOOTER_ACTIONS"]),
    ("PAGE.COMPARE", "比较页", ["REGION.PAGE_HEADER", "REGION.CONTENT"]),
    ("PAGE.IMPORT", "导入页", ["REGION.PAGE_HEADER", "REGION.CONTENT", "REGION.FOOTER_ACTIONS"]),
    ("PAGE.TASK_CENTER", "异步任务中心", ["REGION.PAGE_HEADER", "REGION.CONTENT"]),
]

_STANDARD_PAGE_SLOTS = [
    ("PAGE_SLOT.BREADCRUMB", "面包屑", ["typography", "nav"]),
    ("PAGE_SLOT.BACK_NAVIGATION", "返回导航", ["nav", "control"]),
    ("PAGE_SLOT.TITLE", "页面标题", ["typography"], 1),
    ("PAGE_SLOT.SUBTITLE", "副标题", ["typography"], 1),
    ("PAGE_SLOT.STATUS", "状态", ["feedback", "data"], 1),
    ("PAGE_SLOT.PRIMARY_ACTIONS", "主操作组", ["control"]),
    ("PAGE_SLOT.SECONDARY_ACTIONS", "次操作组", ["control"]),
    ("PAGE_SLOT.CONTEXT_ACTIONS", "上下文操作", ["control"]),
    ("PAGE_SLOT.FILTERS", "筛选区", ["control", "form"]),
    ("PAGE_SLOT.SUMMARY", "摘要信息", ["data", "typography"]),
    ("PAGE_SLOT.CONTENT", "主内容", ["data", "layout", "grid"]),
    ("PAGE_SLOT.SIDEBAR", "侧边栏", ["layout", "nav"]),
    ("PAGE_SLOT.FOOTER_ACTIONS", "底部操作", ["control"]),
    ("PAGE_SLOT.SAVE_STATUS", "保存状态", ["feedback"]),
    ("PAGE_SLOT.FEEDBACK", "反馈区", ["feedback"]),
]

_STANDARD_ACTION_RULES = [
    {"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION", "forbidden_slots": ["PAGE_SLOT.PRIMARY_ACTIONS"], "variants": ["icon-and-label", "icon-only-compact"]},
    {"id": "ACTION.CREATE", "default_slot": "PAGE_SLOT.PRIMARY_ACTIONS", "priority": "primary", "max_instances_per_context": 1},
    {"id": "ACTION.IMPORT", "priority": "secondary", "placement_rules": {"page_scope": "PAGE_SLOT.SECONDARY_ACTIONS", "grid_scope": "GRID_SLOT.TOOLBAR"}},
    {"id": "ACTION.EXPORT", "priority": "secondary", "placement_rules": {"page_scope": "PAGE_SLOT.SECONDARY_ACTIONS", "grid_scope": "GRID_SLOT.TOOLBAR", "selection_scope": "GRID_SLOT.BULK_ACTIONS"}},
    {"id": "ACTION.EDIT", "default_slot": "PAGE_SLOT.PRIMARY_ACTIONS", "priority": "primary"},
    {"id": "ACTION.DELETE", "priority": "danger", "placement_rules": {"page_scope": "PAGE_SLOT.SECONDARY_ACTIONS", "grid_scope": "GRID_SLOT.ROW_ACTIONS", "selection_scope": "GRID_SLOT.BULK_ACTIONS"}},
    {"id": "ACTION.SAVE", "default_slot": "PAGE_SLOT.FOOTER_ACTIONS", "priority": "primary"},
    {"id": "ACTION.SUBMIT", "default_slot": "PAGE_SLOT.FOOTER_ACTIONS", "priority": "primary"},
]


class CompositionError(ValueError):
    """Raised when page-composition factsource derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CompositionError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise CompositionError(f"{path} 根节点必须是对象")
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
    raise CompositionError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - page-composition factsources 绑定蓝图"
    )


def _scaffold_application_shell(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the application shell with standard slots; owner is TODO."""
    return {
        "schema_version": 1,
        "document_type": "application-shell-registry",
        "blueprint_sha256": baseline_sha,
        "shell_name": "TODO: declare the single canonical application shell name",
        "slots": [
            {
                "id": slot_id,
                "name_zh": name_zh,
                "layout": "TODO: declare layout (height/width/collapsible)",
                "owner": "TODO: declare the single owner",
            }
            for slot_id, name_zh, _desc in _STANDARD_SHELL_SLOTS
        ],
        "scroll_owner": "TODO: declare which slot owns page scrolling",
    }


def _scaffold_page_templates(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the ten standard page templates from log-20260731 section 2.2."""
    return {
        "schema_version": 1,
        "document_type": "page-template-registry",
        "blueprint_sha256": baseline_sha,
        "templates": [
            {"id": tid, "name_zh": name_zh, "regions": regions}
            for tid, name_zh, regions in _STANDARD_PAGE_TEMPLATES
        ],
    }


def _scaffold_page_anatomy(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the standard PAGE_SLOT.* ids from log-20260731 section 2.3."""
    slots = []
    for entry in _STANDARD_PAGE_SLOTS:
        slot = {"id": entry[0], "name_zh": entry[1], "allowed_component_categories": entry[2]}
        if len(entry) > 3:
            slot["max_instances"] = entry[3]
        slots.append(slot)
    return {
        "schema_version": 1,
        "document_type": "page-anatomy-registry",
        "blueprint_sha256": baseline_sha,
        "slots": slots,
    }


def _scaffold_action_placement(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the standard ACTION.* -> slot rules from log-20260731 section 2.4."""
    return {
        "schema_version": 1,
        "document_type": "action-placement-registry",
        "blueprint_sha256": baseline_sha,
        "actions": [dict(rule) for rule in _STANDARD_ACTION_RULES],
    }


def _derive_navigation_transitions(baseline_sha: str, process_model: dict[str, Any] | None) -> dict[str, Any]:
    """Derive navigation transitions from process-task-interface transitions[].

    Each planned transition becomes a registry row with from/to/trigger derived
    and ``back_behavior`` left as a TODO placeholder. When no transitions are
    declared upstream, an empty list is emitted (the gate does NOT fail-closed
    on an empty transition list - some pages are leaf pages).
    """
    transitions: list[dict[str, Any]] = []
    if isinstance(process_model, dict):
        for transition in process_model.get("transitions", []) or []:
            if not isinstance(transition, dict):
                continue
            tid = transition.get("id") or transition.get("transition_id")
            from_page = transition.get("from") or transition.get("from_page") or transition.get("source")
            to_page = transition.get("to") or transition.get("to_page") or transition.get("target")
            trigger = transition.get("trigger") or transition.get("action") or transition.get("trigger_action")
            if not (isinstance(tid, str) and tid):
                continue
            row: dict[str, Any] = {
                "id": tid,
                "from": from_page if isinstance(from_page, str) and from_page else "TODO: source page",
                "to": to_page if isinstance(to_page, str) and to_page else "TODO: target page",
                "trigger": trigger if isinstance(trigger, str) and trigger else "TODO: trigger action",
                # back_behavior is enum-constrained; default to the canonical
                # list->detail behavior (log-20260731 section 2.5 example). The
                # human adjusts to return-to-parent / reload / disabled as needed.
                "back_behavior": "restore-source-context",
            }
            preserve = transition.get("preserve")
            if isinstance(preserve, list):
                row["preserve"] = preserve
            transitions.append(row)
    return {
        "schema_version": 1,
        "document_type": "navigation-transition-registry",
        "blueprint_sha256": baseline_sha,
        "transitions": sorted(transitions, key=lambda item: item["id"]),
    }


def _derive_screen_blueprints(
    baseline_sha: str, process_model: dict[str, Any] | None
) -> dict[str, dict[str, Any]]:
    """Derive one Screen Blueprint per planned page.

    States are mapped from the process-task-interface ``states[]`` filtered by
    ``page_id``. Template / regions / actions are left as TODO so the gate
    fail-closes on an incomplete blueprint until the human completes the
    composition. ``api_requirements`` is left empty; the API-requirement
    compiler fills it in a later pass.
    """
    pages: list[dict[str, Any]] = []
    if isinstance(process_model, dict):
        raw_pages = process_model.get("pages", []) or []
        if isinstance(raw_pages, list):
            pages = [p for p in raw_pages if isinstance(p, dict)]
    states_by_page: dict[str, list[str]] = {}
    if isinstance(process_model, dict):
        for state in process_model.get("states", []) or []:
            if not isinstance(state, dict):
                continue
            page_id = state.get("page_id")
            value = state.get("value") or state.get("id")
            if isinstance(page_id, str) and isinstance(value, str) and value:
                states_by_page.setdefault(page_id, []).append(value)
    documents: dict[str, dict[str, Any]] = {}
    for page in pages:
        page_id = page.get("id")
        if not isinstance(page_id, str) or not page_id:
            continue
        page_states = sorted(set(states_by_page.get(page_id, [])))
        if not page_states:
            page_states = ["TODO: declare page states (loading/ready/empty/error/...)"]
        safe_name = page_id.replace("/", "-").replace(":", "-")
        relative = f"{SCREEN_BLUEPRINTS_DIR}/{safe_name}.yaml"
        documents[relative] = {
            "schema_version": 1,
            "document_type": "screen-blueprint",
            "blueprint_sha256": baseline_sha,
            "page": {
                "id": page_id,
                "name": page.get("name") or "TODO: declare page name",
                "status": "DRAFT",
                "template": {"id": "TODO: declare page template id (PAGE.*) that exists in page-template-registry"},
                "regions": [
                    {"id": "REGION.PAGE_HEADER", "slots": {}, "behavior": "TODO: declare region behavior"}
                ],
                "states": page_states,
                "actions": [],
                "api_requirements": [],
                "unresolved": ["template-not-declared", "regions-not-completed"],
            },
        }
    return documents


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CompositionError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise CompositionError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_page_composition(root: Path) -> dict[str, dict[str, Any]]:
    """Derive + scaffold the page-composition factsources.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present (page-composition
    factsources are blueprint-bound). Each document is validated against
    ``document-contracts.json`` before the mapping is returned.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    process_model = _load_json(root.joinpath(*Path(PROCESS_INTERFACE_PATH).parts))
    documents: dict[str, dict[str, Any]] = {
        "outputs/frontend/10_planned/application-shell-registry.yaml": _scaffold_application_shell(baseline_sha),
        "outputs/frontend/10_planned/page-template-registry.yaml": _scaffold_page_templates(baseline_sha),
        "outputs/frontend/10_planned/page-anatomy-registry.yaml": _scaffold_page_anatomy(baseline_sha),
        "outputs/frontend/10_planned/action-placement-registry.yaml": _scaffold_action_placement(baseline_sha),
        "outputs/frontend/10_planned/navigation-transition-registry.yaml": _derive_navigation_transitions(baseline_sha, process_model),
    }
    documents.update(_derive_screen_blueprints(baseline_sha, process_model))
    contracts = _load_contracts()
    errors: list[str] = []
    for relative, document in documents.items():
        for error in validate_document(document["document_type"], document, contracts):
            errors.append(f"{relative}: {error}")
    if errors:
        raise CompositionError("page-composition factsource 校验失败: " + "; ".join(errors))
    return documents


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


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise CompositionError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--blueprint-baseline",
        type=Path,
        help="Override the baseline path (defaults to outputs/frontend/00_input/blueprint-baseline.yaml).",
    )
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.blueprint_baseline is not None:
            baseline_override = args.blueprint_baseline.resolve()
            baseline_rel = root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts)
            try:
                baseline_rel.parent.mkdir(parents=True, exist_ok=True)
                if baseline_override.is_file():
                    baseline_rel.write_bytes(baseline_override.read_bytes())
            except OSError as exc:
                raise CompositionError(f"无法应用 --blueprint-baseline: {exc}") from exc
        documents = compile_page_composition(root)
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - page-composition factsources are blueprint-bound; nothing to produce",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(root, relative)
            payload = _canonical(document)
            if not target.is_file():
                status = "added"
            elif target.read_bytes() == payload:
                status = "unchanged"
            else:
                status = "changed"
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                _atomic_write(target, _canonical(document))
        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (CompositionError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
