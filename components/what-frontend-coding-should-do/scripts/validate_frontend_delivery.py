#!/usr/bin/env python3
"""Validate frontend delivery v3 contracts and consumer outputs fail closed."""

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
import re
import sys
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontend_gate_registry import FRONTEND_GATES, opt_in_visibility  # noqa: E402
from content_rejudge import GateContext, run_gate_set  # noqa: E402  root scripts (added by the registry)
from frontend_backend_contract import (
    ContractModelError,
    load_object as load_contract_object,
    validate_compiled_contract,
    validate_feature as validate_handoff_feature,
    validate_index as validate_handoff_index,
)

class ValidationResult:
    """validate_project 的返回值：阻断 errors + 非阻断 warnings。

    warnings 是 opt-in 治理层的可见性通道（如实上报「未采纳/未验证」），不影响 fail/pass
    退出码；生成逻辑硬编码在 validator 内、不可被调用方静默关闭（反偷懒：如实上报缺失）。

    注：用普通类而非 @dataclass -- Python 3.14 @dataclass 装饰器在 importlib 动态加载
    （未注册 sys.modules）时会因 ``sys.modules.get(cls.__module__)`` 为 None 而失败，
    而本模块被多个测试以裸 importlib 加载。功能等价（errors + warnings + ok）。
    """

    __slots__ = ("errors", "warnings")

    def __init__(self, errors: list[str] | None = None, warnings: list[str] | None = None) -> None:
        self.errors = errors if errors is not None else []
        self.warnings = warnings if warnings is not None else []

    @property
    def ok(self) -> bool:
        return not self.errors


def _has_document_type(documents: dict[str, dict[str, Any]], document_type: str) -> bool:
    """Return True if any loaded document has the given document_type."""
    return any(isinstance(d, dict) and d.get("document_type") == document_type for d in documents.values())


# Lifecycle phase 顺序（来自 manage_frontend_lifecycle）：planning -> trellis-implementation
# -> pomaster-maintain | verification-reconciliation -> COMPLETED。
_PHASE_ORDER = ("planning", "trellis-implementation", "pomaster-maintain", "verification-reconciliation", "COMPLETED")

# 每个 phase 应已采纳的 opt-in 治理层（非累积；_expected_opt_in_layers 做累积合并）。
# prototype_extraction 条件性（仅 prototype-derived 项目适用，非典型 opt-in），不纳入可见性。
PHASE_EXPECTED_OPT_IN_LAYERS: dict[str, list[str]] = {
    "planning": [
        "readiness_dimensions", "page_spec", "interaction_contracts",
        "style_governance", "api_migration_path",
    ],
    "trellis-implementation": ["component_vendor_path", "gap_checklist"],
    "pomaster-maintain": [
        "observability", "security", "i18n", "a11y", "performance", "migration_completion",
    ],
    "verification-reconciliation": [],  # 与 pomaster-maintain 同级，层已列在 pomaster-maintain
    "COMPLETED": [],  # 全部 opt-in 层都应已采纳（= 上述并集）
}


def _expected_opt_in_layers(phase: str) -> set[str]:
    """应已采纳的 opt-in 层（累积：当前 phase 及其之前所有 phase 的层并集）。"""
    expected: set[str] = set()
    for phase_name in _PHASE_ORDER:
        expected.update(PHASE_EXPECTED_OPT_IN_LAYERS.get(phase_name, ()))
        if phase_name == phase:
            return expected
    # 未知 phase：保守视为 planning（只报 planning 期缺失）。
    return set(PHASE_EXPECTED_OPT_IN_LAYERS.get("planning", ()))


# Opt-in 治理层可见性注册表：层名 -> artifact 是否存在（采纳即强制、缺失即未采纳）。
# P3-1：由内容闸注册表（frontend_gate_registry）的 opt_in_layer/opt_in_probe 派生，
# 与对应闸的 early return 同处登记，防两处漂移。
_OPT_IN_VISIBILITY: list[tuple[str, Callable[[Path, dict[str, dict[str, Any]]], bool]]] = opt_in_visibility()


def _collect_opt_in_visibility(root: Path, documents: dict[str, dict[str, Any]], phase: str) -> list[str]:
    """非阻断可见性：对「当前 phase 应采纳但 artifact 缺失」的 opt-in 层如实上报 warning。

    不影响 fail/pass（warnings 不进 errors 聚合）；生成硬编码、不可被调用方关闭。
    prototype_extraction 条件性不适用，不纳入。
    """
    expected = _expected_opt_in_layers(phase)
    warnings: list[str] = []
    for layer, is_present in _OPT_IN_VISIBILITY:
        if layer in expected and not is_present(root, documents):
            warnings.append(f"应采纳未采纳: {layer}")
    return warnings


# F13 六层证据等级中的低置信档：I=AI-inferred（推断，需人工确认）、
# Q=待确认（open question）。field-semantic-registry.schema.json 的枚举子集。
_PROVENANCE_INFERRED_LEVELS = {"I", "Q"}


def _collect_provenance_warnings(documents: dict[str, dict[str, Any]]) -> list[str]:
    """反臆想完整性 warnings（复盘 §二.5）：无出处/低置信条目如实上报。

    「被合理填充但无出处」是模型填坑倾向的直接产物——business_meaning 已填
    而 evidence_level 缺失 = 出处缺失；evidence_level ∈ {I, Q} = 低置信。
    warnings 通道语义（非阻断、硬编码不可关），与 _collect_opt_in_visibility 同层。
    """
    warnings: list[str] = []
    for document in documents.values():
        if not isinstance(document, dict) or document.get("document_type") != "field-semantic-registry":
            continue
        for field in document.get("fields", []) or []:
            if not isinstance(field, dict):
                continue
            field_id = field.get("id")
            if not isinstance(field_id, str) or not field_id.strip():
                continue
            meaning = field.get("business_meaning")
            meaning_filled = isinstance(meaning, str) and meaning.strip() and not meaning.startswith("TODO:")
            evidence = field.get("evidence_level")
            if isinstance(evidence, str) and evidence.strip().upper() in _PROVENANCE_INFERRED_LEVELS:
                warnings.append(
                    f"低置信条目: field {field_id!r} 的 evidence_level={evidence.strip()!r}"
                    "（推断/待确认），需人工确认后升级"
                )
            elif meaning_filled and not (isinstance(evidence, str) and evidence.strip()):
                warnings.append(f"无出处条目: field {field_id!r} 已填语义但缺 evidence_level")
    return warnings


COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# 外部真相索引（C.4）：消费项目从 openapi.yaml 导出的端点清单，opt-in by
# file existence；形态契约见 references/external-truth-contract.md。
EXTERNAL_TRUTH_INDEX_PATH = "outputs/frontend/00_input/external-truth/openapi-index.yaml"

# JSON Schema validation (batch 3): map each document_type to its
# ``references/schemas/<document_type>.schema.json`` and validate against it so
# pattern/minItems/const/format constraints — which the contract model
# (required_paths/enum_paths) cannot express — actually take effect. Schemas are
# cached; a document_type without a schema file is skipped (contract-only).
_SCHEMA_CACHE: dict[str, dict[str, Any] | None] = {}


def _load_schema(document_type: str) -> dict[str, Any] | None:
    """Load and cache the JSON Schema for a document_type, or None if absent."""
    if document_type not in _SCHEMA_CACHE:
        path = SCHEMA_ROOT / f"{document_type}.schema.json"
        schema: dict[str, Any] | None = None
        if path.is_file():
            try:
                schema = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                schema = None
        _SCHEMA_CACHE[document_type] = schema
    return _SCHEMA_CACHE[document_type]


