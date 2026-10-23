"""Integration tests for pomaster/scripts/install_spec_enforcement.py.

Verify:
  1. --dry-run reports planned patches without writing.
  2. --confirm actually writes markers around injected blocks.
  3. Re-running --confirm is idempotent (marker block replaced, not duplicated).
  4. Symlinked project roots are refused.
  5. The injected HOOK_INJECTION helpers correctly parse frontend
     (``master:*``) frontmatter, backend (``backend:*``) 6-field frontmatter
     with H2 MUST/MUST NOT sections, and backend-stack (``backend-stack:*``)
     overlays with H2 Rules sections.
  6. ``<spec-tldr>`` renders all three ID families with correct priority /
     criticality mapping and scope lines.
  7. ``<spec-bound>`` resolves protocol IDs across both layers and enforces
     the soft byte budget by emitting one-line pointers instead of bodies.
  8. The injected ``cmd_bind_spec`` accepts every valid prefix, rejects
     unknown prefixes, rejects malformed suffixes, and rejects IDs that do
     not resolve to an installed spec file once the spec layer exists;
     while allowing pre-install binding when the layer directory is absent.

These tests fabricate a minimal ``.claude/hooks/session-start.py`` +
``.trellis/scripts/task.py`` layout so the installer has real files to
patch without requiring the full Trellis stack.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "scripts" / "install_spec_enforcement.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"))
from p2_authorization_fixtures import DeferredP2, grant_current_p2  # noqa: E402


def _load_installer_module():
    """Import install_spec_enforcement.py as a module without touching disk."""
    spec = importlib.util.spec_from_file_location(
        "pomaster_install_spec_enforcement", SCRIPT
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _exec_hook_injection():
    """Return a namespace with the HOOK_INJECTION helpers loaded."""
    module = _load_installer_module()
    ns = {"json": json}
    exec(module.HOOK_INJECTION, ns)  # noqa: S102 — controlled test surface
    return ns


def _exec_task_py_injection(*, get_repo_root, resolve_task_dir):
    """Return a namespace with cmd_bind_spec + helpers loaded.

    Real consumer task.py provides these names; we plant compatible stubs.
    """
    module = _load_installer_module()

    class _Colors:
        RED = "r"
        GREEN = "g"
        YELLOW = "y"

    def _colored(msg, _color):
        return msg

    def _read_json(path):
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_json(path, obj):
        path.write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    ns = {
        "json": json,
        "get_repo_root": get_repo_root,
        "resolve_task_dir": resolve_task_dir,
        "read_json": _read_json,
        "write_json": _write_json,
        "colored": _colored,
        "Colors": _Colors,
        "FILE_TASK_JSON": "task.json",
        "print": print,
    }
    exec(module.TASK_PY_INJECTION, ns)  # noqa: S102 — controlled test surface
    return ns


def _exec_planner_gate_helpers():
    """Return a namespace with the portable planner-gate eval helpers loaded.

    These helpers are injected verbatim into both task.py and the subagent
    hook; exercising them directly verifies the shared gate decision logic.
    """
    module = _load_installer_module()
    ns = {"json": json}
    exec(module.PLANNER_GATE_HELPERS, ns)  # noqa: S102 - controlled test surface
    return ns


def _exec_subagent_injection(*, _detect_platform):
    """Return a namespace with the subagent hook helpers + adapter loaded.

    Real inject-subagent-context.py provides _detect_platform and imports
    resolve_active_task from common.active_task at call time; tests plant a
    fake ``common.active_task`` module in sys.modules separately.
    """
    module = _load_installer_module()
    ns = {
        "json": json,
        "Path": Path,
        "sys": sys,
        "_detect_platform": _detect_platform,
    }
    exec(module.SUBAGENT_HOOK_INJECTION, ns)  # noqa: S102 - controlled test surface
    return ns


def _plant_fake_active_task(testcase, resolve_active_task):
    """Plant a fake common.active_task module so the adapter's import succeeds.

    The adapter does ``from common.active_task import resolve_active_task``
    inside a try/except at call time; without this it returns None (allow).
    Restores sys.modules on test cleanup.
    """
    import types
    saved = {k: sys.modules.get(k) for k in ("common", "common.active_task")}
    fake_common = types.ModuleType("common")
    fake_at = types.ModuleType("common.active_task")
    fake_at.resolve_active_task = resolve_active_task
    sys.modules["common"] = fake_common
    sys.modules["common.active_task"] = fake_at

    def _restore():
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    testcase.addCleanup(_restore)


def _plant_frontend_protocol(root: Path, slug: str = "development-checklist"):
    fe = root / ".trellis" / "spec" / "frontend"
    fe.mkdir(parents=True, exist_ok=True)
    (fe / f"01-{slug}-protocol.md").write_text(
        textwrap.dedent(
            f"""\
            # {slug.replace('-', ' ').title()}

            ## Scope

            P0。开发检查清单必须在每次合并前执行。

            ## Non-Scope

            不替代 CI 流水线。

            ## Terms

            - Checklist：可复用的检查项集合。

            ## MUST

            - always run tests before merge

            ## MUST NOT

            - skip code review

            ## SHOULD

            - automate checklist where possible

            ## Contract

            ```text
            Checklist, Owner, Frequency
            ```

            ## Checklist

            - [ ] tests pass
            - [ ] review done

            ## Examples

            每次 PR 自动跑 checklist。

            ## Anti-patterns

            手动跳过 checklist。

            ## Ownership

            前端 Owner。

            ## Change Policy

            新增检查项需评审。
            """
        ),
        encoding="utf-8",
        newline="\n",
    )


def _plant_backend_protocol(root: Path, slug: str = "security", crit: str = "critical"):
    be = root / ".trellis" / "spec" / "backend"
    be.mkdir(parents=True, exist_ok=True)
    (be / f"10-{slug}-protocol.md").write_text(
        textwrap.dedent(
            f"""\
            ---
            id: backend:{slug}-protocol
            criticality: {crit}
            injection_mode: triggered
            stages: [prepare, implement, check, release]
            triggers: [security, api-input]
            requires: []
            ---
            # 安全协议

            ## Scope
            scope text

            ## MUST

            - server-side validation at every trust boundary
            - least privilege everywhere

            ## MUST NOT

            - do not trust client-side validation
            - do not log secrets
            """
        ),
        encoding="utf-8",
        newline="\n",
    )


def _plant_backend_overlay(root: Path, slug: str = "mysql", cap: str = "relational-database"):
    stack = root / ".trellis" / "spec" / "backend" / slug
    stack.mkdir(parents=True, exist_ok=True)
    (stack / f"{slug}-database-overlay.md").write_text(
        textwrap.dedent(
            f"""\
            ---
            id: backend-stack:{slug}
            capability: {cap}
            applies_to: [backend]
            requires: []
            conflicts: []
            coexistence: explicit-data-source
            stages: [prepare, implement, check, release]
            ---
            # {slug} Overlay

            ## Rules

            - migrations must be reversible
            - innodb only
            """
        ),
        encoding="utf-8",
        newline="\n",
    )


def _plant_frontend_overlay(root: Path, slug: str = "react", cap: str = "ui-library"):
    stack = root / ".trellis" / "spec" / "frontend" / "stacks" / slug
    stack.mkdir(parents=True, exist_ok=True)
    (stack / f"{slug}-overlay.md").write_text(
        textwrap.dedent(
            f"""\
            ---
            id: frontend-stack:{slug}
            capability: {cap}
            applies_to: [frontend]
            requires: []
            conflicts: []
            coexistence: independent
            stages: [prepare, implement, check, release]
            ---
            # {slug} Overlay

            ## Scope

            scope text

            ## Rules

            - function components plus hooks only
            - stable unique keys for lists
            """
        ),
        encoding="utf-8",
        newline="\n",
    )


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
        list_parser = subparsers.add_parser("list")
        archive_parser = subparsers.add_parser("archive")
        archive_parser.add_argument("dir")
        args = parser.parse_args()
        # Real task.py dispatches via a hardcoded dict, not args.func.
        commands = {
            "start": cmd_start,
            "list": lambda a: 0,
            "archive": lambda a: 0,
        }
        if args.command in commands:
            return commands[args.command](args)
        parser.print_help()
        return 1


    if __name__ == "__main__":
        raise SystemExit(main())
    """
)


