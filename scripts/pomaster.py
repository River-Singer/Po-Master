#!/usr/bin/env python3
"""Unified dry-run-first PoMaster lifecycle and transparent code-check entrypoint."""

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
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BACKEND_SCRIPTS = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"
BP_SCRIPTS = PACKAGE_ROOT / "components/what-bp-should-do/original/scripts"
sys.path.insert(0, str(FRONTEND_SCRIPTS))
sys.path.insert(0, str(BP_SCRIPTS))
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
    p2_authorization_verdict,
    p2_verdict_allows,
    pretty_bytes,
    reconcile_matrix,
    render_predevelopment_confirmation,
    validate_matrix_document,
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
from compile_frontend_application_surface import (  # noqa: E402
    ApplicationSurfaceError,
    compile_application_surface,
)
from scan_frontend_implementation import (  # noqa: E402
    SIDECAR_NAMES as FRONTEND_SIDECAR_NAMES,
    ScanError as FrontendScanError,
    load_object as load_frontend_object,
    load_sidecars as load_frontend_sidecars,
    compute_sidecar_digest,
    scan_repository as scan_frontend_repository,
)
from reconcile_frontend_verification import (  # noqa: E402
    ReconcileError as FrontendReconcileError,
    reconcile as reconcile_frontend_verification,
    snapshot_derivation_mismatches as frontend_snapshot_mismatches,
)
from scan_ui_content_truth import (  # noqa: E402
    OUTPUT_PATH as CONTENT_TRUTH_PATH,
    _evidence_projection as content_evidence_projection,
    build_document as build_content_truth_document,
)
from compile_frontend_anatomy import (  # noqa: E402
    RECEIPT_ROOT as FRONTEND_ANATOMY_RECEIPT_ROOT,
    AnatomyV3Error,
    build_candidate_from_overlay as build_frontend_anatomy_from_overlay,
    plan_anatomy_apply,
    receipt_document as frontend_anatomy_receipt_document,
)
from frontend_backend_contract import validate_backend_response  # noqa: E402
from manage_frontend_lifecycle import (  # noqa: E402
    LifecycleError,
    closeout as lifecycle_closeout,
    reconcile as lifecycle_reconcile,
)
from legal_advance import (  # noqa: E402
    DEFAULT_FINGERPRINT_VERSIONS,
    FIXED_MINIMAL_RULES,
    PROFILES as LEGAL_ADVANCE_PROFILES,
    REJUDGE_GATES,
    anchor_of,
    build_advance,
    build_rejudge,
    check_fingerprint_versions,
    is_default_actor,
    judge_boundary,
    judge_change,
    semantic_fingerprint,
    strip_paths,
)
from content_rejudge import RULES_VERSION as CONTENT_RULES_VERSION  # noqa: E402
from frontend_gate_registry import (  # noqa: E402
    adopted_opt_in_layers,
    advance_rejudge as frontend_advance_rejudge,
    planned_documents_with_overlay,
)
from pomaster_transaction import (  # noqa: E402
    JOURNAL_ROOT,
    STATE_PATH,
    MaintenanceError,
    TransactionError,
    active_journals,
    build_maintenance_event,
    canonical,
    classify_maintenance_admission,
    commit,
    detect_orphan_events,
    ensure_immutable_event,
    event_id,
    orphan_events_error,
    recover,
    sha256,
    verify_event_chain,
)
from aggregate_maintenance_receipts import (  # noqa: E402
    FIXED_COMPONENT_IDS,
    aggregate as aggregate_maintenance_receipts,
)
from maintain_decision import (  # noqa: E402
    DECISION_DOCUMENT_TYPE,
    DECISION_PHASE,
    DECISION_PROJECTION_PATH,
    DecisionLaneError,
    build_decision_projection,
    decision_section_for_event,
    plan_maintenance_decision,
    verify_decision_projection,
    write_decision_projection,
)
from arch_challenge import (  # noqa: E402
    CHALLENGE_CATEGORIES,
    ChallengeError,
    LANES as CHALLENGE_LANES,
    build_challenge_section,
    collect_chain_events,
    validate_evidence,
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
    evaluate_backend_gates,
    execute_backend_command,
    plan_backend_command,
)
from bp_contract import (  # noqa: E402
    BLUEPRINT_OUTPUT as BP_BLUEPRINT_OUTPUT,
    MANUAL_OUTPUT as BP_MANUAL_OUTPUT,
    ContractError as BpContractError,
    build_publish_outputs as build_bp_publish_outputs,
    candidate_changed_sources as bp_candidate_changed_sources,
    plan_bp_maintenance,
)


TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
PRODUCT_SOURCE_SUFFIXES = frozenset({
    ".c", ".cc", ".cpp", ".cs", ".css", ".go", ".graphql", ".h", ".hpp",
    ".html", ".java", ".js", ".jsx", ".kt", ".kts", ".less", ".php",
    ".proto", ".prisma", ".ps1", ".py", ".rb", ".rs", ".scss", ".sh",
    ".sql", ".svelte", ".ts", ".tsx", ".vue",
})
PRODUCT_SOURCE_ROOTS = frozenset({
    "api", "app", "apps", "backend", "client", "components", "database", "db",
    "frontend", "migrations", "packages", "pages", "routes", "server", "services",
    "src", "test", "tests", "ui", "web",
})
PRODUCT_SOURCE_FILENAMES = frozenset({
    "package.json", "pyproject.toml", "requirements.txt", "tsconfig.json",
})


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
THREE_WAY_REPORT_PATH = "outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml"
FRONTEND_EVENT_ROOT = "outputs/frontend/20_verified/maintenance-events"
FRONTEND_ANATOMY_PATH = ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
ROOT_EVENT_ROOT = "outputs/audit/maintenance-events"
ROOT_MAINTENANCE_STATE = "outputs/audit/maintenance-current-state.yaml"
FRONTEND_SUBJECT_ID = "frontend-delivery-current-state"
# P2-2 (PM-MNT-03): fingerprint versions new frontend events write.  facts v2
# strips provenance by path (frontend-facts profile) and moves live code-file
# bindings from the facts layer to evidence-only.  v1 stays the permanent
# legacy branch used to verify chains whose events declare no versions.
FRONTEND_FINGERPRINT_VERSIONS: dict[str, int] = {"authority": 1, "facts": 2, "artifact": 1}
FRONTEND_FACTS_PATHS = (
    "outputs/frontend/20_verified/00_verification-snapshot.yaml",
    "outputs/frontend/20_verified/01_code-anatomy.yaml",
    "outputs/frontend/20_verified/02_runtime-build-map.yaml",
    "outputs/frontend/20_verified/03_api-integration-map.yaml",
    "outputs/frontend/20_verified/04_test-acceptance-map.yaml",
    "outputs/frontend/20_verified/05_traceability-impact-graph.yaml",
    "outputs/frontend/20_verified/06_drift-register.yaml",
    "outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
)
FRONTEND_FACT_FIELDS: dict[str, tuple[str, ...]] = {
    "00_verification-snapshot.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "evidence_state", "counts",
        "verified_module_ids", "module_results",
    ),
    "01_code-anatomy.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "modules", "coordinates", "routes",
    ),
    "02_runtime-build-map.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "entries",
    ),
    "03_api-integration-map.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "operations",
    ),
    "04_test-acceptance-map.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "acceptances",
    ),
    "05_traceability-impact-graph.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "nodes", "edges",
    ),
    "06_drift-register.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "repository_tree_digest", "items", "retirements",
    ),
    "07_ui-content-truth-map.yaml": (
        "schema_version", "document_type", "blueprint_sha256",
        "extractor_profile", "coverage", "items", "blockers", "evidence_state",
    ),
}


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
    *,
    allow_stale: bool = False,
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
        if not allow_stale and (current_contract != contract or contract_bytes != contract_payload):
            raise PomasterError("frontend backend proposal is stale against current source bundle")
        if not allow_stale and openapi_bytes != openapi_payload:
            raise PomasterError("candidate OpenAPI is stale against current source bundle")
        if not allow_stale and markdown_bytes != markdown_payload:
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
        # P2-8: approval follows the semantic proposal_binding validated above;
        # proposal bytes that changed only through a task-rollover recompile are
        # a hint (proposal_artifact_changed), not a stale approval.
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


def _session_gap_reminders(root: Path) -> list[str]:
    """session 差距清单 reminder（复盘 §二.6，warning MVP，裁定 D5：非阻断）。

    session 收尾「禁止无证据总结」：maintain/closeout 完成时若
    THREE-WAY-RECONCILIATION.yaml 缺失，或早于最近一次维护收据（维护事件之后
    未重新生成），提醒产出/刷新差距清单再离开。只进输出 JSON 的
    ``session_gap_reminders`` 字段，不影响 ok/exit code。
    """
    resolved = root.resolve()
    report = resolved.joinpath(*Path(THREE_WAY_REPORT_PATH).parts)
    reminders: list[str] = []
    try:
        report_mtime = report.stat().st_mtime
    except OSError:
        reminders.append(
            "session 差距清单缺失：尚未生成 THREE-WAY-RECONCILIATION.yaml。"
            "收尾前运行 reconcile_three_way.py --confirm 产出 Planned/Implemented/Verified 对账，"
            "禁止在无证据的情况下总结「已全部完成」"
        )
        return reminders
    receipts_dir = resolved.joinpath(*Path(MAINTENANCE_RECEIPT_ROOT).parts)
    newest_receipt_mtime: float | None = None
    if receipts_dir.is_dir():
        for path in receipts_dir.rglob("*.yaml"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if newest_receipt_mtime is None or mtime > newest_receipt_mtime:
                newest_receipt_mtime = mtime
    if newest_receipt_mtime is not None and report_mtime < newest_receipt_mtime:
        reminders.append(
            "session 差距清单过期：THREE-WAY-RECONCILIATION.yaml 落后于最近的维护收据。"
            "收尾前重新运行 reconcile_three_way.py --confirm 刷新对账"
        )
    return reminders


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


def _payload_binding(
    root: Path,
    relative: str,
    overlay: dict[str, bytes],
) -> dict[str, str] | None:
    payload = overlay.get(relative)
    path = root.joinpath(*Path(relative).parts)
    if payload is None and path.is_file():
        payload = path.read_bytes()
    if payload is None:
        return None
    return {"path": relative, "sha256": digest_bytes(payload)}


def _layer_digest(bindings: list[dict[str, str]]) -> str:
    # read_sha256/projection describe the evidence transport.  A layer hash is
    # deliberately only the stable semantic path -> digest mapping.
    projected = [
        {"path": item["path"], "sha256": item["sha256"]}
        for item in bindings
    ]
    return digest_value(sorted(projected, key=lambda item: item["path"]))


FRONTEND_ARTIFACT_PROVENANCE_KEYS = frozenset({
    "task_id",
    "review_range",
    "repository_revision",
    "verified_at",
})


def _without_artifact_provenance(value: Any) -> Any:
    # Legal-advance contract: the frontend-artifact v1 profile strips exactly
    # FRONTEND_ARTIFACT_PROVENANCE_KEYS at any depth (equivalence-tested).
    return strip_paths(value, LEGAL_ADVANCE_PROFILES["frontend-artifact"][1])


def _semantic_frontend_artifact_binding(
    root: Path,
    relative: str,
    overlay: dict[str, bytes],
) -> dict[str, str] | None:
    raw = overlay.get(relative)
    path = root.joinpath(*Path(relative).parts)
    if raw is None and path.is_file():
        raw = path.read_bytes()
    if raw is None:
        return None
    if relative.endswith((".yaml", ".json")):
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend deterministic artifact is unreadable",
                hash_type=None,
                conflict_object=relative,
                expected="UTF-8 JSON-compatible deterministic artifact bytes",
                actual=str(exc),
                retryable=False,
                recovery_action="recompile the deterministic Frontend artifact",
            ) from exc
        semantic_sha = digest_value(_without_artifact_provenance(value))
    else:
        try:
            text_value = raw.decode("utf-8")
        except UnicodeError as exc:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend deterministic Markdown artifact is not UTF-8",
                hash_type=None,
                conflict_object=relative,
                expected="UTF-8 decodable deterministic Markdown artifact bytes",
                actual=str(exc),
                retryable=False,
                recovery_action="recompile the deterministic Frontend artifact",
            ) from exc
        text_value = re.sub(
            r"<!-- (?:(?:Sources|Body)-SHA256|Source-Digest): [0-9a-f]{64} -->\r?\n?",
            "",
            text_value,
        )
        provenance_values: dict[str, str] = {}
        for source_relative in (
            "outputs/frontend/20_verified/00_verification-snapshot.yaml",
            DEFAULT_CONTRACT,
        ):
            document, _payload = _read_overlay_json(root, source_relative, overlay)
            if not isinstance(document, dict):
                continue
            for key in FRONTEND_ARTIFACT_PROVENANCE_KEYS:
                candidate = document.get(key)
                if isinstance(candidate, str) and candidate:
                    provenance_values[candidate] = key
        for candidate in sorted(provenance_values, key=len, reverse=True):
            text_value = text_value.replace(candidate, f"<{provenance_values[candidate]}>")
        semantic_sha = digest_bytes(text_value.encode("utf-8"))
    return {
        "path": relative,
        "sha256": semantic_sha,
        "read_sha256": digest_bytes(raw),
        "projection": "frontend-artifact-without-event-provenance-v1",
    }


def _semantic_frontend_fact_binding(
    root: Path,
    relative: str,
    overlay: dict[str, bytes],
    *,
    version: int = 1,
) -> dict[str, str] | None:
    payload = overlay.get(relative)
    path = root.joinpath(*Path(relative).parts)
    if payload is None and path.is_file():
        payload = path.read_bytes()
    if payload is None:
        return None
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verified fact is not canonical JSON-compatible YAML",
            hash_type=None,
            conflict_object=relative,
            expected="UTF-8 canonical JSON-compatible verified fact bytes",
            actual=str(exc),
            retryable=False,
            recovery_action="regenerate and reconcile the verified frontend sidecars",
        ) from exc
    if not isinstance(document, dict):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verified fact root must be an object",
            hash_type=None,
            conflict_object=relative,
            expected="object",
            actual=type(document).__name__,
            retryable=False,
            recovery_action="regenerate and reconcile the verified frontend sidecars",
        )
    fields = FRONTEND_FACT_FIELDS[Path(relative).name]
    projection = {field: document[field] for field in fields if field in document}
    return {
        "path": relative,
        # v1: digest of the field projection (legacy, unchanged); v2: the same
        # projection with provenance stripped by path (legal_advance profile).
        "sha256": semantic_fingerprint("frontend-facts", projection, version=version),
        "read_sha256": digest_bytes(payload),
        "projection": f"frontend-verified-facts-v{version}",
    }


