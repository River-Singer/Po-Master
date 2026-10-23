#!/usr/bin/env python3
"""Scan frontend accessibility across 12 a11y governance dimensions (PR4 a11y).

Covers the 12 a11y governance dimensions from `23-accessibility-protocol.md`:

- semantics HTML / landmarks
- keyboard focus and focus management
- ARIA usage and misuse prevention
- screen reader support (alt, labels, links, live regions)
- color contrast and visual dependencies
- forms, inputs and error association
- dynamic content, notifications and status changes
- responsive zoom, touch targets and reflow
- media, images, animation and reduced-motion
- time limits, sessions and authentication
- readability and cognitive load
- third-party / vendor component a11y matrix

Each dimension exposes 1-6 placeholder scanner categories (63 total) that
default to ``NOT_RUN``. The scanner is runnable today, returns placeholders with
structured metrics and a note explaining what tool to wire in. The a11y gate in
``validate_frontend_delivery._cross_check_a11y`` reads this file and
fail-closes only on ``status=BLOCKED``; ``NOT_RUN`` does not block (mid-stage spec
injection, post-scan measurement).

Output: ``outputs/frontend/20_verified/a11y-scan-results.yaml``. Dry-run by
default; ``--confirm`` writes the results atomically and validates them against
``document-contracts.json``.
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
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
RESULTS_PATH = "outputs/frontend/20_verified/a11y-scan-results.yaml"

# Severity ordering for overall_status. NOT_RUN is the baseline; BLOCKED wins.
_SEVERITY = {"NOT_RUN": 0, "PASS": 1, "WARNING": 2, "BLOCKED": 3}


class A11yScanError(ValueError):
    """Raised when the a11y scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise A11yScanError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise A11yScanError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise A11yScanError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise A11yScanError("document-contracts.json 根节点必须是对象")
    return contracts


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise A11yScanError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - a11y 扫描结果绑定蓝图"
    )


def _placeholder_category(category_id: str, note: str) -> dict[str, Any]:
    return {"id": category_id, "status": "NOT_RUN", "metrics": {}, "note": note}


