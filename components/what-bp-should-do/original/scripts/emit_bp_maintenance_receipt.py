#!/usr/bin/env python3
"""Build the deterministic BP maintenance receipt without modifying Trellis."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bp_contract import (
    ContractError,
    MaintenanceError,
    atomic_write_set,
    plan_bp_maintenance,
    publish_plan,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--review-range", required=True)
    parser.add_argument("--reviewed-at", required=True)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--decision", choices=("changed", "already_current", "no_relevant_impact", "blocked"), required=True)
    parser.add_argument("--reviewed-path", action="append", default=[])
    parser.add_argument("--affected-id", action="append", default=[])
    parser.add_argument("--changed-output", action="append", default=[])
    parser.add_argument("--validation", action="append", default=[])
    parser.add_argument("--evidence", action="append", default=[])
    parser.add_argument("--reason", required=True)
    parser.add_argument("--blocker", action="append", default=[])
    parser.add_argument("--rebind", action="store_true", help="explicitly accept a reviewed BP authority/scope change")
    parser.add_argument("--takeover", action="store_true", help="explicitly replace untrusted legacy/manual BP artifacts")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        plan = plan_bp_maintenance(
            root,
            task_id=args.task_id,
            review_range=args.review_range,
            reviewed_at=args.reviewed_at,
            actor=args.actor,
            decision=args.decision,
            reviewed_paths=args.reviewed_path,
            affected_ids=args.affected_id,
            changed_outputs=args.changed_output,
            validations=args.validation,
            evidence=args.evidence,
            reason=args.reason,
            blockers=args.blocker,
            allow_rebind=args.rebind,
            allow_takeover=args.takeover,
        )
        output_plan = publish_plan(root, plan["files"])
        changed = any(item["status"] != "unchanged" for item in output_plan)
        written = atomic_write_set(
            plan["files"],
            protect_generated=False,
            expected_sha256=plan["expected_sha256"],
        ) if args.confirm else []
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "changed": changed,
            "output": plan["receipt_path"],
            "event_path": plan["event_path"],
            "event_receipt_path": plan["event_receipt_path"],
            "plan": output_plan,
            "written": [Path(item).relative_to(root).as_posix() for item in written],
            "read_set_sha256": plan["read_set_sha256"],
            "receipt": plan["compatibility_receipt"],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except MaintenanceError as exc:
        print(json.dumps({"ok": False, "error": exc.as_dict(), "errors": [exc.message]}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
