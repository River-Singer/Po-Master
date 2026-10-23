#!/usr/bin/env python3
"""New Entity Gate (pipeline slot 5, PR-4 / PRD chapter 0 scenario S1).

A proposal to create a NEW governance entity (component / api / domain /
feature / store / permission) must prove that REUSE / EXTEND / CONFIGURE
cannot solve the need - the ten questions from the GPT conversation
(theme C): (1) Existing Search (2) Semantic Difference (3) Behavioral
Difference (4) Lifecycle (5) Permission (6) State (7) Contract (8) Why
Variant-Config-Composition Cannot Solve (9) Duplication Risk (10) the
REUSE-EXTEND-NEW conclusion.

Machine-checkable parts run as deterministic checks (the rest stays a
human/semantic call and is never fabricated by this script):

- existing search (Q1): exact id match plus keyword matching (shared ASCII
  tokens len>=3 or shared CJK 2-grams) between the proposal's name+summary
  and every registered entity of the same dimension -> suspected duplicates
  are reported as ``similar_entities`` (over-triggering is by design: these
  are guidance rows, not verdicts);
- difference claims need evidence (Q2/Q3/Q5): an answer that is not NONE
  must cite real project files ({file, field, value}); a difference claim
  without evidence - or citing a file that does not exist - fails closed
  (anti-fabrication: the AI must not invent differences to pass the gate);
- duplication risk (Q9): generated per registry entry as the similarity
  rows themselves.

S1 interception (the exact scenario this gate exists for): the prototype
shows ``[新建]`` / ``[+]`` / ``[+新建]`` - three PRESENTATIONS of one
component - and the AI registers them as three components. When Semantic /
Behavioral / Permission are all NONE (or missing) and the machine found a
similar existing entity, the claimed NEW is DENIED with REUSE+VARIANT
guidance citing the most similar entity id. When the three answers are all
NONE but nothing similar exists, the machine cannot close the question:
UNCERTAIN_CONFIRM_REQUIRED (never a fabricated ALLOW).

Registries (opt-in by file existence):

- ``components`` dimension -> the EXISTING component-registry.yaml /
  pattern-registry.yaml (decision D7: components 引用现有 component-registry
  不重写; a missing component-registry fails closed because an unsearchable
  registry defeats Q1 - same fail-closed philosophy as COMPONENT-GAP);
- ``apis`` / ``domains`` / ``features`` / ``stores`` / ``permissions`` ->
  ``outputs/frontend/10_planned/entity-registry/<dimension>.yaml`` (F5). A
  proposal for a dimension whose registry file does not exist fails closed
  with build-the-registry-first guidance (D7: 未注册维度 fail).

Read-only: this gate never writes. Output is JSON on stdout:
``{ok, decision, reasons[], similar_entities[], ...}`` with decision
ALLOW_NEW | DENIED_REUSE_VARIANT | UNCERTAIN_CONFIRM_REQUIRED; exit 0 = ok
(ALLOW_NEW or UNCERTAIN), 1 = DENIED or fail-closed error.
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
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

# Force UTF-8 stdout/stderr on Windows so Chinese guidance survives piped
# runs (same pattern as evaluate_existing_truth.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

PLANNED_ROOT = "outputs/frontend/10_planned"
ENTITY_REGISTRY_DIR = f"{PLANNED_ROOT}/entity-registry"
COMPONENT_REGISTRY_PATH = f"{PLANNED_ROOT}/component-registry.yaml"
PATTERN_REGISTRY_PATH = f"{PLANNED_ROOT}/pattern-registry.yaml"

FILE_DIMENSIONS = ("apis", "domains", "features", "stores", "permissions")
DIMENSIONS = FILE_DIMENSIONS + ("components",)
LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")

# The ten questions (⑩ is the conclusion field, not an answer row).
QUESTION_IDS = (
    "existing_search",
    "semantic_difference",
    "behavioral_difference",
    "lifecycle",
    "permission",
    "state",
    "contract",
    "why_variant_config_composition_insufficient",
    "duplication_risk",
)
# Q2/Q3/Q5: the difference claims the S1 interception reasons over.
DIFFERENCE_QUESTIONS = ("semantic_difference", "behavioral_difference", "permission")
CONCLUSIONS = ("REUSE", "EXTEND", "CONFIGURE", "NEW")

ALLOW_NEW = "ALLOW_NEW"
DENIED_REUSE_VARIANT = "DENIED_REUSE_VARIANT"
UNCERTAIN_CONFIRM_REQUIRED = "UNCERTAIN_CONFIRM_REQUIRED"

# Answer strings that mean "no difference" for the difference questions.
_NONE_ANSWERS = frozenset({"", "none", "无", "无差异", "n/a", "na", "not-applicable"})

_ASCII_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[一-鿿]+")
_SAFE_RELATIVE_BAD = re.compile(r"^[A-Za-z]:")


class NewEntityError(ValueError):
    """Raised when the proposal cannot be evaluated (fail-closed)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _load_document(path: Path) -> Any:
    """Load a JSON/YAML document; JSON first (canonical), YAML fallback."""
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return yaml.safe_load(text)


