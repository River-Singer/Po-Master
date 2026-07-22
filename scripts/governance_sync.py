#!/usr/bin/env python3
"""Safely install or update the frontend-hard-spec managed baseline.

The vendored provider's original ``inject.py`` is executed against a staging
project.  Its result is then applied to the real project only after a
last-installed/current/incoming hash comparison succeeds.  This preserves the
provider workflow while preventing it from overwriting locally drifted files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from hash_component_tree import TreeHashError, collect_tree  # noqa: E402
from sync_component import transactional_replace_directory  # noqa: E402
from verify_directory_lock import verify_package  # noqa: E402


BASELINE_STATE_NAME = ".pomaster-baseline.json"
FRONTEND_RELATIVE = Path(".trellis") / "spec" / "frontend"
OVERLAY_RELATIVE = Path(".trellis") / "spec" / "frontend-project"
MANIFEST_RELATIVE = Path(".trellis") / "spec" / "spec-manifest.jsonl"
PROTOCOL_FILE_RE = re.compile(r"^\d{2,3}-[a-z0-9-]+-protocol\.md$")


class GovernanceSyncError(RuntimeError):
    """Raised when the managed baseline cannot be updated safely."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_bytes_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        with temporary.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _restore_file(path: Path, previous: bytes | None) -> None:
    if previous is None:
        if path.exists():
            path.unlink()
        return
    _write_bytes_atomic(path, previous)


def _copy_tree(source: Path, destination: Path) -> None:
    if source.is_symlink():
        raise GovernanceSyncError(f"symlinked directory is not allowed: {source}")
    for path in source.rglob("*"):
        if path.is_symlink():
            raise GovernanceSyncError(f"symlinked baseline entry is not allowed: {path}")
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, copy_function=shutil.copyfile)


