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

    def test_registered_component_not_flagged(self) -> None:
        # A registered component (canonical_implementation.component = MasterButton)
        # must NOT be flagged as unregistered even though its capability_id is a
        # semantic id (CONTROL.BUTTON), not the file stem.
        self._write(
            self.root / "outputs/frontend/10_planned/component-registry.yaml",
            {
                "schema_version": 1,
                "document_type": "component-registry",
                "components": [
                    {
                        "capability_id": "CONTROL.BUTTON",
                        "name_zh": "按钮",
                        "category": "control",
                        "canonical_implementation": {
                            "component": "MasterButton",
                            "file": "src/shared/ui/MasterButton.vue",
                        },
                    }
                ],
            },
        )
        self._write_source("src/shared/ui/MasterButton.vue", "<template><button /></template>")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertNotIn("component-not-in-registry", rules, report["violations"])

    def test_unregistered_component_flagged(self) -> None:
        # A shared/ui component with no registry entry must be flagged.
        self._write_source("src/shared/ui/UnregisteredWidget.vue", "<template><div /></template>")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertIn("component-not-in-registry", rules)

    def test_shared_lib_utility_not_flagged_as_component(self) -> None:
        # Utility modules under src/shared/lib and vendor adapter dirs are not UI
        # components, so component-not-in-registry must not flag them.
        self._write_source("src/shared/lib/calc/engine.ts", "export function calc() {}")
        self._write_source("src/shared/lib/http/config.ts", "export const base = '/api'")
        self._write_source("src/shared/grid/ag-grid-locale.ts", "export const locale = {}")
        self._write_source("src/shared/element-plus/index.ts", "export * from 'element-plus'")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertNotIn("component-not-in-registry", rules, report["violations"])

    def test_component_test_file_not_flagged(self) -> None:
        # Component test/spec files (e.g. React Foo.test.tsx) are not components
        # themselves and must be skipped.
        self._write_source("src/components/Button.test.tsx", "export default function Button() { return null; }")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertNotIn("component-not-in-registry", rules, report["violations"])

    def test_unregistered_component_in_fallback_dir_flagged(self) -> None:
        # The fallback dirs src/components/ and src/ui/ are still checked.
        self._write_source("src/components/UnregisteredWidget.vue", "<template><div /></template>")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertIn("component-not-in-registry", rules)

    def test_deprecated_rule_is_skipped_by_scanner(self) -> None:
        # 字典化：ai-coding-forbidden-rules.yaml 里 component-not-in-registry 标
        # deprecated，scanner 读 registry 后跳过该规则（不再误报）。
        self._write(
            self.root / "outputs/frontend/10_planned/ai-coding-forbidden-rules.yaml",
            {
                "schema_version": 1,
                "document_type": "ai-coding-forbidden-rules",
                "rules": [
                    {"id": "RULE.component-not-in-registry", "status": "deprecated",
                     "rule_id": "component-not-in-registry", "severity": "blocker",
                     "description": "deprecated"},
                    {"id": "RULE.watch-effect-write-request", "status": "active",
                     "rule_id": "watch-effect-write-request", "severity": "blocker",
                     "description": "active"},
                ],
            },
        )
        self._write_source("src/shared/ui/UnregisteredWidget.vue", "<template><div /></template>")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertNotIn("component-not-in-registry", rules)

    def test_column_order_and_approve_button_not_flagged_as_business_rule(self) -> None:
        # 复盘 §7.3 + 裁定 D3：order/reject/approve 单词歧义过大（列序
        # column order、审批动作按钮 approve），单独出现不作为业务规则证据。
        self._write_source("src/pages/QueryLedgerPage.vue", """
<script setup>
const order = consumeLegacyLedgerColumnOrder(DEFAULT_COLUMN_ORDER);
if (order.length > 3) { resetColumns(); }
const stored = payload.order;
if (approve) { submitForm(); }
</script>
""")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env=UTF8_ENV,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        rules = {v["rule"] for v in report["violations"]}
        self.assertNotIn("business-rule-in-page", rules)

    def test_compound_order_identifiers_still_flagged(self) -> None:
        # 复合业务标识仍必须报：驼峰 / 成员访问两种形态。
        self._write_source("src/pages/OrderList.vue", """
export function OrderList() {
  if (orderStatus === 'paid') { showPaid(); }
  if (order.status === 'refund') { showRefund(); }
  if (rejectAction) { confirmReject(); }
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
        self.assertGreaterEqual(
            sum(1 for v in report["violations"] if v["rule"] == "business-rule-in-page"),
            3,
        )


if __name__ == "__main__":
    unittest.main()
