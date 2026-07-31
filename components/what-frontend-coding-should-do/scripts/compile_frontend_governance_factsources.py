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
  outputs/frontend/10_planned/mock-contract.yaml
  outputs/frontend/10_planned/formatter-registry.yaml
  outputs/frontend/10_planned/component-registry.yaml
  outputs/frontend/10_planned/pattern-registry.yaml
  outputs/frontend/10_planned/style-ownership-registry.yaml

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
  left absent (gate fail-closed).
- component-selection + migration-ledger are SCAFFOLDS (empty arrays) - their
  entries need human judgment (high-risk POC decisions / migration tracking).
- ``updated_at`` is intentionally omitted so re-runs are byte-identical.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
PROCESS_INTERFACE_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
IMPLEMENTATION_PLAN_PATH = "outputs/frontend/10_planned/09_implementation-plan.yaml"

OUTPUTS: dict[str, str] = {
    "outputs/frontend/10_planned/component-selection-register.yaml": "component-selection-register",
    "outputs/frontend/10_planned/architecture-constraints.yaml": "architecture-constraints",
    "outputs/frontend/10_planned/state-ownership-matrix.yaml": "state-ownership-matrix",
    "outputs/frontend/10_planned/vendor-adapter-registry.yaml": "vendor-adapter-registry",
    "outputs/frontend/10_planned/migration-ledger.yaml": "migration-ledger",
    "outputs/frontend/10_planned/api-error-mapping.yaml": "api-error-mapping",
    "outputs/frontend/10_planned/mock-contract.yaml": "mock-contract",
    "outputs/frontend/10_planned/formatter-registry.yaml": "formatter-registry",
}

