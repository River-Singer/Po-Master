#!/usr/bin/env python3
"""Compile the Error-to-UI-State mapping registry.

The Error-to-UI-State registry is the machine-readable factsource for the full
error mapping chain: backend error code -> frontend error type -> page state ->
user message reference -> recovery action. It lives at
outputs/frontend/10_planned/error-to-ui-state.yaml and is fail-closed: every
expected backend error code declared in api-requirement-registry must have a
mapping.

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
- Mappings are derived from api-requirement-registry ``expected_errors`` and
  merged with any existing entries from api-error-mapping.
- The document is validated against ``document-contracts.json`` before return.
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
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402
from merge_preserving import merge_preserving  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
API_REQUIREMENTS_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
API_ERROR_MAPPING_PATH = "outputs/frontend/10_planned/api-error-mapping.yaml"
OUTPUT_PATH = "outputs/frontend/10_planned/error-to-ui-state.yaml"

# Default frontend error type + UI state + recovery action for known error codes.
_DEFAULT_ERROR_TYPES: dict[str, tuple[str, str, str]] = {
    "VALIDATION_FAILED": ("validation-error", "validation-error", "map-errors-to-fields"),
    "PERMISSION_DENIED": ("forbidden", "forbidden", "navigate-back"),
    "REVISION_CONFLICT": ("conflict", "conflict", "open-conflict-resolution"),
    "RECORD_NOT_FOUND": ("not-found", "not-found", "navigate-back"),
    "AUTH_INVALID_CREDENTIALS": ("invalid-credentials", "invalid-credentials", "wait_for_user_input"),
    "UNAUTHENTICATED": ("unauthenticated", "unauthenticated", "clear-authentication-state"),
    "SESSION_EXPIRED": ("session-expired", "session-expired", "redirect-to-login"),
    "RATE_LIMITED": ("rate-limited", "rate-limited", "retry-after-delay"),
    "SERVICE_UNAVAILABLE": ("service-unavailable", "service-unavailable", "retry-after-delay"),
    "TIMEOUT": ("timeout", "timeout", "retry-after-delay"),
    "ORIGIN_REJECTED": ("origin-rejected", "origin-rejected", "show-security-error"),
}


class ErrorToUiStateError(ValueError):
    """Raised when error-to-ui-state derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ErrorToUiStateError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ErrorToUiStateError(f"{path} 根节点必须是对象")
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
    raise ErrorToUiStateError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - error-to-ui-state 绑定蓝图"
    )


def _mapping_id(error_code: str) -> str:
    parts = error_code.replace("-", "_").split("_")
    return "ERR." + ".".join(part.upper() for part in parts if part)


def _message_ref(error_code: str) -> str:
    return "MSG." + error_code.replace("-", "_").upper()


def _derive_error_to_ui_state(
    baseline_sha: str,
    api_requirements: dict[str, Any] | None,
    api_error_mapping: dict[str, Any] | None,
) -> dict[str, Any]:
    # Collect expected backend error codes from API requirements.
    expected_codes: set[str] = set()
    if isinstance(api_requirements, dict):
        for requirement in api_requirements.get("requirements", []) or []:
            if not isinstance(requirement, dict):
                continue
            for code in requirement.get("expected_errors", []) or []:
                if isinstance(code, str) and code:
                    expected_codes.add(code)

    # Seed from any existing api-error-mapping entries.
    existing: dict[str, dict[str, Any]] = {}
    if isinstance(api_error_mapping, dict):
        for mapping in api_error_mapping.get("mappings", []) or []:
            if not isinstance(mapping, dict):
                continue
            code = mapping.get("error_code")
            if isinstance(code, str) and code:
                existing[code] = mapping

    mappings: list[dict[str, Any]] = []
    for code in sorted(expected_codes):
        default = _DEFAULT_ERROR_TYPES.get(code, ("error", "error", "TODO: declare recovery action"))
        frontend_error_type, ui_state, recovery_action = default
        mapping: dict[str, Any] = {
            "id": _mapping_id(code),
            "backend_code": code,
            "frontend_error_type": frontend_error_type,
            "ui_state": ui_state,
            "recovery_action": recovery_action,
            "retryable": ui_state in {"rate-limited", "timeout", "service-unavailable"},
            "refresh_session": ui_state in {"unauthenticated", "session-expired"},
            "user_message_ref": _message_ref(code),
        }
        existing_mapping = existing.get(code)
        if isinstance(existing_mapping, dict):
            for key in ("http_status", "page_states", "user_message_zh"):
                if key in existing_mapping:
                    mapping[key] = existing_mapping[key]
            if "ui_state" in existing_mapping:
                mapping["ui_state"] = existing_mapping["ui_state"]
        mappings.append(mapping)

    if not mappings:
        # Placeholder so minItems:1 is satisfied; the gate fail-closes on empty mapping.
        mappings.append({
            "id": "ERR.TODO_DECLARE_ERROR",
            "backend_code": "TODO: declare expected backend error code",
            "frontend_error_type": "TODO: declare frontend error type",
            "ui_state": "error",
            "recovery_action": "TODO: declare recovery action",
            "retryable": False,
            "refresh_session": False,
            "user_message_ref": "MSG.TODO_DECLARE_ERROR",
        })

    return {
        "schema_version": 1,
        "document_type": "error-to-ui-state",
        "blueprint_sha256": baseline_sha,
        "mappings": mappings,
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ErrorToUiStateError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ErrorToUiStateError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_error_to_ui_state(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the error-to-UI-state mapping registry.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present. The document is validated
    against ``document-contracts.json`` before return.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    api_requirements = _load_json(root.joinpath(*Path(API_REQUIREMENTS_PATH).parts))
    api_error_mapping = _load_json(root.joinpath(*Path(API_ERROR_MAPPING_PATH).parts))
    document = _derive_error_to_ui_state(baseline_sha, api_requirements, api_error_mapping)
    # Merge-preserving: read our own output (not just api-error-mapping) so
    # human-filled recovery_action / frontend_error_type / ui_state survive
    # re-run; add only new derived mappings.
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"mappings": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise ErrorToUiStateError("error-to-ui-state 校验失败: " + "; ".join(errors))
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
        raise ErrorToUiStateError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        documents = compile_error_to_ui_state(args.project_root.resolve())
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - error-to-ui-state is blueprint-bound; nothing to produce",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(args.project_root.resolve(), relative)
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
                target = _resolve_target(args.project_root.resolve(), relative)
                _atomic_write(target, _canonical(document))
        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (ErrorToUiStateError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
