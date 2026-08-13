#!/usr/bin/env python3
"""Compile the 10-dimension frontend predevelopment readiness scaffold.

Reads existing ``10_planned`` artifacts and derives a
``predevelopment-consistency-report`` with 10 readiness dimensions:

1. Scope / 2. Decision / 3. Screen / 4. Component / 5. State /
6. Data & API / 7. Runtime / 8. Quality / 9. Delivery / 10. Consistency

Each dimension uses the unified readiness state machine:
UNASSESSED, DRAFT, PROPOSED, POC_REQUIRED, REVIEW_READY, APPROVED,
CONDITIONAL, BLOCKED, DEPRECATED, SUPERSEDED.

The compiler is fail-closed: a missing artifact for a relevant dimension is
``UNASSESSED`` (not APPROVED). ``compile_predevelopment_confirmation.py`` reads
this report (if present) and blocks implementation when any dimension is not
APPROVED.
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
PLANNED_DIR = "outputs/frontend/10_planned"

READINESS_DIMENSIONS: tuple[tuple[str, str, str, list[str]], ...] = (
    ("scope", "Scope", "screen-scene-action-denominator", [
        "screen-scene-action-denominator",
        "process-task-interface-model",
    ]),
    ("decision", "Decision", "decision-closure-register", [
        "decision-closure-register",
        "engineering-decision-log",
    ]),
    ("screen", "Screen", "screen-scene-registry", [
        "screen-scene-registry",
        "uiux-functional-spec",
    ]),
    ("component", "Component", "component-selection-register", [
        "component-selection-register",
        "component-registry",
    ]),
    ("state", "State", "state-ownership-matrix", [
        "state-ownership-matrix",
        "state-machine-registry",
        "side-effect-graph",
    ]),
    ("data_api", "Data & API", "api-requirement-registry", [
        "api-requirement-registry",
        "data-model-registry",
        "field-semantic-registry",
    ]),
    ("runtime", "Runtime", "runtime-capability-envelope", [
        "runtime-capability-envelope",
        "environment-readiness",
    ]),
    ("quality", "Quality", "test-fixture-plan", [
        "test-fixture-plan",
        "nonfunctional-requirement-registry",
        "performance-budget",
        "critical-scenario-registry",
    ]),
    ("delivery", "Delivery", "implementation-plan", [
        "frontend-implementation-plan",
        "migration-plan",
        "release-and-rollback-plan",
    ]),
    ("consistency", "Consistency", "predevelopment-consistency-report", [
        "predevelopment-consistency-report",
    ]),
)


class ReadinessError(ValueError):
    """Raised when readiness derivation or validation fails."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ReadinessError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ReadinessError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReadinessError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ReadinessError("document-contracts.json 根节点必须是对象")
    return contracts


def _blueprint_sha(root: Path) -> str | None:
    baseline = _load_json(root / "outputs" / "frontend" / "00_input" / "blueprint-baseline.yaml")
    if not isinstance(baseline, dict):
        return None
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and len(sha) == 64:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and len(sha) == 64:
        return sha
    return None


def _find_artifact(root: Path, document_types: list[str]) -> dict[str, Any] | None:
    for name in os.listdir(root / PLANNED_DIR) if (root / PLANNED_DIR).is_dir() else []:
        path = root / PLANNED_DIR / name
        if not path.is_file():
            continue
        document = _load_json(path)
        if document and document.get("document_type") in document_types:
            return document
    return None


def _worst_status(statuses: list[str]) -> str:
    order = [
        "UNASSESSED", "BLOCKED", "SUPERSEDED", "DEPRECATED", "CONDITIONAL",
        "POC_REQUIRED", "DRAFT", "PROPOSED", "REVIEW_READY", "APPROVED",
    ]
    if not statuses:
        # Nothing to assess must report the worst case, never APPROVED — otherwise
        # an empty dimension list self-certifies as healthy.
        return "UNASSESSED"
    worst_index = len(order) - 1
    for status in statuses:
        if status in order:
            worst_index = min(worst_index, order.index(status))
    return order[worst_index]


