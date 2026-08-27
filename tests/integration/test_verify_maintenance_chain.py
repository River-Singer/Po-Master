"""Integration tests for verify_maintenance_chain.py (F15, PR-9, PRD §3.6/S12).

Coverage:

- full verification reports tip/genesis/cumulative count; empty chain -> honest
  no-chain outcome;
- ``--write-checkpoint`` refuses dry-run, requires a full passing verification,
  pins {genesis_event_id, last_event_id, cumulative_event_count,
  chain_head_sha256, created_at, created_by}, treats a given checkpoint index
  as immutable (identical rewrite = no-op, conflicting bytes = refusal);
- incremental verification after growth re-verifies only the suffix past the
  anchor; totals cross-check the maintenance-state counters;
- fail-closed degradation: tampered checkpoint hash/id/count or an anchor that
  predates a takeover-restarted genesis NEVER passes silently - the verifier
  falls back to a full pass and reports checkpoint_valid=false with reasons;
- corrupted events inside the verifiable region fail closed with the stable
  MAINTAIN_* error surface;
- the frontend chain walker verifies per-event typed receipts (missing receipt
  -> MAINTAIN_EVIDENCE_DRIFT).
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from pomaster_transaction import (  # noqa: E402
    build_maintenance_event,
    canonical,
    event_id as compute_event_id,
    sha256,
)

TOOL = PACKAGE_ROOT / "scripts/verify_maintenance_chain.py"
CLI_PATH = PACKAGE_ROOT / "scripts/pomaster.py"

_POMASTER_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_checkpoint_tests", CLI_PATH
)
assert _POMASTER_SPEC is not None and _POMASTER_SPEC.loader is not None
POMASTER = importlib.util.module_from_spec(_POMASTER_SPEC)
_POMASTER_SPEC.loader.exec_module(POMASTER)

ROOT_STATE_REL = "outputs/audit/maintenance-current-state.yaml"
ROOT_EVENTS_REL = "outputs/audit/maintenance-events"
CHECKPOINTS_REL = "outputs/audit/maintenance-checkpoints/audit"
FRONTEND_STATE_REL = "outputs/frontend/20_verified/08_current-state.yaml"
FRONTEND_EVENTS_REL = "outputs/frontend/20_verified/maintenance-events"
CHECKPOINT_WRITE_ARGS = (
    "--write-checkpoint", "--confirm",
    "--actor", "op-agent", "--created-at", "2026-08-27T12:00:00+08:00",
)


class _Project:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def path(self, relative: str) -> Path:
        return self.root.joinpath(*Path(relative).parts)

    def run_tool(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(TOOL), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        )

    @staticmethod
    def payload(result: subprocess.CompletedProcess) -> dict:
        stream = result.stdout if result.stdout.strip() else result.stderr
        return json.loads(stream)

    # -- deterministic chain construction ---------------------------------

    def build_root_chain(self, *, segments: int, tag: str = "seg") -> list[dict]:
        """Write `segments` root-chain events with intent-stable ids.

        Re-invocations with a larger count deterministically EXTEND the chain:
        earlier segments produce byte-identical payloads (and therefore the
        same ME- ids), so their files are overwritten in place unchanged.
        """

        events: list[dict] = []
        previous_id: str | None = None
        for index in range(segments):
            provenance = {
                "task_id": f"TASK-{tag}-{index}", "review_range": "base..head",
                "actor": f"trellis-task:{tag}-{index}",
                "reason": f"{tag} segment {index}",
                "maintained_at": f"2026-08-27T1{index}:00:00+08:00",
                "components": [],
            }
            body = {
                "schema_version": 1,
                "document_type": "pomaster-maintenance-event",
                "subject_id": "pomaster-delivery-current-state",
                "previous_event_id": previous_id,
                **provenance,
                "provenance_sha256": sha256(canonical(provenance)),
            }
            body["event_id"] = compute_event_id(body)
            previous_id = body["event_id"]
            target = self.path(f"{ROOT_EVENTS_REL}/{body['event_id']}.yaml")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(canonical(body))
            events.append(body)
        self.project_write_state(segments, events)
        return events

    def project_write_state(self, segments: int, events: list[dict],
                            state_relative: str = ROOT_STATE_REL) -> None:
        self.write_state(state_relative, events[-1]["event_id"], len(events),
                         events[0]["event_id"])

    def write_state(self, state_relative: str, latest: str | None,
                    count: int, genesis: str | None) -> None:
        document = {
            "document_type": "state-projection",
            "latest_event_id": latest,
            "cumulative_event_count": count,
            "genesis_event_id": genesis,
        }
        target = self.path(state_relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(canonical(document))


class FullVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def test_full_pass_reports_genesis_and_count(self) -> None:
        events = self.project.build_root_chain(segments=3)
        result = self.project.run_tool()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual("full", payload["mode"])
        self.assertEqual(3, payload["cumulative_event_count"])
        self.assertEqual(events[0]["event_id"], payload["genesis_event_id"])
        self.assertEqual(events[-1]["event_id"], payload["tip_event_id"])

    def test_empty_chain_is_reported_honestly(self) -> None:
        payload = self.project.payload(self.project.run_tool())
        self.assertTrue(payload["ok"])
        self.assertEqual("no-chain", payload["decision"])

    def test_full_mode_cross_checks_the_maintenance_state_counters(self) -> None:
        """P3-b：全量模式附 state_cross_check，状态漂移可见但不翻 ok。"""
        events = self.project.build_root_chain(segments=3)
        payload = self.project.payload(self.project.run_tool())
        cross = payload["state_cross_check"]
        self.assertTrue(cross["performed"])
        self.assertTrue(cross["consistent"])
        self.assertEqual(3, cross["state_cumulative_event_count"])
        self.assertEqual(events[0]["event_id"], cross["state_genesis_event_id"])

    def test_state_drift_is_visible_without_flipping_ok(self) -> None:
        self.project.build_root_chain(segments=3)
        # Simulate drift between the transaction-protected projection and the
        # chain (e.g. an operator rewound the counter): full verification still
        # proves the CHAIN, but the divergence is reported, never swallowed.
        state = json.loads(self.project.path(ROOT_STATE_REL).read_text(encoding="utf-8"))
        self.project.write_state(ROOT_STATE_REL, state["latest_event_id"], 99,
                                 state["genesis_event_id"])
        payload = self.project.payload(self.project.run_tool())
        cross = payload["state_cross_check"]
        self.assertTrue(cross["performed"])
        self.assertFalse(cross["consistent"])
        self.assertEqual(99, cross["state_cumulative_event_count"])
        self.assertTrue(payload["ok"])

    def test_legacy_state_without_counters_marks_cross_check_not_performed(self) -> None:
        """Pre-PR-9 状态投影没有计数字段：交叉校验如实记 not-performed。"""
        self.project.build_root_chain(segments=2)
        tip = json.loads(self.project.path(ROOT_STATE_REL).read_text(encoding="utf-8"))
        legacy = {"document_type": "state-projection",
                  "latest_event_id": tip["latest_event_id"]}
        self.project.path(ROOT_STATE_REL).write_bytes(canonical(legacy))
        payload = self.project.payload(self.project.run_tool())
        self.assertTrue(payload["ok"])
        self.assertEqual({"performed": False, "consistent": None},
                         payload["state_cross_check"])

    def test_corrupted_middle_event_fails_closed_even_without_checkpoint(self) -> None:
        events = self.project.build_root_chain(segments=3)
        victim = events[1]
        target = self.project.path(f"{ROOT_EVENTS_REL}/{victim['event_id']}.yaml")
        damaged = json.loads(target.read_text(encoding="utf-8"))
        damaged["reason"] = "post-hoc edited"
        target.write_bytes(canonical(damaged))
        failed = self.project.run_tool()
        self.assertNotEqual(0, failed.returncode)
        self.assertEqual(
            "MAINTAIN_EVENT_COLLISION",
            self.project.payload(failed)["error"]["code"],
        )


class CheckpointWriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def test_dry_run_is_refused_then_confirmed_write_succeeds(self) -> None:
        self.project.build_root_chain(segments=4)
        dry_payload = self.project.payload(
            self.project.run_tool("--write-checkpoint")
        )
        self.assertFalse(dry_payload["ok"])
        self.assertIn("--confirm", dry_payload["errors"][0])
        self.assertFalse(list(self.project.path(CHECKPOINTS_REL).glob("*.yaml")))

        confirmed = self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertEqual(0, confirmed.returncode, confirmed.stdout + confirmed.stderr)
        self.assertTrue(self.project.payload(confirmed)["written"])

    def test_checkpoint_document_pins_required_fields(self) -> None:
        events = self.project.build_root_chain(segments=5)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        document = json.loads(
            self.project.path(f"{CHECKPOINTS_REL}/000005.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual("maintenance-chain-checkpoint", document["document_type"])
        self.assertEqual(events[-1]["event_id"], document["last_event_id"])
        self.assertEqual(events[0]["event_id"], document["genesis_event_id"])
        self.assertEqual(5, document["cumulative_event_count"])
        self.assertEqual(
            sha256(self.project.path(
                f"{ROOT_EVENTS_REL}/{events[-1]['event_id']}.yaml"
            ).read_bytes()),
            document["chain_head_sha256"],
        )
        self.assertEqual("op-agent", document["created_by"])
        self.assertIn("+08:00", document["created_at"])

    def test_same_index_rewrite_is_noop_but_conflicting_content_is_refused(self) -> None:
        self.project.build_root_chain(segments=2)
        first = self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertTrue(self.project.payload(first)["written"])
        again = self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.assertFalse(self.project.payload(again)["written"])

        conflicting_project = _Project()
        self.addCleanup(conflicting_project.cleanup)
        conflicting_project.build_root_chain(segments=2, tag="divergent")
        seed = conflicting_project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertTrue(conflicting_project.payload(seed)["written"])
        checkpoint_path = conflicting_project.path(f"{CHECKPOINTS_REL}/000002.yaml")
        tampered = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        tampered["last_event_id"] = "ME-" + "B" * 32
        checkpoint_path.write_bytes(canonical(tampered))
        conflict = conflicting_project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertNotEqual(0, conflict.returncode)
        self.assertIn("immutable", conflict.stdout)


class IncrementalVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def test_growth_after_checkpoint_verifies_only_the_suffix(self) -> None:
        self.project.build_root_chain(segments=3)
        write = self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.assertEqual(0, write.returncode, write.stdout + write.stderr)
        grown = self.project.build_root_chain(segments=5)

        payload = self.project.payload(
            self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        )
        self.assertEqual("incremental", payload["mode"], payload)
        self.assertEqual(grown[-1]["event_id"], payload["tip_event_id"])
        self.assertEqual(2, payload["verified_suffix_events"])
        self.assertEqual(3, payload["claimed_prefix_events"])
        self.assertEqual(5, payload["cumulative_event_count"])
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["cumulative_count_consistent"])

    def test_suffix_tampering_fails_closed_with_stable_error(self) -> None:
        self.project.build_root_chain(segments=2)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        chain = self.project.build_root_chain(segments=4)
        victim = chain[-2]
        target = self.project.path(f"{ROOT_EVENTS_REL}/{victim['event_id']}.yaml")
        damaged = json.loads(target.read_text(encoding="utf-8"))
        damaged["reason"] = "post-hoc edited reason"
        target.write_bytes(canonical(damaged))
        failed = self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        self.assertNotEqual(0, failed.returncode)
        error_payload = self.project.payload(failed)
        self.assertFalse(error_payload["ok"])
        self.assertEqual(error_payload["error"]["code"], "MAINTAIN_EVENT_COLLISION")

    def test_tampered_count_falls_back_to_full_with_invalid_checkpoint(self) -> None:
        self.project.build_root_chain(segments=3)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.project.build_root_chain(segments=4)
        checkpoint_path = self.project.path(f"{CHECKPOINTS_REL}/000003.yaml")
        document = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        document["cumulative_event_count"] = 99
        checkpoint_path.write_bytes(canonical(document))
        payload = self.project.payload(
            self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        )
        self.assertEqual("full", payload["mode"])
        self.assertFalse(payload["checkpoint_used"])
        self.assertFalse(payload["checkpoint_valid"])
        self.assertIn("disagrees", payload["checkpoint_invalid_reason"])
        self.assertTrue(payload["ok"])
        self.assertEqual(4, payload["cumulative_event_count"])

    def test_tampered_anchor_hash_falls_back_to_full(self) -> None:
        self.project.build_root_chain(segments=3)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.project.build_root_chain(segments=3)
        checkpoint_path = self.project.path(f"{CHECKPOINTS_REL}/000003.yaml")
        document = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        document["chain_head_sha256"] = "f" * 64
        checkpoint_path.write_bytes(canonical(document))
        payload = self.project.payload(
            self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        )
        self.assertEqual("full", payload["mode"])
        self.assertIn("chain_head_sha256", payload["checkpoint_invalid_reason"])
        self.assertTrue(payload["ok"])

    def test_unreachable_anchor_reports_invalid_reasons(self) -> None:
        self.project.build_root_chain(segments=3)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        self.project.build_root_chain(segments=3)
        checkpoint_path = self.project.path(f"{CHECKPOINTS_REL}/000003.yaml")
        document = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        document["last_event_id"] = "ME-NOSUCHANCHOR"
        checkpoint_path.write_bytes(canonical(document))
        payload = self.project.payload(
            self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        )
        self.assertEqual("full", payload["mode"])
        self.assertFalse(payload["checkpoint_valid"])
        self.assertIn("not reachable", payload["checkpoint_invalid_reason"])


class TakeoverRestartTests(unittest.TestCase):
    """takeover 是新信任起源：旧 checkpoint 的锚点不在新链上。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def test_old_checkpoints_do_not_match_a_restarted_genesis(self) -> None:
        self.project.build_root_chain(segments=3)
        self.project.run_tool(*CHECKPOINT_WRITE_ARGS)
        # Takeover semantics: a brand-new genesis replaces the claimed lineage.
        takeover = {
            "schema_version": 1,
            "document_type": "pomaster-maintenance-event",
            "subject_id": "pomaster-delivery-current-state",
            "previous_event_id": None,
            "task_id": "TASK-TAKEOVER", "review_range": "base..head",
            "actor": "agent-new", "reason": "explicit takeover",
            "maintained_at": "2026-08-28T09:00:00+08:00",
            "components": [],
            "provenance_sha256": sha256(canonical({
                "task_id": "TASK-TAKEOVER", "review_range": "base..head",
                "actor": "agent-new", "reason": "explicit takeover",
                "maintained_at": "2026-08-28T09:00:00+08:00",
                "components": [],
            })),
        }
        takeover["event_id"] = compute_event_id(takeover)
        target = self.project.path(f"{ROOT_EVENTS_REL}/{takeover['event_id']}.yaml")
        target.write_bytes(canonical(takeover))
        self.project.write_state(ROOT_STATE_REL, takeover["event_id"], 1, takeover["event_id"])

        payload = self.project.payload(
            self.project.run_tool("--checkpoint-dir", CHECKPOINTS_REL)
        )
        self.assertTrue(payload["ok"])
        self.assertEqual("full", payload["mode"])
        self.assertFalse(payload["checkpoint_used"])
        self.assertFalse(payload["checkpoint_valid"])
        self.assertIn("restart", payload["checkpoint_invalid_reason"])
        self.assertEqual(takeover["event_id"], payload["genesis_event_id"])
        self.assertEqual(1, payload["cumulative_event_count"])


class FrontendReceiptChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    @staticmethod
    def _frontend_event(index: int, previous_id: str | None) -> dict:
        return build_maintenance_event(
            component_id="what-frontend-coding-should-do",
            subject_id="frontend-delivery-current-state",
            previous_event_id=previous_id,
            task_id=f"TASK-FE-{index}",
            review_range="base..head",
            actor=f"trellis-task:TASK-FE-{index}",
            reason=f"frontend maintenance {index}",
            maintained_at=f"2026-08-27T1{index}:00:00+08:00",
            event_type="provenance-advance",
            before={"authority_sha256": None, "facts_sha256": None,
                    "artifact_sha256": None},
            after={"authority_sha256": "a" * 64, "facts_sha256": "b" * 64,
                   "artifact_sha256": "c" * 64},
            evidence=[{"path": "src/a.ts", "sha256": "d" * 64}],
            changed_outputs=[],
            compatibility_view=(
                f"outputs/frontend/20_verified/receipts/TASK-FE-{index}.maintenance.yaml"
            ),
        )

    def test_frontend_walker_verifies_typed_receipts(self) -> None:
        events: list[dict] = []
        previous_id: str | None = None
        for index in range(2):
            event = self._frontend_event(index, previous_id)
            previous_id = event["event_id"]
            events.append(event)
        for event in events:
            event_path = self.project.path(f"{FRONTEND_EVENTS_REL}/{event['event_id']}.yaml")
            event_path.parent.mkdir(parents=True, exist_ok=True)
            event_path.write_bytes(canonical(event))
            receipt = {
                "schema_version": 1,
                "document_type": "frontend-maintenance-event-receipt",
                "component_id": event["component_id"],
                "task_id": event["task_id"],
                "review_range": event["review_range"],
                "event_id": event["event_id"],
                "event_ref": f"{FRONTEND_EVENTS_REL}/{event['event_id']}.yaml",
                "event_sha256": sha256(event_path.read_bytes()),
            }
            self.project.path(
                f"{FRONTEND_EVENTS_REL}/{event['event_id']}.receipt.yaml"
            ).write_bytes(canonical(receipt))
        self.project.write_state(FRONTEND_STATE_REL, events[-1]["event_id"],
                                 len(events), events[0]["event_id"])

        verified = self.project.run_tool("--chain", "frontend")
        self.assertEqual(0, verified.returncode, verified.stdout + verified.stderr)
        payload = self.project.payload(verified)
        self.assertEqual(2, payload["cumulative_event_count"])

    def test_missing_frontend_receipt_fails_closed(self) -> None:
        event = self._frontend_event(9, None)
        event_path = self.project.path(f"{FRONTEND_EVENTS_REL}/{event['event_id']}.yaml")
        event_path.parent.mkdir(parents=True, exist_ok=True)
        event_path.write_bytes(canonical(event))
        self.project.write_state(FRONTEND_STATE_REL, event["event_id"], 1, event["event_id"])
        failed = self.project.run_tool("--chain", "frontend")
        self.assertNotEqual(0, failed.returncode)
        self.assertEqual(
            "MAINTAIN_EVIDENCE_DRIFT",
            self.project.payload(failed)["error"]["code"],
        )


if __name__ == "__main__":
    unittest.main()
