"""Frontend content gate registry (P3-1, PM-CONTENT-03).

One table of every frontend content gate -- the 23 ``validate_frontend_delivery``
cross-checks (``fe.cc.*``), the lifecycle-only P2 gates (``fe.lc.*``), the
six-gate pipeline (``fe.rgp.*``) and the prototype style-leakage scanner
(``fe.scan.*``) -- with the paths that trigger each gate, its cost, whether it
judges documents (``doc``: every finding blocks) or scans the tree (``scan``:
only findings inside changed files block during an ADVANCE re-judgement), the
phases that run it, and its opt-in layer probe.

The opt-in visibility registry of the validator is derived from this table, so
"adopted means enforced" can no longer drift between two hand-kept lists.
Gate implementations stay where they are; the registry imports them lazily.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Mapping

_SCRIPTS = Path(__file__).resolve().parent
_POMASTER_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
for _path in (_SCRIPTS, _POMASTER_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from content_rejudge import (  # noqa: E402
    GateContext,
    GateRegistry,
    GateSpec,
    glob_match,
    run,
    run_gate_set,
    select,
)

LANE = "frontend"
PLANNED = "outputs/frontend/10_planned"
VERIFIED = "outputs/frontend/20_verified"
ALL_PHASES = ("authorize", "code-check", "maintain")
MEASURED = ("code-check", "maintain")  # measurement results do not exist before development
P2_ONLY = ("authorize", "maintain")

SOURCE_CODE = ("**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.vue", "**/*.mjs", "**/*.cjs")
STYLE_SOURCES = ("**/*.css", "**/*.scss", "**/*.less", "**/*.sass")
TOKEN_SOURCES = ("**/design-tokens*.json", "**/tokens*.json", "**/tokens/**")
PACKAGE_FILES = ("package.json", "**/package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock")


def _p(*names: str) -> tuple[str, ...]:
    return tuple(f"{PLANNED}/{name}" for name in names)


SCREEN = _p("screen-blueprints/**")
COMPONENTS = _p("component-registry.yaml", "pattern-registry.yaml", "component-selection-register.yaml") + SCREEN


def _cross_check(ctx: GateContext, name: str):
    """The validator's cross-check ``name``.

    The validator passes its own namespace (it is also loaded by bare importlib
    in tests), so the registry calls exactly the module that is validating.
    """

    namespace = ctx.extra.get("validator_namespace")
    if isinstance(namespace, Mapping) and callable(namespace.get(name)):
        return namespace[name]
    import validate_frontend_delivery as validator  # noqa: PLC0415 - lazy: the validator imports this module

    return getattr(validator, name)


def _docs(name: str):
    return lambda ctx: _cross_check(ctx, name)(ctx.documents)


def _root_docs(name: str):
    return lambda ctx: _cross_check(ctx, name)(ctx.root, ctx.documents)


def _root(name: str):
    return lambda ctx: _cross_check(ctx, name)(ctx.root)


def has_document_type(documents: Mapping[str, Any], document_type: str) -> bool:
    return any(isinstance(item, dict) and item.get("document_type") == document_type for item in documents.values())


def _doc_type(document_type: str):
    return lambda root, documents: has_document_type(documents, document_type)


def _planned_file(name: str):
    return lambda root, documents: (Path(root) / PLANNED / name).is_file()


# --------------------------------------------------------------------------- lifecycle-only P2 gates

# High-risk capability prefixes that require POC_REQUIRED -> POC_PASSED -> APPROVED
# before production use (mirrors component-selection-register.schema.json).
HIGH_RISK_PREFIXES = (
    "DATA.EDITABLE_GRID",
    "CHART.",
    "CONTROL.RICH_TEXT_EDITOR",
    "CONTROL.CODE_EDITOR",
    "CONTROL.FILE_UPLOAD",
    "DATA.PDF_VIEWER",
    "CONTROL.DATE_PICKER",
    "CONTROL.DATE_RANGE_PICKER",
    "DATA.TREE",
)


def high_risk_poc_errors(project_root: Path) -> list[str]:
    """High-risk components must be APPROVED; no COMPONENT-GAP may be blocked."""

    try:
        from compile_frontend_component_gaps import collect_component_demand  # noqa: PLC0415
        from compile_frontend_governance_factsources import load_high_risk_capability_ids  # noqa: PLC0415
    except ImportError as exc:
        return [f"组件治理脚本不可用，无法校验组件批准状态: {exc}"]
    root = Path(project_root).resolve()
    high_risk_ids = load_high_risk_capability_ids()

    def _is_high_risk(capability_id: str) -> bool:
        return capability_id in high_risk_ids or any(capability_id.startswith(prefix) for prefix in HIGH_RISK_PREFIXES)

    selection_path = root / PLANNED / "component-selection-register.yaml"
    statuses: dict[str, str] = {}
    blocked_gaps: list[str] = []
    if selection_path.is_file():
        try:
            selection = json.loads(selection_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            selection = {}
        if isinstance(selection, dict):
            for entry in selection.get("component_selections", []) or []:
                if isinstance(entry, dict) and isinstance(entry.get("capability_id"), str):
                    statuses[entry["capability_id"]] = str(entry.get("status", ""))
            for gap in selection.get("component_gaps", []) or []:
                if isinstance(gap, dict) and gap.get("status") == "blocked":
                    blocked_gaps.append(str(gap.get("requested_semantic", "?")))
    errors: list[str] = []
    for demand in collect_component_demand(root):
        capability_id = demand["component_ref"]
        if capability_id.startswith("PATTERN."):
            continue
        if _is_high_risk(capability_id) and statuses.get(capability_id) != "APPROVED":
            current = statuses.get(capability_id) or "未登记选择"
            errors.append(
                f"高风险组件 {capability_id} 未 APPROVED (当前: {current})，禁止实施 "
                f"(page {demand['page_id']} region {demand['region_id']}; 需走 POC_REQUIRED->POC_PASSED->APPROVED)"
            )
    if blocked_gaps:
        errors.append("存在 blocked 状态的 COMPONENT-GAP: " + ", ".join(sorted(set(blocked_gaps))))
    return errors


def design_baseline_errors(project_root: Path) -> list[str]:
    """The style-ownership-registry's design_baseline must be explicitly confirmed."""

    root = Path(project_root).resolve()
    registry_path = root / PLANNED / "style-ownership-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import yaml  # type: ignore  # noqa: PLC0415

        registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [f"style-ownership-registry 不可解析，无法校验设计基线: {exc}"]
    if not isinstance(registry, dict):
        return ["style-ownership-registry 根节点非对象，无法校验设计基线"]
    baseline = registry.get("design_baseline")
    if not isinstance(baseline, dict):
        return [
            "设计基线未确认：style-ownership-registry.yaml 缺 design_baseline 段。"
            "运行 manage_frontend_lifecycle.py confirm-design --source <enum> [--source-ref <ref>] 完成确认。"
        ]
    status = str(baseline.get("status", "")).lower()
    if status != "confirmed":
        return [
            f"设计基线未确认：design_baseline.status='{status or '未设置'}'，需为 'confirmed'。"
            "样式/设计基线未走确认流程就授权实现是禁止的。"
        ]
    source = baseline.get("baseline_source", "")
    if not (isinstance(source, str) and source.strip() and not source.startswith("TODO:")):
        return [
            f"设计基线 baseline_source 未设或为 TODO：{source}。"
            "确认时必须声明样式来源（skill-derived/framework-default/prototype-derived/"
            "copied-css/design-system/manual 之一）。"
        ]
    return []


