#!/usr/bin/env python3
"""Fail-closed compiler for the provider-independent frontend technical audit."""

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

from output_path_policy import OutputPathError, resolve_output_path


DIMENSIONS = (
    "background",
    "actor",
    "object",
    "process",
    "rule-state",
    "page-ui",
    "engineering",
    "backend",
    "acceptance-nfr",
)
DISPOSITIONS = {"engineering-decision", "bp-feedback", "no-action"}
PRIORITIES = {"blocker", "high", "medium", "low"}
BLOCKING_ROLES = {"bp", "uiux", "frontend", "backend", "test", "none"}
ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")


class AuditError(ValueError):
    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f"无法读取 JSON-compatible 文档 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AuditError(f"文档根节点必须是对象: {path}")
    return value


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def assessment_semantic_hashes(assessment: dict[str, Any]) -> list[dict[str, str]]:
    """Hash every complete assessment so authorization semantics are tamper-evident."""

    hashes = [
        {"id": str(item.get("id", "")), "sha256": _digest(item)}
        for item in assessment.get("assessments", [])
        if isinstance(item, dict)
    ]
    return sorted(hashes, key=lambda item: (item["id"], item["sha256"]))


def coverage_payload(assessment: dict[str, Any]) -> dict[str, Any]:
    receipt = assessment.get("coverage_receipt", {})
    return {
        "blueprint_sha256": assessment.get("blueprint_sha256"),
        "scope_ids": receipt.get("scope_ids"),
        "dimensions": receipt.get("dimensions"),
        "coverage_units": receipt.get("coverage_units"),
        "assessment_ids": [item.get("id") for item in assessment.get("assessments", []) if isinstance(item, dict)],
        "assessment_hashes": assessment_semantic_hashes(assessment),
    }


def verify_coverage_receipt(assessment: dict[str, Any], baseline: dict[str, Any] | None = None) -> list[str]:
    errors: list[str] = []
    receipt = assessment.get("coverage_receipt")
    if not isinstance(receipt, dict):
        return ["technical-assessment 缺少编译器 coverage_receipt"]
    scope_ids = receipt.get("scope_ids")
    dimensions = receipt.get("dimensions")
    units = receipt.get("coverage_units")
    if not isinstance(scope_ids, list) or not scope_ids:
        errors.append("coverage_receipt.scope_ids 必须非空")
        scope_ids = []
    if dimensions != list(DIMENSIONS):
        errors.append("coverage_receipt.dimensions 未覆盖锁定技术审计维度")
    expected = sorted(f"{scope_id}::{dimension}" for scope_id in scope_ids for dimension in DIMENSIONS)
    if units != expected:
        errors.append("coverage_receipt.coverage_units 不完整或不确定")
    actual = sorted(
        {
            f"{scope_id}::{item.get('dimension')}"
            for item in assessment.get("assessments", [])
            if isinstance(item, dict) and item.get("dimension") in DIMENSIONS
            for scope_id in item.get("scope_ids", [])
            if scope_id in scope_ids
        }
    )
    if actual != expected:
        errors.append("assessments 实际覆盖无法证明 receipt 声明的全部 scope/dimension")
    expected_hashes = assessment_semantic_hashes(assessment)
    if receipt.get("assessment_hashes") != expected_hashes:
        errors.append("coverage_receipt.assessment_hashes 未绑定当前完整技术评估语义")
    if baseline is not None:
        if scope_ids != sorted(baseline.get("scope_ids", [])):
            errors.append("coverage_receipt.scope_ids 与当前 baseline scope 不一致")
        if assessment.get("blueprint_sha256") != baseline.get("blueprint", {}).get("sha256"):
            errors.append("technical-assessment 与 baseline hash 不一致")
    if receipt.get("digest") != _digest(coverage_payload(assessment)):
        errors.append("coverage_receipt.digest 无法重算，审计证明已失效")
    if assessment.get("audit_complete") is not True:
        errors.append("audit_complete 只能由覆盖校验计算为 true")
    return sorted(set(errors))


