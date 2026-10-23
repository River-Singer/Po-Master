#!/usr/bin/env python3
"""从模块化 source 编译 v3 前端到后端机器契约、Markdown 与同步回执。

输入使用 JSON-compatible YAML。默认 dry-run；只有 ``--confirm`` 才在一个回滚边界内写入。
Frontend 只能维护 proposal 和真实 usage，不能自行生成 Backend/API authority。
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
import sys
import tempfile
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from frontend_backend_contract import (
    ContractModelError,
    load_object as load_contract_object,
    proposal_binding,
    proposal_readiness,
    validate_feature as validate_contract_feature,
    validate_index as validate_contract_index,
    validate_operation as validate_contract_operation,
)
from output_path_policy import OutputPathError, resolve_output_path
from delivery_truth_contract import (
    MATRIX_PATH as RESPONSIBILITY_MATRIX_PATH,
    DeliveryTruthError,
    digest_bytes as truth_digest_bytes,
    load_current_matrix,
    validate_handoff_responsibility_bindings,
)


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
STABLE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
AUTHORITY_STATES = {"proposal", "confirmed", "baseline", "changed"}
IMPLEMENTATION_STATES = {"planned", "discovered", "verified", "stale", "missing"}
AUTHORITY_ROLES = {"backend-owner", "api-owner"}
USAGE_STATES = {"planned", "discovered", "verified", "stale", "missing"}
EVIDENCE_KINDS = {"test", "runtime", "contract", "api-capture"}
DRIFT_STATES = {"open", "resolved"}
MARKER_PREFIX = "<!-- POMASTER-GENERATED: frontend-backend-contract-v3;"

DEFAULT_SOURCE = "outputs/handoffs/frontend-to-backend/source"
DEFAULT_CONTRACT = "outputs/handoffs/frontend-to-backend/contract.yaml"
DEFAULT_OPENAPI = "outputs/handoffs/frontend-to-backend/candidate-openapi.yaml"
DEFAULT_MARKDOWN = "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
DEFAULT_RECEIPTS = "outputs/handoffs/frontend-to-backend/sync-receipts"


class HandoffError(ValueError):
    """表示 source、authority、usage 或生成物完整性违反 v3 契约。"""


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def pretty_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def digest_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HandoffError(f"无法读取 JSON-compatible YAML {path}：{exc}") from exc
    if not isinstance(value, dict):
        raise HandoffError(f"{path} 根节点必须是对象")
    return value


def require_text(record: dict[str, Any], key: str, location: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise HandoffError(f"{location}.{key} 必须是非空字符串")
    return value.strip()


def require_sha(value: Any, location: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise HandoffError(f"{location} 必须是 64 位小写 SHA-256")
    return value


def require_id(value: Any, location: str) -> str:
    if not isinstance(value, str) or not STABLE_ID_RE.fullmatch(value):
        raise HandoffError(f"{location} 必须是稳定 ID：{value!r}")
    return value


def require_id_list(value: Any, location: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise HandoffError(f"{location} 必须是{'可空' if allow_empty else '非空'}稳定 ID 列表")
    result = [require_id(item, f"{location}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise HandoffError(f"{location} 含重复 ID")
    return sorted(result)


def require_records(value: Any, location: str, *, allow_empty: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise HandoffError(f"{location} 必须是{'可空' if allow_empty else '非空'}对象列表")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise HandoffError(f"{location}[{index}] 必须是对象")
        record = deepcopy(item)
        require_id(record.get("id"), f"{location}[{index}].id")
        result.append(record)
    result.sort(key=lambda item: item["id"])
    ids = [item["id"] for item in result]
    if len(ids) != len(set(ids)):
        raise HandoffError(f"{location} 含重复 ID")
    return result


def repository_path(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HandoffError(f"{location} 必须是非空仓库相对路径")
    raw = value.replace("\\", "/")
    pure = PurePosixPath(raw)
    if pure.is_absolute() or ":" in pure.parts[0] or any(part in {"", ".", ".."} for part in pure.parts):
        raise HandoffError(f"{location} 必须是安全的仓库相对路径：{value!r}")
    return pure.as_posix()


def is_link_or_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def reject_output_link_chain(project_root: Path, relative: str, role: str) -> None:
    """Reject every existing link/junction node in an owned output path."""

    current = project_root
    for part in PurePosixPath(relative).parts:
        current = current / part
        if os.path.lexists(current) and is_link_or_junction(current):
            raise OutputPathError(f"{role} 不得经过 symlink/junction：{relative}")


def validate_field(field: dict[str, Any], location: str) -> dict[str, Any]:
    result = deepcopy(field)
    for key in ("name", "semantic", "type"):
        require_text(result, key, location)
    if not isinstance(result.get("nullable"), bool):
        raise HandoffError(f"{location}.nullable 必须是布尔值")
    if "enum_ref" in result:
        require_id(result["enum_ref"], f"{location}.enum_ref")
    return result


def _legacy_validate_operation(operation: dict[str, Any], location: str) -> dict[str, Any]:
    result = deepcopy(operation)
    require_text(result, "summary", location)
    method = require_text(result, "method", location).upper()
    if method not in METHODS:
        raise HandoffError(f"{location}.method 不受支持：{method}")
    result["method"] = method
    path = require_text(result, "path", location)
    if not path.startswith("/") or "://" in path:
        raise HandoffError(f"{location}.path 必须是相对服务根的 / 路径")

    for key in ("request_fields", "response_fields"):
        fields = require_records(result.get(key), f"{location}.{key}", allow_empty=True)
        result[key] = [validate_field(field, f"{location}.{key}[{field['id']}]") for field in fields]

    enums = require_records(result.get("enums"), f"{location}.enums", allow_empty=True)
    enum_ids = {item["id"] for item in enums}
    for enum in enums:
        require_text(enum, "name", f"{location}.enums[{enum['id']}]")
        values = enum.get("values")
        if not isinstance(values, list) or not values or not all(isinstance(item, str) and item for item in values):
            raise HandoffError(f"{location}.enums[{enum['id']}].values 必须是非空字符串列表")
    result["enums"] = enums
    for key in ("request_fields", "response_fields"):
        for field in result[key]:
            if field.get("enum_ref") and field["enum_ref"] not in enum_ids:
                raise HandoffError(f"{location}.{key} 引用未知 enum：{field['enum_ref']}")

    errors = require_records(result.get("errors"), f"{location}.errors", allow_empty=False)
    for error in errors:
        error_location = f"{location}.errors[{error['id']}]"
        for key in ("code", "meaning", "frontend_recovery"):
            require_text(error, key, error_location)
        if not isinstance(error.get("http_status"), int):
            raise HandoffError(f"{error_location}.http_status 必须是整数")
    result["errors"] = errors

    for key in ("auth", "permission", "idempotency", "concurrency"):
        value = result.get(key)
        if not isinstance(value, dict):
            raise HandoffError(f"{location}.{key} 必须是对象")
        require_text(value, "policy" if key in {"auth", "permission"} else "strategy", f"{location}.{key}")

    semantic = deepcopy(result)
    semantic.pop("operation_digest", None)
    result["operation_digest"] = digest_bytes(canonical_bytes(semantic))
    return result


def validate_authority(feature: dict[str, Any], location: str) -> None:
    state = feature.get("authority_state")
    if state not in AUTHORITY_STATES:
        raise HandoffError(f"{location}.authority_state 非法：{state!r}")
    authority = feature.get("backend_authority_ref")
    if state == "proposal":
        if authority not in (None, {}):
            raise HandoffError(f"{location} 仍是 proposal，不得携带伪 Backend 批准")
        return
    if not isinstance(authority, dict):
        raise HandoffError(f"{location}.backend_authority_ref 缺少 Backend/API owner 批准")
    role = require_text(authority, "role", f"{location}.backend_authority_ref")
    if role not in AUTHORITY_ROLES:
        raise HandoffError(f"{location}.backend_authority_ref.role 必须是 backend-owner/api-owner，Frontend 不得自批")
    for key in ("accountable_owner", "approval_ref", "approved_at"):
        require_text(authority, key, f"{location}.backend_authority_ref")
    if state == "baseline":
        require_text(authority, "contract_version", f"{location}.backend_authority_ref")
        require_text(authority, "authoritative_source", f"{location}.backend_authority_ref")
        require_sha(authority.get("authoritative_sha256"), f"{location}.backend_authority_ref.authoritative_sha256")
    if state == "changed":
        for key in ("previous_version", "contract_version", "impact", "compatibility", "migration", "rollback"):
            require_text(authority, key, f"{location}.backend_authority_ref")


def validate_usage(
    usage: dict[str, Any],
    location: str,
    operation_digests: dict[str, str],
    evidence_ids: set[str],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    result = deepcopy(usage)
    operation_id = require_id(result.get("operation_id"), f"{location}.operation_id")
    if operation_id not in operation_digests:
        raise HandoffError(f"{location}.operation_id 引用未知 operation：{operation_id}")
    state = result.get("state")
    if state not in USAGE_STATES:
        raise HandoffError(f"{location}.state 非法：{state!r}")
    blockers: list[dict[str, str]] = []
    if state == "planned":
        require_text(result, "planned_ref", location)
        for forbidden in ("file_path", "symbol", "file_sha256", "operation_digest"):
            if forbidden in result:
                raise HandoffError(f"{location} 为 planned，不得声明真实坐标 {forbidden}")
        return result, blockers

    result["file_path"] = repository_path(result.get("file_path"), f"{location}.file_path")
    require_text(result, "symbol", location)
    require_sha(result.get("file_sha256"), f"{location}.file_sha256")
    actual_digest = require_sha(result.get("operation_digest"), f"{location}.operation_digest")
    if actual_digest != operation_digests[operation_id]:
        blockers.append({
            "code": "OPERATION-DIGEST-DRIFT",
            "message": f"{operation_id} 的前端实际 usage 未同步当前字段/枚举/错误/权限契约",
        })
    refs = require_id_list(result.get("evidence_refs"), f"{location}.evidence_refs", allow_empty=state != "verified")
    unknown = sorted(set(refs) - evidence_ids)
    if unknown:
        raise HandoffError(f"{location}.evidence_refs 引用未知 evidence：{', '.join(unknown)}")
    result["evidence_refs"] = refs
    return result, blockers


def _legacy_validate_feature(raw: dict[str, Any], blueprint_sha256: str, expected_id: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    location = f"feature[{expected_id}]"
    if raw.get("schema_version") != 3 or raw.get("document_type") != "frontend-backend-feature-source":
        raise HandoffError(f"{location} 必须是 schema_version=3 的 frontend-backend-feature-source")
    feature_id = require_id(raw.get("feature_id"), f"{location}.feature_id")
    if feature_id != expected_id:
        raise HandoffError(f"{location}.feature_id 与 index/文件名不一致")
    if require_sha(raw.get("blueprint_sha256"), f"{location}.blueprint_sha256") != blueprint_sha256:
        raise HandoffError(f"{location}.blueprint_sha256 与 index 不一致")

    result = deepcopy(raw)
    capability = result.get("capability")
    if not isinstance(capability, dict):
        raise HandoffError(f"{location}.capability 必须是对象")
    require_id(capability.get("id"), f"{location}.capability.id")
    require_text(capability, "summary", f"{location}.capability")
    require_text(capability, "requested_owner", f"{location}.capability")
    for key in ("business_task_ids", "page_scene_ids", "acceptance_ids"):
        capability[key] = require_id_list(capability.get(key), f"{location}.capability.{key}")

    validate_authority(result, location)
    implementation_state = result.get("implementation_state")
    if implementation_state not in IMPLEMENTATION_STATES:
        raise HandoffError(f"{location}.implementation_state 非法：{implementation_state!r}")

    transport = result.get("transport")
    if not isinstance(transport, dict):
        raise HandoffError(f"{location}.transport 必须是对象")
    operations = require_records(transport.get("operations"), f"{location}.transport.operations")
    normalized_operations = [validate_operation(item, f"{location}.transport.operations[{item['id']}]") for item in operations]
    transport["operations"] = normalized_operations
    operation_digests = {item["id"]: item["operation_digest"] for item in normalized_operations}

    evidence = require_records(result.get("integration_evidence"), f"{location}.integration_evidence", allow_empty=True)
    for item in evidence:
        item_location = f"{location}.integration_evidence[{item['id']}]"
        if item.get("kind") not in EVIDENCE_KINDS:
            raise HandoffError(f"{item_location}.kind 非法：{item.get('kind')!r}")
        for key in ("reference", "verified_at", "version_or_sha256"):
            require_text(item, key, item_location)
    evidence_ids = {item["id"] for item in evidence}

    usages = require_records(result.get("frontend_usage"), f"{location}.frontend_usage", allow_empty=implementation_state in {"missing"})
    blockers: list[dict[str, str]] = []
    normalized_usages: list[dict[str, Any]] = []
    for usage in usages:
        normalized, usage_blockers = validate_usage(
            usage,
            f"{location}.frontend_usage[{usage['id']}]",
            operation_digests,
            evidence_ids,
        )
        for blocker in usage_blockers:
            blocker["feature_id"] = feature_id
        blockers.extend(usage_blockers)
        normalized_usages.append(normalized)

    drift = require_records(result.get("drift"), f"{location}.drift", allow_empty=True)
    for item in drift:
        item_location = f"{location}.drift[{item['id']}]"
        for key in ("aspect", "expected", "actual", "impact", "owner"):
            require_text(item, key, item_location)
        if item.get("resolution_state") not in DRIFT_STATES:
            raise HandoffError(f"{item_location}.resolution_state 必须是 open/resolved")
        if item["resolution_state"] == "open":
            blockers.append({
                "code": "UNRESOLVED-CONTRACT-DRIFT",
                "feature_id": feature_id,
                "message": f"{item['id']} 尚未解决：{item['impact']}",
            })

    usage_states = {item["state"] for item in normalized_usages}
    if implementation_state == "planned" and usage_states - {"planned"}:
        raise HandoffError(f"{location} 为 planned，但 frontend_usage 声称已有实现")
    if implementation_state == "verified":
        if not normalized_usages or usage_states != {"verified"}:
            raise HandoffError(f"{location} 为 verified 时所有 frontend_usage 必须 verified")
        covered = {item["operation_id"] for item in normalized_usages}
        missing = sorted(set(operation_digests) - covered)
        if missing:
            raise HandoffError(f"{location} verified 未覆盖 operation：{', '.join(missing)}")
        if not evidence:
            raise HandoffError(f"{location} verified 必须携带 integration_evidence")
    if implementation_state in {"stale", "missing"}:
        blockers.append({
            "code": "IMPLEMENTATION-NOT-CURRENT",
            "feature_id": feature_id,
            "message": f"implementation_state={implementation_state}，必须先同步前端实现与交接",
        })

    result["capability"] = capability
    result["transport"] = transport
    result["frontend_usage"] = sorted(normalized_usages, key=lambda item: item["id"])
    result["integration_evidence"] = evidence
    result["drift"] = drift
    return result, blockers


def validate_operation(operation: dict[str, Any], location: str) -> dict[str, Any]:
    """Compatibility export backed by the shared authoritative model."""

    try:
        return validate_contract_operation(operation, location)
    except ContractModelError as exc:
        raise HandoffError(str(exc)) from exc


def validate_feature(
    raw: dict[str, Any], blueprint_sha256: str, expected_id: str
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Compatibility export backed by the shared authoritative model."""

    try:
        return validate_contract_feature(raw, blueprint_sha256, expected_id)
    except ContractModelError as exc:
        raise HandoffError(str(exc)) from exc


