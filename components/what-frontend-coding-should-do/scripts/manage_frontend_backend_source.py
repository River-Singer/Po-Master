#!/usr/bin/env python3
"""Initialize, audit, update, and reconcile v3 frontend handoff source.

Every mutating command is a dry-run unless ``--confirm`` is supplied.  The
manager writes canonical JSON-compatible YAML and computes the index digest;
it never invents backend approval or an authoritative BP hash.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from compile_frontend_backend_handoff import (
    DEFAULT_SOURCE,
    HandoffError,
    atomic_replace_many,
    feature_source_digest,
    load_source_bundle,
    pretty_bytes,
)
from frontend_backend_contract import (
    ARCHITECTURE_DIMENSIONS,
    ContractModelError,
    load_object,
    require_id,
    require_sha,
    validate_feature,
)
from output_path_policy import OutputPathError, resolve_output_path


PLACEHOLDER_RE = re.compile(r"TODO|TBD|CONFIRM", re.IGNORECASE)
ARCHITECTURE_OPTIONS = {
    "code_organization": [
        "technical-folders", "feature-sliced-design", "domain-modules",
        "clean-hexagonal", "mvc-mvvm", "project-specific",
    ],
    "rendering": ["spa-csr", "mpa", "ssr", "ssg", "isr-streaming", "islands", "mixed"],
    "state_ownership": [
        "local-ui", "server-state", "editing-session", "global-client",
        "state-machine", "event-driven", "mixed",
    ],
    "ui_composition": [
        "component-driven", "design-system", "atomic-design", "headless-components",
        "project-specific",
    ],
    "deployment_topology": ["modular-monolith", "micro-frontends", "module-federation", "mixed"],
    "repository_topology": ["single-repository", "monorepo", "multi-repository"],
    "client_backend_adaptation": [
        "none-direct-domain-api", "bff", "api-gateway", "aggregation-service", "undecided",
    ],
    "transport_protocol": ["http-openapi-3.1", "graphql", "rpc", "protocol-specific-extension"],
    "realtime_async": ["polling", "sse", "websocket", "webhook-service-event", "not-applicable"],
    "domain_rule_placement": [
        "ui-presentation-only", "shared-domain-formula-engine", "backend-authority",
        "split-preview-authority",
    ],
}


def _source_root(project_root: Path, raw: str) -> Path:
    root, relative = resolve_output_path(
        project_root, raw, allowed_roots=(DEFAULT_SOURCE,)
    )
    if relative != DEFAULT_SOURCE:
        raise OutputPathError(f"source manager only owns {DEFAULT_SOURCE}")
    return root


def _architecture_scaffold() -> list[dict[str, Any]]:
    return [
        {
            "id": "ARCH-" + dimension.replace("_", "-").upper(),
            "dimension": dimension,
            "scope": "project",
            "applicability": "unknown",
            "current_observed_state": "unknown; repository observations are descriptive evidence only",
            "options": ARCHITECTURE_OPTIONS[dimension],
            "selected_value": None,
            "decision_state": "unknown",
            "rationale": "Awaiting an accountable project decision",
            "evidence_refs": [],
            "accountable_owner": "TODO_CONFIRM",
            "decision_ref": None,
            "reassessment_trigger": "when scope or constraints change",
        }
        for dimension in sorted(ARCHITECTURE_DIMENSIONS)
    ]


def _feature(args: argparse.Namespace) -> dict[str, Any]:
    feature_id = require_id(args.feature_id, "--feature-id")
    capability_id = require_id(args.capability_id, "--capability-id")
    operation_id = require_id(args.operation_id, "--operation-id")
    bp_sha = require_sha(args.blueprint_sha256, "--blueprint-sha256")
    return {
        "schema_version": 3,
        "document_type": "frontend-backend-feature-source",
        "blueprint_sha256": bp_sha,
        "feature_id": feature_id,
        "capability": {
            "id": capability_id,
            "summary": args.summary,
            "scope": args.scope,
            "requested_owner": args.requested_owner,
            "business_task_ids": [require_id(args.business_task_id, "--business-task-id")],
            "page_scene_ids": [require_id(args.page_scene_id, "--page-scene-id")],
            "acceptance_ids": [require_id(args.acceptance_id, "--acceptance-id")],
        },
        "authority_state": "proposal",
        "implementation_state": "planned",
        "transport": {
            "protocol": "http-openapi-3.1",
            "operations": [{
                "id": operation_id,
                "summary": args.operation_summary,
                "scope": args.scope,
                "method": args.method.upper(),
                "path": args.path,
                "request_fields": [],
                "response_fields": [],
                "enums": [],
                "errors": [{
                    "id": "ERROR-CONTRACT-UNCONFIRMED",
                    "code": "CONTRACT_UNCONFIRMED",
                    "http_status": 501,
                    "meaning": "Candidate error semantics still require Backend/API review",
                    "frontend_recovery": "Keep the affected integration blocked",
                    "retryable": False,
                }],
                "auth": {"policy": "TODO_CONFIRM with Backend/API owner"},
                "permission": {"policy": "TODO_CONFIRM with Backend/API owner"},
                "idempotency": {"strategy": "TODO_CONFIRM with Backend/API owner"},
                "concurrency": {"strategy": "TODO_CONFIRM with Backend/API owner"},
                "transaction": {"applicability": "unknown", "reason": "TODO_CONFIRM"},
                "partial_success": {"applicability": "unknown", "reason": "TODO_CONFIRM"},
                "file_transfer": {"applicability": "unknown", "reason": "TODO_CONFIRM"},
                "async_processing": {"applicability": "unknown", "reason": "TODO_CONFIRM"},
                "examples": [],
                "acceptance_scenarios": [],
            }],
        },
        "candidate_boundary": {
            "role": "undecided",
            "decision_state": "proposed",
            "requested_owner": args.requested_owner,
            "decision_ref": None,
            "alternatives": ["consumer-view", "bff", "domain-service"],
            "consequence_summary": "Boundary choice is independent from transport and code organization",
        },
        "architecture_decisions": _architecture_scaffold(),
        "decision_requests": [{
            "id": "DECISION-CONTRACT-AUTHORITY",
            "question": "Which bounded candidate semantics may be confirmed or baselined?",
            "requested_owner": args.requested_owner,
            "affected_ids": [feature_id, operation_id],
            "status": "open",
        }],
        "candidate_resources": [],
        "formula_catalog": [],
        "consumer_interactions": [],
        "field_mappings": [],
        "integration_scenarios": [],
        "frontend_usage": [{
            "id": "USAGE-" + operation_id.removeprefix("OPERATION-"),
            "operation_id": operation_id,
            "state": "planned",
            "planned_ref": "PLAN-" + feature_id.removeprefix("FEATURE-"),
        }],
        "backend_authority_ref": None,
        "integration_evidence": [],
        "drift": [],
    }


def _bundle_from_files(source_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    paths = sorted(
        (path for path in source_root.glob("*.yaml") if path.name != "index.yaml"),
        key=lambda path: path.name.casefold(),
    )
    features = [load_object(path) for path in paths]
    ids = [require_id(item.get("feature_id"), f"{path}.feature_id") for path, item in zip(paths, features)]
    if len(ids) != len(set(ids)):
        raise ContractModelError("source contains duplicate feature IDs")
    index = load_object(source_root / "index.yaml") if (source_root / "index.yaml").is_file() else {}
    return index, sorted(features, key=lambda item: item["feature_id"])


def _index(index: dict[str, Any], features: list[dict[str, Any]], blueprint_sha256: str) -> dict[str, Any]:
    result = {
        "schema_version": 3,
        "document_type": "frontend-backend-handoff-index",
        "contract_id": index.get("contract_id"),
        "proposal_version": index.get("proposal_version"),
        "blueprint_sha256": blueprint_sha256,
        "feature_ids": [item["feature_id"] for item in features],
        "source_digest": feature_source_digest(features),
    }
    if not result["contract_id"] or not result["proposal_version"]:
        raise ContractModelError("source index requires stable contract_id and proposal_version")
    require_id(result["contract_id"], "source/index.yaml.contract_id")
    return result


def _placeholder_paths(value: Any, location: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            found.extend(_placeholder_paths(child, f"{location}.{key}" if location else key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_placeholder_paths(child, f"{location}[{index}]"))
    elif isinstance(value, str) and PLACEHOLDER_RE.search(value):
        found.append(location)
    return found


def run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    project_root = args.project_root.resolve()
    source_root = _source_root(project_root, args.source_root)
    if args.command == "init":
        feature = _feature(args)
        index = {
            "contract_id": require_id(args.contract_id, "--contract-id"),
            "proposal_version": args.proposal_version,
        }
        index = _index(index, [feature], feature["blueprint_sha256"])
        payloads = {
            source_root / f"{feature['feature_id']}.yaml": pretty_bytes(feature),
            source_root / "index.yaml": pretty_bytes(index),
        }
        conflicts = [str(path) for path in payloads if path.exists()]
        if conflicts:
            raise ContractModelError("init refuses to overwrite existing source: " + ", ".join(conflicts))
    else:
        if not source_root.is_dir():
            raise ContractModelError(f"handoff source does not exist: {source_root}")
        index, features = _bundle_from_files(source_root)
        if args.command == "update":
            incoming = load_object(args.feature_file)
            feature_id = require_id(incoming.get("feature_id"), "feature_file.feature_id")
            by_id = {item["feature_id"]: item for item in features}
            by_id[feature_id] = incoming
            features = sorted(by_id.values(), key=lambda item: item["feature_id"])
        blueprint_values = {require_sha(item.get("blueprint_sha256"), f"feature[{item.get('feature_id')}].blueprint_sha256") for item in features}
        if len(blueprint_values) != 1:
            raise ContractModelError("all features must bind one BP SHA-256")
        current_index = _index(index, features, next(iter(blueprint_values)))
        payloads = {source_root / "index.yaml": pretty_bytes(current_index)}
        if args.command == "update":
            payloads[source_root / f"{feature_id}.yaml"] = pretty_bytes(incoming)
        if args.command == "audit":
            errors: list[str] = []
            blockers: list[dict[str, str]] = []
            normalized: list[dict[str, Any]] = []
            for feature in features:
                try:
                    item, item_blockers = validate_feature(feature, current_index["blueprint_sha256"], feature["feature_id"])
                    normalized.append(item)
                    blockers.extend(item_blockers)
                except ContractModelError as exc:
                    errors.append(str(exc))
            declared = index.get("source_digest")
            if declared != current_index["source_digest"]:
                errors.append(f"source_digest mismatch: declared={declared!r} calculated={current_index['source_digest']}")
            placeholders = sorted({path for feature in features for path in _placeholder_paths(feature)})
            return {
                "ok": not errors and not blockers,
                "dry_run": True,
                "decision": "blocked" if errors or blockers else "already_current",
                "errors": sorted(errors),
                "blockers": blockers,
                "placeholder_paths": placeholders,
                "source_digest": current_index["source_digest"],
                "migration_required": bool(errors or placeholders),
                "changed_outputs": [],
            }, 1 if errors or blockers else 0

    changed = {path: payload for path, payload in payloads.items() if not path.exists() or path.read_bytes() != payload}
    if args.confirm and changed:
        atomic_replace_many(changed)
    return {
        "ok": True,
        "dry_run": not args.confirm,
        "decision": "changed" if changed else "already_current",
        "source_digest": json.loads(payloads[source_root / "index.yaml"].decode("utf-8"))["source_digest"],
        "changed_outputs": [path.relative_to(project_root).as_posix() for path in changed],
        "blockers": [],
    }, 0


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", default=DEFAULT_SOURCE)
    parser.add_argument("--confirm", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    for name in ("contract-id", "proposal-version", "blueprint-sha256", "feature-id", "capability-id", "business-task-id", "page-scene-id", "acceptance-id", "operation-id"):
        init.add_argument(f"--{name}", required=True)
    init.add_argument("--summary", required=True)
    init.add_argument("--operation-summary", required=True)
    init.add_argument("--requested-owner", required=True)
    init.add_argument("--scope", choices=("current", "future", "deferred"), default="current")
    init.add_argument("--method", default="GET")
    init.add_argument("--path", required=True)
    commands.add_parser("audit")
    commands.add_parser("reconcile")
    update = commands.add_parser("update")
    update.add_argument("--feature-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        report, status = run(args)
    except (ContractModelError, HandoffError, OutputPathError, OSError, ValueError) as exc:
        report, status = {
            "ok": False, "dry_run": not args.confirm, "decision": "blocked",
            "changed_outputs": [], "blockers": [{"code": "SOURCE-MANAGEMENT-FAILED", "message": str(exc)}],
        }, 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
