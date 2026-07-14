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
from hash_component_tree import collect_tree  # noqa: E402
from publish_skill import _replace_destination, publish  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
