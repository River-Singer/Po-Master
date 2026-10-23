"""Integration tests for the Existing Truth Gate (F6/F7, PR-3).

Scenario coverage (PRD chapter 0 regression anchors):

- S5  existing facts satisfy the requirement -> machine SATISFIED -> permit
      NONE -> report effective -> the write-gate hook DENIES outputs/** while
      source writes keep flowing (development allowed), and the persisted
      report is the durable NO-OP receipt (re-checkable across sessions).
- S6  an ai SATISFIED without evidence fails --check closed; with evidence but
      un-acked the report is legal yet NOT effective (hook stays silent);
      only after --ack does the NO-OP denial activate.
- S8  a stack-baseline revisit_trigger hit by the requirement yields machine
      EVOLUTION_REQUIRED (NOT CONFLICT, NOT GAP) -> permit EVOLUTION with ACR
      routing text; a trigger that cannot be machine-matched leaves an ai
      UNCERTAIN slot (todo_confirm).
- aggregation precedence CONFLICT > EVOLUTION_REQUIRED > UNCERTAIN > GAP >
      SATISFIED (empty -> UNCERTAIN).
- vocabulary authority: a verdict outside decision-vocabulary.yaml fails
      --check closed.
- backward compatibility: with no existing-truth report the generated hook's
  JSON output is byte-identical to the pre-PR-3 hook (outputs path AND source
  path fixtures; the pinned bytes were captured from the hook before the F6
  extension was added).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPILER = (
    PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/evaluate_existing_truth.py"
)
INSTALLER = PACKAGE_ROOT / "scripts/install_spec_enforcement.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from p2_authorization_fixtures import DeferredP2  # noqa: E402
READINESS_DIMS = (
    "business_complete", "scene_denominator_complete", "composition_complete",
    "interaction_complete", "component_complete", "state_complete",
    "data_complete", "api_complete", "permission_complete",
    "nonfunctional_complete", "test_material_ready",
    "implementation_boundary_complete",
)

# Byte pins captured from the generated frontend-write-gate.py BEFORE the
# PR-3 F6 extension (git 19766ca). The hook prints these exact bytes for the
# two fixtures when no existing-truth report exists; the extension must not
# change them (PRD 12.3 backward-compatibility promise).
PINNED_ALLOW_BYTES = (
    b'{"hookSpecificOutput": {"hookEventName": "PreToolUse", '
    b'"permissionDecision": "allow"}}\n'
)
# P1-5 (PM-GATE-01): the P2 part of the deny reason now comes from the shared
# P2 verdict (state + reason_code + recovery).  The pin still proves that the
# existing-truth layer adds no bytes when no report exists.
_PINNED_DENY_REASON = (
    "前端写阻断：源码写入被拒绝（前端规划员门禁未过）/ Frontend write gate "
    "BLOCKED: source write denied. 失败检查 / failed check: P2 authorization. "
    "原因 / reason: P2 授权未通过（共享判定 state=NOT_AUTHORIZED，P2_NOT_AUTHORIZED）"
    "/ P2 authorization not passed (shared verdict state=NOT_AUTHORIZED): lifecycle "
    "has no implementation_authorization。恢复 / recovery: python "
    "components/what-frontend-coding-should-do/scripts/manage_frontend_lifecycle.py "
    "authorize --project-root . --status outputs/frontend/10_planned/00_lifecycle.yaml "
    "--output outputs/frontend/10_planned/00_lifecycle.yaml --readiness "
    "outputs/frontend/10_planned/07_readiness.yaml --uiux "
    "outputs/frontend/10_planned/08_uiux-functional-spec.yaml --task-id <task-id> "
    "--actor <actor> --authorized-at <iso> --expires-at <iso> --module-id <module> "
    "--invalidation-condition <condition> --confirm"
)
PINNED_DENY_BYTES = (
    json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": _PINNED_DENY_REASON,
            }
        },
        ensure_ascii=False,
    )
    + "\n"
).encode("utf-8")


def _load_compiler():
    spec = importlib.util.spec_from_file_location("evaluate_existing_truth", COMPILER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_installer():
    spec = importlib.util.spec_from_file_location(
        "pomaster_install_spec_enforcement", INSTALLER
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ConsumerProject:
    """A fabricated consumer project: planned factsources + trellis task."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    # -- factsource fixtures --------------------------------------------------

    def write_readiness(self, page_id: str = "PAGE.DETAIL", status: str = "READY",
                        dims: dict | None = None) -> None:
        readiness = {dim: True for dim in READINESS_DIMS}
        readiness.update(dims or {})
        (self.planned / "page-readiness-registry.yaml").write_text(
            json.dumps({
                "document_type": "page-readiness-registry", "schema_version": 1,
                "blueprint_sha256": "a" * 64,
                "pages": [{"page_id": page_id, "status": status, "readiness": readiness}],
            }),
            encoding="utf-8",
        )

    def write_gap_checklist(self, page_id: str = "PAGE.DETAIL",
                            status: str = "filled") -> None:
        (self.planned / "frontend-gap-checklist.yaml").write_text(
            json.dumps({
                "document_type": "frontend-gap-checklist", "schema_version": 1,
                "blueprint_sha256": "a" * 64,
                "items": [{
                    "id": f"page.{page_id}.DATA.grid.component",
                    "scope_type": "page", "scope_id": "DATA.grid",
                    "page_id": page_id, "dimension": "component",
                    "status": status, "decision": "reuse" if status == "filled" else "",
                    "ai_drafted": True,
                }],
            }),
            encoding="utf-8",
        )

    def write_stack_baseline(self, entries: list[dict]) -> None:
        (self.planned / "stack-baseline.yaml").write_text(
            json.dumps({
                "document_type": "stack-baseline", "schema_version": 1,
                "entries": entries,
            }),
            encoding="utf-8",
        )

    def write_architecture_constraints(self, layers: list[dict]) -> None:
        (self.planned / "architecture-constraints.yaml").write_text(
            json.dumps({
                "document_type": "architecture-constraints", "schema_version": 1,
                "blueprint_sha256": "a" * 64,
                "architecture_name": "FSD",
                "layers": layers,
            }),
            encoding="utf-8",
        )

    # -- report access ----------------------------------------------------------

    @property
    def report_path(self) -> Path:
        return self.planned / "existing-truth" / "demo-task.yaml"

    def report(self) -> dict:
        return json.loads(self.report_path.read_text(encoding="utf-8"))

    def write_report(self, document: dict) -> None:
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text(
            json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # -- CLI --------------------------------------------------------------------

    def run_compiler(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(COMPILER), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )


class AggregationOrderTests(unittest.TestCase):
    """聚合序测试：混合判定按 CONFLICT>EVOLUTION_REQUIRED>UNCERTAIN>GAP>SATISFIED 收敛。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_compiler()

    def _aggregate(self, *verdicts: str) -> str:
        states = set(self.module.load_decision_states())
        return self.module.aggregate_verdict(list(verdicts), states)

    def test_empty_aggregates_to_uncertain(self) -> None:
        self.assertEqual("UNCERTAIN", self._aggregate())

    def test_conflict_beats_everything(self) -> None:
        self.assertEqual(
            "CONFLICT",
            self._aggregate("SATISFIED", "GAP", "UNCERTAIN", "EVOLUTION_REQUIRED", "CONFLICT"),
        )

    def test_evolution_beats_uncertain_gap_satisfied(self) -> None:
        self.assertEqual(
            "EVOLUTION_REQUIRED",
            self._aggregate("SATISFIED", "GAP", "UNCERTAIN", "EVOLUTION_REQUIRED"),
        )

    def test_uncertain_beats_gap_satisfied(self) -> None:
        self.assertEqual("UNCERTAIN", self._aggregate("SATISFIED", "GAP", "UNCERTAIN"))

    def test_gap_beats_satisfied(self) -> None:
        self.assertEqual("GAP", self._aggregate("SATISFIED", "GAP"))

    def test_all_satisfied_stays_satisfied(self) -> None:
        self.assertEqual("SATISFIED", self._aggregate("SATISFIED", "SATISFIED"))


class EvaluateScenarioTests(unittest.TestCase):
    """--evaluate machine checks over the localized factsources."""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_s5_satisfied_machine_effective_permit_none(self) -> None:
        """S5: 存量满足 -> machine SATISFIED -> permit NONE -> effective receipt。"""
        self.project.write_readiness()
        self.project.write_gap_checklist()
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("SATISFIED", report["overall_verdict"])
        self.assertTrue(report["effective"])
        self.assertEqual("NONE", report["mutation_permit"]["type"])
        self.assertEqual("ACTIVE", report["mutation_permit"]["status"])
        self.assertEqual("demo-task", report["mutation_permit"]["bound_to"])
        for judgment in report["judgments"]:
            self.assertEqual("machine", judgment["source"])
            self.assertEqual("not_required", judgment["ack"]["status"])
            self.assertTrue(judgment["evidence"])
        # NO-OP receipt is persisted and re-checkable (cross-session proof).
        self.assertTrue(report["generated_at"])
        check = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(0, check.returncode, check.stdout)
        self.assertTrue(json.loads(check.stdout)["ok"])

    def test_missing_readiness_entry_is_gap_with_limited_permit(self) -> None:
        self.project.write_readiness()
        self.project.write_gap_checklist()
        # A page the registry does not know -> coverage gap.
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--pages", "PAGE.DETAIL,PAGE.OTHER"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("GAP", report["overall_verdict"])
        self.assertEqual("LIMITED", report["mutation_permit"]["type"])
        # LIMITED scope.allowed lists exactly the gap objects (the registry
        # file the missing entry must be added to).
        self.assertIn(
            "outputs/frontend/10_planned/page-readiness-registry.yaml",
            report["mutation_permit"]["scope"]["allowed"],
        )

    def test_not_filled_gap_checklist_is_gap(self) -> None:
        self.project.write_readiness()
        self.project.write_gap_checklist(status="not_filled")
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("GAP", report["overall_verdict"])
        self.assertEqual("LIMITED", report["mutation_permit"]["type"])
        self.assertIn(
            "outputs/frontend/10_planned/frontend-gap-checklist.yaml",
            report["mutation_permit"]["scope"]["allowed"],
        )

    def test_null_dimension_maps_to_uncertain_todo_confirm(self) -> None:
        self.project.write_readiness(dims={"permission_complete": None})
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("UNCERTAIN", report["overall_verdict"])
        self.assertEqual("NONE", report["mutation_permit"]["type"])  # DENIED semantics
        judgment = next(j for j in report["judgments"] if j["subject"] == "page:PAGE.DETAIL")
        self.assertEqual("UNCERTAIN", judgment["verdict"])
        self.assertTrue(judgment["todo_confirm"])

    def test_no_sources_adopts_honest_uncertain_not_fabrication(self) -> None:
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual([], report["judgments"])
        self.assertEqual("UNCERTAIN", report["overall_verdict"])
        self.assertEqual([], report["sources_adopted"])
        self.assertTrue(any("无可判定事实源" in note for note in report["notes"]))
        check = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(0, check.returncode, check.stdout)


class S8EvolutionScenarioTests(unittest.TestCase):
    """S8: revisit_trigger 命中 -> EVOLUTION_REQUIRED（非 CONFLICT 非 GAP）-> ACR。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline([
            {
                "capability_id": "FORMULA.ENGINE", "technology": "fixed-formula",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["formula-set-is-fixed"],
                "revisit_triggers": ["custom-function-required"],
            },
            {
                "capability_id": "GRID", "technology": "ag-grid",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["enterprise-virtualization-available"],
                "revisit_triggers": ["licensing-unacceptable"],
            },
        ])

    def test_trigger_hit_is_machine_evolution_with_acr_routing(self) -> None:
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate",
            "--requirement", "support custom function in formulas",
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        self.assertEqual("EVOLUTION", report["mutation_permit"]["type"])
        judgment = next(
            j for j in report["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE"
        )
        self.assertEqual("machine", judgment["source"])
        self.assertEqual("EVOLUTION_REQUIRED", judgment["verdict"])
        # Not CONFLICT, not GAP - routing text points at the ACR.
        self.assertIn("ACR", judgment["note"])
        self.assertIn("revisit_triggers", judgment["evidence"][0]["field"])

    def test_unmatched_trigger_leaves_ai_uncertain_slot(self) -> None:
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        slots = [j for j in report["judgments"] if j["source"] == "ai"]
        self.assertTrue(slots, "unmatched triggers must leave ai judgment slots")
        for slot in slots:
            self.assertEqual("UNCERTAIN", slot["verdict"])
            self.assertTrue(slot["todo_confirm"])
            self.assertEqual("pending", slot["ack"]["status"])
            self.assertTrue(slot["evidence"], "ai slot still cites the real assumption")
        # ai pending keeps the report non-effective.
        self.assertFalse(report["effective"])
        self.assertEqual("PENDING_ACK", report["mutation_permit"]["status"])

    def test_ack_activates_effective_state(self) -> None:
        self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        ack = self.project.run_compiler(
            "--task", "demo-task", "--ack", "JT-assumption:GRID", "--by", "architect-owner"
        )
        self.assertEqual(0, ack.returncode, ack.stderr)
        report = self.project.report()
        acked = next(j for j in report["judgments"] if j["judgment_id"] == "JT-assumption:GRID")
        self.assertEqual("acked", acked["ack"]["status"])
        self.assertEqual("architect-owner", acked["ack"]["by"])
        # One ai slot still pending -> the report is NOT effective yet (D6).
        self.assertFalse(report["effective"])
        self.assertEqual("PENDING_ACK", report["mutation_permit"]["status"])
        second = self.project.run_compiler(
            "--task", "demo-task", "--ack", "JT-assumption:FORMULA.ENGINE",
            "--by", "architect-owner",
        )
        self.assertEqual(0, second.returncode, second.stderr)
        report = self.project.report()
        self.assertTrue(report["effective"])
        self.assertEqual("ACTIVE", report["mutation_permit"]["status"])

    def test_ack_requires_by_and_rejects_machine_judgments(self) -> None:
        self.project.write_readiness()
        self.project.run_compiler("--task", "demo-task", "--evaluate")
        missing_by = self.project.run_compiler("--task", "demo-task", "--ack", "JT-x")
        self.assertEqual(1, missing_by.returncode)
        machine = self.project.run_compiler(
            "--task", "demo-task", "--ack", "JT-page:PAGE.DETAIL", "--by", "owner"
        )
        self.assertEqual(1, machine.returncode)
        self.assertIn("machine", machine.stderr)

    def test_reevaluate_preserves_acked_slot_and_effective(self) -> None:
        """缺陷 1 回归 (a)：slot 同 id 再生不得重置 ack / 翻转 effective。

        Backfill-if-missing: an existing ai judgment with the same
        judgment_id - including its ack - always wins over the regenerated
        pending slot.
        """
        self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        for jid in ("JT-assumption:GRID", "JT-assumption:FORMULA.ENGINE"):
            ack = self.project.run_compiler("--task", "demo-task", "--ack", jid, "--by", "owner")
            self.assertEqual(0, ack.returncode, ack.stderr)
        self.assertTrue(self.project.report()["effective"])

        reevaluate = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, reevaluate.returncode, reevaluate.stderr)
        report = self.project.report()
        for jid in ("JT-assumption:GRID", "JT-assumption:FORMULA.ENGINE"):
            slot = next(j for j in report["judgments"] if j["judgment_id"] == jid)
            self.assertEqual("acked", slot["ack"]["status"], jid)
            self.assertEqual("owner", slot["ack"]["by"], jid)
        self.assertTrue(report["effective"], "ack 后重跑 --evaluate 不得翻回未生效")
        self.assertEqual("ACTIVE", report["mutation_permit"]["status"])

    def test_reevaluate_preserves_hand_edited_slot_verdict(self) -> None:
        """缺陷 1 回归 (b)：人工改判 slot verdict 后重跑不得重置回 UNCERTAIN。"""
        self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        document = self.project.report()
        slot = next(
            j for j in document["judgments"] if j["judgment_id"] == "JT-assumption:GRID"
        )
        slot["verdict"] = "EVOLUTION_REQUIRED"
        slot["todo_confirm"] = False
        slot["note"] = "human re-judged: the requirement does break this assumption"
        self.project.write_report(document)

        reevaluate = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, reevaluate.returncode, reevaluate.stderr)
        report = self.project.report()
        merged = next(j for j in report["judgments"] if j["judgment_id"] == "JT-assumption:GRID")
        self.assertEqual("EVOLUTION_REQUIRED", merged["verdict"])
        self.assertFalse(merged["todo_confirm"])
        self.assertIn("human re-judged", merged["note"])
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])

    def test_requirement_replay_keeps_machine_evolution(self) -> None:
        """缺陷 2 回归：重跑不带 --requirement 时回放报告头保存的 requirement。

        Without the replay the machine EVOLUTION_REQUIRED would degrade into a
        pending UNCERTAIN slot (experiment F5).
        """
        first = self.project.run_compiler(
            "--task", "demo-task", "--evaluate",
            "--requirement", "support custom function in formulas",
        )
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual("EVOLUTION_REQUIRED", self.project.report()["overall_verdict"])

        replay = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, replay.returncode, replay.stderr)
        report = self.project.report()
        judgment = next(
            j for j in report["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE"
        )
        self.assertEqual("machine", judgment["source"])
        self.assertEqual("EVOLUTION_REQUIRED", judgment["verdict"])
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        # The header still carries the persisted requirement (replayed).
        self.assertIn("custom function", report["requirement"]["text"])

    def test_pristine_slot_yields_when_requirement_later_hits_trigger(self) -> None:
        """边界回归 1：原封 pending 占位 slot 不得挡住后来的 machine 判定。

        The first requirement misses every trigger (pristine ai slot). When
        the requirement is later updated into a trigger hit, the machine
        EVOLUTION_REQUIRED judgment must win over the untouched placeholder.
        """
        miss = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, miss.returncode, miss.stderr)
        self.assertEqual("UNCERTAIN", self.project.report()["overall_verdict"])

        hit = self.project.run_compiler(
            "--task", "demo-task", "--evaluate",
            "--requirement", "support custom function in formulas",
        )
        self.assertEqual(0, hit.returncode, hit.stderr)
        report = self.project.report()
        judgment = next(
            j for j in report["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE"
        )
        self.assertEqual("machine", judgment["source"])
        self.assertEqual("EVOLUTION_REQUIRED", judgment["verdict"])
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        self.assertEqual("EVOLUTION", report["mutation_permit"]["type"])

    def test_pristine_slots_from_requirementless_first_run_yield(self) -> None:
        """边界回归 2：首跑不带 --requirement（合法，全 pending slot）→ 后带命中 requirement 重跑。

        Same expectation as variant 1: the requirementless first run leaves
        only pristine placeholders, and the later trigger hit must produce the
        machine EVOLUTION_REQUIRED judgment, not a frozen UNCERTAIN slot.
        """
        first = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual("UNCERTAIN", self.project.report()["overall_verdict"])

        hit = self.project.run_compiler(
            "--task", "demo-task", "--evaluate",
            "--requirement", "support custom function in formulas",
        )
        self.assertEqual(0, hit.returncode, hit.stderr)
        report = self.project.report()
        judgment = next(
            j for j in report["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE"
        )
        self.assertEqual("machine", judgment["source"])
        self.assertEqual("EVOLUTION_REQUIRED", judgment["verdict"])
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        self.assertEqual("EVOLUTION", report["mutation_permit"]["type"])


class ArchitectureConstraintsAssumptionTests(unittest.TestCase):
    """PR-6: architecture-constraints layer 级假设监视（opt-in，零行为漂移）。

    - 无 assumptions/revisit_triggers 字段的 layer（以及整份无字段的文件）不产生
      任何新判定，sources_adopted 也不新增条目——现状逐字节保持；
    - 声明了 revisit_triggers 的 layer 复用与 stack-baseline 完全相同的
      _trigger_matches（不复制规则）：命中 → machine EVOLUTION_REQUIRED，
      未命中 → ai UNCERTAIN slot；
    - 人工 ack 的 slot 在重跑后保留（merge-preserving 同管线）。
    """

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def test_layers_without_fields_change_nothing(self) -> None:
        self.project.write_architecture_constraints([
            {"layer": "shared/ui", "responsibility": "atoms", "public_api": "@/shared/ui"},
            {"layer": "features/buc", "responsibility": "features", "public_api": "@/features/buc",
             "forbidden_imports": ["@/pages"]},
        ])
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "custom function formulas"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual([], report["judgments"])
        self.assertEqual([], report["sources_adopted"], report["sources_adopted"])
        self.assertEqual("UNCERTAIN", report["overall_verdict"])

    def test_declared_trigger_hit_is_machine_evolution(self) -> None:
        self.project.write_architecture_constraints([
            {"layer": "features/formula", "responsibility": "formula features",
             "public_api": "@/features/formula",
             "assumptions": ["formula-rendering-is-display-only"],
             "revisit_triggers": ["editable-formula-required"]},
        ])
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate",
            "--requirement", "users demand editable formula cells",
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        self.assertIn("architecture-constraints", report["sources_adopted"])
        judgment = next(j for j in report["judgments"]
                        if j["subject"] == "assumption:layer:features/formula")
        self.assertEqual("machine", judgment["source"])
        self.assertEqual("EVOLUTION_REQUIRED", judgment["verdict"])
        self.assertFalse(judgment["todo_confirm"])
        self.assertIn("ACR", judgment["note"])
        self.assertEqual(
            "outputs/frontend/10_planned/architecture-constraints.yaml",
            judgment["evidence"][0]["file"],
        )
        # Machine verdict flows into the EVOLUTION permit projection.
        self.assertEqual("EVOLUTION", report["mutation_permit"]["type"])

    def test_declared_but_unmatched_trigger_leaves_ai_slot(self) -> None:
        self.project.write_architecture_constraints([
            {"layer": "features/formula", "responsibility": "formula features",
             "public_api": "@/features/formula",
             "revisit_triggers": ["editable-formula-required"]},
        ])
        result = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        slot = next(j for j in report["judgments"]
                    if j["subject"] == "assumption:layer:features/formula")
        self.assertEqual("ai", slot["source"])
        self.assertEqual("UNCERTAIN", slot["verdict"])
        self.assertTrue(slot["todo_confirm"])
        self.assertEqual("pending", slot["ack"]["status"])
        self.assertFalse(report["effective"])

    def test_acked_layer_slot_survives_reevaluate(self) -> None:
        self.project.write_architecture_constraints([
            {"layer": "features/formula", "responsibility": "formula features",
             "public_api": "@/features/formula",
             "revisit_triggers": ["editable-formula-required"]},
        ])
        first = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, first.returncode, first.stderr)
        ack = self.project.run_compiler(
            "--task", "demo-task", "--ack", "JT-assumption:layer:features-formula",
            "--by", "architect-owner",
        )
        self.assertEqual(0, ack.returncode, ack.stderr)
        again = self.project.run_compiler(
            "--task", "demo-task", "--evaluate", "--requirement", "add a login page"
        )
        self.assertEqual(0, again.returncode, again.stderr)
        merged = next(
            j for j in self.project.report()["judgments"]
            if j["subject"] == "assumption:layer:features/formula"
        )
        self.assertEqual("acked", merged["ack"]["status"])
        self.assertEqual("architect-owner", merged["ack"]["by"])


class TriggerStopwordTests(unittest.TestCase):
    """测试盲区补测：停用词表真实生效（全短语不子串命中时才兜底到关键词）。

    A trigger whose every token is either a stopword or len<5 must NOT match,
    even when those words appear (discontiguously) in the requirement.
    """

    def test_all_stopword_trigger_tokens_never_match(self) -> None:
        module = _load_compiler()
        norm_text, norm_tokens = module._normalize_text(
            "the feature needs required support for reporting"
        )
        # All three trigger tokens are stopwords; the full phrase is not a
        # substring of the requirement.
        self.assertFalse(
            module._trigger_matches("support-required-needed", norm_text, norm_tokens)
        )

    def test_short_non_stopword_tokens_alone_never_match(self) -> None:
        module = _load_compiler()
        norm_text, norm_tokens = module._normalize_text(
            "use an api and key pair for the grid"
        )
        # api / key are not stopwords but both len<5 -> no keyword fallback,
        # and "api key" is not a contiguous substring either.
        self.assertFalse(
            module._trigger_matches("api-key", norm_text, norm_tokens)
        )

    def test_real_keyword_still_matches_without_substring(self) -> None:
        module = _load_compiler()
        norm_text, norm_tokens = module._normalize_text(
            "the licensing is now unacceptable for us"
        )
        # "licensing unacceptable" is not a contiguous substring, but both
        # tokens are len>=5 non-stopwords -> keyword path matches.
        self.assertTrue(
            module._trigger_matches("licensing-unacceptable", norm_text, norm_tokens)
        )


class S6ReliabilityScenarioTests(unittest.TestCase):
    """S6: ai SATISFIED 无 evidence -> fail-closed；未 ack -> 不激活 NO-OP。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_readiness()
        self.project.write_gap_checklist()
        # Baseline: an honest machine-only SATISFIED report to mutate.
        self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.base = self.project.report()

    def _ai_judgment(self, evidence: list) -> dict:
        return {
            "judgment_id": "JT-semantic:ux",
            "subject": "semantic:ux",
            "verdict": "SATISFIED",
            "source": "ai",
            "todo_confirm": False,
            "evidence": evidence,
            "ack": {"status": "pending", "by": "", "at": ""},
        }

    def _resync(self, judgments: list, overall: str = "SATISFIED",
                effective: bool = False, permit_type: str = "NONE") -> None:
        document = dict(self.base)
        document["judgments"] = judgments
        document["overall_verdict"] = overall
        document["effective"] = effective
        document["mutation_permit"]["type"] = permit_type
        document["mutation_permit"]["status"] = (
            "ACTIVE" if effective else "PENDING_ACK"
        )
        self.project.write_report(document)

    def test_machine_evidence_value_mismatch_fails(self) -> None:
        """P3-7 (PM-OUT-06): machine evidence is read back by value, not only by file existence."""
        check = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(0, check.returncode, check.stdout)
        self.project.write_readiness(status="DRAFT")
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode, result.stdout)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(
            any("pages[PAGE.DETAIL].status" in error and "DRAFT" in error and "READY" in error for error in errors),
            errors,
        )

    def test_ai_satisfied_without_evidence_fails_check(self) -> None:
        self._resync(self.base["judgments"] + [self._ai_judgment([])])
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(any("evidence" in error for error in errors), errors)

    def test_ai_satisfied_with_fabricated_file_fails_check(self) -> None:
        fabricated = [{
            "file": "outputs/frontend/10_planned/does-not-exist.yaml",
            "field": "x", "value": "y",
        }]
        self._resync(self.base["judgments"] + [self._ai_judgment(fabricated)])
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(any("不存在" in error for error in errors), errors)

    def test_pending_ai_is_legal_but_not_effective(self) -> None:
        evidence = [{
            "file": "outputs/frontend/10_planned/page-readiness-registry.yaml",
            "field": "pages[PAGE.DETAIL].status", "value": "READY",
        }]
        self._resync(self.base["judgments"] + [self._ai_judgment(evidence)])
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(0, result.returncode, result.stdout)  # pending is legal
        report = self.project.report()
        self.assertFalse(report["effective"])
        self.assertEqual("PENDING_ACK", report["mutation_permit"]["status"])

    def test_acked_ai_becomes_effective(self) -> None:
        evidence = [{
            "file": "outputs/frontend/10_planned/page-readiness-registry.yaml",
            "field": "pages[PAGE.DETAIL].status", "value": "READY",
        }]
        self._resync(self.base["judgments"] + [self._ai_judgment(evidence)])
        ack = self.project.run_compiler(
            "--task", "demo-task", "--ack", "JT-semantic:ux", "--by", "frontend-owner"
        )
        self.assertEqual(0, ack.returncode, ack.stderr)
        self.assertTrue(self.project.report()["effective"])

    def test_vocabulary_drift_fails_closed(self) -> None:
        bogus = self._ai_judgment([{
            "file": "outputs/frontend/10_planned/page-readiness-registry.yaml",
            "field": "x", "value": "y",
        }])
        bogus["verdict"] = "HAPPY"
        self._resync(self.base["judgments"] + [bogus], overall="HAPPY")
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(
            any("decision-vocabulary" in error for error in errors), errors
        )

    def test_permit_type_mismatch_fails_closed(self) -> None:
        document = dict(self.base)
        document["mutation_permit"]["type"] = "LIMITED"  # SATISFIED must derive NONE
        document["mutation_permit"]["scope"]["allowed"] = [
            "outputs/frontend/10_planned/page-readiness-registry.yaml"
        ]
        self.project.write_report(document)
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(any("LIMITED" in error and "NONE" in error for error in errors), errors)

    def test_machine_judgment_with_pending_ack_fails_closed(self) -> None:
        document = dict(self.base)
        document["judgments"][0]["ack"]["status"] = "pending"
        document["effective"] = False
        document["mutation_permit"]["status"] = "PENDING_ACK"
        self.project.write_report(document)
        result = self.project.run_compiler("--task", "demo-task", "--check")
        self.assertEqual(1, result.returncode)
        errors = json.loads(result.stdout)["errors"]
        self.assertTrue(any("not_required" in error for error in errors), errors)


class MergePreservingTests(unittest.TestCase):
    """Re-evaluate must preserve human/ai content (machine data refreshes)."""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_readiness()
        self.lc = self.project.planned / "00_lifecycle.yaml"
        self.lc.write_text("{}", encoding="utf-8")

    def test_ai_judgment_and_ack_survive_reevaluate(self) -> None:
        self.project.run_compiler("--task", "demo-task", "--evaluate")
        document = self.project.report()
        document["judgments"].append({
            "judgment_id": "JT-semantic:extra",
            "subject": "semantic:extra",
            "verdict": "SATISFIED",
            "source": "ai",
            "todo_confirm": False,
            "evidence": [{
                "file": "outputs/frontend/10_planned/00_lifecycle.yaml",
                "field": "gates", "value": "reviewed",
            }],
            "note": "human semantic judgment",
            "ack": {"status": "acked", "by": "owner", "at": "2026-08-24T00:00:00+00:00"},
        })
        self.project.write_report(document)
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        merged = self.project.report()
        ids = [j["judgment_id"] for j in merged["judgments"]]
        self.assertIn("JT-semantic:extra", ids)
        preserved = next(j for j in merged["judgments"] if j["judgment_id"] == "JT-semantic:extra")
        self.assertEqual("acked", preserved["ack"]["status"])
        # An acked ai judgment keeps the report effective.
        self.assertTrue(merged["effective"])

    def test_machine_judgments_refresh_when_facts_change(self) -> None:
        self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual("SATISFIED", self.project.report()["overall_verdict"])
        # The human marks a dimension incomplete -> machine verdict must follow.
        self.project.write_readiness(dims={"state_complete": False})
        result = self.project.run_compiler("--task", "demo-task", "--evaluate")
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.project.report()
        self.assertEqual("GAP", report["overall_verdict"])
        self.assertEqual("LIMITED", report["mutation_permit"]["type"])


class _HookProject:
    """A consumer project with the generated write-gate hook installed."""

    TASK_DIR_NAME = "fe-task"

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        installer = _load_installer()
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        self.hook = hooks / "frontend-write-gate.py"
        self.hook.write_text(installer.WRITE_GATE_HOOK_INJECTION, encoding="utf-8")
        (self.root / ".git").mkdir()
        common = self.root / ".trellis" / "scripts" / "common"
        common.mkdir(parents=True)
        (common / "__init__.py").write_text("", encoding="utf-8")
        task_dir = self.root / ".trellis" / "tasks" / self.TASK_DIR_NAME
        task_dir.mkdir(parents=True)
        (common / "active_task.py").write_text(
            "class _R:\n"
            "    def __init__(self, task_path, stale):\n"
            "        self.task_path = task_path; self.stale = stale\n"
            "def resolve_active_task(root, input_data, platform=None):\n"
            "    return _R('.trellis/tasks/fe-task', False)\n",
            encoding="utf-8",
        )
        self.task_dir = task_dir
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)
        # P1-5: "P2 passed" is a real, current authorization materialized over
        # the final planned state right before the hook runs.
        self._p2 = DeferredP2(self.root)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def write_task(self, gate_status: str) -> None:
        (self.task_dir / "task.json").write_text(
            json.dumps({
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": gate_status, "stage": "P2"},
            }),
            encoding="utf-8",
        )

    def write_lifecycle(self, p2_state: str) -> None:
        if p2_state == "passed":
            self._p2.request()
            return
        (self.planned / "00_lifecycle.yaml").write_text(
            json.dumps({"gates": {"P2": {"state": p2_state}}}), encoding="utf-8"
        )

    def write_passing_factsources(self) -> None:
        """Every factsource the planner gate requires, empty-but-valid."""
        for name, body in (
            ("component-selection-register.yaml", {"component_selections": []}),
            ("architecture-constraints.yaml", {"layers": []}),
            ("state-ownership-matrix.yaml", {"states": []}),
            ("vendor-adapter-registry.yaml", {"libraries": []}),
            ("api-error-mapping.yaml",
             {"mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}]}),
            ("mock-contract.yaml",
             {"scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                             "contract_version": "v1", "status": "active"}]}),
            ("formatter-registry.yaml",
             {"formatters": [{"category": "money", "policy_id": "money-formatter"}]}),
            ("component-registry.yaml",
             {"components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮",
                              "category": "control"}]}),
            ("pattern-registry.yaml",
             {"patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏",
                            "composes": ["CONTROL.BUTTON"]}]}),
            ("style-ownership-registry.yaml",
             {"global_entry": "src/styles/index.css",
              "layers": [{"scope": "global-reset", "owner": "src/styles"}],
              "design_baseline": {"status": "confirmed", "baseline_source": "manual",
                                  "source_ref": "", "confirmed_by": "test",
                                  "confirmed_at": "2026-08-04T00:00:00+00:00",
                                  "notes": ""}}),
            ("application-shell-registry.yaml",
             {"shell_name": "master-shell",
              "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full",
                         "owner": "AppLayout"}]}),
            ("page-template-registry.yaml",
             {"templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页",
                             "regions": ["REGION.PAGE_HEADER"]}]}),
            ("page-anatomy-registry.yaml",
             {"slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
            ("action-placement-registry.yaml",
             {"actions": [{"id": "ACTION.BACK",
                           "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
            ("navigation-transition-registry.yaml", {"transitions": []}),
            ("api-requirement-registry.yaml",
             {"requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query",
                                "status": "PROPOSED",
                                "source": {"page": "PAGE.EXAMPLE"}}]}),
        ):
            (self.planned / name).write_text(json.dumps(body), encoding="utf-8")

    def write_report(self, effective: bool, permit_type: str,
                     verdict: str = "SATISFIED", allowed: list | None = None) -> None:
        report_dir = self.planned / "existing-truth"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / f"{self.TASK_DIR_NAME}.yaml").write_text(
            json.dumps({
                "document_type": "existing-truth-report", "schema_version": 1,
                "task_id": self.TASK_DIR_NAME,
                "effective": effective, "overall_verdict": verdict,
                "mutation_permit": {
                    "type": permit_type,
                    "scope": {"allowed": allowed or [], "denied": []},
                },
            }),
            encoding="utf-8",
        )

    def run_hook(self, file_path: Path) -> bytes:
        self._p2.materialize()
        payload = json.dumps({
            "tool_name": "Edit",
            "tool_input": {"file_path": str(file_path)},
            "cwd": str(self.root),
        })
        completed = subprocess.run(
            [sys.executable, str(self.hook)],
            input=payload.encode("utf-8"), capture_output=True, timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(
                f"hook exited {completed.returncode}: {completed.stderr.decode('utf-8', 'replace')}"
            )
        return completed.stdout


class HookBackwardCompatibilityTests(unittest.TestCase):
    """PRD 12.3: 无 existing-truth 报告时 hook 输出与改前逐字节一致。"""

    def setUp(self) -> None:
        self.project = _HookProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_task(gate_status="pending")
        self.project.write_lifecycle(p2_state="pending")

    @staticmethod
    def _normalize(data: bytes) -> bytes:
        return data.replace(b"\r\n", b"\n")

    def test_outputs_path_allow_bytes_are_unchanged(self) -> None:
        out = self.project.run_hook(self.project.root / "outputs" / "frontend" / "x.ts")
        self.assertEqual(
            self._normalize(PINNED_ALLOW_BYTES), self._normalize(out), out
        )

    def test_source_path_deny_bytes_are_unchanged(self) -> None:
        out = self.project.run_hook(self.project.root / "src" / "app.ts")
        self.assertEqual(
            self._normalize(PINNED_DENY_BYTES), self._normalize(out), out
        )


class HookNoOpInteropTests(unittest.TestCase):
    """S5/S6 end-to-end through the real generated hook subprocess."""

    def setUp(self) -> None:
        self.project = _HookProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_task(gate_status="passed")
        self.project.write_lifecycle(p2_state="passed")
        self.project.write_passing_factsources()

    def _decision(self, out: bytes) -> str:
        return json.loads(out.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"]

    def test_s5_effective_noop_denies_outputs_and_allows_source(self) -> None:
        self.project.write_report(effective=True, permit_type="NONE", verdict="SATISFIED")
        outputs_out = self.project.run_hook(
            self.project.planned / "00_lifecycle.yaml"
        )
        self.assertEqual("deny", self._decision(outputs_out))
        reason = json.loads(outputs_out.decode("utf-8"))["hookSpecificOutput"][
            "permissionDecisionReason"
        ]
        self.assertIn("NO-OP", reason)
        self.assertIn("Mutation", reason)
        # Source writes keep flowing: development is allowed (NO-OP success).
        source_out = self.project.run_hook(self.project.root / "src" / "app.ts")
        self.assertEqual("allow", self._decision(source_out))

    def test_s5_noop_does_not_deny_bp_or_backend_outputs(self) -> None:
        """P2-5: the frontend NO-OP verdict only covers frontend-owned output roots."""
        self.project.write_report(effective=True, permit_type="NONE", verdict="SATISFIED")
        for relative in (
            "outputs/bp/10_working/03_business-semantic-model.yaml",
            "outputs/backend/20_verified/08-current-state.yaml",
            "outputs/handoffs/backend-to-frontend/response.yaml",
            "outputs/audit/maintenance-current-state.yaml",
        ):
            with self.subTest(path=relative):
                out = self.project.run_hook(self.project.root / relative)
                self.assertEqual("allow", self._decision(out))
        for relative in (
            "outputs/frontend/10_planned/00_lifecycle.yaml",
            "outputs/handoffs/frontend-to-backend/source/FEATURE.yaml",
            "outputs/handoffs/frontend-to-bp/feedback.yaml",
        ):
            with self.subTest(path=relative):
                out = self.project.run_hook(self.project.root / relative)
                self.assertEqual("deny", self._decision(out))

    def test_limited_permit_does_not_deny_backend_outputs(self) -> None:
        self.project.write_report(
            effective=True, permit_type="LIMITED", verdict="GAP",
            allowed=["outputs/frontend/10_planned/frontend-gap-checklist.yaml"],
        )
        out = self.project.run_hook(self.project.root / "outputs/backend/10_planned/01-architecture-decision.md")
        self.assertEqual("allow", self._decision(out))

    def test_s6_not_effective_report_does_not_activate_noop(self) -> None:
        self.project.write_report(effective=False, permit_type="NONE", verdict="SATISFIED")
        out = self.project.run_hook(self.project.planned / "00_lifecycle.yaml")
        self.assertEqual("allow", self._decision(out))

    def test_limited_permit_denies_outside_allowed_scope(self) -> None:
        self.project.write_report(
            effective=True, permit_type="LIMITED", verdict="GAP",
            allowed=["outputs/frontend/10_planned/frontend-gap-checklist.yaml"],
        )
        outside = self.project.run_hook(self.project.planned / "00_lifecycle.yaml")
        self.assertEqual("deny", self._decision(outside))
        reason = json.loads(outside.decode("utf-8"))["hookSpecificOutput"][
            "permissionDecisionReason"
        ]
        self.assertIn("LIMITED", reason)
        inside = self.project.run_hook(
            self.project.planned / "frontend-gap-checklist.yaml"
        )
        self.assertEqual("allow", self._decision(inside))

    def test_report_for_other_task_is_ignored(self) -> None:
        report_dir = self.project.planned / "existing-truth"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "other-task.yaml").write_text(
            json.dumps({"effective": True, "overall_verdict": "SATISFIED",
                        "mutation_permit": {"type": "NONE"}}),
            encoding="utf-8",
        )
        out = self.project.run_hook(self.project.planned / "00_lifecycle.yaml")
        self.assertEqual("allow", self._decision(out))

    def test_unparseable_report_fails_closed_on_frontend_outputs(self) -> None:
        """P3-10 / owner ruling O9 (ratchet exception, was fail-open): the NO-OP judge cannot
        read the adopted report, so frontend-owned outputs are refused; BP outputs are not its
        verdict and stay allowed."""
        self.project.write_report(effective=True, permit_type="NONE")
        report_path = self.project.planned / "existing-truth" / "fe-task.yaml"
        report_path.write_text("{not: [valid", encoding="utf-8")
        out = self.project.run_hook(self.project.planned / "00_lifecycle.yaml")
        self.assertEqual("deny", self._decision(out))
        bp_out = self.project.run_hook(self.project.root / "outputs" / "bp" / "30_publish" / "x.yaml")
        self.assertEqual("allow", self._decision(bp_out))

    def test_s5_full_pipeline_evaluate_to_hook(self) -> None:
        """End-to-end: compiler writes the report; the hook consumes it."""
        readiness = self.project.planned / "page-readiness-registry.yaml"
        readiness.write_text(
            json.dumps({
                "document_type": "page-readiness-registry", "schema_version": 1,
                "pages": [{
                    "page_id": "PAGE.DETAIL", "status": "READY",
                    "readiness": {dim: True for dim in READINESS_DIMS},
                }],
            }),
            encoding="utf-8",
        )
        result = subprocess.run(
            [sys.executable, str(COMPILER), "--project-root", str(self.project.root),
             "--task", self.project.TASK_DIR_NAME, "--evaluate"],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual("SATISFIED", summary["overall_verdict"])
        self.assertTrue(summary["effective"])
        self.assertEqual("NONE", summary["permit_type"])
        out = self.project.run_hook(self.project.planned / "00_lifecycle.yaml")
        self.assertEqual("deny", self._decision(out))
        source_out = self.project.run_hook(self.project.root / "src" / "app.ts")
        self.assertEqual("allow", self._decision(source_out))



class FrontendOwnedPrefixContractTests(unittest.TestCase):
    def test_prefixes_match_output_ownership(self) -> None:
        import yaml

        installer = _load_installer()
        namespace: dict = {}
        exec(installer.WRITE_GATE_HOOK_INJECTION.split("def _pomaster_existing_truth_gate", 1)[0]
             .split("# pomaster:write-gate-start", 1)[1], namespace)  # noqa: S102 - constant only
        prefixes = set(namespace["_POMASTER_FRONTEND_OWNED_PREFIXES"])
        manifest = yaml.safe_load((PACKAGE_ROOT / "manifests/components.lock.yaml").read_text(encoding="utf-8"))
        frontend = next(item for item in manifest["components"] if item["component_id"] == "what-frontend-coding-should-do")
        owned = {f"{root.rstrip('/')}/" for root in frontend["output_ownership"]["active_roots"] if root.startswith("outputs/")}
        self.assertEqual(owned, prefixes)
        ownership_doc = (PACKAGE_ROOT / "references/output-ownership.md").read_text(encoding="utf-8")
        for prefix in prefixes:
            self.assertIn(f"`{prefix}**`", ownership_doc)


if __name__ == "__main__":
    unittest.main()
