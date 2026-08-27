"""Integration tests for manage_acr.py + the value-side ACR closure (PR-6).

Scenario coverage (PRD chapter 0 regression anchors):

- S8 全链: requirement hits FORMULA.ENGINE revisit_trigger -> EVOLUTION_REQUIRED
  -> ACR create/review/approve(lane-gated)/baseline-update(CAS) -> spec-update ->
  allow-implementation -> re-evaluation is NO LONGER EVOLUTION_REQUIRED (the
  updated assumptions close the loop).
- S8 反例: skipping the ACR and flipping stack-baseline straight to MIGRATING
  is blocked by validate_architecture_baseline.check_acr_linkage (only active
  once acr-ledger.yaml is adopted - backward compatibility otherwise).
- S7 可达性: a reasonable requirement stuck at L3/L1 walks into ACR create
  successfully (any lane may submit; guided next steps instead of dead ends).
- state machine fail-closed: skipped transitions, post-REJECTED advances,
  duplicate/malformed ids, missing reasons, lane authority (authority-map
  owner resolution with the architect default).
- Deviation Permit expiry: expired-uncleared ACTIVE = blocker; open / cleared /
  unverifiable-human-condition are reported honestly (never guessed).
- scaffold opt-in bootstrap (dry-run default, confirm writes, merge-preserving).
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
TOOL = PACKAGE_ROOT / "components/what-architect-should-do/scripts/manage_acr.py"
VALIDATOR = PACKAGE_ROOT / "components/what-architect-should-do/scripts/validate_architecture_baseline.py"
COMPILER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/evaluate_existing_truth.py"
PLANNED = Path("outputs/frontend/10_planned")

# 演进评估 15 项（GPT inventory §D）完整填充版。
IMPACT_FULL = {
    "trigger": "support custom function in formulas",
    "existing_assumption": "formula-set-is-fixed",
    "broken_assumption": "用户需要自定义公式，固定公式集假设失效",
    "current_limitation": "固定公式表无法扩展",
    "proposed_capability": "Restricted DSL formula engine",
    "owner_layer": "calculation",
    "api": "/formulas CRUD 新增 DSL 字段",
    "data": "formula_definition 列新增 dsl_ast",
    "backend": "parser/validator/evaluator 三段式，禁 eval/new Function",
    "security": "DSL 白名单函数表 + 步骤上限",
    "performance": "AST 编译缓存，热路径零正则",
    "migration": "内置公式分批转译，legacy 只读窗口",
    "compatibility": "旧公式语义快照回归",
    "test": "golden corpus + fuzz parser",
    "rollback": "feature flag 关闭即回退固定公式路径",
}


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Project:
    """Consumer project fixture: planned factsources + managed subprocess runs."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / PLANNED
        self.planned.mkdir(parents=True)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    # -- runs ---------------------------------------------------------------

    def run(self, *args: str, tool: Path = TOOL) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(tool), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    def scaffold(self) -> subprocess.CompletedProcess:
        return self.run("scaffold", "--confirm")

    def write_json(self, name: str, document) -> Path:
        target = self.root / PLANNED / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def read_json(self, name: str):
        return json.loads((self.root / PLANNED / name).read_text(encoding="utf-8"))

    def payload(self, result: subprocess.CompletedProcess) -> dict:
        stream = result.stdout if result.stdout.strip() else result.stderr
        return json.loads(stream)

    # -- factsource fixtures -------------------------------------------------

    def write_authority_map(self, owner_lane: str = "architect") -> None:
        self.write_json("authority-map.yaml", {
            "document_type": "authority-map", "schema_version": 1,
            "fact_types": [
                {"fact_type": "technology_selection", "owner_lane": owner_lane,
                 "source_pattern": f"{PLANNED.as_posix()}/stack-baseline.yaml"},
                {"fact_type": "architecture_baseline", "owner_lane": owner_lane,
                 "source_pattern": f"{PLANNED.as_posix()}/architecture-constraints.yaml"},
            ],
        })

    def write_stack_baseline(self, entries: list | None = None) -> None:
        self.write_json("stack-baseline.yaml", {
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": entries if entries is not None else [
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
            ],
        })

    @staticmethod
    def formula_engine_updates(**overrides) -> dict:
        updates = {
            "technology": {"old_value": "fixed-formula", "new_value": "formula-engine-dsl"},
            "status": {"old_value": "CURRENT", "new_value": "MIGRATING"},
            "supersedes": {"old_value": None, "new_value": "fixed-formula"},
            "assumptions": {
                "old_value": ["formula-set-is-fixed"],
                "new_value": ["restricted-dsl-parser-required"],
            },
            "revisit_triggers": {
                "old_value": ["custom-function-required"],
                "new_value": ["dsl-bypass-attempt"],
            },
        }
        updates.update(overrides)
        return updates

    def formula_engine_document(self, **kwargs) -> dict:
        document = {
            "impact_assessment": dict(IMPACT_FULL),
            "baseline_change": {
                "target": "stack-baseline",
                "capability_id": "FORMULA.ENGINE",
                "updates": self.formula_engine_updates(),
            },
            "migration_plan": [
                {"step": "introduce formula-engine-dsl parser behind flag", "done": False},
                {"step": "migrate builtin formulas to dsl", "done": False},
            ],
            "deviations": ["DEV-001"],
        }
        document.update(kwargs)
        return document

    def write_deviation_permits(self, permits: list | None = None) -> None:
        self.write_json("deviation-permits.yaml", {
            "document_type": "deviation-permits", "schema_version": 1,
            "permits": permits if permits is not None else [{
                "id": "DEV-001", "type": "deviation",
                "holder": "frontend-team",
                "reason": "迁移窗口内 legacy 固定公式只读暂存",
                "bound_to": "ACR-001",
                "scope": {"allowed": ["src/formula/legacy"], "denied": []},
                "granted_by": "architect",
                "expires_when": "event:migration-complete:ACR-001",
                "status": "ACTIVE",
                "allowed_legacy": ["src/formula/legacy/calc.ts"],
                "restrictions": ["legacy 路径只读，禁止新页面引用"],
                "new_forbidden": ["禁止新代码绕过 DSL 直接实现公式求值"],
            }],
        })


