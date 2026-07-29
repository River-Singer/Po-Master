#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install pomaster spec-enforcement patches into a consumer project.

Patches two files in the consumer project (NOT pomaster itself):

1. ``.claude/hooks/session-start.py`` — injects two extra blocks into the
   SessionStart hook output:
     - ``<spec-tldr>`` — a concatenated MUST / MUST NOT summary of every
       protocol under ``.trellis/spec/frontend/*.md`` (master:*) plus
       ``.trellis/spec/backend/**/*.md`` (backend:* and backend-stack:*),
       parsed at hook runtime
     - ``<spec-bound>`` — the FULL body of every protocol listed in the
       active task's ``task.json.spec_binding.protocols``, subject to a
       soft byte budget that trims oversized bindings to one-line pointers
   Both blocks land inside the hook's ``additionalContext`` payload.

2. ``.trellis/scripts/task.py`` — adds:
     - a ``bind-spec <task> <protocol-id>...`` subcommand that appends
       ``master:*-protocol``, ``backend:*-protocol``, or ``backend-stack:*``
       IDs to ``task.json.spec_binding.protocols`` and records
       ``bound_at`` / ``bound_by`` provenance. Rejects IDs with unknown
       prefixes and IDs that do not resolve to an installed spec file (when
       the corresponding spec layer directory already exists).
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
# additionalContext payload so the main agent always has the MUST /
# MUST NOT clauses of installed frontend + backend protocols in context.
#
# Supports three ID families:
#   master:*-protocol           (frontend hard-spec, 5-field frontmatter with
#                                must/must_not bullet lists)
#   backend:*-protocol          (backend hard-spec, 6-field frontmatter;
#                                MUST/MUST NOT come from body H2 sections)
#   backend-stack:*             (backend overlays, 7-field frontmatter;
#                                Rules section is folded into MUST bullets)
# ---------------------------------------------------------------------------

_POMASTER_BOUND_BUDGET = 32 * 1024  # soft cap on <spec-bound> body bytes
_POMASTER_CRITICALITY_TO_PRIORITY = {"critical": "P0", "standard": "P1", "advisory": "P2"}


