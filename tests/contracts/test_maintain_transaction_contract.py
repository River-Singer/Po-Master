"""Contract baseline for the 08-11 maintain/transaction core (PR-5 deliverable 1).

These tests are written BEFORE any PR-5 implementation change and lock the
current behavior of ``scripts/pomaster_transaction.py`` (journal / O_EXCL lock /
CAS / backup / rollback semantics, the five stable maintenance error codes,
intent-stable idempotent ``event_id`` replay) plus the maintain
classification-execution orchestration invariants of ``scripts/pomaster.py``
that PR-5 must not alter:

- the five stable error code literals and their envelope contract;
- ``event_id`` is intent-stable (no wall clock) and replay of the same event
  never creates a second immutable event;
- ``commit()`` is transactional: an injected mid-commit failure rolls every
  target back to its pre-plan bytes (no half-written state), stamps the
  journal ``rolled_back``, and releases the writer lock;
- ``commit()`` CAS: post-plan target drift is CONTENT_CONFLICT, non-target
  evidence drift is EVIDENCE_DRIFT, an already-current plan revalidates bytes;
- ``classify_maintenance_admission`` keeps the four admission classes and the
  four error paths separated;
- root maintain plans and commits the aggregate event chain and the root
  current-state projection in one transaction, with the root state as the
  terminal write.

They must stay green across the whole PR-5 change set: they are the "commit()
semantics zero-change" proof required by PRD §3.3.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from pomaster_transaction import (  # noqa: E402
    JOURNAL_ROOT,
    MAINTENANCE_ERROR_CODES,
    ROOT_MAINTENANCE_STATE_PATH,
    STATE_PATH,
    MaintenanceError,
    TransactionError,
    build_maintenance_event,
    canonical,
    classify_maintenance_admission,
    commit,
    ensure_immutable_event,
    event_id,
    sha256,
    verify_event_chain,
    verify_event_chain_tip,
    _lock,
)

_POMASTER_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_contract_baseline", PACKAGE_ROOT / "scripts/pomaster.py"
)
assert _POMASTER_SPEC is not None and _POMASTER_SPEC.loader is not None
_POMASTER_MODULE = importlib.util.module_from_spec(_POMASTER_SPEC)
_POMASTER_SPEC.loader.exec_module(_POMASTER_MODULE)

ROOT_EVENT_ROOT = "outputs/audit/maintenance-events"


def _observed(
    authority: str = "auth-1", facts: str = "facts-1", artifact: str = "artifact-1"
) -> dict[str, str | None]:
    return {
        "authority_sha256": authority,
        "facts_sha256": facts,
        "artifact_sha256": artifact,
    }


def _sample_event(event_id_override: str | None = None, **overrides) -> dict:
    body: dict = {
        "schema_version": 1,
        "document_type": "what-frontend-coding-should-do-maintenance-event",
        "component_id": "what-frontend-coding-should-do",
        "subject_id": "frontend-delivery-current-state",
        "previous_event_id": None,
        "event_type": "provenance-advance",
        "task_id": "TASK-CONTRACT",
        "review_range": "base..head",
        "actor": "contract-tester",
        "reason": "lock the transaction contract baseline",
        "maintained_at": "2026-08-24T10:00:00+08:00",
        "evidence": [],
        "before": _observed("auth-0", "facts-0", "artifact-0"),
        "after": _observed(),
        "changed_outputs": [],
        "compatibility_view": "outputs/frontend/20_verified/receipts/TASK-CONTRACT.maintenance.yaml",
    }
    body.update(overrides)
    body["event_id"] = event_id_override or event_id(body)
    return body


class StableErrorCodesContract(unittest.TestCase):
    def test_error_code_literals_are_locked_to_exactly_five(self) -> None:
        self.assertEqual(
            frozenset(
                {
                    "MAINTAIN_REBIND_REQUIRED",
                    "MAINTAIN_TAKEOVER_REQUIRED",
                    "MAINTAIN_CONTENT_CONFLICT",
                    "MAINTAIN_EVIDENCE_DRIFT",
                    "MAINTAIN_EVENT_COLLISION",
                }
            ),
            MAINTENANCE_ERROR_CODES,
        )

    def test_unknown_error_code_is_rejected_at_construction(self) -> None:
        # The code is assembled at runtime so the package-wide AST guard
        # (every literal MaintenanceError code must be a stable code) does not
        # see a literal unknown code here; the rejection behavior is the point.
        unknown_code = "MAINTAIN_SOMETHING" + "_NEW"
        with self.assertRaises(ValueError):
            MaintenanceError(
                unknown_code, "message", hash_type=None,
                conflict_object="x", expected=None, actual=None,
                retryable=False, recovery_action="r",
            )

    def test_error_envelope_carries_the_full_stable_shape(self) -> None:
        error = MaintenanceError(
            "MAINTAIN_CONTENT_CONFLICT", "conflict message",
            hash_type="artifact_sha256", conflict_object="outputs/a.yaml",
            expected="e", actual="a", retryable=True, recovery_action="rerun",
        )
        self.assertEqual(
            {
                "code": "MAINTAIN_CONTENT_CONFLICT",
                "message": "conflict message",
                "hash_type": "artifact_sha256",
                "conflict_object": "outputs/a.yaml",
                "expected": "e",
                "actual": "a",
                "retryable": True,
                "recovery_action": "rerun",
            },
            error.as_dict(),
        )
        self.assertIsInstance(error, TransactionError)


class EventIdempotencyContract(unittest.TestCase):
    def test_event_id_is_intent_stable_without_wall_clock(self) -> None:
        first = _sample_event()
        second = _sample_event()
        second.pop("event_id")
        self.assertEqual(first["event_id"], event_id(second))
        self.assertTrue(first["event_id"].startswith("ME-"))
        self.assertEqual(32 + len("ME-"), len(first["event_id"]))

    def test_event_id_is_sensitive_to_payload_changes(self) -> None:
        base = _sample_event()
        mutated = _sample_event(task_id="TASK-OTHER")
        self.assertNotEqual(base["event_id"], mutated["event_id"])

    def test_build_maintenance_event_requires_actor_and_reason(self) -> None:
        with self.assertRaises(MaintenanceError) as captured:
            build_maintenance_event(
                component_id="c", subject_id="s", previous_event_id=None,
                task_id="t", review_range="r", actor=" ", reason="x",
                maintained_at="2026-08-24T10:00:00+08:00", event_type="provenance-advance",
                before={}, after={}, evidence=[], changed_outputs=[],
                compatibility_view="outputs/frontend/20_verified/receipts/t.maintenance.yaml",
            )
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", captured.exception.code)

    def test_build_maintenance_event_requires_timezone_aware_time(self) -> None:
        for bad_time in ("2026-08-24T10:00:00", "not-a-time"):
            with self.assertRaises(MaintenanceError) as captured:
                build_maintenance_event(
                    component_id="c", subject_id="s", previous_event_id=None,
                    task_id="t", review_range="r", actor="a", reason="r",
                    maintained_at=bad_time, event_type="provenance-advance",
                    before={}, after={}, evidence=[], changed_outputs=[],
                    compatibility_view="outputs/frontend/20_verified/receipts/t.maintenance.yaml",
                )
            self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", captured.exception.code)

    def test_built_event_identity_covers_the_whole_unsigned_body(self) -> None:
        event = build_maintenance_event(
            component_id="c", subject_id="s", previous_event_id=None,
            task_id="t", review_range="r", actor="a", reason="reason",
            maintained_at="2026-08-24T10:00:00+08:00", event_type="provenance-advance",
            before=_observed("auth-0", "facts-0", "artifact-0"), after=_observed(),
            evidence=[{"file": "outputs/frontend/20_verified/00_verification-snapshot.yaml", "field": "verified_at", "value": "2026-08-24T09:00:00+08:00", "read_sha256": "deadbeef"}],
            changed_outputs=[], compatibility_view="outputs/frontend/20_verified/receipts/t.maintenance.yaml",
        )
        unsigned = dict(event)
        unsigned.pop("event_id")
        self.assertEqual(event["event_id"], event_id(unsigned))
        self.assertIn("provenance_sha256", event)

    def test_ensure_immutable_event_replay_never_creates_a_second_event(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            event = _sample_event()
            relative, payload, created = ensure_immutable_event(
                root, event_root=ROOT_EVENT_ROOT, event=event
            )
            self.assertTrue(created)
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            replay_relative, replay_payload, replay_created = ensure_immutable_event(
                root, event_root=ROOT_EVENT_ROOT, event=event
            )
            self.assertFalse(replay_created)
            self.assertEqual(relative, replay_relative)
            self.assertEqual(payload, replay_payload)
            self.assertEqual(
                [f"{event['event_id']}.yaml"],
                [item.name for item in (root / ROOT_EVENT_ROOT).glob("*.yaml")],
            )

    def test_ensure_immutable_event_rejects_payload_divergence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            event = _sample_event()
            relative, payload, _ = ensure_immutable_event(
                root, event_root=ROOT_EVENT_ROOT, event=event
            )
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(canonical({**event, "reason": "rewritten"}))
            with self.assertRaises(MaintenanceError) as captured:
                ensure_immutable_event(root, event_root=ROOT_EVENT_ROOT, event=event)
            self.assertEqual("MAINTAIN_EVENT_COLLISION", captured.exception.code)


class AdmissionClassificationContract(unittest.TestCase):
    def test_four_admission_classes_and_four_error_paths(self) -> None:
        previous = {"after": _observed()}
        observed = _observed()
        # authority/facts/artifact unchanged -> provenance advance
        self.assertEqual(
            "provenance-advance",
            classify_maintenance_admission(
                subject_id="s", previous_event=previous, observed=observed
            ),
        )
        # authority change + explicit rebind + facts stable -> rebind
        self.assertEqual(
            "rebind",
            classify_maintenance_admission(
                subject_id="s", previous_event=previous,
                observed=_observed(authority="auth-2"), allow_rebind=True,
            ),
        )
        # no prior event + explicit takeover -> takeover
        self.assertEqual(
            "takeover",
            classify_maintenance_admission(
                subject_id="s", previous_event=None, observed=observed,
                allow_takeover=True,
            ),
        )
        # no prior event without takeover authorization -> legacy baseline observed
        self.assertEqual(
            "legacy-baseline-observed",
            classify_maintenance_admission(
                subject_id="s", previous_event=None, observed=observed
            ),
        )
        # prior event without trusted after-state + takeover -> takeover
        self.assertEqual(
            "takeover",
            classify_maintenance_admission(
                subject_id="s", previous_event={"after": None}, observed=observed,
                allow_takeover=True,
            ),
        )

    def test_error_paths_keep_their_stable_codes(self) -> None:
        previous = {"after": _observed()}
        cases = [
            # authority drift without rebind authorization
            (
                dict(observed=_observed(authority="auth-2")),
                "MAINTAIN_REBIND_REQUIRED", False, "authority_sha256",
            ),
            # authority rebind with concurrent facts drift
            (
                dict(observed=_observed(authority="auth-2", facts="facts-2"), allow_rebind=True),
                "MAINTAIN_EVIDENCE_DRIFT", False, "facts_sha256",
            ),
            # facts drift without a current maintenance receipt
            (
                dict(observed=_observed(facts="facts-2")),
                "MAINTAIN_EVIDENCE_DRIFT", False, "facts_sha256",
            ),
            # deterministic artifact drift is retryable
            (
                dict(observed=_observed(artifact="artifact-2")),
                "MAINTAIN_CONTENT_CONFLICT", True, "artifact_sha256",
            ),
            # prior event without trusted after-state and without takeover
            (
                dict(previous_event={"after": None}, observed=_observed()),
                "MAINTAIN_TAKEOVER_REQUIRED", False, None,
            ),
        ]
        for kwargs, code, retryable, hash_type in cases:
            kwargs.setdefault("previous_event", previous)
            with self.assertRaises(MaintenanceError) as captured:
                classify_maintenance_admission(subject_id="s", **kwargs)
            self.assertEqual(code, captured.exception.code)
            self.assertEqual(retryable, captured.exception.retryable)
            self.assertEqual(hash_type, captured.exception.hash_type)


class CommitTransactionalityContract(unittest.TestCase):
    @staticmethod
    def _payloads(root: Path) -> dict[str, bytes]:
        files = {
            "outputs/frontend/20_verified/01_facts.yaml": b'{"facts": 1}\n',
            "outputs/frontend/20_verified/02_matrix.yaml": b'{"matrix": 1}\n',
            STATE_PATH: b'{"state": "frontend"}\n',
            ROOT_MAINTENANCE_STATE_PATH: b'{"state": "root"}\n',
        }
        for relative, payload in files.items():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
        return files

    def test_commit_writes_journal_and_orders_terminal_states_last(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads = self._payloads(root)
            result = commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
            )
            self.assertTrue(result["committed"])
            self.assertEqual("changed", result["decision"])
            # terminal state files are the final writes; the aggregate root
            # state is the very last one (maintenance-contract invariant).
            self.assertEqual(ROOT_MAINTENANCE_STATE_PATH, result["changed_outputs"][-1])
            self.assertEqual(STATE_PATH, result["changed_outputs"][-2])
            journal = json.loads(
                (root / JOURNAL_ROOT / result["transaction_id"] / "journal.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual("committed", journal["state"])
            self.assertFalse(
                (root / JOURNAL_ROOT / result["transaction_id"] / "stage").exists()
            )
            self.assertFalse(
                (root / JOURNAL_ROOT / result["transaction_id"] / "backup").exists()
            )

    def test_commit_is_idempotent_when_already_current(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads = self._payloads(root)
            first = commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
            )
            self.assertTrue(first["committed"])
            before = {
                relative: (root / relative).read_bytes()
                for relative in payloads
            }
            second = commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
                read_set_sha256={
                    relative: sha256(before[relative]) for relative in payloads
                },
            )
            self.assertFalse(second["committed"])
            self.assertEqual("already_current", second["decision"])
            self.assertEqual([], second["changed_outputs"])
            self.assertEqual(before, {relative: (root / relative).read_bytes() for relative in payloads})
            # an already-current plan creates no NEW journal (the committed
            # journal of the first run is retained history)
            journals_after_first = sorted(
                (root / JOURNAL_ROOT).glob("*/journal.json")
            )
            commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
                read_set_sha256={
                    relative: sha256(before[relative]) for relative in payloads
                },
            )
            self.assertEqual(
                journals_after_first,
                sorted((root / JOURNAL_ROOT).glob("*/journal.json")),
            )

    def test_injected_mid_commit_failure_rolls_every_target_back(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = {
                "outputs/frontend/20_verified/01_facts.yaml": b'{"facts": 0}\n',
                STATE_PATH: b'{"state": "old-frontend"}\n',
                ROOT_MAINTENANCE_STATE_PATH: b'{"state": "old-root"}\n',
            }
            for relative, payload in original.items():
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            payloads = self._payloads(root)
            environment = {**os.environ, "POMASTER_FAIL_AFTER_REPLACE": "0"}
            previous = os.environ.get("POMASTER_FAIL_AFTER_REPLACE")
            os.environ["POMASTER_FAIL_AFTER_REPLACE"] = "0"
            try:
                with self.assertRaises(TransactionError):
                    commit(
                        root, task_id="TASK-TX", review_range="base..head",
                        payloads=payloads, source_generation_sha256="gen-1",
                    )
            finally:
                if previous is None:
                    os.environ.pop("POMASTER_FAIL_AFTER_REPLACE", None)
                else:
                    os.environ["POMASTER_FAIL_AFTER_REPLACE"] = previous
            self.assertEqual(environment["POMASTER_FAIL_AFTER_REPLACE"], "0")  # env sanity
            # every pre-existing target is restored byte-exact; new files are gone
            self.assertEqual(original[STATE_PATH], (root / STATE_PATH).read_bytes())
            self.assertEqual(
                original[ROOT_MAINTENANCE_STATE_PATH],
                (root / ROOT_MAINTENANCE_STATE_PATH).read_bytes(),
            )
            self.assertEqual(
                original["outputs/frontend/20_verified/01_facts.yaml"],
                (root / "outputs/frontend/20_verified/01_facts.yaml").read_bytes(),
            )
            self.assertFalse((root / "outputs/frontend/20_verified/02_matrix.yaml").exists())
            journals = sorted((root / JOURNAL_ROOT).glob("*/journal.json"))
            self.assertEqual(1, len(journals))
            journal = json.loads(journals[0].read_text(encoding="utf-8"))
            self.assertEqual("rolled_back", journal["state"])
            # the failed transaction released the writer lock: a retry works
            retry = commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
            )
            self.assertTrue(retry["committed"])

    def test_post_plan_target_drift_is_content_conflict_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads = self._payloads(root)
            (root / "outputs/frontend/20_verified/01_facts.yaml").parent.mkdir(
                parents=True, exist_ok=True
            )
            (root / "outputs/frontend/20_verified/01_facts.yaml").write_bytes(b'{"facts": 9}\n')
            read_set = {
                "outputs/frontend/20_verified/01_facts.yaml": sha256(b'{"facts": 9}\n')
            }
            (root / "outputs/frontend/20_verified/01_facts.yaml").write_bytes(b'{"facts": 8}\n')
            with self.assertRaises(MaintenanceError) as captured:
                commit(
                    root, task_id="TASK-TX", review_range="base..head",
                    payloads=payloads, source_generation_sha256="gen-1",
                    read_set_sha256=read_set,
                )
            self.assertEqual("MAINTAIN_CONTENT_CONFLICT", captured.exception.code)
            self.assertEqual(b'{"facts": 8}\n', (root / "outputs/frontend/20_verified/01_facts.yaml").read_bytes())

    def test_post_plan_evidence_drift_is_evidence_drift(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads = self._payloads(root)
            evidence = root / "outputs/frontend/20_verified/00_verification-snapshot.yaml"
            evidence.parent.mkdir(parents=True, exist_ok=True)
            evidence.write_bytes(b'{"v": 1}\n')
            read_set = {"outputs/frontend/20_verified/00_verification-snapshot.yaml": sha256(b'{"v": 1}\n')}
            evidence.write_bytes(b'{"v": 2}\n')
            with self.assertRaises(MaintenanceError) as captured:
                commit(
                    root, task_id="TASK-TX", review_range="base..head",
                    payloads=payloads, source_generation_sha256="gen-1",
                    read_set_sha256=read_set,
                )
            self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", captured.exception.code)

    def test_writer_lock_is_exclusive_and_blocks_commit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads = self._payloads(root)
            descriptor, lock_path = _lock(root)
            try:
                with self.assertRaises(TransactionError) as captured:
                    commit(
                        root, task_id="TASK-TX", review_range="base..head",
                        payloads=payloads, source_generation_sha256="gen-1",
                    )
                self.assertIn("writer lock is held", str(captured.exception))
            finally:
                os.close(descriptor)
                lock_path.unlink(missing_ok=True)
            retry = commit(
                root, task_id="TASK-TX", review_range="base..head",
                payloads=payloads, source_generation_sha256="gen-1",
            )
            self.assertTrue(retry["committed"])


class EventChainVerificationContract(unittest.TestCase):
    def _root_with_event(self) -> tuple[Path, dict]:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(_remove_tree, root)
        event = _sample_event(
            document_type="pomaster-maintenance-event",
            component_id="pomaster-root",
            subject_id="pomaster-delivery-current-state",
        )
        relative, payload, _ = ensure_immutable_event(
            root, event_root=ROOT_EVENT_ROOT, event=event
        )
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return root, event

    def test_verifies_the_tip_through_genesis(self) -> None:
        root, event = self._root_with_event()
        verified = verify_event_chain(
            root, event_root=ROOT_EVENT_ROOT, latest_event_id=event["event_id"]
        )
        self.assertEqual(event["event_id"], verified["event_id"])

    def test_missing_tip_is_evidence_drift(self) -> None:
        root, _event = self._root_with_event()
        with self.assertRaises(MaintenanceError) as captured:
            verify_event_chain_tip(
                root, event_root=ROOT_EVENT_ROOT, latest_event_id="ME-DOESNOTEXIST"
            )
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", captured.exception.code)

    def test_identity_and_byte_tampering_is_event_collision(self) -> None:
        root, event = self._root_with_event()
        path = root / f"{ROOT_EVENT_ROOT}/{event['event_id']}.yaml"
        # non-canonical bytes
        path.write_bytes(canonical(event) + b" ")
        with self.assertRaises(MaintenanceError) as captured:
            verify_event_chain_tip(
                root, event_root=ROOT_EVENT_ROOT, latest_event_id=event["event_id"]
            )
        self.assertEqual("MAINTAIN_EVENT_COLLISION", captured.exception.code)
        # body edit that keeps a canonical shape
        path.write_bytes(canonical({**event, "reason": "tampered"}))
        with self.assertRaises(MaintenanceError) as captured:
            verify_event_chain_tip(
                root, event_root=ROOT_EVENT_ROOT, latest_event_id=event["event_id"]
            )
        self.assertEqual("MAINTAIN_EVENT_COLLISION", captured.exception.code)

    def test_chain_cycle_is_event_collision(self) -> None:
        root, event = self._root_with_event()
        looped = _sample_event(
            document_type="pomaster-maintenance-event",
            component_id="pomaster-root",
            subject_id="pomaster-delivery-current-state",
            previous_event_id=event["event_id"],
        )
        cyclic = dict(looped)
        cyclic["previous_event_id"] = None
        cyclic["event_id"] = event_id(cyclic)
        cyclic["previous_event_id"] = cyclic["event_id"]
        relative, payload, _ = ensure_immutable_event(
            root, event_root=ROOT_EVENT_ROOT, event=cyclic
        )
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        with self.assertRaises(MaintenanceError) as captured:
            verify_event_chain(
                root, event_root=ROOT_EVENT_ROOT, latest_event_id=cyclic["event_id"]
            )
        self.assertEqual("MAINTAIN_EVENT_COLLISION", captured.exception.code)


class MaintainOrchestrationInvariantContract(unittest.TestCase):
    """Lock the plan/commit orchestration shape PR-5 builds the decision lane on."""

    @staticmethod
    def _args(root: Path, task_id: str, review_range: str) -> argparse.Namespace:
        return argparse.Namespace(
            project_root=root, command="maintain", task_id=task_id,
            review_range=review_range, lane="frontend",
            reviewed_path=["docs/README.md"], actor="POMASTER-OWNER",
            reason="contract baseline maintenance",
            maintained_at="2026-08-24T10:00:00+08:00", reviewed_at=None,
            compile_indexes=False,
        )

    def test_root_maintain_commits_event_chain_and_root_state_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads, metadata = _POMASTER_MODULE._plan(
                self._args(root, "TASK-BASE-A", "base..a")
            )
            self.assertEqual([], metadata["relevant_components"])
            root_event = metadata["root_event"]
            self.assertIn("event_id", root_event)
            self.assertIn(f"{ROOT_EVENT_ROOT}/{root_event['event_id']}.yaml", payloads)
            # the root current-state projection is part of the same transaction
            self.assertIn(ROOT_MAINTENANCE_STATE_PATH, payloads)
            # the plan binds the CAS baseline for every write target
            self.assertEqual(sorted(payloads), sorted(metadata["read_set_sha256"]))
            result = _POMASTER_MODULE.commit(
                root, task_id="TASK-BASE-A", review_range="base..a",
                payloads=payloads,
                source_generation_sha256=metadata["source_generation_sha256"],
                read_set_sha256=metadata["read_set_sha256"],
            )
            self.assertTrue(result["committed"])
            # root state is the terminal write
            self.assertEqual(ROOT_MAINTENANCE_STATE_PATH, result["changed_outputs"][-1])
            # the committed chain verifies through genesis
            verified = verify_event_chain(
                root, event_root=ROOT_EVENT_ROOT,
                latest_event_id=root_event["event_id"],
            )
            self.assertEqual(root_event["event_id"], verified["event_id"])

    def test_followup_maintain_appends_a_new_intent_stable_event(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payloads_a, metadata_a = _POMASTER_MODULE._plan(
                self._args(root, "TASK-BASE-A", "base..a")
            )
            _POMASTER_MODULE.commit(
                root, task_id="TASK-BASE-A", review_range="base..a",
                payloads=payloads_a,
                source_generation_sha256=metadata_a["source_generation_sha256"],
                read_set_sha256=metadata_a["read_set_sha256"],
            )
            payloads_b, metadata_b = _POMASTER_MODULE._plan(
                self._args(root, "TASK-BASE-B", "a..b")
            )
            self.assertTrue(metadata_b["root_event_created"])
            self.assertEqual(
                metadata_a["root_event"]["event_id"],
                metadata_b["root_event"]["previous_event_id"],
            )
            _POMASTER_MODULE.commit(
                root, task_id="TASK-BASE-B", review_range="a..b",
                payloads=payloads_b,
                source_generation_sha256=metadata_b["source_generation_sha256"],
                read_set_sha256=metadata_b["read_set_sha256"],
            )
            events = sorted(
                (root / ROOT_EVENT_ROOT).glob("*.yaml")
            )
            self.assertEqual(2, len(events))
            tip = verify_event_chain(
                root, event_root=ROOT_EVENT_ROOT,
                latest_event_id=metadata_b["root_event"]["event_id"],
            )
            self.assertEqual(
                metadata_a["root_event"]["event_id"], tip["previous_event_id"]
            )


def _remove_tree(root: Path) -> None:
    import shutil

    shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