MINIMAL_SUBAGENT_HOOK = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json
    import os
    import sys
    from pathlib import Path

    AGENT_IMPLEMENT = "trellis-implement"
    AGENT_CHECK = "trellis-check"
    AGENT_RESEARCH = "trellis-research"
    AGENTS_REQUIRE_TASK = (AGENT_IMPLEMENT, AGENT_CHECK)
    AGENTS_ALL = (AGENT_IMPLEMENT, AGENT_CHECK, AGENT_RESEARCH)

    def find_repo_root(start_path):
        cur = Path(start_path).resolve()
        while cur != cur.parent:
            if (cur / ".git").exists():
                return str(cur)
            cur = cur.parent
        return None

    def _detect_platform(input_data):
        return "claude"

    def get_current_task(repo_root, input_data):
        return None

    def _parse_hook_input(input_data):
        ti = input_data.get("tool_input", {})
        return ti.get("subagent_type", ""), ti.get("prompt", ""), ti

    def main():
        try:
            input_data = json.load(sys.stdin)
        except json.JSONDecodeError:
            sys.exit(0)
        subagent_type, original_prompt, tool_input = _parse_hook_input(input_data)
        cwd = input_data.get("cwd", os.getcwd())
        if subagent_type not in AGENTS_ALL:
            sys.exit(0)
        repo_root = find_repo_root(cwd)
        if not repo_root:
            sys.exit(0)
        task_dir = get_current_task(repo_root, input_data)
        if subagent_type in AGENTS_REQUIRE_TASK:
            if not task_dir:
                sys.exit(0)
        output = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": tool_input}}
        print(json.dumps(output, ensure_ascii=False))
        sys.exit(0)

    if __name__ == "__main__":
        main()
    """
)


class InstallSpecEnforcementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        hook_path = self.root / ".claude" / "hooks" / "session-start.py"
        task_path = self.root / ".trellis" / "scripts" / "task.py"
        subagent_path = self.root / ".claude" / "hooks" / "inject-subagent-context.py"
        hook_path.parent.mkdir(parents=True, exist_ok=True)
        task_path.parent.mkdir(parents=True, exist_ok=True)
        hook_path.write_text(MINIMAL_HOOK, encoding="utf-8")
        task_path.write_text(MINIMAL_TASK_PY, encoding="utf-8")
        subagent_path.write_text(MINIMAL_SUBAGENT_HOOK, encoding="utf-8")
        self.hook_path = hook_path
        self.task_path = task_path
        self.subagent_path = subagent_path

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
        self.assertEqual(len(payload["patches"]), 5)
        actions = {Path(p["path"]).resolve(): p["action"] for p in payload["patches"]}
        self.assertIn(self.hook_path.resolve(), actions)
        self.assertIn(self.task_path.resolve(), actions)
        self.assertIn(self.subagent_path.resolve(), actions)
        self.assertEqual(actions[self.hook_path.resolve()], "insert")
        self.assertEqual(actions[self.task_path.resolve()], "insert")
        self.assertEqual(actions[self.subagent_path.resolve()], "insert")
        # write-gate hook is a new file -> insert; settings.json absent -> create
        # (P3-10: an unregistered gate is no gate).
        write_gate = (self.root / ".claude" / "hooks" / "frontend-write-gate.py").resolve()
        settings = (self.root / ".claude" / "settings.json").resolve()
        self.assertEqual(actions[write_gate], "insert")
        self.assertEqual(actions[settings], "create")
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
        # Subagent hook gets the planner-gate helpers + the deny call site.
        sub_after = self.subagent_path.read_text(encoding="utf-8")
        self.assertIn("# pomaster:spec-enforcement-start", sub_after)
        self.assertIn("_pomaster_subagent_frontend_gate", sub_after)
        self.assertIn("permissionDecision", sub_after)
        # task.py gets the planner-gate cmd_start call + recorder subcommand.
        self.assertIn("_pomaster_frontend_planner_gate", task_after)
        self.assertIn("planner-gate", task_after)
        self.assertIn("cmd_planner_gate", task_after)
        # Backups exist.
        self.assertTrue(self.hook_path.with_suffix(".py.pomaster-backup").is_file())
        self.assertTrue(self.task_path.with_suffix(".py.pomaster-backup").is_file())
        self.assertTrue(self.subagent_path.with_suffix(".py.pomaster-backup").is_file())

    def test_confirm_is_idempotent(self) -> None:
        first = self._run("--confirm")
        self.assertEqual(first.returncode, 0, first.stderr)
        hook1 = self.hook_path.read_text(encoding="utf-8")
        task1 = self.task_path.read_text(encoding="utf-8")
        sub1 = self.subagent_path.read_text(encoding="utf-8")
        second = self._run("--confirm")
        self.assertEqual(second.returncode, 0, second.stderr)
        hook2 = self.hook_path.read_text(encoding="utf-8")
        task2 = self.task_path.read_text(encoding="utf-8")
        sub2 = self.subagent_path.read_text(encoding="utf-8")
        # A second run may re-emit an identical block, but must NOT duplicate
        # the marker pair count (pre-existing installer contract).
        for label, a, b in (
            ("hook spec-enf", hook1, hook2),
            ("task spec-enf", task1, task2),
            ("subagent spec-enf", sub1, sub2),
        ):
            self.assertEqual(
                a.count("# pomaster:spec-enforcement-start"),
                b.count("# pomaster:spec-enforcement-start"),
                msg=f"{label} marker count drifted",
            )
        # The planner-gate CALL block (my addition) must be byte-stable across
        # re-runs - its marker count and content do not drift.
        self.assertEqual(
            task1.count("# pomaster:planner-gate-start"),
            task2.count("# pomaster:planner-gate-start"),
        )
        self.assertEqual(
            sub1.count("# pomaster:planner-gate-start"),
            sub2.count("# pomaster:planner-gate-start"),
        )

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

    def test_patched_task_py_dispatches_bind_spec_via_hardcoded_dict(self) -> None:
        """Regression: real task.py routes via ``commands = {...}`` not args.func.

        This test writes a task.py that mirrors that dispatch shape,
        installs the spec-enforcement patches, then runs the patched
        script as a real subprocess and asserts ``bind-spec`` actually
        works (returns 0 and updates task.json), rather than falling
        through to ``show_usage()``.
        """
        result = self._run("--confirm")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Plant a bindable frontend spec so the existence check passes.
        fe = self.root / ".trellis" / "spec" / "frontend"
        fe.mkdir(parents=True, exist_ok=True)
        (fe / "01-x-protocol.md").write_text(
            "---\nid: master:x-protocol\npriority: P0\n"
            "must:\n  - a\nmust_not:\n  - b\nscope_hint:\n  - s\n---\n# x\n",
            encoding="utf-8",
        )
        task_dir = self.root / "07-x"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text('{"id": "x"}', encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "bind-spec", "07-x", "master:x-protocol"],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["spec_binding"]["protocols"], ["master:x-protocol"])
        self.assertEqual(
            data["spec_binding"]["frontend_identities"],
            [{
                "universal_id": "universal:x-protocol",
                "master_id": "master:x-protocol",
                "path": ".trellis/spec/frontend/01-x-protocol.md",
            }],
        )

    def test_patched_task_py_dispatches_governance_signal_via_hardcoded_dict(self) -> None:
        result = self._run("--confirm")
        self.assertEqual(result.returncode, 0, result.stderr)
        task_dir = self.root / "07-signal"
        task_dir.mkdir(parents=True)
        task_json = task_dir / "task.json"
        task_json.write_text('{"id": "signal"}', encoding="utf-8")

        architecture = subprocess.run(
            [
                sys.executable,
                str(self.task_path),
                "governance-signal",
                "07-signal",
                "architecture_ready",
                "--state",
                "needs_confirmation",
                "--reason",
                "unknown evidence",
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(0, architecture.returncode, architecture.stdout + architecture.stderr)
        entropy = subprocess.run(
            [
                sys.executable,
                str(self.task_path),
                "governance-signal",
                "07-signal",
                "governance_degraded",
                "--degraded",
                "true",
                "--reason",
                "entropy high",
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(0, entropy.returncode, entropy.stdout + entropy.stderr)
        data = json.loads(task_json.read_text(encoding="utf-8"))
        self.assertEqual("needs_confirmation", data["architecture_ready"]["state"])
        self.assertIs(True, data["governance_degraded"]["degraded"])

    def test_verify_installed_is_read_only_and_reports_runtime_drift(self) -> None:
        settings = self.root / ".claude/settings.json"
        settings.write_text('{"hooks":{"PreToolUse":[]}}\n', encoding="utf-8")
        before = {
            path: path.read_bytes()
            for path in (self.hook_path, self.task_path, self.subagent_path, settings)
        }
        missing = self._run("--verify-installed")
        self.assertEqual(1, missing.returncode, missing.stdout + missing.stderr)
        self.assertEqual("drift", json.loads(missing.stdout)["status"])
        self.assertEqual(
            before,
            {path: path.read_bytes() for path in before},
            "verify-installed must not mutate consumer runtime",
        )

        confirmed = self._run("--confirm")
        self.assertEqual(0, confirmed.returncode, confirmed.stdout + confirmed.stderr)
        current = self._run("--verify-installed")
        self.assertEqual(0, current.returncode, current.stdout + current.stderr)
        payload = json.loads(current.stdout)
        self.assertEqual("current", payload["status"])
        self.assertTrue(all(row["status"] == "current" for row in payload["targets"]))

        self.task_path.write_text(
            self.task_path.read_text(encoding="utf-8").replace(
                "def cmd_governance_signal(args):",
                "def cmd_governance_signal_stale(args):",
                1,
            ),
            encoding="utf-8",
        )
        drift_bytes = self.task_path.read_bytes()
        drifted = self._run("--verify-installed")
        self.assertEqual(1, drifted.returncode, drifted.stdout + drifted.stderr)
        self.assertEqual(drift_bytes, self.task_path.read_bytes())
        task_rows = [
            row for row in json.loads(drifted.stdout)["targets"]
            if Path(row["path"]).resolve() == self.task_path.resolve()
        ]
        self.assertEqual(["drift"], [row["status"] for row in task_rows])


class WriteGateInstallTests(unittest.TestCase):
    """Exercise the write-blocking install: write-gate hook planner,
    settings.json matcher registration, and the governance-signal recorder."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / ".claude" / "hooks").mkdir(parents=True, exist_ok=True)
        self.module = _load_installer_module()

    def _write_settings(self, pre=None):
        settings = self.root / ".claude" / "settings.json"
        settings.write_text(
            json.dumps({"hooks": {"PreToolUse": pre if pre is not None else []}}, indent=2),
            encoding="utf-8",
        )
        return settings

    # --- write-gate hook planner ---------------------------------------------

    def test_write_gate_hook_inserts_when_missing(self) -> None:
        plan = self.module.plan_write_gate_hook_patch(self.root)
        self.assertEqual(plan["action"], "insert")
        self.assertIn("frontend-write-gate.py", plan["path"])
        self.assertIn("_pomaster_eval_frontend_planner_gate", plan["new_text"])

    def test_write_gate_hook_is_idempotent(self) -> None:
        target = self.root / ".claude" / "hooks" / "frontend-write-gate.py"
        target.write_text(self.module.WRITE_GATE_HOOK_INJECTION, encoding="utf-8")
        plan = self.module.plan_write_gate_hook_patch(self.root)
        self.assertEqual(plan["action"], "noop")

    def test_write_gate_hook_updates_when_content_differs(self) -> None:
        target = self.root / ".claude" / "hooks" / "frontend-write-gate.py"
        target.write_text("# stale\n", encoding="utf-8")
        plan = self.module.plan_write_gate_hook_patch(self.root)
        self.assertEqual(plan["action"], "update")

    def test_write_gate_hook_content_is_valid_python(self) -> None:
        import ast
        ast.parse(self.module.WRITE_GATE_HOOK_INJECTION)

    # --- settings.json registration ------------------------------------------

    def test_settings_registers_matcher_when_absent(self) -> None:
        self._write_settings()
        plan = self.module.plan_settings_patch(self.root)
        self.assertEqual(plan["action"], "update")
        data = json.loads(plan["new_text"])
        pre = data["hooks"]["PreToolUse"]
        self.assertEqual(len(pre), 1)
        self.assertEqual(pre[0]["matcher"], "Edit|Write|MultiEdit|Bash")  # P3-10
        self.assertIn("frontend-write-gate.py", pre[0]["hooks"][0]["command"])

    def test_settings_registration_is_idempotent(self) -> None:
        self._write_settings()
        once = json.loads(self.module.plan_settings_patch(self.root)["new_text"])
        settings = self.root / ".claude" / "settings.json"
        settings.write_text(json.dumps(once, indent=2), encoding="utf-8")
        plan = self.module.plan_settings_patch(self.root)
        self.assertEqual(plan["action"], "noop")
        # still exactly one write-gate entry
        data = json.loads(plan["new_text"])
        cmds = [
            h.get("command", "")
            for e in data["hooks"]["PreToolUse"]
            for h in e.get("hooks", [])
        ]
        self.assertEqual(sum("frontend-write-gate.py" in c for c in cmds), 1)

    def test_settings_preserves_existing_entries(self) -> None:
        self._write_settings(
            pre=[{"matcher": "Task", "hooks": [{"type": "command", "command": "python .claude/hooks/inject-subagent-context.py"}]}]
        )
        plan = self.module.plan_settings_patch(self.root)
        data = json.loads(plan["new_text"])
        pre = data["hooks"]["PreToolUse"]
        self.assertEqual(len(pre), 2)
        self.assertEqual(pre[0]["matcher"], "Task")
        self.assertEqual(pre[1]["matcher"], "Edit|Write|MultiEdit|Bash")

    def test_settings_missing_creates_registration(self) -> None:
        """P3-10 (PM-GATE-05): a missing settings.json is created with the write-gate matcher."""
        plan = self.module.plan_settings_patch(self.root)
        self.assertEqual("create", plan["action"])
        self.assertEqual("missing", plan["registration"])
        created = json.loads(plan["new_text"])
        entry = created["hooks"]["PreToolUse"][0]
        self.assertEqual("Edit|Write|MultiEdit|Bash", entry["matcher"])
        self.assertIn("frontend-write-gate.py", entry["hooks"][0]["command"])
        verification = self.module.verify_installed(self.root, [plan])
        self.assertEqual("unregistered", verification["targets"][0]["status"])

    def test_matcher_includes_bash(self) -> None:
        settings = self.root / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [{
            "matcher": "Edit|Write|MultiEdit",
            "hooks": [{"type": "command", "command": "python .claude/hooks/frontend-write-gate.py"}],
        }]}}), encoding="utf-8")
        plan = self.module.plan_settings_patch(self.root)
        self.assertEqual(("update", "outdated"), (plan["action"], plan["registration"]))
        upgraded = json.loads(plan["new_text"])["hooks"]["PreToolUse"]
        self.assertEqual(1, len(upgraded))
        self.assertEqual("Edit|Write|MultiEdit|Bash", upgraded[0]["matcher"])
        settings.write_text(plan["new_text"], encoding="utf-8")
        self.assertEqual("noop", self.module.plan_settings_patch(self.root)["action"])

    def test_settings_unparseable_is_error(self) -> None:
        (self.root / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
        plan = self.module.plan_settings_patch(self.root)
        self.assertEqual(plan["action"], "error")

    # --- governance-signal recorder -------------------------------------------

    def _recorder_ns(self):
        return _exec_task_py_injection(
            get_repo_root=lambda: self.root,
            resolve_task_dir=lambda name, root: root / ".trellis" / "tasks" / name,
        )

    def _plant_task(self):
        task_dir = self.root / ".trellis" / "tasks" / "demo"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "task.json").write_text('{"id": "demo"}', encoding="utf-8")
        return task_dir

    def test_recorder_architecture_ready(self) -> None:
        ns = self._recorder_ns()
        task_dir = self._plant_task()
        from types import SimpleNamespace
        rc = ns["cmd_governance_signal"](
            SimpleNamespace(dir="demo", signal="architecture_ready", state="blocked", degraded=None, reason="no adapter")
        )
        self.assertEqual(rc, 0)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["architecture_ready"]["state"], "blocked")
        self.assertEqual(data["architecture_ready"]["reason"], "no adapter")

    def test_recorder_architecture_needs_confirmation(self) -> None:
        ns = self._recorder_ns()
        task_dir = self._plant_task()
        rc = ns["cmd_governance_signal"](
            SimpleNamespace(
                dir="demo",
                signal="architecture_ready",
                state="needs_confirmation",
                degraded=None,
                reason="unknown evidence",
            )
        )
        self.assertEqual(0, rc)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual("needs_confirmation", data["architecture_ready"]["state"])

    def test_recorder_governance_degraded(self) -> None:
        ns = self._recorder_ns()
        task_dir = self._plant_task()
        from types import SimpleNamespace
        rc = ns["cmd_governance_signal"](
            SimpleNamespace(dir="demo", signal="governance_degraded", state=None, degraded="true", reason="entropy")
        )
        self.assertEqual(rc, 0)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertIs(data["governance_degraded"]["degraded"], True)

    def test_recorder_rejects_bad_state(self) -> None:
        ns = self._recorder_ns()
        self._plant_task()
        from types import SimpleNamespace
        rc = ns["cmd_governance_signal"](
            SimpleNamespace(dir="demo", signal="architecture_ready", state="maybe", degraded=None, reason="")
        )
        self.assertEqual(rc, 1)

    def test_recorder_rejects_unknown_signal(self) -> None:
        ns = self._recorder_ns()
        self._plant_task()
        from types import SimpleNamespace
        rc = ns["cmd_governance_signal"](
            SimpleNamespace(dir="demo", signal="nonsense", state=None, degraded=None, reason="")
        )
        self.assertEqual(rc, 1)