def _load_state(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GovernanceSyncError(f"cannot read baseline state {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise GovernanceSyncError(f"unsupported or invalid baseline state: {path}")
    files = value.get("files")
    if not isinstance(files, dict) or not all(
        isinstance(name, str) and isinstance(digest, str) for name, digest in files.items()
    ):
        raise GovernanceSyncError(f"baseline state has an invalid files map: {path}")
    return value


def _managed_hashes(frontend_root: Path) -> dict[str, str]:
    return {
        path.name: _sha256(path)
        for path in sorted(frontend_root.glob("*.md"), key=lambda item: item.name)
        if path.is_file()
    }


def _validate_incoming_baseline(incoming: dict[str, str]) -> None:
    """Validate the provider shape without freezing a protocol count."""
    if "index.md" not in incoming:
        raise GovernanceSyncError("incoming universal baseline is missing index.md")
    protocol_names = sorted(name for name in incoming if name != "index.md")
    if not protocol_names:
        raise GovernanceSyncError("incoming universal baseline contains no protocols")
    invalid = [name for name in protocol_names if not PROTOCOL_FILE_RE.fullmatch(name)]
    if invalid:
        raise GovernanceSyncError(
            "incoming universal baseline contains unexpected markdown files: " + ", ".join(invalid)
        )


def _check_drift(
    target: Path,
    state: dict[str, Any] | None,
    incoming: dict[str, str],
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    previous = state.get("files", {}) if state else {}
    removed = sorted(set(previous) - set(incoming))
    for name in removed:
        conflicts.append(
            {
                "path": name,
                "reason": "incoming baseline removed a previously managed file; explicit migration required",
                "last_installed": previous[name],
                "current": _sha256(target / name) if (target / name).is_file() else None,
                "incoming": None,
            }
        )
    for name in sorted(incoming):
        current_path = target / name
        current = _sha256(current_path) if current_path.is_file() else None
        last_installed = previous.get(name)
        if last_installed is not None and current != last_installed:
            conflicts.append(
                {
                    "path": name,
                    "reason": "current project baseline differs from last-installed bytes",
                    "last_installed": last_installed,
                    "current": current,
                    "incoming": incoming[name],
                }
            )
        elif last_installed is None and current is not None and current != incoming[name]:
            conflicts.append(
                {
                    "path": name,
                    "reason": "existing baseline has no trusted last-installed state and differs from incoming",
                    "last_installed": None,
                    "current": current,
                    "incoming": incoming[name],
                }
            )
    return conflicts


def _run_original_inject(
    inject_script: Path,
    staged_project: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> tuple[Path, bytes, str]:
    (staged_project / ".trellis" / "spec").mkdir(parents=True, exist_ok=True)
    result = runner(
        [sys.executable, str(inject_script), "--project-root", str(staged_project), "--confirm"],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise GovernanceSyncError(
            "vendored frontend-hard-spec inject.py failed in staging: "
            + (result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}")
        )
    staged_frontend = staged_project / FRONTEND_RELATIVE
    if not staged_frontend.is_dir():
        raise GovernanceSyncError("vendored inject.py did not create the staged frontend baseline")
    unexpected = [
        path.relative_to(staged_project).as_posix()
        for path in staged_project.rglob("*")
        if path.is_file()
        and not (
            path.is_relative_to(staged_frontend)
            or path == staged_project / MANIFEST_RELATIVE
        )
    ]
    if unexpected:
        raise GovernanceSyncError("vendored inject.py wrote unexpected staged paths: " + ", ".join(unexpected))
    manifest_path = staged_project / MANIFEST_RELATIVE
    manifest_bytes = manifest_path.read_bytes() if manifest_path.is_file() else b""
    return staged_frontend, manifest_bytes, result.stdout


def governance_sync(
    package_root: Path,
    project_root: Path,
    confirm: bool = False,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    package_root = package_root.resolve()
    raw_project_root = project_root.expanduser().absolute()
    if raw_project_root.is_symlink():
        raise GovernanceSyncError(f"project root must not be a symlink: {raw_project_root}")
    project_root = raw_project_root.resolve()
    if not project_root.is_dir() or project_root == project_root.parent:
        raise GovernanceSyncError(f"unsafe or missing project root: {project_root}")

    package_errors = verify_package(package_root)
    if package_errors:
        raise GovernanceSyncError("PoMaster package verification failed: " + "; ".join(package_errors))

    inject_script = (
        package_root / "components" / "frontend-hard-spec" / "scripts" / "inject.py"
    )
    target = project_root / FRONTEND_RELATIVE
    overlay = project_root / OVERLAY_RELATIVE
    manifest_path = project_root / MANIFEST_RELATIVE
    state_path = target / BASELINE_STATE_NAME
    state = _load_state(state_path)
    manifest_before = manifest_path.read_bytes() if manifest_path.is_file() else None

    with tempfile.TemporaryDirectory(prefix="pomaster-governance-") as temporary:
        staging_project = Path(temporary) / "project"
        (staging_project / ".trellis" / "spec").mkdir(parents=True)
        if manifest_before is not None:
            staged_manifest = staging_project / MANIFEST_RELATIVE
            staged_manifest.parent.mkdir(parents=True, exist_ok=True)
            staged_manifest.write_bytes(manifest_before)
        staged_frontend, manifest_after, provider_stdout = _run_original_inject(
            inject_script, staging_project, runner
        )
        incoming = _managed_hashes(staged_frontend)
        _validate_incoming_baseline(incoming)
        conflicts = _check_drift(target, state, incoming)
        if conflicts:
            return {
                "ok": False,
                "dry_run": not confirm,
                "blocked": True,
                "project_root": str(project_root),
                "state_path": FRONTEND_RELATIVE.joinpath(BASELINE_STATE_NAME).as_posix(),
                "overlay_untouched": OVERLAY_RELATIVE.as_posix(),
                "conflicts": conflicts,
            }

        incoming_tree = collect_tree(staged_frontend)
        new_state = {
            "schema_version": 1,
            "provider": "frontend-hard-spec",
            "managed_root": FRONTEND_RELATIVE.as_posix(),
            "provider_tree_sha256": incoming_tree["tree_sha256"],
            "files": incoming,
        }
        state_bytes = (json.dumps(new_state, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        current_hashes = _managed_hashes(target) if target.is_dir() else {}
        state_before = state_path.read_bytes() if state_path.is_file() else None
        changed_files = sorted(name for name in incoming if current_hashes.get(name) != incoming[name])
        changed = bool(changed_files or state_before != state_bytes or manifest_before != manifest_after)
        report: dict[str, Any] = {
            "ok": True,
            "dry_run": not confirm,
            "blocked": False,
            "changed": changed,
            "changed_baseline_files": changed_files,
            "state_path": FRONTEND_RELATIVE.joinpath(BASELINE_STATE_NAME).as_posix(),
            "overlay_untouched": OVERLAY_RELATIVE.as_posix(),
            "provider_tree_sha256": incoming_tree["tree_sha256"],
            "provider_stdout": (provider_stdout or "").strip(),
        }
        if not confirm or not changed:
            return report

        target.parent.mkdir(parents=True, exist_ok=True)
        staged_target = Path(tempfile.mkdtemp(prefix=".frontend.governance-stage-", dir=target.parent))
        try:
            if target.is_dir():
                _copy_tree(target, staged_target)
            for source in sorted(staged_frontend.glob("*.md"), key=lambda item: item.name):
                shutil.copyfile(source, staged_target / source.name)
            (staged_target / BASELINE_STATE_NAME).write_bytes(state_bytes)

            def commit_manifest() -> None:
                try:
                    _write_bytes_atomic(manifest_path, manifest_after)
                    installed_state = _load_state(target / BASELINE_STATE_NAME)
                    if installed_state != new_state:
                        raise GovernanceSyncError("installed baseline state failed verification")
                    if _managed_hashes(target) != incoming:
                        raise GovernanceSyncError("installed baseline files failed post-write verification")
                except Exception:
                    _restore_file(manifest_path, manifest_before)
                    raise

            transactional_replace_directory(target, staged_target, commit_manifest)
        finally:
            if staged_target.exists():
                shutil.rmtree(staged_target)
        report["dry_run"] = False
        report["project_root"] = str(project_root)
        report["overlay_present_and_untouched"] = overlay.exists()
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--root", type=Path, default=default_root, help="PoMaster authoritative/published root")
    parser.add_argument("--confirm", action="store_true", help="Apply only after staging and drift checks pass")
    args = parser.parse_args()
    try:
        result = governance_sync(args.root, args.project_root, args.confirm)
    except (OSError, ValueError, RuntimeError, TreeHashError) as exc:
        result = {"ok": False, "dry_run": not args.confirm, "blocked": True, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