# Notes reference the category list defined in PR4 research/pr4-a11y-catalog.md.
_A11Y_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("a11y.semantics.landmark-missing", "缺少必要地标或 main 不唯一；建议接入 axe-core / Lighthouse"),
    ("a11y.semantics.heading-skip", "标题层级跳过；建议接入 axe-core / Lighthouse"),
    ("a11y.semantics.div-as-button", "使用 div/span 模拟按钮或链接；建议接入 eslint-plugin-jsx-a11y / axe-core"),
    ("a11y.semantics.bypass-block", "缺少 skip link 或地标跳转；建议接入 axe-core / Lighthouse"),
    ("a11y.keyboard.focus-trap", "键盘被困在弹层/循环中；建议手动键盘 + E2E（Playwright）"),
    ("a11y.keyboard.no-focus-indicator", "可交互元素无可见焦点；建议接入 axe-core / stylelint"),
    ("a11y.keyboard.focus-order-visual-mismatch", "Tab 顺序与视觉顺序不一致；建议手动键盘 + E2E"),
    ("a11y.keyboard.focus-obscured", "焦点被 sticky/浮层遮挡；建议手动 + E2E"),
    ("a11y.keyboard.shortcut-conflict", "字符快捷键未提供禁用/修改；建议静态扫描 + 键盘测试"),
    ("a11y.aria.invalid-role", "使用无效或拼写错误的 role；建议接入 axe-core / eslint-plugin-jsx-a11y"),
    ("a11y.aria.missing-required-attr", "role 缺少 required ARIA 属性；建议接入 axe-core"),
    ("a11y.aria.required-parent-child", "缺少 required parent/children role；建议接入 axe-core"),
    ("a11y.aria.redundant", "原生元素上冗余 ARIA；建议接入 eslint-plugin-jsx-a11y"),
    ("a11y.aria.hidden-focusable", "aria-hidden 包裹可聚焦元素；建议接入 axe-core"),
    ("a11y.aria.deprecated-role", "使用废弃 role；建议接入 axe-core"),
    ("a11y.sr.missing-alt", "信息图像缺少 alt；建议接入 axe-core"),
    ("a11y.sr.unlabeled-control", "表单控件无标签；建议接入 axe-core"),
    ("a11y.sr.empty-button", "按钮无可见文本或可访问名称；建议接入 axe-core"),
    ("a11y.sr.link-text-meaningless", "链接文本无上下文意义；建议接入 axe-core"),
    ("a11y.sr.decorative-image-with-text", "装饰图像被当作信息图像；建议设计审查"),
    ("a11y.visual.color-only-info", "仅用颜色传达关键信息；建议接入 axe-core + 人工审查"),
    ("a11y.visual.contrast-text", "文本对比度低于目标；建议接入 axe-core / Lighthouse"),
    ("a11y.visual.contrast-ui", "非文本元素对比度低于 3:1；建议接入 axe-core"),
    ("a11y.visual.reflow-break", "320px 下出现横向滚动；建议 Lighthouse + 手动"),
    ("a11y.visual.zoom-disabled", "禁止浏览器缩放；建议 Lighthouse"),
    ("a11y.form.unlabeled-input", "输入控件无标签；建议接入 axe-core"),
    ("a11y.form.error-no-identify", "错误未与字段关联；建议手动 + E2E"),
    ("a11y.form.error-no-suggest", "错误未提供纠正建议；建议人工文案 + E2E"),
    ("a11y.form.autocomplete-missing", "缺少 autocomplete 属性；建议接入 axe-core"),
    ("a11y.form.required-no-indicate", "必填未标识；建议静态/E2E"),
    ("a11y.form.group-no-legend", "分组字段缺少 legend；建议接入 axe-core"),
    ("a11y.dynamic.no-live-region", "异步状态未 announce；建议屏幕阅读器 + E2E"),
    ("a11y.dynamic.auto-dismiss-error", "错误通知自动消失；建议 E2E + 人工"),
    ("a11y.dynamic.modal-focus-leak", "弹层焦点泄漏到背景；建议手动键盘 + E2E"),
    ("a11y.dynamic.route-not-announced", "路由切换无读屏宣布；建议屏幕阅读器 + E2E"),
    ("a11y.dynamic.assertive-abuse", "滥用 assertive live region；建议静态扫描"),
    ("a11y.dynamic.hover-context-change", "hover/focus 导致上下文改变；建议手动 + E2E"),
    ("a11y.zoom.viewport-fixed", "viewport 禁止缩放或固定缩放；建议 Lighthouse"),
    ("a11y.zoom.zoom-disabled", "用户无法通过浏览器缩放；建议 Lighthouse"),
    ("a11y.zoom.target-size-under-24", "触控目标小于 24x24 CSS px；建议手动 + E2E"),
    ("a11y.zoom.reflow-overflow", "320px 下出现横向滚动；建议 Lighthouse + 手动"),
    ("a11y.zoom.orientation-locked", "强制锁定设备方向；建议手动"),
    ("a11y.media.missing-alt", "图像缺少 alt；建议接入 axe-core"),
    ("a11y.media.auto-play-no-control", "自动播放媒体无暂停/停止；建议手动 + E2E"),
    ("a11y.media.flashing-content", "内容闪烁频率超过安全阈值；建议工具 + 人工"),
    ("a11y.media.reduced-motion-ignored", "未响应 prefers-reduced-motion；建议 CSS 扫描 + 手动"),
    ("a11y.media.missing-caption", "预录视频缺少字幕；建议手动"),
    ("a11y.media.legacy-blink-marquee", "使用 blink/marquee；建议静态扫描"),
    ("a11y.time.timeout-no-warning", "超时未提前警告或无法延长；建议 E2E"),
    ("a11y.time.data-loss-on-timeout", "超时后未保留已输入数据；建议 E2E"),
    ("a11y.time.captcha-only", "认证依赖唯一认知测试且无替代；建议人工审查"),
    ("a11y.time.reauth-repeats-entry", "重新认证要求重复输入已知信息；建议 E2E"),
    ("a11y.time.paste-blocked", "密码/认证字段禁用粘贴；建议 E2E"),
    ("a11y.readability.lang-missing", "html 缺少 lang；建议 axe-core"),
    ("a11y.readability.lang-part-missing", "局部语言变化未声明；建议 axe-core"),
    ("a11y.readability.context-change-on-focus", "聚焦导致上下文改变；建议手动 + E2E"),
    ("a11y.readability.context-change-on-input", "输入导致上下文改变；建议手动 + E2E"),
    ("a11y.readability.inconsistent-navigation", "导航不一致；建议人工审查"),
    ("a11y.readability.unexplained-abbreviation", "缩写未提供解释；建议人工审查"),
    ("a11y.vendor.known-gap-unaddressed", "第三方组件已知 gap 未规避；建议组件注册表审计"),
    ("a11y.vendor.custom-no-spec", "自造组件缺少 a11y spec；建议组件注册表审计"),
    ("a11y.vendor.a11y-docs-missing", "vendor 组件未引用官方 a11y 文档；建议组件注册表审计"),
    ("a11y.vendor.aria-override-risk", "自定义 ARIA 覆盖 vendor 默认；建议静态扫描 + 人工"),
)


