"""P3-1 (PM-CONTENT-03): one content gate registry drives code-check, authorize and re-judgement."""

from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
sys.dont_write_bytecode = True
for _path in (PACKAGE_ROOT / "scripts", FRONTEND_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import content_rejudge  # noqa: E402
import frontend_gate_registry as registry_module  # noqa: E402
import validate_frontend_delivery as vfd  # noqa: E402
from content_rejudge import GateContext, GateRegistry, GateSpec, glob_match, run, select, to_rejudge  # noqa: E402
from frontend_gate_registry import FRONTEND_GATES, is_planned_path  # noqa: E402

VALIDATOR = FRONTEND_SCRIPTS / "validate_frontend_delivery.py"
P = "outputs/frontend/10_planned"


def _cross_check_names() -> set[str]:
    tree = ast.parse(VALIDATOR.read_text(encoding="utf-8"))
    return {
        node.name.removeprefix("_cross_check_")
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_cross_check_")
    }


class RegistryCoverageTests(unittest.TestCase):
    def test_registry_covers_all_cross_checks(self) -> None:
        names = _cross_check_names()
        self.assertEqual(24, len(names))  # P3-7 added receipt_digests
        registered = {gate_id.removeprefix("fe.cc.") for gate_id in FRONTEND_GATES.ids("fe.cc.")}
        self.assertEqual(names, registered)

    def test_validate_project_calls_no_cross_check_directly(self) -> None:
        tree = ast.parse(VALIDATOR.read_text(encoding="utf-8"))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "validate_project")
        direct = sorted({
            node.func.id for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.startswith("_cross_check_")
        })
        self.assertEqual([], direct, "validate_project must run the registry, not a hand-kept call list")

    def test_opt_in_visibility_derived_from_registry(self) -> None:
        derived = registry_module.opt_in_visibility()
        self.assertEqual([layer for layer, _probe in derived], [layer for layer, _probe in vfd._OPT_IN_VISIBILITY])
        self.assertEqual([probe for _layer, probe in derived], [probe for _layer, probe in vfd._OPT_IN_VISIBILITY])
        expected_layers = set().union(*map(set, vfd.PHASE_EXPECTED_OPT_IN_LAYERS.values()))
        self.assertEqual(expected_layers, {layer for layer, _probe in derived})

    def test_opt_in_probes_follow_artifact_presence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probes = dict(registry_module.opt_in_visibility())
            self.assertFalse(probes["page_spec"](root, {}))
            (root / P).mkdir(parents=True)
            (root / P / "page-readiness-registry.yaml").write_text("{}", encoding="utf-8")
            self.assertTrue(probes["page_spec"](root, {}))
            self.assertTrue(probes["style_governance"](root, {"x": {"document_type": "style-ownership-registry"}}))
            self.assertFalse(probes["style_governance"](root, {"x": {"document_type": "other"}}))

    def test_measurement_gates_are_not_authorize_gates(self) -> None:
        authorize = {gate.id for gate in FRONTEND_GATES.for_phase("authorize")}
        for name in ("performance", "observability", "security", "i18n", "a11y", "receipt_digests"):
            self.assertNotIn(f"fe.cc.{name}", authorize)
        for gate_id in FRONTEND_GATES.ids("fe.cc."):
            self.assertIn("code-check", FRONTEND_GATES.by_id(gate_id).phases)


