#!/usr/bin/env python3
"""Six-gate governance pipeline - the unified pre-development entrypoint (PR-4).

Executes the six gates of PRD §1.6 in judgment-cost order, cheap first, and
terminates on the first DENY:

  1. MutationScope   - are the paths this run intends to write inside the
                       F6 report's Mutation Permit scope? (no report ->
                       NOT_APPLICABLE; no --changes -> NOT_APPLICABLE)
  2. Authority       - reuse of PR-2 validate_architecture_baseline's
                       proposal check: every change item's fact_type owner
                       lane vs the actor lane. (no authority proposal ->
                       NOT_APPLICABLE; proposal without an authority-map
                       DENIES fail-closed, same semantics as PR-2)
  3. ExistingTruth   - reads the F6 report's overall_verdict. SATISFIED +
                       effective arms the NO-OP short-circuit; CONFLICT /
                       UNCERTAIN / EVOLUTION_REQUIRED / not-yet-effective
                       SATISFIED DENY with guidance (verdict-preserving).
  4. Conflict        - cross-registry reference closure: every entity the
                       proposal references must exist in that dimension's
                       registry (entity-registry/<dim>.yaml, falling back to
                       the dimension's existing registry: component-registry /
                       api-requirement-registry / permission-registry).
                       Dimensions with no adopted registry are trimmed
                       (NOT_APPLICABLE per row); an adopted registry missing
                       the id DENIES.
  5. NewEntity       - the New Entity Gate (evaluate_new_entity.py, this PR)
                       over --proposal, PLUS the components-dimension
                       reference implementation wired in, not rewritten:
                       compile_frontend_component_gaps.find_unregistered_component_refs
                       (COMPONENT-GAP) runs as the components-dimension gate.
  6. ArchCompliance  - reuse of the PR-2/PR-3 stack-baseline capability scan
                       (scan_unauthorized_vendor_usage.scan_stack_baseline_findings,
                       None when no baseline -> NOT_APPLICABLE).

NO-OP short-circuit (PRD §1.6): gate 3 SATISFIED + effective AND gate 4 no
conflict -> development is allowed, document mutation stays denied, gates
5/6 are skipped (no write -> no new entity to adjudicate, no compliance
question). ``short_circuited: true`` marks it.

Opt-in master principle (PRD 12.3): a gate whose factsource does not exist
is NOT_APPLICABLE and never hard-fails. A project with none of the opt-in
files gets ``ok: true`` with every gate NOT_APPLICABLE and ``overall: null``
(an explicitly EMPTY judgment - no five-state claim is made, zero behaviour
change). Single gates can be probed independently via ``--gate <name>``
(short-circuit logic only applies to full runs).

Read-only: this pipeline never writes. Output JSON on stdout:
``{ok, overall, permit, gate_results[{gate, result, reasons[]}], short_circuited}``;
exit 0 = ok, 1 = any DENY or fail-closed error.

Location note (why this script lives in what-frontend-coding-should-do/scripts
and not pomaster/scripts): every gate's input factsource sits under this
component's output ownership (``outputs/frontend/10_planned/**``); the gate-5
reference implementation (compile_frontend_component_gaps) and the gate-6 scan
(scan_unauthorized_vendor_usage) are same-directory scripts imported
in-process; and cross-component imports already have precedent
(scripts/pomaster.py imports FRONTEND_SCRIPTS/BP_SCRIPTS in-process), so the
gate-2 import of the sibling architect validator follows an established
pattern - root orchestrator -> component scripts is a legal direction today.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Gate 2 reuses the PR-2 architect validator instead of rewriting its logic.
# Both components ship side by side in the package and its published mirrors,
# so the sibling-component path is stable at runtime.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "what-architect-should-do" / "scripts"))

from compile_frontend_component_gaps import find_unregistered_component_refs  # noqa: E402
from evaluate_new_entity import (  # noqa: E402
    DENIED_REUSE_VARIANT,
    UNCERTAIN_CONFIRM_REQUIRED,
    NewEntityError,
    audit_registered_entities,
    evaluate_proposal,
    gate_created_entity_ids,
)
from scan_unauthorized_vendor_usage import scan_stack_baseline_findings  # noqa: E402
from validate_architecture_baseline import (  # noqa: E402
    _load_yaml as _load_authority_yaml,
    check_authority_proposal,
    validate_authority_map,
)

# Force UTF-8 stdout/stderr on Windows so Chinese guidance survives piped
# runs (same pattern as evaluate_existing_truth.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

PLANNED_ROOT = "outputs/frontend/10_planned"
EXISTING_TRUTH_DIR = f"{PLANNED_ROOT}/existing-truth"
AUTHORITY_MAP_PATH = f"{PLANNED_ROOT}/authority-map.yaml"
ENTITY_REGISTRY_DIR = f"{PLANNED_ROOT}/entity-registry"
COMPONENT_REGISTRY_PATH = f"{PLANNED_ROOT}/component-registry.yaml"
PATTERN_REGISTRY_PATH = f"{PLANNED_ROOT}/pattern-registry.yaml"
API_REQUIREMENT_REGISTRY_PATH = f"{PLANNED_ROOT}/api-requirement-registry.yaml"
PERMISSION_REGISTRY_PATH = f"{PLANNED_ROOT}/permission-registry.yaml"
SCREEN_BLUEPRINTS_DIR = f"{PLANNED_ROOT}/screen-blueprints"

GATE_ORDER = (
    "mutation_scope",
    "authority",
    "existing_truth",
    "conflict",
    "new_entity",
    "arch_compliance",
)
GATE_LABELS = {
    "mutation_scope": "MutationScope",
    "authority": "Authority",
    "existing_truth": "ExistingTruth",
    "conflict": "Conflict",
    "new_entity": "NewEntity",
    "arch_compliance": "ArchCompliance",
}
PASS = "PASS"
DENY = "DENY"
NOT_APPLICABLE = "NOT_APPLICABLE"


class PipelineError(ValueError):
    """Raised when the pipeline cannot proceed (fail-closed)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _rel(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative.replace("\\", "/")).parts)


