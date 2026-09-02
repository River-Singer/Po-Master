"""Integration tests for Phase 4 state/data-model compilers and gates."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SM_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_state_machines.py"
SE_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_side_effect_graph.py"
DM_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_data_model.py"
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self._baseline()
        self._process_interface()
        self._api_requirements()
        self._index()

    def _baseline(self) -> None:
        _write_json(
            self.root / "outputs/frontend/00_input/blueprint-baseline.yaml",
            {"schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"sha256": BASELINE_SHA, "id": "BP-1", "version": "1.0.0", "approval_state": "approved", "effective_state": "effective"}, "intake": {"source_kind": "bp-blueprint", "authority": "bp-owner"}, "scope_ids": [], "semantic_model": {}},
        )
        _write_yaml(
            self.root / "outputs/frontend/10_planned/00_lifecycle.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-lifecycle",
                "blueprint_sha256": BASELINE_SHA,
                "implementation_mode": "undecided",
                "tracks": {
                    "planning": {"state": "intake"},
                    "implementation": {"state": "not-started"},
                    "backend_contract": {"state": "not-applicable"},
                    "anatomy": {"state": "absent"},
                },
                "gates": {f"P{i}": {"state": "pending"} for i in range(8)},
            },
        )

    def _process_interface(self, states=None, transitions=None, pages=None) -> None:
        _write_json(
            self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml",
            {
                "schema_version": 3,
                "document_type": "process-task-interface-model",
                "blueprint_sha256": BASELINE_SHA,
                "pages": pages if pages is not None else [{"id": "PAGE.A"}],
                "processes": [], "tasks": [], "scenes": [],
                "states": states if states is not None else [],
                "transitions": transitions if transitions is not None else [],
            },
        )

    def _api_requirements(self, requirements=None) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/api-requirement-registry.yaml",
            {
                "schema_version": 1,
                "document_type": "api-requirement-registry",
                "blueprint_sha256": BASELINE_SHA,
                "requirements": requirements or [],
            },
        )

    def write_state_ownership(self, states) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml",
            {"schema_version": 1, "document_type": "state-ownership-matrix", "blueprint_sha256": BASELINE_SHA, "states": states},
        )

    def write_state_machine_registry(self, machines) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/state-machine-registry.yaml",
            {"schema_version": 1, "document_type": "state-machine-registry", "blueprint_sha256": BASELINE_SHA, "machines": machines},
        )

    def write_data_model(self, models) -> None:
        _write_yaml(
            self.root / "outputs/frontend/10_planned/data-model-registry.yaml",
            {"schema_version": 1, "document_type": "data-model-registry", "blueprint_sha256": BASELINE_SHA, "models": models},
        )

    def write_screen_blueprint(self, page_id: str, states: list[str]) -> None:
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        _write_yaml(
            sb_dir / f"{page_id}.yaml",
            {
                "schema_version": 1,
                "document_type": "screen-blueprint",
                "blueprint_sha256": BASELINE_SHA,
                "page": {"id": page_id, "status": "APPROVED", "template": {"id": "TODO:"}, "regions": [], "states": states, "actions": [], "api_requirements": []},
            },
        )

    def _index(self) -> None:
        _write_yaml(
            self.root / "outputs/frontend/index.yaml",
            {
                "schema_version": 3,
                "document_type": "frontend-output-index",
                "machine_source_paths": [
                    {"path": "outputs/frontend/00_input/blueprint-baseline.yaml", "document_type": "blueprint-baseline"},
                    {"path": "outputs/frontend/10_planned/02_process-task-interface.yaml", "document_type": "process-task-interface-model"},
                    {"path": "outputs/frontend/10_planned/api-requirement-registry.yaml", "document_type": "api-requirement-registry"},
                    {"path": "outputs/frontend/10_planned/state-ownership-matrix.yaml", "document_type": "state-ownership-matrix"},
                    {"path": "outputs/frontend/10_planned/state-machine-registry.yaml", "document_type": "state-machine-registry"},
                    {"path": "outputs/frontend/10_planned/data-model-registry.yaml", "document_type": "data-model-registry"},
                    {"path": "outputs/frontend/10_planned/screen-blueprints/<page-id>.yaml", "document_type": "screen-blueprint"},
                ],
            },
        )


class StateMachineCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("sm_test", SM_SCRIPT)

    def test_no_baseline_returns_empty(self) -> None:
        (self.fixture.root / "outputs/frontend/00_input/blueprint-baseline.yaml").unlink()
        self.assertEqual(self.module.compile_state_machines(self.fixture.root), {})

    def test_simple_page_ignored(self) -> None:
        self.fixture._process_interface(pages=[{"id": "PAGE.A"}], states=[{"id": "UISTATE-idle", "page_id": "PAGE.A", "dimension": "request", "value": "idle"}])
        docs = self.module.compile_state_machines(self.fixture.root)
        self.assertEqual(docs["outputs/frontend/10_planned/state-machine-registry.yaml"]["machines"], [])

    def test_complex_page_gets_machine(self) -> None:
        self.fixture._process_interface(
            pages=[{"id": "PAGE.A"}],
            states=[
                {"id": "UISTATE-idle", "page_id": "PAGE.A", "dimension": "request", "value": "idle"},
                {"id": "UISTATE-loading", "page_id": "PAGE.A", "dimension": "request", "value": "loading"},
                {"id": "UISTATE-ready", "page_id": "PAGE.A", "dimension": "request", "value": "ready"},
            ],
        )
        docs = self.module.compile_state_machines(self.fixture.root)
        machine = docs["outputs/frontend/10_planned/state-machine-registry.yaml"]["machines"][0]
        self.assertEqual(machine["id"], "SM.PAGE.A")
        self.assertEqual(len(machine["states"]), 3)


class SideEffectGraphCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("se_test", SE_SCRIPT)

    def test_command_requirement_derives_edge(self) -> None:
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.SUBMIT",
                "type": "command",
                "status": "PROPOSED",
                "source": {"page": "PAGE.A", "action": "ACTION.SUBMIT"},
                "frontend_states": {"success": "STATE.ready", "error": "STATE.error"},
            }
        ])
        docs = self.module.compile_side_effect_graph(self.fixture.root)
        edges = docs["outputs/frontend/10_planned/side-effect-graph.yaml"]["edges"]
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["source"], "ACTION.SUBMIT")


class DataModelCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("dm_test", DM_SCRIPT)

    def test_query_requirement_creates_dto_domain_view(self) -> None:
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.GET",
                "type": "query",
                "status": "PROPOSED",
                "source": {"page": "PAGE.A"},
                "request_need": {"identifiers": ["id"], "fields": []},
                "response_need": {"fields": ["name", "amount"]},
            }
        ])
        docs = self.module.compile_data_model(self.fixture.root)
        model_ids = {m["id"] for m in docs["outputs/frontend/10_planned/data-model-registry.yaml"]["models"]}
        self.assertIn("API_REQ.A.GET.DTO", model_ids)
        self.assertIn("API_REQ.A.GET.DOMAIN", model_ids)
        self.assertIn("API_REQ.A.GET.VIEW", model_ids)
        fields = docs["outputs/frontend/10_planned/field-semantic-registry.yaml"]["fields"]
        self.assertTrue(any(f["id"].startswith("API_REQ.A.GET.") for f in fields))

    def test_command_requirement_creates_form_command(self) -> None:
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.UPDATE",
                "type": "command",
                "status": "PROPOSED",
                "source": {"page": "PAGE.A", "action": "ACTION.SAVE"},
                "request_need": {"fields": ["name"]},
                "response_need": {"fields": []},
            }
        ])
        docs = self.module.compile_data_model(self.fixture.root)
        model_ids = {m["id"] for m in docs["outputs/frontend/10_planned/data-model-registry.yaml"]["models"]}
        self.assertIn("API_REQ.A.UPDATE.FORM", model_ids)
        self.assertIn("API_REQ.A.UPDATE.COMMAND", model_ids)

    # --- PR3 item 11 C: nullable fix + unit/precision heuristic ----------------

    def _field_sem_by_id(self, docs) -> dict:
        return {f["id"]: f for f in docs["outputs/frontend/10_planned/field-semantic-registry.yaml"]["fields"]}

    def test_identifier_field_nullable_false(self) -> None:
        # PR3 item 11 C: an identifier (kind="identifier") is the primary key ->
        # nullable=False (previously every field was nullable=True, including PKs).
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.GET", "type": "query", "status": "PROPOSED",
                "source": {"page": "PAGE.A"},
                "request_need": {"identifiers": ["id"]},
                "response_need": {"fields": ["name"]},
            }
        ])
        docs = self.module.compile_data_model(self.fixture.root)
        by_id = self._field_sem_by_id(docs)
        self.assertFalse(by_id["API_REQ.A.GET.ID"]["nullable"])  # identifier -> False
        self.assertTrue(by_id["API_REQ.A.GET.NAME"]["nullable"])  # query read field -> True

    def test_command_layer_field_nullable_false(self) -> None:
        # PR3 item 11 C: a write/command-layer field (command requirement) is
        # submit-required -> nullable=False; identifier still wins (False).
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.UPDATE", "type": "command", "status": "PROPOSED",
                "source": {"page": "PAGE.A", "action": "ACTION.SAVE"},
                "request_need": {"identifiers": ["id"], "fields": ["name", "amount"]},
                "response_need": {"fields": []},
            }
        ])
        docs = self.module.compile_data_model(self.fixture.root)
        by_id = self._field_sem_by_id(docs)
        self.assertFalse(by_id["API_REQ.A.UPDATE.ID"]["nullable"])  # identifier
        self.assertFalse(by_id["API_REQ.A.UPDATE.NAME"]["nullable"])  # command layer
        self.assertFalse(by_id["API_REQ.A.UPDATE.AMOUNT"]["nullable"])  # command layer

    def test_monetary_and_datetime_heuristics(self) -> None:
        # PR3 item 11 C: name-based heuristics pre-fill precision/currency for
        # monetary fields (price/amount/cost/fee) and timezone for datetime
        # fields (order_date). Heuristic - does NOT block readiness (only
        # business_meaning + type are checked). The 5 rich columns stay unset.
        self.fixture._api_requirements([
            {
                "id": "API_REQ.A.GET", "type": "query", "status": "PROPOSED",
                "source": {"page": "PAGE.A"},
                "request_need": {"identifiers": []},
                "response_need": {"fields": ["amount", "order_date", "name"]},
            }
        ])
        docs = self.module.compile_data_model(self.fixture.root)
        by_id = self._field_sem_by_id(docs)
        money = by_id["API_REQ.A.GET.AMOUNT"]
        self.assertEqual(money["precision"], 2)
        self.assertIn("currency", money)  # heuristic currency marker
        self.assertNotIn("formatter", money)  # rich column left unset (source has no info)
        # order_date contains 'date' -> timezone heuristic.
        self.assertIn("timezone", by_id["API_REQ.A.GET.ORDER_DATE"])
        # name field: no heuristic keys.
        self.assertNotIn("precision", by_id["API_REQ.A.GET.NAME"])
        self.assertNotIn("currency", by_id["API_REQ.A.GET.NAME"])
        self.assertNotIn("timezone", by_id["API_REQ.A.GET.NAME"])


class StateDataModelValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_module("vf_sdm", VALIDATOR)
        self.contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))

    def _validate(self) -> list[str]:
        index = yaml.safe_load((self.fixture.root / "outputs/frontend/index.yaml").read_text(encoding="utf-8"))
        return self.validator.validate_project(self.fixture.root, index, self.contracts).errors

    def test_missing_owner_is_rejected(self) -> None:
        self.fixture.write_state_ownership([{"state_id": "S1", "category": "server"}])
        errors = [e for e in self._validate() if "缺少 owner" in e]
        self.assertTrue(errors)

    # 棘轮例外（doc/pomaster-retrospective.md §7.1）：原
    # test_duplicated_owner_is_rejected 断言的「owner 被 N 个 state 共享必须
    # 唯一」是语义倒置——治理原则是每个 state 有唯一 owner，一个 owner 持有
    # 多个 state（如 vue-query hook 拥有 data/isLoading/error/...）是正确
    # 形态。改写为下方两个方向正确的测试。
    def test_owner_holding_multiple_states_is_accepted(self) -> None:
        self.fixture.write_state_ownership([
            {"state_id": "S1", "category": "server", "owner": "Store"},
            {"state_id": "S2", "category": "ui", "owner": "Store"},
        ])
        errors = [e for e in self._validate() if "共享" in e or "重复声明所有权" in e]
        self.assertEqual(errors, [])

    def test_same_state_id_conflicting_owners_is_rejected(self) -> None:
        self.fixture.write_state_ownership([
            {"state_id": "S1", "category": "server", "owner": "StoreA"},
            {"state_id": "S1", "category": "server", "owner": "StoreB"},
        ])
        errors = [e for e in self._validate() if "重复声明所有权" in e]
        self.assertTrue(errors)

    def test_complex_page_without_machine_is_rejected(self) -> None:
        self.fixture.write_state_ownership([{"state_id": "S1", "category": "server", "owner": "A"}])
        self.fixture._process_interface(
            pages=[{"id": "PAGE.A"}],
            states=[
                {"id": "A1", "page_id": "PAGE.A", "dimension": "request", "value": "idle"},
                {"id": "A2", "page_id": "PAGE.A", "dimension": "request", "value": "loading"},
                {"id": "A3", "page_id": "PAGE.A", "dimension": "request", "value": "ready"},
            ],
        )
        self.fixture.write_state_machine_registry([])
        errors = [e for e in self._validate() if "未声明状态机" in e]
        self.assertTrue(errors)

    def test_form_sourced_from_api_dto_is_rejected(self) -> None:
        self.fixture.write_state_ownership([{"state_id": "S1", "category": "server", "owner": "A"}])
        self.fixture.write_data_model([
            {"id": "M.DTO", "layer": "api_dto"},
            {"id": "M.FORM", "layer": "form", "source_model_id": "M.DTO"},
        ])
        errors = [e for e in self._validate() if "直接从 api_dto" in e]
        self.assertTrue(errors)

    # --- PR2: state-variable view variables[] + 10-class category acceptance ---

    def test_form_permission_async_categories_accepted_by_validator(self) -> None:
        # PR2 item 8: form/permission/async are valid state-category enum values
        # (the 3 previously-unreachable categories). The validator must accept them.
        self.fixture.write_state_ownership([
            {"state_id": "S1", "category": "form", "owner": "A"},
            {"state_id": "S2", "category": "permission", "owner": "B"},
            {"state_id": "S3", "category": "async", "owner": "C"},
        ])
        errors = [e for e in self._validate() if "枚举值无效" in e and "category" in e]
        self.assertEqual([], errors)

    def test_variables_classification_accepted_by_validator(self) -> None:
        # PR2 item 4 B: state-ownership-matrix may carry a variables[] view with
        # classification Server/UI/Preference/Async. The validator must accept it.
        self.fixture.write_state_ownership([{"state_id": "S1", "category": "server", "owner": "A"}])
        doc = yaml.safe_load((self.fixture.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml").read_text(encoding="utf-8"))
        doc["variables"] = [
            {"variable_id": "partList", "classification": "Server"},
            {"variable_id": "selectedId", "classification": "UI"},
            {"variable_id": "featureFlag", "classification": "Preference"},
            {"variable_id": "uploadTask", "classification": "Async"},
        ]
        _write_yaml(self.fixture.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml", doc)
        errors = [e for e in self._validate() if "variables" in e and "classification" in e]
        self.assertEqual([], errors)

    def test_variables_invalid_classification_rejected(self) -> None:
        # An invalid classification value must be rejected by the enum_paths check.
        self.fixture.write_state_ownership([{"state_id": "S1", "category": "server", "owner": "A"}])
        doc = yaml.safe_load((self.fixture.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml").read_text(encoding="utf-8"))
        doc["variables"] = [{"variable_id": "bad", "classification": "Unknown"}]
        _write_yaml(self.fixture.root / "outputs/frontend/10_planned/state-ownership-matrix.yaml", doc)
        errors = [e for e in self._validate() if "枚举值无效" in e and "variables[].classification" in e]
        self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
