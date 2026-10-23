"""Shared command-line conventions for PoMaster scripts (P5-1, PM-CLI-06/07).

Every script entry point calls :func:`configure_utf8_console` as the first
statement of ``main()`` so Chinese help text, reasons and JSON never die with
``UnicodeEncodeError`` on a GBK / ASCII console (Windows ``cmd``, CI runners).
Setting ``PYTHONUTF8=1`` remains the recommended belt-and-braces option.

Stdlib only; importing this module has no side effects.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO


def configure_utf8_console() -> None:
    """Re-encode stdout / stderr as UTF-8 (call before argparse prints anything)."""

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # a detached or closed stream keeps its encoding
            continue


def print_json(payload: Any, *, stream: TextIO | None = None) -> None:
    """Print a JSON report the PoMaster way: readable UTF-8, sorted keys, indent 2."""

    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), file=stream or sys.stdout)


def dry_run_fields(confirm: bool) -> dict[str, bool]:
    """``{"dry_run": not confirm}`` -- the one spelling of the dry-run flag in reports."""

    return {"dry_run": not confirm}


def emit_dry_run_notice(confirm: bool, *, stream: TextIO | None = None) -> None:
    """Tell a human on stderr that nothing was written without ``--confirm``."""

    if not confirm:
        print("预演模式，未写入；加 --confirm 落盘 / dry run, nothing written; add --confirm to write",
              file=stream or sys.stderr)
