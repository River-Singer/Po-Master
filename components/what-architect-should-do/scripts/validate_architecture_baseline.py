#!/usr/bin/env python3
"""Fail-closed validator + scaffold for the architecture baseline factsources (F3/F4).

Factsources (PRD chapter 6, capability domain C; decision D4 - schema ships in
PoMaster, value files live in the consumer project):

- ``outputs/frontend/10_planned/authority-map.yaml`` (F3) - which lane owns each
  class of governance fact;
- ``outputs/frontend/10_planned/stack-baseline.yaml`` (F4) - versioned
  technology baseline: capability -> technology -> owner -> status, with
  embedded assumptions / revisit_triggers.

Validation (read-only, fail-closed; never writes):

- authority-map: ``fact_type`` unique, ``owner_lane`` inside the lane enum,
  ``source_pattern`` non-empty, ``fact_type`` snake_case format.
- stack-baseline: ``capability_id`` unique (two entries sharing a capability_id
  = same capability locked to multiple technologies = blocker, scenario S3);
  ``status`` inside the architecture-object specialization of the unified
  state machine (PRD 1.3) with REJECTED rejected (ACR-process state); snapshot
  transition legality: PROPOSED must not supersede (unapproved replacement),
  MIGRATING must supersede (a migration names its source), RETIRED must not
  supersede (terminal boundary), no self-supersede, no supersede cycles;
  CURRENT/CHALLENGED/MIGRATING entries need non-empty ``assumptions`` and
  ``revisit_triggers``; ``owner_lane`` consistent with the authority-map owners
  of ``technology_selection`` / ``frontend_technology``.
- ``--proposal`` (+ ``--actor-lane`` or an ``actor_lane`` field inside the
  proposal document): authority-violation check (scenario S4) - every change
  item's ``fact_type`` owner must match the declared actor lane; a mismatch is
  an error that points at the ACR (PR-6) or the owner lane instead of a dead
  end. A fact_type the authority-map does not govern fails closed.
- value-side ACR closure (PR-6, activates ONLY when
  ``outputs/frontend/10_planned/acr-ledger.yaml`` exists): a stack-baseline
  entry in status CHALLENGED / MIGRATING must name an ``acr_id`` that resolves
  to an ACR whose status is APPROVED or beyond - anything else is 未批准基线变更
  (an unapproved baseline change, scenario S8 counter-example). Without the
  ledger file this whole branch is silent (opt-in by file presence, PRD 12.3).
- layer lifecycle (PR-7a, activates ONLY when
  ``outputs/frontend/10_planned/architecture-constraints.yaml`` exists AND at
  least one layer row carries one of the new fields status /
  promotion_evidence / lifecycle_ops / may_depend_on / owner): ``status``
  stays inside the Layer specialization vocabulary (PLANNED and DEPRECATED
  additionally emit an ADVISORY warning pointing at the ACR channel - L1
  CURRENT_BASELINE vocabulary, guidance never a blocker); PLANNED candidates
  must justify themselves (promotion_evidence or revisit_triggers);
  promotion evidence must use the six-condition Layer Promotion Rule
  vocabulary with unique criteria and non-empty evidence_ref on met=true;
  PROMOTE -> ACTIVE demands >= 4 evidenced conditions; RETIRED is reachable
  only through DEPRECATE (no ACTIVE -> RETIRED shortcut); every op carries
  at + reason, MERGE/DEMOTE/REMOVE also a target. Without lifecycle fields
  in every layer the output stays byte-identical to pre-PR-7a (PRD 12.3).

Scaffold (``--scaffold``, dry-run by default, ``--confirm`` to write): creates
skeleton value files under ``outputs/frontend/10_planned/`` with TODO decision
fields and PROPOSED status. Merge-preserving: an existing file is NEVER
overwritten (reported as ``exists-preserved``), so human content always wins.

Opt-in contract (PRD 12.2/12.3): when neither value file exists, validation is
silently ok ("registry 不存在则门禁静默") - legacy consumers see zero behaviour
change. Removing the files is the symmetric rollback.

Output is JSON ``{"ok": bool, "errors": [...]}``; exit code 0 = ok, 1 = failed.
``--check`` is an explicit alias for the default validation mode.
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
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

# Force UTF-8 stdout/stderr on Windows so Chinese error text survives piped
# runs (same pattern as entropy_scan.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

AUTHORITY_MAP_REL = "outputs/frontend/10_planned/authority-map.yaml"
STACK_BASELINE_REL = "outputs/frontend/10_planned/stack-baseline.yaml"
# F8 (PR-6): adopted ACR ledger. Its presence flips the value-side closure on:
# CHALLENGED / MIGRATING stack-baseline entries must trace an approved ACR.
ACR_LEDGER_REL = "outputs/frontend/10_planned/acr-ledger.yaml"
# PR-7a (F-prd-7a): layer lifecycle carrier - architecture-constraints.yaml is
# the L3/L2 slot of the granularity tower (pomaster/references/granularity-tower.yaml).
ARCHITECTURE_CONSTRAINTS_REL = "outputs/frontend/10_planned/architecture-constraints.yaml"
# Scaffolding only ever writes inside the frontend planned root (the F3/F4 value
# files live there even though the architect lane maintains them - PRD chapter 2).
SCAFFOLD_ALLOWED_ROOT = "outputs/frontend/10_planned"

VALID_LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")
FACT_TYPE_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
# Shipped fact_type vocabulary (12 words). Membership is intentionally OPEN
# (vocabulary grows through a controlled schema revision): the validator pins
# format + uniqueness, not membership. A proposal referencing a fact_type this
# map does not govern fails closed instead.
KNOWN_FACT_TYPES = (
    "api_contract",
    "business_fields",
    "business_rules",
    "frontend_technology",
    "backend_technology",
    "technology_selection",
    "component_identity",
    "visual_tokens",
    "architecture_baseline",
    "state_model",
    "permission_model",
    "error_model",
)
# Stack-baseline entries are technology selections for the frontend stack: their
# owner_lane must match the authority-declared owner of one of these fact types.
AUTHORITY_RELEVANT_FACT_TYPES = ("technology_selection", "frontend_technology")

# Architecture-object specialization of the unified governance state machine
# (PRD 1.3). REJECTED is an ACR-process state and never appears on entries.
STACK_STATUSES = ("PROPOSED", "CURRENT", "CHALLENGED", "MIGRATING", "DEPRECATED", "RETIRED")
BASELINE_HOLDING_STATUSES = ("CURRENT", "CHALLENGED", "MIGRATING")

# Entry statuses that mean "the locked baseline has been disturbed": they must
# trace a governed change once the ACR ledger is adopted (S8 counter-example -
# flipping an entry to MIGRATING without walking the ACR flow is an unapproved
# baseline change, not drift-with-a-note). The check activates ONLY when
# outputs/frontend/10_planned/acr-ledger.yaml exists (opt-in by file presence):
# without the ledger the validator behaves exactly as before (PRD 12.3).
ACR_LINKED_STATUSES = ("CHALLENGED", "MIGRATING")
APPROVED_PLUS_ACR_STATUSES = (
    "APPROVED", "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED",
)

# ---------------------------------------------------------------------------
# Layer lifecycle (PR-7a, PRD chapter 8 / §1.3 third specialization).
#
# Opt-in TWICE over, mirroring the acr-ledger pattern: the whole check needs
# architecture-constraints.yaml to exist AND at least one layer to carry one
# of the new lifecycle fields. A file without any lifecycle field produces
# byte-identical output to pre-PR-7a (PRD 12.3).
# ---------------------------------------------------------------------------
LAYER_STATUSES = ("NOT_REQUIRED", "PLANNED", "ACTIVE", "DEPRECATED", "RETIRED")
# The six Layer Promotion Rule conditions in fixed order (PRD chapter 8,
# line "新层必须满足 6 条件中 >=4，否则 blocker"): satisfy at least 4 of the
# six conditions to earn a layer; PROMOTE-to-ACTIVE enforces >= 4 met.
PROMOTION_CRITERIA = (
    "independent_responsibility",       # ①独立职责
    "multi_module_consumption",         # ②多模块使用
    "stable_contract",                  # ③稳定 Contract
    "independent_evolution_cadence",    # ④独立演进速度
    "independent_quality_attributes",   # ⑤独立质量属性
    "explicit_dependency_direction",    # ⑥明确依赖方向
)
MIN_PROMOTION_MET = 4
LIFECYCLE_OPS = ("CREATE", "PROMOTE", "SPLIT", "MERGE", "DEMOTE", "DEPRECATE", "REMOVE")
TARGET_REQUIRED_OPS = ("MERGE", "DEMOTE", "REMOVE")
# Field presence flips a layer row into lifecycle-aware mode.
LAYER_LIFECYCLE_FIELDS = ("status", "promotion_evidence", "lifecycle_ops", "may_depend_on", "owner")
ACR_CHANNEL_NOTE = (
    "属规则分级 L1 CURRENT_BASELINE（rule-tier-registry，豁免通道 = ACR APPROVED 或 "
    "Deviation Permit）——建议走 manage_acr.py create/baseline-update 受控变更"
    "（advisory 指引，不阻断写入）"
)

_FACT_TYPE_DESCRIPTIONS = {
    "api_contract": "API 契约事实（接口路径/请求/响应/错误码）",
    "business_fields": "业务字段语义（字段含义/单位/枚举）",
    "business_rules": "业务规则（计算/校验/流转规则）",
    "frontend_technology": "前端技术事实（框架/构建/运行时）",
    "backend_technology": "后端技术事实（语言/中间件/存储）",
    "technology_selection": "技术选型决策（capability→technology 基线）",
    "component_identity": "组件身份登记（capability_id↔实现）",
    "visual_tokens": "视觉 Token（颜色/间距/字号事实源）",
    "architecture_baseline": "架构基线（目录架构/层边界/依赖方向）",
    "state_model": "状态机与状态所有权",
    "permission_model": "权限模型（权限码/授权语义）",
    "error_model": "错误模型（错误码↔UI 状态映射）",
}

ACR_GUIDANCE = "走 ACR（Architecture Change Request，PR-6）或由 owner lane 提交"


class BaselineError(ValueError):
    """Raised when validation/scaffolding cannot proceed (unparseable inputs)."""


def _load_yaml(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Load a YAML/JSON mapping; (None, None) when the file does not exist (opt-in)."""
    if not path.is_file():
        return None, None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        return None, f"cannot load {path}: {exc}"
    if data is None:
        return None, f"{path} is empty"
    if not isinstance(data, dict):
        return None, f"{path} root must be a mapping"
    return data, None