def _derive_dimension_status(
    root: Path,
    dim_id: str,
    primary_type: str,
    document_types: list[str],
) -> tuple[str, list[str], list[str]]:
    """Return (status, evidence_refs, blockers) for one dimension.

    Looks for the most authoritative artifact (primary_type) and falls back to
    upstream planned artifacts. If no artifact is found the dimension is
    UNASSESSED; if a required sub-condition is violated it is BLOCKED.
    """
    evidence_refs: list[str] = []
    blockers: list[str] = []
    artifact = _find_artifact(root, document_types)
    if artifact is None:
        return "UNASSESSED", evidence_refs, [f"缺少 {primary_type} artifact"]

    evidence_refs.append(f"{PLANNED_DIR}/{artifact.get('document_type', primary_type)}.yaml")
    document_type = artifact.get("document_type")

    if primary_type == "screen-scene-action-denominator" or document_type == "process-task-interface-model":
        tasks = artifact.get("tasks") or []
        pages = artifact.get("pages") or []
        scenes = artifact.get("scenes") or []
        if not tasks or not pages or not scenes:
            return "BLOCKED", evidence_refs, ["process-task-interface 缺少 tasks/pages/scenes"]
        return "APPROVED", evidence_refs, []

    if primary_type == "decision-closure-register" or document_type == "engineering-decision-log":
        decisions = artifact.get("decisions") or []
        if any(d.get("status") == "proposed" for d in decisions if isinstance(d, dict)):
            return "PROPOSED", evidence_refs, ["存在未闭合的 proposed 决策"]
        if any(d.get("status") == "BLOCKED" for d in decisions if isinstance(d, dict)):
            return "BLOCKED", evidence_refs, ["存在 BLOCKED 决策"]
        return "APPROVED", evidence_refs, []

    if primary_type == "screen-scene-registry" or document_type == "uiux-functional-spec":
        contracts = artifact.get("page_contracts") or []
        if not contracts:
            return "BLOCKED", evidence_refs, ["uiux-functional-spec 缺少 page_contracts"]
        return "APPROVED", evidence_refs, []

    if primary_type == "component-selection-register":
        selections = artifact.get("component_selections") or []
        gaps = artifact.get("component_gaps") or []
        blocked = [g for g in gaps if isinstance(g, dict) and g.get("status") in {"blocked", "awaiting-design-system-review"}]
        if blocked:
            return "BLOCKED", evidence_refs, [f"存在 {len(blocked)} 个未解决的 component gap"]
        if not selections:
            return "UNASSESSED", evidence_refs, ["component-selection-register 为空"]
        return "APPROVED", evidence_refs, []

    if primary_type == "state-ownership-matrix":
        states = artifact.get("states") or []
        missing = [s.get("state_id", "?") for s in states if isinstance(s, dict) and not (s.get("owner") or "").strip()]
        if missing:
            return "BLOCKED", evidence_refs, [f"state ownership 缺失 owner: {', '.join(missing)}"]
        return "APPROVED", evidence_refs, []

    if primary_type == "api-requirement-registry":
        requirements = artifact.get("requirements") or []
        if not requirements:
            return "UNASSESSED", evidence_refs, ["api-requirement-registry 为空"]
        blocked = [r.get("id", "?") for r in requirements if isinstance(r, dict) and r.get("status") == "BLOCKED"]
        if blocked:
            return "BLOCKED", evidence_refs, [f"API requirement 被 BLOCKED: {', '.join(blocked)}"]
        return "APPROVED", evidence_refs, []

    if primary_type == "runtime-capability-envelope":
        capabilities = artifact.get("capabilities") or []
        if not capabilities:
            return "UNASSESSED", evidence_refs, ["runtime-capability-envelope 为空"]
        unsupported = [c.get("id", "?") for c in capabilities if isinstance(c, dict) and c.get("support_level") == "unsupported"]
        if unsupported:
            return "BLOCKED", evidence_refs, [f"runtime 不支持: {', '.join(unsupported)}"]
        return "APPROVED", evidence_refs, []

    if primary_type == "test-fixture-plan":
        fixtures = artifact.get("fixtures") or []
        if not fixtures:
            return "UNASSESSED", evidence_refs, ["test-fixture-plan 为空"]
        return "APPROVED", evidence_refs, []

    if primary_type == "frontend-implementation-plan":
        slices = artifact.get("slices") or []
        if not slices:
            return "BLOCKED", evidence_refs, ["implementation-plan 缺少 slices"]
        blocked = [s.get("id", "?") for s in slices if isinstance(s, dict) and s.get("status") == "blocked"]
        if blocked:
            return "BLOCKED", evidence_refs, [f"implementation slice 被 BLOCKED: {', '.join(blocked)}"]
        return "APPROVED", evidence_refs, []

    if primary_type == "predevelopment-consistency-report":
        dimensions = artifact.get("dimensions") or []
        if not dimensions:
            # An empty consistency report cannot vouch for itself.
            return "UNASSESSED", evidence_refs, ["consistency report 缺少 dimensions"]
        statuses = [d.get("status", "UNASSESSED") for d in dimensions if isinstance(d, dict)]
        worst = _worst_status(statuses)
        if worst != "APPROVED":
            blockers.append(f"consistency report 中维度状态为 {worst}")
        return worst, evidence_refs, blockers

    return "APPROVED", evidence_refs, []


