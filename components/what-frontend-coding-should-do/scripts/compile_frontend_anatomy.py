#!/usr/bin/env python3
"""从 v3 机器来源编译开发后中文 FRONTEND-ANATOMY.md。"""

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
from pathlib import Path
from typing import Any, Iterable

from _guide_frontmatter import render_frontmatter
from output_path_policy import OutputPathError, resolve_output_path
from scan_frontend_implementation import (
    SIDECAR_NAMES,
    VERIFIED_ROOT,
    ScanError,
    canonical_bytes,
    compute_sidecar_digest,
    file_sha256,
    load_object,
    load_sidecars,
)
from scan_ui_content_truth import validate_persisted as validate_content_truth_map


GENERATED_MARKER = "<!-- POMASTER-GENERATED: FRONTEND-ANATOMY-V3; DO NOT EDIT -->"
SOURCE_PREFIX = "<!-- Source-Digest: "
BODY_PREFIX = "<!-- Body-SHA256: "
BODY_MARKER = "<!-- BODY -->\n"
FRONTMATTER = render_frontmatter(
    guide_id="guide:frontend:anatomy",
    owner="what-frontend-coding-should-do",
    authority="canonical",
    status="verified",
)
ABSOLUTE_PATH_RE = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9_])[a-z]:[\\/]|(?:^|[\s(])/(?:users|home|var|tmp)/)"
)
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.I),
)
PLANNED_NAMES = (
    "01_domain-projection.yaml",
    "02_process-task-interface.yaml",
    "03_technical-assessment.yaml",
    "04_bp-feedback-register.yaml",
    "05_engineering-decisions.yaml",
    "06_traceability-plan.yaml",
    "07_readiness.yaml",
    "08_uiux-functional-spec.yaml",
    "09_implementation-plan.yaml",
    "10_action-responsibility-matrix.yaml",
    "11_predevelopment-confirmation.yaml",
)
MODULE_REF_KEYS = (
    "business_ids", "task_ids", "page_ids", "state_ids", "route_ids",
    "code_ids", "api_ids", "test_ids", "runtime_ids",
)
RECEIPT_ROOT = "outputs/frontend/20_verified/lane-receipts/anatomy"
CONTENT_TRUTH_PATH = "outputs/frontend/20_verified/07_ui-content-truth-map.yaml"
TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class AnatomyV3Error(ValueError):
    """正式 Anatomy 的来源或完整性不满足 v3 契约。"""


def _safe_rel(path: Path, root: Path) -> str:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise AnatomyV3Error(f"Anatomy 来源必须位于项目内：{path}") from exc
    if relative.startswith("../") or Path(relative).is_absolute():
        raise AnatomyV3Error(f"不安全的项目相对路径：{relative}")
    return relative


def source_paths(root: Path) -> list[Path]:
    required = [root / "outputs/frontend/00_input/blueprint-baseline.yaml"]
    required.extend(root / VERIFIED_ROOT / name for name in ("00_verification-snapshot.yaml", *SIDECAR_NAMES))
    required.append(root / CONTENT_TRUTH_PATH)
    missing = [_safe_rel(path, root) for path in required if not path.is_file()]
    if missing:
        raise AnatomyV3Error(
            "缺少正式 Anatomy 机器来源；旧项目需要迁移：" + ", ".join(sorted(missing))
        )
    paths = list(required)
    planned_root = root / "outputs/frontend/10_planned"
    paths.extend(planned_root / name for name in PLANNED_NAMES if (planned_root / name).is_file())
    backend_root = root / "outputs/handoffs/frontend-to-backend"
    if (backend_root / "contract.yaml").is_file():
        paths.append(backend_root / "contract.yaml")
    source_root = backend_root / "source"
    if source_root.is_dir():
        paths.extend(sorted(source_root.glob("*.yaml"), key=lambda item: item.name.casefold()))
    return sorted(set(paths), key=lambda item: _safe_rel(item, root))


