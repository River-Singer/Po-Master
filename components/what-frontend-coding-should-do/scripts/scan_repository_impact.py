#!/usr/bin/env python3
"""扫描前端仓库符号、合并显式映射证据并提供双向影响查询。

默认只输出计划，不写文件。``--confirm`` 原子写入 repository impact graph。
静态发现只得到 DISCOVERED；只有与文件 hash 一致的显式 verification 才提升为 VERIFIED。
"""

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
import sys
import tempfile
from collections import deque
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

from output_path_policy import OutputPathError, resolve_output_path


EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".mts", ".cjs", ".cts"}
IGNORED_PARTS = {".git", ".agents", ".trellis", "node_modules", "dist", "build", "coverage", "outputs"}
KINDS = {"component", "hook", "store", "action", "selector", "API operation", "schema/type", "utility", "route", "test"}
RELATIONS = {"renders", "imports", "invokes", "reads", "writes", "guards", "transforms", "verified_by"}
STATES = {"planned", "discovered", "verified", "stale", "missing"}
EVIDENCE_STATES = {"direct-verified", "transitive-candidate", "unknown"}
EXPORT_RE = re.compile(r"^\s*export\s+(?:default\s+)?(?:async\s+)?(function|class|const|let|var)\s+([A-Za-z_$][\w$]*)", re.MULTILINE)
TYPE_RE = re.compile(r"^\s*export\s+(?:declare\s+)?(interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.MULTILINE)
TEST_RE = re.compile(r"\b(?:it|test)\s*\(\s*(['\"])(?P<name>[^'\"\r\n]+)\1")
ROUTE_RE = re.compile(r"<Route\b[^>]*\bpath\s*=\s*(['\"])(?P<path>[^'\"]+)\1", re.MULTILINE)
IMPORT_RE = re.compile(r"^\s*import\s+(?P<clause>.+?)\s+from\s+(['\"])(?P<source>[^'\"]+)\2", re.MULTILINE)


class ImpactError(ValueError):
    """表示仓库证据或影响图输入不可信。"""


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ImpactError(f"无法读取 JSON-compatible YAML {path}：{exc}") from exc
    if not isinstance(value, dict):
        raise ImpactError(f"文档根节点必须是对象：{path}")
    return value


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stable_hash(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:20].upper()


def node_id(path: str, symbol: str, kind: str) -> str:
    """Create a semantic ID; path is intentionally not part of the primary identity."""
    return f"CODE-{stable_hash(kind, symbol)}"


def edge_id(source: str, relation: str, target: str) -> str:
    return f"EDGE-{stable_hash(source, relation, target)}"


def line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def classify(name: str, declaration: str) -> str:
    lowered = name.lower()
    if name.startswith("use") and len(name) > 3 and name[3].isupper():
        return "hook"
    if lowered.startswith("select") or lowered.endswith("selector"):
        return "selector"
    if lowered.endswith("action") or lowered.startswith(("set", "reset", "toggle")):
        return "action"
    if lowered.endswith("store") or "store" in lowered:
        return "store"
    if lowered.startswith(("fetch", "request", "load", "create", "update", "delete", "save")) or lowered.endswith(("api", "request")):
        return "API operation"
    if name[:1].isupper() and declaration in {"function", "class", "const"}:
        return "component"
    return "utility"


def iter_source_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().lower()):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            continue
        relative = path.relative_to(root)
        if any(part in IGNORED_PARTS for part in relative.parts):
            continue
        yield path


def symbol_record(root: Path, path: Path, symbol: str, kind: str, start: int, end: int, sha256: str) -> dict[str, Any]:
    relative = path.relative_to(root).as_posix()
    return {
        "id": node_id(relative, symbol, kind),
        "kind": kind,
        "coordinate_state": "discovered",
        "repository_coordinate": {"file_path": relative, "symbol": symbol},
        "verification_snapshot": {
            "file_sha256": sha256,
            "line_start": start,
            "line_end": end,
            "commit": None,
            "blob_hash": None,
        },
        "evidence_refs": [{"type": "static-discovery", "file_sha256": sha256}],
    }