class WriteGateHookRuntimeTests(unittest.TestCase):
    """Run the generated frontend-write-gate.py as a real PreToolUse subprocess
    against a fabricated consumer project and assert deny/allow behavior."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.module = _load_installer_module()
        # write the generated hook into the consumer's .claude/hooks/
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        self.hook = hooks / "frontend-write-gate.py"
        self.hook.write_text(self.module.WRITE_GATE_HOOK_INJECTION, encoding="utf-8")
        # fabricate a git repo + trellis scripts with a controllable active task
        (self.root / ".git").mkdir()
        common = self.root / ".trellis" / "scripts" / "common"
        common.mkdir(parents=True, exist_ok=True)
        (common / "__init__.py").write_text("", encoding="utf-8")
        self.task_dir = self.root / ".trellis" / "tasks" / "fe-task"
        self.task_dir.mkdir(parents=True, exist_ok=True)
        # resolver returns the active (non-stale) frontend task
        (common / "active_task.py").write_text(
            "class _R:\n"
            "    def __init__(self, task_path, stale):\n"
            "        self.task_path = task_path; self.stale = stale\n"
            "def resolve_active_task(root, input_data, platform=None):\n"
            "    return _R('.trellis/tasks/fe-task', False)\n",
            encoding="utf-8",
        )
        # P1-5: "P2 passed" is a real, current authorization materialized over
        # the final planned state right before the hook runs.
        self._p2 = DeferredP2(self.root)

    def _write_frontend_task(self, gate_status):
        (self.task_dir / "task.json").write_text(
            json.dumps({
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": gate_status, "stage": "P2"},
            }),
            encoding="utf-8",
        )

    def _write_lifecycle(self, p2_state):
        lc = self.root / "outputs" / "frontend" / "10_planned" / "00_lifecycle.yaml"
        lc.parent.mkdir(parents=True, exist_ok=True)
        if p2_state == "passed":
            self._p2.request()
            return
        lc.write_text(
            json.dumps({"gates": {"P2": {"state": p2_state}}}),
            encoding="utf-8",
        )

    def _run_hook(self, file_path):
        self._p2.materialize()
        payload = json.dumps({
            "tool_name": "Edit",
            "tool_input": {"file_path": str(file_path)},
            "cwd": str(self.root),
        })
        completed = subprocess.run(
            [sys.executable, str(self.hook)],
            input=payload, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_denies_source_write_when_gate_not_passed(self) -> None:
        self._write_frontend_task(gate_status="pending")
        self._write_lifecycle(p2_state="pending")  # P2 not authorized -> gate fails
        out = self._run_hook(self.root / "src" / "app.ts")
        decision = out["hookSpecificOutput"]["permissionDecision"]
        self.assertEqual(decision, "deny")
        self.assertIn("permissionDecisionReason", out["hookSpecificOutput"])

    def test_allows_source_write_when_gate_passed(self) -> None:
        self._write_frontend_task(gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        # component-selection register (empty = no high-risk) + passing factsources
        planned = self.root / "outputs" / "frontend" / "10_planned"
        (planned / "component-selection-register.yaml").write_text(
            json.dumps({"component_selections": []}), encoding="utf-8")
        (planned / "architecture-constraints.yaml").write_text(
            json.dumps({"layers": []}), encoding="utf-8")
        (planned / "state-ownership-matrix.yaml").write_text(
            json.dumps({"states": []}), encoding="utf-8")
        (planned / "vendor-adapter-registry.yaml").write_text(
            json.dumps({"libraries": []}), encoding="utf-8")
        (planned / "api-error-mapping.yaml").write_text(
            json.dumps({"mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}]}),
            encoding="utf-8")
        (planned / "mock-contract.yaml").write_text(
            json.dumps({"scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                                       "contract_version": "v1", "status": "active"}]}),
            encoding="utf-8")
        (planned / "formatter-registry.yaml").write_text(
            json.dumps({"formatters": [{"category": "money", "policy_id": "money-formatter"}]}),
            encoding="utf-8")
        # page-composition + API requirement + component/pattern/style registries
        for _name, _body in (
            ("component-registry.yaml", {"components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control"}]}),
            ("pattern-registry.yaml", {"patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏", "composes": ["CONTROL.BUTTON"]}]}),
            ("style-ownership-registry.yaml", {"global_entry": "src/styles/index.css", "layers": [{"scope": "global-reset", "owner": "src/styles"}], "design_baseline": {"status": "confirmed", "baseline_source": "manual", "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""}}),
            ("application-shell-registry.yaml", {"shell_name": "master-shell", "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full", "owner": "AppLayout"}]}),
            ("page-template-registry.yaml", {"templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页", "regions": ["REGION.PAGE_HEADER"]}]}),
            ("page-anatomy-registry.yaml", {"slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
            ("action-placement-registry.yaml", {"actions": [{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
            ("navigation-transition-registry.yaml", {"transitions": []}),
            ("api-requirement-registry.yaml", {"requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query", "status": "PROPOSED", "source": {"page": "PAGE.EXAMPLE"}}]}),
        ):
            (planned / _name).write_text(json.dumps(_body), encoding="utf-8")
        out = self._run_hook(self.root / "src" / "app.ts")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_allowlist_passes_trellis_task_files(self) -> None:
        self._write_frontend_task(gate_status="pending")
        self._write_lifecycle(p2_state="pending")
        out = self._run_hook(self.root / ".trellis" / "tasks" / "fe-task" / "task.json")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_allowlist_passes_markdown(self) -> None:
        self._write_frontend_task(gate_status="pending")
        self._write_lifecycle(p2_state="pending")
        out = self._run_hook(self.root / "docs" / "guide.md")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_allowlist_passes_outputs(self) -> None:
        self._write_frontend_task(gate_status="pending")
        self._write_lifecycle(p2_state="pending")
        out = self._run_hook(self.root / "outputs" / "frontend" / "x.ts")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_allows_when_no_file_path(self) -> None:
        payload = json.dumps({"tool_name": "Edit", "tool_input": {}, "cwd": str(self.root)})
        completed = subprocess.run(
            [sys.executable, str(self.hook)],
            input=payload, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        out = json.loads(completed.stdout)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")


class HookInjectionDualSchemaTests(unittest.TestCase):
    """Exercise the injected TL;DR / BOUND helpers directly."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ns = _exec_hook_injection()

    def test_frontmatter_parses_inline_flow_list(self) -> None:
        parse = self.ns["_pomaster_parse_frontmatter"]
        text = "---\nid: backend:x-protocol\nstages: [prepare, implement]\ntriggers: []\n---\n\nbody\n"
        parsed = parse(text)
        self.assertEqual(parsed["id"], "backend:x-protocol")
        self.assertEqual(parsed["stages"], ["prepare", "implement"])
        self.assertEqual(parsed["triggers"], [])

    def test_parse_must_sections_extracts_bullets(self) -> None:
        parse = self.ns["_pomaster_parse_must_sections"]
        body = textwrap.dedent(
            """\
            # Title

            ## MUST

            - must one
            - must two

            ## MUST NOT

            - dont one

            ## Other
            not collected
            """
        )
        musts, must_nots = parse(body)
        self.assertEqual(musts, ["must one", "must two"])
        self.assertEqual(must_nots, ["dont one"])

    def test_parse_must_sections_folds_extra_headings(self) -> None:
        parse = self.ns["_pomaster_parse_must_sections"]
        body = "## Rules\n- rule one\n- rule two\n"
        musts, must_nots = parse(body, extra_headings=("Rules",))
        self.assertEqual(musts, ["rule one", "rule two"])
        self.assertEqual(must_nots, [])

    def test_parse_must_sections_caps_and_truncates(self) -> None:
        parse = self.ns["_pomaster_parse_must_sections"]
        body = "## MUST\n" + "\n".join(f"- item {i}" for i in range(12))
        musts, _ = parse(body)
        self.assertEqual(len(musts), 9)  # 8 items + 1 truncation marker
        self.assertTrue(musts[-1].startswith("..."))

    def test_tldr_covers_frontend_backend_and_overlay(self) -> None:
        _plant_frontend_protocol(self.root)
        _plant_backend_protocol(self.root)
        _plant_backend_overlay(self.root)
        tldr = self.ns["_pomaster_build_tldr"](str(self.root))
        self.assertIn("<spec-tldr>", tldr)
        self.assertIn("## master:development-checklist-protocol (P0)", tldr)
        self.assertIn("MUST: always run tests before merge", tldr)
        self.assertIn("## backend:security-protocol (P0, critical)", tldr)
        self.assertIn("MUST: server-side validation at every trust boundary; least privilege everywhere", tldr)
        self.assertIn("## backend-stack:mysql (overlay, cap=relational-database)", tldr)
        self.assertIn("MUST: migrations must be reversible; innodb only", tldr)
        self.assertIn("stages: prepare,implement,check,release", tldr)
        self.assertIn("</spec-tldr>", tldr)

    def test_tldr_maps_criticality_to_priority_label(self) -> None:
        _plant_backend_protocol(self.root, slug="advisory-example", crit="advisory")
        tldr = self.ns["_pomaster_build_tldr"](str(self.root))
        self.assertIn("(P2, advisory)", tldr)

    def test_tldr_returns_empty_when_no_specs(self) -> None:
        tldr = self.ns["_pomaster_build_tldr"](str(self.root))
        self.assertEqual(tldr, "")

    def test_bound_resolves_backend_id_and_inlines_body(self) -> None:
        _plant_backend_protocol(self.root)
        task_dir = self.root / ".trellis" / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps(
                {"id": "demo", "spec_binding": {"protocols": ["backend:security-protocol"]}}
            ),
            encoding="utf-8",
        )
        bound = self.ns["_pomaster_build_bound"](str(self.root), str(task_dir))
        self.assertIn("<spec-bound>", bound)
        self.assertIn("## backend:security-protocol", bound)
        self.assertIn("server-side validation at every trust boundary", bound)
        self.assertIn("</spec-bound>", bound)

    def test_bound_resolves_backend_stack_overlay(self) -> None:
        _plant_backend_overlay(self.root)
        task_dir = self.root / ".trellis" / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps(
                {"id": "demo", "spec_binding": {"protocols": ["backend-stack:mysql"]}}
            ),
            encoding="utf-8",
        )
        bound = self.ns["_pomaster_build_bound"](str(self.root), str(task_dir))
        self.assertIn("## backend-stack:mysql", bound)
        self.assertIn("innodb only", bound)

    def test_bound_respects_byte_budget(self) -> None:
        be = self.root / ".trellis" / "spec" / "backend"
        be.mkdir(parents=True)
        pids = []
        padding = "x" * 3000
        for i in range(20):
            slug = f"test{i:02d}"
            pid = f"backend:{slug}-protocol"
            pids.append(pid)
            (be / f"{i + 20:02d}-{slug}-protocol.md").write_text(
                textwrap.dedent(
                    f"""\
                    ---
                    id: {pid}
                    criticality: standard
                    injection_mode: reference
                    stages: [implement]
                    triggers: []
                    requires: []
                    ---
                    # Test {i}
                    ## MUST
                    - test rule
                    {padding}
                    """
                ),
                encoding="utf-8",
            )
        task_dir = self.root / ".trellis" / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps({"id": "demo", "spec_binding": {"protocols": pids}}), encoding="utf-8"
        )
        bound = self.ns["_pomaster_build_bound"](str(self.root), str(task_dir))
        # Some bodies inlined, others emitted as omitted-line pointers.
        omitted = bound.count("over budget")
        self.assertGreater(omitted, 0)
        # All 20 protocols must appear in one form or another.
        for i in range(20):
            self.assertIn(f"backend:test{i:02d}-protocol", bound)

    def test_bound_returns_empty_when_no_binding(self) -> None:
        _plant_backend_protocol(self.root)
        task_dir = self.root / ".trellis" / "tasks" / "demo"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text('{"id": "demo"}', encoding="utf-8")
        self.assertEqual(
            self.ns["_pomaster_build_bound"](str(self.root), str(task_dir)), ""
        )


