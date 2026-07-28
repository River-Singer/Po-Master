from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts/migrate_frontend_anatomy_v1.py"
SHA = "b" * 64


class FrontendAnatomyV1MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "src").mkdir()
        (self.root / "src/orders.ts").write_text("export const OrdersPage = () => null;\n", encoding="utf-8")
        v1 = self.root / "outputs/frontend-anatomy"
        (v1 / "features").mkdir(parents=True)
        self.write(v1 / "index.yaml", {"schema_version": 1, "document": {"title": "旧解剖"}})
        self.write(v1 / "sources.yaml", {"sources": [{"id": "SRC-REPO", "authority": "observed", "type": "repository", "ref": "."}]})
        self.write(v1 / "code-map.yaml", {"entries": [{"id": "CODE-ORDERS", "path": "src/orders.ts", "symbol": "OrdersPage", "confidence": "verified", "status": "current", "sources": ["SRC-REPO"]}]})
        self.write(v1 / "roles.yaml", {"roles": [{"id": "ROLE-OPS", "name": "运营", "confidence": "inferred", "sources": ["SRC-REPO"]}]})
        self.write(v1 / "features/orders.yaml", {"id": "FEATURE-ORDER", "title": "旧订单叙述", "confidence": "confirmed", "sources": ["SRC-REPO"]})
        (self.root / "outputs/FRONTEND-ANATOMY.md").write_text("legacy anatomy\n", encoding="utf-8")
        self.baseline = self.root / "blueprint-baseline.yaml"
        self.write(self.baseline, {"schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"id": "BP-ORDER", "version": "2", "sha256": SHA, "source_ref": "outputs/bp/BLUEPRINT.md", "issued_by": "product-owner", "issued_at": "2026-07-15T08:00:00+08:00", "approval_state": "approved", "effective_state": "effective"}, "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"}, "scope_ids": ["MODULE-ORDER"], "inherited_statuses": [], "semantic_model": {}})

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def cli(self, *args: str, expect: int = 0) -> dict:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run([sys.executable, str(SCRIPT), "--project-root", str(self.root), *args], text=True, encoding="utf-8", errors="replace", capture_output=True, check=False, env=env)
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout if result.returncode == 0 else result.stderr)

    def test_dry_run_reports_mapping_loss_and_review_without_writes(self) -> None:
        result = self.cli()
        report = result["report"]
        self.assertTrue(result["dry_run"])
        self.assertEqual(1, report["summary"]["preserve"])
        self.assertEqual(1, report["summary"]["review"])
        self.assertEqual(1, report["summary"]["loss"])
        self.assertEqual("CODE-ORDERS", next(item["v2_id"] for item in report["mappings"] if item["outcome"] == "preserve"))
        self.assertTrue((self.root / "outputs/frontend-anatomy").is_dir())
        self.assertFalse((self.root / "outputs/frontend").exists())
        self.assertEqual("legacy anatomy\n", (self.root / "outputs/FRONTEND-ANATOMY.md").read_text(encoding="utf-8"))

    def test_apply_stages_validates_cuts_over_and_archives_superseded_v1(self) -> None:
        result = self.cli("--apply", "--blueprint-baseline", str(self.baseline))
        self.assertFalse(result["dry_run"])
        self.assertFalse((self.root / "outputs/frontend-anatomy").exists())
        archive = self.root / "outputs/frontend/90_archive/anatomy-v1"
        self.assertTrue((archive / "index.yaml").is_file())
        status = json.loads((archive / "ARCHIVE-STATUS.yaml").read_text(encoding="utf-8"))
        self.assertEqual("superseded", status["status"])
        self.assertFalse(status["active_compiler_input"])
        graph = json.loads((self.root / "outputs/frontend/10_working/06_traceability-impact-graph.yaml").read_text(encoding="utf-8"))
        self.assertEqual("CODE-ORDERS", graph["nodes"][0]["id"])
        self.assertEqual("verified", graph["nodes"][0]["coordinate_state"])
        anatomy = (self.root / "outputs/FRONTEND-ANATOMY.md").read_text(encoding="utf-8")
        self.assertIn("FRONTEND-ANATOMY-V2", anatomy)
        self.assertIn("CODE-ORDERS", anatomy)
        self.assertIn("src/orders.ts", anatomy)
        self.assertNotIn(str(self.root), anatomy)
        sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"))
        sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts"))
        from validate_frontend_delivery_v2 import DEFAULT_SCHEMA_ROOT, validate_document
        contracts = json.loads((DEFAULT_SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        document_paths = {
            "blueprint-baseline": "outputs/frontend/00_input/blueprint-baseline.yaml",
            "working-status": "outputs/frontend/10_working/00_working-status.yaml",
            "frontend-domain-projection": "outputs/frontend/10_working/01_frontend-domain-projection.yaml",
            "process-task-interface-model": "outputs/frontend/10_working/02_process-task-interface-model.yaml",
            "technical-assessment": "outputs/frontend/10_working/03_technical-assessment.yaml",
            "bp-feedback-register": "outputs/frontend/10_working/04_bp-feedback-register.yaml",
            "engineering-decision-log": "outputs/frontend/10_working/05_engineering-decision-log.yaml",
            "traceability-impact-graph": "outputs/frontend/10_working/06_traceability-impact-graph.yaml",
            "frontend-readiness-audit": "outputs/frontend/10_working/07_frontend-readiness-audit.yaml",
        }
        for document_type, relative in document_paths.items():
            document = json.loads((self.root / relative).read_text(encoding="utf-8"))
            self.assertEqual([], validate_document(document_type, document, contracts), relative)

    def test_failure_after_frontend_cutover_restores_complete_previous_state(self) -> None:
        before = (self.root / "outputs/FRONTEND-ANATOMY.md").read_bytes()
        self.cli("--apply", "--blueprint-baseline", str(self.baseline), "--simulate-failure-after", "frontend", expect=1)
        self.assertEqual(before, (self.root / "outputs/FRONTEND-ANATOMY.md").read_bytes())
        self.assertTrue((self.root / "outputs/frontend-anatomy/index.yaml").is_file())
        self.assertFalse((self.root / "outputs/frontend").exists())
        self.assertFalse(any(path.name.startswith(".anatomy-v1-backup-") for path in (self.root / "outputs").iterdir()))


if __name__ == "__main__":
    unittest.main()