def _validate_against_schema(document_type: str, document: dict[str, Any]) -> list[str]:
    """Return JSON Schema validation errors for a document, or [] when no schema.

    Only **non-conflicting** constraints are enforced: ``pattern`` and ``format``
    (which validate the *value* of fields that already exist). ``required`` /
    ``minItems`` / ``minLength`` / ``enum`` / ``const`` are NOT enforced here —
    the producers intentionally scaffold missing fields and empty lists as the
    "human must fill" fail-closed signal, so enforcing those would reject every
    fresh scaffold (they are already covered, more loosely, by the contract
    model's required_paths/enum_paths and the cross-check gates). This closes the
    audit's capability_id-pattern hole (e.g. ``SYSTEM.APP-CLIENT``) without
    breaking the fail-closed-by-omission design.
    """
    schema = _load_schema(document_type)
    if schema is None:
        return []
    errors: list[str] = []
    validator = Draft202012Validator(schema)
    for error in sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path)):
        if error.validator not in ("pattern", "format"):
            continue
        location = "/".join(str(part) for part in error.absolute_path) or "(root)"
        errors.append(f"schema 校验失败 {location}: {error.message}")
    return errors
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
# page-readiness-registry readiness dimensions are three-state (boolean|null):
# null = not_applicable (e.g. scene_denominator_complete, or interaction
# governance not adopted). They are REQUIRED to be present but MAY be null, so
# the required-path check must not flag a null value as missing.
NULLABLE_REQUIRED_PATHS |= {
    ("page-readiness-registry", f"pages[].readiness.{dim}")
    for dim in (
        "business_complete",
        "scene_denominator_complete",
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
    accepted = contract.get("accepted_schema_versions") or [expected_schema]
    if document.get("schema_version") not in accepted:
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
                digest_value = str(context.get("digest", ""))
                mode_ids = context.get("mode_semantic_ids")
                uninjected = (
                    semantic_ids == []
                    and digest_value == ""
                    and mode_ids == {"implement": [], "check": []}
                )
                if not uninjected:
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
                    if not SHA256_RE.fullmatch(digest_value):
                        errors.append("hard_spec_context.digest 必须是有效 SHA-256")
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
    errors.extend(_validate_against_schema(document_type, normalized))
    blueprint_sha = normalized.get("blueprint_sha256")
    if document_type not in {
        "blueprint-baseline", "blueprint-decision-delta", "blueprint-delta-acceptance-receipt",
        "frontend-p2-authorization-receipt", "frontend-current-state",
        # The existing-truth report (F6, PR-3) judges the requirement against
        # the existing facts; it is judgment-derived, not blueprint-bound, so
        # no blueprint_sha256 binding applies. The entity-registry (F5, PR-4)
        # accumulates per-dimension entities across tasks (created_via
        # new_entity_gate/seed/migration) - likewise not bound to one
        # blueprint hash. The ACR ledger (F8) and deviation permits (F9,
        # PR-6) are standing ledgers accumulated across governed changes -
        # same reasoning (an ACR outlives any single blueprint).
        "existing-truth-report",
        "entity-registry",
        "acr-ledger",
        "deviation-permits",
        # The code-unit registry (F10, PR-7b) is a standing L5 ledger of unit
        # boundaries accumulated across governed changes - not bound to any
        # single blueprint hash (same reasoning as entity/acr/deviation).
        "code-unit-registry",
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
    if "<page-id>" in pattern:
        # Screen Blueprints live one-per-file under screen-blueprints/<page-id>.yaml.
        parent = root / PurePosixPath(pattern).parent
        return sorted(parent.glob("*.yaml")) if parent.is_dir() else []
    return [root.joinpath(*PurePosixPath(pattern).parts)]


def _registered_component_and_pattern_ids(documents: dict[str, dict[str, Any]]) -> tuple[set[str], set[str], set[str]]:
    """Return (capability_ids, pattern_ids, canonical_implementation_names).

    共享登记集提取：component-registry 的 capability_id 集合、pattern-registry
    的 id 集合，以及 canonical_implementation.component / implementations[].component
    声明的实现名（casefolded）。_cross_check_component_usage 与
    _cross_check_component_demand 共用，避免两处口径漂移。
    """
    component_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "component-registry"),
        None,
    )
    pattern_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "pattern-registry"),
        None,
    )
    registered_caps: set[str] = set()
    implementation_names: set[str] = set()
    if isinstance(component_registry, dict):
        for component in component_registry.get("components", []) or []:
            if not isinstance(component, dict):
                continue
            if isinstance(component.get("capability_id"), str):
                registered_caps.add(component["capability_id"])
            canonical = component.get("canonical_implementation")
            if isinstance(canonical, dict):
                impl_name = canonical.get("component")
                if isinstance(impl_name, str) and impl_name.strip():
                    implementation_names.add(impl_name.strip().casefold())
            for impl in component.get("implementations", []) or []:
                if isinstance(impl, dict):
                    impl_name = impl.get("component")
                    if isinstance(impl_name, str) and impl_name.strip():
                        implementation_names.add(impl_name.strip().casefold())
    registered_patterns: set[str] = set()
    if isinstance(pattern_registry, dict):
        for pattern in pattern_registry.get("patterns", []) or []:
            if isinstance(pattern, dict) and isinstance(pattern.get("id"), str):
                registered_patterns.add(pattern["id"])
    return registered_caps, registered_patterns, implementation_names


def _cross_check_component_usage(documents: dict[str, dict[str, Any]]) -> list[str]:
    """禁止自造组件 cross-document check (no_unregistered_component_usage).

    Every ``component`` reference in a Screen Blueprint region (or slot binding)
    MUST resolve to an entry in the component-registry (capability_id) or the
    pattern-registry (``PATTERN.*``). A reference to anything else means the
    blueprint demands a component that was never designed - AI must not invent
    one (doc/.archive/log-20260730.md Q3 section 8). TODO placeholders and empty
    references are ignored (the scaffold leaves them for the human to fill).
    """
    registered_caps, registered_patterns, _ = _registered_component_and_pattern_ids(documents)
    errors: list[str] = []
    for relative, document in documents.items():
        if not isinstance(document, dict) or document.get("document_type") != "screen-blueprint":
            continue
        page = document.get("page") if isinstance(document.get("page"), dict) else {}
        regions = page.get("regions")
        if not isinstance(regions, list):
            continue
        for region in regions:
            if not isinstance(region, dict):
                continue
            region_id = str(region.get("id") or "?")
            refs: list[tuple[str, str]] = []
            component = region.get("component")
            if isinstance(component, str) and component.strip() and not component.startswith("TODO"):
                refs.append(("region", component.strip()))
            slots = region.get("slots")
            if isinstance(slots, dict):
                for slot_key, slot_value in slots.items():
                    if not isinstance(slot_value, dict):
                        continue
                    slot_component = slot_value.get("component")
                    if isinstance(slot_component, str) and slot_component.strip() and not slot_component.startswith("TODO"):
                        refs.append((f"slot:{slot_key}", slot_component.strip()))
            for origin, ref in refs:
                registered = ref in registered_patterns if ref.startswith("PATTERN.") else ref in registered_caps
                if not registered:
                    errors.append(
                        f"{relative}: {region_id} {origin} references unregistered component {ref} "
                        "(禁止自造组件: 引用未登记组件；需先登记或移除引用)"
                    )
    return errors


def _cross_check_registry_reference_integrity(documents: dict[str, dict[str, Any]]) -> list[str]:
    """registry 引用完整性 cross-document check（复盘 §二.1，引用完整性口径）。

    臆造数据的特征是「悬挂引用」：field-semantic-registry 的 ``API_REQ.*`` 字段
    id 前缀必须解析到 api-requirement-registry 已登记 requirement
    （compile_frontend_data_model._stable_id 语义：field id = requirement id +
    ``'.'`` + 字段段，requirement id 自身至少 3 段）；data-model-registry 的
    ``source_requirement_id`` 必须解析到 requirement id / 本 registry model id /
    ``SPEC.*|MODEL.*`` 外部章节引用，``source_model_id`` 必须解析到本 registry
    model id。任一 trigger document 缺失即对应段静默（同 :799 先例）。
    """
    field_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "field-semantic-registry"),
        None,
    )
    data_model_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "data-model-registry"),
        None,
    )
    api_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "api-requirement-registry"),
        None,
    )
    if field_registry is None and data_model_registry is None and api_registry is None:
        return []

    requirement_ids: set[str] = set()
    if isinstance(api_registry, dict):
        for requirement in api_registry.get("requirements", []) or []:
            if isinstance(requirement, dict) and isinstance(requirement.get("id"), str):
                requirement_ids.add(requirement["id"])
    model_ids: set[str] = set()
    if isinstance(data_model_registry, dict):
        for model in data_model_registry.get("models", []) or []:
            if isinstance(model, dict) and isinstance(model.get("id"), str):
                model_ids.add(model["id"])

    def _requirement_prefix_candidates(field_id: str) -> list[str]:
        parts = field_id.split(".")
        # field id = requirement id + 字段段；requirement id 至少 3 段
        # （API_REQ.DOMAIN.VERB），从去尾一段开始向下试到 3 段前缀。
        return [".".join(parts[:cut]) for cut in range(len(parts) - 1, 2, -1)]

    errors: list[str] = []
    if isinstance(field_registry, dict) and requirement_ids:
        for field in field_registry.get("fields", []) or []:
            if not isinstance(field, dict):
                continue
            field_id = field.get("id")
            if not isinstance(field_id, str) or not field_id.strip() or _is_todo(field_id):
                continue
            if not field_id.startswith("API_REQ."):
                continue  # FIELD.* 等其他形态直接通过（裁定 D2：引用完整性口径）
            if not any(prefix in requirement_ids for prefix in _requirement_prefix_candidates(field_id)):
                errors.append(
                    f"field-semantic-registry: 字段 {field_id!r} 的 API_REQ 前缀悬挂——"
                    "未解析到 api-requirement-registry 已登记 requirement（疑似臆造字段）"
                )

    if isinstance(data_model_registry, dict):
        for model in data_model_registry.get("models", []) or []:
            if not isinstance(model, dict):
                continue
            model_id = model.get("id")
            source_req = model.get("source_requirement_id")
            if (
                requirement_ids
                and isinstance(source_req, str)
                and source_req.strip()
                and not _is_todo(source_req)
                and source_req not in requirement_ids
                and source_req not in model_ids
                and not source_req.startswith(("SPEC.", "MODEL."))
            ):
                errors.append(
                    f"data-model-registry: 模型 {model_id!r} 的 source_requirement_id {source_req!r} 悬挂——"
                    "未解析到已登记 requirement / 本 registry model / SPEC.* 章节引用"
                )
            source_model = model.get("source_model_id")
            if isinstance(source_model, str) and source_model.strip() and not _is_todo(source_model):
                if source_model not in model_ids:
                    errors.append(
                        f"data-model-registry: 模型 {model_id!r} 的 source_model_id {source_model!r} 悬挂——"
                        "未解析到本 registry 已登记 model"
                    )
    return errors


