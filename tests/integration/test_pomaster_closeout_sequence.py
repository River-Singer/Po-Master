from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
LIFECYCLE_CLI = COMPONENT_SCRIPTS / "manage_frontend_lifecycle.py"
SOURCE_MANAGER = COMPONENT_SCRIPTS / "manage_frontend_backend_source.py"
HANDOFF_COMPILER = COMPONENT_SCRIPTS / "compile_frontend_backend_handoff.py"
POMASTER_CLI = PACKAGE_ROOT / "scripts/pomaster.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(COMPONENT_SCRIPTS))

from manage_frontend_lifecycle import (  # noqa: E402
    authorize,
    create_lifecycle,
    mark_code_complete,
    reconcile,
)
from delivery_truth_contract import (  # noqa: E402
    build_predevelopment_confirmation,
    build_p2_authorization_receipt,
    pretty_bytes as truth_pretty_bytes,
    reconcile_matrix,
    render_predevelopment_confirmation,
)


SHA = "a" * 64
MODULE = "MODULE-ORDER"
TASK = "TASK-CLOSEOUT-ORDER"
HARD_SPEC_ID = "universal:security-protocol"


def write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class PoMasterCloseoutSequenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.git("init")
        self.git("config", "user.email", "pomaster@example.invalid")
        self.git("config", "user.name", "PoMaster Test")
        source = self.root / "src/order.ts"
        source.parent.mkdir(parents=True)
        source.write_text("export const order = 1;\n", encoding="utf-8")
        self.git("add", "src/order.ts")
        self.git("commit", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        source.write_text("export const order = 2;\n", encoding="utf-8")
        self.git("add", "src/order.ts")
        self.git("commit", "-m", "frontend implementation")
        self.head = self.git("rev-parse", "HEAD").stdout.strip()
        self.review_range = f"{self.base}..{self.head}"
        self.task_dir = self.root / ".trellis/tasks/07-15-frontend"
        self.task_dir.mkdir(parents=True)
        (self.task_dir / "task.json").write_text(
            json.dumps({"id": TASK}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        spec_relative = ".trellis/spec/frontend/04-security-protocol.md"
        spec_path = self.root / spec_relative
        spec_path.parent.mkdir(parents=True)
        spec_path.write_bytes((
            PACKAGE_ROOT
            / "components/frontend-hard-spec/assets/universal/04-security-protocol.md"
        ).read_bytes())
        context = json.dumps({
            "file": spec_relative,
            "reason": f"frontend-hard-spec task match: {HARD_SPEC_ID}",
        }, ensure_ascii=False) + "\n"
        for mode in ("implement", "check"):
            (self.task_dir / f"{mode}.jsonl").write_text(context, encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        planned = self.root / "outputs/frontend/10_planned"
        write(self.root / "outputs/frontend/00_input/blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": SHA},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-READ", "name": "Read order"}],
                "acceptances": [{
                    "id": "ACCEPTANCE-ORDER",
                    "given": "Order exists",
                    "when": "User opens it",
                    "then": "Order is shown",
                }],
            },
        })
        write(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": SHA,
            "tasks": [{
                "id": "TASK-ORDER",
                "module_ids": [MODULE],
                "page_id": "PAGE-ORDER",
                "action_ids": ["ACTION-ORDER-READ"],
                "acceptance_ids": ["ACCEPTANCE-ORDER"],
                "backend_capability_ids": ["CAPABILITY-ORDER-CLOSEOUT"],
            }],
            "pages": [{"id": "PAGE-ORDER"}],
            "scenes": [{
                "id": "SCENE-ORDER",
                "task_id": "TASK-ORDER",
                "page_id": "PAGE-ORDER",
                "acceptance_id": "ACCEPTANCE-ORDER",
                "given": "Order exists",
                "when": "User opens it",
                "then": "Order is shown",
            }],
        })
        write(planned / "08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": SHA,
            "page_contracts": [{
                "id": "PAGE-ORDER",
                "module_ids": [MODULE],
                "action_surfaces": [{"action_id": "ACTION-ORDER-READ"}],
            }],
        })
        matrix = reconcile_matrix(self.root)
        self.responsibility_id = matrix["rows"][0]["id"]
        matrix["rows"][0]["disposition"] = {
            "kind": "backend-api",
            "accountable_owner": "Order API owner",
            "reason": "Authoritative order read",
            "review_trigger": "scope-or-contract-change",
            "backend_capability_ids": ["CAPABILITY-ORDER-CLOSEOUT"],
            "local_rule_refs": [],
            "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-CLOSEOUT"],
        }
        matrix = reconcile_matrix(self.root, matrix)
        (planned / "10_action-responsibility-matrix.yaml").write_bytes(truth_pretty_bytes(matrix))
        write(planned / "05_engineering-decisions.yaml", {
            "schema_version": 3,
            "document_type": "engineering-decision-log",
            "blueprint_sha256": SHA,
            "decisions": [],
        })
        write(planned / "09_implementation-plan.yaml", {
            "schema_version": 3,
            "document_type": "frontend-implementation-plan",
            "blueprint_sha256": SHA,
            "slices": [{
                "id": "SLICE-ORDER",
                "status": "planned",
                "page_ids": ["PAGE-ORDER"],
                "goal": "Read order",
            }],
        })
        confirmation = build_predevelopment_confirmation(self.root)
        (planned / "11_predevelopment-confirmation.yaml").write_bytes(truth_pretty_bytes(confirmation))
        confirmation_markdown = self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
        confirmation_markdown.parent.mkdir(parents=True, exist_ok=True)
        confirmation_markdown.write_bytes(render_predevelopment_confirmation(confirmation))
        init = subprocess.run(
            [
                sys.executable, str(SOURCE_MANAGER), "--project-root", str(self.root), "--confirm", "init",
                "--contract-id", "CONTRACT-ORDER-CLOSEOUT", "--proposal-version", "1.0.0-proposal",
                "--blueprint-sha256", SHA, "--feature-id", "FEATURE-ORDER-CLOSEOUT",
                "--capability-id", "CAPABILITY-ORDER-CLOSEOUT", "--business-task-id", "TASK-ORDER",
                "--page-scene-id", "SCENE-ORDER", "--acceptance-id", "ACCEPTANCE-ORDER",
                "--operation-id", "OPERATION-ORDER-CLOSEOUT", "--summary", "Order closeout",
                "--operation-summary", "Read an order", "--requested-owner", "Order API owner",
                "--method", "GET", "--path", "/orders/{orderId}",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, init.returncode, init.stdout + init.stderr)
        feature_path = self.root / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-CLOSEOUT.yaml"
        feature = json.loads(feature_path.read_text(encoding="utf-8"))
        feature["responsibility_bindings"] = [{
            "id": "BINDING-ORDER-CLOSEOUT",
            "responsibility_id": self.responsibility_id,
            "action_id": "ACTION-ORDER-READ",
            "capability_id": "CAPABILITY-ORDER-CLOSEOUT",
            "operation_ids": ["OPERATION-ORDER-CLOSEOUT"],
        }]
        write(feature_path, feature)
        reconciled = subprocess.run(
            [
                sys.executable, str(SOURCE_MANAGER), "--project-root", str(self.root),
                "--confirm", "reconcile",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, reconciled.returncode, reconciled.stdout + reconciled.stderr)
        compiled = subprocess.run(
            [
                sys.executable, str(HANDOFF_COMPILER), "--project-root", str(self.root),
                "--task-id", TASK, "--review-range", self.review_range, "--confirm",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, compiled.returncode, compiled.stdout + compiled.stderr)
        self.backend_contract = json.loads((
            self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        ).read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=True,
        )

    def ready_lifecycle(self) -> dict:
        status = create_lifecycle(SHA, [MODULE])
        readiness = {
            "schema_version": 3,
            "document_type": "frontend-readiness",
            "blueprint_sha256": SHA,
            "modules": [{
                "id": MODULE,
                "gates": [
                    {"role": "frontend", "state": "ready"},
                    {"role": "backend-dependency", "state": "blocked"},
                ],
            }],
            "exceptions": [],
        }
        fields = (
            "information_architecture", "work_context", "layout_regions", "business_states",
            "request_states", "edit_states", "mode_states", "permissions", "feedback_recovery",
            "keyboard_accessibility", "acceptance",
        )
        uiux = {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": SHA,
            "page_contracts": [{
                "id": "PAGE-ORDER", "module_ids": [MODULE],
                **{field: {"status": "confirmed", "value": [field], "evidence": ["BP"]} for field in fields},
            }],
        }
        authorized = authorize(
            status, readiness, uiux, "USER-OWNER", "2026-07-15T10:00:00+08:00",
            [MODULE], [], "2026-07-17T10:00:00+08:00", ["blueprint changes"],
            "contract-first-parallel",
            self.backend_contract,
            self.root,
            self.task_dir,
            [HARD_SPEC_ID],
            TASK,
        )
        authorization = authorized["implementation_authorization"]
        p2_receipt = build_p2_authorization_receipt(
            self.root,
            task_id=TASK,
            actor="USER-OWNER",
            authorized_at="2026-07-15T10:00:00+08:00",
            expires_at="2026-07-17T10:00:00+08:00",
            hard_spec_context=authorization["hard_spec_context"],
            backend_attestation=authorization["backend_proposal_attestation"],
        )
        p2_path = self.root / authorization["p2_receipt"]["receipt_ref"]
        p2_path.parent.mkdir(parents=True, exist_ok=True)
        p2_path.write_bytes(truth_pretty_bytes(p2_receipt))
        completed = mark_code_complete(
            authorized, "FRONTEND-AGENT", "2026-07-15T12:00:00+08:00",
            [MODULE], self.review_range, ["test:order-pass"],
        )
        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "blueprint_sha256": SHA,
            "trigger": "first-development",
            "review_range": self.review_range,
            "module_results": [{
                "id": MODULE,
                "outcome": "verified",
                "evidence": {
                    "code": ["src/order.ts#order"],
                    "frontend-contract": ["src/api/order.ts#getOrder"],
                    "test": ["test:order-pass"],
                    "runtime": ["runtime:order-pass"],
                },
            }],
        }
        return reconcile(completed, evidence, "REVIEWER", "2026-07-15T13:00:00+08:00")

    def test_native_closeout_rejects_structurally_valid_but_unverified_receipts(self) -> None:
        status_path = self.root / "outputs/frontend/10_planned/00_lifecycle.yaml"
        anatomy_path = self.root / f"outputs/frontend/20_verified/lane-receipts/anatomy/{TASK}.yaml"
        handoff_path = self.root / f"outputs/handoffs/frontend-to-backend/sync-receipts/{TASK}.yaml"
        write(status_path, self.ready_lifecycle())
        write(anatomy_path, {
            "schema_version": 3,
            "document_type": "frontend-anatomy-sync-receipt",
            "blueprint_sha256": SHA,
            "task_id": TASK,
            "review_range": self.review_range,
            "lane": "anatomy",
            "state": "current",
            "decision": "changed",
            "affected_stable_ids": [MODULE],
            "changed_outputs": [".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"],
            "validations": [
                "frontend-anatomy-body-integrity-current",
                "frontend-anatomy-source-digest-current",
                "sidecar-source-digest-current",
                "verified-snapshot-current",
            ],
            "source_digest": "b" * 64,
            "anatomy_sha256": "c" * 64,
            "repository_revision": self.head,
            "evidence": [
                f"anatomy-sha256:{'c' * 64}",
                f"repository-revision:{self.head}",
                f"source-sha256:{'b' * 64}",
            ],
            "blockers": [],
        })
        write(handoff_path, {
            "schema_version": 3,
            "document_type": "frontend-backend-sync-receipt",
            "blueprint_sha256": SHA,
            "task_id": TASK,
            "review_range": self.review_range,
            "lane": "backend-handoff",
            "state": "proposal-synced",
            "decision": "already_current",
            "affected_stable_ids": [MODULE],
            "changed_outputs": [],
            "validations": [
                "backend-source-digest-current",
                "frontend-usage-contract-reconciled",
            ],
            "source_digest": "d" * 64,
            "compiled_hashes": {
                "contract_sha256": "e" * 64,
                "markdown_sha256": "f" * 64,
            },
            "evidence": [f"sha256:{'d' * 64}"],
            "blockers": [],
        })
        result = subprocess.run(
            [
                sys.executable, str(LIFECYCLE_CLI), "closeout",
                "--project-root", str(self.root),
                "--status", str(status_path),
                "--task-id", TASK,
                "--review-range", self.review_range,
                "--anatomy-result", str(anatomy_path),
                "--handoff-result", str(handoff_path),
                "--output", f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml",
                "--confirm",
            ],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        lifecycle = json.loads(status_path.read_text(encoding="utf-8"))
        domain_receipt = json.loads((
            self.root / f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual("blocked", lifecycle["gates"]["P7"]["state"])
        self.assertEqual("pending", lifecycle["gates"]["P6"]["state"])
        self.assertEqual("frontend-maintenance-receipt", domain_receipt["document_type"])
        self.assertEqual(1, report["component_receipt"]["schema_version"])
        self.assertEqual("blocked", report["component_receipt"]["decision"])
        self.assertEqual(
            report["component_receipt"]["closeout_basis_sha256"],
            domain_receipt["closeout_basis_sha256"],
        )

        root_skill = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(
            "$pomaster maintain\n"
            "→ aggregate component receipts\n"
            "→ trellis-update-spec\n"
            "→ Trellis Phase 3.4 commit\n"
            "→ trellis-finish-work",
            root_skill,
        )
        self.assertIn("Do not modify, wrap, hook, shadow, or duplicate", root_skill)

    def test_root_closeout_reports_semantic_completeness_and_blocks_confirmed_when_not_ready(self) -> None:
        status_path = self.root / "outputs/frontend/10_planned/00_lifecycle.yaml"
        write(status_path, self.ready_lifecycle())
        # Dry-run still produces the closeout projection and reports semantic blockers.
        result = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", TASK, "--review-range", self.review_range, "closeout",
            ],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["committed"])
        self.assertIn("outputs/frontend/10_planned/00_lifecycle.yaml", report["changed_outputs"])
        self.assertIn(f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml", report["changed_outputs"])
        self.assertIn("outputs/frontend/20_verified/08_current-state.yaml", report["changed_outputs"])
        self.assertIn(f"outputs/.pomaster/closeout-receipts/{TASK}.json", report["changed_outputs"])
        self.assertIn("semantic_completeness", report)
        self.assertFalse(report["semantic_completeness"]["ok"])
        # Confirmed closeout is blocked because semantic completeness is not satisfied.
        confirmed = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", TASK, "--review-range", self.review_range, "--confirm", "closeout",
            ],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertNotEqual(0, confirmed.returncode, confirmed.stdout)
        confirmed_report = json.loads(confirmed.stdout)
        self.assertFalse(confirmed_report["ok"])
        self.assertTrue(
            any("semantic completeness blocked closeout" in error for error in confirmed_report["errors"]),
            confirmed_report,
        )
        self.assertFalse(confirmed_report["committed"])

    def test_root_maintain_cannot_write_p7_or_closeout_receipt(self) -> None:
        status_path = self.root / "outputs/frontend/10_planned/00_lifecycle.yaml"
        write(status_path, self.ready_lifecycle())
        before = status_path.read_bytes()

        result = subprocess.run(
            [
                sys.executable,
                str(POMASTER_CLI),
                "--project-root",
                str(self.root),
                "--task-id",
                TASK,
                "--review-range",
                self.review_range,
                "--confirm",
                "maintain",
            ],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual("not_evaluated", report["semantic_completeness"]["status"])
        self.assertEqual(before, status_path.read_bytes())
        self.assertFalse((
            self.root / f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml"
        ).exists())
        self.assertFalse((
            self.root / f"outputs/.pomaster/closeout-receipts/{TASK}.json"
        ).exists())


if __name__ == "__main__":
    unittest.main()