def _rel(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative.replace("\\", "/")).parts)


def _is_safe_relative(value: str) -> bool:
    pure = PurePosixPath(value.replace("\\", "/"))
    return (
        not pure.is_absolute()
        and not _SAFE_RELATIVE_BAD.match(value)
        and all(part not in {"", ".", ".."} for part in pure.parts)
        and bool(pure.parts)
    )


def _is_none_answer(value: Any) -> bool:
    return not isinstance(value, str) or value.strip().lower() in _NONE_ANSWERS


def _ascii_tokens(text: str) -> set[str]:
    lowered = (text or "").lower()
    return {token for token in _ASCII_TOKEN_RE.findall(lowered) if len(token) >= 3}


def _cjk_bigrams(text: str) -> set[str]:
    grams: set[str] = set()
    for run in _CJK_RUN_RE.findall(text or ""):
        for index in range(len(run) - 1):
            grams.add(run[index : index + 2])
    return grams


def _shared_keywords(left: str, right: str) -> set[str]:
    """Shared significant keywords: ASCII tokens (len>=3) or CJK 2-grams.

    Deterministic substring-free matching for mixed zh/en text. Over-triggering
    is acceptable (these feed guidance rows, never a verdict on their own).
    """
    return (_ascii_tokens(left) & _ascii_tokens(right)) | (
        _cjk_bigrams(left) & _cjk_bigrams(right)
    )


# ---------------------------------------------------------------------------
# registry loading (per dimension)
# ---------------------------------------------------------------------------

def _entity_rows_from_file_dim(root: Path, dimension: str) -> list[dict[str, Any]]:
    registry_rel = f"{ENTITY_REGISTRY_DIR}/{dimension}.yaml"
    path = _rel(root, registry_rel)
    if not path.is_file():
        raise NewEntityError(
            f"维度 {dimension!r} 的 entity-registry 不存在（{registry_rel}）——"
            "未注册维度 fail-closed（D7）：先创建该 registry 文件"
            f"（document_type=entity-registry, dimension={dimension}，"
            "schema: references/schemas/entity-registry.schema.json）再提交新实体提案"
        )
    try:
        document = _load_document(path)
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise NewEntityError(f"无法解析 {registry_rel}: {exc}") from exc
    if not isinstance(document, dict):
        raise NewEntityError(f"{registry_rel} 根节点必须是对象")
    rows: list[dict[str, Any]] = []
    for entry in document.get("entities", []) or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        rows.append({
            "id": entry["id"],
            "name": str(entry.get("name") or ""),
            "summary": str(entry.get("summary") or ""),
            "registry": registry_rel,
            "text": " ".join(
                str(entry.get(field) or "") for field in ("id", "name", "summary")
            ),
        })
    return rows


