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
    """Return the most authoritative artifact matching one of document_types.

    Prefer ``document_types[0]`` (the primary type) over later fallbacks,
    regardless of on-disk filename order. ``os.listdir`` alphabetical order used
    to make a fallback whose filename sorts earlier (``component-registry`` before
    ``component-selection-registry``, ``02_process-task-interface`` before
    ``screen-scene-action-denominator``) shadow the primary artifact and mis-score
    the Component/State/Scope dimensions.
    """
    planned = root / PLANNED_DIR
    if not planned.is_dir():
        return None
    loaded: list[dict[str, Any]] = []
    for path in sorted(planned.iterdir()):
        if not path.is_file():
            continue
        document = _load_json(path)
        if isinstance(document, dict):
            loaded.append(document)
    for document_type in document_types:
        for document in loaded:
            if document.get("document_type") == document_type:
                return document
    return None


def _normalize_status(status: str) -> str:
    """Map artifact-specific statuses onto the unified readiness state machine.

    Unknown statuses are treated as DRAFT so they cannot accidentally certify
    APPROVED.  Explicit BLOCKED/rejected statuses are preserved.
    """
    if not isinstance(status, str):
        return "DRAFT"
    s = status.strip()
    if s in {
        "UNASSESSED", "BLOCKED", "SUPERSEDED", "DEPRECATED", "CONDITIONAL",
        "POC_REQUIRED", "DRAFT", "PROPOSED", "REVIEW_READY", "APPROVED",
    }:
        return s
    component_map = {
        "REQUIREMENTS_DEFINED": "DRAFT",
        "CANDIDATE": "PROPOSED",
        "POC_PASSED": "REVIEW_READY",
        "EXPERIMENTAL": "CONDITIONAL",
    }
    if s in component_map:
        return component_map[s]
    api_map = {
        "NEEDS_BACKEND_REVIEW": "REVIEW_READY",
        "ACCEPTED": "APPROVED",
        "REJECTED": "BLOCKED",
    }
    if s in api_map:
        return api_map[s]
    decision_map = {
        "proposed": "PROPOSED",
        "accepted": "APPROVED",
        "superseded": "SUPERSEDED",
        "stale": "DEPRECATED",
    }
    if s in decision_map:
        return decision_map[s]
    slice_map = {
        "planned": "DRAFT",
        "authorized": "APPROVED",
        "in-progress": "APPROVED",
        "complete": "APPROVED",
        "blocked": "BLOCKED",
    }
    if s in slice_map:
        return slice_map[s]
    page_map = {
        "CANDIDATE": "PROPOSED",
        "READY": "APPROVED",
    }
    if s in page_map:
        return page_map[s]
    if s.lower() == "blocked":
        return "BLOCKED"
    return "DRAFT"


def _worst_status(statuses: list[str]) -> str:
    order = [
        "UNASSESSED", "BLOCKED", "SUPERSEDED", "DEPRECATED", "CONDITIONAL",
        "POC_REQUIRED", "DRAFT", "PROPOSED", "REVIEW_READY", "APPROVED",
    ]
    if not statuses:
        # Nothing to assess must report the worst case, never APPROVED — otherwise
        # an empty dimension list self-certifies as healthy.
        return "UNASSESSED"
    normalized = [_normalize_status(s) for s in statuses]
    worst_index = len(order) - 1
    for status in normalized:
        if status in order:
            worst_index = min(worst_index, order.index(status))
    return order[worst_index]


def _artifact_statuses(artifact: dict[str, Any], key: str, status_key: str = "status") -> list[str]:
    """Collect statuses from a list field, skipping malformed items."""
    items = artifact.get(key) or []
    return [item[status_key] for item in items if isinstance(item, dict) and isinstance(item.get(status_key), str)]


def _check_blueprint_binding(
    artifact: dict[str, Any],
    baseline_sha: str | None,
    blockers: list[str],
) -> None:
    """GAP-POM-002: APPROVED/ready must bind to the current blueprint hash."""
    if baseline_sha is None:
        return
    artifact_sha = artifact.get("blueprint_sha256")
    if artifact_sha != baseline_sha:
        blockers.append(
            f"{artifact.get('document_type')} blueprint_sha256 ({artifact_sha}) 与当前 baseline ({baseline_sha}) 不匹配"
        )