def _create(project: _Project, *, lane: str = "frontend", acr_id: str | None = "ACR-001",
            document: dict | None = None) -> subprocess.CompletedProcess:
    args = ["create", "--title", "公式引擎支持自定义函数 DSL", "--lane", lane,
            "--trigger-text", "support custom function in formulas",
            "--source-ref", f"{PLANNED.as_posix()}/stack-baseline.yaml entries[FORMULA.ENGINE].revisit_triggers"]
    if acr_id:
        args += ["--acr-id", acr_id]
    if document is not None:
        document_path = project.root / "_acr-document.json"
        document_path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        args += ["--document", str(document_path)]
    return project.run(*args)


def _walk_to_approved(project: _Project, decision_lane: str = "architect",
                      reviewer: str = "backend") -> subprocess.CompletedProcess:
    review = project.run("review", "--acr", "ACR-001", "--by", reviewer)
    assert review.returncode == 0, review.stdout + review.stderr
    return project.run("approve", "--acr", "ACR-001", "--lane", decision_lane)


class ScaffoldTests(unittest.TestCase):
    """Opt-in bootstrap: dry-run default, confirm writes, merge-preserving."""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)

    def test_scaffold_dry_run_writes_nothing(self) -> None:
        result = self.project.run("scaffold")
        self.assertEqual(0, result.returncode, result.stderr)
        payload = self.project.payload(result)
        self.assertTrue(payload["scaffold"]["dry_run"])
        self.assertFalse((self.project.planned / "acr-ledger.yaml").exists())

    def test_scaffold_confirm_creates_then_preserves(self) -> None:
        result = self.project.scaffold()
        self.assertEqual(0, result.returncode, result.stderr)
        ledger_path = self.project.planned / "acr-ledger.yaml"
        permits_path = self.project.planned / "deviation-permits.yaml"
        self.assertTrue(ledger_path.is_file() and permits_path.is_file())
        self.assertEqual({"acr-ledger", "deviation-permits"}, {
            self.project.read_json("acr-ledger.yaml")["document_type"],
            self.project.read_json("deviation-permits.yaml")["document_type"],
        })
        # Re-scaffold never overwrites (merge-preserving precedent).
        again = self.project.run("scaffold", "--confirm")
        payload = self.project.payload(again)
        self.assertEqual(
            ["exists-preserved", "exists-preserved"],
            sorted(change["status"] for change in payload["scaffold"]["changes"]),
        )

    def test_adopted_empty_ledger_passes_check_silently_ok(self) -> None:
        self.project.scaffold()
        result = self.project.run("check")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertTrue(self.project.payload(result)["ok"])


class CreateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()

    def test_create_assigns_status_and_next_guidance(self) -> None:
        result = _create(self.project, acr_id=None)
        self.assertEqual(0, result.returncode, result.stderr)
        payload = self.project.payload(result)
        self.assertEqual("ACR-001", payload["acr_id"])
        self.assertEqual("PROPOSED", payload["status"])
        self.assertEqual("review", payload["next"])
        ledger = self.project.read_json("acr-ledger.yaml")
        entry = ledger["entries"][0]
        self.assertEqual("frontend", entry["submitted_by"])
        self.assertTrue(entry["submitted_at"])
        self.assertIn("custom function", entry["trigger"]["description"])
        self.assertIn("stack-baseline.yaml", entry["trigger"]["source_ref"])

    def test_auto_ids_increase_and_duplicates_rejected(self) -> None:
        self.assertEqual(0, _create(self.project, acr_id=None).returncode)
        duplicate = _create(self.project)
        self.assertEqual(1, duplicate.returncode)
        self.assertIn("重复", self.project.payload(duplicate)["errors"][0])
        third = _create(self.project, acr_id=None, document=None)
        self.assertEqual(0, third.returncode, third.stderr)
        # The failed duplicate did not consume the number.
        self.assertEqual("ACR-002", self.project.payload(third)["acr_id"])

    def test_invalid_acr_id_format_rejected(self) -> None:
        result = _create(self.project, acr_id="acr-one")
        self.assertEqual(1, result.returncode)
        self.assertIn("pattern", self.project.payload(result)["errors"][0])

    def test_trigger_description_is_required(self) -> None:
        document_path = self.project.root / "_empty.json"
        document_path.write_text(json.dumps({}), encoding="utf-8")
        result = self.project.run(
            "create", "--title", "x", "--lane", "frontend",
            "--document", str(document_path),
        )
        self.assertEqual(1, result.returncode)
        self.assertIn("--trigger-text", self.project.payload(result)["errors"][0])

    def test_unknown_impact_key_rejected(self) -> None:
        document = self.project.formula_engine_document()
        document["impact_assessment"]["politics"] = "不需要"
        result = _create(self.project, document=document)
        self.assertEqual(1, result.returncode)
        self.assertIn("未知评估项", self.project.payload(result)["errors"][0])

    def test_structured_document_merged_on_create(self) -> None:
        self.project.write_deviation_permits()  # hosts the referenced DEV-001
        result = _create(self.project, document=self.project.formula_engine_document())
        self.assertEqual(0, result.returncode, result.stderr)
        entry = self.project.read_json("acr-ledger.yaml")["entries"][0]
        self.assertIn("migration_plan", entry)
        self.assertIn("baseline_change", entry)
        self.assertEqual(["DEV-001"], entry["deviations"])
        check = self.project.run("check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)


class StateMachineFailClosedTests(unittest.TestCase):
    """跳步拒绝 / REJECTED 终态 / 非前置状态一律拒（fail-closed）。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()
        created = _create(self.project, document=self.project.formula_engine_document())
        self.assertEqual(0, created.returncode, created.stderr)

    def test_approve_directly_after_create_is_a_skipped_step(self) -> None:
        result = self.project.run("approve", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(1, result.returncode)
        self.assertIn("跳步", self.project.payload(result)["errors"][0])
        self.assertIn("REVIEWED", self.project.payload(result)["errors"][0])

    def test_two_hop_skip_is_refused_with_full_chain_hint(self) -> None:
        self.assertEqual(0, self.project.run("review", "--acr", "ACR-001", "--by", "backend").returncode)
        result = self.project.run("spec-update", "--acr", "ACR-001", "--by", "backend")
        self.assertEqual(1, result.returncode)
        self.assertIn("BASELINE_UPDATED", self.project.payload(result)["errors"][0])

    def test_baseline_update_requires_prior_approval(self) -> None:
        result = self.project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(1, result.returncode)
        self.assertIn("APPROVED", self.project.payload(result)["errors"][0])

    def test_reject_requires_reason_and_is_terminal(self) -> None:
        reasonless = self.project.run("reject", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(1, reasonless.returncode)
        self.assertIn("--reason", self.project.payload(reasonless)["errors"][0])

        rejected = self.project.run("reject", "--acr", "ACR-001", "--lane", "architect", "--reason", "性价比不足，维持固定公式")
        self.assertEqual(0, rejected.returncode, rejected.stderr)
        payload = self.project.payload(rejected)
        self.assertEqual("REJECTED", payload["status"])
        self.assertIn("性价比", payload["rejection_reason"])

        entry = self.project.read_json("acr-ledger.yaml")["entries"][0]
        self.assertEqual("REJECTED", entry["status"])
        for action in (
            ["review", "--by", "backend"],
            ["approve", "--lane", "architect"],
            ["reject", "--lane", "architect", "--reason", "again"],
            ["spec-update", "--by", "backend"],
            ["allow-implementation", "--by", "backend"],
            ["baseline-update", "--lane", "architect"],
        ):
            result = self.project.run(*action[:1], "--acr", "ACR-001", *action[1:])
            self.assertEqual(1, result.returncode, action)
            self.assertIn("终态", self.project.payload(result)["errors"][0])


class LaneAuthorityTests(unittest.TestCase):
    """approve/baseline-update 按 authority-map owner lane 校验（显式 --lane 强制）。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()
        created = _create(self.project, document=self.project.formula_engine_document())
        self.assertEqual(0, created.returncode, created.stderr)
        self.assertEqual(0, self.project.run("review", "--acr", "ACR-001", "--by", "backend").returncode)

    def test_non_owner_lane_cannot_approve_without_map(self) -> None:
        result = self.project.run("approve", "--acr", "ACR-001", "--lane", "frontend")
        self.assertEqual(1, result.returncode)
        message = self.project.payload(result)["errors"][0]
        self.assertIn("architect", message)

    def test_authority_map_owner_is_honored_over_default(self) -> None:
        # Consumer maps technology decisions to the BP lane - the gate follows.
        self.project.write_authority_map(owner_lane="bp")
        denied = self.project.run("approve", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(1, denied.returncode)
        self.assertIn("bp", self.project.payload(denied)["errors"][0])
        granted = self.project.run("approve", "--acr", "ACR-001", "--lane", "bp")
        self.assertEqual(0, granted.returncode, granted.stderr)
        self.assertEqual(
            "bp",
            self.project.read_json("acr-ledger.yaml")["entries"][0]["decided_by"],
        )

    def test_baseline_update_lane_gate_fires_before_writes(self) -> None:
        # setUp already reviewed; approve directly as the owner.
        granted = self.project.run("approve", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(0, granted.returncode, granted.stderr)
        result = self.project.run("baseline-update", "--acr", "ACR-001", "--lane", "frontend")
        self.assertEqual(1, result.returncode)
        before = (self.project.planned / "stack-baseline.yaml").read_bytes()
        self.assertNotEqual("BASELINE_UPDATED", self.project.read_json("acr-ledger.yaml")["entries"][0]["status"])
        self.assertEqual(before, (self.project.planned / "stack-baseline.yaml").read_bytes())


class BaselineUpdateTests(unittest.TestCase):
    """CAS 写前校验 + 候选结构校验 + merge-preserving。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        # Human-owned extra field proves merge-preservation on apply.
        entries = self.project.read_json("stack-baseline.yaml")["entries"]
        entries[0]["human_note"] = "选型记录请勿覆盖"
        self.project.write_stack_baseline(entries)
        self.project.scaffold()
        created = _create(self.project, document=self.project.formula_engine_document())
        self.assertEqual(0, created.returncode, created.stderr)
        _walk_to_approved(self.project)

    def _apply(self) -> subprocess.CompletedProcess:
        return self.project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect")

    def test_apply_merges_updates_and_keeps_human_fields(self) -> None:
        result = self._apply()
        self.assertEqual(0, result.returncode, result.stderr)
        entry = self.project.read_json("acr-ledger.yaml")["entries"][0]
        self.assertEqual("BASELINE_UPDATED", entry["status"])
        self.assertTrue(entry["baseline_applied_at"])
        row = next(e for e in self.project.read_json("stack-baseline.yaml")["entries"]
                   if e["capability_id"] == "FORMULA.ENGINE")
        self.assertEqual("formula-engine-dsl", row["technology"])
        self.assertEqual("MIGRATING", row["status"])
        self.assertEqual("fixed-formula", row["supersedes"])
        self.assertEqual(["restricted-dsl-parser-required"], row["assumptions"])
        self.assertEqual(["dsl-bypass-attempt"], row["revisit_triggers"])
        self.assertEqual("选型记录请勿覆盖", row["human_note"])
        self.assertEqual("ACR-001", row.get("acr_id"), "apply 必须留下治理追踪 id")

    def test_stale_old_value_aborts_the_whole_write(self) -> None:
        drifted = self.project.read_json("stack-baseline.yaml")
        drifted["entries"][0]["technology"] = "someone-edited-me"
        path = self.project.root / PLANNED / "stack-baseline.yaml"
        path.write_text(json.dumps(drifted, ensure_ascii=False, indent=2), encoding="utf-8")
        mutated_bytes = path.read_bytes()
        result = self._apply()
        self.assertEqual(1, result.returncode)
        message = "\n".join(self.project.payload(result)["errors"])
        self.assertIn("CAS", message)
        self.assertIn("并发漂移", message)
        self.assertEqual(mutated_bytes, path.read_bytes(), "放弃写入时文件不得被改动")
        self.assertEqual("APPROVED", self.project.read_json("acr-ledger.yaml")["entries"][0]["status"])
        row = json.loads(path.read_text(encoding="utf-8"))["entries"][0]
        self.assertEqual("someone-edited-me", row["technology"])

    def test_illegal_candidate_baseline_aborts_before_write(self) -> None:
        """MIGRATING without supersedes fails candidate validation - no write."""
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline()
        project.scaffold()
        document = project.formula_engine_document(baseline_change={
            "target": "stack-baseline",
            "capability_id": "FORMULA.ENGINE",
            # status flips to MIGRATING but supersedes is NOT set: an illegal
            # resulting baseline that must be caught before touching disk.
            "updates": {
                "status": {"old_value": "CURRENT", "new_value": "MIGRATING"},
                "assumptions": {"old_value": ["formula-set-is-fixed"],
                                "new_value": ["restricted-dsl-parser-required"]},
                "revisit_triggers": {"old_value": ["custom-function-required"],
                                     "new_value": ["dsl-bypass-attempt"]},
            },
        })
        created = _create(project, document=document)
        self.assertEqual(0, created.returncode, created.stderr)
        _walk_to_approved(project)
        baseline_path = project.planned / "stack-baseline.yaml"
        before = baseline_path.read_bytes()

        result = project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(1, result.returncode)
        message = "\n".join(project.payload(result)["errors"])
        self.assertIn("结构校验", message)
        self.assertIn("supersedes", message)
        self.assertEqual(before, baseline_path.read_bytes())
        self.assertEqual("APPROVED", project.read_json("acr-ledger.yaml")["entries"][0]["status"])

    def test_apply_to_architecture_constraints_layer(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_json("architecture-constraints.yaml", {
            "document_type": "architecture-constraints", "schema_version": 1,
            "blueprint_sha256": "a" * 64,
            "architecture_name": "FSD",
            "layers": [
                {"layer": "shared/ui", "responsibility": "atoms", "public_api": "@/shared/ui"},
                {"layer": "features/buc", "responsibility": "buc features", "public_api": "@/features/buc"},
            ],
        })
        project.scaffold()
        document = {
            "impact_assessment": dict(IMPACT_FULL),
            "baseline_change": {
                "target": "architecture-constraints",
                "layer": "shared/ui",
                "updates": {
                    "responsibility": {"old_value": "atoms", "new_value": "design-system atoms + tokens"},
                },
            },
        }
        created = project.run(
            "create", "--title", "共享层职责扩展", "--lane", "frontend", "--acr-id", "ACR-001",
            "--trigger-text", "tokens 需要归口 shared 层",
            "--document", str(_dump(project.root, document)))
        self.assertEqual(0, created.returncode, created.stderr)
        project.write_authority_map(owner_lane="architect")
        self.assertEqual(0, project.run("review", "--acr", "ACR-001", "--by", "bp").returncode)
        applied = project.run("approve", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(0, applied.returncode, applied.stderr)
        result = project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(0, result.returncode, result.stderr)
        layer = next(l for l in project.read_json("architecture-constraints.yaml")["layers"]
                     if l["layer"] == "shared/ui")
        self.assertEqual("design-system atoms + tokens", layer["responsibility"])

    def test_referenced_layer_must_exist(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.scaffold()
        document = project.formula_engine_document(baseline_change={
            "target": "architecture-constraints",
            "layer": "does-not-exist",
            "updates": {"responsibility": {"new_value": "x"}},
        })
        created = project.run(
            "create", "--title", "错引", "--lane", "frontend", "--acr-id", "ACR-001",
            "--trigger-text", "req", "--document", str(_dump(project.root, document)))
        self.assertEqual(0, created.returncode, created.stderr)
        project.write_json("architecture-constraints.yaml", {
            "document_type": "architecture-constraints", "schema_version": 1,
            "architecture_name": "FSD",
            "layers": [{"layer": "real-layer", "responsibility": "r", "public_api": "p"}],
        })
        checked = project.run("check")
        self.assertEqual(1, checked.returncode)

    def test_applied_row_passes_the_validator(self) -> None:
        self.assertEqual(0, self._apply().returncode)
        validated = subprocess.run(
            [sys.executable, str(VALIDATOR), "--project-root", str(self.project.root)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, validated.returncode, validated.stdout + validated.stderr)
        report = json.loads(validated.stdout)
        self.assertTrue(report["ok"], report["errors"])
        self.assertTrue(report["checks"]["acr_ledger_present"])


class CasIdempotencyUnitTests(unittest.TestCase):
    """模块级单测：current==new 视为已应用（两文件写入中断后可安全重试）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module(TOOL, "manage_acr_unit")

    def test_evaluate_permit_expiry_event_forms(self) -> None:
        index = {"ACR-001": {"status": "IMPLEMENTATION_ALLOWED"}}
        state, _ = self.module.evaluate_permit_expiry(
            {"expires_when": "event:acr_implemented:ACR-001"}, index)
        self.assertEqual("expired", state)
        state, _ = self.module.evaluate_permit_expiry(
            {"expires_when": "event:acr-implemented:ACR-001"}, {})
        self.assertEqual("unverifiable", state)
        state, detail = self.module.evaluate_permit_expiry(
            {"expires_when": "event:migration-complete:ACR-001"},
            {"ACR-001": {"status": "APPROVED", "migration_plan": [{"step": "a", "done": True}, {"step": "b"}]}},
        )
        self.assertEqual("open", state)
        self.assertIn("b", detail)
        state, _ = self.module.evaluate_permit_expiry(
            {"expires_when": "event:migration_complete:ACR-001"},
            {"ACR-001": {"status": "IMPLEMENTATION_ALLOWED", "migration_plan": [{"step": "a", "done": True}]}},
        )
        self.assertEqual("expired", state)
        state, _ = self.module.evaluate_permit_expiry(
            {"expires_when": "event:migration-complete:NOPE"}, index)
        self.assertEqual("unverifiable", state)

    def test_free_form_condition_never_guesses(self) -> None:
        state, detail = self.module.evaluate_permit_expiry(
            {"expires_when": "团队评审通过后再清"}, {})
        self.assertEqual("unverifiable", state)
        self.assertIn("未满足", detail)


class DeviationPermitExpiryTests(unittest.TestCase):
    """过期未清 = blocker；未到期/不可机判如实上报；clear 留痕清偿。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()

    def _create_acr(self, deviations: list[str] | None = None) -> None:
        document = self.project.formula_engine_document(
            deviations=[] if deviations is None else deviations,
        )
        created = self.project.run(
            "create", "--title", "公式引擎支持自定义函数 DSL", "--lane", "frontend",
            "--acr-id", "ACR-001", "--trigger-text", "support custom function in formulas",
            "--document", str(_dump(self.project.root, document)),
        )
        self.assertEqual(0, created.returncode, created.stderr)

    def _to_implemented(self) -> None:
        _walk_to_approved(self.project)
        self.assertEqual(0, self.project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect").returncode)
        self.assertEqual(0, self.project.run("spec-update", "--acr", "ACR-001", "--by", "documenter").returncode)
        self.assertEqual(0, self.project.run("allow-implementation", "--acr", "ACR-001", "--by", "architect").returncode)

    def test_missing_expires_when_fails_closed(self) -> None:
        self._create_acr()
        self.project.write_deviation_permits([{
            "id": "DEV-100", "type": "deviation", "holder": "fe", "reason": "r",
            "bound_to": "ACR-001", "scope": {"allowed": [], "denied": []},
            "granted_by": "architect", "status": "ACTIVE",
        }])
        result = self.project.run("check")
        self.assertEqual(1, result.returncode)
        self.assertIn("expires_when", "\n".join(self.project.payload(result)["errors"]))

    def test_expired_uncleared_permit_blocks_until_cleared(self) -> None:
        # This ACR declares no permit references (deviations=[]) so the only
        # failure drivers are the permits themselves.
        self._create_acr(deviations=[])
        expired = {
            "id": "DEV-002", "type": "deviation", "holder": "fe", "reason": "历史遗留",
            "bound_to": "ACR-001", "scope": {"allowed": [], "denied": []},
            "granted_by": "architect", "expires_when": "2026-01-01", "status": "ACTIVE",
        }
        future = {
            "id": "DEV-003", "type": "deviation", "holder": "fe", "reason": "远期计划",
            "bound_to": "ACR-001", "scope": {"allowed": [], "denied": []},
            "granted_by": "architect", "expires_when": "2999-01-01", "status": "ACTIVE",
        }
        human_condition = {
            "id": "DEV-004", "type": "deviation", "holder": "fe", "reason": "策略过渡",
            "bound_to": "ACR-001", "scope": {"allowed": [], "denied": []},
            "granted_by": "architect", "expires_when": "等业务方书面确认后关闭", "status": "ACTIVE",
        }
        self.project.write_deviation_permits([expired, future, human_condition])
        blocked = self.project.run("check")
        self.assertEqual(1, blocked.returncode)
        errors = "\n".join(self.project.payload(blocked)["errors"])
        self.assertIn("DEV-002", errors)
        self.assertIn("过期未清", errors)
        warnings = "\n".join(self.project.payload(blocked)["warnings"])
        self.assertIn("DEV-004", warnings)
        self.assertIn("无法机器判定", warnings)

        cleared = self.project.run("clear", "--permit", "DEV-002", "--by", "architect")
        self.assertEqual(0, cleared.returncode, cleared.stderr)
        reopened_blocker_only_for_others = self.project.run("check")
        self.assertEqual(0, reopened_blocker_only_for_others.returncode,
                         reopened_blocker_only_for_others.stdout + reopened_blocker_only_for_others.stderr)
        store = self.project.read_json("deviation-permits.yaml")
        by_id = {p["id"]: p for p in store["permits"]}
        self.assertEqual("CLEARED", by_id["DEV-002"]["status"])
        self.assertEqual("architect", by_id["DEV-002"]["cleared_by"])
        again = self.project.run("clear", "--permit", "DEV-002", "--by", "architect")
        self.assertEqual(1, again.returncode)
        self.assertIn("终态", self.project.payload(again)["errors"][0])

    def test_event_backed_permit_opens_then_blocks_on_completion(self) -> None:
        self._create_acr(deviations=["DEV-001"])
        self.project.write_deviation_permits()  # DEV-001 event:migration-complete:ACR-001
        self.assertEqual(0, self.project.run("check").returncode, "事件未发生时应放行")

        self._to_implemented()
        # Entry events satisfied cr-implemented, but migration steps are NOT done.
        still_open = self.project.run("check")
        self.assertEqual(0, still_open.returncode, still_open.stdout)

        # Finish every migration step -> permit expires.
        ledger = self.project.read_json("acr-ledger.yaml")
        entry = ledger["entries"][0]
        entry["migration_plan"] = [{**step, "done": True} for step in entry["migration_plan"]]
        self.project.write_json("acr-ledger.yaml", ledger)
        blocked = self.project.run("check")
        self.assertEqual(1, blocked.returncode)
        self.assertIn("DEV-001", "\n".join(self.project.payload(blocked)["errors"]))
        self.assertIn("migration_plan", "\n".join(self.project.payload(blocked)["errors"]))

        self.assertEqual(0, self.project.run("clear", "--permit", "DEV-001", "--by", "frontend").returncode)
        self.assertEqual(0, self.project.run("check").returncode)


class LedgerConsistencyCheckTests(unittest.TestCase):
    """--check 对手改账本的 fail-closed 校验矩阵。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()

    def _entry(self, **overrides) -> dict:
        entry = {
            "acr_id": "ACR-001",
            "title": "受控变化",
            "status": "PROPOSED",
            "submitted_by": "frontend",
            "submitted_at": "2026-08-27T00:00:00+00:00",
            "trigger": {"description": "需求", "source_ref": "somewhere"},
        }
        entry.update(overrides)
        return entry

    def _write_ledger(self, entries: list) -> subprocess.CompletedProcess:
        self.project.write_json("acr-ledger.yaml", {
            "document_type": "acr-ledger", "schema_version": 1, "entries": entries,
        })
        return self.project.run("check")

    def test_vacuous_ledger_is_ok(self) -> None:
        result = self._write_ledger([])
        self.assertEqual(0, result.returncode, result.stdout)

    def _expect_error(self, entries: list, fragment: str) -> None:
        result = self._write_ledger(entries)
        self.assertEqual(1, result.returncode, (entries, result.stdout))
        self.assertIn(fragment, "\n".join(self.project.payload(result)["errors"]), entries)

    def test_bad_status(self) -> None:
        self._expect_error([self._entry(status="CURRENT")], "status 非法")

    def test_duplicate_acr_ids(self) -> None:
        self._expect_error([self._entry(), self._entry()], "重复 acr_id")

    def test_submitted_by_outside_lanes(self) -> None:
        self._expect_error([self._entry(submitted_by="qa")], "submitted_by")

    def test_approved_without_provenance_or_impact(self) -> None:
        self._expect_error(
            [self._entry(status="APPROVED")], "必须携带 reviewed_by")
        # Provenance present but the 15-item impact assessment incomplete.
        incomplete = dict(IMPACT_FULL)
        del incomplete["rollback"]
        self._expect_error(
            [self._entry(status="APPROVED", reviewed_by="bp", decided_by="architect",
                         reviewed_at="t", decided_at="t",
                         impact_assessment=incomplete)],
            "impact_assessment",
        )

    def test_stamp_lagging_status_detected(self) -> None:
        forged = self._entry(baseline_applied_at="2026-08-27T01:00:00+00:00")
        self._expect_error([forged], "不应携带 baseline_applied_at")

    def test_terminal_state_without_reason(self) -> None:
        self._expect_error([self._entry(status="REJECTED")], "rejection_reason")

    def test_rejection_reason_on_non_rejected_state(self) -> None:
        self._expect_error(
            [self._entry(rejection_reason="oops")], "不得携带 rejection_reason")

    def test_supersedes_reference_closure(self) -> None:
        self._expect_error([self._entry(supersedes="ACR-099")], "不存在")

    def test_baseline_change_capability_not_in_baseline(self) -> None:
        entry = self._entry(baseline_change={
            "target": "stack-baseline", "capability_id": "NOPE.UNKNOWN",
            "updates": {"technology": {"new_value": "x"}},
        })
        self._expect_error([entry], "不存在于")

    def test_baseline_change_missing_layer_for_constraints_target(self) -> None:
        entry = self._entry(baseline_change={
            "target": "architecture-constraints",
            "updates": {"responsibility": {"new_value": "x"}},
        })
        self._expect_error([entry], "需要 layer")

    def test_malformed_migration_step(self) -> None:
        entry = self._entry(migration_plan=[{"done": True}])
        self._expect_error([entry], "缺 step")

    def test_full_chain_entry_passes(self) -> None:
        entry = self._entry(
            status="IMPLEMENTATION_ALLOWED",
            submitted_by="frontend", reviewed_by="backend", decided_by="architect",
            reviewed_at="t1", decided_at="t2", baseline_applied_at="t3",
            spec_updated_at="t4", implementation_allowed_at="t5",
            impact_assessment=dict(IMPACT_FULL),
            baseline_change={
                "target": "stack-baseline", "capability_id": "GRID",
                "updates": {"status": {"old_value": "CURRENT", "new_value": "MIGRATING"}},
            },
        )
        result = self._write_ledger([entry])
        self.assertEqual(0, result.returncode, result.stdout)


class S8FullChainScenarioTest(unittest.TestCase):
    """S8 全链闭环 + 非 architect lane 审批拒绝 + 复跑不再是 EVOLUTION_REQUIRED。"""

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()
        self.project.scaffold()
        self.project.write_deviation_permits()

    def _evaluate(self, requirement: str | None = None) -> tuple[subprocess.CompletedProcess, dict]:
        args = ["--task", "demo-task", "--evaluate"]
        if requirement:
            args += ["--requirement", requirement]
        result = self.project.run(*args, tool=COMPILER)
        self.assertEqual(0, result.returncode, result.stderr)
        return result, self.project.read_json("existing-truth/demo-task.yaml")

    def test_requirement_breaking_assumption_walks_the_governed_path(self) -> None:
        # 1) Existing Truth Gate routes the hit to EVOLUTION_REQUIRED.
        _, report = self._evaluate("we need custom functions inside formulas now")
        self.assertEqual("EVOLUTION_REQUIRED", report["overall_verdict"])
        hit = next(j for j in report["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE")
        self.assertEqual("machine", hit["source"])

        # 2) ACR 受理：trigger 引用命中记录。
        created = _create(self.project, document=self.project.formula_engine_document())
        self.assertEqual(0, created.returncode, created.stderr)
        entry_ref = self.project.read_json("acr-ledger.yaml")["entries"][0]["trigger"]["source_ref"]
        self.assertIn("revisit_triggers", entry_ref)

        # 3) review 后非 architect lane 审批被拒，随后 owner lane 审批通过。
        self.assertEqual(0, self.project.run("review", "--acr", "ACR-001", "--by", "backend").returncode)
        denied = self.project.run("approve", "--acr", "ACR-001", "--lane", "designer")
        self.assertEqual(1, denied.returncode)
        self.assertIn("architect", self.project.payload(denied)["errors"][0])
        # 被拒的决策不得留下状态漂移——仍停在 REVIEWED。
        self.assertEqual("REVIEWED", self.project.read_json("acr-ledger.yaml")["entries"][0]["status"])
        approved = self.project.run("approve", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(0, approved.returncode, approved.stderr)
        self.assertEqual(
            "architect",
            self.project.read_json("acr-ledger.yaml")["entries"][0]["decided_by"],
        )

        # 4) baseline-update 推进基线并 CAS 校验旧值。
        applied = self.project.run("baseline-update", "--acr", "ACR-001", "--lane", "architect")
        self.assertEqual(0, applied.returncode, applied.stderr)
        row = next(e for e in self.project.read_json("stack-baseline.yaml")["entries"]
                   if e["capability_id"] == "FORMULA.ENGINE")
        self.assertEqual("MIGRATING", row["status"])
        self.assertEqual(["restricted-dsl-parser-required"], row["assumptions"])
        self.assertEqual("ACR-001", row["acr_id"])
        self.assertEqual(0, self.project.run("list").returncode)

        # 5) spec-update -> allow-implementation 全链时间戳闭环。
        self.assertEqual(0, self.project.run("spec-update", "--acr", "ACR-001", "--by", "documenter").returncode)
        done = self.project.run("allow-implementation", "--acr", "ACR-001", "--by", "architect")
        self.assertEqual(0, done.returncode, done.stderr)
        entry = self.project.read_json("acr-ledger.yaml")["entries"][0]
        self.assertEqual("IMPLEMENTATION_ALLOWED", entry["status"])
        for stamp in ("submitted_at", "reviewed_at", "decided_at", "baseline_applied_at",
                      "spec_updated_at", "implementation_allowed_at"):
            self.assertTrue(entry.get(stamp), stamp)

        # 6) 值侧校验与复跑判定：假设已更新 → 不再 EVOLUTION_REQUIRED。
        checked = self.project.run("check")
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)
        _, replay = self._evaluate()
        self.assertNotEqual("EVOLUTION_REQUIRED", replay["overall_verdict"])
        refreshed = next(j for j in replay["judgments"] if j["subject"] == "assumption:FORMULA.ENGINE")
        # The hit became an open semantic question again: NOT a machine
        # evolution verdict (the guidance text may still name the word).
        self.assertNotEqual("machine", refreshed["source"])
        self.assertNotEqual("EVOLUTION_REQUIRED", refreshed["verdict"])


class S8CounterExampleTests(unittest.TestCase):
    """跳过 ACR 直接改基线 = 未批准基线变更（ledger 采用后才激活的值侧闭环）。"""

    def _migrating_entries(self, acr_id: str | None = None) -> list:
        entry = {
            "capability_id": "DATA.EDITABLE_GRID", "technology": "mastergrid",
            "version_constraint": "^1.0.0", "owner_lane": "architect",
            "status": "MIGRATING", "supersedes": "ag-grid",
            "assumptions": ["needs-modern-virtualization"],
            "revisit_triggers": ["licensing-unacceptable"],
        }
        if acr_id:
            entry["acr_id"] = acr_id
        return [entry]

    def _validator_report(self, project: _Project) -> dict:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), "--project-root", str(project.root)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        payload = json.loads(result.stdout)
        return payload

    def test_without_ledger_the_flip_stays_legal_backward_compatible(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline(self._migrating_entries(acr_id=None))
        report = self._validator_report(project)
        self.assertTrue(report["ok"], report["errors"])
        self.assertFalse(report["checks"]["acr_ledger_present"])

    def test_adopted_ledger_blocks_unapproved_migration(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline(self._migrating_entries(acr_id=None))
        project.run("scaffold", "--confirm")
        report = self._validator_report(project)
        self.assertFalse(report["ok"])
        joined = "\n".join(report["errors"])
        self.assertIn("未批准基线变更", joined)
        self.assertIn("ACR", joined)

    def test_unknown_and_unapproved_acr_references_fail(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline(self._migrating_entries(acr_id="ACR-777"))
        project.run("scaffold", "--confirm")
        report = self._validator_report(project)
        self.assertFalse(report["ok"])
        self.assertTrue(any("ACR-777" in e and "不存在" in e for e in report["errors"]), report["errors"])

        # An existing but merely-PROPOSED ACR does not authorize the flip either.
        project.run("create", "--title", "换 grid", "--lane", "frontend",
                    "--acr-id", "ACR-001", "--trigger-text", "需求 X")
        journal = json.loads((project.planned / "acr-ledger.yaml").read_text(encoding="utf-8"))
        journal["entries"][0]["status"] = "PROPOSED"
        (project.planned / "acr-ledger.yaml").write_text(
            json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
        second = project.root / PLANNED / "stack-baseline.yaml"
        data = json.loads(second.read_text(encoding="utf-8"))
        data["entries"][0]["acr_id"] = "ACR-001"
        second.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        report = self._validator_report(project)
        self.assertFalse(report["ok"])
        self.assertTrue(any("尚未 APPROVED" in e and "PROPOSED" in e for e in report["errors"]), report["errors"])

    def test_approved_acr_link_authorizes_manual_application(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_authority_map()
        project.write_stack_baseline([
            {
                "capability_id": "DATA.EDITABLE_GRID", "technology": "handsontable",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["commercial-license-ok"],
                "revisit_triggers": ["licensing-unacceptable"],
            },
        ])
        project.run("scaffold", "--confirm")
        created = project.run(
            "create", "--title", "grid 更换", "--lane", "bp", "--acr-id", "ACR-001",
            "--trigger-text", "licensing unacceptable",
            "--document", str(_dump(project.root, {
                "impact_assessment": dict(IMPACT_FULL),
                "baseline_change": {
                    "target": "stack-baseline",
                    "capability_id": "DATA.EDITABLE_GRID",
                    "updates": BaselineUpdates.grid(),
                },
            })),
        )
        self.assertEqual(0, created.returncode, created.stderr)
        self.assertEqual(0, project.run("review", "--acr", "ACR-001", "--by", "backend").returncode)
        self.assertEqual(0, project.run("approve", "--acr", "ACR-001", "--lane", "architect").returncode)
        # Manual application of the approved change (without baseline-update):
        data_file = project.planned / "stack-baseline.yaml"
        data = json.loads(data_file.read_text(encoding="utf-8"))
        data["entries"][0].update({
            "technology": "mastergrid", "status": "MIGRATING", "supersedes": "handsontable",
            "assumptions": ["needs-modern-virtualization"],
            "revisit_triggers": ["licensing-unacceptable"],
            "acr_id": "ACR-001",
        })
        data_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        report = self._validator_report(project)
        self.assertTrue(report["ok"], report["errors"])


class BaselineUpdates:
    """Shared update payloads for the grid replacement scenario."""

    @staticmethod
    def grid() -> dict:
        return {
            "technology": {"old_value": "handsontable", "new_value": "mastergrid"},
            "status": {"old_value": "CURRENT", "new_value": "MIGRATING"},
            "supersedes": {"old_value": None, "new_value": "handsontable"},
            "assumptions": {"old_value": ["commercial-license-ok"],
                            "new_value": ["needs-modern-virtualization"]},
            "revisit_triggers": {"old_value": ["licensing-unacceptable"],
                                 "new_value": ["licensing-unacceptable"]},
        }


def _dump(root: Path, document: dict) -> str:
    path = root / "_doc.json"
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


class S7ReachabilityTest(unittest.TestCase):
    """S7：被卡住的合理需求从 ACR 入口进入而非死路（轻量受理测试）。"""

    def test_any_lane_can_open_an_acr_and_get_guidance(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline()
        project.scaffold()
        result = project.run(
            "create", "--title", "新增看板页型所需的图表引擎替换评估",
            "--lane", "frontend",
            "--trigger-text", "business asks for realtime dashboard widgets",
            "--source-ref", "PAGE.DASHBOARD requirement delta",
        )
        self.assertEqual(0, result.returncode, result.stderr)
        payload = project.payload(result)
        self.assertEqual("PROPOSED", payload["status"])
        self.assertEqual("review", payload["next"])
        self.assertIn("任意 lane", payload["note"])
        listed = project.run("list")
        rows = project.payload(listed)["entries"]
        self.assertEqual(["新增看板页型所需的图表引擎替换评估"], [row["title"] for row in rows])


class ListAndCrossReferenceTests(unittest.TestCase):
    def test_list_counts_statuses(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline()
        project.scaffold()
        for index in range(2):
            created = project.run(
                "create", "--title", f"change-{index}", "--lane", "frontend",
                "--trigger-text", "req", "--acr-id", f"ACR-00{index + 1}")
            self.assertEqual(0, created.returncode, created.stderr)
        rejected = project.run("review", "--acr", "ACR-001", "--by", "bp")
        self.assertEqual(0, rejected.returncode, rejected.stderr)
        rejected = project.run("reject", "--acr", "ACR-001", "--lane", "architect", "--reason", "duplicate effort")
        self.assertEqual(0, rejected.returncode, rejected.stderr)
        payload = project.payload(project.run("list"))
        self.assertEqual({"PROPOSED": 1, "REJECTED": 1}, payload["status_counts"])

    def test_deviations_reference_closure(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write_stack_baseline()
        project.scaffold()
        # Adopt ONLY the permits file (no matching DEV-900 anywhere).
        project.write_deviation_permits([])
        document = project.formula_engine_document(deviations=["DEV-900"])
        created = project.run(
            "create", "--title", "x", "--lane", "frontend", "--acr-id", "ACR-001",
            "--trigger-text", "req", "--document", str(_dump(project.root, document)))
        self.assertEqual(0, created.returncode, created.stderr)
        checked = project.run("check")
        self.assertEqual(1, checked.returncode)
        self.assertIn("DEV-900", "\n".join(project.payload(checked)["errors"]))


class GlobalOverridePositionTests(unittest.TestCase):
    """全局参数在「子命令前」传参不得被子命令 default 静默丢弃。

    Namespace-clobber 回归（SUPPRESS 双层定义）：--ledger / --permits /
    --stack-baseline 三个公共参数各在两个位置构造区分性调用，断言都命中
    覆盖路径而不是默认路径。
    """

    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        self.project.write_stack_baseline()  # default layout: has GRID
        # Distinguishing overrides live OUTSIDE the project's planned root.
        self.override_dir = self.project.root / "_overrides"
        self.override_dir.mkdir()

    def test_ledger_override_hits_both_positions(self) -> None:
        override = self.override_dir / "acr-ledger.yaml"
        # create is fail-closed opt-in: pre-seed the OVERRIDE skeleton so the
        # test isolates argument routing (scaffold itself has no overrides).
        override.write_text(json.dumps({
            "document_type": "acr-ledger", "schema_version": 1, "entries": [],
        }), encoding="utf-8")
        before = self.project.run(
            "--ledger", str(override), "create",
            "--title", "前位传参", "--lane", "frontend",
            "--trigger-text", "req",
        )
        self.assertEqual(0, before.returncode, before.stderr)
        self.assertTrue(
            override.is_file(), "子命令前的 --ledger 必须生效（写入覆盖路径）")
        self.assertFalse(
            (self.project.planned / "acr-ledger.yaml").exists(),
            "默认路径不得被写入")
        after = self.project.run("list", "--ledger", str(override))
        rows = self.project.payload(after)["entries"]
        self.assertEqual(["前位传参"], [row["title"] for row in rows],
                         "子命令后的 --ledger 必须读覆盖路径")

    def test_permits_override_hits_both_positions(self) -> None:
        # Override permits file contains a structurally broken permit that the
        # (absent) default layout would never report.
        override = self.override_dir / "deviation-permits.yaml"
        override.parent.mkdir(parents=True, exist_ok=True)
        override.write_text(json.dumps({
            "document_type": "deviation-permits", "schema_version": 1,
            "permits": [{
                "id": "DEV-500", "type": "deviation", "holder": "fe", "reason": "r",
                "bound_to": "ACR-001", "scope": {"allowed": [], "denied": []},
                "granted_by": "architect", "status": "ACTIVE",
            }],
        }), encoding="utf-8")
        for order, args in (
            ("before", ["--permits", str(override), "check"]),
            ("after", ["check", "--permits", str(override)]),
        ):
            result = self.project.run(*args)
            self.assertEqual(1, result.returncode, (order, result.stdout))
            errors = "\n".join(self.project.payload(result)["errors"])
            self.assertIn("DEV-500", errors, f"子命令{order}的 --permits 必须读覆盖路径")
            self.assertIn("expires_when", errors)

    def test_stack_baseline_override_hits_both_positions(self) -> None:
        self.project.scaffold()
        document_path = _dump(self.project.root, {
            "impact_assessment": dict(IMPACT_FULL),
            "baseline_change": {
                "target": "stack-baseline",
                "capability_id": "GRID",  # exists ONLY in the default baseline
                "updates": {"technology": {"old_value": "ag-grid", "new_value": "x-grid"}},
            },
        })
        created = self.project.run(
            "create", "--title", "x", "--lane", "frontend", "--acr-id", "ACR-001",
            "--trigger-text", "req", "--document", document_path)
        self.assertEqual(0, created.returncode, created.stderr)
        # The overriding stack-baseline LACKS the GRID row -> the reference
        # closure must fail against it at BOTH positions; falling back to the
        # default path would pass instead.
        override = self.override_dir / "stack-baseline.yaml"
        override.write_text(json.dumps({
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": [],  # empty on purpose
        }), encoding="utf-8")
        for order, args in (
            ("before", ["--stack-baseline", str(override), "check"]),
            ("after", ["check", "--stack-baseline", str(override)]),
        ):
            result = self.project.run(*args)
            self.assertEqual(1, result.returncode, (order, result.stdout))
            errors = "\n".join(self.project.payload(result)["errors"])
            self.assertIn("GRID", errors, f"子命令{order}的 --stack-baseline 必须读覆盖路径")


if __name__ == "__main__":
    unittest.main()
