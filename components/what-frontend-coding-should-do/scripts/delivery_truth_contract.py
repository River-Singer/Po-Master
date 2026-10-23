#!/usr/bin/env python3
"""Shared contracts for PoMaster delivery completeness and truth gates.

This module deliberately keeps BP business semantics, Frontend-owned page
planning, and Backend/API responsibility separate.  It compiles a denominator
from persisted BP and Frontend planned sources, then validates explicit
responsibility decisions and handoff bindings against that denominator.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import sys

_POMASTER_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_POMASTER_SCRIPTS) not in sys.path:
    sys.path.append(str(_POMASTER_SCRIPTS))

from legal_advance import semantic_fingerprint  # noqa: E402  root scripts (O6)
from frontend_backend_contract import (  # noqa: E402
    ContractModelError,
    canonical_bytes,
    load_object,
    require_id,
    require_id_list,
    require_records,
    require_sha,
    require_text,
)


MATRIX_PATH = "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
CONFIRMATION_PATH = "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml"
CONFIRMATION_MARKDOWN_PATH = "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
AUTHORIZATION_ROOT = "outputs/frontend/10_planned/authorizations"
LIFECYCLE_PATH = "outputs/frontend/10_planned/00_lifecycle.yaml"
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# One P2 verdict for every consumer (write hook, task start gate, subagent gate,
# root maintain).  Consumers differ only by the explicit policy below; none of
# them may re-derive P2 from lifecycle fields on its own (PM-GATE-01).
P2_VERDICT_VERSION = 1
P2_VERDICT_STATES = (
    "AUTHORIZED",
    "NOT_AUTHORIZED",
    "RECEIPT_UNBOUND",
    "STALE",
    "EXPIRED",
    "TASK_MISMATCH",
    "UNAVAILABLE",
)
P2_VERDICT_POLICY = {
    "write": frozenset({"AUTHORIZED"}),
    "maintain": frozenset({"AUTHORIZED", "EXPIRED"}),
}
BLUEPRINT_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
PROCESS_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
UIUX_PATH = "outputs/frontend/10_planned/08_uiux-functional-spec.yaml"
DISPOSITION_KINDS = {
    "unresolved",
    "backend-api",
    "frontend-local",
    "not-applicable",
    "deferred",
}

# Actionable remediation map for the 10 readiness dimensions.
# Each entry points to the producer script, the human approver role, the
# authoritative factsource that should contain evidence, and a one-line action.
_APPROVER_HINT: dict[str, dict[str, str]] = {
    "scope": {
        "producer": "compile_frontend_process_model.py",
        "approver": "product-owner",
        "factsource": "outputs/frontend/10_planned/02_process-task-interface.yaml",
        "action": "complete process-task-interface pages/tasks/scenes and confirm scope denominator",
    },
    "decision": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "tech-lead",
        "factsource": "outputs/frontend/10_planned/decision-closure-register.yaml",
        "action": "run governance factsources compiler to derive decision-closure-register, then resolve any BLOCKED decisions",
    },
    "screen": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "ux-designer",
        "factsource": "outputs/frontend/10_planned/08_uiux-functional-spec.yaml",
        "action": "complete uiux-functional-spec page contracts and acceptance scenarios",
    },
    "component": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "frontend-tech-lead",
        "factsource": "outputs/frontend/10_planned/component-selection-register.yaml",
        "action": "run governance factsources compiler to derive component-selection-register, approve vendor selections or close gaps",
    },
    "state": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "frontend-tech-lead",
        "factsource": "outputs/frontend/10_planned/state-ownership-matrix.yaml",
        "action": "run governance factsources compiler to derive state-ownership-matrix and assign every state owner/category",
    },
    "data_api": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "backend-api-owner",
        "factsource": "outputs/frontend/10_planned/06_api-requirement-registry.yaml",
        "action": "run governance factsources compiler to derive api-requirement-registry and move requirements to ACCEPTED",
    },
    "runtime": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "frontend-tech-lead",
        "factsource": "outputs/frontend/10_planned/runtime-capability-envelope.yaml",
        "action": "run governance factsources compiler to derive runtime-capability-envelope and confirm target platform capabilities",
    },
    "quality": {
        "producer": "compile_frontend_governance_factsources.py",
        "approver": "qa-owner",
        "factsource": "outputs/frontend/10_planned/test-fixture-plan.yaml",
        "action": "run governance factsources compiler to derive test-fixture-plan and approve fixture coverage",
    },
    "delivery": {
        "producer": "compile_frontend_implementation_plan.py",
        "approver": "engineering-lead",
        "factsource": "outputs/frontend/10_planned/09_implementation-plan.yaml",
        "action": "complete implementation-plan slices and move blockers to resolved or deferred",
    },
    "consistency": {
        "producer": "compile_frontend_readiness.py",
        "approver": "tech-lead",
        "factsource": "outputs/frontend/10_planned/predevelopment-consistency-report.yaml",
        "action": "run compile_frontend_readiness.py to regenerate consistency-report and resolve cross-dimension conflicts",
    },
}


class DeliveryTruthError(ContractModelError):
    """A delivery truth artifact is missing, stale, or internally invalid."""

    def __init__(
        self,
        *args: object,
        code: str = "PREDEVELOPMENT-CONFIRMATION-FAILED",
        blockers: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(*args)
        self.code = code
        self.blockers = blockers or []
def maintenance_receipt_digests(
    verification_reconciliation: Any, anatomy_lane: dict[str, Any] | None, handoff_lane: dict[str, Any] | None,
) -> dict[str, str | None]:
    """The digests a frontend maintenance receipt binds (P3-7, PM-OUT-06).

    One algorithm for the lifecycle closeout that writes the receipt and for the
    validator that re-checks it by value: ``source_digest`` over the lifecycle's
    verification reconciliation plus both lane receipts, and the exact digest of
    each lane receipt.
    """

    def _sha(value: Any) -> str:
        return hashlib.sha256(pretty_bytes(value)).hexdigest()

    return {
        "source_digest": _sha({
            "verification_reconciliation": verification_reconciliation,
            "lanes": {"anatomy": anatomy_lane, "backend_handoff": handoff_lane},
        }),
        "anatomy_receipt_sha256": _sha(anatomy_lane) if anatomy_lane else None,
        "handoff_receipt_sha256": _sha(handoff_lane) if handoff_lane else None,
    }


def pretty_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
        "utf-8"
    )


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def digest_value(value: Any) -> str:
    return digest_bytes(canonical_bytes(value))


def _safe_file(root: Path, relative: str, *, required: bool = True) -> Path:
    if not relative or "\\" in relative or relative.startswith("/") or ":" in relative:
        raise DeliveryTruthError(f"unsafe project-relative path: {relative!r}")
    parts = Path(relative).parts
    if any(part in {"", ".", ".."} for part in parts):
        raise DeliveryTruthError(f"unsafe project-relative path: {relative!r}")
    root = root.resolve()
    candidate = root.joinpath(*parts)
    current = root
    for part in parts:
        current = current / part
        if current.exists() and (current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction())):
            raise DeliveryTruthError(f"linked project path is forbidden: {relative}")
    try:
        candidate.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise DeliveryTruthError(f"project path escapes root: {relative}") from exc
    if required and not candidate.is_file():
        raise DeliveryTruthError(f"required persisted artifact is missing: {relative}")
    return candidate


def _record_index(values: Any, location: str) -> dict[str, dict[str, Any]]:
    records = require_records(values, location)
    return {record["id"]: record for record in records}


def _blueprint_sha(blueprint: dict[str, Any]) -> str:
    value = blueprint.get("blueprint_sha256")
    if value is None and isinstance(blueprint.get("blueprint"), dict):
        value = blueprint["blueprint"].get("sha256")
    return require_sha(value, "blueprint.blueprint.sha256")


def _ids(value: Any, singular: str, plural: str, location: str) -> list[str]:
    raw = value.get(plural)
    if raw is None and value.get(singular) is not None:
        raw = [value[singular]]
    return require_id_list(raw, location)


def _module_ids(task: dict[str, Any]) -> list[str]:
    raw = task.get("module_ids")
    if raw is None:
        raw = [task["module_id"]] if task.get("module_id") else []
    return require_id_list(raw, f"task[{task.get('id')}].module_ids", allow_empty=True)


def _uiux_action_ids(page: dict[str, Any]) -> set[str]:
    result: set[str] = set()

    def add(value: Any) -> None:
        if isinstance(value, str) and value.startswith("ACTION-"):
            result.add(require_id(value, f"uiux.page[{page.get('id')}].action"))
        elif isinstance(value, dict):
            action_id = value.get("action_id")
            if isinstance(action_id, str):
                result.add(require_id(action_id, f"uiux.page[{page.get('id')}].action_id"))
        elif isinstance(value, list):
            for item in value:
                add(item)

    add(page.get("action_surfaces", []))
    for key in ("primary_actions", "dangerous_actions", "forms", "batch_operations"):
        section = page.get(key)
        if isinstance(section, dict) and "value" in section:
            section = section["value"]
        add(section)
    return result


def _scene_action_ids(scene: dict[str, Any], task_actions: list[str], errors: list[str]) -> set[str]:
    raw = scene.get("action_ids")
    if raw is None and scene.get("action_id") is not None:
        raw = [scene["action_id"]]
    if raw is None:
        return set()
    try:
        scene_actions = set(require_id_list(raw, f"scene[{scene['id']}].action_ids"))
    except ContractModelError as exc:
        errors.append(str(exc))
        return set()
    unknown = sorted(scene_actions - set(task_actions))
    if unknown:
        errors.append(f"{scene['id']}: scene action IDs are not declared by its task: {', '.join(unknown)}")
    return scene_actions


def _task_action_acceptance_pairs(
    task: dict[str, Any],
    action_ids: list[str],
    acceptance_ids: list[str],
    errors: list[str],
) -> dict[str, set[str]]:
    pairs: dict[str, set[str]] = {acceptance_id: set() for acceptance_id in acceptance_ids}
    bindings = task.get("action_acceptance_bindings")
    if bindings is None:
        if len(action_ids) == 1 or len(acceptance_ids) == 1:
            for acceptance_id in acceptance_ids:
                pairs[acceptance_id].update(action_ids)
        elif action_ids and acceptance_ids:
            errors.append(
                f"{task['id']}: multiple actions and acceptances require explicit action_acceptance_bindings"
            )
        return pairs
    if not isinstance(bindings, list):
        errors.append(f"{task['id']}: action_acceptance_bindings must be a list")
        return pairs
    seen: set[tuple[str, str]] = set()
    for index, binding in enumerate(bindings):
        location = f"process.tasks[{task['id']}].action_acceptance_bindings[{index}]"
        if not isinstance(binding, dict):
            errors.append(f"{location} must be an object")
            continue
        try:
            action_id = require_id(binding.get("action_id"), f"{location}.action_id")
            acceptance_values = binding.get("acceptance_ids")
            if acceptance_values is None and binding.get("acceptance_id") is not None:
                acceptance_values = [binding["acceptance_id"]]
            bound_acceptance_ids = require_id_list(acceptance_values, f"{location}.acceptance_ids")
        except ContractModelError as exc:
            errors.append(str(exc))
            continue
        if action_id not in action_ids:
            errors.append(f"{location}.action_id is not declared by task {task['id']}: {action_id}")
            continue
        for acceptance_id in bound_acceptance_ids:
            if acceptance_id not in acceptance_ids:
                errors.append(f"{location}.acceptance_id is not declared by task {task['id']}: {acceptance_id}")
                continue
            pair = (action_id, acceptance_id)
            if pair in seen:
                errors.append(f"{location}: duplicate action/acceptance pair {action_id}/{acceptance_id}")
                continue
            seen.add(pair)
            pairs[acceptance_id].add(action_id)
    missing_actions = sorted(set(action_ids) - {action for action, _acceptance in seen})
    missing_acceptances = sorted(set(acceptance_ids) - {acceptance for _action, acceptance in seen})
    if missing_actions:
        errors.append(f"{task['id']}: actions without explicit acceptance binding: {', '.join(missing_actions)}")
    if missing_acceptances:
        errors.append(f"{task['id']}: acceptances without explicit action binding: {', '.join(missing_acceptances)}")
    return pairs


def load_denominator_sources(project_root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    root = project_root.resolve()
    paths = {
        "blueprint_baseline": _safe_file(root, BLUEPRINT_PATH),
        "process_task_interface": _safe_file(root, PROCESS_PATH),
        "uiux_functional_spec": _safe_file(root, UIUX_PATH),
    }
    blueprint = load_object(paths["blueprint_baseline"])
    process = load_object(paths["process_task_interface"])
    uiux = load_object(paths["uiux_functional_spec"])
    blueprint_sha = _blueprint_sha(blueprint)
    if blueprint.get("document_type") != "blueprint-baseline":
        raise DeliveryTruthError("blueprint baseline has the wrong document_type")
    if process.get("document_type") != "process-task-interface-model":
        raise DeliveryTruthError("process source has the wrong document_type")
    if uiux.get("document_type") != "uiux-functional-spec":
        raise DeliveryTruthError("UIUX source has the wrong document_type")
    for label, document in (("process", process), ("uiux", uiux)):
        if require_sha(document.get("blueprint_sha256"), f"{label}.blueprint_sha256") != blueprint_sha:
            raise DeliveryTruthError(f"{label} blueprint_sha256 differs from the baseline")
    bindings = {
        label: {
            "path": path.relative_to(root).as_posix(),
            "sha256": digest_bytes(path.read_bytes()),
            "semantic_sha256": digest_value(document),
        }
        for label, path, document in (
            ("blueprint_baseline", paths["blueprint_baseline"], blueprint),
            ("process_task_interface", paths["process_task_interface"], process),
            ("uiux_functional_spec", paths["uiux_functional_spec"], uiux),
        )
    }
    return blueprint, process, uiux, bindings


def _row_identity(task_id: str, page_id: str, scene_id: str, action_id: str) -> str:
    token = hashlib.sha256(f"{task_id}|{page_id}|{scene_id}|{action_id}".encode("utf-8")).hexdigest()[:20]
    return f"RESPONSIBILITY-{token.upper()}"


def compile_denominator(project_root: Path) -> dict[str, Any]:
    blueprint, process, uiux, bindings = load_denominator_sources(project_root)
    blueprint_sha = _blueprint_sha(blueprint)
    semantic = blueprint.get("semantic_model")
    if not isinstance(semantic, dict):
        raise DeliveryTruthError("blueprint.semantic_model must be an object")
    actions = _record_index(semantic.get("actions"), "blueprint.semantic_model.actions")
    acceptances = _record_index(semantic.get("acceptances"), "blueprint.semantic_model.acceptances")
    tasks = _record_index(process.get("tasks"), "process.tasks")
    pages = _record_index(process.get("pages"), "process.pages")
    scenes = _record_index(process.get("scenes"), "process.scenes")
    uiux_pages = _record_index(uiux.get("page_contracts"), "uiux.page_contracts")
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for task_id, task in sorted(tasks.items()):
        page_id = task.get("page_id")
        if not isinstance(page_id, str) or page_id not in pages:
            errors.append(f"{task_id}: missing or unknown page_id {page_id!r}")
            continue
        action_ids = require_id_list(task.get("action_ids"), f"process.tasks[{task_id}].action_ids")
        acceptance_ids = require_id_list(task.get("acceptance_ids"), f"process.tasks[{task_id}].acceptance_ids")
        unknown_actions = sorted(set(action_ids) - set(actions))
        unknown_acceptances = sorted(set(acceptance_ids) - set(acceptances))
        if unknown_actions:
            errors.append(f"{task_id}: unknown action IDs: {', '.join(unknown_actions)}")
        if unknown_acceptances:
            errors.append(f"{task_id}: unknown acceptance IDs: {', '.join(unknown_acceptances)}")
        action_acceptance_pairs = _task_action_acceptance_pairs(task, action_ids, acceptance_ids, errors)
        page_contract = uiux_pages.get(page_id)
        if page_contract is None:
            errors.append(f"{task_id}: page {page_id} has no UIUX page contract")
            continue
        exposed = _uiux_action_ids(page_contract)
        task_kind = str(task.get("kind") or "user")
        not_user_visible = bool(task.get("not_user_visible"))
        if task_kind != "system" and not not_user_visible:
            missing_surfaces = sorted(set(action_ids) - exposed)
            orphan_surfaces = sorted(exposed - set(action_ids))
            if missing_surfaces:
                errors.append(f"{page_id}: unexposed planned actions: {', '.join(missing_surfaces)}")
            if orphan_surfaces:
                errors.append(f"{page_id}: orphan UI actions: {', '.join(orphan_surfaces)}")
        elif not_user_visible and not str(task.get("not_user_visible_reason") or "").strip():
            errors.append(f"{task_id}: not_user_visible requires a reason")
        task_scenes = []
        for scene in scenes.values():
            scene_task_ids = _ids(scene, "task_id", "task_ids", f"scene[{scene['id']}].task_ids")
            scene_acceptance = require_id(scene.get("acceptance_id"), f"scene[{scene['id']}].acceptance_id")
            scene_page_ids = _ids(scene, "page_id", "page_ids", f"scene[{scene['id']}].page_ids")
            if task_id in scene_task_ids and scene_acceptance in acceptance_ids:
                if page_id not in scene_page_ids:
                    errors.append(f"{scene['id']}: page relation does not contain {page_id}")
                    continue
                if not all(str(scene.get(key) or "").strip() for key in ("given", "when", "then")):
                    errors.append(f"{scene['id']}: Given/When/Then is incomplete")
                    continue
                task_scenes.append(scene)
        covered_acceptances = {str(scene["acceptance_id"]) for scene in task_scenes}
        missing_scenes = sorted(set(acceptance_ids) - covered_acceptances)
        if missing_scenes:
            errors.append(f"{task_id}: acceptances without a current scene: {', '.join(missing_scenes)}")
        for scene in sorted(task_scenes, key=lambda item: item["id"]):
            acceptance_id = str(scene["acceptance_id"])
            bound_actions = set(action_acceptance_pairs.get(acceptance_id, set()))
            scene_actions = _scene_action_ids(scene, action_ids, errors)
            if scene_actions:
                bound_actions = bound_actions & scene_actions if bound_actions else scene_actions
            if not bound_actions:
                errors.append(f"{scene['id']}: no explicit action relation for acceptance {acceptance_id}")
            for action_id in sorted(bound_actions):
                if action_id not in actions:
                    continue
                row_id = _row_identity(task_id, page_id, scene["id"], action_id)
                rows.append({
                    "id": row_id,
                    "module_ids": _module_ids(task),
                    "task_ids": [task_id],
                    "page_id": page_id,
                    "scene_id": scene["id"],
                    "action_id": action_id,
                    "acceptance_id": acceptance_id,
                    "scope_state": "current",
                    "source_refs": [
                        f"blueprint:semantic_model.actions[{action_id}]",
                        f"blueprint:semantic_model.acceptances[{acceptance_id}]",
                        f"process:tasks[{task_id}]",
                        f"process:scenes[{scene['id']}]",
                        f"uiux:page_contracts[{page_id}]",
                    ],
                    "candidate_backend_capability_ids": require_id_list(
                        task.get("backend_capability_ids", []),
                        f"process.tasks[{task_id}].backend_capability_ids",
                        allow_empty=True,
                    ),
                })
    tuples = [(row["task_ids"][0], row["page_id"], row["scene_id"], row["action_id"]) for row in rows]
    row_ids = [row["id"] for row in rows]
    if len(tuples) != len(set(tuples)) or len(row_ids) != len(set(row_ids)):
        errors.append("denominator contains duplicate row identity")
    if not rows:
        errors.append("denominator contains no current page action rows")
    if errors:
        raise DeliveryTruthError(sorted(set(errors)))
    rows.sort(key=lambda item: item["id"])
    denominator_sha = digest_value(rows)
    matrix_token = digest_value({"blueprint_sha256": blueprint_sha, "rows": rows})[:20].upper()
    return {
        "schema_version": 3,
        "document_type": "frontend-action-responsibility-matrix",
        "matrix_id": f"ACTION-RESPONSIBILITY-{matrix_token}",
        "matrix_version": "1",
        "blueprint_sha256": blueprint_sha,
        "source_bindings": bindings,
        "denominator_sha256": denominator_sha,
        "rows": rows,
    }


def _default_disposition() -> dict[str, Any]:
    return {
        "kind": "unresolved",
        "accountable_owner": None,
        "reason": None,
        "review_trigger": None,
        "backend_capability_ids": [],
        "local_rule_refs": [],
        "target_condition": None,
        "evidence_refs": [],
    }


def _normalize_disposition(value: Any, row: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(value, dict):
        raise DeliveryTruthError(f"{row['id']}.disposition must be an object")
    result = deepcopy(_default_disposition())
    result.update(deepcopy(value))
    kind = result.get("kind")
    if kind not in DISPOSITION_KINDS:
        raise DeliveryTruthError(f"{row['id']}.disposition.kind is invalid")
    blockers: list[str] = []
    if kind == "unresolved":
        blockers.append(f"{row['id']}: responsibility disposition is unresolved")
        return _default_disposition(), blockers
    for key in ("accountable_owner", "reason", "review_trigger"):
        require_text(result, key, f"{row['id']}.disposition")
    result["backend_capability_ids"] = require_id_list(
        result.get("backend_capability_ids", []),
        f"{row['id']}.disposition.backend_capability_ids",
        allow_empty=kind != "backend-api",
    )
    result["local_rule_refs"] = require_id_list(
        result.get("local_rule_refs", []),
        f"{row['id']}.disposition.local_rule_refs",
        allow_empty=True,
    )
    result["evidence_refs"] = require_id_list(
        result.get("evidence_refs", []),
        f"{row['id']}.disposition.evidence_refs",
    )
    if kind == "backend-api":
        if result["local_rule_refs"] or result.get("target_condition") not in (None, ""):
            raise DeliveryTruthError(f"{row['id']}: backend-api cannot carry local rules or a target condition")
        candidate = set(row.get("candidate_backend_capability_ids", []))
        if candidate and not set(result["backend_capability_ids"]).issubset(candidate):
            raise DeliveryTruthError(f"{row['id']}: backend capability is outside the planned task scope")
    elif kind == "frontend-local":
        if result["backend_capability_ids"]:
            raise DeliveryTruthError(f"{row['id']}: frontend-local cannot bind backend capability")
        if not result["local_rule_refs"]:
            raise DeliveryTruthError(f"{row['id']}: frontend-local requires approved local_rule_refs")
        if result.get("target_condition") not in (None, ""):
            raise DeliveryTruthError(f"{row['id']}: frontend-local cannot carry target_condition")
    elif kind == "not-applicable":
        if result["backend_capability_ids"] or result["local_rule_refs"]:
            raise DeliveryTruthError(f"{row['id']}: not-applicable cannot bind implementation capability/rules")
        if result.get("target_condition") not in (None, ""):
            raise DeliveryTruthError(f"{row['id']}: not-applicable cannot carry target_condition")
    elif kind == "deferred":
        if result["backend_capability_ids"] or result["local_rule_refs"]:
            raise DeliveryTruthError(f"{row['id']}: deferred cannot bind current implementation capability/rules")
        require_text(result, "target_condition", f"{row['id']}.disposition")
    return result, blockers


def reconcile_matrix(project_root: Path, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    denominator = compile_denominator(project_root)
    previous = {}
    retired: list[str] = []
    if existing is not None:
        if existing.get("document_type") != "frontend-action-responsibility-matrix":
            raise DeliveryTruthError("existing matrix has the wrong document_type")
        previous = {
            require_id(row.get("id"), "existing.rows[].id"): row
            for row in require_records(existing.get("rows"), "existing.rows")
        }
    rows: list[dict[str, Any]] = []
    blockers: list[str] = []
    for row in denominator["rows"]:
        merged = deepcopy(row)
        disposition = (previous.get(row["id"]) or {}).get("disposition", _default_disposition())
        normalized, item_blockers = _normalize_disposition(disposition, row)
        merged["disposition"] = normalized
        rows.append(merged)
        blockers.extend(item_blockers)
    retired = sorted(set(previous) - {row["id"] for row in rows})
    counts = {kind.replace("-", "_"): 0 for kind in DISPOSITION_KINDS}
    for row in rows:
        counts[row["disposition"]["kind"].replace("-", "_")] += 1
    total = len(rows)
    unresolved = counts["unresolved"]
    coverage = {
        "total": total,
        "resolved": total - unresolved,
        "unresolved": unresolved,
        "backend_api": counts["backend_api"],
        "frontend_local": counts["frontend_local"],
        "not_applicable": counts["not_applicable"],
        "deferred": counts["deferred"],
        "state": "complete" if total > 0 and unresolved == 0 and not blockers else "blocked",
    }
    result = {
        **denominator,
        "rows": rows,
        "coverage": coverage,
        "retired_responsibility_ids": retired,
        "blockers": sorted(set(blockers)),
    }
    result["matrix_semantic_sha256"] = digest_value({
        key: value for key, value in result.items() if key != "matrix_semantic_sha256"
    })
    return result


def validate_matrix_document(project_root: Path, document: dict[str, Any], *, require_complete: bool = True) -> dict[str, Any]:
    persisted = reconcile_matrix(project_root, document)
    if document != persisted:
        declared_rows = {row.get("id"): row for row in document.get("rows", []) if isinstance(row, dict)}
        current_rows = {row["id"]: row for row in persisted["rows"]}
        missing = sorted(set(current_rows) - set(declared_rows))
        extra = sorted(set(declared_rows) - set(current_rows))
        details = []
        if missing:
            details.append("missing=" + ",".join(missing))
        if extra:
            details.append("orphan=" + ",".join(extra))
        raise DeliveryTruthError("persisted responsibility matrix is stale or non-canonical" + (": " + "; ".join(details) if details else ""))
    if require_complete and persisted["coverage"]["state"] != "complete":
        raise DeliveryTruthError(persisted.get("blockers") or ["responsibility coverage is incomplete"])
    return persisted


def load_current_matrix(project_root: Path, *, require_complete: bool = True) -> tuple[Path, dict[str, Any]]:
    path = _safe_file(project_root.resolve(), MATRIX_PATH)
    document = load_object(path)
    normalized = validate_matrix_document(project_root.resolve(), document, require_complete=require_complete)
    if path.read_bytes() != pretty_bytes(normalized):
        raise DeliveryTruthError("persisted responsibility matrix bytes are not canonical")
    return path, normalized


def apply_disposition_patch(matrix: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    responsibility_id = require_id(patch.get("responsibility_id"), "patch.responsibility_id")
    matches = [row for row in matrix.get("rows", []) if row.get("id") == responsibility_id]
    if len(matches) != 1:
        raise DeliveryTruthError(f"patch references unknown responsibility: {responsibility_id}")
    matches[0]["disposition"] = deepcopy(patch.get("disposition"))
    return matrix


def validate_handoff_responsibility_bindings(
    matrix: dict[str, Any], features: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    rows = {row["id"]: row for row in matrix["rows"]}
    expected = {
        row_id for row_id, row in rows.items()
        if row.get("scope_state") == "current" and row.get("disposition", {}).get("kind") == "backend-api"
    }
    seen: dict[str, str] = {}
    blockers: list[dict[str, str]] = []
    for feature in features:
        operations = {item["id"] for item in feature["transport"]["operations"]}
        capability_id = feature["capability"]["id"]
        bindings = require_records(
            feature.get("responsibility_bindings", []),
            f"feature[{feature['feature_id']}].responsibility_bindings",
            allow_empty=True,
        )
        normalized: list[dict[str, Any]] = []
        for binding in bindings:
            location = f"feature[{feature['feature_id']}].responsibility_bindings[{binding['id']}]"
            responsibility_id = require_id(binding.get("responsibility_id"), f"{location}.responsibility_id")
            row = rows.get(responsibility_id)
            if row is None:
                raise DeliveryTruthError(f"{location} references an unknown responsibility")
            if row["disposition"]["kind"] != "backend-api":
                raise DeliveryTruthError(f"{location} references a non-backend responsibility")
            if responsibility_id in seen:
                raise DeliveryTruthError(
                    f"{responsibility_id} is claimed by both {seen[responsibility_id]} and {feature['feature_id']}"
                )
            action_id = require_id(binding.get("action_id"), f"{location}.action_id")
            bound_capability = require_id(binding.get("capability_id"), f"{location}.capability_id")
            operation_ids = require_id_list(binding.get("operation_ids"), f"{location}.operation_ids")
            if action_id != row["action_id"]:
                raise DeliveryTruthError(f"{location}.action_id differs from the responsibility row")
            if bound_capability != capability_id or capability_id not in row["disposition"]["backend_capability_ids"]:
                raise DeliveryTruthError(f"{location}.capability_id differs from matrix/feature capability")
            unknown_operations = sorted(set(operation_ids) - operations)
            if unknown_operations:
                raise DeliveryTruthError(f"{location} references unknown operations: {', '.join(unknown_operations)}")
            normalized.append({
                **deepcopy(binding),
                "responsibility_id": responsibility_id,
                "action_id": action_id,
                "capability_id": bound_capability,
                "operation_ids": operation_ids,
            })
            seen[responsibility_id] = feature["feature_id"]
        feature["responsibility_bindings"] = sorted(normalized, key=lambda item: item["id"])
    missing = sorted(expected - set(seen))
    orphan = sorted(set(seen) - expected)
    for responsibility_id in missing:
        blockers.append({
            "code": "MISSING-BACKEND-RESPONSIBILITY",
            "feature_id": "",
            "message": f"{responsibility_id} has no frontend-to-backend handoff binding",
        })
    for responsibility_id in orphan:
        blockers.append({
            "code": "ORPHAN-HANDOFF-RESPONSIBILITY",
            "feature_id": seen[responsibility_id],
            "message": f"{responsibility_id} is outside the current backend responsibility denominator",
        })
    binding = {
        "matrix_id": matrix["matrix_id"],
        "matrix_version": matrix["matrix_version"],
        "matrix_semantic_sha256": matrix["matrix_semantic_sha256"],
        "denominator_sha256": matrix["denominator_sha256"],
        "responsibility_ids": sorted(expected),
    }
    return binding, blockers


def validate_active_decisions(document: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    decisions = require_records(
        document.get("decisions", []), "engineering_decisions.decisions", allow_empty=True
    )
    by_id = {require_id(item.get("id"), "engineering_decisions.decisions[].id"): item for item in decisions}
    if len(by_id) != len(decisions):
        raise DeliveryTruthError("engineering decisions contain duplicate IDs")
    active: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    active_keys: dict[tuple[str, str], str] = {}
    for decision_id, item in sorted(by_id.items()):
        dimension = item.get("decision_dimension")
        if not isinstance(dimension, str) or not dimension.strip():
            raise DeliveryTruthError(
                f"MIGRATION_REQUIRED: {decision_id} has no decision_dimension"
            )
        scopes = require_id_list(
            item.get("scope_ids"), f"engineering_decisions[{decision_id}].scope_ids"
        )
        status = item.get("status")
        superseded_by = item.get("superseded_by")
        if status == "superseded":
            target = require_id(
                superseded_by, f"engineering_decisions[{decision_id}].superseded_by"
            )
            if target not in by_id:
                raise DeliveryTruthError(f"{decision_id} superseded_by references unknown {target}")
            history.append(deepcopy(item))
            continue
        if superseded_by not in (None, ""):
            raise DeliveryTruthError(f"active decision {decision_id} cannot carry superseded_by")
        for scope_id in scopes:
            key = (dimension.strip(), scope_id)
            if key in active_keys:
                raise DeliveryTruthError(
                    f"conflicting active decisions for {dimension.strip()} / {scope_id}: "
                    f"{active_keys[key]}, {decision_id}"
                )
            active_keys[key] = decision_id
        active.append(deepcopy(item))
    for origin in history:
        seen = {origin["id"]}
        current = origin
        while current.get("status") == "superseded":
            target_id = current["superseded_by"]
            if target_id in seen:
                raise DeliveryTruthError(f"decision supersession cycle contains {target_id}")
            seen.add(target_id)
            current = by_id[target_id]
    return active, history


def _source_binding(root: Path, relative: str) -> tuple[dict[str, Any], dict[str, Any]]:
    path = _safe_file(root, relative)
    document = load_object(path)
    return document, {
        "path": relative,
        "sha256": digest_bytes(path.read_bytes()),
        "semantic_sha256": digest_value(document),
    }


def _load_optional_factsource(root: Path, name: str) -> dict[str, Any] | None:
    """Load a 10_planned factsource if it exists; return None otherwise."""
    path = root / "outputs" / "frontend" / "10_planned" / name
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return document if isinstance(document, dict) else None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def _derive_ai_predevelopment_output(root: Path) -> dict[str, Any]:
    """Derive the 11-item AI pre-development output checklist (log-20260730-3 §3344).

    Reads the governance factsources produced by compile_frontend_governance_
    factsources.py + compile_frontend_page_composition.py + compile_frontend_
    api_requirements.py and derives what it can. Human-decision fields
    (planned_file_changes / creates_new_class / blocking_items) are left as
    explicit TODO placeholders so the AI must fill them before P2.
    """
    selection = _load_optional_factsource(root, "component-selection-register.yaml")
    state_ownership = _load_optional_factsource(root, "state-ownership-matrix.yaml")
    vendor_adapters = _load_optional_factsource(root, "vendor-adapter-registry.yaml")
    api_requirements = _load_optional_factsource(root, "api-requirement-registry.yaml")
    screen_blueprints_dir = root / "outputs" / "frontend" / "10_planned" / "screen-blueprints"
    page_templates: list[str] = []
    if screen_blueprints_dir.is_dir():
        for sb_path in sorted(screen_blueprints_dir.glob("*.yaml")):
            try:
                sb = json.loads(sb_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            if isinstance(sb, dict):
                page = sb.get("page")
                if isinstance(page, dict):
                    template = page.get("template")
                    template_id = template.get("id") if isinstance(template, dict) else None
                    if isinstance(template_id, str) and not template_id.startswith("TODO:"):
                        page_templates.append(template_id)
    components_used: list[str] = []
    component_gaps: list[str] = []
    if isinstance(selection, dict):
        for entry in selection.get("component_selections") or []:
            if isinstance(entry, dict) and entry.get("status") == "APPROVED":
                cap = entry.get("capability_id") or entry.get("id")
                if isinstance(cap, str):
                    components_used.append(cap)
        for gap in selection.get("component_gaps") or []:
            if isinstance(gap, dict):
                gap_id = gap.get("gap_id") or gap.get("requested_semantic")
                if isinstance(gap_id, str):
                    component_gaps.append(gap_id)
    state_ids: list[str] = []
    state_owners: list[str] = []
    if isinstance(state_ownership, dict):
        for state in state_ownership.get("states") or []:
            if isinstance(state, dict):
                sid = state.get("state_id")
                if isinstance(sid, str):
                    state_ids.append(sid)
                owner = state.get("owner")
                if isinstance(owner, str) and owner not in state_owners:
                    state_owners.append(owner)
    api_calls: list[str] = []
    if isinstance(api_requirements, dict):
        for req in api_requirements.get("requirements") or []:
            if isinstance(req, dict):
                rid = req.get("id")
                if isinstance(rid, str):
                    api_calls.append(rid)
    uses_vendor = bool(
        isinstance(vendor_adapters, dict)
        and isinstance(vendor_adapters.get("libraries"), list)
        and vendor_adapters["libraries"]
    )
    return {
        "business_domain": "TODO: 声明本次功能所属业务域",
        "page_templates": sorted(set(page_templates)),
        "components_used": sorted(set(components_used)),
        "states_needed": sorted(set(state_ids)),
        "state_owners": sorted(set(state_owners)),
        "api_calls": sorted(set(api_calls)),
        "uses_vendor_components": uses_vendor,
        "planned_file_changes": ["TODO: 列出计划修改的文件"],
        "creates_new_class": "TODO: 声明是否创建新 class",
        "component_gaps_found": sorted(set(component_gaps)),
        "blocking_items": ["TODO: 声明是否存在阻断项"],
    }


UNASSESSED_READINESS_RECOVERY = (
    "python <pomaster>/components/what-frontend-coding-should-do/scripts/compile_frontend_readiness.py "
    "--project-root . --confirm"
)


def _derive_readiness_dimensions(root: Path, blueprint_sha: str) -> list[dict[str, Any]]:
    """Derive the 10-dimension readiness matrix.

    If an authoritative ``predevelopment-consistency-report.yaml`` exists, its
    dimensions are used verbatim. Otherwise the dimensions are derived on a
    best-effort basis from the core 10_planned artifacts that are always loaded
    by ``build_predevelopment_confirmation`` (process, decisions, uiux, plan).
    P3-5 (PM-GATE-03): the dimensions the core artifacts cannot judge
    (component, state, data & API, runtime, quality) and a delivery without
    slices are ``UNASSESSED`` -- never a default ``APPROVED`` -- with the command
    that produces the authoritative report.  Owner ruling O8: UNASSESSED is a
    visible warning in the confirmation and does not block P2 by itself; only an
    authoritative report blocks on non-APPROVED dimensions.
    """
    report = _load_optional_factsource(root, "predevelopment-consistency-report.yaml")
    if isinstance(report, dict) and report.get("document_type") == "predevelopment-consistency-report":
        dimensions = report.get("dimensions")
        if isinstance(dimensions, list):
            return [dict(dim) for dim in dimensions if isinstance(dim, dict)]

    # Load the four core artifacts that are always present.
    process = _load_optional_factsource(root, "02_process-task-interface.yaml")
    decisions = _load_optional_factsource(root, "05_engineering-decisions.yaml")
    uiux = _load_optional_factsource(root, "08_uiux-functional-spec.yaml")
    plan = _load_optional_factsource(root, "09_implementation-plan.yaml")

    def _status_from_core() -> str:
        # scope
        tasks = process.get("tasks") or [] if isinstance(process, dict) else []
        pages = process.get("pages") or [] if isinstance(process, dict) else []
        scenes = process.get("scenes") or [] if isinstance(process, dict) else []
        scope_status = "APPROVED" if (tasks and pages and scenes) else "BLOCKED"
        # decision
        decisions_list = decisions.get("decisions") or [] if isinstance(decisions, dict) else []
        if any(d.get("status") == "BLOCKED" for d in decisions_list if isinstance(d, dict)):
            decision_status = "BLOCKED"
        elif any(d.get("status") == "proposed" for d in decisions_list if isinstance(d, dict)):
            decision_status = "PROPOSED"
        else:
            decision_status = "APPROVED"
        # screen
        contracts = uiux.get("page_contracts") or [] if isinstance(uiux, dict) else []
        screen_status = "APPROVED" if contracts else "BLOCKED"
        # delivery
        slices = plan.get("slices") or [] if isinstance(plan, dict) else []
        if any(s.get("status") == "blocked" for s in slices if isinstance(s, dict)):
            delivery_status = "BLOCKED"
        else:
            delivery_status = "APPROVED" if slices else "UNASSESSED"
        return scope_status, decision_status, screen_status, delivery_status

    scope_status, decision_status, screen_status, delivery_status = _status_from_core()
    dimensions = [
        {"id": "scope", "name": "Scope", "status": scope_status, "readiness_state": scope_status, "description": "Scope denominator covered by process-task-interface", "evidence_refs": [], "blockers": []},
        {"id": "decision", "name": "Decision", "status": decision_status, "readiness_state": decision_status, "description": "Decision closure from engineering-decisions", "evidence_refs": [], "blockers": []},
        {"id": "screen", "name": "Screen", "status": screen_status, "readiness_state": screen_status, "description": "Screen/scene registry from uiux-functional-spec", "evidence_refs": [], "blockers": []},
        *(
            {
                "id": identity, "name": name, "status": "UNASSESSED", "readiness_state": "UNASSESSED",
                "description": f"{description} (UNASSESSED: no predevelopment-consistency-report)",
                "evidence_refs": [], "blockers": [UNASSESSED_READINESS_RECOVERY],
            }
            for identity, name, description in (
                ("component", "Component", "Component readiness from component-selection-register"),
                ("state", "State", "State ownership from state-ownership-matrix"),
                ("data_api", "Data & API", "Data & API readiness from api-requirement-registry"),
                ("runtime", "Runtime", "Runtime capability envelope"),
                ("quality", "Quality", "Quality/test fixture plan"),
            )
        ),
        {"id": "delivery", "name": "Delivery", "status": delivery_status, "readiness_state": delivery_status, "description": "Delivery readiness from implementation-plan", "evidence_refs": [], "blockers": [UNASSESSED_READINESS_RECOVERY] if delivery_status == "UNASSESSED" else []},
    ]
    statuses = [d["status"] for d in dimensions]
    order = ["UNASSESSED", "BLOCKED", "SUPERSEDED", "DEPRECATED", "CONDITIONAL", "POC_REQUIRED", "DRAFT", "PROPOSED", "REVIEW_READY", "APPROVED"]
    worst_index = len(order) - 1
    for status in statuses:
        if status in order:
            worst_index = min(worst_index, order.index(status))
    worst = order[worst_index]
    dimensions.append({
        "id": "consistency",
        "name": "Consistency",
        "status": worst,
        "readiness_state": worst,
        "description": "Self-consistency of the other nine readiness dimensions",
        "evidence_refs": [],
        "blockers": [],
    })
    return dimensions
CONFIRMATION_SEMANTIC_KEYS = (
    "blueprint_sha256",
    "source_bindings",
    "pages",
    "responsibilities",
    "copy_samples",
    "unimplemented_or_deferred",
    "active_decisions",
    "superseded_decisions",
    "ai_predevelopment_output",
    "readiness_dimensions",
)
CONFIRMATION_AUTHORIZATION_PROFILE = "frontend-p2-confirmation"
CONFIRMATION_AUTHORIZATION_VERSION = 2
P2_RECEIPT_SCHEMA_VERSION = 4


def confirmation_authorization_sha256(document: dict[str, Any]) -> str:
    """P2-6 (PM-GATE-02): fingerprint of the authorization part of a confirmation.

    Progress data -- unimplemented slices, readiness dimensions, the
    implementation-plan binding, and raw byte digests -- is excluded, so marking
    a slice implemented keeps P2 current while a scope, responsibility,
    decision, page, or copy change still makes it stale.
    """
    view = {key: deepcopy(document.get(key)) for key in CONFIRMATION_SEMANTIC_KEYS}
    view["unimplemented_or_deferred"] = [
        item for item in document.get("unimplemented_or_deferred") or []
        if isinstance(item, dict) and "responsibility_id" in item
    ]
    return semantic_fingerprint(
        CONFIRMATION_AUTHORIZATION_PROFILE, view, version=CONFIRMATION_AUTHORIZATION_VERSION
    )


def build_predevelopment_confirmation(project_root: Path) -> dict[str, Any]:
    root = project_root.resolve()
    baseline, baseline_binding = _source_binding(root, BLUEPRINT_PATH)
    process, process_binding = _source_binding(root, PROCESS_PATH)
    uiux, uiux_binding = _source_binding(root, UIUX_PATH)
    decisions, decisions_binding = _source_binding(
        root, "outputs/frontend/10_planned/05_engineering-decisions.yaml"
    )
    plan, plan_binding = _source_binding(
        root, "outputs/frontend/10_planned/09_implementation-plan.yaml"
    )
    matrix_path, matrix = load_current_matrix(root, require_complete=True)
    active_decisions, superseded_decisions = validate_active_decisions(decisions)
    pages = require_records(process.get("pages"), "process.pages")
    tasks = require_records(process.get("tasks"), "process.tasks")
    scenes = require_records(process.get("scenes"), "process.scenes")
    uiux_pages = {item["id"]: item for item in require_records(uiux.get("page_contracts"), "uiux.page_contracts")}
    rows = require_records(matrix.get("rows"), "matrix.rows")
    task_by_page: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        task_by_page.setdefault(str(task.get("page_id")), []).append(task)
    page_summaries: list[dict[str, Any]] = []
    copy_samples: list[dict[str, str]] = []
    for page in pages:
        page_id = require_id(page.get("id"), "process.pages[].id")
        related_tasks = sorted(task_by_page.get(page_id, []), key=lambda item: item["id"])
        page_scenes = sorted(
            [item for item in scenes if item.get("page_id") == page_id or page_id in item.get("page_ids", [])],
            key=lambda item: item["id"],
        )
        contract = uiux_pages.get(page_id, {})
        page_summaries.append({
            "page_id": page_id,
            "task_ids": sorted(item["id"] for item in related_tasks),
            "scene_ids": sorted(item["id"] for item in page_scenes),
            "action_ids": sorted({value for item in related_tasks for value in item.get("action_ids", [])}),
            "acceptance_ids": sorted({value for item in related_tasks for value in item.get("acceptance_ids", [])}),
            "visual_shell": deepcopy(contract.get("visual_hierarchy", {})),
            "platform_scope": deepcopy(contract.get("platform_constraints", {})),
        })
        for key in ("primary_actions", "dangerous_actions", "recovery", "empty_states"):
            section = contract.get(key)
            value = section.get("value") if isinstance(section, dict) else section
            if value not in (None, [], {}, ""):
                copy_samples.append({
                    "id": f"COPY-{digest_value([page_id, key, value])[:20].upper()}",
                    "page_id": page_id,
                    "surface": key,
                    "sample": json.dumps(value, ensure_ascii=False, sort_keys=True),
                })
    deferred = [
        {"responsibility_id": row["id"], "action_id": row["action_id"], **deepcopy(row["disposition"])}
        for row in rows if row["disposition"]["kind"] == "deferred"
    ]
    unimplemented = [
        deepcopy(item) for item in require_records(plan.get("slices"), "plan.slices", allow_empty=True)
        if item.get("status") not in {"implemented", "verified", "complete"}
    ]
    bindings = {
        "blueprint": baseline_binding,
        "process": process_binding,
        "uiux": uiux_binding,
        "engineering_decisions": decisions_binding,
        "implementation_plan": plan_binding,
        "responsibility_matrix": {
            "path": MATRIX_PATH,
            "sha256": digest_bytes(matrix_path.read_bytes()),
            "semantic_sha256": matrix["matrix_semantic_sha256"],
        },
    }
    semantic = {
        "blueprint_sha256": _blueprint_sha(baseline),
        "source_bindings": bindings,
        "pages": page_summaries,
        "responsibilities": rows,
        "copy_samples": sorted(copy_samples, key=lambda item: item["id"]),
        "unimplemented_or_deferred": [*unimplemented, *deferred],
        "active_decisions": active_decisions,
        "superseded_decisions": superseded_decisions,
        "ai_predevelopment_output": _derive_ai_predevelopment_output(root),
        "readiness_dimensions": _derive_readiness_dimensions(root, _blueprint_sha(baseline)),
    }
    # Fail-closed: when an authoritative predevelopment-consistency-report exists,
    # every readiness dimension must be APPROVED or implementation is blocked.
    authoritative_report = _load_optional_factsource(root, "predevelopment-consistency-report.yaml")
    if isinstance(authoritative_report, dict) and authoritative_report.get("document_type") == "predevelopment-consistency-report":
        non_approved = [
            dim for dim in semantic["readiness_dimensions"]
            if dim.get("status") != "APPROVED"
        ]
        if non_approved:
            report_dims_by_id = {
                d.get("id"): d
                for d in authoritative_report.get("dimensions", [])
                if isinstance(d, dict)
            }
            messages: list[str] = []
            structured_blockers: list[dict[str, Any]] = []
            for dim in non_approved:
                dim_id = dim.get("id", "unknown")
                hint = _APPROVER_HINT.get(dim_id, {})
                report_dim = report_dims_by_id.get(dim_id) if isinstance(report_dims_by_id.get(dim_id), dict) else {}
                dim_blockers = [
                    str(b) for b in (report_dim or {}).get("blockers", [])
                    if b is not None
                ]
                evidence_refs = [
                    str(e) for e in (report_dim or {}).get("evidence_refs", [])
                    if e is not None
                ]
                if not dim_blockers:
                    dim_blockers = [f"{dim.get('name', dim_id)} readiness is {dim.get('status')}"]
                action = hint.get("action") or f"attest {dim_id} via governance owner"
                message = (
                    f"{dim_id}: {dim.get('status')} - "
                    f"{dim.get('name', dim_id)} is not APPROVED; action: {action}"
                )
                if evidence_refs:
                    message += f"; evidence: {', '.join(evidence_refs)}"
                messages.append(message)
                structured_blockers.append({
                    "code": "FRONTEND_IMPLEMENTATION_BLOCKED",
                    "dimension": dim_id,
                    "status": dim.get("status"),
                    "name": dim.get("name", dim_id),
                    "message": message,
                    "action": action,
                    "producer": hint.get("producer"),
                    "approver": hint.get("approver"),
                    "factsource": hint.get("factsource"),
                    "evidence_refs": evidence_refs,
                    "blockers": dim_blockers,
                })
            raise DeliveryTruthError(
                messages,
                code="FRONTEND_IMPLEMENTATION_BLOCKED",
                blockers=structured_blockers,
            )
    semantic_sha = digest_value(semantic)
    return {
        "schema_version": 3,
        "document_type": "frontend-predevelopment-confirmation",
        "confirmation_id": f"PREDEV-CONFIRMATION-{semantic_sha[:20].upper()}",
        "confirmation_version": "1",
        **semantic,
        "fine_grained_scope": {
            "page_ids": sorted(item["page_id"] for item in page_summaries),
            "scene_ids": sorted({value for item in page_summaries for value in item["scene_ids"]}),
            "action_ids": sorted({row["action_id"] for row in rows}),
            "acceptance_ids": sorted({row["acceptance_id"] for row in rows}),
            "capability_ids": sorted({
                value for row in rows for value in row["disposition"].get("backend_capability_ids", [])
            }),
            "responsibility_ids": sorted(row["id"] for row in rows),
            "module_ids": sorted({value for row in rows for value in row.get("module_ids", [])}),
        },
        "semantic_sha256": semantic_sha,
    }


def render_predevelopment_confirmation(document: dict[str, Any]) -> bytes:
    lines = [
        "<!-- POMASTER-GENERATED: FRONTEND-PREDEVELOPMENT-CONFIRMATION-V3; DO NOT EDIT -->",
        "# 前端开发前确认摘要",
        "",
        f"- 确认 ID：`{document['confirmation_id']}`",
        f"- 版本：`{document['confirmation_version']}`",
        f"- 语义 SHA-256：`{document['semantic_sha256']}`",
        "",
        "## 本版本页面与核心动作",
        "",
    ]
    for page in document["pages"]:
        lines.append(
            f"- `{page['page_id']}`：动作 {', '.join(f'`{item}`' for item in page['action_ids']) or '无'}；"
            f"场景 {', '.join(f'`{item}`' for item in page['scene_ids']) or '无'}"
        )
    lines.extend(["", "## 视觉壳层与平台范围", ""])
    for page in document["pages"]:
        lines.append(
            f"- `{page['page_id']}`：视觉 `{json.dumps(page['visual_shell'], ensure_ascii=False, sort_keys=True)}`；"
            f"平台 `{json.dumps(page['platform_scope'], ensure_ascii=False, sort_keys=True)}`"
        )
    lines.extend(["", "## 可见文案样例", ""])
    lines.extend(
        f"- `{item['id']}` / `{item['page_id']}` / {item['surface']}：{item['sample']}"
        for item in document["copy_samples"]
    )
    if not document["copy_samples"]:
        lines.append("- 当前没有可提取的静态文案样例，开发前必须由内容真实性地图补齐。")
    lines.extend(["", "## 责任矩阵", ""])
    lines.extend(
        f"- `{row['id']}`：`{row['page_id']}` / `{row['action_id']}` → `{row['disposition']['kind']}`"
        for row in document["responsibilities"]
    )
    lines.extend(["", "## 准备度状态矩阵 (10 维)", ""])
    for dim in document.get("readiness_dimensions", []):
        lines.append(f"- `{dim['id']}` / {dim['name']}：`{dim['status']}`")
    unassessed = [dim["id"] for dim in document.get("readiness_dimensions", []) if dim.get("status") == "UNASSESSED"]
    if unassessed:
        lines.append(
            "- ⚠ 未评估（UNASSESSED，告警不阻断 P2）：" + "、".join(f"`{item}`" for item in unassessed)
            + f"；生成权威准备度报告：`{UNASSESSED_READINESS_RECOVERY}`"
        )
    lines.extend(["", "## 未实现、延期与 Frontend/AI 建议", ""])
    lines.extend(
        f"- `{item.get('id') or item.get('responsibility_id')}`：{item.get('status') or item.get('kind')}"
        for item in document["unimplemented_or_deferred"]
    )
    lines.extend(
        f"- 建议 `{item['id']}`：{item.get('decision')}"
        for item in document["active_decisions"] if item.get("status") == "proposed"
    )
    lines.extend(["", "> 只有对本机器合同精确 bytes 的 P2 授权才允许进入开发。", ""])
    return "\n".join(lines).encode("utf-8")


def load_current_confirmation(
    project_root: Path, *, authorization_only: bool = False
) -> tuple[Path, dict[str, Any], Path, bytes]:
    root = project_root.resolve()
    path = _safe_file(root, CONFIRMATION_PATH)
    markdown_path = _safe_file(root, CONFIRMATION_MARKDOWN_PATH)
    value = load_object(path)
    expected = build_predevelopment_confirmation(root)
    if authorization_only:
        # Only the authorization part must be current; the persisted document
        # must still be canonical and internally consistent with its Markdown.
        # The confirmation document shape is unchanged (schema 3); the
        # authorization fingerprint is derived, so existing confirmations and
        # schema 3 receipts keep verifying exactly as before.
        if path.read_bytes() != pretty_bytes(value) or value.get("semantic_sha256") != digest_value(
            {key: value.get(key) for key in CONFIRMATION_SEMANTIC_KEYS}
        ):
            raise DeliveryTruthError("persisted predevelopment confirmation is non-canonical or self-inconsistent")
        if confirmation_authorization_sha256(value) != confirmation_authorization_sha256(expected):
            raise DeliveryTruthError("persisted predevelopment confirmation authorization is stale")
        markdown = render_predevelopment_confirmation(value)
        if markdown_path.read_bytes() != markdown:
            raise DeliveryTruthError("persisted predevelopment confirmation Markdown is stale")
        return path, value, markdown_path, markdown
    if value != expected or path.read_bytes() != pretty_bytes(expected):
        raise DeliveryTruthError("persisted predevelopment confirmation is stale or non-canonical")
    markdown = render_predevelopment_confirmation(expected)
    if markdown_path.read_bytes() != markdown:
        raise DeliveryTruthError("persisted predevelopment confirmation Markdown is stale")
    return path, expected, markdown_path, markdown


def _build_p2_receipt_v1(
    project_root: Path, *, task_id: str, actor: str, authorized_at: str,
    expires_at: str, hard_spec_context: dict[str, Any],
    backend_attestation: dict[str, Any] | None,
) -> dict[str, Any]:
    """Schema 3 builder (legacy, permanent): binds the exact confirmation bytes."""
    confirmation_path, confirmation, markdown_path, markdown = load_current_confirmation(project_root)
    matrix_path, matrix = load_current_matrix(project_root, require_complete=True)
    scope = confirmation["fine_grained_scope"]
    return {
        "schema_version": 3,
        "document_type": "frontend-p2-authorization-receipt",
        "task_id": task_id,
        "actor": actor,
        "authorized_at": authorized_at,
        "expires_at": expires_at,
        "confirmation_binding": {
            "path": CONFIRMATION_PATH,
            "id": confirmation["confirmation_id"],
            "version": confirmation["confirmation_version"],
            "semantic_sha256": confirmation["semantic_sha256"],
            "artifact_sha256": digest_bytes(confirmation_path.read_bytes()),
            "markdown_path": CONFIRMATION_MARKDOWN_PATH,
            "markdown_sha256": digest_bytes(markdown),
        },
        "responsibility_binding": {
            "path": MATRIX_PATH,
            "matrix_id": matrix["matrix_id"],
            "matrix_version": matrix["matrix_version"],
            "matrix_semantic_sha256": matrix["matrix_semantic_sha256"],
            "denominator_sha256": matrix["denominator_sha256"],
            "artifact_sha256": digest_bytes(matrix_path.read_bytes()),
        },
        "fine_grained_scope": deepcopy(scope),
        "hard_spec_context": deepcopy(hard_spec_context),
        "backend_proposal_attestation": deepcopy(backend_attestation),
        "authorization_semantic_sha256": digest_value({
            "task_id": task_id,
            "confirmation": confirmation["semantic_sha256"],
            "matrix": matrix["matrix_semantic_sha256"],
            "scope": scope,
            "hard_spec_context": hard_spec_context,
            "backend_attestation": backend_attestation,
        }),
    }


def _build_p2_receipt_v2(
    project_root: Path, *, task_id: str, actor: str, authorized_at: str,
    expires_at: str, hard_spec_context: dict[str, Any],
    backend_attestation: dict[str, Any] | None,
) -> dict[str, Any]:
    """Schema 4 builder (P2-6): binds the confirmation authorization fingerprint.

    Raw confirmation/Markdown/matrix bytes and the progress-bearing confirmation
    identity move to ``advisory_bindings``: recorded for audit, never compared.
    """
    confirmation_path, confirmation, markdown_path, markdown = load_current_confirmation(
        project_root, authorization_only=True
    )
    matrix_path, matrix = load_current_matrix(project_root, require_complete=True)
    scope = confirmation["fine_grained_scope"]
    authorization_sha = confirmation_authorization_sha256(confirmation)
    return {
        "schema_version": P2_RECEIPT_SCHEMA_VERSION,
        "document_type": "frontend-p2-authorization-receipt",
        "task_id": task_id,
        "actor": actor,
        "authorized_at": authorized_at,
        "expires_at": expires_at,
        "confirmation_binding": {
            "path": CONFIRMATION_PATH,
            "authorization_sha256": authorization_sha,
            "authorization_profile": f"{CONFIRMATION_AUTHORIZATION_PROFILE}/{CONFIRMATION_AUTHORIZATION_VERSION}",
        },
        "responsibility_binding": {
            "path": MATRIX_PATH,
            "matrix_id": matrix["matrix_id"],
            "matrix_version": matrix["matrix_version"],
            "matrix_semantic_sha256": matrix["matrix_semantic_sha256"],
            "denominator_sha256": matrix["denominator_sha256"],
        },
        "advisory_bindings": {
            "confirmation_id": confirmation["confirmation_id"],
            "confirmation_version": confirmation["confirmation_version"],
            "confirmation_semantic_sha256": confirmation["semantic_sha256"],
            "confirmation_artifact_sha256": digest_bytes(confirmation_path.read_bytes()),
            "markdown_path": CONFIRMATION_MARKDOWN_PATH,
            "markdown_sha256": digest_bytes(markdown),
            "matrix_artifact_sha256": digest_bytes(matrix_path.read_bytes()),
        },
        "fine_grained_scope": deepcopy(scope),
        "hard_spec_context": deepcopy(hard_spec_context),
        "backend_proposal_attestation": deepcopy(backend_attestation),
        "authorization_semantic_sha256": digest_value({
            "task_id": task_id,
            "confirmation_authorization": authorization_sha,
            "matrix": matrix["matrix_semantic_sha256"],
            "scope": scope,
            "hard_spec_context": hard_spec_context,
            "backend_attestation": backend_attestation,
        }),
    }


def build_p2_authorization_receipt(
    project_root: Path, *, task_id: str, actor: str, authorized_at: str,
    expires_at: str, hard_spec_context: dict[str, Any],
    backend_attestation: dict[str, Any] | None,
    schema_version: int = P2_RECEIPT_SCHEMA_VERSION,
) -> dict[str, Any]:
    builder = {3: _build_p2_receipt_v1, 4: _build_p2_receipt_v2}.get(schema_version)
    if builder is None:
        raise DeliveryTruthError(f"unsupported P2 receipt schema_version {schema_version!r}")
    return builder(
        project_root, task_id=task_id, actor=actor, authorized_at=authorized_at,
        expires_at=expires_at, hard_spec_context=hard_spec_context,
        backend_attestation=backend_attestation,
    )


def verify_current_p2_authorization(project_root: Path, task_id: str) -> dict[str, Any]:
    path = _safe_file(project_root.resolve(), f"{AUTHORIZATION_ROOT}/{task_id}.p2.yaml")
    receipt = load_object(path)
    if receipt.get("document_type") != "frontend-p2-authorization-receipt":
        raise DeliveryTruthError("P2 receipt has the wrong document_type")
    schema = receipt.get("schema_version")
    if schema not in (3, 4):
        raise DeliveryTruthError(f"P2 receipt schema_version {schema!r} is unsupported")
    expected = build_p2_authorization_receipt(
        project_root,
        task_id=task_id,
        actor=str(receipt.get("actor") or ""),
        authorized_at=str(receipt.get("authorized_at") or ""),
        expires_at=str(receipt.get("expires_at") or ""),
        hard_spec_context=deepcopy(receipt.get("hard_spec_context")),
        backend_attestation=deepcopy(receipt.get("backend_proposal_attestation")),
        schema_version=schema,
    )
    if path.read_bytes() != pretty_bytes(receipt):
        raise DeliveryTruthError("P2 receipt is non-canonical")
    compared = {key: value for key, value in receipt.items() if key != "advisory_bindings"}
    wanted = {key: value for key, value in expected.items() if key != "advisory_bindings"}
    if schema == 3 and receipt != expected:
        raise DeliveryTruthError("P2 receipt is stale, copied, or non-canonical")
    if schema == 4 and (compared != wanted or not isinstance(receipt.get("advisory_bindings"), dict)):
        raise DeliveryTruthError("P2 receipt authorization is stale, copied, or edited")
    return receipt


def _p2_reauthorize_command(task_id: str | None) -> str:
    return (
        "python components/what-frontend-coding-should-do/scripts/manage_frontend_lifecycle.py authorize "
        f"--project-root . --status {LIFECYCLE_PATH} --output {LIFECYCLE_PATH} "
        "--readiness outputs/frontend/10_planned/07_readiness.yaml "
        f"--uiux {UIUX_PATH} --task-id {task_id or '<task-id>'} --actor <actor> "
        "--authorized-at <iso> --expires-at <iso> --module-id <module> "
        "--invalidation-condition <condition> --confirm"
    )


def _parse_instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def p2_authorization_verdict(
    project_root: Path,
    *,
    task_id: str | None = None,
    now: datetime | str | None = None,
    read_bytes: Callable[[str], bytes | None] | None = None,
) -> dict[str, Any]:
    """Return the single P2 authorization verdict shared by hooks and maintain.

    Checks run in a fixed order and the first failure wins: lifecycle
    authorization origin, receipt path and exact sha binding, receipt
    currentness (``verify_current_p2_authorization``), receipt expiry, and the
    optional task match.  ``read_bytes`` lets maintain evaluate the lifecycle
    and receipt through its overlay; currentness is always checked on disk.
    The function never raises for project content: every outcome is a state.
    """
    root = Path(project_root).resolve()

    def _read(relative: str) -> bytes | None:
        if read_bytes is not None:
            return read_bytes(relative)
        path = root / relative
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            return None

    verdict: dict[str, Any] = {
        "verdict_version": P2_VERDICT_VERSION,
        "state": "NOT_AUTHORIZED",
        "reason_code": "P2_NOT_AUTHORIZED",
        "task_id": None,
        "receipt_ref": None,
        "receipt_sha256": None,
        "lifecycle_state": None,
        "reason": "",
        "recovery": [],
    }

    def _done(state: str, reason_code: str, reason: str, *recovery: str) -> dict[str, Any]:
        verdict.update(state=state, reason_code=reason_code, reason=reason, recovery=list(recovery))
        return verdict

    lifecycle_payload = _read(LIFECYCLE_PATH)
    if lifecycle_payload is None:
        return _done(
            "NOT_AUTHORIZED", "P2_LIFECYCLE_MISSING", f"{LIFECYCLE_PATH} is missing",
            _p2_reauthorize_command(task_id),
        )
    try:
        lifecycle = json.loads(lifecycle_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        lifecycle = None
    authorization = lifecycle.get("implementation_authorization") if isinstance(lifecycle, dict) else None
    if not isinstance(authorization, dict):
        return _done(
            "NOT_AUTHORIZED", "P2_NOT_AUTHORIZED", "lifecycle has no implementation_authorization",
            _p2_reauthorize_command(task_id),
        )
    lifecycle_state = authorization.get("state")
    verdict["lifecycle_state"] = lifecycle_state if isinstance(lifecycle_state, str) else None
    origin = authorization.get("task_id")
    if not isinstance(origin, str) or not TASK_ID_RE.fullmatch(origin):
        return _done(
            "NOT_AUTHORIZED", "P2_NOT_AUTHORIZED",
            f"implementation authorization has no trusted task origin (state={lifecycle_state!r})",
            _p2_reauthorize_command(task_id),
        )
    verdict["task_id"] = origin
    if lifecycle_state != "authorized":
        return _done(
            "NOT_AUTHORIZED", "P2_NOT_AUTHORIZED",
            f"implementation authorization state is {lifecycle_state!r}, expected 'authorized'",
            _p2_reauthorize_command(origin),
        )
    binding = authorization.get("p2_receipt")
    receipt_ref = binding.get("receipt_ref") if isinstance(binding, dict) else None
    if not isinstance(receipt_ref, str) or not receipt_ref:
        receipt_ref = f"{AUTHORIZATION_ROOT}/{origin}.p2.yaml"
    verdict["receipt_ref"] = receipt_ref
    if not receipt_ref.startswith(f"{AUTHORIZATION_ROOT}/") or ".." in receipt_ref.split("/"):
        return _done(
            "RECEIPT_UNBOUND", "P2_RECEIPT_OUTSIDE_ROOT",
            f"P2 receipt path {receipt_ref} is outside {AUTHORIZATION_ROOT}/",
            "restore the exact origin receipt or run explicit takeover",
        )
    receipt_payload = _read(receipt_ref)
    expected_sha = binding.get("sha256") if isinstance(binding, dict) else None
    actual_sha = digest_bytes(receipt_payload) if receipt_payload is not None else None
    verdict["receipt_sha256"] = actual_sha
    try:
        receipt = json.loads(receipt_payload.decode("utf-8")) if receipt_payload is not None else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        receipt = None
    if (
        not isinstance(receipt, dict)
        or receipt.get("task_id") != origin
        or receipt_payload != pretty_bytes(receipt)
        or expected_sha != actual_sha
    ):
        return _done(
            "RECEIPT_UNBOUND", "P2_RECEIPT_UNBOUND",
            f"P2 receipt {receipt_ref} is missing, edited, or not bound to the lifecycle (sha256)",
            "restore the exact immutable origin receipt or run explicit takeover",
            _p2_reauthorize_command(origin),
        )
    try:
        verify_current_p2_authorization(root, origin)
    except ContractModelError as exc:
        return _done(
            "STALE", "P2_AUTHORIZATION_STALE",
            f"authority inputs changed after P2 authorization: {exc}",
            "rebuild confirmation/matrix authority (compile_frontend_preimplementation.py)",
            _p2_reauthorize_command(origin),
        )
    expires_at = _parse_instant(receipt.get("expires_at"))
    if expires_at is None:
        return _done(
            "RECEIPT_UNBOUND", "P2_RECEIPT_UNBOUND", "P2 receipt has no timezone-aware expires_at",
            _p2_reauthorize_command(origin),
        )
    instant = _parse_instant(now) if isinstance(now, str) else now
    if instant is None:
        instant = datetime.now(timezone.utc)
    if instant >= expires_at:
        return _done(
            "EXPIRED", "P2_AUTHORIZATION_EXPIRED",
            f"P2 authorization expired at {receipt.get('expires_at')}",
            _p2_reauthorize_command(origin),
        )
    if task_id is not None and task_id != origin:
        return _done(
            "TASK_MISMATCH", "P2_TASK_MISMATCH",
            f"P2 authorizes task {origin}, not {task_id}",
            _p2_reauthorize_command(task_id),
        )
    return _done("AUTHORIZED", "P2_AUTHORIZED", f"P2 authorized for task {origin}")


def p2_verdict_allows(verdict: dict[str, Any], policy: str) -> bool:
    """Apply the explicit per-consumer policy to a shared verdict."""
    return verdict.get("state") in P2_VERDICT_POLICY[policy]


def atomic_write(path: Path, payload: bytes) -> bool:
    if path.is_file() and path.read_bytes() == payload:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw_stage = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=path.parent)
    stage = Path(raw_stage)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)
    return True


def changed_paths(payloads: dict[Path, bytes]) -> list[Path]:
    return sorted(
        (path for path, payload in payloads.items() if not path.is_file() or path.read_bytes() != payload),
        key=lambda path: path.as_posix(),
    )
