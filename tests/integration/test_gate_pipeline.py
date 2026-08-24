"""Integration tests for the six-gate pipeline (run_gate_pipeline.py, PR-4).

Pins the PRD §1.6 execution contract:

- order MutationScope → Authority → ExistingTruth → Conflict → NewEntity →
  ArchCompliance, cheap first, FIRST DENY TERMINATES (a gate-2 deny leaves
  exactly two gate_results rows - gates 3-6 never execute);
- NO-OP short-circuit: F6 SATISFIED + effective and no conflict ->
  short_circuited=true, gates 5/6 skipped, overall SATISFIED, permit NONE;
- opt-in master principle (PRD 12.3): a project with none of the opt-in
  files gets ok:true with every gate NOT_APPLICABLE and an explicitly empty
  judgment (overall null) - zero behaviour change;
- single gates probe independently (--gate <name>);
- gate 5 wires the COMPONENT-GAP reference implementation in (it CALLS
  compile_frontend_component_gaps.find_unregistered_component_refs, not a
  rewrite) and the New Entity Gate; gate 6 reuses the PR-2/PR-3
  stack-baseline capability scan; gate 2 reuses PR-2's authority check;
  gate 1 checks the F6 Mutation Permit scope.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
PIPELINE = (
    PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/run_gate_pipeline.py"
)


class _ConsumerProject:
    """A fabricated consumer project with per-test opt-in factsources."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / "outputs" / "frontend" / "10_planned"

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def ensure_planned(self) -> Path:
        self.planned.mkdir(parents=True, exist_ok=True)
        return self.planned

    def write_json(self, relative: str, document) -> Path:
        path = self.root.joinpath(*Path(relative).parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return path

    def write_text(self, relative: str, text: str) -> Path:
        path = self.root.joinpath(*Path(relative).parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    # -- factsources -----------------------------------------------------------

    def write_f6_report(self, verdict: str, effective: bool, permit_type: str = "NONE",
                        allowed: list | None = None, status: str | None = None,
                        task: str = "demo-task") -> None:
        self.write_json(
            f"outputs/frontend/10_planned/existing-truth/{task}.yaml",
            {
                "document_type": "existing-truth-report", "schema_version": 1,
                "task_id": task, "overall_verdict": verdict, "effective": effective,
                "mutation_permit": {
                    "type": permit_type,
                    "status": status or ("ACTIVE" if effective else "PENDING_ACK"),
                    "scope": {"allowed": allowed or [], "denied": []},
                },
            },
        )

    def write_authority_map(self) -> None:
        self.write_json("outputs/frontend/10_planned/authority-map.yaml", {
            "document_type": "authority-map", "schema_version": 1,
            "fact_types": [
                {"fact_type": "frontend_technology", "owner_lane": "architect",
                 "source_pattern": "stack-baseline.yaml", "description": "前端技术事实"},
            ],
        })

    def write_component_registry(self) -> None:
        self.write_json("outputs/frontend/10_planned/component-registry.yaml", {
            "components": [
                {"capability_id": "CONTROL.BUTTON", "name_zh": "新建按钮",
                 "category": "control"},
            ],
        })

    def write_screen_blueprint(self, component: str) -> None:
        self.write_json("outputs/frontend/10_planned/screen-blueprints/page-detail.yaml", {
            "page": {"id": "PAGE.DETAIL", "regions": [
                {"id": "REGION.MAIN", "component": component},
            ]},
        })

    def write_stack_baseline(self) -> None:
        self.write_json("outputs/frontend/10_planned/stack-baseline.yaml", {
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": [{
                "capability_id": "DATA.EDITABLE_GRID", "technology": "ag-grid",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["enterprise-virtualization-available"],
                "revisit_triggers": ["licensing-unacceptable"],
            }],
        })

    # -- CLI ---------------------------------------------------------------------

    def run_pipeline(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(PIPELINE), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
        )

    @staticmethod
    def payload(result: subprocess.CompletedProcess) -> dict:
        return json.loads(result.stdout or result.stderr)

    @staticmethod
    def gates(payload: dict) -> list[tuple[str, str]]:
        return [(row["gate"], row["result"]) for row in payload["gate_results"]]


