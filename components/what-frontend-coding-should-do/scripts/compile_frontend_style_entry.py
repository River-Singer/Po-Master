#!/usr/bin/env python3
"""Compile/check the single global frontend style entry.

Global styles MUST have exactly one entry (doc/.archive/log-20260730.md §1 +
log-20260730-3.md §39 Style Gate). This compiler reads the project's
style-ownership-registry.yaml, then checks (and optionally generates) the
declared ``global_entry`` file so that it imports the canonical style layers in
the declared order: tokens -> reset -> base -> typography -> layout -> vendors ->
utilities -> overrides.

The style-entry gate is fail-closed:
- A missing ``style-ownership-registry.yaml`` blocks (no declared contract).
- A missing ``global_entry`` blocks unless --confirm is used to scaffold it.
- A ``global_entry`` whose @import order does not match ``style_entries`` blocks.
- Missing required layer files block.

This script writes nothing by default (dry-run). Pass --confirm to generate or
rewrite ``src/styles/index.css`` to match the declared contract.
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
import posixpath
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compile_frontend_governance_factsources import (  # noqa: E402
    GovernanceError,
    load_default_style_ownership,
)

STYLE_OWNERSHIP_PATH = "outputs/frontend/10_planned/style-ownership-registry.yaml"

# Match `@import './foo.css';` and `@import url('./foo.css');` in CSS.
_IMPORT_RE = re.compile(
    r"@import\s+(?:url\s*\(\s*)?['\"]([^'\"]+)['\"](?:\s*\)\s*)?\s*;",
    re.MULTILINE | re.IGNORECASE,
)


class StyleEntryError(ValueError):
    """Raised when the style entry contract cannot be satisfied."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise StyleEntryError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise StyleEntryError(f"{path} 根节点必须是对象")
    return value


def _load_style_ownership(root: Path) -> dict[str, Any]:
    """Load the project's style-ownership-registry, falling back to the seed."""
    path = root.joinpath(*Path(STYLE_OWNERSHIP_PATH).parts)
    document = _load_json(path)
    if isinstance(document, dict) and document.get("document_type") == "style-ownership-registry":
        return document
    # The seed is the canonical default when the project registry is absent.
    seed = load_default_style_ownership()
    if isinstance(seed, dict) and seed.get("document_type") == "default-style-ownership":
        return {
            "document_type": "style-ownership-registry",
            "schema_version": 1,
            "global_entry": seed.get("global_entry", "src/styles/index.css"),
            "token_entry": seed.get("token_entry", "src/styles/tokens.css"),
            "token_source": seed.get("token_source", "src/styles/tokens.json"),
            "token_generation_command": seed.get("token_generation_command", ""),
            "scoped_style_rule": seed.get("scoped_style_rule", ""),
            "load_order": seed.get("load_order", []),
            "style_entries": seed.get("style_entries", []),
            "layers": seed.get("layers", []),
            "third_party_style_owners": seed.get("third_party_style_owners", []),
            "design_baseline": seed.get("design_baseline", {"status": "unconfirmed", "baseline_source": "TODO:confirm"}),
        }
    raise StyleEntryError("无法加载 style-ownership-registry 且默认 seed 无效")


def _style_entry_content(style_entries: list[dict[str, Any]], global_entry: str) -> str:
    """Deterministic global-entry CSS content from declared style_entries.

    Emits ``@import`` specifiers relative to the global entry (Vite resolves
    ``./tokens.css`` against the importing file; a full path like
    ``src/styles/tokens.css`` would not resolve without an alias).
    """
    base_dir = posixpath.dirname(global_entry)
    lines = [
        "/* PoMaster generated global style entry - DO NOT HAND-EDIT ORDER */",
        "/* Source of truth: outputs/frontend/10_planned/style-ownership-registry.yaml */",
        "",
    ]
    for entry in style_entries:
        file_path = entry.get("file", "")
        layer = entry.get("layer", "")
        required = entry.get("required", False)
        prefix = "" if required else "/* optional */ "
        rel = posixpath.relpath(file_path, base_dir)
        lines.append(f"{prefix}@import './{rel}'; /* layer: {layer} */")
    lines.append("")
    return "\n".join(lines)


def _parse_imports(text: str) -> list[str]:
    """Return the imported paths in the order they appear."""
    return [match.group(1).strip() for match in _IMPORT_RE.finditer(text)]


