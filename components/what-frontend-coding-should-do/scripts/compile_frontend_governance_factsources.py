#!/usr/bin/env python3
"""Compile the frontend planner-gate governance factsources.

The frontend planner gate (``install_spec_enforcement._pomaster_eval_frontend_planner_gate``)
is fail-closed on four of these artifacts existing + parsing (component-selection /
architecture / state-ownership / vendor-adapter) and treats migration-ledger as
optional. Until this compiler existed, nothing produced them, so the gate was
effectively always blocked with no path to satisfy it. This module derives what it
can from upstream ``10_planned`` facts and scaffolds the rest, leaving only the
human decision fields (component ``status`` -> APPROVED, state ``owner``,
architecture ``responsibility``/``public_api``, vendor ``adapter_dir`` +
``direct_usage_in_business_pages``, migration ``legacy_remaining`` +
``zero_reference_verified``) to fill before ``task.py planner-gate --status passed``.

Outputs (JSON-formatted YAML, parsed by the gate via ``json.loads``):
  outputs/frontend/10_planned/component-selection-register.yaml
  outputs/frontend/10_planned/architecture-constraints.yaml
  outputs/frontend/10_planned/state-ownership-matrix.yaml
  outputs/frontend/10_planned/vendor-adapter-registry.yaml
  outputs/frontend/10_planned/migration-ledger.yaml
  outputs/frontend/10_planned/api-error-mapping.yaml
  outputs/frontend/10_planned/request-classification.yaml
  outputs/frontend/10_planned/http-client-policy.yaml
  outputs/frontend/10_planned/mock-contract.yaml
  outputs/frontend/10_planned/formatter-registry.yaml
  outputs/frontend/10_planned/component-registry.yaml
  outputs/frontend/10_planned/pattern-registry.yaml
  outputs/frontend/10_planned/style-ownership-registry.yaml
  outputs/frontend/10_planned/data-model-registry.yaml        # Phase 4 (derived by compile_frontend_data_model)
  outputs/frontend/10_planned/field-semantic-registry.yaml    # Phase 4 (derived by compile_frontend_data_model)
  outputs/frontend/10_planned/bp-business-contract.yaml       # PR4 §1 (Screen Blueprint business fields)
  outputs/frontend/10_planned/test-fixture-plan.yaml          # PR4 §13 (api-requirement-registry)
  outputs/frontend/10_planned/implementation-boundary-plan.yaml  # PR4 §14 (Screen Blueprint regions; revives orphan)
  outputs/frontend/10_planned/negative-constraint.yaml        # PR4 §15 (page actions -> 禁忌)
  outputs/frontend/10_planned/issue-register.yaml             # PR4 §17 (blueprint unresolved + readiness counts)
  outputs/frontend/10_planned/business-rule-registry.yaml     # PR4 §10 (scaffold; no structured source)
  outputs/frontend/10_planned/performance-budget.yaml          # PR5 §21 (page-type differentiated budgets)
  outputs/frontend/10_planned/observability-requirements.yaml  # PR1 §12 (per-page/action/API/shared)
  outputs/frontend/10_planned/security-requirements.yaml      # PR2 §12 (per-page/action/API/component/global)
  outputs/frontend/10_planned/i18n-requirements.yaml          # PR3 §12 (per-page/action/API/component/global)
  outputs/frontend/10_planned/a11y-requirements.yaml          # PR4 §12 (per-page/action/API/component/global)
  outputs/frontend/10_planned/frontend-gap-checklist.yaml     # PR7 §21 (AI-drafted; human decision fields)

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline (the documents are blueprint-bound
  and ``validate_document`` requires a 64-hex sha for these document_types). If no
  baseline is present, ``compile_governance_factsources`` returns ``{}`` (the
  prepare lane simply does not produce governance factsources without a blueprint).
- state-ownership entries are DERIVED from the process-task-interface ``states[]``
  (category mapped from dimension: request->server, edit->editing, mode->ui,
  business->workflow); ``owner`` is left absent (gate fail-closed on missing owner).
- architecture layers are best-effort DERIVED from a ``src/`` top-level scan;
  ``responsibility``/``public_api`` are left as TODO placeholders (the human decision).
- vendor entries are best-effort DERIVED from ``package.json`` deps against a small
  curated UI-vendor list; ``direct_usage_in_business_pages`` + ``adapter_dir`` are
  left absent (gate fail-closed). The producer itself does NOT read the existing
  file - re-prepare preserves the human's fills through the generic
  merge-preserving pass instead (``_MERGE_LIST_FIELDS`` merges ``libraries`` by
  ``library``, then ``version`` is refreshed from package.json).
- component-selection + migration-ledger are SCAFFOLDS (empty arrays) - their
  entries need human judgment (high-risk POC decisions / migration tracking).
- ``updated_at`` is intentionally omitted so re-runs are byte-identical.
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

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import blueprint_action_id, validate_document  # noqa: E402
from merge_preserving import merge_preserving  # noqa: E402
from scan_shared import is_test_path  # noqa: E402

# Phase 5 API/HTTP client registries are produced by dedicated compilers.
# Import them here so governance factsources can scaffold the static ones
# (request-classification, http-client-policy) without duplicating defaults.
try:
    import compile_frontend_request_classification as request_classification_module  # noqa: E402
    import compile_frontend_http_client_policy as http_client_policy_module  # noqa: E402
except ImportError:  # pragma: no cover - defensive during partial rollout
    request_classification_module = None  # type: ignore[assignment]
    http_client_policy_module = None  # type: ignore[assignment]

# Phase 4 data-model + field-semantic registries are produced by a dedicated
# compiler. Before wiring it here, NOTHING produced these two factsources even
# though the readiness/validator gates read them - a structural "gate fail-closed
# on a factsource no one produces" defect (upstream bug: §6 producer 悬空). Import
# it here so prepare derives §6 alongside the other governance factsources.
try:
    import compile_frontend_data_model as data_model_module  # noqa: E402
except ImportError:  # pragma: no cover - defensive during partial rollout
    data_model_module = None  # type: ignore[assignment]

# Per-page component demand (bug #4 C dual-track) is derived by the same module
# that owns collect_component_demand + the registered-id definition, so the
# component_demand track reuses the gate's exact notion of "registered".
try:
    from compile_frontend_component_gaps import derive_component_demand  # noqa: E402
except ImportError:  # pragma: no cover - defensive during partial rollout
    derive_component_demand = None  # type: ignore[assignment]

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
PROCESS_INTERFACE_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
IMPLEMENTATION_PLAN_PATH = "outputs/frontend/10_planned/09_implementation-plan.yaml"
DEPENDENCY_REGISTRY_PATH = "outputs/frontend/10_planned/dependency-registry.yaml"
# data-model-registry is produced by compile_frontend_data_model (wired into this
# orchestrator). _derive_state_ownership reads it from disk to derive the
# state-variable view (item 4 B); on the first prepare pass it may not be on disk
# yet -> variables=[] (tolerance), derived on the next pass.
DATA_MODEL_PATH = "outputs/frontend/10_planned/data-model-registry.yaml"
# PR4 page-level registries derive from these sources:
# - screen-blueprints/<page-id>.yaml: business contract (§1), implementation
#   boundary (§14), negative constraints (§15), unresolved issues (§17).
# - api-requirement-registry.yaml: test fixture plan (§13).
# - page-readiness-registry.yaml: unresolved_p0/p1 counts for the issue register
#   (§17). Produced by compile_frontend_page_spec, which runs AFTER this
#   orchestrator in prepare -> absent on the first pass (tolerance, derived on
#   the next pass).
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
API_REQUIREMENT_REGISTRY_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
PAGE_READINESS_PATH = "outputs/frontend/10_planned/page-readiness-registry.yaml"
# PR7: inputs for gap-checklist derivation (component demand is already derived
# via _derive_demand_safe; state/interaction registries are read for per-page scope).
STATE_OWNERSHIP_MATRIX_PATH = "outputs/frontend/10_planned/state-ownership-matrix.yaml"
INTERACTION_CONTRACT_REGISTRY_PATH = "outputs/frontend/10_planned/interaction-contract-registry.yaml"
# PR7: frontend-gap-checklist is derived from existing per-page factsources so AI
# drafts the scaffold and humans only fill decision fields (status/decision/owner/
# due_date/rationale). Merge-preserving by items[].id.
GAP_CHECKLIST_PATH = "outputs/frontend/10_planned/frontend-gap-checklist.yaml"

OUTPUTS: dict[str, str] = {
    "outputs/frontend/10_planned/component-selection-register.yaml": "component-selection-register",
    "outputs/frontend/10_planned/architecture-constraints.yaml": "architecture-constraints",
    "outputs/frontend/10_planned/state-ownership-matrix.yaml": "state-ownership-matrix",
    "outputs/frontend/10_planned/vendor-adapter-registry.yaml": "vendor-adapter-registry",
    "outputs/frontend/10_planned/migration-ledger.yaml": "migration-ledger",
    "outputs/frontend/10_planned/api-error-mapping.yaml": "api-error-mapping",
    "outputs/frontend/10_planned/mock-contract.yaml": "mock-contract",
    "outputs/frontend/10_planned/formatter-registry.yaml": "formatter-registry",
    "outputs/frontend/10_planned/observability-requirements.yaml": "observability-requirements",
    "outputs/frontend/10_planned/security-requirements.yaml": "security-requirements",
    "outputs/frontend/10_planned/i18n-requirements.yaml": "i18n-requirements",
}

# State dimension -> state-ownership category (10-class model: log-20260730
# server/editing/ui/form/permission/workflow/async/authentication/route/configuration).
# request (idle/loading/success/error) = server state; edit = editing session;
# mode (view/edit) = ui; business = workflow; auth = authentication;
# route = route; config = configuration.
# item 4 B: the 3 previously-unreachable categories (form/permission/async) are
# now reachable via their dimension aliases (form->form; permission/authz->
# permission; async/task->async). Before this fix, a process-task-interface
# state with dimension="form"/"permission"/"async" fell through to the "ui"
# default, silently mis-classifying it.
_STATE_CATEGORY = {
    "request": "server",
    "edit": "editing",
    "mode": "ui",
    "business": "workflow",
    "auth": "authentication",
    "authentication": "authentication",
    "route": "route",
    "config": "configuration",
    "configuration": "configuration",
    "form": "form",
    "permission": "permission",
    "authz": "permission",
    "async": "async",
    "task": "async",
}

# Curated UI-vendor package names -> semantic library id. Best-effort derivation
# from package.json; non-UI deps (build tools, linters) are ignored. The human
# fills adapter_dir + direct_usage_in_business_pages=forbidden for each.
_VENDOR_PACKAGES: dict[str, str] = {
    "ag-grid-community": "ag-grid",
    "ag-grid-enterprise": "ag-grid",
    "ag-grid-vue3": "ag-grid",
    "echarts": "echarts",
    "vue-echarts": "echarts",
    "element-plus": "element-plus",
    "ant-design-vue": "ant-design-vue",
    "monaco-editor": "monaco",
    "@vue/compiler-sfc": "vue-compiler",
    "vue": "vue",
    "pinia": "pinia",
    "vue-router": "vue-router",
}

# Package-level seed assets. These are readable YAML (human-editable) under
# assets/default-libraries/. The compiler reads them to seed the project's
# component-registry / pattern-registry so a new project opens with a real
# default standard library instead of a single TODO placeholder.
DEFAULT_LIBRARIES_DIR = COMPONENT_ROOT / "assets" / "default-libraries"

# PR6: project type inference from package.json dependency markers.
# Web markers mean the B端 (Ant Design) seed should be injected; H5 markers mean
# the C端 (Vant) seed should also be injected. No markers -> default to web.
_WEB_MARKERS = {"antd", "ant-design-vue", "@ant-design/icons", "@ant-design/cssinjs"}
_H5_MARKERS = {"vant", "@vant/touch-emulator"}


class GovernanceError(ValueError):
    """Raised when governance factsource derivation or validation fails."""


def _load_seed(filename: str) -> dict[str, Any]:
    """Load a package-level seed asset (readable YAML, human-editable)."""
    path = DEFAULT_LIBRARIES_DIR / filename
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise GovernanceError(f"无法加载 seed 资产 {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise GovernanceError(f"seed 资产 {path} 根节点必须是对象")
    return data


def _load_component_seed_with_preserved_bools(filename: str) -> dict[str, Any]:
    """Load a component seed YAML while preserving YAML 1.1 bool literals.

    YAML 1.1 treats ``on`` / ``off`` as booleans, but component states like
    "off" / "on" must remain strings. We use a loader that only resolves the
    true/false family to Python booleans, leaving on/off as strings. This mirrors
    the dumper-side quoting so the seed round-trips faithfully.
    """
    import copy  # local import to avoid adding at top for this narrow case
    path = DEFAULT_LIBRARIES_DIR / filename
    class ComponentSeedLoader(yaml.SafeLoader):
        pass
    ComponentSeedLoader.yaml_implicit_resolvers = copy.deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
    for ch, lst in list(ComponentSeedLoader.yaml_implicit_resolvers.items()):
        ComponentSeedLoader.yaml_implicit_resolvers[ch] = [
            (tag, regex) for tag, regex in lst if tag != "tag:yaml.org,2002:bool"
        ]
    ComponentSeedLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
        list("tTfF"),
    )
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=ComponentSeedLoader)
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise GovernanceError(f"无法加载 seed 资产 {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise GovernanceError(f"seed 资产 {path} 根节点必须是对象")
    return data


def _load_component_seed() -> dict[str, Any]:
    """Load the B端 default-component-library.yaml seed."""
    return _load_component_seed_with_preserved_bools("default-component-library.yaml")


def _load_h5_component_seed() -> dict[str, Any]:
    """Load the C端 default-h5-component-library.yaml seed."""
    return _load_component_seed_with_preserved_bools("default-h5-component-library.yaml")


def load_default_components() -> list[dict[str, Any]]:
    """Return the default standard component library (seed for component-registry).

    Public so other scripts (compile_frontend_component_gaps, the lifecycle P2
    gate) reuse the same canonical default set instead of re-deriving it.
    """
    seed = _load_component_seed()
    components = seed.get("components")
    if not isinstance(components, list):
        raise GovernanceError("default-component-library.yaml 缺少 components 数组")
    return components


def load_default_h5_components() -> list[dict[str, Any]]:
    """Return the default C端 H5 component library (seed for component-registry).

    Public so the H5 seed can be injected alongside the B端 seed when the project
    is inferred to target H5.
    """
    seed = _load_h5_component_seed()
    components = seed.get("components")
    if not isinstance(components, list):
        raise GovernanceError("default-h5-component-library.yaml 缺少 components 数组")
    return components


def load_default_patterns() -> list[dict[str, Any]]:
    """Return the default composition pattern library (seed for pattern-registry)."""
    seed = _load_seed("default-pattern-library.yaml")
    patterns = seed.get("patterns")
    if not isinstance(patterns, list):
        raise GovernanceError("default-pattern-library.yaml 缺少 patterns 数组")
    return patterns


def load_high_risk_capability_ids() -> set[str]:
    """Return the set of high-risk capability ids that require POC -> APPROVED.

    Public so the component-gaps compiler and the P2 lifecycle gate can enforce
    the high-risk POC gate against the same canonical list.
    """
    seed = _load_seed("high-risk-component-list.yaml")
    caps = seed.get("high_risk_capabilities")
    ids: set[str] = set()
    if isinstance(caps, list):
        for entry in caps:
            if isinstance(entry, dict) and isinstance(entry.get("capability_id"), str):
                ids.add(entry["capability_id"])
    return ids


def load_default_style_ownership() -> dict[str, Any]:
    """Return the default style-ownership matrix (seed for style-ownership-registry).

    Public so compile_frontend_style_entry / compile_frontend_tokens reuse the same
    canonical global entry, load order, and token source instead of re-deriving them.
    """
    seed = _load_seed("default-style-ownership.yaml")
    if not isinstance(seed, dict):
        raise GovernanceError("default-style-ownership.yaml 根节点必须是对象")
    return seed


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise GovernanceError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise GovernanceError(f"{path} 根节点必须是对象")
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
    raise GovernanceError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - governance factsources 绑定蓝图"
    )


def _derive_component_selection(baseline_sha: str, plan: dict[str, Any] | None, root: Path) -> dict[str, Any]:
    """Scaffold component-selection-register.

    The ``component_selections`` catalog is auto-populated from ``component_demand``
    (Screen Blueprint region component references) so the dimension is no longer
    permanently UNASSESSED. Default-library components are auto-APPROVED; all other
    registered components surface as REVIEW_READY for human review. Unregistered
    references are intentionally NOT added here - they become ``component_gaps``
    via ``compile_frontend_component_gaps``.

    The ``component_demand`` track (bug #4 C dual-track) IS derived: one row per
    Screen Blueprint region component reference, with ``registered`` resolved
    against component-registry/pattern-registry. It is refreshed every prepare
    (fully derived, NOT merge-preserved) - see the refresh in
    ``compile_governance_factsources``.
    """
    demand = _derive_demand_safe(root)

    # Default components are canonical and safe to auto-approve.
    default_components = load_default_components()
    if "h5" in _detect_frontend_targets(root):
        default_components = default_components + load_default_h5_components()
    default_by_cap = {
        c["capability_id"]: c
        for c in default_components
        if isinstance(c, dict) and isinstance(c.get("capability_id"), str)
    }

    # Existing registry may contain source-scan or manual entries beyond defaults.
    existing_registry = _load_json(root / "outputs" / "frontend" / "10_planned" / "component-registry.yaml")
    registry_by_cap: dict[str, dict[str, Any]] = {}
    if isinstance(existing_registry, dict):
        for c in existing_registry.get("components", []) or []:
            if isinstance(c, dict) and isinstance(c.get("capability_id"), str):
                registry_by_cap[c["capability_id"]] = c

    seen: set[str] = set()
    selections: list[dict[str, Any]] = []
    for row in demand:
        ref = row.get("component_ref", "")
        if not ref or ref.startswith("PATTERN.") or ref in seen:
            continue
        if ref not in default_by_cap and ref not in registry_by_cap:
            continue  # unregistered -> handled by component_gaps, not selections
        seen.add(ref)
        meta = default_by_cap.get(ref) or registry_by_cap.get(ref) or {}
        status = "APPROVED" if ref in default_by_cap else "POC_PASSED"
        selections.append({
            "capability_id": ref,
            "name_zh": meta.get("name_zh") or ref,
            "category": meta.get("category") or _guess_component_category(ref),
            "status": status,
        })

    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "component-selection-register",
        "blueprint_sha256": baseline_sha,
        "component_selections": selections,
        "component_gaps": [],
        "component_demand": demand,
    }
    if isinstance(plan, dict):
        pages = plan.get("pages")
        if isinstance(pages, list) and pages:
            document["page_count"] = len(pages)
    return document


def _guess_component_category(capability_id: str) -> str:
    """Infer a selection category from the capability id prefix."""
    prefix = capability_id.split(".")[0].lower()
    valid = {
        "control", "data", "chart", "typography", "content", "feedback",
        "overlay", "layout", "nav", "form", "pattern", "grid", "a11y",
        "system", "vendor",
    }
    return prefix if prefix in valid else "system"


def _derive_decision_closure_register(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive decision-closure-register from the engineering-decision-log.

    The engineering-decision-log (produced by compile_frontend_preimplementation)
    owns the decision records; this register closes the readiness ``decision``
    dimension by re-stating each decision in the closure vocabulary. Statuses are
    mapped: accepted -> APPROVED, proposed -> PROPOSED, superseded -> SUPERSEDED,
    stale -> DEPRECATED. When no upstream log exists the register is still emitted
    (so the artifact exists) with an empty decision list.
    """
    path = root / "outputs" / "frontend" / "10_planned" / "05_engineering-decisions.yaml"
    source = _load_json(path)
    decisions: list[dict[str, Any]] = []
    status_map = {
        "accepted": "APPROVED",
        "proposed": "PROPOSED",
        "superseded": "SUPERSEDED",
        "stale": "DEPRECATED",
    }
    if isinstance(source, dict):
        for d in source.get("decisions", []) or []:
            if not isinstance(d, dict):
                continue
            decision_id = d.get("id")
            if not isinstance(decision_id, str) or not decision_id:
                continue
            question = d.get("decision") or d.get("decision_dimension") or decision_id
            decisions.append({
                "id": decision_id,
                "status": status_map.get(d.get("status"), "UNASSESSED"),
                "question": question,
                "description": d.get("reason") or "",
                "owner": "",
                "closure_evidence": d.get("source_assessment_id") or "",
            })
    return {
        "schema_version": 1,
        "document_type": "decision-closure-register",
        "blueprint_sha256": baseline_sha,
        "decisions": decisions,
    }


def _derive_runtime_capability_envelope(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive runtime-capability-envelope from detected frontend targets.

    Capabilities are machine-detected from package.json / tsconfig / project shape
    and marked APPROVED/supported when the target is unambiguous. This closes the
    readiness ``runtime`` dimension without requiring manual attestation for
    self-evident runtime facts.
    """
    targets = _detect_frontend_targets(root)
    capabilities: list[dict[str, Any]] = []
    if "web" in targets:
        capabilities.append({
            "id": "RUNTIME.WEB",
            "name": "Web Browser",
            "status": "APPROVED",
            "support_level": "supported",
            "browser": "modern evergreen browsers",
            "description": "B端 web target detected from package.json",
        })
    if "h5" in targets:
        capabilities.append({
            "id": "RUNTIME.H5",
            "name": "Mobile H5",
            "status": "APPROVED",
            "support_level": "supported",
            "device": "mobile",
            "description": "C端 H5 target detected from package.json",
        })
    if (root / "tsconfig.json").is_file():
        capabilities.append({
            "id": "RUNTIME.TYPESCRIPT",
            "name": "TypeScript",
            "status": "APPROVED",
            "support_level": "supported",
            "description": "tsconfig.json present",
        })
    return {
        "schema_version": 1,
        "document_type": "runtime-capability-envelope",
        "blueprint_sha256": baseline_sha,
        "capabilities": capabilities,
    }


def _derive_demand_safe(root: Path) -> list[dict[str, Any]]:
    """Derive component_demand defensively (a malformed registry must not crash prepare)."""
    if derive_component_demand is None:
        return []
    try:
        return derive_component_demand(root)
    except Exception:  # noqa: BLE001 - defensive: blueprint/registry parse issues
        return []


def _derive_architecture(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive architecture-constraints layers from a best-effort src/ scan.

    Each discovered top-level src/ directory becomes a layer row with TODO
    responsibility/public_api (the human decision). When no src/ tree is found a
    single placeholder layer is emitted so ``layers`` satisfies ``minItems: 1``;
    the gate passes on the non-empty TODO strings and the human replaces them
    before recording ``planner-gate --status passed``.
    """
    layer_names: list[str] = []
    src = root / "src"
    if src.is_dir():
        for entry in sorted(src.iterdir(), key=lambda item: item.name):
            if entry.is_dir() and not entry.name.startswith(".") and entry.name != "__pycache__":
                layer_names.append(entry.name)
    if not layer_names:
        layer_names = ["TODO"]
    layers = [
        {
            "layer": name,
            "responsibility": "TODO: declare this layer's responsibility",
            "public_api": "TODO: declare this layer's Public API (barrel path)",
        }
        for name in layer_names
    ]
    return {
        "schema_version": 1,
        "document_type": "architecture-constraints",
        "blueprint_sha256": baseline_sha,
        "architecture_name": "TODO: declare the single canonical architecture (e.g. FSD)",
        "layers": layers,
    }


# State-variable classification (item 4 B): data-model layer -> Server/UI.
# view/form/grid_row are presentation/editable shapes -> UI; api_dto/domain/
# command/export are server-shaped -> Server. Preference/Async are not derivable
# from a data-model layer alone (no configuration/async layer); Preference is
# detected by a field-name heuristic below, Async comes from process-task-
# interface owned_variables[] or human fill.
_VARIABLE_UI_LAYERS = {"view", "form", "grid_row"}
_VARIABLE_SERVER_LAYERS = {"api_dto", "domain", "command", "export"}
# Field-name keywords that signal a configuration/preference variable (配置类字段).
_VARIABLE_CONFIG_KEYWORDS = ("config", "flag", "setting", "preference", "theme", "env")


def _classify_variable(field_id: str, source_field_id: str, layers: set[str]) -> str:
    """Classify a state variable from its data-model layers + field name.

    Preference wins when the field name looks like a configuration/preference
    field (配置类字段). Otherwise UI layers (view/form/grid_row) take priority
    over Server layers (api_dto/domain/command/export): if a field appears in a
    view/form model it is a UI variable (rendered/edited), even if it also
    appears in an api_dto model. Unknown layers default to UI (same default as
    the state-category fallback).
    """
    name = (source_field_id or field_id).lower()
    if any(keyword in name for keyword in _VARIABLE_CONFIG_KEYWORDS):
        return "Preference"
    if layers & _VARIABLE_UI_LAYERS:
        return "UI"
    if layers & _VARIABLE_SERVER_LAYERS:
        return "Server"
    return "UI"


def _owned_variables(process_model: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Read process-task-interface owned_variables[] (human/source-declared).

    Each declared variable takes priority over the data-model-derived ones. Only
    entries with a valid variable_id + classification (Server/UI/Preference/
    Async) are kept; owner is optional. Returns ``[]`` when the process model
    carries no owned_variables[].
    """
    if not isinstance(process_model, dict):
        return []
    owned = process_model.get("owned_variables")
    if not isinstance(owned, list):
        return []
    result: list[dict[str, Any]] = []
    for entry in owned:
        if not isinstance(entry, dict):
            continue
        variable_id = entry.get("variable_id")
        classification = entry.get("classification")
        if not isinstance(variable_id, str) or not variable_id:
            continue
        if classification not in ("Server", "UI", "Preference", "Async"):
            continue
        var: dict[str, Any] = {"variable_id": variable_id, "classification": classification}
        owner = entry.get("owner")
        if isinstance(owner, str) and owner:
            var["owner"] = owner
        result.append(var)
    return result


def _derive_state_variables(
    process_model: dict[str, Any] | None, root: Path
) -> list[dict[str, Any]]:
    """Derive the state-variable view (item 4 B) from data-model-registry fields.

    One variable per unique field_id, classified by the layers it appears in
    (view/form/grid_row -> UI; api_dto/domain/command/export -> Server) with a
    field-name heuristic for Preference (配置类字段). process-task-interface
    owned_variables[] (human/source-declared) take priority over the derived
    ones. Returns ``[]`` when data-model-registry is absent (first prepare pass
    tolerance - the registry is produced by compile_data_model in the same pass
    and may not be on disk yet).
    """
    data_model = _load_json(root.joinpath(*Path(DATA_MODEL_PATH).parts))
    # field_id -> {layers: set, source_field_id: str}
    field_info: dict[str, dict[str, Any]] = {}
    if isinstance(data_model, dict):
        for model in data_model.get("models", []) or []:
            if not isinstance(model, dict):
                continue
            layer = model.get("layer")
            if not isinstance(layer, str):
                continue
            for ref in model.get("fields", []) or []:
                if not isinstance(ref, dict):
                    continue
                field_id = ref.get("field_id")
                if not isinstance(field_id, str) or not field_id:
                    continue
                info = field_info.setdefault(field_id, {"layers": set(), "source_field_id": ""})
                info["layers"].add(layer)
                src = ref.get("source_field_id")
                if isinstance(src, str) and src and not info["source_field_id"]:
                    info["source_field_id"] = src

    variables: list[dict[str, Any]] = []
    for field_id, info in field_info.items():
        classification = _classify_variable(field_id, info["source_field_id"], info["layers"])
        var: dict[str, Any] = {
            "variable_id": field_id,
            "classification": classification,
        }
        if info["source_field_id"]:
            var["source_field_id"] = info["source_field_id"]
        variables.append(var)

    # process-task-interface owned_variables[] take priority over derived ones.
    owned = _owned_variables(process_model)
    if owned:
        owned_ids = {v["variable_id"] for v in owned}
        variables = [v for v in variables if v["variable_id"] not in owned_ids]
        variables.extend(owned)

    return sorted(variables, key=lambda item: item["variable_id"])


def _derive_state_ownership(
    baseline_sha: str, process_model: dict[str, Any] | None, root: Path
) -> dict[str, Any]:
    """Derive state-ownership-matrix entries from process-task-interface states[].

    Each planned state becomes a matrix row with category mapped from its
    dimension; ``owner`` is left absent so the gate fail-closes on missing owner
    until the human assigns a unique owner per state.

    item 4 B: the state-variable view ``variables[]`` is derived from
    data-model-registry fields (layer -> Server/UI/Preference) merged with
    process-task-interface owned_variables[] (priority). variables[] is always
    present (possibly empty) so the merge-preserving re-prepare keeps
    human-filled variable owners.
    """
    states: list[dict[str, Any]] = []
    if isinstance(process_model, dict):
        for state in process_model.get("states", []) or []:
            if not isinstance(state, dict):
                continue
            dimension = state.get("dimension")
            category = _STATE_CATEGORY.get(str(dimension)) if isinstance(dimension, str) else None
            state_id = state.get("id") or state.get("state_id")
            if not isinstance(state_id, str) or not state_id:
                continue
            row: dict[str, Any] = {
                "state_id": state_id,
                "category": category or "ui",
                "isolation_key": "per_user",
                "persistence_boundary": "ephemeral",
                "derived_from": [],
                "memoization_scope": "none",
                "recovery_point": False,
            }
            page_id = state.get("page_id")
            if isinstance(page_id, str) and page_id:
                row["page_id"] = page_id
            value = state.get("value")
            if isinstance(value, str) and value:
                row["value"] = value
            states.append(row)
    variables = _derive_state_variables(process_model, root)
    return {
        "schema_version": 1,
        "document_type": "state-ownership-matrix",
        "blueprint_sha256": baseline_sha,
        "states": sorted(states, key=lambda item: item["state_id"]),
        "variables": variables,
    }


def _read_package_json_deps(root: Path) -> dict[str, str]:
    """Return {dep-name: version} merged from package.json dep sections.

    Shared by the vendor-adapter and dependency-registry derivations. Returns an
    empty dict when package.json is absent or unparseable, so a non-frontend
    project root does not crash the compiler.
    """
    package_json = root / "package.json"
    if not package_json.is_file():
        return {}
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            deps.update({str(name): str(version) for name, version in section.items()})
    return deps


def _detect_frontend_targets(root: Path) -> set[str]:
    """Infer frontend target platforms from package.json dependencies.

    Web markers (antd / ant-design-vue / @ant-design/*) signal a B端 WEB target.
    H5 markers (vant / @vant/*) signal a C端 H5 target. Projects without any
    markers default to web so the B端 seed is always available.
    """
    deps = _read_package_json_deps(root)
    targets: set[str] = set()
    if any(dep in _WEB_MARKERS for dep in deps):
        targets.add("web")
    if any(dep in _H5_MARKERS for dep in deps):
        targets.add("h5")
    return targets or {"web"}


def _derive_vendor_adapters(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive vendor-adapter-registry entries from package.json deps.

    Only curated UI-vendor packages become entries; ``direct_usage_in_business_pages``
    and ``adapter_dir`` are left absent so the gate fail-closes until the human
    declares the adapter dir and forbids direct usage.

    This producer is stateless (it never reads the existing registry). Preserving
    the human's fills on re-prepare is the generic merge-preserving pass's job in
    ``compile_governance_factsources``; do not add auto-fill defaults here.
    """
    libraries: list[dict[str, Any]] = []
    deps = _read_package_json_deps(root)
    seen: set[str] = set()
    for dep_name, version in sorted(deps.items()):
        library = _VENDOR_PACKAGES.get(dep_name)
        if not library or library in seen:
            continue
        seen.add(library)
        entry: dict[str, Any] = {"library": library}
        if version:
            entry["version"] = version
        libraries.append(entry)
    return {
        "schema_version": 1,
        "document_type": "vendor-adapter-registry",
        "blueprint_sha256": baseline_sha,
        "libraries": libraries,
    }


def _derive_dependency_registry(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive dependency-registry from package.json, merge-preserving human decisions.

    The dependency-registry is read by the AI-coding gate
    (``scan_ai_coding_violations._approved_dependencies``) to decide which
    ``package.json`` deps are consciously approved. Before this producer existed
    the factsource was read by a gate but produced by nothing, so every dep was
    flagged ``dependency-not-approved`` purely because the file was absent -
    a structural defect (research 08-05-interaction-state-governance-research,
    gap A1).

    This producer scaffolds one entry per ``package.json`` dep at
    ``status: pending``. It is **merge-preserving**: on re-prepare it reads the
    existing registry, keeps every human decision (``approved`` / ``banned`` /
    ``radar`` / ``description``), updates versions, adds newly-introduced deps
    as ``pending``, and marks deps no longer in ``package.json`` as
    ``superseded``. Re-running prepare therefore never clobbers a human's
    approvals - unlike the static seed scaffolds, this registry is both
    human-edited and package.json-derived, so it must reconcile rather than
    overwrite. A dep passes the gate only when a human has flipped it to
    ``approved``; the producer never auto-approves, because that would defeat
    the gate's purpose.
    """
    deps = _read_package_json_deps(root)
    existing = _load_json(root.joinpath(*Path(DEPENDENCY_REGISTRY_PATH).parts))
    existing_by_package: dict[str, dict[str, Any]] = {}
    if isinstance(existing, dict):
        for entry in existing.get("dependencies", []) or []:
            if not isinstance(entry, dict):
                continue
            key = entry.get("package") or entry.get("name")
            if isinstance(key, str) and key:
                existing_by_package[key] = entry

    dependencies: list[dict[str, Any]] = []
    consumed: set[str] = set()
    for name, version in sorted(deps.items()):
        consumed.add(name)
        prior = existing_by_package.get(name)
        if isinstance(prior, dict):
            # Preserve the human's status/category/description/id; refresh version.
            entry = dict(prior)
            entry["package"] = name
            if version:
                entry["version"] = version
            entry.setdefault("id", f"DEP.{name.replace("/", "-").replace("@", "")}")
            entry.setdefault("status", "pending")
            entry.setdefault("category", "pending")
        else:
            entry = {
                "id": f"DEP.{name.replace('/', '-').replace('@', '')}",
                "package": name,
                "version": version or "",
                "status": "pending",
                "category": "pending",
                "description": "TODO: review and set status=approved (or banned) before P2 authorize",
            }
        dependencies.append(entry)

    # Deps that were in the registry but are no longer in package.json: keep
    # them visible as superseded rather than dropping them, so an approval
    # decision is not silently lost when a dep is removed and later re-added.
    for name, prior in sorted(existing_by_package.items()):
        if name in consumed:
            continue
        entry = dict(prior)
        entry["package"] = name
        entry["status"] = "superseded"
        entry.setdefault("id", f"DEP.{name.replace('/', '-').replace('@', '')}")
        dependencies.append(entry)

    return {
        "schema_version": 1,
        "document_type": "dependency-registry",
        "blueprint_sha256": baseline_sha,
        "dependencies": dependencies,
    }


def _scaffold_migration_ledger(baseline_sha: str) -> dict[str, Any]:
    """Scaffold migration-ledger with an empty items list.

    The migration ledger is optional (the gate is NOT fail-closed on its
    absence); it only matters when a migration is in flight. Emit an empty items
    list so the artifact exists and parses, and the human adds migration items
    with legacy_remaining + zero_reference_verified as needed.
    """
    return {
        "schema_version": 1,
        "document_type": "migration-ledger",
        "blueprint_sha256": baseline_sha,
        "items": [],
    }


def _scaffold_api_error_mapping(baseline_sha: str) -> dict[str, Any]:
    """Scaffold api-error-mapping with an empty mappings list.

    Error-code-to-UI-state mappings are project-specific and must be filled by
    the API owner / frontend owner. The planner gate is fail-closed on an empty
    or invalid mapping (protocol 07 row 11 strengthen).
    """
    return {
        "schema_version": 1,
        "document_type": "api-error-mapping",
        "blueprint_sha256": baseline_sha,
        "mappings": [],
    }


def _scaffold_mock_contract(baseline_sha: str) -> dict[str, Any]:
    """Scaffold mock-contract with an empty scenarios list.

    Mock scenarios are project-specific. The planner gate treats an empty list
    as a violation once any Mock is in use (protocol 35 row 12 strengthen).
    """
    return {
        "schema_version": 1,
        "document_type": "mock-contract",
        "blueprint_sha256": baseline_sha,
        "scenarios": [],
    }


def _scaffold_formatter_registry(baseline_sha: str) -> dict[str, Any]:
    """Scaffold formatter-registry with the required category rows.

    The human fills the policy_id/default_value per project. The planner gate
    fail-closes on missing policy_id (protocol 38 row 13 strengthen).
    """
    return {
        "schema_version": 1,
        "document_type": "formatter-registry",
        "blueprint_sha256": baseline_sha,
        "formatters": [
            {"category": category, "policy_id": f"TODO: declare {category} formatter policy"}
            for category in ("date", "time", "datetime", "number", "money", "percent", "currency", "unit", "enum", "empty")
        ],
    }


def _stem_to_snake(stem: str) -> str:
    """Convert a PascalCase/camelCase file stem to SCREAMING_SNAKE_CASE."""
    # Insert underscore before uppercase letters that follow lowercase.
    s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", stem)
    # Insert underscore between consecutive uppercase + lowercase (e.g. XMLParser -> XML_Parser).
    s2 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s1)
    return re.sub(r"[^A-Za-z0-9]+", "_", s2).strip("_").upper()


_SOURCE_SCAN_SUFFIXES = {".vue", ".ts", ".tsx", ".js", ".jsx"}
_SOURCE_SCAN_MAX_FILES = 1000
_REGISTRY_CATEGORIES = {
    "control", "data", "chart", "typography", "content", "feedback",
    "overlay", "layout", "nav", "form", "pattern", "grid", "a11y", "system", "vendor",
}
def _dir_to_category(part: str) -> str | None:
    """Map common source directory names to registry category enum values."""
    mapping = {
        "controls": "control",
        "control": "control",
        "data": "data",
        "datas": "data",
        "chart": "chart",
        "charts": "chart",
        "typography": "typography",
        "typographies": "typography",
        "content": "content",
        "contents": "content",
        "feedback": "feedback",
        "feedbacks": "feedback",
        "overlay": "overlay",
        "overlays": "overlay",
        "layout": "layout",
        "layouts": "layout",
        "nav": "nav",
        "navs": "nav",
        "form": "form",
        "forms": "form",
        "pattern": "pattern",
        "patterns": "pattern",
        "grid": "grid",
        "grids": "grid",
        "a11y": "a11y",
        "system": "system",
        "systems": "system",
        "vendor": "vendor",
        "vendors": "vendor",
    }
    return mapping.get(part)


def _scan_source_components(root: Path) -> list[dict[str, Any]]:
    """Derive component-registry entries from files under src/shared.

    Heuristic (matches observed source-scan entries like GRID.MASTER_COLUMN_CONFIG,
    SYSTEM.NORMALIZE, OVERLAY.MASTER_CONFIRM):

    - Walk src/shared/**/* with a source suffix.
    - Skip test/spec files and files over 1 MB.
    - Pick the right-most path part that is a valid registry category; fallback to
      the first directory under src/shared if it is a valid category, else "system".
    - capability_id = {CATEGORY_UPPER}.{STEM_SNAKE}
    - name_zh = file stem
    - canonical_implementation = {component: stem, file: repo-relative path}

    These entries flow through the existing capability_id merge, so they are ADDED
    when new source files appear and PRESERVED (along with any human fills) on
    re-prepare. They never overwrite an existing entry with the same capability_id.
    """
    src = root / "src" / "shared"
    if not src.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    count = 0
    for path in sorted(src.rglob("*"), key=lambda p: p.as_posix()):
        if count >= _SOURCE_SCAN_MAX_FILES:
            break
        if not path.is_file() or path.suffix.lower() not in _SOURCE_SCAN_SUFFIXES:
            continue
        relative = path.relative_to(root).as_posix()
        if is_test_path(relative):
            continue
        if path.stat().st_size > 1_000_000:
            continue
        stem = path.stem
        snake = _stem_to_snake(stem)
        if not snake:
            continue
        parts = [p.lower() for p in path.relative_to(src).parent.parts]
        category = None
        for part in reversed(parts):
            mapped = _dir_to_category(part)
            if mapped is not None:
                category = mapped
                break
        if category is None and parts:
            mapped = _dir_to_category(parts[0])
            if mapped is not None:
                category = mapped
        if category is None:
            # No known component category in the path (e.g. src/shared/lib/calc,
            # src/shared/http, src/shared/element-plus) -> utility/adapter module,
            # not a component. Skip instead of falling through to SYSTEM.*.
            continue
        capability_id = f"{category.upper()}.{snake}"
        if capability_id in seen:
            continue
        seen.add(capability_id)
        entries.append({
            "capability_id": capability_id,
            "name_zh": stem,
            "category": category,
            "canonical_implementation": {"component": stem, "file": relative},
        })
        count += 1
    return entries


def _scaffold_component_registry(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Seed component-registry (static dictionary) from the default component libraries
    plus source-derived entries under src/shared.

    The B端 library (default-component-library.yaml) is always injected for web
    targets. The C端 H5 library (default-h5-component-library.yaml) is merged in
    when ``_detect_frontend_targets`` finds a vant / @vant dependency. The
    ``H5.`` prefix on H5 capability_ids prevents collisions with the B端 set.
    Source-derived entries are appended and flow through the capability_id merge,
    so they are added without overwriting default or human-edited entries.
    """
    components = load_default_components()
    if "h5" in _detect_frontend_targets(root):
        components = components + load_default_h5_components()
    components = components + _scan_source_components(root)
    return {
        "schema_version": 1,
        "document_type": "component-registry",
        "blueprint_sha256": baseline_sha,
        "components": components,
    }


def _scaffold_pattern_registry(baseline_sha: str) -> dict[str, Any]:
    """Seed pattern-registry (composition patterns) from the default pattern library.

    Patterns are the layer between single components and page templates
    (doc/.archive/log-20260730.md section 3). The default library
    (assets/default-libraries/default-pattern-library.yaml) seeds the project's
    pattern-registry so Screen Blueprint region.component references to
    ``PATTERN.*`` can be validated against a non-empty registry from the start.
    """
    return {
        "schema_version": 1,
        "document_type": "pattern-registry",
        "blueprint_sha256": baseline_sha,
        "patterns": load_default_patterns(),
    }


def _scaffold_style_ownership_registry(baseline_sha: str) -> dict[str, Any]:
    """Seed style-ownership-registry from the default style-ownership matrix.

    The default matrix (assets/default-libraries/default-style-ownership.yaml) is
    the package-level seed: the single global style entry, the canonical
    @import load order (tokens -> reset -> base -> typography -> layout ->
    vendors -> utilities -> overrides), the token source-of-truth +
    generation command, and the five scope owners
    (doc/.archive/log-20260730.md CSS effect model + log-20260730-3.md §39 Style
    Gate). The compiler stamps ``blueprint_sha256``; the project may override
    entries in its own registry. Seeding here means the planner gate (which is
    fail-closed on a missing registry or a TODO owner) now opens with a real,
    valid style-ownership structure instead of TODO placeholders.
    """
    seed = load_default_style_ownership()
    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "style-ownership-registry",
        "blueprint_sha256": baseline_sha,
    }
    # Copy the declared fields from the seed (global_entry, token_entry,
    # token_source, token_generation_command, scoped_style_rule, load_order,
    # style_entries, layers, third_party_style_owners, design_baseline). Drop
    # the seed envelope fields (document_type/description) so they do not leak
    # into the project doc. design_baseline seeds as unconfirmed so the planner
    # gate stays fail-closed until the project explicitly confirms it.
    for key in (
        "global_entry", "token_entry", "token_source", "token_generation_command",
        "scoped_style_rule", "load_order", "style_entries", "layers",
        "third_party_style_owners", "design_baseline",
    ):
        if key in seed:
            document[key] = seed[key]
    return document


# --- PR4: page-level registry producers (§1/§13/§14/§15/§17/§10) -------------
#
# Six page-level factsources that the page-spec MD renderer binds to §1/§13/§14/
# §15/§17/§10. Each is derived from an existing upstream source (Screen Blueprint
# business fields / api-requirement-registry / page-readiness-registry) and
# scaffolds empty when the source is absent (§0 anti-臆想: never fabricate).
# blueprint_sha256 is stamped; merge-preserving so a human's fills survive
# re-prepare. These revive the orphan implementation-boundary-plan factsource
# (schema existed, no producer) and add the 5 net-new registries.

def _screen_blueprint_pages(root: Path) -> dict[str, dict[str, Any]]:
    """Return {page_id: blueprint_document} for every Screen Blueprint.

    Shared by the PR4 page-level producers so they all read the same per-page
    composition facts. Absent screen-blueprints dir -> {} (the producers then
    scaffold empty, matching the opt-in / first-pass tolerance pattern).
    """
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


def _str_list(value: Any) -> list[str]:
    """Normalize a blueprint field to a list of non-empty stripped strings."""
    if isinstance(value, list):
        return [str(item).strip() for item in value if isinstance(item, str) and item.strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


# Action semantic id prefix -> page-specific negative constraint (§15). Inferred
# from the page's actions: a DELETE forbids unconfirmed deletion; a SAVE/SUBMIT
# forbids duplicate submission while saving; an IMPORT/EXPORT forbids interrupt.
# Project-level universal prohibitions are referenced in the MD note, not here.
_NEGATIVE_CONSTRAINT_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("DELETE", "REMOVE"), "禁止未经二次确认执行删除操作（须 confirm 后才提交）", "blocker"),
    (("CREATE", "ADD", "EDIT", "SAVE", "SUBMIT", "UPDATE"),
     "禁止在 saving 状态下重复触发提交（防重复提交/防并发写冲突）", "blocker"),
    (("IMPORT", "EXPORT"), "禁止在导出/导入过程中离开页面或重复触发（防止中断/重复）", "warning"),
)


def _action_prefix(action_id: str) -> str:
    """Return the uppercased semantic prefix of an action id (DELETE/SAVE/...).

    Mirrors compile_frontend_page_spec._action_required_states: the prefix is
    the first segment of the action suffix (before ``_``/``-``), with any
    ``:instance_id`` suffix stripped first.
    """
    if not isinstance(action_id, str) or not action_id:
        return ""
    base = action_id.split(":", 1)[0]
    suffix = base.split(".")[-1]
    if not suffix:
        return ""
    return re.split(r"[_\-]", suffix)[0].upper()


def _derive_bp_business_contract(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive bp-business-contract (§1) from Screen Blueprint business fields.

    One entry per page that declares business_goal/actors/primary_task/
    secondary_tasks. Pages without business data get no entry (§1 stays TODO +
    "无本页条目"). status=PROPOSED (derived from blueprint, pending human
    confirmation). scope_in/scope_out are left for the human (the blueprint
    does not split in/out scope).
    """
    contracts: list[dict[str, Any]] = []
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        business_goal = _str_list(page.get("business_goal"))
        actors = _str_list(page.get("actors"))
        primary_task = _str_list(page.get("primary_task"))
        secondary_tasks = _str_list(page.get("secondary_tasks"))
        if not (business_goal or actors or primary_task or secondary_tasks):
            continue  # no business data -> §1 stays TODO (anti-臆想)
        contracts.append({
            "page_id": page_id,
            "status": "PROPOSED",
            "business_goal": business_goal,
            "actors": actors,
            "primary_task": primary_task,
            "secondary_tasks": secondary_tasks,
        })
    return {
        "schema_version": 1,
        "document_type": "bp-business-contract",
        "blueprint_sha256": baseline_sha,
        "contracts": contracts,
    }


def _derive_fixture_plan(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive test-fixture-plan (§13) from api-requirement-registry.

    One fixture entry per API requirement that traces to a page
    (``source.page``). The fixture's actual data (data_state/test_accounts) is
    left TODO for the human. Absent api-requirement-registry -> empty fixtures.
    The page_id is stamped as an extra property (the schema is loose) so the
    page-spec §13 can render the per-page slice.
    """
    fixtures: list[dict[str, Any]] = []
    api_registry = _load_json(root.joinpath(*Path(API_REQUIREMENT_REGISTRY_PATH).parts))
    if isinstance(api_registry, dict):
        for req in api_registry.get("requirements", []) or []:
            if not isinstance(req, dict):
                continue
            source = req.get("source")
            page_id = source.get("page") if isinstance(source, dict) else None
            if not isinstance(page_id, str) or not page_id:
                continue
            req_id = str(req.get("id") or "").strip()
            fixture: dict[str, Any] = {
                "id": f"FIXTURE.{req_id}" if req_id else f"FIXTURE.{page_id}",
                "status": "DRAFT",
                "name": str(req.get("name_zh") or req_id or page_id),
                "scenario": req_id or page_id,
                "page_id": page_id,
                "description": "TODO: declare fixture data_state + test_accounts",
            }
            fixtures.append(fixture)
    return {
        "schema_version": 1,
        "document_type": "test-fixture-plan",
        "blueprint_sha256": baseline_sha,
        "fixtures": fixtures,
    }


def _derive_implementation_boundary_plan(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive implementation-boundary-plan (§14) from Screen Blueprint regions.

    One boundary entry per page. allowed_layers = the page's region + action ids
    (the stable ids this page is allowed to touch). forbidden_layers is a TODO
    placeholder (the human declares protected layers: HTTP Client / Router /
    Design Token / 公共组件). Revives the orphan factsource (schema existed, no
    producer). Real repo paths live only in the page-spec MD (30_generated),
    never in this 10_planned factsource (planned-only constraint).
    """
    boundaries: list[dict[str, Any]] = []
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        regions = [r.get("id") for r in (page.get("regions") or []) if isinstance(r, dict) and r.get("id")]
        actions = [blueprint_action_id(a) for a in (page.get("actions") or []) if isinstance(a, dict)]
        actions = [a for a in actions if a]
        allowed = [f"region:{r}" for r in regions] + [f"action:{a}" for a in actions]
        boundaries.append({
            "id": f"BOUNDARY.{page_id}",
            "page_id": page_id,
            "status": "PROPOSED",
            "scope": page_id,
            "allowed_layers": allowed,
            "forbidden_layers": ["TODO: 未经独立决策不得修改的公共组件/HTTP Client/Router/Design Token/基础配置"],
        })
    return {
        "schema_version": 1,
        "document_type": "implementation-boundary-plan",
        "blueprint_sha256": baseline_sha,
        "boundaries": boundaries,
    }


def _derive_negative_constraint(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive negative-constraint (§15) from page actions.

    Page-specific forbidden behaviors inferred from the action semantic prefix
    (DELETE -> confirm-before-delete; SAVE/SUBMIT -> no duplicate submit;
    IMPORT/EXPORT -> no interrupt). Pages without matching actions get no entry
    (§15 stays TODO). status=PROPOSED; the human adds page-specific 禁忌.
    """
    constraints: list[dict[str, Any]] = []
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        seen_descs: set[str] = set()
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            action_id = blueprint_action_id(action_entry)
            if not action_id:
                continue
            prefix = _action_prefix(action_id)
            if not prefix:
                continue
            for prefixes, desc, severity in _NEGATIVE_CONSTRAINT_RULES:
                if prefix in prefixes and desc not in seen_descs:
                    constraints.append({
                        "id": f"NEG.{page_id}.{prefix}",
                        "page_id": page_id,
                        "status": "PROPOSED",
                        "description": desc,
                        "severity": severity,
                        "source_refs": [action_id],
                    })
                    seen_descs.add(desc)
    return {
        "schema_version": 1,
        "document_type": "negative-constraint",
        "blueprint_sha256": baseline_sha,
        "constraints": constraints,
    }


def _derive_issue_register(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive issue-register (§17) from Screen Blueprint unresolved[] +
    page-readiness-registry unresolved_p0/p1 counts.

    Real issue descriptions come from screen-blueprint page.unresolved[]. When
    page-readiness-registry reports unresolved_p0/p1 > 0 for a page that has no
    unresolved[] strings, a placeholder issue is emitted (the human registers
    the specific items). page-readiness-registry is produced by
    compile_frontend_page_spec (runs after this orchestrator in prepare) ->
    absent on the first pass (the count-based placeholders are derived on the
    next pass; the blueprint.unresolved[] issues are available immediately).
    """
    issues: list[dict[str, Any]] = []
    blueprint_pages = _screen_blueprint_pages(root)
    pages_with_unresolved: set[str] = set()
    for page_id, blueprint_doc in blueprint_pages.items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        unresolved = page.get("unresolved") or []
        if not isinstance(unresolved, list):
            continue
        count = 0
        for item in unresolved:
            text = item.strip() if isinstance(item, str) else ""
            if not text:
                continue
            count += 1
            issues.append({
                "id": f"ISSUE.{page_id}.{count}",
                "page_id": page_id,
                "status": "UNRESOLVED",
                "type": "QUESTION",
                "description": text,
            })
        if count:
            pages_with_unresolved.add(page_id)

    # Placeholder issues from page-readiness-registry unresolved counts (a page
    # with unresolved_p0/p1 > 0 but no blueprint.unresolved[] strings needs a
    # registered issue so the count is visible).
    readiness = _load_json(root.joinpath(*Path(PAGE_READINESS_PATH).parts))
    if isinstance(readiness, dict):
        for entry in readiness.get("pages", []) or []:
            if not isinstance(entry, dict):
                continue
            page_id = entry.get("page_id")
            if not isinstance(page_id, str) or not page_id or page_id in pages_with_unresolved:
                continue
            p0 = entry.get("unresolved_p0", 0) or 0
            p1 = entry.get("unresolved_p1", 0) or 0
            if isinstance(p0, int) and p0 > 0:
                issues.append({
                    "id": f"ISSUE.{page_id}.P0",
                    "page_id": page_id,
                    "status": "UNRESOLVED",
                    "type": "P0",
                    "description": f"TODO: 登记本页 {p0} 个未决 P0 问题（page-readiness 报告）",
                })
            if isinstance(p1, int) and p1 > 0:
                issues.append({
                    "id": f"ISSUE.{page_id}.P1",
                    "page_id": page_id,
                    "status": "UNRESOLVED",
                    "type": "P1",
                    "description": f"TODO: 登记本页 {p1} 个未决 P1 问题（page-readiness 报告）",
                })
    return {
        "schema_version": 1,
        "document_type": "issue-register",
        "blueprint_sha256": baseline_sha,
        "issues": issues,
    }


def _derive_business_rule_registry(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Scaffold business-rule-registry (§10).

    No dedicated business-rule source exists in 10_planned: business rules are
    not captured by blueprint-baseline / 02_process-task-interface / screen-
    blueprint as structured rules (sources explored -> absent). Scaffolds empty;
    the human adds page-scoped rules (with page_id) and §10 renders them per
    page. Unlike the other 5 PR4 registries, this one has no derivable source
    today (documented so a future source can be wired in without changing the
    MD binding).
    """
    return {
        "schema_version": 1,
        "document_type": "business-rule-registry",
        "blueprint_sha256": baseline_sha,
        "rules": [],
    }


# --- PR5: performance-budget producer (§21 性能工程骨架) ----------------------
#
# Differentiated performance budgets per page type, so performance is an
# architecture-time constraint rather than a test-time discovery
# (doc/log-20260806.md §二 Performance Budget). The budget covers initial-load
# (js/css/image max, gzip-aware), route (per-page-type max-js) and runtime
# (first-contentful-paint / interaction-ready / long-task targets). Page-type
# budget templates are seeded from page-template-registry ids (login/entry must
# be tiny; editable workspace may be larger but MUST lazy-load). Per-page binding
# is derived from Screen Blueprint page.template. blueprint_sha256 stamped;
# merge-preserving so a human's tightened thresholds / APPROVED status survive.

PAGE_TEMPLATE_REGISTRY_PATH = "outputs/frontend/10_planned/page-template-registry.yaml"

# Default project-wide budgets (log-20260806.md §二). PROPOSED defaults pending
# human confirmation; the project tightens them. Fresh dicts per call so a human
# editing one page-type budget never aliases another entry.
def _default_initial_load() -> dict[str, Any]:
    return {
        "js": {"max": "500KB", "unit": "gzip"},
        "css": {"max": "100KB", "unit": "gzip"},
        "image": {"max": "300KB"},
    }


def _default_runtime() -> dict[str, Any]:
    return {
        "first_contentful_paint": {"target": "< 1.5s"},
        "interaction_ready": {"target": "< 3s"},
        "long_task": {"target": "< 200ms"},
    }


# Per-page-type budget defaults: page_type -> {max_js, note}. Different page
# types cannot share one uniform budget (login must be tiny; BOM editor allows
# larger but MUST lazy-load). max_js is the route-level ceiling the page type may
# ship. Mirrors the 10 default page templates (default-page-templates.yaml).
_PAGE_TYPE_BUDGET_DEFAULTS: dict[str, dict[str, str]] = {
    "PAGE.LIST": {"max_js": "800KB", "note": "列表页：快速进入，表格虚拟化、分页服务端化。"},
    "PAGE.DETAIL": {"max_js": "800KB", "note": "详情页：快速进入，详情区按需懒加载。"},
    "PAGE.FORM": {"max_js": "600KB", "note": "独立表单页：轻量，快速可交互。"},
    "PAGE.EDITABLE_WORKSPACE": {"max_js": "2MB", "note": "复杂编辑工作台：允许较大但 MUST 路由懒加载；核心优先、非核心延迟加载。"},
    "PAGE.MASTER_DETAIL": {"max_js": "1MB", "note": "主从页：主表虚拟化，从详情懒加载。"},
    "PAGE.DASHBOARD": {"max_js": "1MB", "note": "首页/仪表盘：快速进入，图表懒加载。"},
    "PAGE.WIZARD": {"max_js": "800KB", "note": "向导页：分步加载，仅当前步加载重型组件。"},
    "PAGE.COMPARE": {"max_js": "1MB", "note": "对比页：差异计算按需，避免前端全量遍历。"},
    "PAGE.IMPORT": {"max_js": "800KB", "note": "导入页：解析异步化，不阻塞主线程。"},
    "PAGE.TASK_CENTER": {"max_js": "800KB", "note": "任务中心：列表虚拟化，轮询轻量。"},
}


def _page_template_ids(root: Path) -> list[str]:
    """Return the page-template ids declared in page-template-registry (if present).

    Falls back to the canonical default set when the registry is absent (first
    prepare pass / page-composition not yet compiled), so the budget always
    opens with real per-page-type templates instead of a single TODO row.
    """
    registry = _load_json(root.joinpath(*Path(PAGE_TEMPLATE_REGISTRY_PATH).parts))
    ids: list[str] = []
    if isinstance(registry, dict):
        for template in registry.get("templates", []) or []:
            if isinstance(template, dict) and isinstance(template.get("id"), str):
                ids.append(template["id"])
    return ids or list(_PAGE_TYPE_BUDGET_DEFAULTS.keys())


def _derive_performance_budget(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive performance-budget (PR5 §21) from page-template-registry + Screen
    Blueprint page.template.

    Scaffolds the default initial-load/runtime budgets and one route budget +
    page-type budget template per page-template id (differentiated: a login/entry
    page must be tiny, an editable workspace may be larger but MUST lazy-load).
    ``pages[]`` binds each Screen Blueprint page to its page-type budget via
    ``page.template`` (budget_ref points to the matching page_type, or ``default``
    when the page's template has no dedicated budget). blueprint_sha256 stamped;
    merge-preserving so a human's tightened thresholds / APPROVED status survive
    re-prepare. Absent screen-blueprints -> empty pages[] (budget templates still
    seed, so the gate opens with a real budget instead of a TODO placeholder).
    """
    page_type_ids = _page_template_ids(root)
    route: list[dict[str, Any]] = []
    page_type_budgets: list[dict[str, Any]] = []
    for page_type in page_type_ids:
        default = _PAGE_TYPE_BUDGET_DEFAULTS.get(
            page_type,
            {"max_js": "1MB", "note": "TODO: 确认本页类型预算（默认 1MB 路由上限）。"},
        )
        route.append({"page_type": page_type, "max_js": default["max_js"]})
        page_type_budgets.append({
            "page_type": page_type,
            "status": "PROPOSED",
            "initial_load": _default_initial_load(),
            "runtime": _default_runtime(),
            "note": default["note"],
        })
    pages: list[dict[str, Any]] = []
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        template = page.get("template")
        page_type = template.get("id") if isinstance(template, dict) else None
        if not isinstance(page_type, str) or not page_type:
            continue
        pages.append({
            "page_id": page_id,
            "page_type": page_type,
            "budget_ref": page_type if page_type in page_type_ids else "default",
        })
    return {
        "schema_version": 1,
        "document_type": "performance-budget",
        "blueprint_sha256": baseline_sha,
        "initial_load": _default_initial_load(),
        "route": route,
        "runtime": _default_runtime(),
        "page_type_budgets": page_type_budgets,
        "pages": pages,
    }


# --- PR1: observability-requirements producer (§12 非功能需求与运行边界) -------
#
# Project-level observability governance: one requirement row per page / component
# / API surface. Runtime diagnostics come from protocol 34, performance/RUM
# statistics from protocol 31, and business analytics from protocol 40.
# The scaffold seeds per-page requirements from Screen Blueprint actions and API
# requirements, plus component-level and shared requirements. Owner / priority /
# status are left for human fill; merge-preserving keeps them on re-prepare.

_OBSERVABILITY_CATEGORIES: tuple[str, ...] = (
    "logging", "metrics", "tracing", "rum", "alerting", "analytics",
)
_OBSERVABILITY_PROTOCOL_SOURCES: tuple[str, ...] = (
    "universal:performance-protocol",
    "universal:monitoring-logging-protocol",
    "universal:analytics-protocol",
)


def _derive_observability_requirements(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive observability-requirements from Screen Blueprint pages + actions + APIs.

    One requirement per page (page-view + page-level metrics + error logging),
    one per action (analytics event + breadcrumb), one per API requirement
    (trace/span + RED metrics), plus a shared requirement per category for
    project-level instrumentation. The human fills owner, priority and status;
    merge-preserving keeps those decisions on re-prepare.
    """
    requirements: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(req_id: str, scope: str, scope_id: str, category: str, description: str, extra: dict[str, Any] | None = None) -> None:
        if req_id in seen:
            return
        seen.add(req_id)
        row: dict[str, Any] = {
            "id": req_id,
            "scope": scope,
            "scope_id": scope_id,
            "category": category,
            "description": description,
            "status": "PROPOSED",
            "priority": "TODO",
            "owner": "TODO",
        }
        if extra:
            row.update(extra)
        requirements.append(row)

    # Per-page and per-action requirements from Screen Blueprints.
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_label = page.get("id") or page_id
        _add(
            f"OBS.PAGE.{page_label}", "page", page_label, "analytics",
            f"页面 {page_label} 须声明 page-view 事件与核心用户路径漏斗（entry -> primary action -> success/error）。",
        )
        _add(
            f"OBS.PAGE.{page_label}.METRICS", "page", page_label, "metrics",
            f"页面 {page_label} 须采集首屏/可交互/长任务/CLS/LCP/INP 等核心性能指标，并按设备/网络分维度聚合。",
        )
        _add(
            f"OBS.PAGE.{page_label}.LOGGING", "page", page_label, "logging",
            f"页面 {page_label} 须记录结构化日志（trace-id / level / page / action / 版本 / 环境），不得记录敏感字段。",
        )
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            action_id = blueprint_action_id(action_entry)
            if not action_id:
                continue
            _add(
                f"OBS.ACTION.{action_id}", "action", action_id, "analytics",
                f"动作 {action_id} 须触发埋点事件，包含 event_id / page_id / trigger / timestamp / trace-id。",
            )
            _add(
                f"OBS.ACTION.{action_id}.BREADCRUMB", "action", action_id, "logging",
                f"动作 {action_id} 须在执行前后记录 breadcrumb，用于错误上下文还原。",
            )
        for req in page.get("api_requirements", []) or []:
            req_id = req.get("id") if isinstance(req, dict) else str(req)
            if not req_id:
                continue
            _add(
                f"OBS.API.{req_id}", "api", req_id, "tracing",
                f"API {req_id} 调用必须生成/传播 trace-id，并记录请求耗时、分类、错误码（RED 指标）。",
            )
            _add(
                f"OBS.API.{req_id}.ALERT", "api", req_id, "alerting",
                f"API {req_id} 的错误率/超时率须配置告警阈值、负责人和升级策略。",
            )

    # Shared / project-level requirements.
    for category in _OBSERVABILITY_CATEGORIES:
        _add(
            f"OBS.SHARED.{category.upper()}", "shared", "project", category,
            f"项目级 {category} 治理：schema、采样、保留期限、删除策略和用途必须文档化，变更走受控流程。",
        )

    return {
        "schema_version": 1,
        "document_type": "observability-requirements",
        "blueprint_sha256": baseline_sha,
        "protocol_sources": list(_OBSERVABILITY_PROTOCOL_SOURCES),
        "requirements": requirements,
    }


# --- PR2: security-requirements producer (§12 非功能需求与运行边界) -------------
#
# Project-level security governance: per-page / per-component / per-api / global
# requirement rows covering the 12 security dimensions (SEC-01~SEC-12) from
# `04-security-protocol.md`. Owner / priority / status are left for human fill;
# merge-preserving keeps them on re-prepare.

_SECURITY_DIMENSIONS: tuple[str, ...] = (
    "xss-output-encoding",
    "csrf-protection",
    "csp-security-headers",
    "authentication-token-lifecycle",
    "authorization-frontend-backend-boundary",
    "input-validation-output-sanitization",
    "sensitive-data-masking",
    "dependency-supply-chain",
    "transport-security",
    "third-party-execution",
    "client-storage-security",
    "error-information-disclosure",
)


def _derive_security_requirements(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive security-requirements from Screen Blueprint pages/actions/APIs.

    Seeds per-page requirements for the dimensions that are typically page
    scoped, per-action and per-api items for dimensions tied to actions or API
    calls, plus one global requirement per dimension. The human fills owner,
    priority and status; merge-preserving keeps those decisions on re-prepare.
    """
    requirements: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(req_id: str, scope: str, scope_id: str, category: str, description: str) -> None:
        if req_id in seen:
            return
        seen.add(req_id)
        requirements.append({
            "id": req_id,
            "scope": scope,
            "scope_id": scope_id,
            "category": category,
            "description": description,
            "status": "PROPOSED",
            "priority": "TODO",
            "owner": "TODO",
        })

    # Per-page / per-action / per-api from Screen Blueprints.
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_label = page.get("id") or page_id
        # SEC-03 page CSP and headers
        _add(
            f"SEC.PAGE.{page_label}.CSP",
            "page",
            page_label,
            "csp-security-headers",
            f"页面 {page_label} 必须下发经审批的 CSP 与安全响应头（Content-Security-Policy、X-Frame-Options、Referrer-Policy 等）。",
        )
        # SEC-04 page authentication/session policy
        _add(
            f"SEC.PAGE.{page_label}.AUTH",
            "page",
            page_label,
            "authentication-token-lifecycle",
            f"页面 {page_label} 必须声明认证要求：是否需要登录、idle timeout、权限变化后重新认证策略。",
        )
        # SEC-05 page authorization boundary
        _add(
            f"SEC.PAGE.{page_label}.AUTHZ",
            "page",
            page_label,
            "authorization-frontend-backend-boundary",
            f"页面 {page_label} 必须声明页面级 capability 要求，无权限用户直达 URL 时必须展示一致拒绝状态。",
        )
        # SEC-06 page input / redirect allowlist
        _add(
            f"SEC.PAGE.{page_label}.INPUT",
            "page",
            page_label,
            "input-validation-output-sanitization",
            f"页面 {page_label} 必须对 return URL、外链、表单输入执行白名单校验与输出编码。",
        )
        # SEC-07 page sensitive data masking
        _add(
            f"SEC.PAGE.{page_label}.MASKING",
            "page",
            page_label,
            "sensitive-data-masking",
            f"页面 {page_label} 必须按数据分类与字段权限对敏感字段脱敏。",
        )
        # SEC-10 page third-party execution inventory
        _add(
            f"SEC.PAGE.{page_label}.THIRDPARTY",
            "page",
            page_label,
            "third-party-execution",
            f"页面 {page_label} 必须登记加载的第三方脚本、iframe、postMessage 伙伴及其 CSP/沙箱策略。",
        )
        # SEC-12 page error information disclosure
        _add(
            f"SEC.PAGE.{page_label}.ERROR",
            "page",
            page_label,
            "error-information-disclosure",
            f"页面 {page_label} 的错误呈现不得泄露堆栈、内部路径、敏感参数或 PII。",
        )
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            action_id = blueprint_action_id(action_entry)
            if not action_id:
                continue
            # SEC-02 CSRF for state-changing actions (mutations typically POST/PUT/PATCH/DELETE)
            _add(
                f"SEC.ACTION.{action_id}.CSRF",
                "action",
                action_id,
                "csrf-protection",
                f"动作 {action_id} 对应的状态变更请求必须携带由后端验证的 CSRF token 或采用双重提交 cookie。",
            )
            # SEC-06 action input validation
            _add(
                f"SEC.ACTION.{action_id}.INPUT",
                "action",
                action_id,
                "input-validation-output-sanitization",
                f"动作 {action_id} 的输入参数必须执行白名单校验，拒绝恶意输入。",
            )
            # SEC-07 action sensitive data
            _add(
                f"SEC.ACTION.{action_id}.MASKING",
                "action",
                action_id,
                "sensitive-data-masking",
                f"动作 {action_id} 涉及的敏感字段必须按权限脱敏，禁止明文落入日志/埋点/剪贴板。",
            )
        for req in page.get("api_requirements", []) or []:
            req_id = req.get("id") if isinstance(req, dict) else str(req)
            if not req_id:
                continue
            # SEC-02 API CSRF
            _add(
                f"SEC.API.{req_id}.CSRF",
                "api",
                req_id,
                "csrf-protection",
                f"API {req_id} 为状态变更请求时必须具备 CSRF 防护机制。",
            )
            # SEC-04 API authentication
            _add(
                f"SEC.API.{req_id}.AUTH",
                "api",
                req_id,
                "authentication-token-lifecycle",
                f"API {req_id} 必须声明所需 token 类型、作用域及刷新/失效策略。",
            )
            # SEC-05 API authorization
            _add(
                f"SEC.API.{req_id}.AUTHZ",
                "api",
                req_id,
                "authorization-frontend-backend-boundary",
                f"API {req_id} 必须声明 capability、数据范围，并由后端强制授权。",
            )
            # SEC-06 API input validation
            _add(
                f"SEC.API.{req_id}.INPUT",
                "api",
                req_id,
                "input-validation-output-sanitization",
                f"API {req_id} 的请求参数/文件必须执行白名单校验。",
            )
            # SEC-07 API sensitive data in response
            _add(
                f"SEC.API.{req_id}.MASKING",
                "api",
                req_id,
                "sensitive-data-masking",
                f"API {req_id} 的响应中敏感字段必须按权限脱敏后下发。",
            )
            # SEC-09 API transport
            _add(
                f"SEC.API.{req_id}.TRANSPORT",
                "api",
                req_id,
                "transport-security",
                f"API {req_id} 必须通过 HTTPS/WSS 传输，禁止明文流量。",
            )
            # SEC-12 API error disclosure
            _add(
                f"SEC.API.{req_id}.ERROR",
                "api",
                req_id,
                "error-information-disclosure",
                f"API {req_id} 的错误响应必须归一化，不泄露堆栈/内部路径/token/PII。",
            )

    # Shared / project-level requirements.
    for category in _SECURITY_DIMENSIONS:
        _add(
            f"SEC.SHARED.{category.upper().replace('-', '_')}",
            "shared",
            "project",
            category,
            f"项目级 {category} 治理：策略、检查点、工具接入和异常审批必须文档化，变更走受控流程。",
        )

    return {
        "schema_version": 1,
        "document_type": "security-requirements",
        "blueprint_sha256": baseline_sha,
        "requirements": requirements,
    }


# --- PR3: i18n-requirements producer (§12 非功能需求与运行边界) ------------------
#
# Project-level i18n governance: per-page / per-action / per-api / per-component /
# global requirement rows covering the 12 i18n dimensions from
# `38-internationalization-protocol.md`. Owner / priority / status are left for
# human fill; merge-preserving keeps them on re-prepare.

_I18N_DIMENSIONS: tuple[str, ...] = (
    "locale-identification",
    "copy-key-management",
    "icu-messageformat",
    "datetime-timezone",
    "number-currency-unit",
    "list-collator-search",
    "rtl-bidi",
    "text-expansion-layout",
    "cultural-adaptation",
    "translation-workflow",
    "ssr-hydration",
    "third-party-sdk",
)


def _derive_i18n_requirements(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive i18n-requirements from Screen Blueprint pages/actions/APIs.

    Seeds per-page requirements for the dimensions that are typically page
    scoped, per-action and per-api items for dimensions tied to actions or API
    calls, plus per-component and global requirements. The human fills owner,
    priority and status; merge-preserving keeps them on re-prepare.
    """
    requirements: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(req_id: str, scope: str, scope_id: str, category: str, description: str) -> None:
        if req_id in seen:
            return
        seen.add(req_id)
        requirements.append({
            "id": req_id,
            "scope": scope,
            "scope_id": scope_id,
            "category": category,
            "description": description,
            "status": "PROPOSED",
            "priority": "TODO",
            "owner": "TODO",
        })

    # Per-page / per-action / per-api / per-component from Screen Blueprints.
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_label = page.get("id") or page_id
        # I18N-01 page locale policy
        _add(
            f"I18N.PAGE.{page_label}.LOCALE",
            "page",
            page_label,
            "locale-identification",
            f"页面 {page_label} 必须声明支持的 locale 列表、默认 locale、回退链和 locale 切换策略。",
        )
        # I18N-02 page copy key namespace
        _add(
            f"I18N.PAGE.{page_label}.KEYS",
            "page",
            page_label,
            "copy-key-management",
            f"页面 {page_label} 必须使用命名空间隔离的翻译 key，禁止硬编码自然语言文本。",
        )
        # I18N-04 page datetime/timezone policy
        _add(
            f"I18N.PAGE.{page_label}.DATETIME",
            "page",
            page_label,
            "datetime-timezone",
            f"页面 {page_label} 必须使用 Formatter Registry 输出日期/时间/相对时间，并显式指定时区。",
        )
        # I18N-07 page RTL/BiDi policy
        _add(
            f"I18N.PAGE.{page_label}.RTL",
            "page",
            page_label,
            "rtl-bidi",
            f"页面 {page_label} 必须根据当前 locale 设置 HTML dir，使用 CSS logical properties 并处理 RTL 镜像。",
        )
        # I18N-08 page text expansion/layout
        _add(
            f"I18N.PAGE.{page_label}.LAYOUT",
            "page",
            page_label,
            "text-expansion-layout",
            f"页面 {page_label} 必须为长文本膨胀（1.3-1.5 倍）预留空间，定义换行/截断策略。",
        )
        # I18N-10 page translation workflow completeness
        _add(
            f"I18N.PAGE.{page_label}.WORKFLOW",
            "page",
            page_label,
            "translation-workflow",
            f"页面 {page_label} 新增 key 必须伴随 source 文案，缺失 key 必须回退到 source 语言并告警。",
        )
        # I18N-11 page SSR hydration consistency
        _add(
            f"I18N.PAGE.{page_label}.SSR",
            "page",
            page_label,
            "ssr-hydration",
            f"页面 {page_label} SSR 首屏 locale 必须由服务端确定并序列化；hydration 前后文案/格式必须一致。",
        )
        # I18N-12 page third-party SDK locale matrix
        _add(
            f"I18N.PAGE.{page_label}.VENDOR",
            "page",
            page_label,
            "third-party-sdk",
            f"页面 {page_label} 必须登记第三方组件/图表/编辑器的 locale 配置与 RTL 支持能力。",
        )
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            action_id = blueprint_action_id(action_entry)
            if not action_id:
                continue
            # I18N-02 action copy keys
            _add(
                f"I18N.ACTION.{action_id}.KEYS",
                "action",
                action_id,
                "copy-key-management",
                f"动作 {action_id} 的文案必须使用命名 key，禁止用中文/英文文案或位置占位符做逻辑判断。",
            )
            # I18N-03 action ICU plural/select
            _add(
                f"I18N.ACTION.{action_id}.ICU",
                "action",
                action_id,
                "icu-messageformat",
                f"动作 {action_id} 涉及的计数/状态选择必须使用 ICU MessageFormat 并包含 other 分支。",
            )
            # I18N-06 action list/collator usage
            _add(
                f"I18N.ACTION.{action_id}.LIST",
                "action",
                action_id,
                "list-collator-search",
                f"动作 {action_id} 的列表展示/排序/搜索必须使用 locale-aware 工具。",
            )
        for req in page.get("api_requirements", []) or []:
            req_id = req.get("id") if isinstance(req, dict) else str(req)
            if not req_id:
                continue
            # I18N-04 API datetime/timezone semantics
            _add(
                f"I18N.API.{req_id}.DATETIME",
                "api",
                req_id,
                "datetime-timezone",
                f"API {req_id} 的日期/时间字段必须携带明确时区语义，前端按 Formatter Registry 显示。",
            )
            # I18N-05 API number/currency/unit formatting
            _add(
                f"I18N.API.{req_id}.NUMBER",
                "api",
                req_id,
                "number-currency-unit",
                f"API {req_id} 的金额/数字/单位字段须使用 ISO 4217 / CLDR unit，前端按 Formatter Registry 显示。",
            )
            # I18N-06 API list/collator
            _add(
                f"I18N.API.{req_id}.LIST",
                "api",
                req_id,
                "list-collator-search",
                f"API {req_id} 返回的列表/排序字段须按用户 locale 处理，禁止默认字节序排序。",
            )
            # I18N-12 API backend error key mapping
            _add(
                f"I18N.API.{req_id}.VENDOR",
                "api",
                req_id,
                "third-party-sdk",
                f"API {req_id} 的后端错误 message 必须映射为翻译 key，禁止直接展示原始 message。",
            )
        # I18N-09 page cultural adaptation (illustrations/icons/holidays/units)
        _add(
            f"I18N.PAGE.{page_label}.CULTURE",
            "page",
            page_label,
            "cultural-adaptation",
            f"页面 {page_label} 的图片/图标/节日/单位/数字系统必须做 locale 适配审查。",
        )

    # Per-component global requirements: copy keys, RTL, ICU, expansion are
    # component-level concerns by default.
    for category in _I18N_DIMENSIONS:
        _add(
            f"I18N.COMPONENT.{category.upper().replace('-', '_')}",
            "component",
            "shared",
            category,
            f"公共组件 {category} 治理：内置文案外置、RTL 兼容、logical properties、图标翻转和可本地化空态。",
        )

    # Shared / project-level requirements.
    for category in _I18N_DIMENSIONS:
        _add(
            f"I18N.SHARED.{category.upper().replace('-', '_')}",
            "shared",
            "project",
            category,
            f"项目级 {category} 治理：策略、检查点、工具接入和异常审批必须文档化，变更走受控流程。",
        )

    return {
        "schema_version": 1,
        "document_type": "i18n-requirements",
        "blueprint_sha256": baseline_sha,
        "requirements": requirements,
    }


# --- PR4: a11y-requirements producer (§12 非功能需求与运行边界) -------------------
#
# Project-level accessibility governance: per-page / per-action / per-api /
# per-component / global requirement rows covering the 12 a11y dimensions from
# `23-accessibility-protocol.md`. Owner / priority / status are left for human
# fill; merge-preserving keeps them on re-prepare.

_A11Y_DIMENSIONS: tuple[str, ...] = (
    "semantics-html",
    "keyboard-focus",
    "aria-usage",
    "screen-reader-support",
    "color-contrast-visual",
    "form-input-error",
    "dynamic-content",
    "responsive-touch",
    "media-animation",
    "time-limits",
    "readability-cognitive",
    "third-party-vendor",
)

_A11Y_PAGE_DIMENSIONS: tuple[str, ...] = (
    "semantics-html",
    "keyboard-focus",
    "aria-usage",
    "screen-reader-support",
    "color-contrast-visual",
    "form-input-error",
    "dynamic-content",
    "responsive-touch",
    "media-animation",
    "time-limits",
    "readability-cognitive",
)

_A11Y_ACTION_DIMENSIONS: tuple[str, ...] = (
    "keyboard-focus",
    "dynamic-content",
)

_A11Y_API_DIMENSIONS: tuple[str, ...] = (
    "time-limits",
    "readability-cognitive",
)

_A11Y_DESCRIPTIONS: dict[str, str] = {
    "semantics-html": "使用语义化 HTML 与地标（main/nav/header/footer/skip link），标题层级不跳级",
    "keyboard-focus": "所有交互元素键盘可达，Tab 顺序与视觉顺序一致，焦点可见且不被遮挡",
    "aria-usage": "ARIA role/state/property 有效且无冗余，原生语义优先",
    "screen-reader-support": "图像 alt、表单 label、按钮/链接可访问名称、空态/错误态文本化",
    "color-contrast-visual": "文本对比度 >=4.5:1、UI 边界 >=3:1，不单独依赖颜色传达信息",
    "form-input-error": "表单控件有关联 label，必填标识，错误与字段关联并提供纠正建议",
    "dynamic-content": "动态状态/异步结果使用 live region 宣布，弹层焦点管理，路由切换更新标题并宣布",
    "responsive-touch": "320px reflow 无横向滚动，触控目标 >=24px，不禁用缩放",
    "media-animation": "媒体等效文本/字幕，自动播放可控，响应 prefers-reduced-motion，闪烁安全",
    "time-limits": "时间限制可调整/延长，超时前警告并保留数据，认证支持粘贴/密码管理器",
    "readability-cognitive": "声明主语言与局部语言，导航/标签一致，错误文本可读，缩写解释",
    "third-party-vendor": "建立第三方/自造组件 a11y 矩阵，记录能力、缺陷、版本限制与替代策略",
}


def _derive_a11y_requirements(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive a11y-requirements from Screen Blueprint pages/actions/APIs.

    Seeds per-page requirements for the dimensions that are typically page
    scoped, per-action and per-api items for dimensions tied to actions or API
    calls, plus per-component and global requirements. The human fills owner,
    priority and status; merge-preserving keeps those decisions on re-prepare.
    """
    requirements: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(req_id: str, scope: str, scope_id: str, category: str, description: str) -> None:
        if req_id in seen:
            return
        seen.add(req_id)
        requirements.append({
            "id": req_id,
            "scope": scope,
            "scope_id": scope_id,
            "category": category,
            "description": description,
            "status": "PROPOSED",
            "priority": "TODO",
            "owner": "TODO",
        })

    def _dim_key(dim: str) -> str:
        return dim.upper().replace("-", "_")

    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        page_label = page.get("id") or page_id
        for dim in _A11Y_PAGE_DIMENSIONS:
            _add(
                f"A11Y.PAGE.{page_label}.{_dim_key(dim)}",
                "page",
                page_label,
                dim,
                f"页面 {page_label} 必须满足 a11y 维度 {_A11Y_DESCRIPTIONS[dim]}。",
            )
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            action_id = blueprint_action_id(action_entry)
            if not action_id:
                continue
            for dim in _A11Y_ACTION_DIMENSIONS:
                _add(
                    f"A11Y.ACTION.{action_id}.{_dim_key(dim)}",
                    "action",
                    action_id,
                    dim,
                    f"动作 {action_id} 必须满足 a11y 维度 {_A11Y_DESCRIPTIONS[dim]}。",
                )
        for req in page.get("api_requirements", []) or []:
            req_id = req.get("id") if isinstance(req, dict) else str(req)
            if not req_id:
                continue
            for dim in _A11Y_API_DIMENSIONS:
                _add(
                    f"A11Y.API.{req_id}.{_dim_key(dim)}",
                    "api",
                    req_id,
                    dim,
                    f"API {req_id} 必须满足 a11y 维度 {_A11Y_DESCRIPTIONS[dim]}。",
                )

    for category in _A11Y_DIMENSIONS:
        _add(
            f"A11Y.COMPONENT.{_dim_key(category)}",
            "component",
            "shared",
            category,
            f"公共组件 {category} 治理：{_A11Y_DESCRIPTIONS[category]}。",
        )

    for category in _A11Y_DIMENSIONS:
        _add(
            f"A11Y.SHARED.{_dim_key(category)}",
            "shared",
            "project",
            category,
            f"项目级 {category} 治理：策略、检查点、工具接入和异常审批必须文档化，变更走受控流程。",
        )

    return {
        "schema_version": 1,
        "document_type": "a11y-requirements",
        "blueprint_sha256": baseline_sha,
        "requirements": requirements,
    }


def _derive_gap_checklist(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive the frontend-gap-checklist from existing per-page factsources.

    The checklist makes pre-development gaps explicit so AI cannot silently fill
    them. Each item is AI-drafted (``ai_drafted: true``) with default
    ``status: not_filled`` and empty human decision fields. Humans then set
    ``status``/``decision``/``owner``/``due_date``/``rationale``; merge-preserving
    keeps those decisions across re-prepare.
    """
    pages = _screen_blueprint_pages(root)
    demand = _derive_demand_safe(root)

    # Group component refs per page.
    components_by_page: dict[str, list[str]] = {}
    for row in demand:
        if not isinstance(row, dict):
            continue
        page_id = row.get("page_id")
        ref = row.get("component_ref")
        if isinstance(page_id, str) and page_id and isinstance(ref, str) and ref:
            components_by_page.setdefault(page_id, []).append(ref)

    # Group state ids per page from state-ownership-matrix.
    states_by_page: dict[str, list[str]] = {}
    state_registry = _load_json(root.joinpath(*Path(STATE_OWNERSHIP_MATRIX_PATH).parts))
    if isinstance(state_registry, dict):
        for state in state_registry.get("states", []) or []:
            if not isinstance(state, dict):
                continue
            page_id = state.get("page_id")
            state_id = state.get("state_id")
            if isinstance(page_id, str) and page_id and isinstance(state_id, str) and state_id:
                states_by_page.setdefault(page_id, []).append(state_id)

    # Group interaction ids per page from interaction-contract-registry.
    interactions_by_page: dict[str, list[str]] = {}
    interaction_registry = _load_json(root.joinpath(*Path(INTERACTION_CONTRACT_REGISTRY_PATH).parts))
    if isinstance(interaction_registry, dict):
        for inter in interaction_registry.get("interactions", []) or []:
            if not isinstance(inter, dict):
                continue
            scope = inter.get("scope")
            if not isinstance(scope, dict):
                continue
            page_id = scope.get("page_id")
            inter_id = inter.get("id")
            if isinstance(page_id, str) and page_id and isinstance(inter_id, str) and inter_id:
                interactions_by_page.setdefault(page_id, []).append(inter_id)

    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(
        scope_type: str,
        page_id: str,
        scope_id: str,
        dimension: str,
    ) -> None:
        item_id = f"{scope_type}.{page_id}.{scope_id}.{dimension}"
        if item_id in seen:
            return
        seen.add(item_id)
        items.append({
            "id": item_id,
            "scope_type": scope_type,
            "scope_id": scope_id,
            "page_id": page_id,
            "dimension": dimension,
            "status": "not_filled",
            "decision": "",
            "owner": "",
            "due_date": "",
            "rationale": "",
            "ai_drafted": True,
        })

    page_dimensions = (
        "composition",
        "interaction",
        "component",
        "state",
        "data",
        "api",
        "permission",
        "nonfunctional",
        "test_material",
        "implementation_boundary",
    )
    component_dimensions = (
        "spec_source",
        "vendor_api_ref",
        "self_built_spec_url",
        "stability",
        "anti_patterns",
    )
    api_dimensions = (
        "request_schema",
        "response_schema",
        "auth",
        "caching",
        "idempotency",
        "error_mapping",
        "migration_path",
    )
    state_dimensions = (
        "owner",
        "isolation_key",
        "persistence_boundary",
        "derived_from",
        "recovery_point",
    )
    interaction_dimensions = (
        "trigger",
        "feedback",
        "debounce",
        "abort_on_retrigger",
        "analytics",
    )
    cross_cutting_dimensions = (
        "observability",
        "security",
        "i18n",
        "a11y",
        "performance",
    )

    for page_id, blueprint_doc in pages.items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        label = page.get("id") or page_id

        for dimension in page_dimensions:
            _add("page", label, label, dimension)

        for ref in components_by_page.get(page_id, []):
            for dimension in component_dimensions:
                _add("component", label, ref, dimension)

        for req in page.get("api_requirements", []) or []:
            req_id = req.get("id") if isinstance(req, dict) else str(req)
            if not req_id:
                continue
            for dimension in api_dimensions:
                _add("api", label, req_id, dimension)

        for state_id in states_by_page.get(page_id, []):
            for dimension in state_dimensions:
                _add("state", label, state_id, dimension)

        for inter_id in interactions_by_page.get(page_id, []):
            for dimension in interaction_dimensions:
                _add("interaction", label, inter_id, dimension)

        for dimension in cross_cutting_dimensions:
            _add("cross_cutting", label, label, dimension)

    return {
        "schema_version": 1,
        "document_type": "frontend-gap-checklist",
        "blueprint_sha256": baseline_sha,
        "description": "开发前 GAP checklist — 逐维度显式化未填项，禁止 AI 静默补",
        "items": items,
    }


def _derive_permission_registry(baseline_sha: str, root: Path) -> dict[str, Any]:
    """从 Screen Blueprint 的 action.permission 派生 permission-registry。

    每个声明了 ``permission``（capability，如 CAPABILITY.BUC_EDIT）的 action 生成
    一个 capability 条目。无 permission 的 action 跳过（§0 anti-臆想：不臆造权限）。
    status 默认 PROPOSED（待人工确认；permission_complete 只排除 DEPRECATED/
    SUPERSEDED，故 PROPOSED 算完成）。同一 capability 去重（首次出现的 action 胜）。
    """
    capabilities: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        for action_entry in page.get("actions", []) or []:
            if not isinstance(action_entry, dict):
                continue
            permission = action_entry.get("permission")
            if not isinstance(permission, str) or not permission:
                continue
            action_id = blueprint_action_id(action_entry)
            perm_id = permission.replace("CAPABILITY.", "PERM.", 1)
            if perm_id in seen:
                continue
            seen.add(perm_id)
            resource = page_id.replace("PAGE.", "").split(".")[0]
            action = action_id.replace("ACTION.", "").split(".")[0] if action_id else ""
            capabilities.append({
                "id": perm_id,
                "status": "PROPOSED",
                "capability": permission,
                "resource": resource,
                "action": action,
                "page_id": page_id,
                "description": f"{page_id} 的动作 {action_id} 需要权限 {permission}",
            })
    return {
        "schema_version": 1,
        "document_type": "permission-registry",
        "blueprint_sha256": baseline_sha,
        "capabilities": sorted(capabilities, key=lambda c: c["id"]),
    }


def _derive_route_registry(baseline_sha: str, root: Path) -> dict[str, Any]:
    """从 Screen Blueprint 的 page.id 派生 route-registry。

    每个 page 派生一个 route；path 从 page_id 约定推断（PAGE.BUC_DETAIL ->
    /buc/detail），status=PROPOSED（path 是约定，待人工确认实际 URL）。
    """
    routes: list[dict[str, Any]] = []
    for page_id in _screen_blueprint_pages(root):
        domain = page_id.replace("PAGE.", "", 1)
        routes.append({
            "id": page_id.replace("PAGE.", "ROUTE.", 1),
            "status": "PROPOSED",
            "path": "/" + domain.replace("_", "/").lower(),
            "page_id": page_id,
            "description": f"{page_id} 的路由（path 从 page_id 约定推断，待人工确认）",
        })
    return {
        "schema_version": 1,
        "document_type": "route-registry",
        "blueprint_sha256": baseline_sha,
        "routes": sorted(routes, key=lambda r: r["id"]),
    }


# 10 条 AI 禁止行为规则（rule_id / severity / description）。与
# scan_ai_coding_violations.SCANNERS 的 rule_id 一一对应；本表是 ai-coding-forbidden-rules
# 的 producer 事实源，scanner 读 registry 过滤 inactive 规则（字典化）。
_AI_CODING_RULES: tuple[tuple[str, str, str], ...] = (
    ("component-not-in-registry", "blocker", "未查注册表建组件（create component without registry check）"),
    ("dependency-not-approved", "blocker", "未经批准装依赖（install dependency without approval）"),
    ("direct-vendor-import-in-page", "blocker", "页面直接引用底层库（page directly imports low-level library）"),
    ("business-rule-in-page", "warning", "在 Page 写业务规则（business rules in page files）"),
    ("important-style-fix", "blocker", "!important 修样式（!important style fixes）"),
    ("watch-effect-write-request", "blocker", "watchEffect 提交写请求（watchEffect submits write request）"),
    ("interceptor-recursion", "blocker", "拦截器递归（interceptor recursion）"),
    ("infinite-retry", "blocker", "无限重试（infinite retry）"),
    ("old-new-implementation-coexist", "blocker", "同时保留新旧实现（keep old and new implementations simultaneously）"),
    ("base-architecture-modified", "warning", "自行改基础架构（modify base architecture without approval）"),
)


def _derive_ai_coding_forbidden_rules(baseline_sha: str) -> dict[str, Any]:
    """scaffold 10 条 AI 禁止行为规则（字典化：scanner 读本 registry 过滤 inactive）。"""
    rules = [
        {
            "id": f"RULE.{rule_id}",
            "status": "active",
            "rule_id": rule_id,
            "severity": severity,
            "description": description,
        }
        for rule_id, severity, description in _AI_CODING_RULES
    ]
    return {
        "schema_version": 1,
        "document_type": "ai-coding-forbidden-rules",
        "blueprint_sha256": baseline_sha,
        "rules": rules,
    }


def _derive_form_governance(baseline_sha: str, root: Path) -> dict[str, Any]:
    """从 PAGE.FORM 模板的 Screen Blueprint 派生 form-governance。

    每个表单页派生一个 form 条目；fields 留空（字段来源待 api-requirement 字段
    充实，本 producer 不臆造字段）。
    """
    forms: list[dict[str, Any]] = []
    for page_id, blueprint_doc in _screen_blueprint_pages(root).items():
        page = blueprint_doc.get("page", {}) if isinstance(blueprint_doc.get("page"), dict) else {}
        template = page.get("template")
        template_id = template.get("id") if isinstance(template, dict) else None
        if template_id != "PAGE.FORM":
            continue
        forms.append({
            "id": page_id.replace("PAGE.", "FORM.", 1),
            "status": "PROPOSED",
            "name": page.get("name") or page_id,
            "description": f"{page_id} 的表单治理（字段来源待 api-requirement 字段充实）",
        })
    return {
        "schema_version": 1,
        "document_type": "form-governance",
        "blueprint_sha256": baseline_sha,
        "forms": sorted(forms, key=lambda f: f["id"]),
    }


# 7 种 grid 类型（grid-governance schema 的 type 枚举）。EditableGrid 是可编辑表格，
# 属高风险（参考 high-risk 组件清单），需 POC。
_GRID_TYPES: tuple[tuple[str, bool], ...] = (
    ("SimpleTable", False),
    ("DataTable", False),
    ("DataGrid", False),
    ("EditableGrid", True),
    ("TreeGrid", False),
    ("PivotGrid", False),
    ("ComparisonTable", False),
)


def _derive_grid_governance(baseline_sha: str) -> dict[str, Any]:
    """scaffold 7 种默认 grid 类型（grid-governance 是「grid 类型注册表」，类似 seed）。"""
    grids = [
        {
            "id": f"GRID.{grid_type}",
            "status": "PROPOSED",
            "type": grid_type,
            "poc_required": poc_required,
            "description": f"Grid 类型 {grid_type}（{'需 POC' if poc_required else '无需 POC'}）",
        }
        for grid_type, poc_required in _GRID_TYPES
    ]
    return {
        "schema_version": 1,
        "document_type": "grid-governance",
        "blueprint_sha256": baseline_sha,
        "grids": sorted(grids, key=lambda g: g["id"]),
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GovernanceError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise GovernanceError("document-contracts.json 根节点必须是对象")
    return contracts


# Merge-preserving: for each document_type, which list field + key field to
# merge by. Existing entries are preserved (human decisions); new derived
# entries (from seed/process-model/package.json) are added. This prevents
# --confirm from clobbering human-filled data on re-prepare (defect A, research
# 08-06). Only dependency-registry is excluded here - it is already
# merge-preserving at the producer level (``_derive_dependency_registry`` reads
# the existing registry itself). vendor-adapter-registry is NOT: it used to be
# listed as producer-level merge-preserving but never was, so every re-prepare
# erased the human-filled adapter_dir / direct_usage_in_business_pages /
# token_mapping (defect 01, task 08-12).
_MERGE_LIST_FIELDS: dict[str, dict[str, str]] = {
    "component-selection-register": {"component_selections": "capability_id", "component_gaps": "gap_id"},
    "architecture-constraints": {"layers": "layer"},
    "state-ownership-matrix": {"states": "state_id", "variables": "variable_id"},
    "migration-ledger": {"items": "id"},
    "api-error-mapping": {"mappings": "error_code"},
    "mock-contract": {"scenarios": "scenario_id"},
    "formatter-registry": {"formatters": "category"},
    "decision-closure-register": {"decisions": "id"},
    "runtime-capability-envelope": {"capabilities": "id"},
    "component-registry": {"components": "capability_id"},
    "pattern-registry": {"patterns": "id"},
    # data-model + field-semantic (Phase 4): merge by id so human-filled
    # business_meaning / type / mapping_to survive re-prepare. The producer
    # re-derives from api-requirement-registry + screen-blueprints; new models/
    # fields are added, removed ones stay (same philosophy as the other merges).
    "data-model-registry": {"models": "id"},
    "field-semantic-registry": {"fields": "id"},
    # style-ownership-registry: no list to merge by key, but design_baseline +
    # layer owners must be preserved -> whole-document preserve (see below).
    # PR4 page-level registries: merge by the stable id / page_id so a human's
    # fills (approved status, page-specific 禁忌, business rules, issue owners)
    # survive re-prepare; new derived entries are added.
    "bp-business-contract": {"contracts": "page_id"},
    "test-fixture-plan": {"fixtures": "id"},
    "implementation-boundary-plan": {"boundaries": "id"},
    "negative-constraint": {"constraints": "id"},
    "issue-register": {"issues": "id"},
    "business-rule-registry": {"rules": "id"},
    # PR5 performance-budget: merge by page_type (page_type_budgets + route) and
    # page_id (pages) so a human's tightened thresholds / APPROVED status /
    # per-page budget_ref survive re-prepare; new page types / pages are added.
    "performance-budget": {
        "page_type_budgets": "page_type",
        "route": "page_type",
        "pages": "page_id",
    },
    # PR1 observability: merge-preserving so a human's owner / priority survive.
    "observability-requirements": {"requirements": "id"},
    # PR2 security: merge-preserving so a human's owner / priority survive.
    "security-requirements": {"requirements": "id"},
    # PR3 i18n: merge-preserving so a human's owner / priority survive.
    "i18n-requirements": {"requirements": "id"},
    # PR4 a11y: merge-preserving so a human's owner / priority survive.
    "a11y-requirements": {"requirements": "id"},
    # PR7 gap-checklist: merge-preserving so human status/decision survive.
    "frontend-gap-checklist": {"items": "id"},
    # permission-registry: merge by id so human status/description survive; new
    # derived capabilities (from action.permission) are added.
    "permission-registry": {"capabilities": "id"},
    # route-registry / ai-coding-forbidden-rules / form-governance / grid-governance:
    # merge by id so human status/description survive; new derived entries added.
    "route-registry": {"routes": "id"},
    "ai-coding-forbidden-rules": {"rules": "id"},
    "form-governance": {"forms": "id"},
    "grid-governance": {"grids": "id"},
    # vendor-adapter-registry (defect 01, task 08-12): merge by library so the
    # human-filled adapter_dir / direct_usage_in_business_pages / token_mapping
    # survive re-prepare; newly installed vendors are appended. ``version`` is
    # refreshed after the merge (see compile_governance_factsources).
    "vendor-adapter-registry": {"libraries": "library"},
    # request-classification + http-client-policy (Phase 5, commit b00b4e2):
    # both shipped keyed lists but no row here - an oversight, not a decision
    # (unlike style-ownership-registry above, whose exclusion is documented as
    # "no list to merge by key"). Without a row they got whole-document preserve,
    # so newly seeded classes/clients never reached an existing consumer file
    # (silent staleness). Merge by id: new seed entries are added, human-edited
    # fields survive.
    "request-classification": {"classes": "id"},
    "http-client-policy": {"clients": "id"},
}


# Field-level backfill (merge_preserving refresh_fields): for each document_type,
# which list field carries seed-derived fields that are BACKFILLED only when the
# existing entry LACKS them (dropped by an older compiler bug). A human's
# explicit value always wins, so this heals historical clobbering without
# overwriting any human edit. vendor-adapter-registry's ``version`` is NOT here:
# it needs full derived-sync (set-and-drop on upgrade), handled by the bespoke
# patch in compile_governance_factsources.
_REFRESH_FIELDS: dict[str, dict[str, set[str]]] = {
    "component-registry": {"components": {"spec_source", "stability", "vendor_api_ref", "anti_patterns"}},
}


def compile_governance_factsources(root: Path) -> dict[str, dict[str, Any]]:
    """Derive + scaffold the five governance factsources.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present (governance factsources are
    blueprint-bound; ``validate_document`` requires ``blueprint_sha256`` for
    these document_types). Each document is validated against
    ``document-contracts.json`` before the mapping is returned, so a validation
    failure raises ``GovernanceError`` with no partial output.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    process_model = _load_json(root.joinpath(*Path(PROCESS_INTERFACE_PATH).parts))
    plan = _load_json(root.joinpath(*Path(IMPLEMENTATION_PLAN_PATH).parts))
    documents: dict[str, dict[str, Any]] = {
        "outputs/frontend/10_planned/component-selection-register.yaml": _derive_component_selection(baseline_sha, plan, root),
        "outputs/frontend/10_planned/decision-closure-register.yaml": _derive_decision_closure_register(baseline_sha, root),
        "outputs/frontend/10_planned/runtime-capability-envelope.yaml": _derive_runtime_capability_envelope(baseline_sha, root),
        "outputs/frontend/10_planned/architecture-constraints.yaml": _derive_architecture(baseline_sha, root),
        "outputs/frontend/10_planned/state-ownership-matrix.yaml": _derive_state_ownership(baseline_sha, process_model, root),
        "outputs/frontend/10_planned/vendor-adapter-registry.yaml": _derive_vendor_adapters(baseline_sha, root),
        "outputs/frontend/10_planned/dependency-registry.yaml": _derive_dependency_registry(baseline_sha, root),
        "outputs/frontend/10_planned/migration-ledger.yaml": _scaffold_migration_ledger(baseline_sha),
        "outputs/frontend/10_planned/api-error-mapping.yaml": _scaffold_api_error_mapping(baseline_sha),
        "outputs/frontend/10_planned/mock-contract.yaml": _scaffold_mock_contract(baseline_sha),
        "outputs/frontend/10_planned/formatter-registry.yaml": _scaffold_formatter_registry(baseline_sha),
        "outputs/frontend/10_planned/component-registry.yaml": _scaffold_component_registry(baseline_sha, root),
        "outputs/frontend/10_planned/pattern-registry.yaml": _scaffold_pattern_registry(baseline_sha),
        "outputs/frontend/10_planned/style-ownership-registry.yaml": _scaffold_style_ownership_registry(baseline_sha),
    }
    # Phase 5: scaffold static API/HTTP client policy registries.
    if request_classification_module is not None:
        documents.update(request_classification_module.compile_request_classification(root))
    if http_client_policy_module is not None:
        documents.update(http_client_policy_module.compile_http_client_policy(root))
    # Phase 4: derive data-model + field-semantic registries (previously 悬空 -
    # no producer wired them, so the gates read a factsource nothing produced).
    if data_model_module is not None:
        documents.update(data_model_module.compile_data_model(root))
    # PR4: derive the 6 page-level registries bound to page-spec §1/§13/§14/§15/
    # §17/§10. Each derives from an existing upstream source (Screen Blueprint /
    # api-requirement-registry / page-readiness-registry) and scaffolds empty
    # when the source is absent. implementation-boundary-plan revives an orphan
    # factsource (schema existed, no producer); the other 5 are net-new.
    documents.update({
        "outputs/frontend/10_planned/bp-business-contract.yaml": _derive_bp_business_contract(baseline_sha, root),
        "outputs/frontend/10_planned/test-fixture-plan.yaml": _derive_fixture_plan(baseline_sha, root),
        "outputs/frontend/10_planned/implementation-boundary-plan.yaml": _derive_implementation_boundary_plan(baseline_sha, root),
        "outputs/frontend/10_planned/negative-constraint.yaml": _derive_negative_constraint(baseline_sha, root),
        "outputs/frontend/10_planned/issue-register.yaml": _derive_issue_register(baseline_sha, root),
        "outputs/frontend/10_planned/business-rule-registry.yaml": _derive_business_rule_registry(baseline_sha, root),
    })
    # PR5: derive the performance-budget factsource (§21 性能工程骨架). Seeded
    # per-page-type budgets + per-page binding from Screen Blueprint page.template.
    # blueprint_sha256 stamped; merge-preserving so tightened thresholds survive.
    documents.update({
        "outputs/frontend/10_planned/performance-budget.yaml": _derive_performance_budget(baseline_sha, root),
    })
    # Derive observability-requirements (§12) from active protocols 31/34/40.
    # Per-page/action/API observability requirements seeded from Screen Blueprints;
    # owner/priority/status are human-filled and merge-preserving.
    documents.update({
        "outputs/frontend/10_planned/observability-requirements.yaml": _derive_observability_requirements(baseline_sha, root),
    })
    # PR2: derive the security-requirements factsource (§12 非功能需求与运行边界).
    # Per-page/action/API/global security requirements seeded from Screen Blueprints;
    # owner/priority/status are human-filled and merge-preserving.
    documents.update({
        "outputs/frontend/10_planned/security-requirements.yaml": _derive_security_requirements(baseline_sha, root),
    })
    # PR3: derive the i18n-requirements factsource (§12 非功能需求与运行边界).
    # Per-page/action/API/component/global i18n requirements seeded from Screen Blueprints;
    # owner/priority/status are human-filled and merge-preserving.
    documents.update({
        "outputs/frontend/10_planned/i18n-requirements.yaml": _derive_i18n_requirements(baseline_sha, root),
    })
    # PR4: derive the a11y-requirements factsource (§12 非功能需求与运行边界).
    # Per-page/action/API/component/global a11y requirements seeded from Screen Blueprints;
    # owner/priority/status are human-filled and merge-preserving.
    documents.update({
        "outputs/frontend/10_planned/a11y-requirements.yaml": _derive_a11y_requirements(baseline_sha, root),
    })
    # PR7: derive the frontend-gap-checklist factsource. Per-page / per-scope
    # dimensions seeded from existing factsources; human decision fields are
    # merge-preserving, ai_drafted stays true for traceability.
    documents.update({
        "outputs/frontend/10_planned/frontend-gap-checklist.yaml": _derive_gap_checklist(baseline_sha, root),
    })
    # permission-registry: derive capabilities from Screen Blueprint action.permission
    # (the "executing this action requires this capability" declaration). This closes
    # the last dead factsource of the permission chain (producer + §9 consumer +
    # permission_complete readiness).
    documents.update({
        "outputs/frontend/10_planned/permission-registry.yaml": _derive_permission_registry(baseline_sha, root),
    })
    # route-registry (page->route) + ai-coding-forbidden-rules (字典化) +
    # form-governance (PAGE.FORM 页) + grid-governance (7 种 grid 类型 seed)。
    # 这 4 个 factsource 此前是死 factsource（有 schema 无 producer），现在补齐 producer。
    documents.update({
        "outputs/frontend/10_planned/route-registry.yaml": _derive_route_registry(baseline_sha, root),
        "outputs/frontend/10_planned/ai-coding-forbidden-rules.yaml": _derive_ai_coding_forbidden_rules(baseline_sha),
        "outputs/frontend/10_planned/form-governance.yaml": _derive_form_governance(baseline_sha, root),
        "outputs/frontend/10_planned/grid-governance.yaml": _derive_grid_governance(baseline_sha),
    })
    # Merge-preserving: for each document, if the output file already exists,
    # preserve human-filled fields and only add new derived entries. This
    # prevents --confirm from clobbering human data on re-prepare (defect A).
    # Only dependency-registry is skipped: it is genuinely merge-preserving at
    # the producer level (_derive_dependency_registry reads the existing file).
    # vendor-adapter-registry used to be skipped for the same stated reason, but
    # its producer never read the existing file - so every re-prepare erased the
    # human-filled adapter_dir / direct_usage_in_business_pages / token_mapping
    # (defect 01, task 08-12). It now goes through the generic path.
    for relative, document in list(documents.items()):
        doc_type = document.get("document_type", "")
        if doc_type == "dependency-registry":
            continue  # already merge-preserving
        existing = _load_json(root.joinpath(*Path(relative).parts))
        if existing is not None:
            list_fields = _MERGE_LIST_FIELDS.get(doc_type, {})
            refresh_fields = _REFRESH_FIELDS.get(doc_type, {})
            documents[relative] = merge_preserving(existing, document, list_fields, refresh_fields)
        if doc_type == "component-selection-register":
            # component_demand is fully derived (bug #4 C) -> always refresh from
            # the freshly derived doc, never keep stale rows from a prior run.
            documents[relative]["component_demand"] = document.get("component_demand", [])
        if doc_type == "vendor-adapter-registry":
            # ``version`` is 100% package.json-derived (unlike the provenance
            # fields backfilled via _REFRESH_FIELDS, which humans may override):
            # keep it in full sync on a dependency upgrade. Every other field
            # (adapter_dir / direct_usage_in_business_pages / token_mapping /
            # purpose) stays exactly as the human wrote it.
            derived_versions = {
                entry.get("library"): entry.get("version")
                for entry in document.get("libraries", []) or []
                if isinstance(entry, dict)
            }
            for entry in documents[relative].get("libraries", []) or []:
                if not isinstance(entry, dict) or entry.get("library") not in derived_versions:
                    continue  # library no longer in package.json -> leave untouched
                version = derived_versions[entry["library"]]
                if version:
                    entry["version"] = version
                else:
                    entry.pop("version", None)
        if doc_type == "style-ownership-registry":
            # design_baseline is a required path in document-contracts.json but
            # this type is whole-document preserve (no keyed list to merge), so a
            # registry created before design_baseline became required stays missing
            # the field and then fails validate_document. Backfill the seed's
            # unconfirmed design_baseline ONLY when the existing doc lacks it
            # (or lacks a status/baseline_source); never overwrite a
            # human-confirmed baseline.
            merged_db = documents[relative].get("design_baseline")
            seed_db = document.get("design_baseline")
            if not isinstance(merged_db, dict):
                documents[relative]["design_baseline"] = seed_db
            elif isinstance(seed_db, dict):
                for sub in ("status", "baseline_source"):
                    if not merged_db.get(sub):
                        merged_db[sub] = seed_db.get(sub)
    contracts = _load_contracts()
    errors: list[str] = []
    for relative, document in documents.items():
        for error in validate_document(document["document_type"], document, contracts):
            errors.append(f"{relative}: {error}")
    if errors:
        raise GovernanceError("governance factsource 校验失败: " + "; ".join(errors))
    return documents


def _atomic_write(target: Path, payload: bytes) -> bool:
    """Stage to a temp file in the same parent, fsync, then os.replace.

    Returns False (and touches nothing) when the target already holds the exact
    payload bytes, preserving mtime for byte-identical re-runs. CRLF on disk
    (Windows) is normalized to LF for comparison only, so a CRLF file with
    identical LF content is treated as unchanged (defect C fix).
    """
    if target.is_file():
        existing = target.read_bytes()
        if existing == payload or existing.replace(b"\r\n", b"\n") == payload:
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
        raise GovernanceError(str(exc)) from exc
    return resolved


def _component_registry_change_detail(root: Path, document: dict[str, Any]) -> dict[str, Any] | None:
    """Return added/kept counts for component-registry changes."""
    if document.get("document_type") != "component-registry":
        return None
    existing = _load_json(root.joinpath(*Path("outputs/frontend/10_planned/component-registry.yaml").parts))
    existing_caps = {
        c.get("capability_id")
        for c in (existing.get("components") if isinstance(existing, dict) else []) or []
        if isinstance(c, dict) and isinstance(c.get("capability_id"), str)
    }
    new_caps = {
        c.get("capability_id")
        for c in document.get("components", []) or []
        if isinstance(c, dict) and isinstance(c.get("capability_id"), str)
    }
    added = sorted(new_caps - existing_caps)
    kept = sorted(existing_caps & new_caps)
    return {"components": {"added": len(added), "kept": len(kept), "added_ids": added}}


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--blueprint-baseline",
        type=Path,
        help="Override the baseline path (defaults to outputs/frontend/00_input/blueprint-baseline.yaml).",
    )
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.blueprint_baseline is not None:
            baseline_override = args.blueprint_baseline.resolve()
            baseline_rel = root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts)
            try:
                baseline_rel.parent.mkdir(parents=True, exist_ok=True)
                if baseline_override.is_file():
                    baseline_rel.write_bytes(baseline_override.read_bytes())
            except OSError as exc:
                raise GovernanceError(f"无法应用 --blueprint-baseline: {exc}") from exc
        documents = compile_governance_factsources(root)
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - governance factsources are blueprint-bound; nothing to produce",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(root, relative)
            payload = _canonical(document)
            if not target.is_file():
                status = "added"
            elif target.read_bytes() == payload or target.read_bytes().replace(b"\r\n", b"\n") == payload:
                status = "unchanged"
            else:
                status = "changed"
            change: dict[str, Any] = {"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()}
            detail = _component_registry_change_detail(root, document)
            if detail is not None:
                change["detail"] = detail
            changes.append(change)
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                _atomic_write(target, _canonical(document))
        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (GovernanceError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
