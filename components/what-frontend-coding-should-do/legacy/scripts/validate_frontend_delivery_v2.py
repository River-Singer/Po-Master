#!/usr/bin/env python3
"""校验 Frontend Delivery v2 契约、状态、所有权和 JSON-compatible 文档。"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[4] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_COMPONENT_ROOT = _SCRIPT_DIR.parents[1]
for _extra in (str(_SCRIPT_DIR), str(_COMPONENT_ROOT / "scripts")):
    if _extra not in sys.path:
        sys.path.insert(0, _extra)

from output_path_policy import ACTIVE_OUTPUT_ROOTS, OutputPathError, resolve_output_path
from compile_uiux_functional_spec import validate_ready_page_contracts


COMPONENT_ROOT = _COMPONENT_ROOT
PACKAGE_ROOT = COMPONENT_ROOT.parents[1]
DEFAULT_SCHEMA_ROOT = COMPONENT_ROOT / "legacy" / "references" / "schemas-v2"
EXPECTED_ACTIVE_ROOTS = {
    "outputs/FRONTEND-ANATOMY.md",
    "outputs/frontend",
    "outputs/handoffs/frontend-to-bp",
    "outputs/handoffs/frontend-to-backend",
}
EXPECTED_MIGRATION_ROOTS = {"outputs/frontend-anatomy"}
EXPECTED_PROFILES = {"light", "full", "multi-module"}
REDLINE_RISKS = {"security", "authorization", "compliance", "data-integrity"}
ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
BP_STATUS_ENUMS = {
    "coverage_status": {"missing", "partial", "complete"},
    "evidence_status": {"unsupported", "reported", "documented", "corroborated", "confirmed", "inferred", "conflicting"},
    "applicability": {"required", "conditional", "not_applicable", "deferred", "out_of_scope"},
    "maturity": {"discovery", "blueprint", "functional_design", "dev_ready", "accepted"},
    "approval_state": {"draft", "pending_review", "reviewed", "approved", "rejected", "superseded"},
    "effective_state": {"not_effective", "effective", "expired", "withdrawn"},
}


def _load_json(path: Path | str) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON 根节点必须是对象：{path}")
    return value


def _safe_relative(raw: str) -> bool:
    if not raw or "\\" in raw or re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        return False
    parts = PurePosixPath(raw).parts
    return all(part not in {"", ".", ".."} for part in parts)


def _overlap(left: str, right: str) -> bool:
    a = tuple(part.casefold() for part in PurePosixPath(left).parts)
    b = tuple(part.casefold() for part in PurePosixPath(right).parts)
    common = min(len(a), len(b))
    return a[:common] == b[:common]


def _owned(path: str, roots: set[str]) -> bool:
    return any(_overlap(path, root) and len(PurePosixPath(path).parts) >= len(PurePosixPath(root).parts) for root in roots)


def _values_at(value: Any, path: str) -> list[Any]:
    current = [value]
    for raw_part in path.split("."):
        is_array = raw_part.endswith("[]")
        part = raw_part[:-2] if is_array else raw_part
        next_values: list[Any] = []
        for item in current:
            if not isinstance(item, dict) or part not in item:
                continue
            child = item[part]
            if is_array:
                if isinstance(child, list):
                    next_values.extend(child)
            else:
                next_values.append(child)
        current = next_values
    return current


def validate_contract_index(index: dict[str, Any], contracts: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if index.get("schema_version") != 1 or index.get("consumer_model_version") != 2:
        errors.append("contract index 版本必须为 schema_version=1、consumer_model_version=2")
    if contracts.get("schema_version") != 1 or contracts.get("consumer_model_version") != 2:
        errors.append("document contracts 版本必须为 schema_version=1、consumer_model_version=2")
    document_types = contracts.get("document_types", {})
    if not isinstance(document_types, dict):
        return errors + ["document_types 必须是对象"]

    machine = index.get("machine_source_paths", [])
    compiled = index.get("compiled_paths", [])
    directories = index.get("directory_paths", [])
    all_paths = [item.get("path") for item in machine if isinstance(item, dict)] + list(compiled) + list(directories)
    if len(all_paths) != len(set(all_paths)):
        errors.append("v2 输出路径重复")
    for path in all_paths:
        if not isinstance(path, str) or not _safe_relative(path):
            errors.append(f"输出路径不是安全的仓库相对 POSIX 路径：{path!r}")
    for item in machine:
        if not isinstance(item, dict) or item.get("document_type") not in document_types:
            errors.append(f"machine source 未绑定已声明文档类型：{item!r}")

    ownership = index.get("ownership", {})
    active = set(ownership.get("active_roots", []))
    migration = set(ownership.get("migration_roots", []))
    forbidden = set(ownership.get("forbidden_roots", []))
    if active != EXPECTED_ACTIVE_ROOTS:
        errors.append(f"v2 active_roots 必须精确为 {sorted(EXPECTED_ACTIVE_ROOTS)}")
    if migration != EXPECTED_MIGRATION_ROOTS:
        errors.append(f"migration_roots 必须精确为 {sorted(EXPECTED_MIGRATION_ROOTS)}")
    for left in active | migration:
        for right in forbidden:
            if _overlap(left, right):
                errors.append(f"输出所有权与禁写根重叠：{left} <-> {right}")
    for path in [item.get("path") for item in machine if isinstance(item, dict)] + list(compiled):
        if isinstance(path, str) and not _owned(path, active):
            errors.append(f"v2 文件不在 active_roots 内：{path}")

    profiles = index.get("profiles", {})
    if set(profiles) != EXPECTED_PROFILES:
        errors.append(f"profiles 必须精确为 {sorted(EXPECTED_PROFILES)}")
    working = index.get("logical_working_models")
    views = index.get("logical_delivery_views")
    for name, profile in profiles.items():
        if profile.get("logical_working_models") != working:
            errors.append(f"profile {name} 删除或改变了过程语义")
        if profile.get("logical_delivery_views") != views:
            errors.append(f"profile {name} 删除或改变了交付语义")
        required = set(profile.get("required_physical_files", []))
        if "outputs/FRONTEND-ANATOMY.md" not in required:
            errors.append(f"profile {name} 未强制生成 FRONTEND-ANATOMY.md")
        if not required.issubset(set(compiled)):
            errors.append(f"profile {name} 引用了未锁定的物理文件")
    if profiles.get("light", {}).get("consolidates_omitted_views") is not True:
        errors.append("light profile 必须声明被合并视图仍被保留")
    return sorted(set(errors))


def validate_schema_bundle(index: dict[str, Any], bundle: dict[str, Any], contracts: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    bundle_name = index.get("schema_bundle")
    if not isinstance(bundle_name, str) or not bundle_name.endswith(".schema.json"):
        errors.append("contract index 必须绑定实际 schema_bundle")
    if bundle.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        errors.append("schema bundle 必须声明 JSON Schema 2020-12")
    definitions = bundle.get("$defs")
    if not isinstance(definitions, dict):
        return errors + ["schema bundle 缺少 $defs"]
    expected = set(contracts.get("document_types", {}))
    missing = sorted(expected - set(definitions))
    if missing:
        errors.append("schema bundle 缺少 document definitions: " + ", ".join(missing))
    refs = {
        item.get("$ref")
        for item in bundle.get("oneOf", [])
        if isinstance(item, dict) and isinstance(item.get("$ref"), str)
    }
    for document_type in expected:
        if f"#/$defs/{document_type}" not in refs:
            errors.append(f"schema bundle oneOf 未公开 {document_type}")
    return sorted(set(errors))


def _schema_errors(value: Any, schema: dict[str, Any], bundle: dict[str, Any], location: str = "$") -> list[str]:
    errors: list[str] = []
    if "$ref" in schema:
        ref = schema["$ref"]
        prefix = "#/$defs/"
        if not isinstance(ref, str) or not ref.startswith(prefix) or ref[len(prefix):] not in bundle.get("$defs", {}):
            return [f"{location}: 无法解析 schema ref {ref!r}"]
        return _schema_errors(value, bundle["$defs"][ref[len(prefix):]], bundle, location)
    for branch in schema.get("allOf", []):
        if isinstance(branch, dict):
            errors.extend(_schema_errors(value, branch, bundle, location))
    expected_type = schema.get("type")
    type_checks = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    if expected_type in type_checks and not type_checks[expected_type](value):
        return errors + [f"{location}: schema type 必须为 {expected_type}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{location}: 必须等于 {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{location}: 值 {value!r} 不在 schema enum")
    if isinstance(value, str) and schema.get("pattern") and not re.fullmatch(schema["pattern"], value):
        errors.append(f"{location}: 不符合 schema pattern")
    if isinstance(value, dict):
        for field in schema.get("required", []):
            if field not in value:
                errors.append(f"{location}: schema 缺少 {field}")
        if len(value) < schema.get("minProperties", 0):
            errors.append(f"{location}: 对象字段数不足")
        for field, child_schema in schema.get("properties", {}).items():
            if field in value and isinstance(child_schema, dict):
                errors.extend(_schema_errors(value[field], child_schema, bundle, f"{location}.{field}"))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{location}: 列表不得为空")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                errors.extend(_schema_errors(item, item_schema, bundle, f"{location}[{index}]"))
    return errors


def validate_against_schema(document_type: str, document: dict[str, Any], bundle: dict[str, Any]) -> list[str]:
    definition = bundle.get("$defs", {}).get(document_type)
    if not isinstance(definition, dict):
        return [f"schema bundle 未声明 {document_type}"]
    return sorted(set(_schema_errors(document, definition, bundle)))


def validate_manifest_ownership(index: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    component = next(
        (item for item in manifest.get("components", []) if item.get("component_id") == "what-frontend-coding-should-do"),
        None,
    )
    if not component:
        return ["PoMaster manifest 缺少 what-frontend-coding-should-do"]
    expected = index["ownership"]
    actual = component.get("output_ownership", {})
    errors: list[str] = []
    # v2 legacy contract: manifest may have promoted individual v2 active_roots into
    # migration_roots after the Living-manual promotion; every historical v2 root must
    # still be represented in the manifest's active_roots ∪ migration_roots.
    manifest_owned = set(actual.get("active_roots", [])) | set(
        actual.get("migration_roots", [])
    )
    for root in expected["active_roots"]:
        if root not in manifest_owned:
            errors.append("PoMaster manifest active_roots 未覆盖 v2 contract index")
            break
    for root in expected["migration_roots"]:
        if root not in manifest_owned:
            errors.append("PoMaster manifest migration_roots 未覆盖 v2 contract index")
            break
    return errors


def _validate_stable_ids(value: Any, location: str, errors: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_location = f"{location}.{key}"
            if key == "id" and (not isinstance(child, str) or not ID_RE.fullmatch(child)):
                errors.append(f"{child_location} 不是合法稳定 ID")
            _validate_stable_ids(child, child_location, errors)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_stable_ids(child, f"{location}[{index}]", errors)


def validate_document(document_type: str, document: dict[str, Any], contracts: dict[str, Any], bundle: dict[str, Any] | None = None) -> list[str]:
    errors: list[str] = []
    definition = contracts.get("document_types", {}).get(document_type)
    if not isinstance(definition, dict):
        return [f"未知 document_type：{document_type}"]
    if document.get("schema_version") != 2:
        errors.append("schema_version 必须为 2")
    if document.get("document_type") != document_type:
        errors.append(f"document_type 必须为 {document_type}")
    for path in definition.get("required_paths", []):
        values = _values_at(document, path)
        if not values or any(value is None or value == "" for value in values):
            errors.append(f"缺少必填字段：{path}")
    for path, allowed in definition.get("enum_paths", {}).items():
        for value in _values_at(document, path):
            if value not in allowed:
                errors.append(f"{path} 包含未知状态 {value!r}；允许值为 {allowed}")
    _validate_stable_ids(document, "$", errors)

    for key, value in _walk_pairs(document):
        if key.endswith("sha256") and (not isinstance(value, str) or not SHA256_RE.fullmatch(value)):
            errors.append(f"{key} 必须是 64 位小写 SHA-256")

    if document_type == "blueprint-baseline":
        inherited = document.get("inherited_statuses")
        if not isinstance(inherited, list):
            errors.append("inherited_statuses 必须是列表，且不得提升 BP 六维状态")
        else:
            for index, record in enumerate(inherited):
                if not isinstance(record, dict):
                    errors.append(f"inherited_statuses[{index}] 必须是对象")
                    continue
                for field, allowed in BP_STATUS_ENUMS.items():
                    if record.get(field) not in allowed:
                        errors.append(f"inherited_statuses[{index}].{field} 状态无效")
        source_ref = document.get("blueprint", {}).get("source_ref")
        if not isinstance(source_ref, str) or not _safe_relative(source_ref):
            errors.append("blueprint.source_ref 必须是安全的仓库相对引用")

    if document_type == "working-status":
        profile = document.get("profile_confirmation", {})
        state = profile.get("state")
        if document.get("compile_authorized") and state not in {"confirmed", "overridden"}:
            errors.append("profile 未经用户确认或覆盖时不得授权编译交付视图")
        if state == "confirmed" and profile.get("selected_profile") != profile.get("recommended_profile"):
            errors.append("confirmed profile 必须与推荐一致；不同选择应记录为 overridden")
        if state == "overridden" and not profile.get("override_reason"):
            errors.append("overridden profile 必须记录 override_reason")

    if document_type == "frontend-readiness-audit":
        for exception in document.get("exceptions", []):
            if not isinstance(exception, dict):
                continue
            if exception.get("status") == "approved" and (
                exception.get("risk_domain") in REDLINE_RISKS or exception.get("waivable") is False
            ):
                errors.append(f"不可豁免红线不得批准 exception：{exception.get('id', '<missing>')}")
            if exception.get("status") == "approved":
                for field in ("owner", "scope_ids", "business_consequence", "compensation", "expires_at", "invalidation_conditions", "approval_ref"):
                    if not exception.get(field):
                        errors.append(f"approved exception 缺少 {field}：{exception.get('id', '<missing>')}")

    if document_type == "backend-capability-api-proposal":
        for operation in document.get("operations", []):
            if not isinstance(operation, dict) or operation.get("status") != "baseline":
                continue
            for field in ("owner", "version", "approved_by", "approved_at", "authoritative_ref"):
                if not operation.get(field):
                    errors.append(f"backend baseline 缺少 {field}：{operation.get('id', '<missing>')}")
    if bundle is not None:
        errors.extend(validate_against_schema(document_type, document, bundle))
    return sorted(set(errors))


def _walk_pairs(value: Any):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from _walk_pairs(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_pairs(child)


def _project_file(root: Path, relative: str) -> Path:
    try:
        target, _ = resolve_output_path(root, relative, allowed_roots=tuple(EXPECTED_ACTIVE_ROOTS))
    except OutputPathError as exc:
        raise ValueError(str(exc)) from exc
    return target


def _validate_trace_graph(root: Path, graph: dict[str, Any], *, reject_stale: bool) -> list[str]:
    errors: list[str] = []
    raw_nodes = graph.get("nodes", [])
    raw_edges = graph.get("edges", [])
    nodes = {item.get("id"): item for item in raw_nodes if isinstance(item, dict) and isinstance(item.get("id"), str)}
    if len(nodes) != len(raw_nodes):
        errors.append("trace graph node ID 缺失或重复")
    incident: set[str] = set()
    edge_ids: set[str] = set()
    for index, edge in enumerate(raw_edges if isinstance(raw_edges, list) else []):
        if not isinstance(edge, dict):
            errors.append(f"trace graph edges[{index}] 不是对象")
            continue
        identity = edge.get("id")
        if not identity or identity in edge_ids:
            errors.append(f"trace graph edge ID 缺失或重复：{identity}")
        edge_ids.add(identity)
        source, target = edge.get("source_id"), edge.get("target_id")
        if source not in nodes or target not in nodes:
            errors.append(f"trace graph edge 引用 orphan endpoint：{identity}")
            continue
        incident.update((source, target))
        if edge.get("evidence_state") == "direct-verified" and nodes[target].get("coordinate_state") != "verified":
            errors.append(f"direct-verified edge 目标未 verified：{identity}")
    for identity, node in nodes.items():
        state = node.get("coordinate_state")
        if reject_stale and state in {"stale", "missing"}:
            errors.append(f"当前授权交付含 {state} trace node：{identity}")
        coordinate = node.get("repository_coordinate")
        if not isinstance(coordinate, dict):
            continue
        path = coordinate.get("file_path")
        symbol = coordinate.get("symbol")
        if not isinstance(path, str) or not path or not isinstance(symbol, str) or not symbol:
            errors.append(f"代码坐标缺少 file_path/symbol：{identity}")
            continue
        pure = PurePosixPath(path.replace("\\", "/"))
        if pure.is_absolute() or ".." in pure.parts:
            errors.append(f"代码坐标路径不安全：{identity}")
            continue
        absolute = root.joinpath(*pure.parts).resolve(strict=False)
        try:
            absolute.relative_to(root)
        except ValueError:
            errors.append(f"代码坐标 symlink/outside escape：{identity}")
            continue
        snapshot = node.get("verification_snapshot")
        if state == "verified":
            if not absolute.is_file() or not isinstance(snapshot, dict):
                errors.append(f"verified 坐标缺少文件或 snapshot：{identity}")
            else:
                expected = snapshot.get("file_sha256")
                actual = hashlib.sha256(absolute.read_bytes()).hexdigest()
                if expected != actual:
                    errors.append(f"verified 坐标 hash 漂移：{identity}")
        if isinstance(snapshot, dict) and (snapshot.get("line_start") is not None or snapshot.get("line_end") is not None):
            if not any(snapshot.get(field) for field in ("file_sha256", "blob_hash", "commit")):
                errors.append(f"行快照没有 hash/commit 绑定：{identity}")
        if state in {"discovered", "verified"} and identity not in incident:
            errors.append(f"orphan repository node：{identity}")
    return errors


def validate_project(root: Path, index: dict[str, Any], contracts: dict[str, Any], bundle: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    project_root = root.resolve()
    documents: dict[str, dict[str, Any]] = {}
    for item in index.get("machine_source_paths", []):
        relative = item.get("path")
        document_type = item.get("document_type")
        if not isinstance(relative, str) or not isinstance(document_type, str):
            continue
        if "<delta-id>" in relative:
            placeholder = relative.replace("<delta-id>", "placeholder")
            parent = _project_file(project_root, placeholder).parent
            if relative.endswith("<delta-id>.accepted-receipt.yaml"):
                candidates = sorted(parent.glob("*.accepted-receipt.yaml")) if parent.is_dir() else []
            else:
                candidates = (
                    sorted(path for path in parent.glob("*.yaml") if not path.name.endswith(".accepted-receipt.yaml"))
                    if parent.is_dir()
                    else []
                )
        else:
            path = _project_file(project_root, relative)
            if not path.is_file():
                errors.append(f"缺少必需 machine source：{relative}")
                continue
            candidates = [path]
        for path in candidates:
            try:
                document = _load_json(path)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(str(exc))
                continue
            errors.extend(f"{path.relative_to(project_root).as_posix()}: {error}" for error in validate_document(document_type, document, contracts, bundle))
            documents[path.relative_to(project_root).as_posix()] = document

    baseline = documents.get("outputs/frontend/00_input/blueprint-baseline.yaml", {})
    blueprint_sha = baseline.get("blueprint", {}).get("sha256") if isinstance(baseline.get("blueprint"), dict) else None
    for relative, document in documents.items():
        if "blueprint_sha256" in document and document.get("blueprint_sha256") != blueprint_sha:
            errors.append(f"{relative}: blueprint_sha256 与 baseline 不一致")
        if document.get("document_type") == "blueprint-decision-delta" and document.get("delta", {}).get("base_blueprint_sha256") != blueprint_sha:
            errors.append(f"{relative}: delta base hash 与 baseline 不一致")

    deltas = [item for item in documents.values() if item.get("document_type") == "blueprint-decision-delta"]
    receipts = {
        item.get("delta_id"): item
        for item in documents.values()
        if item.get("document_type") == "blueprint-delta-acceptance-receipt"
    }
    for delta_document in deltas:
        delta = delta_document.get("delta", {})
        receipt = receipts.get(delta.get("id"))
        if not isinstance(receipt, dict):
            errors.append(f"delta {delta.get('id', '<missing>')} 缺少 acceptance receipt")
            continue
        delta_sha = hashlib.sha256(
            (json.dumps(delta_document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        ).hexdigest()
        expected = {
            "delta_version": delta.get("version"),
            "delta_sha256": delta_sha,
            "base_blueprint_sha256": blueprint_sha,
            "authority": delta_document.get("authority"),
            "owner": delta.get("owner"),
            "approval_ref": delta.get("approval_ref"),
            "approved_at": delta.get("approved_at"),
            "supersedes": sorted(delta.get("supersedes", [])),
        }
        mismatch = [field for field, value in expected.items() if receipt.get(field) != value]
        if mismatch:
            errors.append(f"delta {delta.get('id')} acceptance receipt 不匹配：{', '.join(mismatch)}")
    unmatched_receipts = sorted(set(receipts) - {item.get("delta", {}).get("id") for item in deltas})
    if unmatched_receipts:
        errors.append("acceptance receipt 没有对应 delta：" + ", ".join(unmatched_receipts))

    status = documents.get("outputs/frontend/10_working/00_working-status.yaml", {})
    confirmation = status.get("profile_confirmation", {}) if isinstance(status.get("profile_confirmation"), dict) else {}
    profile = confirmation.get("selected_profile")
    profile_contract = index.get("profiles", {}).get(profile)
    if status.get("compile_authorized") is True and not isinstance(profile_contract, dict):
        errors.append("当前 working-status 没有有效 selected_profile")
    if isinstance(profile_contract, dict):
        for relative in profile_contract.get("required_physical_files", []):
            path = _project_file(project_root, relative)
            if not path.is_file():
                errors.append(f"当前 profile 缺少物理输出：{relative}")
                continue
            if relative.endswith(".md"):
                text = path.read_text(encoding="utf-8")
                marker = "FRONTEND-ANATOMY-V2" if relative == "outputs/FRONTEND-ANATOMY.md" else "POMASTER-GENERATED"
                if marker not in text:
                    errors.append(f"生成输出缺少 marker：{relative}")
        if profile == "multi-module":
            shared = _project_file(project_root, "outputs/frontend/20_delivery/shared")
            if not shared.is_dir():
                errors.append("multi-module profile 缺少 shared delivery")
            readiness = documents.get("outputs/frontend/10_working/07_frontend-readiness-audit.yaml", {})
            for module in readiness.get("modules", []) if isinstance(readiness.get("modules"), list) else []:
                module_id = module.get("id") if isinstance(module, dict) else None
                if module_id and not _project_file(project_root, f"outputs/frontend/20_delivery/modules/{module_id}").is_dir():
                    errors.append(f"multi-module profile 缺少模块视图：{module_id}")

    anatomy = project_root / "outputs/FRONTEND-ANATOMY.md"
    if anatomy.is_file():
        try:
            from compile_frontend_anatomy_v2 import compute_source_digest, validate_bytes
            errors.extend(f"Anatomy: {item}" for item in validate_bytes(anatomy.read_bytes(), compute_source_digest(project_root)))
        except (OSError, ValueError) as exc:
            errors.append(f"Anatomy check 无法完成：{exc}")

    graph = documents.get("outputs/frontend/10_working/06_traceability-impact-graph.yaml")
    if isinstance(graph, dict):
        errors.extend(_validate_trace_graph(project_root, graph, reject_stale=status.get("compile_authorized") is True))

    readiness = documents.get("outputs/frontend/10_working/07_frontend-readiness-audit.yaml", {})
    ready_modules = [
        item for item in readiness.get("modules", [])
        if isinstance(item, dict) and item.get("implementation_allowed") is True
    ]
    process = documents.get("outputs/frontend/10_working/02_process-task-interface-model.yaml", {})
    uiux = documents.get("outputs/frontend/10_working/08_uiux-functional-spec.yaml", {})
    semantic = baseline.get("semantic_model", {}) if isinstance(baseline.get("semantic_model"), dict) else {}
    if ready_modules:
        ready_module_ids = [str(item.get("id")) for item in ready_modules if item.get("id")]
        for collection in ("modules", "actors", "objects", "acceptances"):
            if not isinstance(semantic.get(collection), list) or not semantic.get(collection):
                errors.append(f"Ready 模块要求非空 blueprint.semantic_model.{collection}")
        for collection in ("processes", "pages", "scenes"):
            if not isinstance(process.get(collection), list) or not process.get(collection):
                errors.append(f"Ready 模块要求非空 process-task-interface-model.{collection}")
        process_pages = {item.get("id") for item in process.get("pages", []) if isinstance(item, dict)}
        uiux_pages = {item.get("id") for item in uiux.get("page_contracts", []) if isinstance(item, dict)}
        missing_uiux = sorted(value for value in process_pages - uiux_pages if value)
        if missing_uiux:
            errors.append("Ready 页面缺少 UIUX page contract：" + ", ".join(missing_uiux))
        if not isinstance(uiux.get("acceptance_scenarios"), list) or not uiux.get("acceptance_scenarios"):
            errors.append("Ready 模块要求非空 UIUX acceptance_scenarios")
        errors.extend(validate_ready_page_contracts(uiux, ready_module_ids))
        if not isinstance(graph, dict) or not graph.get("nodes") or not graph.get("edges"):
            errors.append("Ready 模块要求非空 trace nodes/edges 与可追溯路径")
    else:
        for module in readiness.get("modules", []) if isinstance(readiness.get("modules"), list) else []:
            if not isinstance(module, dict):
                continue
            gates = module.get("gates", [])
            explicit_gap = bool(module.get("blockers")) or any(
                isinstance(gate, dict) and gate.get("state") not in {"ready", "fully-ready"} and gate.get("reason")
                for gate in gates if isinstance(gates, list)
            )
            if not explicit_gap:
                errors.append(f"未 Ready 模块必须显式记录 gap/blocker：{module.get('id', '<missing>')}")
    return sorted(set(errors))


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract-index", type=Path, default=DEFAULT_SCHEMA_ROOT / "contract-index.json")
    parser.add_argument("--document-contracts", type=Path, default=DEFAULT_SCHEMA_ROOT / "document-contracts.json")
    parser.add_argument("--schema-bundle", type=Path)
    parser.add_argument("--manifest", type=Path, default=PACKAGE_ROOT / "manifests" / "components.lock.yaml")
    parser.add_argument("--document-type")
    parser.add_argument("--document", type=Path)
    parser.add_argument("--project-root", type=Path, help="校验消费者项目的完整 v2 输出")
    args = parser.parse_args()
    try:
        index = _load_json(args.contract_index)
        contracts = _load_json(args.document_contracts)
        bundle_path = args.schema_bundle or (args.contract_index.parent / str(index.get("schema_bundle", "")))
        bundle = _load_json(bundle_path)
        errors = validate_contract_index(index, contracts)
        errors.extend(validate_schema_bundle(index, bundle, contracts))
        if args.manifest:
            errors.extend(validate_manifest_ownership(index, _load_json(args.manifest)))
        if bool(args.document_type) != bool(args.document):
            errors.append("--document-type 与 --document 必须同时提供")
        elif args.document_type and args.document:
            errors.extend(validate_document(args.document_type, _load_json(args.document), contracts, bundle))
        if args.project_root:
            errors.extend(validate_project(args.project_root, index, contracts, bundle))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors = [str(exc)]
    report = {"ok": not errors, "errors": sorted(set(errors))}
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
