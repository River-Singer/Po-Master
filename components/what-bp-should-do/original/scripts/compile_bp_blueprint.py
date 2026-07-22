#!/usr/bin/env python3
"""Validate BP working sources and deterministically compile the published blueprint and manual."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bp_contract import (
    BLUEPRINT_OUTPUT,
    MANUAL_OUTPUT,
    ContractError,
    atomic_write_set,
    build_publish_outputs,
    publish_plan,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--confirm", action="store_true", help="atomically write both locked outputs")
    action.add_argument("--check", action="store_true", help="fail unless both outputs are current")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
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
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
