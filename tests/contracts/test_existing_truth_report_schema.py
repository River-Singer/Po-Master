"""Contract tests for the F6 existing-truth report schema (PR-3).

Pins the structural contract of existing-truth-report.schema.json: document
identity, the five-state verdict enum aligned with the decision vocabulary
authority (decision-vocabulary.yaml, factsource F1 - the schema NEVER defines
the vocabulary itself), the Mutation Permit section (embedded projection,
never an independent file), the judgment/evidence required fields, and the
contract-index / document-contracts registration.
"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCHEMA_ROOT = COMPONENT / "references/schemas"
SCHEMA_PATH = SCHEMA_ROOT / "existing-truth-report.schema.json"
COMPILER_PATH = COMPONENT / "scripts/evaluate_existing_truth.py"
VOCABULARY_PATH = PACKAGE_ROOT / "references/decision-vocabulary.yaml"

LANES = ["frontend", "backend", "bp", "architect", "designer", "documenter"]
FIVE_STATES = ["SATISFIED", "GAP", "CONFLICT", "UNCERTAIN", "EVOLUTION_REQUIRED"]


def _load_compiler_module():
    spec = importlib.util.spec_from_file_location("evaluate_existing_truth", COMPILER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExistingTruthSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.vocabulary = yaml.safe_load(VOCABULARY_PATH.read_text(encoding="utf-8"))

    def test_schema_identity(self) -> None:
        self.assertEqual("https://json-schema.org/draft/2020-12/schema", self.schema["$schema"])
        self.assertEqual(
            "https://pomaster.local/schemas/existing-truth-report.schema.json", self.schema["$id"]
        )
        self.assertEqual(
            "existing-truth-report", self.schema["properties"]["document_type"]["const"]
        )
        self.assertEqual(1, self.schema["properties"]["schema_version"]["const"])
        for field in ("task_id", "judgments", "overall_verdict", "effective", "mutation_permit"):
            self.assertIn(field, self.schema["required"], field)

    def test_verdict_enum_aligns_with_decision_vocabulary_authority(self) -> None:
        """词汇权威联动：schema 的 verdict 枚举必须与 decision-vocabulary.yaml（F1）一致。

        The schema is a projection, never the definition - F1 is the only
        authority for the five states.
        """
        states = list(self.vocabulary["decision_states"])
        self.assertEqual(sorted(FIVE_STATES), sorted(states))
        self.assertEqual(
            sorted(FIVE_STATES), sorted(self.schema["$defs"]["verdict"]["enum"])
        )
        # overall_verdict reuses the same $defs/verdict enum via $ref.
        self.assertEqual(
            "#/$defs/verdict", self.schema["properties"]["overall_verdict"]["$ref"]
        )

    def test_permit_section_is_embedded_not_a_separate_file(self) -> None:
        """PRD §1.4: Mutation Permit 是报告内嵌投影（F7），不是独立文件。"""
        permit = self.schema["$defs"]["mutation_permit"]
        self.assertEqual(
            ["NONE", "LIMITED", "CORRECTION", "EVOLUTION"],
            permit["properties"]["type"]["enum"],
        )
        for field in (
            "id", "type", "holder", "reason", "bound_to", "scope",
            "granted_by", "expires_when", "status",
        ):
            self.assertIn(field, permit["required"], field)
        for field in ("allowed", "denied"):
            self.assertIn(field, permit["properties"]["scope"]["required"], field)
        # No permit schema file may exist next to the report schema (no
        # parallel fact source).
        self.assertFalse(
            (SCHEMA_ROOT / "mutation-permit.schema.json").exists(),
            "Mutation Permit 必须内嵌于 existing-truth-report，不得独立成文件",
        )

    def test_permit_derivation_table_is_pinned(self) -> None:
        module = _load_compiler_module()
        self.assertEqual(
            {
                "SATISFIED": "NONE",
                "GAP": "LIMITED",
                "CONFLICT": "CORRECTION",
                "EVOLUTION_REQUIRED": "EVOLUTION",
                "UNCERTAIN": "NONE",
            },
            module.PERMIT_TYPE_BY_VERDICT,
        )

    def test_aggregate_precedence_is_pinned(self) -> None:
        module = _load_compiler_module()
        self.assertEqual(
            ("CONFLICT", "EVOLUTION_REQUIRED", "UNCERTAIN", "GAP", "SATISFIED"),
            module.VERDICT_PRECEDENCE,
        )

    def test_judgment_required_fields(self) -> None:
        judgment = self.schema["$defs"]["judgment"]
        self.assertEqual(
            ["judgment_id", "subject", "verdict", "source", "evidence", "ack"],
            judgment["required"],
        )
        self.assertEqual(["machine", "ai"], judgment["properties"]["source"]["enum"])
        self.assertEqual(
            ["not_required", "pending", "acked", "not_applicable"],
            judgment["properties"]["ack"]["properties"]["status"]["enum"],
        )

    def test_evidence_requires_file_field_value(self) -> None:
        evidence = self.schema["$defs"]["evidence"]
        self.assertEqual(["file", "field", "value"], evidence["required"])
        self.assertEqual(1, evidence["properties"]["file"]["minLength"])
        self.assertEqual(1, evidence["properties"]["field"]["minLength"])
        self.assertEqual(False, evidence.get("additionalProperties", True))

    def test_uncertain_judgment_requires_todo_confirm(self) -> None:
        """jsonschema if/then: UNCERTAIN 判定必须带 todo_confirm（无法闭合，待确认）。"""
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - requirements.txt pins jsonschema
            self.skipTest("jsonschema not installed")
        validator = jsonschema.Draft202012Validator(self.schema)
        base = {
            "document_type": "existing-truth-report",
            "schema_version": 1,
            "task_id": "demo",
            "judgments": [],
            "overall_verdict": "UNCERTAIN",
            "effective": False,
            "mutation_permit": _permit(),
        }
        judgment = {
            "judgment_id": "JT-x",
            "subject": "x",
            "verdict": "UNCERTAIN",
            "source": "ai",
            "evidence": [{"file": "a.yaml", "field": "f", "value": 1}],
            "ack": {"status": "pending", "by": "", "at": ""},
        }
        document = json.loads(json.dumps(base))
        document["judgments"] = [dict(judgment)]  # no todo_confirm
        errors = list(validator.iter_errors(document))
        self.assertTrue(
            errors and all("todo_confirm" in e.message for e in errors),
            [e.message for e in errors],
        )
        document["judgments"][0]["todo_confirm"] = True
        self.assertEqual([], list(validator.iter_errors(document)))

    def test_ack_policy_lane_enum_matches_pomaster_lanes(self) -> None:
        lanes = self.schema["properties"]["ack_policy"]["properties"]["ai_ack_required_lanes"]["items"]
        self.assertEqual(LANES, lanes["enum"])
        initiated = self.schema["properties"]["initiated_by_lane"]["enum"]
        self.assertEqual(LANES + ["unspecified"], initiated)

    def test_registered_in_contract_index_and_document_contracts(self) -> None:
        index = json.loads((SCHEMA_ROOT / "contract-index.json").read_text(encoding="utf-8"))
        contracts = json.loads(
            (SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8")
        )
        path_types = {
            item["path"]: item["document_type"] for item in index["machine_source_paths"]
        }
        self.assertEqual(
            "existing-truth-report",
            path_types["outputs/frontend/10_planned/existing-truth/<task-id>.yaml"],
        )
        self.assertIn(
            "outputs/frontend/10_planned/existing-truth", index["directory_paths"]
        )
        contract = contracts["document_types"]["existing-truth-report"]
        self.assertEqual(1, contract["schema_version"])
        # Shallow required paths (deep per-judgment shape stays with the
        # compiler's --check; an empty judgments list is a legal honest
        # "nothing adopted" report, exactly like frontend-gap-checklist).
        self.assertEqual(
            ["schema_version", "document_type", "task_id", "judgments"],
            contract["required_paths"][:4],
        )
        self.assertEqual(
            sorted(FIVE_STATES),
            sorted(contract["enum_paths"]["judgments[].verdict"]),
        )
        self.assertEqual(
            ["NONE", "LIMITED", "CORRECTION", "EVOLUTION"],
            contract["enum_paths"]["mutation_permit.type"],
        )

    def test_document_contracts_verdict_enum_aligns_with_vocabulary(self) -> None:
        contracts = json.loads(
            (SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8")
        )
        contract = contracts["document_types"]["existing-truth-report"]
        states = list(self.vocabulary["decision_states"])
        self.assertEqual(sorted(states), sorted(contract["enum_paths"]["overall_verdict"]))
        self.assertEqual(sorted(states), sorted(contract["enum_paths"]["judgments[].verdict"]))


def _permit() -> dict:
    return {
        "id": "MP-demo",
        "type": "NONE",
        "holder": "frontend",
        "reason": "test",
        "bound_to": "demo",
        "scope": {"allowed": [], "denied": ["outputs/**"]},
        "granted_by": "existing-truth-gate:auto",
        "expires_when": "task-closeout:demo",
        "status": "PENDING_ACK",
    }


if __name__ == "__main__":
    unittest.main()