def _non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _string_list(value: Any) -> list[str] | None:
    """Return the list of trimmed non-empty strings, or None when malformed/empty."""
    if not isinstance(value, list) or not value:
        return None
    items: list[str] = []
    for item in value:
        if not _non_empty_str(item):
            return None
        items.append(item.strip())
    return items


# ---------------------------------------------------------------------------
# authority-map (F3)
# ---------------------------------------------------------------------------

def validate_authority_map(authority_map: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if authority_map.get("document_type") != "authority-map":
        errors.append("authority-map.document_type must be 'authority-map'")
    if authority_map.get("schema_version") != 1:
        errors.append("authority-map.schema_version must be 1")

    rows = authority_map.get("fact_types")
    if not isinstance(rows, list):
        errors.append("authority-map.fact_types must be a list")
        return errors

    seen: dict[str, int] = {}
    for position, row in enumerate(rows):
        where = f"authority-map.fact_types[{position}]"
        if not isinstance(row, dict):
            errors.append(f"{where} must be a mapping")
            continue
        fact_type = row.get("fact_type")
        if not isinstance(fact_type, str) or not fact_type.strip():
            errors.append(f"{where}.fact_type must be a non-empty string")
            continue
        seen[fact_type] = seen.get(fact_type, 0) + 1
        if not FACT_TYPE_RE.match(fact_type):
            errors.append(
                f"{where}: fact_type {fact_type!r} must be snake_case "
                f"(pattern {FACT_TYPE_RE.pattern})"
            )
        owner = row.get("owner_lane")
        if owner not in VALID_LANES:
            errors.append(
                f"{where} ({fact_type}): owner_lane must be one of {list(VALID_LANES)}, "
                f"got {owner!r} (scaffolded TODO markers fail closed until the architect fills them)"
            )
        if not _non_empty_str(row.get("source_pattern")):
            errors.append(f"{where} ({fact_type}): source_pattern must be non-empty")
    for fact_type, count in sorted(seen.items()):
        if count > 1:
            errors.append(f"authority-map: duplicate fact_type {fact_type!r} ({count} rows)")
    return errors


def _authority_owner(authority_map: dict[str, Any] | None, fact_type: str) -> str | None:
    """Return the declared owner lane for a fact_type (None when ungoverned/invalid)."""
    if not isinstance(authority_map, dict):
        return None
    for row in authority_map.get("fact_types", []) or []:
        if isinstance(row, dict) and row.get("fact_type") == fact_type:
            owner = row.get("owner_lane")
            return owner if owner in VALID_LANES else None
    return None


# ---------------------------------------------------------------------------
# stack-baseline (F4)
# ---------------------------------------------------------------------------

def validate_stack_baseline(
    stack_baseline: dict[str, Any],
    authority_map: dict[str, Any] | None,
) -> list[str]:
    errors: list[str] = []
    if stack_baseline.get("document_type") != "stack-baseline":
        errors.append("stack-baseline.document_type must be 'stack-baseline'")
    if stack_baseline.get("schema_version") != 1:
        errors.append("stack-baseline.schema_version must be 1")

    entries = stack_baseline.get("entries")
    if not isinstance(entries, list):
        errors.append("stack-baseline.entries must be a list")
        return errors

    seen: dict[str, int] = {}
    supersedes_edges: dict[str, str] = {}
    status_counts: dict[str, int] = {status: 0 for status in STACK_STATUSES}

    for position, entry in enumerate(entries):
        where = f"stack-baseline.entries[{position}]"
        if not isinstance(entry, dict):
            errors.append(f"{where} must be a mapping")
            continue
        capability_id = entry.get("capability_id")
        if not _non_empty_str(capability_id):
            errors.append(f"{where}.capability_id must be a non-empty string")
            capability_id = None
        else:
            seen[capability_id] = seen.get(capability_id, 0) + 1

        technology = entry.get("technology")
        if not _non_empty_str(technology):
            errors.append(f"{where}.technology must be a non-empty string")

        owner = entry.get("owner_lane")
        if owner not in VALID_LANES:
            errors.append(
                f"{where}: owner_lane must be one of {list(VALID_LANES)}, got {owner!r}"
            )

        status = entry.get("status")
        if status not in STACK_STATUSES:
            hint = "; REJECTED is an ACR-process state and must not appear on entries" if status == "REJECTED" else ""
            errors.append(
                f"{where}: status must be one of {list(STACK_STATUSES)}, got {status!r}{hint}"
            )
            status = None
        else:
            status_counts[status] += 1

        for field in ("version_constraint", "introduced_by", "supersedes"):
            if field in entry and not _non_empty_str(entry.get(field)):
                errors.append(f"{where}.{field} must be a non-empty string when present")

        supersedes = entry.get("supersedes")
        if _non_empty_str(supersedes) and _non_empty_str(technology):
            if supersedes == technology:
                errors.append(
                    f"{where}: supersedes {supersedes!r} equals its own technology "
                    "(self-supersede is an illegal transition)"
                )
            else:
                supersedes_edges[technology] = supersedes

        # Snapshot transition legality (PROPOSED/RETIRED boundaries + MIGRATING source).
        if status == "PROPOSED" and _non_empty_str(supersedes):
            errors.append(
                f"{where}: PROPOSED entry must not declare supersedes {supersedes!r} - "
                f"an unapproved replacement is an authority violation ({ACR_GUIDANCE})"
            )
        if status == "MIGRATING" and not _non_empty_str(supersedes):
            errors.append(
                f"{where}: MIGRATING entry must declare supersedes "
                "(a migration names the technology it moves away from)"
            )
        if status == "RETIRED" and _non_empty_str(supersedes):
            errors.append(
                f"{where}: RETIRED entry must not declare supersedes "
                "(RETIRED is terminal - the lineage lives on the successor entry)"
            )

        # Baseline-holding decisions must carry their failure conditions (PRD chapter 7).
        if status in BASELINE_HOLDING_STATUSES:
            for field in ("assumptions", "revisit_triggers"):
                if _string_list(entry.get(field)) is None:
                    errors.append(
                        f"{where} ({capability_id}): status {status} requires a non-empty "
                        f"{field} list of non-empty strings (decisions carry their failure conditions)"
                    )

    for capability_id, count in sorted(seen.items()):
        if count > 1:
            errors.append(
                f"stack-baseline: duplicate capability_id {capability_id!r} ({count} entries) - "
                "one capability locked to multiple technologies is the S3 baseline-drift blocker"
            )

    # Supersede chains must not cycle (A supersedes B while B supersedes A).
    reported_cycles: set[str] = set()
    for start in sorted(supersedes_edges):
        node: str | None = start
        visited: set[str] = set()
        while node is not None and node in supersedes_edges:
            if node in visited:
                cycle_key = node
                if cycle_key not in reported_cycles:
                    reported_cycles.add(cycle_key)
                    errors.append(
                        f"stack-baseline: supersede cycle detected through {node!r} "
                        "(edit-in-place lineage must stay acyclic)"
                    )
                break
            visited.add(node)
            node = supersedes_edges.get(node)

    # owner_lane consistency with the authority-map technology fact owners.
    declared_owners = {
        fact_type: _authority_owner(authority_map, fact_type)
        for fact_type in AUTHORITY_RELEVANT_FACT_TYPES
    }
    governed = {owner for owner in declared_owners.values() if owner is not None}
    if isinstance(authority_map, dict) and governed:
        for position, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            owner = entry.get("owner_lane")
            capability_id = entry.get("capability_id")
            if owner in VALID_LANES and owner not in governed:
                errors.append(
                    f"stack-baseline.entries[{position}] ({capability_id}): owner_lane {owner!r} "
                    f"is not an authority-declared technology owner "
                    f"({dict((k, v) for k, v in declared_owners.items() if v)}); {ACR_GUIDANCE}"
                )

    return errors


# ---------------------------------------------------------------------------
# value-side ACR closure (PR-6, scenario S8 counter-example)
# ---------------------------------------------------------------------------

def check_acr_linkage(
    stack_baseline: dict[str, Any],
    acr_ledger: dict[str, Any] | None,
) -> list[str]:
    """CHALLENGED/MIGRATING entries must trace an APPROVED-or-beyond ACR.

    Opt-in by ledger existence: with no acr-ledger.yaml adopted the caller
    passes None and this check stays silent (legacy consumers see zero change).
    Once adopted, an entry whose status disturbed the locked baseline must name
    its ``acr_id``, that ACR must exist, and it must have walked at least past
    APPROVED - anything else is reported as 未批准基线变更 (an unapproved
    baseline change; the S3 vendor scan already covers the source side, this
    covers the value side).
    """
    errors: list[str] = []
    if acr_ledger is None:
        return errors
    index: dict[str, dict[str, Any]] = {}
    if isinstance(acr_ledger, dict):
        for entry in acr_ledger.get("entries", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str):
                index[entry["acr_id"]] = entry

    entries = stack_baseline.get("entries", []) or []
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        if status not in ACR_LINKED_STATUSES:
            continue
        capability_id = entry.get("capability_id")
        where = f"stack-baseline.entries[{position}] ({capability_id})"
        acr_id = entry.get("acr_id")
        if not _non_empty_str(acr_id):
            errors.append(
                f"{where}: status {status} 表示基线已被扰动但缺少 acr_id——"
                f"未批准基线变更（blocker；{ACR_GUIDANCE}），须回退 status 或补走 "
                "ACR 全链（create→review→approve→baseline-update）"
            )
            continue
        record = index.get(str(acr_id))
        if record is None:
            errors.append(
                f"{where}: 引用的 {acr_id!r} 在 acr-ledger 中不存在"
                f"——未批准基线变更（fail-closed；{ACR_GUIDANCE}）"
            )
            continue
        acr_status = record.get("status")
        if acr_status not in APPROVED_PLUS_ACR_STATUSES:
            errors.append(
                f"{where}: 引用的 {acr_id!r} 尚未 APPROVED（当前 {acr_status!r}）"
                f"——未批准基线变更（blocker；{ACR_GUIDANCE}）"
            )
    return errors


# ---------------------------------------------------------------------------
# layer lifecycle (PR-7a, PRD chapter 8)
# ---------------------------------------------------------------------------

def _has_layer_lifecycle_data(document: dict[str, Any]) -> bool:
    """True when any layer row carries at least one lifecycle field."""
    if not isinstance(document, dict):
        return False
    layers = document.get("layers")
    if not isinstance(layers, list):
        return False
    return any(
        isinstance(layer, dict) and any(field in layer for field in LAYER_LIFECYCLE_FIELDS)
        for layer in layers
    )


def validate_layer_lifecycle(architecture_constraints: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Fail-closed legality checks + advisory ACR guidance for layer rows.

    Returns ``(errors, warnings)``. Only rows carrying at least one lifecycle
    field are inspected (legacy rows keep their exact previous meaning):

    - ``status`` must stay inside the Layer specialization vocabulary;
      PLANNED / DEPRECATED additionally emit an ADVISORY warning pointing at
      the ACR channel (L1 CURRENT_BASELINE vocabulary - guidance only, never a
      blocker: 前序经验 "过严卡死" 不得重演);
    - a PLANNED candidate must justify its existence: promotion_evidence or
      revisit_triggers present (schema pins the same clause via if/then);
    - promotion evidence rows: criterion inside the six-condition vocabulary,
      no duplicate criteria, met=true demands non-empty evidence_ref;
    - transition legality over the snapshot + ops history:
      * PROMOTE to ACTIVE requires >= MIN_PROMOTION_MET (=4) rows with met=true
        and non-empty evidence_ref (提升条件满足度，PRD 第 8 章 六选≥4，fail-closed);
      * RETIRED is reachable only through DEPRECATED - a history lacking any
        DEPRECATE op means someone tried ACTIVE -> RETIRED directly;
    - every op row carries op/at/reason; MERGE/DEMOTE/REMOVE also name their
      target (合并/降级/移除必须说清楚去向).
    """
    errors: list[str] = []
    warnings: list[str] = []
    layers = architecture_constraints.get("layers") if isinstance(architecture_constraints, dict) else None
    if not isinstance(layers, list):
        errors.append("architecture-constraints.layers must be a list")
        return errors, warnings

    def _row_met_with_evidence(row: Any) -> bool:
        return (
            isinstance(row, dict)
            and row.get("met") is True
            and _non_empty_str(row.get("evidence_ref"))
        )

    for position, layer in enumerate(layers):
        if not isinstance(layer, dict):
            continue
        if not any(field in layer for field in LAYER_LIFECYCLE_FIELDS):
            continue  # legacy row: zero checks (byte-for-byte previous meaning)
        name = layer.get("layer", f"<unnamed #{position}>")
        where = f"architecture-constraints.layers[{position}] ({name})"

        status = layer.get("status")
        status_declared = "status" in layer
        if status_declared and status not in LAYER_STATUSES:
            hint = ""
            if status == "CURRENT":
                hint = (
                    "; CURRENT is the architecture-object specialization word "
                    "(stack-baseline/entity-registry) - a LAYER uses ACTIVE here"
                )
            errors.append(
                f"{where}: status must be one of {list(LAYER_STATUSES)}, got {status!r}{hint}"
            )
            status = None

        # Advisory ACR-channel guidance for candidate / phasing-out layers.
        if status == "PLANNED":
            warnings.append(f"{where}: 候选层（PLANNED）——{ACR_CHANNEL_NOTE}")
        elif status == "DEPRECATED":
            warnings.append(
                f"{where}: 弃用层（DEPRECATED）新引用应停止；退役须经 DEPRECATE→RETIRED——"
                f"{ACR_CHANNEL_NOTE}"
            )

        # Promotion evidence ledger.
        evidence = layer.get("promotion_evidence")
        seen_criteria: set[str] = set()
        met_count = 0
        if "promotion_evidence" in layer:
            if not isinstance(evidence, list) or not evidence:
                errors.append(
                    f"{where}: promotion_evidence must be a non-empty list of "
                    "{criterion, met, evidence_ref} rows"
                )
            else:
                for row_position, row in enumerate(evidence):
                    row_where = f"{where}.promotion_evidence[{row_position}]"
                    if not isinstance(row, dict):
                        errors.append(f"{row_where} must be a mapping")
                        continue
                    criterion = row.get("criterion")
                    if criterion not in PROMOTION_CRITERIA:
                        errors.append(
                            f"{row_where}: criterion must be one of {list(PROMOTION_CRITERIA)}, "
                            f"got {criterion!r}"
                        )
                    elif criterion in seen_criteria:
                        errors.append(
                            f"{row_where}: duplicate promotion criterion {criterion!r} "
                            "(one row per condition)"
                        )
                    else:
                        seen_criteria.add(criterion)
                    met = row.get("met")
                    if not isinstance(met, bool):
                        errors.append(f"{row_where}.met must be a boolean")
                    elif met and not _non_empty_str(row.get("evidence_ref")):
                        errors.append(
                            f"{row_where}: met=true requires a non-empty evidence_ref "
                            "(无证据的达成声明按未达成处理)"
                        )
                    elif met:
                        met_count += 1

        # Lifecycle ops history.
        ops = layer.get("lifecycle_ops")
        has_deprecate_op = False
        has_promote_op = False
        if "lifecycle_ops" in layer:
            if not isinstance(ops, list):
                errors.append(f"{where}: lifecycle_ops must be a list of {{op, at, reason}} rows")
            else:
                for row_position, row in enumerate(ops):
                    row_where = f"{where}.lifecycle_ops[{row_position}]"
                    if not isinstance(row, dict):
                        errors.append(f"{row_where} must be a mapping")
                        continue
                    op = row.get("op")
                    if op not in LIFECYCLE_OPS:
                        errors.append(
                            f"{row_where}: op must be one of {list(LIFECYCLE_OPS)}, got {op!r}"
                        )
                        continue
                    if op == "DEPRECATE":
                        has_deprecate_op = True
                    if op == "PROMOTE":
                        has_promote_op = True
                    for field in ("at", "reason"):
                        if not _non_empty_str(row.get(field)):
                            errors.append(
                                f"{row_where} ({op}): {field} must be a non-empty string "
                                "(每条操作带时间戳 + 理由)"
                            )
                    if op in TARGET_REQUIRED_OPS and not _non_empty_str(row.get("target")):
                        errors.append(
                            f"{row_where} ({op}): target is required for MERGE/DEMOTE/REMOVE "
                            "(合并/降级/移除必须记录去向)"
                        )

        # Transition legality.
        # PLANNED candidates must say why they exist (mirror of schema if/then,
        # kept fail-closed independently of whether the consumer runs jsonschema).
        if status == "PLANNED":
            justified = (
                ("promotion_evidence" in layer and isinstance(evidence, list) and bool(evidence))
                or _string_list(layer.get("revisit_triggers")) is not None
            )
            if not justified:
                errors.append(
                    f"{where}: status=PLANNED requires promotion_evidence or revisit_triggers "
                    "(计划中的层须说明为什么——六条提升条件台账或未来重审触发器)"
                )
        # PROMOTE -> ACTIVE needs at least MIN_PROMOTION_MET evidenced conditions.
        if has_promote_op:
            if met_count < MIN_PROMOTION_MET:
                errors.append(
                    f"{where}: PROMOTE 到 ACTIVE 需至少 {MIN_PROMOTION_MET} 条 "
                    f"met=true 且带非空 evidence_ref 的提升证据（当前 {met_count}）"
                    f"——Layer Promotion Rule 六选 ≥{MIN_PROMOTION_MET}（PRD 第 8 章）；"
                    "先补 promotion_evidence 再升层"
                )
        # RETIRED is terminal-after-DEPRECATED: no ACTIVE -> RETIRED shortcut.
        if status == "RETIRED" and isinstance(ops, list) and not has_deprecate_op:
            errors.append(
                f"{where}: RETIRED 必须经过 DEPRECATE（ACTIVE 不可直接 RETIRED）"
                "——在 lifecycle_ops 中补 DEPRECATE 行或回退 status"
            )

    return errors, warnings


# ---------------------------------------------------------------------------
# authority proposal check (S4)
# ---------------------------------------------------------------------------

def _parse_proposal(raw: Any, actor_lane_arg: str | None) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    """Normalize the proposal document -> (items, actor_lane, errors)."""
    errors: list[str] = []
    actor_lane = actor_lane_arg
    items: Any = raw
    if isinstance(raw, dict):
        declared = raw.get("actor_lane")
        if actor_lane_arg is not None and declared is not None and declared != actor_lane_arg:
            errors.append(
                f"proposal actor_lane {declared!r} disagrees with --actor-lane {actor_lane_arg!r}"
            )
        if actor_lane is None:
            actor_lane = declared
        items = raw.get("changes")
    if not isinstance(items, list) or not items:
        errors.append("proposal must be a non-empty list of {fact_type, target, change} items "
                      "(or an object with actor_lane + changes)")
        return [], actor_lane, errors
    normalized: list[dict[str, Any]] = []
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"proposal[{position}] must be a mapping")
            continue
        if not _non_empty_str(item.get("fact_type")):
            errors.append(f"proposal[{position}].fact_type must be a non-empty string")
        if not _non_empty_str(item.get("target")):
            errors.append(f"proposal[{position}].target must be a non-empty string")
        if "change" in item and not _non_empty_str(item.get("change")):
            errors.append(f"proposal[{position}].change must be a non-empty string when present")
        normalized.append(item)
    return normalized, actor_lane, errors


def check_authority_proposal(
    proposal: Any,
    authority_map: dict[str, Any] | None,
    actor_lane_arg: str | None,
) -> list[str]:
    """S4 machine check: every proposal item's fact_type owner must match the actor lane."""
    items, actor_lane, errors = _parse_proposal(proposal, actor_lane_arg)
    if actor_lane is None:
        errors.append(
            "proposal declares no actor lane - pass --actor-lane or embed actor_lane in the document"
        )
        return errors
    if actor_lane not in VALID_LANES:
        errors.append(
            f"actor lane {actor_lane!r} must be one of {list(VALID_LANES)}"
        )
        return errors
    if not isinstance(authority_map, dict):
        errors.append(
            "authority-map.yaml 不存在（opt-in 未开启），无法执行越权判定（fail-closed）；"
            f"先 --scaffold 建立 {AUTHORITY_MAP_REL} 并登记 fact_type owner"
        )
        return errors
    for position, item in enumerate(items):
        fact_type = item.get("fact_type")
        if not _non_empty_str(fact_type):
            continue  # shape errors already reported
        target = item.get("target", "")
        owner = _authority_owner(authority_map, str(fact_type))
        if owner is None:
            errors.append(
                f"proposal[{position}] ({target}): authority-map 未登记 fact_type {fact_type!r} 的 "
                f"owner，无法判定越权（fail-closed）——先在 {AUTHORITY_MAP_REL} 登记该 fact_type 的归属"
            )
        elif owner != actor_lane:
            errors.append(
                f"proposal[{position}] ({target}): authority 越权——fact_type {fact_type!r} 由 "
                f"{owner} lane 所有，actor lane {actor_lane!r} 无权变更；{ACR_GUIDANCE}"
            )
    return errors


# ---------------------------------------------------------------------------
# validation entrypoint
# ---------------------------------------------------------------------------

def validate_architecture_baseline(
    project_root: Path | str,
    authority_map_path: Path | str | None = None,
    stack_baseline_path: Path | str | None = None,
    proposal_path: Path | str | None = None,
    actor_lane: str | None = None,
    acr_ledger_path: Path | str | None = None,
    architecture_constraints_path: Path | str | None = None,
) -> dict[str, Any]:
    """Validate the opt-in architecture baseline factsources. Read-only."""
    root = Path(project_root).resolve()
    am_path = Path(authority_map_path) if authority_map_path else root.joinpath(*PurePosixPath(AUTHORITY_MAP_REL).parts)
    sb_path = Path(stack_baseline_path) if stack_baseline_path else root.joinpath(*PurePosixPath(STACK_BASELINE_REL).parts)
    ledger_path = Path(acr_ledger_path) if acr_ledger_path else root.joinpath(*PurePosixPath(ACR_LEDGER_REL).parts)
    ac_path = (
        Path(architecture_constraints_path)
        if architecture_constraints_path
        else root.joinpath(*PurePosixPath(ARCHITECTURE_CONSTRAINTS_REL).parts)
    )

    errors: list[str] = []
    warnings: list[str] = []
    authority_map, am_error = _load_yaml(am_path)
    if am_error:
        errors.append(am_error)
    stack_baseline, sb_error = _load_yaml(sb_path)
    if sb_error:
        errors.append(sb_error)
    acr_ledger, ledger_error = _load_yaml(ledger_path)
    if ledger_error:
        errors.append(f"acr-ledger: {ledger_error}")
    # PR-7a layer lifecycle (opt-in twice over): the file must exist AND at
    # least one layer row must carry a lifecycle field - otherwise this whole
    # branch is invisible and the report stays byte-identical to pre-PR-7a.
    architecture_constraints, ac_error = _load_yaml(ac_path)
    if ac_error:
        errors.append(f"architecture-constraints: {ac_error}")
    layer_lifecycle_active = (
        isinstance(architecture_constraints, dict) and _has_layer_lifecycle_data(architecture_constraints)
    )
    if layer_lifecycle_active:
        lifecycle_errors, lifecycle_warnings = validate_layer_lifecycle(architecture_constraints)
        errors.extend(lifecycle_errors)
        warnings.extend(lifecycle_warnings)

    if authority_map is not None:
        errors.extend(validate_authority_map(authority_map))
    if stack_baseline is not None:
        errors.extend(validate_stack_baseline(stack_baseline, authority_map))
    # Value-side closure (PR-6): activates only when the ledger file exists.
    if stack_baseline is not None and acr_ledger is not None:
        errors.extend(check_acr_linkage(stack_baseline, acr_ledger))

    proposal: Any = None
    if proposal_path is not None:
        proposal_file = Path(proposal_path)
        try:
            proposal = json.loads(proposal_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError) as exc:
            errors.append(f"cannot load proposal {proposal_file}: {exc}")
        else:
            errors.extend(check_authority_proposal(proposal, authority_map, actor_lane))

    status_counts = {status: 0 for status in STACK_STATUSES}
    if isinstance(stack_baseline, dict):
        for entry in stack_baseline.get("entries", []) or []:
            if isinstance(entry, dict) and entry.get("status") in status_counts:
                status_counts[entry["status"]] += 1

    report: dict[str, Any] = {
        "project_root": str(root),
        "authority_map": str(am_path),
        "stack_baseline": str(sb_path),
        "checks": {
            "authority_map_present": authority_map is not None,
            "stack_baseline_present": stack_baseline is not None,
            "acr_ledger_present": acr_ledger is not None,
            "fact_type_count": len(authority_map.get("fact_types", []) or []) if isinstance(authority_map, dict) else 0,
            "entry_count": len(stack_baseline.get("entries", []) or []) if isinstance(stack_baseline, dict) else 0,
            "status_counts": status_counts,
            "proposal_checked": proposal_path is not None,
        },
        "ok": not errors,
        "errors": errors,
    }
    if layer_lifecycle_active:
        # Emitted ONLY when at least one layer row carries lifecycle data:
        # legacy documents keep the exact pre-PR-7a report bytes (PRD 12.3).
        layer_status_counts = {
            status: 0 for status in LAYER_STATUSES
        }
        layers = architecture_constraints.get("layers", []) or []
        for layer in layers:
            if isinstance(layer, dict) and layer.get("status") in layer_status_counts:
                layer_status_counts[layer["status"]] += 1
        report["checks"]["architecture_constraints"] = {
            "path": str(ac_path),
            "layer_count": len(layers) if isinstance(layers, list) else 0,
            "status_counts": layer_status_counts,
            "advisory_warning_count": len(warnings),
        }
        report["warnings"] = warnings
    return report


# ---------------------------------------------------------------------------
# scaffold (opt-in bootstrap; merge-preserving)
# ---------------------------------------------------------------------------

def _authority_map_skeleton() -> dict[str, Any]:
    return {
        "document_type": "authority-map",
        "schema_version": 1,
        "fact_types": [
            {
                "fact_type": fact_type,
                # owner_lane / source_pattern are the architect's decision fields:
                # TODO fails closed in validation until a human fills them.
                "owner_lane": "TODO",
                "source_pattern": "TODO",
                "description": description,
            }
            for fact_type, description in _FACT_TYPE_DESCRIPTIONS.items()
        ],
    }


def _stack_baseline_skeleton() -> dict[str, Any]:
    return {
        "document_type": "stack-baseline",
        "schema_version": 1,
        "entries": [
            {
                "capability_id": "TODO-capability-id",
                "technology": "TODO-technology",
                "owner_lane": "TODO",
                "status": "PROPOSED",
                "assumptions": ["TODO: 该选型成立依赖的前提（如 enterprise-virtualization-required）"],
                "revisit_triggers": ["TODO: 击穿前提、需要重审的事件（如 licensing-unacceptable）"],
            }
        ],
    }


def _scaffold_targets() -> dict[str, dict[str, Any]]:
    return {
        AUTHORITY_MAP_REL: _authority_map_skeleton(),
        STACK_BASELINE_REL: _stack_baseline_skeleton(),
    }


def _safe_scaffold_target(root: Path, relative: str) -> Path:
    """Resolve a scaffold target inside the frontend planned root, no escapes."""
    pure = PurePosixPath(relative.replace("\\", "/"))
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise BaselineError(f"不安全的 scaffold 路径：{relative}")
    if not relative.replace("\\", "/").startswith(SCAFFOLD_ALLOWED_ROOT + "/"):
        raise BaselineError(f"scaffold 目标必须在 {SCAFFOLD_ALLOWED_ROOT}/ 下：{relative}")
    target = root.joinpath(*pure.parts)
    resolved = target.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise BaselineError(f"scaffold 路径逃逸项目根：{relative}") from exc
    return resolved


def _atomic_write(target: Path, payload: bytes) -> None:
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


def scaffold_architecture_baseline(project_root: Path | str, *, confirm: bool) -> dict[str, Any]:
    """Create the opt-in skeleton files; existing files are NEVER overwritten."""
    root = Path(project_root).resolve()
    changes: list[dict[str, Any]] = []
    errors: list[str] = []
    for relative, document in sorted(_scaffold_targets().items()):
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        try:
            target = _safe_scaffold_target(root, relative)
        except BaselineError as exc:
            errors.append(str(exc))
            continue
        if target.exists():
            # Merge-preserving: scaffold never overwrites human content.
            changes.append({"path": relative, "status": "exists-preserved"})
            continue
        change: dict[str, Any] = {
            "path": relative,
            "status": "planned" if not confirm else "added",
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        if confirm:
            _atomic_write(target, payload)
        changes.append(change)
    return {
        "ok": not errors,
        "errors": errors,
        "scaffold": {"dry_run": not confirm, "changes": changes},
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--authority-map", type=Path, help=f"path override (default {AUTHORITY_MAP_REL} under the project root)")
    parser.add_argument("--stack-baseline", type=Path, help=f"path override (default {STACK_BASELINE_REL} under the project root)")
    parser.add_argument("--acr-ledger", type=Path, help=f"path override (default {ACR_LEDGER_REL} under the project root)")
    parser.add_argument("--architecture-constraints", type=Path, help=f"path override (default {ARCHITECTURE_CONSTRAINTS_REL} under the project root)")
    parser.add_argument("--proposal", type=Path, help="proposal JSON: [{fact_type, target, change}] or {actor_lane, changes}; enables the S4 authority check")
    parser.add_argument("--actor-lane", choices=list(VALID_LANES), help="lane submitting the proposal (required unless the proposal document declares actor_lane)")
    parser.add_argument("--scaffold", action="store_true", help="scaffold the opt-in skeleton files (dry-run; pair with --confirm to write)")
    parser.add_argument("--confirm", action="store_true", help="with --scaffold: actually write the skeletons")
    parser.add_argument("--check", action="store_true", help="explicit alias for the default validation mode (validation never writes)")
    args = parser.parse_args(argv)

    try:
        if args.scaffold:
            report = scaffold_architecture_baseline(args.project_root, confirm=args.confirm)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["ok"] else 1
        report = validate_architecture_baseline(
            args.project_root,
            authority_map_path=args.authority_map,
            stack_baseline_path=args.stack_baseline,
            proposal_path=args.proposal,
            actor_lane=args.actor_lane,
            acr_ledger_path=args.acr_ledger,
            architecture_constraints_path=args.architecture_constraints,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    except (BaselineError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
