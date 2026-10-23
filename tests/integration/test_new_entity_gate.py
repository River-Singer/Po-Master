"""Integration tests for the New Entity Gate (pipeline slot 5, PR-4).

Scenario coverage (PRD chapter 0, S1):

- S1  the prototype shows ``[新建]`` / ``[+]`` / ``[+新建]`` - three
      presentations of ONE component. Proposals registering them as three
      components (Semantic/Behavioral/Permission all NONE, presentation-only
      difference) are DENIED with REUSE+VARIANT guidance citing the most
      similar existing entity (MasterButton).
- a genuine-difference proposal (declared difference WITH evidence citing a
  real project file) is ALLOW_NEW.
- anti-fabrication: a declared difference WITHOUT evidence - or citing a
  nonexistent file - fails closed (the AI must not invent differences to
  pass the gate).
- unregistered dimension fail (D7): an apis proposal without
  entity-registry/apis.yaml fails closed with build-the-registry guidance.
- components dimension queries the EXISTING component-registry (no file of
  its own); an exact-id duplicate is DENIED; an empty-comparator all-NONE
  proposal is honestly UNCERTAIN_CONFIRM_REQUIRED (never a fabricated ALLOW).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
GATE = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/evaluate_new_entity.py"

MASTER_BUTTON = {
    "capability_id": "CONTROL.BUTTON",
    "name_zh": "新建按钮",
    "category": "control",
    "summary": (
        "通用动作按钮：新建/提交/确认；原型 [新建]、[+]、[+新建] 三种表现是同一组件的"
        " VARIANT/CONFIG，不另建组件"
    ),
    "canonical_implementation": {"component": "MasterButton"},
}


def _ten_questions(difference_answers: dict | None = None, conclusion: str = "NEW") -> dict:
    """A ten-question record; difference_answers overrides ②③⑤ rows."""
    rows = {
        "existing_search": "搜索过 component-registry，未发现完全同义组件",
        "semantic_difference": "NONE",
        "behavioral_difference": "NONE",
        "lifecycle": "与既有实体同生命周期",
        "permission": "NONE",
        "state": "无独立状态",
        "contract": "props 契约相同",
        "why_variant_config_composition_insufficient": "仅表现差异，未证明",
        "duplication_risk": "与 CONTROL.BUTTON 高度相似",
    }
    rows.update(difference_answers or {})
    return {
        "answers": [
            {"question": question, "answer": answer}
            for question, answer in rows.items()
        ],
        "conclusion": conclusion,
    }


class _ConsumerProject:
    """A fabricated consumer project with the opt-in registries."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)
        # A real project file difference-evidence may cite.
        self.evidence_file = self.root / "outputs" / "frontend" / "00_input" / "req.md"
        self.evidence_file.parent.mkdir(parents=True, exist_ok=True)
        self.evidence_file.write_text(
            "需求：导出任务需要独立的后台任务进度轮询与取消行为\n", encoding="utf-8"
        )

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def write_component_registry(self, components: list[dict]) -> None:
        (self.planned / "component-registry.yaml").write_text(
            json.dumps({"components": components}, ensure_ascii=False), encoding="utf-8"
        )

    def write_entity_registry(self, dimension: str, entities: list[dict]) -> None:
        registry_dir = self.planned / "entity-registry"
        registry_dir.mkdir(parents=True, exist_ok=True)
        (registry_dir / f"{dimension}.yaml").write_text(
            json.dumps(
                {
                    "document_type": "entity-registry",
                    "schema_version": 1,
                    "dimension": dimension,
                    "entities": entities,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def proposal_path(self, proposal: dict, name: str = "proposal.json") -> Path:
        path = self.root / name
        path.write_text(json.dumps(proposal, ensure_ascii=False), encoding="utf-8")
        return path

    def run_gate(self, proposal: dict) -> subprocess.CompletedProcess:
        path = self.proposal_path(proposal)
        return subprocess.run(
            [sys.executable, str(GATE), "--project-root", str(self.root), "--proposal", str(path)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    @staticmethod
    def payload(result: subprocess.CompletedProcess) -> dict:
        return json.loads(result.stdout or result.stderr)


def _component_proposal(entity_id: str, name: str, summary: str,
                        record: dict | None = None) -> dict:
    return {
        "dimension": "components",
        "id": entity_id,
        "name": name,
        "summary": summary,
        "ten_question_record": record or _ten_questions(),
    }


class S1ComponentVariantTests(unittest.TestCase):
    """S1：三种「新建」表现注册成三个组件的提案全部被 DENIED → REUSE+VARIANT。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_component_registry([MASTER_BUTTON])

    def test_three_presentation_variants_are_all_denied_with_reuse_guidance(self) -> None:
        variants = (
            ("CONTROL.BUTTON.CREATE", "CreateTextButton",
             "原型含 [新建] 标记的按钮，带图标与文本，用于创建记录"),
            ("CONTROL.BUTTON.PLUS", "CreateIconButton",
             "原型含 [+] 标记的按钮，仅图标，用于新建动作"),
            ("CONTROL.BUTTON.PLUS_TEXT", "CreateIconTextButton",
             "原型含 [+新建] 标记的按钮，图标加文本，用于新建提交"),
        )
        for entity_id, name, summary in variants:
            with self.subTest(name):
                result = self.project.run_gate(
                    _component_proposal(entity_id, name, summary)
                )
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                payload = self.project.payload(result)
                self.assertEqual("DENIED_REUSE_VARIANT", payload["decision"])
                self.assertTrue(payload["ok"], "DENY 是合法判定结果（ok=true）")
                # Guidance cites the most similar existing entity.
                self.assertIn("REUSE+VARIANT", payload["guidance"])
                self.assertIn("CONTROL.BUTTON", payload["guidance"])
                similar_ids = [row["id"] for row in payload["similar_entities"]]
                self.assertIn("CONTROL.BUTTON", similar_ids)
                self.assertTrue(
                    any("S1 拦截" in reason for reason in payload["reasons"]),
                    payload["reasons"],
                )

    def test_exact_id_duplicate_is_denied_even_with_declared_differences(self) -> None:
        record = _ten_questions({
            "behavioral_difference": "按钮行为不同",
        })
        # attach real evidence so the gate reaches the id-duplicate branch
        record["answers"][2]["evidence"] = [{
            "file": "outputs/frontend/00_input/req.md", "field": "需求", "value": "导出",
        }]
        result = self.project.run_gate(
            _component_proposal("CONTROL.BUTTON", "CreateTextButton", "新建按钮", record)
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual("DENIED_REUSE_VARIANT", payload["decision"])
        self.assertIn("已登记", payload["guidance"])

    def test_genuine_difference_with_evidence_is_allowed(self) -> None:
        record = _ten_questions({
            "semantic_difference": "导出任务不是按钮：承载后台任务进度轮询语义",
            "behavioral_difference": "行为独立：轮询进度、可取消、失败重试",
            "permission": "导出权限码 EXPORT.TASK 与按钮权限不同",
        })
        for index, question in enumerate(record["answers"]):
            if question["question"] in (
                "semantic_difference", "behavioral_difference", "permission",
            ):
                question["evidence"] = [{
                    "file": "outputs/frontend/00_input/req.md",
                    "field": "需求行",
                    "value": "独立的后台任务进度轮询与取消行为",
                }]
        result = self.project.run_gate(
            _component_proposal(
                "CONTROL.EXPORT_TASK", "ExportTaskPanel",
                "导出任务面板：进度轮询/取消/重试，非按钮表现", record,
            )
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual("ALLOW_NEW", payload["decision"])

    def test_reuse_conclusion_proposal_declines_newness(self) -> None:
        result = self.project.run_gate(
            _component_proposal(
                "CONTROL.BUTTON.CREATE", "CreateTextButton", "新建按钮",
                _ten_questions(conclusion="REUSE"),
            )
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual("DENIED_REUSE_VARIANT", payload["decision"])
        self.assertIn("REUSE", payload["guidance"])


class AntiFabricationTests(unittest.TestCase):
    """编差异防骗：差异声明必须带真实 evidence，否则 fail-closed。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_component_registry([MASTER_BUTTON])

    def test_difference_claim_without_evidence_fails_closed(self) -> None:
        record = _ten_questions({"behavioral_difference": "行为完全不同"})
        result = self.project.run_gate(
            _component_proposal("CONTROL.X", "XButton", "新建按钮", record)
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertTrue(
            any("evidence" in reason and "fail-closed" in reason for reason in payload["reasons"]),
            payload["reasons"],
        )

    def test_difference_claim_citing_nonexistent_file_fails_closed(self) -> None:
        record = _ten_questions({"permission": "权限不同"})
        record["answers"][4]["evidence"] = [{
            "file": "outputs/frontend/10_planned/does-not-exist.yaml",
            "field": "x", "value": "y",
        }]
        result = self.project.run_gate(
            _component_proposal("CONTROL.X", "XButton", "新建按钮", record)
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("不存在" in reason for reason in payload["reasons"]), payload["reasons"])

    def test_missing_conclusion_is_a_shape_error(self) -> None:
        proposal = _component_proposal("CONTROL.X", "XButton", "新建按钮")
        del proposal["ten_question_record"]["conclusion"]
        result = self.project.run_gate(proposal)
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("conclusion" in reason for reason in payload["reasons"]))


class FileDimensionTests(unittest.TestCase):
    """五维度 entity-registry：未注册维度 fail / 重复 DENIED / 空 comparator UNCERTAIN。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)

    def _apis_proposal(self, record: dict | None = None) -> dict:
        return {
            "dimension": "apis",
            "id": "API.ORDER.EXPORT",
            "name": "订单导出",
            "summary": "导出订单报表为后台任务，轮询进度并可取消",
            "ten_question_record": record or _ten_questions(),
        }

    def test_unregistered_dimension_fails_closed_with_registry_guidance(self) -> None:
        result = self.project.run_gate(self._apis_proposal())
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertTrue(
            any(
                "entity-registry/apis.yaml" in reason and "先创建" in reason
                for reason in payload["reasons"]
            ),
            payload["reasons"],
        )

    def test_registered_dimension_all_none_with_comparator_is_denied(self) -> None:
        self.project.write_entity_registry("apis", [{
            "id": "API.ORDER.EXPORT",
            "name": "订单导出任务",
            "dimension": "apis", "owner_lane": "frontend", "status": "CURRENT",
            "summary": "订单报表导出后台任务", "created_via": "seed",
        }])
        result = self.project.run_gate(self._apis_proposal())
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertEqual("DENIED_REUSE_VARIANT", payload["decision"])
        self.assertIn("API.ORDER.EXPORT", payload["guidance"])

    def test_all_none_without_any_comparator_is_uncertain_not_fabricated_allow(self) -> None:
        """comparator 是不同域实体（仅共享命名空间词根 api，<2 关键词）→ 无疑似重复行。"""
        self.project.write_entity_registry("apis", [{
            "id": "API.AUTH.LOGIN",
            "name": "登录接口",
            "dimension": "apis", "owner_lane": "frontend", "status": "CURRENT",
            "summary": "认证登录，返回会话 token", "created_via": "seed",
        }])
        result = self.project.run_gate(self._apis_proposal())
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = self.project.payload(result)
        self.assertEqual("UNCERTAIN_CONFIRM_REQUIRED", payload["decision"])
        self.assertTrue(
            any("UNCERTAIN" in reason for reason in payload["reasons"]), payload["reasons"]
        )

    def test_components_dimension_requires_component_registry(self) -> None:
        """components 无 component-registry/pattern-registry → 无法执行①搜索，fail-closed。"""
        result = self.project.run_gate(
            _component_proposal("CONTROL.X", "XButton", "新建按钮")
        )
        self.assertEqual(1, result.returncode)
        payload = self.project.payload(result)
        self.assertFalse(payload["ok"])
        self.assertTrue(
            any("component-registry" in reason for reason in payload["reasons"]),
            payload["reasons"],
        )


class SearchSimilarityTests(unittest.TestCase):
    """①现有实体搜索/⑨重复风险的确定性匹配面。"""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_component_registry([MASTER_BUTTON])

    def test_shared_cjk_bigram_reports_similarity_row(self) -> None:
        result = self.project.run_gate(
            _component_proposal("CONTROL.X", "XButton", "新建动作")
        )
        payload = self.project.payload(result)
        similar = {row["id"]: row for row in payload["similar_entities"]}
        self.assertIn("CONTROL.BUTTON", similar)
        self.assertIn("新建", similar["CONTROL.BUTTON"]["shared"])

    def test_disimilar_english_only_proposal_reports_no_rows(self) -> None:
        result = self.project.run_gate(
            _component_proposal("CHART.KPI_SPARK", "KpiSparkline", "tiny sparkline metric")
        )
        payload = self.project.payload(result)
        self.assertEqual([], payload["similar_entities"])
        self.assertEqual("UNCERTAIN_CONFIRM_REQUIRED", payload["decision"])



class RegisteredEntityAuditTests(unittest.TestCase):
    """P3-2 (PM-CONTENT-02): rows created through the gate keep proving their ten-question evidence."""

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        sys.path.insert(0, str(GATE.parent))
        sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

    def _entity(self, evidence_file: str, **extra) -> dict:
        record = _ten_questions()
        for row in record["answers"]:
            if row["question"] == "semantic_difference":
                row["answer"] = "导出是后台任务，需要独立的进度轮询与取消"
                row["evidence"] = [{"file": evidence_file, "field": "需求", "value": "后台任务进度轮询与取消"}]
        entity = {
            "id": "API.EXPORT.JOB", "name": "导出任务", "dimension": "apis", "owner_lane": "frontend",
            "status": "APPROVED", "summary": "后台导出任务的进度轮询与取消", "created_via": "new_entity_gate",
            "ten_question_record": record,
        }
        entity.update(extra)
        return entity

    def test_registered_entity_without_evidence_blocks_authorize(self) -> None:
        import evaluate_new_entity  # noqa: PLC0415
        import frontend_gate_registry  # noqa: PLC0415

        self.project.write_entity_registry("apis", [
            self._entity("outputs/frontend/00_input/deleted-requirement.md"),
            {"id": "API.LEGACY.LIST", "name": "旧列表", "dimension": "apis", "owner_lane": "frontend",
             "status": "APPROVED", "summary": "迁移导入", "created_via": "migration"},
        ])
        audit = evaluate_new_entity.audit_registered_entities(self.project.root)
        self.assertTrue(any("API.EXPORT.JOB" in item and "不存在" in item for item in audit), audit)
        self.assertFalse(any("API.LEGACY.LIST" in item for item in audit), audit)
        errors = frontend_gate_registry.authorize_gate_errors(self.project.root)
        self.assertTrue(
            any(item.startswith("[fe.rgp.new_entity] ") and "API.EXPORT.JOB" in item for item in errors), errors,
        )

        self.project.write_entity_registry("apis", [self._entity("outputs/frontend/00_input/req.md")])
        self.assertEqual([], evaluate_new_entity.audit_registered_entities(self.project.root))
        self.assertFalse(any(item.startswith("[fe.rgp.new_entity] ")
                             for item in frontend_gate_registry.authorize_gate_errors(self.project.root)))

    def test_gate_created_row_without_record_or_with_reuse_conclusion_blocks(self) -> None:
        import evaluate_new_entity  # noqa: PLC0415

        entity = self._entity("outputs/frontend/00_input/req.md")
        entity.pop("ten_question_record")
        self.project.write_entity_registry("apis", [entity])
        audit = evaluate_new_entity.audit_registered_entities(self.project.root)
        self.assertTrue(any("ten_question_record" in item for item in audit), audit)

        reuse = self._entity("outputs/frontend/00_input/req.md")
        reuse["ten_question_record"]["conclusion"] = "REUSE"
        self.project.write_entity_registry("apis", [reuse])
        audit = evaluate_new_entity.audit_registered_entities(self.project.root)
        self.assertTrue(any("REUSE" in item for item in audit), audit)

if __name__ == "__main__":
    unittest.main()