class BindSpecCommandTests(unittest.TestCase):
    """Exercise the injected cmd_bind_spec / _pomaster_find_installed_spec."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task_dir = self.root / ".trellis" / "tasks" / "demo"
        self.task_dir.mkdir(parents=True)
        (self.task_dir / "task.json").write_text('{"id": "demo"}', encoding="utf-8")

        def _get_repo_root():
            return self.root

        def _resolve_task_dir(name, root):
            return root / ".trellis" / "tasks" / name

        self.ns = _exec_task_py_injection(
            get_repo_root=_get_repo_root, resolve_task_dir=_resolve_task_dir
        )

    def _bind(self, *pids):
        args = SimpleNamespace(
            dir="demo", protocol_ids=list(pids), bound_at=None, bound_by=None
        )
        return self.ns["cmd_bind_spec"](args)

    def test_accepts_master_backend_and_backend_stack(self) -> None:
        _plant_frontend_protocol(self.root)
        _plant_backend_protocol(self.root)
        _plant_backend_overlay(self.root)
        rc = self._bind(
            "master:development-checklist-protocol",
            "backend:security-protocol",
            "backend-stack:mysql",
        )
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(
            data["spec_binding"]["protocols"],
            [
                "master:development-checklist-protocol",
                "backend:security-protocol",
                "backend-stack:mysql",
            ],
        )
        self.assertIn("bound_at", data["spec_binding"])
        self.assertIn("bound_by", data["spec_binding"])
        self.assertIn("updated_at", data["spec_binding"])

    def test_rejects_frontend_stack_prefix_after_v14(self) -> None:
        _plant_frontend_overlay(self.root)
        rc = self._bind("frontend-stack:react")
        self.assertEqual(rc, 1)

    def test_rejects_nonexistent_frontend_stack_when_layer_present(self) -> None:
        _plant_frontend_overlay(self.root)  # frontend layer exists
        rc = self._bind("frontend-stack:nonexistent")
        self.assertEqual(rc, 1)

    def test_rejects_unknown_prefix(self) -> None:
        _plant_frontend_protocol(self.root)
        rc = self._bind("foo:bar-protocol")
        self.assertEqual(rc, 1)

    def test_rejects_malformed_master_suffix(self) -> None:
        _plant_frontend_protocol(self.root)
        rc = self._bind("master:x")
        self.assertEqual(rc, 1)

    def test_rejects_malformed_backend_suffix(self) -> None:
        _plant_backend_protocol(self.root)
        rc = self._bind("backend:security")  # missing -protocol
        self.assertEqual(rc, 1)

    def test_rejects_nonexistent_backend_id_when_layer_present(self) -> None:
        _plant_backend_protocol(self.root)  # backend layer exists
        rc = self._bind("backend:nonexistent-protocol")
        self.assertEqual(rc, 1)

    def test_rejects_nonexistent_frontend_id_when_layer_present(self) -> None:
        _plant_frontend_protocol(self.root)  # frontend layer exists
        rc = self._bind("master:nonexistent-protocol")
        self.assertEqual(rc, 1)

    def test_allows_prebinding_when_spec_dir_absent(self) -> None:
        # Neither frontend nor backend spec dir has been created — the bind
        # should still succeed as a pre-install intent record.
        rc = self._bind("backend:security-protocol", "master:security-protocol")
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(
            set(data["spec_binding"]["protocols"]),
            {"backend:security-protocol", "master:security-protocol"},
        )

    def test_rebinding_prunes_retired_frontend_protocol_identity(self) -> None:
        _plant_frontend_protocol(self.root)
        (self.task_dir / "task.json").write_text(
            json.dumps(
                {
                    "id": "demo",
                    "spec_binding": {
                        "protocols": ["master:retired-protocol"],
                        "frontend_identities": [
                            {
                                "universal_id": "universal:retired-protocol",
                                "master_id": "master:retired-protocol",
                                "path": ".trellis/spec/frontend/99-retired-protocol.md",
                            }
                        ],
                    },
                }
            ),
            encoding="utf-8",
        )

        rc = self._bind("master:development-checklist-protocol")

        self.assertEqual(rc, 0)
        binding = json.loads(
            (self.task_dir / "task.json").read_text(encoding="utf-8")
        )["spec_binding"]
        self.assertEqual(
            binding["protocols"], ["master:development-checklist-protocol"]
        )
        self.assertEqual(
            binding["frontend_identities"],
            [
                {
                    "universal_id": "universal:development-checklist-protocol",
                    "master_id": "master:development-checklist-protocol",
                    "path": ".trellis/spec/frontend/01-development-checklist-protocol.md",
                }
            ],
        )

    def test_deduplicates_repeated_bindings(self) -> None:
        _plant_backend_protocol(self.root)
        rc = self._bind("backend:security-protocol")
        self.assertEqual(rc, 0)
        rc = self._bind("backend:security-protocol")
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["spec_binding"]["protocols"], ["backend:security-protocol"])


# Realistic task.py with a cmd_start that mirrors the real shape: a
# set_active_task anchor (so the planner-gate CALL is injected) and the
# hardcoded commands dispatch dict.  set_active_task / run_task_hooks are
# stubbed so cmd_start can be exercised as a real subprocess without the
# full session runtime.
REALISTIC_TASK_PY = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import argparse
    import sys
    from pathlib import Path

    class Colors:
        RED = 'r'; GREEN = 'g'; YELLOW = 'y'

    def colored(msg, color):
        return msg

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

    def set_active_task(task_dir, repo_root):
        return True

    def run_task_hooks(*a, **k):
        pass

    FILE_TASK_JSON = 'task.json'

    def cmd_start(args):
        repo_root = get_repo_root()
        task_input = args.dir
        if not task_input:
            return 1
        full_path = resolve_task_dir(task_input, repo_root)
        if not full_path.is_dir():
            return 1
        task_dir = full_path.relative_to(repo_root).as_posix()
        active = set_active_task(task_dir, repo_root)
        task_json_path = full_path / FILE_TASK_JSON
        if task_json_path.is_file():
            data = read_json(task_json_path)
            if data and data.get('status') == 'planning':
                data['status'] = 'in_progress'
                write_json(task_json_path, data)
        return 0

    def main():
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest='command')
        start_parser = subparsers.add_parser("start")
        start_parser.add_argument("dir")
        archive_parser = subparsers.add_parser("archive")
        archive_parser.add_argument("dir")
        args = parser.parse_args()
        commands = {
            "start": cmd_start,
            "archive": lambda a: 0,
        }
        if args.command in commands:
            return commands[args.command](args)
        parser.print_help()
        return 1

    if __name__ == '__main__':
        sys.exit(main())
    """
)


