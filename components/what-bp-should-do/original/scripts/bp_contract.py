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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _guide_frontmatter import render_frontmatter  # noqa: E402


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
RECEIPT_OUTPUT = "outputs/bp/30_publish/bp-maintenance-receipt.yaml"
MARKER = "<!-- POMASTER-GENERATED: BP-BLUEPRINT-V1; DO NOT EDIT -->"
FRONTMATTER = render_frontmatter(
    guide_id="guide:product:blueprint",
    owner="what-bp-should-do",
    authority="canonical",
    status="verified",
)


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


def id_list(value: Any, location: str, *, required: bool = False) -> list[str]:
    if not isinstance(value, list) or (required and not value):
        raise ContractError(f"{location} must be {'a non-empty ' if required else 'a '}stable-ID list")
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
    refs = id_list(record.get("evidence_refs"), f"{location}.evidence_refs", required=True)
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


def _records(value: Any, location: str, *, required: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or (required and not value):
        raise ContractError(f"{location} must be {'a non-empty ' if required else 'an '}object list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ContractError(f"{location}[{index}] must be an object")
        result.append(item)
    return result


def validate_source_register(document: dict[str, Any]) -> tuple[set[str], set[str]]:
    validate_base(document, "source-register", "source-register")
    sources = _records(document.get("sources"), "source-register.sources", required=True)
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
        evidence = _records(source.get("evidence"), f"{location}.evidence", required=True)
        for evidence_index, item in enumerate(evidence):
            evidence_location = f"{location}.evidence[{evidence_index}]"
            evidence_id = stable_id(item.get("id"), f"{evidence_location}.id")
            if evidence_id in evidence_ids:
                raise ContractError(f"duplicate evidence ID: {evidence_id}")
            evidence_ids.add(evidence_id)
            require_text(item, "locator", evidence_location)
            require_text(item, "summary", evidence_location)
    return source_ids, evidence_ids


def validate_background(document: dict[str, Any], evidence_ids: set[str]) -> None:
    validate_base(document, "background-card", "background-card")
    blueprint = document.get("blueprint")
    if not isinstance(blueprint, dict):
        raise ContractError("background-card.blueprint must be an object")
    stable_id(blueprint.get("id"), "background-card.blueprint.id")
    for key in ("version", "issued_by"):
        require_text(blueprint, key, "background-card.blueprint")
    iso_time(blueprint.get("issued_at"), "background-card.blueprint.issued_at")
    if blueprint.get("approval_state") != "approved" or blueprint.get("effective_state") != "effective":
        raise ContractError("published blueprint metadata must be approved and effective")
    id_list(document.get("scope_ids"), "background-card.scope_ids", required=True)
    refs = id_list(document.get("evidence_refs"), "background-card.evidence_refs", required=True)
    unknown = sorted(set(refs) - evidence_ids)
    if unknown:
        raise ContractError("background-card references unknown evidence: " + ", ".join(unknown))
    if not isinstance(document.get("background"), dict) or not document["background"]:
        raise ContractError("background-card.background must be a non-empty object")


def validate_claims(document: dict[str, Any], evidence_ids: set[str]) -> set[str]:
    validate_base(document, "claim-register", "claim-register")
    claims = _records(document.get("claims"), "claim-register.claims", required=True)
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
        records = _records(raw, f"semantic_model.{collection}")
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


def validate_simple_register(document: dict[str, Any], document_type: str, fields: Iterable[str]) -> set[str]:
    validate_base(document, document_type, document_type)
    identities: set[str] = set()
    for field in fields:
        for index, item in enumerate(_records(document.get(field), f"{document_type}.{field}")):
            identity = stable_id(item.get("id"), f"{document_type}.{field}[{index}].id")
            if identity in identities:
                raise ContractError(f"duplicate {document_type} ID: {identity}")
            identities.add(identity)
    return identities


def validate_trace(document: dict[str, Any], known_ids: set[str]) -> None:
    validate_base(document, "business-traceability-graph", "business-traceability-graph")
    nodes = _records(document.get("nodes"), "business-traceability-graph.nodes")
    node_ids = {stable_id(item.get("id"), "trace node.id") for item in nodes}
    if len(node_ids) != len(nodes):
        raise ContractError("trace nodes contain duplicate IDs")
    unknown_nodes = sorted(node_ids - known_ids)
    if unknown_nodes:
        raise ContractError("trace nodes reference unknown business IDs: " + ", ".join(unknown_nodes))
    for index, edge in enumerate(_records(document.get("edges"), "business-traceability-graph.edges")):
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


def validate_readiness(document: dict[str, Any], scope_ids: set[str]) -> None:
    validate_base(document, "business-readiness", "business-readiness")
    scopes = _records(document.get("scopes"), "business-readiness.scopes", required=True)
    seen: set[str] = set()
    for index, item in enumerate(scopes):
        identity = stable_id(item.get("id"), f"business-readiness.scopes[{index}].id")
        seen.add(identity)
        if item.get("state") not in {"ready", "conditional", "blocked"}:
            raise ContractError(f"business-readiness.scopes[{index}].state is invalid")
        id_list(item.get("blocker_ids"), f"business-readiness.scopes[{index}].blocker_ids")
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
    gap_ids = validate_simple_register(bundle["gap-conflict-register"], "gap-conflict-register", ("gaps", "conflicts"))
    decision_ids = validate_simple_register(bundle["decision-register"], "decision-register", ("decisions",))
    # Evidence fragments are first-class trace nodes, enabling an explicit
    # evidence -> claim -> semantic chain for graph consumers.
    known_ids = evidence_ids | semantic_ids | claim_ids | gap_ids | decision_ids
    validate_trace(bundle["business-traceability-graph"], known_ids)
    background = bundle["background-card"]
    validate_readiness(bundle["business-readiness"], set(background["scope_ids"]))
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
    if blueprint.get("approval_state") != "approved" or blueprint.get("effective_state") != "effective":
        raise ContractError("published blueprint must be approved and effective")
    if blueprint.get("sha256") != blueprint_fingerprint(document):
        raise ContractError("blueprint.sha256 does not match the canonical business payload")
    id_list(document.get("scope_ids"), "scope_ids", required=True)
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
        for item in _records(collection, "semantic collection")
    }
    statuses = _records(document.get("inherited_statuses"), "inherited_statuses", required=True)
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


def render_manual(document: dict[str, Any]) -> bytes:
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
        f"- 权威：`{document['authority']}`；审批：`{document['blueprint']['approval_state']}`；生效：`{document['blueprint']['effective_state']}`",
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
        FRONTMATTER
        + MARKER + "\n"
        + f"<!-- Blueprint-SHA256: {document['blueprint']['sha256']} -->\n"
        + f"<!-- Body-SHA256: {hashlib.sha256(body_text.encode('utf-8')).hexdigest()} -->\n"
        + "<!-- BODY -->\n"
    )
    return (header + body_text).encode("utf-8")


