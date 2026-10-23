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

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402
from merge_preserving import merge_preserving  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
DEFAULT_LIBRARIES_DIR = COMPONENT_ROOT / "assets" / "default-libraries"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
PROCESS_INTERFACE_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"

# Canonical default shell slots (application-shell-registry is project-specific;
# the seed concept applies to page-template / page-anatomy / action-placement).
_STANDARD_SHELL_SLOTS = [
    ("SHELL.TOP_BAR", "顶部栏", "顶部全局栏，含面包屑或标题区"),
    ("SHELL.SIDE_NAV", "侧边导航", "侧边主导航"),
    ("SHELL.BREADCRUMB", "全局面包屑", "全局面包屑位置"),
    ("SHELL.MAIN_CONTENT", "主内容区", "页面主内容承载区"),
    ("SHELL.GLOBAL_MESSAGE", "全局消息区", "全局通知/消息出现位置"),
    ("SHELL.GLOBAL_TASK", "全局任务区", "异步任务进度展示位置"),
    ("SHELL.USER_MENU", "用户菜单", "用户菜单与个人操作"),
]

# Merge-preserving: which list field + key to merge by for each global registry.
# Existing entries (human overrides) are preserved; new seed/derived entries are
# added. Screen Blueprints are merged separately (nested page object, not a list).
_MERGE_LIST_FIELDS: dict[str, dict[str, str]] = {
    "application-shell-registry": {"slots": "id"},
    "page-template-registry": {"templates": "id"},
    "page-anatomy-registry": {"slots": "id"},
    "action-placement-registry": {"actions": "id"},
    "navigation-transition-registry": {"transitions": "id"},
}


class CompositionError(ValueError):
    """Raised when page-composition factsource derivation or validation fails."""