def _cross_check_component_demand(documents: dict[str, dict[str, Any]]) -> list[str]:
    """component-selection-register.component_demand 引用完整性（复盘 §二.1）。

    demand 行三种硬伤：键 (page_id, region_id, component_ref, instance_id)
    重复；component_ref 未登记（既非 capability_id 也非 PATTERN.*，含
    GRID.MASTER_EDITABLE_GRID 之类从未登记的前缀）；实现名冒用（引用了
    canonical_implementation.component 实现名而非 capability_id）。
    registered=false 的 gap 中间态是合法的（由 gap 流程负责），不因之报错。
    """
    selection_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "component-selection-register"),
        None,
    )
    if not isinstance(selection_registry, dict):
        return []
    registered_caps, registered_patterns, implementation_names = _registered_component_and_pattern_ids(documents)

    errors: list[str] = []
    seen_demand_keys: dict[tuple[str, str, str, str], str] = {}
    for demand in selection_registry.get("component_demand", []) or []:
        if not isinstance(demand, dict):
            continue
        page_id = demand.get("page_id")
        region_id = demand.get("region_id")
        component_ref = demand.get("component_ref")
        instance_id = demand.get("instance_id") or ""
        if not (isinstance(page_id, str) and isinstance(region_id, str) and isinstance(component_ref, str)):
            continue
        if _is_todo(component_ref) or not component_ref.strip():
            continue
        component_ref = component_ref.strip()
        key = (page_id, region_id, component_ref, str(instance_id))
        prior_page = seen_demand_keys.get(key)
        if prior_page is not None:
            errors.append(
                f"component-selection-register: component_demand 重复条目 ({key[0]}, {key[1]}, {key[2]}, {key[3]})"
            )
        else:
            seen_demand_keys[key] = page_id

        registered = component_ref in registered_patterns if component_ref.startswith("PATTERN.") else component_ref in registered_caps
        if registered_caps and component_ref.casefold() in implementation_names:
            # 实现名冒用是比「未登记」更精确的臆造形态，优先判定。
            errors.append(
                f"component-selection-register: component_demand {component_ref!r} 是实现名而非 capability_id"
                f"（page {page_id!r} / region {region_id!r}）；必须引用语义能力 id"
            )
        elif registered_caps and not registered:
            errors.append(
                f"component-selection-register: component_demand 引用未登记 component_ref {component_ref!r}"
                f"（page {page_id!r} / region {region_id!r}）"
            )
    return errors


DESIGN_DECISION_SOURCES = (
    "skill-derived",
    "framework-default",
    "prototype-derived",
    "copied-css",
    "design-system",
    "manual",
)
# 与 manage_frontend_lifecycle.DESIGN_BASELINE_SOURCES 同源；validator 不反向
# import lifecycle（重依赖链），一致性由 tests 锁定。


def _cross_check_design_decisions(documents: dict[str, dict[str, Any]]) -> list[str]:
    """design-decisions 基线裁定台账 + 架构层 TODO 检查（复盘 §二.8）。

    视觉/架构基线多头来源（字体/侧边栏色/架构层冲突）时 owner 必须裁定唯一
    事实源：design-decisions.yaml 的每个决策条目必须有 topic/value/source/
    decided_by/decided_at，且同一 topic 只能有一个 ACTIVE 决策。
    architecture-constraints 的 TODO 层与协议 09 八层固定职责冲突，必须补齐
    或删除。两段 trigger 各自缺失即各自静默。
    """
    decisions_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "design-decisions"),
        None,
    )
    arch_constraints = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "architecture-constraints"),
        None,
    )
    if not isinstance(decisions_registry, dict) and not isinstance(arch_constraints, dict):
        return []
    errors: list[str] = []
    if isinstance(decisions_registry, dict):
        seen_ids: set[str] = set()
        active_by_topic: dict[str, list[str]] = {}
        for decision in decisions_registry.get("decisions", []) or []:
            if not isinstance(decision, dict):
                continue
            decision_id = decision.get("id")
            decision_label = decision_id if isinstance(decision_id, str) and decision_id.strip() else "(缺 id)"
            if isinstance(decision_id, str) and decision_id.strip():
                if decision_id in seen_ids:
                    errors.append(f"design-decisions: 决策 id {decision_id!r} 重复")
                seen_ids.add(decision_id)
            topic = decision.get("topic")
            if not isinstance(topic, str) or not topic.strip() or _is_todo(topic):
                errors.append(f"design-decisions: 决策 {decision_label!r} 缺少 topic 或为 TODO")
                continue
            value = decision.get("value")
            if not isinstance(value, str) or not value.strip() or _is_todo(value):
                errors.append(f"design-decisions: 决策 {decision_label!r} 的 value 未填或为 TODO")
            source = decision.get("source")
            if source not in DESIGN_DECISION_SOURCES:
                errors.append(
                    f"design-decisions: 决策 {decision_label!r} 的 source {source!r} 非法"
                    f"（允许: {', '.join(DESIGN_DECISION_SOURCES)}）"
                )
            decided_at = decision.get("decided_at")
            if not isinstance(decided_at, str) or not decided_at.strip():
                errors.append(f"design-decisions: 决策 {decision_label!r} 缺少 decided_at（裁定必须记录日期）")
            decided_by = decision.get("decided_by")
            if not isinstance(decided_by, str) or not decided_by.strip():
                errors.append(f"design-decisions: 决策 {decision_label!r} 缺少 decided_by（裁定必须记录裁定人）")
            status = str(decision.get("status", "ACTIVE")).upper()
            if status == "ACTIVE":
                active_by_topic.setdefault(topic, []).append(decision_label)
        for topic, ids in active_by_topic.items():
            if len(ids) > 1:
                errors.append(
                    f"design-decisions: topic {topic!r} 存在 {len(ids)} 个 ACTIVE 决策"
                    f" ({', '.join(ids)})——同一基线只能有一个唯一事实源"
                )
    if isinstance(arch_constraints, dict):
        for layer in arch_constraints.get("layers", []) or []:
            if not isinstance(layer, dict):
                continue
            layer_name = layer.get("layer")
            if isinstance(layer_name, str):
                cleaned = layer_name.strip()
                if cleaned.upper() == "TODO" or cleaned.upper().startswith("TODO:"):
                    errors.append(
                        f"architecture-constraints: 层 {layer_name!r} 未裁定（TODO 层与协议 09 "
                        "八层固定职责冲突）；补齐职责或删除该层"
                    )
    return errors


def _cross_check_external_truth(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """外部真相对齐 gate（复盘 §二.4，opt-in by file existence，机制内 fail-closed）。

    消费项目把 openapi.yaml 的端点清单导出为 openapi-index.yaml（形态契约见
    references/external-truth-contract.md）；文件存在即强制对齐：
    mock-contract.scenarios[].endpoint 必须命中索引中的 path 或 operation_id，
    未命中 = 臆造端点。文件不存在时整段静默（项目未接入外部真相工具链）。
    索引不可解析/结构不符/条目缺 path 同样阻断（存在即强制，不做降级）。
    """
    index_path = root.joinpath(*PurePosixPath(EXTERNAL_TRUTH_INDEX_PATH).parts)
    if not index_path.is_file():
        return []
    try:
        index = load_contract_object(index_path)
    except ContractModelError as exc:
        return [f"external-truth openapi-index 不可解析（存在即强制 fail-closed）: {exc}"]
    errors: list[str] = []
    if not isinstance(index, dict) or not isinstance(index.get("endpoints"), list):
        return [
            "external-truth openapi-index 结构不符：需要 {endpoints: [...]} "
            "（见 components/what-frontend-coding-should-do/references/external-truth-contract.md）"
        ]
    known: set[str] = set()
    seen_paths: set[str] = set()
    for endpoint in index["endpoints"]:
        if not isinstance(endpoint, dict):
            errors.append("external-truth openapi-index: endpoints[] 存在非对象条目")
            continue
        path = endpoint.get("path")
        if not isinstance(path, str) or not path.strip():
            errors.append("external-truth openapi-index: endpoints[] 条目缺少 path")
            continue
        if path in seen_paths:
            errors.append(f"external-truth openapi-index: path {path!r} 重复登记")
        seen_paths.add(path)
        known.add(path)
        operation_id = endpoint.get("operation_id")
        if isinstance(operation_id, str) and operation_id.strip():
            known.add(operation_id.strip())
    mock_contract = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "mock-contract"),
        None,
    )
    if not isinstance(mock_contract, dict):
        return errors
    for scenario in mock_contract.get("scenarios", []) or []:
        if not isinstance(scenario, dict):
            continue
        endpoint = scenario.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint.strip() or _is_todo(endpoint):
            continue
        if endpoint.strip() not in known:
            errors.append(
                f"mock-contract: scenario {scenario.get('scenario_id', '?')!r} 的 endpoint {endpoint.strip()!r} "
                "不在 external-truth openapi-index 中（臆造端点/operationId）；先补 openapi.yaml 再登记 mock"
            )
    return errors