def feature_source_digest(features: Iterable[dict[str, Any]]) -> str:
    ordered = sorted((deepcopy(item) for item in features), key=lambda item: item["feature_id"])
    return digest_bytes(canonical_bytes(ordered))


def load_source_bundle(source_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, str]]]:
    index_path = source_root / "index.yaml"
    if index_path.is_symlink():
        raise HandoffError("source/index.yaml 不得是符号链接")
    try:
        index = load_contract_object(index_path)
    except ContractModelError as exc:
        raise HandoffError(str(exc)) from exc
    try:
        index = validate_contract_index(index)
    except ContractModelError as exc:
        raise HandoffError(str(exc)) from exc
    blueprint_sha256 = index["blueprint_sha256"]
    feature_ids = index["feature_ids"]
    declared_digest = index["source_digest"]

    expected_names = {"index.yaml", *(f"{feature_id}.yaml" for feature_id in feature_ids)}
    actual_names = {path.name for path in source_root.glob("*.yaml") if path.is_file()}
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)
        extra = sorted(actual_names - expected_names)
        raise HandoffError(f"source index/file 不一致；missing={missing} extra={extra}")

    feature_paths = [source_root / f"{feature_id}.yaml" for feature_id in feature_ids]
    if any(path.is_symlink() for path in feature_paths):
        raise HandoffError("feature source 不得是符号链接")
    try:
        raw_features = [load_contract_object(path) for path in feature_paths]
    except ContractModelError as exc:
        raise HandoffError(str(exc)) from exc
    calculated_digest = feature_source_digest(raw_features)
    if declared_digest != calculated_digest:
        raise HandoffError(
            f"source/index.yaml.source_digest 不匹配；declared={declared_digest} calculated={calculated_digest}"
        )

    normalized: list[dict[str, Any]] = []
    blockers: list[dict[str, str]] = []
    for feature_id, raw in zip(feature_ids, raw_features):
        feature, feature_blockers = validate_feature(raw, blueprint_sha256, feature_id)
        normalized.append(feature)
        blockers.extend(feature_blockers)
    index = deepcopy(index)
    index["feature_ids"] = feature_ids
    return index, normalized, sorted(blockers, key=lambda item: (item.get("feature_id", ""), item["code"], item["message"]))


