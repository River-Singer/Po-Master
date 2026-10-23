#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Entropy scan execution engine for the entropy-audit skill.

Stdlib-only. Reads project overlay config ``outputs/frontend/10_planned/entropy-baseline.yaml``
(JSON-formatted YAML, parsed with ``json.loads``), scans the frontend source tree with
regex/glob heuristics, and emits a Chinese Markdown report plus a machine-readable JSON
payload under ``outputs/skill-invocations/<YYYYMMDD-HHMMSS>-entropy-audit/``.

When no baseline is present, the script behaves as if a minimal conservative baseline
exists (empty directories + zero thresholds for most metrics). The ``--init`` flag
scaffolds a baseline from the current scan values.
"""
from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[5] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import datetime
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

POMASTER_SCRIPTS = Path(__file__).resolve().parents[5] / "scripts"
if str(POMASTER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(POMASTER_SCRIPTS))

from install_spec_enforcement import GovernanceSignalCommand  # noqa: E402

# Force UTF-8 stdout on Windows so Chinese report text is readable.
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

# --- constants -----------------------------------------------------------

FILE_ATTRIBUTE_REPARSE_POINT = 0x400

BASELINE_REL = Path("outputs/frontend/10_planned/entropy-baseline.yaml")
INVOCATION_ROOT = Path("outputs/skill-invocations")

ALLOWED_OUTPUT_ROOTS = ("outputs/frontend", "outputs/skill-invocations")
FORBIDDEN_OUTPUT_ROOTS = (
    ".trellis/spec/frontend",
    ".trellis/spec/backend",
    ".trellis/spec/pomaster",
)

MAX_FILE_BYTES = 1_048_576  # 1 MiB soft bound per source file

STYLE_EXTENSIONS = {".css", ".scss", ".less", ".vue", ".tsx", ".jsx"}
SOURCE_EXTENSIONS = {".vue", ".tsx", ".jsx", ".ts", ".js", ".mjs"}
NATIVE_CONTROL_EXTENSIONS = {".vue", ".tsx", ".jsx"}

DEFAULT_DIRECTORIES = {
    "src": "src",
    "pages": "src/pages",
    "widgets": "src/widgets",
    "features": "src/features",
    "shared": "src/shared",
    "entities": "src/entities",
    "adapters": "src/shared/adapters",
}

# Conservative defaults: most counts must be zero; a few metrics allow headroom.
DEFAULT_THRESHOLDS: dict[str, int] = {
    "unregistered_components": 0,
    "duplicate_semantic_components": 0,
    "native_control_violations": 0,
    "hardcoded_colors": 0,
    "important_count": 5,
    "page_overrides_base": 0,
    "direct_vendor_imports": 0,
    "circular_dependencies": 0,
    "deep_imports": 10,
    "shared_business_code": 0,
    "oversized_components": 0,
    "multiple_http_clients": 1,
    "multiple_state_libraries": 1,
    "unconfirmed_mock_fields": 0,
    "dead_references": 0,
    "unexpired_exceptions": 0,
    "duplicate_query_keys": 0,
    "uncleared_timers_listeners": 0,
}

# Metrics that can run without external configuration even when optional registries are missing.
DEFAULT_ENABLED = [
    "unregistered_components",
    "duplicate_semantic_components",
    "native_control_violations",
    "hardcoded_colors",
    "important_count",
    "page_overrides_base",
    "direct_vendor_imports",
    "deep_imports",
    "oversized_components",
    "multiple_http_clients",
    "multiple_state_libraries",
    "unconfirmed_mock_fields",
    "unexpired_exceptions",
    "dead_references",
    "duplicate_query_keys",
    "uncleared_timers_listeners",
]

HTTP_CLIENT_LIBS = {
    "axios",
    "@tanstack/react-query",
    "@tanstack/vue-query",
    "react-query",
    "vue-query",
    "swr",
    "apollo-client",
    "@apollo/client",
    "apollo-boost",
    "graphql-request",
    "urql",
    "@urql/core",
    "ky",
    "superagent",
    "got",
}

STATE_LIBRARIES = {
    "pinia",
    "vuex",
    "zustand",
    "redux",
    "react-redux",
    "mobx",
    "mobx-react-lite",
    "mobx-react",
    "jotai",
    "recoil",
    "@reduxjs/toolkit",
    "valtio",
    "xstate",
    "@xstate/react",
    "@xstate/vue",
}

_IMPORT_RE = re.compile(
    r"(?:^|[^.])"
    r"import\s+(?:type\s+)?"
    r"(?:\{[^}]*\}|\*\s+as\s+\w+|\w+)"
    r"(?:\s*,\s*(?:\{[^}]*\}|\*\s+as\s+\w+|\w+))?\s+from\s+"
    r"['\"]([^'\"]+)['\"]"
    r"|require\s*\(\s*['\"]([^'\"]+)['\"]\s*\)",
    re.MULTILINE,
)
_COLOR_RE = re.compile(
    r"#[0-9a-fA-F]{3,8}\b"
    r"|rgb(?:a)?\s*\([^)]*\)"
    r"|hsl(?:a)?\s*\([^)]*\)",
    re.IGNORECASE,
)
_IMPORTANT_RE = re.compile(r"!important", re.IGNORECASE)
_NATIVE_CONTROL_RE = re.compile(r"<\s*(input|select|button)(?=\s|>|/>)", re.IGNORECASE)
_TIMER_SET_RE = re.compile(r"\b(setInterval|setTimeout|addEventListener)\s*\(")
_TIMER_CLEAR_RE = re.compile(r"\b(clearInterval|clearTimeout|removeEventListener)\s*\(")
_CLASS_RE = re.compile(r"\.([A-Za-z][A-Za-z0-9_-]*)")


# --- errors & validation -------------------------------------------------

class EntropyError(ValueError):
    """Raised when the entropy scan cannot complete safely."""


def _fail(message: str) -> None:
    raise EntropyError(message)


def _is_linklike(path: Path) -> bool:
    """True for symlinks and Windows reparse points."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


