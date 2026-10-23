#!/usr/bin/env python3
"""Create, audit, update, and reconcile the Frontend action responsibility RTM."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import sys
from pathlib import Path

from delivery_truth_contract import (
    MATRIX_PATH,
    DeliveryTruthError,
    apply_disposition_patch,
    atomic_write,
    load_object,
    pretty_bytes,
    reconcile_matrix,
    validate_matrix_document,
)


def run(args: argparse.Namespace) -> tuple[dict, int]:
    root = args.project_root.resolve()
    target = root / MATRIX_PATH
    if args.command == "init" and target.exists():
        raise DeliveryTruthError(f"init refuses to overwrite existing matrix: {MATRIX_PATH}")
    existing = load_object(target) if target.is_file() else None
    candidate = reconcile_matrix(root, existing)
    if args.command == "update":
        candidate = apply_disposition_patch(candidate, load_object(args.patch))
        candidate = reconcile_matrix(root, candidate)
    if args.command == "audit":
        if existing is None:
            raise DeliveryTruthError(f"required persisted artifact is missing: {MATRIX_PATH}")
        candidate = validate_matrix_document(root, existing, require_complete=False)
    payload = pretty_bytes(candidate)
    changed = not target.is_file() or target.read_bytes() != payload
    if args.command != "audit" and args.confirm and changed:
        atomic_write(target, payload)
    coverage = candidate["coverage"]
    return {
        "ok": coverage["state"] == "complete" or args.command in {"init", "update", "reconcile"},
        "dry_run": args.command == "audit" or not args.confirm,
        "decision": "changed" if changed else "already_current",
        "output": MATRIX_PATH,
        "coverage_state": coverage["state"],
        "coverage": coverage,
        "denominator_sha256": candidate["denominator_sha256"],
        "matrix_semantic_sha256": candidate["matrix_semantic_sha256"],
        "retired_responsibility_ids": candidate["retired_responsibility_ids"],
        "blockers": candidate["blockers"],
        "changed_outputs": [MATRIX_PATH] if changed else [],
    }, 1 if args.command == "audit" and coverage["state"] != "complete" else 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    sub.add_parser("audit")
    update = sub.add_parser("update")
    update.add_argument("--patch", type=Path, required=True)
    sub.add_parser("reconcile")
    args = parser.parse_args(argv)
    try:
        report, status = run(args)
    except (DeliveryTruthError, OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        errors = exc.args[0] if exc.args and isinstance(exc.args[0], list) else [str(exc)]
        report, status = {
            "ok": False,
            "dry_run": not args.confirm,
            "decision": "blocked",
            "changed_outputs": [],
            "blockers": [{"code": "ACTION-RESPONSIBILITY-FAILED", "message": item} for item in errors],
        }, 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
