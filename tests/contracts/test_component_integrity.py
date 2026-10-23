from __future__ import annotations

import copy
import hashlib
import importlib.util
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
from verify_directory_lock import _verify_source, verify_package  # noqa: E402


class ComponentIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest_path = PACKAGE_ROOT / "manifests" / "components.lock.yaml"
        self.manifest = load_manifest(self.manifest_path)

    @unittest.skip(
        "check_sources=True re-reads absolute provenance_path directories outside po-master "
        "(D:/Vscode Documents/what-bp-should-do/**, doc/frontend-hard-spec-main/**). Those are "
        "historical development paths, not a CI contract — the vendored bytes under "
        "pomaster/components/**/original are the authoritative source-of-truth after any upgrade. "
        "test_vendor_byte_mutation_is_detected already guards vendored-zone integrity without "
        "reaching outside the package."
    )
    def test_authoritative_package_and_recorded_sources_match(self) -> None:
        self.assertEqual([], verify_package(PACKAGE_ROOT, check_sources=True))

    def test_check_sources_is_required_keyword_only(self) -> None:
        """反偷懒原则#3：check_sources 改 keyword-only 必填后，不传应 TypeError。"""
        with self.assertRaises(TypeError):
            verify_package(PACKAGE_ROOT)

    def test_locked_component_counts_and_external_hash(self) -> None:
        components = {item["component_id"]: item for item in self.manifest["components"]}
        frontend = components["frontend-hard-spec"]["content_locks"][0]
        backend = components["backend-hard-spec"]["content_locks"][0]
        bp_original, bp_external = components["what-bp-should-do"]["content_locks"]
        self.assertEqual(frontend["file_count"], len(frontend["files"]))
        self.assertGreater(frontend["file_count"], 40)
        self.assertGreater(frontend["byte_count"], 100_000)
        self.assertEqual(71, backend["file_count"])
        self.assertEqual(backend["file_count"], len(backend["files"]))
        self.assertEqual(139_728, backend["byte_count"])
        self.assertEqual(
            "06131e5758fdb261005fc057af436e9e4e0b17d405b27f2a5fe91cddde480c3e",
            backend["tree_sha256"],
        )
        self.assertEqual(
            ["README.md", "SKILL.md", "assets/**", "scripts/inject.py"],
            backend["source"]["include"],
        )
        self.assertEqual(bp_original["file_count"], len(bp_original["files"]))
        self.assertGreater(bp_original["file_count"], 22)
        bp_component = components["what-bp-should-do"]
        self.assertEqual("active", bp_component["status"])
        self.assertEqual("authoritative-package-source", bp_component["sync_policy"])
        self.assertEqual("package-internal-fork", bp_original["source"]["authority"])
        self.assertTrue(bp_original["source"]["provenance_path"].startswith("package://"))
        self.assertEqual([], _verify_source(bp_original, PACKAGE_ROOT))
        self.assertEqual(1, bp_external["file_count"])
        external_file = PACKAGE_ROOT / bp_external["path"] / "log-20260710-02.md"
        self.assertEqual(
            "59e1d7c3f62da0789b2ea8ff2c69b97b1f4b1f2f95871b31a835413398f6dd05",
            hashlib.sha256(external_file.read_bytes()).hexdigest(),
        )

    def test_frontend_universal_catalog_contract(self) -> None:
        provider = PACKAGE_ROOT / "components/frontend-hard-spec"
        script = provider / "scripts/inject.py"
        spec = importlib.util.spec_from_file_location("vendored_frontend_hard_spec_inject", script)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)

        assets = module.iter_assets()
        index_text = (provider / "assets/universal/index.md").read_text(encoding="utf-8")
        catalog = module.validate_catalog(assets, index_text)
        self.assertEqual(len(assets) - 1, len(catalog))
        # v14 removed the meta/ elaboration subdirectory; index.md carries the
        # map + baseline + task-append table, and universal protocols are flat.
        self.assertEqual(10, len(module.parse_baseline_ids(index_text)))

    def test_vendor_byte_mutation_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(PACKAGE_ROOT, candidate)
            readme = candidate / "components/frontend-hard-spec/README.md"
            readme.write_bytes(readme.read_bytes() + b"\nmutation")
            errors = verify_package(candidate, check_sources=False)
            self.assertTrue(any("frontend-hard-spec/original changed: README.md" in error for error in errors), errors)

    def test_missing_locked_entry_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(PACKAGE_ROOT, candidate)
            (candidate / "adapters/frontend-hard-spec.md").unlink()
            errors = verify_package(candidate, check_sources=False)
            self.assertTrue(any("missing required entry" in error for error in errors), errors)

    def test_directory_lock_text_is_rendered_from_controlled_children(self) -> None:
        """PM-LOCK-01: a corrupted lock text whose sha was updated alongside must not verify."""

        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(
                PACKAGE_ROOT,
                candidate,
                ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
            )
            lock_text = candidate / "manifests/directory-lock.txt"
            corrupted = lock_text.read_text(encoding="utf-8").replace("\r\n", "\n") + "   └─ forged-entry.md\n"
            lock_text.write_text(corrupted, encoding="utf-8")
            manifest_path = candidate / "manifests/components.lock.yaml"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["structure"]["canonical_tree_sha256"] = hashlib.sha256(corrupted.encode("utf-8")).hexdigest()
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            errors = verify_package(candidate, check_sources=False)

            self.assertTrue(
                any("is not the rendering of structure.controlled_children" in error for error in errors),
                errors,
            )
            self.assertFalse(any("tree differs from components.lock.yaml" in error for error in errors), errors)

    def test_committed_directory_lock_is_the_rendering(self) -> None:
        from verify_directory_lock import directory_lock_digest, render_directory_lock

        text = (PACKAGE_ROOT / "manifests/directory-lock.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertEqual(render_directory_lock(self.manifest), text)
        self.assertEqual(self.manifest["structure"]["canonical_tree_sha256"], directory_lock_digest(text))

    def test_render_is_deterministic_and_marks_optional_and_locked_entries(self) -> None:
        from verify_directory_lock import render_directory_lock

        text = render_directory_lock(self.manifest)
        self.assertEqual(text, render_directory_lock(copy.deepcopy(self.manifest)))
        self.assertIn("├─ .gitignore  (optional)\n", text)
        self.assertIn("frontend-hard-spec/  (content-locked)\n", text)
        self.assertIn("30_generated/  (optional)\n", text)
        self.assertIn("what-bp-should-do/\n", text)
        lines = text.splitlines()
        self.assertFalse(any(a == b for a, b in zip(lines, lines[1:])), "a line repeated as its own sibling")
        for rule in self.manifest["structure"]["controlled_children"]:
            for name in rule["allowed"]:
                self.assertIn(name, text, f"{rule['path']}/{name} missing from the rendering")

    def test_render_confirm_round_trips_a_controlled_children_change(self) -> None:
        from verify_directory_lock import render_lock_files

        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "pomaster"
            shutil.copytree(
                PACKAGE_ROOT,
                candidate,
                ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
            )
            manifest_path = candidate / "manifests/components.lock.yaml"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            scripts_rule = next(rule for rule in manifest["structure"]["controlled_children"] if rule["path"] == "scripts")
            scripts_rule["allowed"].append("future_tool.py")
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            self.assertTrue(
                any("is not the rendering" in error for error in verify_package(candidate, check_sources=False))
            )

            preview = render_lock_files(candidate, confirm=False)
            self.assertTrue(preview["dry_run"])
            self.assertTrue(preview["changed"])
            self.assertIn("future_tool.py  (optional)", preview["rendered"])
            written = render_lock_files(candidate, confirm=True)

            self.assertTrue(written["written"])
            self.assertEqual([], verify_package(candidate, check_sources=False))
            self.assertFalse(render_lock_files(candidate, confirm=True)["written"])

    def test_active_writer_cannot_overlap_reserved_root(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        bp = next(item for item in manifest["components"] if item["component_id"] == "what-bp-should-do")
        bp["output_ownership"]["active_roots"] = ["outputs/frontend-anatomy/features"]
        errors = validate_ownership(manifest)
        self.assertTrue(any("output ownership overlap" in error for error in errors), errors)

    def test_placeholder_cannot_gain_active_writer_authority(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        backend = next(item for item in manifest["components"] if item["component_id"] == "backend-hard-spec")
        backend["status"] = "placeholder"
        backend["output_ownership"]["active_roots"] = [".trellis/spec/backend"]
        errors = validate_ownership(manifest)
        self.assertTrue(any("placeholder backend-hard-spec cannot own active roots" in error for error in errors), errors)

    def test_backend_provider_and_lifecycle_are_active_with_exact_roots(self) -> None:
        components = {item["component_id"]: item for item in self.manifest["components"]}
        hard_spec = components["backend-hard-spec"]
        lifecycle = components["what-backend-coding-should-do"]
        self.assertEqual(23, self.manifest["structure_version"])
        self.assertEqual("vendored", hard_spec["status"])
        self.assertEqual([".trellis/spec/backend"], hard_spec["output_ownership"]["active_roots"])
        self.assertEqual("active", lifecycle["status"])
        self.assertEqual(
            [
                ".trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md",
                ".trellis/spec/guides/backend/BACKEND-ANATOMY.md",
                "outputs/backend",
                "outputs/handoffs/backend-to-bp",
                "outputs/handoffs/backend-to-frontend",
                "outputs/handoffs/backend-to-test",
            ],
            lifecycle["output_ownership"]["active_roots"],
        )
        self.assertEqual(
            [
                "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md",
                "outputs/BACKEND-ANATOMY.md",
                "outputs/backend-anatomy",
            ],
            lifecycle["output_ownership"]["migration_roots"],
        )
        self.assertEqual([], validate_ownership(self.manifest))

    def test_backend_provider_recorded_source_allowlist_matches(self) -> None:
        backend = next(
            item for item in self.manifest["components"] if item["component_id"] == "backend-hard-spec"
        )
        self.assertEqual([], _verify_source(backend["content_locks"][0]))

    def test_manifest_is_json_compatible_yaml_for_stdlib_runtime(self) -> None:
        parsed = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual("pomaster", parsed["package_name"])

    def test_gitattributes_disables_vendor_text_normalization(self) -> None:
        rules = (PACKAGE_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            {
                "components/frontend-hard-spec/** -text",
                "components/backend-hard-spec/** -text",
                "components/what-bp-should-do/original/** -text",
                "components/what-bp-should-do/external/** -text",
            },
            set(rules),
        )

    def test_nested_git_metadata_is_audited_but_not_part_of_the_package_lock(self) -> None:
        nested_git = PACKAGE_ROOT / ".git"
        self.assertTrue(nested_git.is_dir())
        self.assertEqual([], verify_package(PACKAGE_ROOT, check_sources=False))


if __name__ == "__main__":
    unittest.main()