def discover(root: Path) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    texts: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for path in iter_source_files(root):
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        relative = path.relative_to(root).as_posix()
        sha256 = hashlib.sha256(raw).hexdigest()
        texts[relative] = text
        hashes[relative] = sha256
        for match in EXPORT_RE.finditer(text):
            declaration, symbol = match.groups()
            kind = classify(symbol, declaration)
            line = line_number(text, match.start())
            nodes[(relative, symbol)] = symbol_record(root, path, symbol, kind, line, line, sha256)
        for match in TYPE_RE.finditer(text):
            symbol = match.group(2)
            line = line_number(text, match.start())
            nodes[(relative, symbol)] = symbol_record(root, path, symbol, "schema/type", line, line, sha256)
        if path.name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx", ".test.js", ".spec.js")):
            for match in TEST_RE.finditer(text):
                symbol = f"test:{match.group('name')}"
                line = line_number(text, match.start())
                nodes[(relative, symbol)] = symbol_record(root, path, symbol, "test", line, line, sha256)
        for match in ROUTE_RE.finditer(text):
            symbol = f"route:{match.group('path')}"
            line = line_number(text, match.start())
            nodes[(relative, symbol)] = symbol_record(root, path, symbol, "route", line, line, sha256)
    return sorted(nodes.values(), key=lambda item: item["id"]), texts, hashes


def verification_index(document: dict[str, Any] | None) -> dict[tuple[str, str], dict[str, Any]]:
    if document is None:
        return {}
    records = document.get("verifications")
    if not isinstance(records, list):
        raise ImpactError("verification.verifications 必须是列表")
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for index, item in enumerate(records):
        if not isinstance(item, dict):
            raise ImpactError(f"verifications[{index}] 必须是对象")
        path = item.get("file_path")
        symbol = item.get("symbol")
        sha256 = item.get("file_sha256")
        evidence_ids = item.get("evidence_ids")
        if not all(isinstance(value, str) and value for value in (path, symbol, sha256)):
            raise ImpactError(f"verifications[{index}] 缺少 file_path/symbol/file_sha256")
        if not isinstance(evidence_ids, list) or not evidence_ids or not all(isinstance(value, str) and value for value in evidence_ids):
            raise ImpactError(f"verifications[{index}].evidence_ids 必须是非空字符串列表")
        key = (path.replace("\\", "/"), symbol)
        if key in result:
            raise ImpactError(f"verification 坐标重复：{key[0]}::{key[1]}")
        result[key] = deepcopy(item)
    return result


def apply_verifications(nodes: list[dict[str, Any]], verification: dict[str, Any] | None) -> list[dict[str, Any]]:
    index = verification_index(verification)
    coordinates = {(node["repository_coordinate"]["file_path"], node["repository_coordinate"]["symbol"]): node for node in nodes}
    unknown = sorted(set(index) - set(coordinates))
    if unknown:
        raise ImpactError("verification 引用未发现符号：" + ", ".join(f"{path}::{symbol}" for path, symbol in unknown))
    for coordinate, evidence in index.items():
        node = coordinates[coordinate]
        actual = node["verification_snapshot"]["file_sha256"]
        if evidence["file_sha256"] != actual:
            raise ImpactError(f"verification 文件 hash 失效：{coordinate[0]}::{coordinate[1]}")
        explicit_id = evidence.get("stable_code_id")
        if explicit_id:
            if not isinstance(explicit_id, str) or not explicit_id.startswith("CODE-"):
                raise ImpactError(f"verification stable_code_id 无效：{explicit_id!r}")
            node["id"] = explicit_id
        node["coordinate_state"] = "verified"
        node["evidence_refs"].append({"type": "verification", "ids": sorted(evidence["evidence_ids"]), "file_sha256": actual})
    return nodes


