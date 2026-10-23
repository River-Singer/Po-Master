#!/usr/bin/env python3
"""Evaluate the Component Architecture Gate for architecture-advisor.

Reads the five frontend planned factsources and the process-task interface, then
scores the 12 Component Architecture Gate items from architecture-advisor
SKILL.md.  Decidable items produce pass/fail; partial or undecidable items
produce unknown and keep the aggregate in ``needs_confirmation``.

Outputs (dry-run by default):
  --confirm writes:
    outputs/skill-invocations/<YYYYMMDD-HHMMSS>-architecture-advisor/report.md
    outputs/skill-invocations/<YYYYMMDD-HHMMSS>-architecture-advisor/report-data.json

The machine-readable report-data.json contains the suggested governance-signal
command so a caller can record the result via task.py governance-signal.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[5] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import datetime
import json
import os
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

POMASTER_SCRIPTS = Path(__file__).resolve().parents[5] / "scripts"
if str(POMASTER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(POMASTER_SCRIPTS))

from install_spec_enforcement import GovernanceSignalCommand  # noqa: E402

# JSON-formatted YAML factsources under outputs/frontend/10_planned
PLANNED_ROOT = Path("outputs/frontend/10_planned")
FACTSOURCES = {
    "register": PLANNED_ROOT / "component-selection-register.yaml",
    "vendor": PLANNED_ROOT / "vendor-adapter-registry.yaml",
    "architecture": PLANNED_ROOT / "architecture-constraints.yaml",
    "state_ownership": PLANNED_ROOT / "state-ownership-matrix.yaml",
    "process_interface": PLANNED_ROOT / "02_process-task-interface.yaml",
}

# High-risk component capability-id prefixes.  Keep in sync with
# install_spec_enforcement._POMASTER_HIGH_RISK_ID_PREFIXES.
HIGH_RISK_PREFIXES = (
    "DATA.EDITABLE_GRID", "DATA.DATA_GRID", "DATA.TREE_GRID", "DATA.PIVOT_GRID",
    "CHART.",
    "CONTROL.RICH_TEXT_EDITOR", "CONTROL.CODE_EDITOR",
    "CONTROL.FILE_UPLOAD", "CONTROL.DRAG_UPLOAD", "CONTROL.IMAGE_UPLOAD",
    "DATA.PDF_VIEWER", "DATA.DOCUMENT_VIEWER",
    "CONTROL.DATE_PICKER", "CONTROL.DATE_RANGE", "CONTROL.TIME_PICKER",
    "CONTROL.DATE_TIME_PICKER", "CONTROL.MONTH_PICKER", "CONTROL.YEAR_PICKER",
    "DATA.TREE", "CONTROL.TREE_SELECT",
)

FORBIDDEN_ROOTS = (
    ".trellis/spec/frontend",
    ".trellis/spec/backend",
    ".trellis/spec/pomaster",
)


class ArchitectureReadyError(ValueError):
    """Raised for path-policy, parsing or I/O errors."""


@dataclass
class GateResult:
    item_id: str
    title: str
    state: str  # pass | fail | unknown
    reason: str
    satisfy: str
    details: list[str] = field(default_factory=list)


def _canonical_json(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        + "\n"
    ).encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ArchitectureReadyError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ArchitectureReadyError(f"{path} 根节点必须是对象")
    return data


def _atomic_write(target: Path, payload: bytes) -> bool:
    """Stage to a temp file in the same parent, fsync, then os.replace.

    Returns False (and touches nothing) when the target already holds the exact
    payload bytes, preserving mtime for byte-identical re-runs.
    """
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".stage", dir=target.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _resolve_output_dir(project_root: Path, output_dir: Path | str | None) -> Path:
    """Resolve the invocation output directory under project_root.

    Only directories under outputs/skill-invocations (default) or an explicit
    project-relative --output-dir are allowed.  Writing under .trellis/spec/frontend
    is explicitly refused.
    """
    project_root = project_root.resolve()
    if output_dir is None:
        relative = Path("outputs/skill-invocations")
    else:
        raw = Path(str(output_dir))
        if raw.is_absolute():
            raise ArchitectureReadyError("--output-dir 必须是项目相对路径")
        relative = raw

    target = project_root / relative
    resolved = target.resolve(strict=False)
    try:
        resolved.relative_to(project_root)
    except ValueError as exc:
        raise ArchitectureReadyError(f"--output-dir 逃逸项目根目录: {relative}") from exc

    resolved_relative = resolved.relative_to(project_root).as_posix()
    for forbidden in FORBIDDEN_ROOTS:
        if _is_within(resolved_relative, forbidden):
            raise ArchitectureReadyError(
                f"禁止写入 forbidden root {forbidden}: {resolved_relative}"
            )
    return resolved


def _is_within(path: str, root: str) -> bool:
    """Case-insensitive prefix check for a normalized posix path."""
    path_parts = tuple(part.casefold() for part in Path(path).parts)
    root_parts = tuple(part.casefold() for part in Path(root).parts)
    if not root_parts:
        return False
    return len(path_parts) >= len(root_parts) and path_parts[: len(root_parts)] == root_parts


def _capability_id(entry: dict[str, Any]) -> str:
    cap = entry.get("capability_id") or entry.get("id")
    return str(cap) if isinstance(cap, str) else "?"


def _is_high_risk(entry: dict[str, Any]) -> bool:
    if entry.get("high_risk") is True:
        return True
    cap = _capability_id(entry)
    cap_u = cap.upper()
    return any(cap_u.startswith(p) for p in HIGH_RISK_PREFIXES)


def _read_factsources(project_root: Path) -> dict[str, Any]:
    """Load all factsources, returning dict keys even when files are missing."""
    result: dict[str, Any] = {}
    for key, rel in FACTSOURCES.items():
        result[key] = _load_json(project_root / rel)
    return result


def _evaluate_gate(project_root: Path) -> tuple[list[GateResult], list[str]]:
    """Return (gate_results, global_errors)."""
    fs = _read_factsources(project_root)
    register = fs.get("register") or {}
    vendor = fs.get("vendor") or {}
    arch = fs.get("architecture") or {}
    som = fs.get("state_ownership") or {}
    pti = fs.get("process_interface") or {}

    selections: list[dict[str, Any]] = []
    if isinstance(register, dict):
        raw_sel = register.get("component_selections")
        if isinstance(raw_sel, list):
            selections = [s for s in raw_sel if isinstance(s, dict)]

    gaps: list[dict[str, Any]] = []
    if isinstance(register, dict):
        raw_gaps = register.get("component_gaps")
        if isinstance(raw_gaps, list):
            gaps = [g for g in raw_gaps if isinstance(g, dict)]

    libraries: list[dict[str, Any]] = []
    if isinstance(vendor, dict):
        raw_libs = vendor.get("libraries")
        if isinstance(raw_libs, list):
            libraries = [l for l in raw_libs if isinstance(l, dict)]

    layers: list[dict[str, Any]] = []
    if isinstance(arch, dict):
        raw_layers = arch.get("layers")
        if isinstance(raw_layers, list):
            layers = [l for l in raw_layers if isinstance(l, dict)]

    states: list[dict[str, Any]] = []
    if isinstance(som, dict):
        raw_states = som.get("states")
        if isinstance(raw_states, list):
            states = [s for s in raw_states if isinstance(s, dict)]

    results: list[GateResult] = []
    errors: list[str] = []

    # 1. 组件家族已经确定
    def _item1() -> GateResult:
        title = "组件家族已经确定"
        if fs.get("architecture") is None:
            return GateResult(
                "family_determined", title, "fail",
                "architecture-constraints.yaml 缺失，无法判定架构层。",
                "在 outputs/frontend/10_planned/architecture-constraints.yaml 中声明 canonical architecture 与各层职责/Public API。",
            )
        bad_layers = [
            str(lyr.get("layer") or "?")
            for lyr in layers
            if not (
                isinstance(lyr.get("responsibility"), str) and lyr["responsibility"].strip()
                and isinstance(lyr.get("public_api"), str) and lyr["public_api"].strip()
            )
        ]
        if bad_layers:
            return GateResult(
                "family_determined", title, "fail",
                f"以下架构层缺少非空 responsibility 或 public_api: {', '.join(bad_layers)}",
                "为每层补充 responsibility 与 public_api，确保目录架构唯一且可验证。",
                details=bad_layers,
            )
        cat_reason = "category 一致性需人工确认（机器仅校验字段存在）。"
        if selections and all(isinstance(s.get("category"), str) and s["category"].strip() for s in selections):
            cat_reason += " 当前所有已登记组件均有 category。"
        return GateResult(
            "family_determined", title, "unknown",
            cat_reason,
            "人工核对 component-selection-register.yaml 中各 capability 的 category 是否反映真实组件家族。",
        )

    results.append(_item1())

    # 2. P0 组件已经登记
    def _item2() -> GateResult:
        title = "P0 组件已经登记"
        if fs.get("register") is None:
            return GateResult(
                "p0_registered", title, "fail",
                "component-selection-register.yaml 缺失。",
                "运行 pomaster prepare 生成 governance factsources，或手动创建 outputs/frontend/10_planned/component-selection-register.yaml。",
            )
        if not selections:
            return GateResult(
                "p0_registered", title, "fail",
                "component_selections 为空，没有任何组件登记。",
                "在 component-selection-register.yaml 中登记本任务涉及的能力（capability_id + category）。",
            )
        bad = [_capability_id(s) for s in selections if not (isinstance(s.get("capability_id"), str) and s["capability_id"].strip() and isinstance(s.get("category"), str) and s["category"].strip())]
        if bad:
            return GateResult(
                "p0_registered", title, "fail",
                f"以下登记项缺少 capability_id 或 category: {', '.join(bad)}",
                "为 component-selection-register.yaml 中的每一项补充 capability_id 与 category。",
                details=bad,
            )
        return GateResult(
            "p0_registered", title, "pass",
            f"已登记 {len(selections)} 个组件，且均含 capability_id 与 category。",
            "",
        )

    results.append(_item2())

    # 3. 当前页面所需组件已经登记
    def _item3() -> GateResult:
        title = "当前页面所需组件已经登记"
        if fs.get("state_ownership") is None:
            return GateResult(
                "page_components_registered", title, "fail",
                "state-ownership-matrix.yaml 缺失。",
                "运行 pomaster prepare 生成 governance factsources，或手动创建 outputs/frontend/10_planned/state-ownership-matrix.yaml。",
            )
        missing = [str(s.get("state_id") or "?") for s in states if not (isinstance(s.get("owner"), str) and s["owner"].strip())]
        owners: dict[str, str] = {}
        duplicates: set[str] = set()
        for s in states:
            owner = s.get("owner")
            if isinstance(owner, str) and owner.strip():
                if owner in owners:
                    duplicates.add(owner)
                owners[owner] = s.get("state_id", "?")
        if missing or duplicates:
            parts: list[str] = []
            if missing:
                parts.append(f"缺 owner: {', '.join(missing)}")
            if duplicates:
                parts.append(f"owner 非唯一: {', '.join(sorted(duplicates))}")
            return GateResult(
                "page_components_registered", title, "fail",
                "状态归属不满足: " + "; ".join(parts),
                "为 state-ownership-matrix.yaml 中的每个 state 分配唯一 owner。",
                details=parts,
            )
        pages = pti.get("pages") if isinstance(pti, dict) else []
        states_hint = f"process-task-interface 含 {len(pages) if isinstance(pages, list) else 0} 个 page、{len(states)} 个 state。"
        return GateResult(
            "page_components_registered", title, "unknown",
            f"状态归属已声明。{states_hint} 页面能力到组件 capability 的映射需人工确认。",
            "对照 02_process-task-interface.yaml 中的 pages/states，在 component-selection-register.yaml 中确认所需 capability 均已登记。",
        )

    results.append(_item3())

    # 4. 每个组件有唯一正式实现
    def _item4() -> GateResult:
        title = "每个组件有唯一正式实现"
        if not selections:
            return GateResult(
                "unique_canonical_implementation", title, "unknown",
                "无已登记组件，无法判定唯一性。",
                "先完成 P0 组件登记。",
            )
        seen: dict[str, list[str]] = {}
        for s in selections:
            impl = s.get("canonical_implementation")
            if isinstance(impl, str) and impl.strip():
                seen.setdefault(impl, []).append(_capability_id(s))
        duplicates = {impl: caps for impl, caps in seen.items() if len(caps) > 1}
        if duplicates:
            detail = "; ".join(f"{impl} -> {', '.join(caps)}" for impl, caps in sorted(duplicates.items()))
            return GateResult(
                "unique_canonical_implementation", title, "fail",
                f"canonical_implementation 重复: {detail}",
                "合并重复实现，或在 component-selection-register.yaml 中为不同 capability 分配不同 canonical_implementation。",
                details=list(duplicates.keys()),
            )
        return GateResult(
            "unique_canonical_implementation", title, "pass",
            "所有已声明 canonical_implementation 的组件均无重复。",
            "",
        )

    results.append(_item4())

    # 5. 所有组件状态为 APPROVED
    def _item5() -> GateResult:
        title = "所有组件状态为 APPROVED"
        if not selections:
            return GateResult(
                "all_approved", title, "unknown",
                "无已登记组件。",
                "先完成 P0 组件登记。",
            )
        not_approved = [
            f"{_capability_id(s)}={str(s.get('status') or 'UNSET')}"
            for s in selections
            if not (isinstance(s.get("status"), str) and s["status"].upper() == "APPROVED")
        ]
        if not_approved:
            return GateResult(
                "all_approved", title, "fail",
                f"以下组件未达 APPROVED: {', '.join(not_approved)}",
                "按 7 步选型流程完成选型/POC，并将 status 更新为 APPROVED。",
                details=not_approved,
            )
        return GateResult(
            "all_approved", title, "pass",
            f"全部 {len(selections)} 个组件状态为 APPROVED。",
            "",
        )

    results.append(_item5())

    # 6. 第三方库不得直接侵入业务页面
    def _item6() -> GateResult:
        title = "第三方库不得直接侵入业务页面"
        if fs.get("vendor") is None:
            return GateResult(
                "vendor_no_direct_usage", title, "fail",
                "vendor-adapter-registry.yaml 缺失。",
                "运行 pomaster prepare 生成 governance factsources，或手动创建 outputs/frontend/10_planned/vendor-adapter-registry.yaml。",
            )
        bad = []
        for lib in libraries:
            name = str(lib.get("library") or "?")
            direct = lib.get("direct_usage_in_business_pages")
            if not (isinstance(direct, str) and direct.lower() == "forbidden"):
                bad.append(f"{name}(direct_usage={direct})")
        if bad:
            return GateResult(
                "vendor_no_direct_usage", title, "fail",
                f"以下第三方库未禁止业务页面直用: {', '.join(bad)}",
                "将 vendor-adapter-registry.yaml 中所有业务第三方库的 direct_usage_in_business_pages 设为 forbidden。",
                details=bad,
            )
        return GateResult(
            "vendor_no_direct_usage", title, "pass",
            "所有已登记第三方库均禁止业务页面直用。",
            "",
        )

    results.append(_item6())

    # 7. 高风险组件已经完成 POC
    def _item7() -> GateResult:
        title = "高风险组件已经完成 POC"
        high_risk = [s for s in selections if _is_high_risk(s)]
        if not high_risk:
            return GateResult(
                "high_risk_poc_done", title, "pass",
                "无识别到的高风险组件。",
                "",
            )
        unapproved = [
            f"{_capability_id(s)}={str(s.get('status') or 'UNSET')}"
            for s in high_risk
            if not (isinstance(s.get("status"), str) and s["status"].upper() == "APPROVED")
        ]
        if unapproved:
            return GateResult(
                "high_risk_poc_done", title, "fail",
                f"以下高风险组件未 APPROVED（POC 未完成）: {', '.join(unapproved)}",
                "对高风险组件执行 POC 验证最困难场景，通过后将 status 推进到 APPROVED。",
                details=unapproved,
            )
        return GateResult(
            "high_risk_poc_done", title, "pass",
            f"全部 {len(high_risk)} 个高风险组件已 APPROVED。",
            "",
        )

    results.append(_item7())

    # 8. Vendor Adapter 已经创建
    def _item8() -> GateResult:
        title = "Vendor Adapter 已经创建"
        if fs.get("vendor") is None:
            return GateResult(
                "vendor_adapter_created", title, "fail",
                "vendor-adapter-registry.yaml 缺失。",
                "运行 pomaster prepare 生成 governance factsources，或手动创建 outputs/frontend/10_planned/vendor-adapter-registry.yaml。",
            )
        bad = []
        for lib in libraries:
            name = str(lib.get("library") or "?")
            adapter = lib.get("adapter_dir")
            if not (isinstance(adapter, str) and adapter.strip()):
                bad.append(f"{name}(missing adapter_dir)")
                continue
            # Accept @/ alias as a project-relative source path hint.
            check_path = adapter[2:] if adapter.startswith("@/") else adapter
            target = project_root / check_path
            if not target.is_dir():
                bad.append(f"{name}(adapter_dir not found: {adapter})")
        if bad:
            return GateResult(
                "vendor_adapter_created", title, "fail",
                f"以下第三方库适配层未创建或目录不存在: {', '.join(bad)}",
                "为每个第三方库创建唯一 adapter_dir，并确保该目录真实存在于项目内。",
                details=bad,
            )
        return GateResult(
            "vendor_adapter_created", title, "pass",
            "所有已登记第三方库均已声明存在的 adapter_dir。",
            "",
        )

    results.append(_item8())

    # 9. 组件 Token 已经映射
    def _item9() -> GateResult:
        title = "组件 Token 已经映射"
        if fs.get("vendor") is None:
            return GateResult(
                "token_mapped", title, "fail",
                "vendor-adapter-registry.yaml 缺失。",
                "运行 pomaster prepare 生成 governance factsources，或手动创建 outputs/frontend/10_planned/vendor-adapter-registry.yaml。",
            )
        missing = [
            str(lib.get("library") or "?")
            for lib in libraries
            if "token_mapping" not in lib or lib["token_mapping"] is None
        ]
        if missing:
            return GateResult(
                "token_mapped", title, "fail",
                f"以下第三方库缺少 token_mapping 字段: {', '.join(missing)}",
                "在 vendor-adapter-registry.yaml 中为每个第三方库补充 token_mapping（至少声明字段，内容需人工验证意义）。",
                details=missing,
            )
        return GateResult(
            "token_mapped", title, "unknown",
            "所有已登记第三方库均含 token_mapping 字段；字段内容是否语义正确需人工确认。",
            "人工复核 token_mapping 中的设计 Token 与第三方库主题的映射是否完整。",
        )

    results.append(_item9())

    # 10. 组件测试策略已明确
    results.append(GateResult(
        "test_strategy_defined", "组件测试策略已明确", "unknown",
        "测试策略无法由机器自动判定。",
        "在架构决策记录或测试计划中明确高风险组件的回归测试/POC 自动化策略，并由负责人确认。",
    ))

    # 11. 不存在阻断性的 COMPONENT-GAP
    def _item11() -> GateResult:
        title = "不存在阻断性的 COMPONENT-GAP"
        blocked_selections = [
            f"{_capability_id(s)}=BLOCKED"
            for s in selections
            if isinstance(s.get("status"), str) and s["status"].upper() == "BLOCKED"
        ]
        blocked_gaps = []
        for g in gaps:
            gap_id = str(g.get("gap_id") or g.get("id") or "?")
            blocker = g.get("blocker")
            status = str(g.get("status") or "").upper()
            if blocker is True or status == "BLOCKER":
                blocked_gaps.append(gap_id)
            elif blocker is not False and status != "RESOLVED":
                # Any unresolved gap without an explicit blocker=False is treated as blocking.
                blocked_gaps.append(f"{gap_id}(status={status or 'unset'})")
        if blocked_selections or blocked_gaps:
            parts = blocked_selections + blocked_gaps
            return GateResult(
                "no_blocking_gap", title, "fail",
                f"存在阻断性缺口: {', '.join(parts)}",
                "解决 component-selection-register.yaml 中的 BLOCKED 项或 component_gaps 中的 blocker，状态推进为 RESOLVED 或 blocker=false。",
                details=parts,
            )
        return GateResult(
            "no_blocking_gap", title, "pass",
            "无阻断性组件缺口。",
            "",
        )

    results.append(_item11())

    # 12. 自动检查规则已经启用
    results.append(GateResult(
        "automated_checks_enabled", "自动检查规则已经启用", "unknown",
        "自动检查启用状态无法由机器自动判定。",
        "在 CI/ESLint/扫描脚本中配置非适配目录引用第三方库的构建失败规则，并确认规则已启用。",
    ))

    # Capture global parse errors that would otherwise short-circuit later checks.
    for key, doc in fs.items():
        if doc is None and key in ("register", "vendor", "architecture", "state_ownership"):
            # Already surfaced by individual items; avoid double reporting.
            continue

    return results, errors


def _compute_status(results: list[GateResult]) -> tuple[str, list[str], list[str]]:
    failed = [r.item_id for r in results if r.state == "fail"]
    unknown = [r.item_id for r in results if r.state == "unknown"]
    if failed:
        gate_status = "blocked"
    elif unknown:
        gate_status = "needs_confirmation"
    else:
        gate_status = "ready"
    return gate_status, failed, unknown


def _render_report(
    project_root: Path,
    timestamp: str,
    results: list[GateResult],
    gate_status: str,
    failed: list[str],
    unknown: list[str],
    signal_command: str,
) -> str:
    state_label = {
        "ready": "通过",
        "needs_confirmation": "待确认",
        "blocked": "阻断",
    }.get(gate_status, gate_status)
    lines = [
        "# 组件架构门禁报告（Component Architecture Gate）",
        "",
        f"- 评估时间：{timestamp}",
        f"- 项目根目录：{project_root}",
        f"- 门禁状态：**{state_label}** (`{gate_status}`)",
        f"- 失败项数：{len(failed)}",
        f"- 待确认项数：{len(unknown)}",
        "",
        "## 逐项核验",
        "",
        "| 项 | 状态 | 说明 | 如何满足 |",
        "|---|---|---|---|",
    ]
    for r in results:
        state_cn = {"pass": "通过", "fail": "失败", "unknown": "未知"}.get(r.state, r.state)
        satisfy = r.satisfy if r.satisfy else "—"
        lines.append(f"| {r.title} | {state_cn} | {r.reason} | {satisfy} |")
    lines.extend([
        "",
        "## 建议的治理信号命令",
        "",
        "运行以下命令将本报告结果录入 task.json（需替换 `<task>` 为实际任务目录名）：",
        "",
        "```text",
        signal_command,
        "```",
        "",
        "## 说明",
        "",
        "- `通过` 项为机器可判定的必要条件；`失败` 项会阻断页面开发。",
        "- `未知` 项需人工确认；存在未知时总体状态为 `needs_confirmation`，不得提升为 `ready`。",
    ])
    return "\n".join(lines) + "\n"


def evaluate_architecture_gate(project_root: Path) -> dict[str, Any]:
    """Public entry point used by tests and by the CLI.

    Returns a dict with gate_results, gate_status, failed_checks,
    unknown_checks, and a suggested signal_command.
    """
    results, errors = _evaluate_gate(project_root)
    gate_status, failed, unknown = _compute_status(results)
    return {
        "gate_status": gate_status,
        "failed_checks": failed,
        "unknown_checks": unknown,
        "gate_results": [__result_as_dict(r) for r in results],
        "errors": errors,
    }


def __result_as_dict(r: GateResult) -> dict[str, Any]:
    return {
        "item_id": r.item_id,
        "title": r.title,
        "state": r.state,
        "reason": r.reason,
        "satisfy": r.satisfy,
        "details": r.details,
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task", default=None, help="Task directory name under .trellis/tasks/")
    parser.add_argument("--output-dir", type=Path, default=None, help="Override the default outputs/skill-invocations/... directory (project-relative).")
    parser.add_argument("--confirm", action="store_true", help="Write the report files (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        project_root = args.project_root.resolve()
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        output_dir = _resolve_output_dir(project_root, args.output_dir)
        if args.output_dir is None:
            output_dir = output_dir / f"{timestamp}-architecture-advisor"

        eval_result = evaluate_architecture_gate(project_root)
        gate_status = eval_result["gate_status"]
        failed = eval_result["failed_checks"]
        unknown = eval_result["unknown_checks"]

        task_arg = args.task or "<task>"
        signal = GovernanceSignalCommand(
            task=task_arg,
            signal="architecture_ready",
            state=gate_status,
            reason=_signal_reason(gate_status, failed, unknown),
        )
        signal_command = signal.render()

        report_data = {
            "gate_status": gate_status,
            "failed_checks": failed,
            "unknown_checks": unknown,
            "signal_command": signal_command,
            "signal": signal.as_dict(),
            "output_dir": output_dir.relative_to(project_root).as_posix(),
            "timestamp": timestamp,
            "gate_results": eval_result["gate_results"],
        }

        report_md = _render_report(
            project_root,
            timestamp,
            [GateResult(**r) for r in eval_result["gate_results"]],
            gate_status,
            failed,
            unknown,
            signal_command,
        )

        payload: dict[str, Any] = {
            "ok": True,
            "dry_run": not args.confirm,
            "gate_status": gate_status,
            "output_dir": output_dir.relative_to(project_root).as_posix(),
            "signal_command": signal_command,
            "signal": signal.as_dict(),
            "failed_checks": failed,
            "unknown_checks": unknown,
        }

        if args.confirm:
            output_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write(output_dir / "report-data.json", _canonical_json(report_data))
            _atomic_write(output_dir / "report.md", report_md.encode("utf-8"))
            payload["wrote"] = True

        print(_canonical_json(payload).decode("utf-8"))
        return 0
    except (ArchitectureReadyError, OSError, ValueError) as exc:
        print(
            _canonical_json({"ok": False, "error": str(exc)}).decode("utf-8"),
            file=sys.stderr,
        )
        return 1


def _signal_reason(gate_status: str, failed: list[str], unknown: list[str]) -> str:
    if gate_status == "ready":
        return "COMPONENT_ARCHITECTURE_READY"
    if gate_status == "needs_confirmation":
        return f"COMPONENT_ARCHITECTURE_NEEDS_CONFIRMATION: {', '.join(unknown)}"
    return f"PAGE_DEVELOPMENT_BLOCKED: {', '.join(failed)}"


if __name__ == "__main__":
    raise SystemExit(main())
