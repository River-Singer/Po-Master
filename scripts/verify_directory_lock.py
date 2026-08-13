#!/usr/bin/env python3
"""Verify PoMaster structure, immutable bytes, placeholders, and output owners."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from hash_component_tree import TreeHashError, collect_tree, compare_manifests  # noqa: E402
from validate_output_ownership import load_manifest, validate_ownership  # noqa: E402


IGNORED_CHILDREN = {"__pycache__", ".DS_Store", ".git", ".pytest_cache"}


def _extract_directory_tree(skill_text: str) -> str:
    match = re.search(
        r"<!-- DIRECTORY_LOCK:START -->\s*```text\r?\n(.*?)\r?\n```\s*<!-- DIRECTORY_LOCK:END -->",
        skill_text,
        flags=re.DOTALL,
    )
    if not match:
        raise ValueError("SKILL.md is missing the DIRECTORY_LOCK marker block")
    return match.group(1).replace("\r\n", "\n")


def _verify_controlled_children(root: Path, structure: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for rule in structure.get("controlled_children", []):
        relative = rule["path"]
        directory = root if relative == "." else root / relative
        if not directory.is_dir():
            errors.append(f"missing controlled directory: {relative}")
            continue
        actual = {entry.name for entry in directory.iterdir() if entry.name not in IGNORED_CHILDREN}
        allowed = set(rule.get("allowed", []))
        required = set(rule.get("required", []))
        for missing in sorted(required - actual):
            errors.append(f"missing required entry: {relative}/{missing}")
        for unexpected in sorted(actual - allowed):
            errors.append(f"unexpected locked entry: {relative}/{unexpected}")
    return errors


def _verify_placeholder(root: Path, component: dict[str, Any]) -> list[str]:
    if component.get("status") != "placeholder":
        return []
    errors: list[str] = []
    entry = component.get("entry")
    if not entry or not (root / entry).is_file():
        return [f"placeholder {component.get('component_id')} has no legal SKILL.md entry"]
    text = (root / entry).read_text(encoding="utf-8")
    if "load_state: placeholder" not in text or "decision: null" not in text:
        errors.append(f"placeholder {component.get('component_id')} lacks explicit receipt semantics")
    if component.get("output_ownership", {}).get("active_roots"):
        errors.append(f"placeholder {component.get('component_id')} has active output authority")
    return errors


def _verify_content_lock(root: Path, component_id: str, lock: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    zone = lock.get("zone", "original")
    zone_path = root / lock["path"]
    try:
        actual = collect_tree(zone_path, ignore_ephemeral=bool(lock.get("ignore_ephemeral", False)))
    except TreeHashError as exc:
        return [f"{component_id}/{zone}: {exc}"]
    diff = compare_manifests(lock, actual)
    for kind in ("added", "deleted", "changed"):
        if diff[kind]:
            errors.append(f"{component_id}/{zone} {kind}: {', '.join(diff[kind])}")
    for field in ("file_count", "byte_count", "tree_sha256"):
        if lock.get(field) != actual.get(field):
            errors.append(
                f"{component_id}/{zone} {field} mismatch: expected {lock.get(field)!r}, actual {actual.get(field)!r}"
            )
    return errors


def _filter_source_manifest(actual: dict[str, Any], include: Any) -> dict[str, Any]:
    if not isinstance(include, list) or not include:
        raise ValueError("source include must be a non-empty list")

    patterns: list[str] = []
    for raw in include:
        if not isinstance(raw, str) or not raw or "\\" in raw or raw.startswith("/"):
            raise ValueError(f"source include must use repository-relative POSIX syntax: {raw!r}")
        subtree = raw.endswith("/**")
        literal = raw[:-3] if subtree else raw
        parts = PurePosixPath(literal).parts
        if not literal or any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"source include contains an unsafe path segment: {raw!r}")
        if "*" in literal or "?" in literal or "[" in literal or "]" in literal:
            raise ValueError(f"source include supports only exact files or terminal /** subtrees: {raw!r}")
        if raw in patterns:
            raise ValueError(f"duplicate source include pattern: {raw!r}")
        patterns.append(raw)

    def matches(relative: str, pattern: str) -> bool:
        if pattern.endswith("/**"):
            prefix = pattern[:-3].rstrip("/")
            return relative.startswith(f"{prefix}/")
        return relative == pattern

    files = [
        item
        for item in actual.get("files", [])
        if any(matches(item["path"], pattern) for pattern in patterns)
    ]
    unmatched = [
        pattern
        for pattern in patterns
        if not any(matches(item["path"], pattern) for item in files)
    ]
    if unmatched:
        raise ValueError(f"source include pattern matched no files: {', '.join(unmatched)}")

    files.sort(key=lambda item: item["path"])
    tree_input = "".join(f"{item['path']}:{item['sha256']}\n" for item in files).encode("utf-8")
    return {
        "root": actual.get("root"),
        "file_count": len(files),
        "byte_count": sum(int(item["size"]) for item in files),
        "tree_sha256": hashlib.sha256(tree_input).hexdigest(),
        "files": files,
    }


def _verify_source(lock: dict[str, Any], package_root: Path | None = None) -> list[str]:
    source = lock.get("source", {})
    path_value = source.get("provenance_path")
    if not path_value:
        return [f"{lock.get('zone', 'zone')} has no source provenance_path"]
    if str(path_value).startswith("package://"):
        if package_root is None:
            return [f"{lock.get('zone', 'zone')} package source requires package_root"]
        source_path = package_root.joinpath(*PurePosixPath(str(path_value)[10:]).parts)
    else:
        source_path = Path(path_value)
    if not source_path.exists():
        return [f"recorded source is unavailable: {source_path}"]
    if source.get("kind") == "file":
        if not source_path.is_file():
            return [f"recorded source is not a file: {source_path}"]
        target_relative = source.get("target_relative")
        locked = {item["path"]: item["sha256"] for item in lock.get("files", [])}
        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
        if locked.get(target_relative) != source_hash:
            return [f"source file hash differs from vendored lock: {source_path}"]
        return []
    if not source_path.is_dir():
        return [f"recorded source is not a directory: {source_path}"]
    try:
        actual = collect_tree(source_path, ignore_ephemeral=bool(lock.get("ignore_ephemeral", False)))
        if "include" in source:
            actual = _filter_source_manifest(actual, source["include"])
    except (TreeHashError, ValueError) as exc:
        return [str(exc)]
    diff = compare_manifests(lock, actual)
    errors = [f"source {kind}: {', '.join(paths)}" for kind, paths in diff.items() if paths]
    if actual["tree_sha256"] != lock.get("tree_sha256"):
        errors.append(f"source tree hash differs for {source_path}")
    return errors


def verify_package(root: Path | str, manifest_path: Path | str | None = None, *, check_sources: bool) -> list[str]:
    """Verify package structure. ``check_sources`` is keyword-only required -- every caller must explicitly state whether to also check vendored↔lock source consistency (anti-lazy principle #3)."""
    root = Path(root).resolve()
    manifest_path = Path(manifest_path) if manifest_path else root / "manifests" / "components.lock.yaml"
    errors: list[str] = []
    try:
        manifest = load_manifest(manifest_path)
    except (OSError, ValueError) as exc:
        return [f"cannot load lock manifest: {exc}"]

    if manifest.get("schema_version") != 1 or manifest.get("structure_version") != 23:
        errors.append("unsupported manifest schema_version or structure_version")
    errors.extend(_verify_controlled_children(root, manifest.get("structure", {})))

    try:
        lock_path = root / "manifests" / "directory-lock.txt"
        tree = lock_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        digest = hashlib.sha256(tree.encode("utf-8")).hexdigest()
        if digest != manifest.get("structure", {}).get("canonical_tree_sha256"):
            errors.append("manifests/directory-lock.txt tree differs from components.lock.yaml")
    except (OSError, UnicodeError) as exc:
        errors.append(f"cannot read manifests/directory-lock.txt: {exc}")

    fixed_ids = manifest.get("fixed_component_ids", [])
    components = manifest.get("components", [])
    actual_ids = [component.get("component_id") for component in components]
    if actual_ids != fixed_ids:
        errors.append("component order/IDs differ from fixed_component_ids")
    if len(set(actual_ids)) != len(actual_ids):
        errors.append("duplicate component_id in manifest")

    for component in components:
        component_id = component.get("component_id", "<missing>")
        slot = root / component.get("path", "")
        if not slot.is_dir():
            errors.append(f"missing component slot: {component_id}")
            continue
        adapter = component.get("adapter")
        if not adapter or not (root / adapter).is_file():
            errors.append(f"missing adapter for {component_id}")
        entry = component.get("entry")
        if component.get("status") in {"vendored", "active", "placeholder"} and (
            not entry or not (root / entry).is_file()
        ):
            errors.append(f"missing active/placeholder entry for {component_id}")
        errors.extend(_verify_placeholder(root, component))
        for lock in component.get("content_locks", []):
            errors.extend(_verify_content_lock(root, component_id, lock))
            if check_sources:
                errors.extend(
                    f"{component_id}/{lock.get('zone')}: {error}"
                    for error in _verify_source(lock, root)
                )

    errors.extend(validate_ownership(manifest))
    return sorted(set(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=default_root)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--check-sources", action="store_true")
    args = parser.parse_args()
    errors = verify_package(args.root, args.manifest, check_sources=args.check_sources)
    print(json.dumps({"ok": not errors, "root": str(args.root.resolve()), "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