def _validate_frontend_fact_documents(
    root: Path,
    overlay: dict[str, bytes],
    facts_paths: tuple[str, ...],
    *,
    require_content_truth: bool = True,
) -> None:
    documents: dict[str, dict[str, Any]] = {}
    for relative in facts_paths:
        document, payload = _read_overlay_json(root, relative, overlay)
        if document is not None and payload is not None:
            documents[Path(relative).name] = document
    if not documents:
        return
    required = {"00_verification-snapshot.yaml", *FRONTEND_SIDECAR_NAMES}
    if require_content_truth:
        required.add("07_ui-content-truth-map.yaml")
    missing = sorted(required - set(documents))
    if missing:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verified sidecar set is incomplete",
            hash_type=None,
            conflict_object="outputs/frontend/20_verified",
            expected=", ".join(sorted(required)),
            actual=", ".join(missing),
            retryable=False,
            recovery_action="run the complete scan and reconciliation flow before maintenance",
        )
    snapshot = documents["00_verification-snapshot.yaml"]
    sidecars = {name: documents[name] for name in FRONTEND_SIDECAR_NAMES}
    actual_source_digest = compute_sidecar_digest(sidecars)
    if (
        snapshot.get("evidence_state") != "verified"
        or snapshot.get("source_digest") != actual_source_digest
    ):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verification snapshot is not verified against the exact sidecar bytes",
            hash_type="facts_sha256",
            conflict_object="outputs/frontend/20_verified/00_verification-snapshot.yaml",
            expected=actual_source_digest,
            actual=str(snapshot.get("source_digest")),
            retryable=False,
            recovery_action="reconcile the current scan with explicit verification evidence",
        )
    # P3-6 (PM-OUT-05): the snapshot is not covered by source_digest; its derived
    # values (counts, verified modules, module results, identity) are recomputed.
    mismatches = frontend_snapshot_mismatches(snapshot, sidecars)
    if mismatches:
        field, expected, actual = mismatches[0]
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verification snapshot derived fields differ from its sidecars",
            hash_type="facts_sha256",
            conflict_object=f"outputs/frontend/20_verified/00_verification-snapshot.yaml#{field}",
            expected=json.dumps(expected, ensure_ascii=False, sort_keys=True),
            actual=json.dumps(actual, ensure_ascii=False, sort_keys=True),
            retryable=False,
            recovery_action="regenerate the snapshot with scan + reconcile instead of editing it",
            reason_code="TAMPER_SUSPECTED",
            details={"fields": [item[0] for item in mismatches][:50]},
            recovery_commands=[
                "git checkout -- outputs/frontend/20_verified/00_verification-snapshot.yaml",
            ],
        )

    stack: list[Any] = list(sidecars.values())
    while stack:
        value = stack.pop()
        if isinstance(value, list):
            stack.extend(value)
            continue
        if not isinstance(value, dict):
            continue
        if value.get("evidence_state") == "missing":
            # P2-3: a missing record is history, never a live file binding
            # (older sidecars may still carry its stale file_sha256).
            continue
        stack.extend(value.values())
        relative = value.get("file_path")
        expected = value.get("file_sha256")
        if not isinstance(relative, str) or not isinstance(expected, str):
            continue
        try:
            source = root.joinpath(*Path(relative).parts)
            source.resolve(strict=False).relative_to(root.resolve())
        except (OSError, ValueError) as exc:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend verified file binding escapes the project root",
                hash_type=None,
                conflict_object=relative,
                expected=expected,
                actual=None,
                retryable=False,
                recovery_action="regenerate verified sidecars from project-local sources",
            ) from exc
        actual = digest_bytes(source.read_bytes()) if source.is_file() else None
        if actual != expected:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend verified file binding is stale",
                hash_type="facts_sha256",
                conflict_object=relative,
                expected=expected,
                actual=actual,
                retryable=False,
                recovery_action="rerun scan and reconcile before maintenance",
            )
    content_truth = documents.get("07_ui-content-truth-map.yaml")
    if content_truth is not None and (
        content_truth.get("evidence_state") != "verified"
        or content_truth.get("coverage", {}).get("coverage_state") != "complete"
        or content_truth.get("blockers")
    ):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend UI content truth evidence is incomplete",
            hash_type=None,
            conflict_object="outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
            expected="evidence_state=verified; coverage_state=complete; blockers=0",
            actual=(
                f"evidence_state={content_truth.get('evidence_state')}; "
                f"coverage_state={content_truth.get('coverage', {}).get('coverage_state')}; "
                f"blockers={len(content_truth.get('blockers') or [])}"
            ),
            retryable=False,
            recovery_action="run UI content truth discovery and evidence reconciliation",
        )


def _frontend_implementation_origin(
    root: Path,
    overlay: dict[str, bytes],
    *,
    allow_takeover: bool,
) -> tuple[str | None, list[dict[str, str]]]:
    """Map the shared P2 verdict onto maintenance admission (PM-GATE-01).

    The write hook and maintain call the same ``p2_authorization_verdict``;
    only the policy differs (maintain also accepts an expired authorization,
    because maintenance documents what was implemented under it).
    """

    def _overlay_bytes(relative: str) -> bytes | None:
        if relative in overlay:
            return overlay[relative]
        path = root / relative
        return path.read_bytes() if path.is_file() else None

    verdict = p2_authorization_verdict(root, read_bytes=_overlay_bytes)
    state = verdict["state"]
    origin_task = verdict["task_id"]
    receipt_ref = verdict["receipt_ref"]
    if p2_verdict_allows(verdict, "maintain"):
        return origin_task, [{"path": receipt_ref, "sha256": verdict["receipt_sha256"]}]
    details = {"p2_verdict": {key: verdict[key] for key in ("state", "reason_code", "task_id", "receipt_ref")}}
    if state == "NOT_AUTHORIZED":
        if allow_takeover:
            return origin_task, []
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "frontend implementation origin is missing or untrusted",
            hash_type=None,
            conflict_object=LIFECYCLE_PATH,
            expected="authorized implementation origin",
            actual=verdict["reason"],
            retryable=False,
            recovery_action="run takeover as a separate dry-run-first action with actor and reason",
            reason_code=verdict["reason_code"],
            details=details,
            recovery_commands=verdict["recovery"],
        )
    if state == "RECEIPT_UNBOUND" and verdict["reason_code"] == "P2_RECEIPT_OUTSIDE_ROOT":
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "frontend implementation origin receipt path is outside the authority root",
            hash_type=None,
            conflict_object=receipt_ref,
            expected="outputs/frontend/10_planned/authorizations/<task>.p2.yaml",
            actual=receipt_ref,
            retryable=False,
            recovery_action="restore the exact origin receipt or run explicit takeover",
            reason_code=verdict["reason_code"],
            details=details,
        )
    if state == "RECEIPT_UNBOUND":
        if allow_takeover:
            return origin_task, []
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "frontend implementation origin receipt is missing, edited, or unbound",
            hash_type="authority_sha256",
            conflict_object=receipt_ref,
            expected=None,
            actual=verdict["receipt_sha256"],
            retryable=False,
            recovery_action="restore the exact immutable origin receipt or run explicit takeover",
            reason_code=verdict["reason_code"],
            details=details,
            recovery_commands=verdict["recovery"],
        )
    raise MaintenanceError(
        "MAINTAIN_REBIND_REQUIRED",
        "frontend implementation authority inputs changed after P2 authorization",
        hash_type=None,
        conflict_object=receipt_ref,
        expected=verdict["receipt_sha256"],
        actual=verdict["reason"],
        retryable=False,
        recovery_action=(
            "rebuild confirmation/matrix authority, authorize the intended implementation task, "
            "then run explicit rebind"
        ),
        reason_code=verdict["reason_code"],
        details=details,
        recovery_commands=verdict["recovery"],
    )


def _frontend_live_code_bindings(root: Path, overlay: dict[str, bytes]) -> list[dict[str, str]]:
    """Current bytes of project source files named by lifecycle verification evidence."""
    lifecycle, _lifecycle_payload = _read_overlay_json(root, LIFECYCLE_PATH, overlay)
    reconciliation = (
        lifecycle.get("verification_reconciliation")
        if isinstance(lifecycle, dict)
        else None
    )
    bindings: list[dict[str, str]] = []
    modules = reconciliation.get("modules", []) if isinstance(reconciliation, dict) else []
    for module in modules if isinstance(modules, list) else []:
        evidence_map = module.get("evidence") if isinstance(module, dict) else None
        if not isinstance(evidence_map, dict):
            continue
        for values in evidence_map.values():
            if not isinstance(values, list):
                continue
            for raw in values:
                candidate = str(raw).split("#", 1)[0]
                if not candidate or candidate.startswith(("test:", "runtime:", "command:", "browser:")):
                    continue
                path = root.joinpath(*Path(candidate).parts)
                try:
                    path.resolve(strict=False).relative_to(root.resolve())
                except (OSError, ValueError):
                    continue
                if path.is_file() and not candidate.startswith(("outputs/", ".trellis/")):
                    bindings.append({"path": candidate, "sha256": digest_bytes(path.read_bytes())})
    return bindings


