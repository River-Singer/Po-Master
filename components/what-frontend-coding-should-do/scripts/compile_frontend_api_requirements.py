#!/usr/bin/env python3
"""Compile the API Requirement Registry from Screen Blueprints.

The API Requirement Registry is the frontend-owned layer between a page's
composition and the backend contract (outputs/archive/discussions/log-20260731.md
section 3). It captures WHAT the page needs from the backend (proposed by
frontend) BEFORE the contract is confirmed:

  outputs/frontend/10_planned/api-requirement-registry.yaml

This compiler derives one API requirement per backend-dependent action found in
the Screen Blueprints (``screen-blueprints/<page-id>.yaml``). The requirement
type is inferred from the action semantic id (CREATE/EDIT/DELETE/SAVE/SUBMIT ->
command; VIEW/GET/LIST -> query; IMPORT/EXPORT -> file; CALCULATE/PROCESS ->
async_task). The status defaults to PROPOSED; only ACCEPTED requirements
(backend-confirmed) may feed ``frontend-backend-contract``.

When no Screen Blueprints exist or they carry no actions yet, a placeholder
requirement is emitted so ``minItems: 1`` is satisfied and the gate fail-closes
on a missing registry rather than an absent one.

Derive + scaffold policy (mirrors compile_frontend_governance_factsources.py):
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
- Each document is validated against ``document-contracts.json`` before return.
- ``updated_at`` is omitted so re-runs are byte-identical.
"""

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
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import blueprint_action_base_id, blueprint_action_id, validate_document  # noqa: E402
from merge_preserving import merge_preserving  # noqa: E402


