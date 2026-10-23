#!/usr/bin/env python3
"""Compile / check the per-page tech spec (page-readiness-registry + MD view).

This is the page-level aggregation layer between the macro governance (UX
five-layer, interaction contracts, component/style/state registries) and the
task-level FRONTEND-IMPLEMENTATION-BRIEF. It gives each page a single
"development-ready" gate (PAGE_SPEC_READY) and a human-readable spec MD view,
so a developer or coding agent can see - per page - what to build, which
components, which states, which APIs, before code.

Two artifacts (research 08-05-per-page-tech-spec-governance, Approach A v2):

  outputs/frontend/10_planned/page-readiness-registry.yaml
      machine-readable readiness (§18), gate-checkable, single file with one
      entry per page. Booleans + IDs only (no real repo paths -> respects the
      planned-only constraint).
  outputs/frontend/30_generated/page-specs/<page-id>.md
      compiled human-readable MD view that renders the FULL template skeleton
      (§0-§21 + 附录A/B/C) so a developer/AI never sees a section gap. Sections
      backed by an existing factsource render a reference pointer (§5 components,
      §6 data, §7 API, §8 state, ...) - they bind the stable ID, never rewrite
      the factsource body, per template 附录B. Sections with no derivable data
      render an explicit placeholder (TODO row / guidance note) instead of being
      omitted. MD is never a compiler input (output-path-policy); it carries the
      real repo paths that §14 needs (which 10_planned forbids).

Adoption is opt-in via file presence (same pattern as prototype-extraction and
interaction-contract-registry): the gate is silent when the registry is absent
(existing projects are not retroactively blocked), fail-closed once a project
creates it.

The readiness booleans are DERIVED from existing per-page factsources
(screen-blueprint, interaction-contract-registry, etc.) - NOT re-gated
per-concern. The gate checks COVERAGE (every Screen Blueprint page has an
entry) and final_status (READY/CONDITIONAL), never re-implementing the 11
existing P2 collectors. Readiness values are three-state (bool|null): null
means not_applicable (e.g. scene_denominator_complete has no machine source,
or interaction governance is not adopted) and does NOT block READY; READY
requires every non-null dimension True.

§14 absorbs the orphan implementation-boundary-plan factsource (which had a
schema but no producer/consumer).
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import blueprint_action_id, validate_document  # noqa: E402

# Reuse the existing per-page component demand collector + registered-id lookup so
# §5 derivation and component_complete use the SAME definition of "registered" as
# the 禁止自造组件 P2 gate (no parallel rule). Defensive import for partial rollout.
try:
    from compile_frontend_component_gaps import _registered_ids, collect_component_demand  # noqa: E402
except ImportError:  # pragma: no cover
    _registered_ids = None  # type: ignore[assignment]
    collect_component_demand = None  # type: ignore[assignment]

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
APPLICATION_SURFACE_REGISTRY_PATH = "outputs/frontend/10_planned/application-surface-registry.yaml"
INTERACTION_REGISTRY_PATH = "outputs/frontend/10_planned/interaction-contract-registry.yaml"
PAGE_READINESS_PATH = "outputs/frontend/10_planned/page-readiness-registry.yaml"
PAGE_SPECS_MD_DIR = "outputs/frontend/30_generated/page-specs"
# §5/§6/§8 derivation inputs (A-layer: bind real IDs, not empty TODOs).
# §7 derives from the page's own screen-blueprint api_requirements (no registry).
STATE_OWNERSHIP_PATH = "outputs/frontend/10_planned/state-ownership-matrix.yaml"
DATA_MODEL_PATH = "outputs/frontend/10_planned/data-model-registry.yaml"
FIELD_SEMANTIC_PATH = "outputs/frontend/10_planned/field-semantic-registry.yaml"
COMPONENT_REGISTRY_PATH = "outputs/frontend/10_planned/component-registry.yaml"
API_REQUIREMENT_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
# §8 state_complete tightening (PR2): expected states = page-template
# expected_states (baseline) union action/API-inferred states. The template
# registry is looked up by page.template.id.
PAGE_TEMPLATE_REGISTRY_PATH = "outputs/frontend/10_planned/page-template-registry.yaml"
# PR4: page-level registries bound to §1/§13/§14/§15/§17/§10. Produced by
# compile_frontend_governance_factsources (runs before this compiler in prepare),
# so they are on disk by the time _load_page_facts reads them (first pass: absent
# -> sections fall back to TODO + "无本页条目", same as §5/§6/§8).
BP_BUSINESS_CONTRACT_PATH = "outputs/frontend/10_planned/bp-business-contract.yaml"
FIXTURE_PLAN_PATH = "outputs/frontend/10_planned/test-fixture-plan.yaml"
IMPLEMENTATION_BOUNDARY_PATH = "outputs/frontend/10_planned/implementation-boundary-plan.yaml"
NEGATIVE_CONSTRAINT_PATH = "outputs/frontend/10_planned/negative-constraint.yaml"
ISSUE_REGISTER_PATH = "outputs/frontend/10_planned/issue-register.yaml"
BUSINESS_RULE_REGISTRY_PATH = "outputs/frontend/10_planned/business-rule-registry.yaml"
# Observability requirements from active protocols 31/34/40, bound to §12 via page_id.
OBSERVABILITY_REQUIREMENTS_PATH = "outputs/frontend/10_planned/observability-requirements.yaml"
# PR2: security requirements bound to §12 (nonfunctional) via page_id.
SECURITY_REQUIREMENTS_PATH = "outputs/frontend/10_planned/security-requirements.yaml"
# PR3: i18n requirements bound to §12 (nonfunctional) via page_id.
I18N_REQUIREMENTS_PATH = "outputs/frontend/10_planned/i18n-requirements.yaml"
# PR4: a11y requirements bound to §12 (nonfunctional) via page_id.
A11Y_REQUIREMENTS_PATH = "outputs/frontend/10_planned/a11y-requirements.yaml"
# Permission registry bound to §9 (global capability/resource/action map).
PERMISSION_REGISTRY_PATH = "outputs/frontend/10_planned/permission-registry.yaml"
# PR7: gap checklist bound to §21.
GAP_CHECKLIST_PATH = "outputs/frontend/10_planned/frontend-gap-checklist.yaml"

# Readiness dimensions (template §18.1). scene_denominator_complete is now
# included (§2): it has no machine-derivable source (screen-blueprint has no
# scenes field), so it defaults to None (not_applicable) for human attest.
# Order matches the schema's required list (§1, §2, §3, ...).
READINESS_DIMENSIONS = (
    "business_complete",
    "scene_denominator_complete",
    "composition_complete",
    "interaction_complete",
    "component_complete",
    "state_complete",
    "data_complete",
    "api_complete",
    "permission_complete",
    "nonfunctional_complete",
    "test_material_ready",
    "implementation_boundary_complete",
)

# Dimensions this compiler can DERIVE from existing per-page factsources. These
# are refreshed on every re-scaffold; the rest are human-confirmed and preserved
# (merge-preserving). scene_denominator_complete is intentionally NOT here (no
# machine source - human attest, default null/not_applicable).
_DERIVABLE_DIMS = (
    "composition_complete",
    "interaction_complete",
    "component_complete",
    "api_complete",
    "data_complete",
    "state_complete",
    "permission_complete",
)

# Dimension -> page-spec MD section number (the "## N." header). Used by the
# attest cross-check: a human-attested True dimension must be backed by a
# non-TODO MD section (or its factsource), preventing false attestation.
_DIM_TO_MD_SECTION = {
    "business_complete": 1,
    "scene_denominator_complete": 2,
    "composition_complete": 3,
    "interaction_complete": 4,
    "component_complete": 5,
    "data_complete": 6,
    "api_complete": 7,
    "state_complete": 8,
    "permission_complete": 9,
    "nonfunctional_complete": 12,
    "test_material_ready": 13,
    "implementation_boundary_complete": 14,
}

# Statuses that satisfy the P2 gate (page is development-ready).
_READY_STATUSES = {"READY", "CONDITIONAL"}

# State-pruning rule library (PR2 item 5 / Requirement 7, C scheme). The expected
# state set for a page = page-template expected_states (baseline) UNION states
# inferred from the page's Actions (semantic id prefix) and API requirements
# (request type). Unmatched actions infer nothing (only the template baseline
# applies). page.states (screen-blueprint) MUST be a superset of expected:
# a missing expected state blocks state_complete (error); an extra state is a
# warning only (does not block).
_ACTION_STATE_RULES: tuple[tuple[tuple[str, ...], frozenset[str]], ...] = (
    (("QUERY", "VIEW", "GET", "LIST", "SEARCH"), frozenset({"loading", "success", "error", "empty"})),
    (("CREATE", "ADD", "EDIT", "SAVE", "SUBMIT", "UPDATE"), frozenset({"dirty", "saving", "save_failed", "conflict"})),
    (("DELETE", "REMOVE"), frozenset({"confirm", "saving", "save_failed"})),
    (("IMPORT", "EXPORT"), frozenset({"saving", "save_failed"})),
)

# API request type -> inferred states (secondary signal; mirrors the action rules
# so a page with API requirements but undeclared actions still gets coverage).
_API_TYPE_STATES: dict[str, frozenset[str]] = {
    "query": frozenset({"loading", "success", "error", "empty"}),
    "command": frozenset({"dirty", "saving", "save_failed", "conflict"}),
    "async_task": frozenset({"saving", "save_failed"}),
    "file": frozenset({"saving", "save_failed"}),
}


def _action_required_states(action_id: str) -> set[str]:
    """Infer required states from an action semantic id prefix.

    ``ACTION.QUERY_DETAIL`` -> prefix ``QUERY`` -> {loading, success, error,
    empty}. The prefix is the first segment of the action suffix (before ``_`` or
    ``-``). Unmatched prefixes infer nothing (the caller falls back to the
    template baseline only).

    PR3 item 11: ``action_id`` may carry an ``:instance_id`` suffix
    (e.g. ``ACTION.EXPORT:all``); the suffix is stripped first so the prefix
    inference operates on the base action id.
    """
    if not isinstance(action_id, str) or not action_id:
        return set()
    base = action_id.split(":", 1)[0]
    suffix = base.split(".")[-1]
    if not suffix:
        return set()
    prefix = re.split(r"[_\-]", suffix)[0].upper()
    for prefixes, states in _ACTION_STATE_RULES:
        if prefix in prefixes:
            return set(states)
    return set()


def _derive_expected_states(
    page_id: str, blueprint_doc: dict[str, Any], root: Path
) -> set[str]:
    """Derive the expected state set for a page (PR2 state pruning, C scheme).

    expected = page-template expected_states (looked up by page.template.id in
    page-template-registry) UNION action-inferred states (semantic id prefix
    rule library) UNION API-type-inferred states. Returns an empty set when no
    template expected_states are declared and no actions/APIs match the rules
    (state_complete then degrades to the owner+lifecycle-only check).
    """
    page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
    expected: set[str] = set()

    # 1. Template expected_states baseline (by page.template.id).
    template = page.get("template")
    template_id = template.get("id") if isinstance(template, dict) else None
    if isinstance(template_id, str) and template_id and not _is_todo(template_id):
        template_registry = _load_json(root.joinpath(*Path(PAGE_TEMPLATE_REGISTRY_PATH).parts))
        if isinstance(template_registry, dict):
            for tmpl in template_registry.get("templates", []) or []:
                if isinstance(tmpl, dict) and tmpl.get("id") == template_id:
                    for state in tmpl.get("expected_states", []) or []:
                        if isinstance(state, str) and state:
                            expected.add(state)
                    break

    # 2. Action-inferred states (semantic id prefix rule library).
    for action_entry in page.get("actions", []) or []:
        if not isinstance(action_entry, dict):
            continue
        action_id = blueprint_action_id(action_entry)
        if action_id:
            expected |= _action_required_states(action_id)

    # 3. API-type-inferred states (secondary signal).
    for row in _extract_page_api_rows(blueprint_doc):
        rtype = str(row.get("type") or "").strip().lower()
        if rtype in _API_TYPE_STATES:
            expected |= set(_API_TYPE_STATES[rtype])

    return expected


class PageSpecError(ValueError):
    """Raised when page-spec derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PageSpecError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PageSpecError(f"{path} 根节点必须是对象")
    return value


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise PageSpecError("blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 页面 spec 绑定蓝图")