def aggregate_authority(states: set[str]) -> str:
    if not states or "proposal" in states:
        return "proposal"
    if "changed" in states:
        return "changed"
    if "confirmed" in states:
        return "confirmed"
    return "baseline"


def aggregate_implementation(states: set[str]) -> str:
    for state in ("missing", "stale", "planned", "discovered", "verified"):
        if state in states:
            return state
    return "planned"


def _openapi_schema(field: dict[str, Any], enums: dict[str, dict[str, Any]]) -> dict[str, Any]:
    raw_type = str(field.get("type", "string")).casefold()
    type_map = {
        "str": "string", "string": "string", "uuid": "string", "date": "string",
        "datetime": "string", "timestamp": "string", "int": "integer", "integer": "integer",
        "number": "number", "float": "number", "decimal": "number", "bool": "boolean",
        "boolean": "boolean", "array": "array", "object": "object",
    }
    schema: dict[str, Any] = {
        "type": [type_map.get(raw_type, "string"), "null"] if field.get("nullable") else type_map.get(raw_type, "string"),
        "description": field["semantic"],
        "x-pomaster-field-id": field["id"],
    }
    if raw_type not in type_map:
        schema["x-pomaster-source-type"] = field.get("type")
    if field.get("format"):
        schema["format"] = field["format"]
    if field.get("enum_ref") in enums:
        schema["enum"] = enums[field["enum_ref"]]["values"]
    for key in ("unit", "precision", "scale", "source", "editability", "sensitivity", "legacy_alias"):
        if field.get(key) is not None:
            schema[f"x-pomaster-{key.replace('_', '-')}"] = field[key]
    return schema


def compile_candidate_openapi(index: dict[str, Any], features: list[dict[str, Any]]) -> dict[str, Any]:
    """Compile a complete proposal-labelled OpenAPI 3.1 document."""

    contract_id = index.get("contract_id") or f"CONTRACT-HANDOFF-{index['source_digest'][:12].upper()}"
    version = index.get("proposal_version") or "legacy-v3"
    paths: dict[str, Any] = {}
    for feature in sorted(features, key=lambda item: item["feature_id"]):
        for operation in feature["transport"]["operations"]:
            enums = {item["id"]: item for item in operation["enums"]}
            path_parameters = []
            body_fields = []
            for field in operation["request_fields"]:
                if "{" + field["name"] + "}" in operation["path"]:
                    path_parameters.append({
                        "name": field["name"], "in": "path", "required": True,
                        "description": field["semantic"], "schema": _openapi_schema(field, enums),
                        "x-pomaster-field-id": field["id"],
                    })
                else:
                    body_fields.append(field)
            success_schema = {
                "type": "object",
                "properties": {item["name"]: _openapi_schema(item, enums) for item in operation["response_fields"]},
                "required": [item["name"] for item in operation["response_fields"] if not item["nullable"]],
                "additionalProperties": False,
            }
            responses: dict[str, Any] = {
                "200": {
                    "description": "Candidate successful response",
                    "content": {"application/json": {"schema": success_schema}},
                }
            }
            for error in operation["errors"]:
                responses[str(error["http_status"])] = {
                    "description": error["meaning"],
                    "x-pomaster-error-id": error["id"],
                    "x-pomaster-error-code": error["code"],
                    "x-pomaster-frontend-recovery": error["frontend_recovery"],
                }
            operation_object: dict[str, Any] = {
                "operationId": operation["id"],
                "summary": operation["summary"],
                "parameters": path_parameters,
                "responses": responses,
                "security": [{"pomasterAuth": []}],
                "x-pomaster-feature-id": feature["feature_id"],
                "x-pomaster-operation-digest": operation["operation_digest"],
                "x-pomaster-scope": operation.get("scope", "current"),
                "x-pomaster-authority-state": feature["authority_state"],
            }
            if body_fields:
                operation_object["requestBody"] = {
                    "required": True,
                    "content": {"application/json": {"schema": {
                        "type": "object",
                        "properties": {item["name"]: _openapi_schema(item, enums) for item in body_fields},
                        "required": [item["name"] for item in body_fields if not item["nullable"]],
                        "additionalProperties": False,
                    }}},
                }
            paths.setdefault(operation["path"], {})[operation["method"].lower()] = operation_object
    return {
        "openapi": "3.1.1",
        "jsonSchemaDialect": "https://json-schema.org/draft/2020-12/schema",
        "info": {
            "title": "PoMaster frontend proposal - candidate API (not a backend baseline)",
            "version": version,
            "description": "Frontend-authored candidate transport. Backend/API authority must review it separately.",
        },
        "paths": {key: paths[key] for key in sorted(paths)},
        "components": {"securitySchemes": {"pomasterAuth": {"type": "http", "scheme": "bearer"}}, "schemas": {}},
        "x-pomaster-proposal": {
            "producer_role": "frontend", "authority_state": "proposal", "contract_id": contract_id,
            "version": version, "blueprint_sha256": index["blueprint_sha256"],
            "source_digest": index["source_digest"], "scope_ids": index["feature_ids"],
        },
    }