class ApiRequirementError(ValueError):
    """Raised when API requirement derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ApiRequirementError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ApiRequirementError(f"{path} 根节点必须是对象")
    return value


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise ApiRequirementError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - api-requirement-registry 绑定蓝图"
    )


COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
OUTPUT_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
# Cross-registry id references synced by normalize_api_requirement_ids (bug #3 B).
DATA_MODEL_PATH = "outputs/frontend/10_planned/data-model-registry.yaml"
INTERACTION_REGISTRY_PATH = "outputs/frontend/10_planned/interaction-contract-registry.yaml"

# Hyphen-form id prefix (bug #3): MASTer_master data uses `API-REQ-<PAGE>-<INDEX>`
# but the schema pattern requires dot-form `API_REQ.<DOMAIN>.<ACTION>`. The
# normalization migrates `API-REQ-X-Y` -> `API_REQ.X.Y` (first hyphen -> underscore
# to form the API_REQ token, remaining hyphens -> dots) so ids become pattern-valid.
_HYPHEN_ID_PREFIX = "API-REQ-"

# Action semantic id -> API requirement type / 8-class classification. The action id
# is the stable semantic identifier from action-placement-registry
# (log-20260731 section 2.4).
# Commands need concurrency/idempotency; queries need freshness/caching; files
# need transfer semantics; async tasks need polling/progress.
_COMMAND_ACTIONS = frozenset({
    "ACTION.CREATE", "ACTION.EDIT", "ACTION.DELETE", "ACTION.SAVE",
    "ACTION.SUBMIT", "ACTION.APPROVE", "ACTION.REJECT", "ACTION.CANCEL_ORDER",
})
_QUERY_ACTIONS = frozenset({
    "ACTION.VIEW_DETAIL", "ACTION.VIEW", "ACTION.LIST", "ACTION.SEARCH",
    "ACTION.VIEW_HISTORY", "ACTION.VIEW_AUDIT_LOG",
})
_FILE_UPLOAD_ACTIONS = frozenset({"ACTION.IMPORT", "ACTION.BATCH_IMPORT"})
_FILE_DOWNLOAD_ACTIONS = frozenset({"ACTION.EXPORT", "ACTION.BATCH_EXPORT"})
_ASYNC_ACTIONS = frozenset({"ACTION.CALCULATE", "ACTION.PROCESS"})
_AUTH_ACTIONS = frozenset({"ACTION.LOGIN", "ACTION.LOGOUT", "ACTION.REGISTER", "ACTION.RESET_PASSWORD"})
_SESSION_REFRESH_ACTIONS = frozenset({"ACTION.REFRESH_SESSION", "ACTION.REFRESH"})


def _action_to_types(action_id: str) -> tuple[str, str]:
    """Map an action semantic id to (legacy_type, classification).

    Legacy type preserves the existing 5-class enum for backward compatibility;
    classification uses the 8-class scheme from log-20260730-3.md.

    PR3 item 11: ``action_id`` may carry an ``:instance_id`` suffix
    (e.g. ``ACTION.EXPORT:all``); the suffix is stripped before the lookup so an
    instanced EXPORT still maps to FILE_DOWNLOAD.
    """
    upper = blueprint_action_base_id(action_id).upper()
    if upper in _AUTH_ACTIONS:
        return "command", "AUTH"
    if upper in _SESSION_REFRESH_ACTIONS:
        return "command", "SESSION_REFRESH"
    if upper in _FILE_UPLOAD_ACTIONS:
        return "file", "FILE_UPLOAD"
    if upper in _FILE_DOWNLOAD_ACTIONS:
        return "file", "FILE_DOWNLOAD"
    if upper in _ASYNC_ACTIONS:
        return "async_task", "ASYNC_JOB"
    if upper in _COMMAND_ACTIONS:
        return "command", "COMMAND"
    if upper in _QUERY_ACTIONS:
        return "query", "QUERY"
    # Default: treat unknown actions as queries (safest read-only assumption).
    return "query", "QUERY"


def _requirement_id(page_id: str, action_id: str, index: int) -> str:
    """Build a stable API_REQ.<DOMAIN>.<ACTION> id from page + action.

    PR3 item 11: an instanced action id (``ACTION.EXPORT:all``) is sanitized to
    a pattern-valid verb (``EXPORT_all``) so the resulting API_REQ id matches the
    schema's ``^[A-Z][A-Z0-9_]*(?:\\.[A-Z0-9_]+)+$`` pattern (colons are illegal).
    """
    domain = page_id.replace("PAGE.", "").split(".")[0]
    verb = action_id.replace("ACTION.", "").replace(".", "_").replace(":", "_")
    base = f"API_REQ.{domain}.{verb}"
    return base if index == 0 else f"{base}_{index}"


def _derive_requirement(page_id: str, action_id: str, page_states: list[str], index: int) -> dict[str, Any]:
    """Derive one API requirement from a page + action."""
    req_type, classification = _action_to_types(action_id)
    requirement: dict[str, Any] = {
        "id": _requirement_id(page_id, action_id, index),
        "name_zh": f"TODO: 命名 {action_id} 对应的 API 需求",
        "type": req_type,
        "classification": classification,
        "status": "PROPOSED",
        "contract_drift_status": "backend_review_pending",
        "api_lifecycle": "proposed",
        "capability_id": f"CAPABILITY.{page_id.replace('PAGE.', '').split('.')[0]}.{action_id.replace('ACTION.', '').replace('.', '_').replace(':', '_')}",
        "aggregation_key": page_id.replace("PAGE.", "").split(".")[0],
        "demanded_by_screens": [page_id],
        "demanded_by_actions": [action_id],
        "source": {
            "page": page_id,
            "action": action_id,
        },
        "trigger": {
            "type": "explicit-user-action" if req_type in ("command", "file") or classification in ("COMMAND", "AUTH", "FILE_UPLOAD", "FILE_DOWNLOAD", "ASYNC_JOB", "STREAM") else "page-entry",
            "automatic": req_type == "query" and classification == "QUERY",
        },
        "request_need": {
            "identifiers": ["TODO: declare request identifiers"],
            "fields": ["TODO: declare request fields"],
        },
        "response_need": {
            "fields": ["TODO: declare response fields"],
        },
        "owner": {
            "frontend": "TODO: declare frontend owner",
            "backend": "pending",
        },
        "unresolved": ["request-response-fields-not-declared", "backend-not-reviewed"],
    }
    # Map page states to frontend_states for this requirement.
    state_map: dict[str, str] = {}
    for state in page_states:
        state_lower = state.lower()
        if "load" in state_lower or "pending" in state_lower:
            state_map["loading"] = state
        elif "ready" in state_lower or "success" in state_lower:
            state_map["success"] = state
        elif "error" in state_lower or "fail" in state_lower:
            state_map["error"] = state
        elif "empty" in state_lower or "not_found" in state_lower:
            state_map["not_found"] = state
        elif "permission" in state_lower or "forbidden" in state_lower:
            state_map["forbidden"] = state
    if state_map:
        requirement["frontend_states"] = state_map
    # Commands / uploads / async jobs need concurrency + idempotency declarations.
    if classification in ("COMMAND", "FILE_UPLOAD", "ASYNC_JOB"):
        requirement["concurrency"] = {
            "required": True,
            "proposed_strategy": "TODO: declare concurrency strategy (e.g. optimistic-lock)",
        }
        requirement["idempotency"] = {
            "required": True,
            "reason": "TODO: declare idempotency reason",
        }
        requirement["expected_errors"] = ["VALIDATION_FAILED", "PERMISSION_DENIED", "REVISION_CONFLICT"]
    return requirement


def _derive_api_requirements(
    baseline_sha: str, screen_blueprints: list[dict[str, Any]]
) -> dict[str, Any]:
    """Derive the API requirement registry from Screen Blueprints.

    For each backend-dependent action on each page, emit one requirement. When
    no blueprints or no actions are present, emit a placeholder so the registry
    exists and parses (the gate fail-closes on a missing registry).
    """
    requirements: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    for blueprint in screen_blueprints:
        page = blueprint.get("page")
        if not isinstance(page, dict):
            continue
        page_id = page.get("id")
        if not isinstance(page_id, str) or not page_id:
            continue
        page_states = page.get("states")
        if not isinstance(page_states, list):
            page_states = []
        actions = page.get("actions")
        if not isinstance(actions, list):
            continue
        for action in actions:
            if not isinstance(action, dict):
                continue
            action_id = blueprint_action_id(action)
            if not action_id:
                continue
            count = seen_ids.get(action_id, 0)
            requirements.append(_derive_requirement(page_id, action_id, page_states, count))
            seen_ids[action_id] = count + 1
    if not requirements:
        # Placeholder so minItems:1 is satisfied; the gate fail-closes on a
        # missing registry, and the human replaces this with real requirements.
        requirements.append({
            "id": "API_REQ.TODO_DECLARE_REQUIREMENT",
            "name_zh": "TODO: 登记 Screen Blueprint 中 backend 依赖动作对应的 API 需求",
            "type": "query",
            "classification": "QUERY",
            "status": "DRAFT",
            "contract_drift_status": "backend_review_pending",
            "api_lifecycle": "proposed",
            "source": {"page": "TODO: declare source page"},
            "trigger": {"type": "page-entry", "automatic": True},
            "request_need": {"identifiers": ["TODO"], "fields": ["TODO"]},
            "response_need": {"fields": ["TODO"]},
            "owner": {"frontend": "TODO", "backend": "pending"},
            "unresolved": ["no-screen-blueprint-actions-yet"],
        })
    return {
        "schema_version": 1,
        "document_type": "api-requirement-registry",
        "blueprint_sha256": baseline_sha,
        "requirements": sorted(requirements, key=lambda item: item["id"]),
    }


def _load_screen_blueprints(root: Path) -> list[dict[str, Any]]:
    """Load all Screen Blueprint documents from the screen-blueprints directory."""
    blueprints_dir = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if not blueprints_dir.is_dir():
        return []
    documents: list[dict[str, Any]] = []
    for path in sorted(blueprints_dir.glob("*.yaml")):
        document = _load_json(path)
        if isinstance(document, dict) and document.get("document_type") == "screen-blueprint":
            documents.append(document)
    return documents


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiRequirementError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ApiRequirementError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_api_requirements(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the API requirement registry from Screen Blueprints.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present. The document is validated
    against ``document-contracts.json`` before return.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    screen_blueprints = _load_screen_blueprints(root)
    document = _derive_api_requirements(baseline_sha, screen_blueprints)
    # Merge-preserving: preserve human-filled fields (name_zh / expected_errors /
    # frontend_states / contract_*) and add only new derived requirements.
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"requirements": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise ApiRequirementError("api-requirement-registry 校验失败: " + "; ".join(errors))
    return {OUTPUT_PATH: document}


def _atomic_write(target: Path, payload: bytes) -> bool:
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise ApiRequirementError(str(exc)) from exc
    return resolved


def _normalize_requirement_id(req_id: Any) -> str | None:
    """Return the dot-form id for a hyphen-form ``API-REQ-X-Y`` id, else None.

    ``API-REQ-AUTHENTICATE-1`` -> ``API_REQ.AUTHENTICATE.1``. Returns None for ids
    that are already dot-form or don't use the hyphen prefix (left unchanged).
    """
    if not isinstance(req_id, str) or not req_id.startswith(_HYPHEN_ID_PREFIX):
        return None
    return "API_REQ." + req_id[len(_HYPHEN_ID_PREFIX):].replace("-", ".")


def normalize_api_requirement_ids(root: Path) -> dict[str, dict[str, Any]]:
    """Migrate hyphen-form API requirement ids to dot-form across all referencing
    factsources (bug #3 B). One-time, merge-preserving: only renames ids, never
    drops/adds entries or touches human-filled fields.

    Syncs id references in:
    - api-requirement-registry: ``requirements[].id``
    - screen-blueprints: ``page.api_requirements[].id`` (object form) / string refs
    - data-model-registry: ``models[].source_requirement_id``
    - interaction-contract-registry: ``interactions[].api_requirement_ids[]``

    Returns ``{repo-relative path: document}`` for every file that changed. Absent
    files are skipped (interaction-contract-registry is opt-in). Idempotent: a
    second run finds no hyphen ids and returns ``{}``.
    """
    root = root.resolve()
    registry = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    if not isinstance(registry, dict):
        return {}  # nothing to normalize

    # Build old->new id map from the registry's requirements.
    id_map: dict[str, str] = {}
    for req in registry.get("requirements", []) or []:
        if not isinstance(req, dict):
            continue
        old = req.get("id")
        new = _normalize_requirement_id(old)
        if new and new != old:
            id_map[old] = new
    if not id_map:
        return {}  # already dot-form

    changed: dict[str, dict[str, Any]] = {}

    # 1. Rewrite the registry itself.
    for req in registry.get("requirements", []) or []:
        if isinstance(req, dict) and req.get("id") in id_map:
            req["id"] = id_map[req["id"]]
    changed[OUTPUT_PATH] = registry

    # 2. Sync screen-blueprints (page.api_requirements[].id - object or string form).
    sb_dir = root.joinpath(*Path(SCREEN_BLUEPRINTS_DIR).parts)
    if sb_dir.is_dir():
        for path in sorted(sb_dir.glob("*.yaml")):
            doc = _load_json(path)
            if not isinstance(doc, dict):
                continue
            page = doc.get("page")
            if not isinstance(page, dict):
                continue
            apis = page.get("api_requirements")
            if not isinstance(apis, list):
                continue
            doc_changed = False
            new_apis: list[Any] = []
            for entry in apis:
                if isinstance(entry, dict) and entry.get("id") in id_map:
                    entry["id"] = id_map[entry["id"]]
                    doc_changed = True
                elif isinstance(entry, str) and entry in id_map:
                    new_apis.append(id_map[entry])
                    doc_changed = True
                    continue
                new_apis.append(entry)
            if doc_changed:
                page["api_requirements"] = new_apis
                changed[f"{SCREEN_BLUEPRINTS_DIR}/{path.name}"] = doc

    # 3. Sync data-model-registry (models[].source_requirement_id).
    dm = _load_json(root.joinpath(*Path(DATA_MODEL_PATH).parts))
    if isinstance(dm, dict):
        dm_changed = False
        for model in dm.get("models", []) or []:
            if isinstance(model, dict) and model.get("source_requirement_id") in id_map:
                model["source_requirement_id"] = id_map[model["source_requirement_id"]]
                dm_changed = True
        if dm_changed:
            changed[DATA_MODEL_PATH] = dm

    # 4. Sync interaction-contract-registry (interactions[].api_requirement_ids[]).
    ic = _load_json(root.joinpath(*Path(INTERACTION_REGISTRY_PATH).parts))
    if isinstance(ic, dict):
        ic_changed = False
        for inter in ic.get("interactions", []) or []:
            if not isinstance(inter, dict):
                continue
            ids = inter.get("api_requirement_ids")
            if isinstance(ids, list):
                new_ids = [id_map.get(i, i) if isinstance(i, str) else i for i in ids]
                if new_ids != ids:
                    inter["api_requirement_ids"] = new_ids
                    ic_changed = True
        if ic_changed:
            changed[INTERACTION_REGISTRY_PATH] = ic

    return changed


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--blueprint-baseline",
        type=Path,
        help="Override the baseline path (defaults to outputs/frontend/00_input/blueprint-baseline.yaml).",
    )
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    parser.add_argument(
        "--normalize-ids",
        action="store_true",
        help="Migrate hyphen-form API requirement ids (API-REQ-X-Y) to dot-form (API_REQ.X.Y) across api-requirement-registry + screen-blueprints + data-model + interaction-contract-registry. One-time, merge-preserving (only renames ids).",
    )
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.blueprint_baseline is not None:
            baseline_override = args.blueprint_baseline.resolve()
            baseline_rel = root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts)
            try:
                baseline_rel.parent.mkdir(parents=True, exist_ok=True)
                if baseline_override.is_file():
                    baseline_rel.write_bytes(baseline_override.read_bytes())
            except OSError as exc:
                raise ApiRequirementError(f"无法应用 --blueprint-baseline: {exc}") from exc
        if args.normalize_ids:
            documents = normalize_api_requirement_ids(root)
            if not documents:
                print(json.dumps({
                    "ok": True, "dry_run": not args.confirm, "changes": [],
                    "note": "no hyphen-form API-REQ ids found; nothing to normalize",
                }, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
        else:
            documents = compile_api_requirements(root)
            if not documents:
                payload = {
                    "ok": True,
                    "dry_run": not args.confirm,
                    "changes": [],
                    "note": "no blueprint baseline present - api-requirement-registry is blueprint-bound; nothing to produce",
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(root, relative)
            payload = _canonical(document)
            if not target.is_file():
                status = "added"
            elif target.read_bytes() == payload:
                status = "unchanged"
            else:
                status = "changed"
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                _atomic_write(target, _canonical(document))
        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (ApiRequirementError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
