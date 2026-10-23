#!/usr/bin/env python3
"""Enforce the pomaster test ratchet: passed-test counts may only go up.

Run the suite with a JUnit report, then check it against ``tests/ratchet.json``::

    python -m pytest tests -q -p no:cacheprovider --junitxml .ratchet/junit.xml
    python scripts/check_test_ratchet.py --junitxml .ratchet/junit.xml

``--update`` raises the floors to the current counts (never lowers them); it is
a dry run unless ``--confirm`` is also given.  Lowering a floor is a deliberate
ratchet exception: edit ``tests/ratchet.json`` by hand in the same commit and
say why in the commit message.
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
import os
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RATCHET = PACKAGE_ROOT / "tests" / "ratchet.json"
DOCUMENT_TYPE = "pomaster-test-ratchet"
SUITES = ("tests/contracts", "tests/integration", "bp-machine-contract", "node:render-final-report")
# Suite attribution by JUnit classname prefix; first match wins.
SUITE_PREFIXES = (
    ("tests.integration.test_bp_machine_contract_suite.", "bp-machine-contract"),
    ("tests.integration.test_quality_gate_render_report.", "node:render-final-report"),
    ("tests.contracts.", "tests/contracts"),
    ("tests.integration.", "tests/integration"),
)


class RatchetError(ValueError):
    """Raised when the ratchet file or the JUnit report is malformed."""


def suite_of(classname: str) -> str:
    for prefix, suite in SUITE_PREFIXES:
        if classname.startswith(prefix):
            return suite
    return "other"


def count_junit(path: Path | str) -> dict[str, Any]:
    """Count passed / failed / skipped test cases in a JUnit XML report, per suite."""

    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise RatchetError(f"cannot read JUnit report {path}: {exc}") from exc
    totals = {"passed": 0, "failed": 0, "skipped": 0}
    by_suite: dict[str, dict[str, int]] = {}
    for case in root.iter("testcase"):
        kinds = {child.tag for child in case}
        if kinds & {"failure", "error"}:
            status = "failed"
        elif "skipped" in kinds:
            status = "skipped"
        else:
            status = "passed"
        suite = suite_of(case.get("classname", ""))
        bucket = by_suite.setdefault(suite, {"passed": 0, "failed": 0, "skipped": 0})
        bucket[status] += 1
        totals[status] += 1
    return {"totals": totals, "by_suite": dict(sorted(by_suite.items()))}


def load_ratchet(path: Path | str) -> dict[str, Any]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RatchetError(f"cannot read ratchet file {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("document_type") != DOCUMENT_TYPE:
        raise RatchetError(f"{path} is not a {DOCUMENT_TYPE} document")
    if document.get("schema_version") != 1 or document.get("counted") != "passed":
        raise RatchetError(f"{path} must declare schema_version 1 and counted: passed")
    floors = document.get("floors")
    if not isinstance(floors, dict) or not isinstance(floors.get("total"), int):
        raise RatchetError(f"{path} floors.total must be an integer")
    by_suite = floors.get("by_suite")
    if not isinstance(by_suite, dict) or set(by_suite) != set(SUITES):
        raise RatchetError(f"{path} floors.by_suite must list exactly {list(SUITES)}")
    if not all(isinstance(value, int) and value >= 0 for value in by_suite.values()):
        raise RatchetError(f"{path} floors.by_suite values must be non-negative integers")
    return document


def check(ratchet: dict[str, Any], counts: dict[str, Any]) -> list[str]:
    """Return one message per floor that the report falls below."""

    floors = ratchet["floors"]
    violations: list[str] = []
    passed_total = counts["totals"]["passed"]
    if passed_total < floors["total"]:
        violations.append(f"total passed {passed_total} < floor {floors['total']}")
    for suite in SUITES:
        passed = counts["by_suite"].get(suite, {}).get("passed", 0)
        floor = floors["by_suite"][suite]
        if passed < floor:
            violations.append(f"{suite} passed {passed} < floor {floor}")
    return violations


def raised_floors(ratchet: dict[str, Any], counts: dict[str, Any]) -> dict[str, Any]:
    """Floors after ``--update``: each floor becomes max(floor, current passed)."""

    floors = ratchet["floors"]
    return {
        "total": max(floors["total"], counts["totals"]["passed"]),
        "by_suite": {
            suite: max(floors["by_suite"][suite], counts["by_suite"].get(suite, {}).get("passed", 0))
            for suite in SUITES
        },
    }


def _write_json_atomic(path: Path, document: dict[str, Any]) -> None:
    payload = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    temporary.write_bytes(payload)
    os.replace(temporary, path)


def run(junitxml: Path, ratchet_path: Path, *, update: bool, confirm: bool) -> dict[str, Any]:
    ratchet = load_ratchet(ratchet_path)
    counts = count_junit(junitxml)
    violations = check(ratchet, counts)
    result: dict[str, Any] = {
        "ok": not violations,
        "ratchet": str(ratchet_path),
        "floors": ratchet["floors"],
        "counts": counts,
        "violations": violations,
    }
    if update:
        new_floors = raised_floors(ratchet, counts)
        result["proposed_floors"] = new_floors
        result["dry_run"] = not confirm
        if confirm and new_floors != ratchet["floors"]:
            ratchet["floors"] = new_floors
            _write_json_atomic(ratchet_path, ratchet)
            result["written"] = True
    return result


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--junitxml", type=Path, required=True, help="JUnit XML written by pytest --junitxml")
    parser.add_argument("--ratchet", type=Path, default=DEFAULT_RATCHET)
    parser.add_argument("--update", action="store_true", help="raise floors to the current counts (never lowers)")
    parser.add_argument("--confirm", action="store_true", help="with --update: write the raised floors")
    args = parser.parse_args(argv)
    if args.confirm and not args.update:
        parser.error("--confirm is only meaningful with --update")
    try:
        result = run(args.junitxml, args.ratchet, update=args.update, confirm=args.confirm)
    except RatchetError as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
