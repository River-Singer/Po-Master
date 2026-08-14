#!/usr/bin/env python3
"""Derive the business-readiness working file from the gap-conflict-register.

GAP-POM-003: the consumer-side project adapter used to bucket gaps by the
``blocking`` field without first excluding ``state == resolved`` (or
``status == resolved``) gaps. A gap that has been resolved must not pollute
capability blockers, even if the author forgot to flip ``blocking`` to false.

This producer is the official, testable replacement. It reads:

  outputs/bp/10_working/04_gap-conflict-register.yaml
  outputs/bp/10_working/01_background-card.yaml

and writes:

  outputs/bp/10_working/07_business-readiness.yaml

Rules:

- Only gaps whose ``state``/``status`` is NOT ``resolved`` participate in
  readiness.
- A scope is ``blocked`` when at least one unresolved ``blocking: true`` gap
  lists it in ``affected_ids``.
- A scope is ``conditional`` when it has no blocking gaps but at least one
  unresolved ``blocking: false`` (or unset) gap.
- A scope is ``ready`` when no unresolved gap affects it.
- ``blocker_ids`` = unresolved blocking gap IDs affecting the scope.
- ``advisory_ids`` = unresolved non-blocking gap IDs affecting the scope.
- ``owner`` is copied from ``background-card.blueprint.issued_by`` if present,
  otherwise left as a TODO placeholder.

The derived document is validated by ``bp_contract.validate_readiness`` before
write, so the fail-closed invariant (resolved gaps never appear in
blocker_ids/advisory_ids) is enforced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bp_contract import (  # noqa: E402
    ContractError,
    canonical_bytes,
    validate_gap_conflict_register,
    validate_readiness,
)

GAP_REGISTER_PATH = "outputs/bp/10_working/04_gap-conflict-register.yaml"
BACKGROUND_CARD_PATH = "outputs/bp/10_working/01_background-card.yaml"
OUTPUT_PATH = "outputs/bp/10_working/07_business-readiness.yaml"


def _canonical(value: Any) -> bytes:
    return canonical_bytes(value)


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read JSON-compatible YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"document root must be an object: {path}")
    return value


def _project_path(root: Path, relative: str) -> Path:
    rel = relative
    if "\\" in rel or PurePosixPath(rel).is_absolute() or ".." in PurePosixPath(rel).parts:
        raise ContractError(f"unsafe BP output path: {rel}")
    target = root.joinpath(*PurePosixPath(rel).parts)
    try:
        target.resolve(strict=False).relative_to(root.resolve())
    except ValueError as exc:
        raise ContractError(f"output path escapes project root: {rel}") from exc
    return target


def _gap_state(gap: dict[str, Any]) -> str:
    """Return the lifecycle state of a gap, accepting ``state`` or ``status``."""
    for key in ("state", "status"):
        value = gap.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _is_resolved(gap: dict[str, Any]) -> bool:
    return _gap_state(gap) == "resolved"


def _is_blocking(gap: dict[str, Any]) -> bool:
    """A gap blocks by default unless explicitly marked ``blocking: false``."""
    blocking = gap.get("blocking")
    if isinstance(blocking, bool):
        return blocking
    if isinstance(blocking, str):
        return blocking.strip().lower() not in {"false", "no", "0"}
    return True


def _affected_ids(gap: dict[str, Any]) -> set[str]:
    raw = gap.get("affected_ids")
    if not isinstance(raw, list):
        return set()
    return {str(item).strip() for item in raw if isinstance(item, str) and item.strip()}


def derive_business_readiness(root: Path) -> dict[str, Any]:
    """Derive the business-readiness document from gap-conflict-register.

    Returns the document dict. Raises ``ContractError`` on malformed input.
    """
    root = root.resolve()
    gap_register = _load_object(_project_path(root, GAP_REGISTER_PATH))
    background = _load_object(_project_path(root, BACKGROUND_CARD_PATH))

    # Validate the register and collect resolved gap ids for the invariant check.
    _, resolved_gap_ids = validate_gap_conflict_register(gap_register)

    scope_ids = background.get("scope_ids")
    if not isinstance(scope_ids, list) or not all(isinstance(s, str) for s in scope_ids):
        raise ContractError("background-card.scope_ids must be a list of stable IDs")
    scope_ids_set = set(scope_ids)
    if len(scope_ids_set) != len(scope_ids):
        raise ContractError("background-card.scope_ids contains duplicate IDs")

    owner = ""
    blueprint = background.get("blueprint")
    if isinstance(blueprint, dict):
        owner = str(blueprint.get("issued_by", "")).strip()

    # Bucket unresolved gaps by affected scope.
    blocking_by_scope: dict[str, list[str]] = {sid: [] for sid in scope_ids_set}
    advisory_by_scope: dict[str, list[str]] = {sid: [] for sid in scope_ids_set}
    for gap in gap_register.get("gaps", []) or []:
        if not isinstance(gap, dict):
            continue
        if _is_resolved(gap):
            continue
        gid = gap.get("id")
        if not isinstance(gid, str) or not gid:
            continue
        for sid in _affected_ids(gap):
            if sid not in scope_ids_set:
                raise ContractError(
                    f"gap {gid} affected_ids contains unknown scope {sid}"
                )
            if _is_blocking(gap):
                blocking_by_scope[sid].append(gid)
            else:
                advisory_by_scope[sid].append(gid)

    scopes: list[dict[str, Any]] = []
    for sid in sorted(scope_ids_set):
        blockers = sorted(blocking_by_scope[sid])
        advisories = sorted(advisory_by_scope[sid])
        if blockers:
            state = "blocked"
        elif advisories:
            state = "conditional"
        else:
            state = "ready"
        scope: dict[str, Any] = {
            "id": sid,
            "state": state,
            "blocker_ids": blockers,
            "advisory_ids": advisories,
        }
        if owner:
            scope["owner"] = owner
        scopes.append(scope)

    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "business-readiness",
        "authority": "bp-owner",
        "scopes": scopes,
    }
    validate_readiness(document, scope_ids_set, resolved_gap_ids)
    return document


def _atomic_write(target: Path, payload: bytes) -> bool:
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the derived readiness file (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        document = derive_business_readiness(args.project_root)
        payload = _canonical(document)
        target = _project_path(args.project_root, OUTPUT_PATH)
        if not target.is_file():
            status = "added"
        elif target.read_bytes() == payload:
            status = "unchanged"
        else:
            status = "changed"
        if args.confirm and status != "unchanged":
            _atomic_write(target, payload)
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "output": OUTPUT_PATH,
            "status": status,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "scopes": [
                {"id": s["id"], "state": s["state"],
                 "blocker_ids": s["blocker_ids"], "advisory_ids": s["advisory_ids"],
                 "blocker_count": len(s["blocker_ids"]),
                 "advisory_count": len(s["advisory_ids"])}
                for s in document["scopes"]
            ],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