# State dimension -> state-ownership category (log-2 section 4 seven-class model).
# request (idle/loading/success/error) = server state; edit = editing session;
# mode (view/edit) = ui; business = workflow.
_STATE_CATEGORY = {
    "request": "server",
    "edit": "editing",
    "mode": "ui",
    "business": "workflow",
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


class GovernanceError(ValueError):
    """Raised when governance factsource derivation or validation fails."""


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


def _derive_component_selection(baseline_sha: str, plan: dict[str, Any] | None) -> dict[str, Any]:
    """Scaffold component-selection-register.

    Reliable derivation of capability ids is not possible from upstream planned
    facts (hard_spec_semantic_ids are ``universal:*`` protocol ids, not component
    capability ids), so the register starts empty. The human adds high-risk
    component entries and walks them to APPROVED; the gate fail-closes on a
    high-risk entry that is not APPROVED.
    """
    document = {
        "schema_version": 1,
        "document_type": "component-selection-register",
        "blueprint_sha256": baseline_sha,
        "component_selections": [],
        "component_gaps": [],
    }
    if isinstance(plan, dict):
        pages = plan.get("pages")
        if isinstance(pages, list) and pages:
            document["page_count"] = len(pages)
    return document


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


def _derive_state_ownership(baseline_sha: str, process_model: dict[str, Any] | None) -> dict[str, Any]:
    """Derive state-ownership-matrix entries from process-task-interface states[].

    Each planned state becomes a matrix row with category mapped from its
    dimension; ``owner`` is left absent so the gate fail-closes on missing owner
    until the human assigns a unique owner per state.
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
            }
            page_id = state.get("page_id")
            if isinstance(page_id, str) and page_id:
                row["page_id"] = page_id
            value = state.get("value")
            if isinstance(value, str) and value:
                row["value"] = value
            states.append(row)
    return {
        "schema_version": 1,
        "document_type": "state-ownership-matrix",
        "blueprint_sha256": baseline_sha,
        "states": sorted(states, key=lambda item: item["state_id"]),
    }


def _derive_vendor_adapters(baseline_sha: str, root: Path) -> dict[str, Any]:
    """Derive vendor-adapter-registry entries from package.json deps.

    Only curated UI-vendor packages become entries; ``direct_usage_in_business_pages``
    and ``adapter_dir`` are left absent so the gate fail-closes until the human
    declares the adapter dir and forbids direct usage.
    """
    libraries: list[dict[str, Any]] = []
    package_json = root / "package.json"
    deps: dict[str, str] = {}
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            data = None
        if isinstance(data, dict):
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                section = data.get(key)
                if isinstance(section, dict):
                    deps.update({str(name): str(version) for name, version in section.items()})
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


def _scaffold_component_registry(baseline_sha: str) -> dict[str, Any]:
    """Scaffold component-registry (static dictionary) with one placeholder row.

    Unlike component-selection-register (which tracks the selection workflow),
    this is the quick-lookup dictionary of approved standard components
    (doc/.archive/log-20260730.md section 2). The human adds the real component
    entries; the placeholder satisfies ``minItems: 1`` so the gate fail-closes
    on a missing registry rather than an empty one. The planner gate fail-closes
    on a missing component-registry.
    """
    return {
        "schema_version": 1,
        "document_type": "component-registry",
        "blueprint_sha256": baseline_sha,
        "components": [
            {
                "capability_id": "TODO.DECLARE_CAPABILITY",
                "name_zh": "TODO: 登记项目允许使用的标准组件",
                "category": "control",
                "canonical_implementation": {
                    "component": "TODO: component name",
                    "import": "TODO: @/shared/ui",
                    "file": "TODO: src/shared/ui/Component.vue",
                },
            }
        ],
    }


def _scaffold_pattern_registry(baseline_sha: str) -> dict[str, Any]:
    """Scaffold pattern-registry (composition patterns) with one placeholder row.

    Patterns are the layer between single components and page templates
    (doc/.archive/log-20260730.md section 3). The human adds the real pattern
    entries; the placeholder satisfies ``minItems: 1``. The planner gate
    fail-closes on a missing pattern-registry.
    """
    return {
        "schema_version": 1,
        "document_type": "pattern-registry",
        "blueprint_sha256": baseline_sha,
        "patterns": [
            {
                "id": "PATTERN.TODO_DECLARE_PATTERN",
                "name_zh": "TODO: 登记项目组合模式",
                "composes": ["TODO.DECLARE_COMPONENT"],
            }
        ],
    }


def _scaffold_style_ownership_registry(baseline_sha: str) -> dict[str, Any]:
    """Scaffold style-ownership-registry with the standard style layers.

    Declares the single global style entry + per-scope ownership with TODO
    owners (doc/.archive/log-20260730.md CSS effect model + log-20260730-3.md
    section 39 Style Gate). The planner gate fail-closes on a missing
    style-ownership-registry or a layer missing owner.
    """
    return {
        "schema_version": 1,
        "document_type": "style-ownership-registry",
        "blueprint_sha256": baseline_sha,
        "global_entry": "TODO: declare the single global style entry (e.g. src/styles/index.css)",
        "token_entry": "TODO: declare the design token file (e.g. src/styles/tokens.css)",
        "scoped_style_rule": "TODO: declare scoped-style rule (e.g. Vue <style scoped> for page-local)",
        "layers": [
            {
                "scope": scope,
                "owner": "TODO: declare the single owner",
                "entry": f"TODO: declare entry file for {scope}",
                "forbidden": ["TODO: declare forbidden style actions"],
            }
            for scope in ("global-reset", "design-token", "shared-component", "page-local", "vendor-adapter")
        ],
        "third_party_style_owners": [],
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
        "outputs/frontend/10_planned/component-selection-register.yaml": _derive_component_selection(baseline_sha, plan),
        "outputs/frontend/10_planned/architecture-constraints.yaml": _derive_architecture(baseline_sha, root),
        "outputs/frontend/10_planned/state-ownership-matrix.yaml": _derive_state_ownership(baseline_sha, process_model),
        "outputs/frontend/10_planned/vendor-adapter-registry.yaml": _derive_vendor_adapters(baseline_sha, root),
        "outputs/frontend/10_planned/migration-ledger.yaml": _scaffold_migration_ledger(baseline_sha),
        "outputs/frontend/10_planned/api-error-mapping.yaml": _scaffold_api_error_mapping(baseline_sha),
        "outputs/frontend/10_planned/mock-contract.yaml": _scaffold_mock_contract(baseline_sha),
        "outputs/frontend/10_planned/formatter-registry.yaml": _scaffold_formatter_registry(baseline_sha),
        "outputs/frontend/10_planned/component-registry.yaml": _scaffold_component_registry(baseline_sha),
        "outputs/frontend/10_planned/pattern-registry.yaml": _scaffold_pattern_registry(baseline_sha),
        "outputs/frontend/10_planned/style-ownership-registry.yaml": _scaffold_style_ownership_registry(baseline_sha),
    }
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
    payload bytes, preserving mtime for byte-identical re-runs.
    """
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
        raise GovernanceError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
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
            elif target.read_bytes() == payload:
                status = "unchanged"
            else:
                status = "changed"
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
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
