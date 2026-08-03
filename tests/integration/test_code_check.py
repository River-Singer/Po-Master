from __future__ import annotations

import json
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
            },
        )
        self._write_json(
            f"{schema_root}/document-contracts.json",
            {"document_types": document_types or {}},
        )
        self._write_json(f"{schema_root}/frontend-delivery.schema.json", {"$defs": {}})
        if extra_schema:
            self._write_json(f"{schema_root}/orphan.schema.json", {"type": "object"})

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