def _cross_check_component_vendor_path(documents: dict[str, dict[str, Any]]) -> list[str]:
    """PR5: component spec-source dual-path check.

    A component entry with ``spec_source=vendor_ref`` MUST provide
    ``vendor_api_ref`` URIs pointing to the vendor library docs. A component
    entry with ``spec_source=self_built_spec`` MUST provide a
    ``self_built_spec_url`` (or equivalent project-owned spec). Entries that do
    not declare ``spec_source`` are silently skipped (backward compatible with
    pre-PR5 registries).
    """
    component_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "component-registry"),
        None,
    )
    if not isinstance(component_registry, dict):
        return []
    errors: list[str] = []
    for component in component_registry.get("components", []) or []:
        if not isinstance(component, dict):
            continue
        cap = component.get("capability_id", "?")
        spec_source = component.get("spec_source")
        if spec_source == "vendor_ref":
            refs = component.get("vendor_api_ref")
            if not isinstance(refs, list) or not refs:
                errors.append(
                    f"component-registry: {cap} spec_source=vendor_ref 但缺少 vendor_api_ref "
                    "(必须指向 vendor 官方 API 文档)"
                )
        elif spec_source == "self_built_spec":
            url = component.get("self_built_spec_url")
            if not isinstance(url, str) or not url.strip():
                errors.append(
                    f"component-registry: {cap} spec_source=self_built_spec 但缺少 self_built_spec_url "
                    "(自造组件必须提供项目级 spec)"
                )
    return errors


def _cross_check_api_migration_path(documents: dict[str, dict[str, Any]]) -> list[str]:
    """PR5: API lifecycle deprecation without migration path blocks.

    Any api-requirement-registry entry whose ``api_lifecycle`` is ``deprecated``
    or ``sunset`` MUST declare a ``migration_path`` so the project knows how to
    move off it.
    """
    api_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "api-requirement-registry"),
        None,
    )
    if not isinstance(api_registry, dict):
        return []
    errors: list[str] = []
    for req in api_registry.get("requirements", []) or []:
        if not isinstance(req, dict):
            continue
        lifecycle = req.get("api_lifecycle")
        if lifecycle not in ("deprecated", "sunset"):
            continue
        migration = req.get("migration_path")
        if not isinstance(migration, str) or not migration.strip():
            errors.append(
                f"api-requirement-registry: {req.get('id', '?')} api_lifecycle={lifecycle} "
                "但缺少 migration_path"
            )
    return errors


def _cross_check_style_governance(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """前端基础层治理 cross-check (Phase 2).

    Verifies the global style entry, token source-of-truth, and scans source for
    CSS violations. Only runs when the project's style-ownership-registry is
    present; otherwise it is silent so early-phase fixtures without a blueprint
    baseline are not blocked. Lazy imports avoid a circular dependency with
    compile_frontend_governance_factsources.
    """
    registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "style-ownership-registry"),
        None,
    )
    if not isinstance(registry, dict):
        return []

    errors: list[str] = []
    try:
        import compile_frontend_style_entry as style_entry_module  # noqa: E402
        import compile_frontend_tokens as tokens_module  # noqa: E402
        import scan_css_violations as css_scanner  # noqa: E402
    except ImportError as exc:
        return [f"样式治理脚本不可用，无法校验样式治理: {exc}"]

    try:
        entry_report = style_entry_module.compile_style_entry(root)
        errors.extend(f"style-entry: {msg}" for msg in entry_report.get("errors", []))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"style-entry 校验失败: {exc}")

    try:
        token_report = tokens_module.check_token_derivation(root)
        errors.extend(f"token-derivation: {msg}" for msg in token_report.get("errors", []))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"token-derivation 校验失败: {exc}")

    try:
        violations = css_scanner.scan_css_violations(root)
        for violation in violations:
            errors.append(
                f"css-violation: {violation['file']}:{violation['line']} "
                f"{violation['rule']} - {violation['reason']}"
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"css-violation 扫描失败: {exc}")

    return errors


def _is_todo(value: Any) -> bool:
    """True for placeholder values the human still needs to fill."""
    return isinstance(value, str) and (not value.strip() or value.startswith("TODO:"))


def blueprint_action_id(entry: Any) -> str:
    """Return the action id from a screen-blueprint action entry.

    The screen-blueprint schema requires ``action``, but some projects use
    ``action_id`` instead. This helper reads ``action`` first, falling back to
    ``action_id``, so both schema-compliant and legacy entries are recognized.
    Returns ``""`` if neither is present or the entry is not a dict.

    This fixes defect D (research 08-06): 4 compilers + the validator read
    ``action`` only, so projects using ``action_id`` had zero visible actions
    -- the validator's ``action.get("action", "")`` returned "" which
    ``_is_todo`` treated as a placeholder and silently skipped, masking the
    non-compliance until the new interaction/page-spec compilers exposed it.

    PR3 item 11: when the entry carries an ``instance_id`` (a discriminator for
    pages that bind the same action id more than once, e.g. EXPORT:all vs
    EXPORT:selected), the returned id is suffixed ``ACTION.X:instance_id``.
    Consumers that look the id up in a registry (action-placement-registry) or
    infer states from the semantic prefix MUST first strip the suffix via
    :func:`blueprint_action_base_id`. Entries without ``instance_id`` return
    the plain action id (backward compatible).
    """
    if not isinstance(entry, dict):
        return ""
    value = entry.get("action")
    if not isinstance(value, str) or not value.strip():
        value = entry.get("action_id")
    if not isinstance(value, str) or not value.strip():
        return ""
    action_id = value.strip()
    instance_id = entry.get("instance_id")
    if isinstance(instance_id, str) and instance_id.strip():
        return f"{action_id}:{instance_id.strip()}"
    return action_id


def blueprint_action_base_id(action_id: Any) -> str:
    """Strip the ``:instance_id`` suffix from an action id (PR3 item 11).

    Semantic action ids use ``.`` as the segment separator and never contain
    ``:``, so the first ``:`` (if any) marks the start of the instance suffix.
    ``ACTION.EXPORT:all`` -> ``ACTION.EXPORT``; a plain ``ACTION.EDIT`` passes
    through unchanged. Use this before looking the id up in
    action-placement-registry, inferring states from the semantic prefix, or
    mapping it to an API requirement type - those operate on the base action.
    """
    if not isinstance(action_id, str) or not action_id:
        return ""
    return action_id.split(":", 1)[0]


def _cross_check_state_data_model_governance(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """状态分类与数据模型治理 cross-check (Phase 4).

    Fail-closed on:
    - any state in state-ownership-matrix missing an owner;
    - duplicated owner across the matrix;
    - complex pages/workflows (3+ states or transitions) without a state machine;
    - API DTO fields bound directly to a form model (missing Domain/View layer).

    Only runs when a state-ownership-matrix is present; otherwise silent.
    """
    del root  # reserved for future filesystem-level checks
    errors: list[str] = []

    state_matrix = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "state-ownership-matrix"),
        None,
    )
    machine_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "state-machine-registry"),
        None,
    )
    data_model_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "data-model-registry"),
        None,
    )
    process_model = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "process-task-interface-model"),
        None,
    )

    if not isinstance(state_matrix, dict):
        return errors

    # State ownership checks.  治理原则是「每个 state 有唯一 owner」：owner 是
    # 标量字段，天然保证一个 state 只有一个 owner；而「一个 owner 持有多个
    # state」是正确形态（如一个 vue-query hook 同时拥有 data/isLoading/error/
    # isFetching/refetch）。真正要拦的是同一 state_id 被不同 owner 重复声明。
    # 见 doc/pomaster-retrospective.md §7.1。
    seen_state_owners: dict[str, str] = {}
    for state in state_matrix.get("states", []) or []:
        if not isinstance(state, dict):
            continue
        state_id = state.get("state_id", "?")
        owner = state.get("owner")
        if not isinstance(owner, str) or not owner.strip():
            errors.append(f"state-ownership-matrix: state {state_id!r} 缺少 owner")
            continue
        if isinstance(state_id, str) and state_id.strip():
            prior_owner = seen_state_owners.get(state_id)
            if prior_owner is not None and prior_owner != owner:
                errors.append(
                    f"state-ownership-matrix: state {state_id!r} 被 {prior_owner!r} 与 {owner!r} 重复声明所有权"
                )
            seen_state_owners[state_id] = owner

    # Complex-flow state-machine check
    complex_page_ids: set[str] = set()
    if isinstance(process_model, dict):
        page_state_counts: dict[str, int] = {}
        for state in process_model.get("states", []) or []:
            if isinstance(state, dict):
                page_id = state.get("page_id")
                if isinstance(page_id, str) and page_id:
                    page_state_counts[page_id] = page_state_counts.get(page_id, 0) + 1
        for page_id, count in page_state_counts.items():
            if count >= 3:
                complex_page_ids.add(page_id)
        for transition in process_model.get("transitions", []) or []:
            if not isinstance(transition, dict):
                continue
            for field in ("from", "to", "from_page", "to_page", "source", "target"):
                page_id = transition.get(field)
                if isinstance(page_id, str) and page_id:
                    complex_page_ids.add(page_id)

    machine_page_ids: set[str] = set()
    if isinstance(machine_registry, dict):
        for machine in machine_registry.get("machines", []) or []:
            if not isinstance(machine, dict):
                continue
            scope = machine.get("scope")
            if isinstance(scope, dict):
                for page_id in scope.get("page_ids", []) or []:
                    if isinstance(page_id, str):
                        machine_page_ids.add(page_id)

    for page_id in sorted(complex_page_ids):
        if page_id not in machine_page_ids:
            errors.append(f"state-machine-registry: page {page_id!r} 存在复杂流程但未声明状态机")

    # Data model layering check: form model must not source directly from api_dto.
    if isinstance(data_model_registry, dict):
        models_by_id: dict[str, dict[str, Any]] = {
            str(m["id"]): m
            for m in data_model_registry.get("models", []) or []
            if isinstance(m, dict) and isinstance(m.get("id"), str)
        }
        for model_id, model in models_by_id.items():
            if model.get("layer") != "form":
                continue
            source_id = model.get("source_model_id")
            if not isinstance(source_id, str):
                continue
            source_model = models_by_id.get(source_id)
            if isinstance(source_model, dict) and source_model.get("layer") == "api_dto":
                errors.append(
                    f"data-model-registry: form model {model_id!r} 直接从 api_dto {source_id!r} 派生，必须经过 domain/view 层"
                )

    return errors


