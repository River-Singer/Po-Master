"""Lightweight tests for the replay-against-spec skill.

These tests verify:
- SKILL.md exists and declares the required sections.
- references/spec-violation-catalog.md aligns with GUIDES-GOVERNANCE.md §3
  (禁写内容清单).
- scripts/replay.py runs against a synthetic .trellis/spec/** tree and emits
  a checklist with the expected structure.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = (
    PACKAGE_ROOT
    / "components"
    / "what-tester-should-do"
    / "skills"
    / "replay-against-spec"
)
SKILL_MD = SKILL_ROOT / "SKILL.md"
CATALOG_MD = SKILL_ROOT / "references" / "spec-violation-catalog.md"
OUTPUT_CONTRACT_MD = SKILL_ROOT / "references" / "output-contract.md"
REPLAY_SCRIPT = SKILL_ROOT / "scripts" / "replay.py"


class ReplayAgainstSpecStructureTest(unittest.TestCase):
    def test_skill_md_declares_required_sections(self) -> None:
        self.assertTrue(SKILL_MD.exists(), msg=str(SKILL_MD))
        text = SKILL_MD.read_text(encoding="utf-8")
        # Frontmatter
        self.assertIn("name: replay-against-spec", text)
        # Trigger phrases the adapter promises
        self.assertIn("/replay-against-spec", text)
        self.assertIn("复盘代码对照 spec", text)
        # Output directory contract
        self.assertIn("outputs/skill-invocations/", text)
        # Boundary with quality-architecture-gate
        self.assertIn("quality-architecture-gate", text)
        # References to other skill files
        self.assertIn("references/spec-violation-catalog.md", text)
        self.assertIn("references/output-contract.md", text)

    def test_catalog_aligns_with_guides_governance(self) -> None:
        self.assertTrue(CATALOG_MD.exists(), msg=str(CATALOG_MD))
        text = CATALOG_MD.read_text(encoding="utf-8")
        # Must reference GUIDES-GOVERNANCE.md §3 as the authoritative source
        self.assertIn("GUIDES-GOVERNANCE.md", text)
        self.assertIn("§3", text)
        # Four categories must be listed
        for header in ("类别 A", "类别 B", "类别 C", "类别 D"):
            self.assertIn(header, text)

    def test_output_contract_defines_required_files(self) -> None:
        self.assertTrue(OUTPUT_CONTRACT_MD.exists(), msg=str(OUTPUT_CONTRACT_MD))
        text = OUTPUT_CONTRACT_MD.read_text(encoding="utf-8")
        for token in ("report.md", "report-data.json", "evidence/"):
            self.assertIn(token, text)
        # Closeout recommendation vocabulary
        for token in ("allow-closeout", "block-closeout", "needs-user-confirmation"):
            self.assertIn(token, text)


class ReplayScriptSmokeTest(unittest.TestCase):
    def test_replay_emits_report_and_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = root / ".trellis" / "spec" / "frontend"
            spec.mkdir(parents=True)
            (spec / "rules.md").write_text(
                "# Rules\n\n"
                "MUST NOT use path params for session identifiers.\n\n"
                "MUST reject unauthenticated requests.\n\n"
                "禁止 在 spec 里直接写测试日志块。\n\n"
                "必须 使用 body 传递 sessionId。\n",
                encoding="utf-8",
            )
            out_dir = root / "outputs" / "skill-invocations" / "replay"
            result = subprocess.run(
                [
                    sys.executable,
                    str(REPLAY_SCRIPT),
                    "--project-root",
                    str(root),
                    "--output-dir",
                    str(out_dir),
                    "--task-id",
                    "test-task",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertTrue((out_dir / "report.md").exists())
            self.assertTrue((out_dir / "report-data.json").exists())
            self.assertTrue((out_dir / "evidence").is_dir())

            payload = json.loads((out_dir / "report-data.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["meta"]["task_id"], "test-task")
            self.assertEqual(payload["meta"]["spec_scan_scope"], ".trellis/spec/**")
            self.assertGreaterEqual(len(payload["checklist"]["must_not"]), 2)
            self.assertGreaterEqual(len(payload["checklist"]["must"]), 2)
            self.assertEqual(payload["checklist"]["matrix"]["state"], "matrix_not_found")
            self.assertEqual(
                payload["summary"]["closeout_recommendation"],
                "needs-user-confirmation",
            )

    def test_replay_picks_up_matrix_action_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = root / ".trellis" / "spec" / "frontend"
            spec.mkdir(parents=True)
            (spec / "rules.md").write_text("# Rules\n\nMUST do X.\n", encoding="utf-8")
            matrix = root / "outputs" / "frontend" / "10_planned" / "10_action-responsibility-matrix.yaml"
            matrix.parent.mkdir(parents=True)
            matrix.write_text(
                "actions:\n"
                "  - action_id: create-session\n"
                "    disposition: owned\n"
                "  - action_id: revoke-session\n"
                "    disposition: proposed\n",
                encoding="utf-8",
            )
            out_dir = root / "outputs" / "skill-invocations" / "replay"
            result = subprocess.run(
                [
                    sys.executable,
                    str(REPLAY_SCRIPT),
                    "--project-root",
                    str(root),
                    "--output-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            payload = json.loads((out_dir / "report-data.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["checklist"]["matrix"]["state"], "present")
            ids = [entry["action_id"] for entry in payload["checklist"]["matrix"]["entries"]]
            self.assertIn("create-session", ids)
            self.assertIn("revoke-session", ids)


if __name__ == "__main__":
    unittest.main()
