#!/usr/bin/env python3
"""Compile COMPONENT-GAP records from Screen Blueprint component demand.

禁止自造组件 (doc/.archive/log-20260730.md Q3 section 8 + log-20260730-3.md):
when a Screen Blueprint ``region.component`` (or a slot binding's ``component``)
references a ``capability_id`` or ``PATTERN.*`` that is NOT in the project's
component-registry / pattern-registry, AI must NOT invent a component. Instead
this compiler derives a COMPONENT-GAP record and merges it into
component-selection-register's ``component_gaps`` so the gap is visible and
tracked to resolution.

Enforcement is fail-closed and lives in three places that all read the same
derived gaps:

* ``validate_frontend_delivery.validate_project`` - cross-document contract
  check: a screen-blueprint referencing an unregistered component is a
  ``no_unregistered_component_usage`` error.
* ``manage_frontend_lifecycle`` P2 gate - blocks implementation authorization
  when any referenced component is unregistered or any gap is ``blocked``.
* this compiler - surfaces the gaps as records for human tracking.

Outputs (JSON-formatted YAML, parsed via ``json.loads``):
  merges derived gaps into outputs/frontend/10_planned/component-selection-register.yaml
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
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
COMPONENT_REGISTRY_PATH = "outputs/frontend/10_planned/component-registry.yaml"
PATTERN_REGISTRY_PATH = "outputs/frontend/10_planned/pattern-registry.yaml"
SELECTION_REGISTER_PATH = "outputs/frontend/10_planned/component-selection-register.yaml"

_CAPABILITY_RE = re.compile(r"^[A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+$")
_PATTERN_RE = re.compile(r"^PATTERN\.[A-Z0-9_]+(?:\.[A-Z0-9_]+)*$")


class ComponentGapError(ValueError):
    """Raised when component-gap derivation or merge fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ComponentGapError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ComponentGapError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ComponentGapError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ComponentGapError("document-contracts.json 根节点必须是对象")
    return contracts