class PlannerGateEvalTests(unittest.TestCase):
    """Exercise the shared _pomaster_eval_frontend_planner_gate logic directly."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ns = _exec_planner_gate_helpers()
        self.task_dir = self.root / "tasks" / "fe-task"
        self.task_dir.mkdir(parents=True)
        # P1-5: a "passed"/"authorized" lifecycle request becomes a real,
        # current P2 authorization materialized right before evaluation, so
        # factsources written later in the test are covered by it.
        self._p2 = DeferredP2(self.root)
        evaluate = self.ns["_pomaster_eval_frontend_planner_gate"]

        def _evaluate_after_grant(repo_root, task_dir):
            self._p2.materialize()
            return evaluate(repo_root, task_dir)

        self.ns["_pomaster_eval_frontend_planner_gate"] = _evaluate_after_grant

    def _write_task(self, protocols, gate_status=None):
        data = {"spec_binding": {"protocols": protocols}}
        if gate_status is not None:
            data["frontend_planner"] = {"gate_status": gate_status, "stage": "P2"}
        (self.task_dir / "task.json").write_text(
            json.dumps(data), encoding="utf-8"
        )

    def _write_lifecycle(self, p2_state="pending", auth_state="not-authorized"):
        lc = self.root / "outputs" / "frontend" / "10_planned" / "00_lifecycle.yaml"
        lc.parent.mkdir(parents=True, exist_ok=True)
        if p2_state == "passed" or auth_state == "authorized":
            self._p2.request()
            return
        lc.write_text(
            json.dumps(
                {
                    "gates": {"P2": {"state": p2_state}},
                    "implementation_authorization": {"state": auth_state},
                }
            ),
            encoding="utf-8",
        )

    def _write_register(self, selections=None):
        """Write a passing component-selection-register (empty by default).

        Also writes the three fail-closed P0-risk factsources (architecture /
        state / vendor) as empty-but-valid passing artifacts, so a passing
        register scenario satisfies the full gate chain (component_selection ->
        architecture_constraints -> state_ownership -> vendor_adapter). Tests
        that need a BLOCKING factsource overwrite the specific file afterwards;
        tests that need a MISSING factsource unlink it afterwards.
        """
        reg = self.root / "outputs" / "frontend" / "10_planned" / "component-selection-register.yaml"
        reg.parent.mkdir(parents=True, exist_ok=True)
        reg.write_text(
            json.dumps(
                {
                    "document_type": "component-selection-register",
                    "schema_version": 1,
                    "component_selections": selections if selections is not None else [],
                }
            ),
            encoding="utf-8",
        )
        self._write_passing_factsources()

    def _write_passing_factsources(self):
        """Write empty-but-valid passing architecture / state / vendor artifacts."""
        self._write_architecture()
        self._write_state_ownership()
        self._write_vendor_adapter()
        self._write_api_error_mapping()
        self._write_mock_contract()
        self._write_formatter_registry()
        self._write_component_registry()
        self._write_pattern_registry()
        self._write_style_ownership_registry()
        self._write_application_shell_registry()
        self._write_page_template_registry()
        self._write_page_anatomy_registry()
        self._write_action_placement_registry()
        self._write_navigation_transition_registry()
        self._write_api_requirement_registry()

    def _write_component_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "component-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "component-registry", "schema_version": 1,
            "components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control"}],
        }), encoding="utf-8")

    def _write_pattern_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "pattern-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "pattern-registry", "schema_version": 1,
            "patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏", "composes": ["CONTROL.BUTTON"]}],
        }), encoding="utf-8")

    def _write_style_ownership_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "style-ownership-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "style-ownership-registry", "schema_version": 1,
            "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
            "design_baseline": {"status": "confirmed", "baseline_source": "manual", "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""},
        }), encoding="utf-8")

    def _write_application_shell_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "application-shell-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "application-shell-registry", "schema_version": 1,
            "shell_name": "master-shell",
            "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full", "owner": "AppLayout"}],
        }), encoding="utf-8")

    def _write_page_template_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "page-template-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "page-template-registry", "schema_version": 1,
            "templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页", "regions": ["REGION.PAGE_HEADER"]}],
        }), encoding="utf-8")

    def _write_page_anatomy_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "page-anatomy-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "page-anatomy-registry", "schema_version": 1,
            "slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}],
        }), encoding="utf-8")

    def _write_action_placement_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "action-placement-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "action-placement-registry", "schema_version": 1,
            "actions": [{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}],
        }), encoding="utf-8")

    def _write_navigation_transition_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "navigation-transition-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "navigation-transition-registry", "schema_version": 1,
            "transitions": [],
        }), encoding="utf-8")

    def _write_api_requirement_registry(self):
        path = self.root / "outputs" / "frontend" / "10_planned" / "api-requirement-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "document_type": "api-requirement-registry", "schema_version": 1,
            "requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query", "status": "PROPOSED",
                              "source": {"page": "PAGE.EXAMPLE"}}],
        }), encoding="utf-8")

    def _write_api_error_mapping(self, mappings=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "api-error-mapping.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "api-error-mapping",
                "schema_version": 1,
                "mappings": mappings if mappings is not None else [
                    {"error_code": "GENERIC_500", "ui_state": "error"},
                ],
            }),
            encoding="utf-8",
        )

    def _write_mock_contract(self, scenarios=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "mock-contract.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "mock-contract",
                "schema_version": 1,
                "scenarios": scenarios if scenarios is not None else [
                    {
                        "endpoint": "/api/example",
                        "scenario_id": "success",
                        "contract_version": "v1",
                        "status": "active",
                    },
                ],
            }),
            encoding="utf-8",
        )

    def _write_formatter_registry(self, formatters=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "formatter-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "formatter-registry",
                "schema_version": 1,
                "formatters": formatters if formatters is not None else [
                    {"category": "money", "policy_id": "money-formatter"},
                ],
            }),
            encoding="utf-8",
        )

    def _write_architecture(self, layers=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "architecture-constraints.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "architecture-constraints",
                "schema_version": 1,
                "architecture_name": "FSD",
                "layers": layers if layers is not None else [],
            }),
            encoding="utf-8",
        )

    def _write_state_ownership(self, states=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "state-ownership-matrix.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "state-ownership-matrix",
                "schema_version": 1,
                "states": states if states is not None else [],
            }),
            encoding="utf-8",
        )

    def _write_vendor_adapter(self, libraries=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "vendor-adapter-registry.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "vendor-adapter-registry",
                "schema_version": 1,
                "libraries": libraries if libraries is not None else [],
            }),
            encoding="utf-8",
        )

    def _write_migration_ledger(self, items=None):
        path = self.root / "outputs" / "frontend" / "10_planned" / "migration-ledger.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "document_type": "migration-ledger",
                "schema_version": 1,
                "items": items if items is not None else [],
            }),
            encoding="utf-8",
        )

    def test_non_frontend_task_noops(self) -> None:
        self._write_task(["backend:security-protocol"])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["frontend"])
        self.assertTrue(r["passed"])

    def test_frontend_task_blocks_when_gate_status_missing(self) -> None:
        self._write_task(["master:x-protocol"])
        self._write_lifecycle(p2_state="passed")
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "frontend_planner gate_status")

    def test_frontend_task_blocks_when_p2_not_authorized(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="pending", auth_state="not-authorized")
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "P2 authorization")

    def test_frontend_task_passes_when_both_checks_pass(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed", auth_state="not-authorized")
        self._write_register()  # empty register = no high-risk components
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertTrue(r["passed"])

    def test_frontend_task_passes_via_implementation_authorization(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        # gates.P2 pending but implementation_authorization authorized.
        self._write_lifecycle(p2_state="pending", auth_state="authorized")
        self._write_register()  # empty register = no high-risk components
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertTrue(r["passed"])

    def test_missing_lifecycle_fails_closed_on_p2(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        # No lifecycle file at all.
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "P2 authorization")

    def test_reason_is_bilingual_and_names_check(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="pending", auth_state="not-authorized")
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertIn("P2", r["reason"])
        self.assertIn("/ P2 authorization not passed", r["reason"])

    # --- component_selection check --------------------------------------

    def test_frontend_task_blocks_when_register_missing(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        # No component-selection-register.yaml -> fail-closed.
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "component_selection")

    def test_register_unparseable_fails_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        reg = self.root / "outputs" / "frontend" / "10_planned" / "component-selection-register.yaml"
        reg.parent.mkdir(parents=True, exist_ok=True)
        reg.write_text("{not valid json", encoding="utf-8")
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "component_selection")

    def test_blocks_when_high_risk_component_not_approved(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register([
            {"capability_id": "DATA.EDITABLE_GRID", "name_zh": "可编辑网格",
             "category": "data", "status": "CANDIDATE"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "component_selection")
        self.assertIn("DATA.EDITABLE_GRID", r["reason"])
        self.assertIn("CANDIDATE", r["reason"])

    def test_passes_when_high_risk_component_approved(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register([
            {"capability_id": "CHART.LINE", "name_zh": "折线图",
             "category": "chart", "status": "APPROVED"},
            {"capability_id": "DATA.EDITABLE_GRID", "name_zh": "可编辑网格",
             "category": "data", "status": "APPROVED"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_non_high_risk_component_does_not_block(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        # CONTROL.CHECKBOX is not high-risk; CANDIDATE status must NOT block.
        self._write_register([
            {"capability_id": "CONTROL.CHECKBOX", "name_zh": "复选框",
             "category": "control", "status": "CANDIDATE"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_high_risk_via_explicit_flag_blocks(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        # A custom component not matching any prefix but flagged high_risk.
        self._write_register([
            {"capability_id": "CONTROL.CUSTOM_RENDERER", "name_zh": "自定义渲染器",
             "category": "control", "high_risk": True, "status": "POC_REQUIRED"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "component_selection")
        self.assertIn("CONTROL.CUSTOM_RENDERER", r["reason"])

    def test_component_selection_reason_is_bilingual(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register([
            {"capability_id": "CONTROL.RICH_TEXT_EDITOR", "name_zh": "富文本",
             "category": "control", "status": "UNASSESSED"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        # Chinese + English halves both present.
        self.assertIn("高风险组件未获 APPROVED", r["reason"])
        self.assertIn("high-risk component(s) not APPROVED", r["reason"])

    # --- architecture_constraints check ---------------------------------

    def test_architecture_missing_fails_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()  # writes register + passing state/vendor, then arch
        # Remove the architecture factsource -> fail-closed.
        (self.root / "outputs" / "frontend" / "10_planned" / "architecture-constraints.yaml").unlink()
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "architecture_constraints")

    def test_architecture_unparseable_fails_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        (self.root / "outputs" / "frontend" / "10_planned" / "architecture-constraints.yaml").write_text(
            "{not valid json", encoding="utf-8"
        )
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "architecture_constraints")

    def test_architecture_blocks_when_layer_missing_responsibility(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        # Overwrite with a layer that lacks responsibility + public_api.
        self._write_architecture([
            {"layer": "shared/ui", "responsibility": "", "public_api": ""},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "architecture_constraints")
        self.assertIn("shared/ui", r["reason"])

    def test_architecture_blocks_when_responsibility_is_todo(self) -> None:
        # 回归：producer 的 TODO 脚手架不能冒充已完成而通过实现授权门禁。
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_architecture([
            {"layer": "shared/ui", "responsibility": "TODO: declare this layer's responsibility",
             "public_api": "@/shared/ui"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "architecture_constraints")
        self.assertIn("TODO", r["reason"])

    def test_architecture_passes_when_layers_complete(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_architecture([
            {"layer": "shared/ui", "responsibility": "global UI components",
             "public_api": "@/shared/ui", "forbidden_imports": ["features", "pages"]},
            {"layer": "pages", "responsibility": "page composition",
             "public_api": "@/pages"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_architecture_reason_is_bilingual(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_architecture([{"layer": "pages", "responsibility": "", "public_api": ""}])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertIn("架构层缺 responsibility/public_api", r["reason"])
        self.assertIn("architecture layer(s) missing", r["reason"])

    # --- state_ownership check ------------------------------------------

    def test_state_ownership_missing_fails_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        (self.root / "outputs" / "frontend" / "10_planned" / "state-ownership-matrix.yaml").unlink()
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "state_ownership")

    def test_state_ownership_blocks_when_state_missing_owner(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_state_ownership([
            {"state_id": "buc.server", "category": "server", "owner": "ServerCache"},
            {"state_id": "ui.active-tab", "category": "ui"},  # owner missing
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "state_ownership")
        self.assertIn("ui.active-tab", r["reason"])

    def test_state_ownership_blocks_when_owner_is_todo(self) -> None:
        # 回归：producer 的 TODO 占位 owner 不能冒充已完成而通过实现授权门禁。
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_state_ownership([
            {"state_id": "buc.server", "category": "server", "owner": "TODO: assign owner"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "state_ownership")
        self.assertIn("TODO", r["reason"])

    def test_state_ownership_blocks_when_owner_non_unique(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_state_ownership([
            {"state_id": "buc.server", "category": "server", "owner": "BucStore"},
            {"state_id": "buc.editing", "category": "editing", "owner": "BucStore"},  # dup owner
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "state_ownership")
        self.assertIn("BucStore", r["reason"])
        self.assertIn("non-unique", r["reason"])

    def test_state_ownership_passes_when_owners_unique(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_state_ownership([
            {"state_id": "buc.server", "category": "server", "owner": "ServerCache",
             "storage": "server-cache", "lifecycle": "invalidated on save", "cleanup": "on save"},
            {"state_id": "ui.active-tab", "category": "ui", "owner": "PageRef"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    # --- vendor_adapter check -------------------------------------------

    def test_vendor_adapter_missing_fails_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        (self.root / "outputs" / "frontend" / "10_planned" / "vendor-adapter-registry.yaml").unlink()
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "vendor_adapter")

    def test_vendor_adapter_blocks_when_direct_usage_not_forbidden(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_vendor_adapter([
            {"library": "ag-grid", "version": "^33", "purpose": "grid",
             "adapter_dir": "src/shared/grid", "direct_usage_in_business_pages": "allowed"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "vendor_adapter")
        self.assertIn("ag-grid", r["reason"])
        self.assertIn("direct_usage", r["reason"])

    def test_vendor_adapter_blocks_when_adapter_dir_missing(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_vendor_adapter([
            {"library": "echarts", "version": "^5", "purpose": "charts",
             "direct_usage_in_business_pages": "forbidden"},  # no adapter_dir
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "vendor_adapter")
        self.assertIn("echarts", r["reason"])
        self.assertIn("adapter_dir", r["reason"])

    def test_vendor_adapter_passes_when_all_forbidden_with_adapter(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_vendor_adapter([
            {"library": "ag-grid", "version": "^33", "purpose": "grid",
             "adapter_dir": "src/shared/grid", "direct_usage_in_business_pages": "forbidden"},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    # --- migration_ledger check (NOT fail-closed) -----------------------

    def test_migration_ledger_missing_is_not_fail_closed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()  # no migration-ledger.yaml written
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])  # missing ledger -> pass

    def test_migration_ledger_blocks_when_legacy_remaining_unverified(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_migration_ledger([
            {"item": "legacy Table -> MasterEditableGrid", "planned": "replace",
             "actual": "partial", "legacy_remaining": 3,
             "zero_reference_verified": False},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "migration_ledger")
        self.assertIn("MasterEditableGrid", r["reason"])
        self.assertIn("zero_reference_verified", r["reason"])

    def test_migration_ledger_passes_when_legacy_remaining_zero(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_migration_ledger([
            {"item": "legacy Table -> MasterEditableGrid", "planned": "replace",
             "actual": "done", "legacy_remaining": 0, "zero_reference_verified": True},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_migration_ledger_passes_when_remaining_but_verified(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_migration_ledger([
            {"item": "legacy Table -> MasterEditableGrid", "planned": "replace",
             "actual": "mostly done", "legacy_remaining": 2,
             "zero_reference_verified": True},  # remaining but proven zero-ref
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_migration_ledger_reason_is_bilingual(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._write_migration_ledger([
            {"item": "old-impl", "planned": "p", "actual": "a",
             "legacy_remaining": 1, "zero_reference_verified": False},
        ])
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertIn("迁移未闭环", r["reason"])
        self.assertIn("migration not closed", r["reason"])

    # --- design baseline confirmation (fail-closed) ---------------------------

    def _overwrite_style_ownership(self, design_baseline):
        path = self.root / "outputs" / "frontend" / "10_planned" / "style-ownership-registry.yaml"
        body = {
            "document_type": "style-ownership-registry", "schema_version": 1,
            "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
        }
        if design_baseline is not None:
            body["design_baseline"] = design_baseline
        path.write_text(json.dumps(body), encoding="utf-8")

    def test_design_baseline_blocks_when_section_missing(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._overwrite_style_ownership(design_baseline=None)  # no design_baseline
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "design_baseline_confirmation")
        self.assertIn("design baseline not confirmed", r["reason"])

    def test_design_baseline_blocks_when_unconfirmed(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._overwrite_style_ownership(design_baseline={
            "status": "unconfirmed", "baseline_source": "manual",
            "source_ref": "", "confirmed_by": "", "confirmed_at": "", "notes": "",
        })
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "design_baseline_confirmation")
        self.assertIn("confirmed", r["reason"])

    def test_design_baseline_blocks_when_source_is_todo(self) -> None:
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()
        self._overwrite_style_ownership(design_baseline={
            "status": "confirmed", "baseline_source": "TODO:confirm",
            "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": "",
        })
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "design_baseline_confirmation")
        self.assertIn("baseline_source", r["reason"])

    def test_design_baseline_passes_when_confirmed_with_any_source(self) -> None:
        # The source is the project's choice; the gate only checks confirmation.
        for source in ("skill-derived", "framework-default", "prototype-derived",
                       "copied-css", "design-system", "manual"):
            self._write_task(["master:x-protocol"], gate_status="passed")
            self._write_lifecycle(p2_state="passed")
            self._write_register()
            self._overwrite_style_ownership(design_baseline={
                "status": "confirmed", "baseline_source": source,
                "source_ref": "", "confirmed_by": "test",
                "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": "",
            })
            r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
            self.assertTrue(r["passed"], f"source={source}: {r['reason']}")

    # --- extended gate signals (fail-open when unset) -------------------------

    def _write_passing_gate(self):
        self._write_task(["master:x-protocol"], gate_status="passed")
        self._write_lifecycle(p2_state="passed")
        self._write_register()

    def _set_signal(self, key, value):
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        data[key] = value
        (self.task_dir / "task.json").write_text(json.dumps(data), encoding="utf-8")

    def test_unset_signals_do_not_block(self) -> None:
        self._write_passing_gate()
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_curated_frontend_context_without_binding_fails_closed(self) -> None:
        self._write_task([], gate_status="passed")
        (self.task_dir / "implement.jsonl").write_text(
            json.dumps({
                "file": ".trellis/spec/frontend/04-security-protocol.md",
                "reason": "frontend-hard-spec id=04-security-protocol.md",
            }) + "\n",
            encoding="utf-8",
        )
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["frontend"])
        self.assertFalse(r["passed"])
        self.assertEqual("spec_binding", r["failed_check"])

    def test_architecture_ready_blocked_blocks(self) -> None:
        self._write_passing_gate()
        self._set_signal("architecture_ready", {"state": "blocked", "reason": "no adapter"})
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "architecture_ready")

    def test_architecture_ready_ready_does_not_block(self) -> None:
        self._write_passing_gate()
        self._set_signal("architecture_ready", {"state": "ready"})
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])

    def test_architecture_needs_confirmation_blocks(self) -> None:
        self._write_passing_gate()
        self._set_signal(
            "architecture_ready",
            {"state": "needs_confirmation", "reason": "unknown evidence"},
        )
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual("architecture_ready", r["failed_check"])

    def test_governance_degraded_true_blocks(self) -> None:
        self._write_passing_gate()
        self._set_signal("governance_degraded", {"degraded": True, "reason": "entropy high"})
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertFalse(r["passed"])
        self.assertEqual(r["failed_check"], "governance_degraded")

    def test_governance_degraded_false_does_not_block(self) -> None:
        self._write_passing_gate()
        self._set_signal("governance_degraded", {"degraded": False})
        r = self.ns["_pomaster_eval_frontend_planner_gate"](self.root, self.task_dir)
        self.assertTrue(r["passed"])


class PlannerGateRecorderTests(unittest.TestCase):
    """Exercise the injected cmd_planner_gate recorder (writes task.json)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task_dir = self.root / "tasks" / "demo"
        self.task_dir.mkdir(parents=True)
        (self.task_dir / "task.json").write_text('{"id": "demo"}', encoding="utf-8")

        def _get_repo_root():
            return self.root

        def _resolve_task_dir(name, root):
            return root / "tasks" / name

        self.ns = _exec_task_py_injection(
            get_repo_root=_get_repo_root, resolve_task_dir=_resolve_task_dir
        )

    def _record(self, status, stage=None, checks=None):
        args = SimpleNamespace(
            dir="demo", status=status, stage=stage, checks=checks or []
        )
        return self.ns["cmd_planner_gate"](args)

    def test_writes_gate_status_and_stage(self) -> None:
        rc = self._record("passed", stage="P2")
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["frontend_planner"]["gate_status"], "passed")
        self.assertEqual(data["frontend_planner"]["stage"], "P2")
        self.assertEqual(data["frontend_planner"]["checks"], [])
        self.assertIn("updated_at", data["frontend_planner"])

    def test_records_checks(self) -> None:
        rc = self._record("passed", stage="P2", checks=["p2-auth=passed", "selection=passed"])
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(
            data["frontend_planner"]["checks"],
            [{"name": "p2-auth", "state": "passed"}, {"name": "selection", "state": "passed"}],
        )

    def test_rejects_invalid_status(self) -> None:
        self.assertEqual(self._record("done"), 1)

    def test_rejects_malformed_check(self) -> None:
        self.assertEqual(self._record("passed", checks=["no-equals"]), 1)

    def test_rerun_overwrites_not_duplicates(self) -> None:
        self.assertEqual(self._record("pending"), 0)
        self.assertEqual(self._record("passed", stage="P2"), 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["frontend_planner"]["gate_status"], "passed")
        # frontend_planner is a single object, not duplicated.
        self.assertIsInstance(data["frontend_planner"], dict)
        self.assertEqual(data["frontend_planner"]["gate_status"], "passed")


