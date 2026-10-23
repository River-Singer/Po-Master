#!/usr/bin/env python3
"""Dry-run and atomically migrate the legacy Anatomy v1 sidecars to v2."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[4] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
_UPSTREAM_SCRIPTS = SCRIPT_DIR.parents[1] / "scripts"
if str(_UPSTREAM_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_UPSTREAM_SCRIPTS))
from compile_frontend_anatomy_v2 import (  # noqa: E402
    AnatomyV2Error,
    DELIVERY_FILES,
    build_candidate,
    validate_bytes,
)
from validate_frontend_delivery_v2 import DEFAULT_SCHEMA_ROOT, validate_document  # noqa: E402
from compile_uiux_functional_spec import compile_spec as compile_uiux_spec  # noqa: E402


ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
MIGRATION_VERSION = 1
COLLECTIONS = {
    "roles.yaml": ("roles", "role"),
    "journeys.yaml": ("journeys", "journey"),
    "route-map.yaml": ("routes", "route"),
    "code-map.yaml": ("entries", "code"),
    "api-map.yaml": ("operations", "api"),
    "test-map.yaml": ("tests", "test"),
}
V2_DOCUMENT_PATHS = {
    "blueprint-baseline": "outputs/frontend/00_input/blueprint-baseline.yaml",
    "working-status": "outputs/frontend/10_working/00_working-status.yaml",
    "frontend-domain-projection": "outputs/frontend/10_working/01_frontend-domain-projection.yaml",
    "process-task-interface-model": "outputs/frontend/10_working/02_process-task-interface-model.yaml",
    "technical-assessment": "outputs/frontend/10_working/03_technical-assessment.yaml",
    "bp-feedback-register": "outputs/frontend/10_working/04_bp-feedback-register.yaml",
    "engineering-decision-log": "outputs/frontend/10_working/05_engineering-decision-log.yaml",
    "traceability-impact-graph": "outputs/frontend/10_working/06_traceability-impact-graph.yaml",
    "frontend-readiness-audit": "outputs/frontend/10_working/07_frontend-readiness-audit.yaml",
    "uiux-functional-spec": "outputs/frontend/10_working/08_uiux-functional-spec.yaml",
}


class MigrationError(ValueError):
    """A migration precondition, mapping or transaction error."""


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MigrationError(f"无法读取 v1 JSON-compatible YAML：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MigrationError(f"v1 文档根节点必须是对象：{path}")
    return value


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _safe_project_path(project_root: Path, value: Any) -> Path | None:
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return project_root.joinpath(*pure.parts)


def _source_index(v1: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for source in v1.get("sources.yaml", {}).get("sources", []):
        if isinstance(source, dict) and isinstance(source.get("id"), str):
            result[source["id"]] = source
    return result


def _repository_coordinate_verified(entity: dict[str, Any], project_root: Path) -> bool:
    path = _safe_project_path(project_root, entity.get("path"))
    if path is None or not path.is_file():
        return False
    symbol = entity.get("symbol") or entity.get("export")
    if symbol:
        try:
            return str(symbol) in path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False
    return True


def _verifiable(entity: dict[str, Any], kind: str, sources: dict[str, dict[str, Any]], project_root: Path) -> tuple[bool, str]:
    refs = entity.get("sources")
    if not isinstance(refs, list) or not refs:
        return False, "缺少来源引用"
    unknown = [value for value in refs if value not in sources]
    if unknown:
        return False, "引用未知来源：" + ",".join(map(str, unknown))
    if entity.get("confidence") not in {"confirmed", "verified"}:
        return False, f"原置信度为 {entity.get('confidence', 'unknown')}，不得提升"
    if any(sources[value].get("authority") == "inferred" for value in refs):
        return False, "来源权威为 inferred"
    if kind in {"code", "test"} and not _repository_coordinate_verified(entity, project_root):
        return False, "仓库路径/符号无法复核"
    return True, "稳定 ID、语义类型和来源证据均可复核"


def load_v1(v1_root: Path) -> dict[str, dict[str, Any]]:
    if not v1_root.is_dir():
        raise MigrationError(f"v1 sidecar 根不存在：{v1_root}")
    result: dict[str, dict[str, Any]] = {}
    for path in sorted(v1_root.rglob("*.yaml"), key=lambda item: item.relative_to(v1_root).as_posix()):
        result[path.relative_to(v1_root).as_posix()] = _load_object(path)
    if "index.yaml" not in result or result["index.yaml"].get("schema_version") != 1:
        raise MigrationError("v1 index.yaml 缺失或 schema_version 不是 1")
    return result


def analyze(v1: dict[str, dict[str, Any]], project_root: Path) -> dict[str, Any]:
    sources = _source_index(v1)
    seen: dict[str, tuple[str, str]] = {}
    mappings: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for rel, (collection, kind) in COLLECTIONS.items():
        values = v1.get(rel, {}).get(collection, [])
        if not isinstance(values, list):
            conflicts.append({"path": rel, "reason": f"{collection} 不是列表"})
            continue
        for index, entity in enumerate(values):
            location = f"{rel}:{collection}[{index}]"
            if not isinstance(entity, dict):
                conflicts.append({"path": location, "reason": "条目不是对象"})
                continue
            identity = entity.get("id")
            if not isinstance(identity, str) or not ID_RE.fullmatch(identity):
                mappings.append({"source": location, "kind": kind, "v1_id": identity, "outcome": "drop", "reason": "没有合法稳定 ID"})
                continue
            canonical = _canonical(entity)
            if identity in seen and seen[identity][1] != canonical:
                conflicts.append({"id": identity, "first": seen[identity][0], "second": location, "reason": "同一 ID 语义冲突"})
                continue
            seen[identity] = (location, canonical)
            verified, reason = _verifiable(entity, kind, sources, project_root)
            mappings.append({
                "source": location,
                "kind": kind,
                "v1_id": identity,
                "v2_id": identity if verified else None,
                "outcome": "preserve" if verified else "review",
                "original_confidence": entity.get("confidence", "unknown"),
                "reason": reason,
            })
    feature_paths = sorted(rel for rel in v1 if rel.startswith("features/") and rel != "features/index.yaml")
    losses = [{"source": rel, "reason": "v1 feature narrative/product semantics cannot become BP truth; retain only in superseded archive"} for rel in feature_paths]
    return {
        "migration_contract_version": MIGRATION_VERSION,
        "status": "dry-run",
        "summary": {
            "preserve": sum(item["outcome"] == "preserve" for item in mappings),
            "review": sum(item["outcome"] == "review" for item in mappings),
            "drop": sum(item["outcome"] == "drop" for item in mappings),
            "conflict": len(conflicts),
            "loss": len(losses),
        },
        "mappings": sorted(mappings, key=lambda item: (str(item.get("v1_id")), item["source"])),
        "conflicts": conflicts,
        "losses": losses,
        "review_required": sorted(str(item.get("v1_id") or item["source"]) for item in mappings if item["outcome"] == "review"),
        "confidence_policy": "原 v1 confidence 原样记录；迁移不会提升 confirmed/verified 或仓库坐标状态。",
    }


def _preserved(report: dict[str, Any]) -> set[str]:
    return {item["v1_id"] for item in report["mappings"] if item["outcome"] == "preserve"}


def _collection(v1: dict[str, dict[str, Any]], rel: str, key: str, ids: set[str]) -> list[dict[str, Any]]:
    values = v1.get(rel, {}).get(key, [])
    return [copy.deepcopy(item) for item in values if isinstance(item, dict) and item.get("id") in ids] if isinstance(values, list) else []


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def validate_v2_document_set(root: Path) -> list[str]:
    contracts = _load_object(DEFAULT_SCHEMA_ROOT / "document-contracts.json")
    errors: list[str] = []
    for document_type, relative in V2_DOCUMENT_PATHS.items():
        path = root / relative
        if not path.is_file():
            errors.append(f"{relative}: missing")
            continue
        document = _load_object(path)
        errors.extend(f"{relative}: {issue}" for issue in validate_document(document_type, document, contracts))
    return sorted(set(errors))


def _write_delivery(stage_root: Path, report: dict[str, Any]) -> None:
    delivery = stage_root / "outputs/frontend/20_delivery"
    delivery.mkdir(parents=True, exist_ok=True)
    summary = report["summary"]
    for name in DELIVERY_FILES:
        title = name.removesuffix(".md")
        body = (
            "<!-- POMASTER-GENERATED: FRONTEND-DELIVERY-V2; DO NOT EDIT -->\n"
            f"# {title}\n\n"
            "本视图由受控 v1→v2 迁移 staging 编译。v1 产品叙述不会被提升为 BP 事实；"
            "只有来源可复核且语义类型一致的技术稳定 ID 被保留。\n\n"
            f"- 保留：{summary['preserve']}\n- 待审：{summary['review']}\n- 丢弃：{summary['drop']}\n- 冲突：{summary['conflict']}\n"
        )
        (delivery / name).write_text(body, encoding="utf-8", newline="\n")


def build_stage(stage_root: Path, v1_root: Path, v1: dict[str, dict[str, Any]], report: dict[str, Any], baseline_path: Path) -> None:
    baseline = _load_object(baseline_path)
    if baseline.get("schema_version") != 2 or baseline.get("document_type") != "blueprint-baseline":
        raise MigrationError("迁移必须绑定正式 v2 blueprint-baseline")
    preserved = _preserved(report)
    input_dir = stage_root / "outputs/frontend/00_input"
    working = stage_root / "outputs/frontend/10_working"
    archive = stage_root / "outputs/frontend/90_archive/anatomy-v1"
    input_dir.mkdir(parents=True)
    working.mkdir(parents=True)
    shutil.copy2(baseline_path, input_dir / "blueprint-baseline.yaml")

    roles = _collection(v1, "roles.yaml", "roles", preserved)
    journeys = _collection(v1, "journeys.yaml", "journeys", preserved)
    routes = _collection(v1, "route-map.yaml", "routes", preserved)
    code = _collection(v1, "code-map.yaml", "entries", preserved)
    apis = _collection(v1, "api-map.yaml", "operations", preserved)
    tests = _collection(v1, "test-map.yaml", "tests", preserved)
    blueprint_sha = (baseline.get("blueprint") or {}).get("sha256")
    scope_ids = baseline.get("scope_ids") if isinstance(baseline.get("scope_ids"), list) else []
    _write_json(working / "00_working-status.yaml", {"schema_version": 2, "document_type": "working-status", "blueprint_sha256": blueprint_sha, "scope_ids": scope_ids, "phase": "technical-audit", "compile_authorized": False, "profile_confirmation": {"state": "confirmed", "recommended_profile": "full", "selected_profile": "full"}, "implementation_authorization": {"state": "not-authorized"}, "verification_reconciliation": {"state": "not-started"}, "migration": {"from": 1, "to": 2, "review_required": report["review_required"]}})
    _write_json(working / "01_frontend-domain-projection.yaml", {"schema_version": 2, "document_type": "frontend-domain-projection", "blueprint_sha256": blueprint_sha, "projections": []})
    migration_pages = [{"id": item["id"], "name": item.get("page") or item.get("title") or item["id"], "route": item.get("route"), "migration_confidence": item.get("confidence"), "source_refs": item.get("sources", [])} for item in routes]
    if not migration_pages:
        migration_pages = [{"id": "PAGE-MIGRATION-REVIEW", "name": "v1 页面待重新审计", "migration_confidence": "gap", "source_refs": []}]
    process_document = {"schema_version": 2, "document_type": "process-task-interface-model", "blueprint_sha256": blueprint_sha, "processes": [], "tasks": [], "pages": migration_pages, "states": [], "transitions": [], "scenes": [{"id": item["id"], "title": item.get("title") or item["id"], "trigger": item.get("trigger"), "then": item.get("outcome"), "migration_confidence": item.get("confidence")} for item in journeys]}
    _write_json(working / "02_process-task-interface-model.yaml", process_document)
    report_digest = hashlib.sha256(_canonical(report).encode("utf-8")).hexdigest()
    migration_assessment = {"id": "ASSESSMENT-V1-MIGRATION", "status": "review", "title": "v1 迁移证据审查", "dimension": "engineering", "scope_ids": scope_ids or ["MODULE-MIGRATION-REVIEW"], "current_evidence": ["outputs/frontend/90_archive/anatomy-v1/migration-report.json"], "technical_conflict": "v1 技术证据尚未与 BP v2 重新对账", "business_consequence": "迁移范围不得据此进入实现", "why_bp_needed": "旧产品叙述不能自动提升为当前 BP 事实", "options": [{"id": "OPTION-V1-REVIEW", "title": "依据 BP v2 重新审计"}], "recommended_option_id": "OPTION-V1-REVIEW", "recommendation": "重新审计后再更新 readiness", "blocking_role": "bp", "priority": "blocker", "dependency_ids": [], "disposition": "bp-feedback", "preserved_role_ids": [item["id"] for item in roles], "review_required": report["review_required"], "losses": report["losses"]}
    assessment_document = {"schema_version": 2, "document_type": "technical-assessment", "blueprint_sha256": blueprint_sha, "audit_complete": False, "coverage_receipt": {"compiler": "pomaster-anatomy-v1-migration", "scope_ids": scope_ids, "dimensions": ["engineering"], "coverage_units": ["v1-migration"], "digest": report_digest}, "assessments": [migration_assessment]}
    _write_json(working / "03_technical-assessment.yaml", assessment_document)
    _write_json(working / "04_bp-feedback-register.yaml", {"schema_version": 2, "document_type": "bp-feedback-register", "blueprint_sha256": blueprint_sha, "response_mode": "unselected", "questions": []})
    _write_json(working / "05_engineering-decision-log.yaml", {"schema_version": 2, "document_type": "engineering-decision-log", "blueprint_sha256": blueprint_sha, "decisions": [{"id": "DECISION-V1-MIGRATION", "status": "accepted", "title": "v1 sidecar 已归档为 superseded；后续只维护 v2", "evidence_refs": ["outputs/frontend/90_archive/anatomy-v1/migration-report.json"]}]})
    nodes: list[dict[str, Any]] = []
    for kind, values in (("code", code), ("api", apis), ("test", tests)):
        for item in values:
            coordinate = {key: item[key] for key in ("path", "symbol", "export", "operation_id") if item.get(key)}
            nodes.append({"id": item["id"], "kind": kind, "repository_coordinate": coordinate or None, "coordinate_state": "verified" if item.get("confidence") == "verified" else "discovered", "migration_confidence": item.get("confidence"), "source_refs": item.get("sources", [])})
    _write_json(working / "06_traceability-impact-graph.yaml", {"schema_version": 2, "document_type": "traceability-impact-graph", "blueprint_sha256": blueprint_sha, "nodes": nodes, "edges": []})
    _write_json(working / "07_frontend-readiness-audit.yaml", {"schema_version": 2, "document_type": "frontend-readiness-audit", "blueprint_sha256": blueprint_sha, "modules": [{"id": "MODULE-MIGRATION-REVIEW", "implementation_allowed": False, "gates": [{"role": role, "readiness": "not-ready", "state": "blocked", "reason": "迁移证据需与 BP v2 重新对账"} for role in ("uiux", "frontend", "backend-dependency", "test")]}], "exceptions": []})
    _write_json(working / "08_uiux-functional-spec.yaml", compile_uiux_spec(baseline, process_document, assessment_document))
    _write_delivery(stage_root, report)
    shutil.copytree(v1_root, archive)
    archived_report = copy.deepcopy(report)
    archived_report["status"] = "superseded"
    archived_report["active_compiler_input"] = False
    _write_json(archive / "migration-report.json", archived_report)
    _write_json(archive / "ARCHIVE-STATUS.yaml", {"schema_version": 2, "document_type": "anatomy-v1-archive-status", "status": "superseded", "active_compiler_input": False})
    document_issues = validate_v2_document_set(stage_root)
    if document_issues:
        raise MigrationError("staging v2 document contract 校验失败：" + "; ".join(document_issues))
    candidate = build_candidate(stage_root)
    output = stage_root / "outputs/FRONTEND-ANATOMY.md"
    output.write_bytes(candidate)
    issues = validate_bytes(candidate)
    if issues:
        raise MigrationError("staging Anatomy 校验失败：" + "; ".join(issues))


def _cutover(project_root: Path, stage_root: Path, v1_root: Path, simulate_failure_after: str | None = None) -> None:
    outputs = project_root / "outputs"
    target_frontend = outputs / "frontend"
    target_anatomy = outputs / "FRONTEND-ANATOMY.md"
    staged_frontend = stage_root / "outputs/frontend"
    staged_anatomy = stage_root / "outputs/FRONTEND-ANATOMY.md"
    if target_frontend.exists():
        raise MigrationError("outputs/frontend 已存在；迁移拒绝覆盖活动 v2")
    backup_root = Path(tempfile.mkdtemp(prefix=".anatomy-v1-backup-", dir=outputs))
    anatomy_backup = backup_root / "FRONTEND-ANATOMY.md"
    v1_backup = backup_root / "frontend-anatomy"
    frontend_installed = False
    anatomy_installed = False
    preserve_backup_root = False
    try:
        if target_anatomy.exists():
            os.replace(target_anatomy, anatomy_backup)
        if v1_root.exists():
            os.replace(v1_root, v1_backup)
        os.replace(staged_frontend, target_frontend)
        frontend_installed = True
        installed_issues = validate_v2_document_set(project_root)
        if installed_issues:
            raise MigrationError("cutover v2 document contract 校验失败：" + "; ".join(installed_issues))
        if simulate_failure_after == "frontend":
            raise MigrationError("模拟 frontend cutover 后失败")
        os.replace(staged_anatomy, target_anatomy)
        anatomy_installed = True
        if simulate_failure_after == "anatomy":
            raise MigrationError("模拟 Anatomy cutover 后失败")
        current_issues = validate_bytes(target_anatomy.read_bytes())
        if current_issues:
            raise MigrationError("cutover 后 Anatomy 校验失败：" + "; ".join(current_issues))
    except BaseException as exc:
        if anatomy_installed:
            target_anatomy.unlink(missing_ok=True)
        if frontend_installed:
            shutil.rmtree(target_frontend, ignore_errors=True)
        stranded: list[str] = []
        for backup, restore_target in ((anatomy_backup, target_anatomy), (v1_backup, v1_root)):
            if not backup.exists():
                continue
            try:
                os.replace(backup, restore_target)
            except OSError as restore_error:
                stranded.append(f"{restore_target.absolute()} <- {backup.absolute()} ({restore_error})")
        if stranded:
            # The backup root now holds the only copy of the prior bytes; the
            # finally block must not delete it.
            preserve_backup_root = True
            raise MigrationError(
                "cutover 回滚失败：原件未能移回，但字节完好保存在备份根目录 "
                f"{backup_root.absolute()}，请手工移回后再重试"
                "（the prior bytes survive under that backup root; restore it manually "
                "before retrying, and do not delete it）: " + "; ".join(stranded)
            ) from exc
        raise
    finally:
        if not preserve_backup_root:
            shutil.rmtree(backup_root, ignore_errors=True)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--v1-root", type=Path)
    parser.add_argument("--blueprint-baseline", type=Path)
    parser.add_argument("--apply", action="store_true", help="Explicitly confirm staging and atomic cutover")
    parser.add_argument("--simulate-failure-after", choices=("frontend", "anatomy"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    stage_root: Path | None = None
    try:
        project_root = args.project_root.resolve()
        v1_root = (args.v1_root or project_root / "outputs/frontend-anatomy").resolve()
        v1 = load_v1(v1_root)
        report = analyze(v1, project_root)
        if report["conflicts"]:
            raise MigrationError("迁移映射存在语义冲突；必须先审查：" + _canonical(report["conflicts"]))
        if not args.apply:
            print(json.dumps({"ok": True, "dry_run": True, "report": report}, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.blueprint_baseline is None:
            raise MigrationError("--apply 必须提供 --blueprint-baseline；v1 产品叙述不能被提升为 BP 事实")
        outputs = project_root / "outputs"
        outputs.mkdir(parents=True, exist_ok=True)
        stage_root = Path(tempfile.mkdtemp(prefix=".anatomy-v2-stage-", dir=outputs))
        build_stage(stage_root, v1_root, v1, report, args.blueprint_baseline.resolve())
        _cutover(project_root, stage_root, v1_root, args.simulate_failure_after)
        report["status"] = "superseded"
        print(json.dumps({"ok": True, "dry_run": False, "report": report, "anatomy": "outputs/FRONTEND-ANATOMY.md", "archive": "outputs/frontend/90_archive/anatomy-v1"}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (MigrationError, AnatomyV2Error, OSError, UnicodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        if stage_root is not None:
            shutil.rmtree(stage_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