def _frontend_facts_layer(
    root: Path,
    overlay: dict[str, bytes],
    *,
    version: int,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return (facts bindings, evidence-only bindings) for a fingerprint version.

    v1 is the legacy definition: semantic 00-07 bindings plus the live bytes of
    every source file named by lifecycle evidence.  v2 keeps live code files
    out of the facts layer (they stay in evidence/read-set), so a HEAD move or
    an unrelated file touch is not a facts change by itself.
    """
    facts = [
        binding
        for relative in FRONTEND_FACTS_PATHS
        if (
            binding := _semantic_frontend_fact_binding(root, relative, overlay, version=version)
        ) is not None
    ]
    live = _frontend_live_code_bindings(root, overlay)
    if version == 1:
        return facts + live, []
    return facts, live


def _frontend_disk_facts(root: Path, version: int) -> str | None:
    """Facts digest of the sidecars currently on disk (no overlay, no live-binding checks)."""
    facts, _evidence_only = _frontend_facts_layer(root, {}, version=version)
    return _layer_digest(facts) if facts else None


def _frontend_hash_bundle(
    root: Path,
    overlay: dict[str, bytes],
    *,
    allow_takeover: bool = False,
    require_complete: bool = True,
    facts_version: int | None = None,
) -> tuple[dict[str, str | None], list[dict[str, str]], str | None]:
    origin_task, origin_bindings = _frontend_implementation_origin(
        root, overlay, allow_takeover=allow_takeover
    )
    authority_paths = (
        "outputs/frontend/00_input/blueprint-baseline.yaml",
        MATRIX_PATH,
        CONFIRMATION_PATH,
    )
    facts_paths = FRONTEND_FACTS_PATHS
    if facts_version is None:
        facts_version = FRONTEND_FINGERPRINT_VERSIONS["facts"]
    artifact_paths = (
        ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
        DEFAULT_CONTRACT,
        DEFAULT_OPENAPI,
        DEFAULT_MARKDOWN,
    )
    _validate_frontend_fact_documents(
        root,
        overlay,
        facts_paths,
        require_content_truth=require_complete,
    )
    authority = [
        binding
        for relative in authority_paths
        if (binding := _payload_binding(root, relative, overlay)) is not None
    ] + origin_bindings
    facts, evidence_only = _frontend_facts_layer(root, overlay, version=facts_version)
    semantic_fact_count = sum(1 for item in facts if item["path"] in facts_paths)
    artifact_evidence = [
        binding
        for relative in artifact_paths
        if (binding := _payload_binding(root, relative, overlay)) is not None
    ]
    artifacts = [
        binding
        for relative in artifact_paths
        if (
            binding := _semantic_frontend_artifact_binding(
                root,
                relative,
                overlay,
            )
        ) is not None
    ]
    if not authority and not allow_takeover:
        raise MaintenanceError(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "frontend authority inputs are missing",
            hash_type=None,
            conflict_object=FRONTEND_SUBJECT_ID,
            expected="verifiable blueprint, planned authority, and implementation origin",
            actual=None,
            retryable=False,
            recovery_action="restore canonical authority inputs or run explicit takeover",
        )
    missing_artifacts = [
        relative
        for relative in artifact_paths
        if _payload_binding(root, relative, overlay) is None
    ]
    if (
        (require_complete and (semantic_fact_count != len(facts_paths) or missing_artifacts))
        # Closeout keeps the legacy presence rule: live code-file bindings count
        # as observed facts even though v2 keeps them out of the facts digest.
        or (not require_complete and (not (facts or evidence_only) or not artifacts))
    ):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend verified facts or deterministic artifacts are incomplete",
            hash_type=None,
            conflict_object=FRONTEND_SUBJECT_ID,
            expected="complete 00-07 verified facts and Anatomy/handoff artifacts",
            actual=", ".join(missing_artifacts) if missing_artifacts else str(semantic_fact_count),
            retryable=False,
            recovery_action="run scan/reconcile and compile the current handoff or Anatomy artifacts",
        )
    all_bindings = sorted(
        {
            item["path"]: item
            for item in [*authority, *facts, *evidence_only, *artifact_evidence]
        }.values(),
        key=lambda item: item["path"],
    )
    return {
        "authority_sha256": _layer_digest(authority),
        "facts_sha256": _layer_digest(facts),
        "artifact_sha256": _layer_digest(artifacts),
    }, all_bindings, origin_task


def _load_frontend_event_tip(root: Path) -> tuple[str | None, dict[str, Any] | None]:
    state, _payload = _load_optional(root, STATE_PATH)
    latest = state.get("latest_event_id") if isinstance(state, dict) else None
    if latest is not None and not isinstance(latest, str):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend current-state latest_event_id is invalid",
            hash_type=None,
            conflict_object=STATE_PATH,
            expected="string event id or null",
            actual=str(latest),
            retryable=False,
            recovery_action="restore the current-state projection or perform explicit takeover",
        )
    if latest is None:
        orphaned = detect_orphan_events(root, FRONTEND_EVENT_ROOT)
        if orphaned:
            raise orphan_events_error(
                subject_id=FRONTEND_SUBJECT_ID,
                state_path=STATE_PATH,
                event_root=FRONTEND_EVENT_ROOT,
                orphaned=orphaned,
                takeover_command=_takeover_command(),
            )
    return latest, verify_event_chain(
        root,
        event_root=FRONTEND_EVENT_ROOT,
        latest_event_id=latest,
        event_receipt_root=FRONTEND_EVENT_ROOT,
    )


def _takeover_command() -> str:
    return (
        "python <pomaster>/scripts/pomaster.py --project-root . --task-id <task> "
        "--review-range <range> --actor <actor> --reason <reason> takeover"
    )


def _frontend_compatibility_receipt(
    *,
    task_id: str,
    review_range: str,
    event: dict[str, Any],
    event_path: str,
    event_payload: bytes,
    origin_task: str | None,
) -> dict[str, Any]:
    return {
        "schema_version": 3,
        "document_type": "frontend-maintenance-receipt",
        "component_id": "what-frontend-coding-should-do",
        "load_state": "loaded",
        "task_id": task_id,
        "review_range": review_range,
        "maintained_at": event["maintained_at"],
        "decision": "changed" if event.get("changed_outputs") else "already_current",
        "subject_id": FRONTEND_SUBJECT_ID,
        "event_id": event["event_id"],
        "previous_event_id": event.get("previous_event_id"),
        "event_type": event["event_type"],
        "implementation_origin_task_id": origin_task,
        "hashes": event["after"],
        "reviewed_paths": [item["path"] for item in event.get("evidence", [])],
        "affected_stable_ids": [],
        "changed_outputs": list(event.get("changed_outputs", [])),
        "metadata_outputs": [event_path],
        "validations": [
            "implementation-origin-current",
            "authority-facts-artifact-layered",
            "append-only-event-lineage",
        ],
        "evidence": [f"{event_path}#sha256={digest_bytes(event_payload)}"],
        "reason": event["reason"],
        "blockers": [],
        "effective_code": {"statements": "no-runtime-data", "source": None, "tool": "none"},
    }


def _frontend_event_receipt(
    *,
    task_id: str,
    review_range: str,
    event: dict[str, Any],
    event_path: str,
    event_payload: bytes,
    origin_task: str | None,
) -> dict[str, Any]:
    hashes = dict(event["after"])
    hashes["provenance_sha256"] = event["provenance_sha256"]
    return {
        "schema_version": 1,
        "document_type": "frontend-maintenance-event-receipt",
        "component_id": "what-frontend-coding-should-do",
        "load_state": "loaded",
        "task_id": task_id,
        "review_range": review_range,
        "maintained_at": event["maintained_at"],
        "decision": "changed" if event.get("changed_outputs") else "already_current",
        "subject_id": FRONTEND_SUBJECT_ID,
        "event_id": event["event_id"],
        "event_ref": event_path,
        "event_sha256": digest_bytes(event_payload),
        "previous_event_id": event.get("previous_event_id"),
        "event_type": event["event_type"],
        "implementation_origin_task_id": origin_task,
        "hashes": hashes,
        "reviewed_paths": [item["path"] for item in event.get("evidence", [])],
        "affected_stable_ids": [],
        "changed_outputs": list(event.get("changed_outputs", [])),
        "validations": [
            "implementation-origin-current",
            "authority-facts-artifact-layered",
            "append-only-event-lineage",
        ],
        "evidence": [f"{event_path}#sha256={digest_bytes(event_payload)}"],
        "reason": event["reason"],
        "blockers": [],
    }


def _ensure_immutable_payload(root: Path, relative: str, payload: bytes) -> None:
    target = root.joinpath(*Path(relative).parts)
    if target.is_file() and target.read_bytes() != payload:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "immutable maintenance receipt path already contains different bytes",
            hash_type="event_sha256",
            conflict_object=relative,
            expected=digest_bytes(target.read_bytes()),
            actual=digest_bytes(payload),
            retryable=False,
            recovery_action="preserve the original immutable receipt and investigate the collision",
        )


def _load_project_evidence(root: Path, requested: Path, label: str) -> dict[str, Any]:
    path = requested if requested.is_absolute() else root / requested
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            f"{label} must be an existing project-local file",
            hash_type=None,
            conflict_object=str(requested),
            expected="existing project-local evidence file inside the project root",
            actual=str(exc),
            retryable=False,
            recovery_action=f"provide a project-local canonical {label} file",
        ) from exc
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            f"{label} is unreadable",
            hash_type=None,
            conflict_object=resolved.relative_to(root).as_posix(),
            expected="UTF-8 canonical JSON-compatible evidence bytes",
            actual=str(exc),
            retryable=False,
            recovery_action=f"regenerate canonical {label}",
        ) from exc
    if not isinstance(value, dict):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            f"{label} root must be an object",
            hash_type=None,
            conflict_object=resolved.relative_to(root).as_posix(),
            expected="object",
            actual=type(value).__name__,
            retryable=False,
            recovery_action=f"regenerate canonical {label}",
        )
    return value


def _frontend_records(sidecars: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    code = sidecars["01_code-anatomy.yaml"]
    return {
        "code": [*code.get("coordinates", []), *code.get("routes", [])],
        "api": list(sidecars["03_api-integration-map.yaml"].get("operations", [])),
        "test": list(sidecars["04_test-acceptance-map.yaml"].get("acceptances", [])),
        "runtime": list(sidecars["02_runtime-build-map.yaml"].get("entries", [])),
    }


def _reusable_frontend_evidence(
    previous: dict[str, dict[str, Any]],
    scanned: dict[str, dict[str, Any]],
    *,
    task_id: str,
    review_range: str,
    verified_at: str | None,
) -> dict[str, Any]:
    old_records = _frontend_records(previous)
    new_records = _frontend_records(scanned)
    categories: dict[str, list[dict[str, Any]]] = {}
    for category in ("code", "api", "test", "runtime"):
        old_index = {
            str(item.get("id")): item
            for item in old_records[category]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        new_index = {
            str(item.get("id")): item
            for item in new_records[category]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        old_projection = {
            identity: (item.get("file_path"), item.get("file_sha256"))
            for identity, item in old_index.items()
            if item.get("evidence_state") != "missing"
        }
        new_projection = {
            identity: (item.get("file_path"), item.get("file_sha256"))
            for identity, item in new_index.items()
            if item.get("evidence_state") != "missing"
        }
        if not old_projection or old_projection != new_projection:
            changed_ids = sorted(
                identity
                for identity in set(old_projection) | set(new_projection)
                if old_projection.get(identity) != new_projection.get(identity)
            )
            missing_ids = sorted(
                identity for identity, item in new_index.items() if item.get("evidence_state") == "missing"
            )
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend scan differs from the last explicitly verified evidence",
                hash_type="facts_sha256",
                conflict_object=f"frontend-verification:{category}",
                expected=digest_value(old_projection),
                actual=digest_value(new_projection),
                retryable=False,
                recovery_action=(
                    "supply --frontend-verification-evidence after verifying the new scan; "
                    "code/scope changes also require current P2 authorization"
                ),
                reason_code="ADVANCE_EVIDENCE_REQUIRED",
                details={"category": category, "changed_ids": changed_ids[:50], "missing_ids": missing_ids[:50]},
                recovery_commands=[
                    "python <pomaster>/scripts/pomaster.py --project-root . "
                    f"--task-id {task_id} --review-range {review_range} "
                    "--frontend-verification-evidence <verification-evidence.json> "
                    "--actor <actor> --reason <reason> --confirm maintain",
                ],
            )
        proofs: list[dict[str, Any]] = []
        verified_identities = sorted(
            identity
            for identity, item in old_index.items()
            if item.get("evidence_state") == "verified"
        )
        if not verified_identities:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "previous frontend verification has no reusable verified records",
                hash_type=None,
                conflict_object=f"frontend-verification:{category}",
                expected="at least one verified record",
                actual=None,
                retryable=False,
                recovery_action="supply --frontend-verification-evidence for this event",
            )
        for identity in verified_identities:
            item = old_index[identity]
            snapshot = item.get("verification_snapshot")
            if not isinstance(snapshot, dict):
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "previous frontend verification lacks reusable explicit evidence",
                    hash_type=None,
                    conflict_object=identity,
                    expected="verification_snapshot object",
                    actual=type(snapshot).__name__,
                    retryable=False,
                    recovery_action="supply --frontend-verification-evidence for this event",
                )
            proof = {
                "id": identity,
                "file_path": item.get("file_path"),
                "file_sha256": item.get("file_sha256"),
                "evidence_refs": list(snapshot.get("evidence_refs", [])),
            }
            if category in {"test", "runtime"}:
                proof["result"] = snapshot.get("result")
            proofs.append(proof)
        categories[category] = proofs
    snapshot = scanned["00_verification-snapshot.yaml"]
    prior_snapshot = previous["00_verification-snapshot.yaml"]
    modules = deepcopy(previous["01_code-anatomy.yaml"].get("modules", []))
    return {
        "schema_version": 3,
        "document_type": "frontend-verification-evidence",
        "blueprint_sha256": snapshot.get("blueprint_sha256"),
        "task_id": task_id,
        "review_range": review_range,
        "repository_revision": snapshot.get("repository_revision"),
        "verified_at": verified_at or prior_snapshot.get("verified_at"),
        "categories": categories,
        "modules": modules,
        "drift_items": deepcopy(previous["06_drift-register.yaml"].get("items", [])),
    }


def _plan_frontend_flow(root: Path, args: argparse.Namespace, payloads: dict[str, bytes]) -> None:
    """Run scan -> reconcile -> content truth -> handoff -> Anatomy in one overlay."""

    try:
        previous = load_frontend_sidecars(root)
        baseline = load_frontend_object(
            root / "outputs/frontend/00_input/blueprint-baseline.yaml"
        )
        scanned, repository = scan_frontend_repository(
            root,
            baseline,
            args.task_id,
            args.review_range,
            "maintenance",
            args.repository_revision,
            args.frontend_max_files,
            previous,
        )
        if args.frontend_verification_evidence is not None:
            verification_evidence = _load_project_evidence(
                root,
                args.frontend_verification_evidence,
                "frontend verification evidence",
            )
            unchanged = False
        else:
            verification_evidence = _reusable_frontend_evidence(
                previous,
                scanned,
                task_id=args.task_id,
                review_range=args.review_range,
                verified_at=args.maintained_at,
            )
            unchanged = True
        verified = reconcile_frontend_verification(
            root,
            verification_evidence,
            sidecars=scanned,
        )
        for name, document in verified.items():
            payloads[f"outputs/frontend/20_verified/{name}"] = canonical(document)

        content_relative = CONTENT_TRUTH_PATH
        previous_content = load_frontend_object(root / content_relative)
        route_entries = list(args.frontend_route_entry)
        if not route_entries:
            coverage = previous_content.get("coverage")
            route_entries = list(
                coverage.get("production_route_entries", [])
                if isinstance(coverage, dict)
                else []
            )
        if args.frontend_content_evidence is not None:
            content_evidence = _load_project_evidence(
                root,
                args.frontend_content_evidence,
                "frontend content truth evidence",
            )
        else:
            content_evidence = content_evidence_projection(previous_content)
            content_evidence.update({
                "task_id": args.task_id,
                "review_range": args.review_range,
                "repository_revision": repository["repository_revision"],
            })
        content_args = argparse.Namespace(
            project_root=root,
            task_id=args.task_id,
            review_range=args.review_range,
            repository_revision=repository["repository_revision"],
            route_entry=route_entries,
            evidence=None,
        )
        content_document = build_content_truth_document(
            content_args,
            evidence_document=content_evidence,
        )
        if content_document.get("evidence_state") != "verified" or content_document.get("blockers"):
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "frontend UI content truth scan is not verified and complete",
                hash_type=None,
                conflict_object=content_relative,
                expected="evidence_state=verified; blockers=0",
                # Bounded on purpose (same shape as the sibling site in
                # `_validate_frontend_fact_documents`): script-layer copy is now
                # visible to the content scanner, so an un-adjudicated consumer
                # produces hundreds of blockers. Interpolating the list would
                # make this stable-contract message grow without bound. The
                # count plus `recovery_action` (rerun the scan, which prints the
                # full enumerable list) is the actionable form.
                actual=(
                    f"evidence_state={content_document.get('evidence_state')}; "
                    f"blockers={len(content_document.get('blockers') or [])}"
                ),
                retryable=False,
                recovery_action="supply current route entries and --frontend-content-evidence",
            )
        payloads[content_relative] = canonical(content_document)

        lifecycle, lifecycle_payload = _read_overlay_json(root, LIFECYCLE_PATH, payloads)
        if lifecycle is None or lifecycle_payload is None:
            raise LifecycleError(["frontend lifecycle is missing"])
        verified_snapshot = verified["00_verification-snapshot.yaml"]
        reconciled_at = args.maintained_at or str(verified_snapshot.get("verified_at") or "")
        payloads[LIFECYCLE_PATH] = canonical(
            lifecycle_reconcile(
                lifecycle,
                verified_snapshot,
                args.actor,
                reconciled_at,
                allow_maintenance_task_rollover=unchanged,
                maintenance_mode=(
                    "evidence-advance"
                    if not unchanged and args.command in {"maintain", "rebind", "takeover"}
                    else None
                ),
            )
        )

        matrix, _matrix_bytes, matrix_error = _current_matrix_projection(root, payloads)
        if matrix is None:
            raise PomasterError(f"frontend responsibility matrix is not current: {matrix_error}")
        contract, handoff_outputs, handoff_error = _current_handoff_projection(
            root,
            args.task_id,
            args.review_range,
            matrix,
            allow_stale=True,
        )
        if contract is None or handoff_error is not None:
            raise PomasterError(f"frontend backend handoff projection failed: {handoff_error}")
        payloads.update(handoff_outputs)

        anatomy, anatomy_documents, source_digest = build_frontend_anatomy_from_overlay(
            root,
            payloads,
        )
        anatomy_target = root.joinpath(*Path(FRONTEND_ANATOMY_PATH).parts)
        anatomy_payloads, anatomy_changed = plan_anatomy_apply(
            root,
            anatomy_target,
            anatomy,
            args.command == "takeover",
        )
        for path, value in anatomy_payloads.items():
            payloads[path.relative_to(root).as_posix()] = value
        anatomy_decision = "changed" if anatomy_changed else "already_current"
        anatomy_receipt = frontend_anatomy_receipt_document(
            anatomy_documents,
            decision=anatomy_decision,
            source_digest=source_digest,
            anatomy_sha256=digest_bytes(anatomy),
            changed_outputs=anatomy_changed,
        )
        payloads[
            f"{FRONTEND_ANATOMY_RECEIPT_ROOT}/{args.task_id}.yaml"
        ] = canonical(anatomy_receipt)
    except MaintenanceError:
        raise
    except (
        FrontendScanError,
        FrontendReconcileError,
        DeliveryTruthError,
        AnatomyV3Error,
        LifecycleError,
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        KeyError,
        ValueError,
    ) as exc:
        # Keep the child's contract code (e.g. RETIREMENT_INVALID) instead of
        # flattening every component failure into one generic message.
        reason_code = getattr(exc, "reason_code", None)
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend maintenance orchestration failed",
            hash_type=None,
            conflict_object="what-frontend-coding-should-do",
            expected="complete current Frontend maintenance evidence",
            actual=str(exc),
            retryable=False,
            recovery_action=(
                "fix the retirements entries in the verification evidence (explicit reason, matching actor, "
                "last_anchor of a current missing record) and rerun dry-run"
                if reason_code == "RETIREMENT_INVALID"
                else "repair the reported scan/reconcile/content/handoff/Anatomy evidence and rerun dry-run"
            ),
            reason_code=reason_code if isinstance(reason_code, str) else None,
            details=getattr(exc, "details", None),
        ) from exc


def _root_event_envelope(
    *,
    task_id: str,
    review_range: str,
    actor: str,
    reason: str,
    maintained_at: str,
    previous_event_id: str | None,
    components: list[dict[str, str]],
    decision: dict[str, Any] | None = None,
    challenge: dict[str, Any] | None = None,
    orphaned_event_ids: list[str] | None = None,
) -> dict[str, Any]:
    components = sorted(components, key=lambda item: item["component_id"])
    body: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "pomaster-maintenance-event",
        "subject_id": "pomaster-delivery-current-state",
        "previous_event_id": previous_event_id,
        "task_id": task_id,
        "review_range": review_range,
        "actor": actor,
        "reason": reason,
        "maintained_at": maintained_at,
        "components": components,
        "provenance_sha256": sha256(canonical({
            "task_id": task_id,
            "review_range": review_range,
            "actor": actor,
            "reason": reason,
            "maintained_at": maintained_at,
            "components": components,
        })),
    }
    if orphaned_event_ids:
        # P2-1: a takeover genesis records the history it orphaned (absent on
        # every other event, so legacy shapes stay byte-identical).
        body["orphaned_event_ids"] = list(orphaned_event_ids)
    if decision is not None:
        # PR-5 plan-phase decision lane (PRD ch.10 / F14): a derived decision
        # section rides the immutable root event; the projection under
        # outputs/audit/ is regenerated from it, never maintained in parallel.
        # Legacy runs (no derivable decision) keep the exact pre-PR-5 shape.
        body["decision"] = decision
    if challenge is not None:
        # PR-9 zero-write-intent Architecture Challenge (PRD ch.9 / F11): the
        # challenge section is the event type marker on the shared root-chain
        # envelope (no envelope-level event_type field - legacy shapes stay
        # byte-identical). Idempotency rides event_id(payload), and two
        # DIFFERENT challenges can never be confused even when their
        # task/actor/reason/time six-tuple collides, because the challenge
        # section participates in the payload hash.
        body["challenge"] = challenge
    body["event_id"] = event_id(body)
    return body


def _frontend_new_retirements(root: Path, overlay: dict[str, bytes]) -> list[dict[str, Any]]:
    """Retirement ledger entries this event adds to 06_drift-register (contract §3.5)."""
    relative = "outputs/frontend/20_verified/06_drift-register.yaml"
    planned, _planned_payload = _read_overlay_json(root, relative, overlay)
    persisted, _persisted_payload = _load_optional(root, relative)
    known = {
        str(item.get("id"))
        for item in (persisted or {}).get("retirements", [])
        if isinstance(item, dict)
    }
    return [
        deepcopy(item)
        for item in (planned or {}).get("retirements", [])
        if isinstance(item, dict) and str(item.get("id")) not in known
    ]


def _frontend_versioned_anchor(
    root: Path,
    previous_event: dict[str, Any] | None,
    versions: dict[str, int],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Bridge a previous event written under older fingerprint versions (contract §3.4).

    The disk projection is recomputed with the versions the previous event
    declared (missing field = all 1).  Only when that matches its after-state is
    the anchor restated in the current versions and ``transition.v1_matched``
    recorded.  A mismatch is returned untouched, so the strict comparison still
    fails: a v1 mismatch is never laundered by a v2 recompute.  Versions never
    fall back.
    """

    if previous_event is None:
        return None, None
    declared = previous_event.get("fingerprint_versions")
    previous_versions = {**DEFAULT_FINGERPRINT_VERSIONS, **(declared if isinstance(declared, dict) else {})}
    errors = check_fingerprint_versions(previous_versions, versions)
    if errors:
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "frontend fingerprint versions would fall back",
            hash_type=None,
            conflict_object=FRONTEND_SUBJECT_ID,
            expected=json.dumps(previous_versions, sort_keys=True),
            actual=json.dumps(versions, sort_keys=True),
            retryable=False,
            recovery_action="run maintenance with a PoMaster release that writes the chain's fingerprint versions",
            reason_code="FINGERPRINT_DOWNGRADE",
            details={"errors": errors},
        )
    after = previous_event.get("after")
    old_version, new_version = previous_versions["facts"], versions["facts"]
    if old_version == new_version or not isinstance(after, dict):
        return previous_event, None
    old_disk = _frontend_disk_facts(root, old_version)
    if old_disk is None or old_disk != after.get("facts_sha256"):
        return previous_event, None
    restated = deepcopy(previous_event)
    restated["after"] = {**after, "facts_sha256": _frontend_disk_facts(root, new_version)}
    return restated, {
        "layer": "facts",
        "from": old_version,
        "to": new_version,
        "v1_anchor": old_disk,
        "v1_matched": True,
    }


