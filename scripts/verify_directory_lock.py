#!/usr/bin/env python3
"""Verify PoMaster structure, immutable bytes, placeholders, and output owners."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from hash_component_tree import TreeHashError, collect_tree, compare_manifests  # noqa: E402
from validate_output_ownership import load_manifest, validate_ownership  # noqa: E402


IGNORED_CHILDREN = {"__pycache__", ".DS_Store", ".git", ".pytest_cache"}


DIRECTORY_LOCK_RELATIVE = "manifests/directory-lock.txt"


def _content_locked_paths(manifest: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return (zone roots, directories implied by locked file lists)."""

    zones: set[str] = set()
    directories: set[str] = set()
    for component in manifest.get("components", []):
        for lock in component.get("content_locks", []):
            zone = str(lock.get("path", "")).strip("/")
            if not zone:
                continue
            zones.add(zone)
            for item in lock.get("files", []):
                parts = PurePosixPath(str(item.get("path", ""))).parts
                for index in range(1, len(parts)):
                    directories.add(f"{zone}/{'/'.join(parts[:index])}")
    return zones, directories


def render_directory_lock(manifest: dict[str, Any]) -> str:
    """Render ``directory-lock.txt`` deterministically from the lock manifest.

    The text is a projection of ``structure.controlled_children`` (plus the
    content-lock zones), never a hand-maintained copy: verify compares the file
    byte-for-byte (after CRLF normalisation) with this rendering, so a corrupted
    or stale tree can no longer pass just because its sha was updated alongside
    (PM-LOCK-01).  An entry renders as a directory when it has its own
    controlled_children rule, sits on a content-locked file path, or (for
    entries the manifest says nothing more about) has no dot in its name.
    Entries not listed in ``required`` are marked ``(optional)``; content-lock
    zone roots are marked ``(content-locked)``.
    """

    rules = {
        str(rule.get("path", "")): rule
        for rule in manifest.get("structure", {}).get("controlled_children", [])
    }
    zones, locked_directories = _content_locked_paths(manifest)
    lines = [f"{manifest.get('package_name', 'pomaster')}/"]

    def walk(path: str, prefix: str) -> None:
        rule = rules[path]
        required = set(rule.get("required", []))
        entries = []
        for name in dict.fromkeys(rule.get("allowed", [])):
            full = name if path == "." else f"{path}/{name}"
            is_directory = full in rules or full in locked_directories or full in zones or "." not in name
            entries.append((is_directory, name.casefold(), name, full))
        entries.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        for index, (is_directory, _, name, full) in enumerate(entries):
            last = index == len(entries) - 1
            notes = []
            if name not in required:
                notes.append("optional")
            if full in zones:
                notes.append("content-locked")
            label = name + ("/" if is_directory else "")
            if notes:
                label += f"  ({', '.join(notes)})"
            lines.append(f"{prefix}{'└─ ' if last else '├─ '}{label}")
            if full in rules:
                walk(full, prefix + ("   " if last else "│  "))

    if "." in rules:
        walk(".", "")
    return "\n".join(lines) + "\n"


def directory_lock_digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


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


def _verify_directory_lock_text(root: Path, manifest: dict[str, Any]) -> list[str]:
    """Triple check: the text is the rendering, its sha is recorded, the tree obeys the rules.

    The third leg (real tree vs controlled_children) is ``_verify_controlled_children``;
    this helper covers the first two so a hand-edited or corrupted lock text can no
    longer pass merely because its digest was updated alongside it.
    """

    errors: list[str] = []
    try:
        text = (root / DIRECTORY_LOCK_RELATIVE).read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeError) as exc:
        return [f"cannot read {DIRECTORY_LOCK_RELATIVE}: {exc}"]
    if text != render_directory_lock(manifest):
        errors.append(
            f"{DIRECTORY_LOCK_RELATIVE} is not the rendering of structure.controlled_children "
            "(run: python scripts/verify_directory_lock.py --render --confirm)"
        )
    if directory_lock_digest(text) != manifest.get("structure", {}).get("canonical_tree_sha256"):
        errors.append(f"{DIRECTORY_LOCK_RELATIVE} tree differs from components.lock.yaml")
    return errors


def render_lock_files(root: Path | str, manifest_path: Path | str | None = None, *, confirm: bool) -> dict[str, Any]:
    """Render directory-lock.txt and its digest; write both only with ``confirm``.

    This is the only supported way to change the lock text: edit
    ``structure.controlled_children`` and re-render (non-structural, so
    ``structure_version`` is unchanged).
    """

    root = Path(root).resolve()
    manifest_path = Path(manifest_path) if manifest_path else root / "manifests" / "components.lock.yaml"
    manifest = load_manifest(manifest_path)
    text = render_directory_lock(manifest)
    digest = directory_lock_digest(text)
    lock_path = root / DIRECTORY_LOCK_RELATIVE
    try:
        current = lock_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except OSError:
        current = None
    structure = manifest.setdefault("structure", {})
    changed = current != text or structure.get("canonical_tree_sha256") != digest
    result: dict[str, Any] = {
        "ok": True,
        "dry_run": not confirm,
        "changed": changed,
        "canonical_tree_sha256": digest,
        "previous_canonical_tree_sha256": structure.get("canonical_tree_sha256"),
    }
    if not confirm:
        result["rendered"] = text
        return result
    if changed:
        _atomic_write_bytes(lock_path, text.encode("utf-8"))
        structure["canonical_tree_sha256"] = digest
        _atomic_write_bytes(
            manifest_path,
            (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
    result["written"] = changed
    return result


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    temporary.write_bytes(payload)
    os.replace(temporary, path)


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

    errors.extend(_verify_directory_lock_text(root, manifest))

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
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=default_root)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--check-sources", action="store_true")
    parser.add_argument(
        "--render",
        action="store_true",
        help="render manifests/directory-lock.txt from controlled_children (dry-run unless --confirm)",
    )
    parser.add_argument("--confirm", action="store_true", help="with --render: write the text and its digest")
    args = parser.parse_args()
    if args.confirm and not args.render:
        parser.error("--confirm is only meaningful with --render")
    if args.render:
        try:
            result = render_lock_files(args.root, args.manifest, confirm=args.confirm)
        except (OSError, ValueError) as exc:
            result = {"ok": False, "dry_run": not args.confirm, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    errors = verify_package(args.root, args.manifest, check_sources=args.check_sources)
    print(json.dumps({"ok": not errors, "root": str(args.root.resolve()), "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
