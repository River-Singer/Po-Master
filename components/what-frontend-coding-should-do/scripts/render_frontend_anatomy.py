#!/usr/bin/env python3
"""将侧车源确定性渲染为 .trellis/spec/guides/frontend/FRONTEND-ANATOMY.md。"""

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
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from _guide_frontmatter import render_frontmatter
from output_path_policy import OutputPathError, resolve_output_path
from validate_frontend_anatomy import (
    BODY_MARKER,
    compute_source_digest,
    load_anatomy,
    validate_generated_bytes,
    validate_source_tree,
)


FRONTMATTER = render_frontmatter(
    guide_id="guide:frontend:anatomy",
    owner="what-frontend-coding-should-do",
    authority="canonical",
    status="verified",
)


STATUS_LABELS = {
    "current": "当前",
    "intended": "预期",
    "gap": "缺口",
    "conflict": "冲突",
    "deprecated": "已弃用",
}
CONFIDENCE_LABELS = {
    "verified": "已验证",
    "confirmed": "已确认",
    "inferred": "推断",
    "unverified": "未验证",
}
VERIFICATION_STATUS_LABELS = {
    "not-run": "未运行",
    "passed": "通过",
    "failed": "失败",
    "blocked": "受阻",
    "source-reviewed": "已审查来源",
    "source-reviewed-with-gaps": "已审查来源但仍有缺口",
}
AUTHORITY_LABELS = {
    "authoritative": "权威来源",
    "approved-input": "已批准输入",
    "observed": "已观察",
    "inferred": "推断",
    "observed-callsite": "已观察调用点",
}
SOURCE_TYPE_LABELS = {
    "initialization": "初始化",
    "repository-scan": "仓库扫描",
    "repository": "仓库",
    "product-requirements": "产品需求",
    "product-decision": "产品决策",
    "api-contract": "接口契约",
    "design-evidence": "设计证据",
    "runtime-observation": "运行时观察",
    "test-evidence": "测试证据",
    "manual-review": "人工审查",
}


def _text(value: Any, default: str = "未记录") -> str:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _cell(value: Any) -> str:
    return _text(value).replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")


