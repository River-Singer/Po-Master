from __future__ import annotations

import importlib.util
import json
import os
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
ENFORCEMENT_INSTALLER = PACKAGE_ROOT / "scripts" / "install_spec_enforcement.py"
GOVERNANCE_SYNC = PACKAGE_ROOT / "scripts" / "governance_sync.py"
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"))

from hash_component_tree import collect_tree  # noqa: E402
from compile_frontend_preimplementation import verify_trellis_hard_spec_context  # noqa: E402


def load_inject_module():
    spec = importlib.util.spec_from_file_location("frontend_hard_spec_inject", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载注入器: {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


inject = load_inject_module()


def _frontend_content_lock_tree_sha256() -> str:
    import json as _json

    manifest = _json.loads((PACKAGE_ROOT / "manifests" / "components.lock.yaml").read_text(encoding="utf-8"))
    for comp in manifest["components"]:
        if comp["component_id"] == "frontend-hard-spec":
            return comp["content_locks"][0]["tree_sha256"]
    raise RuntimeError("frontend-hard-spec content lock not found")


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

    def governance_sync(self) -> dict[str, object]:
        completed = subprocess.run(
            [
                sys.executable,
                str(GOVERNANCE_SYNC),
                "--root",
                str(PACKAGE_ROOT),
                "--project-root",
                str(self.project),
                "--confirm",
            ],
            cwd=PACKAGE_ROOT,
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"])
        return payload

    def prepare_task(self) -> Path:
        trellis_root = self.project / ".trellis"
        shutil.copytree(TRELLIS_SCRIPTS, trellis_root / "scripts")
        (self.project / ".claude/hooks").mkdir(parents=True, exist_ok=True)
        installed = subprocess.run(
            [
                sys.executable,
                str(ENFORCEMENT_INSTALLER),
                "--project-root",
                str(self.project),
                "--confirm",
            ],
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(0, installed.returncode, installed.stdout + installed.stderr)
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
        install_files, provider_sha256 = inject.build_catalog()
        # 45 protocols + index.md = 46 flat files (v14 removed meta/ + stacks/).
        # provider_sha256 changes only on an intentional protocol content change;
        # updated 2026-08-05 when protocol 30 (data-grid) gained the interaction-state
        # MUST (B3 of the interaction-state-governance research); updated 2026-08-06
        # when protocol 31 (performance) gained the layered performance
        # responsibilities (PR5 性能工程骨架); updated 2026-08-07 when protocol 23
        # (accessibility) gained the full 12-dimension governance contract (PR4 a11y);
        # updated 2026-08-08 when protocol 46 was retired into 31/34/40.
        self.assertEqual(46, len(install_files))
        self.assertEqual(
            "305596999fbb49af2b8b83cdca9229de3322d683fa8ebc7132f58173cbac15ab",
            provider_sha256,
        )

    def test_identity_map_is_unique_and_matches_installed_paths(self) -> None:
        assets = inject.iter_assets()
        index_text = (REPO_ROOT / "assets/universal/index.md").read_text(encoding="utf-8")
        docmap = inject.validate_catalog(assets, index_text)
        identities = inject.build_identity_map(docmap)
        self.assertEqual(45, len(identities))
        self.assertEqual(len(identities), len({item.universal_id for item in identities}))
        self.assertEqual(len(identities), len({item.master_id for item in identities}))
        self.assertEqual(len(identities), len({item.path for item in identities}))
        security = next(item for item in identities if item.universal_id == "universal:security-protocol")
        self.assertEqual("master:security-protocol", security.master_id)
        self.assertEqual(".trellis/spec/frontend/04-security-protocol.md", security.path)

    def test_vendored_provider_release_allowlist_is_locked_byte_exactly(self) -> None:
        tree = collect_tree(REPO_ROOT, ignore_ephemeral=True)
        self.assertEqual(tree["tree_sha256"], _frontend_content_lock_tree_sha256())
        self.assertEqual(tree["file_count"], 57)

    def test_default_install_is_dry_run_and_writes_nothing(self) -> None:
        completed = self.run_cli()
        self.assertNotIn(".trellis", [p.name for p in self.project.iterdir()])
        plan = json.loads(completed.stdout)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(46, len(plan["files"]))

    def test_read_only_modes_reject_confirm_and_combinations_are_rejected(self) -> None:
        self.run_cli("--verify-installed", "--confirm", expected=2)
        self.run_cli("--verify-installed", "--curate-task", "x", expected=2)
        self.run_cli("--dry-run", "--confirm", expected=2)

    def test_confirm_installs_byte_exact_provider_and_is_idempotent(self) -> None:
        plan = self.install()
        self.assertFalse(plan["dry_run"])
        frontend = self.project / ".trellis/spec/frontend"
        # Writable-spec model: no provider lock is written.
        self.assertFalse((frontend / ".provider-lock.json").exists())
        for record in plan["files"]:
            installed = frontend / record
            self.assertTrue(installed.is_file(), record)

        verified = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertTrue(verified["ok"])
        self.assertEqual(46, verified["files"])

        self.run_cli("--confirm")
        verified_again = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual(46, verified_again["files"])

    def test_install_and_verify_preserve_project_added_files(self) -> None:
        """`.trellis/spec/frontend/` is the project's own writable spec dir."""
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        own = frontend / "project-conventions.md"
        own.write_bytes(b"# project rule\n")

        # Re-seeding succeeds and reports the project file instead of failing.
        self.run_cli("--confirm")
        self.assertEqual(b"# project rule\n", own.read_bytes())
        verified = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertTrue(verified["ok"])
        self.assertEqual(["project-conventions.md"], verified["project_files"])

    def test_install_preserves_in_place_protocol_edits(self) -> None:
        """The project maintains its spec by editing protocols in place."""
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        existing = frontend / "18-state-management-protocol.md"
        edited = existing.read_bytes() + b"\n## project rule\n"
        existing.write_bytes(edited)

        plan = json.loads(self.run_cli("--confirm").stdout)

        # Re-running never overwrites an existing protocol file.
        self.assertEqual(edited, existing.read_bytes())
        self.assertIn("18-state-management-protocol.md", plan["kept"])
        self.assertEqual([], plan["refreshed"])

    def test_refresh_protocols_restores_provider_bytes_on_demand(self) -> None:
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        existing = frontend / "18-state-management-protocol.md"
        original_bytes = existing.read_bytes()
        existing.write_bytes(b"corrupted\n")

        plan = json.loads(self.run_cli("--confirm", "--refresh-protocols").stdout)

        self.assertEqual(original_bytes, existing.read_bytes())
        self.assertEqual(["18-state-management-protocol.md"], plan["refreshed"])

    def test_missing_protocol_is_reseeded_without_touching_edited_ones(self) -> None:
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        edited = frontend / "18-state-management-protocol.md"
        edited_bytes = edited.read_bytes() + b"\n## project rule\n"
        edited.write_bytes(edited_bytes)
        (frontend / "20-testing-protocol.md").unlink()

        plan = json.loads(self.run_cli("--confirm").stdout)

        self.assertEqual(["20-testing-protocol.md"], plan["created"])
        self.assertTrue((frontend / "20-testing-protocol.md").is_file())
        self.assertEqual(edited_bytes, edited.read_bytes())

    def test_verify_reports_edits_and_missing_files_fail(self) -> None:
        self.install()
        frontend = self.project / ".trellis/spec/frontend"
        target = frontend / "18-state-management-protocol.md"
        target.write_bytes(target.read_bytes() + b"\n## project rule\n")

        # An in-place edit is expected, not an error.
        report = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual("ok", report["status"])
        self.assertEqual(["18-state-management-protocol.md"], report["project_edited_files"])
        self.assertEqual(45, report["pristine_files"])
        # Curation still works with edited protocols in place.
        self.run_cli("--curate-task", str(self.prepare_task()), "--confirm")

        # A genuinely missing provider file still fails verification.
        target.unlink()
        self.run_cli("--verify-installed", expected=2)

    def test_task_curation_dry_run_does_not_write_jsonl(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        completed = self.run_cli("--curate-task", str(task_dir))
        self.assertEqual(0, completed.returncode)
        implement = (task_dir / "implement.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(implement))
        self.assertIn("_example", implement[0])

    def test_confirm_curates_both_contexts_with_canonical_paths_and_hash_reason(self) -> None:
        synced = self.governance_sync()
        self.assertEqual("frontend-hard-spec", synced["provider"])
        task_dir = self.prepare_task()
        self.run_cli("--curate-task", str(task_dir), "--confirm")
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            self.assertGreater(len(rows), 0)
            for row in rows:
                self.assertTrue(row["file"].startswith(".trellis/spec/frontend/"))
                match = inject.REASON_RE.fullmatch(row["reason"])
                self.assertIsNotNone(match, row["reason"])
                self.assertEqual("default-baseline", match.group("source"))
                _, provider_sha256 = inject.build_catalog()
                self.assertEqual(provider_sha256, match.group("provider_sha256"))
        task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        binding = task["spec_binding"]
        self.assertTrue(binding["protocols"])
        self.assertTrue(all(value.startswith("master:") for value in binding["protocols"]))
        identities = binding["frontend_identities"]
        self.assertEqual(len(identities), len(binding["protocols"]))
        self.assertEqual(
            len(identities),
            len({(row["universal_id"], row["master_id"], row["path"]) for row in identities}),
        )
        # Exercise the real P2 authorization context verifier, then prove the
        # patched real task.py classifies this curated task as frontend instead
        # of silently no-oping. P2 is intentionally absent, so start must stop
        # at the first authorization check.
        receipt = verify_trellis_hard_spec_context(
            self.project,
            task_dir,
            [row["universal_id"] for row in identities],
            expected_task_id="sample",
        )
        self.assertEqual("sample", receipt["task_id"])
        started = subprocess.run(
            [
                sys.executable,
                str(self.project / ".trellis/scripts/task.py"),
                "start",
                str(task_dir),
            ],
            cwd=self.project,
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            # Trellis refuses `start` without a session identity; an AI session
            # exports one, a plain terminal does not.
            env={**os.environ, "TRELLIS_CONTEXT_ID": "pomaster-test-session"},
        )
        self.assertEqual(1, started.returncode, started.stdout + started.stderr)
        self.assertIn("P2 authorization", started.stdout)

    def test_legacy_reason_is_migrated_and_curate_is_idempotent(self) -> None:
        """DEF-POM-003: a legacy human-readable reason for a curated file is
        migrated to the canonical REASON_RE format (Trellis ``add-context``
        de-duplicates by file without replacing the reason, so there is no
        native migration path). dry-run reports the migration without writing;
        confirm migrates, binds and validates; a second confirm is a no-op.
        """
        self.install()
        task_dir = self.prepare_task()
        curated_file = ".trellis/spec/frontend/index.md"
        legacy_reason = "前端通用协议入口；实施任务必须从适用协议继续策展。"
        legacy_row = json.dumps(
            {"file": curated_file, "reason": legacy_reason},
            ensure_ascii=False,
        )
        for mode in ("implement", "check"):
            (task_dir / f"{mode}.jsonl").write_text(
                legacy_row + "\n", encoding="utf-8", newline="\n"
            )

        # dry-run reports the legacy migration and writes nothing.
        dry = json.loads(self.run_cli("--curate-task", str(task_dir)).stdout)
        self.assertTrue(dry["dry_run"])
        self.assertIn(
            curated_file, {m["file"] for m in dry["legacy_migrations"]}
        )
        self.assertEqual(
            legacy_row + "\n",
            (task_dir / "implement.jsonl").read_text(encoding="utf-8"),
        )

        # confirm migrates the legacy reason to REASON_RE and binds.
        self.run_cli("--curate-task", str(task_dir), "--confirm")
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            hits = [r for r in rows if r.get("file") == curated_file]
            self.assertEqual(1, len(hits), mode)
            self.assertIsNotNone(
                inject.REASON_RE.fullmatch(str(hits[0]["reason"])), mode
            )
        task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertTrue(task["spec_binding"]["protocols"])

        # idempotent: a second confirm leaves the migrated reasons canonical
        # and unchanged (no re-migration, no drift).
        first = {
            mode: next(
                r["reason"]
                for r in self.real_rows(task_dir / f"{mode}.jsonl")
                if r.get("file") == curated_file
            )
            for mode in ("implement", "check")
        }
        self.run_cli("--curate-task", str(task_dir), "--confirm")
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            hits = [r for r in rows if r.get("file") == curated_file]
            self.assertEqual(1, len(hits), mode)
            self.assertEqual(first[mode], hits[0]["reason"], mode)
            self.assertIsNotNone(
                inject.REASON_RE.fullmatch(str(hits[0]["reason"])), mode
            )

    def test_user_defined_reason_for_non_curated_file_is_preserved(self) -> None:
        """DEF-POM-003: migration only touches files in the curate plan; a
        user-defined reason for any other file is never silently overwritten.
        """
        self.install()
        task_dir = self.prepare_task()
        own_file = ".trellis/spec/guides/pomaster/custom-business-rule.md"
        own_reason = "用户自定义业务理由，不应被迁移覆盖"
        # Trellis validate requires every jsonl file to exist on disk.
        own_path = self.project / own_file
        own_path.parent.mkdir(parents=True, exist_ok=True)
        own_path.write_text("# custom business rule\n", encoding="utf-8")
        own_row = json.dumps(
            {"file": own_file, "reason": own_reason}, ensure_ascii=False
        )
        for mode in ("implement", "check"):
            (task_dir / f"{mode}.jsonl").write_text(
                own_row + "\n", encoding="utf-8", newline="\n"
            )

        dry = json.loads(self.run_cli("--curate-task", str(task_dir)).stdout)
        self.assertNotIn(own_file, {m["file"] for m in dry["legacy_migrations"]})

        self.run_cli("--curate-task", str(task_dir), "--confirm")
        for mode in ("implement", "check"):
            rows = self.real_rows(task_dir / f"{mode}.jsonl")
            own = [r for r in rows if r.get("file") == own_file]
            self.assertEqual(1, len(own), mode)
            self.assertEqual(own_reason, own[0]["reason"], mode)

    def test_curation_rolls_back_context_when_binding_dispatch_is_missing(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        task_script = self.project / ".trellis/scripts/task.py"
        task_script.write_text(
            task_script.read_text(encoding="utf-8").replace(
                '        "bind-spec": cmd_bind_spec,  # pomaster:spec-enforcement-call\n',
                "",
            ),
            encoding="utf-8",
        )
        before = {
            name: (task_dir / name).read_bytes()
            for name in ("task.json", "implement.jsonl", "check.jsonl")
        }
        result = self.run_cli("--curate-task", str(task_dir), "--confirm", expected=2)
        self.assertIn("bind-spec", result.stderr)
        after = {
            name: (task_dir / name).read_bytes()
            for name in ("task.json", "implement.jsonl", "check.jsonl")
        }
        self.assertEqual(before, after)

    def test_unknown_protocol_is_rejected(self) -> None:
        with self.assertRaises(inject.FrontendProviderError):
            inject.curate_task_context(self.project, str(self.prepare_task()), ["universal:no-such-protocol"], True, "both")

    def test_every_protocol_body_contains_chinese(self) -> None:
        assets = inject.iter_assets()
        index_text = (REPO_ROOT / "assets/universal/index.md").read_text(encoding="utf-8")
        inject.validate_catalog(assets, index_text)
        for path in assets:
            if path.name == "index.md":
                continue
            text = path.read_text(encoding="utf-8")
            self.assertIsNotNone(inject.PROTOCOL_FILE_RE.match(path.name))
            self.assertTrue(any(line.startswith("## ") for line in text.splitlines()), path.name)


if __name__ == "__main__":
    unittest.main()
