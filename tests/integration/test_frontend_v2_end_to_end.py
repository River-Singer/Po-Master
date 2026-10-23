from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bp_approval_fixtures import write_approval_receipt_next_to  # noqa: E402


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "scripts"
LEGACY_SCRIPTS = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "legacy" / "scripts"

BLUEPRINT_FLOW = SCRIPTS / "manage_blueprint_feedback.py"
TECHNICAL_AUDIT = SCRIPTS / "compile_frontend_technical_audit.py"
PRODUCT_COMPILER = SCRIPTS / "compile_frontend_product_engineering.py"
UIUX_COMPILER = SCRIPTS / "compile_uiux_functional_spec.py"
BACKEND_COMPILER = SCRIPTS / "compile_backend_candidate_contract.py"
REPOSITORY_SCANNER = SCRIPTS / "scan_repository_impact.py"
DELIVERY_RENDERER = LEGACY_SCRIPTS / "render_frontend_delivery_views.py"
ANATOMY_COMPILER = LEGACY_SCRIPTS / "compile_frontend_anatomy_v2.py"
LIFECYCLE = SCRIPTS / "manage_frontend_lifecycle.py"
PROJECT_VALIDATOR = LEGACY_SCRIPTS / "validate_frontend_delivery_v2.py"

DIMENSIONS = (
    "background",
    "actor",
    "object",
    "process",
    "rule-state",
    "page-ui",
    "engineering",
    "backend",
    "acceptance-nfr",
)


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AssertionError(f"expected JSON object: {path}")
    return value


