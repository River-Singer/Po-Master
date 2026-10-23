#!/usr/bin/env python3
"""Prepare and compile receiver-only backend responses to frontend proposals."""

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
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any


COMPONENT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = COMPONENT_ROOT.parents[1]
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "scripts"
if str(FRONTEND_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(FRONTEND_SCRIPTS))

from compile_frontend_backend_handoff import (  # noqa: E402
    DEFAULT_MARKDOWN as FRONTEND_MARKDOWN,
    DEFAULT_OPENAPI as FRONTEND_OPENAPI,
    DEFAULT_RECEIPTS as FRONTEND_RECEIPTS,
    DEFAULT_SOURCE as FRONTEND_SOURCE,
    HandoffError,
    atomic_replace_many,
    compile_candidate_openapi,
    compile_contract,
    current_responsibility_binding,
    current_outputs_are_trusted,
    load_source_bundle,
    pretty_bytes,
    render_markdown,
)
from frontend_backend_contract import (  # noqa: E402
    ContractModelError,
    load_object,
    proposal_binding,
    require_sha,
    validate_backend_response,
    validate_proposal_binding,
)


TASK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
OWNED_ROOT = "outputs/handoffs/backend-to-frontend"
DEFAULT_PROPOSAL = "outputs/handoffs/frontend-to-backend/contract.yaml"
DEFAULT_SOURCE = f"{OWNED_ROOT}/source/response.yaml"
DEFAULT_RESPONSE = f"{OWNED_ROOT}/response.yaml"
DEFAULT_MARKDOWN = f"{OWNED_ROOT}/BACKEND-TO-FRONTEND.md"
DEFAULT_RECEIPTS = f"{OWNED_ROOT}/sync-receipts"
MARKER = "<!-- POMASTER-GENERATED: backend-contract-response-v1 -->"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _safe_relative(raw: str, role: str) -> str:
    if not isinstance(raw, str) or not raw or "\\" in raw or re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        raise ContractModelError(f"{role} must be a repository-relative POSIX path")
    pure = PurePosixPath(raw)
    if any(part in {"", ".", ".."} for part in pure.parts):
        raise ContractModelError(f"{role} contains an unsafe path segment")
    return pure.as_posix()


def _resolve(root: Path, relative: str, role: str, *, owned: bool) -> Path:
    relative = _safe_relative(relative, role)
    if owned and relative != OWNED_ROOT and not relative.startswith(OWNED_ROOT + "/"):
        raise ContractModelError(f"{role} escapes receiver ownership: {relative}")
    candidate = root.joinpath(*PurePosixPath(relative).parts)
    current = root
    for part in PurePosixPath(relative).parts:
        current = current / part
        if os.path.lexists(current):
            is_junction = getattr(current, "is_junction", None)
            if current.is_symlink() or bool(is_junction and is_junction()):
                raise ContractModelError(f"{role} must not traverse a symlink/junction: {relative}")
    resolved_parent = candidate.parent.resolve()
    try:
        resolved_parent.relative_to(root)
    except ValueError as exc:
        raise ContractModelError(f"{role} resolves outside the project") from exc
    return candidate


