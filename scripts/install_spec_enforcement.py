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
     - a ``_pomaster_frontend_planner_gate(args, repo_root)`` stage-gate
       function called at the TOP of ``cmd_start`` BEFORE the
       ``planning -> in_progress`` flip. For frontend tasks (detected via a
       ``master:`` prefix in ``spec_binding.protocols``) it refuses the
       transition (``return 1``) until the frontend planner gate passes:
       the shared P2 verdict (``delivery_truth_contract.
       p2_authorization_verdict``, imported from the installed PoMaster
       package, "write" policy = AUTHORIZED) AND
       ``task.json.frontend_planner.gate_status == "passed"``. Non-frontend
       tasks no-op. A ``planner-gate <task> --status ...`` subcommand records
       ``task.json.frontend_planner.{stage, gate_status, checks[]}``.

3. ``.claude/hooks/inject-subagent-context.py`` - adds a frontend planner
   gate to the existing PreToolUse (``Task`` / ``Agent``) hook. When
   ``subagent_type == "trellis-implement"`` and the active task's frontend
   planner gate has not passed, the hook returns
   ``permissionDecision: "deny"`` + ``permissionDecisionReason`` instead of
   the default ``allow`` + rewrite. Non-frontend / no-active-task / passed
   tasks no-op (clean allow). The ``Task`` matcher is already wired in
   ``.claude/settings.json``; this installer does NOT touch settings.json.

All patches use marker pairs so re-running is idempotent — the block
between markers is replaced instead of duplicated.

CLI:
    python scripts/install_spec_enforcement.py --project-root <path>
                                               [--dry-run | --confirm]

Default mode is ``--dry-run``.  ``--confirm`` writes the patches after
taking a ``.pomaster-backup`` snapshot of every target file.  Symlinks and
missing project roots are refused up front.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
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
    "subagent_hook": Path(".claude") / "hooks" / "inject-subagent-context.py",
    "write_gate_hook": Path(".claude") / "hooks" / "frontend-write-gate.py",
    "settings": Path(".claude") / "settings.json",
}

# Marker used to bracket the frontend planner gate CALL sites (inside
# ``cmd_start`` and inside the subagent hook's ``main()``).  Distinct from
# MARKER_START/MARKER_END so the spec-enforcement cleaning loop does not
# touch the call-site blocks, and vice versa.
PLANNER_GATE_MARKER_START = "# pomaster:planner-gate-start"
PLANNER_GATE_MARKER_END = "# pomaster:planner-gate-end"

WRITE_GATE_MARKER_START = "# pomaster:write-gate-start"
WRITE_GATE_MARKER_END = "# pomaster:write-gate-end"


class GovernanceSignalCommand:
    """Typed producer/recorder boundary for ``task.py governance-signal``.

    Architecture and entropy producers import this builder from the same file
    that owns the injected recorder CLI.  This keeps suggested commands from
    drifting away from the three dispatch points installed into ``task.py``.
    """

    def __init__(
        self,
        *,
        task: str,
        signal: str,
        state: str | None = None,
        degraded: bool | None = None,
        reason: str = "",
    ) -> None:
        self.task = task
        self.signal = signal
        self.state = state
        self.degraded = degraded
        self.reason = reason
        if not self.task.strip():
            raise ValueError("governance signal task must be non-empty")
        if self.signal == "architecture_ready":
            if self.state not in ("ready", "needs_confirmation", "blocked", "failed"):
                raise ValueError(
                    "architecture_ready state must be ready|needs_confirmation|blocked|failed"
                )
            if self.degraded is not None:
                raise ValueError("architecture_ready does not accept degraded")
        elif self.signal == "governance_degraded":
            if not isinstance(self.degraded, bool):
                raise ValueError("governance_degraded requires a boolean degraded value")
            if self.state is not None:
                raise ValueError("governance_degraded does not accept state")
        else:
            raise ValueError(f"unknown governance signal: {self.signal}")

    def argv(self) -> list[str]:
        argv = [
            "python",
            ".trellis/scripts/task.py",
            "governance-signal",
            self.task,
            self.signal,
        ]
        if self.signal == "architecture_ready":
            argv.extend(["--state", str(self.state)])
        else:
            argv.extend(["--degraded", "true" if self.degraded else "false"])
        if self.reason:
            argv.extend(["--reason", self.reason])
        return argv

    def as_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "task": self.task,
            "signal": self.signal,
            "reason": self.reason,
        }
        if self.state is not None:
            payload["state"] = self.state
        if self.degraded is not None:
            payload["degraded"] = self.degraded
        payload["argv"] = self.argv()
        return payload

    def render(self) -> str:
        def quote(value: str) -> str:
            # Keep the rendered suggestion executable in PowerShell, cmd and
            # POSIX shells. In particular the default ``<task>`` placeholder
            # must not be interpreted as input redirection.
            safe = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./:\\-"
            if not value or any(ch not in safe for ch in value):
                return json.dumps(value, ensure_ascii=False)
            return value

        return " ".join(quote(value) for value in self.argv())


HOOK_INJECTION = '''# ---------------------------------------------------------------------------
# pomaster spec-enforcement (added by install_spec_enforcement.py).
# Emits <spec-tldr> and <spec-bound> blocks alongside the existing
# additionalContext payload so the main agent always has the MUST /
# MUST NOT clauses of installed frontend + backend protocols in context.
#
# Supports three ID families:
#   master:*-protocol           (frontend hard-spec, no frontmatter; MUST/MUST NOT
#                                parsed from body H2 sections, priority from Scope)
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

    frontend: ``.trellis/spec/frontend/*.md`` (flat, v14 removed stacks/;
    skip index.md).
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
    for md, layer in _pomaster_iter_spec_files(project_dir):
        try:
            text = md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm = _pomaster_parse_frontmatter(text)
        pid = None
        header_tag = None
        musts = []
        must_nots = []
        scope_line = None
        if layer == "frontend":
            # v14: flat no-frontmatter frontend protocols.
            stem = md.stem
            semantic = stem.split("-", 1)[1] if "-" in stem else stem
            pid = "master:{}".format(semantic)
            # Priority from first non-empty line under ## Scope.
            in_scope = False
            for line in text.split("\\n"):
                stripped = line.strip()
                if stripped.startswith("## "):
                    in_scope = stripped[3:].strip() == "Scope"
                    continue
                if in_scope and stripped:
                    first = stripped.split("。", 1)[0].strip()
                    if first in ("P0", "P1", "P2"):
                        header_tag = first
                    break
            if header_tag is None:
                header_tag = "?"
            musts, must_nots = _pomaster_parse_must_sections(text)
        elif fm and isinstance(fm.get("id"), str):
            pid = fm["id"]
            if pid.startswith("master:"):
                header_tag = str(fm.get("priority", "?"))
                raw_musts = fm.get("must") or []
                raw_nots = fm.get("must_not") or []
                if isinstance(raw_musts, list):
                    musts = [m for m in raw_musts if isinstance(m, str)]
                if isinstance(raw_nots, list):
                    must_nots = [m for m in raw_nots if isinstance(m, str)]
                scope_parts = []
                scopes = fm.get("scope_hint") or []
                if isinstance(scopes, list) and scopes:
                    scope_parts.append("scope: " + ", ".join(str(s) for s in scopes))
                stages = fm.get("stages") or []
                triggers = fm.get("triggers") or []
                if isinstance(stages, list) and stages:
                    scope_parts.append("stages: " + ",".join(str(s) for s in stages))
                if isinstance(triggers, list) and triggers:
                    scope_parts.append("triggers: " + ",".join(str(t) for t in triggers))
                if scope_parts:
                    scope_line = " | ".join(scope_parts)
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

    Frontend IDs (``master:``) search ``.trellis/spec/frontend/*.md`` (flat,
    v14 removed stacks/). Backend / backend-stack IDs search
    ``.trellis/spec/backend/**/*.md``. Falls back to filename-stem-endswith
    slug when no frontmatter id matches exactly.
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
        # v14 frontend files have no frontmatter id; match by stem suffix.
        if pid.startswith("master:") and md.stem.endswith(slug):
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


# ---------------------------------------------------------------------------
# Frontend planner gate helpers (portable).  Injected verbatim into BOTH
# task.py (TASK_PY_INJECTION) and the subagent hook (SUBAGENT_HOOK_INJECTION)
# so the cmd_start gate and the PreToolUse deny gate evaluate the SAME logic.
# This mirrors the existing session-start.py / task.py helper-duplication
# pattern already used by spec-enforcement (_pomaster_iter_spec_files etc.).
# The helpers depend only on stdlib (json + pathlib); they never touch the
# managed .trellis/spec/frontend/*.md baseline.
# ---------------------------------------------------------------------------
PLANNER_GATE_HELPERS = '''
# --- frontend planner gate helpers (portable; shared by task.py + hook) ------
# gate schema: task.json.frontend_planner.{stage, gate_status, checks[]}
#   gate_status: "pending" | "passed" | "blocked"


# Where the installed hook looks for the PoMaster package that owns the single
# P2 verdict (components/what-frontend-coding-should-do/scripts/
# delivery_truth_contract.py).  Relative entries resolve against the consumer
# project root; the last entry is the package location at install time.
_POMASTER_PACKAGE_CANDIDATES = __POMASTER_PACKAGE_CANDIDATES__
_POMASTER_P2_MODULES = {}


def _pomaster_find_frontend_scripts(repo_root):
    from pathlib import Path as _Path
    for candidate in _POMASTER_PACKAGE_CANDIDATES:
        base = _Path(candidate)
        if not base.is_absolute():
            base = _Path(repo_root) / base
        scripts = base / "components" / "what-frontend-coding-should-do" / "scripts"
        try:
            if (scripts / "delivery_truth_contract.py").is_file():
                return scripts.resolve()
        except OSError:
            continue
    return None