def _maintain_command(args: argparse.Namespace, *extra: str) -> str:
    return " ".join([
        "python <pomaster>/scripts/pomaster.py --project-root .",
        f"--task-id {args.task_id} --review-range {args.review_range}",
        *extra,
        "maintain",
    ])


def _frontend_record_changes(root: Path, overlay: dict[str, bytes]) -> tuple[list[str], list[str]]:
    """IDs whose verified record changed between disk and the planned overlay, and planned missing IDs."""

    def _records(source: dict[str, bytes]) -> dict[str, tuple[Any, ...]]:
        index: dict[str, tuple[Any, ...]] = {}
        for name in ("01_code-anatomy.yaml", "02_runtime-build-map.yaml", "03_api-integration-map.yaml", "04_test-acceptance-map.yaml"):
            relative = f"outputs/frontend/20_verified/{name}"
            document, _payload = _read_overlay_json(root, relative, source)
            if not isinstance(document, dict):
                continue
            for key in ("coordinates", "routes", "entries", "operations", "acceptances"):
                for item in document.get(key, []) or []:
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        index[item["id"]] = (
                            item.get("file_path"), item.get("file_sha256"), item.get("evidence_state"),
                        )
        return index

    before = _records({})
    after = _records(overlay)
    changed = sorted(
        identity for identity in set(before) | set(after) if before.get(identity) != after.get(identity)
    )
    missing = sorted(identity for identity, value in after.items() if value[2] == "missing")
    return changed, missing


def _frontend_edited_artifacts(
    root: Path, previous_event: dict[str, Any], overlay: dict[str, bytes]
) -> list[str]:
    """Deterministic artifacts whose disk bytes match neither the previous event nor the plan.

    Raw bytes are compared on purpose: the semantic Markdown binding substitutes
    provenance taken from the *current* snapshot, so a stale-but-untouched
    manual would otherwise look edited after a standalone reconcile.
    """
    recorded = {
        item.get("path"): item.get("sha256")
        for item in previous_event.get("evidence", []) or []
        if isinstance(item, dict)
    }
    edited: list[str] = []
    for relative in (FRONTEND_ANATOMY_PATH, DEFAULT_CONTRACT, DEFAULT_OPENAPI, DEFAULT_MARKDOWN):
        expected = recorded.get(relative)
        if expected is None:
            continue
        path = root.joinpath(*Path(relative).parts)
        actual = digest_bytes(path.read_bytes()) if path.is_file() else None
        planned = digest_bytes(overlay[relative]) if relative in overlay else actual
        if actual != expected and actual != planned:
            edited.append(relative)
    return edited


def _frontend_raw_facts_equal(root: Path, previous_event: dict[str, Any]) -> bool:
    recorded = {
        item.get("path"): item.get("read_sha256")
        for item in previous_event.get("evidence", []) or []
        if isinstance(item, dict) and item.get("path") in FRONTEND_FACTS_PATHS
    }
    for relative in FRONTEND_FACTS_PATHS:
        path = root.joinpath(*Path(relative).parts)
        actual = digest_bytes(path.read_bytes()) if path.is_file() else None
        if recorded.get(relative) is not None and recorded.get(relative) != actual:
            return False
    return True


def _retired_opt_in_layers(root: Path, overlay: dict[str, bytes]) -> list[str]:
    relative = "outputs/frontend/20_verified/06_drift-register.yaml"
    planned, _payload = _read_overlay_json(root, relative, overlay)
    return sorted({
        str((item.get("last_anchor") or {}).get("layer"))
        for item in (planned or {}).get("retirements", [])
        if isinstance(item, dict) and item.get("kind") == "opt_in_retired"
        and isinstance(item.get("last_anchor"), dict)
    })


def _frontend_rejudge(
    root: Path,
    overlay: dict[str, bytes],
    *,
    evidence_supplied: bool,
    affected_ids: list[str],
    previous_event: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """ADVANCE re-judgement (P3-3, PM-CONTENT-04): lane invariants + the selected content gates.

    The lane invariants (explicit evidence, retirements, content truth, snapshot
    digest) always run; the content gates are selected from the registry by the
    changed paths / affected IDs and run without short-circuiting.  Returns the
    persisted ``rejudge`` and the raw run result (violations for the error).
    """

    snapshot, _snapshot_payload = _read_overlay_json(
        root, "outputs/frontend/20_verified/00_verification-snapshot.yaml", overlay
    )
    content, _content_payload = _read_overlay_json(root, CONTENT_TRUTH_PATH, overlay)
    sidecars = {}
    for name in FRONTEND_SIDECAR_NAMES:
        document, _payload = _read_overlay_json(root, f"outputs/frontend/20_verified/{name}", overlay)
        if isinstance(document, dict):
            sidecars[name] = document
    digest_ok = (
        isinstance(snapshot, dict)
        and len(sidecars) == len(FRONTEND_SIDECAR_NAMES)
        and snapshot.get("evidence_state") == "verified"
        and snapshot.get("source_digest") == compute_sidecar_digest(sidecars)
    )
    content_ok = (
        isinstance(content, dict)
        and content.get("evidence_state") == "verified"
        and not content.get("blockers")
    )
    invariants = {
        "fe.reconcile.explicit-evidence": "PASS" if evidence_supplied else "UNDECIDABLE",
        # Retirement entries were validated by reconcile and attributed above.
        "fe.retirements.valid": "PASS",
        "fe.content-truth.verified": "PASS" if content_ok else "DENY",
        "fe.facts.snapshot-digest": "PASS" if digest_ok else "DENY",
    }
    result = frontend_advance_rejudge(
        root, overlay, affected_ids=affected_ids,
        previous_opt_in_layers=previous_event.get("opt_in_layers") if isinstance(
            previous_event.get("opt_in_layers"), list
        ) else None,
        retired_opt_in_layers=_retired_opt_in_layers(root, overlay),
    )
    rows = [
        {"gate": gate, "result": invariants[gate], "triggers": ["outputs/frontend/20_verified"],
         "blocking": 0 if invariants[gate] == "PASS" else 1, "inherited": 0, "findings": []}
        for gate in REJUDGE_GATES["frontend"]
    ] + list(result["gates_run"])
    rejudge = build_rejudge(rows, rules_version=CONTENT_RULES_VERSION, changed_paths=result["changed_paths"])
    return rejudge, result


def _frontend_legal_admission(
    root: Path,
    args: argparse.Namespace,
    payloads: dict[str, bytes],
    *,
    previous_event: dict[str, Any],
    admission_previous: dict[str, Any],
    transition: dict[str, Any] | None,
    observed: dict[str, str | None],
    versions: dict[str, int],
    new_retirements: list[dict[str, Any]],
    allow_rebind: bool,
    allow_takeover: bool,
) -> tuple[str, dict[str, Any]]:
    """Legal-advance admission for the frontend lane (contract §1.2 / §3.7).

    ① boundary: the on-disk projection *before* this event against the previous
    after-state, in the versions the previous event declared; ② the planned
    overlay (scan -> reconcile(+retirements) -> content -> handoff -> Anatomy)
    is already in ``payloads``; ③ judge the event-internal change.  Returns the
    admission class and the extra immutable event fields (boundary, advance).
    """

    declared = previous_event.get("fingerprint_versions")
    previous_versions = {**DEFAULT_FINGERPRINT_VERSIONS, **(declared if isinstance(declared, dict) else {})}
    previous_after = previous_event.get("after") if isinstance(previous_event.get("after"), dict) else {}
    evidence_path = getattr(args, "frontend_verification_evidence", None)
    evidence_supplied = evidence_path is not None
    disk_previous_version = _frontend_disk_facts(root, previous_versions["facts"])
    boundary_equal = disk_previous_version == previous_after.get("facts_sha256")
    if boundary_equal:
        boundary = judge_boundary(
            previous_facts=disk_previous_version,
            disk_facts=disk_previous_version,
            raw_equal=_frontend_raw_facts_equal(root, previous_event),
        )
        anchor = admission_previous.get("after", {}).get("facts_sha256")
    else:
        if not evidence_supplied:
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "verified facts on disk differ from the previous maintenance event",
                hash_type="facts_sha256",
                conflict_object="outputs/frontend/20_verified",
                expected=str(previous_after.get("facts_sha256")),
                actual=str(disk_previous_version),
                retryable=False,
                recovery_action=(
                    "rerun maintain with the verification evidence used by the standalone reconcile, "
                    "or restore the verified sidecars"
                ),
                reason_code="BOUNDARY_UNEXPLAINED",
                details={"fingerprint_versions": previous_versions},
                recovery_commands=[
                    _maintain_command(
                        args, "--frontend-verification-evidence <evidence-used-by-reconcile>",
                        "--actor <actor> --reason <reason> --confirm",
                    ),
                    "git checkout -- outputs/frontend/20_verified",
                ],
            )
        disk_current = _frontend_disk_facts(root, versions["facts"])
        boundary = judge_boundary(
            previous_facts=(
                previous_after.get("facts_sha256") if previous_versions["facts"] == versions["facts"] else None
            ),
            disk_facts=disk_current,
            recomputed_facts=observed.get("facts_sha256"),
        )
        if boundary["class"] == "TAMPER":
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "verified sidecars on disk match neither the previous event nor a recompute from the supplied evidence",
                hash_type="facts_sha256",
                conflict_object="outputs/frontend/20_verified",
                expected=str(observed.get("facts_sha256")),
                actual=str(disk_current),
                retryable=False,
                recovery_action="restore the verified sidecars and rerun scan/reconcile with explicit evidence",
                reason_code="TAMPER_SUSPECTED",
                details={"fingerprint_versions": versions},
                recovery_commands=["git checkout -- outputs/frontend/20_verified"],
            )
        anchor = None
    edited_artifacts = _frontend_edited_artifacts(root, previous_event, payloads)
    if edited_artifacts:
        raise MaintenanceError(
            "MAINTAIN_CONTENT_CONFLICT",
            "deterministic frontend artifacts on disk were edited outside their compilers",
            hash_type="artifact_sha256",
            conflict_object=edited_artifacts[0],
            expected=str(previous_after.get("artifact_sha256")),
            actual=", ".join(edited_artifacts),
            retryable=True,
            recovery_action="restore or recompile the Anatomy/handoff artifacts, then rerun dry-run",
            details={"edited_artifacts": edited_artifacts},
            recovery_commands=[f"git checkout -- {relative}" for relative in edited_artifacts],
        )
    actor_explicit = bool(getattr(args, "actor_explicit", False))
    reason_explicit = bool(getattr(args, "reason_explicit", False))
    verdict = judge_change(
        anchor_facts=anchor,
        planned_facts=observed.get("facts_sha256"),
        evidence_supplied=evidence_supplied,
        actor_explicit=actor_explicit,
        reason_explicit=reason_explicit,
        takeover=allow_takeover,
    )
    extra: dict[str, Any] = {"boundary": {"kind": boundary["kind"], "checked_against": "previous-event-after"}}
    if verdict["class"] == "LEGAL_CHANGE" and verdict["admission"] == "provenance-advance":
        event_type = classify_maintenance_admission(
            subject_id=FRONTEND_SUBJECT_ID,
            previous_event=admission_previous,
            observed=observed,
            allow_rebind=allow_rebind,
            allow_takeover=allow_takeover,
            boundary=boundary,
        )
        return event_type, extra
    changed_ids, missing_ids = _frontend_record_changes(root, payloads)
    retired_ids = sorted(str(item["id"]) for item in new_retirements)
    if verdict["class"] != "LEGAL_CHANGE":
        if verdict["reason_code"] == "TAKEOVER_CANNOT_ADVANCE":
            raise MaintenanceError(
                "MAINTAIN_EVIDENCE_DRIFT",
                "takeover of a healthy chain cannot advance verified facts",
                hash_type="facts_sha256",
                conflict_object=FRONTEND_SUBJECT_ID,
                expected=str(anchor),
                actual=str(observed.get("facts_sha256")),
                retryable=False,
                recovery_action="run maintain with explicit verification evidence instead of takeover",
                reason_code="TAKEOVER_CANNOT_ADVANCE",
                details={"changed_ids": changed_ids[:50], "missing_ids": missing_ids[:50]},
            )
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "verified facts changed in this event without explicit evidence, actor, and reason",
            hash_type="facts_sha256",
            conflict_object=FRONTEND_SUBJECT_ID,
            expected=str(anchor),
            actual=str(observed.get("facts_sha256")),
            retryable=False,
            recovery_action=(
                "verify the change, then rerun with --frontend-verification-evidence, an explicit "
                "--actor and --reason (retire missing records in the evidence retirements[])"
            ),
            reason_code="ADVANCE_EVIDENCE_REQUIRED",
            details={
                "changed_ids": changed_ids[:50],
                "missing_ids": missing_ids[:50],
                "evidence_supplied": evidence_supplied,
                "actor_explicit": actor_explicit,
                "reason_explicit": reason_explicit,
            },
            recovery_commands=[
                _maintain_command(
                    args, "--frontend-verification-evidence <verification-evidence.json>",
                    "--actor <actor> --reason <reason> --confirm",
                ),
            ],
        )
    rejudge, rejudge_run = _frontend_rejudge(
        root, payloads, evidence_supplied=evidence_supplied,
        affected_ids=sorted(set(changed_ids) | set(retired_ids)), previous_event=previous_event,
    )
    if rejudge["verdict"] != "PASS":
        failing = [row for row in rejudge["gates_run"] if row["result"] != "PASS"]
        violations = list(rejudge_run.get("violations") or []) + [
            {"gate": row["gate"], "message": f"{row['gate']} {row['result']}", "file": None,
             "line": None, "rule": None, "id": None}
            for row in failing if row["gate"] in REJUDGE_GATES["frontend"]
        ]
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "content re-judgement of the advanced frontend facts did not pass",
            hash_type="facts_sha256",
            conflict_object=failing[0]["gate"],
            expected="all selected gates PASS",
            actual=f"{rejudge['verdict']}: {len(violations)} violations in {len(failing)} gates",
            retryable=False,
            recovery_action="fix the reported violations, then rerun the same evidence-advance command",
            reason_code="ADVANCE_REJUDGE_FAILED",
            details={
                "verdict": rejudge["verdict"],
                "violations": violations[:50],
                "gates_run": rejudge["gates_run"],
                "changed_paths": rejudge_run.get("changed_paths", [])[:50],
            },
            recovery_commands=[
                _maintain_command(
                    args, f"--frontend-verification-evidence {evidence_path}",
                    f'--actor "{args.actor}" --reason "{args.reason}" --confirm',
                ),
            ],
        )
    resolved = Path(evidence_path) if Path(evidence_path).is_absolute() else root / Path(evidence_path)
    evidence_bytes = resolved.resolve().read_bytes()
    evidence_ref = resolved.resolve().relative_to(root.resolve()).as_posix()
    evidence_sha = digest_bytes(evidence_bytes)
    anchor_previous = admission_previous if boundary_equal else previous_event
    anchor_versions = versions if (boundary_equal and transition is not None) else previous_versions
    advance = build_advance(
        basis="explicit-evidence",
        actor=args.actor,
        reason=args.reason,
        evidence_refs=[f"{evidence_ref}#sha256={evidence_sha}"],
        evidence_sha256=evidence_sha,
        old_anchor=anchor_of(anchor_previous.get("after"), anchor_versions),
        new_anchor=anchor_of(observed, versions),
        affected_ids=sorted(set(changed_ids) | set(retired_ids)) or ["FRONTEND-FACTS"],
        rejudge=rejudge,
        transition=transition if boundary_equal else None,
    )
    validation_previous = dict(anchor_previous)
    validation_previous["fingerprint_versions"] = anchor_versions
    event_type = classify_maintenance_admission(
        subject_id=FRONTEND_SUBJECT_ID,
        previous_event=validation_previous,
        observed=observed,
        allow_rebind=allow_rebind,
        allow_takeover=allow_takeover,
        boundary=boundary,
        advance=advance,
        candidate_event={"actor": args.actor, "reason": args.reason, "after": dict(observed)},
        lane="frontend",
    )
    extra["advance"] = advance
    return event_type, extra