def _derive_dimension_status(
    root: Path,
    baseline_sha: str | None,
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
    _check_blueprint_binding(artifact, baseline_sha, blockers)

    if primary_type == "screen-scene-action-denominator" or document_type == "process-task-interface-model":
        if document_type == "screen-scene-action-denominator":
            statuses = _artifact_statuses(artifact, "dimensions")
            worst = _worst_status(statuses)
            if worst != "APPROVED":
                blockers.append(f"screen-scene-action-denominator 维度状态为 {worst}")
            return worst if not blockers else "BLOCKED", evidence_refs, blockers
        tasks = artifact.get("tasks") or []
        pages = artifact.get("pages") or []
        scenes = artifact.get("scenes") or []
        if not tasks or not pages or not scenes:
            return "BLOCKED", evidence_refs, ["process-task-interface 缺少 tasks/pages/scenes"]
        page_statuses = _artifact_statuses(artifact, "pages")
        worst = _worst_status(page_statuses) if page_statuses else "DRAFT"
        if worst != "APPROVED":
            blockers.append(f"process-task-interface pages 状态为 {worst}")
        return worst if not blockers else "BLOCKED", evidence_refs, blockers

    if primary_type == "decision-closure-register" or document_type == "engineering-decision-log":
        statuses = _artifact_statuses(artifact, "decisions")
        worst = _worst_status(statuses)
        # GAP-POM-002: every decision must be explicitly accepted for APPROVED.
        if worst == "APPROVED" and any(_normalize_status(s) != "APPROVED" for s in statuses):
            worst = _worst_status([s for s in statuses if _normalize_status(s) != "APPROVED"])
        if worst != "APPROVED":
            blockers.append(f"决策状态为 {worst}")
        return worst if not blockers else "BLOCKED", evidence_refs, blockers

    if primary_type == "screen-scene-registry" or document_type == "uiux-functional-spec":
        contracts = artifact.get("page_contracts") or []
        if not contracts:
            return "BLOCKED", evidence_refs, ["uiux-functional-spec 缺少 page_contracts"]
        if document_type == "screen-scene-registry":
            statuses = _artifact_statuses(artifact, "entries")
            worst = _worst_status(statuses)
            if worst != "APPROVED":
                blockers.append(f"screen-scene-registry 状态为 {worst}")
            return worst if not blockers else "BLOCKED", evidence_refs, blockers
        return "APPROVED", evidence_refs, blockers

    if primary_type == "component-selection-register":
        selections = artifact.get("component_selections") or []
        gaps = artifact.get("component_gaps") or []
        blocked = [g for g in gaps if isinstance(g, dict) and g.get("status") in {"blocked", "awaiting-design-system-review"}]
        if blocked:
            return "BLOCKED", evidence_refs, [f"存在 {len(blocked)} 个未解决的 component gap"]
        if not selections:
            return "UNASSESSED", evidence_refs, ["component-selection-register 为空"]
        statuses = _artifact_statuses(artifact, "component_selections")
        # GAP-POM-002: APPROVED only when every selection is APPROVED or POC_PASSED.
        worst = _worst_status(statuses)
        if worst == "APPROVED" and any(_normalize_status(s) not in {"APPROVED", "REVIEW_READY"} for s in statuses):
            worst = _worst_status([s for s in statuses if _normalize_status(s) not in {"APPROVED", "REVIEW_READY"}])
        return worst, evidence_refs, blockers

    if primary_type == "state-ownership-matrix":
        states = artifact.get("states") or []
        missing = [s.get("state_id", "?") for s in states if isinstance(s, dict) and not (s.get("owner") or "").strip()]
        if missing:
            return "BLOCKED", evidence_refs, [f"state ownership 缺失 owner: {', '.join(missing)}"]
        if not states:
            return "UNASSESSED", evidence_refs, ["state-ownership-matrix 为空"]
        # GAP-POM-002: every state must have a category (not a placeholder record).
        missing_category = [s.get("state_id", "?") for s in states if isinstance(s, dict) and not s.get("category")]
        if missing_category:
            return "BLOCKED", evidence_refs, [f"state ownership 缺失 category: {', '.join(missing_category)}"]
        return "APPROVED", evidence_refs, []

    if primary_type == "api-requirement-registry":
        requirements = artifact.get("requirements") or []
        if not requirements:
            return "UNASSESSED", evidence_refs, ["api-requirement-registry 为空"]
        statuses = _artifact_statuses(artifact, "requirements")
        # GAP-POM-002: APPROVED only when every requirement is ACCEPTED.
        worst = _worst_status(statuses)
        if worst == "APPROVED" and any(_normalize_status(s) != "APPROVED" for s in statuses):
            worst = _worst_status([s for s in statuses if _normalize_status(s) != "APPROVED"])
        return worst, evidence_refs, blockers

    if primary_type == "runtime-capability-envelope":
        capabilities = artifact.get("capabilities") or []
        if not capabilities:
            return "UNASSESSED", evidence_refs, ["runtime-capability-envelope 为空"]
        statuses = [_normalize_status(c.get("status", "")) for c in capabilities if isinstance(c, dict)]
        worst = _worst_status(statuses)
        if worst != "APPROVED":
            blockers.append(f"runtime capability 状态为 {worst}")
        return worst if not blockers else "BLOCKED", evidence_refs, blockers

    if primary_type == "test-fixture-plan":
        fixtures = artifact.get("fixtures") or []
        if not fixtures:
            return "UNASSESSED", evidence_refs, ["test-fixture-plan 为空"]
        statuses = _artifact_statuses(artifact, "fixtures")
        worst = _worst_status(statuses)
        if worst != "APPROVED":
            blockers.append(f"test fixture 状态为 {worst}")
        return worst if not blockers else "BLOCKED", evidence_refs, blockers

    if primary_type == "implementation-plan" or document_type == "frontend-implementation-plan":
        slices = artifact.get("slices") or []
        if not slices:
            return "BLOCKED", evidence_refs, ["implementation-plan 缺少 slices"]
        statuses = _artifact_statuses(artifact, "slices")
        # GAP-POM-002: APPROVED only when every slice is authorized or complete.
        worst = _worst_status(statuses)
        if worst == "APPROVED" and any(_normalize_status(s) not in {"APPROVED"} for s in statuses):
            worst = _worst_status([s for s in statuses if _normalize_status(s) not in {"APPROVED"}])
        return worst, evidence_refs, blockers

    if primary_type == "predevelopment-consistency-report":
        dimensions = artifact.get("dimensions") or []
        if not dimensions:
            # An empty consistency report cannot vouch for itself.
            return "UNASSESSED", evidence_refs, ["consistency report 缺少 dimensions"]
        statuses = [d.get("status", "UNASSESSED") for d in dimensions if isinstance(d, dict)]
        worst = _worst_status(statuses)
        if worst != "APPROVED":
            blockers.append(f"consistency report 中维度状态为 {worst}")
        return "BLOCKED" if blockers else worst, evidence_refs, blockers

    return "APPROVED", evidence_refs, []


def compile_readiness_dimensions(root: Path, baseline_sha: str | None) -> list[dict[str, Any]]:
    """Derive the 10 readiness dimensions from existing 10_planned artifacts.

    Every dimension is re-derived from its primary artifact (with upstream
    fallbacks) on every run. A pre-existing predevelopment-consistency-report on
    disk is the previous compiler OUTPUT and is never treated as authoritative,
    so artifact state changes are reflected without a blueprint change.
    Consistency is derived from the other nine dimensions to avoid the circular
    self-reference.
    """
    dimensions: list[dict[str, Any]] = []
    report_ref = f"{PLANNED_DIR}/predevelopment-consistency-report.yaml"
    for dim_id, name, primary_type, document_types in READINESS_DIMENSIONS:
        status, evidence_refs, blockers = _derive_dimension_status(
            root, baseline_sha, dim_id, primary_type, document_types
        )
        dimensions.append({
            "id": dim_id,
            "name": name,
            "status": status,
            "readiness_state": status,
            "description": f"Dimension {name} derived from {primary_type}",
            "evidence_refs": evidence_refs,
            "blockers": blockers,
        })

    # Consistency is derived from the other 9 dimensions to avoid a circular
    # dependency on the pre-existing consistency report (which includes itself).
    consistency = next((d for d in dimensions if d["id"] == "consistency"), None)
    if consistency is not None:
        other_statuses = [d["status"] for d in dimensions if d["id"] != "consistency"]
        consistency_status = _worst_status(other_statuses)
        consistency_blockers: list[str] = []
        if consistency_status != "APPROVED":
            consistency_blockers = [
                f"{d['name']}: {d['status']}"
                for d in dimensions
                if d["id"] != "consistency" and d["status"] != "APPROVED"
            ]
        consistency["status"] = consistency_status
        consistency["readiness_state"] = consistency_status
        consistency["description"] = f"Consistency derived from the other {len(other_statuses)} dimensions"
        consistency["evidence_refs"] = [report_ref]
        consistency["blockers"] = consistency_blockers

    return dimensions


def compile_readiness_report(root: Path) -> dict[str, Any]:
    """Build the canonical predevelopment-consistency-report document.

    Validates the document against document-contracts.json before returning.
    """
    root = root.resolve()
    baseline_sha = _blueprint_sha(root)
    if baseline_sha is None:
        raise ReadinessError("缺少 blueprint-baseline，无法绑定 readiness report")
    dimensions = compile_readiness_dimensions(root, baseline_sha)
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
    configure_utf8_console()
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
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if document["overall_status"] == "APPROVED" else 1
    except (ReadinessError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
