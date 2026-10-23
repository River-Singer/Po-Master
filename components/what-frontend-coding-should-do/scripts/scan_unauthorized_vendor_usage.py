#!/usr/bin/env python3
"""Scan business source dirs for direct third-party vendor imports.

Vendor Adapter 强制分层 (doc/.archive/log-20260730.md Q1 + log-20260730-2.md
section 10): high-risk third-party libraries (ag-grid / echarts / monaco /
element-plus / ant-design-vue ...) MUST be imported only through their declared
``adapter_dir`` (e.g. ``src/shared/grid``). Business pages
(``src/features/**``, ``src/pages/**``, ``src/views/**``) MUST import the project
wrapper component (``MasterEditableGrid`` ...), never the vendor. A direct vendor
import in a business file bypasses the adapter layer and breaks the single
source of truth for vendor theming / token mapping - it is the component-level
equivalent of 禁止自造组件.

This scanner reads ``vendor-adapter-registry.yaml`` for the declared adapter
directories, then scans business source files for import statements that
reference a known high-risk vendor package directly. Files under a declared
``adapter_dir`` are exempt (they are the adapter). Violations are reported as a
list for the P2 gate and the maintain phase.

Stack-baseline upgrade (opt-in by file existence, scenario S3): when
``outputs/frontend/10_planned/stack-baseline.yaml`` exists, grid/chart/editor
vendor imports are additionally checked against the baseline's capability
ownership - an unregistered same-class engine (baseline locks ag-grid, code
imports mastergrid) and references to DEPRECATED/RETIRED technologies are
reported as error-level ``baseline_findings``. Without the baseline the scan
behaves exactly as before (byte-identical output, PRD 12.3).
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
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

# Force UTF-8 stdout/stderr on Windows so Chinese finding text survives piped
# runs (same pattern as entropy_scan.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from scan_shared import is_test_path  # noqa: E402

VENDOR_ADAPTER_REGISTRY_PATH = "outputs/frontend/10_planned/vendor-adapter-registry.yaml"
# Stack baseline (governance factsource F4): opt-in by file existence. When the
# file is absent the scanner behaves exactly as before (backward-compat
# contract, PRD 12.3); when present the scan upgrades from known-name matching
# to capability-ownership checks (scenario S3).
STACK_BASELINE_PATH = "outputs/frontend/10_planned/stack-baseline.yaml"

# Curated high-risk UI vendor library id -> npm import specifiers (prefixes).
# KEEP IN SYNC with compile_frontend_governance_factsources._VENDOR_PACKAGES:
# any vendor derivable from package.json there must also be caught here when
# imported directly in a business page.
_VENDOR_SPECIFIERS: dict[str, list[str]] = {
    "ag-grid": ["ag-grid-community", "ag-grid-enterprise", "ag-grid-vue3", "@ag-grid-community", "@ag-grid-enterprise"],
    "echarts": ["echarts", "vue-echarts"],
    "monaco": ["monaco-editor"],
    "element-plus": ["element-plus"],
    "ant-design-vue": ["ant-design-vue"],
}

# Business source roots where direct vendor imports are forbidden. Adapter dirs
# (typically under src/shared) are exempt regardless.
_BUSINESS_ROOTS = ("src/features", "src/pages", "src/views")
_SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".mts")

# Capability-class vendor map (grid / chart / editor families). ONLY consulted
# when stack-baseline.yaml exists - this map deliberately does NOT feed the
# legacy direct-usage check (_VENDOR_SPECIFIERS), so consumers without a
# baseline see byte-identical scanner behaviour (PRD 12.3). Vendors here cover
# the common alternative engines of each family so that "baseline locks
# ag-grid but the code imports mastergrid" is catchable (scenario S3).
_CAPABILITY_VENDORS: dict[str, dict[str, list[str]]] = {
    "grid": {
        "ag-grid": ["ag-grid-community", "ag-grid-enterprise", "ag-grid-vue3"],
        "mastergrid": ["mastergrid"],
        "handsontable": ["handsontable"],
        "vxe-table": ["vxe-table"],
        "tabulator": ["tabulator-tables", "tabulator"],
    },
    "chart": {
        "echarts": ["echarts", "vue-echarts"],
        "chartjs": ["chart.js", "vue-chartjs"],
        "d3": ["d3"],
        "highcharts": ["highcharts"],
        "apexcharts": ["apexcharts", "vue3-apexcharts"],
    },
    "editor": {
        "monaco": ["monaco-editor"],
        "codemirror": ["codemirror", "@codemirror"],
        "quill": ["quill"],
        "tiptap": ["@tiptap"],
        "tinymce": ["tinymce"],
    },
}

# Family resolution for stack-baseline entries: exact token match on the
# capability_id (first) then the technology, tokens split on [-_.]. Matches the
# capability vocabulary in use (DATA.EDITABLE_GRID / CHART.LINE /
# CONTROL.CODE_EDITOR / editable-grid ...).
_FAMILY_TOKENS: dict[str, frozenset[str]] = {
    "grid": frozenset({"grid"}),
    "chart": frozenset({"chart"}),
    "editor": frozenset({"editor", "code"}),
}

# stack-baseline statuses whose technologies must not be referenced by (new) code.
_BASELINE_FORBIDDEN_REFERENCE_STATUSES = ("DEPRECATED", "RETIRED")

# Match `import ... from 'spec'` and bare `import 'spec'` and dynamic `import('spec')`.
_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s*|import\s*\(?\s*|export\s+[^;]*from\s*)['"]([^'"]+)['"]""",
    re.MULTILINE,
)


