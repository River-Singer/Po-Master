"""Integration tests for compile_indexes.py.

Verifies that the PoMaster orchestrator-level index compiler:

* loads authoritative sources (components.lock.yaml, document-contracts.json,
  contract-index.json) from the pomaster package;
* scans discovered output artifacts and Trellis tasks;
* generates 9 markdown indexes + 1 TASK-CONTEXT-MANIFEST.yaml;
* is fail-closed before write on missing/malformed authority or task ambiguity;
* produces byte-identical reruns when inputs are unchanged.
"""
from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPILER = PACKAGE_ROOT / "scripts/compile_indexes.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"
COMPONENTS_LOCK = PACKAGE_ROOT / "manifests/components.lock.yaml"

BASELINE_SHA = "a" * 64


def _load_compiler():
    spec = importlib.util.spec_from_file_location("compile_indexes", COMPILER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {COMPILER}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _run_cli(*args, env_root: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITECODE": "1"})
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(COMPILER), "--project-root", str(env_root), *args],
        capture_output=True, text=True, env=env,
    )


class _Fixture:
    """Minimal consumer project tree with schemas, lock, and sample artifacts."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self._copy_package_schemas()
        self._write_sample_artifacts()
        self._write_trellis_task()

    def _copy_package_schemas(self) -> None:
        target_schemas = self.root / "pomaster/components/what-frontend-coding-should-do/references/schemas"
        target_schemas.mkdir(parents=True, exist_ok=True)
        for name in ("document-contracts.json", "contract-index.json"):
            (target_schemas / name).write_bytes((SCHEMA_ROOT / name).read_bytes())
        lock_target = self.root / "pomaster/manifests"
        lock_target.mkdir(parents=True, exist_ok=True)
        lock_target.joinpath("components.lock.yaml").write_bytes(COMPONENTS_LOCK.read_bytes())

    def _write_sample_artifacts(self) -> None:
        (self.root / "outputs/frontend/00_input").mkdir(parents=True, exist_ok=True)
        (self.root / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)
        (self.root / "outputs/frontend/20_verified").mkdir(parents=True, exist_ok=True)
        (self.root / "outputs/handoffs/frontend-to-backend/source").mkdir(parents=True, exist_ok=True)

        (self.root / "outputs/frontend/00_input/blueprint-baseline.yaml").write_text(
            json.dumps({
                "schema_version": 2,
                "document_type": "blueprint-baseline",
                "blueprint": {
                    "id": "BP-DEMO", "version": "1.0.0", "sha256": BASELINE_SHA,
                    "approval_state": "approved", "effective_state": "effective",
                },
            }),
            encoding="utf-8",
        )
        (self.root / "outputs/frontend/10_planned/02_process-task-interface.yaml").write_text(
            json.dumps({
                "schema_version": 3,
                "document_type": "process-task-interface-model",
                "blueprint_sha256": BASELINE_SHA,
                "processes": [],
                "tasks": [{"id": "TASK.EDIT_COST", "title": "编辑成本"}],
                "pages": [{"id": "PAGE.BUC.COST_WORKSPACE", "title": "成本工作台"}],
                "scenes": [{"id": "SCENE.COST_LIST", "page_id": "PAGE.BUC.COST_WORKSPACE"}],
                "states": [],
                "transitions": [],
            }),
            encoding="utf-8",
        )
        screen_blueprint = self.root / "outputs/frontend/10_planned/screen-blueprints/PAGE.BUC.COST_WORKSPACE.yaml"
        screen_blueprint.parent.mkdir(parents=True, exist_ok=True)
        screen_blueprint.write_text(
            json.dumps({
                "schema_version": 1,
                "document_type": "screen-blueprint",
                "page": {
                    "id": "PAGE.BUC.COST_WORKSPACE",
                    "template": {"id": "TPL.DETAIL"},
                    "regions": [],
                    "states": [],
                    "actions": [{"id": "ACTION.EDIT_COST", "title": "编辑成本"}],
                },
            }),
            encoding="utf-8",
        )
        (self.root / "outputs/frontend/10_planned/api-requirement-registry.yaml").write_text(
            json.dumps({
                "schema_version": 1,
                "document_type": "api-requirement-registry",
                "requirements": [
                    {
                        "id": "API_REQ.GET_COST_LINES",
                        "type": "query",
                        "status": "ACCEPTED",
                        "classification": "QUERY",
                        "consistency_boundary": "business_object",
                    },
                ],
            }),
            encoding="utf-8",
        )
        (self.root / "outputs/handoffs/frontend-to-backend/source/index.yaml").write_text(
            json.dumps({
                "schema_version": 3,
                "document_type": "frontend-backend-handoff-index",
                "blueprint_sha256": BASELINE_SHA,
                "feature_ids": ["FEAT.COST_EDIT"],
                "source_digest": "digest",
            }),
            encoding="utf-8",
        )

    def _write_trellis_task(self) -> None:
        task_dir = self.root / ".trellis/tasks/demo-task"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "task.json").write_text(
            json.dumps({
                "id": "demo-task",
                "name": "demo-task",
                "title": "Demo Task",
                "status": "in_progress",
            }),
            encoding="utf-8",
        )


class CompileIndexesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_compiler()

    # --- smoke ----------------------------------------------------------

    def test_cli_generates_all_indexes(self) -> None:
        result = _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertTrue(output["ok"])
        written = output["written"]
        root = self.fixture.root.resolve()
        self.assertIn(str(root / "outputs/INDEX.md"), written)
        self.assertIn(str(root / "outputs/INDEX-LIFECYCLE.md"), written)
        self.assertIn(str(root / "outputs/INDEX-ROLE.md"), written)
        self.assertIn(str(root / "outputs/INDEX-ARTIFACT.md"), written)
        self.assertIn(str(root / "outputs/INDEX-GATE.md"), written)
        self.assertIn(str(root / "outputs/INDEX-TRACEABILITY.md"), written)
        self.assertIn(str(root / "outputs/INDEX-TASK-CONTEXT.md"), written)
        self.assertIn(str(root / "outputs/INDEX-CURRENT-STATE.md"), written)
        self.assertIn(str(root / "outputs/INDEX-EXCEPTION.md"), written)
        self.assertIn(str(root / "outputs/TASK-CONTEXT-MANIFEST.yaml"), written)

    def test_missing_sources_fail_before_write(self) -> None:
        empty = self.fixture.root / "empty-project"
        empty.mkdir(parents=True, exist_ok=True)
        result = _run_cli("--task-id", "demo-task", "--dry-run", env_root=empty)
        self.assertEqual(result.returncode, 1, result.stderr)
        output = json.loads(result.stdout)
        self.assertFalse(output["ok"])
        self.assertFalse((empty / "outputs").exists())

    def test_task_id_is_required_and_ambiguity_fails_before_write(self) -> None:
        missing = _run_cli("--dry-run", env_root=self.fixture.root)
        self.assertEqual(2, missing.returncode)
        duplicate = self.fixture.root / ".trellis/tasks/duplicate"
        duplicate.mkdir(parents=True)
        duplicate.joinpath("task.json").write_text(
            json.dumps({"id": "other", "title": "demo-task", "status": "planning"}),
            encoding="utf-8",
        )
        result = _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        self.assertEqual(1, result.returncode)
        self.assertIn("ambiguous", result.stdout)
        self.assertFalse((self.fixture.root / "outputs/INDEX.md").exists())

    def test_malformed_registered_domain_artifact_fails_before_write(self) -> None:
        target = self.fixture.root / "outputs/backend/20_verified/bad.json"
        target.parent.mkdir(parents=True)
        target.write_text("{bad", encoding="utf-8")
        result = _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        self.assertEqual(1, result.returncode)
        self.assertIn("index authority preflight failed", result.stdout)
        self.assertFalse((self.fixture.root / "outputs/INDEX.md").exists())

    def test_registry_derived_scan_covers_bp_backend_and_role_invocations(self) -> None:
        documents = {
            "outputs/bp/30_publish/bp-blueprint.yaml": {"document_type": "bp-blueprint"},
            "outputs/backend/20_verified/backend-state.yaml": {"document_type": "backend-current-state"},
            "outputs/skill-invocations/20260808-120000-architecture-advisor/invocation.json": {
                "document_type": "role-skill-invocation",
            },
        }
        for relative, value in documents.items():
            path = self.fixture.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value), encoding="utf-8")
        compiler = self.module.IndexCompiler(self.fixture.root, task_id="demo-task")
        paths = {artifact.relative_path for artifact in compiler.catalog.artifacts}
        self.assertTrue(set(documents).issubset(paths))

    def test_role_invocation_requires_exact_task_review_revision_and_artifact_hashes(self) -> None:
        task_path = self.fixture.root / ".trellis/tasks/demo-task/task.json"
        task = json.loads(task_path.read_text(encoding="utf-8"))
        task.update({"review_range": "base..head", "repository_revision": "abc123"})
        task_path.write_text(json.dumps(task), encoding="utf-8")
        invocation_dir = self.fixture.root / "outputs/skill-invocations/20260808-120000-architecture-advisor"
        invocation_dir.mkdir(parents=True)
        artifacts = {"report.md": b"report\n", "summary.html": b"<p>summary</p>\n"}
        for name, payload in artifacts.items():
            invocation_dir.joinpath(name).write_bytes(payload)
        invocation = {
            "schema_version": 1,
            "document_type": "role-skill-invocation",
            "skill_id": "architecture-advisor",
            "owner_component": "what-architect-should-do",
            "task_id": "demo-task",
            "review_range": "base..head",
            "repository_revision": "abc123",
            "generated_at": "2026-08-08T12:00:00Z",
            "authority": "snapshot",
            "result": "passed",
            "source_digest": "b" * 64,
            "artifact_sha256": {name: hashlib.sha256(payload).hexdigest() for name, payload in artifacts.items()},
            "supersedes": [],
        }
        invocation_dir.joinpath("invocation.json").write_text(json.dumps(invocation), encoding="utf-8")
        compiler = self.module.IndexCompiler(self.fixture.root, task_id="demo-task")
        manifest = json.loads(compiler.compile_all(generated_at="2026-08-08T12:00:00Z")[self.module.OUTPUT_PATHS["task_manifest"]])
        self.assertEqual("current", manifest["role_invocations"][0]["freshness"])

        task.pop("review_range")
        task_path.write_text(json.dumps(task), encoding="utf-8")
        compiler = self.module.IndexCompiler(self.fixture.root, task_id="demo-task")
        manifest = json.loads(compiler.compile_all(generated_at="2026-08-08T12:00:00Z")[self.module.OUTPUT_PATHS["task_manifest"]])
        self.assertEqual("unbound", manifest["role_invocations"][0]["freshness"])

    # --- P6-1 (PM-OUT-02): invocation receipts declare their artifact roles ---

    def _qa_invocation(self, *, roles: dict | None, hashed: tuple[str, ...] = ("result-check.md", "final-report.html")) -> str:
        task_path = self.fixture.root / ".trellis/tasks/demo-task/task.json"
        task = json.loads(task_path.read_text(encoding="utf-8"))
        task.update({"review_range": "base..head", "repository_revision": "abc123"})
        task_path.write_text(json.dumps(task), encoding="utf-8")
        invocation_dir = self.fixture.root / "outputs/skill-invocations/20260808-120000-quality-architecture-gate"
        invocation_dir.mkdir(parents=True)
        artifacts = {"result-check.md": b"# result\n", "final-report.html": b"<p>final</p>\n"}
        for name, payload in artifacts.items():
            invocation_dir.joinpath(name).write_bytes(payload)
        invocation = {
            "schema_version": 1,
            "document_type": "role-skill-invocation",
            "skill_id": "quality-architecture-gate",
            "owner_component": "what-tester-should-do",
            "task_id": "demo-task",
            "review_range": "base..head",
            "repository_revision": "abc123",
            "generated_at": "2026-08-08T12:00:00Z",
            "authority": "snapshot",
            "result": "needs_review",
            "source_digest": "c" * 64,
            "artifact_sha256": {name: hashlib.sha256(artifacts[name]).hexdigest() for name in hashed},
            "supersedes": [],
        }
        if roles is not None:
            invocation["artifact_roles"] = roles
        invocation_dir.joinpath("invocation.json").write_text(json.dumps(invocation), encoding="utf-8")
        compiler = self.module.IndexCompiler(self.fixture.root, task_id="demo-task")
        manifest = json.loads(compiler.compile_all(generated_at="2026-08-08T12:00:00Z")[self.module.OUTPUT_PATHS["task_manifest"]])
        return manifest["role_invocations"][0]["freshness"]

    def test_role_invocation_accepts_declared_artifact_roles(self) -> None:
        roles = {"report": "result-check.md", "summary": "final-report.html"}
        self.assertEqual("current", self._qa_invocation(roles=roles))

    def test_qa_file_names_without_roles_stay_invalid(self) -> None:
        self.assertEqual("invalid", self._qa_invocation(roles=None))

    def test_artifact_roles_missing_hash_is_invalid(self) -> None:
        roles = {"report": "result-check.md", "summary": "final-report.html"}
        self.assertEqual("invalid", self._qa_invocation(roles=roles, hashed=("result-check.md",)))

    def test_artifact_roles_must_name_report_and_summary(self) -> None:
        self.assertEqual("invalid", self._qa_invocation(roles={"report": "result-check.md"}))

    def test_manifest_contains_task_context_slices(self) -> None:
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        manifest_path = self.fixture.root / "outputs/TASK-CONTEXT-MANIFEST.yaml"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["document_type"], "task-context-manifest")
        self.assertEqual(manifest["task_id"], "demo-task")
        self.assertIn("outputs/frontend/00_input/blueprint-baseline.yaml", manifest["context"]["read_only"])
        self.assertIn("outputs/frontend/10_planned/screen-blueprints/PAGE.BUC.COST_WORKSPACE.yaml", manifest["context"]["read_write"])
        self.assertIn("outputs/frontend/10_planned/api-requirement-registry.yaml", manifest["context"]["read_write"])
        self.assertIn("outputs/handoffs/backend-to-frontend/response.yaml", manifest["context"]["forbidden"])

    def test_traceability_links_blueprint_to_api_and_test(self) -> None:
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        trace_path = self.fixture.root / "outputs/INDEX-TRACEABILITY.md"
        text = trace_path.read_text(encoding="utf-8")
        self.assertIn("BP-DEMO", text)
        self.assertIn("API_REQ.GET_COST_LINES", text)

    def test_generated_markdown_links_resolve_from_outputs_directory(self) -> None:
        result = _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)

        for relative in self.module.OUTPUT_PATHS.values():
            if not relative.endswith(".md"):
                continue
            markdown = self.fixture.root / relative
            for target in re.findall(r"(?<!!)\[[^\]\n]+\]\(([^)]+)\)", markdown.read_text(encoding="utf-8")):
                target = target.split("#", 1)[0].split("?", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = (markdown.parent / target).resolve()
                self.assertTrue(resolved.exists(), f"{relative}: broken link {target}")

    def test_artifact_index_contains_dependency_fields(self) -> None:
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        artifact_path = self.fixture.root / "outputs/INDEX-ARTIFACT.md"
        text = artifact_path.read_text(encoding="utf-8")
        self.assertIn("文档类型", text)
        self.assertIn("上游输入", text)
        self.assertIn("下游输出", text)
        self.assertIn("门禁", text)

    def test_gate_index_covers_p0_to_p7(self) -> None:
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        gate_path = self.fixture.root / "outputs/INDEX-GATE.md"
        text = gate_path.read_text(encoding="utf-8")
        for n in range(8):
            self.assertIn(f"P{n}:", text)

    def test_byte_identical_rerun(self) -> None:
        extra_env = {"POMASTER_INDEX_TIME": "2026-08-01T12:00:00Z"}
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root, extra_env=extra_env)
        first = {
            path: (self.fixture.root / path).read_bytes()
            for path in self.module.OUTPUT_PATHS.values()
        }
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root, extra_env=extra_env)
        second = {
            path: (self.fixture.root / path).read_bytes()
            for path in self.module.OUTPUT_PATHS.values()
        }
        self.assertEqual(first, second)

    def test_default_timestamp_is_stable_across_reruns_when_sources_unchanged(self) -> None:
        # GAP-POM-002: without POMASTER_INDEX_TIME, the compiler must still reuse
        # the persisted generated_at and skip writing unchanged files.
        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        first = {
            path: (self.fixture.root / path).read_bytes()
            for path in self.module.OUTPUT_PATHS.values()
        }
        mtimes = {path: (self.fixture.root / path).stat().st_mtime_ns for path in self.module.OUTPUT_PATHS.values()}

        _run_cli("--task-id", "demo-task", env_root=self.fixture.root)
        second = {
            path: (self.fixture.root / path).read_bytes()
            for path in self.module.OUTPUT_PATHS.values()
        }
        self.assertEqual(first, second)
        for path in self.module.OUTPUT_PATHS.values():
            self.assertEqual(mtimes[path], (self.fixture.root / path).stat().st_mtime_ns, f"{path} was rewritten")

    def test_compile_all_accepts_persisted_timestamp_for_read_only_freshness(self) -> None:
        compiler = self.module.IndexCompiler(self.fixture.root, task_id="demo-task")
        persisted = "2026-08-01T12:00:00Z"

        with patch.object(self.module, "_format_timestamp", side_effect=AssertionError("clock must not be read")):
            first = compiler.compile_all(generated_at=persisted)
            second = compiler.compile_all(generated_at=persisted)

        self.assertEqual(first, second)
        manifest = json.loads(first[self.module.OUTPUT_PATHS["task_manifest"]])
        self.assertEqual(persisted, manifest["generated_at"])
        self.assertEqual(manifest["generation_sha256"], compiler.generation_sha256(manifest))
        for relative, expected in manifest["generation_members"].items():
            payload = first[relative]
            if relative == self.module.OUTPUT_PATHS["root_index"]:
                payload = payload.replace(
                    manifest["generation_sha256"].encode("ascii"),
                    ("0" * 64).encode("ascii"),
                )
            self.assertEqual(expected, hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    unittest.main()
