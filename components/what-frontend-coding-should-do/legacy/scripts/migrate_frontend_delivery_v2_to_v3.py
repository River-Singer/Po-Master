#!/usr/bin/env python3
"""Migrate legacy frontend delivery v2 sources into the v3 lane model.

The command is a no-write preview unless --confirm is supplied. It archives the
complete legacy lane and never promotes legacy coordinates or evidence into the
v3 VERIFIED lane. Legacy verification is only a migration candidate for a later
scan + reconcile + maintain run.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[4] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import shutil
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from manage_frontend_lifecycle import create_lifecycle  # noqa: E402


V2_TO_V3 = {
    "01_frontend-domain-projection.yaml": ("01_domain-projection.yaml", "frontend-domain-projection"),
    "02_process-task-interface-model.yaml": ("02_process-task-interface.yaml", "process-task-interface-model"),
    "03_technical-assessment.yaml": ("03_technical-assessment.yaml", "technical-assessment"),
    "04_bp-feedback-register.yaml": ("04_bp-feedback-register.yaml", "bp-feedback-register"),
    "05_engineering-decision-log.yaml": ("05_engineering-decisions.yaml", "engineering-decision-log"),
    "06_traceability-impact-graph.yaml": ("06_traceability-plan.yaml", "traceability-plan"),
    "07_frontend-readiness-audit.yaml": ("07_readiness.yaml", "frontend-readiness-audit"),
    "08_uiux-functional-spec.yaml": ("08_uiux-functional-spec.yaml", "uiux-functional-spec"),
}
EVIDENCE_KINDS = ("code", "frontend-contract", "test", "runtime")


class MigrationError(ValueError):
    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def _is_link_or_junction(path: Path) -> bool:
    """Return true for both POSIX/Windows symlinks and Windows junctions."""

    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _reject_linked_output_tree(outputs: Path) -> None:
    """Fail before traversal can follow a linked output root or child directory."""

    if _is_link_or_junction(outputs):
        raise MigrationError("迁移拒绝 symlink/junction output root")
    if not outputs.exists():
        return
    for current, directory_names, file_names in os.walk(
        outputs, topdown=True, followlinks=False
    ):
        current_path = Path(current)
        for name in [*directory_names, *file_names]:
            candidate = current_path / name
            if _is_link_or_junction(candidate):
                raise MigrationError(
                    "迁移拒绝 outputs 内部 symlink/junction："
                    + candidate.relative_to(outputs).as_posix()
                )


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationError(f"无法读取 JSON-compatible YAML：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MigrationError(f"文档根节点必须是对象：{path}")
    return value


def _bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _normalize_planned_graph(value: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(value)
    result["schema_version"] = 3
    result["document_type"] = "traceability-plan"
    for node in result.get("nodes", []):
        if isinstance(node, dict):
            node["coordinate_state"] = "planned"
            node.pop("repository_coordinate", None)
    for edge in result.get("edges", []):
        if isinstance(edge, dict):
            edge["evidence_state"] = (
                "unknown" if edge.get("evidence_state") == "unknown" else "transitive-candidate"
            )
    return result


def _normalize_planned(value: dict[str, Any], document_type: str) -> dict[str, Any]:
    if document_type == "traceability-plan":
        return _normalize_planned_graph(value)
    result = deepcopy(value)
    result["schema_version"] = 3
    result["document_type"] = document_type
    return result


def _v3_lifecycle(status: dict[str, Any]) -> dict[str, Any]:
    blueprint = status.get("blueprint_sha256")
    scope_ids = status.get("scope_ids")
    lifecycle = create_lifecycle(str(blueprint or ""), list(scope_ids or []))
    auth = status.get("implementation_authorization", {})
    verification = status.get("verification_reconciliation", {})
    if auth.get("state") == "authorized":
        mode = auth.get("mode", "integrated")
        if mode not in {"integrated", "contract-first-parallel"}:
            mode = "integrated"
        lifecycle["implementation_mode"] = mode
        lifecycle["tracks"]["planning"] = {"state": "implementation-authorized"}
        lifecycle["tracks"]["implementation"] = {"state": "in-progress"}
        lifecycle["implementation_authorization"] = deepcopy(auth)
        lifecycle["gates"]["P1"]["state"] = "passed"
        lifecycle["gates"]["P2"]["state"] = "passed"
    elif status.get("compile_authorized"):
        lifecycle["tracks"]["planning"] = {"state": "plan-ready"}
        lifecycle["gates"]["P1"]["state"] = "passed"
    if verification.get("state") == "verified":
        candidates = _migration_candidates(status)
        lifecycle["tracks"]["implementation"] = {
            "state": "frontend-code-complete",
            "migration_source": "v2",
            "verification_required": True,
        }
        lifecycle["tracks"]["anatomy"] = {
            "state": "stale",
            "migration_source": "v2",
            "source_digest": None,
            "review_range": None,
        }
        lifecycle["verification_reconciliation"] = {
            "state": "pending",
            "modules": [],
            "migration_candidates": candidates,
            "required_next": ["scan", "reconcile", "maintain"],
        }
        lifecycle["gates"]["P3"]["state"] = "passed"
        lifecycle["gates"]["P5"] = {
            "state": "pending",
            "evidence_refs": [],
            "blockers": ["v2 legacy evidence 必须通过 v3 scan 与 reconcile 重新核验"],
        }
    return lifecycle


def _implementation_plan(
    status: dict[str, Any], readiness: dict[str, Any], uiux: dict[str, Any]
) -> dict[str, Any]:
    auth = status.get("implementation_authorization", {})
    authorized = set(auth.get("scope_module_ids", [])) if auth.get("state") == "authorized" else set()
    slices: list[dict[str, Any]] = []
    blockers: list[str] = []
    for module in readiness.get("modules", []):
        if not isinstance(module, dict) or not module.get("id"):
            continue
        module_id = str(module["id"])
        gates = module.get("gates", [])
        blocked = any(isinstance(gate, dict) and gate.get("state") in {"blocked", "not-ready"} for gate in gates)
        if blocked:
            blockers.append(f"{module_id}: v2 readiness 尚未完成")
        slices.append(
            {
                "id": module_id,
                "status": "authorized" if module_id in authorized else ("blocked" if blocked else "planned"),
                "source": "v2-migration",
            }
        )
    mode = auth.get("mode", "integrated" if authorized else "undecided")
    if mode not in {"undecided", "integrated", "contract-first-parallel"}:
        mode = "undecided"
    return {
        "schema_version": 3,
        "document_type": "frontend-implementation-plan",
        "blueprint_sha256": status["blueprint_sha256"],
        "implementation_mode": mode,
        "scope_ids": sorted(status.get("scope_ids", [])),
        "slices": sorted(slices, key=lambda item: item["id"]),
        "acceptance_plan": deepcopy(uiux.get("acceptance_scenarios", [])),
        "hard_spec_semantic_ids": [],
        "blockers": sorted(blockers),
        "migration_notes": ["frontend-hard-spec semantic IDs must be selected before implementation"],
    }


def _migration_candidates(status: dict[str, Any]) -> list[dict[str, Any]]:
    """Summarize legacy claims without carrying their coordinates into v3 sources."""

    verification = status.get("verification_reconciliation", {})
    if verification.get("state") != "verified":
        return []
    candidates: list[dict[str, Any]] = []
    for module in verification.get("modules", []):
        if not isinstance(module, dict) or not module.get("id"):
            continue
        evidence = module.get("evidence") if isinstance(module.get("evidence"), dict) else {}
        present: list[str] = []
        for kind in EVIDENCE_KINDS:
            legacy_key = "api" if kind == "frontend-contract" else kind
            values = evidence.get(kind, evidence.get(legacy_key))
            if isinstance(values, list) and values and all(str(item).strip() for item in values):
                present.append(kind)
        candidates.append({
            "id": str(module["id"]),
            "candidate_state": "migration-candidate",
            "legacy_evidence_categories": sorted(present),
            "archive_ref": "outputs/frontend/90_archive/v2/10_working/00_working-status.yaml",
        })
    return sorted(candidates, key=lambda item: item["id"])


def _build_plan(
    project_root: Path, task_id: str | None, review_range: str | None,
    repository_revision: str | None, verified_at: str | None,
) -> dict[str, Any]:
    root = project_root.resolve()
    outputs = root / "outputs"
    frontend = outputs / "frontend"
    working = frontend / "10_working"
    _reject_linked_output_tree(outputs)
    if not working.is_dir():
        raise MigrationError("未找到 outputs/frontend/10_working，无法执行 v2 迁移")
    for path in (frontend / "10_planned", frontend / "20_verified"):
        if path.exists() and any(path.rglob("*")):
            raise MigrationError(f"v3 target 已存在，拒绝覆盖：{path.relative_to(root).as_posix()}")
    status_path = working / "00_working-status.yaml"
    status = _load(status_path)
    if status.get("schema_version") != 2 or status.get("document_type") != "working-status":
        raise MigrationError("00_working-status.yaml 不是 frontend delivery v2 状态")
    planned: dict[str, dict[str, Any]] = {"00_lifecycle.yaml": _v3_lifecycle(status)}
    missing: list[str] = []
    for old_name, (new_name, document_type) in V2_TO_V3.items():
        source = working / old_name
        if not source.is_file():
            missing.append(old_name)
            continue
        planned[new_name] = _normalize_planned(_load(source), document_type)
    if missing:
        raise MigrationError("v2 planned source 不完整：" + ", ".join(sorted(missing)))
    planned["09_implementation-plan.yaml"] = _implementation_plan(
        status, planned["07_readiness.yaml"], planned["08_uiux-functional-spec.yaml"]
    )
    migration_candidates = _migration_candidates(status)
    old_anatomy = outputs / "FRONTEND-ANATOMY.md"
    archived = ["outputs/frontend/10_working"]
    if (frontend / "20_delivery").exists():
        archived.append("outputs/frontend/20_delivery")
    if old_anatomy.exists():
        archived.append("outputs/FRONTEND-ANATOMY.md")
    writes = [f"outputs/frontend/10_planned/{name}" for name in sorted(planned)]
    compatibility_scope_supplied = any(
        value for value in (task_id, review_range, repository_revision, verified_at)
    )
    return {
        "project_root": root,
        "planned": planned,
        "verified_migrated": False,
        "legacy_verified_detected": bool(migration_candidates),
        "migration_candidates": migration_candidates,
        "anatomy_action": "archive-and-recompile-required" if old_anatomy.exists() else "absent",
        "archive_inputs": archived,
        "writes": writes,
        "warnings": [
            "v2 VERIFIED 只能作为 migration candidate；不会写入 v3 20_verified",
            "旧 FRONTEND-ANATOMY.md 不会沿用为 current；必须先运行 v3 scan + reconcile",
            "迁移后运行 what-frontend-coding-should-do maintain 完成 handoff 与 Anatomy",
            *(
                ["task/review/revision/verified-at 参数仅为兼容保留，不能提升 legacy evidence"]
                if compatibility_scope_supplied else []
            ),
        ],
    }


def _apply_plan(plan: dict[str, Any], replace: Callable[[str | Path, str | Path], Any]) -> None:
    root: Path = plan["project_root"]
    outputs = root / "outputs"
    stage_parent = Path(tempfile.mkdtemp(prefix=".pomaster-v2-v3-stage-", dir=root))
    backup = stage_parent / "backup-outputs"
    stage_outputs = stage_parent / "outputs"
    moved_old = False
    installed_new = False
    preserve_stage_parent = False
    try:
        shutil.copytree(outputs, stage_outputs, copy_function=shutil.copy2)
        frontend = stage_outputs / "frontend"
        archive = frontend / "90_archive" / "v2"
        archive.mkdir(parents=True, exist_ok=True)
        for name in ("10_working", "20_delivery"):
            legacy = frontend / name
            if legacy.exists():
                shutil.copytree(legacy, archive / name)
                shutil.rmtree(legacy)
        anatomy = stage_outputs / "FRONTEND-ANATOMY.md"
        if anatomy.exists():
            shutil.copy2(anatomy, archive / "FRONTEND-ANATOMY.md")
            anatomy.unlink()
        planned_root = frontend / "10_planned"
        planned_root.mkdir(parents=True, exist_ok=True)
        for name, value in plan["planned"].items():
            (planned_root / name).write_bytes(_bytes(value))
        report = {
            "schema_version": 1,
            "document_type": "frontend-v2-v3-migration-report",
            "verified_migrated": plan["verified_migrated"],
            "legacy_verified_detected": plan["legacy_verified_detected"],
            "migration_candidates": plan["migration_candidates"],
            "anatomy_state": "stale-recompile-required",
            "archive_inputs": plan["archive_inputs"],
            "writes": plan["writes"],
            "warnings": plan["warnings"],
        }
        (archive / "migration-report.json").write_bytes(_bytes(report))

        replace(outputs, backup)
        moved_old = True
        replace(stage_outputs, outputs)
        installed_new = True
        shutil.rmtree(backup)
        moved_old = False
    except BaseException as exc:
        if installed_new and outputs.exists():
            shutil.rmtree(outputs)
            installed_new = False
        if moved_old and backup.exists():
            try:
                replace(backup, outputs)
            except OSError as restore_error:
                # The backup lives inside stage_parent, which the finally block
                # deletes: keep it, because it is now the only copy of the
                # prior outputs tree.
                preserve_stage_parent = True
                raise MigrationError(
                    "回滚失败：原 outputs 树未能移回，但字节完好保存在备份目录 "
                    f"{backup.absolute()}，请手工移回到 {outputs.absolute()} 后再重试"
                    "（the prior bytes survive at that backup path; restore it manually "
                    f"before retrying, and do not delete it）: {restore_error!r}"
                ) from exc
            moved_old = False
        raise
    finally:
        if not preserve_stage_parent:
            shutil.rmtree(stage_parent, ignore_errors=True)


def migrate(
    project_root: Path,
    *,
    confirm: bool = False,
    task_id: str | None = None,
    review_range: str | None = None,
    repository_revision: str | None = None,
    verified_at: str | None = None,
    replace: Callable[[str | Path, str | Path], Any] = os.replace,
) -> dict[str, Any]:
    plan = _build_plan(project_root, task_id, review_range, repository_revision, verified_at)
    if confirm:
        _apply_plan(plan, replace)
    return {
        "ok": True,
        "confirmed": confirm,
        "verified_migrated": plan["verified_migrated"],
        "legacy_verified_detected": plan["legacy_verified_detected"],
        "migration_candidates": plan["migration_candidates"],
        "anatomy_action": plan["anatomy_action"],
        "archive_inputs": plan["archive_inputs"],
        "writes": plan["writes"],
        "warnings": plan["warnings"],
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id")
    parser.add_argument("--review-range")
    parser.add_argument("--repository-revision")
    parser.add_argument("--verified-at")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = migrate(
            args.project_root,
            confirm=args.confirm,
            task_id=args.task_id,
            review_range=args.review_range,
            repository_revision=args.repository_revision,
            verified_at=args.verified_at,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (MigrationError, OSError) as exc:
        errors = exc.errors if isinstance(exc, MigrationError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
