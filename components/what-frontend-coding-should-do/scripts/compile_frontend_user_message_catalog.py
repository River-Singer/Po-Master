#!/usr/bin/env python3
"""Compile the User Message Catalog.

The User Message Catalog is the machine-readable factsource for user-facing
copy, especially error messages. It lives at
outputs/frontend/10_planned/user-message-catalog.yaml and decouples stable user
message references from the error-to-UI-state mapping.

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
- Messages are derived from error-to-ui-state ``user_message_ref`` values and
  from api-error-mapping ``user_message_zh`` copy.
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
ERROR_TO_UI_STATE_PATH = "outputs/frontend/10_planned/error-to-ui-state.yaml"
API_ERROR_MAPPING_PATH = "outputs/frontend/10_planned/api-error-mapping.yaml"
OUTPUT_PATH = "outputs/frontend/10_planned/user-message-catalog.yaml"

# Default copy for known error codes.
_DEFAULT_COPY: dict[str, tuple[str, str, str]] = {
    "MSG.VALIDATION_FAILED": ("请求参数校验失败，请修正标红字段后重试", "form", "medium"),
    "MSG.PERMISSION_DENIED": ("您没有执行该操作的权限", "toast", "high"),
    "MSG.REVISION_CONFLICT": ("数据已被他人修改，请查看冲突并决定保留哪一版", "dialog", "high"),
    "MSG.RECORD_NOT_FOUND": ("记录不存在或已被删除", "page", "medium"),
    "MSG.AUTH_INVALID_CREDENTIALS": ("用户名或密码错误", "login-form", "high"),
    "MSG.UNAUTHENTICATED": ("会话已失效，请重新登录", "toast", "high"),
    "MSG.SESSION_EXPIRED": ("登录已过期，请重新登录", "toast", "high"),
    "MSG.RATE_LIMITED": ("操作过于频繁，请稍后再试", "toast", "medium"),
    "MSG.SERVICE_UNAVAILABLE": ("服务暂时不可用，请稍后重试", "toast", "medium"),
    "MSG.TIMEOUT": ("请求超时，请检查网络后重试", "toast", "medium"),
    "MSG.ORIGIN_REJECTED": ("请求来源校验失败，请联系管理员", "toast", "high"),
}


class UserMessageCatalogError(ValueError):
    """Raised when user message catalog derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise UserMessageCatalogError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise UserMessageCatalogError(f"{path} 根节点必须是对象")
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
    raise UserMessageCatalogError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - user-message-catalog 绑定蓝图"
    )


def _derive_user_message_catalog(
    baseline_sha: str,
    error_to_ui_state: dict[str, Any] | None,
    api_error_mapping: dict[str, Any] | None,
) -> dict[str, Any]:
    refs: set[str] = set()
    copy_overrides: dict[str, str] = {}

    if isinstance(error_to_ui_state, dict):
        for mapping in error_to_ui_state.get("mappings", []) or []:
            if not isinstance(mapping, dict):
                continue
            ref = mapping.get("user_message_ref")
            if isinstance(ref, str) and ref:
                refs.add(ref)

    if isinstance(api_error_mapping, dict):
        for mapping in api_error_mapping.get("mappings", []) or []:
            if not isinstance(mapping, dict):
                continue
            ref = mapping.get("user_message_ref") or mapping.get("error_code") and f"MSG.{mapping['error_code']}"
            zh = mapping.get("user_message_zh")
            if isinstance(ref, str) and ref:
                refs.add(ref)
            if isinstance(zh, str) and zh:
                copy_overrides[ref] = zh

    messages: list[dict[str, Any]] = []
    for ref in sorted(refs):
        default = _DEFAULT_COPY.get(ref)
        if default:
            text_zh, context, risk_level = default
            allows_ai_rewrite = risk_level != "high"
        else:
            text_zh = f"TODO: 编写 {ref} 的文案"
            context = "TODO: declare context"
            risk_level = "low"
            allows_ai_rewrite = True
        text_zh = copy_overrides.get(ref, text_zh)
        messages.append({
            "id": ref,
            "text_zh": text_zh,
            "context": context,
            "risk_level": risk_level,
            "allows_ai_rewrite": allows_ai_rewrite,
        })

    if not messages:
        messages.append({
            "id": "MSG.TODO_DECLARE_MESSAGE",
            "text_zh": "TODO: 在 api-requirement-registry 中声明 expected_errors 以生成消息文案",
            "context": "placeholder",
            "risk_level": "low",
            "allows_ai_rewrite": False,
        })

    return {
        "schema_version": 1,
        "document_type": "user-message-catalog",
        "blueprint_sha256": baseline_sha,
        "messages": messages,
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UserMessageCatalogError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise UserMessageCatalogError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_user_message_catalog(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the user message catalog.

    Returns a mapping of repo-relative output path -> document dict. Returns an
    empty dict when no blueprint baseline is present. The document is validated
    against ``document-contracts.json`` before return.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    error_to_ui_state = _load_json(root.joinpath(*Path(ERROR_TO_UI_STATE_PATH).parts))
    api_error_mapping = _load_json(root.joinpath(*Path(API_ERROR_MAPPING_PATH).parts))
    document = _derive_user_message_catalog(baseline_sha, error_to_ui_state, api_error_mapping)
    # Merge-preserving: read our own output (not just upstream) so human-written
    # text_zh / context survive re-run; add only new derived messages.
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"messages": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise UserMessageCatalogError("user-message-catalog 校验失败: " + "; ".join(errors))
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
        raise UserMessageCatalogError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        documents = compile_user_message_catalog(args.project_root.resolve())
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline present - user-message-catalog is blueprint-bound; nothing to produce",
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
    except (UserMessageCatalogError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
