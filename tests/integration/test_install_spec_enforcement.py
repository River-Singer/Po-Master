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


def _plant_frontend_protocol(root: Path, slug: str = "development-checklist"):
    fe = root / ".trellis" / "spec" / "frontend"
    fe.mkdir(parents=True, exist_ok=True)
    (fe / f"01-{slug}-protocol.md").write_text(
        textwrap.dedent(
            f"""\
            ---
            id: master:{slug}-protocol
            priority: P0
            must:
              - always run tests before merge
            must_not:
              - skip code review
            scope_hint:
              - dev
            ---
            # Checklist
            body content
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

    def test_deduplicates_repeated_bindings(self) -> None:
        _plant_backend_protocol(self.root)
        rc = self._bind("backend:security-protocol")
        self.assertEqual(rc, 0)
        rc = self._bind("backend:security-protocol")
        self.assertEqual(rc, 0)
        data = json.loads((self.task_dir / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(data["spec_binding"]["protocols"], ["backend:security-protocol"])


if __name__ == "__main__":
    unittest.main()