def _plan_frontend_maintenance_event(
    root: Path,
    args: argparse.Namespace,
    payloads: dict[str, bytes],
) -> tuple[dict[str, Any], dict[str, Any]]:
    allow_rebind = args.command == "rebind"
    allow_takeover = args.command == "takeover"
    observed, evidence, origin_task = _frontend_hash_bundle(
        root,
        payloads,
        allow_takeover=allow_takeover,
        require_complete=args.command != "closeout",
    )
    new_retirements = _frontend_new_retirements(root, payloads)
    foreign = sorted(
        str(item.get("id")) for item in new_retirements if item.get("actor") != args.actor
    )
    if foreign:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "retirement entries must be attributed to the maintenance actor",
            hash_type=None,
            conflict_object="outputs/frontend/20_verified/06_drift-register.yaml",
            expected=str(args.actor),
            actual=", ".join(foreign),
            retryable=False,
            recovery_action="rerun maintenance with --actor matching the retirement entries",
            reason_code="RETIREMENT_INVALID",
            details={"retirement_ids": foreign[:50]},
        )
    snapshot, _snapshot_payload = _read_overlay_json(
        root, "outputs/frontend/20_verified/00_verification-snapshot.yaml", payloads
    )
    maintained_at = args.maintained_at or (
        snapshot.get("verified_at") if isinstance(snapshot, dict) else None
    )
    if not isinstance(maintained_at, str) or not maintained_at.strip():
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend maintenance has no verified event time",
            hash_type=None,
            conflict_object="outputs/frontend/20_verified/00_verification-snapshot.yaml",
            expected="timezone-aware verified_at or --maintained-at",
            actual=str(maintained_at),
            retryable=False,
            recovery_action="reconcile timestamped verification evidence or pass --maintained-at",
        )
    maintained_at = maintained_at.strip()
    try:
        parsed_maintained_at = datetime.fromisoformat(
            maintained_at.replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend maintenance time is not valid ISO-8601",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="timezone-aware ISO-8601 maintained_at",
            actual=maintained_at,
            retryable=False,
            recovery_action="rerun with a valid --maintained-at timezone offset",
        ) from exc
    if parsed_maintained_at.tzinfo is None:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "frontend maintenance time must include a timezone",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="timezone-aware ISO-8601 maintained_at",
            actual=maintained_at,
            retryable=False,
            recovery_action="rerun with a valid --maintained-at timezone offset",
        )
    domain_changed_outputs = sorted(
        relative
        for relative, candidate in payloads.items()
        if not relative.startswith(f"{FRONTEND_EVENT_ROOT}/")
        and relative != STATE_PATH
        and (
            not root.joinpath(*Path(relative).parts).is_file()
            or root.joinpath(*Path(relative).parts).read_bytes() != candidate
        )
    )
    try:
        latest_event_id, previous_event = _load_frontend_event_tip(root)
    except MaintenanceError:
        if not allow_takeover:
            raise
        # A takeover is a new trust genesis.  Retaining the unverified claimed
        # tip as previous_event_id would make every later full-chain check walk
        # straight back into the corrupt lineage that takeover was meant to
        # isolate.
        latest_event_id = None
        previous_event = None
    orphaned_event_ids = (
        detect_orphan_events(root, FRONTEND_EVENT_ROOT) if previous_event is None and allow_takeover else []
    )
    fingerprint_versions = dict(FRONTEND_FINGERPRINT_VERSIONS)
    admission_previous, transition = _frontend_versioned_anchor(
        root, previous_event, fingerprint_versions
    )
    same_intent = bool(
        previous_event
        and previous_event.get("task_id") == args.task_id
        and previous_event.get("review_range") == args.review_range
        and previous_event.get("actor") == args.actor
        and previous_event.get("reason") == args.reason
        and previous_event.get("maintained_at") == maintained_at
        and previous_event.get("after") == observed
    )
    receipt_relative = f"{MAINTENANCE_RECEIPT_ROOT}/{args.task_id}.maintenance.yaml"
    if same_intent:
        event = previous_event
        assert event is not None
        event_path = f"{FRONTEND_EVENT_ROOT}/{event['event_id']}.yaml"
        event_payload = canonical(event)
        event_created = False
        event_type = str(event["event_type"])
    else:
        legal_extra: dict[str, Any] = {}
        if previous_event is not None and args.command != "closeout":
            event_type, legal_extra = _frontend_legal_admission(
                root,
                args,
                payloads,
                previous_event=previous_event,
                admission_previous=admission_previous,
                transition=transition,
                observed=observed,
                versions=fingerprint_versions,
                new_retirements=new_retirements,
                allow_rebind=allow_rebind,
                allow_takeover=allow_takeover,
            )
        else:
            event_type = classify_maintenance_admission(
                subject_id=FRONTEND_SUBJECT_ID,
                previous_event=admission_previous,
                observed=observed,
                allow_rebind=allow_rebind,
                allow_takeover=allow_takeover,
            )
        before = (
            dict(admission_previous["after"])
            if admission_previous and isinstance(admission_previous.get("after"), dict)
            else dict(observed)
        )
        extra_fields: dict[str, Any] = {}
        if fingerprint_versions != DEFAULT_FINGERPRINT_VERSIONS:
            # A missing field means all 1 (legacy events keep their exact shape).
            extra_fields["fingerprint_versions"] = fingerprint_versions
        if transition is not None:
            extra_fields["transition"] = transition
        if event_type == "takeover" and orphaned_event_ids:
            extra_fields["orphaned_event_ids"] = orphaned_event_ids
        if new_retirements:
            extra_fields["retirements"] = new_retirements
        # P3-3: the adopted opt-in layers, so a later advance can tell an
        # unretired removal ("adopted means enforced") from never-adopted.
        extra_fields["opt_in_layers"] = adopted_opt_in_layers(
            root, planned_documents_with_overlay(root, payloads)
        )
        extra_fields.update(legal_extra)
        event = build_maintenance_event(
            component_id="what-frontend-coding-should-do",
            subject_id=FRONTEND_SUBJECT_ID,
            previous_event_id=latest_event_id,
            task_id=args.task_id,
            review_range=args.review_range,
            actor=args.actor,
            reason=args.reason,
            maintained_at=maintained_at,
            event_type=event_type,
            before=before,
            after=dict(observed),
            evidence=evidence,
            changed_outputs=domain_changed_outputs,
            compatibility_view=receipt_relative,
            extra_fields=extra_fields,
        )
        event_path, event_payload, event_created = ensure_immutable_event(
            root, event_root=FRONTEND_EVENT_ROOT, event=event
        )
        payloads[event_path] = event_payload

    compatibility = _frontend_compatibility_receipt(
        task_id=args.task_id,
        review_range=args.review_range,
        event=event,
        event_path=event_path,
        event_payload=event_payload,
        origin_task=origin_task,
    )
    if args.command == "closeout" and receipt_relative in payloads:
        domain_receipt = json.loads(payloads[receipt_relative].decode("utf-8"))
        domain_receipt.update({
            "event_id": event["event_id"],
            "previous_event_id": event.get("previous_event_id"),
            "event_type": event_type,
            "subject_id": FRONTEND_SUBJECT_ID,
            "implementation_origin_task_id": origin_task,
            "hashes": observed,
        })
        domain_receipt["metadata_outputs"] = sorted(set([
            *domain_receipt.get("metadata_outputs", []), event_path,
        ]))
        receipt_payload = canonical(domain_receipt)
        compatibility = domain_receipt
    else:
        receipt_payload = canonical(compatibility)
    payloads[receipt_relative] = receipt_payload
    event_receipt = _frontend_event_receipt(
        task_id=args.task_id,
        review_range=args.review_range,
        event=event,
        event_path=event_path,
        event_payload=event_payload,
        origin_task=origin_task,
    )
    event_receipt_path = f"{FRONTEND_EVENT_ROOT}/{event['event_id']}.receipt.yaml"
    event_receipt_payload = canonical(event_receipt)
    _ensure_immutable_payload(root, event_receipt_path, event_receipt_payload)
    payloads[event_receipt_path] = event_receipt_payload

    prior_state, _prior_state_payload = _load_optional(root, STATE_PATH)
    superseded = list(prior_state.get("superseded_receipts", [])) if isinstance(prior_state, dict) else []
    if (
        previous_event
        and previous_event.get("task_id") != args.task_id
        and isinstance(previous_event.get("task_id"), str)
    ):
        superseded.append(
            f"{MAINTENANCE_RECEIPT_ROOT}/{previous_event['task_id']}.maintenance.yaml"
        )
    current_state = build_current_state(
        root,
        args.task_id,
        args.review_range,
        overlay=payloads,
        latest_event_id=event["event_id"],
        latest_event_ref=event_path,
        latest_maintained_at=str(event["maintained_at"]),
        implementation_origin_task_id=origin_task,
        superseded_receipts=superseded,
    )
    payloads[STATE_PATH] = canonical(current_state)
    read_set = {
        item["path"]: item.get("read_sha256", item["sha256"])
        for item in evidence
    }
    for relative in (LIFECYCLE_PATH, STATE_PATH):
        source = root.joinpath(*Path(relative).parts)
        read_set[relative] = digest_bytes(source.read_bytes()) if source.is_file() else None
    chain_event = previous_event
    while isinstance(chain_event, dict):
        chain_id = chain_event.get("event_id")
        if not isinstance(chain_id, str):
            break
        for relative in (
            f"{FRONTEND_EVENT_ROOT}/{chain_id}.yaml",
            f"{FRONTEND_EVENT_ROOT}/{chain_id}.receipt.yaml",
        ):
            source = root.joinpath(*Path(relative).parts)
            read_set[relative] = digest_bytes(source.read_bytes()) if source.is_file() else None
        previous_id = chain_event.get("previous_event_id")
        if not isinstance(previous_id, str):
            break
        previous_path = root.joinpath(*Path(f"{FRONTEND_EVENT_ROOT}/{previous_id}.yaml").parts)
        chain_event = (
            json.loads(previous_path.read_text(encoding="utf-8"))
            if previous_path.is_file()
            else None
        )
    return current_state, {
        "admission": {
            "code": "MAINTAIN_PROVENANCE_ADVANCE"
            if event_type == "provenance-advance"
            else event_type.upper().replace("-", "_"),
            "event_type": event_type,
            "event_id": event["event_id"],
            "previous_event_id": event.get("previous_event_id"),
            "event_created": event_created,
            "authority_sha256": observed["authority_sha256"],
            "facts_sha256": observed["facts_sha256"],
            "artifact_sha256": observed["artifact_sha256"],
            **(
                {"rejudge_preview": event["advance"]["rejudge"]}
                if isinstance(event.get("advance"), dict) and isinstance(event["advance"].get("rejudge"), dict)
                else {}
            ),
        },
        "component_receipt": compatibility,
        "aggregate_receipt": event_receipt,
        "component_event": event,
        "component_event_path": event_path,
        "component_event_payload": event_payload,
        "component_receipt_path": event_receipt_path,
        "component_receipt_payload": event_receipt_payload,
        "read_set_sha256": dict(sorted(read_set.items())),
    }


def _no_impact_receipt(
    component_id: str,
    *,
    task_id: str,
    review_range: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "component_id": component_id,
        "task_id": task_id,
        "review_range": review_range,
        "load_state": "not_applicable",
        "decision": None,
        "reviewed_paths": [],
        "affected_stable_ids": [],
        "changed_outputs": [],
        "validations": [],
        "evidence": [],
        "reason": reason,
        "blockers": [],
    }