def build_publish_outputs(project_root: Path) -> tuple[dict[Path, bytes], dict[str, Any]]:
    root = project_root.resolve()
    document = compile_blueprint(load_working_bundle(root))
    blueprint_target, _ = project_path(root, BLUEPRINT_OUTPUT, ("outputs/bp",))
    manual_target, _ = project_path(root, MANUAL_OUTPUT, (".trellis/spec/guides/product/BP-BLUEPRINT.md",))
    return {blueprint_target: canonical_bytes(document), manual_target: render_manual(document)}, document


def atomic_write_set(files: dict[Path, bytes], *, protect_generated: bool = True) -> list[str]:
    if not files:
        return []
    common = Path(os.path.commonpath([str(path.parent) for path in files]))
    common.mkdir(parents=True, exist_ok=True)
    if protect_generated:
        for path in files:
            if not path.exists():
                continue
            if path.suffix == ".md" and MARKER.encode("utf-8") not in path.read_bytes()[:512]:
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
    affected = set(id_list(delta.get("affected_ids"), "delta.affected_ids", required=True))
    baseline_ids = set(baseline["scope_ids"]) | {item["id"] for values in baseline["semantic_model"].values() for item in values}
    unknown_affected = sorted(affected - baseline_ids)
    if unknown_affected:
        raise ContractError("delta affected_ids are outside the baseline: " + ", ".join(unknown_affected))
    changes = _records(delta.get("changes"), "delta.changes", required=True)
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
        refs = id_list(change.get("resolves_feedback_ids"), f"delta.changes[{index}].resolves_feedback_ids", required=True)
        resolutions += len(refs)
    if not resolutions:
        raise ContractError("delta changes require resolution references")
    id_list(delta.get("supersedes"), "delta.supersedes")
    exceptions = _records(delta.get("exceptions"), "delta.exceptions")
    for index, exception in enumerate(exceptions):
        location = f"delta.exceptions[{index}]"
        stable_id(exception.get("id"), f"{location}.id")
        for key in ("owner", "business_consequence", "compensation"):
            require_text(exception, key, location)
        id_list(exception.get("scope_ids"), f"{location}.scope_ids", required=True)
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
    reason: str, blockers: list[str],
) -> dict[str, Any]:
    if not task_id.strip() or not review_range.strip() or not reason.strip():
        raise ContractError("task_id, review_range and reason must be non-empty")
    iso_time(reviewed_at, "reviewed_at")
    if decision not in {"changed", "already_current", "no_relevant_impact", "blocked"}:
        raise ContractError("maintenance decision is invalid")
    for index, value in enumerate(reviewed_paths):
        safe_relative(value, f"reviewed_paths[{index}]")
        if value.startswith(".trellis/"):
            raise ContractError("BP maintenance must not own Trellis files")
    for index, value in enumerate(changed_outputs):
        safe_relative(value, f"changed_outputs[{index}]")
        if (
            value != "outputs/bp"
            and not value.startswith("outputs/bp/")
            and value != ".trellis/spec/guides/product/BP-BLUEPRINT.md"
        ):
            raise ContractError("changed_outputs must stay under outputs/bp or be the guides BP-BLUEPRINT.md")
    normalized_ids = id_list(affected_ids, "affected_ids")
    if decision == "changed" and not changed_outputs:
        raise ContractError("changed maintenance receipt requires changed_outputs")
    if decision == "blocked" and (not blockers or not evidence):
        raise ContractError("blocked maintenance receipt requires blockers and evidence")
    if decision in {"already_current", "no_relevant_impact"} and changed_outputs:
        raise ContractError(f"{decision} receipt must not claim changed_outputs")
    return {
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
