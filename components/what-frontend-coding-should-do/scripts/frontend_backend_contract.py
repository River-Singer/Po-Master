#!/usr/bin/env python3
"""Shared validation and normalization for PoMaster handoff documents.

The frontend proposal compiler, v3 document validator, source manager, and
backend receiver all consume this module.  Human-authored ``.yaml`` inputs may
use ordinary safe YAML; generated machine documents remain canonical JSON so
their bytes and digests are stable on every platform.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
STABLE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
AUTHORITY_STATES = {"proposal", "confirmed", "baseline", "changed"}
IMPLEMENTATION_STATES = {"planned", "discovered", "verified", "stale", "missing"}
AUTHORITY_ROLES = {"backend-owner", "api-owner"}
USAGE_STATES = {"planned", "discovered", "verified", "stale", "missing"}
EVIDENCE_KINDS = {"test", "runtime", "contract", "api-capture", "consumer-contract", "provider-verification"}
DRIFT_STATES = {"open", "resolved"}
SCOPE_STATES = {"current", "future", "deferred"}
TRANSPORT_PROTOCOLS = {"http-openapi-3.1", "graphql", "rpc", "event", "other"}
ARCHITECTURE_DIMENSIONS = {
    "code_organization",
    "rendering",
    "state_ownership",
    "ui_composition",
    "deployment_topology",
    "repository_topology",
    "client_backend_adaptation",
    "transport_protocol",
    "realtime_async",
    "domain_rule_placement",
}
ARCHITECTURE_STATES = {"unknown", "proposed", "accepted", "rejected", "superseded", "not_applicable"}
APPLICABILITY_STATES = {"unknown", "applicable", "not_applicable"}
BOUNDARY_ROLES = {"undecided", "consumer-view", "bff", "domain-service", "external-integration"}
BOUNDARY_STATES = {"proposed", "accepted", "rejected", "superseded"}
RESPONSE_OUTCOMES = {"intake", "in-review", "needs-change", "rejected", "confirmed", "baseline", "changed"}


class ContractModelError(ValueError):
    """A source or response violates the shared handoff model."""


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def digest_value(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _assert_json_value(value: Any, location: str = "document") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ContractModelError(f"{location} contains a non-finite number")
    if value is None or isinstance(value, (str, int, float, bool)):
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _assert_json_value(item, f"{location}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractModelError(f"{location} contains a non-string mapping key")
            _assert_json_value(item, f"{location}.{key}")
        return
    raise ContractModelError(f"{location} contains a non-JSON YAML value: {type(value).__name__}")


def _load_yaml(text: str, path: Path) -> Any:
    try:
        import yaml  # type: ignore
        from yaml.tokens import AliasToken, AnchorToken, ScalarToken, TagToken  # type: ignore
    except ImportError as exc:
        raise ContractModelError(
            f"{path}: ordinary YAML requires PyYAML; JSON-compatible YAML remains supported"
        ) from exc

    for token in yaml.scan(text):
        if isinstance(token, (AliasToken, AnchorToken, TagToken)):
            raise ContractModelError(f"{path}: YAML anchors, aliases, and explicit tags are forbidden")
        if isinstance(token, ScalarToken) and token.style is None and token.value.lower() in {
            ".nan", ".inf", "+.inf", "-.inf"
        }:
            raise ContractModelError(f"{path}: non-finite YAML numbers are forbidden")

    class UniqueKeyLoader(yaml.SafeLoader):
        pass

    # PyYAML defaults to YAML 1.1 coercions. Replace its ambiguous scalar
    # resolvers with a JSON-compatible YAML 1.2 subset.
    UniqueKeyLoader.yaml_implicit_resolvers = deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
    rejected_tags = {
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:timestamp",
    }
    for initial, resolvers in list(UniqueKeyLoader.yaml_implicit_resolvers.items()):
        UniqueKeyLoader.yaml_implicit_resolvers[initial] = [
            item for item in resolvers if item[0] not in rejected_tags
        ]
    UniqueKeyLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$", re.IGNORECASE), list("tTfF")
    )
    UniqueKeyLoader.add_implicit_resolver(
        "tag:yaml.org,2002:int", re.compile(r"^-?(?:0|[1-9][0-9]*)$"), list("-0123456789")
    )
    UniqueKeyLoader.add_implicit_resolver(
        "tag:yaml.org,2002:float",
        re.compile(
            r"^-?(?:(?:0|[1-9][0-9]*)\.[0-9]+|(?:0|[1-9][0-9]*)(?:[eE][+-]?[0-9]+)|(?:0|[1-9][0-9]*)\.[0-9]+(?:[eE][+-]?[0-9]+))$"
        ),
        list("-0123456789"),
    )

    def construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge" or key_node.value == "<<":
                raise ContractModelError(f"{path}: YAML merge keys are forbidden")
            key = loader.construct_object(key_node, deep=deep)
            if key in result:
                raise ContractModelError(f"{path}: duplicate YAML key {key!r}")
            result[key] = loader.construct_object(value_node, deep=deep)
        return result

    UniqueKeyLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping
    )
    try:
        return yaml.load(text, Loader=UniqueKeyLoader)
    except ContractModelError:
        raise
    except yaml.YAMLError as exc:
        raise ContractModelError(f"cannot parse safe YAML {path}: {exc}") from exc


def load_object(path: Path | str) -> dict[str, Any]:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise ContractModelError(f"cannot read handoff document {source}: {exc}") from exc
    try:
        def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, item in pairs:
                if key in result:
                    raise ContractModelError(f"{source}: duplicate JSON key {key!r}")
                result[key] = item
            return result

        def reject_constant(value: str) -> Any:
            raise ContractModelError(f"{source}: non-finite JSON number {value} is forbidden")

        value = json.loads(text, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
    except json.JSONDecodeError:
        value = _load_yaml(text, source)
    _assert_json_value(value)
    if not isinstance(value, dict):
        raise ContractModelError(f"{source}: document root must be an object")
    return value


def require_text(record: dict[str, Any], key: str, location: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ContractModelError(f"{location}.{key} must be a non-empty string")
    return value.strip()


def require_sha(value: Any, location: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ContractModelError(f"{location} must be a 64-character lowercase SHA-256")
    return value


def require_id(value: Any, location: str) -> str:
    if not isinstance(value, str) or not STABLE_ID_RE.fullmatch(value):
        raise ContractModelError(f"{location} must be a stable ID, got {value!r}")
    return value


def require_id_list(value: Any, location: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractModelError(f"{location} must be a {'possibly empty' if allow_empty else 'non-empty'} stable-ID list")
    result = [require_id(item, f"{location}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ContractModelError(f"{location} contains duplicate IDs")
    return sorted(result)


def require_records(value: Any, location: str, *, allow_empty: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise ContractModelError(f"{location} must be a {'possibly empty' if allow_empty else 'non-empty'} object list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ContractModelError(f"{location}[{index}] must be an object")
        record = deepcopy(item)
        require_id(record.get("id"), f"{location}[{index}].id")
        result.append(record)
    result.sort(key=lambda item: item["id"])
    ids = [item["id"] for item in result]
    if len(ids) != len(set(ids)):
        raise ContractModelError(f"{location} contains duplicate IDs")
    return result


def validate_index(raw: dict[str, Any]) -> dict[str, Any]:
    if raw.get("schema_version") != 3 or raw.get("document_type") != "frontend-backend-handoff-index":
        raise ContractModelError(
            "handoff index must be a schema_version=3 frontend-backend-handoff-index"
        )
    result = deepcopy(raw)
    require_sha(result.get("blueprint_sha256"), "handoff_index.blueprint_sha256")
    result["feature_ids"] = require_id_list(
        result.get("feature_ids"), "handoff_index.feature_ids", allow_empty=True
    )
    require_sha(result.get("source_digest"), "handoff_index.source_digest")
    if result.get("contract_id") is not None:
        result["contract_id"] = require_id(result.get("contract_id"), "handoff_index.contract_id")
    if result.get("proposal_version") is not None:
        result["proposal_version"] = require_text(result, "proposal_version", "handoff_index")
    return result


def repository_path(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractModelError(f"{location} must be a non-empty repository-relative path")
    raw = value.replace("\\", "/")
    pure = PurePosixPath(raw)
    if pure.is_absolute() or ":" in pure.parts[0] or any(part in {"", ".", ".."} for part in pure.parts):
        raise ContractModelError(f"{location} must be a safe repository-relative path: {value!r}")
    return pure.as_posix()


def validate_field(field: dict[str, Any], location: str) -> dict[str, Any]:
    result = deepcopy(field)
    for key in ("name", "semantic", "type"):
        require_text(result, key, location)
    if not isinstance(result.get("nullable"), bool):
        raise ContractModelError(f"{location}.nullable must be boolean")
    if "enum_ref" in result:
        require_id(result["enum_ref"], f"{location}.enum_ref")
    for key in ("unit", "format", "source", "editability", "sensitivity", "legacy_alias"):
        if key in result and result[key] is not None and not isinstance(result[key], str):
            raise ContractModelError(f"{location}.{key} must be a string or null")
    for key in ("precision", "scale"):
        if key in result and result[key] is not None and not isinstance(result[key], int):
            raise ContractModelError(f"{location}.{key} must be an integer or null")
    return result


def _validate_applicability(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractModelError(f"{location} must be an object")
    result = deepcopy(value)
    state = result.get("applicability")
    if state not in APPLICABILITY_STATES:
        raise ContractModelError(f"{location}.applicability must be unknown/applicable/not_applicable")
    require_text(result, "reason", location)
    return result


def validate_operation(operation: dict[str, Any], location: str) -> dict[str, Any]:
    result = deepcopy(operation)
    require_id(result.get("id"), f"{location}.id")
    require_text(result, "summary", location)
    method = require_text(result, "method", location).upper()
    if method not in METHODS:
        raise ContractModelError(f"{location}.method is unsupported: {method}")
    result["method"] = method
    path = require_text(result, "path", location)
    if not path.startswith("/") or "://" in path:
        raise ContractModelError(f"{location}.path must be relative to a service root and start with /")
    scope = result.get("scope", "current")
    if scope not in SCOPE_STATES:
        raise ContractModelError(f"{location}.scope must be current/future/deferred")
    result["scope"] = scope

    for key in ("request_fields", "response_fields"):
        fields = require_records(result.get(key), f"{location}.{key}", allow_empty=True)
        result[key] = [validate_field(field, f"{location}.{key}[{field['id']}]") for field in fields]
        names = [field["name"] for field in result[key]]
        if len(names) != len(set(names)):
            raise ContractModelError(f"{location}.{key} contains duplicate transport field names")

    enums = require_records(result.get("enums"), f"{location}.enums", allow_empty=True)
    enum_ids = {item["id"] for item in enums}
    for enum in enums:
        require_text(enum, "name", f"{location}.enums[{enum['id']}]")
        values = enum.get("values")
        if not isinstance(values, list) or not values or not all(isinstance(item, str) and item for item in values):
            raise ContractModelError(f"{location}.enums[{enum['id']}].values must be a non-empty string list")
    result["enums"] = enums
    for key in ("request_fields", "response_fields"):
        for field in result[key]:
            if field.get("enum_ref") and field["enum_ref"] not in enum_ids:
                raise ContractModelError(f"{location}.{key} references unknown enum {field['enum_ref']}")

    errors = require_records(result.get("errors"), f"{location}.errors")
    for error in errors:
        item_location = f"{location}.errors[{error['id']}]"
        for key in ("code", "meaning", "frontend_recovery"):
            require_text(error, key, item_location)
        if not isinstance(error.get("http_status"), int) or not 100 <= error["http_status"] <= 599:
            raise ContractModelError(f"{item_location}.http_status must be an HTTP status integer")
        if "retryable" in error and not isinstance(error["retryable"], bool):
            raise ContractModelError(f"{item_location}.retryable must be boolean")
    result["errors"] = errors

    for key in ("auth", "permission", "idempotency", "concurrency"):
        value = result.get(key)
        if not isinstance(value, dict):
            raise ContractModelError(f"{location}.{key} must be an object")
        require_text(value, "policy" if key in {"auth", "permission"} else "strategy", f"{location}.{key}")

    semantic_gaps: list[str] = []
    for key in ("transaction", "partial_success", "file_transfer", "async_processing"):
        if key in result:
            result[key] = _validate_applicability(result[key], f"{location}.{key}")
        else:
            semantic_gaps.append(key)
    for key in ("examples", "acceptance_scenarios"):
        if key in result:
            result[key] = require_records(result[key], f"{location}.{key}", allow_empty=True)
        else:
            semantic_gaps.append(key)
    result["semantic_gaps"] = sorted(semantic_gaps)
    semantic = deepcopy(result)
    semantic.pop("operation_digest", None)
    result["operation_digest"] = digest_value(semantic)
    return result


def validate_architecture_decision(record: dict[str, Any], location: str) -> dict[str, Any]:
    result = deepcopy(record)
    require_id(result.get("id"), f"{location}.id")
    if result.get("dimension") not in ARCHITECTURE_DIMENSIONS:
        raise ContractModelError(f"{location}.dimension is not a registered architecture dimension")
    require_text(result, "scope", location)
    if result.get("applicability") not in APPLICABILITY_STATES:
        raise ContractModelError(f"{location}.applicability must be unknown/applicable/not_applicable")
    require_text(result, "current_observed_state", location)
    options = result.get("options")
    if not isinstance(options, list) or not all(isinstance(item, str) and item.strip() for item in options):
        raise ContractModelError(f"{location}.options must be a string list")
    state = result.get("decision_state")
    if state not in ARCHITECTURE_STATES:
        raise ContractModelError(f"{location}.decision_state is invalid")
    selected = result.get("selected_value")
    if state in {"accepted", "superseded", "not_applicable"} and not isinstance(selected, str):
        raise ContractModelError(f"{location}.selected_value is required for {state}")
    for key in ("rationale", "accountable_owner", "reassessment_trigger"):
        require_text(result, key, location)
    evidence_refs = result.get("evidence_refs")
    if not isinstance(evidence_refs, list) or not all(isinstance(item, str) and item.strip() for item in evidence_refs):
        raise ContractModelError(f"{location}.evidence_refs must be a string list")
    decision_ref = result.get("decision_ref")
    if state in {"accepted", "superseded"} and (not isinstance(decision_ref, str) or not decision_ref.strip()):
        raise ContractModelError(f"{location}.decision_ref is required for {state}")
    if decision_ref is not None and not isinstance(decision_ref, str):
        raise ContractModelError(f"{location}.decision_ref must be a string or null")
    return result


def validate_candidate_boundary(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractModelError(f"{location} must be an object")
    result = deepcopy(value)
    if result.get("role") not in BOUNDARY_ROLES:
        raise ContractModelError(f"{location}.role is invalid")
    if result.get("decision_state") not in BOUNDARY_STATES:
        raise ContractModelError(f"{location}.decision_state is invalid")
    require_text(result, "requested_owner", location)
    alternatives = result.get("alternatives")
    if not isinstance(alternatives, list) or not alternatives or any(item not in BOUNDARY_ROLES - {"undecided"} for item in alternatives):
        raise ContractModelError(f"{location}.alternatives must list supported boundary roles")
    require_text(result, "consequence_summary", location)
    if result["decision_state"] in {"accepted", "superseded"}:
        require_text(result, "decision_ref", location)
    return result


def validate_authority(feature: dict[str, Any], location: str) -> None:
    state = feature.get("authority_state")
    if state not in AUTHORITY_STATES:
        raise ContractModelError(f"{location}.authority_state is invalid: {state!r}")
    authority = feature.get("backend_authority_ref")
    if state == "proposal":
        if authority not in (None, {}):
            raise ContractModelError(f"{location} is a proposal and cannot carry a backend approval")
        return
    if not isinstance(authority, dict):
        raise ContractModelError(f"{location}.backend_authority_ref is required")
    role = require_text(authority, "role", f"{location}.backend_authority_ref")
    if role not in AUTHORITY_ROLES:
        raise ContractModelError(f"{location}.backend_authority_ref.role must be backend-owner/api-owner；Frontend 不得自批")
    for key in ("accountable_owner", "approval_ref", "approved_at"):
        require_text(authority, key, f"{location}.backend_authority_ref")
    if state == "baseline":
        require_text(authority, "contract_version", f"{location}.backend_authority_ref")
        require_text(authority, "authoritative_source", f"{location}.backend_authority_ref")
        require_sha(authority.get("authoritative_sha256"), f"{location}.backend_authority_ref.authoritative_sha256")
    if state == "changed":
        for key in ("previous_version", "contract_version", "impact", "compatibility", "migration", "rollback"):
            require_text(authority, key, f"{location}.backend_authority_ref")


def validate_feature(raw: dict[str, Any], blueprint_sha256: str, expected_id: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    location = f"feature[{expected_id}]"
    if raw.get("schema_version") != 3 or raw.get("document_type") != "frontend-backend-feature-source":
        raise ContractModelError(f"{location} must be a schema_version=3 frontend-backend-feature-source")
    if require_id(raw.get("feature_id"), f"{location}.feature_id") != expected_id:
        raise ContractModelError(f"{location}.feature_id does not match the index/file name")
    if require_sha(raw.get("blueprint_sha256"), f"{location}.blueprint_sha256") != blueprint_sha256:
        raise ContractModelError(f"{location}.blueprint_sha256 does not match the index")
    result = deepcopy(raw)
    capability = result.get("capability")
    if not isinstance(capability, dict):
        raise ContractModelError(f"{location}.capability must be an object")
    require_id(capability.get("id"), f"{location}.capability.id")
    require_text(capability, "summary", f"{location}.capability")
    require_text(capability, "requested_owner", f"{location}.capability")
    for key in ("business_task_ids", "page_scene_ids", "acceptance_ids"):
        capability[key] = require_id_list(capability.get(key), f"{location}.capability.{key}")
    scope = capability.get("scope", "current")
    if scope not in SCOPE_STATES:
        raise ContractModelError(f"{location}.capability.scope must be current/future/deferred")
    capability["scope"] = scope
    validate_authority(result, location)
    if result.get("implementation_state") not in IMPLEMENTATION_STATES:
        raise ContractModelError(f"{location}.implementation_state is invalid")

    transport = result.get("transport")
    if not isinstance(transport, dict):
        raise ContractModelError(f"{location}.transport must be an object")
    protocol = transport.get("protocol", "http-openapi-3.1")
    if protocol not in TRANSPORT_PROTOCOLS:
        raise ContractModelError(f"{location}.transport.protocol is invalid")
    transport["protocol"] = protocol
    operations = require_records(transport.get("operations"), f"{location}.transport.operations")
    normalized_operations = [validate_operation(item, f"{location}.transport.operations[{item['id']}]") for item in operations]
    routes = [(item["method"], item["path"]) for item in normalized_operations]
    if len(routes) != len(set(routes)):
        raise ContractModelError(
            f"{location}.transport.operations contains duplicate method/path routes"
        )
    transport["operations"] = normalized_operations
    operation_digests = {item["id"]: item["operation_digest"] for item in normalized_operations}

    evidence = require_records(result.get("integration_evidence"), f"{location}.integration_evidence", allow_empty=True)
    for item in evidence:
        item_location = f"{location}.integration_evidence[{item['id']}]"
        if item.get("kind") not in EVIDENCE_KINDS:
            raise ContractModelError(f"{item_location}.kind is invalid")
        for key in ("reference", "verified_at", "version_or_sha256"):
            require_text(item, key, item_location)
    evidence_ids = {item["id"] for item in evidence}

    blockers: list[dict[str, str]] = []
    if protocol != "http-openapi-3.1":
        blockers.append({"code": "UNSUPPORTED-PROTOCOL", "feature_id": expected_id, "message": f"{protocol} requires a protocol-specific adapter"})
    usages = require_records(result.get("frontend_usage"), f"{location}.frontend_usage", allow_empty=result.get("implementation_state") == "missing")
    normalized_usages: list[dict[str, Any]] = []
    for usage in usages:
        item_location = f"{location}.frontend_usage[{usage['id']}]"
        operation_id = require_id(usage.get("operation_id"), f"{item_location}.operation_id")
        if operation_id not in operation_digests:
            raise ContractModelError(f"{item_location}.operation_id references an unknown operation")
        state = usage.get("state")
        if state not in USAGE_STATES:
            raise ContractModelError(f"{item_location}.state is invalid")
        normalized = deepcopy(usage)
        if state == "planned":
            require_text(normalized, "planned_ref", item_location)
            for forbidden in ("file_path", "symbol", "file_sha256", "operation_digest"):
                if forbidden in normalized:
                    raise ContractModelError(f"{item_location} is planned and cannot claim {forbidden}")
        else:
            normalized["file_path"] = repository_path(normalized.get("file_path"), f"{item_location}.file_path")
            require_text(normalized, "symbol", item_location)
            require_sha(normalized.get("file_sha256"), f"{item_location}.file_sha256")
            actual_digest = require_sha(normalized.get("operation_digest"), f"{item_location}.operation_digest")
            if actual_digest != operation_digests[operation_id]:
                blockers.append({"code": "OPERATION-DIGEST-DRIFT", "feature_id": expected_id, "message": f"{operation_id} frontend usage is not bound to the current operation semantics"})
            refs = require_id_list(normalized.get("evidence_refs"), f"{item_location}.evidence_refs", allow_empty=state != "verified")
            unknown = sorted(set(refs) - evidence_ids)
            if unknown:
                raise ContractModelError(f"{item_location}.evidence_refs references unknown evidence: {', '.join(unknown)}")
            normalized["evidence_refs"] = refs
        normalized_usages.append(normalized)

    drift = require_records(result.get("drift"), f"{location}.drift", allow_empty=True)
    for item in drift:
        item_location = f"{location}.drift[{item['id']}]"
        for key in ("aspect", "expected", "actual", "impact", "owner"):
            require_text(item, key, item_location)
        if item.get("resolution_state") not in DRIFT_STATES:
            raise ContractModelError(f"{item_location}.resolution_state must be open/resolved")
        if item["resolution_state"] == "open":
            blockers.append({"code": "UNRESOLVED-CONTRACT-DRIFT", "feature_id": expected_id, "message": f"{item['id']} remains unresolved: {item['impact']}"})

    usage_states = {item["state"] for item in normalized_usages}
    implementation_state = result["implementation_state"]
    if implementation_state == "planned" and usage_states - {"planned"}:
        raise ContractModelError(f"{location} is planned but frontend_usage claims implementation")
    if implementation_state == "verified":
        if not normalized_usages or usage_states != {"verified"}:
            raise ContractModelError(f"{location} verified requires all frontend_usage to be verified")
        missing = sorted(set(operation_digests) - {item["operation_id"] for item in normalized_usages})
        if missing:
            raise ContractModelError(f"{location} verified does not cover operations: {', '.join(missing)}")
        if not evidence:
            raise ContractModelError(f"{location} verified requires integration_evidence")
    if implementation_state in {"stale", "missing"}:
        blockers.append({"code": "IMPLEMENTATION-NOT-CURRENT", "feature_id": expected_id, "message": f"implementation_state={implementation_state}"})

    architecture = require_records(result.get("architecture_decisions", []), f"{location}.architecture_decisions", allow_empty=True)
    architecture = [validate_architecture_decision(item, f"{location}.architecture_decisions[{item['id']}]") for item in architecture]
    if "candidate_boundary" in result:
        result["candidate_boundary"] = validate_candidate_boundary(result["candidate_boundary"], f"{location}.candidate_boundary")
    for key in ("decision_requests", "candidate_resources", "formula_catalog", "consumer_interactions", "field_mappings", "integration_scenarios"):
        result[key] = require_records(result.get(key, []), f"{location}.{key}", allow_empty=True)
    responsibility_bindings = require_records(
        result.get("responsibility_bindings", []),
        f"{location}.responsibility_bindings",
        allow_empty=True,
    )
    normalized_responsibility_bindings: list[dict[str, Any]] = []
    for index, binding in enumerate(responsibility_bindings):
        binding_location = f"{location}.responsibility_bindings[{index}]"
        normalized_responsibility_bindings.append({
            **deepcopy(binding),
            "id": require_id(binding.get("id"), f"{binding_location}.id"),
            "responsibility_id": require_id(
                binding.get("responsibility_id"), f"{binding_location}.responsibility_id"
            ),
            "action_id": require_id(binding.get("action_id"), f"{binding_location}.action_id"),
            "capability_id": require_id(
                binding.get("capability_id"), f"{binding_location}.capability_id"
            ),
            "operation_ids": require_id_list(
                binding.get("operation_ids"), f"{binding_location}.operation_ids"
            ),
        })
    binding_ids = [item["id"] for item in normalized_responsibility_bindings]
    if len(binding_ids) != len(set(binding_ids)):
        raise ContractModelError(f"{location}.responsibility_bindings contains duplicate IDs")
    for resource in result["candidate_resources"]:
        item_location = f"{location}.candidate_resources[{resource['id']}]"
        if resource.get("role") != "candidate-api-resource":
            raise ContractModelError(f"{item_location}.role must be candidate-api-resource, never database-schema")
        require_text(resource, "summary", item_location)
        resource["fields"] = [validate_field(item, f"{item_location}.fields[{item['id']}]") for item in require_records(resource.get("fields"), f"{item_location}.fields", allow_empty=True)]

    result["capability"] = capability
    result["transport"] = transport
    result["frontend_usage"] = sorted(normalized_usages, key=lambda item: item["id"])
    result["integration_evidence"] = evidence
    result["drift"] = drift
    result["architecture_decisions"] = architecture
    result["responsibility_bindings"] = sorted(
        normalized_responsibility_bindings, key=lambda item: item["id"]
    )
    return result, sorted(blockers, key=lambda item: (item.get("feature_id", ""), item["code"], item["message"]))


def validate_responsibility_binding(value: Any, location: str = "contract.responsibility_binding") -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractModelError(f"{location} must be an object; legacy contracts require migration")
    result = deepcopy(value)
    for key in ("matrix_id", "matrix_version"):
        require_text(result, key, location)
    for key in ("matrix_semantic_sha256", "denominator_sha256", "artifact_sha256"):
        result[key] = require_sha(result.get(key), f"{location}.{key}")
    if result.get("path") != "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml":
        raise ContractModelError(f"{location}.path must use the canonical matrix path")
    result["responsibility_ids"] = require_id_list(
        result.get("responsibility_ids"), f"{location}.responsibility_ids", allow_empty=True
    )
    return result


def proposal_readiness(features: list[dict[str, Any]]) -> dict[str, Any]:
    semantic_gaps = sorted({f"{feature['feature_id']}:{operation['id']}:{gap}" for feature in features for operation in feature["transport"]["operations"] for gap in operation.get("semantic_gaps", [])})
    present_dimensions = {item["dimension"] for feature in features for item in feature.get("architecture_decisions", [])}
    architecture_gaps = sorted(ARCHITECTURE_DIMENSIONS - present_dimensions)
    decision_gaps = sorted({feature["feature_id"] for feature in features if not feature.get("decision_requests")})
    return {
        "proposal_complete": bool(features) and not semantic_gaps and not architecture_gaps and not decision_gaps,
        "semantic_gaps": semantic_gaps,
        "architecture_dimension_gaps": architecture_gaps,
        "decision_request_gaps": decision_gaps,
    }


def proposal_binding(contract: dict[str, Any], candidate_openapi_sha256: str) -> dict[str, str]:
    contract_id = contract.get("contract_id")
    if not isinstance(contract_id, str) or not contract_id.strip():
        contract_id = f"CONTRACT-HANDOFF-{contract['source_digest'][:12].upper()}"
    else:
        contract_id = require_id(contract_id, "contract.contract_id")
    version = contract.get("proposal_version")
    if not isinstance(version, str) or not version.strip():
        version = "legacy-v3"
    else:
        version = version.strip()
    semantic = {
        "schema_version": contract["schema_version"],
        "document_type": contract["document_type"],
        "producer_role": contract["producer_role"],
        "blueprint_sha256": contract["blueprint_sha256"],
        "source_digest": contract["source_digest"],
        "feature_ids": contract["feature_ids"],
        "features": contract["features"],
        "candidate_openapi_sha256": candidate_openapi_sha256,
        "responsibility_binding": contract.get("responsibility_binding"),
    }
    return {"contract_id": contract_id, "version": version, "sha256": digest_value(semantic)}


def validate_proposal_binding(value: Any, location: str = "proposal_binding") -> dict[str, str]:
    if not isinstance(value, dict):
        raise ContractModelError(f"{location} must be an object")
    contract_id = require_id(value.get("contract_id"), f"{location}.contract_id")
    version = require_text(value, "version", location)
    sha256 = require_sha(value.get("sha256"), f"{location}.sha256")
    return {"contract_id": contract_id, "version": version, "sha256": sha256}


def validate_compiled_contract(raw: dict[str, Any]) -> dict[str, Any]:
    if raw.get("schema_version") != 3 or raw.get("document_type") != "frontend-backend-contract":
        raise ContractModelError(
            "compiled contract must be a schema_version=3 frontend-backend-contract"
        )
    result = deepcopy(raw)
    if result.get("producer_role") != "frontend":
        raise ContractModelError("compiled contract producer_role must be frontend")
    blueprint_sha256 = require_sha(result.get("blueprint_sha256"), "contract.blueprint_sha256")
    require_sha(result.get("source_digest"), "contract.source_digest")
    result["contract_id"] = require_id(result.get("contract_id"), "contract.contract_id")
    result["proposal_version"] = require_text(result, "proposal_version", "contract")
    feature_ids = require_id_list(result.get("feature_ids"), "contract.feature_ids", allow_empty=True)
    features = result.get("features")
    if not isinstance(features, list) or not all(isinstance(item, dict) for item in features):
        raise ContractModelError("contract.features must be an object list")
    actual_feature_ids = [item.get("feature_id") for item in features]
    if actual_feature_ids != feature_ids:
        raise ContractModelError("contract.features must match the sorted feature_ids exactly")
    normalized_features = [
        validate_feature(item, blueprint_sha256, feature_id)[0]
        for feature_id, item in zip(feature_ids, features)
    ]
    if normalized_features != features:
        raise ContractModelError("contract.features are not the shared model's normalized form")
    candidate = result.get("candidate_openapi")
    if not isinstance(candidate, dict):
        raise ContractModelError("contract.candidate_openapi must be an object")
    if candidate.get("path") != "outputs/handoffs/frontend-to-backend/candidate-openapi.yaml":
        raise ContractModelError(
            "contract.candidate_openapi.path is outside the canonical proposal lane"
        )
    candidate_sha256 = require_sha(candidate.get("sha256"), "contract.candidate_openapi.sha256")
    if candidate.get("state") != "proposal":
        raise ContractModelError("contract.candidate_openapi.state must remain proposal")
    result["feature_ids"] = feature_ids
    result["features"] = normalized_features
    result["responsibility_binding"] = validate_responsibility_binding(
        result.get("responsibility_binding")
    )
    context = result.get("compiled_context")
    if not isinstance(context, dict):
        raise ContractModelError("contract.compiled_context must be an object")
    require_text(context, "task_id", "contract.compiled_context")
    require_text(context, "review_range", "contract.compiled_context")
    authority_states = {item["authority_state"] for item in normalized_features}
    expected_authority = (
        "proposal" if not authority_states or "proposal" in authority_states
        else "changed" if "changed" in authority_states
        else "confirmed" if "confirmed" in authority_states
        else "baseline"
    )
    if result.get("authority_state") != expected_authority:
        raise ContractModelError("contract.authority_state does not match normalized features")
    implementation_states = {item["implementation_state"] for item in normalized_features}
    expected_implementation = next(
        (state for state in ("missing", "stale", "planned", "discovered", "verified") if state in implementation_states),
        "planned",
    )
    if result.get("implementation_state") != expected_implementation:
        raise ContractModelError("contract.implementation_state does not match normalized features")
    binding = validate_proposal_binding(result.get("proposal_binding"))
    if binding != proposal_binding(result, candidate_sha256):
        raise ContractModelError(
            "contract.proposal_binding is not current for its normalized semantics"
        )
    result["proposal_binding"] = binding
    return result


def validate_backend_response(raw: dict[str, Any], expected_binding: dict[str, str] | None = None) -> dict[str, Any]:
    if raw.get("schema_version") != 1 or raw.get("document_type") not in {"backend-contract-response-source", "backend-contract-response"}:
        raise ContractModelError("backend response must use schema_version=1 and a backend-contract-response document type")
    result = deepcopy(raw)
    result["proposal_binding"] = validate_proposal_binding(result.get("proposal_binding"))
    if expected_binding is not None and result["proposal_binding"] != expected_binding:
        raise ContractModelError("backend response proposal ID/version/hash does not match the current frontend proposal")
    require_id(result.get("response_id"), "backend_response.response_id")
    outcome = result.get("outcome")
    if outcome not in RESPONSE_OUTCOMES:
        raise ContractModelError(f"backend_response.outcome is invalid: {outcome!r}")
    owner = result.get("accountable_owner")
    if not isinstance(owner, dict):
        raise ContractModelError("backend_response.accountable_owner must be an object")
    owner_role = require_text(owner, "role", "backend_response.accountable_owner")
    if owner_role not in {"backend-owner", "api-owner", "architecture-owner"}:
        raise ContractModelError("backend_response.accountable_owner.role is invalid")
    for key in ("id", "evidence_ref", "recorded_at"):
        require_text(owner, key, "backend_response.accountable_owner")
    scope = result.get("scope")
    if not isinstance(scope, dict) or scope.get("contract_scope") not in {"full", "partial"}:
        raise ContractModelError("backend_response.scope.contract_scope must be full/partial")
    for key in ("feature_ids", "operation_ids", "architecture_decision_ids"):
        scope[key] = require_id_list(scope.get(key, []), f"backend_response.scope.{key}", allow_empty=True)
    if not any(scope[key] for key in ("feature_ids", "operation_ids", "architecture_decision_ids")):
        raise ContractModelError("backend_response.scope must identify at least one reviewed proposal item")
    if outcome in {"needs-change", "rejected"}:
        reasons = result.get("reasons")
        if not isinstance(reasons, list) or not reasons or not all(isinstance(item, str) and item.strip() for item in reasons):
            raise ContractModelError(f"backend_response.reasons is required for {outcome}")
    if outcome in {"confirmed", "baseline", "changed"}:
        require_text(result, "decision_ref", "backend_response")
        if owner_role == "architecture-owner" and (scope["feature_ids"] or scope["operation_ids"]):
            raise ContractModelError(
                "architecture-owner cannot confirm, baseline, or change API feature/operation scope"
            )
    if outcome == "baseline" and owner_role == "architecture-owner":
        raise ContractModelError("architecture-owner cannot issue an API baseline")
    authority = result.get("authoritative_reference")
    if outcome == "baseline":
        if not isinstance(authority, dict):
            raise ContractModelError("baseline response requires authoritative_reference")
        require_text(authority, "source", "backend_response.authoritative_reference")
        require_text(authority, "version", "backend_response.authoritative_reference")
        require_sha(authority.get("sha256"), "backend_response.authoritative_reference.sha256")
    if outcome == "changed":
        change = result.get("controlled_change")
        if not isinstance(change, dict):
            raise ContractModelError("changed response requires controlled_change")
        for key in ("previous_version", "version", "impact", "compatibility", "migration", "rollback"):
            require_text(change, key, "backend_response.controlled_change")
        if change["previous_version"] == change["version"]:
            raise ContractModelError("controlled_change.version must differ from previous_version")
    if result.get("business_truth_effect", "none") != "none":
        raise ContractModelError("backend response cannot rewrite BP-owned business truth")
    decisions = require_records(result.get("architecture_decisions", []), "backend_response.architecture_decisions", allow_empty=True)
    authoritative_architecture = [
        item for item in decisions if item.get("decision_state") in {"accepted", "superseded"}
    ]
    if authoritative_architecture and owner_role != "architecture-owner":
        raise ContractModelError(
            "accepted/superseded architecture decisions require an architecture-owner response"
        )
    if authoritative_architecture and (scope["feature_ids"] or scope["operation_ids"]):
        raise ContractModelError(
            "architecture acceptance must be scoped independently from API feature/operation authority"
        )
    result["architecture_decisions"] = [validate_architecture_decision(item, f"backend_response.architecture_decisions[{item['id']}]") for item in decisions]
    return result