def _parts(value: str) -> tuple[str, ...]:
    return tuple(part.casefold() for part in PurePosixPath(value).parts)


def _within(path: str, root: str) -> bool:
    candidate = _parts(path)
    owner = _parts(root)
    if owner and owner[-1].endswith(".md"):
        return candidate == owner
    return len(candidate) >= len(owner) and candidate[: len(owner)] == owner


def _find_project_root(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            _fail(f"--project-root 不存在或不是目录: {explicit}")
        if _is_linklike(p):
            _fail(f"--project-root 不能是符号链接或 reparse point: {explicit}")
        return p
    cur = Path.cwd().resolve()
    for cand in [cur, *cur.parents]:
        if (cand / ".git").exists() or (cand / ".trellis").exists():
            return cand
    return cur


def _validate_project_root(root: Path) -> None:
    resolved = root.resolve()
    if resolved == resolved.parent:
        _fail("项目根解析到文件系统根目录，拒绝。")
    if _is_linklike(resolved):
        _fail(f"项目根是符号链接或 reparse point: {root}")


def _resolve_output_path(root: Path, requested: str | Path) -> Path:
    """Resolve a repo-relative write path without escaping active roots."""
    raw = str(requested).replace("\\", "/")
    pure = PurePosixPath(raw)
    if not raw or Path(requested).is_absolute() or pure.is_absolute() or ":" in pure.parts[0]:
        _fail(f"输出路径必须是项目相对路径，禁止 absolute path: {raw}")
    if any(part in {"", ".", ".."} for part in pure.parts):
        _fail(f"输出路径包含不安全片段: {raw}")
    relative = pure.as_posix()
    if any(_within(relative, item) for item in FORBIDDEN_OUTPUT_ROOTS):
        _fail(f"输出路径落入 forbidden root: {relative}")
    if not any(_within(relative, item) for item in ALLOWED_OUTPUT_ROOTS):
        _fail(f"输出路径不在 active roots: {relative}")

    target = root.joinpath(*pure.parts)
    resolved = target.resolve(strict=False)
    try:
        resolved_relative = resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise EntropyError(f"输出路径逃逸项目根: {relative}") from exc
    if any(_within(resolved_relative, item) for item in FORBIDDEN_OUTPUT_ROOTS):
        _fail(f"输出路径经 symlink/junction 落入 forbidden root: {relative} -> {resolved_relative}")
    if not any(_within(resolved_relative, item) for item in ALLOWED_OUTPUT_ROOTS):
        _fail(f"输出路径经 symlink/junction 离开 active roots: {relative} -> {resolved_relative}")
    return resolved


# --- IO helpers ----------------------------------------------------------

def _load_json_yaml(path: Path) -> dict[str, Any] | None:
    """Load a JSON-formatted YAML file; return None if missing."""
    if not path.is_file() or _is_linklike(path):
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise EntropyError(f"无法读取 {path}: {exc}") from exc
    if not text.strip():
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise EntropyError(f"{path} 必须是 JSON-formatted YAML: {exc}") from exc
    if not isinstance(data, dict):
        _fail(f"{path} 根节点必须是对象")
    return data


def _iter_files(
    root: Path,
    dirs: list[Path],
    extensions: set[str] | None = None,
) -> list[Path]:
    """Return files under ``dirs`` (relative to ``root``) matching ``extensions``.

    Skips symlinks/reparse points and files larger than ``MAX_FILE_BYTES``.
    """
    files: list[Path] = []
    for base in dirs:
        base_path = root / base
        if not base_path.is_dir() or _is_linklike(base_path):
            continue
        for dirpath, _dirnames, filenames in os.walk(base_path):
            current = Path(dirpath)
            if _is_linklike(current):
                continue
            for name in filenames:
                p = current / name
                if _is_linklike(p):
                    continue
                if extensions is not None and p.suffix.lower() not in extensions:
                    continue
                try:
                    if p.is_file() and p.stat().st_size <= MAX_FILE_BYTES:
                        files.append(p)
                except OSError:
                    continue
    return files


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, UnicodeDecodeError) as exc:
        raise EntropyError(f"无法读取 {path}: {exc}") from exc