def _cross_check_api_http_client_governance(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """API 契约、HTTP Client 与错误映射治理 cross-check (Phase 5).

    Fail-closed on:
    - api-requirement classification missing or not in request-classification;
    - http-client-policy missing authClient/appClient separation;
    - auth endpoints not excluded from business recovery;
    - 401/403 policies not declared or identical;
    - session refresh missing single-flight;
    - expected backend error codes lacking error-to-ui-state mapping;
    - error-to-ui-state mappings lacking user-message-catalog entry.

    Silent when the trigger artifacts (api-requirement-registry / http-client-policy)
    are absent, so early-phase fixtures without a blueprint baseline are not blocked.
    """
    errors: list[str] = []
    api_requirements = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "api-requirement-registry"),
        None,
    )
    request_classification = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "request-classification"),
        None,
    )
    http_client_policy = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "http-client-policy"),
        None,
    )
    api_error_mapping = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "api-error-mapping"),
        None,
    )
    error_to_ui_state = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "error-to-ui-state"),
        None,
    )
    user_message_catalog = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "user-message-catalog"),
        None,
    )

    if not isinstance(api_requirements, dict):
        return errors  # silent when API requirements are not yet planned

    valid_classes: set[str] = set()
    if isinstance(request_classification, dict):
        for cls in request_classification.get("classes", []) or []:
            if isinstance(cls, dict) and isinstance(cls.get("id"), str):
                valid_classes.add(cls["id"])

    if isinstance(request_classification, dict) and not valid_classes:
        errors.append("request-classification: 缺少有效的请求分类")

    expected_errors: set[str] = set()
    auth_or_refresh_ids: set[str] = set()
    for requirement in api_requirements.get("requirements", []) or []:
        if not isinstance(requirement, dict):
            continue
        req_id = requirement.get("id")
        classification = requirement.get("classification")
        if isinstance(classification, str) and not _is_todo(classification):
            if valid_classes and classification not in valid_classes:
                errors.append(
                    f"api-requirement-registry: requirement {req_id!r} classification {classification!r} 不在 request-classification 中"
                )
        elif isinstance(request_classification, dict):
            errors.append(f"api-requirement-registry: requirement {req_id!r} 缺少 classification")
        for code in requirement.get("expected_errors", []) or []:
            if isinstance(code, str) and not _is_todo(code):
                expected_errors.add(code)
        if classification in ("AUTH", "SESSION_REFRESH"):
            if isinstance(req_id, str):
                auth_or_refresh_ids.add(req_id)

    if isinstance(http_client_policy, dict):
        clients = http_client_policy.get("clients", []) or []
        client_ids = {c.get("id") for c in clients if isinstance(c, dict)}
        if "authClient" not in client_ids:
            errors.append("http-client-policy: 缺少 authClient")
        if "appClient" not in client_ids:
            errors.append("http-client-policy: 缺少 appClient")

        auth_client = next((c for c in clients if isinstance(c, dict) and c.get("id") == "authClient"), None)
        app_client = next((c for c in clients if isinstance(c, dict) and c.get("id") == "appClient"), None)

        if isinstance(auth_client, dict):
            recovery = auth_client.get("recovery", {})
            if recovery.get("excluded_from_business_recovery") is not True:
                errors.append("http-client-policy: authClient 必须从业务恢复拦截器中排除")
            endpoints = auth_client.get("endpoints", []) or []
            auth_paths = {ep.split()[-1] if isinstance(ep, str) else "" for ep in endpoints}
            for required in ("/auth/login", "/auth/refresh", "/auth/me"):
                if required not in auth_paths:
                    errors.append(f"http-client-policy: authClient 缺少 endpoint {required}")

        if isinstance(app_client, dict):
            recovery = app_client.get("recovery", {})
            policy_401 = recovery.get("401_policy")
            policy_403 = recovery.get("403_policy")
            if not isinstance(policy_401, str) or _is_todo(policy_401):
                errors.append("http-client-policy: appClient 缺少 401_policy")
            if not isinstance(policy_403, str) or _is_todo(policy_403):
                errors.append("http-client-policy: appClient 缺少 403_policy")
            if isinstance(policy_401, str) and isinstance(policy_403, str) and policy_401 == policy_403:
                errors.append("http-client-policy: appClient 401_policy 与 403_policy 必须不同")
            if recovery.get("single_flight_refresh") is not True:
                errors.append("http-client-policy: appClient 必须声明 single_flight_refresh=true")
            if recovery.get("max_replay_per_request", 1) != 1:
                errors.append("http-client-policy: appClient 原请求最多重放一次 (max_replay_per_request=1)")
    elif isinstance(api_requirements, dict):
        # Once API requirements exist, HTTP client policy is mandatory.
        errors.append("api-requirement-registry 已存在但缺少 http-client-policy")

    # Error mapping chain coverage.
    if isinstance(error_to_ui_state, dict):
        mapped_codes = {
            m.get("backend_code") for m in error_to_ui_state.get("mappings", []) or []
            if isinstance(m, dict) and isinstance(m.get("backend_code"), str)
        }
        for code in sorted(expected_errors):
            if code not in mapped_codes:
                errors.append(f"error-to-ui-state: 缺少 expected error {code!r} 的映射")
        if isinstance(user_message_catalog, dict):
            valid_messages = {
                m.get("id") for m in user_message_catalog.get("messages", []) or []
                if isinstance(m, dict) and isinstance(m.get("id"), str)
            }
            for mapping in error_to_ui_state.get("mappings", []) or []:
                if not isinstance(mapping, dict):
                    continue
                ref = mapping.get("user_message_ref")
                if isinstance(ref, str) and ref not in valid_messages:
                    errors.append(f"error-to-ui-state: mapping {mapping.get('id')!r} 引用的 user_message_ref {ref!r} 不在 user-message-catalog 中")
    elif expected_errors:
        errors.append("api-requirement-registry 声明了 expected_errors 但缺少 error-to-ui-state 映射")

    return errors


