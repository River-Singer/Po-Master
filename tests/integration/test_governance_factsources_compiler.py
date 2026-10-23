"""Integration tests for compile_frontend_governance_factsources.py.

Verifies the producer that closes the "必须有 artifact 但没人产 artifact" gap in
the frontend planner gate: it derives + scaffolds the eight governance factsources
(component-selection / architecture / state-ownership / vendor-adapter /
migration-ledger / api-error-mapping / mock-contract / formatter-registry) from
upstream 10_planned facts, validates them against document-contracts.json, and
writes them atomically with byte-identical reruns.

The closed-loop test proves the key behavior: once the producer has run, the
planner-gate eval no longer fails on "missing artifact" - it fails on the
unfilled human decision fields (e.g. api-error-mapping empty mappings,
state_ownership missing owner), which is the intended derive+scaffold contract.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
PRODUCER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_governance_factsources.py"
INSTALLER = PACKAGE_ROOT / "scripts/install_spec_enforcement.py"
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"

BASELINE_SHA = "a" * 64


def _load_producer():
    spec = importlib.util.spec_from_file_location("compile_frontend_governance_factsources", PRODUCER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {PRODUCER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_gate_helpers():
    """Return a namespace with _pomaster_eval_frontend_planner_gate loaded."""
    ispec = importlib.util.spec_from_file_location("pomaster_install_spec_enforcement", INSTALLER)
    module = importlib.util.module_from_spec(ispec)
    ispec.loader.exec_module(module)
    ns = {"json": json}
    exec(module.PLANNER_GATE_HELPERS, ns)  # noqa: S102 - controlled test surface
    return ns


def _with_current_p2(ns: dict, root: Path) -> dict:
    """Wrap the gate so a real, current P2 authorization exists at evaluation time."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from p2_authorization_fixtures import grant_current_p2

    evaluate = ns["_pomaster_eval_frontend_planner_gate"]

    def _evaluate(repo_root, task_dir):
        grant_current_p2(root, supplement_baseline=True)
        return evaluate(repo_root, task_dir)

    ns["_pomaster_eval_frontend_planner_gate"] = _evaluate
    return ns


def _run_cli(*args, env_root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, str(PRODUCER), "--project-root", str(env_root), *args],
        capture_output=True, text=True, env=env,
    )


