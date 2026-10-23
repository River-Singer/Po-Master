#!/usr/bin/env python3
"""Shared, standard-library BP blueprint machine-contract implementation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

POMASTER_SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
if str(POMASTER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(POMASTER_SCRIPTS))

from pomaster_transaction import (  # noqa: E402
    MaintenanceError,
    build_maintenance_event,
    detect_orphan_events,
    ensure_immutable_event,
    event_id as maintenance_event_id,
    orphan_events_error,
    verify_event_chain,
)
from content_rejudge import (  # noqa: E402
    GateContext,
    GateRegistry,
    GateSpec,
    run as run_content_gates,
    to_rejudge,
)
from legal_advance import (  # noqa: E402
    DEFAULT_FINGERPRINT_VERSIONS,
    anchor_of,
    build_advance,
    check_fingerprint_versions,
    judge_boundary,
    semantic_fingerprint,
    validate_advance,
    verify_approval_binding,
)

ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
STATUS_FIELDS = (
    "coverage_status",
    "evidence_status",
    "applicability",
    "maturity",
    "approval_state",
    "effective_state",
)
STATUS_VALUES = {
    "coverage_status": {"missing", "partial", "complete"},
    "evidence_status": {
        "unsupported", "reported", "documented", "corroborated", "confirmed", "inferred", "conflicting"
    },
    "applicability": {"required", "conditional", "not_applicable", "deferred", "out_of_scope"},
    "maturity": {"discovery", "blueprint", "functional_design", "dev_ready", "accepted"},
    "approval_state": {"draft", "pending_review", "reviewed", "approved", "rejected", "superseded"},
    "effective_state": {"not_effective", "effective", "expired", "withdrawn"},
}
# Artifact lifecycle (draft -> compiled -> published), separate from the
# claim-level six-dimensional STATUS_VALUES: it tracks the blueprint document's
# own lifecycle, not a claim's business status. DEF-POM-004: decoupling
# artifact_state from approval_state/effective_state lets a candidate blueprint
# be legally compiled as pending_review/not_effective instead of forging
# approved/effective ("compile-as-approval").
ARTIFACT_STATES = ("draft", "compiled", "published")
SEMANTIC_COLLECTIONS = {
    "modules",
    "actors",
    "goals",
    "triggers",
    "contexts",
    "objects",
    "actions",
    "preconditions",
    "rules",
    "states",
    "authorities",
    "side_effects",
    "failures",
    "permissions",
    "audits",
    "volumes",
    "acceptances",
    "processes",
    "capability_scopes",
    "platform_constraints",
    "work_environment_constraints",
    "external_system_expectations",
}
FORBIDDEN_KEYS = {
    "page", "pages", "page_contract", "page_contracts", "route", "routes", "route_path",
    "layout", "layouts", "layout_regions", "information_architecture", "visual_hierarchy", "field_groups",
    "ui", "uiux", "ui_state", "ui_states", "request_state", "request_states", "edit_state", "edit_states",
    "mode_state", "mode_states", "responsive_behavior", "keyboard_accessibility", "form", "forms",
    "frontend_readiness", "backend_readiness", "technical_readiness", "ui_acceptance",
    "api", "apis", "api_operation", "api_operations", "api_contract", "api_contracts", "endpoint", "endpoints",
    "http_method", "http_status", "request_schema", "response_schema", "request_fields", "response_fields",
    "transport", "transport_contract", "transport_contracts", "protocol", "idempotency", "retry_strategy",
    "code", "code_coordinate", "code_coordinates", "repository_coordinate", "repository_coordinates",
    "file_path", "symbol", "line_start", "line_end", "blob_hash", "commit_hash",
    "physical_table", "physical_tables", "database_table", "database_tables", "table_name", "column_name",
    "columns", "primary_key", "foreign_key", "indexes", "sql_type", "orm_model",
}
FORBIDDEN_ID_PREFIXES = ("PAGE-", "ROUTE-", "UI-", "API-", "ENDPOINT-", "CODE-", "FILE-", "TABLE-", "DB-")
WORKING_FILES = {
    "source-register": "outputs/bp/00_input/source-register.yaml",
    "background-card": "outputs/bp/10_working/01_background-card.yaml",
    "claim-register": "outputs/bp/10_working/02_claim-register.yaml",
    "business-semantic-model": "outputs/bp/10_working/03_business-semantic-model.yaml",
    "gap-conflict-register": "outputs/bp/10_working/04_gap-conflict-register.yaml",
    "decision-register": "outputs/bp/10_working/05_decision-register.yaml",
    "business-traceability-graph": "outputs/bp/10_working/06_traceability-graph.yaml",
    "business-readiness": "outputs/bp/10_working/07_business-readiness.yaml",
}
BLUEPRINT_OUTPUT = "outputs/bp/30_publish/bp-blueprint.yaml"
MANUAL_OUTPUT = ".trellis/spec/guides/product/BP-BLUEPRINT.md"
LEGACY_MANUAL_OUTPUT = "outputs/bp/BP-BLUEPRINT.md"
RECEIPT_OUTPUT = "outputs/bp/30_publish/bp-maintenance-receipt.yaml"
APPROVAL_RECEIPT_OUTPUT = "outputs/bp/30_publish/bp-approval-receipt.yaml"
EVENT_ROOT = "outputs/bp/30_publish/maintenance-events"
SUBJECT_ID = "bp-blueprint"
# P2-12: a draft/compiled candidate keeps its own chain; it never touches the published pair.
CANDIDATE_SUBJECT_ID = "bp-blueprint-candidate"
CANDIDATE_EVENT_ROOT = "outputs/bp/20_candidate/maintenance-events"
CANDIDATE_RECEIPT_OUTPUT = "outputs/bp/20_candidate/bp-candidate-maintenance-receipt.yaml"
PUBLISHED_LANE = {"subject_id": SUBJECT_ID, "event_root": EVENT_ROOT, "receipt_output": RECEIPT_OUTPUT}
CANDIDATE_LANE = {
    "subject_id": CANDIDATE_SUBJECT_ID,
    "event_root": CANDIDATE_EVENT_ROOT,
    "receipt_output": CANDIDATE_RECEIPT_OUTPUT,
}
MARKER = "<!-- POMASTER-GENERATED: BP-BLUEPRINT-V1; DO NOT EDIT -->"
# Guide renderer versions, oldest first.  bp-guide/1 predates the Renderer
# line; a guide is trusted when it is the deterministic output of the renderer
# it declares, so a renderer upgrade is provenance, never a takeover.
GUIDE_RENDERERS = ("bp-guide/1", "bp-guide/2")
GUIDE_RENDERER = "bp-guide/2"
RENDERER_RE = re.compile(r"<!-- Renderer: ([^\s]+) -->")
SOURCE_DIGEST_RE = re.compile(r"<!-- Source-Digest: ([0-9a-f]{64}) -->")
BODY_DIGEST_RE = re.compile(r"<!-- Body-SHA256: ([0-9a-f]{64}) -->")


class ContractError(ValueError):
    def __init__(self, errors: str | Iterable[str]):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read JSON-compatible YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"document root must be an object: {path}")
    return value


def normalize_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def stable_id(value: Any, location: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ContractError(f"{location} must be a stable uppercase ID")
    return value


def id_list(value: Any, location: str, *, allow_empty: bool = False) -> list[str]:
    """Strict by default: an empty list fails unless the caller declares ``allow_empty=True``."""

    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractError(f"{location} must be {'a ' if allow_empty else 'a non-empty '}stable-ID list")
    result = [stable_id(item, f"{location}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ContractError(f"{location} contains duplicate IDs")
    return result


def require_text(record: dict[str, Any], key: str, location: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{location}.{key} must be non-empty text")
    return value


def iso_time(value: Any, location: str) -> str:
    if not isinstance(value, str):
        raise ContractError(f"{location} must be timezone-aware ISO-8601")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"{location} must be timezone-aware ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ContractError(f"{location} must be timezone-aware ISO-8601")
    return value


def safe_relative(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ContractError(f"{location} must be a repository-relative POSIX path")
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or "." in pure.parts:
        raise ContractError(f"{location} must be a repository-relative POSIX path")
    return pure.as_posix()


def project_path(root: Path, relative: str, allowed_roots: Iterable[str]) -> tuple[Path, str]:
    rel = safe_relative(relative, "output path")
    if not any(rel == prefix or rel.startswith(prefix.rstrip("/") + "/") for prefix in allowed_roots):
        raise ContractError(f"output path is outside BP-owned roots: {rel}")
    resolved_root = root.resolve()
    target = resolved_root.joinpath(*PurePosixPath(rel).parts)
    try:
        target.resolve(strict=False).relative_to(resolved_root)
    except ValueError as exc:
        raise ContractError(f"output path escapes project root: {rel}") from exc
    return target, rel


def validate_base(document: dict[str, Any], document_type: str, location: str) -> None:
    if document.get("schema_version") != 1 or document.get("document_type") != document_type:
        raise ContractError(f"{location} must be schema_version=1 {document_type}")
    if document.get("authority") != "bp-owner":
        raise ContractError(f"{location}.authority must be bp-owner")


def validate_status(record: dict[str, Any], location: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for field in STATUS_FIELDS:
        value = record.get(field)
        if value not in STATUS_VALUES[field]:
            raise ContractError(f"{location}.{field} is invalid")
        result[field] = value
    refs = id_list(record.get("evidence_refs"), f"{location}.evidence_refs")
    if result["applicability"] == "conditional" and not record.get("applicability_condition"):
        raise ContractError(f"{location}.applicability_condition is required for conditional applicability")
    if result["applicability"] == "not_applicable" and not refs:
        raise ContractError(f"{location}.not_applicable requires evidence")
    return result


def validate_forbidden(value: Any, location: str = "document") -> None:
    errors: list[str] = []

    def walk(item: Any, pointer: str) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                normalized = normalize_key(str(key))
                if normalized in FORBIDDEN_KEYS:
                    errors.append(f"{pointer}.{key} is Frontend/API/code/physical-data owned")
                walk(child, f"{pointer}.{key}")
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, f"{pointer}[{index}]")

    walk(value, location)
    if errors:
        raise ContractError(errors)


def validate_all_ids(value: Any, location: str) -> set[str]:
    seen: set[str] = set()

    def walk(item: Any, pointer: str) -> None:
        if isinstance(item, dict):
            if "id" in item:
                identity = stable_id(item["id"], f"{pointer}.id")
                if identity in seen:
                    raise ContractError(f"duplicate semantic ID: {identity}")
                if identity.startswith(FORBIDDEN_ID_PREFIXES):
                    raise ContractError(f"{pointer}.id uses a downstream-owned prefix: {identity}")
                seen.add(identity)
            for key, child in item.items():
                walk(child, f"{pointer}.{key}")
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, f"{pointer}[{index}]")

    walk(value, location)
    return seen


def _records(value: Any, location: str, *, allow_empty: bool = False) -> list[dict[str, Any]]:
    """Strict by default: an empty list fails unless the caller declares ``allow_empty=True``."""

    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractError(f"{location} must be {'an ' if allow_empty else 'a non-empty '}object list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ContractError(f"{location}[{index}] must be an object")
        result.append(item)
    return result


def validate_source_register(document: dict[str, Any]) -> tuple[set[str], set[str]]:
    validate_base(document, "source-register", "source-register")
    sources = _records(document.get("sources"), "source-register.sources")
    source_ids: set[str] = set()
    evidence_ids: set[str] = set()
    for index, source in enumerate(sources):
        location = f"source-register.sources[{index}]"
        identity = stable_id(source.get("id"), f"{location}.id")
        if identity in source_ids:
            raise ContractError(f"duplicate source ID: {identity}")
        source_ids.add(identity)
        require_text(source, "source_type", location)
        safe_relative(source.get("source_ref"), f"{location}.source_ref")
        evidence = _records(source.get("evidence"), f"{location}.evidence")
        for evidence_index, item in enumerate(evidence):
            evidence_location = f"{location}.evidence[{evidence_index}]"
            evidence_id = stable_id(item.get("id"), f"{evidence_location}.id")
            if evidence_id in evidence_ids:
                raise ContractError(f"duplicate evidence ID: {evidence_id}")
            evidence_ids.add(evidence_id)
            require_text(item, "locator", evidence_location)
            require_text(item, "summary", evidence_location)
    return source_ids, evidence_ids


def _enforce_artifact_state(blueprint: dict[str, Any], location: str) -> None:
    """Validate blueprint artifact lifecycle and its coupling to approval/effective state.

    DEF-POM-004: artifact_state (draft/compiled/published) is decoupled from
    approval_state/effective_state. Only ``published`` requires approved+effective;
    ``compiled`` allows a candidate to be pending_review/not_effective so a
    blueprint can be legally compiled before business approval instead of forging
    approved/effective. A compiled blueprint must NOT self-claim approved/effective
    -- only an approval receipt (PR4) can promote it to published. ``draft`` is
    unconstrained.
    """
    artifact_state = blueprint.get("artifact_state")
    if artifact_state not in ARTIFACT_STATES:
        raise ContractError(
            f"{location}.artifact_state must be one of {list(ARTIFACT_STATES)}, got {artifact_state!r}"
        )
    approval_state = blueprint.get("approval_state")
    effective_state = blueprint.get("effective_state")
    if artifact_state == "published":
        if approval_state != "approved" or effective_state != "effective":
            raise ContractError(
                f"{location} with artifact_state=published must be approved and effective"
            )
    elif artifact_state == "compiled":
        if approval_state == "approved":
            raise ContractError(
                f"{location} with artifact_state=compiled must not claim approval_state=approved; publish via an approval receipt instead"
            )
        if effective_state == "effective":
            raise ContractError(
                f"{location} with artifact_state=compiled must not claim effective_state=effective; publish via an approval receipt instead"
            )


APPROVAL_RECEIPT_SCHEMA_VERSION = 2
BLUEPRINT_SEMANTIC_PROFILE = "bp-blueprint/2"


def blueprint_semantic_sha256(document: dict[str, Any]) -> str:
    """Semantic identity of a blueprint: the canonical payload minus document lifecycle.

    Strips ``blueprint.{sha256, artifact_state, approval_state, effective_state,
    issued_at}`` and ``provenance.working_sources`` (legal-advance profile
    ``bp-blueprint`` v2), so a compiled candidate and its promoted published form
    share one approval while any business change produces a new identity.
    """

    return semantic_fingerprint("bp-blueprint", document, version=2)


def validate_approval_receipt(document: dict[str, Any]) -> None:
    """Validate a BP approval receipt (DEF-POM-004, BP-01).

    A receipt records an approval/promotion event -- it does NOT execute the
    transition. Schema 2 binds the approver authority to the blueprint's
    *semantic* fingerprint (``blueprint_semantic_sha256``); the raw
    ``blueprint_sha256`` / ``blueprint_artifact_sha256`` remain as transport
    evidence. Schema 1 receipts (raw bytes only) still validate structurally but
    can no longer authorize anything: ``verify_approval_receipt`` treats them as
    undecidable and asks for a re-issue.
    Mirrors the APR record shape documented in approval-and-effectiveness.md.
    """
    schema_version = document.get("schema_version")
    if schema_version not in (1, APPROVAL_RECEIPT_SCHEMA_VERSION) or document.get("document_type") != "bp-approval-receipt":
        raise ContractError("bp-approval-receipt must be schema_version=1|2 bp-approval-receipt")
    if document.get("authority") != "bp-owner":
        raise ContractError("bp-approval-receipt.authority must be bp-owner")
    stable_id(document.get("approval_id"), "bp-approval-receipt.approval_id")
    if not str(document.get("approval_id", "")).startswith("APR-"):
        raise ContractError("bp-approval-receipt.approval_id must start with APR-")
    require_text(document, "blueprint_id", "bp-approval-receipt.blueprint_id")
    require_text(document, "blueprint_version", "bp-approval-receipt.blueprint_version")
    if not SHA256_RE.fullmatch(str(document.get("blueprint_sha256", ""))):
        raise ContractError("bp-approval-receipt.blueprint_sha256 must be a 64-hex sha256")
    if not SHA256_RE.fullmatch(str(document.get("blueprint_artifact_sha256", ""))):
        raise ContractError("bp-approval-receipt.blueprint_artifact_sha256 must be a 64-hex sha256")
    require_text(document, "approver_authority", "bp-approval-receipt.approver_authority")
    require_text(document, "approver_ref", "bp-approval-receipt.approver_ref")
    id_list(document.get("scope_ids"), "bp-approval-receipt.scope_ids")
    if document.get("decision") != "approved":
        raise ContractError("bp-approval-receipt.decision must be approved")
    iso_time(document.get("approved_at"), "bp-approval-receipt.approved_at")
    iso_time(document.get("effective_from"), "bp-approval-receipt.effective_from")
    id_list(document.get("supersedes"), "bp-approval-receipt.supersedes", allow_empty=True)
    id_list(document.get("evidence_refs"), "bp-approval-receipt.evidence_refs")
    if schema_version == APPROVAL_RECEIPT_SCHEMA_VERSION:
        if not SHA256_RE.fullmatch(str(document.get("blueprint_semantic_sha256", ""))):
            raise ContractError("bp-approval-receipt.blueprint_semantic_sha256 must be a 64-hex sha256")
        if document.get("semantic_profile") != BLUEPRINT_SEMANTIC_PROFILE:
            raise ContractError(f"bp-approval-receipt.semantic_profile must be {BLUEPRINT_SEMANTIC_PROFILE}")
        retroactive = document.get("retroactive", False)
        if not isinstance(retroactive, bool):
            raise ContractError("bp-approval-receipt.retroactive must be a boolean")
        if retroactive:
            require_text(document, "retroactive_reason", "bp-approval-receipt")


def approval_receipt_command(document: dict[str, Any] | None = None, *, retroactive: bool) -> str:
    """Copy-pasteable command that (re)issues an approval receipt for the current candidate."""

    scope_args = " ".join(
        f"--scope-id {scope}" for scope in sorted((document or {}).get("scope_ids") or ["<SCOPE-ID>"])
    )
    parts = [
        "python <pomaster>/components/what-bp-should-do/original/scripts/emit_bp_approval_receipt.py",
        "--project-root .",
        "--approval-id APR-<ID>",
        '--approver-authority "<role>"',
        '--approver-ref "<approval record>"',
        scope_args,
        "--evidence <EVIDENCE-ID>",
        "--approved-at <ISO-8601>",
        "--effective-from <ISO-8601>",
        "--from-working-sources",
    ]
    if retroactive:
        parts.append('--retroactive --reason "<why the published baseline is approved after the fact>"')
    parts.append("--confirm")
    return " ".join(parts)


def verify_approval_receipt(
    document: dict[str, Any],
    receipt: dict[str, Any] | None,
    *,
    at: str | None = None,
) -> None:
    """Raise ``ContractError`` unless ``receipt`` currently approves ``document`` (BP-01).

    Checks: schema 2 semantic binding, id/version, ``scope_ids`` coverage,
    ``decision=approved``, and ``effective_from <= at``.
    """

    if not isinstance(receipt, dict):
        raise ContractError(["bp-approval-receipt is missing for a published blueprint"])
    validate_approval_receipt(receipt)
    if receipt.get("schema_version") != APPROVAL_RECEIPT_SCHEMA_VERSION:
        raise ContractError(
            ["bp-approval-receipt schema_version=1 binds raw bytes only and cannot authorize; re-issue it"]
        )
    errors = verify_approval_binding(
        document, receipt, semantic_sha256=blueprint_semantic_sha256(document), at=at,
    )
    if errors:
        raise ContractError(errors)


def build_approval_receipt(
    blueprint_document: dict[str, Any],
    *,
    approval_id: str,
    approver_authority: str,
    approver_ref: str,
    scope_ids: list[str],
    evidence_refs: list[str],
    approved_at: str,
    effective_from: str,
    supersedes: list[str] | None = None,
    retroactive: bool = False,
    retroactive_reason: str | None = None,
) -> dict[str, Any]:
    """Build a validated schema-2 bp-approval-receipt from a blueprint + approval evidence.

    ``blueprint_semantic_sha256`` is the authority binding (survives promotion);
    ``blueprint_sha256`` (canonical payload) and ``blueprint_artifact_sha256``
    (serialized bytes) are kept as transport evidence. Receipts are issued for
    ``artifact_state=compiled`` candidates; an already-published baseline can
    only be approved after the fact with ``retroactive=True`` and an explicit
    ``retroactive_reason``.
    """
    if not isinstance(blueprint_document, dict):
        raise ContractError("blueprint_document must be a dict")
    blueprint = blueprint_document.get("blueprint")
    if not isinstance(blueprint, dict):
        raise ContractError("blueprint_document.blueprint must be an object")
    blueprint_id = stable_id(blueprint.get("id"), "blueprint.id")
    blueprint_version = require_text(blueprint, "version", "blueprint")
    blueprint_sha256 = str(blueprint.get("sha256", ""))
    if not SHA256_RE.fullmatch(blueprint_sha256):
        raise ContractError("blueprint.sha256 must be a 64-hex sha256")
    artifact_state = blueprint.get("artifact_state")
    if retroactive:
        if artifact_state != "published":
            raise ContractError("retroactive approval receipts are only for artifact_state=published blueprints")
        if not isinstance(retroactive_reason, str) or not retroactive_reason.strip():
            raise ContractError("retroactive approval receipts require an explicit retroactive_reason")
    elif artifact_state != "compiled":
        raise ContractError(
            f"approval receipts can only be issued for artifact_state=compiled; got {artifact_state!r}"
            " (an already-published baseline needs --retroactive with a reason)"
        )
    receipt: dict[str, Any] = {
        "schema_version": APPROVAL_RECEIPT_SCHEMA_VERSION,
        "document_type": "bp-approval-receipt",
        "authority": "bp-owner",
        "approval_id": approval_id,
        "blueprint_id": blueprint_id,
        "blueprint_version": blueprint_version,
        "blueprint_sha256": blueprint_sha256,
        "blueprint_artifact_sha256": digest(blueprint_document),
        "approver_authority": approver_authority,
        "approver_ref": approver_ref,
        "scope_ids": list(scope_ids),
        "decision": "approved",
        "approved_at": approved_at,
        "effective_from": effective_from,
        "supersedes": list(supersedes) if supersedes else [],
        "evidence_refs": list(evidence_refs),
        "blueprint_semantic_sha256": blueprint_semantic_sha256(blueprint_document),
        "semantic_profile": BLUEPRINT_SEMANTIC_PROFILE,
    }
    if retroactive:
        receipt["retroactive"] = True
        receipt["retroactive_reason"] = retroactive_reason.strip()
    validate_approval_receipt(receipt)
    return receipt


def validate_background(document: dict[str, Any], evidence_ids: set[str]) -> None:
    validate_base(document, "background-card", "background-card")
    blueprint = document.get("blueprint")
    if not isinstance(blueprint, dict):
        raise ContractError("background-card.blueprint must be an object")
    stable_id(blueprint.get("id"), "background-card.blueprint.id")
    for key in ("version", "issued_by"):
        require_text(blueprint, key, "background-card.blueprint")
    iso_time(blueprint.get("issued_at"), "background-card.blueprint.issued_at")
    _enforce_artifact_state(blueprint, "background-card.blueprint")
    id_list(document.get("scope_ids"), "background-card.scope_ids")
    refs = id_list(document.get("evidence_refs"), "background-card.evidence_refs")
    unknown = sorted(set(refs) - evidence_ids)
    if unknown:
        raise ContractError("background-card references unknown evidence: " + ", ".join(unknown))
    if not isinstance(document.get("background"), dict) or not document["background"]:
        raise ContractError("background-card.background must be a non-empty object")


def validate_claims(document: dict[str, Any], evidence_ids: set[str]) -> set[str]:
    validate_base(document, "claim-register", "claim-register")
    claims = _records(document.get("claims"), "claim-register.claims")
    identities: set[str] = set()
    for index, claim in enumerate(claims):
        location = f"claim-register.claims[{index}]"
        identity = stable_id(claim.get("id"), f"{location}.id")
        if identity in identities:
            raise ContractError(f"duplicate claim ID: {identity}")
        identities.add(identity)
        require_text(claim, "claim", location)
        if not isinstance(claim.get("claim_types"), list) or not claim["claim_types"]:
            raise ContractError(f"{location}.claim_types must be non-empty")
        validate_status(claim, location)
        unknown = sorted(set(claim["evidence_refs"]) - evidence_ids)
        if unknown:
            raise ContractError(f"{location} references unknown evidence: {', '.join(unknown)}")
    return identities


def validate_semantic(document: dict[str, Any], evidence_ids: set[str]) -> tuple[set[str], list[dict[str, Any]]]:
    validate_base(document, "business-semantic-model", "business-semantic-model")
    semantic = document.get("semantic_model")
    if not isinstance(semantic, dict) or not semantic:
        raise ContractError("semantic_model must be a non-empty object")
    unknown_collections = sorted(set(semantic) - SEMANTIC_COLLECTIONS)
    if unknown_collections:
        raise ContractError("semantic_model contains non-business collections: " + ", ".join(unknown_collections))
    validate_forbidden(semantic, "semantic_model")
    all_ids = validate_all_ids(semantic, "semantic_model")
    inherited: list[dict[str, Any]] = []
    top_ids: set[str] = set()
    for collection, raw in sorted(semantic.items()):
        records = _records(raw, f"semantic_model.{collection}", allow_empty=True)
        for index, record in enumerate(records):
            location = f"semantic_model.{collection}[{index}]"
            identity = stable_id(record.get("id"), f"{location}.id")
            top_ids.add(identity)
            statuses = validate_status(record, location)
            unknown = sorted(set(record["evidence_refs"]) - evidence_ids)
            if unknown:
                raise ContractError(f"{location} references unknown evidence: {', '.join(unknown)}")
            inherited.append({"id": identity, **statuses, "evidence_refs": sorted(record["evidence_refs"])})
    if not top_ids:
        raise ContractError("semantic_model must contain at least one business semantic record")
    return all_ids, sorted(inherited, key=lambda item: item["id"])


def validate_gap_conflict_register(document: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Validate the gap-conflict-register and return (all_ids, resolved_ids).

    GAP-POM-003: resolved gaps must not carry ``blocking: true``. The register
    uses either ``state`` or ``status`` for lifecycle; ``resolved`` in either
    field means the gap is closed and must be excluded from readiness derivation.
    """
    validate_base(document, "gap-conflict-register", "gap-conflict-register")
    identities: set[str] = set()
    resolved: set[str] = set()
    errors: list[str] = []
    for field in ("gaps", "conflicts"):
        for index, item in enumerate(_records(document.get(field), f"gap-conflict-register.{field}", allow_empty=True)):
            location = f"gap-conflict-register.{field}[{index}]"
            identity = stable_id(item.get("id"), f"{location}.id")
            if identity in identities:
                errors.append(f"duplicate gap/conflict ID: {identity}")
                continue
            identities.add(identity)
            if field != "gaps":
                continue
            state = item.get("state") or item.get("status")
            blocking = item.get("blocking")
            if state == "resolved":
                resolved.add(identity)
                if blocking is True:
                    errors.append(
                        f"{location} ({identity}) is resolved but blocking=true - "
                        "set blocking=false or remove the resolved marker"
                    )
    if errors:
        raise ContractError(errors)
    return identities, resolved