def _cross_check_page_composition(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """六层页面组合治理 cross-check (Phase 3).

    Verifies that every Screen Blueprint references registered templates, slots,
    and actions, and that navigation transitions reference existing pages.
    Placeholder TODO values are skipped (the Screen Blueprint status / human
    review gate handles incomplete drafts).
    """
    del root  # reserved for future filesystem-level checks
    errors: list[str] = []

    template_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "page-template-registry"),
        None,
    )
    anatomy_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "page-anatomy-registry"),
        None,
    )
    action_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "action-placement-registry"),
        None,
    )
    nav_registry = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "navigation-transition-registry"),
        None,
    )
    process_model = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "process-task-interface-model"),
        None,
    )

    if not isinstance(template_registry, dict):
        return errors

    valid_templates: dict[str, dict[str, Any]] = {
        str(t["id"]): t
        for t in template_registry.get("templates", []) or []
        if isinstance(t, dict) and isinstance(t.get("id"), str)
    }
    valid_slots: set[str] = {
        str(s["id"])
        for s in (anatomy_registry.get("slots", []) if isinstance(anatomy_registry, dict) else [])
        if isinstance(s, dict) and isinstance(s.get("id"), str)
    }
    valid_actions: dict[str, dict[str, Any]] = {
        str(a["id"]): a
        for a in (action_registry.get("actions", []) if isinstance(action_registry, dict) else [])
        if isinstance(a, dict) and isinstance(a.get("id"), str)
    }

    page_ids: set[str] = set()
    if isinstance(process_model, dict):
        for page in process_model.get("pages", []) or []:
            if isinstance(page, dict) and isinstance(page.get("id"), str):
                page_ids.add(page["id"])

    screen_blueprints: dict[str, dict[str, Any]] = {}
    for relative, document in documents.items():
        if not isinstance(document, dict) or document.get("document_type") != "screen-blueprint":
            continue
        screen_blueprints[relative] = document
        page = document.get("page")
        if isinstance(page, dict) and isinstance(page.get("id"), str):
            page_ids.add(page["id"])

    # PR-10: pre-collect surface_kind / view-switch groups for sibling counting.
    surface_kinds: dict[str, str] = {}
    view_groups: dict[str, list[str]] = {}
    for document in screen_blueprints.values():
        page = document.get("page")
        if not isinstance(page, dict):
            continue
        pid = page.get("id")
        if not isinstance(pid, str):
            continue
        kind = page.get("surface_kind", "page")
        if isinstance(kind, str):
            surface_kinds[pid] = kind
        if kind == "view":
            view_switch = page.get("view_switch")
            if isinstance(view_switch, dict):
                group_id = view_switch.get("group")
                if isinstance(group_id, str) and group_id:
                    view_groups.setdefault(group_id, []).append(pid)

    for relative, document in screen_blueprints.items():
        page = document.get("page")
        if not isinstance(page, dict):
            continue

        template = page.get("template")
        template_id = str(template.get("id", "")) if isinstance(template, dict) else ""
        if template_id and not _is_todo(template_id) and template_id not in valid_templates:
            errors.append(f"{relative}: page.template.id {template_id!r} 未在 page-template-registry 中登记")

        # 模板已声明 slot_order 时，蓝图 slot 必须登记在其中（复盘 §二.1 场景：
        # 蓝图声明 page-template 未登记的插槽不被拦截）。slot_order 缺失/为空
        # = 模板作者未声明布局，静默跳过，不做回溯阻断（裁定 D4）；anatomy
        # 层的 slot 存在性校验独立生效。
        declared_slot_order: list[str] | None = None
        template_entry = valid_templates.get(template_id)
        if isinstance(template_entry, dict):
            declared = template_entry.get("slot_order")
            if isinstance(declared, list):
                declared_slot_order = [str(item) for item in declared]

        regions = page.get("regions")
        if isinstance(regions, list):
            for region in regions:
                if not isinstance(region, dict):
                    continue
                region_id = str(region.get("id") or "?")
                slots = region.get("slots")
                if isinstance(slots, dict):
                    for slot_key in slots.keys():
                        if not _is_todo(slot_key) and slot_key not in valid_slots:
                            errors.append(f"{relative}: region {region_id} 引用未登记 slot {slot_key!r}")
                        if declared_slot_order is not None and slot_key not in declared_slot_order:
                            errors.append(
                                f"{relative}: region {region_id} slot {slot_key!r} 未在模板 {template_id!r} 的 slot_order 中登记"
                            )

        actions = page.get("actions")
        button_groups = page.get("button_groups") or []
        valid_group_ids = {
            str(g["id"]) for g in button_groups
            if isinstance(g, dict) and isinstance(g.get("id"), str)
        }

        def _check_action(action: dict, context: str = "") -> None:
            action_id = blueprint_action_id(action)
            if not action_id or _is_todo(action_id):
                return
            base_id = blueprint_action_base_id(action_id)
            if base_id not in valid_actions:
                errors.append(f"{relative}: {context}action {action_id!r} 引用未登记 action")
                return
            slot_override = action.get("slot", "")
            forbidden = valid_actions[base_id].get("forbidden_slots") or []
            if not _is_todo(slot_override) and slot_override in forbidden:
                errors.append(f"{relative}: {context}action {action_id!r} 禁止使用 slot {slot_override!r}")
            # PR-06: button grouping / alignment semantics.
            group_id = action.get("group")
            if isinstance(group_id, str) and group_id and not _is_todo(group_id) and group_id not in valid_group_ids:
                errors.append(f"{relative}: {context}action {action_id!r} 引用未声明 button_group {group_id!r}")
            align = action.get("align")
            if isinstance(align, str) and align and align not in {"left", "right", "center"}:
                errors.append(f"{relative}: {context}action {action_id!r} align={align!r} 非法（仅允许 left/right/center）")

        if isinstance(actions, list):
            for action in actions:
                if isinstance(action, dict):
                    _check_action(action)

        if isinstance(button_groups, list):
            for group in button_groups:
                if not isinstance(group, dict):
                    continue
                gid = str(group.get("id") or "?")
                align = group.get("align")
                if isinstance(align, str) and align and align not in {"left", "right", "center"}:
                    errors.append(f"{relative}: button_group {gid!r} align={align!r} 非法（仅允许 left/right/center）")

        # PR-07: modals own action set + trigger_action must also be registered.
        modals = page.get("modals")
        if isinstance(modals, list):
            for modal in modals:
                if not isinstance(modal, dict):
                    continue
                modal_id = str(modal.get("id") or "?")
                trigger = modal.get("trigger_action")
                if isinstance(trigger, str) and trigger and not _is_todo(trigger):
                    base_trigger = blueprint_action_base_id(trigger)
                    if base_trigger not in valid_actions:
                        errors.append(f"{relative}: modal {modal_id!r} trigger_action {trigger!r} 引用未登记 action")
                for action in modal.get("actions", []) or []:
                    if isinstance(action, dict):
                        _check_action(action, context=f"modal {modal_id!r} ")

        # PR-10: surface_kind/view_switch semantic constraints.
        page_id = page.get("id")
        surface_kind = surface_kinds.get(page_id, "page")
        navigation = page.get("navigation") or {}
        if surface_kind == "subpage":
            parent = navigation.get("parent")
            if not isinstance(parent, str) or _is_todo(parent):
                errors.append(f"{relative}: surface_kind=subpage 但 navigation.parent 未声明")
        elif surface_kind == "view":
            view_switch = page.get("view_switch")
            group_id = view_switch.get("group") if isinstance(view_switch, dict) else None
            if not isinstance(group_id, str) or not group_id or _is_todo(group_id):
                errors.append(f"{relative}: surface_kind=view 但 view_switch.group 未声明")
            elif len(view_groups.get(group_id, [])) < 2:
                errors.append(
                    f"{relative}: view_switch.group {group_id!r} 仅有 1 个 view（view switch 至少需要 2 个 sibling）"
                )

    if isinstance(nav_registry, dict):
        for transition in nav_registry.get("transitions", []) or []:
            if not isinstance(transition, dict):
                continue
            tid = str(transition.get("id") or "?")
            for field in ("from", "to"):
                page_id = transition.get(field, "")
                if not _is_todo(page_id) and page_id not in page_ids:
                    errors.append(
                        f"navigation-transition {tid}: {field}={page_id!r} 未在 process-task-interface / screen-blueprints 中登记"
                    )

    return errors


def _cross_check_readiness_dimensions(documents: dict[str, dict[str, Any]]) -> list[str]:
    """10-dimension readiness governance cross-check (Phase 6).

    Fail-closed when an authoritative ``predevelopment-consistency-report`` is
    present: every dimension and the overall status must be ``APPROVED``.
    Silent when the report is absent, so early-phase fixtures are not blocked.
    """
    report = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "predevelopment-consistency-report"),
        None,
    )
    if not isinstance(report, dict):
        return []
    errors: list[str] = []
    dimensions = report.get("dimensions")
    if not isinstance(dimensions, list):
        errors.append("predevelopment-consistency-report 缺少 dimensions")
        return errors
    for dimension in dimensions:
        if not isinstance(dimension, dict):
            continue
        dim_id = str(dimension.get("id") or "?")
        status = dimension.get("status")
        readiness_state = dimension.get("readiness_state")
        if status != "APPROVED" or readiness_state != "APPROVED":
            errors.append(
                f"predevelopment-consistency-report dimension {dim_id} 状态为 {status}/{readiness_state}，必须 APPROVED"
            )
    if report.get("overall_status") != "APPROVED":
        errors.append(
            f"predevelopment-consistency-report overall_status 为 {report.get('overall_status')}，必须 APPROVED"
        )
    return errors


def _cross_check_ai_coding_violations(root: Path) -> list[str]:
    """AI forbidden coding behavior cross-check (Phase 6).

    Runs ``scan_ai_coding_violations`` against the source tree and blocks on any
    discovered violation. The scanner is robust to missing registries; a project
    with no source files simply produces no violations.
    """
    try:
        import scan_ai_coding_violations as scanner  # noqa: E402
    except ImportError as exc:
        return [f"AI 禁止行为扫描脚本不可用，无法校验 AI 禁止行为: {exc}"]
    try:
        violations = scanner.scan_ai_coding_violations(root)
    except Exception as exc:  # noqa: BLE001
        return [f"AI 禁止行为扫描失败: {exc}"]
    errors: list[str] = []
    for violation in violations:
        errors.append(
            f"ai-coding-violation: {violation['file']}:{violation['line']} "
            f"{violation['rule']} ({violation['severity']}) - {violation['reason']}"
        )
    return errors


def _cross_check_migration_completion(root: Path) -> list[str]:
    """Migration completion zero-reference cross-check (Phase 6).

    Fail-closed when ``outputs/frontend/10_planned/migration-ledger.yaml`` exists
    and any migration item is not closed or reports remaining legacy references.
    Silent when the ledger is absent, so projects without migration work are not
    blocked.
    """
    ledger_path = root / "outputs" / "frontend" / "10_planned" / "migration-ledger.yaml"
    if not ledger_path.is_file():
        return []
    try:
        import scan_migration_completion as scanner  # noqa: E402
    except ImportError as exc:
        return [f"迁移完成扫描脚本不可用，无法校验迁移闭环: {exc}"]
    try:
        results = scanner.scan_migration_completion(root)
    except Exception as exc:  # noqa: BLE001
        return [f"迁移完成扫描失败: {exc}"]
    errors: list[str] = []
    for row in results:
        item = str(row.get("item") or "?")
        if not row.get("closed"):
            blockers = row.get("blockers") or []
            if blockers:
                errors.append(f"migration-ledger item {item}: " + "; ".join(str(b) for b in blockers))
            else:
                errors.append(f"migration-ledger item {item} 未完成零引用闭环")
    return errors