SELECT_TABLE = [
    (f"{P}/screen-blueprints/PAGE-ORDER.yaml",
     {"fe.cc.component_usage", "fe.cc.component_demand", "fe.lc.high_risk_poc", "fe.cc.page_composition"}),
    (f"{P}/component-registry.yaml", {"fe.cc.component_vendor_path", "fe.rgp.new_entity", "fe.rgp.conflict"}),
    (f"{P}/component-selection-register.yaml", {"fe.lc.high_risk_poc"}),
    (f"{P}/entity-registry/apis.yaml", {"fe.rgp.new_entity", "fe.rgp.conflict"}),
    (f"{P}/field-semantic-registry.yaml", {"fe.cc.registry_reference_integrity"}),
    (f"{P}/data-model-registry.yaml",
     {"fe.cc.registry_reference_integrity", "fe.cc.state_data_model_governance"}),
    (f"{P}/api-requirement-registry.yaml",
     {"fe.cc.registry_reference_integrity", "fe.cc.api_http_client_governance", "fe.cc.api_migration_path"}),
    (f"{P}/http-client-policy.yaml", {"fe.cc.api_http_client_governance"}),
    (f"{P}/state-machine-registry.yaml", {"fe.cc.state_data_model_governance"}),
    (f"{P}/02_process-task-interface.yaml", {"fe.cc.state_data_model_governance", "fe.cc.page_composition"}),
    (f"{P}/navigation-transition-registry.yaml", {"fe.cc.page_composition"}),
    ("src/styles/global.scss", {"fe.cc.style_governance", "fe.scan.prototype_style_leakage"}),
    (f"{P}/design-decisions.yaml", {"fe.cc.design_decisions", "fe.lc.design_decision_conflict"}),
    (f"{P}/style-ownership-registry.yaml",
     {"fe.cc.style_governance", "fe.lc.design_baseline", "fe.cc.prototype_extraction"}),
    (f"{P}/stack-baseline.yaml", {"fe.rgp.arch_compliance"}),
    ("package.json", {"fe.rgp.arch_compliance", "fe.cc.performance"}),
    (f"{P}/existing-truth/TASK-1.yaml", {"fe.rgp.existing_truth"}),
    (f"{P}/predevelopment-consistency-report.yaml", {"fe.cc.readiness_dimensions"}),
    (f"{P}/migration-ledger.yaml", {"fe.cc.migration_completion"}),
    (f"{P}/interaction-contract-registry.yaml", {"fe.cc.interaction_contracts"}),
    (f"{P}/page-readiness-registry.yaml", {"fe.cc.page_spec"}),
    ("outputs/frontend/20_verified/a11y-scan-results.yaml", {"fe.cc.a11y"}),
    (f"{P}/frontend-gap-checklist.yaml", {"fe.cc.gap_checklist"}),
    (f"{P}/mock-contract.yaml", {"fe.cc.external_truth"}),
    ("src/pages/order/OrderPage.tsx",
     {"fe.cc.ai_coding_violations", "fe.rgp.arch_compliance", "fe.cc.migration_completion"}),
]


class SelectTests(unittest.TestCase):
    def test_select_maps_paths_to_gates(self) -> None:
        for path, expected in SELECT_TABLE:
            with self.subTest(path=path):
                picked = {gate_id for gate_id, _triggers in select(FRONTEND_GATES, [path])}
                self.assertTrue(expected <= picked, f"{path}: missing {sorted(expected - picked)}")
                for gate_id, triggers in select(FRONTEND_GATES, [path]):
                    self.assertEqual([path], triggers)

    def test_source_change_does_not_select_document_gates(self) -> None:
        picked = {gate_id for gate_id, _ in select(FRONTEND_GATES, ["src/pages/order/OrderPage.tsx"])}
        self.assertNotIn("fe.cc.registry_reference_integrity", picked)
        self.assertNotIn("fe.cc.readiness_dimensions", picked)

    def test_unknown_planned_document_selects_the_whole_authorize_set(self) -> None:
        path = f"{P}/brand-new-governance-thing.yaml"
        broad_only = {gate_id for gate_id, _ in select(FRONTEND_GATES, [path])}
        self.assertTrue(all(FRONTEND_GATES.by_id(gate_id).broad for gate_id in broad_only))
        picked = {gate_id for gate_id, _ in select(FRONTEND_GATES, [path], conservative=is_planned_path)}
        self.assertEqual({gate.id for gate in FRONTEND_GATES.for_phase("authorize")}, picked)

    def test_affected_ids_resolve_through_the_resolver(self) -> None:
        resolver = {"PAGE-ORDER": [f"{P}/screen-blueprints/PAGE-ORDER.yaml"]}.get
        picked = dict(select(FRONTEND_GATES, [], ["PAGE-ORDER", "UNKNOWN-ID"],
                             resolver=lambda value: resolver(value) or []))
        self.assertEqual(["id:PAGE-ORDER"], picked["fe.cc.component_usage"])

    def test_selection_is_cheapest_first(self) -> None:
        selection = select(FRONTEND_GATES, ["src/a.tsx", f"{P}/component-registry.yaml"])
        costs = [FRONTEND_GATES.by_id(gate_id).cost for gate_id, _ in selection]
        self.assertEqual(sorted(costs), costs)


def _gate(gate_id: str, kind: str, output, triggers=("**",)) -> GateSpec:
    def runner(ctx):
        if isinstance(output, Exception):
            raise output
        return output
    return GateSpec(gate_id, "frontend", ("maintain",), triggers, 1, kind, runner)


