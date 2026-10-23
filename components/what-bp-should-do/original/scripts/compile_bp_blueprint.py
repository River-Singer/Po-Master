#!/usr/bin/env python3
"""Validate BP working sources and deterministically compile the published blueprint and manual.

``--promote --approval-receipt <path>`` promotes the compiled candidate: the
receipt must currently approve the candidate's semantic fingerprint, then the
background card's lifecycle fields become published/approved/effective and the
background card, blueprint and guide are written as one atomic set.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from bp_contract import (
    BLUEPRINT_OUTPUT,
    MANUAL_OUTPUT,
    ContractError,
    approval_receipt_command,
    atomic_write_set,
    blueprint_semantic_sha256,
    build_publish_outputs,
    plan_promotion,
    publish_plan,
)


def _promote(root: Path, args: argparse.Namespace) -> dict:
    if args.check:
        raise ContractError("--promote cannot be combined with --check")
    if args.approval_receipt is None:
        raise ContractError("--promote requires --approval-receipt <path>")
    at = args.at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    promotion = plan_promotion(root, receipt_path=args.approval_receipt, at=at)
    plan = publish_plan(root, promotion["files"])
    written = atomic_write_set(
        promotion["files"], expected_sha256=promotion["expected_sha256"]
    ) if args.confirm else []
    document = promotion["document"]
    return {
        "ok": True,
        "dry_run": not args.confirm,
        "promoted": True,
        "from_state": promotion["from_state"],
        "at": at,
        "approval_id": promotion["receipt"].get("approval_id"),
        "blueprint_sha256": document["blueprint"]["sha256"],
        "blueprint_semantic_sha256": blueprint_semantic_sha256(document),
        "outputs": sorted(item["path"] for item in plan),
        "plan": plan,
        "written": sorted(Path(item).relative_to(root).as_posix() for item in written),
    }


def _promotion_recovery(root: Path) -> list[str]:
    try:
        _files, candidate = build_publish_outputs(root)
    except (ContractError, OSError, ValueError):
        return [approval_receipt_command(None, retroactive=False)]
    state = (candidate.get("blueprint") or {}).get("artifact_state")
    return [approval_receipt_command(candidate, retroactive=state == "published")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--confirm", action="store_true", help="atomically write the locked outputs")
    action.add_argument("--check", action="store_true", help="fail unless both outputs are current")
    parser.add_argument(
        "--promote", action="store_true",
        help="promote the compiled candidate to published under a matching approval receipt",
    )
    parser.add_argument("--approval-receipt", type=Path, help="approval receipt that must approve the candidate")
    parser.add_argument("--at", help="promotion instant (ISO-8601 with timezone); defaults to now")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        if args.promote:
            print(json.dumps(_promote(root, args), ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        files, document = build_publish_outputs(root)
        plan = publish_plan(root, files)
        if args.check and any(item["status"] != "unchanged" for item in plan):
            raise ContractError("published BP outputs are missing or stale")
        written = atomic_write_set(files) if args.confirm else []
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm and not args.check,
            "checked": args.check,
            "blueprint_sha256": document["blueprint"]["sha256"],
            "outputs": [BLUEPRINT_OUTPUT, MANUAL_OUTPUT],
            "plan": plan,
            "written": [Path(item).relative_to(root).as_posix() for item in written],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        payload: dict = {"ok": False, "errors": errors}
        if args.promote:
            payload["recovery_commands"] = _promotion_recovery(root)
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
