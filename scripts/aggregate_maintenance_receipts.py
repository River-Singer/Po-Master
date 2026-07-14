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
        if load_state not in LOAD_STATES:
            errors.append(f"{component_id}: invalid load_state {load_state!r}")
        if load_state == "loaded" and decision not in DECISIONS:
            errors.append(f"{component_id}: loaded receipt requires a valid decision")
        if load_state != "loaded" and decision is not None:
            errors.append(f"{component_id}: non-loaded receipt requires decision null")
        ordered.append(receipt)
    unknown = sorted(set(by_id) - set(FIXED_COMPONENT_IDS))
    if unknown:
        errors.append("unknown component receipts: " + ", ".join(unknown))
    blocked = any(item.get("decision") == "blocked" for item in ordered)
    return {"ok": not errors and not blocked, "blocked": blocked, "components": ordered, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        result = aggregate([load_receipt(path) for path in args.receipts])
    except (OSError, ValueError) as exc:
        result = {"ok": False, "blocked": True, "components": [], "errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
