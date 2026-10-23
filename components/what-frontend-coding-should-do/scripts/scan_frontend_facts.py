#!/usr/bin/env python3
"""将仓库事实扫描为可审查的解剖补丁，不将观察结果断言为产品意图。"""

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
import re
import sys
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from scan_shared import is_test_path  # noqa: E402


SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".cjs"}
IGNORED_PARTS = {
    ".git",
    ".trellis",
    ".agents",
    ".codex",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "outputs",
    ".next",
    ".nuxt",
    "vendor",
}
EXPORT_RE = re.compile(
    r"\bexport\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)
NAMED_EXPORT_RE = re.compile(r"\bexport\s*\{([^}]+)\}")
ROUTE_PATTERNS = (
    re.compile(r"<Route\b[^>]*\bpath\s*=\s*[\"']([^\"']+)[\"']"),
    re.compile(r"\bpath\s*:\s*[\"'](/[^\"']*)[\"']"),
)
API_PATTERNS = (
    re.compile(r"\bfetch\s*\(\s*[\"']([^\"']+)[\"']"),
    re.compile(r"\b(?:axios|client|api)\.(get|post|put|patch|delete)\s*\(\s*[\"']([^\"']+)[\"']", re.IGNORECASE),
)


def _stable_id(prefix: str, value: str) -> str:
    token = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12].upper()
    return f"{prefix}-{token}"


def _fact(entity_id: str, verified_at: str | None, **values: Any) -> dict[str, Any]:
    return {
        "id": entity_id,
        "status": "current",
        "confidence": "inferred",
        "sources": ["SRC-REPO-SCAN"],
        "last_verified_at": verified_at,
        **values,
    }


def _candidate_roots(project_root: Path) -> list[Path]:
    preferred = [project_root / name for name in ("src", "app", "apps", "packages")]
    roots = [path for path in preferred if path.is_dir()]
    return roots or [project_root]


def _iter_source_files(project_root: Path, max_files: int) -> Iterable[Path]:
    seen: set[Path] = set()
    count = 0
    for root in _candidate_roots(project_root):
        for path in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
            if count >= max_files:
                return
            if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            relative = path.relative_to(project_root)
            if any(part in IGNORED_PARTS for part in relative.parts):
                continue
            if path in seen or path.stat().st_size > 1_000_000:
                continue
            seen.add(path)
            count += 1
            yield path


def _symbols(text: str) -> list[str]:
    result = set(EXPORT_RE.findall(text))
    for group in NAMED_EXPORT_RE.findall(text):
        for raw in group.split(","):
            name = raw.strip().split(" as ")[-1].strip()
            if re.fullmatch(r"[A-Za-z_$][\w$]*", name):
                result.add(name)
    return sorted(result)


def _package_facts(project_root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    package = project_root / "package.json"
    if not package.is_file():
        return [], []
    try:
        document = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], []
    technology: list[dict[str, Any]] = []
    if document.get("packageManager"):
        technology.append({"name": "package-manager", "value": document["packageManager"], "source": "package.json#packageManager"})
    dependencies = {**document.get("dependencies", {}), **document.get("devDependencies", {})}
    for name in ("react", "vue", "next", "nuxt", "vite", "webpack", "typescript"):
        if name in dependencies:
            technology.append({"name": name, "value": dependencies[name], "source": f"package.json#{name}"})
    commands = [
        {"purpose": name, "command": f"<package-manager> run {name}", "cwd": ".", "source": f"package.json#scripts.{name}"}
        for name in sorted(document.get("scripts", {}))
    ]
    return technology, commands


