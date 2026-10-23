#!/usr/bin/env python3
"""Compile / check the interaction-contract-registry.

This activates the gesture->action->API governance layer that was previously
missing (research 08-05-interaction-state-governance-research, gap B).
PoMaster governed actions, slots, navigation, and visual states, but never
WHICH interaction (click / double-click / hover / focus / drag / select / ...)
triggers WHICH action and calls WHICH API. This compiler + gate close that gap.

Adoption is opt-in via file presence. The gate is silent when
``interaction-contract-registry.yaml`` is absent - existing projects are not
retroactively blocked - and fail-closed once a project creates it. ``--scaffold``
derives one entry per Screen Blueprint action with the trigger left as a TODO,
so adoption is a deliberate human act of filling triggers, not a default. The
scaffold deliberately fails its own gate: it never invents which gesture
triggers an action.

Two modes, mirroring compile_frontend_prototype_extraction.py:
- ``--scaffold`` derives skeletons (one interaction per Screen Blueprint action,
  trigger.type left as a TODO placeholder) and writes them with ``--confirm``.
- default / ``--check`` validates the registry and runs cross-checks.

Cross-checks (fail-closed when the registry is present):
- Every interaction's ``scope.page_id`` resolves to a Screen Blueprint.
- Every interaction's ``action_id`` resolves to an action on that page (or a
  navigation/global action present in action-placement-registry).
- Every ``api_requirement_ids`` entry resolves to api-requirement-registry.
- Every interaction is APPROVED (or CONDITIONAL) with a non-TODO trigger.type -
  UNASSESSED/DRAFT/BLOCKED block, because an undecided interaction is exactly
  the "silence" this layer exists to remove.
- Coverage: every Screen Blueprint action has at least one interaction binding.
  An action with no declared trigger is the gap the user described - "the set
  of supported interactions must be defined, and what happens when triggered".
- Keyboard parity: interactions whose type excludes keyboard users (drag,
  hover-only, context-menu) MUST declare a keyboard_equivalent (protocol 23).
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
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import blueprint_action_id, validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
ACTION_PLACEMENT_PATH = "outputs/frontend/10_planned/action-placement-registry.yaml"
API_REQUIREMENT_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
INTERACTION_REGISTRY_PATH = "outputs/frontend/10_planned/interaction-contract-registry.yaml"

# Interaction types that inherently exclude keyboard users, so the a11y
# protocol (23) requires a declared keyboard equivalent.
_KEYBOARD_EXCLUSIVE_TYPES = {"drag", "drag-select", "hover", "context-menu", "drop"}

# The closed vocabulary of interaction types. Mirrors the JSON Schema enum; the
# gate is the single authority (the document-contract enum_paths deliberately
# omits trigger.type so the scaffold's TODO placeholder passes contract
# validation until a human fills it).
_VALID_TRIGGER_TYPES = {
    "click", "double-click", "hover", "focus", "blur", "select",
    "drag", "drag-select", "drop", "context-menu", "keydown", "keyup",
}

# Statuses that satisfy the gate (the interaction has been consciously decided).
_READY_STATUSES = {"APPROVED", "CONDITIONAL"}


class InteractionContractError(ValueError):
    """Raised when interaction-contract derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InteractionContractError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise InteractionContractError(f"{path} 根节点必须是对象")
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
    raise InteractionContractError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 交互契约绑定蓝图"
    )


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
        raise InteractionContractError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise InteractionContractError("document-contracts.json 根节点必须是对象")
    return contracts


def _screen_blueprint_actions(root: Path) -> dict[str, set[str]]:
    """Return {page_id: {action_id, ...}} for every Screen Blueprint."""
    directory = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not directory.is_dir():
        return {}
    pages: dict[str, set[str]] = {}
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
        actions = set()
        for action in page.get("actions", []) or []:
            if isinstance(action, dict):
                aid = blueprint_action_id(action)
                if aid:
                    actions.add(aid)
        pages[page_id] = actions
    return pages


def _global_action_ids(root: Path) -> set[str]:
    """Action ids declared in action-placement-registry (navigation/global)."""
    registry = _load_json(root.joinpath(*Path(ACTION_PLACEMENT_PATH).parts))
    if not isinstance(registry, dict):
        return set()
    ids: set[str] = set()
    for action in registry.get("actions", []) or []:
        if isinstance(action, dict) and isinstance(action.get("id"), str):
            ids.add(action["id"])
    return ids


def _api_requirement_ids(root: Path) -> set[str]:
    registry = _load_json(root.joinpath(*Path(API_REQUIREMENT_PATH).parts))
    if not isinstance(registry, dict):
        return set()
    ids: set[str] = set()
    for req in registry.get("requirements", []) or []:
        if isinstance(req, dict) and isinstance(req.get("id"), str):
            ids.add(req["id"])
    return ids


