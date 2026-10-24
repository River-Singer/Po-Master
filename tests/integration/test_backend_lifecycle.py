from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_ROOT = (
    PACKAGE_ROOT
    / "components"
    / "what-backend-coding-should-do"
    / "scripts"
)
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPT_ROOT))

import manage_backend_lifecycle as lifecycle  # noqa: E402
import migrate_backend_guides as migration  # noqa: E402
from backend_guide_contract import GUIDES, GuideContractError  # noqa: E402

_ROOT_SPEC = importlib.util.spec_from_file_location(
    "pomaster_cli_for_backend_tests", PACKAGE_ROOT / "scripts/pomaster.py"
)
assert _ROOT_SPEC is not None and _ROOT_SPEC.loader is not None
_ROOT_CLI = importlib.util.module_from_spec(_ROOT_SPEC)
_ROOT_SPEC.loader.exec_module(_ROOT_CLI)


def pending_provider_report(*_args: object, **_kwargs: object) -> dict[str, object]:
    return {
        "ok": True,
        "blocked": False,
        "changed": True,
        "dry_run": True,
        "provider": "backend-hard-spec",
        "provider_tree_sha256": "b" * 64,
        "changed_protocol_files": ["stacks/java/index.md"],
    }


def current_provider_report(*_args: object, **_kwargs: object) -> dict[str, object]:
    return {
        "ok": True,
        "blocked": False,
        "changed": False,
        "dry_run": True,
        "provider": "backend-hard-spec",
        "provider_tree_sha256": "b" * 64,
        "changed_protocol_files": [],
    }