def _load_document(path: Path) -> Any:
    """Load a JSON/YAML document; JSON first (canonical), YAML fallback."""
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return yaml.safe_load(text)


def _load_optional(root: Path, relative: str) -> Any:
    path = _rel(root, relative)
    if not path.is_file():
        return None
    try:
        return _load_document(path)
    except (OSError, yaml.YAMLError, UnicodeError):
        return None


def _result(gate: str, outcome: str, reasons: list[str] | None = None,
            escalates_to: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"gate": gate, "result": outcome, "reasons": reasons or []}
    if escalates_to:
        row["escalates_to"] = escalates_to
    return row


# ---------------------------------------------------------------------------
# gate 1: MutationScope
# ---------------------------------------------------------------------------

def gate_mutation_scope(root: Path, task_id: str | None, changes: list[str]) -> dict[str, Any]:
    """Gate 1: are the paths this run intends to write inside the F6 permit scope?

    本道为管线内语义分类（outputs/ 前缀判定），文件级强制由写阻断 hook
    （frontend-write-gate.py）承担——绝对路径等写法归源码侧、由 hook 兜底。
    Defense posture matches gates 3/4: an unknown or missing permit type with
    outputs/** changes DENIES fail-closed (never silently authorized).
    """
    if not task_id:
        return _result(
            "mutation_scope", NOT_APPLICABLE,
            ["未指定 --task，无 F6 报告可对照（Mutation Permit 不适用）"],
        )
    report = _load_optional(root, f"{EXISTING_TRUTH_DIR}/{task_id}.yaml")
    if not isinstance(report, dict):
        return _result(
            "mutation_scope", NOT_APPLICABLE,
            [f"无 F6 报告（{EXISTING_TRUTH_DIR}/{task_id}.yaml 不存在，opt-in 未开启）——放行"],
        )
    if not changes:
        return _result(
            "mutation_scope", NOT_APPLICABLE,
            ["未提供 --changes，无改动对象可对照 Permit scope"],
        )
    permit = report.get("mutation_permit") if isinstance(report.get("mutation_permit"), dict) else {}
    permit_type = permit.get("type")
    allowed = [
        str(item) for item in (permit.get("scope") or {}).get("allowed", []) or []
        if isinstance(item, str)
    ]
    outputs_changes = [change for change in changes if change.replace("\\", "/").startswith("outputs/")]

    def _within(change: str) -> bool:
        normalized = change.replace("\\", "/")
        return any(
            normalized == entry or normalized.startswith(entry.rstrip("/") + "/")
            for entry in allowed
        )

    if permit.get("status") != "ACTIVE" and outputs_changes:
        return _result(
            "mutation_scope", DENY,
            [
                f"Mutation Permit 未生效（status={permit.get('status')!r}，pending ack）——"
                f"outputs/** 改动被拒: {outputs_changes}；先 evaluate_existing_truth.py "
                f"--task {task_id} --ack <judgment-id> --by <owner>"
            ],
            escalates_to="UNCERTAIN",
        )
    if permit_type == "NONE" and outputs_changes:
        return _result(
            "mutation_scope", DENY,
            [
                "NO-OP（Mutation Permit=NONE）：存量判定足够，文档改动被拒"
                f"（{outputs_changes}）；开发照常进行（SATISFIED 是一等公民成功结果）"
            ],
            escalates_to="SATISFIED",
        )
    if permit_type in ("LIMITED", "CORRECTION"):
        outside = [change for change in outputs_changes if not _within(change)]
        if outside:
            return _result(
                "mutation_scope", DENY,
                [
                    f"Mutation Permit={permit_type}：以下改动超出 scope.allowed: {outside}"
                    f"（allowed={allowed}）；只允许补/修正 Permit 列出的对象"
                ],
                escalates_to="CONFLICT",
            )
        return _result(
            "mutation_scope", PASS,
            [f"全部 outputs 改动都在 Permit scope.allowed 内（type={permit_type}）"],
        )
    if permit_type == "EVOLUTION" and outputs_changes:
        return _result(
            "mutation_scope", DENY,
            [
                "Mutation Permit=EVOLUTION：本次需求击穿存量架构假设，走 ACR（PR-6），"
                "未经 APPROVED 不得改治理文档"
            ],
            escalates_to="EVOLUTION_REQUIRED",
        )
    if outputs_changes:
        # Unknown or missing permit.type: fail-closed, never a silent PASS
        # (an ACTIVE report carrying a type outside NONE|LIMITED|CORRECTION|EVOLUTION
        # cannot authorize outputs writes - the four-value enum is pinned by
        # existing-truth-report.schema.json, so this arm guards hand-edited or
        # corrupted reports, matching the DENY posture of gates 3/4).
        return _result(
            "mutation_scope", DENY,
            [
                f"Mutation Permit.type 非法/缺失: {permit_type!r}"
                "（合法值 NONE|LIMITED|CORRECTION|EVOLUTION，由 F6 overall_verdict 推导）"
                "——outputs/** 改动被拒（fail-closed）；先重跑 evaluate_existing_truth.py "
                f"--task {task_id} --evaluate 修正报告"
            ],
            escalates_to="CONFLICT",
        )
    return _result(
        "mutation_scope", PASS,
        [
            "改动对象均在 Permit 允许范围"
            + ("（outputs 外的源码改动不受文档 Permit 约束）" if not outputs_changes else "")
        ],
    )


