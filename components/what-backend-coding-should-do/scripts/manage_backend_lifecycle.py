#!/usr/bin/env python3
"""Plan and execute the PoMaster backend lifecycle with durable journals."""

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
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Sequence


PACKAGE_ROOT = Path(__file__).resolve().parents[3]
ROOT_SCRIPTS = PACKAGE_ROOT / "scripts"
if str(ROOT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ROOT_SCRIPTS))

from governance_sync import governance_sync  # noqa: E402
from pomaster_transaction import (  # noqa: E402
    ACTIVE_STATES,
    JOURNAL_ROOT,
    LOCK_PATH,
    MaintenanceError,
    TransactionError,
    active_journals,
    build_maintenance_event,
    canonical,
    classify_maintenance_admission,
    detect_orphan_events,
    ensure_immutable_event,
    orphan_events_error,
    plan_id,
    safe_read_source,
    sha256,
    verify_event_chain_tip,
)
from legal_advance import (  # noqa: E402
    DEFAULT_FINGERPRINT_VERSIONS,
    FIXED_MINIMAL_RULES,
    REJUDGE_GATES,
    anchor_of,
    build_advance,
    build_rejudge,
    check_fingerprint_versions,
    is_default_actor,
    profile_patterns,
    strip_paths,
    validate_retirements,
)

# P2-10 (PM-BE-08): authority v2 binds the provider files the project actually
# installed (+ its not-applicable ledger) instead of the package provider tree,
# so a PoMaster upgrade that leaves installed files unchanged needs no rebind.
BACKEND_FINGERPRINT_VERSIONS: dict[str, int] = {"authority": 2, "facts": 1, "artifact": 1}
from evaluate_semantic_completeness import (  # noqa: E402
    WAIVABLE_CLOSEOUT_CHECKS,
    evaluate_semantic_completeness,
)

from backend_guide_contract import (  # noqa: E402
    GUIDES,
    PLACEHOLDER_RE,
    REQUIRED_ANATOMY_SOURCE_FILES,
    GuideContractError,
    _evidence_bindings,
    _migration_preflight,
    _relative_parts,
    _scope_fields,
    compile_guide,
    safe_project_path,
)
from evaluate_backend_gates import (  # noqa: E402
    BACKEND_REJUDGE_GATES,
    bp_binding,
    evaluate_backend_gates,
)
import content_rejudge  # noqa: E402  root scripts (P3-8)
from manage_backend_outputs import (  # noqa: E402
    MANAGED_SCAN_ROOTS,
    OutputPolicyError,
    _template_manifest,
    build_init_plan,
    validate_outputs,
)


TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
BACKEND_STATE_PATH = "outputs/backend/20_verified/08-current-state.yaml"
BACKEND_RECEIPT_ROOT = "outputs/backend/20_verified/receipts"
BACKEND_EVENT_ROOT = f"{BACKEND_RECEIPT_ROOT}/events"
BACKEND_EVENT_RECEIPT_ROOT = "outputs/backend/20_verified/maintenance-events"
BACKEND_SUBJECT_ID = "backend-anatomy"
BACKEND_RECEIVER_RECEIPTS = "outputs/handoffs/backend-to-frontend/sync-receipts"
CLOSEOUT_RECEIPT_ROOT = "outputs/.pomaster/closeout-receipts"
GUIDE_TARGETS = frozenset(spec.target for spec in GUIDES.values())
MIGRATION_ROOTS = (
    "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md",
    "outputs/BACKEND-ANATOMY.md",
    "outputs/backend-anatomy",
)
OUTPUT_PREFIXES = (
    "outputs/backend/",
    "outputs/handoffs/backend-to-bp/",
    "outputs/handoffs/backend-to-test/",
)
RUNTIME_SUFFIXES = (".maintenance.yaml",)
RECEIPT_SCOPE_LABELS = (
    "Trellis task",
    "review range",
    "repository revision",
    "BP baseline",
)
VERIFICATION_TIME_LABEL = "验证时间"


class BackendLifecycleError(ValueError):
    """Backend lifecycle inputs or persisted state are not current."""


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackendLifecycleError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise BackendLifecycleError(f"{path} must contain an object")
    return value


def _validate_scope(task_id: str, review_range: str) -> None:
    if not TASK_ID_RE.fullmatch(task_id):
        raise BackendLifecycleError("task_id must be a stable identifier")
    if not review_range.strip():
        raise BackendLifecycleError("review_range must be non-empty")


