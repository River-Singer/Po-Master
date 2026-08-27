"""Integration tests for the Architecture Challenge lane (F11, PR-9, PRD ch.9).

Scenario coverage (PRD §0 regression anchors + PR-6 review hard condition):

- S9 全链: a coding-lane agent that finds the architecture cannot hold the
  requirement submits an arch-challenge event - accepted onto the root
  maintenance chain with the six-category routing stored as decision advice;
- S9 反例: the challenge does NOT exempt anything - after acceptance, the same
  requirement pushed straight through the Authority gate (the S3/S4 mechanism)
  is still DENIED fail-closed;
- zero-write intent: the only mutated outputs are the immutable event file and
  the audit maintenance state projection (before==after observation);
- envelope backward compatibility: without a challenge section the root event
  keeps the exact pre-PR-5 byte shape; with one, exactly the ``challenge`` key
  is added (PR-5 optional-injection pattern);
- idempotency: verbatim replay reuses the tip (no append); two DIFFERENT
  challenges colliding on the same task/review/actor/reason/time six-tuple
  still produce two events (the challenge rides the payload hash and the
  six-tuple+section equality guard), and a subsequent normal maintain can
  never claim the challenge event as its own;
- read-only replay query: ``arch-challenge --list`` recovers challenges from
  the immutable chain (no parallel factsource);
- D8 linkage: manage_acr create accepts --source-ref naming the challenge
  event, so an EVOLUTION_REQUIRED challenge walks into ACR PROPOSED;
- closeout wiring lives in evaluate_semantic_completeness / reconcile_three_way
  (see their own test files).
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

from pomaster_transaction import canonical, event_id, sha256  # noqa: E402

_POMASTER_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_challenge_tests", PACKAGE_ROOT / "scripts/pomaster.py"
)
assert _POMASTER_SPEC is not None and _POMASTER_SPEC.loader is not None
POMASTER_MODULE = importlib.util.module_from_spec(_POMASTER_SPEC)
_POMASTER_SPEC.loader.exec_module(POMASTER_MODULE)

CLI = PACKAGE_ROOT / "scripts/pomaster.py"
GATE_PIPELINE = (
    PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/run_gate_pipeline.py"
)
MANAGE_ACR = PACKAGE_ROOT / "components/what-architect-should-do/scripts/manage_acr.py"

ROOT_EVENTS = "outputs/audit/maintenance-events"
ROOT_STATE = "outputs/audit/maintenance-current-state.yaml"
STACK_BASELINE_REL = "outputs/frontend/10_planned/stack-baseline.yaml"
MAINTAINED_AT = "2026-08-27T10:00:00+08:00"
TASK = "TASK-CHALLENGE"

LEGACY_ROOT_EVENT_KEYS = {
    "schema_version", "document_type", "subject_id", "previous_event_id",
    "task_id", "review_range", "actor", "reason", "maintained_at",
    "components", "provenance_sha256", "event_id",
}


def _write_json(path: Path, document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(document))


class _Project:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.add_cleanup = self.tmp.cleanup

    def run(self, *args: str, tool: Path = CLI) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(tool), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        )

    @staticmethod
    def payload(result: subprocess.CompletedProcess) -> dict:
        stream = result.stdout if result.stdout.strip() else result.stderr
        return json.loads(stream)

    def write_baseline(self) -> Path:
        target = self.root.joinpath(*Path(STACK_BASELINE_REL).parts)
        _write_json(target, {
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": [{
                "capability_id": "FORMULA.ENGINE", "technology": "fixed-formula",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["formula-set-is-fixed"],
                "revisit_triggers": ["custom-function-required"],
            }],
        })
        return target

    def tree_snapshot(self) -> dict[str, bytes]:
        """Snapshot governed outputs; skips the transaction-journal machinery
        (outputs/.pomaster/**) whose journals/staging are commit plumbing."""
        snapshot: dict[str, bytes] = {}
        for base in ("outputs", ".trellis"):
            top = self.root / base
            if not top.exists():
                continue
            for path in sorted(top.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    relative = path.relative_to(self.root).as_posix()
                    if relative.startswith("outputs/.pomaster/"):
                        continue
                    snapshot[relative] = path.read_bytes()
        return snapshot


def _challenge_args(
    *, category: str = "EVOLUTION_REQUIRED", subject: str = "stack-baseline fixed-formula assumption",
    direction: str = "raise ACR for restricted DSL engine", lane: str = "frontend",
    task: str = TASK, reason: str = "architecture cannot hold the requirement",
    maintained_at: str = MAINTAINED_AT, confirm: bool = True,
) -> list[str]:
    # Global flags must precede the subcommand (argparse subparser separation);
    # subcommand-local flags must follow it.
    return [
        "--task-id", task, "--review-range", "base..head",
        "--reason", reason, "--maintained-at", maintained_at, "--actor", "agent-a",
        *(["--confirm"] if confirm else []), "arch-challenge",
        "--category", category, "--subject", subject,
        "--proposed-direction", direction, "--evidence", STACK_BASELINE_REL,
        "--raised-by-lane", lane,
    ]


class EnvelopeCompatTests(unittest.TestCase):
    """PR-5-style optional injection: legacy shapes stay byte-exact."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _base_kwargs(self) -> dict:
        return {
            "task_id": TASK, "review_range": "base..head",
            "actor": f"trellis-task:{TASK}",
            "reason": "maintain current verified delivery facts",
            "maintained_at": MAINTAINED_AT, "previous_event_id": None,
            "components": [],
        }

    def test_no_challenge_keeps_the_exact_legacy_envelope(self) -> None:
        body = POMASTER_MODULE._root_event_envelope(**self._base_kwargs())
        expected = {
            "schema_version": 1,
            "document_type": "pomaster-maintenance-event",
            "subject_id": "pomaster-delivery-current-state",
            "previous_event_id": None,
            "task_id": TASK, "review_range": "base..head",
            "actor": f"trellis-task:{TASK}",
            "reason": "maintain current verified delivery facts",
            "maintained_at": MAINTAINED_AT, "components": [],
            "provenance_sha256": sha256(canonical({
                "task_id": TASK, "review_range": "base..head",
                "actor": f"trellis-task:{TASK}",
                "reason": "maintain current verified delivery facts",
                "maintained_at": MAINTAINED_AT, "components": [],
            })),
        }
        expected["event_id"] = event_id(expected)
        # Byte-exact rebuild of the pre-PR-9 legacy shape.
        self.assertEqual(canonical(expected), canonical(body))
        self.assertEqual(LEGACY_ROOT_EVENT_KEYS, set(body))

    def test_challenge_injection_adds_exactly_one_key(self) -> None:
        plain = POMASTER_MODULE._root_event_envelope(**self._base_kwargs())
        section = {
            "type": "arch-challenge", "schema_version": 1,
            "challenge_id": "CHL-X", "category": "DOCUMENT_GAP",
            "subject": "missing doc", "proposed_direction": "fill it",
            "raised_by": "frontend", "routing": {"target_lane": "coding"},
            "evidence": [],
        }
        challenged = POMASTER_MODULE._root_event_envelope(
            **self._base_kwargs(), challenge=section
        )
        self.assertEqual({"challenge"}, set(challenged) - set(plain))
        self.assertEqual(section, challenged["challenge"])
        self.assertNotEqual(plain["event_id"], challenged["event_id"])
        self.assertEqual([set(LEGACY_ROOT_EVENT_KEYS | {"challenge"})], [set(challenged)])


class SubmitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.add_cleanup)
        self.project.write_baseline()

    def test_s9_challenge_is_accepted_and_routed_to_architect(self) -> None:
        result = self.project.run(*_challenge_args())
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        challenge = payload["arch_challenge"]
        self.assertTrue(payload["ok"])
        self.assertEqual("none", challenge["write_intent"])
        self.assertEqual("frontend", challenge["raised_by"])
        routing = challenge["routing"]
        self.assertEqual("architect", routing["target_lane"])
        self.assertTrue(routing["acr_entry_required"])
        self.assertIn("manage-acr-create", routing["recommended_action"])
        event_path = self.root_path(f"{ROOT_EVENTS}/{challenge['event_id']}.yaml")
        self.assertTrue(event_path.is_file())
        persisted = json.loads(event_path.read_text(encoding="utf-8"))
        self.assertEqual("arch-challenge", persisted["challenge"]["type"])
        self.assertEqual([], persisted["components"])
        state = json.loads((self.root_path(ROOT_STATE)).read_text(encoding="utf-8"))
        self.assertEqual(1, state["cumulative_event_count"])
        self.assertEqual(challenge["event_id"], state["genesis_event_id"])

    def root_path(self, relative: str) -> Path:
        return self.project.root.joinpath(*Path(relative).parts)

    def test_zero_write_intent_touches_only_audit_outputs(self) -> None:
        before = self.project.tree_snapshot()
        result = self.project.run(*_challenge_args())
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        changed = set(payload["changed_outputs"])
        self.assertEqual({ROOT_STATE}, changed - {payload["arch_challenge"]["event_ref"]})
        after = self.project.tree_snapshot()
        touched = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
        self.assertTrue(touched.issubset({ROOT_STATE} | {payload["arch_challenge"]["event_ref"]}))

    def test_verbatim_replay_reuses_the_tip_without_appending(self) -> None:
        first = self.project.run(*_challenge_args())
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        first_payload = self.project.payload(first)
        second = self.project.run(*_challenge_args())
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        second_payload = self.project.payload(second)
        self.assertTrue(second_payload["arch_challenge"]["reuse_of_tip"])
        self.assertFalse(second_payload["committed"])
        self.assertEqual([], second_payload["changed_outputs"])
        events = list((self.root_path(ROOT_EVENTS)).glob("*.yaml"))
        self.assertEqual(1, len(events))
        self.assertEqual(
            first_payload["arch_challenge"]["event_id"],
            second_payload["arch_challenge"]["event_id"],
        )

    def test_same_intent_collision_produces_two_distinct_events(self) -> None:
        first = self.project.run(*_challenge_args())
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        second = self.project.run(
            *_challenge_args(category="ARCHITECTURE_CORRECTION",
                             subject="a DIFFERENT architecture fact"))
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        second_payload = self.project.payload(second)
        self.assertFalse(second_payload["arch_challenge"]["reuse_of_tip"])
        persisted = json.loads(
            self.root_path(f"{ROOT_EVENTS}/{second_payload['arch_challenge']['event_id']}.yaml")
            .read_text(encoding="utf-8")
        )
        # The new event chains off the earlier one instead of clobbering it.
        self.assertEqual(
            self.project.payload(first)["arch_challenge"]["event_id"],
            persisted["previous_event_id"],
        )
        self.assertEqual(2, len(list(self.root_path(ROOT_EVENTS).glob("*.yaml"))))
        state = json.loads(self.root_path(ROOT_STATE).read_text(encoding="utf-8"))
        self.assertEqual(2, state["cumulative_event_count"])

    def test_list_recovers_challenges_from_the_immutable_chain(self) -> None:
        self.project.run(*_challenge_args())
        self.project.run(
            *_challenge_args(lane="bp", category="BUSINESS_UNCERTAINTY",
                             subject="requirement semantics unclear"))
        listed = self.project.payload(self.project.run("arch-challenge", "--list"))
        self.assertEqual(2, listed["count"])
        self.assertEqual({"BUSINESS_UNCERTAINTY", "EVOLUTION_REQUIRED"},
                         {row["category"] for row in listed["challenges"]})
        filtered = self.project.payload(
            self.project.run("arch-challenge", "--list", "--category", "BUSINESS_UNCERTAINTY")
        )
        self.assertEqual(["bp"], [row["raised_by"] for row in filtered["challenges"]])

    def test_dry_run_reports_changed_payloads_and_writes_only_on_confirm(self) -> None:
        dry = self.project.run(*_challenge_args(confirm=False))
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        dry_payload = self.project.payload(dry)
        self.assertFalse(dry_payload["committed"])
        # Exactly two planned outputs: the immutable event + the audit state.
        self.assertEqual(2, len(dry_payload["changed_outputs"]))
        self.assertFalse(self.root_path(ROOT_STATE).exists())
        self.assertFalse(self.root_path(ROOT_EVENTS).exists())

    def test_submission_rejects_missing_required_fields(self) -> None:
        result = self.project.run(
            "--task-id", TASK, "--review-range", "base..head",
            "--reason", "challenge reason", "--maintained-at", MAINTAINED_AT,
            "arch-challenge",
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        joined = "; ".join(payload["errors"])
        for label in ("--category", "--subject", "--proposed-direction",
                      "--evidence", "--raised-by-lane"):
            self.assertIn(label, joined)

    def test_nonexistent_evidence_is_rejected(self) -> None:
        result = self.project.run(
            "--task-id", TASK, "--review-range", "base..head",
            "--reason", "challenge reason", "--maintained-at", MAINTAINED_AT,
            "arch-challenge", "--category", "DOCUMENT_GAP", "--subject", "s",
            "--proposed-direction", "d", "--evidence", "outputs/missing/evidence.yaml",
            "--raised-by-lane", "frontend",
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertIn("project-local", payload["errors"][0])


class MaintainCoexistenceTests(unittest.TestCase):
    """A normal maintain after a challenge neither claims nor breaks it."""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.add_cleanup)
        self.project.write_baseline()

    def test_maintain_after_challenge_chains_without_claiming_it(self) -> None:
        challenge_run = self.project.run(*_challenge_args(task="TASK-A"))
        self.assertEqual(0, challenge_run.returncode, challenge_run.stdout + challenge_run.stderr)
        challenge_id = self.project.payload(challenge_run)["arch_challenge"]["event_id"]

        maintain = self.project.run(
            "--task-id", "TASK-B", "--review-range", "base..head",
            "--reviewed-path", "docs/README.md", "--maintained-at",
            "2026-08-27T11:00:00+08:00", "--confirm", "maintain",
        )
        self.assertEqual(0, maintain.returncode, maintain.stdout + maintain.stderr)
        maintain_payload = self.project.payload(maintain)
        root_event = maintain_payload["root_event"]
        # The maintain transaction appended its own event AFTER the challenge.
        self.assertTrue(maintain_payload["root_event_created"])
        self.assertEqual(challenge_id, root_event["previous_event_id"])
        self.assertNotIn("challenge", root_event)
        self.assertNotEqual(root_event["event_id"], challenge_id)
        persisted_challenge = json.loads(
            self.project.root.joinpath(*Path(f"{ROOT_EVENTS}/{challenge_id}.yaml").parts)
            .read_text(encoding="utf-8")
        )
        self.assertIn("challenge", persisted_challenge)

    def test_zero_component_maintain_never_claims_the_challenge_tip(self) -> None:
        """P3-a 回归钉：普通（零组件）maintain 与挑战事件六元组完全相同时，
        绝不复用挑战 tip——永远追加新事件，挑战事件字节不被改写。"""

        shared = {
            "task": "TASK-SHARED", "reason": "same provenance string",
            "maintained_at": MAINTAINED_AT,
        }
        submitted = self.project.run(*_challenge_args(task=shared["task"],
                                                      reason=shared["reason"]))
        self.assertEqual(0, submitted.returncode, submitted.stdout + submitted.stderr)
        challenge_id = self.project.payload(submitted)["arch_challenge"]["event_id"]
        challenge_file = self.project.root.joinpath(*Path(f"{ROOT_EVENTS}/{challenge_id}.yaml").parts)
        challenge_bytes = challenge_file.read_bytes()

        # Provider-only reviewed path => zero domain components => the exact
        # pre-fix collision window (components==[] + identical six-tuple).
        maintain = self.project.run(
            "--task-id", shared["task"], "--review-range", "base..head",
            "--reviewed-path", ".trellis/spec/frontend/ANY.md",
            "--actor", "agent-a", "--reason", shared["reason"],
            "--maintained-at", shared["maintained_at"], "--confirm", "maintain",
        )
        self.assertEqual(0, maintain.returncode, maintain.stdout + maintain.stderr)
        payload = self.project.payload(maintain)
        # The guard: a fresh maintain event appends AFTER the challenge tip.
        self.assertTrue(payload["root_event_created"])
        root_event = payload["root_event"]
        self.assertNotIn("challenge", root_event)
        self.assertNotEqual(challenge_id, root_event["event_id"])
        self.assertEqual(challenge_id, root_event["previous_event_id"])
        # The challenge event's immutable bytes are untouched, and the audit
        # state projection belongs to the maintain transaction again.
        self.assertEqual(challenge_bytes, challenge_file.read_bytes())
        state = json.loads(self.project.root.joinpath(*Path(ROOT_STATE).parts)
                           .read_text(encoding="utf-8"))
        self.assertEqual(root_event["event_id"], state["latest_event_id"])
        self.assertNotEqual("challenge-recorded", state["delivery_state"])
        self.assertEqual(2, state["cumulative_event_count"])


class GateNonExemptionTests(unittest.TestCase):
    """S9 反例：挑战受理绝不豁免既有的 Authority 拦截（S3/S4 机制）。"""

    AUTHORITY_MAP = "outputs/frontend/10_planned/authority-map.yaml"

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.add_cleanup)
        self.project.write_baseline()
        _write_json(self.project.root.joinpath(*Path(self.AUTHORITY_MAP).parts), {
            "document_type": "authority-map", "schema_version": 1,
            "fact_types": [
                {"fact_type": "technology_selection", "owner_lane": "architect",
                 "source_pattern": f"{STACK_BASELINE_REL}"},
            ],
        })
        self.proposal = self.project.write_json_tmp = _write_json(
            self.project.root.joinpath("authority-proposal.json"),
            [{"fact_type": "frontend_technology", "target": "FORMULA.ENGINE",
              "change": "swap to custom dsl"}],
        )
        self.proposal_path = self.project.root / "authority-proposal.json"

    def _gate(self) -> tuple[int, dict]:
        result = self.project.run(
            "--authority-proposal", str(self.proposal_path), "--actor-lane", "frontend",
            tool=GATE_PIPELINE,
        )
        return result.returncode, self.project.payload(result)

    def test_authority_gate_still_denies_after_accepted_challenge(self) -> None:
        before_rc, before_payload = self._gate()
        self.assertEqual(1, before_rc)
        denied_before = [
            row for row in before_payload["gate_results"] if row["result"] == "DENY"
        ]

        challenge_run = self.project.run(*_challenge_args(
            category="ARCHITECTURE_EXTENSION",
            subject="grid capability must support master-detail"))
        self.assertEqual(0, challenge_run.returncode, challenge_run.stdout + challenge_run.stderr)

        after_rc, after_payload = self._gate()
        self.assertEqual(1, after_rc)
        denied_after = [
            row for row in after_payload["gate_results"] if row["result"] == "DENY"
        ]
        self.assertEqual(denied_before, denied_after)
        self.assertTrue(any("越权" in reason for row in denied_after for reason in row["reasons"]))


class AcrLinkageTests(unittest.TestCase):
    """D8: the ACR entry point accepts the challenge event as trigger source."""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.add_cleanup)
        self.project.write_baseline()

    def test_manage_acr_create_records_the_challenge_source_ref(self) -> None:
        submitted = self.project.run(*_challenge_args())
        self.assertEqual(0, submitted.returncode, submitted.stdout + submitted.stderr)
        event_ref = self.project.payload(submitted)["arch_challenge"]["event_ref"]

        scaffolded = self.project.run("scaffold", "--confirm", tool=MANAGE_ACR)
        self.assertEqual(0, scaffolded.returncode, scaffolded.stdout + scaffolded.stderr)
        event_sha = sha256(
            self.project.root.joinpath(*Path(event_ref).parts).read_bytes()
        )
        created = self.project.run(
            "create", "--title", "restricted DSL formula engine",
            "--lane", "frontend", "--trigger-text",
            "custom formula function breaks the fixed-formula assumption",
            "--source-ref", f"{event_ref}#sha256={event_sha}", tool=MANAGE_ACR,
        )
        self.assertEqual(0, created.returncode, created.stdout + created.stderr)
        created_payload = self.project.payload(created)
        self.assertEqual("PROPOSED", created_payload["status"])
        ledger = json.loads(
            self.project.root.joinpath(
                *"outputs/frontend/10_planned/acr-ledger.yaml".split("/")
            ).read_text(encoding="utf-8")
        )
        entry = ledger["entries"][0]
        self.assertEqual(event_ref, entry["trigger"]["source_ref"].split("#")[0])


class ValidationFailureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.add_cleanup)
        self.project.write_baseline()

    def test_boilerplate_default_reason_is_rejected(self) -> None:
        result = self.project.run(
            "--task-id", TASK, "--review-range", "base..head",
            "--maintained-at", MAINTAINED_AT, "arch-challenge",
            "--category", "DOCUMENT_GAP", "--subject", "s",
            "--proposed-direction", "d", "--evidence", STACK_BASELINE_REL,
            "--raised-by-lane", "frontend",
        )
        self.assertEqual(1, result.returncode)
        self.assertIn("explicit --reason", result.stdout)

    def test_invalid_category_is_rejected_by_argparse(self) -> None:
        result = self.project.run(
            "--task-id", TASK, "--review-range", "base..head",
            "--reason", "challenge reason", "--maintained-at", MAINTAINED_AT,
            "arch-challenge", "--category", "SOMETHING_ELSE", "--subject", "s",
            "--proposed-direction", "d", "--evidence", STACK_BASELINE_REL,
            "--raised-by-lane", "frontend",
        )
        self.assertNotEqual(0, result.returncode)
        self.assertIn("--category", result.stderr)


if __name__ == "__main__":
    unittest.main()