def _proposal(root: Path, relative: str) -> tuple[dict[str, Any], bytes]:
    path = _resolve(root, relative, "proposal contract", owned=False)
    payload = path.read_bytes()
    document = load_object(path)
    if document.get("schema_version") != 3 or document.get("document_type") != "frontend-backend-contract":
        raise ContractModelError("proposal must be a compiled v3 frontend-backend-contract")
    require_sha(document.get("blueprint_sha256"), "proposal.blueprint_sha256")
    require_sha(document.get("source_digest"), "proposal.source_digest")
    binding = validate_proposal_binding(document.get("proposal_binding"))
    candidate = document.get("candidate_openapi")
    if not isinstance(candidate, dict):
        raise ContractModelError("proposal is missing candidate_openapi binding")
    candidate_sha256 = require_sha(candidate.get("sha256"), "proposal.candidate_openapi.sha256")
    expected_binding = proposal_binding(document, candidate_sha256)
    if binding != expected_binding:
        raise ContractModelError("proposal semantic ID/version/hash binding is not current")
    document["proposal_binding"] = binding

    context = document.get("compiled_context")
    if not isinstance(context, dict):
        raise ContractModelError("proposal is missing compiled_context producer attestation")
    task_id = context.get("task_id")
    review_range = context.get("review_range")
    if not isinstance(task_id, str) or not TASK_RE.fullmatch(task_id):
        raise ContractModelError("proposal compiled_context.task_id is invalid")
    if not isinstance(review_range, str) or not review_range.strip():
        raise ContractModelError("proposal compiled_context.review_range is invalid")

    source_root = _resolve(root, FRONTEND_SOURCE, "frontend proposal source", owned=False)
    candidate_path = _resolve(root, str(candidate.get("path", "")), "candidate OpenAPI", owned=False)
    markdown_path = _resolve(root, FRONTEND_MARKDOWN, "frontend proposal Markdown", owned=False)
    receipts_root = _resolve(root, FRONTEND_RECEIPTS, "frontend proposal receipts", owned=False)
    try:
        index, features, blockers = load_source_bundle(source_root)
        responsibility_binding, coverage_blockers = current_responsibility_binding(root, features)
        blockers = sorted(
            [*blockers, *coverage_blockers],
            key=lambda item: (item.get("feature_id", ""), item.get("code", ""), item.get("message", "")),
        )
        expected_document = compile_contract(
            index, features, task_id, review_range, blockers, responsibility_binding
        )
        expected_candidate = pretty_bytes(compile_candidate_openapi(index, features))
        expected_markdown = render_markdown(expected_document)
    except HandoffError as exc:
        raise ContractModelError(f"cannot recompute current frontend proposal: {exc}") from exc
    if payload != pretty_bytes(expected_document):
        raise ContractModelError("proposal contract bytes do not match the current source/task/review producer output")
    if not candidate_path.is_file() or candidate_path.read_bytes() != expected_candidate:
        raise ContractModelError("candidate OpenAPI bytes do not match the current proposal source")
    if _sha(expected_candidate) != candidate_sha256:
        raise ContractModelError("candidate OpenAPI SHA-256 binding is not current")
    if not markdown_path.is_file() or markdown_path.read_bytes() != expected_markdown:
        raise ContractModelError("proposal Markdown bytes do not match the current proposal contract")
    if not current_outputs_are_trusted(path, markdown_path, receipts_root, candidate_path):
        raise ContractModelError("proposal artifacts are not bound by a trusted frontend sync receipt")
    return document, payload


def _all_ids(proposal: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    feature_ids = sorted(str(item) for item in proposal.get("feature_ids", []))
    operation_ids = sorted(
        operation["id"]
        for feature in proposal.get("features", [])
        for operation in feature.get("transport", {}).get("operations", [])
        if isinstance(operation, dict) and isinstance(operation.get("id"), str)
    )
    architecture_ids = sorted(
        decision["id"]
        for feature in proposal.get("features", [])
        for decision in feature.get("architecture_decisions", [])
        if isinstance(decision, dict) and isinstance(decision.get("id"), str)
    )
    return feature_ids, operation_ids, architecture_ids


def _source_document(args: argparse.Namespace, proposal: dict[str, Any], proposal_bytes: bytes) -> dict[str, Any]:
    feature_ids, operation_ids, _architecture_ids = _all_ids(proposal)
    source: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "backend-contract-response-source",
        "response_id": args.response_id,
        "proposal_binding": proposal["proposal_binding"],
        "proposal_artifact_sha256": _sha(proposal_bytes),
        "candidate_openapi_sha256": proposal["candidate_openapi"]["sha256"],
        "outcome": args.outcome,
        "workflow_state": "intake" if args.outcome == "intake" else "review",
        "accountable_owner": {
            "role": args.owner_role,
            "id": args.accountable_owner,
            "evidence_ref": args.evidence_ref,
            "recorded_at": args.recorded_at,
        },
        "scope": {
            "contract_scope": args.contract_scope,
            "feature_ids": feature_ids if args.contract_scope == "full" else args.feature_id,
            "operation_ids": operation_ids if args.contract_scope == "full" else args.operation_id,
            "architecture_decision_ids": args.architecture_decision_id,
        },
        "decision_ref": args.decision_ref,
        "reasons": args.reason,
        "business_truth_effect": "none",
        "architecture_decisions": [],
    }
    if args.outcome == "baseline":
        source["authoritative_reference"] = {
            "source": args.authoritative_source,
            "version": args.authoritative_version,
            "sha256": args.authoritative_sha256,
        }
    if args.outcome == "changed":
        source["controlled_change"] = {
            "previous_version": args.previous_version,
            "version": args.authoritative_version,
            "impact": args.impact,
            "compatibility": args.compatibility,
            "migration": args.migration,
            "rollback": args.rollback,
        }
    return validate_backend_response(source, proposal["proposal_binding"])


