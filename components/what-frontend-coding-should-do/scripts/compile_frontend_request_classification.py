#!/usr/bin/env python3
"""Compile the Request Classification registry.

The Request Classification registry is the machine-readable factsource for the
8 canonical API request classes defined in log-20260730-3.md section 14. It lives
at outputs/frontend/10_planned/request-classification.yaml and is consumed by
both the API requirement compiler (to tag each requirement) and the HTTP client
policy validator (to ensure retry/idempotency/cancel semantics are consistent).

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
OUTPUT_PATH = "outputs/frontend/10_planned/request-classification.yaml"

# 8 canonical request classes and their machine-readable policy.
# These defaults match the Phase 5 archive requirements:
#   - AUTH / SESSION_REFRESH never trigger business auth recovery.
#   - SESSION_REFRESH uses single-flight.
#   - COMMAND / FILE_UPLOAD require idempotency keys.
#   - QUERY is automatically triggered on page entry and is cancelable.
_DEFAULT_CLASSES: list[dict[str, Any]] = [
    {
        "id": "QUERY",
        "description": "读取服务端状态：详情、列表、字典、历史、统计、权限、配置",
        "retryable": True,
        "idempotent": True,
        "max_retries": 2,
        "automatic": True,
        "cancelable": True,
        "requires_idempotency_key": False,
        "auth_recovery": True,
    },
    {
        "id": "COMMAND",
        "description": "改变业务数据：新增、编辑、删除、提交、审批、撤回、复制、计算、锁定、发布",
        "retryable": False,
        "idempotent": False,
        "max_retries": 0,
        "automatic": False,
        "cancelable": False,
        "requires_idempotency_key": True,
        "auth_recovery": True,
    },
    {
        "id": "AUTH",
        "description": "建立/结束/变更会话身份：登录、注册、重置密码、登出",
        "retryable": False,
        "idempotent": False,
        "max_retries": 0,
        "automatic": False,
        "cancelable": False,
        "requires_idempotency_key": False,
        "auth_recovery": False,
    },
    {
        "id": "SESSION_REFRESH",
        "description": "刷新当前会话：/auth/refresh",
        "retryable": False,
        "idempotent": True,
        "max_retries": 0,
        "automatic": True,
        "cancelable": False,
        "requires_idempotency_key": False,
        "auth_recovery": False,
        "single_flight": True,
    },
    {
        "id": "FILE_UPLOAD",
        "description": "上传文件、附件绑定、分片上传",
        "retryable": True,
        "idempotent": True,
        "max_retries": 1,
        "automatic": False,
        "cancelable": True,
        "requires_idempotency_key": True,
        "auth_recovery": True,
    },
    {
        "id": "FILE_DOWNLOAD",
        "description": "下载文件、预览、导出",
        "retryable": True,
        "idempotent": True,
        "max_retries": 1,
        "automatic": True,
        "cancelable": True,
        "requires_idempotency_key": False,
        "auth_recovery": True,
    },
    {
        "id": "ASYNC_JOB",
        "description": "长时间任务：导入、导出、复杂计算、批量处理、文件转换、报表生成",
        "retryable": False,
        "idempotent": False,
        "max_retries": 0,
        "automatic": True,
        "cancelable": True,
        "requires_idempotency_key": False,
        "auth_recovery": True,
    },
    {
        "id": "STREAM",
        "description": "实时通信：SSE、WebSocket、轮询",
        "retryable": True,
        "idempotent": True,
        "max_retries": 3,
        "automatic": True,
        "cancelable": True,
        "requires_idempotency_key": False,
        "auth_recovery": True,
    },
]


class RequestClassificationError(ValueError):
    """Raised when request classification derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RequestClassificationError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RequestClassificationError(f"{path} 根节点必须是对象")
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
    raise RequestClassificationError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - request-classification 绑定蓝图"
    )


def _derive_request_classification(baseline_sha: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "document_type": "request-classification",
        "blueprint_sha256": baseline_sha,
        "classes": sorted(_DEFAULT_CLASSES, key=lambda item: item["id"]),
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RequestClassificationError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise RequestClassificationError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_request_classification(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the request classification registry from the blueprint baseline.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present. The document is validated
    against ``document-contracts.json`` before return.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    document = _derive_request_classification(baseline_sha)
    # Merge-preserving: preserve human-added/edited classes and add only new seed
    # classes (removes the "bypass the orchestrator and clobber" footgun).
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"classes": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise RequestClassificationError("request-classification 校验失败: " + "; ".join(errors))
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
        raise RequestClassificationError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        documents = compile_request_classification(args.project_root.resolve())
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - request-classification is blueprint-bound; nothing to produce",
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
    except (RequestClassificationError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
