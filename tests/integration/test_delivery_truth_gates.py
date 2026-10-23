from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import traceback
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
                "wording_digest": item["wording_digest"],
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
            "schema_version": 4,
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

    _PARTIAL_ROUTE = """export function Orders() {
  return <main>
    <h1>订单维护</h1>
    <div role="status">已保存全部订单</div>
    <button>保存订单</button>
  </main>;
}
"""

    def _adjudicated_entry(self, item: dict) -> dict:
        return {
            "id": item["id"],
            "wording_digest": item["wording_digest"],
            "semantic_class": "business-action" if item["surface"] == "button" else "business-guidance",
            "claim_kind": "none",
            "authority_class": "business-content-owner",
            "data_origin": "static-copy",
            "origin_refs": ["DECISION-ORDER-COPY"],
            "evidence_refs": ["EVIDENCE-ORDER-COPY-REVIEW"],
            "isolation_evidence": [],
            "completion_evidence": None,
        }

    def test_absent_content_evidence_blocks_every_item_with_candidate_reasons(self) -> None:
        (self.root / self.route).write_text(self._PARTIAL_ROUTE, encoding="utf-8")
        report = self.cli(
            "scan", "--task-id", "truth-absent", "--review-range", "base..head",
            "--repository-revision", "rev-absent", "--route-entry", self.route,
            expected=1,
        )
        items = report["document"]["items"]
        self.assertEqual(3, len(items))
        blockers = {(item["code"], item["object"]) for item in report["blockers"]}
        for item in items:
            self.assertIn(("CONTENT-EVIDENCE-MISSING", item["id"]), blockers)
            self.assertEqual("discovered", item["evidence_state"])
            for reason in item["candidate_reasons"]:
                self.assertIn((reason, item["id"]), blockers)
        pending = next(item for item in items if item["surface"] == "live-region")
        self.assertEqual(["COMPLETION-EVIDENCE-REQUIRED"], pending["candidate_reasons"])
        self.assertEqual("blocked", report["document"]["coverage"]["coverage_state"])
        self.assertEqual("failed", report["document"]["evidence_state"])

    def test_partial_content_evidence_blocks_per_item_instead_of_aborting(self) -> None:
        (self.root / self.route).write_text(self._PARTIAL_ROUTE, encoding="utf-8")
        preview = self.cli(
            "scan", "--task-id", "truth-partial", "--review-range", "base..head",
            "--repository-revision", "rev-partial", "--route-entry", self.route,
            expected=1,
        )
        items = preview["document"]["items"]
        self.assertEqual(3, len(items))
        pending = next(item for item in items if item["surface"] == "live-region")
        adjudicated = [item for item in items if item["id"] != pending["id"]]
        self.assertEqual(["COMPLETION-EVIDENCE-REQUIRED"], pending["candidate_reasons"])

        evidence = self.root / "partial-content-evidence.yaml"
        self.write(evidence, {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-partial", "review_range": "base..head",
            "repository_revision": "rev-partial",
            "items": [self._adjudicated_entry(item) for item in adjudicated],
        })
        report = self.cli(
            "--confirm", "scan", "--task-id", "truth-partial", "--review-range", "base..head",
            "--repository-revision", "rev-partial", "--route-entry", self.route,
            "--evidence", str(evidence),
            expected=1,
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
        self.assertNotIn("content evidence set mismatch", payload)

        blockers = {(item["code"], item["object"]) for item in report["blockers"]}
        self.assertIn(("CONTENT-EVIDENCE-MISSING", pending["id"]), blockers)
        self.assertIn(("COMPLETION-EVIDENCE-REQUIRED", pending["id"]), blockers)
        for item in adjudicated:
            self.assertNotIn(("CONTENT-EVIDENCE-MISSING", item["id"]), blockers)

        document = report["document"]
        by_id = {item["id"]: item for item in document["items"]}
        self.assertEqual("discovered", by_id[pending["id"]]["evidence_state"])
        self.assertEqual("unknown", by_id[pending["id"]]["semantic_class"])
        self.assertEqual([], by_id[pending["id"]]["evidence_refs"])
        for item in adjudicated:
            self.assertEqual("verified", by_id[item["id"]]["evidence_state"])
            self.assertEqual(["EVIDENCE-ORDER-COPY-REVIEW"], by_id[item["id"]]["evidence_refs"])
            self.assertEqual("business-content-owner", by_id[item["id"]]["authority_class"])

        self.assertEqual("blocked", document["coverage"]["coverage_state"])
        self.assertEqual("failed", document["evidence_state"])
        self.assertFalse(report["ok"])
        self.assertEqual([], report["changed_outputs"])
        self.assertFalse((self.root / "outputs/frontend/20_verified/07_ui-content-truth-map.yaml").exists())

    def test_orphan_content_evidence_still_aborts_without_reporting_missing(self) -> None:
        (self.root / self.route).write_text(self._PARTIAL_ROUTE, encoding="utf-8")
        preview = self.cli(
            "scan", "--task-id", "truth-orphan", "--review-range", "base..head",
            "--repository-revision", "rev-orphan", "--route-entry", self.route,
            expected=1,
        )
        entries = [self._adjudicated_entry(item) for item in preview["document"]["items"]]
        orphan_id = "CONTENT-FFFFFFFFFFFFFFFFFFFF"
        orphan_entry = dict(entries[0], id=orphan_id)
        evidence = self.root / "orphan-content-evidence.yaml"
        self.write(evidence, {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-orphan", "review_range": "base..head",
            "repository_revision": "rev-orphan",
            "items": [*entries, orphan_entry],
        })
        report = self.cli(
            "scan", "--task-id", "truth-orphan", "--review-range", "base..head",
            "--repository-revision", "rev-orphan", "--route-entry", self.route,
            "--evidence", str(evidence),
            expected=1,
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertIn("UI-CONTENT-TRUTH-FAILED", payload)
        self.assertIn("content evidence set mismatch", payload)
        self.assertIn(orphan_id, payload)
        self.assertNotIn("missing=", payload)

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
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-vue",
            "review_range": "base..head",
            "repository_revision": "rev-vue",
            "items": [{
                "id": item["id"],
                "wording_digest": item["wording_digest"],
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


class ScriptContentTruthTests(unittest.TestCase):
    """User-visible copy that lives in script config, not in render markup.

    `columnDefs`-style UI (AG Grid, tables, chart/route/menu tables) carries the
    densest business terminology of a project and never appears in `<template>`
    or JSX. Before this change all three extraction paths assumed the opposite,
    so such copy entered `coverage.scanned_file_count` but produced zero items.
    """

    write = staticmethod(UiContentTruthGateTests.write)
    cli = UiContentTruthGateTests.cli

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "src/routes").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def source(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def scan(self, entry: str, revision: str, *extra: str, expected: int = 1) -> dict:
        return self.cli(
            "scan", "--task-id", "truth-script", "--review-range", "base..head",
            "--repository-revision", revision, "--route-entry", entry, *extra,
            expected=expected,
        )

    @staticmethod
    def texts(report: dict) -> set[str | None]:
        return {item.get("normalized_text") for item in report["document"]["items"]}

    _THIN_VUE_PAGE = """<template>
  <main><MasterEditableGrid :columns="columnDefs" /></main>
</template>
<script setup lang="ts">
const columnDefs = [
  { field: 'recordNo', headerName: '记录编号' },
  { field: 'partNumber', headerName: '零件号' },
  { field: 'vsiUnitPrice', headerName: '单件VSI A价' },
  { field: 'vsiVehiclePrice', headerName: '整车VSI A价' },
]
</script>
"""

    def test_vue_thin_template_still_exposes_every_script_column_header(self) -> None:
        self.source("src/routes/CalcVehicleParts.vue", self._THIN_VUE_PAGE)
        report = self.scan("src/routes/CalcVehicleParts.vue", "rev-thin-vue")
        document = report["document"]
        # The template contributes no content sink at all: one custom element,
        # no text run, no content attribute. Every item below comes from script.
        self.assertEqual(4, len(document["items"]))
        self.assertEqual(
            {"记录编号", "零件号", "单件VSI A价", "整车VSI A价"},
            self.texts(report),
        )
        self.assertEqual({"script-config"}, {item["surface"] for item in document["items"]})
        self.assertEqual("vue3-sfc", document["extractor_profile"]["framework"])

    def test_vue_script_slots_are_readable_and_keyed_by_a_sibling_field(self) -> None:
        self.source("src/routes/CalcVehicleParts.vue", self._THIN_VUE_PAGE)
        report = self.scan("src/routes/CalcVehicleParts.vue", "rev-slot-vue")
        slots = {
            item["normalized_text"]: item["coordinate"]["ast_slot"]
            for item in report["document"]["items"]
        }
        self.assertEqual(
            "script[setup]/columnDefs[field=partNumber]/headerName",
            slots["零件号"],
        )

    def test_script_stable_ids_survive_array_insertion_and_reordering(self) -> None:
        """R6: index-based slots would orphan every later item on a routine edit.

        `apply_evidence` still raises on orphan evidence, so an ID that shifts
        when a column is inserted at the head of `columnDefs` would turn a
        one-line edit into a hard scan abort.
        """
        page = self.source("src/routes/CalcVehicleParts.vue", self._THIN_VUE_PAGE)
        before = {
            item["normalized_text"]: item["id"]
            for item in self.scan("src/routes/CalcVehicleParts.vue", "rev-order-1")["document"]["items"]
        }

        page.write_text(
            self._THIN_VUE_PAGE
            .replace(
                "  { field: 'recordNo', headerName: '记录编号' },",
                "  { field: 'sequence', headerName: '序号' },\n"
                "  { field: 'recordNo', headerName: '记录编号' },",
            )
            .replace(
                "  { field: 'vsiUnitPrice', headerName: '单件VSI A价' },\n"
                "  { field: 'vsiVehiclePrice', headerName: '整车VSI A价' },",
                "  { field: 'vsiVehiclePrice', headerName: '整车VSI A价' },\n"
                "  { field: 'vsiUnitPrice', headerName: '单件VSI A价' },",
            ),
            encoding="utf-8", newline="\n",
        )
        after = {
            item["normalized_text"]: item["id"]
            for item in self.scan("src/routes/CalcVehicleParts.vue", "rev-order-2")["document"]["items"]
        }
        self.assertEqual("序号", next(text for text in after if text not in before))
        for text, item_id in before.items():
            self.assertEqual(item_id, after[text], text)

    def test_script_stable_ids_survive_a_comment_added_inside_the_array(self) -> None:
        """R6, second-order: tree-sitter reports a comment as a *named* child.

        Annotating a column array is a routine one-line edit. If the comment
        counts as an element it both disqualifies the array from sibling-key
        naming and shifts every index, so every previously adjudicated ID
        vanishes and reappears as `orphan` evidence — a hard scan abort from a
        comment.
        """
        page = self.source("src/routes/CalcVehicleParts.vue", self._THIN_VUE_PAGE)
        before = {
            item["normalized_text"]: (item["id"], item["coordinate"]["ast_slot"])
            for item in self.scan("src/routes/CalcVehicleParts.vue", "rev-comment-1")["document"]["items"]
        }
        page.write_text(
            self._THIN_VUE_PAGE.replace(
                "const columnDefs = [\n",
                "const columnDefs = [\n  // 成本核算列口径\n",
            ).replace(
                "  { field: 'vsiUnitPrice',",
                "  /* 单件与整车只差一个乘数量 */\n  { field: 'vsiUnitPrice',",
            ),
            encoding="utf-8", newline="\n",
        )
        after = {
            item["normalized_text"]: (item["id"], item["coordinate"]["ast_slot"])
            for item in self.scan("src/routes/CalcVehicleParts.vue", "rev-comment-2")["document"]["items"]
        }
        self.assertEqual(before, after)
        self.assertIn("script[setup]/columnDefs[field=partNumber]/headerName", {slot for _, slot in after.values()})

    _PAGE = "src/routes/CalcVehicleParts.vue"
    _TARGET = "outputs/frontend/20_verified/07_ui-content-truth-map.yaml"
    # Same column shape as `_THIN_VUE_PAGE`, without the custom grid element:
    # `COMPONENT-CONTENT-ADAPTER-REQUIRED` would keep that page permanently
    # blocked, and these tests need a map that legitimately reaches `complete`
    # before anything is reworded.
    _WORDING_PAGE = """<template><main><h1>整车成本台账</h1></main></template>
<script setup lang="ts">
const columnDefs = [
  { field: 'partNumber', headerName: '零件号' },
  { field: 'vsiUnitPrice', headerName: '单件VSI A价' },
  { field: 'vsiVehiclePrice', headerName: '整车VSI A价' },
]
</script>
"""
    _REWORDED_VEHICLE_PRICE = _WORDING_PAGE.replace(
        "{ field: 'vsiUnitPrice', headerName: '单件VSI A价' },",
        "{ field: 'vsiUnitPrice', headerName: '整车VSI A价' },",
    )
    _UNIT_PRICE_SLOT = "script[setup]/columnDefs[field=vsiUnitPrice]/headerName"

    def confirm(self, entry: str, revision: str, *extra: str, expected: int = 0) -> dict:
        return self.cli(
            "--confirm", "scan", "--task-id", "truth-script", "--review-range", "base..head",
            "--repository-revision", revision, "--route-entry", entry, *extra,
            expected=expected,
        )

    def adjudicate(
        self, items: list[dict], revision: str, *,
        name: str = "wording-evidence.yaml", schema_version: int = 4, record_wording: bool = True,
    ) -> Path:
        entries = []
        for item in items:
            entry = {
                "id": item["id"],
                "semantic_class": "business-fact",
                "claim_kind": "none",
                "authority_class": "bp-baseline",
                "data_origin": "static-copy",
                "origin_refs": ["DECISION-LEDGER-COPY"],
                "evidence_refs": ["EVIDENCE-LEDGER-COPY-REVIEW"],
                "isolation_evidence": [],
                "completion_evidence": None,
            }
            if record_wording:
                entry["wording_digest"] = item["wording_digest"]
            entries.append(entry)
        path = self.root / name
        self.write(path, {
            "schema_version": schema_version,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-script", "review_range": "base..head",
            "repository_revision": revision,
            "items": entries,
        })
        return path

    def test_rewording_a_stable_slot_re_enters_discovered_and_blocks(self) -> None:
        """The slot survives the rewrite (R6); the adjudication must not.

        `单件VSI A价` -> `整车VSI A价` keeps the sibling key `vsiUnitPrice`, so it
        keeps the slot, the stable ID and every field the evidence overlay is
        keyed on. One character moved the business meaning by a multiplier, so the
        item has to go back through review instead of inheriting `bp-baseline`.
        """
        page = self.source(self._PAGE, self._WORDING_PAGE)
        items = self.scan(self._PAGE, "rev-wording")["document"]["items"]
        before = next(item for item in items if item["coordinate"]["ast_slot"] == self._UNIT_PRICE_SLOT)
        self.assertEqual("单件VSI A价", before["normalized_text"])
        evidence = self.adjudicate(items, "rev-wording")
        confirmed = self.confirm(self._PAGE, "rev-wording", "--evidence", str(evidence))
        self.assertEqual("complete", confirmed["coverage_state"])
        target = self.root / self._TARGET
        persisted = target.read_bytes()

        page.write_text(self._REWORDED_VEHICLE_PRICE, encoding="utf-8", newline="\n")
        report = self.confirm(self._PAGE, "rev-wording", "--evidence", str(evidence), expected=1)
        payload = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
        after = {item["coordinate"]["ast_slot"]: item for item in report["document"]["items"]}
        reworded = after[self._UNIT_PRICE_SLOT]
        # R6 still holds: the slot and therefore the ID are copy-insensitive.
        self.assertEqual(before["id"], reworded["id"])
        self.assertEqual("整车VSI A价", reworded["normalized_text"])
        self.assertNotEqual(before["wording_digest"], reworded["wording_digest"])
        blockers = {(item["code"], item["object"]) for item in report["blockers"]}
        self.assertIn(("CONTENT-EVIDENCE-WORDING-STALE", before["id"]), blockers)
        self.assertEqual("discovered", reworded["evidence_state"])
        self.assertEqual("unknown", reworded["authority_class"])
        self.assertEqual([], reworded["evidence_refs"])
        # Scoped per item, so this is not a blanket invalidation: every column
        # whose wording did not move keeps its adjudication.
        for slot, item in after.items():
            if slot == self._UNIT_PRICE_SLOT:
                continue
            self.assertEqual("verified", item["evidence_state"], slot)
            self.assertEqual("bp-baseline", item["authority_class"], slot)
        self.assertEqual("blocked", report["document"]["coverage"]["coverage_state"])
        self.assertEqual("failed", report["document"]["evidence_state"])
        self.assertEqual([], report["changed_outputs"])
        self.assertEqual(persisted, target.read_bytes())
        self.assertIn("单件VSI A价", target.read_text(encoding="utf-8"))

    def test_previous_adjudication_is_not_reused_across_a_rewording(self) -> None:
        """Root maintenance reuses the previous map when no
        `--frontend-content-evidence` is given: `pomaster.py` builds the overlay
        from `_evidence_projection(previous_content)`. That reuse is keyed on the
        stable ID, so without the wording dimension a rewrite silently inherits
        the previous `authority_class` with zero blockers.
        """
        import argparse

        import scan_ui_content_truth as scanner

        page = self.source(self._PAGE, self._WORDING_PAGE)
        items = self.scan(self._PAGE, "rev-reuse")["document"]["items"]
        evidence = self.adjudicate(items, "rev-reuse")
        self.confirm(self._PAGE, "rev-reuse", "--evidence", str(evidence))
        target = self.root / self._TARGET
        persisted = json.loads(target.read_text(encoding="utf-8"))
        stale_id = next(
            item["id"] for item in persisted["items"]
            if item["coordinate"]["ast_slot"] == self._UNIT_PRICE_SLOT
        )
        args = argparse.Namespace(
            project_root=self.root, task_id="truth-script", review_range="base..head",
            repository_revision="rev-reuse", route_entry=[self._PAGE], evidence=None,
        )
        projection = scanner._evidence_projection(persisted)
        self.assertEqual(4, projection["schema_version"])

        # Control, so the refusal below cannot be a blanket one: unchanged
        # sources still reuse the previous adjudication.
        reused = scanner.build_document(args, evidence_document=projection)
        self.assertEqual("verified", reused["evidence_state"])
        self.assertEqual([], reused["blockers"])

        # A map written before `wording_digest` existed still projects the
        # wording it was adjudicated against, so no consumer has to re-author an
        # evidence file just to keep the reuse path working.
        legacy = json.loads(target.read_text(encoding="utf-8"))
        for item in legacy["items"]:
            item.pop("wording_digest")
        legacy_reuse = scanner.build_document(
            args, evidence_document=scanner._evidence_projection(legacy),
        )
        self.assertEqual("verified", legacy_reuse["evidence_state"])
        self.assertEqual([], legacy_reuse["blockers"])

        page.write_text(self._REWORDED_VEHICLE_PRICE, encoding="utf-8", newline="\n")
        blocked = scanner.build_document(args, evidence_document=projection)
        self.assertEqual("failed", blocked["evidence_state"])
        self.assertEqual("blocked", blocked["coverage"]["coverage_state"])
        self.assertIn(
            ("CONTENT-EVIDENCE-WORDING-STALE", stale_id),
            {(item["code"], item["object"]) for item in blocked["blockers"]},
        )
        self.assertEqual(
            [stale_id],
            [item["id"] for item in blocked["items"] if item["evidence_state"] == "discovered"],
        )

    def test_evidence_without_a_recorded_wording_blocks_each_item(self) -> None:
        """D1 shape for the migration: an overlay that never recorded which
        wording it adjudicated is un-reviewed debt. It enumerates per item and
        stays actionable, rather than aborting the scan or passing silently.
        """
        self.source(self._PAGE, self._WORDING_PAGE)
        items = self.scan(self._PAGE, "rev-unrecorded")["document"]["items"]
        for schema_version in (3, 4):
            with self.subTest(schema_version=schema_version):
                evidence = self.adjudicate(
                    items, "rev-unrecorded", name=f"unrecorded-{schema_version}.yaml",
                    schema_version=schema_version, record_wording=False,
                )
                report = self.scan(self._PAGE, "rev-unrecorded", "--evidence", str(evidence))
                payload = json.dumps(report, ensure_ascii=False)
                self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
                self.assertNotIn("wrong schema/document_type", payload)
                blockers = {(item["code"], item["object"]) for item in report["blockers"]}
                for item in report["document"]["items"]:
                    self.assertIn(("CONTENT-EVIDENCE-WORDING-UNRECORDED", item["id"]), blockers)
                    self.assertEqual("discovered", item["evidence_state"])
                    self.assertEqual("unknown", item["authority_class"])
                self.assertEqual("blocked", report["document"]["coverage"]["coverage_state"])
                self.assertEqual("failed", report["document"]["evidence_state"])

        # The version gate itself is unchanged: only 3 and 4 are readable.
        stray = self.adjudicate(items, "rev-unrecorded", name="unrecorded-5.yaml", schema_version=5)
        rejected = self.scan(self._PAGE, "rev-unrecorded", "--evidence", str(stray))
        self.assertIn("wrong schema/document_type", json.dumps(rejected, ensure_ascii=False))

        # A mistyped digest recorded no readable wording either, so it lands on
        # the same blocker rather than being read as "some other wording".
        mistyped = self.adjudicate(items, "rev-unrecorded", name="mistyped.yaml")
        value = json.loads(mistyped.read_text(encoding="utf-8"))
        value["items"][0]["wording_digest"] = "not-a-digest"
        self.write(mistyped, value)
        report = self.scan(self._PAGE, "rev-unrecorded", "--evidence", str(mistyped))
        self.assertIn(
            ("CONTENT-EVIDENCE-WORDING-UNRECORDED", value["items"][0]["id"]),
            {(item["code"], item["object"]) for item in report["blockers"]},
        )

        # Control: recording the digest is the whole migration.
        recorded = self.adjudicate(items, "rev-unrecorded", name="recorded.yaml")
        cleared = self.scan(self._PAGE, "rev-unrecorded", "--evidence", str(recorded), expected=0)
        self.assertEqual("complete", cleared["coverage_state"])
        self.assertEqual([], cleared["blockers"])

    def test_jsx_in_a_plain_javascript_file_is_extracted_not_a_parser_abort(self) -> None:
        """`.js`/`.mjs`/`.cjs` carrying JSX is mainstream React source.

        The TypeScript grammar rejects it outright, so one legacy `.js` component
        used to abort the whole scan with `CONTENT-PARSER-FAILED` — first while
        parsing imports, and since `.js` entered extraction, a second time there.
        """
        for suffix in (".js", ".mjs", ".cjs"):
            with self.subTest(suffix=suffix):
                entry = f"src/routes/Legacy{suffix.upper().lstrip('.')}{suffix}"
                self.source(
                    entry,
                    "export const Legacy = () => <div>历史页面提示</div>;\n"
                    "export const columnDefs = [{ field: 'partNumber', headerName: '零件号' }];\n",
                )
                report = self.scan(entry, f"rev-jsx{suffix}")
                payload = json.dumps(report, ensure_ascii=False)
                self.assertNotIn("CONTENT-PARSER-FAILED", payload)
                self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
                texts = self.texts(report)
                self.assertIn("历史页面提示", texts)
                self.assertIn("零件号", texts)
                surfaces = {
                    item["normalized_text"]: item["surface"]
                    for item in report["document"]["items"]
                }
                # The JSX position keeps its inferable DOM surface; only the
                # script-config value is the one a human must classify.
                self.assertEqual("body", surfaces["历史页面提示"])
                self.assertEqual("script-config", surfaces["零件号"])

    def test_typescript_files_keep_the_typescript_grammar_for_type_assertions(self) -> None:
        """`<T>expr` is why `.js` and `.ts` cannot share one grammar.

        It is valid TypeScript and rejected by the TSX grammar, so widening the
        TSX extension set must stop before `.ts`. This test fails if it does not.
        """
        entry = "src/routes/labels.ts"
        self.source(
            entry,
            "const raw: unknown = '零件号';\nexport const label = <string>raw;\n",
        )
        report = self.scan(entry, "rev-ts-assertion")
        self.assertNotIn("CONTENT-PARSER-FAILED", json.dumps(report, ensure_ascii=False))
        self.assertIn("零件号", self.texts(report))

    _TS_ROUTE_TABLE = """export const routes = [
  { path: '/vehicle-cost', title: '整车成本分析' },
  { path: '/parts-list', title: '全系零件清单' },
]
"""

    def _vue_entry_importing_route_table(self) -> str:
        self.source("src/routes/routes.ts", self._TS_ROUTE_TABLE)
        self.source(
            "src/routes/Shell.vue",
            """<template><main><h1>订单台账</h1></main></template>
<script setup lang="ts">
import { routes } from './routes'
const total = routes.length
</script>
""",
        )
        return "src/routes/Shell.vue"

    def test_pure_typescript_route_table_titles_stop_escaping_extraction(self) -> None:
        entry = self._vue_entry_importing_route_table()
        report = self.scan(entry, "rev-ts-table")
        document = report["document"]
        self.assertEqual(2, document["coverage"]["scanned_file_count"])
        self.assertIn("整车成本分析", self.texts(report))
        self.assertIn("全系零件清单", self.texts(report))
        self.assertIn(
            "src/routes/routes.ts",
            {item["coordinate"]["file_path"] for item in document["items"]},
        )
        script_items = [
            item for item in document["items"]
            if item["coordinate"]["file_path"] == "src/routes/routes.ts"
        ]
        self.assertEqual(2, len(script_items))
        self.assertEqual(
            "script/routes[path=/vehicle-cost]/title",
            next(item for item in script_items if item["normalized_text"] == "整车成本分析")["coordinate"]["ast_slot"],
        )

    def test_pure_typescript_never_participates_in_the_mixed_stack_decision(self) -> None:
        entry = self._vue_entry_importing_route_table()
        report = self.scan(entry, "rev-ts-stack")
        payload = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("CONTENT-EXTRACTOR-MIXED-STACK", payload)
        self.assertNotIn("CONTENT-EXTRACTOR-UNSUPPORTED", payload)
        self.assertEqual("vue3-sfc", report["document"]["extractor_profile"]["framework"])
        self.assertEqual(
            "CONTENT-EXTRACTOR-VUE3-TREE-SITTER",
            report["document"]["extractor_profile"]["id"],
        )

    def test_react_copy_outside_jsx_is_extracted_too(self) -> None:
        self.source(
            "src/routes/Orders.tsx",
            """const columnDefs = [
  { field: 'partNumber', headerName: '零件号' },
  { field: 'targetPrice', headerName: '整车目标A价' },
];
const MESSAGES = { emptyText: '暂无成本数据' };
export function Orders() {
  return <main><h1>成本核算</h1><OrderGrid columns={columnDefs} /></main>;
}
""",
        )
        report = self.scan("src/routes/Orders.tsx", "rev-react-script")
        document = report["document"]
        self.assertEqual("react-jsx-tsx", document["extractor_profile"]["framework"])
        self.assertTrue(
            {"零件号", "整车目标A价", "暂无成本数据", "成本核算"}.issubset(self.texts(report)),
            self.texts(report),
        )
        by_text = {item["normalized_text"]: item for item in document["items"]}
        self.assertEqual("script-config", by_text["零件号"]["surface"])
        self.assertEqual("heading", by_text["成本核算"]["surface"])
        self.assertEqual(
            "script/columnDefs[field=partNumber]/headerName",
            by_text["零件号"]["coordinate"]["ast_slot"],
        )
        self.assertEqual("script/MESSAGES/emptyText", by_text["暂无成本数据"]["coordinate"]["ast_slot"])

    def test_import_paths_selectors_and_identifier_tokens_are_not_content(self) -> None:
        self.source("src/routes/helper.ts", "export const helper = 1;\n")
        self.source(
            "src/routes/Orders.tsx",
            """import { helper } from './helper';
const layout = {
  title: '/api/orders',
  label: 'order-table__cell',
  message: 'ORDER_SAVE_FAILED',
  tooltip: 'orders.save.tooltip',
};
const columns = [{ field: 'partNumber', key: 'grid-key', headerName: '零件号' }];
export function Orders() {
  return <main><h1>订单</h1></main>;
}
""",
        )
        report = self.scan("src/routes/Orders.tsx", "rev-negative")
        texts = self.texts(report)
        self.assertTrue({"订单", "零件号"}.issubset(texts), texts)
        for noise in (
            "./helper", "/api/orders", "order-table__cell",
            "ORDER_SAVE_FAILED", "orders.save.tooltip", "grid-key", "partNumber",
        ):
            self.assertNotIn(noise, texts)

    def test_no_identifier_heuristic_can_silence_readable_non_ascii_copy(self) -> None:
        """The module's central honesty claim, machine-checked.

        Every "this is machine identity, not copy" rule is ASCII-only by
        construction so that it can never drop CJK copy. That was asserted in a
        comment while `protocol-ish` (`[a-z]+:[^\\s]*`) actually matched any
        non-whitespace, silently swallowing `'tip:请稍候'` — the same
        comment-lies-about-code failure mode as defect 01. A heuristic that
        drops readable copy is a false green; a heuristic that keeps noise is
        only an enumerable item a human clears.
        """
        self.source(
            "src/routes/Orders.tsx",
            """const config = {
  tooltip: 'tip:请稍候',
  message: 'note:必填',
  hint: 'https://example.invalid/docs',
  helperText: 'mailto:ops@example.invalid',
};
export function Orders() {
  return <main><h1>订单</h1></main>;
}
""",
        )
        texts = self.texts(self.scan("src/routes/Orders.tsx", "rev-ascii-only"))
        self.assertTrue({"tip:请稍候", "note:必填"}.issubset(texts), texts)
        for ascii_token in ("https://example.invalid/docs", "mailto:ops@example.invalid"):
            self.assertNotIn(ascii_token, texts)

    _CLEARABLE_VUE_PAGE = """<template><main><h1>订单台账</h1></main></template>
<script setup lang="ts">
const columnDefs = [{ field: 'partNumber', headerName: '零件号' }]
</script>
"""

    def test_script_surface_is_declared_uninferable_and_clears_on_adjudication(self) -> None:
        """R7: script has no DOM context, so the surface is a human decision.

        The blocker must be clearable through the evidence overlay; an
        unconditional blocker would leave a project with script copy no path to
        a complete truth map at all.
        """
        self.source("src/routes/Ledger.vue", self._CLEARABLE_VUE_PAGE)
        report = self.scan("src/routes/Ledger.vue", "rev-surface")
        items = report["document"]["items"]
        script_item = next(item for item in items if item["surface"] == "script-config")
        self.assertEqual("零件号", script_item["normalized_text"])
        self.assertIn("SCRIPT-SURFACE-NOT-INFERABLE", script_item["candidate_reasons"])
        blockers = {(item["code"], item["object"]): item["message"] for item in report["blockers"]}
        self.assertIn(("SCRIPT-SURFACE-NOT-INFERABLE", script_item["id"]), blockers)
        self.assertIn("not inferable", blockers[("SCRIPT-SURFACE-NOT-INFERABLE", script_item["id"])])
        heading = next(item for item in items if item["surface"] == "heading")
        self.assertNotIn("SCRIPT-SURFACE-NOT-INFERABLE", heading["candidate_reasons"])

        evidence = self.root / "script-evidence.yaml"
        self.write(evidence, {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-script", "review_range": "base..head",
            "repository_revision": "rev-surface",
            "items": [{
                "id": item["id"],
                "wording_digest": item["wording_digest"],
                "semantic_class": "business-fact",
                "claim_kind": "none",
                "authority_class": "business-content-owner",
                "data_origin": "static-copy",
                "origin_refs": ["DECISION-LEDGER-COPY"],
                "evidence_refs": ["EVIDENCE-LEDGER-COPY-REVIEW"],
                "isolation_evidence": [],
                "completion_evidence": None,
            } for item in items],
        })
        confirmed = self.scan(
            "src/routes/Ledger.vue", "rev-surface", "--evidence", str(evidence), expected=0,
        )
        self.assertEqual("complete", confirmed["coverage_state"])
        self.assertEqual([], confirmed["blockers"])

    def test_coverage_exposes_the_extraction_ratio_that_makes_a_blindspot_visible(self) -> None:
        entry = self._vue_entry_importing_route_table()
        coverage = self.scan(entry, "rev-ratio-1")["document"]["coverage"]
        self.assertEqual(2, coverage["scanned_file_count"])
        self.assertEqual(2, coverage["content_source_file_count"])
        self.assertEqual(1.0, coverage["content_extraction_ratio"])
        self.assertEqual([], coverage["content_silent_files"])

        self.source("src/routes/units.ts", "export const RATE = 1.25;\n")
        self.source(
            "src/routes/Shell.vue",
            """<template><main><h1>订单台账</h1></main></template>
<script setup lang="ts">
import { routes } from './routes'
import { RATE } from './units'
const total = routes.length * RATE
</script>
""",
        )
        coverage = self.scan(entry, "rev-ratio-2")["document"]["coverage"]
        self.assertEqual(3, coverage["scanned_file_count"])
        self.assertEqual(2, coverage["content_source_file_count"])
        self.assertEqual(0.6667, coverage["content_extraction_ratio"])
        self.assertEqual(["src/routes/units.ts"], coverage["content_silent_files"])

    def test_empty_evidence_item_list_blocks_per_item_instead_of_aborting(self) -> None:
        """D1 consistency: "created the file but filled nothing" == "no file".

        Both are un-adjudicated states, so both must enumerate
        `CONTENT-EVIDENCE-MISSING` rather than abort the scan.
        """
        self.source("src/routes/Ledger.vue", self._CLEARABLE_VUE_PAGE)
        preview = self.scan("src/routes/Ledger.vue", "rev-empty-evidence")
        evidence = self.root / "empty-evidence.yaml"
        self.write(evidence, {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-script", "review_range": "base..head",
            "repository_revision": "rev-empty-evidence",
            "items": [],
        })
        report = self.scan(
            "src/routes/Ledger.vue", "rev-empty-evidence", "--evidence", str(evidence),
        )
        payload = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
        self.assertNotIn("must be a non-empty object list", payload)
        blockers = {(item["code"], item["object"]) for item in report["blockers"]}
        for item in preview["document"]["items"]:
            self.assertIn(("CONTENT-EVIDENCE-MISSING", item["id"]), blockers)
            self.assertEqual("discovered", item["evidence_state"])
        self.assertEqual("blocked", report["document"]["coverage"]["coverage_state"])
        self.assertEqual("failed", report["document"]["evidence_state"])

    def test_evidence_file_without_an_items_key_is_still_a_malformed_abort(self) -> None:
        self.source("src/routes/Ledger.vue", self._CLEARABLE_VUE_PAGE)
        evidence = self.root / "malformed-evidence.yaml"
        self.write(evidence, {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-script", "review_range": "base..head",
            "repository_revision": "rev-malformed",
        })
        report = self.scan(
            "src/routes/Ledger.vue", "rev-malformed", "--evidence", str(evidence),
        )
        self.assertIn("UI-CONTENT-TRUTH-FAILED", json.dumps(report, ensure_ascii=False))

    def test_copy_in_an_unrecognised_react_prop_is_no_longer_invisible(self) -> None:
        """The reported false green: neither an item nor a blocker.

        Only `title` used to produce an item on this page. `okText`, `cancelText`
        and `description` produced none, and `<Empty />` — self-closing, with no
        recognised prop — produced no `COMPONENT-CONTENT-ADAPTER-REQUIRED` either,
        so its copy was invisible to the whole gate.
        """
        self.source(
            "src/routes/Orders.tsx",
            """export function Orders() {
  return <main>
    <h1>成本核算</h1>
    <Modal okText="确认删除" cancelText={'取消'} title="删除确认" />
    <Empty description="暂无数据" />
  </main>;
}
""",
        )
        report = self.scan("src/routes/Orders.tsx", "rev-unregistered-react")
        by_text = {item["normalized_text"]: item for item in report["document"]["items"]}
        self.assertEqual(
            {"成本核算", "删除确认", "确认删除", "取消", "暂无数据"}, set(by_text),
        )
        self.assertEqual("button", by_text["确认删除"]["surface"])
        self.assertEqual("button", by_text["取消"]["surface"])
        self.assertEqual("body", by_text["暂无数据"]["surface"])
        # The registered names keep a real surface instead of being routed
        # through the script path, which would label them `script-config` and
        # claim the surface was not inferable.
        for text in ("确认删除", "取消", "暂无数据"):
            self.assertNotIn(
                "SCRIPT-SURFACE-NOT-INFERABLE", by_text[text]["candidate_reasons"], text,
            )
        blockers = json.dumps(report["blockers"], ensure_ascii=False)
        self.assertIn("custom component Empty", blockers)

    def test_copy_in_an_unrecognised_vue_prop_is_no_longer_invisible(self) -> None:
        """Same widening on the Vue path, so neither stack looks solved alone.

        Vue already blocked a custom element carrying any prop, so this was not a
        false green there — but the copy still reached no item, which leaves it
        out of the content map and therefore out of every wording adjudication.
        """
        self.source(
            "src/routes/Page.vue",
            """<template>
  <main>
    <AEmpty description="暂无数据" />
    <AModal ok-text="确认删除" :cancel-text="cancelLabel" />
  </main>
</template>
<script setup lang="ts">
const cancelLabel = '取消'
</script>
""",
        )
        report = self.scan("src/routes/Page.vue", "rev-unregistered-vue")
        by_slot = {
            item["coordinate"]["ast_slot"]: item for item in report["document"]["items"]
        }
        literals = {
            item["normalized_text"]: item["surface"]
            for item in by_slot.values() if item["value_kind"] == "literal"
        }
        self.assertEqual("body", literals["暂无数据"])
        self.assertEqual("button", literals["确认删除"])
        # A kebab-case bound prop reaches the same registry entry as its
        # camelCase JSX spelling, and keeps its dynamic-expression value kind.
        bound = next(
            item for item in by_slot.values()
            if item["coordinate"]["ast_slot"].endswith("attribute[:cancel-text]")
        )
        self.assertEqual("button", bound["surface"])
        self.assertEqual("dynamic-expression", bound["value_kind"])

    # Two names no registry entry covers, standing in for the next prop a
    # project invents.
    _UNKNOWN_ATTRIBUTES = ("mysteryProp", "gridFooterCopy")

    def _copy_attribute_corpus(self) -> list[str]:
        import content_attribute_surfaces as registry
        import script_content_extractor as script

        return sorted(
            {*registry.ATTRIBUTE_SURFACES, *script.UI_FIELD_NAMES}
            | set(registry.SURFACE_AMBIGUOUS_ATTRIBUTES)
            | set(self._UNKNOWN_ATTRIBUTES)
        )

    def _assert_never_silent(self, report: dict, names: list[str], texts: dict[str, str]) -> None:
        import content_attribute_surfaces as registry

        items = {item["normalized_text"]: item for item in report["document"]["items"]}
        blocked = {
            name for name in names
            for blocker in report["blockers"]
            if blocker["code"] == registry.UNREGISTERED_ATTRIBUTE_CODE
            and repr(name) in blocker["message"]
        }
        for name in names:
            with self.subTest(attribute=name):
                surface = registry.surface_for(name)
                item = items.get(texts[name])
                if surface is None:
                    # Layer 2: unregistered, so it must be named in a blocker.
                    self.assertIn(name, blocked)
                else:
                    # Layer 1: registered, so it must be an item on that surface.
                    self.assertIsNotNone(item)
                    self.assertEqual(surface, item["surface"])
                # The claim this whole PR exists for: never neither.
                self.assertTrue(item is not None or name in blocked)

    def test_no_copy_bearing_react_prop_can_be_silently_invisible(self) -> None:
        """The central claim, checked over every name either layer knows.

        A registered name must produce an item on its registered surface; an
        unregistered one must produce a blocker naming it. "Neither" is the
        failure this batch exists to eliminate, so it is asserted for every name
        rather than for the two that happened to be reported.
        """
        names = self._copy_attribute_corpus()
        texts = {name: f"订单文案{index}" for index, name in enumerate(names)}
        elements = "\n".join(
            f'    <Widget{index} {name}="{texts[name]}" />'
            for index, name in enumerate(names)
        )
        self.source(
            "src/routes/Corpus.tsx",
            "export function Corpus() {\n  return <main>\n" + elements + "\n  </main>;\n}\n",
        )
        report = self.scan("src/routes/Corpus.tsx", "rev-corpus-react")
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", json.dumps(report, ensure_ascii=False))
        self._assert_never_silent(report, names, texts)

    def test_no_copy_bearing_vue_prop_can_be_silently_invisible(self) -> None:
        names = self._copy_attribute_corpus()
        texts = {name: f"订单文案{index}" for index, name in enumerate(names)}
        elements = "\n".join(
            f'    <a-widget{index} {name}="{texts[name]}" />'
            for index, name in enumerate(names)
        )
        self.source(
            "src/routes/Corpus.vue",
            "<template>\n  <main>\n" + elements + "\n  </main>\n</template>\n",
        )
        report = self.scan("src/routes/Corpus.vue", "rev-corpus-vue")
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", json.dumps(report, ensure_ascii=False))
        self._assert_never_silent(report, names, texts)

    def test_structural_props_are_still_not_treated_as_copy(self) -> None:
        """Negative control, so the two claims above are not vacuous.

        A backstop that fires on every attribute would satisfy "never neither"
        while making the gate useless. Identity-bearing attributes stay out of
        both layers even when their value is CJK, and the single definition of
        "user-visible copy" is the one the script layer already uses.
        """
        for suffix, template in (
            (
                "tsx",
                """export function Orders() {
  return <main>
    <Widget className="订单-容器" data-testid="订单表格" href="/订单" type="订单" icon="订单" />
    <Widget field="partNumber" testId="grid" style="width:1px" />
  </main>;
}
""",
            ),
            (
                "vue",
                """<template>
  <main>
    <a-widget class="订单-容器" data-testid="订单表格" href="/订单" type="订单" icon="订单" />
    <a-widget field="partNumber" style="width:1px" />
  </main>
</template>
""",
            ),
        ):
            with self.subTest(stack=suffix):
                entry = f"src/routes/Structural.{suffix}"
                self.source(entry, template)
                report = self.scan(entry, f"rev-structural-{suffix}")
                self.assertEqual([], report["document"]["items"])
                codes = {blocker["code"] for blocker in report["blockers"]}
                self.assertNotIn("UNREGISTERED-CONTENT-ATTRIBUTE", codes)

    def test_a_dynamic_vue_directive_argument_claims_no_surface(self) -> None:
        """`:[key]="x"` binds a name only known at runtime.

        The registry normalises names by dropping punctuation, so without an
        explicit guard `:[title]` would read as the `title` surface and publish an
        item claiming a position that may never render.
        """
        self.source(
            "src/routes/Dynamic.vue",
            """<template><main><div :[title]="hint">订单</div></main></template>
<script setup lang="ts">const hint = '订单说明'
const title = 'title'
</script>
""",
        )
        report = self.scan("src/routes/Dynamic.vue", "rev-dynamic-argument")
        surfaces = {item["surface"] for item in report["document"]["items"]}
        self.assertNotIn("title", surfaces)
        self.assertIn("UNSUPPORTED-VUE-DIRECTIVE", {b["code"] for b in report["blockers"]})

    def test_jsx_in_a_javascript_module_inside_a_vue_closure_is_not_an_abort(self) -> None:
        """`.js` with JSX aborted the whole scan when the closure was a Vue one.

        The React adapter had already moved onto the TSX grammar, but the Vue
        adapter parsed pure script modules through its own TypeScript path, so
        `CONTENT-PARSER-FAILED: ERROR@src/routes/legacy.js:1:1` still killed the
        scan. Parsing it is only half the fix: the Vue adapter has no JSX visitor,
        so the markup copy it cannot see has to be fail-closed rather than
        silently skipped.
        """
        for suffix in (".js", ".mjs", ".cjs"):
            with self.subTest(suffix=suffix):
                module = f"src/routes/legacy{suffix.lstrip('.')}{suffix}"
                self.source(
                    module,
                    "export const Legacy = () => <div>历史页面提示</div>;\n"
                    "export const columnDefs = [{ field: 'partNumber', headerName: '零件号' }];\n",
                )
                self.source(
                    "src/routes/Shell.vue",
                    "<template><main><h1>订单台账</h1></main></template>\n"
                    '<script setup lang="ts">\n'
                    f"import {{ Legacy }} from './legacy{suffix.lstrip('.')}'\n"
                    "const view = Legacy\n"
                    "</script>\n",
                )
                report = self.scan("src/routes/Shell.vue", f"rev-vue-jsx{suffix}")
                payload = json.dumps(report, ensure_ascii=False)
                self.assertNotIn("CONTENT-PARSER-FAILED", payload)
                self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
                self.assertEqual("vue3-sfc", report["document"]["extractor_profile"]["framework"])
                texts = self.texts(report)
                self.assertIn("零件号", texts)
                self.assertIn("订单台账", texts)
                # No render adapter covers the JSX markup here, so it must block
                # instead of passing as scanned-and-empty.
                self.assertNotIn("历史页面提示", texts)
                self.assertIn(
                    ("UNRESOLVED-RENDER-BOUNDARY", module),
                    {(blocker["code"], blocker["object"]) for blocker in report["blockers"]},
                )
                self.assertIn(module, report["document"]["coverage"]["unresolved_render_boundaries"])

    def test_typescript_keeps_its_grammar_in_a_vue_closure_and_in_an_sfc(self) -> None:
        """`<T>expr` is the one construct TSX rejects and TypeScript accepts.

        Re-probed against the pinned tree-sitter-typescript==0.23.2 over 63 JSX,
        plain-JS and TypeScript-only snippets: the angle-bracket type assertion
        is the only divergence, which is why widening the TSX suffixes must stop
        before `.ts` and before every SFC `<script>` block.
        """
        self.source(
            "src/routes/labels.ts",
            "const raw: unknown = '零件号';\nexport const label = <string>raw;\n",
        )
        self.source(
            "src/routes/Assert.vue",
            """<template><main><h1>订单台账</h1></main></template>
<script setup lang="ts">
import { label } from './labels'
const raw: unknown = '整车成本'
const heading = <string>raw
const shown = label + heading
</script>
""",
        )
        report = self.scan("src/routes/Assert.vue", "rev-vue-type-assertion")
        payload = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("CONTENT-PARSER-FAILED", payload)
        self.assertNotIn("UI-CONTENT-TRUTH-FAILED", payload)
        texts = self.texts(report)
        self.assertIn("零件号", texts)
        self.assertIn("整车成本", texts)


class ContentAttributeRegistryTests(unittest.TestCase):
    """The registry's own invariants, machine-checked rather than restated.

    Widening the recognised attribute names is only safe while three claims hold:
    the seven names that existed before the registry keep their surfaces, no
    registered name invents a surface value downstream consumers have never seen,
    and the two layers of the design (registered surface / fail-closed backstop)
    between them account for every name the script layer already calls copy.
    """

    # The mapping both adapters carried before `content_attribute_surfaces`
    # existed, spelled exactly as it was written then. Hardcoded here rather than
    # imported, so this is an independent record and not a tautology.
    _LEGACY_ATTRIBUTE_SURFACES = {
        "title": "title",
        "placeholder": "placeholder",
        "alt": "alt",
        "aria-label": "aria-label",
        "aria-description": "aria-description",
        "aria-labelledby": "aria-reference",
        "aria-describedby": "aria-reference",
    }

    def test_the_seven_legacy_attribute_surfaces_are_unchanged(self) -> None:
        import content_attribute_surfaces as registry

        for name, surface in self._LEGACY_ATTRIBUTE_SURFACES.items():
            with self.subTest(attribute=name):
                self.assertEqual(surface, registry.surface_for(name))

    def test_no_registered_name_invents_a_new_surface_value(self) -> None:
        import content_attribute_surfaces as registry
        import react_content_adapter as react
        import vue_content_adapter as vue

        # Both adapters must agree on the element vocabulary too: the batch's own
        # lesson is that fixing one stack and leaving the other makes the other
        # look solved.
        self.assertEqual(react.TEXT_SURFACES, vue.TEXT_SURFACES)
        known = set(react.TEXT_SURFACES.values()) | set(self._LEGACY_ATTRIBUTE_SURFACES.values())
        self.assertEqual(set(), set(registry.ATTRIBUTE_SURFACES.values()) - known)

    def test_every_registry_key_is_already_normalized(self) -> None:
        import content_attribute_surfaces as registry

        # An unnormalized key is dead weight that `surface_for` can never reach,
        # and a duplicate spelling of a key would be silently dropped by the dict
        # literal.
        for key in registry.ATTRIBUTE_SURFACES:
            with self.subTest(key=key):
                self.assertEqual(key, registry.normalize(key))
        self.assertEqual(
            set(),
            set(registry.ATTRIBUTE_SURFACES) & {
                registry.normalize(name) for name in registry.SURFACE_AMBIGUOUS_ATTRIBUTES
            },
        )

    def test_every_copy_bearing_field_name_reaches_one_of_the_two_layers(self) -> None:
        """A name cannot be copy for the script layer and unknown to the render layer.

        `UI_FIELD_NAMES` is the script layer's answer to "does this name carry
        copy even when the value is plain ASCII". Anything in it must therefore
        either have a registered render surface or be explicitly routed to the
        fail-closed backstop; otherwise adding a name to one layer silently
        leaves the other blind, which is how this whole defect class started.
        """
        import content_attribute_surfaces as registry
        import script_content_extractor as script

        accounted = set(registry.ATTRIBUTE_SURFACES) | {
            registry.normalize(name) for name in registry.SURFACE_AMBIGUOUS_ATTRIBUTES
        }
        missing = sorted(
            name for name in script.UI_FIELD_NAMES if registry.normalize(name) not in accounted
        )
        self.assertEqual([], missing)

    @staticmethod
    def _local_import_closure(entry: Path) -> set[str]:
        import ast

        seen: set[str] = set()
        queue = [entry]
        while queue:
            path = queue.pop()
            if path.name in seen:
                continue
            seen.add(path.name)
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module]
                for name in names:
                    candidate = entry.parent / f"{name}.py"
                    if candidate.is_file():
                        queue.append(candidate)
        return seen

    def test_adapter_digest_covers_every_local_module_it_imports(self) -> None:
        """`adapter_sha256` claims to digest everything that decides extraction.

        The claim was already wrong once, when the shared script path moved into
        its own module and the digest kept hashing the adapter alone. It is now
        derived from `_EXTRACTION_MODULES`, so the way it rots again is a fourth
        module joining the import closure without joining the tuple. That is the
        thing worth checking, not the sentence in the docstring.
        """
        import hashlib

        import react_content_adapter as react
        import vue_content_adapter as vue

        for adapter in (react, vue):
            with self.subTest(adapter=adapter.ADAPTER_ID):
                entry = Path(adapter.__file__)
                closure = self._local_import_closure(entry) - {entry.name}
                declared = {Path(module.__file__).name for module in adapter._EXTRACTION_MODULES}
                self.assertEqual(closure, declared)
                expected = hashlib.sha256(entry.read_bytes())
                for module in adapter._EXTRACTION_MODULES:
                    expected.update(Path(module.__file__).read_bytes())
                self.assertEqual(expected.hexdigest(), adapter.adapter_sha256())

    def test_both_adapters_choose_the_same_grammar_for_a_pure_script_file(self) -> None:
        """One pure script module, one grammar, whichever closure reaches it.

        A `.js` module is parsed by the React adapter for imports and by the Vue
        adapter for content when the closure is a Vue one. Two different grammar
        choices for the same file is how `.js` kept aborting inside a Vue closure
        after the React path had already been fixed.
        """
        import react_content_adapter as react
        import scan_ui_content_truth as scanner
        import vue_content_adapter as vue

        self.assertEqual(scanner.PURE_SCRIPT_EXTENSIONS, vue.SCRIPT_FILE_SUFFIXES)
        for suffix in sorted(scanner.PURE_SCRIPT_EXTENSIONS):
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    suffix in react.TSX_GRAMMAR_EXTENSIONS,
                    suffix in vue.SCRIPT_TSX_SUFFIXES,
                )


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

    def test_readiness_fallback_is_unassessed(self) -> None:
        """P3-5 (PM-GATE-03): without a consistency report, unknown dimensions are UNASSESSED."""
        from delivery_truth_contract import _derive_readiness_dimensions  # noqa: PLC0415

        dimensions = {item["id"]: item for item in _derive_readiness_dimensions(self.root, self.blueprint_sha)}
        for identity in ("component", "state", "data_api", "runtime", "quality"):
            with self.subTest(dimension=identity):
                self.assertEqual("UNASSESSED", dimensions[identity]["status"])
                self.assertEqual("UNASSESSED", dimensions[identity]["readiness_state"])
                self.assertTrue(any("compile_frontend_readiness.py" in item for item in dimensions[identity]["blockers"]))
        self.assertEqual("UNASSESSED", dimensions["consistency"]["status"])
        # O8: UNASSESSED warns, it does not block P2 -- the confirmation still builds.
        self.confirmation_cli("--confirm")
        markdown = (self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("UNASSESSED", markdown)
        self.assertIn("compile_frontend_readiness.py", markdown)

    def test_delivery_without_slices_unassessed(self) -> None:
        from delivery_truth_contract import _derive_readiness_dimensions  # noqa: PLC0415

        plan_path = self.root / "outputs/frontend/10_planned/09_implementation-plan.yaml"
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        plan["slices"] = []
        self.write(plan_path, plan)
        dimensions = {item["id"]: item for item in _derive_readiness_dimensions(self.root, self.blueprint_sha)}
        self.assertEqual("UNASSESSED", dimensions["delivery"]["status"])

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

    # --- P2-6 (PM-GATE-02): authorization semantics vs progress data -------

    def _authorize(self, schema_version: int = 4) -> dict:
        from delivery_truth_contract import build_p2_authorization_receipt, pretty_bytes
        self.confirmation_cli("--confirm")
        receipt = build_p2_authorization_receipt(
            self.root, task_id="truth-gate", actor="product-owner",
            authorized_at="2026-07-20T09:00:00+08:00", expires_at="2026-07-21T09:00:00+08:00",
            hard_spec_context={"digest": "b" * 64, "semantic_ids": ["universal:state"]},
            backend_attestation=None, schema_version=schema_version,
        )
        receipt_path = self.root / "outputs/frontend/10_planned/authorizations/truth-gate.p2.yaml"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_bytes(pretty_bytes(receipt))
        return receipt

    def _mark_slice_implemented(self) -> None:
        path = self.root / "outputs/frontend/10_planned/09_implementation-plan.yaml"
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["slices"][0]["status"] = "implemented"
        self.write(path, plan)

    def test_slice_marked_implemented_keeps_p2_authorized(self) -> None:
        from delivery_truth_contract import verify_current_p2_authorization
        receipt = self._authorize()
        self.assertEqual(4, receipt["schema_version"])
        self.assertIn("authorization_sha256", receipt["confirmation_binding"])
        self.assertIn("confirmation_artifact_sha256", receipt["advisory_bindings"])
        self._mark_slice_implemented()
        verify_current_p2_authorization(self.root, "truth-gate")
        # Refreshing the confirmation rewrites its bytes and progress, not its authorization.
        self.confirmation_cli("--confirm")
        verify_current_p2_authorization(self.root, "truth-gate")

    def test_scope_or_responsibility_change_still_stale(self) -> None:
        from delivery_truth_contract import verify_current_p2_authorization
        self._authorize()
        uiux_path = self.root / "outputs/frontend/10_planned/08_uiux-functional-spec.yaml"
        original = uiux_path.read_bytes()
        uiux = json.loads(original.decode("utf-8"))
        uiux["page_contracts"][0]["primary_actions"] = {"status": "ready", "value": ["提交订单"]}
        self.write(uiux_path, uiux)
        with self.assertRaisesRegex(Exception, "stale"):
            verify_current_p2_authorization(self.root, "truth-gate")
        uiux_path.write_bytes(original)
        verify_current_p2_authorization(self.root, "truth-gate")

        patch = self.root / "decision-owner.yaml"
        self.write(patch, {
            "responsibility_id": self.responsibility_id,
            "disposition": {
                "kind": "backend-api", "accountable_owner": "另一个 Backend/API owner",
                "reason": "权威持久化", "review_trigger": "scope-or-contract-change",
                "backend_capability_ids": ["CAPABILITY-ORDER-EDIT"], "local_rule_refs": [],
                "target_condition": None, "evidence_refs": ["DECISION-ORDER-RESPONSIBILITY"],
            },
        })
        self.matrix_cli("--confirm", "update", "--patch", str(patch))
        with self.assertRaisesRegex(Exception, "stale"):
            verify_current_p2_authorization(self.root, "truth-gate")

    def test_schema3_receipt_verified_by_v1_builder(self) -> None:
        from delivery_truth_contract import verify_current_p2_authorization
        receipt = self._authorize(schema_version=3)
        self.assertEqual(3, receipt["schema_version"])
        self.assertIn("artifact_sha256", receipt["confirmation_binding"])
        verify_current_p2_authorization(self.root, "truth-gate")
        # The v1 builder binds exact bytes: legacy receipts still go stale on
        # progress changes and need one re-authorization to schema 4.
        self._mark_slice_implemented()
        with self.assertRaisesRegex(Exception, "stale"):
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
        quality_blocker = next(b for b in blocked["blockers"] if b["dimension"] == "quality")
        self.assertEqual("BLOCKED", quality_blocker["status"])
        self.assertIn("producer", quality_blocker)
        self.assertIn("approver", quality_blocker)
        self.assertIn("action", quality_blocker)
        self.assertTrue(quality_blocker["message"].startswith("quality:"))

    def test_actionable_blockers_surface_report_evidence_and_blockers(self) -> None:
        """PR-03: blocker messages carry producer/approver/action and report evidence."""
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
                {
                    "id": "quality", "name": "Quality", "status": "BLOCKED", "readiness_state": "BLOCKED",
                    "evidence_refs": ["EVIDENCE-QA-001"],
                    "blockers": ["test-fixture-plan is missing coverage for bulk operations"],
                },
                {"id": "delivery", "name": "Delivery", "status": "APPROVED", "readiness_state": "APPROVED"},
                {"id": "consistency", "name": "Consistency", "status": "BLOCKED", "readiness_state": "BLOCKED"},
            ],
            "overall_status": "BLOCKED",
        })
        blocked = self.confirmation_cli(expected=1)
        quality_blocker = next(b for b in blocked["blockers"] if b["dimension"] == "quality")
        self.assertEqual(["EVIDENCE-QA-001"], quality_blocker["evidence_refs"])
        self.assertIn("test-fixture-plan is missing coverage", quality_blocker["blockers"][0])
        self.assertEqual(
            "outputs/frontend/10_planned/test-fixture-plan.yaml",
            quality_blocker["factsource"],
        )
        self.assertEqual("qa-owner", quality_blocker["approver"])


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


