#!/usr/bin/env python3
"""Durable project-local transaction support for PoMaster-owned outputs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any


STATE_PATH = "outputs/frontend/20_verified/08_current-state.yaml"
JOURNAL_ROOT = "outputs/.pomaster/transactions"
LOCK_PATH = "outputs/.pomaster/writer.lock"
ACTIVE_STATES = {"staged", "committing"}


class TransactionError(ValueError):
    pass


def canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def safe_target(root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or any(part in {"", ".", ".."} for part in pure.parts):
        raise TransactionError(f"unsafe transaction target: {relative!r}")
    if not relative.startswith("outputs/") or "\\" in relative or ":" in relative:
        raise TransactionError(f"transaction target is outside outputs: {relative!r}")
    path = root.joinpath(*pure.parts)
    try:
        path.resolve(strict=False).relative_to(root.resolve())
    except ValueError as exc:
        raise TransactionError(f"transaction target escapes project root: {relative}") from exc
    current = root.resolve()
    for part in pure.parts:
        current = current / part
        if current.exists() and (
            current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction())
        ):
            raise TransactionError(f"linked transaction target is forbidden: {relative}")
    return path


def plan_id(task_id: str, review_range: str, payloads: dict[str, bytes]) -> tuple[str, str]:
    manifest = [
        {"path": path, "sha256": sha256(payloads[path])}
        for path in sorted(payloads)
    ]
    plan_sha = sha256(canonical({"task_id": task_id, "review_range": review_range, "outputs": manifest}))
    return f"TX-{plan_sha[:24].upper()}", plan_sha


def active_journals(root: Path) -> list[Path]:
    journal_root = root / JOURNAL_ROOT
    if not journal_root.is_dir():
        return []
    result: list[Path] = []
    for path in sorted(journal_root.glob("*/journal.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise TransactionError(f"unreadable transaction journal requires manual recovery: {path}")
        if value.get("state") in ACTIVE_STATES:
            result.append(path)
    return result


def _write_journal(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(".stage")
    with stage.open("wb") as handle:
        handle.write(canonical(value))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(stage, path)


def _lock(root: Path) -> tuple[int, Path]:
    path = safe_target(root, LOCK_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise TransactionError(f"project writer lock is held; run pomaster.py recover: {LOCK_PATH}") from exc
    os.write(descriptor, str(os.getpid()).encode("ascii"))
    os.fsync(descriptor)
    return descriptor, path


def commit(
    root: Path, *, task_id: str, review_range: str, payloads: dict[str, bytes],
    source_generation_sha256: str,
) -> dict[str, Any]:
    root = root.resolve()
    if STATE_PATH in payloads:
        ordered = [*sorted(path for path in payloads if path != STATE_PATH), STATE_PATH]
    else:
        ordered = sorted(payloads)
    changed = {
        path: payloads[path]
        for path in ordered
        if not safe_target(root, path).is_file() or safe_target(root, path).read_bytes() != payloads[path]
    }
    transaction_id, plan_sha = plan_id(task_id, review_range, payloads)
    if not changed:
        return {
            "committed": False, "decision": "already_current", "transaction_id": transaction_id,
            "changed_outputs": [], "plan_sha256": plan_sha,
        }
    active = active_journals(root)
    if active:
        raise TransactionError(
            "active transaction requires recovery: " + ", ".join(str(path) for path in active)
        )
    transaction_root = safe_target(root, f"{JOURNAL_ROOT}/{transaction_id}")
    journal_path = transaction_root / "journal.json"
    stage_root = transaction_root / "stage"
    backup_root = transaction_root / "backup"
    entries: list[dict[str, Any]] = []
    for index, relative in enumerate(ordered):
        if relative not in changed:
            continue
        target = safe_target(root, relative)
        stage = stage_root / f"{index:04d}.payload"
        stage.parent.mkdir(parents=True, exist_ok=True)
        stage.write_bytes(changed[relative])
        before = target.read_bytes() if target.is_file() else None
        entries.append({
            "path": relative,
            "before_sha256": sha256(before) if before is not None else None,
            "after_sha256": sha256(changed[relative]),
            "stage": stage.relative_to(root).as_posix(),
            "backup": (backup_root / f"{index:04d}.before").relative_to(root).as_posix(),
            "replaced": False,
        })
    journal = {
        "schema_version": 1,
        "document_type": "pomaster-transaction-journal",
        "transaction_id": transaction_id,
        "task_id": task_id,
        "review_range": review_range,
        "plan_sha256": plan_sha,
        "source_generation_sha256": source_generation_sha256,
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
            target = safe_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual != entry["before_sha256"]:
                raise TransactionError(f"TOCTOU source/output drift before commit: {entry['path']}")
            backup = safe_target(root, entry["backup"])
            backup.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                os.replace(target, backup)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(safe_target(root, entry["stage"]), target)
            entry["replaced"] = True
            _write_journal(journal_path, journal)
            if fail_after == index:
                raise TransactionError(f"injected failure after replace {index}")
        journal["state"] = "committed"
        _write_journal(journal_path, journal)
        shutil.rmtree(backup_root, ignore_errors=True)
        shutil.rmtree(stage_root, ignore_errors=True)
        return {
            "committed": True, "decision": "changed", "transaction_id": transaction_id,
            "changed_outputs": [entry["path"] for entry in entries], "plan_sha256": plan_sha,
        }
    except BaseException:
        for entry in reversed(entries):
            if not entry["replaced"]:
                continue
            target = safe_target(root, entry["path"])
            backup = safe_target(root, entry["backup"])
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


def recover(root: Path) -> dict[str, Any]:
    root = root.resolve()
    journals = active_journals(root)
    if not journals:
        lock = root / LOCK_PATH
        if lock.is_file():
            lock.unlink()
        return {"recovered": False, "decision": "nothing_to_recover", "journals": []}
    recovered: list[str] = []
    for journal_path in journals:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        entries = journal.get("entries", [])
        unknown: list[str] = []
        for entry in entries:
            target = safe_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual not in {entry["before_sha256"], entry["after_sha256"]}:
                unknown.append(entry["path"])
        if unknown:
            raise TransactionError(
                "MANUAL_RECOVERY_REQUIRED: unknown target bytes: " + ", ".join(unknown)
            )
        state_target = root / STATE_PATH
        current_state_committed = any(
            entry["path"] == STATE_PATH
            and state_target.is_file()
            and sha256(state_target.read_bytes()) == entry["after_sha256"]
            for entry in entries
        )
        if current_state_committed and all(
            (safe_target(root, entry["path"]).is_file()
             and sha256(safe_target(root, entry["path"]).read_bytes()) == entry["after_sha256"])
            for entry in entries
        ):
            journal["state"] = "committed"
        else:
            for entry in reversed(entries):
                target = safe_target(root, entry["path"])
                backup = safe_target(root, entry["backup"])
                actual = sha256(target.read_bytes()) if target.is_file() else None
                if actual == entry["after_sha256"]:
                    target.unlink(missing_ok=True)
                    if backup.is_file():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(backup, target)
            journal["state"] = "rolled_back"
        _write_journal(journal_path, journal)
        recovered.append(journal["transaction_id"])
    (root / LOCK_PATH).unlink(missing_ok=True)
    return {"recovered": True, "decision": "recovered", "journals": recovered}
