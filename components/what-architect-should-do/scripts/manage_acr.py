#!/usr/bin/env python3
"""manage_acr.py - ACR 状态机 CLI（F8/F9，PR-6，能力域 D：演进通道）.

技术路线不是禁止变化，是禁止「没有治理过程的变化」。本工具承载 ACR
（Architecture Change Request）的七态流程推进与 Deviation Permit 的失效检测：

    PROPOSED -> REVIEWED -> APPROVED -> BASELINE_UPDATED -> SPEC_UPDATED
        -> IMPLEMENTATION_ALLOWED
    PROPOSED|REVIEWED -> REJECTED（终态）

Fail-closed 规则：
  - 跳步拒绝：PROPOSED 不能直接 approve；任何操作不得从非前置状态出发；
  - REJECTED 终态：进入后一切推进操作被拒；
  - lane 校验：approve / reject / baseline-update 要求显式 --lane 且必须等于
    权威 owner lane——按 authority-map 解析（stack-baseline ->
    technology_selection/frontend_technology；architecture-constraints ->
    architecture_baseline），无 authority-map 时默认 architect 但仍要求
    显式 --lane（禁止隐式授权）；
  - BASELINE_UPDATED 联动：只有这一步允许把 ACR 的 baseline_change 写进消费
    项目的 stack-baseline.yaml / architecture-constraints.yaml（merge-preserving，
    写前对每个字段做 old_value CAS 校验防并发漂移；候选文档先过 PR-2 校验器，
    不合法即整体放弃）。跳过此步手改基线文件 = 未批准基线变更（值侧由
    validate_architecture_baseline.py 在 CHALLENGED/MIGRATING 条目上核对
    acr_id -> APPROVED+ 闭环）；
  - reject 必须记录理由；ACR id 格式 ^ACR-[0-9]{3,}$ 且全局唯一。

Deviation Permit（受控技术债）：--check 对每张 ACTIVE permit 求值 expires_when：
  event:acr-implemented:<ID> / event:migration-complete:<ID> 机器解析对应事实；
  ISO 日期表达式与当天比较；其余显式条件无法机器判定 → 按未满足上报 warning
  （不臆测）。已到期（事件/日期已发生）且仍 ACTIVE → blocker 错误（过期未清）；
  `clear` 子命令记录清除人后置 CLEARED。closeout 消费 DEFERRED 至 PR-9
  （三方对账报告挂载点，PRD 第 9 章 closeout 消费对账报告归属 PR-9），不在
  此处硬造槽位。

Opt-in 契约（PRD 12.2/12.3）：不建 acr-ledger.yaml / deviation-permits.yaml 时
所有子命令引导先 --scaffold，校验零输出；删除文件即回滚。输出 JSON
{"ok": bool, "errors": [...], ...}；exit 0 = ok、1 = 失败。
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Reuse the PR-2 validator instead of re-deriving its semantics (single source
# of truth for baseline structure rules + authority ownership resolution).
from validate_architecture_baseline import (  # noqa: E402
    STACK_BASELINE_REL,
    _authority_owner,
    _load_yaml,
    validate_stack_baseline,
)

if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

PLANNED_ROOT = "outputs/frontend/10_planned"
ACR_LEDGER_REL = f"{PLANNED_ROOT}/acr-ledger.yaml"
DEVIATION_PERMITS_REL = f"{PLANNED_ROOT}/deviation-permits.yaml"
ARCHITECTURE_CONSTRAINTS_REL = f"{PLANNED_ROOT}/architecture-constraints.yaml"
AUTHORITY_MAP_REL = f"{PLANNED_ROOT}/authority-map.yaml"

LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")
DEFAULT_DECISION_LANE = "architect"
ACR_ID_RE = re.compile(r"^ACR-[0-9]{3,}$")
PERMIT_ID_RE = re.compile(r"^DEV-[0-9]{3,}$")

# 七态 ACR 流程态（统一治理状态机的 ACR 特化，PRD 1.3）。
ACR_STATUSES = (
    "PROPOSED", "REVIEWED", "APPROVED",
    "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED",
    "REJECTED",
)
APPROVED_PLUS = ("APPROVED", "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED")
BEYOND_STATUS_ORDER = {status: index for index, status in enumerate(
    ("PROPOSED", "REVIEWED", "APPROVED", "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED"),
)}

# 合法转移表：action -> {当前状态: 目标状态}。表外组合一律拒绝（跳步 fail-closed）。
TRANSITIONS: dict[str, dict[str, str]] = {
    "review": {"PROPOSED": "REVIEWED"},
    "approve": {"REVIEWED": "APPROVED"},
    "reject": {"PROPOSED": "REJECTED", "REVIEWED": "REJECTED"},
    "baseline-update": {"APPROVED": "BASELINE_UPDATED"},
    "spec-update": {"BASELINE_UPDATED": "SPEC_UPDATED"},
    "allow-implementation": {"SPEC_UPDATED": "IMPLEMENTATION_ALLOWED"},
}
DECISION_ACTIONS = ("approve", "reject")  # 需要 decided_by + owner-lane 授权
OWNER_GATED_ACTIONS = ("approve", "reject", "baseline-update")

NEXT_STEP_HINTS = {
    "create": "review",
    "review": "approve",
    "approve": "baseline-update",
    "baseline-update": "spec-update",
    "spec-update": "allow-implementation",
}

# 演进评估 15 项（GPT inventory §D）；APPROVED 起必须逐条非空。
IMPACT_ITEMS = (
    "trigger", "existing_assumption", "broken_assumption", "current_limitation",
    "proposed_capability", "owner_layer", "api", "data", "backend", "security",
    "performance", "migration", "compatibility", "test", "rollback",
)
# schema additionalProperties:false 已钉住词表；此处用于逐项非空校验的消息排序。
TARGET_TO_AUTHORITY_FACT_TYPES = {
    "stack-baseline": ("technology_selection", "frontend_technology"),
    "architecture-constraints": ("architecture_baseline",),
}


class AcrError(ValueError):
    """Raised when an operation cannot proceed (fail-closed)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _canonical(document: Any) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False,
    ).encode("utf-8") + b"\n"


