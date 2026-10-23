#!/usr/bin/env python3
"""Scan frontend source for style-governance violations.

Style ownership matrix (doc/.archive/log-20260730.md CSS effect model +
log-20260730-3.md §39 Style Gate):

- Colors / spacing / typography tokens MUST come from ``tokens.css``.
- Global reset/base/typography/layout/vendors/utilities/overrides live under
  ``src/styles/**``.
- Shared component visual styles live in ``src/shared/ui``.
- Page-local styles MUST use Vue ``<style scoped>`` and MUST NOT declare global
  classes or override base component visuals.
- Business pages MUST NOT directly import third-party CSS (covered by
  scan_unauthorized_vendor_usage.py).

This scanner detects the most common forbidden patterns:

- ``!important`` (any CSS context).
- Hardcoded px values in CSS property values (e.g. ``margin: 12px``).
- Hardcoded hex / rgb / rgba colors in CSS values.
- Hardcoded ``box-shadow`` / ``border`` colors.
- Global class definitions (``.foo { ... }``) in page/feature files that are not
  under ``src/styles`` or ``src/shared/ui`` or a declared vendor adapter dir.

Files under ``src/styles/**`` and declared ``adapter_dir`` paths are exempt from
the global-class rule (they are the owners). Files under ``node_modules`` are
ignored.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan_shared  # noqa: E402
from compile_frontend_style_entry import (  # noqa: E402
    StyleEntryError,
    _load_style_ownership,
)

STYLE_OWNERSHIP_PATH = "outputs/frontend/10_planned/style-ownership-registry.yaml"

# File extensions that can contain CSS or style-like content.
_STYLE_SUFFIXES = {".css", ".scss", ".sass", ".less", ".vue", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts"}

# Import pattern reused from scan_unauthorized_vendor_usage.
_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s*|import\s*\(?\s*|export\s+[^;]*from\s*)['\"]([^'\"]+)['\"]""",
    re.MULTILINE,
)

# CSS value contexts: match property: value; blocks inside { ... }.
_CSS_BLOCK_RE = re.compile(
    r"\{[^{}]*\}",
    re.DOTALL,
)

# Detect !important anywhere.
_IMPORTANT_RE = re.compile(r"!\s*important", re.IGNORECASE)

# Hardcoded px values (e.g. 12px, 1.5px) not inside calc/var/clamp.
_PX_RE = re.compile(r"(?<![\w-])(\d+\.?\d*)px(?![\w-])")

# Hex colors (#fff, #ffffff).
_HEX_RE = re.compile(r"(?<![\w-])#(?:[0-9a-fA-F]{3}){1,2}(?![\w-])")

# rgb / rgba colors.
_RGB_RE = re.compile(r"(?<![\w-])rgba?\s*\(", re.IGNORECASE)

# Global class/id selector definitions: `.foo {` or `#foo {` at start of line or after `}`.
_GLOBAL_SELECTOR_RE = re.compile(
    r"(?:^|\})\s*([.#][A-Za-z_][A-Za-z0-9_-]*(?:\[[^\]]*\])?(?:::[A-Za-z_-]+)?)\s*\{",
    re.MULTILINE,
)

# Detect `<style>` blocks in Vue files; capture attributes and content.
_STYLE_BLOCK_RE = re.compile(
    r"<style\b([^>]*)>(.*?)(?:</style\s*>|$)",
    re.DOTALL | re.IGNORECASE,
)


class CssViolationError(ValueError):
    """Raised when the CSS violation scan cannot proceed."""



def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CssViolationError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise CssViolationError(f"{path} 根节点必须是对象")
    return value


def _declared_adapter_dirs(root: Path) -> list[str]:
    """Return declared vendor adapter_dir paths from vendor-adapter-registry."""
    path = root / "outputs" / "frontend" / "10_planned" / "vendor-adapter-registry.yaml"
    registry = _load_json(path)
    if not isinstance(registry, dict):
        return []
    dirs: list[str] = []
    for library in registry.get("libraries", []) or []:
        if isinstance(library, dict):
            adapter_dir = library.get("adapter_dir")
            if isinstance(adapter_dir, str) and adapter_dir.strip():
                dirs.append(adapter_dir.strip())
    return dirs


def _is_under_any(path: Path, root: Path, prefixes: list[str]) -> bool:
    """Check whether path (repo-relative or absolute) is under any prefix."""
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        relative = path.as_posix()
    for prefix in prefixes:
        prefix_clean = prefix.rstrip("/")
        if relative == prefix_clean or relative.startswith(prefix_clean + "/"):
            return True
    return False


def _style_source_files(root: Path, adapter_dirs: list[str]) -> list[Path]:
    """Return source files that may contain CSS-like content."""
    src = root / "src"
    if not src.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in _STYLE_SUFFIXES:
            continue
        if "node_modules" in path.parts or "__pycache__" in path.parts:
            continue
        # 测试文件在字符串/夹具里合法引用 px/hex，统一按共享口径排除
        # （doc/pomaster-retrospective.md §7.2）。
        if scan_shared.is_test_path(path.relative_to(root).as_posix()):
            continue
        files.append(path)
    return files


# File suffixes whose content follows JS lexical rules (comments + strings).
_JS_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts"}


