"""Integration tests for architecture_ready.py.

Mirrors the _Fixture pattern from test_governance_factsources_compiler.py and
proves the Component Architecture Gate evaluator:
  - dry-run writes nothing and returns a JSON plan;
  - --confirm atomically writes report.md + report-data.json;
  - a fully-filled ready case passes all machine-decidable checks;
  - blocked cases surface failures for missing APPROVED and missing adapter_dir;
  - partial/undecidable items are reported as unknown.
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
SCRIPT = PACKAGE_ROOT / "components/what-architect-should-do/skills/architecture-advisor/scripts/architecture_ready.py"


class _Fixture:
    """A minimal consumer project tree with governance factsources."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.planned = tmp / "outputs/frontend/10_planned"
        self.planned.mkdir(parents=True, exist_ok=True)

    def write_register(self, selections: list[dict], gaps: list[dict] | None = None) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "component-selection-register",
            "component_selections": selections,
            "component_gaps": gaps if gaps is not None else [],
        }
        (self.planned / "component-selection-register.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def write_vendor(self, libraries: list[dict]) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "vendor-adapter-registry",
            "libraries": libraries,
        }
        (self.planned / "vendor-adapter-registry.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def write_architecture(self, layers: list[dict]) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "architecture-constraints",
            "architecture_name": "FSD",
            "layers": layers,
        }
        (self.planned / "architecture-constraints.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def write_state_ownership(self, states: list[dict]) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "state-ownership-matrix",
            "states": states,
        }
        (self.planned / "state-ownership-matrix.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def write_process_interface(self, pages: list[dict], states: list[dict]) -> None:
        doc = {
            "schema_version": 3,
            "document_type": "process-task-interface-model",
            "blueprint_sha256": "a" * 64,
            "processes": [],
            "tasks": [],
            "pages": pages,
            "states": states,
            "scenes": [],
            "transitions": [],
        }
        (self.planned / "02_process-task-interface.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def mkdir(self, rel: str) -> Path:
        target = self.root / rel
        target.mkdir(parents=True, exist_ok=True)
        return target


def _load_module():
    spec = importlib.util.spec_from_file_location("architecture_ready", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    # Python 3.14 dataclass introspection needs the module in sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(*args, env_root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--project-root", str(env_root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )


class ArchitectureReadyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))

    def _write_ready_factsources(self) -> None:
        self.fixture.write_process_interface(
            pages=[{"id": "PAGE.DETAIL"}],
            states=[{"id": "UISTATE-idle", "page_id": "PAGE.DETAIL", "dimension": "request", "value": "idle"}],
        )
        self.fixture.write_architecture([
            {"layer": "shared/ui", "responsibility": "global UI components", "public_api": "@/shared/ui"},
            {"layer": "pages", "responsibility": "page composition", "public_api": "@/pages"},
        ])
        self.fixture.write_state_ownership([
            {"state_id": "UISTATE-idle", "category": "server", "owner": "ServerCache"},
        ])
        self.fixture.write_register([
            {
                "capability_id": "CONTROL.BUTTON",
                "name_zh": "按钮",
                "category": "control",
                "status": "APPROVED",
                "canonical_implementation": "src/shared/ui/AppButton.vue",
            },
            {
                "capability_id": "DATA.EDITABLE_GRID",
                "name_zh": "可编辑网格",
                "category": "grid",
                "status": "APPROVED",
                "canonical_implementation": "src/shared/grid/MasterEditableGrid.vue",
            },
        ])
        self.fixture.write_vendor([
            {
                "library": "ag-grid",
                "version": "^33",
                "purpose": "grid",
                "adapter_dir": "src/shared/grid",
                "direct_usage_in_business_pages": "forbidden",
                "token_mapping": {"color": "--color-primary"},
            }
        ])
        self.fixture.mkdir("src/shared/grid")

    def test_dry_run_writes_nothing(self) -> None:
        self._write_ready_factsources()
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertFalse(list((self.fixture.root / "outputs/skill-invocations").glob("*")))

    def test_confirm_writes_report_files(self) -> None:
        self._write_ready_factsources()
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["dry_run"])
        out = self.fixture.root / payload["output_dir"]
        self.assertTrue((out / "report.md").is_file())
        self.assertTrue((out / "report-data.json").is_file())

        data = json.loads((out / "report-data.json").read_text(encoding="utf-8"))
        self.assertEqual(data["gate_status"], "needs_confirmation")
        self.assertIn("task.py governance-signal", data["signal_command"])
        self.assertIn('"<task>"', data["signal_command"])
        self.assertEqual("architecture_ready", data["signal"]["signal"])
        self.assertEqual("needs_confirmation", data["signal"]["state"])
        self.assertEqual(
            ["--state", "needs_confirmation"],
            data["signal"]["argv"][5:7],
        )

        md = (out / "report.md").read_text(encoding="utf-8")
        self.assertIn("组件架构门禁报告", md)
        self.assertIn("通过", md)

    def test_confirm_is_byte_idempotent(self) -> None:
        self._write_ready_factsources()
        _run_cli("--confirm", env_root=self.fixture.root)
        out_dirs = list((self.fixture.root / "outputs/skill-invocations").glob("*"))
        self.assertEqual(len(out_dirs), 1)
        before = {p.name: p.read_bytes() for p in out_dirs[0].glob("*")}
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        after = {p.name: p.read_bytes() for p in out_dirs[0].glob("*")}
        self.assertEqual(before, after)

    def test_unknown_checks_preserve_needs_confirmation_state(self) -> None:
        self._write_ready_factsources()
        module = _load_module()
        result = module.evaluate_architecture_gate(self.fixture.root)
        self.assertEqual(result["gate_status"], "needs_confirmation")
        self.assertEqual(result["failed_checks"], [])
        states = {r["item_id"]: r["state"] for r in result["gate_results"]}
        self.assertEqual(states["p0_registered"], "pass")
        self.assertEqual(states["all_approved"], "pass")
        self.assertEqual(states["high_risk_poc_done"], "pass")
        self.assertEqual(states["vendor_no_direct_usage"], "pass")
        self.assertEqual(states["vendor_adapter_created"], "pass")
        self.assertEqual(states["token_mapped"], "unknown")
        self.assertEqual(states["test_strategy_defined"], "unknown")
        self.assertEqual(states["automated_checks_enabled"], "unknown")

    def test_blocked_when_selection_not_approved(self) -> None:
        self._write_ready_factsources()
        self.fixture.write_register([
            {
                "capability_id": "DATA.EDITABLE_GRID",
                "name_zh": "可编辑网格",
                "category": "grid",
                "status": "CANDIDATE",
                "canonical_implementation": "src/shared/grid/MasterEditableGrid.vue",
            }
        ])
        self.fixture.write_vendor([
            {
                "library": "ag-grid",
                "version": "^33",
                "purpose": "grid",
                "adapter_dir": "src/shared/grid",
                "direct_usage_in_business_pages": "forbidden",
                "token_mapping": {},
            }
        ])
        self.fixture.mkdir("src/shared/grid")
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["gate_status"], "blocked")
        out = self.fixture.root / payload["output_dir"]
        data = json.loads((out / "report-data.json").read_text(encoding="utf-8"))
        self.assertIn("all_approved", data["failed_checks"])
        self.assertIn("high_risk_poc_done", data["failed_checks"])
        self.assertIn("blocked", data["signal_command"])

    def test_blocked_when_vendor_adapter_dir_missing(self) -> None:
        self._write_ready_factsources()
        self.fixture.write_vendor([
            {
                "library": "ag-grid",
                "version": "^33",
                "purpose": "grid",
                "adapter_dir": "src/shared/missing-grid",
                "direct_usage_in_business_pages": "forbidden",
                "token_mapping": {},
            }
        ])
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["gate_status"], "blocked")
        out = self.fixture.root / payload["output_dir"]
        data = json.loads((out / "report-data.json").read_text(encoding="utf-8"))
        self.assertIn("vendor_adapter_created", data["failed_checks"])

    def test_forbidden_output_dir_is_rejected(self) -> None:
        result = _run_cli(
            "--confirm", "--output-dir", ".trellis/spec/frontend/foo",
            env_root=self.fixture.root,
        )
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stderr)
        self.assertFalse(payload["ok"])
        self.assertIn("forbidden", payload["error"].lower())


if __name__ == "__main__":
    unittest.main()
