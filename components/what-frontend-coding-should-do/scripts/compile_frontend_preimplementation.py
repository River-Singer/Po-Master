#!/usr/bin/env python3
"""Compile v3 planned sidecars and the single frontend implementation brief."""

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
import shutil
import sys
import tempfile
from copy import deepcopy
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compile_frontend_product_engineering import CompileError, compile_models_v3  # noqa: E402
from compile_frontend_technical_audit import verify_coverage_receipt  # noqa: E402
from compile_uiux_functional_spec import PAGE_FIELDS, READINESS_PAGE_FIELDS, compile_spec, validate_spec  # noqa: E402
from manage_blueprint_feedback import (  # noqa: E402
    ContractError,
    build_delta_acceptance_receipt,
    build_feedback_register,
    document_sha256,
    validate_decision_delta,
    validate_feedback_register,
)
from frontend_backend_contract import (  # noqa: E402
    ContractModelError,
    require_sha,
    validate_backend_response,
    validate_compiled_contract,
    validate_proposal_binding,
)
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from _guide_frontmatter import render_frontmatter  # noqa: E402
from validate_frontend_delivery import SCHEMA_ROOT, _load as _load_contract, validate_document  # noqa: E402


IMPLEMENTATION_MODES = {"undecided", "integrated", "contract-first-parallel"}
HARD_SPEC_ID_RE = re.compile(r"^universal:[a-z0-9]+(?:-[a-z0-9]+)*$")
TRELLIS_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HARD_SPEC_SOURCE_ROOT = (
    Path(__file__).resolve().parents[2] / "frontend-hard-spec" / "assets" / "universal"
)
RESOLVED_FEEDBACK = {"resolved", "accepted-risk", "superseded"}
PLANNED_FILES = {
    "frontend-lifecycle": "00_lifecycle.yaml",
    "frontend-domain-projection": "01_domain-projection.yaml",
    "process-task-interface-model": "02_process-task-interface.yaml",
    "technical-assessment": "03_technical-assessment.yaml",
    "bp-feedback-register": "04_bp-feedback-register.yaml",
    "engineering-decision-log": "05_engineering-decisions.yaml",
    "traceability-plan": "06_traceability-plan.yaml",
    "frontend-readiness-audit": "07_readiness.yaml",
    "uiux-functional-spec": "08_uiux-functional-spec.yaml",
    "frontend-implementation-plan": "09_implementation-plan.yaml",
}
BRIEF_OUTPUT_PATH = ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md"
BRIEF_FRONTMATTER = render_frontmatter(
    guide_id="guide:frontend:brief",
    owner="what-frontend-coding-should-do",
    authority="canonical",
    status="planned",
)


