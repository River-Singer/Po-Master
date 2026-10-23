#!/usr/bin/env python3
"""扫描真实前端仓库并生成仅为 DISCOVERED 的 v3 实现 sidecar。"""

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
import os
import re
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from scan_shared import is_test_path  # noqa: E402


VERIFIED_ROOT = "outputs/frontend/20_verified"
SIDECAR_NAMES = (
    "01_code-anatomy.yaml",
    "02_runtime-build-map.yaml",
    "03_api-integration-map.yaml",
    "04_test-acceptance-map.yaml",
    "05_traceability-impact-graph.yaml",
    "06_drift-register.yaml",
)
SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}
IGNORED_PARTS = {
    ".git", ".trellis", ".agents", ".codex", "node_modules", "dist", "build", "coverage",
    "outputs", ".next", ".nuxt", ".svelte-kit", "vendor", "public", "static",
}
CONFIG_NAMES = {
    "package.json", "vite.config.ts", "vite.config.js", "webpack.config.js", "webpack.config.ts",
    "next.config.js", "next.config.mjs", "next.config.ts", "nuxt.config.ts", "svelte.config.js",
    "tsconfig.json", "vitest.config.ts", "jest.config.js", "playwright.config.ts",
}
EXPORT_RE = re.compile(
    r"\bexport\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?"
    r"(?:function|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)
NAMED_EXPORT_RE = re.compile(r"\bexport\s*\{([^}]+)\}")
FUNCTION_RE = re.compile(r"\b(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")
ROUTE_PATTERNS = (
    re.compile(r"<Route\b[^>]*\bpath\s*=\s*[\"']([^\"']+)[\"']"),
    re.compile(r"\bpath\s*:\s*[\"'](/[^\"']*)[\"']"),
)
API_PATTERNS = (
    re.compile(r"\bfetch\s*\(\s*[\"']([^\"']+)[\"']"),
    re.compile(r"\b(?:axios|client|api)\.(get|post|put|patch|delete)\s*\(\s*[\"']([^\"']+)[\"']", re.I),
)
TEST_CASE_RE = re.compile(r"\b(?:it|test)\s*\(\s*[\"']([^\"']+)[\"']")
IMPORT_RE = re.compile(r"\bimport\s+(?:[^;]*?\s+from\s+)?[\"']([^\"']+)[\"']")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ScanError(ValueError):
    """仓库扫描或 sidecar 写入违反契约。"""


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ScanError(f"无法读取 JSON-compatible YAML：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ScanError(f"文档根节点必须是对象：{path}")
    return value


def canonical_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    token = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:16].upper()
    return f"{prefix}-{token}"


def _safe_relative(path: Path, root: Path) -> str:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ScanError(f"仓库文件逃逸项目根：{path}") from exc
    if relative.startswith("../") or Path(relative).is_absolute():
        raise ScanError(f"不安全的仓库相对路径：{relative}")
    return relative


def _iter_files(root: Path, max_files: int) -> Iterable[Path]:
    count = 0
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().casefold()):
        if count >= max_files:
            return
        if not path.is_file():
            continue
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        if any(part in IGNORED_PARTS for part in relative.parts):
            continue
        if path.suffix.lower() not in SOURCE_SUFFIXES and path.name not in CONFIG_NAMES:
            continue
        if path.stat().st_size > 2_000_000:
            continue
        count += 1
        yield path


def _symbols(path: Path, text: str) -> list[str]:
    found = set(EXPORT_RE.findall(text))
    for group in NAMED_EXPORT_RE.findall(text):
        for raw in group.split(","):
            name = raw.strip().split(" as ")[-1].strip()
            if re.fullmatch(r"[A-Za-z_$][\w$]*", name):
                found.add(name)
    if path.suffix.lower() in {".vue", ".svelte"}:
        found.add(path.stem)
    if not found:
        found.update(FUNCTION_RE.findall(text))
    return sorted(found)


def _kind(path: str, symbol: str) -> str:
    lowered = f"{path}/{symbol}".lower()
    if "route" in lowered or "/pages/" in lowered or "/app/" in lowered:
        return "route-or-page"
    if symbol.startswith("use") or "/hooks/" in lowered:
        return "hook"
    if any(token in lowered for token in ("/store", "/state", "slice", "reducer")):
        return "store"
    if any(token in lowered for token in ("schema", "/types", ".types", "interface")):
        return "schema-or-type"
    if any(token in lowered for token in ("/api", "/service", "client")):
        return "api-client"
    if symbol[:1].isupper() or any(token in lowered for token in ("component", "/views/")):
        return "component"
    return "module-symbol"