def _plan_root_maintenance_event(
    root: Path,
    args: argparse.Namespace,
    payloads: dict[str, bytes],
    component_plans: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    receipts: list[dict[str, Any]] = []
    component_refs: list[dict[str, str]] = []
    component_states: list[dict[str, Any]] = []
    for component_id in FIXED_COMPONENT_IDS:
        plan = component_plans.get(component_id)
        if plan is None:
            receipts.append(_no_impact_receipt(
                component_id,
                task_id=args.task_id,
                review_range=args.review_range,
                reason="no relevant paths for this maintenance event",
            ))
            continue
        receipt = plan["aggregate_receipt"]
        receipts.append(receipt)
        if not plan.get("component_event_path"):
            continue
        receipt_path = str(plan["component_receipt_path"])
        receipt_payload = bytes(plan["component_receipt_payload"])
        event_path = str(plan["component_event_path"])
        event_payload = bytes(plan["component_event_payload"])
        component_refs.append({
            "component_id": component_id,
            "event_ref": event_path,
            "event_sha256": digest_bytes(event_payload),
            "receipt_ref": receipt_path,
            "receipt_sha256": digest_bytes(receipt_payload),
        })
        hashes = receipt.get("hashes", {})
        component_states.append({
            "component_id": component_id,
            "subject_id": receipt.get("subject_id"),
            "event_id": receipt.get("event_id"),
            "event_ref": event_path,
            "receipt_ref": receipt_path,
            "authority_sha256": hashes.get("authority_sha256"),
            "facts_sha256": hashes.get("facts_sha256"),
            "artifact_sha256": hashes.get("artifact_sha256"),
        })

    aggregation = aggregate_maintenance_receipts(receipts)
    if not aggregation.get("execution_ok"):
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "component maintenance receipts failed same-event aggregation",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="five valid component receipts for one task/review",
            actual="; ".join(str(item) for item in aggregation.get("errors", [])),
            retryable=False,
            recovery_action="repair the component receipt or output ownership conflict and re-plan",
        )
    component_times = sorted({
        str(plan["component_event"].get("maintained_at"))
        for plan in component_plans.values()
        if isinstance(plan.get("component_event"), dict)
        and plan["component_event"].get("maintained_at")
    })
    maintained_at = (
        getattr(args, "maintained_at", None)
        or getattr(args, "reviewed_at", None)
        or (component_times[-1] if component_times else None)
    )
    if not isinstance(maintained_at, str) or not maintained_at.strip():
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "root maintenance event has no auditable time",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="--maintained-at, --reviewed-at, or a timestamped component event",
            actual=str(maintained_at),
            retryable=False,
            recovery_action="rerun with --maintained-at using a timezone-aware ISO-8601 value",
        )
    maintained_at = maintained_at.strip()
    try:
        parsed_root_time = datetime.fromisoformat(
            maintained_at.replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "root maintenance time is not valid ISO-8601",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="timezone-aware ISO-8601 maintained_at",
            actual=maintained_at,
            retryable=False,
            recovery_action="rerun with a valid --maintained-at timezone offset",
        ) from exc
    if parsed_root_time.tzinfo is None:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "root maintenance time must include a timezone",
            hash_type=None,
            conflict_object="pomaster-delivery-current-state",
            expected="timezone-aware ISO-8601 maintained_at",
            actual=maintained_at,
            retryable=False,
            recovery_action="rerun with a valid --maintained-at timezone offset",
        )

    root_state, root_state_payload = _load_optional(root, ROOT_MAINTENANCE_STATE)
    root_read_set: dict[str, str | None] = {
        ROOT_MAINTENANCE_STATE: (
            digest_bytes(root_state_payload) if root_state_payload is not None else None
        )
    }
    previous_root_event_id = (
        root_state.get("latest_event_id") if isinstance(root_state, dict) else None
    )
    root_orphans: list[str] = []
    if previous_root_event_id is None:
        root_orphans = detect_orphan_events(root, ROOT_EVENT_ROOT)
        if root_orphans and args.command != "takeover":
            raise orphan_events_error(
                subject_id="pomaster-delivery-current-state",
                state_path=ROOT_MAINTENANCE_STATE,
                event_root=ROOT_EVENT_ROOT,
                orphaned=root_orphans,
                takeover_command=_takeover_command(),
            )
    # F15 chain counters (PR-9): appended onto the maintenance state so the
    # checkpoint verifier can cross-check a checkpoint's cumulative count and
    # its claimed genesis against a transaction-protected projection.
    existing_chain_count = 0
    existing_chain_genesis: str | None = None
    existing_root_event: dict[str, Any] | None = None
    if isinstance(previous_root_event_id, str):
        existing_root_event = verify_event_chain(
            root, event_root=ROOT_EVENT_ROOT, latest_event_id=previous_root_event_id
        )
        current_event: dict[str, Any] | None = existing_root_event
        while isinstance(current_event, dict):
            existing_chain_count += 1
            current_id = current_event.get("event_id")
            if not isinstance(current_id, str):
                break
            existing_chain_genesis = current_id
            relative = f"{ROOT_EVENT_ROOT}/{current_id}.yaml"
            source = root.joinpath(*Path(relative).parts)
            root_read_set[relative] = (
                digest_bytes(source.read_bytes()) if source.is_file() else None
            )
            previous_id = current_event.get("previous_event_id")
            if not isinstance(previous_id, str):
                break
            previous_path = root.joinpath(
                *Path(f"{ROOT_EVENT_ROOT}/{previous_id}.yaml").parts
            )
            current_event = (
                json.loads(previous_path.read_text(encoding="utf-8"))
                if previous_path.is_file()
                else None
            )
    # PR-5 plan-phase decision lane (read-only): derive the seven-category
    # decision section (five states from F1 + BLOCKED) from the F6 report
    # (adopted verbatim when effective) and/or deterministic stack-baseline
    # revisit_triggers (PR-3 _trigger_matches reuse). This writes nothing and
    # never alters any existing classification or admission logic; a failure
    # degrades to an honest verdict_source=none section instead of blocking
    # maintenance.
    component_admissions = {
        component_id: str(plan["component_event"].get("event_type"))
        for component_id, plan in sorted(component_plans.items())
        if isinstance(plan.get("component_event"), dict)
        and isinstance(plan["component_event"].get("event_type"), str)
    }
    try:
        decision_plan = plan_maintenance_decision(
            root,
            task_id=args.task_id,
            review_range=args.review_range,
            explicit_requirement=(
                args.reason if getattr(args, "reason_explicit", False) else None
            ),
            component_admissions=component_admissions,
        )
    except (DecisionLaneError, OSError, UnicodeError, ValueError) as exc:
        decision_plan = {
            "schema_version": 1,
            "document_type": DECISION_DOCUMENT_TYPE,
            "task_id": args.task_id,
            "review_range": args.review_range,
            "phase": DECISION_PHASE,
            "vocabulary": [],
            "verdict": None,
            "verdict_source": "none",
            "development": None,
            "evidence": [],
            "admission": dict(sorted(component_admissions.items())),
            "permit": None,
            "routing": [],
            "unresolved": [],
            "notes": [f"decision lane degraded (read-only, non-blocking): {exc}"],
        }

    # PR-9 guard: a challenge event is a zero-write-intent observation that
    # only ever shares the six-tuple by coincidence; a normal maintain
    # transaction (empty component list included) must NEVER claim it as its
    # own - it appends AFTER the challenge tip instead, keeping the challenge's
    # provenance and the audit state projection authoritative.
    if (
        existing_root_event
        and not isinstance(existing_root_event.get("challenge"), dict)
        and existing_root_event.get("task_id") == args.task_id
        and existing_root_event.get("review_range") == args.review_range
        and existing_root_event.get("actor") == args.actor
        and existing_root_event.get("reason") == args.reason
        and existing_root_event.get("maintained_at") == maintained_at
        and existing_root_event.get("components") == sorted(
            component_refs, key=lambda item: item["component_id"]
        )
    ):
        root_event = existing_root_event
        root_event_path = f"{ROOT_EVENT_ROOT}/{root_event['event_id']}.yaml"
        root_event_payload = canonical(root_event)
        root_event_created = False
        # An intent-stable replay reuses the immutable event VERBATIM: the
        # projection (F14) derives from the event's own decision section, so a
        # replayed event_id keeps an idempotent, non-drifting projection. The
        # freshly computed section stays plan metadata only.
        event_decision = (
            root_event.get("decision")
            if isinstance(root_event.get("decision"), dict)
            else None
        )
        if (
            event_decision is None
            and decision_section_for_event(decision_plan) is not None
        ):
            decision_plan["notes"].append(
                "reused immutable event predates the decision lane; embedding "
                "requires a new maintenance intent (append-only)"
            )
    else:
        event_decision = decision_section_for_event(decision_plan)
        root_event = _root_event_envelope(
            task_id=args.task_id,
            review_range=args.review_range,
            actor=args.actor,
            reason=args.reason,
            maintained_at=maintained_at,
            previous_event_id=(
                previous_root_event_id if isinstance(previous_root_event_id, str) else None
            ),
            components=component_refs,
            decision=event_decision,
            orphaned_event_ids=root_orphans or None,
        )
        root_event_path, root_event_payload, root_event_created = ensure_immutable_event(
            root, event_root=ROOT_EVENT_ROOT, event=root_event
        )
        payloads[root_event_path] = root_event_payload

    decision_report: dict[str, Any] = {
        **decision_plan,
        "embedded_in_event": event_decision is not None,
        "event_verdict": (
            event_decision.get("verdict") if isinstance(event_decision, dict) else None
        ),
        "source_event_id": root_event["event_id"],
        "projection_path": DECISION_PROJECTION_PATH,
        "projection_written": None,
        "projection_warning": None,
    }

    root_current_state: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "pomaster-maintenance-current-state",
        "subject_id": "pomaster-delivery-current-state",
        "latest_event_id": root_event["event_id"],
        "latest_event_ref": root_event_path,
        "task_id": args.task_id,
        "review_range": args.review_range,
        "maintained_at": maintained_at,
        "component_states": sorted(component_states, key=lambda item: item["component_id"]),
        "aggregate_delivery_state": aggregation["delivery_state"],
        "delivery_state": aggregation["delivery_state"],
        "execution_ok": bool(aggregation["execution_ok"]),
        # F15 chain counters (PR-9): the checkpoint verifier cross-checks these
        # against any checkpoint's claims (count mismatch -> fail-closed full
        # re-verification).
        "cumulative_event_count": (
            existing_chain_count if not root_event_created else existing_chain_count + 1
        ),
        "genesis_event_id": (
            existing_chain_genesis if existing_chain_genesis is not None else root_event["event_id"]
        ),
    }
    root_current_state["observed_generation_sha256"] = digest_value(root_current_state)
    payloads[ROOT_MAINTENANCE_STATE] = canonical(root_current_state)
    return {
        "component_aggregate": aggregation,
        "root_event": root_event,
        "root_event_created": root_event_created,
        "root_current_state": root_current_state,
        "maintenance_decision": decision_report,
        "read_set_sha256": dict(sorted(root_read_set.items())),
    }


def _validate_challenge_time(value: str | None) -> str:
    """Challenge events carry no verified-evidence clock: --maintained-at is mandatory."""
    if value is None or not value.strip():
        raise PomasterError("arch-challenge requires an explicit timezone-aware --maintained-at")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PomasterError(f"--maintained-at is not valid ISO-8601: {text!r}") from exc
    if parsed.tzinfo is None:
        raise PomasterError("--maintained-at must include a timezone offset")
    return text


def _plan_arch_challenge(
    root: Path,
    args: argparse.Namespace,
) -> tuple[dict[str, bytes], dict[str, Any], dict[str, Any]]:
    """Plan a zero-write-intent arch-challenge event on the root maintenance chain.

    The ONLY payloads are the immutable event file and the audit maintenance
    state projection; no governance document, sidecar, or guide is touched.
    Reuse rule mirrors the maintain same_intent short-circuit with the
    challenge section folded into the comparison: a verbatim replay (same
    task/review/actor/reason/time AND identical challenge content) reuses the
    persisted tip, while two DIFFERENT challenges can never be collapsed even
    when their six-tuple collides. A later normal maintain transaction can
    never claim a challenge event as its own (its components list differs;
    a challenge carries an empty one).
    """

    evidence = validate_evidence(root, list(args.challenge_evidence))
    challenge_section = build_challenge_section(
        root=root,
        category=args.challenge_category,
        subject=args.challenge_subject,
        proposed_direction=args.challenge_direction,
        raised_by=args.raised_by_lane,
        evidence=evidence,
    )
    maintained_at = _validate_challenge_time(getattr(args, "maintained_at", None))

    state, _state_payload = _load_optional(root, ROOT_MAINTENANCE_STATE)
    previous_root_event_id = (
        state.get("latest_event_id") if isinstance(state, dict) else None
    )
    if previous_root_event_id is None:
        challenge_orphans = detect_orphan_events(root, ROOT_EVENT_ROOT)
        if challenge_orphans:
            raise orphan_events_error(
                subject_id="pomaster-delivery-current-state",
                state_path=ROOT_MAINTENANCE_STATE,
                event_root=ROOT_EVENT_ROOT,
                orphaned=challenge_orphans,
                takeover_command=_takeover_command(),
            )
    read_set: dict[str, str | None] = {
        ROOT_MAINTENANCE_STATE: digest_bytes(_state_payload) if _state_payload else None,
    }
    chain_genesis: str | None = None
    chain_count = 0
    tip_document: dict[str, Any] | None = None
    if isinstance(previous_root_event_id, str):
        verify_event_chain(
            root, event_root=ROOT_EVENT_ROOT, latest_event_id=previous_root_event_id
        )
        current: dict[str, Any] | None = json.loads(
            safe_root_event_path(root, previous_root_event_id).read_text(encoding="utf-8")
        ) if safe_root_event_path(root, previous_root_event_id).is_file() else None
        while isinstance(current, dict):
            chain_count += 1
            current_id = current.get("event_id")
            if not isinstance(current_id, str):
                break
            if chain_genesis is None:
                tip_document = current
            chain_genesis = current_id
            relative = f"{ROOT_EVENT_ROOT}/{current_id}.yaml"
            source = root.joinpath(*Path(relative).parts)
            read_set[relative] = digest_bytes(source.read_bytes()) if source.is_file() else None
            next_id = current.get("previous_event_id")
            current = (
                json.loads(safe_root_event_path(root, next_id).read_text(encoding="utf-8"))
                if isinstance(next_id, str) and safe_root_event_path(root, next_id).is_file()
                else None
            )
    for binding in evidence:
        source = root.joinpath(*Path(binding["path"]).parts)
        read_set[binding["path"]] = digest_bytes(source.read_bytes())

    # Same-intent replay check (six-tuple + full challenge section equality):
    # the replayed tip is reused VERBATIM so its event_id - and therefore its
    # idempotency - stays payload-stable across retries.
    six_tuple_match = isinstance(tip_document, dict) and all(
        tip_document.get(key) == value
        for key, value in {
            "task_id": args.task_id,
            "review_range": args.review_range,
            "actor": args.actor,
            "reason": args.reason,
            "maintained_at": maintained_at,
            "components": [],
        }.items()
    )
    reused_tip = bool(
        six_tuple_match
        and isinstance(tip_document, dict)
        and isinstance(tip_document.get("challenge"), dict)
        and tip_document["challenge"] == challenge_section
    )

    if reused_tip:
        assert tip_document is not None
        candidate = tip_document
        event_path = f"{ROOT_EVENT_ROOT}/{candidate['event_id']}.yaml"
        event_payload = canonical(candidate)
    else:
        candidate = _root_event_envelope(
            task_id=args.task_id,
            review_range=args.review_range,
            actor=args.actor,
            reason=args.reason,
            maintained_at=maintained_at,
            previous_event_id=(
                previous_root_event_id if isinstance(previous_root_event_id, str) else None
            ),
            components=[],
            challenge=challenge_section,
        )
        event_path, event_payload, _event_created = ensure_immutable_event(
            root, event_root=ROOT_EVENT_ROOT, event=candidate
        )

    count = chain_count if reused_tip else chain_count + 1
    genesis = chain_genesis or candidate["event_id"]
    root_current_state: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "pomaster-maintenance-current-state",
        "subject_id": "pomaster-delivery-current-state",
        "latest_event_id": candidate["event_id"],
        "latest_event_ref": event_path,
        "task_id": args.task_id,
        "review_range": args.review_range,
        "maintained_at": maintained_at,
        "component_states": [],
        "aggregate_delivery_state": "unchanged",
        "delivery_state": "challenge-recorded",
        "execution_ok": True,
        "write_intent": "none",
        "cumulative_event_count": count,
        "genesis_event_id": genesis,
    }
    root_current_state["observed_generation_sha256"] = digest_value(root_current_state)

    payloads: dict[str, bytes] = {
        event_path: event_payload,
        ROOT_MAINTENANCE_STATE: canonical(root_current_state),
    }
    metadata = {
        "arch_challenge": {
            "challenge_id": challenge_section["challenge_id"],
            "category": challenge_section["category"],
            "subject": challenge_section["subject"],
            "raised_by": challenge_section["raised_by"],
            "routing": challenge_section["routing"],
            "evidence": [dict(item) for item in evidence],
            "event_id": candidate["event_id"],
            "event_ref": event_path,
            "event_created": not reused_tip,
            "reuse_of_tip": bool(reused_tip),
            "write_intent": "none",
        },
        "root_event": candidate,
        "read_set_sha256": dict(sorted(read_set.items())),
    }
    return payloads, metadata, challenge_section


