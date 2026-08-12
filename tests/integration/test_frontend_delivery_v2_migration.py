from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"))
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts"))

from migrate_frontend_delivery_v2_to_v3 import MigrationError, migrate  # noqa: E402


SHA = "a" * 64


def write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class FrontendDeliveryV2MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.working = self.root / "outputs/frontend/10_working"
        self.working.mkdir(parents=True)
        self._write_v2_sources(verified=False)
        (self.root / "outputs/frontend/20_delivery").mkdir(parents=True)
        (self.root / "outputs/frontend/20_delivery/00_delivery-index.md").write_text("legacy\n", encoding="utf-8")
        (self.root / "outputs/FRONTEND-ANATOMY.md").write_text("planned legacy anatomy\n", encoding="utf-8")
        write(self.root / "outputs/bp/keep.json", {"keep": True})

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write_v2_sources(self, *, verified: bool) -> None:
        verification = {"state": "not-started"}
        if verified:
            verification = {
                "state": "verified",
                "modules": [
                    {
                        "id": "MODULE-ORDER",
                        "outcome": "verified",
                        "evidence": {
                            "code": ["src/order/page.tsx::OrderPage"],
                            "api": ["src/api/orders.ts::getOrders"],
                            "test": ["tests/order.test.ts::orders"],
                            "runtime": ["runtime://orders/list"],
                        },
                    }
                ],
            }
        write(
            self.working / "00_working-status.yaml",
            {
                "schema_version": 2,
                "document_type": "working-status",
                "phase": "pomaster-maintain" if verified else "product-engineering-compile",
                "blueprint_sha256": SHA,
                "scope_ids": ["MODULE-ORDER"],
                "compile_authorized": True,
                "implementation_authorization": {"state": "not-authorized"},
                "verification_reconciliation": verification,
            },
        )
        sources = {
            "01_frontend-domain-projection.yaml": {
                "document_type": "frontend-domain-projection", "blueprint_sha256": SHA, "projections": []
            },
            "02_process-task-interface-model.yaml": {
                "document_type": "process-task-interface-model", "blueprint_sha256": SHA,
                "processes": [], "tasks": [], "pages": [], "states": [], "scenes": []
            },
            "03_technical-assessment.yaml": {
                "document_type": "technical-assessment", "blueprint_sha256": SHA,
                "audit_complete": True, "coverage_receipt": {"digest": "x"}, "assessments": []
            },
            "04_bp-feedback-register.yaml": {
                "document_type": "bp-feedback-register", "blueprint_sha256": SHA,
                "response_mode": "unselected", "questions": []
            },
            "05_engineering-decision-log.yaml": {
                "document_type": "engineering-decision-log", "blueprint_sha256": SHA, "decisions": []
            },
            "06_traceability-impact-graph.yaml": {
                "document_type": "traceability-impact-graph", "blueprint_sha256": SHA,
                "nodes": [{"id": "MODULE-ORDER", "coordinate_state": "verified", "repository_coordinate": {"file_path": "src/order.ts", "symbol": "Order"}}],
                "edges": [{"from": "BP-ORDER", "to": "MODULE-ORDER", "evidence_state": "direct-verified"}]
            },
            "07_frontend-readiness-audit.yaml": {
                "document_type": "frontend-readiness-audit", "blueprint_sha256": SHA,
                "modules": [{"id": "MODULE-ORDER", "gates": [{"role": "frontend", "state": "ready"}]}],
                "exceptions": []
            },
            "08_uiux-functional-spec.yaml": {
                "document_type": "uiux-functional-spec", "blueprint_sha256": SHA,
                "provider_neutral": True, "page_contracts": [], "acceptance_scenarios": [],
                "provider_overlay": {"required": False, "present": False}
            },
        }
        for name, value in sources.items():
            write(self.working / name, {"schema_version": 2, **value})

    def test_dry_run_is_no_write_and_planned_anatomy_is_archived_on_confirm(self) -> None:
        anatomy_before = (self.root / "outputs/FRONTEND-ANATOMY.md").read_bytes()
        preview = migrate(self.root)
        self.assertFalse(preview["confirmed"])
        self.assertFalse((self.root / "outputs/frontend/10_planned").exists())
        self.assertEqual(anatomy_before, (self.root / "outputs/FRONTEND-ANATOMY.md").read_bytes())

        result = migrate(self.root, confirm=True)
        self.assertFalse(result["verified_migrated"])
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())
        archive = self.root / "outputs/frontend/90_archive/v2"
        self.assertEqual(anatomy_before, (archive / "FRONTEND-ANATOMY.md").read_bytes())
        self.assertTrue((archive / "10_working/00_working-status.yaml").is_file())
        self.assertTrue((self.root / "outputs/frontend/10_planned/09_implementation-plan.yaml").is_file())
        self.assertFalse((self.root / "outputs/frontend/20_verified").exists())
        self.assertEqual({"keep": True}, json.loads((self.root / "outputs/bp/keep.json").read_text(encoding="utf-8")))

    def test_verified_v2_is_only_a_candidate_and_requires_fresh_v3_maintenance(self) -> None:
        self._write_v2_sources(verified=True)
        result = migrate(
            self.root,
            confirm=True,
            task_id="TASK-ORDER",
            review_range="base..head",
            repository_revision="abc123",
            verified_at="2026-07-15T14:00:00+08:00",
        )
        self.assertFalse(result["verified_migrated"])
        self.assertTrue(result["legacy_verified_detected"])
        self.assertEqual("migration-candidate", result["migration_candidates"][0]["candidate_state"])
        self.assertEqual(
            ["code", "frontend-contract", "runtime", "test"],
            result["migration_candidates"][0]["legacy_evidence_categories"],
        )
        verified = self.root / "outputs/frontend/20_verified"
        self.assertFalse(verified.exists())
        lifecycle = json.loads(
            (self.root / "outputs/frontend/10_planned/00_lifecycle.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual("frontend-code-complete", lifecycle["tracks"]["implementation"]["state"])
        self.assertEqual("stale", lifecycle["tracks"]["anatomy"]["state"])
        self.assertEqual("pending", lifecycle["gates"]["P5"]["state"])
        self.assertEqual("pending", lifecycle["verification_reconciliation"]["state"])
        self.assertEqual(
            "migration-candidate",
            lifecycle["verification_reconciliation"]["migration_candidates"][0]["candidate_state"],
        )
        report = json.loads(
            (self.root / "outputs/frontend/90_archive/v2/migration-report.json").read_text(encoding="utf-8")
        )
        self.assertFalse(report["verified_migrated"])
        self.assertTrue(report["legacy_verified_detected"])
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())

    def test_existing_v3_target_blocks_without_touching_legacy_bytes(self) -> None:
        sentinel = self.root / "outputs/frontend/10_planned/user-owned.json"
        write(sentinel, {"owner": "user"})
        before = (self.working / "00_working-status.yaml").read_bytes()
        with self.assertRaises(MigrationError):
            migrate(self.root, confirm=True)
        self.assertEqual(before, (self.working / "00_working-status.yaml").read_bytes())
        self.assertEqual({"owner": "user"}, json.loads(sentinel.read_text(encoding="utf-8")))

    @unittest.skipUnless(os.name == "nt" and hasattr(Path("."), "is_junction"), "Windows junction test")
    def test_nested_output_junction_is_rejected_before_migration_traversal(self) -> None:
        target = self.root / "junction-target"
        target.mkdir()
        sentinel = target / "outside.txt"
        sentinel.write_text("outside\n", encoding="utf-8")
        junction = self.root / "outputs/frontend/junctioned"
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(target)],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            self.skipTest("current Windows policy cannot create a test junction: " + result.stderr)
        try:
            with self.assertRaisesRegex(MigrationError, "symlink/junction"):
                migrate(self.root, confirm=True)
            self.assertEqual("outside\n", sentinel.read_text(encoding="utf-8"))
            self.assertTrue((self.working / "00_working-status.yaml").is_file())
        finally:
            if junction.is_junction():
                junction.rmdir()

    def test_replace_failure_rolls_back_complete_outputs_tree(self) -> None:
        outputs_before = {
            path.relative_to(self.root / "outputs").as_posix(): path.read_bytes()
            for path in (self.root / "outputs").rglob("*")
            if path.is_file()
        }
        calls = 0

        def failing_replace(source: str | Path, target: str | Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected install failure")
            os.replace(source, target)

        with self.assertRaises(OSError):
            migrate(self.root, confirm=True, replace=failing_replace)
        outputs_after = {
            path.relative_to(self.root / "outputs").as_posix(): path.read_bytes()
            for path in (self.root / "outputs").rglob("*")
            if path.is_file()
        }
        self.assertEqual(outputs_before, outputs_after)

    def test_rollback_failure_preserves_and_names_the_backup(self) -> None:
        """Failure point 4: the backup lives inside the stage root the finally deletes."""

        outputs = self.root / "outputs"
        outputs_before = {
            path.relative_to(outputs).as_posix(): path.read_bytes()
            for path in outputs.rglob("*")
            if path.is_file()
        }

        def replace_failing_on_outputs(source: str | Path, target: str | Path) -> None:
            # Fails the install (stage -> outputs) and then the rollback
            # (backup -> outputs); the move-aside targets "backup-outputs".
            if Path(target).name == "outputs":
                raise OSError("injected failure writing outputs")
            os.replace(source, target)

        with self.assertRaises(Exception) as raised:
            migrate(self.root, confirm=True, replace=replace_failing_on_outputs)

        stage_roots = list(self.root.glob(".pomaster-v2-v3-stage-*"))
        self.assertEqual(1, len(stage_roots), "the only copy of the prior outputs tree was deleted")
        backup = (stage_roots[0] / "backup-outputs").resolve()
        surviving = {
            path.relative_to(backup).as_posix(): path.read_bytes()
            for path in backup.rglob("*")
            if path.is_file()
        }
        self.assertEqual(outputs_before, surviving)
        message = str(raised.exception)
        self.assertIn(str(backup.absolute()), message)
        self.assertIn("restore it manually", message)


if __name__ == "__main__":
    unittest.main()