def validate_simple_register(document: dict[str, Any], document_type: str, fields: Iterable[str]) -> set[str]:
    validate_base(document, document_type, document_type)
    identities: set[str] = set()
    for field in fields:
        for index, item in enumerate(_records(document.get(field), f"{document_type}.{field}", allow_empty=True)):
            identity = stable_id(item.get("id"), f"{document_type}.{field}[{index}].id")
            if identity in identities:
                raise ContractError(f"duplicate {document_type} ID: {identity}")
            identities.add(identity)
    return identities


def validate_trace(document: dict[str, Any], known_ids: set[str]) -> None:
    validate_base(document, "business-traceability-graph", "business-traceability-graph")
    nodes = _records(document.get("nodes"), "business-traceability-graph.nodes", allow_empty=True)
    node_ids = {stable_id(item.get("id"), "trace node.id") for item in nodes}
    if len(node_ids) != len(nodes):
        raise ContractError("trace nodes contain duplicate IDs")
    unknown_nodes = sorted(node_ids - known_ids)
    if unknown_nodes:
        raise ContractError("trace nodes reference unknown business IDs: " + ", ".join(unknown_nodes))
    for index, edge in enumerate(_records(document.get("edges"), "business-traceability-graph.edges", allow_empty=True)):
        stable_id(edge.get("id"), f"trace.edges[{index}].id")
        source = stable_id(edge.get("source_id"), f"trace.edges[{index}].source_id")
        target = stable_id(edge.get("target_id"), f"trace.edges[{index}].target_id")
        if source not in node_ids or target not in node_ids:
            raise ContractError(f"trace.edges[{index}] has an unknown endpoint")
        if edge.get("relation") not in {
            "supports",
            "derived_from",
            "constrains",
            "precedes",
            "governs",
            "accepted_by",
            "supersedes",
            "blocks",
            "conflicts_with",
            "resolves",
            "affects",
            "depends_on",
            "verifies",
        }:
            raise ContractError(f"trace.edges[{index}].relation is invalid")