def safe_root_event_path(root: Path, event_id: str) -> Path:
    return root.joinpath(*Path(f"{ROOT_EVENT_ROOT}/{event_id}.yaml").parts)


def build_current_state(
    root: Path, task_id: str, review_range: str,
    *, overlay: dict[str, bytes] | None = None,
    latest_event_id: str | None = None,
    latest_event_ref: str | None = None,
    latest_maintained_at: str | None = None,
    implementation_origin_task_id: str | None = None,
    superseded_receipts: list[str] | None = None,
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
        "subject_id": FRONTEND_SUBJECT_ID,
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
        "implementation_origin_task_id": implementation_origin_task_id,
        "latest_event_id": latest_event_id,
        "latest_event_ref": latest_event_ref,
        "maintained_at": latest_maintained_at,
        "superseded_receipts": sorted(set(superseded_receipts or [])),
    }


def _validate_scope(args: argparse.Namespace) -> None:
    if not TASK_ID_RE.fullmatch(args.task_id):
        raise PomasterError("--task-id must be a stable task identifier")
    if not args.review_range.strip():
        raise PomasterError("--review-range must be non-empty")


def _looks_like_product_source(relative: str) -> bool:
    normalized = relative.replace("\\", "/").strip("/")
    path = Path(normalized)
    first = normalized.split("/", 1)[0].lower() if normalized else ""
    name = path.name.lower()
    return (
        path.suffix.lower() in PRODUCT_SOURCE_SUFFIXES
        or first in PRODUCT_SOURCE_ROOTS
        or name in PRODUCT_SOURCE_FILENAMES
        or name.startswith(("vite.config.", "next.config.", "nuxt.config."))
    )


def _classify_maintenance_components(args: argparse.Namespace) -> set[str]:
    reviewed_paths = [str(value).replace("\\", "/") for value in args.reviewed_path]
    if reviewed_paths:
        relevant: set[str] = set()
        for path in reviewed_paths:
            matched = False
            if path == "outputs/bp" or path.startswith("outputs/bp/") or path == BP_MANUAL_OUTPUT:
                relevant.add("what-bp-should-do")
                matched = True
            if (
                path == "outputs/frontend"
                or path.startswith("outputs/frontend/")
                or path.startswith("outputs/handoffs/frontend-to-")
                or path == ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
            ):
                relevant.add("what-frontend-coding-should-do")
                matched = True
            if (
                path == "outputs/backend"
                or path.startswith("outputs/backend/")
                or path.startswith("outputs/handoffs/backend-to-")
                or path.startswith(".trellis/spec/guides/backend/")
            ):
                relevant.add("what-backend-coding-should-do")
                matched = True
            if path == ".trellis/spec/frontend" or path.startswith(".trellis/spec/frontend/"):
                relevant.add("frontend-hard-spec")
                matched = True
            if path == ".trellis/spec/backend" or path.startswith(".trellis/spec/backend/"):
                relevant.add("backend-hard-spec")
                matched = True
            if not matched and _looks_like_product_source(path):
                if args.lane == "frontend":
                    relevant.add("what-frontend-coding-should-do")
                elif args.lane == "backend":
                    relevant.add("what-backend-coding-should-do")
                elif args.lane == "bp":
                    # Repository implementation is evidence for downstream
                    # lanes, never BP business authority.
                    continue
                elif args.lane == "all":
                    # An unowned repository coordinate is conservatively
                    # reviewed by both implementation lanes. Domain planners
                    # then fail closed if their evidence is incomplete.
                    relevant.update({
                        "what-frontend-coding-should-do",
                        "what-backend-coding-should-do",
                    })
        return relevant
    if args.lane == "all":
        return {
            "what-bp-should-do",
            "what-frontend-coding-should-do",
            "what-backend-coding-should-do",
        }
    if args.lane == "bp":
        return {"what-bp-should-do"}
    if args.lane == "backend":
        return {"what-backend-coding-should-do", "backend-hard-spec"}
    return {"what-frontend-coding-should-do"}


def _loaded_no_impact_receipt(
    component_id: str,
    *,
    task_id: str,
    review_range: str,
    reviewed_paths: list[str],
    reason: str,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "component_id": component_id,
        "task_id": task_id,
        "review_range": review_range,
        "load_state": "loaded",
        "decision": "no_relevant_impact",
        "reviewed_paths": reviewed_paths,
        "affected_stable_ids": [],
        "changed_outputs": [],
        "validations": ["relevance-classified-before-domain-admission"],
        "evidence": [],
        "reason": reason,
        "blockers": [],
    }


def _bp_component_plan(root: Path, args: argparse.Namespace) -> dict[str, Any]:
    if not args.reviewed_at:
        raise PomasterError("BP maintenance requires explicit --reviewed-at")
    publish_files, document = build_bp_publish_outputs(root)
    if (document.get("blueprint") or {}).get("artifact_state") != "published":
        # P2-12: a draft/compiled candidate maintains its own chain and never
        # writes the published pair; what changed are its working sources.
        changed_outputs = bp_candidate_changed_sources(root)
    else:
        changed_outputs = sorted(
            relative
            for relative, path in (
                (BP_BLUEPRINT_OUTPUT, root.joinpath(*Path(BP_BLUEPRINT_OUTPUT).parts)),
                (BP_MANUAL_OUTPUT, root.joinpath(*Path(BP_MANUAL_OUTPUT).parts)),
            )
            if not path.is_file() or path.read_bytes() != publish_files[path]
        )
    plan = plan_bp_maintenance(
        root,
        task_id=args.task_id,
        review_range=args.review_range,
        reviewed_at=args.reviewed_at,
        actor=args.actor,
        decision="changed" if changed_outputs else "already_current",
        reviewed_paths=(
            [
                path
                for path in args.reviewed_path
                if path == "outputs/bp"
                or path.startswith("outputs/bp/")
                or path == BP_MANUAL_OUTPUT
            ]
            or ["outputs/bp"]
        ),
        affected_ids=[],
        changed_outputs=changed_outputs,
        validations=["bp-machine-contract-valid", "bp-guide-byte-contract-current"],
        evidence=[f"review-range:{args.review_range}"],
        reason=args.reason,
        blockers=[],
        allow_rebind=args.command == "rebind",
        allow_takeover=args.command == "takeover",
        # A BP facts change is an evidence-advance: only an operator-stated
        # actor and reason may carry it (CLI defaults never do).
        actor_explicit=bool(getattr(args, "actor_explicit", False)),
        reason_explicit=bool(getattr(args, "reason_explicit", False)),
    )
    event_receipt_path = str(plan.get("event_receipt_path") or plan["receipt_path"])
    event_receipt_payload = bytes(plan.get("event_receipt_payload") or plan["receipt_payload"])
    return {
        "aggregate_receipt": plan["compatibility_receipt"],
        "component_event": plan["event"],
        "component_event_path": plan["event_path"],
        "component_event_payload": plan["event_payload"],
        "component_receipt_path": event_receipt_path,
        "component_receipt_payload": event_receipt_payload,
        "payloads": plan["payloads"],
        "read_set_sha256": plan["read_set_sha256"],
        "compatibility_receipt_path": plan["receipt_path"],
    }