def _validate_scope(response: dict[str, Any], proposal: dict[str, Any]) -> None:
    feature_ids, operation_ids, architecture_ids = _all_ids(proposal)
    scope = response["scope"]
    if (
        not set(scope["feature_ids"]).issubset(feature_ids)
        or not set(scope["operation_ids"]).issubset(operation_ids)
        or not set(scope["architecture_decision_ids"]).issubset(architecture_ids)
    ):
        raise ContractModelError("backend response scope references IDs outside the bound proposal")
    if scope["contract_scope"] == "full" and (scope["feature_ids"] != feature_ids or scope["operation_ids"] != operation_ids):
        raise ContractModelError("full backend response scope must cover every feature and operation")


def _render(response: dict[str, Any]) -> bytes:
    binding = response["proposal_binding"]
    lines = [
        MARKER,
        "# 后端对前端契约提案的响应",
        "",
        "> 本文由后端接收组件从 backend-owned source 确定性生成；它不修改 BP 事实或前端提案。",
        "",
        "## 精确绑定",
        "",
        f"- Proposal：`{binding['contract_id']}` / `{binding['version']}` / `{binding['sha256']}`",
        f"- Proposal artifact SHA-256：`{response['proposal_artifact_sha256']}`",
        f"- Candidate OpenAPI SHA-256：`{response['candidate_openapi_sha256']}`",
        "",
        "## 接收决定",
        "",
        f"- Outcome：`{response['outcome']}`",
        f"- Workflow：`{response['workflow_state']}`",
        f"- Accountable owner：`{response['accountable_owner']['role']}` / {response['accountable_owner']['id']}",
        f"- Evidence：`{response['accountable_owner']['evidence_ref']}`",
        f"- Scope：`{response['scope']['contract_scope']}`",
        f"- Features：{', '.join(f'`{item}`' for item in response['scope']['feature_ids']) or '无'}",
        f"- Operations：{', '.join(f'`{item}`' for item in response['scope']['operation_ids']) or '无'}",
        f"- Architecture decisions：{', '.join(f'`{item}`' for item in response['scope']['architecture_decision_ids']) or '无'}",
        "",
        "架构决定与 API authority 独立；接受架构选项不会自动基线化端点或字段。",
        "",
    ]
    if response.get("reasons"):
        lines.extend(["## 原因/变更请求", "", *(f"- {item}" for item in response["reasons"]), ""])
    if response.get("authoritative_reference"):
        ref = response["authoritative_reference"]
        lines.extend(["## 权威引用", "", f"- `{ref['source']}` / `{ref['version']}` / `{ref['sha256']}`", ""])
    if response.get("controlled_change"):
        change = response["controlled_change"]
        lines.extend([
            "## 受控变更", "",
            f"- 版本：`{change['previous_version']}` → `{change['version']}`",
            f"- 影响：{change['impact']}", f"- 兼容性：{change['compatibility']}",
            f"- 迁移：{change['migration']}", f"- 回滚：{change['rollback']}", "",
        ])
    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def _receipt(
    args: argparse.Namespace, response: dict[str, Any], response_sha: str,
    markdown_sha: str, decision: str, changed_outputs: list[str], blockers: list[dict[str, str]],
    *, proposal_artifact_changed: bool = False,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "document_type": "backend-contract-response-receipt",
        "task_id": args.task_id,
        "review_range": args.review_range,
        "component_id": "what-backend-coding-should-do",
        "load_state": "loaded",
        "decision": decision,
        "reviewed_paths": [args.proposal_contract, args.response_source],
        "affected_stable_ids": sorted({response["response_id"], *response["scope"]["feature_ids"], *response["scope"]["operation_ids"]}),
        "changed_outputs": changed_outputs if decision == "changed" else [],
        "metadata_outputs": [f"{DEFAULT_RECEIPTS}/{args.task_id}.yaml"],
        "validations": [
            "proposal-id-version-hash-current",
            *(["proposal-artifact-bytes-current"] if not proposal_artifact_changed else []),
            "receiver-output-owner-current",
        ],
        "evidence": [
            f"proposal-sha256:{response['proposal_binding']['sha256']}",
            f"proposal-artifact-sha256:{response['proposal_artifact_sha256']}",
            f"response-sha256:{response_sha}", f"markdown-sha256:{markdown_sha}",
        ],
        "reason": f"receiver outcome={response['outcome']}",
        "blockers": blockers,
        "proposal_binding": response["proposal_binding"],
        "outcome": response["outcome"],
        "compiled_hashes": {"response_sha256": response_sha, "markdown_sha256": markdown_sha},
    }