def _cross_check_prototype_extraction(root: Path) -> list[str]:
    """原型双层提取 cross-check（UX 五层模型）.

    Conditional on the project's design baseline: it fail-closes only when
    ``style-ownership-registry.yaml`` declares
    ``design_baseline.baseline_source == "prototype-derived"``. A project whose
    look came from a skill / framework default / existing design system has no
    prototype to extract, so the gate stays silent rather than demanding
    artifacts that cannot exist.

    When a prototype IS the design source, both extraction outputs are required:
    ``prototype-ux-content-spec.yaml`` (范围层+结构层+框架层) and
    ``prototype-visual-spec.yaml`` (表现层). Keeping them separate is what lets a
    project decline the prototype's styling via ``style_adoption`` while still
    being held to every UX element the prototype expressed - including the
    aspects prototypes habitually omit (permissions, error/loading/empty states,
    concurrency, keyboard behaviour, API contracts, audit).
    """
    try:
        import compile_frontend_prototype_extraction as prototype_module  # noqa: E402
    except ImportError as exc:
        return [f"原型提取脚本不可用，无法校验原型双层提取: {exc}"]
    try:
        if not (prototype_module.is_prototype_derived(root) or prototype_module.is_spec_derived(root)):
            return []
        report = prototype_module.check_prototype_extraction(root)
    except Exception as exc:  # noqa: BLE001
        return [f"原型提取校验失败: {exc}"]
    return [f"prototype-extraction: {msg}" for msg in report.get("errors", [])]


def _cross_check_interaction_contracts(root: Path) -> list[str]:
    """交互契约治理 cross-check（手势->动作->接口层，UX 五层 gap B）.

    Opt-in via file presence: silent when ``interaction-contract-registry.yaml``
    is absent (existing projects are not retroactively blocked), fail-closed
    once a project adopts it. When present, every Screen Blueprint action must
    have a declared interaction trigger (click/double-click/hover/focus/drag/
    select/...), every interaction's action_id and api_requirement_ids must
    resolve, and every interaction must be APPROVED/CONDITIONAL with a real
    trigger type. Keyboard-exclusive gestures (drag/hover/context-menu) must
    declare a keyboard equivalent (protocol 23).
    """
    registry_path = root / "outputs" / "frontend" / "10_planned" / "interaction-contract-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import compile_frontend_interaction_contracts as interaction_module  # noqa: E402
    except ImportError as exc:
        return [f"交互契约脚本不可用，无法校验交互治理: {exc}"]
    try:
        report = interaction_module.check_interaction_contracts(root)
    except Exception as exc:  # noqa: BLE001
        return [f"交互契约校验失败: {exc}"]
    return [f"interaction-contract: {msg}" for msg in report.get("errors", [])]


def _cross_check_page_spec(root: Path) -> list[str]:
    """页面级 tech spec 覆盖 gate（PAGE_SPEC_READY）.

    Opt-in via file presence: silent when ``page-readiness-registry.yaml`` is
    absent (existing projects are not retroactively blocked), fail-closed once
    a project adopts it. When present, every Screen Blueprint page must have a
    READY/CONDITIONAL entry with consistent readiness booleans. This is a
    COVERAGE gate - it does NOT re-implement the 11 per-concern P2 collectors;
    the readiness booleans are derived by compile_frontend_page_spec.py.
    """
    registry_path = root / "outputs" / "frontend" / "10_planned" / "page-readiness-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import compile_frontend_page_spec as page_spec_module  # noqa: E402
    except ImportError as exc:
        return [f"页面 spec 脚本不可用，无法校验页面级就绪: {exc}"]
    try:
        report = page_spec_module.check_page_spec(root)
    except Exception as exc:  # noqa: BLE001
        return [f"页面 spec 校验失败: {exc}"]
    return [f"page-spec: {msg}" for msg in report.get("errors", [])]


def _cross_check_performance(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """性能门禁 cross-check (PR6 §25 性能工程全量).

    Reads ``performance-budget`` (PR5 §21) + ``performance-test-results`` (PR6
    scanner, if run with --confirm) and fail-closes only on ``status=BLOCKED``
    (a measured metric over budget). ``NOT_RUN`` does not block (未跑不阻断):
    a project that has not wired in the browser tooling / not run the scanner is
    not retroactively blocked. Silent when neither artifact is present, so
    early-phase fixtures without a performance baseline are not blocked.

    Belt-and-suspenders: when both the budget and measured bundle metrics are
    present, the bundle budget is re-evaluated against the measured bytes so a
    stale results file (budget tightened after the scan ran) is still caught.
    """
    del root  # documents carries the loaded artifacts; re-eval uses the scanner module
    budget = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "performance-budget"),
        None,
    )
    results = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "performance-test-results"),
        None,
    )
    if not isinstance(results, dict):
        # No test results -> NOT_RUN. Do not block even when a budget exists
        # (the budget is an architecture-time constraint; not having measured
        # yet is not a delivery violation).
        return []
    if not isinstance(budget, dict) and not isinstance(results, dict):
        return []

    errors: list[str] = []
    # Fail-closed on any BLOCKED category (over budget).
    for category in results.get("categories", []) or []:
        if not isinstance(category, dict):
            continue
        if category.get("status") == "BLOCKED":
            errors.append(
                f"performance-test-results: category {category.get('id')!r} 状态为 BLOCKED - "
                f"{category.get('note', '')}"
            )

    # Re-verify the bundle budget against the measured bytes (catches stale
    # results where the budget was tightened after the scan ran).
    if isinstance(budget, dict):
        try:
            import scan_frontend_performance as perf_module  # noqa: E402
        except ImportError as exc:
            return errors + [f"性能扫描脚本不可用，无法复核 bundle 预算: {exc}"]
        bundle_category = next(
            (
                c for c in results.get("categories", []) or []
                if isinstance(c, dict) and c.get("id") == "bundle"
            ),
            None,
        )
        if isinstance(bundle_category, dict):
            metrics = bundle_category.get("metrics")
            if isinstance(metrics, dict) and isinstance(metrics.get("total_js_bytes"), int):
                initial_load = budget.get("initial_load")
                js_budget = initial_load.get("js") if isinstance(initial_load, dict) else None
                if isinstance(js_budget, dict):
                    status, note = perf_module.evaluate_bundle_budget(
                        js_budget.get("max"), js_budget.get("unit"), metrics["total_js_bytes"]
                    )
                    if status == "BLOCKED":
                        errors.append(f"performance-budget: initial_load.js 超预算 - {note}")
    return errors


def _cross_check_observability(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """可观测性门禁 cross-check，协议来源为 active 31/34/40。

    Reads ``observability-scan-results`` (PR1 scanner, if run with --confirm) and
    fail-closes only on ``status=BLOCKED``. ``NOT_RUN`` does not block (未跑不阻断):
    mid-stage spec 驱动，post-scan 测量。Silent when no scan results exist, so
    projects that have not wired the observability tooling are not retroactively
    blocked.
    """
    del root  # documents carries the loaded artifacts
    results = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "observability-scan-results"),
        None,
    )
    if not isinstance(results, dict):
        return []
    errors: list[str] = []
    expected_protocol_sources = [
        "universal:performance-protocol",
        "universal:monitoring-logging-protocol",
        "universal:analytics-protocol",
    ]
    if results.get("protocol_sources") != expected_protocol_sources:
        errors.append(
            "observability-scan-results.protocol_sources 必须精确绑定 active 31/34/40 协议"
        )
    for category in results.get("categories", []) or []:
        if not isinstance(category, dict):
            continue
        if category.get("status") == "BLOCKED":
            errors.append(
                f"observability-scan-results: category {category.get('id')!r} 状态为 BLOCKED - "
                f"{category.get('note', '')}"
            )
    return errors


def _cross_check_security(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """安全门禁 cross-check (PR2 security 横切治理).

    Reads ``security-scan-results`` (PR2 scanner, if run with --confirm) and
    fail-closes only on ``status=BLOCKED``. ``NOT_RUN`` does not block (未跑不阻断):
    mid-stage spec 驱动，post-scan 测量。Silent when no scan results exist, so
    projects that have not wired the security tooling are not retroactively
    blocked.
    """
    del root  # documents carries the loaded artifacts
    results = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "security-scan-results"),
        None,
    )
    if not isinstance(results, dict):
        return []
    errors: list[str] = []
    for category in results.get("categories", []) or []:
        if not isinstance(category, dict):
            continue
        if category.get("status") == "BLOCKED":
            errors.append(
                f"security-scan-results: category {category.get('id')!r} 状态为 BLOCKED - "
                f"{category.get('note', '')}"
            )
    return errors


def _cross_check_i18n(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """国际化门禁 cross-check (PR3 i18n 横切治理).

    Reads ``i18n-scan-results`` (PR3 scanner, if run with --confirm) and
    fail-closes only on ``status=BLOCKED``. ``NOT_RUN`` does not block (未跑不阻断):
    mid-stage spec 驱动，post-scan 测量。Silent when no scan results exist, so
    projects that have not wired the i18n tooling are not retroactively blocked.
    """
    del root  # documents carries the loaded artifacts
    results = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "i18n-scan-results"),
        None,
    )
    if not isinstance(results, dict):
        return []
    errors: list[str] = []
    for category in results.get("categories", []) or []:
        if not isinstance(category, dict):
            continue
        if category.get("status") == "BLOCKED":
            errors.append(
                f"i18n-scan-results: category {category.get('id')!r} 状态为 BLOCKED - "
                f"{category.get('note', '')}"
            )
    return errors


