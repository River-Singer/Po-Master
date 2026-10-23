#!/usr/bin/env python3
"""Durable project-local transaction support for PoMaster-owned outputs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from legal_advance import validate_advance  # noqa: E402  (stdlib-only contract library)


STATE_PATH = "outputs/frontend/20_verified/08_current-state.yaml"
BACKEND_STATE_PATH = "outputs/backend/20_verified/08-current-state.yaml"
ROOT_MAINTENANCE_STATE_PATH = "outputs/audit/maintenance-current-state.yaml"
GENERATED_GUIDE_TARGETS = frozenset(
    {
        ".trellis/spec/guides/product/BP-BLUEPRINT.md",
        ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
        ".trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md",
        ".trellis/spec/guides/backend/BACKEND-ANATOMY.md",
    }
)
JOURNAL_ROOT = "outputs/.pomaster/transactions"
LOCK_PATH = "outputs/.pomaster/writer.lock"
ACTIVE_STATES = {"staged", "committing"}

MAINTENANCE_ERROR_CODES = frozenset(
    {
        "MAINTAIN_REBIND_REQUIRED",
        "MAINTAIN_TAKEOVER_REQUIRED",
        "MAINTAIN_CONTENT_CONFLICT",
        "MAINTAIN_EVIDENCE_DRIFT",
        "MAINTAIN_EVENT_COLLISION",
    }
)


class TransactionError(ValueError):
    pass


class MaintenanceError(TransactionError):
    """Stable, machine-readable maintenance admission or CAS failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        hash_type: str | None,
        conflict_object: str,
        expected: str | None,
        actual: str | None,
        retryable: bool,
        recovery_action: str,
        reason_code: str | None = None,
        details: dict[str, Any] | None = None,
        recovery_commands: list[str] | None = None,
    ) -> None:
        if code not in MAINTENANCE_ERROR_CODES:
            raise ValueError(f"unknown maintenance error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.hash_type = hash_type
        self.conflict_object = conflict_object
        self.expected = expected
        self.actual = actual
        self.retryable = retryable
        self.recovery_action = recovery_action
        # Legal-advance contract (P1-2): a finer reason inside the stable code
        # family, bounded machine detail, and copy-pasteable recovery commands.
        self.reason_code = reason_code
        self.details = details
        self.recovery_commands = recovery_commands

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "hash_type": self.hash_type,
            "conflict_object": self.conflict_object,
            "expected": self.expected,
            "actual": self.actual,
            "retryable": self.retryable,
            "recovery_action": self.recovery_action,
        }
        # Additive only: legacy consumers see the exact pre-contract shape.
        if self.reason_code is not None:
            payload["reason_code"] = self.reason_code
        if self.details is not None:
            payload["details"] = self.details
        if self.recovery_commands is not None:
            payload["recovery_commands"] = list(self.recovery_commands)
        return payload


EVENT_FILE_RE = re.compile(r"^(ME-[A-Z0-9]{32})\.yaml$")


def detect_orphan_events(
    root: Path,
    event_root: str,
    *,
    chain_event_ids: Iterable[str] = (),
) -> list[str]:
    """Return immutable event IDs in ``event_root`` that no trusted chain reaches.

    Only ``ME-<32 hex>.yaml`` event bodies count; typed ``.receipt.yaml`` files
    and anything else are ignored.  A current-state projection that is missing
    or points at ``null`` while such events exist is not a legacy baseline: the
    history is orphaned and only an explicit takeover may start a new genesis.
    """

    directory = root.joinpath(*Path(event_root).parts)
    if not directory.is_dir():
        return []
    reachable = set(chain_event_ids)
    found = []
    for entry in directory.iterdir():
        match = EVENT_FILE_RE.match(entry.name)
        if match and entry.is_file() and match.group(1) not in reachable:
            found.append(match.group(1))
    return sorted(found)


def orphan_events_error(
    *,
    subject_id: str,
    state_path: str,
    event_root: str,
    orphaned: list[str],
    takeover_command: str,
) -> MaintenanceError:
    """The stable answer when a current-state projection lost its history."""

    return MaintenanceError(
        "MAINTAIN_TAKEOVER_REQUIRED",
        "current-state has no tip but immutable maintenance events exist",
        hash_type=None,
        conflict_object=state_path,
        expected="current-state latest_event_id pointing into the existing chain",
        actual=f"{len(orphaned)} orphaned event(s) under {event_root}",
        retryable=False,
        recovery_action="restore the current-state projection, or run an explicit takeover",
        reason_code="ORPHAN_EVENTS",
        details={"subject_id": subject_id, "orphaned_event_ids": orphaned[:50]},
        recovery_commands=[f"git checkout -- {state_path}", takeover_command],
    )


