from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_product_engineering.py"
SPEC = importlib.util.spec_from_file_location("product_engineering_compiler", SCRIPT)
assert SPEC and SPEC.loader
COMPILER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPILER)
from compile_uiux_functional_spec import compile_spec as compile_uiux_spec  # noqa: E402


class ProductEngineeringCompilerTests(unittest.TestCase):
    def business_only_baseline(self) -> dict:
        semantic_ids = ["ACTOR-OPS", "OBJ-ORDER", "ACTION-REVIEW", "PROCESS-ORDER-REVIEW", "TASK-ORDER-REVIEW"]
        inherited = [
            {
                "id": item_id, "coverage_status": "complete", "evidence_status": "confirmed",
                "applicability": "required", "maturity": "blueprint", "approval_state": "approved",
                "effective_state": "effective",
            }
            for item_id in semantic_ids
        ]
        return {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {
                "id": "BP-ORDER", "version": "1.0.0", "sha256": "c" * 64,
                "source_ref": "outputs/bp/30_publish/bp-blueprint.yaml", "issued_by": "bp-owner",
                "issued_at": "2026-07-15T08:00:00+08:00", "artifact_state": "published",
                "approval_state": "approved",
                "effective_state": "effective",
            },
            "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"},
            "scope_ids": semantic_ids,
            "inherited_statuses": inherited,
            "semantic_model": {
                "actors": [{"id": "ACTOR-OPS", "name": "运营人员"}],
                "objects": [{"id": "OBJ-ORDER", "name": "订单"}],
                "actions": [{"id": "ACTION-REVIEW", "name": "复核订单"}],
                "processes": [{"id": "PROCESS-ORDER-REVIEW", "name": "订单复核"}],
                "tasks": [{
                    "id": "TASK-ORDER-REVIEW", "process_id": "PROCESS-ORDER-REVIEW", "kind": "user",
                    "name": "复核订单", "actor_ids": ["ACTOR-OPS"], "object_ids": ["OBJ-ORDER"],
                    "action_ids": ["ACTION-REVIEW"], "purpose": "完成订单复核",
                }],
            },
        }

    def backend_contract(self, *, owner: str = "backend-owner", status: str = "baseline", blueprint_sha256: str = "a" * 64) -> dict:
        approval = {"status": status, "owner": owner, "approved_by": "api-owner", "approved_at": "2026-07-15T10:00:00+08:00", "authoritative_ref": "outputs/backend/API-CONTRACT.md"}
        return {
            "schema_version": 2,
            "document_type": "backend-capability-api-contract",
            "blueprint_sha256": blueprint_sha256,
            "capabilities": [{"id": "CAPABILITY-ORDER-UPDATE", "operation_ids": ["OPERATION-ORDER-UPDATE"], **approval}],
            "operations": [{"id": "OPERATION-ORDER-UPDATE", "capability_ids": ["CAPABILITY-ORDER-UPDATE"], **approval}],
        }

    def baseline(self) -> dict:
        return {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {
                "id": "BP-ORDER",
                "version": "2.0.0",
                "sha256": "a" * 64,
                "source_ref": "outputs/bp/BLUEPRINT.md",
                "issued_by": "product-owner",
                "issued_at": "2026-07-15T08:00:00+08:00", "artifact_state": "published",
                "approval_state": "approved",
                "effective_state": "effective",
            },
            "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"},
            "scope_ids": ["MODULE-ORDERS"],
            "inherited_statuses": [],
            "semantic_model": {
                "modules": [{"id": "MODULE-ORDERS", "name": "订单"}],
                "actors": [{"id": "ACTOR-OPS", "name": "运营人员"}],
                "goals": [{"id": "GOAL-MANAGE-ORDER", "name": "管理订单"}],
                "triggers": [{"id": "TRIGGER-ORDER-OPEN", "name": "进入订单工作台"}],
                "contexts": [{"id": "CONTEXT-ORDER-DESK", "name": "订单工作台"}],
                "objects": [{"id": "OBJ-ORDER", "name": "订单", "identifiers": ["orderId"]}],
                "actions": [{"id": "ACTION-ORDER-UPDATE", "name": "更新订单"}],
                "preconditions": [{"id": "PRECONDITION-ORDER-EXISTS", "name": "订单存在"}],
                "rules": [{"id": "RULE-ORDER-EDITABLE", "name": "只有可编辑订单才能更新"}],
                "states": [{"id": "STATE-ORDER-DRAFT", "name": "草稿"}],
                "authorities": [{"id": "AUTHORITY-ORDER-OWNER", "name": "订单负责人"}],
                "side_effects": [{"id": "SIDE-EFFECT-ORDER-AUDIT", "name": "写入审计记录"}],
                "failures": [{"id": "FAILURE-ORDER-CONFLICT", "name": "并发冲突"}],
                "permissions": [{"id": "PERMISSION-ORDER-EDIT", "name": "订单编辑权限"}],
                "audits": [{"id": "AUDIT-ORDER-CHANGE", "name": "订单变更审计"}],
                "volumes": [{"id": "VOLUME-ORDER-LIST", "name": "单页五百条"}],
                "acceptances": [
                    {
                        "id": "AC-ORDER-UPDATE",
                        "given": "运营人员拥有订单编辑权限且订单为草稿",
                        "when": "运营人员提交合法变更",
                        "then": "页面展示更新后的订单并记录审计",
                    }
                ],
                "pages": [
                    {
                        "id": "PAGE-ORDER-DESK",
                        "name": "订单工作台",
                        "purpose": "查看并更新订单",
                        "page_type": "workbench",
                        "route": "/orders",
                        "module_ids": ["MODULE-ORDERS"],
                        "business_state_ids": ["STATE-ORDER-DRAFT"],
                        "information_architecture": ["订单入口", "订单详情"],
                        "work_context": ["运营人员处理草稿订单"],
                        "layout_regions": ["筛选区", "订单表格", "编辑抽屉"],
                        "visual_hierarchy": ["订单状态", "主要操作", "审计记录"],
                        "field_groups": ["基本信息", "审批信息"],
                        "business_states": ["草稿", "已提交"],
                        "request_states": ["idle", "loading", "success", "empty", "error"],
                        "edit_states": ["pristine", "dirty", "validating", "invalid", "submitting"],
                        "mode_states": ["view", "edit", "read-only"],
                        "forms": ["订单编辑表单"],
                        "tables": ["订单列表"],
                        "batch_operations": ["批量分配负责人"],
                        "dangerous_actions": ["撤销订单"],
                        "feedback_recovery": ["版本冲突时保留输入并刷新"],
                        "permissions": ["PERMISSION-ORDER-EDIT"],
                        "responsive_behavior": ["窄屏转为卡片列表"],
                        "keyboard_accessibility": ["Tab 顺序覆盖主流程"],
                        "acceptance": ["提交后展示新版本并记录审计"],
                    }
                ],
                "processes": [
                    {
                        "id": "PROCESS-ORDER-UPDATE",
                        "name": "更新订单",
                        "module_id": "MODULE-ORDERS",
                        "goal_ids": ["GOAL-MANAGE-ORDER"],
                        "trigger_ids": ["TRIGGER-ORDER-OPEN"],
                        "context_ids": ["CONTEXT-ORDER-DESK"],
                        "steps": [
                            {
                                "id": "TASK-ORDER-UPDATE",
                                "kind": "user",
                                "name": "编辑并提交订单",
                                "actor_ids": ["ACTOR-OPS"],
                                "action_ids": ["ACTION-ORDER-UPDATE"],
                                "object_ids": ["OBJ-ORDER"],
                                "reads_object_ids": ["OBJ-ORDER"],
                                "writes_object_ids": ["OBJ-ORDER"],
                                "transforms_object_ids": ["OBJ-ORDER"],
                                "precondition_ids": ["PRECONDITION-ORDER-EXISTS"],
                                "rule_ids": ["RULE-ORDER-EDITABLE"],
                                "permission_ids": ["PERMISSION-ORDER-EDIT"],
                                "failure_ids": ["FAILURE-ORDER-CONFLICT"],
                                "acceptance_ids": ["AC-ORDER-UPDATE"],
                                "backend_capability_ids": ["CAPABILITY-ORDER-UPDATE"],
                                "page_id": "PAGE-ORDER-DESK",
                                "purpose": "安全地更新订单",
                            }
                        ],
                    }
                ],
                "backend_dependencies": [
                    {"id": "CAPABILITY-ORDER-UPDATE", "status": "confirmed"}
                ],
                "exceptions": [],
                "trace_edges": [
                    {
                        "id": "TRACE-PAGE-IMPORTS-PROJECTION",
                        "source_id": "PAGE-ORDER-DESK",
                        "relation": "imports",
                        "target_id": "FDP-OBJ-ORDER",
                        "evidence_state": "unknown",
                    }
                ],
            },
        }

    def uiux_spec(self, blueprint_sha256: str = "a" * 64) -> dict:
        values = {
            field: {"status": "confirmed", "value": [field], "evidence": ["BP:PAGE-ORDER-DESK"]}
            for field in COMPILER.PAGE_FIELDS
        }
        return {
            "schema_version": 2,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": blueprint_sha256,
            "provider_neutral": True,
            "page_contracts": [{"id": "PAGE-ORDER-DESK", "module_ids": ["MODULE-ORDERS"], **values}],
            "acceptance_scenarios": [{"id": "ACCEPT-PAGE-ORDER-DESK", "page_id": "PAGE-ORDER-DESK", "status": "confirmed", "scenarios": ["submit"]}],
            "provider_overlay": {"required": False, "present": False, "provider": None},
        }

    def write_json(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def run_cli(self, project: Path, baseline: Path, *extra: str, expect: int = 0) -> dict:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(project), "--blueprint-baseline", str(baseline), "--allow-legacy-ui-hints", *extra],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout if result.returncode == 0 else result.stderr)

    def test_dry_run_confirm_determinism_and_complete_semantics(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            baseline_path = project / "baseline.yaml"
            backend_path = project / "backend-contract.yaml"
            uiux_path = project / "uiux-spec.yaml"
            self.write_json(baseline_path, self.baseline())
            self.write_json(backend_path, self.backend_contract())
            self.write_json(uiux_path, self.uiux_spec())

            preview = self.run_cli(project, baseline_path, "--backend-contract", str(backend_path), "--uiux-spec", str(uiux_path))
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / "outputs").exists())
            written = self.run_cli(project, baseline_path, "--backend-contract", str(backend_path), "--uiux-spec", str(uiux_path), "--confirm")
            self.assertFalse(written["dry_run"])

            working = project / "outputs/frontend/10_working"
            expected = {
                "01_frontend-domain-projection.yaml",
                "02_process-task-interface-model.yaml",
                "06_traceability-impact-graph.yaml",
                "07_frontend-readiness-audit.yaml",
            }
            self.assertEqual(expected, {path.name for path in working.iterdir() if path.is_file()})
            projection = json.loads((working / "01_frontend-domain-projection.yaml").read_text(encoding="utf-8"))
            self.assertEqual(len(COMPILER.SEMANTIC_COLLECTIONS), len(projection["semantic_coverage"]))
            source_semantic = json.loads(baseline_path.read_text(encoding="utf-8"))["semantic_model"]
            expected_present = {
                COMPILER.SEMANTIC_COLLECTIONS[name]
                for name, values in source_semantic.items()
                if name in COMPILER.SEMANTIC_COLLECTIONS and values
            }
            actual_present = {
                item["semantic_type"] for item in projection["semantic_coverage"] if item["status"] == "present"
            }
            self.assertEqual(expected_present, actual_present)

            interface = json.loads((working / "02_process-task-interface-model.yaml").read_text(encoding="utf-8"))
            self.assertEqual({"business", "request", "edit", "mode"}, {item["dimension"] for item in interface["states"]})
            self.assertEqual("compiled", interface["scenes"][0]["status"])
            self.assertTrue(interface["transitions"])
            self.assertEqual("proposed", interface["pages"][0]["information_architecture"]["status"])
            self.assertEqual(["订单入口", "订单详情"], interface["pages"][0]["information_architecture"]["value"])
            self.assertEqual("legacy-bp-ui-hint-non-authoritative", interface["pages"][0]["authority"])

            graph = json.loads((working / "06_traceability-impact-graph.yaml").read_text(encoding="utf-8"))
            self.assertEqual(COMPILER.EDGE_RELATIONS, {item["relation"] for item in graph["edges"]})
            self.assertNotIn("direct-verified", {item["evidence_state"] for item in graph["edges"]})
            self.assertTrue(all(item["repository_coordinate"] is None for item in graph["nodes"]))
            self.assertFalse(any("path" in item or "symbol" in item for item in graph["nodes"]))

            readiness = json.loads((working / "07_frontend-readiness-audit.yaml").read_text(encoding="utf-8"))
            gates = readiness["modules"][0]["gates"]
            self.assertEqual({"uiux", "frontend", "backend-dependency", "test"}, {item["role"] for item in gates})
            self.assertTrue(all(item["readiness"] == "fully-ready" for item in gates))
            self.assertTrue(readiness["modules"][0]["implementation_allowed"])

            before = {path.name: path.read_bytes() for path in working.iterdir() if path.is_file()}
            rerun = self.run_cli(project, baseline_path, "--backend-contract", str(backend_path), "--uiux-spec", str(uiux_path), "--confirm")
            self.assertTrue(all(item["status"] == "unchanged" for item in rerun["changes"]))
            self.assertEqual(before, {path.name: path.read_bytes() for path in working.iterdir() if path.is_file()})

    def test_business_only_blueprint_generates_frontend_page_and_uiux_candidates(self) -> None:
        baseline = self.business_only_baseline()
        forbidden_bp_ui_fields = {
            "pages", "routes", "layout_regions", "request_states", "edit_states", "mode_states",
            "keyboard_accessibility", "ui_acceptance",
        }
        self.assertFalse(forbidden_bp_ui_fields.intersection(baseline["semantic_model"]))

        models = COMPILER.compile_models(baseline)
        interface = models["process-task-interface-model"]
        self.assertEqual(1, len(interface["pages"]))
        page = interface["pages"][0]
        self.assertEqual("PAGE-TASK-ORDER-REVIEW", page["id"])
        self.assertEqual("frontend-planned-candidate", page["authority"])
        self.assertIsNone(page["route"])
        self.assertEqual("frontend-unresolved", page["route_authority"])
        self.assertEqual("PAGE-TASK-ORDER-REVIEW", interface["tasks"][0]["page_id"])
        self.assertTrue(all(page[field]["status"] == "proposed" for field in COMPILER.PAGE_FIELDS))
        self.assertNotIn("legacy_ui_hints", page)

        assessment = {
            "schema_version": 2,
            "document_type": "technical-assessment",
            "blueprint_sha256": baseline["blueprint"]["sha256"],
            "audit_complete": True,
            "assessments": [],
        }
        uiux = compile_uiux_spec(baseline, interface, assessment)
        self.assertEqual(1, len(uiux["page_contracts"]))
        uiux_page = uiux["page_contracts"][0]
        self.assertEqual("frontend-planned-candidate", uiux_page["authority"])
        self.assertTrue(all(uiux_page[field]["status"] == "proposed" for field in COMPILER.PAGE_FIELDS))
        self.assertFalse(any(uiux_page[field]["status"] == "confirmed" for field in COMPILER.PAGE_FIELDS))

    def test_page_rich_bp_requires_explicit_legacy_mode_and_never_becomes_authority(self) -> None:
        baseline = self.baseline()
        with self.assertRaisesRegex(COMPILER.CompileError, "allow-legacy-ui-hints"):
            COMPILER.compile_models(baseline)
        models = COMPILER.compile_models(baseline, allow_legacy_ui_hints=True)
        page = models["process-task-interface-model"]["pages"][0]
        self.assertEqual("legacy-bp-ui-hint-non-authoritative", page["authority"])
        self.assertEqual("proposed", page["layout_regions"]["status"])
        self.assertEqual("legacy-hint-non-authoritative", page["layout_regions"]["authority"])

    def test_formal_delta_and_local_stale_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = self.baseline()
            baseline_path = root / "baseline.yaml"
            delta_path = root / "delta.yaml"
            self.write_json(baseline_path, baseline)
            delta_document = {
                    "schema_version": 2,
                    "document_type": "blueprint-decision-delta",
                    "authority": "bp-owner",
                    "delta": {
                        "id": "DELTA-ORDER-001",
                        "version": "1",
                        "base_blueprint_version": "2.0.0",
                        "base_blueprint_sha256": "a" * 64,
                        "owner": "product-owner",
                        "approved_at": "2026-07-15T09:00:00+08:00",
                        "approval_state": "approved",
                        "approval_ref": "APR-ORDER-001",
                        "affected_ids": ["OBJ-ORDER"],
                        "exceptions": [],
                        "supersedes": [],
                        "changes": [
                            {"target_id": "OBJ-ORDER", "decision": "增加业务编号", "semantic_patch": {"identifiers": ["orderId", "orderNo"]}}
                        ],
                    },
                }
            self.write_json(delta_path, delta_document)
            delta_sha = COMPILER._document_sha256(delta_document)
            self.write_json(delta_path.with_name("delta.accepted-receipt.yaml"), {
                "schema_version": 2, "document_type": "blueprint-delta-acceptance-receipt",
                "delta_id": "DELTA-ORDER-001", "delta_version": "1", "delta_sha256": delta_sha,
                "base_blueprint_sha256": "a" * 64, "authority": "bp-owner", "owner": "product-owner",
                "approval_ref": "APR-ORDER-001", "approved_at": "2026-07-15T09:00:00+08:00", "supersedes": [],
            })
            with self.assertRaisesRegex(COMPILER.CompileError, "拒绝裸 delta"):
                delta_path.with_name("delta.accepted-receipt.yaml").rename(root / "receipt.hidden")
                try:
                    COMPILER.compile_models(baseline, decision_delta_paths=[delta_path], allow_legacy_ui_hints=True)
                finally:
                    (root / "receipt.hidden").rename(delta_path.with_name("delta.accepted-receipt.yaml"))
            models = COMPILER.compile_models(
                baseline,
                decision_delta_paths=[delta_path],
                changed_ids=["ACTOR-OPS"],
                allow_legacy_ui_hints=True,
            )
            projection = {item["source_id"]: item for item in models["frontend-domain-projection"]["projections"]}
            self.assertEqual(["orderId", "orderNo"], projection["OBJ-ORDER"]["frontend_interpretation"]["identifiers"])
            graph = {item["id"]: item for item in models["traceability-impact-graph"]["nodes"]}
            self.assertEqual("stale", graph["FDP-ACTOR-OPS"]["coordinate_state"])
            self.assertEqual("planned", graph["FDP-OBJ-ORDER"]["coordinate_state"])
            self.assertEqual("stale", models["frontend-readiness-audit"]["modules"][0]["gates"][0]["state"])

    def test_fail_closed_for_unapproved_input_redline_exception_and_verified_edge(self) -> None:
        baseline = self.baseline()
        baseline["blueprint"]["approval_state"] = "draft"
        with self.assertRaisesRegex(COMPILER.CompileError, "approved"):
            COMPILER.compile_models(baseline, allow_legacy_ui_hints=True)

        baseline = self.baseline()
        baseline["semantic_model"]["exceptions"] = [
            {
                "id": "EXCEPTION-AUTH-001",
                "status": "approved",
                "risk_domain": "authorization",
                "waivable": False,
                "owner": "product-owner",
                "scope_ids": ["MODULE-ORDERS"],
                "business_consequence": "可能越权",
                "compensation": "人工检查",
                "expires_at": "2026-08-01",
                "invalidation_conditions": ["权限模型变更"],
                "approval_ref": "DECISION-AUTH-001",
            }
        ]
        with self.assertRaisesRegex(COMPILER.CompileError, "不可豁免"):
            COMPILER.compile_models(baseline, allow_legacy_ui_hints=True)

        baseline = self.baseline()
        baseline["semantic_model"]["trace_edges"][0]["evidence_state"] = "direct-verified"
        with self.assertRaisesRegex(COMPILER.CompileError, "direct-verified"):
            COMPILER.compile_models(baseline, allow_legacy_ui_hints=True)

    def test_backend_gate_requires_separate_authoritative_contract(self) -> None:
        baseline = self.baseline()
        without_contract = COMPILER.compile_models(baseline, allow_legacy_ui_hints=True)
        backend_gate = next(item for item in without_contract["frontend-readiness-audit"]["modules"][0]["gates"] if item["role"] == "backend-dependency")
        self.assertEqual("not-ready", backend_gate["readiness"])
        self.assertFalse(without_contract["frontend-readiness-audit"]["modules"][0]["implementation_allowed"])
        uiux_gate = next(item for item in without_contract["frontend-readiness-audit"]["modules"][0]["gates"] if item["role"] == "uiux")
        self.assertEqual("not-ready", uiux_gate["readiness"])

        frontend_owned = self.backend_contract(owner="frontend-owner")
        unauthorized = COMPILER.compile_models(baseline, backend_contract_document=frontend_owned, allow_legacy_ui_hints=True)
        backend_gate = next(item for item in unauthorized["frontend-readiness-audit"]["modules"][0]["gates"] if item["role"] == "backend-dependency")
        self.assertEqual("not-ready", backend_gate["readiness"])

        with self.assertRaisesRegex(COMPILER.CompileError, "blueprint_sha256"):
            COMPILER.compile_models(baseline, backend_contract_document=self.backend_contract(blueprint_sha256="b" * 64), allow_legacy_ui_hints=True)

        approved = COMPILER.compile_models(baseline, backend_contract_document=self.backend_contract(), uiux_spec_document=self.uiux_spec(), allow_legacy_ui_hints=True)
        backend_gate = next(item for item in approved["frontend-readiness-audit"]["modules"][0]["gates"] if item["role"] == "backend-dependency")
        self.assertEqual("fully-ready", backend_gate["readiness"])
        self.assertTrue(approved["frontend-readiness-audit"]["modules"][0]["implementation_allowed"])

        nested_authority = self.backend_contract(status="confirmed")
        for item in nested_authority["capabilities"] + nested_authority["operations"]:
            for key in ("owner", "approved_by", "approved_at", "authoritative_ref"):
                item.pop(key, None)
            item["authority"] = {"accountable_owner": "backend-lead", "role": "api-owner", "approval_ref": "API-REVIEW-42", "approved_at": "2026-07-15T10:00:00+08:00"}
        nested = COMPILER.compile_models(baseline, backend_contract_document=nested_authority, uiux_spec_document=self.uiux_spec(), allow_legacy_ui_hints=True)
        backend_gate = next(item for item in nested["frontend-readiness-audit"]["modules"][0]["gates"] if item["role"] == "backend-dependency")
        self.assertEqual("fully-ready", backend_gate["readiness"])


if __name__ == "__main__":
    unittest.main()
