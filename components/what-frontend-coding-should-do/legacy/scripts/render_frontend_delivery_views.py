#!/usr/bin/env python3
"""Recommend, confirm and render Frontend Delivery v2 role views."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[4] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


COMPONENT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = COMPONENT_ROOT / "legacy" / "assets" / "frontend-delivery-v2" / "delivery-view-template.json"
PROFILES = {"light", "full", "multi-module"}
WORKING = {
    "status": "00_working-status.yaml",
    "domain": "01_frontend-domain-projection.yaml",
    "process": "02_process-task-interface-model.yaml",
    "assessment": "03_technical-assessment.yaml",
    "feedback": "04_bp-feedback-register.yaml",
    "decisions": "05_engineering-decision-log.yaml",
    "graph": "06_traceability-impact-graph.yaml",
    "readiness": "07_frontend-readiness-audit.yaml",
    "uiux": "08_uiux-functional-spec.yaml",
}


def load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"根节点必须是对象: {path}")
    return value


def load_sources(root: Path) -> dict[str, dict[str, Any]]:
    paths = {"blueprint": root / "outputs/frontend/00_input/blueprint-baseline.yaml"}
    paths.update({key: root / "outputs/frontend/10_working" / name for key, name in WORKING.items()})
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise ValueError("缺少完整 v2 过程模型: " + ", ".join(missing))
    result = {key: load_object(path) for key, path in paths.items()}
    optional = {
        "backend": root / "outputs/handoffs/frontend-to-backend/backend-capability-and-api-proposal.yaml",
    }
    for key, path in optional.items():
        result[key] = load_object(path) if path.is_file() else {}
    return result


def records(document: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = document.get(key, [])
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def modules(sources: dict[str, dict[str, Any]]) -> list[str]:
    found = [str(item.get("id")) for item in records(sources["readiness"], "modules") if item.get("id")]
    if not found:
        found = [str(value) for value in sources["blueprint"].get("scope_ids", [])]
    return sorted(set(found)) or ["MODULE-UNSCOPED"]


def recommendation(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    module_ids = modules(sources)
    counts = {
        "modules": len(module_ids),
        "pages": len(records(sources["process"], "pages")),
        "scenes": len(records(sources["process"], "scenes")),
        "questions": len(records(sources["feedback"], "questions")),
        "nodes": len(records(sources["graph"], "nodes")),
    }
    score = counts["pages"] + counts["scenes"] + counts["questions"] + counts["nodes"]
    if counts["modules"] >= 3:
        profile = "multi-module"
        reasons = [f"检测到 {counts['modules']} 个模块，需要共享层与模块层物理拆分"]
    elif counts["modules"] >= 2 or score >= 12:
        profile = "full"
        reasons = [f"范围含 {counts['modules']} 个模块，结构复杂度计数为 {score}，适合七视图独立交付"]
    else:
        profile = "light"
        reasons = [f"单模块且结构复杂度计数为 {score}，适合合并物理文件但保留七类语义"]
    return {"profile": profile, "reasons": reasons, "counts": counts, "modules": module_ids}


def _digest(value: Any) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _item_lines(items: list[dict[str, Any]], empty: str) -> list[str]:
    if not items:
        return [f"- {empty}（gap）"]
    result = []
    for item in sorted(items, key=lambda x: str(x.get("id", ""))):
        identity = str(item.get("id", "UNIDENTIFIED"))
        summary = item.get("title") or item.get("name") or item.get("goal") or item.get("description") or item.get("status")
        result.append(f"- `{identity}`：{summary if summary else '已登记；详细字段以过程模型为准。'}")
    return result


def _section(title: str, lines: list[str]) -> str:
    return f"## {title}\n\n" + "\n".join(lines) + "\n"


def _product(s: dict[str, dict[str, Any]]) -> str:
    bp = s["blueprint"].get("blueprint", {})
    parts = [
        _section("蓝图基线", [f"- 蓝图：`{bp.get('id', 'UNKNOWN')}` / `{bp.get('version', 'UNKNOWN')}`", f"- SHA-256：`{bp.get('sha256', 'UNKNOWN')}`", "- 本文是蓝图的前端工程解释视图，不是第二份业务蓝图。"]),
        _section("前端领域投影", _item_lines(records(s["domain"], "projections"), "尚无可追溯领域投影")),
        _section("流程与任务", _item_lines(records(s["process"], "processes"), "尚无流程") + _item_lines(records(s["process"], "tasks"), "尚无任务")),
        _section("页面、状态与场景", _item_lines(records(s["process"], "pages"), "尚无页面契约") + _item_lines(records(s["process"], "states"), "尚无状态") + _item_lines(records(s["process"], "scenes"), "尚无交互场景")),
    ]
    return "\n".join(parts)


def _uiux(s: dict[str, dict[str, Any]]) -> str:
    page_contracts = records(s["uiux"], "page_contracts") or records(s["process"], "pages")
    acceptance = records(s["uiux"], "acceptance_scenarios") or records(s["process"], "scenes")
    headings = [
        ("信息架构与页面契约", _item_lines(page_contracts, "蓝图/过程模型尚未提供页面层级")),
        ("工作上下文、布局区域与信息层级", ["- 以页面契约、任务和状态为权威输入；未登记布局细节保持 `gap/proposed`。"]),
        ("字段分组与数据反馈", ["- 字段语义、必填性和可见性只继承已确认模型；未知项保持 `gap/proposed`。"]),
        ("表单、表格、批量与危险操作", ["- 未登记的交互策略不得推断；危险操作必须有确认、结果反馈和恢复路径。"]),
        ("加载、空、错误、权限与异常恢复", ["- 每个页面必须覆盖加载/空/错误/无权限/过期/部分成功；缺少蓝图依据时标记 `gap/proposed`。"]),
        ("响应式、键盘与可访问性", ["- 需要定义断点行为、焦点顺序、键盘路径、语义标签和错误播报；具体视觉值缺失时保持 `gap/proposed`。"]),
        ("UI/UX 验收场景", _item_lines(acceptance, "尚无可追溯验收场景")),
        ("视觉权威缺口", ["- 外部设计 provider：未作为必需依赖。", "- 品牌、颜色、字体、间距、视觉 token 若无权威来源，一律为 `gap/proposed`，本文未编造。"]),
    ]
    return "\n".join(_section(title, lines) for title, lines in headings)


def _engineering(s: dict[str, dict[str, Any]]) -> str:
    return "\n".join([
        _section("规范边界", ["- 实施时加载 PoMaster 内置 `frontend-hard-spec` 与项目适用 spec。", "- 本文不复制代码规范、目录规范或通用硬约束；只记录产品工程设计、影响与验收依据。"]),
        _section("Feature、路由、领域类型与组件", _item_lines(records(s["domain"], "projections"), "尚无可追溯工程投影") + _item_lines(records(s["process"], "pages"), "尚无路由/页面契约")),
        _section("状态所有权、数据流与错误处理", _item_lines(records(s["process"], "states"), "尚无状态所有权模型") + _item_lines(records(s["decisions"], "decisions"), "尚无工程决策")),
        _section("权限、性能与测试设计", _item_lines(records(s["readiness"], "modules"), "尚无模块 readiness") + ["- 具体性能预算和测试坐标必须有证据；未知项保持 gap。"]),
    ])


def _backend(s: dict[str, dict[str, Any]]) -> str:
    return "\n".join([
        _section("能力需求", _item_lines(records(s["backend"], "capabilities"), "尚未生成后端能力候选；不得据此假定后端已承诺")),
        _section("API 与数据传输候选契约", _item_lines(records(s["backend"], "operations"), "尚未生成 endpoint/schema/error 候选")),
        _section("权威状态", ["- Frontend 产出的契约默认仅为 `proposal`。", "- 只有 accountable Backend/API owner 可提升为 `confirmed/baseline`；未确认 proposal 不通过 Backend Ready。"]),
    ])


def _code(s: dict[str, dict[str, Any]]) -> str:
    return "\n".join([
        _section("代码坐标", _item_lines(records(s["graph"], "nodes"), "尚无 verified/discovered 代码坐标；不得编造路径或符号")),
        _section("有类型关系与双向影响", _item_lines(records(s["graph"], "edges"), "尚无 renders/imports/invokes/reads/writes/guards/transforms/verified_by 关系")),
        _section("证据说明", ["- 文件路径 + 稳定导出/语义符号为主坐标；行号只能是 hash 绑定快照。", "- 明确区分 `direct-verified / transitive-candidate / unknown` 与 `planned / discovered / verified / stale / missing`。"]),
    ])


def _technical(s: dict[str, dict[str, Any]]) -> str:
    return "\n".join([
        _section("技术评估", _item_lines(records(s["assessment"], "assessments"), "尚无技术评估")),
        _section("面向 BP 的反馈", _item_lines(records(s["feedback"], "questions"), "没有未决反馈")),
        _section("角色就绪与例外", _item_lines(records(s["readiness"], "modules"), "尚无模块就绪结论") + _item_lines(records(s["readiness"], "exceptions"), "没有例外")),
    ])


def _render_view(view_id: str, s: dict[str, dict[str, Any]]) -> str:
    return {
        "frontend-product-anatomy": _product,
        "uiux-spec": _uiux,
        "frontend-engineering-spec": _engineering,
        "backend-capability-api-proposal": _backend,
        "code-map-impact-matrix": _code,
        "technical-feedback-readiness": _technical,
    }[view_id](s)


def build_outputs(root: Path, sources: dict[str, dict[str, Any]], profile: str) -> dict[Path, str]:
    template = load_object(TEMPLATE)
    views = {item["id"]: item for item in template["views"]}
    rec = recommendation(sources)
    digest = _digest({"sources": sources, "profile": profile})
    marker = template["generated_marker"] + f"\n<!-- source-digest: {digest} -->\n"
    base = root / "outputs/frontend/20_delivery"
    planned: dict[Path, list[str]] = {}
    if profile == "full":
        planned = {base / views[vid]["file"]: [vid] for vid in views if vid != "delivery-index"}
    elif profile == "light":
        planned = {base / name: ids for name, ids in template["light_consolidation"].items()}
    else:
        planned = {base / "shared" / views[vid]["file"]: [vid] for vid in views if vid != "delivery-index"}
        for module_id in modules(sources):
            for vid in views:
                if vid != "delivery-index":
                    planned[base / "modules" / module_id / views[vid]["file"]] = [vid]
    index_lines = [
        f"- Profile：`{profile}`（推荐：`{rec['profile']}`）",
        f"- 蓝图：`{sources['blueprint'].get('blueprint', {}).get('id', 'UNKNOWN')}` / `{sources['blueprint'].get('blueprint', {}).get('version', 'UNKNOWN')}`",
        "- 阅读顺序：产品解剖 → UI/UX → 前端工程 → 后端候选契约 → 代码影响 → 技术反馈与就绪。",
        "- Markdown 均为编译视图；事实以 v2 machine sources 为准。",
        "- 预计物理文件：",
    ] + [f"  - `{path.relative_to(root).as_posix()}`" for path in sorted(planned, key=lambda p: p.as_posix())]
    outputs = {base / "00_delivery-index.md": marker + "\n# 前端交付导航\n\n" + "\n".join(index_lines) + "\n"}
    for path, ids in planned.items():
        sections = []
        for vid in ids:
            sections.append(f"# {views[vid]['title']}\n\n" + _render_view(vid, sources))
        outputs[path] = marker + "\n" + "\n".join(sections).rstrip() + "\n"
    return outputs


def atomic_write_set(files: dict[Path, str], marker: str, managed_root: Path | None = None) -> None:
    for path in files:
        if path.exists() and marker not in path.read_text(encoding="utf-8"):
            raise ValueError(f"拒绝覆盖非生成文件: {path}")
    stale: list[Path] = []
    if managed_root is not None and managed_root.is_dir():
        managed_names = {"00_delivery-index.md", "01_frontend-product-anatomy.md", "02_uiux-spec.md", "03_frontend-engineering-spec.md", "04_backend-capability-and-api-proposal.md", "05_code-map-and-impact-matrix.md", "06_technical-feedback-and-readiness.md"}
        for path in managed_root.rglob("*.md"):
            if path in files:
                continue
            if marker in path.read_text(encoding="utf-8"):
                stale.append(path)
            elif path.name in managed_names:
                raise ValueError(f"拒绝清理或覆盖非生成的 profile 冲突文件: {path}")
    affected = set(files) | set(stale)
    originals = {path: path.read_bytes() if path.exists() else None for path in affected}
    staged: dict[Path, Path] = {}
    try:
        for path, body in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(body)
            staged[path] = Path(raw)
        for path, temp in staged.items():
            os.replace(temp, path)
        for path in stale:
            path.unlink()
    except Exception:
        for path, body in originals.items():
            if body is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(body)
        raise
    finally:
        for temp in staged.values():
            temp.unlink(missing_ok=True)


def confirm(root: Path, sources: dict[str, dict[str, Any]], selected: str, actor: str, at: str, reason: str | None, apply: bool) -> dict[str, Any]:
    rec = recommendation(sources)
    if selected != rec["profile"] and not reason:
        raise ValueError("覆盖推荐 profile 时必须提供 --override-reason")
    status = dict(sources["status"])
    status["profile_confirmation"] = {
        "state": "confirmed" if selected == rec["profile"] else "overridden",
        "recommended_profile": rec["profile"],
        "selected_profile": selected,
        "confirmed_by": actor,
        "confirmed_at": at,
        **({"override_reason": reason} if reason else {}),
    }
    status["compile_authorized"] = True
    target = root / "outputs/frontend/10_working/00_working-status.yaml"
    body = json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if apply:
        atomic_write_set({target: body}, "")
    return {"ok": True, "dry_run": not apply, "selected_profile": selected, "recommended_profile": rec["profile"], "status_path": target.relative_to(root).as_posix()}


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--recommend", action="store_true")
    action.add_argument("--confirm-profile", choices=sorted(PROFILES))
    action.add_argument("--render", action="store_true")
    parser.add_argument("--confirmed-by")
    parser.add_argument("--confirmed-at")
    parser.add_argument("--override-reason")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        root = args.project_root.resolve()
        sources = load_sources(root)
        if args.confirm_profile:
            if not args.confirmed_by or not args.confirmed_at:
                raise ValueError("确认 profile 必须提供 --confirmed-by 与 --confirmed-at")
            report = confirm(root, sources, args.confirm_profile, args.confirmed_by, args.confirmed_at, args.override_reason, args.apply)
        elif args.render:
            status = sources["status"]
            confirmation = status.get("profile_confirmation", {})
            if confirmation.get("state") not in {"confirmed", "overridden"} or status.get("compile_authorized") is not True:
                raise ValueError("profile 未确认/覆盖或 compile_authorized 不为 true，禁止编译最终交付视图")
            profile = confirmation.get("selected_profile")
            if profile not in PROFILES:
                raise ValueError("selected_profile 无效")
            blueprint_sha = sources["blueprint"].get("blueprint", {}).get("sha256")
            if status.get("blueprint_sha256") != blueprint_sha:
                raise ValueError("working-status 与蓝图 hash 不一致，确认已失效")
            files = build_outputs(root, sources, profile)
            marker = load_object(TEMPLATE)["generated_marker"]
            if args.apply:
                atomic_write_set(files, marker, root / "outputs/frontend/20_delivery")
            report = {"ok": True, "dry_run": not args.apply, "profile": profile, "files": [path.relative_to(root).as_posix() for path in sorted(files, key=lambda p: p.as_posix())], "digests": {path.relative_to(root).as_posix(): hashlib.sha256(body.encode()).hexdigest() for path, body in sorted(files.items(), key=lambda item: item[0].as_posix())}}
        else:
            rec = recommendation(sources)
            profile = rec["profile"]
            files = build_outputs(root, sources, profile)
            report = {"ok": True, "recommended_profile": profile, "reasons": rec["reasons"], "counts": rec["counts"], "expected_files": [path.relative_to(root).as_posix() for path in sorted(files, key=lambda p: p.as_posix())]}
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