class VendorUsageError(ValueError):
    """Raised when the vendor-usage scan cannot proceed (e.g. unparseable registry)."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise VendorUsageError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise VendorUsageError(f"{path} 根节点必须是对象")
    return value


def _declared_adapter_dirs(root: Path) -> list[str]:
    """Return the list of declared adapter_dir paths (POSIX, repo-relative).

    Read from vendor-adapter-registry.yaml. Used to exempt adapter files from
    the direct-import check. Missing registry -> empty list (the scan still
    runs against the curated vendor specifiers).
    """
    registry = _load_json(root.joinpath(*Path(VENDOR_ADAPTER_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return []
    dirs: list[str] = []
    for library in registry.get("libraries", []) or []:
        if not isinstance(library, dict):
            continue
        adapter_dir = library.get("adapter_dir")
        if isinstance(adapter_dir, str) and adapter_dir.strip():
            dirs.append(adapter_dir.strip())
    return dirs


def _specifier_to_vendor(specifier: str) -> str | None:
    """Return the vendor library id for an import specifier, or None."""
    head = specifier.split("/", 1)[0] if not specifier.startswith("@") else specifier
    # For scoped packages (@scope/pkg) match the full @scope/pkg head.
    if specifier.startswith("@"):
        head = "/".join(specifier.split("/", 2)[:2])
    for vendor, specifiers in _VENDOR_SPECIFIERS.items():
        for known in specifiers:
            if head == known or specifier.startswith(known + "/"):
                return vendor
    return None


def _is_under_any(path: Path, prefixes: list[str]) -> bool:
    posix = path.as_posix()
    for prefix in prefixes:
        prefix_clean = prefix.rstrip("/")
        if posix == prefix_clean or posix.startswith(prefix_clean + "/"):
            return True
    return False


def _business_source_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for relative in _BUSINESS_ROOTS:
        base = root.joinpath(*PurePosixPath(relative).parts)
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.suffix in _SOURCE_SUFFIXES:
                # Skip generated/fixture noise. Test files import vendor
                # libraries as their job (测适配器就得引原库)，统一按共享口径
                # 排除——消费项目镜像上的临时修复回流上游
                # （doc/pomaster-retrospective.md §7.4）。
                if "__pycache__" in path.parts or "node_modules" in path.parts:
                    continue
                if is_test_path(path.relative_to(root).as_posix()):
                    continue
                files.append(path)
    return files


def scan_unauthorized_vendor_usage(root: Path) -> list[dict[str, Any]]:
    """Return one violation row per direct vendor import found in a business file.

    Each row: {file, line, specifier, vendor, adapter_dir, reason}. An empty list
    means no business page imports a high-risk vendor directly.
    """
    root = root.resolve()
    adapter_dirs = _declared_adapter_dirs(root)
    violations: list[dict[str, Any]] = []
    for path in _business_source_files(root):
        if _is_under_any(path, [str(root.joinpath(*PurePosixPath(d).parts)) for d in adapter_dirs] + adapter_dirs):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _IMPORT_RE.finditer(text):
            specifier = match.group(1)
            vendor = _specifier_to_vendor(specifier)
            if not vendor:
                continue
            line_number = text.count("\n", 0, match.start()) + 1
            adapter_dir = next((d for d in adapter_dirs if _vendor_owns(d, vendor)), None)
            violations.append({
                "file": path.relative_to(root).as_posix(),
                "line": line_number,
                "specifier": specifier,
                "vendor": vendor,
                "adapter_dir": adapter_dir or "(undeclared)",
                "reason": (
                    f"业务文件直接 import 第三方库 {specifier} (vendor={vendor})；必须通过 adapter_dir "
                    f"封装组件 (Master*) 引用，禁止业务页面直接 import 第三方高风险库。"
                ),
            })
    return sorted(violations, key=lambda item: (item["file"], item["line"]))


def _vendor_owns(adapter_dir: str, vendor: str) -> bool:
    """Heuristic: an adapter_dir 'owns' a vendor if the vendor id appears in the dir name."""
    return vendor.replace("-", "") in adapter_dir.replace("-", "").replace("_", "").lower()


# ---------------------------------------------------------------------------
# stack-baseline capability check (S3 upgrade; opt-in by file existence)
# ---------------------------------------------------------------------------

def _load_stack_baseline(root: Path) -> dict[str, Any] | None:
    """Load stack-baseline.yaml; None when absent; VendorUsageError when unparseable.

    Parsed with ``yaml.safe_load`` so both the scaffolded JSON-formatted file and
    human-written YAML work (JSON is a YAML subset). Unparseable baseline fails
    closed - same contract as an unparseable vendor-adapter-registry.
    """
    path = root.joinpath(*Path(STACK_BASELINE_PATH).parts)
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise VendorUsageError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise VendorUsageError(f"{path} 根节点必须是对象")
    return value


def _specifier_head(specifier: str) -> str:
    """Import specifier head: ``@scope/pkg`` keeps its scope, else first segment."""
    if specifier.startswith("@"):
        return "/".join(specifier.split("/", 2)[:2])
    return specifier.split("/", 1)[0]


def _specifier_to_family_vendor(specifier: str) -> tuple[str, str] | None:
    """Return (family, vendor_id) for an import specifier, or None."""
    head = _specifier_head(specifier)
    for family, vendors in _CAPABILITY_VENDORS.items():
        for vendor, specifiers in vendors.items():
            for known in specifiers:
                if head == known or specifier.startswith(known + "/"):
                    return family, vendor
    return None


def _entry_family(entry: dict[str, Any]) -> str | None:
    """Classify a stack-baseline entry into grid/chart/editor via token scan."""
    for field in ("capability_id", "technology"):
        value = entry.get(field)
        if not isinstance(value, str) or not value:
            continue
        tokens = {token.lower() for token in re.split(r"[-_.]", value) if token}
        for family, family_tokens in _FAMILY_TOKENS.items():
            if tokens & family_tokens:
                return family
    return None


def _baseline_family_index(baseline: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group classifiable stack-baseline entries by capability family."""
    index: dict[str, list[dict[str, Any]]] = {}
    for entry in baseline.get("entries", []) or []:
        if not isinstance(entry, dict):
            continue
        family = _entry_family(entry)
        if family:
            index.setdefault(family, []).append(entry)
    return index


