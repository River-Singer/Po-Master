#!/usr/bin/env python3
"""Plan and execute the PoMaster backend lifecycle with durable journals."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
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
    TransactionError,
    active_journals,
    canonical,
    plan_id,
    sha256,
)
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
)
from evaluate_backend_gates import (  # noqa: E402
    evaluate_backend_gates,
)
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
    if not changed_writes and not changed_deletions:
        return {
            "committed": False,
            "decision": "already_current",
            "transaction_id": transaction_id,
            "changed_outputs": [],
            "deleted_outputs": [],
            "plan_sha256": plan_sha,
        }
    active = active_journals(root)
    if active:
        raise TransactionError(
            "active transaction requires recovery: " + ", ".join(str(path) for path in active)
        )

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
        entries.append(
            {
                "path": relative,
                "operation": operation,
                "before_sha256": sha256(before) if before is not None else None,
                "after_sha256": after_sha,
                "stage": stage_relative,
                "backup": (backup_root / f"{index:04d}.before").relative_to(root).as_posix(),
                "replaced": False,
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
        fail_after = int(os.environ.get("POMASTER_FAIL_AFTER_REPLACE", "-1"))
        for index, entry in enumerate(entries):
            target = safe_backend_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual != entry["before_sha256"]:
                raise TransactionError(f"TOCTOU source/output drift before commit: {entry['path']}")
            backup = safe_backend_target(root, entry["backup"], internal=True)
            backup.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                os.replace(target, backup)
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
            if not entry["replaced"]:
                continue
            target = safe_backend_target(root, entry["path"])
            backup = safe_backend_target(root, entry["backup"], internal=True)
            target.unlink(missing_ok=True)
            if backup.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
            entry["replaced"] = False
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
    return relative == BACKEND_STATE_PATH or (
        relative.startswith(f"{BACKEND_RECEIPT_ROOT}/")
        and relative.endswith(RUNTIME_SUFFIXES)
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


def _source_bindings(root: Path) -> list[dict[str, str]]:
    bindings: list[dict[str, str]] = []
    for relative in sorted(REQUIRED_ANATOMY_SOURCE_FILES):
        path = root.joinpath(*PurePosixPath(relative).parts)
        if not path.is_file():
            raise BackendLifecycleError(f"missing verified backend source: {relative}")
        bindings.append({"path": relative, "sha256": _digest(path.read_bytes())})
    return bindings


def _verified_receipt_markdown(
    root: Path, task_id: str, review_range: str
) -> tuple[str, bytes, dict[str, str], list[dict[str, str]]]:
    scope = _verification_scope(root)
    if scope["Trellis task"] != task_id:
        raise BackendLifecycleError(
            f"verification snapshot task mismatch: {scope['Trellis task']} != {task_id}"
        )
    if scope["review range"] != review_range:
        raise BackendLifecycleError(
            f"verification snapshot review mismatch: {scope['review range']} != {review_range}"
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
        except BackendLifecycleError:
            continue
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
    closeout: bool,
) -> tuple[str, bytes, dict[str, Any]]:
    relative = f"{BACKEND_RECEIPT_ROOT}/{task_id}.maintenance.yaml"
    basis_value = {
        "task_id": task_id,
        "review_range": review_range,
        "scope": scope,
        "verified_sources": source_bindings,
        "verified_receipt": {"path": receipt_markdown_path, "sha256": _digest(receipt_markdown)},
        "anatomy": {"path": GUIDES["anatomy"].target, "sha256": _digest(anatomy)},
        "receiver_receipts": receiver_bindings,
        "closeout": closeout,
    }
    basis = _digest(canonical(basis_value))
    existing_path = root.joinpath(*PurePosixPath(relative).parts)
    if existing_path.is_file():
        try:
            existing = _read_json(existing_path)
            if (
                existing.get("closeout_basis_sha256") == basis
                and existing.get("task_id") == task_id
                and existing.get("review_range") == review_range
            ):
                return relative, existing_path.read_bytes(), existing
        except BackendLifecycleError:
            pass
    document = {
        "schema_version": 1,
        "task_id": task_id,
        "review_range": review_range,
        "component_id": "what-backend-coding-should-do",
        "load_state": "loaded",
        "decision": "changed",
        "reviewed_paths": sorted(
            [item["path"] for item in source_bindings]
            + [receipt_markdown_path, GUIDES["anatomy"].target]
            + [item["path"] for item in receiver_bindings]
        ),
        "affected_stable_ids": [],
        "changed_outputs": [receipt_markdown_path, GUIDES["anatomy"].target],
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
    return relative, canonical(document), document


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
    generation = _digest(
        canonical(
            {
                "task_id": task_id,
                "review_range": review_range,
                "provider": provider_report.get("provider_tree_sha256"),
                "bindings": bindings,
                "blockers": blockers,
            }
        )
    )
    return {
        "schema_version": 1,
        "document_type": "backend-current-state",
        "task_id": task_id,
        "review_range": review_range,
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
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Build backend lifecycle payloads without mutating project outputs or guides."""

    _validate_scope(task_id, review_range)
    root = root.resolve()
    provider_report = governance_runner(
        PACKAGE_ROOT,
        root,
        confirm_provider,
        provider="backend-hard-spec",
    )
    provider_receipt = provider_component_receipt(provider_report, task_id, review_range)
    if provider_report.get("blocked") or not provider_report.get("ok"):
        raise BackendLifecycleError(
            str(provider_report.get("error") or provider_report.get("conflicts") or "backend governance blocked")
        )
    if (
        command in {"maintain", "closeout"}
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
    if command == "prepare":
        plan = build_init_plan(root)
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
    elif command == "maintain":
        output_issues = validate_runtime_outputs(root)
        if output_issues:
            raise BackendLifecycleError("backend output validation failed: " + "; ".join(output_issues))
        verified_path, verified_payload, scope, source_bindings = _verified_receipt_markdown(
            root, task_id, review_range
        )
        payloads[verified_path] = verified_payload
        anatomy_payload, anatomy_result = _guide_candidate(root, "anatomy", payloads)
        payloads[GUIDES["anatomy"].target] = anatomy_payload
        anatomy_result = {
            **anatomy_result,
            "status": "current",
            "byte_identical": True,
        }
        receiver_bindings = _receiver_bindings(root, task_id, review_range)
        receipt_path, receipt_payload, component_receipt = _component_receipt(
            root,
            task_id,
            review_range,
            scope=scope,
            source_bindings=source_bindings,
            receipt_markdown_path=verified_path,
            receipt_markdown=verified_payload,
            anatomy=anatomy_payload,
            receiver_bindings=receiver_bindings,
            closeout=False,
        )
        payloads[receipt_path] = receipt_payload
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
            verified_target = root.joinpath(*PurePosixPath(verified_path).parts)
            if not verified_target.is_file() or verified_target.read_bytes() != verified_payload:
                raise BackendLifecycleError("backend verified maintenance receipt is stale")
            anatomy_target = root.joinpath(*PurePosixPath(GUIDES["anatomy"].target).parts)
            anatomy_payload = anatomy_target.read_bytes()
            receiver_bindings = _receiver_bindings(root, task_id, review_range)
            receipt_path, receipt_payload, component_receipt = _component_receipt(
                root,
                task_id,
                review_range,
                scope=scope,
                source_bindings=source_bindings,
                receipt_markdown_path=verified_path,
                receipt_markdown=verified_payload,
                anatomy=anatomy_payload,
                receiver_bindings=receiver_bindings,
                closeout=True,
            )
            payloads[receipt_path] = receipt_payload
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
        overlay=payloads,
    )
    if command != "status":
        payloads[BACKEND_STATE_PATH] = canonical(state)
    metadata.update(
        {
            "current_state": state,
            "component_receipt": component_receipt,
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
    if command in {"prepare", "maintain", "closeout"}:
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
    payloads, metadata = plan_backend_command(
        root,
        command,
        task_id,
        review_range,
        confirm_provider=confirm and command == "prepare",
        governance_runner=governance_runner,
    )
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
            **metadata,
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
        )
        if confirm
        else {
            "committed": False,
            "decision": "already_current" if not changed else "changed",
            "changed_outputs": changed,
            "deleted_outputs": [],
        }
    )
    return {
        "ok": True,
        "dry_run": not confirm,
        "lane": "backend",
        "execution_ok": True,
        "committed": bool(transaction.get("committed")),
        "delivery_state": metadata["current_state"]["delivery_state"],
        **transaction,
        **metadata,
    }


def main(argv: Sequence[str] | None = None) -> int:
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
    parser.add_argument(
        "command", choices=("prepare", "maintain", "closeout", "status", "recover")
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
        )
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
