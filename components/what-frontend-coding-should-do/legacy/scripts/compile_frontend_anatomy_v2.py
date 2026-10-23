#!/usr/bin/env python3
"""Compile the complete, portable Frontend Anatomy v2 handoff."""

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
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

_SCRIPT_DIR = Path(__file__).resolve().parent
_COMPONENT_ROOT = _SCRIPT_DIR.parents[1]
for _extra in (str(_SCRIPT_DIR), str(_COMPONENT_ROOT / "scripts")):
    if _extra not in sys.path:
        sys.path.insert(0, _extra)

from output_path_policy import OutputPathError, resolve_output_path


GENERATED_MARKER = "<!-- POMASTER-GENERATED: FRONTEND-ANATOMY-V2; DO NOT EDIT -->"
SOURCE_PREFIX = "<!-- Source-Digest: "
BODY_PREFIX = "<!-- Body-SHA256: "
BODY_MARKER = "<!-- BODY -->\n"
WORKING_FILES = (
    "00_working-status.yaml",
    "01_frontend-domain-projection.yaml",
    "02_process-task-interface-model.yaml",
    "03_technical-assessment.yaml",
    "04_bp-feedback-register.yaml",
    "05_engineering-decision-log.yaml",
    "06_traceability-impact-graph.yaml",
    "07_frontend-readiness-audit.yaml",
    "08_uiux-functional-spec.yaml",
)
DELIVERY_FILES = (
    "00_delivery-index.md",
    "01_frontend-product-anatomy.md",
    "02_uiux-spec.md",
    "03_frontend-engineering-spec.md",
    "04_backend-capability-and-api-proposal.md",
    "05_code-map-and-impact-matrix.md",
    "06_technical-feedback-and-readiness.md",
)
PROFILES = {"light", "full", "multi-module"}
LIGHT_VIEW_FILES = {
    "00_delivery-index.md": "00_delivery-index.md",
    "01_frontend-product-anatomy.md": "01_frontend-product-anatomy.md",
    "02_uiux-spec.md": "01_frontend-product-anatomy.md",
    "03_frontend-engineering-spec.md": "03_frontend-engineering-spec.md",
    "04_backend-capability-and-api-proposal.md": "03_frontend-engineering-spec.md",
    "05_code-map-and-impact-matrix.md": "03_frontend-engineering-spec.md",
    "06_technical-feedback-and-readiness.md": "06_technical-feedback-and-readiness.md",
}
ABSOLUTE_PATH = re.compile(r"(?i)(?:[a-z]:[\\/]|(?:^|[\s(])/(?:users|home|var|tmp)/)")


class AnatomyV2Error(ValueError):
    """A fail-closed compiler/validator error."""


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnatomyV2Error(f"无法读取 JSON-compatible YAML：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AnatomyV2Error(f"文档根节点必须是对象：{path}")
    return value


def _safe_rel(path: Path, root: Path) -> str:
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise AnatomyV2Error(f"来源必须位于项目内：{path}") from exc
    if rel.startswith("../") or PurePosixPath(rel).is_absolute():
        raise AnatomyV2Error(f"不安全的项目相对路径：{rel}")
    return rel


def _selected_profile(project_root: Path) -> str:
    status = _load_object(project_root / "outputs/frontend/10_working/00_working-status.yaml")
    confirmation = status.get("profile_confirmation")
    profile = confirmation.get("selected_profile") if isinstance(confirmation, dict) else None
    if profile not in PROFILES:
        raise AnatomyV2Error(f"selected delivery profile 无效：{profile!r}")
    return str(profile)


def _module_ids(project_root: Path) -> list[str]:
    readiness = _load_object(project_root / "outputs/frontend/10_working/07_frontend-readiness-audit.yaml")
    found = [str(item["id"]) for item in readiness.get("modules", []) if isinstance(item, dict) and item.get("id")]
    if not found:
        blueprint = _load_object(project_root / "outputs/frontend/00_input/blueprint-baseline.yaml")
        found = [str(value) for value in blueprint.get("scope_ids", []) if value]
    return sorted(set(found)) or ["MODULE-UNSCOPED"]


def delivery_source_paths(project_root: Path, profile: str | None = None) -> list[Path]:
    selected = profile or _selected_profile(project_root)
    delivery_root = project_root / "outputs/frontend/20_delivery"
    if selected == "full":
        return [delivery_root / name for name in DELIVERY_FILES]
    if selected == "light":
        return [delivery_root / name for name in sorted(set(LIGHT_VIEW_FILES.values()))]
    paths = [delivery_root / "00_delivery-index.md"]
    logical = DELIVERY_FILES[1:]
    paths.extend(delivery_root / "shared" / name for name in logical)
    for module_id in _module_ids(project_root):
        paths.extend(delivery_root / "modules" / module_id / name for name in logical)
    return paths


def source_paths(project_root: Path) -> list[Path]:
    paths = [project_root / "outputs/frontend/00_input/blueprint-baseline.yaml"]
    paths.extend(project_root / "outputs/frontend/10_working" / name for name in WORKING_FILES)
    paths.extend(delivery_source_paths(project_root))
    missing = [_safe_rel(path, project_root) for path in paths if not path.is_file()]
    if missing:
        raise AnatomyV2Error("缺少 Anatomy v2 编译输入：" + ", ".join(sorted(missing)))
    return paths


def compute_source_digest(project_root: Path, paths: Iterable[Path] | None = None) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths or source_paths(project_root), key=lambda item: _safe_rel(item, project_root)):
        rel = _safe_rel(path, project_root)
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _records(document: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for key in keys:
        value = document.get(key, [])
        if isinstance(value, list):
            result.extend(item for item in value if isinstance(item, dict))
    return sorted(result, key=lambda item: str(item.get("id", "")))


def _scalar(value: Any, default: str = "未记录") -> str:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value)


