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
    """Re-seeding is optional and non-locking.

    `.trellis/spec/{frontend,backend}/` are writable project spec directories:
    the provider seeds the universal protocol set, the project adds its own files
    alongside, and re-seeding refreshes only the provider files while preserving
    everything the project added.
    """

    def make_project(self, root: Path) -> Path:
        project = root / "consumer"
        guides = project / ".trellis/spec/guides/project"
        guides.mkdir(parents=True)
        (guides / "overview.md").write_bytes(b"project-guide\r\n")
        return project

    def make_backend_project(self, root: Path) -> tuple[Path, dict[Path, bytes]]:
        project = root / "consumer"
        protected = {
            project / ".trellis/spec/guides/project/backend.md": b"project-backend\r\n",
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

    def test_dry_run_writes_nothing_then_confirm_is_idempotent_and_preserves_guides(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            guide = project / ".trellis/spec/guides/project/overview.md"
            before = guide.read_bytes()
            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertTrue(preview["dry_run"])
            self.assertFalse((project / ".trellis/spec/frontend").exists())
            self.assertTrue(
                all("\\" not in path for path in preview["changed_protocol_files"])
            )
            self.assertEqual([], preview["preserved_project_files"])

            applied = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(applied["dry_run"])
            frontend = project / ".trellis/spec/frontend"
            expected = len(
                list((PACKAGE_ROOT / "components/frontend-hard-spec/assets/universal").glob("*.md"))
            )
            self.assertEqual(expected, len(list(frontend.glob("*.md"))))
            # Writable-spec model: no lock/state files are written.
            for name in governance_module.LEGACY_STATE_NAMES:
                self.assertFalse((frontend / name).exists())
            self.assertEqual(before, guide.read_bytes())

            repeated = governance_module.governance_sync(PACKAGE_ROOT, project, True)
            self.assertFalse(repeated["changed"])
            self.assertEqual([], repeated["changed_protocol_files"])
            self.assertEqual(before, guide.read_bytes())

    def test_seed_preserves_in_place_protocol_edits_and_project_files(self) -> None:
        """The project maintains its spec IN the numbered protocol files."""
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"

            # Project rules written IN place, plus an extra project file.
            protocol = frontend / "01-development-checklist-protocol.md"
            edited = protocol.read_bytes() + b"## project rule\n"
            protocol.write_bytes(edited)
            own = frontend / "domain/carline.md"
            own.parent.mkdir(parents=True)
            own.write_bytes(b"# carline facts\n")

            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertTrue(preview["ok"])
            self.assertFalse(preview["blocked"])
            # The edit is reported as preserved, NOT queued for overwrite.
            self.assertIn(
                "01-development-checklist-protocol.md",
                preview["project_edited_protocols"],
            )
            self.assertEqual([], preview["changed_protocol_files"])
            self.assertEqual(["domain/carline.md"], preview["preserved_project_files"])

            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            # In-place rules and project files both survive byte-for-byte.
            self.assertEqual(edited, protocol.read_bytes())
            self.assertEqual(b"# carline facts\n", own.read_bytes())

    def test_refresh_protocols_overwrites_only_when_requested(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            protocol = frontend / "01-development-checklist-protocol.md"
            protocol.write_bytes(b"local edit\n")

            applied = governance_module.governance_sync(
                PACKAGE_ROOT, project, True, refresh_protocols=True
            )

            self.assertTrue(applied["ok"])
            self.assertIn(
                "01-development-checklist-protocol.md", applied["written_files"]
            )
            self.assertNotEqual(b"local edit\n", protocol.read_bytes())

    def test_missing_protocol_is_seeded_without_touching_edited_ones(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            edited = frontend / "01-development-checklist-protocol.md"
            edited_bytes = edited.read_bytes() + b"## project rule\n"
            edited.write_bytes(edited_bytes)
            (frontend / "20-testing-protocol.md").unlink()

            applied = governance_module.governance_sync(PACKAGE_ROOT, project, True)

            self.assertEqual(["20-testing-protocol.md"], applied["written_files"])
            self.assertTrue((frontend / "20-testing-protocol.md").is_file())
            self.assertEqual(edited_bytes, edited.read_bytes())

    def test_preexisting_project_spec_dir_is_adopted_without_migration_block(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            frontend = project / ".trellis/spec/frontend"
            frontend.mkdir(parents=True)
            own = frontend / "index.md"
            own.write_bytes(b"project-specific spec\n")

            result = governance_module.governance_sync(PACKAGE_ROOT, project, True)

            self.assertTrue(result["ok"])
            self.assertFalse(result["blocked"])
            # index.md already exists, so it is preserved, not overwritten.
            self.assertEqual(b"project-specific spec\n", own.read_bytes())
            self.assertIn("index.md", result["project_edited_protocols"])

    def test_frontend_provider_shape_rejects_unexpected_nested_file(self) -> None:
        """The shape check guards the incoming provider catalog, not the project."""
        incoming = {
            "index.md": "index",
            "01-development-checklist-protocol.md": "protocol",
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
            self.assertFalse((project / ".trellis/spec/spec-manifest.jsonl").exists())

    def test_legacy_lock_and_state_files_are_cleaned_up_on_reseed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            frontend = project / ".trellis/spec/frontend"
            for name in governance_module.LEGACY_STATE_NAMES:
                (frontend / name).write_bytes(b"{}\n")

            preview = governance_module.governance_sync(PACKAGE_ROOT, project, False)
            self.assertEqual(
                sorted(governance_module.LEGACY_STATE_NAMES),
                sorted(preview["legacy_state_removed"]),
            )

            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            for name in governance_module.LEGACY_STATE_NAMES:
                self.assertFalse((frontend / name).exists())

    def test_native_trellis_task_context_curation_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            shutil.copytree(
                PACKAGE_ROOT.parent / ".trellis/scripts",
                project / ".trellis/scripts",
            )
            hook_root = project / ".claude/hooks"
            hook_root.mkdir(parents=True)
            for hook_name in ("session-start.py", "inject-subagent-context.py"):
                shutil.copy2(
                    PACKAGE_ROOT.parent / ".claude/hooks" / hook_name,
                    hook_root / hook_name,
                )
            installer = subprocess.run(
                [
                    sys.executable,
                    str(PACKAGE_ROOT / "scripts/install_spec_enforcement.py"),
                    "--project-root",
                    str(project),
                    "--confirm",
                ],
                text=True,
                encoding="utf-8",
                capture_output=True,
            )
            self.assertEqual(0, installer.returncode, installer.stderr or installer.stdout)
            governance_module.governance_sync(PACKAGE_ROOT, project, True)
            task_dir = project / ".trellis/tasks/07-15-context-test"
            task_dir.mkdir(parents=True)
            (task_dir / "task.json").write_text(
                json.dumps(
                    {
                        "id": "07-15-context-test",
                        "name": "context-test",
                        "status": "planning",
                    },
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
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
            binding_before = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))[
                "spec_binding"
            ]["protocols"]
            self.assertIn("master:data-model-protocol", binding_before)

            second = subprocess.run(command, text=True, encoding="utf-8", capture_output=True)
            self.assertEqual(0, second.returncode, second.stderr or second.stdout)
            self.assertEqual(implement_before, entries("implement.jsonl"))
            self.assertEqual(check_before, entries("check.jsonl"))
            self.assertEqual(
                binding_before,
                json.loads((task_dir / "task.json").read_text(encoding="utf-8"))["spec_binding"][
                    "protocols"
                ],
            )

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
            for name in governance_module.LEGACY_STATE_NAMES:
                self.assertFalse((backend / name).exists())
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

            repeated = self.backend_sync(project, True)
            self.assertFalse(repeated["changed"])
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

    def test_not_applicable_file_not_pending(self) -> None:
        """P2-10: a provider file the project declared not applicable is neither seeded nor pending."""
        import hashlib

        with tempfile.TemporaryDirectory() as temporary:
            project, _ = self.make_backend_project(Path(temporary))
            self.backend_sync(project, True)
            backend = project / ".trellis/spec/backend"
            relative = "stacks/java/java-language-overlay.md"
            provider_sha = hashlib.sha256((backend / relative).read_bytes()).hexdigest()
            (backend / relative).unlink()
            pending = self.backend_sync(project, False)
            self.assertTrue(pending["changed"])
            self.assertIn(relative, pending["seeded_missing_files"])

            ledger = project / "outputs/backend/00_input/provider-not-applicable.yaml"
            ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger.write_text(json.dumps({
                "schema_version": 1,
                "document_type": "provider-not-applicable-ledger",
                "entries": [{
                    "id": "PROVIDER-NA-JAVA-OVERLAY",
                    "kind": "provider_not_applicable",
                    "reason": "本项目后端为 Python，不使用 Java 语言覆盖层",
                    "actor": "backend-owner",
                    "last_anchor": {"path": relative, "provider_sha256": provider_sha},
                }],
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            current = self.backend_sync(project, False)
            self.assertFalse(current["changed"])
            self.assertNotIn(relative, current["seeded_missing_files"])
            self.assertEqual([relative], current["not_applicable_files"])
            applied = self.backend_sync(project, True)
            self.assertFalse((backend / relative).exists())
            self.assertEqual(current["installed_provider_sha256"], applied["installed_provider_sha256"])

            # The declaration binds the exact provider bytes: a stale sha is pending again.
            document = json.loads(ledger.read_text(encoding="utf-8"))
            document["entries"][0]["last_anchor"]["provider_sha256"] = "0" * 64
            ledger.write_text(json.dumps(document), encoding="utf-8")
            self.assertIn(relative, self.backend_sync(project, False)["seeded_missing_files"])

    def test_not_applicable_ledger_requires_reason(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, _ = self.make_backend_project(Path(temporary))
            ledger = project / "outputs/backend/00_input/provider-not-applicable.yaml"
            ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger.write_text(json.dumps({
                "schema_version": 1, "document_type": "provider-not-applicable-ledger",
                "entries": [{"id": "PROVIDER-NA-X", "kind": "provider_not_applicable", "reason": "TODO",
                             "actor": "backend-owner", "last_anchor": {"path": "x.md", "provider_sha256": "0" * 64}}],
            }), encoding="utf-8")
            with self.assertRaises(governance_module.GovernanceSyncError):
                self.backend_sync(project, False)

    def test_backend_existing_tree_is_adopted_without_migration_block(self) -> None:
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

            self.assertTrue(result["ok"])
            self.assertFalse(result["blocked"])
            self.assertEqual(incoming, (backend / "index.md").read_bytes())
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())

    def test_backend_seed_preserves_in_place_overlay_edits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, _ = self.make_backend_project(Path(temporary))
            self.backend_sync(project, True)
            backend = project / ".trellis/spec/backend"

            nested = backend / "stacks/java/java-language-overlay.md"
            edited = nested.read_bytes() + b"## project rule\n"
            nested.write_bytes(edited)
            own = backend / "local-project-rule.md"
            own.write_bytes(b"local rule\n")

            preview = self.backend_sync(project, False)
            self.assertTrue(preview["ok"])
            self.assertIn(
                "stacks/java/java-language-overlay.md",
                preview["project_edited_protocols"],
            )
            self.assertEqual([], preview["changed_protocol_files"])
            self.assertIn("local-project-rule.md", preview["preserved_project_files"])

            self.backend_sync(project, True)
            self.assertEqual(edited, nested.read_bytes())
            self.assertEqual(b"local rule\n", own.read_bytes())

    def test_post_write_verification_failure_restores_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, protected = self.make_backend_project(Path(temporary))
            manifest = project / ".trellis/spec/spec-manifest.jsonl"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest_before = b'{"owner":"consumer"}\r\n'
            manifest.write_bytes(manifest_before)

            with mock.patch.object(
                governance_module,
                "_managed_hashes",
                side_effect=RuntimeError("injected post-write failure"),
            ):
                with self.assertRaises(RuntimeError):
                    self.backend_sync(project, True)

            self.assertEqual(manifest_before, manifest.read_bytes())
            for path, payload in protected.items():
                self.assertEqual(payload, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
