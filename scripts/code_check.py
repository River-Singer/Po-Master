#!/usr/bin/env python3
"""Transparent PoMaster check registry and explicitly-authorized executor.

Discovery performed by :func:`run_code_check` is read-only.  A check adapter is
invoked only when the caller supplies both ``selected_ids`` and ``confirm``;
recommendations are explanatory data and never execution authority.
"""

from __future__ import annotations

import importlib.util
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import unquote, urlsplit


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TIMEOUT_SECONDS = 300
SIDE_EFFECTS = {
    "local_read_only",
    "local_workspace_effect",
    "external_read",
    "external_write",
}
EXECUTION_FAILURE_STATUSES = {
    "failed",
    "blocked",
    "needs_review",
    "unavailable",
}

MANAGED_SPEC_PROVIDERS = {
    "frontend": "frontend-hard-spec",
    "backend": "backend-hard-spec",
}
EXPLICIT_AUTHORITY_KEYS = frozenset({"authority_ref", "source_of_truth", "generated_from"})
AUTHORITY_SOURCE_TYPES = frozenset({"local", "external", "generated", "not_packaged"})
AUTHORITY_SCAN_SUFFIXES = frozenset({".json", ".yaml", ".yml", ".md"})
AUTHORITY_SCAN_EXCLUDED_DIRS = frozenset({
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "venv",
})

Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class Applicability:
    state: str
    reason: str
    recommended: bool = False


@dataclass(frozen=True)
class CheckContext:
    project_root: Path
    task_id: str
    review_range: str


@dataclass(frozen=True)
class AdapterResult:
    status: str
    summary: str
    details: Mapping[str, Any] | None = None


Detector = Callable[[CheckContext, "CheckSpec"], Applicability]
Adapter = Callable[[CheckContext, "CheckSpec", Runner], AdapterResult]


@dataclass(frozen=True)
class CheckSpec:
    id: str
    family: str
    provider: str
    description: str
    side_effect: str
    prerequisites: tuple[str, ...]
    command_preview: tuple[str, ...]
    detector: Detector
    adapter: Adapter | None = None

    def __post_init__(self) -> None:
        if self.side_effect not in SIDE_EFFECTS:
            raise ValueError(f"unsupported side effect: {self.side_effect}")


def _applicable(reason: str, *, recommended: bool = True) -> Applicability:
    return Applicability("applicable", reason, recommended)


def _not_applicable(reason: str) -> Applicability:
    return Applicability("not_applicable", reason, False)


def _unknown(reason: str, *, recommended: bool = False) -> Applicability:
    return Applicability("unknown", reason, recommended)


def _always_applicable(context: CheckContext, spec: CheckSpec) -> Applicability:
    del context, spec
    return _applicable("该检查始终列入透明检查目录。")


def _trellis_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del spec
    if (context.project_root / ".trellis" / "spec").is_dir():
        return _applicable("发现 .trellis/spec，建议检查规范内容与回放证据。")
    return _not_applicable("未发现 .trellis/spec。")


def _frontend_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del spec
    root = context.project_root
    markers = (
        root / "outputs" / "frontend",
        root / ".trellis" / "spec" / "guides" / "frontend",
    )
    if any(path.exists() for path in markers):
        return _applicable("发现 frontend 交付物或生活手册。")
    return _not_applicable("未发现 frontend 交付物或生活手册。")


def _backend_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del spec
    root = context.project_root
    markers = (
        root / "outputs" / "backend",
        root / ".trellis" / "spec" / "guides" / "backend",
    )
    if any(path.exists() for path in markers):
        return _applicable("发现 backend 交付物或生活手册。")
    return _not_applicable("未发现 backend 交付物或生活手册。")


def _coverage_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del spec
    if any(
        (context.project_root / relative).is_file()
        for relative in ("coverage/coverage-summary.json", "coverage/coverage-final.json", "coverage.xml")
    ):
        return _applicable("发现已有 coverage 结果；本检查只读取结果，不生成覆盖率。")
    return _not_applicable("未发现已有 coverage 结果；不会自动运行覆盖率生成命令。")


def _import_boundary_config(root: Path) -> Path | None:
    candidates = (
        root / "config" / "quality-gate.json",
        root / "quality-gate.config.json",
        root / ".quality-gate.json",
    )
    return next((path for path in candidates if path.is_file()), None)


def _import_boundary_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del spec
    config = _import_boundary_config(context.project_root)
    if config is None:
        return _not_applicable("未发现项目自己的 import-boundary 配置。")
    if shutil.which("node") is None:
        return _unknown("发现配置，但本地没有 Node.js。", recommended=True)
    return _applicable(f"发现项目 import-boundary 配置：{config.relative_to(context.project_root).as_posix()}。")


def _manual_applicability(context: CheckContext, spec: CheckSpec) -> Applicability:
    del context
    return _unknown(f"{spec.family} 需要人工确认范围和外部环境。")


def _load_package_scripts(root: Path) -> dict[str, str]:
    manifest = root / "package.json"
    if not manifest.is_file():
        return {}
    try:
        value = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    scripts = value.get("scripts") if isinstance(value, dict) else None
    if not isinstance(scripts, dict):
        return {}
    return {str(key): value for key, value in scripts.items() if isinstance(value, str) and value.strip()}