def _relative(value: str) -> PurePosixPath:
    pure = PurePosixPath(value)
    if (
        pure.is_absolute()
        or not pure.parts
        or "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise TransactionError(f"unsafe backend transaction target: {value!r}")
    return pure


def safe_backend_target(root: Path, relative: str, *, internal: bool = False) -> Path:
    """Resolve a backend-owned transaction target against an exact allowlist."""

    pure = _relative(relative)
    allowed = (
        relative.startswith(OUTPUT_PREFIXES)
        or relative.startswith(f"{CLOSEOUT_RECEIPT_ROOT}/")
        or relative in GUIDE_TARGETS
        or relative in MIGRATION_ROOTS
        or relative.startswith("outputs/backend-anatomy/")
        or (
            internal
            and (
                relative == LOCK_PATH
                or relative.startswith(f"{JOURNAL_ROOT}/")
            )
        )
    )
    if not allowed:
        raise TransactionError(f"backend transaction target is outside its write set: {relative!r}")
    root = root.resolve()
    target = root.joinpath(*pure.parts)
    try:
        target.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise TransactionError(f"backend transaction target escapes project root: {relative}") from exc
    current = root
    for part in pure.parts:
        current = current / part
        if current.exists() and (
            current.is_symlink()
            or (hasattr(current, "is_junction") and current.is_junction())
        ):
            raise TransactionError(f"linked backend transaction target is forbidden: {relative}")
    return target


def _write_journal(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(".stage")
    with stage.open("wb") as handle:
        handle.write(canonical(value))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(stage, path)


def _lock(root: Path) -> tuple[int, Path]:
    path = safe_backend_target(root, LOCK_PATH, internal=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise TransactionError(
            f"project writer lock is held; run pomaster.py --lane backend recover: {LOCK_PATH}"
        ) from exc
    os.write(descriptor, str(os.getpid()).encode("ascii"))
    os.fsync(descriptor)
    return descriptor, path


def commit_backend(
    root: Path,
    *,
    task_id: str,
    review_range: str,
    payloads: dict[str, bytes],
    source_generation_sha256: str,
    read_set_sha256: dict[str, str | None] | None = None,
    deletions: Iterable[str] = (),
) -> dict[str, Any]:
    """Commit backend outputs and exact guide targets using the root journal model."""

    root = root.resolve()
    deletion_set = set(deletions)
    overlap = sorted(deletion_set & set(payloads))
    if overlap:
        raise TransactionError("targets cannot be written and deleted together: " + ", ".join(overlap))
    ordered = sorted(set(payloads) | deletion_set)
    if BACKEND_STATE_PATH in ordered:
        ordered.remove(BACKEND_STATE_PATH)
        ordered.append(BACKEND_STATE_PATH)
    changed_writes = {
        relative: payload
        for relative, payload in payloads.items()
        if not safe_backend_target(root, relative).is_file()
        or safe_backend_target(root, relative).read_bytes() != payload
    }
    changed_deletions = {
        relative for relative in deletion_set if safe_backend_target(root, relative).is_file()
    }
    plan_payloads = dict(payloads)
    for relative in sorted(deletion_set):
        plan_payloads[relative] = b"<POMASTER-DELETE>"
    transaction_id, plan_sha = plan_id(task_id, review_range, plan_payloads)
    active = active_journals(root)
    if active:
        raise TransactionError(
            "active transaction requires recovery: " + ", ".join(str(path) for path in active)
        )

    if not changed_writes and not changed_deletions:
        descriptor = -1
        lock_path: Path | None = None
        try:
            descriptor, lock_path = _lock(root)
            target_paths = set(payloads) | deletion_set
            for relative, expected in sorted((read_set_sha256 or {}).items()):
                source = safe_read_source(root, relative)
                actual = _digest(source.read_bytes()) if source.is_file() else None
                if actual == expected:
                    continue
                is_target = relative in target_paths
                raise MaintenanceError(
                    "MAINTAIN_CONTENT_CONFLICT" if is_target else "MAINTAIN_EVIDENCE_DRIFT",
                    (
                        "backend target bytes changed after dry-run planning"
                        if is_target
                        else "backend source or evidence changed after planning"
                    ),
                    hash_type="artifact_sha256" if is_target else "facts_sha256",
                    conflict_object=relative,
                    expected=expected,
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun backend planning against the current bytes",
                )
            for relative, payload in sorted(payloads.items()):
                if relative in (read_set_sha256 or {}):
                    continue
                target = safe_backend_target(root, relative)
                actual = _digest(target.read_bytes()) if target.is_file() else None
                expected = _digest(payload)
                if actual != expected:
                    raise MaintenanceError(
                        "MAINTAIN_CONTENT_CONFLICT",
                        "backend target bytes changed while validating an already-current plan",
                        hash_type="artifact_sha256",
                        conflict_object=relative,
                        expected=expected,
                        actual=actual,
                        retryable=True,
                        recovery_action="rerun backend dry-run against the current target bytes",
                    )
            return {
                "committed": False,
                "decision": "already_current",
                "transaction_id": transaction_id,
                "changed_outputs": [],
                "deleted_outputs": [],
                "plan_sha256": plan_sha,
            }
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if lock_path is not None:
                lock_path.unlink(missing_ok=True)

    transaction_root = safe_backend_target(
        root, f"{JOURNAL_ROOT}/{transaction_id}", internal=True
    )
    journal_path = transaction_root / "journal.json"
    stage_root = transaction_root / "stage"
    backup_root = transaction_root / "backup"
    entries: list[dict[str, Any]] = []
    for index, relative in enumerate(ordered):
        if relative not in changed_writes and relative not in changed_deletions:
            continue
        target = safe_backend_target(root, relative)
        before = target.read_bytes() if target.is_file() else None
        operation = "delete" if relative in changed_deletions else "write"
        stage_relative: str | None = None
        after_sha: str | None = None
        if operation == "write":
            stage = stage_root / f"{index:04d}.payload"
            stage.parent.mkdir(parents=True, exist_ok=True)
            stage.write_bytes(changed_writes[relative])
            stage_relative = stage.relative_to(root).as_posix()
            after_sha = sha256(changed_writes[relative])
        before_sha = (
            (read_set_sha256 or {})[relative]
            if relative in (read_set_sha256 or {})
            else (sha256(before) if before is not None else None)
        )
        entries.append(
            {
                "path": relative,
                "operation": operation,
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "stage": stage_relative,
                "backup": (backup_root / f"{index:04d}.before").relative_to(root).as_posix(),
                "replaced": False,
                "backed_up": False,
            }
        )
    journal = {
        "schema_version": 1,
        "document_type": "pomaster-transaction-journal",
        "target_policy": "backend-lifecycle",
        "transaction_id": transaction_id,
        "task_id": task_id,
        "review_range": review_range,
        "plan_sha256": plan_sha,
        "source_generation_sha256": source_generation_sha256,
        "read_set_sha256": dict(sorted((read_set_sha256 or {}).items())),
        "current_state_path": BACKEND_STATE_PATH if BACKEND_STATE_PATH in payloads else None,
        "state": "staged",
        "entries": entries,
    }
    _write_journal(journal_path, journal)
    descriptor = -1
    lock_path: Path | None = None
    try:
        descriptor, lock_path = _lock(root)
        journal["state"] = "committing"
        _write_journal(journal_path, journal)
        target_paths = set(payloads) | deletion_set
        for relative, expected in sorted((read_set_sha256 or {}).items()):
            if relative in target_paths:
                continue
            source = safe_read_source(root, relative)
            actual = _digest(source.read_bytes()) if source.is_file() else None
            if actual != expected:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "backend source or evidence changed after planning",
                    hash_type="facts_sha256",
                    conflict_object=relative,
                    expected=expected,
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun backend planning against the current source and evidence bytes",
                )
        fail_after = int(os.environ.get("POMASTER_FAIL_AFTER_REPLACE", "-1"))
        for index, entry in enumerate(entries):
            target = safe_backend_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual != entry["before_sha256"]:
                raise MaintenanceError(
                    "MAINTAIN_CONTENT_CONFLICT",
                    "backend target bytes changed after dry-run planning",
                    hash_type="artifact_sha256",
                    conflict_object=entry["path"],
                    expected=entry["before_sha256"],
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun dry-run and merge or restore the conflicting target",
                )
            backup = safe_backend_target(root, entry["backup"], internal=True)
            backup.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                os.replace(target, backup)
                # Recorded before the install so a failed install still rolls
                # the prior bytes back instead of stranding them in the backup
                # root under a journal stamped "rolled_back".
                entry["backed_up"] = True
            if entry["operation"] == "write":
                target.parent.mkdir(parents=True, exist_ok=True)
                stage = safe_backend_target(root, entry["stage"], internal=True)
                os.replace(stage, target)
            entry["replaced"] = True
            _write_journal(journal_path, journal)
            if fail_after == index:
                raise TransactionError(f"injected failure after replace {index}")
        journal["state"] = "committed"
        _write_journal(journal_path, journal)
        shutil.rmtree(backup_root, ignore_errors=True)
        shutil.rmtree(stage_root, ignore_errors=True)
        return {
            "committed": True,
            "decision": "changed",
            "transaction_id": transaction_id,
            "changed_outputs": sorted(changed_writes),
            "deleted_outputs": sorted(changed_deletions),
            "plan_sha256": plan_sha,
        }
    except BaseException:
        for entry in reversed(entries):
            if not entry["replaced"] and not entry.get("backed_up"):
                continue
            target = safe_backend_target(root, entry["path"])
            backup = safe_backend_target(root, entry["backup"], internal=True)
            target.unlink(missing_ok=True)
            if backup.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
            entry["replaced"] = False
            entry["backed_up"] = False
        journal["state"] = "rolled_back"
        _write_journal(journal_path, journal)
        raise
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if lock_path is not None:
            lock_path.unlink(missing_ok=True)


def recover_backend(root: Path) -> dict[str, Any]:
    """Recover frontend-compatible or backend-extended PoMaster journals."""

    root = root.resolve()
    journals = active_journals(root)
    if not journals:
        (root / LOCK_PATH).unlink(missing_ok=True)
        return {"recovered": False, "decision": "nothing_to_recover", "journals": []}
    recovered: list[str] = []
    for journal_path in journals:
        journal = _read_json(journal_path)
        entries = journal.get("entries")
        if not isinstance(entries, list):
            raise TransactionError(f"invalid transaction entries: {journal_path}")
        unknown: list[str] = []
        for entry in entries:
            target = safe_backend_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual not in {entry.get("before_sha256"), entry.get("after_sha256")}:
                unknown.append(entry["path"])
        if unknown:
            raise TransactionError(
                "MANUAL_RECOVERY_REQUIRED: unknown target bytes: " + ", ".join(unknown)
            )
        state_relative = journal.get("current_state_path")
        fully_applied = bool(entries) and all(
            (
                not safe_backend_target(root, entry["path"]).exists()
                if entry.get("operation") == "delete"
                else (
                    safe_backend_target(root, entry["path"]).is_file()
                    and sha256(safe_backend_target(root, entry["path"]).read_bytes())
                    == entry.get("after_sha256")
                )
            )
            for entry in entries
        )
        state_committed = (
            state_relative is None
            or (
                safe_backend_target(root, state_relative).is_file()
                and any(
                    entry["path"] == state_relative
                    and sha256(safe_backend_target(root, state_relative).read_bytes())
                    == entry.get("after_sha256")
                    for entry in entries
                )
            )
        )
        if fully_applied and state_committed:
            journal["state"] = "committed"
        else:
            for entry in reversed(entries):
                target = safe_backend_target(root, entry["path"])
                backup = safe_backend_target(root, entry["backup"], internal=True)
                actual = sha256(target.read_bytes()) if target.is_file() else None
                if actual == entry.get("after_sha256") or (
                    entry.get("operation") == "delete" and actual is None
                ):
                    target.unlink(missing_ok=True)
                    if backup.is_file():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(backup, target)
            journal["state"] = "rolled_back"
        _write_journal(journal_path, journal)
        recovered.append(str(journal["transaction_id"]))
    (root / LOCK_PATH).unlink(missing_ok=True)
    return {"recovered": True, "decision": "recovered", "journals": recovered}


def _copy_subset(root: Path, staged: Path, overlay: dict[str, bytes]) -> None:
    for relative_root in MANAGED_SCAN_ROOTS:
        source = root.joinpath(*PurePosixPath(relative_root).parts)
        target = staged.joinpath(*PurePosixPath(relative_root).parts)
        if source.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target, symlinks=True)
    for relative, payload in overlay.items():
        if relative.startswith(OUTPUT_PREFIXES):
            target = staged.joinpath(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)


def _copy_evidence(root: Path, staged: Path) -> None:
    verified = staged / "outputs/backend/20_verified"
    if not verified.is_dir():
        return
    evidence_paths: set[str] = set()
    for source in sorted(verified.rglob("*.md")):
        if "/receipts/" in source.as_posix():
            continue
        for _evidence_class, raw_relative in _evidence_bindings(
            source.read_text(encoding="utf-8")
        ):
            relative = "/".join(_relative_parts(raw_relative.replace("\\", "/")))
            evidence_paths.add(relative)
    for relative in sorted(evidence_paths):
        source = root.joinpath(*PurePosixPath(relative).parts)
        target = staged.joinpath(*PurePosixPath(relative).parts)
        if not source.is_file():
            raise BackendLifecycleError(f"missing original backend evidence: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def _allowed_runtime_validation_issue(issue: str) -> bool:
    prefix = "受管输出只允许 Markdown 文档："
    if not issue.startswith(prefix):
        return False
    relative = issue[len(prefix) :]
    return (
        relative == BACKEND_STATE_PATH
        or (
            relative.startswith(f"{BACKEND_RECEIPT_ROOT}/")
            and relative.endswith(RUNTIME_SUFFIXES)
        )
        or (
            relative.startswith(f"{BACKEND_EVENT_ROOT}/")
            and relative.endswith(".yaml")
        )
        or (
            relative.startswith(f"{BACKEND_EVENT_RECEIPT_ROOT}/")
            and relative.endswith(".receipt.yaml")
        )
    )


def validate_runtime_outputs(root: Path, overlay: dict[str, bytes] | None = None) -> list[str]:
    """Run the component validator against a candidate tree plus runtime projections."""

    overlay = overlay or {}
    with tempfile.TemporaryDirectory(prefix="pomaster-backend-output-check-") as temporary:
        staged = Path(temporary) / "project"
        staged.mkdir()
        _copy_subset(root, staged, overlay)
        issues = validate_outputs(staged)
    return sorted(issue for issue in issues if not _allowed_runtime_validation_issue(issue))


def _guide_candidate(root: Path, kind: str, overlay: dict[str, bytes]) -> tuple[bytes, dict[str, Any]]:
    # The temporary project contains only active machine sources. Run the
    # migration gate against the real project first so staging cannot hide a
    # legacy path and accidentally permit canonical/legacy dual writes.
    _migration_preflight(root, GUIDES[kind])
    with tempfile.TemporaryDirectory(prefix=f"pomaster-backend-{kind}-") as temporary:
        staged = Path(temporary) / "project"
        staged.mkdir()
        _copy_subset(root, staged, overlay)
        if kind == "anatomy":
            _copy_evidence(root, staged)
        result = compile_guide(staged, kind, confirm=True)
        target = staged.joinpath(*PurePosixPath(GUIDES[kind].target).parts)
        return target.read_bytes(), result


def _guide_check(root: Path, kind: str) -> dict[str, Any]:
    try:
        return dict(compile_guide(root, kind, check=True))
    except (GuideContractError, OutputPolicyError, OSError, UnicodeError, ValueError) as exc:
        return {
            "mode": "check",
            "status": "blocked",
            "target": GUIDES[kind].target,
            "byte_identical": False,
            "error": str(exc),
        }


def _verification_scope(root: Path) -> dict[str, str]:
    snapshot = root / "outputs/backend/20_verified/00-verification-snapshot.md"
    if not snapshot.is_file():
        raise BackendLifecycleError("backend verification snapshot is missing")
    values = _scope_fields(snapshot.read_text(encoding="utf-8"))
    if len(values) != len(RECEIPT_SCOPE_LABELS) or any(
        PLACEHOLDER_RE.search(value) for value in values.values()
    ):
        raise BackendLifecycleError("backend verification snapshot scope is incomplete")
    return values


def _verification_time(root: Path) -> str:
    snapshot = root / "outputs/backend/20_verified/00-verification-snapshot.md"
    if not snapshot.is_file():
        raise BackendLifecycleError("backend verification snapshot is missing")
    text = snapshot.read_text(encoding="utf-8")
    match = re.search(
        rf"^- {VERIFICATION_TIME_LABEL}[：:]\s*(.+?)\s*$", text, flags=re.M
    )
    value = match.group(1).strip() if match else ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BackendLifecycleError(
            "backend verification snapshot requires a timezone-aware ISO-8601 验证时间"
        ) from exc
    if parsed.tzinfo is None or PLACEHOLDER_RE.search(value):
        raise BackendLifecycleError(
            "backend verification snapshot requires a timezone-aware ISO-8601 验证时间"
        )
    return value


def _source_bindings(root: Path) -> list[dict[str, str]]:
    bindings: list[dict[str, str]] = []
    for relative in sorted(REQUIRED_ANATOMY_SOURCE_FILES):
        path = root.joinpath(*PurePosixPath(relative).parts)
        if not path.is_file():
            raise BackendLifecycleError(f"missing verified backend source: {relative}")
        bindings.append({"path": relative, "sha256": _digest(path.read_bytes())})
    return bindings


def _scope_free_snapshot(raw: bytes) -> bytes:
    """Remove event provenance from the one verified snapshot facts source."""

    text = raw.decode("utf-8")
    for label in RECEIPT_SCOPE_LABELS:
        text = re.sub(
            rf"^- {re.escape(label)}[：:]\s*.+?\s*$\n?",
            "",
            text,
            flags=re.M,
        )
    text = re.sub(
        rf"^- {VERIFICATION_TIME_LABEL}[：:]\s*.+?\s*$\n?",
        "",
        text,
        flags=re.M,
    )
    return text.encode("utf-8")


def _authority_sha256(
    root: Path,
    *,
    scope: dict[str, str],
    provider_report: dict[str, Any],
    version: int | None = None,
) -> str:
    """Hash Backend-owned authority without maintenance task provenance.

    v1 (legacy, permanent) binds ``provider_tree_sha256``; v2 strips it by the
    ``backend-authority`` profile and binds ``installed_provider_sha256``.
    """
    if version is None:
        version = BACKEND_FINGERPRINT_VERSIONS["authority"]

    bindings: list[dict[str, str]] = []
    for relative_root in ("outputs/backend/00_input", "outputs/backend/10_planned"):
        source_root = root.joinpath(*PurePosixPath(relative_root).parts)
        if not source_root.is_dir():
            continue
        for path in sorted(source_root.rglob("*.md")):
            bindings.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "sha256": _digest(path.read_bytes()),
                }
            )
    if version == 1:
        return _digest(
            canonical(
                {
                    "bp_baseline": scope["BP baseline"],
                    "provider_tree_sha256": provider_report.get("provider_tree_sha256"),
                    "planned_authority": bindings,
                }
            )
        )
    value = {
        "bp_baseline": scope["BP baseline"],
        "provider_tree_sha256": provider_report.get("provider_tree_sha256"),
        "installed_provider_sha256": provider_report.get("installed_provider_sha256"),
        "planned_authority": bindings,
    }
    return _digest(canonical(strip_paths(value, profile_patterns("backend-authority", version))))


