from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
BACKEND = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"
SOURCE_MANAGER = FRONTEND / "manage_frontend_backend_source.py"
COMPILER = FRONTEND / "compile_frontend_backend_handoff.py"
RECEIVER = BACKEND / "manage_backend_contract_response.py"
OUTPUT_MANAGER = BACKEND / "manage_backend_outputs.py"
BRIEF_COMPILER = BACKEND / "compile_backend_brief.py"
ANATOMY_COMPILER = BACKEND / "compile_backend_anatomy.py"
SHA = "a" * 64
sys.path.insert(0, str(FRONTEND))
from delivery_truth_contract import pretty_bytes as truth_pretty_bytes, reconcile_matrix  # noqa: E402


class BackendContractReceiverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        self._seed_truth_gate()
        self.run_cli(
            SOURCE_MANAGER,
            "--project-root", str(self.root), "--confirm", "init",
            "--contract-id", "CONTRACT-ORDER-API",
            "--proposal-version", "1.0.0-proposal",
            "--blueprint-sha256", SHA,
            "--feature-id", "FEATURE-ORDER-EDIT",
            "--capability-id", "CAPABILITY-ORDER-EDIT",
            "--business-task-id", "TASK-ORDER-EDIT",
            "--page-scene-id", "SCENE-ORDER-EDIT",
            "--acceptance-id", "ACCEPT-ORDER-EDIT",
            "--operation-id", "OPERATION-ORDER-UPDATE",
            "--summary", "Edit an order",
            "--operation-summary", "Update an order",
            "--requested-owner", "Order API owner",
            "--method", "PATCH",
            "--path", "/orders/{orderId}",
        )
        feature_path = self.root / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-EDIT.yaml"
        feature = json.loads(feature_path.read_text(encoding="utf-8"))
        feature["responsibility_bindings"] = [{
            "id": "BINDING-ORDER-EDIT",
            "responsibility_id": self.responsibility_id,
            "action_id": "ACTION-ORDER-EDIT",
            "capability_id": "CAPABILITY-ORDER-EDIT",
            "operation_ids": ["OPERATION-ORDER-UPDATE"],
        }]
        self._write(feature_path, feature)
        self.run_cli(SOURCE_MANAGER, "--project-root", str(self.root), "--confirm", "reconcile")
        self.run_cli(
            COMPILER,
            "--project-root", str(self.root), "--task-id", "TASK-PROPOSAL",
            "--review-range", "base..proposal", "--confirm",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def _write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def _seed_truth_gate(self) -> None:
        frontend = self.root / "outputs/frontend"
        self._write(frontend / "00_input/blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": SHA},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-EDIT", "name": "Edit order"}],
                "acceptances": [{
                    "id": "ACCEPT-ORDER-EDIT",
                    "given": "Order exists",
                    "when": "User edits it",
                    "then": "Order is updated",
                }],
            },
        })
        planned = frontend / "10_planned"
        self._write(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": SHA,
            "tasks": [{
                "id": "TASK-ORDER-EDIT",
                "module_ids": ["MODULE-ORDER"],
                "page_id": "PAGE-ORDER-EDIT",
                "action_ids": ["ACTION-ORDER-EDIT"],
                "acceptance_ids": ["ACCEPT-ORDER-EDIT"],
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
            }],
            "pages": [{"id": "PAGE-ORDER-EDIT"}],
            "scenes": [{
                "id": "SCENE-ORDER-EDIT",
                "task_id": "TASK-ORDER-EDIT",
                "page_id": "PAGE-ORDER-EDIT",
                "acceptance_id": "ACCEPT-ORDER-EDIT",
                "given": "Order exists",
                "when": "User edits it",
                "then": "Order is updated",
            }],
        })
        self._write(planned / "08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": SHA,
            "page_contracts": [{
                "id": "PAGE-ORDER-EDIT",
                "action_surfaces": [{"action_id": "ACTION-ORDER-EDIT"}],
            }],
        })
        matrix = reconcile_matrix(self.root)
        self.responsibility_id = matrix["rows"][0]["id"]
        matrix["rows"][0]["disposition"] = {
            "kind": "backend-api",
            "accountable_owner": "Order API owner",
            "reason": "Authoritative order update",
            "review_trigger": "scope-or-contract-change",
            "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
            "local_rule_refs": [],
            "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-EDIT"],
        }
        matrix = reconcile_matrix(self.root, matrix)
        (planned / "10_action-responsibility-matrix.yaml").write_bytes(truth_pretty_bytes(matrix))

    def run_cli(self, script: Path, *args: str, expect: int = 0) -> dict:
        result = subprocess.run(
            [sys.executable, str(script), *args], text=True, encoding="utf-8",
            errors="replace", capture_output=True, check=False, env=self.env,
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def prepare(self, outcome: str, *extra: str, expect: int = 0) -> dict:
        args = [
            "--project-root", str(self.root), "--confirm", "prepare",
            "--task-id", "TASK-REVIEW", "--review-range", "proposal..review",
            "--response-id", "RESPONSE-ORDER-API",
            "--outcome", outcome,
            "--owner-role", "api-owner",
            "--accountable-owner", "Order API owner",
            "--evidence-ref", "ADR-ORDER-API-7",
            "--recorded-at", "2026-07-20T10:00:00Z",
            "--replace-source",
            *extra,
        ]
        return self.run_cli(RECEIVER, *args, expect=expect)

    def compile_response(self, expect: int = 0) -> dict:
        return self.run_cli(
            RECEIVER,
            "--project-root", str(self.root), "--confirm", "compile",
            "--task-id", "TASK-REVIEW", "--review-range", "proposal..review",
            expect=expect,
        )

    def test_confirmed_response_binds_exact_proposal_and_is_idempotent(self) -> None:
        self.prepare("confirmed", "--decision-ref", "API-APPROVAL-7")
        first = self.compile_response()
        self.assertEqual("changed", first["decision"])
        response_path = self.root / "outputs/handoffs/backend-to-frontend/response.yaml"
        markdown_path = self.root / "outputs/handoffs/backend-to-frontend/BACKEND-TO-FRONTEND.md"
        receipt_path = self.root / "outputs/handoffs/backend-to-frontend/sync-receipts/TASK-REVIEW.yaml"
        response = json.loads(response_path.read_text(encoding="utf-8"))
        proposal_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
        self.assertEqual(proposal["proposal_binding"], response["proposal_binding"])
        self.assertEqual("confirmed", response["outcome"])
        self.assertEqual("none", response["business_truth_effect"])
        self.assertFalse((self.root / "outputs/BACKEND-ANATOMY.md").exists())
        self.assertFalse((self.root / "outputs/backend-anatomy").exists())
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (response_path, markdown_path, receipt_path)}
        current = self.compile_response()
        self.assertEqual("already_current", current["decision"])
        self.assertEqual([], current["changed_outputs"])
        for path, (payload, mtime) in before.items():
            self.assertEqual(payload, path.read_bytes())
            self.assertEqual(mtime, path.stat().st_mtime_ns)

    def test_stale_exact_proposal_bytes_are_rejected_without_backend_output_write(self) -> None:
        self.prepare("needs-change", "--reason", "Clarify the concurrency response")
        proposal_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        proposal_path.write_bytes(proposal_path.read_bytes() + b" ")
        report = self.compile_response(expect=1)
        self.assertEqual("blocked", report["decision"])
        self.assertIn("proposal contract bytes do not match", report["blockers"][0]["message"])
        self.assertFalse((self.root / "outputs/handoffs/backend-to-frontend/response.yaml").exists())

    def test_task_rollover_recompile_keeps_approval(self) -> None:
        """P2-8: a task-rollover proposal recompile changes bytes, not semantics; approval stays."""
        self.prepare("confirmed", "--decision-ref", "API-APPROVAL-7")
        self.compile_response()
        proposal_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        before = proposal_path.read_bytes()
        binding = json.loads(before)["proposal_binding"]
        self.run_cli(
            COMPILER,
            "--project-root", str(self.root), "--task-id", "TASK-PROPOSAL-NEXT",
            "--review-range", "proposal..next", "--confirm",
        )
        self.assertNotEqual(before, proposal_path.read_bytes())
        self.assertEqual(binding, json.loads(proposal_path.read_bytes())["proposal_binding"])
        report = self.compile_response()
        self.assertTrue(report["proposal_artifact_changed"])
        response = json.loads(
            (self.root / "outputs/handoffs/backend-to-frontend/response.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual("confirmed", response["outcome"])
        self.assertEqual(binding, response["proposal_binding"])
        receipt = json.loads(
            (self.root / "outputs/handoffs/backend-to-frontend/sync-receipts/TASK-REVIEW.yaml").read_text(encoding="utf-8")
        )
        self.assertNotIn("proposal-artifact-bytes-current", receipt["validations"])

    def test_receiver_recomputes_semantic_binding_and_candidate_openapi_bytes(self) -> None:
        proposal_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        original_proposal = proposal_path.read_bytes()
        proposal = json.loads(original_proposal)
        proposal["proposal_binding"]["sha256"] = "0" * 64
        proposal_path.write_text(json.dumps(proposal, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        semantic = self.prepare("needs-change", "--reason", "Review", expect=1)
        self.assertIn("semantic ID/version/hash binding", semantic["blockers"][0]["message"])
        proposal_path.write_bytes(original_proposal)

        openapi_path = self.root / "outputs/handoffs/frontend-to-backend/candidate-openapi.yaml"
        original_openapi = openapi_path.read_bytes()
        openapi_path.write_bytes(original_openapi + b" ")
        candidate = self.prepare("needs-change", "--reason", "Review", expect=1)
        self.assertIn("candidate OpenAPI bytes", candidate["blockers"][0]["message"])
        openapi_path.write_bytes(original_openapi)

    def test_architecture_owner_cannot_confirm_full_api_scope(self) -> None:
        report = self.run_cli(
            RECEIVER,
            "--project-root", str(self.root), "prepare",
            "--task-id", "TASK-REVIEW", "--review-range", "proposal..review",
            "--response-id", "RESPONSE-ORDER-ARCH", "--outcome", "confirmed",
            "--owner-role", "architecture-owner", "--accountable-owner", "Architecture owner",
            "--evidence-ref", "ADR-ORDER-7", "--recorded-at", "2026-07-20T10:00:00Z",
            "--decision-ref", "ADR-ORDER-7",
            expect=1,
        )
        self.assertIn("cannot confirm", report["blockers"][0]["message"])

    def test_baseline_and_controlled_change_require_authoritative_evidence(self) -> None:
        bad = self.run_cli(
            RECEIVER,
            "--project-root", str(self.root), "prepare",
            "--task-id", "TASK-REVIEW", "--review-range", "proposal..review",
            "--response-id", "RESPONSE-ORDER-API", "--outcome", "baseline",
            "--owner-role", "api-owner", "--accountable-owner", "Order API owner",
            "--evidence-ref", "BASELINE-ORDER-2", "--recorded-at", "2026-07-20T10:00:00Z",
            "--decision-ref", "BASELINE-ORDER-2",
            expect=1,
        )
        self.assertIn("authoritative_reference", bad["blockers"][0]["message"])
        self.prepare(
            "baseline", "--decision-ref", "BASELINE-ORDER-2",
            "--authoritative-source", "contracts/order-openapi.json",
            "--authoritative-version", "2.0.0", "--authoritative-sha256", "b" * 64,
        )
        self.assertEqual("baseline", self.compile_response()["outcome"])
        self.prepare(
            "changed", "--decision-ref", "CHANGE-ORDER-3",
            "--previous-version", "2.0.0", "--authoritative-version", "2.1.0",
            "--impact", "Adds an optional field", "--compatibility", "backward-compatible",
            "--migration", "coordinate client rollout", "--rollback", "restore 2.0.0",
        )
        self.assertEqual("changed", self.compile_response()["outcome"])

    def test_receipt_lists_only_business_outputs_rewritten_by_the_transaction(self) -> None:
        self.prepare("confirmed", "--decision-ref", "API-APPROVAL-7")
        self.compile_response()
        receipts = self.root / "outputs/handoffs/backend-to-frontend/sync-receipts"
        receipt_path = receipts / "TASK-REVIEW.yaml"
        trusted_copy = receipts / "TASK-PRIOR.yaml"
        shutil.copyfile(receipt_path, trusted_copy)
        receipt_path.unlink()

        repaired = self.compile_response()
        self.assertEqual(
            ["outputs/handoffs/backend-to-frontend/sync-receipts/TASK-REVIEW.yaml"],
            repaired["changed_outputs"],
        )
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual([], receipt["changed_outputs"])

    def test_safe_yaml_is_accepted_and_duplicate_keys_are_rejected(self) -> None:
        feature_path = self.root / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-EDIT.yaml"
        document = json.loads(feature_path.read_text(encoding="utf-8"))
        feature_path.write_text(
            "# ordinary YAML\n" + "\n".join(
                [
                    "schema_version: 3",
                    "document_type: frontend-backend-feature-source",
                    f"blueprint_sha256: '{SHA}'",
                    "feature_id: FEATURE-ORDER-EDIT",
                ]
            ) + "\n",
            encoding="utf-8",
        )
        audit = self.run_cli(
            SOURCE_MANAGER, "--project-root", str(self.root), "audit", expect=1,
        )
        self.assertTrue(any("capability" in item for item in audit["errors"]))
        feature_path.write_text("schema_version: 3\nschema_version: 3\n", encoding="utf-8")
        duplicate = self.run_cli(
            SOURCE_MANAGER, "--project-root", str(self.root), "audit", expect=1,
        )
        self.assertIn("duplicate YAML key", duplicate["blockers"][0]["message"])

    def test_architecture_scaffold_has_independent_unselected_dimensions(self) -> None:
        feature_path = self.root / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-EDIT.yaml"
        feature = json.loads(feature_path.read_text(encoding="utf-8"))
        decisions = feature["architecture_decisions"]
        self.assertEqual(10, len(decisions))
        self.assertEqual(10, len({item["dimension"] for item in decisions}))
        self.assertTrue(all(item["decision_state"] == "unknown" for item in decisions))
        self.assertTrue(all(item["selected_value"] is None for item in decisions))
        self.assertTrue(all(item["options"] for item in decisions))
        adaptation = next(item for item in decisions if item["dimension"] == "client_backend_adaptation")
        transport = next(item for item in decisions if item["dimension"] == "transport_protocol")
        self.assertIn("bff", adaptation["options"])
        self.assertIn("graphql", transport["options"])
        self.assertNotEqual(adaptation["options"], transport["options"])

    def test_lifecycle_init_and_guide_compilers_never_change_receiver_artifacts(self) -> None:
        self.prepare("confirmed", "--decision-ref", "API-APPROVAL-7")
        self.compile_response()
        receiver_root = self.root / "outputs/handoffs/backend-to-frontend"

        def receiver_bytes() -> dict[str, bytes]:
            return {
                path.relative_to(receiver_root).as_posix(): path.read_bytes()
                for path in sorted(receiver_root.rglob("*"))
                if path.is_file()
            }

        original = receiver_bytes()
        initialized = subprocess.run(
            [
                sys.executable,
                str(OUTPUT_MANAGER),
                "--project-root",
                str(self.root),
                "init",
                "--confirm",
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env=self.env,
        )
        self.assertEqual(
            0, initialized.returncode, initialized.stdout + initialized.stderr
        )
        self.assertEqual(original, receiver_bytes())

        brief = subprocess.run(
            [
                sys.executable,
                str(BRIEF_COMPILER),
                "--project-root",
                str(self.root),
                "--confirm",
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env=self.env,
        )
        self.assertEqual(0, brief.returncode, brief.stdout + brief.stderr)
        self.assertEqual(original, receiver_bytes())

        evidence_paths = {
            "repository-code": "src/order_service.py",
            "migration-schema": "db/migrations/V001__orders.sql",
            "api-contract": "contracts/order-openapi.yaml",
            "tests": "reports/order-tests.xml",
            "runtime-deployment": "deploy/order-backend.yaml",
        }
        for evidence_class, relative in evidence_paths.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                f"{evidence_class} evidence\n", encoding="utf-8", newline="\n"
            )
        scope = (
            "- Trellis task：TASK-REVIEW\n"
            "- review range：proposal..review\n"
            "- repository revision：abc123\n"
            "- BP baseline：BP-ORDER\n"
        )
        verified_root = self.root / "outputs/backend/20_verified"
        for path in sorted(verified_root.glob("*.md")):
            typed = (
                "".join(
                    f"- evidence_path[{evidence_class}]: `{relative}`\n"
                    for evidence_class, relative in evidence_paths.items()
                )
                if path.name == "00-verification-snapshot.md"
                else ""
            )
            path.write_text(
                "# 后端验证机器源\n\n"
                "- 状态：verified\n"
                + (scope if path.name == "00-verification-snapshot.md" else "")
                + typed
                + "- evidence_path: `src/order_service.py`\n",
                encoding="utf-8",
                newline="\n",
            )
        receipt = verified_root / "receipts/TASK-REVIEW.md"
        receipt.write_text(
            "# 后端维护收据\n\n- 状态：verified\n"
            + scope
            + "- 结论：changed\n",
            encoding="utf-8",
            newline="\n",
        )

        anatomy = subprocess.run(
            [
                sys.executable,
                str(ANATOMY_COMPILER),
                "--project-root",
                str(self.root),
                "--confirm",
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env=self.env,
        )
        self.assertEqual(0, anatomy.returncode, anatomy.stdout + anatomy.stderr)
        self.assertEqual(original, receiver_bytes())


if __name__ == "__main__":
    unittest.main()