def _package_manager(root: Path) -> str:
    if (root / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (root / "yarn.lock").is_file():
        return "yarn"
    if (root / "bun.lockb").is_file() or (root / "bun.lock").is_file():
        return "bun"
    manifest = root / "package.json"
    if manifest.is_file():
        try:
            value = json.loads(manifest.read_text(encoding="utf-8"))
            declared = value.get("packageManager") if isinstance(value, dict) else None
            if isinstance(declared, str):
                manager = declared.partition("@")[0].strip()
                if manager in {"npm", "pnpm", "yarn", "bun"}:
                    return manager
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    return "npm"


def _script_command(root: Path, script_names: Sequence[str]) -> tuple[str, ...]:
    scripts = _load_package_scripts(root)
    selected = next((name for name in script_names if name in scripts), None)
    if selected is None:
        return ()
    manager = _package_manager(root)
    if manager in {"yarn", "bun"}:
        return (manager, "run", selected)
    return (manager, "run", selected)


def _project_command_detector(context: CheckContext, spec: CheckSpec) -> Applicability:
    if spec.command_preview:
        return _applicable(
            "从项目 package.json scripts 发现精确命令；工具可能写缓存或构建产物。"
        )
    return _not_applicable("项目清单未声明该命令；统一入口不会猜测命令。")


def _safe_subprocess(
    context: CheckContext,
    argv: Sequence[str],
    runner: Runner,
    *,
    success_status: str = "passed",
) -> AdapterResult:
    if not argv:
        return AdapterResult("unavailable", "没有可执行的已登记命令。")
    executable = argv[0]
    if (
        runner is subprocess.run
        and not Path(executable).is_absolute()
        and shutil.which(executable) is None
    ):
        return AdapterResult("unavailable", f"缺少执行工具：{executable}。")
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.setdefault("PYTHONUTF8", "1")
    try:
        completed = runner(
            list(argv),
            cwd=str(context.project_root),
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=DEFAULT_TIMEOUT_SECONDS,
            env=environment,
        )
    except subprocess.TimeoutExpired as exc:
        return AdapterResult(
            "unavailable",
            f"检查在 {DEFAULT_TIMEOUT_SECONDS} 秒后超时。",
            {"timeout_seconds": DEFAULT_TIMEOUT_SECONDS, "stdout": _text(exc.stdout), "stderr": _text(exc.stderr)},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return AdapterResult("unavailable", f"无法启动检查：{exc}")
    details = {
        "argv": list(argv),
        "returncode": int(completed.returncode),
        "stdout": _text(completed.stdout),
        "stderr": _text(completed.stderr),
    }
    if completed.returncode == 0:
        return AdapterResult(success_status, "命令执行完成。", details)
    return AdapterResult("failed", f"命令返回非零状态：{completed.returncode}。", details)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _project_command_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    return _safe_subprocess(context, spec.command_preview, runner)


def _import_boundary_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    config = _import_boundary_config(context.project_root)
    script = (
        PACKAGE_ROOT
        / "components"
        / "what-tester-should-do"
        / "skills"
        / "quality-architecture-gate"
        / "scripts"
        / "import-boundary-scan.mjs"
    )
    if config is None or not script.is_file():
        return AdapterResult("unavailable", "缺少项目配置或 import-boundary 扫描器。")
    result = _safe_subprocess(
        context,
        ("node", str(script), "--config", str(config), "--root", str(context.project_root)),
        runner,
        success_status="needs_review",
    )
    if result.status == "needs_review":
        return AdapterResult(
            "needs_review",
            "正则静态初筛未发现违规，仍需人工复核别名、barrel 和动态 import。",
            result.details,
        )
    return result


@contextmanager
def _import_path(path: Path) -> Iterable[None]:
    value = str(path)
    inserted = value not in sys.path
    if inserted:
        sys.path.insert(0, value)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = old
        if inserted:
            try:
                sys.path.remove(value)
            except ValueError:
                pass


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        with _import_path(path.parent):
            spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


def _audit_spec_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    module = _load_module("_pomaster_code_check_spec_audit", PACKAGE_ROOT / "scripts" / "audit_spec_intrusion.py")
    report = module.audit(context.project_root)
    details = {
        "summary": dict(report.summary),
        "hard_fail": [asdict(item) for item in report.hard_fail],
        "warning": [asdict(item) for item in report.warning],
    }
    if report.hard_fail:
        return AdapterResult("failed", "规范目录发现阻断级侵入内容。", details)
    if report.warning:
        return AdapterResult("needs_review", "规范目录发现需要人工复核的内容。", details)
    return AdapterResult("passed", "未发现规范侵入内容。", details)


def _ai_coding_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    path = (
        PACKAGE_ROOT
        / "components"
        / "what-frontend-coding-should-do"
        / "scripts"
        / "scan_ai_coding_violations.py"
    )
    module = _load_module("_pomaster_code_check_ai_rules", path)
    findings = module.scan_ai_coding_violations(context.project_root)
    if findings:
        return AdapterResult("failed", "发现 AI coding 规则违规。", {"findings": findings})
    return AdapterResult("passed", "未发现 AI coding 规则违规。", {"findings": []})


def _backend_gates_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    path = (
        PACKAGE_ROOT
        / "components"
        / "what-backend-coding-should-do"
        / "scripts"
        / "evaluate_backend_gates.py"
    )
    module = _load_module("_pomaster_code_check_backend_gates", path)
    report = module.evaluate_backend_gates(context.project_root)
    if report.get("ok") is True:
        return AdapterResult("passed", "Backend delivery gates 全部通过。", report)
    return AdapterResult("failed", "Backend delivery gates 存在阻断项。", report)


def _schema_root(project_root: Path) -> Path:
    relative = Path("pomaster/components/what-frontend-coding-should-do/references/schemas")
    local = project_root / relative
    if local.is_dir():
        return local
    return PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "references" / "schemas"


def _load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON 根必须是对象：{path}")
    return value


def _frontend_delivery_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    schema_root = _schema_root(context.project_root)
    index_path = schema_root / "contract-index.json"
    contracts_path = schema_root / "document-contracts.json"
    bundle_path = schema_root / "frontend-delivery.schema.json"
    if not all(path.is_file() for path in (index_path, contracts_path, bundle_path)):
        return AdapterResult("unavailable", "缺少 frontend delivery contract-index、document-contracts 或 schema bundle。")
    index = _load_json_object(index_path)
    contracts = _load_json_object(contracts_path)
    bundle = _load_json_object(bundle_path)
    script = (
        PACKAGE_ROOT
        / "components"
        / "what-frontend-coding-should-do"
        / "scripts"
        / "validate_frontend_delivery.py"
    )
    module = _load_module("_pomaster_code_check_frontend_delivery", script)
    errors = list(module.validate_contract_index(index, contracts, bundle))
    project_result = module.validate_project(context.project_root, index, contracts)
    errors.extend(project_result.errors)
    errors = sorted(set(str(error) for error in errors))
    details = {
        "errors": errors,
        "validated_contracts": len(contracts.get("document_types", {})),
        "warnings": project_result.warnings,
    }
    if errors:
        return AdapterResult("failed", "Frontend delivery 校验发现契约或交付错误。", details)
    return AdapterResult("passed", "Frontend delivery 契约与项目交付校验通过。", details)


def _frontend_anatomy_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    script = (
        PACKAGE_ROOT
        / "components"
        / "what-frontend-coding-should-do"
        / "scripts"
        / "validate_frontend_anatomy.py"
    )
    module = _load_module("_pomaster_code_check_frontend_anatomy", script)
    source_root = context.project_root / "outputs" / "frontend-anatomy"
    generated = (
        context.project_root
        / ".trellis"
        / "spec"
        / "guides"
        / "frontend"
        / "FRONTEND-ANATOMY.md"
    )
    if not source_root.is_dir():
        return AdapterResult("unavailable", "未发现 frontend Anatomy 侧车源目录。")
    errors = list(module.validate_source_tree(source_root, context.project_root))
    if generated.is_file():
        digest = module.compute_source_digest(source_root)
        errors.extend(module.validate_generated_bytes(generated.read_bytes(), digest))
    else:
        errors.append("缺少生成手册 .trellis/spec/guides/frontend/FRONTEND-ANATOMY.md")
    errors = sorted(set(str(error) for error in errors))
    if errors:
        return AdapterResult("failed", "Frontend Anatomy 校验发现错误。", {"errors": errors})
    return AdapterResult("passed", "Frontend Anatomy 来源与生成字节校验通过。", {"errors": []})


def _spec_replay_output_dir(argv: Sequence[str]) -> Path | None:
    try:
        index = list(argv).index("--output-dir")
        return Path(argv[index + 1])
    except (ValueError, IndexError):
        return None


def _count(items: Any, field: str, value: str) -> int:
    if not isinstance(items, list):
        return -1
    return sum(isinstance(item, dict) and item.get(field) == value for item in items)


def evaluate_spec_replay_report(
    report_path: Path,
    task_id: str,
    review_range: str,
    repository_revision: str | None = None,
) -> AdapterResult:
    """Validate the finalized replay verdict instead of trusting process exit 0."""

    try:
        document = _load_json_object(report_path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        return AdapterResult("unavailable", f"spec replay report-data 无法读取：{exc}")
    meta = document.get("meta") if isinstance(document.get("meta"), dict) else {}
    checklist = document.get("checklist") if isinstance(document.get("checklist"), dict) else {}
    summary = document.get("summary") if isinstance(document.get("summary"), dict) else {}
    errors: list[str] = []
    review_reasons: list[str] = []
    if meta.get("task_id") != task_id:
        errors.append("spec replay task_id 与 closeout task 不一致")
    if meta.get("review_range") != review_range:
        errors.append("spec replay review_range 与 closeout scope 不一致")
    if repository_revision is not None and meta.get("repository_revision") != repository_revision:
        errors.append("spec replay repository_revision 与 closeout revision 不一致")

    must_not = checklist.get("must_not")
    must = checklist.get("must")
    matrix = checklist.get("matrix") if isinstance(checklist.get("matrix"), dict) else {}
    matrix_state = matrix.get("state")
    matrix_entries = matrix.get("entries")
    field_consistency = checklist.get("field_consistency")
    if not all(isinstance(value, list) for value in (must_not, must, matrix_entries, field_consistency)):
        errors.append("spec replay checklist 结构无效")
        must_not, must, matrix_entries, field_consistency = [], [], [], []

    allowed_must_not = {"hit", "clear", "ambiguous"}
    allowed_impl = {"implemented", "missing_impl", "ambiguous"}
    allowed_coverage = {"covered", "uncovered", "ambiguous"}
    allowed_matrix = {"matched", "missing_impl", "matrix_absent"}
    allowed_field = {"consistent", "inconsistent", "ambiguous"}
    for item in must_not:
        verdict = item.get("verdict") if isinstance(item, dict) else None
        if verdict not in allowed_must_not:
            review_reasons.append(f"MUST NOT 条目尚未裁决：{getattr(item, 'get', lambda *_: None)('id')}")
    for item in must:
        if not isinstance(item, dict):
            review_reasons.append("MUST 条目结构无效")
            continue
        if item.get("implementation_verdict") not in allowed_impl:
            review_reasons.append(f"MUST 实现条目尚未裁决：{item.get('id')}")
        if item.get("test_coverage_verdict") not in allowed_coverage:
            review_reasons.append(f"MUST 测试条目尚未裁决：{item.get('id')}")
    for item in matrix_entries:
        verdict = item.get("verdict") if isinstance(item, dict) else None
        if verdict not in allowed_matrix:
            review_reasons.append(f"matrix 条目尚未裁决：{getattr(item, 'get', lambda *_: None)('action_id')}")
        elif verdict == "matrix_absent":
            review_reasons.append(
                f"matrix 条目缺少适用性裁决：{getattr(item, 'get', lambda *_: None)('action_id')}"
            )
    if matrix_state not in {"present", "matrix_not_found"}:
        errors.append("spec replay matrix.state 无效")
    elif matrix_state == "matrix_not_found":
        review_reasons.append("action-responsibility matrix 未找到，不能提升为 allow-closeout")
    for item in field_consistency:
        verdict = item.get("verdict") if isinstance(item, dict) else None
        if verdict not in allowed_field:
            review_reasons.append("field consistency 条目尚未裁决")

    expected_counts = {
        "must_not_hit": _count(must_not, "verdict", "hit"),
        "must_missing_impl": _count(must, "implementation_verdict", "missing_impl"),
        "must_uncovered": _count(must, "test_coverage_verdict", "uncovered"),
        "matrix_missing_impl": _count(matrix_entries, "verdict", "missing_impl"),
    }
    for field, expected in expected_counts.items():
        if summary.get(field) != expected:
            errors.append(f"spec replay summary.{field} 与 checklist 不一致")

    recommendation = summary.get("closeout_recommendation")
    if recommendation not in {"allow-closeout", "block-closeout", "needs-user-confirmation"}:
        errors.append("spec replay closeout_recommendation 无效")
    if recommendation == "allow-closeout":
        disallowed = (
            expected_counts["must_not_hit"]
            or expected_counts["must_missing_impl"]
            or expected_counts["must_uncovered"]
            or expected_counts["matrix_missing_impl"]
            or matrix_state != "present"
            or any(
                isinstance(item, dict) and item.get("verdict") == "matrix_absent"
                for item in matrix_entries
            )
            or any(
                isinstance(item, dict) and item.get("verdict") in {"ambiguous", "inconsistent"}
                for item in field_consistency
            )
            or any(isinstance(item, dict) and item.get("verdict") == "ambiguous" for item in must_not)
            or any(
                isinstance(item, dict)
                and (
                    item.get("implementation_verdict") == "ambiguous"
                    or item.get("test_coverage_verdict") == "ambiguous"
                )
                for item in must
            )
        )
        if disallowed:
            errors.append("spec replay allow-closeout 与 checklist verdict 冲突")

    details = {
        "report_path": report_path.as_posix(),
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "recommendation": recommendation,
        "expected_counts": expected_counts,
        "errors": errors,
        "review_reasons": review_reasons,
    }
    if errors:
        return AdapterResult("failed", "spec replay 机器 verdict 无效或与 scope 不一致。", details)
    if review_reasons or recommendation == "needs-user-confirmation":
        return AdapterResult("needs_review", "spec replay 仍含 unreviewed/ambiguous 条目，不能提升为通过。", details)
    if recommendation == "block-closeout":
        return AdapterResult("failed", "spec replay 明确阻断 closeout。", details)
    return AdapterResult("passed", "spec replay 已完成裁决且允许 closeout。", details)


def _spec_replay_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    output_dir = _spec_replay_output_dir(spec.command_preview)
    if output_dir is None:
        return AdapterResult("unavailable", "spec replay command 缺少 --output-dir。")
    report_path = output_dir / "report-data.json"
    # The collector creates an immutable invocation directory whose initial
    # verdict is intentionally unreviewed.  Once the main agent finalizes that
    # report, verification must parse it in place instead of rerunning the
    # collector (which correctly rejects a non-empty output directory).
    if report_path.is_file():
        return evaluate_spec_replay_report(report_path, context.task_id, context.review_range)
    execution = _safe_subprocess(context, spec.command_preview, runner)
    if execution.status != "passed":
        return execution
    verdict = evaluate_spec_replay_report(report_path, context.task_id, context.review_range)
    details = dict(verdict.details or {})
    details["execution"] = dict(execution.details or {})
    return AdapterResult(verdict.status, verdict.summary, details)


def _coverage_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    json_candidates = (
        context.project_root / "coverage" / "coverage-summary.json",
        context.project_root / "coverage" / "coverage-final.json",
    )
    for path in json_candidates:
        if not path.is_file():
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return AdapterResult("failed", f"Coverage JSON 无法解析：{exc}", {"path": path.as_posix()})
        return AdapterResult(
            "needs_review",
            "Coverage 结果存在且可解析；阈值和覆盖充分性需要按项目契约复核。",
            {"path": path.relative_to(context.project_root).as_posix(), "document": value},
        )
    xml_path = context.project_root / "coverage.xml"
    if xml_path.is_file():
        return AdapterResult(
            "needs_review",
            "发现 coverage.xml；阈值和覆盖充分性需要按项目契约复核。",
            {"path": "coverage.xml"},
        )
    return AdapterResult("unavailable", "未发现已有 coverage 结果。")


def _finding(
    code: str,
    severity: str,
    path: str,
    message: str,
    remediation: str,
    evidence: Any = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "path": path,
        "message": message,
        "evidence": evidence,
        "remediation": remediation,
    }


def _safe_repository_relative(value: Any) -> str | None:
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\\" in value
        or ":" in value
        or any(ord(character) < 32 for character in value)
    ):
        return None
    pure = PurePosixPath(value)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        return None
    return pure.as_posix()


def _is_link_like(path: Path) -> bool:
    """Return true for symbolic links and Windows junctions/reparse directories."""

    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def _has_link_like_ancestor(root: Path, relative: str) -> bool:
    """Return true when a repository-relative path crosses a link-like entry."""

    current = root.resolve()
    for part in PurePosixPath(relative).parts:
        current = current / part
        if _is_link_like(current):
            return True
    return False


def _safe_project_path(root: Path, relative: str) -> Path | None:
    """Resolve an existing repository path without traversing link-like entries."""

    root_resolved = root.resolve()
    if _has_link_like_ancestor(root_resolved, relative):
        return None
    current = root_resolved.joinpath(*PurePosixPath(relative).parts)
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(root_resolved)
    except (OSError, ValueError):
        return None
    return resolved


def _resolve_task(root: Path, token: str) -> tuple[Path | None, list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    if not token:
        findings.append(_finding(
            "task_token_required", "error", ".trellis/tasks", "文档治理检查需要明确 task id/name/title。",
            "通过 --task-id 提供精确任务标识。",
        ))
        return None, findings
    matches: list[tuple[Path, dict[str, Any]]] = []
    tasks_root = root / ".trellis" / "tasks"
    if tasks_root.is_dir():
        for task_dir in sorted((path for path in tasks_root.iterdir() if path.is_dir()), key=lambda item: item.name):
            task_json = task_dir / "task.json"
            if not task_json.is_file():
                continue
            try:
                value = json.loads(task_json.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                findings.append(_finding(
                    "task_metadata_invalid", "error", task_json.relative_to(root).as_posix(),
                    f"task.json 无法解析：{exc}", "修复 task.json 的 UTF-8 JSON 内容。",
                ))
                continue
            if isinstance(value, dict) and token in {value.get("id"), value.get("name"), value.get("title")}:
                matches.append((task_dir, value))
    if not matches:
        findings.append(_finding(
            "task_not_found", "error", ".trellis/tasks", f"没有任务的 id/name/title 与 {token!r} 精确匹配。",
            "确认 task.json 标识并使用精确值。", {"token": token},
        ))
        return None, findings
    if len(matches) > 1:
        findings.append(_finding(
            "task_ambiguous", "error", ".trellis/tasks", f"有多个任务与 {token!r} 匹配。",
            "消除 task.json 的 id/name/title 冲突。",
            {"matches": [path.relative_to(root).as_posix() for path, _ in matches]},
        ))
        return None, findings
    return matches[0][0], findings


def _validate_context_file(root: Path, task_dir: Path, mode: str) -> list[dict[str, Any]]:
    path = task_dir / f"{mode}.jsonl"
    relative = path.relative_to(root).as_posix()
    if not path.is_file():
        return [_finding(
            "task_context_missing", "error", relative, f"任务缺少 {mode}.jsonl。",
            f"为同一任务生成并策展 {mode}.jsonl。",
        )]
    findings: list[dict[str, Any]] = []
    real_entries = 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [_finding(
            "task_context_unreadable", "error", relative, f"任务上下文不是可读 UTF-8：{exc}",
            "以 UTF-8 修复上下文文件。",
        )]
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            findings.append(_finding(
                "task_context_invalid_json", "error", relative,
                f"第 {line_number} 行不是合法 JSON：{exc.msg}", "修复该 JSONL 行。", {"line": line_number},
            ))
            continue
        if not isinstance(row, dict):
            findings.append(_finding(
                "task_context_invalid_row", "error", relative, f"第 {line_number} 行必须是对象。",
                "将该行改为包含 file 字段的 JSON 对象。", {"line": line_number},
            ))
            continue
        if "_example" in row and "file" not in row:
            continue
        target_value = row.get("file")
        safe = _safe_repository_relative(target_value)
        if safe is None:
            findings.append(_finding(
                "task_context_unsafe_path", "error", relative,
                f"第 {line_number} 行 file 不是安全的仓库相对 POSIX 路径。",
                "使用不含绝对路径、反斜杠或 .. 的仓库相对路径。", {"line": line_number, "file": target_value},
            ))
            continue
        real_entries += 1
        target = _safe_project_path(root, safe)
        if target is None:
            candidate = root.joinpath(*PurePosixPath(safe).parts)
            code = "task_context_target_missing" if not candidate.exists() else "task_context_unsafe_path"
            findings.append(_finding(
                code, "error", safe,
                f"{mode}.jsonl 引用的文件不存在。" if code == "task_context_target_missing" else f"{mode}.jsonl 引用路径经过链接或逃逸项目根目录。",
                "修复引用或补齐权威文件。" if code == "task_context_target_missing" else "改用项目内不经过符号链接或 junction 的权威文件。",
                {"context": relative, "line": line_number},
            ))
        elif not target.is_file():
            findings.append(_finding(
                "task_context_target_missing", "error", safe, f"{mode}.jsonl 引用目标不是文件。",
                "把 file 指向项目内现有权威文件。", {"context": relative, "line": line_number},
            ))
    if real_entries == 0:
        findings.append(_finding(
            "task_context_empty", "error", relative, f"{mode}.jsonl 没有策展后的 file 条目。",
            "策展至少一个真实上下文文件；_example 行不计入。",
        ))
    return findings


_MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^)]+)\)")


