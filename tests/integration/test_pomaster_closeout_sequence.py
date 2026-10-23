from __future__ import annotations

import json
import hashlib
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
FRONTEND_SCAN = COMPONENT_SCRIPTS / "scan_frontend_implementation.py"
FRONTEND_RECONCILE = COMPONENT_SCRIPTS / "reconcile_frontend_verification.py"
CONTENT_TRUTH = COMPONENT_SCRIPTS / "scan_ui_content_truth.py"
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
        (self.root / "src/App.tsx").write_text(
            "export interface Order { id: string; status: string }\n"
            "export function useOrders() { return fetch('/api/orders') }\n"
            "export function App() { useOrders(); return <main><h1>Orders</h1></main> }\n"
            "export const routes = [{ path: '/orders' }]\n",
            encoding="utf-8",
        )
        (self.root / "src/App.test.tsx").write_text(
            "export function orderFixture() { return { id: '1', status: 'new' } }\n"
            "test('loads order list', () => orderFixture())\n",
            encoding="utf-8",
        )
        write(self.root / "package.json", {
            "name": "frontend-consumer",
            "private": True,
            "scripts": {"build": "vite build", "dev": "vite", "test": "vitest run"},
        })
        self.git("add", ".")
        self.git("commit", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        source.write_text("export const order = 2;\n", encoding="utf-8")
        self.git("add", ".")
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

    def seed_verified_frontend(
        self,
        *,
        task_id: str = TASK,
        review_range: str | None = None,
        verified_at: str = "2026-07-15T13:00:00+08:00",
    ) -> None:
        review_range = review_range or self.review_range
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        scan = subprocess.run(
            [
                sys.executable, str(FRONTEND_SCAN), "--project-root", str(self.root),
                "--task-id", task_id, "--review-range", review_range,
                "--repository-revision", self.head, "--trigger", "maintenance", "--confirm",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, scan.returncode, scan.stdout + scan.stderr)
        verified = self.root / "outputs/frontend/20_verified"

        def loaded(name: str) -> dict:
            return json.loads((verified / name).read_text(encoding="utf-8"))

        code = loaded("01_code-anatomy.yaml")
        api = loaded("03_api-integration-map.yaml")
        tests = loaded("04_test-acceptance-map.yaml")
        runtime = loaded("02_runtime-build-map.yaml")
        route = code["routes"][0]
        coordinate = next(item for item in code["coordinates"] if item["symbol"] == "App")
        operation = api["operations"][0]
        acceptance = tests["acceptances"][0]
        runtime_entry = next(item for item in runtime["entries"] if item["purpose"] == "build")

        def proof(item: dict, reference: str, *, result: str | None = None) -> dict:
            value = {
                "id": item["id"],
                "file_path": item["file_path"],
                "file_sha256": item["file_sha256"],
                "evidence_refs": [reference],
            }
            if result is not None:
                value["result"] = result
            return value

        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-evidence",
            "blueprint_sha256": SHA,
            "task_id": task_id,
            "review_range": review_range,
            "repository_revision": self.head,
            "verified_at": verified_at,
            "categories": {
                "code": [proof(route, "browser:/orders"), proof(coordinate, "review:App")],
                "api": [proof(operation, "contract-test:orders")],
                "test": [proof(acceptance, "command:test", result="passed")],
                "runtime": [proof(runtime_entry, "command:build", result="passed")],
            },
            "modules": [{
                "id": MODULE,
                "business_ids": ["ACTION-ORDER-READ"],
                "task_ids": ["TASK-ORDER"],
                "page_ids": ["PAGE-ORDER"],
                "state_ids": ["STATE-ORDER-LOADED"],
                "route_ids": [route["id"]],
                "code_ids": [coordinate["id"]],
                "api_ids": [operation["id"]],
                "test_ids": [acceptance["id"]],
                "runtime_ids": [runtime_entry["id"]],
            }],
            "drift_items": [],
        }
        evidence_path = self.root / "frontend-verification-evidence.json"
        write(evidence_path, evidence)
        reconciled = subprocess.run(
            [
                sys.executable, str(FRONTEND_RECONCILE), "--project-root", str(self.root),
                "--evidence", str(evidence_path), "--confirm",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, reconciled.returncode, reconciled.stdout + reconciled.stderr)

        content_base = [
            sys.executable, str(CONTENT_TRUTH), "--project-root", str(self.root),
            "scan", "--task-id", task_id, "--review-range", review_range,
            "--repository-revision", self.head, "--route-entry", "src/App.tsx",
        ]
        preview = subprocess.run(
            content_base,
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertNotEqual(0, preview.returncode, preview.stdout + preview.stderr)
        preview_document = json.loads(preview.stdout)["document"]
        content_evidence = {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": task_id,
            "review_range": review_range,
            "repository_revision": self.head,
            "items": [{
                "id": item["id"],
                "wording_digest": item["wording_digest"],
                "page_ids": ["PAGE-ORDER"],
                "action_ids": ["ACTION-ORDER-READ"],
                "acceptance_ids": ["ACCEPTANCE-ORDER"],
                "semantic_class": "business-guidance",
                "claim_kind": "none",
                "authority_class": "bp-baseline",
                "data_origin": "static-copy",
                "origin_refs": ["ACTION-ORDER-READ"],
                "evidence_refs": ["EVIDENCE-ORDER-CONTENT"],
                "isolation_evidence": [],
                "completion_evidence": None,
            } for item in preview_document["items"]],
        }
        content_path = self.root / "frontend-content-evidence.json"
        write(content_path, content_evidence)
        content = subprocess.run(
            [
                sys.executable, str(CONTENT_TRUTH), "--project-root", str(self.root),
                "--confirm", "scan", "--task-id", task_id, "--review-range", review_range,
                "--repository-revision", self.head, "--route-entry", "src/App.tsx",
                "--evidence", str(content_path),
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, content.returncode, content.stdout + content.stderr)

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
                "--task-id", TASK, "--review-range", self.review_range,
                "--maintained-at", "2026-07-15T13:00:00+08:00", "closeout",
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
                "--task-id", TASK, "--review-range", self.review_range,
                "--maintained-at", "2026-07-15T13:00:00+08:00", "--confirm", "closeout",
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

    def test_root_maintain_rolls_task_a_to_b_without_new_p2_and_keeps_p7_closed(self) -> None:
        status_path = self.root / "outputs/frontend/10_planned/00_lifecycle.yaml"
        write(status_path, self.ready_lifecycle())
        self.seed_verified_frontend()
        verified = self.root / "outputs/frontend/20_verified"
        before = status_path.read_bytes()

        task_a = subprocess.run(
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

        self.assertEqual(0, task_a.returncode, task_a.stdout + task_a.stderr)
        report_a = json.loads(task_a.stdout)
        self.assertEqual("not_evaluated", report_a["semantic_completeness"]["status"])
        self.assertNotEqual(before, status_path.read_bytes())
        lifecycle_after_a = json.loads(status_path.read_text(encoding="utf-8"))
        self.assertEqual(TASK, lifecycle_after_a["verification_reconciliation"]["task_id"])
        self.assertNotEqual("passed", lifecycle_after_a["gates"]["P7"]["state"])
        event_a_id = report_a["admission"]["event_id"]
        event_a_path = self.root / f"outputs/frontend/20_verified/maintenance-events/{event_a_id}.yaml"
        event_a_bytes = event_a_path.read_bytes()
        receipt_a = json.loads((
            self.root / f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual(event_a_id, receipt_a["event_id"])
        self.assertEqual("legacy-baseline-observed", receipt_a["event_type"])

        task_b_id = "TASK-CLOSEOUT-ORDER-FOLLOWUP"
        task_b = subprocess.run(
            [
                sys.executable,
                str(POMASTER_CLI),
                "--project-root",
                str(self.root),
                "--task-id",
                task_b_id,
                "--review-range",
                "followup-review",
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
        self.assertEqual(0, task_b.returncode, task_b.stdout + task_b.stderr)
        report_b = json.loads(task_b.stdout)
        self.assertEqual("MAINTAIN_PROVENANCE_ADVANCE", report_b["admission"]["code"])
        self.assertEqual(event_a_id, report_b["admission"]["previous_event_id"])
        self.assertEqual(event_a_bytes, event_a_path.read_bytes())
        event_b_id = report_b["admission"]["event_id"]
        event_b = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{event_b_id}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual(task_b_id, event_b["task_id"])
        self.assertEqual("2026-07-15T13:00:00+08:00", event_b["maintained_at"])
        self.assertEqual(event_a_id, event_b["previous_event_id"])
        snapshot_b = json.loads((
            verified / "00_verification-snapshot.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual(task_b_id, snapshot_b["task_id"])
        self.assertEqual("followup-review", snapshot_b["review_range"])
        content_b = json.loads((
            verified / "07_ui-content-truth-map.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual(task_b_id, content_b["task_id"])
        self.assertEqual("followup-review", content_b["review_range"])
        lifecycle_b = json.loads(status_path.read_text(encoding="utf-8"))
        self.assertEqual(
            task_b_id,
            lifecycle_b["verification_reconciliation"]["task_id"],
        )
        self.assertEqual(
            TASK,
            lifecycle_b["implementation_authorization"]["task_id"],
        )
        anatomy_receipt_b = json.loads((
            verified / f"lane-receipts/anatomy/{task_b_id}.yaml"
        ).read_text(encoding="utf-8"))
        handoff_receipt_b = json.loads((
            self.root
            / f"outputs/handoffs/frontend-to-backend/sync-receipts/{task_b_id}.yaml"
        ).read_text(encoding="utf-8"))
        for lane_receipt in (anatomy_receipt_b, handoff_receipt_b):
            self.assertEqual(task_b_id, lane_receipt["task_id"])
            self.assertEqual("followup-review", lane_receipt["review_range"])
        self.assertTrue((
            self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        ).is_file())
        current_state = json.loads((
            self.root / "outputs/frontend/20_verified/08_current-state.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual("frontend-delivery-current-state", current_state["subject_id"])
        self.assertEqual(TASK, current_state["implementation_origin_task_id"])
        self.assertEqual(event_b_id, current_state["latest_event_id"])
        self.assertIn(
            f"outputs/frontend/20_verified/receipts/{TASK}.maintenance.yaml",
            current_state["superseded_receipts"],
        )

        events_before_rerun = sorted(
            path.read_bytes()
            for path in (self.root / "outputs/frontend/20_verified/maintenance-events").glob("*.yaml")
        )
        rerun = subprocess.run(
            [
                sys.executable,
                str(POMASTER_CLI),
                "--project-root",
                str(self.root),
                "--task-id",
                task_b_id,
                "--review-range",
                "followup-review",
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
        self.assertEqual(0, rerun.returncode, rerun.stdout + rerun.stderr)
        self.assertFalse(json.loads(rerun.stdout)["admission"]["event_created"])
        self.assertEqual(
            events_before_rerun,
            sorted(
                path.read_bytes()
                for path in (self.root / "outputs/frontend/20_verified/maintenance-events").glob("*.yaml")
            ),
        )
        self.assertFalse((
            self.root / f"outputs/.pomaster/closeout-receipts/{TASK}.json"
        ).exists())

        event_a_receipt_path = (
            self.root
            / f"outputs/frontend/20_verified/maintenance-events/{event_a_id}.receipt.yaml"
        )
        event_a_receipt_bytes = event_a_receipt_path.read_bytes()
        event_a_receipt_path.unlink()
        missing_ancestor_receipt = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", "TASK-MISSING-ANCESTOR-RECEIPT",
                "--review-range", "ancestor-receipt-review",
                "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertNotEqual(
            0, missing_ancestor_receipt.returncode, missing_ancestor_receipt.stdout
        )
        self.assertEqual(
            "MAINTAIN_EVIDENCE_DRIFT",
            json.loads(missing_ancestor_receipt.stdout)["error"]["code"],
        )
        event_a_receipt_path.write_bytes(event_a_receipt_bytes)

        event_a = json.loads(event_a_bytes)
        event_a["reason"] = "tampered ancestor after commit"
        write(event_a_path, event_a)
        forged_ancestor = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", "TASK-FORGED-ANCESTOR", "--review-range", "forged-review",
                "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertNotEqual(0, forged_ancestor.returncode, forged_ancestor.stdout)
        self.assertEqual(
            "MAINTAIN_EVENT_COLLISION",
            json.loads(forged_ancestor.stdout)["error"]["code"],
        )

        takeover = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", "TASK-EXPLICIT-TAKEOVER", "--review-range", "takeover-review",
                "--actor", "frontend-owner", "--reason", "replace corrupt historical lineage",
                "--confirm", "takeover",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, takeover.returncode, takeover.stdout + takeover.stderr)
        takeover_report = json.loads(takeover.stdout)
        takeover_event = json.loads((
            self.root
            / "outputs/frontend/20_verified/maintenance-events"
            / f"{takeover_report['admission']['event_id']}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual("takeover", takeover_event["event_type"])
        self.assertIsNone(takeover_event["previous_event_id"])

        post_takeover = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", "TASK-POST-TAKEOVER", "--review-range", "post-takeover-review",
                "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(
            0, post_takeover.returncode, post_takeover.stdout + post_takeover.stderr
        )

    def test_root_maintain_fails_closed_for_fact_drift_and_requires_rebind_for_authority(self) -> None:
        write(self.root / "outputs/frontend/10_planned/00_lifecycle.yaml", self.ready_lifecycle())
        self.seed_verified_frontend()
        command = [
            sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
            "--task-id", TASK, "--review-range", self.review_range, "--confirm", "maintain",
        ]
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        baseline = subprocess.run(
            command, cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, baseline.returncode, baseline.stdout + baseline.stderr)

        source = self.root / "src/order.ts"
        source.write_text("export const order = 3;\n", encoding="utf-8")
        drift = subprocess.run(
            [*command[:-2], "maintain"], cwd=self.root, text=True, encoding="utf-8",
            errors="replace", capture_output=True, check=False, env=env,
        )
        self.assertNotEqual(0, drift.returncode, drift.stdout)
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", json.loads(drift.stdout)["error"]["code"])

        # Restore facts, then change the BP authority baseline. Normal maintain
        # must stop at the explicit authority boundary; rebind records consent.
        source.write_text("export const order = 2;\n", encoding="utf-8")
        baseline_path = self.root / "outputs/frontend/00_input/blueprint-baseline.yaml"
        authority = json.loads(baseline_path.read_text(encoding="utf-8"))
        authority["authority_note"] = "reviewed scope revision"
        write(baseline_path, authority)
        blocked = subprocess.run(
            [*command[:-2], "maintain"], cwd=self.root, text=True, encoding="utf-8",
            errors="replace", capture_output=True, check=False, env=env,
        )
        self.assertNotEqual(0, blocked.returncode, blocked.stdout)
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", json.loads(blocked.stdout)["error"]["code"])

        stale_rebind = subprocess.run(
            [
                *command[:-2], "--actor", "BP-OWNER", "--reason", "approved scope rebind",
                "rebind",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False, env=env,
        )
        self.assertNotEqual(0, stale_rebind.returncode, stale_rebind.stdout)
        self.assertEqual(
            "MAINTAIN_REBIND_REQUIRED",
            json.loads(stale_rebind.stdout)["error"]["code"],
        )

        # Explicit rebind is an admission boundary, not a substitute for
        # rebuilding the changed authority chain. Reconcile the matrix and
        # confirmation, then issue a fresh P2 bound to those canonical bytes.
        planned = self.root / "outputs/frontend/10_planned"
        matrix_path = planned / "10_action-responsibility-matrix.yaml"
        current_matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        matrix_path.write_bytes(truth_pretty_bytes(reconcile_matrix(self.root, current_matrix)))
        confirmation = build_predevelopment_confirmation(self.root)
        (planned / "11_predevelopment-confirmation.yaml").write_bytes(
            truth_pretty_bytes(confirmation)
        )
        confirmation_markdown = (
            self.root
            / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
        )
        confirmation_markdown.write_bytes(render_predevelopment_confirmation(confirmation))
        lifecycle_path = planned / "00_lifecycle.yaml"
        lifecycle = json.loads(lifecycle_path.read_text(encoding="utf-8"))
        authorization = lifecycle["implementation_authorization"]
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
        p2_payload = truth_pretty_bytes(p2_receipt)
        p2_path.write_bytes(p2_payload)
        authorization["p2_receipt"]["sha256"] = hashlib.sha256(p2_payload).hexdigest()
        lifecycle_path.write_bytes(truth_pretty_bytes(lifecycle))

        rebound = subprocess.run(
            [
                *command[:-2], "--actor", "BP-OWNER", "--reason", "approved scope rebind",
                "rebind",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, rebound.returncode, rebound.stdout + rebound.stderr)
        self.assertEqual("rebind", json.loads(rebound.stdout)["admission"]["event_type"])

    def test_unadjudicated_content_item_reports_the_stable_maintenance_contract(self) -> None:
        """Drive the content-truth raise site inside `_plan_frontend_flow`.

        Dropping one adjudication from the persisted map makes the rescan find a
        content item nobody has reviewed, which is the only condition that
        reaches this site.  The traceback frame plus the site-unique message
        prove the refusal is this site's, not an incidental upstream failure.
        """

        import importlib.util
        import traceback

        write(self.root / "outputs/frontend/10_planned/00_lifecycle.yaml", self.ready_lifecycle())
        self.seed_verified_frontend()

        content_path = self.root / "outputs/frontend/20_verified/07_ui-content-truth-map.yaml"
        persisted = json.loads(content_path.read_text(encoding="utf-8"))
        self.assertEqual("complete", persisted["coverage"]["coverage_state"])
        self.assertEqual([], persisted["blockers"])
        self.assertGreaterEqual(len(persisted["items"]), 1)
        dropped = persisted["items"].pop(0)
        write(content_path, persisted)

        spec = importlib.util.spec_from_file_location(
            "pomaster_cli_for_closeout_sequence_tests", POMASTER_CLI
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        import argparse

        args = argparse.Namespace(
            project_root=self.root,
            command="maintain",
            task_id=TASK,
            review_range=self.review_range,
            lane="frontend",
            actor=None,
            reason=None,
            maintained_at=None,
            repository_revision=None,
            frontend_verification_evidence=None,
            frontend_content_evidence=None,
            frontend_route_entry=[],
            frontend_max_files=2000,
        )
        try:
            module._plan_frontend_flow(self.root, args, {})
        except module.MaintenanceError as exc:
            error = exc
            frames = [frame.name for frame in traceback.extract_tb(exc.__traceback__)]
        else:
            self.fail("frontend maintenance accepted an unadjudicated content item")

        self.assertIn("_plan_frontend_flow", frames)
        value = error.as_dict()
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", value["code"])
        self.assertEqual(
            "frontend UI content truth scan is not verified and complete",
            value["message"],
        )
        self.assertEqual(None, value["hash_type"])
        self.assertEqual(
            "outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
            value["conflict_object"],
        )
        self.assertEqual("evidence_state=verified; blockers=0", value["expected"])
        # Bounded by construction: the count, never the list. Script-layer copy
        # is now visible to the scanner, so an un-adjudicated consumer reaches
        # this site with hundreds of blockers; this stable-contract message must
        # not grow with them. The enumerable detail comes from rerunning the
        # scan (`recovery_action`), not from the exception.
        #
        # The count is still pinned to the dropped item so the refusal cannot
        # pass on an incidental blocker: the persisted map had zero blockers, so
        # the only ones left are `_missing_evidence_blockers(dropped)` — one
        # CONTENT-EVIDENCE-MISSING plus one per distinct candidate reason.
        expected_blockers = 1 + len(set(dropped.get("candidate_reasons", [])))
        self.assertGreaterEqual(expected_blockers, 1)
        self.assertEqual(
            f"evidence_state=failed; blockers={expected_blockers}", str(value["actual"])
        )
        self.assertNotIn(dropped["id"], str(value["actual"]))
        self.assertFalse(value["retryable"])
        self.assertTrue(str(value["recovery_action"]).strip())


    # --- P2-1 (PM-MNT-04): orphaned immutable history ------------------------

    def _pomaster(self, command: str, task_id: str, review_range: str, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", task_id, "--review-range", review_range, *extra, command,
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )

    def _first_maintain(self) -> dict:
        write(self.root / "outputs/frontend/10_planned/00_lifecycle.yaml", self.ready_lifecycle())
        self.seed_verified_frontend()
        first = self._pomaster("maintain", TASK, self.review_range, "--confirm")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        return json.loads(first.stdout)

    def test_deleting_current_state_requires_takeover(self) -> None:
        report = self._first_maintain()
        event_id = report["admission"]["event_id"]
        (self.root / "outputs/frontend/20_verified/08_current-state.yaml").unlink()

        again = self._pomaster("maintain", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "followup-review")
        self.assertNotEqual(0, again.returncode, again.stdout)
        error = json.loads(again.stdout)["error"]
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", error["code"])
        self.assertEqual("ORPHAN_EVENTS", error["reason_code"])
        self.assertIn(event_id, error["details"]["orphaned_event_ids"])
        self.assertTrue(any("takeover" in command for command in error["recovery_commands"]))

    def test_takeover_records_orphaned_event_ids(self) -> None:
        report = self._first_maintain()
        event_id = report["admission"]["event_id"]
        (self.root / "outputs/frontend/20_verified/08_current-state.yaml").unlink()

        takeover = self._pomaster(
            "takeover", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "followup-review",
            "--actor", "USER-OWNER", "--reason", "restore lost current-state", "--confirm",
        )
        self.assertEqual(0, takeover.returncode, takeover.stdout + takeover.stderr)
        admission = json.loads(takeover.stdout)["admission"]
        self.assertEqual("takeover", admission["event_type"])
        event = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{admission['event_id']}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertIsNone(event["previous_event_id"])
        self.assertIn(event_id, event["orphaned_event_ids"])
        self.assertNotIn(admission["event_id"], event["orphaned_event_ids"])

    def test_deleting_root_state_requires_takeover(self) -> None:
        report = self._first_maintain()
        root_state = self.root / "outputs/audit/maintenance-current-state.yaml"
        root_event_id = json.loads(root_state.read_text(encoding="utf-8"))["latest_event_id"]
        root_state.unlink()

        again = self._pomaster("maintain", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "followup-review")
        self.assertNotEqual(0, again.returncode, again.stdout)
        error = json.loads(again.stdout)["error"]
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", error["code"])
        self.assertEqual("ORPHAN_EVENTS", error["reason_code"])
        self.assertIn(root_event_id, error["details"]["orphaned_event_ids"])
        self.assertTrue(report["admission"]["event_id"])

        takeover = self._pomaster(
            "takeover", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "followup-review",
            "--actor", "USER-OWNER", "--reason", "restore lost root state", "--confirm",
        )
        self.assertEqual(0, takeover.returncode, takeover.stdout + takeover.stderr)
        new_root = json.loads(root_state.read_text(encoding="utf-8"))
        root_event = json.loads((
            self.root / "outputs/audit/maintenance-events" / f"{new_root['latest_event_id']}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertIsNone(root_event["previous_event_id"])
        self.assertIn(root_event_id, root_event["orphaned_event_ids"])


    # --- P2-2 (PM-MNT-03): frontend facts projection v2 ----------------------

    def test_head_only_commit_between_maintains_is_provenance_advance(self) -> None:
        report = self._first_maintain()
        first_event_id = report["admission"]["event_id"]
        self.git("commit", "--allow-empty", "-m", "head-only commit")
        new_head = self.git("rev-parse", "HEAD").stdout.strip()

        second = self._pomaster(
            "maintain", "TASK-CLOSEOUT-ORDER-FOLLOWUP", f"{self.head}..{new_head}",
            "--repository-revision", new_head, "--confirm",
        )
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        admission = json.loads(second.stdout)["admission"]
        self.assertEqual("MAINTAIN_PROVENANCE_ADVANCE", admission["code"])
        self.assertEqual(first_event_id, admission["previous_event_id"])
        event = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{admission['event_id']}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual("provenance-advance", event["event_type"])
        self.assertEqual(2, event["fingerprint_versions"]["facts"])
        self.assertEqual(event["before"]["facts_sha256"], event["after"]["facts_sha256"])
        snapshot = json.loads((
            self.root / "outputs/frontend/20_verified/00_verification-snapshot.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual(new_head, snapshot["repository_revision"])


    def _maintain_in_process(self, versions: dict[str, int], *argv: str) -> tuple[int, dict]:
        """Run root maintain in-process with the frontend fingerprint versions patched.

        All-1 versions reproduce a legacy (pre-P2-2) event: v1 facts and no
        ``fingerprint_versions`` field.
        """
        import contextlib
        import importlib.util
        import io

        spec = importlib.util.spec_from_file_location("pomaster_cli_v1_fixture", POMASTER_CLI)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        module.FRONTEND_FINGERPRINT_VERSIONS = dict(versions)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = module.main(["--project-root", str(self.root), *argv])
        return code, json.loads(output.getvalue())

    def _legacy_v1_first_maintain(self) -> str:
        write(self.root / "outputs/frontend/10_planned/00_lifecycle.yaml", self.ready_lifecycle())
        self.seed_verified_frontend()
        code, report = self._maintain_in_process(
            {"authority": 1, "facts": 1, "artifact": 1},
            "--task-id", TASK, "--review-range", self.review_range, "--confirm", "maintain",
        )
        self.assertEqual(0, code, report)
        event_id = report["admission"]["event_id"]
        event = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{event_id}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertNotIn("fingerprint_versions", event)
        return event_id

    def test_v1_chain_first_event_records_transition_v1_matched(self) -> None:
        legacy_event_id = self._legacy_v1_first_maintain()
        self.git("commit", "--allow-empty", "-m", "head-only commit")
        new_head = self.git("rev-parse", "HEAD").stdout.strip()

        second = self._pomaster(
            "maintain", "TASK-CLOSEOUT-ORDER-FOLLOWUP", f"{self.head}..{new_head}",
            "--repository-revision", new_head, "--confirm",
        )
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        admission = json.loads(second.stdout)["admission"]
        self.assertEqual("MAINTAIN_PROVENANCE_ADVANCE", admission["code"])
        self.assertEqual(legacy_event_id, admission["previous_event_id"])
        legacy = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{legacy_event_id}.yaml"
        ).read_text(encoding="utf-8"))
        event = json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{admission['event_id']}.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual({"authority": 1, "facts": 2, "artifact": 1}, event["fingerprint_versions"])
        transition = event["transition"]
        self.assertEqual(("facts", 1, 2, True), (
            transition["layer"], transition["from"], transition["to"], transition["v1_matched"],
        ))
        self.assertEqual(legacy["after"]["facts_sha256"], transition["v1_anchor"])
        self.assertNotEqual(legacy["after"]["facts_sha256"], event["before"]["facts_sha256"])
        self.assertEqual(event["before"]["facts_sha256"], event["after"]["facts_sha256"])

    def test_v1_mismatch_not_laundered_by_v2(self) -> None:
        self._legacy_v1_first_maintain()
        # Out-of-band provenance-only edit: v2 would call the files equal, but the
        # chain declares v1, and under v1 the disk no longer matches its tip.
        anatomy = self.root / "outputs/frontend/20_verified/01_code-anatomy.yaml"
        document = json.loads(anatomy.read_text(encoding="utf-8"))
        document["coordinates"][0]["line_snapshot"]["repository_revision"] = "0" * 40
        anatomy.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        second = self._pomaster("maintain", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "followup-review")
        self.assertNotEqual(0, second.returncode, second.stdout)
        error = json.loads(second.stdout)["error"]
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error["code"])
        self.assertEqual("facts_sha256", error["hash_type"])

    def test_fingerprint_versions_never_fall_back(self) -> None:
        self._first_maintain()
        code, report = self._maintain_in_process(
            {"authority": 1, "facts": 1, "artifact": 1},
            "--task-id", "TASK-CLOSEOUT-ORDER-FOLLOWUP", "--review-range", "followup-review", "maintain",
        )
        self.assertNotEqual(0, code)
        self.assertEqual("MAINTAIN_EVENT_COLLISION", report["error"]["code"])
        self.assertEqual("FINGERPRINT_DOWNGRADE", report["error"]["reason_code"])


    # --- P2-4 (PM-MNT-02): legal advance in root maintain --------------------

    FOLLOWUP = "TASK-CLOSEOUT-ORDER-FOLLOWUP"

    def _event(self, event_id: str) -> dict:
        return json.loads((
            self.root / f"outputs/frontend/20_verified/maintenance-events/{event_id}.yaml"
        ).read_text(encoding="utf-8"))

    def _evidence_variant(self, name: str, *, drop_ids: tuple[str, ...] = (), **updates) -> str:
        """Copy the seed verification evidence with new provenance (and optional retirements)."""
        evidence = json.loads((self.root / "frontend-verification-evidence.json").read_text(encoding="utf-8"))
        for category, proofs in evidence["categories"].items():
            evidence["categories"][category] = [proof for proof in proofs if proof["id"] not in drop_ids]
        evidence.update({"task_id": self.FOLLOWUP, "review_range": "followup-review",
                         "verified_at": "2026-07-15T14:00:00+08:00"})
        evidence.update(updates)
        write(self.root / name, evidence)
        return name

    def _refresh_proofs(self, name: str) -> None:
        """Rebind every proof in an evidence file to the current scan bytes."""
        evidence = json.loads((self.root / name).read_text(encoding="utf-8"))
        records = {}
        for sidecar, keys in (
            ("01_code-anatomy.yaml", ("coordinates", "routes")), ("02_runtime-build-map.yaml", ("entries",)),
            ("03_api-integration-map.yaml", ("operations",)), ("04_test-acceptance-map.yaml", ("acceptances",)),
        ):
            document = json.loads((self.root / "outputs/frontend/20_verified" / sidecar).read_text(encoding="utf-8"))
            for key in keys:
                for item in document.get(key, []):
                    records[item["id"]] = item
        for proofs in evidence["categories"].values():
            for proof in proofs:
                source = self.root / proof["file_path"]
                proof["file_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
        write(self.root / name, evidence)

    def _seed_with_copy_ts(self) -> dict:
        (self.root / "src/copy.ts").write_text("export const copyText = '订单';\n", encoding="utf-8")
        write(self.root / "outputs/frontend/10_planned/00_lifecycle.yaml", self.ready_lifecycle())
        self.seed_verified_frontend()
        code = json.loads((self.root / "outputs/frontend/20_verified/01_code-anatomy.yaml").read_text(encoding="utf-8"))
        record = next(item for item in code["coordinates"] if item["file_path"] == "src/copy.ts")
        evidence_path = self.root / "frontend-verification-evidence.json"
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        evidence["categories"]["code"].append({
            "id": record["id"], "file_path": record["file_path"], "file_sha256": record["file_sha256"],
            "evidence_refs": ["review:copy"],
        })
        write(evidence_path, evidence)
        reconciled = subprocess.run(
            [sys.executable, str(FRONTEND_RECONCILE), "--project-root", str(self.root),
             "--evidence", str(evidence_path), "--confirm"],
            text=True, encoding="utf-8", capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, reconciled.returncode, reconciled.stdout + reconciled.stderr)
        first = self._pomaster("maintain", TASK, self.review_range, "--confirm")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        return {"record": record, "event_id": json.loads(first.stdout)["admission"]["event_id"]}

    def test_copy_ts_stub_missing_retired_then_not_carried(self) -> None:
        seeded = self._seed_with_copy_ts()
        record = seeded["record"]
        (self.root / "src/copy.ts").write_text("export {};\n", encoding="utf-8")

        blocked = self._pomaster("maintain", self.FOLLOWUP, "followup-review")
        self.assertNotEqual(0, blocked.returncode, blocked.stdout)
        error = json.loads(blocked.stdout)["error"]
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", error["reason_code"])
        self.assertIn(record["id"], error["details"]["missing_ids"])
        self.assertTrue(error["recovery_commands"])

        retirement = {
            "id": record["id"], "kind": "missing_retired", "reason": "copy.ts 已被清空为桩，文案迁入 App",
            "actor": "USER-OWNER",
            "last_anchor": {"category": "code", "file_path": "src/copy.ts", "symbol": record["symbol"],
                            "last_verified_file_sha256": record["file_sha256"]},
        }
        name = self._evidence_variant("retire-evidence.json", drop_ids=(record["id"],), retirements=[retirement])
        advanced = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "retire the stubbed copy module", "--confirm",
        )
        self.assertEqual(0, advanced.returncode, advanced.stdout + advanced.stderr)
        admission = json.loads(advanced.stdout)["admission"]
        self.assertEqual("evidence-advance", admission["event_type"])
        self.assertEqual(seeded["event_id"], admission["previous_event_id"])
        event = self._event(admission["event_id"])
        self.assertEqual([record["id"]], [item["id"] for item in event["retirements"]])
        self.assertIn(record["id"], event["advance"]["affected_ids"])
        self.assertEqual("PASS", event["advance"]["rejudge"]["verdict"])
        code = json.loads((self.root / "outputs/frontend/20_verified/01_code-anatomy.yaml").read_text(encoding="utf-8"))
        self.assertNotIn(record["id"], {item["id"] for item in code["coordinates"]})

        later = self._pomaster("maintain", "TASK-CLOSEOUT-ORDER-LATER", "later-review", "--confirm")
        self.assertEqual(0, later.returncode, later.stdout + later.stderr)
        self.assertEqual("MAINTAIN_PROVENANCE_ADVANCE", json.loads(later.stdout)["admission"]["code"])
        code = json.loads((self.root / "outputs/frontend/20_verified/01_code-anatomy.yaml").read_text(encoding="utf-8"))
        self.assertNotIn(record["id"], {item["id"] for item in code["coordinates"]})

    def test_placeholder_retirement_reason_surfaces_retirement_invalid(self) -> None:
        # Contract row "Retirement entry invalid → MAINTAIN_EVIDENCE_DRIFT / RETIREMENT_INVALID"
        # must hold through root maintain, not only in standalone reconcile.
        seeded = self._seed_with_copy_ts()
        record = seeded["record"]
        (self.root / "src/copy.ts").write_text("export {};\n", encoding="utf-8")
        retirement = {
            "id": record["id"], "kind": "missing_retired", "reason": "待填写：说明为什么退役",
            "actor": "USER-OWNER",
            "last_anchor": {"category": "code", "file_path": "src/copy.ts", "symbol": record["symbol"],
                            "last_verified_file_sha256": record["file_sha256"]},
        }
        name = self._evidence_variant("placeholder-evidence.json", drop_ids=(record["id"],), retirements=[retirement])
        state = self.root / "outputs/frontend/20_verified/08_current-state.yaml"
        before = state.read_bytes()
        refused = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "retire the stubbed copy module", "--confirm",
        )
        self.assertNotEqual(0, refused.returncode, refused.stdout)
        error = json.loads(refused.stdout)["error"]
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error["code"])
        self.assertEqual("RETIREMENT_INVALID", error["reason_code"])
        self.assertIn("retirements[0].reason", " ".join(error["details"]["errors"]))
        self.assertIn("retirements", error["recovery_action"])
        self.assertEqual(before, state.read_bytes())

    def _edit_app_and_evidence(self) -> str:
        app = self.root / "src/App.tsx"
        app.write_text(app.read_text(encoding="utf-8") + "// reviewed\n", encoding="utf-8")
        name = self._evidence_variant("edit-evidence.json")
        self._refresh_proofs(name)
        return name

    def test_verified_edit_with_evidence_appends_evidence_advance(self) -> None:
        first = self._first_maintain()["admission"]["event_id"]
        name = self._edit_app_and_evidence()

        blocked = self._pomaster("maintain", self.FOLLOWUP, "followup-review")
        self.assertNotEqual(0, blocked.returncode, blocked.stdout)
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", json.loads(blocked.stdout)["error"]["reason_code"])

        advanced = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "verified App edit", "--confirm",
        )
        self.assertEqual(0, advanced.returncode, advanced.stdout + advanced.stderr)
        admission = json.loads(advanced.stdout)["admission"]
        self.assertEqual("evidence-advance", admission["event_type"])
        self.assertEqual(first, admission["previous_event_id"])
        event = self._event(admission["event_id"])
        previous = self._event(first)
        advance = event["advance"]
        self.assertEqual("pomaster-advance/v1", advance["schema"])
        self.assertEqual("explicit-evidence", advance["basis"])
        self.assertEqual(previous["after"]["facts_sha256"], advance["old_anchor"]["facts_sha256"])
        self.assertEqual(event["after"]["facts_sha256"], advance["new_anchor"]["facts_sha256"])
        self.assertNotEqual(advance["old_anchor"]["facts_sha256"], advance["new_anchor"]["facts_sha256"])
        self.assertTrue(advance["evidence_refs"][0].startswith("edit-evidence.json#sha256="))
        self.assertEqual({"kind": "exact", "checked_against": "previous-event-after"}, event["boundary"])

    # --- P3-3 (PM-CONTENT-04): ADVANCE content re-judgement ------------------

    def _advance(self, name: str, *extra: str) -> subprocess.CompletedProcess[str]:
        return self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "verified App edit", *extra,
        )

    def test_evidence_advance_runs_selected_gates(self) -> None:
        self._first_maintain()
        name = self._edit_app_and_evidence()
        dry = self._advance(name)
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        preview = json.loads(dry.stdout)["admission"]["rejudge_preview"]
        self.assertEqual("rejudge-rules-v1", preview["selection"]["rules_version"])
        gates = {row["gate"]: row for row in preview["gates_run"]}
        self.assertIn("src/App.tsx", gates["fe.cc.ai_coding_violations"]["triggers"])
        self.assertEqual("PASS", gates["fe.facts.snapshot-digest"]["result"])
        self.assertNotIn("fe.cc.registry_reference_integrity", gates)

        advanced = self._advance(name, "--confirm")
        self.assertEqual(0, advanced.returncode, advanced.stdout + advanced.stderr)
        event = self._event(json.loads(advanced.stdout)["admission"]["event_id"])
        self.assertEqual(preview, event["advance"]["rejudge"])

    def test_advance_denied_on_violation_in_changed_file(self) -> None:
        first = self._first_maintain()["admission"]["event_id"]
        app = self.root / "src/App.tsx"
        app.write_text(app.read_text(encoding="utf-8") + "// request policy: retry: true\n", encoding="utf-8")
        name = self._evidence_variant("violation-evidence.json")
        self._refresh_proofs(name)
        state = self.root / "outputs/frontend/20_verified/08_current-state.yaml"
        before = state.read_bytes()

        denied = self._advance(name, "--confirm")
        self.assertNotEqual(0, denied.returncode, denied.stdout)
        error = json.loads(denied.stdout)["error"]
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error["code"])
        self.assertEqual("ADVANCE_REJUDGE_FAILED", error["reason_code"])
        self.assertEqual("fe.cc.ai_coding_violations", error["conflict_object"])
        self.assertEqual("src/App.tsx", error["details"]["violations"][0]["file"])
        self.assertEqual("DENY", error["details"]["verdict"])
        self.assertTrue(error["recovery_commands"])
        self.assertEqual(before, state.read_bytes())
        self.assertEqual(first, json.loads(state.read_text(encoding="utf-8"))["latest_event_id"])

    def test_inherited_violation_does_not_block(self) -> None:
        self._first_maintain()
        # Debt outside the advance: not a verified record, not a changed path.
        (self.root / "src/legacy-request.ts").write_text("// legacy request policy: retry: true\n", encoding="utf-8")
        name = self._edit_app_and_evidence()
        advanced = self._advance(name, "--confirm")
        self.assertEqual(0, advanced.returncode, advanced.stdout + advanced.stderr)
        event = self._event(json.loads(advanced.stdout)["admission"]["event_id"])
        gates = {row["gate"]: row for row in event["advance"]["rejudge"]["gates_run"]}
        self.assertEqual("PASS", gates["fe.cc.ai_coding_violations"]["result"])
        self.assertGreaterEqual(gates["fe.cc.ai_coding_violations"]["inherited"], 1)

    def test_opt_in_layer_removed_without_retire_denies(self) -> None:
        checklist = self.root / "outputs/frontend/10_planned/frontend-gap-checklist.yaml"
        write(checklist, {"schema_version": 1, "document_type": "frontend-gap-checklist", "items": []})
        first = self._first_maintain()["admission"]["event_id"]
        self.assertIn("gap_checklist", self._event(first)["opt_in_layers"])
        checklist.unlink()
        name = self._edit_app_and_evidence()

        denied = self._advance(name)
        self.assertNotEqual(0, denied.returncode, denied.stdout)
        error = json.loads(denied.stdout)["error"]
        self.assertEqual("ADVANCE_REJUDGE_FAILED", error["reason_code"])
        self.assertEqual("opt_in_removed:gap_checklist", error["conflict_object"])

        evidence = json.loads((self.root / name).read_text(encoding="utf-8"))
        evidence["retirements"] = [{
            "id": "OPTIN-GAP-CHECKLIST", "kind": "opt_in_retired",
            "reason": "gap checklist superseded by the readiness report", "actor": "USER-OWNER",
            "last_anchor": {"layer": "gap_checklist", "path": "outputs/frontend/10_planned/frontend-gap-checklist.yaml"},
        }]
        write(self.root / name, evidence)
        retired = self._advance(name, "--confirm")
        self.assertEqual(0, retired.returncode, retired.stdout + retired.stderr)
        event = self._event(json.loads(retired.stdout)["admission"]["event_id"])
        self.assertEqual(["OPTIN-GAP-CHECKLIST"], [item["id"] for item in event["retirements"]])
        self.assertNotIn("gap_checklist", event["opt_in_layers"])

    def test_evidence_with_default_actor_rejected(self) -> None:
        self._first_maintain()
        name = self._edit_app_and_evidence()
        result = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--reason", "verified App edit",
        )
        self.assertNotEqual(0, result.returncode, result.stdout)
        error = json.loads(result.stdout)["error"]
        self.assertEqual("ADVANCE_EVIDENCE_REQUIRED", error["reason_code"])
        self.assertFalse(error["details"]["actor_explicit"])

    def test_healthy_chain_takeover_with_fact_change_rejected(self) -> None:
        self._first_maintain()
        name = self._edit_app_and_evidence()
        result = self._pomaster(
            "takeover", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "wash the change",
        )
        self.assertNotEqual(0, result.returncode, result.stdout)
        error = json.loads(result.stdout)["error"]
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error["code"])
        self.assertEqual("TAKEOVER_CANNOT_ADVANCE", error["reason_code"])

    def test_out_of_band_semantic_sidecar_edit_is_tamper(self) -> None:
        self._first_maintain()
        anatomy = self.root / "outputs/frontend/20_verified/01_code-anatomy.yaml"
        document = json.loads(anatomy.read_text(encoding="utf-8"))
        document["modules"][0]["page_ids"] = ["PAGE-FORGED"]
        write(anatomy, document)

        unexplained = self._pomaster("maintain", self.FOLLOWUP, "followup-review")
        self.assertNotEqual(0, unexplained.returncode, unexplained.stdout)
        self.assertEqual("BOUNDARY_UNEXPLAINED", json.loads(unexplained.stdout)["error"]["reason_code"])

        name = self._evidence_variant("same-evidence.json")
        tamper = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review", "--frontend-verification-evidence", name,
            "--actor", "USER-OWNER", "--reason", "try to adopt the edit",
        )
        self.assertNotEqual(0, tamper.returncode, tamper.stdout)
        error = json.loads(tamper.stdout)["error"]
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", error["code"])
        self.assertEqual("TAMPER_SUSPECTED", error["reason_code"])

    def test_standalone_reconcile_then_same_evidence_is_recompute_equal(self) -> None:
        first = self._first_maintain()["admission"]["event_id"]
        app = self.root / "src/App.tsx"
        app.write_text(app.read_text(encoding="utf-8") + "// reviewed\n", encoding="utf-8")
        self.seed_verified_frontend(task_id=self.FOLLOWUP, review_range="followup-review",
                                    verified_at="2026-07-15T14:00:00+08:00")
        advanced = self._pomaster(
            "maintain", self.FOLLOWUP, "followup-review",
            "--frontend-verification-evidence", "frontend-verification-evidence.json",
            "--actor", "USER-OWNER", "--reason", "adopt the standalone reconcile", "--confirm",
        )
        self.assertEqual(0, advanced.returncode, advanced.stdout + advanced.stderr)
        admission = json.loads(advanced.stdout)["admission"]
        self.assertEqual("evidence-advance", admission["event_type"])
        self.assertEqual(first, admission["previous_event_id"])
        self.assertEqual("recompute-equal", self._event(admission["event_id"])["boundary"]["kind"])


if __name__ == "__main__":
    unittest.main()