API_REQUIREMENT_REGISTRY_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"


def _no_requirement_traceability(reason: str) -> dict[str, Any]:
    """Build an empty traceability block when the registry is absent/unreadable."""
    return {
        "registry_path": API_REQUIREMENT_REGISTRY_PATH,
        "registry_present": False,
        "accepted_requirement_ids": [],
        "accepted_count": 0,
        "total_count": 0,
        "by_type": {},
        "coverage": reason,
    }


def _load_api_requirement_traceability(project_root: Path) -> dict[str, Any]:
    """Load ACCEPTED API requirements from the api-requirement-registry.

    The API Requirement Registry is the frontend-owned layer between page
    composition and the backend contract (log-20260731 section 3). Only ACCEPTED
    requirements (backend-confirmed) may feed ``frontend-backend-contract``, so
    this traceability wires the registry's ACCEPTED ids into the contract.

    Coverage semantics:
    - ``complete``: every requirement in the registry is ACCEPTED.
    - ``partial``:  some requirements are ACCEPTED, some are not yet accepted.
    - ``none``:     no requirement is ACCEPTED yet (all DRAFT/PROPOSED/etc.).
    - ``no-registry``: the registry file is absent or unreadable.

    This is informational traceability (联动); it does not add a new blocker.
    """
    registry_path = project_root.joinpath(*PurePosixPath(API_REQUIREMENT_REGISTRY_PATH).parts)
    if not registry_path.is_file():
        return _no_requirement_traceability("no-registry")
    try:
        registry = load_contract_object(registry_path)
    except ContractModelError:
        return _no_requirement_traceability("no-registry")
    requirements = registry.get("requirements") if isinstance(registry, dict) else None
    if not isinstance(requirements, list):
        requirements = []
    accepted: list[str] = []
    by_type: dict[str, int] = {}
    total = 0
    for requirement in requirements:
        if not isinstance(requirement, dict):
            continue
        total += 1
        if requirement.get("status") == "ACCEPTED":
            req_id = requirement.get("id")
            if isinstance(req_id, str) and req_id:
                accepted.append(req_id)
            req_type = requirement.get("type")
            if isinstance(req_type, str) and req_type:
                by_type[req_type] = by_type.get(req_type, 0) + 1
    accepted.sort()
    if total == 0:
        coverage = "no-registry"
    elif len(accepted) == total:
        coverage = "complete"
    elif accepted:
        coverage = "partial"
    else:
        coverage = "none"
    return {
        "registry_path": API_REQUIREMENT_REGISTRY_PATH,
        "registry_present": True,
        "accepted_requirement_ids": accepted,
        "accepted_count": len(accepted),
        "total_count": total,
        "by_type": dict(sorted(by_type.items())),
        "coverage": coverage,
    }


