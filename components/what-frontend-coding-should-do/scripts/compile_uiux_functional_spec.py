#!/usr/bin/env python3
"""Compile the mandatory provider-neutral UI/UX functional machine source."""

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
from copy import deepcopy
from pathlib import Path
from typing import Any

from output_path_policy import OutputPathError, resolve_output_path


ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
PAGE_FIELDS = (
    "information_architecture",
    "work_context",
    "layout_regions",
    "visual_hierarchy",
    "field_groups",
    "business_states",
    "request_states",
    "edit_states",
    "mode_states",
    "forms",
    "tables",
    "batch_operations",
    "dangerous_actions",
    "feedback_recovery",
    "permissions",
    "responsive_behavior",
    "keyboard_accessibility",
    "acceptance",
)
READINESS_PAGE_FIELDS = (
    "information_architecture",
    "work_context",
    "layout_regions",
    "business_states",
    "request_states",
    "edit_states",
    "mode_states",
    "permissions",
    "feedback_recovery",
    "keyboard_accessibility",
    "acceptance",
)
STATUSES = {"confirmed", "proposed", "gap"}


class UiuxError(ValueError):
    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise UiuxError(f"文档根节点必须是对象: {path}")
    return value


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _section(raw: Any, evidence_ref: str, page_authority: str) -> dict[str, Any]:
    if isinstance(raw, dict) and raw.get("status") in STATUSES and "value" in raw:
        section = deepcopy(raw)
        if page_authority == "legacy-bp-ui-hint-non-authoritative" and section.get("status") == "confirmed":
            section["status"] = "proposed"
            section["authority"] = "legacy-hint-non-authoritative"
        section.setdefault("evidence", [evidence_ref])
        return section
    if raw not in (None, "", [], {}):
        return {
            "status": "proposed",
            "value": deepcopy(raw),
            "evidence": [evidence_ref],
            "authority": "frontend-engineering-proposal",
        }
    return {"status": "gap", "value": None, "evidence": [], "gap_reason": "蓝图/过程模型未提供，不得编造"}


