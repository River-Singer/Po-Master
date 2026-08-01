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
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402

VENDOR_ADAPTER_REGISTRY_PATH = "outputs/frontend/10_planned/vendor-adapter-registry.yaml"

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
                # Skip generated/fixture noise.
                if "__pycache__" in path.parts or "node_modules" in path.parts:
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


def main(argv: list[str] | None = None) -> int:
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
        print(json.dumps(
            {"ok": True, "violation_count": len(violations), "violations": violations},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (VendorUsageError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
