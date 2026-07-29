#!/usr/bin/env python3
"""Validate frontend delivery v3 contracts and consumer outputs fail closed."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontend_backend_contract import (
    ContractModelError,
    load_object as load_contract_object,
    validate_compiled_contract,
    validate_feature as validate_handoff_feature,
    validate_index as validate_handoff_index,
)

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
PLANNED_TYPES = {
    "frontend-lifecycle",
    "frontend-domain-projection",
    "process-task-interface-model",
    "technical-assessment",
    "bp-feedback-register",
    "engineering-decision-log",
    "traceability-plan",
    "frontend-readiness-audit",
    "uiux-functional-spec",
    "frontend-implementation-plan",
}
VERIFIED_TYPES = {
    "frontend-verification-snapshot",
    "code-anatomy",
    "runtime-build-map",
    "api-integration-map",
    "test-acceptance-map",
    "traceability-impact-graph",
    "drift-register",
    "ui-content-truth-map",
    "frontend-current-state",
    "frontend-maintenance-receipt",
}
FORBIDDEN_PLANNED_KEYS = {
    "path",
    "file_path",
    "symbol",
    "line",
    "line_start",
    "line_end",
    "commit",
    "blob_hash",
    "file_sha256",
    "repository_revision",
    "verification_snapshot",
}
REQUIRED_V3_PATHS = {
    "outputs/frontend/10_planned/00_lifecycle.yaml",
    "outputs/frontend/10_planned/01_domain-projection.yaml",
    "outputs/frontend/10_planned/02_process-task-interface.yaml",
    "outputs/frontend/10_planned/03_technical-assessment.yaml",
    "outputs/frontend/10_planned/04_bp-feedback-register.yaml",
    "outputs/frontend/10_planned/05_engineering-decisions.yaml",
    "outputs/frontend/10_planned/06_traceability-plan.yaml",
    "outputs/frontend/10_planned/07_readiness.yaml",
    "outputs/frontend/10_planned/08_uiux-functional-spec.yaml",
    "outputs/frontend/10_planned/09_implementation-plan.yaml",
    "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml",
    "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml",
    "outputs/frontend/20_verified/08_current-state.yaml",
}
# These artifacts are mandatory at their consuming gates (handoff, P2 and the
# unified current-state CLI), not while the legacy P0/P1 compiler is still
# producing its first complete project bundle.
PROJECT_PREIMPLEMENTATION_REQUIRED_PATHS = REQUIRED_V3_PATHS - {
    "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml",
    "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml",
    "outputs/frontend/20_verified/08_current-state.yaml",
}
NULLABLE_REQUIRED_PATHS = {
    ("frontend-backend-feature-source", "backend_authority_ref"),
}


def _load(path: Path) -> dict[str, Any]:
    try:
        return load_contract_object(path)
    except ContractModelError as exc:
        raise ValueError(str(exc)) from exc


def _walk_values(value: Any, parts: list[str]) -> list[Any]:
    if not parts:
        return [value]
    head, *tail = parts
    many = head.endswith("[]")
    key = head[:-2] if many else head
    if not isinstance(value, dict) or key not in value:
        return []
    child = value[key]
    if many:
        if not isinstance(child, list):
            return []
        result: list[Any] = []
        for item in child:
            result.extend(_walk_values(item, tail))
        return result
    return _walk_values(child, tail)


def _canonical(document: Any) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _is_safe_relative(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    pure = PurePosixPath(value.replace("\\", "/"))
    return not Path(value).is_absolute() and not pure.is_absolute() and ":" not in pure.parts[0] and ".." not in pure.parts


def _normalized_lifecycle(document: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(document)
    tracks = result.get("tracks")
    if isinstance(tracks, dict) and "backend_contract" not in tracks and "backend-contract" in tracks:
        tracks["backend_contract"] = deepcopy(tracks["backend-contract"])
    return result


def validate_contract_index(index: dict[str, Any], contracts: dict[str, Any], bundle: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if index.get("consumer_model_version") != 3:
        errors.append("contract-index consumer_model_version 必须为 3")
    if contracts.get("consumer_model_version") != 3:
        errors.append("document-contracts consumer_model_version 必须为 3")
    paths = [item.get("path") for item in index.get("machine_source_paths", []) if isinstance(item, dict)]
    if len(paths) != len(set(paths)):
        errors.append("contract-index machine source path 重复")
    missing_paths = sorted(REQUIRED_V3_PATHS - set(paths))
    if missing_paths:
        errors.append("contract-index 缺少锁定 v3 planned path: " + ", ".join(missing_paths))
    known = contracts.get("document_types", {})
    for item in index.get("machine_source_paths", []):
        if isinstance(item, dict) and item.get("document_type") not in known:
            errors.append(f"contract-index 引用了未知 document_type: {item.get('document_type')}")
    refs = {
        str(item.get("$ref", "")).removeprefix("#/$defs/")
        for item in bundle.get("oneOf", [])
        if isinstance(item, dict)
    }
    required_defs = {
        name for name, contract in known.items()
        if isinstance(contract, dict) and contract.get("schema_version") == 3
    }
    missing_defs = sorted(required_defs - refs)
    if missing_defs:
        errors.append("schema bundle oneOf 缺少 v3 document defs: " + ", ".join(missing_defs))
    return sorted(set(errors))


def _validate_required_and_enums(
    document_type: str, document: dict[str, Any], contract: dict[str, Any]
) -> list[str]:
    errors: list[str] = []
    if document.get("document_type") != document_type:
        errors.append(f"document_type 应为 {document_type}")
    expected_schema = contract.get("schema_version")
    if document.get("schema_version") != expected_schema:
        errors.append(f"schema_version 应为 {expected_schema}")
    for path in contract.get("required_paths", []):
        values = _walk_values(document, str(path).split("."))
        nullable = (document_type, str(path)) in NULLABLE_REQUIRED_PATHS
        if not values or (not nullable and any(value is None for value in values)):
            errors.append(f"缺少必填路径: {path}")
    for path, allowed in contract.get("enum_paths", {}).items():
        for value in _walk_values(document, str(path).split(".")):
            if value not in allowed:
                errors.append(f"枚举值无效 {path}: {value!r}")
    return errors


def _planned_coordinate_errors(document: dict[str, Any]) -> list[str]:
    errors: list[str] = []

    def walk(value: Any, location: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                child_location = f"{location}.{key}" if location else key
                if key in FORBIDDEN_PLANNED_KEYS:
                    errors.append(f"planned artifact 禁止仓库坐标字段: {child_location}")
                walk(child, child_location)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{location}[{index}]")

    walk(document, "")
    return errors


def _validate_lifecycle(document: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    tracks = document.get("tracks", {})
    gates = document.get("gates", {})
    planning = tracks.get("planning", {}).get("state") if isinstance(tracks, dict) else None
    mode = document.get("implementation_mode")
    backend = tracks.get("backend_contract", {}).get("state") if isinstance(tracks, dict) else None
    if planning == "implementation-authorized":
        if mode == "undecided":
            errors.append("implementation-authorized 时 implementation_mode 不得为 undecided")
        for gate in ("P0", "P1", "P2"):
            if not isinstance(gates.get(gate), dict) or gates[gate].get("state") != "passed":
                errors.append(f"implementation-authorized 要求 {gate}=passed")
        authorization = document.get("implementation_authorization")
        if not isinstance(authorization, dict) or authorization.get("state") != "authorized":
            errors.append("implementation-authorized 要求有效 implementation_authorization")
        else:
            task_id = authorization.get("task_id")
            if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
                errors.append("implementation_authorization.task_id 缺失或无效")
            context = authorization.get("hard_spec_context")
            if not isinstance(context, dict) or context.get("task_id") != task_id:
                errors.append("hard_spec_context.task_id 必须匹配 implementation_authorization.task_id")
            else:
                if context.get("schema_version") != 1:
                    errors.append("hard_spec_context.schema_version 必须为 1")
                if context.get("document_type") != "trellis-hard-spec-context-attestation":
                    errors.append("hard_spec_context.document_type 无效")
                semantic_ids = context.get("semantic_ids")
                if (
                    not isinstance(semantic_ids, list)
                    or not semantic_ids
                    or semantic_ids != sorted(set(semantic_ids))
                    or any(
                        not isinstance(value, str)
                        or not re.fullmatch(r"universal:[a-z0-9]+(?:-[a-z0-9]+)*", value)
                        for value in semantic_ids
                    )
                ):
                    errors.append("hard_spec_context.semantic_ids 必须是排序且去重的 universal:* 列表")
                if not SHA256_RE.fullmatch(str(context.get("digest", ""))):
                    errors.append("hard_spec_context.digest 必须是有效 SHA-256")
                mode_ids = context.get("mode_semantic_ids")
                if not isinstance(mode_ids, dict) or any(
                    mode_ids.get(mode) != semantic_ids for mode in ("implement", "check")
                ):
                    errors.append("hard_spec_context 两种模式必须完整覆盖 semantic_ids")
        if mode == "contract-first-parallel" and backend not in {
            "not-applicable", "proposal-synced", "confirmed", "baseline", "controlled-change", "integration-verified"
        }:
            errors.append("contract-first-parallel 授权要求 backend proposal 已同步或明确不适用")
        if mode == "integrated" and backend not in {"not-applicable", "confirmed", "baseline", "controlled-change", "integration-verified"}:
            errors.append("integrated 授权要求 backend contract 已 confirmed/baseline 或明确不适用")
    return errors


def validate_document(
    document_type: str, document: dict[str, Any], contracts: dict[str, Any]
) -> list[str]:
    contract = contracts.get("document_types", {}).get(document_type)
    if not isinstance(contract, dict):
        return [f"未知 document_type: {document_type}"]
    normalized = _normalized_lifecycle(document) if document_type == "frontend-lifecycle" else document
    errors = _validate_required_and_enums(document_type, normalized, contract)
    blueprint_sha = normalized.get("blueprint_sha256")
    if document_type not in {
        "blueprint-baseline", "blueprint-decision-delta", "blueprint-delta-acceptance-receipt",
        "frontend-p2-authorization-receipt", "frontend-current-state",
    }:
        if not isinstance(blueprint_sha, str) or not SHA256_RE.fullmatch(blueprint_sha):
            errors.append("blueprint_sha256 必须是 64 位小写 SHA-256")
    if document_type in PLANNED_TYPES:
        errors.extend(_planned_coordinate_errors(normalized))
    if document_type == "frontend-lifecycle":
        errors.extend(_validate_lifecycle(normalized))
    if document_type == "traceability-plan":
        for node in normalized.get("nodes", []):
            if isinstance(node, dict) and node.get("coordinate_state") not in {"planned", "stale", "missing"}:
                errors.append(f"traceability-plan node 不能使用 {node.get('coordinate_state')} 状态")
        for edge in normalized.get("edges", []):
            if isinstance(edge, dict) and edge.get("evidence_state") not in {"transitive-candidate", "unknown"}:
                errors.append(f"traceability-plan edge 不能使用 {edge.get('evidence_state')} 证据")
    if document_type == "frontend-implementation-plan" and normalized.get("implementation_mode") == "undecided":
        if any(item.get("status") == "authorized" for item in normalized.get("slices", []) if isinstance(item, dict)):
            errors.append("implementation_mode=undecided 时 slice 不得 authorized")
    if document_type in {"frontend-maintenance-receipt", "frontend-backend-sync-receipt"}:
        digest = normalized.get("source_digest")
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            errors.append("source_digest 必须是 64 位小写 SHA-256")
        for path in normalized.get("changed_outputs", []):
            if not _is_safe_relative(path):
                errors.append(f"changed_outputs 含不安全路径: {path!r}")
    if document_type in {"frontend-backend-feature-source", "frontend-backend-contract"}:
        if normalized.get("authority_state") == "baseline" and not normalized.get("backend_authority_ref"):
            errors.append("Frontend 不得在缺少 backend_authority_ref 时声明 baseline")
    if document_type == "frontend-backend-feature-source":
        feature_id = normalized.get("feature_id")
        blueprint = normalized.get("blueprint_sha256")
        if isinstance(feature_id, str) and isinstance(blueprint, str):
            try:
                validate_handoff_feature(normalized, blueprint, feature_id)
            except ContractModelError as exc:
                errors.append(str(exc))
    if document_type == "frontend-backend-handoff-index":
        try:
            validate_handoff_index(normalized)
        except ContractModelError as exc:
            errors.append(str(exc))
    if document_type == "frontend-backend-contract":
        try:
            validate_compiled_contract(normalized)
        except ContractModelError as exc:
            errors.append(str(exc))
        candidate = normalized.get("candidate_openapi")
        if not isinstance(candidate, dict) or not SHA256_RE.fullmatch(str(candidate.get("sha256", ""))):
            errors.append("frontend-backend-contract.candidate_openapi 必须绑定候选 OpenAPI SHA-256")
    return sorted(set(errors))


def _resolve_pattern(root: Path, pattern: str) -> list[Path]:
    if "<delta-id>" in pattern:
        parent = root / PurePosixPath(pattern).parent
        if not parent.is_dir():
            return []
        if pattern.endswith("<delta-id>.accepted-receipt.yaml"):
            return sorted(parent.glob("*.accepted-receipt.yaml"))
        return sorted(path for path in parent.glob("*.yaml") if not path.name.endswith(".accepted-receipt.yaml"))
    if "<feature-id>" in pattern:
        parent = root / PurePosixPath(pattern).parent
        return sorted(path for path in parent.glob("*.yaml") if path.name != "index.yaml") if parent.is_dir() else []
    if "<task-id>" in pattern:
        parent = root / PurePosixPath(pattern).parent
        return sorted(parent.glob("*.yaml")) if parent.is_dir() else []
    return [root.joinpath(*PurePosixPath(pattern).parts)]


def validate_project(root: Path, index: dict[str, Any], contracts: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    documents: dict[str, dict[str, Any]] = {}
    lifecycle_path = root / "outputs/frontend/10_planned/00_lifecycle.yaml"
    if not lifecycle_path.is_file():
        return ["缺少 v3 lifecycle: outputs/frontend/10_planned/00_lifecycle.yaml"]
    required = PROJECT_PREIMPLEMENTATION_REQUIRED_PATHS | {"outputs/frontend/00_input/blueprint-baseline.yaml"}
    for item in index.get("machine_source_paths", []):
        if not isinstance(item, dict):
            continue
        pattern, document_type = item.get("path"), item.get("document_type")
        if not isinstance(pattern, str) or not isinstance(document_type, str):
            continue
        candidates = _resolve_pattern(root, pattern)
        if pattern in required and (not candidates or not candidates[0].is_file()):
            errors.append(f"缺少必需 machine source: {pattern}")
            continue
        for path in candidates:
            if not path.is_file():
                continue
            try:
                document = _load(path)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            relative = path.relative_to(root).as_posix()
            actual_type = str(document.get("document_type", document_type))
            if actual_type != document_type:
                errors.append(f"{relative}: document_type 应为 {document_type}")
            errors.extend(f"{relative}: {error}" for error in validate_document(document_type, document, contracts))
            documents[relative] = document
    baseline = documents.get("outputs/frontend/00_input/blueprint-baseline.yaml", {})
    blueprint_sha = baseline.get("blueprint", {}).get("sha256") if isinstance(baseline.get("blueprint"), dict) else None
    for relative, document in documents.items():
        if "blueprint_sha256" in document and document.get("blueprint_sha256") != blueprint_sha:
            errors.append(f"{relative}: blueprint_sha256 与 baseline 不一致")
    brief = root / ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md"
    if not brief.is_file():
        errors.append("缺少 FRONTEND-IMPLEMENTATION-BRIEF.md")
    else:
        brief_text = brief.read_text(encoding="utf-8")
        if "POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3" not in brief_text:
            errors.append("FRONTEND-IMPLEMENTATION-BRIEF.md 缺少 v3 marker")
        if not re.search(r"^<!-- Source-Digest: [0-9a-f]{64} -->$", brief_text, re.M):
            errors.append("FRONTEND-IMPLEMENTATION-BRIEF.md 缺少 Source-Digest header")
        body_match = re.search(r"^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", brief_text, re.M)
        if not body_match:
            errors.append("FRONTEND-IMPLEMENTATION-BRIEF.md 缺少 Body-SHA256 header")
        else:
            body_start = body_match.end() + 1  # skip trailing newline after header
            body = brief_text[body_start:]
            if hashlib.sha256(body.encode("utf-8")).hexdigest() != body_match.group(1):
                errors.append("FRONTEND-IMPLEMENTATION-BRIEF.md Body-SHA256 与正文不一致")
    confirmation_markdown = root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
    confirmation_machine = root / "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml"
    if confirmation_machine.is_file() and not confirmation_markdown.is_file():
        errors.append("存在 predevelopment confirmation machine source 时缺少 FRONTEND-PREDEVELOPMENT-CONFIRMATION.md")
    elif confirmation_markdown.is_file() and "POMASTER-GENERATED: FRONTEND-PREDEVELOPMENT-CONFIRMATION-V3" not in confirmation_markdown.read_text(encoding="utf-8"):
        errors.append("FRONTEND-PREDEVELOPMENT-CONFIRMATION.md 缺少 v3 marker")
    lifecycle = _normalized_lifecycle(documents.get("outputs/frontend/10_planned/00_lifecycle.yaml", {}))
    anatomy_state = lifecycle.get("tracks", {}).get("anatomy", {}).get("state")
    anatomy_path = root / "outputs/FRONTEND-ANATOMY.md"
    if anatomy_state == "absent" and anatomy_path.exists():
        errors.append("anatomy track=absent 时不得存在 FRONTEND-ANATOMY.md")
    if anatomy_path.exists():
        snapshot = documents.get("outputs/frontend/20_verified/00_verification-snapshot.yaml")
        if not isinstance(snapshot, dict) or snapshot.get("evidence_state") != "verified":
            errors.append("存在 Anatomy 时必须有 verified verification snapshot")
    plan = documents.get("outputs/frontend/10_planned/09_implementation-plan.yaml", {})
    if plan and plan.get("implementation_mode") != lifecycle.get("implementation_mode"):
        errors.append("implementation plan 与 lifecycle implementation_mode 不一致")
    return sorted(set(errors))


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract-index", type=Path, default=SCHEMA_ROOT / "contract-index.json")
    parser.add_argument("--document-contracts", type=Path, default=SCHEMA_ROOT / "document-contracts.json")
    parser.add_argument("--schema-bundle", type=Path, default=SCHEMA_ROOT / "frontend-delivery.schema.json")
    parser.add_argument("--document-type")
    parser.add_argument("--document", type=Path)
    parser.add_argument("--project-root", type=Path)
    args = parser.parse_args(list(argv) if argv is not None else None)
    errors: list[str] = []
    try:
        index, contracts, bundle = _load(args.contract_index), _load(args.document_contracts), _load(args.schema_bundle)
        errors.extend(validate_contract_index(index, contracts, bundle))
        if bool(args.document_type) != bool(args.document):
            errors.append("--document-type 与 --document 必须同时提供")
        elif args.document_type and args.document:
            errors.extend(validate_document(args.document_type, _load(args.document), contracts))
        if args.project_root:
            errors.extend(validate_project(args.project_root.resolve(), index, contracts))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(str(exc))
    report = {"ok": not errors, "errors": sorted(set(errors))}
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
