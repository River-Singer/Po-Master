#!/usr/bin/env python3
"""Compile the HTTP Client Policy registry.

The HTTP Client Policy registry is the machine-readable factsource for
authClient / appClient separation, interceptor rules, auth-endpoint whitelist,
401/403 handling, session-refresh single-flight, retry/cancel, and request
tracing. It lives at outputs/frontend/10_planned/http-client-policy.yaml and is
validated by the frontend delivery gate.

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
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
OUTPUT_PATH = "outputs/frontend/10_planned/http-client-policy.yaml"


class HttpClientPolicyError(ValueError):
    """Raised when HTTP client policy derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HttpClientPolicyError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise HttpClientPolicyError(f"{path} 根节点必须是对象")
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
    raise HttpClientPolicyError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - http-client-policy 绑定蓝图"
    )


def _derive_http_client_policy(baseline_sha: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "document_type": "http-client-policy",
        "blueprint_sha256": baseline_sha,
        "clients": [
            {
                "id": "authClient",
                "purpose": "建立/刷新/结束会话、获取当前用户",
                "endpoints": [
                    "POST /auth/login",
                    "POST /auth/logout",
                    "POST /auth/refresh",
                    "GET  /auth/me",
                    "GET  /auth/permissions",
                ],
                "interceptors": {
                    "request": ["trace", "csrf"],
                    "response": ["normalize-error"],
                },
                "recovery": {
                    "auto_refresh_session": False,
                    "single_flight_refresh": True,
                    "excluded_from_business_recovery": True,
                },
            },
            {
                "id": "appClient",
                "purpose": "业务请求（BUC、BOM、文件、计算、其他业务）",
                "interceptors": {
                    "request": ["base-url", "auth-header", "trace", "request-id"],
                    "response": ["normalize-error", "business-auth-recovery"],
                },
                "recovery": {
                    "auto_refresh_session": False,
                    "single_flight_refresh": True,
                    "excluded_from_business_recovery": False,
                    "401_policy": "refresh_session_once_then_replay_once",
                    "403_policy": "reject_no_refresh",
                    "excluded_paths": [],
                    "max_replay_per_request": 1,
                },
            },
        ],
        "global": {
            "base_url_source": "environment_or_contract",
            "default_timeout_ms": 30000,
            "trace_id_header": "X-Trace-Id",
            "request_id_header": "X-Request-Id",
            "abort_controller": "required",
            "retry_policy_default_id": "QUERY_NETWORK_ONLY",
        },
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HttpClientPolicyError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise HttpClientPolicyError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_http_client_policy(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the HTTP client policy registry from the blueprint baseline.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present. The document is validated
    against ``document-contracts.json`` before return.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    document = _derive_http_client_policy(baseline_sha)
    # Merge-preserving: preserve human-added/edited clients and add only new seed
    # clients (removes the "bypass the orchestrator and clobber" footgun).
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"clients": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise HttpClientPolicyError("http-client-policy 校验失败: " + "; ".join(errors))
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
        raise HttpClientPolicyError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        documents = compile_http_client_policy(args.project_root.resolve())
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - http-client-policy is blueprint-bound; nothing to produce",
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
    except (HttpClientPolicyError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