def event_id(payload: dict[str, Any]) -> str:
    """Return an intent-stable maintenance event identifier.

    The caller supplies the complete event body without ``event_id``.  No wall
    clock participates, so retries for the same task/review/evidence intent
    reuse the same immutable path.
    """

    return f"ME-{sha256(canonical(payload))[:32].upper()}"


def build_maintenance_event(
    *,
    component_id: str,
    subject_id: str,
    previous_event_id: str | None,
    task_id: str,
    review_range: str,
    actor: str,
    reason: str,
    maintained_at: str,
    event_type: str,
    before: dict[str, str | None],
    after: dict[str, str | None],
    evidence: list[dict[str, str]],
    changed_outputs: list[str],
    compatibility_view: str,
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not actor.strip() or not reason.strip():
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "maintenance actor and reason must be explicit",
            hash_type=None,
            conflict_object=subject_id,
            expected="non-empty actor and reason",
            actual=None,
            retryable=False,
            recovery_action="rerun with --actor and --reason",
        )
    try:
        parsed_time = datetime.fromisoformat(maintained_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "maintenance time must be a timezone-aware ISO-8601 value",
            hash_type=None,
            conflict_object=subject_id,
            expected="timezone-aware ISO-8601 maintained_at",
            actual=str(maintained_at),
            retryable=False,
            recovery_action="rerun with the verified or reviewed evidence timestamp",
        ) from exc
    if parsed_time.tzinfo is None:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "maintenance time must include a timezone",
            hash_type=None,
            conflict_object=subject_id,
            expected="timezone-aware ISO-8601 maintained_at",
            actual=maintained_at,
            retryable=False,
            recovery_action="rerun with an explicit timezone offset",
        )
    provenance = {
        "task_id": task_id,
        "review_range": review_range,
        "actor": actor.strip(),
        "reason": reason.strip(),
        "maintained_at": maintained_at,
        "evidence": evidence,
    }
    body: dict[str, Any] = {
        "schema_version": 1,
        "document_type": f"{component_id}-maintenance-event",
        "component_id": component_id,
        "subject_id": subject_id,
        "previous_event_id": previous_event_id,
        "event_type": event_type,
        **provenance,
        "before": before,
        "after": after,
        "provenance_sha256": sha256(canonical(provenance)),
        "changed_outputs": sorted(set(changed_outputs)),
        "compatibility_view": compatibility_view,
    }
    for key, value in (extra_fields or {}).items():
        if key in body or key == "event_id":
            raise ValueError(f"extra event field {key!r} would shadow a core field")
        body[key] = value
    body["event_id"] = event_id(body)
    return body


def verify_event_chain_tip(
    root: Path,
    *,
    event_root: str,
    latest_event_id: str | None,
) -> dict[str, Any] | None:
    if latest_event_id is None:
        return None
    relative = f"{event_root}/{latest_event_id}.yaml"
    path = safe_target(root, relative)
    if not path.is_file():
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "maintenance event chain tip is missing",
            hash_type=None,
            conflict_object=relative,
            expected=latest_event_id,
            actual=None,
            retryable=False,
            recovery_action="restore the immutable event or perform an explicit takeover",
        )
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            f"maintenance event chain tip is unreadable: {exc}",
            hash_type=None,
            conflict_object=relative,
            expected=latest_event_id,
            actual=None,
            retryable=False,
            recovery_action="restore the immutable event or perform an explicit takeover",
        ) from exc
    if not isinstance(value, dict) or value.get("event_id") != latest_event_id:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "maintenance event path and payload identity differ",
            hash_type=None,
            conflict_object=relative,
            expected=latest_event_id,
            actual=str(value.get("event_id")) if isinstance(value, dict) else None,
            retryable=False,
            recovery_action="restore the immutable event; never rewrite its identity",
        )
    canonical_payload = canonical(value)
    if raw != canonical_payload:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "immutable maintenance event bytes are not canonical",
            hash_type="event_sha256",
            conflict_object=relative,
            expected=sha256(canonical_payload),
            actual=sha256(raw),
            retryable=False,
            recovery_action="restore the original canonical event bytes; do not reformat event history",
        )
    unsigned = dict(value)
    unsigned.pop("event_id", None)
    recalculated = event_id(unsigned)
    if recalculated != latest_event_id:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "immutable maintenance event body no longer matches its identity",
            hash_type="event_sha256",
            conflict_object=relative,
            expected=latest_event_id,
            actual=recalculated,
            retryable=False,
            recovery_action="restore the original immutable event bytes; do not edit event history",
        )
    provenance = {
        key: value.get(key)
        for key in (
            "task_id", "review_range", "actor", "reason", "maintained_at",
            "evidence", "components",
        )
        if key in value
    }
    if "provenance_sha256" in value:
        recalculated_provenance = sha256(canonical(provenance))
        if value.get("provenance_sha256") != recalculated_provenance:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "immutable maintenance event provenance digest is invalid",
                hash_type="provenance_sha256",
                conflict_object=relative,
                expected=str(value.get("provenance_sha256")),
                actual=recalculated_provenance,
                retryable=False,
                recovery_action="restore the original immutable event bytes; do not edit event history",
            )
    return value


