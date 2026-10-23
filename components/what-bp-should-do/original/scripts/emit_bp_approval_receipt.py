#!/usr/bin/env python3
"""Build the deterministic BP approval receipt that promotes a compiled blueprint to published.

The receipt binds the blueprint's semantic fingerprint (schema 2), so it stays
valid when the compiled candidate is promoted to published.  ``--from-working-sources``
signs the candidate compiled in memory from ``outputs/bp/10_working`` (what the
next maintenance will publish) instead of the file currently on disk.  An
already-published baseline can only be approved after the fact with
``--retroactive --reason "<why>"``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from bp_contract import (
    APPROVAL_RECEIPT_OUTPUT,
    BLUEPRINT_OUTPUT,
    ContractError,
    build_approval_receipt,
    build_publish_outputs,
    load_object,
)


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--approval-id", required=True)
    parser.add_argument("--approver-authority", required=True)
    parser.add_argument("--approver-ref", required=True)
    parser.add_argument("--scope-id", action="append", default=[])
    parser.add_argument("--evidence", action="append", default=[])
    parser.add_argument("--approved-at", required=True)
    parser.add_argument("--effective-from", required=True)
    parser.add_argument("--supersedes", action="append", default=[])
    parser.add_argument("--reason", help="human-readable rationale; required with --retroactive")
    parser.add_argument(
        "--retroactive",
        action="store_true",
        help="approve an already-published baseline after the fact (requires --reason)",
    )
    parser.add_argument(
        "--from-working-sources",
        action="store_true",
        help="sign the candidate compiled in memory from outputs/bp/10_working instead of the published file",
    )
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        if args.from_working_sources:
            _files, blueprint_document = build_publish_outputs(root)
        else:
            blueprint_document = load_object(root / BLUEPRINT_OUTPUT)
        receipt = build_approval_receipt(
            blueprint_document,
            approval_id=args.approval_id,
            approver_authority=args.approver_authority,
            approver_ref=args.approver_ref,
            scope_ids=args.scope_id,
            evidence_refs=args.evidence,
            approved_at=args.approved_at,
            effective_from=args.effective_from,
            supersedes=args.supersedes,
            retroactive=args.retroactive,
            retroactive_reason=args.reason if args.retroactive else None,
        )
        receipt_path = root / APPROVAL_RECEIPT_OUTPUT
        payload = (json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        if args.confirm:
            _atomic_write(receipt_path, payload)
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "output": APPROVAL_RECEIPT_OUTPUT,
            "receipt": receipt,
            "reason": args.reason,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
