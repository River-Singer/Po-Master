from __future__ import annotations

import json
import hashlib
import subprocess
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do"
SCRIPTS = COMPONENT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

from manage_frontend_lifecycle import closeout, create_lifecycle, reconcile as lifecycle_reconcile  # noqa: E402
import compile_frontend_anatomy as anatomy_compiler  # noqa: E402
import scan_frontend_implementation as implementation_scanner  # noqa: E402
from delivery_truth_contract import pretty_bytes as truth_pretty_bytes, reconcile_matrix as reconcile_truth_matrix  # noqa: E402

SCAN = SCRIPTS / "scan_frontend_implementation.py"
RECONCILE = SCRIPTS / "reconcile_frontend_verification.py"
ANATOMY = SCRIPTS / "compile_frontend_anatomy.py"
BACKEND_HANDOFF = SCRIPTS / "compile_frontend_backend_handoff.py"
VALIDATE_V3 = SCRIPTS / "validate_frontend_delivery.py"
CONTENT_TRUTH = SCRIPTS / "scan_ui_content_truth.py"
VERIFIED = Path("outputs/frontend/20_verified")


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class FrontendPostdevMaintenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.blueprint_sha = "a" * 64
        write_json(
            self.root / "outputs/frontend/00_input/blueprint-baseline.yaml",
            {
                "schema_version": 2,
                "document_type": "blueprint-baseline",
                "blueprint": {
                    "id": "BP-ORDER",
                    "version": "1.0.0",
                    "sha256": self.blueprint_sha,
                    "approval_state": "approved",
                    "effective_state": "effective",
                },
                "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"},
                "scope_ids": ["REQ-ORDER-LIST"],
                "semantic_model": {
                    "actors": [{"id": "ACTOR-OPERATOR", "name": "运营人员"}],
                    "goals": [{"id": "GOAL-ORDER-LIST", "goal": "查看订单并识别处理状态"}],
                    "objects": [{"id": "OBJECT-ORDER", "name": "订单"}],
                    "rules": [{"id": "RULE-ORDER-VISIBILITY", "description": "仅展示当前角色可查看的订单"}],
                    "processes": [{"id": "PROCESS-ORDER-LIST", "name": "查看订单"}],
                    "tasks": [{"id": "TASK-ORDER-LIST", "name": "打开订单列表"}],
                    "actions": [{"id": "ACTION-ORDER-VIEW", "name": "查看订单列表"}],
                    "acceptances": [{
                        "id": "ACCEPT-ORDER-VIEW",
                        "given": "运营人员具有订单查看权限",
                        "when": "运营人员打开订单列表",
                        "then": "页面展示可查看的订单",
                    }],
                },
            },
        )
        planned = self.root / "outputs/frontend/10_planned"
        write_json(planned / "02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": self.blueprint_sha,
            "tasks": [{
                "id": "TASK-ORDER-LIST",
                "module_ids": ["MODULE-ORDER-LIST"],
                "page_id": "PAGE-ORDER-LIST",
                "action_ids": ["ACTION-ORDER-VIEW"],
                "acceptance_ids": ["ACCEPT-ORDER-VIEW"],
                "backend_capability_ids": [],
            }],
            "pages": [{"id": "PAGE-ORDER-LIST"}],
            "scenes": [{
                "id": "SCENE-ORDER-VIEW",
                "task_id": "TASK-ORDER-LIST",
                "page_id": "PAGE-ORDER-LIST",
                "acceptance_id": "ACCEPT-ORDER-VIEW",
                "given": "运营人员具有订单查看权限",
                "when": "运营人员打开订单列表",
                "then": "页面展示可查看的订单",
            }],
        })
        write_json(planned / "08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": self.blueprint_sha,
            "page_contracts": [{
                "id": "PAGE-ORDER-LIST",
                "action_surfaces": [{"action_id": "ACTION-ORDER-VIEW"}],
            }],
        })
        matrix = reconcile_truth_matrix(self.root)
        matrix["rows"][0]["disposition"] = {
            "kind": "frontend-local",
            "accountable_owner": "Frontend owner",
            "reason": "该动作仅展示已加载的数据",
            "review_trigger": "scope-change",
            "backend_capability_ids": [],
            "local_rule_refs": ["LOCAL-RULE-ORDER-VIEW"],
            "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-VIEW"],
        }
        matrix = reconcile_truth_matrix(self.root, matrix)
        (planned / "10_action-responsibility-matrix.yaml").write_bytes(truth_pretty_bytes(matrix))
        (self.root / "src").mkdir(parents=True)
        (self.root / "src/App.tsx").write_text(
            "export interface Order { id: string; status: string }\n"
            "export function useOrders() { return fetch('/api/orders') }\n"
            "export function App() { useOrders(); return <main><h1>订单列表</h1></main> }\n"
            "export const routes = [{ path: '/orders' }]\n",
            encoding="utf-8",
            newline="\n",
        )
        (self.root / "src/App.test.tsx").write_text(
            "export function orderFixture() { return { id: '1', status: 'new' } }\n"
            "test('loads order list', () => orderFixture())\n",
            encoding="utf-8",
            newline="\n",
        )
        write_json(
            self.root / "package.json",
            {
                "name": "frontend-consumer",
                "private": True,
                "scripts": {"build": "vite build", "dev": "vite", "test": "vitest run"},
            },
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, script: Path, *arguments: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(script), "--project-root", str(self.root), *arguments],
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        if ok and result.returncode != 0:
            self.fail(f"CLI failed: {result.stderr or result.stdout}")
        if not ok and result.returncode == 0:
            self.fail(f"CLI unexpectedly succeeded: {result.stdout}")
        return result

    def scan(self, trigger: str = "first-development") -> dict:
        result = self.run_cli(
            SCAN,
            "--task-id", "TASK-POSTDEV-1",
            "--review-range", "base..head",
            "--repository-revision", "revision-1",
            "--trigger", trigger,
            "--confirm",
        )
        return json.loads(result.stdout)

    def evidence(self) -> dict:
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        api = load_json(self.root / VERIFIED / "03_api-integration-map.yaml")
        tests = load_json(self.root / VERIFIED / "04_test-acceptance-map.yaml")
        runtime = load_json(self.root / VERIFIED / "02_runtime-build-map.yaml")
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
            if result:
                value["result"] = result
            return value

        return {
            "schema_version": 3,
            "document_type": "frontend-verification-evidence",
            "blueprint_sha256": self.blueprint_sha,
            "task_id": "TASK-POSTDEV-1",
            "review_range": "base..head",
            "repository_revision": "revision-1",
            "verified_at": "2026-07-15T12:00:00+08:00",
            "categories": {
                "code": [proof(route, "browser:/orders"), proof(coordinate, "review:App")],
                "api": [proof(operation, "contract-test:orders")],
                "test": [proof(acceptance, "command:test", result="passed")],
                "runtime": [proof(runtime_entry, "command:build", result="passed")],
            },
            "modules": [{
                "id": "MODULE-ORDER-LIST",
                "business_ids": ["REQ-ORDER-LIST"],
                "task_ids": ["TASK-ORDER-LIST"],
                "page_ids": ["PAGE-ORDER-LIST"],
                "state_ids": ["STATE-ORDER-LOADED"],
                "route_ids": [route["id"]],
                "code_ids": [coordinate["id"]],
                "api_ids": [operation["id"]],
                "test_ids": [acceptance["id"]],
                "runtime_ids": [runtime_entry["id"]],
            }],
            "drift_items": [],
        }

    def reconcile(self, evidence: dict | None = None) -> dict:
        path = self.root / "verification-evidence.json"
        write_json(path, evidence or self.evidence())
        result = self.run_cli(RECONCILE, "--evidence", str(path), "--confirm")
        self.write_content_truth()
        return json.loads(result.stdout)

    def write_content_truth(self) -> None:
        base = (
            "scan", "--task-id", "TASK-POSTDEV-1", "--review-range", "base..head",
            "--repository-revision", "revision-1", "--route-entry", "src/App.tsx",
        )
        preview = json.loads(self.run_cli(CONTENT_TRUTH, *base, ok=False).stdout)
        evidence = {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "TASK-POSTDEV-1",
            "review_range": "base..head",
            "repository_revision": "revision-1",
            "items": [{
                "id": item["id"],
                "wording_digest": item["wording_digest"],
                "semantic_class": "business-guidance",
                "claim_kind": "none",
                "authority_class": "bp-baseline",
                "data_origin": "static-copy",
                "origin_refs": ["REQ-ORDER-LIST"],
                "evidence_refs": ["EVIDENCE-ORDER-HEADING"],
                "isolation_evidence": [],
                "completion_evidence": None,
            } for item in preview["document"]["items"]],
        }
        evidence_path = self.root / "content-truth-evidence.json"
        write_json(evidence_path, evidence)
        self.run_cli(CONTENT_TRUTH, "--confirm", *base, "--evidence", str(evidence_path))

    def test_no_code_or_discovered_only_cannot_write_formal_anatomy(self) -> None:
        empty = Path(tempfile.mkdtemp(dir=self.root))
        write_json(
            empty / "outputs/frontend/00_input/blueprint-baseline.yaml",
            load_json(self.root / "outputs/frontend/00_input/blueprint-baseline.yaml"),
        )
        failed_scan = subprocess.run(
            [sys.executable, str(SCAN), "--project-root", str(empty), "--task-id", "TASK-EMPTY", "--review-range", "a..b", "--confirm"],
            text=True, encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertNotEqual(0, failed_scan.returncode)
        self.assertFalse((empty / VERIFIED).exists())

        self.scan()
        snapshot = load_json(self.root / VERIFIED / "00_verification-snapshot.yaml")
        self.assertEqual("discovered", snapshot["evidence_state"])
        self.assertTrue(all(item["evidence_state"] == "discovered" for item in load_json(self.root / VERIFIED / "01_code-anatomy.yaml")["coordinates"]))
        self.run_cli(ANATOMY, "--apply", ok=False)
        self.assertFalse((self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md").exists())
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())

    def test_reconcile_requires_all_four_fresh_evidence_categories(self) -> None:
        self.scan()
        before = {path.name: path.read_bytes() for path in (self.root / VERIFIED).glob("*.yaml")}
        evidence = self.evidence()
        evidence["categories"]["runtime"] = []
        path = self.root / "bad-evidence.json"
        write_json(path, evidence)
        self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        after = {path.name: path.read_bytes() for path in (self.root / VERIFIED).glob("*.yaml")}
        self.assertEqual(before, after)

        evidence = self.evidence()
        evidence["categories"]["api"][0]["file_sha256"] = "0" * 64
        write_json(path, evidence)
        self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        self.assertEqual(before, {item.name: item.read_bytes() for item in (self.root / VERIFIED).glob("*.yaml")})

    def test_anatomy_dry_run_accounts_for_default_lane_receipt(self) -> None:
        self.scan()
        self.reconcile()
        anatomy_relative = ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        receipt_relative = "outputs/frontend/20_verified/lane-receipts/anatomy/TASK-POSTDEV-1.yaml"

        preview = json.loads(self.run_cli(ANATOMY).stdout)
        self.assertEqual("would_change", preview["decision"])
        self.assertEqual(sorted([anatomy_relative, receipt_relative]), preview["changed_outputs"])
        self.assertFalse((self.root / anatomy_relative).exists())
        self.assertFalse((self.root / receipt_relative).exists())

        self.run_cli(ANATOMY, "--apply")
        current = json.loads(self.run_cli(ANATOMY).stdout)
        self.assertEqual("already_current", current["decision"])
        self.assertEqual([], current["changed_outputs"])

        receipt_path = self.root / receipt_relative
        receipt_before = receipt_path.read_bytes()
        receipt_path.unlink()
        missing_receipt = json.loads(self.run_cli(ANATOMY).stdout)
        self.assertEqual("would_change", missing_receipt["decision"])
        self.assertEqual([receipt_relative], missing_receipt["changed_outputs"])
        self.assertFalse(receipt_path.exists(), "dry-run 不得重建缺失 receipt")
        receipt_path.write_bytes(receipt_before)
        mismatched = load_json(receipt_path)
        mismatched["source_digest"] = "0" * 64
        write_json(receipt_path, mismatched)
        mismatched_before = receipt_path.read_bytes()
        mismatched_receipt = json.loads(self.run_cli(ANATOMY).stdout)
        self.assertEqual("would_change", mismatched_receipt["decision"])
        self.assertEqual([receipt_relative], mismatched_receipt["changed_outputs"])
        self.assertEqual(mismatched_before, receipt_path.read_bytes(), "dry-run 不得修复失配 receipt")

    def test_reconcile_cannot_erase_open_blocking_drift_by_omission(self) -> None:
        self.scan()
        evidence = self.evidence()
        evidence["drift_items"] = [{
            "id": "DRIFT-BLOCKING-API",
            "state": "open",
            "blocking": True,
            "summary": "接口行为与蓝图不一致",
        }]
        self.reconcile(evidence)

        omitted = self.evidence()
        path = self.root / "omitted-drift-evidence.json"
        write_json(path, omitted)
        failed = self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        self.assertIn("禁止通过省略", failed.stderr)
        drift = load_json(self.root / VERIFIED / "06_drift-register.yaml")
        self.assertEqual("open", drift["items"][0]["state"])
        self.assertTrue(drift["items"][0]["blocking"])

    def test_sidecar_bundle_rollback_preserves_original_bytes_and_mtime(self) -> None:
        first = self.root / VERIFIED / "00_verification-snapshot.yaml"
        second = self.root / VERIFIED / "01_code-anatomy.yaml"
        write_json(first, {"old": "snapshot"})
        write_json(second, {"old": "anatomy"})
        before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in (first, second)
        }
        documents = {
            "00_verification-snapshot.yaml": {"new": "snapshot"},
            "01_code-anatomy.yaml": {"new": "anatomy"},
        }
        real_replace = implementation_scanner.os.replace
        stage_replacements = 0

        def fail_second_stage(source: str | Path, destination: str | Path) -> None:
            nonlocal stage_replacements
            if str(source).endswith(".stage"):
                stage_replacements += 1
                if stage_replacements == 2:
                    raise OSError("injected second-stage failure")
            real_replace(source, destination)

        with patch.object(implementation_scanner.os, "replace", side_effect=fail_second_stage):
            with self.assertRaises(OSError):
                implementation_scanner.atomic_write_set(self.root, documents, True)
        for path, (payload, mtime) in before.items():
            self.assertEqual(payload, path.read_bytes())
            self.assertEqual(mtime, path.stat().st_mtime_ns)

    def test_verified_sources_compile_self_contained_chinese_anatomy_idempotently(self) -> None:
        self.scan()
        first_reconcile = self.reconcile()
        self.assertEqual("changed", first_reconcile["decision"])
        snapshot = load_json(self.root / VERIFIED / "00_verification-snapshot.yaml")
        self.assertEqual("verified", snapshot["evidence_state"])
        self.assertEqual("first-implementation", snapshot["trigger"])
        self.assertEqual(["MODULE-ORDER-LIST"], snapshot["verified_module_ids"])
        self.assertEqual(["MODULE-ORDER-LIST"], [item["id"] for item in snapshot["module_results"]])
        self.assertEqual("verified", snapshot["module_results"][0]["outcome"])
        self.assertEqual(
            {"code", "frontend-contract", "test", "runtime"},
            set(snapshot["module_results"][0]["evidence"]),
        )
        self.assertTrue(all(snapshot["module_results"][0]["evidence"].values()))
        lifecycle = create_lifecycle(self.blueprint_sha, ["MODULE-ORDER-LIST"])
        lifecycle["tracks"]["implementation"]["state"] = "frontend-code-complete"
        lifecycle["implementation_authorization"] = {
            "state": "authorized",
            "task_id": "TASK-POSTDEV-1",
            "scope_module_ids": ["MODULE-ORDER-LIST"],
            "expires_at": "2026-07-16T12:00:00+08:00",
        }
        reconciled_lifecycle = lifecycle_reconcile(
            lifecycle,
            snapshot,
            "TEST-REVIEWER",
            "2026-07-15T12:00:00+08:00",
        )
        self.assertEqual("verified", reconciled_lifecycle["verification_reconciliation"]["state"])
        self.assertEqual("base..head", reconciled_lifecycle["verification_reconciliation"]["review_range"])
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        self.assertEqual("verified", code["modules"][0]["evidence_state"])

        write_json(
            self.root / "outputs/frontend/10_planned/05_engineering-decisions.yaml",
            {
                "schema_version": 3,
                "document_type": "engineering-decision-log",
                "blueprint_sha256": self.blueprint_sha,
                "decisions": [{
                    "id": "PLAY-FE-ARCH-001",
                    "status": "proposed",
                    "decision": "【智能助手发挥 PLAY-FE-ARCH-001】采用非生产原型。",
                    "reason": "业务规则尚未闭环，先提供可验证框架。",
                    "scope_ids": ["REQ-ORDER-LIST"],
                }],
            },
        )

        receipt_relative = VERIFIED / "lane-receipts/anatomy/TASK-POSTDEV-1.yaml"
        receipt_argument = receipt_relative.as_posix()
        first = self.run_cli(ANATOMY, "--apply")
        first_report = json.loads(first.stdout)
        self.assertEqual("changed", first_report["decision"])
        self.assertEqual(receipt_argument, first_report["receipt_path"])
        target = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        receipt_path = self.root / receipt_relative
        receipt = load_json(receipt_path)
        self.assertEqual(3, receipt["schema_version"])
        self.assertEqual("frontend-anatomy-sync-receipt", receipt["document_type"])
        self.assertEqual(self.blueprint_sha, receipt["blueprint_sha256"])
        self.assertEqual("anatomy", receipt["lane"])
        self.assertEqual("current", receipt["state"])
        self.assertEqual("changed", receipt["decision"])
        self.assertEqual("TASK-POSTDEV-1", receipt["task_id"])
        self.assertEqual("base..head", receipt["review_range"])
        self.assertEqual(["MODULE-ORDER-LIST"], receipt["affected_stable_ids"])
        self.assertIn(".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md", receipt["changed_outputs"])
        self.assertIn(receipt_argument, receipt["changed_outputs"])
        self.assertTrue(receipt["validations"])
        self.assertTrue(receipt["evidence"])
        self.assertEqual([], receipt["blockers"])
        receipt_validation = subprocess.run(
            [
                sys.executable,
                str(VALIDATE_V3),
                "--document-type",
                "frontend-anatomy-sync-receipt",
                "--document",
                str(receipt_path),
            ],
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(0, receipt_validation.returncode, receipt_validation.stderr or receipt_validation.stdout)
        original = target.read_bytes()
        original_mtime = target.stat().st_mtime_ns
        receipt_original = receipt_path.read_bytes()
        receipt_mtime = receipt_path.stat().st_mtime_ns
        text = original.decode("utf-8")
        self.assertIn("# 前端产品操作与代码解剖手册", text)
        self.assertIn("src/App.tsx", text)
        self.assertIn("`App`", text)
        self.assertIn("GET /api/orders", text)
        self.assertIn("## 14. 智能助手发挥清单", text)
        self.assertIn("PLAY-FE-ARCH-001", text)
        self.assertIn("已提议", text)
        self.assertIn("不把这些内容冒充为业务产品事实", text)
        self.assertNotIn("useOrders", text, "未核验的静态发现不能进入当前实现章节")
        self.assertNotIn("代码规范", text)
        self.assertNotIn("目录规范", text)
        self.assertNotIn("frontend-hard-spec", text)

        write_json(
            self.root / "outputs/frontend/10_planned/00_lifecycle.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-lifecycle",
                "tracks": {
                    "anatomy": {
                        "state": "current",
                        "receipt_sha256": "f" * 64,
                    }
                },
            },
        )
        lifecycle_only = self.run_cli(
            ANATOMY,
            "--check",
            "--receipt-output", receipt_argument,
        )
        self.assertEqual("already_current", json.loads(lifecycle_only.stdout)["decision"])

        generated = self.root / "outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md"
        generated.parent.mkdir(parents=True)
        generated.write_text("D:\\private\\generated-only.md\n", encoding="utf-8")
        second = self.run_cli(ANATOMY, "--apply", "--receipt-output", receipt_argument)
        self.assertEqual("already_current", json.loads(second.stdout)["decision"])
        self.assertEqual(original, target.read_bytes())
        self.assertEqual(original_mtime, target.stat().st_mtime_ns)
        self.assertEqual(receipt_original, receipt_path.read_bytes())
        self.assertEqual(receipt_mtime, receipt_path.stat().st_mtime_ns)

        snapshot_mtime = (self.root / VERIFIED / "00_verification-snapshot.yaml").stat().st_mtime_ns
        second_reconcile = self.reconcile()
        self.assertEqual("already_current", second_reconcile["decision"])
        self.assertEqual(snapshot_mtime, (self.root / VERIFIED / "00_verification-snapshot.yaml").stat().st_mtime_ns)
        checked = self.run_cli(ANATOMY, "--check", "--receipt-output", receipt_argument)
        self.assertEqual("already_current", json.loads(checked.stdout)["decision"])

    def test_closeout_recomputes_persisted_lane_artifacts_and_blocks_tampering(self) -> None:
        self.scan()
        self.reconcile()
        self.run_cli(ANATOMY, "--apply")
        self.run_cli(
            BACKEND_HANDOFF,
            "--task-id", "TASK-POSTDEV-1",
            "--review-range", "base..head",
            "--no-relevant-impact",
            "--blueprint-sha256", self.blueprint_sha,
            "--confirm",
        )

        snapshot = load_json(self.root / VERIFIED / "00_verification-snapshot.yaml")
        lifecycle = create_lifecycle(self.blueprint_sha, ["MODULE-ORDER-LIST"])
        lifecycle["tracks"]["implementation"]["state"] = "frontend-code-complete"
        lifecycle["implementation_authorization"] = {
            "state": "authorized",
            "task_id": "TASK-POSTDEV-1",
            "scope_module_ids": ["MODULE-ORDER-LIST"],
            "expires_at": "2026-07-16T12:00:00+08:00",
        }
        lifecycle["gates"]["P3"] = {
            "state": "passed",
            "evidence_refs": ["base..head", "test:loads-order-list"],
            "blockers": [],
        }
        status = lifecycle_reconcile(
            lifecycle,
            snapshot,
            "TEST-REVIEWER",
            "2026-07-15T12:00:00+08:00",
        )
        anatomy_path = self.root / VERIFIED / "lane-receipts/anatomy/TASK-POSTDEV-1.yaml"
        backend_path = (
            self.root
            / "outputs/handoffs/frontend-to-backend/sync-receipts/TASK-POSTDEV-1.yaml"
        )
        anatomy_receipt = load_json(anatomy_path)
        backend_receipt = load_json(backend_path)

        result = closeout(
            status, "TASK-POSTDEV-1", "base..head", anatomy_receipt, backend_receipt,
            self.root, anatomy_path, backend_path,
        )
        self.assertEqual("changed", result["component_receipt"]["decision"])
        self.assertEqual("no_relevant_impact", result["domain_receipt"]["handoff_lane"]["decision"])
        for gate in ("P4", "P5", "P6", "P7"):
            self.assertEqual("passed", result["lifecycle"]["gates"][gate]["state"])

        anatomy_artifact = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        original = anatomy_artifact.read_bytes()
        anatomy_artifact.write_bytes(original + b"\nforged\n")
        tampered = closeout(
            status, "TASK-POSTDEV-1", "base..head", anatomy_receipt, backend_receipt,
            self.root, anatomy_path, backend_path,
        )
        self.assertEqual("blocked", tampered["component_receipt"]["decision"])
        for gate in ("P4", "P5", "P7"):
            self.assertEqual("blocked", tampered["lifecycle"]["gates"][gate]["state"])

        anatomy_artifact.write_bytes(original)
        anatomy_artifact.unlink()
        missing = closeout(
            status, "TASK-POSTDEV-1", "base..head", anatomy_receipt, backend_receipt,
            self.root, anatomy_path, backend_path,
        )
        self.assertEqual("blocked", missing["component_receipt"]["decision"])
        for gate in ("P4", "P5", "P7"):
            self.assertEqual("blocked", missing["lifecycle"]["gates"][gate]["state"])

    def test_hash_drift_and_direct_edit_preserve_previous_anatomy(self) -> None:
        self.scan()
        self.reconcile()
        self.run_cli(ANATOMY, "--apply")
        target = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        previous = target.read_bytes()
        original_source = (self.root / "src/App.tsx").read_bytes()
        (self.root / "src/App.tsx").write_text("export function App() { return null }\n", encoding="utf-8")
        self.run_cli(ANATOMY, "--apply", ok=False)
        self.assertEqual(previous, target.read_bytes())

        (self.root / "src/App.tsx").write_bytes(original_source)
        target.write_bytes(previous.replace(b"## 13.", b"## X3.", 1))
        edited = target.read_bytes()
        self.run_cli(ANATOMY, "--apply", ok=False)
        self.assertEqual(edited, target.read_bytes())

    def test_anatomy_and_lane_receipt_replace_in_one_rollback_boundary(self) -> None:
        self.scan()
        self.reconcile()
        self.run_cli(ANATOMY, "--apply")
        target = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        receipt = self.root / VERIFIED / "lane-receipts/anatomy/TASK-POSTDEV-1.yaml"
        old_target = target.read_bytes()
        old_receipt = receipt.read_bytes()

        text = anatomy_compiler.build_candidate(self.root).decode("utf-8")
        header, body = text.split(anatomy_compiler.BODY_MARKER, 1)
        body = body.replace("接手快照", "接手快照（回滚测试）", 1)
        header_lines = [
            (
                f"{anatomy_compiler.BODY_PREFIX}"
                f"{hashlib.sha256(body.encode('utf-8')).hexdigest()} -->"
                if line.startswith(anatomy_compiler.BODY_PREFIX)
                else line
            )
            for line in header.splitlines()
        ]
        changed_target = ("\n".join(header_lines) + "\n" + anatomy_compiler.BODY_MARKER + body).encode("utf-8")
        changed_receipt_value = load_json(receipt)
        changed_receipt_value["evidence"] = [*changed_receipt_value["evidence"], "rollback:test"]
        changed_receipt = anatomy_compiler.canonical_bytes(changed_receipt_value)
        real_replace = anatomy_compiler.os.replace
        failed = False

        def fail_receipt_install(source: str | Path, destination: str | Path) -> None:
            nonlocal failed
            if not failed and Path(destination) == receipt and Path(source).name.endswith(".stage"):
                failed = True
                raise OSError("injected receipt replace failure")
            real_replace(source, destination)

        with patch.object(anatomy_compiler.os, "replace", side_effect=fail_receipt_install):
            with self.assertRaises(OSError):
                anatomy_compiler.atomic_replace_bundle(
                    {target: changed_target, receipt: changed_receipt},
                    anatomy_target=target,
                    receipt_target=receipt,
                )
        self.assertTrue(failed)
        self.assertEqual(old_target, target.read_bytes())
        self.assertEqual(old_receipt, receipt.read_bytes())

    def test_anatomy_atomic_bundle_rejects_directory_target_without_mutation(self) -> None:
        target = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        target.mkdir(parents=True)
        sentinel = target / "user-owned.txt"
        sentinel.write_text("keep\n", encoding="utf-8")

        with self.assertRaisesRegex(anatomy_compiler.AnatomyV3Error, "普通文件或不存在"):
            anatomy_compiler.atomic_replace_bundle(
                {target: b"invalid candidate must not be staged"},
                anatomy_target=target,
            )

        self.assertTrue(target.is_dir())
        self.assertEqual("keep\n", sentinel.read_text(encoding="utf-8"))
        self.assertEqual([], list(target.parent.glob(".FRONTEND-ANATOMY.md.*")))

    def test_followup_scan_preserves_stable_id_and_records_moved_coordinate(self) -> None:
        self.scan()
        self.reconcile()
        self.run_cli(ANATOMY, "--apply")
        target = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        previous_manual = target.read_bytes()
        before_code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        before_app = next(item for item in before_code["coordinates"] if item["symbol"] == "App")

        destination = self.root / "src/features/OrderPage.tsx"
        destination.parent.mkdir(parents=True)
        (self.root / "src/App.tsx").replace(destination)
        self.run_cli(
            SCAN,
            "--task-id", "TASK-POSTDEV-2",
            "--review-range", "head..next",
            "--repository-revision", "revision-2",
            "--trigger", "maintenance",
            "--confirm",
        )
        after_code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        after_app = next(item for item in after_code["coordinates"] if item["symbol"] == "App")
        self.assertEqual(before_app["id"], after_app["id"])
        self.assertEqual("src/features/OrderPage.tsx", after_app["file_path"])
        self.assertEqual("discovered", after_app["evidence_state"])
        self.assertIn("src/App.tsx", after_app["moved_from"])
        drift = load_json(self.root / VERIFIED / "06_drift-register.yaml")["items"]
        self.assertTrue(any(item["kind"] == "coordinate-moved" for item in drift))
        self.run_cli(ANATOMY, "--apply", ok=False)
        self.assertEqual(previous_manual, target.read_bytes())

    # --- P2-3 (PM-MNT-01): explicit retirement of missing records -----------

    def _verify_with_use_orders(self) -> dict:
        """Scan + reconcile with the useOrders coordinate verified, then delete it."""
        self.scan()
        evidence = self.evidence()
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        hook = next(item for item in code["coordinates"] if item["symbol"] == "useOrders")
        evidence["categories"]["code"].append({
            "id": hook["id"], "file_path": hook["file_path"], "file_sha256": hook["file_sha256"],
            "evidence_refs": ["review:useOrders"],
        })
        self.reconcile(evidence)
        (self.root / "src/App.tsx").write_text(
            "export interface Order { id: string; status: string }\n"
            "export function App() { fetch('/api/orders'); return <main><h1>订单列表</h1></main> }\n"
            "export const routes = [{ path: '/orders' }]\n",
            encoding="utf-8", newline="\n",
        )
        return hook

    def _maintenance_scan(self, revision: str) -> None:
        self.run_cli(
            SCAN, "--task-id", "TASK-POSTDEV-2", "--review-range", "head..next",
            "--repository-revision", revision, "--trigger", "maintenance", "--confirm",
        )

    def _missing_drift(self, identity: str) -> dict:
        drift = load_json(self.root / VERIFIED / "06_drift-register.yaml")["items"]
        return next(item for item in drift if item["id"] == implementation_scanner.stable_id("DRIFT", identity, "missing"))

    def _retirement(self, hook: dict, **overrides) -> dict:
        entry = {
            "id": hook["id"], "kind": "missing_retired",
            "reason": "useOrders 已内联进 App，删除是有意为之", "actor": "FRONTEND-OWNER",
            "last_anchor": {
                "category": "code", "file_path": hook["file_path"], "symbol": hook["symbol"],
                "last_verified_file_sha256": hook["file_sha256"],
            },
        }
        entry.update(overrides)
        return entry

    def _evidence_for_current_scan(self, *retirements: dict) -> dict:
        evidence = self.evidence()
        evidence.update({"task_id": "TASK-POSTDEV-2", "review_range": "head..next", "repository_revision": "revision-3"})
        evidence["drift_items"] = []
        if retirements:
            evidence["retirements"] = list(retirements)
        return evidence

    def test_scan_keeps_missing_blocking_until_retired(self) -> None:
        hook = self._verify_with_use_orders()
        self._maintenance_scan("revision-2")
        self.assertTrue(self._missing_drift(hook["id"])["blocking"])
        self._maintenance_scan("revision-3")
        self.assertTrue(self._missing_drift(hook["id"])["blocking"])

    def test_missing_record_not_live_file_binding(self) -> None:
        hook = self._verify_with_use_orders()
        self._maintenance_scan("revision-2")
        self._maintenance_scan("revision-3")
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        missing = next(item for item in code["coordinates"] if item["id"] == hook["id"])
        self.assertEqual("missing", missing["evidence_state"])
        self.assertNotIn("file_sha256", missing)
        self.assertNotIn("line_snapshot", missing)
        self.assertTrue(missing["was_verified"])
        self.assertEqual(hook["file_sha256"], missing["last_verified_file_sha256"])

    def test_reconcile_retires_missing_with_reason_and_drops_record(self) -> None:
        hook = self._verify_with_use_orders()
        self._maintenance_scan("revision-3")
        path = self.root / "retire-evidence.json"
        write_json(path, self._evidence_for_current_scan(self._retirement(hook)))
        self.run_cli(RECONCILE, "--evidence", str(path), "--confirm")

        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        self.assertNotIn(hook["id"], {item["id"] for item in code["coordinates"]})
        graph = load_json(self.root / VERIFIED / "05_traceability-impact-graph.yaml")
        self.assertNotIn(hook["id"], {item["id"] for item in graph["nodes"]})
        self.assertFalse(any(hook["id"] in (edge["source_id"], edge["target_id"]) for edge in graph["edges"]))
        drift = self._missing_drift(hook["id"])
        self.assertEqual("resolved", drift["state"])
        self.assertEqual(f"retirement:{hook['id']}", drift["resolution_ref"])
        ledger = load_json(self.root / VERIFIED / "06_drift-register.yaml")["retirements"]
        self.assertEqual([hook["id"]], [item["id"] for item in ledger])
        self.assertEqual("2026-07-15T12:00:00+08:00", ledger[0]["retired_at"])

        # The next round no longer carries the retired record, but keeps the ledger.
        self._maintenance_scan("revision-4")
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        self.assertNotIn(hook["id"], {item["id"] for item in code["coordinates"]})
        self.assertEqual([hook["id"]], [
            item["id"] for item in load_json(self.root / VERIFIED / "06_drift-register.yaml")["retirements"]
        ])

    def test_retirement_without_reason_rejected(self) -> None:
        hook = self._verify_with_use_orders()
        self._maintenance_scan("revision-3")
        path = self.root / "retire-evidence.json"
        write_json(path, self._evidence_for_current_scan(self._retirement(hook, reason="TODO")))
        failed = self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        self.assertIn("reason", failed.stderr + failed.stdout)
        self.assertTrue(self._missing_drift(hook["id"])["blocking"])

    def test_retirement_of_non_missing_id_rejected(self) -> None:
        hook = self._verify_with_use_orders()
        self._maintenance_scan("revision-3")
        code = load_json(self.root / VERIFIED / "01_code-anatomy.yaml")
        app = next(item for item in code["coordinates"] if item["symbol"] == "App")
        live = self._retirement(hook, id=app["id"], last_anchor={
            "category": "code", "file_path": app["file_path"], "symbol": "App", "last_verified_file_sha256": None,
        })
        path = self.root / "retire-evidence.json"
        write_json(path, self._evidence_for_current_scan(live))
        failed = self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        self.assertIn("not a current missing record", failed.stderr + failed.stdout)

    # -- P3-6 (PM-OUT-05): snapshot derived values are recomputed, never trusted ------

    def _pomaster(self):
        if str(PACKAGE_ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))
        import pomaster  # noqa: PLC0415

        return pomaster

    def _verified(self) -> Path:
        self.scan()
        self.reconcile()
        return self.root / VERIFIED / "00_verification-snapshot.yaml"

    def _assert_snapshot_drift(self, field: str) -> None:
        pomaster = self._pomaster()
        with self.assertRaises(pomaster.MaintenanceError) as caught:
            pomaster._validate_frontend_fact_documents(self.root, {}, pomaster.FRONTEND_FACTS_PATHS)
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", caught.exception.code)
        self.assertEqual(
            f"outputs/frontend/20_verified/00_verification-snapshot.yaml#{field}", caught.exception.conflict_object,
        )

    def test_snapshot_counts_tampered_999_detected(self) -> None:
        snapshot_path = self._verified()
        snapshot = load_json(snapshot_path)
        snapshot["counts"]["tests"] = 999
        write_json(snapshot_path, snapshot)
        self._assert_snapshot_drift("counts.tests")
        import reconcile_frontend_verification as reconciler  # noqa: PLC0415

        sidecars = implementation_scanner.load_sidecars(self.root)
        self.assertIn(
            ("counts.tests", 1, 999),
            [(field, expected, actual) for field, expected, actual
             in reconciler.snapshot_derivation_mismatches(snapshot, sidecars)],
        )
        import validate_frontend_delivery as validator  # noqa: PLC0415

        documents = {
            f"{VERIFIED.as_posix()}/{name}": load_json(self.root / VERIFIED / name)
            for name in ("00_verification-snapshot.yaml", *implementation_scanner.SIDECAR_NAMES)
        }
        self.assertTrue(any("counts.tests" in item for item in validator._snapshot_derivation_errors(documents)))

    def test_discovered_snapshot_counts_tampered_blocks_reconcile(self) -> None:
        self.scan()
        snapshot_path = self.root / VERIFIED / "00_verification-snapshot.yaml"
        snapshot = load_json(snapshot_path)
        snapshot["counts"]["api"] = 999
        write_json(snapshot_path, snapshot)
        path = self.root / "verification-evidence.json"
        write_json(path, self.evidence())
        result = self.run_cli(RECONCILE, "--evidence", str(path), "--confirm", ok=False)
        self.assertIn("counts.api", result.stdout + result.stderr)

    def test_module_results_tampered_detected(self) -> None:
        snapshot_path = self._verified()
        snapshot = load_json(snapshot_path)
        snapshot["module_results"][0]["evidence"]["test"] = ["command:forged"]
        write_json(snapshot_path, snapshot)
        self._assert_snapshot_drift("module_results")

    def test_regenerated_snapshot_passes(self) -> None:
        self._verified()
        pomaster = self._pomaster()
        pomaster._validate_frontend_fact_documents(self.root, {}, pomaster.FRONTEND_FACTS_PATHS)

    def test_adoption_archives_legacy_manual_and_uses_same_verified_gate(self) -> None:
        legacy = self.root / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("旧版前端说明\n", encoding="utf-8")
        self.scan(trigger="adoption")
        self.reconcile()
        self.run_cli(ANATOMY, "--apply", ok=False)
        self.assertEqual("旧版前端说明\n", legacy.read_text(encoding="utf-8"))
        result = self.run_cli(ANATOMY, "--apply", "--adopt")
        self.assertEqual("changed", json.loads(result.stdout)["decision"])
        archive = self.root / "outputs/frontend/90_archive/v2/FRONTEND-ANATOMY.md"
        self.assertEqual("旧版前端说明\n", archive.read_text(encoding="utf-8"))
        self.assertIn("FRONTEND-ANATOMY-V3", legacy.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
