#!/usr/bin/env python3
"""Validate and optionally publish a formal, base-bound BP decision delta."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from bp_contract import ContractError, atomic_write_set, canonical_bytes, load_object, resolve_delta_output, validate_delta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--delta", type=Path, required=True)
    parser.add_argument("--output", required=True, help="project-relative outputs/bp/30_publish/decision-deltas/<ID>.yaml")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        baseline = load_object(args.baseline.resolve())
        delta = load_object(args.delta.resolve())
        validate_delta(delta, baseline)
        target, relative = resolve_delta_output(root, args.output, delta["delta"]["id"])
        payload = canonical_bytes(delta)
        current = target.read_bytes() if target.is_file() else None
        changed = current != payload
        if args.confirm and changed:
            atomic_write_set({target: payload}, protect_generated=False)
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "changed": changed,
            "output": relative,
            "delta_id": delta["delta"]["id"],
            "sha256": hashlib.sha256(payload).hexdigest(),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ContractError, OSError, ValueError) as exc:
        errors = exc.errors if isinstance(exc, ContractError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
