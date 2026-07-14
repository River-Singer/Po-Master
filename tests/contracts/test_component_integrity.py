from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

from validate_output_ownership import load_manifest, validate_ownership  # noqa: E402
from verify_directory_lock import verify_package  # noqa: E402


class ComponentIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest_path = PACKAGE_ROOT / "manifests" / "components.lock.yaml"
        self.manifest = load_manifest(self.manifest_path)

    def test_authoritative_package_and_recorded_sources_match(self) -> None:
        self.assertEqual([], verify_package(PACKAGE_ROOT, check_sources=True))

    def test_frozen_component_counts_and_external_hash(self) -> None:
        components = {item["component_id"]: item for item in self.manifest["components"]}
        frontend = components["frontend-hard-spec"]["content_locks"][0]
        bp_original, bp_external = components["what-bp-should-do"]["content_locks"]
        self.assertEqual((45, 116963), (frontend["file_count"], frontend["byte_count"]))
        self.assertEqual(22, bp_original["file_count"])
        self.assertEqual(1, bp_external["file_count"])
        external_file = PACKAGE_ROOT / bp_external["path"] / "log-20260710-02.md"
        self.assertEqual(
            "59e1d7c3f62da0789b2ea8ff2c69b97b1f4b1f2f95871b31a835413398f6dd05",
            hashlib.sha256(external_file.read_bytes()).hexdigest(),
        )

    def test_vendor_byte_mutation_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(PACKAGE_ROOT, candidate)
            readme = candidate / "components/frontend-hard-spec/README.md"
            readme.write_bytes(readme.read_bytes() + b"\nmutation")
            errors = verify_package(candidate)
            self.assertTrue(any("frontend-hard-spec/original changed: README.md" in error for error in errors), errors)

    def test_missing_locked_entry_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(PACKAGE_ROOT, candidate)
            (candidate / "adapters/frontend-hard-spec.md").unlink()
            errors = verify_package(candidate)
            self.assertTrue(any("missing required entry" in error for error in errors), errors)

    def test_active_writer_cannot_overlap_reserved_root(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        bp = next(item for item in manifest["components"] if item["component_id"] == "what-bp-should-do")
        bp["output_ownership"]["active_roots"] = ["outputs/frontend-anatomy/features"]
        errors = validate_ownership(manifest)
        self.assertTrue(any("output ownership overlap" in error for error in errors), errors)

    def test_placeholder_cannot_gain_active_writer_authority(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        backend = next(item for item in manifest["components"] if item["component_id"] == "backend-hard-spec")
        backend["output_ownership"]["active_roots"] = [".trellis/spec/backend"]
        errors = validate_ownership(manifest)
        self.assertTrue(any("placeholder backend-hard-spec cannot own active roots" in error for error in errors), errors)

    def test_manifest_is_json_compatible_yaml_for_stdlib_runtime(self) -> None:
        parsed = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual("pomaster", parsed["package_name"])

    def test_gitattributes_disables_vendor_text_normalization(self) -> None:
        rules = (PACKAGE_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            {
                "components/frontend-hard-spec/** -text",
                "components/what-bp-should-do/original/** -text",
                "components/what-bp-should-do/external/** -text",
            },
            set(rules),
        )


if __name__ == "__main__":
    unittest.main()