def _cell(value: Any) -> str:
    return _scalar(value).replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")


def _table(headers: list[str], rows: list[list[Any]], empty: str) -> list[str]:
    if not rows:
        return [f"> 缺口：{empty}"]
    result = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    result.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return result


def _id(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("source_id") or item.get("operation_id") or "UNIDENTIFIED")


def _summary(item: dict[str, Any]) -> str:
    for key in ("title", "name", "goal", "purpose", "description", "reason", "status", "readiness"):
        if item.get(key) not in (None, ""):
            return _scalar(item[key])
    return _scalar(item)


def _chapter(number: int, title: str, lines: list[str]) -> list[str]:
    return [f"## {number}. {title}", "", *lines, ""]


def _coordinates(graph: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nodes = _records(graph, "nodes")
    coordinate_nodes = [item for item in nodes if item.get("repository_coordinate") or item.get("path") or item.get("symbol")]
    return coordinate_nodes, _records(graph, "edges")


def _coordinate_path(item: dict[str, Any]) -> Any:
    coordinate = item.get("repository_coordinate")
    if isinstance(coordinate, dict):
        return coordinate.get("file_path") or coordinate.get("path")
    return item.get("file_path") or item.get("path")


def _coordinate_symbol(item: dict[str, Any]) -> Any:
    coordinate = item.get("repository_coordinate")
    if isinstance(coordinate, dict):
        return coordinate.get("symbol") or coordinate.get("export") or coordinate.get("operation_id")
    return item.get("symbol") or item.get("export") or item.get("operation_id")


def load_delivery_views(project_root: Path, profile: str | None = None) -> dict[str, str]:
    selected = profile or _selected_profile(project_root)
    root = project_root / "outputs/frontend/20_delivery"
    if selected == "full":
        mapping = {name: root / name for name in DELIVERY_FILES}
    elif selected == "light":
        mapping = {logical: root / physical for logical, physical in LIGHT_VIEW_FILES.items()}
    else:
        mapping = {"00_delivery-index.md": root / "00_delivery-index.md"}
        mapping.update({name: root / "shared" / name for name in DELIVERY_FILES[1:]})
    return {logical: path.read_text(encoding="utf-8") for logical, path in mapping.items()}


def _body(documents: dict[str, dict[str, Any]], delivery: dict[str, str]) -> str:
    blueprint_doc = documents["blueprint"]
    blueprint = blueprint_doc.get("blueprint", {}) if isinstance(blueprint_doc.get("blueprint"), dict) else {}
    status = documents["status"]
    domain = documents["domain"]
    process = documents["process"]
    assessment = documents["assessment"]
    feedback = documents["feedback"]
    decisions = documents["decisions"]
    graph = documents["graph"]
    readiness = documents["readiness"]
    uiux = documents["uiux"]
    semantic = blueprint_doc.get("semantic_model", {}) if isinstance(blueprint_doc.get("semantic_model"), dict) else {}
    actors = _records(semantic, "actors")
    goals = _records(semantic, "goals")
    objects = _records(semantic, "objects")
    rules = _records(semantic, "rules")
    processes = _records(process, "processes")
    tasks = _records(process, "tasks")
    pages = _records(process, "pages")
    uiux_pages = _records(uiux, "page_contracts")
    states = _records(process, "states", "transitions")
    scenes = _records(process, "scenes")
    coordinates, edges = _coordinates(graph)
    modules = _records(readiness, "modules")
    exceptions = _records(readiness, "exceptions")

    lines: list[str] = ["# 前端产品解剖手册", "", "> 这是从已批准 BP 蓝图、前端过程模型和交付视图确定性编译的只读接手手册；它不是第二份业务蓝图，也不拥有独立事实权威。", ""]
    lines += _chapter(0, "接手快照与可信边界", [
        f"- 蓝图：`{_scalar(blueprint.get('id'))}` / 版本 `{_scalar(blueprint.get('version'))}` / 摘要 `{_scalar(blueprint.get('sha256'))}`",
        f"- 当前阶段：`{_scalar(status.get('phase') or status.get('stage'))}`；编译授权：`{_scalar(status.get('compile_authorized'))}`",
        f"- 交付 profile：`{_scalar((status.get('profile_confirmation') or {}).get('selected_profile'))}`",
        "- 业务事实以 BP 蓝图为准；仓库、测试和运行时只提供技术证据，不反向定义产品意图。",
        "- 代码硬规范由 PoMaster 内置 frontend-hard-spec 与项目适用 spec 管理；本手册只说明产品、实现、影响和验收事实。",
    ])
    lines += _chapter(1, "产品、角色、目标与业务对象", _table(
        ["类型", "稳定 ID", "名称或目标", "关键语义"],
        [["角色", _id(x), _summary(x), x.get("authority_ids") or x.get("permission_ids")] for x in actors]
        + [["目标", _id(x), _summary(x), x.get("acceptance_ids")] for x in goals]
        + [["对象", _id(x), _summary(x), x.get("identifiers") or x.get("states")] for x in objects]
        + [["规则", _id(x), _summary(x), x.get("condition") or x.get("effect")] for x in rules],
        "蓝图未提供足够的角色、目标、对象或规则。",
    ))
    lines += _chapter(2, "端到端流程、任务与成功结果", _table(
        ["稳定 ID", "流程/任务", "触发与前置", "动作与结果", "失败/恢复"],
        [[_id(x), _summary(x), x.get("trigger_ids") or x.get("precondition_ids"), x.get("steps") or x.get("success_result"), x.get("failure_ids") or x.get("recovery")] for x in processes + tasks],
        "未形成可执行的流程与任务模型。",
    ))
    lines += _chapter(3, "页面、信息架构与入口", _table(
        ["页面 ID", "页面/上下文", "路由/入口", "模块", "目标/任务"],
        [[_id(x), _summary(x), x.get("route") or x.get("entry"), x.get("module_ids"), x.get("task_ids") or x.get("goal_ids")] for x in pages],
        "未形成页面契约；开发者不能可靠判断入口和页面责任。",
    ) + ["UI/UX 逐页功能契约：", ""] + _table(
        ["页面 ID", "信息架构", "工作上下文", "布局/层级", "证据状态"],
        [[_id(x), x.get("information_architecture"), x.get("work_context"), [x.get("layout_regions"), x.get("visual_hierarchy")], {key: value.get("status") for key, value in x.items() if isinstance(value, dict) and "status" in value}] for x in uiux_pages],
        "缺少 required UI/UX machine source 的逐页契约。",
    ))
    lines += _chapter(4, "交互场景、状态与错误恢复", _table(
        ["ID", "场景/状态", "前置/Given", "动作/When", "结果/Then 与恢复"],
        [[_id(x), _summary(x), x.get("given") or x.get("from") or x.get("preconditions"), x.get("when") or x.get("event") or x.get("action"), x.get("then") or x.get("to") or x.get("recovery")] for x in scenes + states],
        "未形成状态、转换或 Given/When/Then 场景。",
    ) + ["UI/UX 状态、反馈与恢复：", ""] + _table(
        ["页面 ID", "业务/请求/编辑/模式状态", "表单/表格/批量", "反馈恢复", "可访问性"],
        [[_id(x), [x.get("business_states"), x.get("request_states"), x.get("edit_states"), x.get("mode_states")], [x.get("forms"), x.get("tables"), x.get("batch_operations")], x.get("feedback_recovery"), x.get("keyboard_accessibility")] for x in uiux_pages],
        "UI/UX 状态与恢复契约尚未形成。",
    ))
    lines += _chapter(5, "权限、可见性与危险操作", _table(
        ["对象", "角色/权限", "守卫", "无权行为", "审计/风险"],
        [[_id(x), x.get("actor_ids") or x.get("permission_ids"), x.get("guard_ids") or x.get("precondition_ids"), x.get("no_access_behavior") or x.get("failure_ids"), x.get("audit_ids") or x.get("risk_domain")] for x in pages + tasks],
        "权限表现、无权访问和审计责任尚未完整登记。",
    ))
    lines += _chapter(6, "前端工程结构、状态所有权与数据流", _table(
        ["投影 ID", "业务来源", "前端解释", "状态/所有权", "关联页面"],
        [[_id(x), x.get("source_id"), x.get("frontend_interpretation") or _summary(x), x.get("state_owner") or x.get("status"), x.get("page_ids") or x.get("module_ids")] for x in _records(domain, "projections")],
        "未生成前端领域投影；不得自行发明领域类型或状态所有权。",
    ) + ["交付视图中的前端工程说明：", "", delivery.get("03_frontend-engineering-spec.md", "> 缺口：未生成前端工程交付视图。"), ""])
    lines += _chapter(7, "后端能力与候选 API/数据契约", [
        "以下内容是 Frontend proposal；只有 Backend/API owner 可以提升为 confirmed/baseline。",
        "",
        delivery.get("04_backend-capability-and-api-proposal.md", "> 缺口：未生成后端能力/API 候选契约。"),
    ])
    lines += _chapter(8, "代码、符号、API 与测试坐标", _table(
        ["坐标 ID", "类型", "文件", "稳定符号/操作", "证据状态"],
        [[_id(x), x.get("kind") or x.get("node_type"), _coordinate_path(x), _coordinate_symbol(x), x.get("coordinate_state") or x.get("evidence_state")] for x in coordinates],
        "尚无已发现或已验证坐标；PLANNED 候选不得当作真实路径或符号。",
    ))
    lines += _chapter(9, "双向追溯与变更影响", _table(
        ["边 ID", "来源", "关系", "目标", "证据"],
        [[_id(x), x.get("source_id"), x.get("relation"), x.get("target_id"), x.get("evidence_state")] for x in edges],
        "未形成业务→页面/代码/测试以及代码→业务/调用方/回归的双向关系。",
    ))
    lines += _chapter(10, "验证入口与验收路径", _table(
        ["场景/测试 ID", "目标", "Given", "When", "Then"],
        [[_id(x), x.get("acceptance_id") or x.get("test_id") or _summary(x), x.get("given"), x.get("when"), x.get("then")] for x in scenes],
        "没有可追溯的验收/回归场景。",
    ))
    lines += _chapter(11, "Readiness、风险、例外与未决项", _table(
        ["ID", "类型", "状态", "责任人", "阻断/后果/下一步"],
        [[_id(x), "模块", x.get("implementation_allowed") if "implementation_allowed" in x else x.get("readiness"), x.get("owner"), x.get("gates") or x.get("blockers")] for x in modules]
        + [[_id(x), "例外", x.get("status"), x.get("owner"), x.get("business_consequence") or x.get("invalidation_conditions")] for x in exceptions]
        + [[_id(x), "技术评估", x.get("status"), x.get("owner"), _summary(x)] for x in _records(assessment, "assessments")]
        + [[_id(x), "BP 反馈", x.get("status"), x.get("owner"), _summary(x)] for x in _records(feedback, "questions")],
        "没有 readiness 结论；不得据此授权实现。",
    ))
    lines += _chapter(12, "工程决策与替代关系", _table(
        ["决策 ID", "状态", "决策", "依据", "替代/失效"],
        [[_id(x), x.get("status"), _summary(x), x.get("rationale") or x.get("evidence_refs"), x.get("supersedes") or x.get("invalidation_conditions")] for x in _records(decisions, "decisions")],
        "没有已登记的前端工程决策。",
    ))
    lines += _chapter(13, "交付索引与维护说明", [
        "- 本文件只由 v2 machine sources 与生成交付视图编译，不直接编辑。",
        "- 维护时先更新蓝图基线/正式 delta 与工作模型，再重编交付视图和本文件。",
        "- `outputs/frontend/90_archive/anatomy-v1/` 只保存 superseded 迁移证据，不参与当前编译。",
        "- 所有路径均为项目相对路径；没有密钥、个人机器路径或依赖聊天上下文的事实。",
    ])
    body = "\n".join(lines).rstrip() + "\n"
    if ABSOLUTE_PATH.search(body):
        raise AnatomyV2Error("候选 Anatomy 包含机器绝对路径")
    return body


def build_candidate(project_root: Path) -> bytes:
    paths = source_paths(project_root)
    source_digest = compute_source_digest(project_root, paths)
    input_root = project_root / "outputs/frontend"
    documents = {
        "blueprint": _load_object(input_root / "00_input/blueprint-baseline.yaml"),
        "status": _load_object(input_root / "10_working/00_working-status.yaml"),
        "domain": _load_object(input_root / "10_working/01_frontend-domain-projection.yaml"),
        "process": _load_object(input_root / "10_working/02_process-task-interface-model.yaml"),
        "assessment": _load_object(input_root / "10_working/03_technical-assessment.yaml"),
        "feedback": _load_object(input_root / "10_working/04_bp-feedback-register.yaml"),
        "decisions": _load_object(input_root / "10_working/05_engineering-decision-log.yaml"),
        "graph": _load_object(input_root / "10_working/06_traceability-impact-graph.yaml"),
        "readiness": _load_object(input_root / "10_working/07_frontend-readiness-audit.yaml"),
        "uiux": _load_object(input_root / "10_working/08_uiux-functional-spec.yaml"),
    }
    if documents["blueprint"].get("schema_version") != 2:
        raise AnatomyV2Error("blueprint-baseline schema_version 必须为 2")
    delivery = load_delivery_views(project_root)
    body = _body(documents, delivery)
    body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    raw = (f"{GENERATED_MARKER}\n{SOURCE_PREFIX}{source_digest} -->\n{BODY_PREFIX}{body_digest} -->\n{BODY_MARKER}{body}").encode("utf-8")
    issues = validate_bytes(raw, expected_source_digest=source_digest)
    if issues:
        raise AnatomyV2Error("候选 Anatomy 校验失败：" + "; ".join(issues))
    return raw


def validate_bytes(raw: bytes, expected_source_digest: str | None = None) -> list[str]:
    issues: list[str] = []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"不是 UTF-8：{exc}"]
    if "\r" in text:
        issues.append("必须使用 LF 换行")
    if not text.startswith(GENERATED_MARKER + "\n"):
        issues.append("缺少 v2 生成标记")
    source = re.search(r"^<!-- Source-Digest: ([0-9a-f]{64}) -->$", text, re.MULTILINE)
    body_hash = re.search(r"^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", text, re.MULTILINE)
    if not source:
        issues.append("缺少 Source-Digest")
    elif expected_source_digest and source.group(1) != expected_source_digest:
        issues.append("相对当前 v2 来源已过期")
    if BODY_MARKER not in text:
        issues.append("缺少 BODY marker")
    elif not body_hash:
        issues.append("缺少 Body-SHA256")
    elif hashlib.sha256(text.split(BODY_MARKER, 1)[1].encode("utf-8")).hexdigest() != body_hash.group(1):
        issues.append("正文被直接编辑或损坏")
    for number in range(14):
        if f"## {number}." not in text:
            issues.append(f"缺少第 {number} 章")
    if ABSOLUTE_PATH.search(text):
        issues.append("包含机器绝对路径")
    return sorted(set(issues))