def _entity_rows_from_components(root: Path) -> list[dict[str, Any]]:
    component_path = _rel(root, COMPONENT_REGISTRY_PATH)
    if not component_path.is_file() and not _rel(root, PATTERN_REGISTRY_PATH).is_file():
        raise NewEntityError(
            f"components 维度需要 component-registry（{COMPONENT_REGISTRY_PATH}，"
            "components 引用现有 component-registry 不重写，D7）——registry 不存在时"
            "无法执行十问之①现有实体搜索，fail-closed；先经 "
            "compile_frontend_governance_factsources.py --confirm 建立 registry"
        )
    rows: list[dict[str, Any]] = []
    if component_path.is_file():
        try:
            registry = _load_document(component_path)
        except (OSError, yaml.YAMLError, UnicodeError) as exc:
            raise NewEntityError(f"无法解析 {COMPONENT_REGISTRY_PATH}: {exc}") from exc
        if isinstance(registry, dict):
            for component in registry.get("components", []) or []:
                if not isinstance(component, dict) or not isinstance(component.get("capability_id"), str):
                    continue
                names = [str(component.get("name_zh") or ""), str(component.get("summary") or "")]
                canonical = component.get("canonical_implementation")
                if isinstance(canonical, dict):
                    names.append(str(canonical.get("component") or ""))
                for implementation in component.get("implementations", []) or []:
                    if isinstance(implementation, dict):
                        names.append(str(implementation.get("component") or ""))
                rows.append({
                    "id": component["capability_id"],
                    "name": str(component.get("name_zh") or ""),
                    "summary": str(component.get("summary") or ""),
                    "registry": COMPONENT_REGISTRY_PATH,
                    "text": " ".join([component["capability_id"], *names]),
                })
    pattern_path = _rel(root, PATTERN_REGISTRY_PATH)
    if pattern_path.is_file():
        try:
            registry = _load_document(pattern_path)
        except (OSError, yaml.YAMLError, UnicodeError) as exc:
            raise NewEntityError(f"无法解析 {PATTERN_REGISTRY_PATH}: {exc}") from exc
        if isinstance(registry, dict):
            for pattern in registry.get("patterns", []) or []:
                if not isinstance(pattern, dict) or not isinstance(pattern.get("id"), str):
                    continue
                rows.append({
                    "id": pattern["id"],
                    "name": str(pattern.get("name_zh") or ""),
                    "summary": str(pattern.get("summary") or ""),
                    "registry": PATTERN_REGISTRY_PATH,
                    "text": " ".join(
                        str(pattern.get(field) or "") for field in ("id", "name_zh", "summary")
                    ),
                })
    return rows


def load_entity_rows(root: Path, dimension: str) -> list[dict[str, Any]]:
    """Load the searchable entity rows for a dimension (fail-closed)."""
    if dimension == "components":
        return _entity_rows_from_components(root)
    if dimension in FILE_DIMENSIONS:
        return _entity_rows_from_file_dim(root, dimension)
    raise NewEntityError(
        f"未知维度 {dimension!r}（合法值: {list(DIMENSIONS)}）"
    )


# ---------------------------------------------------------------------------
# existing search (Q1) + duplication risk (Q9)
# ---------------------------------------------------------------------------

def search_similar_entities(
    rows: list[dict[str, Any]], proposal_id: str, proposal_text: str
) -> list[dict[str, Any]]:
    """Return suspected-duplicate rows: exact id match or >= 2 shared keywords.

    A SINGLE shared keyword is domain vocabulary (订单/页面/报表 appear in
    every entity of a domain), not entity identity - only two or more shared
    significant keywords (ASCII tokens len>=3 or CJK 2-grams) indicate real
    semantic overlap. Exact id always matches. Sorted by (-score, id) so the
    FIRST row is the most similar entity the DENIED guidance cites.
    Over-triggering beyond that is acceptable: these feed guidance rows and
    the S1 DENIED decision, never an ALLOW on their own.
    """
    similar: list[dict[str, Any]] = []
    for row in rows:
        if row["id"] == proposal_id:
            similar.append({
                "id": row["id"], "name": row["name"], "registry": row["registry"],
                "matched_on": "id", "shared": [proposal_id], "score": 1000,
            })
            continue
        shared = sorted(_shared_keywords(row["text"], proposal_text))
        if len(shared) >= 2:
            similar.append({
                "id": row["id"], "name": row["name"], "registry": row["registry"],
                "matched_on": "keywords", "shared": shared, "score": len(shared),
            })
    return sorted(similar, key=lambda item: (-item["score"], item["id"]))


# ---------------------------------------------------------------------------
# proposal validation
# ---------------------------------------------------------------------------

