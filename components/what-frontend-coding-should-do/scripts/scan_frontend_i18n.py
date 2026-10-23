#!/usr/bin/env python3
"""Scan frontend i18n across 12 concern dimensions (PR3 i18n).

Covers the 12 i18n governance dimensions from `38-internationalization-protocol.md`:

- locale identification and switching
- copy externalization and key naming
- plural / gender / select (ICU MessageFormat)
- date/time/timezone/relative time formatting
- number/currency/percent/unit formatting
- list/collator/search/string comparison
- RTL / LTR and bidirectional text
- text expansion and layout overflow
- image/icon/color cultural adaptation
- translation workflow and dictionary management
- SSR / build-time extraction / hydration consistency
- third-party SDK / backend error / browser native copy

Each dimension exposes 1-4 placeholder scanner categories (45 total) that default to
``NOT_RUN``. The scanner is runnable today, returns placeholders with structured
metrics and a note explaining what tool to wire in. The i18n gate in
``validate_frontend_delivery._cross_check_i18n`` reads this file and
fail-closes only on ``status=BLOCKED``; ``NOT_RUN`` does not block (mid-stage spec
injection, post-scan measurement).

Output: ``outputs/frontend/20_verified/i18n-scan-results.yaml``. Dry-run by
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
RESULTS_PATH = "outputs/frontend/20_verified/i18n-scan-results.yaml"

# Severity ordering for overall_status. NOT_RUN is the baseline; BLOCKED wins.
_SEVERITY = {"NOT_RUN": 0, "PASS": 1, "WARNING": 2, "BLOCKED": 3}


class I18nScanError(ValueError):
    """Raised when the i18n scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise I18nScanError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise I18nScanError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise I18nScanError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise I18nScanError("document-contracts.json 根节点必须是对象")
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
    raise I18nScanError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - i18n 扫描结果绑定蓝图"
    )


def _placeholder_category(category_id: str, note: str) -> dict[str, Any]:
    return {"id": category_id, "status": "NOT_RUN", "metrics": {}, "note": note}


# Notes reference the category list defined in PR3 research/pr3-i18n-catalog.md.
_I18N_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("I18N-01-locale-hardcoded", "检测非 BCP 47 的 locale 字符串、硬编码 locale 判断；建议接入 ESLint / bcp-47 / intl-localematcher"),
    ("I18N-01-locale-no-fallback", "检测无回退链的翻译调用；建议接入 unit test / runtime lint"),
    ("I18N-01-locale-switch-state-loss", "检测切换语言后未保留 URL state；建议接入 E2E / manual checklist"),
    ("I18N-02-copy-hardcoded-literal", "硬编码中文/英文/日文文本；建议接入 i18next-parser / vue-i18n-extract / eslint-plugin-i18n"),
    ("I18N-02-copy-key-by-translation", "用翻译文本当 key；建议接入静态扫描"),
    ("I18N-02-copy-positional-interpolation", "位置占位符 {0}；建议接入静态扫描"),
    ("I18N-02-copy-html-in-translation", "翻译值中内嵌 HTML；建议接入静态扫描 + 安全审查"),
    ("I18N-02-copy-missing-key", "缺失 key 未回退；建议接入 CI extract + runtime"),
    ("I18N-03-messageformat-string-concat", "用字符串拼接代替 plural/select；建议接入 ICU parser lint"),
    ("I18N-03-messageformat-missing-other", "plural/select 缺少 other 分支；建议接入 ICU parser lint"),
    ("I18N-03-messageformat-locale-specific-branch", "硬编码某语言复数分支；建议接入静态扫描"),
    ("I18N-04-datetime-manual-format", "手动拼接日期字符串；建议接入静态扫描"),
    ("I18N-04-datetime-no-timezone", "Intl.DateTimeFormat 未传 timeZone；建议接入静态扫描"),
    ("I18N-04-datetime-locale-string-no-arg", "toLocaleString() 无参；建议接入静态扫描"),
    ("I18N-04-datetime-relative-hardcoded", "硬编码相对时间文案；建议接入静态扫描"),
    ("I18N-05-number-manual-concat", "手动拼接货币/单位符号；建议接入静态扫描"),
    ("I18N-05-number-hardcoded-separator", "硬编码小数点/千分位；建议接入静态扫描"),
    ("I18N-05-number-currency-code-invalid", "非 ISO 4217 货币代码；建议接入静态扫描"),
    ("I18N-05-number-sort-on-formatted", "对格式化字符串排序/计算；建议接入静态扫描 + test"),
    ("I18N-06-list-manual-join", "手动 join(', ') 列表；建议接入静态扫描"),
    ("I18N-06-sort-byte-order", "默认 sort() 无 collator；建议接入静态扫描 + test"),
    ("I18N-06-search-ascii-regex", "正则只用 [a-zA-Z]；建议接入静态扫描"),
    ("I18N-06-string-locale-case-misuse", "toLowerCase() 用于搜索；建议接入静态扫描"),
    ("I18N-07-rtl-physical-direction", "使用 margin-left/right 等物理方向；建议接入 stylelint + CSS audit"),
    ("I18N-07-rtl-hardcoded-ltr", "硬编码 dir=\"ltr\" 或 textAlign:left；建议接入静态扫描"),
    ("I18N-07-rtl-icon-no-flip", "RTL 下方向图标未翻转；建议接入视觉回归 / manual"),
    ("I18N-07-rtl-bidi-missing", "动态文本未隔离；建议接入静态扫描"),
    ("I18N-08-layout-fixed-width-text", "文案容器无弹性宽度；建议接入 stylelint / visual"),
    ("I18N-08-layout-no-wrap-policy", "未定义换行/截断策略；建议接入 stylelint"),
    ("I18N-08-layout-assumes-compact", "按中文长度硬编码尺寸；建议接入 visual regression"),
    ("I18N-09-culture-image-with-text", "图片含不可翻译文字；建议接入设计审查"),
    ("I18N-09-culture-hardcoded-holiday", "硬编码单一文化节日；建议接入静态扫描"),
    ("I18N-09-culture-icon-no-label", "图标无文本标签；建议接入 a11y + i18n audit"),
    ("I18N-09-culture-metric-imperial-assumption", "硬编码单位换算；建议接入静态扫描"),
    ("I18N-10-dict-missing-source", "新增 key 无 source 文案；建议接入 CI extract"),
    ("I18N-10-dict-unreviewed-in-prod", "未 review 翻译入生产；建议接入翻译平台 API"),
    ("I18N-10-dict-monolithic-file", "单文件未拆分命名空间；建议接入静态扫描"),
    ("I18N-10-dict-lockfile-out-of-sync", "lockfile 与源码不同步；建议接入 CI diff"),
    ("I18N-11-ssr-navigator-in-server", "服务端代码读取 navigator.language；建议接入静态扫描"),
    ("I18N-11-ssr-hydrate-mismatch", "hydration 前后文案/格式不一致；建议接入 E2E / console 告警"),
    ("I18N-11-ssr-runtime-fs-read", "运行时读取翻译文件；建议接入静态扫描"),
    ("I18N-12-vendor-raw-backend-message", "直接展示后端 message；建议接入错误码映射 lint"),
    ("I18N-12-vendor-unlocalized-third-party", "第三方组件未传 locale；建议接入配置审计"),
    ("I18N-12-vendor-rtl-incompatible", "引入不支持 RTL 的第三方组件；建议接入第三方矩阵审查"),
    ("I18N-12-vendor-browser-native-text", "依赖浏览器原生文案；建议接入 manual checklist"),
)