def _facts_bundle(root: Path) -> tuple[str, list[dict[str, str]]]:
    """Hash eight verified sources and their original evidence, task-independently."""

    verified: list[dict[str, str]] = []
    evidence: dict[tuple[str, str], dict[str, str]] = {}
    for relative in sorted(REQUIRED_ANATOMY_SOURCE_FILES):
        path = safe_project_path(root, relative)
        if not path.is_file():
            raise BackendLifecycleError(f"missing verified backend source: {relative}")
        raw = path.read_bytes()
        fact_raw = (
            _scope_free_snapshot(raw)
            if relative.endswith("/00-verification-snapshot.md")
            else raw
        )
        verified.append(
            {
                "role": "verified-source",
                "path": relative,
                "sha256": _digest(fact_raw),
            }
        )
        text = raw.decode("utf-8")
        for evidence_class, raw_relative in _evidence_bindings(text):
            canonical_relative = "/".join(
                _relative_parts(raw_relative.replace("\\", "/"))
            )
            evidence_path = safe_project_path(root, canonical_relative)
            if not evidence_path.is_file():
                raise BackendLifecycleError(
                    f"missing original backend evidence: {canonical_relative}"
                )
            role = f"evidence:{evidence_class or 'supplemental'}"
            evidence[(canonical_relative, role)] = {
                "role": role,
                "path": canonical_relative,
                "sha256": _digest(evidence_path.read_bytes()),
            }
    records = verified + [evidence[key] for key in sorted(evidence)]
    return _digest(canonical(records)), records


def _artifact_sha256(
    *,
    receipt_markdown_path: str,
    receipt_markdown: bytes,
    anatomy: bytes,
) -> str:
    records = [
        {
            "path": receipt_markdown_path,
            "sha256": _digest(receipt_markdown),
        },
        {
            "path": GUIDES["anatomy"].target,
            "sha256": _digest(anatomy),
        },
    ]
    return _digest(canonical(sorted(records, key=lambda item: item["path"])))


def _event_artifact_sha256(root: Path, event: dict[str, Any]) -> str | None:
    records: list[dict[str, str]] = []
    for binding in event.get("evidence", []):
        if not isinstance(binding, dict) or binding.get("role") not in {
            "active-verified-receipt",
            "backend-anatomy",
        }:
            continue
        relative = binding.get("path")
        if not isinstance(relative, str):
            continue
        path = safe_backend_target(root, relative)
        if not path.is_file():
            return None
        records.append({"path": relative, "sha256": _digest(path.read_bytes())})
    if len(records) != 2:
        return None
    return _digest(canonical(sorted(records, key=lambda item: item["path"])))


BACKEND_RECEIVER_RESPONSE = "outputs/handoffs/backend-to-frontend/response.yaml"
BACKEND_RECEIVER_MARKDOWN = "outputs/handoffs/backend-to-frontend/BACKEND-TO-FRONTEND.md"


def _receiver_receipt_trusted(root: Path, relative: str) -> str | None:
    """Return the current sha256 of a receiver receipt that an official recompile produced.

    Trusted means: the receipt is canonical JSON-compatible YAML and its
    ``compiled_hashes`` bind the *current* receiver response and Markdown bytes
    (the same rule ``manage_backend_contract_response._outputs_trusted`` uses).
    Hand-edited or orphaned receipt bytes are never trusted.
    """
    path = safe_read_source(root, relative)
    response = safe_read_source(root, BACKEND_RECEIVER_RESPONSE)
    markdown = safe_read_source(root, BACKEND_RECEIVER_MARKDOWN)
    if not (path.is_file() and response.is_file() and markdown.is_file()):
        return None
    payload = path.read_bytes()
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or payload not in {canonical(value), _pretty(value)}:
        return None
    hashes = value.get("compiled_hashes")
    if not isinstance(hashes, dict):
        return None
    if (
        hashes.get("response_sha256") != _digest(response.read_bytes())
        or hashes.get("markdown_sha256") != _digest(markdown.read_bytes())
    ):
        return None
    return _digest(payload)


def _pretty(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _persisted_backend_event(
    root: Path, *, receiver_drift: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """Load and verify the complete immutable chain ending at current-state.

    ``receiver_drift`` (P2-8, PM-BE-01): when a list is supplied, drifted
    receiver-receipt bindings are collected there instead of raising, so the
    caller can record a trusted official recompile as ``receipt_superseded``.
    """

    state_path = root / BACKEND_STATE_PATH
    state = _read_json(state_path) if state_path.is_file() else {}
    subject = state.get("subject_id")
    latest = state.get("latest_event_id")
    if latest is None:
        orphaned = detect_orphan_events(root, BACKEND_EVENT_ROOT)
        if orphaned:
            # P2-1: a missing/null current-state with immutable history is not a
            # legacy baseline; only an explicit takeover starts a new genesis.
            raise orphan_events_error(
                subject_id=BACKEND_SUBJECT_ID,
                state_path=BACKEND_STATE_PATH,
                event_root=BACKEND_EVENT_ROOT,
                orphaned=orphaned,
                takeover_command=(
                    "python <pomaster>/scripts/pomaster.py --project-root . --task-id <task> "
                    "--review-range <range> --actor <actor> --reason <reason> takeover"
                ),
            )
        return None
    if subject != BACKEND_SUBJECT_ID or not isinstance(latest, str):
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "backend current-state has no trusted subject/event identity",
            hash_type=None,
            conflict_object=BACKEND_STATE_PATH,
            expected=BACKEND_SUBJECT_ID,
            actual=str(subject),
            retryable=False,
            recovery_action="review the legacy state, then run an explicit takeover",
        )
    seen: set[str] = set()
    superseded: set[tuple[Any, Any]] = set()
    current_id: str | None = latest
    tip: dict[str, Any] | None = None
    while current_id is not None:
        if current_id in seen:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "backend maintenance event chain contains a cycle",
                hash_type=None,
                conflict_object=BACKEND_EVENT_ROOT,
                expected="acyclic previous_event_id chain",
                actual=current_id,
                retryable=False,
                recovery_action="restore the original immutable event chain",
            )
        seen.add(current_id)
        current = verify_event_chain_tip(
            root,
            event_root=BACKEND_EVENT_ROOT,
            latest_event_id=current_id,
        )
        assert current is not None
        if (
            current.get("component_id") != "what-backend-coding-should-do"
            or current.get("subject_id") != BACKEND_SUBJECT_ID
        ):
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "backend maintenance event has the wrong owner or subject",
                hash_type=None,
                conflict_object=f"{BACKEND_EVENT_ROOT}/{current_id}.yaml",
                expected=BACKEND_SUBJECT_ID,
                actual=str(current.get("subject_id")),
                retryable=False,
                recovery_action="restore the original immutable event bytes",
            )
        event_relative = f"{BACKEND_EVENT_ROOT}/{current_id}.yaml"
        event_receipt_relative = (
            f"{BACKEND_EVENT_RECEIPT_ROOT}/{current_id}.receipt.yaml"
        )
        event_receipt_path = safe_backend_target(root, event_receipt_relative)
        if not event_receipt_path.is_file():
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "immutable backend event receipt is missing",
                hash_type=None,
                conflict_object=event_receipt_relative,
                expected=current_id,
                actual=None,
                retryable=False,
                recovery_action="restore the immutable event receipt or perform an explicit takeover",
            )
        try:
            event_receipt = _read_json(event_receipt_path)
        except BackendLifecycleError as exc:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "immutable backend event receipt is unreadable",
                hash_type=None,
                conflict_object=event_receipt_relative,
                expected=current_id,
                actual=None,
                retryable=False,
                recovery_action="restore the immutable event receipt or perform an explicit takeover",
            ) from exc
        event_file = safe_backend_target(root, event_relative)
        if (
            event_receipt.get("event_id") != current_id
            or event_receipt.get("event_ref") != event_relative
            or event_receipt.get("event_sha256") != _digest(event_file.read_bytes())
        ):
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "immutable backend event receipt no longer matches its event",
                hash_type="event_sha256",
                conflict_object=event_receipt_relative,
                expected=_digest(event_file.read_bytes()),
                actual=str(event_receipt.get("event_sha256")),
                retryable=False,
                recovery_action="restore the original immutable event receipt bytes",
            )
        # A later event's receipt_superseded entry retires the older binding it names.
        for retirement in current.get("retirements", []) or []:
            if isinstance(retirement, dict) and retirement.get("kind") == "receipt_superseded":
                anchor = retirement.get("last_anchor") if isinstance(retirement.get("last_anchor"), dict) else {}
                superseded.add((anchor.get("path"), anchor.get("sha256")))
        for binding in current.get("evidence", []):
            if not isinstance(binding, dict) or binding.get("role") != "receiver-binding":
                continue
            if (binding.get("path"), binding.get("sha256")) in superseded:
                continue
            relative = binding.get("path")
            expected_sha = binding.get("sha256")
            if not isinstance(relative, str) or not isinstance(expected_sha, str):
                raise MaintenanceError(
                    "MAINTAIN_EVENT_COLLISION",
                    "immutable backend event contains an invalid receiver binding",
                    hash_type=None,
                    conflict_object=event_relative,
                    expected="receiver path and sha256",
                    actual=str(binding),
                    retryable=False,
                    recovery_action="restore the original immutable backend event bytes",
                )
            receiver_path = safe_read_source(root, relative)
            actual_sha = (
                _digest(receiver_path.read_bytes()) if receiver_path.is_file() else None
            )
            if actual_sha != expected_sha and receiver_drift is not None:
                if not any(item["path"] == relative for item in receiver_drift):
                    receiver_drift.append({"path": relative, "sha256": expected_sha, "actual": actual_sha})
                continue
            if actual_sha != expected_sha:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "backend receiver receipt bound by immutable history has drifted",
                    hash_type="facts_sha256",
                    conflict_object=relative,
                    expected=expected_sha,
                    actual=actual_sha,
                    retryable=False,
                    recovery_action="restore the exact receiver receipt bytes or perform an explicit takeover",
                )
        if tip is None:
            tip = current
        previous = current.get("previous_event_id")
        if previous is not None and not isinstance(previous, str):
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "backend maintenance event predecessor is invalid",
                hash_type=None,
                conflict_object=f"{BACKEND_EVENT_ROOT}/{current_id}.yaml",
                expected="event id or null",
                actual=str(previous),
                retryable=False,
                recovery_action="restore the original immutable event bytes",
            )
        current_id = previous
    return tip


