#!/usr/bin/env python3
"""Scan frontend performance across 5 test classes (PR6 §24 性能工程全量).

Covers the 5 performance test classes from ``doc/log-20260806.md`` §四:

- **bundle**: reads the build output (``dist/``) bundle size + chunk count when
  present and compares against ``performance-budget.yaml`` (PR5 §21). No build
  output -> ``NOT_RUN`` placeholder ("未构建").
- **browser-runtime** (FCP/LCP/TTI/CLS/INP/Long Task): placeholder hook
  designed to accept Playwright/Lighthouse/Chrome DevTools Protocol; defaults to
  ``NOT_RUN`` ("需接入浏览器测试工具").
- **memory** (detached DOM / listener / store residual / websocket): placeholder
  hook for DevTools memory snapshot; defaults to ``NOT_RUN``.
- **big-data** (1k/10k/50k node open/edit/scroll FPS/memory): placeholder hook
  for large-dataset testing; defaults to ``NOT_RUN``.
- **weak-network** (Fast 3G / Slow 4G / latency / loss): placeholder hook for
  network throttling; defaults to ``NOT_RUN``.

Heavy browser tooling (Playwright/Lighthouse/puppeteer/Chrome DevTools Protocol)
is a deliberate out-of-scope dependency (prd Out of Scope): the 4 browser-driven
classes are designed as hooks that return a ``NOT_RUN`` placeholder so the
scanner is runnable today, while the bundle class does real measurement. The
placeholder results are structured (status / metrics / note) so a future tool
integration only fills in ``metrics`` + flips ``status``.

Output: ``outputs/frontend/20_verified/performance-test-results.yaml``. Dry-run
by default; ``--confirm`` writes the results atomically and validates them
against ``document-contracts.json``. The performance gate
(``validate_frontend_delivery._cross_check_performance``) reads this file +
``performance-budget.yaml`` and fail-closes only on ``status=BLOCKED`` (over
budget); ``NOT_RUN`` does not block (未跑不阻断).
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
PERFORMANCE_BUDGET_PATH = "outputs/frontend/10_planned/performance-budget.yaml"
RESULTS_PATH = "outputs/frontend/20_verified/performance-test-results.yaml"

# Build output directories searched in order (Vite/webpack/Nuxt). The first one
# that exists wins; projects with a custom out dir configure it at the build
# tool level and the bundle class reports NOT_RUN until it lands in one of these.
_DIST_CANDIDATES = ("dist", "build", ".output", "out")

# Severity ordering for overall_status. NOT_RUN is the baseline; BLOCKED wins.
_SEVERITY = {"NOT_RUN": 0, "PASS": 1, "WARNING": 2, "BLOCKED": 3}

# Parse a human size string ("500KB", "2MB", "1.5MB", "300") into bytes.
_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)?\s*$", re.IGNORECASE)
_SIZE_MULT = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}


class PerformanceScanError(ValueError):
    """Raised when the performance scan cannot proceed."""


# --- loading helpers --------------------------------------------------------

def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise PerformanceScanError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise PerformanceScanError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PerformanceScanError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise PerformanceScanError("document-contracts.json 根节点必须是对象")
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
    raise PerformanceScanError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 性能测试结果绑定蓝图"
    )


# --- size parsing / formatting ---------------------------------------------

def parse_size_to_bytes(value: Any) -> int | None:
    """Parse a human size string ("500KB", "2MB", "1.5MB", "300") into bytes.

    Returns ``None`` when the value is not a parseable size (e.g. a TODO
    placeholder, empty, or a non-numeric string). A bare number is treated as
    bytes. Case-insensitive unit.
    """
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str) or not value.strip():
        return None
    match = _SIZE_RE.match(value)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "B").upper()
    return int(number * _SIZE_MULT[unit])


def format_bytes(num_bytes: int) -> str:
    """Format a byte count as a compact human string (KB/MB, 1 decimal)."""
    if num_bytes < 1024:
        return f"{num_bytes}B"
    if num_bytes < 1024 ** 2:
        return f"{num_bytes / 1024:.1f}KB"
    if num_bytes < 1024 ** 3:
        return f"{num_bytes / 1024 ** 2:.1f}MB"
    return f"{num_bytes / 1024 ** 3:.2f}GB"


# --- bundle measurement -----------------------------------------------------

def _find_dist(root: Path) -> Path | None:
    """Return the first existing build output directory, or None."""
    for candidate in _DIST_CANDIDATES:
        path = root / candidate
        if path.is_dir():
            return path
    return None


def _measure_bundle(dist_dir: Path) -> dict[str, Any]:
    """Measure total JS bytes + chunk count from a build output directory.

    Recursively collects ``*.js`` files (excluding ``*.js.map`` source maps and
    ``node_modules``). ``chunk_count`` is a file-count proxy - true chunk /
    duplicate-dependency analysis needs the bundle analyzer tool (noted in the
    result). Returns ``dist_present=True`` with zeroed metrics when the dir has
    no JS files.
    """
    js_files: list[Path] = []
    for path in sorted(dist_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix != ".js":
            continue
        if "node_modules" in path.parts or "__pycache__" in path.parts:
            continue
        if path.name.endswith(".map"):
            continue
        js_files.append(path)
    total_bytes = sum(p.stat().st_size for p in js_files)
    return {
        "dist_present": True,
        "dist_path": dist_dir.name + "/",
        "total_js_bytes": total_bytes,
        "total_js_display": format_bytes(total_bytes),
        "chunk_count": len(js_files),
        "duplicate_dependencies": "TODO: 需 bundle analyzer（vite-bundle-analyzer / webpack-bundle-analyzer）",
    }


def evaluate_bundle_budget(
    budget_max: Any, budget_unit: Any, total_js_bytes: int
) -> tuple[str, str]:
    """Compare measured raw bundle bytes against the budget's initial_load.js max.

    Returns ``(status, note)``. ``BLOCKED`` only when the budget is a raw (or
    unit-less) size and the raw measurement exceeds it. When the budget is
    gzip-qualified (the PR5 default) and we only have raw bytes, the comparison
    is apples-to-oranges -> ``WARNING`` (does not fail-close) with a note that
    precise gzip comparison needs the bundle analyzer.
    """
    max_bytes = parse_size_to_bytes(budget_max)
    if max_bytes is None:
        return "WARNING", f"已采集 bundle 原始大小 {format_bytes(total_js_bytes)}，但预算 max={budget_max!r} 无法解析为字节数"
    unit = str(budget_unit or "").strip().lower()
    actual_display = format_bytes(total_js_bytes)
    budget_display = str(budget_max)
    if total_js_bytes > max_bytes:
        if unit == "gzip":
            return (
                "WARNING",
                f"bundle 原始 JS {actual_display} 超过 gzip 预算 {budget_display}（原始大小 vs gzip 口径，精确对比需 bundle analyzer）",
            )
        return (
            "BLOCKED",
            f"bundle 总 JS {actual_display} 超过预算 {budget_display}",
        )
    return "PASS", f"bundle 总 JS {actual_display} 在预算 {budget_display} 内"


def _bundle_category(root: Path, budget: dict[str, Any] | None) -> dict[str, Any]:
    """Build the bundle category: measure dist + compare against budget."""
    dist_dir = _find_dist(root)
    if dist_dir is None:
        return {
            "id": "bundle",
            "status": "NOT_RUN",
            "metrics": {"dist_present": False},
            "note": "未构建：未发现 dist/build/.output/out 目录（构建后可采集 bundle 大小/chunk 数）",
        }
    metrics = _measure_bundle(dist_dir)
    initial_load = budget.get("initial_load") if isinstance(budget, dict) else None
    js_budget = initial_load.get("js") if isinstance(initial_load, dict) else None
    if not isinstance(js_budget, dict):
        return {
            "id": "bundle",
            "status": "PASS",
            "metrics": metrics,
            "note": f"已采集 bundle 指标（{metrics['chunk_count']} 个 JS 文件，{metrics['total_js_display']}）；未发现 performance-budget.yaml 的 initial_load.js 预算可对比",
        }
    status, note = evaluate_bundle_budget(
        js_budget.get("max"), js_budget.get("unit"), metrics["total_js_bytes"]
    )
    return {"id": "bundle", "status": status, "metrics": metrics, "note": note}


def _placeholder_category(category_id: str, note: str) -> dict[str, Any]:
    return {"id": category_id, "status": "NOT_RUN", "metrics": {}, "note": note}


# --- placeholder categories (hooks for heavy tooling) ----------------------

_BROWSER_RUNTIME_NOTE = (
    "需接入浏览器测试工具（Playwright / Lighthouse / Chrome DevTools Protocol）以采集 "
    "FCP / LCP / TTI / CLS / INP / Long Task（>50ms 关注、>200ms 严重）"
)
_MEMORY_NOTE = (
    "需接入 DevTools memory snapshot：打开页面 -> 操作 N 次 -> 关闭 -> GC -> "
    "检查 detached DOM / listener 未释放 / store 残留 / websocket 未关闭"
)
_BIG_DATA_NOTE = (
    "需接入大数据量测试：1000 / 10000 / 50000 节点，观察打开时间 / 编辑响应 / 滚动 FPS / 内存"
)
_WEAK_NETWORK_NOTE = (
    "需接入网络限速模拟（Fast 3G / Slow 4G / 高延迟 / 丢包）：检查 loading / retry / timeout / 用户提示"
)


# --- overall results --------------------------------------------------------

def _overall_status(categories: list[dict[str, Any]]) -> str:
    worst = "NOT_RUN"
    for category in categories:
        status = category.get("status", "NOT_RUN")
        if _SEVERITY.get(status, 0) > _SEVERITY.get(worst, 0):
            worst = status
    return worst


def _budget_comparison_rows(bundle: dict[str, Any], budget: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Emit budget vs actual comparison rows. Only bundle/initial_load.js is
    measurable without browser tooling; the route/runtime budgets stay absent."""
    rows: list[dict[str, Any]] = []
    metrics = bundle.get("metrics") if isinstance(bundle.get("metrics"), dict) else {}
    total_bytes = metrics.get("total_js_bytes")
    if not isinstance(total_bytes, int) or not isinstance(budget, dict):
        return rows
    initial_load = budget.get("initial_load")
    js_budget = initial_load.get("js") if isinstance(initial_load, dict) else None
    if not isinstance(js_budget, dict):
        return rows
    status = bundle.get("status", "NOT_RUN")
    rows.append({
        "metric": "initial_load.js",
        "budget": str(js_budget.get("max", "")),
        "actual": format_bytes(total_bytes),
        "status": status,
        "note": bundle.get("note", ""),
    })
    return rows