def verify_event_chain(
    root: Path,
    *,
    event_root: str,
    latest_event_id: str | None,
    event_receipt_root: str | None = None,
) -> dict[str, Any] | None:
    """Verify every immutable event (and optional typed receipt) through genesis."""

    if latest_event_id is None:
        return None
    seen: set[str] = set()
    current_id: str | None = latest_event_id
    tip: dict[str, Any] | None = None
    expected_owner: tuple[Any, Any, Any] | None = None
    while current_id is not None:
        if current_id in seen:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "maintenance event chain contains a cycle",
                hash_type=None,
                conflict_object=event_root,
                expected="acyclic previous_event_id chain",
                actual=current_id,
                retryable=False,
                recovery_action="restore the original immutable event chain",
            )
        seen.add(current_id)
        event = verify_event_chain_tip(
            root, event_root=event_root, latest_event_id=current_id
        )
        assert event is not None
        owner = (
            event.get("document_type"),
            event.get("component_id"),
            event.get("subject_id"),
        )
        if expected_owner is None:
            expected_owner = owner
            tip = event
        elif owner != expected_owner:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "maintenance event predecessor has a different owner or subject",
                hash_type=None,
                conflict_object=f"{event_root}/{current_id}.yaml",
                expected=str(expected_owner),
                actual=str(owner),
                retryable=False,
                recovery_action="restore the original owner-consistent event chain",
            )

        if event_receipt_root is not None:
            event_relative = f"{event_root}/{current_id}.yaml"
            event_path = safe_target(root, event_relative)
            receipt_relative = f"{event_receipt_root}/{current_id}.receipt.yaml"
            receipt_path = safe_target(root, receipt_relative)
            if not receipt_path.is_file():
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "immutable maintenance event receipt is missing",
                    hash_type=None,
                    conflict_object=receipt_relative,
                    expected=current_id,
                    actual=None,
                    retryable=False,
                    recovery_action="restore the immutable typed receipt or perform an explicit takeover",
                )
            receipt_raw = receipt_path.read_bytes()
            try:
                receipt = json.loads(receipt_raw.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "immutable maintenance event receipt is unreadable",
                    hash_type=None,
                    conflict_object=receipt_relative,
                    expected=current_id,
                    actual=str(exc),
                    retryable=False,
                    recovery_action="restore the immutable typed receipt or perform an explicit takeover",
                ) from exc
            if not isinstance(receipt, dict) or receipt_raw != canonical(receipt):
                raise MaintenanceError(
                    "MAINTAIN_EVENT_COLLISION",
                    "immutable maintenance event receipt bytes are not canonical",
                    hash_type="event_receipt_sha256",
                    conflict_object=receipt_relative,
                    expected=sha256(canonical(receipt)) if isinstance(receipt, dict) else None,
                    actual=sha256(receipt_raw),
                    retryable=False,
                    recovery_action="restore the original canonical typed receipt bytes",
                )
            expected_event_sha = sha256(event_path.read_bytes())
            if (
                receipt.get("event_id") != current_id
                or receipt.get("event_ref") != event_relative
                or receipt.get("event_sha256") != expected_event_sha
                or receipt.get("component_id") != event.get("component_id")
                or receipt.get("task_id") != event.get("task_id")
                or receipt.get("review_range") != event.get("review_range")
            ):
                raise MaintenanceError(
                    "MAINTAIN_EVENT_COLLISION",
                    "immutable maintenance event receipt no longer matches its event",
                    hash_type="event_receipt_sha256",
                    conflict_object=receipt_relative,
                    expected=expected_event_sha,
                    actual=str(receipt.get("event_sha256")),
                    retryable=False,
                    recovery_action="restore the original immutable event receipt bytes",
                )

        previous = event.get("previous_event_id")
        if previous is not None and not isinstance(previous, str):
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "maintenance event predecessor identity is invalid",
                hash_type=None,
                conflict_object=f"{event_root}/{current_id}.yaml",
                expected="event id or null",
                actual=str(previous),
                retryable=False,
                recovery_action="restore the original immutable event bytes",
            )
        current_id = previous
    return tip