def _is_todo(value: Any) -> bool:
    if not isinstance(value, str):
        return True
    stripped = value.strip()
    return not stripped or stripped.upper().startswith("TODO")


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PageSpecError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise PageSpecError("document-contracts.json 根节点必须是对象")
    return contracts


def _screen_blueprint_pages(root: Path) -> dict[str, dict[str, Any]]:
    """Return {page_id: blueprint_document} for every Screen Blueprint."""
    directory = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not directory.is_dir():
        return {}
    pages: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.yaml")):
        document = _load_json(path)
        if not isinstance(document, dict):
            continue
        page = document.get("page")
        if not isinstance(page, dict):
            continue
        page_id = page.get("id")
        if isinstance(page_id, str) and page_id:
            pages[page_id] = document
    return pages


def _load_application_surface_registry(root: Path) -> list[dict[str, Any]] | None:
    """Load the application-surface-registry if present.

    Returns ``None`` when the registry is absent (opt-in). Returns the raw
    ``surfaces`` list when present. The registry is the second denominator for
    the Page Spec coverage gate (GAP-POM-001): every declared page-kind surface
    must map to a Screen Blueprint and a page-readiness entry.
    """
    registry = _load_json(root.joinpath(*Path(APPLICATION_SURFACE_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return None
    surfaces = registry.get("surfaces")
    if not isinstance(surfaces, list):
        return None
    return surfaces


def _check_surface_coverage(
    registry_pages: dict[str, dict[str, Any]],
    surfaces: list[dict[str, Any]],
    blueprint_pages: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    """Dual-denominator coverage check (GAP-POM-001).

    In addition to the Screen Blueprint -> page-readiness coverage checked by
    ``_check_coverage``, the application-surface-registry declares the
    project-wide application surface denominator. Every surface of kind=page
    must be mapped to a concrete Screen Blueprint page (the owner gives the
    ``page_id``); non-page surfaces must carry a ``disposition`` explaining
    where they live. The Page Spec gate does NOT auto-create pages from
    surfaces - it only verifies the mapping exists.
    """
    for surface in surfaces:
        if not isinstance(surface, dict):
            continue
        sid = surface.get("id", "<unknown>")
        kind = surface.get("kind")
        if kind == "page":
            page_id = surface.get("page_id")
            if not isinstance(page_id, str) or not page_id:
                errors.append(
                    f"应用面 {sid} kind=page 但缺少 page_id 映射 - 须由 Owner 明确对应到 Screen Blueprint"
                )
                continue
            if page_id not in blueprint_pages:
                errors.append(
                    f"应用面 {sid} 映射的页面 {page_id} 没有对应 Screen Blueprint"
                )
                continue
            if page_id not in registry_pages:
                errors.append(
                    f"应用面 {sid} 映射的页面 {page_id} 缺少 page-readiness 条目"
                )
                continue
            status = registry_pages[page_id].get("status")
            if status not in _READY_STATUSES:
                errors.append(
                    f"应用面 {sid} 映射的页面 {page_id} status={status} 未达成 READY/CONDITIONAL"
                )
        elif kind in ("non_page", "widget", "api", "external_link"):
            disposition = surface.get("disposition")
            if not isinstance(disposition, str) or not disposition.strip():
                errors.append(
                    f"应用面 {sid} kind={kind} 但缺少 disposition - 须说明非页面处置方式"
                )


def _page_keyed_slice(root: Path, relative: str, list_field: str) -> dict[str, list[dict[str, Any]]]:
    """Load a page-level registry and group its entries by ``page_id``.

    Returns ``{page_id: [entry, ...]}``. Entries without a page_id are skipped
    (they are not renderable as a per-page slice). Absent registry -> ``{}``
    (the MD section then falls back to TODO + "无本页条目"). Used by the PR4
    sections §1/§13/§14/§15/§17/§10, which all bind a page_id on each entry.
    """
    registry = _load_json(root.joinpath(*Path(relative).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for entry in registry.get(list_field, []) or []:
        if not isinstance(entry, dict):
            continue
        page_id = entry.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(entry)
    return slice_map


def _load_page_facts(root: Path) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Aggregate per-page facts from the existing registries for §5-§8 derivation.

    Returns {"component": {page_id: [...]}, "state": {...}, "data": {...},
    "interaction": {...}}. The ``interaction`` slice is present ONLY when
    interaction-contract-registry is adopted (opt-in); its absence means §4 shows
    the "not adopted" note. A registry that is absent simply yields no rows for
    its sections (they fall back to the TODO placeholder + a "no entries" note) -
    absence is NOT an error (opt-in factsources). §0 anti-臆想: a section is
    filled only when the registry actually holds rows for that page; otherwise
    it stays TODO. We bind stable IDs, never copy the factsource body (附录B).

    PR3 item 10: each ``data`` row also carries ``field_details`` (field_id +
    business_meaning + type + nullable + unit/precision from
    field-semantic-registry) and a ``has_field_detail`` flag (§6 field明细
    rendered and not all TODO) - §6 now renders field明细, not just a field count.

    PR1: observability requirements are loaded and grouped by page_id for §12.
    """
    facts: dict[str, dict[str, list[dict[str, Any]]]] = {
        "component": {},
        "state": {},
        "data": {},
    }

    # PR4: load the 6 page-level registries bound to §1/§13/§14/§15/§17/§10.
    # Each is grouped by page_id so the MD renderer can take the per-page slice.
    # Absent registry (first prepare pass, or not yet produced) -> empty dict ->
    # the section falls back to TODO + "无本页条目" (same as §5/§6/§8 with no rows).
    facts["business_contract"] = _page_keyed_slice(root, BP_BUSINESS_CONTRACT_PATH, "contracts")
    facts["fixture"] = _page_keyed_slice(root, FIXTURE_PLAN_PATH, "fixtures")
    facts["boundary"] = _page_keyed_slice(root, IMPLEMENTATION_BOUNDARY_PATH, "boundaries")
    facts["negative_constraint"] = _page_keyed_slice(root, NEGATIVE_CONSTRAINT_PATH, "constraints")
    facts["issue"] = _page_keyed_slice(root, ISSUE_REGISTER_PATH, "issues")
    facts["business_rule"] = _page_keyed_slice(root, BUSINESS_RULE_REGISTRY_PATH, "rules")
    # PR1: observability requirements grouped by scope_id where scope=page.
    facts["observability"] = _observability_by_page(root)
    # PR2: security requirements grouped by scope_id where scope=page.
    facts["security"] = _security_by_page(root)
    # PR3: i18n requirements grouped by scope_id where scope=page.
    facts["i18n"] = _i18n_by_page(root)
    # PR4: a11y requirements grouped by scope_id where scope=page.
    facts["a11y"] = _a11y_by_page(root)
    # PR7: gap checklist grouped by page_id for §21.
    facts["gap_checklist"] = _gap_checklist_by_page(root)
    # Permission registry bound to §9 (page-level + global slices).
    facts["permission"], facts["permission_by_page"] = _permission_slices(root)

    # §5 component: reuse the gate's collector + registered-id definition.
    component_registry = _load_json(root.joinpath(*Path(COMPONENT_REGISTRY_PATH).parts))
    component_entries: dict[str, dict[str, Any]] = {}
    if isinstance(component_registry, dict):
        for entry in component_registry.get("components", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("capability_id"), str):
                component_entries[entry["capability_id"]] = entry
    if collect_component_demand is not None and _registered_ids is not None:
        try:
            capabilities, patterns = _registered_ids(root)
            demand = collect_component_demand(root)
        except Exception:  # noqa: BLE001 - defensive: a malformed registry must not crash the view
            capabilities, patterns, demand = set(), set(), []
        for row in demand:
            page_id = row.get("page_id")
            ref = row.get("component_ref", "")
            if not isinstance(page_id, str) or not page_id:
                continue
            registered = ref in patterns if ref.startswith("PATTERN.") else ref in capabilities
            entry = component_entries.get(ref, {})
            facts["component"].setdefault(page_id, []).append(
                {
                    "region_id": row.get("region_id", ""),
                    "component_ref": ref,
                    "registered": registered,
                    "spec_source": entry.get("spec_source", ""),
                    "self_built_spec_url": entry.get("self_built_spec_url", ""),
                    "vendor_api_ref": entry.get("vendor_api_ref", []),
                    "stability": entry.get("stability", ""),
                    "anti_patterns": entry.get("anti_patterns", []),
                }
            )

    # §7 api is NOT read here: it comes from the page's own screen-blueprint
    # ``page.api_requirements`` (see _extract_page_api_rows), which is per-page and
    # avoids the api-requirement-registry id-pattern inconsistency (upstream bug #3).

    # §8 state: filter state-ownership-matrix by page_id (schema is loose; the
    # governance producer already stamps page_id per state row).
    state_registry = _load_json(root.joinpath(*Path(STATE_OWNERSHIP_PATH).parts))
    if isinstance(state_registry, dict):
        for state in state_registry.get("states", []) or []:
            if not isinstance(state, dict):
                continue
            page_id = state.get("page_id")
            if not isinstance(page_id, str) or not page_id:
                continue
            facts["state"].setdefault(page_id, []).append(
                {
                    "state_id": state.get("state_id", "TODO"),
                    "category": state.get("category", "TODO"),
                    "owner": state.get("owner", ""),
                    "lifecycle": state.get("lifecycle", ""),
                    "isolation_key": state.get("isolation_key", ""),
                    "persistence_boundary": state.get("persistence_boundary", ""),
                    "derived_from": state.get("derived_from", []),
                    "max_size_estimate": state.get("max_size_estimate", ""),
                    "memoization_scope": state.get("memoization_scope", ""),
                    "recovery_point": state.get("recovery_point", False),
                }
            )

    # §6 data: filter data-model-registry by page_id; resolve field TODO-ness
    # against the field-semantic-registry (a field still on a TODO placeholder
    # means the page's data semantics are NOT complete). PR3 item 10: each model
    # also carries its field-level detail (field_id + business_meaning + type +
    # nullable + unit/precision) so §6 renders field明细, not just a field count.
    # PR3 item 14: has_field_detail marks that the §6 field detail is rendered
    # with at least one non-TODO field (data_complete now requires it).
    data_registry = _load_json(root.joinpath(*Path(DATA_MODEL_PATH).parts))
    field_registry = _load_json(root.joinpath(*Path(FIELD_SEMANTIC_PATH).parts))
    field_sem_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(field_registry, dict):
        for field in field_registry.get("fields", []) or []:
            if isinstance(field, dict) and isinstance(field.get("id"), str):
                field_sem_by_id[field["id"]] = field
    if isinstance(data_registry, dict):
        for model in data_registry.get("models", []) or []:
            if not isinstance(model, dict):
                continue
            page_id = model.get("page_id")
            if not isinstance(page_id, str) or not page_id or page_id.startswith("TODO"):
                continue
            model_fields = model.get("fields", []) or []
            field_count = len(model_fields)
            fields_complete = bool(model_fields)
            field_details: list[dict[str, Any]] = []
            for ref in model_fields:
                if not isinstance(ref, dict):
                    continue
                fid = ref.get("field_id", "")
                sem = field_sem_by_id.get(fid) or {}
                detail = {
                    "field_id": fid or "TODO",
                    "business_meaning": sem.get("business_meaning", "TODO"),
                    "type": sem.get("type", "TODO"),
                    "nullable": sem.get("nullable"),
                    "sensitivity": sem.get("sensitivity", ""),
                    "unit": sem.get("unit", ""),
                    "precision": sem.get("precision", ""),
                }
                field_details.append(detail)
                if sem is None or _is_todo(sem.get("business_meaning")) or _is_todo(sem.get("type")):
                    fields_complete = False
            # has_field_detail: §6 field明细 rendered AND not all TODO (at least
            # one field carries a real business_meaning/type from the registry).
            has_field_detail = bool(field_details) and any(
                not _is_todo(fd.get("business_meaning")) or not _is_todo(fd.get("type"))
                for fd in field_details
            )
            facts["data"].setdefault(page_id, []).append(
                {
                    "id": model.get("id", "TODO"),
                    "layer": model.get("layer", "TODO"),
                    "source_requirement_id": model.get("source_requirement_id", ""),
                    "field_count": field_count,
                    "fields_complete": fields_complete,
                    "has_field_detail": has_field_detail,
                    "field_details": field_details,
                    "immutability": model.get("immutability", ""),
                    "transform_function": model.get("transform_function", ""),
                    "mapping_rules": model.get("mapping_rules", []),
                }
            )

    # §4 interaction (PR3 item 9): aggregate interaction-contract-registry by
    # scope.page_id so §4 can render an action -> INTERACTION.* binding table.
    # The slice key is present ONLY when the registry is adopted (opt-in via file
    # presence); absent registry -> key absent -> §4 shows "not adopted".
    interaction_registry = _load_json(root.joinpath(*Path(INTERACTION_REGISTRY_PATH).parts))
    if isinstance(interaction_registry, dict):
        facts["interaction"] = {}
        for inter in interaction_registry.get("interactions", []) or []:
            if not isinstance(inter, dict):
                continue
            scope = inter.get("scope")
            if not isinstance(scope, dict):
                continue
            page_id = scope.get("page_id")
            if not isinstance(page_id, str) or not page_id:
                continue
            trigger = inter.get("trigger")
            trigger_desc = "TODO"
            if isinstance(trigger, dict):
                ttype = str(trigger.get("type") or "").strip()
                target = str(trigger.get("target") or "").strip()
                if ttype and target:
                    trigger_desc = f"{ttype} ({target})"
                elif ttype:
                    trigger_desc = ttype
            facts["interaction"].setdefault(page_id, []).append(
                {
                    "id": inter.get("id", "TODO"),
                    "action_id": inter.get("action_id", "TODO"),
                    "trigger": trigger_desc,
                    "status": inter.get("status", "TODO"),
                    "interaction_mode": inter.get("interaction_mode", ""),
                    "feedback": inter.get("feedback", {}),
                    "debounce_ms": inter.get("debounce_ms", 0),
                    "abort_on_retrigger": inter.get("abort_on_retrigger", False),
                    "platform_inputs": inter.get("platform_inputs", []),
                    "vendor_api_ref": inter.get("vendor_api_ref", []),
                }
            )
    return facts


def _security_by_page(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load security-requirements.yaml and group rows by scope=page scope_id.

    Mirrors _observability_by_page for PR2 security. Only ``scope=page`` rows are
    rendered in the per-page spec §12; other scopes are summarized in a note.
    """
    registry = _load_json(root.joinpath(*Path(SECURITY_REQUIREMENTS_PATH).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for entry in registry.get("requirements", []) or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("scope")) != "page":
            continue
        page_id = entry.get("scope_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(entry)
    return slice_map


def _observability_by_page(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load observability-requirements.yaml and group rows by scope=page scope_id.

    Only requirements whose ``scope`` is ``page`` are rendered in the per-page spec
    §12. Other scopes (component / api / shared / feature / app) are summarized
    in a note. Absent registry -> {}.
    """
    registry = _load_json(root.joinpath(*Path(OBSERVABILITY_REQUIREMENTS_PATH).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for entry in registry.get("requirements", []) or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("scope")) != "page":
            continue
        page_id = entry.get("scope_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(entry)
    return slice_map


def _i18n_by_page(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load i18n-requirements.yaml and group rows by scope=page scope_id.

    Mirrors _observability_by_page for PR3 i18n. Only ``scope=page`` rows are
    rendered in the per-page spec §12; other scopes are summarized in a note.
    """
    registry = _load_json(root.joinpath(*Path(I18N_REQUIREMENTS_PATH).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for entry in registry.get("requirements", []) or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("scope")) != "page":
            continue
        page_id = entry.get("scope_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(entry)
    return slice_map


def _a11y_by_page(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load a11y-requirements.yaml and group rows by scope=page scope_id.

    Mirrors _observability_by_page for PR4 a11y. Only ``scope=page`` rows are
    rendered in the per-page spec §12; other scopes are summarized in a note.
    """
    registry = _load_json(root.joinpath(*Path(A11Y_REQUIREMENTS_PATH).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for entry in registry.get("requirements", []) or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("scope")) != "page":
            continue
        page_id = entry.get("scope_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(entry)
    return slice_map


def _gap_checklist_by_page(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load frontend-gap-checklist.yaml and group items by page_id.

    PR7: each checklist item carries a ``page_id``; the per-page spec §21 renders
    the items for that page in a decision table. Absent registry -> {} (opt-in).
    """
    registry = _load_json(root.joinpath(*Path(GAP_CHECKLIST_PATH).parts))
    if not isinstance(registry, dict):
        return {}
    slice_map: dict[str, list[dict[str, Any]]] = {}
    for item in registry.get("items", []) or []:
        if not isinstance(item, dict):
            continue
        page_id = item.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        slice_map.setdefault(page_id, []).append(item)
    return slice_map


def _permission_slices(root: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Return (global_rows, page_map) from permission-registry.yaml (opt-in).

    global_rows = 无 page_id 的全局权限条目（作用于所有页）；page_map =
    {page_id: [有 page_id 的页面级条目]}。Absent registry -> ([], {}).
    """
    registry = _load_json(root.joinpath(*Path(PERMISSION_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return [], {}
    global_rows: list[dict[str, Any]] = []
    page_map: dict[str, list[dict[str, Any]]] = {}
    for c in registry.get("capabilities", []) or []:
        if not isinstance(c, dict):
            continue
        page_id = c.get("page_id")
        if isinstance(page_id, str) and page_id:
            page_map.setdefault(page_id, []).append(c)
        else:
            global_rows.append(c)
    return global_rows, page_map


def _interaction_coverage(root: Path) -> dict[str, bool] | None:
    """Return {page_id: True} for pages with APPROVED interaction coverage, or
    ``None`` when interaction-contract-registry is absent (not adopted).

    An empty dict means the registry IS adopted but no page is covered (every
    page is then interaction_complete=False, not null). The caller uses ``None``
    to mean "not adopted -> not_applicable (null)", distinct from "adopted but
    uncovered -> False". If adopted, a page is complete only if the registry has
    at least one APPROVED interaction for it - the interaction-contract gate
    already enforces triggers, so here we only check the page has any APPROVED
    entry.
    """
    registry = _load_json(root.joinpath(*Path(INTERACTION_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return None  # absent -> not adopted -> caller treats as null
    covered: set[str] = set()
    for interaction in registry.get("interactions", []) or []:
        if not isinstance(interaction, dict):
            continue
        if interaction.get("status") in _READY_STATUSES:
            scope = interaction.get("scope")
            if isinstance(scope, dict) and isinstance(scope.get("page_id"), str):
                covered.add(scope["page_id"])
    return {page_id: True for page_id in covered}


def _derive_composition_complete(blueprint_doc: dict[str, Any]) -> bool:
    """Derive composition_complete from a screen-blueprint (mirrors SCREEN_BLUEPRINT_NOT_READY)."""
    page = blueprint_doc.get("page")
    if not isinstance(page, dict):
        return False
    template = page.get("template")
    template_id = template.get("id") if isinstance(template, dict) else None
    if _is_todo(template_id):
        return False
    regions = page.get("regions")
    if not isinstance(regions, list) or not regions:
        return False
    return True


def _contract_state(row: dict[str, Any]) -> bool | None:
    """Whether a §7 API row's contract_id is bound.

    Returns True when a real contract id is declared, False when a contract_id
    is declared but still TODO/PENDING (not yet bound), and None when the row
    carries no contract_id field at all (the source does not track contract
    binding - callers degrade to the status-only check).
    """
    cid = row.get("contract_id")
    if cid is None:
        return None
    text = str(cid).strip()
    if not text:
        return None
    upper = text.upper()
    if upper.startswith("TODO") or upper == "PENDING":
        return False
    return True


def _api_row_complete(row: dict[str, Any]) -> bool:
    """Whether a single §7 API row satisfies the tightened api_complete.

    Branches by request type (template §7). All types require status=ACCEPTED.
    When a contract_id is declared it must be a real binding (non-empty, non
    PENDING/TODO); when the source carries no contract_id field the row degrades
    to the status-only check (don't false-positive on data the source doesn't
    track). export/async_task/file additionally want a contract binding, but the
    same data-availability escape applies.
    """
    if row.get("status") != "ACCEPTED":
        return False
    rtype = str(row.get("type") or "").strip().upper()
    cs = _contract_state(row)
    if rtype == "QUERY":
        # query: status=ACCEPTED; if a contract_id is declared it must be bound.
        return cs is not False
    # export / async_task / file / command / realtime / unknown: contract
    # completeness judged per type. Declared contract must be bound; no
    # contract_id field -> degrade to status=ACCEPTED.
    return cs is not False


def _derive_readiness(
    page_id: str,
    blueprint_doc: dict[str, Any],
    interaction_cov: dict[str, bool] | None,
    facts: dict[str, dict[str, list[dict[str, Any]]]] | None = None,
    expected_states: set[str] | None = None,
) -> dict[str, bool | None]:
    """Derive the readiness values for a page (three-state: bool|null).

    composition/component/api/data/state are DERIVED (bool). interaction_complete
    is three-state: null when interaction-registry is absent (not adopted),
    False when adopted but the page is uncovered, True when covered.
    scene_denominator_complete is null (no machine source - human attest, §2).
    The remaining dimensions (business/permission/nonfunctional/test_material/
    implementation_boundary) have no machine-derivable source today and stay
    False for the human to confirm. The gate checks coverage + final_status:
    READY requires every NON-NULL dimension True (null = not_applicable, does
    not block); a page with False booleans is DRAFT (not READY) until confirmed.

    PR2: state_complete is tightened to (has state rows) AND (every row owner
    non-empty) AND (every row lifecycle non-empty) AND (page.states ⊇ expected).
    ``expected`` is the pruned state set (template expected_states union
    action/API-inferred states); a missing expected state blocks state_complete.
    """
    values: dict[str, bool | None] = {dim: False for dim in READINESS_DIMENSIONS}
    values["scene_denominator_complete"] = None  # no machine source (§2)
    values["composition_complete"] = _derive_composition_complete(blueprint_doc)
    # interaction_complete: null when interaction-registry absent (not adopted);
    # when adopted, True if the page has APPROVED coverage else False.
    if interaction_cov is None:
        values["interaction_complete"] = None
    else:
        values["interaction_complete"] = interaction_cov.get(page_id, False)

    if facts:
        component_rows = facts.get("component", {}).get(page_id, [])
        values["component_complete"] = bool(component_rows) and all(r.get("registered") for r in component_rows)

        # §7/api_complete derives from the page's own blueprint api_requirements
        # (not the api-requirement-registry - upstream bug #3 id-pattern mismatch).
        # Tightened: status=ACCEPTED AND (declared contract_id must be bound).
        api_rows = _extract_page_api_rows(blueprint_doc)
        values["api_complete"] = bool(api_rows) and all(_api_row_complete(r) for r in api_rows)

        data_rows = facts.get("data", {}).get(page_id, [])
        # PR3 item 14: data_complete now also requires the §6 field明细 to be
        # rendered with non-TODO content (has_field_detail), not just that the
        # model exists with non-TODO fields.
        values["data_complete"] = (
            bool(data_rows)
            and all(r.get("fields_complete") for r in data_rows)
            and all(r.get("has_field_detail") for r in data_rows)
        )

        # §8/state_complete tightened (PR2): rows exist + every owner non-empty +
        # every lifecycle non-empty + page.states covers expected.
        state_rows = facts.get("state", {}).get(page_id, [])
        owners_ok = all(
            isinstance(r.get("owner"), str) and bool(r.get("owner", "").strip()) for r in state_rows
        )
        lifecycle_ok = all(
            isinstance(r.get("lifecycle"), str) and bool(r.get("lifecycle", "").strip()) for r in state_rows
        )
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_states = {str(s) for s in (page.get("states", []) or []) if isinstance(s, str)}
        expected = expected_states or set()
        covers_expected = expected <= page_states
        values["state_complete"] = bool(state_rows) and owners_ok and lifecycle_ok and covers_expected
        # §9/permission_complete: 本页有 ≥1 条非废弃的页面级权限条目。
        permission_page = facts.get("permission_by_page", {}).get(page_id, [])
        values["permission_complete"] = any(
            r.get("status") not in {"DEPRECATED", "SUPERSEDED"} for r in permission_page
        )
    return values


def _readiness_block(values: dict[str, bool | None], unresolved_p0: int, unresolved_p1: int) -> dict[str, Any]:
    return {
        **values,
        "unresolved_p0": unresolved_p0,
        "unresolved_p1": unresolved_p1,
    }


def _md_cell(value: Any, placeholder: str = "TODO") -> str:
    """Render a markdown table cell with empty-value fallback.

    A None / empty / whitespace-only value falls back to ``placeholder`` so a row
    never silently collapses an empty cell. Used by the §7 API table (and any
    other bound table) so partial data still renders a well-formed row.
    """
    if value is None:
        return placeholder
    text = str(value).strip()
    return text if text else placeholder


def _extract_page_api_rows(blueprint_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract §7 API rows from the page's own screen-blueprint ``api_requirements``.

    The screen-blueprint schema leaves ``api_requirements`` unconstrained, so the
    field is dual-shape in practice: a list of ID strings (``API_REQ.X``) OR a
    list of objects (``{id, operation_id, method, path, classification/type,
    contract_id, source.page, status}``). This normalizes both into rows with
    keys id/type/operation_id/method/path/status/contract_id for the §7 table and
    the tightened ``api_complete`` readiness check. Per upstream bug #1, §7 binds
    the page's own blueprint IDs (not the api-requirement-registry, which has an
    id-pattern inconsistency - bug #3). ``contract_id`` is None when the entry
    carries no contract binding (string-form entries never carry one).
    """
    page = blueprint_doc.get("page") if isinstance(blueprint_doc.get("page"), dict) else {}
    raw = page.get("api_requirements")
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, str):
            if entry.strip():
                rows.append({
                    "id": entry, "type": "", "operation_id": "",
                    "method": "", "path": "", "status": "", "contract_id": None,
                })
        elif isinstance(entry, dict):
            rows.append({
                "id": str(entry.get("id") or ""),
                # Prefer `type`, fall back to `classification` (MASTer uses both).
                "type": str(entry.get("type") or entry.get("classification") or ""),
                "operation_id": str(entry.get("operation_id") or ""),
                "method": str(entry.get("method") or ""),
                "path": str(entry.get("path") or ""),
                "status": str(entry.get("status") or ""),
                # contract_id may be absent (None) - source doesn't track binding.
                "contract_id": entry.get("contract_id"),
            })
    return rows


def _render_page_spec_md(
    page_id: str,
    blueprint_doc: dict[str, Any],
    readiness: dict[str, Any],
    facts: dict[str, dict[str, list[dict[str, Any]]]] | None = None,
    root: Path | None = None,
) -> str:
    """Render the per-page spec MD view as the FULL template skeleton.

    Every section §0-§21 + 附录A/B/C is rendered so a developer/AI never sees a
    section gap. Three tiers, per template 附录B ("只引用/绑定 ID，不重写正文"):

      derived     - backed by a per-page factsource this compiler reads
                    (screen-blueprint, page-readiness-registry): §3/§18.
      bound       - §5/§6/§7/§8 now BIND the real stable IDs aggregated from the
                    component/api/state/data registries by ``_load_page_facts``
                    (rendered as ID tables, never the factsource body). When the
                    registry has no rows for this page, the section falls back to
                    a TODO placeholder + a "no entries" note - it is NOT omitted.
      placeholder - a section with no derivable data yet renders an explicit
                    TODO row / guidance note instead of being omitted.

    The MD is a compiled view (never a compiler input). It carries the real
    repo paths §14 needs (which 10_planned forbids) because it lives at
    30_generated, not 10_planned.
    """
    page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
    template_id = (page.get("template") or {}).get("id", "TODO") if isinstance(page.get("template"), dict) else "TODO"
    states = page.get("states", []) or []
    # PR-06: sort actions by (group, order) for stable rendering.
    action_entries = [a for a in (page.get("actions") or []) if isinstance(a, dict)]
    action_entries.sort(key=lambda a: (a.get("group") or "", a.get("order") or 0))
    actions = [blueprint_action_id(a) for a in action_entries]
    actions = [a for a in actions if a]
    regions = [r.get("id") for r in (page.get("regions") or []) if isinstance(r, dict) and r.get("id")]
    facts = facts or {"component": {}, "state": {}, "data": {}}
    component_rows = facts.get("component", {}).get(page_id, [])
    api_rows = _extract_page_api_rows(blueprint_doc)
    # PR5: enrich §7 rows with api-requirement-registry lifecycle governance fields.
    if root is not None:
        api_registry = _load_json(root.joinpath(*Path(API_REQUIREMENT_PATH).parts))
        api_meta: dict[str, dict[str, Any]] = {}
        if isinstance(api_registry, dict):
            for req in api_registry.get("requirements", []) or []:
                if isinstance(req, dict) and isinstance(req.get("id"), str):
                    api_meta[req["id"]] = req
        for row in api_rows:
            meta = api_meta.get(row.get("id", ""), {})
            row.setdefault("contract_drift_status", meta.get("contract_drift_status", ""))
            row.setdefault("api_lifecycle", meta.get("api_lifecycle", ""))
            row.setdefault("migration_path", meta.get("migration_path", ""))
    state_rows = facts.get("state", {}).get(page_id, [])
    data_rows = facts.get("data", {}).get(page_id, [])
    # PR3 item 9: §4 interaction slice. The key is present ONLY when the
    # interaction-contract-registry is adopted (opt-in); None -> "not adopted".
    interaction_slice = facts.get("interaction")
    interaction_adopted = interaction_slice is not None
    interaction_rows = interaction_slice.get(page_id, []) if interaction_adopted else []
    # PR4: per-page slices for §1/§13/§14/§15/§17/§10. Each slice is {page_id:
    # [entries]}; an empty list -> the section renders a TODO + "无本页条目" note.
    business_contract_rows = facts.get("business_contract", {}).get(page_id, [])
    fixture_rows = facts.get("fixture", {}).get(page_id, [])
    boundary_rows = facts.get("boundary", {}).get(page_id, [])
    negative_constraint_rows = facts.get("negative_constraint", {}).get(page_id, [])
    issue_rows = facts.get("issue", {}).get(page_id, [])
    business_rule_rows = facts.get("business_rule", {}).get(page_id, [])

    # PR7: gap checklist slice for §21.
    gap_rows = facts.get("gap_checklist", {}).get(page_id, [])

    def _fmt(items: list[str]) -> str:
        return ", ".join(f"`{i}`" for i in items) or "TODO"

    lines = [
        f"# Page Tech Spec：{page_id}",
        "",
        "> 本文档是编译视图（由 compile_frontend_page_spec.py 从 page-readiness-registry.yaml + 既有 factsource 生成）。",
        "> 机器可读的就绪度事实源是 page-readiness-registry.yaml；本 MD 仅供人/AI 阅读，不作为其他 compiler 的输入。",
        "> 全章节骨架 §0-§20 完整渲染；`（引用）`章节绑定既有 factsource 的稳定 ID、不重写其正文（模板附录B），",
        "> `（占位）`章节暂无派生数据、以 TODO/引导注记占位——章节必须保留，不得删除。",
        "",
        "## 0. 权威来源与反臆想约束",
        "",
        "- 只允许记录：已发布业务事实、已接受 Delta、已批准注册表、已接受 API 契约、核验代码事实、已批准工程决策。",
        "- 禁止 AI 臆想；未支持内容必须登记为 UNRESOLVED/PROPOSED/BLOCKED，不得伪装成已确认事实。",
        "- 关键结论须绑定 source_refs（BP/Hard Spec/Registry 的稳定 ID）。",
        "",
    ]
    # §1 BP-business-contract (PR4): render the per-page contract slice from
    # bp-business-contract.yaml. No entry for the page -> TODO + "无本页条目".
    if business_contract_rows:
        contract = business_contract_rows[0]
        goals = contract.get("business_goal") or []
        actors = contract.get("actors") or []
        primary = contract.get("primary_task") or []
        secondary = contract.get("secondary_tasks") or []
        scope_in = contract.get("scope_in") or []
        scope_out = contract.get("scope_out") or []
        tasks = primary + ([f"（次要）{t}" for t in secondary] if secondary else [])
        scope = scope_in + ([f"（排除）{o}" for o in scope_out] if scope_out else [])
        lines.extend([
            "## 1. 页面业务合同（引用 bp-business-contract）",
            "",
            f"> 本页业务合同绑定 `{page_id}`"
            f"（bp-business-contract.yaml 按 page_id 取；business_goal/actors/任务/范围）。",
            "",
            "| 项 | 内容 | 状态 |",
            "|---|---|---|",
            f"| 页面业务目标 | {', '.join(goals) or 'TODO'} | {contract.get('status', 'TODO')} |",
            f"| 用户与权限角色 | {', '.join(actors) or 'TODO'} | {contract.get('status', 'TODO')} |",
            f"| 主要/次要任务 | {', '.join(tasks) or 'TODO'} | {contract.get('status', 'TODO')} |",
            f"| 范围与排除项 | {', '.join(scope) or 'TODO'} | {contract.get('status', 'TODO')} |",
        ])
    else:
        lines.extend([
            "## 1. 页面业务合同（引用 bp-business-contract）",
            "",
            "> bp-business-contract 暂无本页条目 - 业务目标/Actor/任务/范围须来自 BP Blueprint 稳定 ID（template §1）。",
            "",
            "| 项 | 内容 | 状态 |",
            "|---|---|---|",
            "| 页面业务目标 | TODO | UNRESOLVED |",
            "| 用户与权限角色 | TODO | UNRESOLVED |",
            "| 主要/次要任务 | TODO | UNRESOLVED |",
            "| 范围与排除项 | TODO | UNRESOLVED |",
        ])
    lines.extend([
        "",
        "## 2. 页面场景分母（人工 attest）",
        "",
        "> §2 scene denominator：readiness 维度 scene_denominator_complete 默认 null（not_applicable），",
        "> 由人工 attest。落地前本页须在此显式登记 LOADING/EMPTY/ERROR/FORBIDDEN/... 等场景的适用性（template §2）。",
        "",
        "| Scene ID | 渲染状态 | source_refs | 状态 |",
        "|---|---|---|---|",
        "| `SCENE.<PAGE>.READY` | ready | TODO | UNRESOLVED |",
        "",
        "## 3. 页面构图（引用 Screen Blueprint）",
        "",
        f"- Page Template：`{template_id}`（见 screen-blueprints/{page_id}.yaml）",
        f"- Regions：{_fmt(regions)}",
        f"- States：{_fmt(states)}",
        f"- Actions：{_fmt(actions)}",
    ])
    # PR-07: render modal overview inside §3.
    modals = [m for m in (page.get("modals") or []) if isinstance(m, dict) and m.get("id")]
    if modals:
        lines.append("- Modals：")
        for modal in modals:
            modal_id = modal.get("id", "TODO")
            trigger = modal.get("trigger_action") or "TODO"
            modal_actions = [
                blueprint_action_id(a)
                for a in modal.get("actions", []) or []
                if isinstance(a, dict)
            ]
            modal_actions = [a for a in modal_actions if a]
            lines.append(
                f"  - `{modal_id}`（trigger: `{trigger}`）actions: {_fmt(modal_actions)}"
            )
    lines.extend([
        "",
        "## 4. 动作与交互（引用 interaction-contract-registry）",
        "",
    ])
    if not interaction_adopted:
        # Registry absent -> opt-in not adopted. interaction_complete is null
        # (not_applicable) so the attest cross-check skips this section.
        lines.extend([
            "> interaction-contract-registry 未启用 - interaction governance not adopted。",
            "> 启用后本节按 page_id 渲染 Action -> `INTERACTION.*` 绑定表（trigger / status）。",
            "",
        ])
    elif interaction_rows:
        lines.extend([
            "> 本页 Action -> INTERACTION 绑定（从 interaction-contract-registry 按 scope.page_id 取）；",
            "> 每个 Action 的触发方式绑定 `INTERACTION.*` ID，trigger/status/mode/platform/debounce 见下表。",
            "",
            "| Action ID | INTERACTION ID | trigger | mode | inputs | debounce | abort | vendor API refs | feedback | 状态 |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ])
        for r in interaction_rows:
            def _fb_cell(feedback):
                if not isinstance(feedback, dict):
                    return "-"
                active = [k for k, v in feedback.items() if v]
                return ", ".join(active) or "-"
            vendor_refs = ", ".join(f"[{i+1}]" for i in range(len(r.get("vendor_api_ref", [])))) or "-"
            lines.append(
                f"| `{_md_cell(r['action_id'])}` | `{_md_cell(r['id'])}` | "
                f"{_md_cell(r['trigger'])} | {_md_cell(r['interaction_mode'])} | "
                f"{_fmt(r.get('platform_inputs', []))} | {r.get('debounce_ms', 0)}ms | "
                f"{'✓' if r.get('abort_on_retrigger') else '✗'} | {vendor_refs} | {_fb_cell(r.get('feedback'))} | {_md_cell(r['status'])} |"
            )
    else:
        # Adopted but no interactions for this page -> honest TODO placeholder.
        lines.extend([
            "> interaction-contract-registry 已启用，但本页暂无 INTERACTION 绑定条目。",
            "",
            "| Action ID | INTERACTION ID | trigger | 状态 |",
            "|---|---|---|---|",
            "| TODO | TODO | TODO | UNRESOLVED |",
        ])
    lines.extend([
        "",
        "## 5. 组件、Pattern 与专业能力绑定",
        "",
    ])
    if component_rows:
        lines.extend([
            "> 本页组件需求已绑定 component-registry / pattern-registry 的稳定 ID（registered=是否已注册）；未注册项须先登记或走 Component Gap，禁止自造组件。",
            "> spec_source/vendor_api_ref/stability/anti_patterns 来自 component-registry 的双路径治理。",
            "",
            "| Region | Component/Pattern ID | 已注册 | spec_source | stability | vendor API refs | anti_patterns |",
            "|---|---|---|---|---|---|---|",
        ])
        for r in component_rows:
            vendor_refs = ", ".join(f"[{i+1}]" for i in range(len(r.get("vendor_api_ref", [])))) or "-"
            anti = ", ".join(r.get("anti_patterns", [])) or "-"
            lines.append(
                f"| `{r['region_id']}` | `{r['component_ref']}` | "
                f"{'✓' if r['registered'] else '✗ GAP'} | {_md_cell(r['spec_source'])} | "
                f"{_md_cell(r['stability'])} | {vendor_refs} | {anti} |"
            )
    else:
        lines.extend([
            "> 本页在 component-selection / screen-blueprint 中暂无组件需求条目（或 registry 未启用）。",
            "",
            "| Region | Component/Pattern ID | 已注册 | spec_source | stability | vendor API refs | anti_patterns |",
            "|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.extend([
        "",
        "## 6. 数据模型与字段语义（引用 data-model + field-semantic-registry）",
        "",
    ])
    if data_rows:
        lines.extend([
            "> 本页数据模型已按分层绑定 data-model-registry 的稳定 ID；字段语义绑定 field-semantic-registry（经 models[].fields[].field_id）。",
            "> 每个 model 下渲染其字段明细（field_id / 业务含义 / 类型 / nullable / sensitivity / unit·precision）以及层属性（immutability / transform / mapping_rules）。",
            "",
            "| Model ID | 分层 | immutability | transform | mapping_rules | 来源 Requirement | 字段数 |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for r in data_rows:
            mapping_count = len(r.get("mapping_rules", []))
            lines.append(
                f"| `{r['id']}` | {r['layer']} | {_md_cell(r['immutability'])} | "
                f"{_md_cell(r['transform_function'])} | {mapping_count} rules | "
                f"`{r['source_requirement_id'] or 'TODO'}` | {r['field_count']} |"
            )
            # PR3 item 10: per-model field明细 sub-table (field_id + business_meaning
            # + type + nullable + unit/precision from field-semantic-registry).
            field_details = r.get("field_details") or []
            if field_details:
                lines.extend([
                    "",
                    f"#### 字段明细：`{r['id']}`",
                    "",
                    "| Field ID | 业务含义 | 类型 | nullable | sensitivity | unit·precision |",
                    "|---|---|---|---|---|---|",
                ])
                for fd in field_details:
                    nullable_cell = (
                        "TODO" if fd.get("nullable") is None
                        else ("✓ 可空" if fd.get("nullable") else "✗ 必填")
                    )
                    unit = fd.get("unit", "")
                    precision = fd.get("precision", "")
                    up_parts: list[str] = []
                    if isinstance(unit, str) and unit.strip():
                        up_parts.append(unit.strip())
                    if isinstance(precision, int) or (isinstance(precision, str) and precision.strip()):
                        up_parts.append(f"p={precision}")
                    unit_cell = " / ".join(up_parts) if up_parts else "TODO"
                    sensitivity = fd.get("sensitivity", "")
                    lines.append(
                        f"| `{_md_cell(fd['field_id'])}` | {_md_cell(fd['business_meaning'])} | "
                        f"{_md_cell(fd['type'])} | {nullable_cell} | {_md_cell(sensitivity)} | {unit_cell} |"
                    )
    else:
        lines.extend([
            "> 本页暂无 data-model-registry 条目（或该 registry 未产出 - 运行 compile_frontend_governance_factsources）。",
            "",
            "| Model ID | 分层 | immutability | transform | mapping_rules | 来源 Requirement | 字段数 |",
            "|---|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.extend([
        "",
        "## 7. API Requirement 与正式契约（引用本页 Screen Blueprint api_requirements）",
        "",
    ])
    if api_rows:
        lines.extend([
            "> 本页 API 需求绑定自 screen-blueprint 的 page.api_requirements（id/operation_id/method/path/状态）；",
            "> contract_drift_status / api_lifecycle / migration_path 来自 api-requirement-registry。`PROPOSED` 仅允许原型/受控 Mock；正式联调必须绑定 Backend-owned Contract。",
            "",
            "| Requirement ID | 类型 | operation_id | method | path | drift | lifecycle | migration | 状态 |",
            "|---|---|---|---|---|---|---|---|---|",
        ])
        for r in api_rows:
            lines.append(
                f"| `{_md_cell(r['id'])}` | {_md_cell(r['type'])} | "
                f"`{_md_cell(r['operation_id'])}` | {_md_cell(r['method'])} | "
                f"{_md_cell(r['path'])} | {_md_cell(r.get('contract_drift_status'))} | "
                f"{_md_cell(r.get('api_lifecycle'))} | {_md_cell(r.get('migration_path'))} | "
                f"{_md_cell(r['status'])} |"
            )
    else:
        lines.extend([
            "> 本页 screen-blueprint 未声明 api_requirements（或为空）-§7 暂无 API 需求条目。",
            "",
            "| Requirement ID | 类型 | operation_id | method | path | drift | lifecycle | migration | 状态 |",
            "|---|---|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | PROPOSED |",
        ])
    lines.extend([
        "",
        "## 8. 状态所有权与状态机（引用 state-ownership-matrix）",
        "",
    ])
    if state_rows:
        lines.extend([
            "> 本页状态已绑定 state-ownership-matrix 的稳定 ID；owner 为空表示尚未指派（fail-closed）。禁止默认全部进 Pinia/Redux。",
            "> isolation / persistence / derived_from / memoization / recovery 为 PR5 新增治理字段。",
            "",
            "| State ID | 分类 | Owner | isolation | persistence | derived_from | memoization | recovery | 生命周期 |",
            "|---|---|---|---|---|---|---|---|---|",
        ])
        for r in state_rows:
            derived = _fmt(r.get("derived_from", [])) or "-"
            lines.append(
                f"| `{r['state_id']}` | {r['category']} | {r['owner'] or 'TODO'} | "
                f"{_md_cell(r['isolation_key'])} | {_md_cell(r['persistence_boundary'])} | {derived} | "
                f"{_md_cell(r['memoization_scope'])} | {'✓' if r.get('recovery_point') else '✗'} | {r['lifecycle'] or 'TODO'} |"
            )
    else:
        lines.extend([
            "> 本页暂无 state-ownership-matrix 条目（或该 registry 未产出）。",
            "",
            "| State ID | 分类 | Owner | isolation | persistence | derived_from | memoization | recovery | 生命周期 |",
            "|---|---|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    permission_global = facts.get("permission", [])
    permission_page = facts.get("permission_by_page", {}).get(page_id, [])
    permission_rows = list(permission_page) + list(permission_global)
    lines.extend([
        "",
        "## 9. 权限与数据可见性（引用 capability/permission registry）",
        "",
        "> 前端权限只影响体验，后端必须最终授权；hidden/disabled/readonly 须有统一规则。",
        "",
        "| Capability ID | 作用对象 | 控制层级 | 前端表现 | source_refs |",
        "|---|---|---|---|---|",
    ])
    if permission_rows:
        lines.append(
            f"> 本页权限 {len(permission_page)} 条 + 全局权限 {len(permission_global)} 条（permission-registry 按 page_id 取本页、无 page_id 为全局）。"
        )
        lines.append("")
        for r in permission_rows:
            lines.append(
                f"| `{_md_cell(r.get('capability'))}` | {_md_cell(r.get('resource'), '页面/动作/字段/数据')} | "
                f"{_md_cell(r.get('action'), 'route/action/field/data')} | {_md_cell(r.get('status'), 'hidden/disabled/readonly')} | "
                f"`{_md_cell(r.get('id'))}` |"
            )
    else:
        lines.append("| TODO | 页面/动作/字段/数据 | route/action/field/data | hidden/disabled/readonly | TODO |")
    # §10 business-rule-registry (PR4): render the per-page rule slice.
    if business_rule_rows:
        lines.extend([
            "",
            "## 10. 业务规则与边界条件（引用 business-rule-registry）",
            "",
            f"> 本页业务规则绑定 `{page_id}`（business-rule-registry.yaml 按 page_id 取）。",
            "",
            "| Rule ID | 业务规则/边界 | 适用场景 | 前端责任 | 后端责任 | source_refs |",
            "|---|---|---|---|---|---|",
        ])
        for r in business_rule_rows:
            refs = r.get("source_refs")
            refs_cell = ", ".join(f"`{s}`" for s in refs) if isinstance(refs, list) and refs else _md_cell(refs)
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('description'))} | "
                f"{_md_cell(r.get('scenario'))} | {_md_cell(r.get('frontend_responsibility'))} | "
                f"{_md_cell(r.get('backend_responsibility'))} | {refs_cell} |"
            )
    else:
        lines.extend([
            "",
            "## 10. 业务规则与边界条件（引用 business-rule-registry）",
            "",
            "> business-rule-registry 暂无本页条目 - 业务规则须人工按 page_id 登记（template §10）。",
            "",
            "| Rule ID | 业务规则/边界 | 适用场景 | 前端责任 | 后端责任 | source_refs |",
            "|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.extend([
        "",
        "## 11. 文案与内容合同（引用 copy registry）",
        "",
        "| Copy ID | 使用位置 | 中文文案 | 风险级别 | 可由 AI 改写 | source_refs |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | normal | NO | TODO |",
        "",
        "## 12. 非功能需求与运行边界（引用 observability-requirements / security-requirements / i18n-requirements / a11y-requirements）",
        "",
    ])
    # Render observability requirements from protocols 31/34/40, or keep TODO.
    observability_rows = facts.get("observability", {}).get(page_id, [])
    lines.extend([
        "### 12.1 可观测性治理（observability-requirements）",
        "",
        "> 协议来源：`universal:monitoring-logging-protocol`（运行诊断）、"
        "`universal:analytics-protocol`（业务行为分析）、"
        "`universal:performance-protocol`（性能预算与 RUM 统计口径）。",
        "",
    ])
    if observability_rows:
        lines.extend([
            f"> 本页可观测性需求绑定 `{page_id}`（observability-requirements.yaml 按 scope=page 取）。",
            "> 维度覆盖 logging / metrics / tracing / rum / alerting / analytics；owner / priority / status 须人工确认。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
        ])
        for r in observability_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('category'))} | "
                f"{_md_cell(r.get('scope'))}:{_md_cell(r.get('scope_id'))} | "
                f"{_md_cell(r.get('description'))} | {_md_cell(r.get('priority'))} | "
                f"{_md_cell(r.get('status'))} | {_md_cell(r.get('owner'))} |"
            )
    else:
        lines.extend([
            "> observability-requirements 暂无本页条目 - 可观测性需求须按 page_id 登记（template §12）。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.append("")
    # PR2: render security requirements bound to this page, or keep TODO.
    security_rows = facts.get("security", {}).get(page_id, [])
    lines.extend(["### 12.2 安全治理（security-requirements）", ""])
    if security_rows:
        lines.extend([
            f"> 本页安全需求绑定 `{page_id}`（security-requirements.yaml 按 scope=page 取）。",
            "> 维度覆盖 XSS/CSRF/CSP/认证/授权/输入校验/敏感数据/供应链/传输/第三方执行/客户端存储/错误泄露；owner / priority / status 须人工确认。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
        ])
        for r in security_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('category'))} | "
                f"{_md_cell(r.get('scope'))}:{_md_cell(r.get('scope_id'))} | "
                f"{_md_cell(r.get('description'))} | {_md_cell(r.get('priority'))} | "
                f"{_md_cell(r.get('status'))} | {_md_cell(r.get('owner'))} |"
            )
    else:
        lines.extend([
            "> security-requirements 暂无本页条目 - 安全需求须按 page_id 登记（template §12）。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.append("")
    # PR3: render i18n requirements bound to this page, or keep TODO.
    i18n_rows = facts.get("i18n", {}).get(page_id, [])
    lines.extend(["### 12.3 国际化治理（i18n-requirements）", ""])
    if i18n_rows:
        lines.extend([
            f"> 本页国际化需求绑定 `{page_id}`（i18n-requirements.yaml 按 scope=page 取）。",
            "> 维度覆盖 locale / 文案外置 / ICU / 日期时区 / 数字货币 / 列表排序 / RTL / 文本膨胀 / 文化适配 / 翻译工作流 / SSR hydration / 第三方 SDK；owner / priority / status 须人工确认。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
        ])
        for r in i18n_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('category'))} | "
                f"{_md_cell(r.get('scope'))}:{_md_cell(r.get('scope_id'))} | "
                f"{_md_cell(r.get('description'))} | {_md_cell(r.get('priority'))} | "
                f"{_md_cell(r.get('status'))} | {_md_cell(r.get('owner'))} |"
            )
    else:
        lines.extend([
            "> i18n-requirements 暂无本页条目 - 国际化需求须按 page_id 登记（template §12）。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.append("")
    # PR4: render a11y requirements bound to this page, or keep TODO.
    a11y_rows = facts.get("a11y", {}).get(page_id, [])
    lines.extend(["### 12.4 可访问性治理（a11y-requirements）", ""])
    if a11y_rows:
        lines.extend([
            f"> 本页可访问性需求绑定 `{page_id}`（a11y-requirements.yaml 按 scope=page 取）。",
            "> 维度覆盖语义 HTML / 键盘焦点 / ARIA / 屏幕阅读器 / 对比度 / 表单与错误 / 动态内容 / 响应式触控 / 媒体动画 / 时间限制 / 可读性 / 第三方组件 a11y 矩阵；owner / priority / status 须人工确认。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
        ])
        for r in a11y_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('category'))} | "
                f"{_md_cell(r.get('scope'))}:{_md_cell(r.get('scope_id'))} | "
                f"{_md_cell(r.get('description'))} | {_md_cell(r.get('priority'))} | "
                f"{_md_cell(r.get('status'))} | {_md_cell(r.get('owner'))} |"
            )
    else:
        lines.extend([
            "> a11y-requirements 暂无本页条目 - 可访问性需求须按 page_id 登记（template §12）。",
            "",
            "| 需求 ID | 维度 | 范围 | 要求 | 优先级 | 状态 | Owner |",
            "|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO | TODO | TODO |",
        ])
    lines.append("")
    # §13 test-fixture-plan (PR4): render the per-page fixture slice.
    if fixture_rows:
        lines.extend([
            "",
            "## 13. Mock、测试数据与受控并行开发（引用 test-fixture-plan）",
            "",
            f"> 本页测试 fixture 绑定 `{page_id}`（test-fixture-plan.yaml 按 page_id 取；每条对应一个 API Requirement）。",
            "",
            "| Fixture ID | Scenario | 名称 | 状态 |",
            "|---|---|---|---|",
        ])
        for r in fixture_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | `{_md_cell(r.get('scenario'))}` | "
                f"{_md_cell(r.get('name'))} | {_md_cell(r.get('status'))} |"
            )
    else:
        lines.extend([
            "",
            "## 13. Mock、测试数据与受控并行开发（引用 test-fixture-plan）",
            "",
            "> test-fixture-plan 暂无本页条目 - 受控 Mock/测试数据须人工按 API Requirement 登记（template §13）。",
            "",
            "| Fixture ID | Scenario | 名称 | 状态 |",
            "|---|---|---|---|",
            "| TODO | TODO | TODO | DRAFT |",
        ])
    # §14 implementation-boundary-plan (PR4): render allowed + protected scope
    # from the per-page boundary slice. 14.3/14.4 stay TODO (human fills).
    if boundary_rows:
        boundary = boundary_rows[0]
        allowed = boundary.get("allowed_layers") or []
        forbidden = boundary.get("forbidden_layers") or []
        allowed_block = "\n".join(f"- {item}" for item in allowed) if allowed else "TODO: 项目相对路径列表"
        forbidden_block = "\n".join(f"- {item}" for item in forbidden) if forbidden else "TODO: 未经独立决策不得修改的公共组件、HTTP Client、Router、Design Token、基础配置"
        lines.extend([
            "",
            "## 14. 实现边界与代码计划",
            "",
            f"> 本节吸收 implementation-boundary-plan factsource（绑定 `{_md_cell(boundary.get('id'))}`，按 page_id 取）。",
            "> 真实路径允许出现在本 MD（30_generated），但不得出现在 10_planned 的 factsource 中（planned-only 约束）。",
            "",
            "### 14.1 允许修改范围",
            "```text",
            allowed_block,
            "```",
            "### 14.2 受保护范围",
            "```text",
            forbidden_block,
            "```",
        ])
        # 14.3 必须复用（bind must_reuse）。空态用「> 说明」而非 | TODO |，
        # 让 _md_section_is_todo 不命中（boundary 存在但无额外复用项 = 明确结论）。
        must_reuse = boundary.get("must_reuse") or []
        lines.append("### 14.3 必须复用")
        if must_reuse:
            lines.extend([
                "",
                "| 类型 | ID/路径 | 复用要求 |",
                "|---|---|---|",
            ])
            for item in must_reuse:
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"| {_md_cell(item.get('type'))} | `{_md_cell(item.get('path'))}` | {_md_cell(item.get('requirement'))} |"
                )
        else:
            lines.extend([
                "",
                "> 本页无额外必须复用项（公共复用能力已在架构约束/组件注册表声明）。",
            ])
        # 14.4 计划新增、修改、删除（bind planned_changes）。
        planned = boundary.get("planned_changes") or []
        lines.append("### 14.4 计划新增、修改、删除")
        if planned:
            lines.extend([
                "",
                "| 变更类型 | 路径/符号 | 原因 | 关联稳定ID | 风险 |",
                "|---|---|---|---|---|",
            ])
            for item in planned:
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"| {_md_cell(item.get('change_type'))} | `{_md_cell(item.get('path'))}` | {_md_cell(item.get('reason'))} | "
                    f"`{_md_cell(item.get('stable_id'))}` | {_md_cell(item.get('risk'))} |"
                )
        else:
            lines.extend([
                "",
                "> 本页无计划变更（新增页面实现见 FRONTEND-IMPLEMENTATION-BRIEF）。",
            ])
    else:
        lines.extend([
            "",
            "## 14. 实现边界与代码计划",
            "",
            "> implementation-boundary-plan 暂无本页条目 - 真实路径允许出现在本 MD（30_generated），",
            "> 但不得出现在 10_planned 的 factsource 中（planned-only 约束）。",
            "",
            "### 14.1 允许修改范围",
            "```text",
            "TODO: 项目相对路径列表",
            "```",
            "### 14.2 受保护范围",
            "```text",
            "TODO: 未经独立决策不得修改的公共组件、HTTP Client、Router、Design Token、基础配置",
            "```",
            "### 14.3 必须复用",
            "| 类型 | ID/路径 | 复用要求 |",
            "|---|---|---|",
            "| TODO | TODO | TODO |",
            "### 14.4 计划新增、修改、删除",
            "| 变更类型 | 路径/符号 | 原因 | 关联稳定ID | 风险 |",
            "|---|---|---|---|---|",
            "| TODO | TODO | TODO | TODO | TODO |",
        ])
    # §15 negative-constraint (PR4): render the per-page forbidden-behavior slice.
    lines.extend([
        "",
        "## 15. 页面级负面约束（引用 Hard Spec 协议）",
        "",
        "> 项目级通用禁止事项通过 Hard Spec 稳定 ID 引用（universal:ai-generated-code-protocol / component-protocol /",
        "> page-structure-protocol / state-management-protocol / request-api-protocol / error-handling-protocol 等）。",
        "",
    ])
    if negative_constraint_rows:
        lines.extend([
            f"> 本页专属禁止事项绑定 `{page_id}`（negative-constraint.yaml 按 page_id 取）。",
            "",
            "| Constraint ID | 禁止事项 | 级别 | source_refs |",
            "|---|---|---|---|",
        ])
        for r in negative_constraint_rows:
            refs = r.get("source_refs")
            refs_cell = ", ".join(f"`{s}`" for s in refs) if isinstance(refs, list) and refs else _md_cell(refs)
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('description'))} | "
                f"{_md_cell(r.get('severity'))} | {refs_cell} |"
            )
    else:
        lines.extend([
            "> negative-constraint 暂无本页条目 - 当前页面专属禁止事项须人工登记（template §15）。",
            "",
            "| Constraint ID | 禁止事项 | 级别 | source_refs |",
            "|---|---|---|---|",
            "| TODO | TODO | blocker | TODO |",
        ])
    lines.extend([
        "",
        "## 16. 验收与测试合同（引用 acceptance/test registry）",
        "",
        "| Acceptance ID | BP/业务来源 | Scene | Action | 测试类型 | 断言 |",
        "|---|---|---|---|---|---|",
        "| TODO | TODO | TODO | TODO | unit/e2e/... | TODO |",
    ])
    # §17 issue-register (PR4): render the per-page issue slice.
    if issue_rows:
        lines.extend([
            "",
            "## 17. 未决问题、冲突与阻断登记",
            "",
            f"> 本页未决问题绑定 `{page_id}`（issue-register.yaml 按 page_id 取；来源：blueprint.unresolved + readiness 计数）。",
            "",
            "| Issue ID | 类型 | 问题 | 状态 |",
            "|---|---|---|---|",
        ])
        for r in issue_rows:
            lines.append(
                f"| `{_md_cell(r.get('id'))}` | {_md_cell(r.get('type'))} | "
                f"{_md_cell(r.get('description'))} | {_md_cell(r.get('status'))} |"
            )
    else:
        lines.extend([
            "",
            "## 17. 未决问题、冲突与阻断登记",
            "",
            "> issue-register 暂无本页条目 - 未决问题/冲突/阻断须人工登记（template §17）。",
            "",
            "| Issue ID | 类型 | 问题 | 状态 |",
            "|---|---|---|---|",
            "| TODO | TODO | TODO | UNRESOLVED |",
        ])
    lines.extend([
        "",
        "## 18. 页面开发就绪门禁（来自 page-readiness-registry.yaml）",
        "",
        "| 维度 | 就绪 |",
        "|---|---|",
    ])
    for dim in READINESS_DIMENSIONS:
        value = readiness.get(dim)
        cell = "✓" if value is True else ("N/A" if value is None else "✗")
        lines.append(f"| {dim} | {cell} |")
    lines.extend([
        f"| unresolved_p0 | {readiness.get('unresolved_p0', 0)} |",
        f"| unresolved_p1 | {readiness.get('unresolved_p1', 0)} |",
        "",
        "## 19. AI Coding 执行协议",
        "",
        "### 19.1 实现前必须输出",
        "1. 本次实现对应哪些 BP/Task/Scene/Acceptance；2. 使用哪个 Page Template 及 Region/Slot；",
        "3. 使用哪些已批准组件/Pattern；4. 涉及哪些状态及 Owner；5. 调用哪些 API Requirement/Contract；",
        "6. 哪些请求可重试/可取消/终止条件；7. 修改/增删哪些文件；8. 是否涉及公共组件/全局样式/依赖/架构；",
        "9. 是否有未决问题/Component Gap/Backend 依赖；10. 本次明确不做什么。",
        "若答案与本 Spec 不一致，停止并报告，不得自行修正 Spec。",
        "",
        "## 20. 开发后核对与漂移（引用 anatomy/verified-map）",
        "",
        "> 开发完成后本 Spec 进入 VERIFYING，核对计划事实与真实代码证据；偏差进入 Drift Register，不得改文档掩盖。",
        "",
        "| 计划事实 | 实际证据 | 状态 | Drift ID |",
        "|---|---|---|---|",
        "| Page/Route | TODO | VERIFIED/MISSING/CONFLICTING/MOVED | TODO |",
        "",
        "## 21. GAP Checklist（引用 frontend-gap-checklist）",
        "",
    ])
    if gap_rows:
        lines.extend([
            f"> 本页 GAP Checklist 绑定 `{page_id}`（frontend-gap-checklist.yaml 按 page_id 取）。",
            "> 每项的 status/decision/owner/due_date/rationale 为人类决策字段；``ai_drafted=true`` 表示由编译器自动草拟。",
            "> ``status=not_filled`` 且 decision 为空时标为 **TODO**，必须在开发前决策。",
            "",
            "| scope_type | scope_id | dimension | status | decision | owner | due_date | rationale |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for r in gap_rows:
            status = r.get("status", "not_filled")
            decision = r.get("decision", "")
            todo_marker = " **TODO**" if status == "not_filled" and not decision else ""
            lines.append(
                f"| {_md_cell(r.get('scope_type'))} | {_md_cell(r.get('scope_id'))} | "
                f"{_md_cell(r.get('dimension'))} | {_md_cell(status)}{todo_marker} | "
                f"{_md_cell(decision)} | {_md_cell(r.get('owner'))} | "
                f"{_md_cell(r.get('due_date'))} | {_md_cell(r.get('rationale'))} |"
            )
    else:
        lines.extend([
            "> frontend-gap-checklist 暂无本页条目 - 开发前须逐页逐维度显式化未填项（template §21）。",
            "",
            "| scope_type | scope_id | dimension | status | decision | owner | due_date | rationale |",
            "|---|---|---|---|---|---|---|---|",
            "| TODO | TODO | TODO | not_filled | | | | |",
        ])
    lines.extend([
        "",
        "## 附录A：最小事实追踪链",
        "",
        "```text",
        "BP Requirement -> User Task -> Screen -> Scene -> Region/Slot -> Action",
        "-> Component/Pattern -> State/State Machine -> API Requirement",
        "-> Backend Contract -> Acceptance/Test -> Implementation Evidence",
        "```",
        "任意断链都必须进入 Readiness Blocker。",
        "",
        "## 附录B：页面Spec与其他事实源的职责边界",
        "",
        "| 文档/注册表 | 负责什么 | 本页如何使用 |",
        "|---|---|---|",
        "| BP Blueprint | 业务事实 | 只引用，不改写 |",
        "| Frontend Hard Spec | 通用规则 | 引用 semantic ID |",
        "| Page Template / Anatomy / Action Placement Registry | 标准页面构图 | 绑定 Template/Slot/Action→Slot ID |",
        "| Component / Pattern Registry | 合法组件与组合模式 | 绑定 Component/Pattern ID |",
        "| State Ownership Matrix | 状态治理 | 绑定 State Owner |",
        "| API Requirement Registry | 前端后端能力需求 | 绑定 API_REQ ID |",
        "| Backend Contract/OpenAPI | 正式接口事实 | 绑定 Contract ID/version |",
        "| Test Fixture Plan | 可复现测试材料 | 绑定 Fixture ID |",
        "| Anatomy/Verified Map | 开发后真实代码事实 | 用于核对和漂移 |",
        "",
        "## 附录C：模板完成标准",
        "",
        "> 任何开发者或 Coding Agent 读取后，不需要再自行决定页面为什么存在、有哪些场景、用什么构图、操作放哪、",
        "> 组件如何选、状态归谁、需要什么 API、失败如何恢复、怎样验收、允许改哪些代码。仍需 AI 自行决定任一关键问题时，本页面 Spec 尚未完成。",
        "",
    ])
    return "\n".join(lines)


def scaffold_page_spec(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the page-readiness-registry + per-page MD views.

    Returns {repo-relative path -> document/content}. Returns ``{}`` when no
    blueprint baseline is present (page-spec is blueprint-bound). The registry
    is merge-preserving: an existing entry's human-set status/booleans are kept
    (the scaffold only ADDS entries for new pages and refreshes derivable
    booleans where the human hasn't overridden).
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)

    blueprint_pages = _screen_blueprint_pages(root)
    if not blueprint_pages:
        # No screen-blueprints yet (page-composition compiler hasn't run) ->
        # nothing to scaffold. Producing an empty pages[] registry would fail
        # document-contract validation (pages[].page_id required when pages
        # is non-empty, but empty pages[] also fails the required-path check).
        return {}
    interaction_cov = _interaction_coverage(root)
    # A-layer: aggregate per-page facts (component/api/state/data) once, reused by
    # both readiness derivation and the MD renderer.
    page_facts = _load_page_facts(root)

    # Load existing registry to preserve human decisions (merge-preserving).
    existing = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    existing_by_page: dict[str, dict[str, Any]] = {}
    if isinstance(existing, dict):
        for entry in existing.get("pages", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("page_id"), str):
                existing_by_page[entry["page_id"]] = entry

    pages: list[dict[str, Any]] = []
    md_payloads: dict[str, bytes] = {}
    for page_id, blueprint_doc in sorted(blueprint_pages.items()):
        prior = existing_by_page.get(page_id)
        # PR2: derive the expected state set (template baseline + action/API
        # inference) for the tightened state_complete check.
        expected_states = _derive_expected_states(page_id, blueprint_doc, root)
        derived = _derive_readiness(page_id, blueprint_doc, interaction_cov, page_facts, expected_states)
        if isinstance(prior, dict):
            # Preserve human status + non-derived values; refresh derivable ones.
            entry = dict(prior)
            entry.setdefault("readiness", {})
            # Overwrite the machine-derivable values; keep human's other values.
            for dim in _DERIVABLE_DIMS:
                entry["readiness"][dim] = derived[dim]
            # Ensure all required dimensions present. scene_denominator_complete
            # defaults to None (not_applicable) when missing from an old registry;
            # the rest default to False (incomplete). Values may be bool|null.
            for dim in READINESS_DIMENSIONS:
                if dim not in entry["readiness"]:
                    entry["readiness"][dim] = None if dim == "scene_denominator_complete" else False
        else:
            entry = {
                "page_id": page_id,
                "status": "DRAFT",
                "readiness": _readiness_block(derived, 0, 0),
                "spec_md_path": f"{PAGE_SPECS_MD_DIR}/{page_id.replace('/', '-').replace(':', '-')}.md",
                "last_updated_by": "",
                "notes": "TODO: 人工确认各维度就绪后置 status=READY",
            }
        pages.append(entry)

        # Render MD view per page.
        safe = page_id.replace("/", "-").replace(":", "-")
        md_rel = f"{PAGE_SPECS_MD_DIR}/{safe}.md"
        md_payloads[md_rel] = _render_page_spec_md(
            page_id, blueprint_doc, entry.get("readiness", {}), page_facts, root
        ).encode("utf-8")

    registry = {
        "schema_version": 1,
        "document_type": "page-readiness-registry",
        "blueprint_sha256": baseline_sha,
        "pages": pages,
    }
    contracts = _load_contracts()
    errors = list(validate_document("page-readiness-registry", registry, contracts))
    if errors:
        raise PageSpecError("page-readiness-registry 校验失败: " + "; ".join(errors))

    payloads: dict[str, dict[str, Any]] = {PAGE_READINESS_PATH: registry}
    # MD payloads stored as bytes for atomic write.
    return {"registry": payloads, "md": md_payloads}


def _check_coverage(document: dict[str, Any], blueprint_pages: dict[str, dict[str, Any]], errors: list[str]) -> None:
    pages = document.get("pages")
    if not isinstance(pages, list):
        errors.append("page-readiness-registry 缺少 pages 数组")
        return
    seen: set[str] = set()
    for index, entry in enumerate(pages):
        if not isinstance(entry, dict):
            errors.append(f"pages[{index}] 必须是对象")
            continue
        page_id = entry.get("page_id")
        label = page_id if isinstance(page_id, str) and page_id else f"pages[{index}]"
        if not isinstance(page_id, str) or not page_id:
            errors.append(f"{label} 缺少 page_id")
            continue
        if page_id in seen:
            errors.append(f"{label} page_id 重复")
        seen.add(page_id)
        if blueprint_pages and page_id not in blueprint_pages:
            errors.append(f"页面 {page_id} 没有对应的 Screen Blueprint")
        status = entry.get("status")
        if status not in _READY_STATUSES:
            errors.append(
                f"页面 {page_id} status={status} 未达成 READY/CONDITIONAL - 页面 spec 未就绪"
            )
        readiness = entry.get("readiness")
        if not isinstance(readiness, dict):
            errors.append(f"页面 {page_id} 缺少 readiness")
        else:
            # READY/CONDITIONAL require every NON-NULL dimension True.
            # null = not_applicable (e.g. scene_denominator, or interaction
            # governance not adopted) - it does NOT block readiness.
            for dim in READINESS_DIMENSIONS:
                value = readiness.get(dim)
                if value is None:
                    continue
                if value is not True and status in _READY_STATUSES:
                    errors.append(
                        f"页面 {page_id} status={status} 但 readiness.{dim} 非 true - 就绪与状态不一致"
                    )
        if entry.get("unresolved_p0", 0) > 0 and status in _READY_STATUSES:
            errors.append(f"页面 {page_id} status={status} 但有 {entry['unresolved_p0']} 个 P0 未决")
    # Coverage: every Screen Blueprint page must have an entry.
    if blueprint_pages:
        for page_id in sorted(set(blueprint_pages) - seen):
            errors.append(f"Screen Blueprint 页面 {page_id} 缺少 page-readiness 条目（覆盖不完整）")


def _state_coverage_warnings(
    document: dict[str, Any],
    blueprint_pages: dict[str, dict[str, Any]],
    root: Path,
    warnings: list[str],
) -> None:
    """Diagnostic state-coverage warnings (PR2 state pruning).

    For each page with a Screen Blueprint, compare ``page.states`` against the
    expected set (template expected_states + action/API inference). Missing
    expected states are ALSO captured by ``state_complete=False`` (which blocks
    READY); extra states are a non-blocking warning. Both are surfaced here for
    visibility so a human can see exactly which states are missing/extra without
    re-deriving by hand. Silent when no expected states are derivable (the rule
    library matched nothing and the template declared no expected_states).
    """
    for entry in document.get("pages", []) or []:
        if not isinstance(entry, dict):
            continue
        page_id = entry.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        blueprint_doc = blueprint_pages.get(page_id)
        if not isinstance(blueprint_doc, dict):
            continue
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_states = {str(s) for s in (page.get("states", []) or []) if isinstance(s, str)}
        expected = _derive_expected_states(page_id, blueprint_doc, root)
        if not expected:
            continue  # nothing derivable -> no coverage signal
        missing = sorted(expected - page_states)
        extra = sorted(page_states - expected)
        if missing:
            warnings.append(
                f"页面 {page_id} page.states 缺少 expected 状态 {missing}（state_complete=False，阻断 READY）"
            )
        if extra:
            warnings.append(f"页面 {page_id} page.states 多出 expected 之外的状态 {extra}（warning，不阻断）")


def _md_section_is_todo(md_text: str, section_num: int) -> bool:
    """A page-spec MD section is 'all-TODO' if it carries a placeholder row or a
    'no entries' note (no real data bound). Used by the attest cross-check."""
    match = re.search(rf"^## {section_num}\..*?(?=^## |\Z)", md_text, re.MULTILINE | re.DOTALL)
    if not match:
        return True  # section missing entirely -> treat as TODO
    section = match.group(0)
    if "| TODO |" in section:
        return True
    if "暂无" in section and "条目" in section:
        return True
    return False


def _attest_cross_check(document: dict[str, Any], root: Path, errors: list[str]) -> None:
    """Attest cross-check (P0-3 六.1): a human-attested True readiness dimension
    must be backed by a non-TODO page-spec MD section, preventing false
    attestation (e.g. business_complete=true but §1 all TODO). Enforced only for
    READY/CONDITIONAL pages; MD file absent -> skip (cannot check).
    """
    for entry in document.get("pages", []) or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("status") not in _READY_STATUSES:
            continue
        page_id = entry.get("page_id", "<unknown>")
        readiness = entry.get("readiness")
        if not isinstance(readiness, dict):
            continue
        spec_md_path = entry.get("spec_md_path")
        if not isinstance(spec_md_path, str) or not spec_md_path:
            continue
        md_file = root.joinpath(*Path(spec_md_path).parts)
        if not md_file.is_file():
            continue  # MD not generated yet -> cannot cross-check
        try:
            md_text = md_file.read_text(encoding="utf-8")
        except OSError:
            continue
        for dim, section_num in _DIM_TO_MD_SECTION.items():
            if readiness.get(dim) is True and _md_section_is_todo(md_text, section_num):
                errors.append(
                    f"页面 {page_id} readiness.{dim}=true 但 §{section_num} MD 节为 TODO 占位 - "
                    f"疑似虚假 attest（须先填实数据再置 true）"
                )


def check_page_spec(root: Path) -> dict[str, Any]:
    """Return a page-spec coverage check report.

    Silent (``applicable: False``) when the registry is absent - adoption is
    opt-in via file presence. Fail-closed once the registry exists: every
    Screen Blueprint page must have a READY/CONDITIONAL entry with consistent
    readiness booleans.
    """
    root = root.resolve()
    document = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    report: dict[str, Any] = {
        "applicable": document is not None,
        "registry_path": PAGE_READINESS_PATH,
        "errors": [],
        "warnings": [],
    }
    if document is None:
        report["note"] = (
            "page-readiness-registry 不存在 - 页面级 spec 治理未启用（opt-in）。"
            "运行 compile_frontend_page_spec.py --scaffold --confirm 启用。"
        )
        return report

    errors: list[str] = report["errors"]
    if document.get("document_type") != "page-readiness-registry":
        errors.append(f"{PAGE_READINESS_PATH} 的 document_type 必须是 page-readiness-registry")
        return report

    contracts = _load_contracts()
    for error in validate_document("page-readiness-registry", document, contracts):
        errors.append(f"{PAGE_READINESS_PATH}: {error}")

    blueprint_pages = _screen_blueprint_pages(root)
    report["screen_blueprint_pages"] = sorted(blueprint_pages)
    registry_pages = {
        entry["page_id"]: entry
        for entry in document.get("pages", []) or []
        if isinstance(entry, dict) and isinstance(entry.get("page_id"), str)
    }
    _check_coverage(document, blueprint_pages, errors)
    _attest_cross_check(document, root, errors)
    _state_coverage_warnings(document, blueprint_pages, root, report["warnings"])
    # GAP-POM-001: dual-denominator coverage via application-surface-registry.
    surfaces = _load_application_surface_registry(root)
    if surfaces is None:
        report["application_surface_count"] = None
    else:
        report["application_surface_count"] = len(surfaces)
        _check_surface_coverage(registry_pages, surfaces, blueprint_pages, errors)
    report["page_count"] = len(document.get("pages", []) or [])
    return report


# Regex for a backticked stable id like `API_REQ.X`, `MODEL.X`, `STATE.X`,
# `DATA.TABLE`, `PAGE.DETAIL`, `REGION.CONTENT`, `ACTION.EDIT`. A MD section
# that contains one of these has real bound content (not all-TODO).
_BOUND_ID_RE = re.compile(r"`[A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+`")


def _md_section_body(md_text: str, section_no: int) -> str:
    """Return the body of the ``## <section_no>.`` section up to the next ``## `` header."""
    header = re.compile(rf"^## {section_no}\.", re.M)
    match = header.search(md_text)
    if not match:
        return ""
    start = match.end()
    next_header = re.compile(r"^## ", re.M).search(md_text, start)
    return md_text[start : next_header.start() if next_header else len(md_text)]


def _section_is_all_todo(body: str) -> bool:
    """Whether a page-spec MD section is "all TODO" (no real bound content).

    A section is all-TODO when it contains a TODO placeholder row (``| TODO |``),
    a ``TODO:`` guidance line, or a "暂无...条目" note - AND has no backticked
    stable id (``MODEL.X`` / `API_REQ.X`` / ...). Bound sections render real ids
    when the factsource has rows; placeholder sections render only TODO/暂无.
    """
    if not body:
        return True
    has_todo = ("| TODO |" in body) or ("TODO:" in body) or ("暂无" in body)
    if not has_todo:
        return False
    return _BOUND_ID_RE.search(body) is None


def attest_cross_check(root: Path) -> list[str]:
    """Cross-check human-attested readiness against the page-spec MD body.

    For every READY/CONDITIONAL page, each dimension attested True must be backed
    by a non-TODO page-spec MD section (or its factsource) - prevents false
    attestation (the consumer report found 12 pages with business_complete=true
    but §1 entirely TODO). The MD is located via the registry entry's
    ``spec_md_path``; when the MD file does not exist the check is skipped for
    that page (don't block on a missing compiled view). Only a True dimension
    whose MD section is all-TODO is reported (null/False are not attestations).

    Opt-in via registry presence: returns ``[]`` when page-readiness-registry is
    absent.
    """
    root = root.resolve()
    document = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    if not isinstance(document, dict):
        return []
    errors: list[str] = []
    for entry in document.get("pages", []) or []:
        if not isinstance(entry, dict):
            continue
        page_id = entry.get("page_id")
        status = entry.get("status")
        if status not in _READY_STATUSES:
            continue  # attest only matters for READY/CONDITIONAL pages
        readiness = entry.get("readiness")
        if not isinstance(readiness, dict):
            continue
        md_rel = entry.get("spec_md_path")
        if not isinstance(md_rel, str) or not md_rel:
            continue
        md_path = root.joinpath(*Path(md_rel).parts)
        if not md_path.is_file():
            continue  # MD not compiled yet - skip (don't block)
        try:
            md_text = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for dim, section_no in _DIM_TO_MD_SECTION.items():
            if readiness.get(dim) is not True:
                continue  # only True attestations are cross-checked
            body = _md_section_body(md_text, section_no)
            if _section_is_all_todo(body):
                errors.append(
                    f"页面 {page_id} readiness.{dim}=true 但 page-spec §{section_no} 全 TODO - 疑似虚假 attest"
                )
    return errors


def _atomic_write(target: Path, payload: bytes) -> bool:
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise PageSpecError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--scaffold", action="store_true", help="Derive registry + MD views (dry-run unless --confirm).")
    parser.add_argument("--check", action="store_true", help="Run the page-spec coverage check (default).")
    parser.add_argument("--confirm", action="store_true", help="Write the scaffold (only with --scaffold).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.scaffold:
            result = scaffold_page_spec(root)
            if not result:
                payload = {
                    "ok": True, "dry_run": not args.confirm, "changes": [],
                    "note": "no blueprint baseline present - page-spec is blueprint-bound",
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            registry_docs = result["registry"]
            md_payloads = result["md"]
            changes: list[dict[str, Any]] = []
            # Registry: merge-preserving (never clobber a human-edited registry).
            for relative, document in sorted(registry_docs.items()):
                target = _resolve_target(root, relative)
                payload_bytes = _canonical(document)
                if not target.is_file():
                    status = "added"
                elif target.read_bytes() == payload_bytes:
                    status = "unchanged"
                else:
                    status = "changed"
                changes.append({"path": relative, "status": status, "kind": "registry",
                                "sha256": hashlib.sha256(payload_bytes).hexdigest()})
            # MD views: always regenerated (compiled view, never hand-edited).
            for relative, md_bytes in sorted(md_payloads.items()):
                target = _resolve_target(root, relative)
                if not target.is_file():
                    status = "added"
                elif target.read_bytes() == md_bytes:
                    status = "unchanged"
                else:
                    status = "changed"
                changes.append({"path": relative, "status": status, "kind": "md-view",
                                "sha256": hashlib.sha256(md_bytes).hexdigest()})
            if args.confirm:
                # Registry: write the merge-preserving result. scaffold_page_spec
                # already read the existing registry, preserved human status/
                # booleans, and added new pages -- so writing the merged result
                # is safe (won't clobber human data, WILL add new pages). The
                # _atomic_write idempotency check skips if bytes are identical.
                for relative, document in sorted(registry_docs.items()):
                    target = _resolve_target(root, relative)
                    _atomic_write(target, _canonical(document))
                # MD views: always regenerated (compiled view, never hand-edited).
                for relative, md_bytes in sorted(md_payloads.items()):
                    target = _resolve_target(root, relative)
                    _atomic_write(target, md_bytes)
            print(json.dumps(
                {"ok": True, "dry_run": not args.confirm, "changes": changes},
                ensure_ascii=False, indent=2, sort_keys=True,
            ))
            return 0

        report = check_page_spec(root)
        report["ok"] = not report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (PageSpecError, OutputPathError, OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