def _pomaster_p2_verdict(repo_root):
    """Return the shared P2 verdict (delivery_truth_contract.p2_authorization_verdict).

    The hook never re-derives P2 from lifecycle fields: it imports the same
    function root maintain uses and applies the explicit "write" policy from
    the same module.  Package missing / import failure -> UNAVAILABLE, which
    the write policy refuses (fail-closed for frontend tasks only).
    """
    import importlib.util
    import sys as _sys_p2
    from pathlib import Path as _Path
    scripts = _pomaster_find_frontend_scripts(repo_root)
    unavailable = {
        "verdict_version": 1, "state": "UNAVAILABLE", "reason_code": "P2_UNAVAILABLE",
        "task_id": None, "receipt_ref": None, "receipt_sha256": None,
        "reason": "", "recovery": [
            "reinstall PoMaster under .agents/skills/pomaster or .claude/skills/pomaster, "
            "then re-run scripts/install_spec_enforcement.py --project-root . --confirm"
        ], "allowed": False,
    }
    if scripts is None:
        unavailable["reason"] = (
            "PoMaster package not found; candidates: " + ", ".join(map(str, _POMASTER_PACKAGE_CANDIDATES))
        )
        return unavailable
    try:
        module = _POMASTER_P2_MODULES.get(str(scripts))
        if module is None:
            if str(scripts) not in _sys_p2.path:
                _sys_p2.path.insert(0, str(scripts))
            spec = importlib.util.spec_from_file_location(
                "_pomaster_p2_delivery_truth_contract_" + str(len(_POMASTER_P2_MODULES)),
                scripts / "delivery_truth_contract.py",
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _POMASTER_P2_MODULES[str(scripts)] = module
        verdict = dict(module.p2_authorization_verdict(_Path(repo_root)))
        verdict["allowed"] = bool(module.p2_verdict_allows(verdict, "write"))
        return verdict
    except Exception as exc:  # noqa: BLE001 - any failure is UNAVAILABLE, never allow
        unavailable["reason"] = "P2 verdict unavailable: " + type(exc).__name__ + ": " + str(exc)
        return unavailable


def _pomaster_has_frontend_binding(task_json_data):
    """Return True when task.json has a canonical frontend master binding."""
    if not isinstance(task_json_data, dict):
        return False
    binding = task_json_data.get("spec_binding")
    if not isinstance(binding, dict):
        return False
    protocols = binding.get("protocols")
    if not isinstance(protocols, list):
        return False
    return any(isinstance(p, str) and p.startswith("master:") for p in protocols)


def _pomaster_has_frontend_context(task_dir):
    """Detect curated frontend context even when an old task missed bind-spec.

    This closes the historical fail-open path: a task with frontend-hard-spec
    entries in implement/check JSONL is a frontend task and must not silently
    bypass the planner gate merely because ``spec_binding`` was omitted.
    """
    from pathlib import Path as _Path
    import json
    for mode in ("implement", "check"):
        context_path = _Path(task_dir) / (mode + ".jsonl")
        if not context_path.is_file():
            continue
        try:
            rows = context_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for raw in rows:
            try:
                row = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(row, dict):
                continue
            path = str(row.get("file", "")).replace("\\\\", "/")
            reason = str(row.get("reason", ""))
            if path.startswith(".trellis/spec/frontend/") or reason.startswith("frontend-hard-spec "):
                return True
    return False


def _pomaster_task_is_frontend(task_json_data, task_dir):
    """Detect frontend intent from canonical binding or curated task context."""
    return _pomaster_has_frontend_binding(task_json_data) or _pomaster_has_frontend_context(task_dir)


# High-risk component capability-id prefixes. A component whose semantic id
# starts with one of these is high-risk (late replacement is expensive, see
# doc/log-20260730-2.md Q2 section 2): Data Grid / chart / rich-text /
# code-editor / file-upload / PDF / date / tree. The planner gate requires
# such components to reach APPROVED before page development starts.
_POMASTER_HIGH_RISK_ID_PREFIXES = (
    "DATA.EDITABLE_GRID", "DATA.DATA_GRID", "DATA.TREE_GRID", "DATA.PIVOT_GRID",
    "CHART.",
    "CONTROL.RICH_TEXT_EDITOR", "CONTROL.CODE_EDITOR",
    "CONTROL.FILE_UPLOAD", "CONTROL.DRAG_UPLOAD", "CONTROL.IMAGE_UPLOAD",
    "DATA.PDF_VIEWER", "DATA.DOCUMENT_VIEWER",
    "CONTROL.DATE_PICKER", "CONTROL.DATE_RANGE", "CONTROL.TIME_PICKER",
    "CONTROL.DATE_TIME_PICKER", "CONTROL.MONTH_PICKER", "CONTROL.YEAR_PICKER",
    "DATA.TREE", "CONTROL.TREE_SELECT",
)


def _pomaster_component_is_high_risk(entry):
    """Return True when a component-selection entry is high-risk.

    High-risk when EITHER the entry explicitly flags ``high_risk: true`` OR
    its semantic id (``capability_id`` falling back to ``id``) starts with a
    standard high-risk prefix. Non-high-risk components do not block the
    gate even if their status is not APPROVED.
    """
    if not isinstance(entry, dict):
        return False
    if entry.get("high_risk") is True:
        return True
    cap = entry.get("capability_id")
    if not isinstance(cap, str) or not cap:
        cap = entry.get("id")
    if not isinstance(cap, str) or not cap:
        return False
    cap_u = cap.upper()
    return any(cap_u.startswith(p) for p in _POMASTER_HIGH_RISK_ID_PREFIXES)


def _pomaster_eval_frontend_planner_gate(repo_root, task_dir):
    """Evaluate the frontend planner gate for a task directory.

    Returns a dict: {"frontend": bool, "passed": bool, "failed_check": str|None,
    "reason": str}. Non-frontend tasks -> {frontend: False, passed: True} (no-op).
    Frontend tasks pass only when ALL wired checks pass (in order, short-circuit):
      - "P2 authorization": the shared P2 verdict (delivery_truth_contract.
        p2_authorization_verdict, the same function root maintain uses) is
        allowed by the "write" policy, i.e. state == AUTHORIZED.
      - "frontend_planner gate_status": task.json.frontend_planner.gate_status
        == "passed".
      - "component_selection": outputs/frontend/10_planned/
        component-selection-register.yaml exists (fail-closed) and every
        high-risk component selection has status == APPROVED.
      - "architecture_constraints": architecture-constraints.yaml exists
        (fail-closed) and every declared layer has responsibility + public_api.
      - "state_ownership": state-ownership-matrix.yaml exists (fail-closed)
        and every declared state has a unique owner.
      - "vendor_adapter": vendor-adapter-registry.yaml exists (fail-closed)
        and every declared library forbids direct usage + has adapter_dir.
      - "api_error_mapping": api-error-mapping.yaml exists (fail-closed) and
        has at least one valid error_code -> ui_state mapping.
      - "mock_contract": mock-contract.yaml exists (fail-closed) and has at
        least one scenario bound to endpoint, scenario_id, contract_version and
        status.
      - "formatter_registry": formatter-registry.yaml exists (fail-closed)
        and every required formatter category has a non-TODO policy_id.
      - "migration_ledger": OPTIONAL (NOT fail-closed); if a ledger exists,
        any item with legacy_remaining > 0 must have zero_reference_verified == true.
      - "application_shell" / "page_template_registry" / "page_anatomy_registry" /
        "action_placement_registry" / "navigation_transition_registry" /
        "component_registry" / "pattern_registry": fail-closed on existence +
        parseability (log-20260731 page-composition governance).
      - "style_ownership_registry": fail-closed on existence + every layer has
        a non-TODO owner (log-20260730-3 §39 Style Gate).
      - "design_baseline_confirmation": fail-closed; style-ownership-registry.yaml
        MUST carry design_baseline.status == "confirmed" with a non-TODO
        baseline_source. The project must explicitly confirm the design/style
        baseline before implementation is authorized; the source
        (skill/framework-default/prototype-derived/copied-css/design-system/manual)
        is the project's choice - the gate only checks confirmation happened.
      - "api_requirement_registry": fail-closed on existence + non-empty
        requirements list (log-20260731 §3).
    The first failing check is reported.
    """
    from pathlib import Path as _Path
    import json
    result = {"frontend": False, "passed": True, "failed_check": None, "reason": ""}
    task_json = _Path(task_dir) / "task.json"
    data = None
    if task_json.is_file():
        try:
            data = json.loads(task_json.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            data = None
    if not _pomaster_task_is_frontend(data, task_dir):
        return result
    result["frontend"] = True
    if not _pomaster_has_frontend_binding(data):
        result["passed"] = False
        result["failed_check"] = "spec_binding"
        result["reason"] = (
            "已发现 frontend-hard-spec task context，但 task.json.spec_binding.protocols "
            "缺少 master:* 绑定 / frontend context exists without a canonical master:* "
            "spec binding. 重新运行 frontend-hard-spec --curate-task <task> --confirm；"
            "curate 会原子写入 context 与 binding。"
        )
        return result
    p2 = _pomaster_p2_verdict(repo_root)
    result["p2_verdict"] = {key: p2.get(key) for key in ("state", "reason_code", "task_id", "receipt_ref")}
    if not p2.get("allowed"):
        result["passed"] = False
        result["failed_check"] = "P2 authorization"
        result["reason"] = (
            "P2 授权未通过（共享判定 state=" + str(p2.get("state")) + "，"
            + str(p2.get("reason_code")) + "）/ P2 authorization not passed (shared verdict state="
            + str(p2.get("state")) + "): " + str(p2.get("reason"))
            + "。恢复 / recovery: " + " ; ".join(str(item) for item in p2.get("recovery") or [])
        )
        return result
    fp = data.get("frontend_planner") if isinstance(data, dict) else None
    gate_status = ""
    if isinstance(fp, dict):
        gate_status = str(fp.get("gate_status", "")).lower()
    if gate_status != "passed":
        result["passed"] = False
        result["failed_check"] = "frontend_planner gate_status"
        result["reason"] = (
            "task.json.frontend_planner.gate_status 非 passed (当前="
            + (gate_status or "未设置")
            + ") / gate_status is '"
            + (gate_status or "unset")
            + "', expected 'passed'. "
            "运行 task.py planner-gate <task> --status passed --stage <stage> 录入门禁通过。"
        )
        return result
    # component_selection check: high-risk components must be APPROVED.
    register = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "component-selection-register.yaml"
    selections = None
    if register.is_file():
        try:
            reg_data = json.loads(register.read_text(encoding="utf-8"))
            if isinstance(reg_data, dict):
                sel = reg_data.get("component_selections")
                if isinstance(sel, list):
                    selections = sel
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            selections = None
    if selections is None:
        result["passed"] = False
        result["failed_check"] = "component_selection"
        result["reason"] = (
            "组件选型登记缺失或不可解析 (outputs/frontend/10_planned/"
            "component-selection-register.yaml) / component selection register "
            "missing or unparseable. 高风险组件必须登记为 APPROVED 后才能进入开发 "
            "(fail-closed)。登记表 schema 见 component-selection-register.schema.json。"
        )
        return result
    unapproved = []
    for entry in selections:
        if not _pomaster_component_is_high_risk(entry):
            continue
        status = ""
        if isinstance(entry, dict):
            status = str(entry.get("status", "")).upper()
        cap = ""
        if isinstance(entry, dict):
            cap = entry.get("capability_id") or entry.get("id") or "?"
        if status != "APPROVED":
            unapproved.append(str(cap) + "=" + (status or "UNSET"))
    if unapproved:
        result["passed"] = False
        result["failed_check"] = "component_selection"
        result["reason"] = (
            "高风险组件未获 APPROVED / high-risk component(s) not APPROVED: "
            + ", ".join(unapproved)
            + ". 高风险组件（Data Grid/图表/富文本/代码编辑器/文件上传/PDF/日期/树）"
            "在 P1<->P2 之间必须完成选型 + POC 并登记为 APPROVED，否则阻断页面开发。"
            " 更新 outputs/frontend/10_planned/component-selection-register.yaml 后重试。"
        )
        return result
    # architecture_constraints check: every declared layer must have
    # responsibility + public_api (directory-drift guard, log-2 section 2).
    # Fail-closed: frontend tasks MUST declare the canonical architecture.
    arch = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "architecture-constraints.yaml"
    arch_data = None
    if arch.is_file():
        try:
            _d = json.loads(arch.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                arch_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            arch_data = None
    if arch_data is None:
        result["passed"] = False
        result["failed_check"] = "architecture_constraints"
        result["reason"] = (
            "架构约束事实源缺失或不可解析 (outputs/frontend/10_planned/"
            "architecture-constraints.yaml) / architecture constraints register "
            "missing or unparseable. 前端任务必须声明唯一目录架构名 + 每层职责 "
            "(responsibility/public_api) (fail-closed)。schema 见 "
            "architecture-constraints.schema.json。"
        )
        return result
    bad_layers = []
    _layers = arch_data.get("layers")
    if isinstance(_layers, list):
        for _lyr in _layers:
            if not isinstance(_lyr, dict):
                continue
            _lname = _lyr.get("layer") or "?"
            _resp = _lyr.get("responsibility")
            _pub = _lyr.get("public_api")
            # producer 会写入 TODO 占位作为 helpful 提示；门禁负责「填满才放行」。
            _resp_ok = isinstance(_resp, str) and _resp.strip() and not _resp.startswith("TODO:")
            _pub_ok = isinstance(_pub, str) and _pub.strip() and not _pub.startswith("TODO:")
            if not _resp_ok or not _pub_ok:
                bad_layers.append(str(_lname))
    if bad_layers:
        result["passed"] = False
        result["failed_check"] = "architecture_constraints"
        result["reason"] = (
            "架构层缺 responsibility/public_api（或为 TODO 占位）/ architecture "
            "layer(s) missing non-TODO responsibility or public_api: " + ", ".join(bad_layers) + ". "
            "每层必须声明唯一职责与 Public API 并替换所有 TODO 占位，否则视为目录漂移 (log-2 §2)。"
            " 更新 outputs/frontend/10_planned/architecture-constraints.yaml 后重试。"
        )
        return result
    # state_ownership check: every declared state must have a unique owner
    # (state-ownership drift guard, log-2 section 4 + protocol 18).
    # Fail-closed: frontend tasks MUST declare state ownership.
    som = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "state-ownership-matrix.yaml"
    som_data = None
    if som.is_file():
        try:
            _d = json.loads(som.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                som_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            som_data = None
    if som_data is None:
        result["passed"] = False
        result["failed_check"] = "state_ownership"
        result["reason"] = (
            "状态归属矩阵缺失或不可解析 (outputs/frontend/10_planned/"
            "state-ownership-matrix.yaml) / state ownership matrix missing or "
            "unparseable. 前端任务必须为每类状态声明唯一 owner (fail-closed)。"
            " schema 见 state-ownership-matrix.schema.json。"
        )
        return result
    missing_owner = []
    _owners = {}
    dup_owners = []
    _states = som_data.get("states")
    if isinstance(_states, list):
        for _st in _states:
            if not isinstance(_st, dict):
                continue
            _sid = _st.get("state_id") or "?"
            _owner = _st.get("owner")
            # producer 会写入 TODO 占位作为 helpful 提示；门禁负责「填满才放行」。
            if not (isinstance(_owner, str) and _owner.strip() and not _owner.startswith("TODO:")):
                missing_owner.append(str(_sid))
            else:
                if _owner in _owners:
                    dup_owners.append(str(_owner))
                else:
                    _owners[_owner] = True
    if missing_owner or dup_owners:
        result["passed"] = False
        result["failed_check"] = "state_ownership"
        _parts = []
        if missing_owner:
            _parts.append("缺 owner（或为 TODO 占位）/ missing owner: " + ", ".join(missing_owner))
        if dup_owners:
            _parts.append("owner 非唯一 / non-unique owner: " + ", ".join(sorted(set(dup_owners))))
        result["reason"] = (
            "状态归属不满足 / state ownership violation: " + "; ".join(_parts) + ". "
            "每个状态必须有唯一非 TODO 的 owner (log-2 §4 + 协议 18)，多状态共享同一 owner 或缺 owner/TODO 占位即为归属漂移。"
            " 更新 outputs/frontend/10_planned/state-ownership-matrix.yaml 后重试。"
        )
        return result
    # vendor_adapter check: every declared third-party library must forbid
    # direct usage in business pages and declare an adapter_dir
    # (vendor-direct-usage guard, log-1 Q1 + log-2 section 10).
    # Fail-closed: frontend tasks MUST declare vendor adapters.
    var = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "vendor-adapter-registry.yaml"
    var_data = None
    if var.is_file():
        try:
            _d = json.loads(var.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                var_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            var_data = None
    if var_data is None:
        result["passed"] = False
        result["failed_check"] = "vendor_adapter"
        result["reason"] = (
            "第三方适配注册表缺失或不可解析 (outputs/frontend/10_planned/"
            "vendor-adapter-registry.yaml) / vendor adapter registry missing or "
            "unparseable. 前端任务必须声明所用第三方库的适配目录与禁直用规则 "
            "(fail-closed)。schema 见 vendor-adapter-registry.schema.json。"
        )
        return result
    bad_vendors = []
    _libs = var_data.get("libraries")
    if isinstance(_libs, list):
        for _lib in _libs:
            if not isinstance(_lib, dict):
                continue
            _lname = _lib.get("library") or "?"
            _direct = _lib.get("direct_usage_in_business_pages")
            _adir = _lib.get("adapter_dir")
            if not (isinstance(_direct, str) and _direct.lower() == "forbidden"):
                bad_vendors.append(str(_lname) + "(direct_usage=" + str(_direct) + ")")
            # producer 会写入 TODO 占位作为 helpful 提示；门禁负责「填满才放行」。
            elif not (isinstance(_adir, str) and _adir.strip() and not _adir.startswith("TODO:")):
                bad_vendors.append(str(_lname) + "(missing adapter_dir or TODO)")
    if bad_vendors:
        result["passed"] = False
        result["failed_check"] = "vendor_adapter"
        result["reason"] = (
            "第三方库未禁直用或缺适配目录（或为 TODO 占位）/ vendor library allows direct usage or "
            "missing adapter_dir: " + ", ".join(bad_vendors) + ". "
            "业务页面禁止直接 import 第三方库，仅唯一 adapter_dir 可 import (log-1 Q1 + log-2 §10)。"
            " 更新 outputs/frontend/10_planned/vendor-adapter-registry.yaml 后重试。"
        )
        return result
    # api_error_mapping check: fail-closed; every frontend task MUST maintain an
    # error-code-to-UI-state mapping (protocol 07 row 11 strengthen).
    aem = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "api-error-mapping.yaml"
    aem_data = None
    if aem.is_file():
        try:
            _d = json.loads(aem.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                aem_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            aem_data = None
    if aem_data is None:
        result["passed"] = False
        result["failed_check"] = "api_error_mapping"
        result["reason"] = (
            "API 错误码到 UI 状态映射缺失或不可解析 (outputs/frontend/10_planned/"
            "api-error-mapping.yaml) / api-error-mapping missing or unparseable. "
            "前端任务必须为每个稳定业务错误码维护唯一 UI 状态映射 (protocol 07, fail-closed)。"
        )
        return result
    _mappings = aem_data.get("mappings")
    if not isinstance(_mappings, list) or not _mappings:
        result["passed"] = False
        result["failed_check"] = "api_error_mapping"
        result["reason"] = (
            "api-error-mapping.mappings 为空 / api-error-mapping mappings list is empty. "
            "至少维护一个错误码到 UI 状态的映射 (protocol 07 row 11)。"
        )
        return result
    bad_mappings = []
    for _m in _mappings:
        if not isinstance(_m, dict):
            continue
        _code = _m.get("error_code")
        _state = _m.get("ui_state")
        # producer 会写入 TODO 占位作为 helpful 提示；门禁负责「填满才放行」。
        if not (isinstance(_code, str) and _code.strip() and not _code.startswith("TODO:")) or not (isinstance(_state, str) and _state.strip() and not _state.startswith("TODO:")):
            bad_mappings.append(str(_code) + "->" + str(_state))
    if bad_mappings:
        result["passed"] = False
        result["failed_check"] = "api_error_mapping"
        result["reason"] = (
            "错误码映射缺 error_code 或 ui_state（或为 TODO 占位）/ api-error-mapping entries missing "
            "non-TODO error_code or ui_state: " + ", ".join(bad_mappings) + ". "
            "至少维护一个非 TODO 占位的错误码到 UI 状态映射 (protocol 07 row 11)，填满后再 authorize。"
        )
        return result
    # mock_contract check: fail-closed; every frontend task MUST maintain a
    # mock scenario contract bound to the formal OpenAPI/contract version
    # (protocol 35 row 12 strengthen).
    mct = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "mock-contract.yaml"
    mct_data = None
    if mct.is_file():
        try:
            _d = json.loads(mct.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                mct_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            mct_data = None
    if mct_data is None:
        result["passed"] = False
        result["failed_check"] = "mock_contract"
        result["reason"] = (
            "Mock 契约事实源缺失或不可解析 (outputs/frontend/10_planned/"
            "mock-contract.yaml) / mock-contract missing or unparseable. "
            "前端任务必须维护 Mock 场景清单并与正式契约版本绑定 (protocol 35, fail-closed)。"
        )
        return result
    _scenarios = mct_data.get("scenarios")
    if not isinstance(_scenarios, list) or not _scenarios:
        result["passed"] = False
        result["failed_check"] = "mock_contract"
        result["reason"] = (
            "mock-contract.scenarios 为空 / mock-contract scenarios list is empty. "
            "至少维护一个与正式契约版本绑定的 Mock 场景 (protocol 35 row 12)。"
        )
        return result
    bad_scenarios = []
    for _s in _scenarios:
        if not isinstance(_s, dict):
            continue
        _endpoint = _s.get("endpoint")
        _sid = _s.get("scenario_id")
        _cv = _s.get("contract_version")
        _status = _s.get("status")
        # producer 会写入 TODO 占位作为 helpful 提示；门禁负责「填满才放行」。
        if not (isinstance(_endpoint, str) and _endpoint.strip() and not _endpoint.startswith("TODO:")):
            bad_scenarios.append("missing or TODO endpoint")
        elif not (isinstance(_sid, str) and _sid.strip() and not _sid.startswith("TODO:")):
            bad_scenarios.append(str(_endpoint) + "=missing or TODO scenario_id")
        elif not (isinstance(_cv, str) and _cv.strip() and not _cv.startswith("TODO:")):
            bad_scenarios.append(str(_endpoint) + "=" + str(_sid) + "=missing or TODO contract_version")
        elif not (isinstance(_status, str) and _status.strip() and not _status.startswith("TODO:")):
            bad_scenarios.append(str(_endpoint) + "=" + str(_sid) + "=missing or TODO status")
    if bad_scenarios:
        result["passed"] = False
        result["failed_check"] = "mock_contract"
        result["reason"] = (
            "Mock 契约场景不完整（含 TODO 占位）/ mock-contract scenarios incomplete: "
            + ", ".join(bad_scenarios) + ". 每个场景必须有非 TODO 的 endpoint、scenario_id、"
            "contract_version 和 status，填满后再 authorize。"
        )
        return result
    # formatter_registry check: fail-closed; every frontend task MUST declare a
    # single-source formatter policy (protocol 38 row 13 strengthen).
    frg = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "formatter-registry.yaml"
    frg_data = None
    if frg.is_file():
        try:
            _d = json.loads(frg.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                frg_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            frg_data = None
    if frg_data is None:
        result["passed"] = False
        result["failed_check"] = "formatter_registry"
        result["reason"] = (
            "Formatter Registry 缺失或不可解析 (outputs/frontend/10_planned/"
            "formatter-registry.yaml) / formatter-registry missing or unparseable. "
            "前端任务必须为日期、时间、数字、金额、百分比、币种、单位、枚举和空值声明统一 formatter "
            "策略 (protocol 38, fail-closed)。"
        )
        return result
    _formatters = frg_data.get("formatters")
    if not isinstance(_formatters, list) or not _formatters:
        result["passed"] = False
        result["failed_check"] = "formatter_registry"
        result["reason"] = (
            "formatter-registry.formatters 为空 / formatter-registry formatters list is empty. "
            "至少声明一个 formatter 策略 (protocol 38 row 13)。"
        )
        return result
    bad_formatters = []
    for _f in _formatters:
        if not isinstance(_f, dict):
            continue
        _cat = _f.get("category")
        _policy = _f.get("policy_id")
        if not (isinstance(_cat, str) and _cat.strip()):
            bad_formatters.append("missing category")
        elif not (isinstance(_policy, str) and _policy.strip() and not _policy.startswith("TODO:")):
            bad_formatters.append(str(_cat) + "=TODO")
    if bad_formatters:
        result["passed"] = False
        result["failed_check"] = "formatter_registry"
        result["reason"] = (
            "formatter registry 未填写 / formatter-registry entries incomplete: "
            + ", ".join(bad_formatters) + ". 每个 category 必须有非 TODO 的 policy_id。"
        )
        return result
    # migration_ledger check: OPTIONAL (only needed for migration tasks).
    # NOT fail-closed: a missing ledger is allowed (no migration in this task).
    # If a ledger exists, any item with legacy_remaining > 0 MUST have
    # zero_reference_verified == true (migration-closure guard, log-2 §24 + §6).
    mig = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / "migration-ledger.yaml"
    mig_data = None
    if mig.is_file():
        try:
            _d = json.loads(mig.read_text(encoding="utf-8"))
            if isinstance(_d, dict):
                mig_data = _d
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            mig_data = None
    if mig_data is not None:
        unfinished = []
        _items = mig_data.get("items")
        if isinstance(_items, list):
            for _it in _items:
                if not isinstance(_it, dict):
                    continue
                _remaining = _it.get("legacy_remaining")
                try:
                    _remaining = int(_remaining)
                except (TypeError, ValueError):
                    _remaining = 0
                if _remaining > 0:
                    if _it.get("zero_reference_verified") is not True:
                        unfinished.append(str(_it.get("item") or "?"))
        if unfinished:
            result["passed"] = False
            result["failed_check"] = "migration_ledger"
            result["reason"] = (
                "迁移未闭环且未提供零引用证明 / migration not closed and "
                "zero_reference_verified != true: " + ", ".join(unfinished) + ". "
                "legacy_remaining > 0 的迁移项必须提供零引用证明 (log-2 §24 + §6)，"
                "否则视为旧实现未删除。更新 outputs/frontend/10_planned/migration-ledger.yaml 后重试。"
            )
            return result
    # --- page-composition governance (log-20260731) -------------------------
    # fail-closed checks for the page-composition layer + API requirement
    # registry + component/pattern/style registries. These close the gap between
    # "component selection done" and "page development may start": a page MUST
    # have a Screen Blueprint with a declared template before production code.
    def _pomaster_load_factsource(name):
        """Load + parse a 10_planned factsource YAML; return dict or None."""
        _p = _Path(repo_root) / "outputs" / "frontend" / "10_planned" / name
        if not _p.is_file():
            return None
        try:
            _d = json.loads(_p.read_text(encoding="utf-8"))
            return _d if isinstance(_d, dict) else None
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            return None

    _COMPOSITION_REGISTRIES = (
        ("application_shell", "application-shell-registry.yaml", "Application Shell Registry"),
        ("page_template_registry", "page-template-registry.yaml", "Page Template Registry"),
        ("page_anatomy_registry", "page-anatomy-registry.yaml", "Page Anatomy Registry"),
        ("action_placement_registry", "action-placement-registry.yaml", "Action Placement Registry"),
        ("navigation_transition_registry", "navigation-transition-registry.yaml", "Navigation Transition Registry"),
        ("component_registry", "component-registry.yaml", "Component Registry"),
        ("pattern_registry", "pattern-registry.yaml", "Pattern Registry"),
    )
    for _check_name, _file, _label in _COMPOSITION_REGISTRIES:
        _data = _pomaster_load_factsource(_file)
        if _data is None:
            result["passed"] = False
            result["failed_check"] = _check_name
            result["reason"] = (
                _label + " 缺失或不可解析 (outputs/frontend/10_planned/"
                + _file + ") / " + _file.replace(".yaml", "") + " missing or unparseable. "
                "前端任务必须维护页面构图治理事实源 (log-20260731, fail-closed)。"
            )
            return result
    # style_ownership_registry: fail-closed on existence + every layer has a
    # non-TODO owner (log-20260730 CSS effect model + log-20260730-3 §39 Style Gate).
    _sor = _pomaster_load_factsource("style-ownership-registry.yaml")
    if _sor is None:
        result["passed"] = False
        result["failed_check"] = "style_ownership_registry"
        result["reason"] = (
            "Style Ownership Registry 缺失或不可解析 (outputs/frontend/10_planned/"
            "style-ownership-registry.yaml) / style-ownership-registry missing or "
            "unparseable. 前端任务必须声明全局样式入口与每层样式所有者 (fail-closed)。"
        )
        return result
    _bad_style = []
    _sor_layers = _sor.get("layers")
    if isinstance(_sor_layers, list):
        for _lyr in _sor_layers:
            if not isinstance(_lyr, dict):
                continue
            _owner = _lyr.get("owner")
            if not (isinstance(_owner, str) and _owner.strip() and not _owner.startswith("TODO:")):
                _bad_style.append(str(_lyr.get("scope") or "?"))
    if _bad_style:
        result["passed"] = False
        result["failed_check"] = "style_ownership_registry"
        result["reason"] = (
            "样式层缺 owner / style layer(s) missing owner: "
            + ", ".join(_bad_style) + ". 每个样式 scope 必须有非 TODO 的 owner (log-20260730-3 §39)。"
        )
        return result
    # design_baseline confirmation: fail-closed. The project MUST explicitly
    # confirm the design/style baseline before implementation is authorized.
    # The source (skill / framework-default / prototype-derived / copied-css /
    # design-system / manual) is the project's choice; the gate only checks
    # that confirmation happened, not that the token values are "correct".
    _db = _sor.get("design_baseline")
    if not isinstance(_db, dict):
        result["passed"] = False
        result["failed_check"] = "design_baseline_confirmation"
        result["reason"] = (
            "设计基线未确认 / design baseline not confirmed: style-ownership-registry.yaml "
            "缺少 design_baseline 段。样式/设计基线（token 值、视觉来源）必须显式确认后才能开工。"
            " 运行 manage_frontend_lifecycle.py confirm-design --source <enum> [--source-ref <ref>] "
            "完成确认；baseline_source 可选 skill-derived/framework-default/prototype-derived/"
            "copied-css/design-system/manual（任一即可，门禁不校验值对不对）。"
        )
        return result
    _db_status = str(_db.get("status", "")).lower()
    if _db_status != "confirmed":
        result["passed"] = False
        result["failed_check"] = "design_baseline_confirmation"
        result["reason"] = (
            "设计基线未确认 / design baseline not confirmed: design_baseline.status='"
            + (_db_status or "未设置")
            + "'，需为 'confirmed'。样式/设计基线（token 值、视觉来源）未走确认流程就开工是"
            "禁止的。运行 manage_frontend_lifecycle.py confirm-design --source <enum> "
            "[--source-ref <ref>] 完成确认。"
        )
        return result
    _db_source = _db.get("baseline_source", "")
    if not (isinstance(_db_source, str) and _db_source.strip() and not _db_source.startswith("TODO:")):
        result["passed"] = False
        result["failed_check"] = "design_baseline_confirmation"
        result["reason"] = (
            "设计基线 baseline_source 未设 / baseline_source missing or TODO: "
            + str(_db_source) + ". 确认时必须声明样式来源（skill-derived/framework-default/"
            "prototype-derived/copied-css/design-system/manual 之一）。"
        )
        return result
    # api_requirement_registry: fail-closed on existence + non-empty requirements
    # (log-20260731 §3). A page with backend-dependent actions MUST trace to a
    # requirement; the compiler derives these from Screen Blueprint actions.
    _arr = _pomaster_load_factsource("api-requirement-registry.yaml")
    if _arr is None:
        result["passed"] = False
        result["failed_check"] = "api_requirement_registry"
        result["reason"] = (
            "API Requirement Registry 缺失或不可解析 (outputs/frontend/10_planned/"
            "api-requirement-registry.yaml) / api-requirement-registry missing or "
            "unparseable. 前端任务必须为 backend 依赖动作登记 API 需求 (log-20260731 §3, fail-closed)。"
            " 运行 compile_frontend_api_requirements.py 生成登记表后重试。"
        )
        return result
    _reqs = _arr.get("requirements")
    if not isinstance(_reqs, list) or not _reqs:
        result["passed"] = False
        result["failed_check"] = "api_requirement_registry"
        result["reason"] = (
            "api-requirement-registry.requirements 为空 / api-requirement-registry "
            "requirements list is empty. 至少登记一条 API 需求 (log-20260731 §3)。"
        )
        return result
    # --- OPTIONAL extended gate signals (fail-open when unset) ---------------
    # These are recorded via ``task.py governance-signal`` by out-of-band
    # producers (architecture-advisor / entropy-audit, currently manual). A
    # signal left unset is treated as not-applicable and does NOT block; only
    # an explicitly negative signal blocks. This keeps the gate fail-closed on
    # the wired checks above while staying fail-open on not-yet-wired signals.
    arch = data.get("architecture_ready") if isinstance(data, dict) else None
    if isinstance(arch, dict):
        arch_state = str(arch.get("state", "")).lower()
        if arch_state in ("needs_confirmation", "blocked", "failed"):
            result["passed"] = False
            result["failed_check"] = "architecture_ready"
            result["reason"] = (
                "组件架构门禁未就绪 / component architecture gate not ready: "
                "architecture_ready.state=" + arch_state + " ("
                + str(arch.get("reason", "")) + "). 需先解决 architecture-advisor "
                "报告的阻断问题并登记 COMPONENT_ARCHITECTURE_READY。"
            )
            return result
    gov = data.get("governance_degraded") if isinstance(data, dict) else None
    if isinstance(gov, dict):
        gov_deg = gov.get("degraded")
        if gov_deg is True or str(gov_deg).lower() == "true":
            result["passed"] = False
            result["failed_check"] = "governance_degraded"
            result["reason"] = (
                "前端治理已降级 / frontend governance degraded (FRONTEND_GOVERNANCE_DEGRADED): "
                + str(gov.get("reason", "")) + ". 熵增审计超阈值，需先收敛再回到页面开发。"
            )
            return result
    return result
'''

# Standard install locations relative to the consumer project, then this
# package's own location at install time (absolute).  Rendered as a Python
# literal into every injected copy of the planner-gate helpers.
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
POMASTER_PACKAGE_CANDIDATES = (
    ".agents/skills/pomaster",
    ".claude/skills/pomaster",
    str(PACKAGE_ROOT),
)
PLANNER_GATE_HELPERS = PLANNER_GATE_HELPERS.replace(
    "__POMASTER_PACKAGE_CANDIDATES__", repr(POMASTER_PACKAGE_CANDIDATES)
)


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
    ("master:",         "-protocol"),
    ("backend:",        "-protocol"),
    ("backend-stack:",  None),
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
        frontmatter_id = _pomaster_bind_frontmatter_id(md)
        if frontmatter_id == pid:
            return md
        # v14 frontend files have no frontmatter id; match by stem suffix.
        if pid.startswith("master:") and md.stem.endswith(slug):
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
    resolved_specs = {}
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
            layer = "backend" if matched_prefix.startswith("backend") else "frontend"
            print(colored(
                f"No installed spec matches {pid} under .trellis/spec/{layer}/ - "
                f"run governance_sync first.",
                Colors.RED,
            ))
            return 1
        # ``SPEC_DIR_MISSING`` sentinel: spec layer not installed yet;
        # allow pre-install binding so early tasks can pre-declare intent.
        resolved_specs[pid] = resolved
        if pid not in merged:
            merged.append(pid)
    # Persist the frontend universal/master/path bridge as machine-readable
    # task state.  Recompute it from every installed master binding so stale
    # aliases cannot survive a protocol rename.  When the frontend layer exists,
    # drop old master IDs that no longer resolve; otherwise a retired protocol
    # remains in ``protocols`` even though it has no identity row.  Pre-install
    # declarations have no resolvable path yet and therefore remain
    # protocols-only until re-bound.
    active_protocols = []
    for pid in merged:
        if not isinstance(pid, str) or not pid.startswith("master:"):
            active_protocols.append(pid)
            continue
        resolved = resolved_specs.get(pid)
        if resolved is None:
            resolved = _pomaster_find_installed_spec(repo_root, pid)
        if resolved is None:
            continue
        active_protocols.append(pid)
    merged = active_protocols
    frontend_identities = []
    seen_universal = set()
    seen_master = set()
    seen_paths = set()
    for pid in merged:
        if not isinstance(pid, str) or not pid.startswith("master:"):
            continue
        resolved = resolved_specs.get(pid)
        if resolved is None:
            resolved = _pomaster_find_installed_spec(repo_root, pid)
        if resolved in (None, "SPEC_DIR_MISSING"):
            continue
        try:
            relative = resolved.resolve().relative_to(repo_root.resolve()).as_posix()
        except (OSError, ValueError):
            print(colored(f"Installed spec escapes repository root: {resolved}", Colors.RED))
            return 1
        suffix = pid.split(":", 1)[1]
        universal_id = "universal:" + suffix
        if universal_id in seen_universal or pid in seen_master or relative in seen_paths:
            print(colored(
                "Frontend identity mapping is not one-to-one: "
                f"universal_id={universal_id}, master_id={pid}, path={relative}",
                Colors.RED,
            ))
            return 1
        seen_universal.add(universal_id)
        seen_master.add(pid)
        seen_paths.add(relative)
        frontend_identities.append({
            "universal_id": universal_id,
            "master_id": pid,
            "path": relative,
        })
    binding["protocols"] = merged
    binding["frontend_identities"] = frontend_identities
    binding.setdefault("bound_at", args.bound_at or "brainstorm")
    binding.setdefault("bound_by", args.bound_by or "trellis-brainstorm")
    binding["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    data["spec_binding"] = binding
    write_json(task_json, data)
    print(colored(f"Bound {len(merged)} protocol(s) to {full_path.name}", Colors.GREEN))
    for pid in merged:
        print(f"  - {pid}")
    return 0
''' + PLANNER_GATE_HELPERS + '''

# --- frontend planner gate: cmd_start stage-gate + planner-gate recorder ----


def _pomaster_frontend_planner_gate(args, repo_root):
    """cmd_start gate: block planning->in_progress for frontend tasks.

    Called at the TOP of cmd_start BEFORE the planning->in_progress flip.
    Returns 0 to allow the transition, 1 to block (with a Chinese+English
    reason naming the failed check and how to satisfy it). Non-frontend tasks
    and missing task directories no-op (return 0) - cmd_start's own checks
    handle the not-found case.
    """
    # Emit the bilingual reason as UTF-8 regardless of the host console
    # encoding (mirrors inject-subagent-context.py's stdout reconfigure) so
    # the Chinese half is readable when captured by the AI runtime.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass
    full_path = resolve_task_dir(args.dir, repo_root)
    if not full_path.is_dir():
        return 0
    eval_result = _pomaster_eval_frontend_planner_gate(repo_root, full_path)
    if not eval_result["frontend"] or eval_result["passed"]:
        return 0
    print(colored(
        "前端规划员门禁阻断 / Frontend planner gate BLOCKED "
        "(planning -> in_progress refused)",
        Colors.RED,
    ))
    print(f"  失败检查 / failed check: {eval_result['failed_check']}")
    print(f"  原因 / reason: {eval_result['reason']}")
    print(colored(
        "  满足门禁后重新运行 task.py start / "
        "Re-run `task.py start` after satisfying the gate.",
        Colors.YELLOW,
    ))
    return 1


def cmd_planner_gate(args):
    """Recorder: write task.json.frontend_planner.{stage, gate_status, checks[]}.

    Idempotent: write_json overwrites the whole frontend_planner object, so
    re-running with the same status does not duplicate state.
    """
    from datetime import datetime, timezone
    repo_root = get_repo_root()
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
    status = (args.status or "").strip().lower()
    if status not in ("pending", "passed", "blocked"):
        print(colored(
            f"Error: --status must be one of pending|passed|blocked (got: {args.status})",
            Colors.RED,
        ))
        return 1
    checks = []
    for raw in args.checks or []:
        if "=" not in raw:
            print(colored(f"Error: --check must be name=state (got: {raw})", Colors.RED))
            return 1
        name, _, state = raw.partition("=")
        checks.append({"name": name.strip(), "state": state.strip()})
    fp = data.get("frontend_planner")
    if not isinstance(fp, dict):
        fp = {}
    fp["gate_status"] = status
    if args.stage is not None:
        fp["stage"] = args.stage
    fp.setdefault("stage", "pre-implementation")
    fp["checks"] = checks
    fp["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    data["frontend_planner"] = fp
    write_json(task_json, data)
    print(colored(
        f"Recorded frontend_planner.gate_status={status} "
        f"(stage={fp.get('stage')}, checks={len(checks)}) to {full_path.name}",
        Colors.GREEN,
    ))
    return 0


def cmd_governance_signal(args):
    """Recorder: write an extended gate signal into task.json.

    Two signals (consumer-side of the write-blocking multi-signal extension;
    producers are out-of-band advisors/audits):
      - architecture_ready    -> task.json.architecture_ready{state,reason,updated_at}
      - governance_degraded   -> task.json.governance_degraded{degraded,reason,updated_at}

    The eval gate (_pomaster_eval_frontend_planner_gate) reads these as
    OPTIONAL fail-open checks: only an explicitly non-ready value blocks.
    """
    from datetime import datetime, timezone
    repo_root = get_repo_root()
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
    signal = (args.signal or "").strip()
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if signal == "architecture_ready":
        state = (args.state or "").strip().lower()
        if state not in ("ready", "needs_confirmation", "blocked", "failed"):
            print(colored(
                "Error: --state must be one of "
                f"ready|needs_confirmation|blocked|failed (got: {args.state})",
                Colors.RED,
            ))
            return 1
        data["architecture_ready"] = {
            "state": state, "reason": args.reason or "", "updated_at": now,
        }
    elif signal == "governance_degraded":
        degraded = (args.degraded or "").strip().lower()
        if degraded not in ("true", "false"):
            print(colored(
                f"Error: --degraded must be true|false (got: {args.degraded})",
                Colors.RED,
            ))
            return 1
        data["governance_degraded"] = {
            "degraded": degraded == "true",
            "reason": args.reason or "", "updated_at": now,
        }
    else:
        print(colored(
            f"Error: unknown signal '{signal}' (expected architecture_ready|governance_degraded)",
            Colors.RED,
        ))
        return 1
    write_json(task_json, data)
    print(colored(f"Recorded signal {signal} to {full_path.name}", Colors.GREEN))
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
        "protocol_ids", nargs="+", help="Protocol IDs like master:security-protocol, backend:security-protocol or backend-stack:java"
    )
    bind_parser.add_argument("--bound-at", default=None, help="Phase name; default 'brainstorm'")
    bind_parser.add_argument("--bound-by", default=None, help="Caller name; default 'trellis-brainstorm'")
    bind_parser.set_defaults(func=cmd_bind_spec)

    # pomaster:planner-gate-call - planner-gate subparser (records frontend_planner gate status)
    planner_gate_parser = subparsers.add_parser(
        "planner-gate",
        help="Record frontend_planner gate status {stage, gate_status, checks[]} in task.json.",
    )
    planner_gate_parser.add_argument("dir", help="Task directory or task name")
    planner_gate_parser.add_argument(
        "--status", required=True, choices=("pending", "passed", "blocked"),
        help="Gate status to record",
    )
    planner_gate_parser.add_argument(
        "--stage", default=None, help="Stage name (e.g. P2, pre-implementation)"
    )
    planner_gate_parser.add_argument(
        "--check", action="append", dest="checks", default=[],
        help="A check entry as name=state (repeatable)",
    )
    planner_gate_parser.set_defaults(func=cmd_planner_gate)

    # pomaster:planner-gate-call - governance-signal subparser (records extended gate signals)
    governance_signal_parser = subparsers.add_parser(
        "governance-signal",
        help="Record an extended gate signal (architecture_ready / governance_degraded) in task.json.",
    )
    governance_signal_parser.add_argument("dir", help="Task directory or task name")
    governance_signal_parser.add_argument(
        "signal", choices=("architecture_ready", "governance_degraded"),
        help="Which signal to record",
    )
    governance_signal_parser.add_argument(
        "--state", default=None,
        help="architecture_ready state: ready|needs_confirmation|blocked|failed"
    )
    governance_signal_parser.add_argument(
        "--degraded", default=None, help="governance_degraded flag: true|false"
    )
    governance_signal_parser.add_argument("--reason", default="", help="Optional reason note")
    governance_signal_parser.set_defaults(func=cmd_governance_signal)
'''


# Injected line added to the ``commands = { ... }`` dispatch dict inside
# ``def main()``.  task.py routes commands via a hardcoded dict lookup (not
# ``args.func``) so the subparser registration alone is insufficient — we
# must also register the command → callable mapping.
TASK_PY_DISPATCH_INJECTION = (
    '        "bind-spec": cmd_bind_spec,  # pomaster:spec-enforcement-call\n'
    '        "planner-gate": cmd_planner_gate,  # pomaster:planner-gate-call\n'
    '        "governance-signal": cmd_governance_signal,  # pomaster:planner-gate-call\n'
)


# Call-site block injected at the TOP of ``cmd_start`` (before the
# ``active = set_active_task(...)`` line, i.e. BEFORE the planning ->
# in_progress flip).  Brackets use the planner-gate marker pair so the
# spec-enforcement cleaning loop leaves it alone.
TASK_PY_PLANNER_GATE_CALL = (
    "    # pomaster:planner-gate-start\n"
    "    _pomaster_planner_gate_rc = _pomaster_frontend_planner_gate(args, repo_root)\n"
    "    if _pomaster_planner_gate_rc:\n"
    "        return _pomaster_planner_gate_rc\n"
    "    # pomaster:planner-gate-end\n"
)


# Call-site block injected into the subagent hook's ``main()``.
#
# Anchored BEFORE Trellis's ``repo_root = find_repo_root(cwd)`` bail-out, and it
# resolves its own project root, because Trellis's ``find_repo_root`` only
# accepts a ``.git`` directory. In a Trellis project that is not a git
# repository the upstream helper returns None and ``main()`` exits silently -
# which would silently disable this gate. ``_pomaster_hook_project_root``
# accepts ``.trellis`` as well (mirroring frontend-write-gate.py), so the gate
# runs in non-git projects too. Fails open (allow) when no root is resolvable.
SUBAGENT_PLANNER_GATE_CALL = (
    "    # pomaster:planner-gate-start\n"
    "    if subagent_type == AGENT_IMPLEMENT:\n"
    "        _pomaster_gate_root = _pomaster_hook_project_root(cwd)\n"
    "        if _pomaster_gate_root:\n"
    "            _pomaster_deny_reason = _pomaster_subagent_frontend_gate(\n"
    "                input_data, _pomaster_gate_root\n"
    "            )\n"
    "            if _pomaster_deny_reason:\n"
    "                _pomaster_deny_output = {\n"
    "                    \"hookSpecificOutput\": {\n"
    "                        \"hookEventName\": \"PreToolUse\",\n"
    "                        \"permissionDecision\": \"deny\",\n"
    "                        \"permissionDecisionReason\": _pomaster_deny_reason,\n"
    "                    },\n"
    "                }\n"
    "                print(json.dumps(_pomaster_deny_output, ensure_ascii=False))\n"
    "                sys.exit(0)\n"
    "    # pomaster:planner-gate-end\n"
)


# Helper-function block injected into the subagent hook.  Reuses
# PLANNER_GATE_HELPERS (same eval logic as task.py) plus a thin adapter that
# resolves the ACTIVE task (via resolve_active_task) and returns a deny reason
# string (or None to allow).  Depends only on stdlib + the hook's existing
# _detect_platform / Path / sys / json names; clean no-op when there is no
# active task (matches existing hook behavior).
SUBAGENT_HOOK_INJECTION = PLANNER_GATE_HELPERS + '''

# --- frontend planner gate: subagent (trellis-implement) deny adapter --------


def _pomaster_hook_project_root(start):
    """Resolve the project root accepting ``.git`` OR ``.trellis``.

    Trellis's own ``find_repo_root`` only accepts ``.git``, so in a Trellis
    project that is not a git repository it returns None and the hook exits
    before the planner gate can run. This mirrors frontend-write-gate.py's
    resolution so the gate also works in non-git projects. Returns a str path
    or None (caller fails open on None).
    """
    from pathlib import Path as _Path
    try:
        current = _Path(start or ".").resolve()
    except Exception:
        return None
    while True:
        try:
            if (current / ".git").exists() or (current / ".trellis").is_dir():
                return str(current)
        except Exception:
            return None
        if current == current.parent:
            return None
        current = current.parent


def _pomaster_subagent_frontend_gate(input_data, repo_root):
    """Return a deny reason string if trellis-implement must be blocked, else None.

    No active task / stale task / non-frontend task / passed gate -> None
    (allow, clean no-op matching existing hook behavior). Frontend task with
    the gate not passed -> Chinese+English deny reason.
    """
    scripts_dir = Path(repo_root) / ".trellis" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        from common.active_task import resolve_active_task  # type: ignore[import-not-found]
    except Exception:
        return None  # cannot resolve -> allow (matches existing hook no-op)
    try:
        active = resolve_active_task(
            Path(repo_root), input_data, platform=_detect_platform(input_data)
        )
    except Exception:
        return None
    if not active.task_path or active.stale:
        return None
    task_dir = Path(repo_root) / active.task_path
    if not task_dir.is_dir():
        return None
    eval_result = _pomaster_eval_frontend_planner_gate(repo_root, task_dir)
    if not eval_result["frontend"] or eval_result["passed"]:
        return None
    return (
        "前端规划员门禁阻断：trellis-implement 派发被拒绝 / "
        "Frontend planner gate BLOCKED: trellis-implement dispatch denied. "
        "失败检查 / failed check: "
        + str(eval_result["failed_check"])
        + ". 原因 / reason: "
        + eval_result["reason"]
    )
'''


# Full content of the NEW file-layer write-gate hook
# (``.claude/hooks/frontend-write-gate.py``), PreToolUse on
# ``Edit|Write|MultiEdit``. Reuses PLANNER_GATE_HELPERS (the same eval logic as
# task.py + the subagent hook) so a failed frontend planner gate denies source
# writes from the main agent too — closing the gap the dispatch-layer gate
# cannot reach. Clean no-op (allow) on any unexpected condition so the gate
# can never wedge development. The ENTIRE string is written verbatim to the
# target file; the write-gate marker pair is embedded in the body so re-runs
# can detect an existing install.
WRITE_GATE_HOOK_INJECTION = (
    PLANNER_GATE_HELPERS
    + '''

# --- file-layer write gate (PreToolUse on Edit|Write|MultiEdit) --------------


# pomaster:write-gate-start
class _PomasterGateError(Exception):
    """A write-time judge could not judge (P3-10, PM-GATE-05).

    Raised for an adopted-but-unreadable governance input (unparseable
    existing-truth report or code-unit registry).  The hook main turns it into
    a deny when the target is under outputs/** or a protected source root
    (fail-closed, owner ruling O9) and into an allow elsewhere.
    """


# Write targets guarded fail-closed when a judge errors (owner ruling O9).
_POMASTER_PROTECTED_PREFIXES = ("outputs/", "src/")


# P2-5 (PM-GATE-04): the existing-truth verdict is a frontend verdict, so its
# NO-OP / LIMITED denial covers only the frontend-owned output roots
# (manifests/components.lock.yaml output_ownership of
# what-frontend-coding-should-do).  BP and backend outputs are never denied here.
_POMASTER_FRONTEND_OWNED_PREFIXES = (
    "outputs/frontend/",
    "outputs/handoffs/frontend-to-bp/",
    "outputs/handoffs/frontend-to-backend/",
)


def _pomaster_existing_truth_gate(cwd, target, input_data):
    """PR-3 existing-truth NO-OP gate: return a deny reason or None (allow).

    Reads outputs/frontend/10_planned/existing-truth/<active-task>.yaml for
    the ACTIVE task. When the report is effective AND mutation_permit.type
    is NONE with overall_verdict=SATISFIED, every write under the
    frontend-owned output roots (_POMASTER_FRONTEND_OWNED_PREFIXES) is denied
    (NO-OP is a first-class success - scenario S5 anti drive-by governance).
    When the permit is LIMITED, frontend-owned writes outside
    permit.scope.allowed are denied. BP/backend outputs are never denied here. A not-yet-effective
    report (ai judgment still pending ack) never activates the denial
    (scenario S6 mirror protection). Missing report / parse failure / ANY
    unexpected condition -> None (allow) - the hook must never wedge
    development (fail-open principle preserved).
    """
    import sys as _sys2
    from pathlib import Path as _Path2
    try:
        root = _Path2(cwd).resolve()
    except Exception:
        return None
    while root != root.parent:
        try:
            if (root / ".git").exists() or (root / ".trellis").is_dir():
                break
        except Exception:
            return None
        root = root.parent
    try:
        outputs_root = root / "outputs"
        resolved = _Path2(target).resolve()
        inside = resolved == outputs_root or outputs_root in resolved.parents
        if not inside:
            return None  # non-outputs path: the existing allowlist logic owns it
        relative_target = resolved.relative_to(root).as_posix()
        if not relative_target.startswith(_POMASTER_FRONTEND_OWNED_PREFIXES):
            return None  # BP / backend / orchestrator outputs: not a frontend verdict
        scripts_dir = root / ".trellis" / "scripts"
        if str(scripts_dir) not in _sys2.path:
            _sys2.path.insert(0, str(scripts_dir))
        from common.active_task import resolve_active_task  # type: ignore[import-not-found]
        active = resolve_active_task(_Path2(root), input_data, platform=None)
        if not getattr(active, "task_path", None) or getattr(active, "stale", False):
            return None
        report_path = (
            root / "outputs" / "frontend" / "10_planned" / "existing-truth"
            / (_Path2(active.task_path).name + ".yaml")
        )
        if not report_path.is_file():
            return None
        try:
            import yaml as _yaml
        except Exception:
            return None
        try:
            report = _yaml.safe_load(report_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise _PomasterGateError("existing-truth 报告不可解析 / unreadable existing-truth report: " + str(exc))
        if not isinstance(report, dict) or report.get("effective") is not True:
            return None
        permit = report.get("mutation_permit")
        if not isinstance(permit, dict):
            return None
        permit_type = permit.get("type")
        scope = permit.get("scope") if isinstance(permit.get("scope"), dict) else {}
        allowed = scope.get("allowed") if isinstance(scope.get("allowed"), list) else []
        if permit_type == "NONE" and report.get("overall_verdict") == "SATISFIED":
            return (
                "Existing-Truth NO-OP 生效：本任务存量判定 SATISFIED 且 Mutation "
                "Permit=NONE——NO-OP 是一等公民成功结果，本次无需任何治理文档改动，"
                "前端自有 outputs（outputs/frontend/ 与前端 handoff）写入被拒绝（防“顺手治理”，S5）。如判定已过时：先重新评估"
                "（evaluate_existing_truth.py）或走 ACR / Existing-truth NO-OP active: "
                "the existing facts satisfy this task (overall_verdict=SATISFIED, "
                "Mutation Permit=NONE) - NO-OP is a first-class success result; "
                "frontend-owned outputs/** writes are denied (anti drive-by governance, S5). To "
                "change the verdict, re-evaluate via evaluate_existing_truth.py or "
                "route an ACR."
            )
        if permit_type == "LIMITED":
            rel = resolved.relative_to(root).as_posix()
            for entry in allowed:
                if not isinstance(entry, str) or not entry:
                    continue
                base = entry.rstrip("/")
                if rel == base or rel.startswith(base + "/"):
                    return None  # inside the Gap Analysis allowance
            return (
                "Existing-Truth permit=LIMITED：目标不在 Mutation Permit 的 "
                "scope.allowed 内——只允许补 Gap Analysis 列出的对象 / "
                "Existing-truth permit=LIMITED: the target is outside "
                "permit.scope.allowed - only the objects listed by the Gap "
                "Analysis may be written (see the existing-truth report)."
            )
        return None
    except _PomasterGateError:
        raise
    except Exception:
        return None
# pomaster:write-gate-end


# pomaster:code-unit-gate-start
def _pomaster_code_unit_gate(cwd, target, input_data):
    """PR-7b Code Mutation Permit gate: return a deny reason or None (allow).

    Scoped by the L5 Governed Code Unit registry (outputs/frontend/
    10_planned/code-unit-registry.yaml, opt-in by file presence, D9: only unit
    boundaries are registered, never individual files). Ordered fail-open -
    ANY missing precondition returns None so pre-PR-7b behavior stays
    byte-identical while the registry is absent:

      1. no registry / unparseable -> None (projects that never opted in keep
         their exact previous hook bytes);
      2. active task unresolvable or stale -> None;
      3. target path covered by NO unit boundary -> None (unregistered source
         stays ungated: File-level truth is an L6 projection, not a unit);
      4. the writing task's F6 report carries no ACTIVE code_mutation_permit
         -> deny ONLY frozen-covered units (default-deny posture), otherwise
         fall through (binding a permit via analyze_change_localization.py
         --bind is what arms ordinary units);
      5. DEPRECATED-layer tiered enforcement (PRD chapter 8: new references
         into a DEPRECATED layer = blocker) fires only under the explicit
         opt-in switch architecture-constraints.dependency_enforcement =
         by_layer_status; default-absent keeps current behavior unchanged;
      6. covered unit outside permit.scope.allowed_units -> bilingual deny
         naming the unit + permit scope + rerun-analyze guidance.

    Never wedges development: every unexpected shape falls open to allow.
    """
    import sys as _sys3
    from pathlib import Path as _Path3
    try:
        root = _Path3(cwd).resolve()
    except Exception:
        return None
    while root != root.parent:
        try:
            if (root / ".git").exists() or (root / ".trellis").is_dir():
                break
        except Exception:
            return None
        root = root.parent
    try:
        registry_path = root / "outputs" / "frontend" / "10_planned" / "code-unit-registry.yaml"
        if not registry_path.is_file():
            return None
        try:
            import yaml as _yaml3
        except Exception:
            return None
        try:
            registry = _yaml3.safe_load(registry_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise _PomasterGateError("code-unit-registry 不可解析 / unreadable code-unit registry: " + str(exc))
        units = registry.get("units") if isinstance(registry, dict) else None
        if not isinstance(units, list) or not units:
            return None
        scripts_dir = root / ".trellis" / "scripts"
        if str(scripts_dir) not in _sys3.path:
            _sys3.path.insert(0, str(scripts_dir))
        from common.active_task import resolve_active_task  # type: ignore[import-not-found]
        try:
            active = resolve_active_task(_Path3(root), input_data, platform=None)
        except Exception:
            return None
        if not getattr(active, "task_path", None) or getattr(active, "stale", False):
            return None
        try:
            resolved = _Path3(target).resolve()
            rel = resolved.relative_to(root).as_posix().lower()
        except Exception:
            return None

        def _covered(unit):
            boundaries = unit.get("source_paths") if isinstance(unit.get("source_paths"), list) else []
            for boundary in boundaries:
                if not isinstance(boundary, str) or not boundary.strip():
                    continue
                base = boundary.strip().replace("\\\\", "/").rstrip("/")
                if base.endswith("/**"):
                    base = base[:-3]
                base = base.rstrip("/").lower()
                if base and (rel == base or rel.startswith(base + "/")):
                    return True
            return False

        hit_units = sorted(
            (unit for unit in units if isinstance(unit, dict) and _covered(unit)),
            key=lambda unit: str(unit.get("unit_id", "")),
        )
        if not hit_units:
            return None

        # Active task's own F6 report hosts the projected code permit
        # (single-key owner written by analyze_change_localization.py --bind).
        report_path = (
            root / "outputs" / "frontend" / "10_planned" / "existing-truth"
            / (_Path3(active.task_path).name + ".yaml")
        )
        permit = None
        try:
            if report_path.is_file():
                report = _yaml3.safe_load(report_path.read_text(encoding="utf-8"))
                permit = report.get("code_mutation_permit") if isinstance(report, dict) else None
        except Exception:
            permit = None
        scope = permit.get("scope") if isinstance(permit, dict) and isinstance(permit.get("scope"), dict) else {}
        raw_allowed = scope.get("allowed_units") if isinstance(scope.get("allowed_units"), list) else []
        allowed_units = [item for item in raw_allowed if isinstance(item, str)]
        permit_active = isinstance(permit, dict) and permit.get("status") == "ACTIVE"

        # --- DEPRECATED-layer tiered enforcement (opt-in switch) --------------
        try:
            arch_path = root / "outputs" / "frontend" / "10_planned" / "architecture-constraints.yaml"
            arch = None
            if arch_path.is_file():
                arch = _yaml3.safe_load(arch_path.read_text(encoding="utf-8"))
        except Exception:
            arch = None
        if isinstance(arch, dict) and arch.get("dependency_enforcement") == "by_layer_status":
            incoming = input_data.get("tool_input", {}) or {}
            added_chunks = [
                str(incoming.get(key)) for key in ("new_string", "content")
                if isinstance(incoming.get(key), str)
            ]
            edits = incoming.get("edits") if isinstance(incoming.get("edits"), list) else []
            for edit in edits:
                if isinstance(edit, dict) and isinstance(edit.get("new_string"), str):
                    added_chunks.append(edit["new_string"])
            # P3-10 (PM-GATE-06): only real module references count -- import /
            # export-from / require / dynamic import specifiers, comments
            # stripped -- resolved against the layer's public_api or directory.
            specifiers = _pomaster_import_specifiers(chr(10).join(added_chunks))
            deprecated = [
                layer for layer in (arch.get("layers") or [])
                if isinstance(layer, dict) and isinstance(layer.get("layer"), str)
                and layer.get("status") == "DEPRECATED"
            ]
            for layer in sorted(deprecated, key=lambda item: str(item.get("layer"))):
                layer_name = str(layer.get("layer")).strip()
                if any(_pomaster_specifier_hits_layer(spec, rel, layer) for spec in specifiers):
                    return (
                        "DEPRECATED 层新引用被拦：本次写入内容引入了对层 '" + layer_name + "' 的新引用"
                        "（dependency_enforcement=by_layer_status 分级执行：DEPRECATED 层新引用 = blocker）。"
                        "请通过 manage_acr.py 恢复层状态或立项迁移，或直接移除该引用 / "
                        "DEPRECATED-layer tiered enforcement: this edit introduces a new reference to "
                        "layer '" + layer_name + "' which is BLOCKED (new references into a DEPRECATED "
                        "layer are blockers). Route manage_acr.py to restore/migrate the layer or drop "
                        "the reference."
                    )

        # --- frozen units default-deny, then permit-scope containment ---------
        for unit in hit_units:
            uid_raw = unit.get("unit_id")
            uid = uid_raw if isinstance(uid_raw, str) and uid_raw else "<unnamed-unit>"
            in_scope = uid in allowed_units
            policy = unit.get("change_policy")
            if policy == "frozen" and not in_scope:
                policy_ref = unit.get("policy_ref")
                anchor = "缺 policy_ref 决策锚点"
                if isinstance(policy_ref, str) and policy_ref.strip():
                    anchor = "policy_ref=" + repr(policy_ref)
                return (
                    "Frozen Governed Code Unit 写入被拒：'" + uid + "' 已冻结（" + anchor + "）"
                    "且未被 ACTIVE Code Mutation Permit 的 scope.allowed_units 授权——冻结单元默认拒绝修改。"
                    "重跑 analyze_change_localization.py --task <id> --requirement '<变更意图>' --bind 获取正确 "
                    "scope；解冻须走 architect lane 的 manage_acr.py / Frozen code unit '" + uid
                    + "' is not authorized by an ACTIVE Code Mutation Permit (frozen units default-deny; "
                    "rerun analyze_change_localization.py to mint a scoped permit; unfreeze via manage_acr.py)."
                )
            if permit_active and not in_scope:
                listed = ", ".join(allowed_units) if allowed_units else "<空>"
                return (
                    "Code Mutation Permit 边界外写入被拒：目标落在 Governed Code Unit '" + uid
                    + "' 的 source_paths 边界内，但任务 Permit.scope.allowed_units=[" + listed
                    + "] 未授权该 Unit。重跑 analyze_change_localization.py --task <id> --requirement "
                    "'<变更意图>' --bind 生成包含正确 Unit 集的许可后再写 / Write target falls inside "
                    "code unit '" + uid + "' but outside permit.scope.allowed_units - rerun "
                    "analyze_change_localization.py to mint a correctly scoped Code Mutation Permit."
                )
        return None
    except _PomasterGateError:
        raise
    except Exception:
        return None


def _pomaster_import_specifiers(text):
    """Module specifiers of import/export-from/require/dynamic-import statements (comments removed)."""
    import re as _re
    code = _re.sub(r"/\\*.*?\\*/", " ", text, flags=_re.S)
    code = _re.sub(r"(^|[^:])//.*", lambda m: m.group(1), code)
    q = chr(39) + chr(34)
    pattern = _re.compile(
        r"(?:\\bfrom\\s*|\\bimport\\s*\\(\\s*|\\brequire\\s*\\(\\s*|\\bimport\\s+)(["
        + q + r"])([^" + q + r"]+)\\1"
    )
    return [match.group(2).strip() for match in pattern.finditer(code)]


def _pomaster_specifier_hits_layer(specifier, target_rel, layer):
    """True when an import specifier resolves into a layer (public_api prefix or layer directory)."""
    import posixpath as _posixpath
    spec = specifier.strip()
    public_api = str(layer.get("public_api") or "").strip().rstrip("/")
    if public_api and (spec == public_api or spec.startswith(public_api + "/")):
        return True
    layer_dir = str(layer.get("layer") or "").strip().strip("/").lower()
    if not layer_dir:
        return False
    if spec.startswith("."):
        base = _posixpath.dirname(str(target_rel))
        resolved = _posixpath.normpath(_posixpath.join(base, spec)).lower()
    elif spec.startswith(("@/", "~/")):
        resolved = "src/" + spec[2:].lower()
    else:
        return False
    return ("/" + layer_dir + "/") in ("/" + resolved + "/")
# pomaster:code-unit-gate-end


def _pomaster_bash_write_targets(command):
    """Paths a Bash command writes (P3-10, PM-GATE-05): redirections, tee,
    sed -i, cp/mv/install destinations, and PowerShell Set-Content /
    Add-Content / Out-File.  Unparseable commands yield a best-effort split."""
    import shlex as _shlex
    try:
        lexer = _shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except Exception:
        tokens = str(command).split()
    targets = []

    def _flush(segment):
        if not segment:
            return
        head = segment[0].replace("\\\\", "/").rsplit("/", 1)[-1].lower()
        args = segment[1:]
        plain = [arg for arg in args if not arg.startswith("-")]
        if head == "tee":
            targets.extend(plain)
        elif head == "sed" and any(arg == "--in-place" or arg.startswith(("-i", "--in-place=")) for arg in args):
            targets.extend(plain[1:])
        elif head in ("cp", "mv", "install", "copy-item", "move-item") and len(plain) >= 2:
            targets.append(plain[-1])
        elif head in ("set-content", "add-content", "out-file"):
            value = None
            for index, arg in enumerate(args):
                if arg.lower() in ("-path", "-filepath", "-literalpath") and index + 1 < len(args):
                    value = args[index + 1]
                    break
            if value is None and plain:
                value = plain[0]
            if value:
                targets.append(value)

    segment = []
    redirect = False
    for token in tokens:
        if token in (";", "&&", "||", "|", "&", "|&", "(", ")"):
            _flush(segment)
            segment = []
            redirect = False
            continue
        if redirect:
            targets.append(token)
            redirect = False
            continue
        if token in (">", ">>", ">|", "&>", "&>>"):
            redirect = True
            if segment and segment[-1].isdigit():
                segment.pop()
            continue
        segment.append(token)
    _flush(segment)
    return [item for item in targets if item and item not in ("/dev/null", "-", "nul", "NUL") and not item.startswith("&")]


def _pomaster_repo_root(cwd):
    from pathlib import Path as _Path
    repo_root = _Path(cwd).resolve()
    while repo_root != repo_root.parent:
        if (repo_root / ".git").exists() or (repo_root / ".trellis").is_dir():
            break
        repo_root = repo_root.parent
    return repo_root


def _pomaster_protected_target(cwd, target):
    try:
        relative = target.resolve().relative_to(_pomaster_repo_root(cwd)).as_posix()
    except Exception:
        return False
    return relative.startswith(_POMASTER_PROTECTED_PREFIXES)


def _pomaster_write_decision(cwd, p, input_data, bash):
    """Deny reason for one write target, or None (allow)."""
    import sys as _sys
    from pathlib import Path as _Path

    # --- existing-truth NO-OP gate (PR-3) ----------------------------------
    # Runs BEFORE the outputs early-allow so an effective SATISFIED report
    # (Mutation Permit=NONE) wins over the allowlist and denies outputs/**.
    reason = _pomaster_existing_truth_gate(cwd, p, input_data)
    if reason:
        return reason
    # --- code-unit scope gate (PR-7b) --------------------------------------
    reason = _pomaster_code_unit_gate(cwd, p, input_data)
    if reason:
        return reason

    # --- path allowlist: only real source code is gated -------------------
    norm = p.as_posix().lower()
    name = p.name.lower()
    parts = [seg.lower() for seg in p.parts]
    in_outputs = "outputs" in parts or "/outputs/" in norm
    if name.endswith((".md", ".markdown", ".jsonl")) and not (bash and in_outputs):
        return None
    if any(seg in (".trellis", ".claude", "docs", "node_modules", ".git", "dist", "build", "__pycache__")
           for seg in parts) or "/.trellis/" in norm:
        return None
    if in_outputs and not bash:
        return None

    repo_root = _pomaster_repo_root(cwd)
    scripts_dir = repo_root / ".trellis" / "scripts"
    if str(scripts_dir) not in _sys.path:
        _sys.path.insert(0, str(scripts_dir))
    try:
        from common.active_task import resolve_active_task  # type: ignore[import-not-found]
    except Exception:
        return None  # not a Trellis project: the gate does not apply
    active = resolve_active_task(_Path(repo_root), input_data, platform=None)
    if not getattr(active, "task_path", None) or getattr(active, "stale", False):
        return None
    task_dir = _Path(repo_root) / active.task_path
    if not task_dir.is_dir():
        return None
    ev = _pomaster_eval_frontend_planner_gate(repo_root, task_dir)
    if not ev.get("frontend") or ev.get("passed"):
        return None
    if in_outputs:
        return (
            "前端写阻断：Bash 直接写 outputs/** 被拒绝（P2 未授权）——请用组件脚本或 Edit/Write 工具 / "
            "Frontend write gate BLOCKED: a Bash command writing outputs/** is denied before P2 "
            "authorization; use the component scripts or the Edit/Write tools. "
            "失败检查 / failed check: " + str(ev.get("failed_check"))
            + ". 原因 / reason: " + str(ev.get("reason"))
        )
    return (
        "前端写阻断：源码写入被拒绝（前端规划员门禁未过）/ "
        "Frontend write gate BLOCKED: source write denied. "
        "失败检查 / failed check: " + str(ev.get("failed_check"))
        + ". 原因 / reason: " + str(ev.get("reason"))
    )


def _pomaster_write_gate_hook_main():
    """PreToolUse on Edit|Write|MultiEdit|Bash: deny writes the governance
    gates refuse (existing-truth NO-OP, code-unit permit, frontend planner/P2).

    Bash commands are parsed for their write targets (P3-10) and judged like
    Edit/Write targets; a Bash write into outputs/** additionally needs P2.
    When a judge errors, targets under outputs/** or a protected source root
    are denied (fail-closed, owner ruling O9); everything else stays
    fail-open so the hook never wedges development.
    """
    import json as _json
    import os as _os
    import sys as _sys
    from pathlib import Path as _Path

    # Force stdout to UTF-8 so the bilingual (Chinese) deny reason never
    # crashes on a non-UTF-8 console (e.g. Windows GBK cp936). The hook's only
    # output is JSON on stdout.
    if _sys.platform.startswith("win"):
        try:
            _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    def _allow():
        print(_json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow"}}))
        _sys.exit(0)

    def _deny(reason):
        print(_json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}, ensure_ascii=False))
        _sys.exit(0)

    try:
        input_data = _json.load(_sys.stdin)
    except Exception:
        _allow()
    try:
        tool_input = input_data.get("tool_input", {}) or {}
        bash = input_data.get("tool_name") == "Bash"
        if bash:
            targets = _pomaster_bash_write_targets(str(tool_input.get("command") or ""))
        else:
            file_path = (
                tool_input.get("file_path")
                or tool_input.get("filePath")
                or tool_input.get("path")
                or ""
            )
            targets = [file_path] if file_path else []
        if not targets:
            _allow()
        cwd = input_data.get("cwd", _os.getcwd())
    except SystemExit:
        raise
    except Exception:
        _allow()
    for raw_target in targets:
        try:
            p = _Path(str(raw_target))
            if not p.is_absolute():
                p = _Path(cwd) / p
            p = p.resolve()
        except Exception:
            continue
        try:
            reason = _pomaster_write_decision(cwd, p, input_data, bash)
        except SystemExit:
            raise
        except Exception as exc:
            reason = None
            if _pomaster_protected_target(cwd, p):
                reason = (
                    "写时判卷器异常，受保护目标 fail-closed / write-time judge error, protected "
                    "target refused (fail-closed): " + type(exc).__name__ + ": " + str(exc)
                )
        if reason:
            _deny(reason)
    _allow()


if __name__ == "__main__":
    _pomaster_write_gate_hook_main()
'''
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
    """Replace the FIRST spec-enforcement marker block with *replacement*.

    Cuts the EXACT line range from the line holding the opening marker through
    the line holding the closing marker - no blank-line guessing. Two subtleties
    that previously broke byte-stability across repeated ``--confirm`` runs:

    1. Cutting at ``MARKER_START`` instead of the line start preserved the
       indentation of an anchor the block was inserted in front of (e.g.
       ``call_block + "    " + anchor``), so that anchor drifted right by one
       indent level per install.
    2. Guessing whether to also swallow a following blank line is unreliable,
       because some insert paths append a separator and others do not. Instead
       the insert paths embed their own separator inside the wrapped body, so a
       plain exact-range delete round-trips cleanly.
    """
    start = text.index(MARKER_START)
    line_start = text.rfind("\n", 0, start) + 1
    # Only absorb the marker's leading whitespace; anything else on that line is
    # real code and must be preserved.
    if text[line_start:start].strip():
        line_start = start
    end = text.index(MARKER_END, start) + len(MARKER_END)
    line_end = text.find("\n", end)
    if line_end == -1:
        return text[:line_start] + replacement.rstrip()
    tail = text[line_end + 1 :]
    # _wrap_block emits a blank separator line INSIDE the block's range, so a
    # single following blank line belongs to the block and is reclaimed here.
    if tail.startswith("\n"):
        tail = tail[1:]
    body = replacement.rstrip()
    if not body:
        return text[:line_start] + tail
    return text[:line_start] + body + "\n\n" + tail


def _wrap_block(body: str) -> str:
    """Wrap *body* in the spec-enforcement marker pair.

    Callers that insert this in front of existing code want a blank-line
    separator after it. That separator is emitted HERE, inside the wrapped
    block's line range, so ``_replace_marker_block`` reclaims it with a plain
    exact-range delete and repeated installs stay byte-identical.
    """
    return f"{MARKER_START}\n{body.rstrip()}\n{MARKER_END}\n\n"


def _has_named_marker(text: str, start: str, end: str) -> bool:
    return start in text and end in text


def _replace_named_marker_block(text: str, start: str, end: str, replacement: str) -> str:
    """Replace the block between the FIRST *start*/*end* marker pair.

    Mirrors ``_replace_marker_block`` but for arbitrary marker pairs (used for
    the planner-gate call-site markers, which are distinct from the
    spec-enforcement markers so neither cleaning loop touches the other).
    Operates on whole lines so an indented call site (e.g. inside ``cmd_start``)
    is replaced without double-indenting the replacement on re-run. An empty
    *replacement* deletes the block (see ``_replace_marker_block``); prefer
    ``_remove_named_marker_block`` for that intent.
    """
    s = text.index(start)
    line_start = text.rfind("\n", 0, s) + 1
    e = text.index(end, s) + len(end)
    line_end = text.find("\n", e)
    if line_end == -1:
        line_end = len(text)
    tail = text[line_end + 1 :]
    body = replacement.rstrip("\n")
    if not body:
        return text[:line_start] + tail
    return text[:line_start] + body + "\n" + tail


def _remove_named_marker_block(text: str, start: str, end: str) -> str:
    """Delete the FIRST *start*/*end* marker block, leaving no blank-line residue.

    ``_replace_named_marker_block(..., "")`` would leave an extra newline behind
    (it always re-emits a line terminator), which makes a re-install non
    byte-identical. This removes the whole line range - plus the single blank-line
    separator the insert path may have added after it - so relocating a block
    across installs stays idempotent.
    """
    s = text.index(start)
    line_start = text.rfind("\n", 0, s) + 1
    e = text.index(end, s) + len(end)
    line_end = text.find("\n", e)
    if line_end == -1:
        return text[:line_start]
    tail = text[line_end + 1 :]
    if tail.startswith("\n"):
        tail = tail[1:]
    return text[:line_start] + tail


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
    new_lines = lines[:insert_idx] + [definition_block] + lines[insert_idx:]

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
    # The append fallbacks below normalize the trailing newline first: plain
    # ``cleaned + "\n" + block`` would add one newline per install that block
    # removal never reclaims, so repeated --confirm runs were not byte-stable.
    if "def main(" in cleaned:
        cleaned = cleaned.replace("def main(", cmd_block + "def main(", 1)
    else:
        cleaned = cleaned.rstrip("\n") + "\n\n" + cmd_block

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
            cleaned = cleaned.rstrip("\n") + "\n\n" + subparser_block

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

    # Inject the planner-gate CALL at the top of cmd_start, before the
    # ``active = set_active_task(...)`` line (i.e. BEFORE the planning ->
    # in_progress flip).  Uses the planner-gate marker pair so re-runs
    # replace the call block instead of duplicating it.  If cmd_start or the
    # anchor is absent (e.g. a minimal test fixture), skip the call injection
    # non-fatally - the gate helper definitions are still installed.
    call_block = TASK_PY_PLANNER_GATE_CALL.rstrip("\n")
    cs_idx = cleaned.find("def cmd_start(")
    if cs_idx != -1:
        region_end = len(cleaned)
        for region_marker in ("\ndef main(", "\ndef cmd_", "\ndef show_usage"):
            mi = cleaned.find(region_marker, cs_idx + 1)
            if mi != -1 and mi < region_end:
                region_end = mi
        region = cleaned[cs_idx:region_end]
        if _has_named_marker(region, PLANNER_GATE_MARKER_START, PLANNER_GATE_MARKER_END):
            region = _replace_named_marker_block(
                region, PLANNER_GATE_MARKER_START, PLANNER_GATE_MARKER_END, call_block
            )
        else:
            call_anchor = "    active = set_active_task(task_dir, repo_root)"
            if call_anchor in region:
                region = region.replace(call_anchor, call_block + "\n" + call_anchor, 1)
        cleaned = cleaned[:cs_idx] + region + cleaned[region_end:]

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


def plan_subagent_hook_patch(project_root: Path) -> dict:
    """Return the planned patch summary for the subagent PreToolUse hook.

    Patches ``.claude/hooks/inject-subagent-context.py`` (a NEW target file
    type - not marker-delimited before this install). Two injections:

    1. A helper-definition block (``SUBAGENT_HOOK_INJECTION``) wrapped in the
       spec-enforcement marker pair, inserted before ``def main(``. Contains
       the shared planner-gate eval helpers + the
       ``_pomaster_subagent_frontend_gate`` adapter.
    2. A call-site block (``SUBAGENT_PLANNER_GATE_CALL``) wrapped in the
       planner-gate marker pair, inserted in ``main()`` before
       ``repo_root = find_repo_root(cwd)``. It must precede that line because
       Trellis's ``find_repo_root`` only accepts a ``.git`` directory, so in a
       non-git Trellis project ``main()`` would exit before the gate ran. The
       injected block resolves its own root via ``_pomaster_hook_project_root``
       (``.git`` OR ``.trellis``) and fails open when neither is found.

    Both are idempotent: re-runs replace the marker blocks. An older install may
    have the call block at the previous post-bail-out anchor, so the block is
    stripped and re-inserted at the current anchor rather than replaced in place.
    Symlinks are refused; a missing file is skipped (non-fatal) so the installer
    still patches the other targets.
    """
    hook_path = project_root / TARGETS["subagent_hook"]
    if not hook_path.is_file():
        return {"path": str(hook_path), "action": "skip", "reason": "subagent hook missing"}
    _refuse_symlink(hook_path)
    text = hook_path.read_text(encoding="utf-8")
    def_block = _wrap_block(SUBAGENT_HOOK_INJECTION)

    if _has_marker(text):
        text_wo = _replace_marker_block(text, "")
        while _has_marker(text_wo):
            text_wo = _replace_marker_block(text_wo, "")
    else:
        text_wo = text

    lines = text_wo.splitlines(keepends=True)
    insert_idx = None
    for idx, line in enumerate(lines):
        if line.startswith("def main("):
            insert_idx = idx
            break
    if insert_idx is None:
        insert_idx = len(lines)
    new_lines = lines[:insert_idx] + [def_block] + lines[insert_idx:]
    joined = "".join(new_lines)

    # Inject the planner-gate call into main().
    #
    # The block must sit BEFORE Trellis's ``repo_root = find_repo_root(cwd)``
    # bail-out: that helper only accepts ``.git``, so in a non-git Trellis
    # project main() returns before the gate would ever run. An existing block
    # from an older install may still be at the old (post-bail-out) position, so
    # always strip it first and re-insert at the current anchor rather than
    # replacing it in place.
    call_block = SUBAGENT_PLANNER_GATE_CALL.rstrip("\n")
    if _has_named_marker(joined, PLANNER_GATE_MARKER_START, PLANNER_GATE_MARKER_END):
        joined = _remove_named_marker_block(
            joined, PLANNER_GATE_MARKER_START, PLANNER_GATE_MARKER_END
        )
    call_anchor = "    repo_root = find_repo_root(cwd)"
    legacy_anchor = "    task_dir = get_current_task(repo_root, input_data)"
    if call_anchor in joined:
        joined = joined.replace(call_anchor, call_block + "\n" + call_anchor, 1)
    elif legacy_anchor in joined:
        # Fallback for a hook shape without the find_repo_root line.
        joined = joined.replace(legacy_anchor, call_block + "\n" + legacy_anchor, 1)

    return {
        "path": str(hook_path),
        "action": "update" if _has_marker(text) else "insert",
        "new_text": joined,
        "current_bytes": len(text),
        "new_bytes": len(joined),
    }


def plan_write_gate_hook_patch(project_root: Path) -> dict:
    """Plan creating/updating ``.claude/hooks/frontend-write-gate.py``.

    A NEW self-contained hook file (PreToolUse on ``Edit|Write|MultiEdit``).
    Idempotent: the whole file is regenerated from ``WRITE_GATE_HOOK_INJECTION``
    on every run, so re-installs are byte-identical (action ``update`` only
    when content actually differs, else ``insert``/``noop``).
    """
    hook_path = project_root / TARGETS["write_gate_hook"]
    if hook_path.exists():
        _refuse_symlink(hook_path)
    body = WRITE_GATE_HOOK_INJECTION
    if hook_path.is_file():
        current = hook_path.read_text(encoding="utf-8")
        if current == body:
            return {
                "path": str(hook_path),
                "action": "noop",
                "new_text": current,
                "current_bytes": len(current),
                "new_bytes": len(current),
            }
        return {
            "path": str(hook_path),
            "action": "update",
            "new_text": body,
            "current_bytes": len(current),
            "new_bytes": len(body),
        }
    return {
        "path": str(hook_path),
        "action": "insert",
        "new_text": body,
        "current_bytes": 0,
        "new_bytes": len(body),
    }


WRITE_GATE_MATCHER = "Edit|Write|MultiEdit|Bash"


def _write_gate_settings_entry() -> dict:
    return {
        "matcher": WRITE_GATE_MATCHER,
        "hooks": [
            {
                "type": "command",
                "command": "python .claude/hooks/frontend-write-gate.py",
                "timeout": 30,
            }
        ],
    }


def plan_settings_patch(project_root: Path) -> dict:
    """Plan registering the ``Edit|Write|MultiEdit|Bash`` PreToolUse matcher in
    ``.claude/settings.json`` pointing at the write-gate hook.

    P3-10 (PM-GATE-05): a missing settings.json is created with the
    registration (an unregistered gate is no gate), and an existing
    registration whose matcher lacks ``Bash`` is upgraded.

    This is the installer's FIRST settings.json patch (prior targets were
    hook/task.py files only). Idempotent: an existing PreToolUse entry whose
    command references ``frontend-write-gate.py`` is left untouched; otherwise
    a new matcher entry is appended. Fails closed (returns action ``error``)
    when settings.json is missing or unparseable so a silent no-registration
    cannot mask a broken install.
    """
    settings_path = project_root / TARGETS["settings"]
    if not settings_path.is_file():
        new_text = json.dumps({"hooks": {"PreToolUse": [_write_gate_settings_entry()]}},
                              ensure_ascii=False, indent=2) + "\n"
        return {
            "path": str(settings_path),
            "action": "create",
            "registration": "missing",
            "reason": "settings.json missing; creating it with the write-gate registration",
            "new_text": new_text,
            "current_bytes": 0,
            "new_bytes": len(new_text),
        }
    _refuse_symlink(settings_path)
    raw = settings_path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {
            "path": str(settings_path),
            "action": "error",
            "reason": "settings.json is not parseable JSON (refusing to rewrite)",
        }
    if not isinstance(data, dict):
        return {
            "path": str(settings_path),
            "action": "error",
            "reason": "settings.json root is not an object",
        }

    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        return {
            "path": str(settings_path),
            "action": "error",
            "reason": "settings.json hooks is not an object",
        }
    pre = hooks.setdefault("PreToolUse", [])
    if not isinstance(pre, list):
        return {
            "path": str(settings_path),
            "action": "error",
            "reason": "settings.json hooks.PreToolUse is not a list",
        }

    # Idempotency: already registered if any hook command references the file;
    # a registration whose matcher lacks Bash is upgraded in place.
    registered = None
    for entry in pre:
        if not isinstance(entry, dict):
            continue
        for h in entry.get("hooks", []) or []:
            if isinstance(h, dict) and "frontend-write-gate.py" in str(h.get("command", "")):
                registered = entry
                break
        if registered is not None:
            break

    if registered is not None:
        tools = [item for item in str(registered.get("matcher", "")).split("|") if item]
        missing_tools = [tool for tool in WRITE_GATE_MATCHER.split("|") if tool not in tools]
        if not missing_tools:
            return {
                "path": str(settings_path),
                "action": "noop",
                "new_text": raw,
                "current_bytes": len(raw),
                "new_bytes": len(raw),
            }
        registered["matcher"] = "|".join(tools + missing_tools)
        new_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        return {
            "path": str(settings_path),
            "action": "update",
            "registration": "outdated",
            "reason": "write-gate matcher lacks " + ", ".join(missing_tools),
            "new_text": new_text,
            "current_bytes": len(raw),
            "new_bytes": len(new_text),
        }

    pre.append(_write_gate_settings_entry())
    new_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    return {
        "path": str(settings_path),
        "action": "update",
        "registration": "missing",
        "new_text": new_text,
        "current_bytes": len(raw),
        "new_bytes": len(new_text),
    }


def verify_installed(project_root: Path, plans: list[dict] | None = None) -> dict:
    """Read-only comparison of every consumer runtime target to current source.

    The planner functions compute the exact bytes a confirmed install would
    produce.  Verification compares those bytes without creating backups,
    hooks, settings entries, or any other file.  A skipped/malformed target is
    drift because the enforcement chain is incomplete.
    """
    if plans is None:
        plans = [
            plan_hook_patch(project_root),
            plan_task_py_patch(project_root),
            plan_subagent_hook_patch(project_root),
            plan_write_gate_hook_patch(project_root),
            plan_settings_patch(project_root),
        ]
    targets = []
    ok = True
    for plan in plans:
        target = Path(plan["path"])
        action = str(plan.get("action", "error"))
        entry: dict[str, object] = {
            "path": str(target),
            "planned_action": action,
        }
        expected_text = plan.get("new_text")
        if plan.get("registration") in ("missing", "outdated"):
            # P3-10: the write gate is installed but not (fully) registered.
            ok = False
            entry["status"] = "unregistered"
            entry["reason"] = str(plan.get("reason") or "write-gate PreToolUse registration " + str(plan["registration"]))
            targets.append(entry)
            continue
        if action in ("skip", "error") or not isinstance(expected_text, str):
            ok = False
            entry["status"] = "missing" if action == "skip" else "invalid"
            entry["reason"] = str(plan.get("reason", "expected bytes unavailable"))
            targets.append(entry)
            continue
        expected = expected_text.encode("utf-8")
        try:
            # ``_atomic_write`` uses Path.write_text, whose newline translation
            # follows the host platform. Compare decoded logical text so a
            # confirmed Windows CRLF install is not falsely reported as drift.
            current = target.read_text(encoding="utf-8").encode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            ok = False
            entry["status"] = "missing"
            entry["reason"] = str(exc)
            entry["expected_sha256"] = hashlib.sha256(expected).hexdigest()
            targets.append(entry)
            continue
        entry["expected_sha256"] = hashlib.sha256(expected).hexdigest()
        entry["current_sha256"] = hashlib.sha256(current).hexdigest()
        entry["status"] = "current" if current == expected else "drift"
        if current != expected:
            ok = False
        targets.append(entry)
    return {
        "ok": ok,
        "status": "current" if ok else "drift",
        "project_root": str(project_root),
        "targets": targets,
    }


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(prog="install_spec_enforcement", description=__doc__)
    parser.add_argument("--project-root", required=True, help="Consumer project root")
    parser.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    parser.add_argument("--confirm", action="store_true", help="Actually write patches")
    parser.add_argument(
        "--verify-installed",
        action="store_true",
        help="Read-only exact-byte drift check for every installed runtime target",
    )
    args = parser.parse_args()

    if sum(bool(value) for value in (args.dry_run, args.confirm, args.verify_installed)) > 1:
        parser.error("--dry-run, --confirm and --verify-installed are mutually exclusive")
    write = args.confirm and not args.dry_run

    root = _find_project_root(args.project_root)
    plans = [
        plan_hook_patch(root),
        plan_task_py_patch(root),
        plan_subagent_hook_patch(root),
        plan_write_gate_hook_patch(root),
        plan_settings_patch(root),
    ]

    if args.verify_installed:
        verification = verify_installed(root, plans)
        print(json.dumps(verification, ensure_ascii=False, indent=2))
        return 0 if verification["ok"] else 1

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

    rc = 0
    for plan in plans:
        action = plan.get("action")
        if action in ("skip", "noop"):
            continue
        if action == "error":
            # Fail closed on a broken target (e.g. unparseable settings.json)
            # rather than silently leaving the write gate unregistered.
            print(
                f"[install_spec_enforcement] ERROR {plan['path']}: {plan.get('reason')}",
                file=sys.stderr,
            )
            rc = 1
            continue
        target = Path(plan["path"])
        _atomic_write(target, plan["new_text"])
        print(f"[install_spec_enforcement] wrote {target}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
