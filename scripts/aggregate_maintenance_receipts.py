#!/usr/bin/env python3
"""Validate component maintenance receipts without impersonating closeout."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


FIXED_COMPONENT_IDS = [
    "frontend-hard-spec",
    "backend-hard-spec",
    "what-bp-should-do",
    "what-frontend-coding-should-do",
    "what-backend-coding-should-do",
]
LOAD_STATES = {"loaded", "not_applicable", "unavailable"}
DECISIONS = {"changed", "already_current", "no_relevant_impact", "blocked"}
LIST_FIELDS = {
    "reviewed_paths",
    "affected_stable_ids",
    "changed_outputs",
    "validations",
    "evidence",
    "blockers",
}
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
EVENT_ID_RE = re.compile(r"^ME-[A-F0-9]{32}$")


def _digest_value(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_receipt(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise ValueError(f"{path}: receipt must be JSON-compatible YAML") from exc
        value = yaml.safe_load(text)
    if not isinstance(value, dict):
        raise ValueError(f"{path}: receipt root must be a mapping")
    return value


def _validate_closeout_receipt(
    receipt: dict[str, Any],
    task_id: str | None,
    review_range: str | None,
) -> list[str]:
    errors: list[str] = []
    if receipt.get("schema_version") != 1:
        errors.append("closeout receipt: schema_version must be 1")
    if receipt.get("document_type") != "pomaster-closeout-receipt":
        errors.append("closeout receipt: document_type must be pomaster-closeout-receipt")
    if receipt.get("task_id") != task_id:
        errors.append("closeout receipt: task_id mismatch")
    if receipt.get("review_range") != review_range:
        errors.append("closeout receipt: review_range mismatch")
    if not isinstance(receipt.get("repository_revision"), str) or not receipt.get("repository_revision"):
        errors.append("closeout receipt: repository_revision must be non-empty")
    if receipt.get("decision") != "allow-closeout":
        errors.append("closeout receipt: decision must be allow-closeout")
    if receipt.get("blocked_conditions") != []:
        errors.append("closeout receipt: allow-closeout requires empty blocked_conditions")
    if receipt.get("blockers") != []:
        errors.append("closeout receipt: allow-closeout requires empty blockers")
    if not isinstance(receipt.get("semantic_completeness_sha256"), str) or not re.fullmatch(
        r"[a-f0-9]{64}", receipt.get("semantic_completeness_sha256", "")
    ):
        errors.append("closeout receipt: semantic_completeness_sha256 must be lowercase sha256")
    checks = receipt.get("checks")
    required = {"tester-quality", "spec-replay", "spec-intrusion", "spec-content-guard"}
    if not isinstance(checks, dict) or set(checks) != required:
        errors.append("closeout receipt: exact closeout check set is required")
    else:
        waived_ids: set[str] = set()
        for check_id, value in checks.items():
            status = value.get("status") if isinstance(value, dict) else None
            allowed = {"passed", "waived"} if check_id == "tester-quality" else {"passed"}
            if status not in allowed:
                errors.append(f"closeout receipt: {check_id} status {status!r} is not authorized")
            if status == "waived":
                waived_ids.add(check_id)

        waivers = receipt.get("waivers")
        if not isinstance(waivers, list):
            errors.append("closeout receipt: waivers must be a list")
            waivers = []
        valid_waivers: dict[str, dict[str, Any]] = {}
        for waiver in waivers:
            if not isinstance(waiver, dict):
                errors.append("closeout receipt: waiver entries must be objects")
                continue
            check_id = waiver.get("check_id")
            if check_id in valid_waivers:
                errors.append(f"closeout receipt: duplicate waiver for {check_id}")
                continue
            if waiver.get("schema_version") != 1 or waiver.get("document_type") != "pomaster-closeout-waiver":
                errors.append(f"closeout receipt: invalid typed waiver for {check_id}")
                continue
            if (
                check_id != "tester-quality"
                or waiver.get("task_id") != task_id
                or waiver.get("review_range") != review_range
                or waiver.get("repository_revision") != receipt.get("repository_revision")
                or not isinstance(waiver.get("owner"), str)
                or not waiver.get("owner", "").strip()
                or not isinstance(waiver.get("reason"), str)
                or not waiver.get("reason", "").strip()
            ):
                errors.append(f"closeout receipt: waiver scope/owner/reason mismatch for {check_id}")
                continue
            valid_waivers[str(check_id)] = waiver
        if set(valid_waivers) != waived_ids:
            errors.append("closeout receipt: waived checks and typed waivers must match exactly")

    evidence_bindings = receipt.get("evidence_bindings")
    if not isinstance(evidence_bindings, list):
        errors.append("closeout receipt: evidence_bindings must be a list")
        evidence_bindings = []
    waiver_evidence: dict[str, str] = {}
    for binding in evidence_bindings:
        if not isinstance(binding, dict):
            errors.append("closeout receipt: evidence binding must be an object")
            continue
        if binding.get("type") == "waiver":
            check_id = binding.get("check_id")
            digest = binding.get("sha256")
            if not isinstance(check_id, str) or not re.fullmatch(r"[a-f0-9]{64}", str(digest or "")):
                errors.append("closeout receipt: invalid waiver evidence binding")
                continue
            waiver_evidence[check_id] = str(digest)
            continue
        path = binding.get("path")
        digest = binding.get("sha256")
        if (
            not isinstance(path, str)
            or not path
            or "\\" in path
            or path.startswith("/")
            or ":" in path
            or any(part in {"", ".", ".."} for part in Path(path).parts)
            or not re.fullmatch(r"[a-f0-9]{64}", str(digest or ""))
        ):
            errors.append("closeout receipt: invalid artifact evidence binding")
    if isinstance(checks, dict):
        waivers = receipt.get("waivers") if isinstance(receipt.get("waivers"), list) else []
        for waiver in waivers:
            if not isinstance(waiver, dict):
                continue
            check_id = str(waiver.get("check_id", ""))
            check = checks.get(check_id)
            if (
                isinstance(check, dict)
                and check.get("status") == "waived"
                and waiver_evidence.get(check_id) != _digest_value(waiver)
            ):
                errors.append(f"closeout receipt: missing or stale waiver evidence binding for {check_id}")
    return errors


def aggregate(
    receipts: list[dict[str, Any]],
    closeout_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for receipt in receipts:
        component_id = receipt.get("component_id")
        if component_id in by_id:
            errors.append(f"duplicate receipt: {component_id}")
            continue
        by_id[component_id] = receipt
    ordered: list[dict[str, Any]] = []
    output_owners: dict[str, str] = {}
    for component_id in FIXED_COMPONENT_IDS:
        receipt = by_id.get(component_id)
        if receipt is None:
            errors.append(f"missing receipt: {component_id}")
            continue
        load_state = receipt.get("load_state")
        decision = receipt.get("decision")
        if receipt.get("schema_version") != 1:
            errors.append(f"{component_id}: schema_version must be 1")
        if not isinstance(receipt.get("task_id"), str) or not receipt.get("task_id"):
            errors.append(f"{component_id}: task_id must be a non-empty string")
        if not isinstance(receipt.get("review_range"), str) or not receipt.get("review_range"):
            errors.append(f"{component_id}: review_range must be a non-empty string")
        if not isinstance(receipt.get("reason"), str) or not receipt.get("reason"):
            errors.append(f"{component_id}: reason must be a non-empty string")
        for field in sorted(LIST_FIELDS):
            if not isinstance(receipt.get(field), list):
                errors.append(f"{component_id}: {field} must be a list")
        if load_state not in LOAD_STATES:
            errors.append(f"{component_id}: invalid load_state {load_state!r}")
        if load_state == "loaded" and decision not in DECISIONS:
            errors.append(f"{component_id}: loaded receipt requires a valid decision")
        if load_state != "loaded" and decision is not None:
            errors.append(f"{component_id}: non-loaded receipt requires decision null")
        if decision != "changed" and receipt.get("changed_outputs"):
            errors.append(f"{component_id}: only changed may list changed_outputs")
        if decision == "blocked" and not receipt.get("blockers"):
            errors.append(f"{component_id}: blocked requires blockers")
        event_id = receipt.get("event_id")
        if event_id is not None:
            if not isinstance(event_id, str) or not EVENT_ID_RE.fullmatch(event_id):
                errors.append(f"{component_id}: event_id must be a stable maintenance event id")
            hashes = receipt.get("hashes")
            if not isinstance(hashes, dict):
                errors.append(f"{component_id}: event receipt requires hashes")
            else:
                for hash_name in (
                    "authority_sha256",
                    "facts_sha256",
                    "artifact_sha256",
                    "provenance_sha256",
                ):
                    if not SHA256_RE.fullmatch(str(hashes.get(hash_name) or "")):
                        errors.append(f"{component_id}: {hash_name} must be lowercase sha256")
            if not isinstance(receipt.get("event_ref"), str) or not receipt.get("event_ref"):
                errors.append(f"{component_id}: event receipt requires event_ref")
            if not SHA256_RE.fullmatch(str(receipt.get("event_sha256") or "")):
                errors.append(f"{component_id}: event_sha256 must be lowercase sha256")
        for raw_output in receipt.get("changed_outputs", []):
            if not isinstance(raw_output, str) or not raw_output:
                errors.append(f"{component_id}: changed_outputs entries must be non-empty strings")
                continue
            prior_owner = output_owners.setdefault(raw_output, str(component_id))
            if prior_owner != component_id:
                errors.append(
                    f"output ownership conflict: {raw_output} claimed by "
                    f"{prior_owner} and {component_id}"
                )
        ordered.append(receipt)
    unknown = sorted(set(by_id) - set(FIXED_COMPONENT_IDS))
    if unknown:
        errors.append("unknown component receipts: " + ", ".join(unknown))
    task_ids = sorted({str(item.get("task_id")) for item in ordered if item.get("task_id")})
    review_ranges = sorted({str(item.get("review_range")) for item in ordered if item.get("review_range")})
    if len(task_ids) > 1:
        errors.append("mixed task_id values are not a single maintenance review: " + ", ".join(task_ids))
    if len(review_ranges) > 1:
        errors.append("mixed review_range values are not a single maintenance review: " + ", ".join(review_ranges))
    task_id = task_ids[0] if len(task_ids) == 1 else None
    review_range = review_ranges[0] if len(review_ranges) == 1 else None
    blocked = any(item.get("decision") == "blocked" for item in ordered)
    closeout_errors: list[str] = []
    if closeout_receipt is not None:
        closeout_errors = _validate_closeout_receipt(closeout_receipt, task_id, review_range)
        errors.extend(closeout_errors)
    closeout_authorized = closeout_receipt is not None and not errors and not blocked
    execution_ok = not errors
    # This command is a pure validator/aggregator.  Only the root transaction
    # committer may promote its result to committed=true after every component
    # event, compatibility view, and current-state projection is durable.
    committed = False
    delivery_state = (
        "invalid"
        if errors
        else ("blocked" if blocked else ("complete" if closeout_authorized else "maintenance_complete"))
    )
    if delivery_state == "blocked":
        blockers = sorted({
            str(blocker)
            for item in ordered
            for blocker in item.get("blockers", [])
            if blocker
        })
        objects = "、".join(blockers) if blockers else "组件维护回执"
        summary = (
            f"本轮未完成。缺失 {max(1, len(blockers))} 项：{objects}；"
            "影响：整体交付状态不得提升为完成；下一步：处理阻塞项后按同一 task/review 重新聚合。"
        )
    elif delivery_state == "invalid":
        summary = (
            f"本轮未完成。缺失或无效 {len(errors)} 项：{'、'.join(errors)}；"
            "影响：本次聚合不可提交为权威状态；下一步：修复回执一致性后重新执行。"
        )
    elif delivery_state == "maintenance_complete":
        summary = "本轮维护回执已完成一致性聚合；尚未提供唯一 closeout 授权回执。"
    else:
        summary = "本轮维护回执与唯一 closeout 授权回执均为当前同一 task/review。"
    return {
        # Compatibility projection for v2 consumers. New consumers must inspect
        # execution_ok/committed/delivery_state separately.
        "ok": execution_ok and delivery_state in {"maintenance_complete", "complete"},
        "execution_ok": execution_ok,
        "committed": committed,
        "delivery_state": delivery_state,
        "blocked": blocked,
        "task_id": task_id,
        "review_range": review_range,
        "maintenance_complete": execution_ok and not blocked,
        "closeout_authorized": closeout_authorized,
        "closeout_receipt": closeout_receipt,
        "summary": summary,
        "components": ordered,
        "errors": errors,
    }


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path, nargs="+")
    parser.add_argument("--closeout-receipt", type=Path)
    args = parser.parse_args()
    try:
        result = aggregate(
            [load_receipt(path) for path in args.receipts],
            load_receipt(args.closeout_receipt) if args.closeout_receipt else None,
        )
    except (OSError, ValueError) as exc:
        result = {
            "ok": False,
            "execution_ok": False,
            "committed": False,
            "delivery_state": "invalid",
            "blocked": True,
            "task_id": None,
            "review_range": None,
            "maintenance_complete": False,
            "closeout_authorized": False,
            "closeout_receipt": None,
            "summary": (
                f"本轮未完成。缺失或无效 1 项：{exc}；影响：本次聚合不可提交为权威状态；"
                "下一步：修复回执读取错误后重新执行。"
            ),
            "components": [],
            "errors": [str(exc)],
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