def compute_source_digest(root: Path, paths: Iterable[Path] | None = None) -> str:
    digest = hashlib.sha256()
    for path in paths or source_paths(root):
        relative = _safe_rel(path, root)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _records(document: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for key in keys:
        values = document.get(key, [])
        if isinstance(values, list):
            result.extend(item for item in values if isinstance(item, dict))
    return sorted(result, key=lambda item: str(item.get("id") or item.get("feature_id") or ""))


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
        return [f"> 当前没有{empty}。"]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return lines


def _chapter(number: int, title: str, lines: list[str]) -> list[str]:
    return [f"## {number}. {title}", "", *lines, ""]


def _identity(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("feature_id") or "UNIDENTIFIED")


def _summary(item: dict[str, Any]) -> str:
    for key in ("title", "name", "goal", "summary", "purpose", "description", "status", "state"):
        if item.get(key) not in (None, ""):
            return _scalar(item[key])
    return _scalar(item)


def _decision_status(value: Any) -> str:
    """Render human-facing engineering-decision states in Chinese."""

    labels = {
        "proposed": "已提议",
        "accepted": "已接受",
        "rejected": "已拒绝",
        "superseded": "已替代",
        "implemented": "已实现",
        "verified": "已验证",
    }
    raw = _scalar(value)
    return labels.get(raw, raw)


def _index(values: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(item.get("id")): item for item in values if item.get("id")}


def _verified(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in values if item.get("evidence_state") == "verified"]


def validate_sources(root: Path, documents: dict[str, dict[str, Any]]) -> None:
    baseline = documents["baseline"]
    snapshot = documents["snapshot"]
    blueprint_sha = (baseline.get("blueprint") or {}).get("sha256")
    if baseline.get("document_type") != "blueprint-baseline" or not isinstance(blueprint_sha, str):
        raise AnatomyV3Error("缺少有效 blueprint-baseline")
    if snapshot.get("document_type") != "frontend-verification-snapshot" or snapshot.get("evidence_state") != "verified":
        raise AnatomyV3Error("verification snapshot 尚未 VERIFIED；拒绝写正式 Anatomy")
    if not snapshot.get("task_id") or not snapshot.get("review_range") or not snapshot.get("repository_revision") or not snapshot.get("verified_at"):
        raise AnatomyV3Error("verification snapshot 缺少 task/review/revision/verified_at")
    sidecar_documents = {name: documents[name] for name in SIDECAR_NAMES}
    if snapshot.get("source_digest") != compute_sidecar_digest(sidecar_documents):
        raise AnatomyV3Error("verification snapshot source_digest 与当前 sidecar 不一致")
    for name, document in documents.items():
        if (name.startswith("planned:") or name.startswith("backend:")) and document.get("blueprint_sha256") != blueprint_sha:
            raise AnatomyV3Error(f"{name} 与当前 blueprint-baseline 不一致")
    for name, document in sidecar_documents.items():
        for key, expected in (
            ("blueprint_sha256", blueprint_sha),
            ("task_id", snapshot.get("task_id")),
            ("review_range", snapshot.get("review_range")),
            ("repository_revision", snapshot.get("repository_revision")),
        ):
            if document.get(key) != expected:
                raise AnatomyV3Error(f"{name}.{key} 与 snapshot 不一致")

    code = documents["01_code-anatomy.yaml"]
    routes = _records(code, "routes")
    coordinates = _records(code, "coordinates")
    api = _records(documents["03_api-integration-map.yaml"], "operations")
    tests = _records(documents["04_test-acceptance-map.yaml"], "acceptances")
    runtime = _records(documents["02_runtime-build-map.yaml"], "entries")
    category_indices = {
        "route_ids": _index(_verified(routes)),
        "code_ids": _index(_verified(coordinates)),
        "api_ids": _index(_verified(api)),
        "test_ids": _index(_verified(tests)),
        "runtime_ids": _index(_verified(runtime)),
    }
    if not coordinates or any(not values for values in category_indices.values()):
        raise AnatomyV3Error("代码、route、API、test、runtime 四类真实实现证据不完整")
    modules = _records(code, "modules")
    if not modules:
        raise AnatomyV3Error("code-anatomy 没有已核验模块")
    for module in modules:
        module_id = _identity(module)
        if module.get("evidence_state") != "verified":
            raise AnatomyV3Error(f"模块 {module_id} 尚未 VERIFIED")
        for key in MODULE_REF_KEYS:
            values = module.get(key)
            if not isinstance(values, list) or not values:
                raise AnatomyV3Error(f"模块 {module_id} 缺少闭环字段 {key}")
            if key in category_indices and not set(values).issubset(category_indices[key]):
                raise AnatomyV3Error(f"模块 {module_id}.{key} 引用了非 VERIFIED 记录")

    for values in category_indices.values():
        for record in values.values():
            relative = record.get("file_path")
            expected_hash = record.get("file_sha256")
            verification = record.get("verification_snapshot")
            if not isinstance(relative, str) or not isinstance(expected_hash, str) or not isinstance(verification, dict):
                raise AnatomyV3Error(f"VERIFIED 记录 {_identity(record)} 缺少文件或验证快照")
            path = root / relative
            try:
                path.resolve().relative_to(root.resolve())
            except ValueError as exc:
                raise AnatomyV3Error(f"VERIFIED 路径逃逸项目根：{relative}") from exc
            if not path.is_file() or file_sha256(path) != expected_hash:
                raise AnatomyV3Error(f"VERIFIED 文件 hash 已漂移：{relative}")
            if verification.get("repository_revision") != snapshot.get("repository_revision"):
                raise AnatomyV3Error(f"VERIFIED revision 失效：{_identity(record)}")

    graph = documents["05_traceability-impact-graph.yaml"]
    verified_nodes = {item.get("id") for item in _records(graph, "nodes") if item.get("coordinate_state") == "verified"}
    direct_edges = _records(graph, "edges")
    for module in modules:
        expected_ids = {value for key in MODULE_REF_KEYS for value in module.get(key, [])}
        if not expected_ids.issubset(verified_nodes):
            raise AnatomyV3Error(f"模块 {_identity(module)} 的 traceability node 未全部 VERIFIED")
        incident = {
            value
            for edge in direct_edges
            if edge.get("evidence_state") == "direct-verified"
            for value in (edge.get("source_id"), edge.get("target_id"))
        }
        if not expected_ids.issubset(incident):
            raise AnatomyV3Error(f"模块 {_identity(module)} 没有完整 direct-verified 影响路径")
    blocking = [
        item for item in _records(documents["06_drift-register.yaml"], "items")
        if item.get("state") == "open" and item.get("blocking") is True
    ]
    if blocking:
        raise AnatomyV3Error("存在阻断 Anatomy current 的 drift：" + ", ".join(_identity(item) for item in blocking))
    content_truth = documents["content:truth-map"]
    for key, expected in (
        ("task_id", snapshot.get("task_id")),
        ("review_range", snapshot.get("review_range")),
        ("repository_revision", snapshot.get("repository_revision")),
    ):
        if content_truth.get(key) != expected:
            raise AnatomyV3Error(f"UI 内容真实性地图 {key} 与 snapshot 不一致")
    if content_truth.get("blueprint_sha256") != blueprint_sha:
        raise AnatomyV3Error("UI 内容真实性地图 blueprint_sha256 与 baseline 不一致")
    if content_truth.get("evidence_state") != "verified" or content_truth.get("coverage", {}).get("coverage_state") != "complete":
        raise AnatomyV3Error("UI 内容真实性地图尚未完成验证")
    if content_truth.get("blockers"):
        raise AnatomyV3Error("UI 内容真实性地图仍有 blocker")


def load_documents(root: Path) -> tuple[dict[str, dict[str, Any]], list[Path]]:
    paths = source_paths(root)
    by_relative = {_safe_rel(path, root): path for path in paths}
    documents: dict[str, dict[str, Any]] = {
        "baseline": load_object(root / "outputs/frontend/00_input/blueprint-baseline.yaml"),
    }
    verified = load_sidecars(root)
    documents["snapshot"] = verified["00_verification-snapshot.yaml"]
    documents.update({name: verified[name] for name in SIDECAR_NAMES})
    for name in PLANNED_NAMES:
        relative = f"outputs/frontend/10_planned/{name}"
        if relative in by_relative:
            documents[f"planned:{name}"] = load_object(by_relative[relative])
    backend_contract = root / "outputs/handoffs/frontend-to-backend/contract.yaml"
    if backend_contract.is_file():
        documents["backend:contract"] = load_object(backend_contract)
    backend_source = root / "outputs/handoffs/frontend-to-backend/source"
    if backend_source.is_dir():
        for path in sorted(backend_source.glob("*.yaml"), key=lambda item: item.name.casefold()):
            documents[f"backend:source:{path.name}"] = load_object(path)
    content_truth = root / CONTENT_TRUTH_PATH
    documents["content:truth-map"] = validate_content_truth_map(root, content_truth)
    validate_sources(root, documents)
    return documents, paths


def build_candidate_from_overlay(
    root: Path,
    overlay: dict[str, bytes],
) -> tuple[bytes, dict[str, dict[str, Any]], str]:
    """Compile Anatomy from one transaction overlay without persisting intermediates."""

    def payload(relative: str) -> bytes:
        value = overlay.get(relative)
        path = root.joinpath(*Path(relative).parts)
        if value is None and path.is_file():
            value = path.read_bytes()
        if value is None:
            raise AnatomyV3Error(f"缺少正式 Anatomy 机器来源：{relative}")
        return value

    def document(relative: str) -> dict[str, Any]:
        try:
            value = json.loads(payload(relative).decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise AnatomyV3Error(f"Anatomy 机器来源不是 JSON-compatible YAML：{relative}") from exc
        if not isinstance(value, dict):
            raise AnatomyV3Error(f"Anatomy 机器来源根必须是对象：{relative}")
        return value

    baseline_relative = "outputs/frontend/00_input/blueprint-baseline.yaml"
    verified_relatives = {
        name: f"{VERIFIED_ROOT}/{name}"
        for name in ("00_verification-snapshot.yaml", *SIDECAR_NAMES)
    }
    content_relative = CONTENT_TRUTH_PATH
    documents: dict[str, dict[str, Any]] = {
        "baseline": document(baseline_relative),
        "snapshot": document(verified_relatives["00_verification-snapshot.yaml"]),
        "content:truth-map": document(content_relative),
    }
    documents.update(
        {name: document(verified_relatives[name]) for name in SIDECAR_NAMES}
    )
    source_relatives = {
        baseline_relative,
        *verified_relatives.values(),
        content_relative,
    }
    for name in PLANNED_NAMES:
        relative = f"outputs/frontend/10_planned/{name}"
        if relative in overlay or root.joinpath(*Path(relative).parts).is_file():
            documents[f"planned:{name}"] = document(relative)
            source_relatives.add(relative)
    backend_contract = "outputs/handoffs/frontend-to-backend/contract.yaml"
    if backend_contract in overlay or root.joinpath(*Path(backend_contract).parts).is_file():
        documents["backend:contract"] = document(backend_contract)
        source_relatives.add(backend_contract)
    backend_source = root / "outputs/handoffs/frontend-to-backend/source"
    if backend_source.is_dir():
        for path in sorted(backend_source.glob("*.yaml"), key=lambda item: item.name.casefold()):
            relative = _safe_rel(path, root)
            documents[f"backend:source:{path.name}"] = document(relative)
            source_relatives.add(relative)
    validate_sources(root, documents)
    digest = hashlib.sha256()
    for relative in sorted(source_relatives):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(payload(relative))
        digest.update(b"\0")
    source_digest = digest.hexdigest()
    body = _body(documents)
    body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    raw = (
        f"{FRONTMATTER}{GENERATED_MARKER}\n{SOURCE_PREFIX}{source_digest} -->\n"
        f"{BODY_PREFIX}{body_digest} -->\n{BODY_MARKER}{body}"
    ).encode("utf-8")
    issues = validate_bytes(raw, source_digest)
    if issues:
        raise AnatomyV3Error("候选 Anatomy 校验失败：" + "; ".join(issues))
    return raw, documents, source_digest


def _body(documents: dict[str, dict[str, Any]]) -> str:
    baseline = documents["baseline"]
    snapshot = documents["snapshot"]
    semantic = baseline.get("semantic_model") if isinstance(baseline.get("semantic_model"), dict) else {}
    process = documents.get("planned:02_process-task-interface.yaml", {})
    uiux = documents.get("planned:08_uiux-functional-spec.yaml", {})
    implementation = documents.get("planned:09_implementation-plan.yaml", {})
    engineering = documents.get("planned:05_engineering-decisions.yaml", {})
    code = documents["01_code-anatomy.yaml"]
    runtime_doc = documents["02_runtime-build-map.yaml"]
    api_doc = documents["03_api-integration-map.yaml"]
    test_doc = documents["04_test-acceptance-map.yaml"]
    graph = documents["05_traceability-impact-graph.yaml"]
    drift_doc = documents["06_drift-register.yaml"]
    backend = documents.get("backend:contract", {})

    actors = _records(semantic, "actors")
    goals = _records(semantic, "goals")
    objects = _records(semantic, "objects")
    rules = _records(semantic, "rules")
    processes = _records(process, "processes") or _records(semantic, "processes")
    tasks = _records(process, "tasks") or _records(semantic, "tasks")
    pages = _records(process, "pages")
    states = _records(process, "states")
    scenes = _records(process, "scenes")
    page_contracts = _records(uiux, "page_contracts")
    modules = _records(code, "modules")
    coordinates = _index(_verified(_records(code, "coordinates")))
    routes = _index(_verified(_records(code, "routes")))
    operations = _index(_verified(_records(api_doc, "operations")))
    tests = _index(_verified(_records(test_doc, "acceptances")))
    runtime = _index(_verified(_records(runtime_doc, "entries")))
    edges = _records(graph, "edges")
    drift = _records(drift_doc, "items")
    engineering_decisions = _records(engineering, "decisions")
    content_truth = documents.get("content:truth-map", {})
    content_items = _records(content_truth, "items")

    blueprint = baseline.get("blueprint") if isinstance(baseline.get("blueprint"), dict) else {}
    lines: list[str] = [
        "# 前端产品操作与代码解剖手册",
        "",
        "> 本手册记录当前已验证的产品操作方式、真实前端实现坐标、API、测试和运行入口。计划内容与当前实现分开呈现。",
        "",
    ]
    lines += _chapter(0, "接手快照与可信范围", [
        f"- 蓝图：`{_scalar(blueprint.get('id'))}` / 版本 `{_scalar(blueprint.get('version'))}` / SHA-256 `{_scalar(blueprint.get('sha256'))}`",
        f"- 维护任务：`{_scalar(snapshot.get('task_id'))}`；review range：`{_scalar(snapshot.get('review_range'))}`",
        f"- 仓库 revision：`{_scalar(snapshot.get('repository_revision'))}`；验证时间：`{_scalar(snapshot.get('verified_at'))}`",
        f"- 触发方式：`{_scalar(snapshot.get('trigger'))}`；已验证模块：`{_scalar(snapshot.get('verified_module_ids'))}`",
        "- 产品含义来自 BP；代码、测试和运行结果说明当前实现。二者不一致时在 drift 章节单独展示。",
    ])
    lines += _chapter(1, "产品目标、角色与业务对象", _table(
        ["类型", "稳定 ID", "名称或目标", "关键关系"],
        [["角色", _identity(item), _summary(item), item.get("permission_ids") or item.get("authority_ids")] for item in actors]
        + [["目标", _identity(item), _summary(item), item.get("acceptance_ids")] for item in goals]
        + [["对象", _identity(item), _summary(item), item.get("states") or item.get("identifiers")] for item in objects]
        + [["规则", _identity(item), _summary(item), item.get("condition") or item.get("effect")] for item in rules],
        "可展示的产品角色、目标、对象或规则",
    ))
    lines += _chapter(2, "端到端流程、任务与成功结果", _table(
        ["稳定 ID", "流程或任务", "触发与前置", "操作与结果", "失败与恢复"],
        [[_identity(item), _summary(item), item.get("trigger_ids") or item.get("preconditions"), item.get("steps") or item.get("success_result"), item.get("failure_ids") or item.get("recovery")] for item in [*processes, *tasks]],
        "流程与任务资料",
    ))
    lines += _chapter(3, "页面、入口与操作状态", _table(
        ["页面 ID", "页面或工作上下文", "入口", "任务", "状态"],
        [[_identity(item), _summary(item), item.get("route") or item.get("entry"), item.get("task_ids"), item.get("state_ids")] for item in pages],
        "计划页面资料",
    ) + ["逐页功能与操作反馈：", ""] + _table(
        ["页面 ID", "信息结构", "工作上下文", "业务与请求状态", "反馈与恢复"],
        [[_identity(item), item.get("information_architecture"), item.get("work_context"), [item.get("business_states"), item.get("request_states")], item.get("feedback_recovery")] for item in page_contracts],
        "逐页 UI/UX 功能资料",
    ))
    lines += _chapter(4, "当前已验证实现总览", _table(
        ["模块", "业务", "任务/页面/状态", "route/code", "API/test/runtime"],
        [[item["id"], item.get("business_ids"), [item.get("task_ids"), item.get("page_ids"), item.get("state_ids")], [item.get("route_ids"), item.get("code_ids")], [item.get("api_ids"), item.get("test_ids"), item.get("runtime_ids")]] for item in modules],
        "已验证模块",
    ))
    lines += _chapter(5, "路由、页面入口与代码坐标", _table(
        ["ID", "类型", "route", "文件", "稳定 symbol", "文件 SHA-256"],
        [[item["id"], item.get("kind"), item.get("route"), item.get("file_path"), f"`{item.get('symbol')}`", item.get("file_sha256")] for item in routes.values()]
        + [[item["id"], item.get("kind"), None, item.get("file_path"), f"`{item.get('symbol')}`", item.get("file_sha256")] for item in coordinates.values()],
        "已验证路由或代码坐标",
    ))
    stateful = [item for item in coordinates.values() if item.get("kind") in {"component", "hook", "store", "schema-or-type", "api-client"}]
    lines += _chapter(6, "组件、状态、类型与数据流", _table(
        ["ID", "职责类型", "文件", "symbol", "所属模块", "验证证据"],
        [[item["id"], item.get("kind"), item.get("file_path"), f"`{item.get('symbol')}`", [module["id"] for module in modules if item["id"] in module.get("code_ids", [])], (item.get("verification_snapshot") or {}).get("evidence_refs")] for item in stateful],
        "组件、状态或类型坐标",
    ))
    lines += _chapter(7, "后端能力与当前 API 使用", _table(
        ["API ID", "操作", "method", "transport", "调用文件/symbol", "证据"],
        [[item["id"], item.get("operation"), item.get("method"), item.get("transport"), [item.get("file_path"), item.get("symbol")], (item.get("verification_snapshot") or {}).get("evidence_refs")] for item in operations.values()],
        "已验证 API 调用",
    ) + ["后端协作状态：", ""] + _table(
        ["feature", "后端权威状态", "前端实现状态", "联调状态", "阻断"],
        [[item.get("feature_id"), item.get("authority_state"), item.get("implementation_state"), (backend.get("handoff_status") or {}).get("integration_ready"), (backend.get("handoff_status") or {}).get("blockers")] for item in _records(backend, "features")],
        "后端机器契约",
    ))
    lines += _chapter(8, "构建、启动与运行入口", _table(
        ["ID", "用途", "命令", "来源文件", "symbol", "运行证据"],
        [[item["id"], item.get("purpose"), item.get("command"), item.get("file_path"), item.get("symbol"), (item.get("verification_snapshot") or {}).get("evidence_refs")] for item in runtime.values()],
        "已验证构建或运行入口",
    ))
    lines += _chapter(9, "测试与验收入口", _table(
        ["测试 ID", "用例", "文件", "symbol", "命令", "结果与证据"],
        [[item["id"], item.get("case"), item.get("file_path"), item.get("symbol"), item.get("command"), item.get("verification_snapshot")] for item in tests.values()],
        "已验证测试或验收入口",
    ) + ["业务验收场景：", ""] + _table(
        ["场景 ID", "Given", "When", "Then", "恢复"],
        [[_identity(item), item.get("given"), item.get("when"), item.get("then"), item.get("recovery")] for item in scenes],
        "业务验收场景",
    ))
    lines += _chapter(10, "双向追溯与变更影响", _table(
        ["关系 ID", "上游", "关系", "下游", "证据状态"],
        [[_identity(item), item.get("source_id"), item.get("relation"), item.get("target_id"), item.get("evidence_state")] for item in edges],
        "追溯关系",
    ))
    planned_slices = [item for item in _records(implementation, "slices") if item.get("status") not in {"complete", "verified"}]
    planned_nodes = [item for item in _records(documents.get("planned:06_traceability-plan.yaml", {}), "nodes") if item.get("coordinate_state") == "planned"]
    lines += _chapter(11, "计划但尚未成为当前实现的内容", _table(
        ["ID", "类型", "状态", "说明", "关联"],
        [[_identity(item), "实施切片", item.get("status"), _summary(item), item.get("scope_ids") or item.get("module_ids")] for item in planned_slices]
        + [[_identity(item), "计划追溯节点", item.get("coordinate_state"), _summary(item), item.get("source_ids") or item.get("target_ids")] for item in planned_nodes],
        "未实现计划；存量 adoption 可能没有计划 sidecar",
    ))
    lines += _chapter(12, "差异、风险与未决事项", [
        "### 已验证用户可见内容、来源与未决阻断",
        "",
        *_table(
            ["内容 ID", "界面位置", "语义类别", "来源", "完成事实", "证据"],
            [[item.get("id"), item.get("surface"), item.get("semantic_class"), [item.get("authority_class"), item.get("data_origin")], item.get("claim_kind"), item.get("evidence_refs")] for item in content_items],
            "当前版本尚未采用 UI 内容真实性地图",
        ),
        "",
        "### 实现差异与风险",
        "",
        *_table(
        ["Drift ID", "状态", "是否阻断", "计划", "当前实现", "后续动作"],
        [[_identity(item), item.get("state"), item.get("blocking"), item.get("planned"), item.get("actual"), item.get("next_action") or item.get("resolution")] for item in drift],
        "登记的实现差异",
        ),
    ])
    lines += _chapter(13, "接手定位索引", [
        f"- 从业务定位实现：模块表中的 business/task/page/state ID → route/code ID → 第 5、6 章文件与 symbol。",
        f"- 从实现判断影响：以第 10 章的 direct-verified 关系向上查业务、向下查 API、测试和运行入口。",
        f"- 当前快照绑定 `{_scalar(snapshot.get('review_range'))}` 与 `{_scalar(snapshot.get('repository_revision'))}`；文件 SHA-256 不一致时该坐标不再代表当前实现。",
        "- 第 11 章只表示尚未实现的计划，第 12 章显示已知差异；两者不属于当前代码事实。",
    ])
    lines += _chapter(14, "智能助手发挥清单", [
        "> 本章只列出工程实现中的智能助手补全与推荐，不把这些内容冒充为业务产品事实。稳定 ID 可用于后续确认、替换或追溯。",
        "",
        *_table(
            ["稳定 ID", "状态", "发挥内容", "采用理由", "影响范围"],
            [[
                _identity(item),
                _decision_status(item.get("status")),
                item.get("decision"),
                item.get("reason"),
                item.get("scope_ids"),
            ] for item in engineering_decisions],
            "登记的智能助手发挥项",
        ),
    ])
    body = "\n".join(lines).rstrip() + "\n"
    if ABSOLUTE_PATH_RE.search(body):
        raise AnatomyV3Error("候选 Anatomy 包含机器绝对路径")
    if any(pattern.search(body) for pattern in SECRET_PATTERNS):
        raise AnatomyV3Error("候选 Anatomy 可能包含秘密")
    return body


def build_candidate(root: Path) -> bytes:
    documents, paths = load_documents(root)
    source_digest = compute_source_digest(root, paths)
    body = _body(documents)
    body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    raw = (
        f"{FRONTMATTER}{GENERATED_MARKER}\n{SOURCE_PREFIX}{source_digest} -->\n"
        f"{BODY_PREFIX}{body_digest} -->\n{BODY_MARKER}{body}"
    ).encode("utf-8")
    issues = validate_bytes(raw, source_digest)
    if issues:
        raise AnatomyV3Error("候选 Anatomy 校验失败：" + "; ".join(issues))
    return raw


def receipt_document(
    documents: dict[str, dict[str, Any]],
    *,
    decision: str,
    source_digest: str,
    anatomy_sha256: str,
    changed_outputs: list[str],
) -> dict[str, Any]:
    """Build the lifecycle-compatible receipt for the Anatomy maintenance lane."""

    snapshot = documents["snapshot"]
    modules = _records(documents["01_code-anatomy.yaml"], "modules")
    affected = sorted(
        _identity(module)
        for module in modules
        if module.get("evidence_state") == "verified"
    )
    return {
        "schema_version": 3,
        "document_type": "frontend-anatomy-sync-receipt",
        "blueprint_sha256": snapshot["blueprint_sha256"],
        "task_id": snapshot["task_id"],
        "review_range": snapshot["review_range"],
        "lane": "anatomy",
        "state": "current",
        "decision": decision,
        "affected_stable_ids": affected,
        "changed_outputs": sorted(set(changed_outputs)),
        "validations": [
            "frontend-anatomy-body-integrity-current",
            "frontend-anatomy-source-digest-current",
            "sidecar-source-digest-current",
            "verified-snapshot-current",
        ],
        "evidence": [
            f"anatomy-sha256:{anatomy_sha256}",
            f"repository-revision:{snapshot['repository_revision']}",
            f"sidecar-sha256:{snapshot['source_digest']}",
            f"source-sha256:{source_digest}",
        ],
        "blockers": [],
        "source_digest": source_digest,
        "anatomy_sha256": anatomy_sha256,
        "repository_revision": snapshot["repository_revision"],
        "verified_at": snapshot["verified_at"],
    }


def resolve_receipt_path(
    root: Path, requested: Path | None, task_id: str
) -> tuple[Path, str]:
    if not TASK_ID_RE.fullmatch(task_id):
        raise AnatomyV3Error(
            "snapshot.task_id 只能包含字母、数字、点、下划线和连字符，最长 128 字符"
        )
    target, relative = resolve_output_path(
        root,
        requested or f"{RECEIPT_ROOT}/{task_id}.yaml",
        allowed_roots=(RECEIPT_ROOT,),
    )
    if target.suffix.casefold() not in {".yaml", ".yml"}:
        raise AnatomyV3Error("Anatomy lane receipt 必须使用 .yaml 或 .yml")
    return target, relative


def _receipt_is_current(
    path: Path,
    documents: dict[str, dict[str, Any]],
    source_digest: str,
    anatomy_sha256: str,
) -> bool:
    if not path.is_file():
        return False
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(value, dict):
        return False
    decision = value.get("decision")
    changed_outputs = value.get("changed_outputs")
    if decision not in {"changed", "already_current"} or not isinstance(changed_outputs, list):
        return False
    expected = receipt_document(
        documents,
        decision=decision,
        source_digest=source_digest,
        anatomy_sha256=anatomy_sha256,
        changed_outputs=[str(item) for item in changed_outputs],
    )
    return path.read_bytes() == canonical_bytes(expected)


def _validate_receipt_payload(payload: bytes) -> None:
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise AnatomyV3Error("Anatomy lane receipt staging 不是有效机器对象") from exc
    if not isinstance(value, dict):
        raise AnatomyV3Error("Anatomy lane receipt staging 根节点必须是对象")


def validate_bytes(raw: bytes, expected_source_digest: str | None = None) -> list[str]:
    issues: list[str] = []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"不是 UTF-8：{exc}"]
    if "\r" in text:
        issues.append("必须使用 LF 换行")
    if text.startswith(FRONTMATTER):
        text = text[len(FRONTMATTER):]
    elif text.startswith("---\n"):
        issues.append("frontmatter 与阶段 1 规范不一致")
    if not text.startswith(GENERATED_MARKER + "\n"):
        issues.append("缺少 v3 生成标记")
    source = re.search(r"^<!-- Source-Digest: ([0-9a-f]{64}) -->$", text, re.M)
    body_hash = re.search(r"^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", text, re.M)
    if not source:
        issues.append("缺少 Source-Digest")
    elif expected_source_digest and source.group(1) != expected_source_digest:
        issues.append("相对当前机器来源已过期")
    if BODY_MARKER not in text:
        issues.append("缺少 BODY marker")
    elif not body_hash:
        issues.append("缺少 Body-SHA256")
    elif hashlib.sha256(text.split(BODY_MARKER, 1)[1].encode("utf-8")).hexdigest() != body_hash.group(1):
        issues.append("正文被直接编辑或损坏")
    for number in range(14):
        if f"## {number}." not in text:
            issues.append(f"缺少第 {number} 章")
    if ABSOLUTE_PATH_RE.search(text):
        issues.append("包含机器绝对路径")
    if any(pattern.search(text) for pattern in SECRET_PATTERNS):
        issues.append("可能包含秘密")
    forbidden = ("目录规范", "命名规范", "代码规范", "frontend-hard-spec 正文", "所有组件必须")
    if any(value in text for value in forbidden):
        issues.append("包含工程规范正文或规范性表述")
    return sorted(set(issues))


def _stage(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=path.parent)
    stage = Path(raw)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return stage


def _is_link_or_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _require_regular_target(path: Path, *, role: str) -> None:
    """Reject directories, links and special nodes before an output is replaced."""

    if not os.path.lexists(path):
        return
    if _is_link_or_junction(path) or not path.is_file():
        raise AnatomyV3Error(f"{role} 必须是普通文件或不存在：{path}")


def _cleanup_regular_temp(path: Path) -> None:
    """Best-effort cleanup that never raises after a successful commit."""

    try:
        if os.path.lexists(path) and not _is_link_or_junction(path) and path.is_file():
            path.unlink()
    except OSError:
        pass


def plan_anatomy_apply(
    root: Path, target: Path, candidate: bytes, adopt: bool
) -> tuple[dict[Path, bytes], list[str]]:
    if target.is_file() and target.read_bytes() == candidate:
        return {}, []
    archive: Path | None = None
    archive_payload: bytes | None = None
    if target.is_file():
        current = target.read_bytes()
        current_is_v3 = current.startswith(
            FRONTMATTER.encode("utf-8") + GENERATED_MARKER.encode("utf-8") + b"\n"
        ) or current.startswith(GENERATED_MARKER.encode("utf-8") + b"\n")
        if current_is_v3:
            issues = validate_bytes(current)
            if issues:
                raise AnatomyV3Error("现有 v3 Anatomy 完整性失败，拒绝覆盖：" + "; ".join(issues))
        elif not adopt:
            raise AnatomyV3Error("目标存在非 v3 Anatomy；存量切换需要显式 --adopt")
        else:
            archive, _ = resolve_output_path(
                root, "outputs/frontend/90_archive/v2/FRONTEND-ANATOMY.md",
                allowed_roots=("outputs/frontend/90_archive/v2",),
            )
            if archive.is_file() and archive.read_bytes() != current:
                raise AnatomyV3Error("adoption 归档位置已有不同内容，拒绝覆盖")
            archive_payload = current

    payloads: dict[Path, bytes] = {}
    changed: list[str] = []
    if archive is not None and archive_payload is not None and not archive.exists():
        payloads[archive] = archive_payload
        changed.append(_safe_rel(archive, root))
    payloads[target] = candidate
    changed.append(_safe_rel(target, root))
    return payloads, changed


def _restore_backups(backups: dict[Path, Path]) -> list[str]:
    """Restore every backup, keeping on disk the ones that could not be restored.

    A backup that fails to move back is the only remaining copy of the prior
    bytes, so it is dropped from *backups* to take it out of the caller's
    cleanup set.  Returns one description per stranded original.
    """

    stranded: list[str] = []
    for target, backup in list(backups.items()):
        if not backup.exists():
            continue
        try:
            os.replace(backup, target)
        except OSError as restore_error:
            backups.pop(target, None)
            stranded.append(f"{target.absolute()} <- {backup.absolute()} ({restore_error})")
    return stranded


def _stranded_message(stranded: list[str]) -> str:
    return (
        "回滚失败：原件未能移回，但字节完好保存在下列备份路径，请手工移回后再重试"
        "（the prior bytes survive at the listed backup paths; restore it manually "
        "before retrying, and do not delete them）: " + "; ".join(stranded)
    )


def atomic_replace_bundle(
    payloads: dict[Path, bytes], *, anatomy_target: Path, receipt_target: Path | None = None
) -> list[Path]:
    """Stage, validate and replace every changed output in one rollback boundary."""

    for path in payloads:
        _require_regular_target(path, role="Anatomy 输出目标")
    changed = {
        path: payload
        for path, payload in payloads.items()
        if not path.is_file() or path.read_bytes() != payload
    }
    if not changed:
        return []
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    replaced: list[Path] = []
    try:
        for path, payload in changed.items():
            stage = _stage(path, payload)
            staged[path] = stage
            if path == anatomy_target and validate_bytes(stage.read_bytes()):
                raise AnatomyV3Error("staging Anatomy 校验失败")
            if receipt_target is not None and path == receipt_target:
                _validate_receipt_payload(stage.read_bytes())
        for path in changed:
            _require_regular_target(path, role="Anatomy 输出目标")
            if os.path.lexists(path):
                descriptor, raw = tempfile.mkstemp(
                    prefix=f".{path.name}.", suffix=".backup", dir=path.parent
                )
                os.close(descriptor)
                backup = Path(raw)
                backup.unlink()
                os.replace(path, backup)
                backups[path] = backup
                try:
                    _require_regular_target(backup, role="Anatomy rollback backup")
                except Exception:
                    os.replace(backup, path)
                    backups.pop(path, None)
                    raise
            os.replace(staged[path], path)
            replaced.append(path)
        return list(changed)
    except Exception as exc:
        for path in reversed(list(changed)):
            if path in replaced:
                path.unlink(missing_ok=True)
        stranded = _restore_backups(backups)
        if stranded:
            raise AnatomyV3Error(_stranded_message(stranded)) from exc
        raise
    finally:
        for stage in staged.values():
            _cleanup_regular_temp(stage)
        for backup in backups.values():
            _cleanup_regular_temp(backup)


def atomic_apply(root: Path, target: Path, candidate: bytes, adopt: bool) -> tuple[str, list[str]]:
    payloads, changed = plan_anatomy_apply(root, target, candidate, adopt)
    if not payloads:
        return "already_current", []
    atomic_replace_bundle(payloads, anatomy_target=target)
    return "changed", changed


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="项目根目录（默认当前目录）")
    parser.add_argument("--output", type=Path, help="正式 Anatomy 路径；仅允许 .trellis/spec/guides/frontend/FRONTEND-ANATOMY.md")
    parser.add_argument(
        "--receipt-output",
        type=Path,
        help=(
            "Anatomy lane receipt 项目相对路径；默认按 snapshot.task_id 写入 "
            "outputs/frontend/20_verified/lane-receipts/anatomy/"
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="原子写入变化的正式 Anatomy 和 lane receipt")
    mode.add_argument("--check", action="store_true", help="只校验正式 Anatomy 和 lane receipt，禁止写入")
    parser.add_argument("--adopt", action="store_true", help="显式归档并接管已有非 v3 Anatomy")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        target, relative = resolve_output_path(
            root, args.output or ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
            allowed_roots=(".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",),
        )
        documents, paths = load_documents(root)
        source_digest = compute_source_digest(root, paths)
        body = _body(documents)
        body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        candidate = (
            f"{FRONTMATTER}{GENERATED_MARKER}\n{SOURCE_PREFIX}{source_digest} -->\n"
            f"{BODY_PREFIX}{body_digest} -->\n{BODY_MARKER}{body}"
        ).encode("utf-8")
        issues = validate_bytes(candidate, source_digest)
        if issues:
            raise AnatomyV3Error("候选 Anatomy 校验失败：" + "; ".join(issues))
        anatomy_sha256 = hashlib.sha256(candidate).hexdigest()
        receipt_target, receipt_relative = resolve_receipt_path(
            root, args.receipt_output, str(documents["snapshot"]["task_id"])
        )
        if args.check:
            if not target.is_file():
                raise AnatomyV3Error("正式 Anatomy 不存在")
            issues = validate_bytes(target.read_bytes(), source_digest)
            if issues or target.read_bytes() != candidate:
                raise AnatomyV3Error("Anatomy check 失败：" + "; ".join(issues or ["当前 bytes 与确定性候选不一致"]))
            if receipt_target is not None and not _receipt_is_current(
                receipt_target, documents, source_digest, anatomy_sha256
            ):
                raise AnatomyV3Error("Anatomy lane receipt 缺失、失配或被直接编辑")
            decision, changed = "already_current", []
        elif args.apply:
            payloads, anatomy_changed = plan_anatomy_apply(root, target, candidate, args.adopt)
            receipt_current = (
                not payloads
                and _receipt_is_current(receipt_target, documents, source_digest, anatomy_sha256)
            )
            if receipt_current:
                decision, changed = "already_current", []
            else:
                receipt_changed_outputs = [*anatomy_changed, str(receipt_relative)]
                receipt = receipt_document(
                    documents,
                    decision="changed",
                    source_digest=source_digest,
                    anatomy_sha256=anatomy_sha256,
                    changed_outputs=receipt_changed_outputs,
                )
                receipt_payload = canonical_bytes(receipt)
                if not receipt_target.is_file() or receipt_target.read_bytes() != receipt_payload:
                    payloads[receipt_target] = receipt_payload
                written = atomic_replace_bundle(
                    payloads,
                    anatomy_target=target,
                    receipt_target=receipt_target,
                )
                changed = sorted(_safe_rel(path, root) for path in written)
                decision = "changed" if changed else "already_current"
        else:
            anatomy_current = target.is_file() and target.read_bytes() == candidate
            receipt_current = (
                anatomy_current
                and _receipt_is_current(receipt_target, documents, source_digest, anatomy_sha256)
            )
            changed = []
            if not anatomy_current:
                changed.append(relative)
            if not receipt_current:
                changed.append(str(receipt_relative))
            changed = sorted(set(changed))
            decision = "already_current" if not changed else "would_change"
        print(json.dumps({
            "ok": True,
            "decision": decision,
            "dry_run": not args.apply and not args.check,
            "path": relative,
            "source_digest": source_digest,
            "sha256": anatomy_sha256,
            "changed_outputs": changed,
            "receipt_path": receipt_relative,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (AnatomyV3Error, ScanError, OutputPathError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
