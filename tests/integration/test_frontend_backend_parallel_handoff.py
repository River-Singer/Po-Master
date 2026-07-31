from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
SCRIPT = SCRIPTS / "compile_frontend_backend_handoff.py"
VALIDATOR = SCRIPTS / "validate_frontend_delivery.py"
SHA = "a" * 64
FILE_SHA = "b" * 64

sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("frontend_backend_handoff_v3", SCRIPT)
assert SPEC and SPEC.loader
HANDOFF = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HANDOFF)
from manage_frontend_lifecycle import _verify_persisted_backend  # noqa: E402
from delivery_truth_contract import pretty_bytes as truth_pretty_bytes, reconcile_matrix  # noqa: E402


class FrontendBackendParallelHandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self._write_truth_gate()
        self.source = self.root / "outputs/handoffs/frontend-to-backend/source"
        self.source.mkdir(parents=True)
        self.feature = self.planned_feature()
        self.write_sources(self.feature)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def canonical(value: object) -> bytes:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def planned_feature(self) -> dict:
        return {
            "schema_version": 3,
            "document_type": "frontend-backend-feature-source",
            "blueprint_sha256": SHA,
            "feature_id": "FEATURE-ORDER-EDIT",
            "capability": {
                "id": "CAPABILITY-ORDER-EDIT",
                "summary": "保存订单修改并返回最新版本",
                "requested_owner": "订单 Backend/API owner",
                "business_task_ids": ["TASK-ORDER-EDIT"],
                "page_scene_ids": ["SCENE-ORDER-SAVE"],
                "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
            },
            "authority_state": "proposal",
            "implementation_state": "planned",
            "transport": {
                "operations": [{
                    "id": "OPERATION-ORDER-UPDATE",
                    "summary": "按版本保存订单",
                    "method": "PATCH",
                    "path": "/orders/{orderId}",
                    "request_fields": [
                        {"id": "FIELD-ORDER-ID", "name": "orderId", "semantic": "订单标识", "type": "string", "nullable": False},
                        {"id": "FIELD-ORDER-VERSION", "name": "version", "semantic": "并发版本", "type": "integer", "nullable": False},
                    ],
                    "response_fields": [
                        {"id": "FIELD-ORDER-STATE", "name": "state", "semantic": "保存后的订单状态", "type": "string", "nullable": False, "enum_ref": "ENUM-ORDER-STATE"},
                    ],
                    "enums": [{"id": "ENUM-ORDER-STATE", "name": "订单状态", "values": ["draft", "submitted"]}],
                    "errors": [{
                        "id": "ERROR-ORDER-CONFLICT", "code": "ORDER_VERSION_CONFLICT", "http_status": 409,
                        "meaning": "订单已被其他人修改", "frontend_recovery": "保留用户输入并提供重新加载与合并入口",
                    }],
                    "auth": {"policy": "需要有效企业会话"},
                    "permission": {"policy": "需要订单编辑权限"},
                    "idempotency": {"strategy": "同一订单版本与 payload 可安全重放"},
                    "concurrency": {"strategy": "使用 version 乐观锁并返回 409"},
                }]
            },
            "frontend_usage": [{
                "id": "USAGE-ORDER-UPDATE", "operation_id": "OPERATION-ORDER-UPDATE",
                "state": "planned", "planned_ref": "PLAN-SLICE-ORDER-SAVE",
            }],
            "backend_authority_ref": None,
            "integration_evidence": [],
            "drift": [],
            "responsibility_bindings": [{
                "id": "BINDING-ORDER-UPDATE",
                "responsibility_id": self.responsibility_id,
                "action_id": "ACTION-ORDER-SAVE",
                "capability_id": "CAPABILITY-ORDER-EDIT",
                "operation_ids": ["OPERATION-ORDER-UPDATE"],
            }],
        }

    def _write_truth_gate(self) -> None:
        base = self.root / "outputs/frontend"
        self.write(base / "00_input/blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": SHA},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-SAVE", "name": "保存订单"}],
                "acceptances": [{
                    "id": "ACCEPT-ORDER-SAVE", "given": "订单可编辑",
                    "when": "用户保存", "then": "订单持久化成功",
                }],
            },
        })
        self.write(base / "10_planned/02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": SHA,
            "tasks": [{
                "id": "TASK-ORDER-EDIT", "module_ids": ["MODULE-ORDER"],
                "page_id": "PAGE-ORDER-EDIT", "action_ids": ["ACTION-ORDER-SAVE"],
                "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
            }],
            "pages": [{"id": "PAGE-ORDER-EDIT"}],
            "scenes": [{
                "id": "SCENE-ORDER-SAVE", "task_id": "TASK-ORDER-EDIT",
                "page_id": "PAGE-ORDER-EDIT", "acceptance_id": "ACCEPT-ORDER-SAVE",
                "given": "订单可编辑", "when": "用户保存", "then": "订单持久化成功",
            }],
        })
        self.write(base / "10_planned/08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": SHA,
            "page_contracts": [{
                "id": "PAGE-ORDER-EDIT",
                "action_surfaces": [{"action_id": "ACTION-ORDER-SAVE"}],
            }],
        })
        matrix = reconcile_matrix(self.root)
        self.responsibility_id = matrix["rows"][0]["id"]
        matrix["rows"][0]["disposition"] = {
            "kind": "backend-api",
            "accountable_owner": "订单 Backend/API owner",
            "reason": "订单持久化需要权威服务",
            "review_trigger": "scope-or-contract-change",
            "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
            "local_rule_refs": [],
            "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-RESPONSIBILITY"],
        }
        matrix = reconcile_matrix(self.root, matrix)
        target = base / "10_planned/10_action-responsibility-matrix.yaml"
        target.write_bytes(truth_pretty_bytes(matrix))

    def write_sources(self, *features: dict) -> None:
        for old in self.source.glob("*.yaml"):
            old.unlink()
        ordered = sorted(features, key=lambda item: item["feature_id"])
        for feature in ordered:
            self.write(self.source / f"{feature['feature_id']}.yaml", feature)
        source_digest = hashlib.sha256(self.canonical(ordered)).hexdigest()
        self.write(self.source / "index.yaml", {
            "schema_version": 3,
            "document_type": "frontend-backend-handoff-index",
            "blueprint_sha256": SHA,
            "feature_ids": [item["feature_id"] for item in ordered],
            "source_digest": source_digest,
        })

    def cli(self, task_id: str, *extra: str, expect: int = 0) -> tuple[subprocess.CompletedProcess[str], dict]:
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--project-root", str(self.root),
                "--task-id", task_id,
                "--review-range", "base123..head456",
                *extra,
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return result, json.loads(result.stdout)

    def validate_document(self, document_type: str, path: Path) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), "--document-type", document_type, "--document", str(path)],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_proposal_compiles_before_anatomy_and_is_fully_idempotent(self) -> None:
        _, preview = self.cli("task-prepare-order")
        self.assertTrue(preview["dry_run"])
        self.assertEqual("changed", preview["decision"])
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())

        self.cli("task-prepare-order", "--confirm")
        contract_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        markdown_path = self.root / "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
        receipt_path = self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/task-prepare-order.yaml"
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual("proposal", contract["authority_state"])
        self.assertEqual("planned", contract["implementation_state"])
        self.assertFalse(contract["handoff_status"]["integration_ready"])
        self.assertEqual("changed", receipt["decision"])
        self.assertIn("outputs/handoffs/frontend-to-backend/contract.yaml", receipt["changed_outputs"])
        self.assertIn(
            "outputs/handoffs/frontend-to-backend/sync-receipts/task-prepare-order.yaml",
            receipt["changed_outputs"],
        )
        self.assertIn("等待 Backend/API owner 确认", markdown_path.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())
        self.validate_document("frontend-backend-handoff-index", self.source / "index.yaml")
        self.validate_document("frontend-backend-feature-source", self.source / "FEATURE-ORDER-EDIT.yaml")
        self.validate_document("frontend-backend-contract", contract_path)
        self.validate_document("frontend-backend-sync-receipt", receipt_path)

        before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in (contract_path, markdown_path, receipt_path)
        }
        _, rerun = self.cli("task-prepare-order", "--confirm")
        self.assertEqual("already_current", rerun["decision"])
        self.assertEqual([], rerun["changed_outputs"])
        for path, (payload, mtime) in before.items():
            self.assertEqual(payload, path.read_bytes())
            self.assertEqual(mtime, path.stat().st_mtime_ns)

        self.assertEqual([], _verify_persisted_backend(
            self.root.resolve(), receipt_path, receipt,
            "task-prepare-order", "base123..head456", SHA,
        ))
        forged = json.loads(json.dumps(receipt))
        forged["decision"] = "already_current"
        self.write(receipt_path, forged)
        self.assertTrue(_verify_persisted_backend(
            self.root.resolve(), receipt_path, forged,
            "task-prepare-order", "base123..head456", SHA,
        ))

    def test_contract_traces_accepted_api_requirements_from_registry(self) -> None:
        registry_path = self.root / "outputs/frontend/10_planned/api-requirement-registry.yaml"
        self.write(registry_path, {
            "schema_version": 1,
            "document_type": "api-requirement-registry",
            "blueprint_sha256": SHA,
            "requirements": [
                {"id": "API_REQ.ORDER.SAVE", "name_zh": "保存订单", "type": "command", "status": "ACCEPTED",
                 "source": {"page": "PAGE-ORDER-EDIT", "action": "ACTION.ORDER"}},
                {"id": "API_REQ.ORDER.VIEW", "name_zh": "查看订单", "type": "query", "status": "ACCEPTED",
                 "source": {"page": "PAGE-ORDER-EDIT", "action": "ACTION.VIEW"}},
                {"id": "API_REQ.ORDER.EXPORT", "name_zh": "导出订单", "type": "file", "status": "PROPOSED",
                 "source": {"page": "PAGE-ORDER-EDIT", "action": "ACTION.EXPORT"}},
            ],
        })
        self.cli("task-trace-reqs", "--confirm")
        contract = json.loads((self.root / "outputs/handoffs/frontend-to-backend/contract.yaml").read_text(encoding="utf-8"))
        traceability = contract["api_requirement_traceability"]
        self.assertTrue(traceability["registry_present"])
        self.assertEqual(traceability["accepted_requirement_ids"], ["API_REQ.ORDER.SAVE", "API_REQ.ORDER.VIEW"])
        self.assertEqual(traceability["accepted_count"], 2)
        self.assertEqual(traceability["total_count"], 3)
        self.assertEqual(traceability["by_type"], {"command": 1, "query": 1})
        self.assertEqual(traceability["coverage"], "partial")
        self.assertEqual(contract["readiness"]["api_requirement_coverage"], "partial")
        self.validate_document("frontend-backend-contract", self.root / "outputs/handoffs/frontend-to-backend/contract.yaml")
        markdown = (self.root / "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md").read_text(encoding="utf-8")
        self.assertIn("API 需求追溯", markdown)
        self.assertIn("API_REQ.ORDER.SAVE", markdown)

    def test_contract_reports_no_registry_coverage_when_registry_absent(self) -> None:
        # No api-requirement-registry.yaml on disk.
        self.cli("task-no-registry", "--confirm")
        contract = json.loads((self.root / "outputs/handoffs/frontend-to-backend/contract.yaml").read_text(encoding="utf-8"))
        traceability = contract["api_requirement_traceability"]
        self.assertFalse(traceability["registry_present"])
        self.assertEqual(traceability["coverage"], "no-registry")
        self.assertEqual(traceability["accepted_requirement_ids"], [])
        self.assertEqual(contract["readiness"]["api_requirement_coverage"], "no-registry")
        self.validate_document("frontend-backend-contract", self.root / "outputs/handoffs/frontend-to-backend/contract.yaml")

    def test_direct_edited_receipt_is_deterministically_repaired(self) -> None:
        self.cli("task-repair-receipt", "--confirm")
        contract = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        markdown = self.root / "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
        receipt = self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/task-repair-receipt.yaml"
        original_receipt = receipt.read_bytes()
        generated_before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in (contract, markdown)
        }
        edited = json.loads(receipt.read_text(encoding="utf-8"))
        edited["changed_outputs"] = []
        edited["compiled_hashes"]["contract_sha256"] = "0" * 64
        self.write(receipt, edited)

        _, repaired = self.cli("task-repair-receipt", "--confirm")
        self.assertEqual("changed", repaired["decision"])
        self.assertEqual(
            ["outputs/handoffs/frontend-to-backend/sync-receipts/task-repair-receipt.yaml"],
            repaired["changed_outputs"],
        )
        self.assertEqual(original_receipt, receipt.read_bytes())
        for path, (payload, mtime) in generated_before.items():
            self.assertEqual(payload, path.read_bytes())
            self.assertEqual(mtime, path.stat().st_mtime_ns)

        _, current = self.cli("task-repair-receipt", "--confirm")
        self.assertEqual("already_current", current["decision"])
        self.assertEqual([], current["changed_outputs"])

    def test_output_exact_owner_path_cannot_overlap_source(self) -> None:
        index = self.source / "index.yaml"
        before = index.read_bytes()
        _, report = self.cli(
            "task-source-overlap",
            "--contract-output",
            "outputs/handoffs/frontend-to-backend/source/index.yaml",
            expect=1,
        )
        self.assertEqual("blocked", report["decision"])
        self.assertEqual(before, index.read_bytes())
        self.assertFalse((self.root / "outputs/handoffs/frontend-to-backend/contract.yaml").exists())

    def test_output_symlink_to_source_is_rejected_without_touching_source(self) -> None:
        index = self.source / "index.yaml"
        before = index.read_bytes()
        contract = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        try:
            os.symlink(index, contract)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"current platform cannot create a test symlink: {exc}")
        _, report = self.cli("task-linked-output", "--confirm", expect=1)
        self.assertEqual("blocked", report["decision"])
        self.assertEqual(before, index.read_bytes())
        self.assertTrue(contract.is_symlink())

    @unittest.skipUnless(os.name == "nt" and hasattr(Path("."), "is_junction"), "Windows junction test")
    def test_receipt_parent_junction_to_source_is_rejected(self) -> None:
        index = self.source / "index.yaml"
        before = index.read_bytes()
        receipts = self.root / "outputs/handoffs/frontend-to-backend/sync-receipts"
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(receipts), str(self.source)],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            self.skipTest("current Windows policy cannot create a test junction: " + result.stderr)
        try:
            _, report = self.cli("task-junction-output", "--confirm", expect=1)
            self.assertEqual("blocked", report["decision"])
            self.assertEqual(before, index.read_bytes())
            self.assertFalse((self.source / "task-junction-output.yaml").exists())
        finally:
            if receipts.is_junction():
                receipts.rmdir()

    def test_ui_only_no_impact_preserves_contract_and_markdown(self) -> None:
        self.cli("task-prepare-order", "--confirm")
        contract = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        markdown = self.root / "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (contract, markdown)}

        _, report = self.cli("task-ui-copy", "--no-relevant-impact", "--confirm")
        self.assertEqual("no_relevant_impact", report["decision"])
        receipt_path = self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/task-ui-copy.yaml"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual("no_relevant_impact", receipt["decision"])
        self.assertEqual("base123..head456", receipt["review_range"])
        self.assertEqual(
            ["outputs/handoffs/frontend-to-backend/sync-receipts/task-ui-copy.yaml"],
            receipt["changed_outputs"],
        )
        for path, (payload, mtime) in before.items():
            self.assertEqual(payload, path.read_bytes())
            self.assertEqual(mtime, path.stat().st_mtime_ns)
        self.assertEqual([], _verify_persisted_backend(
            self.root.resolve(), receipt_path, receipt,
            "task-ui-copy", "base123..head456", SHA,
        ))

    def test_no_impact_cannot_hide_unsynced_source_change(self) -> None:
        self.cli("task-prepare-order", "--confirm")
        changed = self.planned_feature()
        changed["transport"]["operations"][0]["permission"]["policy"] = "需要订单高级编辑权限"
        self.write_sources(changed)
        _, report = self.cli("task-ui-copy", "--no-relevant-impact", "--confirm", expect=1)
        self.assertEqual("blocked", report["decision"])
        self.assertIn("source digest 已变化", report["blockers"][0]["message"])
        self.assertFalse((
            self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/task-ui-copy.yaml"
        ).exists())

    def test_frontend_cannot_self_promote_backend_authority(self) -> None:
        feature = self.planned_feature()
        feature["authority_state"] = "confirmed"
        feature["backend_authority_ref"] = {
            "role": "frontend",
            "accountable_owner": "前端负责人",
            "approval_ref": "CHAT-1",
            "approved_at": "2026-07-15",
        }
        self.write_sources(feature)
        _, report = self.cli("task-illegal-promotion", expect=1)
        self.assertEqual("blocked", report["decision"])
        self.assertIn("Frontend 不得自批", report["blockers"][0]["message"])
        self.assertFalse((self.root / "outputs/handoffs/frontend-to-backend/contract.yaml").exists())

    def test_backend_baseline_and_verified_usage_remain_orthogonal_and_integration_ready(self) -> None:
        feature = self.planned_feature()
        operation = feature["transport"]["operations"][0]
        operation_digest = HANDOFF.validate_operation(
            json.loads(json.dumps(operation)), "operation"
        )["operation_digest"]
        feature["authority_state"] = "baseline"
        feature["implementation_state"] = "verified"
        feature["backend_authority_ref"] = {
            "role": "api-owner",
            "accountable_owner": "订单 API 负责人",
            "approval_ref": "API-BASELINE-ORDER-V3",
            "approved_at": "2026-07-15",
            "contract_version": "3.0.0",
            "authoritative_source": "contracts/order-api-v3.json",
            "authoritative_sha256": "c" * 64,
        }
        feature["integration_evidence"] = [{
            "id": "EVIDENCE-ORDER-INTEGRATION",
            "kind": "test",
            "reference": "tests/orders/update-order.spec.ts#updates-order",
            "verified_at": "2026-07-15",
            "version_or_sha256": "head456",
        }]
        feature["frontend_usage"] = [{
            "id": "USAGE-ORDER-UPDATE",
            "operation_id": "OPERATION-ORDER-UPDATE",
            "state": "verified",
            "file_path": "src/orders/update-order.ts",
            "symbol": "updateOrder",
            "file_sha256": FILE_SHA,
            "operation_digest": operation_digest,
            "evidence_refs": ["EVIDENCE-ORDER-INTEGRATION"],
        }]
        self.write_sources(feature)
        self.cli("task-order-integration", "--confirm")
        contract_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        self.assertEqual("baseline", contract["authority_state"])
        self.assertEqual("verified", contract["implementation_state"])
        self.assertTrue(contract["handoff_status"]["integration_ready"])
        self.assertEqual("api-owner", contract["backend_authority_ref"][0]["role"])
        self.validate_document("frontend-backend-feature-source", self.source / "FEATURE-ORDER-EDIT.yaml")
        self.validate_document("frontend-backend-contract", contract_path)

    def test_api_semantic_change_makes_usage_stale_and_blocks_closeout(self) -> None:
        self.cli("task-prepare-order", "--confirm")
        contract_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        old_contract = json.loads(contract_path.read_text(encoding="utf-8"))
        old_digest = old_contract["features"][0]["transport"]["operations"][0]["operation_digest"]

        changed = self.planned_feature()
        operation = changed["transport"]["operations"][0]
        operation["response_fields"].append({
            "id": "FIELD-ORDER-UPDATED-AT", "name": "updatedAt", "semantic": "服务端更新时间",
            "type": "string", "nullable": False,
        })
        changed["implementation_state"] = "discovered"
        changed["frontend_usage"] = [{
            "id": "USAGE-ORDER-UPDATE",
            "operation_id": "OPERATION-ORDER-UPDATE",
            "state": "discovered",
            "file_path": "src/orders/update-order.ts",
            "symbol": "updateOrder",
            "file_sha256": FILE_SHA,
            "operation_digest": old_digest,
            "evidence_refs": [],
        }]
        self.write_sources(changed)
        _, report = self.cli("task-api-change", "--confirm", expect=1)
        self.assertEqual("blocked", report["decision"])
        self.assertTrue(any(item["code"] == "OPERATION-DIGEST-DRIFT" for item in report["blockers"]))
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        self.assertTrue(contract["handoff_status"]["closeout_blocked"])
        receipt = json.loads((
            self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/task-api-change.yaml"
        ).read_text(encoding="utf-8"))
        self.assertEqual("blocked", receipt["decision"])
        self.assertIn("outputs/handoffs/frontend-to-backend/contract.yaml", receipt["changed_outputs"])

    def test_manual_generated_output_conflict_is_not_overwritten(self) -> None:
        self.cli("task-prepare-order", "--confirm")
        markdown = self.root / "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
        markdown.write_text(markdown.read_text(encoding="utf-8") + "人工修改\n", encoding="utf-8")
        before = markdown.read_bytes()
        _, no_impact = self.cli("task-ui-after-manual-edit", "--no-relevant-impact", "--confirm", expect=1)
        self.assertEqual("blocked", no_impact["decision"])
        self.assertIn("不匹配受信 sync receipt", no_impact["blockers"][0]["message"])
        self.assertEqual(before, markdown.read_bytes())
        changed = self.planned_feature()
        changed["capability"]["summary"] = "保存订单并刷新审计信息"
        self.write_sources(changed)
        _, report = self.cli("task-source-change", "--confirm", expect=1)
        self.assertEqual("GENERATED-OUTPUT-CONFLICT", report["blockers"][0]["code"])
        self.assertEqual(before, markdown.read_bytes())

    def test_atomic_group_write_rolls_back_all_targets(self) -> None:
        first = self.root / "outputs/handoffs/frontend-to-backend/atomic-one.yaml"
        second = self.root / "outputs/handoffs/frontend-to-backend/atomic-two.yaml"
        payloads = {
            first: b'{"value": 1}\n',
            second: b'{"value": 2}\n',
        }
        original_replace = HANDOFF.os.replace
        calls = 0

        def fail_second(source: object, target: object) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated replace failure")
            original_replace(source, target)

        with mock.patch.object(HANDOFF.os, "replace", side_effect=fail_second):
            with self.assertRaises(OSError):
                HANDOFF.atomic_replace_many(payloads)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())


if __name__ == "__main__":
    unittest.main()