def _style_blocks(text: str, is_vue: bool, language: str = "css") -> list[tuple[str, bool, int]]:
    """Return comment/string-stripped CSS style blocks from a source file.

    Each item is (block_text, is_scoped, block_start_offset). Stripping is
    length-preserving, so offsets/line numbers stay valid against the
    original text. For non-Vue files the entire file is treated as one
    non-scoped block, stripped with the suffix-appropriate lexer. For Vue
    files each ``<style>`` tag content is stripped with CSS rules;
    ``scoped`` blocks are marked True.
    """
    if not is_vue:
        return [(scan_shared.strip_comments_and_strings(text, language), False, 0)]
    blocks: list[tuple[str, bool, int]] = []
    for match in _STYLE_BLOCK_RE.finditer(text):
        attrs = match.group(1).lower()
        blocks.append(
            (scan_shared.strip_comments_and_strings(match.group(2), "css"), "scoped" in attrs, match.start(2))
        )
    return blocks


def scan_css_violations(root: Path) -> list[dict[str, Any]]:
    """Return CSS/style violations found in the project source.

    Each violation: {file, line, rule, excerpt, reason}.
    """
    root = root.resolve()
    _ = _load_style_ownership(root)
    adapter_dirs = _declared_adapter_dirs(root)

    shared_ui_dir = "src/shared/ui"
    adapter_prefixes = adapter_dirs + [str(root.joinpath(*PurePosixPath(d).parts)) for d in adapter_dirs]
    owner_prefixes = ["src/styles", shared_ui_dir] + adapter_dirs

    violations: list[dict[str, Any]] = []

    for path in _style_source_files(root, adapter_dirs):
        relative = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        is_vue = path.suffix == ".vue"
        is_styles = _is_under_any(path, root, ["src/styles"])
        is_shared_ui = _is_under_any(path, root, [shared_ui_dir])
        is_adapter = _is_under_any(path, root, adapter_prefixes)
        is_page_or_feature = _is_under_any(path, root, ["src/pages", "src/features", "src/views"])

        # src/styles and vendor adapter dirs own global/vendor styles and are
        # exempt from the token-value rules (they define the tokens/vendors).
        token_rules_exempt = is_styles or is_adapter

        # 非 Vue 文件按后缀选词法（ts/js 走 js 注释剥离），Vue 的 <style> 块
        # 已在 _style_blocks 内按 CSS 词法剥离。
        language = "js" if (not is_vue and path.suffix in _JS_SUFFIXES) else "css"
        blocks = _style_blocks(text, is_vue, language)
        for block_text, is_scoped, block_offset in blocks:
            lines = block_text.splitlines()

            # Token-value rules apply to all blocks except owners.
            if not token_rules_exempt:
                for match in _IMPORTANT_RE.finditer(block_text):
                    relative_line = _line_at(block_text, match.start())
                    line_number = _line_at(text, block_offset + match.start())
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "no-important",
                        "excerpt": _excerpt(lines, relative_line),
                        "reason": "禁止 !important（样式覆盖必须通过所有权矩阵/加载顺序解决，不得用 important 掩盖层级混乱）",
                    })

                for match in _PX_RE.finditer(block_text):
                    relative_line = _line_at(block_text, match.start())
                    line_number = _line_at(text, block_offset + match.start())
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "no-hardcoded-px",
                        "excerpt": _excerpt(lines, relative_line),
                        "reason": "禁止使用硬编码 px（应使用 design token / calc / var）",
                    })

                for match in _HEX_RE.finditer(block_text):
                    relative_line = _line_at(block_text, match.start())
                    line_number = _line_at(text, block_offset + match.start())
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "no-hardcoded-hex",
                        "excerpt": _excerpt(lines, relative_line),
                        "reason": "禁止使用硬编码 hex 颜色（应使用 token var）",
                    })

                for match in _RGB_RE.finditer(block_text):
                    relative_line = _line_at(block_text, match.start())
                    line_number = _line_at(text, block_offset + match.start())
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "no-hardcoded-rgb",
                        "excerpt": _excerpt(lines, relative_line),
                        "reason": "禁止使用硬编码 rgb/rgba 颜色（应使用 token var）",
                    })

            # Global class rule: only in page/feature files, only in non-scoped blocks.
            if is_page_or_feature and not (is_styles or is_shared_ui or is_adapter) and not is_scoped:
                for match in _GLOBAL_SELECTOR_RE.finditer(block_text):
                    relative_line = _line_at(block_text, match.start(1))
                    line_number = _line_at(text, block_offset + match.start(1))
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "no-global-class-in-page",
                        "excerpt": _excerpt(lines, relative_line),
                        "reason": f"页面/业务文件禁止定义全局 class {match.group(1)}（全局 class 只能在 {', '.join(owner_prefixes)} 声明）",
                    })

                if is_vue:
                    line_number = text.count("\n", 0, block_offset) + 1
                    violations.append({
                        "file": relative,
                        "line": line_number,
                        "rule": "style-scoped-required",
                        "excerpt": "<style ...>",
                        "reason": "页面/业务 Vue 组件必须使用 <style scoped>，禁止无 scoped 的全局样式块",
                    })

    return sorted(violations, key=lambda item: (item["file"], item["line"], item["rule"]))


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _excerpt(lines: list[str], line_number: int, radius: int = 0) -> str:
    if not lines or line_number < 1 or line_number > len(lines):
        return ""
    return lines[line_number - 1].strip() if radius == 0 else " | ".join(
        lines[max(0, line_number - 1 - radius):min(len(lines), line_number + radius)]
    )


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)

    try:
        violations = scan_css_violations(args.project_root.resolve())
        print(json.dumps({
            "ok": not violations,
            "violation_count": len(violations),
            "violations": violations,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if not violations else 1
    except (CssViolationError, StyleEntryError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
