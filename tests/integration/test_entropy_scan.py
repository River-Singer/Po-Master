"""Integration tests for entropy_scan.py.

Verifies the entropy-audit skill's execution engine: it reads the overlay
baseline, scans source with regex heuristics, and on --confirm writes a Chinese
Markdown report plus machine-readable JSON under
outputs/skill-invocations/<timestamp>-entropy-audit/.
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
SCRIPT = PACKAGE_ROOT / "components/what-architect-should-do/skills/entropy-audit/scripts/entropy_scan.py"
BASELINE_REL = Path("outputs/frontend/10_planned/entropy-baseline.yaml")

DEFAULT_DIRS = {
    "src": "src",
    "pages": "src/pages",
    "widgets": "src/widgets",
    "features": "src/features",
    "shared": "src/shared",
    "entities": "src/entities",
    "adapters": "src/shared/adapters",
}


def _load_script():
    spec = importlib.util.spec_from_file_location("entropy_scan", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_cli(*args, env_root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--project-root", str(env_root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )


class _Fixture:
    """A minimal consumer project tree for entropy scan tests."""

    def __init__(self, tmp: Path):
        self.root = tmp
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)
        (tmp / "src/pages").mkdir(parents=True, exist_ok=True)

    def write_baseline(
        self,
        thresholds: dict[str, int] | None = None,
        directories: dict[str, str] | None = None,
        enabled: list[str] | None = None,
    ) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "entropy-baseline",
            "directories": directories or DEFAULT_DIRS,
            "thresholds": thresholds or {},
        }
        if enabled is not None:
            doc["enabled"] = enabled
        (self.root / BASELINE_REL).write_text(json.dumps(doc), encoding="utf-8")

    def write_source(self, rel_path: str, content: str) -> Path:
        p = self.root / rel_path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def write_component_selection(self, selections: list[dict]) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "component-selection-register",
            "component_selections": selections,
            "component_gaps": [],
        }
        (self.root / "outputs/frontend/10_planned/component-selection-register.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def write_vendor_registry(self, libraries: list[dict]) -> None:
        doc = {
            "schema_version": 1,
            "document_type": "vendor-adapter-registry",
            "libraries": libraries,
        }
        (self.root / "outputs/frontend/10_planned/vendor-adapter-registry.yaml").write_text(
            json.dumps(doc), encoding="utf-8"
        )

    def baseline_path(self) -> Path:
        return self.root / BASELINE_REL

    def invocation_dirs(self) -> list[Path]:
        return list((self.root / "outputs/skill-invocations").glob("*-entropy-audit"))


class EntropyScanCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_script()

    # --- dry-run / confirm ------------------------------------------------

    def test_dry_run_writes_nothing(self) -> None:
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["degraded"])
        self.assertEqual(self.fixture.invocation_dirs(), [])
        self.assertFalse(self.fixture.baseline_path().exists())

    def test_confirm_writes_report_files(self) -> None:
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        dirs = self.fixture.invocation_dirs()
        self.assertEqual(len(dirs), 1, dirs)
        invocation = dirs[0]
        self.assertTrue((invocation / "report.md").is_file())
        self.assertTrue((invocation / "report-data.json").is_file())

        data = json.loads((invocation / "report-data.json").read_text(encoding="utf-8"))
        self.assertFalse(data["degraded"])
        self.assertIn("metrics", data)
        self.assertIn("task.py governance-signal", data["signal_command"])
        self.assertIn('"<task>"', data["signal_command"])
        self.assertEqual("governance_degraded", data["signal"]["signal"])
        self.assertIs(False, data["signal"]["degraded"])
        self.assertEqual(["--degraded", "false"], data["signal"]["argv"][5:7])

        report = (invocation / "report.md").read_text(encoding="utf-8")
        self.assertIn("GOVERNANCE_HEALTHY", report)

    def test_confirm_is_byte_identical_and_preserves_mtime(self) -> None:
        _run_cli("--confirm", env_root=self.fixture.root)
        dirs = self.fixture.invocation_dirs()
        invocation = dirs[0]
        report = invocation / "report.md"
        data = invocation / "report-data.json"
        before_report = (report.read_bytes(), report.stat().st_mtime_ns)
        before_data = (data.read_bytes(), data.stat().st_mtime_ns)

        _run_cli("--confirm", env_root=self.fixture.root)
        after_report = (report.read_bytes(), report.stat().st_mtime_ns)
        after_data = (data.read_bytes(), data.stat().st_mtime_ns)
        self.assertEqual(before_report, after_report)
        self.assertEqual(before_data, after_data)

    # --- --init -----------------------------------------------------------

    def test_init_scaffolds_baseline(self) -> None:
        # Seed one measurable value so the baseline threshold is non-trivial.
        # Use a temporary high threshold so the pre-init scan is healthy.
        self.fixture.write_baseline(thresholds={
            "unregistered_components": 10,
            "duplicate_semantic_components": 10,
        })
        self.fixture.write_component_selection([
            {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control", "status": "UNASSESSED"},
            {"capability_id": "CONTROL.INPUT", "name_zh": "输入框", "category": "control", "status": "APPROVED"},
        ])
        result = _run_cli("--init", "--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.fixture.baseline_path().is_file())
        baseline = json.loads(self.fixture.baseline_path().read_text(encoding="utf-8"))
        self.assertEqual(baseline["document_type"], "entropy-baseline")
        self.assertIn("thresholds", baseline)
        self.assertIn("enabled", baseline)
        self.assertEqual(baseline["thresholds"].get("unregistered_components"), 1)
        self.assertEqual(baseline["thresholds"].get("duplicate_semantic_components"), 0)

    # --- threshold exceeded / healthy -------------------------------------

    def test_threshold_exceeded_produces_degraded(self) -> None:
        self.fixture.write_baseline(thresholds={"hardcoded_colors": 0})
        self.fixture.write_source(
            "src/pages/Widget.tsx",
            "export default function Widget() { return <div style={{ color: '#ff0000' }} />; }\n",
        )
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 2, result.stderr)  # degraded exit code
        payload = json.loads(result.stdout)
        self.assertTrue(payload["degraded"])
        exceeded = {m["name"] for m in payload["metrics"] if m["exceeded"]}
        self.assertIn("hardcoded_colors", exceeded)

        dirs = self.fixture.invocation_dirs()
        self.assertEqual(len(dirs), 1)
        report = (dirs[0] / "report.md").read_text(encoding="utf-8")
        self.assertIn("FRONTEND_GOVERNANCE_DEGRADED", report)
        self.assertIn("task.py governance-signal", report)
        self.assertIn("governance_degraded --degraded true", report)

    def test_healthy_case_does_not_degrade(self) -> None:
        # Empty source tree with zero thresholds should be healthy.
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["degraded"])
        dirs = self.fixture.invocation_dirs()
        report = (dirs[0] / "report.md").read_text(encoding="utf-8")
        self.assertIn("GOVERNANCE_HEALTHY", report)

    # --- verdict honesty (P-5) ---------------------------------------------

    def test_all_skipped_does_not_claim_healthy(self) -> None:
        # Every enabled metric is a governance-doc placeholder whose file is
        # absent, so nothing is actually evaluated. The verdict must not claim
        # health — but per the hybrid posture it also does not hard-block.
        self.fixture.write_baseline(enabled=[
            "unconfirmed_mock_fields",
            "unexpired_exceptions",
            "dead_references",
            "duplicate_query_keys",
        ])
        result = _run_cli("--confirm", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)  # reported, not blocked
        payload = json.loads(result.stdout)
        self.assertFalse(payload["degraded"])
        self.assertEqual(payload["verdict"], "GOVERNANCE_NOT_EVALUATED")
        self.assertEqual(payload["coverage"]["evaluated"], 0)
        dirs = self.fixture.invocation_dirs()
        report = (dirs[0] / "report.md").read_text(encoding="utf-8")
        self.assertIn("GOVERNANCE_NOT_EVALUATED", report)
        self.assertNotIn("## 总体判定: GOVERNANCE_HEALTHY", report)

    def test_enabled_subset_keeps_coverage_honest(self) -> None:
        # Enabling a single metric must surface as low coverage, not full health:
        # the denominator is the fixed default set, not the shrunken subset.
        self.fixture.write_baseline(enabled=["hardcoded_colors"], thresholds={"hardcoded_colors": 5})
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "GOVERNANCE_HEALTHY")
        self.assertEqual(payload["coverage"]["total"], len(self.module.DEFAULT_ENABLED))
        self.assertLessEqual(payload["coverage"]["evaluated"], 1)
        self.assertGreater(payload["coverage"]["not_enabled"], 0)
        self.assertIn("partial coverage", payload["signal"]["reason"])

    # --- metric coverage --------------------------------------------------

    def test_unregistered_and_duplicate_semantic_components(self) -> None:
        self.fixture.write_baseline(thresholds={
            "unregistered_components": 10,
            "duplicate_semantic_components": 10,
        })
        self.fixture.write_component_selection([
            {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control", "status": "UNASSESSED"},
            {"capability_id": "CONTROL.BUTTON", "name_zh": "按钮2", "category": "control", "status": "CANDIDATE"},
        ])
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["unregistered_components"]["value"], 1)
        self.assertEqual(by_name["duplicate_semantic_components"]["value"], 1)

    def test_multiple_http_and_state_libraries_from_package_json(self) -> None:
        self.fixture.write_baseline(thresholds={
            "multiple_http_clients": 5,
            "multiple_state_libraries": 5,
        })
        self.fixture.write_source(
            "package.json",
            json.dumps({
                "dependencies": {"axios": "1.0.0", "pinia": "2.0.0", "zustand": "4.0.0"},
            }),
        )
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["multiple_http_clients"]["value"], 1)
        self.assertEqual(by_name["multiple_state_libraries"]["value"], 2)

    def test_direct_vendor_imports_counted_outside_adapter(self) -> None:
        self.fixture.write_baseline(thresholds={"direct_vendor_imports": 10, "oversized_components": 10})
        self.fixture.write_vendor_registry([
            {"library": "ag-grid", "adapter_dir": "src/shared/grid", "direct_usage_in_business_pages": "forbidden"},
        ])
        self.fixture.write_source(
            "src/pages/List.vue",
            "import { AgGridVue } from 'ag-grid-vue3';\n",
        )
        self.fixture.write_source(
            "src/shared/grid/Adapter.vue",
            "import { AgGridVue } from 'ag-grid-vue3';\n",
        )
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["direct_vendor_imports"]["value"], 1)

    def test_oversized_and_important_metrics(self) -> None:
        self.fixture.write_baseline(thresholds={"oversized_components": 5, "important_count": 10, "native_control_violations": 10})
        # 6 lines -> oversized when threshold is 5
        self.fixture.write_source(
            "src/pages/Big.vue",
            "line1\nline2\nline3\nline4\nline5\nline6\n",
        )
        self.fixture.write_source(
            "src/pages/style.css",
            ".foo { color: red !important; }\n.bar { margin: 0 !important; }\n",
        )
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["oversized_components"]["value"], 1)
        self.assertEqual(by_name["important_count"]["value"], 2)

    def test_native_control_violations_and_timers(self) -> None:
        self.fixture.write_baseline(thresholds={
            "native_control_violations": 10,
            "uncleared_timers_listeners": 10,
            "oversized_components": 10,
        })
        self.fixture.write_source(
            "src/pages/Form.tsx",
            "export default function Form() {"
            "  setTimeout(() => {}, 1000);"
            "  return (<form><input type=\"text\" /><button>ok</button></form>);"
            "}\n",
        )
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["native_control_violations"]["value"], 2)
        self.assertEqual(by_name["uncleared_timers_listeners"]["value"], 1)

    def test_deep_imports_threshold(self) -> None:
        self.fixture.write_baseline(thresholds={"deep_imports": 0})
        self.fixture.write_source(
            "src/pages/Page.vue",
            "import A from '@/features/a/b/c/d';\nimport B from './x';\n",
        )
        result = _run_cli(env_root=self.fixture.root)
        self.assertEqual(result.returncode, 2, result.stderr)
        payload = json.loads(result.stdout)
        by_name = {m["name"]: m for m in payload["metrics"]}
        self.assertEqual(by_name["deep_imports"]["value"], 1)


if __name__ == "__main__":
    unittest.main()
