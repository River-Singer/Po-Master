#!/usr/bin/env python3
"""Fail-closed validator for the L0-L4 rule tier registry (factsource F2).

Checks (all read-only, fail-closed):
- coverage: every ``NN-*.md`` under the universal protocol directory must have a
  ``protocol_tiers`` entry, and every entry must point at a real protocol file
  (missing / extra / duplicate entries are all errors);
- priority consistency: each entry's ``priority`` must equal the priority the
  ``index.md`` protocol map declares for that file;
- tier consistency: the tier must stay inside the priority's
  ``default_priority_mapping`` band, and any deviation from the band's
  ``default_tier`` requires a non-empty ``override_reason``;
- enforcement matrix: L3/L4 tier definitions and L3/L4 protocol entries must
  declare ``never_blocks_write: true``; L0/L1/L2 entries must not.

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
import re
import sys
from pathlib import Path
from typing import Any

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
DEFAULT_REGISTRY = PACKAGE_ROOT / "references" / "rule-tier-registry.yaml"
DEFAULT_UNIVERSAL_DIR = PACKAGE_ROOT / "components" / "frontend-hard-spec" / "assets" / "universal"

VALID_TIERS = ("L0", "L1", "L2", "L3", "L4")
VALID_PRIORITIES = ("P0", "P1", "P2")
EXPECTED_TIER_NAMES = {
    "L0": "GOVERNANCE_INVARIANT",
    "L1": "CURRENT_BASELINE",
    "L2": "DOMAIN_CONTRACT",
    "L3": "ENGINEERING_POLICY",
    "L4": "TASK_LOCAL",
}
BLOCKING_TIERS = ("L0", "L1", "L2")
NON_BLOCKING_TIERS = ("L3", "L4")
TIER_ALLOWED_KEYS = frozenset(
    {"name", "meaning", "enforcement", "exemption", "never_blocks_write", "on_violation", "escalation"}
)
ENTRY_ALLOWED_KEYS = frozenset({"file", "priority", "tier", "never_blocks_write", "override_reason"})
REGISTRY_TOP_KEYS = frozenset(
    {"document_type", "schema_version", "description", "tiers", "default_priority_mapping", "protocol_tiers"}
)

# index.md 协议地图行：| 编号 | 优先级 | `universal:<doc-id>` | `<NN-...-protocol.md>` | 职责 |
# 格式与 components/frontend-hard-spec/scripts/inject.py::parse_protocol_map 同源。
INDEX_MAP_ROW_RE = re.compile(
    r"^\|\s*(\d{2})\s*\|\s*(P[012])\s*\|\s*`([^`]+)`\s*\|\s*`([^`\s]+\.md)`\s*\|"
)


def _load_yaml(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        return None, f"cannot load registry {path}: {exc}"
    if not isinstance(data, dict):
        return None, f"registry {path} is not a YAML mapping"
    return data, None


def parse_index_map(index_path: Path) -> dict[str, str]:
    """Map protocol filename -> declared priority from index.md's 协议地图 table."""
    mapping: dict[str, str] = {}
    for line in index_path.read_text(encoding="utf-8").splitlines():
        match = INDEX_MAP_ROW_RE.match(line)
        if match:
            _, priority, _doc_id, filename = match.groups()
            mapping[filename] = priority
    return mapping


def _check_registry_shape(registry: dict[str, Any], errors: list[str]) -> None:
    if registry.get("document_type") != "rule-tier-registry":
        errors.append("registry.document_type must be 'rule-tier-registry'")
    if registry.get("schema_version") != 1:
        errors.append("registry.schema_version must be 1")
    for key in registry:
        if key not in REGISTRY_TOP_KEYS:
            errors.append(f"unknown registry top-level key: {key}")
    for required in ("tiers", "default_priority_mapping", "protocol_tiers"):
        if required not in registry:
            errors.append(f"registry missing required key: {required}")


