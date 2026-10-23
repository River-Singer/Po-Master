#!/usr/bin/env python3
"""从 backend planned 输入编译/刷新 20_verified 脚手架。

只提升占位文件到“带交叉引用的 unverified 脚手架”，绝不替用户断言
verified。默认 dry-run；`--confirm` 才写入。
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend_guide_contract import (
    PLACEHOLDER_RE,
    GuideContractError,
)
from evaluate_backend_gates import (
    BACKEND_INPUT_DIR,
    BACKEND_PLANNED_DIR,
    BACKEND_VERIFIED_DIR,
    _is_effectively_placeholder,
    _read_text,
)
from manage_backend_outputs import (
    OutputPolicyError,
    _is_allowed_relative,
    resolve_project_root,
    safe_output_path,
)


COMPONENT_ROOT = Path(__file__).resolve().parents[1]

VERIFIED_FILES = (
    "00-verification-snapshot.md",
    "01-architecture-implementation-map.md",
    "02-code-anatomy.md",
    "03-api-implementation-map.md",
    "04-database-implementation-map.md",
    "05-runtime-deployment-map.md",
    "06-test-evidence.md",
    "07-drift-register.md",
)

STATUS_RE = re.compile(r"^- 状态：([A-Za-z_-]+)\s*$", re.MULTILINE)


class ScaffoldError(ValueError):
    """编译脚手架时输入或路径不满足安全策略。"""


def _frontmatter_value(text: str, key: str) -> str | None:
    """从 `- key：value` 格式抽取单个值。"""
    matches = re.findall(
        rf"^- {re.escape(key)}[：:]\s*(.+?)\s*$", text, re.MULTILINE
    )
    return matches[0].strip() if len(matches) == 1 else None


def _parse_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """解析 Markdown 表格，返回 (headers, rows) 列表。"""
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith("|"):
            i += 1
            continue
        table_lines: list[str] = []
        while i < len(lines) and lines[i].startswith("|"):
            table_lines.append(lines[i])
            i += 1
        if len(table_lines) < 2:
            continue
        headers = [cell.strip() for cell in table_lines[0].split("|")[1:-1]]
        rows: list[list[str]] = []
        for row_line in table_lines[2:]:
            cells = [cell.strip() for cell in row_line.split("|")[1:-1]]
            if len(cells) == len(headers):
                rows.append(cells)
        tables.append((headers, rows))
    return tables


def _find_table(
    text: str, header_keyword: str
) -> tuple[list[str], list[list[str]]] | None:
    """查找表头包含关键字的表格。"""
    for headers, rows in _parse_tables(text):
        if any(header_keyword in header for header in headers):
            return headers, rows
    return None


def _column_index(headers: list[str], keyword: str) -> int | None:
    for index, header in enumerate(headers):
        if keyword in header:
            return index
    return None


def _is_all_placeholder_row(row: list[str]) -> bool:
    return all(not cell or cell == "待填写" for cell in row)


def _non_placeholder_rows(text: str, header_keyword: str) -> list[list[str]]:
    table = _find_table(text, header_keyword)
    if table is None:
        return []
    _headers, rows = table
    return [row for row in rows if not _is_all_placeholder_row(row)]


def _cell_value(row: list[str], headers: list[str], keyword: str) -> str:
    idx = _column_index(headers, keyword)
    if idx is None or idx >= len(row):
        return "待填写"
    return row[idx] if row[idx] else "待填写"


def _scope_from_planned(root: Path) -> dict[str, str]:
    """从 lifecycle / BP 引用尽量填充 snapshot scope。"""
    lifecycle_path = root / BACKEND_PLANNED_DIR / "00-lifecycle.md"
    bp_path = root / BACKEND_INPUT_DIR / "bp-baseline-reference.md"

    scope: dict[str, str] = {
        "Trellis task": "待填写",
        "review range": "待填写",
        "repository revision": "待填写",
        "BP baseline": "待填写",
    }
    if lifecycle_path.is_file():
        lifecycle_text = _read_text(lifecycle_path)
        task = _frontmatter_value(lifecycle_text, "Trellis task")
        if task and not PLACEHOLDER_RE.search(task):
            scope["Trellis task"] = task
        # P3-8: the plan version is not a repository revision; the revision is
        # a VCS fact the verifier records, never derived from planning text.
    if bp_path.is_file():
        bp_text = _read_text(bp_path)
        baseline = _frontmatter_value(bp_text, "baseline ID/版本")
        if baseline and not PLACEHOLDER_RE.search(baseline):
            scope["BP baseline"] = baseline
    return scope


def _decision_id_from_architecture(text: str) -> str:
    decision_id = _frontmatter_value(text, "决策 ID")
    if decision_id and not PLACEHOLDER_RE.search(decision_id):
        return decision_id
    return "待填写"


def _generate_snapshot(root: Path) -> str:
    scope = _scope_from_planned(root)
    lines = [
        "# 后端验证快照",
        "",
        "- 状态：unverified",
        f"- Trellis task：{scope['Trellis task']}",
        f"- review range：{scope['review range']}",
        f"- repository revision：{scope['repository revision']}",
        f"- BP baseline：{scope['BP baseline']}",
        "- 验证时间：待填写",
        "",
        "## 来源完整性",
        "",
        "| 来源类型 | 项目相对坐标 | 版本/SHA-256 | 验证方法 | 结果 |",
        "|---|---|---|---|---|",
        "| 代码 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "| OpenAPI/契约 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "| Migration | 待填写 | 待填写 | 待填写 | 待填写 |",
        "| 测试 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "| 运行 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
        "## 类型化原始证据",
        "",
        "- evidence_path[repository-code]: 待填写",
        "- evidence_path[migration-schema]: 待填写",
        "- evidence_path[api-contract]: 待填写",
        "- evidence_path[tests]: 待填写",
        "- evidence_path[runtime-deployment]: 待填写",
        "",
        "## 验证范围",
        "",
        "- 已验证：待填写",
        "- 未验证/不适用：待填写",
        "- blocker：待填写",
        "",
    ]
    return "\n".join(lines)


def _generate_architecture_map(root: Path) -> str:
    arch_path = root / BACKEND_PLANNED_DIR / "01-architecture-decision.md"
    decision_id = "待填写"
    if arch_path.is_file():
        decision_id = _decision_id_from_architecture(_read_text(arch_path))

    rows_text = f"| {decision_id} | 待填写 | 待填写 | 待填写 | 待填写 | matched/drifted | 待填写 |"
    deploy_rows: list[str] = []
    if arch_path.is_file():
        for row in _non_placeholder_rows(
            _read_text(arch_path), "部署单元"
        ):
            deploy_rows.append(
                f"| {row[0] if row else '待填写'} | 待填写 | 待填写 | 待填写 | 待填写 | matched/drifted | 待填写 |"
            )
    if deploy_rows:
        rows_text = "\n".join(deploy_rows)

    lines = [
        "# 架构实现核对",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- planned 架构引用：`outputs/backend/10_planned/01-architecture-decision.md`",
        "- planned 技术基线引用：`outputs/backend/10_planned/02-technology-baseline.md`",
        "- planned 部署拓扑引用：`outputs/backend/10_planned/03-system-deployment-topology.md`",
        "",
        "| 计划决策 ID | 真实模块/稳定 symbol | 构建产物 | 部署单元 | 运行证据 | 结论 | Drift ID |",
        "|---|---|---|---|---|---|---|",
        rows_text,
        "",
        "## 实际技术基线",
        "",
        "| 能力 | 实际版本/选择 | 来源坐标 | 与计划关系 |",
        "|---|---|---|---|",
        "| 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
        "## 实际 Resolved Overlays",
        "",
        "| Semantic ID | 实际范围 | 证据 | 与计划关系 |",
        "|---|---|---|---|",
        "| 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
    ]
    return "\n".join(lines)


def _generate_code_anatomy(_root: Path) -> str:
    lines = [
        "# 后端代码解剖来源",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- evidence_path[repository-code]: 待填写",
        "",
        "## 模块与入口",
        "",
        "| 模块 | 职责 | 项目相对文件 | 稳定 symbol | Revision/hash | 验证 |",
        "|---|---|---|---|---|---|",
        "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
        "## 数据与调用流",
        "",
        "| 流程 | 入口 | Service/Domain | Repository/外部系统 | 事务/错误 | 测试证据 |",
        "|---|---|---|---|---|---|",
        "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
        "## 构建与运行入口",
        "",
        "- 构建命令/文件：待填写",
        "- 启动入口：待填写",
        "- 配置来源：待填写",
        "",
    ]
    return "\n".join(lines)


def _generate_api_map(root: Path) -> str:
    api_path = root / BACKEND_PLANNED_DIR / "06-api-contract-plan.md"
    rows: list[str] = []
    if api_path.is_file():
        text = _read_text(api_path)
        table = _find_table(text, "Method")
        if table is not None:
            headers, data = table
            for row in data:
                if _is_all_placeholder_row(row):
                    continue
                method = _cell_value(row, headers, "Method")
                path = _cell_value(row, headers, "Path")
                request = _cell_value(row, headers, "Request")
                response = _cell_value(row, headers, "Response")
                errors = _cell_value(row, headers, "错误码")
                rows.append(
                    f"| {method} | {path} | 待填写 | 待填写 | {request}/{response} | {errors} | 待填写 | 待填写 | 待填写 | 待填写 |"
                )
    if not rows:
        rows.append(
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
        )

    lines = [
        "# API 实现核对",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- planned API 契约引用：`outputs/backend/10_planned/06-api-contract-plan.md`",
        "- evidence_path[api-contract]: 待填写",
        "",
        "| Method | Path | Controller/symbol | 权限 | Request/Response | 错误码 | 幂等/分页 | 兼容 | OpenAPI 坐标/hash | 测试证据 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines.extend(rows)
    lines.extend(
        [
            "",
            "## 交接影响",
            "",
            "- backend-to-frontend 结论：待填写",
            "- breaking/兼容性影响：待填写",
            "- 未实现或 drift：待填写",
            "",
        ]
    )
    return "\n".join(lines)


def _generate_database_map(root: Path) -> str:
    db_path = root / BACKEND_PLANNED_DIR / "07-database-schema-plan.md"
    schema_rows: list[str] = []
    migration_rows: list[str] = []
    if db_path.is_file():
        text = _read_text(db_path)
        schema_table = _find_table(text, "Table")
        if schema_table is not None:
            headers, data = schema_table
            for row in data:
                if _is_all_placeholder_row(row):
                    continue
                table = _cell_value(row, headers, "Table")
                column = _cell_value(row, headers, "Column")
                col_type = _cell_value(row, headers, "Type")
                nullability = _cell_value(row, headers, "Nullability")
                default = _cell_value(row, headers, "Default")
                constraint = _cell_value(row, headers, "Constraint")
                index = _cell_value(row, headers, "Index")
                owner = _cell_value(row, headers, "数据所有权")
                schema_rows.append(
                    f"| {table} | {column} | {col_type} | {nullability} | {default} | {constraint} | {index} | {owner} | 待填写 |"
                )
        migration_table = _find_table(text, "Migration ID")
        if migration_table is None:
            migration_table = _find_table(text, "Migration 路径")
        if migration_table is not None:
            headers, data = migration_table
            for row in data:
                if _is_all_placeholder_row(row):
                    continue
                migration_id = row[0] if row else "待填写"
                migration_rows.append(
                    f"| {migration_id} | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
                )
    if not schema_rows:
        schema_rows.append(
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
        )
    if not migration_rows:
        migration_rows.append(
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
        )

    lines = [
        "# 数据库实现核对",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- planned schema 引用：`outputs/backend/10_planned/07-database-schema-plan.md`",
        "- evidence_path[migration-schema]: 待填写",
        "",
        "## Schema",
        "",
        "| Table | Column | Type | Nullability | Default | Constraint | Index | Owner | 实现证据 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    lines.extend(schema_rows)
    lines.extend(
        [
            "",
            "## Migration 与数据修复",
            "",
            "| Migration 路径/hash | 应用结果 | Rollback/Roll-forward | 数据修复 | 测试/运行证据 | 结论 |",
            "|---|---|---|---|---|---|",
        ]
    )
    lines.extend(migration_rows)
    lines.extend(
        [
            "",
            "## 事务与一致性实现",
            "",
            "| 用例 | 事务/隔离 | 锁/唯一约束 | 重试/补偿 | 缓存失效 | 代码与测试证据 |",
            "|---|---|---|---|---|---|",
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "",
        ]
    )
    return "\n".join(lines)


def _generate_runtime_map(root: Path) -> str:
    deploy_path = root / BACKEND_PLANNED_DIR / "03-system-deployment-topology.md"
    rows: list[str] = []
    if deploy_path.is_file():
        text = _read_text(deploy_path)
        table = _find_table(text, "部署单元")
        if table is not None:
            headers, data = table
            for row in data:
                if _is_all_placeholder_row(row):
                    continue
                unit = _cell_value(row, headers, "部署单元")
                artifact = _cell_value(row, headers, "构建产物")
                instances = _cell_value(row, headers, "计划实例数")
                strategy = _cell_value(row, headers, "多实例策略")
                scaling = _cell_value(row, headers, "扩缩容信号")
                rows.append(
                    f"| {unit} | {artifact} | {instances}/{strategy}/{scaling} | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
                )
    if not rows:
        rows.append(
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |"
        )

    lines = [
        "# 运行与部署实现核对",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- evidence_path[runtime-deployment]: 待填写",
        "",
        "| 部署单元 | 构建产物 | 实例/扩缩容 | 入口链路 | 网络边界 | 状态依赖 | 清单证据 | 运行证据 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lines.extend(rows)
    lines.extend(
        [
            "",
            "## 健康与可观测性",
            "",
            "| 项目 | 实际坐标 | 验证结果 | 证据 |",
            "|---|---|---|---|",
            "| readiness/liveness | 待填写 | 待填写 | 待填写 |",
            "| 日志/TraceId | 待填写 | 待填写 | 待填写 |",
            "| 指标/告警 | 待填写 | 待填写 | 待填写 |",
            "| 配置/secret 来源 | 待填写 | 待填写 | 待填写 |",
            "",
            "## 与计划的偏差",
            "",
            "偏差进入 `07-drift-register.md`：待填写。",
            "",
        ]
    )
    return "\n".join(lines)


def _generate_test_evidence(root: Path) -> str:
    test_path = root / BACKEND_PLANNED_DIR / "12-test-acceptance-plan.md"
    rows: list[str] = []
    if test_path.is_file():
        text = _read_text(test_path)
        table = _find_table(text, "测试层")
        if table is not None:
            headers, data = table
            for row in data:
                if _is_all_placeholder_row(row):
                    continue
                layer = _cell_value(row, headers, "测试层")
                scenario = _cell_value(row, headers, "场景")
                env = _cell_value(row, headers, "数据/环境")
                command = _cell_value(row, headers, "命令或工具")
                expected = _cell_value(row, headers, "预期结果")
                evidence = _cell_value(row, headers, "证据目标")
                rows.append(
                    f"| {layer} | {command} | {env} | 待填写 | {expected} | {scenario}/{evidence} |"
                )
    if not rows:
        rows = [
            "| 单元 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "| API/契约 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "| 集成/迁移 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "| 并发/幂等 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "| 安全/性能 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
        ]

    lines = [
        "# 测试证据",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "- evidence_path[tests]: 待填写",
        "",
        "| 测试层 | 命令/报告项目相对路径 | 环境/数据 | 时间 | 结果 | 覆盖的计划/验收 ID |",
        "|---|---|---|---|---|---|",
    ]
    lines.extend(rows)
    lines.extend(
        [
            "",
            "## 失败与豁免",
            "",
            "- 失败测试：待填写",
            "- 不适用项及理由：待填写",
            "- 过期条件：待填写",
            "",
        ]
    )
    return "\n".join(lines)


def _generate_drift_register(_root: Path) -> str:
    lines = [
        "# 后端漂移登记",
        "",
        "- 状态：unverified",
        "- verification snapshot：待填写",
        "",
        "| Drift ID | 计划引用 | 实际证据 | 风险级别 | 影响 | 处置 | Owner | 截止/复审 | 状态 |",
        "|---|---|---|---|---|---|---|---|---|",
        "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
        "",
        "## 收尾规则",
        "",
        "高风险 drift、安全问题、数据完整性风险和缺失回滚不得以文档备注代替关闭。已接受偏差必须记录批准者、依据与复审条件。",
        "",
    ]
    return "\n".join(lines)


GENERATORS: dict[str, Callable[[Path], str]] = {
    "00-verification-snapshot.md": _generate_snapshot,
    "01-architecture-implementation-map.md": _generate_architecture_map,
    "02-code-anatomy.md": _generate_code_anatomy,
    "03-api-implementation-map.md": _generate_api_map,
    "04-database-implementation-map.md": _generate_database_map,
    "05-runtime-deployment-map.md": _generate_runtime_map,
    "06-test-evidence.md": _generate_test_evidence,
    "07-drift-register.md": _generate_drift_register,
}


def _safe_verified_path(root: Path, name: str) -> Path:
    relative = f"{BACKEND_VERIFIED_DIR}/{name}"
    if not _is_allowed_relative(relative):
        raise ScaffoldError(f"越界 verified 路径：{relative}")
    return safe_output_path(root, relative)


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def compile_backend_verified_artifacts(
    root: str | os.PathLike[str], *, confirm: bool = False
) -> dict[str, Any]:
    """生成/刷新 backend 20_verified 脚手架。默认 dry-run。"""
    root_path = resolve_project_root(root)
    plan: list[dict[str, Any]] = []
    written: list[str] = []
    skipped: list[str] = []

    for name in VERIFIED_FILES:
        target = _safe_verified_path(root_path, name)
        generator = GENERATORS[name]
        candidate = generator(root_path)
        action = "create"
        if target.is_file():
            existing = _read_text(target)
            if _is_effectively_placeholder(existing):
                action = "refresh"
            else:
                action = "skip"
                skipped.append(name)
                plan.append(
                    {"file": name, "action": "skip", "reason": "已有非占位内容"}
                )
                continue
        plan.append({"file": name, "action": action})
        if confirm:
            target.parent.mkdir(parents=True, exist_ok=True)
            _write_text(target, candidate)
            written.append(name)

    return {
        "schema_version": 1,
        "document_type": "backend-verified-artifacts-scaffold",
        "dry_run": not confirm,
        "planned_dir": BACKEND_PLANNED_DIR,
        "verified_dir": BACKEND_VERIFIED_DIR,
        "plan": plan,
        "written": written,
        "skipped": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--confirm", action="store_true", help="确认写入；否则只打印预览"
    )
    args = parser.parse_args(argv)

    try:
        result = compile_backend_verified_artifacts(
            args.project_root.resolve(), confirm=args.confirm
        )
    except (ScaffoldError, OutputPolicyError, GuideContractError, OSError, UnicodeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-verified-artifacts-scaffold",
                    "ok": False,
                    "error": str(exc),
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