def compile_audit(baseline: dict[str, Any], findings: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    blueprint = baseline.get("blueprint")
    scope_ids = baseline.get("scope_ids")
    if baseline.get("schema_version") != 2 or baseline.get("document_type") != "blueprint-baseline":
        errors.append("baseline 必须是 schema_version=2 的 blueprint-baseline")
    if not isinstance(blueprint, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(blueprint.get("sha256", ""))):
        errors.append("baseline.blueprint.sha256 无效")
    if not isinstance(scope_ids, list) or not scope_ids or len(scope_ids) != len(set(scope_ids)):
        errors.append("baseline.scope_ids 必须是非空无重复列表")
        scope_ids = []
    if any(not isinstance(value, str) or not ID_RE.fullmatch(value) for value in scope_ids):
        errors.append("baseline.scope_ids 包含非法稳定 ID")
    if findings.get("schema_version") != 1 or findings.get("document_type") != "frontend-technical-audit-findings":
        errors.append("findings 必须是 schema_version=1 的 frontend-technical-audit-findings")
    if findings.get("blueprint_sha256") != (blueprint or {}).get("sha256"):
        errors.append("findings.blueprint_sha256 与 baseline 不一致")
    raw = findings.get("findings")
    if not isinstance(raw, list) or not raw:
        errors.append("findings.findings 必须非空；空审计 fail closed")
        raw = []

    covered: set[str] = set()
    ids: set[str] = set()
    normalized: list[dict[str, Any]] = []
    required_text = (
        "technical_conflict",
        "business_consequence",
        "why_bp_needed",
        "recommendation",
    )
    for index, item in enumerate(raw):
        prefix = f"findings[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not ID_RE.fullmatch(item_id) or item_id in ids:
            errors.append(f"{prefix}.id 非法或重复")
        else:
            ids.add(item_id)
        dimension = item.get("dimension")
        if dimension not in DIMENSIONS:
            errors.append(f"{prefix}.dimension 无效")
        item_scope = item.get("scope_ids")
        if not isinstance(item_scope, list) or not item_scope or any(value not in scope_ids for value in item_scope):
            errors.append(f"{prefix}.scope_ids 必须是当前 scope 的非空子集")
            item_scope = []
        evidence = item.get("current_evidence")
        if not isinstance(evidence, list) or not evidence or any(not str(value).strip() for value in evidence):
            errors.append(f"{prefix}.current_evidence 必须是非空证据列表")
        for field in required_text:
            if not isinstance(item.get(field), str) or not item[field].strip():
                errors.append(f"{prefix}.{field} 缺失")
        options = item.get("options")
        if not isinstance(options, list) or not options:
            errors.append(f"{prefix}.options 必须非空")
        else:
            option_ids = {option.get("id") for option in options if isinstance(option, dict)}
            if len(option_ids) != len(options) or any(not isinstance(value, str) or not ID_RE.fullmatch(value) for value in option_ids):
                errors.append(f"{prefix}.options ID 非法或重复")
            for option_index, option in enumerate(options):
                if not isinstance(option, dict) or not option.get("label") or not option.get("business_consequence"):
                    errors.append(f"{prefix}.options[{option_index}] 缺少 label/business_consequence")
            if item.get("recommended_option_id") not in option_ids:
                errors.append(f"{prefix}.recommended_option_id 未引用本项 option")
        if item.get("disposition") not in DISPOSITIONS:
            errors.append(f"{prefix}.disposition 无效")
        if item.get("blocking_role") not in BLOCKING_ROLES:
            errors.append(f"{prefix}.blocking_role 无效")
        if item.get("priority") not in PRIORITIES:
            errors.append(f"{prefix}.priority 无效")
        dependencies = item.get("dependency_ids")
        if not isinstance(dependencies, list) or any(not isinstance(value, str) or not ID_RE.fullmatch(value) for value in dependencies):
            errors.append(f"{prefix}.dependency_ids 必须是稳定 ID 列表")
        for scope_id in item_scope:
            if dimension in DIMENSIONS:
                covered.add(f"{scope_id}::{dimension}")
        normalized.append(deepcopy(item))

    for index, item in enumerate(normalized):
        unknown = sorted(set(item.get("dependency_ids", [])) - ids)
        if unknown:
            errors.append(f"findings[{index}].dependency_ids 引用未知审计项: {', '.join(unknown)}")
    expected = {f"{scope_id}::{dimension}" for scope_id in scope_ids for dimension in DIMENSIONS}
    missing = sorted(expected - covered)
    if missing:
        errors.append("审计覆盖缺失: " + ", ".join(missing))
    if errors:
        raise AuditError(errors)

    assessments: list[dict[str, Any]] = []
    for item in sorted(normalized, key=lambda value: value["id"]):
        assessments.append(
            {
                "id": item["id"],
                "dimension": item["dimension"],
                "scope_ids": sorted(item["scope_ids"]),
                "affected_ids": sorted(item["scope_ids"]),
                "current_evidence": deepcopy(item["current_evidence"]),
                "technical_conflict": item["technical_conflict"],
                "scenario": item.get("scenario", item["technical_conflict"]),
                "business_consequence": item["business_consequence"],
                "why_bp_needed": item["why_bp_needed"],
                "options": deepcopy(item["options"]),
                "recommended_option_id": item["recommended_option_id"],
                "recommendation": item["recommendation"],
                "recommendation_reason": item.get("recommendation_reason", item["recommendation"]),
                "blocking_role": item["blocking_role"],
                "priority": item["priority"],
                "dependency_ids": sorted(item["dependency_ids"]),
                "disposition": item["disposition"],
                "readiness_impact": item.get("readiness_impact", item["business_consequence"]),
                "risk_domain": item.get("risk_domain", "usability"),
            }
        )
    result = {
        "schema_version": 2,
        "document_type": "technical-assessment",
        "blueprint_sha256": blueprint["sha256"],
        "audit_complete": True,
        "assessments": assessments,
        "coverage_receipt": {
            "compiler": "compile_frontend_technical_audit.py",
            "scope_ids": sorted(scope_ids),
            "dimensions": list(DIMENSIONS),
            "coverage_units": sorted(expected),
            "assessment_hashes": assessment_semantic_hashes({"assessments": assessments}),
        },
    }
    result["coverage_receipt"]["digest"] = _digest(coverage_payload(result))
    return result


def _write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--findings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = compile_audit(_load(args.baseline), _load(args.findings))
        payload = _canonical(result)
        target, target_rel = resolve_output_path(args.project_root, args.output, allowed_roots=("outputs/frontend/10_planned", "outputs/frontend/10_working"))
        if args.confirm:
            _write(target, payload)
        print(json.dumps({"ok": True, "confirmed": args.confirm, "output": target_rel, "sha256": hashlib.sha256(payload).hexdigest(), "assessment": result}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (AuditError, OutputPathError, OSError) as exc:
        errors = exc.errors if isinstance(exc, AuditError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
