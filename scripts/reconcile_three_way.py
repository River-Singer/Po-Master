#!/usr/bin/env python3
"""Three-way reconciliation report - Planned / Implemented / Verified (PR-9, §0 S12/S13).

PRD 第 9 章「三方对账显式化」：DISCOVERED→VERIFIED 的单点提升有严格证据链，但
「谁没被验证 / 实现冒充计划 / 脚手架充数」没有横向视图。本模块是一个只读 diff
编译器：汇总既有事实源（零新 collector、零新 factsource），按记录与页面两个维度
输出 Planned（计划态）/ Implemented（已实现未验证）/ Verified & Consistent 三列与
GAP 差集视图。

形式服从现状（不编造）：
  - 记录维度的三态直接来自 20_verified sidecar 的 ``evidence_state``
    （planned / discovered / verified / stale / missing 五枚举，见
    scan_frontend_implementation.py 与 reconcile_frontend_verification.py）——
    「implemented 未验证」就是 discovered|stale，「verified」就是 verified；
  - 页面维度取 Screen Blueprint 目录 + page-readiness-registry 双分母（10_planned）
    与 traceability 图的 page 节点 coordinate_state（20_verified 侧验证态）对差；
  - 缺任一数据源时对应列显式标 n/a（availability=false），绝不臆造状态；
  - Implemented-but-not-Verified 只列出（待既有 reconcile 流程处理），本报告不做
    任何裁决或写入——S12 防线仅呈现「VERIFIED 才算数」的对照关系。

closeout 挂载点（PR-6 借记账兑现）：当消费项目存在 deviation-permits.yaml 时，
过期未清的 ACTIVE Deviation Permit 进入报告 blockers 区（复用 manage_acr 的
evaluate_permit_expiry 单一实现）；同一检查由
evaluate_semantic_completeness 在 closeout 证据区独立执行，两条消费线共享语义。

opt-in：命令驱动生成（reconcile_three_way.py --confirm），不在常规维护链路自动跑
（PRD「不强制每 task 三方对账」）。默认输出
``outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml``：数据源是前端治理
事实源、口径是 frontend 组件的 output ownership；30_generated 是既有的「编译投影」
落位（page-spec MD / predevelopment confirmation MD 同层），报告只是
20_verified+10_planned 之上的派生视图，不是第四层目录也不是新权威文件。
"""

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
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(
    0, str(SCRIPT_DIR.parent / "components" / "what-architect-should-do" / "scripts")
)

from pomaster_transaction import canonical, safe_target  # noqa: E402

REPORT_PATH = "outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml"
VERIFIED_ROOT = "outputs/frontend/20_verified"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
PAGE_READINESS_PATH = "outputs/frontend/10_planned/page-readiness-registry.yaml"
TRACEABILITY_GRAPH_PATH = f"{VERIFIED_ROOT}/05_traceability-impact-graph.yaml"

# sidecar -> 该文件内承载实现记录的列表字段（scan_frontend_implementation 口径）。
SIDECAR_COLLECTIONS: dict[str, tuple[str, ...]] = {
    "01_code-anatomy.yaml": ("coordinates", "routes"),
    "02_runtime-build-map.yaml": ("entries",),
    "03_api-integration-map.yaml": ("operations",),
    "04_test-acceptance-map.yaml": ("acceptances",),
}
SIDECAR_PATHS = tuple(f"{VERIFIED_ROOT}/{name}" for name in SIDECAR_COLLECTIONS)

IMPLEMENTED_STATES = frozenset({"discovered", "stale"})
# 记录 evidence_state 全集（缺失键一律视为输入异常而不是猜测状态）。
KNOWN_RECORD_STATES = frozenset({"planned", "discovered", "verified", "stale", "missing"})


class ReconciliationError(ValueError):
    """Raised when the report cannot be compiled from the project tree."""


