#!/usr/bin/env python3
"""Compute byte-exact per-file and tree SHA-256 locks for a component zone."""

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
from pathlib import Path
from typing import Any


IGNORED_NAMES = {"__pycache__", ".DS_Store", ".git", ".pytest_cache"}
IGNORED_SUFFIXES = {".pyc", ".pyo"}


class TreeHashError(RuntimeError):
    """Raised when a tree cannot be locked safely."""


def _is_ignored(path: Path) -> bool:
    return any(part in IGNORED_NAMES for part in path.parts) or path.suffix in IGNORED_SUFFIXES


def collect_tree(root: Path | str, *, ignore_ephemeral: bool = False) -> dict[str, Any]:
    """Return a deterministic binary file manifest for *root*.

    Relative paths use POSIX separators. The tree digest is the SHA-256 of
    sorted ``relative-path:file-sha256`` records, each terminated by LF.
    File content is never decoded or newline-normalized.
    """

    root = Path(root).expanduser().absolute()
    if root.is_symlink():
        raise TreeHashError(f"symlinked component root is not allowed: {root}")
    root = root.resolve()
    if not root.is_dir():
        raise TreeHashError(f"component root is not a directory: {root}")

    files: list[dict[str, Any]] = []
    seen_casefold: dict[str, str] = {}
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirnames[:] = sorted(
            name for name in dirnames if not (ignore_ephemeral and name in IGNORED_NAMES)
        )
        for dirname in dirnames:
            candidate = current_path / dirname
            if candidate.is_symlink():
                raise TreeHashError(f"symlinked directory is not allowed: {candidate}")
        for filename in sorted(filenames):
            candidate = current_path / filename
            relative_path = candidate.relative_to(root)
            if ignore_ephemeral and _is_ignored(relative_path):
                continue
            if candidate.is_symlink():
                raise TreeHashError(f"symlinked file is not allowed: {candidate}")
            relative = relative_path.as_posix()
            folded = relative.casefold()
            previous = seen_casefold.get(folded)
            if previous is not None and previous != relative:
                raise TreeHashError(f"case-colliding paths are not portable: {previous!r}, {relative!r}")
            seen_casefold[folded] = relative
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            files.append({"path": relative, "sha256": digest, "size": candidate.stat().st_size})

    files.sort(key=lambda item: item["path"])
    tree_input = "".join(f"{item['path']}:{item['sha256']}\n" for item in files).encode("utf-8")
    return {
        "root": str(root),
        "file_count": len(files),
        "byte_count": sum(int(item["size"]) for item in files),
        "tree_sha256": hashlib.sha256(tree_input).hexdigest(),
        "files": files,
    }


def compare_manifests(expected: dict[str, Any], actual: dict[str, Any]) -> dict[str, list[str]]:
    expected_files = {item["path"]: item["sha256"] for item in expected.get("files", [])}
    actual_files = {item["path"]: item["sha256"] for item in actual.get("files", [])}
    return {
        "added": sorted(set(actual_files) - set(expected_files)),
        "deleted": sorted(set(expected_files) - set(actual_files)),
        "changed": sorted(
            path for path in set(expected_files) & set(actual_files) if expected_files[path] != actual_files[path]
        ),
    }


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory to hash without text normalization")
    parser.add_argument("--compact", action="store_true", help="Print only summary fields")
    args = parser.parse_args()
    try:
        result = collect_tree(args.root)
    except TreeHashError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if args.compact:
        result = {key: result[key] for key in ("file_count", "byte_count", "tree_sha256")}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
