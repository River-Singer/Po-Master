"""Integration tests for compile_frontend_page_composition.py + compile_frontend_api_requirements.py.

Verifies the page-composition layer (log-20260731): six project-global registries
are scaffolded with canonical default content, one Screen Blueprint per planned
page is derived with states mapped from the process-task-interface, and the API
Requirement Registry is derived from Screen Blueprint actions. Both compilers
are byte-identical on re-run and validate against document-contracts.json.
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
PC_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_page_composition.py"
AR_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_api_requirements.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(script: Path, *args, env_root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, str(script), "--project-root", str(env_root), *args],
        capture_output=True, text=True, env=env,
    )


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2, "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha,
                          "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def write_process_interface(self, pages=None, states=None, transitions=None) -> None:
        doc = {
            "schema_version": 3, "document_type": "process-task-interface-model",
            "blueprint_sha256": BASELINE_SHA, "processes": [], "tasks": [],
            "pages": pages if pages is not None else [{"id": "PAGE.BUC_DETAIL"}],
            "scenes": [],
            "states": states if states is not None else [
                {"id": "UISTATE-idle", "page_id": "PAGE.BUC_DETAIL", "dimension": "request", "value": "idle"},
                {"id": "UISTATE-ready", "page_id": "PAGE.BUC_DETAIL", "dimension": "request", "value": "ready"},
            ],
            "transitions": transitions or [],
        }
        (self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml").write_text(
            json.dumps(doc), encoding="utf-8")

    def write_screen_blueprint(self, page_id: str, actions=None, states=None, navigation=None) -> None:
        sb_dir = self.root / "outputs/frontend/10_planned/screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        safe = page_id.replace("/", "-").replace(":", "-")
        doc = {
            "schema_version": 1, "document_type": "screen-blueprint", "blueprint_sha256": BASELINE_SHA,
            "page": {
                "id": page_id, "status": "APPROVED",
                "template": {"id": "PAGE.DETAIL"},
                "regions": [{"id": "REGION.PAGE_HEADER"}],
                "states": states or ["loading", "ready", "error"],
                "actions": actions or [],
                "api_requirements": [],
            },
        }
        if navigation is not None:
            doc["page"]["navigation"] = navigation
        (sb_dir / f"{safe}.yaml").write_text(json.dumps(doc), encoding="utf-8")


class PageCompositionCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("pc_test", PC_SCRIPT)

    def test_six_global_registries_scaffolded(self) -> None:
        self.fixture.write_process_interface()
        docs = self.module.compile_page_composition(self.fixture.root)
        for name in ("application-shell-registry", "page-template-registry",
                     "page-anatomy-registry", "action-placement-registry",
                     "navigation-transition-registry"):
            path = f"outputs/frontend/10_planned/{name}.yaml"
            self.assertIn(path, docs, name)
            self.assertEqual(docs[path]["document_type"], name)

    def test_screen_blueprint_derived_per_page_with_states(self) -> None:
        self.fixture.write_process_interface(
            pages=[{"id": "PAGE.A"}, {"id": "PAGE.B"}],
            states=[{"id": "S1", "page_id": "PAGE.A", "dimension": "request", "value": "idle"}],
        )
        docs = self.module.compile_page_composition(self.fixture.root)
        sb_a = docs["outputs/frontend/10_planned/screen-blueprints/PAGE.A.yaml"]
        self.assertEqual(sb_a["page"]["states"], ["idle"])
        self.assertIn("outputs/frontend/10_planned/screen-blueprints/PAGE.B.yaml", docs)
        # Template is TODO (human decision) - gate fail-closes on this
        self.assertTrue(sb_a["page"]["template"]["id"].startswith("TODO:"))

    def test_screen_blueprint_scaffold_includes_button_groups_and_modals(self) -> None:
        """PR-06/PR-07: scaffold emits empty button_groups and modals arrays."""
        self.fixture.write_process_interface()
        docs = self.module.compile_page_composition(self.fixture.root)
        sb = docs["outputs/frontend/10_planned/screen-blueprints/PAGE.BUC_DETAIL.yaml"]
        self.assertIn("button_groups", sb["page"])
        self.assertIn("modals", sb["page"])
        self.assertEqual(sb["page"]["button_groups"], [])
        self.assertEqual(sb["page"]["modals"], [])

    def test_navigation_transitions_derived_from_screen_blueprint_navigation(self) -> None:
        """PR-09: blueprint navigation.parent/back_action derives BACK transitions."""
        self.fixture.write_process_interface()
        self.fixture.write_screen_blueprint(
            "PAGE.BUC_DETAIL",
            navigation={
                "parent": "PAGE.ORDER_LIST",
                "back_action": {"id": "ACTION.BACK", "behavior": "restore-source-context"},
            },
        )
        docs = self.module.compile_page_composition(self.fixture.root)
        nav = docs["outputs/frontend/10_planned/navigation-transition-registry.yaml"]
        self.assertEqual(1, len(nav["transitions"]))
        transition = nav["transitions"][0]
        self.assertEqual("NAV.PAGE.BUC_DETAIL.BACK", transition["id"])
        self.assertEqual("PAGE.BUC_DETAIL", transition["from"])
        self.assertEqual("PAGE.ORDER_LIST", transition["to"])
        self.assertEqual("ACTION.BACK", transition["trigger"])
        self.assertEqual("restore-source-context", transition["back_behavior"])

    def test_navigation_transitions_fallback_to_process_model(self) -> None:
        """PR-09: when no blueprint navigation is declared, use process_model transitions."""
        self.fixture.write_process_interface(transitions=[
            {"id": "NAV.A_TO_B", "from": "PAGE.A", "to": "PAGE.B", "trigger": "ACTION.VIEW",
             "preserve": ["filters"]},
        ])
        docs = self.module.compile_page_composition(self.fixture.root)
        nav = docs["outputs/frontend/10_planned/navigation-transition-registry.yaml"]
        self.assertEqual(1, len(nav["transitions"]))
        self.assertEqual("NAV.A_TO_B", nav["transitions"][0]["id"])

    def test_byte_identical_rerun(self) -> None:
        self.fixture.write_process_interface()
        d1 = self.module.compile_page_composition(self.fixture.root)
        d2 = self.module.compile_page_composition(self.fixture.root)
        self.assertEqual(
            json.dumps(d1, sort_keys=True),
            json.dumps(d2, sort_keys=True),
        )

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        self.assertEqual(self.module.compile_page_composition(self.fixture.root), {})

    def test_cli_confirm_writes_files(self) -> None:
        self.fixture.write_process_interface()
        result = _run_cli(PC_SCRIPT, "--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        sb_dir = self.fixture.root / "outputs/frontend/10_planned/screen-blueprints"
        self.assertTrue((sb_dir / "PAGE.BUC_DETAIL.yaml").is_file())

    def test_documents_validate_against_contracts(self) -> None:
        self.fixture.write_process_interface()
        docs = self.module.compile_page_composition(self.fixture.root)
        vmod = _load_module("vmod_pc", VALIDATOR)
        contracts = json.loads((SCHEMA_ROOT / "document-contracts.json").read_text(encoding="utf-8"))
        for path, doc in docs.items():
            errors = vmod.validate_document(doc["document_type"], doc, contracts)
            self.assertEqual(errors, [], f"{path} failed: {errors}")


class ApiRequirementCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("ar_test", AR_SCRIPT)

    def test_requirements_derived_from_screen_blueprint_actions(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.BUC_DETAIL", actions=[
            {"action": "ACTION.VIEW_DETAIL"},
            {"action": "ACTION.EDIT"},
            {"action": "ACTION.EXPORT"},
        ])
        docs = self.module.compile_api_requirements(self.fixture.root)
        reqs = docs["outputs/frontend/10_planned/api-requirement-registry.yaml"]["requirements"]
        by_id = {r["id"]: r for r in reqs}
        self.assertEqual(by_id["API_REQ.BUC_DETAIL.VIEW_DETAIL"]["type"], "query")
        self.assertEqual(by_id["API_REQ.BUC_DETAIL.EDIT"]["type"], "command")
        self.assertEqual(by_id["API_REQ.BUC_DETAIL.EXPORT"]["type"], "file")
        # Command requirements must declare concurrency + idempotency
        self.assertTrue(by_id["API_REQ.BUC_DETAIL.EDIT"]["concurrency"]["required"])
        self.assertTrue(by_id["API_REQ.BUC_DETAIL.EDIT"]["idempotency"]["required"])

    def test_placeholder_when_no_actions(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", actions=[])
        docs = self.module.compile_api_requirements(self.fixture.root)
        reqs = docs["outputs/frontend/10_planned/api-requirement-registry.yaml"]["requirements"]
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["status"], "DRAFT")

    def test_byte_identical_rerun(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.CREATE"}])
        d1 = self.module.compile_api_requirements(self.fixture.root)
        d2 = self.module.compile_api_requirements(self.fixture.root)
        self.assertEqual(json.dumps(d1, sort_keys=True), json.dumps(d2, sort_keys=True))

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        self.assertEqual(self.module.compile_api_requirements(self.fixture.root), {})

    def test_cli_dry_run_writes_nothing(self) -> None:
        self.fixture.write_screen_blueprint("PAGE.X", actions=[{"action": "ACTION.VIEW"}])
        result = _run_cli(AR_SCRIPT, env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["dry_run"])
        self.assertFalse((self.fixture.root / "outputs/frontend/10_planned/api-requirement-registry.yaml").is_file())


if __name__ == "__main__":
    unittest.main()
