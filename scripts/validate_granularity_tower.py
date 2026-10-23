#!/usr/bin/env python3
"""Fail-closed validator for the seven-level granularity tower (PRD §1.5).

The tower (``pomaster/references/granularity-tower.yaml``) is the single
definition of the L0..L6 granularity model. This validator keeps it honest
(all read-only, fail-closed):

- structure: exactly seven levels L0..L6 in order, no duplicates / gaps /
  unknown levels; unknown top-level or per-level keys are errors;
- content: every level carries a non-empty ``name`` (unique), ``object`` and
  ``governance_points``; ``status`` inside {existing, partial, reserved};
- carrier reality check: every non-reserved level must reference at least one
  in-package carrier ({path, role}); each ``path`` is a safe POSIX relative
  path that MUST exist as a file under the package root - this is what stops
  the tower from drifting into decoration;
- reserved discipline: a level with status ``reserved`` MUST declare an EMPTY
  carrier list and vice versa; no level may cite a not-yet-existing registry
  as if it were real.

Output is JSON ``{"ok": bool, "errors": [...]}``; exit code 0 = ok, 1 = failed.
``--check`` is an explicit alias for the default behaviour (validation is the
only mode; this script never writes).
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
DEFAULT_TOWER = PACKAGE_ROOT / "references" / "granularity-tower.yaml"

LEVEL_IDS = ("L0", "L1", "L2", "L3", "L4", "L5", "L6")
VALID_STATUSES = ("existing", "partial", "reserved")
TOWER_TOP_KEYS = frozenset({"document_type", "schema_version", "description", "levels"})
LEVEL_ALLOWED_KEYS = frozenset(
    {"level", "name", "object", "governance_points", "carrier", "status",
     "carrier_note", "partial_note", "reserved_note", "prd_note"}
)
CARRIER_ALLOWED_KEYS = frozenset({"path", "role"})


def _load_yaml(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        return None, f"cannot load tower {path}: {exc}"
    if not isinstance(data, dict):
        return None, f"tower {path} is not a YAML mapping"
    return data, None


def _non_empty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_package_relative(raw: Any) -> str | None:
    """Return the package-relative POSIX path when well-formed, else None."""
    if not _non_empty(raw):
        return None
    text = str(raw).replace("\\", "/")
    pure = PurePosixPath(text)
    if pure.is_absolute() or text.startswith("/"):
        return None
    parts = pure.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        return None
    if any(":" in part for part in parts):  # windows drive letters etc.
        return None
    return "/".join(parts)


def _check_carriers(
    where: str,
    level: dict[str, Any],
    package_root: Path,
    errors: list[str],
) -> None:
    status = level.get("status")
    carriers = level.get("carrier")

    if carriers is None:
        errors.append(f"{where}: carrier is required (use an empty list [] only for reserved levels)")
        return
    if not isinstance(carriers, list):
        errors.append(f"{where}: carrier must be a list of {{path, role}} mappings")
        return

    if status == "reserved":
        if carriers:
            errors.append(
                f"{where}: reserved levels must keep carrier EMPTY (a reserved level "
                "must not cite registries that do not exist yet)"
            )
            return
        if not _non_empty(level.get("reserved_note")):
            errors.append(f"{where}: reserved level requires a non-empty reserved_note naming its PR / planned path")
        return

    if not carriers:
        errors.append(
            f"{where}: non-reserved levels must reference at least one real carrier "
            "(empty carrier is allowed only on reserved levels)"
        )

    seen_paths: set[str] = set()
    for position, entry in enumerate(carriers):
        carrier_where = f"{where}.carrier[{position}]"
        if not isinstance(entry, dict):
            errors.append(f"{carrier_where} must be a mapping with path + role")
            continue
        for key in entry:
            if key not in CARRIER_ALLOWED_KEYS:
                errors.append(f"{carrier_where} has unknown key: {key}")
        relative = _safe_package_relative(entry.get("path"))
        if relative is None:
            errors.append(
                f"{carrier_where}.path must be a safe POSIX package-relative string "
                f"(no absolute/drive/.. segments), got {entry.get('path')!r}"
            )
            continue
        if not _non_empty(entry.get("role")):
            errors.append(f"{carrier_where} ({relative}): role must be non-empty")
        target = package_root.joinpath(*PurePosixPath(relative).parts)
        # Reality check: the cited carrier MUST exist as a file in the package.
        if target.is_symlink() or not target.is_file():
            errors.append(
                f"{carrier_where}: carrier does not exist in the package: {relative} "
                "(the tower must stay anchored to reality; update the tower when carriers move)"
            )
        if relative in seen_paths:
            errors.append(f"{where}: duplicate carrier path: {relative}")
        seen_paths.add(relative)


def validate_granularity_tower(
    tower_path: Path | str = DEFAULT_TOWER,
    package_root: Path | str | None = None,
) -> dict[str, Any]:
    """Validate the granularity tower document. Read-only; returns the JSON report dict."""
    tower_path = Path(tower_path)
    root = Path(package_root).resolve() if package_root else PACKAGE_ROOT
    report: dict[str, Any] = {"tower": str(tower_path), "package_root": str(root), "checks": {}}

    tower, load_error = _load_yaml(tower_path)
    if load_error:
        return {"ok": False, "errors": [load_error], **report}

    errors: list[str] = []
    if tower.get("document_type") != "granularity-tower":
        errors.append("tower.document_type must be 'granularity-tower'")
    if tower.get("schema_version") != 1:
        errors.append("tower.schema_version must be 1")
    for key in tower:
        if key not in TOWER_TOP_KEYS:
            errors.append(f"unknown tower top-level key: {key}")

    levels = tower.get("levels")
    if not isinstance(levels, list):
        errors.append("tower.levels must be a list of level entries")
        report["ok"] = False
        report["errors"] = errors
        return report

    if len(levels) != len(LEVEL_IDS):
        errors.append(
            f"tower.levels must contain exactly {len(LEVEL_IDS)} entries (L0..L6), got {len(levels)}"
        )
    actual_ids: list[str] = []
    status_counts: dict[str, int] = {}
    names: set[str] = set()
    carrier_count = 0
    for position, level in enumerate(levels):
        where = f"levels[{position}]"
        if not isinstance(level, dict):
            errors.append(f"{where} must be a mapping")
            continue
        for key in level:
            if key not in LEVEL_ALLOWED_KEYS:
                errors.append(f"{where} has unknown key: {key}")
        level_id = level.get("level")
        actual_ids.append(level_id if isinstance(level_id, str) else "<missing>")
        if level_id not in LEVEL_IDS:
            errors.append(f"{where}: level must be one of {list(LEVEL_IDS)}, got {level_id!r}")
            continue
        where = f"levels.{level_id}"

        name = level.get("name")
        if not _non_empty(name):
            errors.append(f"{where}.name must be non-empty")
        elif name in names:
            errors.append(f"{where}: duplicate level name: {name}")
        else:
            names.add(name)
        if not _non_empty(level.get("object")):
            errors.append(f"{where}.object must be non-empty")
        governance = level.get("governance_points")
        points_ok = _non_empty(governance) or (
            isinstance(governance, list)
            and bool(governance)
            and all(_non_empty(point) for point in governance)
        )
        if not points_ok:
            errors.append(f"{where}.governance_points must be a non-empty string or list of strings")
        status = level.get("status")
        if status not in VALID_STATUSES:
            errors.append(
                f"{where}.status must be one of {list(VALID_STATUSES)}, got {status!r}"
            )
            status = None
        else:
            status_counts[status] = status_counts.get(status, 0) + 1

        _check_carriers(where, level, root, errors)
        carriers = level.get("carrier")
        if isinstance(carriers, list):
            carrier_count += sum(1 for item in carriers if isinstance(item, dict))

    # Order + completeness: the sequence must be exactly L0..L6 without repeats.
    clean_ids = [level_id for level_id in actual_ids]
    expected = list(LEVEL_IDS)
    if clean_ids != expected:
        missing = [level_id for level_id in expected if level_id not in clean_ids]
        duplicated = sorted({level_id for level_id in clean_ids if clean_ids.count(level_id) > 1})
        if missing:
            errors.append(f"tower.levels missing levels: {missing}")
        if duplicated:
            errors.append(f"tower.levels has duplicate levels: {duplicated}")
        mismatches = [
            f"position {index}: got {actual!r}, want {want!r}"
            for index, (actual, want) in enumerate(zip(clean_ids, expected))
            if actual != want
        ]
        if mismatches and not missing and not duplicated:
            errors.append(f"tower.levels out of order: {'; '.join(mismatches)}")

    report["checks"] = {
        "level_count": len(actual_ids),
        "level_ids": clean_ids,
        "status_counts": {status: status_counts.get(status, 0) for status in VALID_STATUSES},
        "carrier_path_count": carrier_count,
    }
    report["ok"] = not errors
    report["errors"] = errors
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tower", type=Path, default=DEFAULT_TOWER, help="path to granularity-tower.yaml")
    parser.add_argument(
        "--package-root",
        type=Path,
        default=PACKAGE_ROOT,
        help="package root used to resolve carrier paths (tests point this at a temp tree)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="explicit alias for the default mode (validation is the only mode; the script never writes)",
    )
    args = parser.parse_args(argv)
    report = validate_granularity_tower(args.tower, args.package_root)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
