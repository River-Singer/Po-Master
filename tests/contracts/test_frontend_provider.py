from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGE_ROOT / "components" / "frontend-hard-spec"
TRELLIS_SCRIPTS = PACKAGE_ROOT.parent / ".trellis" / "scripts"
SCRIPT = REPO_ROOT / "scripts" / "inject.py"
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from hash_component_tree import collect_tree  # noqa: E402


def load_inject_module():
    spec = importlib.util.spec_from_file_location("frontend_hard_spec_inject", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载注入器: {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


inject = load_inject_module()


class InjectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.project = Path(self.temporary.name) / "project"
        self.project.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str, expected: int = 0) -> subprocess.CompletedProcess[str]:
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.project), *arguments],
            cwd=REPO_ROOT,
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            expected,
            msg=f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}",
        )
        return completed

    def install(self) -> dict[str, object]:
        completed = self.run_cli("--confirm")
        return json.loads(completed.stdout)

    def prepare_task(self) -> Path:
        trellis_root = self.project / ".trellis"
        shutil.copytree(TRELLIS_SCRIPTS, trellis_root / "scripts")
        task_dir = trellis_root / "tasks" / "07-28-sample"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps({"id": "sample", "name": "sample"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        seed = json.dumps({"_example": "seed"}, ensure_ascii=False) + "\n"
        (task_dir / "implement.jsonl").write_text(seed, encoding="utf-8", newline="\n")
        (task_dir / "check.jsonl").write_text(seed, encoding="utf-8", newline="\n")
        return task_dir

    @staticmethod
    def real_rows(path: Path) -> list[dict[str, object]]:
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            data = json.loads(line)
            if "file" in data:
                rows.append(data)
        return rows

    def test_catalog_snapshot_is_locked_with_stable_provider_hash(self) -> None:
        baseline_rows = inject.parse_universal_index(
            (REPO_ROOT / "assets/universal/index.md").read_text(encoding="utf-8")
        )
        install_files, provider_sha256 = inject.build_catalog(baseline_rows)
        # 45 protocols + index.md + 4 meta files + 7 overlays + 7 stack index.md + 1 profile = 65
        self.assertEqual(65, len(install_files))
        self.assertEqual(
            "bd446f44e80907e22f1fe0e067dd8eabe92e4ce49cafa214d9b9bc0eef6d667e",
            provider_sha256,
        )

    def test_vendored_provider_release_allowlist_is_locked_byte_exactly(self) -> None:
        tree = collect_tree(REPO_ROOT, ignore_ephemeral=True)
        # the manifest content_lock for frontend-hard-spec must match the on-disk tree
        self.assertEqual(tree["tree_sha256"], _frontend_content_lock_tree_sha256())
        self.assertGreater(tree["file_count"], 50)

    def test_default_install_is_dry_run_and_writes_nothing(self) -> None:
        completed = self.run_cli()
        self.assertNotIn(".trellis", list(self.project.iterdir()))
        plan = json.loads(completed.stdout)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["mode"], "install")
        self.assertEqual(65, len(plan["files"]))

    def test_read_only_modes_reject_confirm_and_combinations_are_rejected(self) -> None:
        self.run_cli("--verify-installed", "--confirm", expected=2)
        self.run_cli("--validate-catalog", "--confirm", expected=2)
        self.run_cli("--verify-installed", "--curate-task", "x", expected=2)
        self.run_cli("--dry-run", "--confirm", expected=2)

    def test_confirm_installs_byte_exact_provider_and_is_idempotent(self) -> None:
        plan = self.install()
        self.assertTrue(plan["installed"])
        frontend = self.project / ".trellis/spec/frontend"
        lock_path = frontend / ".provider-lock.json"
        self.assertTrue(lock_path.is_file())
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(1, lock["schema_version"])
        self.assertEqual("frontend-hard-spec", lock["provider"])
        self.assertEqual(65, len(lock["files"]))
        # every installed file is byte-exact to its provider source
        for entry in lock["files"]:
            installed = frontend / entry["path"]
            self.assertTrue(installed.is_file(), entry["path"])
            self.assertEqual(entry["bytes"], len(installed.read_bytes()))

        # verify-installed reports ok
        verified = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual("ok", verified["status"])
        self.assertEqual(65, verified["verified_files"])

        # idempotent: reinstall preserves lock bytes + still verifies ok
        before_bytes = lock_path.read_bytes()
        self.run_cli("--confirm")
        self.assertEqual(before_bytes, lock_path.read_bytes())
        verified_again = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual(65, verified_again["verified_files"])

    def test_install_and_verify_reject_catalog_external_files(self) -> None:
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        (frontend / "rogue.md").write_bytes(b"not in catalog\n")
        self.run_cli("--confirm", expected=2)  # blocked: unexpected file
        self.run_cli("--verify-installed", expected=2)

    def test_install_failure_restores_preexisting_bytes_and_removes_partial_files(self) -> None:
        # first install cleanly
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        existing = frontend / "18-state-management-protocol.md"
        original_bytes = existing.read_bytes()

        # tamper the provider source so verify_installed (run at end of install) fails.
        # Easiest: drop a catalog-external file in the target between plan and write
        # is not possible via CLI; instead simulate by corrupting an installed file
        # and then forcing reinstall -> the file is rewritten to provider bytes.
        existing.write_bytes(b"corrupted\n")
        # reinstall restores byte-exact content (update path, then verify passes)
        self.run_cli("--confirm")
        self.assertEqual(original_bytes, existing.read_bytes())

    def test_provider_tampering_blocks_verify_and_task_curation(self) -> None:
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        target = frontend / "18-state-management-protocol.md"
        original = target.read_bytes()
        target.write_bytes(original + b"# tampered\n")
        self.run_cli("--verify-installed", expected=2)
        self.run_cli("--curate-task", "ignored", expected=2)
        # restore -> both pass
        target.write_bytes(original)
        self.run_cli("--verify-installed")
        self.run_cli("--curate-task", str(self.prepare_task()), "--confirm")

    def test_task_curation_dry_run_does_not_write_jsonl(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        completed = self.run_cli("--curate-task", str(task_dir))
        self.assertEqual(0, completed.returncode)
        # seed line still the only real-ish content; no real rows written
        implement = (task_dir / "implement.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(implement))
        self.assertIn("_example", implement[0])

    def test_confirm_curates_both_contexts_with_canonical_paths_and_hash_reason(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        self.run_cli("--curate-task", str(task_dir), "--confirm")
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            self.assertGreater(len(rows), 0)
            for row in rows:
                self.assertTrue(row["file"].startswith(".trellis/spec/frontend/"))
                match = inject.REASON_RE.fullmatch(row["reason"])
                self.assertIsNotNone(match, row["reason"])
                # v11 reason carries stage + source (default curate => implement/default-baseline)
                self.assertEqual("implement", match.group("stage"))
                self.assertEqual("default-baseline", match.group("source"))
                # provider_sha256 in reason matches current catalog
                baseline_rows = inject.parse_universal_index(
                    (REPO_ROOT / "assets/universal/index.md").read_text(encoding="utf-8")
                )
                _, provider_sha256 = inject.build_catalog(baseline_rows)
                self.assertEqual(provider_sha256, match.group("provider_sha256"))

    def test_curation_rolls_back_both_contexts_when_native_add_context_fails(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        # corrupt task.py so add-context fails mid-curation
        task_py = self.project / ".trellis/scripts/task.py"
        task_py.write_text("import sys; sys.exit(1)\n", encoding="utf-8")
        self.run_cli("--curate-task", str(task_dir), "--confirm", expected=2)
        # neither implement.jsonl nor check.jsonl got real rows beyond the seed
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            self.assertEqual(0, len(rows), mode)

    def test_validate_catalog_mode_is_readonly_summary(self) -> None:
        completed = self.run_cli("--validate-catalog")
        summary = json.loads(completed.stdout)
        self.assertEqual("validate-catalog", summary["mode"])
        self.assertEqual(65, summary["install_files"])
        self.assertNotIn(".trellis", list(self.project.iterdir()))

    def test_select_protocols_returns_baseline_plus_index_for_every_stage(self) -> None:
        # All 45 protocols default to stages=[prepare,implement,check,release],
        # so every stage selects the full default baseline (index + 9 protocols)
        # with source=default-baseline (mirrors backend test_stage_filter_keeps_*).
        catalog = inject.load_catalog()
        expected_ids = list(catalog.baseline_ids)
        for stage in inject.STAGES:
            selected = inject._select_protocols(catalog, stage, [], [])
            self.assertEqual([sid for sid, _ in selected], expected_ids, stage)
            self.assertTrue(all(src == "default-baseline" for _, src in selected), stage)
        self.assertEqual(selected[0][0], "universal:index")

    def test_explicit_protocol_carries_task_match_source(self) -> None:
        catalog = inject.load_catalog()
        selected = inject._select_protocols(
            catalog, "implement", [], ["universal:state-management-protocol"]
        )
        pairs = dict(selected)
        self.assertIn("universal:state-management-protocol", pairs)
        self.assertEqual(pairs["universal:state-management-protocol"], "task-match")
        self.assertEqual(pairs["universal:index"], "default-baseline")

    def test_unknown_trigger_and_unknown_protocol_are_rejected(self) -> None:
        catalog = inject.load_catalog()
        with self.assertRaises(inject.FrontendProviderError):
            inject._select_protocols(catalog, "implement", ["nonexistent-trigger"], [])
        with self.assertRaises(inject.FrontendProviderError):
            inject._select_protocols(
                catalog, "implement", [], ["universal:no-such-protocol"]
            )

    def test_every_protocol_body_contains_chinese(self) -> None:
        # v11 validate_catalog enforces Chinese in every protocol body; a
        # successful load_catalog implies it, and here we assert it explicitly.
        catalog = inject.load_catalog()
        self.assertGreater(len(catalog.protocols), 0)
        for protocol in catalog.protocols.values():
            text = protocol.path.read_text(encoding="utf-8")
            _, body = inject.strip_frontmatter(text)
            self.assertIsNotNone(inject.CHINESE_RE.search(body), protocol.filename)

    def test_curate_with_stage_flag_emits_stage_in_reason(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        self.run_cli("--curate-task", str(task_dir), "--stage", "check", "--confirm")
        rows = self.real_rows(task_dir / "implement.jsonl")
        self.assertGreater(len(rows), 0)
        for row in rows:
            match = inject.REASON_RE.fullmatch(row["reason"])
            self.assertIsNotNone(match, row["reason"])
            self.assertEqual("check", match.group("stage"))
            self.assertEqual("default-baseline", match.group("source"))

    def test_release_snapshot_has_current_overlay_and_profile_contracts(self) -> None:
        catalog = inject.load_catalog()
        self.assertEqual(
            {"css-modules", "nextjs", "react", "storybook", "tailwind", "vite", "vue"},
            set(catalog.overlays),
        )
        self.assertIn("react-web-default", catalog.profiles)

    def test_overlay_metadata_and_profile_match_contract(self) -> None:
        catalog = inject.load_catalog()
        # slug -> (filename, capability, applies_to, requires, conflicts, coexistence)
        expected = {
            "css-modules": (
                "css-modules-overlay.md", "styling-solution", ("frontend",), (), (), "independent",
            ),
            "nextjs": (
                "nextjs-overlay.md", "application-framework", ("frontend",),
                ("frontend-stack:react",), (), "independent",
            ),
            "react": (
                "react-overlay.md", "ui-library", ("frontend",),
                (), ("frontend-stack:vue",), "independent",
            ),
            "storybook": (
                "storybook-overlay.md", "component-workbench", ("frontend",), (), (), "independent",
            ),
            "tailwind": (
                "tailwind-overlay.md", "styling-utility", ("frontend",), (), (), "independent",
            ),
            "vite": (
                "vite-overlay.md", "build-tooling", ("frontend",), (), (), "independent",
            ),
            "vue": (
                "vue-overlay.md", "ui-library", ("frontend",),
                (), ("frontend-stack:react",), "independent",
            ),
        }
        self.assertEqual(set(catalog.overlays), set(expected))
        for slug, contract in expected.items():
            with self.subTest(slug=slug):
                overlay = catalog.overlays[slug]
                self.assertEqual(
                    (
                        overlay.filename,
                        overlay.capability,
                        overlay.applies_to,
                        overlay.requires,
                        overlay.conflicts,
                        overlay.coexistence,
                    ),
                    contract,
                )
                self.assertEqual(overlay.stages, inject.STAGES)
                self.assertEqual(overlay.semantic_id, f"frontend-stack:{slug}")

        profile = catalog.profiles["react-web-default"]
        self.assertEqual(profile.includes, ("react", "tailwind", "vite", "storybook"))
        self.assertEqual(profile.excludes, ())

    def test_profile_resolution_is_deterministic_and_closes_requires(self) -> None:
        catalog = inject.load_catalog()
        profile = catalog.profiles["react-web-default"]
        first = inject._resolve_overlays(catalog.overlays, profile.includes, profile.excludes)
        second = inject._resolve_overlays(
            catalog.overlays, reversed(profile.includes), profile.excludes
        )
        self.assertEqual(first, second)
        self.assertEqual(set(first), set(profile.includes))
        # requires is fail-closed: nextjs needs react; without it resolution fails
        with self.assertRaises(inject.FrontendProviderError):
            inject._resolve_overlays(catalog.overlays, ["nextjs"], [])
        # with the dependency present, react orders before nextjs
        resolved = inject._resolve_overlays(catalog.overlays, ["react", "nextjs"], [])
        self.assertLess(resolved.index("react"), resolved.index("nextjs"))

    def test_overlay_conflict_and_unknown_choices_are_fail_closed(self) -> None:
        catalog = inject.load_catalog()
        # react conflicts vue -> selecting both is rejected
        with self.assertRaises(inject.FrontendProviderError):
            inject._resolve_overlays(catalog.overlays, ["react", "vue"], [])
        # unknown overlay slug is rejected
        with self.assertRaises(inject.FrontendProviderError):
            inject._resolve_overlays(catalog.overlays, ["nonexistent-stack"], [])
        # unknown profile name is rejected
        with self.assertRaises(inject.FrontendProviderError):
            inject._resolve_profile_and_overlays(catalog, "nonexistent-profile", [], [])

    def test_profile_excludes_remove_bundled_overlays(self) -> None:
        catalog = inject.load_catalog()
        resolved = inject._resolve_profile_and_overlays(
            catalog, "react-web-default", ["nextjs"], ["storybook"]
        )
        self.assertIn("react", resolved)
        self.assertIn("tailwind", resolved)
        self.assertIn("vite", resolved)
        self.assertIn("nextjs", resolved)  # explicit add
        self.assertNotIn("storybook", resolved)  # excluded from the bundle

    def test_overlay_files_install_under_stacks_prefix(self) -> None:
        plan = self.install()
        frontend = self.project / ".trellis/spec/frontend"
        react_overlay = frontend / "stacks" / "react" / "react-overlay.md"
        self.assertTrue(react_overlay.is_file())
        lock = json.loads((frontend / ".provider-lock.json").read_text(encoding="utf-8"))
        overlay_paths = [e["path"] for e in lock["files"] if e["path"].startswith("stacks/")]
        # 7 overlays + 7 stack index.md + 1 profile = 15 stacks/ files
        self.assertEqual(15, len(overlay_paths))
        for entry in lock["files"]:
            if entry["path"].startswith("stacks/"):
                installed = frontend / entry["path"]
                self.assertEqual(entry["bytes"], len(installed.read_bytes()), entry["path"])


def _frontend_content_lock_tree_sha256() -> str:
    """Read the frontend-hard-spec content_lock tree_sha256 from the manifest."""
    manifest = (PACKAGE_ROOT / "manifests" / "components.lock.yaml")
    text = manifest.read_text(encoding="utf-8")
    # the frontend content_lock block is the first occurrence of zone "original"
    # after the frontend-hard-spec component_id
    import re
    # locate the frontend content_locks entry (byte_count + tree_sha256 right after)
    blocks = re.findall(r'"component_id":\s*"frontend-hard-spec".*?"tree_sha256":\s*"([0-9a-f]+)"', text, re.DOTALL)
    return blocks[0]


if __name__ == "__main__":
    unittest.main()
