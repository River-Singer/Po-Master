#!/usr/bin/env python3
"""校验并编译 frontend-to-backend 能力需求与候选传输契约。

输入、输出均为 JSON-compatible YAML。默认只预览；只有 ``--confirm`` 才原子写入。
Frontend 只能提出 proposal；confirmed/baseline 必须携带 Backend/API accountable owner 的批准证据。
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
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402


ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
STATUSES = {"proposal", "confirmed", "baseline"}
APPROVER_ROLES = {"backend-owner", "api-owner"}


class ContractError(ValueError):
    """表示候选契约缺少证据或违反权属边界。"""


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"无法读取 JSON-compatible YAML {path}：{exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("文档根节点必须是对象")
    return value


def require_text(record: dict[str, Any], key: str, location: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{location}.{key} 必须是非空字符串")
    return value


def stable_id(value: Any, location: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ContractError(f"{location} 必须是稳定 ID：{value!r}")
    return value


def id_list(value: Any, location: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractError(f"{location} 必须是{'' if allow_empty else '非空'}稳定 ID 列表")
    result = [stable_id(item, f"{location}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ContractError(f"{location} 含重复 ID")
    return sorted(result)


def records(value: Any, location: str, *, allow_empty: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractError(f"{location} 必须是{'' if allow_empty else '非空'}对象列表")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ContractError(f"{location}[{index}] 必须是对象")
        item = deepcopy(item)
        stable_id(item.get("id"), f"{location}[{index}].id")
        result.append(item)
    ids = [item["id"] for item in result]
    if len(ids) != len(set(ids)):
        raise ContractError(f"{location} 含重复 ID")
    return sorted(result, key=lambda item: item["id"])


def validate_authority(item: dict[str, Any], location: str) -> None:
    status = item.get("status")
    if status not in STATUSES:
        raise ContractError(f"{location}.status 必须是 proposal/confirmed/baseline")
    authority = item.get("authority")
    if status == "proposal":
        if authority not in (None, {}):
            raise ContractError(f"{location} 仍是 proposal，不得伪装已批准 authority")
        require_text(item, "requested_owner", location)
        return
    if not isinstance(authority, dict):
        raise ContractError(f"{location} 提升为 {status} 前必须取得 Backend/API owner 批准")
    if authority.get("role") not in APPROVER_ROLES:
        raise ContractError(f"{location}.authority.role 必须是 backend-owner 或 api-owner")
    for key in ("accountable_owner", "approval_ref", "approved_at"):
        require_text(authority, key, f"{location}.authority")
    if status == "baseline":
        require_text(item, "contract_version", location)
        require_text(item, "authoritative_source", location)


def validate_schema(schema: Any, location: str) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise ContractError(f"{location} 必须是 schema 对象")
    result = deepcopy(schema)
    stable_id(result.get("id"), f"{location}.id")
    fields = records(result.get("fields"), f"{location}.fields", allow_empty=True)
    for field in fields:
        field_location = f"{location}.fields[{field['id']}]"
        for key in ("name", "semantic", "type"):
            require_text(field, key, field_location)
        if not isinstance(field.get("nullable"), bool):
            raise ContractError(f"{field_location}.nullable 必须是布尔值")
        if "enum_ref" in field:
            stable_id(field["enum_ref"], f"{field_location}.enum_ref")
    result["fields"] = fields
    return result


def validate_applicability(value: Any, location: str, detail_keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("applicable"), bool):
        raise ContractError(f"{location}.applicable 必须是布尔值")
    result = deepcopy(value)
    if value["applicable"]:
        for key in detail_keys:
            require_text(result, key, location)
    else:
        require_text(result, "not_applicable_reason", location)
    return result


def compile_contract(document: dict[str, Any]) -> dict[str, Any]:
    if document.get("schema_version") != 2 or document.get("document_type") != "backend-capability-api-proposal":
        raise ContractError("输入必须是 schema_version=2 的 backend-capability-api-proposal")
    if document.get("producer_role") != "frontend":
        raise ContractError("producer_role 必须是 frontend；本工具不代替 Backend 生成权威 baseline")
    if not SHA256_RE.fullmatch(str(document.get("blueprint_sha256", ""))):
        raise ContractError("blueprint_sha256 必须是 64 位小写 SHA-256")

    capabilities = records(document.get("capabilities"), "capabilities")
    operations = records(document.get("operations"), "operations")
    capability_ids = {item["id"] for item in capabilities}
    operation_ids = {item["id"] for item in operations}

    for capability in capabilities:
        location = f"capabilities[{capability['id']}]"
        validate_authority(capability, location)
        require_text(capability, "summary", location)
        for key in ("business_task_ids", "page_scene_ids", "frontend_state_ids", "acceptance_scene_ids"):
            capability[key] = id_list(capability.get(key), f"{location}.{key}")
        capability["operation_ids"] = id_list(capability.get("operation_ids"), f"{location}.operation_ids")
        unknown = sorted(set(capability["operation_ids"]) - operation_ids)
        if unknown:
            raise ContractError(f"{location}.operation_ids 引用未知 operation：{', '.join(unknown)}")

    for operation in operations:
        location = f"operations[{operation['id']}]"
        validate_authority(operation, location)
        require_text(operation, "operation", location)
        method = require_text(operation, "method", location).upper()
        if method not in METHODS:
            raise ContractError(f"{location}.method 不受支持：{method}")
        operation["method"] = method
        path = require_text(operation, "path", location)
        if not path.startswith("/"):
            raise ContractError(f"{location}.path 必须是相对服务根的 / 路径")
        operation["capability_ids"] = id_list(operation.get("capability_ids"), f"{location}.capability_ids")
        unknown = sorted(set(operation["capability_ids"]) - capability_ids)
        if unknown:
            raise ContractError(f"{location}.capability_ids 引用未知 capability：{', '.join(unknown)}")
        operation["request_schema"] = validate_schema(operation.get("request_schema"), f"{location}.request_schema")
        operation["response_schema"] = validate_schema(operation.get("response_schema"), f"{location}.response_schema")
        enums = records(operation.get("enums"), f"{location}.enums", allow_empty=True)
        enum_ids = {item["id"] for item in enums}
        for enum in enums:
            if not isinstance(enum.get("values"), list) or not enum["values"] or not all(isinstance(v, str) and v for v in enum["values"]):
                raise ContractError(f"{location}.enums[{enum['id']}].values 必须是非空字符串列表")
            require_text(enum, "semantic", f"{location}.enums[{enum['id']}]")
        for schema_key in ("request_schema", "response_schema"):
            for field in operation[schema_key]["fields"]:
                if field.get("enum_ref") and field["enum_ref"] not in enum_ids:
                    raise ContractError(f"{location}.{schema_key} 引用未知 enum：{field['enum_ref']}")
        operation["enums"] = enums
        errors = records(operation.get("errors"), f"{location}.errors")
        for error in errors:
            error_location = f"{location}.errors[{error['id']}]"
            for key in ("code", "meaning", "frontend_recovery"):
                require_text(error, key, error_location)
            if not isinstance(error.get("http_status"), int):
                raise ContractError(f"{error_location}.http_status 必须是整数")
        operation["errors"] = errors
        for object_key in ("auth", "permission", "idempotency", "concurrency", "transaction"):
            value = operation.get(object_key)
            if not isinstance(value, dict):
                raise ContractError(f"{location}.{object_key} 必须是对象")
            if object_key in {"auth", "permission"}:
                require_text(value, "policy", f"{location}.{object_key}")
            elif object_key == "idempotency":
                require_text(value, "strategy", f"{location}.{object_key}")
            elif object_key == "concurrency":
                for key in ("strategy", "version_field", "conflict_error"):
                    require_text(value, key, f"{location}.{object_key}")
            else:
                for key in ("boundary", "partial_success", "rollback"):
                    require_text(value, key, f"{location}.{object_key}")
        operation["file_transfer"] = validate_applicability(operation.get("file_transfer"), f"{location}.file_transfer", ("content_types", "size_limit", "integrity"))
        operation["async_processing"] = validate_applicability(operation.get("async_processing"), f"{location}.async_processing", ("job_state_model", "poll_or_push", "timeout"))
        examples = operation.get("examples")
        if not isinstance(examples, dict) or not all(key in examples for key in ("request", "response", "error")):
            raise ContractError(f"{location}.examples 必须包含 request/response/error")
        scenes = records(operation.get("contract_acceptance_scenes"), f"{location}.contract_acceptance_scenes")
        for scene in scenes:
            for key in ("given", "when", "then"):
                require_text(scene, key, f"{location}.contract_acceptance_scenes[{scene['id']}]")
        operation["contract_acceptance_scenes"] = scenes

    blockers: list[dict[str, str]] = []
    for item in [*capabilities, *operations]:
        if item["status"] == "proposal":
            blockers.append({"id": item["id"], "reason": "尚未取得 accountable Backend/API owner 批准"})
    result = deepcopy(document)
    result["capabilities"] = capabilities
    result["operations"] = operations
    result["backend_readiness"] = {
        "state": "ready" if not blockers else "not-ready",
        "implementation_allowed": not blockers,
        "blockers": sorted(blockers, key=lambda item: item["id"]),
        "rule": "所有 capability/operation 必须由 accountable Backend/API owner 提升为 confirmed/baseline",
    }
    return result


def serialize(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def atomic_write(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    stage = Path(raw)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        load_object(stage)
        os.replace(stage, target)
    finally:
        stage.unlink(missing_ok=True)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        compiled = compile_contract(load_object(args.input.resolve()))
        target, target_rel = resolve_output_path(
            args.project_root, args.output or "outputs/handoffs/frontend-to-backend/backend-capability-and-api-proposal.yaml",
            allowed_roots=("outputs/handoffs/frontend-to-backend",),
        )
        payload = serialize(compiled)
        current = target.read_bytes() if target.exists() else None
        changed = current != payload
        if args.confirm and changed:
            atomic_write(target, payload)
        report = {
            "ok": True,
            "dry_run": not args.confirm,
            "changed": changed,
            "output": target_rel,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "backend_readiness": compiled["backend_readiness"],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OutputPathError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