class _Fixture:
    """A minimal consumer project tree with baseline + optional upstream facts."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2,
            "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha, "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_process_interface(self, states=None, owned_variables=None) -> None:
        doc = {
            "schema_version": 3, "document_type": "process-task-interface-model",
            "blueprint_sha256": BASELINE_SHA, "processes": [], "tasks": [],
            "pages": [{"id": "PAGE.BUC_DETAIL"}], "scenes": [],
            "states": states if states is not None else [
                {"id": "UISTATE-idle", "page_id": "PAGE.BUC_DETAIL", "dimension": "request", "value": "idle", "coordinate_state": "planned"},
                {"id": "UISTATE-dirty", "page_id": "PAGE.BUC_DETAIL", "dimension": "edit", "value": "dirty", "coordinate_state": "planned"},
                {"id": "UISTATE-view", "page_id": "PAGE.BUC_DETAIL", "dimension": "mode", "value": "view", "coordinate_state": "planned"},
            ],
            "transitions": [],
        }
        if owned_variables is not None:
            doc["owned_variables"] = owned_variables
        (self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml").write_text(json.dumps(doc), encoding="utf-8")

    def write_data_model(self, models) -> None:
        """Write a data-model-registry.yaml to disk (simulates a prior prepare pass
        so _derive_state_ownership can derive the variables[] view from it)."""
        (self.root / "outputs/frontend/10_planned/data-model-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "data-model-registry",
            "blueprint_sha256": BASELINE_SHA, "models": models,
        }), encoding="utf-8")

    def write_package_json(self, deps=None) -> None:
        (self.root / "package.json").write_text(json.dumps({"dependencies": deps if deps is not None else {"ag-grid-vue3": "31.0.0", "element-plus": "2.7.0", "vite": "5.0.0"}}), encoding="utf-8")

    def write_frontend_targets(self, *, web: bool = True, h5: bool = False) -> None:
        """Write a package.json that signals web and/or H5 targets via dependency markers."""
        deps: dict[str, str] = {}
        if web:
            deps["antd"] = "6.5.3"
        if h5:
            deps["vant"] = "4.9.24"
        self.write_package_json(deps)

    def write_src(self, dirs=("app", "pages", "features", "shared", "entities")) -> None:
        for name in dirs:
            (self.root / "src" / name).mkdir(parents=True, exist_ok=True)

    def write_screen_blueprint(self, page_id: str, *, business_goal=None, actors=None,
                               primary_task=None, secondary_tasks=None, actions=None,
                               regions=None, unresolved=None, api_requirements=None) -> None:
        """Write a Screen Blueprint for PR4 page-level producer tests."""
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        page: dict = {"id": page_id, "template": {"id": "PAGE.DETAIL"},
                      "regions": regions if regions is not None else [{"id": "REGION.CONTENT"}],
                      "states": ["ready"], "actions": actions or [],
                      "api_requirements": api_requirements if api_requirements is not None else []}
        if business_goal is not None:
            page["business_goal"] = business_goal
        if actors is not None:
            page["actors"] = actors
        if primary_task is not None:
            page["primary_task"] = primary_task
        if secondary_tasks is not None:
            page["secondary_tasks"] = secondary_tasks
        if unresolved is not None:
            page["unresolved"] = unresolved
        (sb_dir / f"{page_id}.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA, "page": page,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_api_requirement_registry(self, requirements) -> None:
        (self.root / "outputs/frontend/10_planned/api-requirement-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA, "requirements": requirements,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_page_readiness(self, pages) -> None:
        (self.root / "outputs/frontend/10_planned/page-readiness-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "page-readiness-registry",
            "blueprint_sha256": BASELINE_SHA, "pages": pages,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def governance_path(self, name: str) -> Path:
        return self.root / "outputs/frontend/10_planned" / name


class GovernanceFactsourcesCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_producer()

    # --- derivation -----------------------------------------------------

    def test_state_ownership_derived_from_process_interface(self) -> None:
        self.fixture.write_process_interface()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        states = docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["states"]
        by_id = {s["state_id"]: s for s in states}
        self.assertEqual(by_id["UISTATE-idle"]["category"], "server")
        self.assertEqual(by_id["UISTATE-dirty"]["category"], "editing")
        self.assertEqual(by_id["UISTATE-view"]["category"], "ui")
        # owner is left absent (gate fail-closed on missing owner until human fills it)
        self.assertFalse(any("owner" in s for s in states))
        self.assertEqual(docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["blueprint_sha256"], BASELINE_SHA)

    # --- PR2: _STATE_CATEGORY 3 unreachable categories now reachable (item 8) ---

    def test_state_category_form_permission_async_reachable(self) -> None:
        # PR2 item 8: dimension="form"/"permission"/"authz"/"async"/"task" used to
        # fall through to the "ui" default; now they map to form/permission/async.
        self.fixture.write_process_interface(states=[
            {"id": "UISTATE-form", "page_id": "PAGE.BUC_DETAIL", "dimension": "form", "value": "touched"},
            {"id": "UISTATE-perm", "page_id": "PAGE.BUC_DETAIL", "dimension": "permission", "value": "can-edit"},
            {"id": "UISTATE-authz", "page_id": "PAGE.BUC_DETAIL", "dimension": "authz", "value": "denied"},
            {"id": "UISTATE-async", "page_id": "PAGE.BUC_DETAIL", "dimension": "async", "value": "running"},
            {"id": "UISTATE-task", "page_id": "PAGE.BUC_DETAIL", "dimension": "task", "value": "queued"},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {s["state_id"]: s for s in docs[
            "outputs/frontend/10_planned/state-ownership-matrix.yaml"]["states"]}
        self.assertEqual(by_id["UISTATE-form"]["category"], "form")
        self.assertEqual(by_id["UISTATE-perm"]["category"], "permission")
        self.assertEqual(by_id["UISTATE-authz"]["category"], "permission")
        self.assertEqual(by_id["UISTATE-async"]["category"], "async")
        self.assertEqual(by_id["UISTATE-task"]["category"], "async")

    # --- PR2: state-variable view variables[] (item 4 B) -------------------

    def test_variables_derived_from_data_model_by_layer(self) -> None:
        # PR2 item 4 B: variables[] derived from data-model-registry fields,
        # classified by layer (view/form->UI; api_dto/domain/command->Server).
        # One variable per unique field_id (dedup across models), UI layers win.
        self.fixture.write_process_interface(states=[])
        self.fixture.write_data_model([
            {"id": "MODEL.X.DTO", "page_id": "PAGE.BUC_DETAIL", "layer": "api_dto",
             "fields": [{"field_id": "F.X.NAME", "source_field_id": "name"},
                        {"field_id": "F.X.FLAG", "source_field_id": "featureFlag"}]},
            {"id": "MODEL.X.VIEW", "page_id": "PAGE.BUC_DETAIL", "layer": "view",
             "fields": [{"field_id": "F.X.NAME"}]},
            {"id": "MODEL.X.FORM", "page_id": "PAGE.BUC_DETAIL", "layer": "form",
             "fields": [{"field_id": "F.X.NAME"}]},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        variables = docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["variables"]
        by_var = {v["variable_id"]: v for v in variables}
        # F.X.NAME appears in api_dto (Server) + view/form (UI) -> UI wins.
        self.assertEqual(by_var["F.X.NAME"]["classification"], "UI")
        self.assertEqual(by_var["F.X.NAME"]["source_field_id"], "name")
        # F.X.FLAG (featureFlag) -> Preference via the config-keyword heuristic.
        self.assertEqual(by_var["F.X.FLAG"]["classification"], "Preference")
        # variables[] is always present (possibly empty) for merge-preserving.
        self.assertIn("variables", docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"])

    def test_variables_empty_when_data_model_absent(self) -> None:
        # First prepare pass: data-model-registry not on disk yet -> variables=[].
        self.fixture.write_process_interface(states=[])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        self.assertEqual(docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["variables"], [])

    def test_owned_variables_take_priority_over_derived(self) -> None:
        # PR2 item 8: process-task-interface owned_variables[] take priority over
        # data-model-derived ones (same variable_id -> owned wins).
        self.fixture.write_process_interface(
            states=[],
            owned_variables=[
                {"variable_id": "F.X.NAME", "classification": "Server", "owner": "Pinia:store"},
                {"variable_id": "MANUAL.VAR", "classification": "Async"},
            ],
        )
        self.fixture.write_data_model([
            {"id": "MODEL.X.VIEW", "page_id": "PAGE.BUC_DETAIL", "layer": "view",
             "fields": [{"field_id": "F.X.NAME", "source_field_id": "name"}]},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        by_var = {v["variable_id"]: v for v in docs[
            "outputs/frontend/10_planned/state-ownership-matrix.yaml"]["variables"]}
        # F.X.NAME: derived would be UI, but owned declares Server -> Server wins.
        self.assertEqual(by_var["F.X.NAME"]["classification"], "Server")
        self.assertEqual(by_var["F.X.NAME"]["owner"], "Pinia:store")
        # Manual variable carried through.
        self.assertEqual(by_var["MANUAL.VAR"]["classification"], "Async")

    def test_variables_merge_preserves_human_owners(self) -> None:
        # Re-prepare must not clobber a human-filled variable owner (defect A).
        self.fixture.write_process_interface(states=[])
        self.fixture.write_data_model([
            {"id": "MODEL.X.DTO", "page_id": "PAGE.BUC_DETAIL", "layer": "api_dto",
             "fields": [{"field_id": "F.X.NAME", "source_field_id": "name"}]},
        ])
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/state-ownership-matrix.yaml"]
        # Human fills an owner for the derived variable.
        for var in first_reg["variables"]:
            if var["variable_id"] == "F.X.NAME":
                var["owner"] = "src/stores/name"
        self.fixture.governance_path("state-ownership-matrix.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: human owner survives.
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_var = {v["variable_id"]: v for v in second[
            "outputs/frontend/10_planned/state-ownership-matrix.yaml"]["variables"]}
        self.assertEqual(by_var["F.X.NAME"]["owner"], "src/stores/name")

    def test_variables_validate_against_classification_enum(self) -> None:
        # document-contracts enum_paths now includes variables[].classification.
        self.fixture.write_process_interface(states=[])
        self.fixture.write_data_model([
            {"id": "MODEL.X.DTO", "page_id": "PAGE.BUC_DETAIL", "layer": "api_dto",
             "fields": [{"field_id": "F.X.NAME", "source_field_id": "name"}]},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        vspec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR)
        vmod = importlib.util.module_from_spec(vspec)
        vspec.loader.exec_module(vmod)
        doc = docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]
        errors = vmod.validate_document("state-ownership-matrix", doc, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_vendor_adapters_derived_from_package_json(self) -> None:
        self.fixture.write_package_json()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        libs = {l["library"]: l for l in docs["outputs/frontend/10_planned/vendor-adapter-registry.yaml"]["libraries"]}
        self.assertIn("ag-grid", libs)
        self.assertIn("element-plus", libs)
        self.assertNotIn("vite", libs)  # non-UI build tool filtered out
        # direct_usage_in_business_pages + adapter_dir left absent (gate fail-closed)
        self.assertFalse(any("direct_usage_in_business_pages" in l or "adapter_dir" in l for l in libs.values()))

    def test_vendor_adapter_registry_merge_preserves_human_declarations(self) -> None:
        # Re-prepare must not clobber the human's adapter declarations (defect 01).
        # The producer never derives adapter_dir / direct_usage_in_business_pages /
        # token_mapping, so a non-merge-preserving re-run silently erased them:
        # fail-close in the planner gate AND false positives in
        # scan_unauthorized_vendor_usage (the adapter-file exemption is keyed on
        # adapter_dir). Only a SECOND compile after a human edit catches this.
        self.fixture.write_package_json({"ag-grid-vue3": "31.0.0", "element-plus": "2.7.0"})
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/vendor-adapter-registry.yaml"]
        for entry in first_reg["libraries"]:
            if entry["library"] == "ag-grid":
                entry["adapter_dir"] = "@/shared/vendor/ag-grid"
                entry["direct_usage_in_business_pages"] = "forbidden"
                entry["token_mapping"] = {"color": "--color-primary"}
            if entry["library"] == "element-plus":
                entry["adapter_dir"] = "src/shared/vendor/element-plus"
                entry["direct_usage_in_business_pages"] = "forbidden"
        self.fixture.governance_path("vendor-adapter-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        # package.json changes: echarts newly installed, element-plus removed.
        self.fixture.write_package_json({"ag-grid-vue3": "31.0.0", "echarts": "5.5.0"})
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/vendor-adapter-registry.yaml"]
        by_lib = {l["library"]: l for l in second_reg["libraries"]}
        # Human declarations survive verbatim (scan_unauthorized_vendor_usage +
        # architecture_ready match/stat the adapter_dir string as written).
        self.assertEqual("@/shared/vendor/ag-grid", by_lib["ag-grid"]["adapter_dir"])
        self.assertEqual("forbidden", by_lib["ag-grid"]["direct_usage_in_business_pages"])
        self.assertEqual({"color": "--color-primary"}, by_lib["ag-grid"]["token_mapping"])
        # Newly installed vendor is appended (merge is not "keep only the old").
        self.assertIn("echarts", by_lib)
        self.assertNotIn("adapter_dir", by_lib["echarts"])  # still fail-closed
        # Uninstalled vendor's decision is not silently dropped.
        self.assertEqual("src/shared/vendor/element-plus", by_lib["element-plus"]["adapter_dir"])
        # blueprint binding stays a fresh 64-hex sha (validate_frontend_delivery).
        self.assertEqual(BASELINE_SHA, second_reg["blueprint_sha256"])

    def test_vendor_adapter_registry_refreshes_version_after_upgrade(self) -> None:
        # _merge_preserving drops a derived entry whole when its key already
        # exists (no field-level merge) -> version would go stale. A narrow
        # post-merge override refreshes it without touching the shared merge.
        self.fixture.write_package_json({"ag-grid-vue3": "31.0.0"})
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/vendor-adapter-registry.yaml"]
        for entry in first_reg["libraries"]:
            entry["adapter_dir"] = "@/shared/vendor/ag-grid"
            entry["direct_usage_in_business_pages"] = "forbidden"
        self.fixture.governance_path("vendor-adapter-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        self.fixture.write_package_json({"ag-grid-vue3": "32.1.0"})
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_lib = {l["library"]: l for l in second[
            "outputs/frontend/10_planned/vendor-adapter-registry.yaml"]["libraries"]}
        self.assertEqual("32.1.0", by_lib["ag-grid"]["version"])
        self.assertEqual("@/shared/vendor/ag-grid", by_lib["ag-grid"]["adapter_dir"])
        self.assertEqual("forbidden", by_lib["ag-grid"]["direct_usage_in_business_pages"])

    def test_request_classification_merge_reaches_existing_consumer_file(self) -> None:
        # request-classification / http-client-policy were introduced with keyed
        # lists but no _MERGE_LIST_FIELDS row -> whole-document preserve, so a
        # newly seeded class/client never reached an existing consumer file
        # (silent staleness). Human fields must still survive.
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/request-classification.yaml"]
        trimmed = [c for c in first_reg["classes"] if c["id"] != "STREAM"]
        self.assertNotEqual(len(first_reg["classes"]), len(trimmed), "fixture expects a STREAM class")
        trimmed[0]["owner"] = "human-owned"
        first_reg["classes"] = trimmed
        self.fixture.governance_path("request-classification.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        second_reg = self.module.compile_governance_factsources(
            self.fixture.root)["outputs/frontend/10_planned/request-classification.yaml"]
        by_id = {c["id"]: c for c in second_reg["classes"]}
        self.assertIn("STREAM", by_id)  # new seed entry reaches the existing file
        self.assertEqual("human-owned", by_id[trimmed[0]["id"]]["owner"])

    def test_http_client_policy_merge_reaches_existing_consumer_file(self) -> None:
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/http-client-policy.yaml"]
        self.assertGreater(len(first_reg["clients"]), 1, "fixture expects >1 seeded client")
        kept = first_reg["clients"][0]
        kept["purpose"] = "human-owned purpose"
        first_reg["clients"] = [kept]
        self.fixture.governance_path("http-client-policy.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        second_reg = self.module.compile_governance_factsources(
            self.fixture.root)["outputs/frontend/10_planned/http-client-policy.yaml"]
        by_id = {c["id"]: c for c in second_reg["clients"]}
        self.assertGreater(len(by_id), 1)  # dropped seed client is re-added
        self.assertEqual("human-owned purpose", by_id[kept["id"]]["purpose"])

    def test_dependency_registry_scaffolds_every_dep_as_pending(self) -> None:
        # Closes the structural defect where scan_ai_coding_violations read a
        # factsource no compiler produced -> every dep flagged unapproved.
        self.fixture.write_package_json({"vue": "3.4.0", "axios": "1.6.0", "vite": "5.0.0"})
        docs = self.module.compile_governance_factsources(self.fixture.root)
        registry = docs["outputs/frontend/10_planned/dependency-registry.yaml"]
        by_pkg = {d["package"]: d for d in registry["dependencies"]}
        self.assertEqual({"vue", "axios", "vite"}, set(by_pkg))
        # Producer never auto-approves - that would defeat the gate. The gate
        # (scan_ai_coding_violations._approved_dependencies) counts only
        # status=approved, so pending entries leave the dep flagged.
        self.assertTrue(all(d["status"] == "pending" for d in registry["dependencies"]))
        self.assertEqual(by_pkg["vue"]["version"], "3.4.0")
        self.assertEqual([], [d for d in registry["dependencies"] if d["status"] == "approved"])

    def test_dependency_registry_merge_preserves_human_approvals(self) -> None:
        # Re-prepare must not clobber a human's approval decisions.
        self.fixture.write_package_json({"vue": "3.4.0", "axios": "1.6.0"})
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/dependency-registry.yaml"]
        for entry in first_reg["dependencies"]:
            if entry["package"] == "vue":
                entry["status"] = "approved"
                entry["category"] = "approved"
                entry["description"] = "human-reviewed"
            if entry["package"] == "axios":
                entry["status"] = "banned"
        self.fixture.governance_path("dependency-registry.yaml").parent.mkdir(parents=True, exist_ok=True)
        self.fixture.governance_path("dependency-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        # package.json changes: axios removed, dayjs added, vue version bumped.
        self.fixture.write_package_json({"vue": "3.5.0", "dayjs": "1.11.0"})
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/dependency-registry.yaml"]
        by_pkg = {d["package"]: d for d in second_reg["dependencies"]}
        # vue approval preserved + version refreshed
        self.assertEqual("approved", by_pkg["vue"]["status"])
        self.assertEqual("3.5.0", by_pkg["vue"]["version"])
        self.assertEqual("human-reviewed", by_pkg["vue"]["description"])
        # dayjs is new -> pending (never auto-approved)
        self.assertEqual("pending", by_pkg["dayjs"]["status"])
        # axios removed from package.json -> superseded (decision not silently lost)
        self.assertEqual("superseded", by_pkg["axios"]["status"])

    def test_dependency_registry_idempotent_when_unchanged(self) -> None:
        self.fixture.write_package_json({"vue": "3.4.0"})
        first = self.module.compile_governance_factsources(self.fixture.root)["outputs/frontend/10_planned/dependency-registry.yaml"]
        second = self.module.compile_governance_factsources(self.fixture.root)["outputs/frontend/10_planned/dependency-registry.yaml"]
        self.assertEqual(first, second)

    # --- merge-preserving: re-prepare must not clobber human data (defect A) ---

    def test_merge_preserves_human_filled_component_registry(self) -> None:
        # First run: seed writes 53 default components.
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/component-registry.yaml"]
        # Human adds a project-specific component (MasterDropdown).
        first_reg["components"].append({
            "capability_id": "CONTROL.MASTER_DROPDOWN", "id": "MasterDropdown",
            "name_zh": "下拉", "category": "control",
        })
        self.fixture.governance_path("component-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: human component must survive.
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/component-registry.yaml"]
        caps = {c.get("capability_id") for c in second_reg["components"]}
        self.assertIn("CONTROL.MASTER_DROPDOWN", caps)

    def test_merge_preserves_confirmed_design_baseline(self) -> None:
        # First run: style-ownership-registry seeds with design_baseline unconfirmed.
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/style-ownership-registry.yaml"]
        # Human confirms the design baseline.
        first_reg["design_baseline"] = {
            "status": "confirmed", "baseline_source": "prototype-derived",
            "source_ref": "doc/prototype.html", "confirmed_by": "test",
            "confirmed_at": "2026-08-05T00:00:00+00:00", "notes": "",
        }
        self.fixture.governance_path("style-ownership-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: confirmed design_baseline must survive.
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/style-ownership-registry.yaml"]
        self.assertEqual("confirmed", second_reg["design_baseline"]["status"])
        self.assertEqual("prototype-derived", second_reg["design_baseline"]["baseline_source"])

    def test_style_ownership_backfills_missing_design_baseline(self) -> None:
        # style-ownership-registry is whole-document preserve (no keyed merge), so
        # a legacy registry created before design_baseline became required stayed
        # missing the field and then failed validate_document on re-prepare. The
        # producer must backfill the seed's unconfirmed design_baseline, but never
        # overwrite a human-confirmed baseline.
        self.fixture.governance_path("style-ownership-registry.yaml").write_text(
            json.dumps({
                "schema_version": 1,
                "document_type": "style-ownership-registry",
                "blueprint_sha256": BASELINE_SHA,
                "global_entry": "src/styles/index.css",
                "layers": [{"scope": "global-reset", "owner": "src/styles"}],
            }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/style-ownership-registry.yaml"]
        self.assertIsInstance(reg.get("design_baseline"), dict)
        self.assertEqual("unconfirmed", reg["design_baseline"]["status"])
        self.assertTrue(reg["design_baseline"].get("baseline_source"))

        # A human-confirmed baseline survives a subsequent re-prepare verbatim.
        reg["design_baseline"] = {
            "status": "confirmed", "baseline_source": "prototype-derived",
            "source_ref": "doc/prototype.html", "confirmed_by": "test",
            "confirmed_at": "2026-08-05T00:00:00+00:00", "notes": "",
        }
        self.fixture.governance_path("style-ownership-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/style-ownership-registry.yaml"]
        self.assertEqual("confirmed", second_reg["design_baseline"]["status"])
        self.assertEqual("prototype-derived", second_reg["design_baseline"]["baseline_source"])
        self.assertEqual("doc/prototype.html", second_reg["design_baseline"]["source_ref"])

    def test_merge_preserves_formatter_policies(self) -> None:
        # First run: formatter-registry seeds with TODO policy_id.
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/formatter-registry.yaml"]
        # Human fills policy_id for date formatter.
        for fmt in first_reg["formatters"]:
            if fmt["category"] == "date":
                fmt["policy_id"] = "dayjs-default"
                fmt["default_value"] = "YYYY-MM-DD"
        self.fixture.governance_path("formatter-registry.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: human policy must survive (not reverted to TODO).
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/formatter-registry.yaml"]
        date_fmt = next(f for f in second_reg["formatters"] if f["category"] == "date")
        self.assertEqual("dayjs-default", date_fmt["policy_id"])
        self.assertEqual("YYYY-MM-DD", date_fmt["default_value"])

    def test_merge_preserves_state_owners(self) -> None:
        # First run: state-ownership-matrix derives states without owners.
        self.fixture.write_process_interface()
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/state-ownership-matrix.yaml"]
        # Human assigns owners.
        for state in first_reg["states"]:
            state["owner"] = "src/stores/" + state["state_id"]
        self.fixture.governance_path("state-ownership-matrix.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: owners must survive.
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_reg = second["outputs/frontend/10_planned/state-ownership-matrix.yaml"]
        for state in second_reg["states"]:
            self.assertIsNotNone(state.get("owner"), f"state {state.get('state_id')} lost its owner")

    def test_merge_adds_new_seed_entries_without_clobbering(self) -> None:
        # First run with package.json (vue only).
        self.fixture.write_src()
        self.fixture.write_package_json({"vue": "3.4.0"})
        first = self.module.compile_governance_factsources(self.fixture.root)
        # Human approves vue in dependency-registry.
        dep_reg = first["outputs/frontend/10_planned/dependency-registry.yaml"]
        for d in dep_reg["dependencies"]:
            if d["package"] == "vue":
                d["status"] = "approved"
        self.fixture.governance_path("dependency-registry.yaml").write_text(
            json.dumps(dep_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare with a new dep added.
        self.fixture.write_package_json({"vue": "3.4.0", "axios": "1.6.0"})
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_dep = second["outputs/frontend/10_planned/dependency-registry.yaml"]
        by_pkg = {d["package"]: d for d in second_dep["dependencies"]}
        # vue approval preserved (dependency-registry has its own merge).
        self.assertEqual("approved", by_pkg["vue"]["status"])
        # axios is new.
        self.assertIn("axios", by_pkg)

    def test_blueprint_action_id_fallback_reads_action_id_field(self) -> None:
        # Defect D: screen-blueprint actions[] may use `action_id` instead of
        # the schema-required `action`. The helper must read both.
        from validate_frontend_delivery import blueprint_action_base_id, blueprint_action_id
        self.assertEqual("ACTION.EDIT", blueprint_action_id({"action": "ACTION.EDIT"}))
        self.assertEqual("ACT-EDIT", blueprint_action_id({"action_id": "ACT-EDIT"}))
        self.assertEqual("ACTION.EDIT", blueprint_action_id({"action": "ACTION.EDIT", "action_id": "ACT-EDIT"}))
        self.assertEqual("", blueprint_action_id({"permission": "X"}))
        self.assertEqual("", blueprint_action_id(None))

    def test_blueprint_action_id_suffixes_instance_id(self) -> None:
        # PR3 item 11: when an action entry carries instance_id, blueprint_action_id
        # returns 'ACTION.X:instance_id' (distinguishing the same action bound
        # multiple times). blueprint_action_base_id strips the suffix for registry
        # lookups / state inference (backward compatible when no instance_id).
        from validate_frontend_delivery import blueprint_action_base_id, blueprint_action_id
        self.assertEqual(
            "ACTION.EXPORT:all",
            blueprint_action_id({"action": "ACTION.EXPORT", "instance_id": "all"}),
        )
        self.assertEqual(
            "ACTION.EXPORT:selected",
            blueprint_action_id({"action": "ACTION.EXPORT", "instance_id": "selected"}),
        )
        # No instance_id -> plain action id (backward compatible).
        self.assertEqual("ACTION.EXPORT", blueprint_action_id({"action": "ACTION.EXPORT"}))
        # Empty/whitespace instance_id is ignored.
        self.assertEqual("ACTION.EXPORT", blueprint_action_id({"action": "ACTION.EXPORT", "instance_id": "  "}))
        # Base-id helper strips the suffix; plain ids pass through.
        self.assertEqual("ACTION.EXPORT", blueprint_action_base_id("ACTION.EXPORT:all"))
        self.assertEqual("ACTION.EDIT", blueprint_action_base_id("ACTION.EDIT"))
        self.assertEqual("", blueprint_action_base_id(""))
        self.assertEqual("", blueprint_action_base_id(None))

    def test_component_demand_carries_instance_id(self) -> None:
        # PR3 item 12: component_demand passes through the Screen Blueprint
        # region's instance_id (distinguishing the same component appearing
        # multiple times in the same region). Omitted when the region declares none.
        comp_spec = importlib.util.spec_from_file_location(
            "comp_gaps_instance",
            PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_component_gaps.py",
        )
        assert comp_spec and comp_spec.loader
        comp = importlib.util.module_from_spec(comp_spec)
        comp_spec.loader.exec_module(comp)
        sb_dir = self.fixture.governance_path("screen-blueprints")
        sb_dir.mkdir(parents=True, exist_ok=True)
        (sb_dir / "PAGE.X.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": "PAGE.X", "status": "APPROVED", "template": {"id": "PAGE.LIST"},
                "regions": [
                    {"id": "REGION.CONTENT", "component": "DATA.TABLE", "instance_id": "all"},
                    {"id": "REGION.CONTENT", "component": "DATA.TABLE", "instance_id": "selected"},
                    {"id": "REGION.SIDEBAR", "component": "CONTROL.BUTTON"},
                ],
                "states": ["ready"], "actions": [], "api_requirements": [],
            },
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.fixture.governance_path("component-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "component-registry",
            "blueprint_sha256": BASELINE_SHA,
            "components": [{"capability_id": "DATA.TABLE"}, {"capability_id": "CONTROL.BUTTON"}],
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        demand = comp.derive_component_demand(self.fixture.root)
        by_instance = {(d["region_id"], d["component_ref"], d.get("instance_id")) for d in demand}
        self.assertIn(("REGION.CONTENT", "DATA.TABLE", "all"), by_instance)
        self.assertIn(("REGION.CONTENT", "DATA.TABLE", "selected"), by_instance)
        # No instance_id declared -> key omitted (schema field optional).
        sidebar = next(d for d in demand if d["region_id"] == "REGION.SIDEBAR")
        self.assertNotIn("instance_id", sidebar)

    def test_architecture_layers_derived_from_src(self) -> None:
        self.fixture.write_src()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        layers = docs["outputs/frontend/10_planned/architecture-constraints.yaml"]["layers"]
        self.assertEqual([l["layer"] for l in layers], ["app", "entities", "features", "pages", "shared"])
        # responsibility/public_api are non-empty TODO placeholders (gate passes on non-empty)
        for layer in layers:
            self.assertTrue(layer["responsibility"].strip())
            self.assertTrue(layer["public_api"].strip())

    def test_architecture_falls_back_to_placeholder_without_src(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        arch = docs["outputs/frontend/10_planned/architecture-constraints.yaml"]
        self.assertEqual(len(arch["layers"]), 1)  # minItems:1 satisfied
        self.assertEqual(arch["layers"][0]["layer"], "TODO")

    def test_component_selection_and_migration_are_empty_scaffolds(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        self.assertEqual(docs["outputs/frontend/10_planned/component-selection-register.yaml"]["component_selections"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/component-selection-register.yaml"]["component_gaps"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/migration-ledger.yaml"]["items"], [])

    # --- PR4: page-level registry producers (§1/§13/§14/§15/§17/§10) --------

    def test_bp_business_contract_derived_from_screen_blueprint(self) -> None:
        # §1: business_goal/actors/primary_task/secondary_tasks flow from the
        # Screen Blueprint into a per-page contract entry (status=PROPOSED).
        self.fixture.write_screen_blueprint(
            "PAGE.X", business_goal=["查看订单"], actors=["运营", "管理员"],
            primary_task=["筛选订单"], secondary_tasks=["导出订单"],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = docs["outputs/frontend/10_planned/bp-business-contract.yaml"]["contracts"]
        self.assertEqual(len(contracts), 1)
        entry = contracts[0]
        self.assertEqual(entry["page_id"], "PAGE.X")
        self.assertEqual(entry["status"], "PROPOSED")
        self.assertEqual(entry["business_goal"], ["查看订单"])
        self.assertEqual(entry["actors"], ["运营", "管理员"])
        self.assertEqual(entry["primary_task"], ["筛选订单"])
        self.assertEqual(entry["secondary_tasks"], ["导出订单"])

    def test_bp_business_contract_skips_page_without_business_data(self) -> None:
        # §0 anti-臆想: a page with no business fields gets no entry (§1 stays TODO).
        self.fixture.write_screen_blueprint("PAGE.X")  # no business_goal/actors/...
        docs = self.module.compile_governance_factsources(self.fixture.root)
        self.assertEqual(docs["outputs/frontend/10_planned/bp-business-contract.yaml"]["contracts"], [])

    def test_fixture_plan_derived_from_api_requirement_registry(self) -> None:
        # §13: one fixture entry per API requirement with a source.page.
        self.fixture.write_api_requirement_registry([
            {"id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED",
             "name_zh": "查询X", "source": {"page": "PAGE.X"}},
            {"id": "API_REQ.Y.SAVE", "type": "command", "status": "PROPOSED",
             "source": {"page": "PAGE.Y"}},
            {"id": "API_REQ.Z.NO_PAGE", "type": "query", "status": "DRAFT",
             "source": {}},  # no page -> skipped
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        fixtures = docs["outputs/frontend/10_planned/test-fixture-plan.yaml"]["fixtures"]
        by_id = {f["id"]: f for f in fixtures}
        self.assertIn("FIXTURE.API_REQ.X.GET", by_id)
        self.assertEqual(by_id["FIXTURE.API_REQ.X.GET"]["page_id"], "PAGE.X")
        self.assertEqual(by_id["FIXTURE.API_REQ.X.GET"]["scenario"], "API_REQ.X.GET")
        self.assertEqual(by_id["FIXTURE.API_REQ.X.GET"]["status"], "DRAFT")
        self.assertEqual(by_id["FIXTURE.API_REQ.X.GET"]["name"], "查询X")
        # No-page requirement is skipped (§0 anti-臆想).
        self.assertNotIn("FIXTURE.API_REQ.Z.NO_PAGE", by_id)

    def test_implementation_boundary_plan_derived_from_regions_and_actions(self) -> None:
        # §14: every page gets a boundary entry; allowed_layers = region + action ids.
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            regions=[{"id": "REGION.HEADER"}, {"id": "REGION.CONTENT"}],
            actions=[{"action": "ACTION.EDIT"}, {"action": "ACTION.DELETE"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        boundaries = docs["outputs/frontend/10_planned/implementation-boundary-plan.yaml"]["boundaries"]
        self.assertEqual(len(boundaries), 1)
        entry = boundaries[0]
        self.assertEqual(entry["page_id"], "PAGE.X")
        self.assertEqual(entry["id"], "BOUNDARY.PAGE.X")
        self.assertEqual(entry["status"], "PROPOSED")
        self.assertIn("region:REGION.HEADER", entry["allowed_layers"])
        self.assertIn("action:ACTION.EDIT", entry["allowed_layers"])
        # forbidden_layers is a TODO placeholder (human declares protected layers).
        self.assertTrue(entry["forbidden_layers"])

    def test_negative_constraint_inferred_from_actions(self) -> None:
        # §15: DELETE -> confirm-before-delete; SAVE -> no duplicate submit.
        self.fixture.write_screen_blueprint(
            "PAGE.X", actions=[{"action": "ACTION.DELETE"}, {"action": "ACTION.SAVE"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        constraints = docs["outputs/frontend/10_planned/negative-constraint.yaml"]["constraints"]
        descs = {c["description"] for c in constraints}
        self.assertTrue(any("二次确认" in d for d in descs))  # DELETE
        self.assertTrue(any("重复触发提交" in d for d in descs))  # SAVE
        for c in constraints:
            self.assertEqual(c["page_id"], "PAGE.X")
            self.assertIn(c["severity"], ("blocker", "warning"))

    def test_negative_constraint_empty_when_no_matching_actions(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.VIEW"}])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        self.assertEqual(docs["outputs/frontend/10_planned/negative-constraint.yaml"]["constraints"], [])

    def test_issue_register_derived_from_blueprint_unresolved(self) -> None:
        # §17: screen-blueprint page.unresolved[] -> real issues (type=QUESTION).
        self.fixture.write_screen_blueprint("PAGE.X", unresolved=["权限模型未定", "导出字段待确认"])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        issues = docs["outputs/frontend/10_planned/issue-register.yaml"]["issues"]
        self.assertEqual(len(issues), 2)
        self.assertEqual(issues[0]["page_id"], "PAGE.X")
        self.assertEqual(issues[0]["status"], "UNRESOLVED")
        self.assertEqual(issues[0]["type"], "QUESTION")
        self.assertEqual(issues[0]["description"], "权限模型未定")

    def test_issue_register_placeholder_from_readiness_counts(self) -> None:
        # §17: page-readiness unresolved_p0/p1 > 0 with no blueprint.unresolved[]
        # -> placeholder P0/P1 issues. page-readiness is read from disk (produced
        # by the page-spec compiler, which runs after this orchestrator).
        self.fixture.write_screen_blueprint("PAGE.X")  # no unresolved[]
        self.fixture.write_page_readiness([
            {"page_id": "PAGE.X", "status": "DRAFT", "readiness": {},
             "unresolved_p0": 2, "unresolved_p1": 1},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        issues = docs["outputs/frontend/10_planned/issue-register.yaml"]["issues"]
        types = {i["type"] for i in issues}
        self.assertIn("P0", types)
        self.assertIn("P1", types)
        p0 = next(i for i in issues if i["type"] == "P0")
        self.assertIn("2", p0["description"])

    def test_business_rule_registry_scaffolds_empty(self) -> None:
        # §10: no structured business-rule source -> scaffold empty.
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/business-rule-registry.yaml"]
        self.assertEqual(reg["document_type"], "business-rule-registry")
        self.assertEqual(reg["rules"], [])

    def test_pr4_registries_validate_against_document_contracts(self) -> None:
        # All 6 PR4 registries must pass validate_document (required paths + enums).
        self.fixture.write_screen_blueprint(
            "PAGE.X", business_goal=["g"], actors=["a"], primary_task=["t"],
            actions=[{"action": "ACTION.DELETE"}], unresolved=["q"],
        )
        self.fixture.write_api_requirement_registry([
            {"id": "API_REQ.X.GET", "type": "query", "status": "ACCEPTED", "source": {"page": "PAGE.X"}},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        vspec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR)
        vmod = importlib.util.module_from_spec(vspec)
        vspec.loader.exec_module(vmod)
        for name in ("bp-business-contract.yaml", "test-fixture-plan.yaml",
                     "implementation-boundary-plan.yaml", "negative-constraint.yaml",
                     "issue-register.yaml", "business-rule-registry.yaml",
                     # PR1 observability requirements.
                     "observability-requirements.yaml",
                     # PR2 security requirements.
                     "security-requirements.yaml",
                     # PR3 i18n requirements.
                     "i18n-requirements.yaml",
                     # PR4 a11y requirements.
                     "a11y-requirements.yaml",
                     # PR7 gap checklist.
                     "frontend-gap-checklist.yaml"):
            doc = docs[f"outputs/frontend/10_planned/{name}"]
            errors = vmod.validate_document(doc["document_type"], doc, contracts)
            self.assertEqual(errors, [], f"{name} failed validation: {errors}")

    def test_observability_requirements_derived_from_screen_blueprint(self) -> None:
        # PR1: observability requirements seed per-page / action / API + shared rows.
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            actions=[{"action": "ACTION.EDIT"}, {"action": "ACTION.DELETE"}],
            api_requirements=[{"id": "API_REQ.X.GET"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = docs["outputs/frontend/10_planned/observability-requirements.yaml"]
        self.assertEqual(req_doc["document_type"], "observability-requirements")
        self.assertEqual(req_doc["protocol_sources"], [
            "universal:performance-protocol",
            "universal:monitoring-logging-protocol",
            "universal:analytics-protocol",
        ])
        ids = {r["id"] for r in req_doc["requirements"]}
        self.assertIn("OBS.PAGE.PAGE.X", ids)
        self.assertIn("OBS.ACTION.ACTION.EDIT", ids)
        self.assertIn("OBS.ACTION.ACTION.DELETE", ids)
        self.assertIn("OBS.API.API_REQ.X.GET", ids)
        self.assertIn("OBS.SHARED.LOGGING", ids)

    def test_observability_requirements_merge_preserves_human_fields(self) -> None:
        # Re-prepare must not clobber human's owner / priority / status.
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.EDIT"}])
        first = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = first["outputs/frontend/10_planned/observability-requirements.yaml"]
        for r in req_doc["requirements"]:
            if r["id"] == "OBS.PAGE.PAGE.X":
                r["owner"] = "alice"
                r["priority"] = "P0"
                r["status"] = "APPROVED"
        self.fixture.governance_path("observability-requirements.yaml").write_text(
            json.dumps(req_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {r["id"]: r for r in second["outputs/frontend/10_planned/observability-requirements.yaml"]["requirements"]}
        self.assertEqual(by_id["OBS.PAGE.PAGE.X"]["owner"], "alice")
        self.assertEqual(by_id["OBS.PAGE.PAGE.X"]["priority"], "P0")
        self.assertEqual(by_id["OBS.PAGE.PAGE.X"]["status"], "APPROVED")

    # --- PR3: i18n-requirements producer ----------------------------------

    def test_i18n_requirements_derived_from_screen_blueprint(self) -> None:
        # PR3: i18n requirements seed per-page / action / API / component / shared rows.
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            actions=[{"action": "ACTION.EDIT"}, {"action": "ACTION.DELETE"}],
            api_requirements=[{"id": "API_REQ.X.GET"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = docs["outputs/frontend/10_planned/i18n-requirements.yaml"]
        self.assertEqual(req_doc["document_type"], "i18n-requirements")
        ids = {r["id"] for r in req_doc["requirements"]}
        self.assertIn("I18N.PAGE.PAGE.X.LOCALE", ids)
        self.assertIn("I18N.PAGE.PAGE.X.RTL", ids)
        self.assertIn("I18N.ACTION.ACTION.EDIT.KEYS", ids)
        self.assertIn("I18N.ACTION.ACTION.EDIT.ICU", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.DATETIME", ids)
        self.assertIn("I18N.API.API_REQ.X.GET.NUMBER", ids)
        self.assertIn("I18N.COMPONENT.LOCALE_IDENTIFICATION", ids)
        self.assertIn("I18N.SHARED.LOCALE_IDENTIFICATION", ids)

    def test_i18n_requirements_merge_preserves_human_fields(self) -> None:
        # Re-prepare must not clobber human's owner / priority / status.
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.EDIT"}])
        first = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = first["outputs/frontend/10_planned/i18n-requirements.yaml"]
        for r in req_doc["requirements"]:
            if r["id"] == "I18N.PAGE.PAGE.X.LOCALE":
                r["owner"] = "alice"
                r["priority"] = "P0"
                r["status"] = "APPROVED"
        self.fixture.governance_path("i18n-requirements.yaml").write_text(
            json.dumps(req_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {r["id"]: r for r in second["outputs/frontend/10_planned/i18n-requirements.yaml"]["requirements"]}
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["owner"], "alice")
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["priority"], "P0")
        self.assertEqual(by_id["I18N.PAGE.PAGE.X.LOCALE"]["status"], "APPROVED")

    # --- PR4: a11y-requirements producer ----------------------------------

    def test_a11y_requirements_derived_from_screen_blueprint(self) -> None:
        # PR4 a11y: a11y requirements seed per-page / action / API / component / shared rows.
        self.fixture.write_screen_blueprint(
            "PAGE.X",
            actions=[{"action": "ACTION.EDIT"}, {"action": "ACTION.DELETE"}],
            api_requirements=[{"id": "API_REQ.X.GET"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = docs["outputs/frontend/10_planned/a11y-requirements.yaml"]
        self.assertEqual(req_doc["document_type"], "a11y-requirements")
        ids = {r["id"] for r in req_doc["requirements"]}
        self.assertIn("A11Y.PAGE.PAGE.X.SEMANTICS_HTML", ids)
        self.assertIn("A11Y.PAGE.PAGE.X.KEYBOARD_FOCUS", ids)
        self.assertIn("A11Y.PAGE.PAGE.X.READABILITY_COGNITIVE", ids)
        self.assertIn("A11Y.ACTION.ACTION.EDIT.KEYBOARD_FOCUS", ids)
        self.assertIn("A11Y.ACTION.ACTION.EDIT.DYNAMIC_CONTENT", ids)
        self.assertIn("A11Y.API.API_REQ.X.GET.TIME_LIMITS", ids)
        self.assertIn("A11Y.API.API_REQ.X.GET.READABILITY_COGNITIVE", ids)
        self.assertIn("A11Y.COMPONENT.SEMANTICS_HTML", ids)
        self.assertIn("A11Y.SHARED.KEYBOARD_FOCUS", ids)

    def test_a11y_requirements_merge_preserves_human_fields(self) -> None:
        # Re-prepare must not clobber human's owner / priority / status.
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.EDIT"}])
        first = self.module.compile_governance_factsources(self.fixture.root)
        req_doc = first["outputs/frontend/10_planned/a11y-requirements.yaml"]
        for r in req_doc["requirements"]:
            if r["id"] == "A11Y.PAGE.PAGE.X.SEMANTICS_HTML":
                r["owner"] = "alice"
                r["priority"] = "P0"
                r["status"] = "APPROVED"
        self.fixture.governance_path("a11y-requirements.yaml").write_text(
            json.dumps(req_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {r["id"]: r for r in second["outputs/frontend/10_planned/a11y-requirements.yaml"]["requirements"]}
        self.assertEqual(by_id["A11Y.PAGE.PAGE.X.SEMANTICS_HTML"]["owner"], "alice")
        self.assertEqual(by_id["A11Y.PAGE.PAGE.X.SEMANTICS_HTML"]["priority"], "P0")
        self.assertEqual(by_id["A11Y.PAGE.PAGE.X.SEMANTICS_HTML"]["status"], "APPROVED")

    def test_pr4_registries_merge_preserve_human_fills(self) -> None:
        # Re-prepare must not clobber a human's approved business contract.
        self.fixture.write_screen_blueprint("PAGE.X", business_goal=["g"], actors=["a"], primary_task=["t"])
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_reg = first["outputs/frontend/10_planned/bp-business-contract.yaml"]
        first_reg["contracts"][0]["status"] = "APPROVED"  # human confirms
        first_reg["contracts"][0]["scope_out"] = ["导出"]
        self.fixture.governance_path("bp-business-contract.yaml").parent.mkdir(parents=True, exist_ok=True)
        self.fixture.governance_path("bp-business-contract.yaml").write_text(
            json.dumps(first_reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: human APPROVED + scope_out survive.
        second = self.module.compile_governance_factsources(self.fixture.root)
        entry = second["outputs/frontend/10_planned/bp-business-contract.yaml"]["contracts"][0]
        self.assertEqual(entry["status"], "APPROVED")
        self.assertEqual(entry["scope_out"], ["导出"])

    # --- PR5: performance-budget producer (§21 性能工程骨架) ----------------

    def test_performance_budget_seeds_default_page_type_templates(self) -> None:
        # No page-template-registry -> seeds the canonical default page types.
        # Budgets are differentiated (login-style pages tiny; editable workspace
        # larger) so performance is a page-type-level constraint, not uniform.
        docs = self.module.compile_governance_factsources(self.fixture.root)
        pb = docs["outputs/frontend/10_planned/performance-budget.yaml"]
        by_type = {b["page_type"]: b for b in pb["page_type_budgets"]}
        self.assertIn("PAGE.LIST", by_type)
        self.assertIn("PAGE.EDITABLE_WORKSPACE", by_type)
        # Differentiated: editable workspace allows a larger route budget than list.
        route = {r["page_type"]: r["max_js"] for r in pb["route"]}
        self.assertNotEqual(route["PAGE.LIST"], route["PAGE.EDITABLE_WORKSPACE"])
        # Default initial-load + runtime budgets present; status PROPOSED (pending human).
        self.assertEqual(by_type["PAGE.LIST"]["status"], "PROPOSED")
        self.assertIn("js", by_type["PAGE.LIST"]["initial_load"])
        self.assertIn("first_contentful_paint", by_type["PAGE.LIST"]["runtime"])

    def test_performance_budget_seeds_from_page_template_registry(self) -> None:
        # When page-template-registry is present, budgets are seeded from its ids.
        self.fixture.governance_path("page-template-registry.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "page-template-registry",
            "blueprint_sha256": BASELINE_SHA,
            "templates": [
                {"id": "PAGE.LOGIN", "name_zh": "登录页", "regions": ["REGION.CONTENT"]},
                {"id": "PAGE.DASHBOARD", "name_zh": "首页", "regions": ["REGION.CONTENT"]},
            ],
        }), encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        pb = docs["outputs/frontend/10_planned/performance-budget.yaml"]
        types = {b["page_type"] for b in pb["page_type_budgets"]}
        self.assertEqual({"PAGE.LOGIN", "PAGE.DASHBOARD"}, types)
        route = {r["page_type"] for r in pb["route"]}
        self.assertEqual({"PAGE.LOGIN", "PAGE.DASHBOARD"}, route)

    def test_performance_budget_per_page_binding_from_screen_blueprint(self) -> None:
        # pages[] binds each Screen Blueprint page to its page-type budget via
        # page.template; budget_ref points to the matching page_type (or default).
        self.fixture.write_screen_blueprint("PAGE.X")  # template PAGE.DETAIL by default
        docs = self.module.compile_governance_factsources(self.fixture.root)
        pages = docs["outputs/frontend/10_planned/performance-budget.yaml"]["pages"]
        by_page = {p["page_id"]: p for p in pages}
        self.assertEqual(by_page["PAGE.X"]["page_type"], "PAGE.DETAIL")
        self.assertEqual(by_page["PAGE.X"]["budget_ref"], "PAGE.DETAIL")

    def test_performance_budget_validates_against_document_contracts(self) -> None:
        # The rewritten contract requires initial_load/route/runtime/page_type_budgets
        # (no longer the stub `metrics` list). The producer must satisfy it.
        self.fixture.write_screen_blueprint("PAGE.X")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        vspec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR)
        vmod = importlib.util.module_from_spec(vspec)
        vspec.loader.exec_module(vmod)
        doc = docs["outputs/frontend/10_planned/performance-budget.yaml"]
        errors = vmod.validate_document("performance-budget", doc, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_performance_budget_merge_preserves_human_thresholds(self) -> None:
        # Re-prepare must not clobber a human's tightened threshold / APPROVED status.
        first = self.module.compile_governance_factsources(self.fixture.root)
        first_pb = first["outputs/frontend/10_planned/performance-budget.yaml"]
        # Human tightens the LIST route budget + APPROVES it.
        for entry in first_pb["page_type_budgets"]:
            if entry["page_type"] == "PAGE.LIST":
                entry["status"] = "APPROVED"
                entry["initial_load"] = {"js": {"max": "300KB", "unit": "gzip"}}
        for entry in first_pb["route"]:
            if entry["page_type"] == "PAGE.LIST":
                entry["max_js"] = "400KB"
        self.fixture.governance_path("performance-budget.yaml").write_text(
            json.dumps(first_pb, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Re-prepare: human decisions survive.
        second = self.module.compile_governance_factsources(self.fixture.root)
        second_pb = second["outputs/frontend/10_planned/performance-budget.yaml"]
        by_type = {b["page_type"]: b for b in second_pb["page_type_budgets"]}
        self.assertEqual(by_type["PAGE.LIST"]["status"], "APPROVED")
        self.assertEqual(by_type["PAGE.LIST"]["initial_load"]["js"]["max"], "300KB")
        route = {r["page_type"]: r["max_js"] for r in second_pb["route"]}
        self.assertEqual(route["PAGE.LIST"], "400KB")

    # --- PR5: structural YAML governance extensions ------------------------

    def test_state_ownership_derives_pr5_default_fields(self) -> None:
        self.fixture.write_process_interface()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        states = docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["states"]
        self.assertTrue(states)
        for state in states:
            with self.subTest(sid=state["state_id"]):
                self.assertIn(state["isolation_key"], {"per_route", "per_user", "global", "per_entity"})
                self.assertIn(state["persistence_boundary"], {"ephemeral", "session", "local", "server"})
                self.assertIn(state["memoization_scope"], {"none", "component", "page", "global"})
                self.assertIsInstance(state["derived_from"], list)
                self.assertIsInstance(state["recovery_point"], bool)

    def test_default_component_registry_carries_pr5_dual_path_fields(self) -> None:
        self.fixture.write_src()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        registry = docs["outputs/frontend/10_planned/component-registry.yaml"]
        self.assertTrue(registry["components"])
        for component in registry["components"]:
            with self.subTest(cid=component.get("capability_id")):
                self.assertIn("spec_source", component)
                self.assertIn("stability", component)
                self.assertIsInstance(component.get("anti_patterns"), list)
                if component.get("spec_source") == "vendor_ref":
                    self.assertIsInstance(component.get("vendor_api_ref"), list)
                    self.assertTrue(component["vendor_api_ref"], component.get("capability_id"))

    def test_component_registry_merge_preserves_pr5_vendor_fields(self) -> None:
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/component-registry.yaml"]
        for component in reg["components"]:
            if component.get("capability_id") == "CONTROL.BUTTON":
                component["vendor_api_ref"] = ["https://example.com/button"]
                component["stability"] = "stable"
                component["anti_patterns"] = ["inline_style"]
        self.fixture.governance_path("component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        button = next(
            c for c in second["outputs/frontend/10_planned/component-registry.yaml"]["components"]
            if c.get("capability_id") == "CONTROL.BUTTON"
        )
        self.assertEqual(button["vendor_api_ref"], ["https://example.com/button"])
        self.assertEqual(button["stability"], "stable")
        self.assertEqual(button["anti_patterns"], ["inline_style"])

    def test_component_registry_backfills_missing_provenance_fields(self) -> None:
        # An older compiler dropped spec_source/stability/vendor_api_ref/
        # anti_patterns (audit component-provenance). Re-prepare must backfill
        # them from the seed without touching any human-edited field.
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/component-registry.yaml"]
        for component in reg["components"]:
            if component.get("capability_id") == "CONTROL.BUTTON":
                component.pop("spec_source", None)
                component.pop("stability", None)
                component.pop("vendor_api_ref", None)
                component.pop("anti_patterns", None)
        self.fixture.governance_path("component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        button = next(
            c for c in second["outputs/frontend/10_planned/component-registry.yaml"]["components"]
            if c.get("capability_id") == "CONTROL.BUTTON"
        )
        self.assertIn("spec_source", button)
        self.assertIn("stability", button)
        self.assertIn("vendor_api_ref", button)
        self.assertIn("anti_patterns", button)

    def test_permission_registry_derived_from_action_permission(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.BUC_DETAIL", actions=[
            {"action": "ACTION.EDIT", "permission": "CAPABILITY.BUC_EDIT"},
            {"action": "ACTION.VIEW_DETAIL", "permission": "CAPABILITY.BUC_VIEW"},
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        caps = docs["outputs/frontend/10_planned/permission-registry.yaml"]["capabilities"]
        by_id = {c["id"]: c for c in caps}
        self.assertIn("PERM.BUC_EDIT", by_id)
        self.assertEqual(by_id["PERM.BUC_EDIT"]["capability"], "CAPABILITY.BUC_EDIT")
        self.assertEqual(by_id["PERM.BUC_EDIT"]["action"], "EDIT")
        self.assertEqual(by_id["PERM.BUC_EDIT"]["resource"], "BUC_DETAIL")
        self.assertEqual(by_id["PERM.BUC_EDIT"]["page_id"], "PAGE.BUC_DETAIL")
        self.assertEqual(by_id["PERM.BUC_EDIT"]["status"], "PROPOSED")

    def test_permission_registry_skips_action_without_permission(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.BUC_DETAIL", actions=[
            {"action": "ACTION.EDIT"},  # 无 permission 字段
        ])
        docs = self.module.compile_governance_factsources(self.fixture.root)
        caps = docs["outputs/frontend/10_planned/permission-registry.yaml"]["capabilities"]
        self.assertEqual(caps, [])

    def test_permission_registry_merge_preserves_human_status(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.BUC_DETAIL", actions=[
            {"action": "ACTION.EDIT", "permission": "CAPABILITY.BUC_EDIT"},
        ])
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/permission-registry.yaml"]
        for c in reg["capabilities"]:
            if c["id"] == "PERM.BUC_EDIT":
                c["status"] = "APPROVED"
        self.fixture.governance_path("permission-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        caps = {c["id"]: c for c in second["outputs/frontend/10_planned/permission-registry.yaml"]["capabilities"]}
        self.assertEqual(caps["PERM.BUC_EDIT"]["status"], "APPROVED")

    def test_route_registry_derived_from_page(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.BUC_DETAIL")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        routes = docs["outputs/frontend/10_planned/route-registry.yaml"]["routes"]
        by_id = {r["id"]: r for r in routes}
        self.assertIn("ROUTE.BUC_DETAIL", by_id)
        self.assertEqual(by_id["ROUTE.BUC_DETAIL"]["path"], "/buc/detail")
        self.assertEqual(by_id["ROUTE.BUC_DETAIL"]["page_id"], "PAGE.BUC_DETAIL")
        self.assertEqual(by_id["ROUTE.BUC_DETAIL"]["status"], "PROPOSED")

    def test_ai_coding_forbidden_rules_scaffolds_ten_rules(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        rules = docs["outputs/frontend/10_planned/ai-coding-forbidden-rules.yaml"]["rules"]
        self.assertEqual(len(rules), 10)
        rule_ids = {r["rule_id"] for r in rules}
        self.assertIn("component-not-in-registry", rule_ids)
        self.assertIn("watch-effect-write-request", rule_ids)
        self.assertTrue(all(r["status"] == "active" for r in rules))

    def test_form_governance_derived_from_form_page(self) -> None:
        # 直接写一个 PAGE.FORM 页面（write_screen_blueprint 默认 PAGE.DETAIL）。
        sb_dir = self.fixture.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        (sb_dir / "PAGE.ORDER_FORM.yaml").write_text(json.dumps({
            "schema_version": 1, "document_type": "screen-blueprint",
            "blueprint_sha256": BASELINE_SHA,
            "page": {"id": "PAGE.ORDER_FORM", "template": {"id": "PAGE.FORM"},
                     "regions": [{"id": "REGION.CONTENT"}], "states": ["ready"],
                     "actions": [], "api_requirements": []},
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        forms = docs["outputs/frontend/10_planned/form-governance.yaml"]["forms"]
        self.assertEqual(len(forms), 1)
        self.assertEqual(forms[0]["id"], "FORM.ORDER_FORM")
        self.assertEqual(forms[0]["status"], "PROPOSED")

    def test_form_governance_skips_non_form_page(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X")  # PAGE.DETAIL，非表单页
        docs = self.module.compile_governance_factsources(self.fixture.root)
        forms = docs["outputs/frontend/10_planned/form-governance.yaml"]["forms"]
        self.assertEqual(forms, [])

    def test_grid_governance_scaffolds_seven_types(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        grids = docs["outputs/frontend/10_planned/grid-governance.yaml"]["grids"]
        self.assertEqual(len(grids), 7)
        by_type = {g["type"]: g for g in grids}
        self.assertTrue(by_type["EditableGrid"]["poc_required"])
        self.assertFalse(by_type["SimpleTable"]["poc_required"])

    # --- PR6: H5 default seed library ------------------------------------

    def test_h5_seed_included_when_vant_present(self) -> None:
        # A project marked as web+H5 gets both B端 and C端 seed components.
        self.fixture.write_frontend_targets(web=True, h5=True)
        docs = self.module.compile_governance_factsources(self.fixture.root)
        caps = {c.get("capability_id") for c in docs[
            "outputs/frontend/10_planned/component-registry.yaml"]["components"]}
        self.assertIn("CONTROL.BUTTON", caps)
        self.assertIn("H5.CONTROL.BUTTON", caps)

    def test_h5_seed_excluded_for_web_only(self) -> None:
        # A pure web project should not get H5-prefixed seed entries.
        self.fixture.write_frontend_targets(web=True, h5=False)
        docs = self.module.compile_governance_factsources(self.fixture.root)
        caps = {c.get("capability_id") for c in docs[
            "outputs/frontend/10_planned/component-registry.yaml"]["components"]}
        self.assertIn("CONTROL.BUTTON", caps)
        self.assertFalse(any(str(c).startswith("H5.") for c in caps))

    def test_h5_component_registry_validates(self) -> None:
        # The merged component-registry (web+H5) must pass schema validation.
        self.fixture.write_frontend_targets(web=True, h5=True)
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/component-registry.yaml"]
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        vspec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR)
        vmod = importlib.util.module_from_spec(vspec)
        vspec.loader.exec_module(vmod)
        errors = vmod.validate_document("component-registry", reg, contracts)
        self.assertEqual(errors, [], f"validation failed: {errors}")

    def test_h5_vendor_api_ref_required(self) -> None:
        # H5 seed entries follow the same PR5 dual-path contract: vendor_ref entries
        # must carry a non-empty vendor_api_ref list.
        self.fixture.write_frontend_targets(web=True, h5=True)
        docs = self.module.compile_governance_factsources(self.fixture.root)
        for c in docs["outputs/frontend/10_planned/component-registry.yaml"]["components"]:
            if str(c.get("capability_id", "")).startswith("H5.") and c.get("spec_source") == "vendor_ref":
                self.assertIsInstance(c.get("vendor_api_ref"), list)
                self.assertTrue(c["vendor_api_ref"], c.get("capability_id"))

    def test_merge_preserving_keeps_human_components_with_h5_seed(self) -> None:
        # Human-added components survive re-prepare even when the H5 seed is injected.
        self.fixture.write_frontend_targets(web=True, h5=True)
        self.fixture.write_src()
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/component-registry.yaml"]
        reg["components"].append({
            "capability_id": "CONTROL.MASTER_DROPDOWN",
            "id": "MasterDropdown",
            "name_zh": "下拉",
            "category": "control",
            "spec_source": "vendor_ref",
            "vendor_api_ref": ["https://example.com/dropdown"],
            "stability": "stable",
            "anti_patterns": [],
        })
        self.fixture.governance_path("component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        second = self.module.compile_governance_factsources(self.fixture.root)
        caps = {c.get("capability_id") for c in second[
            "outputs/frontend/10_planned/component-registry.yaml"]["components"]}
        self.assertIn("CONTROL.MASTER_DROPDOWN", caps)
        self.assertIn("H5.CONTROL.BUTTON", caps)

    # --- missing upstream ------------------------------------------------

    def test_no_baseline_returns_empty_no_raise(self) -> None:
        self.fixture.baseline.unlink()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        self.assertEqual(docs, {})

    def test_missing_upstream_still_produces_valid_scaffolds(self) -> None:
        # baseline only - no process-interface, no package.json, no src/
        docs = self.module.compile_governance_factsources(self.fixture.root)
        # 14 governance factsources + 2 Phase-4 registries (data-model + field-semantic,
        # wired in so §6 is no longer a factsource-no-producer 缺陷) + 6 PR4 page-level
        # registries (bp-business-contract / test-fixture-plan / implementation-boundary-plan
        # / negative-constraint / issue-register / business-rule-registry) + 1 PR5
        # performance-budget (page-type differentiated budgets) + 1 PR1
        # observability-requirements + 1 PR2 security-requirements + 1 PR3
        # i18n-requirements + 1 PR4 a11y-requirements + 1 PR7 gap-checklist +
        # 2 readiness producers (decision-closure-register + runtime-capability-envelope)
        # + 1 permission-registry (from action.permission) + 4 more (route-registry /
        # ai-coding-forbidden-rules / form-governance / grid-governance).
        self.assertEqual(len(docs), 35)
        for path, doc in docs.items():
            self.assertEqual(doc["blueprint_sha256"], BASELINE_SHA)
        # PR1: observability-requirements scaffolds 6 shared rows when no screen-blueprints exist.
        obs = docs["outputs/frontend/10_planned/observability-requirements.yaml"]
        self.assertEqual(obs["document_type"], "observability-requirements")
        self.assertEqual(obs["protocol_sources"], [
            "universal:performance-protocol",
            "universal:monitoring-logging-protocol",
            "universal:analytics-protocol",
        ])
        self.assertEqual(len(obs["requirements"]), 6)
        categories = {r["category"] for r in obs["requirements"]}
        self.assertEqual(categories, {"logging", "metrics", "tracing", "rum", "alerting", "analytics"})
        # state-ownership empty (no process model), vendor empty (no package.json),
        # dependency-registry empty (no package.json) - all derived from absent inputs
        self.assertEqual(docs["outputs/frontend/10_planned/state-ownership-matrix.yaml"]["states"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/vendor-adapter-registry.yaml"]["libraries"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/dependency-registry.yaml"]["dependencies"], [])
        # §6 data-model empty (no api-requirement-registry / screen-blueprints yet)
        self.assertEqual(docs["outputs/frontend/10_planned/data-model-registry.yaml"]["models"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/field-semantic-registry.yaml"]["fields"], [])
        # PR4: page-level registries scaffold empty when no screen-blueprints /
        # api-requirement-registry / page-readiness-registry are present.
        self.assertEqual(docs["outputs/frontend/10_planned/bp-business-contract.yaml"]["contracts"], [])
        # PR4 a11y: when no screen-blueprints / api-requirement-registry are present,
        # a11y-requirements still scaffolds component + shared rows (12 dimensions each).
        a11y = docs["outputs/frontend/10_planned/a11y-requirements.yaml"]
        self.assertEqual(a11y["document_type"], "a11y-requirements")
        self.assertTrue(all(r["scope"] in ("component", "shared") for r in a11y["requirements"]))

        self.assertEqual(docs["outputs/frontend/10_planned/test-fixture-plan.yaml"]["fixtures"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/implementation-boundary-plan.yaml"]["boundaries"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/negative-constraint.yaml"]["constraints"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/issue-register.yaml"]["issues"], [])
        self.assertEqual(docs["outputs/frontend/10_planned/business-rule-registry.yaml"]["rules"], [])
        # PR5: performance-budget scaffolds default initial-load/route/runtime +
        # page-type budget templates (no screen-blueprints -> empty pages[]).
        pb = docs["outputs/frontend/10_planned/performance-budget.yaml"]
        self.assertEqual(pb["document_type"], "performance-budget")
        self.assertIn("js", pb["initial_load"])
        self.assertIn("first_contentful_paint", pb["runtime"])
        self.assertGreater(len(pb["page_type_budgets"]), 0)
        self.assertEqual(pb["pages"], [])

    # --- validation -----------------------------------------------------

    def test_documents_validate_against_document_contracts(self) -> None:
        self.fixture.write_process_interface()
        self.fixture.write_package_json()
        self.fixture.write_src()
        docs = self.module.compile_governance_factsources(self.fixture.root)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        # import validate_document from the validator module
        vspec = importlib.util.spec_from_file_location("validate_frontend_delivery", VALIDATOR)
        vmod = importlib.util.module_from_spec(vspec)
        vspec.loader.exec_module(vmod)
        for path, doc in docs.items():
            errors = vmod.validate_document(doc["document_type"], doc, contracts)
            self.assertEqual(errors, [], f"{path} failed validation: {errors}")

    # --- CLI: dry-run, confirm, byte-identity, exit codes ---------------

    def test_dry_run_writes_nothing(self) -> None:
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list((self.fixture.root / "outputs/frontend/10_planned").glob("*.yaml")))
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(len(payload["changes"]), 35)
        self.assertTrue(all(c["status"] == "added" for c in payload["changes"]))

    def test_confirm_writes_twenty_five_files(self) -> None:
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("component-selection-register.yaml", "architecture-constraints.yaml",
                     "state-ownership-matrix.yaml", "vendor-adapter-registry.yaml", "migration-ledger.yaml",
                     "api-error-mapping.yaml", "mock-contract.yaml", "formatter-registry.yaml",
                     "component-registry.yaml", "pattern-registry.yaml", "style-ownership-registry.yaml",
                     "request-classification.yaml", "http-client-policy.yaml", "dependency-registry.yaml",
                     "data-model-registry.yaml", "field-semantic-registry.yaml",
                     # PR4 page-level registries.
                     "bp-business-contract.yaml", "test-fixture-plan.yaml",
                     "implementation-boundary-plan.yaml", "negative-constraint.yaml",
                     "issue-register.yaml", "business-rule-registry.yaml",
                     # PR5 performance-budget.
                     "performance-budget.yaml",
                     # PR1 observability + PR2 security + PR3 i18n + PR4 a11y + PR7 gap.
                     "observability-requirements.yaml", "security-requirements.yaml", "i18n-requirements.yaml", "a11y-requirements.yaml",
                     "frontend-gap-checklist.yaml"):
            self.assertTrue(self.fixture.governance_path(name).is_file(), name)

    def test_confirm_is_byte_identical_and_preserves_mtime(self) -> None:
        _run_cli("--confirm", env_root=self.fixture.root)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.fixture.governance_path("").parent.glob("*.yaml")}
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(all(c["status"] == "unchanged" for c in payload["changes"]))
        after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.fixture.governance_path("").parent.glob("*.yaml")}
        self.assertEqual(before, after)

    def test_failure_exit_code_on_invalid_baseline(self) -> None:
        # baseline without blueprint.sha256 -> GovernanceError
        self.fixture.baseline.write_text(json.dumps({
            "schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"id": "BP-1"},
        }), encoding="utf-8")
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stderr)
        self.assertFalse(payload["ok"])
        # no partial output written
        self.assertFalse(self.fixture.governance_path("architecture-constraints.yaml").is_file())

    # --- closed loop with the planner gate -------------------------------

    def test_closed_loop_gate_fails_on_decision_not_on_missing_artifact(self) -> None:
        """After the producer runs, the gate no longer reports 'missing artifact';
        it reports the first unfilled human decision field.

        With the process-interface present, the producer derives state rows (with
        no owner). After producing all eight artifacts, the gate advances past the
        missing-artifact checks and past component_selection (empty -> no
        high-risk block), but now fails at architecture_constraints because the
        producer's TODO responsibility/public_api placeholders are explicitly
        blocked by the TODO-aware gate. This is the derive+scaffold contract: the
        missing-artifact gap is closed; only the decisions remain, and TODO
        placeholders must never pass implementation authorization.
        """
        ns = _load_gate_helpers()
        root = self.fixture.root
        self.fixture.write_process_interface()  # upstream states exist
        task_dir = root / "tasks/fe-task"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(json.dumps({
            "spec_binding": {"protocols": ["master:x-protocol"]},
            "frontend_planner": {"gate_status": "passed", "stage": "P2"},
        }), encoding="utf-8")
        # P1-5: P2 is a real authorization, re-granted over the current planned
        # state before each gate evaluation (see p2_authorization_fixtures).
        ns = _with_current_p2(ns, root)

        # Before producing: gate fails on the first missing factsource artifact.
        r = ns["_pomaster_eval_frontend_planner_gate"](root, task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "component_selection")

        # Produce the eight factsources (derives state rows from the process model).
        _run_cli("--confirm", env_root=root)

        # After producing: the eight artifacts exist + parse, so the gate advances
        # past component_selection (empty -> no high-risk block) and now fails at
        # architecture_constraints because TODO responsibility/public_api placeholders
        # are blocked (not merely presence-checked).
        r2 = ns["_pomaster_eval_frontend_planner_gate"](root, task_dir)
        self.assertFalse(r2["passed"], r2)
        self.assertEqual(r2["failed_check"], "architecture_constraints")
        self.assertIn("TODO", r2["reason"])

    def test_closed_loop_passes_when_decisions_filled(self) -> None:
        """Once the human fills the decision fields, the gate fully passes."""
        ns = _load_gate_helpers()
        root = self.fixture.root
        task_dir = root / "tasks/fe-task"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(json.dumps({
            "spec_binding": {"protocols": ["master:x-protocol"]},
            "frontend_planner": {"gate_status": "passed", "stage": "P2"},
        }), encoding="utf-8")
        # P1-5: P2 is a real authorization, re-granted over the current planned
        # state before each gate evaluation (see p2_authorization_fixtures).
        ns = _with_current_p2(ns, root)
        _run_cli("--confirm", env_root=root)
        # Fill every decision field the gate checks
        arch = self.fixture.governance_path("architecture-constraints.yaml")
        arch_doc = json.loads(arch.read_text(encoding="utf-8"))
        for layer in arch_doc["layers"]:
            layer["responsibility"] = "owns UI composition"
            layer["public_api"] = "@/shared/ui"
        arch.write_text(json.dumps(arch_doc), encoding="utf-8")
        aem = self.fixture.governance_path("api-error-mapping.yaml")
        aem.write_text(json.dumps({
            "document_type": "api-error-mapping", "schema_version": 1,
            "mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}],
        }), encoding="utf-8")
        mct = self.fixture.governance_path("mock-contract.yaml")
        mct.write_text(json.dumps({
            "document_type": "mock-contract", "schema_version": 1,
            "scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                           "contract_version": "v1", "status": "active"}],
        }), encoding="utf-8")
        frg = self.fixture.governance_path("formatter-registry.yaml")
        frg.write_text(json.dumps({
            "document_type": "formatter-registry", "schema_version": 1,
            "formatters": [{"category": "money", "policy_id": "money-formatter"}],
        }), encoding="utf-8")
        som = self.fixture.governance_path("state-ownership-matrix.yaml")
        som.write_text(json.dumps({
            "document_type": "state-ownership-matrix", "schema_version": 1,
            "states": [{"state_id": "S1", "category": "ui", "owner": "pages/x"}],
        }), encoding="utf-8")
        var = self.fixture.governance_path("vendor-adapter-registry.yaml")
        var.write_text(json.dumps({
            "document_type": "vendor-adapter-registry", "schema_version": 1,
            "libraries": [{"library": "ag-grid", "adapter_dir": "@/shared/grid", "direct_usage_in_business_pages": "forbidden"}],
        }), encoding="utf-8")
        # Fill the page-composition + style/API requirement decision fields the
        # gate now checks (Phase 4). The governance compiler already wrote the
        # 3 scaffold artifacts; overwrite style-ownership with real owners and
        # add the page-composition registries + screen-blueprint + api-requirement.
        sor = self.fixture.governance_path("style-ownership-registry.yaml")
        sor.write_text(json.dumps({
            "document_type": "style-ownership-registry", "schema_version": 1,
            "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
            "design_baseline": {"status": "confirmed", "baseline_source": "manual", "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""},
        }), encoding="utf-8")
        for _name, _body in (
            ("application-shell-registry.yaml", {"document_type": "application-shell-registry", "schema_version": 1, "shell_name": "master-shell", "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full", "owner": "AppLayout"}]}),
            ("page-template-registry.yaml", {"document_type": "page-template-registry", "schema_version": 1, "templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页", "regions": ["REGION.PAGE_HEADER"]}]}),
            ("page-anatomy-registry.yaml", {"document_type": "page-anatomy-registry", "schema_version": 1, "slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
            ("action-placement-registry.yaml", {"document_type": "action-placement-registry", "schema_version": 1, "actions": [{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
            ("navigation-transition-registry.yaml", {"document_type": "navigation-transition-registry", "schema_version": 1, "transitions": []}),
            ("api-requirement-registry.yaml", {"document_type": "api-requirement-registry", "schema_version": 1, "requirements": [{"id": "API_REQ.BUC_DETAIL.GET", "type": "query", "status": "PROPOSED", "source": {"page": "PAGE.BUC_DETAIL"}}]}),
        ):
            self.fixture.governance_path(_name).write_text(json.dumps(_body), encoding="utf-8")
        # screen_blueprint is NO LONGER a write-gate check (it moved to P2's
        # page-composition/page-spec gate). The gate must pass WITHOUT a
        # screen-blueprint here — proving the stale-denominator check is gone.
        r = ns["_pomaster_eval_frontend_planner_gate"](root, task_dir)
        self.assertTrue(r["passed"], r["reason"])


    # --- Readiness-dimension producers (PR-01) ---------------------------

    def test_decision_closure_register_derived_from_engineering_decisions(self) -> None:
        self.fixture.governance_path("05_engineering-decisions.yaml").write_text(
            json.dumps({
                "schema_version": 3,
                "document_type": "engineering-decision-log",
                "blueprint_sha256": BASELINE_SHA,
                "decisions": [
                    {"id": "DEC-1", "status": "accepted", "decision": "Use Vue 3", "reason": "team skill"},
                    {"id": "DEC-2", "status": "proposed", "decision": "Use Pinia", "reason": "state mgmt"},
                ],
            }), encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/decision-closure-register.yaml"]
        self.assertEqual(reg["document_type"], "decision-closure-register")
        by_id = {d["id"]: d for d in reg["decisions"]}
        self.assertEqual(by_id["DEC-1"]["status"], "APPROVED")
        self.assertEqual(by_id["DEC-2"]["status"], "PROPOSED")
        self.assertEqual(by_id["DEC-1"]["question"], "Use Vue 3")

    def test_decision_closure_register_empty_when_no_upstream(self) -> None:
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/decision-closure-register.yaml"]
        self.assertEqual(reg["document_type"], "decision-closure-register")
        self.assertEqual(reg["decisions"], [])

    def test_runtime_capability_envelope_derived_from_targets(self) -> None:
        self.fixture.write_package_json({"vue": "3.4.0", "antd": "6.5.3"})
        (self.fixture.root / "tsconfig.json").write_text("{}", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        envelope = docs["outputs/frontend/10_planned/runtime-capability-envelope.yaml"]
        self.assertEqual(envelope["document_type"], "runtime-capability-envelope")
        by_id = {c["id"]: c for c in envelope["capabilities"]}
        self.assertEqual(by_id["RUNTIME.WEB"]["status"], "APPROVED")
        self.assertEqual(by_id["RUNTIME.TYPESCRIPT"]["status"], "APPROVED")
        self.assertNotIn("RUNTIME.H5", by_id)

    def test_runtime_capability_envelope_includes_h5_when_detected(self) -> None:
        self.fixture.write_package_json({"vant": "4.9.24"})
        docs = self.module.compile_governance_factsources(self.fixture.root)
        envelope = docs["outputs/frontend/10_planned/runtime-capability-envelope.yaml"]
        by_id = {c["id"]: c for c in envelope["capabilities"]}
        self.assertIn("RUNTIME.H5", by_id)
        self.assertEqual(by_id["RUNTIME.H5"]["status"], "APPROVED")

    def test_component_selections_auto_populated_from_demand(self) -> None:
        self.fixture.write_process_interface()
        self.fixture.write_package_json({"antd": "6.5.3"})
        self.fixture.write_screen_blueprint(
            "PAGE.BUC_DETAIL",
            regions=[{"id": "REGION.CONTENT", "component": "CONTROL.BUTTON"}],
        )
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/component-selection-register.yaml"]
        selections = {s["capability_id"]: s for s in reg["component_selections"]}
        self.assertIn("CONTROL.BUTTON", selections)
        self.assertEqual(selections["CONTROL.BUTTON"]["status"], "APPROVED")  # default-library
        self.assertEqual(selections["CONTROL.BUTTON"]["category"], "control")
        demand_refs = {d["component_ref"] for d in reg["component_demand"]}
        self.assertIn("CONTROL.BUTTON", demand_refs)

    def test_component_selections_merge_preserves_human_status(self) -> None:
        self.fixture.write_process_interface()
        self.fixture.write_package_json({"antd": "6.5.3"})
        self.fixture.write_screen_blueprint(
            "PAGE.BUC_DETAIL",
            regions=[{"id": "REGION.CONTENT", "component": "CONTROL.BUTTON"}],
        )
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/component-selection-register.yaml"]
        for s in reg["component_selections"]:
            if s["capability_id"] == "CONTROL.BUTTON":
                s["status"] = "POC_PASSED"
                s["owner"] = "human@example.com"
        self.fixture.governance_path("component-selection-register.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        second = self.module.compile_governance_factsources(self.fixture.root)
        selections = {s["capability_id"]: s for s in second["outputs/frontend/10_planned/component-selection-register.yaml"]["component_selections"]}
        # Human-set status and owner survive re-prepare; no duplicate entry appears.
        self.assertEqual(selections["CONTROL.BUTTON"]["status"], "POC_PASSED")
        self.assertEqual(selections["CONTROL.BUTTON"]["owner"], "human@example.com")


    def test_component_registry_source_scan_derives_entries(self) -> None:
        self.fixture.write_src()  # creates src/app/pages/features/shared/entities
        # Create concrete component files under src/shared.
        grid_dir = self.fixture.root / "src/shared/grid"
        grid_dir.mkdir(parents=True, exist_ok=True)
        (grid_dir / "MasterColumnConfig.vue").write_text("<template></template>", encoding="utf-8")
        overlay_dir = self.fixture.root / "src/shared/overlay"
        overlay_dir.mkdir(parents=True, exist_ok=True)
        (overlay_dir / "MasterConfirm.vue").write_text("<template></template>", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/component-registry.yaml"]
        by_id = {c["capability_id"]: c for c in reg["components"]}
        self.assertIn("GRID.MASTER_COLUMN_CONFIG", by_id)
        self.assertEqual(by_id["GRID.MASTER_COLUMN_CONFIG"]["category"], "grid")
        self.assertEqual(by_id["GRID.MASTER_COLUMN_CONFIG"]["canonical_implementation"]["file"], "src/shared/grid/MasterColumnConfig.vue")
        self.assertIn("OVERLAY.MASTER_CONFIRM", by_id)

    def test_component_registry_source_scan_skips_utility_lib(self) -> None:
        # Utility modules under src/shared/lib (calc/http) are not UI components
        # and must not be derived into the registry as SYSTEM.* entries.
        self.fixture.write_src()
        for rel in ("src/shared/lib/calc/engine.ts", "src/shared/lib/http/config.ts"):
            path = self.fixture.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("export const x = 1;", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        caps = {c["capability_id"] for c in docs["outputs/frontend/10_planned/component-registry.yaml"]["components"]}
        self.assertNotIn("SYSTEM.ENGINE", caps)
        self.assertNotIn("SYSTEM.CONFIG", caps)

    def test_component_registry_source_scan_skips_tests_and_maps_category(self) -> None:
        ui_dir = self.fixture.root / "src/shared/ui/controls"
        ui_dir.mkdir(parents=True, exist_ok=True)
        (ui_dir / "MasterButton.vue").write_text("<template></template>", encoding="utf-8")
        (ui_dir / "MasterButton.spec.ts").write_text("describe('x', () => {})", encoding="utf-8")
        docs = self.module.compile_governance_factsources(self.fixture.root)
        reg = docs["outputs/frontend/10_planned/component-registry.yaml"]
        by_id = {c["capability_id"]: c for c in reg["components"]}
        self.assertIn("CONTROL.MASTER_BUTTON", by_id)
        self.assertNotIn("CONTROL.MASTER_BUTTON_SPEC", by_id)

    def test_component_registry_source_scan_merge_preserving(self) -> None:
        ui_dir = self.fixture.root / "src/shared/ui/controls"
        ui_dir.mkdir(parents=True, exist_ok=True)
        (ui_dir / "MasterButton.vue").write_text("<template></template>", encoding="utf-8")
        first = self.module.compile_governance_factsources(self.fixture.root)
        reg = first["outputs/frontend/10_planned/component-registry.yaml"]
        for c in reg["components"]:
            if c.get("capability_id") == "CONTROL.MASTER_BUTTON":
                c["owner"] = "human@example.com"
        self.fixture.governance_path("component-registry.yaml").write_text(
            json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        second = self.module.compile_governance_factsources(self.fixture.root)
        by_id = {c["capability_id"]: c for c in second["outputs/frontend/10_planned/component-registry.yaml"]["components"]}
        self.assertEqual(by_id["CONTROL.MASTER_BUTTON"]["owner"], "human@example.com")

    def test_component_registry_change_detail_reported(self) -> None:
        ui_dir = self.fixture.root / "src/shared/ui/controls"
        ui_dir.mkdir(parents=True, exist_ok=True)
        (ui_dir / "MasterButton.vue").write_text("<template></template>", encoding="utf-8")
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        change = next((c for c in payload["changes"] if c["path"] == "outputs/frontend/10_planned/component-registry.yaml"), None)
        self.assertIsNotNone(change)
        self.assertIn("detail", change)
        self.assertIn("added", change["detail"]["components"])
        self.assertIn("CONTROL.MASTER_BUTTON", change["detail"]["components"]["added_ids"])


if __name__ == "__main__":
    unittest.main()