def _event_evidence(
    *,
    scope: dict[str, str],
    fact_records: list[dict[str, str]],
    receipt_markdown_path: str,
    receipt_markdown: bytes,
    anatomy: bytes,
    receiver_bindings: list[dict[str, str]],
) -> list[dict[str, str]]:
    records = list(fact_records)
    records.append(
        {
            "role": "verification-scope",
            "path": "outputs/backend/20_verified/00-verification-snapshot.md",
            "sha256": _digest(canonical(scope)),
            "repository_revision": scope["repository revision"],
            "bp_baseline": scope["BP baseline"],
        }
    )
    records.extend(
        [
            {
                "role": "active-verified-receipt",
                "path": receipt_markdown_path,
                "sha256": _digest(receipt_markdown),
            },
            {
                "role": "backend-anatomy",
                "path": GUIDES["anatomy"].target,
                "sha256": _digest(anatomy),
            },
        ]
    )
    records.extend(
        {
            "role": "receiver-binding",
            "path": item["path"],
            "sha256": item["sha256"],
        }
        for item in receiver_bindings
    )
    return sorted(
        records,
        key=lambda item: (item.get("role", ""), item.get("path", "")),
    )


def _backend_read_set_sha256(
    root: Path,
    *,
    target_paths: Iterable[str] = (),
) -> dict[str, str | None]:
    """Return exact raw bytes read by Backend planning for transaction CAS."""

    result: dict[str, str | None] = {}
    scan_roots = [
        *MANAGED_SCAN_ROOTS,
        BACKEND_RECEIVER_RECEIPTS,
        ".trellis/spec/backend",
        ".trellis/spec/guides/backend",
    ]
    for relative_root in scan_roots:
        source_root = safe_read_source(root, relative_root)
        if not source_root.is_dir():
            continue
        for path in sorted(source_root.rglob("*")):
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                result[relative] = _digest(path.read_bytes())
    for relative in sorted(REQUIRED_ANATOMY_SOURCE_FILES):
        source = safe_read_source(root, relative)
        if not source.is_file():
            continue
        for _evidence_class, raw_relative in _evidence_bindings(
            source.read_text(encoding="utf-8")
        ):
            evidence_relative = "/".join(
                _relative_parts(raw_relative.replace("\\", "/"))
            )
            evidence = safe_read_source(root, evidence_relative)
            result[evidence_relative] = (
                _digest(evidence.read_bytes()) if evidence.is_file() else None
            )
    for relative in sorted(set(target_paths)):
        source = safe_read_source(root, relative)
        result[relative] = _digest(source.read_bytes()) if source.is_file() else None
    return dict(sorted(result.items()))


