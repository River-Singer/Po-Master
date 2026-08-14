"""Integration tests for derive_business_readiness.py and GAP-POM-003 invariants.

GAP-POM-003: resolved gaps must not pollute business readiness. The derive script
only uses non-resolved gaps; the validator rejects resolved+blocking gaps and
resolved gap IDs appearing in blocker_ids/advisory_ids.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-bp-should-do/original/scripts/derive_business_readiness.py"
BP_CONTRACT = PACKAGE_ROOT / "components/what-bp-should-do/original/scripts/bp_contract.py"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.working = tmp / "outputs/bp/10_working"
        self.working.mkdir(parents=True, exist_ok=True)
        self._write(self.working / "01_background-card.yaml", {
            "schema_version": 1,
            "document_type": "background-card",
            "authority": "bp-owner",
            "blueprint": {
                "id": "BP-TEST", "version": "1.0.0", "issued_by": "BP-OWNER",
                "issued_at": "2026-08-14T00:00:00+08:00",
                "artifact_state": "compiled",
            },
            "scope_ids": ["SCOPE-A", "SCOPE-B"],
            "evidence_refs": [],
            "background": {"summary": "test"},
        })

    @staticmethod
    def _write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_gap_register(self, gaps: list[dict], conflicts: list | None = None) -> None:
        self._write(self.working / "04_gap-conflict-register.yaml", {
            "schema_version": 1,
            "document_type": "gap-conflict-register",
            "authority": "bp-owner",
            "gaps": gaps,
            "conflicts": conflicts or [],
        })


class DeriveBusinessReadinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))

    def _run(self, *extra_args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.fixture.root), *extra_args],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )

    def test_no_gaps_all_ready(self) -> None:
        self.fixture.write_gap_register([])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual("added", report["status"])
        self.assertEqual(2, len(report["scopes"]))
        self.assertTrue(all(s["state"] == "ready" for s in report["scopes"]))

    def test_unresolved_blocking_gap_blocks_scope(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "open", "blocking": True, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        scopes = {s["id"]: s for s in json.loads(result.stdout)["scopes"]}
        self.assertEqual("blocked", scopes["SCOPE-A"]["state"])
        self.assertEqual(["GAP-1"], scopes["SCOPE-A"]["blocker_ids"])
        self.assertEqual("ready", scopes["SCOPE-B"]["state"])

    def test_unresolved_non_blocking_gap_conditional(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "open", "blocking": False, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        scopes = {s["id"]: s for s in json.loads(result.stdout)["scopes"]}
        self.assertEqual("conditional", scopes["SCOPE-A"]["state"])
        self.assertEqual(["GAP-1"], scopes["SCOPE-A"]["advisory_ids"])

    def test_resolved_blocking_gap_rejected_by_validator(self) -> None:
        # GAP-POM-003 invariant: resolved + blocking=true is an invalid combo.
        # The derive tool fails fast instead of silently ignoring it.
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "resolved", "blocking": True, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("resolved but blocking=true", result.stderr)

    def test_status_field_also_recognized_as_resolved(self) -> None:
        # Some projects use ``status`` instead of ``state``.
        self.fixture.write_gap_register([
            {"id": "GAP-1", "status": "resolved", "blocking": True, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("resolved but blocking=true", result.stderr)

    def test_resolved_non_blocking_gap_is_ignored(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "resolved", "blocking": False, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run()
        self.assertEqual(0, result.returncode, result.stderr)
        scopes = {s["id"]: s for s in json.loads(result.stdout)["scopes"]}
        self.assertEqual("ready", scopes["SCOPE-A"]["state"])
        self.assertEqual([], scopes["SCOPE-A"]["blocker_ids"])

    def test_resolved_plus_blocking_true_rejected_by_validator(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "resolved", "blocking": True, "affected_ids": ["SCOPE-A"]},
        ])
        # Directly exercise the validator used inside derive.
        spec = __import__("importlib.util").util.spec_from_file_location("bp_contract", BP_CONTRACT)
        module = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(module)
        register = json.loads((self.fixture.working / "04_gap-conflict-register.yaml").read_text(encoding="utf-8"))
        with self.assertRaises(module.ContractError) as ctx:
            module.validate_gap_conflict_register(register)
        self.assertIn("resolved but blocking=true", str(ctx.exception))

    def test_resolved_gap_in_readiness_blocker_ids_rejected(self) -> None:
        spec = __import__("importlib.util").util.spec_from_file_location("bp_contract", BP_CONTRACT)
        module = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(module)
        readiness = {
            "schema_version": 1,
            "document_type": "business-readiness",
            "authority": "bp-owner",
            "scopes": [{"id": "SCOPE-A", "state": "blocked", "blocker_ids": ["GAP-RESOLVED"]}],
        }
        with self.assertRaises(module.ContractError) as ctx:
            module.validate_readiness(readiness, {"SCOPE-A"}, {"GAP-RESOLVED"})
        self.assertIn("resolved gaps", str(ctx.exception))

    def test_confirm_writes_readiness_file(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "open", "blocking": True, "affected_ids": ["SCOPE-A"]},
        ])
        result = self._run("--confirm")
        self.assertEqual(0, result.returncode, result.stderr)
        path = self.fixture.root / "outputs/bp/10_working/07_business-readiness.yaml"
        self.assertTrue(path.is_file())
        document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("business-readiness", document["document_type"])
        by_scope = {s["id"]: s for s in document["scopes"]}
        self.assertEqual("blocked", by_scope["SCOPE-A"]["state"])
        self.assertEqual(["GAP-1"], by_scope["SCOPE-A"]["blocker_ids"])

    def test_unknown_affected_scope_raises(self) -> None:
        self.fixture.write_gap_register([
            {"id": "GAP-1", "state": "open", "blocking": True, "affected_ids": ["SCOPE.UNKNOWN"]},
        ])
        result = self._run()
        self.assertEqual(1, result.returncode)
        self.assertIn("unknown scope", result.stderr)


if __name__ == "__main__":
    unittest.main()
