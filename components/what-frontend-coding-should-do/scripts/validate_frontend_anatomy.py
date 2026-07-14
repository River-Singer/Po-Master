#!/usr/bin/env python3
"""Validate frontend anatomy sidecars and their generated manual.

The .yaml files intentionally use the JSON-compatible subset so this tool has
no dependency beyond the Python standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


REQUIRED_FILES = (
    "index.yaml",
    "sources.yaml",
    "product.yaml",
    "roles.yaml",
    "journeys.yaml",
    "runtime.yaml",
    "route-map.yaml",
    "code-map.yaml",
    "api-map.yaml",
    "test-map.yaml",
    "features/index.yaml",
    "narratives/product-overview.md",
    "latest-verification.yaml",
)
ALLOWED_STATUS = {"current", "intended", "gap", "conflict", "deprecated"}
ALLOWED_CONFIDENCE = {"verified", "confirmed", "inferred", "unverified"}
ENTITY_COLLECTIONS = {
    "roles.yaml": ("roles",),
    "journeys.yaml": ("journeys",),
    "route-map.yaml": ("routes",),
    "code-map.yaml": ("entries",),
    "api-map.yaml": ("operations", "external_dependencies"),
    "test-map.yaml": ("tests",),
}
ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T[^\s]+)?$")
ABSOLUTE_PATH_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]"),
    re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[^\s`\"']+"),
)
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_-]?key|client[_-]?secret|password|access[_-]?token|refresh[_-]?token)"
        r"\s*[:=]\s*[\"']?(?!TODO_CONFIRM|null|<)[A-Za-z0-9._~+/=-]{16,}",
        re.IGNORECASE,
    ),
)
NORMATIVE_PATTERNS = (
    re.compile(r"\bMUST(?: NOT)?\b|\bSHOULD(?: NOT)?\b"),
    re.compile(r"目录规范|命名规范|最佳实践|所有组件必须|统一放在"),
)
BODY_MARKER = "<!-- BODY -->\n"


def _json_load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: not valid UTF-8: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path}: YAML must use the JSON-compatible subset: {exc.msg} "
            f"at line {exc.lineno}, column {exc.colno}"
        ) from exc


def _iter_source_files(source_root: Path) -> list[Path]:
    return sorted(
        (p for p in source_root.rglob("*") if p.is_file() and p.suffix.lower() in {".yaml", ".md"}),
        key=lambda p: p.relative_to(source_root).as_posix(),
    )


def compute_source_digest(source_root: Path) -> str:
    digest = hashlib.sha256()
    for path in _iter_source_files(source_root):
        rel = path.relative_to(source_root).as_posix().encode("utf-8")
        raw = path.read_bytes()
        digest.update(rel)
        digest.update(b"\0")
        digest.update(hashlib.sha256(raw).hexdigest().encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def load_anatomy(source_root: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for path in _iter_source_files(source_root):
        rel = path.relative_to(source_root).as_posix()
        loaded[rel] = path.read_text(encoding="utf-8") if path.suffix == ".md" else _json_load(path)
    return loaded


def _is_safe_relative(value: str) -> bool:
    if not value or "\\" in value:
        return False
    pure = PurePosixPath(value)
    return not pure.is_absolute() and ".." not in pure.parts


def _walk_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _walk_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_strings(child)


def _validate_entity(
    entity: Any,
    location: str,
    source_ids: set[str],
    declarations: dict[str, str],
    issues: list[str],
) -> None:
    if not isinstance(entity, dict):
        issues.append(f"{location}: entity must be an object")
        return
    entity_id = entity.get("id")
    if not isinstance(entity_id, str) or not ID_RE.fullmatch(entity_id):
        issues.append(f"{location}: invalid or missing stable id")
    elif entity_id in declarations:
        issues.append(f"{location}: duplicate id {entity_id}; first declared at {declarations[entity_id]}")
    else:
        declarations[entity_id] = location

    status = entity.get("status")
    confidence = entity.get("confidence")
    sources = entity.get("sources")
    verified_at = entity.get("last_verified_at")
    if status not in ALLOWED_STATUS:
        issues.append(f"{location}: status must be one of {sorted(ALLOWED_STATUS)}")
    if confidence not in ALLOWED_CONFIDENCE:
        issues.append(f"{location}: confidence must be one of {sorted(ALLOWED_CONFIDENCE)}")
    if not isinstance(sources, list) or not sources:
        issues.append(f"{location}: sources must be a non-empty list")
    else:
        for source_id in sources:
            if source_id not in source_ids:
                issues.append(f"{location}: unknown source id {source_id!r}")
    if verified_at is not None and (not isinstance(verified_at, str) or not DATE_RE.match(verified_at)):
        issues.append(f"{location}: last_verified_at must be null or ISO-like date/time")
    if confidence == "verified" and verified_at is None:
        issues.append(f"{location}: verified confidence requires last_verified_at")
    if status in {"gap", "conflict"} and not entity.get("owner"):
        issues.append(f"{location}: {status} entity requires an owner")
    contract_id = entity.get("contract_id")
    if contract_id is not None and (
        not isinstance(contract_id, str)
        or not ID_RE.fullmatch(contract_id)
        or not contract_id.startswith("CONTRACT-")
    ):
        issues.append(f"{location}: contract_id must use the CONTRACT-* stable ID form")


def _validate_repo_coordinate(
    entity: dict[str, Any], location: str, project_root: Path, issues: list[str]
) -> None:
    value = entity.get("path")
    if not isinstance(value, str) or not _is_safe_relative(value):
        issues.append(f"{location}: path must be a safe repository-relative POSIX path")
        return
    absolute = project_root / Path(*PurePosixPath(value).parts)
    if entity.get("status") == "current" and entity.get("confidence") == "verified":
        if not absolute.is_file():
            issues.append(f"{location}: verified file does not exist: {value}")
            return
        symbol = entity.get("export") or entity.get("symbol")
        if symbol:
            try:
                text = absolute.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                issues.append(f"{location}: cannot inspect {value}: {exc}")
                return
            if str(symbol) not in text:
                issues.append(f"{location}: verified symbol {symbol!r} not found in {value}")


def _validate_refs(
    entity: dict[str, Any], location: str, declared_ids: set[str], issues: list[str]
) -> None:
    for key, value in entity.items():
        if not key.endswith("_ids") or not isinstance(value, list):
            continue
        for reference in value:
            if reference not in declared_ids:
                issues.append(f"{location}: {key} references unknown id {reference!r}")


def validate_source_tree(source_root: Path, project_root: Path) -> list[str]:
    issues: list[str] = []
    if not source_root.is_dir():
        return [f"source root does not exist: {source_root}"]
    for rel in REQUIRED_FILES:
        if not (source_root / Path(*PurePosixPath(rel).parts)).is_file():
            issues.append(f"missing required source file: {rel}")

    loaded: dict[str, Any] = {}
    for path in _iter_source_files(source_root):
        rel = path.relative_to(source_root).as_posix()
        raw_text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in ABSOLUTE_PATH_PATTERNS:
            if pattern.search(raw_text):
                issues.append(f"{rel}: contains an absolute machine path")
                break
        for pattern in SECRET_PATTERNS:
            if pattern.search(raw_text):
                issues.append(f"{rel}: contains a likely credential or secret")
                break
        if path.suffix == ".md":
            for pattern in NORMATIVE_PATTERNS:
                if pattern.search(raw_text):
                    issues.append(f"{rel}: contains normative engineering language")
                    break
            loaded[rel] = raw_text
        else:
            try:
                loaded[rel] = _json_load(path)
            except ValueError as exc:
                issues.append(str(exc))

    sources_doc = loaded.get("sources.yaml", {})
    sources = sources_doc.get("sources", []) if isinstance(sources_doc, dict) else []
    source_ids: set[str] = set()
    if not isinstance(sources, list) or not sources:
        issues.append("sources.yaml: sources must be a non-empty list")
    else:
        for index, source in enumerate(sources):
            location = f"sources.yaml:sources[{index}]"
            if not isinstance(source, dict) or not isinstance(source.get("id"), str):
                issues.append(f"{location}: source must have an id")
                continue
            source_id = source["id"]
            if not ID_RE.fullmatch(source_id):
                issues.append(f"{location}: invalid source id {source_id!r}")
            if source_id in source_ids:
                issues.append(f"{location}: duplicate source id {source_id}")
            source_ids.add(source_id)
            if source.get("authority") not in {"authoritative", "approved-input", "observed", "inferred"}:
                issues.append(f"{location}: invalid authority")

    declarations: dict[str, str] = {source_id: "sources.yaml" for source_id in source_ids}
    entities: list[tuple[dict[str, Any], str]] = []
    product = loaded.get("product.yaml")
    if isinstance(product, dict):
        _validate_entity(product.get("meta"), "product.yaml:meta", source_ids, declarations, issues)
        for collection in ("terms", "capabilities", "shared_capabilities", "data_flows", "changes", "known_issues"):
            values = product.get(collection, [])
            if not isinstance(values, list):
                issues.append(f"product.yaml:{collection} must be a list")
                continue
            for index, entity in enumerate(values):
                location = f"product.yaml:{collection}[{index}]"
                _validate_entity(entity, location, source_ids, declarations, issues)
                if isinstance(entity, dict):
                    entities.append((entity, location))
    runtime = loaded.get("runtime.yaml")
    if isinstance(runtime, dict):
        _validate_entity(runtime.get("meta"), "runtime.yaml:meta", source_ids, declarations, issues)

    for rel, collections in ENTITY_COLLECTIONS.items():
        document = loaded.get(rel)
        if not isinstance(document, dict):
            continue
        for collection in collections:
            values = document.get(collection, [])
            if not isinstance(values, list):
                issues.append(f"{rel}:{collection} must be a list")
                continue
            for index, entity in enumerate(values):
                location = f"{rel}:{collection}[{index}]"
                _validate_entity(entity, location, source_ids, declarations, issues)
                if isinstance(entity, dict):
                    entities.append((entity, location))

    for rel, document in loaded.items():
        if not rel.startswith("features/") or rel == "features/index.yaml" or not rel.endswith(".yaml"):
            continue
        feature_values = document.get("features") if isinstance(document, dict) else None
        if isinstance(feature_values, list):
            candidates = feature_values
        else:
            candidates = [document]
        for index, feature in enumerate(candidates):
            location = f"{rel}:features[{index}]" if len(candidates) > 1 else rel
            _validate_entity(feature, location, source_ids, declarations, issues)
            if isinstance(feature, dict):
                entities.append((feature, location))

    declared_ids = set(declarations) | source_ids
    for entity, location in entities:
        _validate_refs(entity, location, declared_ids, issues)

    code_doc = loaded.get("code-map.yaml")
    if isinstance(code_doc, dict):
        for index, entity in enumerate(code_doc.get("entries", [])):
            if isinstance(entity, dict):
                _validate_repo_coordinate(entity, f"code-map.yaml:entries[{index}]", project_root, issues)
    test_doc = loaded.get("test-map.yaml")
    if isinstance(test_doc, dict):
        for index, entity in enumerate(test_doc.get("tests", [])):
            if isinstance(entity, dict):
                _validate_repo_coordinate(entity, f"test-map.yaml:tests[{index}]", project_root, issues)
    route_doc = loaded.get("route-map.yaml")
    if isinstance(route_doc, dict):
        for index, route in enumerate(route_doc.get("routes", [])):
            if isinstance(route, dict) and not str(route.get("route", "")).startswith("/"):
                issues.append(f"route-map.yaml:routes[{index}]: route must start with /")

    index_doc = loaded.get("index.yaml")
    if isinstance(index_doc, dict) and index_doc.get("schema_version") != 1:
        issues.append("index.yaml: unsupported schema_version; expected 1")
    return sorted(set(issues))


def validate_generated_bytes(raw: bytes, expected_source_digest: str | None = None) -> list[str]:
    issues: list[str] = []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"generated manual is not UTF-8: {exc}"]
    if "\r" in text:
        issues.append("generated manual must use LF newlines")
    if not text.startswith("<!-- GENERATED BY PoMaster what-frontend-coding-should-do; DO NOT EDIT -->\n"):
        issues.append("generated manual is missing the protected generated header")
    source_match = re.search(r"^<!-- Source-Digest: ([0-9a-f]{64}) -->$", text, re.MULTILINE)
    body_match = re.search(r"^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", text, re.MULTILINE)
    if not source_match:
        issues.append("generated manual is missing Source-Digest")
    elif expected_source_digest and source_match.group(1) != expected_source_digest:
        issues.append("generated manual is stale relative to current sidecars")
    if BODY_MARKER not in text:
        issues.append("generated manual is missing body marker")
    elif not body_match:
        issues.append("generated manual is missing Body-SHA256")
    else:
        body = text.split(BODY_MARKER, 1)[1].encode("utf-8")
        actual = hashlib.sha256(body).hexdigest()
        if body_match.group(1) != actual:
            issues.append("generated manual body was edited directly or corrupted")
    for number in range(14):
        if f"## {number}." not in text:
            issues.append(f"generated manual is missing chapter {number}")
    for pattern in ABSOLUTE_PATH_PATTERNS:
        if pattern.search(text):
            issues.append("generated manual contains an absolute machine path")
            break
    for pattern in SECRET_PATTERNS:
        if pattern.search(text):
            issues.append("generated manual contains a likely credential or secret")
            break
    for pattern in NORMATIVE_PATTERNS:
        if pattern.search(text):
            issues.append("generated manual contains normative engineering language")
            break
    return sorted(set(issues))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--generated-path", type=Path)
    parser.add_argument("--check-generated", action="store_true")
    args = parser.parse_args()

    project_root = args.project_root.resolve()
    source_root = (args.source_root or project_root / "outputs" / "frontend-anatomy").resolve()
    generated = (args.generated_path or project_root / "outputs" / "FRONTEND-ANATOMY.md").resolve()
    issues = validate_source_tree(source_root, project_root)
    digest = compute_source_digest(source_root) if source_root.is_dir() else None
    if args.check_generated:
        if not generated.is_file():
            issues.append(f"generated manual does not exist: {generated}")
        else:
            issues.extend(validate_generated_bytes(generated.read_bytes(), digest))
    report = {
        "ok": not issues,
        "source_root": str(source_root),
        "source_digest": digest,
        "generated": str(generated) if args.check_generated else None,
        "issues": sorted(set(issues)),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