def scan_frontend_performance(root: Path) -> dict[str, Any]:
    """Run the 5-class performance scan and return the structured results dict.

    Reads the blueprint baseline (for ``blueprint_sha256``), the build output
    (``dist/``) for the bundle class, and ``performance-budget.yaml`` for the
    budget comparison. The 4 browser-driven classes return ``NOT_RUN``
    placeholders. Does NOT write to disk; use ``--confirm`` via :func:`main`.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BASELINE_PATH).parts))
    if not isinstance(baseline, dict):
        raise PerformanceScanError(
            "blueprint-baseline.yaml 不存在或无法解析 - 性能测试结果绑定蓝图，需先 prepare"
        )
    baseline_sha = _baseline_sha(baseline)
    budget = _load_json(root.joinpath(*Path(PERFORMANCE_BUDGET_PATH).parts))

    bundle = _bundle_category(root, budget if isinstance(budget, dict) else None)
    categories = [
        bundle,
        _placeholder_category("browser-runtime", _BROWSER_RUNTIME_NOTE),
        _placeholder_category("memory", _MEMORY_NOTE),
        _placeholder_category("big-data", _BIG_DATA_NOTE),
        _placeholder_category("weak-network", _WEAK_NETWORK_NOTE),
    ]
    return {
        "schema_version": 1,
        "document_type": "performance-test-results",
        "blueprint_sha256": baseline_sha,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": _overall_status(categories),
        "categories": categories,
        "budget_comparison": _budget_comparison_rows(bundle, budget if isinstance(budget, dict) else None),
        "tooling": {
            "bundle_analyzer": "none (raw dist/ file scan; chunk_count is a file-count proxy)",
            "browser_runtime": "none (placeholder; hook for Playwright/Lighthouse/CDP)",
            "memory": "none (placeholder; hook for DevTools memory snapshot)",
            "big_data": "none (placeholder; hook for large-dataset harness)",
            "weak_network": "none (placeholder; hook for network throttling)",
        },
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write performance-test-results.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_frontend_performance(root)
        overall = results["overall_status"]

        if args.confirm:
            contracts = _load_contracts()
            errors = list(validate_document("performance-test-results", results, contracts))
            if errors:
                raise PerformanceScanError("performance-test-results 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, RESULTS_PATH)
            except OutputPathError as exc:
                raise PerformanceScanError(str(exc)) from exc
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
        # Exit 0 unless blocked (NOT_RUN/WARNING/PASS all pass the dry-run gate;
        # the fail-closed enforcement lives in validate_frontend_delivery so a
        # stand-alone scan does not block on a placeholder NOT_RUN).
        return 0 if overall != "BLOCKED" else 1
    except (PerformanceScanError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
