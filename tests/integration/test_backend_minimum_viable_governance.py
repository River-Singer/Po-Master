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
BACKEND_SCRIPT_ROOT = (
    PACKAGE_ROOT / "components" / "what-backend-coding-should-do" / "scripts"
)
GATE_SCRIPT_PATH = BACKEND_SCRIPT_ROOT / "evaluate_backend_gates.py"
OUTPUTS_SCRIPT_PATH = BACKEND_SCRIPT_ROOT / "manage_backend_outputs.py"

sys.dont_write_bytecode = True
sys.path.insert(0, str(BACKEND_SCRIPT_ROOT))

import evaluate_backend_gates as gate_eval  # noqa: E402
import manage_backend_lifecycle as lifecycle  # noqa: E402
import manage_backend_outputs as backend_outputs  # noqa: E402


class BackendMinimumViableGovernanceTests(unittest.TestCase):
    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def run_gate_cli(self, project: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, os.fspath(GATE_SCRIPT_PATH), "--project-root", os.fspath(project)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def fake_governance_runner(self, *_args: object, **_kwargs: object) -> dict[str, object]:
        return {
            "ok": True,
            "blocked": False,
            "changed": False,
            "dry_run": True,
            "provider": "backend-hard-spec",
            "provider_tree_sha256": "a" * 64,
            "changed_protocol_files": [],
        }

    def test_empty_project_blocks_all_gates(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        report = gate_eval.evaluate_backend_gates(project)

        self.assertFalse(report["ok"])
        self.assertEqual(["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7"], report["blocked_gates"])
        self.assertEqual([], report["passed_gates"])
        self.assertIn("outputs/backend/00_input/bp-baseline-reference.md", report["missing_artifacts"])
        self.assertTrue(any("B0" in g["id"] for g in report["gates"]))

    def test_gate_evaluator_cli_returns_valid_json(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        result = self.run_gate_cli(project)

        self.assertEqual(2, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7"], report["blocked_gates"])

    def test_init_removes_missing_artifacts_but_keeps_gates_blocked(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        plan = backend_outputs.initialize_outputs(project, confirm=True)
        created = [entry.relative_path for entry in plan if entry.action == "create"]
        self.assertTrue(created)

        report = gate_eval.evaluate_backend_gates(project)

        self.assertFalse(report["ok"])
        self.assertEqual([], report["missing_artifacts"])
        self.assertIn("B0", report["blocked_gates"])
        self.assertIn("B2", report["blocked_gates"])
        self.assertIn("B1", report["passed_gates"])
        self.assertTrue(any("B2 实施授权" in blocker for blocker in report["semantic_blockers"]))

    def test_filled_baseline_and_plans_pass_b0_through_b2(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        backend_outputs.initialize_outputs(project, confirm=True)

        # B0: provide a valid 64-hex sha256 in the BP baseline reference.
        bp_path = project / "outputs/backend/00_input/bp-baseline-reference.md"
        bp_text = bp_path.read_text(encoding="utf-8")
        bp_path.write_text(
            bp_text.replace("SHA-256：待填写", f"SHA-256：{'c' * 64}"),
            encoding="utf-8",
            newline="\n",
        )

        # B1/B2: remove placeholder status from all planned files by appending a meaningful sentence.
        planned_root = project / "outputs/backend/10_planned"
        for path in sorted(planned_root.rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            if "- 状态：planned" not in text:
                continue
            path.write_text(
                text.rstrip() + "\n\n本文件已完成计划内容。\n",
                encoding="utf-8",
                newline="\n",
            )

        # B2: mark the implementation authorization row as filled (all cells in the row).
        lifecycle_path = project / "outputs/backend/10_planned/00-lifecycle.md"
        lifecycle_text = lifecycle_path.read_text(encoding="utf-8")
        lifecycle_path.write_text(
            lifecycle_text.replace(
                "| B2 实施授权 | 待填写 | 用户授权且 hard-spec 已注入 | 待填写 |",
                "| B2 实施授权 | 已授权 | 用户授权且 hard-spec 已注入 | 任务已授权 |",
            ),
            encoding="utf-8",
            newline="\n",
        )

        report = gate_eval.evaluate_backend_gates(project)

        self.assertIn("B0", report["passed_gates"])
        self.assertIn("B1", report["passed_gates"])
        self.assertIn("B2", report["passed_gates"])
        self.assertIn("B3", report["blocked_gates"])
        self.assertIn("B7", report["blocked_gates"])
        self.assertFalse(report["ok"])

    def test_backend_prepare_is_blocked_until_b0_b2_are_ready(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "B0"):
            lifecycle.execute_backend_command(
                project,
                "prepare",
                "task-1",
                "base..head",
                governance_runner=self.fake_governance_runner,
            )

    def test_backend_status_includes_gate_report_even_when_blocked(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        result = lifecycle.execute_backend_command(
            project,
            "status",
            "task-1",
            "base..head",
            governance_runner=self.fake_governance_runner,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("backend", result["lane"])
        self.assertIn("backend_gates", result)
        self.assertIn("B0", result["backend_gates"]["blocked_gates"])

    def test_maintain_and_closeout_also_blocked_until_b0_b2_ready(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        for command in ("maintain", "closeout"):
            with self.subTest(command=command):
                with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "backend gate evaluation blocked"):
                    lifecycle.execute_backend_command(
                        project,
                        command,
                        "task-1",
                        "base..head",
                        governance_runner=self.fake_governance_runner,
                    )

    def test_closeout_blocked_by_b3_b7_when_b0_b2_pass(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        backend_outputs.initialize_outputs(project, confirm=True)

        bp_path = project / "outputs/backend/00_input/bp-baseline-reference.md"
        bp_text = bp_path.read_text(encoding="utf-8")
        bp_path.write_text(
            bp_text.replace("SHA-256：待填写", f"SHA-256：{'c' * 64}"),
            encoding="utf-8",
            newline="\n",
        )

        planned_root = project / "outputs/backend/10_planned"
        for path in sorted(planned_root.rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            if "- 状态：planned" not in text:
                continue
            path.write_text(
                text.rstrip() + "\n\n本文件已完成计划内容。\n",
                encoding="utf-8",
                newline="\n",
            )

        lifecycle_path = project / "outputs/backend/10_planned/00-lifecycle.md"
        lifecycle_text = lifecycle_path.read_text(encoding="utf-8")
        lifecycle_path.write_text(
            lifecycle_text.replace(
                "| B2 实施授权 | 待填写 | 用户授权且 hard-spec 已注入 | 待填写 |",
                "| B2 实施授权 | 已授权 | 用户授权且 hard-spec 已注入 | 任务已授权 |",
            ),
            encoding="utf-8",
            newline="\n",
        )

        with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "B3-B7"):
            lifecycle.execute_backend_command(
                project,
                "closeout",
                "task-1",
                "base..head",
                governance_runner=self.fake_governance_runner,
            )