class PartialContentEvidenceCloseoutGateTests(unittest.TestCase):
    """A partially adjudicated UI content truth map must never reach closeout.

    Splitting `missing` out of the evidence-set-mismatch raise converts an abort
    into an enumerable blocker list; it must not convert it into a false green.
    """

    FACTS_PATHS = (
        "outputs/frontend/20_verified/00_verification-snapshot.yaml",
        "outputs/frontend/20_verified/01_code-anatomy.yaml",
        "outputs/frontend/20_verified/02_runtime-build-map.yaml",
        "outputs/frontend/20_verified/03_api-integration-map.yaml",
        "outputs/frontend/20_verified/04_test-acceptance-map.yaml",
        "outputs/frontend/20_verified/05_traceability-impact-graph.yaml",
        "outputs/frontend/20_verified/06_drift-register.yaml",
        "outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
    )

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.route = "src/routes/Orders.tsx"
        route = self.root / self.route
        route.parent.mkdir(parents=True)
        route.write_text(
            """export function Orders() {
  return <main>
    <h1>订单维护</h1>
    <button>保存订单</button>
  </main>;
}
""",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _evidence_document(self, items: list[dict]) -> dict:
        return {
            "schema_version": 4,
            "document_type": "frontend-content-truth-evidence",
            "task_id": "truth-closeout",
            "review_range": "base..head",
            "repository_revision": "rev-closeout",
            "items": [{
                "id": item["id"],
                "wording_digest": item["wording_digest"],
                "semantic_class": "business-action" if item["surface"] == "button" else "business-guidance",
                "claim_kind": "none",
                "authority_class": "business-content-owner",
                "data_origin": "static-copy",
                "origin_refs": ["DECISION-ORDER-COPY"],
                "evidence_refs": ["EVIDENCE-ORDER-COPY-REVIEW"],
                "isolation_evidence": [],
                "completion_evidence": None,
            } for item in items],
        }

    def _build(self, adjudicated: list[dict] | None) -> dict:
        import argparse

        import scan_ui_content_truth as scanner

        args = argparse.Namespace(
            project_root=self.root,
            task_id="truth-closeout",
            review_range="base..head",
            repository_revision="rev-closeout",
            route_entry=[self.route],
            evidence=None,
        )
        evidence = None if adjudicated is None else self._evidence_document(adjudicated)
        return scanner.build_document(args, evidence_document=evidence)

    def _write_facts(self, content_truth: dict) -> None:
        from scan_frontend_implementation import SIDECAR_NAMES, compute_sidecar_digest, derive_snapshot_counts

        verified = self.root / "outputs/frontend/20_verified"
        verified.mkdir(parents=True, exist_ok=True)
        sidecars = {
            name: {"schema_version": 3, "document_type": name.split("_", 1)[1].removesuffix(".yaml")}
            for name in SIDECAR_NAMES
        }
        for name, document in sidecars.items():
            ActionResponsibilityGateTests.write(verified / name, document)
        ActionResponsibilityGateTests.write(verified / "00_verification-snapshot.yaml", {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "evidence_state": "verified",
            "source_digest": compute_sidecar_digest(sidecars),
            # P3-6: a verified snapshot carries its derived fields (empty sidecars derive zeros).
            "counts": derive_snapshot_counts(sidecars),
            "verified_module_ids": [],
            "module_results": [],
        })
        ActionResponsibilityGateTests.write(verified / "07_ui-content-truth-map.yaml", content_truth)

    def _validate(self) -> None:
        import pomaster

        pomaster._validate_frontend_fact_documents(self.root, {}, self.FACTS_PATHS)

    def test_fully_adjudicated_content_truth_passes_the_closeout_fact_gate(self) -> None:
        items = self._build(None)["items"]
        document = self._build(items)
        self.assertEqual([], document["blockers"])
        self.assertEqual("complete", document["coverage"]["coverage_state"])
        self.assertEqual("verified", document["evidence_state"])
        self._write_facts(document)
        self._validate()

    def test_partially_adjudicated_content_truth_fails_the_closeout_fact_gate(self) -> None:
        items = self._build(None)["items"]
        self.assertGreaterEqual(len(items), 2)
        pending, *adjudicated = items
        document = self._build(adjudicated)

        by_id = {item["id"]: item for item in document["items"]}
        self.assertNotEqual("verified", by_id[pending["id"]]["evidence_state"])
        self.assertIn(
            ("CONTENT-EVIDENCE-MISSING", pending["id"]),
            {(item["code"], item["object"]) for item in document["blockers"]},
        )
        self.assertEqual("blocked", document["coverage"]["coverage_state"])
        self.assertEqual("failed", document["evidence_state"])

        self._write_facts(document)
        try:
            self._validate()
        except MaintenanceError as exc:
            error = exc
            frames = [frame.name for frame in traceback.extract_tb(exc.__traceback__)]
        else:
            self.fail("closeout fact gate accepted a partially adjudicated content truth map")
        # The refusal must come from the content-truth gate itself, not incidentally.
        self.assertIn("_validate_frontend_fact_documents", frames)
        # The stable machine-readable contract, not just "something raised".
        # This assertion was written tolerantly (MaintenanceError *or* TypeError)
        # while the raise site omitted MaintenanceError's required keyword-only
        # expected/actual arguments; that contract defect is now repaired, so the
        # stable code is required.
        value = error.as_dict()
        self.assertEqual("MAINTAIN_EVIDENCE_DRIFT", value["code"])
        self.assertIn("UI content truth evidence is incomplete", value["message"])
        self.assertEqual(None, value["hash_type"])
        self.assertEqual(
            "outputs/frontend/20_verified/07_ui-content-truth-map.yaml",
            value["conflict_object"],
        )
        # All three refusal dimensions are in scope at the raise site, so both
        # sides of the comparison must carry real values.
        self.assertEqual(
            "evidence_state=verified; coverage_state=complete; blockers=0",
            value["expected"],
        )
        self.assertEqual(
            "evidence_state=failed; coverage_state=blocked; "
            f"blockers={len(document['blockers'])}",
            value["actual"],
        )
        self.assertFalse(value["retryable"])
        self.assertTrue(str(value["recovery_action"]).strip())


if __name__ == "__main__":
    unittest.main()
