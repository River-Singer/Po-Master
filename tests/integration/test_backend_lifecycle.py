from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_ROOT = (
    PACKAGE_ROOT
    / "components"
    / "what-backend-coding-should-do"
    / "scripts"
)
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPT_ROOT))

import manage_backend_lifecycle as lifecycle  # noqa: E402
import migrate_backend_guides as migration  # noqa: E402
from backend_guide_contract import GUIDES, GuideContractError  # noqa: E402


def pending_provider_report(*_args: object, **_kwargs: object) -> dict[str, object]:
    return {
        "ok": True,
        "blocked": False,
        "changed": True,
        "dry_run": True,
        "provider": "backend-hard-spec",
        "provider_tree_sha256": "b" * 64,
        "changed_protocol_files": ["stacks/java/index.md"],
    }


class BackendLifecycleRegressionTests(unittest.TestCase):
    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def test_temporary_compile_cannot_hide_root_level_legacy_guide(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        legacy = project / "outputs/BACKEND-ANATOMY.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("legacy guide\n", encoding="utf-8")
        normalized_project = legacy.resolve().parents[1]

        with self.assertRaisesRegex(GuideContractError, "migration-only"):
            lifecycle._guide_candidate(
                normalized_project,
                "anatomy",
                {},
            )

        self.assertFalse((normalized_project / GUIDES["anatomy"].target).exists())

    def test_pending_provider_blocks_status_completion_and_closeout(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        payloads, metadata = lifecycle.plan_backend_command(
            project,
            "status",
            "task-1",
            "base..head",
            governance_runner=pending_provider_report,
        )

        self.assertEqual({}, payloads)
        self.assertEqual("blocked", metadata["provider_receipt"]["decision"])
        self.assertEqual("blocked", metadata["current_state"]["delivery_state"])
        self.assertTrue(
            any(
                "pending changes" in blocker
                for blocker in metadata["current_state"]["blockers"]
            ),
            metadata["current_state"],
        )
        with self.assertRaisesRegex(
            lifecycle.BackendLifecycleError,
            "confirmed backend prepare",
        ):
            lifecycle.plan_backend_command(
                project,
                "closeout",
                "task-1",
                "base..head",
                governance_runner=pending_provider_report,
            )

    def test_rollback_rejects_unsafe_archive_path_before_payload_read(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        manifest = project / migration.MANIFEST_PATH
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-guide-migration-archive",
                    "legacy_files": [
                        {
                            "legacy_path": "outputs/BACKEND-ANATOMY.md",
                            "archive_path": "../outside.md",
                            "sha256": "c" * 64,
                        }
                    ],
                    "canonical_guides": [],
                }
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(
            migration.BackendGuideMigrationError,
            "archive path does not match legacy path",
        ):
            migration.build_rollback_plan(project)

    def test_archive_path_rejects_link_before_read(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        relative = (
            f"{migration.ARCHIVE_ROOT}/legacy/"
            "outputs/BACKEND-ANATOMY.md"
        )
        target = project / relative
        path_type = type(project)

        with mock.patch.object(
            path_type,
            "is_symlink",
            autospec=True,
            return_value=True,
        ):
            with self.assertRaisesRegex(
                migration.BackendGuideMigrationError,
                "link or reparse point",
            ):
                migration._safe_archive_path(project, relative)

    def test_rollback_accepts_only_matching_in_root_archive_path(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        legacy_path = "outputs/BACKEND-ANATOMY.md"
        archive_path = (
            f"{migration.ARCHIVE_ROOT}/legacy/{legacy_path}"
        )
        payload = b"trusted legacy bytes\n"
        archive = project / archive_path
        archive.parent.mkdir(parents=True)
        archive.write_bytes(payload)
        manifest = project / migration.MANIFEST_PATH
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "document_type": "backend-guide-migration-archive",
                    "legacy_files": [
                        {
                            "legacy_path": legacy_path,
                            "archive_path": archive_path,
                            "sha256": hashlib.sha256(payload).hexdigest(),
                        }
                    ],
                    "canonical_guides": [],
                }
            ),
            encoding="utf-8",
        )

        plan = migration.build_rollback_plan(project)

        self.assertEqual(payload, plan["payloads"][legacy_path])


if __name__ == "__main__":
    unittest.main()