class PreparationError(ValueError):
    """Raised when prepare inputs cannot authorize a trustworthy plan."""


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreparationError(f"无法读取 JSON-compatible 文档 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PreparationError(f"文档根节点必须是对象: {path}")
    return value


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _v3_copy(document: dict[str, Any], document_type: str, blueprint_sha256: str) -> dict[str, Any]:
    result = deepcopy(document)
    result["schema_version"] = 3
    result["document_type"] = document_type
    result["blueprint_sha256"] = blueprint_sha256
    return result


def _validate_input_document(
    document: dict[str, Any], *, document_type: str, blueprint_sha256: str, allow_versions: set[int]
) -> None:
    if document.get("document_type") != document_type or document.get("schema_version") not in allow_versions:
        raise PreparationError(f"输入必须是 schema_version={sorted(allow_versions)} 的 {document_type}")
    if document.get("blueprint_sha256") != blueprint_sha256:
        raise PreparationError(f"{document_type}.blueprint_sha256 与 baseline 不一致")


FEEDBACK_IMMUTABLE_FIELDS = (
    "id",
    "source_assessment_id",
    "order",
    "priority",
    "scenario",
    "business_consequence",
    "options",
    "recommended_option_id",
    "recommendation_reason",
    "affected_ids",
    "dependency_ids",
    "readiness_impact",
    "risk_domain",
)


def _validate_feedback_authority(
    baseline: dict[str, Any],
    assessment: dict[str, Any],
    feedback: dict[str, Any],
    receipt: dict[str, Any] | None,
    decision_delta: dict[str, Any] | None,
) -> None:
    """Bind feedback to this assessment and terminal states to a real BP delta."""

    blueprint_sha256 = str(baseline.get("blueprint", {}).get("sha256", ""))
    validation_view = deepcopy(feedback)
    # The authoritative feedback manager emits v2 registers. A v3 projection
    # may retain those fields, but it must still satisfy the same validator.
    validation_view["schema_version"] = 2
    errors = validate_feedback_register(validation_view)
    try:
        expected_register = build_feedback_register(baseline, assessment)
    except ContractError as exc:
        raise PreparationError(
            "technical-assessment cannot produce an authoritative feedback register: "
            + "; ".join(exc.errors)
        ) from exc

    expected_assessment_sha = document_sha256(assessment)
    if feedback.get("assessment_sha256") != expected_assessment_sha:
        errors.append("feedback assessment_sha256 must match the current technical-assessment")
    expected_questions = {
        question["id"]: question for question in expected_register.get("questions", [])
    }
    actual_questions = {
        question.get("id"): question
        for question in feedback.get("questions", [])
        if isinstance(question, dict) and isinstance(question.get("id"), str)
    }
    if set(actual_questions) != set(expected_questions):
        errors.append("feedback question IDs must exactly cover the current bp-feedback assessments")
    for question_id in sorted(set(actual_questions) & set(expected_questions)):
        actual = actual_questions[question_id]
        expected = expected_questions[question_id]
        for field in FEEDBACK_IMMUTABLE_FIELDS:
            if actual.get(field) != expected.get(field):
                errors.append(f"feedback {question_id}.{field} differs from the current technical-assessment")

    resolved = [
        question
        for question in feedback.get("questions", [])
        if isinstance(question, dict) and question.get("status") in RESOLVED_FEEDBACK
    ]
    if bool(receipt) != bool(decision_delta):
        errors.append("blueprint decision delta and acceptance receipt must be supplied together")
    expected_receipt: dict[str, Any] | None = None
    if decision_delta is not None and receipt is not None:
        delta_errors = validate_decision_delta(baseline, decision_delta, validation_view)
        if delta_errors:
            errors.extend(f"decision delta: {error}" for error in delta_errors)
        else:
            try:
                expected_receipt = build_delta_acceptance_receipt(
                    baseline, decision_delta, validation_view
                )
            except ContractError as exc:
                errors.extend(f"decision delta receipt: {error}" for error in exc.errors)
            if expected_receipt is not None and receipt != expected_receipt:
                errors.append("delta acceptance receipt does not match the canonical receipt recomputed from the decision delta")

    if resolved:
        accepted_ref = feedback.get("accepted_delta_ref")
        accepted_sha = feedback.get("accepted_delta_sha256")
        if decision_delta is None or receipt is None:
            errors.append(
                "resolved/accepted-risk/superseded feedback requires both blueprint-decision-delta and its authoritative acceptance receipt"
            )
        if expected_receipt is not None:
            expected_ref = (
                f"{expected_receipt['delta_id']}@{expected_receipt['delta_version']}"
                f"#{expected_receipt['approval_ref']}"
            )
            if accepted_ref != expected_ref:
                errors.append("accepted_delta_ref must match the recomputed decision delta receipt")
            if accepted_sha != expected_receipt["delta_sha256"]:
                errors.append("accepted_delta_sha256 must match the recomputed decision delta hash")
            covered_ids = set(expected_receipt["resolved_feedback_ids"]) | set(
                expected_receipt["supersedes"]
            )
            for question in resolved:
                if question.get("id") not in covered_ids:
                    errors.append(
                        f"feedback {question.get('id', '<unknown>')} is not covered by the authoritative delta receipt"
                    )
        for question in resolved:
            if question.get("decision_ref") != accepted_ref:
                errors.append(
                    f"feedback {question.get('id', '<unknown>')} decision_ref must match accepted_delta_ref"
                )
    if errors:
        raise PreparationError("bp-feedback-register trust validation failed: " + "; ".join(sorted(set(errors))))


def _load_context_entries(path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PreparationError(f"cannot read Trellis context {path}: {exc}") from exc
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PreparationError(f"{path.name}:{line_number} is not valid JSONL: {exc}") from exc
        if not isinstance(entry, dict):
            raise PreparationError(f"{path.name}:{line_number} context entry must be an object")
        entries.append(entry)
    return entries


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or bool(
        getattr(path, "is_junction", lambda: False)()
    )


def _canonical_hard_spec_catalog() -> dict[str, Path]:
    """Parse the PoMaster-owned universal index into semantic ID -> source file."""

    index_path = HARD_SPEC_SOURCE_ROOT / "index.md"
    try:
        text = index_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PreparationError(f"PoMaster frontend-hard-spec catalog is unavailable: {exc}") from exc
    catalog: dict[str, Path] = {"universal:index": index_path}
    filenames: set[str] = {"index.md"}
    header: dict[str, int] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        # Treat any row that contains the required protocol-map columns as a
        # header. This skips earlier tables (e.g. the spec-lifecycle table)
        # that appear before the protocol map in v14 index.md.
        if {"编号", "文档 id", "固定文件名"} <= set(cells):
            header = {name: idx for idx, name in enumerate(cells)}
            continue
        if header is None:
            continue
        try:
            number = cells[header["编号"]]
            semantic_id = cells[header["文档 id"]]
            filename = cells[header["固定文件名"]]
        except (KeyError, IndexError):
            continue
        if not re.fullmatch(r"\d{1,3}", number):
            continue
        semantic_id = semantic_id.strip("`").strip()
        filename = filename.strip("`").strip()
        if not HARD_SPEC_ID_RE.fullmatch(semantic_id) or not re.fullmatch(
            r"\d{2,3}-[a-z0-9-]+-protocol\.md", filename
        ):
            raise PreparationError("PoMaster frontend-hard-spec catalog contains an invalid protocol row")
        if semantic_id in catalog or filename in filenames:
            raise PreparationError("PoMaster frontend-hard-spec catalog contains duplicate identity")
        source = HARD_SPEC_SOURCE_ROOT / filename
        if not source.is_file() or _is_link_or_junction(source):
            raise PreparationError(f"PoMaster canonical hard spec is missing or linked: {filename}")
        catalog[semantic_id] = source
        filenames.add(filename)
    if len(catalog) <= 1:
        raise PreparationError("PoMaster frontend-hard-spec catalog contains no protocol mapping")
    return catalog


def _contains_canonical_core(installed_bytes: bytes, canonical_bytes: bytes) -> bool:
    """Check that the installed spec file contains the canonical structure.

    The writable-spec model (``references/spec-baseline-and-overlay.md``)
    allows projects to enrich protocol files in place with project-specific
    code regulations (``### 项目强制规则`` etc.). A strict byte-equality check
    would reject that legitimate enrichment, contradicting ``inject.py`` which
    reports enriched files as ``project_edited_files`` (not errors).

    This check extracts all ``## `` level headings from the canonical file and
    verifies they exist in the installed file. This:
    - ACCEPTS project enrichment (canonical sections present + extra project sections)
    - REJECTS forged files (no canonical ``##`` headings at all)
    - REJECTS weakened files (a ``## MUST`` section was deleted)

    It does NOT detect subtle content rewrites within a section (a weakened
    MUST rule with the heading intact). That sub-threat is not covered by any
    P2 gate today; ``audit_spec_intrusion`` covers junk-pattern injection only.
    """
    try:
        canonical_text = canonical_bytes.decode("utf-8")
        installed_text = installed_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return False
    # Normalize line endings so CRLF (Windows) vs LF (canonical) doesn't
    # cause heading mismatches (## Scope\r != ## Scope).
    canonical_text = canonical_text.replace("\r\n", "\n").replace("\r", "\n")
    installed_text = installed_text.replace("\r\n", "\n").replace("\r", "\n")
    canonical_headings = set(re.findall(r"^## .+$", canonical_text, re.MULTILINE))
    if not canonical_headings:
        # No ## headings in canonical (unexpected for a protocol) -> fall back to byte-equality
        return installed_bytes == canonical_bytes
    installed_headings = set(re.findall(r"^## .+$", installed_text, re.MULTILINE))
    return canonical_headings.issubset(installed_headings)


def verify_trellis_hard_spec_context(
    project_root: Path,
    task_dir: Path | None,
    semantic_ids: Iterable[str],
    expected_task_id: str | None,
) -> dict[str, Any]:
    """Return a hash-bound receipt for universal specs in both native contexts."""

    if task_dir is None:
        raise PreparationError("implementation authorization requires --trellis-task-dir")
    if not isinstance(expected_task_id, str) or not TRELLIS_TASK_ID_RE.fullmatch(expected_task_id):
        raise PreparationError("Trellis context verification requires an explicit valid expected_task_id")
    root = project_root.resolve()
    normalized_ids = sorted(set(str(value) for value in semantic_ids))
    if not normalized_ids or any(not HARD_SPEC_ID_RE.fullmatch(value) for value in normalized_ids):
        raise PreparationError("Trellis context verification requires valid universal:* semantic IDs")
    catalog = _canonical_hard_spec_catalog()
    unknown_ids = sorted(set(normalized_ids) - set(catalog))
    if unknown_ids:
        raise PreparationError("unknown PoMaster frontend-hard-spec semantic IDs: " + ", ".join(unknown_ids))

    declared_tasks_root = root / ".trellis" / "tasks"
    if any(_is_link_or_junction(path) for path in (root / ".trellis", declared_tasks_root)):
        raise PreparationError(".trellis/tasks must not traverse a symlink/junction")
    try:
        tasks_root = declared_tasks_root.resolve(strict=True)
    except OSError as exc:
        raise PreparationError(".trellis/tasks is missing") from exc
    candidate = task_dir if task_dir.is_absolute() else root / task_dir
    try:
        resolved_task = candidate.resolve(strict=True)
        resolved_task.relative_to(tasks_root)
    except (OSError, ValueError) as exc:
        raise PreparationError("--trellis-task-dir must be an existing directory below .trellis/tasks") from exc
    if _is_link_or_junction(candidate):
        raise PreparationError("--trellis-task-dir must not traverse a symlink/junction")
    if not resolved_task.is_dir():
        raise PreparationError("--trellis-task-dir must point to a Trellis task directory")
    task_metadata_path = resolved_task / "task.json"
    if _is_link_or_junction(task_metadata_path):
        raise PreparationError("Trellis task.json must not be a symlink/junction")
    try:
        task_metadata_path.resolve(strict=True).relative_to(resolved_task)
        task_metadata = json.loads(task_metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise PreparationError("Trellis task.json is missing, escapes the task, or is invalid") from exc
    if not isinstance(task_metadata, dict) or task_metadata.get("id") != expected_task_id:
        raise PreparationError("Trellis task.json.id does not match expected_task_id")

    frontend_root = root / ".trellis" / "spec" / "frontend"
    if any(
        _is_link_or_junction(path)
        for path in (root / ".trellis", root / ".trellis" / "spec", frontend_root)
    ):
        raise PreparationError(".trellis/spec/frontend must not traverse a symlink/junction")
    try:
        resolved_frontend = frontend_root.resolve(strict=True)
        resolved_frontend.relative_to(root)
    except (OSError, ValueError) as exc:
        raise PreparationError(".trellis/spec/frontend is missing or escapes through a symlink/junction") from exc
    if not resolved_frontend.is_dir():
        raise PreparationError(".trellis/spec/frontend must be an installed specification directory")

    evidence: list[str] = []
    modes: dict[str, list[dict[str, str]]] = {"implement": [], "check": []}
    for mode in ("implement", "check"):
        context_path = resolved_task / f"{mode}.jsonl"
        try:
            context_path.resolve(strict=True)
            if _is_link_or_junction(context_path):
                raise PreparationError(f"{mode}.jsonl must not be a symlink/junction")
        except OSError as exc:
            raise PreparationError(f"{mode}.jsonl is missing") from exc
        entries = _load_context_entries(context_path)
        for semantic_id in normalized_ids:
            expected_source = catalog[semantic_id]
            expected_filename = expected_source.name
            expected_bytes = expected_source.read_bytes()
            expected_digest = hashlib.sha256(expected_bytes).hexdigest()
            expected_relative = f".trellis/spec/frontend/{expected_filename}"
            matches: list[tuple[str, Path, bytes]] = []
            structure_mismatch: tuple[str, str] | None = None  # (path, semantic_id) for error
            for entry in entries:
                reason = entry.get("reason")
                raw_file = entry.get("file") or entry.get("path")
                ids_in_reason = set(
                    re.findall(r"universal:[a-z0-9]+(?:-[a-z0-9]+)*", reason)
                    if isinstance(reason, str)
                    else []
                )
                if semantic_id not in ids_in_reason or not isinstance(raw_file, str):
                    continue
                pure = PurePosixPath(raw_file.replace("\\", "/"))
                if (
                    pure.is_absolute()
                    or ".." in pure.parts
                    or pure.as_posix() != expected_relative
                ):
                    continue
                installed = root.joinpath(*pure.parts)
                try:
                    resolved_file = installed.resolve(strict=True)
                    resolved_file.relative_to(resolved_frontend)
                except (OSError, ValueError):
                    continue
                if _is_link_or_junction(installed) or not resolved_file.is_file():
                    continue
                installed_bytes = resolved_file.read_bytes()
                if _contains_canonical_core(installed_bytes, expected_bytes):
                    matches.append((pure.as_posix(), resolved_file, installed_bytes))
                elif structure_mismatch is None:
                    structure_mismatch = (pure.as_posix(), semantic_id)
            if not matches:
                if structure_mismatch is not None:
                    raise PreparationError(
                        f"installed {structure_mismatch[1]} at {structure_mismatch[0]}"
                        " is missing canonical structure (forged or over-edited);"
                        " project enrichment is allowed but canonical ## sections must remain"
                    )
                raise PreparationError(
                    f"Trellis {mode}.jsonl is missing {semantic_id} or its .trellis/spec/frontend file"
                )
            relative, installed, installed_bytes = sorted(matches, key=lambda item: item[0])[0]
            installed_digest = hashlib.sha256(installed_bytes).hexdigest()
            project_enriched = installed_bytes != expected_bytes
            evidence.append(f"trellis-context:{mode}:{semantic_id}:{relative}#sha256={installed_digest}")
            modes[mode].append(
                {
                    "semantic_id": semantic_id,
                    "path": relative,
                    "file_sha256": installed_digest,
                    "canonical_sha256": expected_digest,
                    "project_enriched": project_enriched,
                }
            )
    receipt = {
        "schema_version": 1,
        "document_type": "trellis-hard-spec-context-receipt",
        "task_id": expected_task_id,
        "task_dir": resolved_task.relative_to(root).as_posix(),
        "semantic_ids": normalized_ids,
        "modes": modes,
        "evidence_refs": sorted(evidence),
    }
    receipt["digest"] = hashlib.sha256(_canonical(receipt)).hexdigest()
    return receipt


def _derived_feedback(assessment: dict[str, Any], blueprint_sha256: str) -> dict[str, Any]:
    questions: list[dict[str, Any]] = []
    for item in assessment.get("assessments", []):
        if not isinstance(item, dict) or item.get("disposition") != "bp-feedback":
            continue
        questions.append(
            {
                "id": item.get("id"),
                "status": "open",
                "priority": item.get("priority", "medium"),
                "scenario": item.get("scenario", item.get("technical_conflict")),
                "business_consequence": item.get("business_consequence"),
                "options": deepcopy(item.get("options", [])),
                "recommended_option_id": item.get("recommended_option_id"),
                "affected_ids": deepcopy(item.get("affected_ids", item.get("scope_ids", []))),
                "readiness_impact": item.get("readiness_impact", item.get("business_consequence")),
            }
        )
    return {
        "schema_version": 3,
        "document_type": "bp-feedback-register",
        "blueprint_sha256": blueprint_sha256,
        "response_mode": "unselected",
        "questions": sorted(questions, key=lambda item: str(item.get("id"))),
    }


def _derived_decisions(assessment: dict[str, Any], blueprint_sha256: str) -> dict[str, Any]:
    decisions: list[dict[str, Any]] = []
    for item in assessment.get("assessments", []):
        if not isinstance(item, dict) or item.get("disposition") != "engineering-decision":
            continue
        decisions.append(
            {
                "id": item.get("id"),
                "status": "proposed",
                "decision_dimension": item.get("decision_dimension") or f"assessment:{item.get('id')}",
                "scope_ids": deepcopy(item.get("scope_ids", [])),
                "decision": item.get("recommendation"),
                "reason": item.get("recommendation_reason", item.get("business_consequence")),
                "source_assessment_id": item.get("id"),
                "superseded_by": None,
            }
        )
    return {
        "schema_version": 3,
        "document_type": "engineering-decision-log",
        "blueprint_sha256": blueprint_sha256,
        "decisions": sorted(decisions, key=lambda item: str(item.get("id"))),
    }


def _uiux_complete(uiux: dict[str, Any]) -> bool:
    if uiux.get("provider_neutral") is not True or not isinstance(uiux.get("page_contracts"), list):
        return False
    for page in uiux["page_contracts"]:
        if not isinstance(page, dict):
            return False
        for field in READINESS_PAGE_FIELDS:
            section = page.get(field)
            if not isinstance(section, dict) or section.get("status") == "gap" or not section.get("value"):
                return False
    return bool(uiux.get("acceptance_scenarios"))


def _backend_state(
    backend: dict[str, Any] | None,
    not_applicable: bool,
    backend_response: dict[str, Any] | None = None,
) -> str:
    if not_applicable:
        return "not-applicable"
    if backend is None:
        return "proposal-drafting"
    if backend_response is not None:
        if backend_response.get("scope", {}).get("contract_scope") != "full":
            return "proposal-synced"
        return {
            "intake": "proposal-synced",
            "in-review": "proposal-synced",
            "needs-change": "drifted",
            "rejected": "drifted",
            "confirmed": "confirmed",
            "baseline": "baseline",
            "changed": "controlled-change",
        }.get(backend_response.get("outcome"), "proposal-synced")
    authority = backend.get("authority_state")
    mapping = {"proposal": "proposal-synced", "confirmed": "confirmed", "baseline": "baseline", "changed": "controlled-change"}
    return mapping.get(authority, "proposal-drafting")


def _adapt_readiness(readiness: dict[str, Any], backend_state: str) -> dict[str, Any]:
    """Separate frontend implementation readiness from integration readiness."""

    result = deepcopy(readiness)
    for module in result.get("modules", []):
        if not isinstance(module, dict):
            continue
        gates = [item for item in module.get("gates", []) if isinstance(item, dict)]
        backend_gate = next((item for item in gates if item.get("role") == "backend-dependency"), None)
        if isinstance(backend_gate, dict):
            backend_gate["contract_lane_state"] = backend_state
            if backend_state == "not-applicable":
                backend_gate.update({"readiness": "fully-ready", "state": "ready", "blockers": []})
        frontend_gates = [item for item in gates if item.get("role") != "backend-dependency"]
        frontend_allowed = all(item.get("state") in {"ready", "conditional-ready"} for item in frontend_gates)
        integration_allowed = frontend_allowed and all(
            item.get("state") in {"ready", "conditional-ready"} for item in gates
        )
        module["implementation_allowed"] = frontend_allowed
        module["frontend_implementation_allowed"] = frontend_allowed
        module["integration_release_allowed"] = integration_allowed
    return result


def _frontend_readiness_passes(readiness: dict[str, Any]) -> bool:
    modules = [item for item in readiness.get("modules", []) if isinstance(item, dict)]
    return bool(modules) and all(item.get("frontend_implementation_allowed") is True for item in modules)


def _feedback_blockers(feedback: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for question in feedback.get("questions", []):
        if not isinstance(question, dict) or question.get("status") in RESOLVED_FEEDBACK:
            continue
        result.append(
            {
                "code": "BP-FEEDBACK-UNRESOLVED",
                "id": question.get("id"),
                "message": f"技术反馈 {question.get('id', '<unknown>')} 尚未形成可实施决定",
            }
        )
    return result


def _build_plan(
    baseline: dict[str, Any], process: dict[str, Any], assessment: dict[str, Any], feedback: dict[str, Any],
    *, implementation_mode: str, hard_spec_ids: list[str], authorized: bool,
) -> dict[str, Any]:
    blueprint_sha = baseline["blueprint"]["sha256"]
    pages = {item.get("id"): item for item in process.get("pages", []) if isinstance(item, dict)}
    states_by_page: dict[str, list[str]] = {}
    for state in process.get("states", []):
        if isinstance(state, dict) and state.get("page_id") and state.get("id"):
            states_by_page.setdefault(str(state["page_id"]), []).append(str(state["id"]))
    slices: list[dict[str, Any]] = []
    for task in process.get("tasks", []):
        if not isinstance(task, dict) or not task.get("id"):
            continue
        page_id = task.get("page_id")
        module_id = task.get("module_id")
        dependency_ids = sorted(
            {
                *task.get("precondition_ids", []),
                *task.get("rule_ids", []),
                *task.get("permission_ids", []),
                *task.get("backend_capability_ids", []),
            }
        )
        slices.append(
            {
                "id": f"SLICE-{task['id']}",
                "scope_ids": sorted({value for value in (module_id, task["id"]) if value}),
                "goal": task.get("purpose") or task.get("name") or task["id"],
                "page_ids": [page_id] if page_id in pages else [],
                "state_ids": sorted(states_by_page.get(str(page_id), [])),
                "dependency_ids": dependency_ids,
                "acceptance_ids": sorted(task.get("acceptance_ids", [])),
                "status": "authorized" if authorized else "planned",
            }
        )
    acceptance_plan = [
        {
            "id": item.get("id"),
            "given": item.get("given"),
            "when": item.get("when"),
            "then": item.get("then"),
        }
        for item in baseline.get("semantic_model", {}).get("acceptances", [])
        if isinstance(item, dict)
    ]
    return {
        "schema_version": 3,
        "document_type": "frontend-implementation-plan",
        "blueprint_sha256": blueprint_sha,
        "implementation_mode": implementation_mode,
        "scope_ids": sorted(baseline.get("scope_ids", [])),
        "slices": sorted(slices, key=lambda item: item["id"]),
        "acceptance_plan": sorted(acceptance_plan, key=lambda item: str(item.get("id"))),
        "hard_spec_semantic_ids": sorted(set(hard_spec_ids)),
        "blockers": _feedback_blockers(feedback),
        "assessment_ids": sorted(
            str(item.get("id")) for item in assessment.get("assessments", [])
            if isinstance(item, dict) and item.get("id")
        ),
    }


def _gate(state: str, evidence_refs: list[str] | None = None, blockers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"state": state, "evidence_refs": evidence_refs or [], "blockers": blockers or []}


def _build_lifecycle(
    blueprint_sha256: str,
    *,
    implementation_mode: str,
    plan_ready: bool,
    backend_state: str,
    blockers: list[dict[str, Any]],
) -> dict[str, Any]:
    planning = "plan-ready" if plan_ready else "needs-bp"
    p1 = "passed" if plan_ready else "blocked"
    return {
        "schema_version": 3,
        "document_type": "frontend-lifecycle",
        "blueprint_sha256": blueprint_sha256,
        "implementation_mode": implementation_mode,
        "tracks": {
            "planning": {"state": planning, "evidence_refs": ["outputs/frontend/10_planned/09_implementation-plan.yaml"], "blockers": blockers},
            "implementation": {"state": "not-started", "evidence_refs": [], "blockers": []},
            "backend_contract": {"state": backend_state, "evidence_refs": [], "blockers": []},
            "anatomy": {"state": "absent", "evidence_refs": [], "blockers": []},
        },
        "gates": {
            "P0": _gate("passed", ["outputs/frontend/00_input/blueprint-baseline.yaml"]),
            "P1": _gate(p1, ["outputs/frontend/10_planned/09_implementation-plan.yaml"] if plan_ready else [], blockers),
            "P2": _gate("pending"),
            "P3": _gate("pending"), "P4": _gate("pending"), "P5": _gate("pending"),
            "P6": _gate("pending"), "P7": _gate("pending"),
        },
        "implementation_authorization": {"state": "not-authorized"},
    }


def _backend_authorizes(mode: str, state: str) -> bool:
    if state == "not-applicable":
        return True
    if mode == "contract-first-parallel":
        return state in {"proposal-synced", "confirmed", "baseline", "integration-verified"}
    if mode == "integrated":
        return state in {"confirmed", "baseline", "integration-verified"}
    return False


def compile_preimplementation(
    baseline: dict[str, Any], assessment_input: dict[str, Any], *,
    feedback_input: dict[str, Any] | None = None,
    delta_acceptance_receipt: dict[str, Any] | None = None,
    decision_delta: dict[str, Any] | None = None,
    decisions_input: dict[str, Any] | None = None,
    provider_overlay: dict[str, Any] | None = None,
    backend_contract: dict[str, Any] | None = None,
    backend_response: dict[str, Any] | None = None,
    backend_contract_artifact_sha256: str | None = None,
    backend_not_applicable: bool = False,
    implementation_mode: str = "undecided",
    hard_spec_ids: Iterable[str] = (),
    authorization_ref: str | None = None,
    project_root: Path | None = None,
    trellis_task_dir: Path | None = None,
    trellis_task_id: str | None = None,
    allow_legacy_ui_hints: bool = False,
    as_of: date | None = None,
) -> tuple[dict[str, dict[str, Any]], str]:
    if implementation_mode not in IMPLEMENTATION_MODES:
        raise PreparationError(f"implementation_mode 无效: {implementation_mode}")
    blueprint = baseline.get("blueprint")
    if baseline.get("schema_version") != 2 or baseline.get("document_type") != "blueprint-baseline" or not isinstance(blueprint, dict):
        raise PreparationError("baseline 必须是 schema_version=2 的 blueprint-baseline")
    blueprint_sha = blueprint.get("sha256")
    if not isinstance(blueprint_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", blueprint_sha):
        raise PreparationError("baseline blueprint.sha256 无效")
    _validate_input_document(assessment_input, document_type="technical-assessment", blueprint_sha256=blueprint_sha, allow_versions={2, 3})
    if assessment_input.get("audit_complete") is not True:
        raise PreparationError("technical-assessment 尚未完成完整审计")
    coverage_errors = verify_coverage_receipt(assessment_input, baseline)
    if coverage_errors:
        raise PreparationError(
            "technical-assessment coverage receipt validation failed: "
            + "; ".join(coverage_errors)
        )
    assessment_v2 = deepcopy(assessment_input)
    assessment_v2["schema_version"] = 2
    try:
        expected_feedback = build_feedback_register(baseline, assessment_v2)
    except ContractError as exc:
        raise PreparationError(
            "technical-assessment trust validation failed: " + "; ".join(exc.errors)
        ) from exc
    assessment = _v3_copy(assessment_v2, "technical-assessment", blueprint_sha)
    feedback = (
        _v3_copy(expected_feedback, "bp-feedback-register", blueprint_sha)
        if feedback_input is None
        else _v3_copy(feedback_input, "bp-feedback-register", blueprint_sha)
    )
    if feedback_input is not None:
        _validate_input_document(feedback_input, document_type="bp-feedback-register", blueprint_sha256=blueprint_sha, allow_versions={2, 3})
        _validate_feedback_authority(
            baseline,
            assessment_v2,
            feedback_input,
            delta_acceptance_receipt,
            decision_delta,
        )
    elif delta_acceptance_receipt is not None or decision_delta is not None:
        raise PreparationError(
            "blueprint decision delta inputs require the matching external bp-feedback-register"
        )
    decisions = _derived_decisions(assessment, blueprint_sha) if decisions_input is None else _v3_copy(decisions_input, "engineering-decision-log", blueprint_sha)
    if decisions_input is not None:
        _validate_input_document(decisions_input, document_type="engineering-decision-log", blueprint_sha256=blueprint_sha, allow_versions={2, 3})
    normalized_hard_spec = sorted(set(str(item) for item in hard_spec_ids))
    invalid_hard_spec = [item for item in normalized_hard_spec if not HARD_SPEC_ID_RE.fullmatch(item)]
    if invalid_hard_spec:
        raise PreparationError("frontend-hard-spec semantic ID 无效: " + ", ".join(invalid_hard_spec))
    if backend_contract is not None:
        if backend_contract.get("schema_version") != 3 or backend_contract.get("document_type") != "frontend-backend-contract":
            raise PreparationError("--backend-contract 必须是 schema_version=3 的 frontend-backend-contract")
        if backend_contract.get("blueprint_sha256") != blueprint_sha:
            raise PreparationError("frontend-backend-contract.blueprint_sha256 与 baseline 不一致")
        if backend_contract.get("authority_state") not in {"proposal", "confirmed", "baseline", "changed"}:
            raise PreparationError("frontend-backend-contract.authority_state 无效")
        binding: dict[str, str] | None = None
        if backend_contract.get("proposal_binding") is not None:
            try:
                binding = validate_proposal_binding(backend_contract.get("proposal_binding"))
            except ContractModelError as exc:
                raise PreparationError(str(exc)) from exc
        if backend_response is not None:
            if binding is None:
                raise PreparationError(
                    "--backend-response requires a v3 frontend proposal with proposal_binding"
                )
            if backend_contract_artifact_sha256 is None:
                raise PreparationError(
                    "backend response aggregation requires the exact persisted proposal artifact hash"
                )
            try:
                backend_contract = validate_compiled_contract(backend_contract)
                backend_response = validate_backend_response(backend_response, binding)
                if require_sha(
                    backend_response.get("proposal_artifact_sha256"),
                    "backend_response.proposal_artifact_sha256",
                ) != require_sha(
                    backend_contract_artifact_sha256,
                    "backend_contract_artifact_sha256",
                ):
                    raise PreparationError("backend response does not bind the exact persisted proposal artifact bytes")
                candidate = backend_contract.get("candidate_openapi")
                if not isinstance(candidate, dict) or backend_response.get("candidate_openapi_sha256") != candidate.get("sha256"):
                    raise PreparationError("backend response candidate OpenAPI hash does not match the proposal")
                proposal_feature_ids = sorted(str(item) for item in backend_contract.get("feature_ids", []))
                proposal_operation_ids = sorted(
                    operation["id"]
                    for feature in backend_contract.get("features", [])
                    for operation in feature.get("transport", {}).get("operations", [])
                )
                proposal_architecture_ids = sorted(
                    decision["id"]
                    for feature in backend_contract.get("features", [])
                    for decision in feature.get("architecture_decisions", [])
                )
                response_scope = backend_response["scope"]
                if (
                    not set(response_scope["feature_ids"]).issubset(proposal_feature_ids)
                    or not set(response_scope["operation_ids"]).issubset(proposal_operation_ids)
                    or not set(response_scope["architecture_decision_ids"]).issubset(proposal_architecture_ids)
                ):
                    raise PreparationError("backend response scope references IDs outside the exact proposal")
                if response_scope["contract_scope"] == "full" and (
                    response_scope["feature_ids"] != proposal_feature_ids
                    or response_scope["operation_ids"] != proposal_operation_ids
                ):
                    raise PreparationError("full backend response scope does not cover the exact proposal")
            except ContractModelError as exc:
                raise PreparationError(str(exc)) from exc
    elif backend_response is not None:
        raise PreparationError("--backend-response requires --backend-contract")

    # Use the stable v2 semantic compiler internally, then publish only v3 planned documents.
    initial = compile_models_v3(baseline, allow_legacy_ui_hints=allow_legacy_ui_hints, as_of=as_of)
    uiux_v2 = compile_spec(baseline, {**initial["process-task-interface-model"], "schema_version": 2}, assessment_v2, provider_overlay)
    uiux_errors = validate_spec(uiux_v2)
    if uiux_errors:
        raise PreparationError("provider-neutral UI/UX 功能规格无效: " + "; ".join(uiux_errors))
    models = compile_models_v3(
        baseline,
        backend_contract_document=None,
        uiux_spec_document=uiux_v2,
        allow_legacy_ui_hints=allow_legacy_ui_hints,
        as_of=as_of,
    )
    uiux = _v3_copy(uiux_v2, "uiux-functional-spec", blueprint_sha)
    backend_state = _backend_state(backend_contract, backend_not_applicable, backend_response)
    models["frontend-readiness-audit"] = _adapt_readiness(models["frontend-readiness-audit"], backend_state)
    blockers = _feedback_blockers(feedback)
    plan_ready = not blockers and _uiux_complete(uiux) and _frontend_readiness_passes(models["frontend-readiness-audit"])
    if authorization_ref is not None:
        raise PreparationError(
            "prepare is preflight-only and cannot authorize implementation; "
            "use manage_frontend_lifecycle.py authorize"
        )
    if trellis_task_dir is not None or trellis_task_id is not None:
        raise PreparationError(
            "Trellis task context is verified only by manage_frontend_lifecycle.py authorize"
        )
    plan = _build_plan(
        baseline, models["process-task-interface-model"], assessment, feedback,
        implementation_mode=implementation_mode, hard_spec_ids=normalized_hard_spec, authorized=False,
    )
    lifecycle = _build_lifecycle(
        blueprint_sha, implementation_mode=implementation_mode, plan_ready=plan_ready,
        backend_state=backend_state, blockers=blockers,
    )
    documents = {
        "frontend-lifecycle": lifecycle,
        "frontend-domain-projection": models["frontend-domain-projection"],
        "process-task-interface-model": models["process-task-interface-model"],
        "technical-assessment": assessment,
        "bp-feedback-register": feedback,
        "engineering-decision-log": decisions,
        "traceability-plan": models["traceability-plan"],
        "frontend-readiness-audit": models["frontend-readiness-audit"],
        "uiux-functional-spec": uiux,
        "frontend-implementation-plan": plan,
    }
    contracts = _load_contract(SCHEMA_ROOT / "document-contracts.json")
    errors = [
        f"{document_type}: {error}"
        for document_type, document in documents.items()
        for error in validate_document(document_type, document, contracts)
    ]
    if errors:
        raise PreparationError("v3 planned contract 校验失败: " + "; ".join(errors))
    return documents, render_brief(baseline, documents, project_root=project_root)


def _lines(values: Iterable[Any], formatter) -> list[str]:
    result = [formatter(item) for item in values]
    return result or ["- 无"]


def _page_spec_toc_lines(project_root: Path) -> list[str]:
    """Return TOC lines pointing at compiled page-spec MDs, or [] if not adopted.

    Reads page-readiness-registry.yaml (opt-in). When adopted, each entry's
    spec_md_path + status becomes a TOC row. Returns [] when the registry is
    absent (caller falls back to the coverage-count display).
    """
    registry_path = project_root / "outputs" / "frontend" / "10_planned" / "page-readiness-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(registry, dict):
        return []
    lines: list[str] = []
    for entry in registry.get("pages", []) or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("page_id"), str):
            continue
        page_id = entry["page_id"]
        status = entry.get("status", "?")
        md_path = entry.get("spec_md_path") or f"outputs/frontend/30_generated/page-specs/{page_id.replace('/', '-').replace(':', '-')}.md"
        lines.append(f"- `{page_id}` [{status}] -> `{md_path}`")
    return lines


def _compute_source_digest(baseline: dict[str, Any], documents: dict[str, dict[str, Any]]) -> str:
    """SHA256 of canonical machine-source bytes that feed the brief (blueprint + every compiled document)."""
    digest = hashlib.sha256()
    digest.update(_canonical(baseline))
    digest.update(b"\0")
    for key in sorted(documents):
        doc = documents[key]
        if isinstance(doc, dict):
            digest.update(key.encode("utf-8"))
            digest.update(b"\0")
            digest.update(_canonical(doc))
            digest.update(b"\0")
    return digest.hexdigest()


def render_brief(baseline: dict[str, Any], documents: dict[str, dict[str, Any]], project_root: Path | None = None) -> str:
    blueprint = baseline["blueprint"]
    process = documents["process-task-interface-model"]
    assessment = documents["technical-assessment"]
    feedback = documents["bp-feedback-register"]
    uiux = documents["uiux-functional-spec"]
    plan = documents["frontend-implementation-plan"]
    lifecycle = documents["frontend-lifecycle"]
    body: list[str] = [
        "# 前端实施简报",
        "",
        "## 权威基线",
        "",
        f"- 蓝图：`{blueprint.get('id')}` / `{blueprint.get('version')}`",
        f"- SHA-256：`{blueprint.get('sha256')}`",
        f"- 实施模式：`{lifecycle.get('implementation_mode')}`",
        f"- 规划状态：`{lifecycle.get('tracks', {}).get('planning', {}).get('state')}`",
        "",
        "## 业务范围与目标",
        "",
    ]
    body.extend(_lines(baseline.get("scope_ids", []), lambda item: f"- `{item}`"))
    body.extend(["", "## 过程、任务与候选页面", ""])
    body.extend(_lines(process.get("tasks", []), lambda item: f"- `{item.get('id')}`：{item.get('purpose') or item.get('name') or '待补充'}；候选页面 `{item.get('page_id') or '无'}`"))
    body.extend(["", "## UI/UX 功能合同", ""])
    # When the project has adopted per-page tech specs (page-readiness-registry),
    # render a TOC pointing at the compiled page-spec MDs for depth, instead of
    # duplicating per-page coverage counts here (research 08-05-per-page-tech-spec,
    # simplification S5). Fall back to the coverage-count display when not adopted.
    page_spec_toc = _page_spec_toc_lines(project_root) if project_root is not None else []
    if page_spec_toc:
        body.extend(["页面级 spec 已启用，逐页深度见 page-spec MD 视图："])
        body.extend(page_spec_toc)
    else:
        body.extend(_lines(uiux.get("page_contracts", []), lambda item: f"- `{item.get('id')}`：覆盖 {sum(1 for field in PAGE_FIELDS if isinstance(item.get(field), dict) and item[field].get('value'))}/{len(PAGE_FIELDS)} 个功能维度"))
    body.extend(["", "## 技术评估", ""])
    body.extend(_lines(assessment.get("assessments", []), lambda item: f"- `{item.get('id')}` [{item.get('priority')}] {item.get('technical_conflict')} → {item.get('disposition')}"))
    body.extend(["", "## BP 技术反馈", ""])
    body.extend(_lines(feedback.get("questions", []), lambda item: f"- `{item.get('id')}` [{item.get('status')}] {item.get('business_consequence') or item.get('scenario')}"))
    body.extend(["", "## 实施切片", ""])
    body.extend(_lines(plan.get("slices", []), lambda item: f"- `{item.get('id')}` [{item.get('status')}] {item.get('goal')}；页面 {', '.join(f'`{value}`' for value in item.get('page_ids', [])) or '无'}"))
    body.extend(["", "## 验收计划", ""])
    body.extend(_lines(plan.get("acceptance_plan", []), lambda item: f"- `{item.get('id')}`：Given {item.get('given')} / When {item.get('when')} / Then {item.get('then')}"))
    body.extend(["", "## frontend-hard-spec 引用", ""])
    body.extend(_lines(plan.get("hard_spec_semantic_ids", []), lambda item: f"- `{item}`"))
    body.extend(["", "## 阻断项", ""])
    body.extend(_lines(plan.get("blockers", []), lambda item: f"- `{item.get('code')}`：{item.get('message')}"))
    body.extend([
        "",
        "> 本简报是开发前只读编译视图，只包含 PLANNED 语义，不代表仓库中已有文件、symbol、line、commit 或 hash。",
        "",
    ])
    body_text = "\n".join(body)
    body_digest = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
    source_digest = _compute_source_digest(baseline, documents)
    header = (
        BRIEF_FRONTMATTER
        + "<!-- POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3 -->\n"
        + f"<!-- Source-Digest: {source_digest} -->\n"
        + f"<!-- Body-SHA256: {body_digest} -->\n"
    )
    return header + body_text


def _payloads(baseline: dict[str, Any], documents: dict[str, dict[str, Any]], brief: str) -> dict[str, bytes]:
    result = {
        f"outputs/frontend/10_planned/{PLANNED_FILES[document_type]}": _canonical(document)
        for document_type, document in documents.items()
    }
    result["outputs/frontend/00_input/blueprint-baseline.yaml"] = _canonical(baseline)
    result[BRIEF_OUTPUT_PATH] = brief.encode("utf-8")
    return result


def _resolve_payload_targets(project_root: Path, payloads: dict[str, bytes]) -> dict[str, Path]:
    """Resolve every fixed prepare target through the shared ownership policy."""

    resolved: dict[str, Path] = {}
    for relative in sorted(payloads):
        if relative == BRIEF_OUTPUT_PATH:
            allowed = (BRIEF_OUTPUT_PATH,)
        else:
            allowed = ("outputs/frontend",)
        resolved[relative] = resolve_output_path(
            project_root,
            relative,
            allowed_roots=allowed,
        )[0]
    return resolved


def _write_atomic(
    project_root: Path, payloads: dict[str, bytes], targets: dict[str, Path]
) -> None:
    outputs = project_root / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".frontend-prepare-v3-", dir=outputs))
    backups: dict[Path, bytes | None] = {}
    written: list[Path] = []
    try:
        for relative, payload in sorted(payloads.items()):
            candidate = stage.joinpath(*_relative_path(relative).parts)
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_bytes(payload)
        for relative, payload in sorted(payloads.items()):
            target = targets[relative]
            if target.is_file() and target.read_bytes() == payload:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            backups[target] = target.read_bytes() if target.is_file() else None
            os.replace(stage.joinpath(*_relative_path(relative).parts), target)
            written.append(target)
    except BaseException:
        for target in reversed(written):
            before = backups[target]
            if before is None:
                target.unlink(missing_ok=True)
            else:
                rollback = stage / f"rollback-{len(written)}"
                rollback.write_bytes(before)
                os.replace(rollback, target)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _relative_path(value: str) -> Path:
    pure = Path(value.replace("/", os.sep))
    if pure.is_absolute() or ".." in pure.parts:
        raise PreparationError(f"不安全输出路径: {value}")
    return pure


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--blueprint-baseline", type=Path, required=True)
    parser.add_argument("--technical-assessment", type=Path, required=True)
    parser.add_argument("--bp-feedback-register", type=Path)
    parser.add_argument("--bp-decision-delta", type=Path)
    parser.add_argument("--bp-delta-acceptance-receipt", type=Path)
    parser.add_argument("--engineering-decisions", type=Path)
    parser.add_argument("--provider-overlay", type=Path)
    parser.add_argument("--backend-contract", type=Path)
    parser.add_argument(
        "--backend-response",
        type=Path,
        help="Read-only backend-owned response bound to the exact frontend proposal.",
    )
    parser.add_argument("--backend-not-applicable", action="store_true")
    parser.add_argument("--implementation-mode", choices=sorted(IMPLEMENTATION_MODES), default="undecided")
    parser.add_argument("--hard-spec-id", action="append", default=[])
    parser.add_argument("--authorization-ref")
    parser.add_argument("--trellis-task-dir", type=Path)
    parser.add_argument("--trellis-task-id")
    parser.add_argument("--allow-legacy-ui-hints", action="store_true")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.backend_not_applicable and args.backend_contract:
            raise PreparationError("--backend-not-applicable 与 --backend-contract 不能同时使用")
        if args.backend_not_applicable and args.backend_response:
            raise PreparationError("--backend-not-applicable and --backend-response cannot be used together")
        root = args.project_root.resolve()
        baseline = _load(args.blueprint_baseline)
        documents, brief = compile_preimplementation(
            baseline,
            _load(args.technical_assessment),
            feedback_input=_load(args.bp_feedback_register) if args.bp_feedback_register else None,
            delta_acceptance_receipt=(
                _load(args.bp_delta_acceptance_receipt)
                if args.bp_delta_acceptance_receipt
                else None
            ),
            decision_delta=_load(args.bp_decision_delta) if args.bp_decision_delta else None,
            decisions_input=_load(args.engineering_decisions) if args.engineering_decisions else None,
            provider_overlay=_load(args.provider_overlay) if args.provider_overlay else None,
            backend_contract=_load(args.backend_contract) if args.backend_contract else None,
            backend_response=_load(args.backend_response) if args.backend_response else None,
            backend_contract_artifact_sha256=(
                hashlib.sha256(args.backend_contract.read_bytes()).hexdigest()
                if args.backend_contract
                else None
            ),
            backend_not_applicable=args.backend_not_applicable,
            implementation_mode=args.implementation_mode,
            hard_spec_ids=args.hard_spec_id,
            authorization_ref=args.authorization_ref,
            project_root=root,
            trellis_task_dir=args.trellis_task_dir,
            trellis_task_id=args.trellis_task_id,
            allow_legacy_ui_hints=args.allow_legacy_ui_hints,
            as_of=args.as_of,
        )
        payloads = _payloads(baseline, documents, brief)
        targets = _resolve_payload_targets(root, payloads)
        changes = []
        for relative, payload in sorted(payloads.items()):
            target = targets[relative]
            status = "unchanged" if target.is_file() and target.read_bytes() == payload else ("changed" if target.exists() else "added")
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            _write_atomic(root, payloads, targets)
        print(json.dumps({"ok": True, "dry_run": not args.confirm, "changes": changes, "lifecycle": documents["frontend-lifecycle"]}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (PreparationError, CompileError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