def resolve_module(root: Path, importer: str, source: str) -> str | None:
    if not source.startswith("."):
        return None
    base = (root / importer).parent / source
    candidates = [base] if base.suffix else [Path(str(base) + suffix) for suffix in sorted(EXTENSIONS)]
    candidates += [base / f"index{suffix}" for suffix in sorted(EXTENSIONS)]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
    return None


def imported_names(clause: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    clause = clause.strip()
    if clause.startswith("{") and "}" in clause:
        for raw in clause[1:clause.index("}")].split(","):
            parts = [part.strip() for part in raw.strip().split(" as ")]
            if parts and parts[0]:
                result.append((parts[0], parts[-1]))
    elif clause.startswith("*"):
        return []
    else:
        name = clause.split(",", 1)[0].strip()
        if name:
            result.append(("default", name))
    return result


def import_edges(root: Path, nodes: list[dict[str, Any]], texts: dict[str, str]) -> list[dict[str, Any]]:
    by_coordinate = {(item["repository_coordinate"]["file_path"], item["repository_coordinate"]["symbol"]): item for item in nodes}
    by_file: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        by_file.setdefault(node["repository_coordinate"]["file_path"], []).append(node)
    edges: dict[str, dict[str, Any]] = {}
    for importer, text in sorted(texts.items()):
        for match in IMPORT_RE.finditer(text):
            target_file = resolve_module(root, importer, match.group("source"))
            if not target_file:
                continue
            for exported, _local in imported_names(match.group("clause")):
                targets = by_file.get(target_file, []) if exported == "default" else [by_coordinate.get((target_file, exported))]
                targets = [item for item in targets if item]
                if exported == "default" and len(targets) != 1:
                    continue
                for source_node in by_file.get(importer, []):
                    for target_node in targets:
                        edge = {
                            "id": edge_id(source_node["id"], "imports", target_node["id"]),
                            "source_id": source_node["id"],
                            "relation": "imports",
                            "target_id": target_node["id"],
                            "evidence_state": "transitive-candidate",
                            "evidence_refs": [{"type": "static-import", "importer": importer, "target": target_file}],
                        }
                        edges[edge["id"]] = edge
    return sorted(edges.values(), key=lambda item: item["id"])


def normalize_seed(seed: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if seed is None:
        return [], []
    nodes = seed.get("nodes")
    edges = seed.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ImpactError("seed trace graph 必须包含 nodes/edges 列表")
    result_nodes: list[dict[str, Any]] = []
    for item in nodes:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ImpactError("seed node 必须含 id")
        candidate = deepcopy(item)
        state = str(candidate.get("coordinate_state", "planned")).lower()
        if state not in STATES:
                raise ImpactError(f"seed node coordinate_state 无效：{state}")
        candidate["coordinate_state"] = state
        result_nodes.append(candidate)
    result_edges: list[dict[str, Any]] = []
    for item in edges:
        if not isinstance(item, dict) or item.get("relation") not in RELATIONS:
            raise ImpactError("seed edge relation 无效")
        candidate = deepcopy(item)
        evidence = candidate.get("evidence_state", "unknown")
        if evidence not in EVIDENCE_STATES:
            raise ImpactError(f"seed edge evidence_state 无效：{evidence}")
        result_edges.append(candidate)
    return result_nodes, result_edges


def mapping_edges(mapping: dict[str, Any] | None, nodes: list[dict[str, Any]], hashes: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if mapping is None:
        return [], []
    raw_edges = mapping.get("edges")
    if not isinstance(raw_edges, list):
        raise ImpactError("mapping.edges 必须是列表")
    by_coordinate = {(item["repository_coordinate"]["file_path"], item["repository_coordinate"]["symbol"]): item for item in nodes if item.get("repository_coordinate")}
    extra_nodes: dict[str, dict[str, Any]] = {}
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_edges):
        if not isinstance(raw, dict) or raw.get("relation") not in RELATIONS:
            raise ImpactError(f"mapping.edges[{index}].relation 无效")
        source_id = raw.get("source_id")
        coordinate = raw.get("target_coordinate")
        if not isinstance(source_id, str) or not source_id or not isinstance(coordinate, dict):
            raise ImpactError(f"mapping.edges[{index}] 缺少 source_id/target_coordinate")
        path = str(coordinate.get("file_path", "")).replace("\\", "/")
        symbol = coordinate.get("symbol")
        if not path or not isinstance(symbol, str) or not symbol or Path(path).is_absolute() or ".." in Path(path).parts:
            raise ImpactError(f"mapping.edges[{index}].target_coordinate 必须是安全的仓库相对路径与非空符号")
        target = by_coordinate.get((path, symbol))
        explicit_id = coordinate.get("stable_code_id")
        if explicit_id is not None:
            if not isinstance(explicit_id, str) or not explicit_id.startswith("CODE-"):
                raise ImpactError(f"mapping.edges[{index}].stable_code_id 无效")
            if target is not None:
                target["id"] = explicit_id
        evidence_state = raw.get("evidence_state", "unknown")
        if evidence_state not in EVIDENCE_STATES:
            raise ImpactError(f"mapping.edges[{index}].evidence_state 无效")
        if target is None:
            if evidence_state == "direct-verified":
                raise ImpactError(f"direct-verified 映射目标不存在：{path}::{symbol}")
            explicit_id = coordinate.get("stable_code_id")
            target_id = explicit_id if isinstance(explicit_id, str) and explicit_id.startswith("CODE-") else f"MISSING-{stable_hash(path, str(symbol))}"
            extra_nodes[target_id] = {
                "id": target_id,
                "kind": "unknown-code-coordinate",
                "coordinate_state": "missing",
                "repository_coordinate": {"file_path": path, "symbol": symbol},
                "evidence_refs": [{"type": "declared-mapping", "status": "unresolved"}],
            }
        else:
            target_id = target["id"]
        if evidence_state == "direct-verified":
            expected = raw.get("evidence", {}).get("file_sha256") if isinstance(raw.get("evidence"), dict) else None
            if not expected or hashes.get(path) != expected:
                raise ImpactError(f"direct-verified 映射缺少匹配 file_sha256：{path}::{symbol}")
            if target and target["coordinate_state"] != "verified":
                raise ImpactError(f"direct-verified 映射目标尚未 VERIFIED：{path}::{symbol}")
        result.append({
            "id": edge_id(source_id, raw["relation"], target_id),
            "source_id": source_id,
            "relation": raw["relation"],
            "target_id": target_id,
            "evidence_state": evidence_state,
            "evidence_refs": deepcopy(raw.get("evidence_refs", [])),
        })
    return sorted(extra_nodes.values(), key=lambda item: item["id"]), sorted(result, key=lambda item: item["id"])


def _semantic_key(node: dict[str, Any]) -> tuple[str, str] | None:
    coordinate = node.get("repository_coordinate")
    if not isinstance(coordinate, dict) or not coordinate.get("symbol"):
        return None
    return str(node.get("kind", "unknown")), str(coordinate["symbol"])


def _reconcile_nodes(seed_nodes: list[dict[str, Any]], discovered: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preserve stable IDs and business nodes while updating repository evidence."""
    code_seed = [item for item in seed_nodes if isinstance(item.get("repository_coordinate"), dict)]
    business = [deepcopy(item) for item in seed_nodes if not isinstance(item.get("repository_coordinate"), dict)]
    exact = {
        (item["repository_coordinate"].get("file_path"), item["repository_coordinate"].get("symbol")): item
        for item in code_seed
    }
    by_semantic: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in code_seed:
        key = _semantic_key(item)
        if key:
            by_semantic.setdefault(key, []).append(item)
    discovered_counts: dict[tuple[str, str], int] = {}
    for item in discovered:
        key = _semantic_key(item)
        if key:
            discovered_counts[key] = discovered_counts.get(key, 0) + 1

    consumed: set[str] = set()
    used_ids = {str(item.get("id")) for item in seed_nodes}
    reconciled: list[dict[str, Any]] = []
    for item in discovered:
        coordinate = item["repository_coordinate"]
        previous = exact.get((coordinate.get("file_path"), coordinate.get("symbol")))
        key = _semantic_key(item)
        if previous is None and key and discovered_counts.get(key) == 1 and len(by_semantic.get(key, [])) == 1:
            previous = by_semantic[key][0]
        candidate = deepcopy(previous) if previous else {}
        old_coordinate = deepcopy(candidate.get("repository_coordinate"))
        candidate.update(deepcopy(item))
        if previous:
            candidate["id"] = previous["id"]
            consumed.add(previous["id"])
        elif candidate["id"] in used_ids:
            candidate["id"] = f"CODE-{stable_hash(str(item.get('kind')), str(coordinate.get('symbol')), str(coordinate.get('file_path')))}"
        used_ids.add(candidate["id"])
        history = list(previous.get("coordinate_history", [])) if previous else []
        if old_coordinate and old_coordinate != coordinate:
            if old_coordinate not in history:
                history.append(old_coordinate)
            candidate["moved_from"] = sorted({*previous.get("moved_from", []), str(old_coordinate.get("file_path"))})
        candidate["coordinate_history"] = history
        reconciled.append(candidate)

    for item in code_seed:
        if item["id"] in consumed:
            continue
        candidate = deepcopy(item)
        if candidate.get("coordinate_state") in {"discovered", "verified"}:
            candidate["coordinate_state"] = "missing"
        reconciled.append(candidate)
    return sorted([*business, *reconciled], key=lambda item: item["id"])


def build_graph(root: Path, *, seed: dict[str, Any] | None = None, mapping: dict[str, Any] | None = None, verification: dict[str, Any] | None = None) -> dict[str, Any]:
    discovered, texts, hashes = discover(root)
    seed_nodes, seed_edges = normalize_seed(seed)
    discovered = _reconcile_nodes(seed_nodes, discovered)
    discovered_code = [item for item in discovered if isinstance(item.get("repository_coordinate"), dict) and item.get("coordinate_state") != "missing"]
    discovered_code = apply_verifications(discovered_code, verification)
    preserved = [item for item in discovered if item not in discovered_code]
    all_nodes = [*preserved, *discovered_code]
    missing_nodes, mapped_edges = mapping_edges(mapping, discovered_code, hashes)
    nodes = {item["id"]: item for item in [*all_nodes, *missing_nodes]}
    for edge in mapped_edges:
        if edge["source_id"] not in nodes:
            nodes[edge["source_id"]] = {"id": edge["source_id"], "kind": "business-semantic", "coordinate_state": "planned", "repository_coordinate": None, "evidence_refs": [{"type": "mapping-source"}]}
    edges: dict[str, dict[str, Any]] = {}
    for item in [*seed_edges, *import_edges(root, discovered_code, texts), *mapped_edges]:
        candidate = deepcopy(item)
        candidate["id"] = candidate.get("id") or edge_id(candidate["source_id"], candidate["relation"], candidate["target_id"])
        edges[candidate["id"]] = candidate
    result = deepcopy(seed) if seed else {}
    result.update({
        "schema_version": 2,
        "document_type": "traceability-impact-graph",
        "blueprint_sha256": seed.get("blueprint_sha256") if seed else None,
        "repository_root": ".",
        "coordinate_policy": {
            "primary": ["file_path", "symbol"],
            "line_snapshot_requires": ["commit", "blob_hash", "file_sha256"],
            "allowed_states": sorted(STATES),
            "allowed_kinds": sorted(KINDS),
            "allowed_relations": sorted(RELATIONS),
        },
        "nodes": sorted(nodes.values(), key=lambda item: item["id"]),
        "edges": sorted(edges.values(), key=lambda item: item["id"]),
    })
    return result


def impact_query(graph: dict[str, Any], query_id: str) -> dict[str, Any]:
    nodes = {item["id"]: item for item in graph.get("nodes", [])}
    if query_id not in nodes:
        raise ImpactError(f"查询 ID 不存在：{query_id}")
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for edge in graph.get("edges", []):
        adjacency.setdefault(edge["source_id"], []).append(("downstream", edge))
        adjacency.setdefault(edge["target_id"], []).append(("upstream", edge))
    rank = {"direct-verified": 0, "transitive-candidate": 1, "unknown": 2}
    queue: deque[tuple[str, list[str], int, str]] = deque([(query_id, [query_id], -1, "self")])
    seen = {(query_id, "self")}
    impacts: list[dict[str, Any]] = []
    while queue:
        current, path, worst, initial_direction = queue.popleft()
        for direction, edge in sorted(adjacency.get(current, []), key=lambda pair: (pair[0], pair[1].get("id", ""))):
            target = edge["target_id"] if direction == "downstream" else edge["source_id"]
            path_direction = direction if initial_direction == "self" else initial_direction
            key = (target, path_direction)
            if key in seen or len(path) >= 12:
                continue
            seen.add(key)
            evidence_rank = max(worst, rank.get(edge.get("evidence_state", "unknown"), 2))
            evidence = ("direct-verified", "transitive-candidate", "unknown")[evidence_rank]
            impacts.append({"id": target, "direction": path_direction, "evidence_state": evidence, "path": [*path, target], "kind": nodes.get(target, {}).get("kind", "unknown")})
            queue.append((target, [*path, target], evidence_rank, path_direction))
    return {
        "query_id": query_id,
        "query_kind": nodes[query_id].get("kind"),
        "upstream": sorted((item for item in impacts if item["direction"] == "upstream"), key=lambda item: (item["evidence_state"], item["id"])),
        "downstream": sorted((item for item in impacts if item["direction"] == "downstream"), key=lambda item: (item["evidence_state"], item["id"])),
    }


def atomic_write(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    stage = Path(raw)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        load_object(stage)
        os.replace(stage, target)
    finally:
        stage.unlink(missing_ok=True)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--seed-graph", type=Path)
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--verification", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--query-id")
    parser.add_argument("--query-coordinate", help="使用 file/path::symbol 查询")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    try:
        root = args.project_root.resolve()
        target, target_rel = resolve_output_path(
            root,
            args.output or "outputs/frontend/10_working/06_traceability-impact-graph.yaml",
            allowed_roots=("outputs/frontend/10_working/06_traceability-impact-graph.yaml",),
        )
        default_seed = target if target.is_file() else None
        graph = build_graph(
            root,
            seed=load_object(args.seed_graph.resolve()) if args.seed_graph else (load_object(default_seed) if default_seed else None),
            mapping=load_object(args.mapping.resolve()) if args.mapping else None,
            verification=load_object(args.verification.resolve()) if args.verification else None,
        )
        query_id = args.query_id
        if args.query_coordinate:
            if "::" not in args.query_coordinate:
                raise ImpactError("--query-coordinate 必须是 file/path::symbol")
            path, symbol = args.query_coordinate.split("::", 1)
            matches = [item["id"] for item in graph["nodes"] if item.get("repository_coordinate") == {"file_path": path.replace("\\", "/"), "symbol": symbol}]
            if len(matches) != 1:
                raise ImpactError(f"查询坐标无法唯一定位：{args.query_coordinate}")
            query_id = matches[0]
        query = impact_query(graph, query_id) if query_id else None
        payload = (json.dumps(graph, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        if args.confirm and not graph.get("blueprint_sha256"):
            raise ImpactError("写入标准 trace graph 前必须有含 blueprint_sha256 的权威 seed")
        current = target.read_bytes() if target.exists() else None
        changed = current != payload
        if args.confirm and changed:
            atomic_write(target, payload)
        report = {
            "ok": True,
            "dry_run": not args.confirm,
            "changed": changed,
            "output": target_rel,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "counts": {
                "nodes": len(graph["nodes"]),
                "edges": len(graph["edges"]),
                "verified": sum(item.get("coordinate_state") == "verified" for item in graph["nodes"]),
                "missing": sum(item.get("coordinate_state") == "missing" for item in graph["nodes"]),
            },
            "query": query,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ImpactError, OutputPathError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