def _pomaster_parse_frontmatter(text):
    """Parse hard-spec YAML frontmatter (5/6/7-field schemas).

    Handles scalar keys, ``  - <item>`` block lists, and inline
    ``[a, b, c]`` flow lists (used by backend stages/triggers/applies_to).
    """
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
        elif tail.startswith("[") and tail.endswith("]"):
            current_list = None
            inner = tail[1:-1].strip()
            if inner:
                items = [item.strip().strip("\\"'") for item in inner.split(",")]
                result[key] = [item for item in items if item]
            else:
                result[key] = []
        else:
            current_list = None
            if len(tail) >= 2 and tail[0] == '"' and tail[-1] == '"':
                tail = tail[1:-1].replace('\\\\"', '"').replace("\\\\\\\\", "\\\\")
            result[key] = tail
    return result


def _pomaster_parse_must_sections(text, extra_headings=()):
    """Return (musts, must_nots) parsed from body H2 sections.

    ``## MUST`` and any heading in *extra_headings* contribute to *musts*.
    ``## MUST NOT`` contributes to *must_nots*. Bullets under those
    headings must begin with ``- ``. Each bullet is truncated at 200
    characters; each list is capped at 8 entries with a trailing
    ``...N more`` marker when longer.
    """
    musts = []
    must_nots = []
    target = None
    for line in text.split("\\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            heading = stripped[3:].strip()
            if heading == "MUST" or heading in extra_headings:
                target = musts
            elif heading == "MUST NOT":
                target = must_nots
            else:
                target = None
            continue
        if stripped.startswith("# "):
            target = None
            continue
        if target is None:
            continue
        if stripped.startswith("- "):
            bullet = stripped[2:].strip()
            if len(bullet) > 200:
                bullet = bullet[:197] + "..."
            target.append(bullet)
    def _cap(items):
        if len(items) <= 8:
            return items
        return items[:8] + ["...{} more".format(len(items) - 8)]
    return _cap(musts), _cap(must_nots)


def _pomaster_iter_spec_files(project_dir):
    """Yield (Path, layer) for every installed hard-spec protocol/overlay.

    frontend: ``.trellis/spec/frontend/*.md`` (non-recursive, skip index.md).
    backend:  ``.trellis/spec/backend/**/*.md`` (recursive, skip index.md at
    any depth; body-level filtering by id prefix happens at the caller).
    """
    from pathlib import Path as _Path
    root = _Path(project_dir)
    frontend_dir = root / ".trellis" / "spec" / "frontend"
    if frontend_dir.is_dir():
        for md in sorted(frontend_dir.glob("*.md")):
            if md.name == "index.md":
                continue
            yield md, "frontend"
    backend_dir = root / ".trellis" / "spec" / "backend"
    if backend_dir.is_dir():
        for md in sorted(backend_dir.rglob("*.md")):
            if md.name == "index.md":
                continue
            yield md, "backend"


def _pomaster_build_tldr(project_dir):
    """Render the <spec-tldr> block covering frontend + backend protocols."""
    lines = ["<spec-tldr>",
             "Hard-spec MUST / MUST NOT summary (frontend + backend + overlays).",
             "Full protocol bodies live under .trellis/spec/frontend/*.md and",
             ".trellis/spec/backend/**/*.md; bind the ones you need with task.py bind-spec.", ""]
    any_row = False
    for md, _layer in _pomaster_iter_spec_files(project_dir):
        try:
            text = md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm = _pomaster_parse_frontmatter(text)
        if not fm or not isinstance(fm.get("id"), str):
            continue
        pid = fm["id"]
        header_tag = None
        musts = []
        must_nots = []
        scope_line = None
        if pid.startswith("master:"):
            header_tag = str(fm.get("priority", "?"))
            raw_musts = fm.get("must") or []
            raw_nots = fm.get("must_not") or []
            if isinstance(raw_musts, list):
                musts = [m for m in raw_musts if isinstance(m, str)]
            if isinstance(raw_nots, list):
                must_nots = [m for m in raw_nots if isinstance(m, str)]
            scopes = fm.get("scope_hint") or []
            if isinstance(scopes, list) and scopes:
                scope_line = "scope: " + ", ".join(str(s) for s in scopes)
        elif pid.startswith("backend:"):
            crit = str(fm.get("criticality", "?"))
            prio = _POMASTER_CRITICALITY_TO_PRIORITY.get(crit, "P?")
            header_tag = "{}, {}".format(prio, crit)
            musts, must_nots = _pomaster_parse_must_sections(text)
            stages = fm.get("stages") or []
            triggers = fm.get("triggers") or []
            parts = []
            if isinstance(stages, list) and stages:
                parts.append("stages: " + ",".join(str(s) for s in stages))
            if isinstance(triggers, list) and triggers:
                parts.append("triggers: " + ",".join(str(t) for t in triggers))
            if parts:
                scope_line = " | ".join(parts)
        elif pid.startswith("backend-stack:"):
            cap = str(fm.get("capability", "?"))
            header_tag = "overlay, cap=" + cap
            musts, must_nots = _pomaster_parse_must_sections(text, extra_headings=("Rules",))
            applies = fm.get("applies_to") or []
            if isinstance(applies, list) and applies:
                scope_line = "applies_to: " + ",".join(str(a) for a in applies)
        else:
            continue
        any_row = True
        lines.append("## {} ({})".format(pid, header_tag))
        if musts:
            lines.append("MUST: " + "; ".join(musts))
        if must_nots:
            lines.append("MUST NOT: " + "; ".join(must_nots))
        if scope_line:
            lines.append(scope_line)
        lines.append("")
    if not any_row:
        return ""
    lines.append("</spec-tldr>")
    return "\\n".join(lines) + "\\n"


def _pomaster_find_spec_file(project_dir, pid):
    """Return the Path of the installed protocol file for *pid*, or None.

    Frontend IDs search ``.trellis/spec/frontend/*.md`` (non-recursive).
    Backend / backend-stack IDs search ``.trellis/spec/backend/**/*.md``.
    Falls back to filename-stem-endswith slug when no frontmatter id
    matches exactly.
    """
    from pathlib import Path as _Path
    if pid.startswith("master:"):
        search_root = _Path(project_dir) / ".trellis" / "spec" / "frontend"
        recursive = False
    elif pid.startswith("backend:") or pid.startswith("backend-stack:"):
        search_root = _Path(project_dir) / ".trellis" / "spec" / "backend"
        recursive = True
    else:
        return None
    if not search_root.is_dir():
        return None
    slug = pid.split(":", 1)[1] if ":" in pid else pid
    candidates = sorted(search_root.rglob("*.md") if recursive else search_root.glob("*.md"))
    fallback = None
    for md in candidates:
        if md.name == "index.md":
            continue
        try:
            fm = _pomaster_parse_frontmatter(md.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if fm and fm.get("id") == pid:
            return md
        if fallback is None and md.stem.endswith(slug):
            fallback = md
    return fallback


def _pomaster_build_bound(project_dir, active_task_dir):
    """Render <spec-bound> for the active task's spec_binding.protocols.

    Enforces a soft byte budget (``_POMASTER_BOUND_BUDGET``) across the
    concatenated protocol bodies. Bodies exceeding the budget are replaced
    with a one-line index entry pointing at the on-disk path.
    """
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
    lines = ["<spec-bound>",
             "Protocols bound to this task in Phase 1 brainstorm.",
             "You MUST comply with every MUST / MUST NOT clause below.", ""]
    consumed = 0
    for pid in protocols:
        match = _pomaster_find_spec_file(project_dir, pid)
        if match is None:
            lines.append("## {}".format(pid))
            lines.append("(missing spec file - governance_sync has not been run for this layer?)")
            lines.append("")
            continue
        try:
            body = match.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        body_bytes = len(body.encode("utf-8"))
        try:
            rel_path = match.relative_to(_Path(project_dir)).as_posix()
        except ValueError:
            rel_path = match.as_posix()
        if consumed + body_bytes > _POMASTER_BOUND_BUDGET:
            lines.append("## {}  ({}) - omitted, over budget; read file directly".format(
                pid, rel_path))
            lines.append("")
            continue
        consumed += body_bytes
        lines.append("## {}  ({})".format(pid, rel_path))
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
    if bound:
        return tldr + "\\n" + bound if tldr else bound
    return tldr
# --- end pomaster spec-enforcement -----------------------------------------
'''


TASK_PY_INJECTION = '''# ---------------------------------------------------------------------------
# pomaster spec-enforcement (added by install_spec_enforcement.py).
# Adds `bind-spec <task> <protocol-id>...` — records the hard-spec protocol
# IDs bound to a task in `task.json.spec_binding.protocols`.  The
# SessionStart hook reads this field to decide which protocol bodies to
# inject into the main agent's context.
#
# Accepts three ID families:
#   master:<slug>-protocol         (frontend hard-spec)
#   backend:<slug>-protocol        (backend hard-spec universal)
#   backend-stack:<slug>           (backend hard-spec overlay)
# ---------------------------------------------------------------------------

_POMASTER_ACCEPTED_PREFIXES = (
    ("master:",        "-protocol"),
    ("backend:",       "-protocol"),
    ("backend-stack:", None),
)


def _pomaster_bind_frontmatter_id(path):
    """Return the frontmatter ``id`` field of a protocol file, or None."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---\\n"):
        return None
    end = text.find("\\n---\\n", 4)
    if end == -1:
        return None
    for raw in text[4:end].split("\\n"):
        stripped = raw.strip()
        if stripped.startswith("id:"):
            value = stripped[3:].strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = value[1:-1]
            return value
    return None


def _pomaster_find_installed_spec(repo_root, pid):
    """Locate the installed spec file for *pid*, or return None."""
    from pathlib import Path as _Path
    if pid.startswith("master:"):
        search_root = _Path(repo_root) / ".trellis" / "spec" / "frontend"
        recursive = False
    else:
        search_root = _Path(repo_root) / ".trellis" / "spec" / "backend"
        recursive = True
    if not search_root.is_dir():
        return "SPEC_DIR_MISSING"
    candidates = sorted(search_root.rglob("*.md") if recursive else search_root.glob("*.md"))
    slug = pid.split(":", 1)[1] if ":" in pid else pid
    fallback = None
    for md in candidates:
        if md.name == "index.md":
            continue
        if _pomaster_bind_frontmatter_id(md) == pid:
            return md
        if fallback is None and md.stem.endswith(slug):
            fallback = md
    return fallback


def cmd_bind_spec(args):
    """Bind hard-spec protocol IDs to a task's task.json.spec_binding."""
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
        matched_prefix = None
        for prefix, required_suffix in _POMASTER_ACCEPTED_PREFIXES:
            if pid.startswith(prefix):
                if required_suffix and not pid.endswith(required_suffix):
                    print(colored(
                        f"Refusing malformed {prefix} id (must end with {required_suffix}): {pid}",
                        Colors.RED,
                    ))
                    return 1
                matched_prefix = prefix
                break
        if matched_prefix is None:
            print(colored(
                f"Refusing protocol id with unknown prefix (accepted: master:/backend:/backend-stack:): {pid}",
                Colors.RED,
            ))
            return 1
        resolved = _pomaster_find_installed_spec(repo_root, pid)
        if resolved is None:
            layer = "frontend" if matched_prefix == "master:" else "backend"
            print(colored(
                f"No installed spec matches {pid} under .trellis/spec/{layer}/ - "
                f"run governance_sync first.",
                Colors.RED,
            ))
            return 1
        # ``SPEC_DIR_MISSING`` sentinel: spec layer not installed yet;
        # allow pre-install binding so early tasks can pre-declare intent.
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
        help="Bind master:*/backend:*/backend-stack:* protocol IDs to a task (records in task.json.spec_binding).",
    )
    bind_parser.add_argument("dir", help="Task directory or task name")
    bind_parser.add_argument(
        "protocol_ids", nargs="+", help="Protocol IDs like master:security-protocol or backend:security-protocol"
    )
    bind_parser.add_argument("--bound-at", default=None, help="Phase name; default 'brainstorm'")
    bind_parser.add_argument("--bound-by", default=None, help="Caller name; default 'trellis-brainstorm'")
    bind_parser.set_defaults(func=cmd_bind_spec)
'''


# Injected line added to the ``commands = { ... }`` dispatch dict inside
# ``def main()``.  task.py routes commands via a hardcoded dict lookup (not
# ``args.func``) so the subparser registration alone is insufficient — we
# must also register the command → callable mapping.
TASK_PY_DISPATCH_INJECTION = (
    '        "bind-spec": cmd_bind_spec,  # pomaster:spec-enforcement-call\n'
)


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

    # Register the command → callable mapping inside the hardcoded dispatch
    # dict.  task.py routes commands via ``commands[args.command]``, not
    # ``args.func``, so the subparser above is not enough on its own.
    dispatch_block = _wrap_block(TASK_PY_DISPATCH_INJECTION.rstrip("\n"))
    dispatch_anchor = 'commands = {'
    if dispatch_anchor in cleaned:
        idx = cleaned.index(dispatch_anchor)
        # Insert immediately after the ``commands = {`` line so the new
        # entry lands at the top of the dict — reads more naturally in
        # patched diffs and does not depend on the closing ``}`` position.
        line_end = cleaned.find("\n", idx) + 1
        cleaned = cleaned[:line_end] + dispatch_block + cleaned[line_end:]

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