def _load_seed(filename: str) -> dict[str, Any]:
    """Load a package-level seed asset (readable YAML, human-editable)."""
    path = DEFAULT_LIBRARIES_DIR / filename
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise CompositionError(f"无法加载 seed 资产 {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CompositionError(f"seed 资产 {path} 根节点必须是对象")
    return data


def load_default_page_templates() -> list[dict[str, Any]]:
    """Return the default page-template registry seed."""
    seed = _load_seed("default-page-templates.yaml")
    templates = seed.get("templates")
    if not isinstance(templates, list):
        raise CompositionError("default-page-templates.yaml 缺少 templates 数组")
    return templates


def load_default_page_anatomy() -> list[dict[str, Any]]:
    """Return the default page-anatomy registry seed."""
    seed = _load_seed("default-page-anatomy.yaml")
    slots = seed.get("slots")
    if not isinstance(slots, list):
        raise CompositionError("default-page-anatomy.yaml 缺少 slots 数组")
    return slots


def load_default_action_placement() -> list[dict[str, Any]]:
    """Return the default action-placement registry seed."""
    seed = _load_seed("default-action-placement.yaml")
    actions = seed.get("actions")
    if not isinstance(actions, list):
        raise CompositionError("default-action-placement.yaml 缺少 actions 数组")
    return actions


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
    """Scaffold the ten standard page templates from seed asset."""
    return {
        "schema_version": 1,
        "document_type": "page-template-registry",
        "blueprint_sha256": baseline_sha,
        "templates": load_default_page_templates(),
    }


def _scaffold_page_anatomy(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the standard PAGE_SLOT.* ids from seed asset."""
    return {
        "schema_version": 1,
        "document_type": "page-anatomy-registry",
        "blueprint_sha256": baseline_sha,
        "slots": load_default_page_anatomy(),
    }


def _scaffold_action_placement(baseline_sha: str) -> dict[str, Any]:
    """Scaffold the standard ACTION.* -> slot rules from seed asset."""
    return {
        "schema_version": 1,
        "document_type": "action-placement-registry",
        "blueprint_sha256": baseline_sha,
        "actions": load_default_action_placement(),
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


def _is_todo(value: Any) -> bool:
    """True when a string is absent, blank, or still a TODO placeholder."""
    if not isinstance(value, str):
        return True
    stripped = value.strip()
    return not stripped or stripped.upper().startswith("TODO")


def _derive_navigation_transitions_from_blueprints(
    root: Path, baseline_sha: str, process_model: dict[str, Any] | None
) -> dict[str, Any]:
    """Derive navigation transitions from completed Screen Blueprints.

    PR-09: reads ``page.navigation.parent`` and ``page.navigation.back_action``
    from each Screen Blueprint to generate a BACK transition to the parent page.
    When no Screen Blueprint declares navigation, falls back to the
    process-task-interface ``transitions[]`` derivation so existing projects keep
    their behavior.
    """
    transitions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    directory = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if directory.is_dir():
        for path in sorted(directory.glob("*.yaml")):
            document = _load_json(path)
            if not isinstance(document, dict):
                continue
            page = document.get("page")
            if not isinstance(page, dict):
                continue
            page_id = page.get("id")
            if not isinstance(page_id, str) or not page_id:
                continue
            navigation = page.get("navigation")
            if not isinstance(navigation, dict):
                continue
            parent = navigation.get("parent")
            back_action = navigation.get("back_action")
            if (
                _is_todo(parent)
                or not isinstance(back_action, dict)
                or _is_todo(back_action.get("id"))
            ):
                continue
            tid = f"NAV.{page_id}.BACK"
            if tid in seen_ids:
                continue
            seen_ids.add(tid)
            transitions.append({
                "id": tid,
                "from": page_id,
                "to": parent,
                "trigger": back_action["id"],
                "back_behavior": back_action.get("behavior") or "restore-source-context",
            })
    if transitions:
        return {
            "schema_version": 1,
            "document_type": "navigation-transition-registry",
            "blueprint_sha256": baseline_sha,
            "transitions": sorted(transitions, key=lambda item: item["id"]),
        }
    # Fallback: no blueprint navigation declared yet, derive from process model.
    return _derive_navigation_transitions(baseline_sha, process_model)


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
                "button_groups": [],
                "modals": [],
                "api_requirements": [],
                "unresolved": ["template-not-declared", "regions-not-completed"],
            },
        }
    return documents


def _merge_screen_blueprint(existing: dict[str, Any] | None, derived: dict[str, Any]) -> dict[str, Any]:
    """Merge a Screen Blueprint document, preserving human-filled page fields.

    Screen Blueprints are a nested ``page`` object, not a keyed list, so they are
    merged as a whole document: the existing page object (template / regions /
    actions / api_requirements / unresolved / states) is preserved verbatim and
    only ``blueprint_sha256`` is refreshed from the derived document. This keeps a
    completed human composition intact across re-runs of ``--confirm``.
    """
    if not isinstance(existing, dict):
        return derived
    result: dict[str, Any] = dict(existing)
    result["blueprint_sha256"] = derived.get("blueprint_sha256", result.get("blueprint_sha256"))
    return result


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
        "outputs/frontend/10_planned/navigation-transition-registry.yaml": _derive_navigation_transitions_from_blueprints(root, baseline_sha, process_model),
    }
    documents.update(_derive_screen_blueprints(baseline_sha, process_model))
    # Merge-preserving: read each existing output and preserve human-filled
    # fields, adding only new seed/derived entries (audit category 1 clobber fix).
    for relative, document in list(documents.items()):
        existing = _load_json(root.joinpath(*Path(relative).parts))
        if existing is None:
            continue
        doc_type = document.get("document_type", "")
        if doc_type == "screen-blueprint":
            documents[relative] = _merge_screen_blueprint(existing, document)
        else:
            documents[relative] = merge_preserving(existing, document, _MERGE_LIST_FIELDS.get(doc_type, {}))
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
    configure_utf8_console()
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
