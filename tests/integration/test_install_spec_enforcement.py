"""Integration tests for pomaster/scripts/install_spec_enforcement.py.

Verify:
  1. --dry-run reports planned patches without writing.
  2. --confirm actually writes markers around injected blocks.
  3. Re-running --confirm is idempotent (marker block replaced, not duplicated).
  4. Symlinked project roots are refused.

These tests fabricate a minimal ``.claude/hooks/session-start.py`` +
``.trellis/scripts/task.py`` layout so the installer has real files to
patch without requiring the full Trellis stack.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "scripts" / "install_spec_enforcement.py"


MINIMAL_HOOK = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json
    import sys
    from io import StringIO

    def _resolve_active_task(*args, **kwargs):
        class _S: task_path=None; stale=False; source='none'
        return _S()

    def _resolve_task_dir(*args, **kwargs):
        return None

    def main():
        output = StringIO()
        output.write("<current-state>state</current-state>\\n")
        output.write(\"\"\"<ready>
    Context loaded.
    </ready>\"\"\")
        result = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": output.getvalue()}}
        print(json.dumps(result, ensure_ascii=False), flush=True)


    if __name__ == "__main__":
        main()
    """
)


MINIMAL_TASK_PY = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import argparse
    from pathlib import Path

    class Colors:
        RED='r'; GREEN='g'; YELLOW='y'

    def colored(msg, color): return msg

    def get_repo_root():
        return Path.cwd()

    def resolve_task_dir(name, root):
        return root / name

    def read_json(path):
        import json
        return json.loads(path.read_text(encoding='utf-8'))

    def write_json(path, obj):
        import json
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')

    FILE_TASK_JSON = 'task.json'


    def cmd_start(args):
        return 0


    def main():
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest='command')
        start_parser = subparsers.add_parser("start")
        start_parser.add_argument("dir")
        start_parser.set_defaults(func=cmd_start)
        list_parser = subparsers.add_parser("list")
        list_parser.set_defaults(func=lambda a: 0)
        archive_parser = subparsers.add_parser("archive")
        archive_parser.add_argument("dir")
        archive_parser.set_defaults(func=lambda a: 0)
        args = parser.parse_args()
        if hasattr(args, 'func'):
            return args.func(args)
        parser.print_help()
        return 1


    if __name__ == "__main__":
        raise SystemExit(main())
    """
)


class InstallSpecEnforcementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        hook_path = self.root / ".claude" / "hooks" / "session-start.py"
        task_path = self.root / ".trellis" / "scripts" / "task.py"
        hook_path.parent.mkdir(parents=True, exist_ok=True)
        task_path.parent.mkdir(parents=True, exist_ok=True)
        hook_path.write_text(MINIMAL_HOOK, encoding="utf-8")
        task_path.write_text(MINIMAL_TASK_PY, encoding="utf-8")
        self.hook_path = hook_path
        self.task_path = task_path

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--project-root",
                str(self.root),
                *args,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_dry_run_reports_but_does_not_write(self) -> None:
        original_hook = self.hook_path.read_bytes()
        original_task = self.task_path.read_bytes()
        result = self._run("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout.split("\n{")[0] if "{" not in result.stdout[:5] else result.stdout.split("\n[install")[0])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(len(payload["patches"]), 2)
        actions = {Path(p["path"]).resolve(): p["action"] for p in payload["patches"]}
        self.assertIn(self.hook_path.resolve(), actions)
        self.assertIn(self.task_path.resolve(), actions)
        self.assertEqual(actions[self.hook_path.resolve()], "insert")
        self.assertEqual(actions[self.task_path.resolve()], "insert")
        self.assertEqual(self.hook_path.read_bytes(), original_hook)
        self.assertEqual(self.task_path.read_bytes(), original_task)

    def test_confirm_writes_markers(self) -> None:
        result = self._run("--confirm")
        self.assertEqual(result.returncode, 0, result.stderr)
        hook_after = self.hook_path.read_text(encoding="utf-8")
        task_after = self.task_path.read_text(encoding="utf-8")
        self.assertIn("# pomaster:spec-enforcement-start", hook_after)
        self.assertIn("# pomaster:spec-enforcement-end", hook_after)
        self.assertIn("pomaster_spec_enforcement_blocks", hook_after)
        self.assertIn("# pomaster:spec-enforcement-start", task_after)
        self.assertIn("cmd_bind_spec", task_after)
        self.assertIn("bind-spec", task_after)
        # Backups exist.
        self.assertTrue(self.hook_path.with_suffix(".py.pomaster-backup").is_file())
        self.assertTrue(self.task_path.with_suffix(".py.pomaster-backup").is_file())

    def test_confirm_is_idempotent(self) -> None:
        first = self._run("--confirm")
        self.assertEqual(first.returncode, 0, first.stderr)
        text1 = self.hook_path.read_text(encoding="utf-8")
        second = self._run("--confirm")
        self.assertEqual(second.returncode, 0, second.stderr)
        text2 = self.hook_path.read_text(encoding="utf-8")
        # A second run may re-emit an identical block, but must NOT duplicate
        # the marker pair count.
        self.assertEqual(text1.count("# pomaster:spec-enforcement-start"),
                         text2.count("# pomaster:spec-enforcement-start"))

    def test_symlinked_project_root_is_refused(self) -> None:
        if os.name == "nt":
            # Windows tempdirs commonly reject symlink creation without admin;
            # skip rather than fail.
            self.skipTest("symlink creation not portable on Windows CI")
        link = Path(self.tmp.name).parent / (Path(self.tmp.name).name + "-link")
        try:
            os.symlink(self.root, link, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation not permitted here")
        try:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--project-root", str(link), "--dry-run"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("symlink", (result.stderr + result.stdout).lower())
        finally:
            link.unlink()


if __name__ == "__main__":
    unittest.main()
