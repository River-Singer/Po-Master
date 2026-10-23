#!/usr/bin/env python3
"""Evaluate the existing truth against this task's requirement (F6/F7, PR-3).

Existing Truth Gate (PRD chapter 5, pipeline slot 3): BEFORE any document
write or development authorization, judge whether the existing governance
facts (存量 outputs + spec) still hold and suffice for THIS task. SATISFIED is
a first-class success result (NO-OP): development is allowed, document
mutation is denied (Mutation Permit=NONE), and the persisted report IS the
durable receipt - across sessions one can tell "judged and sufficient" from
"never judged".

Artifacts (opt-in by file presence; every input source is silently skipped
when absent - no source adopted => an honest empty/UNCERTAIN report, never
fabricated judgments):

  outputs/frontend/10_planned/existing-truth/<task-id>.yaml
      the F6 judgment report (also the NO-OP receipt + the F7 Mutation Permit
      projection - the permit is NEVER an independent file, PRD §1.4).

Machine-checkable questions run as deterministic checks (source=machine):

  - page-readiness-registry (when adopted): per scoped page, the five-state
    mapping pinned by decision-vocabulary.yaml §mapping.page_readiness -
    any dim false => GAP; else any dim null => UNCERTAIN; all true + page
    READY/CONDITIONAL => SATISFIED; all true but page still DRAFT => GAP.
  - frontend-gap-checklist (when adopted): any not_filled item in scope =>
    GAP (the permit's LIMITED scope lists exactly these objects).
  - stack-baseline (when adopted): deterministic revisit_triggers matching
    against the requirement text (normalized full-phrase substring, or a
    non-stopword trigger keyword) => machine EVOLUTION_REQUIRED *candidate*
    (scenario S8 - a hit assumption is NOT a conflict and NOT a plain gap;
    the note routes to the ACR). Triggers that cannot be machine-matched
    leave an ai judgment slot: source=ai, UNCERTAIN, todo_confirm - the AI
    must not invent semantics.
  - architecture-constraints (PR-6, per-layer opt-in): layers that declare
    assumptions/revisit_triggers participate through the SAME deterministic
    matcher (never a copied rule) with identical EVOLUTION_REQUIRED / ai-slot
    semantics; layers without those fields - and reports of projects whose
    constraints file carries none - are untouched (zero behaviour change).

Anti-fabrication (scenario S6): every judgment carries non-empty evidence
{file, field, value} citing REAL factsource positions; --check fails closed
on evidence citing files that do not exist, on UNCERTAIN without
todo_confirm, on verdicts outside the decision-vocabulary, on an aggregate
that does not match the pinned precedence, and on a permit type that does
not match the derivation table. A pending ai ack is a LEGAL intermediate
state (does not fail --check) but keeps the report non-effective, and a
non-effective SATISFIED never activates the hook's NO-OP outputs denial.

Vocabulary authority: the five states are read from
``<package>/references/decision-vocabulary.yaml`` (factsource F1) - this
compiler never hardcodes the verdict vocabulary.

Modes:

  --evaluate              run the machine checks and generate/update the
                          report (merge-preserving: HUMAN-TOUCHED ai
                          judgments - acked, verdict-edited, or with a
                          cleared todo_confirm - plus acks and the ack_policy
                          header are human content and are never clobbered;
                          a pristine pending placeholder slot (ai + pending +
                          UNCERTAIN + todo_confirm, zero human intervention)
                          yields when the machine becomes able to judge that
                          id later (e.g. the requirement evolves into a
                          revisit_trigger hit); machine judgments are derived
                          and always refreshed. When --requirement is not
                          re-supplied, the requirement.text persisted in the
                          report header is replayed so machine trigger
                          judgments stay stable).
  --check                 fail-closed validation of an existing report.
  --ack <judgment-id>     record a lane owner's ack for an ai judgment and
                          recompute effective/permit.

Output is JSON on stdout; exit 0 = ok, 1 = failed. Writes are atomic and go
through the shared output-path policy (outputs/frontend only).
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
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

# Force UTF-8 stdout/stderr on Windows so Chinese text survives piped runs
# (same pattern as validate_architecture_baseline.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
PACKAGE_ROOT = Path(__file__).resolve().parents[3]
DECISION_VOCABULARY_PATH = PACKAGE_ROOT / "references" / "decision-vocabulary.yaml"

EXISTING_TRUTH_DIR = "outputs/frontend/10_planned/existing-truth"
PAGE_READINESS_PATH = "outputs/frontend/10_planned/page-readiness-registry.yaml"
GAP_CHECKLIST_PATH = "outputs/frontend/10_planned/frontend-gap-checklist.yaml"
STACK_BASELINE_PATH = "outputs/frontend/10_planned/stack-baseline.yaml"
# PR-6: layer-level decision assumptions (architecture-constraints twin of
# stack-baseline). The FILE being present changes nothing by itself - a layer
# only participates when IT declares assumptions/revisit_triggers.
ARCHITECTURE_CONSTRAINTS_PATH = "outputs/frontend/10_planned/architecture-constraints.yaml"

# Aggregate precedence (pinned by integration tests): any CONFLICT wins, then
# EVOLUTION_REQUIRED, then UNCERTAIN, then GAP, else SATISFIED.
VERDICT_PRECEDENCE: tuple[str, ...] = (
    "CONFLICT",
    "EVOLUTION_REQUIRED",
    "UNCERTAIN",
    "GAP",
    "SATISFIED",
)
# Mutation Permit derivation (PRD §1.4): the permit type is a pure function of
# the aggregate verdict. UNCERTAIN maps to NONE (document_mutation=DENIED).
PERMIT_TYPE_BY_VERDICT: dict[str, str] = {
    "SATISFIED": "NONE",
    "GAP": "LIMITED",
    "CONFLICT": "CORRECTION",
    "EVOLUTION_REQUIRED": "EVOLUTION",
    "UNCERTAIN": "NONE",
}
SOURCE_VALUES = ("machine", "ai")
MACHINE_ACK = "not_required"
PENDING_ACK = "pending"
ACKED = "acked"
LANE_EXEMPT_ACK = "not_applicable"
EFFECTIVE_ACK_STATUSES = frozenset({MACHINE_ACK, ACKED, LANE_EXEMPT_ACK})
LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")
# Stack-baseline statuses that hold the baseline (mirror of
# validate_architecture_baseline.BASELINE_HOLDING_STATUSES).
BASELINE_HOLDING_STATUSES = ("CURRENT", "CHALLENGED", "MIGRATING")
_READY_PAGE_STATUSES = frozenset({"READY", "CONDITIONAL"})

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
JUDGMENT_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9._:-]+")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
# Generic trigger suffixes that never count as keyword matches on their own
# (every requirement says something is "required" - that must not fire a
# revisit trigger). Deterministic, fixed vocabulary; triggers still match via
# the full normalized phrase when these words matter.
_TRIGGER_STOPWORDS = frozenset({
    "required", "requirement", "requirements", "needed", "need", "necessary",
    "support", "supported", "supporting", "unsupported", "change", "changed",
    "must", "should", "wanted", "request", "requested",
})

ACR_GUIDANCE = (
    "假设失效不等于存量错误也不等于普通缺口——走 ACR（Architecture Change "
    "Request，PR-6）/ assumption invalidated: route an ACR (PR-6)"
)


class EvaluationError(ValueError):
    """Raised when evaluation/check/ack cannot proceed (fail-closed)."""


# ---------------------------------------------------------------------------
# vocabulary authority (F1)
# ---------------------------------------------------------------------------

def load_decision_states() -> dict[str, Any]:
    """Load the five-state vocabulary from decision-vocabulary.yaml (F1).

    This file is the ONLY definition of the verdict vocabulary; a missing or
    malformed vocabulary is a hard failure (never hardcoded fallbacks).
    """
    try:
        data = yaml.safe_load(DECISION_VOCABULARY_PATH.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise EvaluationError(
            f"无法读取判定词汇权威 {DECISION_VOCABULARY_PATH}: {exc}（五态以 F1 为准，禁止硬编码兜底）"
        ) from exc
    states = data.get("decision_states") if isinstance(data, dict) else None
    if not isinstance(states, dict) or not states:
        raise EvaluationError(
            f"{DECISION_VOCABULARY_PATH} 缺少 decision_states（五态词汇权威失效，fail-closed）"
        )
    return states


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> dict[str, Any] | None:
    """Load a JSON/YAML mapping; None when the file does not exist (opt-in).

    JSON first (the canonical wire format), YAML as a tolerant fallback so a
    hand-edited report still parses instead of failing as "unparseable".
    """
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
    except (OSError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_text(value: str) -> tuple[str, frozenset[str]]:
    """Lowercase, strip to alphanumerics; returns (space-joined text, tokens)."""
    lowered = value.lower()
    tokens = [match.group(0) for match in _TOKEN_RE.finditer(lowered)]
    return (" ".join(tokens), frozenset(token for token in tokens if len(token) >= 3))


def _judgment_id(subject: str) -> str:
    slug = JUDGMENT_ID_SAFE_RE.sub("-", subject).strip("-") or "subject"
    return f"JT-{slug}"[:128]


def _evidence(file: str, field: str, value: Any) -> dict[str, Any]:
    return {"file": file, "field": field, "value": value}


def aggregate_verdict(verdicts: list[str], allowed: frozenset[str] | set[str]) -> str:
    """Aggregate per-judgment verdicts with the pinned precedence."""
    for candidate in VERDICT_PRECEDENCE:
        if candidate in verdicts:
            return candidate
    return "UNCERTAIN"  # no judgments (or empty after filtering): cannot judge


# ---------------------------------------------------------------------------
# machine checks
# ---------------------------------------------------------------------------

def _readiness_judgments(
    document: dict[str, Any] | None, pages: list[str]
) -> list[dict[str, Any]]:
    """Five-state mapping over page-readiness (decision-vocabulary §mapping).

    Precedence per page (vocabulary rows page_readiness): any dim false =>
    GAP; else any dim null => UNCERTAIN; all true + READY/CONDITIONAL =>
    SATISFIED; all true but status not confirmed (e.g. DRAFT) => GAP
    (mapping row GAP: 页停在 DRAFT 未确认).
    """
    if document is None:
        return []
    rows = {
        entry.get("page_id"): entry
        for entry in document.get("pages", []) or []
        if isinstance(entry, dict) and isinstance(entry.get("page_id"), str)
    }
    judgments: list[dict[str, Any]] = []
    for page_id in pages:
        subject = f"page:{page_id}"
        entry = rows.get(page_id)
        if entry is None:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "GAP",
                "source": "machine",
                "todo_confirm": False,
                "evidence": [_evidence(PAGE_READINESS_PATH, "pages[].page_id", f"missing entry for {page_id}")],
                "note": "页面缺 page-readiness 条目（覆盖不完整）",
                "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
            })
            continue
        readiness = entry.get("readiness") if isinstance(entry.get("readiness"), dict) else {}
        status = entry.get("status")
        falses = sorted(key for key, value in readiness.items() if value is False)
        nulls = sorted(key for key, value in readiness.items() if value is None)
        if falses:
            verdict = "GAP"
            evidence = [_evidence(PAGE_READINESS_PATH, f"pages[{page_id}].readiness.{falses[0]}", False)]
            note = f"readiness 未全 true（false: {falses}）"
        elif nulls:
            verdict = "UNCERTAIN"
            evidence = [_evidence(PAGE_READINESS_PATH, f"pages[{page_id}].readiness.{nulls[0]}", None)]
            note = f"readiness 存在 null 维（未判定/未采纳，无法闭合，禁止猜测）: {nulls}"
        elif status in _READY_PAGE_STATUSES:
            verdict = "SATISFIED"
            evidence = [_evidence(PAGE_READINESS_PATH, f"pages[{page_id}].status", status)]
            note = "相关维度全 true 且页面 READY/CONDITIONAL"
        else:
            verdict = "GAP"
            evidence = [_evidence(PAGE_READINESS_PATH, f"pages[{page_id}].status", status)]
            note = "维度全 true 但页面停在 DRAFT 未确认（映射行 GAP）"
        judgments.append({
            "judgment_id": _judgment_id(subject),
            "subject": subject,
            "verdict": verdict,
            "source": "machine",
            "todo_confirm": verdict == "UNCERTAIN",
            "evidence": evidence,
            "note": note,
            "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
        })
    return judgments


def _gap_checklist_judgments(
    document: dict[str, Any] | None, pages: list[str]
) -> list[dict[str, Any]]:
    """gap-checklist mapping: any not_filled item in scope => GAP."""
    if document is None:
        return []
    items = [item for item in document.get("items", []) or [] if isinstance(item, dict)]
    scoped: list[dict[str, Any]] = []
    for item in items:
        page_id = item.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            scoped.append(item)  # cross-cutting rows are always in scope
        elif not pages or page_id in pages:
            scoped.append(item)
    judgments: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in scoped:
        page_id = item.get("page_id") if isinstance(item.get("page_id"), str) and item.get("page_id") else "cross_cutting"
        groups.setdefault(page_id, []).append(item)
    for page_id, rows in sorted(groups.items()):
        subject = f"gap-checklist:{page_id}"
        unfilled = [row for row in rows if row.get("status") == "not_filled"]
        if unfilled:
            first = unfilled[0]
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "GAP",
                "source": "machine",
                "todo_confirm": False,
                "evidence": [
                    _evidence(GAP_CHECKLIST_PATH, f"items[].id={first.get('id')}", "not_filled"),
                ],
                "note": f"{len(unfilled)} 个 gap-checklist 条目 not_filled——Mutation Permit LIMITED 的 allowed 即这些对象",
                "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
            })
        else:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "SATISFIED",
                "source": "machine",
                "todo_confirm": False,
                "evidence": [
                    _evidence(GAP_CHECKLIST_PATH, f"items[page={page_id}].status", f"all {len(rows)} filled/na"),
                ],
                "note": "相关条目全部 filled/na",
                "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
            })
    return judgments


def _trigger_matches(trigger: str, norm_text: str, norm_tokens: frozenset[str]) -> bool:
    """Deterministic revisit_trigger matching (S8).

    Hit when the full normalized trigger phrase is a substring of the
    normalized requirement, OR any non-stopword trigger token (len>=5)
    appears in the requirement tokens. A machine hit is an
    EVOLUTION_REQUIRED *candidate* routed to the ACR - determinism matters
    more than precision here, so slight over-triggering is by design (the
    ai slot / ACR review filters it); an under-triggering rule would silently
    mask broken assumptions.
    """
    trig_text, trig_tokens = _normalize_text(trigger)
    if not trig_tokens:
        return False
    if norm_text and trig_text in norm_text:
        return True
    if not norm_tokens:
        return False
    keywords = {
        token for token in trig_tokens
        if len(token) >= 5 and token not in _TRIGGER_STOPWORDS
    }
    return any(token in norm_tokens for token in keywords)


def _stack_baseline_judgments(
    document: dict[str, Any] | None, requirement_text: str
) -> list[dict[str, Any]]:
    """S8: deterministic revisit_triggers matching against the requirement.

    Machine match (normalized full-phrase substring, or any non-stopword
    trigger keyword len>=5 present in the requirement tokens - see
    _trigger_matches) => machine EVOLUTION_REQUIRED with ACR routing text.
    No machine match => an ai judgment SLOT (UNCERTAIN + todo_confirm):
    whether the requirement breaks the assumption is a semantic call the
    machine does not make.
    """
    if document is None:
        return []
    norm_text, norm_tokens = _normalize_text(requirement_text) if requirement_text else ("", frozenset())
    judgments: list[dict[str, Any]] = []
    for entry in document.get("entries", []) or []:
        if not isinstance(entry, dict) or entry.get("status") not in BASELINE_HOLDING_STATUSES:
            continue
        capability = entry.get("capability_id") if isinstance(entry.get("capability_id"), str) else "<unknown>"
        subject = f"assumption:{capability}"
        triggers = [t for t in entry.get("revisit_triggers", []) or [] if isinstance(t, str) and t.strip()]
        assumptions = [a for a in entry.get("assumptions", []) or [] if isinstance(a, str) and a.strip()]
        matched: str | None = None
        for trigger in triggers:
            if _trigger_matches(trigger, norm_text, norm_tokens):
                matched = trigger
                break
        if matched is not None:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "EVOLUTION_REQUIRED",
                "source": "machine",
                "todo_confirm": False,
                "evidence": [
                    _evidence(STACK_BASELINE_PATH, f"entries[{capability}].revisit_triggers", matched),
                    _evidence(STACK_BASELINE_PATH, f"entries[{capability}].technology", entry.get("technology")),
                ],
                "note": (
                    f"需求命中 revisit_trigger {matched!r}——本次需求击穿存量架构假设；{ACR_GUIDANCE}"
                ),
                "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
            })
        else:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "UNCERTAIN",
                "source": "ai",
                "todo_confirm": True,
                "evidence": [
                    _evidence(
                        STACK_BASELINE_PATH,
                        f"entries[{capability}].assumptions",
                        assumptions[0] if assumptions else entry.get("status"),
                    ),
                ],
                "note": (
                    "机器无法将需求与 revisit_triggers 闭合——需判定本次需求是否击穿该假设："
                    f"命中则改判 EVOLUTION_REQUIRED（{ACR_GUIDANCE}）；无法闭合保持 UNCERTAIN，禁止凭空判定"
                ),
                "ack": {"status": PENDING_ACK, "by": "", "at": ""},
            })
    return judgments


def _layers_declare_assumptions(document: dict[str, Any] | None) -> bool:
    """True when at least one layer declares assumptions/revisit_triggers."""
    if not isinstance(document, dict):
        return False
    for layer in document.get("layers", []) or []:
        if not isinstance(layer, dict):
            continue
        for field in ("assumptions", "revisit_triggers"):
            values = [item for item in layer.get(field, []) or [] if isinstance(item, str) and item.strip()]
            if values:
                return True
    return False


def _architecture_constraints_judgments(
    document: dict[str, Any] | None, requirement_text: str
) -> list[dict[str, Any]]:
    """PR-6: layer-level assumption watching, REUSING the S8 stack matcher.

    Only layers that actually declare ``revisit_triggers`` / ``assumptions``
    participate (opt-in per layer): a machine-matched trigger yields the same
    EVOLUTION_REQUIRED judgment as the stack-baseline path (same
    ``_trigger_matches`` - never a copied rule), while an un-matched declared
    trigger leaves the identical ai UNCERTAIN slot. Layers without those
    fields produce no judgment at all, so consumers that never adopt the
    fields see byte-identical reports.
    """
    if document is None:
        return []
    norm_text, norm_tokens = _normalize_text(requirement_text) if requirement_text else ("", frozenset())
    judgments: list[dict[str, Any]] = []
    for layer in document.get("layers", []) or []:
        if not isinstance(layer, dict):
            continue
        layer_name = layer.get("layer") if isinstance(layer.get("layer"), str) and layer["layer"].strip() else "<unknown>"
        triggers = [t for t in layer.get("revisit_triggers", []) or [] if isinstance(t, str) and t.strip()]
        assumptions = [a for a in layer.get("assumptions", []) or [] if isinstance(a, str) and a.strip()]
        if not triggers and not assumptions:
            continue
        subject = f"assumption:layer:{layer_name}"
        matched = next(
            (trigger for trigger in triggers if _trigger_matches(trigger, norm_text, norm_tokens)),
            None,
        )
        if matched is not None:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "EVOLUTION_REQUIRED",
                "source": "machine",
                "todo_confirm": False,
                "evidence": [
                    _evidence(ARCHITECTURE_CONSTRAINTS_PATH, f"layers[{layer_name}].revisit_triggers", matched),
                    _evidence(ARCHITECTURE_CONSTRAINTS_PATH, f"layers[{layer_name}].responsibility", layer.get("responsibility")),
                ],
                "note": (
                    f"需求命中 revisit_trigger {matched!r}（layer {layer_name}）——本次需求击穿存量架构假设；{ACR_GUIDANCE}"
                ),
                "ack": {"status": MACHINE_ACK, "by": "", "at": ""},
            })
        else:
            judgments.append({
                "judgment_id": _judgment_id(subject),
                "subject": subject,
                "verdict": "UNCERTAIN",
                "source": "ai",
                "todo_confirm": True,
                "evidence": [
                    _evidence(
                        ARCHITECTURE_CONSTRAINTS_PATH,
                        f"layers[{layer_name}].assumptions",
                        assumptions[0] if assumptions else triggers[0],
                    ),
                ],
                "note": (
                    f"layer {layer_name} 声明了假设/触发器但机器无法闭合——判定本次需求是否击穿："
                    f"命中则改判 EVOLUTION_REQUIRED（{ACR_GUIDANCE}）；无法闭合保持 UNCERTAIN，禁止凭空判定"
                ),
                "ack": {"status": PENDING_ACK, "by": "", "at": ""},
            })
    return judgments


# ---------------------------------------------------------------------------
# report assembly (merge-preserving)
# ---------------------------------------------------------------------------

def _allowed_paths_for(judgments: list[dict[str, Any]]) -> list[str]:
    """Permit scope.allowed: the factsource objects the GAP/CONFLICT verdicts name."""
    allowed: set[str] = set()
    for judgment in judgments:
        if judgment.get("verdict") not in ("GAP", "CONFLICT"):
            continue
        for item in judgment.get("evidence", []) or []:
            if isinstance(item, dict) and isinstance(item.get("file"), str) and item["file"]:
                allowed.add(item["file"])
    return sorted(allowed)


_PERMIT_REASON = {
    "NONE": "存量判定足够（NO-OP 一等公民）或无法判定（document_mutation=DENIED）——不允许治理文档改动",
    "LIMITED": "存量正确但缺必需定义——只允许补 Gap Analysis 列出的对象（scope.allowed）",
    "CORRECTION": "存量事实冲突/疑似错误抽象——修正性治理，仅限冲突对象",
    "EVOLUTION": "本次需求击穿存量架构假设——走 ACR，未经 APPROVED 不得实现",
}


def _derive_permit(
    overall: str, judgments: list[dict[str, Any]], task_id: str, effective: bool, holder: str
) -> dict[str, Any]:
    permit_type = PERMIT_TYPE_BY_VERDICT[overall]
    allowed = _allowed_paths_for(judgments) if permit_type in ("LIMITED", "CORRECTION") else []
    denied = ["outputs/**"] if permit_type != "LIMITED" else ["outputs/** (scope.allowed 之外)"]
    return {
        "id": f"MP-{task_id}",
        "type": permit_type,
        "holder": holder,
        "reason": _PERMIT_REASON[permit_type],
        "bound_to": task_id,
        "scope": {"allowed": allowed, "denied": denied},
        "granted_by": "existing-truth-gate:auto",
        "expires_when": f"task-closeout:{task_id}",
        "status": "ACTIVE" if effective else "PENDING_ACK",
    }


def _judgment_effective(judgment: dict[str, Any]) -> bool:
    """A judgment is effective when machine (not_required), acked, or lane-exempt."""
    return (judgment.get("ack") or {}).get("status") in EFFECTIVE_ACK_STATUSES


def _is_pristine_ai_slot(judgment: dict[str, Any]) -> bool:
    """A compiler-generated placeholder slot that no human has touched.

    The fingerprint of a freshly generated ai slot is exactly: source=ai,
    ack pending, verdict UNCERTAIN, todo_confirm True. Only such a pristine
    slot yields when a machine judgment for the same judgment_id becomes
    derivable later (e.g. the requirement evolves into a revisit_trigger
    hit); ANY deviation - an ack, a verdict edit, a cleared todo_confirm -
    is human content and always wins over regeneration.
    """
    ack = judgment.get("ack")
    return (
        judgment.get("source") == "ai"
        and isinstance(ack, dict)
        and ack.get("status") == "pending"
        and judgment.get("verdict") == "UNCERTAIN"
        and judgment.get("todo_confirm") is True
    )


def _resolve_requirement(value: str | None, root: Path) -> dict[str, Any]:
    if not value:
        return {"text": "", "source": "none"}
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        try:
            return {"text": candidate.read_text(encoding="utf-8"), "source": "file"}
        except (OSError, UnicodeError):
            pass
    return {"text": value, "source": "cli"}


def evaluate_existing_truth(
    root: Path, task_id: str, requirement_value: str | None, pages_value: str | None, lane: str | None
) -> dict[str, Any]:
    """Run the machine checks and merge them into the (existing) report."""
    root = root.resolve()
    if not TASK_ID_RE.fullmatch(task_id):
        raise EvaluationError(f"task id 非法: {task_id!r}（pattern {TASK_ID_RE.pattern}）")

    pages = [p.strip() for p in (pages_value or "").split(",") if p.strip()]
    requirement = _resolve_requirement(requirement_value, root)
    report_rel = f"{EXISTING_TRUTH_DIR}/{task_id}.yaml"
    existing = _load_json(root.joinpath(*PurePosixPath(report_rel).parts)) or {}

    readiness = _load_json(root.joinpath(*PurePosixPath(PAGE_READINESS_PATH).parts))
    gap_checklist = _load_json(root.joinpath(*PurePosixPath(GAP_CHECKLIST_PATH).parts))
    stack_baseline = _load_json(root.joinpath(*PurePosixPath(STACK_BASELINE_PATH).parts))
    arch_constraints = _load_json(root.joinpath(*PurePosixPath(ARCHITECTURE_CONSTRAINTS_PATH).parts))
    if not pages and isinstance(readiness, dict):
        # No localization given: page scope = the pages the readiness registry
        # already knows (a bounded registry read, never a repo scan).
        pages = sorted(
            entry.get("page_id")
            for entry in readiness.get("pages", []) or []
            if isinstance(entry, dict) and isinstance(entry.get("page_id"), str)
        )
    if not pages and isinstance(gap_checklist, dict):
        pages = sorted({
            entry.get("page_id")
            for entry in gap_checklist.get("items", []) or []
            if isinstance(entry, dict) and isinstance(entry.get("page_id"), str) and entry.get("page_id")
        })

    sources: list[str] = []
    if readiness is not None:
        sources.append("page-readiness-registry")
    if gap_checklist is not None:
        sources.append("frontend-gap-checklist")
    if stack_baseline is not None:
        sources.append("stack-baseline")
    # architecture-constraints counts as an adopted source ONLY when some layer
    # actually declares assumptions/revisit_triggers: a file whose layers carry
    # no such fields leaves sources_adopted (and everything else) unchanged.
    if _layers_declare_assumptions(arch_constraints):
        sources.append("architecture-constraints")

    # Requirement replay: when --requirement is not re-supplied, replay the
    # requirement.text persisted in the report header so machine trigger
    # judgments stay stable across re-runs instead of degrading to UNCERTAIN
    # slots (rework defect: requirement 未回放).
    requirement_final = requirement if requirement["source"] != "none" else (
        existing.get("requirement") if isinstance(existing.get("requirement"), dict) else requirement
    )
    replay_text = requirement["text"] or (
        requirement_final.get("text") if isinstance(requirement_final.get("text"), str) else ""
    )

    # Fresh derivation: genuinely machine judgments + the ai UNCERTAIN slots
    # for triggers that cannot be machine-matched.
    fresh: list[dict[str, Any]] = []
    fresh.extend(_readiness_judgments(readiness, pages))
    fresh.extend(_gap_checklist_judgments(gap_checklist, pages))
    fresh.extend(_stack_baseline_judgments(stack_baseline, replay_text))
    fresh.extend(_architecture_constraints_judgments(arch_constraints, replay_text))

    # Backfill-if-missing merge (batch-2 precedent): a judgment_id that
    # already exists as a HUMAN-TOUCHED ai judgment is preserved VERBATIM -
    # verdict edits, acks and notes are human content, regeneration never
    # writes over them. A PRISTINE pending placeholder slot (ai + pending +
    # UNCERTAIN + todo_confirm, zero human intervention - see
    # _is_pristine_ai_slot) is compiler output, not human content: when the
    # machine later becomes able to judge that id (requirement evolves into a
    # revisit_trigger hit), the machine judgment wins and the slot refreshes
    # (structural discrimination, no extra field). source=machine judgments
    # always refresh with the facts (their data is derived). ai judgments
    # whose ids are not regenerated survive verbatim as well.
    existing_by_id: dict[str, dict[str, Any]] = {}
    for judgment in existing.get("judgments", []) or []:
        if isinstance(judgment, dict) and isinstance(judgment.get("judgment_id"), str):
            existing_by_id.setdefault(judgment["judgment_id"], judgment)
    merged_judgments: list[dict[str, Any]] = []
    seen: set[str] = set()
    for judgment in fresh:
        jid = judgment["judgment_id"]
        prior = existing_by_id.get(jid)
        if (
            isinstance(prior, dict)
            and prior.get("source") == "ai"
            and not _is_pristine_ai_slot(prior)
        ):
            merged_judgments.append(prior)  # human-touched ai judgment wins
        else:
            merged_judgments.append(judgment)  # machine refresh / pristine slot yields
        seen.add(jid)
    for jid, judgment in existing_by_id.items():
        if judgment.get("source") == "ai" and jid not in seen:
            merged_judgments.append(judgment)

    ack_policy = existing.get("ack_policy") if isinstance(existing.get("ack_policy"), dict) else None
    if not isinstance(ack_policy, dict) or not isinstance(ack_policy.get("ai_ack_required_lanes"), list):
        ack_policy = {"ai_ack_required_lanes": list(LANES)}
    lane_final = lane or (
        existing.get("initiated_by_lane") if isinstance(existing.get("initiated_by_lane"), str) else None
    ) or "unspecified"

    # PR-7b: the Code Mutation Permit projection (bound into this report by
    # analyze_change_localization.py --bind) is analyze's single-key owned
    # derived section - carried over verbatim (backfill-if-missing / preserve)
    # so a re-evaluation never clobbers it. Absent => nothing appears (the
    # pre-PR-7b report shape stays byte-identical).
    code_mutation_permit = existing.get("code_mutation_permit")
    code_permit_out = (
        code_mutation_permit
        if isinstance(code_mutation_permit, dict) and code_mutation_permit.get("type") == "code_mutation"
        else None
    )

    allowed_states = set(load_decision_states())
    verdicts = [j["verdict"] for j in merged_judgments if j.get("verdict") in allowed_states]
    overall = aggregate_verdict(verdicts, allowed_states)
    effective = all(_judgment_effective(j) for j in merged_judgments)
    permit = _derive_permit(overall, merged_judgments, task_id, effective, lane_final)

    notes: list[str] = []
    if not sources:
        notes.append("无可判定事实源（page-readiness/gap-checklist/stack-baseline 均未采纳）——整体 UNCERTAIN，禁止臆想判定")
    report_out = {
        "schema_version": 1,
        "document_type": "existing-truth-report",
        "task_id": task_id,
        "generated_at": _now_iso(),
        "initiated_by_lane": lane_final,
        "requirement": requirement_final,
        "ack_policy": ack_policy,
        "sources_adopted": sources,
        "judgments": merged_judgments,
        "overall_verdict": overall,
        "effective": effective,
        "mutation_permit": permit,
        "notes": notes,
    }
    if code_permit_out is not None:
        # Key-ordered placement is irrelevant (canonical dump sorts keys); the
        # section belongs to analyze_change_localization --bind and survives
        # re-evaluation verbatim.
        report_out["code_mutation_permit"] = code_permit_out
    return report_out


# ---------------------------------------------------------------------------
# --check (fail-closed)
# ---------------------------------------------------------------------------

def _is_safe_relative(value: str) -> bool:
    pure = PurePosixPath(value.replace("\\", "/"))
    return (
        not pure.is_absolute()
        and not re.match(r"^[A-Za-z]:", value)
        and all(part not in {"", ".", ".."} for part in pure.parts)
        and bool(pure.parts)
    )


_FIELD_SEGMENT_RE = re.compile(r"^([^\[\]]+)(?:\[([^\]]*)\])?$")
_SELECTOR_ID_KEYS = ("id", "page_id", "capability_id", "capability", "layer", "name", "scope_id")
_UNRESOLVABLE = object()
_ABSENT = object()


def _split_field_path(path: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current = ""
    for char in path:
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        if char == "." and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return parts


def _read_field(document: Any, path: str) -> Any:
    """Value at a machine-evidence ``field`` path (P3-7, PM-OUT-06).

    Supports ``key`` and ``list[ID]`` (unique element whose id-like field equals
    ``ID``).  Aggregate forms -- ``list[]``, ``list[k=v]``, ``...=value`` -- are
    summaries rather than field values and return ``_UNRESOLVABLE``; a path that
    no longer exists returns ``_ABSENT``.
    """
    if re.search(r"\[\]|\[[^\]]*=", path) or "=" in re.sub(r"\[[^\]]*\]", "", path):
        return _UNRESOLVABLE
    node = document
    for segment in _split_field_path(path):
        match = _FIELD_SEGMENT_RE.fullmatch(segment)
        if match is None:
            return _UNRESOLVABLE
        key, selector = match.group(1), match.group(2)
        if not isinstance(node, dict):
            return _ABSENT
        if key not in node:
            return _ABSENT
        node = node[key]
        if selector is None:
            continue
        if not isinstance(node, list):
            return _ABSENT
        hits = [
            item for item in node
            if isinstance(item, dict) and any(item.get(field) == selector for field in _SELECTOR_ID_KEYS)
        ]
        if len(hits) != 1:
            return _ABSENT if not hits else _UNRESOLVABLE
        node = hits[0]
    return node


def _machine_evidence_mismatch(root: Path, item: dict[str, Any]) -> str | None:
    """Read a machine judgment's evidence back by value; scalar values must still hold."""
    expected = item.get("value")
    if not (expected is None or isinstance(expected, (str, int, float, bool))):
        return None  # lists/objects are matched subsets, not the field's value
    document = _load_json(root / str(item.get("file")))
    if document is None:
        return None
    actual = _read_field(document, str(item.get("field")))
    if actual is _UNRESOLVABLE:
        return None
    if actual is _ABSENT:
        return f"{item.get('file')}#{item.get('field')} 已不存在（判定时为 {expected!r}）"
    if actual != expected:
        return f"{item.get('file')}#{item.get('field')} 当前值 {actual!r} ≠ 判定时证据值 {expected!r}"
    return None


