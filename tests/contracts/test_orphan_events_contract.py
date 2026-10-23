"""P2-1 (PM-MNT-04): orphaned immutable events are never a legacy baseline."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from pomaster_transaction import (  # noqa: E402
    MaintenanceError,
    build_maintenance_event,
    detect_orphan_events,
    orphan_events_error,
)

EVENT_ROOT = "outputs/frontend/20_verified/maintenance-events"


def _event(**extra) -> dict:
    return build_maintenance_event(
        component_id="what-frontend-coding-should-do",
        subject_id="frontend-delivery-current-state",
        previous_event_id=None,
        task_id="TASK-A",
        review_range="a..b",
        actor="owner",
        reason="takeover",
        maintained_at="2026-07-15T10:00:00+08:00",
        event_type="takeover",
        before={"authority_sha256": None},
        after={"authority_sha256": None},
        evidence=[],
        changed_outputs=[],
        compatibility_view="outputs/frontend/20_verified/receipts/TASK-A.maintenance.yaml",
        **extra,
    )


class DetectOrphanEventsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_missing_directory_has_no_orphans(self) -> None:
        self.assertEqual([], detect_orphan_events(self.root, EVENT_ROOT))

    def test_only_event_bodies_count_and_reachable_ids_are_excluded(self) -> None:
        directory = self.root / EVENT_ROOT
        directory.mkdir(parents=True)
        first = "ME-" + "A" * 32
        second = "ME-" + "B" * 32
        for name in (
            f"{first}.yaml", f"{first}.receipt.yaml", f"{second}.yaml",
            "ME-short.yaml", "notes.yaml", ".ME-" + "C" * 32 + ".yaml.stage",
        ):
            (directory / name).write_text("{}", encoding="utf-8")
        (directory / ("ME-" + "D" * 32 + ".yaml")).mkdir()
        self.assertEqual([first, second], detect_orphan_events(self.root, EVENT_ROOT))
        self.assertEqual([second], detect_orphan_events(self.root, EVENT_ROOT, chain_event_ids=[first]))

    def test_error_envelope_is_takeover_required_with_bounded_details(self) -> None:
        orphaned = [f"ME-{index:032X}" for index in range(60)]
        error = orphan_events_error(
            subject_id="frontend-delivery-current-state",
            state_path="outputs/frontend/20_verified/08_current-state.yaml",
            event_root=EVENT_ROOT,
            orphaned=orphaned,
            takeover_command="pomaster takeover",
        )
        self.assertIsInstance(error, MaintenanceError)
        payload = error.as_dict()
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", payload["code"])
        self.assertEqual("ORPHAN_EVENTS", payload["reason_code"])
        self.assertEqual(50, len(payload["details"]["orphaned_event_ids"]))
        self.assertFalse(payload["retryable"])
        self.assertIn("pomaster takeover", payload["recovery_commands"])
        self.assertIn("git checkout -- outputs/frontend/20_verified/08_current-state.yaml", payload["recovery_commands"])


class ExtraEventFieldsTests(unittest.TestCase):
    def test_extra_fields_ride_the_event_identity(self) -> None:
        plain = _event()
        recorded = _event(extra_fields={"orphaned_event_ids": ["ME-" + "A" * 32]})
        self.assertNotIn("orphaned_event_ids", plain)
        self.assertEqual(["ME-" + "A" * 32], recorded["orphaned_event_ids"])
        self.assertNotEqual(plain["event_id"], recorded["event_id"])
        self.assertEqual(plain["event_id"], _event(extra_fields=None)["event_id"])

    def test_extra_fields_cannot_shadow_core_fields(self) -> None:
        for key in ("event_type", "after", "event_id", "previous_event_id"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                _event(extra_fields={key: "forged"})


if __name__ == "__main__":
    unittest.main()
