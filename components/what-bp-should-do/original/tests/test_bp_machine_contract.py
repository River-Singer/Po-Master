from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from bp_contract import (  # noqa: E402
    BLUEPRINT_OUTPUT,
    EVENT_ROOT,
    LEGACY_MANUAL_OUTPUT,
    MANUAL_OUTPUT,
    RECEIPT_OUTPUT,
    STATUS_FIELDS,
    WORKING_FILES,
    ContractError,
    MaintenanceError,
    _records,
    atomic_write_set,
    blueprint_semantic_sha256,
    build_approval_receipt,
    compile_blueprint,
    id_list,
    plan_bp_maintenance,
    validate_approval_receipt,
    validate_blueprint,
    validate_delta,
)
from aggregate_maintenance_receipts import FIXED_COMPONENT_IDS, aggregate  # noqa: E402


COMPILE = SCRIPTS / "compile_bp_blueprint.py"
DELTA = SCRIPTS / "validate_bp_decision_delta.py"
RECEIPT = SCRIPTS / "emit_bp_maintenance_receipt.py"
APPROVAL_RECEIPT = SCRIPTS / "emit_bp_approval_receipt.py"
DERIVE_READINESS = SCRIPTS / "derive_business_readiness.py"
POMASTER = SKILL_ROOT.parents[2] / "scripts/pomaster.py"


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def status(evidence: str = "EVIDENCE-ORDER-1") -> dict[str, Any]:
    return {
        "coverage_status": "complete",
        "evidence_status": "confirmed",
        "applicability": "required",
        "maturity": "blueprint",
        "approval_state": "approved",
        "effective_state": "effective",
        "evidence_refs": [evidence],
    }


def working_bundle() -> dict[str, dict[str, Any]]:
    semantic = {
        "modules": [{"id": "MODULE-ORDER", "name": "订单管理", "summary": "订单审批业务能力", **status()}],
        "actors": [{"id": "ACTOR-OPS", "name": "运营人员", "responsibilities": ["审批订单"], **status()}],
        "goals": [{"id": "GOAL-ORDER-ACCURACY", "name": "确保订单审批准确", **status()}],
        "objects": [{"id": "OBJECT-ORDER", "name": "订单", "business_identifier": "order-number", **status()}],
        "actions": [{"id": "ACTION-APPROVE-ORDER", "name": "批准订单", **status()}],
        "rules": [{"id": "RULE-ORDER-AUTHORITY", "name": "只有获授权运营人员可审批", **status()}],
        "states": [{"id": "STATE-ORDER-PENDING", "name": "待审批", "meaning": "等待业务审批", **status()}],
        "permissions": [{"id": "PERMISSION-ORDER-APPROVE", "name": "订单审批权限", **status()}],
        "acceptances": [{
            "id": "ACCEPT-ORDER-APPROVED",
            "name": "订单审批业务验收",
            "given": "订单待审批且运营人员已获授权",
            "when": "运营人员批准订单",
            "then": "订单进入已批准业务状态并留下审计记录",
            **status(),
        }],
        "processes": [{
            "id": "PROCESS-ORDER-APPROVAL",
            "name": "订单审批流程",
            "goal_ids": ["GOAL-ORDER-ACCURACY"],
            "steps": [{
                "id": "TASK-ORDER-APPROVE",
                "kind": "user",
                "actor_ids": ["ACTOR-OPS"],
                "action_ids": ["ACTION-APPROVE-ORDER"],
                "object_ids": ["OBJECT-ORDER"],
                "rule_ids": ["RULE-ORDER-AUTHORITY"],
                "permission_ids": ["PERMISSION-ORDER-APPROVE"],
                "acceptance_ids": ["ACCEPT-ORDER-APPROVED"],
            }],
            **status(),
        }],
        "capability_scopes": [{"id": "CAPABILITY-ORDER-APPROVAL", "name": "订单审批", "process_ids": ["PROCESS-ORDER-APPROVAL"], **status()}],
        "platform_constraints": [{"id": "CONSTRAINT-ENTERPRISE-WEB", "name": "企业内网 Web 工作环境", **status()}],
        "external_system_expectations": [{
            "id": "EXTERNAL-ORDER-RECORD",
            "name": "订单主数据系统",
            "business_expectation": "保存后返回可核验的权威订单版本",
            **status(),
        }],
    }
    return {
        "source-register": {
            "schema_version": 1,
            "document_type": "source-register",
            "authority": "bp-owner",
            "sources": [{
                "id": "SOURCE-ORDER-1",
                "source_type": "approved-business-minutes",
                "source_ref": "inputs/order/approved-minutes.md",
                "evidence": [{
                    "id": "EVIDENCE-ORDER-1",
                    "locator": "approved-minutes.md#order-approval",
                    "summary": "业务负责人确认订单审批范围、角色、规则和业务验收",
                }],
            }],
        },
        "background-card": {
            "schema_version": 1,
            "document_type": "background-card",
            "authority": "bp-owner",
            "blueprint": {
                "id": "BP-ORDER",
                "version": "1.0.0",
                "issued_by": "BP-OWNER-ORDER",
                "issued_at": "2026-07-15T09:00:00+08:00",
                "artifact_state": "published",
                "approval_state": "approved",
                "effective_state": "effective",
            },
            "scope_ids": ["MODULE-ORDER"],
            "evidence_refs": ["EVIDENCE-ORDER-1"],
            "background": {
                "problem": "订单审批依赖分散沟通，业务状态与责任不清晰",
                "target_outcome": "形成可追溯的订单审批业务闭环",
                "business_boundary": "订单审批业务规则与结果，不含技术表现形式",
            },
        },
        "claim-register": {
            "schema_version": 1,
            "document_type": "claim-register",
            "authority": "bp-owner",
            "claims": [{
                "id": "CLAIM-ORDER-1",
                "claim": "获授权运营人员负责批准待审批订单",
                "claim_types": ["responsibility", "business_rule"],
                **status(),
            }],
        },
        "business-semantic-model": {
            "schema_version": 1,
            "document_type": "business-semantic-model",
            "authority": "bp-owner",
            "semantic_model": semantic,
        },
        "gap-conflict-register": {
            "schema_version": 1,
            "document_type": "gap-conflict-register",
            "authority": "bp-owner",
            "gaps": [{"id": "GAP-ORDER-NOTIFICATION", "status": "deferred", "blocking": False,
                      "affected_ids": ["MODULE-ORDER"]}],
            "conflicts": [],
        },
        "decision-register": {
            "schema_version": 1,
            "document_type": "decision-register",
            "authority": "bp-owner",
            "decisions": [{
                "id": "DECISION-ORDER-AUTHORITY",
                "version": "1.0.0",
                "decision": "订单审批必须由获授权运营人员完成",
                "status": "approved",
                "owner": "BP-OWNER-ORDER",
                "approval_ref": "APPROVAL-ORDER-1",
                "approved_at": "2026-07-15T08:30:00+08:00",
                "affected_ids": ["RULE-ORDER-AUTHORITY"],
                "evidence_refs": ["EVIDENCE-ORDER-1"],
            }],
        },
        "business-traceability-graph": {
            "schema_version": 1,
            "document_type": "business-traceability-graph",
            "authority": "bp-owner",
            "nodes": [{"id": "EVIDENCE-ORDER-1"}, {"id": "CLAIM-ORDER-1"}, {"id": "RULE-ORDER-AUTHORITY"}, {"id": "DECISION-ORDER-AUTHORITY"}],
            "edges": [
                {"id": "TRACE-ORDER-0", "source_id": "EVIDENCE-ORDER-1", "relation": "supports", "target_id": "CLAIM-ORDER-1"},
                {"id": "TRACE-ORDER-1", "source_id": "CLAIM-ORDER-1", "relation": "supports", "target_id": "RULE-ORDER-AUTHORITY"},
                {"id": "TRACE-ORDER-2", "source_id": "DECISION-ORDER-AUTHORITY", "relation": "resolves", "target_id": "RULE-ORDER-AUTHORITY"},
            ],
        },
        "business-readiness": {
            "schema_version": 1,
            "document_type": "business-readiness",
            "authority": "bp-owner",
            # P3-4: readiness is derived from the gap register (deferred, non-blocking gap -> conditional).
            "scopes": [{"id": "MODULE-ORDER", "state": "conditional", "blocker_ids": [],
                        "advisory_ids": ["GAP-ORDER-NOTIFICATION"]}],
        },
    }


