#!/usr/bin/env python3
"""Scan frontend observability across 6 concern categories (PR1 observability).

Covers the 6 observability test categories owned by the active protocol set:
`31-performance-protocol.md`, `34-monitoring-logging-protocol.md`, and
`40-analytics-protocol.md`:

- **logging**: structured logging coverage (placeholder). Needs log parser/harness.
- **metrics**: RED/USE + core Web Vitals + business metrics (placeholder). Needs APM/RUM integration.
- **tracing**: trace-id propagation (placeholder). Needs distributed trace harness.
- **rum**: Real User Monitoring (placeholder). Needs RUM SDK / Web Vitals library.
- **alerting**: alert coverage and thresholds (placeholder). Needs alert-as-code review.
- **analytics**: analytics event schema and coverage (placeholder). Needs event catalog scanner.

All 6 categories are deliberate placeholder hooks (prd Out of Scope for tooling):
the scanner is runnable today, returns NOT_RUN placeholders with structured
metrics and a note explaining what tool to wire in. The observability gate in
`validate_frontend_delivery._cross_check_observability` reads this file and
fail-closes only on `status=BLOCKED`; `NOT_RUN` does not block (mid-stage spec
injection, post-scan measurement).

Output: `outputs/frontend/20_verified/observability-scan-results.yaml`. Dry-run
by default; `--confirm` writes the results atomically and validates them against
`document-contracts.json`.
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
RESULTS_PATH = "outputs/frontend/20_verified/observability-scan-results.yaml"
OBSERVABILITY_PROTOCOL_SOURCES = (
    "universal:performance-protocol",
    "universal:monitoring-logging-protocol",
    "universal:analytics-protocol",
)

# Severity ordering for overall_status. NOT_RUN is the baseline; BLOCKED wins.
_SEVERITY = {"NOT_RUN": 0, "PASS": 1, "WARNING": 2, "BLOCKED": 3}


class ObservabilityScanError(ValueError):
    """Raised when the observability scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ObservabilityScanError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ObservabilityScanError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ObservabilityScanError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ObservabilityScanError("document-contracts.json 根节点必须是对象")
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
    raise ObservabilityScanError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 可观测性扫描结果绑定蓝图"
    )


def _placeholder_category(category_id: str, note: str) -> dict[str, Any]:
    return {"id": category_id, "status": "NOT_RUN", "metrics": {}, "note": note}


_LOGGING_NOTE = (
    "需接入日志解析或结构化日志 harness：检查日志是否包含 level / trace-id / page / "
    "action / 版本 / 环境，并确认无敏感字段（token / PII / 完整请求原值）"
)
_METRICS_NOTE = (
    "需接入 APM / RUM 工具或性能指标 harness：按页面类型/设备/网络分维度采集 "
    "LCP / INP / CLS / FCP / JS 错误率 / API 错误率等 RED/USE 指标"
)
_TRACING_NOTE = (
    "需接入分布式追踪 harness：验证 API 请求生成/传播 trace-id，并在日志/错误/"
    "breadcrumb 中保持一致"
)
_RUM_NOTE = (
    "需接入 RUM SDK 或 Web Vitals harness：采集真实用户设备、网络、性能和交互指标"
)
_ALERTING_NOTE = (
    "需接入 alert-as-code 或告警配置审查：检查关键错误率/耗时/白屏率是否配置阈值、"
    "负责人、升级策略和静默窗口"
)
_ANALYTICS_NOTE = (
    "需接入埋点事件 catalog 扫描：检查关键用户路径漏斗事件是否包含 event_id / page_id / "
    "action_id / trigger / timestamp / operation_id，并验证去重、同意/授权和分析用途"
)


def _overall_status(categories: list[dict[str, Any]]) -> str:
    worst = "NOT_RUN"
    for category in categories:
        status = category.get("status", "NOT_RUN")
        if _SEVERITY.get(status, 0) > _SEVERITY.get(worst, 0):
            worst = status
    return worst


def scan_frontend_observability(root: Path) -> dict[str, Any]:
    """Run the 6-category observability scan and return the structured results dict.

    Reads the blueprint baseline for ``blueprint_sha256``. All 6 categories return
    ``NOT_RUN`` placeholders. Does NOT write to disk; use ``--confirm`` via
    :func:`main`.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BASELINE_PATH).parts))
    if not isinstance(baseline, dict):
        raise ObservabilityScanError(
            "blueprint-baseline.yaml 不存在或无法解析 - 可观测性扫描结果绑定蓝图，需先 prepare"
        )
    baseline_sha = _baseline_sha(baseline)
    categories = [
        _placeholder_category("logging", _LOGGING_NOTE),
        _placeholder_category("metrics", _METRICS_NOTE),
        _placeholder_category("tracing", _TRACING_NOTE),
        _placeholder_category("rum", _RUM_NOTE),
        _placeholder_category("alerting", _ALERTING_NOTE),
        _placeholder_category("analytics", _ANALYTICS_NOTE),
    ]
    return {
        "schema_version": 1,
        "document_type": "observability-scan-results",
        "blueprint_sha256": baseline_sha,
        "protocol_sources": list(OBSERVABILITY_PROTOCOL_SOURCES),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": _overall_status(categories),
        "categories": categories,
        "tooling": {
            "logging": "none (placeholder; hook for structured log parser)",
            "metrics": "none (placeholder; hook for APM/RUM/Web Vitals)",
            "tracing": "none (placeholder; hook for distributed trace harness)",
            "rum": "none (placeholder; hook for RUM SDK)",
            "alerting": "none (placeholder; hook for alert-as-code review)",
            "analytics": "none (placeholder; hook for event catalog scanner)",
        },
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write observability-scan-results.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_frontend_observability(root)
        overall = results["overall_status"]

        if args.confirm:
            contracts = _load_contracts()
            errors = list(validate_document("observability-scan-results", results, contracts))
            if errors:
                raise ObservabilityScanError("observability-scan-results 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, RESULTS_PATH)
            except OutputPathError as exc:
                raise ObservabilityScanError(str(exc)) from exc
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
    except (ObservabilityScanError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
