from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGE_ROOT / "components" / "backend-hard-spec"
TRELLIS_SCRIPTS = PACKAGE_ROOT.parent / ".trellis" / "scripts"
SCRIPT = REPO_ROOT / "scripts" / "inject.py"
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

from hash_component_tree import collect_tree  # noqa: E402


def load_inject_module():
    spec = importlib.util.spec_from_file_location("backend_hard_spec_inject", SCRIPT)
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

    def test_release_snapshot_has_current_protocol_overlay_and_baseline_contracts(self) -> None:
        catalog = inject.load_catalog()
        self.assertEqual(len(catalog.protocols), 32)
        self.assertEqual(len(catalog.overlays), 14)
        self.assertEqual(len(catalog.install_files), 62)
        self.assertIn("java-enterprise-default", catalog.profiles)
        always = {
            protocol.semantic_id
            for protocol in catalog.protocols.values()
            if protocol.injection_mode == "always"
        }
        self.assertEqual(always, set(inject.BASELINE_IDS[1:]))
        self.assertEqual(
            {protocol.number for protocol in catalog.protocols.values()},
            {f"{number:02d}" for number in range(1, 33)},
        )
        for protocol in catalog.protocols.values():
            if protocol.injection_mode == "triggered":
                self.assertTrue(protocol.triggers)
        self.assertEqual(
            "13b618e7cff1365f0fc16882e8422b043afd39ec680553a569cd5715e3514ab8",
            catalog.provider_sha256,
        )

    def test_vendored_provider_release_allowlist_is_locked_byte_exactly(self) -> None:
        tree = collect_tree(REPO_ROOT, ignore_ephemeral=True)
        self.assertEqual(71, tree["file_count"])
        self.assertEqual(139728, tree["byte_count"])
        self.assertEqual(
            "06131e5758fdb261005fc057af436e9e4e0b17d405b27f2a5fe91cddde480c3e",
            tree["tree_sha256"],
        )
        self.assertIn(
            "components/backend-hard-spec/** -text",
            (PACKAGE_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines(),
        )

    def test_runtime_catalog_allows_append_only_growth_beyond_snapshot(self) -> None:
        self.assertIsNotNone(
            inject.PROTOCOL_FILE_RE.fullmatch("33-future-protocol.md")
        )
        self.assertIsNotNone(
            inject.PROTOCOL_FILE_RE.fullmatch("100-future-protocol.md")
        )
        source = Path(inject.__file__).read_text(encoding="utf-8")
        self.assertNotIn("len(protocol_paths) != 32", source)
        self.assertNotIn("expected_overlay_slugs", source)

    def test_author_templates_cover_current_metadata_and_selection_contracts(self) -> None:
        protocol_template = (
            REPO_ROOT / "assets" / "templates" / "protocol-template.md"
        )
        metadata, body = inject._parse_frontmatter(protocol_template)
        self.assertEqual(set(metadata), inject.PROTOCOL_METADATA_KEYS)
        sections = tuple(
            line[3:].strip()
            for line in body.splitlines()
            if line.startswith("## ")
        )
        self.assertEqual(sections, inject.REQUIRED_SECTIONS)

        index_template = (
            REPO_ROOT / "assets" / "templates" / "index-template.md"
        )
        index_metadata, index_body = inject._parse_frontmatter(index_template)
        self.assertEqual(set(index_metadata), inject.INDEX_METADATA_KEYS)
        self.assertIn("| No | Semantic ID | Canonical filename |", index_body)
        self.assertIn("## 默认注入基线", index_body)
        self.assertIn("## 任务 Trigger 矩阵", index_body)
        self.assertIn("显式 Reference", index_body)

        matrix_template = (
            REPO_ROOT
            / "assets"
            / "templates"
            / "task-injection-matrix-template.md"
        ).read_text(encoding="utf-8")
        self.assertIn("显式 Reference", matrix_template)
        self.assertIn("--protocol", matrix_template)

    def test_protocol_metadata_matches_prd_candidate_map(self) -> None:
        catalog = inject.load_catalog()
        expected = {
            1: ("critical", "reference", ("prepare", "check")),
            2: ("standard", "triggered", ("prepare", "implement", "check")),
            3: ("critical", "always", ("implement", "check")),
            4: ("critical", "triggered", ("prepare", "implement", "check")),
            5: ("critical", "always", inject.STAGES),
            6: ("critical", "always", ("prepare", "implement", "check")),
            7: ("critical", "always", ("prepare", "check", "release")),
            8: ("critical", "always", inject.STAGES),
            9: ("advisory", "reference", ("prepare", "check")),
            10: ("critical", "triggered", inject.STAGES),
            11: ("critical", "triggered", inject.STAGES),
            12: ("critical", "triggered", ("prepare", "implement", "check")),
            13: ("critical", "triggered", inject.STAGES),
            14: ("critical", "triggered", ("prepare", "implement", "check")),
            15: ("standard", "triggered", ("prepare", "implement", "check")),
            16: ("standard", "triggered", ("prepare", "implement", "check")),
            17: ("critical", "triggered", ("prepare", "implement", "check")),
            18: ("critical", "triggered", inject.STAGES),
            19: ("standard", "triggered", ("implement", "check")),
            20: ("critical", "triggered", ("prepare", "implement", "check")),
            21: ("critical", "triggered", ("prepare", "implement", "check")),
            22: ("critical", "triggered", ("prepare", "implement", "check")),
            23: ("critical", "triggered", inject.STAGES),
            24: ("critical", "triggered", inject.STAGES),
            25: ("standard", "triggered", inject.STAGES),
            26: ("standard", "triggered", ("prepare", "implement", "check")),
            27: ("critical", "triggered", inject.STAGES),
            28: ("critical", "triggered", ("prepare", "check", "release")),
            29: ("standard", "triggered", ("implement", "check", "release")),
            30: ("standard", "triggered", ("prepare", "check", "release")),
            31: ("critical", "triggered", inject.STAGES),
            32: ("critical", "triggered", ("prepare", "check", "release")),
        }
        by_number = {int(item.number): item for item in catalog.protocols.values()}
        self.assertEqual(set(by_number), set(expected))
        for number, contract in expected.items():
            with self.subTest(number=number):
                protocol = by_number[number]
                self.assertEqual(
                    (protocol.criticality, protocol.injection_mode, protocol.stages),
                    contract,
                )

    def test_task_type_trigger_matrix_selects_exact_prd_protocol_sets(self) -> None:
        catalog = inject.load_catalog()
        rows = {
            "architecture": (
                [
                    "project-structure",
                    "layering",
                    "environment-configuration",
                    "build",
                    "dependency",
                    "performance",
                    "runtime",
                    "release",
                ],
                ["backend:architecture-governance-protocol"],
                [1, 2, 4, 8, 11, 26, 27, 30, 31, 32],
            ),
            "api": (
                [
                    "api-contract",
                    "data-model",
                    "error-code",
                    "data-scope",
                    "idempotency",
                    "testing",
                    "observability",
                    "release",
                ],
                [],
                [12, 15, 16, 17, 22, 28, 29, 32],
            ),
            "business": (
                [
                    "layering",
                    "business-rules",
                    "state-transition",
                    "data-model",
                    "error-code",
                    "data-scope",
                    "transaction",
                    "concurrency",
                    "testing",
                ],
                [],
                [4, 14, 15, 16, 17, 20, 21, 28],
            ),
            "database": (
                [
                    "database-schema",
                    "migration",
                    "sql",
                    "transaction",
                    "concurrency",
                    "testing",
                    "observability",
                    "rollback",
                ],
                [],
                [8, 18, 19, 20, 21, 28, 29, 32],
            ),
            "query": (
                [
                    "api-contract",
                    "data-model",
                    "data-scope",
                    "query",
                    "pagination",
                    "cache",
                    "testing",
                    "performance",
                ],
                [],
                [12, 15, 17, 19, 23, 28, 30],
            ),
            "transaction": (
                [
                    "business-rules",
                    "error-code",
                    "transaction",
                    "concurrency",
                    "idempotency",
                    "external-integration",
                    "testing",
                    "observability",
                ],
                [],
                [14, 16, 20, 21, 22, 24, 28, 29],
            ),
            "cache": (
                [
                    "environment-configuration",
                    "concurrency",
                    "idempotency",
                    "redis",
                    "testing",
                    "observability",
                    "capacity",
                ],
                [],
                [11, 21, 22, 23, 28, 29, 30],
            ),
            "external": (
                [
                    "environment-configuration",
                    "api-contract",
                    "error-code",
                    "idempotency",
                    "external-integration",
                    "resilience",
                    "async-job",
                    "testing",
                    "observability",
                ],
                [],
                [11, 12, 16, 22, 24, 25, 28, 29],
            ),
            "async": (
                [
                    "api-contract",
                    "error-code",
                    "data-scope",
                    "idempotency",
                    "cache",
                    "async-job",
                    "scheduler",
                    "testing",
                    "observability",
                    "performance",
                ],
                [],
                [12, 16, 17, 22, 23, 25, 28, 29, 30],
            ),
            "auth": (
                [
                    "security",
                    "authentication",
                    "sensitive-data",
                    "privacy",
                    "error-code",
                    "data-scope",
                    "testing",
                    "observability",
                ],
                [],
                [10, 13, 16, 17, 28, 29],
            ),
            "runtime": (
                [
                    "environment-configuration",
                    "external-integration",
                    "deployment",
                    "observability",
                    "performance",
                    "release",
                ],
                [],
                [11, 24, 29, 30, 31, 32],
            ),
            "dependency": (
                ["build", "dependency", "supply-chain", "testing", "performance", "release"],
                [],
                [26, 27, 28, 30, 32],
            ),
            "release": (
                [
                    "environment-configuration",
                    "testing",
                    "observability",
                    "performance",
                    "deployment",
                    "release",
                    "rollback",
                ],
                [],
                [7, 8, 11, 28, 29, 30, 31, 32],
            ),
        }
        by_number = {int(item.number): item.semantic_id for item in catalog.protocols.values()}
        baseline = set(inject.BASELINE_IDS)
        for name, (triggers, explicit, numbers) in rows.items():
            with self.subTest(task_type=name):
                selected = {
                    semantic_id
                    for semantic_id, _ in inject._select_protocols(
                        catalog, "check", triggers, explicit
                    )
                }
                expected = baseline | {by_number[number] for number in numbers}
                self.assertEqual(selected, expected)

    def test_default_install_is_dry_run_and_writes_nothing(self) -> None:
        completed = self.run_cli()
        plan = json.loads(completed.stdout)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["mode"], "install")
        self.assertFalse((self.project / ".trellis").exists())

    def test_read_only_modes_reject_confirm_and_install_rejects_stage_options(self) -> None:
        catalog = self.run_cli("--validate-catalog", "--confirm", expected=2)
        self.assertIn("只读模式", catalog.stderr)
        stage = self.run_cli("--stage", "prepare", expected=2)
        self.assertIn("选择只用于 --curate-task", stage.stderr)

    def test_confirm_installs_byte_exact_provider_and_is_idempotent(self) -> None:
        first = self.install()
        self.assertTrue(first["installed"])
        target = self.project / ".trellis" / "spec" / "backend"
        self.assertTrue((target / "index.md").is_file())
        self.assertTrue((target / "32-release-versioning-rollback-protocol.md").is_file())
        self.assertFalse((target / "structure-governance.md").exists())
        self.assertFalse((target / "templates").exists())
        self.assertTrue((target / "stacks" / "java" / "java-language-overlay.md").is_file())
        # Writable-spec model: no provider lock is written.
        self.assertFalse((target / ".provider-lock.json").exists())

        verified = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual(verified["status"], "ok")
        second = json.loads(self.run_cli().stdout)
        self.assertTrue(all(item["action"] == "unchanged" for item in second["files"]))
        self.assertEqual(first["provider_sha256"], second["provider_sha256"])

    def test_install_and_verify_preserve_project_added_files(self) -> None:
        """`.trellis/spec/backend/` is the project's own writable spec dir."""
        self.install()
        target = self.project / ".trellis" / "spec" / "backend"
        foreign = target / "local-project-facts.md"
        foreign.write_text("# 本地项目事实\n", encoding="utf-8", newline="\n")

        dry_run = json.loads(self.run_cli().stdout)
        self.assertEqual(
            dry_run["project_files"],
            ["local-project-facts.md"],
        )
        # Re-seeding succeeds and preserves the project file.
        self.run_cli("--confirm")
        self.assertEqual(
            "# 本地项目事实\n", foreign.read_text(encoding="utf-8")
        )
        verified = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual(verified["status"], "ok")
        self.assertEqual(["local-project-facts.md"], verified["project_files"])

    def test_install_failure_restores_preexisting_bytes_and_removes_partial_files(self) -> None:
        catalog = inject.load_catalog()
        target = self.project / ".trellis" / "spec" / "backend"
        target.mkdir(parents=True)
        existing = target / "index.md"
        original = "# 用户原有后端索引\n".encode("utf-8")
        existing.write_bytes(original)
        real_atomic_write = inject._atomic_write
        call_count = 0

        def fail_once(path: Path, raw: bytes) -> None:
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise OSError("forced install failure")
            real_atomic_write(path, raw)

        with mock.patch.object(inject, "_atomic_write", side_effect=fail_once):
            with self.assertRaises(inject.ProviderError) as raised:
                inject.install_provider(self.project, catalog, confirm=True)

        self.assertIn("已回滚", str(raised.exception))
        self.assertEqual(original, existing.read_bytes())
        self.assertEqual(
            ["index.md"],
            sorted(
                path.relative_to(target).as_posix()
                for path in target.rglob("*")
                if path.is_file()
            ),
        )

    def test_stage_filter_keeps_only_five_always_protocols_plus_index(self) -> None:
        catalog = inject.load_catalog()
        expected = {
            "prepare": [
                "backend:index",
                "backend:task-workflow-protocol",
                "backend:ai-generated-code-protocol",
                "backend:contract-change-protocol",
                "backend:evidence-acceptance-protocol",
            ],
            "implement": [
                "backend:index",
                "backend:task-workflow-protocol",
                "backend:ai-generated-code-protocol",
                "backend:directory-boundary-protocol",
                "backend:contract-change-protocol",
            ],
            "check": list(inject.BASELINE_IDS),
            "release": [
                "backend:index",
                "backend:task-workflow-protocol",
                "backend:contract-change-protocol",
                "backend:evidence-acceptance-protocol",
            ],
        }
        for stage, expected_ids in expected.items():
            selected = inject._select_protocols(catalog, stage, [], [])
            self.assertEqual([semantic_id for semantic_id, _ in selected], expected_ids)
            self.assertLessEqual(len(selected), 6)

    def test_trigger_selection_does_not_promote_criticality(self) -> None:
        catalog = inject.load_catalog()
        mapper = inject._select_protocols(catalog, "implement", [], [])
        mapper_ids = {semantic_id for semantic_id, _ in mapper}
        self.assertNotIn("backend:security-protocol", mapper_ids)
        self.assertNotIn("backend:api-contract-protocol", mapper_ids)
        self.assertNotIn("backend:database-schema-migration-protocol", mapper_ids)
        self.assertNotIn("backend:transaction-boundary-protocol", mapper_ids)

        api = inject._select_protocols(catalog, "implement", ["api-contract"], [])
        api_ids = {semantic_id for semantic_id, _ in api}
        self.assertIn("backend:api-contract-protocol", api_ids)
        self.assertNotIn("backend:security-protocol", api_ids)

    def test_reference_protocol_requires_explicit_request_and_stage_match(self) -> None:
        catalog = inject.load_catalog()
        implicit = inject._select_protocols(catalog, "prepare", ["architecture"], [])
        self.assertNotIn(
            "backend:architecture-governance-protocol",
            {semantic_id for semantic_id, _ in implicit},
        )
        explicit_prepare = inject._select_protocols(
            catalog, "prepare", [], ["backend:architecture-governance-protocol"]
        )
        self.assertIn(
            "backend:architecture-governance-protocol",
            {semantic_id for semantic_id, _ in explicit_prepare},
        )
        explicit_implement = inject._select_protocols(
            catalog, "implement", [], ["backend:architecture-governance-protocol"]
        )
        self.assertNotIn(
            "backend:architecture-governance-protocol",
            {semantic_id for semantic_id, _ in explicit_implement},
        )

    def test_profile_resolution_is_deterministic_and_checks_dependencies(self) -> None:
        catalog = inject.load_catalog()
        profile = catalog.profiles["java-enterprise-default"]
        first = inject._resolve_overlays(catalog.overlays, profile.includes, profile.excludes)
        second = inject._resolve_overlays(
            catalog.overlays, reversed(profile.includes), profile.excludes
        )
        self.assertEqual(first, second)
        self.assertEqual(set(first), set(profile.includes))
        self.assertLess(first.index("java"), first.index("spring-boot"))
        self.assertLess(first.index("spring-boot"), first.index("spring-mvc"))
        self.assertLess(first.index("spring-boot"), first.index("spring-batch"))
        with self.assertRaises(inject.ProviderError):
            inject._resolve_overlays(catalog.overlays, ["spring-boot"])

    def test_overlay_metadata_and_profile_match_prd_contract(self) -> None:
        catalog = inject.load_catalog()
        expected = {
            "java": (
                "java-language-overlay.md",
                "language-runtime",
                ("backend",),
                (),
                "independent",
                inject.STAGES,
            ),
            "spring-boot": (
                "spring-boot-application-overlay.md",
                "application-framework",
                ("java",),
                ("backend-stack:java",),
                "independent",
                inject.STAGES,
            ),
            "spring-mvc": (
                "spring-mvc-web-overlay.md",
                "web-framework",
                ("java", "spring-boot"),
                ("backend-stack:java", "backend-stack:spring-boot"),
                "explicit-scope",
                ("prepare", "implement", "check"),
            ),
            "spring-webflux": (
                "spring-webflux-reactive-overlay.md",
                "reactive-web-framework",
                ("java", "spring-boot"),
                ("backend-stack:java", "backend-stack:spring-boot"),
                "explicit-scope",
                ("prepare", "implement", "check"),
            ),
            "mybatis": (
                "mybatis-persistence-overlay.md",
                "persistence-framework",
                ("java",),
                ("backend-stack:java",),
                "explicit-scope",
                ("prepare", "implement", "check"),
            ),
            "jpa": (
                "jpa-persistence-overlay.md",
                "persistence-framework",
                ("java",),
                ("backend-stack:java",),
                "explicit-scope",
                ("prepare", "implement", "check"),
            ),
            "mysql": (
                "mysql-database-overlay.md",
                "relational-database",
                ("backend",),
                (),
                "explicit-data-source",
                inject.STAGES,
            ),
            "postgresql": (
                "postgresql-database-overlay.md",
                "relational-database",
                ("backend",),
                (),
                "explicit-data-source",
                inject.STAGES,
            ),
            "redis": (
                "redis-cache-overlay.md",
                "cache-store",
                ("backend",),
                (),
                "explicit-purpose",
                inject.STAGES,
            ),
            "nginx": (
                "nginx-proxy-overlay.md",
                "edge-proxy",
                ("backend",),
                (),
                "explicit-entry-chain",
                inject.STAGES,
            ),
            "kubernetes-ingress": (
                "kubernetes-ingress-overlay.md",
                "cluster-ingress",
                ("backend",),
                (),
                "explicit-entry-chain",
                inject.STAGES,
            ),
            "tomcat": (
                "tomcat-runtime-overlay.md",
                "servlet-container",
                ("java",),
                ("backend-stack:java",),
                "explicit-runtime",
                inject.STAGES,
            ),
            "spring-batch": (
                "spring-batch-job-overlay.md",
                "batch-processing",
                ("java", "spring-boot"),
                ("backend-stack:java", "backend-stack:spring-boot"),
                "explicit-job",
                inject.STAGES,
            ),
            "messaging": (
                "messaging-reliability-overlay.md",
                "asynchronous-messaging",
                ("backend",),
                (),
                "explicit-channel",
                inject.STAGES,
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
                        overlay.coexistence,
                        overlay.stages,
                    ),
                    contract,
                )
                self.assertEqual(overlay.conflicts, ())

        profile = catalog.profiles["java-enterprise-default"]
        self.assertEqual(
            profile.includes,
            (
                "java",
                "spring-boot",
                "spring-mvc",
                "mybatis",
                "mysql",
                "redis",
                "nginx",
                "tomcat",
                "spring-batch",
            ),
        )
        self.assertEqual(profile.excludes, ())

    def test_profile_replacement_exclusion_and_conflict_are_fail_closed(self) -> None:
        catalog = inject.load_catalog()
        resolved = inject._resolve_profile_and_overlays(
            catalog,
            "java-enterprise-default",
            ["postgresql", "spring-webflux", "kubernetes-ingress"],
            ["mysql", "spring-mvc", "nginx"],
        )
        self.assertIn("postgresql", resolved)
        self.assertIn("spring-webflux", resolved)
        self.assertIn("kubernetes-ingress", resolved)
        self.assertNotIn("mysql", resolved)
        self.assertNotIn("spring-mvc", resolved)
        self.assertNotIn("nginx", resolved)

        mysql = catalog.overlays["mysql"]
        conflicting_mysql = inject.Overlay(
            slug=mysql.slug,
            semantic_id=mysql.semantic_id,
            filename=mysql.filename,
            capability=mysql.capability,
            applies_to=mysql.applies_to,
            requires=mysql.requires,
            conflicts=("backend-stack:postgresql",),
            coexistence=mysql.coexistence,
            stages=mysql.stages,
            path=mysql.path,
        )
        overlays = dict(catalog.overlays)
        overlays["mysql"] = conflicting_mysql
        with self.assertRaises(inject.ProviderError):
            inject._resolve_overlays(overlays, ["mysql", "postgresql"])

        with self.assertRaises(inject.ProviderError):
            inject._resolve_profile_and_overlays(
                catalog,
                "java-enterprise-default",
                [],
                ["java"],
            )

    def test_unknown_catalog_choices_fail_closed(self) -> None:
        self.install()
        self.prepare_task()
        unknown_trigger = self.run_cli(
            "--curate-task", "sample", "--trigger", "not-a-real-trigger", expected=2
        )
        self.assertIn("未知 trigger", unknown_trigger.stderr)
        unknown_profile = self.run_cli(
            "--curate-task", "sample", "--profile", "not-a-profile", expected=2
        )
        self.assertIn("未知 Profile", unknown_profile.stderr)
        missing_dependency = self.run_cli(
            "--curate-task", "sample", "--overlay", "spring-boot", expected=2
        )
        self.assertIn("缺少依赖", missing_dependency.stderr)

    def test_in_place_protocol_edits_are_reported_not_rejected(self) -> None:
        """The project maintains its backend spec by editing protocols in place."""
        self.install()
        self.prepare_task()
        installed = (
            self.project
            / ".trellis"
            / "spec"
            / "backend"
            / "12-api-contract-protocol.md"
        )
        edited = installed.read_bytes() + "\n## 项目补充\n".encode("utf-8")
        installed.write_bytes(edited)

        report = json.loads(self.run_cli("--verify-installed").stdout)
        self.assertEqual("ok", report["status"])
        self.assertEqual(
            ["12-api-contract-protocol.md"], report["project_edited_files"]
        )
        self.assertEqual(61, report["pristine_files"])

        # Curation still works, and the edit survives a re-seed.
        self.run_cli("--curate-task", "sample", "--trigger", "api-contract", "--confirm")
        self.run_cli("--confirm")
        self.assertEqual(edited, installed.read_bytes())

        # A genuinely missing provider file still fails verification.
        installed.unlink()
        missing = self.run_cli("--verify-installed", expected=2)
        self.assertIn("缺失", missing.stderr)

    def test_task_curation_dry_run_does_not_write_jsonl(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        before_implement = (task_dir / "implement.jsonl").read_bytes()
        before_check = (task_dir / "check.jsonl").read_bytes()
        plan = json.loads(
            self.run_cli(
                "--curate-task",
                "sample",
                "--stage",
                "prepare",
                "--trigger",
                "api-contract",
            ).stdout
        )
        self.assertTrue(plan["dry_run"])
        self.assertIn(
            "backend:api-contract-protocol",
            {entry["id"] for entry in plan["entries"]},
        )
        self.assertEqual(before_implement, (task_dir / "implement.jsonl").read_bytes())
        self.assertEqual(before_check, (task_dir / "check.jsonl").read_bytes())

    def test_confirm_curates_both_contexts_with_canonical_paths_and_hash_reason(self) -> None:
        install_plan = self.install()
        task_dir = self.prepare_task()
        plan = json.loads(
            self.run_cli(
                "--curate-task",
                "sample",
                "--stage",
                "implement",
                "--trigger",
                "api-contract",
                "--confirm",
            ).stdout
        )
        self.assertTrue(plan["curated"])
        implement = self.real_rows(task_dir / "implement.jsonl")
        check = self.real_rows(task_dir / "check.jsonl")
        self.assertEqual(
            {row["file"] for row in implement},
            {row["file"] for row in check},
        )
        self.assertEqual(len(implement), 6)
        api_path = ".trellis/spec/backend/12-api-contract-protocol.md"
        api_rows = [row for row in implement if row["file"] == api_path]
        self.assertEqual(len(api_rows), 1)
        reason = str(api_rows[0]["reason"])
        self.assertIn("id=backend:api-contract-protocol", reason)
        self.assertIn("stage=implement", reason)
        self.assertIn("source=trigger:api-contract", reason)
        self.assertIn(str(install_plan["provider_sha256"]), reason)

        repeated = self.run_cli(
            "--curate-task",
            "sample",
            "--stage",
            "implement",
            "--trigger",
            "api-contract",
            "--confirm",
        )
        self.assertEqual(repeated.returncode, 0)
        self.assertEqual(len(self.real_rows(task_dir / "implement.jsonl")), 6)
        self.assertEqual(len(self.real_rows(task_dir / "check.jsonl")), 6)

    def test_curation_rejects_forged_existing_context_before_writing_other_mode(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        forged_path = ".trellis/spec/backend/index.md"
        forged = {
            "file": forged_path,
            "reason": (
                "backend-hard-spec id=backend:index stage=implement source=always "
                "bytes=1 sha256=" + ("0" * 64) + " provider_sha256=" + ("0" * 64)
            ),
        }
        (task_dir / "check.jsonl").write_text(
            json.dumps(forged, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        before_implement = (task_dir / "implement.jsonl").read_bytes()

        result = self.run_cli(
            "--curate-task",
            "sample",
            "--stage",
            "implement",
            "--confirm",
            expected=2,
        )

        self.assertIn("bytes/hash/provider 绑定错误", result.stderr)
        self.assertEqual(before_implement, (task_dir / "implement.jsonl").read_bytes())

    def test_curation_rolls_back_both_contexts_when_native_add_context_fails(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        task_script = self.project / ".trellis" / "scripts" / "task.py"
        task_script.write_text(
            """
from __future__ import annotations
import json
import pathlib
import sys

root = pathlib.Path.cwd()
command = sys.argv[1]
task = root / sys.argv[2]
if command == "add-context":
    mode, path, reason = sys.argv[3], sys.argv[4], sys.argv[5]
    if mode == "check":
        print("forced check failure", file=sys.stderr)
        raise SystemExit(9)
    with (task / f"{mode}.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"file": path, "reason": reason}, ensure_ascii=False) + "\\n")
    raise SystemExit(0)
if command == "validate":
    raise SystemExit(0)
raise SystemExit(2)
""".lstrip(),
            encoding="utf-8",
            newline="\n",
        )
        before = {
            mode: (task_dir / f"{mode}.jsonl").read_bytes()
            for mode in ("implement", "check")
        }

        result = self.run_cli(
            "--curate-task",
            "sample",
            "--stage",
            "implement",
            "--confirm",
            expected=2,
        )

        self.assertIn("forced check failure", result.stderr)
        for mode in ("implement", "check"):
            self.assertEqual(
                before[mode],
                (task_dir / f"{mode}.jsonl").read_bytes(),
            )

    def test_curation_is_idempotent_across_prepare_and_implement_stages(self) -> None:
        self.install()
        task_dir = self.prepare_task()
        self.run_cli(
            "--curate-task",
            "sample",
            "--stage",
            "prepare",
            "--trigger",
            "api-contract",
            "--confirm",
        )
        self.run_cli(
            "--curate-task",
            "sample",
            "--stage",
            "implement",
            "--trigger",
            "api-contract",
            "--confirm",
        )

        implement = self.real_rows(task_dir / "implement.jsonl")
        check = self.real_rows(task_dir / "check.jsonl")
        self.assertEqual(len(implement), 7)
        self.assertEqual(
            {row["file"] for row in implement},
            {row["file"] for row in check},
        )
        self.assertEqual(
            len({row["file"] for row in implement}),
            len(implement),
        )

    def test_profile_overlays_are_stage_filtered_and_in_dependency_order(self) -> None:
        self.install()
        self.prepare_task()
        plan = json.loads(
            self.run_cli(
                "--curate-task",
                "sample",
                "--stage",
                "release",
                "--profile",
                "java-enterprise-default",
            ).stdout
        )
        resolved = plan["resolved_overlays"]
        self.assertLess(resolved.index("java"), resolved.index("spring-boot"))
        self.assertLess(resolved.index("spring-boot"), resolved.index("spring-batch"))
        overlay_ids = [
            entry["id"]
            for entry in plan["entries"]
            if str(entry["id"]).startswith("backend-stack:")
        ]
        self.assertIn("backend-stack:java", overlay_ids)
        self.assertIn("backend-stack:spring-boot", overlay_ids)
        self.assertIn("backend-stack:mysql", overlay_ids)
        self.assertNotIn("backend-stack:spring-mvc", overlay_ids)
        self.assertNotIn("backend-stack:mybatis", overlay_ids)


if __name__ == "__main__":
    unittest.main()
