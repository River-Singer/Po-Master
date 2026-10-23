from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

import check_test_ratchet as ratchet_module  # noqa: E402


def junit(cases: list[tuple[str, str]]) -> str:
    """Build a minimal JUnit report; each case is (classname, status)."""

    rows = []
    for index, (classname, status) in enumerate(cases):
        child = {"failed": "<failure message='x'/>", "skipped": "<skipped message='x'/>"}.get(status, "")
        rows.append(f'<testcase classname="{classname}" name="t{index}">{child}</testcase>')
    return f'<testsuites><testsuite name="pytest">{"".join(rows)}</testsuite></testsuites>'


def ratchet_document(total: int, **suites: int) -> dict:
    by_suite = {suite: 0 for suite in ratchet_module.SUITES}
    by_suite.update({key.replace("__", "/").replace("_", "-"): value for key, value in suites.items()})
    return {
        "schema_version": 1,
        "document_type": "pomaster-test-ratchet",
        "counted": "passed",
        "floors": {"total": total, "by_suite": by_suite},
    }


class TestRatchetContractTests(unittest.TestCase):
    def test_floor_regression_fails_and_update_only_raises(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = root / "junit.xml"
            report.write_text(
                junit(
                    [
                        ("tests.contracts.test_a.A", "passed"),
                        ("tests.contracts.test_a.A", "passed"),
                        ("tests.integration.test_b.B", "passed"),
                        ("tests.integration.test_b.B", "failed"),
                        ("tests.integration.test_bp_machine_contract_suite.C", "passed"),
                        ("tests.integration.test_quality_gate_render_report.D", "skipped"),
                    ]
                ),
                encoding="utf-8",
            )
            ratchet_path = root / "ratchet.json"
            document = ratchet_document(5)
            document["floors"]["by_suite"]["tests/contracts"] = 1
            document["floors"]["by_suite"]["tests/integration"] = 3
            ratchet_path.write_text(json.dumps(document), encoding="utf-8")

            result = ratchet_module.run(report, ratchet_path, update=False, confirm=False)
            self.assertFalse(result["ok"])
            self.assertEqual(
                ["total passed 4 < floor 5", "tests/integration passed 1 < floor 3"],
                result["violations"],
            )

            preview = ratchet_module.run(report, ratchet_path, update=True, confirm=False)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(json.loads(ratchet_path.read_text(encoding="utf-8")), document)
            ratchet_module.run(report, ratchet_path, update=True, confirm=True)
            floors = json.loads(ratchet_path.read_text(encoding="utf-8"))["floors"]
            self.assertEqual(5, floors["total"], "update never lowers a floor")
            self.assertEqual(3, floors["by_suite"]["tests/integration"], "update never lowers a floor")
            self.assertEqual(2, floors["by_suite"]["tests/contracts"], "update raises to the current count")
            self.assertEqual(1, floors["by_suite"]["bp-machine-contract"])
            self.assertEqual(0, floors["by_suite"]["node:render-final-report"], "a skip is not a pass")

    def test_suite_attribution_by_classname(self) -> None:
        self.assertEqual("tests/contracts", ratchet_module.suite_of("tests.contracts.test_x.X"))
        self.assertEqual("tests/integration", ratchet_module.suite_of("tests.integration.test_x.X"))
        self.assertEqual(
            "bp-machine-contract",
            ratchet_module.suite_of("tests.integration.test_bp_machine_contract_suite.StrictByDefaultContractTests"),
        )
        self.assertEqual(
            "node:render-final-report",
            ratchet_module.suite_of("tests.integration.test_quality_gate_render_report.QualityGateRenderReportTests"),
        )
        self.assertEqual("other", ratchet_module.suite_of("components.what-bp-should-do.x"))

    def test_committed_ratchet_is_valid_and_covers_every_suite(self) -> None:
        document = ratchet_module.load_ratchet(PACKAGE_ROOT / "tests" / "ratchet.json")
        self.assertEqual(set(ratchet_module.SUITES), set(document["floors"]["by_suite"]))
        self.assertGreaterEqual(document["floors"]["total"], sum(document["floors"]["by_suite"].values()))
        for suite, floor in document["floors"]["by_suite"].items():
            self.assertGreater(floor, 0, f"{suite} floor must be positive once the suite is wired in")

    def test_malformed_ratchet_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "ratchet.json"
            bad = ratchet_document(1)
            del bad["floors"]["by_suite"]["bp-machine-contract"]
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ratchet_module.RatchetError):
                ratchet_module.load_ratchet(path)

    def test_cli_confirm_requires_update(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_test_ratchet.py"), "--junitxml", "x.xml", "--confirm"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(2, completed.returncode)
        self.assertIn("--confirm is only meaningful with --update", completed.stderr)


if __name__ == "__main__":
    unittest.main()
