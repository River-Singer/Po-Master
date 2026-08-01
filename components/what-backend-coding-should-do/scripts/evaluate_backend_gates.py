#!/usr/bin/env python3
"""Evaluate PoMaster backend B0–B7 gates.

Reads backend planned/verified Markdown outputs and returns a fail-closed
gate report. Missing or malformed artifacts are reported as blockers rather
than silently skipped.

The evaluator is read-only: it never writes to the project tree.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable


from backend_guide_contract import (
    GUIDES,
    GuideContractError,
    compile_guide,
)


COMPONENT_ROOT = Path(__file__).resolve().parents[1]

BACKEND_PLANNED_DIR = "outputs/backend/10_planned"
BACKEND_VERIFIED_DIR = "outputs/backend/20_verified"
BACKEND_INPUT_DIR = "outputs/backend/00_input"

# Files required for each gate. Paths are repository-relative.
B0_FILES = [f"{BACKEND_INPUT_DIR}/bp-baseline-reference.md"]

B1_FILES = [
    f"{BACKEND_PLANNED_DIR}/00-lifecycle.md",
    f"{BACKEND_PLANNED_DIR}/01-architecture-decision.md",
    f"{BACKEND_PLANNED_DIR}/02-technology-baseline.md",
    f"{BACKEND_PLANNED_DIR}/03-system-deployment-topology.md",
    f"{BACKEND_PLANNED_DIR}/04-technical-assessment.md",
    f"{BACKEND_PLANNED_DIR}/05-domain-state-plan.md",
    f"{BACKEND_PLANNED_DIR}/06-api-contract-plan.md",
    f"{BACKEND_PLANNED_DIR}/07-database-schema-plan.md",
    f"{BACKEND_PLANNED_DIR}/08-transaction-concurrency-plan.md",
    f"{BACKEND_PLANNED_DIR}/10-security-permission-plan.md",
    f"{BACKEND_PLANNED_DIR}/12-test-acceptance-plan.md",
    f"{BACKEND_PLANNED_DIR}/13-release-rollback-plan.md",
]

B2_FILES = [
    f"{BACKEND_PLANNED_DIR}/14-implementation-slice-register.md",
    f"{BACKEND_PLANNED_DIR}/15-backend-decision-log.md",
]

B3_B7_FILES = [
    f"{BACKEND_VERIFIED_DIR}/00-verification-snapshot.md",
    f"{BACKEND_VERIFIED_DIR}/01-architecture-implementation-map.md",
    f"{BACKEND_VERIFIED_DIR}/02-code-anatomy.md",
    f"{BACKEND_VERIFIED_DIR}/03-api-implementation-map.md",
    f"{BACKEND_VERIFIED_DIR}/04-database-implementation-map.md",
    f"{BACKEND_VERIFIED_DIR}/05-runtime-deployment-map.md",
    f"{BACKEND_VERIFIED_DIR}/06-test-evidence.md",
    f"{BACKEND_VERIFIED_DIR}/07-drift-register.md",
]

STATUS_RE = re.compile(r"^- 状态：([A-Za-z_-]+)\s*$", re.MULTILINE)
PLACEHOLDER_RE = re.compile(r"待填写")


class GateEvalError(ValueError):
    """Raised when gate evaluation cannot proceed safely."""


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise GateEvalError(f"无法读取 {path}: {exc}") from exc


def _file_exists(root: Path, relative: str) -> bool:
    return (root / relative).is_file()


def _status(relative: str, text: str) -> str | None:
    statuses = STATUS_RE.findall(text)
    return statuses[0] if len(statuses) == 1 else None


def _is_effectively_placeholder(text: str) -> bool:
    """A document is still a placeholder if every non-empty table cell is 待填写."""
    # Verified outputs must be promoted to verified status to count as evidence.
    status_match = re.search(r'^- 状态：([A-Za-z_-]+)\s*$', text, re.MULTILINE)
    if status_match and status_match.group(1) == "unverified":
        return True

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return True
    # If there are meaningful sentences (lines ending with 。 or ？) besides status, it's not placeholder.
    meaningful = [line for line in lines if (line.endswith("。") or line.endswith("？") or line.endswith("；")) and "待填写" not in line]
    if meaningful:
        return False
    # Count table cells and 待填写 cells.
    cells: list[str] = []
    for line in lines:
        if line.startswith("|") and line.endswith("|"):
            cells.extend(part.strip() for part in line.split("|")[1:-1])
    filled = [cell for cell in cells if cell and cell != "待填写"]
    return not filled


def _check_files(root: Path, files: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Return (missing, placeholders, statuses) for a list of required files."""
    missing: list[str] = []
    placeholders: list[str] = []
    statuses: list[str] = []
    for relative in files:
        if not _file_exists(root, relative):
            missing.append(relative)
            continue
        text = _read_text(root / relative)
        if _is_effectively_placeholder(text):
            placeholders.append(relative)
        status = _status(relative, text)
        if status:
            statuses.append(f"{relative}: {status}")
    return missing, placeholders, statuses