def _overall_status(categories: list[dict[str, Any]]) -> str:
    worst = "NOT_RUN"
    for category in categories:
        status = category.get("status", "NOT_RUN")
        if _SEVERITY.get(status, 0) > _SEVERITY.get(worst, 0):
            worst = status
    return worst


def scan_frontend_i18n(root: Path) -> dict[str, Any]:
    """Run the 43-category i18n scan and return the structured results dict.

    Reads the blueprint baseline for ``blueprint_sha256``. All 43 categories return
    ``NOT_RUN`` placeholders. Does NOT write to disk; use ``--confirm`` via
    :func:`main`.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BASELINE_PATH).parts))
    if not isinstance(baseline, dict):
        raise I18nScanError(
            "blueprint-baseline.yaml 不存在或无法解析 - i18n 扫描结果绑定蓝图，需先 prepare"
        )
    baseline_sha = _baseline_sha(baseline)
    categories = [_placeholder_category(cat_id, note) for cat_id, note in _I18N_CATEGORIES]
    return {
        "schema_version": 1,
        "document_type": "i18n-scan-results",
        "blueprint_sha256": baseline_sha,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": _overall_status(categories),
        "categories": categories,
        "tooling": {
            "locale": "none (placeholder; hook for bcp-47 / intl-localematcher / i18next config audit)",
            "copy": "none (placeholder; hook for i18next-parser / vue-i18n-extract / eslint-plugin-i18n)",
            "messageformat": "none (placeholder; hook for ICU MessageFormat parser lint)",
            "datetime": "none (placeholder; hook for Intl.DateTimeFormat usage audit)",
            "number": "none (placeholder; hook for Intl.NumberFormat usage audit)",
            "list": "none (placeholder; hook for Intl.ListFormat / Intl.Collator audit)",
            "rtl": "none (placeholder; hook for rtlcss / stylelint logical properties audit)",
            "layout": "none (placeholder; hook for visual regression / longest translation test)",
            "culture": "none (placeholder; hook for design review / cultural adaptation checklist)",
            "dict": "none (placeholder; hook for Crowdin/Lokalise/Phrase CI integration)",
            "ssr": "none (placeholder; hook for Nuxt i18n / Next.js Intl / react-intl SSR audit)",
            "vendor": "none (placeholder; hook for third-party locale config / error-key-registry audit)",
        },
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write i18n-scan-results.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_frontend_i18n(root)
        overall = results["overall_status"]

        if args.confirm:
            contracts = _load_contracts()
            errors = list(validate_document("i18n-scan-results", results, contracts))
            if errors:
                raise I18nScanError("i18n-scan-results 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, RESULTS_PATH)
            except OutputPathError as exc:
                raise I18nScanError(str(exc)) from exc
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
    except (I18nScanError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
