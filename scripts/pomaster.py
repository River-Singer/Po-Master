#!/usr/bin/env python3
"""Unified dry-run-first PoMaster lifecycle and transparent code-check entrypoint."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BACKEND_SCRIPTS = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"
sys.path.insert(0, str(FRONTEND_SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from delivery_truth_contract import (  # noqa: E402
    CONFIRMATION_MARKDOWN_PATH,
    CONFIRMATION_PATH,
    MATRIX_PATH,
    DeliveryTruthError,
    build_predevelopment_confirmation,
    digest_bytes,
    digest_value,
    load_current_matrix,
    pretty_bytes,
    reconcile_matrix,
    render_predevelopment_confirmation,
    validate_matrix_document,
    verify_current_p2_authorization,
)
from compile_frontend_backend_handoff import (  # noqa: E402
    DEFAULT_CONTRACT,
    DEFAULT_MARKDOWN,
    DEFAULT_OPENAPI,
    DEFAULT_RECEIPTS,
    DEFAULT_SOURCE,
    compile_candidate_openapi,
    compile_contract,
    lifecycle_handoff_state,
    load_source_bundle,
    pretty_bytes as handoff_pretty_bytes,
    receipt_document,
    render_markdown,
    validate_handoff_responsibility_bindings,
)
from compile_frontend_governance_factsources import (  # noqa: E402
    GovernanceError,
    compile_governance_factsources,
)
from compile_frontend_prototype_extraction import (  # noqa: E402
    PrototypeExtractionError,
    scaffold_prototype_extraction,
)
from compile_frontend_page_spec import (  # noqa: E402
    PageSpecError,
    scaffold_page_spec,
)
from frontend_backend_contract import validate_backend_response  # noqa: E402
from manage_frontend_lifecycle import LifecycleError, closeout as lifecycle_closeout  # noqa: E402
from pomaster_transaction import (  # noqa: E402
    JOURNAL_ROOT,
    STATE_PATH,
    TransactionError,
    active_journals,
    canonical,
    commit,
    recover,
)
from compile_indexes import (  # noqa: E402
    IndexCompiler,
    IndexError as CompileIndexError,
    OUTPUT_PATHS as INDEX_OUTPUT_PATHS,
)
from evaluate_semantic_completeness import (  # noqa: E402
    WAIVABLE_CLOSEOUT_CHECKS,
    evaluate_semantic_completeness,
)
import code_check  # noqa: E402

sys.path.insert(0, str(BACKEND_SCRIPTS))
from manage_backend_lifecycle import (  # noqa: E402
    BackendLifecycleError,
    execute_backend_command,
)


TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _configure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


CONDITIONS = (
    "business_scope",
    "frontend_development",
    "backend_responsibility_coverage",
    "backend_approval",
    "integration",
    "release",
    "documentation_closeout",
)
BACKEND_RESPONSE_PATH = "outputs/handoffs/backend-to-frontend/response.yaml"
BACKEND_RESPONSE_MARKDOWN_PATH = "outputs/handoffs/backend-to-frontend/BACKEND-TO-FRONTEND.md"
BACKEND_RESPONSE_RECEIPTS_ROOT = "outputs/handoffs/backend-to-frontend/sync-receipts"
LIFECYCLE_PATH = "outputs/frontend/10_planned/00_lifecycle.yaml"
MAINTENANCE_RECEIPT_ROOT = "outputs/frontend/20_verified/receipts"


class PomasterError(ValueError):
    pass


def _load_optional(root: Path, relative: str) -> tuple[dict[str, Any] | None, bytes | None]:
    path = root.joinpath(*Path(relative).parts)
    if not path.is_file():
        return None, None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PomasterError(f"cannot read {relative}: {exc}") from exc
    if not isinstance(value, dict):
        raise PomasterError(f"{relative} must contain an object")
    return value, path.read_bytes()


def _read_overlay_json(root: Path, relative: str, overlay: dict[str, bytes]) -> tuple[dict[str, Any] | None, bytes | None]:
    if relative in overlay:
        payload = overlay[relative]
        try:
            value = json.loads(payload.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise PomasterError(f"candidate {relative} is invalid: {exc}") from exc
        if not isinstance(value, dict):
            raise PomasterError(f"candidate {relative} must contain an object")
        return value, payload
    return _load_optional(root, relative)


def _current_matrix_projection(root: Path, overlay: dict[str, bytes]) -> tuple[dict[str, Any] | None, bytes | None, str | None]:
    try:
        if MATRIX_PATH in overlay:
            document = json.loads(overlay[MATRIX_PATH].decode("utf-8"))
            matrix = validate_matrix_document(root, document, require_complete=True)
            if overlay[MATRIX_PATH] != pretty_bytes(matrix):
                raise DeliveryTruthError("candidate responsibility matrix bytes are not canonical")
            return matrix, overlay[MATRIX_PATH], None
        path, matrix = load_current_matrix(root, require_complete=True)
        return matrix, path.read_bytes(), None
    except (DeliveryTruthError, OSError, UnicodeError, ValueError) as exc:
        return None, overlay.get(MATRIX_PATH), str(exc)


def _current_handoff_projection(
    root: Path, task_id: str, review_range: str, matrix: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, dict[str, bytes], str | None]:
    outputs = {
        DEFAULT_CONTRACT: b"",
        DEFAULT_OPENAPI: b"",
        DEFAULT_MARKDOWN: b"",
        f"{DEFAULT_RECEIPTS}/{task_id}.yaml": b"",
    }
    try:
        if matrix is None:
            raise PomasterError("current responsibility matrix is required before backend handoff projection")
        source_root = root.joinpath(*Path(DEFAULT_SOURCE).parts)
        index, features, blockers = load_source_bundle(source_root)
        responsibility_binding, coverage_blockers = validate_handoff_responsibility_bindings(matrix, features)
        blockers = sorted(
            [*blockers, *coverage_blockers],
            key=lambda item: (item.get("feature_id", ""), item.get("code", ""), item.get("message", "")),
        )
        contract = compile_contract(index, features, task_id, review_range, blockers, responsibility_binding)
        contract_payload = handoff_pretty_bytes(contract)
        openapi_payload = handoff_pretty_bytes(compile_candidate_openapi(index, features))
        markdown_payload = render_markdown(contract)
        receipt = receipt_document(
            blueprint_sha256=index["blueprint_sha256"],
            task_id=task_id,
            review_range=review_range,
            decision="blocked" if blockers else "changed",
            source_digest=index["source_digest"],
            changed_outputs=[DEFAULT_CONTRACT, DEFAULT_OPENAPI, DEFAULT_MARKDOWN, f"{DEFAULT_RECEIPTS}/{task_id}.yaml"],
            blockers=blockers,
            contract_sha256=digest_bytes(contract_payload),
            markdown_sha256=digest_bytes(markdown_payload),
            candidate_openapi_sha256=digest_bytes(openapi_payload),
            lifecycle_state=lifecycle_handoff_state(contract, blockers),
            affected_stable_ids=list(contract.get("feature_ids", [])),
            responsibility_binding=responsibility_binding,
        )
        outputs = {
            DEFAULT_CONTRACT: contract_payload,
            DEFAULT_OPENAPI: openapi_payload,
            DEFAULT_MARKDOWN: markdown_payload,
            f"{DEFAULT_RECEIPTS}/{task_id}.yaml": handoff_pretty_bytes(receipt),
        }
        current_contract, contract_bytes = _load_optional(root, DEFAULT_CONTRACT)
        _current_openapi, openapi_bytes = _load_optional(root, DEFAULT_OPENAPI)
        _current_markdown_path = root.joinpath(*Path(DEFAULT_MARKDOWN).parts)
        markdown_bytes = _current_markdown_path.read_bytes() if _current_markdown_path.is_file() else None
        if current_contract != contract or contract_bytes != contract_payload:
            raise PomasterError("frontend backend proposal is stale against current source bundle")
        if openapi_bytes != openapi_payload:
            raise PomasterError("candidate OpenAPI is stale against current source bundle")
        if markdown_bytes != markdown_payload:
            raise PomasterError("frontend-to-backend Markdown is stale against current source bundle")
        return contract, outputs, None if not blockers else "; ".join(item["message"] for item in blockers)
    except (DeliveryTruthError, PomasterError, OSError, UnicodeError, ValueError, KeyError) as exc:
        return None, outputs, str(exc)


def _current_backend_response(
    root: Path, contract: dict[str, Any] | None, contract_bytes: bytes | None,
) -> tuple[dict[str, Any] | None, list[tuple[str, bytes | None]], str | None]:
    response, response_bytes = _load_optional(root, BACKEND_RESPONSE_PATH)
    markdown_path = root.joinpath(*Path(BACKEND_RESPONSE_MARKDOWN_PATH).parts)
    markdown_bytes = markdown_path.read_bytes() if markdown_path.is_file() else None
    sources = [(BACKEND_RESPONSE_PATH, response_bytes), (BACKEND_RESPONSE_MARKDOWN_PATH, markdown_bytes)]
    if response is None:
        return None, sources, "backend receiver response is missing"
    if contract is None or contract_bytes is None:
        return None, sources, "current frontend proposal is required before backend receiver approval"
    try:
        normalized = validate_backend_response(response, contract.get("proposal_binding"))
        if normalized != response:
            raise PomasterError("backend receiver response is not canonical")
        if normalized.get("proposal_artifact_sha256") != digest_bytes(contract_bytes):
            raise PomasterError("backend receiver response is stale against frontend proposal bytes")
        if normalized.get("candidate_openapi_sha256") != contract.get("candidate_openapi", {}).get("sha256"):
            raise PomasterError("backend receiver response is stale against candidate OpenAPI")
        if normalized.get("outcome") not in {"confirmed", "baseline", "changed"}:
            raise PomasterError(f"backend receiver outcome is not approval: {normalized.get('outcome')}")
        receipt_root = root.joinpath(*Path(BACKEND_RESPONSE_RECEIPTS_ROOT).parts)
        response_sha = digest_bytes(response_bytes or b"")
        markdown_sha = digest_bytes(markdown_bytes or b"")
        receipt_match = False
        if receipt_root.is_dir():
            for receipt_path in sorted(receipt_root.glob("*.yaml"), key=lambda item: item.name.casefold()):
                receipt, receipt_bytes = _load_optional(root, receipt_path.relative_to(root).as_posix())
                if not receipt:
                    continue
                hashes = receipt.get("compiled_hashes") if isinstance(receipt.get("compiled_hashes"), dict) else {}
                if hashes.get("response_sha256") == response_sha and hashes.get("markdown_sha256") == markdown_sha:
                    sources.append((receipt_path.relative_to(root).as_posix(), receipt_bytes))
                    receipt_match = True
                    break
        if not receipt_match:
            raise PomasterError("backend receiver approval has no current trusted receipt")
        return normalized, sources, None
    except (DeliveryTruthError, PomasterError, OSError, UnicodeError, ValueError, KeyError) as exc:
        return None, sources, str(exc)


def _closeout_projection(
    root: Path, task_id: str, review_range: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, str | None]:
    lifecycle, _lifecycle_bytes = _load_optional(root, LIFECYCLE_PATH)
    if lifecycle is None:
        return None, None, None, "frontend lifecycle is missing"
    try:
        result = lifecycle_closeout(
            lifecycle, task_id, review_range, None, None,
            project_root=root,
            anatomy_receipt_path=None,
            handoff_receipt_path=None,
        )
        return result["lifecycle"], result["domain_receipt"], result["component_receipt"], None
    except (LifecycleError, OSError, UnicodeError, ValueError, KeyError) as exc:
        return None, None, None, str(exc)


def _condition(
    name: str, state: str, reason: str, message: str,
    sources: list[tuple[str, bytes | None]], *, blockers: list[str] | None = None,
    next_actions: list[str] | None = None,
) -> dict[str, Any]:
    bindings = [
        {"path": path, "sha256": digest_bytes(payload)}
        for path, payload in sources if payload is not None
    ]
    return {
        "id": name,
        "state": state,
        "observed_generation_sha256": digest_value({"condition": name, "sources": bindings}),
        "reason_code": reason,
        "message": message,
        "evidence_refs": [f"{item['path']}#sha256={item['sha256']}" for item in bindings],
        "blockers": blockers or [],
        "next_actions": next_actions or [],
    }


def build_current_state(
    root: Path, task_id: str, review_range: str,
    *, overlay: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    overlay = overlay or {}
    baseline, baseline_bytes = _read_overlay_json(root, "outputs/frontend/00_input/blueprint-baseline.yaml", overlay)
    lifecycle, lifecycle_bytes = _read_overlay_json(root, LIFECYCLE_PATH, overlay)
    matrix, matrix_bytes, matrix_error = _current_matrix_projection(root, overlay)
    contract, handoff_outputs, handoff_error = _current_handoff_projection(root, task_id, review_range, matrix)
    contract_bytes = handoff_outputs.get(DEFAULT_CONTRACT) if contract else None
    backend_response, backend_sources, backend_error = _current_backend_response(root, contract, contract_bytes)
    projected_lifecycle, domain_receipt, component_receipt, closeout_error = _closeout_projection(root, task_id, review_range)
    receipt_relative = f"{MAINTENANCE_RECEIPT_ROOT}/{task_id}.maintenance.yaml"
    persisted_receipt, persisted_receipt_bytes = _read_overlay_json(root, receipt_relative, overlay)
    confirmation, confirmation_bytes = _read_overlay_json(root, CONFIRMATION_PATH, overlay)

    conditions: dict[str, dict[str, Any]] = {}
    conditions["business_scope"] = _condition(
        "business_scope", "passed" if baseline else "blocked",
        "BLUEPRINT-CURRENT" if baseline else "BLUEPRINT-MISSING",
        "Business scope has a persisted blueprint baseline." if baseline else "Business scope is missing a blueprint baseline.",
        [("outputs/frontend/00_input/blueprint-baseline.yaml", baseline_bytes)],
        blockers=[] if baseline else ["outputs/frontend/00_input/blueprint-baseline.yaml"],
        next_actions=[] if baseline else ["Provide the BP-owned blueprint baseline first."],
    )
    observed_lifecycle = (
        json.loads(overlay[LIFECYCLE_PATH].decode("utf-8"))
        if LIFECYCLE_PATH in overlay
        else (lifecycle or {})
    )
    tracks = observed_lifecycle.get("tracks", {}) if isinstance(observed_lifecycle, dict) else {}
    implementation = tracks.get("implementation", {}) if isinstance(tracks, dict) else {}
    implementation_state = implementation.get("state")
    frontend_passed = implementation_state == "verified"
    conditions["frontend_development"] = _condition(
        "frontend_development", "passed" if frontend_passed else "pending",
        "FRONTEND-VERIFIED" if frontend_passed else "FRONTEND-NOT-VERIFIED",
        "Frontend implementation is verified." if frontend_passed else f"Frontend implementation is not verified: {implementation_state or 'missing'}.",
        [(LIFECYCLE_PATH, overlay.get(LIFECYCLE_PATH, lifecycle_bytes))],
        blockers=[] if frontend_passed else ["frontend implementation verification"],
        next_actions=[] if frontend_passed else ["Finish implementation and attach code/test/API/runtime evidence."],
    )
    matrix_complete = bool(matrix and matrix.get("coverage", {}).get("state") == "complete" and matrix_error is None)
    conditions["backend_responsibility_coverage"] = _condition(
        "backend_responsibility_coverage", "passed" if matrix_complete else "blocked",
        "RESPONSIBILITY-COMPLETE" if matrix_complete else "RESPONSIBILITY-STALE-OR-INCOMPLETE",
        "Action responsibility coverage is current and complete." if matrix_complete else f"Action responsibility coverage is stale or incomplete: {matrix_error or 'missing'}.",
        [(MATRIX_PATH, matrix_bytes)],
        blockers=[] if matrix_complete else [matrix_error or "action responsibility denominator"],
        next_actions=[] if matrix_complete else ["Run responsibility reconcile and resolve every stable ID."],
    )
    backend_approved = backend_response is not None and backend_error is None
    conditions["backend_approval"] = _condition(
        "backend_approval", "passed" if backend_approved else "pending",
        "BACKEND-APPROVED" if backend_approved else "BACKEND-NOT-APPROVED",
        "Backend/API owner approval is current." if backend_approved else f"Backend/API owner approval is not current: {backend_error or handoff_error or 'missing'}.",
        [(DEFAULT_CONTRACT, contract_bytes), *backend_sources],
        blockers=[] if backend_approved else [backend_error or handoff_error or "backend owner approval"],
        next_actions=[] if backend_approved else ["Ask Backend/API owner to review the current exact proposal."],
    )
    backend_track = tracks.get("backend_contract", {}) if isinstance(tracks, dict) else {}
    integration_passed = backend_track.get("state") == "integration-verified"
    conditions["integration"] = _condition(
        "integration", "passed" if integration_passed else "pending",
        "INTEGRATION-VERIFIED" if integration_passed else "INTEGRATION-NOT-VERIFIED",
        "Integration is verified." if integration_passed else "Integration is not verified.",
        [(LIFECYCLE_PATH, overlay.get(LIFECYCLE_PATH, lifecycle_bytes)), (DEFAULT_CONTRACT, contract_bytes)],
        blockers=[] if integration_passed else ["integration verification"],
        next_actions=[] if integration_passed else ["Complete real provider integration evidence."],
    )
    gates = observed_lifecycle.get("gates", {}) if isinstance(observed_lifecycle, dict) else {}
    release_passed = isinstance(gates.get("P6"), dict) and gates["P6"].get("state") == "passed"
    closeout_receipt_current = bool(
        domain_receipt is not None
        and persisted_receipt == domain_receipt
        and persisted_receipt_bytes == canonical(domain_receipt)
        and projected_lifecycle is not None
        and observed_lifecycle == projected_lifecycle
    )
    docs_passed = bool(
        isinstance(gates.get("P7"), dict)
        and gates["P7"].get("state") == "passed"
        and closeout_receipt_current
    )
    conditions["release"] = _condition(
        "release", "passed" if release_passed else "pending",
        "RELEASE-PASSED" if release_passed else "RELEASE-BLOCKED",
        "Release gate has passed." if release_passed else "Release gate has not passed.",
        [(LIFECYCLE_PATH, overlay.get(LIFECYCLE_PATH, lifecycle_bytes))],
        blockers=[] if release_passed else ["P6 release gate"],
        next_actions=[] if release_passed else ["Complete P6 evidence; proposal-synced cannot promote release."],
    )
    conditions["documentation_closeout"] = _condition(
        "documentation_closeout", "passed" if docs_passed else "pending",
        "DOCUMENTATION-CLOSED" if docs_passed else "DOCUMENTATION-NOT-CLOSED",
        "Documentation closeout is current." if docs_passed else f"Documentation closeout is not current: {closeout_error or 'P7/receipt pending'}.",
        [
            (LIFECYCLE_PATH, overlay.get(LIFECYCLE_PATH, lifecycle_bytes)),
            (receipt_relative, persisted_receipt_bytes),
            (CONFIRMATION_PATH, confirmation_bytes),
        ],
        blockers=[] if docs_passed else [closeout_error or "P7 documentation closeout receipt"],
        next_actions=[] if docs_passed else ["Generate current Anatomy, lane receipts, and current-state."],
    )
    ordered = [conditions[name] for name in CONDITIONS]
    incomplete = [item for item in ordered if item["state"] != "passed"]
    summary = (
        f"本轮未完成：{len(incomplete)} conditions still need current evidence: "
        + ", ".join(item["id"] for item in incomplete)
        if incomplete else "This run is complete: all delivery conditions have current evidence."
    )
    generation = digest_value({
        "task_id": task_id,
        "review_range": review_range,
        "conditions": ordered,
    })
    return {
        "schema_version": 3,
        "document_type": "frontend-current-state",
        "task_id": task_id,
        "review_range": review_range,
        "observed_generation_sha256": generation,
        "delivery_state": "complete" if not incomplete else "blocked",
        "execution_ok": True,
        "summary": summary,
        "missing_count": len(incomplete),
        "conditions": ordered,
        "current_confirmation_id": confirmation.get("confirmation_id") if confirmation else None,
        "current_handoff_source_generation": digest_value({
            path: digest_bytes(payload) for path, payload in sorted(handoff_outputs.items())
        }),
        "current_closeout_basis_sha256": component_receipt.get("closeout_basis_sha256") if component_receipt else None,
        "domain_receipt_id": domain_receipt.get("document_type") if domain_receipt else None,
        "superseded_receipts": [],
    }


def _validate_scope(args: argparse.Namespace) -> None:
    if not TASK_ID_RE.fullmatch(args.task_id):
        raise PomasterError("--task-id must be a stable task identifier")
    if not args.review_range.strip():
        raise PomasterError("--review-range must be non-empty")


def _plan(args: argparse.Namespace) -> tuple[dict[str, bytes], dict[str, Any]]:
    root = args.project_root.resolve()
    payloads: dict[str, bytes] = {}
    index_metadata: dict[str, Any] | None = None
    if args.command == "prepare":
        existing_matrix, _existing_matrix_bytes = _load_optional(root, MATRIX_PATH)
        matrix = reconcile_matrix(root, existing_matrix)
        matrix_payload = pretty_bytes(matrix)
        payloads[MATRIX_PATH] = matrix_payload
        matrix_path = root.joinpath(*Path(MATRIX_PATH).parts)
        if matrix.get("coverage", {}).get("state") == "complete" and matrix_path.is_file() and matrix_path.read_bytes() == matrix_payload:
            confirmation = build_predevelopment_confirmation(root)
            payloads[CONFIRMATION_PATH] = pretty_bytes(confirmation)
            payloads[CONFIRMATION_MARKDOWN_PATH] = render_predevelopment_confirmation(confirmation)
        # Governance factsources (component-selection / architecture / state /
        # vendor / migration) derive + scaffold from the blueprint baseline + any
        # upstream 10_planned facts. Blueprint-bound: returns {} (no payloads) when
        # no baseline is present, so prepare simply skips them on a fresh project.
        for rel_path, document in compile_governance_factsources(root).items():
            payloads[rel_path] = canonical(document)
        # Prototype extraction scaffolds (UX layers scope+structure+skeleton /
        # surface). Conditional twice over: returns {} without a blueprint
        # baseline, and again unless design_baseline.baseline_source is
        # prototype-derived. Existing files are never overwritten, so a completed
        # human extraction survives re-running prepare.
        for rel_path, document in scaffold_prototype_extraction(root).items():
            target = root.joinpath(*Path(rel_path).parts)
            if not target.is_file():
                payloads[rel_path] = canonical(document)
        # Page-level spec scaffolds (PAGE_SPEC_READY). Opt-in: returns {} without
        # a blueprint baseline. The registry is merge-preserving (never overwrites
        # a human-edited file); MD views are always regenerated (compiled view).
        page_spec_result = scaffold_page_spec(root)
        if page_spec_result:
            for rel_path, document in page_spec_result.get("registry", {}).items():
                target = root.joinpath(*Path(rel_path).parts)
                if not target.is_file():
                    payloads[rel_path] = canonical(document)
            for rel_path, md_bytes in page_spec_result.get("md", {}).items():
                payloads[rel_path] = md_bytes
    elif args.command in {"maintain", "closeout"}:
        try:
            verify_current_p2_authorization(root, args.task_id)
        except DeliveryTruthError as exc:
            raise PomasterError(f"current P2 authorization is required: {exc}") from exc
        if args.command == "closeout":
            projected_lifecycle, domain_receipt, _component_receipt, closeout_error = _closeout_projection(
                root, args.task_id, args.review_range
            )
            if projected_lifecycle is None or domain_receipt is None:
                raise PomasterError(f"frontend lifecycle closeout projection failed: {closeout_error}")
            payloads[LIFECYCLE_PATH] = canonical(projected_lifecycle)
            payloads[f"{MAINTENANCE_RECEIPT_ROOT}/{args.task_id}.maintenance.yaml"] = canonical(domain_receipt)
    current_state = build_current_state(root, args.task_id, args.review_range, overlay=payloads)
    payloads[STATE_PATH] = canonical(current_state)

    if getattr(args, "compile_indexes", False):
        try:
            compiler = IndexCompiler(root, task_id=args.task_id)
            index_payloads = compiler.compile_all()
            payloads.update(index_payloads)
            index_metadata = {
                "task_id": compiler.task_id,
                "missing_sources": compiler.catalog.missing_sources,
                "source_errors": compiler.catalog.source_errors,
            }
        except CompileIndexError as exc:
            raise PomasterError(f"index compilation failed: {exc}") from exc

    source_generation = digest_value({
        "task_id": args.task_id,
        "review_range": args.review_range,
        "outputs": [{"path": path, "sha256": digest_bytes(payload)} for path, payload in sorted(payloads.items())],
    })
    metadata: dict[str, Any] = {"current_state": current_state, "source_generation_sha256": source_generation}
    if index_metadata is not None:
        metadata["index_compilation"] = index_metadata
    return payloads, metadata


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    parser.add_argument(
        "--lane",
        choices=("frontend", "backend", "architect", "designer", "documenter"),
        default="frontend",
        help="Lifecycle lane; frontend remains the backward-compatible default",
    )
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument(
        "--compile-indexes",
        action="store_true",
        help="Also compile outputs/INDEX*.md and TASK-CONTEXT-MANIFEST.yaml",
    )
    parser.add_argument("--repository-revision", help="Exact repository revision bound into closeout evidence.")
    parser.add_argument(
        "--quality-report",
        type=Path,
        help="Project-local quality-architecture-gate report-data.json under outputs/skill-invocations.",
    )
    parser.add_argument(
        "--spec-replay-report",
        type=Path,
        help="Project-local finalized replay-against-spec report-data.json under outputs/skill-invocations.",
    )
    parser.add_argument(
        "--waive-closeout-check",
        action="append",
        default=[],
        choices=sorted(WAIVABLE_CLOSEOUT_CHECKS),
        help="Explicit typed waiver for a currently waivable closeout check.",
    )
    parser.add_argument("--waiver-owner")
    parser.add_argument("--waiver-reason")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "maintain", "closeout", "status", "recover", "semantic-completeness"):
        sub.add_parser(name)
    check_parser = sub.add_parser("check")
    check_parser.add_argument(
        "--select",
        action="extend",
        nargs="+",
        default=[],
        metavar="CHECK_ID",
        help="Explicit check IDs to execute; recommendations never select checks",
    )
    check_parser.add_argument(
        "--allow-local-write",
        action="store_true",
        help="Allow selected local_workspace_effect checks to create caches or build artifacts",
    )
    check_parser.add_argument(
        "--output",
        type=Path,
        help="Optional project-local path for one unified JSON receipt",
    )
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        if args.command == "check":
            try:
                result = code_check.run_code_check(
                    root,
                    args.task_id,
                    args.review_range,
                    selected_ids=args.select,
                    confirm=args.confirm,
                    allow_local_write=args.allow_local_write,
                    output=args.output,
                )
            except ValueError as exc:
                print(json.dumps({
                    "ok": False,
                    "execution_ok": False,
                    "phase": "plan",
                    "decision": "invalid_selection",
                    "errors": [str(exc)],
                }, ensure_ascii=False, indent=2, sort_keys=True))
                return 2
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return int(result["exit_code"])
        if args.lane in {"architect", "designer", "documenter"}:
            if args.command != "status":
                raise PomasterError(
                    f"lane {args.lane} only supports status; {args.command} is not allowed"
                )
            component_id = f"what-{args.lane}-should-do"
            print(json.dumps({
                "ok": True,
                "dry_run": True,
                "lane": args.lane,
                "component_id": component_id,
                "load_state": "loaded",
                "decision": "no_relevant_impact",
                "active_roots": [],
                "blockers": [],
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "semantic-completeness":
            _validate_scope(args)
            result = evaluate_semantic_completeness(
                root,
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
        if args.lane == "backend":
            result = execute_backend_command(
                root,
                args.command,
                args.task_id,
                args.review_range,
                confirm=args.confirm,
                repository_revision=args.repository_revision,
                quality_report=args.quality_report,
                spec_replay_report=args.spec_replay_report,
                waived_checks=args.waive_closeout_check,
                waiver_owner=args.waiver_owner,
                waiver_reason=args.waiver_reason,
            )
            result["valid_command_example"] = (
                f"python scripts/pomaster.py --project-root . --lane backend "
                f"--task-id {args.task_id} --review-range {args.review_range} "
                f"{'--confirm ' if args.confirm else ''}{args.command}"
            )
            print(
                json.dumps(
                    result,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0 if result.get("ok") else 1
        if args.command == "recover":
            journals = [path.relative_to(root).as_posix() for path in active_journals(root)]
            result = recover(root) if args.confirm else {
                "recovered": False, "decision": "recovery_preview", "journals": journals,
            }
            print(json.dumps({"ok": True, "dry_run": not args.confirm, **result}, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        _validate_scope(args)
        if args.command == "status":
            current = build_current_state(root, args.task_id, args.review_range)
            persisted, persisted_bytes = _load_optional(root, STATE_PATH)
            response = {
                "ok": True,
                "dry_run": True,
                "decision": "current" if persisted == current and persisted_bytes == canonical(current) else "stale",
                "current_state": current,
                "active_journals": [path.relative_to(root).as_posix() for path in active_journals(root)],
            }
            if args.compile_indexes:
                try:
                    compiler = IndexCompiler(root, task_id=args.task_id)
                    index_payloads = compiler.compile_all()
                    response["index_compilation"] = {
                        "task_id": compiler.task_id,
                        "outputs": [
                            {"path": path, "sha256": digest_bytes(payload)}
                            for path, payload in sorted(index_payloads.items())
                        ],
                        "missing_sources": compiler.catalog.missing_sources,
                        "source_errors": compiler.catalog.source_errors,
                    }
                except CompileIndexError as exc:
                    response["index_compilation"] = {"error": str(exc)}
            print(json.dumps(response, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        payloads, metadata = _plan(args)
        semantic_result: dict[str, Any] = {
            "ok": False,
            "status": "not_evaluated",
            "reason": "semantic completeness is evaluated only by closeout or the explicit semantic-completeness command",
        }
        if args.command == "closeout":
            if args.waive_closeout_check and (
                not args.waiver_owner
                or not args.waiver_owner.strip()
                or not args.waiver_reason
                or not args.waiver_reason.strip()
            ):
                raise PomasterError("typed closeout waiver requires --waiver-owner and --waiver-reason")
            semantic_result = evaluate_semantic_completeness(
                root,
                args.task_id,
                args.review_range,
                frontend_state=metadata["current_state"],
                repository_revision=args.repository_revision,
                quality_report=args.quality_report,
                spec_replay_report=args.spec_replay_report,
                waived_checks=args.waive_closeout_check,
                waiver_owner=args.waiver_owner,
                waiver_reason=args.waiver_reason,
            )
            closeout_receipt = semantic_result["closeout_receipt"]
            closeout_receipt_path = closeout_receipt["receipt_path"]
            payloads[closeout_receipt_path] = canonical(closeout_receipt)
            metadata["source_generation_sha256"] = digest_value({
                "task_id": args.task_id,
                "review_range": args.review_range,
                "outputs": [
                    {"path": path, "sha256": digest_bytes(payload)}
                    for path, payload in sorted(payloads.items())
                ],
            })
            if args.confirm and not semantic_result["ok"]:
                raise PomasterError(
                    "semantic completeness blocked closeout: " + "; ".join(semantic_result["blockers"])
                )
        changed = [
            path for path, payload in sorted(payloads.items())
            if not root.joinpath(*Path(path).parts).is_file()
            or root.joinpath(*Path(path).parts).read_bytes() != payload
        ]
        transaction = (
            commit(
                root, task_id=args.task_id, review_range=args.review_range,
                payloads=payloads,
                source_generation_sha256=metadata["source_generation_sha256"],
            )
            if args.confirm else {
                "committed": False,
                "decision": "already_current" if not changed else "changed",
                "changed_outputs": changed,
            }
        )
        print(json.dumps({
            "ok": True,
            "dry_run": not args.confirm,
            "execution_ok": True,
            "committed": transaction["committed"],
            "delivery_state": metadata["current_state"]["delivery_state"],
            "valid_command_example": (
                f"python pomaster/scripts/pomaster.py --project-root . --task-id {args.task_id} "
                f"--review-range {args.review_range} --confirm {args.command}"
            ),
            "semantic_completeness": semantic_result,
            **transaction,
            **metadata,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (
        PomasterError,
        BackendLifecycleError,
        TransactionError,
        DeliveryTruthError,
        CompileIndexError,
        OSError,
        UnicodeError,
        ValueError,
        KeyError,
    ) as exc:
        print(json.dumps({
            "ok": False,
            "dry_run": not args.confirm,
            "execution_ok": False,
            "committed": False,
            "delivery_state": "unknown",
            "errors": [str(exc)],
            "valid_command_example": (
                "python pomaster/scripts/pomaster.py --project-root . --task-id TASK-ID "
                "--review-range BASE..HEAD --confirm prepare"
            ),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
