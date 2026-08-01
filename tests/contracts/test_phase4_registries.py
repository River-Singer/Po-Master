"""Contract tests for Phase 4 state/data-model registries."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
DOCUMENT_CONTRACTS = SCHEMA_ROOT / "document-contracts.json"


class StateMachineRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "state-machine-registry.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_machine_requires_id_scope_states_transitions(self) -> None:
        required = set(self.schema["$defs"]["state-machine"]["required"])
        self.assertTrue({"id", "scope", "states", "transitions"}.issubset(required))

    def test_transition_requires_from_to_trigger(self) -> None:
        required = set(self.schema["$defs"]["transition"]["required"])
        self.assertTrue({"from", "to", "trigger"}.issubset(required))

    def test_registered_in_contracts(self) -> None:
        self.assertIn("state-machine-registry", self.contracts["document_types"])


class SideEffectGraphSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "side-effect-graph.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_edge_requires_source_target_trigger(self) -> None:
        required = set(self.schema["$defs"]["edge"]["required"])
        self.assertTrue({"source", "target", "trigger"}.issubset(required))

    def test_max_retries_non_negative(self) -> None:
        self.assertEqual(self.schema["$defs"]["edge"]["properties"]["max_retries"]["minimum"], 0)

    def test_registered_in_contracts(self) -> None:
        self.assertIn("side-effect-graph", self.contracts["document_types"])


class DataModelRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "data-model-registry.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_layers_cover_required_set(self) -> None:
        layers = set(self.schema["$defs"]["model-layer"]["enum"])
        self.assertTrue({"api_dto", "domain", "view", "form", "grid_row", "command", "export"}.issubset(layers))

    def test_model_requires_id_and_layer(self) -> None:
        required = set(self.schema["$defs"]["model"]["required"])
        self.assertTrue({"id", "layer"}.issubset(required))

    def test_registered_in_contracts(self) -> None:
        self.assertIn("data-model-registry", self.contracts["document_types"])


class FieldSemanticRegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads((SCHEMA_ROOT / "field-semantic-registry.schema.json").read_text(encoding="utf-8"))
        cls.contracts = json.loads(DOCUMENT_CONTRACTS.read_text(encoding="utf-8"))

    def test_field_requires_id_meaning_type(self) -> None:
        required = set(self.schema["$defs"]["field"]["required"])
        self.assertTrue({"id", "business_meaning", "type"}.issubset(required))

    def test_sensitive_computed_boolean(self) -> None:
        for prop in ("sensitive", "computed"):
            self.assertEqual(self.schema["$defs"]["field"]["properties"][prop]["type"], "boolean")

    def test_registered_in_contracts(self) -> None:
        self.assertIn("field-semantic-registry", self.contracts["document_types"])


if __name__ == "__main__":
    unittest.main()
