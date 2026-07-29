#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install pomaster spec-enforcement patches into a consumer project.

Patches two files in the consumer project (NOT pomaster itself):

1. ``.claude/hooks/session-start.py`` — injects two extra blocks into the
   SessionStart hook output:
     - ``<spec-tldr>`` — a concatenated frontmatter TL;DR of every protocol
       under ``.trellis/spec/frontend/*.md`` (parsed at hook runtime; ~8 KB)
     - ``<spec-bound>`` — the FULL body of every protocol listed in the
       active task's ``task.json.spec_binding.protocols``
   Both blocks land inside the hook's ``additionalContext`` payload.

2. ``.trellis/scripts/task.py`` — adds:
     - a ``bind-spec <task> <protocol-id>...`` subcommand that appends the
       given master-protocol IDs to ``task.json.spec_binding.protocols`` and
       records ``bound_at`` / ``bound_by`` provenance
     - schema tolerance so downstream readers accept a ``spec_binding`` dict
       on task.json (the hook does the same tolerance on its side)

Both patches use a marker pair
(``# pomaster:spec-enforcement-start`` / ``# pomaster:spec-enforcement-end``)
so re-running is idempotent — the block between markers is replaced instead
of duplicated.

CLI:
    python scripts/install_spec_enforcement.py --project-root <path>
                                               [--dry-run | --confirm]

Default mode is ``--dry-run``.  ``--confirm`` writes the patches after
taking a ``.pomaster-backup`` snapshot of every target file.  Symlinks and
missing project roots are refused up front.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

# Marker used to bracket every generated block.  Both files use the same
# pair; the marker text names the injection so future maintainers can grep.
MARKER_START = "# pomaster:spec-enforcement-start"
MARKER_END = "# pomaster:spec-enforcement-end"

TARGETS = {
    "hook": Path(".claude") / "hooks" / "session-start.py",
    "task_py": Path(".trellis") / "scripts" / "task.py",
}


HOOK_INJECTION = '''# ---------------------------------------------------------------------------
# pomaster spec-enforcement (added by install_spec_enforcement.py).
# Emits <spec-tldr> and <spec-bound> blocks alongside the existing
# additionalContext payload so the main agent always has the P0/P1 MUST
# and MUST NOT clauses in context.
# ---------------------------------------------------------------------------

def _pomaster_parse_frontmatter(text):
    """Parse the 5-field YAML frontmatter used by master:*-protocol files."""
    if not text.startswith("---\\n"):
        return None
    end = text.find("\\n---\\n", 4)
    if end == -1:
        return None
    body = text[4:end]
    result = {}
    current_list = None
    for raw in body.split("\\n"):
        if not raw.strip():
            current_list = None
            continue
        if raw.startswith("  - "):
            if current_list is None:
                return None
            value = raw[4:].strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = value[1:-1].replace('\\\\"', '"').replace("\\\\\\\\", "\\\\")
            result.setdefault(current_list, []).append(value)
            continue
        if raw.startswith(" ") or ":" not in raw:
            return None
        key, _, tail = raw.partition(":")
        key = key.strip()
        tail = tail.strip()
        if tail == "":
            current_list = key
            result[key] = []
        else:
            current_list = None
            if len(tail) >= 2 and tail[0] == '"' and tail[-1] == '"':
                tail = tail[1:-1].replace('\\\\"', '"').replace("\\\\\\\\", "\\\\")
            result[key] = tail
    return result


def _pomaster_build_tldr(project_dir):
    """Render the <spec-tldr> block from .trellis/spec/frontend/*.md."""
    from pathlib import Path as _Path
    spec_dir = _Path(project_dir) / ".trellis" / "spec" / "frontend"
    if not spec_dir.is_dir():
        return ""
    lines = ["<spec-tldr>",
             "Frontend hard-spec MUST / MUST NOT summary (TL;DR).",
             "Full protocol bodies live under .trellis/spec/frontend/*.md; read the ones",
             "listed in the active task's spec_binding for the enforcing text.", ""]
    for md in sorted(spec_dir.glob("*.md")):
        if md.name == "index.md":
            continue
        try:
            text = md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm = _pomaster_parse_frontmatter(text)
        if not fm or not isinstance(fm.get("id"), str):
            continue
        priority = fm.get("priority", "?")
        lines.append(f"## {fm['id']} ({priority})")
        musts = fm.get("must") or []
        must_nots = fm.get("must_not") or []
        scopes = fm.get("scope_hint") or []
        if isinstance(musts, list) and musts:
            lines.append("MUST: " + "; ".join(musts))
        if isinstance(must_nots, list) and must_nots:
            lines.append("MUST NOT: " + "; ".join(must_nots))
        if isinstance(scopes, list) and scopes:
            lines.append("scope: " + ", ".join(scopes))
        lines.append("")
    lines.append("</spec-tldr>")
    return "\\n".join(lines) + "\\n"


def _pomaster_build_bound(project_dir, active_task_dir):
    """Render the <spec-bound> block for the active task's bound protocols."""
    from pathlib import Path as _Path
    if not active_task_dir:
        return ""
    task_json = _Path(active_task_dir) / "task.json"
    if not task_json.is_file():
        return ""
    try:
        data = json.loads(task_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return ""
    binding = data.get("spec_binding") if isinstance(data, dict) else None
    protocols = []
    if isinstance(binding, dict):
        raw = binding.get("protocols")
        if isinstance(raw, list):
            protocols = [p for p in raw if isinstance(p, str)]
    if not protocols:
        return ""
    spec_dir = _Path(project_dir) / ".trellis" / "spec" / "frontend"
    lines = ["<spec-bound>",
             "Protocols bound to this task in Phase 1 brainstorm.",
             "You MUST comply with every MUST / MUST NOT clause below.", ""]
    for pid in protocols:
        slug = pid.split(":", 1)[1] if ":" in pid else pid
        # Universal filename convention: NN-<slug>.md — resolve by scanning.
        match = None
        for candidate in sorted(spec_dir.glob("*.md")):
            if candidate.name == "index.md":
                continue
            try:
                fm = _pomaster_parse_frontmatter(candidate.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            if fm and fm.get("id") == pid:
                match = candidate
                break
            if candidate.stem.endswith(slug):
                match = candidate
        if match is None:
            lines.append(f"## {pid}\\n(missing spec file — inject.py has not been run?)\\n")
            continue
        try:
            body = match.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines.append(f"## {pid}  ({match.name})")
        lines.append(body.rstrip())
        lines.append("")
    lines.append("</spec-bound>")
    return "\\n".join(lines) + "\\n"


def pomaster_spec_enforcement_blocks(project_dir, trellis_dir, hook_input):
    """Return the (tldr + bound) text that should be appended to additionalContext.

    Called from ``main()`` after the workflow / task-status blocks are
    written, but before the JSON payload is emitted.
    """
    try:
        active = _resolve_active_task(trellis_dir, hook_input)
        active_task_dir = None
        if active.task_path and not active.stale:
            active_task_dir = _resolve_task_dir(trellis_dir, active.task_path)
    except Exception:
        active_task_dir = None
    tldr = _pomaster_build_tldr(project_dir)
    bound = _pomaster_build_bound(project_dir, active_task_dir)
    return (tldr + "\\n" + bound) if bound else tldr
# --- end pomaster spec-enforcement -----------------------------------------
'''


TASK_PY_INJECTION = '''# ---------------------------------------------------------------------------
# pomaster spec-enforcement (added by install_spec_enforcement.py).
# Adds `bind-spec <task> <protocol-id>...` — records the master-protocol
# IDs bound to a task in `task.json.spec_binding.protocols`.  The
# SessionStart hook reads this field to decide which protocol bodies to
# inject into the main agent's context.
# ---------------------------------------------------------------------------

def cmd_bind_spec(args):
    """Bind master:* protocol IDs to a task's task.json.spec_binding."""
    from datetime import datetime, timezone
    repo_root = get_repo_root()
    if not args.protocol_ids:
        print(colored("Error: at least one protocol id is required", Colors.RED))
        return 1
    full_path = resolve_task_dir(args.dir, repo_root)
    if not full_path.is_dir():
        print(colored(f"Error: Task not found: {args.dir}", Colors.RED))
        return 1
    task_json = full_path / FILE_TASK_JSON
    if not task_json.is_file():
        print(colored(f"Error: task.json missing at {task_json}", Colors.RED))
        return 1
    data = read_json(task_json) or {}
    if not isinstance(data, dict):
        print(colored("Error: task.json root is not an object", Colors.RED))
        return 1
    binding = data.get("spec_binding")
    if not isinstance(binding, dict):
        binding = {}
    existing = binding.get("protocols")
    if not isinstance(existing, list):
        existing = []
    merged = list(existing)
    for pid in args.protocol_ids:
        pid = pid.strip()
        if not pid.startswith("master:") or not pid.endswith("-protocol"):
            print(colored(f"Refusing non-master protocol id: {pid}", Colors.RED))
            return 1
        if pid not in merged:
            merged.append(pid)
    binding["protocols"] = merged
    binding.setdefault("bound_at", args.bound_at or "brainstorm")
    binding.setdefault("bound_by", args.bound_by or "trellis-brainstorm")
    binding["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    data["spec_binding"] = binding
    write_json(task_json, data)
    print(colored(f"Bound {len(merged)} protocol(s) to {full_path.name}", Colors.GREEN))
    for pid in merged:
        print(f"  - {pid}")
    return 0
# --- end pomaster spec-enforcement -----------------------------------------
'''


HOOK_CALL_INJECTION = (
    "\n    # pomaster:spec-enforcement-call — append spec TL;DR + bound protocol bodies\n"
    "    try:\n"
    "        output.write(pomaster_spec_enforcement_blocks(project_dir, trellis_dir, hook_input))\n"
    "    except NameError:\n"
    "        pass  # install patch not present in this build\n"
)

TASK_PY_SUBPARSER_INJECTION = '''
    # pomaster:spec-enforcement-call — bind-spec subparser
    bind_parser = subparsers.add_parser(
        "bind-spec",
        help="Bind master:* protocol IDs to a task (records in task.json.spec_binding).",
    )
    bind_parser.add_argument("dir", help="Task directory or task name")
    bind_parser.add_argument(
        "protocol_ids", nargs="+", help="Protocol IDs like master:security-protocol"
    )
    bind_parser.add_argument("--bound-at", default=None, help="Phase name; default 'brainstorm'")
    bind_parser.add_argument("--bound-by", default=None, help="Caller name; default 'trellis-brainstorm'")
    bind_parser.set_defaults(func=cmd_bind_spec)
'''


def _refuse_symlink(path: Path) -> None:
    """Raise SystemExit if *path* or any of its parents is a symlink."""
    if path.is_symlink():
        raise SystemExit(f"[install_spec_enforcement] symlink refused: {path}")


def _find_project_root(explicit: str | None) -> Path:
    if not explicit:
        raise SystemExit("[install_spec_enforcement] --project-root is required")
    root = Path(explicit).resolve()
    if not root.is_dir():
        raise SystemExit(f"[install_spec_enforcement] not a directory: {root}")
    _refuse_symlink(root)
    return root


def _atomic_write(path: Path, new_text: str) -> None:
    """Write *new_text* to *path* after taking a .pomaster-backup snapshot.

    The snapshot is best-effort — if the original doesn't exist we don't
    create a backup.  On success the backup is left behind so the operator
    can diff or roll back manually.
    """
    if path.exists():
        backup = path.with_suffix(path.suffix + ".pomaster-backup")
        shutil.copy2(path, backup)
    path.write_text(new_text, encoding="utf-8")


def _has_marker(text: str) -> bool:
    return MARKER_START in text and MARKER_END in text


def _replace_marker_block(text: str, replacement: str) -> str:
    start = text.index(MARKER_START)
    end = text.index(MARKER_END, start) + len(MARKER_END)
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = end
    return text[:start] + replacement.rstrip() + "\n" + text[line_end + 1 :]


def _wrap_block(body: str) -> str:
    return f"{MARKER_START}\n{body.rstrip()}\n{MARKER_END}\n"


def plan_hook_patch(project_root: Path) -> dict:
    """Return the planned patch summary for the SessionStart hook file."""
    hook_path = project_root / TARGETS["hook"]
    if not hook_path.is_file():
        return {"path": str(hook_path), "action": "skip", "reason": "hook file missing"}
    _refuse_symlink(hook_path)
    text = hook_path.read_text(encoding="utf-8")
    definition_block = _wrap_block(HOOK_INJECTION)
    call_block = _wrap_block(HOOK_CALL_INJECTION.strip("\n"))

    def_present = _has_marker(text)
    if def_present:
        # Idempotent replace: drop the existing helper + call, we'll add fresh.
        text_wo = _replace_marker_block(text, "")
        while _has_marker(text_wo):
            text_wo = _replace_marker_block(text_wo, "")
    else:
        text_wo = text
    lines = text_wo.splitlines(keepends=True)
    # Insert helper definitions after the shebang / imports (before the first
    # `def _has_curated_jsonl_entry` or before `def main(`).  Fall back to
    # appending near the top of the file.
    insert_idx = None
    for idx, line in enumerate(lines):
        if line.startswith("def main(") or line.startswith("def _get_task_status("):
            insert_idx = idx
            break
    if insert_idx is None:
        insert_idx = len(lines)
    new_lines = lines[:insert_idx] + [definition_block + "\n"] + lines[insert_idx:]

    # Insert the call block just before the final `print(json.dumps(result, ...))`
    # line so it lands in additionalContext.  We do this by finding the last
    # `output.write("<ready>"` occurrence and inserting immediately AFTER the
    # matching `</ready>` block — which is the last output.write in main().
    joined = "".join(new_lines)
    anchor = 'output.write("""<ready>'
    if anchor in joined:
        # Insert call block just BEFORE the anchor, so <spec-tldr> and
        # <spec-bound> land after guidelines but before the closing <ready>.
        joined = joined.replace(anchor, call_block + "    " + anchor, 1)
    else:
        # Fallback: append at end of main() before result = { ...
        marker = "    result = {"
        if marker in joined:
            joined = joined.replace(marker, call_block + marker, 1)

    return {
        "path": str(hook_path),
        "action": "update" if def_present else "insert",
        "new_text": joined,
        "current_bytes": len(text),
        "new_bytes": len(joined),
    }


def plan_task_py_patch(project_root: Path) -> dict:
    """Return the planned patch summary for task.py."""
    task_py = project_root / TARGETS["task_py"]
    if not task_py.is_file():
        return {"path": str(task_py), "action": "skip", "reason": "task.py missing"}
    _refuse_symlink(task_py)
    text = task_py.read_text(encoding="utf-8")
    cmd_block = _wrap_block(TASK_PY_INJECTION)
    subparser_block = _wrap_block(TASK_PY_SUBPARSER_INJECTION.strip("\n"))

    if _has_marker(text):
        cleaned = _replace_marker_block(text, "")
        while _has_marker(cleaned):
            cleaned = _replace_marker_block(cleaned, "")
    else:
        cleaned = text

    # Insert the ``cmd_bind_spec`` definition just before ``def main(``.
    if "def main(" in cleaned:
        cleaned = cleaned.replace("def main(", cmd_block + "\ndef main(", 1)
    else:
        cleaned = cleaned + "\n" + cmd_block

    # Insert the subparser registration.  We look for the FIRST occurrence
    # of ``add_parser("archive"`` or ``add_parser("list"`` and prepend our
    # block above it — this puts bind-spec near the other task-scoped
    # subcommands.  Falls back to appending before argparse.parse_args().
    inserted = False
    for anchor in (
        '.add_parser("archive"',
        '.add_parser("list"',
        '.add_parser("start"',
    ):
        if anchor in cleaned:
            # Walk backward from anchor to the start of the surrounding
            # ``<name> = subparsers.add_parser(...)`` statement.
            idx = cleaned.index(anchor)
            line_start = cleaned.rfind("\n", 0, idx) + 1
            cleaned = cleaned[:line_start] + subparser_block + cleaned[line_start:]
            inserted = True
            break
    if not inserted:
        marker = "args = parser.parse_args("
        if marker in cleaned:
            cleaned = cleaned.replace(marker, subparser_block + "    " + marker, 1)
        else:
            cleaned = cleaned + "\n" + subparser_block

    return {
        "path": str(task_py),
        "action": "update" if _has_marker(text) else "insert",
        "new_text": cleaned,
        "current_bytes": len(text),
        "new_bytes": len(cleaned),
    }


def _summarize(plan: dict) -> str:
    if plan.get("action") == "skip":
        return f"skip: {plan['path']}  ({plan.get('reason')})"
    return (
        f"{plan['action']}: {plan['path']}  "
        f"({plan.get('current_bytes', 0)} -> {plan.get('new_bytes', 0)} bytes)"
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="install_spec_enforcement", description=__doc__)
    parser.add_argument("--project-root", required=True, help="Consumer project root")
    parser.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    parser.add_argument("--confirm", action="store_true", help="Actually write patches")
    args = parser.parse_args()

    if args.dry_run and args.confirm:
        parser.error("--dry-run and --confirm are mutually exclusive")
    write = args.confirm and not args.dry_run

    root = _find_project_root(args.project_root)
    plans = [plan_hook_patch(root), plan_task_py_patch(root)]

    report = {
        "project_root": str(root),
        "dry_run": not write,
        "patches": [
            {k: v for k, v in plan.items() if k != "new_text"} for plan in plans
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if not write:
        print("[install_spec_enforcement] DRY-RUN: nothing written. Pass --confirm to apply.")
        return 0

    for plan in plans:
        if plan.get("action") == "skip":
            continue
        target = Path(plan["path"])
        _atomic_write(target, plan["new_text"])
        print(f"[install_spec_enforcement] wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
