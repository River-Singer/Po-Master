#!/usr/bin/env python3
"""Build the deterministic BP maintenance receipt without modifying Trellis."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from bp_contract import (
    RECEIPT_OUTPUT,
    ContractError,
    atomic_write_set,
    build_maintenance_receipt,
    canonical_bytes,
    project_path,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--review-range", required=True)
    parser.add_argument("--reviewed-at", required=True)
    parser.add_argument("--decision", choices=("changed", "already_current", "no_relevant_impact", "blocked"), required=True)
    parser.add_argument("--reviewed-path", action="append", default=[])
    parser.add_argument("--affected-id", action="append", default=[])
    parser.add_argument("--changed-output", action="append", default=[])
    parser.add_argument("--validation", action="append", default=[])
    parser.add_argument("--evidence", action="append", default=[])
    parser.add_argument("--reason", required=True)
    parser.add_argument("--blocker", action="append", default=[])
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        document = build_maintenance_receipt(
            task_id=args.task_id,
            review_range=args.review_range,
            reviewed_at=args.reviewed_at,
            decision=args.decision,
            reviewed_paths=args.reviewed_path,
            affected_ids=args.affected_id,
            changed_outputs=args.changed_output,
            validations=args.validation,
            evidence=args.evidence,
            reason=args.reason,
            blockers=args.blocker,
        )
        target, relative = project_path(root, RECEIPT_OUTPUT, ("outputs/bp",))
        payload = canonical_bytes(document)
        current = target.read_bytes() if target.is_file() else None
        changed = current != payload
        if args.confirm and changed:
            atomic_write_set({target: payload}, protect_generated=False)
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "changed": changed,
            "output": relative,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "receipt": document,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