def _repository_revision(root: Path, supplied: str | None, tree_digest: str) -> str:
    if supplied and supplied.strip():
        return supplied.strip()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, encoding="utf-8",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
        )
        value = result.stdout.strip()
        if value:
            return value
    except (OSError, subprocess.CalledProcessError):
        pass
    return f"tree-sha256:{tree_digest}"


def _resolve_module(root: Path, importer: str, source: str) -> str | None:
    if not source.startswith("."):
        return None
    base = (root / importer).parent / source
    candidates = [base] if base.suffix else [Path(str(base) + suffix) for suffix in sorted(SOURCE_SUFFIXES)]
    candidates += [base / f"index{suffix}" for suffix in sorted(SOURCE_SUFFIXES)]
    for candidate in candidates:
        if candidate.is_file():
            return _safe_relative(candidate, root)
    return None


def _base(document_type: str, blueprint_sha: str, task_id: str, review_range: str) -> dict[str, Any]:
    return {
        "schema_version": 3,
        "document_type": document_type,
        "blueprint_sha256": blueprint_sha,
        "task_id": task_id,
        "review_range": review_range,
    }


def _scan_package(root: Path, hashes: dict[str, str]) -> list[dict[str, Any]]:
    path = root / "package.json"
    if not path.is_file():
        return []
    try:
        package = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(package, dict):
        return []
    result: list[dict[str, Any]] = []
    for name, command in sorted((package.get("scripts") or {}).items()):
        if not isinstance(name, str) or not isinstance(command, str):
            continue
        result.append({
            "id": stable_id("RUNTIME", "package.json", name),
            "kind": "package-script",
            "purpose": name,
            "command": f"<package-manager> run {name}",
            "file_path": "package.json",
            "symbol": f"scripts.{name}",
            "file_sha256": hashes["package.json"],
            "evidence_state": "discovered",
            "evidence_refs": [{"type": "static-scan", "source": "package.json"}],
        })
    return result