def _normalize_technology(value: Any) -> str:
    """Normalize a technology/vendor name for matching (lowercase, alphanumerics only)."""
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def scan_stack_baseline_findings(root: Path) -> list[dict[str, Any]] | None:
    """Capability-ownership check against stack-baseline.yaml (scenario S3).

    Returns ``None`` when the opt-in file is absent (legacy behaviour). With a
    baseline present, every grid/chart/editor-class vendor import in a business
    file is compared against the baseline's capability ownership:

    - an engine of a governed family that no baseline entry registers
      (baseline locks ag-grid, code imports mastergrid) -> error finding
      ``unregistered-same-class-engine``;
    - an import of a technology whose baseline entries are all
      DEPRECATED/RETIRED -> error finding ``deprecated-technology-referenced``.

    Adapter dirs stay exempt (the sanctioned import location; retiring the
    engine itself is the migration's job, not this scan). Imports matching an
    active (PROPOSED/CURRENT/CHALLENGED/MIGRATING) registered technology
    produce no finding here.
    """
    root = root.resolve()
    baseline = _load_stack_baseline(root)
    if baseline is None:
        return None
    family_index = _baseline_family_index(baseline)
    if not family_index:
        return []
    adapter_dirs = _declared_adapter_dirs(root)
    exempt_prefixes = [str(root.joinpath(*PurePosixPath(d).parts)) for d in adapter_dirs] + adapter_dirs
    findings: list[dict[str, Any]] = []
    for path in _business_source_files(root):
        if _is_under_any(path, exempt_prefixes):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _IMPORT_RE.finditer(text):
            specifier = match.group(1)
            mapped = _specifier_to_family_vendor(specifier)
            if not mapped:
                continue
            family, vendor = mapped
            entries = family_index.get(family)
            if not entries:
                continue  # the baseline does not govern this capability family
            line_number = text.count("\n", 0, match.start()) + 1
            normalized_vendor = _normalize_technology(vendor)
            matching = [
                entry for entry in entries
                if _normalize_technology(entry.get("technology")) == normalized_vendor
            ]
            common = {
                "file": path.relative_to(root).as_posix(),
                "line": line_number,
                "specifier": specifier,
                "vendor": vendor,
                "family": family,
                "registered": sorted({
                    str(entry.get("capability_id"))
                    for entry in entries if isinstance(entry.get("capability_id"), str)
                }),
                "registered_technologies": sorted({
                    str(entry.get("technology"))
                    for entry in entries if isinstance(entry.get("technology"), str)
                }),
                "severity": "error",
            }
            if matching:
                if all(entry.get("status") in _BASELINE_FORBIDDEN_REFERENCE_STATUSES for entry in matching):
                    common["kind"] = "deprecated-technology-referenced"
                    common["status"] = sorted({str(entry.get("status")) for entry in matching})
                    common["reason"] = (
                        f"stack-baseline 中 {common['registered']} 的 {common['registered_technologies']} "
                        f"已 {common['status']}，新代码不得引用；迁移期例外走 Deviation Permit/ACR（PR-6）。"
                    )
                    findings.append(common)
                # else: the registered (still active) technology - no finding.
            else:
                common["kind"] = "unregistered-same-class-engine"
                common["reason"] = (
                    f"stack-baseline 已锁定 {family} 类能力 {common['registered']} → "
                    f"{common['registered_technologies']}，代码引入未登记的同类引擎 {vendor}"
                    f"（S3 基线漂移）；替换/新增引擎必须走 ACR（PR-6）或先更新 stack-baseline。"
                )
                findings.append(common)
    return sorted(findings, key=lambda item: (item["file"], item["line"]))


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        violations = scan_unauthorized_vendor_usage(root)
        # Resolve an output path so the project-root is validated against the
        # output path policy even though this scanner writes nothing.
        try:
            resolve_output_path(root, "outputs/frontend/10_planned/vendor-adapter-registry.yaml")
        except OutputPathError:
            pass
        payload = {"ok": True, "violation_count": len(violations), "violations": violations}
        # Stack-baseline upgrade is opt-in: the extra keys appear ONLY when the
        # baseline file exists, so baseline-less consumers see byte-identical
        # output (backward-compat contract, PRD 12.3).
        baseline_findings = scan_stack_baseline_findings(root)
        if baseline_findings is not None:
            payload["stack_baseline"] = STACK_BASELINE_PATH
            payload["baseline_finding_count"] = len(baseline_findings)
            payload["baseline_findings"] = baseline_findings
        print(json.dumps(
            payload,
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (VendorUsageError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