class BackwardCompatibilityTests(unittest.TestCase):
    """PRD 12.3：全空项目零变化——ok:true + 全 NOT_APPLICABLE + 空判定。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_empty_project_is_ok_with_empty_judgment(self) -> None:
        result = self.project.run_pipeline()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["overall"], "空判定：不构成任何五态主张")
        self.assertFalse(payload["short_circuited"])
        self.assertIsNone(payload["permit"])
        self.assertEqual(
            [
                ("mutation_scope", "NOT_APPLICABLE"),
                ("authority", "NOT_APPLICABLE"),
                ("existing_truth", "NOT_APPLICABLE"),
                ("conflict", "NOT_APPLICABLE"),
                ("new_entity", "NOT_APPLICABLE"),
                ("arch_compliance", "NOT_APPLICABLE"),
            ],
            self.project.gates(payload),
        )

    def test_single_gate_probe_on_empty_project(self) -> None:
        result = self.project.run_pipeline("--gate", "arch_compliance")
        self.assertEqual(0, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("arch_compliance", "NOT_APPLICABLE")], self.project.gates(payload))
        self.assertFalse(payload["short_circuited"])


class PipelineOrderTests(unittest.TestCase):
    """顺序与任一 DENY 即终止。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_second_gate_deny_terminates_before_gates_3_to_6(self) -> None:
        self.project.write_authority_map()
        proposal = self.project.write_json("authority-proposal.json", [
            {"fact_type": "frontend_technology", "target": "grid", "change": "mastergrid"},
        ])
        # An F6 SATISFIED report exists - if gate 3 ran, it would arm the
        # short-circuit; the gate-2 deny must terminate BEFORE that.
        self.project.write_f6_report("SATISFIED", True)
        result = self.project.run_pipeline(
            "--task", "demo-task",
            "--authority-proposal", str(proposal), "--actor-lane", "frontend",
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertEqual(
            [("mutation_scope", "NOT_APPLICABLE"), ("authority", "DENY")],
            self.project.gates(payload),
            "第 2 道 DENY 后 3-6 道不得执行",
        )
        self.assertEqual("CONFLICT", payload["overall"])
        authority = payload["gate_results"][1]
        self.assertTrue(any("越权" in reason for reason in authority["reasons"]))

    def test_authority_passes_when_owner_lane_matches(self) -> None:
        self.project.write_authority_map()
        proposal = self.project.write_json("authority-proposal.json", [
            {"fact_type": "frontend_technology", "target": "grid", "change": "ag-grid"},
        ])
        result = self.project.run_pipeline(
            "--authority-proposal", str(proposal), "--actor-lane", "architect",
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual(("authority", "PASS"), self.project.gates(payload)[1])


class NoOpShortCircuitTests(unittest.TestCase):
    """SATISFIED+effective 且无冲突 → 短路：跳过 5/6，放行开发，文档 DENIED。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_satisfied_effective_short_circuits_past_gates_5_6(self) -> None:
        self.project.write_f6_report("SATISFIED", True, permit_type="NONE")
        result = self.project.run_pipeline("--task", "demo-task")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertTrue(payload["short_circuited"])
        self.assertEqual(
            [
                ("mutation_scope", "NOT_APPLICABLE"),
                ("authority", "NOT_APPLICABLE"),
                ("existing_truth", "PASS"),
                ("conflict", "NOT_APPLICABLE"),
            ],
            self.project.gates(payload),
            "短路后 5/6 不得执行",
        )
        self.assertEqual("SATISFIED", payload["overall"])
        self.assertEqual("NONE", payload["permit"]["type"])

    def test_gap_report_runs_all_gates_and_aggregates_gap(self) -> None:
        self.project.write_f6_report(
            "GAP", True, permit_type="LIMITED",
            allowed=["outputs/frontend/10_planned/frontend-gap-checklist.yaml"],
        )
        result = self.project.run_pipeline("--task", "demo-task")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertFalse(payload["short_circuited"])
        self.assertEqual(6, len(payload["gate_results"]))
        self.assertEqual("GAP", payload["overall"])
        self.assertEqual("LIMITED", payload["permit"]["type"])

    def test_uncertain_report_denies_gate3_with_confirm_guidance(self) -> None:
        self.project.write_f6_report("UNCERTAIN", True, permit_type="NONE")
        result = self.project.run_pipeline("--task", "demo-task")
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual("UNCERTAIN", payload["overall"])
        row = next(r for r in payload["gate_results"] if r["gate"] == "existing_truth")
        self.assertEqual("DENY", row["result"])
        self.assertTrue(any("TODO_CONFIRM" in reason for reason in row["reasons"]))

    def test_satisfied_but_not_effective_denies(self) -> None:
        self.project.write_f6_report("SATISFIED", False, permit_type="NONE")
        result = self.project.run_pipeline("--task", "demo-task")
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual(
            [("mutation_scope", "NOT_APPLICABLE"), ("authority", "NOT_APPLICABLE"),
             ("existing_truth", "DENY")],
            self.project.gates(payload),
        )
        self.assertTrue(any("ack" in reason for reason in payload["gate_results"][2]["reasons"]))


class MutationScopeTests(unittest.TestCase):
    """第 1 道：F6 permit.scope 对照。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_none_permit_denies_outputs_write_but_allows_source(self) -> None:
        self.project.write_f6_report("SATISFIED", True, permit_type="NONE")
        outputs = self.project.run_pipeline(
            "--task", "demo-task", "--change", "outputs/frontend/10_planned/00_lifecycle.yaml",
        )
        self.assertEqual(1, outputs.returncode)
        payload = self.project.payload(outputs)
        self.assertEqual(("mutation_scope", "DENY"), self.project.gates(payload)[0])
        self.assertEqual("SATISFIED", payload["overall"], "NO-OP 拒文档但整体仍 SATISFIED（放行开发）")

        source = self.project.run_pipeline("--task", "demo-task", "--change", "src/app.ts")
        self.assertEqual(0, source.returncode, source.stdout + source.stderr)

    def test_limited_permit_allows_inside_and_denies_outside_scope(self) -> None:
        allowed = "outputs/frontend/10_planned/frontend-gap-checklist.yaml"
        self.project.write_f6_report("GAP", True, permit_type="LIMITED", allowed=[allowed])
        inside = self.project.run_pipeline("--task", "demo-task", "--change", allowed)
        self.assertEqual(0, inside.returncode, inside.stdout + inside.stderr)
        self.assertEqual(
            [("mutation_scope", "PASS")], self.project.gates(self.project.payload(inside))[:1]
        )

        outside = self.project.run_pipeline(
            "--task", "demo-task", "--change", "outputs/frontend/10_planned/00_lifecycle.yaml",
        )
        self.assertEqual(1, outside.returncode)
        payload = self.project.payload(outside)
        self.assertEqual(("mutation_scope", "DENY"), self.project.gates(payload)[0])
        self.assertTrue(any("scope.allowed" in reason for reason in payload["gate_results"][0]["reasons"]))

    def test_unknown_or_missing_permit_type_denies_outputs_changes(self) -> None:
        """缺陷修复回归：ACTIVE 报告携带未知/缺失 permit.type 时 outputs/** 不得静默授权。

        防线姿态与第 3/4 道一致（未知 verdict → DENY、不可解析 registry → fail-closed）；
        四值枚举虽被 existing-truth-report.schema.json 钉死，本臂兜住手改/损坏的报告。
        """
        # unknown type value
        self.project.write_f6_report("SATISFIED", True, permit_type="BOGUS_TYPE")
        result = self.project.run_pipeline(
            "--task", "demo-task", "--change", "outputs/frontend/10_planned/00_lifecycle.yaml",
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual(("mutation_scope", "DENY"), self.project.gates(payload)[0])
        self.assertTrue(
            any("非法/缺失" in reason and "BOGUS_TYPE" in reason
                for reason in payload["gate_results"][0]["reasons"]),
            payload["gate_results"][0]["reasons"],
        )
        self.assertEqual("CONFLICT", payload["overall"])

        # missing type field entirely
        self.project.write_json(
            "outputs/frontend/10_planned/existing-truth/demo-task.yaml",
            {
                "document_type": "existing-truth-report", "schema_version": 1,
                "task_id": "demo-task", "overall_verdict": "SATISFIED", "effective": True,
                "mutation_permit": {
                    "status": "ACTIVE", "scope": {"allowed": [], "denied": []},
                },
            },
        )
        result = self.project.run_pipeline(
            "--task", "demo-task", "--change", "outputs/frontend/10_planned/00_lifecycle.yaml",
        )
        self.assertEqual(1, result.returncode)
        self.assertEqual(("mutation_scope", "DENY"), self.project.gates(self.project.payload(result))[0])

        # source-only changes stay governed by nothing document-level (PASS path)
        source = self.project.run_pipeline("--task", "demo-task", "--change", "src/app.ts")
        self.assertEqual(0, source.returncode, source.stdout + source.stderr)


class ConflictGateTests(unittest.TestCase):
    """第 4 道：跨 registry 引用闭合。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def _proposal(self, references: list[dict]) -> Path:
        return self.project.write_json("proposal.json", {
            "dimension": "features",
            "id": "FEATURE.ORDER_EXPORT",
            "name": "订单导出",
            "summary": "导出订单报表",
            "references": references,
            "ten_question_record": {
                "answers": [{"question": "semantic_difference", "answer": "NONE"}],
                "conclusion": "NEW",
            },
        })

    def test_registered_reference_passes(self) -> None:
        self.project.write_json("outputs/frontend/10_planned/entity-registry/apis.yaml", {
            "document_type": "entity-registry", "schema_version": 1, "dimension": "apis",
            "entities": [{
                "id": "API.ORDER.EXPORT", "name": "订单导出", "dimension": "apis",
                "owner_lane": "frontend", "status": "CURRENT",
                "summary": "导出订单", "created_via": "seed",
            }],
        })
        proposal = self._proposal([{"dimension": "apis", "id": "API.ORDER.EXPORT"}])
        result = self.project.run_pipeline("--gate", "conflict", "--proposal", str(proposal))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual([("conflict", "PASS")], self.project.gates(payload))

    def test_dangling_reference_fails_closed(self) -> None:
        self.project.write_json("outputs/frontend/10_planned/entity-registry/apis.yaml", {
            "document_type": "entity-registry", "schema_version": 1, "dimension": "apis",
            "entities": [],
        })
        proposal = self._proposal([{"dimension": "apis", "id": "API.ORDER.EXPORT"}])
        result = self.project.run_pipeline("--gate", "conflict", "--proposal", str(proposal))
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("conflict", "DENY")], self.project.gates(payload))
        self.assertTrue(
            any("未注册实体" in reason for reason in payload["gate_results"][0]["reasons"])
        )

    def test_unadopted_dimension_is_trimmed_not_failed(self) -> None:
        """「可按可用的 registry 裁剪」：维度 registry 一个都不存在 → 该行跳过。"""
        proposal = self._proposal([{"dimension": "stores", "id": "STORE.ORDER_LIST"}])
        result = self.project.run_pipeline("--gate", "conflict", "--proposal", str(proposal))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual([("conflict", "PASS")], self.project.gates(payload))
        self.assertTrue(
            any("裁剪" in reason for reason in payload["gate_results"][0]["reasons"])
        )

    def test_permission_falls_back_to_permission_registry(self) -> None:
        self.project.write_json("outputs/frontend/10_planned/permission-registry.yaml", {
            "document_type": "permission-registry", "schema_version": 1,
            "capabilities": [{"capability": "ORDER.EXPORT", "status": "APPROVED"}],
        })
        proposal = self._proposal([{"dimension": "permissions", "id": "ORDER.EXPORT"}])
        result = self.project.run_pipeline("--gate", "conflict", "--proposal", str(proposal))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

        dangling = self._proposal([{"dimension": "permissions", "id": "ORDER.MISSING"}])
        result = self.project.run_pipeline("--gate", "conflict", "--proposal", str(dangling))
        self.assertEqual(1, result.returncode)


class NewEntityGateWiringTests(unittest.TestCase):
    """第 5 道：component_gaps 参考实现接线（调用而非重写）+ New Entity Gate。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_component_gap_blocks_unregistered_blueprint_reference(self) -> None:
        self.project.write_component_registry()
        self.project.write_screen_blueprint("CONTROL.CHART.BAD")
        result = self.project.run_pipeline("--gate", "new_entity")
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("new_entity", "DENY")], self.project.gates(payload))
        self.assertTrue(
            any("unregistered component" in reason for reason in payload["gate_results"][0]["reasons"])
        )

    def test_registered_blueprint_reference_passes(self) -> None:
        self.project.write_component_registry()
        self.project.write_screen_blueprint("CONTROL.BUTTON")
        result = self.project.run_pipeline("--gate", "new_entity")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual([("new_entity", "PASS")], self.project.gates(payload))
        self.assertTrue(
            any("COMPONENT-GAP" in reason for reason in payload["gate_results"][0]["reasons"])
        )

    def test_denied_new_entity_proposal_denies_gate5(self) -> None:
        self.project.ensure_planned()
        self.project.write_component_registry()
        proposal = self.project.write_json("proposal.json", {
            "dimension": "components",
            "id": "CONTROL.BUTTON.CREATE",
            "name": "CreateTextButton",
            "summary": "原型含 [新建] 标记的按钮",
            "ten_question_record": {
                "answers": [
                    {"question": "semantic_difference", "answer": "NONE"},
                    {"question": "behavioral_difference", "answer": "NONE"},
                    {"question": "permission", "answer": "NONE"},
                ],
                "conclusion": "NEW",
            },
        })
        result = self.project.run_pipeline("--gate", "new_entity", "--proposal", str(proposal))
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("new_entity", "DENY")], self.project.gates(payload))
        self.assertTrue(
            any("DENIED_REUSE_VARIANT" in reason for reason in payload["gate_results"][0]["reasons"])
        )

    def test_uncertain_new_entity_proposal_denies_gate5(self) -> None:
        """UNCERTAIN_CONFIRM_REQUIRED 提案按 DENY 处理（§1.1 UNCERTAIN=BLOCKED/TODO_CONFIRM）。"""
        self.project.ensure_planned()
        self.project.write_component_registry()
        # All-NONE differences + no comparable entity -> gate output is
        # UNCERTAIN_CONFIRM_REQUIRED; the pipeline must block on it.
        proposal = self.project.write_json("proposal.json", {
            "dimension": "components",
            "id": "CHART.KPI_SPARK",
            "name": "KpiSparkline",
            "summary": "tiny sparkline metric chart",
            "ten_question_record": {
                "answers": [
                    {"question": "semantic_difference", "answer": "NONE"},
                    {"question": "behavioral_difference", "answer": "NONE"},
                    {"question": "permission", "answer": "NONE"},
                ],
                "conclusion": "NEW",
            },
        })
        result = self.project.run_pipeline("--gate", "new_entity", "--proposal", str(proposal))
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("new_entity", "DENY")], self.project.gates(payload))
        reasons = " ".join(payload["gate_results"][0]["reasons"])
        self.assertIn("UNCERTAIN_CONFIRM_REQUIRED", reasons)
        self.assertIn("人工确认", reasons)

    def test_no_blueprint_and_no_proposal_is_not_applicable(self) -> None:
        self.project.ensure_planned()
        result = self.project.run_pipeline("--gate", "new_entity")
        self.assertEqual(0, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("new_entity", "NOT_APPLICABLE")], self.project.gates(payload))