def _load_document(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReconciliationError(f"cannot read {path.name}: {exc}") from exc


def _canonical_bytes(document: dict[str, Any]) -> bytes:
    return canonical(document)


# ---------------------------------------------------------------------------
# dimension 1: implementation records (四类 sidecar 记录的三态投影)
# ---------------------------------------------------------------------------

def collect_record_rows(root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Project every implementation record into {planned, implemented, verified}."""

    rows: list[dict[str, Any]] = []
    availability: dict[str, Any] = {}
    for relative in SIDECAR_PATHS:
        name = PurePosixPath(relative).name
        document = _load_document(root.joinpath(*PurePosixPath(relative).parts))
        availability[name] = document is not None
        if document is None:
            continue
        fields = SIDECAR_COLLECTIONS[name]
        for field in fields:
            values = document.get(field)
            if not isinstance(values, list):
                continue
            for record in values:
                if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                    continue
                state = record.get("evidence_state")
                if state not in KNOWN_RECORD_STATES:
                    # Unknown enum value: surface it honestly instead of guessing.
                    raise ReconciliationError(
                        f"{name} 记录 {record['id']} 的 evidence_state 非法: {state!r}"
                        f"（全集 {sorted(KNOWN_RECORD_STATES)}）"
                    )
                rows.append({
                    "id": record["id"],
                    "category": name,
                    "collection": field,
                    "file_path": record.get("file_path"),
                    "evidence_state": state,
                    "planned": state == "planned",
                    "implemented": state in IMPLEMENTED_STATES,
                    "verified": state == "verified",
                    "previously_verified_lost": state == "missing",
                })
    rows.sort(key=lambda item: (item["category"], item["id"]))
    counts = {
        "total": len(rows),
        "planned": sum(1 for row in rows if row["planned"]),
        "implemented_unverified": sum(1 for row in rows if row["implemented"] and not row["verified"]),
        "verified": sum(1 for row in rows if row["verified"]),
        "stale": sum(1 for row in rows if row["evidence_state"] == "stale"),
        "previously_verified_lost": sum(1 for row in rows if row["previously_verified_lost"]),
    }
    return rows, {"files": availability, "counts": counts}


# ---------------------------------------------------------------------------
# dimension 2: pages (双分母 + 验证态)
# ---------------------------------------------------------------------------

def _screen_blueprint_pages(root: Path) -> tuple[dict[str, Any], bool]:
    directory = root.joinpath(*PurePosixPath(SCREEN_BLUEPRINTS_DIR).parts)
    if not directory.is_dir():
        return {}, False
    pages: dict[str, Any] = {}
    for path in sorted(directory.glob("*.yaml")):
        document = _load_document(path)
        if not isinstance(document, dict):
            continue
        page = document.get("page")
        if isinstance(page, dict) and isinstance(page.get("id"), str) and page["id"]:
            pages[page["id"]] = True
    return pages, True


def collect_page_rows(root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Cross the 10_planned page denominators against the 20_verified traceability state."""

    blueprint_pages, blueprints_present = _screen_blueprint_pages(root)
    readiness_document = _load_document(root.joinpath(*PurePosixPath(PAGE_READINESS_PATH).parts))
    readiness_present = isinstance(readiness_document, dict)
    readiness_entries: dict[str, dict[str, Any]] = {}
    if readiness_present:
        for entry in readiness_document.get("pages", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("page_id"), str):
                readiness_entries[entry["page_id"]] = entry

    graph_document = _load_document(root.joinpath(*PurePosixPath(TRACEABILITY_GRAPH_PATH).parts))
    graph_present = isinstance(graph_document, dict)
    page_states: dict[str, str] = {}
    if graph_present:
        for node in graph_document.get("nodes", []) or []:
            if (
                isinstance(node, dict)
                and node.get("kind") == "page"
                and isinstance(node.get("id"), str)
            ):
                page_states[node["id"]] = str(node.get("coordinate_state"))

    page_ids = sorted(set(blueprint_pages) | set(readiness_entries))
    rows: list[dict[str, Any]] = []
    for page_id in page_ids:
        entry = readiness_entries.get(page_id)
        state = page_states.get(page_id)
        rows.append({
            "page_id": page_id,
            "declared_in_blueprint": blueprints_present and page_id in blueprint_pages,
            "declared_in_readiness": page_id in readiness_entries,
            "readiness_status": entry.get("status") if isinstance(entry, dict) else None,
            # n/a stays null when the traceability view (or this chain of custody)
            # is absent - never guessed from readiness attestation alone.
            "verified_view_state": state,
            "verified": graph_present and state == "verified",
        })

    def _denominator_only(source_value: bool, other_value: bool) -> bool:
        return source_value and not other_value

    views = {
        "in_blueprint_not_in_readiness": sorted(
            row["page_id"]
            for row in rows
            if _denominator_only(row["declared_in_blueprint"], row["declared_in_readiness"])
        )
        if readiness_present
        else [],
        "in_readiness_not_in_blueprint": sorted(
            row["page_id"]
            for row in rows
            if _denominator_only(row["declared_in_readiness"], row["declared_in_blueprint"])
        )
        if blueprints_present
        else [],
        "declared_but_not_verified": sorted(
            row["page_id"] for row in rows
            if (row["declared_in_blueprint"] or row["declared_in_readiness"])
            and not row["verified"]
        ) if graph_present else [],
    }
    availability = {
        "screen-blueprints": blueprints_present,
        "page-readiness-registry": readiness_present,
        "traceability-graph": graph_present,
        "n_a_sources": [
            source for source, present in (
                ("screen-blueprints", blueprints_present),
                ("page-readiness-registry", readiness_present),
                ("traceability-graph", graph_present),
            ) if not present
        ],
    }
    counts = {
        "pages": len(rows),
        "verified_pages": sum(1 for row in rows if row["verified"]),
        "unverified_declared_pages": len(views["declared_but_not_verified"]),
        "denominator_gaps": len(views["in_blueprint_not_in_readiness"])
        + len(views["in_readiness_not_in_blueprint"]),
    }
    return rows, {"availability": availability, "counts": counts, "views": views}


# ---------------------------------------------------------------------------
# deviation permits (closeout blocker mount, shared semantics with manage_acr)
# ---------------------------------------------------------------------------

def collect_deviation_blockers(root: Path) -> tuple[list[str], dict[str, Any]]:
    from manage_acr import (  # local import: keeps CLI startup light
        _load_document as acr_load_document,
        evaluate_permit_expiry,
    )

    permits_path = root.joinpath(*PurePosixPath("outputs/frontend/10_planned/deviation-permits.yaml").parts)
    ledger_path = root.joinpath(*PurePosixPath("outputs/frontend/10_planned/acr-ledger.yaml").parts)
    permits_document, permits_load_error = acr_load_document(permits_path)
    ledger_document, _ledger_load_error = acr_load_document(ledger_path)
    availability = {
        "deviation-permits": permits_document is not None,
        "acr-ledger": ledger_document is not None,
        # A present-but-unreadable file is surfaced, never swallowed.
        "load_errors": [
            detail for detail in (
                f"deviation-permits: {permits_load_error}" if permits_load_error else None,
                f"acr-ledger: {_ledger_load_error}" if _ledger_load_error else None,
            ) if detail
        ],
    }
    if permits_document is None:
        return list(availability["load_errors"]), {
            "availability": availability,
            "expired_active_permits": [],
        }

    acr_index: dict[str, dict[str, Any]] = {}
    if isinstance(ledger_document, dict):
        acr_index = {
            entry["acr_id"]: entry
            for entry in (ledger_document.get("entries", []) or [])
            if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str)
        }

    errors: list[str] = []
    expired_active: list[str] = []
    for position, permit in enumerate(permits_document.get("permits", []) or []):
        where = f"deviation-permits.permits[{position}]"
        label = str(permit.get("id")) if isinstance(permit, dict) and permit.get("id") else where
        if not isinstance(permit, dict):
            errors.append(f"{where} 必须是对象")
            continue
        state, detail = evaluate_permit_expiry(permit, acr_index)
        if state == "expired" and permit.get("status") == "ACTIVE":
            expired_active.append(label)
            errors.append(
                f"Deviation Permit {label} 过期未清（blocker）: {detail}"
                "——用 manage_acr.py clear --permit 显式清偿或在 deviation-permits.yaml 置 CLEARED"
            )
        elif state == "expired":
            errors.append(f"Deviation Permit {label}: {detail}")
    return errors, {"availability": availability, "expired_active_permits": expired_active}


# ---------------------------------------------------------------------------
# report assembly
# ---------------------------------------------------------------------------

def build_report(root: Path, *, task_id: str, review_range: str) -> dict[str, Any]:
    root = root.resolve()
    record_rows, records_meta = collect_record_rows(root)
    page_rows, pages_meta = collect_page_rows(root)
    permit_blockers, permits_meta = collect_deviation_blockers(root)

    pending_reconcile = [
        {"id": row["id"], "category": row["category"], "evidence_state": row["evidence_state"],
         "reason": (
             "previously-verified-record-now-missing" if row["previously_verified_lost"]
             else ("drifted-after-verification" if row["evidence_state"] == "stale"
                   else "implemented-but-not-verified")
         )}
        for row in record_rows
        if (row["implemented"] and not row["verified"]) or row["previously_verified_lost"]
    ]
    drift_register = _load_document(root.joinpath(*PurePosixPath(f"{VERIFIED_ROOT}/06_drift-register.yaml").parts))
    open_blocking_drift = sorted(
        str(item.get("id"))
        for item in ((drift_register or {}).get("items", []) if isinstance(drift_register, dict) else [])
        if isinstance(item, dict) and item.get("state") == "open" and item.get("blocking") is True
        and isinstance(item.get("id"), str)
    )

    inputs = {
        "implemented_verified_sidecars": {
            **records_meta["files"],
            "paths": list(SIDECAR_PATHS),
        },
        "traceability_graph": {"path": TRACEABILITY_GRAPH_PATH},
        "drift_register": {
            "path": f"{VERIFIED_ROOT}/06_drift-register.yaml",
            "present": drift_register is not None,
        },
        "planned_denominators": {
            "screen-blueprints": {"path": SCREEN_BLUEPRINTS_DIR, **{
                "present": pages_meta["availability"]["screen-blueprints"]}},
            "page-readiness-registry": {"path": PAGE_READINESS_PATH, **{
                "present": pages_meta["availability"]["page-readiness-registry"]}},
        },
        "governance_ledgers": {
            "deviation-permits": {"present": permits_meta["availability"]["deviation-permits"]},
            "acr-ledger": {"present": permits_meta["availability"]["acr-ledger"]},
        },
    }

    no_sidecars_at_all = not any(records_meta["files"].get(name) for name in SIDECAR_COLLECTIONS)
    record_counts = dict(records_meta["counts"])
    if no_sidecars_at_all:
        record_counts = {"total": 0, "note": "n/a: no 20_verified implementation sidecars found"}

    report = {
        "schema_version": 1,
        "document_type": "three-way-reconciliation-report",
        "task_id": task_id,
        "review_range": review_range,
        "generated_by": {
            "tool": "pomaster/scripts/reconcile_three_way.py",
            "mode": "read-only-diff-view",
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        },
        "inputs": inputs,
        "dimensions": {
            "implementation_records": {
                "projection": "sidecar evidence_state planned/discovered|stale/verified",
                "available": not no_sidecars_at_all,
                "counts": record_counts,
                "rows": [] if no_sidecars_at_all else [
                    {key: row[key] for key in (
                        "id", "category", "collection", "file_path", "evidence_state",
                        "planned", "implemented", "verified", "previously_verified_lost",
                    )}
                    for row in record_rows
                ],
            },
            "pages": {
                "projection": "blueprint+readiness denominators vs traceability page nodes",
                "available": bool(page_rows) or pages_meta["availability"]["screen-blueprints"]
                or pages_meta["availability"]["page-readiness-registry"],
                "n_a_sources": pages_meta["availability"]["n_a_sources"],
                "counts": pages_meta["counts"],
                "rows": page_rows,
            },
        },
        "views": {
            "in_planned_not_implemented": pages_meta["views"]["in_blueprint_not_in_readiness"],
            "in_implemented_not_planned": pages_meta["views"]["in_readiness_not_in_blueprint"],
            "in_implemented_not_verified_records": [item["id"] for item in pending_reconcile],
            "declared_but_not_verified_pages": pages_meta["views"]["declared_but_not_verified"],
            "open_blocking_drift_items": open_blocking_drift,
        },
        "pending_reconcile": {
            "policy": "只列不改：这些漂移项仍走既有 DISCOVERED->VERIFIED reconcile 流程",
            "items": pending_reconcile,
        },
        "blockers": {
            "deviation_permits_expired_active": permits_meta["expired_active_permits"],
            "messages": permit_blockers,
        },
        "ok": not permit_blockers,
    }
    return report


def atomic_write(target: Path, payload: bytes) -> None:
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


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", default="current-task")
    parser.add_argument("--review-range", default="working-tree")
    parser.add_argument("--output", default=REPORT_PATH)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)

    if sys.platform.startswith("win"):
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        target = safe_target(root, args.output.replace("\\", "/")) if args.confirm else None
        report = build_report(root, task_id=args.task_id, review_range=args.review_range)
        if target is not None and target.is_file():
            previous = _load_document(target)
            if isinstance(previous, dict):
                previous_comparable = json.loads(json.dumps(previous))
                report_comparable = json.loads(json.dumps(report))
                previous_generated = previous_comparable.get("generated_by")
                report_generated = report_comparable.get("generated_by")
                if isinstance(previous_generated, dict) and isinstance(report_generated, dict):
                    previous_at = previous_generated.pop("generated_at", None)
                    report_generated.pop("generated_at", None)
                    if previous_comparable == report_comparable and isinstance(previous_at, str):
                        report["generated_by"]["generated_at"] = previous_at
        payload = _canonical_bytes(report)
        response: dict[str, Any] = {
            "ok": bool(report["ok"]),
            "dry_run": not args.confirm,
            "report_path": args.output,
            "dimensions": {
                "implementation_records": report["dimensions"]["implementation_records"]["counts"],
                "pages": report["dimensions"]["pages"]["counts"],
            },
            "views": report["views"],
            "pending_reconcile_count": len(report["pending_reconcile"]["items"]),
            "blockers": report["blockers"]["messages"],
        }
        if args.confirm:
            assert target is not None
            atomic_write(target, payload)
            response["written"] = True
            response["sha256"] = hashlib.sha256(payload).hexdigest()
        else:
            response["written"] = False
        print(json.dumps(response, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1
    except (ReconciliationError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
