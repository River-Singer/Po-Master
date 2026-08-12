"""Per-failure-point regression tests for every staged-replace rollback site.

Each staged replacement in the package moves the prior target out of the way,
installs a staged copy, then validates.  There are four distinct failure points
and each one must leave the prior target byte-identical (or, when rollback
itself fails, must name the exact path the prior bytes were preserved at):

    1. moving the target aside (target -> backup) fails
    2. installing the staged copy (staged -> target) fails
    3. post-installation validation fails
    4. the rollback itself (backup -> target) fails

The regression these tests pin: cleanup code that *infers* "the target is the
staged copy I just installed" from ``target.exists()`` deletes the untouched
original when failure point 1 fires.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
BACKEND_SCRIPTS = PACKAGE_ROOT / "components/what-backend-coding-should-do/scripts"
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
LEGACY_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts"
sys.dont_write_bytecode = True
for candidate in (SCRIPTS, BACKEND_SCRIPTS, FRONTEND_SCRIPTS, LEGACY_SCRIPTS):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import publish_skill as publish_module  # noqa: E402
import sync_component as sync_module  # noqa: E402
import pomaster_transaction as transaction_module  # noqa: E402
import manage_backend_lifecycle as backend_module  # noqa: E402
import manage_frontend_lifecycle as frontend_module  # noqa: E402
import compile_frontend_anatomy as anatomy_module  # noqa: E402
import compile_frontend_backend_handoff as handoff_module  # noqa: E402
import scan_frontend_implementation as scan_module  # noqa: E402
import migrate_frontend_anatomy_v1 as migrate_module  # noqa: E402
import update_anatomy_sources as sources_module  # noqa: E402


def windows_error(winerror: int) -> OSError:
    """An OSError shaped like the WinError that triggered the real incident."""

    error = OSError(f"injected WinError {winerror}")
    error.winerror = winerror
    return error


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def build_precious_tree(root: Path) -> dict[str, bytes]:
    """A destination whose exact bytes the tool promises never to lose."""

    (root / "nested/deeper").mkdir(parents=True)
    (root / "PRECIOUS.txt").write_bytes(b"irreplaceable\r\nline two\n")
    (root / "nested/data.json").write_bytes(b'{"keep": true}\n')
    (root / "nested/deeper/binary.bin").write_bytes(bytes(range(256)))
    return tree_bytes(root)


def build_staged_tree(root: Path) -> None:
    root.mkdir()
    (root / "PRECIOUS.txt").write_bytes(b"replacement\n")


class PublishStagedReplaceRollbackTests(unittest.TestCase):
    """publish_skill._replace_destination, one test per failure point."""

    def fixture(self, parent: Path) -> tuple[Path, Path, dict[str, bytes]]:
        destination = parent / "pomaster"
        destination.mkdir()
        before = build_precious_tree(destination)
        staged = parent / ".pomaster.stage-test"
        build_staged_tree(staged)
        return destination, staged, before

    def test_move_aside_failure_keeps_the_original_bytes(self) -> None:
        """Failure point 1: destination -> backup fails, original is untouched."""

        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination, staged, before = self.fixture(parent)
            real_replace = publish_module.os.replace

            def replace_failing_to_move_aside(source, target):
                if Path(source) == destination:
                    raise windows_error(5)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_failing_to_move_aside),
                mock.patch.object(publish_module.time, "sleep"),
                self.assertRaises(OSError) as raised,
            ):
                publish_module._replace_destination(destination, staged, lambda: None)

            self.assertEqual(5, raised.exception.winerror)
            self.assertTrue(destination.is_dir(), "the untouched original destination was deleted")
            self.assertEqual(before, tree_bytes(destination))
            self.assertEqual([], list(parent.glob(".pomaster.backup-*")))

    def test_staged_install_failure_keeps_the_original_bytes(self) -> None:
        """Failure point 2: staged -> destination fails, original is restored."""

        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination, staged, before = self.fixture(parent)
            real_replace = publish_module.os.replace

            def replace_failing_to_install(source, target):
                if Path(source) == staged:
                    raise windows_error(5)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_failing_to_install),
                mock.patch.object(publish_module.time, "sleep"),
                self.assertRaises(OSError),
            ):
                publish_module._replace_destination(destination, staged, lambda: None)

            self.assertTrue(destination.is_dir())
            self.assertEqual(before, tree_bytes(destination))
            self.assertEqual([], list(parent.glob(".pomaster.backup-*")))

    def test_post_validation_failure_keeps_the_original_bytes(self) -> None:
        """Failure point 3: post_validate raises, original is restored."""

        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination, staged, before = self.fixture(parent)

            def failing_post_validate() -> None:
                raise RuntimeError("injected post-validation failure")

            with self.assertRaises(RuntimeError):
                publish_module._replace_destination(destination, staged, failing_post_validate)

            self.assertTrue(destination.is_dir())
            self.assertEqual(before, tree_bytes(destination))
            self.assertEqual([], list(parent.glob(".pomaster.backup-*")))

    def test_rollback_failure_names_the_surviving_backup(self) -> None:
        """Failure point 4: rollback fails, the error must locate the original."""

        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination, staged, before = self.fixture(parent)
            real_replace = publish_module.os.replace

            def replace_failing_to_roll_back(source, target):
                if Path(target) == destination and Path(source).name.startswith(".pomaster.backup-"):
                    raise windows_error(5)
                return real_replace(source, target)

            def failing_post_validate() -> None:
                raise RuntimeError("injected post-validation failure")

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_failing_to_roll_back),
                mock.patch.object(publish_module.time, "sleep"),
                self.assertRaises(RuntimeError) as raised,
            ):
                publish_module._replace_destination(destination, staged, failing_post_validate)

            backups = list(parent.glob(".pomaster.backup-*"))
            self.assertEqual(1, len(backups), "the original must be left on disk somewhere")
            self.assertEqual(before, tree_bytes(backups[0]))
            message = str(raised.exception)
            self.assertIn(str(backups[0].absolute()), message)
            self.assertIn("restore it manually", message)


class SyncComponentStagedReplaceRollbackTests(unittest.TestCase):
    """sync_component.transactional_replace_directory, one test per failure point."""

    def fixture(self, parent: Path) -> tuple[Path, Path, dict[str, bytes]]:
        target = parent / "original"
        target.mkdir()
        before = build_precious_tree(target)
        staged = parent / ".original.stage-test"
        build_staged_tree(staged)
        return target.resolve(), staged.resolve(), before

    def test_move_aside_failure_keeps_the_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            target, staged, before = self.fixture(parent)
            real_replace = sync_module.os.replace

            def replace_failing_to_move_aside(source, target_path):
                if Path(source) == target:
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(sync_module.os, "replace", side_effect=replace_failing_to_move_aside),
                self.assertRaises(OSError),
            ):
                sync_module.transactional_replace_directory(target, staged, lambda: None)

            self.assertTrue(target.is_dir(), "the untouched original zone was deleted")
            self.assertEqual(before, tree_bytes(target))
            self.assertEqual([], list(parent.glob(".original.backup-*")))

    def test_staged_install_failure_keeps_the_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            target, staged, before = self.fixture(parent)
            real_replace = sync_module.os.replace

            def replace_failing_to_install(source, target_path):
                if Path(source) == staged:
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(sync_module.os, "replace", side_effect=replace_failing_to_install),
                self.assertRaises(OSError),
            ):
                sync_module.transactional_replace_directory(target, staged, lambda: None)

            self.assertTrue(target.is_dir())
            self.assertEqual(before, tree_bytes(target))
            self.assertEqual([], list(parent.glob(".original.backup-*")))

    def test_metadata_commit_failure_keeps_the_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            target, staged, before = self.fixture(parent)

            def failing_commit() -> None:
                raise RuntimeError("injected metadata commit failure")

            with self.assertRaises(RuntimeError):
                sync_module.transactional_replace_directory(target, staged, failing_commit)

            self.assertTrue(target.is_dir())
            self.assertEqual(before, tree_bytes(target))
            self.assertEqual([], list(parent.glob(".original.backup-*")))

    def test_rollback_failure_names_the_surviving_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            target, staged, before = self.fixture(parent)
            real_replace = sync_module.os.replace

            def replace_failing_to_roll_back(source, target_path):
                if Path(target_path) == target and Path(source).name.startswith(".original.backup-"):
                    raise windows_error(5)
                return real_replace(source, target_path)

            def failing_commit() -> None:
                raise RuntimeError("injected metadata commit failure")

            with (
                mock.patch.object(sync_module.os, "replace", side_effect=replace_failing_to_roll_back),
                self.assertRaises(RuntimeError) as raised,
            ):
                sync_module.transactional_replace_directory(target, staged, failing_commit)

            backups = list(parent.glob(".original.backup-*"))
            self.assertEqual(1, len(backups), "the original must be left on disk somewhere")
            self.assertEqual(before, tree_bytes(backups[0]))
            message = str(raised.exception)
            self.assertIn(str(backups[0].absolute()), message)
            self.assertIn("restore it manually", message)


class JournalledCommitBackupTrackingTests(unittest.TestCase):
    """The journalled commits track the move-aside, not just the install.

    ``entry["replaced"]`` is only set after *both* the move-aside and the
    install succeed, so an install failure leaves the prior bytes parked in the
    backup root while the rollback loop skips the entry entirely: the target is
    left missing and the journal is still stamped ``rolled_back``.
    """

    @staticmethod
    def payload_stage(source) -> bool:
        return Path(source).name.endswith(".payload")

    def test_frontend_install_failure_restores_the_prior_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            relative = "outputs/frontend/20_verified/08_current-state.yaml"
            target = root / relative
            target.parent.mkdir(parents=True)
            target.write_bytes(b"prior state\r\n")
            real_replace = transaction_module.os.replace

            def replace_failing_to_install(source, target_path):
                if self.payload_stage(source):
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(transaction_module.os, "replace", side_effect=replace_failing_to_install),
                self.assertRaises(OSError),
            ):
                transaction_module.commit(
                    root,
                    task_id="rollback-audit",
                    review_range="base..head",
                    payloads={relative: b"replacement state\n"},
                    source_generation_sha256="0" * 64,
                )

            self.assertTrue(target.is_file(), "the prior target was left missing after a failed install")
            self.assertEqual(b"prior state\r\n", target.read_bytes())

    def test_backend_install_failure_restores_the_prior_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            relative = "outputs/backend/20_verified/08-current-state.yaml"
            target = root / relative
            target.parent.mkdir(parents=True)
            target.write_bytes(b"prior backend state\r\n")
            real_replace = backend_module.os.replace

            def replace_failing_to_install(source, target_path):
                if self.payload_stage(source):
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(backend_module.os, "replace", side_effect=replace_failing_to_install),
                self.assertRaises(OSError),
            ):
                backend_module.commit_backend(
                    root,
                    task_id="rollback-audit",
                    review_range="base..head",
                    payloads={relative: b"replacement backend state\n"},
                    source_generation_sha256="0" * 64,
                )

            self.assertTrue(target.is_file(), "the prior target was left missing after a failed install")
            self.assertEqual(b"prior backend state\r\n", target.read_bytes())


class BundleRollbackFailureTests(unittest.TestCase):
    """All four failure points for the multi-target bundles that back up per file.

    These sites track the move-aside in an explicit ``backups`` dict and the
    install in an explicit ``replaced`` list, so failure points 1 and 2 were
    already safe; the tests below pin that so a later "simplification" back to
    ``if target.exists()`` inference cannot pass.  Their real exposure was the
    ``finally`` block: it deleted every recorded backup unconditionally, so when
    the rollback ``os.replace(backup, target)`` raised, the surviving prior bytes
    were wiped by the cleanup that ran immediately afterwards -- and the first
    restore failure also aborted the restore of every later target.
    """

    MARKER = "restore it manually"
    FIRST = b'{"first": "original"}\n'
    SECOND = b'{"second": "original"}\n'

    def sites(self):
        """(label, module, setup) for each bundle site.

        ``setup(root)`` prepares the two prior targets and returns
        ``(target_dir, first, second, invoke)``.
        """

        def plain(module, call):
            def setup(root: Path):
                first = root / "first.yaml"
                second = root / "second.yaml"
                first.write_bytes(self.FIRST)
                second.write_bytes(self.SECOND)
                payloads = {first: b'{"first": "new"}\n', second: b'{"second": "new"}\n'}
                return root, first, second, lambda: call(root, payloads)

            return setup

        def scan_setup(root: Path):
            verified = root / scan_module.VERIFIED_ROOT
            verified.mkdir(parents=True)
            first = verified / "first.yaml"
            second = verified / "second.yaml"
            first.write_bytes(self.FIRST)
            second.write_bytes(self.SECOND)

            def invoke() -> None:
                scan_module.atomic_write_set(
                    root,
                    {"first.yaml": {"first": "new"}, "second.yaml": {"second": "new"}},
                    True,
                )

            return verified, first, second, invoke

        return (
            (
                "manage_frontend_lifecycle._atomic_write_many",
                frontend_module,
                plain(frontend_module, lambda root, payloads: frontend_module._atomic_write_many(payloads)),
            ),
            (
                "compile_frontend_anatomy.atomic_replace_bundle",
                anatomy_module,
                plain(
                    anatomy_module,
                    lambda root, payloads: anatomy_module.atomic_replace_bundle(
                        payloads, anatomy_target=root / "unrelated-anatomy.md"
                    ),
                ),
            ),
            (
                "compile_frontend_backend_handoff.atomic_replace_many",
                handoff_module,
                plain(handoff_module, lambda root, payloads: handoff_module.atomic_replace_many(payloads)),
            ),
            ("scan_frontend_implementation.atomic_write_set", scan_module, scan_setup),
        )

    def test_move_aside_failure_keeps_every_original(self) -> None:
        """Failure point 1: no target may be deleted when the move-aside fails."""

        for label, module, setup in self.sites():
            with self.subTest(site=label), tempfile.TemporaryDirectory() as temporary:
                target_dir, first, second, invoke = setup(Path(temporary).resolve())
                real_replace = module.os.replace

                def injected(source, target_path, _real=real_replace):
                    if Path(target_path).name.endswith(".backup"):
                        raise windows_error(5)
                    return _real(source, target_path)

                with mock.patch.object(module.os, "replace", side_effect=injected):
                    with self.assertRaises(Exception):
                        invoke()

                self.assertEqual(self.FIRST, first.read_bytes())
                self.assertEqual(self.SECOND, second.read_bytes())

    def test_install_failure_keeps_every_original(self) -> None:
        """Failure point 2: a failed install must restore, not strand, the prior bytes."""

        for label, module, setup in self.sites():
            with self.subTest(site=label), tempfile.TemporaryDirectory() as temporary:
                target_dir, first, second, invoke = setup(Path(temporary).resolve())
                real_replace = module.os.replace

                def injected(source, target_path, _second=second, _real=real_replace):
                    if Path(source).name.endswith(".stage") and Path(target_path) == _second:
                        raise windows_error(5)
                    return _real(source, target_path)

                with mock.patch.object(module.os, "replace", side_effect=injected):
                    with self.assertRaises(Exception):
                        invoke()

                self.assertEqual(self.FIRST, first.read_bytes())
                self.assertEqual(self.SECOND, second.read_bytes())

    def test_rollback_failure_preserves_and_names_every_backup(self) -> None:
        """Failure point 4: the cleanup must not delete the only surviving copy."""

        for label, module, setup in self.sites():
            with self.subTest(site=label), tempfile.TemporaryDirectory() as temporary:
                target_dir, first, second, invoke = setup(Path(temporary).resolve())
                real_replace = module.os.replace

                def injected(source, target_path, _second=second, _real=real_replace):
                    name = Path(source).name
                    if name.endswith(".stage") and Path(target_path) == _second:
                        raise windows_error(5)
                    if name.endswith(".backup"):
                        raise windows_error(5)
                    return _real(source, target_path)

                with mock.patch.object(module.os, "replace", side_effect=injected):
                    with self.assertRaises(Exception) as raised:
                        invoke()

                surviving = {path.read_bytes() for path in target_dir.iterdir() if path.is_file()}
                self.assertIn(self.FIRST, surviving, "the first target's prior bytes were deleted")
                self.assertIn(self.SECOND, surviving, "the second target's prior bytes were deleted")
                self.assertIn(self.MARKER, str(raised.exception))


class LegacyCutoverRollbackFailureTests(unittest.TestCase):
    """migrate_frontend_anatomy_v1._cutover keeps its backup root when rollback fails.

    The cutover tracks both installs explicitly, so failure points 1 and 2 are
    safe.  Its ``finally`` used to delete the whole backup root unconditionally,
    which wiped the prior Anatomy and the prior v1 tree whenever a restore
    raised.
    """

    def test_rollback_failure_preserves_and_names_the_backup_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project_root = Path(temporary).resolve()
            outputs = project_root / "outputs"
            outputs.mkdir()
            target_anatomy = outputs / "FRONTEND-ANATOMY.md"
            target_anatomy.write_bytes(b"prior anatomy\r\n")
            v1_root = outputs / "frontend-anatomy"
            v1_root.mkdir()
            (v1_root / "v1.yaml").write_bytes(b"prior v1\n")

            stage_root = project_root / ".stage"
            (stage_root / "outputs/frontend").mkdir(parents=True)
            (stage_root / "outputs/frontend/placeholder.yaml").write_bytes(b"staged\n")
            (stage_root / "outputs/FRONTEND-ANATOMY.md").write_bytes(b"staged anatomy\n")

            real_replace = migrate_module.os.replace

            def replace_failing_to_restore(source, target_path):
                text = str(source)
                if ".anatomy-v1-backup-" in text:
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(migrate_module.os, "replace", side_effect=replace_failing_to_restore),
                self.assertRaises(Exception) as raised,
            ):
                migrate_module._cutover(project_root, stage_root, v1_root)

            backup_roots = list(outputs.glob(".anatomy-v1-backup-*"))
            self.assertEqual(1, len(backup_roots), "the only copy of the prior bytes was deleted")
            surviving = {path.read_bytes() for path in backup_roots[0].rglob("*") if path.is_file()}
            self.assertIn(b"prior anatomy\r\n", surviving)
            self.assertIn(b"prior v1\n", surviving)
            message = str(raised.exception)
            self.assertIn(str(backup_roots[0].absolute()), message)
            self.assertIn("restore it manually", message)


class AnatomySourceDirectoryReplaceTests(unittest.TestCase):
    """update_anatomy_sources._atomic_replace_directory, all four failure points.

    This site already used explicit state for the deletion decision, so it never
    destroyed the original; what it lacked was a pointer when rollback failed.
    """

    def fixture(self, parent: Path) -> tuple[Path, Path, dict[str, bytes]]:
        destination = parent / "sources"
        destination.mkdir()
        before = build_precious_tree(destination)
        stage = parent / ".sources.stage"
        build_staged_tree(stage)
        return destination, stage, before

    def test_move_aside_failure_keeps_the_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            destination, stage, before = self.fixture(parent)
            real_replace = sources_module.os.replace

            def injected(source, target_path):
                if Path(source) == destination:
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(sources_module.os, "replace", side_effect=injected),
                self.assertRaises(OSError),
            ):
                sources_module._atomic_replace_directory(stage, destination)

            self.assertTrue(destination.is_dir())
            self.assertEqual(before, tree_bytes(destination))

    def test_install_failure_keeps_the_original_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            destination, stage, before = self.fixture(parent)
            real_replace = sources_module.os.replace

            def injected(source, target_path):
                if Path(source) == stage:
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(sources_module.os, "replace", side_effect=injected),
                self.assertRaises(OSError),
            ):
                sources_module._atomic_replace_directory(stage, destination)

            self.assertTrue(destination.is_dir())
            self.assertEqual(before, tree_bytes(destination))

    def test_rollback_failure_names_the_surviving_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            destination, stage, before = self.fixture(parent)
            real_replace = sources_module.os.replace

            def injected(source, target_path):
                if Path(source) == stage:
                    raise windows_error(5)
                if Path(source).name.startswith(".sources.rollback-"):
                    raise windows_error(5)
                return real_replace(source, target_path)

            with (
                mock.patch.object(sources_module.os, "replace", side_effect=injected),
                self.assertRaises(RuntimeError) as raised,
            ):
                sources_module._atomic_replace_directory(stage, destination)

            backups = list(parent.glob(".sources.rollback-*"))
            self.assertEqual(1, len(backups))
            self.assertEqual(before, tree_bytes(backups[0]))
            message = str(raised.exception)
            self.assertIn(str(backups[0].absolute()), message)
            self.assertIn("restore it manually", message)

    def test_success_path_removes_the_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            destination, stage, _ = self.fixture(parent)
            sources_module._atomic_replace_directory(stage, destination)
            self.assertEqual(b"replacement\n", (destination / "PRECIOUS.txt").read_bytes())
            self.assertEqual([], list(parent.glob(".sources.rollback-*")))


class PublishEndToEndStageCleanupTests(unittest.TestCase):
    """The publish() finally block may hide a stage leftover, never a backup.

    ``publish()`` swallows a stage-cleanup ``OSError`` while another exception is
    active.  Its scope is the staging directory only -- the backup is private to
    ``_replace_destination`` -- so a swallowed cleanup can leave a stage
    directory behind but can never hide or delete the prior destination.
    """

    def test_move_aside_failure_keeps_destination_even_when_stage_cleanup_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary).resolve()
            destination = parent / "pomaster"
            destination.mkdir()
            before = build_precious_tree(destination)
            real_replace = publish_module.os.replace
            real_rmtree = publish_module.shutil.rmtree

            def replace_failing_to_move_aside(source, target):
                if Path(source) == destination:
                    raise windows_error(5)
                return real_replace(source, target)

            def rmtree_failing_on_stage(path):
                if Path(path).name.startswith(".pomaster.stage-"):
                    raise windows_error(32)
                return real_rmtree(path)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_failing_to_move_aside),
                mock.patch.object(publish_module.shutil, "rmtree", side_effect=rmtree_failing_on_stage),
                mock.patch.object(publish_module.time, "sleep"),
                self.assertRaises(OSError) as raised,
            ):
                publish_module.publish(PACKAGE_ROOT, destination, True)

            # The original error survives the swallowed stage cleanup ...
            self.assertEqual(5, raised.exception.winerror)
            # ... the prior destination is byte-identical ...
            self.assertEqual(before, tree_bytes(destination))
            # ... no backup was created or hidden ...
            self.assertEqual([], list(parent.glob(".pomaster.backup-*")))
            # ... and the undeletable stage directory is what is left behind.
            self.assertEqual(1, len(list(parent.glob(".pomaster.stage-*"))))


if __name__ == "__main__":
    unittest.main()
