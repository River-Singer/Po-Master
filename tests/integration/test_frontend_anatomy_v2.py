from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts/compile_frontend_anatomy_v2.py"
SHA = "a" * 64
WORKING = (
    "00_working-status.yaml",
    "01_frontend-domain-projection.yaml",
    "02_process-task-interface-model.yaml",
    "03_technical-assessment.yaml",
    "04_bp-feedback-register.yaml",
    "05_engineering-decision-log.yaml",
    "06_traceability-impact-graph.yaml",
    "07_frontend-readiness-audit.yaml",
    "08_uiux-functional-spec.yaml",
)
DELIVERY = (
    "00_delivery-index.md",
    "01_frontend-product-anatomy.md",
    "02_uiux-spec.md",
    "03_frontend-engineering-spec.md",
    "04_backend-capability-and-api-proposal.md",
    "05_code-map-and-impact-matrix.md",
    "06_technical-feedback-and-readiness.md",
)


class FrontendAnatomyV2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        input_root = self.root / "outputs/frontend/00_input"
        working = self.root / "outputs/frontend/10_working"
        delivery = self.root / "outputs/frontend/20_delivery"
        input_root.mkdir(parents=True)
        working.mkdir(parents=True)
        delivery.mkdir(parents=True)
        self.write(input_root / "blueprint-baseline.yaml", {
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "2", "sha256": SHA},
            "semantic_model": {
                "actors": [{"id": "ACTOR-OPS", "name": "运营人员"}],
                "goals": [{"id": "GOAL-MANAGE", "name": "管理订单"}],
                "objects": [{"id": "OBJ-ORDER", "name": "订单", "identifiers": ["orderId"]}],
                "rules": [{"id": "RULE-EDIT", "name": "只有草稿可编辑"}],
            },
        })
        documents = {
            WORKING[0]: {"schema_version": 2, "document_type": "working-status", "phase": "readiness", "compile_authorized": True, "profile_confirmation": {"selected_profile": "full"}},
            WORKING[1]: {"schema_version": 2, "document_type": "frontend-domain-projection", "projections": [{"id": "FDP-ORDER", "source_id": "OBJ-ORDER", "frontend_interpretation": {"identifiers": ["orderId"]}}]},
            WORKING[2]: {"schema_version": 2, "document_type": "process-task-interface-model", "processes": [{"id": "PROCESS-EDIT", "name": "编辑订单"}], "tasks": [{"id": "TASK-EDIT", "name": "提交修改", "permission_ids": ["PERMISSION-EDIT"]}], "pages": [{"id": "PAGE-ORDER", "name": "订单台", "route": "/orders"}], "states": [{"id": "STATE-SAVING", "name": "保存中"}], "transitions": [], "scenes": [{"id": "SCENE-EDIT", "given": "草稿订单", "when": "提交修改", "then": "展示成功结果"}]},
            WORKING[3]: {"schema_version": 2, "document_type": "technical-assessment", "assessments": []},
            WORKING[4]: {"schema_version": 2, "document_type": "bp-feedback-register", "questions": []},
            WORKING[5]: {"schema_version": 2, "document_type": "engineering-decision-log", "decisions": [{"id": "DECISION-CACHE", "title": "列表缓存", "rationale": "减少重复请求"}]},
            WORKING[6]: {"schema_version": 2, "document_type": "traceability-impact-graph", "nodes": [{"id": "CODE-ORDER", "kind": "component", "repository_coordinate": {"file_path": "src/orders.tsx", "symbol": "OrdersPage"}, "coordinate_state": "verified"}], "edges": [{"id": "EDGE-ORDER", "source_id": "PAGE-ORDER", "relation": "renders", "target_id": "CODE-ORDER", "evidence_state": "direct-verified"}]},
            WORKING[7]: {"schema_version": 2, "document_type": "frontend-readiness-audit", "modules": [{"id": "MODULE-ORDER", "implementation_allowed": True, "gates": [{"role": "frontend", "state": "ready"}]}], "exceptions": []},
            WORKING[8]: {"schema_version": 2, "document_type": "uiux-functional-spec", "blueprint_sha256": SHA, "provider_neutral": True, "page_contracts": [{"id": "PAGE-ORDER", "information_architecture": {"status": "confirmed", "value": "订单入口"}, "work_context": {"status": "confirmed", "value": "运营工作台"}, "layout_regions": {"status": "proposed", "value": ["筛选", "表格"]}, "visual_hierarchy": {"status": "gap", "value": None, "gap_reason": "无视觉权威"}, "business_states": {"status": "confirmed", "value": ["草稿"]}, "request_states": {"status": "confirmed", "value": ["loading", "error"]}, "edit_states": {"status": "confirmed", "value": ["dirty"]}, "mode_states": {"status": "confirmed", "value": ["view", "edit"]}, "forms": {"status": "confirmed", "value": ["订单表单"]}, "tables": {"status": "confirmed", "value": ["订单表格"]}, "batch_operations": {"status": "proposed", "value": []}, "feedback_recovery": {"status": "confirmed", "value": "保留输入并重试"}, "keyboard_accessibility": {"status": "confirmed", "value": "键盘可达"}}], "acceptance_scenarios": [{"id": "ACCEPT-PAGE-ORDER", "page_id": "PAGE-ORDER", "status": "confirmed", "scenarios": ["提交成功"]}], "provider_overlay": {"required": False, "present": False}},
        }
        for name, value in documents.items():
            self.write(working / name, value)
        for name in DELIVERY:
            (delivery / name).write_text(f"<!-- POMASTER-GENERATED -->\n# {name}\n\n订单模块的完整交付说明。\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def cli(self, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run([sys.executable, str(SCRIPT), "--project-root", str(self.root), *args], text=True, encoding="utf-8", errors="replace", capture_output=True, check=False, env=env)
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return result

    def test_complete_deterministic_portable_handoff(self) -> None:
        self.cli("--apply")
        target = self.root / "outputs/FRONTEND-ANATOMY.md"
        first = target.read_bytes()
        text = first.decode("utf-8")
        for chapter in range(14):
            self.assertIn(f"## {chapter}.", text)
        for value in ("ACTOR-OPS", "PAGE-ORDER", "src/orders.tsx", "OrdersPage", "EDGE-ORDER", "SCENE-EDIT", "MODULE-ORDER"):
            self.assertIn(value, text)
        self.assertIn("frontend-hard-spec", text)
        self.assertNotRegex(text, r"[A-Za-z]:[\\/]")
        mtime = target.stat().st_mtime_ns
        self.cli("--apply")
        self.assertEqual(first, target.read_bytes())
        self.assertEqual(mtime, target.stat().st_mtime_ns)
        self.cli("--check")

    def test_direct_edit_and_stale_source_are_rejected(self) -> None:
        self.cli("--apply")
        target = self.root / "outputs/FRONTEND-ANATOMY.md"
        target.write_text(target.read_text(encoding="utf-8") + "人工修改\n", encoding="utf-8")
        self.cli("--check", expect=1)
        self.cli("--apply", expect=1)
        self.assertTrue(target.read_text(encoding="utf-8").endswith("人工修改\n"))

    def test_missing_required_view_fails_without_writing(self) -> None:
        (self.root / "outputs/frontend/20_delivery/02_uiux-spec.md").unlink()
        self.cli("--apply", expect=1)
        self.assertFalse((self.root / "outputs/FRONTEND-ANATOMY.md").exists())


if __name__ == "__main__":
    unittest.main()