def check_existing_truth(root: Path, task_id: str) -> dict[str, Any]:
    """Fail-closed validation of an existing F6 report."""
    root = root.resolve()
    errors: list[str] = []
    warnings: list[str] = []
    report_rel = f"{EXISTING_TRUTH_DIR}/{task_id}.yaml"
    report_path = root.joinpath(*PurePosixPath(report_rel).parts)
    document = _load_json(report_path)
    report: dict[str, Any] = {
        "task_id": task_id,
        "report_path": report_rel,
        "pending_acks": [],
        "errors": errors,
        "warnings": warnings,
    }
    if document is None:
        errors.append(f"报告不存在或不可解析: {report_rel}（先 --evaluate 生成）")
        report["ok"] = False
        return report

    states = load_decision_states()
    if document.get("document_type") != "existing-truth-report":
        errors.append("document_type 必须是 existing-truth-report")
    if document.get("schema_version") != 1:
        errors.append("schema_version 必须是 1")
    if document.get("task_id") != task_id:
        errors.append(f"task_id 与报告文件名不一致: {document.get('task_id')!r} != {task_id!r}")

    # Shallow contract validation (required/enum paths + schema pattern/format)
    # through the shared delivery validator.
    contracts_path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(contracts_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvaluationError(f"cannot load {contracts_path}: {exc}") from exc
    for error in validate_document("existing-truth-report", document, contracts):
        errors.append(f"契约校验: {error}")

    judgments = document.get("judgments")
    if not isinstance(judgments, list):
        errors.append("judgments 必须是列表")
        judgments = []

    seen_ids: set[str] = set()
    verdicts: list[str] = []
    effective_all = True
    pending_acks: list[str] = []
    for index, judgment in enumerate(judgments):
        where = f"judgments[{index}]"
        if not isinstance(judgment, dict):
            errors.append(f"{where} 必须是对象")
            continue
        jid = judgment.get("judgment_id")
        label = jid if isinstance(jid, str) and jid else where
        if not isinstance(jid, str) or not jid:
            errors.append(f"{where} 缺 judgment_id")
        elif jid in seen_ids:
            errors.append(f"{label} judgment_id 重复")
        else:
            seen_ids.add(jid)
        if not isinstance(judgment.get("subject"), str) or not judgment["subject"].strip():
            errors.append(f"{label} 缺 subject")
        verdict = judgment.get("verdict")
        if verdict not in states:
            errors.append(
                f"{label} verdict {verdict!r} 不在判定词汇权威 decision-vocabulary.yaml 的五态内（fail-closed）"
            )
        else:
            verdicts.append(verdict)
        source = judgment.get("source")
        if source not in SOURCE_VALUES:
            errors.append(f"{label} source 必须是 machine|ai, got {source!r}")
        todo = judgment.get("todo_confirm")
        if verdict == "UNCERTAIN" and todo is not True:
            errors.append(f"{label} UNCERTAIN 判定必须 todo_confirm=true（无法闭合，待确认）")
        if verdict in states and verdict != "UNCERTAIN" and todo is True:
            errors.append(f"{label} 非 UNCERTAIN 判定不得 todo_confirm=true")
        # evidence: non-empty, real file/field/value (anti-fabrication, S6).
        evidence = judgment.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{label} evidence 非空（source={source!r} 的判定必须引用真实存量事实位置）")
        else:
            for position, item in enumerate(evidence):
                if not isinstance(item, dict):
                    errors.append(f"{label}.evidence[{position}] 必须是对象")
                    continue
                for key in ("file", "field"):
                    if not isinstance(item.get(key), str) or not item[key].strip():
                        errors.append(f"{label}.evidence[{position}].{key} 必须非空")
                if "value" not in item:
                    errors.append(f"{label}.evidence[{position}] 缺 value")
                file_value = item.get("file")
                if isinstance(file_value, str) and file_value.strip():
                    if not _is_safe_relative(file_value):
                        errors.append(f"{label}.evidence[{position}].file 含不安全路径: {file_value!r}")
                    elif not (root / file_value).is_file():
                        errors.append(
                            f"{label}.evidence[{position}].file 不存在于项目内: {file_value!r}（凭空判定，fail-closed）"
                        )
                    elif source == "machine" and isinstance(item.get("field"), str):
                        # P3-7: machine evidence is re-read by value; a stale report
                        # must be re-evaluated, never trusted.
                        mismatch = _machine_evidence_mismatch(root, item)
                        if mismatch is not None:
                            errors.append(
                                f"{label}.evidence[{position}] 按值回读不一致: {mismatch}"
                                "——重新 --evaluate 生成报告"
                            )
        # ack rules (D6).
        ack = judgment.get("ack") if isinstance(judgment.get("ack"), dict) else {}
        ack_status = ack.get("status")
        if ack_status not in (MACHINE_ACK, PENDING_ACK, ACKED, LANE_EXEMPT_ACK):
            errors.append(f"{label} ack.status 非法: {ack_status!r}")
        elif source == "machine" and ack_status != MACHINE_ACK:
            errors.append(f"{label} source=machine 的判定 ack.status 必须是 not_required（自动生效）")
        elif source == "ai" and ack_status == MACHINE_ACK:
            errors.append(f"{label} source=ai 的判定不得 not_required（须 lane owner ack 或按 lane 豁免）")
        if source == "ai" and ack_status == PENDING_ACK:
            pending_acks.append(str(jid))
        if ack_status not in EFFECTIVE_ACK_STATUSES:
            effective_all = False
        if ack_status == ACKED and not str(ack.get("by", "")).strip():
            errors.append(f"{label} 已 ack 但缺 ack.by")
        if ack_status == ACKED and not str(ack.get("at", "")).strip():
            errors.append(f"{label} 已 ack 但缺 ack.at")

    # aggregate consistency (pinned precedence).
    expected_overall = aggregate_verdict(verdicts, set(states))
    if document.get("overall_verdict") != expected_overall:
        errors.append(
            f"overall_verdict={document.get('overall_verdict')!r} 与聚合序重算结果 {expected_overall!r} 不一致"
            "（CONFLICT>EVOLUTION_REQUIRED>UNCERTAIN>GAP>SATISFIED；空判定聚合为 UNCERTAIN）"
        )

    # effective consistency.
    if document.get("effective") is not effective_all:
        errors.append(
            f"effective={document.get('effective')!r} 与判定 ack 状态重算结果 {effective_all!r} 不一致"
            "（全部判定生效才算 effective；pending 是合法中间态）"
        )

    # permit derivation consistency (PRD §1.4).
    permit = document.get("mutation_permit") if isinstance(document.get("mutation_permit"), dict) else {}
    permit_type = permit.get("type")
    expected_type = PERMIT_TYPE_BY_VERDICT.get(expected_overall)
    if permit_type != expected_type:
        errors.append(
            f"mutation_permit.type={permit_type!r} 与 overall_verdict={expected_overall!r} 的推导结果"
            f" {expected_type!r} 不一致（SATISFIED→NONE / GAP→LIMITED / CONFLICT→CORRECTION / "
            "EVOLUTION_REQUIRED→EVOLUTION / UNCERTAIN→NONE）"
        )
    if permit.get("bound_to") != task_id:
        errors.append(f"mutation_permit.bound_to 必须绑定为 {task_id!r}")
    if document.get("effective") is True and permit.get("status") != "ACTIVE":
        errors.append("报告 effective 时 mutation_permit.status 必须是 ACTIVE")
    if document.get("effective") is False and permit.get("status") != "PENDING_ACK":
        errors.append("报告未 effective 时 mutation_permit.status 必须是 PENDING_ACK")

    report["ok"] = not errors
    report["overall_verdict"] = document.get("overall_verdict")
    report["effective"] = document.get("effective")
    report["permit_type"] = permit_type
    report["judgment_count"] = len(judgments)
    report["pending_acks"] = pending_acks
    if pending_acks:
        warnings.append(
            f"{len(pending_acks)} 条 ai 判定待 ack（报告未生效，NO-OP 不激活）: {pending_acks}"
        )
    return report


# ---------------------------------------------------------------------------
# --ack (D6 lane owner confirmation)
# ---------------------------------------------------------------------------

def ack_judgment(root: Path, task_id: str, judgment_id: str, by: str) -> dict[str, Any]:
    root = root.resolve()
    report_rel = f"{EXISTING_TRUTH_DIR}/{task_id}.yaml"
    report_path = root.joinpath(*PurePosixPath(report_rel).parts)
    document = _load_json(report_path)
    if document is None:
        raise EvaluationError(f"报告不存在或不可解析: {report_rel}（先 --evaluate 生成）")
    judgments = document.get("judgments")
    if not isinstance(judgments, list):
        raise EvaluationError("judgments 必须是列表")
    target = None
    for judgment in judgments:
        if isinstance(judgment, dict) and judgment.get("judgment_id") == judgment_id:
            target = judgment
            break
    if target is None:
        raise EvaluationError(f"找不到判定 {judgment_id!r}")
    if target.get("source") != "ai":
        raise EvaluationError(f"{judgment_id!r} 是 source=machine 判定，无需 ack（自动生效）")
    ack = target.get("ack") if isinstance(target.get("ack"), dict) else {}
    if ack.get("status") == ACKED:
        raise EvaluationError(f"{judgment_id!r} 已 ack（by {ack.get('by')!r}），不得重复 ack")
    target["ack"] = {"status": ACKED, "by": by, "at": _now_iso()}
    # Derived fields follow the (possibly human-edited) verdicts.
    states = set(load_decision_states())
    verdicts = [j["verdict"] for j in judgments if isinstance(j, dict) and j.get("verdict") in states]
    overall = aggregate_verdict(verdicts, states)
    effective = all(
        (j.get("ack") or {}).get("status") in EFFECTIVE_ACK_STATUSES
        for j in judgments if isinstance(j, dict)
    )
    document["overall_verdict"] = overall
    document["effective"] = effective
    document["mutation_permit"] = _derive_permit(
        overall, [j for j in judgments if isinstance(j, dict)], task_id, effective,
        document.get("initiated_by_lane") if isinstance(document.get("initiated_by_lane"), str) else "unspecified",
    )
    document["generated_at"] = _now_iso()
    _atomic_write(root, report_rel, _canonical(document))
    return {
        "ok": True,
        "report_path": report_rel,
        "acked": judgment_id,
        "by": by,
        "overall_verdict": overall,
        "effective": effective,
        "permit_type": document["mutation_permit"]["type"],
    }


# ---------------------------------------------------------------------------
# write path
# ---------------------------------------------------------------------------

def _canonical(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"


def _atomic_write(root: Path, relative: str, payload: bytes) -> None:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise EvaluationError(str(exc)) from exc
    resolved.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".stage", dir=resolved.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, resolved)
    finally:
        Path(temporary).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task", required=True, help="task id（报告文件名 = existing-truth/<task>.yaml）")
    parser.add_argument("--evaluate", action="store_true", help="跑机器可判定检查并生成/更新报告（merge-preserving）")
    parser.add_argument("--requirement", default=None, help="本次需求 delta：文本或项目内文件路径")
    parser.add_argument("--pages", default=None, help="定位裁剪：逗号分隔 page-id（缺省=注册表已知页面）")
    parser.add_argument("--lane", choices=list(LANES), default=None, help="发起 lane（记入报告头与 permit holder）")
    parser.add_argument("--check", action="store_true", help="fail-closed 校验既有报告")
    parser.add_argument("--ack", default=None, metavar="JUDGMENT_ID", help="记录 lane owner 对某 ai 判定的人工 ack")
    parser.add_argument("--by", default=None, help="ack 人（--ack 必填）")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.ack:
            if not args.by or not args.by.strip():
                print(json.dumps(
                    {"ok": False, "error": "--ack 需要 --by <ack 人/lane>（分级确认 D6）"},
                    ensure_ascii=False, indent=2,
                ), file=sys.stderr)
                return 1
            result = ack_judgment(root, args.task, args.ack, args.by.strip())
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.evaluate:
            report = evaluate_existing_truth(root, args.task, args.requirement, args.pages, args.lane)
            report_rel = f"{EXISTING_TRUTH_DIR}/{args.task}.yaml"
            _atomic_write(root, report_rel, _canonical(report))
            summary = {
                "ok": True,
                "report_path": report_rel,
                "overall_verdict": report["overall_verdict"],
                "effective": report["effective"],
                "permit_type": report["mutation_permit"]["type"],
                "judgment_count": len(report["judgments"]),
                "sources_adopted": report["sources_adopted"],
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.check:
            result = check_existing_truth(root, args.task)
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if result["ok"] else 1
        print(json.dumps(
            {"ok": False, "error": "需要指定模式：--evaluate / --check / --ack 之一"},
            ensure_ascii=False, indent=2,
        ), file=sys.stderr)
        return 1
    except (EvaluationError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
