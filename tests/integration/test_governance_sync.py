from __future__ import annotations

import json
import hashlib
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

    def make_backend_project(self, root: Path) -> tuple[Path, dict[Path, bytes]]:
        project = root / "consumer"
        protected = {
            project / ".trellis/spec/backend-project/project.md": b"project-backend\r\n",
            project / ".trellis/spec/guides/backend/manual.md": b"compiled-guide\r\n",
            project / "outputs/backend/evidence.txt": b"task-evidence\r\n",
            project / ".trellis/tasks/runtime/trace.txt": b"task-runtime\r\n",
            project / ".trellis/hooks/pre-dev.ps1": b"hook-runtime\r\n",
        }
        for path, payload in protected.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        return project, protected

    def backend_sync(self, project: Path, confirm: bool) -> dict[str, object]:
        return governance_module.governance_sync(
            PACKAGE_ROOT,
            project,
            confirm,
            provider="backend-hard-spec",
        )

    def test_dry_run_writes_nothing_then_confirm_is_idempotent_and_preserves_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            overlay = project / ".trellis/spec/frontend-project/project.md"
            before = overlay.read_bytes()
            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / ".trellis/spec/frontend").exists())
            self.assertTrue(
                governance_module.FRONTEND_META_FILES.issubset(
                    set(preview["changed_baseline_files"])
                )
            )
            self.assertTrue(
                all("\\" not in path for path in preview["changed_baseline_files"])
            )
            self.assertEqual([], preview["newly_tracked_files"])

            applied = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(applied["dry_run"])
            frontend = project / ".trellis/spec/frontend"
            expected = len(
                list((PACKAGE_ROOT / "components/frontend-hard-spec/assets/universal").glob("*.md"))
            )
            self.assertEqual(expected, len(list(frontend.glob("*.md"))))
            self.assertEqual(
                governance_module.FRONTEND_META_FILES,
                {
                    path.relative_to(frontend).as_posix()
                    for path in (frontend / "meta").glob("*.md")
                },
            )
            self.assertTrue((frontend / governance_module.BASELINE_STATE_NAME).is_file())
            state = json.loads(
                (frontend / governance_module.BASELINE_STATE_NAME).read_text(encoding="utf-8")
            )
            self.assertTrue(
                governance_module.FRONTEND_META_FILES.issubset(set(state["files"]))
            )
            self.assertEqual(before, overlay.read_bytes())

            state_mtime = (frontend / governance_module.BASELINE_STATE_NAME).stat().st_mtime_ns
            repeated = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(repeated["changed"])
            self.assertEqual([], repeated["changed_baseline_files"])
            self.assertEqual([], repeated["newly_tracked_files"])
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

    def test_legacy_state_absorbs_unchanged_meta_without_byte_change(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            state_path = frontend / governance_module.BASELINE_STATE_NAME
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for name in governance_module.FRONTEND_META_FILES:
                state["files"].pop(name)
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertTrue(preview["ok"])
            self.assertTrue(preview["changed"])
            self.assertEqual([], preview["changed_baseline_files"])
            self.assertEqual(
                sorted(governance_module.FRONTEND_META_FILES),
                preview["newly_tracked_files"],
            )

            applied = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertEqual([], applied["changed_baseline_files"])
            installed = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertTrue(
                governance_module.FRONTEND_META_FILES.issubset(set(installed["files"]))
            )
            repeated = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertFalse(repeated["changed"])
            self.assertEqual([], repeated["newly_tracked_files"])

    def test_legacy_state_blocks_locally_drifted_meta(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            state_path = frontend / governance_module.BASELINE_STATE_NAME
            state = json.loads(state_path.read_text(encoding="utf-8"))
            meta_name = "meta/lifecycle.md"
            state["files"].pop(meta_name)
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            meta_path = frontend / meta_name
            meta_path.write_text("local meta drift\n", encoding="utf-8")

            result = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(result["ok"])
            conflict = next(item for item in result["conflicts"] if item["path"] == meta_name)
            self.assertIn("no trusted last-installed state", conflict["reason"])
            self.assertEqual("local meta drift\n", meta_path.read_text(encoding="utf-8"))

    def test_missing_tracked_meta_blocks_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            meta_name = "meta/global-prohibitions.md"
            (frontend / meta_name).unlink()

            result = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(result["ok"])
            conflict = next(item for item in result["conflicts"] if item["path"] == meta_name)
            self.assertIn("differs from last-installed bytes", conflict["reason"])
            self.assertFalse((frontend / meta_name).exists())

    def test_untracked_nested_frontend_file_blocks_even_without_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            unexpected = project / ".trellis/spec/frontend/unexpected/nested.md"
            unexpected.parent.mkdir(parents=True)
            unexpected.write_text("local unmanaged file\n", encoding="utf-8")

            result = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertFalse(result["ok"])
            conflict = next(
                item for item in result["conflicts"]
                if item["path"] == "unexpected/nested.md"
            )
            self.assertIn("unexpected untracked", conflict["reason"])
            self.assertEqual("local unmanaged file\n", unexpected.read_text(encoding="utf-8"))

    def test_frontend_provider_shape_rejects_unexpected_nested_file(self) -> None:
        incoming = {
            "index.md": "index",
            "01-development-checklist-protocol.md": "protocol",
            **{name: name for name in governance_module.FRONTEND_META_FILES},
            "nested/extra.md": "unexpected",
        }
        with self.assertRaisesRegex(
            governance_module.GovernanceSyncError,
            "unexpected markdown files: nested/extra.md",
        ):
            governance_module._validate_frontend_baseline(incoming)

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

    def test_backend_recursive_sync_is_idempotent_and_preserves_foreign_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, protected = self.make_backend_project(Path(temporary))
            preview = self.backend_sync(project, False)
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / ".trellis/spec/backend").exists())

            applied = self.backend_sync(project, True)
            self.assertFalse(applied["dry_run"])
            backend = project / ".trellis/spec/backend"
            self.assertTrue((backend / "stacks/java/java-language-overlay.md").is_file())
            self.assertTrue((backend / ".provider-lock.json").is_file())
            state_path = backend / governance_module.BASELINE_STATE_NAME
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual("backend-hard-spec", state["provider"])
            self.assertEqual(".trellis/spec/backend", state["managed_root"])
            self.assertIn("stacks/java/java-language-overlay.md", state["files"])
            self.assertIn(".provider-lock.json", state["files"])
            provider_lock = json.loads(
                (backend / ".provider-lock.json").read_text(encoding="utf-8")
            )
            self.assertEqual("backend-hard-spec", provider_lock["provider"])
            self.assertEqual(62, len(provider_lock["files"]))
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

            state_mtime = state_path.stat().st_mtime_ns
            repeated = self.backend_sync(project, True)
            self.assertFalse(repeated["changed"])
            self.assertEqual(state_mtime, state_path.stat().st_mtime_ns)
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

    def test_backend_existing_unmanaged_tree_requires_migration_even_when_bytes_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, protected = self.make_backend_project(Path(temporary))
            backend = project / ".trellis/spec/backend"
            backend.mkdir(parents=True)
            incoming = (
                PACKAGE_ROOT
                / "components/backend-hard-spec/assets/universal/index.md"
            ).read_bytes()
            (backend / "index.md").write_bytes(incoming)

            result = self.backend_sync(project, True)

            self.assertFalse(result["ok"])
            self.assertTrue(result["blocked"])
            self.assertTrue(result["migration_required"])
            self.assertEqual(["index.md"], [item["path"] for item in result["existing_files"]])
            self.assertEqual(incoming, (backend / "index.md").read_bytes())
            self.assertFalse((backend / governance_module.BASELINE_STATE_NAME).exists())
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

    def test_backend_recursive_drift_untracked_and_removed_files_block(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, _ = self.make_backend_project(Path(temporary))
            self.backend_sync(project, True)
            backend = project / ".trellis/spec/backend"

            nested = backend / "stacks/java/java-language-overlay.md"
            nested.write_bytes(b"local nested edit\n")
            drift = self.backend_sync(project, True)
            self.assertFalse(drift["ok"])
            self.assertIn(
                "current project baseline differs",
                next(item for item in drift["conflicts"] if item["path"] == nested.relative_to(backend).as_posix())["reason"],
            )
            self.assertEqual(b"local nested edit\n", nested.read_bytes())

            self.backend_sync(project, False)
            state_path = backend / governance_module.BASELINE_STATE_NAME
            state = json.loads(state_path.read_text(encoding="utf-8"))
            nested.write_bytes(
                (
                    PACKAGE_ROOT
                    / "components/backend-hard-spec/assets/stacks/java/java-language-overlay.md"
                ).read_bytes()
            )
            foreign = backend / "local-project-rule.md"
            foreign.write_bytes(b"local rule\n")
            untracked = self.backend_sync(project, False)
            self.assertFalse(untracked["ok"])
            self.assertTrue(
                any(
                    item["path"] == "local-project-rule.md"
                    and "unexpected untracked" in item["reason"]
                    for item in untracked["conflicts"]
                )
            )

            foreign.unlink()
            obsolete = backend / "obsolete-provider-file.md"
            obsolete.write_bytes(b"old provider bytes\n")
            state["files"]["obsolete-provider-file.md"] = hashlib.sha256(
                obsolete.read_bytes()
            ).hexdigest()
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            removed = self.backend_sync(project, False)
            self.assertFalse(removed["ok"])
            self.assertTrue(
                any(
                    item["path"] == "obsolete-provider-file.md"
                    and "removed a previously managed file" in item["reason"]
                    for item in removed["conflicts"]
                )
            )

    def test_backend_post_write_verification_failure_rolls_back_target_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, protected = self.make_backend_project(Path(temporary))
            manifest = project / ".trellis/spec/spec-manifest.jsonl"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest_before = b'{"owner":"consumer"}\r\n'
            manifest.write_bytes(manifest_before)
            real_verify = governance_module._verify_backend_install
            calls = 0

            def fail_after_replacement(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise RuntimeError("injected backend post-write failure")
                return real_verify(*args, **kwargs)

            with mock.patch.object(
                governance_module,
                "_verify_backend_install",
                side_effect=fail_after_replacement,
            ):
                with self.assertRaises(RuntimeError):
                    self.backend_sync(project, True)

            self.assertFalse((project / ".trellis/spec/backend").exists())
            self.assertEqual(manifest_before, manifest.read_bytes())
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
