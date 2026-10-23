#!/usr/bin/env python3
"""Compile the deterministic one-page predevelopment confirmation artifacts."""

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
    CONFIRMATION_MARKDOWN_PATH,
    CONFIRMATION_PATH,
    DeliveryTruthError,
    atomic_write,
    build_predevelopment_confirmation,
    pretty_bytes,
    render_predevelopment_confirmation,
)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    root = args.project_root.resolve()
    try:
        document = build_predevelopment_confirmation(root)
        payloads = {
            root / CONFIRMATION_PATH: pretty_bytes(document),
            root / CONFIRMATION_MARKDOWN_PATH: render_predevelopment_confirmation(document),
        }
        changed = [
            path for path, payload in payloads.items()
            if not path.is_file() or path.read_bytes() != payload
        ]
        if args.confirm:
            for path in sorted(changed, key=lambda item: item.as_posix()):
                atomic_write(path, payloads[path])
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "decision": "already_current" if not changed else "changed",
            "changed_outputs": [path.relative_to(root).as_posix() for path in changed],
            "confirmation_id": document["confirmation_id"],
            "semantic_sha256": document["semantic_sha256"],
            "document": document,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (DeliveryTruthError, OSError, UnicodeError, ValueError, KeyError) as exc:
        code = getattr(exc, "code", "PREDEVELOPMENT-CONFIRMATION-FAILED")
        structured_blockers = getattr(exc, "blockers", None)
        if structured_blockers:
            blockers = structured_blockers
        else:
            errors = exc.args[0] if exc.args and isinstance(exc.args[0], list) else [str(exc)]
            blockers = [{"code": code, "message": item} for item in errors]
        print(json.dumps({
            "ok": False,
            "dry_run": not args.confirm,
            "decision": code,
            "changed_outputs": [],
            "blockers": blockers,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
