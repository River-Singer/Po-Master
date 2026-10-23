"""Shared fixture helper (BP-01): approval receipts for hand-authored published blueprints."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from legal_advance import semantic_fingerprint  # noqa: E402


def approval_receipt_for(source: dict[str, Any], *, approval_id: str = "APR-FIXTURE-1") -> dict[str, Any]:
    blueprint = source["blueprint"]
    return {
        "schema_version": 2,
        "document_type": "bp-approval-receipt",
        "authority": "bp-owner",
        "approval_id": approval_id,
        "blueprint_id": blueprint["id"],
        "blueprint_version": blueprint["version"],
        "blueprint_sha256": blueprint["sha256"],
        "blueprint_artifact_sha256": hashlib.sha256(
            json.dumps(source, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest(),
        "approver_authority": "bp-owner-fixture",
        "approver_ref": "APPROVAL-FIXTURE-1",
        "scope_ids": list(source.get("scope_ids", [])),
        "decision": "approved",
        "approved_at": "2026-07-01T00:00:00+08:00",
        "effective_from": "2026-07-01T00:00:00+08:00",
        "supersedes": [],
        "evidence_refs": ["EVIDENCE-FIXTURE-1"],
        "blueprint_semantic_sha256": semantic_fingerprint("bp-blueprint", source, version=2),
        "semantic_profile": "bp-blueprint/2",
        "retroactive": True,
        "retroactive_reason": "fixture: hand-authored published baseline",
    }


def write_approval_receipt_next_to(blueprint_path: Path, source: dict[str, Any] | None = None) -> Path:
    """Write ``bp-approval-receipt.yaml`` beside a published blueprint file (the intake default)."""

    blueprint_path = Path(blueprint_path)
    document = source if source is not None else json.loads(blueprint_path.read_text(encoding="utf-8"))
    target = blueprint_path.with_name("bp-approval-receipt.yaml")
    target.write_text(
        json.dumps(approval_receipt_for(document), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target
