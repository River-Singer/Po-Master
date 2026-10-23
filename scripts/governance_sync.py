#!/usr/bin/env python3
"""Optionally seed a project's hard-spec universal protocol set.

The vendored provider's original ``inject.py`` is executed against a staging
project; missing universal protocol files are then copied into the real project
one file at a time.

This is a **non-locking, non-destructive** tool.  ``.trellis/spec/frontend/`` and
``.trellis/spec/backend/`` are writable project spec directories: the provider
seeds the universal protocol starter set, and the project maintains its spec by
editing those numbered protocol files **in place**.  Re-running therefore only
fills in genuinely missing files - an existing protocol is never overwritten, so
project rules written into it survive.  Project-added files are likewise
untouched.  There is no immutable baseline, no ``.provider-lock.json`` /
``.pomaster-baseline.json`` state, and no drift block.

Pass ``refresh_protocols=True`` (CLI ``--refresh-protocols``) to deliberately
overwrite existing protocol files with current provider bytes, discarding
project edits to them.

The frontend provider remains the backward-compatible default.
"""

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
import re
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
from legal_advance import validate_retirements  # noqa: E402
from verify_directory_lock import verify_package  # noqa: E402


FRONTEND_RELATIVE = Path(".trellis") / "spec" / "frontend"
BACKEND_RELATIVE = Path(".trellis") / "spec" / "backend"
GUIDES_RELATIVE = Path(".trellis") / "spec" / "guides"
MANIFEST_RELATIVE = Path(".trellis") / "spec" / "spec-manifest.jsonl"
PROTOCOL_FILE_RE = re.compile(r"^\d{2,3}-[a-z0-9-]+-protocol\.md$")
FRONTEND_META_FILES = frozenset()

# P2-10 (PM-BE-08): provider files a project explicitly declares not applicable
# (retirement-ledger entries of kind provider_not_applicable, bound to the exact
# provider bytes).  A declared file is neither seeded nor reported as pending.
NOT_APPLICABLE_LEDGERS = {
    "backend-hard-spec": Path("outputs") / "backend" / "00_input" / "provider-not-applicable.yaml",
}

# Legacy consumer-side lock/state filenames. Writable-spec migration stopped
# producing these; they are only recognized so a re-seed can clean them up.
LEGACY_STATE_NAMES = (".pomaster-baseline.json", ".provider-lock.json")


class GovernanceSyncError(RuntimeError):
    """Raised when the provider protocol set cannot be re-seeded."""


@dataclass(frozen=True)
class ProviderDescriptor:
    component_id: str
    managed_relative: Path
    protected_relative: Path
    recursive: bool


PROVIDERS = {
    "frontend-hard-spec": ProviderDescriptor(
        component_id="frontend-hard-spec",
        managed_relative=FRONTEND_RELATIVE,
        protected_relative=GUIDES_RELATIVE,
        recursive=True,
    ),
    "backend-hard-spec": ProviderDescriptor(
        component_id="backend-hard-spec",
        managed_relative=BACKEND_RELATIVE,
        protected_relative=GUIDES_RELATIVE,
        recursive=True,
    ),
}


def _not_applicable_entries(
    project_root: Path, descriptor: ProviderDescriptor
) -> tuple[list[dict[str, Any]], str | None]:
    """Load and validate the provider not-applicable ledger (missing = empty)."""
    relative = NOT_APPLICABLE_LEDGERS.get(descriptor.component_id)
    if relative is None:
        return [], None
    path = project_root / relative
    if not path.is_file():
        return [], None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GovernanceSyncError(f"{relative.as_posix()} is unreadable: {exc}") from exc
    entries = document.get("entries") if isinstance(document, dict) else None
    if (
        not isinstance(document, dict)
        or document.get("document_type") != "provider-not-applicable-ledger"
        or not isinstance(entries, list)
    ):
        raise GovernanceSyncError(
            f"{relative.as_posix()} must be a provider-not-applicable-ledger with an entries list"
        )
    errors = validate_retirements(entries, lane="backend", actor=None)
    errors.extend(
        f"entries[{index}].kind must be provider_not_applicable"
        for index, entry in enumerate(entries)
        if isinstance(entry, dict) and entry.get("kind") != "provider_not_applicable"
    )
    if errors:
        raise GovernanceSyncError(f"{relative.as_posix()} is invalid: " + "; ".join(errors[:5]))
    return entries, relative.as_posix()


