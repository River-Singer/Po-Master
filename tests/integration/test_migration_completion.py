from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/scan_migration_completion.py"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


class MigrationCompletionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _write_source(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _write_ledger(self, items: list[dict]) -> None:
        planned = self.root / "outputs" / "frontend" / "10_planned"
        self._write(planned / "migration-ledger.yaml", {
            "schema_version": 1,
            "document_type": "migration-ledger",
            "blueprint_sha256": "a" * 64,
            "items": items,
        })

    def test_zero_references_reports_closed(self) -> None:
        self._write_ledger([{
            "item": "LegacyTable -> MasterEditableGrid",
            "planned": "replace legacy table",
            "actual": "done",
            "legacy_remaining": 0,
            "zero_reference_verified": True,
        }])
        self._write_source("src/shared/grid/MasterEditableGrid.vue", "<template></div></template>")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["all_closed"])
        self.assertEqual(0, report["results"][0]["legacy_remaining"])

    def test_remaining_old_reference_reports_not_closed(self) -> None:
        self._write_ledger([{
            "item": "LegacyTable -> MasterEditableGrid",
            "planned": "replace legacy table",
            "actual": "in progress",
            "legacy_remaining": 5,
            "zero_reference_verified": False,
        }])
        self._write_source("src/features/order/OrderPage.vue", """
<script setup>
import { LegacyTable } from '@/components/LegacyTable';
</script>
""")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertFalse(report["all_closed"])
        self.assertGreater(report["results"][0]["legacy_remaining"], 0)
        self.assertIn("components", report["results"][0]["zero_reference_categories"])

    def test_confirm_updates_ledger_counts(self) -> None:
        self._write_ledger([{
            "item": "LegacyTable -> MasterEditableGrid",
            "planned": "replace legacy table",
            "actual": "in progress",
            "legacy_remaining": 5,
            "zero_reference_verified": False,
        }])
        self._write_source("src/features/order/OrderPage.vue", """
<script setup>
import { LegacyTable } from '@/components/LegacyTable';
</script>
""")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root), "--confirm"],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        ledger = json.loads((self.root / "outputs" / "frontend" / "10_planned" / "migration-ledger.yaml").read_text(encoding="utf-8"))
        self.assertGreater(ledger["items"][0]["legacy_remaining"], 0)
        self.assertIn("zero_reference_categories", ledger["items"][0])
        self.assertIn("zero_reference_proof", ledger["items"][0])


if __name__ == "__main__":
    unittest.main()
