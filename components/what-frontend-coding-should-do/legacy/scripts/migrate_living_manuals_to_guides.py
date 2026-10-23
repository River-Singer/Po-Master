#!/usr/bin/env python3
"""Migrate legacy living manuals from outputs/ into .trellis/spec/guides/<lane>/.

Stage 1 (structure v6: Living-manual promotion into spec/guides).

The command is a no-write preview unless --confirm is supplied. It never
manually rewrites a manual's bytes — the byte-level rewrite is delegated to
the owning component's compiler (compile_frontend_anatomy.py /
compile_frontend_preimplementation.py / compile_bp_blueprint.py) so that the
required stage-1 YAML frontmatter, Source-Digest, and Body-SHA256 all stay
byte-identical to a fresh --check compile.

This script only:
  - detects the three legacy manual paths;
  - verifies each legacy file's POMASTER-GENERATED marker and Source-Digest;
  - checks the new .trellis/spec/guides/<lane>/ target for byte-consistency;
  - deletes the legacy copy when the new target already matches;
  - refreshes .pomaster/output-roots.yaml overrides so the new guides paths
    become active_roots and forbidden_roots is narrowed off of the blanket
    .trellis/spec entry.

Rejects symlinks/junctions the same way output_path_policy.py does.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[4] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
_UPSTREAM_SCRIPTS = SCRIPT_DIR.parents[1] / "scripts"
if str(_UPSTREAM_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_UPSTREAM_SCRIPTS))


OUTPUT_ROOTS_CONFIG_PATH = ".pomaster/output-roots.yaml"


LEGACY_MANUALS: tuple[dict[str, str], ...] = (
    {
        "manual_id": "guide:frontend:anatomy",
        "legacy_path": "outputs/FRONTEND-ANATOMY.md",
        "new_path": ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
        "marker_prefix": "<!-- POMASTER-GENERATED: FRONTEND-ANATOMY-V3;",
        "compiler_hint": (
            "python pomaster/components/what-frontend-coding-should-do/scripts/"
            "compile_frontend_anatomy.py --project-root <ROOT> --apply "
            "--receipt-output outputs/frontend/20_verified/lane-receipts/anatomy/<TASK_ID>.yaml"
        ),
    },
    {
        "manual_id": "guide:frontend:brief",
        "legacy_path": "outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md",
        "new_path": ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md",
        "marker_prefix": "<!-- POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3",
        "compiler_hint": (
            "python pomaster/components/what-frontend-coding-should-do/scripts/"
            "compile_frontend_preimplementation.py --project-root <ROOT> "
            "[--task-id ... --review-range ...] --confirm"
        ),
    },
    {
        "manual_id": "guide:product:blueprint",
        "legacy_path": "outputs/bp/BP-BLUEPRINT.md",
        "new_path": ".trellis/spec/guides/product/BP-BLUEPRINT.md",
        "marker_prefix": "<!-- POMASTER-GENERATED: BP-BLUEPRINT-V1;",
        "compiler_hint": (
            "python pomaster/components/what-bp-should-do/original/scripts/"
            "compile_bp_blueprint.py --project-root <ROOT> --confirm "
            "# or the equivalent bp_contract.py entry point"
        ),
    },
)


EXPECTED_ACTIVE_ADDITIONS: tuple[str, ...] = (
    ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
    ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md",
    ".trellis/spec/guides/product/BP-BLUEPRINT.md",
)

EXPECTED_FORBIDDEN_NARROWED: tuple[str, ...] = (
    ".trellis/spec/frontend",
    ".trellis/spec/backend",
    ".trellis/spec/pomaster",
    ".trellis/spec/guides/product",
    ".trellis/spec/guides/backend",
    ".trellis/spec/guides/pomaster",
    ".trellis/spec/guides/index.md",
    ".trellis/spec/guides/code-reuse-thinking-guide.md",
    ".trellis/spec/guides/cross-layer-thinking-guide.md",
    ".trellis/spec/guides/de-versioning-policy.md",
    ".trellis/spec/guides/GUIDES-GOVERNANCE.md",
)

# Blanket forbidden entries that stage 1 replaces with the narrowed list above.
BLANKET_FORBIDDEN_TOKENS: tuple[str, ...] = (
    ".trellis/spec",
    ".trellis/spec/**",
    ".trellis/spec/",
)


class MigrationError(ValueError):
    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def _is_link_or_junction(path: Path) -> bool:
    """Return true for both POSIX/Windows symlinks and Windows junctions."""

    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _reject_link(path: Path, label: str) -> None:
    if _is_link_or_junction(path):
        raise MigrationError(f"迁移拒绝 symlink/junction：{label} -> {path.as_posix()}")


def _load_yaml_text(text: str) -> Any:
    """Parse YAML using PyYAML when available, else fall back to strict JSON."""

    try:
        import yaml  # type: ignore
    except ImportError:
        return json.loads(text)
    return yaml.safe_load(text)


def _dump_yaml(value: Any) -> str:
    try:
        import yaml  # type: ignore
    except ImportError:
        # JSON is a strict YAML subset; keys stay quoted but the file remains parseable.
        return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return yaml.safe_dump(value, sort_keys=True, allow_unicode=True, default_flow_style=False)


def _extract_source_digest(text: str) -> str | None:
    """Return the value on a 'Source-Digest:' line, or None if not present.

    Frontmatter is skipped if present (opens with '---\\n').
    """

    body = text
    if body.startswith("---\n"):
        end = body.find("\n---\n", 4)
        if end != -1:
            body = body[end + len("\n---\n") :]
    match = re.search(r"^Source-Digest:\s*([0-9a-fA-F]+)\s*$", body, re.MULTILINE)
    if not match:
        return None
    return match.group(1).lower()


def _matches_marker(text: str, marker_prefix: str) -> bool:
    """Check whether the legacy body carries the expected generated marker."""

    body = text
    if body.startswith("---\n"):
        end = body.find("\n---\n", 4)
        if end != -1:
            body = body[end + len("\n---\n") :]
    # The marker must appear near the top of the body (first 10 lines is plenty).
    head = "\n".join(body.splitlines()[:10])
    return marker_prefix in head


def _safe_read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise MigrationError(f"无法读取文件：{path}: {exc}") from exc


def _classify_manual(project_root: Path, spec: dict[str, str]) -> dict[str, Any]:
    """Return the plan entry for a single legacy manual without mutating anything."""

    legacy_rel = spec["legacy_path"]
    new_rel = spec["new_path"]
    legacy_path = project_root / PurePosixPath(legacy_rel)
    new_path = project_root / PurePosixPath(new_rel)

    entry: dict[str, Any] = {
        "manual_id": spec["manual_id"],
        "legacy_path": legacy_rel,
        "new_path": new_rel,
        "action": "NO_LEGACY_FOUND",
        "detail": "",
    }

    if not legacy_path.exists():
        entry["detail"] = "legacy file not present; nothing to migrate for this manual"
        return entry

    _reject_link(legacy_path, legacy_rel)
    if new_path.exists():
        _reject_link(new_path, new_rel)

    legacy_text = _safe_read_text(legacy_path)

    if legacy_text.startswith("---\n"):
        entry["action"] = "STALE_NEW_FORMAT"
        entry["detail"] = (
            "legacy path holds a stage-1 frontmatter document; it should live under "
            f"{new_rel}. Manually inspect and remove the stale legacy copy."
        )
        return entry

    if not _matches_marker(legacy_text, spec["marker_prefix"]):
        entry["action"] = "UNRECOGNIZED_FORMAT"
        entry["detail"] = (
            f"legacy file at {legacy_rel} does not carry expected marker "
            f"{spec['marker_prefix']!r}; manual inspection required before migration"
        )
        return entry

    legacy_digest = _extract_source_digest(legacy_text)

    if not new_path.exists():
        entry["action"] = "MOVE_AND_RECOMPILE"
        entry["detail"] = (
            f"legacy manual detected under migration_roots. To complete migration, run the "
            f"compile command once with your actual review-range/task args: "
            f"{spec['compiler_hint']}. Do NOT manually copy the legacy file to {new_rel} — "
            f"the compiler will emit the required frontmatter and Source-Digest."
        )
        entry["compiler_hint"] = spec["compiler_hint"]
        entry["legacy_source_digest"] = legacy_digest
        return entry

    new_text = _safe_read_text(new_path)
    new_digest = _extract_source_digest(new_text)

    if legacy_digest is not None and new_digest is not None and legacy_digest == new_digest:
        entry["action"] = "DELETE_LEGACY_ONLY"
        entry["detail"] = (
            f"new target {new_rel} matches legacy Source-Digest; legacy copy is safe to delete"
        )
        entry["legacy_source_digest"] = legacy_digest
        entry["new_source_digest"] = new_digest
        return entry

    entry["action"] = "MIGRATION_REQUIRED_BLOCKED"
    entry["detail"] = (
        f"new target {new_rel} exists but Source-Digest differs from legacy copy "
        f"(legacy={legacy_digest!r} vs new={new_digest!r}). Run pomaster prepare/maintain "
        f"in the consumer project so the new target is refreshed, then re-run this migration."
    )
    entry["legacy_source_digest"] = legacy_digest
    entry["new_source_digest"] = new_digest
    entry["compiler_hint"] = spec["compiler_hint"]
    return entry


def _classify_override(project_root: Path) -> dict[str, Any]:
    """Inspect .pomaster/output-roots.yaml and decide whether it needs patching."""

    override_rel = OUTPUT_ROOTS_CONFIG_PATH
    override_path = project_root / PurePosixPath(override_rel)

    entry: dict[str, Any] = {
        "override_path": override_rel,
        "action": "NO_OVERRIDE_FILE",
        "detail": "",
    }

    if not override_path.exists():
        entry["detail"] = (
            f"{override_rel} not present; project relies on policy module defaults which "
            f"already include the new guide paths"
        )
        return entry

    _reject_link(override_path, override_rel)

    text = _safe_read_text(override_path)
    try:
        raw = _load_yaml_text(text)
    except Exception as exc:  # noqa: BLE001
        raise MigrationError(f"无法解析 {override_rel}: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise MigrationError(f"{override_rel} must be a YAML mapping at root")

    active = list(raw.get("active_roots") or [])
    forbidden = list(raw.get("forbidden_roots") or [])
    active_str = [str(item) for item in active]
    forbidden_str = [str(item) for item in forbidden]

    missing_active = [p for p in EXPECTED_ACTIVE_ADDITIONS if p not in active_str]
    blanket_present = [p for p in forbidden_str if p in BLANKET_FORBIDDEN_TOKENS]
    missing_forbidden = [p for p in EXPECTED_FORBIDDEN_NARROWED if p not in forbidden_str]

    if not missing_active and not blanket_present and not missing_forbidden:
        entry["action"] = "OVERRIDE_ALREADY_CURRENT"
        entry["detail"] = (
            f"{override_rel} already lists all three new guide paths in active_roots and "
            f"carries the narrowed forbidden_roots (no blanket .trellis/spec entry)"
        )
        return entry

    # Compute the patched document while preserving other top-level keys.
    patched = dict(raw)
    new_active = list(active_str)
    for path in EXPECTED_ACTIVE_ADDITIONS:
        if path not in new_active:
            new_active.append(path)
    new_forbidden = [p for p in forbidden_str if p not in BLANKET_FORBIDDEN_TOKENS]
    for path in EXPECTED_FORBIDDEN_NARROWED:
        if path not in new_forbidden:
            new_forbidden.append(path)
    patched["active_roots"] = new_active
    patched["forbidden_roots"] = new_forbidden

    entry["action"] = "OVERRIDE_NEEDS_REFRESH"
    entry["missing_active_roots"] = missing_active
    entry["blanket_forbidden_present"] = blanket_present
    entry["missing_forbidden_roots"] = missing_forbidden
    entry["patched_document"] = patched
    entry["detail"] = (
        f"{override_rel} must be refreshed: add missing active_roots "
        f"{missing_active!r}; drop blanket entries {blanket_present!r}; add narrowed "
        f"forbidden entries {missing_forbidden!r}"
    )
    return entry


def plan_migration(project_root: Path) -> dict[str, Any]:
    """Compute per-manual and per-override actions without side effects."""

    root = project_root.resolve()
    _reject_link(root, root.as_posix())

    manuals = [_classify_manual(root, spec) for spec in LEGACY_MANUALS]
    override = _classify_override(root)

    blocking_actions = {"MIGRATION_REQUIRED_BLOCKED", "STALE_NEW_FORMAT", "UNRECOGNIZED_FORMAT"}
    errors = [entry for entry in manuals if entry["action"] in blocking_actions]

    return {
        "project_root": root.as_posix(),
        "manuals": manuals,
        "override": override,
        "blocking_errors": errors,
    }


def _refresh_override(project_root: Path, plan: dict[str, Any], *, confirm: bool) -> None:
    """Apply active_roots/forbidden_roots patches to .pomaster/output-roots.yaml."""

    override = plan["override"]
    if override["action"] != "OVERRIDE_NEEDS_REFRESH":
        return
    if not confirm:
        return
    override_path = project_root / PurePosixPath(OUTPUT_ROOTS_CONFIG_PATH)
    override_path.parent.mkdir(parents=True, exist_ok=True)
    override_path.write_text(_dump_yaml(override["patched_document"]), encoding="utf-8")


def _delete_legacy(project_root: Path, plan: dict[str, Any], *, confirm: bool) -> None:
    """Delete legacy manuals whose action is DELETE_LEGACY_ONLY."""

    if not confirm:
        return
    for entry in plan["manuals"]:
        if entry["action"] != "DELETE_LEGACY_ONLY":
            continue
        target = project_root / PurePosixPath(entry["legacy_path"])
        if target.exists():
            _reject_link(target, entry["legacy_path"])
            target.unlink()


def _emit_report(plan: dict[str, Any], *, json_output: bool, confirmed: bool) -> int:
    """Write the plan/execution report to stdout. Return process exit code."""

    exit_code = 1 if plan["blocking_errors"] else 0
    payload = {
        "ok": exit_code == 0,
        "confirmed": confirmed,
        "project_root": plan["project_root"],
        "manuals": plan["manuals"],
        "override": {k: v for k, v in plan["override"].items() if k != "patched_document"},
        "blocking_errors": [entry["manual_id"] for entry in plan["blocking_errors"]],
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return exit_code
    print(f"project_root: {payload['project_root']}")
    print(f"confirmed: {payload['confirmed']}  ok: {payload['ok']}")
    print("")
    print("Legacy manuals:")
    for entry in plan["manuals"]:
        print(f"  - {entry['manual_id']} [{entry['action']}]")
        print(f"      legacy: {entry['legacy_path']}")
        print(f"      new:    {entry['new_path']}")
        if entry.get("detail"):
            print(f"      note:   {entry['detail']}")
    print("")
    print("Override:")
    override = plan["override"]
    print(f"  - {override['override_path']} [{override['action']}]")
    if override.get("detail"):
        print(f"      note: {override['detail']}")
    if plan["blocking_errors"]:
        print("")
        print("Blocked:", ", ".join(entry["manual_id"] for entry in plan["blocking_errors"]))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Apply DELETE_LEGACY_ONLY and OVERRIDE_NEEDS_REFRESH; without this flag the run is a dry-run.",
    )
    parser.add_argument("--json", action="store_true", help="Emit the plan/report as JSON.")
    args = parser.parse_args(argv)

    try:
        plan = plan_migration(args.project_root)
        if args.confirm and not plan["blocking_errors"]:
            _delete_legacy(args.project_root.resolve(), plan, confirm=True)
            _refresh_override(args.project_root.resolve(), plan, confirm=True)
        return _emit_report(plan, json_output=args.json, confirmed=args.confirm)
    except MigrationError as exc:
        payload = {"ok": False, "confirmed": args.confirm, "errors": exc.errors}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("Migration error:")
            for err in exc.errors:
                print(f"  - {err}")
        return 1
    except OSError as exc:
        payload = {"ok": False, "confirmed": args.confirm, "errors": [str(exc)]}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"OS error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
