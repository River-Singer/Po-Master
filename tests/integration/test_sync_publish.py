from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

import sync_component as sync_module  # noqa: E402
import publish_skill as publish_module  # noqa: E402
from hash_component_tree import collect_tree  # noqa: E402
from publish_skill import _replace_destination, publish  # noqa: E402


def windows_error(winerror: int) -> OSError:
    error = OSError(f"injected WinError {winerror}")
    error.winerror = winerror
    return error


def make_sync_fixture(root: Path) -> tuple[Path, Path, Path]:
    package = root / "package"
    target = package / "components/demo/original"
    target.mkdir(parents=True)
    (target / "value.txt").write_bytes(b"old\r\n")
    source = root / "source"
    source.mkdir()
    (source / "value.txt").write_bytes(b"new\n")
    manifest_path = package / "manifests/components.lock.yaml"
    manifest_path.parent.mkdir()
    current = collect_tree(target)
    manifest = {
        "components": [
            {
                "component_id": "demo",
                "status": "vendored",
                "content_locks": [
                    {
                        "zone": "original",
                        "path": "components/demo/original",
                        "source": {"kind": "directory", "runtime_dependency": False},
                        **{key: current[key] for key in ("file_count", "byte_count", "tree_sha256", "files")},
                    }
                ],
                "output_ownership": {"active_roots": [], "reserved_roots": []},
            }
        ]
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return package, manifest_path, source


class SyncAndPublishTests(unittest.TestCase):
    def test_sync_defaults_to_dry_run_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, manifest_path, source = make_sync_fixture(Path(temporary))
            manifest_before = manifest_path.read_bytes()
            target_file = package / "components/demo/original/value.txt"
            result = sync_module.sync_component(package, manifest_path, "demo", "original", source, False)
            self.assertTrue(result["dry_run"])
            self.assertEqual(b"old\r\n", target_file.read_bytes())
            self.assertEqual(manifest_before, manifest_path.read_bytes())

    def test_confirm_replaces_whole_zone_and_updates_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, manifest_path, source = make_sync_fixture(Path(temporary))
            result = sync_module.sync_component(package, manifest_path, "demo", "original", source, True)
            self.assertFalse(result["dry_run"])
            self.assertEqual(b"new\n", (package / "components/demo/original/value.txt").read_bytes())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            lock = manifest["components"][0]["content_locks"][0]
            self.assertEqual(collect_tree(source)["tree_sha256"], lock["tree_sha256"])

    def test_in_place_internal_fork_relock_preserves_portable_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, manifest_path, _ = make_sync_fixture(Path(temporary))
            target = package / "components/demo/original"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            lock = manifest["components"][0]["content_locks"][0]
            lock["source"] = {
                "kind": "directory",
                "provenance_path": "package://components/demo/original",
                "runtime_dependency": True,
                "authority": "package-internal-fork",
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            sync_module.sync_component(
                package,
                manifest_path,
                "demo",
                "original",
                target,
                True,
                source_revision="internal-v2",
            )

            updated = json.loads(manifest_path.read_text(encoding="utf-8"))
            updated_lock = updated["components"][0]["content_locks"][0]
            self.assertEqual("internal-v2", updated_lock["source_revision"])
            self.assertEqual(
                {
                    "kind": "directory",
                    "provenance_path": "package://components/demo/original",
                    "runtime_dependency": True,
                    "authority": "package-internal-fork",
                },
                updated_lock["source"],
            )

    def test_internal_relock_ignores_and_removes_ephemeral_python_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, manifest_path, _ = make_sync_fixture(Path(temporary))
            target = package / "components/demo/original"
            cache = target / "__pycache__/value.cpython-314.pyc"
            cache.parent.mkdir(parents=True)
            cache.write_bytes(b"ephemeral bytecode")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            lock = manifest["components"][0]["content_locks"][0]
            lock["ignore_ephemeral"] = True
            lock["source"] = {
                "kind": "directory",
                "provenance_path": "package://components/demo/original",
                "runtime_dependency": True,
                "authority": "package-internal-fork",
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            sync_module.sync_component(
                package,
                manifest_path,
                "demo",
                "original",
                target,
                True,
                source_revision="internal-no-cache",
            )

            updated = json.loads(manifest_path.read_text(encoding="utf-8"))
            updated_lock = updated["components"][0]["content_locks"][0]
            self.assertEqual(1, updated_lock["file_count"])
            self.assertFalse(cache.exists())

    def test_sync_metadata_failure_restores_old_zone_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, manifest_path, source = make_sync_fixture(Path(temporary))
            old_manifest = manifest_path.read_bytes()
            with mock.patch.object(sync_module, "_write_manifest_atomic", side_effect=RuntimeError("injected")):
                with self.assertRaises(RuntimeError):
                    sync_module.sync_component(package, manifest_path, "demo", "original", source, True)
            self.assertEqual(b"old\r\n", (package / "components/demo/original/value.txt").read_bytes())
            self.assertEqual(old_manifest, manifest_path.read_bytes())

    def test_publish_is_dry_run_then_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "consumer/.agents/skills/pomaster"
            preview = publish(PACKAGE_ROOT, destination, False)
            self.assertTrue(preview["dry_run"])
            self.assertFalse(destination.exists())
            result = publish(PACKAGE_ROOT, destination, True)
            self.assertTrue(result["already_current"])
            self.assertEqual(
                collect_tree(PACKAGE_ROOT, ignore_ephemeral=True)["tree_sha256"],
                collect_tree(destination, ignore_ephemeral=True)["tree_sha256"],
            )

    def test_verify_only_flags_pytest_cache_in_destination(self) -> None:
        """PM-REPO-03: a test cache inside the published copy fails verification and is cleaned by --confirm."""

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "consumer/.agents/skills/pomaster"
            publish(PACKAGE_ROOT, destination, True)
            cache = destination / ".pytest_cache/v/cache/lastfailed"
            cache.parent.mkdir(parents=True)
            cache.write_text("{}", encoding="utf-8")

            report = publish(PACKAGE_ROOT, destination, False, verify_only=True)
            self.assertFalse(report["ok"])
            self.assertTrue(report["already_current"], "the hash comparison alone cannot see the cache")
            self.assertEqual([".pytest_cache/"], report["ignored_artifacts_present"])

            repaired = publish(PACKAGE_ROOT, destination, True)
            self.assertEqual([".pytest_cache/"], repaired["removed_ignored_artifacts"])
            self.assertFalse((destination / ".pytest_cache").exists())
            self.assertTrue(publish(PACKAGE_ROOT, destination, False, verify_only=True)["ok"])

    def test_interpreter_caches_in_destination_are_advisory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "consumer/.agents/skills/pomaster"
            publish(PACKAGE_ROOT, destination, True)
            pyc = destination / "scripts/__pycache__/pomaster.cpython-314.pyc"
            pyc.parent.mkdir(parents=True)
            pyc.write_bytes(b"cache")

            report = publish(PACKAGE_ROOT, destination, False, verify_only=True)
            self.assertTrue(report["ok"])
            self.assertNotIn("ignored_artifacts_present", report)
            self.assertEqual(["scripts/__pycache__/"], report["ephemeral_artifacts_present"])

    def test_publish_never_copies_pytest_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "pomaster"
            shutil.copytree(
                PACKAGE_ROOT,
                source,
                ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
            )
            (source / ".pytest_cache/v/cache").mkdir(parents=True)
            (source / ".pytest_cache/v/cache/nodeids").write_text("[]", encoding="utf-8")
            (source / ".DS_Store").write_bytes(b"finder")
            destination = Path(temporary) / "consumer/.agents/skills/pomaster"

            result = publish(source, destination, True)

            self.assertTrue(result["ok"])
            self.assertFalse((destination / ".pytest_cache").exists())
            self.assertFalse((destination / ".DS_Store").exists())
            self.assertTrue(publish(source, destination, False, verify_only=True)["ok"])

    def test_publish_post_validation_failure_restores_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                _replace_destination(destination, staged, lambda: (_ for _ in ()).throw(RuntimeError("injected")))
            self.assertEqual("old", (destination / "sentinel.txt").read_text(encoding="utf-8"))

    def test_publish_replace_retries_first_windows_sharing_violation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_replace = publish_module.os.replace
            staged_replace_attempts = 0

            def replace_with_transient_lock(source, target):
                nonlocal staged_replace_attempts
                if Path(source) == staged and Path(target) == destination:
                    staged_replace_attempts += 1
                    if staged_replace_attempts == 1:
                        raise windows_error(32)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_with_transient_lock),
                mock.patch.object(publish_module.time, "sleep") as sleep,
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(2, staged_replace_attempts)
            sleep.assert_called_once_with(publish_module.WINDOWS_LOCK_RETRY_DELAYS[0])
            self.assertEqual("new", (destination / "sentinel.txt").read_text(encoding="utf-8"))

    def test_publish_cleanup_retries_first_windows_lock_violation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_rmtree = publish_module.shutil.rmtree
            cleanup_attempts = 0

            def rmtree_with_transient_lock(path):
                nonlocal cleanup_attempts
                if Path(path).name.startswith(".pomaster.backup-"):
                    cleanup_attempts += 1
                    if cleanup_attempts == 1:
                        raise windows_error(33)
                return real_rmtree(path)

            with (
                mock.patch.object(publish_module.shutil, "rmtree", side_effect=rmtree_with_transient_lock),
                mock.patch.object(publish_module.time, "sleep") as sleep,
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(2, cleanup_attempts)
            sleep.assert_called_once_with(publish_module.WINDOWS_LOCK_RETRY_DELAYS[0])
            self.assertEqual("new", (destination / "sentinel.txt").read_text(encoding="utf-8"))
            self.assertEqual([], list(parent.glob(".pomaster.backup-*")))

    def test_publish_permanent_windows_lock_failure_restores_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_replace = publish_module.os.replace
            staged_replace_attempts = 0

            def replace_with_permanent_lock(source, target):
                nonlocal staged_replace_attempts
                if Path(source) == staged and Path(target) == destination:
                    staged_replace_attempts += 1
                    raise windows_error(32)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_with_permanent_lock),
                mock.patch.object(publish_module.time, "sleep") as sleep,
                self.assertRaises(OSError),
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(len(publish_module.WINDOWS_LOCK_RETRY_DELAYS) + 1, staged_replace_attempts)
            self.assertEqual(
                [mock.call(delay) for delay in publish_module.WINDOWS_LOCK_RETRY_DELAYS],
                sleep.call_args_list,
            )
            self.assertEqual("old", (destination / "sentinel.txt").read_text(encoding="utf-8"))

    def test_publish_replace_retries_first_windows_access_denied(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_replace = publish_module.os.replace
            staged_replace_attempts = 0

            def replace_with_transient_access_denied(source, target):
                nonlocal staged_replace_attempts
                if Path(source) == staged and Path(target) == destination:
                    staged_replace_attempts += 1
                    if staged_replace_attempts == 1:
                        raise windows_error(5)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_with_transient_access_denied),
                mock.patch.object(publish_module.time, "sleep") as sleep,
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(2, staged_replace_attempts)
            sleep.assert_called_once_with(publish_module.WINDOWS_LOCK_RETRY_DELAYS[0])
            self.assertEqual("new", (destination / "sentinel.txt").read_text(encoding="utf-8"))

    def test_publish_permanent_windows_access_denied_restores_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_replace = publish_module.os.replace
            staged_replace_attempts = 0

            def replace_with_permanent_access_denied(source, target):
                nonlocal staged_replace_attempts
                if Path(source) == staged and Path(target) == destination:
                    staged_replace_attempts += 1
                    raise windows_error(5)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_with_permanent_access_denied),
                mock.patch.object(publish_module.time, "sleep") as sleep,
                self.assertRaises(OSError) as raised,
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(5, raised.exception.winerror)
            self.assertEqual(len(publish_module.WINDOWS_LOCK_RETRY_DELAYS) + 1, staged_replace_attempts)
            self.assertEqual(
                [mock.call(delay) for delay in publish_module.WINDOWS_LOCK_RETRY_DELAYS],
                sleep.call_args_list,
            )
            self.assertEqual("old", (destination / "sentinel.txt").read_text(encoding="utf-8"))

    def test_publish_non_retryable_os_error_is_not_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = parent / "pomaster"
            destination.mkdir()
            (destination / "sentinel.txt").write_text("old", encoding="utf-8")
            staged = parent / ".pomaster.stage-test"
            staged.mkdir()
            (staged / "sentinel.txt").write_text("new", encoding="utf-8")
            real_replace = publish_module.os.replace
            staged_replace_attempts = 0

            def replace_with_invalid_parameter(source, target):
                nonlocal staged_replace_attempts
                if Path(source) == staged and Path(target) == destination:
                    staged_replace_attempts += 1
                    raise windows_error(87)
                return real_replace(source, target)

            with (
                mock.patch.object(publish_module.os, "replace", side_effect=replace_with_invalid_parameter),
                mock.patch.object(publish_module.time, "sleep") as sleep,
                self.assertRaises(OSError),
            ):
                _replace_destination(destination, staged, lambda: None)

            self.assertEqual(1, staged_replace_attempts)
            sleep.assert_not_called()
            self.assertEqual("old", (destination / "sentinel.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