def validate_spec(spec: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if spec.get("schema_version") != 2 or spec.get("document_type") != "uiux-functional-spec":
        errors.append("spec 必须是 schema_version=2 的 uiux-functional-spec")
    if not re.fullmatch(r"[0-9a-f]{64}", str(spec.get("blueprint_sha256", ""))):
        errors.append("blueprint_sha256 无效")
    pages = spec.get("page_contracts")
    if not isinstance(pages, list) or not pages:
        errors.append("page_contracts 必须非空")
        pages = []
    seen: set[str] = set()
    for index, page in enumerate(pages):
        if not isinstance(page, dict):
            errors.append(f"page_contracts[{index}] 必须是对象")
            continue
        page_id = page.get("id")
        if not isinstance(page_id, str) or not ID_RE.fullmatch(page_id) or page_id in seen:
            errors.append(f"page_contracts[{index}].id 非法或重复")
        else:
            seen.add(page_id)
        for field in PAGE_FIELDS:
            section = page.get(field)
            if not isinstance(section, dict) or section.get("status") not in STATUSES or "value" not in section:
                errors.append(f"page_contracts[{index}].{field} 缺少 provider-neutral 状态化契约")
            elif section.get("status") == "gap" and not section.get("gap_reason"):
                errors.append(f"page_contracts[{index}].{field} gap 缺少 gap_reason")
    acceptance = spec.get("acceptance_scenarios")
    if not isinstance(acceptance, list) or not acceptance:
        errors.append("acceptance_scenarios 必须为每页保留条目")
    provider = spec.get("provider_overlay")
    if not isinstance(provider, dict) or provider.get("required") is not False:
        errors.append("provider_overlay 必须显式声明 optional")
    return sorted(set(errors))


def validate_ready_page_contracts(spec: dict[str, Any], module_ids: list[str] | set[str]) -> list[str]:
    """Reject a readiness claim when its provider-neutral page contract still has functional gaps."""

    errors: list[str] = []
    requested = {str(value) for value in module_ids if str(value).strip()}
    pages = spec.get("page_contracts")
    if spec.get("document_type") != "uiux-functional-spec" or not isinstance(pages, list):
        return ["实施授权要求有效的 uiux-functional-spec"]
    relevant_pages: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        raw_page_modules = page.get("module_ids")
        page_modules = {
            str(value) for value in raw_page_modules
            if str(value).strip()
        } if isinstance(raw_page_modules, list) else set()
        # Missing module ownership is treated conservatively as shared/in-scope.
        if not requested or not page_modules or requested.intersection(page_modules):
            relevant_pages.append(page)
    if not relevant_pages:
        errors.append("授权模块缺少对应 UIUX page contract")
        return errors
    for page in relevant_pages:
        page_id = page.get("id", "<missing>")
        for field in READINESS_PAGE_FIELDS:
            section = page.get(field)
            if not isinstance(section, dict) or section.get("status") == "gap":
                errors.append(f"{page_id}.{field} 仍为 gap，UIUX gate 不得 Ready")
                continue
            if section.get("value") in (None, "", [], {}):
                errors.append(f"{page_id}.{field} 缺少可实施值，UIUX gate 不得 Ready")
    return sorted(set(errors))


def compile_spec(
    baseline: dict[str, Any], process_model: dict[str, Any], assessment: dict[str, Any], overlay: dict[str, Any] | None = None
) -> dict[str, Any]:
    errors: list[str] = []
    sha = baseline.get("blueprint", {}).get("sha256")
    if baseline.get("document_type") != "blueprint-baseline" or not re.fullmatch(r"[0-9a-f]{64}", str(sha or "")):
        errors.append("baseline 无效")
    for label, document, expected in (
        ("process", process_model, "process-task-interface-model"),
        ("assessment", assessment, "technical-assessment"),
    ):
        if document.get("document_type") != expected or document.get("blueprint_sha256") != sha:
            errors.append(f"{label} 文档类型或 blueprint_sha256 不匹配")
    pages = process_model.get("pages")
    if not isinstance(pages, list) or not pages:
        errors.append("process.pages 必须非空，无法凭空生成页面")
        pages = []
    if overlay is not None:
        if overlay.get("document_type") != "uiux-provider-evidence-overlay" or overlay.get("blueprint_sha256") != sha:
            errors.append("外部 provider overlay 类型或 hash 不匹配")
    if errors:
        raise UiuxError(errors)

    overlays = {
        item.get("page_id"): item for item in (overlay or {}).get("pages", []) if isinstance(item, dict)
    }
    contracts: list[dict[str, Any]] = []
    acceptance: list[dict[str, Any]] = []
    for index, page in enumerate(pages):
        if not isinstance(page, dict) or not isinstance(page.get("id"), str) or not ID_RE.fullmatch(page["id"]):
            raise UiuxError(f"process.pages[{index}].id 必须是稳定 ID")
        page_id = page["id"]
        raw_module_ids = page.get("module_ids")
        contract: dict[str, Any] = {
            "id": page_id,
            "name": page.get("name", page_id),
            "module_ids": sorted({str(value) for value in raw_module_ids if str(value).strip()}) if isinstance(raw_module_ids, list) else [],
            "source_ref": f"process-task-interface-model.pages[{index}]",
            "authority": page.get("authority", "frontend-planned-candidate"),
            "generated_from_task_ids": deepcopy(page.get("generated_from_task_ids", [])),
        }
        for field in PAGE_FIELDS:
            contract[field] = _section(page.get(field), contract["source_ref"], contract["authority"])
        provider_page = overlays.get(page_id)
        if provider_page:
            contract["provider_evidence"] = {
                "provider": (overlay or {}).get("provider"),
                "evidence_refs": deepcopy(provider_page.get("evidence_refs", [])),
                "visual_proposals": deepcopy(provider_page.get("visual_proposals", {})),
                "authority": "optional-evidence-not-business-truth",
            }
        acceptance.append(
            {
                "id": f"ACCEPT-{page_id}",
                "page_id": page_id,
                "status": contract["acceptance"]["status"],
                "scenarios": deepcopy(contract["acceptance"]["value"]),
                "gap_reason": contract["acceptance"].get("gap_reason"),
            }
        )
        contracts.append(contract)
    result = {
        "schema_version": 2,
        "document_type": "uiux-functional-spec",
        "blueprint_sha256": sha,
        "provider_neutral": True,
        "page_contracts": sorted(contracts, key=lambda value: value["id"]),
        "acceptance_scenarios": sorted(acceptance, key=lambda value: value["id"]),
        "provider_overlay": {
            "required": False,
            "present": overlay is not None,
            "provider": (overlay or {}).get("provider"),
            "authority": "optional-evidence-not-business-truth",
        },
    }
    validation = validate_spec(result)
    if validation:
        raise UiuxError(validation)
    return result


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--process-model", type=Path, required=True)
    parser.add_argument("--assessment", type=Path, required=True)
    parser.add_argument("--provider-overlay", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = compile_spec(
            _load(args.baseline), _load(args.process_model), _load(args.assessment),
            _load(args.provider_overlay) if args.provider_overlay else None,
        )
        payload = _canonical(result)
        target, target_rel = resolve_output_path(args.project_root, args.output, allowed_roots=("outputs/frontend/10_working",))
        if args.confirm:
            _atomic_write(target, payload)
        print(json.dumps({"ok": True, "confirmed": args.confirm, "output": target_rel, "sha256": hashlib.sha256(payload).hexdigest(), "spec": result}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (UiuxError, OutputPathError, OSError, json.JSONDecodeError) as exc:
        errors = exc.errors if isinstance(exc, UiuxError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