def _installed_provider_sha256(
    incoming: dict[str, str], current: dict[str, str], not_applicable: list[dict[str, Any]]
) -> str:
    """Digest of the provider files the project actually has installed + its NA ledger."""
    payload = {
        "installed": {name: current[name] for name in sorted(incoming) if name in current},
        "not_applicable": sorted(
            (str(entry["last_anchor"]["path"]), str(entry["last_anchor"]["provider_sha256"]))
            for entry in not_applicable
        ),
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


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


def _managed_hashes(managed_root: Path, *, recursive: bool) -> dict[str, str]:
    if not managed_root.exists():
        return {}
    if not managed_root.is_dir():
        raise GovernanceSyncError(f"spec root is not a directory: {managed_root}")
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
        if item["path"] not in LEGACY_STATE_NAMES
    }


def _validate_frontend_baseline(incoming: dict[str, str]) -> None:
    """Validate the flat no-frontmatter provider protocol shape.

    This checks the shape of the *incoming provider* protocol set only (index.md
    plus flat ``NN-*-protocol.md`` files), so a malformed provider catalog fails
    fast at re-seed time. It is never applied to the project's own spec files --
    the project may add any files it wants alongside the provider set.
    """
    if "index.md" not in incoming:
        raise GovernanceSyncError("incoming provider protocol set is missing index.md")
    protocol_names = sorted(
        name
        for name in incoming
        if name != "index.md" and "/" not in name and not name.endswith(".json")
    )
    if not protocol_names:
        raise GovernanceSyncError("incoming provider protocol set contains no protocols")
    invalid = [name for name in protocol_names if not PROTOCOL_FILE_RE.fullmatch(name)]
    unexpected = sorted(
        set(incoming)
        - {"index.md"}
        - set(protocol_names)
        - FRONTEND_META_FILES
        - set(LEGACY_STATE_NAMES)
    )
    invalid.extend(unexpected)
    if invalid:
        raise GovernanceSyncError(
            "incoming provider protocol set contains unexpected markdown files: " + ", ".join(invalid)
        )