def atomic_write(target: Path, candidate: bytes) -> str:
    if target.exists():
        current = target.read_bytes()
        if current == candidate:
            return "unchanged"
        integrity = validate_bytes(current)
        if integrity:
            raise AnatomyV2Error("拒绝覆盖完整性失败的现有 Anatomy：" + "; ".join(integrity))
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, stage_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    stage = Path(stage_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(candidate)
            stream.flush()
            os.fsync(stream.fileno())
        if validate_bytes(stage.read_bytes()):
            raise AnatomyV2Error("落盘前候选校验失败")
        os.replace(stage, target)
    finally:
        stage.unlink(missing_ok=True)
    return "updated"


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        root = args.project_root.resolve()
        target, target_rel = resolve_output_path(
            root, args.output or "outputs/FRONTEND-ANATOMY.md", allowed_roots=("outputs/FRONTEND-ANATOMY.md",)
        )
        candidate = build_candidate(root)
        if args.check:
            if not target.is_file():
                raise AnatomyV2Error(f"Anatomy 不存在：{target}")
            issues = validate_bytes(target.read_bytes(), compute_source_digest(root))
            if issues:
                raise AnatomyV2Error("Anatomy 校验失败：" + "; ".join(issues))
            status = "valid"
        elif args.apply:
            status = atomic_write(target, candidate)
        else:
            status = "dry-run"
        print(json.dumps({"ok": True, "status": status, "path": target_rel, "sha256": hashlib.sha256(candidate).hexdigest()}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (AnatomyV2Error, OutputPathError, OSError, UnicodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