def _gap_state(gap: dict[str, Any]) -> str:
    """Lifecycle state of a gap, accepting ``state`` or ``status``."""
    for key in ("state", "status"):
        value = gap.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _gap_is_blocking(gap: dict[str, Any]) -> bool:
    """A gap blocks by default unless explicitly marked ``blocking: false``."""
    blocking = gap.get("blocking")
    if isinstance(blocking, bool):
        return blocking
    if isinstance(blocking, str):
        return blocking.strip().lower() not in {"false", "no", "0"}
    return True


def derive_readiness_scopes(gap_register: dict[str, Any], background: dict[str, Any]) -> list[dict[str, Any]]:
    """Business readiness per scope, derived from unresolved gaps (P3-4, PM-BP-06).

    blocked = an unresolved blocking gap affects the scope; conditional = only
    unresolved non-blocking gaps; ready = none.  Resolved gaps never count.
    """
    scope_ids = background.get("scope_ids")
    if not isinstance(scope_ids, list) or not all(isinstance(item, str) for item in scope_ids):
        raise ContractError("background-card.scope_ids must be a list of stable IDs")
    scope_set = set(scope_ids)
    if len(scope_set) != len(scope_ids):
        raise ContractError("background-card.scope_ids contains duplicate IDs")
    owner = ""
    blueprint = background.get("blueprint")
    if isinstance(blueprint, dict):
        owner = str(blueprint.get("issued_by", "")).strip()
    blocking: dict[str, list[str]] = {identity: [] for identity in scope_set}
    advisory: dict[str, list[str]] = {identity: [] for identity in scope_set}
    for gap in gap_register.get("gaps", []) or []:
        if not isinstance(gap, dict) or _gap_state(gap) == "resolved":
            continue
        gap_id = gap.get("id")
        if not isinstance(gap_id, str) or not gap_id:
            continue
        affected = gap.get("affected_ids")
        for scope in sorted({str(item).strip() for item in affected or [] if isinstance(item, str) and item.strip()}):
            if scope not in scope_set:
                raise ContractError(f"gap {gap_id} affected_ids contains unknown scope {scope}")
            (blocking if _gap_is_blocking(gap) else advisory)[scope].append(gap_id)
    scopes: list[dict[str, Any]] = []
    for identity in sorted(scope_set):
        blockers, advisories = sorted(blocking[identity]), sorted(advisory[identity])
        scope: dict[str, Any] = {
            "id": identity,
            "state": "blocked" if blockers else ("conditional" if advisories else "ready"),
            "blocker_ids": blockers,
            "advisory_ids": advisories,
        }
        if owner:
            scope["owner"] = owner
        scopes.append(scope)
    return scopes


def _readiness_projection(scopes: Iterable[Any]) -> dict[str, tuple[Any, list[str], list[str]]]:
    return {
        str(item.get("id")): (
            item.get("state"),
            sorted(item.get("blocker_ids") or []),
            sorted(item.get("advisory_ids") or []),
        )
        for item in scopes
        if isinstance(item, dict)
    }


def validate_readiness(
    document: dict[str, Any],
    scope_ids: set[str],
    resolved_gap_ids: set[str] | None = None,
    *,
    unresolved_blocking: dict[str, list[str]] | None = None,
) -> None:
    validate_base(document, "business-readiness", "business-readiness")
    scopes = _records(document.get("scopes"), "business-readiness.scopes")
    seen: set[str] = set()
    resolved_gap_ids = resolved_gap_ids or set()
    for index, item in enumerate(scopes):
        identity = stable_id(item.get("id"), f"business-readiness.scopes[{index}].id")
        seen.add(identity)
        if item.get("state") not in {"ready", "conditional", "blocked"}:
            raise ContractError(f"business-readiness.scopes[{index}].state is invalid")
        id_list(item.get("blocker_ids") or [], f"business-readiness.scopes[{index}].blocker_ids", allow_empty=True)
        if item.get("advisory_ids") is not None:
            id_list(item["advisory_ids"], f"business-readiness.scopes[{index}].advisory_ids", allow_empty=True)
        # GAP-POM-003 invariant: resolved gaps must not appear in blocker_ids or
        # advisory_ids (they are closed and must not pollute readiness).
        for field in ("blocker_ids", "advisory_ids"):
            ids = item.get(field) or []
            overlap = sorted(set(ids) & resolved_gap_ids)
            if overlap:
                raise ContractError(
                    f"business-readiness.scopes[{index}].{field} contains resolved gaps: "
                    + ", ".join(overlap)
                )
        open_blockers = (unresolved_blocking or {}).get(identity) or []
        if item.get("state") == "ready" and open_blockers:
            raise ContractError(
                f"business-readiness.scopes[{index}] ({identity}) is ready but unresolved blocking gaps remain: "
                + ", ".join(sorted(open_blockers))
                + " - resolve them or run derive_business_readiness.py --confirm"
            )
    if seen != scope_ids:
        raise ContractError("business-readiness.scopes must exactly cover background scope_ids")


def load_working_bundle(project_root: Path) -> dict[str, dict[str, Any]]:
    root = project_root.resolve()
    result: dict[str, dict[str, Any]] = {}
    for document_type, relative in WORKING_FILES.items():
        path, _ = project_path(root, relative, ("outputs/bp",))
        if not path.is_file():
            raise ContractError(f"missing required BP machine source: {relative}")
        result[document_type] = load_object(path)
    return result


def compile_blueprint(bundle: dict[str, dict[str, Any]]) -> dict[str, Any]:
    for document_type, document in bundle.items():
        validate_forbidden(document, document_type)
    _, evidence_ids = validate_source_register(bundle["source-register"])
    validate_background(bundle["background-card"], evidence_ids)
    claim_ids = validate_claims(bundle["claim-register"], evidence_ids)
    semantic_ids, inherited = validate_semantic(bundle["business-semantic-model"], evidence_ids)
    gap_ids, resolved_gap_ids = validate_gap_conflict_register(bundle["gap-conflict-register"])
    decision_ids = validate_simple_register(bundle["decision-register"], "decision-register", ("decisions",))
    # Evidence fragments are first-class trace nodes, enabling an explicit
    # evidence -> claim -> semantic chain for graph consumers.
    known_ids = evidence_ids | semantic_ids | claim_ids | gap_ids | decision_ids
    validate_trace(bundle["business-traceability-graph"], known_ids)
    background = bundle["background-card"]
    derived_scopes = derive_readiness_scopes(bundle["gap-conflict-register"], background)
    validate_readiness(
        bundle["business-readiness"], set(background["scope_ids"]), resolved_gap_ids,
        unresolved_blocking={item["id"]: item["blocker_ids"] for item in derived_scopes},
    )
    # P3-4 (PM-BP-06): readiness is a derivation of the gap register, never a
    # hand-written claim; any difference fails compile with the derive command.
    declared = _readiness_projection(bundle["business-readiness"].get("scopes") or [])
    derived = _readiness_projection(derived_scopes)
    if declared != derived:
        differing = sorted(key for key in set(declared) | set(derived) if declared.get(key) != derived.get(key))
        raise ContractError([
            f"business-readiness scope {key} is not derived from the gap-conflict-register "
            f"(declared {declared.get(key)!r}, derived {derived.get(key)!r}); "
            "run derive_business_readiness.py --confirm"
            for key in differing
        ])
    source_register = bundle["source-register"]
    evidence = sorted(
        ({**item, "source_id": source["id"]} for source in source_register["sources"] for item in source["evidence"]),
        key=lambda item: item["id"],
    )
    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "bp-blueprint",
        "authority": "bp-owner",
        "blueprint": deepcopy(background["blueprint"]),
        "scope_ids": sorted(background["scope_ids"]),
        "inherited_statuses": inherited,
        "semantic_model": deepcopy(bundle["business-semantic-model"]["semantic_model"]),
        "background": deepcopy(background["background"]),
        "claims": deepcopy(bundle["claim-register"]["claims"]),
        "gaps": deepcopy(bundle["gap-conflict-register"].get("gaps", [])),
        "conflicts": deepcopy(bundle["gap-conflict-register"].get("conflicts", [])),
        "decisions": deepcopy(bundle["decision-register"].get("decisions", [])),
        "traceability": {
            "nodes": deepcopy(bundle["business-traceability-graph"].get("nodes", [])),
            "edges": deepcopy(bundle["business-traceability-graph"].get("edges", [])),
        },
        "business_readiness": deepcopy(bundle["business-readiness"]),
        "provenance": {
            "sources": deepcopy(source_register["sources"]),
            "evidence": evidence,
            "working_sources": [
                {"path": WORKING_FILES[document_type], "sha256": digest(bundle[document_type])}
                for document_type in sorted(WORKING_FILES)
            ],
        },
        "ownership_boundary": {
            "bp_owns": "business meaning, evidence, uncertainty, decisions, approval and effectiveness",
            "downstream_owns": "pages, routes, UI/UX, API transport, code coordinates and physical data design",
        },
    }
    document["blueprint"]["sha256"] = blueprint_fingerprint(document)
    validate_blueprint(document)
    return document


def blueprint_fingerprint(document: dict[str, Any]) -> str:
    candidate = deepcopy(document)
    blueprint = candidate.get("blueprint")
    if isinstance(blueprint, dict):
        blueprint.pop("sha256", None)
    return digest(candidate)


