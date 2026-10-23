from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    PACKAGE_ROOT
    / "components"
    / "what-frontend-coding-should-do"
    / "scripts"
    / "manage_blueprint_feedback.py"
)
SPEC = importlib.util.spec_from_file_location("manage_blueprint_feedback", SCRIPT_PATH)
assert SPEC and SPEC.loader
FLOW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FLOW)
from compile_frontend_technical_audit import DIMENSIONS, compile_audit  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bp_approval_fixtures import write_approval_receipt_next_to  # noqa: E402


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _source() -> dict:
    statuses = []
    for item_id in ("PROC-ORDER", "TASK-APPROVE", "RULE-LIMIT"):
        statuses.append(
            {
                "id": item_id,
                "coverage_status": "complete",
                "evidence_status": "confirmed",
                "applicability": "required",
                "maturity": "blueprint",
                "approval_state": "approved",
                "effective_state": "effective",
            }
        )
    document = {
        "schema_version": 1,
        "document_type": "bp-blueprint",
        "authority": "bp-owner",
        "blueprint": {
            "id": "BP-ORDER",
            "version": "3.2.0",
            "sha256": "0" * 64,
            "issued_by": "product-owner",
            "issued_at": "2026-07-15T08:00:00+08:00",
            "artifact_state": "published",
            "approval_state": "approved",
            "effective_state": "effective",
        },
        "scope_ids": ["PROC-ORDER", "TASK-APPROVE", "RULE-LIMIT"],
        "inherited_statuses": statuses,
        "semantic_model": {
            "processes": [{"id": "PROC-ORDER", "name": "订单审批"}],
            "tasks": [{"id": "TASK-APPROVE", "process_id": "PROC-ORDER", "name": "审批"}],
            "rules": [{"id": "RULE-LIMIT", "statement": "超限订单需复核"}],
        },
    }
    document["blueprint"]["sha256"] = FLOW.blueprint_payload_sha256(document)
    return document


def _assessment(blueprint_sha256: str) -> dict:
    scope_ids = ["PROC-ORDER", "TASK-APPROVE", "RULE-LIMIT"]
    findings = []
    for scope_index, scope_id in enumerate(scope_ids, start=1):
        for dimension_index, dimension in enumerate(DIMENSIONS, start=1):
            finding_id = f"AUDIT-{scope_index:02d}-{dimension_index:02d}"
            findings.append(
                {
                    "id": finding_id, "dimension": dimension, "scope_ids": [scope_id],
                    "current_evidence": [f"blueprint:{scope_id}"], "technical_conflict": "未发现冲突",
                    "business_consequence": "保持蓝图约束", "why_bp_needed": "无需 BP 裁决",
                    "options": [
                        {"id": f"OPT-{scope_index:02d}-{dimension_index:02d}-KEEP", "label": "维持", "business_consequence": "保持现状"}
                    ],
                    "recommended_option_id": f"OPT-{scope_index:02d}-{dimension_index:02d}-KEEP",
                    "recommendation": "维持已确认蓝图", "blocking_role": "none", "priority": "low",
                    "dependency_ids": [], "disposition": "no-action", "risk_domain": "usability",
                }
            )
    findings.extend(
        [
            {
                "id": "TECH-AUTH", "dimension": "rule-state", "scope_ids": ["TASK-APPROVE"],
                "current_evidence": ["blueprint:TASK-APPROVE"], "technical_conflict": "撤回后审批口径未定义",
                "disposition": "bp-feedback", "dependency_ids": [], "priority": "blocker", "blocking_role": "bp",
                "scenario": "审批人在订单已经撤回后仍尝试提交审批。", "why_bp_needed": "状态口径属于业务事实",
                "business_consequence": "若未确定撤回后的处理口径，可能产生未经授权的状态变化。",
                "options": [
                    {"id": "OPT-REJECT", "label": "拒绝提交", "business_consequence": "保持撤回结果。"},
                    {"id": "OPT-REOPEN", "label": "重新打开", "business_consequence": "恢复审批流程并留下审计记录。"},
                ],
                "recommended_option_id": "OPT-REJECT", "recommendation": "默认保护已撤回业务结果。",
                "recommendation_reason": "默认保护已撤回业务结果。", "readiness_impact": "未裁决前阻断审批切片。",
                "risk_domain": "authorization",
            },
            {
                "id": "TECH-VOLUME", "dimension": "acceptance-nfr", "scope_ids": ["PROC-ORDER"],
                "current_evidence": ["blueprint:PROC-ORDER"], "technical_conflict": "数据规模与在线展示冲突",
                "disposition": "bp-feedback", "dependency_ids": ["TECH-AUTH"], "priority": "high", "blocking_role": "bp",
                "scenario": "列表同时展示十万条订单。", "why_bp_needed": "交互时效需要业务裁决",
                "business_consequence": "加载时间可能影响审批时效。",
                "options": [
                    {"id": "OPT-PAGE", "label": "分页", "business_consequence": "稳定加载但需要翻页。"},
                    {"id": "OPT-EXPORT", "label": "导出", "business_consequence": "页面只查小范围，完整数据异步获取。"},
                ],
                "recommended_option_id": "OPT-PAGE", "recommendation": "保留在线操作能力。",
                "recommendation_reason": "保留在线操作能力。", "readiness_impact": "可通过例外进入条件就绪。",
                "risk_domain": "performance",
            },
            {
                "id": "TECH-CACHE", "dimension": "engineering", "scope_ids": ["PROC-ORDER"],
                "current_evidence": ["blueprint:PROC-ORDER"], "technical_conflict": "缓存实现待工程裁决",
                "business_consequence": "不改变业务语义", "why_bp_needed": "无需 BP 裁决",
                "options": [{"id": "OPT-CACHE", "label": "工程决定", "business_consequence": "不改变业务事实"}],
                "recommended_option_id": "OPT-CACHE", "recommendation": "工程决策记录", "blocking_role": "frontend",
                "priority": "low", "dependency_ids": [], "disposition": "engineering-decision", "risk_domain": "performance",
            },
        ]
    )
    fake_baseline = {
        "schema_version": 2, "document_type": "blueprint-baseline",
        "blueprint": {"sha256": blueprint_sha256}, "scope_ids": scope_ids,
    }
    return compile_audit(
        fake_baseline,
        {"schema_version": 1, "document_type": "frontend-technical-audit-findings", "blueprint_sha256": blueprint_sha256, "findings": findings},
    )


class BlueprintFeedbackLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source_path = self.root / "bp" / "blueprint.json"
        _write(self.source_path, _source())
        # Fixture upgrade (BP-01): a published blueprint is only ingestible with its approval receipt.
        write_approval_receipt_next_to(self.source_path)
        self.baseline = FLOW.build_blueprint_baseline(self.source_path, "inputs/bp/blueprint.json")
        self.assertEqual(_source()["blueprint"]["sha256"], self.baseline["blueprint"]["sha256"])
        self.assertEqual(FLOW.source_sha256(self.source_path), self.baseline["blueprint"]["source_file_sha256"])
        self.assessment = _assessment(self.baseline["blueprint"]["sha256"])
        self.register = FLOW.build_feedback_register(self.baseline, self.assessment)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_intake_is_authoritative_and_dry_run_by_default(self) -> None:
        output_relative = "outputs/frontend/00_input/blueprint-baseline.yaml"
        output = self.root / output_relative
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = FLOW.main(
                [
                    "intake", "--blueprint", str(self.source_path),
                    "--source-ref", "inputs/bp/blueprint.json", "--project-root", str(self.root), "--output", output_relative,
                ]
            )
        self.assertEqual(0, result)
        self.assertFalse(output.exists())
        self.assertFalse(json.loads(stdout.getvalue())["plan"]["confirmed"])

        with redirect_stdout(io.StringIO()):
            result = FLOW.main(
                [
                    "intake", "--blueprint", str(self.source_path),
                    "--source-ref", "inputs/bp/blueprint.json", "--project-root", str(self.root), "--output", output_relative, "--confirm",
                ]
            )
        self.assertEqual(0, result)
        written = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual("bp-owner", written["intake"]["authority"])
        self.assertEqual(_source()["semantic_model"], written["semantic_model"])

        raw_notes = _source()
        raw_notes["document_type"] = "meeting-notes"
        self.assertIn("唯一允许", " ".join(FLOW.validate_blueprint_source(raw_notes)))

    def test_feedback_list_precedes_one_question_dialog_and_raw_answer_is_not_truth(self) -> None:
        self.assertTrue(self.register["audit_complete"])
        self.assertTrue(self.register["list_complete"])
        self.assertEqual(["FB-TECH-AUTH", "FB-TECH-VOLUME"], [q["id"] for q in self.register["questions"]])
        self.assertNotIn("TECH-CACHE", FLOW.render_feedback_list(self.register))
        self.assertIn("FB-TECH-VOLUME", FLOW.response_template(self.register))

        dialog = FLOW.select_mode(self.register, "dialog")
        first = FLOW.next_dialog_question(dialog)
        self.assertEqual("FB-TECH-AUTH", first["id"])
        with self.assertRaisesRegex(FLOW.ContractError, "一次只能回答"):
            FLOW.record_dialog_answer(dialog, "FB-TECH-VOLUME", "OPT-PAGE", "")
        answered = FLOW.record_dialog_answer(dialog, "FB-TECH-AUTH", "OPT-REJECT", "接受推荐")
        self.assertEqual("answered-pending-normalization", answered["questions"][0]["status"])
        self.assertIsNone(answered["questions"][0]["decision_ref"])
        self.assertEqual("unformalized-bp-response", answered["questions"][0]["raw_response"]["authority"])
        self.assertEqual("FB-TECH-VOLUME", FLOW.next_dialog_question(answered)["id"])

    def test_batch_import_detects_all_error_classes_and_updates_same_register(self) -> None:
        batch = FLOW.select_mode(self.register, "batch")
        invalid = {
            "schema_version": 1,
            "document_type": "bp-feedback-response",
            "feedback_register_sha256": FLOW.feedback_set_sha256(batch),
            "responses": [
                {"question_id": "FB-TECH-AUTH", "option_id": "OPT-REJECT"},
                {"question_id": "FB-TECH-AUTH", "option_id": "OPT-REOPEN"},
                {"question_id": "FB-UNKNOWN", "option_id": "OPT-NONE"},
                {"question_id": "FB-TECH-VOLUME", "option_id": "OPT-NONE"},
            ],
        }
        with self.assertRaises(FLOW.ContractError) as captured:
            FLOW.import_batch_responses(batch, invalid)
        message = str(captured.exception)
        self.assertIn("unknown question_id", message)
        self.assertIn("conflicting duplicate", message)
        self.assertIn("invalid option_id", message)
        self.assertIn("missing answers", message)

        valid = {
            "schema_version": 1,
            "document_type": "bp-feedback-response",
            "feedback_register_sha256": FLOW.feedback_set_sha256(batch),
            "responses": [
                {"question_id": "FB-TECH-AUTH", "option_id": "OPT-REJECT", "comment": "同意"},
                {"question_id": "FB-TECH-VOLUME", "option_id": "OPT-PAGE", "comment": "同意"},
            ],
        }
        updated = FLOW.import_batch_responses(batch, valid)
        self.assertTrue(all(item["status"] == "answered-pending-normalization" for item in updated["questions"]))
        self.assertTrue(all(item["decision_ref"] is None for item in updated["questions"]))

    def test_only_matching_approved_delta_can_formalize_answers(self) -> None:
        answered = FLOW.record_dialog_answer(
            FLOW.select_mode(self.register, "dialog"), "FB-TECH-AUTH", "OPT-REJECT", "同意"
        )
        delta = {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-004",
                "version": "1.0.0",
                "base_blueprint_version": self.baseline["blueprint"]["version"],
                "base_blueprint_sha256": self.baseline["blueprint"]["sha256"],
                "owner": "product-owner",
                "approved_at": "2026-07-15T12:00:00+08:00",
                "approval_state": "approved",
                "approval_ref": "APR-ORDER-004",
                "affected_ids": ["TASK-APPROVE"],
                "changes": [
                    {
                        "id": "CHANGE-ORDER-004",
                        "target_id": "TASK-APPROVE",
                        "decision": "撤回后拒绝审批提交。",
                        "resolves_feedback_ids": ["FB-TECH-AUTH"],
                    }
                ],
                "exceptions": [],
                "supersedes": [],
            },
        }
        self.assertEqual([], FLOW.validate_decision_delta(self.baseline, delta, answered))
        stale = json.loads(json.dumps(delta))
        stale["delta"]["base_blueprint_sha256"] = "0" * 64
        self.assertTrue(any("sha256" in item for item in FLOW.validate_decision_delta(self.baseline, stale, answered)))
        informal = json.loads(json.dumps(delta))
        informal["authority"] = "unformalized-bp-response"
        self.assertTrue(any("authority" in item for item in FLOW.validate_decision_delta(self.baseline, informal, answered)))

    def test_redline_or_expired_exception_cannot_unlock_conditional_ready(self) -> None:
        base_exception = {
            "id": "EXC-PERF-001",
            "status": "approved",
            "risk_domain": "performance",
            "owner": "product-owner",
            "scope_ids": ["PROC-ORDER"],
            "business_consequence": "高峰期列表响应较慢。",
            "compensation": "限制查询时间范围并提供异步导出。",
            "expires_at": "2026-08-01T00:00:00+08:00",
            "invalidation_conditions": ["订单量超过当前估算上限"],
            "approval_ref": "APR-PERF-001",
        }
        readiness = {
            "schema_version": 2,
            "document_type": "frontend-readiness-audit",
            "blueprint_sha256": self.baseline["blueprint"]["sha256"],
            "modules": [
                {
                    "id": "MODULE-ORDER",
                    "gates": [
                        {"role": "frontend", "readiness": "conditionally-ready", "state": "conditional-ready", "exception_id": "EXC-PERF-001"}
                    ],
                }
            ],
            "exceptions": [base_exception],
        }
        as_of = datetime(2026, 7, 15, tzinfo=timezone.utc)
        self.assertEqual([], FLOW.validate_readiness_exceptions(readiness, as_of))

        redline = json.loads(json.dumps(readiness))
        redline["exceptions"][0]["risk_domain"] = "authorization"
        redline_errors = FLOW.validate_readiness_exceptions(redline, as_of)
        self.assertTrue(any("不可豁免红线" in item for item in redline_errors))
        self.assertTrue(any("未有效批准" in item for item in redline_errors))

        expired = json.loads(json.dumps(readiness))
        expired["exceptions"][0]["expires_at"] = "2026-07-01T00:00:00+08:00"
        self.assertTrue(any("已到期" in item for item in FLOW.validate_readiness_exceptions(expired, as_of)))


if __name__ == "__main__":
    unittest.main()
