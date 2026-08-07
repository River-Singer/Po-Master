"""Integration tests for compile_frontend_interaction_contracts.py.

Covers the gesture->action->API governance layer (UX gap B):

- Opt-in via file presence: the gate is silent when the registry is absent.
- When adopted, every Screen Blueprint action must have a declared interaction.
- trigger.type is a closed enum; keyboard-exclusive gestures need a keyboard
  equivalent (protocol 23).
- action_id and api_requirement_ids must resolve.
- --scaffold derives one entry per action and never overwrites human work.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
INTERACTION_SCRIPT = SCRIPTS / "compile_frontend_interaction_contracts.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _InteractionFixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.planned = tmp / "outputs/frontend/10_planned"
        self.planned.mkdir(parents=True, exist_ok=True)
        _write(tmp / "outputs/frontend/00_input/blueprint-baseline.yaml", {
            "schema_version": 1, "document_type": "blueprint-baseline",
            "blueprint": {"sha256": BASELINE_SHA},
        })
        self.write_screen_blueprint("PAGE.X", ["ACTION.EDIT", "ACTION.EXPORT"])

    def write_screen_blueprint(self, page_id: str, actions: list[str]) -> None:
        safe = page_id.replace("/", "-").replace(":", "-")
        _write(self.planned / "screen-blueprints" / f"{safe}.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": page_id, "status": "APPROVED", "template": {"id": "PAGE.LIST"},
                "regions": [{"id": "REGION.CONTENT", "slots": {}}],
                "states": ["ready"],
                "actions": [{"action": a} for a in actions],
                "api_requirements": [],
            },
        })

    def write_action_placement(self, actions: list[str]) -> None:
        _write(self.planned / "action-placement-registry.yaml", {
            "schema_version": 1, "document_type": "action-placement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "actions": [{"id": a, "default_slot": "PAGE_SLOT.ACTIONS"} for a in actions],
        })

    def write_api_requirements(self, ids: list[str]) -> None:
        _write(self.planned / "api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": i, "type": "query", "status": "ACCEPTED",
                              "source": {"page": "PAGE.X"}, "trigger": {"type": "explicit-user-action"}} for i in ids],
        })

    def write_registry(self, interactions: list[dict]) -> dict:
        document = {
            "schema_version": 1, "document_type": "interaction-contract-registry",
            "blueprint_sha256": BASELINE_SHA, "interactions": interactions,
        }
        _write(self.planned / "interaction-contract-registry.yaml", document)
        return document

    @staticmethod
    def interaction(interaction_id: str, page_id: str, action_id: str,
                    trigger_type: str = "click", status: str = "APPROVED",
                    api_ids: list[str] | None = None, **extra) -> dict:
        entry = {
            "id": interaction_id, "status": status,
            "scope": {"page_id": page_id},
            "trigger": {"type": trigger_type, "target": "row"},
            "action_id": action_id,
            "api_requirement_ids": api_ids or [],
            "side_effect_ids": [],
        }
        entry.update(extra)
        return entry


class InteractionContractGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.module = _load_module("compile_frontend_interaction_contracts", INTERACTION_SCRIPT)
        self.fixture = _InteractionFixture(Path(self.tmp.name))

    def check(self) -> dict:
        return self.module.check_interaction_contracts(self.fixture.root)

    # --- opt-in via presence ----------------------------------------------

    def test_absent_registry_leaves_gate_silent(self) -> None:
        report = self.check()
        self.assertFalse(report["applicable"])
        self.assertEqual([], report["errors"])

    def test_present_registry_activates_gate(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT"),
        ])
        report = self.check()
        self.assertTrue(report["applicable"])
        # ACTION.EXPORT not covered -> blocks
        self.assertTrue(any("ACTION.EXPORT" in e for e in report["errors"]))

    # --- coverage: every action must have a trigger -----------------------

    def test_complete_coverage_passes(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", trigger_type="double-click"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT", trigger_type="click"),
        ])
        report = self.check()
        self.assertEqual([], report["errors"])

    def test_uncovered_action_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT"),
        ])
        report = self.check()
        self.assertTrue(any("ACTION.EXPORT 缺少交互触发声明" in e for e in report["errors"]))

    # --- trigger.type enum ------------------------------------------------

    def test_invalid_trigger_type_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", trigger_type="tap"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT", trigger_type="click"),
        ])
        report = self.check()
        self.assertTrue(any("trigger.type=tap" in e and "词汇表" in e for e in report["errors"]))

    def test_todo_trigger_type_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT",
                                     trigger_type="TODO: pick one"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertTrue(any("trigger.type 未声明" in e for e in report["errors"]))

    # --- keyboard parity (protocol 23) ------------------------------------

    def test_drag_without_keyboard_equivalent_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", trigger_type="drag"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertTrue(any("排斥键盘用户" in e and "keyboard_equivalent" in e for e in report["errors"]))

    def test_drag_with_keyboard_equivalent_passes(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", trigger_type="drag",
                                     trigger={"type": "drag", "target": "row",
                                               "keyboard_equivalent": "Ctrl+X / Ctrl+V on focused row"}),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertEqual([], report["errors"])

    # --- status / resolution ----------------------------------------------

    def test_unassessed_status_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", status="UNASSESSED"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertTrue(any("status=UNASSESSED" in e for e in report["errors"]))

    def test_approved_with_unresolved_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT",
                                     unresolved=["open-question"]),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertTrue(any("仍有 unresolved" in e for e in report["errors"]))

    # --- reference resolution ---------------------------------------------

    def test_unresolvable_action_id_blocks(self) -> None:
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.NONEXISTENT"),
        ])
        report = self.check()
        self.assertTrue(any("ACTION.NONEXISTENT" in e and "未声明" in e for e in report["errors"]))

    def test_unresolvable_api_requirement_id_blocks(self) -> None:
        self.fixture.write_api_requirements(["API_REQ.REAL"])
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT",
                                     api_ids=["API_REQ.GHOST"]),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        report = self.check()
        self.assertTrue(any("API_REQ.GHOST" in e for e in report["errors"]))

    def test_global_action_resolves_via_action_placement(self) -> None:
        self.fixture.write_action_placement(["ACTION.GLOBAL_BACK"])
        self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
            self.fixture.interaction("I.X.BACK", "PAGE.X", "ACTION.GLOBAL_BACK"),
        ])
        report = self.check()
        self.assertEqual([], report["errors"])

    # --- scaffolding -------------------------------------------------------

    def test_scaffold_derives_one_entry_per_action_with_todo_trigger(self) -> None:
        documents = self.module.scaffold_interaction_contracts(self.fixture.root)
        self.assertEqual(1, len(documents))
        interactions = documents["outputs/frontend/10_planned/interaction-contract-registry.yaml"]["interactions"]
        self.assertEqual(2, len(interactions))
        ids = {i["action_id"] for i in interactions}
        self.assertEqual({"ACTION.EDIT", "ACTION.EXPORT"}, ids)
        # Scaffold never invents the gesture - trigger is TODO, status UNASSESSED.
        self.assertTrue(all(i["status"] == "UNASSESSED" for i in interactions))
        self.assertTrue(all("TODO" in i["trigger"]["type"] for i in interactions))
        # ... and the scaffold deliberately fails its own gate.
        _write(self.fixture.planned / "interaction-contract-registry.yaml",
               documents["outputs/frontend/10_planned/interaction-contract-registry.yaml"])
        report = self.check()
        self.assertTrue(report["errors"])

    def test_scaffold_never_overwrites_human_registry(self) -> None:
        completed = self.fixture.write_registry([
            self.fixture.interaction("I.X.EDIT", "PAGE.X", "ACTION.EDIT", trigger_type="double-click"),
            self.fixture.interaction("I.X.EXPORT", "PAGE.X", "ACTION.EXPORT"),
        ])
        target = self.fixture.planned / "interaction-contract-registry.yaml"
        before = target.read_bytes()
        exit_code = self.module.main([
            "--project-root", str(self.fixture.root), "--scaffold", "--confirm",
        ])
        self.assertEqual(0, exit_code)
        self.assertEqual(before, target.read_bytes())
        self.assertEqual("APPROVED", completed["interactions"][0]["status"])

    # --- PR5: structural YAML governance enrichment -----------------------

    def test_scaffold_includes_pr5_fields(self) -> None:
        documents = self.module.scaffold_interaction_contracts(self.fixture.root)
        interactions = documents["outputs/frontend/10_planned/interaction-contract-registry.yaml"]["interactions"]
        self.assertEqual(2, len(interactions))
        for inter in interactions:
            self.assertEqual("TODO", inter["trigger"]["type"])
            self.assertEqual("single", inter["interaction_mode"])
            self.assertEqual(0, inter["debounce_ms"])
            self.assertFalse(inter["abort_on_retrigger"])
            self.assertEqual(["mouse"], inter["platform_inputs"])
            self.assertIsInstance(inter["vendor_api_ref"], list)
            self.assertIsInstance(inter["feedback"], dict)

    def test_interaction_schema_supports_pr5_fields(self) -> None:
        schema = json.loads(
            (PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas/interaction-contract-registry.schema.json").read_text(encoding="utf-8")
        )
        props = schema["$defs"]["interaction"]["properties"]
        for field in ("vendor_api_ref", "interaction_mode", "feedback", "debounce_ms", "abort_on_retrigger", "platform_inputs"):
            self.assertIn(field, props, field)


class InteractionContractValidatorWiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_validator_gate_silent_when_registry_absent(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator
        _InteractionFixture(self.root)
        self.assertEqual([], validator._cross_check_interaction_contracts(self.root))

    def test_validator_gate_blocks_when_registry_present(self) -> None:
        import sys
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import validate_frontend_delivery as validator
        fixture = _InteractionFixture(self.root)
        # Empty interactions list -> every action uncovered.
        fixture.write_registry([])
        errors = validator._cross_check_interaction_contracts(self.root)
        self.assertTrue(errors)
        self.assertTrue(all(e.startswith("interaction-contract: ") for e in errors))


if __name__ == "__main__":
    unittest.main()