def compile_contract(
    index: dict[str, Any],
    features: list[dict[str, Any]],
    task_id: str,
    review_range: str,
    blockers: list[dict[str, str]],
    responsibility_binding: dict[str, Any] | None = None,
    api_requirement_traceability: dict[str, Any] | None = None,
) -> dict[str, Any]:
    authority = aggregate_authority({item["authority_state"] for item in features})
    implementation = aggregate_implementation({item["implementation_state"] for item in features})
    integration_ready = bool(features) and not blockers and all(
        item["authority_state"] in {"confirmed", "baseline"}
        and item["implementation_state"] == "verified"
        for item in features
    )
    candidate_openapi = compile_candidate_openapi(index, features)
    candidate_openapi_sha256 = digest_bytes(pretty_bytes(candidate_openapi))
    traceability = api_requirement_traceability or _no_requirement_traceability("no-registry")
    contract = {
        "schema_version": 3,
        "document_type": "frontend-backend-contract",
        "producer_role": "frontend",
        "blueprint_sha256": index["blueprint_sha256"],
        "source_digest": index["source_digest"],
        "contract_id": index.get("contract_id") or f"CONTRACT-HANDOFF-{index['source_digest'][:12].upper()}",
        "proposal_version": index.get("proposal_version") or "legacy-v3",
        "feature_ids": index["feature_ids"],
        "authority_state": authority,
        "implementation_state": implementation,
        "backend_authority_ref": [
            {"feature_id": item["feature_id"], **deepcopy(item["backend_authority_ref"])}
            for item in features
            if isinstance(item.get("backend_authority_ref"), dict) and item["backend_authority_ref"]
        ],
        "compiled_context": {"task_id": task_id, "review_range": review_range},
        "features": features,
        "candidate_openapi": {"path": DEFAULT_OPENAPI, "sha256": candidate_openapi_sha256, "state": "proposal"},
        "responsibility_binding": responsibility_binding,
        "api_requirement_traceability": traceability,
        "readiness": {
            **proposal_readiness(features),
            "responsibility_denominator_current": responsibility_binding is not None,
            "responsibility_coverage_complete": responsibility_binding is not None,
            "backend_responsibility_handoff_complete": responsibility_binding is not None and not any(
                item.get("code") in {
                    "MISSING-BACKEND-RESPONSIBILITY",
                    "ORPHAN-HANDOFF-RESPONSIBILITY",
                }
                for item in blockers
            ),
            "backend_review_complete": authority in {"confirmed", "baseline", "changed"},
            "authority_ready": authority in {"confirmed", "baseline"},
            "frontend_implementation_verified": implementation == "verified",
            "provider_integration_verified": integration_ready,
            "api_requirement_coverage": traceability["coverage"],
            "release_ready": integration_ready,
        },
        "handoff_status": {
            "synced": not blockers,
            "integration_ready": integration_ready,
            "closeout_blocked": bool(blockers),
            "blockers": blockers,
            "rule": "Backend 未确认只阻止相应联调/发布；usage drift、stale/missing 或未解决 drift 阻止 closeout",
        },
    }
    contract["proposal_binding"] = proposal_binding(contract, candidate_openapi_sha256)
    return contract


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(contract: dict[str, Any]) -> bytes:
    lines = [
        f"{MARKER_PREFIX} source-digest={contract['source_digest']} -->",
        "# 前端到后端能力与接口交接",
        "",
        "> 本文由模块化机器 source 确定性编译，请维护 `source/**`，不要直接修改本文。",
        "",
        "## 交接摘要",
        "",
        f"- BP SHA-256：`{contract['blueprint_sha256']}`",
        f"- Source digest：`{contract['source_digest']}`",
        f"- Proposal ID / version：`{contract['proposal_binding']['contract_id']}` / `{contract['proposal_binding']['version']}`",
        f"- Proposal SHA-256：`{contract['proposal_binding']['sha256']}`",
        f"- Candidate OpenAPI：`{contract['candidate_openapi']['path']}` / `{contract['candidate_openapi']['sha256']}`（仅为前端提案，不是后端基线）",
        f"- Task：`{contract['compiled_context']['task_id']}`",
        f"- Review range：`{contract['compiled_context']['review_range']}`",
        f"- Authority：`{contract['authority_state']}`",
        f"- Implementation：`{contract['implementation_state']}`",
        f"- 联调/发布就绪：`{'是' if contract['handoff_status']['integration_ready'] else '否'}`",
        "",
    ]
    readiness = contract["readiness"]
    lines.extend([
        "## 多维就绪度",
        "",
        "| 维度 | 状态 |",
        "| --- | --- |",
        f"| 提案完整度 | `{'ready' if readiness['proposal_complete'] else 'needs-input'}` |",
        f"| 后端评审完整度 | `{'ready' if readiness['backend_review_complete'] else 'pending'}` |",
        f"| 权威基线 | `{'ready' if readiness['authority_ready'] else 'pending'}` |",
        f"| 前端实现证据 | `{'verified' if readiness['frontend_implementation_verified'] else 'pending'}` |",
        f"| Provider/联调证据 | `{'verified' if readiness['provider_integration_verified'] else 'pending'}` |",
        f"| 发布就绪 | `{'ready' if readiness['release_ready'] else 'blocked'}` |",
        "",
    ])
    if readiness["semantic_gaps"]:
        lines.append("- 尚未显式声明的操作语义：" + "、".join(f"`{item}`" for item in readiness["semantic_gaps"]))
    if readiness["architecture_dimension_gaps"]:
        lines.append("- 尚未记录的架构维度：" + "、".join(f"`{item}`" for item in readiness["architecture_dimension_gaps"]))
    if readiness["decision_request_gaps"]:
        lines.append("- 尚未形成负责人问题队列的 feature：" + "、".join(f"`{item}`" for item in readiness["decision_request_gaps"]))
    lines.append("")
    traceability = contract.get("api_requirement_traceability") or {}
    if traceability:
        coverage = traceability.get("coverage", "no-registry")
        accepted_ids = traceability.get("accepted_requirement_ids", [])
        lines.extend([
            "## API 需求追溯（联动 api-requirement-registry）",
            "",
            f"- Registry：`{traceability.get('registry_path', API_REQUIREMENT_REGISTRY_PATH)}`",
            f"- Registry present：`{traceability.get('registry_present', False)}`",
            f"- ACCEPTED 需求数：`{traceability.get('accepted_count', 0)}` / `{traceability.get('total_count', 0)}`",
            f"- Coverage：`{coverage}`",
        ])
        by_type = traceability.get("by_type") or {}
        if by_type:
            lines.append("- 按类型（ACCEPTED）：" + "、".join(f"`{key}`={value}" for key, value in by_type.items()))
        if accepted_ids:
            lines.append("- ACCEPTED 需求 id：" + "、".join(f"`{item}`" for item in accepted_ids))
        lines.append("")
    blockers = contract["handoff_status"]["blockers"]
    if blockers:
        lines.extend(["## 当前阻断", ""])
        for item in blockers:
            prefix = f"[{item['feature_id']}] " if item.get("feature_id") else ""
            lines.append(f"- `{item['code']}`：{prefix}{item['message']}")
        lines.append("")

    for feature in contract["features"]:
        capability = feature["capability"]
        lines.extend([
            f"## {feature['feature_id']} — {capability['summary']}",
            "",
            f"- Capability：`{capability['id']}`",
            f"- Authority：`{feature['authority_state']}`",
            f"- Implementation：`{feature['implementation_state']}`",
            f"- Requested owner：{capability['requested_owner']}",
            f"- Business tasks：{', '.join(f'`{item}`' for item in capability['business_task_ids'])}",
            f"- Page/scenes：{', '.join(f'`{item}`' for item in capability['page_scene_ids'])}",
            f"- Acceptance：{', '.join(f'`{item}`' for item in capability['acceptance_ids'])}",
            "",
            "### 候选 transport contract",
            "",
            "| Operation | Method/path | Request fields | Response fields | 权限 | Digest |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for operation in feature["transport"]["operations"]:
            request_fields = ", ".join(item["name"] for item in operation["request_fields"]) or "无"
            response_fields = ", ".join(item["name"] for item in operation["response_fields"]) or "无"
            lines.append(
                f"| `{operation['id']}` {_cell(operation['summary'])} | `{operation['method']} {operation['path']}` | "
                f"{_cell(request_fields)} | {_cell(response_fields)} | {_cell(operation['permission']['policy'])} | "
                f"`{operation['operation_digest']}` |"
            )
        for operation in feature["transport"]["operations"]:
            lines.extend(["", f"#### {operation['id']} 字段、枚举与错误", ""])
            for label, key in (("请求字段", "request_fields"), ("响应字段", "response_fields")):
                fields = operation[key]
                if fields:
                    lines.append(f"- {label}：" + "；".join(
                        f"`{item['name']}` (`{item['type']}`，{'可空' if item['nullable'] else '不可空'})：{item['semantic']}"
                        for item in fields
                    ))
                else:
                    lines.append(f"- {label}：无")
            if operation["enums"]:
                lines.append("- 枚举：" + "；".join(
                    f"`{item['id']}`={','.join(item['values'])}" for item in operation["enums"]
                ))
            else:
                lines.append("- 枚举：无")
            lines.append("- 错误：" + "；".join(
                f"`{item['code']}`({item['http_status']}) {item['meaning']}；前端恢复：{item['frontend_recovery']}"
                for item in operation["errors"]
            ))
            lines.append(f"- 认证：{operation['auth']['policy']}；权限：{operation['permission']['policy']}")
            lines.append(f"- 幂等：{operation['idempotency']['strategy']}；并发：{operation['concurrency']['strategy']}")

        lines.extend(["", "### 架构维度决定", ""])
        if feature.get("architecture_decisions"):
            lines.extend([
                "| ID | 维度 | 适用性 | 观察 | 选择/状态 | 负责人 | 决定引用 | 复审触发器 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ])
            for decision in feature["architecture_decisions"]:
                lines.append(
                    f"| `{decision['id']}` | `{decision['dimension']}` | `{decision['applicability']}` | "
                    f"{_cell(decision['current_observed_state'])} | `{decision.get('selected_value') or '-'} / {decision['decision_state']}` | "
                    f"{_cell(decision['accountable_owner'])} | `{decision.get('decision_ref') or '-'}` | {_cell(decision['reassessment_trigger'])} |"
                )
        else:
            lines.append("- 未记录架构维度；仓库观察不能自动成为规范性架构决定。")
        if feature.get("candidate_boundary"):
            boundary = feature["candidate_boundary"]
            lines.append(
                f"- 候选边界：`{boundary['role']}` / `{boundary['decision_state']}`；备选："
                + "、".join(f"`{item}`" for item in boundary["alternatives"])
                + f"；请求负责人：{boundary['requested_owner']}。边界接受不会自动批准 API 字段。"
            )

        lines.extend(["", "### 前端实际 usage", ""])
        if feature["frontend_usage"]:
            for usage in feature["frontend_usage"]:
                if usage["state"] == "planned":
                    coordinate = f"计划引用 `{usage['planned_ref']}`"
                else:
                    coordinate = f"`{usage['file_path']}#{usage['symbol']}`"
                lines.append(f"- `{usage['id']}` → `{usage['operation_id']}`：`{usage['state']}`，{coordinate}")
        else:
            lines.append("- 尚无前端 usage；当前状态为 missing。")

        lines.extend(["", "### Backend authority 与集成证据", ""])
        authority_ref = feature.get("backend_authority_ref")
        if authority_ref:
            lines.append(
                f"- `{authority_ref['role']}` {authority_ref['accountable_owner']}，批准引用：`{authority_ref['approval_ref']}`"
            )
        else:
            lines.append("- 当前仅为 Frontend proposal，等待 Backend/API owner 确认。")
        if feature["integration_evidence"]:
            for evidence in feature["integration_evidence"]:
                lines.append(f"- `{evidence['id']}`：{evidence['kind']} / `{evidence['reference']}` / {evidence['verified_at']}")
        else:
            lines.append("- 尚无集成证据。")

        lines.extend(["", "### Drift", ""])
        if feature["drift"]:
            for drift in feature["drift"]:
                lines.append(
                    f"- `{drift['id']}` `{drift['resolution_state']}`：{drift['aspect']}；期望：{drift['expected']}；"
                    f"实际：{drift['actual']}；影响：{drift['impact']}"
                )
        else:
            lines.append("- 未登记 drift。")
        lines.append("")
    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def receipt_document(
    *,
    blueprint_sha256: str,
    task_id: str,
    review_range: str,
    decision: str,
    source_digest: str,
    changed_outputs: list[str],
    blockers: list[dict[str, str]],
    contract_sha256: str | None,
    markdown_sha256: str | None,
    lifecycle_state: str,
    affected_stable_ids: list[str],
    candidate_openapi_sha256: str | None = None,
    responsibility_binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 3,
        "document_type": "frontend-backend-sync-receipt",
        "blueprint_sha256": blueprint_sha256,
        "task_id": task_id,
        "review_range": review_range,
        "lane": "backend-handoff",
        "state": lifecycle_state,
        "decision": decision,
        "source_digest": source_digest,
        "affected_stable_ids": sorted(affected_stable_ids),
        "changed_outputs": changed_outputs,
        "validations": [
            "backend-source-digest-current",
            "frontend-usage-contract-reconciled",
            "action-responsibility-denominator-current",
        ],
        "evidence": [f"sha256:{source_digest}"],
        "blockers": blockers,
        "compiled_hashes": {
            "contract_sha256": contract_sha256,
            "markdown_sha256": markdown_sha256,
            "candidate_openapi_sha256": candidate_openapi_sha256,
        },
        "responsibility_binding": responsibility_binding,
    }


def current_responsibility_binding(
    project_root: Path,
    features: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    matrix_path, matrix = load_current_matrix(project_root, require_complete=True)
    binding, blockers = validate_handoff_responsibility_bindings(matrix, features)
    return {
        **binding,
        "path": RESPONSIBILITY_MATRIX_PATH,
        "artifact_sha256": truth_digest_bytes(matrix_path.read_bytes()),
    }, blockers


def lifecycle_handoff_state(contract: dict[str, Any] | None, blockers: list[dict[str, str]]) -> str:
    if blockers:
        return "drifted"
    if contract is None:
        return "not-applicable"
    if contract.get("handoff_status", {}).get("integration_ready"):
        return "integration-verified"
    authority = contract.get("authority_state")
    if authority == "baseline":
        return "baseline"
    if authority == "confirmed":
        return "confirmed"
    if authority == "changed":
        return "controlled-change"
    return "proposal-synced"


def validate_staged(path: Path, payload: bytes) -> None:
    if path.suffix == ".md":
        if not payload.decode("utf-8").startswith("<!-- POMASTER-GENERATED:"):
            raise HandoffError(f"staged Markdown 缺少生成标记：{path}")
    else:
        value = json.loads(payload.decode("utf-8"))
        if not isinstance(value, dict):
            raise HandoffError(f"staged machine output 不是对象：{path}")


def require_regular_output_node(path: Path, role: str) -> None:
    if not os.path.lexists(path):
        return
    if is_link_or_junction(path) or not path.is_file():
        raise HandoffError(f"{role} 必须是普通文件或不存在：{path}")


def cleanup_regular_temp(path: Path) -> None:
    try:
        if os.path.lexists(path) and not is_link_or_junction(path) and path.is_file():
            path.unlink()
    except OSError:
        pass


def _restore_backups(backups: dict[Path, Path]) -> list[str]:
    """Restore every backup, keeping on disk the ones that could not be restored.

    A backup that fails to move back is the only remaining copy of the prior
    bytes, so it is dropped from *backups* to take it out of the caller's
    cleanup set.  Returns one description per stranded original.
    """

    stranded: list[str] = []
    for target, backup in list(backups.items()):
        if not backup.exists():
            continue
        try:
            os.replace(backup, target)
        except OSError as restore_error:
            backups.pop(target, None)
            stranded.append(f"{target.absolute()} <- {backup.absolute()} ({restore_error})")
    return stranded


def _stranded_message(stranded: list[str]) -> str:
    return (
        "回滚失败：原件未能移回，但字节完好保存在下列备份路径，请手工移回后再重试"
        "（the prior bytes survive at the listed backup paths; restore it manually "
        "before retrying, and do not delete them）: " + "; ".join(stranded)
    )


def atomic_replace_many(payloads: dict[Path, bytes]) -> None:
    """Stage every changed payload, then replace all targets in one rollback boundary."""

    for target in payloads:
        require_regular_output_node(target, "backend handoff 输出目标")
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    replaced: list[Path] = []
    try:
        for target, payload in payloads.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_stage = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
            stage = Path(raw_stage)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            validate_staged(target, payload)
            staged[target] = stage

        for target in payloads:
            require_regular_output_node(target, "backend handoff 输出目标")
            if os.path.lexists(target):
                fd, raw_backup = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".backup", dir=target.parent)
                os.close(fd)
                backup = Path(raw_backup)
                backup.unlink()
                os.replace(target, backup)
                backups[target] = backup
                try:
                    require_regular_output_node(backup, "backend handoff rollback backup")
                except Exception:
                    os.replace(backup, target)
                    backups.pop(target, None)
                    raise
            os.replace(staged[target], target)
            replaced.append(target)
    except Exception as exc:
        for target in reversed(replaced):
            target.unlink(missing_ok=True)
        stranded = _restore_backups(backups)
        if stranded:
            raise HandoffError(_stranded_message(stranded)) from exc
        raise
    finally:
        for stage in staged.values():
            cleanup_regular_temp(stage)
        for backup in backups.values():
            cleanup_regular_temp(backup)


def existing_receipts(receipts_root: Path) -> list[dict[str, Any]]:
    if not receipts_root.exists():
        return []
    result = []
    for path in sorted(receipts_root.glob("*.yaml"), key=lambda item: item.name.casefold()):
        if path.is_symlink():
            continue
        try:
            value = load_object(path)
        except HandoffError:
            continue
        if value.get("document_type") == "frontend-backend-sync-receipt":
            result.append(value)
    return result


def current_outputs_are_trusted(
    contract_path: Path,
    markdown_path: Path,
    receipts_root: Path,
    openapi_path: Path | None = None,
) -> bool:
    if not contract_path.exists() and not markdown_path.exists():
        return True
    if not contract_path.exists() or not markdown_path.exists():
        return False
    current_contract = digest_bytes(contract_path.read_bytes())
    current_markdown = digest_bytes(markdown_path.read_bytes())
    current_openapi = digest_bytes(openapi_path.read_bytes()) if openapi_path is not None and openapi_path.is_file() else None
    for receipt in existing_receipts(receipts_root):
        hashes = receipt.get("compiled_hashes")
        if (
            isinstance(hashes, dict)
            and hashes.get("contract_sha256") == current_contract
            and hashes.get("markdown_sha256") == current_markdown
            and (openapi_path is None or hashes.get("candidate_openapi_sha256") == current_openapi)
        ):
            return True
    return False


def raw_source_digest(source_root: Path) -> str:
    if not source_root.exists():
        return digest_bytes(canonical_bytes([]))
    entries = []
    for path in sorted(source_root.glob("*.yaml"), key=lambda item: item.name.casefold()):
        entries.append({"path": path.name, "sha256": digest_bytes(path.read_bytes())})
    return digest_bytes(canonical_bytes(entries))


def resolve_targets(
    project_root: Path, args: argparse.Namespace, source_root: Path
) -> tuple[Path, str, Path, str, Path, str, Path, str, Path]:
    contract_path, contract_rel = resolve_output_path(
        project_root,
        args.contract_output,
        allowed_roots=(DEFAULT_CONTRACT,),
    )
    markdown_path, markdown_rel = resolve_output_path(
        project_root,
        args.markdown_output,
        allowed_roots=(DEFAULT_MARKDOWN,),
    )
    openapi_path, openapi_rel = resolve_output_path(
        project_root,
        args.openapi_output,
        allowed_roots=(DEFAULT_OPENAPI,),
    )
    receipt_rel = f"{args.receipts_root.rstrip('/')}/{args.task_id}.yaml"
    receipt_path, receipt_rel = resolve_output_path(
        project_root,
        receipt_rel,
        allowed_roots=(DEFAULT_RECEIPTS,),
    )
    expected_receipt = f"{DEFAULT_RECEIPTS}/{args.task_id}.yaml"
    exact = (
        (contract_rel, DEFAULT_CONTRACT, "contract output"),
        (markdown_rel, DEFAULT_MARKDOWN, "Markdown output"),
        (openapi_rel, DEFAULT_OPENAPI, "candidate OpenAPI output"),
        (receipt_rel, expected_receipt, "sync receipt output"),
    )
    for relative, expected, role in exact:
        if relative != expected:
            raise OutputPathError(f"{role} 仅允许 exact owner path：{expected}")
        reject_output_link_chain(project_root, relative, role)
    for target in (contract_path, markdown_path, openapi_path, receipt_path):
        if target == source_root or source_root in target.parents:
            raise OutputPathError(
                "frontend-to-backend 输出不得与 source root 或其子项重叠："
                + target.relative_to(project_root).as_posix()
            )
    if len({contract_path, markdown_path, openapi_path, receipt_path}) != 4:
        raise OutputPathError("contract、OpenAPI、Markdown 与 receipt 目标不得重叠")
    receipts_root = receipt_path.parent
    return (
        contract_path, contract_rel, markdown_path, markdown_rel,
        openapi_path, openapi_rel, receipt_path, receipt_rel, receipts_root,
    )


def run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    project_root = args.project_root.resolve()
    if not TASK_ID_RE.fullmatch(args.task_id):
        raise HandoffError("task_id 只能包含字母、数字、点、下划线和连字符，最长 128 字符")
    if not args.review_range.strip():
        raise HandoffError("review_range 必须是非空字符串")
    source_root, _ = resolve_output_path(
        project_root,
        args.source_root,
        allowed_roots=("outputs/handoffs/frontend-to-backend/source",),
    )
    actual_source = source_root.relative_to(project_root).as_posix()
    if actual_source != "outputs/handoffs/frontend-to-backend/source" and not actual_source.startswith(
        "outputs/handoffs/frontend-to-backend/source/"
    ):
        raise OutputPathError(f"source root 经符号链接解析后逃逸：{actual_source}")
    (
        contract_path, contract_rel, markdown_path, markdown_rel,
        openapi_path, openapi_rel, receipt_path, receipt_rel, receipts_root,
    ) = resolve_targets(
        project_root, args, source_root
    )

    if args.no_relevant_impact:
        empty_digest = digest_bytes(canonical_bytes([]))
        current_contract: dict[str, Any] | None = None
        feature_ids: list[str] = []
        features: list[dict[str, Any]] = []
        if source_root.exists():
            index, features, blockers = load_source_bundle(source_root)
            feature_ids = [str(item["feature_id"]) for item in features]
            if blockers:
                raise HandoffError("source 已含未解决 drift/stale，不能声明 no_relevant_impact")
            source_digest = index["source_digest"]
            blueprint_sha256 = index["blueprint_sha256"]
            if features:
                if not contract_path.exists():
                    raise HandoffError("存在 backend source 但 contract 尚未编译，不能声明 no_relevant_impact")
                current_contract = load_object(contract_path)
                if current_contract.get("source_digest") != source_digest:
                    raise HandoffError("backend source digest 已变化，不能声明 no_relevant_impact")
        else:
            if contract_path.exists():
                raise HandoffError("已有 contract 但 source 缺失，不能声明 no_relevant_impact")
            blueprint_sha256 = require_sha(args.blueprint_sha256, "--blueprint-sha256")
            source_digest = empty_digest
        responsibility_binding, coverage_blockers = current_responsibility_binding(
            project_root, features
        )
        if coverage_blockers:
            raise HandoffError(
                "no_relevant_impact conflicts with current backend responsibilities: "
                + "; ".join(item["message"] for item in coverage_blockers)
            )
        if current_contract is not None:
            if current_contract.get("responsibility_binding") != responsibility_binding:
                raise HandoffError(
                    "backend responsibility matrix changed; recompile the handoff before no_relevant_impact"
                )
        if not current_outputs_are_trusted(
            contract_path, markdown_path, receipts_root,
            openapi_path if current_contract is not None else None,
        ):
            raise HandoffError("已有 contract/Markdown 不匹配受信 sync receipt，不能声明 no_relevant_impact")
        receipt = receipt_document(
            blueprint_sha256=blueprint_sha256,
            task_id=args.task_id,
            review_range=args.review_range,
            decision="no_relevant_impact",
            source_digest=source_digest,
            changed_outputs=[receipt_rel],
            blockers=[],
            contract_sha256=digest_bytes(contract_path.read_bytes()) if contract_path.exists() else None,
            markdown_sha256=digest_bytes(markdown_path.read_bytes()) if markdown_path.exists() else None,
            candidate_openapi_sha256=digest_bytes(openapi_path.read_bytes()) if openapi_path.exists() else None,
            lifecycle_state=lifecycle_handoff_state(current_contract, []),
            affected_stable_ids=feature_ids,
            responsibility_binding=responsibility_binding,
        )
        receipt_payload = pretty_bytes(receipt)
        changed = not receipt_path.exists() or receipt_path.read_bytes() != receipt_payload
        if args.confirm and changed:
            atomic_replace_many({receipt_path: receipt_payload})
        return {
            "ok": True,
            "dry_run": not args.confirm,
            "decision": "no_relevant_impact",
            "source_digest": source_digest,
            "changed_outputs": [receipt_rel] if changed else [],
            "blockers": [],
        }, 0

    index, features, blockers = load_source_bundle(source_root)
    responsibility_binding, coverage_blockers = current_responsibility_binding(
        project_root, features
    )
    blockers = sorted(
        [*blockers, *coverage_blockers],
        key=lambda item: (item.get("feature_id", ""), item.get("code", ""), item.get("message", "")),
    )
    contract = compile_contract(
        index, features, args.task_id, args.review_range, blockers, responsibility_binding,
        _load_api_requirement_traceability(project_root),
    )
    contract_payload = pretty_bytes(contract)
    openapi_payload = pretty_bytes(compile_candidate_openapi(index, features))
    markdown_payload = render_markdown(contract)
    contract_sha = digest_bytes(contract_payload)
    openapi_sha = digest_bytes(openapi_payload)
    markdown_sha = digest_bytes(markdown_payload)

    outputs_match = (
        contract_path.exists()
        and openapi_path.exists()
        and markdown_path.exists()
        and contract_path.read_bytes() == contract_payload
        and openapi_path.read_bytes() == openapi_payload
        and markdown_path.read_bytes() == markdown_payload
    )
    canonical_decision = "blocked" if blockers else "changed"
    canonical_receipt = receipt_document(
        blueprint_sha256=index["blueprint_sha256"],
        task_id=args.task_id,
        review_range=args.review_range,
        decision=canonical_decision,
        source_digest=index["source_digest"],
        changed_outputs=[contract_rel, openapi_rel, markdown_rel, receipt_rel],
        blockers=blockers,
        contract_sha256=contract_sha,
        markdown_sha256=markdown_sha,
        candidate_openapi_sha256=openapi_sha,
        lifecycle_state=lifecycle_handoff_state(contract, blockers),
        affected_stable_ids=list(contract.get("feature_ids", [])),
        responsibility_binding=responsibility_binding,
    )
    canonical_receipt_payload = pretty_bytes(canonical_receipt)
    receipt_matches = receipt_path.is_file() and receipt_path.read_bytes() == canonical_receipt_payload
    if outputs_match and receipt_matches:
        return {
            "ok": not blockers,
            "dry_run": not args.confirm,
            "decision": "blocked" if blockers else "already_current",
            "source_digest": index["source_digest"],
            "changed_outputs": [],
            "blockers": blockers,
        }, 1 if blockers else 0
    if outputs_match:
        if args.confirm:
            atomic_replace_many({receipt_path: canonical_receipt_payload})
        return {
            "ok": not blockers,
            "dry_run": not args.confirm,
            "decision": "blocked" if blockers else "changed",
            "source_digest": index["source_digest"],
            "changed_outputs": [receipt_rel],
            "blockers": blockers,
            "contract_sha256": contract_sha,
            "markdown_sha256": markdown_sha,
        }, 1 if blockers else 0

    if not current_outputs_are_trusted(contract_path, markdown_path, receipts_root, openapi_path):
        conflict = [{
            "code": "GENERATED-OUTPUT-CONFLICT",
            "message": "已有 contract/Markdown 不匹配任何受信 sync receipt，禁止静默覆盖",
        }]
        return {
            "ok": False,
            "dry_run": not args.confirm,
            "decision": "blocked",
            "source_digest": index["source_digest"],
            "changed_outputs": [],
            "blockers": conflict,
        }, 1

    contract_changed = not contract_path.exists() or contract_path.read_bytes() != contract_payload
    openapi_changed = not openapi_path.exists() or openapi_path.read_bytes() != openapi_payload
    markdown_changed = not markdown_path.exists() or markdown_path.read_bytes() != markdown_payload
    decision = "blocked" if blockers else "changed"
    changed_outputs = []
    if contract_changed:
        changed_outputs.append(contract_rel)
    if openapi_changed:
        changed_outputs.append(openapi_rel)
    if markdown_changed:
        changed_outputs.append(markdown_rel)
    receipt_payload = canonical_receipt_payload
    receipt_changed = not receipt_path.exists() or receipt_path.read_bytes() != receipt_payload
    payloads: dict[Path, bytes] = {}
    if contract_changed:
        payloads[contract_path] = contract_payload
    if openapi_changed:
        payloads[openapi_path] = openapi_payload
    if markdown_changed:
        payloads[markdown_path] = markdown_payload
    if receipt_changed:
        payloads[receipt_path] = receipt_payload
    if args.confirm and payloads:
        atomic_replace_many(payloads)
    actual_changed_outputs = [*changed_outputs]
    if receipt_changed:
        actual_changed_outputs.append(receipt_rel)
    return {
        "ok": not blockers,
        "dry_run": not args.confirm,
        "decision": decision,
        "source_digest": index["source_digest"],
        "changed_outputs": actual_changed_outputs,
        "blockers": blockers,
        "contract_sha256": contract_sha,
        "candidate_openapi_sha256": openapi_sha,
        "markdown_sha256": markdown_sha,
    }, 1 if blockers else 0


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", default=DEFAULT_SOURCE)
    parser.add_argument("--contract-output", default=DEFAULT_CONTRACT)
    parser.add_argument("--openapi-output", default=DEFAULT_OPENAPI)
    parser.add_argument("--markdown-output", default=DEFAULT_MARKDOWN)
    parser.add_argument("--receipts-root", default=DEFAULT_RECEIPTS)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--review-range", required=True)
    parser.add_argument("--no-relevant-impact", action="store_true")
    parser.add_argument("--blueprint-sha256", help="仅在无 backend source 的 no-impact 场景使用")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        report, status = run(args)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return status
    except (HandoffError, DeliveryTruthError, OutputPathError, OSError, json.JSONDecodeError) as exc:
        source_root = args.project_root.resolve() / str(args.source_root)
        report = {
            "ok": False,
            "dry_run": not args.confirm,
            "decision": "blocked",
            "source_digest": raw_source_digest(source_root),
            "changed_outputs": [],
            "blockers": [{"code": "HANDOFF-VALIDATION-FAILED", "message": str(exc)}],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
