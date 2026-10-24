from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_ROOT = (
    REPOSITORY_ROOT
    / "components"
    / "what-backend-coding-should-do"
    / "scripts"
)
CONTRACT_PATH = SCRIPT_ROOT / "backend_guide_contract.py"
sys.path.insert(0, os.fspath(SCRIPT_ROOT))
# Reuse a cached instance instead of clobbering sys.modules: earlier-collected
# modules (e.g. tests/contracts/* executing scripts/pomaster.py) may already
# have imported backend_guide_contract, and manage_backend_lifecycle binds its
# GuideContractError at first import. Unconditionally re-executing the spec
# here used to create a second class identity and broke
# test_backend_lifecycle's assertRaises identity checks (PR-5 contract-baseline
# fallout fix - test infra only, no production change).
if "backend_guide_contract" in sys.modules:
    GUIDES = sys.modules["backend_guide_contract"]
else:
    SPEC = importlib.util.spec_from_file_location("backend_guide_contract", CONTRACT_PATH)
    assert SPEC and SPEC.loader
    GUIDES = importlib.util.module_from_spec(SPEC)
    sys.modules[SPEC.name] = GUIDES
    SPEC.loader.exec_module(GUIDES)


class BackendGuideTests(unittest.TestCase):
    EVIDENCE_PATHS = {
        "repository-code": "src/service.py",
        "migration-schema": "db/migrations/V001__orders.sql",
        "api-contract": "contracts/openapi.yaml",
        "tests": "reports/backend-tests.xml",
        "runtime-deployment": "deploy/backend.yaml",
    }

    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def run_compiler(
        self, project: Path, kind: str, *arguments: str
    ) -> subprocess.CompletedProcess[str]:
        script = SCRIPT_ROOT / f"compile_backend_{kind}.py"
        return subprocess.run(
            [
                sys.executable,
                os.fspath(script),
                "--project-root",
                os.fspath(project),
                *arguments,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def write_brief_sources(self, project: Path) -> None:
        for relative in sorted(GUIDES.REQUIRED_BRIEF_SOURCE_FILES):
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            status = (
                "referenced"
                if relative.startswith("outputs/backend/00_input/")
                else "planned"
            )
            target.write_text(
                f"# 后端计划机器源\n\n- 状态：{status}\n- 稳定 ID：SOURCE-1\n",
                encoding="utf-8",
                newline="\n",
            )

    def write_anatomy_sources(self, project: Path) -> None:
        verified = project / "outputs/backend/20_verified"
        verified.mkdir(parents=True, exist_ok=True)
        for evidence_class, relative in self.EVIDENCE_PATHS.items():
            evidence = project / relative
            evidence.parent.mkdir(parents=True, exist_ok=True)
            evidence.write_text(
                f"{evidence_class} verified evidence\n",
                encoding="utf-8",
                newline="\n",
            )
        scope = (
            "- Trellis task：task-1\n"
            "- review range：base..head\n"
            "- repository revision：abc123\n"
            "- BP baseline：BP-1\n"
        )
        for relative in sorted(GUIDES.REQUIRED_ANATOMY_SOURCE_FILES):
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            source_scope = scope if target.name == "00-verification-snapshot.md" else ""
            typed_evidence = (
                "".join(
                    f"- evidence_path[{evidence_class}]: `{evidence_path}`\n"
                    for evidence_class, evidence_path in self.EVIDENCE_PATHS.items()
                )
                if target.name == "00-verification-snapshot.md"
                else ""
            )
            target.write_text(
                "# 后端验证机器源\n\n"
                "- 状态：verified\n"
                + source_scope
                + typed_evidence
                + "- claim_id：CLAIM-1\n"
                "- evidence_path: `src/service.py`\n",
                encoding="utf-8",
                newline="\n",
            )
        receipt = verified / "receipts/task-1.md"
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(
            "# 后端维护收据\n\n"
            "- 状态：verified\n"
            + scope
            + "- 结论：changed\n",
            encoding="utf-8",
            newline="\n",
        )

    def test_safe_project_path_accepts_root_reached_through_an_alias(self) -> None:
        # Windows reaches %TEMP% through 8.3 short names (C:\Users\MAOTYK~1\...) that
        # resolve() expands; a symlinked parent is the portable equivalent. The
        # containment check must compare resolved paths on both sides.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        real = Path(temporary.name) / "real"
        (real / "project" / "outputs").mkdir(parents=True)
        alias = Path(temporary.name) / "alias"
        try:
            alias.symlink_to(real, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink unavailable: {exc}")
        root = alias / "project"
        path = GUIDES.safe_project_path(root, "outputs/BACKEND-ANATOMY.md")
        self.assertEqual(root / "outputs" / "BACKEND-ANATOMY.md", path)
        with self.assertRaises(GUIDES.GuideContractError):
            GUIDES.safe_project_path(root, "../escape.md")

    def test_brief_dry_run_confirm_check_and_byte_identity(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_brief_sources(project)
        target = project / GUIDES.GUIDES["brief"].target

        dry_run = self.run_compiler(project, "brief")
        self.assertEqual(0, dry_run.returncode, dry_run.stderr)
        self.assertFalse(target.exists())
        confirm = self.run_compiler(project, "brief", "--confirm")
        check = self.run_compiler(project, "brief", "--check")

        self.assertEqual(0, confirm.returncode, confirm.stderr)
        self.assertEqual(0, check.returncode, check.stderr)
        payload = target.read_bytes()
        text = payload.decode("utf-8")
        self.assertTrue(text.startswith("---\nid: guide:backend:brief\n"))
        self.assertIn("owner: what-backend-coding-should-do", text)
        self.assertIn("authority: canonical", text)
        self.assertIn("status: planned", text)
        self.assertIn("POMASTER-GENERATED", text)
        self.assertEqual([], GUIDES.validate_candidate(GUIDES.GUIDES["brief"], payload))

        first_mtime = target.stat().st_mtime_ns
        time.sleep(0.01)
        second = self.run_compiler(project, "brief", "--confirm")
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertEqual(payload, target.read_bytes())
        self.assertEqual(first_mtime, target.stat().st_mtime_ns)

    def test_anatomy_uses_verified_sources_and_evidence_hash(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        evidence = project / "src/service.py"
        evidence.write_text("print('verified')\n", encoding="utf-8", newline="\n")
        anatomy_source = project / "outputs/backend/20_verified/02-code-anatomy.md"
        anatomy_source.write_text(
            anatomy_source.read_text(encoding="utf-8")
            + "- evidence_path: `src/service.py`\n",
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(0, result.returncode, result.stderr)
        target = project / GUIDES.GUIDES["anatomy"].target
        text = target.read_text(encoding="utf-8")
        self.assertIn("status: verified", text)
        self.assertIn("`src/service.py`", text)
        self.assertIn(hashlib.sha256(evidence.read_bytes()).hexdigest(), text)

    def test_anatomy_blocks_mismatched_receipt_scope(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        receipts = project / "outputs/backend/20_verified/receipts"
        receipts.mkdir(exist_ok=True)
        (receipts / "task-1.md").write_text(
            "# 后端维护收据\n\n"
            "- 状态：verified\n"
            "- Trellis task：task-2\n"
            "- review range：base..head\n"
            "- repository revision：abc123\n"
            "- BP baseline：BP-1\n",
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, result.returncode)
        self.assertIn("范围不一致", result.stderr)

    def test_anatomy_uses_only_current_task_receipt_and_preserves_history(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        snapshot = project / "outputs/backend/20_verified/00-verification-snapshot.md"
        snapshot.write_text(
            snapshot.read_text(encoding="utf-8").replace(
                "- Trellis task：task-1", "- Trellis task：task-2"
            ),
            encoding="utf-8",
            newline="\n",
        )
        receipts = project / "outputs/backend/20_verified/receipts"
        historical = receipts / "task-1.md"
        historical_bytes = historical.read_bytes()
        active = receipts / "task-2.verified.md"
        active.write_text(
            "# 后端维护收据\n\n"
            "- 状态：verified\n"
            "- Trellis task：task-2\n"
            "- review range：base..head\n"
            "- repository revision：abc123\n"
            "- BP baseline：BP-1\n"
            "- 结论：changed\n",
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(0, result.returncode, result.stderr)
        anatomy = (project / GUIDES.GUIDES["anatomy"].target).read_text(
            encoding="utf-8"
        )
        self.assertNotIn("outputs/backend/20_verified/receipts/task-2.verified.md", anatomy)
        self.assertNotIn("outputs/backend/20_verified/receipts/task-1.md", anatomy)
        self.assertEqual(historical_bytes, historical.read_bytes())

    def test_anatomy_requires_receipt_and_all_five_distinct_evidence_classes(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        receipt = project / "outputs/backend/20_verified/receipts/task-1.md"
        receipt.unlink()

        missing_receipt = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, missing_receipt.returncode)
        self.assertIn("至少一份 verified maintenance receipt", missing_receipt.stderr)
        self.assertFalse((project / GUIDES.GUIDES["anatomy"].target).exists())

        self.write_anatomy_sources(project)
        snapshot = project / "outputs/backend/20_verified/00-verification-snapshot.md"
        snapshot.write_text(
            snapshot.read_text(encoding="utf-8").replace(
                "- evidence_path[runtime-deployment]: `deploy/backend.yaml`\n", ""
            ),
            encoding="utf-8",
            newline="\n",
        )

        missing_class = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, missing_class.returncode)
        self.assertIn("runtime-deployment", missing_class.stderr)

    def test_anatomy_rejects_outputs_and_generated_markdown_self_proof(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        snapshot = project / "outputs/backend/20_verified/00-verification-snapshot.md"
        snapshot.write_text(
            snapshot.read_text(encoding="utf-8").replace(
                "`src/service.py`", "`outputs/frontend/self-proof.txt`", 1
            ),
            encoding="utf-8",
            newline="\n",
        )
        self_proof = project / "outputs/frontend/self-proof.txt"
        self_proof.parent.mkdir(parents=True)
        self_proof.write_text("not original\n", encoding="utf-8")

        blocked_output = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, blocked_output.returncode)
        self.assertIn("证据引用不在允许范围", blocked_output.stderr)

        self.write_anatomy_sources(project)
        generated = project / "evidence/generated.md"
        generated.parent.mkdir()
        generated.write_text(
            "<!-- POMASTER-GENERATED: TEST; DO NOT EDIT -->\n# 生成物\n",
            encoding="utf-8",
            newline="\n",
        )
        snapshot.write_text(
            snapshot.read_text(encoding="utf-8").replace(
                "`src/service.py`", "`evidence/generated.md`", 1
            ),
            encoding="utf-8",
            newline="\n",
        )

        blocked_generated = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, blocked_generated.returncode)
        self.assertIn("generated Markdown", blocked_generated.stderr)

    def test_anatomy_failure_preserves_existing_canonical_bytes(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_anatomy_sources(project)
        first = self.run_compiler(project, "anatomy", "--confirm")
        self.assertEqual(0, first.returncode, first.stderr)
        target = project / GUIDES.GUIDES["anatomy"].target
        original = target.read_bytes()
        (project / "outputs/backend/20_verified/receipts/task-1.md").unlink()

        failed = self.run_compiler(project, "anatomy", "--confirm")

        self.assertEqual(2, failed.returncode)
        self.assertEqual(original, target.read_bytes())

    def test_migration_only_old_paths_block_new_guide(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_brief_sources(project)
        old = (
            project
            / "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md"
        )
        old.parent.mkdir(parents=True)
        old.write_text("# 旧简报\n", encoding="utf-8", newline="\n")

        result = self.run_compiler(project, "brief", "--confirm")

        self.assertEqual(2, result.returncode)
        self.assertIn("migration-only", result.stderr)
        self.assertFalse((project / GUIDES.GUIDES["brief"].target).exists())

    def test_check_reports_drift_without_writing(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.write_brief_sources(project)

        result = self.run_compiler(project, "brief", "--check")

        self.assertEqual(1, result.returncode)
        self.assertIn('"status": "drift"', result.stdout)
        self.assertFalse((project / GUIDES.GUIDES["brief"].target).exists())


if __name__ == "__main__":
    unittest.main()