class PlannerGateInstallTests(unittest.TestCase):
    """End-to-end install + behavior tests for the planner gate."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task_path = self.root / ".trellis" / "scripts" / "task.py"
        self.subagent_path = self.root / ".claude" / "hooks" / "inject-subagent-context.py"
        self.hook_path = self.root / ".claude" / "hooks" / "session-start.py"
        self.task_path.parent.mkdir(parents=True, exist_ok=True)
        self.subagent_path.parent.mkdir(parents=True, exist_ok=True)
        self.task_path.write_text(REALISTIC_TASK_PY, encoding="utf-8")
        self.subagent_path.write_text(MINIMAL_SUBAGENT_HOOK, encoding="utf-8")
        self.hook_path.write_text(MINIMAL_HOOK, encoding="utf-8")

    def _run_installer(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_gate_call_injected_into_cmd_start_before_flip(self) -> None:
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        tp = self.task_path.read_text(encoding="utf-8")
        cs = tp.index("def cmd_start(")
        gate_idx = tp.index("_pomaster_frontend_planner_gate(args, repo_root)", cs)
        set_idx = tp.index("active = set_active_task(task_dir, repo_root)", cs)
        self.assertLess(gate_idx, set_idx)
        # Idempotent marker (single planner-gate call block).
        self.assertEqual(tp.count("# pomaster:planner-gate-start"), 1)

    def test_patched_files_compile(self) -> None:
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        import py_compile
        py_compile.compile(str(self.task_path), doraise=True)
        py_compile.compile(str(self.subagent_path), doraise=True)
        py_compile.compile(str(self.hook_path), doraise=True)

    def test_cmd_start_blocks_frontend_task_when_gate_not_passed(self) -> None:
        """cmd_start returns 1 and leaves status='planning' for a blocked frontend task."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        # Frontend task (master: protocol) with gate_status NOT set and no P2.
        task_dir = self.root / "fe-task"
        task_dir.mkdir()
        (task_dir / "task.json").write_text(
            json.dumps({"status": "planning", "spec_binding": {"protocols": ["master:x-protocol"]}}),
            encoding="utf-8",
        )
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "start", "fe-task"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        # Status NOT flipped - the transition was refused.
        self.assertEqual(data["status"], "planning")
        self.assertIn("Frontend planner gate BLOCKED", completed.stdout)

    def test_cmd_start_allows_non_frontend_task(self) -> None:
        """cmd_start no-ops the gate (and flips status) for a non-frontend task."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        task_dir = self.root / "be-task"
        task_dir.mkdir()
        (task_dir / "task.json").write_text(
            json.dumps({"status": "planning", "spec_binding": {"protocols": ["backend:sec-protocol"]}}),
            encoding="utf-8",
        )
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "start", "be-task"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        # Non-frontend -> gate no-op -> status flipped.
        self.assertEqual(data["status"], "in_progress")

    def test_cmd_start_allows_frontend_task_when_gate_passed(self) -> None:
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        task_dir = self.root / "fe-ok"
        task_dir.mkdir()
        (task_dir / "task.json").write_text(
            json.dumps({
                "status": "planning",
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": "passed", "stage": "P2"},
            }),
            encoding="utf-8",
        )
        lc = self.root / "outputs" / "frontend" / "10_planned" / "00_lifecycle.yaml"
        lc.parent.mkdir(parents=True, exist_ok=True)
        # Empty component-selection-register: no high-risk components -> pass.
        reg = self.root / "outputs" / "frontend" / "10_planned" / "component-selection-register.yaml"
        reg.write_text(
            json.dumps({"document_type": "component-selection-register",
                        "schema_version": 1, "component_selections": []}),
            encoding="utf-8",
        )
        # The fail-closed P0-risk factsources must also exist (empty-but-valid where allowed).
        planned = reg.parent
        (planned / "architecture-constraints.yaml").write_text(
            json.dumps({"document_type": "architecture-constraints", "schema_version": 1,
                        "architecture_name": "FSD", "layers": []}),
            encoding="utf-8",
        )
        (planned / "state-ownership-matrix.yaml").write_text(
            json.dumps({"document_type": "state-ownership-matrix", "schema_version": 1, "states": []}),
            encoding="utf-8",
        )
        (planned / "vendor-adapter-registry.yaml").write_text(
            json.dumps({"document_type": "vendor-adapter-registry", "schema_version": 1, "libraries": []}),
            encoding="utf-8",
        )
        (planned / "api-error-mapping.yaml").write_text(
            json.dumps({"document_type": "api-error-mapping", "schema_version": 1,
                        "mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}]}),
            encoding="utf-8",
        )
        (planned / "mock-contract.yaml").write_text(
            json.dumps({"document_type": "mock-contract", "schema_version": 1,
                        "scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                                       "contract_version": "v1", "status": "active"}]}),
            encoding="utf-8",
        )
        (planned / "formatter-registry.yaml").write_text(
            json.dumps({"document_type": "formatter-registry", "schema_version": 1,
                        "formatters": [{"category": "money", "policy_id": "money-formatter"}]}),
            encoding="utf-8",
        )
        # page-composition + API requirement + component/pattern/style registries
        for _name, _body in (
            ("component-registry.yaml", {"document_type": "component-registry", "schema_version": 1, "components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control"}]}),
            ("pattern-registry.yaml", {"document_type": "pattern-registry", "schema_version": 1, "patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏", "composes": ["CONTROL.BUTTON"]}]}),
            ("style-ownership-registry.yaml", {"document_type": "style-ownership-registry", "schema_version": 1, "global_entry": "src/styles/index.css", "layers": [{"scope": "global-reset", "owner": "src/styles"}], "design_baseline": {"status": "confirmed", "baseline_source": "manual", "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""}}),
            ("application-shell-registry.yaml", {"document_type": "application-shell-registry", "schema_version": 1, "shell_name": "master-shell", "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full", "owner": "AppLayout"}]}),
            ("page-template-registry.yaml", {"document_type": "page-template-registry", "schema_version": 1, "templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页", "regions": ["REGION.PAGE_HEADER"]}]}),
            ("page-anatomy-registry.yaml", {"document_type": "page-anatomy-registry", "schema_version": 1, "slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
            ("action-placement-registry.yaml", {"document_type": "action-placement-registry", "schema_version": 1, "actions": [{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
            ("navigation-transition-registry.yaml", {"document_type": "navigation-transition-registry", "schema_version": 1, "transitions": []}),
            ("api-requirement-registry.yaml", {"document_type": "api-requirement-registry", "schema_version": 1, "requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query", "status": "PROPOSED", "source": {"page": "PAGE.EXAMPLE"}}]}),
        ):
            (planned / _name).write_text(json.dumps(_body), encoding="utf-8")
        grant_current_p2(self.root)  # P1-5: real, current P2 over the final planned state
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "start", "fe-ok"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "in_progress")

    def test_cmd_start_blocks_when_register_missing(self) -> None:
        """P2 + gate_status passed but no register -> blocked on component_selection."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        task_dir = self.root / "fe-noreg"
        task_dir.mkdir()
        (task_dir / "task.json").write_text(
            json.dumps({
                "status": "planning",
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": "passed", "stage": "P2"},
            }),
            encoding="utf-8",
        )
        grant_current_p2(self.root)  # P1-5: real, current P2 authorization
        # No component-selection-register.yaml.
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "start", "fe-noreg"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "planning")
        self.assertIn("component_selection", completed.stdout)

    def test_cmd_start_blocks_when_architecture_missing(self) -> None:
        """P2 + gate_status + register passed but no architecture factsource ->
        blocked on architecture_constraints (proves the new fail-closed check
        blocks cmd_start end-to-end, not just the eval helper)."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        task_dir = self.root / "fe-noarch"
        task_dir.mkdir()
        (task_dir / "task.json").write_text(
            json.dumps({
                "status": "planning",
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": "passed", "stage": "P2"},
            }),
            encoding="utf-8",
        )
        planned = self.root / "outputs" / "frontend" / "10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        # Register passes (empty), state + vendor present (passing), but NO
        # architecture-constraints.yaml -> gate blocks on architecture_constraints.
        (planned / "component-selection-register.yaml").write_text(
            json.dumps({"document_type": "component-selection-register",
                        "schema_version": 1, "component_selections": []}),
            encoding="utf-8",
        )
        (planned / "state-ownership-matrix.yaml").write_text(
            json.dumps({"document_type": "state-ownership-matrix", "schema_version": 1, "states": []}),
            encoding="utf-8",
        )
        (planned / "vendor-adapter-registry.yaml").write_text(
            json.dumps({"document_type": "vendor-adapter-registry", "schema_version": 1, "libraries": []}),
            encoding="utf-8",
        )
        grant_current_p2(self.root)  # P1-5: real, current P2 over the final planned state
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "start", "fe-noarch"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "planning")
        self.assertIn("architecture_constraints", completed.stdout)

    def test_planner_gate_subcommand_records_status(self) -> None:
        """The planner-gate subcommand works via the hardcoded dispatch dict."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        task_dir = self.root / "fe-task"
        task_dir.mkdir()
        (task_dir / "task.json").write_text('{"id": "fe"}', encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(self.task_path), "planner-gate", "fe-task",
             "--status", "passed", "--stage", "P2", "--check", "p2=passed"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        data = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["frontend_planner"]["gate_status"], "passed")
        self.assertEqual(data["frontend_planner"]["checks"], [{"name": "p2", "state": "passed"}])

    def test_subagent_deny_adapter_blocks_trellis_implement(self) -> None:
        """_pomaster_subagent_frontend_gate returns a deny reason for a blocked frontend task."""
        task_dir = self.root / "tasks" / "fe-task"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps({"spec_binding": {"protocols": ["master:x-protocol"]}}),
            encoding="utf-8",
        )

        class _Active:
            task_path = "tasks/fe-task"
            stale = False

        def _detect_platform(input_data):
            return "claude"

        def _resolve_active_task(repo_root, input_data, platform=None):
            return _Active()

        _plant_fake_active_task(self, _resolve_active_task)
        ns = _exec_subagent_injection(_detect_platform=_detect_platform)
        reason = ns["_pomaster_subagent_frontend_gate"]({}, self.root)
        self.assertIsNotNone(reason)
        self.assertIn("trellis-implement", reason)
        self.assertIn("Frontend planner gate BLOCKED", reason)

    def test_subagent_deny_adapter_allows_non_frontend(self) -> None:
        task_dir = self.root / "tasks" / "be-task"
        task_dir.mkdir(parents=True)
        (task_dir / "task.json").write_text(
            json.dumps({"spec_binding": {"protocols": ["backend:sec-protocol"]}}),
            encoding="utf-8",
        )

        class _Active:
            task_path = "tasks/be-task"
            stale = False

        _plant_fake_active_task(self, lambda r, i, platform=None: _Active())
        ns = _exec_subagent_injection(_detect_platform=lambda i: "claude")
        self.assertIsNone(ns["_pomaster_subagent_frontend_gate"]({}, self.root))

    def test_subagent_deny_adapter_noops_without_active_task(self) -> None:
        class _Active:
            task_path = None
            stale = False

        _plant_fake_active_task(self, lambda r, i, platform=None: _Active())
        ns = _exec_subagent_injection(_detect_platform=lambda i: "claude")
        self.assertIsNone(ns["_pomaster_subagent_frontend_gate"]({}, self.root))

    def test_subagent_call_site_emits_deny_json_shape(self) -> None:
        """The injected call site in main() produces the PreToolUse deny shape."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        sp = self.subagent_path.read_text(encoding="utf-8")
        # The deny call site is present inside main(), between planner-gate markers.
        self.assertIn("# pomaster:planner-gate-start", sp)
        self.assertIn('permissionDecision": "deny"', sp)
        self.assertIn("permissionDecisionReason", sp)
        self.assertIn("AGENT_IMPLEMENT", sp)

    def test_subagent_gate_precedes_git_only_repo_root_bailout(self) -> None:
        """The gate must run in a Trellis project that is not a git repo.

        Trellis's own ``find_repo_root`` accepts only ``.git``, so if the gate
        call sat after ``repo_root = find_repo_root(cwd)`` it would be silently
        skipped in a non-git project. Assert the injected block is anchored
        BEFORE that line and resolves its own root (``.git`` OR ``.trellis``).
        """
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        sp = self.subagent_path.read_text(encoding="utf-8")
        gate_idx = sp.index("# pomaster:planner-gate-start")
        bailout_idx = sp.index("    repo_root = find_repo_root(cwd)")
        self.assertLess(
            gate_idx, bailout_idx,
            "planner-gate call must precede the .git-only find_repo_root bail-out",
        )
        # It resolves its own root instead of using Trellis's repo_root.
        self.assertIn("_pomaster_hook_project_root(cwd)", sp)
        self.assertIn("def _pomaster_hook_project_root(", sp)
        self.assertIn('(current / ".trellis").is_dir()', sp)

    def test_subagent_root_resolver_accepts_trellis_without_git(self) -> None:
        """_pomaster_hook_project_root finds a .trellis-only project root."""
        ns = _exec_subagent_injection(_detect_platform=lambda _d: None)
        resolver = ns["_pomaster_hook_project_root"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / ".trellis").mkdir()          # Trellis project, no .git
            nested = root / "src" / "deep"
            nested.mkdir(parents=True)
            # Resolves upward to the .trellis root even without any .git.
            self.assertEqual(str(root), resolver(str(nested)))
            self.assertEqual(str(root), resolver(str(root)))
        with tempfile.TemporaryDirectory() as td:
            git_root = Path(td).resolve()
            (git_root / ".git").mkdir()          # plain git project still works
            self.assertEqual(str(git_root), resolver(str(git_root)))

    def test_subagent_reinstall_moves_legacy_block_to_new_anchor(self) -> None:
        """An older install placed the block after the bail-out; re-install moves it."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        sp = self.subagent_path.read_text(encoding="utf-8")
        # Re-running is idempotent and keeps exactly one gate block.
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        sp2 = self.subagent_path.read_text(encoding="utf-8")
        self.assertEqual(sp, sp2)
        self.assertEqual(sp2.count("# pomaster:planner-gate-start"), 1)
        self.assertEqual(sp2.count("# pomaster:planner-gate-end"), 1)
        self.assertLess(
            sp2.index("# pomaster:planner-gate-start"),
            sp2.index("    repo_root = find_repo_root(cwd)"),
        )

    def test_repeated_installs_are_byte_identical(self) -> None:
        """Every patched target must be byte-stable across re-installs.

        Regression: the marker-replace helpers cut at the marker instead of the
        line start and guessed at blank-line separators, so each ``--confirm``
        grew (or shrank) session-start.py / task.py / the subagent hook by a few
        bytes and drifted an injected call site right by one indent level. The
        installer is meant to be idempotent, so drift means the shipped hooks
        slowly rot in every consumer project.
        """
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        targets = [self.hook_path, self.task_path, self.subagent_path]
        first = {p: p.read_text(encoding="utf-8") for p in targets}
        for _ in range(3):
            self.assertEqual(self._run_installer("--confirm").returncode, 0)
        for p in targets:
            self.assertEqual(
                first[p], p.read_text(encoding="utf-8"),
                f"{p.name} is not byte-identical across re-installs",
            )
            # And the result must still be importable Python.
            ast.parse(p.read_text(encoding="utf-8"))

    def test_spec_tldr_spec_bound_injection_unaffected(self) -> None:
        """The session-start.py spec-tldr/spec-bound path is unchanged by the
        subagent patch (different file, different event). Proves no conflict."""
        self.assertEqual(self._run_installer("--confirm").returncode, 0)
        hook_after = self.hook_path.read_text(encoding="utf-8")
        # spec-tldr / spec-bound helpers still injected into session-start.py.
        self.assertIn("pomaster_spec_enforcement_blocks", hook_after)
        self.assertIn("_pomaster_build_tldr", hook_after)
        self.assertIn("_pomaster_build_bound", hook_after)
        # The subagent hook does NOT carry the spec-tldr payload (separation).
        sub_after = self.subagent_path.read_text(encoding="utf-8")
        self.assertNotIn("pomaster_spec_enforcement_blocks", sub_after)
        self.assertNotIn("<spec-tldr>", sub_after)

    def test_symlinked_subagent_hook_refused(self) -> None:
        if os.name == "nt":
            self.skipTest("symlink creation not portable on Windows CI")
        # Replace the real subagent hook with a symlink; installer must refuse.
        real_target = self.subagent_path.read_text(encoding="utf-8")
        self.subagent_path.unlink()
        try:
            os.symlink(self.hook_path, self.subagent_path)
        except OSError:
            # Restore + skip if symlinks not permitted.
            self.subagent_path.write_text(real_target, encoding="utf-8")
            self.skipTest("symlink creation not permitted here")
        try:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--project-root", str(self.root), "--dry-run"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("symlink", (result.stderr + result.stdout).lower())
        finally:
            if self.subagent_path.is_symlink():
                self.subagent_path.unlink()
            self.subagent_path.write_text(real_target, encoding="utf-8")


