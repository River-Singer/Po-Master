#!/usr/bin/env python3
"""Stage, diff, and transactionally replace a locked vendored component zone."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from hash_component_tree import (  # noqa: E402
    IGNORED_NAMES,
    IGNORED_SUFFIXES,
    TreeHashError,
    collect_tree,
    compare_manifests,
)
from validate_output_ownership import load_manifest, validate_ownership  # noqa: E402


def _write_manifest_atomic(path: Path, manifest: dict[str, Any]) -> None:
    payload = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    temporary.write_bytes(payload)
    os.replace(temporary, path)


def _copy_source(
    source: Path,
    stage: Path,
    target_relative: str | None,
    *,
    ignore_ephemeral: bool = False,
) -> None:
    if source.is_symlink():
        raise TreeHashError(f"symlink source is not allowed: {source}")
    if source.is_file():
        if not target_relative:
            raise TreeHashError("file source requires target_relative in the zone lock")
        destination = stage / target_relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return
    if not source.is_dir():
        raise TreeHashError(f"source does not exist: {source}")
    for current, dirnames, filenames in os.walk(source, followlinks=False):
        current_path = Path(current)
        relative = current_path.relative_to(source)
        if ignore_ephemeral:
            dirnames[:] = [name for name in dirnames if name not in IGNORED_NAMES]
        for dirname in dirnames:
            if (current_path / dirname).is_symlink():
                raise TreeHashError(f"symlinked directory is not allowed: {current_path / dirname}")
        (stage / relative).mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            if ignore_ephemeral and (
                filename in IGNORED_NAMES or Path(filename).suffix in IGNORED_SUFFIXES
            ):
                continue
            candidate = current_path / filename
            if candidate.is_symlink():
                raise TreeHashError(f"symlinked file is not allowed: {candidate}")
            shutil.copyfile(candidate, stage / relative / filename)


def transactional_replace_directory(
    target: Path,
    staged: Path,
    commit_metadata: Callable[[], None],
) -> None:
    """Replace *target* and roll it back if metadata commit raises."""

    target = target.resolve()
    staged = staged.resolve()
    if staged.parent != target.parent:
        raise ValueError("staging and target must share a parent for atomic replacement")
    backup = target.with_name(f".{target.name}.backup-{uuid.uuid4().hex}")
    # Explicit transaction state.  Inferring "the target is the staged copy I
    # just installed" from target.exists() is wrong when the move-aside itself
    # fails: the target is then still the original zone, and deleting it
    # destroys the very thing this function promises to protect.
    moved_to_backup = False
    staged_installed = False
    try:
        if target.exists():
            os.replace(target, backup)
            moved_to_backup = True
        os.replace(staged, target)
        staged_installed = True
        commit_metadata()
    except Exception as exc:
        try:
            if staged_installed and target.exists():
                shutil.rmtree(target)
            if moved_to_backup and backup.exists():
                os.replace(backup, target)
        except OSError as rollback_error:
            if moved_to_backup and backup.exists():
                raise RuntimeError(
                    "staged replacement failed and the rollback could not put the prior zone back. "
                    f"The prior zone survives intact at: {backup.absolute()} -- "
                    f"restore it manually by moving that directory back to {target.absolute()}, "
                    "and do not delete it before you do. "
                    f"original failure: {exc!r}; rollback failure: {rollback_error!r}"
                ) from rollback_error
            raise
        raise
    else:
        if backup.exists():
            shutil.rmtree(backup)


def _find_zone(manifest: dict[str, Any], component_id: str, zone_name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    component = next((item for item in manifest.get("components", []) if item.get("component_id") == component_id), None)
    if component is None:
        raise ValueError(f"unknown component_id: {component_id}")
    zone = next((item for item in component.get("content_locks", []) if item.get("zone") == zone_name), None)
    if zone is None:
        raise ValueError(f"component {component_id} has no locked zone {zone_name!r}")
    return component, zone


def sync_component(
    package_root: Path,
    manifest_path: Path,
    component_id: str,
    zone_name: str,
    source: Path,
    confirm: bool,
    source_revision: str | None = None,
) -> dict[str, Any]:
    package_root = package_root.resolve()
    manifest_path = manifest_path.resolve()
    source = source.expanduser().absolute()
    if source.is_symlink():
        raise TreeHashError(f"symlink source is not allowed: {source}")
    source = source.resolve()
    manifest = load_manifest(manifest_path)
    component, zone = _find_zone(manifest, component_id, zone_name)
    target = (package_root / zone["path"]).resolve()
    if package_root not in target.parents:
        raise ValueError("locked zone resolves outside the package root")
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=f".{target.name}.stage-", dir=target.parent))
    try:
        ignore_ephemeral = bool(zone.get("ignore_ephemeral", False))
        _copy_source(
            source,
            staged,
            zone.get("source", {}).get("target_relative"),
            ignore_ephemeral=ignore_ephemeral,
        )
        incoming = collect_tree(staged, ignore_ephemeral=ignore_ephemeral)
        current = (
            collect_tree(target, ignore_ephemeral=ignore_ephemeral)
            if target.is_dir()
            else {"files": [], "tree_sha256": None}
        )
        diff = compare_manifests(current, incoming)
        metadata_changed = any(
            zone.get(key) != incoming.get(key) for key in ("file_count", "byte_count", "tree_sha256", "files")
        )
        result = {
            "ok": True,
            "dry_run": not confirm,
            "component_id": component_id,
            "zone": zone_name,
            "source": str(source),
            "target": str(target),
            "incoming_tree_sha256": incoming["tree_sha256"],
            "diff": diff,
            "metadata_changed": metadata_changed,
            "changed": any(diff.values()) or metadata_changed,
        }
        if not confirm:
            return result

        old_manifest_bytes = manifest_path.read_bytes()
        zone.update({key: incoming[key] for key in ("file_count", "byte_count", "tree_sha256", "files")})
        zone["source_revision"] = source_revision or f"sha256-tree:{incoming['tree_sha256']}"
        zone_source = zone.setdefault("source", {})
        if source == target:
            # An authoritative package-internal fork may be deliberately
            # re-locked in place.  Do not degrade its portable package://
            # provenance into a workstation path or mark its runtime source as
            # external merely because the controlled sync source equals target.
            zone_source.update({
                "kind": "directory",
                "provenance_path": f"package://{target.relative_to(package_root).as_posix()}",
                "runtime_dependency": True,
                "authority": zone_source.get("authority", "package-internal-fork"),
            })
        else:
            zone_source["provenance_path"] = str(source)
            zone_source["runtime_dependency"] = False
        ownership_errors = validate_ownership(manifest)
        if ownership_errors:
            raise ValueError("; ".join(ownership_errors))

        def commit_metadata() -> None:
            try:
                _write_manifest_atomic(manifest_path, manifest)
                installed = collect_tree(target, ignore_ephemeral=ignore_ephemeral)
                if installed["tree_sha256"] != incoming["tree_sha256"]:
                    raise RuntimeError("post-replacement content verification failed")
            except Exception:
                manifest_path.write_bytes(old_manifest_bytes)
                raise

        transactional_replace_directory(target, staged, commit_metadata)
        result["dry_run"] = False
        result["source_revision"] = zone["source_revision"]
        return result
    finally:
        if staged.exists():
            shutil.rmtree(staged)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("component_id")
    parser.add_argument("--zone", default="original")
    parser.add_argument("--source", type=Path, required=True, help="Explicit import source; never used at runtime")
    parser.add_argument("--source-revision")
    parser.add_argument("--confirm", action="store_true", help="Write after a successful staging validation")
    parser.add_argument("--root", type=Path, default=default_root)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    manifest_path = args.manifest or args.root / "manifests" / "components.lock.yaml"
    try:
        result = sync_component(
            args.root,
            manifest_path,
            args.component_id,
            args.zone,
            args.source,
            args.confirm,
            args.source_revision,
        )
    except (OSError, ValueError, RuntimeError, TreeHashError) as exc:
        result = {"ok": False, "dry_run": not args.confirm, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