class BackendLifecycleRegressionTests(unittest.TestCase):
    EVIDENCE_PATHS = {
        "repository-code": "src/service.py",
        "migration-schema": "db/migrations/V001__orders.sql",
        "api-contract": "contracts/openapi.yaml",
        "tests": "reports/backend-tests.xml",
        "runtime-deployment": "deploy/backend.yaml",
    }

    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def write_backend_project(
        self,
        project: Path,
        *,
        task_id: str = "task-a",
        review_range: str = "base..a",
        revision: str = "revision-a",
    ) -> None:
        for relative, template in lifecycle._template_manifest().items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(template.read_bytes())
        for evidence_class, relative in self.EVIDENCE_PATHS.items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                f"{evidence_class} current backend evidence\n",
                encoding="utf-8",
                newline="\n",
            )
        scope = (
            f"- Trellis task：{task_id}\n"
            f"- review range：{review_range}\n"
            f"- repository revision：{revision}\n"
            "- BP baseline：BP-1\n"
        )
        scope += "- \u9a8c\u8bc1\u65f6\u95f4\uff1a2026-08-11T10:00:00+08:00\n"
        for relative in sorted(lifecycle.REQUIRED_ANATOMY_SOURCE_FILES):
            target = project / relative
            typed_evidence = (
                "".join(
                    f"- evidence_path[{evidence_class}]: `{evidence_path}`\n"
                    for evidence_class, evidence_path in self.EVIDENCE_PATHS.items()
                )
                if target.name == "00-verification-snapshot.md"
                else ""
            )
            target.write_text(
                "# 后端验证机器源\n\n"
                "- 状态：verified\n"
                + (scope if target.name == "00-verification-snapshot.md" else "")
                + typed_evidence
                + "- claim_id：BACKEND-CLAIM-1\n"
                "- 证据说明：后端实现事实已由当前原始文件核验。\n"
                "- evidence_path: `src/service.py`\n",
                encoding="utf-8",
                newline="\n",
            )

    def update_snapshot_scope(
        self,
        project: Path,
        *,
        task_id: str,
        review_range: str,
        revision: str,
        verified_at: str = "2026-08-12T10:00:00+08:00",
    ) -> None:
        snapshot = project / "outputs/backend/20_verified/00-verification-snapshot.md"
        text = snapshot.read_text(encoding="utf-8")
        text = lifecycle.re.sub(
            r"^- Trellis task[：:].+$", f"- Trellis task：{task_id}", text, flags=lifecycle.re.M
        )
        text = lifecycle.re.sub(
            r"^- review range[：:].+$", f"- review range：{review_range}", text, flags=lifecycle.re.M
        )
        text = lifecycle.re.sub(
            r"^- repository revision[：:].+$",
            f"- repository revision：{revision}",
            text,
            flags=lifecycle.re.M,
        )
        text = lifecycle.re.sub(
            r"^- \u9a8c\u8bc1\u65f6\u95f4[\uFF1A:].+$",
            f"- \u9a8c\u8bc1\u65f6\u95f4\uFF1A{verified_at}",
            text,
            flags=lifecycle.re.M,
        )
        snapshot.write_text(text, encoding="utf-8", newline="\n")

    def commit_plan(
        self,
        project: Path,
        task_id: str,
        review_range: str,
        payloads: dict[str, bytes],
        metadata: dict[str, object],
    ) -> dict[str, object]:
        return lifecycle.commit_backend(
            project,
            task_id=task_id,
            review_range=review_range,
            payloads=payloads,
            source_generation_sha256=str(metadata["source_generation_sha256"]),
            read_set_sha256=metadata["read_set_sha256"],
        )

    def test_temporary_compile_cannot_hide_root_level_legacy_guide(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        legacy = project / "outputs/BACKEND-ANATOMY.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("legacy guide\n", encoding="utf-8")
        normalized_project = legacy.resolve().parents[1]

        with self.assertRaisesRegex(GuideContractError, "migration-only"):
            lifecycle._guide_candidate(
                normalized_project,
                "anatomy",
                {},
            )

        self.assertFalse((normalized_project / GUIDES["anatomy"].target).exists())

    def test_pending_provider_blocks_status_completion_and_closeout(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "status",
            "task-1",
            "base..head",
            governance_runner=pending_provider_report,
        )

        self.assertEqual({}, payloads)
        self.assertEqual("blocked", metadata["provider_receipt"]["decision"])
        self.assertEqual("blocked", metadata["current_state"]["delivery_state"])
        self.assertTrue(
            any(
                "pending changes" in blocker
                for blocker in metadata["current_state"]["blockers"]
            ),
            metadata["current_state"],
        )
        with self.assertRaisesRegex(
            lifecycle.BackendLifecycleError,
            "confirmed backend prepare",
        ):
            lifecycle.plan_backend_command(
                project,
                "closeout",
                "task-1",
                "base..head",
                governance_runner=pending_provider_report,
            )

    def test_task_rollover_keeps_history_and_same_intent_is_idempotent(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)

        payloads_a, metadata_a = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        transaction_a = self.commit_plan(
            project, "task-a", "base..a", payloads_a, metadata_a
        )
        event_a_path = project / str(metadata_a["event_path"])
        event_a_bytes = event_a_path.read_bytes()
        event_receipt_a_path = project / str(metadata_a["event_receipt_path"])
        event_receipt_a_bytes = event_receipt_a_path.read_bytes()
        receipt_a_path = project / "outputs/backend/20_verified/receipts/task-a.verified.md"
        receipt_a_bytes = receipt_a_path.read_bytes()
        anatomy_path = project / lifecycle.GUIDES["anatomy"].target
        anatomy_a_bytes = anatomy_path.read_bytes()
        self.assertEqual("backend-anatomy", metadata_a["event"]["subject_id"])
        self.assertEqual(
            lifecycle.BACKEND_STATE_PATH,
            json.loads(
                (
                    project
                    / lifecycle.JOURNAL_ROOT
                    / str(transaction_a["transaction_id"])
                    / "journal.json"
                ).read_text(encoding="utf-8")
            )["entries"][-1]["path"],
        )

        # A changed bootstrap event must be exactly replayable. The immutable
        # receipt decision comes from the event, not from today's target bytes.
        repeated_a_payloads, repeated_a_metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        repeated_a_transaction = self.commit_plan(
            project, "task-a", "base..a", repeated_a_payloads, repeated_a_metadata
        )
        self.assertEqual(metadata_a["event_path"], repeated_a_metadata["event_path"])
        self.assertEqual("already_current", repeated_a_transaction["decision"])
        self.assertEqual(event_receipt_a_bytes, event_receipt_a_path.read_bytes())

        self.update_snapshot_scope(
            project,
            task_id="task-b",
            review_range="base..b",
            revision="revision-b",
        )
        payloads_b, metadata_b = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-b",
            "base..b",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-b", "base..b", payloads_b, metadata_b)

        self.assertNotEqual(metadata_a["event_path"], metadata_b["event_path"])
        self.assertEqual(
            metadata_a["event"]["event_id"],
            metadata_b["event"]["previous_event_id"],
        )
        self.assertNotEqual(
            metadata_a["event"]["maintained_at"],
            metadata_b["event"]["maintained_at"],
        )
        self.assertEqual(
            metadata_a["event"]["after"]["facts_sha256"],
            metadata_b["event"]["after"]["facts_sha256"],
        )
        self.assertEqual(event_a_bytes, event_a_path.read_bytes())
        self.assertEqual(event_receipt_a_bytes, event_receipt_a_path.read_bytes())
        self.assertEqual(receipt_a_bytes, receipt_a_path.read_bytes())
        self.assertEqual(anatomy_a_bytes, anatomy_path.read_bytes())
        self.assertEqual(
            metadata_b["event"]["event_id"],
            json.loads((project / lifecycle.BACKEND_STATE_PATH).read_text(encoding="utf-8"))[
                "latest_event_id"
            ],
        )
        component_receipt = json.loads(
            (project / str(metadata_b["receipt_path"])).read_text(encoding="utf-8")
        )
        self.assertEqual(metadata_b["event"]["event_id"], component_receipt["event_id"])
        self.assertEqual("already_current", component_receipt["decision"])
        self.assertEqual([], component_receipt["changed_outputs"])
        self.assertIn(str(metadata_b["event_path"]), component_receipt["metadata_outputs"])
        self.assertEqual(
            hashlib.sha256(
                (project / "outputs/backend/20_verified/00-verification-snapshot.md").read_bytes()
            ).hexdigest(),
            metadata_b["read_set_sha256"][
                "outputs/backend/20_verified/00-verification-snapshot.md"
            ],
        )
        self.assertEqual(
            hashlib.sha256((project / "src/service.py").read_bytes()).hexdigest(),
            metadata_b["read_set_sha256"]["src/service.py"],
        )
        self.assertIsNone(metadata_b["read_set_sha256"][str(metadata_b["event_path"])])
        for field in (
            "authority_sha256",
            "facts_sha256",
            "artifact_sha256",
            "provenance_sha256",
        ):
            self.assertRegex(component_receipt[field], r"^[0-9a-f]{64}$")
            self.assertEqual(component_receipt[field], component_receipt["hashes"][field])
        immutable_receipt = json.loads(
            (project / str(metadata_b["event_receipt_path"])).read_text(encoding="utf-8")
        )
        self.assertEqual(component_receipt, immutable_receipt)

        repeated_payloads, repeated_metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-b",
            "base..b",
            governance_runner=current_provider_report,
        )
        repeated_transaction = self.commit_plan(
            project, "task-b", "base..b", repeated_payloads, repeated_metadata
        )
        self.assertEqual(metadata_b["event_path"], repeated_metadata["event_path"])
        self.assertEqual("already_current", repeated_metadata["event_decision"])
        self.assertEqual("already_current", repeated_transaction["decision"])
        self.assertEqual(
            2,
            len(list((project / lifecycle.BACKEND_EVENT_ROOT).glob("*.yaml"))),
        )

        event_b_bytes = (project / str(metadata_b["event_path"])).read_bytes()
        event_receipt_b_path = project / str(metadata_b["event_receipt_path"])
        event_receipt_b_bytes = event_receipt_b_path.read_bytes()
        self.update_snapshot_scope(
            project,
            task_id="task-b",
            review_range="b..b2",
            revision="revision-b2",
        )
        payloads_b2, metadata_b2 = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-b",
            "b..b2",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-b", "b..b2", payloads_b2, metadata_b2)
        self.assertEqual(event_b_bytes, (project / str(metadata_b["event_path"])).read_bytes())
        self.assertEqual(event_receipt_b_bytes, event_receipt_b_path.read_bytes())
        self.assertEqual(
            3,
            len(list((project / lifecycle.BACKEND_EVENT_ROOT).glob("*.yaml"))),
        )
        self.assertEqual(
            metadata_b["event"]["event_id"],
            metadata_b2["event"]["previous_event_id"],
        )

    def test_already_current_commit_still_validates_its_evidence_read_set(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        repeated_payloads, repeated_metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        (project / "src/service.py").write_text(
            "concurrent backend evidence\n", encoding="utf-8"
        )

        with self.assertRaises(lifecycle.MaintenanceError) as captured:
            self.commit_plan(
                project,
                "task-a",
                "base..a",
                repeated_payloads,
                repeated_metadata,
            )

        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", captured.exception.code)
        self.assertEqual("src/service.py", captured.exception.conflict_object)

    def test_bound_receiver_receipt_drift_is_not_silently_discarded(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        receiver = (
            project
            / "outputs/handoffs/backend-to-frontend/sync-receipts/task-a.yaml"
        )
        receiver.parent.mkdir(parents=True, exist_ok=True)
        receiver.write_text(
            json.dumps({
                "schema_version": 3,
                "document_type": "backend-frontend-sync-receipt",
                "task_id": "task-a",
                "review_range": "base..a",
                "decision": "already_current",
            }, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        receiver.write_text("{\"tampered\": true}\n", encoding="utf-8")

        with self.assertRaises(lifecycle.MaintenanceError) as captured:
            lifecycle.plan_backend_command(
                project,
                "maintain",
                "task-a",
                "base..a",
                governance_runner=current_provider_report,
            )

        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", captured.exception.code)
        self.assertEqual(
            "outputs/handoffs/backend-to-frontend/sync-receipts/task-a.yaml",
            captured.exception.conflict_object,
        )

    def _write_receiver_round(self, project: Path, outcome: str) -> Path:
        """Simulate an official receiver compile: response + Markdown + receipt binding both."""
        root = project / "outputs/handoffs/backend-to-frontend"
        root.mkdir(parents=True, exist_ok=True)
        response = (json.dumps({"outcome": outcome, "response_id": "RESPONSE-ORDER-API"}, sort_keys=True) + "\n").encode()
        markdown = f"# 后端响应\n\n- outcome：{outcome}\n".encode("utf-8")
        (root / "response.yaml").write_bytes(response)
        (root / "BACKEND-TO-FRONTEND.md").write_bytes(markdown)
        receipt = {
            "schema_version": 1,
            "document_type": "backend-contract-response-receipt",
            "task_id": "task-a",
            "review_range": "base..a",
            "decision": "changed",
            "compiled_hashes": {
                "response_sha256": hashlib.sha256(response).hexdigest(),
                "markdown_sha256": hashlib.sha256(markdown).hexdigest(),
            },
        }
        receipt_path = root / "sync-receipts/task-a.yaml"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        # Bytes, like the official compiler: write_text would emit CRLF on Windows.
        receipt_path.write_bytes(
            (json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
        return receipt_path

    def test_official_same_task_recompile_records_receipt_superseded(self) -> None:
        """P2-8 (AC6): an official same-task receiver recompile is a receipt_superseded ledger entry."""
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        receipt_path = self._write_receiver_round(project, "needs-change")
        old_sha = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)

        self._write_receiver_round(project, "confirmed")
        new_sha = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a",
            actor="backend-owner", reason="adopt the official receiver recompile",
            governance_runner=current_provider_report,
        )
        retirement = metadata["event"]["retirements"][0]
        relative = "outputs/handoffs/backend-to-frontend/sync-receipts/task-a.yaml"
        self.assertEqual("receipt_superseded", retirement["kind"])
        self.assertEqual({"path": relative, "sha256": old_sha}, retirement["last_anchor"])
        self.assertEqual(f"{relative}#sha256={new_sha}", retirement["replacement_id"])
        self.assertEqual("backend-owner", retirement["actor"])
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)

        # The superseded binding of the older event no longer counts as drift.
        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
        )
        self.assertNotIn("retirements", metadata["event"])

    # --- P2-9 (PM-BE-05, PM-BE-07): facts change via ADVANCE --------------

    def _committed_project(self) -> Path:
        # Real callers (execute / root maintain) enforce B0-B2 before planning;
        # the re-judgement records the gate evaluation, so it must pass here too.
        gates = mock.patch.object(
            lifecycle, "evaluate_backend_gates",
            return_value={"blocked_gates": ["B6"], "semantic_blockers": ["runtime evidence pending"]},
        )
        gates.start()
        self.addCleanup(gates.stop)
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        return project

    def _change_backend_facts(self, project: Path) -> None:
        evidence = project / self.EVIDENCE_PATHS["repository-code"]
        evidence.write_text("repository-code current backend evidence (refactored)\n", encoding="utf-8", newline="\n")

    def test_facts_change_requires_explicit_actor_reason_records_advance(self) -> None:
        project = self._committed_project()
        previous = json.loads((project / lifecycle.BACKEND_STATE_PATH).read_text(encoding="utf-8"))
        self._change_backend_facts(project)
        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
            )
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", caught.exception.reason_code)
        self.assertIn("src/service.py", caught.exception.details["changed_paths"])

        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a",
            actor="backend-owner", reason="verified service refactor",
            governance_runner=current_provider_report,
        )
        event = metadata["event"]
        self.assertTrue(event["event_type"].endswith(":evidence-advance"))
        advance = event["advance"]
        self.assertEqual("backend-owner", advance["actor"])
        self.assertEqual(previous["latest_event_id"], event["previous_event_id"])
        self.assertNotEqual(advance["old_anchor"]["facts_sha256"], advance["new_anchor"]["facts_sha256"])
        self.assertIn("BACKEND-CLAIM-1", advance["affected_ids"])
        self.assertEqual("PASS", advance["rejudge"]["verdict"])
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)

    def test_separately_compiled_deterministic_anatomy_admitted(self) -> None:
        project = self._committed_project()
        self._change_backend_facts(project)
        anatomy, _result = lifecycle._guide_candidate(project, "anatomy", {})
        target = project / lifecycle.GUIDES["anatomy"].target
        self.assertNotEqual(target.read_bytes(), anatomy)
        target.write_bytes(anatomy)  # the component compiler ran on its own

        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a",
            actor="backend-owner", reason="adopt the separately compiled Anatomy",
            governance_runner=current_provider_report,
        )
        event = metadata["event"]
        self.assertTrue(event["event_type"].endswith(":evidence-advance"))
        self.assertEqual({"kind": "recompute-equal", "checked_against": "previous-event-after"}, event["boundary"])

    def test_hand_edited_anatomy_still_conflicts(self) -> None:
        project = self._committed_project()
        target = project / lifecycle.GUIDES["anatomy"].target
        target.write_bytes(target.read_bytes() + "\n手工追加的一行\n".encode("utf-8"))
        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project, "maintain", "task-a", "base..a",
                actor="backend-owner", reason="try to keep a hand edit",
                governance_runner=current_provider_report,
            )
        self.assertEqual("MAINTAIN_CONTENT_CONFLICT", caught.exception.code)

    # --- P3-8 (PM-BE-06): ADVANCE re-judges the changed verified maps ------

    def _append_api_row(self, project: Path, controller: str) -> None:
        api_map = project / "outputs/backend/20_verified/03-api-implementation-map.md"
        api_map.write_text(
            api_map.read_text(encoding="utf-8")
            + "\n| Method | Path | Controller/symbol | 权限 | Request/Response | 错误码 | 幂等/分页 | 兼容 | OpenAPI 坐标/hash | 测试证据 |\n"
            "|---|---|---|---|---|---|---|---|---|---|\n"
            f"| GET | /api/orders | `{controller}` | order:read | OrderDTO | ORDER_404 | 否 | 兼容 | contracts/openapi.yaml | reports/backend-tests.xml |\n",
            encoding="utf-8",
            newline="\n",
        )

    def test_advance_denied_when_changed_api_map_cites_missing_route_file(self) -> None:
        project = self._committed_project()
        self._append_api_row(project, "src/api/orders.py#list_orders")
        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project, "maintain", "task-a", "base..a",
                actor="backend-owner", reason="record the orders endpoint",
                governance_runner=current_provider_report,
            )
        self.assertEqual("ADVANCE_REJUDGE_FAILED", caught.exception.reason_code)
        self.assertIn("be.b4.api-coordinates", caught.exception.details["denied_gates"])
        self.assertTrue(any("src/api/orders.py" in item for item in caught.exception.details["findings"]))

    def test_advance_rejudge_records_content_gates_when_coordinates_hold(self) -> None:
        project = self._committed_project()
        route = project / "src/api/orders.py"
        route.parent.mkdir(parents=True, exist_ok=True)
        route.write_text("@router.get('/api/orders')\ndef list_orders():\n    return []\n", encoding="utf-8", newline="\n")
        self._append_api_row(project, "src/api/orders.py#list_orders")
        _payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a",
            actor="backend-owner", reason="record the orders endpoint",
            governance_runner=current_provider_report,
        )
        rejudge = metadata["event"]["advance"]["rejudge"]
        self.assertEqual("PASS", rejudge["verdict"])
        gates = {row["gate"]: row["result"] for row in rejudge["gates_run"]}
        self.assertEqual("PASS", gates["be.b4.api-coordinates"])
        self.assertIn("be.gates.b0-b7", gates)

    # --- P3-9 (PM-BE-04): unrelated BP change is a provenance-advance ---------

    def _publish_two_bp_versions(self, project: Path) -> tuple[str, str]:
        old, new = "1" * 64, "2" * 64
        root = project / "outputs/bp/30_publish"
        (root / "maintenance-events").mkdir(parents=True, exist_ok=True)
        (root / "bp-blueprint.yaml").write_text(json.dumps({
            "blueprint": {"id": "BP-ORDER", "version": "2", "sha256": new},
            "semantic_model": {"actions": [{"id": "ACTION-ORDER-READ"}]},
        }), encoding="utf-8")
        for index, (sha, previous) in enumerate(((old, None), (new, "bp-event-1")), start=1):
            (root / "maintenance-events" / f"bp-event-{index}.yaml").write_text(json.dumps({
                "event_id": f"bp-event-{index}", "previous_event_id": previous,
                "after": {"guide_source_sha256": sha},
            }), encoding="utf-8")
        (root / "bp-maintenance-receipt.yaml").write_text(json.dumps({"latest_event_id": "bp-event-2"}), encoding="utf-8")
        reference = project / "outputs/backend/00_input/bp-baseline-reference.md"
        reference.write_text(
            reference.read_text(encoding="utf-8").replace("SHA-256：待填写", f"SHA-256：{old}"),
            encoding="utf-8", newline="\n",
        )
        return old, new

    def test_unrelated_bp_change_recorded_as_bp_binding_on_event(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        old, new = self._publish_two_bp_versions(project)
        _payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
        )
        binding = metadata["event"]["bp_binding"]
        self.assertEqual("UNAFFECTED", binding["verdict"])
        self.assertEqual((old, new), (binding["declared_sha"], binding["current_sha"]))
        self.assertEqual([], binding["affected_ids"])

    def test_root_maintain_blocks_backend_when_consumed_bp_id_changed(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        self._publish_two_bp_versions(project)
        plan = project / "outputs/backend/10_planned/06-api-contract-plan.md"
        plan.write_text(plan.read_text(encoding="utf-8") + "\n实现 ACTION-ORDER-READ。\n", encoding="utf-8", newline="\n")
        report = lifecycle.evaluate_backend_gates(project)
        b0 = next(g for g in report["gates"] if g["id"] == "B0")
        self.assertEqual("blocked", b0["state"])
        self.assertEqual(["ACTION-ORDER-READ"], b0["bp_binding"]["affected_ids"])

    # --- P2-10 (PM-BE-08): authority binds installed provider files --------

    @staticmethod
    def _provider(tree: str, installed: str):
        def runner(*_args: object, **_kwargs: object) -> dict[str, object]:
            report = dict(current_provider_report())
            report.update({"provider_tree_sha256": tree, "installed_provider_sha256": installed})
            return report
        return runner

    def _maintain_with(self, project: Path, runner, task: str = "task-a", rng: str = "base..a"):
        return lifecycle.plan_backend_command(project, "maintain", task, rng, governance_runner=runner)

    def test_pomaster_upgrade_unchanged_installed_provider_no_rebind(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = self._maintain_with(project, self._provider("b" * 64, "1" * 64))
        self.assertEqual({"authority": 2, "facts": 1, "artifact": 1}, metadata["event"]["fingerprint_versions"])
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)

        # A PoMaster upgrade changes the package provider tree, not the installed files.
        _payloads, metadata = self._maintain_with(project, self._provider("c" * 64, "1" * 64))
        self.assertEqual("already_current", metadata["event_decision"])

        # A change of the installed provider files is still an authority change.
        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            self._maintain_with(project, self._provider("c" * 64, "2" * 64))
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", caught.exception.code)

    def test_v1_authority_chain_transitions_only_when_v1_matches(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        with mock.patch.dict(lifecycle.BACKEND_FINGERPRINT_VERSIONS, {"authority": 1}):
            payloads, metadata = self._maintain_with(project, self._provider("b" * 64, "1" * 64))
        self.assertNotIn("fingerprint_versions", metadata["event"])
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)

        # Same package provider tree: v1 still matches, the anchor is restated in v2.
        self.update_snapshot_scope(project, task_id="task-b", review_range="a..b", revision="revision-b")
        payloads, metadata = self._maintain_with(project, self._provider("b" * 64, "1" * 64), "task-b", "a..b")
        transition = metadata["event"]["transition"]
        self.assertEqual(("authority", 1, 2, True), (
            transition["layer"], transition["from"], transition["to"], transition["v1_matched"],
        ))

        # Different package provider tree on a v1 chain: never laundered by v2.
        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            self._maintain_with(project, self._provider("c" * 64, "1" * 64), "task-b", "a..b")
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", caught.exception.code)

    def test_root_backend_maintenance_enforces_early_backend_gates(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        args = argparse.Namespace(
            command="maintain",
            task_id="task-a",
            review_range="base..a",
            actor="BACKEND-OWNER",
            reason="backend maintenance",
        )
        blocked = {
            "blocked_gates": ["B1"],
            "semantic_blockers": ["architecture evidence missing"],
        }
        with mock.patch.object(
            _ROOT_CLI, "evaluate_backend_gates", return_value=blocked
        ), mock.patch.object(_ROOT_CLI, "plan_backend_command") as planner:
            with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "B1"):
                _ROOT_CLI._backend_component_plan(project, args)
        planner.assert_not_called()

    def test_root_backend_only_rollover_aggregates_without_frontend_p2(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)

        def plan_with_current_provider(
            root: Path,
            command: str,
            task_id: str,
            review_range: str,
            **kwargs: object,
        ) -> tuple[dict[str, bytes], dict[str, object]]:
            return lifecycle.plan_backend_command(
                root,
                command,
                task_id,
                review_range,
                governance_runner=current_provider_report,
                actor=str(kwargs.get("actor") or "BACKEND-OWNER"),
                reason=str(kwargs.get("reason") or "backend maintenance"),
            )

        def root_args(task_id: str, review_range: str) -> argparse.Namespace:
            return argparse.Namespace(
                project_root=project,
                command="maintain",
                task_id=task_id,
                review_range=review_range,
                lane="backend",
                reviewed_path=["outputs/backend"],
                reviewed_at=None,
                actor="BACKEND-OWNER",
                reason="backend living manual maintenance",
                compile_indexes=False,
            )

        gate_report = {"blocked_gates": [], "semantic_blockers": []}
        with mock.patch.object(
            _ROOT_CLI, "plan_backend_command", side_effect=plan_with_current_provider
        ), mock.patch.object(_ROOT_CLI, "evaluate_backend_gates", return_value=gate_report):
            payloads_a, metadata_a = _ROOT_CLI._plan(root_args("task-a", "base..a"))
            transaction_a = _ROOT_CLI.commit(
                project,
                task_id="task-a",
                review_range="base..a",
                payloads=payloads_a,
                source_generation_sha256=metadata_a["source_generation_sha256"],
                read_set_sha256=metadata_a["read_set_sha256"],
            )
        self.assertTrue(transaction_a["committed"])
        event_a = metadata_a["root_event"]
        backend_component_a = next(
            item for item in event_a["components"]
            if item["component_id"] == "what-backend-coding-should-do"
        )
        backend_event_a_path = project / backend_component_a["event_ref"]
        backend_event_a_bytes = backend_event_a_path.read_bytes()
        self.assertFalse((project / "outputs/frontend").exists())
        by_id_a = {
            item["component_id"]: item
            for item in metadata_a["component_aggregate"]["components"]
        }
        self.assertEqual("loaded", by_id_a["backend-hard-spec"]["load_state"])
        self.assertEqual("loaded", by_id_a["what-backend-coding-should-do"]["load_state"])

        self.update_snapshot_scope(
            project,
            task_id="task-b",
            review_range="base..b",
            revision="revision-b",
        )
        with mock.patch.object(
            _ROOT_CLI, "plan_backend_command", side_effect=plan_with_current_provider
        ), mock.patch.object(_ROOT_CLI, "evaluate_backend_gates", return_value=gate_report):
            payloads_b, metadata_b = _ROOT_CLI._plan(root_args("task-b", "base..b"))
            transaction_b = _ROOT_CLI.commit(
                project,
                task_id="task-b",
                review_range="base..b",
                payloads=payloads_b,
                source_generation_sha256=metadata_b["source_generation_sha256"],
                read_set_sha256=metadata_b["read_set_sha256"],
            )
        self.assertTrue(transaction_b["committed"])
        self.assertEqual(event_a["event_id"], metadata_b["root_event"]["previous_event_id"])
        self.assertEqual(backend_event_a_bytes, backend_event_a_path.read_bytes())
        self.assertFalse((project / "outputs/frontend").exists())

    def test_edited_immutable_event_returns_stable_collision(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        event_path = project / str(metadata["event_path"])
        event = json.loads(event_path.read_text(encoding="utf-8"))
        event["reason"] = "tampered history"
        event_path.write_text(json.dumps(event), encoding="utf-8")

        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project,
                "maintain",
                "task-a",
                "base..a",
                governance_runner=current_provider_report,
            )

        self.assertEqual("MAINTAIN_EVENT_COLLISION", caught.exception.code)
        self.assertFalse(caught.exception.retryable)

    def test_prepare_preserves_filled_b0_b2_and_creates_missing(self) -> None:
        """P2-7: prepare keeps filled planning sources and only creates missing templates."""
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        templates = lifecycle._template_manifest()
        filled = {
            "outputs/backend/00_input/bp-baseline-reference.md": "- BP baseline：BP-1（已确认）\n",
            "outputs/backend/10_planned/01-architecture-decision.md": "- 架构决策：模块化单体，已评审。\n",
        }
        for relative, template in templates.items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            body = template.read_bytes()
            if relative in filled:
                body += filled[relative].encode("utf-8")
            target.write_bytes(body)
        missing = "outputs/backend/10_planned/16-api-change-register.md"
        (project / missing).unlink()

        payloads, metadata = lifecycle.plan_backend_command(
            project, "prepare", "task-a", "base..a", governance_runner=current_provider_report,
        )
        self.assertEqual(templates[missing].read_bytes(), payloads[missing])
        for relative, extra in filled.items():
            self.assertNotIn(relative, payloads)
            self.assertTrue((project / relative).read_text(encoding="utf-8").endswith(extra))

    def test_failed_prepare_leaves_no_provider_writes(self) -> None:
        """P2-7: the provider is applied only after every validation of the plan passed."""
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        calls: list[bool] = []

        def recording_provider(_package: object, _root: object, confirm: bool, **_kwargs: object) -> dict:
            calls.append(bool(confirm))
            report = dict(pending_provider_report())
            report["dry_run"] = not confirm
            return report

        conflict = project / "outputs/backend/10_planned/01-architecture-decision.md"
        conflict.mkdir(parents=True)  # a directory where a template file belongs
        with mock.patch.object(lifecycle, "evaluate_backend_gates", return_value={"blocked_gates": [], "semantic_blockers": []}):
            with self.assertRaises(lifecycle.BackendLifecycleError):
                lifecycle.execute_backend_command(
                    project, "prepare", "task-a", "base..a", confirm=True,
                    governance_runner=recording_provider,
                )
        self.assertTrue(calls)
        self.assertNotIn(True, calls)

    def test_successful_prepare_applies_provider_after_validation(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        calls: list[bool] = []

        def recording_provider(_package: object, _root: object, confirm: bool, **_kwargs: object) -> dict:
            calls.append(bool(confirm))
            report = dict(pending_provider_report() if not calls[:-1] else current_provider_report())
            report["dry_run"] = not confirm
            return report

        with mock.patch.object(lifecycle, "evaluate_backend_gates", return_value={"blocked_gates": [], "semantic_blockers": []}):
            result = lifecycle.execute_backend_command(
                project, "prepare", "task-a", "base..a", confirm=True, governance_runner=recording_provider,
            )
        self.assertTrue(result["committed"])
        self.assertEqual([False, True, False], calls)
        self.assertTrue((project / "outputs/backend/10_planned/01-architecture-decision.md").is_file())

    def test_deleted_state_with_events_requires_takeover(self) -> None:
        """P2-1: a lost current-state with immutable history is orphaned, not legacy."""
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = lifecycle.plan_backend_command(
            project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        first_event_id = metadata["event"]["event_id"]
        (project / lifecycle.BACKEND_STATE_PATH).unlink()

        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project, "maintain", "task-a", "base..a", governance_runner=current_provider_report,
            )
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", caught.exception.code)
        self.assertEqual("ORPHAN_EVENTS", caught.exception.reason_code)
        self.assertIn(first_event_id, caught.exception.details["orphaned_event_ids"])

        takeover_payloads, takeover_metadata = lifecycle.plan_backend_command(
            project, "takeover", "task-a", "base..a",
            actor="backend-owner", reason="restore lost backend current-state",
            governance_runner=current_provider_report,
        )
        event = takeover_metadata["event"]
        self.assertTrue(event["event_type"].endswith(":takeover"))
        self.assertIsNone(event["previous_event_id"])
        self.assertIn(first_event_id, event["orphaned_event_ids"])
        self.commit_plan(project, "task-a", "base..a", takeover_payloads, takeover_metadata)

    def test_authority_change_requires_explicit_rebind(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "maintain",
            "task-a",
            "base..a",
            governance_runner=current_provider_report,
        )
        self.commit_plan(project, "task-a", "base..a", payloads, metadata)
        planned = project / "outputs/backend/10_planned/01-architecture-decision.md"
        planned.write_text(
            planned.read_text(encoding="utf-8") + "\n- 架构授权变更：采用新的受控边界。\n",
            encoding="utf-8",
            newline="\n",
        )
        self.update_snapshot_scope(
            project,
            task_id="task-b",
            review_range="a..b",
            revision="revision-b",
        )

        with self.assertRaises(lifecycle.MaintenanceError) as caught:
            lifecycle.plan_backend_command(
                project,
                "maintain",
                "task-b",
                "a..b",
                governance_runner=current_provider_report,
            )
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", caught.exception.code)
        with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "explicit"):
            lifecycle.plan_backend_command(
                project,
                "rebind",
                "task-b",
                "a..b",
                governance_runner=current_provider_report,
            )

        rebind_payloads, rebind_metadata = lifecycle.plan_backend_command(
            project,
            "rebind",
            "task-b",
            "a..b",
            actor="backend-owner",
            reason="approved backend authority change",
            governance_runner=current_provider_report,
        )

        self.assertEqual("rebind", rebind_metadata["event_decision"])
        self.assertTrue(rebind_metadata["event"]["event_type"].endswith(":rebind"))
        self.assertEqual("already_current", rebind_metadata["aggregate_receipt"]["decision"])
        self.assertEqual([], rebind_metadata["aggregate_receipt"]["changed_outputs"])
        self.commit_plan(
            project, "task-b", "a..b", rebind_payloads, rebind_metadata
        )

    def test_legacy_takeover_requires_explicit_actor_and_reason(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_backend_project(project)
        legacy_state = project / lifecycle.BACKEND_STATE_PATH
        legacy_state.parent.mkdir(parents=True, exist_ok=True)
        legacy_state.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-current-state",
                    "task_id": "legacy-task",
                    "review_range": "legacy-range",
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "explicit"):
            lifecycle.plan_backend_command(
                project,
                "takeover",
                "task-a",
                "base..a",
                governance_runner=current_provider_report,
            )

        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "takeover",
            "task-a",
            "base..a",
            actor="backend-owner",
            reason="adopt verified legacy backend state",
            governance_runner=current_provider_report,
        )

        self.assertEqual("takeover", metadata["event_decision"])
        self.assertTrue(metadata["event"]["event_type"].endswith(":takeover"))
        self.assertIn(metadata["event_receipt_path"], payloads)

    def test_rollback_rejects_unsafe_archive_path_before_payload_read(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        manifest = project / migration.MANIFEST_PATH
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-guide-migration-archive",
                    "legacy_files": [
                        {
                            "legacy_path": "outputs/BACKEND-ANATOMY.md",
                            "archive_path": "../outside.md",
                            "sha256": "c" * 64,
                        }
                    ],
                    "canonical_guides": [],
                }
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(
            migration.BackendGuideMigrationError,
            "archive path does not match legacy path",
        ):
            migration.build_rollback_plan(project)

    def test_archive_path_rejects_link_before_read(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        relative = (
            f"{migration.ARCHIVE_ROOT}/legacy/"
            "outputs/BACKEND-ANATOMY.md"
        )
        target = project / relative
        path_type = type(project)

        with mock.patch.object(
            path_type,
            "is_symlink",
            autospec=True,
            return_value=True,
        ):
            with self.assertRaisesRegex(
                migration.BackendGuideMigrationError,
                "link or reparse point",
            ):
                migration._safe_archive_path(project, relative)

    def test_rollback_accepts_only_matching_in_root_archive_path(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        legacy_path = "outputs/BACKEND-ANATOMY.md"
        archive_path = (
            f"{migration.ARCHIVE_ROOT}/legacy/{legacy_path}"
        )
        payload = b"trusted legacy bytes\n"
        archive = project / archive_path
        archive.parent.mkdir(parents=True)
        archive.write_bytes(payload)
        manifest = project / migration.MANIFEST_PATH
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-guide-migration-archive",
                    "legacy_files": [
                        {
                            "legacy_path": legacy_path,
                            "archive_path": archive_path,
                            "sha256": hashlib.sha256(payload).hexdigest(),
                        }
                    ],
                    "canonical_guides": [],
                }
            ),
            encoding="utf-8",
        )

        plan = migration.build_rollback_plan(project)

        self.assertEqual(payload, plan["payloads"][legacy_path])


if __name__ == "__main__":
    unittest.main()
