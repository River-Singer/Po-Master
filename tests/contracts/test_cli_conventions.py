"""CLI conventions shared by every PoMaster entry point (P5-1, PM-CLI-06/07).

* every ``main()`` calls ``cli_common.configure_utf8_console()`` first, so a GBK /
  ASCII console never turns Chinese help, reasons or JSON into a crash;
* ``--help`` survives an ASCII-only stdout;
* library modules (no ``main``, no ``__main__`` guard) carry no shebang.

The five BP entry points live in the content-locked ``what-bp-should-do``
zone and the two hard-spec ``inject.py`` scripts in the provider zones; they
are listed in ``LOCKED_ZONES`` and migrate with their zones (P5-6).
"""

from __future__ import annotations

import ast
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

import cli_common  # noqa: E402

LOCKED_ZONES = (
    "components/frontend-hard-spec/",
    "components/backend-hard-spec/",
    "components/what-bp-should-do/",
)


def _python_files() -> list[Path]:
    files = list((PACKAGE_ROOT / "scripts").glob("*.py")) + list((PACKAGE_ROOT / "components").glob("**/*.py"))
    out = []
    for path in sorted(files):
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        if relative.startswith(LOCKED_ZONES) or "tests" in path.parts or "__pycache__" in path.parts:
            continue
        out.append(path)
    return out


def _main(tree: ast.Module) -> ast.FunctionDef | None:
    return next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main"), None)


def _has_main_guard(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test):
            return True
    return False


def _entry_points() -> list[Path]:
    return [path for path in _python_files() if _main(ast.parse(path.read_text(encoding="utf-8"))) is not None]


class CliConventionTests(unittest.TestCase):
    def test_every_main_configures_utf8_console_first(self) -> None:
        offenders = []
        for path in _entry_points():
            main = _main(ast.parse(path.read_text(encoding="utf-8")))
            assert main is not None
            body = list(main.body)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                body = body[1:]
            first = body[0] if body else None
            ok = (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Call)
                and isinstance(first.value.func, ast.Name)
                and first.value.func.id == "configure_utf8_console"
            )
            if not ok:
                offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())
        self.assertEqual([], offenders)

    def test_cli_help_survives_ascii_stdout(self) -> None:
        env = dict(os.environ, PYTHONIOENCODING="ascii", PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONUTF8", None)
        for path in _entry_points():
            relative = path.relative_to(PACKAGE_ROOT).as_posix()
            with self.subTest(script=relative):
                result = subprocess.run(
                    [sys.executable, str(path), "--help"],
                    capture_output=True, timeout=120, env=env, cwd=str(PACKAGE_ROOT),
                )
                stderr = result.stderr.decode("utf-8", "replace")
                self.assertNotIn("UnicodeEncodeError", stderr)
                self.assertEqual(0, result.returncode, stderr[-500:])

    def test_library_modules_have_no_shebang(self) -> None:
        offenders = []
        for path in _python_files():
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            if _main(tree) is None and not _has_main_guard(tree) and text.startswith("#!"):
                offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())
        self.assertEqual([], offenders)

    def test_configure_utf8_console_reencodes_ascii_streams(self) -> None:
        raw_out, raw_err = io.BytesIO(), io.BytesIO()
        # newline="\n": compare encodings, not Windows' os.linesep translation.
        out = io.TextIOWrapper(raw_out, encoding="ascii", newline="\n")
        err = io.TextIOWrapper(raw_err, encoding="ascii", newline="\n")
        saved = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            cli_common.configure_utf8_console()
            print("门禁通过")
            print("拒绝", file=sys.stderr)
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            sys.stdout, sys.stderr = saved
        self.assertEqual("门禁通过\n", raw_out.getvalue().decode("utf-8"))
        self.assertEqual("拒绝\n", raw_err.getvalue().decode("utf-8"))

    def test_print_json_and_dry_run_helpers(self) -> None:
        stream = io.StringIO()
        cli_common.print_json({"b": "拦截", "a": 1}, stream=stream)
        self.assertEqual('{\n  "a": 1,\n  "b": "拦截"\n}\n', stream.getvalue())
        self.assertEqual({"dry_run": True}, cli_common.dry_run_fields(False))
        notice = io.StringIO()
        cli_common.emit_dry_run_notice(False, stream=notice)
        self.assertIn("--confirm", notice.getvalue())
        silent = io.StringIO()
        cli_common.emit_dry_run_notice(True, stream=silent)
        self.assertEqual("", silent.getvalue())


if __name__ == "__main__":
    unittest.main()
