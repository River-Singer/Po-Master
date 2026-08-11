"""Integration tests for pomaster/scripts/audit_spec_intrusion.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "scripts" / "audit_spec_intrusion.py"
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

import audit_spec_intrusion as audit  # noqa: E402


def _run(project_root: Path, *extra: str) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--project-root", str(project_root), *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.returncode, result.stdout + result.stderr


def _make_spec(root: Path, files: dict[str, str]) -> None:
    spec_root = root / ".trellis" / "spec"
    for rel, content in files.items():
        target = spec_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


class AuditSpecIntrusionTest(unittest.TestCase):
    def test_clean_spec_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "guides/index.md": "# Index\n\nSee `outputs/frontend/...`.\n",
                    "frontend/foo.md": "# Foo\n\nStable frontend fact.\n",
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 0, msg=out)
            self.assertIn("hard_fail_count: 0", out)
            self.assertIn("warning_count: 0", out)

    def test_secret_regex_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/leak.md": (
                        "# Leak\n\napi_key=AKIA1234567890ABCDEF\n"
                        "password: sup3rSecretValue!\n"
                    ),
                },
            )
            code, out = _run(root, "--json")
            self.assertEqual(code, 2, msg=out)
            payload = json.loads(out.split("\n{", 1)[0] if out.strip().startswith("{") else out)
            self.assertGreaterEqual(payload["summary"]["hard_fail_count"], 1)
            self.assertTrue(
                any(item["pattern"] == "secret_regex" for item in payload["hard_fail"]),
                msg=payload,
            )

    def test_placeholder_password_is_not_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/placeholder.md": (
                        '# Placeholder\n\npassword: ""\n'
                        "password: <replace-me>\n"
                        "token: TODO\n"
                        "api-key: your-key-here\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 0, msg=out)

    def test_jwt_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/jwt.md": (
                        "# JWT\n\nAuthorization: Bearer "
                        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.abcdef123456\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 2, msg=out)
            self.assertIn("secret_regex", out)

    def test_test_log_block_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            block = "\n".join(
                [
                    "[PASS] first test",
                    "[PASS] second test",
                    "[FAIL] third test",
                    "[INFO] info line",
                    "[DEBUG] debug line",
                    "[WARN] warn line",
                ]
            )
            _make_spec(root, {"backend/log.md": f"# Log\n\n{block}\n"})
            code, out = _run(root)
            self.assertEqual(code, 2, msg=out)
            self.assertIn("test_log_block", out)

    def test_build_metric_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "guides/metrics.md": (
                        "# Metrics\n\nbundle size: 1234\n"
                        "coverage: 87.5%\n"
                        "artifact hash: 1234567890abcdef1234567890abcdef\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 2, msg=out)
            self.assertIn("build_metric", out)

    def test_commit_diff_block_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            diff = "\n".join(
                [
                    "diff --git a/x b/x",
                    "index 1234567..89abcde 100644",
                    "@@ -1,2 +1,2 @@",
                ]
            )
            _make_spec(root, {"frontend/diff.md": f"# Diff\n\n{diff}\n"})
            code, out = _run(root)
            self.assertEqual(code, 2, msg=out)
            self.assertIn("commit_diff_block", out)

    def test_long_hash_outside_context_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/hash.md": (
                        "# Random\n\nabc " + "0" * 40 + " def\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 2, msg=out)
            self.assertIn("long_hash", out)

    def test_long_hash_with_digest_hint_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "guides/hashes.md": (
                        "# Hashes\n\n- source-digest sha256: " + "0" * 40 + "\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 0, msg=out)

    def test_long_hash_with_provider_or_human_tree_hash_context_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "pomaster/structure-history.md": (
                        "# Structure history\n\n"
                        "- provider_sha256 `" + "a" * 64 + "`\n"
                        "- canonical tree hash changes from `"
                        + "b" * 64 + "` to `" + "c" * 64 + "`\n"
                        "- tree_sha256\n  `" + "d" * 64 + "`\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 0, msg=out)

    def test_session_context_warning_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "guides/story.md": (
                        "# Story\n\n<system-reminder>You are ...</system-reminder>\n"
                        "Session-42 user_message: hi\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 1, msg=out)
            self.assertIn("session_context", out)
            self.assertIn("hard_fail_count: 0", out)

    def test_timestamp_and_dialog_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "guides/log.md": (
                        "# Log\n\n2026-07-29T10:15:30 something happened\n"
                        "User: hello\n"
                        "Assistant: hi there\n"
                    ),
                },
            )
            code, out = _run(root)
            self.assertEqual(code, 1, msg=out)
            self.assertIn("timestamp_line", out)
            self.assertIn("dialog_turn", out)

    def test_baseline_pollution_only_under_universal_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/pollution.md": (
                        "# Baseline\n\ntenant_acme001 uses /api/v1/orders/42.\n"
                    ),
                    "guides/project/overview.md": (
                        "# Project Overview\n\ntenant_acme001 uses /api/v1/orders/42.\n"
                    ),
                },
            )
            code, out = _run(root, "--json")
            self.assertEqual(code, 1, msg=out)
            payload = json.loads(out)
            # Universal baseline root must fire; project guides must not.
            files = {item["file"] for item in payload["warning"] if item["pattern"] == "baseline_pollution"}
            self.assertIn(".trellis/spec/frontend/pollution.md", files)
            self.assertNotIn(".trellis/spec/guides/project/overview.md", files)

    def test_json_output_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(root, {"frontend/foo.md": "# Foo\n"})
            code, out = _run(root, "--json")
            self.assertEqual(code, 0, msg=out)
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["hard_fail_count"], 0)
            self.assertIn("scanned_files", payload["summary"])

    def test_component_owner_frontend_limits_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/foo.md": "# Foo\n",
                    "backend/bar.md": (
                        "# Bar\n\npassword: sup3rSecretValue!\n"
                    ),
                    "guides/frontend/g.md": "# Guide\n",
                    "guides/backend/g.md": "# Guide\n",
                },
            )
            # Frontend-scoped scan should ignore backend secret and pass.
            code, out = _run(root, "--component-owner", "what-frontend")
            self.assertEqual(code, 0, msg=out)
            self.assertIn(".trellis/spec/frontend/**", out)
            self.assertNotIn(".trellis/spec/backend/**", out)

            # Backend-scoped scan should detect the secret.
            code, out = _run(root, "--component-owner", "what-backend")
            self.assertEqual(code, 2, msg=out)
            self.assertIn("secret_regex", out)

    def test_per_pattern_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            body = "\n".join(
                f"password: sup3rSecretValue{i:02d}" for i in range(10)
            )
            _make_spec(root, {"frontend/many.md": f"# many\n\n{body}\n"})
            code, out = _run(root, "--json")
            self.assertEqual(code, 2, msg=out)
            payload = json.loads(out)
            secret_findings = [
                item
                for item in payload["hard_fail"]
                if item["file"] == ".trellis/spec/frontend/many.md"
                and item["pattern"] == "secret_regex"
            ]
            self.assertEqual(len(secret_findings), audit.MAX_FINDINGS_PER_FILE_PER_PATTERN)

    def test_import_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(root, {"frontend/clean.md": "# ok\n"})
            report = audit.audit(root)
            self.assertEqual(report.summary["hard_fail_count"], 0)
            self.assertEqual(report.summary["warning_count"], 0)
            self.assertEqual(report.summary["scanned_files"], 1)

    def test_content_guard_profiles_allow_governance_versions_and_typed_output_refs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(root, {
                "guides/GUIDES-GOVERNANCE.md": (
                    "# Governance\n\nstructure_version: 23\n"
                    "See `outputs/frontend/20_verified/report.yaml` from 2026-08-08.\n"
                    "```text\nTODO example and C:\\Users\\Example\\project\n```\n"
                ),
                "frontend/rule.md": "# Rule\n\nMUST use project-relative evidence refs.\n",
            })

            report = audit.content_guard(root)

            self.assertEqual([], report.violations, report)
            self.assertEqual("full_snapshot", report.mode)

    def test_content_guard_flags_visible_normative_todo_with_typed_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(root, {"frontend/rule.md": "# Rule\n\nTODO decide the real contract.\n"})

            report = audit.content_guard(root)

            self.assertEqual(1, len(report.violations))
            self.assertEqual("normative_protocol", report.violations[0].profile)
            self.assertEqual("todo_fixme", report.violations[0].category)

    def test_content_guard_allows_compiler_generated_brief_v3_marker(self) -> None:
        """The POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3 marker is compiler-generated
        and required by validate_frontend_delivery.py; content-guard must not flag it
        as a version_marker violation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_spec(
                root,
                {
                    "frontend/brief.md": (
                        "<!-- POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3 -->\n"
                        "# Brief\n\nStable content.\n"
                    ),
                },
            )

            report = audit.content_guard(root)

            self.assertEqual([], report.violations, report)

    def test_content_guard_review_range_only_checks_changed_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "guard@example.invalid"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Guard Test"], cwd=root, check=True)
            _make_spec(root, {"frontend/rule.md": "# Rule\n\nTODO legacy debt.\n"})
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)
            base = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
            ).stdout.strip()
            path = root / ".trellis/spec/frontend/rule.md"
            path.write_text(path.read_text(encoding="utf-8") + "Current rule is complete.\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-m", "clean change"], cwd=root, check=True, capture_output=True)
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
            ).stdout.strip()

            report = audit.content_guard(root, f"{base}..{head}")

            self.assertEqual("changed_lines", report.mode)
            self.assertEqual([], report.violations, report)


if __name__ == "__main__":
    unittest.main()
