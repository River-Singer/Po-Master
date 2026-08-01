from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/scan_ai_coding_violations.py"
UTF8_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


class AiCodingForbiddenRulesTests(unittest.TestCase):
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

    def test_watch_effect_write_request_is_detected(self) -> None:
        self._write_source("src/features/order/page.vue", """
<script setup>
import { watchEffect } from 'vue';
watchEffect(() => {
  api.orders.save({ id: 1 });
});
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
        rules = {v["rule"] for v in report["violations"]}
        self.assertIn("watch-effect-write-request", rules)

    def test_infinite_retry_is_detected(self) -> None:
        self._write_source("src/shared/api/client.ts", """
export const client = createClient({ retry: true });
""")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertIn("infinite-retry", rules)

    def test_business_rule_in_page_is_detected(self) -> None:
        self._write_source("src/pages/order/index.tsx", """
export function OrderPage() {
  if (order.status === 'payment') { return <p>Paid</p>; }
  return null;
}
""")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertIn("business-rule-in-page", rules)

    def test_no_source_yields_clean_report(self) -> None:
        (self.root / "src").mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(0, report["violation_count"])

    def test_at_least_five_rules_are_checked(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertGreaterEqual(len(report["rules_checked"]), 5)


if __name__ == "__main__":
    unittest.main()