def _sorted(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((item for item in items if isinstance(item, dict)), key=lambda x: str(x.get("id", "")))


def _list(items: Any, empty: str = "暂无已确认条目。") -> list[str]:
    if not isinstance(items, list) or not items:
        return [f"- {empty}"]
    result = []
    for item in items:
        if isinstance(item, dict):
            label = item.get("title") or item.get("name") or item.get("id") or _text(item)
            detail = item.get("description") or item.get("purpose") or item.get("value")
            suffix = f" — {_text(detail)}" if detail else ""
            result.append(f"- {_text(label)}{suffix}")
        else:
            result.append(f"- {_text(item)}")
    return result


def _table(headers: list[str], rows: list[list[Any]], empty: str = "暂无已确认条目。") -> list[str]:
    if not rows:
        return [empty]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return lines


def _localized_label(value: Any, labels: dict[str, str], unknown: str) -> str:
    if value is None or value == "":
        return "未记录"
    text = str(value)
    if text in labels:
        return labels[text]
    if any("\u3400" <= character <= "\u9fff" for character in text):
        return text
    return unknown


def _authority_and_version(entity: dict[str, Any]) -> str:
    return (
        f"负责人：{_text(entity.get('owner'))}；"
        f"版本：{_text(entity.get('version'))}；"
        f"权威方：{_localized_label(entity.get('authority'), AUTHORITY_LABELS, '未识别的权威类型')}"
    )


def _badge(entity: dict[str, Any]) -> str:
    status_value = str(entity.get("status", ""))
    confidence_value = str(entity.get("confidence", ""))
    status = _localized_label(status_value, STATUS_LABELS, "未识别状态")
    confidence = _localized_label(confidence_value, CONFIDENCE_LABELS, "未识别置信度")
    verified = _text(entity.get("last_verified_at"), "未验证")
    sources = "、".join(str(value) for value in entity.get("sources", [])) or "无"
    owner = f"；负责人：{_text(entity.get('owner'))}" if entity.get("owner") else ""
    return f"**{status}** · {confidence} · 来源：{sources} · 验证时间：{verified}{owner}"


def _document(data: dict[str, Any], source_digest: str) -> bytes:
    index = data.get("index.yaml", {})
    product_doc = data.get("product.yaml", {})
    product_meta = product_doc.get("meta", {})
    product = product_doc.get("product", {})
    snapshot = product_doc.get("snapshot", {})
    roles_doc = data.get("roles.yaml", {})
    journeys_doc = data.get("journeys.yaml", {})
    runtime = data.get("runtime.yaml", {})
    route_doc = data.get("route-map.yaml", {})
    code_doc = data.get("code-map.yaml", {})
    api_doc = data.get("api-map.yaml", {})
    test_doc = data.get("test-map.yaml", {})
    verification = data.get("latest-verification.yaml", {})
    source_doc = data.get("sources.yaml", {})
    document = index.get("document", {})

    features: list[dict[str, Any]] = []
    for rel, value in data.items():
        if not rel.startswith("features/") or rel == "features/index.yaml" or not rel.endswith(".yaml"):
            continue
        if isinstance(value, dict) and isinstance(value.get("features"), list):
            features.extend(item for item in value["features"] if isinstance(item, dict))
        elif isinstance(value, dict):
            features.append(value)
    features = _sorted(features)
    roles = _sorted(roles_doc.get("roles", []))
    journeys = _sorted(journeys_doc.get("journeys", []))
    routes = _sorted(route_doc.get("routes", []))
    codes = _sorted(code_doc.get("entries", []))
    apis = _sorted(api_doc.get("operations", []))
    tests = _sorted(test_doc.get("tests", []))
    sources = _sorted(source_doc.get("sources", []))

    lines: list[str] = []
    title = _text(document.get("title"), "前端产品解剖手册")
    product_name = _text(document.get("product_name") or product.get("name"), "待确认产品")
    lines.extend([f"# {product_name}: {title}", ""])

    lines.extend(["## 0. 文档快照与可信边界", "", _badge(product_meta), ""])
    lines.extend(
        _table(
            ["项目", "内容"],
            [
                ["适用范围", document.get("applies_to") or snapshot.get("applies_to")],
                ["最近事实验证时间", verification.get("last_verified_at")],
                [
                    "验证状态",
                    _localized_label(
                        verification.get("status"),
                        VERIFICATION_STATUS_LABELS,
                        "未识别的验证状态",
                    ),
                ],
                ["已覆盖范围", snapshot.get("coverage")],
                ["未覆盖范围", snapshot.get("not_covered")],
            ],
        )
    )
    lines.extend(["", "状态图例：当前实现 · 预期行为 · 缺口 · 冲突 · 已弃用。", ""])
    lines.extend(["### 当前最高风险", "", *_list(snapshot.get("highest_risks"), "尚未记录风险。"), ""])

    lines.extend(["## 1. 产品概览", ""])
    narrative_ref = index.get("narratives", {}).get("product_overview", "narratives/product-overview.md")
    narrative = data.get(narrative_ref, "尚未记录产品说明。").strip()
    lines.extend([narrative, "", f"**目标：** {_text(product.get('goal'))}", ""])
    lines.extend(["### 范围", "", *_list(product.get("scope")), "", "### 范围之外", "", *_list(product.get("out_of_scope")), ""])
    lines.extend(
        [
            "### 角色",
            "",
            *_table(
                ["标识", "角色", "职责", "状态与证据"],
                [[r.get("id"), r.get("name"), r.get("purpose"), _badge(r)] for r in roles],
            ),
            "",
            "### 关键旅程",
            "",
            *_table(
                ["标识", "旅程", "触发条件", "可观察结果", "状态与证据"],
                [[j.get("id"), j.get("title"), j.get("trigger"), j.get("outcome"), _badge(j)] for j in journeys],
            ),
            "",
        ]
    )

    lines.extend(["## 2. 五分钟导航与本地启动", "", _badge(runtime.get("meta", {})), ""])
    lines.extend(["### 当前技术栈", "", *_list(runtime.get("technology")), ""])
    lines.extend(
        _table(
            ["用途", "命令", "工作目录", "证据"],
            [[c.get("purpose"), c.get("command"), c.get("cwd", "."), c.get("source")] for c in runtime.get("commands", []) if isinstance(c, dict)],
        )
    )
    lines.extend(["", "### 环境变量（仅名称）", ""])
    lines.extend(
        _table(
            ["名称", "用途", "是否必需", "安全获取渠道"],
            [[e.get("name"), e.get("purpose"), e.get("required"), e.get("acquisition")] for e in runtime.get("environment_variables", []) if isinstance(e, dict)],
        )
    )
    lines.extend(["", "### 本地地址与身份认证", "", *_list(runtime.get("local_urls")), "", *_list(runtime.get("authentication")), ""])
    lines.extend(["### 启动诊断", "", *_list(runtime.get("startup_diagnostics")), ""])

    lines.extend(["## 3. 应用外壳、导航与路由", ""])
    lines.extend(
        _table(
            ["标识", "路由", "页面", "入口", "角色", "功能", "状态与证据"],
            [
                [r.get("id"), r.get("route"), r.get("page"), r.get("entry"), r.get("role_ids"), r.get("feature_ids"), _badge(r)]
                for r in routes
            ],
        )
    )
    lines.append("")

    lines.extend(["## 4. 角色、权限与可见性", ""])
    lines.extend(
        _table(
            ["角色", "可见功能或路由", "操作", "无权访问时的行为", "边界"],
            [
                [r.get("name"), r.get("feature_ids") or r.get("route_ids"), r.get("operations"), r.get("no_access_behavior"), r.get("authorization_boundary")]
                for r in roles
            ],
        )
    )
    lines.append("")

    lines.extend(["## 5. 功能目录与解剖", ""])
    if not features:
        lines.extend(["尚无已确认的功能解剖；这是一个明确的交接缺口。", ""])
    for feature in features:
        feature_id = _text(feature.get("id"))
        title_value = _text(feature.get("title"), feature_id)
        lines.extend([f"### {feature_id}: {title_value}", "", _badge(feature), ""])
        narrative_text = data.get(f"narratives/features/{feature_id}.md")
        if isinstance(narrative_text, str) and narrative_text.strip():
            lines.extend([narrative_text.strip(), ""])
        lines.extend(
            _table(
                ["维度", "当前记录"],
                [
                    ["用途", feature.get("purpose")],
                    ["成功结果", feature.get("success_result")],
                    ["入口与角色", {"route_ids": feature.get("route_ids", []), "role_ids": feature.get("role_ids", [])}],
                    ["用户步骤", feature.get("steps")],
                    ["页面区域", feature.get("regions")],
                    ["字段与语义", feature.get("fields")],
                    ["状态", feature.get("states")],
                    ["网址行为", feature.get("url_state")],
                    ["权限", feature.get("permissions")],
                    ["数据流", feature.get("data_flow")],
                    ["代码、接口与测试", {"code": feature.get("code_ids", []), "api": feature.get("api_ids", []), "tests": feature.get("test_ids", [])}],
                    ["当前实现", feature.get("current_implementation")],
                    ["预期行为", feature.get("intended_behavior")],
                    ["缺口或冲突", feature.get("gaps")],
                    ["已知问题", feature.get("known_issues")],
                    ["变更影响", feature.get("impact")],
                ],
            )
        )
        lines.append("")

    lines.extend(["## 6. 前端共享能力", ""])
    lines.extend(
        _table(
            ["标识或名称", "当前行为", "使用方", "状态与证据"],
            [
                [c.get("id") or c.get("name"), c.get("description") or c.get("current_behavior"), c.get("feature_ids"), _badge(c) if c.get("id") else "已记录的产品事实"]
                for c in product_doc.get("shared_capabilities", [])
                if isinstance(c, dict)
            ],
        )
    )
    lines.append("")

    lines.extend(["## 7. 数据、状态与事件流", ""])
    lines.extend(
        _table(
            ["标识或名称", "触发条件", "流程", "受影响功能"],
            [
                [f.get("id") or f.get("name"), f.get("trigger"), f.get("flow") or f.get("description"), f.get("feature_ids")]
                for f in product_doc.get("data_flows", [])
                if isinstance(f, dict)
            ],
        )
    )
    lines.append("")

    lines.extend(["## 8. 接口与外部依赖", ""])
    lines.extend(
        _table(
            ["标识", "操作或契约", "传输方式", "功能", "权威方与版本", "状态与证据"],
            [
                [
                    a.get("id"),
                    a.get("operation_id") or a.get("contract_id"),
                    a.get("method") or a.get("transport"),
                    a.get("feature_ids"),
                    _authority_and_version(a),
                    _badge(a),
                ]
                for a in apis
            ],
        )
    )
    lines.extend(["", "### 外部依赖", "", *_list(api_doc.get("external_dependencies")), ""])

    lines.extend(["## 9. 代码库地图", ""])
    lines.extend(
        _table(
            ["标识", "产品概念", "路径", "导出或符号", "功能", "状态与证据"],
            [[c.get("id"), c.get("concept") or c.get("kind"), c.get("path"), c.get("export") or c.get("symbol"), c.get("feature_ids"), _badge(c)] for c in codes],
        )
    )
    lines.append("")

    lines.extend(["## 10. 测试、质量与可观测性入口", ""])
    lines.extend(
        _table(
            ["标识", "类型", "路径或用例", "功能", "状态与证据"],
            [[t.get("id"), t.get("kind"), t.get("path") or t.get("case"), t.get("feature_ids"), _badge(t)] for t in tests],
        )
    )
    lines.extend(["", "### 测试命令", "", *_list(test_doc.get("commands")), "", "### 持续集成与可观测性", "", *_list(test_doc.get("ci")), "", *_list(test_doc.get("observability")), ""])

    lines.extend(["## 11. 构建、发布与运行时诊断", ""])
    lines.extend(["### 构建与发布事实", "", *_list(runtime.get("build_release")), "", "### 运行时诊断", "", *_list(runtime.get("runtime_diagnostics")), ""])

    lines.extend(["## 12. 变更影响与维护状态", "", "### 当前变更", ""])
    lines.extend([*_list(product_doc.get("changes")), "", "### 已知问题", "", *_list(product_doc.get("known_issues")), ""])
    flagged = [f for f in features if f.get("status") in {"gap", "conflict", "deprecated"}]
    lines.extend(
        _table(
            ["功能", "状态", "负责人", "影响或下一步"],
            [
                [
                    f.get("id"),
                    _localized_label(f.get("status"), STATUS_LABELS, "未识别状态"),
                    f.get("owner"),
                    f.get("impact") or f.get("gaps"),
                ]
                for f in flagged
            ],
        )
    )
    lines.append("")

    lines.extend(["## 13. 附录与可追溯性", "", "### 功能坐标索引", ""])
    lines.extend(
        _table(
            ["功能", "路由", "代码", "接口", "测试", "来源"],
            [[f.get("id"), f.get("route_ids"), f.get("code_ids"), f.get("api_ids"), f.get("test_ids"), f.get("sources")] for f in features],
        )
    )
    lines.extend(["", "### 来源", ""])
    lines.extend(
        _table(
            ["标识", "类型", "引用", "权威方", "版本或摘要", "最近验证时间"],
            [
                [
                    s.get("id"),
                    _localized_label(s.get("type"), SOURCE_TYPE_LABELS, "未识别的来源类型"),
                    s.get("ref"),
                    _localized_label(s.get("authority"), AUTHORITY_LABELS, "未识别的权威类型"),
                    s.get("version") or s.get("sha256"),
                    s.get("last_verified_at"),
                ]
                for s in sources
            ],
        )
    )
    lines.extend(["", f"侧车源摘要：`{source_digest}`", ""])

    body = "\n".join(lines).rstrip() + "\n"
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    header = (
        FRONTMATTER
        + "<!-- 由 PoMaster what-frontend-coding-should-do 生成；请勿编辑 -->\n"
        "<!-- 可编辑源：outputs/frontend-anatomy/** -->\n"
        f"<!-- Source-Digest: {source_digest} -->\n"
        f"<!-- Body-SHA256: {body_hash} -->\n"
        f"{BODY_MARKER}"
    )
    return (header + body).encode("utf-8")


def render(project_root: Path, source_root: Path, output_path: Path) -> dict[str, Any]:
    issues = validate_source_tree(source_root, project_root)
    if issues:
        raise ValueError("源数据验证失败：\n- " + "\n- ".join(issues))
    source_digest = compute_source_digest(source_root)
    data = load_anatomy(source_root)
    candidate = _document(data, source_digest)
    candidate_issues = validate_generated_bytes(candidate, source_digest)
    if candidate_issues:
        raise ValueError("候选内容验证失败：\n- " + "\n- ".join(candidate_issues))

    if output_path.exists():
        current = output_path.read_bytes()
        current_integrity = validate_generated_bytes(current, allow_legacy_header=True)
        if current_integrity:
            raise ValueError("现有生成手册未通过完整性保护：\n- " + "\n- ".join(current_integrity))
        if current == candidate:
            return {"changed": False, "output": str(output_path), "source_digest": source_digest}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".FRONTEND-ANATOMY.", suffix=".tmp", dir=output_path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(candidate)
            handle.flush()
            os.fsync(handle.fileno())
        staged_issues = validate_generated_bytes(temporary.read_bytes(), source_digest)
        if staged_issues:
            raise ValueError("暂存手册验证失败：\n- " + "\n- ".join(staged_issues))
        os.replace(temporary, output_path)
        temporary = None
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return {"changed": True, "output": str(output_path), "source_digest": source_digest}


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    project_root = args.project_root.resolve()
    source_root = (args.source_root or project_root / "outputs" / "frontend-anatomy").resolve()
    try:
        output_path, output_relative = resolve_output_path(
            project_root,
            args.output or ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
            allowed_roots=(".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",),
        )
        result = render(project_root, source_root, output_path)
        result["output"] = output_relative
    except (OSError, ValueError, OutputPathError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
