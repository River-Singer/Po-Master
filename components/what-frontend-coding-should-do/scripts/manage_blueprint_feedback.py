#!/usr/bin/env python3
"""管理 Frontend Delivery v2 的蓝图接入、BP 反馈与条件就绪例外。

所有输入均为 JSON-compatible YAML（严格 JSON）。会写文件的命令默认仅输出计划，
只有显式传入 ``--confirm`` 才会原子替换目标文件。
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
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
_POMASTER_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_POMASTER_SCRIPTS) not in sys.path:
    sys.path.append(str(_POMASTER_SCRIPTS))

from compile_frontend_technical_audit import verify_coverage_receipt
from output_path_policy import OutputPathError, resolve_output_path
from legal_advance import semantic_fingerprint, verify_approval_binding  # root scripts (O6)


ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
BP_STATUSES = {
    "coverage_status": {"missing", "partial", "complete"},
    "evidence_status": {
        "unsupported", "reported", "documented", "corroborated",
        "confirmed", "inferred", "conflicting",
    },
    "applicability": {"required", "conditional", "not_applicable", "deferred", "out_of_scope"},
    "maturity": {"discovery", "blueprint", "functional_design", "dev_ready", "accepted"},
    "approval_state": {"draft", "pending_review", "reviewed", "approved", "rejected", "superseded"},
    "effective_state": {"not_effective", "effective", "expired", "withdrawn"},
}
DISPOSITIONS = {"engineering-decision", "bp-feedback", "no-action"}
PRIORITIES = {"blocker", "high", "medium", "low"}
QUESTION_STATES = {
    "open", "awaiting-response", "answered-pending-normalization", "resolved",
    "accepted-risk", "deferred", "superseded", "stale", "conflict",
}
REDLINE_DOMAINS = {"security", "authorization", "compliance", "data-integrity"}
WAIVABLE_DOMAINS = {"performance", "compatibility", "usability", "cost", "schedule", "operability"}
EXCEPTION_STATUSES = {"proposed", "approved", "expired", "invalidated", "revoked"}


class ContractError(ValueError):
    """表示输入不满足已确认的 BP-to-Frontend 边界契约。"""

    def __init__(self, errors: str | Iterable[str]):
        if isinstance(errors, str):
            self.errors = [errors]
        else:
            self.errors = sorted(set(errors))
        super().__init__("; ".join(self.errors))


def load_document(path: Path | str) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"无法读取 JSON-compatible 文档 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"文档根节点必须是对象: {path}")
    return value


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def document_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def blueprint_payload_sha256(source: dict[str, Any]) -> str:
    candidate = deepcopy(source)
    metadata = candidate.get("blueprint")
    if isinstance(metadata, dict):
        metadata.pop("sha256", None)
    return document_sha256(candidate)


def source_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _safe_repo_ref(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", value):
        return False
    return all(part not in {"", ".", ".."} for part in PurePosixPath(value).parts)


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value))


def _require(mapping: dict[str, Any], fields: Iterable[str], prefix: str, errors: list[str]) -> None:
    for field in fields:
        if field not in mapping or mapping[field] in (None, "", []):
            errors.append(f"{prefix}.{field} 缺失")


def _unique_ids(items: Any, prefix: str, errors: list[str]) -> set[str]:
    result: set[str] = set()
    if not isinstance(items, list):
        errors.append(f"{prefix} 必须是列表")
        return result
    for index, item in enumerate(items):
        value = item.get("id") if isinstance(item, dict) else item
        if not _valid_id(value):
            errors.append(f"{prefix}[{index}] 不是合法稳定 ID")
        elif value in result:
            errors.append(f"{prefix} 存在重复稳定 ID: {value}")
        else:
            result.add(value)
    return result


def validate_blueprint_source(source: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if source.get("schema_version") != 1:
        errors.append("BP 蓝图 schema_version 必须为 1")
    if source.get("document_type") != "bp-blueprint":
        errors.append("唯一允许的业务输入 document_type 是 bp-blueprint")
    blueprint = source.get("blueprint")
    if not isinstance(blueprint, dict):
        errors.append("blueprint 必须是对象")
    else:
        _require(
            blueprint,
            ("id", "version", "sha256", "issued_by", "issued_at", "artifact_state", "approval_state", "effective_state"),
            "blueprint",
            errors,
        )
        if not _valid_id(blueprint.get("id")):
            errors.append("blueprint.id 必须是稳定 ID")
        if blueprint.get("artifact_state") != "published":
            errors.append("blueprint.artifact_state 必须为 published")
        if not SHA256_RE.fullmatch(str(blueprint.get("sha256", ""))):
            errors.append("blueprint.sha256 必须是 BP 发布的 64 位小写业务载荷 SHA-256")
        elif blueprint.get("sha256") != blueprint_payload_sha256(source):
            errors.append("blueprint.sha256 与规范化业务载荷不匹配")
        if blueprint.get("approval_state") not in BP_STATUSES["approval_state"]:
            errors.append("blueprint.approval_state 无效")
        if blueprint.get("effective_state") not in BP_STATUSES["effective_state"]:
            errors.append("blueprint.effective_state 无效")
    scope_ids = source.get("scope_ids")
    if not isinstance(scope_ids, list) or not scope_ids:
        errors.append("scope_ids 必须是非空稳定 ID 列表")
    elif len(scope_ids) != len(set(scope_ids)):
        errors.append("scope_ids 不得重复")
    elif any(not _valid_id(value) for value in scope_ids):
        errors.append("scope_ids 包含非法稳定 ID")
    statuses = source.get("inherited_statuses")
    if not isinstance(statuses, list) or not statuses:
        errors.append("inherited_statuses 必须是非空六维状态列表")
    else:
        seen: set[str] = set()
        for index, record in enumerate(statuses):
            if not isinstance(record, dict):
                errors.append(f"inherited_statuses[{index}] 必须是对象")
                continue
            item_id = record.get("id")
            if not _valid_id(item_id):
                errors.append(f"inherited_statuses[{index}].id 无效")
            elif item_id in seen:
                errors.append(f"inherited_statuses 存在重复 ID: {item_id}")
            else:
                seen.add(item_id)
            for field, allowed in BP_STATUSES.items():
                if record.get(field) not in allowed:
                    errors.append(f"inherited_statuses[{index}].{field} 无效")
    if not isinstance(source.get("semantic_model"), dict) or not source.get("semantic_model"):
        errors.append("semantic_model 必须是非空对象；Frontend 不从原始材料补造业务事实")
    authority = source.get("authority")
    if authority != "bp-owner":
        errors.append("authority 必须为 bp-owner")
    return sorted(set(errors))


APPROVAL_RECEIPT_NAME = "bp-approval-receipt.yaml"
APPROVAL_RECEIPT_SCHEMA_VERSION = 2


def verify_blueprint_approval_receipt(
    source: dict[str, Any], receipt_path: Path | str,
) -> tuple[dict[str, Any], bytes]:
    """BP-01：已发布蓝图只有在批准收据绑定其语义指纹时才能被 Frontend 接入。

    语义指纹（legal-advance profile ``bp-blueprint`` v2）剥离 sha256 / 制品与审批生效
    状态 / issued_at / working_sources，因此 compiled 候选上签发的收据在提升为
    published 后仍然有效，而任何业务语义变化都会使收据失效。
    """

    path = Path(receipt_path)
    if not path.is_file():
        raise ContractError(
            "已发布蓝图缺少 bp-approval-receipt（BP-01）：先用 emit_bp_approval_receipt.py 签发批准收据，"
            f"或用 --approval-receipt 指定收据路径（期望 {path.name}）"
        )
    raw = path.read_bytes()
    receipt = load_document(path)
    errors: list[str] = []
    if receipt.get("document_type") != "bp-approval-receipt" or receipt.get("authority") != "bp-owner":
        errors.append("批准收据必须是 bp-owner 的 bp-approval-receipt")
    if receipt.get("schema_version") != APPROVAL_RECEIPT_SCHEMA_VERSION:
        errors.append(
            "批准收据 schema_version 必须为 2（绑定语义指纹）；schema 1 只绑定原始字节，需重新签发"
        )
    if not str(receipt.get("approval_id", "")).startswith("APR-"):
        errors.append("批准收据 approval_id 必须以 APR- 开头")
    semantic_sha = semantic_fingerprint("bp-blueprint", source, version=2)
    effective_at = datetime.now(timezone.utc).isoformat()
    errors.extend(verify_approval_binding(source, receipt, semantic_sha256=semantic_sha, at=effective_at))
    if errors:
        raise ContractError(errors)
    return receipt, raw


def build_blueprint_baseline(
    source_path: Path | str,
    source_ref: str,
    *,
    approval_receipt_path: Path | str | None = None,
) -> dict[str, Any]:
    source = load_document(source_path)
    errors = validate_blueprint_source(source)
    if not _safe_repo_ref(source_ref):
        errors.append("source_ref 必须是安全的仓库相对 POSIX 路径")
    if errors:
        raise ContractError(errors)
    receipt_path = (
        Path(approval_receipt_path)
        if approval_receipt_path is not None
        else Path(source_path).with_name(APPROVAL_RECEIPT_NAME)
    )
    receipt, receipt_raw = verify_blueprint_approval_receipt(source, receipt_path)
    metadata = deepcopy(source["blueprint"])
    # Preserve the BP-authoritative business payload hash for delta/base binding.
    # Track the transport file separately so formatting-only changes do not alter
    # the decision baseline.
    metadata["source_file_sha256"] = source_sha256(source_path)
    metadata["source_ref"] = source_ref
    metadata["approval_receipt"] = {
        "file": receipt_path.name,
        "approval_id": receipt["approval_id"],
        "sha256": hashlib.sha256(receipt_raw).hexdigest(),
        "blueprint_semantic_sha256": receipt["blueprint_semantic_sha256"],
    }
    return {
        "schema_version": 2,
        "document_type": "blueprint-baseline",
        "blueprint": metadata,
        "intake": {
            "source_kind": "bp-blueprint",
            "authority": "bp-owner",
            "source_document_type": "bp-blueprint",
        },
        "scope_ids": deepcopy(source["scope_ids"]),
        "inherited_statuses": deepcopy(source["inherited_statuses"]),
        "semantic_model": deepcopy(source["semantic_model"]),
    }


def validate_baseline(baseline: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if baseline.get("schema_version") != 2 or baseline.get("document_type") != "blueprint-baseline":
        errors.append("baseline 必须是 schema_version=2 的 blueprint-baseline")
    blueprint = baseline.get("blueprint", {})
    if not isinstance(blueprint, dict):
        errors.append("baseline.blueprint 必须是对象")
        blueprint = {}
    _require(blueprint, ("id", "version", "sha256", "source_ref", "issued_by", "issued_at", "approval_state", "effective_state"), "blueprint", errors)
    if not SHA256_RE.fullmatch(str(blueprint.get("sha256", ""))):
        errors.append("blueprint.sha256 必须是 64 位小写 SHA-256")
    if not _safe_repo_ref(blueprint.get("source_ref")):
        errors.append("blueprint.source_ref 必须是安全仓库相对引用")
    intake = baseline.get("intake", {})
    if intake.get("source_kind") != "bp-blueprint" or intake.get("authority") != "bp-owner":
        errors.append("baseline 只能来自正式 bp-owner 蓝图")
    if not isinstance(baseline.get("semantic_model"), dict) or not baseline.get("semantic_model"):
        errors.append("baseline.semantic_model 必须是非空对象")
    return sorted(set(errors))


def validate_decision_delta(
    baseline: dict[str, Any], delta_document: dict[str, Any], register: dict[str, Any] | None = None
) -> list[str]:
    errors = validate_baseline(baseline)
    if delta_document.get("schema_version") != 2 or delta_document.get("document_type") != "blueprint-decision-delta":
        errors.append("delta 必须是 schema_version=2 的 blueprint-decision-delta")
    if delta_document.get("authority") != "bp-owner":
        errors.append("decision delta authority 必须为 bp-owner")
    delta = delta_document.get("delta")
    if not isinstance(delta, dict):
        return sorted(set(errors + ["delta.delta 必须是对象"]))
    _require(
        delta,
        (
            "id", "version", "base_blueprint_version", "base_blueprint_sha256", "owner",
            "approved_at", "approval_state", "approval_ref", "affected_ids", "changes",
        ),
        "delta",
        errors,
    )
    for field in ("exceptions", "supersedes"):
        if not isinstance(delta.get(field), list):
            errors.append(f"delta.{field} 必须存在且为列表")
    supersedes = delta.get("supersedes", [])
    if isinstance(supersedes, list) and (
        len(supersedes) != len(set(supersedes)) or any(not _valid_id(value) for value in supersedes)
    ):
        errors.append("delta.supersedes 必须是无重复稳定 ID 列表")
    if not _valid_id(delta.get("id")):
        errors.append("delta.id 必须是稳定 ID")
    blueprint = baseline.get("blueprint", {})
    if delta.get("base_blueprint_version") != blueprint.get("version"):
        errors.append("delta.base_blueprint_version 与 baseline 不匹配")
    if delta.get("base_blueprint_sha256") != blueprint.get("sha256"):
        errors.append("delta.base_blueprint_sha256 与 baseline 不匹配")
    if delta.get("approval_state") != "approved":
        errors.append("只有 approval_state=approved 的 BP delta 可被 Frontend 接受")
    affected = delta.get("affected_ids", [])
    if not isinstance(affected, list) or not affected:
        errors.append("delta.affected_ids 必须是非空列表")
        affected_set: set[str] = set()
    else:
        affected_set = set(affected)
        if len(affected) != len(affected_set) or any(not _valid_id(value) for value in affected):
            errors.append("delta.affected_ids 必须是无重复稳定 ID 列表")
    changes = delta.get("changes")
    change_ids = _unique_ids(changes, "delta.changes", errors)
    target_ids: set[str] = set()
    resolved_feedback: list[str] = []
    if isinstance(changes, list):
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                continue
            _require(change, ("id", "target_id", "decision"), f"delta.changes[{index}]", errors)
            target_id = change.get("target_id")
            if not _valid_id(target_id):
                errors.append(f"delta.changes[{index}].target_id 无效")
            else:
                target_ids.add(target_id)
            refs = change.get("resolves_feedback_ids")
            if not isinstance(refs, list) or any(not _valid_id(value) for value in refs):
                errors.append(f"delta.changes[{index}].resolves_feedback_ids 必须是稳定 ID 列表")
            else:
                resolved_feedback.extend(refs)
    if change_ids and not target_ids.issubset(affected_set):
        errors.append("每个 change.target_id 必须列入 delta.affected_ids")
    if register is not None:
        errors.extend(validate_feedback_register(register))
        question_ids = {item.get("id") for item in register.get("questions", []) if isinstance(item, dict)}
        unknown = sorted(set(resolved_feedback) - question_ids)
        if unknown:
            errors.append(f"delta 引用了未知 feedback ID: {', '.join(unknown)}")
    try:
        delta_as_of = datetime.fromisoformat(str(delta.get("approved_at", "")).replace("Z", "+00:00"))
        if delta_as_of.tzinfo is None:
            raise ValueError
    except ValueError:
        delta_as_of = None
        errors.append("delta.approved_at 必须是带时区 ISO-8601")
    for index, exception in enumerate(delta.get("exceptions", []) if isinstance(delta.get("exceptions"), list) else []):
        errors.extend(validate_exception(exception, f"delta.exceptions[{index}]", delta_as_of))
    return sorted(set(errors))


def validate_assessment(baseline: dict[str, Any], assessment: dict[str, Any]) -> list[str]:
    errors = validate_baseline(baseline)
    if assessment.get("schema_version") != 2 or assessment.get("document_type") != "technical-assessment":
        errors.append("assessment 必须是 schema_version=2 的 technical-assessment")
    if assessment.get("blueprint_sha256") != baseline.get("blueprint", {}).get("sha256"):
        errors.append("assessment.blueprint_sha256 与 baseline 不匹配")
    errors.extend(verify_coverage_receipt(assessment, baseline))
    assessments = assessment.get("assessments")
    ids = _unique_ids(assessments, "assessments", errors)
    if isinstance(assessments, list):
        for index, item in enumerate(assessments):
            if not isinstance(item, dict):
                continue
            disposition = item.get("disposition")
            if disposition not in DISPOSITIONS:
                errors.append(f"assessments[{index}].disposition 无效")
                continue
            _require(
                item,
                (
                    "dimension", "scope_ids", "current_evidence", "technical_conflict",
                    "business_consequence", "why_bp_needed", "options", "recommended_option_id",
                    "recommendation", "blocking_role", "priority",
                ),
                f"assessments[{index}]",
                errors,
            )
            dependencies = item.get("dependency_ids", [])
            if not isinstance(dependencies, list) or any(ref not in ids for ref in dependencies):
                errors.append(f"assessments[{index}].dependency_ids 引用未知 assessment")
            if item.get("id") in dependencies:
                errors.append(f"assessments[{index}] 不得依赖自身")
            if disposition == "bp-feedback":
                _require(
                    item,
                    (
                        "id", "priority", "scenario", "business_consequence", "options",
                        "recommended_option_id", "recommendation_reason", "affected_ids",
                        "readiness_impact", "risk_domain",
                    ),
                    f"assessments[{index}]",
                    errors,
                )
                if item.get("priority") not in PRIORITIES:
                    errors.append(f"assessments[{index}].priority 无效")
                if item.get("risk_domain") not in REDLINE_DOMAINS | WAIVABLE_DOMAINS:
                    errors.append(f"assessments[{index}].risk_domain 无效")
                options = item.get("options")
                option_ids = _unique_ids(options, f"assessments[{index}].options", errors)
                if not isinstance(options, list) or not 2 <= len(options) <= 5:
                    errors.append(f"assessments[{index}].options 必须包含 2-5 个可行选项")
                else:
                    for option_index, option in enumerate(options):
                        if isinstance(option, dict):
                            _require(option, ("id", "label", "business_consequence"), f"assessments[{index}].options[{option_index}]", errors)
                if item.get("recommended_option_id") not in option_ids:
                    errors.append(f"assessments[{index}].recommended_option_id 未指向本题选项")
                affected_ids = item.get("affected_ids")
                if not isinstance(affected_ids, list) or not affected_ids or any(not _valid_id(value) for value in affected_ids):
                    errors.append(f"assessments[{index}].affected_ids 必须是非空稳定 ID 列表")
    return sorted(set(errors))


def build_delta_acceptance_receipt(
    baseline: dict[str, Any], delta_document: dict[str, Any], register: dict[str, Any] | None
) -> dict[str, Any]:
    errors = validate_decision_delta(baseline, delta_document, register)
    if errors:
        raise ContractError(errors)
    delta = delta_document["delta"]
    return {
        "schema_version": 2,
        "document_type": "blueprint-delta-acceptance-receipt",
        "delta_id": delta["id"],
        "delta_version": delta["version"],
        "delta_sha256": document_sha256(delta_document),
        "base_blueprint_sha256": delta["base_blueprint_sha256"],
        "authority": delta_document["authority"],
        "owner": delta["owner"],
        "approval_ref": delta["approval_ref"],
        "approved_at": delta["approved_at"],
        "affected_ids": sorted(delta["affected_ids"]),
        "resolved_feedback_ids": sorted(
            {
                feedback_id
                for change in delta["changes"]
                for feedback_id in change.get("resolves_feedback_ids", [])
            }
        ),
        "supersedes": sorted(delta["supersedes"]),
    }


def apply_delta_to_register(register: dict[str, Any], delta_document: dict[str, Any]) -> dict[str, Any]:
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    delta = delta_document["delta"]
    resolved = {
        feedback_id
        for change in delta["changes"]
        for feedback_id in change.get("resolves_feedback_ids", [])
    }
    superseded = set(delta.get("supersedes", []))
    affected = set(delta["affected_ids"])
    decision_ref = f"{delta['id']}@{delta['version']}#{delta['approval_ref']}"
    updated = deepcopy(register)
    for question in updated["questions"]:
        if question["id"] in resolved:
            question["status"] = "resolved"
            question["decision_ref"] = decision_ref
            question["raw_response"] = None
        elif question["id"] in superseded:
            question["status"] = "superseded"
            question["decision_ref"] = decision_ref
        elif affected.intersection(question.get("affected_ids", [])):
            question["status"] = "stale"
            question["decision_ref"] = None
    updated["accepted_delta_ref"] = decision_ref
    updated["accepted_delta_sha256"] = document_sha256(delta_document)
    return updated


def _feedback_id(assessment_id: str) -> str:
    return f"FB-{assessment_id}"


def _dependency_order(assessments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    feedback = {item["id"]: item for item in assessments if item.get("disposition") == "bp-feedback"}
    indegree = {item_id: 0 for item_id in feedback}
    followers = {item_id: [] for item_id in feedback}
    for item_id, item in feedback.items():
        for dependency in item.get("dependency_ids", []):
            if dependency in feedback:
                indegree[item_id] += 1
                followers[dependency].append(item_id)
    priority_rank = {"blocker": 0, "high": 1, "medium": 2, "low": 3}
    ready = sorted(
        (item_id for item_id, count in indegree.items() if count == 0),
        key=lambda value: (priority_rank[feedback[value]["priority"]], value),
    )
    ordered: list[dict[str, Any]] = []
    while ready:
        item_id = ready.pop(0)
        ordered.append(feedback[item_id])
        for follower in followers[item_id]:
            indegree[follower] -= 1
            if indegree[follower] == 0:
                ready.append(follower)
        ready.sort(key=lambda value: (priority_rank[feedback[value]["priority"]], value))
    if len(ordered) != len(feedback):
        raise ContractError("BP feedback dependency_ids 存在环")
    return ordered


def build_feedback_register(baseline: dict[str, Any], assessment: dict[str, Any]) -> dict[str, Any]:
    errors = validate_assessment(baseline, assessment)
    if errors:
        raise ContractError(errors)
    ordered = _dependency_order(assessment["assessments"])
    id_map = {item["id"]: _feedback_id(item["id"]) for item in ordered}
    questions: list[dict[str, Any]] = []
    for order, item in enumerate(ordered, start=1):
        questions.append(
            {
                "id": id_map[item["id"]],
                "source_assessment_id": item["id"],
                "order": order,
                "status": "open",
                "priority": item["priority"],
                "scenario": item["scenario"],
                "business_consequence": item["business_consequence"],
                "options": deepcopy(item["options"]),
                "recommended_option_id": item["recommended_option_id"],
                "recommendation_reason": item["recommendation_reason"],
                "affected_ids": deepcopy(item["affected_ids"]),
                "dependency_ids": [id_map[ref] for ref in item.get("dependency_ids", []) if ref in id_map],
                "readiness_impact": item["readiness_impact"],
                "risk_domain": item["risk_domain"],
                "raw_response": None,
                "decision_ref": None,
            }
        )
    return {
        "schema_version": 2,
        "document_type": "bp-feedback-register",
        "blueprint_sha256": baseline["blueprint"]["sha256"],
        "assessment_sha256": document_sha256(assessment),
        "audit_complete": True,
        "list_complete": True,
        "response_mode": "unselected",
        "dialog_cursor": {"last_question_id": None},
        "questions": questions,
    }


def validate_feedback_register(register: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if register.get("schema_version") != 2 or register.get("document_type") != "bp-feedback-register":
        errors.append("register 必须是 schema_version=2 的 bp-feedback-register")
    if register.get("audit_complete") is not True or register.get("list_complete") is not True:
        errors.append("不得在完整技术反馈清单生成前进入回答流程")
    if register.get("response_mode") not in {"unselected", "dialog", "batch"}:
        errors.append("register.response_mode 无效")
    if not SHA256_RE.fullmatch(str(register.get("blueprint_sha256", ""))):
        errors.append("register.blueprint_sha256 无效")
    questions = register.get("questions")
    ids = _unique_ids(questions, "questions", errors)
    if isinstance(questions, list):
        orders: set[int] = set()
        for index, question in enumerate(questions):
            if not isinstance(question, dict):
                continue
            if question.get("status") not in QUESTION_STATES:
                errors.append(f"questions[{index}].status 无效")
            order = question.get("order")
            if not isinstance(order, int) or order < 1 or order in orders:
                errors.append(f"questions[{index}].order 无效或重复")
            else:
                orders.add(order)
            dependencies = question.get("dependency_ids", [])
            if not isinstance(dependencies, list) or any(ref not in ids for ref in dependencies):
                errors.append(f"questions[{index}].dependency_ids 引用未知问题")
    return sorted(set(errors))


def render_feedback_list(register: dict[str, Any]) -> str:
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    lines = [
        "# 前端技术反馈清单",
        "",
        "> 本清单已在提问前完整生成；这里只描述需要 BP 裁决的业务后果，不替 BP 修改蓝图。",
        "",
        f"- 蓝图哈希：`{register['blueprint_sha256']}`",
        f"- 问题总数：{len(register['questions'])}",
        "",
    ]
    for question in sorted(register["questions"], key=lambda item: item["order"]):
        lines.extend(
            [
                f"## {question['order']}. {question['id']}",
                "",
                f"- 优先级：`{question['priority']}`",
                f"- 当前状态：`{question['status']}`",
                f"- 业务场景：{question['scenario']}",
                f"- 业务后果：{question['business_consequence']}",
                f"- 就绪影响：{question['readiness_impact']}",
                f"- 影响对象：{', '.join(question['affected_ids'])}",
                "",
                "可选方案：",
                "",
            ]
        )
        for option in question["options"]:
            mark = "（推荐）" if option["id"] == question["recommended_option_id"] else ""
            lines.append(f"- `{option['id']}` {option['label']}{mark}：{option['business_consequence']}")
        lines.extend(["", f"推荐理由：{question['recommendation_reason']}", ""])
    return "\n".join(lines).rstrip() + "\n"


def response_template(register: dict[str, Any]) -> str:
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    responses = [
        {"question_id": question["id"], "option_id": "", "comment": ""}
        for question in sorted(register["questions"], key=lambda item: item["order"])
    ]
    payload = {
        "schema_version": 1,
        "document_type": "bp-feedback-response",
        "feedback_register_sha256": feedback_set_sha256(register),
        "responses": responses,
    }
    return (
        "# BP 批量回复模板\n\n"
        "> 请只填写下方 JSON 代码块中的 `option_id` 与可选 `comment`；不要改 question_id。"
        " 原始回复只会进入待正式化状态，不会直接成为蓝图事实。\n\n"
        "```json\n" + json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n```\n"
    )


def select_mode(register: dict[str, Any], mode: str) -> dict[str, Any]:
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    if mode not in {"dialog", "batch"}:
        raise ContractError("mode 必须是 dialog 或 batch")
    current = register.get("response_mode")
    if current not in {"unselected", mode}:
        raise ContractError(f"response_mode 已选择 {current}；切换模式前须显式重置流程")
    updated = deepcopy(register)
    updated["response_mode"] = mode
    return updated


def reset_mode(register: dict[str, Any]) -> dict[str, Any]:
    """Explicitly clear transport state without discarding accepted BP decisions."""
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    updated = deepcopy(register)
    updated["response_mode"] = "unselected"
    updated["dialog_cursor"] = {"last_question_id": None}
    updated.pop("last_batch_report", None)
    for question in updated["questions"]:
        if question.get("status") in {"answered-pending-normalization", "conflict", "awaiting-response"}:
            question["status"] = "open"
            question["raw_response"] = None
            question["decision_ref"] = None
    return updated


def feedback_set_sha256(register: dict[str, Any]) -> str:
    """计算不受回答模式、游标和原始回复影响的反馈清单身份。"""
    questions = []
    for question in sorted(register.get("questions", []), key=lambda item: item.get("order", 0)):
        questions.append(
            {
                key: deepcopy(question.get(key))
                for key in (
                    "id", "source_assessment_id", "order", "priority", "scenario",
                    "business_consequence", "options", "recommended_option_id",
                    "affected_ids", "dependency_ids", "readiness_impact", "risk_domain",
                )
            }
        )
    return document_sha256(
        {
            "blueprint_sha256": register.get("blueprint_sha256"),
            "assessment_sha256": register.get("assessment_sha256"),
            "questions": questions,
        }
    )


def next_dialog_question(register: dict[str, Any]) -> dict[str, Any] | None:
    errors = validate_feedback_register(register)
    if errors:
        raise ContractError(errors)
    if register.get("response_mode") != "dialog":
        raise ContractError("dialog-next 仅允许 response_mode=dialog")
    questions = sorted(register["questions"], key=lambda item: item["order"])
    completed = {item["id"] for item in questions if item["status"] in {"answered-pending-normalization", "resolved", "accepted-risk", "deferred", "superseded"}}
    for question in questions:
        if question["status"] not in {"open", "awaiting-response"}:
            continue
        if all(ref in completed for ref in question.get("dependency_ids", [])):
            return deepcopy(question)
    return None


def record_dialog_answer(register: dict[str, Any], question_id: str, option_id: str, comment: str) -> dict[str, Any]:
    if register.get("response_mode") != "dialog":
        raise ContractError("dialog-answer 仅允许 response_mode=dialog")
    current = next_dialog_question(register)
    if current is None:
        raise ContractError("当前没有可回答的问题")
    if question_id != current["id"]:
        raise ContractError(f"对话模式一次只能回答当前问题 {current['id']}")
    valid_options = {item["id"] for item in current["options"]}
    if option_id not in valid_options:
        raise ContractError(f"{question_id} 的 option_id 无效")
    updated = deepcopy(register)
    for question in updated["questions"]:
        if question["id"] == question_id:
            question["status"] = "answered-pending-normalization"
            question["raw_response"] = {
                "source_kind": "dialog",
                "option_id": option_id,
                "comment": comment,
                "authority": "unformalized-bp-response",
            }
            question["decision_ref"] = None
            break
    updated["dialog_cursor"] = {"last_question_id": question_id}
    return updated


def _load_response_document(path: Path | str) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.casefold() == ".md":
        matches = re.findall(r"```(?:json)?\s*\n(.*?)\n```", text, flags=re.DOTALL | re.IGNORECASE)
        if len(matches) != 1:
            raise ContractError("批量回复 Markdown 必须且只能包含一个 JSON 代码块")
        text = matches[0]
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ContractError(f"批量回复不是有效 JSON-compatible 文档: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("批量回复根节点必须是对象")
    return value


def import_batch_responses(
    register: dict[str, Any], response: dict[str, Any], *, allow_partial: bool = False
) -> dict[str, Any]:
    fatal_errors = validate_feedback_register(register)
    if register.get("response_mode") != "batch":
        fatal_errors.append("batch-import 仅允许 response_mode=batch")
    if response.get("schema_version") != 1 or response.get("document_type") != "bp-feedback-response":
        fatal_errors.append("批量回复文档类型或版本无效")
    if response.get("feedback_register_sha256") != feedback_set_sha256(register):
        fatal_errors.append("批量回复对应的 feedback register 已变化或哈希无效")
    responses = response.get("responses")
    if not isinstance(responses, list):
        fatal_errors.append("responses 必须是列表")
        responses = []
    if fatal_errors:
        raise ContractError(fatal_errors)
    report: dict[str, list[Any]] = {
        "unknown": [], "duplicate": [], "invalid": [], "conflict": [], "missing": [], "applied": []
    }
    questions = {item["id"]: item for item in register.get("questions", []) if isinstance(item, dict)}
    seen: dict[str, str] = {}
    parsed: dict[str, dict[str, Any]] = {}
    for index, answer in enumerate(responses):
        if not isinstance(answer, dict):
            report["invalid"].append(f"responses[{index}] 必须是对象")
            continue
        question_id = answer.get("question_id")
        option_id = answer.get("option_id")
        if question_id not in questions:
            report["unknown"].append(question_id)
            continue
        if question_id in seen:
            if seen[question_id] != option_id:
                report["conflict"].append(question_id)
            else:
                report["duplicate"].append(question_id)
            continue
        seen[question_id] = option_id
        valid_options = {option["id"] for option in questions[question_id].get("options", [])}
        if option_id not in valid_options:
            report["invalid"].append(f"{question_id}:{option_id!r}")
            continue
        existing = questions[question_id].get("raw_response")
        if existing and existing.get("option_id") != option_id:
            report["conflict"].append(question_id)
            continue
        parsed[question_id] = answer
    required = {
        item_id for item_id, item in questions.items()
        if item.get("status") in {"open", "awaiting-response", "answered-pending-normalization", "conflict", "stale"}
    }
    report["missing"] = sorted(required - set(parsed))
    legacy_errors = (
        [f"unknown question_id: {value}" for value in report["unknown"]]
        + [f"duplicate answer: {value}" for value in report["duplicate"]]
        + [f"invalid option_id for {value}" for value in report["invalid"]]
        + [f"conflicting duplicate or existing answer: {value}" for value in report["conflict"]]
        + ([f"missing answers: {', '.join(report['missing'])}"] if report["missing"] else [])
    )
    if legacy_errors and not allow_partial:
        raise ContractError(legacy_errors)
    updated = deepcopy(register)
    for question in updated["questions"]:
        answer = parsed.get(question["id"])
        if answer:
            question["status"] = "answered-pending-normalization"
            question["raw_response"] = {
                "source_kind": "batch",
                "option_id": answer["option_id"],
                "comment": answer.get("comment", ""),
                "authority": "unformalized-bp-response",
            }
            question["decision_ref"] = None
            report["applied"].append(question["id"])
    updated["last_batch_report"] = report
    return updated


def validate_exception(exception: Any, prefix: str = "exception", as_of: datetime | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(exception, dict):
        return [f"{prefix} 必须是对象"]
    _require(
        exception,
        (
            "id", "status", "risk_domain", "owner", "scope_ids", "business_consequence",
            "compensation", "expires_at", "invalidation_conditions", "approval_ref",
        ),
        prefix,
        errors,
    )
    if not _valid_id(exception.get("id")):
        errors.append(f"{prefix}.id 必须是稳定 ID")
    status = exception.get("status")
    risk_domain = exception.get("risk_domain")
    if status not in EXCEPTION_STATUSES:
        errors.append(f"{prefix}.status 无效")
    if risk_domain not in REDLINE_DOMAINS | WAIVABLE_DOMAINS:
        errors.append(f"{prefix}.risk_domain 无效")
    if status == "approved" and risk_domain in REDLINE_DOMAINS:
        errors.append(f"{prefix} 属于不可豁免红线，禁止 Conditional Ready")
    scope_ids = exception.get("scope_ids")
    if not isinstance(scope_ids, list) or not scope_ids or any(not _valid_id(value) for value in scope_ids):
        errors.append(f"{prefix}.scope_ids 必须是非空稳定 ID 列表")
    conditions = exception.get("invalidation_conditions")
    if not isinstance(conditions, list) or not conditions or any(not str(value).strip() for value in conditions):
        errors.append(f"{prefix}.invalidation_conditions 必须是非空列表")
    expires_at = exception.get("expires_at")
    parsed_expiry: datetime | None = None
    if isinstance(expires_at, str):
        try:
            parsed_expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if parsed_expiry.tzinfo is None:
                raise ValueError
        except ValueError:
            errors.append(f"{prefix}.expires_at 必须是带时区 ISO-8601")
    if status == "approved" and parsed_expiry and as_of:
        normalized_as_of = as_of if as_of.tzinfo else as_of.replace(tzinfo=timezone.utc)
        if parsed_expiry <= normalized_as_of:
            errors.append(f"{prefix} 已到期，禁止 Conditional Ready")
    return sorted(set(errors))


def validate_readiness_exceptions(readiness: dict[str, Any], as_of: datetime) -> list[str]:
    errors: list[str] = []
    if readiness.get("schema_version") != 2 or readiness.get("document_type") != "frontend-readiness-audit":
        errors.append("readiness 必须是 schema_version=2 的 frontend-readiness-audit")
    exceptions = readiness.get("exceptions")
    ids = _unique_ids(exceptions, "exceptions", errors)
    approved: set[str] = set()
    if isinstance(exceptions, list):
        for index, exception in enumerate(exceptions):
            item_errors = validate_exception(exception, f"exceptions[{index}]", as_of)
            errors.extend(item_errors)
            if isinstance(exception, dict) and exception.get("status") == "approved" and not item_errors:
                approved.add(exception["id"])
    modules = readiness.get("modules")
    if not isinstance(modules, list):
        errors.append("modules 必须是列表")
        modules = []
    for module_index, module in enumerate(modules):
        if not isinstance(module, dict):
            errors.append(f"modules[{module_index}] 必须是对象")
            continue
        for gate_index, gate in enumerate(module.get("gates", [])):
            if not isinstance(gate, dict):
                errors.append(f"modules[{module_index}].gates[{gate_index}] 必须是对象")
                continue
            if gate.get("state") == "conditional-ready":
                ref = gate.get("exception_id")
                if ref not in ids:
                    errors.append(f"conditional-ready gate 引用未知 exception: {ref}")
                elif ref not in approved:
                    errors.append(f"conditional-ready gate 的 exception 未有效批准: {ref}")
    return sorted(set(errors))


def _atomic_write(path: Path | str, payload: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _write_plan(outputs: dict[Path, bytes], confirm: bool) -> dict[str, Any]:
    plan = {
        "confirmed": confirm,
        "writes": [
            {"path": str(path), "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
            for path, payload in sorted(outputs.items(), key=lambda item: str(item[0]))
        ],
    }
    if confirm:
        staged: dict[Path, Path] = {}
        prior: dict[Path, bytes | None] = {}
        replaced: list[Path] = []
        try:
            for path, payload in outputs.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                prior[path] = path.read_bytes() if path.exists() else None
                descriptor, temporary = tempfile.mkstemp(
                    prefix=f".{path.name}.", suffix=".stage", dir=path.parent
                )
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                staged[path] = Path(temporary)
            for path in outputs:
                os.replace(staged[path], path)
                replaced.append(path)
        except BaseException:
            for path in reversed(replaced):
                old = prior[path]
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    _atomic_write(path, old)
            raise
        finally:
            for temporary in staged.values():
                temporary.unlink(missing_ok=True)
    return plan


def _json_report(payload: dict[str, Any], ok: bool = True) -> None:
    print(json.dumps({"ok": ok, **payload}, ensure_ascii=False, indent=2, sort_keys=True))


def _add_write_flags(parser: argparse.ArgumentParser, *, multiple: bool = False) -> None:
    parser.add_argument("--confirm", action="store_true", help="确认后才写入目标")
    parser.add_argument("--project-root", type=Path, default=Path.cwd())


def _resolve_outputs(project_root: Path, values: dict[str, Path | None]) -> dict[str, Path | None]:
    return {
        key: None if value is None else resolve_output_path(
            project_root, value, allowed_roots=("outputs/frontend", "outputs/handoffs/frontend-to-bp")
        )[0]
        for key, value in values.items()
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    intake = sub.add_parser("intake")
    intake.add_argument("--blueprint", type=Path, required=True)
    intake.add_argument("--source-ref", required=True)
    intake.add_argument("--output", type=Path, required=True)
    intake.add_argument(
        "--approval-receipt",
        type=Path,
        help="bp-approval-receipt path (default: bp-approval-receipt.yaml next to --blueprint)",
    )
    _add_write_flags(intake)

    delta = sub.add_parser("accept-delta")
    delta.add_argument("--baseline", type=Path, required=True)
    delta.add_argument("--delta", type=Path, required=True)
    delta.add_argument("--register", type=Path)
    delta.add_argument("--output", type=Path, required=True)
    delta.add_argument("--receipt-output", type=Path)
    delta.add_argument("--register-output", type=Path)
    _add_write_flags(delta)

    compile_feedback = sub.add_parser("compile-feedback")
    compile_feedback.add_argument("--baseline", type=Path, required=True)
    compile_feedback.add_argument("--assessment", type=Path, required=True)
    compile_feedback.add_argument("--register-output", type=Path, required=True)
    compile_feedback.add_argument("--list-output", type=Path, required=True)
    compile_feedback.add_argument("--template-output", type=Path, required=True)
    _add_write_flags(compile_feedback, multiple=True)

    mode = sub.add_parser("select-mode")
    mode.add_argument("--register", type=Path, required=True)
    mode.add_argument("--mode", choices=("dialog", "batch"), required=True)
    mode.add_argument("--output", type=Path, required=True)
    _add_write_flags(mode)

    reset = sub.add_parser("reset-mode")
    reset.add_argument("--register", type=Path, required=True)
    reset.add_argument("--output", type=Path, required=True)
    _add_write_flags(reset)

    dialog_next = sub.add_parser("dialog-next")
    dialog_next.add_argument("--register", type=Path, required=True)

    dialog_answer = sub.add_parser("dialog-answer")
    dialog_answer.add_argument("--register", type=Path, required=True)
    dialog_answer.add_argument("--question-id", required=True)
    dialog_answer.add_argument("--option-id", required=True)
    dialog_answer.add_argument("--comment", default="")
    dialog_answer.add_argument("--output", type=Path, required=True)
    _add_write_flags(dialog_answer)

    batch = sub.add_parser("batch-import")
    batch.add_argument("--register", type=Path, required=True)
    batch.add_argument("--responses", type=Path, required=True)
    batch.add_argument("--output", type=Path, required=True)
    _add_write_flags(batch)

    readiness = sub.add_parser("validate-exceptions")
    readiness.add_argument("--readiness", type=Path, required=True)
    readiness.add_argument("--as-of", required=True, help="带时区 ISO-8601")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "intake":
            baseline = build_blueprint_baseline(
                args.blueprint, args.source_ref, approval_receipt_path=args.approval_receipt,
            )
            output = resolve_output_path(args.project_root, args.output, allowed_roots=("outputs/frontend/00_input",))[0]
            plan = _write_plan({output: canonical_bytes(baseline)}, args.confirm)
            _json_report({"operation": "intake", "baseline": baseline, "plan": plan})
        elif args.command == "accept-delta":
            baseline = load_document(args.baseline)
            delta = load_document(args.delta)
            register = load_document(args.register) if args.register else None
            receipt = build_delta_acceptance_receipt(baseline, delta, register)
            requested_receipt = args.receipt_output or args.output.with_name(f"{args.output.stem}.accepted-receipt.yaml")
            targets = _resolve_outputs(args.project_root, {"delta": args.output, "receipt": requested_receipt, "register": (args.register_output or args.register) if register is not None else None})
            outputs = {targets["delta"]: canonical_bytes(delta), targets["receipt"]: canonical_bytes(receipt)}
            updated_register = None
            if register is not None:
                updated_register = apply_delta_to_register(register, delta)
                outputs[targets["register"]] = canonical_bytes(updated_register)
            plan = _write_plan(outputs, args.confirm)
            _json_report(
                {
                    "operation": "accept-delta",
                    "raw_answers_promoted": False,
                    "invalidated_ids": delta["delta"]["affected_ids"],
                    "resolved_feedback_ids": receipt["resolved_feedback_ids"],
                    "accepted_receipt": receipt,
                    "plan": plan,
                }
            )
        elif args.command == "compile-feedback":
            baseline = load_document(args.baseline)
            assessment = load_document(args.assessment)
            register = build_feedback_register(baseline, assessment)
            targets = _resolve_outputs(args.project_root, {"register": args.register_output, "list": args.list_output, "template": args.template_output})
            outputs = {targets["register"]: canonical_bytes(register), targets["list"]: render_feedback_list(register).encode("utf-8"), targets["template"]: response_template(register).encode("utf-8")}
            plan = _write_plan(outputs, args.confirm)
            _json_report({"operation": "compile-feedback", "question_count": len(register["questions"]), "plan": plan})
        elif args.command == "select-mode":
            updated = select_mode(load_document(args.register), args.mode)
            plan = _write_plan({_resolve_outputs(args.project_root, {"output": args.output})["output"]: canonical_bytes(updated)}, args.confirm)
            _json_report({"operation": "select-mode", "response_mode": args.mode, "plan": plan})
        elif args.command == "reset-mode":
            updated = reset_mode(load_document(args.register))
            plan = _write_plan({_resolve_outputs(args.project_root, {"output": args.output})["output"]: canonical_bytes(updated)}, args.confirm)
            _json_report({"operation": "reset-mode", "response_mode": "unselected", "plan": plan})
        elif args.command == "dialog-next":
            question = next_dialog_question(load_document(args.register))
            _json_report({"operation": "dialog-next", "complete": question is None, "question": question})
        elif args.command == "dialog-answer":
            updated = record_dialog_answer(load_document(args.register), args.question_id, args.option_id, args.comment)
            plan = _write_plan({_resolve_outputs(args.project_root, {"output": args.output})["output"]: canonical_bytes(updated)}, args.confirm)
            _json_report({"operation": "dialog-answer", "raw_answer_promoted": False, "plan": plan})
        elif args.command == "batch-import":
            updated = import_batch_responses(
                load_document(args.register), _load_response_document(args.responses), allow_partial=True
            )
            plan = _write_plan({_resolve_outputs(args.project_root, {"output": args.output})["output"]: canonical_bytes(updated)}, args.confirm)
            _json_report({"operation": "batch-import", "raw_answers_promoted": False, "report": updated["last_batch_report"], "plan": plan})
        elif args.command == "validate-exceptions":
            try:
                as_of = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
                if as_of.tzinfo is None:
                    raise ValueError
            except ValueError as exc:
                raise ContractError("--as-of 必须是带时区 ISO-8601") from exc
            errors = validate_readiness_exceptions(load_document(args.readiness), as_of)
            if errors:
                raise ContractError(errors)
            _json_report({"operation": "validate-exceptions"})
        return 0
    except (ContractError, OutputPathError, OSError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        _json_report({"errors": errors}, ok=False)
        return 1


if __name__ == "__main__":
    sys.exit(main())