def blueprint_document() -> dict[str, Any]:
    status = {
        "coverage_status": "complete",
        "evidence_status": "confirmed",
        "applicability": "required",
        "maturity": "blueprint",
        "approval_state": "approved",
        "effective_state": "effective",
    }
    document = {
        "schema_version": 1,
        "document_type": "bp-blueprint",
        "authority": "bp-owner",
        "blueprint": {
            "id": "BP-ORDER",
            "version": "1.0.0",
            "sha256": "0" * 64,
            "issued_by": "BP-OWNER-ORDER",
            "issued_at": "2026-07-15T09:00:00+08:00",
            "artifact_state": "published",
            "approval_state": "approved",
            "effective_state": "effective",
        },
        "scope_ids": ["MODULE-ORDER"],
        "inherited_statuses": [{"id": "ACTOR-OPS", **status}],
        "semantic_model": {
            "modules": [{"id": "MODULE-ORDER", "name": "订单管理"}],
            "actors": [{"id": "ACTOR-OPS", "name": "运营人员", "module_ids": ["MODULE-ORDER"]}],
            "goals": [{"id": "GOAL-MANAGE-ORDER", "name": "安全完成订单审批", "module_ids": ["MODULE-ORDER"]}],
            "triggers": [{"id": "TRIGGER-ORDER-PENDING", "name": "存在待审批订单", "module_ids": ["MODULE-ORDER"]}],
            "contexts": [{"id": "CONTEXT-ORDER-WORK", "name": "订单审批工作台", "module_ids": ["MODULE-ORDER"]}],
            "objects": [{"id": "OBJECT-ORDER", "name": "订单", "identifiers": ["orderId"], "module_ids": ["MODULE-ORDER"]}],
            "actions": [{"id": "ACTION-SAVE-ORDER", "name": "提交订单审批", "module_ids": ["MODULE-ORDER"]}],
            "preconditions": [{"id": "PRECONDITION-ORDER-DRAFT", "name": "订单可编辑", "module_ids": ["MODULE-ORDER"]}],
            "rules": [{"id": "RULE-ORDER-SAVE", "name": "仅授权运营人员可提交", "summary": "提交后进入已审批状态", "module_ids": ["MODULE-ORDER"]}],
            "states": [{"id": "STATE-ORDER-DRAFT", "name": "草稿", "module_ids": ["MODULE-ORDER"]}],
            "authorities": [{"id": "AUTHORITY-ORDER", "name": "订单业务负责人", "module_ids": ["MODULE-ORDER"]}],
            "side_effects": [{"id": "SIDE-EFFECT-AUDIT", "name": "记录审批审计", "module_ids": ["MODULE-ORDER"]}],
            "failures": [{"id": "FAILURE-ORDER-CONFLICT", "name": "订单版本冲突", "module_ids": ["MODULE-ORDER"]}],
            "permissions": [{"id": "PERMISSION-ORDER-EDIT", "name": "订单编辑权限", "module_ids": ["MODULE-ORDER"]}],
            "audits": [{"id": "AUDIT-ORDER-SAVE", "name": "订单提交审计", "module_ids": ["MODULE-ORDER"]}],
            "volumes": [{"id": "VOLUME-ORDER-DAY", "name": "每日订单量", "expected": 10000, "module_ids": ["MODULE-ORDER"]}],
            "acceptances": [{
                "id": "ACCEPT-ORDER-SAVE",
                "name": "订单提交成功",
                "given": "运营人员拥有订单编辑权限且订单版本匹配",
                "when": "运营人员提交订单审批",
                "then": "系统保存订单并展示最新版本",
                "module_ids": ["MODULE-ORDER"],
            }],
            "pages": [{
                "id": "PAGE-ORDER",
                "name": "企业订单审批工作台",
                "route": "/orders/:orderId",
                "page_type": "workbench",
                "purpose": "让运营人员完成订单审批并恢复冲突",
                "module_ids": ["MODULE-ORDER"],
                "information_regions": ["订单摘要", "审批表单", "审计记录"],
                "primary_actions": ["提交审批"],
                "recovery": ["版本冲突时刷新并保留未提交输入"],
                "information_architecture": ["订单身份与状态", "审批输入", "提交结果与审计"],
                "work_context": {"actor": "ACTOR-OPS", "task": "TASK-ORDER-SAVE", "continuity": "保留订单与筛选上下文"},
                "layout_regions": ["页头与订单身份", "主审批表单", "辅助审计侧栏", "反馈与恢复区"],
                "visual_hierarchy": ["订单状态", "主操作", "冲突恢复", "审计信息"],
                "field_groups": [{"id": "FIELD-GROUP-APPROVAL", "label": "审批信息", "fields": ["version", "decision"]}],
                "business_states": ["STATE-ORDER-DRAFT", "approved", "conflict"],
                "request_states": ["idle", "loading", "success", "empty", "error"],
                "edit_states": ["pristine", "dirty", "validating", "invalid", "submitting"],
                "mode_states": ["view", "edit", "read-only"],
                "forms": [{"id": "FORM-ORDER-APPROVAL", "submit_action": "ACTION-SAVE-ORDER", "validation": "提交前校验版本与权限"}],
                "tables": [{"id": "TABLE-ORDER-AUDIT", "purpose": "展示订单审批审计记录", "pagination": "服务端分页"}],
                "batch_operations": [{"id": "BATCH-NOT-APPLICABLE", "behavior": "当前页面仅处理单订单，不展示批量入口"}],
                "dangerous_actions": [{"id": "DANGER-ORDER-WITHDRAW", "confirmation": "展示业务后果并二次确认"}],
                "feedback_recovery": ["成功后展示服务端版本", "冲突时保留输入并提供刷新重试", "网络失败时允许幂等重试"],
                "permissions": [{"id": "PERMISSION-ORDER-EDIT", "allowed": "展示并启用提交", "denied": "只读并解释缺少权限"}],
                "responsive_behavior": ["桌面双栏", "窄屏单栏并保持主操作可见"],
                "keyboard_accessibility": ["Tab 顺序符合视觉顺序", "提交与冲突恢复均可键盘触达", "错误摘要获得焦点"],
                "acceptance": [{
                    "id": "UIUX-ACCEPT-ORDER-SAVE",
                    "given": "运营人员有权限且订单版本匹配",
                    "when": "通过键盘或指针提交审批",
                    "then": "展示成功反馈、服务端版本和可继续工作的上下文",
                }],
            }],
            "processes": [{
                "id": "PROCESS-ORDER-APPROVAL",
                "name": "订单审批流程",
                "module_id": "MODULE-ORDER",
                "goal_ids": ["GOAL-MANAGE-ORDER"],
                "trigger_ids": ["TRIGGER-ORDER-PENDING"],
                "context_ids": ["CONTEXT-ORDER-WORK"],
                "steps": [{
                    "id": "TASK-ORDER-SAVE",
                    "kind": "user",
                    "name": "提交订单审批",
                    "actor_ids": ["ACTOR-OPS"],
                    "action_ids": ["ACTION-SAVE-ORDER"],
                    "object_ids": ["OBJECT-ORDER"],
                    "reads_object_ids": ["OBJECT-ORDER"],
                    "writes_object_ids": ["OBJECT-ORDER"],
                    "precondition_ids": ["PRECONDITION-ORDER-DRAFT"],
                    "rule_ids": ["RULE-ORDER-SAVE"],
                    "permission_ids": ["PERMISSION-ORDER-EDIT"],
                    "failure_ids": ["FAILURE-ORDER-CONFLICT"],
                    "acceptance_ids": ["ACCEPT-ORDER-SAVE"],
                    "backend_capability_ids": ["CAPABILITY-ORDER-SAVE"],
                    "page_id": "PAGE-ORDER",
                    "purpose": "提交当前订单并获得权威版本",
                    "entry_conditions": ["订单处于草稿状态"],
                    "exit_conditions": ["展示服务端返回的新版本"],
                }],
            }],
        },
    }
    fingerprint = json.loads(json.dumps(document))
    fingerprint["blueprint"].pop("sha256")
    document["blueprint"]["sha256"] = hashlib.sha256(
        (json.dumps(fingerprint, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    ).hexdigest()
    return document


def audit_findings(blueprint_sha256: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for index, dimension in enumerate(DIMENSIONS, start=1):
        needs_bp = dimension in {"rule-state", "backend"}
        finding_id = f"AUDIT-{dimension.upper()}"
        findings.append({
            "id": finding_id,
            "dimension": dimension,
            "scope_ids": ["MODULE-ORDER"],
            "current_evidence": [f"blueprint:MODULE-ORDER:{dimension}"],
            "technical_conflict": "提交后的状态边界和后端权威版本需要 BP 正式确认" if needs_bp else "未发现阻断性技术冲突",
            "scenario": "运营人员提交同一订单的并发修改" if needs_bp else f"审阅 {dimension} 维度",
            "business_consequence": "若未确认可能产生重复审批或覆盖更新" if needs_bp else "保持蓝图已确认范围",
            "why_bp_needed": "属于业务状态与后端权威边界" if needs_bp else "无需 BP 裁决",
            "options": [
                {"id": f"OPTION-{index:02d}-A", "label": "采用权威版本与冲突恢复", "business_consequence": "避免静默覆盖"},
                {"id": f"OPTION-{index:02d}-B", "label": "维持原描述", "business_consequence": "保留未决风险"},
            ],
            "recommended_option_id": f"OPTION-{index:02d}-A",
            "recommendation": "采用权威版本与显式冲突恢复",
            "recommendation_reason": "可验证且不会静默覆盖业务状态",
            "blocking_role": "bp" if needs_bp else "none",
            "priority": "blocker" if dimension == "rule-state" else ("high" if dimension == "backend" else "low"),
            "dependency_ids": ["AUDIT-RULE-STATE"] if dimension == "backend" else [],
            "disposition": "bp-feedback" if needs_bp else "no-action",
            "readiness_impact": "正式决定前禁止把该边界当作产品事实" if needs_bp else "无阻断",
            "risk_domain": "compatibility" if dimension == "backend" else ("data-integrity" if dimension == "rule-state" else "usability"),
        })
    return {
        "schema_version": 1,
        "document_type": "frontend-technical-audit-findings",
        "blueprint_sha256": blueprint_sha256,
        "findings": findings,
    }


def backend_contract(blueprint_sha256: str, status: str) -> dict[str, Any]:
    authority = None if status == "proposal" else {
        "accountable_owner": "BACKEND-LEAD",
        "role": "api-owner",
        "approval_ref": "API-REVIEW-ORDER-1",
        "approved_at": "2026-07-15T13:00:00+08:00",
    }
    shared: dict[str, Any] = {
        "status": status,
        "requested_owner": "BACKEND-LEAD",
        "authority": authority,
    }
    capability: dict[str, Any] = {
        "id": "CAPABILITY-ORDER-SAVE",
        **shared,
        "summary": "保存订单并返回服务端权威版本",
        "business_task_ids": ["TASK-ORDER-SAVE"],
        "page_scene_ids": ["SCENE-ACCEPT-ORDER-SAVE"],
        "frontend_state_ids": ["STATE-PAGE-ORDER-REQUEST-LOADING"],
        "acceptance_scene_ids": ["ACCEPT-ORDER-SAVE"],
        "operation_ids": ["API-ORDER-SAVE"],
    }
    operation: dict[str, Any] = {
        "id": "API-ORDER-SAVE",
        **shared,
        "operation": "保存订单",
        "method": "PATCH",
        "path": "/orders/{orderId}",
        "capability_ids": ["CAPABILITY-ORDER-SAVE"],
        "request_schema": {
            "id": "SCHEMA-ORDER-SAVE-REQUEST",
            "fields": [{
                "id": "FIELD-ORDER-VERSION",
                "name": "version",
                "semantic": "客户端基于的订单版本",
                "type": "integer",
                "nullable": False,
            }],
        },
        "response_schema": {
            "id": "SCHEMA-ORDER-SAVE-RESPONSE",
            "fields": [{
                "id": "FIELD-ORDER-LATEST-VERSION",
                "name": "version",
                "semantic": "服务端最新订单版本",
                "type": "integer",
                "nullable": False,
            }],
        },
        "enums": [],
        "errors": [{
            "id": "ERROR-ORDER-CONFLICT",
            "code": "ORDER_VERSION_CONFLICT",
            "http_status": 409,
            "meaning": "订单已被其他人更新",
            "frontend_recovery": "刷新权威版本并保留未提交输入",
        }],
        "auth": {"policy": "Bearer token"},
        "permission": {"policy": "order:edit"},
        "idempotency": {"strategy": "Idempotency-Key"},
        "concurrency": {
            "strategy": "optimistic",
            "version_field": "version",
            "conflict_error": "ORDER_VERSION_CONFLICT",
        },
        "transaction": {
            "boundary": "single order",
            "partial_success": "not allowed",
            "rollback": "all changes",
        },
        "file_transfer": {"applicable": False, "not_applicable_reason": "无文件传输"},
        "async_processing": {"applicable": False, "not_applicable_reason": "同步完成"},
        "examples": {
            "request": {"version": 1},
            "response": {"version": 2},
            "error": {"code": "ORDER_VERSION_CONFLICT"},
        },
        "contract_acceptance_scenes": [{
            "id": "CONTRACT-ACCEPT-ORDER-SAVE",
            "given": "版本匹配且有权限",
            "when": "提交订单更新",
            "then": "返回服务端新版本",
        }],
    }
    if status == "baseline":
        for item in (capability, operation):
            item["contract_version"] = "1.0.0"
            item["authoritative_source"] = "backend/contracts/orders.yaml"
    return {
        "schema_version": 2,
        "document_type": "backend-capability-api-proposal",
        "producer_role": "frontend",
        "blueprint_sha256": blueprint_sha256,
        "capabilities": [capability],
        "operations": [operation],
    }


class FrontendV2ConsumerEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.inputs = self.root / "inputs"
        self.frontend = self.root / "outputs" / "frontend"
        self.input_root = self.frontend / "00_input"
        self.working = self.frontend / "10_working"
        self.delta_root = self.input_root / "decision-deltas"
        self.blueprint_source = self.inputs / "bp" / "order-blueprint.json"
        self.baseline = self.input_root / "blueprint-baseline.yaml"
        self.assessment = self.working / "03_technical-assessment.yaml"
        self.register = self.working / "04_bp-feedback-register.yaml"
        self.delta = self.delta_root / "DELTA-ORDER-1.yaml"
        self.delta_receipt = self.delta_root / "DELTA-ORDER-1.accepted-receipt.yaml"
        self.backend_handoff = (
            self.root
            / "outputs"
            / "handoffs"
            / "frontend-to-backend"
            / "backend-capability-and-api-proposal.yaml"
        )
        write_json(self.blueprint_source, blueprint_document())
        # Fixture upgrade (BP-01): a published blueprint is only ingestible with its approval receipt.
        write_approval_receipt_next_to(self.blueprint_source)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_script(
        self,
        script: Path,
        *args: str,
        expect: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(
            expect,
            result.returncode,
            f"command failed: {script.name} {' '.join(args)}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        return result

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def product_compile(
        self,
        backend: Path | None = None,
        uiux: Path | None = None,
        *,
        confirm: bool = False,
        expect: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        args = [
            "--project-root", str(self.root),
            "--blueprint-baseline", str(self.baseline),
            "--decision-delta", str(self.delta),
            "--delta-acceptance-receipt", str(self.delta_receipt),
            "--as-of", "2026-07-15",
            # This historical full-lifecycle fixture intentionally exercises the
            # explicit page-rich migration path. Business-only BP is covered by
            # the boundary and cross-component E2E tests.
            "--allow-legacy-ui-hints",
        ]
        if backend is not None:
            args.extend(["--backend-contract", str(backend)])
        if uiux is not None:
            args.extend(["--uiux-spec", str(uiux)])
        if confirm:
            args.append("--confirm")
        return self.run_script(PRODUCT_COMPILER, *args, expect=expect)

    def test_real_consumer_lifecycle_from_bp_blueprint_to_maintained_anatomy(self) -> None:
        # Formal BP intake: the default is a real dry-run and --confirm performs the write.
        intake_args = (
            "intake",
            "--blueprint", str(self.blueprint_source),
            "--source-ref", "inputs/bp/order-blueprint.json",
            "--output", self.relative(self.baseline),
        )
        dry_intake = self.run_script(BLUEPRINT_FLOW, *intake_args)
        self.assertFalse(self.baseline.exists())
        self.assertFalse(json.loads(dry_intake.stdout)["plan"]["confirmed"])
        self.run_script(BLUEPRINT_FLOW, *intake_args, "--confirm")
        baseline = read_json(self.baseline)
        blueprint_sha256 = baseline["blueprint"]["sha256"]
        self.assertEqual("bp-owner", baseline["intake"]["authority"])

        # The technical audit must cover all nine dimensions before feedback can exist.
        findings = self.inputs / "frontend" / "technical-findings.json"
        write_json(findings, audit_findings(blueprint_sha256))
        audit_args = (
            "--baseline", str(self.baseline),
            "--findings", str(findings),
            "--output", self.relative(self.assessment),
        )
        dry_audit = self.run_script(TECHNICAL_AUDIT, *audit_args)
        self.assertFalse(self.assessment.exists())
        self.assertFalse(json.loads(dry_audit.stdout)["confirmed"])
        self.run_script(TECHNICAL_AUDIT, *audit_args, "--confirm")
        assessment = read_json(self.assessment)
        self.assertTrue(assessment["audit_complete"])
        self.assertEqual(set(DIMENSIONS), set(assessment["coverage_receipt"]["dimensions"]))
        self.assertEqual(9, len(assessment["coverage_receipt"]["coverage_units"]))

        feedback_list = self.working / "feedback-list.md"
        response_template = self.working / "bp-response-template.md"
        feedback_args = (
            "compile-feedback",
            "--baseline", str(self.baseline),
            "--assessment", str(self.assessment),
            "--register-output", self.relative(self.register),
            "--list-output", self.relative(feedback_list),
            "--template-output", self.relative(response_template),
        )
        self.run_script(BLUEPRINT_FLOW, *feedback_args)
        self.assertFalse(self.register.exists())
        self.run_script(BLUEPRINT_FLOW, *feedback_args, "--confirm")
        self.assertEqual(
            ["FB-AUDIT-RULE-STATE", "FB-AUDIT-BACKEND"],
            [item["id"] for item in read_json(self.register)["questions"]],
        )
        self.assertLess(
            feedback_list.read_text(encoding="utf-8").index("FB-AUDIT-RULE-STATE"),
            feedback_list.read_text(encoding="utf-8").index("FB-AUDIT-BACKEND"),
        )

        self.run_script(
            BLUEPRINT_FLOW,
            "select-mode", "--register", str(self.register), "--mode", "dialog",
            "--output", self.relative(self.register), "--confirm",
        )
        next_question = json.loads(
            self.run_script(BLUEPRINT_FLOW, "dialog-next", "--register", str(self.register)).stdout
        )
        self.assertEqual("FB-AUDIT-RULE-STATE", next_question["question"]["id"])
        self.run_script(
            BLUEPRINT_FLOW,
            "dialog-answer", "--register", str(self.register),
            "--question-id", "FB-AUDIT-RULE-STATE", "--option-id", "OPTION-05-A",
            "--comment", "接受推荐；另一项等待 BP 正式决定",
            "--output", self.relative(self.register), "--confirm",
        )
        partial_register = read_json(self.register)
        self.assertEqual("answered-pending-normalization", partial_register["questions"][0]["status"])
        self.assertEqual("open", partial_register["questions"][1]["status"])
        self.assertIsNone(partial_register["questions"][0]["decision_ref"])

        # A BP-owner delta formalizes both decisions. A naked delta must still be rejected.
        delta_document = {
            "schema_version": 2,
            "document_type": "blueprint-decision-delta",
            "authority": "bp-owner",
            "delta": {
                "id": "DELTA-ORDER-1",
                "version": "1.0.0",
                "base_blueprint_version": baseline["blueprint"]["version"],
                "base_blueprint_sha256": blueprint_sha256,
                "owner": "BP-OWNER-ORDER",
                "approved_at": "2026-07-15T12:00:00+08:00",
                "approval_state": "approved",
                "approval_ref": "BP-DECISION-ORDER-1",
                "affected_ids": ["RULE-ORDER-SAVE"],
                "changes": [{
                    "id": "CHANGE-ORDER-SAVE-1",
                    "target_id": "RULE-ORDER-SAVE",
                    "decision": "使用服务端权威版本，冲突时保留本地输入并要求人工重试",
                    "semantic_patch": {"summary": "服务端版本权威；冲突必须显式恢复"},
                    "resolves_feedback_ids": ["FB-AUDIT-RULE-STATE", "FB-AUDIT-BACKEND"],
                }],
                "exceptions": [],
                "supersedes": [],
            },
        }
        write_json(self.delta, delta_document)
        naked = self.run_script(
            PRODUCT_COMPILER,
            "--project-root", str(self.root),
            "--blueprint-baseline", str(self.baseline),
            "--decision-delta", str(self.delta),
            expect=1,
        )
        self.assertIn("acceptance receipt", naked.stderr)
        self.assertFalse((self.working / "01_frontend-domain-projection.yaml").exists())

        self.run_script(
            BLUEPRINT_FLOW,
            "accept-delta", "--baseline", str(self.baseline), "--delta", str(self.delta),
            "--register", str(self.register), "--output", self.relative(self.delta),
            "--receipt-output", self.relative(self.delta_receipt), "--register-output", self.relative(self.register),
        )
        self.assertFalse(self.delta_receipt.exists())
        self.run_script(
            BLUEPRINT_FLOW,
            "accept-delta", "--baseline", str(self.baseline), "--delta", str(self.delta),
            "--register", str(self.register), "--output", self.relative(self.delta),
            "--receipt-output", self.relative(self.delta_receipt), "--register-output", self.relative(self.register),
            "--confirm",
        )
        self.assertTrue(all(item["status"] == "resolved" for item in read_json(self.register)["questions"]))

        accepted_dry_run = self.product_compile()
        self.assertTrue(json.loads(accepted_dry_run.stdout)["dry_run"])
        self.assertFalse((self.working / "01_frontend-domain-projection.yaml").exists())
        self.product_compile(confirm=True)
        readiness_path = self.working / "07_frontend-readiness-audit.yaml"
        blocked_readiness = read_json(readiness_path)
        backend_gate = next(
            gate for gate in blocked_readiness["modules"][0]["gates"] if gate["role"] == "backend-dependency"
        )
        self.assertEqual("blocked", backend_gate["state"])
        self.assertFalse(blocked_readiness["modules"][0]["implementation_allowed"])

        # Provider-neutral UI/UX is mandatory and does not require an external design provider.
        uiux_path = self.working / "08_uiux-functional-spec.yaml"
        uiux_args = (
            "--baseline", str(self.baseline),
            "--process-model", str(self.working / "02_process-task-interface-model.yaml"),
            "--assessment", str(self.assessment),
            "--output", self.relative(uiux_path),
        )
        self.run_script(UIUX_COMPILER, *uiux_args)
        self.assertFalse(uiux_path.exists())
        self.run_script(UIUX_COMPILER, *uiux_args, "--confirm")
        uiux = read_json(uiux_path)
        self.assertTrue(uiux["provider_neutral"])
        self.assertFalse(uiux["provider_overlay"]["required"])
        self.assertEqual("PAGE-ORDER", uiux["page_contracts"][0]["id"])

        # Frontend's candidate contract blocks first; Backend/API owner approval promotes readiness.
        proposal_input = self.inputs / "frontend" / "backend-proposal.json"
        write_json(proposal_input, backend_contract(blueprint_sha256, "proposal"))
        backend_args = ("--input", str(proposal_input), "--project-root", str(self.root))
        proposal_dry = self.run_script(BACKEND_COMPILER, *backend_args)
        self.assertFalse(self.backend_handoff.exists())
        self.assertEqual("not-ready", json.loads(proposal_dry.stdout)["backend_readiness"]["state"])
        self.run_script(BACKEND_COMPILER, *backend_args, "--confirm")
        self.assertEqual("not-ready", read_json(self.backend_handoff)["backend_readiness"]["state"])
        self.product_compile(self.backend_handoff, uiux_path, confirm=True)
        self.assertFalse(read_json(readiness_path)["modules"][0]["implementation_allowed"])

        approved_input = self.inputs / "backend" / "orders-baseline.json"
        write_json(approved_input, backend_contract(blueprint_sha256, "baseline"))
        self.run_script(
            BACKEND_COMPILER,
            "--input", str(approved_input), "--project-root", str(self.root), "--confirm",
        )
        self.assertEqual("ready", read_json(self.backend_handoff)["backend_readiness"]["state"])
        self.product_compile(self.backend_handoff, uiux_path, confirm=True)
        readiness = read_json(readiness_path)
        self.assertTrue(readiness["modules"][0]["implementation_allowed"])
        self.assertTrue(all(gate["state"] == "ready" for gate in readiness["modules"][0]["gates"]))

        # Human-maintained engineering decisions remain a machine source beside compiled models.
        write_json(self.working / "05_engineering-decision-log.yaml", {
            "schema_version": 2,
            "document_type": "engineering-decision-log",
            "blueprint_sha256": blueprint_sha256,
            "decisions": [{
                "id": "DECISION-ORDER-CONFLICT-UI",
                "status": "accepted",
                "title": "保留冲突前的未提交输入",
                "rationale": "帮助运营人员安全恢复",
            }],
        })

        # Repository reconciliation upgrades authoritative graph 06 using real file hashes and symbols.
        order_page = self.root / "src" / "OrderPage.tsx"
        api = self.root / "src" / "api.ts"
        test_file = self.root / "tests" / "order.test.ts"
        order_page.parent.mkdir(parents=True)
        test_file.parent.mkdir(parents=True)
        api.write_text(
            "export async function saveOrder(orderId: string, version: number) { return { orderId, version: version + 1 }; }\n",
            encoding="utf-8",
            newline="\n",
        )
        order_page.write_text(
            "import { saveOrder } from './api';\n"
            "export function OrderPage() { void saveOrder('ORDER-1', 1); return <main>企业订单审批工作台</main>; }\n",
            encoding="utf-8",
            newline="\n",
        )
        test_file.write_text(
            "test('submits order', () => { expect(true).toBe(true); });\n",
            encoding="utf-8",
            newline="\n",
        )
        mapping = self.inputs / "frontend" / "repository-mapping.json"
        verification = self.inputs / "frontend" / "repository-verification.json"
        hashes = {
            "src/OrderPage.tsx": hashlib.sha256(order_page.read_bytes()).hexdigest(),
            "src/api.ts": hashlib.sha256(api.read_bytes()).hexdigest(),
            "tests/order.test.ts": hashlib.sha256(test_file.read_bytes()).hexdigest(),
        }
        coordinates = [
            ("PAGE-ORDER", "renders", "src/OrderPage.tsx", "OrderPage"),
            ("ACTION-SAVE-ORDER", "invokes", "src/api.ts", "saveOrder"),
            ("SCENE-ACCEPT-ORDER-SAVE", "verified_by", "tests/order.test.ts", "test:submits order"),
        ]
        write_json(mapping, {"edges": [{
            "source_id": source,
            "relation": relation,
            "target_coordinate": {"file_path": file_path, "symbol": symbol},
            "evidence_state": "direct-verified",
            "evidence": {"file_sha256": hashes[file_path]},
        } for source, relation, file_path, symbol in coordinates]})
        write_json(verification, {"verifications": [{
            "file_path": file_path,
            "symbol": symbol,
            "file_sha256": hashes[file_path],
            "evidence_ids": [f"VERIFY-{index}"],
        } for index, (_, _, file_path, symbol) in enumerate(coordinates, start=1)]})
        scan_args = (
            "--project-root", str(self.root),
            "--mapping", str(mapping),
            "--verification", str(verification),
        )
        scan_dry = self.run_script(REPOSITORY_SCANNER, *scan_args)
        self.assertTrue(json.loads(scan_dry.stdout)["dry_run"])
        graph_before = (self.working / "06_traceability-impact-graph.yaml").read_bytes()
        self.run_script(REPOSITORY_SCANNER, *scan_args, "--confirm")
        self.assertNotEqual(graph_before, (self.working / "06_traceability-impact-graph.yaml").read_bytes())
        graph = read_json(self.working / "06_traceability-impact-graph.yaml")
        verified_coordinates = {
            (node["repository_coordinate"]["file_path"], node["repository_coordinate"]["symbol"])
            for node in graph["nodes"]
            if node.get("coordinate_state") == "verified" and isinstance(node.get("repository_coordinate"), dict)
        }
        self.assertEqual(
            {(file_path, symbol) for _, _, file_path, symbol in coordinates},
            verified_coordinates,
        )

        # The status source is explicit; profile confirmation and rendering keep their own gates.
        status_path = self.working / "00_working-status.yaml"
        write_json(status_path, {
            "schema_version": 2,
            "document_type": "working-status",
            "phase": "readiness",
            "blueprint_sha256": blueprint_sha256,
            "scope_ids": ["MODULE-ORDER"],
            "stale_ids": [],
            "profile_confirmation": {
                "state": "recommended",
                "recommended_profile": "light",
                "selected_profile": "light",
            },
            "compile_authorized": False,
            "implementation_authorization": {"state": "not-authorized"},
            "verification_reconciliation": {"state": "not-started"},
        })
        recommend = self.run_script(DELIVERY_RENDERER, "--project-root", str(self.root), "--recommend")
        self.assertEqual("full", json.loads(recommend.stdout)["recommended_profile"])
        delivery_root = self.frontend / "20_delivery"
        self.assertFalse(delivery_root.exists())
        profile_args = (
            "--project-root", str(self.root),
            "--confirm-profile", "full",
            "--confirmed-by", "PRODUCT-OWNER-ORDER",
            "--confirmed-at", "2026-07-15T14:00:00+08:00",
            "--override-reason", "企业 Web 前端需要完整角色交付视图",
        )
        self.run_script(DELIVERY_RENDERER, *profile_args)
        self.assertFalse(read_json(status_path)["compile_authorized"])
        self.run_script(DELIVERY_RENDERER, *profile_args, "--apply")
        render_args = ("--project-root", str(self.root), "--render")
        self.run_script(DELIVERY_RENDERER, *render_args)
        self.assertFalse(delivery_root.exists())
        rendered = self.run_script(DELIVERY_RENDERER, *render_args, "--apply")
        self.assertEqual("full", json.loads(rendered.stdout)["profile"])
        self.assertEqual(7, len(list(delivery_root.glob("*.md"))))

        anatomy_path = self.root / "outputs" / "FRONTEND-ANATOMY.md"
        anatomy_args = ("--project-root", str(self.root))
        self.run_script(ANATOMY_COMPILER, *anatomy_args)
        self.assertFalse(anatomy_path.exists())
        self.run_script(ANATOMY_COMPILER, *anatomy_args, "--apply")
        self.run_script(ANATOMY_COMPILER, *anatomy_args, "--check")

        # User-authorized implementation, then real code/API/test/runtime evidence reconciliation.
        authorize_args = (
            "authorize", "--status", str(status_path), "--readiness", str(readiness_path),
            "--uiux", str(uiux_path),
            "--actor", "PRODUCT-OWNER-ORDER", "--authorized-at", "2026-07-15T14:10:00+08:00",
            "--module-id", "MODULE-ORDER", "--expires-at", "2026-07-16T14:10:00+08:00",
            "--invalidation-condition", "BP 蓝图或后端 baseline 发生变化",
            "--output", self.relative(status_path),
        )
        self.run_script(LIFECYCLE, *authorize_args)
        self.assertEqual("readiness", read_json(status_path)["phase"])
        self.run_script(LIFECYCLE, *authorize_args, "--confirm")
        self.assertEqual("authorized", read_json(status_path)["implementation_authorization"]["state"])

        verification_evidence = self.inputs / "frontend" / "implementation-evidence.json"
        write_json(verification_evidence, {
            "schema_version": 1,
            "document_type": "frontend-verification-evidence",
            "blueprint_sha256": blueprint_sha256,
            "module_results": [{
                "id": "MODULE-ORDER",
                "outcome": "verified",
                "evidence": {
                    "code": ["src/OrderPage.tsx::OrderPage", "src/api.ts::saveOrder"],
                    "api": ["backend/contracts/orders.yaml#API-ORDER-SAVE"],
                    "test": ["tests/order.test.ts::test:submits order"],
                    "runtime": ["runtime://order-save/e2e-verified"],
                },
                "notes": "订单提交主流程验证通过",
            }],
        })
        reconcile_args = (
            "reconcile", "--status", str(status_path), "--evidence", str(verification_evidence),
            "--actor", "FRONTEND-LEAD", "--reconciled-at", "2026-07-15T14:20:00+08:00",
            "--output", self.relative(status_path),
        )
        self.run_script(LIFECYCLE, *reconcile_args)
        self.assertEqual("pending", read_json(status_path)["verification_reconciliation"]["state"])
        self.run_script(LIFECYCLE, *reconcile_args, "--confirm")
        self.assertEqual("verified", read_json(status_path)["verification_reconciliation"]["state"])

        maintenance_receipt = self.working / "frontend-maintenance-receipt.json"
        receipt_args = (
            "receipt", "--status", str(status_path),
            "--task-id", "TASK-ORDER-FRONTEND-1", "--review-range", "BP-ORDER@1.0.0..implementation",
            "--output", self.relative(maintenance_receipt),
        )
        self.run_script(LIFECYCLE, *receipt_args)
        self.assertFalse(maintenance_receipt.exists())
        self.run_script(LIFECYCLE, *receipt_args, "--confirm")
        receipt = read_json(maintenance_receipt)
        self.assertEqual("what-frontend-coding-should-do", receipt["component_id"])
        self.assertEqual("changed", receipt["decision"])

        # Finish-work maintenance refreshes compiled views and the self-contained Anatomy.
        self.run_script(DELIVERY_RENDERER, *render_args, "--apply")
        self.run_script(ANATOMY_COMPILER, *anatomy_args, "--apply")
        self.run_script(ANATOMY_COMPILER, *anatomy_args, "--check")
        anatomy = anatomy_path.read_text(encoding="utf-8")
        for expected in (
            "BP-ORDER",
            "PAGE-ORDER",
            "UI/UX",
            "CAPABILITY-ORDER-SAVE",
            "src/OrderPage.tsx",
            "test:submits order",
            "fully-ready",
        ):
            self.assertIn(expected, anatomy)

        validation = self.run_script(PROJECT_VALIDATOR, "--project-root", str(self.root))
        report = json.loads(validation.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual([], report["errors"])


if __name__ == "__main__":
    unittest.main()