def _check_tiers(tiers: Any, errors: list[str]) -> None:
    if not isinstance(tiers, dict):
        errors.append("tiers must be a mapping of L0..L4")
        return
    for tier_id in VALID_TIERS:
        if tier_id not in tiers:
            errors.append(f"tiers missing definition: {tier_id}")
    for tier_id, definition in tiers.items():
        if tier_id not in VALID_TIERS:
            errors.append(f"tiers has unknown tier id: {tier_id}")
            continue
        if not isinstance(definition, dict):
            errors.append(f"tiers.{tier_id} must be a mapping")
            continue
        for key in definition:
            if key not in TIER_ALLOWED_KEYS:
                errors.append(f"tiers.{tier_id} has unknown key: {key}")
        if definition.get("name") != EXPECTED_TIER_NAMES[tier_id]:
            errors.append(
                f"tiers.{tier_id}.name must be {EXPECTED_TIER_NAMES[tier_id]!r}, got {definition.get('name')!r}"
            )
        for field in ("meaning", "enforcement"):
            if not str(definition.get(field, "") or "").strip():
                errors.append(f"tiers.{tier_id}.{field} must be non-empty")
        if tier_id in BLOCKING_TIERS:
            if definition.get("enforcement") != "blocks_write":
                errors.append(f"tiers.{tier_id}.enforcement must be 'blocks_write' (execution matrix)")
            if definition.get("never_blocks_write") is True:
                errors.append(f"tiers.{tier_id} must not declare never_blocks_write: true (execution matrix)")
            if not str(definition.get("exemption", "") or "").strip():
                errors.append(f"tiers.{tier_id}.exemption must be non-empty (blocking tiers need an exemption channel)")
        else:
            if definition.get("enforcement") != "never_blocks_write":
                errors.append(f"tiers.{tier_id}.enforcement must be 'never_blocks_write' (execution matrix)")
            if definition.get("never_blocks_write") is not True:
                errors.append(f"tiers.{tier_id} must declare never_blocks_write: true (hard rule: L3/L4 never block writes)")
    l3 = tiers.get("L3")
    if isinstance(l3, dict):
        escalation = l3.get("escalation")
        if not isinstance(escalation, dict) or escalation.get("violation_threshold") != 3 \
                or escalation.get("target_tier") != "L2" or escalation.get("requires_human_confirmation") is not True:
            errors.append(
                "tiers.L3.escalation must be: 3 cumulative violations propose upgrade to L2 with human confirmation"
            )


