#!/usr/bin/env python3
"""Verify and publish the authoritative PoMaster package as an atomic copy."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from hash_component_tree import TreeHashError, collect_tree, compare_manifests  # noqa: E402
from verify_directory_lock import verify_package  # noqa: E402


IGNORED_NAMES = {"__pycache__", ".DS_Store", ".git"}
IGNORED_SUFFIXES = {".pyc", ".pyo"}
WINDOWS_RETRYABLE_FILE_ERROR_CODES = {5, 32, 33}
WINDOWS_LOCK_RETRY_DELAYS = (0.1, 0.2, 0.4, 0.8, 1.6, 3.2)


def _retry_windows_lock_violation(operation, *args):
    for attempt in range(len(WINDOWS_LOCK_RETRY_DELAYS) + 1):
        try:
            return operation(*args)
        except OSError as exc:
            if (
                getattr(exc, "winerror", None) not in WINDOWS_RETRYABLE_FILE_ERROR_CODES
                or attempt == len(WINDOWS_LOCK_RETRY_DELAYS)
            ):
                raise
            time.sleep(WINDOWS_LOCK_RETRY_DELAYS[attempt])


def _copy_package(source: Path, stage: Path) -> None:
    for current, dirnames, filenames in os.walk(source, followlinks=False):
        current_path = Path(current)
        relative = current_path.relative_to(source)
        dirnames[:] = sorted(name for name in dirnames if name not in IGNORED_NAMES)
        for dirname in dirnames:
            if (current_path / dirname).is_symlink():
                raise TreeHashError(f"symlinked directory is not allowed: {current_path / dirname}")
        (stage / relative).mkdir(parents=True, exist_ok=True)
        for filename in sorted(filenames):
            candidate = current_path / filename
            if candidate.suffix in IGNORED_SUFFIXES:
                continue
            if candidate.is_symlink():
                raise TreeHashError(f"symlinked file is not allowed: {candidate}")
            shutil.copyfile(candidate, stage / relative / filename)


def _stranded_original(destination: Path, backup: Path, cause: Exception, rollback_error: Exception) -> RuntimeError:
    """Error that carries the exact location of the un-restored prior destination."""

    return RuntimeError(
        "staged replacement failed and the rollback could not put the prior destination back. "
        f"The prior destination survives intact at: {backup.absolute()} -- "
        f"restore it manually by moving that directory back to {destination.absolute()}, "
        "and do not delete it before you do. "
        f"original failure: {cause!r}; rollback failure: {rollback_error!r}"
    )


def _replace_destination(destination: Path, staged: Path, post_validate) -> None:
    backup = destination.with_name(f".{destination.name}.backup-{uuid.uuid4().hex}")
    # Explicit transaction state.  Inferring "the destination is the staged copy
    # I just installed" from destination.exists() is wrong when the move-aside
    # itself fails: the destination is then still the original, and deleting it
    # destroys the very thing this function promises to protect.
    moved_to_backup = False
    staged_installed = False
    try:
        if destination.exists():
            _retry_windows_lock_violation(os.replace, destination, backup)
            moved_to_backup = True
        _retry_windows_lock_violation(os.replace, staged, destination)
        staged_installed = True
        post_validate()
    except Exception as exc:
        try:
            if staged_installed and destination.exists():
                _retry_windows_lock_violation(shutil.rmtree, destination)
            if moved_to_backup and backup.exists():
                _retry_windows_lock_violation(os.replace, backup, destination)
        except OSError as rollback_error:
            if moved_to_backup and backup.exists():
                raise _stranded_original(destination, backup, exc, rollback_error) from rollback_error
            raise
        raise
    else:
        if backup.exists():
            _retry_windows_lock_violation(shutil.rmtree, backup)


def publish(source: Path, destination: Path, confirm: bool, verify_only: bool = False) -> dict[str, object]:
    source = source.expanduser().absolute()
    if source.is_symlink():
        raise TreeHashError(f"symlink source is not allowed: {source}")
    source = source.resolve()
    destination = destination.resolve()
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("source and destination must be separate non-nested directories")
    # check_sources=False: provenance_path 是开发机绝对路径，消费方机器不存在；check_sources=True 是
    # 开发机本地校验、非 CI 契约（见 test_authoritative_package_and_recorded_sources_match 的 skip 注释）。
    # vendored bytes 完整性由 _verify_content_lock 始终守卫；源一致性留给 CLI --check-sources 开发机显式触发。
    errors = verify_package(source, check_sources=False)
    if errors:
        raise ValueError("authoritative package verification failed: " + "; ".join(errors))
    desired = collect_tree(source, ignore_ephemeral=True)
    current = collect_tree(destination, ignore_ephemeral=True) if destination.is_dir() else {"files": [], "tree_sha256": None}
    diff = compare_manifests(current, desired)
    same = current.get("tree_sha256") == desired["tree_sha256"]
    result: dict[str, object] = {
        "ok": True,
        "dry_run": not confirm,
        "source": str(source),
        "destination": str(destination),
        "source_tree_sha256": desired["tree_sha256"],
        "destination_tree_sha256": current.get("tree_sha256"),
        "already_current": same,
        "diff": diff,
    }
    if verify_only:
        result["ok"] = same
        result["dry_run"] = True
        return result
    if not confirm or same:
        return result

    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=f".{destination.name}.stage-", dir=destination.parent))
    try:
        _copy_package(source, staged)
        # check_sources=False: staged 是 source 的临时拷贝，结构校验已足够；源一致性由 source 校验把关，副本无需重复。
        stage_errors = verify_package(staged, check_sources=False)
        if stage_errors:
            raise ValueError("staged package verification failed: " + "; ".join(stage_errors))
        staged_hash = collect_tree(staged, ignore_ephemeral=True)["tree_sha256"]
        if staged_hash != desired["tree_sha256"]:
            raise RuntimeError("staged package differs from authoritative source")
        def post_validate() -> None:
            published = collect_tree(destination, ignore_ephemeral=True)
            if published["tree_sha256"] != desired["tree_sha256"]:
                raise RuntimeError("published package failed post-replacement hash verification")
            # check_sources=False: destination 是镜像副本，provenance_path 指向源仓绝对路径；结构校验已足够，源一致性由 source 把关。
            published_errors = verify_package(destination, check_sources=False)
            if published_errors:
                raise RuntimeError("published package structure verification failed: " + "; ".join(published_errors))

        _replace_destination(destination, staged, post_validate)
        published = collect_tree(destination, ignore_ephemeral=True)
        result["dry_run"] = False
        result["already_current"] = True
        result["destination_tree_sha256"] = published["tree_sha256"]
        return result
    finally:
        if staged.exists():
            active_error = sys.exc_info()[0] is not None
            try:
                _retry_windows_lock_violation(shutil.rmtree, staged)
            except OSError:
                if not active_error:
                    raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source_default = Path(__file__).resolve().parents[1]
    repository_default = source_default.parent
    parser.add_argument("--source", type=Path, default=source_default)
    parser.add_argument("--destination", type=Path, default=repository_default / ".agents" / "skills" / "pomaster")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    try:
        result = publish(args.source, args.destination, args.confirm, args.verify_only)
    except (OSError, ValueError, RuntimeError, TreeHashError) as exc:
        result = {"ok": False, "dry_run": not args.confirm, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