# ---------------------------------------------------------------------------
# gate 2: Authority (reuses PR-2 validate_architecture_baseline)
# ---------------------------------------------------------------------------

def gate_authority(root: Path, authority_proposal_path: Path | None, actor_lane: str | None) -> dict[str, Any]:
    if authority_proposal_path is None:
        return _result(
            "authority", NOT_APPLICABLE,
            ["未提供 --authority-proposal，无越权判定输入"],
        )
    proposal_file = authority_proposal_path
    if not proposal_file.is_absolute():
        proposal_file = root / proposal_file
    try:
        proposal = _load_document(proposal_file)
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        return _result(
            "authority", DENY, [f"无法解析 authority proposal: {exc}"],
            escalates_to="CONFLICT",
        )
    authority_map, _map_error = _load_authority_yaml(_rel(root, AUTHORITY_MAP_PATH))
    errors: list[str] = []
    if isinstance(authority_map, dict):
        errors.extend(validate_authority_map(authority_map))
    # The PR-2 check itself (S4): owner lane vs actor lane, fail-closed when
    # the map is absent or does not govern a referenced fact_type.
    errors.extend(check_authority_proposal(proposal, authority_map, actor_lane))
    if errors:
        return _result("authority", DENY, errors, escalates_to="CONFLICT")
    return _result("authority", PASS, ["authority 越权检查通过（PR-2 check_authority_proposal）"])


