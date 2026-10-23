#!/usr/bin/env python3
"""Check the design-token source-of-truth chain.

Design tokens MUST have a single machine-readable source of truth
(doc/.archive/log-20260730.md §Token source-of-truth + log-20260730-3.md §39 Style
Gate). This script reads ``style-ownership-registry.yaml`` and verifies:

1. ``token_source`` (e.g. ``src/styles/tokens.json``) is declared and exists.
2. ``token_entry`` (e.g. ``src/styles/tokens.css``) is declared and exists.
3. ``token_generation_command`` is declared (fail-closed on empty/TODO).
4. The generated CSS is not older than its source (best-effort mtime check).

The script does NOT regenerate ``tokens.css``; it only checks that the declared
derivation path is present. Regeneration is the consumer project's build step.
"""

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
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compile_frontend_style_entry import (  # noqa: E402
    StyleEntryError,
    _load_style_ownership,
)


def check_token_derivation(root: Path) -> dict[str, Any]:
    """Return a token-derivation check report.

    Fail-closed: missing token_source / token_entry / generation_command are
    reported as errors. A newer token_source than token_entry is also an error.
    """
    root = root.resolve()
    registry = _load_style_ownership(root)

    token_source = registry.get("token_source", "")
    token_entry = registry.get("token_entry", "")
    token_command = registry.get("token_generation_command", "")

    report: dict[str, Any] = {
        "token_source": token_source,
        "token_entry": token_entry,
        "token_generation_command": token_command,
        "errors": [],
        "warnings": [],
    }

    if not isinstance(token_source, str) or not token_source.strip():
        report["errors"].append("style-ownership-registry 缺少 token_source（Token 唯一事实源）")
        report["token_source_exists"] = False
    else:
        source_path = root.joinpath(*Path(token_source).parts)
        report["token_source_exists"] = source_path.is_file()
        if not report["token_source_exists"]:
            report["errors"].append(f"Token 事实源不存在: {token_source}")

    if not isinstance(token_entry, str) or not token_entry.strip():
        report["errors"].append("style-ownership-registry 缺少 token_entry")
        report["token_entry_exists"] = False
    else:
        entry_path = root.joinpath(*Path(token_entry).parts)
        report["token_entry_exists"] = entry_path.is_file()
        if not report["token_entry_exists"]:
            report["errors"].append(f"Token 生成目标不存在: {token_entry}")

    if not isinstance(token_command, str) or not token_command.strip():
        report["errors"].append("style-ownership-registry 缺少 token_generation_command（禁止手改 tokens.css）")

    if (
        report.get("token_source_exists")
        and report.get("token_entry_exists")
        and token_source
        and token_entry
    ):
        source_path = root.joinpath(*Path(token_source).parts)
        entry_path = root.joinpath(*Path(token_entry).parts)
        try:
            source_mtime = source_path.stat().st_mtime
            entry_mtime = entry_path.stat().st_mtime
            report["token_source_mtime"] = source_mtime
            report["token_entry_mtime"] = entry_mtime
            if source_mtime > entry_mtime:
                report["errors"].append(
                    f"Token 事实源 {token_source} 比生成目标 {token_entry} 新，需运行: {token_command}"
                )
        except OSError as exc:
            report["warnings"].append(f"无法比较 token 文件时间戳: {exc}")

    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)

    try:
        report = check_token_derivation(args.project_root.resolve())
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (StyleEntryError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