def _scaffold_interactions(baseline_sha: str, blueprint_pages: dict[str, set[str]]) -> list[dict[str, Any]]:
    """Derive one interaction entry per Screen Blueprint action, trigger TODO.

    The scaffold never invents which gesture triggers an action - that is the
    human decision this layer exists to capture. Each entry starts UNASSESSED
    with a TODO trigger, so the gate fail-closes until a human fills it.
    """
    interactions: list[dict[str, Any]] = []
    for page_id, actions in sorted(blueprint_pages.items()):
        for action_id in sorted(actions):
            # PR3 item 11: action_id may carry an ':instance_id' suffix. The
            # interaction's action_id keeps the suffix (so coverage matches the
            # instanced blueprint action), but the interaction id sanitizes ':'
            # to '_' (semantic ids use '.', never ':').
            interactions.append({
                "id": f"INTERACTION.{page_id}.{action_id.replace(':', '_')}",
                "status": "UNASSESSED",
                "description": "TODO: describe this interaction",
                "scope": {
                    "page_id": page_id,
                    "component_id": "TODO: component-registry id hosting the interaction",
                    "region_id": "TODO: region id",
                },
                "trigger": {
                    "type": "TODO",
                    "target": "TODO: row / cell / button / ...",
                    "precondition": "TODO: when this interaction is available",
                    "keyboard_equivalent": "",
                },
                "action_id": action_id,
                "api_requirement_ids": [],
                "side_effect_ids": [],
                "postcondition": "TODO: observable state after the interaction",
                "unresolved": ["trigger-not-declared"],
                "vendor_api_ref": [],
                "interaction_mode": "single",
                "feedback": {},
                "debounce_ms": 0,
                "abort_on_retrigger": False,
                "platform_inputs": ["mouse"],
            })
    return interactions