def _outputs_trusted(response_path: Path, markdown_path: Path, receipts_root: Path) -> bool:
    if not response_path.exists() and not markdown_path.exists():
        return True
    if not response_path.is_file() or not markdown_path.is_file() or not receipts_root.is_dir():
        return False
    response_sha, markdown_sha = _sha(response_path.read_bytes()), _sha(markdown_path.read_bytes())
    for path in receipts_root.glob("*.yaml"):
        try:
            receipt = load_object(path)
        except ContractModelError:
            continue
        hashes = receipt.get("compiled_hashes")
        if (
            isinstance(hashes, dict)
            and hashes.get("response_sha256") == response_sha
            and hashes.get("markdown_sha256") == markdown_sha
        ):
            return True
    return False


def run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    root = args.project_root.resolve()
    proposal, proposal_bytes = _proposal(root, args.proposal_contract)
    source_path = _resolve(root, args.response_source, "response source", owned=True)
    if args.command == "prepare":
        source = _source_document(args, proposal, proposal_bytes)
        payload = pretty_bytes(source)
        changed = not source_path.exists() or source_path.read_bytes() != payload
        if source_path.exists() and not args.replace_source and changed:
            raise ContractModelError("response source exists; use --replace-source to reconcile it explicitly")
        if args.confirm and changed:
            atomic_replace_many({source_path: payload})
        return {
            "ok": True, "dry_run": not args.confirm,
            "decision": "changed" if changed else "already_current",
            "changed_outputs": [args.response_source] if changed else [], "blockers": [],
            "proposal_binding": proposal["proposal_binding"],
        }, 0

    source = load_object(source_path)
    # P2-8 (PM-BE-03): approval follows the semantic proposal_binding
    # (ID/version/semantic hash), validated by validate_backend_response.  A
    # task-rollover recompile changes the proposal bytes (compiled_context) but
    # not its semantics, so raw bytes are only a hint, never a stale verdict.
    response = validate_backend_response(source, proposal["proposal_binding"])
    proposal_artifact_changed = (
        require_sha(response.get("proposal_artifact_sha256"), "response.proposal_artifact_sha256")
        != _sha(proposal_bytes)
    )
    if require_sha(response.get("candidate_openapi_sha256"), "response.candidate_openapi_sha256") != proposal["candidate_openapi"]["sha256"]:
        raise ContractModelError("backend response is stale: candidate OpenAPI hash changed")
    _validate_scope(response, proposal)
    response["document_type"] = "backend-contract-response"
    response_payload = pretty_bytes(response)
    markdown_payload = _render(response)
    response_sha, markdown_sha = _sha(response_payload), _sha(markdown_payload)
    response_path = _resolve(root, args.response_output, "response output", owned=True)
    markdown_path = _resolve(root, args.markdown_output, "response Markdown", owned=True)
    receipt_relative = f"{DEFAULT_RECEIPTS}/{args.task_id}.yaml"
    receipt_path = _resolve(root, receipt_relative, "response receipt", owned=True)
    if not _outputs_trusted(response_path, markdown_path, receipt_path.parent):
        raise ContractModelError("generated backend response/Markdown does not match its trusted receipt")
    changed_business = []
    payloads: dict[Path, bytes] = {}
    for path, relative, payload in (
        (response_path, args.response_output, response_payload),
        (markdown_path, args.markdown_output, markdown_payload),
    ):
        if not path.exists() or path.read_bytes() != payload:
            changed_business.append(relative)
            payloads[path] = payload
    if not changed_business and receipt_path.is_file():
        existing_receipt = load_object(receipt_path)
        prior_changed = existing_receipt.get("changed_outputs")
        allowed_business = {args.response_output, args.markdown_output}
        if (
            isinstance(prior_changed, list)
            and all(isinstance(item, str) and item in allowed_business for item in prior_changed)
        ):
            expected_existing = _receipt(
                args, response, response_sha, markdown_sha, "changed", prior_changed, [],
                proposal_artifact_changed=proposal_artifact_changed,
            )
            if receipt_path.read_bytes() == pretty_bytes(expected_existing):
                return {
                    "ok": True, "dry_run": not args.confirm, "decision": "already_current",
                    "outcome": response["outcome"], "proposal_binding": response["proposal_binding"],
                    "proposal_artifact_changed": proposal_artifact_changed,
                    "changed_outputs": [], "blockers": [],
                }, 0
    receipt = _receipt(
        args, response, response_sha, markdown_sha, "changed",
        changed_business, [], proposal_artifact_changed=proposal_artifact_changed,
    )
    receipt_payload = pretty_bytes(receipt)
    if not receipt_path.exists() or receipt_path.read_bytes() != receipt_payload:
        payloads[receipt_path] = receipt_payload
    decision = "already_current" if not payloads else "changed"
    if args.confirm and payloads:
        atomic_replace_many(payloads)
    return {
        "ok": True, "dry_run": not args.confirm, "decision": decision,
        "outcome": response["outcome"], "proposal_binding": response["proposal_binding"],
        "proposal_artifact_changed": proposal_artifact_changed,
        "changed_outputs": [path.relative_to(root).as_posix() for path in payloads], "blockers": [],
    }, 0


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--proposal-contract", default=DEFAULT_PROPOSAL)
    parser.add_argument("--response-source", default=DEFAULT_SOURCE)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--review-range", required=True)


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    _common(prepare)
    prepare.add_argument("--response-id", required=True)
    prepare.add_argument("--outcome", choices=("intake", "in-review", "needs-change", "rejected", "confirmed", "baseline", "changed"), required=True)
    prepare.add_argument("--owner-role", choices=("backend-owner", "api-owner", "architecture-owner"), required=True)
    prepare.add_argument("--accountable-owner", required=True)
    prepare.add_argument("--evidence-ref", required=True)
    prepare.add_argument("--recorded-at", required=True)
    prepare.add_argument("--contract-scope", choices=("full", "partial"), default="full")
    prepare.add_argument("--feature-id", action="append", default=[])
    prepare.add_argument("--operation-id", action="append", default=[])
    prepare.add_argument("--architecture-decision-id", action="append", default=[])
    prepare.add_argument("--decision-ref")
    prepare.add_argument("--reason", action="append", default=[])
    prepare.add_argument("--authoritative-source")
    prepare.add_argument("--authoritative-version")
    prepare.add_argument("--authoritative-sha256")
    prepare.add_argument("--previous-version")
    prepare.add_argument("--impact")
    prepare.add_argument("--compatibility")
    prepare.add_argument("--migration")
    prepare.add_argument("--rollback")
    prepare.add_argument("--replace-source", action="store_true")
    compile_parser = commands.add_parser("compile")
    _common(compile_parser)
    compile_parser.add_argument("--response-output", default=DEFAULT_RESPONSE)
    compile_parser.add_argument("--markdown-output", default=DEFAULT_MARKDOWN)
    args = parser.parse_args()
    if not TASK_RE.fullmatch(args.task_id) or not args.review_range.strip():
        report, status = {"ok": False, "decision": "blocked", "changed_outputs": [], "blockers": [{"code": "INVALID-SCOPE", "message": "task_id/review_range is invalid"}]}, 1
    else:
        try:
            report, status = run(args)
        except (ContractModelError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            report, status = {
                "ok": False, "dry_run": not args.confirm, "decision": "blocked", "changed_outputs": [],
                "blockers": [{"code": "BACKEND-RESPONSE-FAILED", "message": str(exc)}],
            }, 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