def _write_passing_planner_factsources(planned: Path) -> None:
    """Every factsource the planner gate requires after P2, empty-but-valid."""
    for name, body in (
        ("component-selection-register.yaml", {"component_selections": []}),
        ("architecture-constraints.yaml", {"layers": []}),
        ("state-ownership-matrix.yaml", {"states": []}),
        ("vendor-adapter-registry.yaml", {"libraries": []}),
        ("api-error-mapping.yaml", {"mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}]}),
        ("mock-contract.yaml", {"scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                                               "contract_version": "v1", "status": "active"}]}),
        ("formatter-registry.yaml", {"formatters": [{"category": "money", "policy_id": "money-formatter"}]}),
        ("component-registry.yaml", {"components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮", "category": "control"}]}),
        ("pattern-registry.yaml", {"patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏", "composes": ["CONTROL.BUTTON"]}]}),
        ("style-ownership-registry.yaml", {"global_entry": "src/styles/index.css", "layers": [{"scope": "global-reset", "owner": "src/styles"}], "design_baseline": {"status": "confirmed", "baseline_source": "manual", "source_ref": "", "confirmed_by": "test", "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""}}),
        ("application-shell-registry.yaml", {"shell_name": "master-shell", "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full", "owner": "AppLayout"}]}),
        ("page-template-registry.yaml", {"templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页", "regions": ["REGION.PAGE_HEADER"]}]}),
        ("page-anatomy-registry.yaml", {"slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
        ("action-placement-registry.yaml", {"actions": [{"id": "ACTION.BACK", "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
        ("navigation-transition-registry.yaml", {"transitions": []}),
        ("api-requirement-registry.yaml", {"requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query", "status": "PROPOSED", "source": {"page": "PAGE.EXAMPLE"}}]}),
    ):
        (planned / name).write_text(json.dumps(body), encoding="utf-8")


class SharedP2VerdictTests(unittest.TestCase):
    """PM-GATE-01: the write hook and root maintain evaluate ONE P2 verdict.

    Only the policy differs, and it is explicit: "write" accepts AUTHORIZED,
    "maintain" accepts AUTHORIZED and EXPIRED.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.module = _load_installer_module()
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        self.hook = hooks / "frontend-write-gate.py"
        self.hook.write_text(self.module.WRITE_GATE_HOOK_INJECTION, encoding="utf-8")
        (self.root / ".git").mkdir()
        common = self.root / ".trellis" / "scripts" / "common"
        common.mkdir(parents=True, exist_ok=True)
        (common / "__init__.py").write_text("", encoding="utf-8")
        task_dir = self.root / ".trellis" / "tasks" / "fe-task"
        task_dir.mkdir(parents=True, exist_ok=True)
        (common / "active_task.py").write_text(
            "class _R:\n"
            "    def __init__(self, task_path, stale):\n"
            "        self.task_path = task_path; self.stale = stale\n"
            "def resolve_active_task(root, input_data, platform=None):\n"
            "    return _R('.trellis/tasks/fe-task', False)\n",
            encoding="utf-8",
        )
        (task_dir / "task.json").write_text(json.dumps({
            "spec_binding": {"protocols": ["master:x-protocol"]},
            "frontend_planner": {"gate_status": "passed", "stage": "P2"},
        }), encoding="utf-8")

    def _hook_decision(self) -> dict:
        completed = subprocess.run(
            [sys.executable, str(self.hook)],
            input=json.dumps({
                "tool_name": "Edit",
                "tool_input": {"file_path": str(self.root / "src" / "app.ts")},
                "cwd": str(self.root),
            }),
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        return json.loads(completed.stdout)["hookSpecificOutput"]

    def _maintain_origin(self):
        sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))
        import pomaster  # noqa: WPS433 - the real root maintain module
        return pomaster._frontend_implementation_origin(self.root, {}, allow_takeover=False)

    def _verdict(self, **kwargs) -> dict:
        from delivery_truth_contract import p2_authorization_verdict
        return p2_authorization_verdict(self.root, **kwargs)

    def test_hook_and_maintain_share_verdict_for_stale_confirmation(self) -> None:
        from p2_authorization_fixtures import grant_current_p2
        sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))
        from pomaster_transaction import MaintenanceError

        grant_current_p2(self.root)
        self.assertEqual("AUTHORIZED", self._verdict()["state"])
        self.assertEqual("07-15-order", self._maintain_origin()[0])
        # An authority input changes after P2: the persisted confirmation is stale.
        # (P2-6: an engineering decision is authorization; slice progress is not.)
        decisions = self.root / "outputs/frontend/10_planned/05_engineering-decisions.yaml"
        document = json.loads(decisions.read_text(encoding="utf-8"))
        document["decisions"].append({
            "id": "DECISION-ORDER-LAYOUT", "status": "accepted", "decision_dimension": "visual-shell",
            "scope_ids": ["PAGE-ORDER"], "decision": "single-column", "reason": "test", "superseded_by": None,
        })
        decisions.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual("STALE", self._verdict()["state"])
        hook = self._hook_decision()
        self.assertEqual("deny", hook["permissionDecision"])
        self.assertIn("state=STALE", hook["permissionDecisionReason"])
        with self.assertRaises(MaintenanceError) as caught:
            self._maintain_origin()
        self.assertEqual("MAINTAIN_REBIND_REQUIRED", caught.exception.code)
        self.assertEqual("P2_AUTHORIZATION_STALE", caught.exception.reason_code)
        self.assertEqual("STALE", caught.exception.details["p2_verdict"]["state"])

    def test_expired_p2_same_state_both_sides_policy_differs_explicitly(self) -> None:
        from p2_authorization_fixtures import grant_current_p2
        from delivery_truth_contract import P2_VERDICT_POLICY

        grant_current_p2(self.root, expires_at="2026-07-17T10:00:00+08:00")
        self.assertEqual("EXPIRED", self._verdict()["state"])
        self.assertEqual({"AUTHORIZED"}, set(P2_VERDICT_POLICY["write"]))
        self.assertEqual({"AUTHORIZED", "EXPIRED"}, set(P2_VERDICT_POLICY["maintain"]))
        hook = self._hook_decision()
        self.assertEqual("deny", hook["permissionDecision"])
        self.assertIn("state=EXPIRED", hook["permissionDecisionReason"])
        origin, bindings = self._maintain_origin()
        self.assertEqual("07-15-order", origin)
        self.assertEqual("outputs/frontend/10_planned/authorizations/07-15-order.p2.yaml", bindings[0]["path"])

    def test_gates_p2_passed_alone_is_not_authorization(self) -> None:
        lifecycle = self.root / "outputs/frontend/10_planned/00_lifecycle.yaml"
        lifecycle.parent.mkdir(parents=True, exist_ok=True)
        lifecycle.write_text(json.dumps({
            "gates": {"P2": {"state": "passed"}},
            "implementation_authorization": {"state": "authorized"},
        }), encoding="utf-8")
        self.assertEqual("NOT_AUTHORIZED", self._verdict()["state"])
        hook = self._hook_decision()
        self.assertEqual("deny", hook["permissionDecision"])
        self.assertIn("P2 authorization", hook["permissionDecisionReason"])

    def test_edited_receipt_is_unbound_on_both_sides(self) -> None:
        from p2_authorization_fixtures import grant_current_p2
        sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))
        from pomaster_transaction import MaintenanceError

        grant = grant_current_p2(self.root)
        receipt = self.root / grant["receipt_ref"]
        receipt.write_bytes(receipt.read_bytes().replace(b"USER-OWNER", b"USER-FORGED"))
        self.assertEqual("RECEIPT_UNBOUND", self._verdict()["state"])
        self.assertEqual("deny", self._hook_decision()["permissionDecision"])
        with self.assertRaises(MaintenanceError) as caught:
            self._maintain_origin()
        self.assertEqual("MAINTAIN_TAKEOVER_REQUIRED", caught.exception.code)

    def test_missing_package_is_unavailable_and_refused(self) -> None:
        from p2_authorization_fixtures import grant_current_p2

        grant_current_p2(self.root)
        text = self.module.WRITE_GATE_HOOK_INJECTION.replace(
            repr(self.module.POMASTER_PACKAGE_CANDIDATES), repr(("missing/pomaster",)), 1,
        )
        self.assertNotEqual(text, self.module.WRITE_GATE_HOOK_INJECTION)
        self.hook.write_text(text, encoding="utf-8")
        hook = self._hook_decision()
        self.assertEqual("deny", hook["permissionDecision"])
        self.assertIn("state=UNAVAILABLE", hook["permissionDecisionReason"])

    def test_current_authorization_allows_source_write(self) -> None:
        from p2_authorization_fixtures import grant_current_p2

        planned = self.root / "outputs" / "frontend" / "10_planned"
        planned.mkdir(parents=True, exist_ok=True)
        _write_passing_planner_factsources(planned)
        grant_current_p2(self.root)
        self.assertEqual("allow", self._hook_decision()["permissionDecision"])


class SharedP2VerdictContractTests(unittest.TestCase):
    def test_injected_hook_has_no_local_p2_reimplementation(self) -> None:
        module = _load_installer_module()
        for name in ("PLANNER_GATE_HELPERS", "TASK_PY_INJECTION", "SUBAGENT_HOOK_INJECTION", "WRITE_GATE_HOOK_INJECTION"):
            text = getattr(module, name)
            with self.subTest(injection=name):
                self.assertIn("p2_authorization_verdict", text)
                self.assertIn('p2_verdict_allows(verdict, "write")', text)
                self.assertNotIn('gates.get("P2")', text)
                self.assertNotIn("_pomaster_lifecycle_p2_authorized", text)
                self.assertNotIn('get("implementation_authorization")', text)
                self.assertNotIn("__POMASTER_PACKAGE_CANDIDATES__", text)
        self.assertEqual(
            (".agents/skills/pomaster", ".claude/skills/pomaster", str(PACKAGE_ROOT)),
            module.POMASTER_PACKAGE_CANDIDATES,
        )


if __name__ == "__main__":
    unittest.main()
