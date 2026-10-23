#!/usr/bin/env python3
"""把正式 BP baseline 编译为前端产品工程过程模型。

输入和输出均为 JSON-compatible YAML。默认只返回变更计划；只有 ``--confirm``
才事务写入四个 working model。该工具不读取仓库，也不产生已验证代码坐标。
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
import re
import shutil
import sys
import tempfile
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compile_uiux_functional_spec import PAGE_FIELDS, validate_ready_page_contracts, validate_spec  # noqa: E402


ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SEMANTIC_COLLECTIONS = {
    "modules": "business-capability-group",
    "actors": "actor",
    "goals": "goal",
    "triggers": "trigger",
    "contexts": "context",
    "objects": "object",
    "actions": "action",
    "preconditions": "precondition",
    "rules": "rule",
    "states": "state",
    "authorities": "authority",
    "side_effects": "side-effect",
    "failures": "failure",
    "permissions": "permission",
    "audits": "audit",
    "volumes": "volume",
    "acceptances": "acceptance",
    "capability_scopes": "capability-scope",
    "platform_constraints": "platform-constraint",
    "work_environment_constraints": "work-environment-constraint",
    "external_system_expectations": "external-system-expectation",
}
SEMANTIC_ALIASES = {"sideEffects": "side_effects", "side-effects": "side_effects"}
EDGE_RELATIONS = {"renders", "imports", "invokes", "reads", "writes", "guards", "transforms", "verified_by"}
REDLINE_DOMAINS = {"security", "authorization", "compliance", "data-integrity"}
OUTPUT_FILES = {
    "frontend-domain-projection": "01_frontend-domain-projection.yaml",
    "process-task-interface-model": "02_process-task-interface-model.yaml",
    "traceability-impact-graph": "06_traceability-impact-graph.yaml",
    "frontend-readiness-audit": "07_frontend-readiness-audit.yaml",
}
OUTPUT_FILES_V3 = {
    "frontend-domain-projection": "01_domain-projection.yaml",
    "process-task-interface-model": "02_process-task-interface.yaml",
    "traceability-plan": "06_traceability-plan.yaml",
    "frontend-readiness-audit": "07_readiness.yaml",
}
INHERITED_STATUS_FIELDS = (
    "coverage_status",
    "evidence_status",
    "applicability",
    "maturity",
    "approval_state",
    "effective_state",
)


class CompileError(ValueError):
    """表示输入不能被安全编译。"""


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CompileError(f"无法读取 JSON-compatible YAML {path}：{exc}") from exc
    if not isinstance(value, dict):
        raise CompileError(f"文档根节点必须是对象：{path}")
    return value


def _stable_id(value: Any, location: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise CompileError(f"{location} 必须是稳定 ID（大写字母/数字/连字符）：{value!r}")
    return value


def _id_list(value: Any, location: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise CompileError(f"{location} 必须是稳定 ID 列表")
    result = [_stable_id(item, f"{location}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise CompileError(f"{location} 含重复 ID")
    return result


def _records(value: Any, location: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise CompileError(f"{location} 必须是对象列表")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise CompileError(f"{location}[{index}] 必须是对象")
        _stable_id(item.get("id"), f"{location}[{index}].id")
        result.append(deepcopy(item))
    ids = [item["id"] for item in result]
    if len(ids) != len(set(ids)):
        raise CompileError(f"{location} 含重复 ID")
    return sorted(result, key=lambda item: item["id"])


def _many(item: dict[str, Any], plural: str, singular: str | None = None) -> list[str]:
    if plural in item:
        return _id_list(item.get(plural), f"{item.get('id', '<unknown>')}.{plural}")
    singular = singular or plural.removesuffix("s")
    value = item.get(singular)
    return [] if value is None else [_stable_id(value, f"{item.get('id', '<unknown>')}.{singular}")]


def _derived_id(prefix: str, source_id: str) -> str:
    candidate = f"{prefix}-{source_id}"
    if ID_RE.fullmatch(candidate):
        return candidate
    digest = hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:16].upper()
    return f"{prefix}-{digest}"


def _edge_id(source: str, relation: str, target: str) -> str:
    digest = hashlib.sha256(f"{source}\0{relation}\0{target}".encode("utf-8")).hexdigest()[:16].upper()
    return f"EDGE-{digest}"


def _baseline_metadata(document: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    if document.get("schema_version") != 2 or document.get("document_type") != "blueprint-baseline":
        raise CompileError("输入必须是 schema_version=2 的 blueprint-baseline")
    blueprint = document.get("blueprint")
    intake = document.get("intake")
    semantic = document.get("semantic_model")
    if not isinstance(blueprint, dict) or not isinstance(intake, dict) or not isinstance(semantic, dict):
        raise CompileError("baseline 必须包含 blueprint、intake 和 semantic_model 对象")
    _stable_id(blueprint.get("id"), "blueprint.id")
    if not blueprint.get("version") or not SHA256_RE.fullmatch(str(blueprint.get("sha256", ""))):
        raise CompileError("blueprint.version 和 64 位小写 blueprint.sha256 必填")
    if intake.get("source_kind") != "bp-blueprint" or intake.get("authority") != "bp-owner":
        raise CompileError("只接受由 bp-owner 发布的 bp-blueprint")
    if blueprint.get("artifact_state") != "published":
        raise CompileError("只有 artifact_state=published 的 BP baseline 可以编译")
    if blueprint.get("approval_state") != "approved" or blueprint.get("effective_state") != "effective":
        raise CompileError("published BP baseline 必须同时 approved 且 effective")
    scope_ids = _id_list(document.get("scope_ids"), "scope_ids")
    if not scope_ids:
        raise CompileError("scope_ids 不得为空")
    return deepcopy(blueprint), deepcopy(semantic), scope_ids


def _semantic_index(semantic: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    for alias, canonical in SEMANTIC_ALIASES.items():
        if alias in semantic:
            if canonical in semantic:
                raise CompileError(f"semantic_model 同时包含 {canonical} 与别名 {alias}")
            semantic[canonical] = semantic.pop(alias)
    records: dict[str, dict[str, Any]] = {}
    kinds: dict[str, str] = {}
    for collection, kind in SEMANTIC_COLLECTIONS.items():
        normalized = _records(semantic.get(collection, []), f"semantic_model.{collection}")
        semantic[collection] = normalized
        for item in normalized:
            if item["id"] in records:
                raise CompileError(f"语义稳定 ID 跨集合重复：{item['id']}")
            records[item["id"]] = item
            kinds[item["id"]] = kind
    return records, kinds


def _deep_merge(current: Any, patch: Any) -> Any:
    if isinstance(current, dict) and isinstance(patch, dict):
        result = deepcopy(current)
        for key in sorted(patch):
            result[key] = _deep_merge(result[key], patch[key]) if key in result else deepcopy(patch[key])
        return result
    return deepcopy(patch)


def _document_sha256(value: Any) -> str:
    payload = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_acceptance_receipts(paths: Iterable[Path]) -> dict[str, tuple[Path, dict[str, Any]]]:
    result: dict[str, tuple[Path, dict[str, Any]]] = {}
    for path in (Path(item).resolve() for item in paths):
        receipt = _load_object(path)
        if receipt.get("schema_version") != 2 or receipt.get("document_type") != "blueprint-delta-acceptance-receipt":
            raise CompileError(f"决定 acceptance receipt 类型无效：{path}")
        delta_id = _stable_id(receipt.get("delta_id"), f"{path}.delta_id")
        if delta_id in result:
            raise CompileError(f"决定 {delta_id} 存在重复 acceptance receipt")
        result[delta_id] = (path, receipt)
    return result


def _apply_decision_deltas(
    semantic: dict[str, Any], baseline: dict[str, Any], delta_paths: Iterable[Path],
    acceptance_receipt_paths: Iterable[Path] = (),
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    result = deepcopy(semantic)
    decision_refs: list[dict[str, Any]] = []
    explicit_receipts = _load_acceptance_receipts(acceptance_receipt_paths)
    consumed_receipts: set[str] = set()
    for path in sorted((Path(item).resolve() for item in delta_paths), key=str):
        document = _load_object(path)
        if document.get("schema_version") != 2 or document.get("document_type") != "blueprint-decision-delta":
            raise CompileError(f"决定输入必须是 blueprint-decision-delta：{path}")
        delta = document.get("delta")
        if not isinstance(delta, dict):
            raise CompileError(f"delta 对象缺失：{path}")
        delta_id = _stable_id(delta.get("id"), f"{path}.delta.id")
        adjacent = path.with_name(f"{path.stem}.accepted-receipt.yaml")
        if delta_id in explicit_receipts:
            receipt_path, receipt = explicit_receipts[delta_id]
        else:
            receipt_path, receipt = adjacent, (_load_object(adjacent) if adjacent.is_file() else {})
        if not receipt:
            raise CompileError(f"决定 {delta_id} 缺少相邻或显式 acceptance receipt；拒绝裸 delta")
        consumed_receipts.add(delta_id)
        if receipt.get("schema_version") != 2 or receipt.get("document_type") != "blueprint-delta-acceptance-receipt":
            raise CompileError(f"决定 {delta_id} 的 acceptance receipt 类型无效：{receipt_path}")
        if delta.get("approval_state") != "approved":
            raise CompileError(f"决定 {delta_id} 未批准")
        if delta.get("base_blueprint_version") != baseline.get("version") or delta.get("base_blueprint_sha256") != baseline.get("sha256"):
            raise CompileError(f"决定 {delta_id} 的 baseline version/hash 不匹配")
        if document.get("authority") != "bp-owner":
            raise CompileError(f"决定 {delta_id} authority 必须为 bp-owner")
        if not delta.get("owner") or not delta.get("approved_at") or not delta.get("approval_ref") or not delta.get("version"):
            raise CompileError(f"决定 {delta_id} 缺少 owner/approved_at/approval_ref/version")
        supersedes = _id_list(delta.get("supersedes"), f"{delta_id}.supersedes")
        expected_receipt = {
            "delta_id": delta_id,
            "delta_version": delta.get("version"),
            "delta_sha256": _document_sha256(document),
            "base_blueprint_sha256": baseline.get("sha256"),
            "authority": document.get("authority"),
            "owner": delta.get("owner"),
            "approval_ref": delta.get("approval_ref"),
            "approved_at": delta.get("approved_at"),
            "supersedes": sorted(supersedes),
        }
        mismatches = [field for field, expected in expected_receipt.items() if receipt.get(field) != expected]
        if mismatches:
            raise CompileError(f"决定 {delta_id} acceptance receipt 不匹配：{', '.join(mismatches)}")
        affected_ids = _id_list(delta.get("affected_ids"), f"{delta_id}.affected_ids")
        changes = delta.get("changes")
        if not isinstance(changes, list) or not changes:
            raise CompileError(f"决定 {delta_id} 必须包含 changes")
        current_records, _ = _semantic_index(deepcopy(result))
        applied: list[str] = []
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                raise CompileError(f"{delta_id}.changes[{index}] 必须是对象")
            target_id = _stable_id(change.get("target_id"), f"{delta_id}.changes[{index}].target_id")
            if target_id not in affected_ids:
                raise CompileError(f"决定 {delta_id} 的 change target 不在 affected_ids：{target_id}")
            if target_id not in current_records:
                raise CompileError(f"决定 {delta_id} 只能修改 baseline 中已存在的语义 ID：{target_id}")
            semantic_patch = change.get("semantic_patch")
            if semantic_patch is None:
                continue
            if not isinstance(semantic_patch, dict) or "id" in semantic_patch:
                raise CompileError(f"决定 {delta_id} 的 semantic_patch 必须是对象且不得改变 id")
            for collection in SEMANTIC_COLLECTIONS:
                for item_index, item in enumerate(result.get(collection, [])):
                    if item.get("id") == target_id:
                        result[collection][item_index] = _deep_merge(item, semantic_patch)
                        applied.append(target_id)
                        break
        decision_refs.append(
            {
                "id": delta_id,
                "version": delta.get("version"),
                "approved_at": delta.get("approved_at"),
                "owner": delta.get("owner"),
                "affected_ids": affected_ids,
                "semantic_patch_applied_ids": sorted(set(applied)),
            }
        )
    unused = sorted(set(explicit_receipts) - consumed_receipts)
    if unused:
        raise CompileError("存在未匹配 decision delta 的 acceptance receipt：" + ", ".join(unused))
    return result, sorted(decision_refs, key=lambda item: item["id"])


def _status_snapshot(item: dict[str, Any], inherited: dict[str, dict[str, Any]]) -> dict[str, Any]:
    source = inherited.get(item["id"], {})
    return {field: item.get(field, source.get(field)) for field in INHERITED_STATUS_FIELDS}


def _normalize_inherited(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    inherited = document.get("inherited_statuses", [])
    if not isinstance(inherited, list):
        raise CompileError("inherited_statuses 必须是列表")
    result: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(inherited):
        if not isinstance(item, dict):
            raise CompileError(f"inherited_statuses[{index}] 必须是对象")
        item_id = _stable_id(item.get("id"), f"inherited_statuses[{index}].id")
        result[item_id] = {field: item.get(field) for field in INHERITED_STATUS_FIELDS}
    return result


def _domain_projection(
    blueprint: dict[str, Any], semantic: dict[str, Any], inherited: dict[str, dict[str, Any]], decision_refs: list[dict[str, Any]]
) -> dict[str, Any]:
    projections: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    frontend_keys = {
        "identifiers", "fields", "ownership", "state_ids", "permission_ids", "authority_ids",
        "rule_ids", "failure_ids", "audit_ids", "volume_ids", "acceptance_ids", "module_ids",
    }
    for collection, kind in SEMANTIC_COLLECTIONS.items():
        items = semantic.get(collection, [])
        coverage.append({"semantic_type": kind, "count": len(items), "status": "present" if items else "gap"})
        for item in items:
            interpretation = {key: deepcopy(item[key]) for key in sorted(frontend_keys) if key in item}
            projections.append(
                {
                    "id": _derived_id("FDP", item["id"]),
                    "source_id": item["id"],
                    "semantic_type": kind,
                    "name": item.get("name") or item.get("title"),
                    "summary": item.get("summary") or item.get("description"),
                    "module_ids": _id_list(item.get("module_ids", []), f"{item['id']}.module_ids"),
                    "source_status": _status_snapshot(item, inherited),
                    "frontend_interpretation": interpretation,
                    "coordinate_state": "planned",
                    "authority": "bp-derived-no-semantic-override",
                }
            )
    return {
        "schema_version": 2,
        "document_type": "frontend-domain-projection",
        "blueprint_sha256": blueprint["sha256"],
        "blueprint_ref": {"id": blueprint["id"], "version": blueprint["version"]},
        "decision_refs": decision_refs,
        "semantic_coverage": sorted(coverage, key=lambda item: item["semantic_type"]),
        "projections": sorted(projections, key=lambda item: item["id"]),
    }


def _process_sources(semantic: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize nested and collection-style business tasks without asking BP for UI hints."""

    processes = _records(semantic.get("processes", []), "semantic_model.processes")
    global_tasks = _records(semantic.get("tasks", []), "semantic_model.tasks")
    if not global_tasks:
        return processes
    process_ids = {item["id"] for item in processes}
    attached: dict[str, list[dict[str, Any]]] = {item_id: [] for item_id in process_ids}
    for index, task in enumerate(global_tasks):
        process_id = task.get("process_id")
        if process_id is None and len(processes) == 1:
            process_id = processes[0]["id"]
        process_id = _stable_id(process_id, f"semantic_model.tasks[{index}].process_id")
        if process_id not in process_ids:
            raise CompileError(f"semantic_model.tasks[{index}].process_id 引用未知 process：{process_id}")
        attached[process_id].append(deepcopy(task))
    result: list[dict[str, Any]] = []
    for process in processes:
        normalized = deepcopy(process)
        nested = normalized.get("steps", normalized.get("tasks", []))
        if not isinstance(nested, list):
            raise CompileError(f"{process['id']}.steps 必须是列表")
        nested_ids = {item.get("id") for item in nested if isinstance(item, dict)}
        duplicates = sorted(nested_ids.intersection(item["id"] for item in attached[process["id"]]))
        if duplicates:
            raise CompileError(f"process 嵌套任务与 semantic_model.tasks 重复：{', '.join(duplicates)}")
        normalized["steps"] = deepcopy(nested) + attached[process["id"]]
        normalized.pop("tasks", None)
        result.append(normalized)
    return result


