from __future__ import annotations

import json
import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import code_check  # noqa: E402
from code_check import run_code_check  # noqa: E402


class RecordingRunner:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, self.returncode, stdout="runner stdout", stderr="runner stderr")


class CodeCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_json(self, relative: str, value: object) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def _write_text(self, relative: str, value: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def _task_fixture(self, token: str = "TASK-1") -> Path:
        self._write_text(".trellis/spec/rules.md", "# Rules\n")
        task_dir = self.root / ".trellis/tasks/08-02-task"
        self._write_json(
            ".trellis/tasks/08-02-task/task.json",
            {"id": "TASK-1", "name": "task-name", "title": "任务标题", "status": "planning"},
        )
        context = json.dumps({"file": ".trellis/spec/rules.md"}) + "\n"
        self._write_text(".trellis/tasks/08-02-task/implement.jsonl", context)
        self._write_text(".trellis/tasks/08-02-task/check.jsonl", context)
        self.assertIn(token, {"TASK-1", "task-name", "任务标题"})
        return task_dir

    def _governance_contract_fixture(
        self,
        *,
        machine_sources: list[dict[str, str]] | None = None,
        document_types: dict[str, object] | None = None,
        extra_schema: bool = False,
    ) -> None:
        expected_indexes = [
            "outputs/INDEX.md",
            "outputs/INDEX-LIFECYCLE.md",
            "outputs/INDEX-ROLE.md",
            "outputs/INDEX-ARTIFACT.md",
            "outputs/INDEX-GATE.md",
            "outputs/INDEX-TRACEABILITY.md",
            "outputs/INDEX-TASK-CONTEXT.md",
            "outputs/INDEX-CURRENT-STATE.md",
            "outputs/INDEX-EXCEPTION.md",
            "outputs/TASK-CONTEXT-MANIFEST.yaml",
        ]
        self._write_json(
            "pomaster/manifests/components.lock.yaml",
            {"components": [], "orchestrator_ownership": {"active_roots": expected_indexes}},
        )
        schema_root = "pomaster/components/what-frontend-coding-should-do/references/schemas"
        self._write_json(
            f"{schema_root}/contract-index.json",
            {
                "machine_source_paths": machine_sources or [],
                "compiled_paths": [],
                "directory_paths": [],
                "schema_bundle": "frontend-delivery.schema.json",
                "registry_defaults": {
                    "owner_component": "what-frontend-coding-should-do",
                    "producer": "components/what-frontend-coding-should-do/scripts",
                    "validator": "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py",
                },
            },
        )
        self._write_json(
            f"{schema_root}/document-contracts.json",
            {"document_types": document_types or {}},
        )
        self._write_json(f"{schema_root}/frontend-delivery.schema.json", {"$defs": {}})
        self._write_text(
            "pomaster/components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py",
            "# fixture validator\n",
        )
        if extra_schema:
            self._write_json(f"{schema_root}/orphan.schema.json", {"type": "object"})

    def _managed_spec_fixture(self, lane: str) -> Path:
        """Seed a lane's spec directory the way the provider injector does.

        Writable-spec model: no `.provider-lock.json` / `.pomaster-baseline.json`
        is written; the seeded `index.md` is what opts the lane into the checks.
        """
        provider = f"{lane}-hard-spec"
        source = PACKAGE_ROOT / "components" / provider / "assets" / "universal"
        target = self.root / ".trellis" / "spec" / lane
        shutil.copytree(source, target, dirs_exist_ok=True)
        return target

    def _all_file_bytes(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def test_plan_is_read_only_and_lists_every_required_family(self) -> None:
        self._write_json("package.json", {"scripts": {"lint": "eslint .", "build": "vite build"}})
        runner = RecordingRunner()
        before = sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob("*"))

        result = run_code_check(self.root, "TASK", "BASE..HEAD", runner=runner)

        after = sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob("*"))
        self.assertEqual(before, after)
        self.assertEqual("plan", result["phase"])
        self.assertEqual("awaiting_user_selection", result["decision"])
        self.assertEqual([], result["selected_check_ids"])
        self.assertEqual(0, result["exit_code"])
        self.assertEqual([], runner.calls)
        ids = [row["id"] for row in result["checks"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(
            {
                "spec-intrusion",
                "ai-coding-rules",
                "frontend-delivery",
                "frontend-anatomy",
                "backend-delivery-gates",
                "document-governance",
                "spec-replay",
                "import-boundary",
                "coverage",
                "project-lint",
                "project-typecheck",
                "project-unit",
                "project-build",
                "smoke",
                "business",
                "performance",
                "security",
                "compatibility",
                "nf",
            }.issubset(ids)
        )
        self.assertTrue(all(row["status"] == "candidate" for row in result["checks"]))
        lint = next(row for row in result["checks"] if row["id"] == "project-lint")
        self.assertEqual(["npm", "run", "lint"], lint["command_preview"])

    def test_package_manager_declaration_controls_exact_script_preview(self) -> None:
        self._write_json("package.json", {"packageManager": "pnpm@10.0.0", "scripts": {"lint": "eslint ."}})

        result = run_code_check(self.root, "TASK", "BASE..HEAD")

        lint = next(row for row in result["checks"] if row["id"] == "project-lint")
        self.assertEqual(["pnpm", "run", "lint"], lint["command_preview"])

    def test_select_without_confirm_never_executes(self) -> None:
        self._write_json("package.json", {"scripts": {"lint": "eslint ."}})
        runner = RecordingRunner()

        result = run_code_check(self.root, "TASK", "BASE..HEAD", selected_ids=("project-lint",), runner=runner)

        self.assertEqual("plan", result["phase"])
        self.assertEqual("awaiting_confirmation", result["decision"])
        self.assertEqual(["project-lint"], result["selected_check_ids"])
        self.assertEqual([], runner.calls)
        self.assertTrue(all(row["status"] == "candidate" for row in result["checks"]))

    def test_confirmed_selection_executes_only_selected_and_preserves_skips(self) -> None:
        self._write_json("package.json", {"scripts": {"lint": "eslint .", "build": "vite build"}})
        runner = RecordingRunner()

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("project-lint",),
            confirm=True,
            allow_local_write=True,
            runner=runner,
        )

        self.assertEqual("execute", result["phase"])
        self.assertEqual("executed", result["decision"])
        self.assertTrue(result["execution_ok"])
        self.assertEqual(0, result["exit_code"])
        self.assertEqual(1, len(runner.calls))
        argv, kwargs = runner.calls[0]
        self.assertEqual(["npm", "run", "lint"], argv)
        self.assertIs(False, kwargs["shell"])
        self.assertEqual(str(self.root), kwargs["cwd"])
        self.assertTrue(kwargs["capture_output"])
        self.assertEqual("1", kwargs["env"]["PYTHONDONTWRITEBYTECODE"])
        statuses = {row["id"]: row["status"] for row in result["checks"]}
        self.assertEqual("passed", statuses["project-lint"])
        self.assertEqual("skipped_by_user", statuses["project-build"])
        self.assertTrue(all(
            row["status"] == "skipped_by_user"
            for row in result["checks"]
            if row["id"] != "project-lint"
        ))

    def test_workspace_effect_requires_second_gate(self) -> None:
        self._write_json("package.json", {"scripts": {"lint": "eslint ."}})
        runner = RecordingRunner()

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("project-lint",),
            confirm=True,
            runner=runner,
        )

        row = next(row for row in result["checks"] if row["id"] == "project-lint")
        self.assertEqual("blocked", row["status"])
        self.assertTrue(row["details"]["allow_local_write_required"])
        self.assertEqual([], runner.calls)
        self.assertFalse(result["execution_ok"])
        self.assertEqual(1, result["exit_code"])

    def _replay_runner(self, recommendation: str, verdict: str):
        def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            output_dir = Path(argv[argv.index("--output-dir") + 1])
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "report-data.json").write_text(
                json.dumps({
                    "meta": {"task_id": "TASK", "review_range": "BASE..HEAD"},
                    "checklist": {
                        "must_not": [{"id": "must-not-1", "verdict": verdict}],
                        "must": [],
                        "matrix": {"state": "present", "entries": []},
                        "field_consistency": [],
                    },
                    "summary": {
                        "must_not_hit": 0,
                        "must_missing_impl": 0,
                        "must_uncovered": 0,
                        "matrix_missing_impl": 0,
                        "closeout_recommendation": recommendation,
                    },
                }),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(argv, 0, stdout="collected", stderr="")
        return run

    def test_spec_replay_exit_zero_with_unreviewed_verdict_needs_review(self) -> None:
        self._write_text(".trellis/spec/rules.md", "# Rules\n")

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("spec-replay",),
            confirm=True,
            allow_local_write=True,
            runner=self._replay_runner("needs-user-confirmation", "unreviewed"),
        )

        row = next(row for row in result["checks"] if row["id"] == "spec-replay")
        self.assertEqual("needs_review", row["status"])
        self.assertFalse(result["execution_ok"])

    def test_spec_replay_parses_final_machine_verdict_before_pass(self) -> None:
        self._write_text(".trellis/spec/rules.md", "# Rules\n")

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("spec-replay",),
            confirm=True,
            allow_local_write=True,
            runner=self._replay_runner("allow-closeout", "clear"),
        )

        row = next(row for row in result["checks"] if row["id"] == "spec-replay")
        self.assertEqual("passed", row["status"])
        self.assertTrue(result["execution_ok"])

    def test_spec_replay_matrix_not_found_never_promotes_allow_closeout(self) -> None:
        self._write_text(".trellis/spec/rules.md", "# Rules\n")

        runner = self._replay_runner("allow-closeout", "clear")

        def absent_matrix(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            completed = runner(argv, **kwargs)
            report = Path(argv[argv.index("--output-dir") + 1]) / "report-data.json"
            payload = json.loads(report.read_text(encoding="utf-8"))
            payload["checklist"]["matrix"] = {"state": "matrix_not_found", "entries": []}
            report.write_text(json.dumps(payload), encoding="utf-8")
            return completed

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("spec-replay",),
            confirm=True,
            allow_local_write=True,
            runner=absent_matrix,
        )

        row = next(row for row in result["checks"] if row["id"] == "spec-replay")
        self.assertEqual("failed", row["status"])
        self.assertFalse(result["execution_ok"])

    def test_spec_replay_matrix_absent_and_stale_revision_never_pass(self) -> None:
        report = self.root / "outputs/skill-invocations/replay/report-data.json"
        self._write_json(
            "outputs/skill-invocations/replay/report-data.json",
            {
                "meta": {
                    "task_id": "TASK",
                    "review_range": "BASE..HEAD",
                    "repository_revision": "old-revision",
                },
                "checklist": {
                    "must_not": [],
                    "must": [],
                    "matrix": {
                        "state": "present",
                        "entries": [{"action_id": "A-1", "verdict": "matrix_absent"}],
                    },
                    "field_consistency": [],
                },
                "summary": {
                    "must_not_hit": 0,
                    "must_missing_impl": 0,
                    "must_uncovered": 0,
                    "matrix_missing_impl": 0,
                    "closeout_recommendation": "allow-closeout",
                },
            },
        )

        verdict = code_check.evaluate_spec_replay_report(
            report, "TASK", "BASE..HEAD", "current-revision"
        )

        self.assertEqual("failed", verdict.status)
        self.assertTrue(any("repository_revision" in error for error in verdict.details["errors"]))
        self.assertTrue(any("matrix" in reason for reason in verdict.details["review_reasons"]))

    def test_external_check_is_blocked_without_runner_call(self) -> None:
        runner = RecordingRunner()

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("smoke", "nf"),
            confirm=True,
            allow_local_write=True,
            runner=runner,
        )

        rows = {row["id"]: row for row in result["checks"]}
        self.assertEqual("blocked", rows["smoke"]["status"])
        self.assertEqual("blocked", rows["nf"]["status"])
        self.assertTrue(rows["smoke"]["details"]["scope_confirmation_required"])
        self.assertEqual([], runner.calls)

    def test_pr5_manual_categories_are_blocked_until_confirmed(self) -> None:
        # PR5: PERFORMANCE / SECURITY / COMPATIBILITY are manual environment
        # categories (like smoke/nf). They must be selectable and blocked
        # (scope_confirmation_required) until the user confirms scope.
        self._write_json("package.json", {"scripts": {"lint": "eslint ."}})
        runner = RecordingRunner()

        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            selected_ids=("performance", "security", "compatibility"),
            confirm=True,
            allow_local_write=True,
            runner=runner,
        )

        rows = {row["id"]: row for row in result["checks"]}
        for check_id in ("performance", "security", "compatibility"):
            self.assertEqual("blocked", rows[check_id]["status"], check_id)
            self.assertTrue(rows[check_id]["details"]["scope_confirmation_required"], check_id)
        # external_* side effects never auto-execute in MVP.
        self.assertEqual([], runner.calls)

    def test_unknown_selection_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown check ids"):
            run_code_check(self.root, "TASK", "BASE..HEAD", selected_ids=("not-real",), confirm=True)

    def test_document_governance_matches_task_by_id_name_and_title(self) -> None:
        self._task_fixture()
        task_error_codes = {
            "task_token_required",
            "task_not_found",
            "task_ambiguous",
            "task_context_missing",
            "task_context_invalid_json",
            "task_context_invalid_row",
            "task_context_unsafe_path",
            "task_context_target_missing",
            "task_context_empty",
        }
        for token in ("TASK-1", "task-name", "任务标题"):
            with self.subTest(token=token):
                result = run_code_check(
                    self.root,
                    token,
                    "BASE..HEAD",
                    selected_ids=("document-governance",),
                    confirm=True,
                )
                row = next(row for row in result["checks"] if row["id"] == "document-governance")
                codes = {finding["code"] for finding in row["details"]["findings"]}
                self.assertFalse(codes & task_error_codes)

    def test_document_governance_uses_authoritative_manifest_for_consumer_project(self) -> None:
        self._task_fixture()

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        codes = {finding["code"] for finding in row["details"]["findings"]}
        self.assertNotIn("ownership_manifest_missing", codes)

    def test_document_governance_rejects_link_like_task_context_target(self) -> None:
        self._task_fixture()
        target = self.root / ".trellis/spec/rules.md"

        with patch.object(code_check, "_is_link_like", side_effect=lambda path: path == target):
            result = run_code_check(
                self.root,
                "TASK-1",
                "BASE..HEAD",
                selected_ids=("document-governance",),
                confirm=True,
            )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        codes = {finding["code"] for finding in row["details"]["findings"]}
        self.assertIn("task_context_unsafe_path", codes)

    def test_document_governance_reports_context_and_link_failures(self) -> None:
        self._task_fixture()
        self._write_text(
            ".trellis/tasks/08-02-task/check.jsonl",
            '{"_example":"seed"}\n{"file":"../outside.md"}\nnot-json\n',
        )
        self._write_text("outputs/REPORT.md", "[missing](nested/missing.md)\n")

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        self.assertEqual("failed", row["status"])
        codes = {finding["code"] for finding in row["details"]["findings"]}
        self.assertTrue(
            {"task_context_unsafe_path", "task_context_invalid_json", "task_context_empty", "markdown_link_missing"}.issubset(codes)
        )

    def test_document_governance_reports_unowned_registered_and_writer_outputs(self) -> None:
        self._task_fixture()
        self._governance_contract_fixture(
            machine_sources=[{"path": "outputs/unowned/registered.yaml", "document_type": "registered"}],
            document_types={"registered": {"schema_version": 1}},
        )
        self._write_text(
            "pomaster/scripts/writer.py",
            'from pathlib import Path\nOUTPUT = "outputs/unowned/writer.md"\n(Path.cwd() / OUTPUT).write_text("x")\n',
        )

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        missing_paths = {
            finding["path"]
            for finding in row["details"]["findings"]
            if finding["code"] == "output_owner_missing"
        }
        self.assertIn("outputs/unowned/registered.yaml", missing_paths)
        self.assertIn("outputs/unowned/writer.md", missing_paths)

    def test_document_governance_reports_schema_contract_coverage_gaps(self) -> None:
        self._task_fixture()
        self._governance_contract_fixture(
            machine_sources=[{"path": "outputs/docs/registered.yaml", "document_type": "registered"}],
            document_types={"registered": {}, "not-indexed": {}},
            extra_schema=True,
        )

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        codes = {finding["code"] for finding in row["details"]["findings"]}
        self.assertIn("schema_contract_unindexed", codes)
        self.assertIn("schema_validation_not_executed", codes)
        self.assertIn("schema_file_unregistered", codes)

    def test_document_governance_compares_index_freshness_without_writing(self) -> None:
        self._task_fixture()
        self._governance_contract_fixture()
        from compile_indexes import IndexCompiler

        compiler = IndexCompiler(self.root, task_id="TASK-1")
        compiler.write(compiler.compile_all())
        stale = self.root / "outputs/INDEX.md"
        stale.write_text(stale.read_text(encoding="utf-8") + "\nmanual drift\n", encoding="utf-8")
        before = stale.read_bytes()

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        codes = {finding["code"] for finding in row["details"]["findings"]}
        self.assertIn("index_output_stale", codes)
        self.assertEqual(before, stale.read_bytes())

    def test_managed_spec_validation_accepts_trusted_frontend_and_backend_baselines(self) -> None:
        self._managed_spec_fixture("frontend")
        self._managed_spec_fixture("backend")

        findings = code_check._validate_managed_specs(self.root)

        self.assertFalse([
            finding for finding in findings
            if finding["code"] in {"managed_spec_catalog_invalid", "managed_spec_structure_invalid"}
        ], findings)

    def test_managed_spec_validation_reports_missing_orphaned_and_duplicate_identity(self) -> None:
        frontend = self._managed_spec_fixture("frontend")
        (frontend / "01-development-checklist-protocol.md").unlink()
        (frontend / "99-orphan-protocol.md").write_text("# orphan\n", encoding="utf-8")
        backend = self._managed_spec_fixture("backend")
        backend_index = backend / "index.md"
        backend_index.write_bytes(
            backend_index.read_text(encoding="utf-8").replace(
                "backend:project-structure-governance-protocol",
                "backend:architecture-governance-protocol",
                1,
            ).encode("utf-8"),
        )

        findings = code_check._validate_managed_specs(self.root)

        catalog = [finding for finding in findings if finding["code"] == "managed_spec_catalog_invalid"]
        self.assertGreaterEqual(len(catalog), 2, findings)
        frontend_evidence = next(
            finding["evidence"] for finding in catalog if finding["evidence"].get("missing")
        )
        self.assertIn("01-development-checklist-protocol.md", frontend_evidence["missing"])
        self.assertIn("99-orphan-protocol.md", frontend_evidence["orphaned"])
        self.assertTrue(any(
            "backend:architecture-governance-protocol" in (finding["evidence"].get("duplicate_ids") or [])
            for finding in catalog
        ))

    def test_managed_spec_validation_reports_section_order_and_duplicate_normative_text(self) -> None:
        frontend = self._managed_spec_fixture("frontend")
        protocol = frontend / "01-development-checklist-protocol.md"
        text = protocol.read_text(encoding="utf-8")
        text = text.replace("## Scope", "## TEMP", 1).replace("## Non-Scope", "## Scope", 1).replace("## TEMP", "## Non-Scope", 1)
        lines = text.splitlines()
        in_must = False
        for index, line in enumerate(lines):
            if line == "## MUST":
                in_must = True
                continue
            if in_must and line.startswith("## "):
                break
            if in_must and line.startswith("- "):
                lines.insert(index + 1, line)
                break
        protocol.write_text("\n".join(lines) + "\n", encoding="utf-8")

        findings = code_check._validate_managed_specs(self.root)
        codes = {finding["code"] for finding in findings}

        self.assertIn("managed_spec_structure_invalid", codes)
        self.assertIn("managed_spec_duplicate_normative_text", codes)
        duplicate = next(finding for finding in findings if finding["code"] == "managed_spec_duplicate_normative_text")
        self.assertEqual("review", duplicate["severity"])
        self.assertNotIn("text", duplicate["evidence"])

    def test_unmanaged_markdown_and_spec_are_excluded_from_managed_contract(self) -> None:
        self._write_text(".trellis/spec/custom/index.md", "## Wrong\n")
        self._write_text(".trellis/spec/custom/01-user-protocol.md", "## Also Wrong\n")
        self._write_text("docs/notes.md", "## MUST\n- duplicate\n- duplicate\n")

        findings = code_check._validate_managed_specs(self.root)

        self.assertEqual([], findings)

    def test_mangled_provider_protocol_is_reported_and_linked_root_is_skipped(self) -> None:
        frontend = self._managed_spec_fixture("frontend")
        protocol = frontend / "01-development-checklist-protocol.md"
        protocol.write_text("# User-owned\n\n## Wrong\n", encoding="utf-8")

        findings = code_check._validate_managed_specs(self.root)

        # Writable-spec model: the seeded index.md opts the lane in, so a mangled
        # provider protocol body is reported rather than silently skipped.
        self.assertIn(
            "managed_spec_structure_invalid", [item["code"] for item in findings]
        )

        with patch.object(code_check, "_is_link_like", side_effect=lambda path: path == frontend):
            self.assertEqual([], code_check._validate_managed_specs(self.root))

    def test_project_added_spec_files_do_not_trigger_findings(self) -> None:
        """`.trellis/spec/<lane>/` is writable; project files are ignored."""
        frontend = self._managed_spec_fixture("frontend")
        (frontend / "project-conventions.md").write_text(
            "# 项目约定\n\n本项目特定规则。\n", encoding="utf-8"
        )
        (frontend / "carline-ebr-facts.md").write_text(
            "# Carline EBR\n\n业务事实。\n", encoding="utf-8"
        )

        findings = code_check._validate_managed_specs(self.root)

        # No finding may reference a project-added file, and the project files
        # must not make the provider catalog look invalid.
        offending = [
            item for item in findings
            if "project-conventions.md" in item["path"]
            or "carline-ebr-facts.md" in item["path"]
            or item["code"] == "managed_spec_catalog_invalid"
        ]
        self.assertEqual([], offending)

    def test_authority_validation_accepts_local_external_generated_and_not_packaged(self) -> None:
        self._write_text("contracts/local.yaml", "contract: local\n")
        self._write_json("outputs/authority.yaml", {
            "authority_ref": {"identity": "contract-local", "type": "local", "path": "contracts/local.yaml"},
            "source_of_truth": [
                {"identity": "contract-external", "type": "external", "owner": "api-owner", "uri": "https://example.invalid/api"},
                {"identity": "contract-snapshot", "type": "not_packaged", "owner": "archive-owner", "repository": "archive/contracts"},
            ],
            "generated_from": {"identity": "contract-generated", "type": "generated", "owner": "tool-owner", "generator": "scripts/render.py"},
        })
        self._write_text(
            "docs/generated.md",
            "---\ngenerated_from:\n  type: generated\n  owner: docs-owner\n  generator: scripts/render.py\n---\n\n# Generated\n",
        )

        findings = code_check._validate_authority_refs(self.root)

        self.assertEqual([], findings)

    def test_authority_validation_reports_invalid_missing_unsafe_and_conflicting_refs(self) -> None:
        self._write_text("contracts/one.yaml", "contract: one\n")
        self._write_text("contracts/two.yaml", "contract: two\n")
        self._write_json("outputs/authority-a.json", {
            "authority_ref": [
                {"identity": "shared-contract", "type": "local", "path": "contracts/one.yaml"},
                {"type": "local", "path": "contracts/missing.yaml"},
                {"type": "local", "path": "../outside.yaml"},
            ],
            "source_of_truth": "contracts/one.yaml",
        })
        self._write_json("outputs/authority-b.json", {
            "authority_ref": {"identity": "shared-contract", "type": "local", "path": "contracts/two.yaml"},
            "generated_from": {"type": "generated", "owner": "tool-owner"},
        })

        findings = code_check._validate_authority_refs(self.root)
        codes = {finding["code"] for finding in findings}

        self.assertEqual(
            {"authority_ref_invalid", "authority_ref_missing", "authority_ref_conflict"},
            codes,
        )
        conflict = next(finding for finding in findings if finding["code"] == "authority_ref_conflict")
        self.assertNotIn("shared-contract", json.dumps(conflict, ensure_ascii=False))

    def test_authority_validation_classifies_broken_link_like_ref_as_unsafe(self) -> None:
        target = self.root / "contracts" / "linked.yaml"
        self._write_json("outputs/authority.json", {
            "authority_ref": {"type": "local", "path": "contracts/linked.yaml"},
        })

        with patch.object(code_check, "_is_link_like", side_effect=lambda path: path == target):
            findings = code_check._validate_authority_refs(self.root)

        self.assertEqual(["authority_ref_invalid"], [item["code"] for item in findings])
        self.assertEqual("link_like_or_escaping_path", findings[0]["evidence"]["reason"])

    def test_authority_validation_ignores_prose_backticks_and_similar_keys(self) -> None:
        self._write_text(
            "docs/notes.md",
            "# Notes\n\n`authority_ref: ../outside.yaml`\n\nsource_of_truth: missing.yaml\n",
        )
        self._write_json("outputs/feature.json", {
            "backend_authority_ref": "../outside.yaml",
            "generated_from_task_ids": ["TASK-1"],
        })

        findings = code_check._validate_authority_refs(self.root)

        self.assertEqual([], findings)

    def test_document_governance_managed_and_authority_checks_are_byte_for_byte_read_only(self) -> None:
        self._task_fixture()
        self._managed_spec_fixture("frontend")
        self._write_text("contracts/local.yaml", "contract: local\n")
        self._write_json("outputs/authority.yaml", {
            "authority_ref": {"type": "local", "path": "contracts/local.yaml"},
        })
        before = self._all_file_bytes()

        result = run_code_check(
            self.root,
            "TASK-1",
            "BASE..HEAD",
            selected_ids=("document-governance",),
            confirm=True,
        )

        row = next(row for row in result["checks"] if row["id"] == "document-governance")
        self.assertIn(row["status"], {"passed", "failed", "needs_review"})
        self.assertEqual(before, self._all_file_bytes())

    def test_explicit_receipt_is_atomic_and_cannot_escape_project(self) -> None:
        result = run_code_check(
            self.root,
            "TASK",
            "BASE..HEAD",
            output=Path("outputs/check-receipt.json"),
        )
        receipt = self.root / "outputs/check-receipt.json"
        self.assertTrue(receipt.is_file())
        stored = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertNotIn("receipt_path", stored)
        self.assertEqual("outputs/check-receipt.json", result["receipt_path"])
        with self.assertRaisesRegex(ValueError, "inside project_root"):
            run_code_check(self.root, "TASK", "BASE..HEAD", output=self.root.parent / "escape.json")

    def test_explicit_receipt_rejects_link_like_ancestor(self) -> None:
        link_like = self.root / "linked"
        link_like.mkdir()

        with patch.object(code_check, "_is_link_like", side_effect=lambda path: path == link_like):
            with self.assertRaisesRegex(ValueError, "link-like ancestor"):
                run_code_check(self.root, "TASK", "BASE..HEAD", output=Path("linked/receipt.json"))


if __name__ == "__main__":
    unittest.main()