def _backend_versioned_anchor(
    root: Path,
    previous: dict[str, Any] | None,
    versions: dict[str, int],
    *,
    scope: dict[str, str],
    provider_report: dict[str, Any],
    authority: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Restate a v1 authority anchor in v2 only when v1 still matches (contract §3.4)."""
    if previous is None:
        return None, None
    declared = previous.get("fingerprint_versions")
    previous_versions = {**DEFAULT_FINGERPRINT_VERSIONS, **(declared if isinstance(declared, dict) else {})}
    errors = check_fingerprint_versions(previous_versions, versions)
    if errors:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "backend fingerprint versions would fall back",
            hash_type=None,
            conflict_object=BACKEND_SUBJECT_ID,
            expected=json.dumps(previous_versions, sort_keys=True),
            actual=json.dumps(versions, sort_keys=True),
            retryable=False,
            recovery_action="run maintenance with a PoMaster release that writes the chain's fingerprint versions",
            reason_code="FINGERPRINT_DOWNGRADE",
            details={"errors": errors},
        )
    after = previous.get("after")
    old_version, new_version = previous_versions["authority"], versions["authority"]
    if old_version == new_version or not isinstance(after, dict):
        return previous, None
    old_value = _authority_sha256(root, scope=scope, provider_report=provider_report, version=old_version)
    if old_value != after.get("authority_sha256"):
        # A v1 mismatch is never laundered by v2: admission still says rebind.
        return previous, None
    restated = json.loads(json.dumps(previous))
    restated["after"] = {**after, "authority_sha256": authority}
    restated["fingerprint_versions"] = dict(versions)
    return restated, {
        "layer": "authority",
        "from": old_version,
        "to": new_version,
        "v1_anchor": old_value,
        "v1_matched": True,
    }


def _backend_artifact_boundary(
    root: Path, previous: dict[str, Any], *, planned: dict[str, bytes]
) -> tuple[str | None, bool]:
    """Judge the Anatomy/receipt artifacts on disk against the previous event (P2-9, PM-BE-07).

    Returns ``(observed_artifact, recompute_equal)``.  When every artifact on
    disk equals either the bytes the previous event bound or the deterministic
    ``_guide_candidate`` output planned now (a separately run compiler), the
    previous artifact is reported so admission continues (``recompute-equal``).
    Anything else is the raw disk value and stays a content conflict.
    """
    expected = previous.get("after", {}).get("artifact_sha256") if isinstance(previous.get("after"), dict) else None
    observed = _event_artifact_sha256(root, previous)
    if observed == expected:
        return observed, False
    bound = {
        binding.get("path"): binding.get("sha256")
        for binding in previous.get("evidence", [])
        if isinstance(binding, dict) and binding.get("role") in {"active-verified-receipt", "backend-anatomy"}
    }
    for relative, recorded in bound.items():
        if not isinstance(relative, str):
            return observed, False
        path = safe_backend_target(root, relative)
        actual = _digest(path.read_bytes()) if path.is_file() else None
        candidate = planned.get(relative)
        if actual == recorded:
            continue
        if candidate is not None and actual == _digest(candidate):
            continue
        return observed, False
    return expected, True


def _changed_fact_paths(previous: dict[str, Any], fact_records: list[dict[str, str]]) -> list[str]:
    old = {
        (item.get("role"), item.get("path")): item.get("sha256")
        for item in previous.get("evidence", [])
        if isinstance(item, dict)
    }
    return sorted({
        str(item["path"])
        for item in fact_records
        if old.get((item.get("role"), item.get("path"))) != item.get("sha256")
    })


_CLAIM_ID_RE = re.compile(r"claim_id[：:]\s*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)")


def _backend_advance(
    root: Path,
    *,
    previous: dict[str, Any],
    after: dict[str, str],
    fact_records: list[dict[str, str]],
    actor: str,
    reason: str,
) -> dict[str, Any]:
    """ADVANCE section for a backend facts change (re-judgement: B0-B7 gates)."""
    changed = _changed_fact_paths(previous, fact_records)
    affected: set[str] = set()
    # Claims of every verified source that changed or cites a changed evidence file.
    for relative in sorted(REQUIRED_ANATOMY_SOURCE_FILES):
        path = safe_project_path(root, relative)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if relative in changed or any(f"`{item}`" in text for item in changed):
            affected.update(_CLAIM_ID_RE.findall(text))
    gate_report = evaluate_backend_gates(root)
    early = [gate for gate in gate_report.get("blocked_gates", []) if gate in ("B0", "B1", "B2")]
    late = [gate for gate in gate_report.get("blocked_gates", []) if gate not in ("B0", "B1", "B2")]
    rows = [{
        "gate": REJUDGE_GATES["backend"][0],
        "result": "DENY" if early else "PASS",
        "blocking": len(early),
        "inherited": len(late),
        "triggers": changed,
        "findings": sorted(gate_report.get("semantic_blockers", [])),
    }]
    # P3-8 (PM-BE-06): the content gates of the verified maps this advance
    # changed.  A finding blocks only when it lies in a changed map; findings in
    # untouched maps are inherited debt (counted, never a deadlock).
    content = {"gates_run": [], "violations": []}
    if BACKEND_REJUDGE_GATES is not None:
        selection = content_rejudge.select(BACKEND_REJUDGE_GATES, changed)
        content = content_rejudge.run(
            BACKEND_REJUDGE_GATES,
            selection,
            content_rejudge.GateContext(root=root, changed_paths=frozenset(changed)),
        )
        rows.extend(content["gates_run"])
    rejudge = build_rejudge(
        rows,
        rules_version=content_rejudge.RULES_VERSION if content["gates_run"] else FIXED_MINIMAL_RULES,
        changed_paths=changed,
    )
    if rejudge["verdict"] != "PASS":
        denied = sorted(row["gate"] for row in rows if row["result"] != "PASS")
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "backend re-judgement of the advanced facts did not pass",
            hash_type="facts_sha256",
            conflict_object=BACKEND_SUBJECT_ID,
            expected="PASS",
            actual=rejudge["verdict"],
            retryable=False,
            recovery_action="repair the blocked backend gates or the cited coordinates and rerun maintain",
            reason_code="ADVANCE_REJUDGE_FAILED",
            details={
                "blocked_gates": early,
                "denied_gates": denied,
                "findings": sorted(item["message"] for item in content["violations"]),
            },
        )
    return build_advance(
        basis="explicit-evidence",
        actor=actor,
        reason=reason,
        evidence_refs=[f"{item['path']}#sha256={item['sha256']}" for item in fact_records if item["path"] in changed]
        or [f"{item['path']}#sha256={item['sha256']}" for item in fact_records],
        evidence_sha256=_digest(canonical(fact_records)),
        old_anchor=anchor_of(previous.get("after"), previous.get("fingerprint_versions")),
        new_anchor=anchor_of(after, previous.get("fingerprint_versions")),
        affected_ids=sorted(affected) or ["BACKEND-FACTS"],
        rejudge=rejudge,
    )


def _maintenance_event(
    root: Path,
    *,
    command: str,
    task_id: str,
    review_range: str,
    actor: str,
    reason: str,
    maintained_at: str,
    provider_report: dict[str, Any],
    scope: dict[str, str],
    receipt_markdown_path: str,
    receipt_markdown: bytes,
    anatomy: bytes,
    receiver_bindings: list[dict[str, str]],
    allow_rebind: bool = False,
    allow_takeover: bool = False,
    actor_explicit: bool = False,
    reason_explicit: bool = False,
) -> tuple[str, bytes, dict[str, Any], dict[str, str], str]:
    receiver_drift: list[dict[str, Any]] = []
    try:
        previous = _persisted_backend_event(root, receiver_drift=receiver_drift)
    except MaintenanceError as exc:
        if allow_takeover and exc.code in {
            "MAINTAIN_TAKEOVER_REQUIRED",
            "MAINTAIN_EVIDENCE_DRIFT",
        }:
            previous = None
        else:
            raise
    orphaned_event_ids = (
        detect_orphan_events(root, BACKEND_EVENT_ROOT) if previous is None and allow_takeover else []
    )
    retirements = _receiver_retirements(root, receiver_drift, actor=actor)
    versions = dict(BACKEND_FINGERPRINT_VERSIONS)
    authority = _authority_sha256(root, scope=scope, provider_report=provider_report)
    previous, transition = _backend_versioned_anchor(
        root, previous, versions, scope=scope, provider_report=provider_report, authority=authority,
    )
    facts, fact_records = _facts_bundle(root)
    artifact = _artifact_sha256(
        receipt_markdown_path=receipt_markdown_path,
        receipt_markdown=receipt_markdown,
        anatomy=anatomy,
    )
    after = {
        "authority_sha256": authority,
        "facts_sha256": facts,
        "artifact_sha256": artifact,
    }
    evidence = _event_evidence(
        scope=scope,
        fact_records=fact_records,
        receipt_markdown_path=receipt_markdown_path,
        receipt_markdown=receipt_markdown,
        anatomy=anatomy,
        receiver_bindings=receiver_bindings,
    )
    reason = reason.strip()
    actor = actor.strip()
    command_prefix = f"backend-{command}:"
    advance_section = None
    recompute_equal = False
    if previous is not None:
        previous_after = previous.get("after")
        if (
            transition is None  # a restated legacy anchor is never replayed as-is
            and previous.get("event_type", "").startswith(command_prefix)
            and previous.get("task_id") == task_id
            and previous.get("review_range") == review_range
            and previous.get("actor") == actor
            and previous.get("reason") == reason
            and previous.get("maintained_at") == maintained_at
            and previous.get("evidence") == evidence
            and previous_after == after
        ):
            relative, payload, _created = ensure_immutable_event(
                root,
                event_root=BACKEND_EVENT_ROOT,
                event=previous,
            )
            return relative, payload, previous, after, "already_current"
        observed_artifact, recompute_equal = _backend_artifact_boundary(
            root, previous, planned={receipt_markdown_path: receipt_markdown, GUIDES["anatomy"].target: anatomy},
        )
        observed = {
            "authority_sha256": authority,
            # Facts are permitted to advance only through this fully validated
            # component flow; the prior trusted facts remain the admission base.
            "facts_sha256": (
                previous_after.get("facts_sha256")
                if isinstance(previous_after, dict)
                else None
            ),
            "artifact_sha256": observed_artifact,
        }
        admission = classify_maintenance_admission(
            subject_id=BACKEND_SUBJECT_ID,
            previous_event=previous,
            observed=observed,
            allow_rebind=allow_rebind,
        )
        if allow_takeover:
            raise BackendLifecycleError(
                "backend takeover is only valid when no trusted event chain can be loaded"
            )
        if allow_rebind and admission != "rebind":
            raise BackendLifecycleError(
                "backend rebind requires an actual authority_sha256 change"
            )
        before = dict(previous_after) if isinstance(previous_after, dict) else observed
        advance_section: dict[str, Any] | None = None
        if before.get("facts_sha256") != facts:
            # P2-9 (PM-BE-05): a facts change is an evidence-advance with an
            # immutable ADVANCE section, never an anonymous "facts-change".
            if not (actor_explicit and reason_explicit):
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "backend verified facts changed without an explicit actor and reason",
                    hash_type="facts_sha256",
                    conflict_object=BACKEND_SUBJECT_ID,
                    expected=str(before.get("facts_sha256")),
                    actual=facts,
                    retryable=False,
                    recovery_action="rerun backend maintain with an explicit --actor and --reason",
                    reason_code="ADVANCE_EVIDENCE_REQUIRED",
                    details={
                        "actor_explicit": actor_explicit,
                        "reason_explicit": reason_explicit,
                        "changed_paths": _changed_fact_paths(previous, fact_records)[:50],
                    },
                    recovery_commands=[
                        "python <pomaster>/scripts/pomaster.py --project-root . --lane backend "
                        f"--task-id {task_id} --review-range {review_range} "
                        "--actor <actor> --reason <reason> --confirm maintain",
                    ],
                )
            advance_section = _backend_advance(
                root,
                previous=previous,
                after=after,
                fact_records=fact_records,
                actor=actor,
                reason=reason,
            )
            event_kind = "rebind" if admission == "rebind" else "evidence-advance"
        else:
            event_kind = admission
    else:
        existing_anatomy = root.joinpath(*PurePosixPath(GUIDES["anatomy"].target).parts)
        existing_receipt = root.joinpath(*PurePosixPath(receipt_markdown_path).parts)
        before = {
            "authority_sha256": authority,
            "facts_sha256": facts,
            "artifact_sha256": (
                _artifact_sha256(
                    receipt_markdown_path=receipt_markdown_path,
                    receipt_markdown=existing_receipt.read_bytes(),
                    anatomy=existing_anatomy.read_bytes(),
                )
                if existing_receipt.is_file() and existing_anatomy.is_file()
                else None
            ),
        }
        event_kind = classify_maintenance_admission(
            subject_id=BACKEND_SUBJECT_ID,
            previous_event=None,
            observed=before,
            allow_takeover=allow_takeover,
        )
        if allow_rebind:
            raise BackendLifecycleError(
                "backend rebind requires a trusted predecessor event"
            )
    compatibility_view = f"{BACKEND_RECEIPT_ROOT}/{task_id}.maintenance.yaml"
    anatomy_target = root.joinpath(*PurePosixPath(GUIDES["anatomy"].target).parts)
    domain_outputs = (
        [GUIDES["anatomy"].target]
        if (
            (not anatomy_target.is_file() or anatomy_target.read_bytes() != anatomy)
            and event_kind in {
                "evidence-advance",
                "legacy-baseline-observed",
                "rebind",
                "takeover",
            }
        )
        else []
    )
    # P3-9 (PM-BE-04): a BP change that touches no consumed BP ID is a
    # provenance-advance on the backend side; the event records the binding.
    binding = bp_binding(root)
    event = build_maintenance_event(
        component_id="what-backend-coding-should-do",
        subject_id=BACKEND_SUBJECT_ID,
        previous_event_id=previous.get("event_id") if previous else None,
        task_id=task_id,
        review_range=review_range,
        actor=actor,
        reason=reason,
        maintained_at=maintained_at,
        event_type=f"{command_prefix}{event_kind}",
        before=before,
        after=after,
        evidence=evidence,
        changed_outputs=domain_outputs,
        compatibility_view=compatibility_view,
        extra_fields={
            **(
                {"orphaned_event_ids": orphaned_event_ids}
                if event_kind == "takeover" and orphaned_event_ids
                else {}
            ),
            **({"retirements": retirements} if retirements else {}),
            **({"advance": advance_section} if advance_section is not None else {}),
            **(
                {"fingerprint_versions": versions}
                if versions != DEFAULT_FINGERPRINT_VERSIONS
                else {}
            ),
            **({"transition": transition} if transition is not None else {}),
            **({"bp_binding": binding} if binding["verdict"] == "UNAFFECTED" else {}),
            **(
                {"boundary": {"kind": "recompute-equal", "checked_against": "previous-event-after"}}
                if recompute_equal
                else {}
            ),
        } or None,
    )
    relative, payload, _created = ensure_immutable_event(
        root,
        event_root=BACKEND_EVENT_ROOT,
        event=event,
    )
    return relative, payload, event, after, event_kind


def _receiver_retirements(
    root: Path, receiver_drift: list[dict[str, Any]], *, actor: str
) -> list[dict[str, Any]]:
    """Turn drifted receiver bindings into ``receipt_superseded`` ledger entries.

    Only an official recompile (a canonical receipt whose compiled hashes bind
    the current receiver response and Markdown) is retired; any other drift is
    still ``MAINTAIN_EVIDENCE_DRIFT``.
    """
    entries: list[dict[str, Any]] = []
    for drift in receiver_drift:
        relative = str(drift["path"])
        trusted = _receiver_receipt_trusted(root, relative)
        if trusted is None or trusted != drift.get("actual"):
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "backend receiver receipt bound by immutable history has drifted",
                hash_type="facts_sha256",
                conflict_object=relative,
                expected=str(drift.get("sha256")),
                actual=str(drift.get("actual")),
                retryable=False,
                recovery_action="restore the exact receiver receipt bytes or perform an explicit takeover",
            )
        token = _digest(relative.encode("utf-8"))[:16].upper()
        entries.append({
            "id": f"RECEIVER-RECEIPT-{token}",
            "kind": "receipt_superseded",
            "reason": "official receiver recompile superseded the bound receiver receipt",
            "actor": actor,
            "replacement_id": f"{relative}#sha256={trusted}",
            "last_anchor": {"path": relative, "sha256": drift.get("sha256")},
        })
    errors = validate_retirements(entries, lane="backend", actor=actor)
    if errors:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "receiver receipt retirement is invalid",
            hash_type=None,
            conflict_object=BACKEND_RECEIVER_RECEIPTS,
            expected="valid receipt_superseded entries",
            actual="; ".join(errors[:5]),
            retryable=False,
            recovery_action="rerun the receiver compile and maintenance with an explicit actor",
            reason_code="RETIREMENT_INVALID",
            details={"errors": errors[:50]},
        )
    return entries


def _verified_receipt_markdown(
    root: Path, task_id: str, review_range: str
) -> tuple[str, bytes, dict[str, str], list[dict[str, str]]]:
    scope = _verification_scope(root)
    if scope["Trellis task"] != task_id:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "backend verification snapshot task does not match the current event",
            hash_type=None,
            conflict_object="outputs/backend/20_verified/00-verification-snapshot.md",
            expected=task_id,
            actual=scope["Trellis task"],
            retryable=False,
            recovery_action="regenerate the verification snapshot and evidence for the current task",
        )
    if scope["review range"] != review_range:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "backend verification snapshot review range does not match the current event",
            hash_type=None,
            conflict_object="outputs/backend/20_verified/00-verification-snapshot.md",
            expected=review_range,
            actual=scope["review range"],
            retryable=False,
            recovery_action="regenerate the verification snapshot and evidence for the current review range",
        )
    bindings = _source_bindings(root)
    basis = _digest(canonical({"scope": scope, "sources": bindings}))
    relative = f"{BACKEND_RECEIPT_ROOT}/{task_id}.verified.md"
    lines = [
        "# 后端维护验证收据",
        "",
        "- 状态：verified",
        f"- Trellis task：{scope['Trellis task']}",
        f"- review range：{scope['review range']}",
        f"- repository revision：{scope['repository revision']}",
        f"- BP baseline：{scope['BP baseline']}",
        f"- verified source digest：`{basis}`",
        "- 结论：当前任务范围的后端实现证据已通过生命周期核对。",
        "",
    ]
    return relative, "\n".join(lines).encode("utf-8"), scope, bindings


def _receiver_bindings(root: Path, task_id: str, review_range: str) -> list[dict[str, str]]:
    receipt_root = root.joinpath(*PurePosixPath(BACKEND_RECEIVER_RECEIPTS).parts)
    if not receipt_root.is_dir():
        return []
    result: list[dict[str, str]] = []
    for path in sorted(receipt_root.glob("*.yaml"), key=lambda item: item.name.casefold()):
        try:
            value = _read_json(path)
        except BackendLifecycleError as exc:
            relative = path.relative_to(root).as_posix()
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "backend receiver receipt is unreadable",
                hash_type=None,
                conflict_object=relative,
                expected="canonical typed receiver receipt",
                actual=str(exc),
                retryable=False,
                recovery_action="restore or regenerate the receiver receipt before maintenance",
            ) from exc
        if value.get("task_id") != task_id or value.get("review_range") != review_range:
            continue
        result.append(
            {
                "path": path.relative_to(root).as_posix(),
                "sha256": _digest(path.read_bytes()),
            }
        )
    return result


def provider_component_receipt(
    report: dict[str, Any], task_id: str, review_range: str
) -> dict[str, Any]:
    pending_install = bool(report.get("dry_run") and report.get("changed"))
    blocked = bool(report.get("blocked") or not report.get("ok") or pending_install)
    decision = "blocked" if blocked else ("changed" if report.get("changed") else "already_current")
    blockers = []
    if blocked:
        blockers = (
            ["backend-hard-spec has pending changes; run confirmed backend prepare"]
            if pending_install
            else []
        ) + [
            str(item.get("reason") or item.get("path") or item)
            for item in report.get("conflicts", [])
        ] or [str(report.get("error") or "backend governance sync blocked")]
    return {
        "schema_version": 1,
        "task_id": task_id,
        "review_range": review_range,
        "component_id": "backend-hard-spec",
        "load_state": "loaded",
        "decision": decision,
        "reviewed_paths": [".trellis/spec/backend"],
        "affected_stable_ids": [],
        "changed_outputs": list(report.get("changed_protocol_files", [])) if decision == "changed" else [],
        "validations": ["provider-catalog", "provider-bytes-verified"]
        if not blocked
        else [],
        "evidence": [
            f".trellis/spec/backend#sha256={report['provider_tree_sha256']}"
        ]
        if report.get("provider_tree_sha256")
        else [],
        "reason": "backend-hard-spec governance synchronization",
        "blockers": blockers,
    }


def _component_receipt(
    root: Path,
    task_id: str,
    review_range: str,
    *,
    scope: dict[str, str],
    source_bindings: list[dict[str, str]],
    receipt_markdown_path: str,
    receipt_markdown: bytes,
    anatomy: bytes,
    receiver_bindings: list[dict[str, str]],
    event_path: str,
    event_payload: bytes,
    event: dict[str, Any],
    layered_hashes: dict[str, str],
    event_decision: str,
    closeout: bool,
) -> tuple[str, bytes, str, bytes, dict[str, Any]]:
    relative = f"{BACKEND_RECEIPT_ROOT}/{task_id}.maintenance.yaml"
    event_receipt_relative = (
        f"{BACKEND_EVENT_RECEIPT_ROOT}/{event['event_id']}.receipt.yaml"
    )
    # The immutable event is the authority for the original decision.  Deriving
    # it again from today's target bytes makes a successful changed event replay
    # as already_current and collides with its typed immutable receipt.
    changed_outputs = list(event.get("changed_outputs", []))
    decision = "changed" if changed_outputs else "already_current"
    metadata_outputs = sorted(
        {
            receipt_markdown_path,
            event_path,
            event_receipt_relative,
            relative,
            BACKEND_STATE_PATH,
        }
    )
    hashes = {
        "authority_sha256": layered_hashes["authority_sha256"],
        "facts_sha256": layered_hashes["facts_sha256"],
        "artifact_sha256": layered_hashes["artifact_sha256"],
        "provenance_sha256": event["provenance_sha256"],
    }
    basis_value = {
        "task_id": task_id,
        "review_range": review_range,
        "scope": scope,
        "verified_sources": source_bindings,
        "verified_receipt": {"path": receipt_markdown_path, "sha256": _digest(receipt_markdown)},
        "anatomy": {"path": GUIDES["anatomy"].target, "sha256": _digest(anatomy)},
        "receiver_receipts": receiver_bindings,
        "maintenance_event": {
            "event_id": event["event_id"],
            "event_ref": event_path,
            "event_sha256": _digest(event_payload),
        },
        "layered_hashes": layered_hashes,
        "decision": decision,
        "changed_outputs": changed_outputs,
        "metadata_outputs": metadata_outputs,
        "closeout": closeout,
    }
    basis = _digest(canonical(basis_value))
    document = {
        "schema_version": 1,
        "task_id": task_id,
        "review_range": review_range,
        "maintained_at": event["maintained_at"],
        "component_id": "what-backend-coding-should-do",
        "subject_id": BACKEND_SUBJECT_ID,
        "event_id": event["event_id"],
        "event_ref": event_path,
        "event_sha256": _digest(event_payload),
        **hashes,
        "hashes": hashes,
        "load_state": "loaded",
        "decision": decision,
        "reviewed_paths": sorted(
            [item["path"] for item in source_bindings]
            + [receipt_markdown_path, GUIDES["anatomy"].target, event_path]
            + [item["path"] for item in receiver_bindings]
        ),
        "affected_stable_ids": [],
        "changed_outputs": changed_outputs,
        "metadata_outputs": metadata_outputs,
        "validations": [
            "backend-output-contract",
            "verified-evidence-coverage",
            "backend-anatomy-byte-contract",
            "same-task-review-revision-bp-scope",
        ]
        + (["backend-closeout-gates"] if closeout else []),
        "evidence": [
            f"{item['path']}#sha256={item['sha256']}" for item in source_bindings
        ]
        + [
            f"{receipt_markdown_path}#sha256={_digest(receipt_markdown)}",
            f"{GUIDES['anatomy'].target}#sha256={_digest(anatomy)}",
            f"{event_path}#sha256={_digest(event_payload)}",
        ]
        + [f"{item['path']}#sha256={item['sha256']}" for item in receiver_bindings],
        "reason": (
            "backend lifecycle closeout is current"
            if closeout
            else "backend verified evidence and Anatomy maintenance completed"
        ),
        "blockers": [],
        "repository_revision": scope["repository revision"],
        "bp_baseline": scope["BP baseline"],
        "receiver_receipts": receiver_bindings,
        "closeout_basis_sha256": basis,
    }
    payload = canonical(document)
    event_receipt_path = safe_backend_target(root, event_receipt_relative)
    if event_receipt_path.is_file() and event_receipt_path.read_bytes() != payload:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "existing immutable backend event receipt has different bytes",
            hash_type="event_sha256",
            conflict_object=event_receipt_relative,
            expected=_digest(payload),
            actual=_digest(event_receipt_path.read_bytes()),
            retryable=False,
            recovery_action="restore the original immutable event receipt and investigate the collision",
        )
    return relative, payload, event_receipt_relative, payload, document


def _state_document(
    root: Path,
    task_id: str,
    review_range: str,
    *,
    provider_report: dict[str, Any],
    output_issues: Sequence[str],
    brief: dict[str, Any],
    anatomy: dict[str, Any],
    component_receipt: dict[str, Any] | None,
    event: dict[str, Any] | None = None,
    event_path: str | None = None,
    event_payload: bytes | None = None,
    event_receipt_path: str | None = None,
    event_receipt_payload: bytes | None = None,
    overlay: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    overlay = overlay or {}
    blockers: list[str] = []
    if provider_report.get("blocked") or not provider_report.get("ok"):
        blockers.append("backend-hard-spec governance is blocked")
    elif provider_report.get("dry_run") and provider_report.get("changed"):
        blockers.append("backend-hard-spec has pending changes; confirmed backend prepare is required")
    blockers.extend(output_issues)
    if brief.get("status") != "current":
        blockers.append(f"backend Brief is {brief.get('status', 'missing')}")
    if anatomy.get("status") != "current":
        blockers.append(f"backend Anatomy is {anatomy.get('status', 'missing')}")
    if not component_receipt:
        blockers.append("backend lifecycle component receipt is missing")
    elif (
        component_receipt.get("task_id") != task_id
        or component_receipt.get("review_range") != review_range
    ):
        blockers.append("backend lifecycle component receipt scope is stale")
    bindings: list[dict[str, str]] = []
    for relative in (
        GUIDES["brief"].target,
        GUIDES["anatomy"].target,
        f"{BACKEND_RECEIPT_ROOT}/{task_id}.maintenance.yaml",
    ):
        path = root.joinpath(*PurePosixPath(relative).parts)
        payload = overlay.get(relative)
        if payload is None and path.is_file():
            payload = path.read_bytes()
        if payload is not None:
            bindings.append({"path": relative, "sha256": _digest(payload)})
    if event_path is not None and event_payload is not None:
        bindings.append({"path": event_path, "sha256": _digest(event_payload)})
    if event_receipt_path is not None and event_receipt_payload is not None:
        bindings.append(
            {"path": event_receipt_path, "sha256": _digest(event_receipt_payload)}
        )
    generation = _digest(
        canonical(
            {
                "task_id": task_id,
                "review_range": review_range,
                "provider": provider_report.get("provider_tree_sha256"),
                "subject_id": BACKEND_SUBJECT_ID,
                "latest_event_id": event.get("event_id") if event else None,
                "bindings": bindings,
                "blockers": blockers,
            }
        )
    )
    return {
        "schema_version": 1,
        "document_type": "backend-current-state",
        "subject_id": BACKEND_SUBJECT_ID,
        "latest_event_id": event.get("event_id") if event else None,
        "latest_event_ref": event_path,
        "task_id": task_id,
        "review_range": review_range,
        "maintained_at": event.get("maintained_at") if event else None,
        "observed_generation_sha256": generation,
        "delivery_state": "blocked" if blockers else "complete",
        "execution_ok": True,
        "summary": (
            f"本轮未完成：仍有 {len(blockers)} 个后端生命周期条件未通过。"
            if blockers
            else "本轮后端生命周期已完成，provider、输出、Brief、Anatomy 与回执均为当前状态。"
        ),
        "blockers": blockers,
        "provider": provider_report,
        "outputs": {"status": "current" if not output_issues else "blocked", "issues": list(output_issues)},
        "guides": {"brief": brief, "anatomy": anatomy},
        "component_receipt": component_receipt,
        "layered_hashes": (
            {
                **dict(event.get("after", {})),
                "provenance_sha256": event.get("provenance_sha256"),
            }
            if event
            else None
        ),
        "compatibility_views": (
            {
                "verified_receipt": (
                    f"{BACKEND_RECEIPT_ROOT}/{event['task_id']}.verified.md"
                ),
                "component_receipt": event["compatibility_view"],
                "immutable_event_receipt": event_receipt_path,
            }
            if event
            else {}
        ),
        "evidence_bindings": bindings,
    }


def _load_component_receipt(root: Path, task_id: str) -> dict[str, Any] | None:
    path = root / f"{BACKEND_RECEIPT_ROOT}/{task_id}.maintenance.yaml"
    return _read_json(path) if path.is_file() else None


def plan_backend_command(
    root: Path,
    command: str,
    task_id: str,
    review_range: str,
    *,
    confirm_provider: bool = False,
    governance_runner: Callable[..., dict[str, Any]] = governance_sync,
    actor: str | None = None,
    reason: str | None = None,
    maintained_at: str | None = None,
    actor_explicit: bool | None = None,
    reason_explicit: bool | None = None,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Build backend lifecycle payloads without mutating project outputs or guides.

    P2-7 (PM-BE-02): planning never confirms the provider; ``confirm_provider``
    is accepted for compatibility but ignored.  ``execute_backend_command``
    applies the provider only after every validation of the plan has passed.
    """

    del confirm_provider
    _validate_scope(task_id, review_range)
    root = root.resolve()
    provider_report = governance_runner(
        PACKAGE_ROOT,
        root,
        False,
        provider="backend-hard-spec",
    )
    provider_receipt = provider_component_receipt(provider_report, task_id, review_range)
    if provider_report.get("blocked") or not provider_report.get("ok"):
        raise BackendLifecycleError(
            str(provider_report.get("error") or provider_report.get("conflicts") or "backend governance blocked")
        )
    if (
        command in {"maintain", "closeout", "rebind", "takeover"}
        and provider_report.get("dry_run")
        and provider_report.get("changed")
    ):
        raise BackendLifecycleError(
            "backend-hard-spec has pending changes; run confirmed backend prepare before "
            f"backend {command}"
        )

    payloads: dict[str, bytes] = {}
    metadata: dict[str, Any] = {
        "provider_report": provider_report,
        "provider_receipt": provider_receipt,
    }
    try:
        current_event = _persisted_backend_event(
            root,
            # Drifted receiver bindings are judged inside the event plan.
            receiver_drift=[] if command in {"maintain", "rebind", "takeover"} else None,
        )
    except MaintenanceError as exc:
        if command == "takeover" and exc.code in {
            "MAINTAIN_TAKEOVER_REQUIRED",
            "MAINTAIN_EVIDENCE_DRIFT",
        }:
            current_event = None
        else:
            raise
    event = current_event
    event_path = (
        f"{BACKEND_EVENT_ROOT}/{current_event['event_id']}.yaml"
        if current_event
        else None
    )
    event_payload = (
        safe_backend_target(root, event_path).read_bytes()
        if event_path and safe_backend_target(root, event_path).is_file()
        else None
    )
    layered_hashes = dict(current_event.get("after", {})) if current_event else {}
    receipt_path: str | None = None
    receipt_payload: bytes | None = None
    event_receipt_path: str | None = (
        f"{BACKEND_EVENT_RECEIPT_ROOT}/{current_event['event_id']}.receipt.yaml"
        if current_event
        else None
    )
    event_receipt_payload: bytes | None = (
        safe_backend_target(root, event_receipt_path).read_bytes()
        if event_receipt_path and safe_backend_target(root, event_receipt_path).is_file()
        else None
    )
    if command == "prepare":
        # Only missing templates are created; filled project outputs are kept.
        plan = build_init_plan(root, preserve_existing=True)
        conflicts = [entry for entry in plan if entry.action == "conflict"]
        if conflicts:
            raise BackendLifecycleError(
                "backend output initialization conflicts: "
                + ", ".join(entry.relative_path for entry in conflicts)
            )
        templates = _template_manifest()
        for entry in plan:
            if entry.action == "create":
                payloads[entry.relative_path] = templates[entry.relative_path].read_bytes()
        output_issues = validate_runtime_outputs(root, payloads)
        if output_issues:
            raise BackendLifecycleError("backend output validation failed: " + "; ".join(output_issues))
        brief_payload, brief_result = _guide_candidate(root, "brief", payloads)
        payloads[GUIDES["brief"].target] = brief_payload
        brief_result = {
            **brief_result,
            "status": "current",
            "byte_identical": True,
        }
        anatomy_result = _guide_check(root, "anatomy")
        component_receipt = _load_component_receipt(root, task_id)
    elif command in {"maintain", "rebind", "takeover"}:
        if command in {"rebind", "takeover"} and (
            not actor or not actor.strip() or not reason or not reason.strip()
        ):
            raise BackendLifecycleError(
                f"backend {command} requires explicit --actor and --reason"
            )
        output_issues = validate_runtime_outputs(root)
        if output_issues:
            raise BackendLifecycleError("backend output validation failed: " + "; ".join(output_issues))
        verified_path, verified_payload, scope, source_bindings = _verified_receipt_markdown(
            root, task_id, review_range
        )
        event_time = maintained_at or _verification_time(root)
        payloads[verified_path] = verified_payload
        anatomy_payload, anatomy_result = _guide_candidate(root, "anatomy", payloads)
        payloads[GUIDES["anatomy"].target] = anatomy_payload
        anatomy_result = {
            **anatomy_result,
            "status": "current",
            "byte_identical": True,
        }
        receiver_bindings = _receiver_bindings(root, task_id, review_range)
        event_path, event_payload, event, layered_hashes, event_decision = _maintenance_event(
            root,
            command=command,
            task_id=task_id,
            review_range=review_range,
            actor=actor or "what-backend-coding-should-do",
            reason=reason or "backend verified evidence and Anatomy maintenance",
            maintained_at=event_time,
            provider_report=provider_report,
            scope=scope,
            receipt_markdown_path=verified_path,
            receipt_markdown=verified_payload,
            anatomy=anatomy_payload,
            receiver_bindings=receiver_bindings,
            allow_rebind=command == "rebind",
            allow_takeover=command == "takeover",
            actor_explicit=(
                actor_explicit if actor_explicit is not None
                else bool(actor and actor.strip()) and not is_default_actor(actor)
            ),
            reason_explicit=(
                reason_explicit if reason_explicit is not None else bool(reason and reason.strip())
            ),
        )
        payloads[event_path] = event_payload
        (
            receipt_path,
            receipt_payload,
            event_receipt_path,
            event_receipt_payload,
            component_receipt,
        ) = _component_receipt(
            root,
            task_id,
            review_range,
            scope=scope,
            source_bindings=source_bindings,
            receipt_markdown_path=verified_path,
            receipt_markdown=verified_payload,
            anatomy=anatomy_payload,
            receiver_bindings=receiver_bindings,
            event_path=event_path,
            event_payload=event_payload,
            event=event,
            layered_hashes=layered_hashes,
            event_decision=str(event["event_type"]).partition(":")[2],
            closeout=False,
        )
        payloads[receipt_path] = receipt_payload
        payloads[event_receipt_path] = event_receipt_payload
        metadata["event_decision"] = event_decision
        brief_result = _guide_check(root, "brief")
    elif command in {"closeout", "status"}:
        output_issues = validate_runtime_outputs(root)
        brief_result = _guide_check(root, "brief")
        anatomy_result = _guide_check(root, "anatomy")
        component_receipt = _load_component_receipt(root, task_id)
        if command == "closeout":
            blockers = [
                *output_issues,
                *(
                    [f"backend Brief is {brief_result.get('status')}"]
                    if brief_result.get("status") != "current"
                    else []
                ),
                *(
                    [f"backend Anatomy is {anatomy_result.get('status')}"]
                    if anatomy_result.get("status") != "current"
                    else []
                ),
            ]
            if component_receipt is None:
                blockers.append("backend lifecycle component receipt is missing")
            elif (
                component_receipt.get("task_id") != task_id
                or component_receipt.get("review_range") != review_range
            ):
                blockers.append("backend lifecycle component receipt scope is stale")
            if blockers:
                raise BackendLifecycleError("backend closeout gates failed: " + "; ".join(blockers))
            verified_path, verified_payload, scope, source_bindings = _verified_receipt_markdown(
                root, task_id, review_range
            )
            event_time = maintained_at or _verification_time(root)
            verified_target = root.joinpath(*PurePosixPath(verified_path).parts)
            if not verified_target.is_file() or verified_target.read_bytes() != verified_payload:
                raise BackendLifecycleError("backend verified maintenance receipt is stale")
            anatomy_target = root.joinpath(*PurePosixPath(GUIDES["anatomy"].target).parts)
            anatomy_payload = anatomy_target.read_bytes()
            receiver_bindings = _receiver_bindings(root, task_id, review_range)
            event_path, event_payload, event, layered_hashes, event_decision = _maintenance_event(
                root,
                command=command,
                task_id=task_id,
                review_range=review_range,
                actor=actor or "what-backend-coding-should-do",
                reason=reason or "backend lifecycle closeout",
                maintained_at=event_time,
                provider_report=provider_report,
                scope=scope,
                receipt_markdown_path=verified_path,
                receipt_markdown=verified_payload,
                anatomy=anatomy_payload,
                receiver_bindings=receiver_bindings,
            )
            payloads[event_path] = event_payload
            (
                receipt_path,
                receipt_payload,
                event_receipt_path,
                event_receipt_payload,
                component_receipt,
            ) = _component_receipt(
                root,
                task_id,
                review_range,
                scope=scope,
                source_bindings=source_bindings,
                receipt_markdown_path=verified_path,
                receipt_markdown=verified_payload,
                anatomy=anatomy_payload,
                receiver_bindings=receiver_bindings,
                event_path=event_path,
                event_payload=event_payload,
                event=event,
                layered_hashes=layered_hashes,
                event_decision=str(event["event_type"]).partition(":")[2],
                closeout=True,
            )
            payloads[receipt_path] = receipt_payload
            payloads[event_receipt_path] = event_receipt_payload
            metadata["event_decision"] = event_decision
    else:
        raise BackendLifecycleError(f"unsupported backend command: {command}")

    state = _state_document(
        root,
        task_id,
        review_range,
        provider_report=provider_report,
        output_issues=output_issues,
        brief=brief_result,
        anatomy=anatomy_result,
        component_receipt=component_receipt,
        event=event,
        event_path=event_path,
        event_payload=event_payload,
        event_receipt_path=event_receipt_path,
        event_receipt_payload=event_receipt_payload,
        overlay=payloads,
    )
    if command != "status":
        payloads[BACKEND_STATE_PATH] = canonical(state)
    read_set_sha256 = _backend_read_set_sha256(
        root,
        target_paths=payloads,
    )
    metadata.update(
        {
            "current_state": state,
            "component_receipt": component_receipt,
            "aggregate_receipt": component_receipt,
            "event": event,
            "event_path": event_path,
            "event_payload": event_payload,
            "receipt_path": receipt_path,
            "receipt_payload": receipt_payload,
            "event_receipt_path": event_receipt_path,
            "event_receipt_payload": event_receipt_payload,
            "layered_hashes": layered_hashes,
            "read_set_sha256": read_set_sha256,
            "source_generation_sha256": _digest(
                canonical(
                    {
                        "task_id": task_id,
                        "review_range": review_range,
                        "command": command,
                        "outputs": [
                            {"path": path, "sha256": _digest(payload)}
                            for path, payload in sorted(payloads.items())
                        ],
                    }
                )
            ),
        }
    )
    return payloads, metadata


def execute_backend_command(
    root: Path,
    command: str,
    task_id: str,
    review_range: str,
    *,
    confirm: bool = False,
    governance_runner: Callable[..., dict[str, Any]] = governance_sync,
    repository_revision: str | None = None,
    quality_report: Path | None = None,
    spec_replay_report: Path | None = None,
    waived_checks: Sequence[str] = (),
    waiver_owner: str | None = None,
    waiver_reason: str | None = None,
    actor: str | None = None,
    reason: str | None = None,
    maintained_at: str | None = None,
) -> dict[str, Any]:
    if command == "recover":
        journals = [path.relative_to(root).as_posix() for path in active_journals(root)]
        transaction = (
            recover_backend(root)
            if confirm
            else {"recovered": False, "decision": "recovery_preview", "journals": journals}
        )
        return {"ok": True, "dry_run": not confirm, "lane": "backend", **transaction}
    gate_report = evaluate_backend_gates(root)
    # Minimum viable governance: B0–B2 must pass before any mutating backend work.
    if command in {"prepare", "maintain", "closeout", "rebind", "takeover"}:
        early_blocked = [g for g in gate_report["blocked_gates"] if g in ("B0", "B1", "B2")]
        if early_blocked:
            raise BackendLifecycleError(
                f"backend gate evaluation blocked: {', '.join(early_blocked)}; "
                f"semantic_blockers: {'; '.join(gate_report['semantic_blockers'])}"
            )
    if command == "closeout":
        late_blocked = [g for g in gate_report["blocked_gates"] if g in ("B3", "B4", "B5", "B6", "B7")]
        if late_blocked:
            raise BackendLifecycleError(
                f"backend closeout blocked by B3-B7 gates: {', '.join(late_blocked)}; "
                f"semantic_blockers: {'; '.join(gate_report['semantic_blockers'])}"
            )
        if waived_checks and (
            not waiver_owner
            or not waiver_owner.strip()
            or not waiver_reason
            or not waiver_reason.strip()
        ):
            raise BackendLifecycleError(
                "typed closeout waiver requires --waiver-owner and --waiver-reason"
            )
        semantic_result = evaluate_semantic_completeness(
            root,
            task_id,
            review_range,
            repository_revision=repository_revision,
            quality_report=quality_report,
            spec_replay_report=spec_replay_report,
            waived_checks=waived_checks,
            waiver_owner=waiver_owner,
            waiver_reason=waiver_reason,
        )
        if confirm and not semantic_result["ok"]:
            raise BackendLifecycleError(
                "semantic completeness blocked backend closeout: " + "; ".join(semantic_result["blockers"])
            )
    plan_kwargs = {
        "governance_runner": governance_runner,
        "actor": actor,
        "reason": reason,
        "maintained_at": maintained_at,
    }
    payloads, metadata = plan_backend_command(root, command, task_id, review_range, **plan_kwargs)
    if confirm and command == "prepare" and metadata["provider_report"].get("changed"):
        # Every validation of the dry-run plan passed: only now may the provider
        # write, and the plan is rebuilt against the provider's installed files.
        applied = governance_runner(PACKAGE_ROOT, root, True, provider="backend-hard-spec")
        if applied.get("blocked") or not applied.get("ok"):
            raise BackendLifecycleError(
                str(applied.get("error") or applied.get("conflicts") or "backend governance blocked")
            )
        payloads, metadata = plan_backend_command(root, command, task_id, review_range, **plan_kwargs)
        metadata["provider_applied_report"] = applied
    metadata["backend_gates"] = gate_report
    metadata["b3_b7_blocked"] = [
        g for g in gate_report["blocked_gates"] if g in ("B3", "B4", "B5", "B6", "B7")
    ]
    if command == "closeout":
        metadata["semantic_completeness"] = semantic_result
        closeout_receipt = semantic_result["closeout_receipt"]
        payloads[closeout_receipt["receipt_path"]] = canonical(closeout_receipt)
        metadata["source_generation_sha256"] = _digest(
            canonical(
                {
                    "task_id": task_id,
                    "review_range": review_range,
                    "command": command,
                    "outputs": [
                        {"path": path, "sha256": _digest(payload)}
                        for path, payload in sorted(payloads.items())
                    ],
                }
            )
        )
    if command == "status":
        persisted = root / BACKEND_STATE_PATH
        current = canonical(metadata["current_state"])
        public_metadata = {
            key: value
            for key, value in metadata.items()
            if key not in {"event_payload", "receipt_payload", "event_receipt_payload"}
        }
        return {
            "ok": True,
            "dry_run": True,
            "lane": "backend",
            "decision": (
                "current"
                if persisted.is_file() and persisted.read_bytes() == current
                else "stale"
            ),
            "active_journals": [
                path.relative_to(root).as_posix() for path in active_journals(root)
            ],
            **public_metadata,
        }
    changed = [
        relative
        for relative, payload in sorted(payloads.items())
        if not safe_backend_target(root, relative).is_file()
        or safe_backend_target(root, relative).read_bytes() != payload
    ]
    transaction = (
        commit_backend(
            root,
            task_id=task_id,
            review_range=review_range,
            payloads=payloads,
            source_generation_sha256=metadata["source_generation_sha256"],
            read_set_sha256=metadata["read_set_sha256"],
        )
        if confirm
        else {
            "committed": False,
            "decision": "already_current" if not changed else "changed",
            "changed_outputs": changed,
            "deleted_outputs": [],
        }
    )
    public_metadata = {
        key: value
        for key, value in metadata.items()
        if key not in {"event_payload", "receipt_payload", "event_receipt_payload"}
    }
    return {
        "ok": True,
        "dry_run": not confirm,
        "lane": "backend",
        "execution_ok": True,
        "committed": bool(transaction.get("committed")),
        "delivery_state": metadata["current_state"]["delivery_state"],
        **transaction,
        **public_metadata,
    }


def main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--repository-revision")
    parser.add_argument("--quality-report", type=Path)
    parser.add_argument("--spec-replay-report", type=Path)
    parser.add_argument(
        "--waive-closeout-check",
        action="append",
        default=[],
        choices=sorted(WAIVABLE_CLOSEOUT_CHECKS),
    )
    parser.add_argument("--waiver-owner")
    parser.add_argument("--waiver-reason")
    parser.add_argument("--actor")
    parser.add_argument("--reason")
    parser.add_argument(
        "--maintained-at",
        help="Timezone-aware maintenance time; defaults to the verified snapshot time.",
    )
    parser.add_argument(
        "command",
        choices=(
            "prepare",
            "maintain",
            "closeout",
            "status",
            "recover",
            "rebind",
            "takeover",
        ),
    )
    args = parser.parse_args(argv)
    try:
        result = execute_backend_command(
            args.project_root.resolve(),
            args.command,
            args.task_id,
            args.review_range,
            confirm=args.confirm,
            repository_revision=args.repository_revision,
            quality_report=args.quality_report,
            spec_replay_report=args.spec_replay_report,
            waived_checks=args.waive_closeout_check,
            waiver_owner=args.waiver_owner,
            waiver_reason=args.waiver_reason,
            actor=args.actor,
            reason=args.reason,
            maintained_at=args.maintained_at,
        )
    except MaintenanceError as exc:
        result = {
            "ok": False,
            "dry_run": not args.confirm,
            "lane": "backend",
            "execution_ok": False,
            "committed": False,
            "delivery_state": "unknown",
            "error": exc.as_dict(),
            "errors": [exc.message],
        }
    except (
        BackendLifecycleError,
        GuideContractError,
        OutputPolicyError,
        TransactionError,
        OSError,
        UnicodeError,
        ValueError,
        KeyError,
    ) as exc:
        result = {
            "ok": False,
            "dry_run": not args.confirm,
            "lane": "backend",
            "execution_ok": False,
            "committed": False,
            "delivery_state": "unknown",
            "errors": [str(exc)],
        }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