def _reconcile_discovered(
    current: list[dict[str, Any]], previous: list[dict[str, Any]], semantic_keys: tuple[str, ...]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Preserve stable IDs across moves and retain missing prior coordinates."""
    exact = {
        (str(item.get("file_path")), str(item.get("symbol"))): item
        for item in previous
        if item.get("id") and item.get("file_path") and item.get("symbol")
    }
    by_semantic: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for item in previous:
        key = tuple(str(item.get(name, "")) for name in semantic_keys)
        if all(key):
            by_semantic.setdefault(key, []).append(item)
    current_counts: dict[tuple[str, ...], int] = {}
    for item in current:
        key = tuple(str(item.get(name, "")) for name in semantic_keys)
        if all(key):
            current_counts[key] = current_counts.get(key, 0) + 1

    consumed: set[str] = set()
    result: list[dict[str, Any]] = []
    drift: list[dict[str, Any]] = []
    for raw in current:
        candidate = dict(raw)
        prior = exact.get((str(candidate.get("file_path")), str(candidate.get("symbol"))))
        key = tuple(str(candidate.get(name, "")) for name in semantic_keys)
        if prior is None and all(key) and current_counts.get(key) == 1 and len(by_semantic.get(key, [])) == 1:
            prior = by_semantic[key][0]
        if prior is not None:
            prior_id = str(prior["id"])
            candidate["id"] = prior_id
            consumed.add(prior_id)
            old_path = prior.get("file_path")
            if old_path and old_path != candidate.get("file_path"):
                history = [value for value in prior.get("coordinate_history", []) if isinstance(value, dict)]
                old_coordinate = {"file_path": old_path, "symbol": prior.get("symbol")}
                if old_coordinate not in history:
                    history.append(old_coordinate)
                candidate["coordinate_history"] = history
                candidate["moved_from"] = sorted(set([*prior.get("moved_from", []), str(old_path)]))
                drift.append({
                    "id": stable_id("DRIFT", prior_id, "moved", str(old_path), str(candidate.get("file_path"))),
                    "state": "open",
                    "blocking": False,
                    "kind": "coordinate-moved",
                    "affected_ids": [prior_id],
                    "planned": old_coordinate,
                    "actual": {"file_path": candidate.get("file_path"), "symbol": candidate.get("symbol")},
                    "next_action": "核验新坐标后更新业务追溯。",
                })
        result.append(candidate)

    for prior in previous:
        identity = str(prior.get("id", ""))
        if not identity or identity in consumed:
            continue
        # P2-3 (PM-MNT-01): a missing record is history, not a live file
        # binding.  A once-verified record keeps its last verified sha under a
        # different name and stays blocking until explicitly retired, also on
        # every later scan (``was_verified`` survives the round trip).
        was_verified = prior.get("evidence_state") == "verified" or prior.get("was_verified") is True
        missing = dict(prior)
        missing["evidence_state"] = "missing"
        missing.pop("verification_snapshot", None)
        missing.pop("line_snapshot", None)
        last_sha = missing.pop("file_sha256", None)
        if was_verified:
            missing["was_verified"] = True
            if last_sha is not None:
                missing["last_verified_file_sha256"] = last_sha
        result.append(missing)
        drift.append({
            "id": stable_id("DRIFT", identity, "missing"),
            "state": "open",
            "blocking": was_verified,
            "kind": "coordinate-missing",
            "affected_ids": [identity],
            "planned": {"file_path": prior.get("file_path"), "symbol": prior.get("symbol")},
            "actual": None,
            "next_action": "确认删除、替代坐标或实现缺失原因。",
        })
    return sorted(result, key=lambda item: str(item.get("id", ""))), sorted(drift, key=lambda item: item["id"])


def scan_repository(
    root: Path, blueprint: dict[str, Any], task_id: str, review_range: str, trigger: str,
    repository_revision: str | None, max_files: int,
    previous: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    blueprint_sha = str((blueprint.get("blueprint") or {}).get("sha256", ""))
    if blueprint.get("document_type") != "blueprint-baseline" or not SHA256_RE.fullmatch(blueprint_sha):
        raise ScanError("必须绑定含有效 SHA-256 的 blueprint-baseline")
    if not task_id.strip() or not review_range.strip():
        raise ScanError("task_id 与 review_range 必须是非空字符串")
    limit = max(1, max_files)
    files = list(_iter_files(root, limit + 1))
    if len(files) > limit:
        raise ScanError(f"候选前端文件超过 --max-files={limit}；拒绝以截断扫描维护 Anatomy")
    hashes = {_safe_relative(path, root): file_sha256(path) for path in files}
    tree_payload = "".join(f"{name}\0{hashes[name]}\n" for name in sorted(hashes)).encode("utf-8")
    tree_digest = sha256_bytes(tree_payload)
    revision = _repository_revision(root, repository_revision, tree_digest)

    coordinates: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    operations: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    runtime = _scan_package(root, hashes)
    texts: dict[str, str] = {}
    symbols_by_file: dict[str, list[dict[str, Any]]] = {}

    for path in files:
        relative = _safe_relative(path, root)
        if path.name in CONFIG_NAMES and path.name != "package.json":
            runtime.append({
                "id": stable_id("RUNTIME", relative, "configuration"),
                "kind": "build-or-runtime-config",
                "purpose": path.name,
                "command": None,
                "file_path": relative,
                "symbol": path.name,
                "file_sha256": hashes[relative],
                "evidence_state": "discovered",
                "evidence_refs": [{"type": "static-scan", "source": relative}],
            })
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        texts[relative] = text
        line_offsets = [0]
        for match in re.finditer("\n", text):
            line_offsets.append(match.end())
        for symbol in _symbols(path, text):
            match = re.search(rf"\b{re.escape(symbol)}\b", text)
            start_line = 1 + sum(offset <= (match.start() if match else 0) for offset in line_offsets[1:])
            record = {
                "id": stable_id("CODE", relative, symbol),
                "kind": _kind(relative, symbol),
                "file_path": relative,
                "symbol": symbol,
                "file_sha256": hashes[relative],
                "line_snapshot": {
                    "start_line": start_line,
                    "repository_revision": revision,
                    "file_sha256": hashes[relative],
                },
                "evidence_state": "discovered",
                "evidence_refs": [{"type": "static-scan", "source": relative}],
            }
            coordinates.append(record)
            symbols_by_file.setdefault(relative, []).append(record)

        for pattern in ROUTE_PATTERNS:
            for route in pattern.findall(text):
                route_id = stable_id("ROUTE", route, relative)
                routes.append({
                    "id": route_id,
                    "kind": "route",
                    "route": route,
                    "file_path": relative,
                    "symbol": f"route:{route}",
                    "file_sha256": hashes[relative],
                    "evidence_state": "discovered",
                    "evidence_refs": [{"type": "static-route", "source": relative}],
                })

        for pattern in API_PATTERNS:
            for found in pattern.findall(text):
                method, endpoint = ("GET", found) if isinstance(found, str) else (found[0].upper(), found[1])
                if not endpoint.startswith(("/", "http://", "https://")):
                    continue
                transport = endpoint if endpoint.startswith("/") else "EXTERNAL_URL_REDACTED"
                operations.append({
                    "id": stable_id("API", method, endpoint, relative),
                    "operation": f"{method} {transport}",
                    "method": method,
                    "transport": transport,
                    "file_path": relative,
                    "symbol": f"{method}:{transport}",
                    "file_sha256": hashes[relative],
                    "evidence_state": "discovered",
                    "evidence_refs": [{"type": "static-callsite", "source": relative}],
                })

        if is_test_path(relative):
            cases = TEST_CASE_RE.findall(text) or [path.stem]
            for case in sorted(set(cases)):
                tests.append({
                    "id": stable_id("TEST", relative, case),
                    "kind": "repository-test",
                    "case": case,
                    "file_path": relative,
                    "symbol": case,
                    "file_sha256": hashes[relative],
                    "command": None,
                    "evidence_state": "discovered",
                    "evidence_refs": [{"type": "static-test", "source": relative}],
                })

    coordinates = sorted({item["id"]: item for item in coordinates}.values(), key=lambda item: item["id"])
    routes = sorted({item["id"]: item for item in routes}.values(), key=lambda item: item["id"])
    operations = sorted({item["id"]: item for item in operations}.values(), key=lambda item: item["id"])
    tests = sorted({item["id"]: item for item in tests}.values(), key=lambda item: item["id"])
    runtime = sorted({item["id"]: item for item in runtime}.values(), key=lambda item: item["id"])
    if not coordinates:
        raise ScanError("未发现可建立稳定 symbol 坐标的前端代码；拒绝创建实现 sidecar")
    drift_items: list[dict[str, Any]] = []
    if previous:
        old_code = previous.get("01_code-anatomy.yaml", {})
        coordinates, found = _reconcile_discovered(coordinates, old_code.get("coordinates", []), ("kind", "symbol"))
        drift_items.extend(found)
        routes, found = _reconcile_discovered(routes, old_code.get("routes", []), ("kind", "route"))
        drift_items.extend(found)
        operations, found = _reconcile_discovered(
            operations, previous.get("03_api-integration-map.yaml", {}).get("operations", []), ("method", "transport")
        )
        drift_items.extend(found)
        tests, found = _reconcile_discovered(
            tests, previous.get("04_test-acceptance-map.yaml", {}).get("acceptances", []), ("kind", "case")
        )
        drift_items.extend(found)
        runtime, found = _reconcile_discovered(
            runtime, previous.get("02_runtime-build-map.yaml", {}).get("entries", []), ("kind", "purpose")
        )
        drift_items.extend(found)

    scope_ids = sorted({str(value) for value in blueprint.get("scope_ids", []) if value})
    modules = [{
        "id": "MODULE-REPOSITORY",
        "business_ids": scope_ids,
        "evidence_state": "discovered",
        "coordinate_ids": [item["id"] for item in coordinates],
        "route_ids": [item["id"] for item in routes],
        "note": "静态发现集合；业务到实现的模块映射必须由 verification evidence 确认。",
    }]
    common = {
        "repository_revision": revision,
        "repository_tree_digest": tree_digest,
        "trigger": trigger,
    }
    code = {**_base("code-anatomy", blueprint_sha, task_id, review_range), **common, "modules": modules, "coordinates": coordinates, "routes": routes}
    runtime_doc = {**_base("runtime-build-map", blueprint_sha, task_id, review_range), **common, "entries": runtime}
    api = {**_base("api-integration-map", blueprint_sha, task_id, review_range), **common, "operations": operations}
    test = {**_base("test-acceptance-map", blueprint_sha, task_id, review_range), **common, "acceptances": tests}

    nodes: list[dict[str, Any]] = []
    for identity in scope_ids:
        nodes.append({"id": identity, "kind": "business-scope", "coordinate_state": "discovered", "repository_coordinate": None})
    for item in [*coordinates, *routes, *operations, *tests, *runtime]:
        nodes.append({
            "id": item["id"],
            "kind": item.get("kind", "api-operation" if item in operations else "implementation"),
            "coordinate_state": item.get("evidence_state", "discovered"),
            "repository_coordinate": {"file_path": item.get("file_path"), "symbol": item.get("symbol")},
            "file_sha256": item.get("file_sha256"),
        })
    node_ids = {item["id"] for item in nodes}
    edges: list[dict[str, Any]] = []
    for importer, text in sorted(texts.items()):
        sources = symbols_by_file.get(importer, [])
        for imported in IMPORT_RE.findall(text):
            target_file = _resolve_module(root, importer, imported)
            if not target_file:
                continue
            targets = symbols_by_file.get(target_file, [])
            for source in sources:
                for target in targets:
                    edge_id = stable_id("EDGE", source["id"], "imports", target["id"])
                    edges.append({
                        "id": edge_id,
                        "source_id": source["id"],
                        "relation": "imports",
                        "target_id": target["id"],
                        "evidence_state": "transitive-candidate",
                    })
    graph = {
        **_base("traceability-impact-graph", blueprint_sha, task_id, review_range),
        **common,
        "nodes": sorted((item for item in nodes if item["id"] in node_ids), key=lambda item: item["id"]),
        "edges": sorted({item["id"]: item for item in edges}.values(), key=lambda item: item["id"]),
    }
    drift = {
        **_base("drift-register", blueprint_sha, task_id, review_range),
        **common,
        "items": sorted({item["id"]: item for item in drift_items}.values(), key=lambda item: item["id"]),
    }
    previous_retirements = (previous or {}).get("06_drift-register.yaml", {}).get("retirements")
    if isinstance(previous_retirements, list) and previous_retirements:
        # The retirement ledger is append-only history; a rescan carries it as-is.
        drift["retirements"] = deepcopy(previous_retirements)
    documents = {
        "01_code-anatomy.yaml": code,
        "02_runtime-build-map.yaml": runtime_doc,
        "03_api-integration-map.yaml": api,
        "04_test-acceptance-map.yaml": test,
        "05_traceability-impact-graph.yaml": graph,
        "06_drift-register.yaml": drift,
    }
    sidecar_digest = compute_sidecar_digest(documents)
    snapshot = {
        **_base("frontend-verification-snapshot", blueprint_sha, task_id, review_range),
        "repository_revision": revision,
        "repository_tree_digest": tree_digest,
        "source_digest": sidecar_digest,
        "evidence_state": "discovered",
        "verified_at": None,
        "trigger": trigger,
        "counts": derive_snapshot_counts(documents),
    }
    return {"00_verification-snapshot.yaml": snapshot, **documents}, {
        "repository_revision": revision,
        "repository_tree_digest": tree_digest,
        "counts": snapshot["counts"],
    }


def derive_snapshot_counts(documents: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Snapshot ``counts`` derived from the sidecars (P3-6, PM-OUT-05): one rule for scan,
    reconcile and every consumer that re-checks a persisted snapshot."""

    def size(name: str, key: str) -> int:
        value = (documents.get(name) or {}).get(key)
        return len(value) if isinstance(value, list) else 0

    return {
        "code": size("01_code-anatomy.yaml", "coordinates"),
        "routes": size("01_code-anatomy.yaml", "routes"),
        "api": size("03_api-integration-map.yaml", "operations"),
        "tests": size("04_test-acceptance-map.yaml", "acceptances"),
        "runtime": size("02_runtime-build-map.yaml", "entries"),
    }


def compute_sidecar_digest(documents: dict[str, dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for name in SIDECAR_NAMES:
        if name not in documents:
            raise ScanError(f"缺少 sidecar：{name}")
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(canonical_bytes(documents[name]))
        digest.update(b"\0")
    return digest.hexdigest()


def load_sidecars(root: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for name in ("00_verification-snapshot.yaml", *SIDECAR_NAMES):
        path = root / VERIFIED_ROOT / name
        if not path.is_file():
            raise ScanError(f"缺少 verified sidecar：{path.relative_to(root).as_posix()}")
        result[name] = load_object(path)
    return result


def _restore_backups(backups: dict[Path, Path]) -> list[str]:
    """Restore every backup, keeping on disk the ones that could not be restored.

    A backup that fails to move back is the only remaining copy of the prior
    bytes, so it is dropped from *backups* to take it out of the caller's
    cleanup set.  Returns one description per stranded original.
    """

    stranded: list[str] = []
    for target, backup in list(backups.items()):
        if not backup.exists():
            continue
        try:
            os.replace(backup, target)
        except OSError as restore_error:
            backups.pop(target, None)
            stranded.append(f"{target.absolute()} <- {backup.absolute()} ({restore_error})")
    return stranded


def _stranded_message(stranded: list[str]) -> str:
    return (
        "回滚失败：原件未能移回，但字节完好保存在下列备份路径，请手工移回后再重试"
        "（the prior bytes survive at the listed backup paths; restore it manually "
        "before retrying, and do not delete them）: " + "; ".join(stranded)
    )


def atomic_write_set(root: Path, documents: dict[str, dict[str, Any]], confirm: bool) -> tuple[str, list[str]]:
    targets: dict[Path, bytes] = {}
    rel_by_path: dict[Path, str] = {}
    for name, document in documents.items():
        target, relative = resolve_output_path(
            root, f"{VERIFIED_ROOT}/{name}", allowed_roots=(VERIFIED_ROOT,)
        )
        targets[target] = canonical_bytes(document)
        rel_by_path[target] = relative
    changed = [path for path, payload in targets.items() if not path.exists() or path.read_bytes() != payload]
    if not changed:
        return "already_current", []
    if not confirm:
        return "would_change", sorted(rel_by_path[path] for path in changed)

    stages: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    replaced: list[Path] = []
    try:
        for target in changed:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, raw = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
            stage = Path(raw)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(targets[target])
                stream.flush()
                os.fsync(stream.fileno())
            load_object(stage)
            stages[target] = stage
        for target in sorted(changed, key=lambda item: item.as_posix()):
            if target.exists():
                descriptor, raw = tempfile.mkstemp(
                    prefix=f".{target.name}.", suffix=".backup", dir=target.parent
                )
                os.close(descriptor)
                backup = Path(raw)
                backup.unlink()
                os.replace(target, backup)
                backups[target] = backup
            os.replace(stages[target], target)
            replaced.append(target)
        return "changed", sorted(rel_by_path[path] for path in changed)
    except Exception as exc:
        for target in reversed(replaced):
            target.unlink(missing_ok=True)
        stranded = _restore_backups(backups)
        if stranded:
            raise ScanError(_stranded_message(stranded)) from exc
        raise
    finally:
        for stage in stages.values():
            stage.unlink(missing_ok=True)
        for backup in backups.values():
            backup.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--blueprint-baseline", type=Path)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--review-range", required=True)
    parser.add_argument("--repository-revision")
    parser.add_argument("--trigger", choices=("first-development", "maintenance", "adoption"), default="maintenance")
    parser.add_argument("--max-files", type=int, default=2000)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        if not root.is_dir():
            raise ScanError(f"项目根不存在：{root}")
        baseline_path = args.blueprint_baseline.resolve() if args.blueprint_baseline else root / "outputs/frontend/00_input/blueprint-baseline.yaml"
        snapshot_path = root / VERIFIED_ROOT / "00_verification-snapshot.yaml"
        previous = load_sidecars(root) if snapshot_path.is_file() else None
        documents, repository = scan_repository(
            root, load_object(baseline_path), args.task_id, args.review_range, args.trigger,
            args.repository_revision, args.max_files, previous,
        )
        if snapshot_path.is_file():
            current = load_object(snapshot_path)
            if (
                current.get("evidence_state") == "verified"
                and current.get("task_id") == args.task_id
                and current.get("review_range") == args.review_range
                and current.get("repository_revision") == repository["repository_revision"]
                and current.get("repository_tree_digest") == repository["repository_tree_digest"]
            ):
                current_documents = load_sidecars(root)
                if current.get("source_digest") == compute_sidecar_digest({name: current_documents[name] for name in SIDECAR_NAMES}):
                    print(json.dumps({
                        "ok": True, "decision": "already_current", "dry_run": not args.confirm,
                        "changed_outputs": [], **repository,
                    }, ensure_ascii=False, indent=2, sort_keys=True))
                    return 0
        decision, changed_outputs = atomic_write_set(root, documents, args.confirm)
        print(json.dumps({
            "ok": True, "decision": decision, "dry_run": not args.confirm,
            "changed_outputs": changed_outputs, **repository,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ScanError, OutputPathError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