def _cross_check_a11y(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """可访问性门禁 cross-check (PR4 a11y 横切治理).

    Reads ``a11y-scan-results`` (PR4 scanner, if run with --confirm) and
    fail-closes only on ``status=BLOCKED``. ``NOT_RUN`` does not block (未跑不阻断)：
    mid-stage spec 驱动，post-scan 测量。Silent when no scan results exist, so
    projects that have not wired the a11y tooling are not retroactively blocked.
    """
    del root  # documents carries the loaded artifacts
    results = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "a11y-scan-results"),
        None,
    )
    if not isinstance(results, dict):
        return []
    errors: list[str] = []
    for category in results.get("categories", []) or []:
        if not isinstance(category, dict):
            continue
        if category.get("status") == "BLOCKED":
            errors.append(
                f"a11y-scan-results: category {category.get('id')!r} 状态为 BLOCKED - "
                f"{category.get('note', '')}"
            )
    return errors


MAINTENANCE_RECEIPT_PREFIX = "outputs/frontend/20_verified/receipts/"
LANE_RECEIPT_PATHS = {
    "anatomy_lane": "outputs/frontend/20_verified/lane-receipts/anatomy/{task}.yaml",
    "handoff_lane": "outputs/handoffs/frontend-to-backend/sync-receipts/{task}.yaml",
}


def _cross_check_receipt_digests(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """Maintenance receipts re-checked by value (P3-7, PM-OUT-06).

    Every frontend maintenance receipt's bound lane receipts must still exist.
    The receipt the lifecycle currently stands on (anatomy track ``current`` and
    bound to the same anatomy lane digest and review range) is recomputed in
    full: ``source_digest`` over the lifecycle verification reconciliation and
    both lane receipts, and each lane's exact digest.  Older receipts are
    history: later maintenance may legitimately refresh their lane files.
    """
    from delivery_truth_contract import maintenance_receipt_digests  # noqa: PLC0415

    lifecycle = documents.get("outputs/frontend/10_planned/00_lifecycle.yaml") or {}
    tracks = lifecycle.get("tracks") if isinstance(lifecycle.get("tracks"), dict) else {}
    anatomy_track = tracks.get("anatomy") if isinstance(tracks.get("anatomy"), dict) else {}
    errors: list[str] = []
    for relative, receipt in sorted(documents.items()):
        if (
            not relative.startswith(MAINTENANCE_RECEIPT_PREFIX)
            or not isinstance(receipt, dict)
            or receipt.get("document_type") != "frontend-maintenance-receipt"
        ):
            continue
        task = receipt.get("task_id")
        lanes: dict[str, dict[str, Any] | None] = {}
        for key, template in LANE_RECEIPT_PATHS.items():
            binding = receipt.get(key) if isinstance(receipt.get(key), dict) else {}
            if binding.get("receipt_sha256") is None:
                lanes[key] = None
                continue
            lane_path = template.format(task=task)
            lane = documents.get(lane_path)
            if lane is None and (root / lane_path).is_file():
                try:
                    lane = load_contract_object(root / lane_path)
                except ContractModelError:
                    lane = None
            if not isinstance(lane, dict):
                errors.append(f"{relative}: {key} 绑定的 {lane_path} 不存在或不可解析")
                lanes[key] = None
                continue
            lanes[key] = lane
        bound_anatomy = (receipt.get("anatomy_lane") or {}).get("receipt_sha256") if isinstance(
            receipt.get("anatomy_lane"), dict
        ) else None
        current = (
            anatomy_track.get("state") == "current"
            and bound_anatomy is not None
            and anatomy_track.get("receipt_sha256") == bound_anatomy
            and anatomy_track.get("review_range") == receipt.get("review_range")
        )
        if not current or any(
            lanes.get(key) is None and (receipt.get(key) or {}).get("receipt_sha256") is not None
            for key in LANE_RECEIPT_PATHS
        ):
            continue
        digests = maintenance_receipt_digests(
            lifecycle.get("verification_reconciliation"), lanes["anatomy_lane"], lanes["handoff_lane"],
        )
        if receipt.get("source_digest") != digests["source_digest"]:
            errors.append(
                f"{relative}: source_digest 与按值复算不一致（lifecycle verification_reconciliation + lane 收据）"
            )
        for key, digest_key in (("anatomy_lane", "anatomy_receipt_sha256"), ("handoff_lane", "handoff_receipt_sha256")):
            if (receipt.get(key) or {}).get("receipt_sha256") != digests[digest_key]:
                errors.append(f"{relative}: {key}.receipt_sha256 与当前 lane 收据按值复算不一致")
    return errors


def _cross_check_gap_checklist(root: Path, documents: dict[str, dict[str, Any]]) -> list[str]:
    """GAP checklist 门禁 cross-check (PR7).

    Reads ``frontend-gap-checklist`` (opt-in via file presence). Fail-closed:
    - ``status == not_filled`` and ``decision`` is empty/None -> BLOCKED.
    - ``decision == defer`` and ``due_date`` is empty/None -> BLOCKED.

    Silent when the checklist is absent so existing projects are not retroactively
    blocked.
    """
    del root  # documents carries the loaded artifacts
    checklist = next(
        (d for d in documents.values() if isinstance(d, dict) and d.get("document_type") == "frontend-gap-checklist"),
        None,
    )
    if not isinstance(checklist, dict):
        return []
    errors: list[str] = []
    for item in checklist.get("items", []) or []:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        decision = item.get("decision")
        due_date = item.get("due_date")
        item_id = item.get("id", "<unknown>")
        if status == "not_filled" and not decision:
            errors.append(
                f"frontend-gap-checklist: item {item_id!r} status=not_filled 但缺少 decision - 必须显式决策"
            )
        if decision == "defer" and not due_date:
            errors.append(
                f"frontend-gap-checklist: item {item_id!r} decision=defer 但缺少 due_date - 必须设定截止日期"
            )
    return errors


def _snapshot_derivation_errors(documents: dict[str, dict[str, Any]]) -> list[str]:
    """P3-6 (PM-OUT-05): re-derive the verification snapshot's counts/modules from its sidecars."""

    verified = "outputs/frontend/20_verified"
    snapshot = documents.get(f"{verified}/00_verification-snapshot.yaml")
    if not isinstance(snapshot, dict):
        return []
    from scan_frontend_implementation import SIDECAR_NAMES  # noqa: PLC0415 - heavy scanner imports
    from reconcile_frontend_verification import snapshot_derivation_mismatches  # noqa: PLC0415

    sidecars = {name: documents.get(f"{verified}/{name}") for name in SIDECAR_NAMES}
    if any(not isinstance(value, dict) for value in sidecars.values()):
        return []
    return [
        f"{verified}/00_verification-snapshot.yaml: 派生字段 {field} 与 sidecar 不一致"
        f"（expected {expected!r}, actual {actual!r}）——用 scan + reconcile 重新生成，不得手改"
        for field, expected, actual in snapshot_derivation_mismatches(snapshot, sidecars)  # type: ignore[arg-type]
    ]


def validate_project(root: Path, index: dict[str, Any], contracts: dict[str, Any]) -> ValidationResult:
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
    # P3-1：全部 23 个 cross-check 经内容闸注册表执行（phase=code-check），错误集合与
    # 原手写调用清单等价；同一注册表也驱动 P2 authorize 与 ADVANCE 复判。
    errors.extend(run_gate_set(
        FRONTEND_GATES,
        GateContext(root=root, documents=documents, extra={"validator_namespace": globals()}),
        phase="code-check",
    ))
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
    errors.extend(_snapshot_derivation_errors(documents))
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
    phase = (lifecycle.get("phase") if isinstance(lifecycle, dict) else None) or "planning"
    visibility_warnings = _collect_opt_in_visibility(root, documents, phase)
    visibility_warnings.extend(_collect_provenance_warnings(documents))
    return ValidationResult(errors=sorted(set(errors)), warnings=sorted(set(visibility_warnings)))


def main(argv: Iterable[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract-index", type=Path, default=SCHEMA_ROOT / "contract-index.json")
    parser.add_argument("--document-contracts", type=Path, default=SCHEMA_ROOT / "document-contracts.json")
    parser.add_argument("--schema-bundle", type=Path, default=SCHEMA_ROOT / "frontend-delivery.schema.json")
    parser.add_argument("--document-type")
    parser.add_argument("--document", type=Path)
    parser.add_argument("--project-root", type=Path)
    args = parser.parse_args(list(argv) if argv is not None else None)
    errors: list[str] = []
    warnings: list[str] = []
    try:
        index, contracts, bundle = _load(args.contract_index), _load(args.document_contracts), _load(args.schema_bundle)
        errors.extend(validate_contract_index(index, contracts, bundle))
        if bool(args.document_type) != bool(args.document):
            errors.append("--document-type 与 --document 必须同时提供")
        elif args.document_type and args.document:
            errors.extend(validate_document(args.document_type, _load(args.document), contracts))
        if args.project_root:
            project_result = validate_project(args.project_root.resolve(), index, contracts)
            errors.extend(project_result.errors)
            warnings.extend(project_result.warnings)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(str(exc))
    report = {"ok": not errors, "errors": sorted(set(errors)), "warnings": sorted(set(warnings))}
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