def classify_maintenance_admission(
    *,
    subject_id: str,
    previous_event: dict[str, Any] | None,
    observed: dict[str, str | None],
    allow_rebind: bool = False,
    allow_takeover: bool = False,
    boundary: dict[str, Any] | None = None,
    advance: dict[str, Any] | None = None,
    candidate_event: dict[str, Any] | None = None,
    lane: str | None = None,
) -> str:
    """Classify only the boundary between events; event-internal gates stay strict.

    Without ``boundary``/``advance`` the behaviour is the original hash-equality
    admission.  Callers that implement the legal-advance contract pass:

    * ``boundary`` -- the ``legal_advance.judge_boundary`` verdict the caller
      computed from the on-disk projection *before* planning (its kind is
      ``exact`` / ``provenance-rewrite`` / ``recompute-equal`` / ``renderer-upgrade``);
    * ``advance`` -- the ADVANCE section of the event being planned, plus the
      ``candidate_event`` (with actor, reason and after-state) and the ``lane``.

    A valid ADVANCE admits an event-internal facts change as ``evidence-advance``
    (or ``rebind`` when authority moved too); an invalid one is refused with
    ``reason_code=ADVANCE_INVALID``.  A facts change without ADVANCE keeps the
    strict ``MAINTAIN_EVIDENCE_DRIFT`` answer.
    """

    if advance is not None:
        if boundary is None or candidate_event is None or lane is None:
            raise ValueError("advance admission requires boundary, candidate_event and lane")
        if boundary.get("class") != "LEGAL_CHANGE":
            raise ValueError("advance admission requires a legal boundary verdict")

    if previous_event is None:
        return "takeover" if allow_takeover else "legacy-baseline-observed"
    previous_after = previous_event.get("after")
    if not isinstance(previous_after, dict):
        if allow_takeover:
            return "takeover"
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "prior maintenance event has no trusted after-state",
            hash_type=None,
            conflict_object=subject_id,
            expected="trusted layered after-state",
            actual=None,
            retryable=False,
            recovery_action="run takeover as a separate dry-run-first action",
        )
    expected_authority = previous_after.get("authority_sha256")
    actual_authority = observed.get("authority_sha256")
    if expected_authority != actual_authority:
        if allow_rebind:
            expected_facts = previous_after.get("facts_sha256")
            actual_facts = observed.get("facts_sha256")
            if expected_facts != actual_facts and advance is not None:
                _require_valid_advance(
                    subject_id, advance, candidate_event, previous_event, lane,
                )
                return "rebind"
            if expected_facts != actual_facts:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "verified facts changed during an authority rebind",
                    hash_type="facts_sha256",
                    conflict_object=subject_id,
                    expected=expected_facts,
                    actual=actual_facts,
                    retryable=False,
                    recovery_action="run the component evidence flow before re-planning the rebind",
                )
            # A validated authority rebind may deterministically recompile the
            # living manual. Direct/manual target edits remain protected by the
            # compiler integrity checks and transaction target CAS.
            return "rebind"
        raise MaintenanceError(
            "MAINTAIN_REBIND_REQUIRED",
            "maintenance authority or scope changed",
            hash_type="authority_sha256",
            conflict_object=subject_id,
            expected=expected_authority,
            actual=actual_authority,
            retryable=False,
            recovery_action="review the authority delta, then run rebind with --actor and --reason",
        )
    expected_facts = previous_after.get("facts_sha256")
    actual_facts = observed.get("facts_sha256")
    if expected_facts != actual_facts and advance is not None and not allow_takeover:
        _require_valid_advance(subject_id, advance, candidate_event, previous_event, lane)
        # The deterministic artifacts are recompiled from the advanced facts in
        # the same event; the artifact boundary was judged by the caller.
        return "evidence-advance"
    if expected_facts != actual_facts:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "verified facts changed without a current component maintenance receipt",
            hash_type="facts_sha256",
            conflict_object=subject_id,
            expected=expected_facts,
            actual=actual_facts,
            retryable=False,
            recovery_action="run the component scan/reconcile/compile flow with current evidence",
        )
    expected_artifact = previous_after.get("artifact_sha256")
    actual_artifact = observed.get("artifact_sha256")
    if expected_artifact != actual_artifact and (boundary or {}).get("kind") == "renderer-upgrade":
        # Same facts, deterministic output of a newer renderer for the same
        # document: provenance only (judged and evidenced by the caller).
        return "provenance-advance"
    if expected_artifact != actual_artifact:
        raise MaintenanceError(
            "MAINTAIN_CONTENT_CONFLICT",
            "current living-manual or compatibility artifact differs from the planned baseline",
            hash_type="artifact_sha256",
            conflict_object=subject_id,
            expected=expected_artifact,
            actual=actual_artifact,
            retryable=True,
            recovery_action="rerun dry-run and merge or restore the current deterministic artifact",
        )
    return "provenance-advance"