def _load_document(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Load a JSON/YAML mapping; (None, None) when absent (opt-in)."""
    if not path.is_file():
        return None, None
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            return None, f"cannot parse {path}: invalid JSON and YAML"
    except (OSError, UnicodeError) as exc:
        return None, f"cannot load {path}: {exc}"
    if data is None:
        return None, f"{path} is empty"
    if not isinstance(data, dict):
        return None, f"{path} root must be a mapping"
    return data, None


def _safe_target(root: Path, relative: str) -> Path:
    """Resolve a managed path inside <root>/<PLANNED_ROOT>, no escapes."""
    pure = PurePosixPath(relative.replace("\\", "/"))
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise AcrError(f"不安全的受管路径：{relative}")
    if not relative.startswith(PLANNED_ROOT + "/"):
        raise AcrError(f"受管目标必须在 {PLANNED_ROOT}/ 下：{relative}")
    target = root.joinpath(*pure.parts).resolve(strict=False)
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise AcrError(f"受管路径逃逸项目根：{relative}") from exc
    return target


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


def _root_for(args: argparse.Namespace) -> Path:
    return Path(args.project_root).resolve()


def _ledger_path(args: argparse.Namespace, root: Path) -> Path:
    override = getattr(args, "ledger", None)
    path = Path(override) if override else root.joinpath(*PurePosixPath(ACR_LEDGER_REL).parts)
    return path.resolve(strict=False)


def _permits_path(args: argparse.Namespace, root: Path) -> Path:
    override = getattr(args, "permits", None)
    path = Path(override) if override else root.joinpath(*PurePosixPath(DEVIATION_PERMITS_REL).parts)
    return path.resolve(strict=False)


def _stack_baseline_path(args: argparse.Namespace, root: Path) -> Path:
    override = getattr(args, "stack_baseline", None)
    path = Path(override) if override else root.joinpath(*PurePosixPath(STACK_BASELINE_REL).parts)
    return path.resolve(strict=False)


def _require_ok_document(document: dict[str, Any] | None, error: str | None, what: str) -> dict[str, Any]:
    if error is not None:
        raise AcrError(f"{what}: {error}")
    if document is None:
        raise AcrError(f"{what} 不存在（opt-in 未开启）——先跑 --scaffold --confirm 建立")
    return document


def _read_opt_document(value: str | None, root: Path, option_name: str) -> dict[str, Any]:
    """Parse an optional structured CLI document (JSON/YAML inline file)."""
    if value is None:
        return {}
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    document, error = _load_document(path)
    if error or document is None:
        raise AcrError(f"{option_name}: {error or '文件不存在'}")
    return document


def _entry_index(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for entry in ledger.get("entries", []) or []:
        if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str):
            index[entry["acr_id"]] = entry
    return index


def _find_entry(entries: list[Any], acr_id: str) -> dict[str, Any]:
    for entry in entries:
        if isinstance(entry, dict) and entry.get("acr_id") == acr_id:
            return entry
    raise AcrError(f"找不到 ACR {acr_id!r}")


def _append_history(entry: dict[str, Any], action: str, actor: str) -> None:
    history = entry.setdefault("history", [])
    if isinstance(history, list):
        history.append({"action": action, "actor": actor, "at": _now_iso()})


# ---------------------------------------------------------------------------
# authority resolution (reuse PR-2's authority-map semantics)
# ---------------------------------------------------------------------------

def resolve_owner_lane(authority_map: dict[str, Any] | None, target: str | None) -> str:
    """Resolve the decision lane for a baseline change from the authority map.

    stack-baseline changes are technology_selection facts; architecture-
    constraints changes are architecture_baseline facts. Absent/unmapped ->
    DEFAULT_DECISION_LANE (architect), still requiring an explicit --lane.
    """
    for fact_type in TARGET_TO_AUTHORITY_FACT_TYPES.get(target or "", ("technology_selection",)):
        owner = _authority_owner(authority_map, fact_type)
        if owner is not None:
            return owner
    return DEFAULT_DECISION_LANE


def _load_authority_map(root: Path) -> dict[str, Any] | None:
    document, _error = _load_yaml(root.joinpath(*PurePosixPath(AUTHORITY_MAP_REL).parts))
    return document if isinstance(document, dict) else None


def ensure_authority_lane(root: Path, entry: dict[str, Any], action: str, actor_lane: str) -> str:
    """Owner-lane gate for approve/reject/baseline-update (显式 --lane 强制).

    Returns the resolved authoritative lane; raises when the actor does not
    hold it. The actor must always pass --lane explicitly: with an
    authority-map present the expected lane comes from the map's owner of the
    relevant fact_type; without one the default expectation is architect.
    """
    expected = resolve_owner_lane(_load_authority_map(root), _baseline_change_target(entry))
    if actor_lane != expected:
        raise AcrError(
            f"{action} 需要 {expected} lane（authority 解析结果；act 为 "
            f"{actor_lane!r}）——无权决策（fail-closed）；如需变更技术路线请由 "
            f"owner lane 执行或走 ACR 通道本身"
        )
    return expected


# ---------------------------------------------------------------------------
# scaffold (opt-in bootstrap; merge-preserving like PR-2)
# ---------------------------------------------------------------------------

def _scaffold_targets() -> dict[str, dict[str, Any]]:
    return {
        ACR_LEDGER_REL: {
            "document_type": "acr-ledger",
            "schema_version": 1,
            "entries": [],
        },
        DEVIATION_PERMITS_REL: {
            "document_type": "deviation-permits",
            "schema_version": 1,
            "permits": [],
        },
    }


def scaffold(root: Path, *, confirm: bool) -> dict[str, Any]:
    changes: list[dict[str, Any]] = []
    errors: list[str] = []
    for relative, skeleton in sorted(_scaffold_targets().items()):
        payload = _canonical(skeleton)
        try:
            target = _safe_target(root, relative)
        except AcrError as exc:
            errors.append(str(exc))
            continue
        if target.exists():
            # Merge-preserving: scaffold never overwrites human content.
            changes.append({"path": relative, "status": "exists-preserved"})
            continue
        changes.append({
            "path": relative,
            "status": "planned" if not confirm else "added",
            "sha256": hashlib.sha256(payload).hexdigest(),
        })
        if confirm:
            _atomic_write(target, payload)
    return {"ok": not errors, "errors": errors, "scaffold": {"dry_run": not confirm, "changes": changes}}


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------

def _build_trigger(args: argparse.Namespace, document: dict[str, Any]) -> dict[str, Any]:
    trigger: dict[str, Any] = {}
    if isinstance(document.get("trigger"), dict):
        trigger.update(document["trigger"])
    text = args.trigger_text
    if text is None and args.trigger_file:
        path = Path(args.trigger_file)
        if not path.is_absolute():
            path = args.project_root_resolved / path
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise AcrError(f"--trigger-file 无法读取: {exc}") from exc
    if text:
        trigger["description"] = text.strip()
    if args.source_ref:
        trigger["source_ref"] = args.source_ref.strip()
    description = str(trigger.get("description", "") or "").strip()
    if not description:
        raise AcrError("create 需要 --trigger-text / --trigger-file 或 document.trigger.description（触发需求描述必填）")
    return trigger


def cmd_create(args: argparse.Namespace) -> dict[str, Any]:
    root = args.project_root_resolved
    ledger_path = _ledger_path(args, root)
    ledger = _require_ok_document(*_load_document(ledger_path), "acr-ledger")
    entries = ledger.setdefault("entries", [])
    if not isinstance(entries, list):
        raise AcrError("acr-ledger.entries 必须是列表")

    document = _read_opt_document(args.document, root, "--document")
    title = (args.title or "").strip() or str(document.get("title", "") or "").strip()
    if not title:
        raise AcrError("create 需要 --title（一句话概括本次受控变化）")

    if args.acr_id:
        acr_id = args.acr_id.strip().upper()
    elif isinstance(document.get("acr_id"), str) and document["acr_id"].strip():
        acr_id = document["acr_id"].strip().upper()
    else:
        numbers = [
            int(match.group(1)) for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str)
            and (match := re.fullmatch(r"ACR-([0-9]{3,})", entry["acr_id"]))
        ]
        acr_id = f"ACR-{max(numbers, default=0) + 1:03d}"
    if not ACR_ID_RE.fullmatch(acr_id):
        raise AcrError(f"ACR id 非法: {acr_id!r}（要求 pattern {ACR_ID_RE.pattern}，至少三位数字）")
    if any(isinstance(e, dict) and e.get("acr_id") == acr_id for e in entries):
        raise AcrError(f"ACR id 重复: {acr_id!r}（同一 id 只能创建一次）")

    supersedes = (args.supersedes or "").strip() or str(document.get("supersedes", "") or "").strip()

    entry: dict[str, Any] = {
        "acr_id": acr_id,
        "title": title,
        "status": "PROPOSED",
        "submitted_by": args.lane,
        "submitted_at": _now_iso(),
        "trigger": _build_trigger(args, document),
    }
    impact = document.get("impact_assessment")
    if isinstance(impact, dict):
        unknown = sorted(key for key in impact if key not in IMPACT_ITEMS)
        if unknown:
            raise AcrError(f"impact_assessment 含未知评估项 {unknown}（固定 15 项词表: {list(IMPACT_ITEMS)}）")
        entry["impact_assessment"] = impact
    change = document.get("baseline_change")
    if isinstance(change, dict):
        _validate_baseline_change_shape(acr_id, change)
        entry["baseline_change"] = change
    plan = document.get("migration_plan")
    if isinstance(plan, list):
        entry["migration_plan"] = plan
    if supersedes:
        if not ACR_ID_RE.fullmatch(supersedes.upper()):
            raise AcrError(f"--supersedes 非法 ACR id: {supersedes!r}")
        entry["supersedes"] = supersedes.upper()
    deviations = document.get("deviations")
    if isinstance(deviations, list):
        bad = [str(item) for item in deviations if not PERMIT_ID_RE.fullmatch(str(item))]
        if bad:
            raise AcrError(f"deviations 引用非法 permit id: {bad}（pattern {PERMIT_ID_RE.pattern}）")
        entry["deviations"] = [str(item) for item in deviations]
    _append_history(entry, "created", args.lane)

    entries.append(entry)
    _atomic_write(ledger_path, _canonical(ledger))
    return {
        "ok": True,
        "errors": [],
        "acr_id": acr_id,
        "status": entry["status"],
        "next": NEXT_STEP_HINTS["create"],
        "note": "受理成功：任意 lane 可发起（challenge 入口）；推进需 review 后由权威 owner lane 决策。",
    }


def _validate_baseline_change_shape(acr_id: str, change: dict[str, Any]) -> None:
    target = change.get("target")
    if target not in TARGET_TO_AUTHORITY_FACT_TYPES:
        raise AcrError(
            f"baseline_change.target 必须是 {sorted(TARGET_TO_AUTHORITY_FACT_TYPES)}，got {target!r}"
        )
    updates = change.get("updates")
    if not isinstance(updates, dict) or not updates:
        raise AcrError(f"{acr_id}: baseline_change.updates 必须是非空对象 {{field: {{old_value, new_value}}}}")
    for field, patch in updates.items():
        if not isinstance(patch, dict) or "new_value" not in patch:
            raise AcrError(f"{acr_id}: updates[{field!r}] 缺 new_value")
    if target == "stack-baseline":
        capability = change.get("capability_id")
        if not (isinstance(capability, str) and capability.strip()):
            raise AcrError(f"{acr_id}: target=stack-baseline 需要 capability_id")
    elif target == "architecture-constraints":
        layer = change.get("layer")
        if not (isinstance(layer, str) and layer.strip()):
            raise AcrError(f"{acr_id}: target=architecture-constraints 需要 layer")


# ---------------------------------------------------------------------------
# state-machine advances (shared by review/approve/reject/baseline-update/...)
# ---------------------------------------------------------------------------

def _advance(args: argparse.Namespace, action: str) -> dict[str, Any]:
    root = args.project_root_resolved
    acr_id = str(args.acr).strip().upper()
    ledger_path = _ledger_path(args, root)
    ledger = _require_ok_document(*_load_document(ledger_path), "acr-ledger")
    entries = ledger.get("entries", [])
    entry = _find_entry(entries, acr_id)

    current = entry.get("status")
    if current == "REJECTED":
        raise AcrError(
            f"{acr_id} 已 REJECTED（终态不可再推进，理由见 rejection_reason）——"
            "重新发起请 create 新 ACR"
        )
    table = TRANSITIONS[action]
    expected_from = list(table)
    if current not in table:
        raise AcrError(
            f"{action} 只能从 {'/'.join(expected_from)} 出发，{acr_id} 当前为 "
            f"{current!r}——跳步拒绝（fail-closed；完整链 PROPOSED→REVIEWED→APPROVED→"
            "BASELINE_UPDATED→SPEC_UPDATED→IMPLEMENTATION_ALLOWED）"
        )

    reason: str | None = None
    if action in OWNER_GATED_ACTIONS:
        # approve / reject / baseline-update require the authoritative owner
        # lane (explicit --lane, resolved from the authority-map when adopted).
        ensure_authority_lane(root, entry, action, args.lane)
    if action in DECISION_ACTIONS:
        entry["decided_by"] = args.lane
        entry["decided_at"] = _now_iso()
    if action == "review":
        if not args.by or not args.by.strip():
            raise AcrError(f"{action} 需要 --by <评审 lane>（记入 reviewed_by）")
        if args.by.strip() not in LANES:
            raise AcrError(f"评审 lane 非法: {args.by!r}（{list(LANES)}）")
        entry["reviewed_by"] = args.by.strip()
        entry["reviewed_at"] = _now_iso()
    elif action == "approve":
        _ensure_complete_impact(entry)
    elif action == "reject":
        reason = (getattr(args, "reason", "") or "").strip()
        if not reason:
            raise AcrError("reject 必须 --reason 记录理由（REJECTED 无因不可审计）")
        entry["rejection_reason"] = reason
    elif action == "baseline-update":
        applied = apply_baseline_change(args, root, entry)
        entry["baseline_applied_at"] = _now_iso()
    elif action == "spec-update":
        # .trellis/spec 当前态重编译完成的记账戳（编译本身由 spec 流程执行）。
        actor = getattr(args, "by", None) or getattr(args, "lane", None) or ""
        if not str(actor).strip():
            raise AcrError(f"{action} 需要 --by <lane>（记录执行者）")
        entry["spec_updated_at"] = _now_iso()
    elif action == "allow-implementation":
        actor = getattr(args, "by", None) or getattr(args, "lane", None) or ""
        if not str(actor).strip():
            raise AcrError(f"{action} 需要 --by <lane>（记录放行者）")
        entry["implementation_allowed_at"] = _now_iso()

    destination = table[current]
    entry["status"] = destination
    _append_history(entry, action, getattr(args, "lane", None) or getattr(args, "by", None) or "")
    _atomic_write(ledger_path, _canonical(ledger))

    result: dict[str, Any] = {
        "ok": True,
        "errors": [],
        "acr_id": acr_id,
        "status": destination,
        "previous_status": current,
    }
    if action in NEXT_STEP_HINTS:
        result["next"] = NEXT_STEP_HINTS[action]
    if action == "reject":
        result["rejection_reason"] = reason
    if action == "baseline-update":
        result["baseline_applied"] = applied
    return result


def _ensure_complete_impact(entry: dict[str, Any]) -> None:
    """GPT inventory §D: a controlled change needs all 15 evaluation dimensions."""
    assessment = entry.get("impact_assessment") if isinstance(entry.get("impact_assessment"), dict) else {}
    missing = [
        item for item in IMPACT_ITEMS
        if not isinstance(assessment.get(item), str) or not assessment[item].strip()
    ]
    if missing:
        raise AcrError(
            f"{entry.get('acr_id')}: impact_assessment 缺失/为空的评估项: {missing}"
            "（演进评估 15 项逐条，APPROVED 前必须补全——killcriteria: 没有完整评估的变更不是受控变化）"
        )


# ---------------------------------------------------------------------------
# baseline-update application (CAS + candidate validation + merge-preserving)
# ---------------------------------------------------------------------------

def _baseline_change_target(entry: dict[str, Any]) -> str | None:
    change = entry.get("baseline_change")
    if isinstance(change, dict) and isinstance(change.get("target"), str):
        return str(change["target"])
    return None


def apply_baseline_change(args: argparse.Namespace, root: Path, entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Write the approved baseline_change into the consumer factsource.

    CAS semantics: every field whose current value equals ``old_value`` becomes
    ``new_value``; a field already equal to ``new_value`` counts as already
    applied (a crashed two-file write between the factsource and the ledger can
    be retried); any other value aborts the WHOLE apply without writing anything
    (concurrency-drift defense). The mutated candidate document is validated by
    the PR-2 validator BEFORE it touches disk - an illegal resulting baseline
    (e.g. MIGRATING without supersedes) aborts too.
    """
    change = entry.get("baseline_change")
    if not isinstance(change, dict):
        raise AcrError(f"{entry.get('acr_id')}: 缺少可执行的 baseline_change（create/approve 时未声明目标与 updates）")
    target = change.get("target")
    updates = change.get("updates")
    if not isinstance(updates, dict) or not updates:
        raise AcrError(f"{entry.get('acr_id')}: baseline_change.updates 为空，无可应用变更")

    target_rel = (
        STACK_BASELINE_REL if target == "stack-baseline"
        else f"{PLANNED_ROOT}/architecture-constraints.yaml"
    )
    target_path = (
        _stack_baseline_path(args, root) if target == "stack-baseline"
        else _safe_target(root, target_rel)
    )
    document = _require_ok_document(*_load_document(target_path), target)

    rows_key = "entries" if target == "stack-baseline" else "layers"
    rows = document.get(rows_key)
    if not isinstance(rows, list):
        raise AcrError(f"{target}.{rows_key} 必须是列表")

    identity_field = "capability_id" if target == "stack-baseline" else "layer"
    identity_value = str(change.get(identity_field, "") or "")
    row_position = None
    for position, row in enumerate(rows):
        if isinstance(row, dict) and row.get(identity_field) == identity_value:
            row_position = position
            break
    if row_position is None:
        raise AcrError(
            f"{target}.{rows_key}[] 中不存在 {identity_field}={identity_value!r} 的条目"
            f"（引用目标必须存在；缺失时 fail-closed）"
        )

    drift: list[str] = []
    staged_fields: dict[str, Any] = {}
    already: list[str] = []
    original_row = rows[row_position]
    for field in sorted(updates):
        patch = updates[field]
        if not isinstance(patch, dict):
            drift.append(f"{field}: patch 不是对象")
            continue
        old_value = patch.get("old_value")
        new_value = patch.get("new_value")
        current_value = original_row.get(field)
        if current_value == new_value:
            already.append(str(field))  # idempotent retry after a partial write
            continue
        if current_value != old_value:
            drift.append(
                f"{field}: 文件现值 {current_value!r} != ACR 声明 old_value {old_value!r}"
                "——并发漂移防护生效，整体放弃写入"
            )
            continue
        staged_fields[str(field)] = new_value
    if drift:
        raise AcrError(
            f"CAS 校验失败（{entry.get('acr_id')} baseline_change）:\n  - " + "\n  - ".join(drift)
        )
    if not staged_fields and len(already) == len(updates):
        return [{"field": field, "result": "already-applied"} for field in already]

    candidate = copy.deepcopy(document)
    candidate_row = candidate[rows_key][row_position]
    candidate_row.update(staged_fields)
    if target == "stack-baseline":
        # Governance traceability: a row disturbed through this channel always
        # names its authorizing ACR (validate_architecture_baseline's
        # check_acr_linkage consumes exactly this field).
        candidate_row["acr_id"] = str(entry.get("acr_id"))
        validation_errors = validate_stack_baseline(candidate, _load_authority_map(root))
        if validation_errors:
            raise AcrError(
                "应用后的基线文档未通过 validate_architecture_baseline 结构校验，已放弃写入:\n  - "
                + "\n  - ".join(validation_errors)
                + "\n（把 supersedes/status 等必要字段一并写进 baseline_change.updates 再执行 baseline-update）"
            )

    payload = _canonical(candidate)
    _atomic_write(target_path, payload)
    _append_history(entry, f"baseline-applied:{target}", getattr(args, "lane", None) or "")
    return [
        *[{"field": field, "result": "written"} for field in sorted(staged_fields)],
        *[{"field": field, "result": "already-applied"} for field in already],
    ]


# ---------------------------------------------------------------------------
# check (whole-ledger consistency + deviation-permit expiry)
# ---------------------------------------------------------------------------

_EVENT_RE = re.compile(r"^event:([A-Za-z0-9_-]+)(?::(.+))?$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")


def evaluate_permit_expiry(
    permit: dict[str, Any],
    acr_index: dict[str, dict[str, Any]],
    today: date | None = None,
) -> tuple[str, str]:
    """Classify a permit's expiry condition.

    Returns ``(state, detail)`` where state is one of:

    - ``expired``       : the machine-verifiable condition HAS occurred (the
                          debt window closed; an ACTIVE permit now = blocker);
    - ``open``          : verifiable but not yet reached;
    - ``unverifiable``  : an explicit human condition that cannot be machine-
                          judged (reported unsatisfied, never guessed).
    """
    raw = str(permit.get("expires_when", "") or "").strip()
    if not raw:
        return "unverifiable", "expires_when 缺失（schema 违约，另报结构错误）"

    event_match = _EVENT_RE.match(raw.lower())
    if event_match:
        kind = event_match.group(1).replace("_", "-")
        argument = (event_match.group(2) or "").strip().upper()
        if kind == "acr-implemented":
            target = acr_index.get(argument)
            if target is None:
                return "unverifiable", f"event:{kind}:{argument} 引用的 ACR 不存在"
            if target.get("status") == "IMPLEMENTATION_ALLOWED":
                return "expired", f"引用事件已完成：{argument} 已 IMPLEMENTATION_ALLOWED（替换路径已就绪，legacy 窗口应关闭）"
            return "open", f"引用事件未发生：{argument} 当前 {target.get('status')!r}"
        if kind in ("migration-complete", "migration-steps-complete"):
            target = acr_index.get(argument)
            if target is None:
                return "unverifiable", f"event:{kind}:{argument} 引用的 ACR 不存在"
            plan = target.get("migration_plan")
            steps = [step for step in plan if isinstance(step, (str, dict))] if isinstance(plan, list) else []
            if not steps:
                return "unverifiable", f"{argument} 缺 migration_plan 步骤，无法判定 migration-complete"
            incomplete = [
                (step.get("step") if isinstance(step, dict) else str(step))
                for step in steps
                if not (isinstance(step, dict) and step.get("done") is True)
            ]
            if incomplete:
                return "open", f"migration_plan 尚有未完成步骤: {incomplete}"
            return "expired", f"引用事件已完成：{argument} 的 migration_plan 全部 done=true（技术债窗口应关闭）"
        return "unverifiable", f"未知事件类型 event:{kind}（支持 acr-implemented / migration-complete）"

    date_match = _ISO_DATE_RE.match(raw)
    if date_match:
        year, month, day = (int(part) for part in date_match.groups())
        try:
            deadline = date(year, month, day)
        except ValueError:
            return "unverifiable", f"expires_when 日期非法: {raw!r}"
        current = today or _today()
        if current >= deadline:
            return "expired", f"日期条件已到（expires_when={deadline.isoformat()} <= today={current.isoformat()}）"
        return "open", f"日期条件未到（expires_when={deadline.isoformat()}）"

    return "unverifiable", f"显式人工条件，无法机器判定——按未满足处理: {raw!r}（人工裁决后用 clear 关闭）"


def cmd_check(args: argparse.Namespace) -> dict[str, Any]:
    root = args.project_root_resolved
    errors: list[str] = []
    warnings: list[str] = []

    ledger_path = _ledger_path(args, root)
    ledger, ledger_error = _load_document(ledger_path)
    permits_path = _permits_path(args, root)
    permits_doc, permits_error = _load_document(permits_path)
    stack_baseline = None
    stack_baseline_error = None
    arch_constraints = None
    if ledger is not None or permits_doc is not None:
        # Ledger/permit cross-checks need the consumer factsources; load lazily
        # so plain absence of BOTH files keeps the whole command silent-ish.
        stack_baseline, stack_baseline_error = _load_document(_stack_baseline_path(args, root))
        if ledger is not None and any(
            isinstance(entry, dict)
            and isinstance(entry.get("baseline_change"), dict)
            and entry["baseline_change"].get("target") == "architecture-constraints"
            for entry in (ledger.get("entries", []) or [])
        ):
            arch_constraints, _arch_error = _load_document(_safe_target(root, ARCHITECTURE_CONSTRAINTS_REL))

    report: dict[str, Any] = {
        "acr_ledger": str(ledger_path),
        "deviation_permits": str(permits_path),
        "checks": {
            "ledger_present": ledger is not None,
            "permits_present": permits_doc is not None,
        },
        "warnings": warnings,
        "errors": errors,
    }
    if ledger_error:
        errors.append(f"acr-ledger: {ledger_error}")
    if permits_error:
        errors.append(f"deviation-permits: {permits_error}")

    acr_index: dict[str, dict[str, Any]] = {}
    if isinstance(ledger, dict):
        acr_index = {
            entry["acr_id"]: entry
            for entry in (ledger.get("entries", []) or [])
            if isinstance(entry, dict) and isinstance(entry.get("acr_id"), str)
        }
        errors.extend(check_ledger_consistency(
            ledger, stack_baseline=stack_baseline, stack_baseline_error=stack_baseline_error,
            arch_constraints=arch_constraints,
            permits_present=permits_doc is not None,
        ))

    expired_active: list[str] = []
    cleared_recently: list[str] = []
    open_conditional: list[str] = []
    if isinstance(permits_doc, dict):
        seen_permits: dict[str, int] = {}
        for position, permit in enumerate(permits_doc.get("permits", []) or []):
            where = f"deviation-permits.permits[{position}]"
            if isinstance(permit.get("id"), str) and permit["id"].strip():
                where = f"{where} ({permit['id']})"  # operational errors name the permit
            if not isinstance(permit, dict):
                errors.append(f"{where} 必须是对象")
                continue
            permit_id = str(permit.get("id", ""))
            label = permit_id or where
            seen_permits[permit_id] = seen_permits.get(permit_id, 0) + 1
            if permit.get("type") != "deviation":
                errors.append(f"{where}: type 必须是 'deviation'（Permit 家族特化字段约束）")
            status = permit.get("status")
            if status not in ("ACTIVE", "CLEARED"):
                errors.append(f"{where}: status 必须是 ACTIVE|CLEARED，got {status!r}")
            if not str(permit.get("expires_when", "") or "").strip():
                errors.append(f"{where}: expires_when 必填（条件表达式或 event: 引用——无失效条件的偏离不受控）")
            if status == "CLEARED" and (
                not str(permit.get("cleared_by", "") or "").strip() or not str(permit.get("cleared_at", "") or "").strip()
            ):
                errors.append(f"{where}: CLEARED 必带 cleared_by/cleared_at（谁在何时清偿）")
            state, detail = evaluate_permit_expiry(permit, acr_index)
            if state == "expired":
                if status == "ACTIVE":
                    errors.append(
                        f"Deviation Permit {label} 过期未清（blocker）: {detail}"
                        "——用 manage_acr.py clear --permit 显式清偿或在 deviation-permits.yaml 置 CLEARED"
                    )
                    expired_active.append(label)
                else:
                    cleared_recently.append(label)
            elif state == "unverifiable":
                warnings.append(f"Deviation Permit {label} 条件未满足/不可机判: {detail}")
                open_conditional.append(label)
        for permit_id, count in sorted(seen_permits.items()):
            if count > 1:
                errors.append(f"deviation-permits: 重复 permit id {permit_id!r} ({count} 行)")

        # Cross-reference: ACR deviations[] lists must exist here.
        for acr_id, entry in sorted(acr_index.items()):
            for deviation in entry.get("deviations", []) or []:
                if deviation not in seen_permits:
                    errors.append(f"ACR {acr_id} 引用的 Deviation Permit {deviation!r} 不存在于 {DEVIATION_PERMITS_REL}")

    summary = {
        "expired_active_permits": expired_active,
        "cleared_after_expiry": cleared_recently,
        "unverifiable_conditions": open_conditional,
    }

    # Opt-in contract: no files at all -> silently ok (zero behaviour change).
    if ledger is None and permits_doc is None:
        report["ok"] = True
        report["summary"] = summary
        return report
    report["ok"] = not errors
    report["summary"] = summary
    return report


def check_ledger_consistency(
    ledger: dict[str, Any],
    *,
    stack_baseline: dict[str, Any] | None,
    stack_baseline_error: str | None,
    arch_constraints: dict[str, Any] | None = None,
    permits_present: bool = False,
) -> list[str]:
    """State-machine legality + reference closure over every ledger entry."""
    errors: list[str] = []
    entries = ledger.get("entries")
    if ledger.get("document_type") != "acr-ledger":
        errors.append("acr-ledger.document_type 必须是 'acr-ledger'")
    if ledger.get("schema_version") != 1:
        errors.append("acr-ledger.schema_version 必须是 1")
    if not isinstance(entries, list):
        errors.append("acr-ledger.entries 必须是列表")
        return errors

    stack_rows: dict[str, dict[str, Any]] = {}
    if isinstance(stack_baseline, dict):
        for row in stack_baseline.get("entries", []) or []:
            if isinstance(row, dict) and isinstance(row.get("capability_id"), str):
                stack_rows[row["capability_id"]] = row

    seen: dict[str, int] = {}
    chain_markers = (
        ("BASELINE_UPDATED", "baseline_applied_at"),
        ("SPEC_UPDATED", "spec_updated_at"),
        ("IMPLEMENTATION_ALLOWED", "implementation_allowed_at"),
    )
    for position, entry in enumerate(entries):
        where = f"acr-ledger.entries[{position}]"
        if not isinstance(entry, dict):
            errors.append(f"{where} 必须是对象")
            continue
        acr_id = entry.get("acr_id")
        if not isinstance(acr_id, str) or not ACR_ID_RE.fullmatch(acr_id):
            errors.append(f"{where}.acr_id 非法: {acr_id!r}（pattern {ACR_ID_RE.pattern}）")
            continue
        seen[acr_id] = seen.get(acr_id, 0) + 1
        label = f"ACR {acr_id}"

        status = entry.get("status")
        if status not in ACR_STATUSES:
            errors.append(f"{label}: status 非法 {status!r}（七态: {list(ACR_STATUSES)}）")
            continue

        rejection_reason = entry.get("rejection_reason")
        has_rejection_reason = bool(rejection_reason) and str(rejection_reason).strip()
        if status == "REJECTED" and not has_rejection_reason:
            errors.append(f"{label}: REJECTED 必须携带 rejection_reason（无因拒绝不可审计）")
        if status != "REJECTED" and has_rejection_reason:
            errors.append(f"{label}: 非 REJECTED 状态不得携带 rejection_reason")

        if status in APPROVED_PLUS:
            for required in ("reviewed_by", "decided_by", "reviewed_at", "decided_at"):
                if not str(entry.get(required, "") or "").strip():
                    errors.append(f"{label}: status={status} 必须携带 {required}（APPROVED 起强制）")
            assessment = entry.get("impact_assessment")
            assessment = assessment if isinstance(assessment, dict) else {}
            missing = [
                item for item in IMPACT_ITEMS
                if not isinstance(assessment.get(item), str) or not assessment[item].strip()
            ]
            if missing:
                errors.append(f"{label}: impact_assessment 缺失/为空评估项 {missing}（15 项逐条）")
        current_order = BEYOND_STATUS_ORDER.get(status, -1) if status != "REJECTED" else -1
        for stage, marker in chain_markers:
            stamped = bool(str(entry.get(marker, "") or "").strip())
            reached = current_order >= BEYOND_STATUS_ORDER[stage]
            if stamped and not reached:
                errors.append(
                    f"{label}: status={status} 不应携带 {marker}（状态落后于时间戳链——账本被手改或不一致）"
                )
            if reached and not stamped:
                errors.append(f"{label}: status={status} 必须携带 {marker}")
        if entry.get("status") == "REJECTED" and entry.get("implementation_allowed_at"):
            errors.append(f"{label}: REJECTED 终态不得携带 implementation_allowed_at")

        for relation in ("submitted_at", "reviewed_at", "decided_at"):
            value = entry.get(relation)
            if value is not None and not str(value).strip():
                errors.append(f"{label}: {relation} 存在但为空字符串")

        submitted_by = entry.get("submitted_by")
        if submitted_by not in LANES:
            errors.append(f"{label}: submitted_by 必须是 lane 枚举 {list(LANES)}，got {submitted_by!r}")

        supersedes = entry.get("supersedes")
        if supersedes is not None:
            known_ids = {row.get("acr_id") for row in entries if isinstance(row, dict)}
            if supersedes == acr_id:
                errors.append(f"{label}: supersedes 不能指向自己")
            elif supersedes not in known_ids:
                errors.append(f"{label}: supersedes 引用的 ACR {supersedes!r} 不存在")

        change = entry.get("baseline_change")
        if change is not None:
            if not isinstance(change, dict):
                errors.append(f"{label}: baseline_change 必须是对象")
            else:
                target = change.get("target")
                updates = change.get("updates")
                if target not in TARGET_TO_AUTHORITY_FACT_TYPES:
                    errors.append(f"{label}: baseline_change.target 非法 {target!r}")
                else:
                    if target == "stack-baseline":
                        capability = change.get("capability_id")
                        if not (isinstance(capability, str) and capability.strip()):
                            errors.append(f"{label}: target=stack-baseline 需要 capability_id")
                        elif isinstance(stack_baseline, dict) and capability not in stack_rows:
                            errors.append(
                                f"{label}: baseline_change.capability_id {capability!r} 不存在于 "
                                f"{STACK_BASELINE_REL}（引用闭合失败）"
                            )
                        elif stack_baseline is None and stack_baseline_error is None:
                            errors.append(
                                f"{label}: baseline_change 引用 {STACK_BASELINE_REL}，"
                                "但该文件不存在——先建立 stack-baseline 再受理引用它的 ACR"
                            )
                    elif target == "architecture-constraints":
                        layer = change.get("layer")
                        if not (isinstance(layer, str) and layer.strip()):
                            errors.append(f"{label}: target=architecture-constraints 需要 layer")
                        elif isinstance(arch_constraints, dict):
                            layers = {row.get("layer") for row in arch_constraints.get("layers", []) or [] if isinstance(row, dict)}
                            if layer not in layers:
                                errors.append(f"{label}: baseline_change.layer {layer!r} 不存在（layers[] 引用闭合失败）")
                if not isinstance(updates, dict) or not updates:
                    errors.append(f"{label}: baseline_change.updates 必须是非空对象")
                else:
                    for field, patch in updates.items():
                        if not isinstance(patch, dict) or "new_value" not in patch:
                            errors.append(f"{label}: updates[{field!r}] 缺 new_value")

        plan = entry.get("migration_plan")
        if plan is not None:
            if not isinstance(plan, list):
                errors.append(f"{label}: migration_plan 必须是数组（渐进迁移，禁止大爆炸）")
            else:
                for step_position, step in enumerate(plan):
                    ok_step = (
                        isinstance(step, str) and step.strip()
                    ) or (
                        isinstance(step, dict) and isinstance(step.get("step"), str) and step["step"].strip()
                    )
                    if not ok_step:
                        errors.append(f"{label}: migration_plan[{step_position}] 缺 step 内容")

        if permits_present:
            for deviation in entry.get("deviations", []) or []:
                pass  # existence handled against the permits index in cmd_check

    for acr_id, count in sorted(seen.items()):
        if count > 1:
            errors.append(f"acr-ledger: 重复 acr_id {acr_id!r} ({count} 条)")
    return errors


# ---------------------------------------------------------------------------
# clear (explicitly settle an ACTIVE deviation permit)
# ---------------------------------------------------------------------------

def cmd_clear(args: argparse.Namespace) -> dict[str, Any]:
    root = args.project_root_resolved
    permits_path = _permits_path(args, root)
    permits_doc = _require_ok_document(*_load_document(permits_path), "deviation-permits")
    permits = permits_doc.get("permits")
    if not isinstance(permits, list):
        raise AcrError("deviation-permits.permits 必须是列表")
    permit_id = str(args.permit).strip().upper()
    target = None
    for permit in permits:
        if isinstance(permit, dict) and permit.get("id") == permit_id:
            target = permit
            break
    if target is None:
        raise AcrError(f"找不到 Deviation Permit {permit_id!r}")
    if target.get("status") == "CLEARED":
        raise AcrError(
            f"{permit_id} 已 CLEARED（by {target.get('cleared_by')!r} at {target.get('cleared_at')!r}）——终态不得重复 clear"
        )
    if not args.by or not args.by.strip():
        raise AcrError("clear 需要 --by <清偿人/lane>（留痕）")
    target["status"] = "CLEARED"
    target["cleared_by"] = args.by.strip()
    target["cleared_at"] = _now_iso()
    _atomic_write(permits_path, _canonical(permits_doc))
    return {
        "ok": True,
        "errors": [],
        "permit": permit_id,
        "status": "CLEARED",
        "cleared_by": target["cleared_by"],
        "note": "技术债清偿记账完成；--check 不再将其计为 blocker。",
    }


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------

def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    root = args.project_root_resolved
    ledger_path = _ledger_path(args, root)
    ledger, ledger_error = _load_document(ledger_path)
    if ledger_error or ledger is None:
        result: dict[str, Any] = {
            "ok": ledger is not None,
            "errors": ([] if ledger is None else [f"acr-ledger: {ledger_error}"]),
            "entries": [],
        }
        if ledger is None:
            result["note"] = "acr-ledger 不存在（opt-in 未开启，行为静默）"
        return result
    rows = []
    statuses: dict[str, int] = {}
    for entry in ledger.get("entries", []) or []:
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status"))
        statuses[status] = statuses.get(status, 0) + 1
        rows.append({
            "acr_id": entry.get("acr_id"),
            "title": entry.get("title"),
            "status": status,
            "submitted_by": entry.get("submitted_by"),
            "supersedes": entry.get("supersedes"),
        })
    return {
        "ok": True,
        "errors": [],
        "entries": rows,
        "status_counts": statuses,
        "acrs": len(rows),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _add_common(parser: argparse.ArgumentParser, *, with_actor: bool = False, action: str = "") -> None:
    # SUPPRESS defaults everywhere: a subparser must never clobber an
    # explicit top-level --project-root (argparse resets shared dests to the
    # subparser default during its parse - project_root would silently fall
    # back to cwd and write into the WRONG tree).
    parser.add_argument("--project-root", type=Path, default=argparse.SUPPRESS)
    parser.add_argument("--ledger", default=argparse.SUPPRESS)
    parser.add_argument("--permits", default=argparse.SUPPRESS)
    parser.add_argument("--stack-baseline", default=argparse.SUPPRESS)
    if with_actor:
        parser.add_argument("--acr", required=True, help="ACR id（如 ACR-001）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # Global path overrides are accepted both BEFORE the subcommand (this
    # main parser) and after it (via _add_common); EVERY definition uses
    # SUPPRESS defaults so a subparser never resets a shared dest to its own
    # default - otherwise an explicit pre-subcommand value would be silently
    # discarded (the exact Namespace-clobber class fixed for --project-root).
    parser.add_argument("--project-root", type=Path, default=argparse.SUPPRESS,
                        help="消费项目根（默认当前工作目录）")
    parser.add_argument("--ledger", default=argparse.SUPPRESS)
    parser.add_argument("--permits", default=argparse.SUPPRESS)
    parser.add_argument("--stack-baseline", default=argparse.SUPPRESS)
    subparsers = parser.add_subparsers(dest="command", required=True)

    scaffold_parser = subparsers.add_parser("scaffold", help="建立 opt-in 空账本骨架（dry-run 默认；--confirm 落盘；永不覆盖既有文件）")
    scaffold_parser.add_argument("--project-root", type=Path, default=argparse.SUPPRESS)
    scaffold_parser.add_argument("--confirm", action="store_true")

    create_parser = subparsers.add_parser("create", help="受理新 ACR（任意 lane 可发起，入口=PROPOSED）")
    _add_common(create_parser)
    create_parser.add_argument("--title", default=None)
    create_parser.add_argument("--lane", required=True, choices=list(LANES), help="发起 lane（submitted_by）")
    create_parser.add_argument("--trigger-text", default=None, help="触发的需求描述（击穿假设的那句话）")
    create_parser.add_argument("--trigger-file", default=None, help="从文件读需求描述")
    create_parser.add_argument("--source-ref", default=None, help="来源引用（命中的 revisit_trigger 及位置）")
    create_parser.add_argument("--acr-id", default=None, help="显式 ACR id（缺省自动分配下一个序号）")
    create_parser.add_argument("--supersedes", default=None, help="被本 ACR 取代的旧 ACR id")
    create_parser.add_argument("--document", default=None, help="结构化补充 JSON/YAML 文件：impact_assessment/baseline_change/migration_plan/deviations/supersedes/title/acrid")

    advance_names = {
        "review": ("--by <评审 lane>（任意 lane 可做技术评审）",),
        "approve": ("--lane <owner lane>（默认按 authority-map 解析，map 缺席时须 architect）",),
        "reject": ("--lane <owner lane> --reason <理由>",),
        "baseline-update": ("--lane <owner lane>（唯一允许写基线文件的步骤）",),
        "spec-update": ("--by <lane>（spec 编译完成的记账戳）",),
        "allow-implementation": ("--by <lane>（放行实现的终点戳）",),
    }
    for action, (_help,) in advance_names.items():
        advance_parser = subparsers.add_parser(action, help=action)
        _add_common(advance_parser, with_actor=True)
        if action in ("review", "spec-update", "allow-implementation"):
            advance_parser.add_argument("--by", required=(action == "review"), default=None, help=_help.lstrip("-"))
        if action in DECISION_ACTIONS or action == "baseline-update":
            advance_parser.add_argument("--lane", required=True, choices=list(LANES))
        if action == "reject":
            advance_parser.add_argument("--reason", default=None)

    list_parser = subparsers.add_parser("list", help="列出全部 ACR 与状态计数")
    _add_common(list_parser)

    check_parser = subparsers.add_parser("check", help="全账本一致性 + Deviation Permit 过期检测（只读）")
    _add_common(check_parser)

    clear_parser = subparsers.add_parser("clear", help="清偿一张 Deviation Permit（ACTIVE -> CLEARED，留痕）")
    _add_common(clear_parser)
    clear_parser.add_argument("--permit", required=True)
    clear_parser.add_argument("--by", default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    args.project_root_resolved = Path(getattr(args, "project_root", Path.cwd())).resolve()
    try:
        if args.command == "scaffold":
            report = scaffold(args.project_root_resolved, confirm=args.confirm)
        elif args.command == "create":
            report = cmd_create(args)
        elif args.command == "check":
            report = cmd_check(args)
        elif args.command == "clear":
            report = cmd_clear(args)
        elif args.command == "list":
            report = cmd_list(args)
        else:
            report = _advance(args, args.command)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report.get("ok") else 1
    except (AcrError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