class EngineTests(unittest.TestCase):
    def test_glob_semantics(self) -> None:
        self.assertTrue(glob_match("src/a.css", "**/*.css"))
        self.assertTrue(glob_match("a.css", "**/*.css"))
        self.assertTrue(glob_match("outputs/x/y/z.yaml", "outputs/**"))
        self.assertFalse(glob_match("outputs/frontend/10_planned/a/b.yaml", "outputs/frontend/10_planned/*.yaml"))
        self.assertTrue(glob_match("outputs\\frontend\\10_planned\\a.yaml", "outputs/frontend/10_planned/*.yaml"))

    def test_scanner_findings_outside_the_delta_are_inherited(self) -> None:
        registry = GateRegistry([_gate("t.scan", "scan", [
            "css-violation: src/changed.css:3 important - !important",
            "css-violation: src/old.css:9 important - !important",
        ])])
        ctx = GateContext(root=Path("."), changed_paths=frozenset({"src/changed.css"}))
        result = run(registry, [("t.scan", ["src/changed.css"])], ctx)
        self.assertEqual("DENY", result["verdict"])
        row = result["gates_run"][0]
        self.assertEqual((1, 1), (row["blocking"], row["inherited"]))
        self.assertEqual("src/changed.css", result["violations"][0]["file"])
        self.assertEqual(3, result["violations"][0]["line"])

        clean = run(registry, [("t.scan", ["src/other.css"])],
                    GateContext(root=Path("."), changed_paths=frozenset({"src/other.css"})))
        self.assertEqual("PASS", clean["verdict"])
        self.assertEqual(2, clean["gates_run"][0]["inherited"])

    def test_unattributable_scanner_finding_blocks(self) -> None:
        registry = GateRegistry([_gate("t.scan", "scan", ["style-entry: 全局样式入口缺失"])])
        result = run(registry, [("t.scan", ["src/a.css"])],
                     GateContext(root=Path("."), changed_paths=frozenset({"src/a.css"})))
        self.assertEqual("DENY", result["verdict"])

    def test_document_findings_always_block_and_crash_is_undecidable(self) -> None:
        registry = GateRegistry([
            _gate("t.doc", "doc", ["registry: dangling ref"]),
            _gate("t.boom", "doc", RuntimeError("broken gate")),
        ])
        result = run(registry, [("t.boom", ["x"]), ("t.doc", ["x"])], GateContext(root=Path(".")))
        self.assertEqual("DENY", result["verdict"])
        rows = {row["gate"]: row for row in result["gates_run"]}
        self.assertEqual("UNDECIDABLE", rows["t.boom"]["result"])
        self.assertEqual("DENY", rows["t.doc"]["result"])
        only_crash = run(registry, [("t.boom", ["x"])], GateContext(root=Path(".")))
        self.assertEqual("UNDECIDABLE", only_crash["verdict"])

    def test_removed_opt_in_layer_without_retirement_denies(self) -> None:
        registry = GateRegistry([_gate("t.doc", "doc", [])])
        denied = run(registry, [("t.doc", ["x"])], GateContext(root=Path(".")),
                     removed_opt_in_layers=["page_spec"])
        self.assertEqual("DENY", denied["verdict"])
        retired = run(registry, [("t.doc", ["x"])], GateContext(root=Path(".")),
                      removed_opt_in_layers=["page_spec"], retired_opt_in_layers=["page_spec"])
        self.assertEqual("PASS", retired["verdict"])

    def test_to_rejudge_has_the_advance_shape(self) -> None:
        registry = GateRegistry([_gate("t.doc", "doc", [])])
        result = run(registry, [("t.doc", ["a.yaml"])], GateContext(root=Path(".")))
        rejudge = to_rejudge(result, ["a.yaml"])
        self.assertEqual("PASS", rejudge["verdict"])
        self.assertEqual(content_rejudge.RULES_VERSION, rejudge["selection"]["rules_version"])
        self.assertEqual(64, len(rejudge["gates_run"][0]["findings_sha256"]))

    def test_registry_rejects_duplicates_and_bad_rows(self) -> None:
        with self.assertRaises(ValueError):
            GateRegistry([_gate("t.a", "doc", []), _gate("t.a", "doc", [])])
        with self.assertRaises(ValueError):
            GateRegistry([_gate("t.a", "other", [])])

    def test_run_gate_set_reports_crash_fail_closed_when_asked(self) -> None:
        registry = GateRegistry([_gate("t.boom", "doc", RuntimeError("broken"))])
        with self.assertRaises(RuntimeError):
            content_rejudge.run_gate_set(registry, GateContext(root=Path(".")), phase="maintain")
        errors = content_rejudge.run_gate_set(
            registry, GateContext(root=Path(".")), phase="maintain", prefix=True, on_error="report",
        )
        self.assertEqual(1, len(errors))
        self.assertTrue(errors[0].startswith("[t.boom] "))


if __name__ == "__main__":
    unittest.main()