def _iter_screen_blueprints(root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Return (page_id, blueprint_document) for every screen-blueprint file."""
    sb_dir = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not sb_dir.is_dir():
        return []
    results: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(sb_dir.glob("*.yaml")):
        document = _load_json(path)
        if not isinstance(document, dict):
            continue
        page = document.get("page")
        page_id = page.get("id") if isinstance(page, dict) else None
        if not isinstance(page_id, str) or not page_id:
            continue
        results.append((page_id, document))
    return results


def _extract_component_refs(blueprint: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Return (region_id, component_ref, instance_id) for every component reference.

    A reference is either ``regions[].component`` or a ``regions[].slots`` binding
    whose value object carries a ``component`` field. TODO placeholders and empty
    strings are ignored (the scaffold leaves them empty; only filled references
    count as demand).

    PR3 item 12: the ``instance_id`` is passed through from the Screen Blueprint
    region's optional ``instance_id`` field (a discriminator for the same
    component appearing multiple times in the same region). Empty string when
    the region declares none - callers omit it from the demand row so the schema
    (optional field) stays clean.
    """
    refs: list[tuple[str, str, str]] = []
    page = blueprint.get("page") if isinstance(blueprint.get("page"), dict) else {}
    regions = page.get("regions")
    if not isinstance(regions, list):
        return refs
    for region in regions:
        if not isinstance(region, dict):
            continue
        region_id = str(region.get("id") or "REGION.UNKNOWN")
        instance_id = ""
        raw_instance = region.get("instance_id")
        if isinstance(raw_instance, str) and raw_instance.strip():
            instance_id = raw_instance.strip()
        component = region.get("component")
        if isinstance(component, str) and component.strip() and not component.startswith("TODO"):
            refs.append((region_id, component.strip(), instance_id))
        slots = region.get("slots")
        if isinstance(slots, dict):
            for slot_value in slots.values():
                if not isinstance(slot_value, dict):
                    continue
                slot_component = slot_value.get("component")
                if isinstance(slot_component, str) and slot_component.strip() and not slot_component.startswith("TODO"):
                    refs.append((region_id, slot_component.strip(), instance_id))
    return refs


def _registered_ids(root: Path) -> tuple[set[str], set[str]]:
    """Return (capability_ids, pattern_ids) registered in the project registries.

    When a registry is missing or unparseable, returns an empty set for that
    layer so every reference becomes a gap (fail-closed: the registry must exist
    and be non-empty before any component reference is considered registered).
    """
    capabilities: set[str] = set()
    patterns: set[str] = set()
    registry = _load_json(root.joinpath(*Path(COMPONENT_REGISTRY_PATH).parts))
    if isinstance(registry, dict):
        for component in registry.get("components", []) or []:
            if isinstance(component, dict) and isinstance(component.get("capability_id"), str):
                capabilities.add(component["capability_id"])
    pattern_registry = _load_json(root.joinpath(*Path(PATTERN_REGISTRY_PATH).parts))
    if isinstance(pattern_registry, dict):
        for pattern in pattern_registry.get("patterns", []) or []:
            if isinstance(pattern, dict) and isinstance(pattern.get("id"), str):
                patterns.add(pattern["id"])
    return capabilities, patterns


def collect_component_demand(root: Path) -> list[dict[str, str]]:
    """Return one demand row per (page_id, region_id, component_ref) across all blueprints.

    PR3 item 12: each row also carries ``instance_id`` (empty string when the
    Screen Blueprint region declares none). ``derive_component_demand`` omits the
    key from the registered demand row when empty so the optional schema field
    stays clean; ``collect_component_demand`` keeps the empty string so the
    page-spec §5 view and other in-process consumers see a stable shape.
    """
    demand: list[dict[str, str]] = []
    for page_id, blueprint in _iter_screen_blueprints(root):
        for region_id, ref, instance_id in _extract_component_refs(blueprint):
            demand.append({
                "page_id": page_id, "region_id": region_id,
                "component_ref": ref, "instance_id": instance_id,
            })
    return demand


def derive_component_demand(root: Path) -> list[dict[str, Any]]:
    """Return per-page component demand rows with `registered` resolved (bug #4 C).

    The dual-track component-selection-register: `component_selections` is the
    global capability catalog (human-filled); `component_demand` is this derived
    per-page track - one row per (page_id, region_id, component_ref) referenced
    by a Screen Blueprint, with ``registered`` = whether the ref resolves in
    component-registry (capabilities) or pattern-registry (patterns). Reuses the
    SAME demand collector + registered-id definition as the 禁止自造组件 P2 gate
    (no parallel rule). Fully derived -> refreshed every prepare (NOT merge-preserved).

    PR3 item 12: an optional ``instance_id`` is attached when the Screen
    Blueprint region declares one (distinguishes the same component appearing
    multiple times in the same region). Omitted when empty (schema field optional).
    """
    capabilities, patterns = _registered_ids(root)
    demand: list[dict[str, Any]] = []
    for row in collect_component_demand(root):
        ref = row.get("component_ref", "")
        registered = ref in patterns if ref.startswith("PATTERN.") else ref in capabilities
        entry: dict[str, Any] = {
            "page_id": row.get("page_id", ""),
            "region_id": row.get("region_id", ""),
            "component_ref": ref,
            "registered": registered,
        }
        instance_id = row.get("instance_id", "")
        if isinstance(instance_id, str) and instance_id:
            entry["instance_id"] = instance_id
        demand.append(entry)
    return demand


def derive_component_gaps(root: Path) -> list[dict[str, Any]]:
    """Derive COMPONENT-GAP records for referenced-but-unregistered components.

    A reference is a gap when it is not found in the component-registry (for
    capability ids) or the pattern-registry (for ``PATTERN.*`` ids). Each gap
    follows the component-gap schema (gap_id / requested_semantic / reason /
    status / affected_feature).
    """
    capabilities, patterns = _registered_ids(root)
    seen: dict[str, dict[str, Any]] = {}
    for page_id, blueprint in _iter_screen_blueprints(root):
        for region_id, ref, _instance_id in _extract_component_refs(blueprint):
            registered = ref in patterns if ref.startswith("PATTERN.") else ref in capabilities
            if registered:
                continue
            if ref in seen:
                # Accumulate additional affected features on the same gap.
                affected = seen[ref].setdefault("affected_feature_list", [])
                if page_id not in affected:
                    affected.append(page_id)
                continue
            kind = "pattern" if ref.startswith("PATTERN.") else ("capability" if _CAPABILITY_RE.match(ref) else "unknown-shape")
            gap_id = "GAP." + re.sub(r"[^A-Za-z0-9_.]", "_", ref)
            seen[ref] = {
                "gap_id": gap_id,
                "requested_semantic": ref,
                "reason": (
                    f"Screen Blueprint {page_id} region {region_id} references {ref} "
                    f"({kind}) which is not in the component-registry/pattern-registry; "
                    f"AI must not invent a component - design one or remove the reference."
                ),
                "status": "awaiting-design-system-review",
                "affected_feature": page_id,
                "affected_feature_list": [page_id],
            }
    gaps = list(seen.values())
    for gap in gaps:
        features = gap.pop("affected_feature_list", [])
        if len(features) > 1:
            gap["affected_feature"] = ", ".join(features)
    return sorted(gaps, key=lambda item: item["gap_id"])


def find_unregistered_component_refs(root: Path) -> list[str]:
    """Return human-readable blocking messages for every unregistered reference.

    Used by the P2 lifecycle gate and the contract validator to fail-closed on
    禁止自造组件: a blueprint referencing an unregistered component cannot proceed.
    """
    capabilities, patterns = _registered_ids(root)
    messages: list[str] = []
    for page_id, blueprint in _iter_screen_blueprints(root):
        for region_id, ref, _instance_id in _extract_component_refs(blueprint):
            registered = ref in patterns if ref.startswith("PATTERN.") else ref in capabilities
            if registered:
                continue
            messages.append(
                f"screen-blueprint {page_id} region {region_id} references unregistered component {ref}"
                " (不在 component-registry/pattern-registry；禁止自造组件)"
            )
    return messages


def merge_component_gaps(register: dict[str, Any], derived_gaps: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge derived gaps into a component-selection-register's component_gaps.

    Preserves human-authored gap metadata (status/owner/due_date/proposal) for
    gaps whose ``requested_semantic`` already exists; newly derived gaps are
    appended with the default ``awaiting-design-system-review`` status. Gaps
    whose requested_semantic is no longer derived (the reference was removed or
    the component got registered) are kept as-is - the human may close them;
    removing them silently would hide the history.
    """
    merged = dict(register) if isinstance(register, dict) else {}
    existing_list = merged.get("component_gaps")
    existing: dict[str, dict[str, Any]] = {}
    if isinstance(existing_list, list):
        for gap in existing_list:
            if isinstance(gap, dict) and isinstance(gap.get("requested_semantic"), str):
                existing[gap["requested_semantic"]] = dict(gap)
    for derived in derived_gaps:
        semantic = derived.get("requested_semantic")
        if not isinstance(semantic, str):
            continue
        if semantic in existing:
            # Preserve human fields; refresh reason/affected_feature from derivation.
            kept = existing[semantic]
            kept["reason"] = derived.get("reason", kept.get("reason", ""))
            kept["affected_feature"] = derived.get("affected_feature", kept.get("affected_feature"))
            if "gap_id" not in kept:
                kept["gap_id"] = derived.get("gap_id", "")
        else:
            existing[semantic] = dict(derived)
    merged["component_gaps"] = sorted(existing.values(), key=lambda item: str(item.get("gap_id", "")))
    return merged


def compile_component_gaps(root: Path) -> list[dict[str, Any]]:
    """Derive gaps and merge them into the project's component-selection-register.

    Returns the derived gap list. When ``--confirm`` is passed the merged register
    is written atomically; otherwise the register is left untouched. The merged
    register is re-validated against ``document-contracts.json`` before writing.
    """
    root = root.resolve()
    gaps = derive_component_gaps(root)
    register_path = root.joinpath(*Path(SELECTION_REGISTER_PATH).parts)
    register = _load_json(register_path)
    if register is None:
        # No selection register yet - nothing to merge into; callers (gate) still
        # use derive_component_gaps / find_unregistered_component_refs directly.
        return gaps
    merged = merge_component_gaps(register, gaps)
    contracts = _load_contracts()
    errors = list(validate_document("component-selection-register", merged, contracts))
    if errors:
        raise ComponentGapError("merged component-selection-register 校验失败: " + "; ".join(errors))
    payload = _canonical(merged)
    try:
        resolved, _ = resolve_output_path(root, SELECTION_REGISTER_PATH)
    except OutputPathError as exc:
        raise ComponentGapError(str(exc)) from exc
    if resolved.is_file() and resolved.read_bytes() == payload:
        return gaps
    resolved.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".stage", dir=resolved.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, resolved)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return gaps


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write merged gaps into the selection register (default: dry-run).")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        gaps = compile_component_gaps(root)
        print(json.dumps(
            {
                "ok": True,
                "dry_run": not args.confirm,
                "gap_count": len(gaps),
                "gaps": gaps,
                "blocking_refs": find_unregistered_component_refs(root),
            },
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (ComponentGapError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