# ---------------------------------------------------------------------------
# gate 3: ExistingTruth (reads the F6 report, PR-3)
# ---------------------------------------------------------------------------

def gate_existing_truth(root: Path, task_id: str | None) -> tuple[dict[str, Any], dict[str, Any] | None, bool, bool]:
    """Returns (gate row, F6 report or None, noop_armed, gap_verdict)."""
    noop_armed = False
    gap_verdict = False
    if not task_id:
        return _result(
            "existing_truth", NOT_APPLICABLE,
            ["未指定 --task，无 F6 报告可读"],
        ), None, noop_armed, gap_verdict
    report = _load_optional(root, f"{EXISTING_TRUTH_DIR}/{task_id}.yaml")
    if not isinstance(report, dict):
        return _result(
            "existing_truth", NOT_APPLICABLE,
            [f"无 F6 报告（{EXISTING_TRUTH_DIR}/{task_id}.yaml 不存在，opt-in 未开启）"],
        ), None, noop_armed, gap_verdict
    verdict = report.get("overall_verdict")
    effective = report.get("effective")
    if verdict == "SATISFIED" and effective is True:
        return _result(
            "existing_truth", PASS,
            [
                "F6 overall_verdict=SATISFIED 且 effective——NO-OP 候选："
                "存量判定足够，放行开发、文档改动 DENIED（Permit=NONE）"
            ],
        ), report, True, gap_verdict
    if verdict == "SATISFIED":
        return _result(
            "existing_truth", DENY,
            [
                "F6 SATISFIED 但报告未生效（存在 pending ack）——不得据此放行；"
                f"先 evaluate_existing_truth.py --task {task_id} --ack <judgment-id> --by <owner>"
            ],
            escalates_to="UNCERTAIN",
        ), report, noop_armed, gap_verdict
    if verdict == "GAP":
        return _result(
            "existing_truth", PASS,
            ["F6 overall_verdict=GAP——LIMITED 治理允许（只补 Permit scope.allowed 对象），继续后续 Gate"],
        ), report, noop_armed, True
    guidance = {
        "CONFLICT": "存量事实冲突/疑似错误抽象——修正性治理（Permit=CORRECTION）后再走 pipeline",
        "UNCERTAIN": "判定未闭合（TODO_CONFIRM，禁止猜）——补 evidence/ack 后重判",
        "EVOLUTION_REQUIRED": "需求击穿存量架构假设——走 ACR（PR-6），APPROVED 前不得开发",
    }.get(str(verdict), "未知判定，fail-closed")
    return _result(
        "existing_truth", DENY,
        [f"F6 overall_verdict={verdict!r}——{guidance}"],
        escalates_to=str(verdict) if verdict in ("CONFLICT", "UNCERTAIN", "EVOLUTION_REQUIRED") else "CONFLICT",
    ), report, noop_armed, gap_verdict


# ---------------------------------------------------------------------------
# gate 4: Conflict (cross-registry reference closure)
# ---------------------------------------------------------------------------