def design_decision_conflict_errors(project_root: Path) -> list[str]:
    """design-decisions.yaml must not hold two ACTIVE decisions for one topic."""

    decisions_path = Path(project_root) / PLANNED / "design-decisions.yaml"
    if not decisions_path.is_file():
        return []
    try:
        import yaml  # type: ignore  # noqa: PLC0415

        document = yaml.safe_load(decisions_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [f"design-decisions.yaml 不可解析: {exc}"]
    if not isinstance(document, dict):
        return ["design-decisions.yaml 根节点非对象"]
    active_by_topic: dict[str, list[str]] = {}
    for decision in document.get("decisions", []) or []:
        if not isinstance(decision, dict):
            continue
        topic = decision.get("topic")
        if not isinstance(topic, str) or not topic.strip():
            continue
        if str(decision.get("status", "ACTIVE")).upper() == "ACTIVE":
            active_by_topic.setdefault(topic, []).append(str(decision.get("id", "?")))
    return [
        f"design-decisions: topic {topic!r} 存在 {len(ids)} 个 ACTIVE 决策 "
        f"({', '.join(ids)})——同一基线只能有一个唯一事实源，先收敛再授权实现"
        for topic, ids in active_by_topic.items()
        if len(ids) > 1
    ]


# --------------------------------------------------------------------------- six-gate pipeline adapters

def _rgp_reasons(row: Mapping[str, Any]) -> list[str]:
    if row.get("result") != "DENY":
        return []
    reasons = [str(item) for item in row.get("reasons") or []]
    return reasons or [f"{row.get('gate')} DENY"]


def _rgp(gate: str):
    def run(ctx: GateContext) -> list[str]:
        import run_gate_pipeline as pipeline  # noqa: PLC0415 - heavy imports (architect validator)

        root = Path(ctx.root).resolve()
        if gate == "mutation_scope":
            changes = list(ctx.extra.get("changes") or [])
            return _rgp_reasons(pipeline.gate_mutation_scope(root, ctx.task_id, changes))
        if gate == "authority":
            return _rgp_reasons(pipeline.gate_authority(
                root, ctx.extra.get("authority_proposal"), ctx.extra.get("actor_lane"),
            ))
        if gate == "existing_truth":
            row, _report, _noop, _gap = pipeline.gate_existing_truth(root, ctx.task_id)
            return _rgp_reasons(row)
        if gate == "conflict":
            return _rgp_reasons(pipeline.gate_conflict(
                root, ctx.extra.get("proposal_document"), ctx.extra.get("proposal_error"),
            ))
        if gate == "new_entity":
            return _rgp_reasons(pipeline.gate_new_entity(
                root, ctx.extra.get("proposal_path"), ctx.extra.get("proposal_document"),
                ctx.extra.get("proposal_error"),
            ))
        return _rgp_reasons(pipeline.gate_arch_compliance(root))

    return run


def _prototype_style_leakage(ctx: GateContext) -> list[str]:
    import scan_prototype_style_leakage as scanner  # noqa: PLC0415

    report = scanner.scan_prototype_style_leakage(ctx.root)
    findings = report.get("findings") if isinstance(report, dict) else None
    result = []
    for item in findings or []:
        if isinstance(item, dict):
            result.append(item)
        else:
            result.append(str(item))
    return result


# --------------------------------------------------------------------------- the table

FRONTEND_GATES = GateRegistry((
    # -- the 23 validator cross-checks (fe.cc.*) ----------------------------------
    GateSpec("fe.cc.component_usage", LANE, ALL_PHASES, COMPONENTS, 1, "doc",
             _docs("_cross_check_component_usage"), description="禁止自造组件：引用必须已登记"),
    GateSpec("fe.cc.registry_reference_integrity", LANE, ALL_PHASES,
             _p("field-semantic-registry.yaml", "data-model-registry.yaml", "api-requirement-registry.yaml"),
             1, "doc", _docs("_cross_check_registry_reference_integrity")),
    GateSpec("fe.cc.component_demand", LANE, ALL_PHASES, COMPONENTS, 1, "doc",
             _docs("_cross_check_component_demand")),
    GateSpec("fe.cc.design_decisions", LANE, ALL_PHASES,
             _p("design-decisions.yaml", "architecture-constraints.yaml"), 1, "doc",
             _docs("_cross_check_design_decisions")),
    GateSpec("fe.cc.external_truth", LANE, ALL_PHASES,
             _p("mock-contract.yaml") + ("outputs/frontend/00_input/external-truth/**",), 1, "doc",
             _root_docs("_cross_check_external_truth")),
    GateSpec("fe.cc.component_vendor_path", LANE, ALL_PHASES, COMPONENTS, 1, "doc",
             _docs("_cross_check_component_vendor_path"),
             opt_in_layer="component_vendor_path", opt_in_probe=_doc_type("component-registry")),
    GateSpec("fe.cc.api_migration_path", LANE, ALL_PHASES, _p("api-requirement-registry.yaml"), 1, "doc",
             _docs("_cross_check_api_migration_path"),
             opt_in_layer="api_migration_path", opt_in_probe=_doc_type("api-requirement-registry")),
    GateSpec("fe.cc.style_governance", LANE, ALL_PHASES,
             _p("style-ownership-registry.yaml") + STYLE_SOURCES + TOKEN_SOURCES, 3, "scan",
             _root_docs("_cross_check_style_governance"),
             opt_in_layer="style_governance", opt_in_probe=_doc_type("style-ownership-registry")),
    GateSpec("fe.cc.state_data_model_governance", LANE, ALL_PHASES,
             _p("data-model-registry.yaml", "state-ownership-matrix.yaml", "state-machine-registry.yaml",
                "02_process-task-interface.yaml"), 1, "doc",
             _root_docs("_cross_check_state_data_model_governance")),
    GateSpec("fe.cc.api_http_client_governance", LANE, ALL_PHASES,
             _p("api-requirement-registry.yaml", "request-classification.yaml", "http-client-policy.yaml",
                "api-error-mapping.yaml", "error-to-ui-state.yaml", "user-message-catalog.yaml"), 1, "doc",
             _root_docs("_cross_check_api_http_client_governance")),
    GateSpec("fe.cc.page_composition", LANE, ALL_PHASES,
             _p("page-template-registry.yaml", "page-anatomy-registry.yaml", "action-placement-registry.yaml",
                "navigation-transition-registry.yaml", "02_process-task-interface.yaml") + SCREEN, 1, "doc",
             _root_docs("_cross_check_page_composition")),
    GateSpec("fe.cc.readiness_dimensions", LANE, ALL_PHASES, _p("predevelopment-consistency-report.yaml"), 1, "doc",
             _docs("_cross_check_readiness_dimensions"),
             opt_in_layer="readiness_dimensions", opt_in_probe=_doc_type("predevelopment-consistency-report")),
    GateSpec("fe.cc.ai_coding_violations", LANE, ALL_PHASES,
             SOURCE_CODE + STYLE_SOURCES + _p("ai-coding-forbidden-rules.yaml"), 5, "scan",
             _root("_cross_check_ai_coding_violations")),
    GateSpec("fe.cc.migration_completion", LANE, ALL_PHASES, _p("migration-ledger.yaml") + SOURCE_CODE, 4, "doc",
             _root("_cross_check_migration_completion"),
             opt_in_layer="migration_completion", opt_in_probe=_planned_file("migration-ledger.yaml")),
    GateSpec("fe.cc.prototype_extraction", LANE, ALL_PHASES,
             _p("prototype-ux-content-spec.yaml", "prototype-visual-spec.yaml", "style-ownership-registry.yaml"),
             2, "doc", _root("_cross_check_prototype_extraction")),
    GateSpec("fe.cc.interaction_contracts", LANE, ALL_PHASES,
             _p("interaction-contract-registry.yaml") + SCREEN, 2, "doc",
             _root("_cross_check_interaction_contracts"),
             opt_in_layer="interaction_contracts", opt_in_probe=_planned_file("interaction-contract-registry.yaml")),
    GateSpec("fe.cc.page_spec", LANE, ALL_PHASES, _p("page-readiness-registry.yaml") + SCREEN, 2, "doc",
             _root("_cross_check_page_spec"),
             opt_in_layer="page_spec", opt_in_probe=_planned_file("page-readiness-registry.yaml")),
    GateSpec("fe.cc.gap_checklist", LANE, ALL_PHASES, _p("frontend-gap-checklist.yaml"), 1, "doc",
             _root_docs("_cross_check_gap_checklist"),
             opt_in_layer="gap_checklist", opt_in_probe=_doc_type("frontend-gap-checklist")),
    GateSpec("fe.cc.performance", LANE, MEASURED,
             (f"{VERIFIED}/performance-test-results.yaml",) + _p("performance-budget.yaml") + PACKAGE_FILES, 2, "doc",
             _root_docs("_cross_check_performance"),
             opt_in_layer="performance", opt_in_probe=_doc_type("performance-test-results")),
    GateSpec("fe.cc.observability", LANE, MEASURED,
             (f"{VERIFIED}/observability-scan-results.yaml",) + _p("observability-requirements.yaml"), 2, "doc",
             _root_docs("_cross_check_observability"),
             opt_in_layer="observability", opt_in_probe=_doc_type("observability-scan-results")),
    GateSpec("fe.cc.security", LANE, MEASURED,
             (f"{VERIFIED}/security-scan-results.yaml",) + _p("security-requirements.yaml"), 2, "doc",
             _root_docs("_cross_check_security"),
             opt_in_layer="security", opt_in_probe=_doc_type("security-scan-results")),
    GateSpec("fe.cc.i18n", LANE, MEASURED,
             (f"{VERIFIED}/i18n-scan-results.yaml",) + _p("i18n-requirements.yaml"), 2, "doc",
             _root_docs("_cross_check_i18n"),
             opt_in_layer="i18n", opt_in_probe=_doc_type("i18n-scan-results")),
    GateSpec("fe.cc.a11y", LANE, MEASURED,
             (f"{VERIFIED}/a11y-scan-results.yaml",) + _p("a11y-requirements.yaml"), 2, "doc",
             _root_docs("_cross_check_a11y"),
             opt_in_layer="a11y", opt_in_probe=_doc_type("a11y-scan-results")),
    GateSpec("fe.cc.receipt_digests", LANE, MEASURED,
             (f"{VERIFIED}/receipts/**", f"{VERIFIED}/lane-receipts/**",
              "outputs/handoffs/frontend-to-backend/sync-receipts/**") + _p("00_lifecycle.yaml"), 1, "doc",
             _root_docs("_cross_check_receipt_digests"),
             description="维护收据按值回读：source_digest 与 lane receipt_sha256 复算"),
    # -- lifecycle-only P2 gates (fe.lc.*) ----------------------------------------
    GateSpec("fe.lc.high_risk_poc", LANE, P2_ONLY, COMPONENTS, 1, "doc",
             lambda ctx: high_risk_poc_errors(ctx.root),
             description="高风险组件 POC_REQUIRED -> POC_PASSED -> APPROVED；无 blocked COMPONENT-GAP"),
    GateSpec("fe.lc.design_baseline", LANE, P2_ONLY, _p("style-ownership-registry.yaml"), 1, "doc",
             lambda ctx: design_baseline_errors(ctx.root)),
    GateSpec("fe.lc.design_decision_conflict", LANE, P2_ONLY, _p("design-decisions.yaml"), 1, "doc",
             lambda ctx: design_decision_conflict_errors(ctx.root)),
    # -- six-gate pipeline (fe.rgp.*) ---------------------------------------------
    GateSpec("fe.rgp.mutation_scope", LANE, P2_ONLY, ("outputs/**",), 1, "doc", _rgp("mutation_scope"),
             broad=True),
    GateSpec("fe.rgp.authority", LANE, P2_ONLY, ("outputs/**",), 1, "doc", _rgp("authority"), broad=True),
    GateSpec("fe.rgp.existing_truth", LANE, P2_ONLY, ("outputs/**",), 1, "doc", _rgp("existing_truth"),
             broad=True),
    GateSpec("fe.rgp.conflict", LANE, P2_ONLY, _p("entity-registry/**") + COMPONENTS, 2, "doc", _rgp("conflict")),
    GateSpec("fe.rgp.new_entity", LANE, P2_ONLY, _p("entity-registry/**") + COMPONENTS, 2, "doc",
             _rgp("new_entity")),
    GateSpec("fe.rgp.arch_compliance", LANE, P2_ONLY,
             _p("stack-baseline.yaml") + PACKAGE_FILES + SOURCE_CODE, 4, "scan", _rgp("arch_compliance")),
    # -- scanners (fe.scan.*) -----------------------------------------------------
    GateSpec("fe.scan.prototype_style_leakage", LANE, ("maintain",),
             _p("prototype-visual-spec.yaml", "prototype-ux-content-spec.yaml") + STYLE_SOURCES, 3, "scan",
             _prototype_style_leakage),
))

CROSS_CHECK_PREFIX = "fe.cc."


def load_planned_documents(root: Path) -> dict[str, dict[str, Any]]:
    """Every parseable object document under ``outputs/frontend/10_planned`` (JSON is YAML)."""

    import yaml  # type: ignore  # noqa: PLC0415

    root = Path(root).resolve()
    documents: dict[str, dict[str, Any]] = {}
    planned = root / PLANNED
    if not planned.is_dir():
        return documents
    for path in sorted(planned.rglob("*.yaml")):
        if not path.is_file():
            continue
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - schema validation owns parse errors
            continue
        if isinstance(document, dict):
            documents[path.relative_to(root).as_posix()] = document
    return documents


def _context(root: Path, *, task_id: str | None = None, extra: Mapping[str, Any] | None = None) -> GateContext:
    root = Path(root).resolve()
    return GateContext(root=root, documents=load_planned_documents(root), task_id=task_id, extra=dict(extra or {}))


def authorize_gate_errors(
    root: Path, *, task_id: str | None = None, extra: Mapping[str, Any] | None = None,
) -> list[str]:
    """The unified P2 authorization gate set (P3-2): every ``authorize`` gate, ``[gate-id]`` prefixed.

    A crashing gate is a blocking error (fail-closed).  Opt-in gates stay
    silent while their artifacts are absent.
    """

    return run_gate_set(FRONTEND_GATES, _context(root, task_id=task_id, extra=extra), phase="authorize",
                        prefix=True, on_error="report")


def run_gates(root: Path, gate_ids: list[str], *, task_id: str | None = None) -> list[str]:
    """Run named gates (unprefixed errors), e.g. for a focused compatibility helper."""

    ctx = _context(root, task_id=task_id)
    errors: list[str] = []
    for gate_id in gate_ids:
        errors.extend(str(item) for item in FRONTEND_GATES.by_id(gate_id).run(ctx) or [])
    return errors


def cross_check_gate_ids() -> list[str]:
    return FRONTEND_GATES.ids(CROSS_CHECK_PREFIX)


def opt_in_visibility():
    """``[(layer, probe)]`` consumed by ``validate_frontend_delivery._OPT_IN_VISIBILITY``."""

    return FRONTEND_GATES.opt_in_visibility()


def is_planned_path(path: str) -> bool:
    """Unknown planning documents select the whole authorize set (conservative)."""

    return glob_match(path, f"{PLANNED}/**")


# --------------------------------------------------------------------------- ADVANCE re-judgement (P3-3)

VERIFIED_SIDECAR_COLLECTIONS = (
    ("01_code-anatomy.yaml", ("coordinates", "routes")),
    ("02_runtime-build-map.yaml", ("entries",)),
    ("03_api-integration-map.yaml", ("operations",)),
    ("04_test-acceptance-map.yaml", ("acceptances",)),
)


def _json_object(payload: bytes | None) -> dict[str, Any]:
    if payload is None:
        return {}
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _verified_records(root: Path, overlay: Mapping[str, bytes] | None) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for name, keys in VERIFIED_SIDECAR_COLLECTIONS:
        relative = f"{VERIFIED}/{name}"
        if overlay is not None and relative in overlay:
            document = _json_object(overlay[relative])
        else:
            path = Path(root) / relative
            document = _json_object(path.read_bytes() if path.is_file() else None)
        for key in keys:
            for item in document.get(key) or []:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    records[item["id"]] = item
    return records


def advance_scope(root: Path, overlay: Mapping[str, bytes]) -> tuple[list[str], dict[str, list[str]]]:
    """``(changed_paths, id -> paths)`` of a planned frontend event.

    Changed paths: overlay targets whose bytes differ from disk, plus the source
    file of every verified record that appeared, disappeared, moved, changed
    its bound file hash, or changed evidence state between the sidecars on disk
    and the planned sidecars (missing records count through their last anchor).
    """

    root = Path(root)
    changed: set[str] = set()
    for relative, payload in overlay.items():
        path = root / relative
        if not path.is_file() or path.read_bytes() != payload:
            changed.add(relative)
    before = _verified_records(root, None)
    after = _verified_records(root, overlay)

    def file_of(record: Mapping[str, Any] | None) -> str | None:
        value = (record or {}).get("file_path")
        return value if isinstance(value, str) and value else None

    def sha_of(record: Mapping[str, Any] | None) -> Any:
        return (record or {}).get("file_sha256") or (record or {}).get("last_verified_file_sha256")

    resolver: dict[str, list[str]] = {}
    for identity in set(before) | set(after):
        old, new = before.get(identity), after.get(identity)
        paths = sorted({path for path in (file_of(old), file_of(new)) if path})
        resolver[identity] = paths
        if (
            old is None or new is None
            or file_of(old) != file_of(new)
            or sha_of(old) != sha_of(new)
            or old.get("evidence_state") != new.get("evidence_state")
        ):
            changed.update(paths)
    return sorted(changed), resolver


def planned_documents_with_overlay(root: Path, overlay: Mapping[str, bytes]) -> dict[str, dict[str, Any]]:
    documents = load_planned_documents(root)
    for relative, payload in overlay.items():
        if relative.startswith(f"{PLANNED}/") and relative.endswith(".yaml"):
            document = _json_object(payload)
            if document:
                documents[relative] = document
    return documents


def adopted_opt_in_layers(root: Path, documents: Mapping[str, Any]) -> list[str]:
    return sorted(layer for layer, probe in opt_in_visibility() if probe(Path(root), documents))


def advance_rejudge(
    root: Path,
    overlay: Mapping[str, bytes],
    *,
    affected_ids: list[str],
    previous_opt_in_layers: list[str] | None,
    retired_opt_in_layers: list[str],
) -> dict[str, Any]:
    """Select and run the content gates an evidence-advance touches (no short-circuit).

    Returns the :func:`content_rejudge.run` result plus ``changed_paths`` and
    ``selection``.  Scanner gates block only findings inside the changed paths;
    an opt-in layer adopted at the anchor and now absent without an
    ``opt_in_retired`` entry is a DENY.
    """

    root = Path(root).resolve()
    changed, resolver = advance_scope(root, overlay)
    selection = select(
        FRONTEND_GATES, changed, affected_ids, phase="maintain",
        resolver=lambda identity: resolver.get(identity, []), conservative=is_planned_path,
    )
    documents = planned_documents_with_overlay(root, overlay)
    ctx = GateContext(root=root, documents=documents, changed_paths=frozenset(changed),
                      affected_ids=frozenset(affected_ids))
    current_layers = adopted_opt_in_layers(root, documents)
    removed = sorted(set(previous_opt_in_layers or []) - set(current_layers))
    result = run(FRONTEND_GATES, selection, ctx, removed_opt_in_layers=removed,
                 retired_opt_in_layers=retired_opt_in_layers)
    result["changed_paths"] = changed
    result["selection"] = [{"gate": gate_id, "triggers": triggers} for gate_id, triggers in selection]
    result["opt_in_layers"] = current_layers
    return result