def _business_process_ids(semantic: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    for process in _process_sources(deepcopy(semantic)):
        if process["id"] in result:
            raise CompileError(f"业务 process/task ID 重复：{process['id']}")
        result.add(process["id"])
        for task in process.get("steps", []):
            task_id = _stable_id(task.get("id") if isinstance(task, dict) else None, f"{process['id']}.steps.id")
            if task_id in result:
                raise CompileError(f"业务 process/task ID 重复：{task_id}")
            result.add(task_id)
    return result


def _normalize_pages(
    semantic: dict[str, Any], processes: list[dict[str, Any]], *, allow_legacy_ui_hints: bool
) -> dict[str, dict[str, Any]]:
    legacy_pages = _records(semantic.get("pages", []), "semantic_model.pages")
    pages = {item["id"]: {**deepcopy(item), "legacy_ui_hint": True} for item in legacy_pages}
    legacy_found = bool(legacy_pages)
    for process in processes:
        steps = process.get("steps", process.get("tasks", []))
        if not isinstance(steps, list):
            raise CompileError(f"{process['id']}.steps 必须是列表")
        for step in steps:
            if not isinstance(step, dict):
                raise CompileError(f"{process['id']}.steps 条目必须是对象")
            page = step.get("page")
            if page is not None:
                legacy_found = True
                if not isinstance(page, dict):
                    raise CompileError(f"{step.get('id', '<unknown>')}.page 必须是对象")
                page_id = _stable_id(page.get("id"), f"{step.get('id', '<unknown>')}.page.id")
                if page_id in pages:
                    pages[page_id] = _deep_merge(pages[page_id], page)
                else:
                    pages[page_id] = {**deepcopy(page), "legacy_ui_hint": True}
            elif step.get("page_id"):
                legacy_found = True
                page_id = _stable_id(step["page_id"], f"{step.get('id', '<unknown>')}.page_id")
                pages.setdefault(page_id, {"id": page_id, "legacy_ui_hint": True})
    if legacy_found and not allow_legacy_ui_hints:
        raise CompileError(
            "BP blueprint 包含 pages/page/page_id 前端设计提示；仅可通过 --allow-legacy-ui-hints 显式兼容，且只作为 proposed hint"
        )
    return pages


def _state_id(page_id: str, dimension: str, value: str) -> str:
    token = re.sub(r"[^A-Z0-9]+", "-", value.upper()).strip("-") or "UNKNOWN"
    return _derived_id("STATE", f"{page_id}-{dimension.upper()}-{token}")


def _process_model(
    blueprint: dict[str, Any], semantic: dict[str, Any], *, allow_legacy_ui_hints: bool = False
) -> dict[str, Any]:
    processes_source = _process_sources(semantic)
    pages_source = _normalize_pages(semantic, processes_source, allow_legacy_ui_hints=allow_legacy_ui_hints)
    processes: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    states: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    work_contexts: list[dict[str, Any]] = []

    for source in processes_source:
        module_id = source.get("module_id")
        if module_id is not None:
            module_id = _stable_id(module_id, f"{source['id']}.module_id")
        goal_ids = _many(source, "goal_ids", "goal_id")
        trigger_ids = _many(source, "trigger_ids", "trigger_id")
        process_task_ids: list[str] = []
        raw_steps = source.get("steps", source.get("tasks", []))
        if not isinstance(raw_steps, list):
            raise CompileError(f"{source['id']}.steps 必须是列表")
        for step_index, raw in enumerate(raw_steps):
            if not isinstance(raw, dict):
                raise CompileError(f"{source['id']}.steps[{step_index}] 必须是对象")
            step_id = _stable_id(raw.get("id"), f"{source['id']}.steps[{step_index}].id")
            task_id = step_id if step_id.startswith("TASK-") else _derived_id("TASK", step_id)
            task_kind = str(
                raw.get("kind", raw.get("task_kind", raw.get("executor_kind", raw.get("execution_kind", ""))))
            ).replace("_task", "").replace("-task", "")
            task_kind = {
                "human": "user", "manual": "user", "person": "user",
                "automated": "system", "service": "system", "machine": "system",
            }.get(task_kind, task_kind)
            if task_kind not in {"user", "system"}:
                raise CompileError(f"{step_id}.kind 必须是 user 或 system")
            page_id = raw.get("page_id") or (raw.get("page") or {}).get("id")
            if page_id is not None:
                page_id = _stable_id(page_id, f"{step_id}.page_id")
            context_id = raw.get("work_context_id") or _derived_id("CTX", task_id)
            context_id = _stable_id(context_id, f"{step_id}.work_context_id")
            actor_ids = _many(raw, "actor_ids", "actor_id")
            action_ids = _many(raw, "action_ids", "action_id")
            object_ids = _many(raw, "object_ids", "object_id")
            task = {
                "id": task_id,
                "source_step_id": step_id,
                "process_id": source["id"],
                "module_id": module_id,
                "kind": task_kind,
                "name": raw.get("name") or raw.get("title"),
                "actor_ids": actor_ids,
                "action_ids": action_ids,
                "object_ids": object_ids,
                "reads_object_ids": _id_list(raw.get("reads_object_ids", []), f"{step_id}.reads_object_ids"),
                "writes_object_ids": _id_list(raw.get("writes_object_ids", []), f"{step_id}.writes_object_ids"),
                "transforms_object_ids": _id_list(raw.get("transforms_object_ids", []), f"{step_id}.transforms_object_ids"),
                "precondition_ids": _many(raw, "precondition_ids", "precondition_id"),
                "rule_ids": _many(raw, "rule_ids", "rule_id"),
                "permission_ids": _many(raw, "permission_ids", "permission_id"),
                "failure_ids": _many(raw, "failure_ids", "failure_id"),
                "acceptance_ids": _many(raw, "acceptance_ids", "acceptance_id"),
                "backend_capability_ids": _id_list(raw.get("backend_capability_ids", []), f"{step_id}.backend_capability_ids"),
                "exception_ids": _id_list(raw.get("exception_ids", []), f"{step_id}.exception_ids"),
                "page_id": page_id,
                "work_context_id": context_id,
                "coordinate_state": "planned",
            }
            tasks.append(task)
            process_task_ids.append(task_id)
            work_contexts.append(
                {
                    "id": context_id,
                    "module_id": module_id,
                    "task_id": task_id,
                    "purpose": raw.get("purpose") or raw.get("outcome"),
                    "entry_conditions": deepcopy(raw.get("entry_conditions", [])),
                    "exit_conditions": deepcopy(raw.get("exit_conditions", [])),
                    "data_focus_ids": object_ids,
                    "permission_ids": task["permission_ids"],
                    "coordinate_state": "planned",
                }
            )
        processes.append(
            {
                "id": source["id"],
                "module_id": module_id,
                "name": source.get("name") or source.get("title"),
                "goal_ids": goal_ids,
                "trigger_ids": trigger_ids,
                "context_ids": _many(source, "context_ids", "context_id"),
                "task_ids": sorted(process_task_ids),
                "coordinate_state": "planned",
            }
        )

    # BP owns the task and business constraints, not its screen representation.
    # Generate a deterministic Frontend candidate whenever no explicit legacy hint
    # exists; this record stays planned/proposed and never becomes BP truth.
    process_by_id = {item["id"]: item for item in processes}
    for task in tasks:
        if task["page_id"]:
            continue
        page_id = _derived_id("PAGE", task["id"])
        task["page_id"] = page_id
        process = process_by_id[task["process_id"]]
        pages_source[page_id] = {
            "id": page_id,
            "name": task.get("name") or f"{process.get('name') or process['id']} task interface",
            "purpose": next(
                (item.get("purpose") for item in work_contexts if item["id"] == task["work_context_id"]),
                None,
            ) or task.get("name") or "支持业务任务完成",
            "page_type": "task-interface-candidate" if task["kind"] == "user" else "system-status-candidate",
            "module_ids": [task["module_id"]] if task["module_id"] else [],
            "generated_candidate": True,
            "generated_from_task_ids": [task["id"]],
            "authority": "frontend-planned-candidate",
        }

    task_by_page: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        if task["page_id"]:
            task_by_page.setdefault(task["page_id"], []).append(task)
    for page_id, source in sorted(pages_source.items()):
        page_tasks = task_by_page.get(page_id, [])
        module_ids = sorted({task["module_id"] for task in page_tasks if task["module_id"]})
        module_ids.extend(item for item in _id_list(source.get("module_ids", []), f"{page_id}.module_ids") if item not in module_ids)
        primary_actors = sorted({actor for task in page_tasks for actor in task["actor_ids"]})
        work_ids = sorted(task["work_context_id"] for task in page_tasks)
        page = {
            "id": page_id,
            "module_ids": module_ids,
            "name": source.get("name") or source.get("title"),
            "route": source.get("route"),
            "route_authority": "legacy-hint-non-authoritative" if source.get("legacy_ui_hint") and source.get("route") else "frontend-unresolved",
            "page_type": source.get("page_type"),
            "work_context_ids": work_ids,
            "contract": {
                "purpose": source.get("purpose"),
                "primary_actor_ids": primary_actors,
                "information_regions": deepcopy(source.get("information_regions", [])),
                "primary_actions": deepcopy(source.get("primary_actions", [])),
                "dangerous_actions": deepcopy(source.get("dangerous_actions", [])),
                "recovery": deepcopy(source.get("recovery", [])),
            },
            "coordinate_state": "planned",
            "authority": "legacy-bp-ui-hint-non-authoritative" if source.get("legacy_ui_hint") else "frontend-planned-candidate",
            "generated_from_task_ids": sorted(task["id"] for task in page_tasks),
        }
        process_names = sorted(
            {process_by_id[task["process_id"]].get("name") or task["process_id"] for task in page_tasks}
        )
        task_names = [task.get("name") or task["id"] for task in page_tasks]
        object_ids = sorted({value for task in page_tasks for value in task["object_ids"]})
        action_ids = sorted({value for task in page_tasks for value in task["action_ids"]})
        permission_ids = sorted({value for task in page_tasks for value in task["permission_ids"]})
        acceptance_ids = sorted({value for task in page_tasks for value in task["acceptance_ids"]})
        proposed_values: dict[str, Any] = {
            "information_architecture": [*process_names, *task_names] or [page["name"] or page_id],
            "work_context": [{"task_id": task["id"], "purpose": next((item.get("purpose") for item in work_contexts if item["id"] == task["work_context_id"]), None), "actor_ids": task["actor_ids"], "object_ids": task["object_ids"]} for task in page_tasks],
            "layout_regions": ["task-context", "primary-work-area", "actions", "feedback-and-recovery"],
            "visual_hierarchy": ["task-purpose", "primary-action", "supporting-information", "system-feedback"],
            "field_groups": [{"object_id": value, "status": "field-selection-pending"} for value in object_ids],
            "business_states": ["task-available", "task-unavailable"],
            "request_states": ["idle", "loading", "success", "empty", "error"],
            "edit_states": ["pristine", "dirty", "validating", "invalid", "submitting"],
            "mode_states": ["view", "edit", "read-only"] if any(task["kind"] == "user" for task in page_tasks) else ["status"],
            "forms": [{"action_id": value, "object_ids": object_ids} for value in action_ids],
            "tables": [],
            "batch_operations": [],
            "dangerous_actions": [],
            "feedback_recovery": ["preserve-user-input", "show-actionable-error", "offer-retry-or-safe-exit"],
            "permissions": {"actor_ids": primary_actors, "business_permission_ids": permission_ids, "binding": "frontend-must-enforce-business-authorization"},
            "responsive_behavior": ["preserve-task-priority", "avoid-horizontal-page-overflow", "keep-primary-action-reachable"],
            "keyboard_accessibility": ["logical-tab-order", "visible-focus", "keyboard-operable-actions", "error-focus-recovery"],
            "acceptance": [{"task_id": task["id"], "business_acceptance_ids": task["acceptance_ids"], "criterion": "task outcome, validation, and recovery are observable"} for task in page_tasks] or [{"page_id": page_id, "criterion": "candidate requires frontend acceptance review"}],
        }
        legacy_hints: dict[str, Any] = {}
        for field in PAGE_FIELDS:
            if field in source:
                legacy_hints[field] = deepcopy(source[field])
                page[field] = {
                    "status": "proposed",
                    "value": deepcopy(source[field]),
                    "evidence": [f"legacy-bp-ui-hint:{page_id}.{field}"],
                    "authority": "legacy-hint-non-authoritative",
                }
            else:
                page[field] = {
                    "status": "proposed",
                    "value": deepcopy(proposed_values[field]),
                    "evidence": [f"frontend-derived-from-task:{task['id']}" for task in page_tasks],
                    "authority": "frontend-engineering-proposal",
                }
        if legacy_hints:
            page["legacy_ui_hints"] = legacy_hints
            page["legacy_compatibility_mode"] = True
        pages.append(page)
        business_state_ids = _id_list(source.get("business_state_ids", []), f"{page_id}.business_state_ids")
        dimensions = {
            "business": business_state_ids,
            "request": source.get("request_states", ["idle", "loading", "success", "empty", "error"]),
            "edit": source.get("edit_states", ["pristine", "dirty", "validating", "invalid", "submitting"]),
            "mode": source.get("mode_states", ["view", "edit", "create", "read-only"]),
        }
        for dimension, values in dimensions.items():
            if not isinstance(values, list):
                raise CompileError(f"{page_id}.{dimension}_states 必须是列表")
            for value in values:
                if dimension == "business":
                    source_state_id = _stable_id(value, f"{page_id}.business_state_ids")
                    state_id = _derived_id("UISTATE", f"{page_id}-{source_state_id}")
                    label = source_state_id
                    authority = "bp-derived"
                else:
                    source_state_id = None
                    if not isinstance(value, str) or not value:
                        raise CompileError(f"{page_id}.{dimension}_states 包含无效状态")
                    state_id = _state_id(page_id, dimension, value)
                    label = value
                    authority = "frontend-engineering-default" if f"{dimension}_states" not in source else "frontend-proposed"
                states.append(
                    {
                        "id": state_id,
                        "page_id": page_id,
                        "module_ids": module_ids,
                        "dimension": dimension,
                        "value": label,
                        "source_state_id": source_state_id,
                        "authority": authority,
                        "coordinate_state": "planned",
                    }
                )
        request_values = {item["value"]: item["id"] for item in states if item["page_id"] == page_id and item["dimension"] == "request"}
        for source_value, event, target_value in (
            ("idle", "request-started", "loading"),
            ("loading", "request-succeeded", "success"),
            ("loading", "request-returned-empty", "empty"),
            ("loading", "request-failed", "error"),
            ("error", "retry-requested", "loading"),
        ):
            if source_value in request_values and target_value in request_values:
                transition_id = _derived_id("TRANSITION", f"{page_id}-{source_value}-{target_value}")
                transitions.append(
                    {
                        "id": transition_id,
                        "page_id": page_id,
                        "module_ids": module_ids,
                        "dimension": "request",
                        "from_state_id": request_values[source_value],
                        "event": event,
                        "to_state_id": request_values[target_value],
                        "authority": "frontend-engineering-default",
                        "coordinate_state": "planned",
                    }
                )

    acceptances = semantic.get("acceptances", [])
    task_by_acceptance: dict[str, list[str]] = {}
    page_by_acceptance: dict[str, list[str]] = {}
    module_by_acceptance: dict[str, set[str]] = {}
    for task in tasks:
        for acceptance_id in task["acceptance_ids"]:
            task_by_acceptance.setdefault(acceptance_id, []).append(task["id"])
            if task["page_id"]:
                page_by_acceptance.setdefault(acceptance_id, []).append(task["page_id"])
            if task["module_id"]:
                module_by_acceptance.setdefault(acceptance_id, set()).add(task["module_id"])
    for acceptance in acceptances:
        acceptance_id = acceptance["id"]
        scenes.append(
            {
                "id": _derived_id("SCENE", acceptance_id),
                "acceptance_id": acceptance_id,
                "module_ids": sorted(module_by_acceptance.get(acceptance_id, set())),
                "task_ids": sorted(set(_id_list(acceptance.get("task_ids", []), f"{acceptance_id}.task_ids") + task_by_acceptance.get(acceptance_id, []))),
                "page_ids": sorted(set(_id_list(acceptance.get("page_ids", []), f"{acceptance_id}.page_ids") + page_by_acceptance.get(acceptance_id, []))),
                "given": acceptance.get("given"),
                "when": acceptance.get("when"),
                "then": acceptance.get("then"),
                "status": "compiled" if all(acceptance.get(key) for key in ("given", "when", "then")) else "gap",
                "coordinate_state": "planned",
            }
        )

    return {
        "schema_version": 2,
        "document_type": "process-task-interface-model",
        "blueprint_sha256": blueprint["sha256"],
        "processes": sorted(processes, key=lambda item: item["id"]),
        "tasks": sorted(tasks, key=lambda item: item["id"]),
        "work_contexts": sorted(work_contexts, key=lambda item: item["id"]),
        "pages": sorted(pages, key=lambda item: item["id"]),
        "states": sorted(states, key=lambda item: item["id"]),
        "transitions": sorted(transitions, key=lambda item: item["id"]),
        "scenes": sorted(scenes, key=lambda item: item["id"]),
    }


def _trace_graph(
    blueprint: dict[str, Any], semantic: dict[str, Any], projection: dict[str, Any], process_model: dict[str, Any]
) -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_node(node_id: str, kind: str, module_ids: Iterable[str] = (), state: str = "planned", source_ref: str | None = None) -> None:
        module_list = sorted(set(module_ids))
        candidate = {
            "id": node_id,
            "kind": kind,
            "module_ids": module_list,
            "coordinate_state": state,
            "source_ref": source_ref,
            "repository_coordinate": None,
        }
        if node_id in nodes:
            if nodes[node_id]["kind"] == "unresolved-reference":
                nodes[node_id] = candidate
            elif nodes[node_id]["kind"] != kind:
                raise CompileError(f"trace node ID 类型冲突：{node_id}")
        else:
            nodes[node_id] = candidate

    def add_edge(
        source: str,
        relation: str,
        target: str,
        evidence: str = "transitive-candidate",
        *,
        propagates_stale: bool = True,
    ) -> None:
        if relation not in EDGE_RELATIONS:
            raise CompileError(f"不支持的 trace relation：{relation}")
        if evidence == "direct-verified":
            raise CompileError("本编译器没有仓库证据，不得创建 direct-verified 边")
        if evidence not in {"transitive-candidate", "unknown"}:
            raise CompileError(f"不支持的 evidence_state：{evidence}")
        for endpoint in (source, target):
            if endpoint not in nodes:
                add_node(endpoint, "unresolved-reference", state="missing")
        key = (source, relation, target)
        edges[key] = {
            "id": _edge_id(*key),
            "source_id": source,
            "relation": relation,
            "target_id": target,
            "evidence_state": evidence,
            "propagates_stale": propagates_stale,
        }

    semantic_records, semantic_kinds = _semantic_index(deepcopy(semantic))
    for source_id, kind in sorted(semantic_kinds.items()):
        item = semantic_records[source_id]
        add_node(source_id, kind, item.get("module_ids", []), source_ref=source_id)
    for item in projection["projections"]:
        add_node(item["id"], "frontend-domain-projection", item["module_ids"], source_ref=item["source_id"])
        add_edge(item["source_id"], "transforms", item["id"])
    for process in process_model["processes"]:
        module_ids = [process["module_id"]] if process["module_id"] else []
        add_node(process["id"], "process", module_ids, source_ref=process["id"])
        for source_id in process["goal_ids"]:
            add_edge(source_id, "transforms", process["id"])
        for source_id in process["trigger_ids"] + process["context_ids"]:
            add_edge(source_id, "guards", process["id"])
    for task in process_model["tasks"]:
        module_ids = [task["module_id"]] if task["module_id"] else []
        add_node(task["id"], f"{task['kind']}-task", module_ids, source_ref=task["source_step_id"])
        add_edge(task["process_id"], "invokes", task["id"])
        for source_id in task["actor_ids"] + task["precondition_ids"] + task["rule_ids"] + task["permission_ids"]:
            add_edge(source_id, "guards", task["id"])
        for source_id in task["action_ids"]:
            add_edge(source_id, "transforms", task["id"])
            add_edge(task["id"], "invokes", source_id, propagates_stale=False)
        for source_id in task["reads_object_ids"]:
            add_edge(task["id"], "reads", source_id, propagates_stale=False)
        for source_id in task["writes_object_ids"]:
            add_edge(task["id"], "writes", source_id, propagates_stale=False)
        for source_id in task["transforms_object_ids"]:
            add_edge(task["id"], "transforms", source_id, propagates_stale=False)
        for source_id in task["object_ids"]:
            add_edge(source_id, "transforms", task["id"], "unknown")
        if task["page_id"]:
            add_edge(task["id"], "renders", task["page_id"])
    for page in process_model["pages"]:
        add_node(page["id"], "page", page["module_ids"], source_ref=page["id"])
    for state in process_model["states"]:
        add_node(state["id"], "page-state", state["module_ids"], source_ref=state.get("source_state_id"))
        if state.get("source_state_id"):
            add_edge(state["source_state_id"], "transforms", state["id"])
        add_edge(state["page_id"], "renders", state["id"])
    for scene in process_model["scenes"]:
        add_node(scene["id"], "acceptance-scene", scene["module_ids"], source_ref=scene["acceptance_id"])
        add_edge(scene["acceptance_id"], "transforms", scene["id"])
        for task_id in scene["task_ids"]:
            add_edge(task_id, "verified_by", scene["id"], "unknown")
    for raw in _records(semantic.get("trace_edges", []), "semantic_model.trace_edges"):
        source_id = _stable_id(raw.get("source_id"), f"{raw['id']}.source_id")
        target_id = _stable_id(raw.get("target_id"), f"{raw['id']}.target_id")
        add_edge(
            source_id,
            raw.get("relation"),
            target_id,
            raw.get("evidence_state", "unknown"),
            propagates_stale=raw.get("propagates_stale") is True,
        )

    return {
        "schema_version": 2,
        "document_type": "traceability-impact-graph",
        "blueprint_sha256": blueprint["sha256"],
        "nodes": sorted(nodes.values(), key=lambda item: item["id"]),
        "edges": sorted(edges.values(), key=lambda item: item["id"]),
        "invalidation": {"changed_source_ids": [], "stale_node_ids": [], "unaffected_node_ids": sorted(nodes)},
        "coordinate_policy": {
            "repository_evidence_loaded": False,
            "allowed_coordinate_states": ["planned", "stale", "missing"],
            "allowed_edge_evidence": ["transitive-candidate", "unknown"],
        },
    }


def _invalidate_graph(graph: dict[str, Any], changed_ids: list[str]) -> set[str]:
    if not changed_ids:
        return set()
    node_by_id = {item["id"]: item for item in graph["nodes"]}
    unknown = sorted(set(changed_ids) - set(node_by_id))
    if unknown:
        raise CompileError(f"--changed-id 不存在于当前图：{', '.join(unknown)}")
    outgoing: dict[str, set[str]] = {}
    for edge in graph["edges"]:
        if edge.get("propagates_stale"):
            outgoing.setdefault(edge["source_id"], set()).add(edge["target_id"])
    stale: set[str] = set()
    queue = list(sorted(set(changed_ids)))
    visited = set(queue)
    while queue:
        current = queue.pop(0)
        for target in sorted(outgoing.get(current, set())):
            if target not in visited:
                visited.add(target)
                queue.append(target)
            if target not in changed_ids:
                stale.add(target)
    for node_id in stale:
        if node_by_id[node_id]["coordinate_state"] != "missing":
            node_by_id[node_id]["coordinate_state"] = "stale"
            node_by_id[node_id]["stale_due_to"] = sorted(set(changed_ids))
    graph["invalidation"] = {
        "changed_source_ids": sorted(set(changed_ids)),
        "stale_node_ids": sorted(stale),
        "unaffected_node_ids": sorted(set(node_by_id) - stale - set(changed_ids)),
    }
    return stale


def _valid_exception(exception: dict[str, Any], as_of: date) -> bool:
    required = ("owner", "scope_ids", "business_consequence", "compensation", "expires_at", "invalidation_conditions", "approval_ref")
    if exception.get("status") != "approved" or exception.get("risk_domain") in REDLINE_DOMAINS or exception.get("waivable") is False:
        return False
    if any(not exception.get(field) for field in required):
        return False
    try:
        return date.fromisoformat(str(exception["expires_at"])[:10]) >= as_of
    except ValueError:
        return False


def _gate(role: str, blockers: list[dict[str, Any]], valid_exceptions: dict[str, dict[str, Any]], stale: bool) -> dict[str, Any]:
    if stale:
        return {"role": role, "readiness": "not-ready", "state": "stale", "blockers": blockers, "exception_ids": []}
    covered: list[str] = []
    for blocker in blockers:
        candidates = [item for item in blocker.get("exception_ids", []) if item in valid_exceptions]
        scoped = [
            item for item in candidates
            if blocker.get("risk_domain") not in REDLINE_DOMAINS
            and set(valid_exceptions[item].get("scope_ids", [])) & set(blocker.get("scope_ids", []))
        ]
        if scoped:
            covered.append(scoped[0])
    if not blockers:
        readiness, state = "fully-ready", "ready"
    elif any(blocker.get("hard_block") is True for blocker in blockers):
        readiness, state = "not-ready", "blocked"
    elif len(covered) == len(blockers):
        readiness, state = "conditionally-ready", "conditional-ready"
    elif any(blocker.get("severity") == "redline" for blocker in blockers):
        readiness, state = "not-ready", "blocked"
    else:
        readiness, state = "partially-ready", "blocked"
    return {
        "role": role,
        "readiness": readiness,
        "state": state,
        "blockers": blockers,
        "exception_ids": sorted(set(covered)),
    }


def _is_backend_authority(value: Any) -> bool:
    normalized = str(value or "").strip().casefold()
    return bool(normalized) and "frontend" not in normalized and ("backend" in normalized or "api" in normalized)


def _approved_backend_capabilities(
    blueprint: dict[str, Any], backend_contract: dict[str, Any] | None
) -> tuple[set[str], dict[str, str]]:
    if backend_contract is None:
        return set(), {"*": "未提供正式 backend contract；BP 中的依赖状态不具备后端授权效力"}
    if backend_contract.get("document_type") not in {"backend-capability-api-contract", "backend-capability-api-proposal"}:
        raise CompileError("--backend-contract document_type 必须是正式 backend capability/API contract")
    if backend_contract.get("blueprint_sha256") != blueprint.get("sha256"):
        raise CompileError("backend contract blueprint_sha256 与当前 BP blueprint 不一致")

    def approved(item: dict[str, Any]) -> bool:
        authority = item.get("authority") if isinstance(item.get("authority"), dict) else {}
        owner = item.get("owner") or authority.get("accountable_owner")
        role = authority.get("role") or owner
        approval_ref = item.get("authoritative_ref") or item.get("approval_ref") or authority.get("approval_ref")
        approved_at = item.get("approved_at") or authority.get("approved_at")
        approved_by = item.get("approved_by") or authority.get("accountable_owner")
        return (
            item.get("status") in {"confirmed", "baseline"}
            and _is_backend_authority(role)
            and bool(owner)
            and "frontend" not in str(owner).casefold()
            and bool(approved_by)
            and "frontend" not in str(approved_by).casefold()
            and bool(approved_at)
            and bool(approval_ref)
            and (item.get("status") != "baseline" or bool(item.get("authoritative_source") or item.get("authoritative_ref")))
        )

    capabilities = {
        item["id"]: item
        for item in backend_contract.get("capabilities", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    operations = {
        item["id"]: item
        for item in backend_contract.get("operations", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    approved_operations = {identity for identity, item in operations.items() if approved(item)}
    confirmed: set[str] = set()
    reasons: dict[str, str] = {}
    for capability_id, capability in capabilities.items():
        linked = {
            operation_id
            for operation_id, operation in operations.items()
            if operation.get("capability_id") == capability_id
            or capability_id in operation.get("capability_ids", [])
            or operation_id in capability.get("operation_ids", [])
        }
        if not approved(capability):
            reasons[capability_id] = "capability 未由非 Frontend 的 Backend/API owner 正式 confirmed/baseline 并附审批证据"
        elif not linked:
            reasons[capability_id] = "capability 缺少可核验的 API operation"
        elif linked - approved_operations:
            reasons[capability_id] = "关联 API operation 未全部由 Backend/API owner 批准"
        else:
            confirmed.add(capability_id)
    return confirmed, reasons


def _readiness(
    blueprint: dict[str, Any], semantic: dict[str, Any], process_model: dict[str, Any], graph: dict[str, Any], as_of: date,
    backend_contract: dict[str, Any] | None, uiux_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    exceptions = _records(semantic.get("exceptions", []), "semantic_model.exceptions")
    valid_exceptions: dict[str, dict[str, Any]] = {}
    for exception in exceptions:
        if exception.get("status") == "approved" and exception.get("risk_domain") in REDLINE_DOMAINS:
            raise CompileError(f"不可豁免红线不得批准 exception：{exception['id']}")
        exception["valid_for_conditional_ready"] = _valid_exception(exception, as_of)
        if exception["valid_for_conditional_ready"]:
            valid_exceptions[exception["id"]] = exception

    module_records = _records(semantic.get("modules", []), "semantic_model.modules")
    module_ids = {item["id"] for item in module_records}
    module_ids.update(process["module_id"] for process in process_model["processes"] if process["module_id"])
    module_ids.update(task["module_id"] for task in process_model["tasks"] if task["module_id"])
    for page in process_model["pages"]:
        module_ids.update(page["module_ids"])
    if not module_ids:
        module_ids.add("MODULE-COMPILE-SCOPE")

    confirmed_backend_ids, backend_contract_reasons = _approved_backend_capabilities(blueprint, backend_contract)
    if uiux_spec is not None:
        if uiux_spec.get("blueprint_sha256") != blueprint.get("sha256"):
            raise CompileError("uiux spec blueprint_sha256 与当前 BP blueprint 不一致")
        uiux_errors = validate_spec(uiux_spec)
        if uiux_errors:
            raise CompileError("--uiux-spec 无效：" + "; ".join(uiux_errors))
    stale_nodes = set(graph["invalidation"]["stale_node_ids"])
    modules: list[dict[str, Any]] = []
    for module_id in sorted(module_ids):
        tasks = [item for item in process_model["tasks"] if item["module_id"] in {None, module_id}]
        pages = [item for item in process_model["pages"] if not item["module_ids"] or module_id in item["module_ids"]]
        scenes = [item for item in process_model["scenes"] if not item["module_ids"] or module_id in item["module_ids"]]
        exception_ids = sorted({exception_id for task in tasks for exception_id in task["exception_ids"]})

        uiux_blockers: list[dict[str, Any]] = []
        if not pages:
            uiux_blockers.append({"id": f"BLOCK-{module_id}-UIUX-PAGE", "scope_ids": [module_id], "risk_domain": "usability", "severity": "blocker", "reason": "缺少页面契约", "exception_ids": exception_ids})
        for page in pages:
            missing = [field for field, value in (("name", page["name"]), ("purpose", page["contract"]["purpose"]), ("primary_actor_ids", page["contract"]["primary_actor_ids"])) if not value]
            if missing:
                uiux_blockers.append({"id": _derived_id("BLOCK", f"{page['id']}-UIUX"), "scope_ids": [module_id, page["id"]], "risk_domain": "usability", "severity": "blocker", "reason": f"页面契约缺少：{', '.join(missing)}", "exception_ids": exception_ids})
        if uiux_spec is None:
            uiux_blockers.append({"id": _derived_id("BLOCK", f"{module_id}-UIUX-SPEC"), "scope_ids": [module_id], "risk_domain": "usability", "severity": "blocker", "hard_block": True, "reason": "未提供正式 08_uiux-functional-spec.yaml；仅有 page 不能证明 UIUX Ready", "exception_ids": exception_ids})
        else:
            for index, reason in enumerate(validate_ready_page_contracts(uiux_spec, {module_id}), start=1):
                uiux_blockers.append({"id": _derived_id("BLOCK", f"{module_id}-UIUX-SPEC-{index}"), "scope_ids": [module_id], "risk_domain": "usability", "severity": "blocker", "hard_block": True, "reason": reason, "exception_ids": exception_ids})

        frontend_blockers: list[dict[str, Any]] = []
        if not tasks:
            frontend_blockers.append({"id": f"BLOCK-{module_id}-FRONTEND-TASK", "scope_ids": [module_id], "risk_domain": "operability", "severity": "blocker", "reason": "缺少可实现的 user/system task", "exception_ids": exception_ids})
        for task in tasks:
            missing = []
            if task["kind"] == "user" and not task["actor_ids"]:
                missing.append("actor")
            if not task["action_ids"]:
                missing.append("action")
            if not task["page_id"] and task["kind"] == "user":
                missing.append("page")
            if missing:
                frontend_blockers.append({"id": _derived_id("BLOCK", f"{task['id']}-FRONTEND"), "scope_ids": [module_id, task["id"]], "risk_domain": "operability", "severity": "blocker", "reason": f"任务缺少：{', '.join(missing)}", "exception_ids": task["exception_ids"]})
            missing_permission = [item for item in task["permission_ids"] if item not in {entry["id"] for entry in semantic.get("permissions", [])}]
            if missing_permission:
                frontend_blockers.append({"id": _derived_id("BLOCK", f"{task['id']}-AUTH"), "scope_ids": [module_id, task["id"]], "risk_domain": "authorization", "severity": "redline", "reason": f"授权语义缺失：{', '.join(missing_permission)}", "exception_ids": []})

        backend_blockers: list[dict[str, Any]] = []
        for task in tasks:
            for capability_id in task["backend_capability_ids"]:
                if capability_id not in confirmed_backend_ids:
                    reason = backend_contract_reasons.get(capability_id) or backend_contract_reasons.get("*") or "正式 backend contract 未确认该能力"
                    backend_blockers.append({"id": _derived_id("BLOCK", f"{task['id']}-{capability_id}-BACKEND"), "scope_ids": [module_id, task["id"], capability_id], "risk_domain": "compatibility", "severity": "redline", "reason": f"后端能力未获正式授权：{capability_id}；{reason}", "exception_ids": []})

        test_blockers: list[dict[str, Any]] = []
        if not scenes:
            test_blockers.append({"id": f"BLOCK-{module_id}-TEST-SCENE", "scope_ids": [module_id], "risk_domain": "operability", "severity": "blocker", "reason": "缺少 Given/When/Then 验收场景", "exception_ids": exception_ids})
        for scene in scenes:
            if scene["status"] != "compiled":
                test_blockers.append({"id": _derived_id("BLOCK", f"{scene['id']}-TEST"), "scope_ids": [module_id, scene["id"]], "risk_domain": "operability", "severity": "blocker", "reason": "验收场景缺少 Given/When/Then", "exception_ids": exception_ids})

        module_node_ids = {
            node["id"] for node in graph["nodes"] if module_id in node.get("module_ids", [])
        }
        module_stale = bool(stale_nodes & module_node_ids)
        gates = [
            _gate("uiux", uiux_blockers, valid_exceptions, module_stale),
            _gate("frontend", frontend_blockers, valid_exceptions, module_stale),
            _gate("backend-dependency", backend_blockers, valid_exceptions, module_stale),
            _gate("test", test_blockers, valid_exceptions, module_stale),
        ]
        modules.append(
            {
                "id": module_id,
                "gates": gates,
                "implementation_allowed": all(gate["state"] in {"ready", "conditional-ready"} for gate in gates),
                "allowed_scope_ids": sorted({module_id, *(task["id"] for task in tasks), *(page["id"] for page in pages)}) if all(gate["state"] in {"ready", "conditional-ready"} for gate in gates) else [],
            }
        )
    return {
        "schema_version": 2,
        "document_type": "frontend-readiness-audit",
        "blueprint_sha256": blueprint["sha256"],
        "as_of": as_of.isoformat(),
        "modules": modules,
        "exceptions": exceptions,
        "redline_policy": {"non_waivable": sorted(REDLINE_DOMAINS)},
    }


def compile_models(
    baseline_document: dict[str, Any], *, decision_delta_paths: Iterable[Path] = (), changed_ids: Iterable[str] = (), as_of: date | None = None,
    backend_contract_document: dict[str, Any] | None = None, uiux_spec_document: dict[str, Any] | None = None,
    delta_acceptance_receipt_paths: Iterable[Path] = (), allow_legacy_ui_hints: bool = False,
) -> dict[str, dict[str, Any]]:
    blueprint, semantic, _scope_ids = _baseline_metadata(baseline_document)
    semantic, decision_refs = _apply_decision_deltas(semantic, blueprint, decision_delta_paths, delta_acceptance_receipt_paths)
    semantic_records, _ = _semantic_index(deepcopy(semantic))
    inherited = _normalize_inherited(baseline_document)
    business_process_ids = _business_process_ids(semantic)
    unknown_status_ids = sorted(set(inherited) - set(semantic_records) - business_process_ids)
    if unknown_status_ids:
        raise CompileError(f"inherited_statuses 引用了 semantic_model 中不存在的 ID：{', '.join(unknown_status_ids)}")
    projection = _domain_projection(blueprint, semantic, inherited, decision_refs)
    process_model = _process_model(blueprint, semantic, allow_legacy_ui_hints=allow_legacy_ui_hints)
    graph = _trace_graph(blueprint, semantic, projection, process_model)
    normalized_changed = [_stable_id(item, "--changed-id") for item in changed_ids]
    _invalidate_graph(graph, normalized_changed)
    effective_as_of = as_of or date.fromisoformat(str(blueprint.get("issued_at"))[:10])
    readiness = _readiness(blueprint, semantic, process_model, graph, effective_as_of, backend_contract_document, uiux_spec_document)
    return {
        "frontend-domain-projection": projection,
        "process-task-interface-model": process_model,
        "traceability-impact-graph": graph,
        "frontend-readiness-audit": readiness,
    }


def compile_models_v3(
    baseline_document: dict[str, Any], *, decision_delta_paths: Iterable[Path] = (),
    changed_ids: Iterable[str] = (), as_of: date | None = None,
    backend_contract_document: dict[str, Any] | None = None,
    uiux_spec_document: dict[str, Any] | None = None,
    delta_acceptance_receipt_paths: Iterable[Path] = (),
    allow_legacy_ui_hints: bool = False,
) -> dict[str, dict[str, Any]]:
    """Compile the planned-only v3 projection without repository coordinates.

    The v2 compiler remains the compatibility implementation.  V3 deliberately
    strips even null repository-coordinate placeholders so a pre-development
    artifact cannot be mistaken for repository evidence.
    """

    legacy = compile_models(
        baseline_document,
        decision_delta_paths=decision_delta_paths,
        changed_ids=changed_ids,
        as_of=as_of,
        backend_contract_document=backend_contract_document,
        uiux_spec_document=uiux_spec_document,
        delta_acceptance_receipt_paths=delta_acceptance_receipt_paths,
        allow_legacy_ui_hints=allow_legacy_ui_hints,
    )
    result = deepcopy(legacy)
    graph = result.pop("traceability-impact-graph")
    graph["document_type"] = "traceability-plan"
    for node in graph.get("nodes", []):
        if isinstance(node, dict):
            node.pop("repository_coordinate", None)
            node.pop("verification_snapshot", None)
    result["traceability-plan"] = graph
    for document in result.values():
        document["schema_version"] = 3
    return result


def _serialized(models: dict[str, dict[str, Any]]) -> dict[str, bytes]:
    return {
        OUTPUT_FILES[document_type]: (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        for document_type, document in models.items()
    }


def _serialized_v3(models: dict[str, dict[str, Any]]) -> dict[str, bytes]:
    return {
        OUTPUT_FILES_V3[document_type]: (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        for document_type, document in models.items()
    }


def _write_bundle(output_dir: Path, content: dict[str, bytes]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".product-engineering-stage-", dir=output_dir))
    backups: dict[Path, bytes | None] = {}
    written: list[Path] = []
    try:
        for name, payload in sorted(content.items()):
            candidate = stage / name
            candidate.write_bytes(payload)
            _load_object(candidate)
        for name in sorted(content):
            target = output_dir / name
            backups[target] = target.read_bytes() if target.exists() else None
            os.replace(stage / name, target)
            written.append(target)
    except BaseException:
        for target in reversed(written):
            before = backups[target]
            if before is None:
                target.unlink(missing_ok=True)
            else:
                rollback = stage / f"rollback-{target.name}"
                rollback.write_bytes(before)
                os.replace(rollback, target)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--blueprint-baseline", type=Path, required=True)
    parser.add_argument("--decision-delta", type=Path, action="append", default=[])
    parser.add_argument("--delta-acceptance-receipt", type=Path, action="append", default=[])
    parser.add_argument("--changed-id", action="append", default=[])
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--backend-contract", type=Path)
    parser.add_argument("--uiux-spec", type=Path)
    parser.add_argument(
        "--allow-legacy-ui-hints",
        action="store_true",
        help="显式读取旧 BP pages/page_id；仅作为 Frontend proposed hint，不作为 BP authority",
    )
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument(
        "--consumer-model-version",
        type=int,
        choices=(2, 3),
        default=2,
        help="保留 v2 默认兼容；显式选择 3 时写入 10_planned planned-only sidecars",
    )
    args = parser.parse_args()
    try:
        baseline = _load_object(args.blueprint_baseline.resolve())
        backend_contract = _load_object(args.backend_contract.resolve()) if args.backend_contract else None
        uiux_spec = _load_object(args.uiux_spec.resolve()) if args.uiux_spec else None
        compile_function = compile_models_v3 if args.consumer_model_version == 3 else compile_models
        models = compile_function(
            baseline,
            decision_delta_paths=args.decision_delta,
            delta_acceptance_receipt_paths=args.delta_acceptance_receipt,
            changed_ids=args.changed_id,
            as_of=args.as_of,
            backend_contract_document=backend_contract,
            uiux_spec_document=uiux_spec,
            allow_legacy_ui_hints=args.allow_legacy_ui_hints,
        )
        content = _serialized_v3(models) if args.consumer_model_version == 3 else _serialized(models)
        output_dir = args.project_root.resolve() / "outputs" / "frontend" / (
            "10_planned" if args.consumer_model_version == 3 else "10_working"
        )
        changes = []
        for name, payload in sorted(content.items()):
            target = output_dir / name
            status = "unchanged" if target.is_file() and target.read_bytes() == payload else ("changed" if target.exists() else "added")
            changes.append({"path": target.relative_to(args.project_root.resolve()).as_posix(), "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            _write_bundle(output_dir, content)
        report = {
            "ok": True,
            "dry_run": not args.confirm,
            "blueprint_sha256": baseline["blueprint"]["sha256"],
            "changes": changes,
            "consumer_model_version": args.consumer_model_version,
            "invalidation": models[
                "traceability-plan" if args.consumer_model_version == 3 else "traceability-impact-graph"
            ]["invalidation"],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (CompileError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