def _atomic_write(target: Path, payload: bytes) -> bool:
    """Stage to a temp file in the same parent, fsync, then os.replace.

    Returns False when the target already holds the exact payload bytes.
    """
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


# --- baseline handling ---------------------------------------------------

def _load_baseline(root: Path) -> tuple[dict[str, str], dict[str, int], list[str]]:
    """Return (directories, thresholds, enabled_metrics) from the overlay baseline."""
    data = _load_json_yaml(root / BASELINE_REL)
    if data is None:
        return dict(DEFAULT_DIRECTORIES), dict(DEFAULT_THRESHOLDS), list(DEFAULT_ENABLED)

    directories: dict[str, str] = {}
    raw_dirs = data.get("directories")
    if isinstance(raw_dirs, dict):
        directories = {str(k): str(v) for k, v in raw_dirs.items() if isinstance(v, str)}
    if not directories:
        directories = dict(DEFAULT_DIRECTORIES)

    thresholds: dict[str, int] = dict(DEFAULT_THRESHOLDS)
    raw_thresholds = data.get("thresholds")
    if isinstance(raw_thresholds, dict):
        for k, v in raw_thresholds.items():
            try:
                thresholds[str(k)] = int(v)
            except (TypeError, ValueError):
                pass

    enabled: list[str] = []
    raw_enabled = data.get("enabled")
    if isinstance(raw_enabled, list):
        enabled = [str(item) for item in raw_enabled if isinstance(item, str)]
    if not enabled:
        enabled = list(DEFAULT_ENABLED)

    return directories, thresholds, enabled


def _build_baseline_doc(
    directories: dict[str, str],
    metrics: list[dict[str, Any]],
) -> dict[str, Any]:
    thresholds: dict[str, int] = {}
    enabled: list[str] = []
    for m in metrics:
        if m.get("skipped"):
            continue
        thresholds[m["name"]] = m["value"]
        enabled.append(m["name"])
    return {
        "schema_version": 1,
        "document_type": "entropy-baseline",
        "directories": directories,
        "thresholds": thresholds,
        "enabled": enabled,
    }


# --- metric scanners -----------------------------------------------------

def _dir_paths(directories: dict[str, str], names: list[str]) -> list[Path]:
    return [Path(directories[n]) for n in names if n in directories]


def _count_imports(text: str) -> list[str]:
    sources: list[str] = []
    for match in _IMPORT_RE.finditer(text):
        src = match.group(1) or match.group(2)
        if src:
            sources.append(src)
    return sources


