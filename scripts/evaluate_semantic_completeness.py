#!/usr/bin/env python3
"""Cross-lane semantic completeness evaluator for PoMaster closeout.

This evaluator is read-only: it never writes to the project tree.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping, Sequence


SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BACKEND_SCRIPTS = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"
ARCHITECT_SCRIPTS = PACKAGE_ROOT / "components/what-architect-should-do/scripts"

sys.path.insert(0, str(BACKEND_SCRIPTS))
sys.path.insert(0, str(FRONTEND_SCRIPTS))
sys.path.insert(0, str(ARCHITECT_SCRIPTS))

from backend_guide_contract import GUIDES, GuideContractError, compile_guide  # noqa: E402
from delivery_truth_contract import digest_bytes, digest_value  # noqa: E402
from evaluate_backend_gates import GateEvalError, evaluate_backend_gates  # noqa: E402
from audit_spec_intrusion import audit as audit_spec_intrusion, content_guard  # noqa: E402
from code_check import evaluate_spec_replay_report  # noqa: E402


FRONTEND_BLUEPRINT_BASELINE = "outputs/frontend/00_input/blueprint-baseline.yaml"
BACKEND_BP_REFERENCE = "outputs/backend/00_input/bp-baseline-reference.md"
BACKEND_RESPONSE_PATH = "outputs/handoffs/backend-to-frontend/response.yaml"
VALID_RESPONSE_OUTCOMES = {"confirmed", "baseline", "changed"}
CLOSEOUT_RECEIPT_ROOT = "outputs/.pomaster/closeout-receipts"
INVOCATION_ROOT = "outputs/skill-invocations"
WAIVABLE_CLOSEOUT_CHECKS = frozenset({"tester-quality"})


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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _link_like(path: Path) -> bool:
    junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(junction and junction())


def _safe_invocation_report(root: Path, value: Path | None) -> Path | None:
    if value is None:
        return None
    candidate = value if value.is_absolute() else root / value
    candidate = candidate.absolute()
    invocation_root = (root / INVOCATION_ROOT).resolve(strict=False)
    try:
        candidate.resolve(strict=False).relative_to(invocation_root)
    except ValueError as exc:
        raise ValueError(f"closeout evidence must stay under {INVOCATION_ROOT}: {value}") from exc
    current = root.resolve()
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"closeout evidence escapes project root: {value}") from exc
    for part in relative.parts:
        current = current / part
        if current.exists() and _link_like(current):
            raise ValueError(f"closeout evidence cannot traverse a link-like path: {value}")
    return candidate


def _repository_revision(root: Path, explicit: str | None) -> tuple[str | None, str | None]:
    if explicit and explicit.strip():
        return explicit.strip(), None
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"repository revision unavailable: {exc}"
    revision = completed.stdout.strip()
    if completed.returncode != 0 or not revision:
        return None, f"repository revision unavailable: {completed.stderr.strip() or 'git rev-parse failed'}"
    return revision, None


def _quality_gate_result(
    root: Path,
    report_path: Path | None,
    task_id: str,
    review_range: str,
    repository_revision: str,
) -> dict[str, Any]:
    display = report_path.relative_to(root).as_posix() if report_path is not None else None
    if report_path is None:
        return {"status": "blocked", "reason": "tester quality report is missing", "evidence": []}
    if not report_path.is_file():
        return {"status": "blocked", "reason": f"tester quality report is missing: {display}", "evidence": []}
    try:
        report = _load_json_object(report_path)
    except OSError as exc:
        return {"status": "blocked", "reason": f"tester quality report cannot be read: {exc}", "evidence": []}
    if report is None:
        return {"status": "blocked", "reason": "tester quality report is not a JSON object", "evidence": []}
    blockers: list[str] = []
    if not isinstance(report.get("schemaVersion"), str) or not report.get("schemaVersion", "").strip():
        blockers.append("tester quality schemaVersion is missing")
    scope = report.get("pomaster_scope") if isinstance(report.get("pomaster_scope"), dict) else {}
    if scope.get("task_id") != task_id:
        blockers.append("tester quality report task_id mismatch")
    if scope.get("review_range") != review_range:
        blockers.append("tester quality report review_range mismatch")
    if scope.get("repository_revision") != repository_revision:
        blockers.append("tester quality report repository_revision mismatch")
    lifecycle = report.get("lifecycle") if isinstance(report.get("lifecycle"), dict) else {}
    decision = report.get("decision") if isinstance(report.get("decision"), dict) else {}
    if lifecycle.get("phase") != "COMPLETED":
        blockers.append("tester quality lifecycle is not COMPLETED")
    scope_confirmation = (
        lifecycle.get("scopeConfirmation")
        if isinstance(lifecycle.get("scopeConfirmation"), dict)
        else {}
    )
    if scope_confirmation.get("status") != "CONFIRMED":
        blockers.append("tester quality scope confirmation is not explicit CONFIRMED")
    scope_version = lifecycle.get("scopeVersion")
    if not isinstance(scope_version, int) or isinstance(scope_version, bool) or scope_version < 1:
        blockers.append("tester quality scopeVersion must be a positive integer")
    if decision.get("status") != "PASS":
        blockers.append(f"tester quality decision is not PASS: {decision.get('status')}")
    counts = report.get("counts") if isinstance(report.get("counts"), dict) else {}
    if any(
        not isinstance(counts.get(field), int) or isinstance(counts.get(field), bool)
        for field in ("p0", "p1", "p2", "p3")
    ):
        blockers.append("tester quality counts must contain integer p0/p1/p2/p3")
    elif counts.get("p0") or counts.get("p1"):
        blockers.append("tester quality report contains P0/P1 findings")
    categories = (
        report.get("testScope", {}).get("categories", [])
        if isinstance(report.get("testScope"), dict)
        else []
    )
    if not isinstance(categories, list):
        blockers.append("tester quality categories are invalid")
        categories = []
    selected_categories: list[dict[str, Any]] = []
    for category in categories:
        if not isinstance(category, dict):
            blockers.append("tester quality category row is invalid")
            continue
        if category.get("selected") is True:
            selected_categories.append(category)
        if category.get("selected") is True and category.get("status") not in {"PASS", "NOT_APPLICABLE"}:
            blockers.append(
                f"tester quality selected category {category.get('id')} is {category.get('status')}"
            )
    if not selected_categories:
        blockers.append("tester quality report has no explicitly selected category")
    elif not any(category.get("status") == "PASS" for category in selected_categories):
        blockers.append("tester quality selected categories are all NOT_APPLICABLE")
    unverified = report.get("unverified")
    if not isinstance(unverified, list):
        blockers.append("tester quality unverified must be a list")
    elif unverified:
        blockers.append("tester quality report still contains unverified items")
    evidence = [{"path": display, "sha256": _sha256(report_path)}]
    return {
        "status": "blocked" if blockers else "passed",
        "reason": "; ".join(blockers) if blockers else "tester quality report is current and passed",
        "evidence": evidence,
        "decision": decision.get("status"),
        "blockers": blockers,
    }


def _replay_result(
    root: Path,
    report_path: Path | None,
    task_id: str,
    review_range: str,
    repository_revision: str,
) -> dict[str, Any]:
    if report_path is None:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", task_id).strip("-.") or "task"
        report_path = root / INVOCATION_ROOT / f"{slug}-replay-against-spec" / "report-data.json"
    try:
        report_path = _safe_invocation_report(root, report_path)
    except ValueError as exc:
        return {
            "status": "blocked",
            "reason": str(exc),
            "evidence": [],
            "machine_status": "unavailable",
            "details": {"errors": [str(exc)]},
        }
    assert report_path is not None
    verdict = evaluate_spec_replay_report(
        report_path, task_id, review_range, repository_revision
    )
    status = "passed" if verdict.status == "passed" else "blocked"
    evidence: list[dict[str, str]] = []
    if report_path.is_file():
        evidence.append({"path": report_path.relative_to(root).as_posix(), "sha256": _sha256(report_path)})
        for name in ("report.md", "summary.html"):
            artifact = report_path.parent / name
            if artifact.is_file():
                evidence.append({"path": artifact.relative_to(root).as_posix(), "sha256": _sha256(artifact)})
            else:
                status = "blocked"
    reason = verdict.summary
    if status == "blocked" and len(evidence) < 3 and report_path.is_file():
        reason += "；spec replay 缺少 report.md 或 summary.html。"
    details = dict(verdict.details or {})
    if "report_path" in details:
        details["report_path"] = report_path.relative_to(root).as_posix()
    return {
        "status": status,
        "reason": reason,
        "evidence": evidence,
        "machine_status": verdict.status,
        "details": details,
    }


def _typed_waiver(
    check_id: str,
    task_id: str,
    review_range: str,
    repository_revision: str,
    owner: str | None,
    reason: str | None,
) -> dict[str, Any] | None:
    if (
        check_id not in WAIVABLE_CLOSEOUT_CHECKS
        or not owner
        or not owner.strip()
        or not reason
        or not reason.strip()
    ):
        return None
    return {
        "schema_version": 1,
        "document_type": "pomaster-closeout-waiver",
        "check_id": check_id,
        "task_id": task_id,
        "review_range": review_range,
        "repository_revision": repository_revision,
        "owner": owner.strip(),
        "reason": reason.strip(),
    }


def _deviation_permit_expiry_check(root: Path) -> dict[str, Any]:
    """PR-6 deferred closeout consumption, landed by PR-9 (concept-ledger line).

    Opt-in by file presence (PRD 12.3): without deviation-permits.yaml this
    check silently passes so existing projects keep byte-compatible closeouts.
    With one present, an ACTIVE permit whose expires_when condition has already
    occurred blocks closeout. The expiry semantics are imported from
    manage_acr.py (single implementation shared with --check and the PR-9
    three-way reconciliation report).
    """

    try:
        from manage_acr import (  # noqa: PLC0415 - keep module import light
            ACR_LEDGER_REL,
            DEVIATION_PERMITS_REL,
            _load_document,
            evaluate_permit_expiry,
        )
    except Exception as exc:  # noqa: BLE001 - component layout guard
        return {
            "status": "blocked",
            "reason": f"deviation permit expiry check unavailable: {exc}",
            "evidence": [],
            "expired_active_permits": [],
        }
    permits_path = root.joinpath(*Path(DEVIATION_PERMITS_REL).parts)
    ledger_path = root.joinpath(*Path(ACR_LEDGER_REL).parts)
    permits, permits_error = _load_document(permits_path)
    ledger, _ledger_error = _load_document(ledger_path)
    if permits is None:
        if permits_error is not None:
            return {
                "status": "blocked",
                "reason": f"deviation-permits.yaml is unreadable: {permits_error}",
                "evidence": [],
                "expired_active_permits": [],
            }
        return {
            "status": "passed",
            "reason": "deviation-permits.yaml 不存在（opt-in 未开启，行为静默）",
            "evidence": [],
            "expired_active_permits": [],
        }
    acr_index: dict[str, dict[str, Any]] = {}
    if isinstance(ledger, dict):
        acr_index = {
            entry["acr_id"]: entry
            for entry in (ledger.get("entries", []) or [])
            if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str)
        }
    blockers: list[str] = []
    expired: list[str] = []
    for position, permit in enumerate(permits.get("permits", []) or []):
        where = f"deviation-permits.permits[{position}]"
        label = (
            str(permit["id"])
            if isinstance(permit, dict) and isinstance(permit.get("id"), str)
            else where
        )
        if not isinstance(permit, dict):
            blockers.append(f"{where} 必须是对象")
            continue
        state, detail = evaluate_permit_expiry(permit, acr_index)
        if state == "expired" and permit.get("status") == "ACTIVE":
            expired.append(label)
            blockers.append(
                f"Deviation Permit {label} 过期未清（blocker）: {detail}"
                "——用 manage_acr.py clear --permit 显式清偿或在 deviation-permits.yaml 置 CLEARED"
            )
        elif state == "expired":
            # Already CLEARED: kept visible, not blocking.
            blockers.append(f"Deviation Permit {label}: {detail}")
    return {
        "status": "blocked" if expired or any("必须是对象" in item for item in blockers) else "passed",
        "reason": "; ".join(blockers) if blockers else "deviation permits carry no expired ACTIVE debt",
        "evidence": [
            {"path": DEVIATION_PERMITS_REL, "sha256": digest_bytes(permits_path.read_bytes())}
        ] if permits_path.is_file() else [],
        "expired_active_permits": expired,
    }


def _closeout_evidence(
    root: Path,
    task_id: str,
    review_range: str,
    repository_revision: str,
    *,
    quality_report: Path | None,
    spec_replay_report: Path | None,
    waived_checks: Sequence[str],
    waiver_owner: str | None,
    waiver_reason: str | None,
) -> dict[str, Any]:
    quality = _quality_gate_result(
        root, quality_report, task_id, review_range, repository_revision
    )
    waivers: list[dict[str, Any]] = []
    if quality["status"] != "passed" and "tester-quality" in waived_checks:
        waiver = _typed_waiver(
            "tester-quality", task_id, review_range, repository_revision, waiver_owner, waiver_reason
        )
        if waiver is not None:
            waivers.append(waiver)
            quality = {
                **quality,
                "status": "waived",
                "reason": "tester quality gate explicitly waived by accountable owner",
                "waiver": waiver,
            }

    replay = _replay_result(
        root, spec_replay_report, task_id, review_range, repository_revision
    )
    try:
        intrusion = audit_spec_intrusion(root)
    except (OSError, UnicodeError, ValueError) as exc:
        intrusion = None
        intrusion_result = {
            "status": "blocked",
            "reason": f"spec intrusion audit failed: {exc}",
            "scan_scope": ".trellis/spec/**",
            "summary": {},
            "hard_fail": [],
            "warning": [],
        }
    if intrusion is not None:
        intrusion_status = "blocked" if intrusion.hard_fail or intrusion.warning else "passed"
        intrusion_result = {
            "status": intrusion_status,
            "reason": (
                "spec intrusion audit is clean"
                if intrusion_status == "passed"
                else "spec intrusion audit has hard-fail or warning findings"
            ),
            "scan_scope": intrusion.scan_scope,
            "summary": intrusion.summary,
            "hard_fail": [asdict(item) for item in intrusion.hard_fail],
            "warning": [asdict(item) for item in intrusion.warning],
        }
    try:
        guard = content_guard(root, review_range)
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError) as exc:
        guard = None
        guard_result = {
            "status": "blocked",
            "reason": f"typed spec content guard failed: {exc}",
            "scan_scope": ".trellis/spec/frontend/** + .trellis/spec/backend/** + .trellis/spec/guides/**",
            "mode": "unavailable",
            "review_range": review_range,
            "scope_errors": [str(exc)],
            "summary": {},
            "violations": [],
        }
    if guard is not None:
        guard_status = "blocked" if guard.violations else "passed"
        guard_result = {
            "status": guard_status,
            "reason": (
                "typed spec content guard is clean"
                if guard_status == "passed"
                else "typed spec content guard found scoped violations"
            ),
            "scan_scope": guard.scan_scope,
            "mode": guard.mode,
            "review_range": guard.review_range,
            "scope_errors": list(guard.scope_errors),
            "summary": guard.summary,
            "violations": [asdict(item) for item in guard.violations],
        }
    checks = {
        "tester-quality": quality,
        "spec-replay": replay,
        "spec-intrusion": intrusion_result,
        "spec-content-guard": guard_result,
        # PR-9: expired-uncleared Deviation Permits block closeout (PRD ch.7
        # "Deviation Permit 过期未清 -> closeout blocker"; PR-6 deferred the
        # mount here, explicitly booked in the governance concept ledger).
        "deviation-permit-expiry": _deviation_permit_expiry_check(root),
    }
    blockers = [check_id for check_id, value in checks.items() if value["status"] == "blocked"]
    evidence_bindings = sorted(
        [binding for value in checks.values() for binding in value.get("evidence", [])],
        key=lambda item: item["path"],
    )
    for waiver in waivers:
        evidence_bindings.append({
            "type": "waiver",
            "check_id": waiver["check_id"],
            "sha256": digest_value(waiver),
        })
    return {
        "status": "passed" if not blockers else "blocked",
        "task_id": task_id,
        "review_range": review_range,
        "repository_revision": repository_revision,
        "checks": checks,
        "waivers": waivers,
        "evidence_bindings": evidence_bindings,
        "blocked_checks": blockers,
    }


def evaluate_semantic_completeness(
    root: Path,
    task_id: str,
    review_range: str,
    *,
    frontend_state: dict[str, Any] | None = None,
    repository_revision: str | None = None,
    quality_report: Path | None = None,
    spec_replay_report: Path | None = None,
    waived_checks: Sequence[str] = (),
    waiver_owner: str | None = None,
    waiver_reason: str | None = None,
) -> dict[str, Any]:
    """Return a fail-closed cross-lane semantic completeness report."""

    root = root.resolve()
    blocked_conditions: list[str] = []
    blockers: list[str] = []

    invalid_waivers = sorted(set(waived_checks) - WAIVABLE_CLOSEOUT_CHECKS)
    if invalid_waivers:
        blocked_conditions.append("closeout_waiver_valid")
        blockers.append("unsupported closeout waiver: " + ", ".join(invalid_waivers))
    if waived_checks and (
        not waiver_owner
        or not waiver_owner.strip()
        or not waiver_reason
        or not waiver_reason.strip()
    ):
        blocked_conditions.append("closeout_waiver_valid")
        blockers.append("typed closeout waiver requires a non-empty owner and reason")

    revision, revision_error = _repository_revision(root, repository_revision)
    if revision is None:
        blocked_conditions.append("repository_revision_available")
        blockers.append(revision_error or "repository revision is unavailable")

    try:
        quality_report = _safe_invocation_report(root, quality_report)
        spec_replay_report = _safe_invocation_report(root, spec_replay_report)
    except ValueError as exc:
        blocked_conditions.append("closeout_evidence_path_safe")
        blockers.append(str(exc))
        quality_report = None
        spec_replay_report = None

    # Frontend current state
    frontend_error: str | None = None
    if frontend_state is None:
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

    closeout_evidence: dict[str, Any] | None = None
    if revision is not None:
        closeout_evidence = _closeout_evidence(
            root,
            task_id,
            review_range,
            revision,
            quality_report=quality_report,
            spec_replay_report=spec_replay_report,
            waived_checks=waived_checks,
            waiver_owner=waiver_owner,
            waiver_reason=waiver_reason,
        )
        for check_id in closeout_evidence["blocked_checks"]:
            blocked_conditions.append(check_id.replace("-", "_") + "_current")
            blockers.append(f"closeout evidence blocked: {check_id}")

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
        "repository_revision": revision,
        "closeout_evidence": closeout_evidence or {
            "status": "blocked",
            "blocked_checks": ["repository-revision"],
            "checks": {},
            "waivers": [],
            "evidence_bindings": [],
        },
    }
    result["observed_generation_sha256"] = digest_value({
        "blocked_conditions": blocked_conditions,
        "bp_alignment": result["bp_baseline_alignment"],
        "backend_response": result["backend_response"],
        "backend_anatomy": result["backend_anatomy"],
        "repository_revision": revision,
        "closeout_evidence": result["closeout_evidence"],
    })
    receipt_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", task_id).strip("-.") or "task"
    receipt_path = f"{CLOSEOUT_RECEIPT_ROOT}/{receipt_slug}.json"
    result["closeout_receipt"] = {
        "schema_version": 1,
        "document_type": "pomaster-closeout-receipt",
        "task_id": task_id,
        "review_range": review_range,
        "repository_revision": revision,
        "decision": "allow-closeout" if ok else "block-closeout",
        "semantic_completeness_sha256": result["observed_generation_sha256"],
        "blocked_conditions": list(blocked_conditions),
        "blockers": list(blockers),
        "checks": result["closeout_evidence"].get("checks", {}),
        "waivers": result["closeout_evidence"].get("waivers", []),
        "evidence_bindings": result["closeout_evidence"].get("evidence_bindings", []),
        "receipt_path": receipt_path,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    parser.add_argument("--repository-revision")
    parser.add_argument("--quality-report", type=Path)
    parser.add_argument("--spec-replay-report", type=Path)
    parser.add_argument(
        "--waive-closeout-check",
        action="append",
        default=[],
        choices=sorted(WAIVABLE_CLOSEOUT_CHECKS),
    )
    parser.add_argument("--waiver-owner")
    parser.add_argument("--waiver-reason")
    args = parser.parse_args(argv)

    result = evaluate_semantic_completeness(
        args.project_root.resolve(),
        args.task_id,
        args.review_range,
        repository_revision=args.repository_revision,
        quality_report=args.quality_report,
        spec_replay_report=args.spec_replay_report,
        waived_checks=args.waive_closeout_check,
        waiver_owner=args.waiver_owner,
        waiver_reason=args.waiver_reason,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