def _apply_provider_files(
    staged_managed: Path,
    target: Path,
    incoming: dict[str, str],
    current: dict[str, str],
    *,
    refresh_protocols: bool = False,
    skip: frozenset[str] = frozenset(),
) -> list[str]:
    """Seed missing provider files into *target*; return the paths written.

    Non-destructive by default. The spec directory is writable and the project
    maintains its spec by editing the numbered protocol files IN PLACE, so an
    existing file is never overwritten - only genuinely missing files are seeded.
    A whole-directory replacement would also delete project-added files.

    ``refresh_protocols=True`` deliberately overwrites existing provider files
    with the current provider bytes, discarding project edits to them.
    """
    if target.exists() and target.is_symlink():
        raise GovernanceSyncError(f"spec target must not be a symlink: {target}")
    target.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for relative in sorted(incoming):
        if relative in skip:
            continue  # declared not applicable by the project
        existing = current.get(relative)
        if existing is not None and not refresh_protocols:
            continue
        if existing == incoming[relative]:
            continue
        source = staged_managed / relative
        destination = target / relative
        if source.is_symlink() or (destination.exists() and destination.is_symlink()):
            raise GovernanceSyncError(f"symlinked spec entry is not allowed: {relative}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_atomic(destination, source.read_bytes())
        written.append(relative)
    return written


def _remove_legacy_state(target: Path) -> list[str]:
    """Delete leftover pre-migration lock/state files; report what was removed."""
    removed: list[str] = []
    for name in LEGACY_STATE_NAMES:
        path = target / name
        if path.is_file() and not path.is_symlink():
            path.unlink()
            removed.append(name)
    return removed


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


def governance_sync(
    package_root: Path,
    project_root: Path,
    confirm: bool = False,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    provider: str = "frontend-hard-spec",
    refresh_protocols: bool = False,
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

    # check_sources=False: provenance_path 是开发机绝对路径，非开发机不存在；check_sources=True 是开发机
    # 本地校验、非 CI 契约。vendored bytes 完整性由 _verify_content_lock 始终守卫；源一致性留给 CLI 显式触发。
    package_errors = verify_package(package_root, check_sources=False)
    if package_errors:
        raise GovernanceSyncError("PoMaster package verification failed: " + "; ".join(package_errors))

    inject_script = (
        package_root / "components" / descriptor.component_id / "scripts" / "inject.py"
    )
    target = project_root / descriptor.managed_relative
    protected_root = project_root / descriptor.protected_relative
    manifest_path = project_root / MANIFEST_RELATIVE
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
        # Shape-check the incoming provider set so a malformed provider catalog
        # fails fast. The project's own spec files are never shape-checked.
        if descriptor.component_id == "frontend-hard-spec":
            _validate_frontend_baseline(incoming)
        current_hashes = (
            _managed_hashes(target, recursive=descriptor.recursive)
            if target.is_dir()
            else {}
        )

        incoming_tree = collect_tree(staged_managed)
        not_applicable, ledger_relative = _not_applicable_entries(project_root, descriptor)
        # An entry applies only to the exact provider bytes it was declared for;
        # a changed provider file is pending review again.
        declared = {
            str(entry["last_anchor"]["path"]): str(entry["last_anchor"]["provider_sha256"])
            for entry in not_applicable
        }
        not_applicable_files = sorted(
            name for name in incoming
            if name not in current_hashes and declared.get(name) == incoming[name]
        )
        # Provider files absent from the project: seeded on confirm.
        missing_files = sorted(
            name for name in incoming
            if name not in current_hashes and name not in not_applicable_files
        )
        # Provider files the project edited in place: preserved unless
        # refresh_protocols is explicitly requested.
        project_edited = sorted(
            name
            for name in incoming
            if name in current_hashes and current_hashes[name] != incoming[name]
        )
        # Files the project added alongside the provider set; always preserved.
        project_files = sorted(
            name
            for name in current_hashes
            if name not in incoming and name not in LEGACY_STATE_NAMES
        )
        legacy_state_present = sorted(
            name for name in LEGACY_STATE_NAMES if (target / name).is_file()
        )
        will_write = missing_files + (project_edited if refresh_protocols else [])
        changed = bool(will_write or legacy_state_present or manifest_before != manifest_after)
        report: dict[str, Any] = {
            "ok": True,
            "dry_run": not confirm,
            "blocked": False,
            "provider": descriptor.component_id,
            "changed": changed,
            "refresh_protocols": refresh_protocols,
            "seeded_missing_files": missing_files,
            "project_edited_protocols": project_edited,
            "changed_protocol_files": sorted(will_write),
            "preserved_project_files": project_files,
            "legacy_state_removed": legacy_state_present,
            "protected_root_untouched": descriptor.protected_relative.as_posix(),
            "provider_tree_sha256": incoming_tree["tree_sha256"],
            "installed_provider_sha256": _installed_provider_sha256(
                incoming, current_hashes, [
                    entry for entry in not_applicable
                    if str(entry["last_anchor"]["path"]) in not_applicable_files
                ],
            ),
            "not_applicable_files": not_applicable_files,
            "not_applicable_ledger": ledger_relative,
            "provider_stdout": (provider_stdout or "").strip(),
        }
        if not confirm or not changed:
            return report

        written = _apply_provider_files(
            staged_managed,
            target,
            incoming,
            current_hashes,
            refresh_protocols=refresh_protocols,
            skip=frozenset(not_applicable_files),
        )
        removed_legacy = _remove_legacy_state(target)
        try:
            if manifest_after is not None and manifest_after != manifest_before:
                _write_bytes_atomic(manifest_path, manifest_after)
            installed = _managed_hashes(target, recursive=descriptor.recursive)
            # Every provider file must now exist; edited ones legitimately differ.
            absent = sorted(
                name for name in incoming if name not in installed and name not in not_applicable_files
            )
            if absent:
                raise GovernanceSyncError(
                    "provider protocol files failed post-write verification: " + ", ".join(absent)
                )
        except Exception:
            _restore_file(manifest_path, manifest_before)
            raise

        report["dry_run"] = False
        report["written_files"] = written
        report["legacy_state_removed"] = removed_legacy
        report["project_root"] = str(project_root)
        report["protected_root_present_and_untouched"] = protected_root.exists()
        return report


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parents[1]
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--root", type=Path, default=default_root, help="PoMaster authoritative/published root")
    parser.add_argument(
        "--provider",
        choices=tuple(PROVIDERS),
        default="frontend-hard-spec",
        help="Provider whose protocol set is seeded; frontend-hard-spec remains the default",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Seed missing provider protocol files; existing and project-added files are preserved",
    )
    parser.add_argument(
        "--refresh-protocols",
        action="store_true",
        help=(
            "Overwrite existing protocol files with current provider bytes, "
            "discarding in-place project edits to them (default: never overwrite)"
        ),
    )
    args = parser.parse_args()
    try:
        result = governance_sync(
            args.root,
            args.project_root,
            args.confirm,
            provider=args.provider,
            refresh_protocols=args.refresh_protocols,
        )
    except (OSError, ValueError, RuntimeError, TreeHashError) as exc:
        result = {"ok": False, "dry_run": not args.confirm, "blocked": True, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
