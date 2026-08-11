from __future__ import annotations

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
ROOT_SCRIPTS = PACKAGE_ROOT / "scripts"
MATRIX_CLI = SCRIPTS / "manage_frontend_action_responsibility.py"
HANDOFF_CLI = SCRIPTS / "compile_frontend_backend_handoff.py"
CONTENT_CLI = SCRIPTS / "scan_ui_content_truth.py"
CONFIRMATION_CLI = SCRIPTS / "compile_predevelopment_confirmation.py"
POMASTER_CLI = PACKAGE_ROOT / "scripts/pomaster.py"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT_SCRIPTS))

from pomaster_transaction import MaintenanceError, commit  # noqa: E402


class ActionResponsibilityGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.blueprint_sha = "a" * 64
        self._write_planned_sources()

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def _write_planned_sources(self) -> None:
        base = self.root / "outputs/frontend"
        self.write(base / "00_input/blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": self.blueprint_sha},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-SAVE", "name": "保存订单"}],
                "acceptances": [{
                    "id": "ACCEPT-ORDER-SAVE", "given": "订单可编辑",
                    "when": "用户保存", "then": "订单持久化成功",
                }],
                "tasks": [{
                    "id": "TASK-ORDER-EDIT", "action_ids": ["ACTION-ORDER-SAVE"],
                    "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
                    "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
                }],
            },
        })
        self.write(base / "10_planned/02_process-task-interface.yaml", {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": self.blueprint_sha,
            "processes": [{"id": "PROCESS-ORDER-EDIT", "task_ids": ["TASK-ORDER-EDIT"]}],
            "tasks": [{
                "id": "TASK-ORDER-EDIT", "module_ids": ["MODULE-ORDER"],
                "page_id": "PAGE-ORDER-EDIT", "action_ids": ["ACTION-ORDER-SAVE"],
                "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
            }],
            "pages": [{
                "id": "PAGE-ORDER-EDIT", "module_ids": ["MODULE-ORDER"],
                "task_ids": ["TASK-ORDER-EDIT"],
            }],
            "states": [],
            "scenes": [{
                "id": "SCENE-ORDER-SAVE", "task_id": "TASK-ORDER-EDIT",
                "page_id": "PAGE-ORDER-EDIT", "acceptance_id": "ACCEPT-ORDER-SAVE",
                "given": "订单可编辑", "when": "用户保存", "then": "订单持久化成功",
            }],
        })
        self.write(base / "10_planned/08_uiux-functional-spec.yaml", {
            "schema_version": 3,
            "document_type": "uiux-functional-spec",
            "blueprint_sha256": self.blueprint_sha,
            "provider_neutral": True,
            "page_contracts": [{
                "id": "PAGE-ORDER-EDIT", "module_ids": ["MODULE-ORDER"],
                "action_surfaces": [{"action_id": "ACTION-ORDER-SAVE", "surface": "primary"}],
            }],
            "acceptance_scenarios": [{
                "id": "SCENE-ORDER-SAVE", "page_id": "PAGE-ORDER-EDIT",
                "acceptance_id": "ACCEPT-ORDER-SAVE", "status": "confirmed",
            }],
            "provider_overlay": {"required": False, "present": False},
        })

    def matrix_cli(self, *args: str, expected: int = 0) -> dict:
        completed = subprocess.run(
            [sys.executable, str(MATRIX_CLI), "--project-root", str(self.root), *args],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
        )
        self.assertEqual(expected, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def test_matrix_init_update_audit_and_reconcile_are_dry_run_first(self) -> None:
        target = self.root / "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
        preview = self.matrix_cli("init")
        self.assertTrue(preview["dry_run"])
        self.assertFalse(target.exists())
        self.assertEqual("blocked", preview["coverage_state"])

        created = self.matrix_cli("--confirm", "init")
        self.assertTrue(target.is_file())
        self.assertEqual(1, created["coverage"]["unresolved"])
        matrix = json.loads(target.read_text(encoding="utf-8"))
        responsibility_id = matrix["rows"][0]["id"]

        patch = self.root / "decision.yaml"
        self.write(patch, {
            "responsibility_id": responsibility_id,
            "disposition": {
                "kind": "backend-api", "accountable_owner": "订单 Backend/API owner",
                "reason": "需要权威持久化", "review_trigger": "scope-or-contract-change",
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"],
                "local_rule_refs": [], "target_condition": None,
                "evidence_refs": ["DECISION-ORDER-SAVE-RESPONSIBILITY"],
            },
        })
        update_preview = self.matrix_cli("update", "--patch", str(patch))
        self.assertTrue(update_preview["dry_run"])
        self.assertEqual("complete", update_preview["coverage_state"])
        self.assertEqual("unresolved", matrix["rows"][0]["disposition"]["kind"])

        self.matrix_cli("--confirm", "update", "--patch", str(patch))
        audit = self.matrix_cli("audit")
        self.assertEqual("complete", audit["coverage_state"])
        self.assertEqual(1, audit["coverage"]["backend_api"])

        before = (target.read_bytes(), target.stat().st_mtime_ns)
        current = self.matrix_cli("--confirm", "reconcile")
        self.assertEqual("already_current", current["decision"])
        self.assertEqual(before[0], target.read_bytes())
        self.assertEqual(before[1], target.stat().st_mtime_ns)

    def test_handoff_rejects_missing_backend_responsibility_binding(self) -> None:
        self.matrix_cli("--confirm", "init")
        matrix_path = self.root / "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        responsibility_id = matrix["rows"][0]["id"]
        patch = self.root / "decision.yaml"
        self.write(patch, {
            "responsibility_id": responsibility_id,
            "disposition": {
                "kind": "backend-api", "accountable_owner": "订单 Backend/API owner",
                "reason": "需要权威持久化", "review_trigger": "scope-or-contract-change",
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"], "local_rule_refs": [],
                "target_condition": None, "evidence_refs": ["DECISION-ORDER-SAVE-RESPONSIBILITY"],
            },
        })
        self.matrix_cli("--confirm", "update", "--patch", str(patch))
        source = self.root / "outputs/handoffs/frontend-to-backend/source"
        feature = {
            "schema_version": 3, "document_type": "frontend-backend-feature-source",
            "blueprint_sha256": self.blueprint_sha, "feature_id": "FEATURE-ORDER-EDIT",
            "capability": {
                "id": "CAPABILITY-ORDER-EDIT", "summary": "保存订单",
                "requested_owner": "订单 Backend/API owner", "business_task_ids": ["TASK-ORDER-EDIT"],
                "page_scene_ids": ["SCENE-ORDER-SAVE"], "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
            },
            "authority_state": "proposal", "implementation_state": "planned",
            "transport": {"operations": [{
                "id": "OPERATION-ORDER-SAVE", "summary": "保存订单", "method": "POST",
                "path": "/orders", "request_fields": [], "response_fields": [], "enums": [],
                "errors": [{"id": "ERROR-ORDER-SAVE", "code": "SAVE_FAILED", "http_status": 409,
                            "meaning": "保存失败", "frontend_recovery": "保留输入"}],
                "auth": {"policy": "企业会话"}, "permission": {"policy": "订单编辑权限"},
                "idempotency": {"strategy": "请求键"}, "concurrency": {"strategy": "版本锁"},
            }]},
            "frontend_usage": [{"id": "USAGE-ORDER-SAVE", "operation_id": "OPERATION-ORDER-SAVE",
                                "state": "planned", "planned_ref": "PLAN-ORDER-SAVE"}],
            "backend_authority_ref": None, "integration_evidence": [], "drift": [],
            "responsibility_bindings": [],
        }
        self.write(source / "FEATURE-ORDER-EDIT.yaml", feature)
        import hashlib
        digest = hashlib.sha256(json.dumps([feature], ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
        self.write(source / "index.yaml", {
            "schema_version": 3, "document_type": "frontend-backend-handoff-index",
            "blueprint_sha256": self.blueprint_sha, "feature_ids": ["FEATURE-ORDER-EDIT"],
            "source_digest": digest,
        })
        completed = subprocess.run(
            [sys.executable, str(HANDOFF_CLI), "--project-root", str(self.root),
             "--task-id", "truth-gate", "--review-range", "base..head"],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
        )
        self.assertEqual(1, completed.returncode, completed.stdout + completed.stderr)
        report = json.loads(completed.stdout)
        self.assertIn(responsibility_id, json.dumps(report, ensure_ascii=False))
        self.assertFalse((self.root / "outputs/handoffs/frontend-to-backend/contract.yaml").exists())

    def test_handoff_and_no_impact_require_the_current_matrix(self) -> None:
        completed = subprocess.run(
            [
                sys.executable, str(HANDOFF_CLI), "--project-root", str(self.root),
                "--task-id", "truth-gate", "--review-range", "base..head",
                "--no-relevant-impact", "--blueprint-sha256", self.blueprint_sha,
            ],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
        )
        self.assertEqual(1, completed.returncode, completed.stdout + completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual("blocked", report["decision"])
        self.assertIn("10_action-responsibility-matrix.yaml", json.dumps(report, ensure_ascii=False))

    def test_ambiguous_action_acceptance_denominator_requires_explicit_pairs(self) -> None:
        base = self.root / "outputs/frontend"
        blueprint = json.loads((base / "00_input/blueprint-baseline.yaml").read_text(encoding="utf-8"))
        blueprint["semantic_model"]["actions"].append({"id": "ACTION-ORDER-CANCEL", "name": "Cancel order"})
        blueprint["semantic_model"]["acceptances"].append({
            "id": "ACCEPT-ORDER-CANCEL", "given": "Order is editable",
            "when": "User cancels", "then": "Order is cancelled",
        })
        self.write(base / "00_input/blueprint-baseline.yaml", blueprint)

        process = json.loads((base / "10_planned/02_process-task-interface.yaml").read_text(encoding="utf-8"))
        task = process["tasks"][0]
        task["action_ids"] = ["ACTION-ORDER-SAVE", "ACTION-ORDER-CANCEL"]
        task["acceptance_ids"] = ["ACCEPT-ORDER-SAVE", "ACCEPT-ORDER-CANCEL"]
        process["scenes"].append({
            "id": "SCENE-ORDER-CANCEL", "task_id": "TASK-ORDER-EDIT",
            "page_id": "PAGE-ORDER-EDIT", "acceptance_id": "ACCEPT-ORDER-CANCEL",
            "given": "Order is editable", "when": "User cancels", "then": "Order is cancelled",
        })
        self.write(base / "10_planned/02_process-task-interface.yaml", process)

        uiux = json.loads((base / "10_planned/08_uiux-functional-spec.yaml").read_text(encoding="utf-8"))
        uiux["page_contracts"][0]["action_surfaces"].append(
            {"action_id": "ACTION-ORDER-CANCEL", "surface": "danger"}
        )
        uiux["acceptance_scenarios"].append({
            "id": "SCENE-ORDER-CANCEL", "page_id": "PAGE-ORDER-EDIT",
            "acceptance_id": "ACCEPT-ORDER-CANCEL", "status": "confirmed",
        })
        self.write(base / "10_planned/08_uiux-functional-spec.yaml", uiux)

        blocked = self.matrix_cli("init", expected=1)
        self.assertIn("action_acceptance_bindings", json.dumps(blocked, ensure_ascii=False))

        task["action_acceptance_bindings"] = [
            {"action_id": "ACTION-ORDER-SAVE", "acceptance_id": "ACCEPT-ORDER-SAVE"},
            {"action_id": "ACTION-ORDER-CANCEL", "acceptance_id": "ACCEPT-ORDER-CANCEL"},
        ]
        self.write(base / "10_planned/02_process-task-interface.yaml", process)
        preview = self.matrix_cli("init")
        self.assertEqual(2, preview["coverage"]["total"])


class UiContentTruthGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        route = self.root / "src/routes/Orders.tsx"
        route.parent.mkdir(parents=True)
        route.write_text(
            """export function Orders() {
  return <main>
    <h1>订单维护</h1>
    <label>订单编号</label>
    <input placeholder=\"请输入订单编号\" title=\"订单编号查询条件\" />
    <button aria-label=\"保存订单\">保存订单</button>
  </main>;
}
""",
            encoding="utf-8",
        )
        self.route = "src/routes/Orders.tsx"

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def cli(self, *args: str, expected: int = 0) -> dict:
        completed = subprocess.run(
            [sys.executable, str(CONTENT_CLI), "--project-root", str(self.root), *args],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(expected, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def test_react_content_denominator_requires_exact_evidence_and_is_idempotent(self) -> None:
        preview = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-1", "--route-entry", self.route,
            expected=1,
        )
        self.assertEqual("blocked", preview["coverage_state"])
        self.assertGreaterEqual(len(preview["document"]["items"]), 6)
        target = self.root / "outputs/frontend/20_verified/07_ui-content-truth-map.yaml"
        self.assertFalse(target.exists())

        evidence = self.root / "content-evidence.yaml"
        items = []
        for item in preview["document"]["items"]:
            semantic_class = (
                "business-action" if item["surface"] == "button"
                else "accessibility-label" if item["surface"].startswith("aria-")
                else "business-guidance"
            )
            items.append({
                "id": item["id"],
                "semantic_class": semantic_class,
                "claim_kind": "none",
                "authority_class": "frontend-engineering",
                "data_origin": "static-copy",
                "origin_refs": ["DECISION-ORDER-COPY"],
                "evidence_refs": ["EVIDENCE-ORDER-COPY-REVIEW"],
                "isolation_evidence": [],
                "completion_evidence": None,
            })
        self.write(evidence, {
            "schema_version": 3,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-content", "review_range": "base..head",
            "repository_revision": "rev-1", "items": items,
        })
        confirmed = self.cli(
            "--confirm", "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-1", "--route-entry", self.route,
            "--evidence", str(evidence),
        )
        self.assertEqual("complete", confirmed["coverage_state"])
        document = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual("verified", document["evidence_state"])
        self.assertEqual("CONTENT-EXTRACTOR-REACT-TREE-SITTER", document["extractor_profile"]["id"])
        self.assertEqual("react-jsx-tsx", document["extractor_profile"]["framework"])
        surfaces = {item["surface"] for item in document["items"]}
        self.assertTrue({"heading", "label", "placeholder", "title", "aria-label", "button"}.issubset(surfaces))
        self.assertIn("adapter_sha256", document["extractor_profile"])

        before = (target.read_bytes(), target.stat().st_mtime_ns)
        current = self.cli(
            "--confirm", "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-1", "--route-entry", self.route,
            "--evidence", str(evidence),
        )
        self.assertEqual("already_current", current["decision"])
        self.assertEqual(before, (target.read_bytes(), target.stat().st_mtime_ns))

        route = self.root / self.route
        route.write_text(route.read_text(encoding="utf-8").replace("</main>", "<p>新增提示</p></main>"), encoding="utf-8")
        stale = self.cli("audit", expected=1)
        self.assertIn("stale against current production sources", json.dumps(stale, ensure_ascii=False))

    def test_ast_walk_covers_nested_jsx_and_ignores_faux_jsx_text(self) -> None:
        route = self.root / self.route
        route.write_text(
            '''const sample = "<button>字符串不应成为内容项</button>";
// <h1>注释不应成为内容项</h1>
export function Orders() {
  return <main><section><div><button><span>嵌套保存</span></button></div></section></main>;
}
''',
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-ast", "--route-entry", self.route,
            expected=1,
        )
        texts = [item.get("normalized_text") for item in report["document"]["items"]]
        self.assertIn("嵌套保存", texts)
        self.assertNotIn("字符串不应成为内容项", texts)
        self.assertNotIn("注释不应成为内容项", texts)

    def test_typescript_generic_and_dynamic_import_are_parsed_fail_closed(self) -> None:
        route = self.root / self.route
        route.write_text(
            '''type Box<T> = { value: T };
export function Orders<T extends string>(props: Box<T>) {
  const loader = import(`../widgets/${props.value}`);
  return <button title={props.value}>保存</button>;
}
''',
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-generic", "--route-entry", self.route,
            expected=1,
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertIn("UNRESOLVED-RENDER-BOUNDARY", payload)
        self.assertEqual(
            {"button", "title"},
            {item["surface"] for item in report["document"]["items"]},
        )

    def test_body_text_custom_children_and_external_render_imports_fail_closed(self) -> None:
        route = self.root / self.route
        route.write_text(
            """import { Button } from '@acme/design-system';
import { t } from 'i18next';
export function Orders() {
  return <main><div><p>Plain order guidance</p><span>Inline warning</span><Button>{t('orders.save')}</Button></div></main>;
}
""",
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-external", "--route-entry", self.route,
            expected=1,
        )
        texts = {item.get("normalized_text") for item in report["document"]["items"]}
        self.assertIn("Plain order guidance", texts)
        self.assertIn("Inline warning", texts)
        surfaces = {item["surface"] for item in report["document"]["items"]}
        self.assertIn("component-child", surfaces)
        payload = json.dumps(report, ensure_ascii=False)
        self.assertIn("EXTERNAL-RENDER-DEPENDENCY", payload)
        self.assertIn("COMPONENT-CONTENT-ADAPTER-REQUIRED", payload)

    def test_fixture_leak_and_fake_completion_feedback_fail_closed(self) -> None:
        fixture = self.root / "src/fixtures/orders.ts"
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text("export const count = 26;\n", encoding="utf-8")
        route = self.root / self.route
        route.write_text(
            """import { count } from '../fixtures/orders';
export function Orders() {
  return <main title=\"当前 schema 共 26 列\"><div role=\"status\">已保存全部 {count} 条订单</div></main>;
}
""",
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-2", "--route-entry", self.route,
            expected=1,
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertIn("PRODUCTION-FIXTURE-REACHABLE", payload)
        self.assertIn("COMPLETION-EVIDENCE-REQUIRED", payload)
        self.assertIn("TECHNICAL-GOVERNANCE-CANDIDATE", payload)

    def test_spread_prop_render_boundary_is_not_downgraded_to_regex_complete(self) -> None:
        route = self.root / self.route
        route.write_text(
            """export function Orders(props: Record<string, unknown>) {
  return <BusinessMessage {...props} />;
}
""",
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-content", "--review-range", "base..head",
            "--repository-revision", "rev-3", "--route-entry", self.route,
            expected=1,
        )
        self.assertIn("UNRESOLVED-RENDER-BOUNDARY", json.dumps(report, ensure_ascii=False))

    def test_vue_sfc_content_closure_exact_evidence_and_audit(self) -> None:
        route = self.root / "src/routes/Orders.vue"
        child = self.root / "src/components/OrderActions.vue"
        child.parent.mkdir(parents=True, exist_ok=True)
        route.write_text(
            """<template>
  <main v-if="title">
    <h1>Order maintenance {{ title }}</h1>
    <input placeholder="Enter order number" :title="hint" />
    <section role="status">Review the order before saving.</section>
    <OrderActions />
  </main>
</template>
<script>
export default { name: 'OrdersRoute' }
</script>
<script setup lang="ts">
import { ref } from 'vue'
import OrderActions from '../components/OrderActions'
const title = ref('Orders')
const hint: string = 'Search criteria'
</script>
""",
            encoding="utf-8",
        )
        child.write_text(
            """<template>
  <button v-for="(action, index) in actions" :key="index" aria-label="Save order" @click="save(action)">Save {{ action }}</button>
</template>
<script setup lang="ts">
const actions: string[] = ['order']
const save = (value: string) => value
</script>
""",
            encoding="utf-8",
        )
        route_entry = "src/routes/Orders.vue"
        preview = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-vue", "--route-entry", route_entry,
            expected=1,
        )
        document = preview["document"]
        self.assertEqual("CONTENT-EXTRACTOR-VUE3-TREE-SITTER", document["extractor_profile"]["id"])
        self.assertEqual("vue3-sfc", document["extractor_profile"]["framework"])
        self.assertEqual(2, document["coverage"]["scanned_file_count"])
        self.assertEqual(
            {"src/components/OrderActions.vue", "src/routes/Orders.vue"},
            {item["coordinate"]["file_path"] for item in document["items"]},
        )
        self.assertTrue({"heading", "placeholder", "title", "live-region", "button", "aria-label"}.issubset(
            {item["surface"] for item in document["items"]}
        ))
        self.assertIn("dynamic-expression", {item["value_kind"] for item in document["items"]})

        evidence = self.root / "vue-content-evidence.yaml"
        self.write(evidence, {
            "schema_version": 3,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-vue",
            "review_range": "base..head",
            "repository_revision": "rev-vue",
            "items": [{
                "id": item["id"],
                "semantic_class": "business-action" if item["surface"] == "button" else "business-guidance",
                "claim_kind": "none",
                "authority_class": "frontend-engineering",
                "data_origin": "static-copy" if item["value_kind"] == "literal" else "approved-derived",
                "origin_refs": ["DECISION-VUE-CONTENT"],
                "evidence_refs": ["EVIDENCE-VUE-REVIEW"],
                "isolation_evidence": [],
                "completion_evidence": None,
            } for item in document["items"]],
        })
        confirmed = self.cli(
            "--confirm", "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-vue", "--route-entry", route_entry,
            "--evidence", str(evidence),
        )
        self.assertEqual("complete", confirmed["coverage_state"])
        audit = self.cli("audit")
        self.assertTrue(audit["ok"])
        self.assertEqual("CONTENT-EXTRACTOR-VUE3-TREE-SITTER", audit["document"]["extractor_profile"]["id"])
        child.write_text(child.read_text(encoding="utf-8").replace("Save {{ action }}", "Submit {{ action }}"), encoding="utf-8")
        stale = self.cli("audit", expected=1)
        self.assertIn("stale against current production sources", json.dumps(stale, ensure_ascii=False))

    def test_vue_render_boundaries_fail_closed_without_hiding_observable_items(self) -> None:
        route = self.root / "src/routes/Orders.vue"
        route.write_text(
            """<template>
  <main>
    <component :is="kind" v-bind="attrs" />
    <slot name="body" />
    <BusinessCard title="Order details"><template #default="{ item }"><span>Projected guidance {{ item }}</span></template></BusinessCard>
    <div v-html="markup" />
  </main>
</template>
<script setup lang="ts">
const kind = 'section'
const attrs = { title: 'Dynamic title' }
const markup = '<strong>Unsafe projection</strong>'
</script>
""",
            encoding="utf-8",
        )
        report = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-boundary", "--route-entry", "src/routes/Orders.vue",
            expected=1,
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertIn("UNRESOLVED-RENDER-BOUNDARY", payload)
        self.assertIn("COMPONENT-CONTENT-ADAPTER-REQUIRED", payload)
        self.assertIn("Projected guidance", {item.get("normalized_text") for item in report["document"]["items"]})
        self.assertIn("dynamic-expression", {item["value_kind"] for item in report["document"]["items"]})

    def test_vue_bind_shorthand_and_unclosed_component_targets_fail_closed(self) -> None:
        route = self.root / "src/routes/Orders.vue"
        route.write_text(
            """<template><main><div .title="hint">Orders</div></main></template>
<script setup lang="ts">const hint = 'Order guidance'</script>
""",
            encoding="utf-8",
        )
        shorthand = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-shorthand", "--route-entry", "src/routes/Orders.vue",
            expected=1,
        )
        self.assertIn("title", {item["surface"] for item in shorthand["document"]["items"]})

        route.write_text(
            """<template><main><GlobalBanner /><tr :is="rowComponent" /></main></template>
<script setup lang="ts">const rowComponent = 'vue:OrderRow'</script>
""",
            encoding="utf-8",
        )
        blocked = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-unclosed", "--route-entry", "src/routes/Orders.vue",
            expected=1,
        )
        payload = json.dumps(blocked, ensure_ascii=False)
        self.assertIn("COMPONENT-CONTENT-ADAPTER-REQUIRED", payload)
        self.assertIn("UNRESOLVED-RENDER-BOUNDARY", payload)

    def test_vue_dynamic_external_and_mixed_render_closures_fail_closed(self) -> None:
        route = self.root / "src/routes/Orders.vue"
        route.write_text(
            """<template><main><h1>Orders</h1></main></template>
<script setup lang="ts">
import { Card } from '@acme/design-system'
const name = 'OrderCard'
const loader = import(`../components/${name}.vue`)
</script>
""",
            encoding="utf-8",
        )
        blocked = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-dynamic", "--route-entry", "src/routes/Orders.vue",
            expected=1,
        )
        payload = json.dumps(blocked, ensure_ascii=False)
        self.assertIn("EXTERNAL-RENDER-DEPENDENCY", payload)
        self.assertIn("UNRESOLVED-RENDER-BOUNDARY", payload)

        react = self.root / "src/components/ReactPanel.tsx"
        react.parent.mkdir(parents=True, exist_ok=True)
        react.write_text("export function ReactPanel(){ return <p>React panel</p>; }\n", encoding="utf-8")
        route.write_text(
            """<template><main><h1>Orders</h1></main></template>
<script setup lang="ts">import { ReactPanel } from '../components/ReactPanel'</script>
""",
            encoding="utf-8",
        )
        mixed = self.cli(
            "scan", "--task-id", "truth-vue", "--review-range", "base..head",
            "--repository-revision", "rev-mixed", "--route-entry", "src/routes/Orders.vue",
            expected=1,
        )
        self.assertIn("CONTENT-EXTRACTOR-MIXED-STACK", json.dumps(mixed, ensure_ascii=False))

    def test_vue_malformed_sfc_template_script_and_expression_fail_closed(self) -> None:
        route = self.root / "src/routes/Orders.vue"
        cases = {
            "malformed-template": ("<template><main><p>Orders</main></template>", "CONTENT-PARSER-FAILED"),
            "duplicate-template": ("<template><p>A</p></template><template><p>B</p></template>", "CONTENT-SFC-UNSUPPORTED"),
            "malformed-script": ("<template><p>A</p></template><script setup lang=\"ts\">const = 1</script>", "CONTENT-PARSER-FAILED"),
            "malformed-expression": ("<template><p>{{ ( }}</p></template>", "CONTENT-PARSER-FAILED"),
            "unsupported-template-lang": ("<template lang=\"pug\"><p>A</p></template>", "CONTENT-SFC-UNSUPPORTED"),
        }
        for name, (source, code) in cases.items():
            with self.subTest(name=name):
                route.write_text(source, encoding="utf-8")
                report = self.cli(
                    "scan", "--task-id", "truth-vue", "--review-range", "base..head",
                    "--repository-revision", f"rev-{name}", "--route-entry", "src/routes/Orders.vue",
                    expected=1,
                )
                self.assertIn(code, json.dumps(report, ensure_ascii=False))

    def test_vue_parser_dependency_versions_are_verified_exactly(self) -> None:
        import vue_content_adapter as adapter

        source = b"<template><p>Orders</p></template>"
        real_version = adapter.metadata.version

        distributions = ("tree-sitter", "tree-sitter-html", "tree-sitter-typescript")
        for target in distributions:
            with self.subTest(target=target, failure="mismatch"):
                def mismatched(distribution: str) -> str:
                    return "0.0.0" if distribution == target else real_version(distribution)

                with mock.patch.object(adapter.metadata, "version", side_effect=mismatched):
                    with self.assertRaisesRegex(
                        adapter.VueContentAdapterError, "CONTENT-EXTRACTOR-VERSION-MISMATCH",
                    ):
                        adapter.import_specifiers(source, ".vue", "src/routes/Orders.vue")

            with self.subTest(target=target, failure="missing"):
                def missing(distribution: str) -> str:
                    if distribution == target:
                        raise adapter.metadata.PackageNotFoundError(distribution)
                    return real_version(distribution)

                with mock.patch.object(adapter.metadata, "version", side_effect=missing):
                    with self.assertRaisesRegex(adapter.VueContentAdapterError, "CONTENT-EXTRACTOR-UNAVAILABLE"):
                        adapter.import_specifiers(source, ".vue", "src/routes/Orders.vue")


class AnatomySourceDigestGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_anatomy_source_paths_include_truth_gate_planned_artifacts(self) -> None:
        import compile_frontend_anatomy as anatomy

        required = [
            "outputs/frontend/00_input/blueprint-baseline.yaml",
            "outputs/frontend/20_verified/00_verification-snapshot.yaml",
            "outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
            *[f"outputs/frontend/20_verified/{name}" for name in anatomy.SIDECAR_NAMES],
            "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml",
            "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml",
        ]
        for relative in required:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{relative}\n", encoding="utf-8")

        paths = anatomy.source_paths(self.root)
        relatives = {path.relative_to(self.root).as_posix() for path in paths}
        self.assertIn("outputs/frontend/10_planned/10_action-responsibility-matrix.yaml", relatives)
        self.assertIn("outputs/frontend/10_planned/11_predevelopment-confirmation.yaml", relatives)

        before = anatomy.compute_source_digest(self.root, paths)
        matrix = self.root / "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
        matrix.write_text("changed-matrix\n", encoding="utf-8")
        after = anatomy.compute_source_digest(self.root, anatomy.source_paths(self.root))
        self.assertNotEqual(before, after)


class PredevelopmentConfirmationGateTests(unittest.TestCase):
    write = staticmethod(ActionResponsibilityGateTests.write)
    _write_planned_sources = ActionResponsibilityGateTests._write_planned_sources
    matrix_cli = ActionResponsibilityGateTests.matrix_cli

    def setUp(self) -> None:
        ActionResponsibilityGateTests.setUp(self)
        self.write(self.root / "outputs/frontend/10_planned/05_engineering-decisions.yaml", {
            "schema_version": 3,
            "document_type": "engineering-decision-log",
            "blueprint_sha256": self.blueprint_sha,
            "decisions": [{
                "id": "DECISION-ORDER-SHELL",
                "status": "proposed",
                "decision_dimension": "visual-shell",
                "scope_ids": ["PAGE-ORDER-EDIT"],
                "decision": "使用单栏编辑壳层",
                "reason": "降低保存路径认知负担",
                "superseded_by": None,
            }],
        })
        self.write(self.root / "outputs/frontend/10_planned/09_implementation-plan.yaml", {
            "schema_version": 3,
            "document_type": "frontend-implementation-plan",
            "blueprint_sha256": self.blueprint_sha,
            "slices": [{
                "id": "SLICE-ORDER-EDIT", "status": "planned",
                "page_ids": ["PAGE-ORDER-EDIT"], "goal": "实现订单保存",
            }],
        })
        uiux_path = self.root / "outputs/frontend/10_planned/08_uiux-functional-spec.yaml"
        uiux = json.loads(uiux_path.read_text(encoding="utf-8"))
        uiux["page_contracts"][0].update({
            "visual_hierarchy": {"status": "ready", "value": ["title", "form", "primary-action"]},
            "platform_constraints": {"status": "ready", "value": ["desktop>=1280", "mobile>=390"]},
            "primary_actions": {"status": "ready", "value": ["保存订单"]},
        })
        self.write(uiux_path, uiux)
        self.matrix_cli("--confirm", "init")
        matrix_path = self.root / "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        self.responsibility_id = matrix["rows"][0]["id"]
        patch = self.root / "decision.yaml"
        self.write(patch, {
            "responsibility_id": self.responsibility_id,
            "disposition": {
                "kind": "backend-api", "accountable_owner": "订单 Backend/API owner",
                "reason": "权威持久化", "review_trigger": "scope-or-contract-change",
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"], "local_rule_refs": [],
                "target_condition": None, "evidence_refs": ["DECISION-ORDER-RESPONSIBILITY"],
            },
        })
        self.matrix_cli("--confirm", "update", "--patch", str(patch))

    def tearDown(self) -> None:
        ActionResponsibilityGateTests.tearDown(self)

    def confirmation_cli(self, *args: str, expected: int = 0) -> dict:
        completed = subprocess.run(
            [sys.executable, str(CONFIRMATION_CLI), "--project-root", str(self.root), *args],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(expected, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def test_confirmation_and_p2_bind_exact_fine_grained_scope(self) -> None:
        preview = self.confirmation_cli()
        self.assertTrue(preview["dry_run"])
        self.assertFalse((self.root / "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml").exists())
        self.confirmation_cli("--confirm")
        machine = self.root / "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml"
        markdown = self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
        document = json.loads(machine.read_text(encoding="utf-8"))
        self.assertEqual(["PAGE-ORDER-EDIT"], document["fine_grained_scope"]["page_ids"])
        self.assertEqual([self.responsibility_id], document["fine_grained_scope"]["responsibility_ids"])
        self.assertIn("视觉壳层与平台范围", markdown.read_text(encoding="utf-8"))

        from delivery_truth_contract import build_p2_authorization_receipt, pretty_bytes, verify_current_p2_authorization
        receipt = build_p2_authorization_receipt(
            self.root, task_id="truth-gate", actor="product-owner",
            authorized_at="2026-07-20T09:00:00+08:00", expires_at="2026-07-21T09:00:00+08:00",
            hard_spec_context={"digest": "b" * 64, "semantic_ids": ["universal:state"]},
            backend_attestation=None,
        )
        receipt_path = self.root / "outputs/frontend/10_planned/authorizations/truth-gate.p2.yaml"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_bytes(pretty_bytes(receipt))
        verify_current_p2_authorization(self.root, "truth-gate")
        self.assertEqual(["ACTION-ORDER-SAVE"], receipt["fine_grained_scope"]["action_ids"])

        machine.write_bytes(machine.read_bytes() + b" ")
        with self.assertRaisesRegex(Exception, "stale|non-canonical"):
            verify_current_p2_authorization(self.root, "truth-gate")

    def test_active_decision_conflict_is_not_resolved_by_file_order(self) -> None:
        path = self.root / "outputs/frontend/10_planned/05_engineering-decisions.yaml"
        value = json.loads(path.read_text(encoding="utf-8"))
        value["decisions"].append({
            "id": "DECISION-ORDER-SHELL-ALT", "status": "accepted",
            "decision_dimension": "visual-shell", "scope_ids": ["PAGE-ORDER-EDIT"],
            "decision": "使用双栏编辑壳层", "reason": "替代方案", "superseded_by": None,
        })
        self.write(path, value)
        report = self.confirmation_cli(expected=1)
        self.assertIn("conflicting active decisions", json.dumps(report, ensure_ascii=False))

    def test_readiness_report_non_approved_blocks_confirmation(self) -> None:
        self.write(self.root / "outputs/frontend/10_planned/predevelopment-consistency-report.yaml", {
            "schema_version": 1,
            "document_type": "predevelopment-consistency-report",
            "blueprint_sha256": self.blueprint_sha,
            "dimensions": [
                {"id": "scope", "name": "Scope", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "decision", "name": "Decision", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "screen", "name": "Screen", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "component", "name": "Component", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "state", "name": "State", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "data_api", "name": "Data & API", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "runtime", "name": "Runtime", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "quality", "name": "Quality", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "delivery", "name": "Delivery", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "consistency", "name": "Consistency", "status": "APPROVED", "readiness_state": "APPROVED"},
            ],
            "overall_status": "APPROVED",
        })
        self.confirmation_cli("--confirm")
        # Now mark one dimension non-APPROVED and expect FRONTEND_IMPLEMENTATION_BLOCKED.
        self.write(self.root / "outputs/frontend/10_planned/predevelopment-consistency-report.yaml", {
            "schema_version": 1,
            "document_type": "predevelopment-consistency-report",
            "blueprint_sha256": self.blueprint_sha,
            "dimensions": [
                {"id": "scope", "name": "Scope", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "decision", "name": "Decision", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "screen", "name": "Screen", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "component", "name": "Component", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "state", "name": "State", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "data_api", "name": "Data & API", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "runtime", "name": "Runtime", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "quality", "name": "Quality", "status": "BLOCKED", "readiness_state": "BLOCKED"},
                {"id": "delivery", "name": "Delivery", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "consistency", "name": "Consistency", "status": "BLOCKED", "readiness_state": "BLOCKED"},
            ],
            "overall_status": "BLOCKED",
        })
        blocked = self.confirmation_cli(expected=1)
        self.assertEqual("FRONTEND_IMPLEMENTATION_BLOCKED", blocked["decision"])
        self.assertTrue(any("quality" in b["message"] for b in blocked["blockers"]))


class PomasterAtomicCliTests(unittest.TestCase):
    write = staticmethod(ActionResponsibilityGateTests.write)
    _write_planned_sources = ActionResponsibilityGateTests._write_planned_sources
    matrix_cli = ActionResponsibilityGateTests.matrix_cli
    confirmation_cli = PredevelopmentConfirmationGateTests.confirmation_cli

    def setUp(self) -> None:
        PredevelopmentConfirmationGateTests.setUp(self)

    def tearDown(self) -> None:
        PredevelopmentConfirmationGateTests.tearDown(self)

    def cli(self, command: str, *extra: str, expected: int = 0, fail_after: int | None = None) -> dict:
        environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        if fail_after is not None:
            environment["POMASTER_FAIL_AFTER_REPLACE"] = str(fail_after)
        completed = subprocess.run(
            [
                sys.executable, str(POMASTER_CLI), "--project-root", str(self.root),
                "--task-id", "truth-gate", "--review-range", "base..head", *extra, command,
            ],
            text=True, encoding="utf-8", errors="replace", capture_output=True, check=False,
            env=environment,
        )
        self.assertEqual(expected, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def test_prepare_is_dry_run_atomic_current_state_last_and_idempotent(self) -> None:
        preview = self.cli("prepare")
        self.assertTrue(preview["dry_run"])
        self.assertFalse((self.root / "outputs/.pomaster").exists())
        self.assertFalse((self.root / "outputs/frontend/20_verified/08_current-state.yaml").exists())

        committed = self.cli("prepare", "--confirm")
        self.assertTrue(committed["committed"])
        state_path = self.root / "outputs/frontend/20_verified/08_current-state.yaml"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertTrue(state["summary"].startswith("本轮未完成"))
        self.assertEqual(7, len(state["conditions"]))
        tracked = [
            self.root / "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml",
            self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md",
            state_path,
        ]
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in tracked]
        current = self.cli("prepare", "--confirm")
        self.assertEqual("already_current", current["decision"])
        self.assertFalse(current["committed"])
        self.assertEqual(before, [(path.read_bytes(), path.stat().st_mtime_ns) for path in tracked])

    def test_injected_failure_rolls_back_every_authoritative_output(self) -> None:
        self.cli("prepare", "--confirm")
        tracked = {
            path: path.read_bytes()
            for path in (
                self.root / "outputs/frontend/10_planned/11_predevelopment-confirmation.yaml",
                self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md",
                self.root / "outputs/frontend/20_verified/08_current-state.yaml",
            )
        }
        plan_path = self.root / "outputs/frontend/10_planned/09_implementation-plan.yaml"
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        plan["slices"][0]["goal"] = "实现订单保存并刷新详情"
        self.write(plan_path, plan)
        failed = self.cli("prepare", "--confirm", expected=1, fail_after=0)
        self.assertFalse(failed["committed"])
        self.assertEqual(tracked, {path: path.read_bytes() for path in tracked})
        recovered = self.cli("recover", "--confirm")
        self.assertEqual("nothing_to_recover", recovered["decision"])

    def test_confirm_rejects_post_plan_target_drift_with_stable_content_conflict(self) -> None:
        event_relative = "outputs/audit/maintenance-events/ME-CAS.yaml"
        state_relative = "outputs/audit/maintenance-current-state.yaml"
        event_target = self.root / event_relative
        event_target.parent.mkdir(parents=True, exist_ok=True)
        original_lock = __import__("pomaster_transaction")._lock

        def mutate_before_lock(root: Path):
            event_target.write_bytes(b"concurrent-writer\n")
            return original_lock(root)

        with mock.patch("pomaster_transaction._lock", side_effect=mutate_before_lock):
            with self.assertRaises(MaintenanceError) as captured:
                commit(
                    self.root,
                    task_id="TASK-CAS",
                    review_range="base..head",
                    payloads={
                        event_relative: b"planned-event\n",
                        state_relative: b"planned-state\n",
                    },
                    source_generation_sha256="a" * 64,
                    read_set_sha256={event_relative: None},
                )

        error = captured.exception.as_dict()
        self.assertEqual("MAINTAIN_CONTENT_CONFLICT", error["code"])
        self.assertEqual("artifact_sha256", error["hash_type"])
        self.assertEqual(event_relative, error["conflict_object"])
        self.assertTrue(error["retryable"])
        self.assertEqual(b"concurrent-writer\n", event_target.read_bytes())
        self.assertFalse((self.root / state_relative).exists())

    def test_status_recomputes_current_matrix_instead_of_trusting_old_passed_state(self) -> None:
        self.cli("prepare", "--confirm")
        matrix_path = self.root / "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml"
        matrix_path.write_bytes(matrix_path.read_bytes() + b" ")
        status = self.cli("status")
        self.assertEqual("stale", status["decision"])
        current = status["current_state"]
        condition = next(item for item in current["conditions"] if item["id"] == "backend_responsibility_coverage")
        self.assertEqual("blocked", condition["state"])
        self.assertIn("stale", json.dumps(condition, ensure_ascii=False))

    def test_prepare_writes_governance_factsources_in_same_transaction(self) -> None:
        """pomaster prepare --confirm must produce the five planner-gate governance
        factsources alongside the matrix/confirmation/current-state, closing the
        'no producer' gap so the gate is no longer fail-closed on missing artifacts."""
        preview = self.cli("prepare")
        gov_names = (
            "component-selection-register.yaml", "architecture-constraints.yaml",
            "state-ownership-matrix.yaml", "vendor-adapter-registry.yaml",
            "migration-ledger.yaml",
        )
        gov_paths = {f"outputs/frontend/10_planned/{name}" for name in gov_names}
        self.assertTrue(gov_paths.issubset(set(preview["changed_outputs"])), preview["changed_outputs"])
        # dry-run writes nothing
        self.assertFalse(any((self.root / "outputs/frontend/10_planned" / name).exists() for name in gov_names))

        committed = self.cli("prepare", "--confirm")
        self.assertTrue(committed["committed"])
        for name in gov_names:
            path = self.root / "outputs/frontend/10_planned" / name
            self.assertTrue(path.is_file(), name)
            doc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(self.blueprint_sha, doc["blueprint_sha256"], name)
        # re-run is byte-identical (no rewrite, mtime preserved)
        before = {name: (self.root / "outputs/frontend/10_planned" / name).read_bytes() for name in gov_names}
        self.cli("prepare", "--confirm")
        after = {name: (self.root / "outputs/frontend/10_planned" / name).read_bytes() for name in gov_names}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
