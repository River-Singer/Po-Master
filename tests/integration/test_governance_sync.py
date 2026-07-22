from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

import governance_sync as governance_module  # noqa: E402


class GovernanceSyncTests(unittest.TestCase):
    def make_project(self, root: Path) -> Path:
        project = root / "consumer"
        overlay = project / ".trellis/spec/frontend-project"
        overlay.mkdir(parents=True)
        (overlay / "project.md").write_bytes(b"project-overlay\r\n")
        return project

    def test_dry_run_writes_nothing_then_confirm_is_idempotent_and_preserves_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            overlay = project / ".trellis/spec/frontend-project/project.md"
            before = overlay.read_bytes()
            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / ".trellis/spec/frontend").exists())

            applied = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(applied["dry_run"])
            frontend = project / ".trellis/spec/frontend"
            expected = len(
                list((PACKAGE_ROOT / "components/frontend-hard-spec/assets/universal").glob("*.md"))
            )
            self.assertEqual(expected, len(list(frontend.glob("*.md"))))
            self.assertTrue((frontend / governance_module.BASELINE_STATE_NAME).is_file())
            self.assertEqual(before, overlay.read_bytes())

            state_mtime = (frontend / governance_module.BASELINE_STATE_NAME).stat().st_mtime_ns
            repeated = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(repeated["changed"])
            self.assertEqual(state_mtime, (frontend / governance_module.BASELINE_STATE_NAME).stat().st_mtime_ns)
            self.assertEqual(before, overlay.read_bytes())

    def test_local_baseline_drift_blocks_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            baseline = project / ".trellis/spec/frontend/01-development-checklist-protocol.md"
            baseline.write_bytes(b"local edit\n")
            result = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(result["ok"])
            self.assertTrue(result["blocked"])
            self.assertEqual(b"local edit\n", baseline.read_bytes())

    def test_manifest_failure_restores_pre_sync_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            with mock.patch.object(
                governance_module, "_write_bytes_atomic", side_effect=RuntimeError("injected failure")
            ):
                with self.assertRaises(RuntimeError):
                    governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse((project / ".trellis/spec/frontend").exists())
            self.assertFalse((project / ".trellis/spec/spec-manifest.jsonl").exists())

    def test_existing_untracked_baseline_with_different_bytes_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            frontend = project / ".trellis/spec/frontend"
            frontend.mkdir(parents=True)
            (frontend / "index.md").write_bytes(b"project-specific baseline\n")
            result = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertFalse(result["ok"])
            self.assertEqual(b"project-specific baseline\n", (frontend / "index.md").read_bytes())

    def test_native_trellis_task_context_curation_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            shutil.copytree(
                PACKAGE_ROOT.parent / ".trellis/scripts",
                project / ".trellis/scripts",
            )
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            task_dir = project / ".trellis/tasks/07-15-context-test"
            task_dir.mkdir(parents=True)
            inject = PACKAGE_ROOT / "components/frontend-hard-spec/scripts/inject.py"
            command = [
                sys.executable,
                str(inject),
                "--project-root",
                str(project),
                "--curate-task",
                ".trellis/tasks/07-15-context-test",
                "--protocol",
                "universal:data-model-protocol",
                "--context-mode",
                "both",
                "--confirm",
            ]

            first = subprocess.run(command, text=True, encoding="utf-8", capture_output=True)
            self.assertEqual(0, first.returncode, first.stderr or first.stdout)

            def entries(name: str) -> list[dict[str, str]]:
                return [
                    json.loads(line)
                    for line in (task_dir / name).read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]

            implement_before = entries("implement.jsonl")
            check_before = entries("check.jsonl")
            self.assertGreater(len(implement_before), 10)
            self.assertEqual(implement_before, check_before)
            self.assertTrue(
                any(item["file"].endswith("14-data-model-protocol.md") for item in implement_before)
            )

            second = subprocess.run(command, text=True, encoding="utf-8", capture_output=True)
            self.assertEqual(0, second.returncode, second.stderr or second.stdout)
            self.assertEqual(implement_before, entries("implement.jsonl"))
            self.assertEqual(check_before, entries("check.jsonl"))


if __name__ == "__main__":
    unittest.main()