def _iter_tables(text: str) -> Iterable[tuple[list[str], list[list[str]]]]:
    """Parse Markdown tables into (headers, rows) tuples."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].startswith("|"):
            i += 1
            continue
        table_lines: list[str] = []
        while i < len(lines) and lines[i].startswith("|"):
            table_lines.append(lines[i])
            i += 1
        if len(table_lines) < 2:
            continue
        headers = [cell.strip() for cell in table_lines[0].split("|")[1:-1]]
        rows: list[list[str]] = []
        for row_line in table_lines[2:]:
            cells = [cell.strip() for cell in row_line.split("|")[1:-1]]
            if len(cells) == len(headers):
                rows.append(cells)
        yield headers, rows


def _column_index(headers: list[str], keyword: str) -> int | None:
    for index, header in enumerate(headers):
        if keyword in header:
            return index
    return None


def _has_table_row_with(
    text: str, header_keyword: str, value_substrings: tuple[str, ...]
) -> bool:
    """Return True iff a column whose header contains *header_keyword* has a
    cell containing any of *value_substrings* (case-insensitive).
    """
    for headers, rows in _iter_tables(text):
        idx = _column_index(headers, header_keyword)
        if idx is None:
            continue
        for row in rows:
            if idx >= len(row):
                continue
            cell = row[idx].lower()
            if any(sub.lower() in cell for sub in value_substrings):
                return True
    return False


def _has_open_high_risk_drift(text: str) -> bool:
    """Detect an open high-risk row in the drift register table."""
    for headers, rows in _iter_tables(text):
        risk_idx = _column_index(headers, "风险级别")
        status_idx = _column_index(headers, "状态")
        if risk_idx is None or status_idx is None:
            continue
        for row in rows:
            if risk_idx >= len(row) or status_idx >= len(row):
                continue
            risk = row[risk_idx].lower()
            status = row[status_idx].lower()
            high_risk = "高" in risk or "high" in risk or "critical" in risk
            open_status = "open" in status or "待处理" in status or "开启" in status
            if high_risk and open_status:
                return True
    return False


def _check_verified_file(
    root: Path, relative: str, evidence_class: str | None = None
) -> list[str]:
    """Generic verified-file semantic preconditions."""
    blockers: list[str] = []
    path = root / relative
    if not path.is_file():
        blockers.append(f"缺少 {relative}")
        return blockers
    text = _read_text(path)
    status = _status(relative, text)
    if status != "verified":
        blockers.append(f"{relative} 状态不是 verified：{status}")
    if _is_effectively_placeholder(text):
        blockers.append(f"{relative} 仍为占位")
    if evidence_class and not re.search(
        rf"evidence[_-]path\s*\[\s*{re.escape(evidence_class)}\s*\]", text, re.I
    ):
        blockers.append(f"{relative} 缺少 evidence_path[{evidence_class}]")
    return blockers


def evaluate_backend_gates(root: Path) -> dict[str, Any]:
    """Return the fail-closed B0–B7 gate report for *root*."""
    gates: list[dict[str, Any]] = []

    # B0: BP baseline valid
    b0_missing, b0_placeholders, _ = _check_files(root, B0_FILES)
    b0_blockers = []
    if b0_missing:
        b0_blockers.append(f"缺少 BP 基线文件：{', '.join(b0_missing)}")
    if b0_placeholders:
        b0_blockers.append(f"BP 基线文件仍为占位：{', '.join(b0_placeholders)}")
    # Also require bp-baseline-reference to mention a 64-hex hash.
    if not b0_missing:
        bp_text = _read_text(root / B0_FILES[0])
        if not re.search(r"[a-f0-9]{64}", bp_text):
            b0_blockers.append("BP 基线文件未包含有效的 64 位 sha256 hash")
    gates.append({
        "id": "B0",
        "name": "business-baseline-valid",
        "state": "passed" if not b0_blockers else "blocked",
        "blockers": b0_blockers,
    })

    # B1: backend plan ready
    b1_missing, b1_placeholders, _ = _check_files(root, B1_FILES)
    b1_blockers = []
    if b1_missing:
        b1_blockers.append(f"缺少核心计划文件：{', '.join(b1_missing)}")
    if b1_placeholders:
        b1_blockers.append(f"核心计划文件仍为占位：{', '.join(b1_placeholders)}")
    gates.append({
        "id": "B1",
        "name": "backend-plan-ready",
        "state": "passed" if not b1_blockers else "blocked",
        "blockers": b1_blockers,
    })

    # B2: implementation authorized
    b2_missing, b2_placeholders, _ = _check_files(root, B2_FILES)
    b2_blockers = []
    if b2_missing:
        b2_blockers.append(f"缺少实施授权文件：{', '.join(b2_missing)}")
    if b2_placeholders:
        b2_blockers.append(f"实施授权文件仍为占位：{', '.join(b2_placeholders)}")
    # Require lifecycle to say implementation authorized explicitly.
    lifecycle_path = root / f"{BACKEND_PLANNED_DIR}/00-lifecycle.md"
    if lifecycle_path.is_file():
        lifecycle_text = _read_text(lifecycle_path)
        if "B2 实施授权" in lifecycle_text and "待填写" in lifecycle_text.split("B2 实施授权")[1].split("\n")[0]:
            b2_blockers.append("lifecycle 中 B2 实施授权仍为待填写")
    gates.append({
        "id": "B2",
        "name": "implementation-authorized",
        "state": "passed" if not b2_blockers else "blocked",
        "blockers": b2_blockers,
    })

    # B3: backend-code-complete
    b3_blockers: list[str] = []
    b3_blockers.extend(
        _check_verified_file(
            root,
            f"{BACKEND_VERIFIED_DIR}/02-code-anatomy.md",
            evidence_class="repository-code",
        )
    )
    arch_impl_relative = f"{BACKEND_VERIFIED_DIR}/01-architecture-implementation-map.md"
    b3_blockers.extend(_check_verified_file(root, arch_impl_relative))
    if (root / arch_impl_relative).is_file():
        arch_text = _read_text(root / arch_impl_relative)
        if not _has_table_row_with(arch_text, "结论", ("matched", "drifted")):
            b3_blockers.append(
                "architecture implementation map 没有 matched/drifted 结论行"
            )
    gates.append({
        "id": "B3",
        "name": "backend-code-complete",
        "state": "passed" if not b3_blockers else "blocked",
        "blockers": b3_blockers,
    })

    # B4: api-contract-verified
    b4_blockers: list[str] = []
    api_map_relative = f"{BACKEND_VERIFIED_DIR}/03-api-implementation-map.md"
    b4_blockers.extend(
        _check_verified_file(root, api_map_relative, evidence_class="api-contract")
    )
    if (root / api_map_relative).is_file():
        api_text = _read_text(root / api_map_relative)
        if "06-api-contract-plan.md" not in api_text:
            b4_blockers.append(
                "api implementation map 未引用 outputs/backend/10_planned/06-api-contract-plan.md"
            )
    gates.append({
        "id": "B4",
        "name": "api-contract-verified",
        "state": "passed" if not b4_blockers else "blocked",
        "blockers": b4_blockers,
    })

    # B5: data-migration-verified
    b5_blockers: list[str] = []
    db_map_relative = f"{BACKEND_VERIFIED_DIR}/04-database-implementation-map.md"
    b5_blockers.extend(
        _check_verified_file(
            root, db_map_relative, evidence_class="migration-schema"
        )
    )
    if (root / db_map_relative).is_file():
        db_text = _read_text(root / db_map_relative)
        if "07-database-schema-plan.md" not in db_text:
            b5_blockers.append(
                "database implementation map 未引用 outputs/backend/10_planned/07-database-schema-plan.md"
            )
    gates.append({
        "id": "B5",
        "name": "data-migration-verified",
        "state": "passed" if not b5_blockers else "blocked",
        "blockers": b5_blockers,
    })

    # B6: runtime-release-verified
    b6_blockers: list[str] = []
    b6_blockers.extend(
        _check_verified_file(
            root,
            f"{BACKEND_VERIFIED_DIR}/05-runtime-deployment-map.md",
            evidence_class="runtime-deployment",
        )
    )
    b6_blockers.extend(
        _check_verified_file(
            root,
            f"{BACKEND_VERIFIED_DIR}/06-test-evidence.md",
            evidence_class="tests",
        )
    )
    gates.append({
        "id": "B6",
        "name": "runtime-release-verified",
        "state": "passed" if not b6_blockers else "blocked",
        "blockers": b6_blockers,
    })

    # B7: documentation-closeout
    b7_blockers: list[str] = []
    drift_relative = f"{BACKEND_VERIFIED_DIR}/07-drift-register.md"
    b7_blockers.extend(_check_verified_file(root, drift_relative))
    if (root / drift_relative).is_file():
        drift_text = _read_text(root / drift_relative)
        if _has_open_high_risk_drift(drift_text):
            b7_blockers.append("drift register 仍存在 open 的高风险 drift")
    try:
        anatomy_check = compile_guide(root, "anatomy", check=True)
        if anatomy_check.get("status") != "current":
            b7_blockers.append(
                f"backend Anatomy 未 current：{anatomy_check.get('status')}"
            )
    except GuideContractError as exc:
        b7_blockers.append(f"backend Anatomy 校验失败：{exc}")
    gates.append({
        "id": "B7",
        "name": "documentation-closeout",
        "state": "passed" if not b7_blockers else "blocked",
        "blockers": b7_blockers,
    })

    blocked = [g["id"] for g in gates if g["state"] == "blocked"]
    passed = [g["id"] for g in gates if g["state"] == "passed"]

    b3_b7_missing = [
        relative
        for relative in B3_B7_FILES
        if not _file_exists(root, relative)
    ]

    return {
        "schema_version": 1,
        "document_type": "backend-gate-evaluation",
        "ok": not blocked,
        "blocked_gates": blocked,
        "passed_gates": passed,
        "gates": gates,
        "missing_artifacts": sorted(set(b0_missing + b1_missing + b2_missing + b3_b7_missing)),
        "semantic_blockers": sorted(set(
            blocker for g in gates for blocker in g["blockers"]
        )),
    }


def _configure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)

    try:
        result = evaluate_backend_gates(args.project_root.resolve())
    except GateEvalError as exc:
        print(json.dumps({
            "schema_version": 1,
            "document_type": "backend-gate-evaluation",
            "ok": False,
            "blocked_gates": ["ALL"],
            "passed_gates": [],
            "gates": [],
            "missing_artifacts": [],
            "semantic_blockers": [str(exc)],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