def _require_valid_advance(
    subject_id: str,
    advance: dict[str, Any],
    candidate_event: dict[str, Any] | None,
    previous_event: dict[str, Any],
    lane: str | None,
) -> None:
    errors = validate_advance(
        advance,
        event=candidate_event or {},
        previous_after=previous_event.get("after") if isinstance(previous_event.get("after"), dict) else None,
        lane=str(lane),
        previous_fingerprint_versions=previous_event.get("fingerprint_versions"),
    )
    if errors:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "ADVANCE section is not acceptable",
            hash_type="facts_sha256",
            conflict_object=subject_id,
            expected="valid pomaster-advance/v1 section",
            actual="; ".join(errors[:5]),
            retryable=False,
            recovery_action="rerun with explicit --actor/--reason and the verification evidence that produced the change",
            reason_code="ADVANCE_INVALID",
            details={"errors": errors[:50]},
        )


def ensure_immutable_event(
    root: Path,
    *,
    event_root: str,
    event: dict[str, Any],
) -> tuple[str, bytes, bool]:
    relative = f"{event_root}/{event['event_id']}.yaml"
    payload = canonical(event)
    path = safe_target(root, relative)
    if path.is_file():
        current = path.read_bytes()
        if current != payload:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "existing immutable event has a different canonical payload",
                hash_type="event_sha256",
                conflict_object=relative,
                expected=sha256(payload),
                actual=sha256(current),
                retryable=False,
                recovery_action="preserve the existing event and investigate the intent collision",
            )
        return relative, payload, False
    return relative, payload, True


def canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def safe_target(root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or any(part in {"", ".", ".."} for part in pure.parts):
        raise TransactionError(f"unsafe transaction target: {relative!r}")
    if (
        not relative.startswith("outputs/")
        and relative not in GENERATED_GUIDE_TARGETS
    ) or "\\" in relative or ":" in relative:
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


def safe_read_source(root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if (
        pure.is_absolute()
        or not pure.parts
        or "\\" in relative
        or ":" in relative
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise TransactionError(f"unsafe transaction read source: {relative!r}")
    root = root.resolve()
    path = root.joinpath(*pure.parts)
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise TransactionError(f"transaction read source escapes project root: {relative}") from exc
    current = root
    for part in pure.parts:
        current = current / part
        if current.exists() and (
            current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction())
        ):
            raise TransactionError(f"linked transaction read source is forbidden: {relative}")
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
    read_set_sha256: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    terminal_states = [
        path
        for path in (STATE_PATH, BACKEND_STATE_PATH, ROOT_MAINTENANCE_STATE_PATH)
        if path in payloads
    ]
    ordered = [
        *sorted(path for path in payloads if path not in terminal_states),
        *terminal_states,
    ]
    changed = {
        path: payloads[path]
        for path in ordered
        if not safe_target(root, path).is_file() or safe_target(root, path).read_bytes() != payloads[path]
    }
    transaction_id, plan_sha = plan_id(task_id, review_range, payloads)
    active = active_journals(root)
    if active:
        raise TransactionError(
            "active transaction requires recovery: " + ", ".join(str(path) for path in active)
        )
    if not changed:
        descriptor = -1
        lock_path: Path | None = None
        try:
            descriptor, lock_path = _lock(root)
            for relative, expected in sorted((read_set_sha256 or {}).items()):
                source = safe_read_source(root, relative)
                actual = sha256(source.read_bytes()) if source.is_file() else None
                if actual == expected:
                    continue
                is_target = relative in payloads
                raise MaintenanceError(
                    "MAINTAIN_CONTENT_CONFLICT" if is_target else "MAINTAIN_EVIDENCE_DRIFT",
                    (
                        "target bytes changed after dry-run planning"
                        if is_target
                        else "maintenance evidence changed after planning"
                    ),
                    hash_type="artifact_sha256" if is_target else "facts_sha256",
                    conflict_object=relative,
                    expected=expected,
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun scan/reconcile and dry-run against the current bytes",
                )
            for relative, payload in sorted(payloads.items()):
                if relative in (read_set_sha256 or {}):
                    continue
                target = safe_target(root, relative)
                actual = sha256(target.read_bytes()) if target.is_file() else None
                expected = sha256(payload)
                if actual != expected:
                    raise MaintenanceError(
                        "MAINTAIN_CONTENT_CONFLICT",
                        "target bytes changed while validating an already-current plan",
                        hash_type="artifact_sha256",
                        conflict_object=relative,
                        expected=expected,
                        actual=actual,
                        retryable=True,
                        recovery_action="rerun dry-run against the current target bytes",
                    )
            return {
                "committed": False, "decision": "already_current", "transaction_id": transaction_id,
                "changed_outputs": [], "plan_sha256": plan_sha,
            }
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if lock_path is not None:
                lock_path.unlink(missing_ok=True)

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
        before_sha = (
            (read_set_sha256 or {})[relative]
            if relative in (read_set_sha256 or {})
            else (sha256(before) if before is not None else None)
        )
        entries.append({
            "path": relative,
            "before_sha256": before_sha,
            "after_sha256": sha256(changed[relative]),
            "stage": stage.relative_to(root).as_posix(),
            "backup": (backup_root / f"{index:04d}.before").relative_to(root).as_posix(),
            "replaced": False,
            "backed_up": False,
        })
    journal = {
        "schema_version": 1,
        "document_type": "pomaster-transaction-journal",
        "transaction_id": transaction_id,
        "task_id": task_id,
        "review_range": review_range,
        "plan_sha256": plan_sha,
        "source_generation_sha256": source_generation_sha256,
        "read_set_sha256": dict(sorted((read_set_sha256 or {}).items())),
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
        for relative, expected in sorted((read_set_sha256 or {}).items()):
            # A path that is also a transaction target is guarded by the
            # before_sha256 CAS below.  Skipping it here preserves the stable
            # CONTENT_CONFLICT classification instead of misreporting target
            # drift as evidence drift.
            if relative in payloads:
                continue
            source = safe_read_source(root, relative)
            actual = sha256(source.read_bytes()) if source.is_file() else None
            if actual != expected:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    f"maintenance evidence changed after planning: {relative}",
                    hash_type="facts_sha256",
                    conflict_object=relative,
                    expected=expected,
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun scan/reconcile and dry-run against the current evidence bytes",
                )
        fail_after = int(os.environ.get("POMASTER_FAIL_AFTER_REPLACE", "-1"))
        for index, entry in enumerate(entries):
            target = safe_target(root, entry["path"])
            actual = sha256(target.read_bytes()) if target.is_file() else None
            if actual != entry["before_sha256"]:
                raise MaintenanceError(
                    "MAINTAIN_CONTENT_CONFLICT",
                    f"target bytes changed after dry-run planning: {entry['path']}",
                    hash_type="artifact_sha256",
                    conflict_object=entry["path"],
                    expected=entry["before_sha256"],
                    actual=actual,
                    retryable=True,
                    recovery_action="rerun dry-run against the new bytes; never update the expected hash in place",
                )
            backup = safe_target(root, entry["backup"])
            backup.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                os.replace(target, backup)
                # Recorded before the install so a failed install still rolls
                # the prior bytes back instead of stranding them in the backup
                # root under a journal stamped "rolled_back".
                entry["backed_up"] = True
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
            if not entry["replaced"] and not entry.get("backed_up"):
                continue
            target = safe_target(root, entry["path"])
            backup = safe_target(root, entry["backup"])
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
        terminal_state_path = (
            ROOT_MAINTENANCE_STATE_PATH
            if any(entry["path"] == ROOT_MAINTENANCE_STATE_PATH for entry in entries)
            else STATE_PATH
        )
        state_target = root / terminal_state_path
        current_state_committed = any(
            entry["path"] == terminal_state_path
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
