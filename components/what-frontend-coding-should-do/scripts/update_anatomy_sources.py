#!/usr/bin/env python3
"""Initialize or transactionally merge frontend anatomy sidecars.

Patch format (JSON): {"files": {"relative.yaml": <object>,
"narratives/file.md": "text"}, "remove_ids": {"relative.yaml": ["ID"]}}.
Object lists whose entries all have an ``id`` are merged by stable ID; other
lists are replaced. Reviewed removals are explicit and never inferred from an
incomplete repository scan.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from validate_frontend_anatomy import validate_source_tree


def _safe_destination(root: Path, relative: str) -> Path:
    if "\\" in relative:
        raise ValueError(f"patch path must use POSIX separators: {relative}")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts or pure.suffix not in {".yaml", ".md"}:
        raise ValueError(f"unsafe or unsupported patch path: {relative}")
    return root.joinpath(*pure.parts)


def _merge(current: Any, patch: Any) -> Any:
    if isinstance(current, dict) and isinstance(patch, dict):
        merged = dict(current)
        for key in sorted(patch):
            merged[key] = _merge(merged[key], patch[key]) if key in merged else patch[key]
        return merged
    if isinstance(current, list) and isinstance(patch, list):
        combined = current + patch
        if combined and all(isinstance(item, dict) and isinstance(item.get("id"), str) for item in combined):
            by_id: dict[str, dict[str, Any]] = {}
            for item in current:
                by_id[item["id"]] = item
            for item in patch:
                item_id = item["id"]
                by_id[item_id] = _merge(by_id[item_id], item) if item_id in by_id else item
            return [by_id[key] for key in sorted(by_id)]
        return patch
    return patch


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _remove_ids(value: Any, removal_ids: set[str]) -> tuple[Any, set[str]]:
    removed: set[str] = set()
    if isinstance(value, list):
        result = []
        for item in value:
            if isinstance(item, dict) and item.get("id") in removal_ids:
                removed.add(item["id"])
                continue
            updated, nested = _remove_ids(item, removal_ids)
            removed.update(nested)
            result.append(updated)
        return result, removed
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            updated, nested = _remove_ids(item, removal_ids)
            removed.update(nested)
            result[key] = updated
        return result, removed
    return value, removed


def _copy_missing(template_root: Path, stage: Path) -> None:
    for source in sorted((p for p in template_root.rglob("*") if p.is_file()), key=lambda p: p.relative_to(template_root).as_posix()):
        relative = source.relative_to(template_root)
        destination = stage / relative
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)


def _apply_patch(stage: Path, patch_path: Path) -> None:
    try:
        patch_doc = json.loads(patch_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read patch {patch_path}: {exc}") from exc
    files = patch_doc.get("files") if isinstance(patch_doc, dict) else None
    removals = patch_doc.get("remove_ids", {}) if isinstance(patch_doc, dict) else {}
    if not isinstance(files, dict) or (not files and not removals):
        raise ValueError("patch must contain a non-empty 'files' or 'remove_ids' object")
    if not isinstance(removals, dict):
        raise ValueError("remove_ids must be an object keyed by relative YAML path")
    for relative in sorted(removals):
        destination = _safe_destination(stage, relative)
        ids = removals[relative]
        if destination.suffix != ".yaml" or not isinstance(ids, list) or not ids or not all(
            isinstance(item, str) for item in ids
        ):
            raise ValueError(f"remove_ids must name a YAML file and a non-empty string list: {relative}")
        if not destination.is_file():
            raise ValueError(f"cannot remove IDs from a missing source file: {relative}")
        try:
            current = json.loads(destination.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"existing YAML is not JSON-compatible: {relative}: {exc}") from exc
        updated, removed = _remove_ids(current, set(ids))
        missing = sorted(set(ids) - removed)
        if missing:
            raise ValueError(f"remove_ids not found in {relative}: {', '.join(missing)}")
        _write_json(destination, updated)
    for relative in sorted(files):
        destination = _safe_destination(stage, relative)
        incoming = files[relative]
        if destination.suffix == ".md":
            if not isinstance(incoming, str):
                raise ValueError(f"Markdown patch must be a string: {relative}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(incoming.rstrip() + "\n", encoding="utf-8", newline="\n")
            continue
        if destination.exists():
            try:
                current = json.loads(destination.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"existing YAML is not JSON-compatible: {relative}: {exc}") from exc
            incoming = _merge(current, incoming)
        _write_json(destination, incoming)


def _snapshot(root: Path) -> dict[str, bytes]:
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.relative_to(root).as_posix())
    }


def _change_report(before: dict[str, bytes], after: dict[str, bytes]) -> dict[str, list[str]]:
    before_keys, after_keys = set(before), set(after)
    return {
        "added": sorted(after_keys - before_keys),
        "removed": sorted(before_keys - after_keys),
        "changed": sorted(key for key in before_keys & after_keys if before[key] != after[key]),
    }


def _atomic_replace_directory(stage: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    backup = destination.parent / f".{destination.name}.rollback-{uuid.uuid4().hex}"
    had_destination = destination.exists()
    try:
        if had_destination:
            os.replace(destination, backup)
        os.replace(stage, destination)
    except BaseException:
        if had_destination and backup.exists() and not destination.exists():
            os.replace(backup, destination)
        raise
    else:
        if backup.exists():
            shutil.rmtree(backup)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--init", action="store_true", help="Add missing files from the bundled template")
    parser.add_argument("--patch", type=Path, help="Reviewed JSON patch to merge by stable ID")
    parser.add_argument("--confirm", action="store_true", help="Replace the source directory after validation")
    args = parser.parse_args()
    if not args.init and not args.patch:
        parser.error("one of --init or --patch is required")

    project_root = args.project_root.resolve()
    source_root = (args.source_root or project_root / "outputs" / "frontend-anatomy").resolve()
    template_root = Path(__file__).resolve().parent.parent / "assets" / "frontend-anatomy"
    if not template_root.is_dir():
        print(json.dumps({"ok": False, "error": f"template root missing: {template_root}"}, indent=2), file=sys.stderr)
        return 1

    source_root.parent.mkdir(parents=True, exist_ok=True)
    before = _snapshot(source_root)
    stage = Path(tempfile.mkdtemp(prefix=f".{source_root.name}.stage-", dir=source_root.parent))
    committed = False
    try:
        if source_root.is_dir():
            shutil.rmtree(stage)
            shutil.copytree(source_root, stage)
        if args.init:
            _copy_missing(template_root, stage)
        if args.patch:
            _apply_patch(stage, args.patch.resolve())
        after = _snapshot(stage)
        changes = _change_report(before, after)
        issues = validate_source_tree(stage, project_root)
        report = {"ok": not issues, "dry_run": not args.confirm, "changes": changes, "issues": issues}
        if issues:
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
            return 1
        if not any(changes.values()):
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.confirm:
            _atomic_replace_directory(stage, source_root)
            committed = True
            report["source_root"] = str(source_root)
        else:
            if args.patch:
                for relative in changes["changed"][:20]:
                    old = before[relative].decode("utf-8", errors="replace").splitlines()
                    new = after[relative].decode("utf-8", errors="replace").splitlines()
                    report.setdefault("diff_preview", {})[relative] = list(
                        difflib.unified_diff(old, new, fromfile=relative, tofile=relative, lineterm="")
                    )[:80]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        if not committed and stage.exists():
            shutil.rmtree(stage)


if __name__ == "__main__":
    sys.exit(main())