_DIMENSION_REGISTRIES: dict[str, list[str]] = {
    "components": [COMPONENT_REGISTRY_PATH, PATTERN_REGISTRY_PATH],
    "apis": [f"{ENTITY_REGISTRY_DIR}/apis.yaml", API_REQUIREMENT_REGISTRY_PATH],
    "domains": [f"{ENTITY_REGISTRY_DIR}/domains.yaml"],
    "features": [f"{ENTITY_REGISTRY_DIR}/features.yaml"],
    "stores": [f"{ENTITY_REGISTRY_DIR}/stores.yaml"],
    "permissions": [f"{ENTITY_REGISTRY_DIR}/permissions.yaml", PERMISSION_REGISTRY_PATH],
}
_LIST_FIELDS = ("entities", "components", "patterns", "requirements", "capabilities")
_ID_FIELDS = ("id", "capability_id", "capability")


def _registry_ids(root: Path, relative: str) -> set[str] | None:
    """Ids registered in one registry file; None when the file is absent."""
    path = _rel(root, relative)
    if not path.is_file():
        return None
    try:
        document = _load_document(path)
    except (OSError, yaml.YAMLError, UnicodeError):
        return set()  # present but unparseable: nothing resolves (fail-closed row)
    ids: set[str] = set()
    if isinstance(document, dict):
        for field in _LIST_FIELDS:
            rows = document.get(field)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for id_field in _ID_FIELDS:
                    if isinstance(row.get(id_field), str):
                        ids.add(row[id_field])
    return ids


def gate_conflict(root: Path, proposal_document: Any, proposal_error: str | None) -> dict[str, Any]:
    if proposal_error is not None:
        return _result("conflict", DENY, [proposal_error], escalates_to="CONFLICT")
    references = (
        proposal_document.get("references")
        if isinstance(proposal_document, dict) and isinstance(proposal_document.get("references"), list)
        else []
    )
    if not references:
        return _result(
            "conflict", NOT_APPLICABLE,
            ["提案无 references（跨 registry 引用闭合不适用）"],
        )
    reasons: list[str] = []
    denied = False
    for position, reference in enumerate(references):
        if not isinstance(reference, dict):
            reasons.append(f"references[{position}] 必须是 {dimension: id} 对象")
            denied = True
            continue
        dimension = reference.get("dimension")
        ref_id = reference.get("id")
        if dimension not in _DIMENSION_REGISTRIES or not isinstance(ref_id, str) or not ref_id:
            reasons.append(
                f"references[{position}] 非法（dimension/id 必填，dimension ∈ "
                f"{sorted(_DIMENSION_REGISTRIES)}）: {reference!r}"
            )
            denied = True
            continue
        adopted = {
            relative: ids for relative in _DIMENSION_REGISTRIES[str(dimension)]
            if (ids := _registry_ids(root, relative)) is not None
        }
        if not adopted:
            reasons.append(
                f"references[{position}]（{dimension}:{ref_id}）: 该维度无已采纳 registry——"
                "按可用 registry 裁剪，跳过（建立 entity-registry 后此项转为 fail-closed）"
            )
            continue
        if not any(ref_id in ids for ids in adopted.values()):
            reasons.append(
                f"references[{position}] 引用未注册实体 {dimension}:{ref_id}"
                f"（已查 {sorted(adopted)}）——先登记该实体或修正引用（未注册即 fail）"
            )
            denied = True
    if denied:
        return _result("conflict", DENY, reasons, escalates_to="CONFLICT")
    return _result("conflict", PASS, reasons or ["全部跨 registry 引用闭合"])


# ---------------------------------------------------------------------------
# gate 5: NewEntity (+ COMPONENT-GAP reference implementation wiring)
# ---------------------------------------------------------------------------