def write_working_sources(root: Path, bundle: dict[str, dict[str, Any]]) -> None:
    for document_type, relative in WORKING_FILES.items():
        write_json(root / relative, bundle[document_type])


class BpMachineContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def cli(self, script: Path, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return result

    def approve_candidate(self) -> None:
        """Fixture upgrade (BP-01): maintaining a published blueprint needs a current approval receipt.

        Signs the candidate compiled from the current working sources (what the next
        maintenance publishes); these fixtures author published baselines directly, so
        the receipt is retroactive.
        """
        self.cli(
            APPROVAL_RECEIPT, "--project-root", str(self.root),
            "--approval-id", "APR-ORDER-FIXTURE", "--approver-authority", "BP-OWNER-ORDER",
            "--approver-ref", "APPROVAL-ORDER-1", "--scope-id", "MODULE-ORDER",
            "--evidence", "EVIDENCE-ORDER-1",
            "--approved-at", "2026-07-15T08:30:00+08:00", "--effective-from", "2026-07-15T08:30:00+08:00",
            "--from-working-sources", "--retroactive", "--reason", "fixture: published baseline approved after the fact",
            "--confirm",
        )

    def test_business_only_publish_is_deterministic_and_dry_run_by_default(self) -> None:
        write_working_sources(self.root, working_bundle())
        dry = self.cli(COMPILE, "--project-root", str(self.root))
        self.assertTrue(json.loads(dry.stdout)["dry_run"])
        self.assertFalse((self.root / BLUEPRINT_OUTPUT).exists())
        self.assertFalse((self.root / MANUAL_OUTPUT).exists())
        self.assertFalse((self.root / LEGACY_MANUAL_OUTPUT).exists())

        confirmed = self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        report = json.loads(confirmed.stdout)
        self.assertEqual([BLUEPRINT_OUTPUT, MANUAL_OUTPUT], report["outputs"])
        blueprint_path = self.root / BLUEPRINT_OUTPUT
        manual_path = self.root / MANUAL_OUTPUT
        blueprint = json.loads(blueprint_path.read_text(encoding="utf-8"))
        validate_blueprint(blueprint)
        self.assertEqual("bp-owner", blueprint["authority"])
        self.assertEqual("BP-ORDER", blueprint["blueprint"]["id"])
        self.assertEqual(
            {item["id"] for values in blueprint["semantic_model"].values() for item in values},
            {item["id"] for item in blueprint["inherited_statuses"]},
        )
        self.assertEqual(64, len(blueprint["blueprint"]["sha256"]))
        manual = manual_path.read_text(encoding="utf-8")
        self.assertTrue(manual.startswith("---\nid: bp-blueprint\nowner: what-bp-should-do\n"))
        self.assertIn("authority: canonical", manual)
        self.assertIn("status: verified", manual)
        self.assertIn("<!-- Source-Digest:", manual)
        self.assertNotIn("<!-- Blueprint-SHA256:", manual)
        header_lines = manual.splitlines()[:10]
        source_index = next(index for index, line in enumerate(header_lines) if line.startswith("<!-- Source-Digest:"))
        self.assertTrue(header_lines[source_index + 1].startswith("<!-- Body-SHA256:"))
        for value in ("BP 业务蓝图手册", "ACTOR-OPS", "PROCESS-ORDER-APPROVAL", "EVIDENCE-ORDER-1", "下游接手规则"):
            self.assertIn(value, manual)
        self.assertFalse((self.root / LEGACY_MANUAL_OUTPUT).exists())
        for forbidden in ("route_path", "request_schema", "file_path", "physical_tables"):
            self.assertNotIn(forbidden, blueprint_path.read_text(encoding="utf-8"))

        first = {blueprint_path: blueprint_path.read_bytes(), manual_path: manual_path.read_bytes()}
        mtimes = {path: path.stat().st_mtime_ns for path in first}
        rerun = self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        self.assertTrue(all(item["status"] == "unchanged" for item in json.loads(rerun.stdout)["plan"]))
        self.assertEqual(first, {path: path.read_bytes() for path in first})
        self.assertEqual(mtimes, {path: path.stat().st_mtime_ns for path in first})
        self.cli(COMPILE, "--project-root", str(self.root), "--check")

    def test_compile_rejects_handwritten_ready_with_blocking_gap(self) -> None:
        """P3-4 (PM-BP-06): readiness is re-derived from the gap register at compile time."""
        bundle = working_bundle()
        bundle["gap-conflict-register"]["gaps"][0].pop("blocking", None)  # unresolved, blocking by default
        bundle["business-readiness"]["scopes"] = [{"id": "MODULE-ORDER", "state": "ready", "blocker_ids": []}]
        with self.assertRaisesRegex(ContractError, "ready but unresolved blocking gaps remain: GAP-ORDER-NOTIFICATION"):
            compile_blueprint(bundle)
        write_working_sources(self.root, bundle)
        refused = self.cli(COMPILE, "--project-root", str(self.root), "--confirm", expect=1)
        self.assertIn("derive_business_readiness.py --confirm", refused.stdout)

        stale = working_bundle()
        stale["business-readiness"]["scopes"][0]["advisory_ids"] = []
        with self.assertRaisesRegex(ContractError, "not derived from the gap-conflict-register"):
            compile_blueprint(stale)

    def test_compile_accepts_derived_readiness(self) -> None:
        bundle = working_bundle()
        bundle["gap-conflict-register"]["gaps"][0].pop("blocking", None)
        bundle["business-readiness"]["scopes"] = [{"id": "MODULE-ORDER", "state": "ready", "blocker_ids": []}]
        write_working_sources(self.root, bundle)
        self.cli(DERIVE_READINESS, "--project-root", str(self.root), "--confirm")
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        published = json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))
        scope = published["business_readiness"]["scopes"][0]
        self.assertEqual(("blocked", ["GAP-ORDER-NOTIFICATION"]), (scope["state"], scope["blocker_ids"]))

    def test_invalid_authority_version_scope_status_and_ids_fail_closed(self) -> None:
        cases: list[tuple[str, Callable[[dict[str, dict[str, Any]]], None]]] = [
            ("authority", lambda bundle: bundle["business-semantic-model"].update(authority="frontend-owner")),
            ("version", lambda bundle: bundle["background-card"]["blueprint"].update(version="")),
            ("scope", lambda bundle: bundle["background-card"].update(scope_ids=[])),
            ("status", lambda bundle: bundle["business-semantic-model"]["semantic_model"]["actors"][0].update(evidence_status="assumed")),
            ("id", lambda bundle: bundle["business-semantic-model"]["semantic_model"]["actors"][0].update(id="actor-ops")),
        ]
        for name, mutate in cases:
            with self.subTest(name=name):
                candidate = working_bundle()
                mutate(candidate)
                with self.assertRaises(ContractError):
                    compile_blueprint(candidate)

    def test_frontend_api_code_and_physical_database_shapes_are_rejected(self) -> None:
        def add_collection(name: str) -> Callable[[dict[str, dict[str, Any]]], None]:
            return lambda bundle: bundle["business-semantic-model"]["semantic_model"].update({name: [{"id": "FORBIDDEN-ITEM", **status()}]})

        def add_actor_field(name: str, value: Any) -> Callable[[dict[str, dict[str, Any]]], None]:
            return lambda bundle: bundle["business-semantic-model"]["semantic_model"]["actors"][0].update({name: value})

        cases = {
            "pages": add_collection("pages"),
            "routes": add_actor_field("route", "/orders"),
            "layout": add_actor_field("layout_regions", ["main"]),
            "request-state": add_actor_field("request_states", ["loading"]),
            "edit-state": add_actor_field("edit_states", ["dirty"]),
            "mode-state": add_actor_field("mode_states", ["edit"]),
            "api-transport": add_actor_field("request_schema", {"fields": []}),
            "code-coordinate": add_actor_field("file_path", "src/orders.tsx"),
            "physical-table": add_collection("physical_tables"),
        }
        for name, mutate in cases.items():
            with self.subTest(name=name):
                candidate = working_bundle()
                mutate(candidate)
                with self.assertRaisesRegex(ContractError, "Frontend|non-business"):
                    compile_blueprint(candidate)

    def test_formal_delta_is_hash_bound_path_owned_and_deterministic(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        baseline_path = self.root / BLUEPRINT_OUTPUT
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        delta = {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-1",
                "version": "1.0.0",
                "base_blueprint_version": baseline["blueprint"]["version"],
                "base_blueprint_sha256": baseline["blueprint"]["sha256"],
                "owner": "BP-OWNER-ORDER",
                "approved_at": "2026-07-15T12:00:00+08:00",
                "approval_state": "approved",
                "approval_ref": "APPROVAL-ORDER-DELTA-1",
                "affected_ids": ["RULE-ORDER-AUTHORITY"],
                "changes": [{
                    "id": "CHANGE-ORDER-AUTHORITY-1",
                    "target_id": "RULE-ORDER-AUTHORITY",
                    "decision": "审批权限由订单业务负责人按组织授权清单授予",
                    "resolves_feedback_ids": ["FEEDBACK-ORDER-AUTHORITY"],
                }],
                "exceptions": [],
                "supersedes": [],
            },
        }
        delta_input = self.root / "inputs" / "delta.json"
        write_json(delta_input, delta)
        output = "outputs/bp/30_publish/decision-deltas/DELTA-ORDER-1.yaml"
        self.cli(DELTA, "--project-root", str(self.root), "--baseline", str(baseline_path), "--delta", str(delta_input), "--output", output)
        self.assertFalse((self.root / output).exists())
        self.cli(DELTA, "--project-root", str(self.root), "--baseline", str(baseline_path), "--delta", str(delta_input), "--output", output, "--confirm")
        first = (self.root / output).read_bytes()
        self.cli(DELTA, "--project-root", str(self.root), "--baseline", str(baseline_path), "--delta", str(delta_input), "--output", output, "--confirm")
        self.assertEqual(first, (self.root / output).read_bytes())

        stale = copy.deepcopy(delta)
        stale["delta"]["base_blueprint_sha256"] = "0" * 64
        with self.assertRaisesRegex(ContractError, "base_blueprint_sha256"):
            validate_delta(stale, baseline)
        raw_chat = copy.deepcopy(delta)
        raw_chat["authority"] = "unformalized-chat-response"
        with self.assertRaisesRegex(ContractError, "authority"):
            validate_delta(raw_chat, baseline)
        frontend_delta = copy.deepcopy(delta)
        frontend_delta["delta"]["changes"][0]["route"] = "/orders"
        with self.assertRaisesRegex(ContractError, "Frontend"):
            validate_delta(frontend_delta, baseline)
        outside = self.cli(
            DELTA, "--project-root", str(self.root), "--baseline", str(baseline_path), "--delta", str(delta_input),
            "--output", "outputs/frontend/DELTA-ORDER-1.yaml", "--confirm", expect=1,
        )
        self.assertIn("outside BP-owned roots", outside.stdout)

    def test_maintenance_receipt_is_deterministic_and_never_writes_trellis(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        changed_bundle = working_bundle()
        changed_bundle["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-updated"
        write_working_sources(self.root, changed_bundle)
        args = (
            "--project-root", str(self.root),
            "--task-id", "TASK-BP-ORDER-1",
            "--review-range", "BP-ORDER@1.0.0..delta-1",
            "--reviewed-at", "2026-07-15T15:00:00+08:00",
            "--actor", "BP-OWNER-ORDER",
            "--decision", "changed",
            "--reviewed-path", "outputs/bp/10_working/05_decision-register.yaml",
            "--affected-id", "RULE-ORDER-AUTHORITY",
            "--changed-output", "outputs/bp/30_publish/bp-blueprint.yaml",
            "--validation", "bp-machine-contract-valid",
            "--evidence", "APPROVAL-ORDER-DELTA-1",
            "--reason", "正式 BP 决定改变订单授权规则",
        )
        self.approve_candidate()
        dry = self.cli(RECEIPT, *args)
        self.assertTrue(json.loads(dry.stdout)["dry_run"])
        receipt_path = self.root / RECEIPT_OUTPUT
        self.assertFalse(receipt_path.exists())
        self.approve_candidate()
        self.cli(RECEIPT, *args, "--confirm")
        first = receipt_path.read_bytes()
        receipt = json.loads(first)
        self.assertEqual("what-bp-should-do", receipt["component_id"])
        self.assertEqual("changed", receipt["decision"])
        self.assertFalse(any(path.startswith(".trellis/") for path in receipt["reviewed_paths"]))
        self.assertEqual("bp-blueprint", receipt["subject_id"])
        self.assertEqual(receipt["event_id"], receipt["latest_event_id"])
        self.assertEqual(receipt["event_ref"], f"{EVENT_ROOT}/{receipt['event_id']}.yaml")
        for field in ("authority_sha256", "facts_sha256", "artifact_sha256", "provenance_sha256"):
            self.assertEqual(64, len(receipt[field]))
            self.assertEqual(receipt[field], receipt["hashes"][field])
        aggregate_receipts = []
        for component_id in FIXED_COMPONENT_IDS:
            if component_id == "what-bp-should-do":
                aggregate_receipts.append(receipt)
            else:
                aggregate_receipts.append({
                    "schema_version": 1,
                    "task_id": receipt["task_id"],
                    "review_range": receipt["review_range"],
                    "component_id": component_id,
                    "load_state": "not_applicable",
                    "decision": None,
                    "reviewed_paths": [],
                    "affected_stable_ids": [],
                    "changed_outputs": [],
                    "validations": [],
                    "evidence": [],
                    "reason": "BP-only aggregate fixture",
                    "blockers": [],
                })
        aggregate_result = aggregate(aggregate_receipts)
        self.assertTrue(aggregate_result["execution_ok"], aggregate_result)
        event_path = self.root / receipt["event_ref"]
        self.assertTrue(event_path.is_file())
        event_first = event_path.read_bytes()
        event_receipt_path = self.root / receipt["event_receipt_ref"]
        event_receipt_first = event_receipt_path.read_bytes()
        event_receipt = json.loads(event_receipt_first)
        self.assertEqual("bp-maintenance-event-receipt", event_receipt["document_type"])
        self.assertEqual(receipt["event_id"], event_receipt["event_id"])
        self.assertEqual(hashlib.sha256(event_receipt_first).hexdigest(), receipt["event_receipt_sha256"])
        self.approve_candidate()
        self.cli(RECEIPT, *args, "--confirm")
        self.assertEqual(first, receipt_path.read_bytes())
        self.assertEqual(event_first, event_path.read_bytes())
        self.assertEqual(event_receipt_first, event_receipt_path.read_bytes())
        self.assertEqual(1, len([path for path in (self.root / EVENT_ROOT).glob("*.yaml") if not path.name.endswith(".receipt.yaml")]))
        self.approve_candidate()
        blocked = self.cli(
            RECEIPT,
            "--project-root", str(self.root), "--task-id", "TASK-BP-ORDER-2", "--review-range", "x..y",
            "--reviewed-at", "2026-07-15T15:00:00+08:00", "--actor", "BP-OWNER-ORDER", "--decision", "blocked",
            "--reviewed-path", ".trellis/spec/backend/index.md", "--reason", "forbidden ownership",
            expect=1,
        )
        self.assertIn("Trellis", blocked.stdout)

    def test_maintenance_receipt_allows_only_the_exact_canonical_bp_guide(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        changed_bundle = working_bundle()
        changed_bundle["business-semantic-model"]["semantic_model"]["rules"][0]["name"] += "-guide-refresh"
        write_working_sources(self.root, changed_bundle)
        args = (
            "--project-root", str(self.root), "--task-id", "TASK-BP-GUIDE-1",
            "--review-range", "BP-ORDER@1.0.0", "--reviewed-at", "2026-07-15T15:00:00+08:00", "--actor", "BP-OWNER-ORDER",
            "--decision", "changed", "--reviewed-path", MANUAL_OUTPUT,
            "--affected-id", "RULE-ORDER-AUTHORITY", "--changed-output", MANUAL_OUTPUT,
            "--validation", "bp-guide-current", "--evidence", "APPROVAL-ORDER-1",
            "--reason", "canonical BP guide refreshed",
        )
        self.approve_candidate()
        result = self.cli(RECEIPT, *args)
        self.assertTrue(json.loads(result.stdout)["ok"])
        self.approve_candidate()
        forbidden = self.cli(
            RECEIPT, *args[:-8], "--changed-output", ".trellis/spec/guides/product/OTHER.md",
            "--validation", "bp-guide-current", "--evidence", "APPROVAL-ORDER-1",
            "--reason", "forbidden guide", expect=1,
        )
        self.assertIn("canonical BP guide", forbidden.stdout)

    def test_cross_task_unchanged_facts_append_event_without_touching_blueprint_or_guide(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        base = (
            "--project-root", str(self.root),
            "--reviewed-path", "outputs/bp/10_working/03_business-semantic-model.yaml",
            "--affected-id", "RULE-ORDER-AUTHORITY",
            "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1",
            "--decision", "already_current",
            "--actor", "BP-OWNER-ORDER",
        )
        self.approve_candidate()
        self.cli(
            RECEIPT, *base,
            "--task-id", "TASK-BP-A", "--review-range", "review-a",
            "--reviewed-at", "2026-07-15T15:00:00+08:00", "--reason", "task A BP review",
            "--confirm",
        )
        receipt_a = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))
        event_receipt_a_path = self.root / receipt_a["event_receipt_ref"]
        event_receipt_a_bytes = event_receipt_a_path.read_bytes()
        blueprint_path = self.root / BLUEPRINT_OUTPUT
        guide_path = self.root / MANUAL_OUTPUT
        before_bytes = {path: path.read_bytes() for path in (blueprint_path, guide_path)}
        before_mtimes = {path: path.stat().st_mtime_ns for path in before_bytes}

        self.approve_candidate()
        self.cli(
            RECEIPT, *base,
            "--task-id", "TASK-BP-B", "--review-range", "review-b",
            "--reviewed-at", "2026-07-16T15:00:00+08:00", "--reason", "task B BP review",
            "--confirm",
        )
        receipt_b = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))
        event_b = json.loads((self.root / receipt_b["event_ref"]).read_text(encoding="utf-8"))
        self.assertNotEqual(receipt_a["event_id"], receipt_b["event_id"])
        self.assertEqual(receipt_a["event_id"], event_b["previous_event_id"])
        self.assertEqual(receipt_a["facts_sha256"], receipt_b["facts_sha256"])
        self.assertEqual(before_bytes, {path: path.read_bytes() for path in before_bytes})
        self.assertEqual(before_mtimes, {path: path.stat().st_mtime_ns for path in before_mtimes})
        self.assertEqual(event_receipt_a_bytes, event_receipt_a_path.read_bytes())
        self.assertEqual(2, len([path for path in (self.root / EVENT_ROOT).glob("*.yaml") if not path.name.endswith(".receipt.yaml")]))
        self.assertEqual(2, len(list((self.root / EVENT_ROOT).glob("*.receipt.yaml"))))

    def test_changed_facts_bind_before_and_after_blueprint_and_guide_hashes(self) -> None:
        first_bundle = working_bundle()
        write_working_sources(self.root, first_bundle)
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        self.approve_candidate()
        self.cli(
            RECEIPT,
            "--project-root", str(self.root), "--task-id", "TASK-BP-A", "--review-range", "review-a",
            "--reviewed-at", "2026-07-15T15:00:00+08:00", "--actor", "BP-OWNER-ORDER",
            "--decision", "already_current", "--reviewed-path", "outputs/bp/10_working/03_business-semantic-model.yaml",
            "--affected-id", "ACTOR-OPS", "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1", "--reason", "establish task A event", "--confirm",
        )
        receipt_a = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))

        changed_bundle = working_bundle()
        changed_bundle["business-semantic-model"]["semantic_model"]["actors"][0]["name"] += "-updated"
        write_working_sources(self.root, changed_bundle)
        self.approve_candidate()
        self.cli(
            RECEIPT,
            "--project-root", str(self.root), "--task-id", "TASK-BP-B", "--review-range", "review-b",
            "--reviewed-at", "2026-07-16T15:00:00+08:00", "--actor", "BP-OWNER-ORDER",
            "--decision", "changed", "--reviewed-path", "outputs/bp/10_working/03_business-semantic-model.yaml",
            "--affected-id", "ACTOR-OPS", "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1", "--reason", "actor facts changed", "--confirm",
        )
        receipt_b = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))
        event_b = json.loads((self.root / receipt_b["event_ref"]).read_text(encoding="utf-8"))
        self.assertEqual(receipt_a["event_id"], event_b["previous_event_id"])
        self.assertNotEqual(event_b["before"]["facts_sha256"], event_b["after"]["facts_sha256"])
        self.assertNotEqual(event_b["before"]["blueprint_artifact_sha256"], event_b["after"]["blueprint_artifact_sha256"])
        self.assertNotEqual(event_b["before"]["guide_body_sha256"], event_b["after"]["guide_body_sha256"])
        self.assertNotEqual(event_b["before"]["guide_artifact_sha256"], event_b["after"]["guide_artifact_sha256"])
        self.assertEqual({BLUEPRINT_OUTPUT, MANUAL_OUTPUT}, set(event_b["changed_outputs"]))
        # P2-11: the facts layer is the bp-blueprint v2 semantic identity, not the
        # raw payload digest (which still binds the guide's Source-Digest).
        published = json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))
        self.assertEqual(event_b["after"]["facts_sha256"], blueprint_semantic_sha256(published))
        self.assertEqual(2, event_b["fingerprint_versions"]["facts"])
        self.assertEqual(published["blueprint"]["sha256"], event_b["after"]["guide_source_sha256"])

    def test_manual_guide_requires_explicit_takeover_and_authority_change_requires_rebind(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        guide_path = self.root / MANUAL_OUTPUT
        guide_path.write_text("manual guide\n", encoding="utf-8")
        common = (
            "--project-root", str(self.root), "--task-id", "TASK-BP-TAKEOVER", "--review-range", "review-takeover",
            "--reviewed-at", "2026-07-15T15:00:00+08:00", "--actor", "BP-OWNER-ORDER",
            "--decision", "changed", "--reviewed-path", "outputs/bp/10_working/03_business-semantic-model.yaml",
            "--affected-id", "ACTOR-OPS", "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1", "--reason", "adopt reviewed manual guide",
        )
        self.approve_candidate()
        blocked = json.loads(self.cli(RECEIPT, *common, expect=1).stdout)
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", blocked["error"]["code"])
        self.approve_candidate()
        self.cli(RECEIPT, *common, "--takeover", "--confirm")
        takeover_receipt = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))
        self.assertEqual("takeover", takeover_receipt["event_type"])

        rebound = working_bundle()
        rebound["background-card"]["blueprint"]["issued_by"] = "BP-OWNER-ORDER-NEW"
        write_working_sources(self.root, rebound)
        rebind_args = (
            "--project-root", str(self.root), "--task-id", "TASK-BP-REBIND", "--review-range", "review-rebind",
            "--reviewed-at", "2026-07-16T15:00:00+08:00", "--actor", "BP-OWNER-ORDER-NEW",
            "--decision", "changed", "--reviewed-path", "outputs/bp/10_working/01_background-card.yaml",
            "--affected-id", "MODULE-ORDER", "--validation", "bp-machine-contract-valid",
            "--evidence", "EVIDENCE-ORDER-1", "--reason", "BP issuing authority changed",
        )
        self.approve_candidate()
        blocked_rebind = json.loads(self.cli(RECEIPT, *rebind_args, expect=1).stdout)
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", blocked_rebind["error"]["code"])
        self.approve_candidate()
        self.cli(RECEIPT, *rebind_args, "--rebind", "--confirm")
        rebind_receipt = json.loads((self.root / RECEIPT_OUTPUT).read_text(encoding="utf-8"))
        self.assertEqual("rebind", rebind_receipt["event_type"])
        self.assertEqual(takeover_receipt["event_id"], rebind_receipt["previous_event_id"])

    def test_combined_plan_cas_conflict_writes_no_event_or_receipt(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        self.approve_candidate()
        plan = plan_bp_maintenance(
            self.root,
            task_id="TASK-BP-CAS",
            review_range="review-cas",
            reviewed_at="2026-07-15T15:00:00+08:00",
            actor="BP-OWNER-ORDER",
            decision="already_current",
            reviewed_paths=["outputs/bp/10_working/03_business-semantic-model.yaml"],
            affected_ids=["ACTOR-OPS"],
            changed_outputs=[],
            validations=["bp-machine-contract-valid"],
            evidence=["EVIDENCE-ORDER-1"],
            reason="CAS test",
            blockers=[],
        )
        (self.root / MANUAL_OUTPUT).write_bytes((self.root / MANUAL_OUTPUT).read_bytes() + b"\n")
        with self.assertRaises(MaintenanceError) as raised:
            atomic_write_set(
                plan["files"], protect_generated=False, expected_sha256=plan["expected_sha256"]
            )
        self.assertEqual("MAINTAIN_CONTENT_CONFLICT", raised.exception.code)
        self.assertFalse((self.root / plan["event_path"]).exists())
        self.assertFalse((self.root / plan["event_receipt_path"]).exists())
        self.assertFalse((self.root / RECEIPT_OUTPUT).exists())

    def test_same_intent_event_path_with_different_payload_is_a_stable_collision(self) -> None:
        write_working_sources(self.root, working_bundle())
        self.cli(COMPILE, "--project-root", str(self.root), "--confirm")
        kwargs = {
            "task_id": "TASK-BP-COLLISION",
            "review_range": "review-collision",
            "reviewed_at": "2026-07-15T15:00:00+08:00",
            "actor": "BP-OWNER-ORDER",
            "decision": "already_current",
            "reviewed_paths": ["outputs/bp/10_working/03_business-semantic-model.yaml"],
            "affected_ids": ["ACTOR-OPS"],
            "changed_outputs": [],
            "validations": ["bp-machine-contract-valid"],
            "evidence": ["EVIDENCE-ORDER-1"],
            "reason": "collision test",
            "blockers": [],
        }
        self.approve_candidate()
        plan = plan_bp_maintenance(self.root, **kwargs)
        collision_path = self.root / plan["event_path"]
        write_json(collision_path, {"event_id": plan["event"]["event_id"], "different": True})
        with self.assertRaises(MaintenanceError) as raised:
            plan_bp_maintenance(self.root, **kwargs)
        self.assertEqual("MAINTAIN_EVENT_COLLISION", raised.exception.code)
        self.assertFalse((self.root / RECEIPT_OUTPUT).exists())

    def test_root_bp_only_task_rollover_never_invokes_frontend_admission(self) -> None:
        write_working_sources(self.root, working_bundle())
        common = [
            sys.executable, str(POMASTER), "--project-root", str(self.root),
            "--lane", "bp", "--reviewed-path", "outputs/bp",
            "--actor", "BP-OWNER-ORDER", "--reason", "BP living manual maintenance",
        ]
        self.approve_candidate()
        first = subprocess.run(
            [
                *common, "--task-id", "TASK-BP-ROOT-A", "--review-range", "review-a",
                "--reviewed-at", "2026-07-15T15:00:00+08:00", "--confirm", "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        first_report = json.loads(first.stdout)
        first_event = first_report["root_event"]
        bp_component = first_report["component_aggregate"]["components"][2]
        self.assertEqual("what-bp-should-do", bp_component["component_id"])
        self.assertEqual("changed", bp_component["decision"])
        self.assertFalse((self.root / "outputs/frontend").exists())
        guide = self.root / MANUAL_OUTPUT
        guide_bytes = guide.read_bytes()
        guide_mtime = guide.stat().st_mtime_ns
        event_receipt = self.root / first_report["root_event"]["components"][0]["receipt_ref"]
        event_receipt_bytes = event_receipt.read_bytes()

        repeated = subprocess.run(
            [
                *common, "--task-id", "TASK-BP-ROOT-A", "--review-range", "review-a",
                "--reviewed-at", "2026-07-15T15:00:00+08:00", "--confirm", "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, repeated.returncode, repeated.stdout + repeated.stderr)
        repeated_report = json.loads(repeated.stdout)
        self.assertFalse(repeated_report["root_event_created"])
        self.assertFalse(repeated_report["committed"])
        self.assertEqual(event_receipt_bytes, event_receipt.read_bytes())

        second = subprocess.run(
            [
                *common, "--task-id", "TASK-BP-ROOT-B", "--review-range", "review-b",
                "--reviewed-at", "2026-07-16T15:00:00+08:00", "--confirm", "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        second_report = json.loads(second.stdout)
        self.assertEqual(first_event["event_id"], second_report["root_event"]["previous_event_id"])
        self.assertEqual(guide_bytes, guide.read_bytes())
        self.assertEqual(guide_mtime, guide.stat().st_mtime_ns)
        self.assertEqual(event_receipt_bytes, event_receipt.read_bytes())
        self.assertFalse((self.root / "outputs/frontend").exists())

        status = subprocess.run(
            [
                sys.executable, str(POMASTER), "--project-root", str(self.root),
                "--lane", "bp", "--task-id", "TASK-BP-ROOT-B",
                "--review-range", "review-b", "status",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, status.returncode, status.stdout + status.stderr)
        status_report = json.loads(status.stdout)
        self.assertEqual("current", status_report["decision"])
        self.assertEqual(
            "pomaster-maintenance-current-state",
            status_report["current_state"]["document_type"],
        )
        self.assertEqual(
            second_report["root_event"]["event_id"],
            status_report["current_state"]["latest_event_id"],
        )

        manual_scope = subprocess.run(
            [
                sys.executable, str(POMASTER), "--project-root", str(self.root),
                "--lane", "bp", "--reviewed-path", MANUAL_OUTPUT,
                "--actor", "BP-OWNER-ORDER", "--reason", "manual-only BP review",
                "--task-id", "TASK-BP-MANUAL", "--review-range", "review-manual",
                "--reviewed-at", "2026-07-17T15:00:00+08:00", "--confirm", "maintain",
            ],
            cwd=self.root, text=True, encoding="utf-8", errors="replace",
            capture_output=True, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(0, manual_scope.returncode, manual_scope.stdout + manual_scope.stderr)
        manual_report = json.loads(manual_scope.stdout)
        manual_component = next(
            item
            for item in manual_report["component_aggregate"]["components"]
            if item["component_id"] == "what-bp-should-do"
        )
        self.assertEqual([MANUAL_OUTPUT], manual_component["reviewed_paths"])


class ArtifactStateContractTests(unittest.TestCase):
    """DEF-POM-004a: artifact_state is decoupled from approval/effective state.

    A candidate blueprint must be legally compilable as ``compiled`` while still
    ``pending_review``/``not_effective`` -- the old contract hard-required
    approved+effective at compile time ("compile-as-approval"). Only ``published``
    requires approved+effective, and a ``compiled`` artifact must not self-claim
    them (promotion to published happens via an approval receipt, PR4). ``draft``
    is unconstrained.
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def _candidate_bundle(artifact_state: Any, approval_state: str, effective_state: str) -> dict[str, dict[str, Any]]:
        bundle = working_bundle()
        blueprint = bundle["background-card"]["blueprint"]
        if artifact_state is None:
            blueprint.pop("artifact_state", None)
        else:
            blueprint["artifact_state"] = artifact_state
        blueprint["approval_state"] = approval_state
        blueprint["effective_state"] = effective_state
        return bundle

    def test_compiled_candidate_compiles_without_forging_approval(self) -> None:
        bundle = self._candidate_bundle("compiled", "pending_review", "not_effective")
        document = compile_blueprint(bundle)
        self.assertEqual("compiled", document["blueprint"]["artifact_state"])
        self.assertEqual("pending_review", document["blueprint"]["approval_state"])
        self.assertEqual("not_effective", document["blueprint"]["effective_state"])
        validate_blueprint(document)
        self.assertEqual(64, len(document["blueprint"]["sha256"]))

    def test_draft_candidate_is_unconstrained(self) -> None:
        document = compile_blueprint(self._candidate_bundle("draft", "pending_review", "not_effective"))
        self.assertEqual("draft", document["blueprint"]["artifact_state"])

    def test_published_requires_approved_and_effective(self) -> None:
        for approval_state, effective_state in (
            ("pending_review", "effective"),
            ("approved", "not_effective"),
            ("pending_review", "not_effective"),
        ):
            with self.subTest(approval_state=approval_state, effective_state=effective_state):
                bundle = self._candidate_bundle("published", approval_state, effective_state)
                with self.assertRaisesRegex(ContractError, "must be approved and effective"):
                    compile_blueprint(bundle)

    def test_compiled_must_not_self_claim_approval_or_effective(self) -> None:
        with self.assertRaisesRegex(ContractError, "must not claim approval_state=approved"):
            compile_blueprint(self._candidate_bundle("compiled", "approved", "not_effective"))
        with self.assertRaisesRegex(ContractError, "must not claim effective_state=effective"):
            compile_blueprint(self._candidate_bundle("compiled", "pending_review", "effective"))

    def test_unknown_or_missing_artifact_state_fails_closed(self) -> None:
        for artifact_state in ("mystery", "", None):
            with self.subTest(artifact_state=artifact_state):
                bundle = self._candidate_bundle(artifact_state, "approved", "effective")
                with self.assertRaisesRegex(ContractError, "artifact_state must be one of"):
                    compile_blueprint(bundle)

    def test_validate_blueprint_rejects_forged_published_metadata(self) -> None:
        document = compile_blueprint(self._candidate_bundle("compiled", "pending_review", "not_effective"))
        forged = copy.deepcopy(document)
        forged["blueprint"]["artifact_state"] = "published"
        with self.assertRaisesRegex(ContractError, "must be approved and effective"):
            validate_blueprint(forged)

    def test_maintenance_of_compiled_candidate_never_touches_the_published_pair(self) -> None:
        """P2-12: a compiled candidate keeps its own chain under outputs/bp/20_candidate."""
        write_working_sources(self.root, self._candidate_bundle("compiled", "pending_review", "not_effective"))
        kwargs = dict(
            task_id="TASK-BP-CANDIDATE",
            review_range="review-candidate",
            reviewed_at="2026-07-15T15:00:00+08:00",
            actor="BP-OWNER-ORDER",
            decision="changed",
            reviewed_paths=["outputs/bp/10_working/03_business-semantic-model.yaml"],
            affected_ids=["ACTOR-OPS"],
            changed_outputs=[],
            validations=["bp-machine-contract-valid"],
            evidence=["EVIDENCE-ORDER-1"],
            reason="compiled candidate reviewed",
            blockers=[],
        )
        with self.assertRaisesRegex(ContractError, "changed maintenance plan requires changed_outputs"):
            plan_bp_maintenance(self.root, **kwargs)
        plan = plan_bp_maintenance(self.root, **{**kwargs, "decision": "already_current"})
        self.assertEqual("bp-blueprint-candidate", plan["event"]["subject_id"])
        self.assertEqual("candidate", plan["lane"])
        self.assertTrue(all(path.startswith("outputs/bp/20_candidate/") for path in plan["payloads"]))
        self.assertNotIn(BLUEPRINT_OUTPUT, plan["payloads"])
        self.assertNotIn(MANUAL_OUTPUT, plan["payloads"])


class ApprovalReceiptContractTests(unittest.TestCase):
    """DEF-POM-004a: bp-approval-receipt schema -- the promotion evidence PR4 binds."""

    @staticmethod
    def _receipt() -> dict[str, Any]:
        return {
            "schema_version": 1,
            "document_type": "bp-approval-receipt",
            "authority": "bp-owner",
            "approval_id": "APR-ORDER-1",
            "blueprint_id": "BP-ORDER",
            "blueprint_version": "1.0.0",
            "blueprint_sha256": "a" * 64,
            "blueprint_artifact_sha256": "b" * 64,
            "approver_authority": "BP-OWNER-ORDER",
            "approver_ref": "APPROVAL-ORDER-1",
            "scope_ids": ["MODULE-ORDER"],
            "decision": "approved",
            "approved_at": "2026-07-15T10:00:00+08:00",
            "effective_from": "2026-07-16T00:00:00+08:00",
            "supersedes": [],
            "evidence_refs": ["EVIDENCE-ORDER-1"],
        }

    def test_valid_receipt_passes(self) -> None:
        validate_approval_receipt(self._receipt())

    def test_approval_id_must_be_apr_prefixed_stable_id(self) -> None:
        for bad in ("ORDER-1", "apr-order-1", "APPROVAL-ORDER-1", ""):
            with self.subTest(approval_id=bad):
                receipt = self._receipt()
                receipt["approval_id"] = bad
                with self.assertRaises(ContractError):
                    validate_approval_receipt(receipt)

    def test_decision_must_be_approved(self) -> None:
        receipt = self._receipt()
        receipt["decision"] = "rejected"
        with self.assertRaisesRegex(ContractError, "decision must be approved"):
            validate_approval_receipt(receipt)

    def test_blueprint_hashes_must_be_sha256(self) -> None:
        for key in ("blueprint_sha256", "blueprint_artifact_sha256"):
            with self.subTest(key=key):
                receipt = self._receipt()
                receipt[key] = "not-a-sha"
                with self.assertRaisesRegex(ContractError, "64-hex sha256"):
                    validate_approval_receipt(receipt)

    def test_scope_ids_and_evidence_refs_are_required(self) -> None:
        for key in ("scope_ids", "evidence_refs"):
            with self.subTest(key=key):
                receipt = self._receipt()
                receipt[key] = []
                with self.assertRaises(ContractError):
                    validate_approval_receipt(receipt)

    def test_document_type_and_authority_fail_closed(self) -> None:
        receipt = self._receipt()
        receipt["document_type"] = "bp-blueprint"
        with self.assertRaises(ContractError):
            validate_approval_receipt(receipt)
        receipt = self._receipt()
        receipt["authority"] = "frontend-owner"
        with self.assertRaises(ContractError):
            validate_approval_receipt(receipt)

    def test_build_receipt_binds_compiled_blueprint(self) -> None:
        bundle = working_bundle()
        blueprint = bundle["background-card"]["blueprint"]
        blueprint["artifact_state"] = "compiled"
        blueprint["approval_state"] = "pending_review"
        blueprint["effective_state"] = "not_effective"
        document = compile_blueprint(bundle)
        receipt = build_approval_receipt(
            document,
            approval_id="APR-ORDER-2",
            approver_authority="BP-OWNER-ORDER",
            approver_ref="APPROVAL-ORDER-2",
            scope_ids=["MODULE-ORDER"],
            evidence_refs=["EVIDENCE-ORDER-1"],
            approved_at="2026-07-15T10:00:00+08:00",
            effective_from="2026-07-16T00:00:00+08:00",
        )
        self.assertEqual("bp-approval-receipt", receipt["document_type"])
        self.assertEqual(document["blueprint"]["sha256"], receipt["blueprint_sha256"])
        self.assertEqual(64, len(receipt["blueprint_artifact_sha256"]))
        self.assertEqual("compiled", document["blueprint"]["artifact_state"])

    def test_build_receipt_rejects_already_published_blueprint(self) -> None:
        document = compile_blueprint(working_bundle())
        self.assertEqual("published", document["blueprint"]["artifact_state"])
        with self.assertRaisesRegex(ContractError, "artifact_state=compiled"):
            build_approval_receipt(
                document,
                approval_id="APR-ORDER-3",
                approver_authority="BP-OWNER-ORDER",
                approver_ref="APPROVAL-ORDER-3",
                scope_ids=["MODULE-ORDER"],
                evidence_refs=["EVIDENCE-ORDER-1"],
                approved_at="2026-07-15T10:00:00+08:00",
                effective_from="2026-07-16T00:00:00+08:00",
            )


class EmitApprovalReceiptCliTests(unittest.TestCase):
    """DEF-POM-004b: emit_bp_approval_receipt.py CLI."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _run(self, script: Path, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return result

    def cli(self, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        return self._run(APPROVAL_RECEIPT, *args, expect=expect)

    def _compile_compiled_candidate(self) -> dict[str, Any]:
        bundle = working_bundle()
        blueprint = bundle["background-card"]["blueprint"]
        blueprint["artifact_state"] = "compiled"
        blueprint["approval_state"] = "pending_review"
        blueprint["effective_state"] = "not_effective"
        write_working_sources(self.root, bundle)
        self._run(COMPILE, "--project-root", str(self.root), "--confirm")
        return json.loads((self.root / BLUEPRINT_OUTPUT).read_text(encoding="utf-8"))

    def test_dry_run_reports_receipt_without_writing(self) -> None:
        document = self._compile_compiled_candidate()
        result = self.cli(
            "--approval-id", "APR-CLI-1",
            "--approver-authority", "BP-OWNER-ORDER",
            "--approver-ref", "APPROVAL-CLI-1",
            "--scope-id", "MODULE-ORDER",
            "--evidence", "EVIDENCE-ORDER-1",
            "--approved-at", "2026-07-15T10:00:00+08:00",
            "--effective-from", "2026-07-16T00:00:00+08:00",
        )
        report = json.loads(result.stdout)
        self.assertTrue(report["dry_run"])
        self.assertFalse((self.root / "outputs/bp/30_publish/bp-approval-receipt.yaml").exists())
        self.assertEqual(document["blueprint"]["sha256"], report["receipt"]["blueprint_sha256"])

    def test_confirm_writes_matching_receipt_and_is_idempotent(self) -> None:
        self._compile_compiled_candidate()
        args = (
            "--approval-id", "APR-CLI-2",
            "--approver-authority", "BP-OWNER-ORDER",
            "--approver-ref", "APPROVAL-CLI-2",
            "--scope-id", "MODULE-ORDER",
            "--evidence", "EVIDENCE-ORDER-1",
            "--approved-at", "2026-07-15T10:00:00+08:00",
            "--effective-from", "2026-07-16T00:00:00+08:00",
        )
        self.cli(*args, "--confirm")
        receipt_path = self.root / "outputs/bp/30_publish/bp-approval-receipt.yaml"
        first = receipt_path.read_bytes()
        receipt = json.loads(first)
        self.assertEqual("APR-CLI-2", receipt["approval_id"])
        self.assertEqual("approved", receipt["decision"])
        self.cli(*args, "--confirm")
        self.assertEqual(first, receipt_path.read_bytes())

    def test_rejects_published_blueprint(self) -> None:
        bundle = working_bundle()
        write_working_sources(self.root, bundle)
        self._run(COMPILE, "--project-root", str(self.root), "--confirm")
        result = self.cli(
            "--approval-id", "APR-CLI-3",
            "--approver-authority", "BP-OWNER-ORDER",
            "--approver-ref", "APPROVAL-CLI-3",
            "--scope-id", "MODULE-ORDER",
            "--evidence", "EVIDENCE-ORDER-1",
            "--approved-at", "2026-07-15T10:00:00+08:00",
            "--effective-from", "2026-07-16T00:00:00+08:00",
            expect=1,
        )
        self.assertIn("artifact_state=compiled", result.stdout + result.stderr)


class StrictByDefaultContractTests(unittest.TestCase):
    """Polarity-inversion regression: id_list/_records are strict by default.

    The old ``required: bool = False`` default let a caller accept an empty list
    by saying nothing — the lazy path.  The default is now ``allow_empty=False``,
    matching ``frontend_backend_contract.require_id_list/require_records``: omitting
    the argument must fail closed, and leniency must be declared explicitly.
    """

    def test_empty_list_rejected_by_default(self) -> None:
        with self.assertRaises(ContractError):
            id_list([], "x")
        with self.assertRaises(ContractError):
            _records([], "x")

    def test_empty_list_allowed_only_when_explicit(self) -> None:
        self.assertEqual([], id_list([], "x", allow_empty=True))
        self.assertEqual([], _records([], "x", allow_empty=True))

    def test_non_list_still_rejected_regardless(self) -> None:
        with self.assertRaises(ContractError):
            id_list(None, "x", allow_empty=True)
        with self.assertRaises(ContractError):
            _records(None, "x", allow_empty=True)

    def test_valid_lists_unaffected(self) -> None:
        self.assertEqual(["A-B"], id_list(["A-B"], "x"))
        self.assertEqual([{"id": "A-B"}], _records([{"id": "A-B"}], "x"))


if __name__ == "__main__":
    unittest.main()