def scaffold_interaction_contracts(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the interaction-contract-registry scaffold.

    Returns {repo-relative path -> document}. Returns ``{}`` when no blueprint
    baseline is present (the registry is blueprint-bound).
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    document = {
        "schema_version": 1,
        "document_type": "interaction-contract-registry",
        "blueprint_sha256": baseline_sha,
        "interactions": _scaffold_interactions(
            baseline_sha, _screen_blueprint_actions(root)
        ),
    }
    contracts = _load_contracts()
    errors = list(validate_document("interaction-contract-registry", document, contracts))
    if errors:
        raise InteractionContractError(
            "interaction-contract-registry 校验失败: " + "; ".join(errors)
        )
    return {INTERACTION_REGISTRY_PATH: document}


def _check_interactions(
    document: dict[str, Any],
    blueprint_pages: dict[str, set[str]],
    global_actions: set[str],
    api_requirement_ids: set[str],
    errors: list[str],
) -> None:
    interactions = document.get("interactions")
    if not isinstance(interactions, list):
        errors.append("interaction-contract-registry 缺少 interactions 数组")
        return

    covered: dict[str, set[str]] = {page_id: set() for page_id in blueprint_pages}
    seen_ids: set[str] = set()
    for index, interaction in enumerate(interactions):
        if not isinstance(interaction, dict):
            errors.append(f"interactions[{index}] 必须是对象")
            continue
        interaction_id = interaction.get("id")
        label = interaction_id if isinstance(interaction_id, str) and interaction_id else f"interactions[{index}]"
        if isinstance(interaction_id, str) and interaction_id:
            if interaction_id in seen_ids:
                errors.append(f"交互契约 {label} id 重复")
            seen_ids.add(interaction_id)

        scope = interaction.get("scope")
        if not isinstance(scope, dict):
            errors.append(f"交互契约 {label} 缺少 scope")
            page_id = None
        else:
            page_id = scope.get("page_id")
            if not isinstance(page_id, str) or not page_id:
                errors.append(f"交互契约 {label} 缺少 scope.page_id")
            elif blueprint_pages and page_id not in blueprint_pages:
                errors.append(
                    f"交互契约 {label} scope.page_id={page_id} 没有对应的 Screen Blueprint"
                )

        action_id = interaction.get("action_id")
        if not isinstance(action_id, str) or not action_id:
            errors.append(f"交互契约 {label} 缺少 action_id")
        else:
            valid = False
            if page_id and page_id in blueprint_pages:
                if action_id in blueprint_pages[page_id]:
                    valid = True
                    covered[page_id].add(action_id)
            if not valid and action_id in global_actions:
                valid = True
            if not valid and blueprint_pages:
                errors.append(
                    f"交互契约 {label} action_id={action_id} 在页面 {page_id} 的 Screen Blueprint "
                    f"与 action-placement-registry 中均未声明"
                )

        status = interaction.get("status")
        if status not in _READY_STATUSES:
            errors.append(
                f"交互契约 {label} status={status} 未达成 APPROVED/CONDITIONAL - 交互触发尚未界定"
            )

        trigger = interaction.get("trigger")
        if not isinstance(trigger, dict):
            errors.append(f"交互契约 {label} 缺少 trigger")
        else:
            trigger_type = trigger.get("type")
            if _is_todo(trigger_type):
                errors.append(f"交互契约 {label} trigger.type 未声明（click/hover/drag/...）")
            elif trigger_type not in _VALID_TRIGGER_TYPES:
                errors.append(
                    f"交互契约 {label} trigger.type={trigger_type} 不在交互类型词汇表内"
                    f"（{', '.join(sorted(_VALID_TRIGGER_TYPES))}）"
                )
            if trigger_type in _KEYBOARD_EXCLUSIVE_TYPES:
                if _is_todo(trigger.get("keyboard_equivalent")):
                    errors.append(
                        f"交互契约 {label} trigger.type={trigger_type} 排斥键盘用户，"
                        "必须声明 keyboard_equivalent（协议 23）"
                    )

        for api_id in interaction.get("api_requirement_ids", []) or []:
            if api_requirement_ids and api_id not in api_requirement_ids:
                errors.append(
                    f"交互契约 {label} api_requirement_id={api_id} 未在 api-requirement-registry 声明"
                )

        unresolved = interaction.get("unresolved")
        if isinstance(unresolved, list) and unresolved and status in _READY_STATUSES:
            errors.append(
                f"交互契约 {label} 已 {status} 但仍有 unresolved: "
                + ", ".join(str(u) for u in unresolved)
            )

    # Coverage: every Screen Blueprint action must have at least one declared
    # interaction. An action with no trigger is the gap this layer closes.
    if blueprint_pages:
        for page_id, actions in sorted(blueprint_pages.items()):
            for action_id in sorted(actions):
                if action_id not in covered.get(page_id, set()):
                    errors.append(
                        f"页面 {page_id} 动作 {action_id} 缺少交互触发声明 "
                        "（必须界定由哪种交互触发）"
                    )


def check_interaction_contracts(root: Path) -> dict[str, Any]:
    """Return an interaction-contract check report.

    Silent (``applicable: False``) when the registry is absent - adoption is
    opt-in via file presence, so existing projects are not retroactively
    blocked. Fail-closed once the registry exists.
    """
    root = root.resolve()
    document = _load_json(root.joinpath(*Path(INTERACTION_REGISTRY_PATH).parts))
    report: dict[str, Any] = {
        "applicable": document is not None,
        "registry_path": INTERACTION_REGISTRY_PATH,
        "errors": [],
        "warnings": [],
    }
    if document is None:
        report["note"] = (
            "interaction-contract-registry 不存在 - 交互治理未启用（opt-in）。"
            "运行 compile_frontend_interaction_contracts.py --scaffold --confirm 启用。"
        )
        return report

    errors: list[str] = report["errors"]
    if document.get("document_type") != "interaction-contract-registry":
        errors.append(f"{INTERACTION_REGISTRY_PATH} 的 document_type 必须是 interaction-contract-registry")
        return report

    contracts = _load_contracts()
    for error in validate_document("interaction-contract-registry", document, contracts):
        errors.append(f"{INTERACTION_REGISTRY_PATH}: {error}")

    blueprint_pages = _screen_blueprint_actions(root)
    report["screen_blueprint_pages"] = sorted(blueprint_pages)
    _check_interactions(
        document,
        blueprint_pages,
        _global_action_ids(root),
        _api_requirement_ids(root),
        errors,
    )
    report["interaction_count"] = len(document.get("interactions", []) or [])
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
        raise InteractionContractError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--scaffold", action="store_true", help="Derive the registry skeleton (dry-run unless --confirm).")
    parser.add_argument("--check", action="store_true", help="Run the interaction-contract cross-checks (default).")
    parser.add_argument("--confirm", action="store_true", help="Write the scaffold (only with --scaffold).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.scaffold:
            documents = scaffold_interaction_contracts(root)
            if not documents:
                payload = {
                    "ok": True,
                    "dry_run": not args.confirm,
                    "changes": [],
                    "note": "no blueprint baseline present - interaction-contract-registry is blueprint-bound",
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            changes: list[dict[str, Any]] = []
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                payload_bytes = _canonical(document)
                if not target.is_file():
                    status = "added"
                elif target.read_bytes() == payload_bytes:
                    status = "unchanged"
                else:
                    status = "changed"
                changes.append({
                    "path": relative,
                    "status": status,
                    "sha256": hashlib.sha256(payload_bytes).hexdigest(),
                })
            if args.confirm:
                for relative, document in sorted(documents.items()):
                    target = _resolve_target(root, relative)
                    # Never clobber a human-edited registry with a scaffold.
                    if target.is_file():
                        continue
                    _atomic_write(target, _canonical(document))
            print(json.dumps(
                {"ok": True, "dry_run": not args.confirm, "changes": changes},
                ensure_ascii=False, indent=2, sort_keys=True,
            ))
            return 0

        report = check_interaction_contracts(root)
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (InteractionContractError, OutputPathError, OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
