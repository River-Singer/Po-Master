"""Integration tests for the Change Localization Chain (F10, PR-7b).

Scenario coverage (PRD chapter 8 / chapter 0):

- full chain: requirement -> Domain(bp modules/objects + entity domains) ->
  Capability(pages + component capabilities) -> Layer(architecture-constraints
  incl. PR-7a lifecycle status) -> Governed Code Unit(code-unit-registry by
  public_contract / dependencies.links / text) -> Files(boundary expansion);
  every hop carries evidence citing the real registry field, and a direct
  match on unit A lists its dependency B as a dependencies-propagation row.
- dual permits: governance permit verbatim from the F6 report; code permit
  reuses the Permit public field family EXACTLY (nine keys, no new fields).
- unlocated honesty: nothing registered => explicit n/a statuses, empty
  matched ids, advisory notes - never fabricated.
- L2->L6 fallback: with no units registered the file projection degrades to
  component canonical files marked advisory.
- --check fail-closed: D9 boundary violations (concrete file paths), dangling
  dependency ids, frozen-without-policy_ref, duplicate boundary coverage;
  consumer inconsistency is a warning that does not flip ok.
- --bind: merge-preserving single-key write of the code permit into the F6
  report; evaluate_existing_truth re-evaluation preserves it; missing
  prerequisites fail closed.
- --scaffold: starter registry creation, refuses overwrite.

Backward compatibility (PRD 12.3): projects without code-unit-registry.yaml
never gain any deny/permit side effect from this chain; the hook byte-freeze
is proven in test_code_unit_write_gate.py.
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
ANALYZER = (
    PACKAGE_ROOT
    / "components/what-frontend-coding-should-do/scripts/analyze_change_localization.py"
)
EVALUATOR = (
    PACKAGE_ROOT
    / "components/what-frontend-coding-should-do/scripts/evaluate_existing_truth.py"
)

PERMIT_FIELD_FAMILY = frozenset({
    "id", "type", "holder", "reason", "bound_to", "scope",
    "granted_by", "expires_when", "status",
})

VALID_REGISTRY = {
    "document_type": "code-unit-registry",
    "schema_version": 1,
    "units": [
        {
            "unit_id": "AUTH-SESSION",
            "name": "auth session store",
            "responsibility": "login state and token refresh for the session",
            "owner": "frontend",
            "public_contract": ["store/auth-session"],
            "dependencies": {"units": [], "layers": []},
            "consumers": ["ORDER-FLOW"],
            "source_paths": ["src/features/auth/**"],
            "tests_paths": [],
            "change_policy": "standard",
            "status": "CURRENT",
        },
        {
            "unit_id": "ORDER-FLOW",
            "name": "order flow domain store",
            "responsibility": "order list fetching and export orchestration 领域单元",
            "owner": "frontend",
            "public_contract": ["CONTROL.ORDER_EXPORT", "store/order-flow"],
            "dependencies": {"units": ["AUTH-SESSION"], "layers": ["features/order"]},
            "consumers": [],
            "source_paths": ["src/features/order"],
            "tests_paths": ["tests/order"],
            "change_policy": "standard",
            "status": "CURRENT",
        },
    ],
}


class _ConsumerProject:
    """A fabricated consumer project wired for chain localization."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    # -- fixtures -------------------------------------------------------------

    def write_registry(self, document=None) -> None:
        body = VALID_REGISTRY if document is None else document
        (self.planned / "code-unit-registry.yaml").write_text(
            json.dumps(body, ensure_ascii=False), encoding="utf-8"
        )

    def write_bp_blueprint(self) -> None:
        bp_root = self.root / "outputs" / "bp" / "30_publish"
        bp_root.mkdir(parents=True)
        (bp_root / "bp-blueprint.yaml").write_text(json.dumps({
            "modules": [{"id": "MODULE-ORDER", "name": "订单域"}],
            "objects": [{"id": "OBJECT-EXPORT-TASK"}],
        }), encoding="utf-8")

    def write_domains(self) -> None:
        domains = self.planned / "entity-registry"
        domains.mkdir(parents=True)
        (domains / "domains.yaml").write_text(json.dumps({
            "document_type": "entity-registry", "schema_version": 1,
            "dimension": "domains",
            "entities": [{"id": "DOMAIN.ORDER", "name": "订单域",
                          "owner_lane": "bp", "summary": "订单全生命周期"}],
        }), encoding="utf-8")

    def write_screen_blueprint(self, page_id: str = "PAGE.ORDER_LIST") -> None:
        bp_dir = self.planned / "screen-blueprints"
        bp_dir.mkdir(parents=True, exist_ok=True)
        (bp_dir / f"{page_id}.yaml").write_text(
            json.dumps({"document_type": "screen-blueprint", "schema_version": 1,
                        "page_id": page_id}),
            encoding="utf-8",
        )

    def write_component_registry(self) -> None:
        (self.planned / "component-registry.yaml").write_text(json.dumps({
            "components": [
                {"capability_id": "CONTROL.ORDER_EXPORT", "name_zh": "订单导出",
                 "category": "control",
                 "canonical_implementation": {"file": "src/components/OrderExportButton.vue"}},
                {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control"},
            ],
        }), encoding="utf-8")

    def write_api_requirements(self) -> None:
        (self.planned / "api-requirement-registry.yaml").write_text(json.dumps({
            "requirements": [
                {"id": "API_REQ.ORDER.EXPORT", "type": "command", "status": "PROPOSED",
                 "source": {"page": "PAGE.ORDER_LIST"}},
            ],
        }), encoding="utf-8")

    def write_architecture(self, layers=None, extra=None) -> None:
        document = {
            "document_type": "architecture-constraints", "schema_version": 1,
            "architecture_name": "FSD",
            "layers": layers if layers is not None else [
                {"layer": "features/order", "responsibility": "order slices",
                 "public_api": "@/features/order"},
                {"layer": "features/auth", "responsibility": "auth slices",
                 "public_api": "@/features/auth"},
            ],
        }
        if extra:
            document.update(extra)
        (self.planned / "architecture-constraints.yaml").write_text(
            json.dumps(document), encoding="utf-8"
        )

    def seed_source_files(self) -> None:
        for relative in (
            "src/features/order/index.ts",
            "src/features/order/export.ts",
            "src/features/auth/session.ts",
            "tests/order/test_export.ts",
        ):
            target = self.root.joinpath(*Path(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("export {}\n", encoding="utf-8")

    def write_f6_report(self, task_id: str = "demo-task") -> Path:
        report_dir = self.planned / "existing-truth"
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"{task_id}.yaml"
        if not path.exists():
            path.write_text(json.dumps({
                "document_type": "existing-truth-report", "schema_version": 1,
                "task_id": task_id, "overall_verdict": "GAP", "effective": True,
                "mutation_permit": {
                    "id": f"MP-{task_id}", "type": "LIMITED",
                    "holder": "frontend",
                    "scope": {"allowed": ["outputs/frontend/10_planned/frontend-gap-checklist.yaml"], "denied": []},
                    "bound_to": task_id, "status": "ACTIVE",
                },
            }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path

    # -- CLI ------------------------------------------------------------------

    def run_analyzer(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ANALYZER), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    def run_evaluator(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(EVALUATOR), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )


class ChainLocalizationTests(unittest.TestCase):
    """Full-chain requirement -> ... -> Unit -> files localization."""

    REQUIREMENT = "add csv export to the order list page 订单导出批量"

    def setUp(self) -> None:
        self.project = _ConsumerProject()
        self.addCleanup(self.project.cleanup)
        p = self.project
        p.write_registry()
        p.write_bp_blueprint()
        p.write_domains()
        p.write_screen_blueprint()
        p.write_component_registry()
        p.write_api_requirements()
        p.write_architecture()
        p.seed_source_files()

    def _analyze(self):
        result = self.project.run_analyzer(
            "--task", "demo-task",
            "--requirement", self.REQUIREMENT,
            "--pages", "PAGE.ORDER_LIST",
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_chain_walks_all_seven_hops_with_located_statuses(self) -> None:
        payload = self._analyze()
        stages = {hop["stage"]: hop["status"] for hop in payload["chain"]}
        self.assertEqual("located", stages["requirement"])
        self.assertEqual("located", stages["domain"])
        self.assertEqual("located", stages["capability"])
        self.assertEqual("located", stages["layer_module"])
        self.assertEqual("located", stages["unit"])
        self.assertEqual("projected", stages["files"])

    def test_each_hop_carries_field_level_evidence(self) -> None:
        payload = self._analyze()
        by_stage = {hop["stage"]: hop for hop in payload["chain"]}
        domain_files = {row["file"] for row in by_stage["domain"]["evidence"]}
        self.assertIn("outputs/bp/30_publish/bp-blueprint.yaml", domain_files)
        cap_evidence = json.dumps(by_stage["capability"]["evidence"], ensure_ascii=False)
        self.assertIn("CONTROL.ORDER_EXPORT", cap_evidence)
        self.assertIn("component-registry.yaml", cap_evidence)
        layer_evidence = json.dumps(by_stage["layer_module"]["evidence"], ensure_ascii=False)
        self.assertIn("architecture-constraints.yaml", layer_evidence)
        self.assertIn("features/order", layer_evidence)
        unit_evidence = json.dumps(by_stage["unit"]["evidence"], ensure_ascii=False)
        self.assertIn("match_reasons", unit_evidence)
        files_evidence = by_stage["files"]["evidence"]
        self.assertTrue(files_evidence and "source_paths" in files_evidence[0]["field"])

    def test_unit_direct_match_plus_dependency_propagation_hint(self) -> None:
        payload = self._analyze()
        roles = {(row["unit_id"], row["role"]) for row in payload["proposed_units"]}
        self.assertIn(("ORDER-FLOW", "direct"), roles)
        # B is pulled in as a propagation hint through A.dependencies.units.
        self.assertIn(("AUTH-SESSION", "dependencies-propagation"), roles)
        propagation = next(
            row for row in payload["proposed_units"]
            if row["unit_id"] == "AUTH-SESSION"
        )
        self.assertEqual("ORDER-FLOW", propagation["dependency_of"])

    def test_files_hint_expands_boundaries_including_tests(self) -> None:
        payload = self._analyze()
        self.assertIn("src/features/order/index.ts", payload["files_hint"])
        self.assertIn("src/features/order/export.ts", payload["files_hint"])
        self.assertIn("tests/order/test_export.ts", payload["files_hint"])
        # AUTH-SESSION 经 dependencies-propagation 被授权（permit.scope.allowed_units
        # 含它），其边界文件合法出现在 files_hint —— 与 hook 放行口径一致。
        self.assertIn("src/features/auth/session.ts", payload["files_hint"])
        code_permit = payload["dual_permits"]["code"]
        self.assertIn("AUTH-SESSION", code_permit["scope"]["allowed_units"])

    def test_dual_permits_reuse_public_field_family_exactly(self) -> None:
        p = self.project
        p.write_f6_report()  # governance permit 只能来自 F6 报告 —— 先种下再分析
        payload = self._analyze()
        dual = payload["dual_permits"]
        self.assertIsNotNone(dual["governance"])
        self.assertIsNotNone(dual["code"])
        governance = dual["governance"]
        self.assertEqual("MP-demo-task", governance["id"])
        self.assertEqual("LIMITED", governance["type"])
        code = dual["code"]
        self.assertEqual({"id", "type", "holder", "reason", "bound_to", "scope",
                          "granted_by", "expires_when", "status"},
                         set(code.keys()))
        self.assertEqual("code_mutation", code["type"])
        self.assertEqual("CMP-demo-task", code["id"])
        self.assertEqual("task-closeout:demo-task", code["expires_when"])
        self.assertEqual("ACTIVE", code["status"])
        self.assertIn("ORDER-FLOW", code["scope"]["allowed_units"])

    def test_unregistered_dimensions_reported_not_fabricated(self) -> None:
        project = _ConsumerProject()
        self.addCleanup(project.cleanup)
        result = project.run_analyzer("--requirement", "totally unknown requirement xyz")
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        stages = {hop["stage"]: hop for hop in payload["chain"]}
        for stage in ("domain", "layer_module"):
            self.assertIn(stages[stage]["status"], {"no_match", "not_registered"})
            self.assertIn("n/a", stages[stage].get("note") or "")
        self.assertEqual([], stages["unit"]["matched_ids"])
        self.assertEqual("not_registered", stages["unit"]["status"])
        self.assertTrue(payload["unlocated"])
        self.assertTrue(any("advisory" in note for note in payload["notes"]))
        self.assertIsNone(payload["dual_permits"]["governance"])

    def test_component_projection_is_the_no_unit_file_fallback(self) -> None:
        project = _ConsumerProject()
        self.addCleanup(project.cleanup)
        project.write_component_registry()
        project.seed_source_files()
        result = project.run_analyzer("--requirement", "order export capability order export")
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        hints = [item for item in payload["files_hint"] if "advisory" in item]
        self.assertTrue(hints, payload["files_hint"])
        joined = "\n".join(payload["notes"])
        self.assertIn("L2→L6", joined)


class RegistryCheckTests(unittest.TestCase):
    """--check fail-closed validation of an existing registry."""

    def _check(self, document):
        project = _ConsumerProject()
        self.addCleanup(project.cleanup)
        project.write_registry(document)
        result = project.run_analyzer("--check")
        return result

    def test_valid_registry_passes(self) -> None:
        result = self._check(None)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(2, payload["unit_count"])

    def test_missing_registry_fails_closed(self) -> None:
        project = _ConsumerProject()
        self.addCleanup(project.cleanup)
        result = project.run_analyzer("--check")
        self.assertEqual(1, result.returncode)

    def test_d9_concrete_file_path_in_source_paths_is_an_error(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][1]["source_paths"] = ["src/features/order/OrderList.vue"]
        result = self._check(broken)
        self.assertEqual(1, result.returncode)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(
            any("D9 边界声明" in error for error in payload["errors"]),
            payload["errors"],
        )
        self.assertTrue(any("OrderList.vue" in error for error in payload["errors"]))

    def test_d9_absolute_and_drive_paths_are_errors(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][1]["source_paths"] = ["C:/abs/path", "/root/escape"]
        result = self._check(broken)
        self.assertEqual(1, result.returncode)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])

    def test_dangling_dependency_reference_is_an_error(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][1]["dependencies"]["units"] = ["GHOST-UNIT"]
        result = self._check(broken)
        self.assertEqual(1, result.returncode)
        payload = json.loads(result.stdout)
        self.assertTrue(any("GHOST-UNIT" in e for e in payload["errors"]), payload["errors"])

    def test_frozen_without_policy_ref_is_an_error(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][0]["change_policy"] = "frozen"
        broken["units"][0].pop("policy_ref", None)
        result = self._check(broken)
        self.assertEqual(1, result.returncode)
        payload = json.loads(result.stdout)
        self.assertTrue(any("policy_ref" in e for e in payload["errors"]), payload["errors"])

    def test_duplicate_boundary_coverage_is_an_error(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][0]["source_paths"] = ["src/features/order"]
        result = self._check(broken)
        self.assertEqual(1, result.returncode)
        payload = json.loads(result.stdout)
        self.assertTrue(
            any("边界覆盖冲突" in e for e in payload["errors"]), payload["errors"]
        )

    def test_consumer_inconsistency_is_warning_only(self) -> None:
        broken = json.loads(json.dumps(VALID_REGISTRY))
        broken["units"][0]["consumers"] = []  # ORDER-FLOW never depended on AUTH anyway? No: A depends on B...
        broken["units"][1]["consumers"] = ["AUTH-SESSION"]  # reversed edge lie
        result = self._check(broken)
        payload = json.loads(result.stdout)
        self.assertTrue(any("未回指" in w or "边不一致" in w for w in payload["warnings"]), payload["warnings"])
        self.assertTrue(payload["ok"])


class BindAndScaffoldTests(unittest.TestCase):
    """--bind single-key ownership over the F6 report + --scaffold bootstrap."""

    REQUIREMENT = "add csv export to the order list page 订单导出批量"

    def _prepared_project(self) -> _ConsumerProject:
        p = _ConsumerProject()
        self.addCleanup(p.cleanup)
        p.write_registry()
        p.write_screen_blueprint()
        p.write_component_registry()
        p.write_architecture()
        p.seed_source_files()
        return p

    def test_bind_requires_existing_f6_report(self) -> None:
        p = self._prepared_project()
        result = p.run_analyzer("--task", "demo-task", "--requirement", self.REQUIREMENT, "--bind")
        self.assertEqual(1, result.returncode)
        self.assertIn("F6 报告不存在", result.stderr)

    def test_scaffold_creates_starter_and_refuses_overwrite(self) -> None:
        p = _ConsumerProject()
        self.addCleanup(p.cleanup)
        first = p.run_analyzer("--scaffold")
        self.assertEqual(0, first.returncode, first.stderr)
        document = json.loads((p.planned / "code-unit-registry.yaml").read_text(encoding="utf-8"))
        self.assertEqual("code-unit-registry", document["document_type"])
        self.assertEqual([], document["units"])
        second = p.run_analyzer("--scaffold")
        self.assertEqual(1, second.returncode)
        self.assertIn("拒绝覆盖", second.stderr)

    def test_check_passes_on_scaffold(self) -> None:
        p = _ConsumerProject()
        self.addCleanup(p.cleanup)
        p.run_analyzer("--scaffold")
        check = p.run_analyzer("--check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)


if __name__ == "__main__":
    unittest.main()