def _check_default_mapping(mapping: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    if not isinstance(mapping, dict) or set(mapping) != set(VALID_PRIORITIES):
        errors.append(f"default_priority_mapping must define exactly {list(VALID_PRIORITIES)}")
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for priority, band in mapping.items():
        if not isinstance(band, dict):
            errors.append(f"default_priority_mapping.{priority} must be a mapping")
            continue
        band_tiers = band.get("tiers")
        default_tier = band.get("default_tier")
        if not isinstance(band_tiers, list) or not band_tiers or not all(t in VALID_TIERS for t in band_tiers):
            errors.append(f"default_priority_mapping.{priority}.tiers must be a non-empty L0..L4 list")
            continue
        if default_tier not in band_tiers:
            errors.append(f"default_priority_mapping.{priority}.default_tier must be one of its own tiers")
            continue
        normalized[priority] = {"tiers": list(band_tiers), "default_tier": default_tier}
    return normalized


def _list_universal_protocols(universal_dir: Path) -> tuple[set[str], str | None]:
    if not universal_dir.is_dir():
        return set(), f"universal protocol directory not found: {universal_dir}"
    names = {
        entry.name
        for entry in universal_dir.iterdir()
        if entry.is_file() and entry.name != "index.md" and entry.name.endswith(".md")
    }
    return names, None


def validate_rule_tiers(
    registry_path: Path | str = DEFAULT_REGISTRY,
    universal_dir: Path | str = DEFAULT_UNIVERSAL_DIR,
) -> dict[str, Any]:
    """Validate the rule tier registry. Read-only; returns the JSON report dict."""
    registry_path = Path(registry_path)
    universal_dir = Path(universal_dir)
    errors: list[str] = []
    report: dict[str, Any] = {
        "registry": str(registry_path),
        "universal_dir": str(universal_dir),
        "checks": {},
    }

    registry, load_error = _load_yaml(registry_path)
    if load_error:
        return {"ok": False, "errors": [load_error], **report}

    _check_registry_shape(registry, errors)

    tiers = registry.get("tiers", {})
    _check_tiers(tiers, errors)

    bands = _check_default_mapping(registry.get("default_priority_mapping"), errors)

    entries = registry.get("protocol_tiers")
    if not isinstance(entries, list) or not entries:
        errors.append("protocol_tiers must be a non-empty list")
        entries = []

    protocol_files, dir_error = _list_universal_protocols(universal_dir)
    if dir_error:
        errors.append(dir_error)

    index_path = universal_dir / "index.md"
    index_map: dict[str, str] = {}
    if index_path.is_file():
        index_map = parse_index_map(index_path)
    else:
        errors.append(f"index.md not found under universal dir: {index_path}")

    seen_files: dict[str, int] = {}
    tier_counts: dict[str, int] = {}
    priority_counts: dict[str, int] = {}
    overridden: list[str] = []
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"protocol_tiers[{position}] must be a mapping")
            continue
        for key in entry:
            if key not in ENTRY_ALLOWED_KEYS:
                errors.append(f"protocol_tiers[{position}] has unknown key: {key}")
        filename = entry.get("file")
        if not isinstance(filename, str) or not filename.strip():
            errors.append(f"protocol_tiers[{position}].file must be a non-empty string")
            continue
        seen_files[filename] = seen_files.get(filename, 0) + 1

        priority = entry.get("priority")
        if priority not in VALID_PRIORITIES:
            errors.append(f"{filename}: priority must be one of {list(VALID_PRIORITIES)}, got {priority!r}")
            continue
        priority_counts[priority] = priority_counts.get(priority, 0) + 1

        declared = index_map.get(filename)
        if declared is None:
            errors.append(f"{filename}: not present in index.md protocol map")
        elif declared != priority:
            errors.append(f"{filename}: priority {priority} disagrees with index.md map priority {declared}")

        tier = entry.get("tier")
        if tier not in VALID_TIERS:
            errors.append(f"{filename}: tier must be one of {list(VALID_TIERS)}, got {tier!r}")
            continue
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

        band = bands.get(priority)
        if band:
            if tier not in band["tiers"]:
                errors.append(
                    f"{filename}: tier {tier} is outside the {priority} band {band['tiers']} "
                    "(out-of-band assignment is not allowed; change the protocol priority through controlled change first)"
                )
            elif tier != band["default_tier"]:
                reason = entry.get("override_reason")
                if not isinstance(reason, str) or not reason.strip():
                    errors.append(
                        f"{filename}: tier {tier} deviates from {priority} default "
                        f"{band['default_tier']} and requires a non-empty override_reason"
                    )
                else:
                    overridden.append(filename)

        if tier in NON_BLOCKING_TIERS:
            if entry.get("never_blocks_write") is not True:
                errors.append(
                    f"{filename}: {tier} entry must declare never_blocks_write: true (execution matrix)"
                )
        elif entry.get("never_blocks_write") is True:
            errors.append(
                f"{filename}: {tier} entry must not declare never_blocks_write: true (execution matrix)"
            )

    for filename, count in sorted(seen_files.items()):
        if count > 1:
            errors.append(f"{filename}: duplicate protocol_tiers entry ({count} occurrences)")

    missing = sorted(protocol_files - set(seen_files))
    for filename in missing:
        errors.append(f"missing protocol_tiers entry for universal protocol: {filename}")
    extra = sorted(set(seen_files) - protocol_files)
    for filename in extra:
        errors.append(f"protocol_tiers entry has no universal protocol file: {filename}")

    report["checks"] = {
        "universal_protocol_count": len(protocol_files),
        "registry_entry_count": len(seen_files),
        "index_map_count": len(index_map),
        "tier_counts": {tier: tier_counts.get(tier, 0) for tier in VALID_TIERS},
        "priority_counts": {priority: priority_counts.get(priority, 0) for priority in VALID_PRIORITIES},
        "overridden_entries": sorted(overridden),
    }
    report["ok"] = not errors
    report["errors"] = errors
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY, help="path to rule-tier-registry.yaml")
    parser.add_argument(
        "--universal-dir",
        type=Path,
        default=DEFAULT_UNIVERSAL_DIR,
        help="path to frontend-hard-spec assets/universal directory",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="explicit alias for the default mode (validation is the only mode; the script never writes)",
    )
    args = parser.parse_args(argv)
    report = validate_rule_tiers(args.registry, args.universal_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
