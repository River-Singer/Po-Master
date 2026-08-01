#!/usr/bin/env python3
"""Cross-lane semantic completeness evaluator for PoMaster closeout.

This evaluator is read-only: it never writes to the project tree.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BACKEND_SCRIPTS = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"

sys.path.insert(0, str(BACKEND_SCRIPTS))
sys.path.insert(0, str(FRONTEND_SCRIPTS))

from backend_guide_contract import GUIDES, GuideContractError, compile_guide  # noqa: E402
from delivery_truth_contract import digest_bytes, digest_value  # noqa: E402
from evaluate_backend_gates import GateEvalError, evaluate_backend_gates  # noqa: E402


FRONTEND_BLUEPRINT_BASELINE = "outputs/frontend/00_input/blueprint-baseline.yaml"
BACKEND_BP_REFERENCE = "outputs/backend/00_input/bp-baseline-reference.md"
BACKEND_RESPONSE_PATH = "outputs/handoffs/backend-to-frontend/response.yaml"
VALID_RESPONSE_OUTCOMES = {"confirmed", "baseline", "changed"}


def _load_json_object(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _extract_sha256_hashes(text: str) -> set[str]:
    return set(re.findall(r"[a-f0-9]{64}", text))


def _frontend_blueprint_sha256(baseline: dict[str, Any] | None) -> str | None:
    if baseline is None:
        return None
    blueprint = baseline.get("blueprint") if isinstance(baseline.get("blueprint"), dict) else None
    return blueprint.get("sha256") if blueprint else baseline.get("sha256")


def _p7_passed(frontend_state: dict[str, Any]) -> bool:
    conditions = frontend_state.get("conditions", []) if isinstance(frontend_state, dict) else []
    for condition in conditions:
        if condition.get("id") == "documentation_closeout":
            return condition.get("state") == "passed"
    return False


def _b7_passed(backend_gates: dict[str, Any]) -> bool:
    gates = backend_gates.get("gates", []) if isinstance(backend_gates, dict) else []
    for gate in gates:
        if gate.get("id") == "B7":
            return gate.get("state") == "passed"
    return False


def _frontend_state_summary(frontend_state: dict[str, Any]) -> dict[str, Any]:
    return {
        "document_type": frontend_state.get("document_type"),
        "delivery_state": frontend_state.get("delivery_state"),
        "missing_count": frontend_state.get("missing_count"),
        "conditions": [
            {"id": c.get("id"), "state": c.get("state"), "reason_code": c.get("reason_code")}
            for c in (frontend_state.get("conditions") or [])
        ],
        "observed_generation_sha256": frontend_state.get("observed_generation_sha256"),
    }


def _backend_gates_summary(backend_gates: dict[str, Any]) -> dict[str, Any]:
    return {
        "document_type": backend_gates.get("document_type"),
        "ok": backend_gates.get("ok"),
        "blocked_gates": backend_gates.get("blocked_gates"),
        "passed_gates": backend_gates.get("passed_gates"),
        "semantic_blockers": backend_gates.get("semantic_blockers"),
    }


def evaluate_semantic_completeness(
    root: Path,
    task_id: str,
    review_range: str,
) -> dict[str, Any]:
    """Return a fail-closed cross-lane semantic completeness report."""

    root = root.resolve()
    blocked_conditions: list[str] = []
    blockers: list[str] = []

    # Frontend current state
    frontend_state: dict[str, Any] | None = None
    frontend_error: str | None = None
    try:
        # Lazy import to avoid circular dependency with pomaster.py callers.
        sys.path.insert(0, str(SCRIPT_DIR))
        from pomaster import build_current_state  # noqa: E402
        frontend_state = build_current_state(root, task_id, review_range)
    except Exception as exc:  # noqa: BLE001
        frontend_error = str(exc)
        blockers.append(f"frontend current state evaluation failed: {frontend_error}")
        blocked_conditions.append("frontend_state_available")

    if frontend_state is not None:
        if frontend_state.get("delivery_state") != "complete":
            blocked_conditions.append("frontend_delivery_complete")
            blockers.append("frontend delivery_state is not complete")
        if not _p7_passed(frontend_state):
            blocked_conditions.append("frontend_p7_documentation_closeout")
            blockers.append("frontend P7 documentation closeout has not passed")

    # Backend gate evaluation
    backend_gates: dict[str, Any] | None = None
    backend_error: str | None = None
    try:
        backend_gates = evaluate_backend_gates(root)
    except GateEvalError as exc:
        backend_error = str(exc)
        blockers.append(f"backend gate evaluation failed: {backend_error}")
        blocked_conditions.append("backend_gates_available")

    if backend_gates is not None:
        if not backend_gates.get("ok"):
            blocked_conditions.append("backend_gates_passed")
            blockers.append("backend gates are not all passed")
        if not _b7_passed(backend_gates):
            blocked_conditions.append("backend_b7_documentation_closeout")
            blockers.append("backend B7 documentation closeout has not passed")

    # BP baseline alignment
    baseline = _load_json_object(root / FRONTEND_BLUEPRINT_BASELINE)
    baseline_sha256 = _frontend_blueprint_sha256(baseline)
    bp_reference_text = _read_text(root / BACKEND_BP_REFERENCE)
    reference_hashes = _extract_sha256_hashes(bp_reference_text)

    if baseline_sha256 is None:
        blocked_conditions.append("frontend_blueprint_baseline_hash")
        blockers.append(f"frontend {FRONTEND_BLUEPRINT_BASELINE} has no blueprint sha256")
    if not reference_hashes:
        blocked_conditions.append("backend_bp_reference_hash")
        blockers.append(f"backend {BACKEND_BP_REFERENCE} contains no sha256 hash")
    if baseline_sha256 is not None and reference_hashes and baseline_sha256 not in reference_hashes:
        blocked_conditions.append("bp_baseline_aligned")
        blockers.append(
            "frontend blueprint baseline sha256 is not referenced in backend BP baseline reference"
        )

    # Backend response current
    response = _load_json_object(root / BACKEND_RESPONSE_PATH)
    if response is None:
        blocked_conditions.append("backend_response_exists")
        blockers.append(f"backend response is missing: {BACKEND_RESPONSE_PATH}")
    else:
        outcome = response.get("outcome")
        if outcome not in VALID_RESPONSE_OUTCOMES:
            blocked_conditions.append("backend_response_outcome")
            blockers.append(f"backend response outcome is not approved: {outcome}")

    # Backend Anatomy current
    anatomy_status = "missing"
    try:
        anatomy_check = compile_guide(root, "anatomy", check=True)
        anatomy_status = anatomy_check.get("status", "unknown")
        if anatomy_check.get("status") != "current":
            blocked_conditions.append("backend_anatomy_current")
            blockers.append(f"backend Anatomy guide is not current: {anatomy_check.get('status')}")
    except GuideContractError as exc:
        anatomy_status = f"error: {exc}"
        blocked_conditions.append("backend_anatomy_current")
        blockers.append(f"backend Anatomy guide check failed: {exc}")

    ok = not blocked_conditions
    result = {
        "schema_version": 1,
        "document_type": "semantic-completeness-evaluation",
        "ok": ok,
        "blocked_conditions": blocked_conditions,
        "blockers": blockers,
        "bp_baseline_alignment": {
            "frontend_sha256": baseline_sha256,
            "backend_reference_hashes": sorted(reference_hashes),
            "aligned": baseline_sha256 in reference_hashes if baseline_sha256 and reference_hashes else False,
        },
        "backend_response": {
            "path": BACKEND_RESPONSE_PATH,
            "exists": response is not None,
            "outcome": response.get("outcome") if response else None,
        },
        "backend_anatomy": {
            "target": GUIDES["anatomy"].target,
            "status": anatomy_status,
        },
        "frontend_state": _frontend_state_summary(frontend_state) if frontend_state else {"error": frontend_error},
        "backend_gates": _backend_gates_summary(backend_gates) if backend_gates else {"error": backend_error},
    }
    result["observed_generation_sha256"] = digest_value({
        "blocked_conditions": blocked_conditions,
        "bp_alignment": result["bp_baseline_alignment"],
        "backend_response": result["backend_response"],
        "backend_anatomy": result["backend_anatomy"],
    })
    return result


def _configure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    args = parser.parse_args(argv)

    result = evaluate_semantic_completeness(
        args.project_root.resolve(),
        args.task_id,
        args.review_range,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
