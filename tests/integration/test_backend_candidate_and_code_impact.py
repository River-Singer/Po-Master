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
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BACKEND = load_module("backend_candidate", "compile_backend_candidate_contract.py")
IMPACT = load_module("repository_impact", "scan_repository_impact.py")


class BackendCandidateContractTests(unittest.TestCase):
    def document(self, status: str = "proposal") -> dict:
        authority = None if status == "proposal" else {
            "accountable_owner": "backend-lead",
            "role": "api-owner",
            "approval_ref": "API-REVIEW-42",
            "approved_at": "2026-07-15T12:00:00+08:00",
        }
        shared = {"status": status, "requested_owner": "backend-lead", "authority": authority}
        capability = {
            "id": "CAPABILITY-ORDER-SAVE",
            **shared,
            "summary": "保存订单并返回权威版本",
            "business_task_ids": ["TASK-ORDER-SAVE"],
            "page_scene_ids": ["SCENE-ORDER-EDIT"],
            "frontend_state_ids": ["STATE-ORDER-SAVING"],
            "acceptance_scene_ids": ["ACCEPTANCE-ORDER-SAVE"],
            "operation_ids": ["API-ORDER-SAVE"],
        }
        operation = {
            "id": "API-ORDER-SAVE",
            **shared,
            "operation": "保存订单",
            "method": "PATCH",
            "path": "/orders/{orderId}",
            "capability_ids": ["CAPABILITY-ORDER-SAVE"],
            "request_schema": {
                "id": "SCHEMA-ORDER-SAVE-REQUEST",
                "fields": [
                    {"id": "FIELD-ORDER-STATUS", "name": "status", "semantic": "订单目标状态", "type": "string", "nullable": False, "enum_ref": "ENUM-ORDER-STATUS"}
                ],
            },
            "response_schema": {
                "id": "SCHEMA-ORDER-SAVE-RESPONSE",
                "fields": [
                    {"id": "FIELD-ORDER-VERSION", "name": "version", "semantic": "并发版本", "type": "integer", "nullable": False}
                ],
            },
            "enums": [{"id": "ENUM-ORDER-STATUS", "semantic": "订单状态", "values": ["draft", "submitted"]}],
            "errors": [{"id": "ERROR-ORDER-CONFLICT", "code": "ORDER_VERSION_CONFLICT", "http_status": 409, "meaning": "订单已被其他人更新", "frontend_recovery": "刷新并保留未提交输入"}],
            "auth": {"policy": "Bearer token"},
            "permission": {"policy": "order:edit"},
            "idempotency": {"strategy": "Idempotency-Key"},
            "concurrency": {"strategy": "optimistic", "version_field": "version", "conflict_error": "ORDER_VERSION_CONFLICT"},
            "transaction": {"boundary": "single order", "partial_success": "not allowed", "rollback": "all changes"},
            "file_transfer": {"applicable": False, "not_applicable_reason": "不传输文件"},
            "async_processing": {"applicable": False, "not_applicable_reason": "同步完成"},
            "examples": {"request": {"status": "submitted"}, "response": {"version": 3}, "error": {"code": "ORDER_VERSION_CONFLICT"}},
            "contract_acceptance_scenes": [{"id": "CONTRACT-ACCEPTANCE-ORDER-SAVE", "given": "版本匹配且有权限", "when": "提交更新", "then": "返回新版本"}],
        }
        if status == "baseline":
            capability.update({"contract_version": "1.0.0", "authoritative_source": "backend/contracts/orders.yaml"})
            operation.update({"contract_version": "1.0.0", "authoritative_source": "backend/contracts/orders.yaml"})
        return {
            "schema_version": 2,
            "document_type": "backend-capability-api-proposal",
            "producer_role": "frontend",
            "blueprint_sha256": "a" * 64,
            "capabilities": [capability],
            "operations": [operation],
        }

    def test_proposal_blocks_ready_and_backend_approval_promotes(self) -> None:
        proposal = BACKEND.compile_contract(self.document())
        self.assertEqual("not-ready", proposal["backend_readiness"]["state"])
        self.assertFalse(proposal["backend_readiness"]["implementation_allowed"])

        approved = BACKEND.compile_contract(self.document("baseline"))
        self.assertEqual("ready", approved["backend_readiness"]["state"])
        self.assertTrue(approved["backend_readiness"]["implementation_allowed"])

    def test_frontend_cannot_self_approve_or_omit_protocol_semantics(self) -> None:
        candidate = self.document("confirmed")
        candidate["operations"][0]["authority"]["role"] = "frontend-owner"
        with self.assertRaisesRegex(BACKEND.ContractError, "backend-owner"):
            BACKEND.compile_contract(candidate)

        candidate = self.document()
        del candidate["operations"][0]["concurrency"]
        with self.assertRaisesRegex(BACKEND.ContractError, "concurrency"):
            BACKEND.compile_contract(candidate)