def _overall_status(categories: list[dict[str, Any]]) -> str:
    worst = "NOT_RUN"
    for category in categories:
        status = category.get("status", "NOT_RUN")
        if _SEVERITY.get(status, 0) > _SEVERITY.get(worst, 0):
            worst = status
    return worst


def scan_frontend_a11y(root: Path) -> dict[str, Any]:
    """Run the 63-category a11y scan and return the structured results dict.

    Reads the blueprint baseline for ``blueprint_sha256``. All 63 categories return
    ``NOT_RUN`` placeholders. Does NOT write to disk; use ``--confirm`` via
    :func:`main`.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BASELINE_PATH).parts))
    if not isinstance(baseline, dict):
        raise A11yScanError(
            "blueprint-baseline.yaml 不存在或无法解析 - a11y 扫描结果绑定蓝图，需先 prepare"
        )
    baseline_sha = _baseline_sha(baseline)
    categories = [_placeholder_category(cat_id, note) for cat_id, note in _A11Y_CATEGORIES]
    return {
        "schema_version": 1,
        "document_type": "a11y-scan-results",
        "blueprint_sha256": baseline_sha,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": _overall_status(categories),
        "categories": categories,
        "tooling": {
            "semantics-html": "none (placeholder; hook for axe-core region/bypass/heading-order)",
            "keyboard-focus": "none (placeholder; hook for manual keyboard traversal + Playwright)",
            "aria-usage": "none (placeholder; hook for axe-core aria-* rules + eslint-plugin-jsx-a11y)",
            "screen-reader-support": "none (placeholder; hook for NVDA/JAWS/VoiceOver spot check)",
            "color-contrast-visual": "none (placeholder; hook for axe-core color-contrast + Lighthouse)",
            "form-input-error": "none (placeholder; hook for axe-core label/form-field rules + E2E)",
            "dynamic-content": "none (placeholder; hook for aria-live region tests + Playwright)",
            "responsive-touch": "none (placeholder; hook for Lighthouse + Chrome DevTools 320px/200% audit)",
            "media-animation": "none (placeholder; hook for axe-core video-caption/blink + CSS reduced-motion audit)",
            "time-limits": "none (placeholder; hook for E2E session/timeout scenarios)",
            "readability-cognitive": "none (placeholder; hook for axe-core html-has-lang/valid-lang + UX review)",
            "third-party-vendor": "none (placeholder; hook for component-registry vendor_a11y_ref audit)",
        },
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write a11y-scan-results.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_frontend_a11y(root)
        overall = results["overall_status"]

        if args.confirm:
            contracts = _load_contracts()
            errors = list(validate_document("a11y-scan-results", results, contracts))
            if errors:
                raise A11yScanError("a11y-scan-results 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, RESULTS_PATH)
            except OutputPathError as exc:
                raise A11yScanError(str(exc)) from exc
            payload = _canonical(results)
            resolved.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".stage", dir=resolved.parent)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, resolved)
            finally:
                Path(temporary).unlink(missing_ok=True)

        print(json.dumps({
            "ok": overall != "BLOCKED",
            "dry_run": not args.confirm,
            "overall_status": overall,
            "results": results,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if overall != "BLOCKED" else 1
    except (A11yScanError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