def compile_readiness_dimensions(root: Path) -> list[dict[str, Any]]:
    """Derive the 10 readiness dimensions from existing 10_planned artifacts.

    If an authoritative predevelopment-consistency-report already exists, its
    dimension statuses are treated as authoritative. This keeps the report
    idempotent and lets explicitly approved dimensions remain APPROVED.
    """
    existing_report = _load_json(root / PLANNED_DIR / "predevelopment-consistency-report.yaml")
    report_statuses: dict[str, str] = {}
    if isinstance(existing_report, dict):
        for dim in existing_report.get("dimensions", []) or []:
            if isinstance(dim, dict) and isinstance(dim.get("id"), str):
                report_statuses[dim["id"]] = dim.get("status", "UNASSESSED")

    dimensions: list[dict[str, Any]] = []
    report_ref = f"{PLANNED_DIR}/predevelopment-consistency-report.yaml"
    for dim_id, name, primary_type, document_types in READINESS_DIMENSIONS:
        if report_statuses and dim_id in report_statuses:
            status = report_statuses[dim_id]
            evidence_refs = [report_ref]
            blockers: list[str] = []
            description = f"Dimension {name} taken from authoritative predevelopment-consistency-report"
        else:
            status, evidence_refs, blockers = _derive_dimension_status(root, dim_id, primary_type, document_types)
            description = f"Dimension {name} derived from {primary_type}"
        dimensions.append({
            "id": dim_id,
            "name": name,
            "status": status,
            "readiness_state": status,
            "description": description,
            "evidence_refs": evidence_refs,
            "blockers": blockers,
        })
    return dimensions


def compile_readiness_report(root: Path) -> dict[str, Any]:
    """Build the canonical predevelopment-consistency-report document.

    Validates the document against document-contracts.json before returning.
    """
    root = root.resolve()
    baseline_sha = _blueprint_sha(root)
    if baseline_sha is None:
        raise ReadinessError("缺少 blueprint-baseline，无法绑定 readiness report")
    dimensions = compile_readiness_dimensions(root)
    statuses = [d["status"] for d in dimensions]
    overall_status = _worst_status(statuses)
    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "predevelopment-consistency-report",
        "blueprint_sha256": baseline_sha,
        "dimensions": dimensions,
        "overall_status": overall_status,
    }
    contracts = _load_contracts()
    errors = list(validate_document("predevelopment-consistency-report", document, contracts))
    if errors:
        raise ReadinessError("readiness report 校验失败: " + "; ".join(errors))
    return document


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the report (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        document = compile_readiness_report(root)
        output_relative = f"{PLANNED_DIR}/predevelopment-consistency-report.yaml"
        try:
            resolved, _ = resolve_output_path(root, output_relative)
        except OutputPathError as exc:
            raise ReadinessError(str(exc)) from exc
        payload = _canonical(document)
        if resolved.is_file() and resolved.read_bytes() == payload:
            status = "unchanged"
        else:
            status = "changed" if args.confirm else "dry_run_changed"
        if args.confirm and status == "changed":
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
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "status": status,
            "path": output_relative,
            "overall_status": document["overall_status"],
            "dimensions": {d["id"]: d["status"] for d in document["dimensions"]},
            "document": document,
        }, ensure_ascii=True, indent=2, sort_keys=True))
        return 0 if document["overall_status"] == "APPROVED" else 1
    except (ReadinessError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=True, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