class RepositoryImpactTests(unittest.TestCase):
    def test_symbol_verification_mapping_and_bidirectional_query(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src/api.ts"
            source.parent.mkdir()
            source.write_text("export async function fetchOrder(id: string) { return id; }\n", encoding="utf-8")
            (root / "src/OrderView.tsx").write_text(
                "import { fetchOrder } from './api';\nexport function OrderView() { fetchOrder('1'); return <div />; }\n<Route path=\"/orders\" />\n",
                encoding="utf-8",
            )
            (root / "src/order.test.ts").write_text("test('shows order', () => {});\n", encoding="utf-8")

            sha256 = IMPACT.file_hash(source)
            verification = {"verifications": [{"file_path": "src/api.ts", "symbol": "fetchOrder", "file_sha256": sha256, "evidence_ids": ["TEST-API-ORDER"]}]}
            mapping = {"edges": [{
                "source_id": "RULE-ORDER-VISIBLE",
                "relation": "invokes",
                "target_coordinate": {"file_path": "src/api.ts", "symbol": "fetchOrder"},
                "evidence_state": "direct-verified",
                "evidence": {"file_sha256": sha256},
            }]}
            graph = IMPACT.build_graph(root, mapping=mapping, verification=verification)
            by_coordinate = {(item.get("repository_coordinate") or {}).get("file_path", "") + "::" + str((item.get("repository_coordinate") or {}).get("symbol")): item for item in graph["nodes"]}
            api = by_coordinate["src/api.ts::fetchOrder"]
            self.assertEqual("API operation", api["kind"])
            self.assertEqual("verified", api["coordinate_state"])
            self.assertEqual(sha256, api["verification_snapshot"]["file_sha256"])
            self.assertEqual(1, api["verification_snapshot"]["line_start"])
            self.assertTrue(any(item["kind"] == "route" for item in graph["nodes"]))
            self.assertTrue(any(item["kind"] == "test" for item in graph["nodes"]))
            self.assertTrue(any(item["relation"] == "imports" and item["evidence_state"] == "transitive-candidate" for item in graph["edges"]))

            downward = IMPACT.impact_query(graph, "RULE-ORDER-VISIBLE")
            self.assertIn(api["id"], {item["id"] for item in downward["downstream"]})
            upward = IMPACT.impact_query(graph, api["id"])
            self.assertIn("RULE-ORDER-VISIBLE", {item["id"] for item in upward["upstream"]})

    def test_bad_hash_cannot_verify_or_write(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "view.tsx"
            path.write_text("export function OrderView() { return <div />; }\n", encoding="utf-8")
            verification = {"verifications": [{"file_path": "view.tsx", "symbol": "OrderView", "file_sha256": "0" * 64, "evidence_ids": ["TEST-ORDER-VIEW"]}]}
            with self.assertRaisesRegex(IMPACT.ImpactError, "hash"):
                IMPACT.build_graph(root, verification=verification)
            self.assertFalse((root / "outputs").exists())

    def test_default_reconciles_standard_graph_and_preserves_id_after_move(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src/new/api.ts"
            source.parent.mkdir(parents=True)
            source.write_text("export async function fetchOrder(id: string) { return id; }\n", encoding="utf-8")
            target = root / "outputs/frontend/10_working/06_traceability-impact-graph.yaml"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({
                "schema_version": 2,
                "document_type": "traceability-impact-graph",
                "blueprint_sha256": "a" * 64,
                "nodes": [
                    {"id": "RULE-ORDER-VISIBLE", "kind": "rule", "coordinate_state": "planned", "repository_coordinate": None},
                    {"id": "CODE-ORDER-FETCH", "kind": "API operation", "coordinate_state": "verified", "repository_coordinate": {"file_path": "src/old/api.ts", "symbol": "fetchOrder"}},
                ],
                "edges": [{"id": "EDGE-RULE-FETCH", "source_id": "RULE-ORDER-VISIBLE", "relation": "invokes", "target_id": "CODE-ORDER-FETCH", "evidence_state": "transitive-candidate"}],
            }), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "scan_repository_impact.py"), "--project-root", str(root), "--confirm"],
                text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            graph = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual("traceability-impact-graph", graph["document_type"])
            code = next(item for item in graph["nodes"] if item["id"] == "CODE-ORDER-FETCH")
            self.assertEqual("src/new/api.ts", code["repository_coordinate"]["file_path"])
            self.assertIn("src/old/api.ts", code["moved_from"])
            self.assertIn(
                "RULE-ORDER-VISIBLE",
                {item["id"] for item in IMPACT.impact_query(graph, "CODE-ORDER-FETCH")["upstream"]},
            )

    def test_scanner_rejects_absolute_and_outside_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for bad in (str(root / "escape.yaml"), "../escape.yaml", "outputs/bp/escape.yaml"):
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS / "scan_repository_impact.py"), "--project-root", str(root), "--output", bad, "--confirm"],
                    text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                )
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertFalse((root.parent / "escape.yaml").exists())


if __name__ == "__main__":
    unittest.main()
