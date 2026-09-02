"""Integration tests for the session gap-ledger reminder (复盘 §二.6, 批次6).

pomaster.py maintain/closeout 收尾输出的 ``session_gap_reminders``（非阻断）：
- THREE-WAY-RECONCILIATION.yaml 缺失 -> 提醒产出差距清单；
- 早于最近维护收据 -> 提醒刷新对账；
- 其余情况静默。
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
POMASTER_SCRIPT = PACKAGE_ROOT / "scripts/pomaster.py"

REPORT_REL = "outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml"
RECEIPTS_REL = "outputs/frontend/20_verified/receipts"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SessionGapReminderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pomaster = _load_module("pomaster_gap_test", POMASTER_SCRIPT)

    def _write_report(self) -> None:
        path = self.root / REPORT_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("document_type: three-way-reconciliation-report\n", encoding="utf-8")

    def _write_receipt(self) -> None:
        path = self.root / RECEIPTS_REL / "t1.maintenance.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("document_type: frontend-maintenance-receipt\n", encoding="utf-8")

    def _set_times(self, report_epoch: float, receipt_epoch: float) -> None:
        os.utime(self.root / REPORT_REL, (report_epoch, report_epoch))
        os.utime(self.root / RECEIPTS_REL / "t1.maintenance.yaml", (receipt_epoch, receipt_epoch))

    def test_missing_report_reminds(self) -> None:
        reminders = self.pomaster._session_gap_reminders(self.root)
        self.assertEqual(1, len(reminders), reminders)
        self.assertIn("缺失", reminders[0])

    def test_stale_report_reminds(self) -> None:
        self._write_report()
        self._write_receipt()
        now = time.time()
        self._set_times(now - 3600, now)
        reminders = self.pomaster._session_gap_reminders(self.root)
        self.assertEqual(1, len(reminders), reminders)
        self.assertIn("过期", reminders[0])

    def test_fresh_report_stays_silent(self) -> None:
        self._write_report()
        self._write_receipt()
        now = time.time()
        self._set_times(now, now - 3600)
        self.assertEqual([], self.pomaster._session_gap_reminders(self.root))

    def test_report_without_receipts_stays_silent(self) -> None:
        self._write_report()
        self.assertEqual([], self.pomaster._session_gap_reminders(self.root))


if __name__ == "__main__":
    unittest.main()
