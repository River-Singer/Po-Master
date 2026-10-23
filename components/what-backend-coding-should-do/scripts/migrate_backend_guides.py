#!/usr/bin/env python3
"""Migrate legacy backend guides into canonical living-manual targets."""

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
import shutil
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from backend_guide_contract import (
    BODY_HEADER_RE,
    GUIDES,
    SOURCE_HEADER_RE,
    GuideContractError,
    compile_guide,
)
from manage_backend_lifecycle import (
    BackendLifecycleError,
    MIGRATION_ROOTS,
    TransactionError,
    _copy_evidence,
    _copy_subset,
    canonical,
    commit_backend,
    safe_backend_target,
)


ARCHIVE_ROOT = "outputs/backend/90_archive/backend-guides-v1"
MANIFEST_PATH = f"{ARCHIVE_ROOT}/manifest.json"
BODY_START_RE = re.compile(r"\n# ")


class BackendGuideMigrationError(ValueError):
    """Legacy guide bytes cannot be migrated or safely rolled back."""


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _project_path(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative).parts)


def _safe_archive_path(root: Path, relative: Any) -> Path:
    if not isinstance(relative, str) or not relative:
        raise BackendGuideMigrationError("archive path must be a non-empty relative path")
    pure = PurePosixPath(relative)
    if (
        pure.is_absolute()
        or "\\" in relative
        or ":" in relative
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise BackendGuideMigrationError(f"unsafe archive path: {relative!r}")
    if relative != MANIFEST_PATH and not relative.startswith(f"{ARCHIVE_ROOT}/legacy/"):
        raise BackendGuideMigrationError(
            f"archive path is outside the backend guide archive: {relative}"
        )

    root = Path(os.path.realpath(root.resolve()))
    target = root.joinpath(*pure.parts)
    try:
        resolved_target = Path(os.path.realpath(target))
        resolved_target.relative_to(root)
    except ValueError as exc:
        raise BackendGuideMigrationError(
            f"archive path escapes the project root: {relative}"
        ) from exc

    current = root
    for part in pure.parts:
        current = current / part
        if current.is_symlink() or (
            hasattr(current, "is_junction") and current.is_junction()
        ):
            raise BackendGuideMigrationError(
                f"archive path contains a link or reparse point: {relative}"
            )
    return target


def _legacy_files(root: Path) -> list[tuple[str, bytes]]:
    result: list[tuple[str, bytes]] = []
    for relative in MIGRATION_ROOTS:
        path = _project_path(root, relative)
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise BackendGuideMigrationError(f"legacy guide root is linked: {relative}")
        if path.is_file():
            result.append((relative, path.read_bytes()))
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                child_relative = child.relative_to(root).as_posix()
                if child.is_symlink() or (
                    hasattr(child, "is_junction") and child.is_junction()
                ):
                    raise BackendGuideMigrationError(
                        f"legacy guide tree contains a link: {child_relative}"
                    )
                if child.is_file():
                    result.append((child_relative, child.read_bytes()))
    return result


def _validate_generated_legacy(relative: str, payload: bytes) -> None:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BackendGuideMigrationError(f"legacy guide is not UTF-8: {relative}") from exc
    if "POMASTER-GENERATED" not in text:
        raise BackendGuideMigrationError(f"legacy guide marker is missing: {relative}")
    source_matches = SOURCE_HEADER_RE.findall(text)
    body_matches = BODY_HEADER_RE.findall(text)
    body_start = BODY_START_RE.search(text)
    if len(source_matches) != 1 or len(body_matches) != 1 or body_start is None:
        raise BackendGuideMigrationError(
            f"legacy guide digest headers are incomplete: {relative}"
        )
    actual_body = _digest(text[body_start.start() + 1 :].encode("utf-8"))
    if actual_body != body_matches[0]:
        raise BackendGuideMigrationError(f"legacy guide body hash drift: {relative}")


def _validate_legacy_files(files: list[tuple[str, bytes]]) -> None:
    guide_files = {
        "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md",
        "outputs/BACKEND-ANATOMY.md",
    }
    for relative, payload in files:
        if relative in guide_files:
            _validate_generated_legacy(relative, payload)
        elif relative.lower().endswith(".md") and b"POMASTER-GENERATED" in payload:
            _validate_generated_legacy(relative, payload)


def _archive_relative(relative: str) -> str:
    return f"{ARCHIVE_ROOT}/legacy/{relative}"


def _canonical_candidates(root: Path) -> dict[str, bytes]:
    with tempfile.TemporaryDirectory(prefix="pomaster-backend-guide-migration-") as temporary:
        staged = Path(temporary) / "project"
        staged.mkdir()
        _copy_subset(root, staged, {})
        for relative in MIGRATION_ROOTS:
            path = _project_path(staged, relative)
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        _copy_evidence(root, staged)
        candidates: dict[str, bytes] = {}
        for kind in ("brief", "anatomy"):
            compile_guide(staged, kind, confirm=True)
            target = _project_path(staged, GUIDES[kind].target)
            candidates[GUIDES[kind].target] = target.read_bytes()
        return candidates


def build_migration_plan(root: Path) -> dict[str, Any]:
    root = root.resolve()
    files = _legacy_files(root)
    manifest_target = _project_path(root, MANIFEST_PATH)
    if not files:
        canonical_current = all(
            _project_path(root, spec.target).is_file() for spec in GUIDES.values()
        )
        return {
            "mode": "migrate",
            "decision": "already_migrated" if canonical_current else "nothing_to_migrate",
            "payloads": {},
            "deletions": [],
            "manifest": None,
        }
    if manifest_target.exists():
        raise BackendGuideMigrationError(
            f"migration archive already exists; use --rollback or inspect {MANIFEST_PATH}"
        )
    _validate_legacy_files(files)
    candidates = _canonical_candidates(root)
    payloads = dict(candidates)
    archived: list[dict[str, Any]] = []
    for relative, payload in files:
        archive_relative = _archive_relative(relative)
        payloads[archive_relative] = payload
        archived.append(
            {
                "legacy_path": relative,
                "archive_path": archive_relative,
                "sha256": _digest(payload),
                "bytes": len(payload),
            }
        )
    manifest = {
        "schema_version": 1,
        "document_type": "backend-guide-migration-archive",
        "migration": "backend-guides-v1-to-canonical",
        "legacy_files": archived,
        "canonical_guides": [
            {
                "path": relative,
                "sha256": _digest(payload),
                "bytes": len(payload),
            }
            for relative, payload in sorted(candidates.items())
        ],
    }
    payloads[MANIFEST_PATH] = canonical(manifest)
    return {
        "mode": "migrate",
        "decision": "changed",
        "payloads": payloads,
        "deletions": [relative for relative, _payload in files],
        "manifest": manifest,
    }


def _load_manifest(root: Path) -> dict[str, Any]:
    path = _safe_archive_path(root, MANIFEST_PATH)
    if not path.is_file():
        raise BackendGuideMigrationError(f"migration archive manifest is missing: {MANIFEST_PATH}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackendGuideMigrationError(f"cannot read migration archive: {exc}") from exc
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != 1
        or value.get("document_type") != "backend-guide-migration-archive"
    ):
        raise BackendGuideMigrationError("migration archive manifest has an invalid contract")
    return value


def build_rollback_plan(root: Path) -> dict[str, Any]:
    root = root.resolve()
    manifest = _load_manifest(root)
    payloads: dict[str, bytes] = {}
    for entry in manifest.get("legacy_files", []):
        if not isinstance(entry, dict):
            raise BackendGuideMigrationError("legacy archive entry must be an object")
        legacy_path = entry.get("legacy_path")
        archive_path = entry.get("archive_path")
        if not isinstance(legacy_path, str) or not legacy_path:
            raise BackendGuideMigrationError("legacy archive path must be a non-empty string")
        legacy = safe_backend_target(root, legacy_path)
        expected_archive = _archive_relative(legacy_path)
        if archive_path != expected_archive:
            raise BackendGuideMigrationError(
                f"archive path does not match legacy path: {archive_path!r} != {expected_archive!r}"
            )
        archive = _safe_archive_path(root, archive_path)
        if not archive.is_file():
            raise BackendGuideMigrationError(f"archived legacy bytes are missing: {archive_path}")
        payload = archive.read_bytes()
        if _digest(payload) != entry.get("sha256"):
            raise BackendGuideMigrationError(f"archived legacy bytes drifted: {archive_path}")
        if legacy.exists():
            raise BackendGuideMigrationError(
                f"rollback refuses to overwrite an existing legacy path: {legacy_path}"
            )
        payloads[legacy_path] = payload
    deletions: list[str] = []
    for entry in manifest.get("canonical_guides", []):
        if not isinstance(entry, dict):
            raise BackendGuideMigrationError("canonical archive entry must be an object")
        relative = str(entry.get("path"))
        target = safe_backend_target(root, relative)
        if target.is_file():
            if _digest(target.read_bytes()) != entry.get("sha256"):
                raise BackendGuideMigrationError(
                    f"canonical guide drift blocks rollback: {relative}"
                )
            deletions.append(relative)
    return {
        "mode": "rollback",
        "decision": "changed" if payloads or deletions else "already_current",
        "payloads": payloads,
        "deletions": deletions,
        "manifest": manifest,
    }


def _cleanup_empty_legacy_roots(root: Path) -> None:
    for relative in reversed(MIGRATION_ROOTS):
        path = _project_path(root, relative)
        if path.is_dir():
            for directory in sorted(
                (child for child in path.rglob("*") if child.is_dir()),
                key=lambda item: len(item.parts),
                reverse=True,
            ):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            try:
                path.rmdir()
            except OSError:
                pass


def execute(
    root: Path,
    *,
    rollback: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    plan = build_rollback_plan(root) if rollback else build_migration_plan(root)
    payloads = plan.pop("payloads")
    deletions = plan.pop("deletions")
    source_generation = _digest(
        canonical(
            {
                "mode": plan["mode"],
                "writes": [
                    {"path": relative, "sha256": _digest(payload)}
                    for relative, payload in sorted(payloads.items())
                ],
                "deletions": sorted(deletions),
            }
        )
    )
    if confirm and (payloads or deletions):
        transaction = commit_backend(
            root,
            task_id="backend-guide-migration",
            review_range=plan["mode"],
            payloads=payloads,
            deletions=deletions,
            source_generation_sha256=source_generation,
        )
        if not rollback and transaction.get("committed"):
            _cleanup_empty_legacy_roots(root)
    else:
        transaction = {
            "committed": False,
            "decision": plan["decision"],
            "changed_outputs": sorted(payloads),
            "deleted_outputs": sorted(deletions),
        }
    return {
        "ok": True,
        "dry_run": not confirm,
        "source_generation_sha256": source_generation,
        **plan,
        **transaction,
    }


def main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--json", action="store_true", help="Retained for CLI compatibility")
    args = parser.parse_args(argv)
    try:
        result = execute(
            args.project_root.resolve(),
            rollback=args.rollback,
            confirm=args.confirm,
        )
    except (
        BackendGuideMigrationError,
        BackendLifecycleError,
        GuideContractError,
        TransactionError,
        OSError,
        UnicodeError,
        ValueError,
        KeyError,
    ) as exc:
        result = {
            "ok": False,
            "dry_run": not args.confirm,
            "mode": "rollback" if args.rollback else "migrate",
            "committed": False,
            "errors": [str(exc)],
        }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