def validate_blueprint(document: dict[str, Any]) -> None:
    validate_forbidden(document, "bp-blueprint")
    if document.get("schema_version") != 1 or document.get("document_type") != "bp-blueprint":
        raise ContractError("published document must be schema_version=1 bp-blueprint")
    if document.get("authority") != "bp-owner":
        raise ContractError("published blueprint authority must be bp-owner")
    blueprint = document.get("blueprint")
    if not isinstance(blueprint, dict):
        raise ContractError("published blueprint metadata is missing")
    stable_id(blueprint.get("id"), "blueprint.id")
    for key in ("version", "issued_by"):
        require_text(blueprint, key, "blueprint")
    iso_time(blueprint.get("issued_at"), "blueprint.issued_at")
    _enforce_artifact_state(blueprint, "blueprint")
    if blueprint.get("sha256") != blueprint_fingerprint(document):
        raise ContractError("blueprint.sha256 does not match the canonical business payload")
    id_list(document.get("scope_ids"), "scope_ids")
    semantic = document.get("semantic_model")
    if not isinstance(semantic, dict) or not semantic:
        raise ContractError("published semantic_model must be non-empty")
    unknown = sorted(set(semantic) - SEMANTIC_COLLECTIONS)
    if unknown:
        raise ContractError("published semantic_model contains non-business collections: " + ", ".join(unknown))
    validate_forbidden(semantic, "semantic_model")
    validate_all_ids(semantic, "semantic_model")
    top_ids = {
        item["id"]
        for collection in semantic.values()
        for item in _records(collection, "semantic collection", allow_empty=True)
    }
    statuses = _records(document.get("inherited_statuses"), "inherited_statuses")
    status_ids: set[str] = set()
    for index, item in enumerate(statuses):
        identity = stable_id(item.get("id"), f"inherited_statuses[{index}].id")
        if identity in status_ids:
            raise ContractError(f"duplicate inherited status ID: {identity}")
        status_ids.add(identity)
        validate_status(item, f"inherited_statuses[{index}]")
    if status_ids != top_ids:
        raise ContractError("inherited_statuses must exactly cover top-level semantic IDs")
    provenance = document.get("provenance")
    if not isinstance(provenance, dict) or not provenance.get("sources") or not provenance.get("evidence"):
        raise ContractError("published blueprint requires non-empty provenance sources and evidence")


def _cell(value: Any) -> str:
    if value in (None, "", [], {}):
        return "未记录"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[Any]], empty: str = "无") -> str:
    if not rows:
        return f"> {empty}\n"
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return "\n".join(lines) + "\n"


def guide_renderer(payload: bytes) -> str:
    """Renderer version a guide declares (``bp-guide/1`` when it has no Renderer line)."""

    head = payload[:1024].decode("utf-8", errors="replace")
    match = RENDERER_RE.search(head.split("<!-- BODY -->", 1)[0])
    return match.group(1) if match else GUIDE_RENDERERS[0]