class ArchComplianceTests(unittest.TestCase):
    """第 6 道：stack-baseline capability 归属（复用 PR-2 升级的扫描）。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_unregistered_same_class_engine_denies(self) -> None:
        self.project.write_stack_baseline()
        self.project.write_text(
            "src/features/grid/grid-page.vue",
            "import Grid from 'mastergrid'\n",
        )
        result = self.project.run_pipeline("--gate", "arch_compliance")
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual([("arch_compliance", "DENY")], self.project.gates(payload))
        self.assertTrue(
            any("S3" in reason or "ACR" in reason
                for reason in payload["gate_results"][0]["reasons"])
        )

    def test_registered_engine_passes(self) -> None:
        self.project.write_stack_baseline()
        self.project.write_text(
            "src/features/grid/grid-page.vue",
            "import Grid from 'ag-grid-community'\n",
        )
        result = self.project.run_pipeline("--gate", "arch_compliance")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual([("arch_compliance", "PASS")], self.project.gates(payload))


class FullPipelineTests(unittest.TestCase):
    """全链集成：所有 opt-in 文件齐备时的完整走向。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_satisfied_effective_with_all_sources_short_circuits(self) -> None:
        self.project.write_f6_report("SATISFIED", True)
        self.project.write_authority_map()
        self.project.write_stack_baseline()
        self.project.write_component_registry()
        self.project.write_screen_blueprint("CONTROL.BUTTON")
        result = self.project.run_pipeline("--task", "demo-task")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertTrue(payload["short_circuited"])
        self.assertEqual(4, len(payload["gate_results"]), "5/6 被短路跳过")


if __name__ == "__main__":
    unittest.main()