def gate_new_entity(root: Path, proposal_path: Path | None, proposal_document: Any,
                    proposal_error: str | None) -> dict[str, Any]:
    reasons: list[str] = []
    denied = False
    judged = False

    # components dimension reference implementation: reuse, do not rewrite.
    blocking = find_unregistered_component_refs(root)
    if blocking:
        reasons.extend(blocking)
        denied = True
        judged = True
    elif _rel(root, SCREEN_BLUEPRINTS_DIR).is_dir():
        reasons.append("COMPONENT-GAP（components 维度参考实现）: 无未登记组件引用")
        judged = True

    # P3-2: rows registered through the gate keep proving their ten-question
    # evidence (a deleted evidence file un-proves the NEW entity).
    audit = audit_registered_entities(root)
    if audit:
        reasons.extend(audit)
        denied = True
        judged = True
    elif gate_created_entity_ids(root):
        reasons.append("已登记 new_entity_gate 实体的十问证据重放通过")
        judged = True

    if proposal_path is not None:
        judged = True
        if proposal_error is not None:
            reasons.append(proposal_error)
            denied = True
        else:
            try:
                outcome = evaluate_proposal(root, proposal_path)
            except NewEntityError as exc:
                reasons.append(f"New Entity Gate fail-closed: {exc}")
                denied = True
            else:
                reasons.append(
                    f"New Entity Gate: decision={outcome.get('decision')}"
                    + (f"（{outcome.get('guidance')}）" if outcome.get("guidance") else "")
                )
                if not outcome.get("ok") or outcome.get("decision") == DENIED_REUSE_VARIANT:
                    reasons.extend(str(item) for item in outcome.get("reasons", []))
                    denied = True
                elif outcome.get("decision") == UNCERTAIN_CONFIRM_REQUIRED:
                    reasons.extend(str(item) for item in outcome.get("reasons", []))
                    reasons.append("UNCERTAIN 阻断（TODO_CONFIRM，禁止猜）——人工确认后重跑")
                    denied = True
    if not judged:
        return _result(
            "new_entity", NOT_APPLICABLE,
            ["无新实体提案且无 Screen Blueprint（components 维度）——第 5 道不适用"],
        )
    if denied:
        return _result("new_entity", DENY, reasons, escalates_to="CONFLICT")
    return _result("new_entity", PASS, reasons)


# ---------------------------------------------------------------------------
# gate 6: ArchCompliance (stack-baseline capability ownership, PR-2 upgrade)
# ---------------------------------------------------------------------------

def gate_arch_compliance(root: Path) -> dict[str, Any]:
    findings = scan_stack_baseline_findings(root)
    if findings is None:
        return _result(
            "arch_compliance", NOT_APPLICABLE,
            ["无 stack-baseline（opt-in 未开启）——L1 技术栈基线检查不适用"],
        )
    if findings:
        return _result(
            "arch_compliance", DENY,
            [str(finding.get("reason") or finding) for finding in findings],
            escalates_to="CONFLICT",
        )
    return _result("arch_compliance", PASS, ["stack-baseline capability 归属检查通过（S3）"])


# ---------------------------------------------------------------------------
# pipeline driver
# ---------------------------------------------------------------------------

def _load_changes(root: Path, changes_file: Path | None, change_args: list[str]) -> list[str]:
    changes = [change for change in change_args if change.strip()]
    if changes_file is not None:
        path = changes_file if changes_file.is_absolute() else root / changes_file
        document = _load_document(path)
        if not isinstance(document, list):
            raise PipelineError(f"--changes 文件必须是路径列表: {path}")
        for item in document:
            if not isinstance(item, str) or not item.strip():
                raise PipelineError(f"--changes 列表项必须是非空字符串: {item!r}")
            changes.append(item)
    return changes


