#!/usr/bin/env python3
"""Safely install or update a PoMaster-managed hard-spec baseline.

The vendored provider's original ``inject.py`` is executed against a staging
project.  Its result is then applied to the real project only after a
last-installed/current/incoming hash comparison succeeds.  This preserves the
provider workflow while preventing it from overwriting locally drifted files.
The frontend provider remains the backward-compatible default.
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
from dataclasses import dataclass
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
PROVIDER_LOCK_NAME = ".provider-lock.json"
FRONTEND_RELATIVE = Path(".trellis") / "spec" / "frontend"
BACKEND_RELATIVE = Path(".trellis") / "spec" / "backend"
GUIDES_RELATIVE = Path(".trellis") / "spec" / "guides"
MANIFEST_RELATIVE = Path(".trellis") / "spec" / "spec-manifest.jsonl"
PROTOCOL_FILE_RE = re.compile(r"^\d{2,3}-[a-z0-9-]+-protocol\.md$")
FRONTEND_META_FILES = frozenset(
    {
        "meta/authority-and-priority.md",
        "meta/dev-checklist.md",
        "meta/global-prohibitions.md",
        "meta/lifecycle.md",
    }
)


class GovernanceSyncError(RuntimeError):
    """Raised when the managed baseline cannot be updated safely."""


@dataclass(frozen=True)
class ProviderDescriptor:
    component_id: str
    managed_relative: Path
    protected_relative: Path
    recursive: bool
    requires_provider_lock: bool = False

    @property
    def state_relative(self) -> Path:
        return self.managed_relative / BASELINE_STATE_NAME


PROVIDERS = {
    "frontend-hard-spec": ProviderDescriptor(
        component_id="frontend-hard-spec",
        managed_relative=FRONTEND_RELATIVE,
        protected_relative=GUIDES_RELATIVE,
        recursive=True,
        requires_provider_lock=True,
    ),
    "backend-hard-spec": ProviderDescriptor(
        component_id="backend-hard-spec",
        managed_relative=BACKEND_RELATIVE,
        protected_relative=GUIDES_RELATIVE,
        recursive=True,
        requires_provider_lock=True,
    ),
}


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


def _managed_hashes(managed_root: Path, *, recursive: bool) -> dict[str, str]:
    if not managed_root.exists():
        return {}
    if not managed_root.is_dir():
        raise GovernanceSyncError(f"managed baseline root is not a directory: {managed_root}")
    if not recursive:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(managed_root.glob("*.md"), key=lambda item: item.name)
            if path.is_file()
        }
    tree = collect_tree(managed_root)
    return {
        str(item["path"]): str(item["sha256"])
        for item in tree["files"]
        if item["path"] != BASELINE_STATE_NAME
    }


def _validate_frontend_baseline(incoming: dict[str, str]) -> None:
    """Validate the provider shape without freezing a protocol count.

    Provider-managed non-markdown files (.provider-lock.json, .pomaster-baseline.json)
    are excluded from the protocol/meta shape check - they are governed by the
    provider-lock byte-exact path, not the markdown catalog shape. The v12
    stacks/ overlays + profiles are likewise excluded from the flat-protocol
    name check (they carry "/" in their path and are validated by inject.py's
    overlay/profile parsers + the provider lock); only universal/*.md +
    meta/*.md names are shape-checked here.
    """
    if "index.md" not in incoming:
        raise GovernanceSyncError("incoming universal baseline is missing index.md")
    missing_meta = sorted(FRONTEND_META_FILES - set(incoming))
    if missing_meta:
        raise GovernanceSyncError(
            "incoming universal baseline is missing required meta files: "
            + ", ".join(missing_meta)
        )
    protocol_names = sorted(
        name
        for name in incoming
        if name != "index.md" and "/" not in name and not name.endswith(".json")
    )
    if not protocol_names:
        raise GovernanceSyncError("incoming universal baseline contains no protocols")
    invalid = [name for name in protocol_names if not PROTOCOL_FILE_RE.fullmatch(name)]
    # stacks/ overlay + profile files (structure v12) carry "/" in their path
    # and are governed byte-exact by the provider lock + their own frontmatter
    # validation in inject.py; exclude them from the flat-protocol shape check
    # so only universal/*.md + meta/*.md names are validated here.
    unexpected = sorted(
        name
        for name in (
            set(incoming)
            - {"index.md"}
            - set(protocol_names)
            - FRONTEND_META_FILES
            - {PROVIDER_LOCK_NAME, BASELINE_STATE_NAME}
        )
        if not name.startswith("stacks/")
    )
    invalid.extend(unexpected)
    if invalid:
        raise GovernanceSyncError(
            "incoming universal baseline contains unexpected markdown files: " + ", ".join(invalid)
        )


def _check_drift(
    state: dict[str, Any] | None,
    incoming: dict[str, str],
    current: dict[str, str],
    *,
    reject_untracked: bool,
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
                "current": current.get(name),
                "incoming": None,
            }
        )
    for name in sorted(incoming):
        current_digest = current.get(name)
        last_installed = previous.get(name)
        if last_installed is not None and current_digest != last_installed:
            conflicts.append(
                {
                    "path": name,
                    "reason": "current project baseline differs from last-installed bytes",
                    "last_installed": last_installed,
                    "current": current_digest,
                    "incoming": incoming[name],
                }
            )
        elif (
            last_installed is None
            and current_digest is not None
            and current_digest != incoming[name]
        ):
            conflicts.append(
                {
                    "path": name,
                    "reason": "existing baseline has no trusted last-installed state and differs from incoming",
                    "last_installed": None,
                    "current": current_digest,
                    "incoming": incoming[name],
                }
            )
    if reject_untracked:
        for name in sorted(set(current) - set(previous) - set(incoming)):
            conflicts.append(
                {
                    "path": name,
                    "reason": "current managed root contains an unexpected untracked file",
                    "last_installed": None,
                    "current": current[name],
                    "incoming": None,
                }
            )
    return conflicts


def _run_original_inject(
    descriptor: ProviderDescriptor,
    inject_script: Path,
    staged_project: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> tuple[Path, bytes | None, str]:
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
            f"vendored {descriptor.component_id} inject.py failed in staging: "
            + (result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}")
        )
    staged_managed = staged_project / descriptor.managed_relative
    if not staged_managed.is_dir():
        raise GovernanceSyncError(
            f"vendored inject.py did not create the staged {descriptor.component_id} baseline"
        )
    unexpected = [
        path.relative_to(staged_project).as_posix()
        for path in staged_project.rglob("*")
        if path.is_file()
        and not (
            path.is_relative_to(staged_managed)
            or path == staged_project / MANIFEST_RELATIVE
        )
    ]
    if unexpected:
        raise GovernanceSyncError("vendored inject.py wrote unexpected staged paths: " + ", ".join(unexpected))
    manifest_path = staged_project / MANIFEST_RELATIVE
    manifest_bytes = manifest_path.read_bytes() if manifest_path.is_file() else None
    return staged_managed, manifest_bytes, result.stdout


def _verify_backend_install(
    inject_script: Path,
    project_root: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]],
    managed_relative: Path = BACKEND_RELATIVE,
) -> dict[str, Any]:
    def run_verifier(verification_root: Path) -> dict[str, Any]:
        result = runner(
            [
                sys.executable,
                str(inject_script),
                "--project-root",
                str(verification_root),
                "--verify-installed",
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            raise GovernanceSyncError(
                "vendored backend-hard-spec verification failed: "
                + (result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}")
            )
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise GovernanceSyncError(
                "vendored backend-hard-spec verification returned invalid JSON"
            ) from exc
        if not isinstance(report, dict) or report.get("status") != "ok":
            raise GovernanceSyncError("vendored backend-hard-spec verification did not report ok")
        return report

    managed_root = project_root / managed_relative
    state_path = managed_root / BASELINE_STATE_NAME
    if not state_path.exists():
        return run_verifier(project_root)

    # The provider lock owns the provider catalog/runtime set, while PoMaster's
    # baseline state is intentionally outside that catalog. Verify an exact
    # staged view without the PoMaster state, then separately hash the real
    # managed tree in the governance transaction.
    with tempfile.TemporaryDirectory(prefix="pomaster-provider-verify-") as temporary:
        verification_root = Path(temporary) / "project"
        verification_target = verification_root / managed_relative
        verification_target.parent.mkdir(parents=True, exist_ok=True)
        _copy_tree(managed_root, verification_target)
        (verification_target / BASELINE_STATE_NAME).unlink()
        return run_verifier(verification_root)


def governance_sync(
    package_root: Path,
    project_root: Path,
    confirm: bool = False,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    provider: str = "frontend-hard-spec",
) -> dict[str, Any]:
    descriptor = PROVIDERS.get(provider)
    if descriptor is None:
        raise GovernanceSyncError(
            f"unsupported provider {provider!r}; expected one of {sorted(PROVIDERS)}"
        )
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
        package_root / "components" / descriptor.component_id / "scripts" / "inject.py"
    )
    target = project_root / descriptor.managed_relative
    protected_root = project_root / descriptor.protected_relative
    manifest_path = project_root / MANIFEST_RELATIVE
    state_path = target / BASELINE_STATE_NAME
    state = _load_state(state_path)
    if state is not None and (
        state.get("provider") != descriptor.component_id
        or state.get("managed_root") != descriptor.managed_relative.as_posix()
    ):
        raise GovernanceSyncError(
            f"baseline state does not belong to {descriptor.component_id}: {state_path}"
        )
    manifest_before = manifest_path.read_bytes() if manifest_path.is_file() else None

    with tempfile.TemporaryDirectory(prefix="pomaster-governance-") as temporary:
        staging_project = Path(temporary) / "project"
        (staging_project / ".trellis" / "spec").mkdir(parents=True)
        if manifest_before is not None:
            staged_manifest = staging_project / MANIFEST_RELATIVE
            staged_manifest.parent.mkdir(parents=True, exist_ok=True)
            staged_manifest.write_bytes(manifest_before)
        staged_managed, manifest_after, provider_stdout = _run_original_inject(
            descriptor, inject_script, staging_project, runner
        )
        incoming = _managed_hashes(staged_managed, recursive=descriptor.recursive)
        if descriptor.requires_provider_lock:
            _verify_backend_install(inject_script, staging_project, runner, descriptor.managed_relative)
            if ".provider-lock.json" not in incoming:
                raise GovernanceSyncError(
                    f"incoming {descriptor.component_id} baseline is missing .provider-lock.json"
                )
            if descriptor.component_id == "frontend-hard-spec":
                # provider-lock gives byte-exact hard lock; the frontend-baseline
                # shape check (index.md + meta + protocol-name) is still enforced
                # so a malformed provider catalog fails fast at sync time.
                _validate_frontend_baseline(incoming)
        else:
            _validate_frontend_baseline(incoming)
        current_hashes = (
            _managed_hashes(target, recursive=descriptor.recursive)
            if target.is_dir()
            else {}
        )
        if descriptor.component_id == "backend-hard-spec" and state is None and current_hashes:
            return {
                "ok": False,
                "dry_run": not confirm,
                "blocked": True,
                "migration_required": True,
                "provider": descriptor.component_id,
                "project_root": str(project_root),
                "state_path": descriptor.state_relative.as_posix(),
                "protected_root_untouched": descriptor.protected_relative.as_posix(),
                "existing_files": [
                    {"path": name, "current": current_hashes[name]}
                    for name in sorted(current_hashes)
                ],
                "conflicts": [
                    {
                        "path": name,
                        "reason": (
                            "existing backend baseline has no trusted PoMaster state; "
                            "migration preflight required"
                        ),
                        "last_installed": None,
                        "current": current_hashes[name],
                        "incoming": incoming.get(name),
                    }
                    for name in sorted(current_hashes)
                ],
            }
        conflicts = _check_drift(
            state,
            incoming,
            current_hashes,
            reject_untracked=descriptor.recursive,
        )
        if conflicts:
            return {
                "ok": False,
                "dry_run": not confirm,
                "blocked": True,
                "migration_required": False,
                "provider": descriptor.component_id,
                "project_root": str(project_root),
                "state_path": descriptor.state_relative.as_posix(),
                "protected_root_untouched": descriptor.protected_relative.as_posix(),
                "conflicts": conflicts,
            }

        incoming_tree = collect_tree(staged_managed)
        new_state = {
            "schema_version": 1,
            "provider": descriptor.component_id,
            "managed_root": descriptor.managed_relative.as_posix(),
            "provider_tree_sha256": incoming_tree["tree_sha256"],
            "files": incoming,
        }
        state_bytes = (json.dumps(new_state, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        state_before = state_path.read_bytes() if state_path.is_file() else None
        changed_files = sorted(name for name in incoming if current_hashes.get(name) != incoming[name])
        previous_files = state.get("files", {}) if state else {}
        newly_tracked_files = sorted(
            name
            for name in incoming
            if name not in previous_files and current_hashes.get(name) == incoming[name]
        )
        changed = bool(changed_files or state_before != state_bytes or manifest_before != manifest_after)
        report: dict[str, Any] = {
            "ok": True,
            "dry_run": not confirm,
            "blocked": False,
            "migration_required": False,
            "provider": descriptor.component_id,
            "changed": changed,
            "changed_baseline_files": changed_files,
            "newly_tracked_files": newly_tracked_files,
            "state_path": descriptor.state_relative.as_posix(),
            "protected_root_untouched": descriptor.protected_relative.as_posix(),
            "provider_tree_sha256": incoming_tree["tree_sha256"],
            "provider_stdout": (provider_stdout or "").strip(),
        }
        if not confirm or not changed:
            return report

        target.parent.mkdir(parents=True, exist_ok=True)
        staged_target = Path(
            tempfile.mkdtemp(
                prefix=f".{target.name}.governance-stage-",
                dir=target.parent,
            )
        )
        try:
            if descriptor.recursive:
                shutil.rmtree(staged_target)
                _copy_tree(staged_managed, staged_target)
            elif target.is_dir():
                _copy_tree(target, staged_target)
            if not descriptor.recursive:
                for source in sorted(staged_managed.glob("*.md"), key=lambda item: item.name):
                    shutil.copyfile(source, staged_target / source.name)
            (staged_target / BASELINE_STATE_NAME).write_bytes(state_bytes)

            def commit_manifest() -> None:
                try:
                    if manifest_after is not None and manifest_after != manifest_before:
                        _write_bytes_atomic(manifest_path, manifest_after)
                    installed_state = _load_state(target / BASELINE_STATE_NAME)
                    if installed_state != new_state:
                        raise GovernanceSyncError("installed baseline state failed verification")
                    if (
                        _managed_hashes(target, recursive=descriptor.recursive)
                        != incoming
                    ):
                        raise GovernanceSyncError("installed baseline files failed post-write verification")
                    if descriptor.requires_provider_lock:
                        _verify_backend_install(inject_script, project_root, runner, descriptor.managed_relative)
                except Exception:
                    _restore_file(manifest_path, manifest_before)
                    raise

            transactional_replace_directory(target, staged_target, commit_manifest)
        finally:
            if staged_target.exists():
                shutil.rmtree(staged_target)
        report["dry_run"] = False
        report["project_root"] = str(project_root)
        report["protected_root_present_and_untouched"] = protected_root.exists()
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--root", type=Path, default=default_root, help="PoMaster authoritative/published root")
    parser.add_argument(
        "--provider",
        choices=tuple(PROVIDERS),
        default="frontend-hard-spec",
        help="Managed provider; frontend-hard-spec remains the default",
    )
    parser.add_argument("--confirm", action="store_true", help="Apply only after staging and drift checks pass")
    args = parser.parse_args()
    try:
        result = governance_sync(
            args.root,
            args.project_root,
            args.confirm,
            provider=args.provider,
        )
    except (OSError, ValueError, RuntimeError, TreeHashError) as exc:
        result = {"ok": False, "dry_run": not args.confirm, "blocked": True, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