def _backend_component_plan(root: Path, args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    gate_report = evaluate_backend_gates(root)
    early_blocked = [
        gate for gate in gate_report["blocked_gates"] if gate in ("B0", "B1", "B2")
    ]
    if early_blocked:
        raise BackendLifecycleError(
            f"backend gate evaluation blocked: {', '.join(early_blocked)}; "
            f"semantic_blockers: {'; '.join(gate_report['semantic_blockers'])}"
        )
    payloads, metadata = plan_backend_command(
        root,
        args.command if args.command in {"rebind", "takeover"} else "maintain",
        args.task_id,
        args.review_range,
        actor=args.actor,
        reason=args.reason,
        maintained_at=getattr(args, "maintained_at", None),
        actor_explicit=bool(getattr(args, "actor_explicit", False)),
        reason_explicit=bool(getattr(args, "reason_explicit", False)),
    )
    metadata["backend_gates"] = gate_report
    event_receipt_path = str(metadata.get("event_receipt_path") or metadata["receipt_path"])
    event_receipt_payload = bytes(
        metadata.get("event_receipt_payload") or metadata["receipt_payload"]
    )
    plan = {
        "aggregate_receipt": metadata["aggregate_receipt"],
        "component_event": metadata["event"],
        "component_event_path": metadata["event_path"],
        "component_event_payload": metadata["event_payload"],
        "component_receipt_path": event_receipt_path,
        "component_receipt_payload": event_receipt_payload,
        "payloads": payloads,
        "read_set_sha256": metadata["read_set_sha256"],
        "compatibility_receipt_path": metadata["receipt_path"],
    }
    return plan, metadata


def _plan(args: argparse.Namespace) -> tuple[dict[str, bytes], dict[str, Any]]:
    root = args.project_root.resolve()
    payloads: dict[str, bytes] = {}
    index_metadata: dict[str, Any] | None = None
    maintenance_metadata: dict[str, Any] = {}
    current_state: dict[str, Any] | None = None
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
        # Application-surface registry (GAP-POM-001). Opt-in via the project
        # manifest; blueprint-bound. The Page Spec coverage gate uses this as the
        # second denominator alongside Screen Blueprint pages.
        for rel_path, document in compile_application_surface(root).items():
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
    elif args.command in {"maintain", "closeout", "rebind", "takeover"}:
        relevant = _classify_maintenance_components(args)
        domain_components = relevant & {
            "what-bp-should-do",
            "what-frontend-coding-should-do",
            "what-backend-coding-should-do",
        }
        if args.command in {"rebind", "takeover"} and not domain_components:
            raise PomasterError(f"{args.command} requires a relevant living-manual component")
        if args.command == "closeout" and relevant != {"what-frontend-coding-should-do"}:
            raise PomasterError("root closeout currently requires a Frontend-only classified scope")

        component_plans: dict[str, dict[str, Any]] = {}
        combined_read_set: dict[str, str | None] = {}
        frontend_metadata: dict[str, Any] | None = None
        backend_metadata: dict[str, Any] | None = None

        if (
            "what-frontend-coding-should-do" in relevant
            and args.command in {"maintain", "rebind", "takeover"}
        ):
            # Validate the implementation-origin authority before deriving any
            # downstream scan/artifact diagnostics so an authority delta keeps
            # its stable REBIND_REQUIRED classification.
            _frontend_implementation_origin(
                root,
                payloads,
                allow_takeover=args.command == "takeover",
            )
            _plan_frontend_flow(root, args, payloads)
        if "what-frontend-coding-should-do" in relevant and args.command == "closeout":
            projected_lifecycle, domain_receipt, _component_receipt, closeout_error = _closeout_projection(
                root, args.task_id, args.review_range
            )
            if projected_lifecycle is None or domain_receipt is None:
                raise PomasterError(f"frontend lifecycle closeout projection failed: {closeout_error}")
            payloads[LIFECYCLE_PATH] = canonical(projected_lifecycle)
            payloads[f"{MAINTENANCE_RECEIPT_ROOT}/{args.task_id}.maintenance.yaml"] = canonical(domain_receipt)
        if "what-frontend-coding-should-do" in relevant:
            current_state, frontend_metadata = _plan_frontend_maintenance_event(
                root, args, payloads
            )
            component_plans["what-frontend-coding-should-do"] = frontend_metadata
            combined_read_set.update(frontend_metadata["read_set_sha256"])

        if "what-bp-should-do" in relevant:
            bp_plan = _bp_component_plan(root, args)
            for relative, value in bp_plan["payloads"].items():
                if relative in payloads and payloads[relative] != value:
                    raise MaintenanceError(
                        "MAINTAIN_CONTENT_CONFLICT",
                        "component planners produced different bytes for the same target",
                        hash_type="artifact_sha256",
                        conflict_object=relative,
                        expected=digest_bytes(payloads[relative]),
                        actual=digest_bytes(value),
                        retryable=False,
                        recovery_action="resolve output ownership before rerunning root maintenance",
                    )
                payloads[relative] = value
            component_plans["what-bp-should-do"] = bp_plan
            for relative, expected in bp_plan["read_set_sha256"].items():
                if relative in combined_read_set and combined_read_set[relative] != expected:
                    raise MaintenanceError(
                        "MAINTAIN_EVIDENCE_DRIFT",
                        "component planners observed different evidence bytes",
                        hash_type="facts_sha256",
                        conflict_object=relative,
                        expected=combined_read_set[relative],
                        actual=expected,
                        retryable=True,
                        recovery_action="rerun all component scans against one stable project snapshot",
                    )
                combined_read_set[relative] = expected

        if "what-backend-coding-should-do" in relevant:
            backend_plan, backend_metadata = _backend_component_plan(root, args)
            for relative, value in backend_plan["payloads"].items():
                if relative in payloads and payloads[relative] != value:
                    raise MaintenanceError(
                        "MAINTAIN_CONTENT_CONFLICT",
                        "component planners produced different bytes for the same target",
                        hash_type="artifact_sha256",
                        conflict_object=relative,
                        expected=digest_bytes(payloads[relative]),
                        actual=digest_bytes(value),
                        retryable=False,
                        recovery_action="resolve output ownership before rerunning root maintenance",
                    )
                payloads[relative] = value
            component_plans["what-backend-coding-should-do"] = backend_plan
            provider_receipt = backend_metadata.get("provider_receipt")
            if isinstance(provider_receipt, dict):
                component_plans["backend-hard-spec"] = {
                    "aggregate_receipt": provider_receipt,
                }
            backend_read_set = backend_plan["read_set_sha256"]
            if not isinstance(backend_read_set, dict):
                raise PomasterError("backend planner did not return an exact path read-set")
            for relative, expected in backend_read_set.items():
                if relative in combined_read_set and combined_read_set[relative] != expected:
                    raise MaintenanceError(
                        "MAINTAIN_EVIDENCE_DRIFT",
                        "component planners observed different evidence bytes",
                        hash_type="facts_sha256",
                        conflict_object=relative,
                        expected=combined_read_set[relative],
                        actual=expected,
                        retryable=True,
                        recovery_action="rerun all component scans against one stable project snapshot",
                    )
                combined_read_set[relative] = expected

        for provider_id, prefix in (
            ("frontend-hard-spec", ".trellis/spec/frontend"),
            ("backend-hard-spec", ".trellis/spec/backend"),
        ):
            if provider_id in relevant and provider_id not in component_plans:
                component_plans[provider_id] = {
                    "aggregate_receipt": _loaded_no_impact_receipt(
                        provider_id,
                        task_id=args.task_id,
                        review_range=args.review_range,
                        reviewed_paths=[
                            path for path in args.reviewed_path if path.startswith(prefix)
                        ] or [prefix],
                        reason="provider path classified; provider authority is maintained by governance sync",
                    )
                }

        root_metadata = _plan_root_maintenance_event(
            root,
            args,
            payloads,
            component_plans,
        )
        for relative, expected in root_metadata["read_set_sha256"].items():
            if relative in combined_read_set and combined_read_set[relative] != expected:
                raise MaintenanceError(
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "root and component planners observed different evidence bytes",
                    hash_type="event_sha256",
                    conflict_object=relative,
                    expected=combined_read_set[relative],
                    actual=expected,
                    retryable=True,
                    recovery_action="rerun all planners against one stable project snapshot",
                )
            combined_read_set[relative] = expected
        # Bind every write target to the bytes observed while this plan was
        # assembled, including newly-created immutable events and aggregate
        # current-state.  commit() uses these values as target CAS baselines.
        for relative in sorted(payloads):
            target = root.joinpath(*Path(relative).parts)
            expected = digest_bytes(target.read_bytes()) if target.is_file() else None
            # A component may describe the candidate bytes of one of its own
            # outputs in its evidence bundle.  The root target CAS must instead
            # retain the pre-plan persisted bytes (or absence) as its baseline.
            combined_read_set[relative] = expected
        if current_state is None:
            current_state = root_metadata["root_current_state"]
        if frontend_metadata is not None:
            frontend_metadata.pop("component_event_payload", None)
            frontend_metadata.pop("component_receipt_payload", None)
        maintenance_metadata = {
            **(frontend_metadata or {}),
            **root_metadata,
            "relevant_components": sorted(relevant),
            "read_set_sha256": combined_read_set,
        }
        if backend_metadata is not None:
            maintenance_metadata["backend_current_state"] = backend_metadata["current_state"]
    else:
        current_state = build_current_state(root, args.task_id, args.review_range, overlay=payloads)
        payloads[STATE_PATH] = canonical(current_state)

    if current_state is None:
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
    metadata: dict[str, Any] = {
        "current_state": current_state,
        "source_generation_sha256": source_generation,
        **maintenance_metadata,
    }
    if index_metadata is not None:
        metadata["index_compilation"] = index_metadata
    return payloads, metadata


def _finalize_decision_projection(
    root: Path, metadata: dict[str, Any], *, confirm: bool
) -> None:
    """Write the F14 decision projection at transaction finalization (PR-5).

    Called AFTER ``commit()`` on confirmed runs whose root event carries a
    decision section. The projection is a derived artifact replayable from the
    immutable event chain, so any failure is recorded as a warning on the
    ``maintenance_decision`` report and never blocks the committed transaction.
    """

    decision_report = metadata.get("maintenance_decision")
    if not (
        confirm
        and isinstance(decision_report, dict)
        and decision_report.get("embedded_in_event")
    ):
        return
    try:
        projection = build_decision_projection(metadata["root_event"])
        write_result = write_decision_projection(root, projection)
        decision_report["projection_written"] = bool(write_result.get("written"))
        consistency = verify_decision_projection(root)
        if not consistency.get("ok"):
            decision_report["projection_warning"] = (
                "decision projection failed its consistency check: "
                + "; ".join(consistency.get("errors", []))
            )
    except Exception as exc:  # noqa: BLE001 - derived artifact, never blocking
        decision_report["projection_written"] = False
        decision_report["projection_warning"] = (
            f"decision projection write failed (transaction unaffected, "
            f"projection is regenerable): {exc}"
        )


def run_arch_challenge_command(root: Path, args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Submit (transactional) or query (read-only) Architecture Challenges."""

    if getattr(args, "list_only", False):
        state, _payload = _load_optional(root, ROOT_MAINTENANCE_STATE)
        latest = state.get("latest_event_id") if isinstance(state, dict) else None
        events = collect_chain_events(
            root, event_root=ROOT_EVENT_ROOT, latest_event_id=latest
        )
        challenges = [
            {
                "challenge_id": event["challenge"]["challenge_id"],
                "category": event["challenge"]["category"],
                "subject": event["challenge"]["subject"],
                "raised_by": event["challenge"]["raised_by"],
                "routing": event["challenge"]["routing"],
                "evidence": event["challenge"]["evidence"],
                "task_id": event.get("task_id"),
                "maintained_at": event.get("maintained_at"),
                "event_id": event["event_id"],
            }
            for event in reversed(events)
            if isinstance(event.get("challenge"), dict)
            and (
                args.challenge_category is None
                or event["challenge"].get("category") == args.challenge_category
            )
            and (
                args.raised_by_lane is None
                or event["challenge"].get("raised_by") == args.raised_by_lane
            )
        ]
        return {
            "ok": True,
            "list_only": True,
            "chain_tip_event_id": latest,
            "count": len(challenges),
            "challenges": challenges,
        }, 0

    missing = [
        label
        for label, value in (
            ("--category", args.challenge_category),
            ("--subject", args.challenge_subject),
            ("--proposed-direction", args.challenge_direction),
            ("--evidence", args.challenge_evidence or None),
            ("--raised-by-lane", args.raised_by_lane),
        )
        if value in (None, "", [])
    ]
    if missing:
        raise PomasterError(f"arch-challenge submission requires: {', '.join(missing)}")
    if not args.reason_explicit:
        raise PomasterError(
            "arch-challenge requires an explicit --reason (the challenge justification "
            "rides the immutable event provenance)"
        )
    _validate_scope(args)
    payloads, metadata, _section = _plan_arch_challenge(root, args)
    changed = [
        path for path, payload in sorted(payloads.items())
        if not root.joinpath(*Path(path).parts).is_file()
        or root.joinpath(*Path(path).parts).read_bytes() != payload
    ]
    transaction = (
        commit(
            root, task_id=args.task_id, review_range=args.review_range,
            payloads=payloads,
            source_generation_sha256=digest_value({
                "task_id": args.task_id,
                "review_range": args.review_range,
                "outputs": [
                    {"path": path, "sha256": digest_bytes(payload)}
                    for path, payload in sorted(payloads.items())
                ],
            }),
            read_set_sha256=metadata["read_set_sha256"],
        )
        if args.confirm else {
            "committed": False,
            "decision": "already_current" if not changed else "changed",
            "changed_outputs": changed,
        }
    )
    report = {
        "ok": True,
        "dry_run": not args.confirm,
        "execution_ok": True,
        "delivery_state": "unchanged",
        "write_intent": "none",
        "valid_command_example": (
            f"python pomaster/scripts/pomaster.py --project-root . --task-id {args.task_id} "
            f"--review-range {args.review_range} --maintained-at <tz-aware-ISO> --confirm arch-challenge"
        ),
        **transaction,
        **{key: value for key, value in metadata.items() if key != "read_set_sha256"},
    }
    return report, 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    parser.add_argument(
        "--lane",
        choices=("frontend", "backend", "bp", "all", "architect", "designer", "documenter"),
        default="frontend",
        help="Lifecycle lane; frontend remains the backward-compatible default",
    )
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--actor", help="Maintenance actor; required explicitly for rebind/takeover.")
    parser.add_argument("--reason", help="Maintenance reason; required explicitly for rebind/takeover.")
    parser.add_argument(
        "--reviewed-path",
        action="append",
        default=[],
        help="Project-relative path used for read-only component relevance classification.",
    )
    parser.add_argument(
        "--reviewed-at",
        help="Timezone-aware BP review time; required when BP is a relevant component.",
    )
    parser.add_argument(
        "--maintained-at",
        help="Stable timezone-aware Frontend reconciliation time; defaults to verified evidence time.",
    )
    parser.add_argument(
        "--frontend-verification-evidence",
        type=Path,
        help="Project-local explicit evidence for a changed Frontend scan.",
    )
    parser.add_argument(
        "--frontend-route-entry",
        action="append",
        default=[],
        help="Production Frontend route entry; defaults to the prior verified content-truth coverage.",
    )
    parser.add_argument(
        "--frontend-content-evidence",
        type=Path,
        help="Project-local explicit semantic/source evidence for current UI content.",
    )
    parser.add_argument(
        "--frontend-max-files",
        type=int,
        default=2000,
        help="Fail-closed maximum number of files for the Frontend maintenance scan.",
    )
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
    for name in (
        "prepare", "maintain", "closeout", "rebind", "takeover",
        "status", "recover", "semantic-completeness",
    ):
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
    challenge_parser = sub.add_parser("arch-challenge")
    challenge_parser.add_argument("--list", dest="list_only", action="store_true")
    challenge_parser.add_argument(
        "--category", dest="challenge_category", default=None,
        choices=list(CHALLENGE_CATEGORIES),
    )
    challenge_parser.add_argument("--subject", dest="challenge_subject", default=None)
    challenge_parser.add_argument(
        "--proposed-direction", dest="challenge_direction", default=None
    )
    challenge_parser.add_argument(
        "--evidence",
        action="append",
        dest="challenge_evidence",
        default=[],
        help="Project-local evidence file reference; repeatable, at least one required",
    )
    challenge_parser.add_argument(
        "--raised-by-lane", choices=list(CHALLENGE_LANES), default=None
    )
    args = parser.parse_args(argv)
    if args.command in {"rebind", "takeover"} and (
        not args.actor or not args.actor.strip() or not args.reason or not args.reason.strip()
    ):
        parser.error(f"{args.command} requires explicit --actor and --reason")
    args.actor_explicit = bool((args.actor or "").strip()) and not is_default_actor(args.actor)
    args.actor = (args.actor or f"trellis-task:{args.task_id}").strip()
    args.reason_explicit = bool((args.reason or "").strip())
    args.reason = (args.reason or "maintain current verified delivery facts").strip()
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
        if args.command == "arch-challenge":
            # Any lane may raise a challenge (S9); the global --lane gate for
            # architect/designer/documenter never applies to this entrypoint.
            report_payload, exit_code = run_arch_challenge_command(root, args)
            print(json.dumps(report_payload, ensure_ascii=False, indent=2, sort_keys=True))
            return exit_code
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
        if args.lane == "backend" and args.command not in {"maintain", "rebind", "takeover"}:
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
            if args.lane in {"bp", "all"}:
                persisted, persisted_bytes = _load_optional(root, ROOT_MAINTENANCE_STATE)
                latest = persisted.get("latest_event_id") if isinstance(persisted, dict) else None
                if isinstance(latest, str):
                    verify_event_chain(
                        root,
                        event_root=ROOT_EVENT_ROOT,
                        latest_event_id=latest,
                    )
                response = {
                    "ok": True,
                    "dry_run": True,
                    "decision": (
                        "current"
                        if isinstance(persisted, dict) and persisted_bytes == canonical(persisted)
                        else "missing" if persisted is None else "stale"
                    ),
                    "current_state": persisted,
                    "active_journals": [
                        path.relative_to(root).as_posix() for path in active_journals(root)
                    ],
                }
                print(json.dumps(response, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            persisted, persisted_bytes = _load_optional(root, STATE_PATH)
            current = build_current_state(
                root,
                args.task_id,
                args.review_range,
                latest_event_id=(persisted or {}).get("latest_event_id"),
                latest_event_ref=(persisted or {}).get("latest_event_ref"),
                latest_maintained_at=(persisted or {}).get("maintained_at"),
                implementation_origin_task_id=(persisted or {}).get(
                    "implementation_origin_task_id"
                ),
                superseded_receipts=list((persisted or {}).get("superseded_receipts", [])),
            )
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
                read_set_sha256=metadata.get("read_set_sha256"),
            )
            if args.confirm else {
                "committed": False,
                "decision": "already_current" if not changed else "changed",
                "changed_outputs": changed,
            }
        )
        # F14 decision projection (PRD ch.10): written at transaction
        # finalization, AFTER commit() - the projection is a derived artifact
        # replayable from the immutable event chain, so a write failure must
        # never block or invalidate the committed transaction (warning only).
        _finalize_decision_projection(root, metadata, confirm=args.confirm)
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
            "session_gap_reminders": _session_gap_reminders(root),
            **transaction,
            **metadata,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (
        PomasterError,
        BackendLifecycleError,
        BpContractError,
        TransactionError,
        DeliveryTruthError,
        CompileIndexError,
        OSError,
        UnicodeError,
        ValueError,
        KeyError,
    ) as exc:
        stable_error = exc.as_dict() if isinstance(exc, MaintenanceError) else None
        print(json.dumps({
            "ok": False,
            "dry_run": not args.confirm,
            "execution_ok": False,
            "committed": False,
            "delivery_state": "unknown",
            "errors": [str(exc)],
            "error": stable_error,
            "valid_command_example": (
                "python pomaster/scripts/pomaster.py --project-root . --task-id TASK-ID "
                "--review-range BASE..HEAD --confirm prepare"
            ),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    except Exception as exc:
        # Unanticipated internal error (e.g. interface drift). Wrap as a
        # structured internal_error so CI/agents get stable JSON + exit code 2
        # instead of a raw traceback masquerading as a business gate failure.
        # error_type is preserved so interface drift stays identifiable and is
        # NOT masked by this broad catch.
        print(json.dumps({
            "ok": False,
            "dry_run": not args.confirm,
            "execution_ok": False,
            "committed": False,
            "delivery_state": "unknown",
            "errors": [str(exc)],
            "error": {
                "error_type": type(exc).__name__,
                "error": str(exc),
                "classification": "internal_error",
            },
            "valid_command_example": (
                "python pomaster/scripts/pomaster.py --project-root . --task-id TASK-ID "
                "--review-range BASE..HEAD --confirm prepare"
            ),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 2


if __name__ == "__main__":
    sys.exit(main())
