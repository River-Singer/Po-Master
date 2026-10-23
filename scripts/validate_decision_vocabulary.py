#!/usr/bin/env python3
"""Fail-closed validator for the governance decision vocabulary (factsource F1).

Checks (all read-only, fail-closed):
- the five decision states are complete, their meaning fields are non-empty, and
  each state's ``document_mutation`` / ``development`` pair matches the PRD §1.1
  execution table (pinned below);
- ``noop_note`` exists only on SATISFIED (and is required there);
- the mapping table's three columns declare vocabularies that equal the REAL
  vocabularies of their source files (static sets below, each annotated with its
  source), every state is mapped in every column, mapped values stay inside the
  vocabulary, and ``no_equivalent`` cells are well-formed (``value: null`` +
  true + non-empty note);
- the three load-bearing receipt pairings match PRD §1.1.1;
- the orthogonality section exists and lists all six maintain admission
  classes (source: pomaster_transaction.py::classify_maintenance_admission).

Output is JSON ``{"ok": bool, "errors": [...]}``; exit code 0 = ok, 1 = failed.
``--check`` is an explicit alias for the default behaviour (validation is the
only mode; this script never writes).
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
DEFAULT_REGISTRY = PACKAGE_ROOT / "references" / "decision-vocabulary.yaml"

DECISION_STATES = ("SATISFIED", "GAP", "CONFLICT", "UNCERTAIN", "EVOLUTION_REQUIRED")
DOCUMENT_MUTATION_VALUES = frozenset({"DENIED", "LIMITED", "GOVERNANCE", "ACR-route"})
DEVELOPMENT_VALUES = frozenset({"ALLOWED", "BLOCKED"})
# PRD §1.1 执行表（.trellis/tasks/08-23-governance-kernel-evolution/prd.md 第 1.1 节）。
EXPECTED_STATE_CONTRACT = {
    "SATISFIED": {"document_mutation": "DENIED", "development": "ALLOWED"},
    "GAP": {"document_mutation": "LIMITED", "development": "BLOCKED"},
    "CONFLICT": {"document_mutation": "GOVERNANCE", "development": "BLOCKED"},
    "UNCERTAIN": {"document_mutation": "DENIED", "development": "BLOCKED"},
    "EVOLUTION_REQUIRED": {"document_mutation": "ACR-route", "development": "BLOCKED"},
}
STATE_ALLOWED_KEYS = frozenset(
    {"meaning", "document_mutation", "development", "development_note", "mutation_note", "noop_note"}
)
MAPPING_COLUMNS = ("gap_checklist", "page_readiness", "maintain_receipt")

# ---- 真实词汇静态集（值集来源逐一注明，与来源文件枚举保持同步） -----------------
# gap-checklist 状态枚举：components/what-frontend-coding-should-do/references/
# schemas/document-contracts.json 的 frontend-gap-checklist items[].status。
GAP_CHECKLIST_STATUSES = frozenset({"filled", "not_filled", "na"})
# page-readiness 维度三态：components/what-frontend-coding-should-do/scripts/
# compile_frontend_page_spec.py::_derive_readiness（bool|null；null=未采纳/不适用）。
PAGE_READINESS_DIMENSION_VALUES = frozenset({True, False, None})
# 页级 status：同文件 _READY_STATUSES = {READY, CONDITIONAL}，初始态 DRAFT。
PAGE_READINESS_PAGE_STATUSES = frozenset({"READY", "CONDITIONAL", "DRAFT"})
# maintain receipt decision 四值：components/what-bp-should-do/original/scripts/
# emit_bp_maintenance_receipt.py 的 --decision choices；语义契约见
# pomaster/references/maintenance-contract.md。
RECEIPT_DECISIONS = frozenset({"changed", "already_current", "no_relevant_impact", "blocked"})
# maintain admission 六分类：pomaster/scripts/pomaster_transaction.py::
# classify_maintenance_admission（evidence-advance 由合法推进契约 legal_advance.py 判定）；
# initial-publish 为 BP 首次发布 genesis；pomaster/references/maintenance-contract.md。
ADMISSION_CLASSES = frozenset({
    "provenance-advance", "rebind", "takeover", "legacy-baseline-observed",
    "evidence-advance", "initial-publish",
})

# PRD §1.1.1 映射表中 maintain receipt 列的三条承载性配对（PR-5 投影依赖）。
EXPECTED_RECEIPT_PAIRINGS = {
    "SATISFIED": ["already_current"],
    "GAP": ["changed"],
    "CONFLICT": ["blocked"],
}

REGISTRY_TOP_KEYS = frozenset(
    {"document_type", "schema_version", "description", "decision_states", "mapping", "orthogonality"}
)


def _load_yaml(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        return None, f"cannot load registry {path}: {exc}"
    if not isinstance(data, dict):
        return None, f"registry {path} is not a YAML mapping"
    return data, None


def _non_empty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_states(states: Any, errors: list[str]) -> None:
    if not isinstance(states, dict):
        errors.append("decision_states must be a mapping")
        return
    for state in DECISION_STATES:
        if state not in states:
            errors.append(f"decision_states missing state: {state}")
    for state, definition in states.items():
        if state not in DECISION_STATES:
            errors.append(f"decision_states has unknown state: {state}")
            continue
        if not isinstance(definition, dict):
            errors.append(f"decision_states.{state} must be a mapping")
            continue
        for key in definition:
            if key not in STATE_ALLOWED_KEYS:
                errors.append(f"decision_states.{state} has unknown key: {key}")
        if not _non_empty(definition.get("meaning")):
            errors.append(f"decision_states.{state}.meaning must be non-empty")
        mutation = definition.get("document_mutation")
        if mutation not in DOCUMENT_MUTATION_VALUES:
            errors.append(
                f"decision_states.{state}.document_mutation must be one of "
                f"{sorted(DOCUMENT_MUTATION_VALUES)}, got {mutation!r}"
            )
        development = definition.get("development")
        if development not in DEVELOPMENT_VALUES:
            errors.append(
                f"decision_states.{state}.development must be one of "
                f"{sorted(DEVELOPMENT_VALUES)}, got {development!r}"
            )
        expected = EXPECTED_STATE_CONTRACT[state]
        if mutation != expected["document_mutation"]:
            errors.append(
                f"decision_states.{state}.document_mutation must be "
                f"{expected['document_mutation']} (PRD §1.1 execution table), got {mutation!r}"
            )
        if development != expected["development"]:
            errors.append(
                f"decision_states.{state}.development must be "
                f"{expected['development']} (PRD §1.1 execution table), got {development!r}"
            )
        if state == "SATISFIED":
            if not _non_empty(definition.get("noop_note")):
                errors.append("decision_states.SATISFIED.noop_note is required (NO-OP is a first-class success)")
        elif "noop_note" in definition:
            errors.append(f"decision_states.{state} must not carry noop_note (SATISFIED only)")


def _declared_vocab(column: dict[str, Any], key: str) -> list[Any] | None:
    value = column.get(key)
    if isinstance(value, list):
        return value
    return None


def _check_mapping_cell(
    column_name: str,
    state: str,
    cell: Any,
    vocabulary: frozenset,
    page_statuses: frozenset | None,
    errors: list[str],
) -> None:
    where = f"mapping.{column_name}.by_state.{state}"
    if not isinstance(cell, dict):
        errors.append(f"{where} must be a mapping")
        return
    no_equivalent = cell.get("no_equivalent")
    if no_equivalent is True:
        if cell.get("value") is not None:
            errors.append(f"{where}: no_equivalent cell must declare value: null")
        if not _non_empty(cell.get("note")):
            errors.append(f"{where}: no_equivalent cell requires a non-empty note")
        if "values" in cell:
            errors.append(f"{where}: no_equivalent cell must not also declare values")
        return
    if no_equivalent is not None and no_equivalent is not False:
        errors.append(f"{where}: no_equivalent must be a boolean")
        return
    values = cell.get("values")
    if not isinstance(values, list) or not values:
        errors.append(f"{where}: non-no_equivalent cell requires a non-empty values list")
        return
    for value in values:
        if value not in vocabulary:
            errors.append(
                f"{where}: value {value!r} is not a real {column_name} vocabulary word "
                f"(allowed: {sorted(vocabulary, key=repr)})"
            )
    if not _non_empty(cell.get("condition")):
        errors.append(f"{where}: non-no_equivalent cell requires a non-empty condition")
    if page_statuses is not None and "page_statuses" in cell:
        declared_pages = cell.get("page_statuses")
        if not isinstance(declared_pages, list) or not declared_pages:
            errors.append(f"{where}: page_statuses must be a non-empty list")
        else:
            for value in declared_pages:
                if value not in page_statuses:
                    errors.append(f"{where}: page status {value!r} is not a real page status word")


def _check_mapping(mapping: Any, errors: list[str]) -> None:
    if not isinstance(mapping, dict):
        errors.append("mapping must be a mapping")
        return
    for column in MAPPING_COLUMNS:
        if column not in mapping:
            errors.append(f"mapping missing column: {column}")
    for column_name, column in mapping.items():
        if column_name not in MAPPING_COLUMNS:
            errors.append(f"mapping has unknown column: {column_name}")
            continue
        if not isinstance(column, dict):
            errors.append(f"mapping.{column_name} must be a mapping")
            continue
        sources = column.get("source_files")
        if not isinstance(sources, list) or not sources or not all(_non_empty(s) for s in sources):
            errors.append(f"mapping.{column_name}.source_files must be a non-empty list of file references")

        if column_name == "gap_checklist":
            declared = _declared_vocab(column, "vocabulary")
            if declared is None or set(declared) != set(GAP_CHECKLIST_STATUSES):
                errors.append(
                    f"mapping.{column_name}.vocabulary must equal the real gap-checklist enum "
                    f"{sorted(GAP_CHECKLIST_STATUSES)} (source: document-contracts.json)"
                )
            vocabulary: frozenset = GAP_CHECKLIST_STATUSES
            page_statuses: frozenset | None = None
        elif column_name == "page_readiness":
            declared = _declared_vocab(column, "dimension_vocabulary")
            if declared is None or set(declared) != set(PAGE_READINESS_DIMENSION_VALUES):
                errors.append(
                    f"mapping.{column_name}.dimension_vocabulary must equal the real three-state "
                    "bool|null set {true, false, null} (source: compile_frontend_page_spec.py)"
                )
            declared_pages = _declared_vocab(column, "page_status_vocabulary")
            if declared_pages is None or set(declared_pages) != set(PAGE_READINESS_PAGE_STATUSES):
                errors.append(
                    f"mapping.{column_name}.page_status_vocabulary must equal "
                    f"{sorted(PAGE_READINESS_PAGE_STATUSES)} (source: compile_frontend_page_spec.py)"
                )
            vocabulary = PAGE_READINESS_DIMENSION_VALUES
            page_statuses = PAGE_READINESS_PAGE_STATUSES
        else:
            declared = _declared_vocab(column, "vocabulary")
            if declared is None or set(declared) != set(RECEIPT_DECISIONS):
                errors.append(
                    f"mapping.{column_name}.vocabulary must equal the real receipt decision enum "
                    f"{sorted(RECEIPT_DECISIONS)} (source: emit_bp_maintenance_receipt.py)"
                )
            vocabulary = RECEIPT_DECISIONS
            page_statuses = None

        by_state = column.get("by_state")
        if not isinstance(by_state, dict):
            errors.append(f"mapping.{column_name}.by_state must be a mapping covering all five states")
            continue
        for state in DECISION_STATES:
            if state not in by_state:
                errors.append(f"mapping.{column_name}.by_state missing state: {state}")
                continue
            _check_mapping_cell(column_name, state, by_state[state], vocabulary, page_statuses, errors)

        if column_name == "maintain_receipt":
            for state, expected_values in EXPECTED_RECEIPT_PAIRINGS.items():
                cell = by_state.get(state)
                if isinstance(cell, dict) and cell.get("values") != expected_values:
                    errors.append(
                        f"mapping.{column_name}.by_state.{state}.values must be {expected_values} "
                        "(PRD §1.1.1 mapping table)"
                    )
        else:
            satisfied = by_state.get("SATISFIED")
            if isinstance(satisfied, dict) and satisfied.get("no_equivalent") is True:
                errors.append(
                    f"mapping.{column_name}.by_state.SATISFIED must not be no_equivalent "
                    "(SATISFIED must be expressible in every existing classification)"
                )


def _check_orthogonality(orthogonality: Any, errors: list[str]) -> None:
    if not isinstance(orthogonality, dict):
        errors.append("orthogonality section is required and must be a mapping")
        return
    if not _non_empty(orthogonality.get("statement")):
        errors.append("orthogonality.statement must be non-empty")
    if orthogonality.get("merge_forbidden") is not True:
        errors.append("orthogonality.merge_forbidden must be true (admission and five states must not merge)")
    decision_points = orthogonality.get("decision_points")
    if not isinstance(decision_points, dict):
        errors.append("orthogonality.decision_points must be a mapping")
    else:
        for point in ("five_state_decision", "maintain_admission", "receipt_decision"):
            if not _non_empty(decision_points.get(point)):
                errors.append(f"orthogonality.decision_points.{point} must be non-empty")
    classes = orthogonality.get("admission_classes")
    if not isinstance(classes, list) or not classes:
        errors.append("orthogonality.admission_classes must be a non-empty list")
        return
    ids: set[str] = set()
    for entry in classes:
        if not isinstance(entry, dict):
            errors.append("orthogonality.admission_classes entries must be mappings with id + meaning")
            continue
        entry_id = entry.get("id")
        if not isinstance(entry_id, str):
            errors.append("orthogonality.admission_classes entry missing id")
            continue
        ids.add(entry_id)
        if entry_id not in ADMISSION_CLASSES:
            errors.append(f"orthogonality.admission_classes has unknown admission class: {entry_id}")
        if not _non_empty(entry.get("meaning")):
            errors.append(f"orthogonality.admission_classes[{entry_id}].meaning must be non-empty")
    for missing in sorted(ADMISSION_CLASSES - ids):
        errors.append(f"orthogonality.admission_classes missing admission class: {missing}")
    aliases = orthogonality.get("admission_aliases", {})
    if not isinstance(aliases, dict):
        errors.append("orthogonality.admission_aliases must be a mapping of legacy type -> admission class")
        return
    for alias, target in aliases.items():
        if not isinstance(alias, str) or not alias:
            errors.append("orthogonality.admission_aliases keys must be non-empty strings")
        elif alias in ADMISSION_CLASSES:
            errors.append(f"orthogonality.admission_aliases must not shadow a formal class: {alias}")
        if target not in ids:
            errors.append(f"orthogonality.admission_aliases[{alias}] targets unknown admission class: {target}")


def validate_decision_vocabulary(registry_path: Path | str = DEFAULT_REGISTRY) -> dict[str, Any]:
    """Validate the decision vocabulary registry. Read-only; returns the JSON report dict."""
    registry_path = Path(registry_path)
    report: dict[str, Any] = {"registry": str(registry_path), "checks": {}}

    registry, load_error = _load_yaml(registry_path)
    if load_error:
        return {"ok": False, "errors": [load_error], **report}

    errors: list[str] = []
    if registry.get("document_type") != "decision-vocabulary":
        errors.append("registry.document_type must be 'decision-vocabulary'")
    if registry.get("schema_version") != 1:
        errors.append("registry.schema_version must be 1")
    for key in registry:
        if key not in REGISTRY_TOP_KEYS:
            errors.append(f"unknown registry top-level key: {key}")

    _check_states(registry.get("decision_states"), errors)
    _check_mapping(registry.get("mapping"), errors)
    _check_orthogonality(registry.get("orthogonality"), errors)

    states = registry.get("decision_states")
    report["checks"] = {
        "state_count": len(states) if isinstance(states, dict) else 0,
        "mapping_columns": list(registry.get("mapping", {})) if isinstance(registry.get("mapping"), dict) else [],
        "admission_class_count": len(registry.get("orthogonality", {}).get("admission_classes", []))
        if isinstance(registry.get("orthogonality"), dict)
        else 0,
    }
    report["ok"] = not errors
    report["errors"] = errors
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY, help="path to decision-vocabulary.yaml")
    parser.add_argument(
        "--check",
        action="store_true",
        help="explicit alias for the default mode (validation is the only mode; the script never writes)",
    )
    args = parser.parse_args(argv)
    report = validate_decision_vocabulary(args.registry)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