def _validate_output_links(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    outputs = root / "outputs"
    if not outputs.is_dir():
        return findings
    root_resolved = root.resolve()
    for markdown in sorted(outputs.rglob("*.md"), key=lambda item: item.as_posix()):
        try:
            text = markdown.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(_finding(
                "markdown_unreadable", "error", markdown.relative_to(root).as_posix(),
                f"生成 Markdown 无法按 UTF-8 读取：{exc}", "修复文件编码或权限。",
            ))
            continue
        for match in _MARKDOWN_LINK_RE.finditer(text):
            raw = match.group(1).strip()
            if raw.startswith("<") and raw.endswith(">"):
                raw = raw[1:-1].strip()
            target_text = unquote(urlsplit(raw).path)
            lowered = raw.casefold()
            if not target_text or raw.startswith("#") or lowered.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            relative_path = markdown.relative_to(root).as_posix()
            if Path(target_text).is_absolute() or re.match(r"^[A-Za-z]:[\\/]", target_text):
                findings.append(_finding(
                    "markdown_absolute_link", "error", relative_path, f"内部链接使用了绝对路径：{raw}",
                    "改为项目内相对链接。", {"link": raw},
                ))
                continue
            resolved = (markdown.parent / target_text).resolve()
            try:
                resolved.relative_to(root_resolved)
            except ValueError:
                findings.append(_finding(
                    "markdown_link_escapes_project", "error", relative_path, f"内部链接逃逸项目根目录：{raw}",
                    "将链接指向项目内已登记文档。", {"link": raw},
                ))
                continue
            if not resolved.exists():
                findings.append(_finding(
                    "markdown_link_missing", "error", relative_path, f"内部相对链接目标不存在：{raw}",
                    "修复链接或生成缺失目标。", {"link": raw},
                ))
    return findings


def _manifest_path(root: Path) -> Path:
    local = root / "pomaster" / "manifests" / "components.lock.yaml"
    if local.is_file():
        return local
    return PACKAGE_ROOT / "manifests" / "components.lock.yaml"


def _load_data(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise ValueError(f"缺少 PyYAML，无法解析 {path}") from exc
        return yaml.safe_load(text)


def _ownership_claims(manifest: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    claims: list[tuple[str, str, str]] = []
    components = manifest.get("components", [])
    if isinstance(components, list):
        for component in components:
            if not isinstance(component, dict):
                continue
            owner = str(component.get("component_id") or "<missing>")
            ownership = component.get("output_ownership", {})
            if not isinstance(ownership, dict):
                continue
            for mode in ("active_roots", "migration_roots", "reserved_roots"):
                roots = ownership.get(mode, [])
                if not isinstance(roots, list):
                    continue
                for raw in roots:
                    safe = _safe_repository_relative(raw)
                    if safe is not None:
                        claims.append((owner, mode.removesuffix("_roots"), safe))
    orchestrator = manifest.get("orchestrator_ownership", {})
    if isinstance(orchestrator, dict):
        roots = orchestrator.get("active_roots", [])
        if isinstance(roots, list):
            for raw in roots:
                safe = _safe_repository_relative(raw)
                if safe is not None:
                    claims.append(("pomaster", "active", safe))
    return claims


def _owners_for_path(relative: str, claims: Sequence[tuple[str, str, str]]) -> list[str]:
    target = tuple(part.casefold() for part in PurePosixPath(relative).parts)
    owners: set[str] = set()
    for owner, _mode, root in claims:
        root_parts = tuple(part.casefold() for part in PurePosixPath(root).parts)
        if target[: len(root_parts)] == root_parts:
            owners.add(owner)
    return sorted(owners)


def _contract_registry_paths(root: Path) -> tuple[set[str], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    paths: set[str] = set()
    schema_root = _schema_root(root)
    index_path = schema_root / "contract-index.json"
    if not index_path.is_file():
        findings.append(_finding(
            "contract_index_missing", "error", _display_path(index_path, root),
            "缺少 contract-index.json，无法核对登记输出。", "恢复并登记 frontend contract index。",
        ))
        return paths, findings
    try:
        index = _load_json_object(index_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        findings.append(_finding(
            "contract_index_invalid", "error", _display_path(index_path, root),
            f"contract-index.json 无法解析：{exc}", "修复 contract index。",
        ))
        return paths, findings
    for key in ("machine_source_paths",):
        rows = index.get(key, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict):
                safe = _safe_repository_relative(row.get("path"))
                if safe is not None:
                    paths.add(safe)
    for key in ("compiled_paths", "directory_paths"):
        rows = index.get(key, [])
        if not isinstance(rows, list):
            continue
        for raw in rows:
            safe = _safe_repository_relative(raw)
            if safe is not None:
                paths.add(safe)
    return paths, findings


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve(strict=False).relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _resolve_writer_expression(node: ast.AST, constants: Mapping[str, str]) -> tuple[str | None, bool]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.replace("\\", "/"), False
    if isinstance(node, ast.Name):
        if node.id in constants:
            return constants[node.id], False
        return None, True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"Path", "PurePosixPath"}:
        if node.args:
            return _resolve_writer_expression(node.args[0], constants)
        return None, True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, left_dynamic = _resolve_writer_expression(node.left, constants)
        right, right_dynamic = _resolve_writer_expression(node.right, constants)
        if left and right:
            if right.startswith(("outputs/", ".trellis/spec/guides/")):
                return right, right_dynamic
            return f"{left.rstrip('/')}/{right.lstrip('/')}", left_dynamic or right_dynamic
        if right and right.startswith(("outputs/", ".trellis/spec/guides/")):
            return right, right_dynamic
        return left or right, True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath":
        base, dynamic = _resolve_writer_expression(node.func.value, constants)
        values: list[str] = []
        for argument in node.args:
            value, item_dynamic = _resolve_writer_expression(argument, constants)
            dynamic = dynamic or item_dynamic
            if value:
                values.append(value)
        if base and values:
            return "/".join([base.rstrip("/"), *(value.strip("/") for value in values)]), dynamic
        return base or ("/".join(values) if values else None), True
    return None, True


def _normalize_detected_output(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.replace("\\", "/")
    for prefix in ("outputs/", ".trellis/spec/guides/"):
        index = normalized.find(prefix)
        if index >= 0:
            candidate = normalized[index:]
            safe = _safe_repository_relative(candidate)
            return safe
    return None


def _writer_targets(root: Path) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    local = root / "pomaster"
    pomaster_root = local if local.is_dir() else PACKAGE_ROOT
    if not pomaster_root.is_dir():
        return set(), set()
    concrete: set[tuple[str, str]] = set()
    dynamic: set[tuple[str, str]] = set()
    write_methods = {"write_text", "write_bytes", "mkdir"}
    for path in sorted(pomaster_root.rglob("*.py"), key=lambda item: item.as_posix()):
        if any(part in {"tests", "legacy", "__pycache__"} for part in path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        constants: dict[str, str] = {}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value_node = node.value
            value, is_dynamic = _resolve_writer_expression(value_node, constants)
            normalized = _normalize_detected_output(value)
            if is_dynamic or normalized is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = normalized
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target_node: ast.AST | None = None
            if isinstance(node.func, ast.Attribute) and node.func.attr in write_methods:
                target_node = node.func.value
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {"replace", "rename"}:
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "os" and len(node.args) >= 2:
                    target_node = node.args[1]
                elif node.args:
                    target_node = node.args[0]
            elif isinstance(node.func, ast.Name) and node.func.id == "open" and node.args:
                mode = "r"
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    mode = str(node.args[1].value)
                for keyword in node.keywords:
                    if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                        mode = str(keyword.value.value)
                if any(flag in mode for flag in "wax+"):
                    target_node = node.args[0]
            if target_node is None:
                continue
            value, is_dynamic = _resolve_writer_expression(target_node, constants)
            normalized = _normalize_detected_output(value)
            if normalized is None:
                continue
            try:
                display_path = path.relative_to(root).as_posix()
            except ValueError:
                display_path = f"pomaster/{path.relative_to(PACKAGE_ROOT).as_posix()}"
            location = f"{display_path}:{getattr(node, 'lineno', 0)}"
            (dynamic if is_dynamic else concrete).add((normalized, location))
    return concrete, dynamic


def _validate_output_ownership_governance(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    manifest_path = _manifest_path(root)
    if not manifest_path.is_file():
        return [_finding(
            "ownership_manifest_missing", "error", "pomaster/manifests/components.lock.yaml",
            "缺少 components.lock.yaml，无法证明生成输出所有权。", "恢复 output ownership 权威清单。",
        )]
    try:
        module = _load_module(
            "_pomaster_code_check_output_ownership",
            PACKAGE_ROOT / "scripts" / "validate_output_ownership.py",
        )
        manifest = module.load_manifest(manifest_path)
        validation_errors = module.validate_ownership(manifest)
    except (ImportError, OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        return [_finding(
            "ownership_manifest_invalid", "error", manifest_path.relative_to(root).as_posix(),
            f"Output ownership 清单无法校验：{exc}", "修复 components.lock.yaml。",
        )]
    for error in validation_errors:
        findings.append(_finding(
            "ownership_manifest_invalid", "error", manifest_path.relative_to(root).as_posix(),
            f"Output ownership 清单无效：{error}", "消除 owner 缺失、重叠或不安全路径。",
        ))
    claims = _ownership_claims(manifest)
    registered, registry_findings = _contract_registry_paths(root)
    findings.extend(registry_findings)
    try:
        index_module = _load_module("_pomaster_code_check_index_paths", PACKAGE_ROOT / "scripts" / "compile_indexes.py")
        registered.update(str(value) for value in index_module.OUTPUT_PATHS.values())
    except (ImportError, OSError, ValueError, TypeError):
        registered.update(_expected_index_paths())
    concrete_writers, dynamic_writers = _writer_targets(root)
    registered.update(path for path, _location in concrete_writers)
    for relative in sorted(registered):
        owners = _owners_for_path(relative, claims)
        if not owners:
            findings.append(_finding(
                "output_owner_missing", "error", relative, "登记或检测到的生成输出没有 owner。",
                "在 components.lock.yaml 中登记唯一 output owner。",
            ))
        elif len(owners) > 1:
            findings.append(_finding(
                "output_owner_ambiguous", "error", relative, "生成输出同时匹配多个 owner。",
                "收窄 output ownership roots，确保唯一所有权。", {"owners": owners},
            ))
    for relative, location in sorted(dynamic_writers):
        owners = _owners_for_path(relative, claims)
        if not owners:
            findings.append(_finding(
                "dynamic_writer_owner_review", "review", location,
                f"动态 writer 目标只能解析到 {relative!r}，无法证明 owner。",
                "把 writer 目标登记为稳定路径，或补充可静态验证的 owner 映射。", {"partial_path": relative},
            ))
    return findings


def _expected_index_paths() -> set[str]:
    return {
        "outputs/INDEX.md",
        "outputs/INDEX-LIFECYCLE.md",
        "outputs/INDEX-ROLE.md",
        "outputs/INDEX-ARTIFACT.md",
        "outputs/INDEX-GATE.md",
        "outputs/INDEX-TRACEABILITY.md",
        "outputs/INDEX-TASK-CONTEXT.md",
        "outputs/INDEX-CURRENT-STATE.md",
        "outputs/INDEX-EXCEPTION.md",
        "outputs/TASK-CONTEXT-MANIFEST.yaml",
    }


def _canonical_task_id(task_dir: Path | None, fallback: str) -> str:
    if task_dir is None:
        return fallback
    try:
        value = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return fallback
    if isinstance(value, dict):
        return str(value.get("id") or value.get("name") or value.get("title") or fallback)
    return fallback


def _validate_index_governance(root: Path, task_id: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    expected = _expected_index_paths()
    outputs = root / "outputs"
    actual = set()
    if outputs.is_dir():
        actual.update(path.relative_to(root).as_posix() for path in outputs.glob("INDEX*.md") if path.is_file())
        manifest = outputs / "TASK-CONTEXT-MANIFEST.yaml"
        if manifest.is_file():
            actual.add(manifest.relative_to(root).as_posix())
    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)
    if missing:
        findings.append(_finding(
            "index_output_missing", "error", "outputs", "缺少登记的统一索引输出。",
            "运行权威 index compiler 生成缺失索引。", {"paths": missing, "expected_count": len(expected), "actual_count": len(actual)},
        ))
    if unexpected:
        findings.append(_finding(
            "index_output_unexpected", "error", "outputs", "发现机器契约未登记的统一索引输出。",
            "移除遗留索引或更新单一权威契约。", {"paths": unexpected},
        ))
    if missing:
        return findings
    manifest_path = root / "outputs" / "TASK-CONTEXT-MANIFEST.yaml"
    try:
        manifest_value = _load_data(manifest_path)
        generated_at = manifest_value.get("generated_at") if isinstance(manifest_value, dict) else None
        if not isinstance(generated_at, str) or not generated_at:
            raise ValueError("TASK-CONTEXT-MANIFEST.yaml 缺少 generated_at")
        module = _load_module("_pomaster_code_check_indexes", PACKAGE_ROOT / "scripts" / "compile_indexes.py")
        payloads = module.IndexCompiler(root, task_id=task_id).compile_all(generated_at=generated_at)
    except (ImportError, OSError, UnicodeDecodeError, ValueError, TypeError, KeyError) as exc:
        findings.append(_finding(
            "index_freshness_unavailable", "review", "outputs/TASK-CONTEXT-MANIFEST.yaml",
            f"无法在内存中重编译索引以比较新鲜度：{exc}",
            "修复 compiler 输入后重新执行只读新鲜度比较。",
        ))
        return findings
    stale: list[str] = []
    for relative in sorted(expected):
        expected_bytes = payloads.get(relative)
        path = root.joinpath(*PurePosixPath(relative).parts)
        if expected_bytes is None or path.read_bytes() != expected_bytes:
            stale.append(relative)
    if stale:
        findings.append(_finding(
            "index_output_stale", "error", "outputs", "统一索引与当前权威输入的内存重编译结果不一致。",
            "显式运行 index compiler 更新索引；治理检查本身不会写文件。", {"paths": stale},
        ))
    return findings


def _pattern_candidates(root: Path, pattern: str) -> list[Path]:
    glob_pattern = re.sub(r"<[^/<>]+>", "*", pattern)
    try:
        return sorted((path for path in root.glob(glob_pattern) if path.is_file()), key=lambda item: item.as_posix())
    except (OSError, ValueError):
        return []


def _validate_schema_coverage(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    schema_root = _schema_root(root)
    index_path = schema_root / "contract-index.json"
    contracts_path = schema_root / "document-contracts.json"
    if not index_path.is_file() or not contracts_path.is_file():
        findings.append(_finding(
            "schema_contract_registry_missing", "error", _display_path(schema_root, root),
            "Schema 存在性、登记和执行覆盖无法同时证明。", "恢复 contract-index 与 document-contracts。",
        ))
        return findings
    try:
        index = _load_json_object(index_path)
        contracts = _load_json_object(contracts_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        findings.append(_finding(
            "schema_contract_registry_invalid", "error", _display_path(schema_root, root),
            f"Schema 契约登记无法解析：{exc}", "修复 JSON 契约。",
        ))
        return findings
    document_types_value = contracts.get("document_types", {})
    document_types = set(document_types_value) if isinstance(document_types_value, dict) else set()
    rows = index.get("machine_source_paths", [])
    if not isinstance(rows, list):
        rows = []
    mappings: list[tuple[str, str]] = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("path"), str) and isinstance(row.get("document_type"), str):
            mappings.append((row["path"], row["document_type"]))
    paths = [path for path, _document_type in mappings]
    duplicates = sorted({path for path in paths if paths.count(path) > 1})
    if duplicates:
        findings.append(_finding(
            "contract_index_duplicate_path", "error", _display_path(index_path, root),
            "contract-index 存在重复 machine source path。", "为每个机器路径保留唯一映射。", {"paths": duplicates},
        ))
    unknown = sorted({document_type for _path, document_type in mappings if document_type not in document_types})
    if unknown:
        findings.append(_finding(
            "contract_index_unknown_document_type", "error", _display_path(index_path, root),
            "contract-index 引用了 document-contracts 未登记的类型。", "补齐契约或修复错误映射。", {"document_types": unknown},
        ))
    indexed_types = {document_type for _path, document_type in mappings}
    unindexed = sorted(document_types - indexed_types)
    if unindexed:
        findings.append(_finding(
            "schema_contract_unindexed", "error", _display_path(contracts_path, root),
            "document-contracts 中的类型没有 machine source 路径。", "在 contract-index 中登记唯一机器路径。", {"document_types": unindexed},
        ))
    reached_types = {
        document_type
        for pattern, document_type in mappings
        if document_type in document_types and _pattern_candidates(root, pattern)
    }
    unexecuted = sorted((document_types & indexed_types) - reached_types)
    if unexecuted:
        findings.append(_finding(
            "schema_validation_not_executed", "review", _display_path(contracts_path, root),
            "Schema/文档契约已登记，但当前项目没有实际文档到达 validator。",
            "提供真实文档并通过 frontend-delivery adapter 执行验证。",
            {"document_types": unexecuted, "registered_count": len(document_types), "executed_count": len(reached_types)},
        ))
    bundle_name = index.get("schema_bundle")
    schema_files = sorted(schema_root.glob("*.schema.json"), key=lambda item: item.name)
    for schema_path in schema_files:
        if schema_path.name != bundle_name:
            findings.append(_finding(
                "schema_file_unregistered", "review", _display_path(schema_path, root),
                "Schema 文件存在，但 contract-index 没有把它登记为执行 bundle。",
                "登记 validator adapter，或说明该 Schema 的独立执行入口。",
            ))
    bundle_path = schema_root / str(bundle_name) if isinstance(bundle_name, str) else None
    if bundle_path is None or not bundle_path.is_file():
        findings.append(_finding(
            "schema_bundle_missing", "error", _display_path(index_path, root),
            "contract-index 指向的 schema bundle 不存在。", "恢复 bundle 或修复 schema_bundle 路径。",
        ))
    return findings


def _managed_spec_finding(
    code: str,
    severity: str,
    root: Path,
    path: Path,
    message: str,
    evidence: Any = None,
) -> dict[str, Any]:
    return _finding(
        code,
        severity,
        _display_path(path, root),
        message,
        "由对应 hard-spec provider 修复目录结构，再通过 governance sync 显式更新；本检查不会改写文件。",
        evidence,
    )


def _seeded_managed_spec_root(root: Path, lane: str) -> Path | None:
    """Return the lane's spec directory when the provider protocol set is seeded.

    Writable-spec model: there is no `.pomaster-baseline.json` state to trust, so
    the presence of the seeded `index.md` is what opts a lane into the provider
    catalog / fixed-H2 / normative-duplicate checks. Project-added files in the
    same directory are ignored by those checks.
    """
    managed_root = _safe_project_path(root, f".trellis/spec/{lane}")
    if managed_root is None or not managed_root.is_dir():
        return None
    if not (managed_root / "index.md").is_file():
        return None
    return managed_root


def _normative_duplicate_findings(root: Path, protocol: Path) -> list[dict[str, Any]]:
    try:
        lines = protocol.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    section = ""
    occurrences: dict[str, list[int]] = {}
    for line_number, line in enumerate(lines, 1):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section not in {"MUST", "MUST NOT", "SHOULD"}:
            continue
        match = re.match(r"^\s*[-*+]\s+(.+?)\s*$", line)
        if match is None:
            continue
        normalized = re.sub(r"\s+", " ", match.group(1)).strip()
        if normalized:
            occurrences.setdefault(normalized, []).append(line_number)
    findings: list[dict[str, Any]] = []
    for normalized, line_numbers in sorted(occurrences.items(), key=lambda item: item[1][0]):
        if len(line_numbers) < 2:
            continue
        findings.append(_managed_spec_finding(
            "managed_spec_duplicate_normative_text",
            "review",
            root,
            protocol,
            "同一 managed protocol 内出现 exact-normalized normative bullet 重复。",
            {
                "lines": line_numbers,
                "normalized_sha256": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
            },
        ))
    return findings


def _validate_frontend_managed_spec(root: Path, managed_root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    index_path = managed_root / "index.md"
    try:
        provider = _load_module(
            "_pomaster_code_check_frontend_provider",
            PACKAGE_ROOT / "components" / "frontend-hard-spec" / "scripts" / "inject.py",
        )
        index_text = index_path.read_text(encoding="utf-8")
        docmap = provider.parse_protocol_map(index_text)
        provider.parse_universal_index(index_text)
    except (ImportError, OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        return [_managed_spec_finding(
            "managed_spec_catalog_invalid",
            "error",
            root,
            index_path,
            "frontend managed spec 的 index/catalog 无法按 provider 契约解析。",
            {"lane": "frontend", "reason": type(exc).__name__},
        )]

    expected_names = {str(metadata["filename"]) for metadata in docmap.values()}
    # Writable-spec model: the project may add its own spec files next to the
    # seeded provider protocols. Only files matching the provider protocol
    # filename pattern participate in the index<->file mapping check; anything
    # else is a project-owned file and is ignored here.
    actual_paths = {
        path.name: path
        for path in managed_root.glob("*.md")
        if path.is_file()
        and path.name != "index.md"
        and (
            path.name in expected_names
            or provider.PROTOCOL_FILE_RE.fullmatch(path.name) is not None
        )
    }
    missing = sorted(expected_names - set(actual_paths))
    orphaned = sorted(set(actual_paths) - expected_names)
    identity_mismatches: list[str] = []
    for semantic_id, metadata in docmap.items():
        filename = str(metadata["filename"])
        match = provider.PROTOCOL_FILE_RE.fullmatch(filename)
        if match is None:
            identity_mismatches.append(filename)
            continue
        if str(metadata["number"]) != match.group("number"):
            identity_mismatches.append(filename)
    if missing or orphaned or identity_mismatches:
        findings.append(_managed_spec_finding(
            "managed_spec_catalog_invalid",
            "error",
            root,
            index_path,
            "frontend managed spec 的 index 与协议文件/编号不是双向唯一映射。",
            {
                "missing": missing,
                "orphaned": orphaned,
                "identity_mismatches": sorted(identity_mismatches),
            },
        ))
    for filename in sorted(expected_names & set(actual_paths)):
        protocol = actual_paths[filename]
        try:
            text = protocol.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(_managed_spec_finding(
                "managed_spec_structure_invalid",
                "error",
                root,
                protocol,
                "frontend managed protocol 不是可读 UTF-8。",
                {"reason": type(exc).__name__},
            ))
            continue
        sections = [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]
        if sections != list(provider.REQUIRED_SECTIONS):
            section_payload = "\n".join(sections).encode("utf-8")
            findings.append(_managed_spec_finding(
                "managed_spec_structure_invalid",
                "error",
                root,
                protocol,
                "frontend managed protocol 的固定 H2 章节缺失或顺序错误。",
                {
                    "section_count": len(sections),
                    "sections_sha256": hashlib.sha256(section_payload).hexdigest(),
                },
            ))
        findings.extend(_normative_duplicate_findings(root, protocol))
    return findings


def _validate_backend_managed_spec(root: Path, managed_root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    index_path = managed_root / "index.md"
    try:
        provider = _load_module(
            "_pomaster_code_check_backend_provider",
            PACKAGE_ROOT / "components" / "backend-hard-spec" / "scripts" / "inject.py",
        )
        metadata, index_body = provider._parse_frontmatter(index_path)
        provider._require_metadata_keys(metadata, provider.INDEX_METADATA_KEYS, index_path)
        if provider._string(metadata, "id", index_path) != "backend:index":
            raise provider.ProviderError("index id mismatch")
        if provider._string(metadata, "injection_mode", index_path) != "always":
            raise provider.ProviderError("index injection mode mismatch")
        if provider._list(metadata, "stages", index_path) != provider.STAGES:
            raise provider.ProviderError("index stages mismatch")
        rows = provider._parse_index_rows(index_body)
        provider._parse_baseline(index_body)
    except (ImportError, OSError, UnicodeDecodeError, ValueError, RuntimeError, TypeError) as exc:
        return [_managed_spec_finding(
            "managed_spec_catalog_invalid",
            "error",
            root,
            index_path,
            "backend managed spec 的 index/catalog 无法按 provider 契约解析。",
            {"lane": "backend", "reason": type(exc).__name__},
        )]

    # Writable-spec model: only files matching the provider protocol filename
    # pattern are parsed as provider protocols. Project-added spec files living
    # in the same directory are ignored by this check.
    actual_paths = {
        path.name: path
        for path in managed_root.glob("*.md")
        if path.is_file()
        and path.name != "index.md"
        and provider.PROTOCOL_FILE_RE.fullmatch(path.name) is not None
    }
    protocols: dict[str, Any] = {}
    structure_errors: list[str] = []
    for filename, protocol_path in sorted(actual_paths.items()):
        try:
            protocol = provider._parse_protocol(protocol_path)
        except (OSError, UnicodeDecodeError, ValueError, RuntimeError, TypeError):
            structure_errors.append(filename)
            continue
        if protocol.semantic_id in protocols:
            structure_errors.append(filename)
            continue
        protocols[protocol.semantic_id] = protocol
        findings.extend(_normative_duplicate_findings(root, protocol_path))
    if structure_errors:
        findings.append(_managed_spec_finding(
            "managed_spec_structure_invalid",
            "error",
            root,
            managed_root,
            "backend managed protocol 的文件名、语义 ID、frontmatter 或固定 H2 结构无效。",
            {"files": sorted(structure_errors)},
        ))

    by_number = {protocol.number: protocol for protocol in protocols.values()}
    duplicate_row_ids = sorted({
        row["id"] for row in rows.values()
        if sum(other["id"] == row["id"] for other in rows.values()) > 1
    })
    duplicate_row_files = sorted({
        row["filename"] for row in rows.values()
        if sum(other["filename"] == row["filename"] for other in rows.values()) > 1
    })
    mismatched_rows: list[str] = []
    for number in sorted(set(rows) & set(by_number), key=int):
        protocol = by_number[number]
        expected = {
            "id": protocol.semantic_id,
            "filename": protocol.filename,
            "criticality": protocol.criticality,
            "injection_mode": protocol.injection_mode,
            "stages": ",".join(protocol.stages),
            "triggers": ",".join(protocol.triggers) if protocol.triggers else "-",
        }
        if rows[number] != expected:
            mismatched_rows.append(number)
    missing_numbers = sorted(set(rows) - set(by_number), key=int)
    orphaned_numbers = sorted(set(by_number) - set(rows), key=int)
    if duplicate_row_ids or duplicate_row_files or mismatched_rows or missing_numbers or orphaned_numbers:
        findings.append(_managed_spec_finding(
            "managed_spec_catalog_invalid",
            "error",
            root,
            index_path,
            "backend managed spec 的 index 与协议文件/身份不是双向唯一映射。",
            {
                "duplicate_ids": duplicate_row_ids,
                "duplicate_files": duplicate_row_files,
                "mismatched_numbers": mismatched_rows,
                "missing_numbers": missing_numbers,
                "orphaned_numbers": orphaned_numbers,
            },
        ))
    return findings


def _validate_managed_specs(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for lane in MANAGED_SPEC_PROVIDERS:
        managed_root = _seeded_managed_spec_root(root, lane)
        if managed_root is None:
            continue
        if lane == "frontend":
            findings.extend(_validate_frontend_managed_spec(root, managed_root))
        else:
            findings.extend(_validate_backend_managed_spec(root, managed_root))
    return findings


def _structured_authority_document(path: Path) -> Any:
    try:
        if path.suffix.casefold() in {".json", ".yaml", ".yml"}:
            return _load_data(path)
        text = path.read_text(encoding="utf-8")
    except Exception:
        # Unrelated malformed structured documents are governed by their own
        # validators.  Authority validation only acts on successfully parsed,
        # explicit keys and must not guess from raw text.
        return None
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    try:
        import yaml  # type: ignore
    except ImportError:
        return None
    try:
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == "---")
        return yaml.safe_load("\n".join(lines[1:end]))
    except (StopIteration, yaml.YAMLError):
        return None


def _iter_authority_documents(root: Path) -> Iterable[Path]:
    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        directories[:] = sorted(
            name for name in directories
            if name not in AUTHORITY_SCAN_EXCLUDED_DIRS
            and not _is_link_like(current_path / name)
        )
        for filename in sorted(filenames):
            path = current_path / filename
            if path.suffix.casefold() in AUTHORITY_SCAN_SUFFIXES and not _is_link_like(path):
                yield path


def _walk_explicit_authorities(
    value: Any,
    location: str = "$",
    seen: set[int] | None = None,
) -> Iterable[tuple[str, Any, str]]:
    if seen is None:
        seen = set()
    if isinstance(value, (dict, list)):
        identity = id(value)
        if identity in seen:
            return
        seen.add(identity)
    if isinstance(value, dict):
        for key, child in value.items():
            child_location = f"{location}.{key}"
            if key in EXPLICIT_AUTHORITY_KEYS:
                yield key, child, child_location
            yield from _walk_explicit_authorities(child, child_location, seen)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_explicit_authorities(child, f"{location}[{index}]", seen)


def _authority_items(value: Any) -> list[Mapping[str, Any]] | None:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return value
    return None


def _authority_source_digest(source_type: str, item: Mapping[str, Any]) -> str:
    source_fields = {
        key: item.get(key)
        for key in (
            "path", "ref", "reference", "uri", "url", "repository", "source",
            "generator", "generator_ref", "generated_by", "command",
        )
        if item.get(key) is not None
    }
    payload = json.dumps(
        {"type": source_type, "source": source_fields},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _authority_invalid(
    root: Path,
    document: Path,
    field: str,
    reason: str,
    *,
    item_index: int | None = None,
    source_type: Any = None,
) -> dict[str, Any]:
    safe_source_type = source_type if source_type in AUTHORITY_SOURCE_TYPES else None
    return _finding(
        "authority_ref_invalid",
        "error",
        _display_path(document, root),
        "显式 authority 引用缺少受支持的类型、owner 或来源信息，或使用了不安全路径。",
        "将引用声明为 typed local/external/generated/not_packaged 结构；本检查不会猜测正文路径。",
        {
            "field": field,
            "item_index": item_index,
            "declared_type": safe_source_type,
            "reason": reason,
        },
    )


def _validate_authority_refs(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    active_sources: dict[str, list[dict[str, str]]] = {}
    for document in _iter_authority_documents(root):
        value = _structured_authority_document(document)
        if value is None:
            continue
        for key, raw, field in _walk_explicit_authorities(value):
            items = _authority_items(raw)
            if items is None:
                findings.append(_authority_invalid(root, document, field, "value_must_be_object_or_non_empty_object_list"))
                continue
            for item_index, item in enumerate(items):
                declared_type = item.get("type", item.get("source_type", item.get("kind")))
                if not isinstance(declared_type, str):
                    findings.append(_authority_invalid(
                        root, document, field, "type_required", item_index=item_index,
                    ))
                    continue
                source_type = declared_type.strip().casefold().replace("-", "_")
                if source_type not in AUTHORITY_SOURCE_TYPES:
                    findings.append(_authority_invalid(
                        root, document, field, "unsupported_type", item_index=item_index,
                        source_type=source_type,
                    ))
                    continue
                owner = item.get("owner")
                if source_type != "local" and (not isinstance(owner, str) or not owner.strip()):
                    findings.append(_authority_invalid(
                        root, document, field, "owner_required", item_index=item_index,
                        source_type=source_type,
                    ))
                    continue
                if source_type == "local":
                    reference = next((item.get(name) for name in ("path", "ref", "reference") if item.get(name) is not None), None)
                    safe = _safe_repository_relative(reference)
                    if safe is None:
                        findings.append(_authority_invalid(
                            root, document, field, "safe_project_relative_path_required",
                            item_index=item_index, source_type=source_type,
                        ))
                        continue
                    target = _safe_project_path(root, safe)
                    if target is None:
                        candidate = root.joinpath(*PurePosixPath(safe).parts)
                        if _has_link_like_ancestor(root, safe):
                            findings.append(_authority_invalid(
                                root, document, field, "link_like_or_escaping_path",
                                item_index=item_index, source_type=source_type,
                            ))
                        elif not candidate.exists():
                            findings.append(_finding(
                                "authority_ref_missing",
                                "error",
                                _display_path(document, root),
                                "显式 local authority 引用的项目内目标不存在。",
                                "修复仓库相对路径或补齐权威源；本检查不会创建目标。",
                                {"field": field, "item_index": item_index, "reference_sha256": hashlib.sha256(safe.encode("utf-8")).hexdigest()},
                            ))
                        else:
                            findings.append(_authority_invalid(
                                root, document, field, "link_like_or_escaping_path",
                                item_index=item_index, source_type=source_type,
                            ))
                        continue
                elif source_type == "external":
                    if not any(isinstance(item.get(name), str) and item.get(name).strip() for name in ("uri", "url", "repository", "reference", "source")):
                        findings.append(_authority_invalid(
                            root, document, field, "external_source_required",
                            item_index=item_index, source_type=source_type,
                        ))
                        continue
                elif source_type == "generated":
                    if not any(isinstance(item.get(name), str) and item.get(name).strip() for name in ("generator", "generator_ref", "generated_by", "command")):
                        findings.append(_authority_invalid(
                            root, document, field, "generator_provenance_required",
                            item_index=item_index, source_type=source_type,
                        ))
                        continue
                elif not any(isinstance(item.get(name), str) and item.get(name).strip() for name in ("repository", "reference", "source", "uri", "url")):
                    findings.append(_authority_invalid(
                        root, document, field, "not_packaged_source_required",
                        item_index=item_index, source_type=source_type,
                    ))
                    continue

                identity = next((item.get(name) for name in ("identity", "authority_id", "id") if item.get(name) is not None), None)
                active = item.get("active", True)
                if not isinstance(active, bool):
                    findings.append(_authority_invalid(
                        root, document, field, "active_must_be_boolean",
                        item_index=item_index, source_type=source_type,
                    ))
                    continue
                status = item.get("status", item.get("state"))
                if isinstance(status, str) and status.casefold() in {"inactive", "superseded", "archived", "deprecated"}:
                    active = False
                if active and isinstance(identity, str) and identity.strip():
                    active_sources.setdefault(identity.strip(), []).append({
                        "path": _display_path(document, root),
                        "field": field,
                        "source_sha256": _authority_source_digest(source_type, item),
                    })
    for identity, entries in sorted(active_sources.items()):
        if len({entry["source_sha256"] for entry in entries}) < 2:
            continue
        findings.append(_finding(
            "authority_ref_conflict",
            "error",
            entries[0]["path"],
            "同一 authority identity 声明了多个不同的 active source。",
            "保留一个 active authority，或显式将被替代来源标记为 inactive/superseded。",
            {
                "identity_sha256": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                "sources": entries,
            },
        ))
    return findings


def _document_governance_adapter(context: CheckContext, spec: CheckSpec, runner: Runner) -> AdapterResult:
    del spec, runner
    task_dir, findings = _resolve_task(context.project_root, context.task_id)
    if task_dir is not None:
        findings.extend(_validate_context_file(context.project_root, task_dir, "implement"))
        findings.extend(_validate_context_file(context.project_root, task_dir, "check"))
    findings.extend(_validate_output_ownership_governance(context.project_root))
    findings.extend(
        _validate_index_governance(
            context.project_root,
            _canonical_task_id(task_dir, context.task_id),
        )
    )
    findings.extend(_validate_output_links(context.project_root))
    findings.extend(_validate_schema_coverage(context.project_root))
    findings.extend(_validate_managed_specs(context.project_root))
    findings.extend(_validate_authority_refs(context.project_root))
    error_count = sum(item["severity"] == "error" for item in findings)
    review_count = sum(item["severity"] == "review" for item in findings)
    details = {"findings": findings, "error_count": error_count, "review_count": review_count}
    if error_count:
        return AdapterResult("failed", "文档治理发现可确定的契约违规。", details)
    if review_count:
        return AdapterResult("needs_review", "文档治理存在需要人工复核的覆盖缺口。", details)
    return AdapterResult("passed", "任务上下文、文档结构与 authority 引用检查通过。", details)


def _registry(context: CheckContext) -> tuple[CheckSpec, ...]:
    root = context.project_root
    replay_script = (
        PACKAGE_ROOT
        / "components"
        / "what-tester-should-do"
        / "skills"
        / "replay-against-spec"
        / "scripts"
        / "replay.py"
    )
    replay_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", context.task_id).strip("-.") or "task"
    replay_command = (
        sys.executable,
        str(replay_script),
        "--project-root",
        str(root),
        "--output-dir",
        str(root / "outputs" / "skill-invocations" / f"{replay_slug}-replay-against-spec"),
        "--task-id",
        context.task_id,
        "--review-range",
        context.review_range,
    )
    project_commands = {
        "project-lint": _script_command(root, ("lint",)),
        "project-typecheck": _script_command(root, ("typecheck", "type-check", "check:types")),
        "project-unit": _script_command(root, ("test:unit", "unit", "test")),
        "project-build": _script_command(root, ("build",)),
    }
    return (
        CheckSpec("spec-intrusion", "spec intrusion", "pomaster", "检查规范目录是否混入会话、日志、秘密或构建事实。", "local_read_only", (".trellis/spec",), (), _trellis_applicability, _audit_spec_adapter),
        CheckSpec("ai-coding-rules", "AI coding rules", "pomaster/frontend", "检查 AI coding 禁止规则。", "local_read_only", ("project sources",), (), _frontend_applicability, _ai_coding_adapter),
        CheckSpec("frontend-delivery", "frontend delivery", "pomaster/frontend", "校验 frontend 机器契约与交付闭环。", "local_read_only", ("frontend outputs",), (), _frontend_applicability, _frontend_delivery_adapter),
        CheckSpec("frontend-anatomy", "frontend anatomy", "pomaster/frontend", "校验 frontend Anatomy 来源与生成字节。", "local_read_only", ("frontend anatomy sources",), (), _frontend_applicability, _frontend_anatomy_adapter),
        CheckSpec("backend-delivery-gates", "backend delivery gates", "pomaster/backend", "评估 Backend B0-B7 delivery gates。", "local_read_only", ("backend outputs",), (), _backend_applicability, _backend_gates_adapter),
        CheckSpec("document-governance", "document governance", "pomaster", "只读校验任务上下文、ownership、索引、链接、Schema、managed spec 与显式 authority 引用。", "local_read_only", ("task id/name/title",), (), _always_applicable, _document_governance_adapter),
        CheckSpec("spec-replay", "spec replay", "pomaster/test", "对代码变更回放适用规范并生成证据。", "local_workspace_effect", (".trellis/spec", "task id", "review range"), replay_command, _trellis_applicability, _spec_replay_adapter),
        CheckSpec("import-boundary", "import boundary", "pomaster/test", "运行项目登记的 import 边界正则初筛。", "local_read_only", ("Node.js", "project quality-gate config"), (), _import_boundary_applicability, _import_boundary_adapter),
        CheckSpec("coverage", "coverage", "project", "读取已有 coverage 结果；不自动生成覆盖率。", "local_read_only", ("existing coverage result",), (), _coverage_applicability, _coverage_adapter),
        CheckSpec("project-lint", "project lint", "project manifest", "运行项目清单登记的 lint 命令。", "local_workspace_effect", ("project manifest script",), project_commands["project-lint"], _project_command_detector, _project_command_adapter),
        CheckSpec("project-typecheck", "project typecheck", "project manifest", "运行项目清单登记的 typecheck 命令。", "local_workspace_effect", ("project manifest script",), project_commands["project-typecheck"], _project_command_detector, _project_command_adapter),
        CheckSpec("project-unit", "project unit", "project manifest", "运行项目清单登记的 unit 命令。", "local_workspace_effect", ("project manifest script",), project_commands["project-unit"], _project_command_detector, _project_command_adapter),
        CheckSpec("project-build", "project build", "project manifest", "运行项目清单登记的 build 命令。", "local_workspace_effect", ("project manifest script",), project_commands["project-build"], _project_command_detector, _project_command_adapter),
        CheckSpec("smoke", "SMOKE", "environment/manual", "在目标环境执行 SMOKE 验证。", "external_read", ("explicit environment scope",), (), _manual_applicability, None),
        CheckSpec("business", "BUSINESS", "environment/manual", "使用已授权业务数据执行 BUSINESS 验收。", "external_read", ("explicit environment and data scope",), (), _manual_applicability, None),
        CheckSpec("performance", "PERFORMANCE", "environment/manual", "执行 PERFORMANCE 性能工程验证（浏览器运行/网络加载/代码体积/运行时/交互体验/资源生命周期/大数据）。", "external_write", ("explicit environment scope and change authority",), (), _manual_applicability, None),
        CheckSpec("security", "SECURITY", "environment/manual", "执行 SECURITY 前端安全验证（XSS/CSRF/注入/敏感信息/依赖漏洞/鉴权边界）。", "external_write", ("explicit environment scope and change authority",), (), _manual_applicability, None),
        CheckSpec("compatibility", "COMPATIBILITY", "environment/manual", "执行 COMPATIBILITY 兼容性验证（浏览器/设备/分辨率矩阵、polyfill、降级）。", "external_read", ("explicit environment scope",), (), _manual_applicability, None),
        CheckSpec("nf", "NF", "environment/manual", "执行可访问性、可用性、失败恢复等剩余 NF 验证（性能/安全/兼容性已拆分为独立维度）。", "external_write", ("explicit environment scope and change authority",), (), _manual_applicability, None),
    )


def _normalize_selected(selected_ids: Sequence[str]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for raw in selected_ids:
        for item in str(raw).split(","):
            item = item.strip()
            if item and item not in seen:
                seen.add(item)
                values.append(item)
    return values


def _discover(context: CheckContext, registry: Sequence[CheckSpec]) -> dict[str, Applicability]:
    discovered: dict[str, Applicability] = {}
    for spec in registry:
        try:
            discovered[spec.id] = spec.detector(context, spec)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            discovered[spec.id] = _unknown(f"只读适用性探测失败：{exc}")
    return discovered


def _row(spec: CheckSpec, applicability: Applicability, status: str) -> dict[str, Any]:
    return {
        "id": spec.id,
        "family": spec.family,
        "provider": spec.provider,
        "description": spec.description,
        "side_effect": spec.side_effect,
        "prerequisites": list(spec.prerequisites),
        "command_preview": list(spec.command_preview),
        "applicability": applicability.state,
        "applicability_reason": applicability.reason,
        "recommended": applicability.recommended,
        "status": status,
    }


def _execute_one(
    context: CheckContext,
    spec: CheckSpec,
    applicability: Applicability,
    allow_local_write: bool,
    runner: Runner,
) -> AdapterResult:
    if spec.side_effect in {"external_read", "external_write"}:
        return AdapterResult(
            "blocked",
            "MVP 不访问外部环境；需要另行确认环境、数据和操作范围。",
            {"scope_confirmation_required": True, "side_effect": spec.side_effect},
        )
    if spec.side_effect == "local_workspace_effect" and not allow_local_write:
        return AdapterResult(
            "blocked",
            "该检查可能写缓存或构建产物；需要 --allow-local-write。",
            {"allow_local_write_required": True},
        )
    if applicability.state == "not_applicable":
        return AdapterResult("unavailable", applicability.reason)
    if spec.adapter is None:
        return AdapterResult("needs_review", "该能力已登记，但当前 MVP 需要人工语义复核或专用执行适配器。")
    try:
        return spec.adapter(context, spec, runner)
    except Exception as exc:  # Adapter boundary: normalize provider failures without hiding registry rows.
        return AdapterResult("unavailable", f"检查适配器不可用：{exc}")


def _safe_output_path(root: Path, output: Path) -> Path:
    root_resolved = root.resolve()
    candidate = output if output.is_absolute() else root_resolved / output
    candidate = Path(os.path.abspath(candidate))
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError("output path must stay inside project_root") from exc
    relative_parts = candidate.relative_to(root_resolved).parts
    current = root_resolved
    for part in relative_parts[:-1]:
        current = current / part
        if _is_link_like(current):
            raise ValueError("output path must not traverse a link-like ancestor")
    if _is_link_like(candidate):
        raise ValueError("output path must not be link-like")
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError("output path must stay inside project_root after link resolution") from exc
    return resolved


def _write_receipt(root: Path, output: Path, result: Mapping[str, Any]) -> None:
    target = _safe_output_path(root, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False
        ) as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            temporary_name = handle.name
        os.replace(temporary_name, target)
    finally:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)


def run_code_check(
    project_root: Path,
    task_id: str,
    review_range: str,
    *,
    selected_ids: Sequence[str] = (),
    confirm: bool = False,
    allow_local_write: bool = False,
    output: Path | None = None,
    runner: Runner = subprocess.run,
) -> dict[str, Any]:
    """Build a transparent check plan or execute an explicitly selected set."""

    root = Path(project_root).resolve()
    if not root.is_dir():
        raise ValueError(f"project_root is not a directory: {root}")
    context = CheckContext(root, str(task_id or ""), str(review_range or ""))
    registry = _registry(context)
    selected_input = _normalize_selected(selected_ids or ())
    known_ids = {spec.id for spec in registry}
    unknown_ids = [check_id for check_id in selected_input if check_id not in known_ids]
    if unknown_ids:
        raise ValueError("unknown check ids: " + ", ".join(unknown_ids))
    selected_set = set(selected_input)
    selected = [spec.id for spec in registry if spec.id in selected_set]
    discovered = _discover(context, registry)
    recommended = [spec.id for spec in registry if discovered[spec.id].recommended]

    execute = bool(confirm and selected)
    phase = "execute" if execute else "plan"
    if execute:
        decision = "executed"
    elif selected and not confirm:
        decision = "awaiting_confirmation"
    else:
        decision = "awaiting_user_selection"

    checks: list[dict[str, Any]] = []
    for spec in registry:
        applicability = discovered[spec.id]
        if not execute:
            row = _row(spec, applicability, "candidate")
        elif spec.id not in selected_set:
            row = _row(spec, applicability, "skipped_by_user")
        else:
            adapter_result = _execute_one(context, spec, applicability, allow_local_write, runner)
            row = _row(spec, applicability, adapter_result.status)
            row["summary"] = adapter_result.summary
            if adapter_result.details is not None:
                row["details"] = dict(adapter_result.details)
        checks.append(row)

    selected_rows = [row for row in checks if row["id"] in selected_set]
    aggregate_ok = execute and all(row["status"] == "passed" for row in selected_rows)
    result: dict[str, Any] = {
        "schema_version": 1,
        "command": "check",
        "phase": phase,
        "decision": decision,
        "ok": aggregate_ok if execute else True,
        "execution_ok": aggregate_ok if execute else False,
        "exit_code": 0 if not execute or aggregate_ok else 1,
        "task_id": context.task_id,
        "review_range": context.review_range,
        "recommended_check_ids": recommended,
        "selected_check_ids": selected,
        "checks": checks,
    }
    if output is not None:
        _write_receipt(root, Path(output), result)
        result["receipt_path"] = _safe_output_path(root, Path(output)).relative_to(root).as_posix()
    return result


__all__ = ["evaluate_spec_replay_report", "run_code_check"]