def run_pipeline(
    root: Path,
    task_id: str | None,
    changes: list[str],
    authority_proposal: Path | None,
    actor_lane: str | None,
    proposal_path: Path | None,
    only_gate: str | None,
) -> dict[str, Any]:
    root = root.resolve()
    if only_gate is not None and only_gate not in GATE_ORDER:
        raise PipelineError(
            f"未知 gate {only_gate!r}（合法值: {list(GATE_ORDER)}）"
        )

    # The new-entity proposal is loaded once and shared by gates 4/5; a
    # parse failure DENIES both fail-closed (never silently skipped).
    proposal_document: Any = None
    proposal_error: str | None = None
    if proposal_path is not None:
        resolved = proposal_path if proposal_path.is_absolute() else root / proposal_path
        try:
            proposal_document = _load_document(resolved)
        except (OSError, yaml.YAMLError, UnicodeError) as exc:
            proposal_error = f"无法解析新实体提案 {resolved}: {exc}"
        else:
            proposal_path = resolved
    elif only_gate == "conflict":
        return _error_payload("--gate conflict 需要 --proposal")

    gate_results: list[dict[str, Any]] = []
    short_circuited = False
    f6_report: dict[str, Any] | None = None
    noop_armed = False
    verdict_gap = False

    for gate in GATE_ORDER:
        if only_gate is not None and gate != only_gate:
            continue
        if short_circuited:
            break
        if gate == "mutation_scope":
            row = gate_mutation_scope(root, task_id, changes)
        elif gate == "authority":
            row = gate_authority(root, authority_proposal, actor_lane)
        elif gate == "existing_truth":
            row, f6_report, noop_armed, verdict_gap = gate_existing_truth(root, task_id)
        elif gate == "conflict":
            row = gate_conflict(root, proposal_document, proposal_error)
            if only_gate is None and noop_armed and row["result"] in (PASS, NOT_APPLICABLE):
                # PRD §1.6 NO-OP short-circuit: skip gates 5/6.
                short_circuited = True
        elif gate == "new_entity":
            row = gate_new_entity(root, proposal_path, proposal_document, proposal_error)
        else:
            row = gate_arch_compliance(root)
        gate_results.append(row)
        if row["result"] == DENY:
            break

    denied_rows = [row for row in gate_results if row["result"] == DENY]
    if denied_rows:
        overall: str | None = denied_rows[0].get("escalates_to", "CONFLICT")
    elif short_circuited:
        overall = "SATISFIED"
    elif verdict_gap:
        overall = "GAP"
    else:
        overall = None  # empty judgment: nothing five-state is claimed

    return {
        "ok": not denied_rows,
        "overall": overall,
        "short_circuited": short_circuited,
        "task_id": task_id,
        "permit": (
            f6_report.get("mutation_permit")
            if isinstance(f6_report, dict) and isinstance(f6_report.get("mutation_permit"), dict)
            else None
        ),
        "gate_results": gate_results,
    }


def _error_payload(message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "overall": "CONFLICT",
        "short_circuited": False,
        "task_id": None,
        "permit": None,
        "gate_results": [],
        "error": message,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task", default=None, help="task id（F6 报告/Mutation Permit 查找键）")
    parser.add_argument("--changes", type=Path, default=None, help="改动对象清单文件（JSON/YAML 路径列表，第 1 道输入）")
    parser.add_argument("--change", action="append", default=None, help="单个改动路径（可重复，与 --changes 叠加）")
    parser.add_argument("--authority-proposal", type=Path, default=None,
                        help="authority 越权判定输入（[{fact_type, target, change}] 或 {actor_lane, changes}，第 2 道输入）")
    parser.add_argument("--actor-lane", default=None,
                        choices=["frontend", "backend", "bp", "architect", "designer", "documenter"],
                        help="提交提案的 lane（--authority-proposal 未内嵌 actor_lane 时必填）")
    parser.add_argument("--proposal", type=Path, default=None,
                        help="新实体提案文件（dimension/id/name/summary + ten_question_record，第 4/5 道输入）")
    parser.add_argument("--gate", default=None, choices=list(GATE_ORDER),
                        help="只跑单道 Gate（短路逻辑仅全链生效）")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        changes = _load_changes(root, args.changes, args.change or [])
        result = run_pipeline(
            root,
            task_id=args.task,
            changes=changes,
            authority_proposal=args.authority_proposal,
            actor_lane=args.actor_lane,
            proposal_path=args.proposal,
            only_gate=args.gate,
        )
    except (PipelineError, OSError, ValueError, yaml.YAMLError) as exc:
        payload = _error_payload(str(exc))
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