def render_manual(document: dict[str, Any], *, renderer: str | None = None) -> bytes:
    renderer = GUIDE_RENDERER if renderer is None else renderer
    if renderer not in GUIDE_RENDERERS:
        raise ContractError(f"unknown BP guide renderer: {renderer!r}")
    semantic = document["semantic_model"]
    status_index = {item["id"]: item for item in document["inherited_statuses"]}
    body: list[str] = [
        "# BP 业务蓝图手册",
        "",
        "> 本文由 BP 机器事实源确定性编译。业务事实以同版 bp-blueprint.yaml 为准；本文不可直接编辑。",
        "",
        "## 0. 版本、权威与范围",
        "",
        f"- 蓝图：`{document['blueprint']['id']}` / `{document['blueprint']['version']}` / `{document['blueprint']['sha256']}`",
        f"- 权威：`{document['authority']}`；制品：`{document['blueprint']['artifact_state']}`；审批：`{document['blueprint']['approval_state']}`；生效：`{document['blueprint']['effective_state']}`",
        f"- 范围：{', '.join(f'`{item}`' for item in document['scope_ids'])}",
        "- 边界：BP 只发布业务意义与约束；页面、路由、UI/UX、API 传输、代码坐标及物理数据设计由下游负责。",
        "",
        "## 1. 背景与业务目标",
        "",
        "```json",
        json.dumps(document["background"], ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
        "## 2. 来源与片段级证据",
        "",
        _table(
            ["证据 ID", "来源 ID", "定位", "摘要"],
            [[item["id"], item["source_id"], item["locator"], item["summary"]] for item in document["provenance"]["evidence"]],
        ).rstrip(),
        "",
        "## 3. 原子业务结论",
        "",
        _table(
            ["Claim ID", "结论", "类型", "证据", "状态"],
            [[item["id"], item["claim"], item["claim_types"], item["evidence_refs"], item["evidence_status"]] for item in sorted(document["claims"], key=lambda value: value["id"])],
        ).rstrip(),
        "",
        "## 4. 业务语义解剖",
        "",
    ]
    for collection, items in sorted(semantic.items()):
        body.extend([
            f"### {collection}",
            "",
            _table(
                ["稳定 ID", "名称/摘要", "业务语义", "六维状态", "证据"],
                [[
                    item["id"], item.get("name") or item.get("summary"),
                    {key: value for key, value in item.items() if key not in {"id", "name", *STATUS_FIELDS, "evidence_refs"}},
                    {field: status_index[item["id"]][field] for field in STATUS_FIELDS}, item["evidence_refs"],
                ] for item in sorted(items, key=lambda value: value["id"])],
            ).rstrip(),
            "",
        ])
    body.extend([
        "## 5. 业务缺口与冲突",
        "",
        _table(["ID", "类型", "影响", "状态"], [[item["id"], "gap", item.get("affected_ids"), item.get("status")] for item in document["gaps"]] + [[item["id"], "conflict", item.get("affected_ids"), item.get("status")] for item in document["conflicts"]]).rstrip(),
        "",
        "## 6. 已正式记录的业务决定",
        "",
        _table(["决定 ID", "决定", "状态", "审批引用", "影响"], [[item["id"], item.get("decision"), item.get("status"), item.get("approval_ref"), item.get("affected_ids")] for item in sorted(document["decisions"], key=lambda value: value["id"])]).rstrip(),
        "",
        "## 7. 业务就绪与阻断",
        "",
        _table(["范围 ID", "状态", "阻断 ID"], [[item["id"], item["state"], item.get("blocker_ids")] for item in document["business_readiness"]["scopes"]]).rstrip(),
        "",
        "## 8. 业务追溯关系",
        "",
        _table(["边 ID", "来源", "关系", "目标"], [[item["id"], item["source_id"], item["relation"], item["target_id"]] for item in document["traceability"]["edges"]]).rstrip(),
        "",
        "## 9. 下游接手规则",
        "",
        "- Frontend 只能把当前版本/哈希绑定的 bp-blueprint 或正式 BP decision delta 当作业务输入。",
        "- 不得从原始访谈、仓库、页面、API 或聊天反向补造 BP 业务事实。",
        "- 发现技术冲突时，Frontend 输出定向反馈；BP 再发布新蓝图或正式 delta。",
        "",
    ])
    body_text = "\n".join(body).rstrip() + "\n"
    header = (
        "---\n"
        "id: bp-blueprint\n"
        "owner: what-bp-should-do\n"
        "authority: canonical\n"
        "status: verified\n"
        "---\n"
        + MARKER + "\n"
        + ("" if renderer == GUIDE_RENDERERS[0] else f"<!-- Renderer: {renderer} -->\n")
        + f"<!-- Source-Digest: {document['blueprint']['sha256']} -->\n"
        + f"<!-- Body-SHA256: {hashlib.sha256(body_text.encode('utf-8')).hexdigest()} -->\n"
        + "<!-- BODY -->\n"
    )
    return (header + body_text).encode("utf-8")


def build_publish_outputs(project_root: Path) -> tuple[dict[Path, bytes], dict[str, Any]]:
    root = project_root.resolve()
    document = compile_blueprint(load_working_bundle(root))
    blueprint_target, _ = project_path(root, BLUEPRINT_OUTPUT, ("outputs/bp",))
    manual_target, _ = project_path(root, MANUAL_OUTPUT, (".trellis/spec/guides/product",))
    return {blueprint_target: canonical_bytes(document), manual_target: render_manual(document)}, document


def _bytes_sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _path_sha256(path: Path) -> str | None:
    return _bytes_sha256(path.read_bytes()) if path.is_file() else None


def blueprint_authority_sha256(document: dict[str, Any]) -> str:
    """Hash only BP ownership/scope identity, never task or review provenance."""

    validate_blueprint(document)
    blueprint = document["blueprint"]
    return digest({
        "authority": document["authority"],
        "blueprint_id": blueprint["id"],
        "issued_by": blueprint["issued_by"],
        "scope_ids": sorted(document["scope_ids"]),
    })


# Fingerprint versions written by this release (legal-advance contract §3.4).
# facts v2 = ``bp-blueprint`` semantic profile v2: document lifecycle
# (artifact/approval/effective state, issued_at, the derived blueprint.sha256)
# and working-source digests are provenance, not business facts.
BP_FINGERPRINT_VERSIONS: dict[str, int] = {"authority": 1, "facts": 2, "artifact": 1}


def blueprint_facts_sha256(document: dict[str, Any], *, version: int | None = None) -> str:
    """Facts layer of a blueprint: v1 = canonical payload digest, v2 = semantic identity."""

    version = BP_FINGERPRINT_VERSIONS["facts"] if version is None else version
    if version == 1:
        return str(document["blueprint"]["sha256"])
    if version == 2:
        return blueprint_semantic_sha256(document)
    raise ContractError(f"unknown bp-blueprint facts fingerprint version: {version!r}")


def blueprint_artifact_bindings(
    document: dict[str, Any], blueprint_payload: bytes, guide_payload: bytes,
    *, facts_version: int | None = None,
) -> dict[str, str]:
    """Return task-independent BP facts plus exact published artifact hashes."""

    validate_blueprint(document)
    try:
        guide_text = guide_payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError("canonical BP guide must be UTF-8") from exc
    source_match = SOURCE_DIGEST_RE.search(guide_text)
    body_match = BODY_DIGEST_RE.search(guide_text)
    if source_match is None or body_match is None:
        raise ContractError("canonical BP guide is missing Source-Digest or Body-SHA256")
    if source_match.group(1) != document["blueprint"]["sha256"]:
        raise ContractError("canonical BP guide Source-Digest does not bind the blueprint facts")
    exact = {
        "blueprint_artifact_sha256": _bytes_sha256(blueprint_payload),
        "guide_source_sha256": source_match.group(1),
        "guide_body_sha256": body_match.group(1),
        "guide_artifact_sha256": _bytes_sha256(guide_payload),
    }
    return {
        "authority_sha256": blueprint_authority_sha256(document),
        "facts_sha256": blueprint_facts_sha256(document, version=facts_version),
        "artifact_sha256": digest(exact),
        **exact,
    }


def _raw_artifact_bindings(
    blueprint_payload: bytes | None, guide_payload: bytes | None,
) -> dict[str, str | None]:
    exact: dict[str, str | None] = {
        "blueprint_artifact_sha256": _bytes_sha256(blueprint_payload) if blueprint_payload is not None else None,
        "guide_source_sha256": None,
        "guide_body_sha256": None,
        "guide_artifact_sha256": _bytes_sha256(guide_payload) if guide_payload is not None else None,
    }
    if guide_payload is not None:
        try:
            guide_text = guide_payload.decode("utf-8")
        except UnicodeDecodeError:
            guide_text = ""
        source_match = SOURCE_DIGEST_RE.search(guide_text)
        body_match = BODY_DIGEST_RE.search(guide_text)
        exact["guide_source_sha256"] = source_match.group(1) if source_match else None
        exact["guide_body_sha256"] = body_match.group(1) if body_match else None
    present_exact = {key: value for key, value in exact.items() if value is not None}
    return {
        "authority_sha256": None,
        "facts_sha256": None,
        "artifact_sha256": digest(present_exact) if present_exact else None,
        **exact,
    }


def _maintenance_error(
    code: str,
    message: str,
    *,
    hash_type: str | None,
    conflict_object: str,
    expected: str | None,
    actual: str | None,
    retryable: bool,
    recovery_action: str,
    reason_code: str | None = None,
    details: dict[str, Any] | None = None,
    recovery_commands: list[str] | None = None,
) -> MaintenanceError:
    return MaintenanceError(
        code,
        message,
        hash_type=hash_type,
        conflict_object=conflict_object,
        expected=expected,
        actual=actual,
        retryable=retryable,
        recovery_action=recovery_action,
        reason_code=reason_code,
        details=details,
        recovery_commands=recovery_commands,
    )


def _require_current_approval(root: Path, document: dict[str, Any], *, at: str) -> str | None:
    """BP-01: a published candidate needs a current approval receipt bound to its semantics.

    Returns the receipt sha256 (for the read-set) or raises an UNDECIDABLE
    ``MAINTAIN_EVIDENCE_DRIFT`` / ``BP_APPROVAL_RECEIPT_REQUIRED`` with the
    exact re-issue command.
    """

    receipt_path, _ = project_path(root, APPROVAL_RECEIPT_OUTPUT, ("outputs/bp",))
    receipt: dict[str, Any] | None = None
    receipt_sha: str | None = None
    try:
        if receipt_path.is_file():
            receipt_sha = _bytes_sha256(receipt_path.read_bytes())
            receipt = load_object(receipt_path)
        verify_approval_receipt(document, receipt, at=at)
        return receipt_sha
    except ContractError as exc:
        errors = list(exc.errors)
    raise _maintenance_error(
        "MAINTAIN_EVIDENCE_DRIFT",
        "published BP blueprint has no current approval receipt bound to its semantics",
        hash_type="facts_sha256",
        conflict_object=APPROVAL_RECEIPT_OUTPUT,
        expected=blueprint_semantic_sha256(document),
        actual=str(receipt.get("blueprint_semantic_sha256")) if isinstance(receipt, dict) else None,
        retryable=False,
        recovery_action="issue (or re-issue) the BP approval receipt for the current candidate, then rerun",
        reason_code="BP_APPROVAL_RECEIPT_REQUIRED",
        details={"errors": errors[:20]},
        recovery_commands=[
            approval_receipt_command(
                document,
                retroactive=(document.get("blueprint") or {}).get("artifact_state") == "published",
            )
        ],
    )


def _current_artifact_state(
    root: Path, *, allow_takeover: bool,
) -> tuple[dict[str, str | None], bool, dict[str, Any]]:
    blueprint_path, _ = project_path(root, BLUEPRINT_OUTPUT, ("outputs/bp",))
    guide_path, _ = project_path(root, MANUAL_OUTPUT, (".trellis/spec/guides/product",))
    blueprint_payload = blueprint_path.read_bytes() if blueprint_path.is_file() else None
    guide_payload = guide_path.read_bytes() if guide_path.is_file() else None
    raw = {"blueprint": blueprint_payload, "guide": guide_payload}
    if blueprint_payload is None and guide_payload is None:
        return _raw_artifact_bindings(None, None), True, raw
    trusted = False
    error_message = "current BP blueprint/guide pair is incomplete or untrusted"
    try:
        if blueprint_payload is None or guide_payload is None:
            raise ContractError(error_message)
        current_document = json.loads(blueprint_payload.decode("utf-8"))
        if not isinstance(current_document, dict):
            raise ContractError(error_message)
        validate_blueprint(current_document)
        if blueprint_payload != canonical_bytes(current_document):
            raise ContractError("current BP blueprint is not canonical")
        renderer = guide_renderer(guide_payload)
        if renderer not in GUIDE_RENDERERS:
            raise ContractError(f"current BP guide declares an unknown renderer {renderer!r}")
        if guide_payload != render_manual(current_document, renderer=renderer):
            raise ContractError("current BP guide is manual, stale, or not deterministically generated")
        trusted = True
        raw["document"] = current_document
        raw["renderer"] = renderer
        return blueprint_artifact_bindings(current_document, blueprint_payload, guide_payload), trusted, raw
    except (ContractError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        if not allow_takeover:
            raise _maintenance_error(
                "MAINTAIN_TAKEOVER_REQUIRED",
                str(exc) or error_message,
                hash_type=None,
                conflict_object=SUBJECT_ID,
                expected="canonical bp-owner blueprint and deterministic BP guide",
                actual=_raw_artifact_bindings(blueprint_payload, guide_payload)["artifact_sha256"],
                retryable=False,
                recovery_action="review the current artifacts, then rerun with --takeover, --actor, and --reason",
            ) from exc
        return _raw_artifact_bindings(blueprint_payload, guide_payload), trusted, raw


def _source_read_set(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for relative in sorted(WORKING_FILES.values()):
        path, _ = project_path(root, relative, ("outputs/bp",))
        if not path.is_file():
            raise ContractError(f"missing required BP machine source: {relative}")
        result[relative] = _bytes_sha256(path.read_bytes())
    return result


def _orphan_bp_error(
    orphaned: list[str],
    *,
    subject_id: str = SUBJECT_ID,
    event_root: str = EVENT_ROOT,
    receipt_output: str = RECEIPT_OUTPUT,
) -> MaintenanceError:
    """P2-1: history without a compatibility tip is orphaned, never a legacy baseline."""
    return orphan_events_error(
            subject_id=subject_id,
            state_path=receipt_output,
            event_root=event_root,
            orphaned=orphaned,
            takeover_command=(
                "python components/what-bp-should-do/original/scripts/emit_bp_maintenance_receipt.py "
                "--project-root . --task-id <task> --review-range <range> --reviewed-at <iso> "
                "--decision already_current --actor <actor> --reason <reason> --takeover --confirm"
            ),
        )


def _load_previous_event(
    root: Path,
    *,
    subject_id: str = SUBJECT_ID,
    event_root: str = EVENT_ROOT,
    receipt_output: str = RECEIPT_OUTPUT,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    receipt_path, _ = project_path(root, receipt_output, ("outputs/bp",))
    if not receipt_path.is_file():
        return None, None
    receipt = load_object(receipt_path)
    if receipt.get("document_type") != "bp-maintenance-receipt" or receipt.get("subject_id") not in {
        None, subject_id,
    }:
        raise _maintenance_error(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "singleton BP maintenance receipt is not a trusted compatibility view",
            hash_type=None,
            conflict_object=receipt_output,
            expected=f"bp-maintenance-receipt for {subject_id}",
            actual=f"{receipt.get('document_type')} for {receipt.get('subject_id')}",
            retryable=False,
            recovery_action="review the legacy receipt and perform an explicit takeover",
        )
    latest_event_id = receipt.get("latest_event_id") or receipt.get("event_id")
    if latest_event_id is None:
        return None, receipt
    if not isinstance(latest_event_id, str) or not latest_event_id:
        raise _maintenance_error(
            "MAINTAIN_EVENT_COLLISION",
            "singleton BP receipt has an invalid latest event identity",
            hash_type=None,
            conflict_object=receipt_output,
            expected="non-empty event ID",
            actual=str(latest_event_id),
            retryable=False,
            recovery_action="restore the trusted compatibility receipt and immutable event",
        )
    event = verify_event_chain(
        root,
        event_root=event_root,
        latest_event_id=latest_event_id,
        event_receipt_root=event_root,
    )
    expected_ref = f"{event_root}/{latest_event_id}.yaml"
    if receipt.get("event_ref") not in {None, expected_ref}:
        raise _maintenance_error(
            "MAINTAIN_EVENT_COLLISION",
            "singleton BP receipt points at the wrong immutable event path",
            hash_type=None,
            conflict_object=receipt_output,
            expected=expected_ref,
            actual=str(receipt.get("event_ref")),
            retryable=False,
            recovery_action="restore the compatibility receipt from the immutable event",
        )
    return event, receipt


def _bp_versioned_anchor(
    previous_event: dict[str, Any] | None,
    current_document: dict[str, Any] | None,
    versions: dict[str, int],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Restate a facts-v1 anchor in v2 only when v1 still matches the disk (contract §3.4).

    The previous event's declared versions (missing field = all 1) never fall
    back.  When its facts version is older, the trusted disk blueprint is
    re-fingerprinted with that version; only a match restates the anchor in the
    current version and records ``transition.v1_matched``.  A mismatch is
    returned untouched so the strict boundary still fails: a v1 mismatch is
    never laundered by the v2 profile.
    """

    if previous_event is None:
        return None, None
    declared = previous_event.get("fingerprint_versions")
    previous_versions = {**DEFAULT_FINGERPRINT_VERSIONS, **(declared if isinstance(declared, dict) else {})}
    errors = check_fingerprint_versions(previous_versions, versions)
    if errors:
        raise _maintenance_error(
            "MAINTAIN_EVENT_COLLISION",
            "BP fingerprint versions would fall back",
            hash_type=None,
            conflict_object=SUBJECT_ID,
            expected=json.dumps(previous_versions, sort_keys=True),
            actual=json.dumps(versions, sort_keys=True),
            retryable=False,
            recovery_action="run maintenance with a PoMaster release that writes the chain's fingerprint versions",
            reason_code="FINGERPRINT_DOWNGRADE",
            details={"errors": errors},
        )
    after = previous_event.get("after")
    old_version, new_version = previous_versions["facts"], versions["facts"]
    if old_version == new_version or not isinstance(after, dict) or current_document is None:
        return previous_event, None
    old_value = blueprint_facts_sha256(current_document, version=old_version)
    if old_value != after.get("facts_sha256"):
        return previous_event, None
    restated = deepcopy(previous_event)
    restated["after"] = {**after, "facts_sha256": blueprint_facts_sha256(current_document, version=new_version)}
    restated["fingerprint_versions"] = dict(versions)
    return restated, {
        "layer": "facts",
        "from": old_version,
        "to": new_version,
        "v1_anchor": old_value,
        "v1_matched": True,
    }


def _same_maintenance_intent(
    event: dict[str, Any] | None,
    *,
    task_id: str,
    review_range: str,
    reviewed_at: str,
    actor: str,
    reason: str,
    decision: str,
    evidence: list[dict[str, str]],
    after: dict[str, str],
    reviewed_paths: list[str],
    affected_ids: list[str],
    validations: list[str],
    blockers: list[str],
) -> bool:
    if event is None:
        return False
    return (
        event.get("task_id") == task_id
        and event.get("review_range") == review_range
        and event.get("reviewed_at") == reviewed_at
        and event.get("actor") == actor
        and event.get("reason") == reason
        and (
            event.get("decision") == decision
            # The root derives ``changed`` from the pre-commit target bytes.
            # On an exact retry those bytes are now current, so the derived
            # result becomes ``already_current`` even though the business
            # intent is identical.  Replay the first result instead of
            # appending a duplicate provenance event.
            or (event.get("decision"), decision) == ("changed", "already_current")
        )
        and event.get("evidence") == evidence
        and isinstance(event.get("after"), dict)
        and all(event["after"].get(key) == value for key, value in after.items())
        and event.get("reviewed_paths") == sorted(set(reviewed_paths))
        and event.get("affected_stable_ids") == sorted(set(affected_ids))
        and event.get("validations") == sorted(set(validations))
        and event.get("blockers") == sorted(set(blockers))
    )


def _ensure_immutable_event_receipt(
    root: Path, *, relative: str, payload: bytes, event_root: str = EVENT_ROOT,
) -> None:
    target, _ = project_path(root, relative, (event_root,))
    if not target.is_file():
        return
    current = target.read_bytes()
    if current != payload:
        raise _maintenance_error(
            "MAINTAIN_EVENT_COLLISION",
            "existing immutable BP event receipt has a different canonical payload",
            hash_type="event_receipt_sha256",
            conflict_object=relative,
            expected=_bytes_sha256(payload),
            actual=_bytes_sha256(current),
            retryable=False,
            recovery_action="preserve the existing event receipt and investigate the intent collision",
        )


def _candidate_tip(root: Path) -> dict[str, Any] | None:
    """Latest trusted candidate event, or ``None`` (a broken candidate chain links nothing)."""

    try:
        event, _ = _load_previous_event(root, **CANDIDATE_LANE)
    except (MaintenanceError, ContractError):
        return None
    return event


def candidate_changed_sources(project_root: Path) -> list[str]:
    """Working sources whose bytes differ from the candidate chain tip's record."""

    root = project_root.resolve()
    previous, _ = _load_previous_event(root, **CANDIDATE_LANE)
    recorded = previous.get("working_sources") if previous is not None else None
    if not isinstance(recorded, dict):
        return []
    return sorted(path for path, value in _source_read_set(root).items() if recorded.get(path) != value)


def _semantic_index(document: dict[str, Any]) -> dict[str, Any]:
    index: dict[str, list[Any]] = {}

    def add(identity: Any, value: Any) -> None:
        if isinstance(identity, str) and ID_RE.fullmatch(identity):
            index.setdefault(identity, []).append(value)

    for collection, items in sorted((document.get("semantic_model") or {}).items()):
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                add(item.get("id"), [collection, item])
    for key in ("inherited_statuses", "claims", "gaps", "conflicts", "decisions"):
        for item in document.get(key) or []:
            if isinstance(item, dict):
                add(item.get("id"), [key, item])
    return index


def _changed_semantic_ids(old: dict[str, Any] | None, new: dict[str, Any]) -> list[str]:
    if old is None:
        return []
    before, after = _semantic_index(old), _semantic_index(new)
    return sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))


def _tamper_error(previous_facts: Any, disk_facts: Any, compiled_facts: Any) -> MaintenanceError:
    return _maintenance_error(
        "MAINTAIN_EVIDENCE_DRIFT",
        "published BP facts on disk match neither the event chain tip nor the deterministic "
        "compile of the working sources",
        hash_type="facts_sha256",
        conflict_object=BLUEPRINT_OUTPUT,
        expected=str(previous_facts) if previous_facts is not None else None,
        actual=str(disk_facts) if disk_facts is not None else None,
        retryable=False,
        recovery_action=(
            "restore the event-bound published pair; if the edit is intended, carry it into the BP "
            "working sources, recompile with compile_bp_blueprint.py --confirm, and rerun"
        ),
        reason_code="TAMPER_SUSPECTED",
        details={
            "previous_facts_sha256": previous_facts,
            "disk_facts_sha256": disk_facts,
            "compiled_facts_sha256": compiled_facts,
        },
        recovery_commands=[
            f"git checkout -- {BLUEPRINT_OUTPUT} {MANUAL_OUTPUT}",
            "python <pomaster>/components/what-bp-should-do/original/scripts/compile_bp_blueprint.py "
            "--project-root . --confirm",
        ],
    )


def _renderer_upgrade(
    previous_after: dict[str, Any], before: dict[str, Any], raw_current: dict[str, Any],
) -> dict[str, str] | None:
    """Same blueprint bytes; the chain recorded an older renderer's output of this very document."""

    document = raw_current.get("document")
    renderer = raw_current.get("renderer")
    if not isinstance(document, dict) or renderer not in GUIDE_RENDERERS:
        return None
    if before.get("blueprint_artifact_sha256") != previous_after.get("blueprint_artifact_sha256"):
        return None
    for older in GUIDE_RENDERERS[: GUIDE_RENDERERS.index(renderer)]:
        if _bytes_sha256(render_manual(document, renderer=older)) == previous_after.get("guide_artifact_sha256"):
            return {"from": older, "to": str(renderer)}
    return None


def _judge_published_boundary(
    anchor_event: dict[str, Any],
    before: dict[str, Any],
    candidate: dict[str, Any],
    raw_current: dict[str, Any],
    compiled_document: dict[str, Any],
) -> dict[str, Any] | None:
    """Classify the trusted published pair on disk against the chain tip (P2-12).

    Facts are compared in the version the anchor declares, so a v1 anchor that
    could not be restated is judged in v1 (a v1 mismatch is never laundered by
    the v2 profile).  Returns ``None`` for ``exact``, otherwise the event's
    ``boundary`` section; raises on authority drift and on tamper.
    """

    previous_after = anchor_event.get("after")
    if not isinstance(previous_after, dict):
        raise _maintenance_error(
            "MAINTAIN_TAKEOVER_REQUIRED",
            "prior BP event has no trusted after-state",
            hash_type=None,
            conflict_object=str(anchor_event.get("event_id")),
            expected="layered after-state",
            actual=None,
            retryable=False,
            recovery_action="perform an explicit takeover after reviewing the immutable history",
        )
    if previous_after.get("authority_sha256") != before.get("authority_sha256"):
        raise _maintenance_error(
            "MAINTAIN_REBIND_REQUIRED",
            "current BP artifacts do not match the immutable event chain tip",
            hash_type="authority_sha256",
            conflict_object=SUBJECT_ID,
            expected=str(previous_after.get("authority_sha256")),
            actual=str(before.get("authority_sha256")),
            retryable=False,
            recovery_action="restore the event-bound artifacts or run the explicit recovery classification",
        )
    declared = anchor_event.get("fingerprint_versions")
    anchor_version = {**DEFAULT_FINGERPRINT_VERSIONS, **(declared if isinstance(declared, dict) else {})}["facts"]
    disk_facts, compiled_facts = before.get("facts_sha256"), candidate["facts_sha256"]
    if anchor_version != BP_FINGERPRINT_VERSIONS["facts"] and isinstance(raw_current.get("document"), dict):
        disk_facts = blueprint_facts_sha256(raw_current["document"], version=anchor_version)
        compiled_facts = blueprint_facts_sha256(compiled_document, version=anchor_version)
    verdict = judge_boundary(
        previous_facts=previous_after.get("facts_sha256"),
        disk_facts=disk_facts,
        recomputed_facts=compiled_facts,
        raw_equal=previous_after.get("artifact_sha256") == before.get("artifact_sha256"),
    )
    if verdict["class"] != "LEGAL_CHANGE":
        raise _tamper_error(previous_after.get("facts_sha256"), disk_facts, compiled_facts)
    kind = verdict["kind"]
    if kind == "exact":
        return None
    section: dict[str, Any] = {"kind": kind, "checked_against": "previous-event-after"}
    if kind == "provenance-rewrite":
        upgrade = _renderer_upgrade(previous_after, before, raw_current)
        if upgrade is not None:
            section = {"kind": "renderer-upgrade", "checked_against": "previous-event-after", **upgrade}
    return section


def _advance_evidence_required(
    *,
    subject_id: str,
    anchor_facts: Any,
    planned_facts: str,
    actor_explicit: bool,
    reason_explicit: bool,
    task_id: str,
    review_range: str,
    reviewed_at: str,
) -> MaintenanceError:
    missing = [name for name, ok in (("actor", actor_explicit), ("reason", reason_explicit)) if not ok]
    return _maintenance_error(
        "MAINTAIN_EVIDENCE_DRIFT",
        "BP facts changed; an evidence-advance needs an explicit actor and reason",
        hash_type="facts_sha256",
        conflict_object=subject_id,
        expected=str(anchor_facts) if anchor_facts is not None else None,
        actual=planned_facts,
        retryable=False,
        recovery_action="rerun with the accountable BP owner as --actor and the business reason as --reason",
        reason_code="ADVANCE_EVIDENCE_REQUIRED",
        details={"missing": missing},
        recovery_commands=[
            f"python <pomaster>/scripts/pomaster.py --project-root . --task-id {task_id} "
            f"--review-range {review_range} --reviewed-at {reviewed_at} "
            '--actor <bp-owner> --reason "<business reason>" maintain',
        ],
    )


def _gate_compile(ctx: GateContext) -> list[str]:
    try:
        compile_blueprint(load_working_bundle(ctx.root))
    except ContractError as exc:
        return list(exc.errors)
    return []


def _gate_readiness(ctx: GateContext) -> list[str]:
    bundle = load_working_bundle(ctx.root)
    derived = _readiness_projection(derive_readiness_scopes(bundle["gap-conflict-register"], bundle["background-card"]))
    declared = _readiness_projection(bundle["business-readiness"].get("scopes") or [])
    return [] if declared == derived else [
        f"business-readiness is not derived from the gap-conflict-register (declared {declared!r}, "
        f"derived {derived!r}); run derive_business_readiness.py --confirm"
    ]


def _gate_approval(ctx: GateContext) -> list[str]:
    receipt_path, _ = project_path(ctx.root, APPROVAL_RECEIPT_OUTPUT, ("outputs/bp",))
    try:
        document = compile_blueprint(load_working_bundle(ctx.root))
        receipt = load_object(receipt_path) if receipt_path.is_file() else None
        verify_approval_receipt(document, receipt, at=ctx.extra.get("at"))
    except ContractError as exc:
        return list(exc.errors)
    return []


# P3-3: BP content gates an evidence-advance re-runs (content gate registry).
BP_REJUDGE_GATES = GateRegistry((
    GateSpec("bp.compile.validate", "bp", ("maintain",), ("outputs/bp/00_input/**", "outputs/bp/10_working/**"),
             1, "doc", _gate_compile, description="working sources compile and validate"),
    GateSpec("bp.readiness.derived", "bp", ("maintain",),
             (WORKING_FILES["gap-conflict-register"], WORKING_FILES["business-readiness"],
              WORKING_FILES["background-card"]), 1, "doc", _gate_readiness,
             description="business readiness equals its derivation from the gap register"),
    GateSpec("bp.approval-receipt.current", "bp", ("maintain",), (APPROVAL_RECEIPT_OUTPUT,), 1, "doc",
             _gate_approval, description="the approval receipt binds the new semantics and is effective"),
))


def _bp_advance(
    root: Path,
    *,
    candidate_lane: bool,
    event: dict[str, Any],
    previous_event: dict[str, Any],
    anchor_event: dict[str, Any],
    transition: dict[str, Any] | None,
    versions: dict[str, int],
    source_read_set: dict[str, str],
    approval_receipt_sha256: str | None,
    old_document: dict[str, Any] | None,
    new_document: dict[str, Any],
    affected_ids: list[str],
) -> dict[str, Any]:
    """ADVANCE section of a BP facts change: a deterministic recompute of verified sources.

    Evidence: the working sources that changed since the tip (all of them when
    the tip did not record them) and, on the published lane, the current
    approval receipt bound to the new semantics plus the candidate event that
    already carried them, when there is one.
    """

    recorded = previous_event.get("working_sources")
    changed_sources = sorted(
        path for path, value in source_read_set.items()
        if not isinstance(recorded, dict) or recorded.get(path) != value
    ) or sorted(source_read_set)
    refs = [f"{path}#sha256={source_read_set[path]}" for path in changed_sources]
    selection = [
        (gate.id, [APPROVAL_RECEIPT_OUTPUT] if gate.id == "bp.approval-receipt.current" else changed_sources)
        for gate in BP_REJUDGE_GATES
        if not (candidate_lane and gate.id == "bp.approval-receipt.current")
    ]
    result = run_content_gates(
        BP_REJUDGE_GATES, selection,
        GateContext(root=root, changed_paths=frozenset(changed_sources), extra={"at": event.get("maintained_at")}),
    )
    if result["verdict"] != "PASS":
        failing = [row for row in result["gates_run"] if row["result"] != "PASS"]
        raise _maintenance_error(
            "MAINTAIN_EVIDENCE_DRIFT",
            "content re-judgement of the advanced BP facts did not pass",
            hash_type="facts_sha256",
            conflict_object=failing[0]["gate"],
            expected="all selected gates PASS",
            actual=f"{result['verdict']}: {len(result['violations'])} violations in {len(failing)} gates",
            retryable=False,
            recovery_action="fix the reported BP violations, then rerun the same maintenance",
            reason_code="ADVANCE_REJUDGE_FAILED",
            details={"verdict": result["verdict"], "violations": result["violations"][:50],
                     "gates_run": result["gates_run"]},
        )
    if not candidate_lane:
        refs.append(f"{APPROVAL_RECEIPT_OUTPUT}#sha256={approval_receipt_sha256}")
        tip = _candidate_tip(root)
        if tip is not None and (tip.get("after") or {}).get("facts_sha256") == event["after"]["facts_sha256"]:
            tip_ref = f"{CANDIDATE_EVENT_ROOT}/{tip['event_id']}.yaml"
            tip_sha = _path_sha256(root / tip_ref)
            if tip_sha is not None:
                refs.append(f"{tip_ref}#sha256={tip_sha}")
    affected = {item for item in affected_ids if ID_RE.fullmatch(item)}
    affected.update(_changed_semantic_ids(old_document, new_document))
    advance = build_advance(
        basis="deterministic-recompute",
        actor=str(event["actor"]),
        reason=str(event["reason"]),
        evidence_refs=refs,
        evidence_sha256=digest({
            "approval_receipt_sha256": approval_receipt_sha256,
            "working_sources": source_read_set,
        }),
        old_anchor=anchor_of(anchor_event.get("after"), anchor_event.get("fingerprint_versions")),
        new_anchor=anchor_of(event["after"], versions),
        affected_ids=sorted(affected),
        rejudge=to_rejudge(result, changed_sources),
        transition=transition,
    )
    errors = validate_advance(
        advance,
        event=event,
        previous_after=previous_event.get("after") if isinstance(previous_event.get("after"), dict) else None,
        lane="bp",
        previous_fingerprint_versions=previous_event.get("fingerprint_versions"),
    )
    if errors:
        raise _maintenance_error(
            "MAINTAIN_EVIDENCE_DRIFT",
            "BP ADVANCE section is not acceptable",
            hash_type="facts_sha256",
            conflict_object=str(event.get("subject_id")),
            expected="valid pomaster-advance/v1 section",
            actual="; ".join(errors[:5]),
            retryable=False,
            recovery_action="rerun with an explicit BP owner --actor and a concrete --reason",
            reason_code="ADVANCE_INVALID",
            details={"errors": errors[:50]},
        )
    return advance


def plan_bp_maintenance(
    project_root: Path,
    *,
    task_id: str,
    review_range: str,
    reviewed_at: str,
    actor: str,
    decision: str,
    reviewed_paths: list[str],
    affected_ids: list[str],
    changed_outputs: list[str],
    validations: list[str],
    evidence: list[str],
    reason: str,
    blockers: list[str],
    allow_rebind: bool = False,
    allow_takeover: bool = False,
    actor_explicit: bool = True,
    reason_explicit: bool = True,
) -> dict[str, Any]:
    """Build one BP-owned payload set for root collection or atomic BP-only commit.

    Lanes: a ``published`` compile maintains the ``bp-blueprint`` chain and its
    published pair; a ``draft``/``compiled`` candidate maintains the separate
    ``bp-blueprint-candidate`` chain under ``outputs/bp/20_candidate`` and never
    touches the published pair (P2-12).

    Three-class judgement of the published pair on disk against the chain tip
    (legal-advance contract): equal facts are legal (``exact``,
    ``provenance-rewrite`` or ``renderer-upgrade``); different facts that equal
    the deterministic compile of the working sources are legal
    (``recompute-equal``); anything else is ``TAMPER_SUSPECTED``.  A facts change
    against the tip is an ``evidence-advance`` that needs an explicit actor and
    reason (``actor_explicit`` / ``reason_explicit``; the BP CLI requires both)
    and carries an ADVANCE section whose evidence is the current approval
    receipt plus the working sources.
    """

    if not actor.strip():
        raise ContractError("actor must be non-empty")
    iso_time(reviewed_at, "reviewed_at")
    for index, value in enumerate(reviewed_paths):
        safe_relative(value, f"reviewed_paths[{index}]")
        if value.startswith(".trellis/") and value != MANUAL_OUTPUT:
            raise ContractError("BP maintenance must not own Trellis files")
    for index, value in enumerate(changed_outputs):
        safe_relative(value, f"changed_outputs[{index}]")
        if value != MANUAL_OUTPUT and value != "outputs/bp" and not value.startswith("outputs/bp/"):
            raise ContractError("changed_outputs must stay under outputs/bp or name the canonical BP guide")
    root = project_root.resolve()
    source_read_set = _source_read_set(root)
    publish_files, document = build_publish_outputs(root)
    candidate_lane = (document.get("blueprint") or {}).get("artifact_state") != "published"
    lane = CANDIDATE_LANE if candidate_lane else PUBLISHED_LANE
    subject_id = lane["subject_id"]
    event_root = lane["event_root"]
    # BP-01: only the published lane needs a current approval receipt; a
    # candidate is by definition not approved yet.
    approval_receipt_sha256 = (
        None if candidate_lane else _require_current_approval(root, document, at=reviewed_at)
    )
    observed_source_read_set = _source_read_set(root)
    if observed_source_read_set != source_read_set:
        raise _maintenance_error(
            "MAINTAIN_EVIDENCE_DRIFT",
            "BP working sources changed while planning maintenance",
            hash_type="facts_sha256",
            conflict_object="outputs/bp/10_working",
            expected=digest(source_read_set),
            actual=digest(observed_source_read_set),
            retryable=True,
            recovery_action="rerun the BP maintenance dry-run from current working sources",
        )
    blueprint_path, _ = project_path(root, BLUEPRINT_OUTPUT, ("outputs/bp",))
    guide_path, _ = project_path(root, MANUAL_OUTPUT, (".trellis/spec/guides/product",))
    versions = dict(BP_FINGERPRINT_VERSIONS)
    candidate_bindings = blueprint_artifact_bindings(
        document, publish_files[blueprint_path], publish_files[guide_path], facts_version=versions["facts"],
    )
    previous_event, _ = _load_previous_event(root, **lane)
    # P2-1: events without a compatibility tip.  A takeover records them; any
    # other plan refuses them after its own event path was checked, so an
    # occupied event path still answers with the more specific collision.
    orphaned_event_ids = detect_orphan_events(root, event_root) if previous_event is None else []
    if candidate_lane:
        # The candidate chain owns no disk artifacts: its "current state" is
        # the previous candidate event's after-state.
        previous_after = previous_event.get("after") if previous_event is not None else None
        before_bindings: dict[str, Any] = {
            key: (previous_after.get(key) if isinstance(previous_after, dict) else None)
            for key in candidate_bindings
        }
        trusted_current = True
        raw_current: dict[str, Any] = {"blueprint": None, "guide": None}
    else:
        before_bindings, trusted_current, raw_current = _current_artifact_state(
            root, allow_takeover=allow_takeover
        )
    anchor_event, transition = _bp_versioned_anchor(
        previous_event, raw_current.get("document") if trusted_current else None, versions,
    )
    boundary: dict[str, Any] | None = None
    if not candidate_lane and anchor_event is not None and trusted_current:
        boundary = _judge_published_boundary(
            anchor_event, before_bindings, candidate_bindings, raw_current, document,
        )

    event_evidence = [{"ref": value} for value in sorted(set(evidence))]
    if transition is None and _same_maintenance_intent(
        previous_event,
        task_id=task_id,
        review_range=review_range,
        reviewed_at=reviewed_at,
        actor=actor.strip(),
        reason=reason.strip(),
        decision=decision,
        evidence=event_evidence,
        after=candidate_bindings,
        reviewed_paths=reviewed_paths,
        affected_ids=affected_ids,
        validations=validations,
        blockers=blockers,
    ):
        event = previous_event
        decision = str(event.get("decision", decision))
        event_path = f"{event_root}/{event['event_id']}.yaml"
        event_payload = canonical_bytes(event)
    else:
        anchor_after = (anchor_event or {}).get("after") if anchor_event is not None else None
        anchor_facts = anchor_after.get("facts_sha256") if isinstance(anchor_after, dict) else None
        candidate_event_id: str | None = None
        advance_needed = False
        if orphaned_event_ids and allow_takeover:
            event_type = "takeover"
        elif candidate_lane and previous_event is None:
            event_type = "initial-publish"
        elif not candidate_lane and raw_current["blueprint"] is None and raw_current["guide"] is None:
            event_type = "initial-publish"
        elif trusted_current and before_bindings.get("authority_sha256") != candidate_bindings["authority_sha256"]:
            if not allow_rebind:
                raise _maintenance_error(
                    "MAINTAIN_REBIND_REQUIRED",
                    "BP owner, subject, or scope identity changed",
                    hash_type="authority_sha256",
                    conflict_object=subject_id,
                    expected=str(before_bindings.get("authority_sha256")),
                    actual=candidate_bindings["authority_sha256"],
                    retryable=False,
                    recovery_action="review the authority change, then rerun with --rebind, --actor, and --reason",
                )
            event_type = "rebind"
        elif not trusted_current:
            event_type = "takeover"
        elif previous_event is None:
            candidate_tip = _candidate_tip(root)
            if (
                candidate_tip is not None
                and (candidate_tip.get("after") or {}).get("facts_sha256") == candidate_bindings["facts_sha256"]
                and before_bindings.get("facts_sha256") == candidate_bindings["facts_sha256"]
            ):
                # The published chain opens from the approved candidate it promotes.
                event_type = "initial-publish"
                candidate_event_id = str(candidate_tip["event_id"])
            else:
                event_type = "legacy-baseline-observed"
        elif anchor_facts != candidate_bindings["facts_sha256"]:
            if not (actor_explicit and reason_explicit):
                raise _advance_evidence_required(
                    subject_id=subject_id,
                    anchor_facts=anchor_facts,
                    planned_facts=candidate_bindings["facts_sha256"],
                    actor_explicit=actor_explicit,
                    reason_explicit=reason_explicit,
                    task_id=task_id,
                    review_range=review_range,
                    reviewed_at=reviewed_at,
                )
            event_type = "evidence-advance"
            advance_needed = True
        else:
            event_type = "provenance-advance"

        if candidate_lane:
            publish_changes: list[str] = []
            recorded = previous_event.get("working_sources") if previous_event is not None else None
            claimable = {
                path for path, value in source_read_set.items()
                if not isinstance(recorded, dict) or recorded.get(path) != value
            }
        else:
            publish_changes = [
                relative
                for path, relative in ((blueprint_path, BLUEPRINT_OUTPUT), (guide_path, MANUAL_OUTPUT))
                if _path_sha256(path) != _bytes_sha256(publish_files[path])
            ]
            claimable = set(publish_changes)
        unsupported_claims = sorted(set(changed_outputs) - claimable)
        if unsupported_claims:
            raise ContractError(
                "changed_outputs are not changed payloads in the combined BP plan: "
                + ", ".join(unsupported_claims)
            )
        all_changed_outputs = sorted(set(changed_outputs) | set(publish_changes))
        if decision in {"already_current", "no_relevant_impact"} and all_changed_outputs:
            raise ContractError(f"{decision} maintenance plan has changed BP outputs")
        if decision == "changed" and not all_changed_outputs:
            raise ContractError("changed maintenance plan requires changed_outputs")
        provenance = {
            "task_id": task_id,
            "review_range": review_range,
            "actor": actor.strip(),
            "reason": reason.strip(),
            "evidence": event_evidence,
        }
        provenance_sha256 = digest(provenance)
        before = dict(before_bindings)
        before["provenance_sha256"] = (
            previous_event.get("provenance_sha256") if previous_event is not None else None
        )
        after: dict[str, str | None] = dict(candidate_bindings)
        after["provenance_sha256"] = provenance_sha256
        event = build_maintenance_event(
            component_id="what-bp-should-do",
            subject_id=subject_id,
            previous_event_id=previous_event.get("event_id") if previous_event is not None else None,
            task_id=task_id,
            review_range=review_range,
            actor=actor.strip(),
            reason=reason.strip(),
            maintained_at=reviewed_at,
            event_type=event_type,
            before=before,
            after=after,
            evidence=event_evidence,
            changed_outputs=all_changed_outputs,
            compatibility_view=lane["receipt_output"],
        )
        event.update({
            "reviewed_at": reviewed_at,
            "decision": decision,
            "reviewed_paths": sorted(set(reviewed_paths)),
            "affected_stable_ids": sorted(set(affected_ids)),
            "validations": sorted(set(validations)),
            "blockers": sorted(set(blockers)),
            "fingerprint_versions": versions,
        })
        event["working_sources"] = dict(source_read_set)
        if transition is not None:
            event["transition"] = transition
        if boundary is not None:
            event["boundary"] = boundary
        if candidate_event_id is not None:
            event["candidate_event_id"] = candidate_event_id
        if event_type == "takeover" and orphaned_event_ids:
            event["orphaned_event_ids"] = orphaned_event_ids
        if advance_needed:
            assert previous_event is not None and anchor_event is not None
            event["advance"] = _bp_advance(
                root,
                candidate_lane=candidate_lane,
                event=event,
                previous_event=previous_event,
                anchor_event=anchor_event,
                transition=transition,
                versions=versions,
                source_read_set=source_read_set,
                approval_receipt_sha256=approval_receipt_sha256,
                old_document=raw_current.get("document") if boundary is None or boundary["kind"] != "recompute-equal" else None,
                new_document=document,
                affected_ids=affected_ids,
            )
        unsigned = dict(event)
        unsigned.pop("event_id", None)
        event["event_id"] = maintenance_event_id(unsigned)
        event_path, event_payload, _ = ensure_immutable_event(
            root, event_root=event_root, event=event
        )
        unexplained = [value for value in orphaned_event_ids if value != event["event_id"]]
        if unexplained and not allow_takeover:
            raise _orphan_bp_error(unexplained, **lane)

    current = dict(event["after"])
    receipt = build_maintenance_receipt(
        task_id=task_id,
        review_range=review_range,
        reviewed_at=reviewed_at,
        actor=actor.strip(),
        decision=decision,
        reviewed_paths=reviewed_paths,
        affected_ids=affected_ids,
        changed_outputs=list(event.get("changed_outputs", [])),
        validations=validations,
        evidence=evidence,
        reason=reason,
        blockers=blockers,
        subject_id=subject_id,
        event_type=str(event["event_type"]),
        event_id=str(event["event_id"]),
        event_ref=event_path,
        event_sha256=_bytes_sha256(event_payload),
        previous_event_id=event.get("previous_event_id"),
        before_bindings=dict(event["before"]),
        current_bindings=current,
        provenance_sha256=str(event["provenance_sha256"]),
    )
    event_receipt = deepcopy(receipt)
    event_receipt.update({
        "document_type": "bp-maintenance-event-receipt",
        "compatibility_view": lane["receipt_output"],
        "immutable": True,
    })
    event_receipt_path = f"{event_root}/{event['event_id']}.receipt.yaml"
    event_receipt_payload = canonical_bytes(event_receipt)
    _ensure_immutable_event_receipt(
        root, relative=event_receipt_path, payload=event_receipt_payload, event_root=event_root,
    )
    receipt.update({
        "event_receipt_ref": event_receipt_path,
        "event_receipt_sha256": _bytes_sha256(event_receipt_payload),
    })
    receipt_path, _ = project_path(root, lane["receipt_output"], ("outputs/bp",))
    receipt_payload = canonical_bytes(receipt)
    files = {
        **({} if candidate_lane else publish_files),
        project_path(root, event_path, ("outputs/bp",))[0]: event_payload,
        project_path(root, event_receipt_path, ("outputs/bp",))[0]: event_receipt_payload,
        receipt_path: receipt_payload,
    }
    target_expected_sha256 = {path: _path_sha256(path) for path in files}
    expected_sha256 = dict(target_expected_sha256)
    expected_sha256.update({root / relative: value for relative, value in source_read_set.items()})
    read_set_sha256: dict[str, str | None] = dict(source_read_set)
    if not candidate_lane:
        read_set_sha256[APPROVAL_RECEIPT_OUTPUT] = approval_receipt_sha256
    for path, expected in target_expected_sha256.items():
        read_set_sha256[path.relative_to(root).as_posix()] = expected
    payloads = {path.relative_to(root).as_posix(): payload for path, payload in files.items()}
    return {
        "payloads": payloads,
        "files": files,
        "expected_sha256": expected_sha256,
        "read_set_sha256": read_set_sha256,
        "event": event,
        "event_path": event_path,
        "event_payload": event_payload,
        "event_receipt": event_receipt,
        "event_receipt_path": event_receipt_path,
        "event_receipt_payload": event_receipt_payload,
        "compatibility_receipt": receipt,
        "receipt_path": lane["receipt_output"],
        "receipt_payload": receipt_payload,
        "bindings": current,
        "lane": "candidate" if candidate_lane else "published",
    }


def atomic_write_set(
    files: dict[Path, bytes],
    *,
    protect_generated: bool = True,
    expected_sha256: dict[Path, str | None] | None = None,
) -> list[str]:
    if not files:
        return []
    common = Path(os.path.commonpath([str(path.parent) for path in files]))
    common.mkdir(parents=True, exist_ok=True)
    for path, expected in sorted((expected_sha256 or {}).items(), key=lambda item: str(item[0])):
        actual = _path_sha256(path)
        if actual != expected:
            raise _maintenance_error(
                "MAINTAIN_CONTENT_CONFLICT",
                f"BP maintenance target changed after planning: {path}",
                hash_type="artifact_sha256",
                conflict_object=str(path),
                expected=expected,
                actual=actual,
                retryable=True,
                recovery_action="rerun the BP maintenance dry-run against current bytes",
            )
    if protect_generated:
        for path in files:
            if not path.exists():
                continue
            if path.suffix == ".md" and MARKER.encode("utf-8") not in path.read_bytes()[:256]:
                raise ContractError(f"refusing to overwrite non-generated Markdown: {path}")
            if path.name == "bp-blueprint.yaml":
                current = load_object(path)
                if current.get("document_type") != "bp-blueprint" or current.get("authority") != "bp-owner":
                    raise ContractError(f"refusing to overwrite non-blueprint file: {path}")
    stage = Path(tempfile.mkdtemp(prefix=".bp-contract-stage-", dir=common))
    backups: dict[Path, bytes | None] = {}
    written: list[Path] = []
    try:
        staged: dict[Path, Path] = {}
        for index, (target, payload) in enumerate(sorted(files.items(), key=lambda item: str(item[0]))):
            candidate = stage / f"{index:03d}-{target.name}"
            candidate.write_bytes(payload)
            staged[target] = candidate
        for target, candidate in staged.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            backups[target] = target.read_bytes() if target.exists() else None
            if backups[target] == candidate.read_bytes():
                continue
            os.replace(candidate, target)
            written.append(target)
    except BaseException:
        for target in reversed(written):
            before = backups[target]
            if before is None:
                target.unlink(missing_ok=True)
            else:
                rollback = stage / f"rollback-{len(written)}-{target.name}"
                rollback.write_bytes(before)
                os.replace(rollback, target)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return [str(path) for path in written]


def publish_plan(project_root: Path, files: dict[Path, bytes]) -> list[dict[str, Any]]:
    root = project_root.resolve()
    result = []
    for path, payload in sorted(files.items(), key=lambda item: str(item[0])):
        current = path.read_bytes() if path.is_file() else None
        result.append({
            "path": path.relative_to(root).as_posix(),
            "status": "unchanged" if current == payload else ("changed" if current is not None else "added"),
            "sha256": hashlib.sha256(payload).hexdigest(),
        })
    return result


PROMOTED_STATES = {"artifact_state": "published", "approval_state": "approved", "effective_state": "effective"}


def plan_promotion(project_root: Path, *, receipt_path: Path, at: str) -> dict[str, Any]:
    """Plan the promotion of the compiled candidate to published (P2-11, PM-BP-02).

    The approval receipt must currently approve the candidate compiled from the
    working sources (schema 2 semantic binding, id/version, scope, effective at
    ``at``).  Promotion then sets the background card's three lifecycle fields,
    recompiles, and returns the background card, the published blueprint and
    its deterministic guide as one write set.  A receipt read from elsewhere is
    also placed at the canonical receipt path, where maintenance and frontend
    ingestion look for it.  The semantic fingerprint is unchanged by promotion,
    so the same receipt keeps approving the published form.
    """

    root = project_root.resolve()
    iso_time(at, "promotion time")
    bundle = load_working_bundle(root)
    candidate = compile_blueprint(bundle)
    state = candidate["blueprint"].get("artifact_state")
    if state == "draft":
        raise ContractError("only a compiled candidate can be promoted; artifact_state is draft")
    receipt_target, _ = project_path(root, APPROVAL_RECEIPT_OUTPUT, ("outputs/bp",))
    source = receipt_path if receipt_path.is_absolute() else root / receipt_path
    source = source.resolve()
    try:
        source.relative_to(root)
    except ValueError as exc:
        raise ContractError("approval receipt must live inside the project root") from exc
    if not source.is_file():
        raise ContractError(f"approval receipt is missing: {source.relative_to(root).as_posix()}")
    receipt_payload = source.read_bytes()
    receipt = load_object(source)
    verify_approval_receipt(candidate, receipt, at=at)

    card_target, card_relative = project_path(root, WORKING_FILES["background-card"], ("outputs/bp",))
    card = deepcopy(bundle["background-card"])
    card["blueprint"].update(PROMOTED_STATES)
    promoted_bundle = {**bundle, "background-card": card}
    document = compile_blueprint(promoted_bundle)
    verify_approval_receipt(document, receipt, at=at)
    blueprint_target, _ = project_path(root, BLUEPRINT_OUTPUT, ("outputs/bp",))
    manual_target, _ = project_path(root, MANUAL_OUTPUT, (".trellis/spec/guides/product",))
    files: dict[Path, bytes] = {
        blueprint_target: canonical_bytes(document),
        manual_target: render_manual(document),
    }
    if state != "published":
        files[card_target] = canonical_bytes(card)
    if source != receipt_target:
        files[receipt_target] = receipt_payload
    return {
        "files": files,
        "document": document,
        "receipt": receipt,
        "from_state": state,
        "expected_sha256": {card_target: _path_sha256(card_target)},
        "card_path": card_relative,
    }


def validate_delta(document: dict[str, Any], baseline: dict[str, Any]) -> None:
    validate_blueprint(baseline)
    validate_forbidden(document, "blueprint-decision-delta")
    if document.get("schema_version") != 2 or document.get("document_type") != "blueprint-decision-delta":
        raise ContractError("delta must be schema_version=2 blueprint-decision-delta")
    if document.get("authority") != "bp-owner":
        raise ContractError("delta authority must be bp-owner")
    delta = document.get("delta")
    if not isinstance(delta, dict):
        raise ContractError("delta.delta must be an object")
    stable_id(delta.get("id"), "delta.id")
    require_text(delta, "version", "delta")
    if delta.get("base_blueprint_version") != baseline["blueprint"]["version"]:
        raise ContractError("delta base_blueprint_version does not match baseline")
    if delta.get("base_blueprint_sha256") != baseline["blueprint"]["sha256"]:
        raise ContractError("delta base_blueprint_sha256 does not match baseline")
    require_text(delta, "owner", "delta")
    iso_time(delta.get("approved_at"), "delta.approved_at")
    if delta.get("approval_state") != "approved":
        raise ContractError("delta approval_state must be approved")
    stable_id(delta.get("approval_ref"), "delta.approval_ref")
    affected = set(id_list(delta.get("affected_ids"), "delta.affected_ids"))
    baseline_ids = set(baseline["scope_ids"]) | {item["id"] for values in baseline["semantic_model"].values() for item in values}
    unknown_affected = sorted(affected - baseline_ids)
    if unknown_affected:
        raise ContractError("delta affected_ids are outside the baseline: " + ", ".join(unknown_affected))
    changes = _records(delta.get("changes"), "delta.changes")
    change_ids: set[str] = set()
    resolutions = 0
    for index, change in enumerate(changes):
        identity = stable_id(change.get("id"), f"delta.changes[{index}].id")
        if identity in change_ids:
            raise ContractError(f"duplicate delta change ID: {identity}")
        change_ids.add(identity)
        target = stable_id(change.get("target_id"), f"delta.changes[{index}].target_id")
        if target not in affected:
            raise ContractError(f"delta.changes[{index}].target_id is not in affected_ids")
        require_text(change, "decision", f"delta.changes[{index}]")
        refs = id_list(change.get("resolves_feedback_ids"), f"delta.changes[{index}].resolves_feedback_ids")
        resolutions += len(refs)
    if not resolutions:
        raise ContractError("delta changes require resolution references")
    id_list(delta.get("supersedes"), "delta.supersedes", allow_empty=True)
    exceptions = _records(delta.get("exceptions"), "delta.exceptions", allow_empty=True)
    for index, exception in enumerate(exceptions):
        location = f"delta.exceptions[{index}]"
        stable_id(exception.get("id"), f"{location}.id")
        for key in ("owner", "business_consequence", "compensation"):
            require_text(exception, key, location)
        id_list(exception.get("scope_ids"), f"{location}.scope_ids")
        iso_time(exception.get("expires_at"), f"{location}.expires_at")
        stable_id(exception.get("approval_ref"), f"{location}.approval_ref")
        if not isinstance(exception.get("invalidation_conditions"), list) or not exception["invalidation_conditions"]:
            raise ContractError(f"{location}.invalidation_conditions must be non-empty")


def resolve_delta_output(project_root: Path, relative: str, delta_id: str) -> tuple[Path, str]:
    target, rel = project_path(project_root, relative, ("outputs/bp/30_publish/decision-deltas",))
    if target.name != f"{delta_id}.yaml":
        raise ContractError(f"delta output filename must be {delta_id}.yaml")
    return target, rel


def build_maintenance_receipt(
    *, task_id: str, review_range: str, reviewed_at: str, decision: str, reviewed_paths: list[str],
    affected_ids: list[str], changed_outputs: list[str], validations: list[str], evidence: list[str],
    reason: str, blockers: list[str], actor: str | None = None, subject_id: str | None = None,
    event_type: str | None = None, event_id: str | None = None, event_ref: str | None = None,
    event_sha256: str | None = None, previous_event_id: str | None = None,
    before_bindings: dict[str, str | None] | None = None,
    current_bindings: dict[str, str | None] | None = None,
    provenance_sha256: str | None = None,
) -> dict[str, Any]:
    if not task_id.strip() or not review_range.strip() or not reason.strip():
        raise ContractError("task_id, review_range and reason must be non-empty")
    iso_time(reviewed_at, "reviewed_at")
    if decision not in {"changed", "already_current", "no_relevant_impact", "blocked"}:
        raise ContractError("maintenance decision is invalid")
    for index, value in enumerate(reviewed_paths):
        safe_relative(value, f"reviewed_paths[{index}]")
        if value.startswith(".trellis/") and value != MANUAL_OUTPUT:
            raise ContractError("BP maintenance must not own Trellis files")
    for index, value in enumerate(changed_outputs):
        safe_relative(value, f"changed_outputs[{index}]")
        if value != MANUAL_OUTPUT and value != "outputs/bp" and not value.startswith("outputs/bp/"):
            raise ContractError("changed_outputs must stay under outputs/bp or name the canonical BP guide")
    normalized_ids = id_list(affected_ids, "affected_ids", allow_empty=True)
    if decision == "changed" and not changed_outputs:
        raise ContractError("changed maintenance receipt requires changed_outputs")
    if decision == "blocked" and (not blockers or not evidence):
        raise ContractError("blocked maintenance receipt requires blockers and evidence")
    if decision in {"already_current", "no_relevant_impact"} and changed_outputs:
        raise ContractError(f"{decision} receipt must not claim changed_outputs")
    receipt = {
        "schema_version": 1,
        "document_type": "bp-maintenance-receipt",
        "component_id": "what-bp-should-do",
        "load_state": "loaded",
        "task_id": task_id,
        "review_range": review_range,
        "reviewed_at": reviewed_at,
        "decision": decision,
        "reviewed_paths": sorted(set(reviewed_paths)),
        "affected_stable_ids": sorted(normalized_ids),
        "changed_outputs": sorted(set(changed_outputs)),
        "validations": sorted(set(validations)),
        "evidence": sorted(set(evidence)),
        "reason": reason,
        "blockers": sorted(set(blockers)),
    }
    event_fields = (event_id, event_ref, event_sha256, subject_id, event_type, current_bindings)
    if any(value is not None for value in event_fields):
        if not all(value is not None for value in event_fields):
            raise ContractError("event-aware BP receipt requires event identity, subject, type and current bindings")
        if actor is None or not actor.strip():
            raise ContractError("event-aware BP receipt requires actor")
        if not isinstance(current_bindings, dict):
            raise ContractError("event-aware BP receipt requires current bindings")
        for field in (
            "authority_sha256", "facts_sha256", "artifact_sha256",
            "blueprint_artifact_sha256", "guide_source_sha256", "guide_body_sha256",
            "guide_artifact_sha256", "provenance_sha256",
        ):
            value = current_bindings.get(field)
            if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
                raise ContractError(f"current bindings require {field}")
        if not isinstance(event_sha256, str) or not SHA256_RE.fullmatch(event_sha256):
            raise ContractError("event_sha256 must be lowercase SHA-256")
        receipt.update({
            "subject_id": subject_id,
            "actor": actor.strip(),
            "event_type": event_type,
            "event_id": event_id,
            "latest_event_id": event_id,
            "event_ref": event_ref,
            "event_sha256": event_sha256,
            "previous_event_id": previous_event_id,
            "authority_sha256": current_bindings["authority_sha256"],
            "facts_sha256": current_bindings["facts_sha256"],
            "artifact_sha256": current_bindings["artifact_sha256"],
            "provenance_sha256": provenance_sha256 or current_bindings["provenance_sha256"],
            "hashes": {
                "authority_sha256": current_bindings["authority_sha256"],
                "facts_sha256": current_bindings["facts_sha256"],
                "artifact_sha256": current_bindings["artifact_sha256"],
                "provenance_sha256": provenance_sha256 or current_bindings["provenance_sha256"],
            },
            "before": dict(before_bindings or {}),
            "after": dict(current_bindings),
            "current_artifact_bindings": dict(current_bindings),
        })
    return receipt