def _answer_map(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    answers: dict[str, dict[str, Any]] = {}
    for row in record.get("answers", []) or []:
        if isinstance(row, dict) and isinstance(row.get("question"), str):
            answers.setdefault(row["question"], row)
    return answers


def _validate_evidence(root: Path, answer: dict[str, Any], question: str) -> list[str]:
    """Fail-closed evidence checks for a difference claim (anti-fabrication)."""
    errors: list[str] = []
    evidence = answer.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        errors.append(
            f"十问[{question}] 声明了差异（answer={answer.get('answer')!r}）但缺 evidence 引用"
            "——无证据的差异声明按编造处理，fail-closed（防 AI 编差异骗过门禁）"
        )
        return errors
    for position, item in enumerate(evidence):
        if not isinstance(item, dict):
            errors.append(f"十问[{question}].evidence[{position}] 必须是对象")
            continue
        for key in ("file", "field"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                errors.append(f"十问[{question}].evidence[{position}].{key} 必须非空")
        if "value" not in item:
            errors.append(f"十问[{question}].evidence[{position}] 缺 value")
        file_value = item.get("file")
        if isinstance(file_value, str) and file_value.strip():
            if not _is_safe_relative(file_value):
                errors.append(
                    f"十问[{question}].evidence[{position}].file 含不安全路径: {file_value!r}"
                )
            elif not _rel(root, file_value).is_file():
                errors.append(
                    f"十问[{question}].evidence[{position}].file 不存在于项目内: {file_value!r}"
                    "（凭空差异，fail-closed）"
                )
    return errors


def _parse_proposal(raw: Any, proposal_path: Path | str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise NewEntityError(f"提案必须是对象: {proposal_path}")
    dimension = raw.get("dimension")
    if dimension not in DIMENSIONS:
        raise NewEntityError(
            f"提案 dimension {dimension!r} 非法（合法值: {list(DIMENSIONS)}）"
        )
    for field in ("id", "name", "summary"):
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise NewEntityError(f"提案缺非空 {field!r}")
    record = raw.get("ten_question_record")
    if not isinstance(record, dict):
        raise NewEntityError(
            "提案缺 ten_question_record——新建实体必带十问完整答案"
            "（十问逐条 + evidence 引用 + 结论 REUSE/EXTEND/CONFIGURE/NEW）"
        )
    if record.get("conclusion") not in CONCLUSIONS:
        raise NewEntityError(
            f"ten_question_record.conclusion {record.get('conclusion')!r} 非法"
            f"（合法值: {list(CONCLUSIONS)}）"
        )
    for row in record.get("answers", []) or []:
        if not isinstance(row, dict) or row.get("question") not in QUESTION_IDS:
            raise NewEntityError(
                f"十问 answer 行非法: {row!r}（question 必须是 {list(QUESTION_IDS)} 之一）"
            )
    lane = raw.get("owner_lane")
    if lane is not None and lane not in LANES:
        raise NewEntityError(f"提案 owner_lane {lane!r} 非法（合法值: {list(LANES)}）")
    return raw


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def evaluate_proposal(root: Path, proposal_path: Path) -> dict[str, Any]:
    """Run the New Entity Gate over one proposal. Read-only; never raises for
    decision outcomes (decisions come back in the payload), raises
    NewEntityError only for fail-closed input problems."""
    try:
        raw = _load_document(proposal_path)
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise NewEntityError(f"无法解析提案 {proposal_path}: {exc}") from exc
    return evaluate_proposal_document(root, raw, label=proposal_path)


def evaluate_proposal_document(
    root: Path,
    raw: Any,
    *,
    label: Path | str = "<proposal>",
    exclude_ids: frozenset[str] | set[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """The New Entity Gate over an in-memory proposal (P3-2).

    ``exclude_ids`` removes registry rows from the existing search -- used when
    replaying the record of an entity that is already registered, so it is not
    found as its own duplicate.
    """
    root = root.resolve()
    proposal = _parse_proposal(raw, label)

    dimension = str(proposal["dimension"])
    entity_id = str(proposal["id"])
    record = proposal["ten_question_record"]
    answers = _answer_map(record)
    proposal_text = " ".join(
        str(proposal[field]) for field in ("id", "name", "summary")
    )

    # Q1 existing search + Q9 duplication risk (same similarity rows).
    rows = [row for row in load_entity_rows(root, dimension) if row["id"] not in set(exclude_ids)]
    similar = search_similar_entities(rows, entity_id, proposal_text)

    # Evidence fail-closed checks: every difference claim needs real evidence.
    errors: list[str] = []
    claimed_differences: list[str] = []
    for question in DIFFERENCE_QUESTIONS:
        answer = answers.get(question)
        if answer is None or _is_none_answer(answer.get("answer")):
            continue  # NONE (or missing -> treated as NONE, S1 rule)
        claimed_differences.append(question)
        errors.extend(_validate_evidence(root, answer, question))
    # Evidence that IS present on any answer must still cite real files.
    for question, answer in sorted(answers.items()):
        if question in DIFFERENCE_QUESTIONS and question in claimed_differences:
            continue  # already validated above
        evidence = answer.get("evidence")
        if isinstance(evidence, list) and evidence:
            errors.extend(_validate_evidence(root, answer, question))
    if errors:
        # Fail-closed: cannot evaluate a proposal resting on fabricated
        # differences. ok:false, no decision.
        return {
            "ok": False,
            "decision": None,
            "dimension": dimension,
            "id": entity_id,
            "reasons": errors,
            "similar_entities": similar,
        }

    missing = [question for question in QUESTION_IDS if question not in answers]
    reasons: list[str] = []
    if missing:
        reasons.append(
            "十问不完整（缺 " + ", ".join(missing) + " 的答案行；登记时须补全十问记录）"
        )
    for row in similar:
        reasons.append(
            f"重复风险(⑨): 与 {row['id']}（{row['name']}，{row['registry']}）"
            f"按 {row['matched_on']} 命中共享关键词 {row['shared']}"
        )

    conclusion = str(record["conclusion"])
    if conclusion in ("REUSE", "EXTEND", "CONFIGURE"):
        reasons.append(
            f"提案结论本身已是 {conclusion}（非 NEW）——不构成新实体，按既有实体{conclusion}"
        )
        return _decide(
            root, dimension, entity_id, DENIED_REUSE_VARIANT, reasons, similar,
            guidance=(
                f"复用/扩展/配置既有实体（结论 {conclusion}）；最相似: "
                + _cite(similar, rows)
            ),
        )

    # conclusion == NEW: adjudicate.
    if any(row["matched_on"] == "id" for row in similar):
        return _decide(
            root, dimension, entity_id, DENIED_REUSE_VARIANT, reasons, similar,
            guidance=(
                f"id {entity_id!r} 已登记于同维度 registry——直接复用该实体，"
                "不得重复登记（Component Identity ≠ Visual Representation）"
            ),
        )
    if claimed_differences:
        reasons.append(
            "已声明带 evidence 的实质差异（" + ", ".join(claimed_differences) + "）"
            "——机器无法否定差异声明（证据文件已核存在），差异是否成立留人工复核"
        )
        return _decide(
            root, dimension, entity_id, ALLOW_NEW, reasons, similar,
            guidance=(
                "ALLOW_NEW：十问差异声明均带真实 evidence，通过 New Entity Gate；"
                "登记时 created_via=new_entity_gate 并附完整 ten_question_record"
            ),
        )
    if similar:
        # S1 interception: all three difference answers NONE + a similar
        # existing entity -> NEW denied -> REUSE + VARIANT.
        reasons.append(
            "S1 拦截：Semantic/Behavioral/Permission 三问答全 NONE（或缺失）且无任何"
            "差异 evidence——仅 Presentation 差异不构成新实体（[新建]/[+]/[+新建] 是同一"
            "组件的三种表现，不是三个组件）"
        )
        return _decide(
            root, dimension, entity_id, DENIED_REUSE_VARIANT, reasons, similar,
            guidance=(
                f"NEW=DENIED → REUSE+VARIANT：复用最相似既有实体 "
                f"{_cite(similar, rows)}，以 variant/config（VARIANT 变体/配置）表达"
                "表现差异；确有实质差异时重提十问（②③⑤ 带 evidence）"
            ),
        )
    reasons.append(
        "三问答全 NONE 且 registry 内无可比实体——机器无法闭合「NEW 是否成立」，"
        "禁止猜（UNCERTAIN + TODO_CONFIRM）"
    )
    return _decide(
        root, dimension, entity_id, UNCERTAIN_CONFIRM_REQUIRED, reasons, similar,
        guidance=(
            "UNCERTAIN_CONFIRM_REQUIRED：由 lane owner 人工确认（确认 NEW 时补十问"
            "差异证据重提；确认复用时走 REUSE+VARIANT）"
        ),
    )


def _gate_created_rows(root: Path) -> list[tuple[str, str, dict[str, Any]]]:
    """``(dimension, registry path, row)`` for every entity registered through the gate."""

    found: list[tuple[str, str, dict[str, Any]]] = []
    for dimension in FILE_DIMENSIONS:
        relative = f"{ENTITY_REGISTRY_DIR}/{dimension}.yaml"
        path = _rel(root, relative)
        if not path.is_file():
            continue
        try:
            document = _load_document(path)
        except (OSError, yaml.YAMLError, UnicodeError):
            continue
        for entry in (document.get("entities") or []) if isinstance(document, dict) else []:
            if isinstance(entry, dict) and entry.get("created_via") == "new_entity_gate":
                found.append((dimension, relative, entry))
    component_path = _rel(root, COMPONENT_REGISTRY_PATH)
    if component_path.is_file():
        try:
            registry = _load_document(component_path)
        except (OSError, yaml.YAMLError, UnicodeError):
            registry = None
        for entry in (registry.get("components") or []) if isinstance(registry, dict) else []:
            if isinstance(entry, dict) and entry.get("created_via") == "new_entity_gate":
                found.append(("components", COMPONENT_REGISTRY_PATH, entry))
    return found


def gate_created_entity_ids(root: Path) -> list[str]:
    return sorted(
        str(row.get("id") or row.get("capability_id") or "?") for _dimension, _path, row in _gate_created_rows(root)
    )


def audit_registered_entities(root: Path) -> list[str]:
    """Replay the ten-question evidence of every entity registered through the gate (P3-2).

    A row with ``created_via: new_entity_gate`` must still carry its
    ``ten_question_record``, conclude ``NEW``, and every evidence reference
    must still resolve to a real project file.  The existing search excludes
    the row itself.  Decisions that only depend on rows registered later (a
    newer similar entity) are not re-litigated here.
    """

    root = root.resolve()
    errors: list[str] = []
    for dimension, relative, row in _gate_created_rows(root):
        identity = str(row.get("id") or row.get("capability_id") or "?")
        where = f"{relative}: 实体 {identity}（created_via=new_entity_gate）"
        record = row.get("ten_question_record")
        if not isinstance(record, dict):
            errors.append(f"{where} 缺 ten_question_record——经 New Entity Gate 登记的实体必须保留十问记录")
            continue
        if record.get("conclusion") != "NEW":
            errors.append(f"{where} 的十问结论为 {record.get('conclusion')!r}，不是 NEW——应复用/扩展既有实体")
            continue
        proposal = {
            "dimension": dimension,
            "id": identity,
            "name": str(row.get("name") or row.get("name_zh") or identity),
            "summary": str(row.get("summary") or row.get("name") or row.get("name_zh") or identity),
            "ten_question_record": record,
        }
        try:
            outcome = evaluate_proposal_document(root, proposal, label=where, exclude_ids={identity})
        except NewEntityError as exc:
            errors.append(f"{where} 十问记录不可重放: {exc}")
            continue
        if not outcome.get("ok"):
            errors.extend(f"{where} 十问证据重放失败: {reason}" for reason in outcome.get("reasons", []))
    return errors


def _cite(similar: list[dict[str, Any]], rows: list[dict[str, Any]]) -> str:
    if similar:
        top = similar[0]
        return f"{top['id']}（{top['name'] or top['id']}，{top['registry']}）"
    if rows:
        first = sorted(rows, key=lambda row: row["id"])[0]
        return f"{first['id']}（{first['registry']}）"
    return "（该维度 registry 为空）"


def _decide(
    root: Path, dimension: str, entity_id: str, decision: str,
    reasons: list[str], similar: list[dict[str, Any]], guidance: str,
) -> dict[str, Any]:
    return {
        "ok": True,
        "decision": decision,
        "dimension": dimension,
        "id": entity_id,
        "reasons": reasons,
        "similar_entities": similar,
        "guidance": guidance,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--proposal", type=Path, required=True,
        help="新实体提案文件（JSON/YAML：dimension/id/name/summary + ten_question_record）",
    )
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        proposal_path = args.proposal
        if not proposal_path.is_absolute():
            proposal_path = root / proposal_path
        result = evaluate_proposal(root, proposal_path)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        if not result["ok"] or result["decision"] == DENIED_REUSE_VARIANT:
            return 1
        return 0
    except (NewEntityError, OSError, ValueError) as exc:
        print(json.dumps(
            {"ok": False, "decision": None, "reasons": [str(exc)], "similar_entities": []},
            ensure_ascii=False, indent=2, sort_keys=True,
        ), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