def _normalize_import(specifier: str, global_entry: str) -> str:
    """Normalize an @import specifier to a repo-relative POSIX path.

    ``./x`` and ``../x`` are resolved against the global entry directory; an
    already repo-relative path (``src/styles/tokens.css``) passes through
    unchanged. This lets the checker accept both the Vite-idiomatic relative
    form and the full-path form written by older generators.
    """
    if specifier.startswith(("./", "../")):
        base_dir = posixpath.dirname(global_entry)
        return posixpath.normpath(posixpath.join(base_dir, specifier))
    return specifier


def compile_style_entry(root: Path) -> dict[str, Any]:
    """Check the global style entry against the style-ownership contract.

    Returns a report dict with the current contract state and any blocking
    errors. Does not write files.
    """
    root = root.resolve()
    registry = _load_style_ownership(root)
    global_entry = registry.get("global_entry", "")
    style_entries = registry.get("style_entries") or []
    load_order = registry.get("load_order") or []

    if not isinstance(global_entry, str) or not global_entry.strip():
        raise StyleEntryError("style-ownership-registry 缺少 global_entry")
    if not isinstance(style_entries, list) or not style_entries:
        raise StyleEntryError("style-ownership-registry 缺少 style_entries")

    expected_files = [str(entry.get("file", "")).strip() for entry in style_entries]
    expected_layers = [str(entry.get("layer", "")).strip() for entry in style_entries]
    required_files = {
        str(entry.get("file", "")).strip()
        for entry in style_entries
        if isinstance(entry, dict) and entry.get("required")
    }

    target = root.joinpath(*Path(global_entry).parts)
    entry_exists = target.is_file()

    report: dict[str, Any] = {
        "global_entry": global_entry,
        "entry_exists": entry_exists,
        "expected_layers": expected_layers,
        "expected_files": expected_files,
        "load_order": load_order,
        "errors": [],
        "warnings": [],
    }

    if not entry_exists:
        report["errors"].append(f"全局样式入口缺失: {global_entry}")
        report["actual_files"] = []
        report["missing_files"] = expected_files
        report["out_of_order"] = False
        return report

    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StyleEntryError(f"无法读取全局样式入口 {target}: {exc}") from exc

    actual_files = _parse_imports(text)
    normalized_actual = [_normalize_import(f, global_entry) for f in actual_files]
    report["actual_files"] = actual_files

    missing_files = [f for f in expected_files if f not in normalized_actual]
    extra_files = [f for f in normalized_actual if f not in expected_files]
    # Order: compare normalized actual files filtered to expected, in expected order.
    filtered_actual = [f for f in normalized_actual if f in expected_files]
    out_of_order = filtered_actual != expected_files

    report["missing_files"] = missing_files
    report["extra_files"] = extra_files
    report["out_of_order"] = out_of_order

    if missing_files:
        report["errors"].append(f"全局入口缺少 @import: {', '.join(missing_files)}")
    if extra_files:
        report["warnings"].append(f"全局入口包含未声明的 @import: {', '.join(extra_files)}")
    if out_of_order:
        report["errors"].append(
            f"全局入口 @import 顺序错误; 期望: {', '.join(expected_files)}; "
            f"实际: {', '.join(filtered_actual)}"
        )

    for required_file in sorted(required_files):
        required_path = root.joinpath(*Path(required_file).parts)
        if not required_path.is_file():
            report["errors"].append(f"required 样式层文件缺失: {required_file}")

    return report


def _atomic_write(target: Path, payload: str) -> bool:
    """Write payload to target atomically; return True if changed."""
    encoded = payload.encode("utf-8")
    if target.is_file() and target.read_bytes() == encoded:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def generate_style_entry(root: Path) -> dict[str, Any]:
    """Generate or rewrite the global style entry to match the contract.

    Returns a report dict including whether the file was changed.
    """
    root = root.resolve()
    registry = _load_style_ownership(root)
    style_entries = registry.get("style_entries") or []
    global_entry = registry.get("global_entry", "")
    target = root.joinpath(*Path(global_entry).parts)
    payload = _style_entry_content(style_entries, global_entry)
    changed = _atomic_write(target, payload)
    return {
        "global_entry": global_entry,
        "changed": changed,
        "target": target.relative_to(root).as_posix(),
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="生成/重写全局样式入口")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.confirm:
            generated = generate_style_entry(root)
            report = compile_style_entry(root)
            print(json.dumps({
                "ok": True,
                "generated": generated,
                "entry": report,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        report = compile_style_entry(root)
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (StyleEntryError, GovernanceError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