def _metric_result(
    name: str,
    value: int,
    baseline_value: int,
    threshold: int,
    skipped: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    if skipped:
        trend = "flat"
        exceeded = False
    else:
        trend = "up" if value > baseline_value else ("down" if value < baseline_value else "flat")
        exceeded = value > threshold
    return {
        "name": name,
        "value": value,
        "baseline_value": baseline_value,
        "trend": trend,
        "threshold": threshold,
        "exceeded": exceeded,
        "skipped": skipped,
        "reason": reason,
    }


def _scan_unregistered_components(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    data = _load_json_yaml(root / "outputs/frontend/10_planned/component-selection-register.yaml")
    selections = data.get("component_selections") if isinstance(data, dict) else []
    if not isinstance(selections, list):
        selections = []
    value = sum(1 for item in selections if isinstance(item, dict) and item.get("status") == "UNASSESSED")
    return _metric_result("unregistered_components", value, 0, 0)


def _scan_duplicate_semantic_components(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    data = _load_json_yaml(root / "outputs/frontend/10_planned/component-selection-register.yaml")
    selections = data.get("component_selections") if isinstance(data, dict) else []
    if not isinstance(selections, list):
        selections = []
    counts: dict[str, int] = {}
    for item in selections:
        if isinstance(item, dict):
            cid = item.get("capability_id")
            if isinstance(cid, str):
                counts[cid] = counts.get(cid, 0) + 1
    value = sum(1 for c in counts.values() if c > 1)
    return _metric_result("duplicate_semantic_components", value, 0, 0)


def _scan_multiple_http_clients(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    path = root / "package.json"
    if not path.is_file():
        return _metric_result("multiple_http_clients", 0, 0, DEFAULT_THRESHOLDS["multiple_http_clients"])
    data = _load_json_yaml(path)
    if not isinstance(data, dict):
        data = {}
    found: set[str] = set()
    for section in ("dependencies", "devDependencies", "peerDependencies"):
        deps = data.get(section)
        if isinstance(deps, dict):
            for name in deps:
                base = name.split("/")[0] if not name.startswith("@") else "/".join(name.split("/")[:2])
                if name in HTTP_CLIENT_LIBS or base in HTTP_CLIENT_LIBS:
                    found.add(name)
    value = len(found)
    return _metric_result(
        "multiple_http_clients",
        value,
        DEFAULT_THRESHOLDS["multiple_http_clients"],
        DEFAULT_THRESHOLDS["multiple_http_clients"],
    )


def _scan_multiple_state_libraries(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    path = root / "package.json"
    if not path.is_file():
        return _metric_result("multiple_state_libraries", 0, 0, DEFAULT_THRESHOLDS["multiple_state_libraries"])
    data = _load_json_yaml(path)
    if not isinstance(data, dict):
        data = {}
    found: set[str] = set()
    for section in ("dependencies", "devDependencies", "peerDependencies"):
        deps = data.get(section)
        if isinstance(deps, dict):
            for name in deps:
                base = name.split("/")[0] if not name.startswith("@") else "/".join(name.split("/")[:2])
                if name in STATE_LIBRARIES or base in STATE_LIBRARIES:
                    found.add(name)
    value = len(found)
    return _metric_result(
        "multiple_state_libraries",
        value,
        DEFAULT_THRESHOLDS["multiple_state_libraries"],
        DEFAULT_THRESHOLDS["multiple_state_libraries"],
    )


def _placeholder_metric(
    root: Path,
    name: str,
    path_relative: str,
    counter: Any,
    threshold_default: int,
) -> dict[str, Any]:
    path = root / path_relative
    if not path.is_file():
        return _metric_result(
            name,
            0,
            0,
            0,
            skipped=True,
            reason=f"{path_relative} 不存在，跳过该指标（placeholder）",
        )
    data = _load_json_yaml(path)
    if not isinstance(data, dict):
        return _metric_result(
            name,
            0,
            0,
            0,
            skipped=True,
            reason=f"{path_relative} 格式非法，跳过该指标（placeholder）",
        )
    try:
        value = int(counter(data))
    except Exception as exc:
        return _metric_result(
            name,
            0,
            0,
            0,
            skipped=True,
            reason=f"{path_relative} 计数失败: {exc}",
        )
    return _metric_result(name, value, 0, 0)


def _count_unconfirmed_mock_fields(data: dict[str, Any]) -> int:
    entries = data.get("entries") or data.get("mocks") or []
    if not isinstance(entries, list):
        entries = []
    count = 0
    for item in entries:
        if not isinstance(item, dict):
            continue
        if item.get("unconfirmed") is True or item.get("confirmed") is False:
            count += 1
    return count


def _count_unexpired_exceptions(data: dict[str, Any]) -> int:
    items = data.get("items") or []
    if not isinstance(items, list):
        items = []
    return sum(1 for item in items if isinstance(item, dict) and not item.get("expiry_date"))


def _count_dead_references(data: dict[str, Any]) -> int:
    items = data.get("items") or []
    if not isinstance(items, list):
        items = []
    return sum(
        1
        for item in items
        if isinstance(item, dict) and item.get("legacy_remaining", 0) > 0
    )


def _count_duplicate_query_keys(data: dict[str, Any]) -> int:
    keys = data.get("keys") or []
    if not isinstance(keys, list):
        keys = []
    counts: dict[Any, int] = {}
    for key in keys:
        counts[key] = counts.get(key, 0) + 1
    return sum(1 for c in counts.values() if c > 1)


def _scan_important_count(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, dirs, STYLE_EXTENSIONS)
    value = 0
    for p in files:
        text = _read_text(p)
        value += len(_IMPORTANT_RE.findall(text))
    threshold = DEFAULT_THRESHOLDS["important_count"]
    return _metric_result("important_count", value, threshold, threshold)


def _scan_hardcoded_colors(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, dirs, STYLE_EXTENSIONS)
    value = 0
    for p in files:
        text = _read_text(p)
        value += len(_COLOR_RE.findall(text))
    return _metric_result("hardcoded_colors", value, 0, 0)


def _scan_direct_vendor_imports(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    data = _load_json_yaml(root / "outputs/frontend/10_planned/vendor-adapter-registry.yaml")
    libraries = data.get("libraries") if isinstance(data, dict) else []
    if not isinstance(libraries, list) or not libraries:
        return _metric_result(
            "direct_vendor_imports",
            0,
            0,
            0,
            skipped=True,
            reason="vendor-adapter-registry.yaml 不存在或为空，跳过",
        )

    src_dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, src_dirs, SOURCE_EXTENSIONS)
    value = 0
    for p in files:
        rel_parts = p.relative_to(root).parts
        text = _read_text(p)
        sources = _count_imports(text)
        for entry in libraries:
            if not isinstance(entry, dict):
                continue
            lib = entry.get("library")
            adapter_dir = entry.get("adapter_dir")
            if not isinstance(lib, str) or not lib:
                continue
            if isinstance(adapter_dir, str) and adapter_dir:
                adapter_parts = tuple(Path(adapter_dir).parts)
                if rel_parts[: len(adapter_parts)] == adapter_parts:
                    continue
            prefix_slash = lib + "/"
            prefix_dash = lib + "-"
            for src in sources:
                if src == lib or src.startswith(prefix_slash) or src.startswith(prefix_dash):
                    value += 1
                    break  # count one per file per library
    return _metric_result("direct_vendor_imports", value, 0, 0)


def _scan_deep_imports(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    src_dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, src_dirs, SOURCE_EXTENSIONS)
    value = 0
    for p in files:
        text = _read_text(p)
        for src in _count_imports(text):
            if src.startswith(".") or src.startswith("@/"):
                # Count path depth; imports deeper than 3 segments are "deep".
                depth = len([part for part in src.split("/") if part and part not in (".", "..")])
                if depth > 3:
                    value += 1
    threshold = DEFAULT_THRESHOLDS["deep_imports"]
    return _metric_result("deep_imports", value, threshold, threshold)


def _scan_oversized_components(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    dirs = _dir_paths(directories, ["pages", "widgets", "features", "entities"])
    files = _iter_files(root, dirs, SOURCE_EXTENSIONS)
    threshold = DEFAULT_THRESHOLDS["oversized_components"]
    value = 0
    for p in files:
        text = _read_text(p)
        loc = len(text.splitlines())
        if loc > threshold:
            value += 1
    return _metric_result("oversized_components", value, threshold, threshold)


def _scan_native_control_violations(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, dirs, NATIVE_CONTROL_EXTENSIONS)
    value = 0
    for p in files:
        text = _read_text(p)
        value += len(_NATIVE_CONTROL_RE.findall(text))
    return _metric_result("native_control_violations", value, 0, 0)


def _scan_page_overrides_base(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    shared_dirs = _dir_paths(directories, ["shared"])
    shared_files = _iter_files(root, shared_dirs, {".css", ".scss", ".less"})
    shared_classes: set[str] = set()
    for p in shared_files:
        text = _read_text(p)
        for match in _CLASS_RE.finditer(text):
            shared_classes.add(match.group(1))

    if not shared_classes:
        return _metric_result(
            "page_overrides_base",
            0,
            0,
            0,
            skipped=True,
            reason="shared 目录无 CSS 类名可比对，跳过（启发式）",
        )

    business_dirs = _dir_paths(directories, ["pages", "widgets", "features", "entities"])
    business_files = _iter_files(root, business_dirs, {".css", ".scss", ".less"})
    value = 0
    for p in business_files:
        text = _read_text(p)
        # Split blocks by '{' and selectors by ','.
        for block in text.split("{"):
            for selector in block.split(","):
                sel = selector.strip()
                if not sel:
                    continue
                if any(cls in sel for cls in shared_classes):
                    value += 1
    return _metric_result("page_overrides_base", value, 0, 0)


def _scan_uncleared_timers_listeners(root: Path, directories: dict[str, str]) -> dict[str, Any]:
    dirs = _dir_paths(directories, ["src"])
    files = _iter_files(root, dirs, SOURCE_EXTENSIONS)
    sets = 0
    clears = 0
    for p in files:
        text = _read_text(p)
        sets += len(_TIMER_SET_RE.findall(text))
        clears += len(_TIMER_CLEAR_RE.findall(text))
    value = max(0, sets - clears)
    return _metric_result(
        "uncleared_timers_listeners",
        value,
        0,
        0,
        reason="启发式计数（set/clear 配对），置信度低",
    )


def _scan_circular_dependencies(root: Path, directories: dict[str, str], baseline: dict[str, Any]) -> dict[str, Any]:
    if "circular_dependency_config" not in baseline:
        return _metric_result(
            "circular_dependencies",
            0,
            0,
            0,
            skipped=True,
            reason="缺少 circular_dependency_config，不假装检测",
        )
    # Placeholder: real detection needs dependency graph configuration.
    return _metric_result(
        "circular_dependencies",
        0,
        0,
        0,
        skipped=True,
        reason="循环依赖检测需要外部配置，当前未实现",
    )


def _scan_shared_business_code(root: Path, directories: dict[str, str], baseline: dict[str, Any]) -> dict[str, Any]:
    if "shared_business_code_config" not in baseline:
        return _metric_result(
            "shared_business_code",
            0,
            0,
            0,
            skipped=True,
            reason="缺少 shared_business_code_config，不假装检测",
        )
    return _metric_result(
        "shared_business_code",
        0,
        0,
        0,
        skipped=True,
        reason="shared/business 分类需要外部配置，当前未实现",
    )


# --- orchestration -------------------------------------------------------

METRIC_DISPATCH: dict[str, Any] = {
    "unregistered_components": _scan_unregistered_components,
    "duplicate_semantic_components": _scan_duplicate_semantic_components,
    "multiple_http_clients": _scan_multiple_http_clients,
    "multiple_state_libraries": _scan_multiple_state_libraries,
    "unconfirmed_mock_fields": lambda r, d: _placeholder_metric(
        r, "unconfirmed_mock_fields", "outputs/frontend/10_planned/mock-registry.yaml", _count_unconfirmed_mock_fields, 0
    ),
    "unexpired_exceptions": lambda r, d: _placeholder_metric(
        r, "unexpired_exceptions", "outputs/frontend/10_planned/exception-ledger.yaml", _count_unexpired_exceptions, 0
    ),
    "dead_references": lambda r, d: _placeholder_metric(
        r, "dead_references", "outputs/frontend/10_planned/migration-ledger.yaml", _count_dead_references, 0
    ),
    "duplicate_query_keys": lambda r, d: _placeholder_metric(
        r, "duplicate_query_keys", "outputs/frontend/10_planned/query-key-registry.yaml", _count_duplicate_query_keys, 0
    ),
    "important_count": _scan_important_count,
    "hardcoded_colors": _scan_hardcoded_colors,
    "direct_vendor_imports": _scan_direct_vendor_imports,
    "deep_imports": _scan_deep_imports,
    "oversized_components": _scan_oversized_components,
    "native_control_violations": _scan_native_control_violations,
    "page_overrides_base": _scan_page_overrides_base,
    "uncleared_timers_listeners": _scan_uncleared_timers_listeners,
}


def _apply_threshold_and_baseline(
    metrics: list[dict[str, Any]],
    thresholds: dict[str, int],
) -> list[dict[str, Any]]:
    """Fill baseline_value and threshold from the overlay config."""
    for m in metrics:
        name = m["name"]
        threshold = thresholds.get(name, 0)
        # When a metric was skipped, baseline_value stays at 0 and it never exceeds.
        baseline_value = 0 if m.get("skipped") else threshold
        m["baseline_value"] = baseline_value
        m["threshold"] = threshold
        if not m.get("skipped"):
            m["exceeded"] = m["value"] > threshold
            m["trend"] = "up" if m["value"] > baseline_value else ("down" if m["value"] < baseline_value else "flat")
    return metrics


def run_scan(root: Path, baseline: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, int], list[str]]:
    """Run all enabled metrics and return (metrics, directories, thresholds, enabled)."""
    directories, thresholds, enabled = _load_baseline(root)
    if baseline:
        # Allow a caller-provided overlay baseline for tests.
        for k, v in baseline.get("thresholds", {}).items():
            try:
                thresholds[k] = int(v)
            except (TypeError, ValueError):
                pass
        if baseline.get("directories"):
            directories.update(baseline["directories"])
        if baseline.get("enabled"):
            enabled = list(baseline["enabled"])

    metrics: list[dict[str, Any]] = []
    for name in enabled:
        func = METRIC_DISPATCH.get(name)
        if func is None:
            if name in ("circular_dependencies", "shared_business_code"):
                # These require explicit config; keep their dedicated scanners.
                func = _scan_circular_dependencies if name == "circular_dependencies" else _scan_shared_business_code
            else:
                metrics.append(
                    _metric_result(
                        name,
                        0,
                        0,
                        0,
                        skipped=True,
                        reason="未识别的指标",
                    )
                )
                continue
        try:
            if name in ("circular_dependencies", "shared_business_code"):
                m = func(root, directories, {"circular_dependency_config": baseline.get("circular_dependency_config")} if baseline and "circular_dependency_config" in (baseline or {}) else {})
            else:
                m = func(root, directories)
        except EntropyError:
            raise
        except Exception as exc:
            m = _metric_result(name, 0, 0, 0, skipped=True, reason=f"扫描异常: {exc}")
        metrics.append(m)

    metrics = _apply_threshold_and_baseline(metrics, thresholds)
    return metrics, directories, thresholds, enabled


def _assess(metrics: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive an honest verdict from per-metric results.

    Coverage is measured against every default metric (``DEFAULT_ENABLED``), not
    the configured ``enabled`` subset — otherwise shrinking ``enabled`` shrinks the
    denominator and a near-empty scan still reads as fully green (P-5).
    """
    evaluated = [m for m in metrics if not m.get("skipped")]
    exceeded = [m["name"] for m in evaluated if m.get("exceeded")]
    total = len(DEFAULT_ENABLED)
    degraded = bool(exceeded)
    if degraded:
        verdict = "FRONTEND_GOVERNANCE_DEGRADED"
    elif not evaluated:
        # A scan that evaluated nothing must not claim health — that is the lie.
        verdict = "GOVERNANCE_NOT_EVALUATED"
    else:
        verdict = "GOVERNANCE_HEALTHY"
    return {
        "degraded": degraded,
        "exceeded": exceeded,
        "evaluated": len(evaluated),
        "skipped": len(metrics) - len(evaluated),
        "not_enabled": max(0, total - len(metrics)),
        "total": total,
        "verdict": verdict,
    }


def _signal(task: str, assessment: dict[str, Any]) -> GovernanceSignalCommand:
    if assessment["degraded"]:
        reason = "FRONTEND_GOVERNANCE_DEGRADED: " + ",".join(assessment["exceeded"])
    elif assessment["verdict"] == "GOVERNANCE_NOT_EVALUATED":
        reason = f"GOVERNANCE_NOT_EVALUATED: 0/{assessment['total']} metrics evaluated"
    elif assessment["evaluated"] < assessment["total"]:
        reason = (
            "GOVERNANCE_HEALTHY (partial coverage: "
            f"{assessment['evaluated']}/{assessment['total']} metrics evaluated)"
        )
    else:
        reason = "GOVERNANCE_HEALTHY"
    return GovernanceSignalCommand(
        task=task,
        signal="governance_degraded",
        degraded=assessment["degraded"],
        reason=reason,
    )


def _render_report(metrics: list[dict[str, Any]], assessment: dict[str, Any], signal_command: str, root: Path) -> str:
    lines: list[str] = []
    lines.append("# 前端熵增审计报告")
    lines.append("")
    lines.append(f"- 项目根: `{root}`")
    lines.append("")
    lines.append(f"## 总体判定: {assessment['verdict']}")
    lines.append("")
    lines.append(
        "- 覆盖: "
        f"{assessment['evaluated']}/{assessment['total']} 指标实际评估，"
        f"{assessment['skipped']} 跳过，{assessment['not_enabled']} 未启用"
    )
    if assessment["verdict"] == "GOVERNANCE_NOT_EVALUATED":
        lines.append("- 警告: 本次扫描未实际评估任何指标，不能据此认定治理健康")
    elif assessment["evaluated"] < assessment["total"]:
        lines.append("- 提示: 仅部分指标被评估，「健康」结论不覆盖未评估/未启用项")
    lines.append("")
    lines.append("## 18 项熵增指标")
    lines.append("")
    lines.append("| 指标 | 当前值 | 基线值 | 趋势 | 阈值 | 超限 | 备注 |")
    lines.append("|---|---|---|---|---|---|---|")
    for m in metrics:
        note = m.get("reason", "") if m.get("skipped") else ""
        exceeded = "是" if m.get("exceeded") else "否"
        lines.append(
            f"| {m['name']} | {m['value']} | {m['baseline_value']} | {m['trend']} | {m['threshold']} | {exceeded} | {note} |"
        )
    lines.append("")
    exceeded = [m["name"] for m in metrics if m.get("exceeded")]
    if exceeded:
        lines.append("## 超限项与整改指引")
        lines.append("")
        for name in exceeded:
            lines.append(f"- `{name}`: 超过阈值，需按对应 hard-spec 协议与事实源整改。")
        lines.append("")
    lines.append("## 建议治理命令")
    lines.append("")
    lines.append(f"```text\n{signal_command}\n```")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="项目根目录（默认当前目录）")
    parser.add_argument("--confirm", action="store_true", help="确认写入（默认 dry-run）")
    parser.add_argument("--init", action="store_true", help="根据当前扫描生成 entropy-baseline.yaml")
    parser.add_argument("--task", default="<task>", help="Trellis task 目录名（用于生成可执行 governance-signal 命令）")
    parser.add_argument("--output-dir", type=Path, help="覆盖报告输出目录（默认 outputs/skill-invocations/<timestamp>-entropy-audit）")
    args = parser.parse_args(argv)

    try:
        root = _find_project_root(str(args.project_root) if args.project_root else None)
        _validate_project_root(root)

        # Run the scan.
        metrics, directories, thresholds, enabled = run_scan(root)
        assessment = _assess(metrics)
        degraded = assessment["degraded"]
        signal = _signal(args.task, assessment)
        signal_command = signal.render()

        # --init: scaffold/update baseline from current scan values.
        if args.init:
            baseline_doc = _build_baseline_doc(directories, metrics)
            baseline_path = _resolve_output_path(root, BASELINE_REL)
            if args.confirm:
                payload = json.dumps(baseline_doc, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"
                _atomic_write(baseline_path, payload)

        # --confirm: write the report and machine-readable payload.
        invocation_dir: Path | None = None
        if args.confirm or args.output_dir:
            if args.output_dir:
                invocation_dir = _resolve_output_path(root, args.output_dir)
            else:
                timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                invocation_dir = _resolve_output_path(
                    root, INVOCATION_ROOT / f"{timestamp}-entropy-audit"
                )

        if args.confirm and invocation_dir is not None:
            invocation_dir.mkdir(parents=True, exist_ok=True)
            report_path = invocation_dir / "report.md"
            data_path = invocation_dir / "report-data.json"
            report_payload = _render_report(metrics, assessment, signal_command, root).encode("utf-8")
            data_payload = json.dumps(
                {
                    "degraded": degraded,
                    "verdict": assessment["verdict"],
                    "coverage": {
                        "evaluated": assessment["evaluated"],
                        "skipped": assessment["skipped"],
                        "not_enabled": assessment["not_enabled"],
                        "total": assessment["total"],
                    },
                    "metrics": metrics,
                    "signal_command": signal_command,
                    "signal": signal.as_dict(),
                    "project_root": str(root),
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ).encode("utf-8") + b"\n"
            _atomic_write(report_path, report_payload)
            _atomic_write(data_path, data_payload)

        payload: dict[str, Any] = {
            "ok": True,
            "dry_run": not args.confirm,
            "init": args.init,
            "degraded": degraded,
            "verdict": assessment["verdict"],
            "coverage": {
                "evaluated": assessment["evaluated"],
                "skipped": assessment["skipped"],
                "not_enabled": assessment["not_enabled"],
                "total": assessment["total"],
            },
            "metrics": metrics,
            "signal_command": signal_command,
            "signal": signal.as_dict(),
        }
        if invocation_dir is not None:
            payload["invocation_dir"] = str(invocation_dir.relative_to(root))
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if not degraded else 2
    except EntropyError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