def scan(project_root: Path, max_files: int, verified_at: str | None) -> dict[str, Any]:
    code_entries: list[dict[str, Any]] = []
    routes: dict[str, dict[str, Any]] = {}
    operations: dict[str, dict[str, Any]] = {}
    tests: list[dict[str, Any]] = []

    for path in _iter_source_files(project_root, max_files):
        relative = path.relative_to(project_root).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        symbols = _symbols(text)
        if symbols:
            for symbol in symbols:
                identity = f"{relative}#{symbol}"
                code_entries.append(
                    _fact(
                        _stable_id("CODE", identity),
                        verified_at,
                        concept="仓库导出项",
                        kind="导出项",
                        path=relative,
                        export=symbol,
                        feature_ids=[],
                        api_ids=[],
                        test_ids=[],
                    )
                )
        elif any(part.lower() in {"pages", "routes", "features", "components", "services", "stores"} for part in path.parts):
            code_entries.append(
                _fact(
                    _stable_id("CODE", relative),
                    verified_at,
                    concept="仓库模块",
                    kind="模块",
                    path=relative,
                    export=None,
                    feature_ids=[],
                    api_ids=[],
                    test_ids=[],
                )
            )

        for pattern in ROUTE_PATTERNS:
            for route in pattern.findall(text):
                if not route.startswith("/"):
                    continue
                route_id = _stable_id("ROUTE", route)
                routes[route_id] = _fact(
                    route_id,
                    verified_at,
                    route=route,
                    page="仓库扫描发现的路由",
                    entry=relative,
                    role_ids=[],
                    feature_ids=[],
                    code_ids=[],
                )

        for pattern in API_PATTERNS:
            for match in pattern.findall(text):
                if isinstance(match, tuple):
                    method, endpoint = match
                else:
                    method, endpoint = "UNKNOWN", match
                if not endpoint.startswith(("/", "http://", "https://")):
                    continue
                normalized = endpoint if not endpoint.startswith(("http://", "https://")) else "EXTERNAL_URL_REDACTED"
                identity = f"{method.upper()}:{endpoint}"
                operation_id = _stable_id("API", identity)
                operations[operation_id] = _fact(
                    operation_id,
                    verified_at,
                    operation_id=operation_id,
                    contract_id=None,
                    method=method.upper(),
                    transport=normalized,
                    authority="observed-callsite",
                    owner=None,
                    version=None,
                    feature_ids=[],
                    code_path=relative,
                )

        if is_test_path(relative):
            tests.append(
                _fact(
                    _stable_id("TEST", relative),
                    verified_at,
                    kind="仓库测试",
                    path=relative,
                    case=None,
                    feature_ids=[],
                )
            )

    technology, commands = _package_facts(project_root)
    source = {
        "id": "SRC-REPO-SCAN",
        "type": "repository-scan",
        "ref": ".",
        "authority": "observed",
        "version": None,
        "sha256": None,
        "last_verified_at": verified_at,
    }
    return {
        "files": {
            "sources.yaml": {"sources": [source]},
            "runtime.yaml": {
                "meta": {
                    "id": "RUNTIME-LOCAL",
                    "status": "current",
                    "confidence": "inferred",
                    "sources": ["SRC-REPO-SCAN"],
                    "last_verified_at": verified_at,
                    "owner": None,
                },
                "technology": technology,
                "commands": commands,
            },
            "route-map.yaml": {"routes": [routes[key] for key in sorted(routes)]},
            "code-map.yaml": {"entries": sorted(code_entries, key=lambda item: item["id"])},
            "api-map.yaml": {"operations": [operations[key] for key in sorted(operations)]},
            "test-map.yaml": {"tests": sorted(tests, key=lambda item: item["id"])},
        },
        "review": {
            "warning": "仓库扫描只能建立已观察到的当前候选事实；提升其状态前，请先审查并关联产品、接口或设计权威来源。",
            "files_scanned_limit": max_files,
            "truncated_possible": len(list(_iter_source_files(project_root, max_files + 1))) > max_files,
        },
    }


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--max-files", type=int, default=500)
    parser.add_argument("--verified-at", help="显式指定 ISO 日期时间；省略时扫描候选项保持未验证状态")
    args = parser.parse_args()
    project_root = args.project_root.resolve()
    if not project_root.is_dir():
        print(json.dumps({"ok": False, "error": f"找不到项目根目录：{project_root}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    document = scan(project_root, max(1, args.max_files), args.verified_at)
    rendered = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        if args.output:
            target, _ = resolve_output_path(project_root, args.output, allowed_roots=("outputs/frontend/10_working",))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rendered, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(rendered)
        return 0
    except (OutputPathError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
