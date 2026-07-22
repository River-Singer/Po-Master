#!/usr/bin/env python3
"""Validate and aggregate five PoMaster component maintenance receipts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


FIXED_COMPONENT_IDS = [
    "frontend-hard-spec",
    "backend-hard-spec",
    "what-bp-should-do",
    "what-frontend-coding-should-do",
    "what-backend-coding-should-do",
]
LOAD_STATES = {"loaded", "not_applicable", "unavailable", "placeholder"}
DECISIONS = {"changed", "already_current", "no_relevant_impact", "blocked"}
LIST_FIELDS = {
    "reviewed_paths",
    "affected_stable_ids",
    "changed_outputs",
    "validations",
    "evidence",
    "blockers",
}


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


def aggregate(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    errors: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for receipt in receipts:
        component_id = receipt.get("component_id")
        if component_id in by_id:
            errors.append(f"duplicate receipt: {component_id}")
            continue
        by_id[component_id] = receipt
    ordered: list[dict[str, Any]] = []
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
    blocked = any(item.get("decision") == "blocked" for item in ordered)
    execution_ok = not errors
    committed = execution_ok
    delivery_state = "invalid" if errors else ("blocked" if blocked else "complete")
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
    else:
        summary = "本轮维护回执已完成同一 task/review 的一致性聚合。"
    return {
        # Compatibility projection for v2 consumers. New consumers must inspect
        # execution_ok/committed/delivery_state separately.
        "ok": execution_ok and delivery_state == "complete",
        "execution_ok": execution_ok,
        "committed": committed,
        "delivery_state": delivery_state,
        "blocked": blocked,
        "task_id": task_ids[0] if len(task_ids) == 1 else None,
        "review_range": review_ranges[0] if len(review_ranges) == 1 else None,
        "summary": summary,
        "components": ordered,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        result = aggregate([load_receipt(path) for path in args.receipts])
    except (OSError, ValueError) as exc:
        result = {
            "ok": False,
            "execution_ok": False,
            "committed": False,
            "delivery_state": "invalid",
            "blocked": True,
            "task_id": None,
            "review_range": None,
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
