"""Integration tests for validate_granularity_tower.py (PR-7a).

Fail-closed behavior of the tower validator against TEMP package trees:
- a well-formed mini tower over real temp files passes;
- renaming/removing one carrier file turns the check red (the tower must stay
  anchored to reality);
- structural integrity: missing/duplicate/out-of-order levels, unknown keys,
  bad status vocabulary, malformed carriers, reserved-vs-carrier discipline
  (reserved level with a cited path is an error; non-reserved level without a
  real carrier is an error);
- the SHIPPED tower validates green against the REAL package (carrier paths on
  disk) via subprocess CLI.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = PACKAGE_ROOT / "scripts" / "validate_granularity_tower.py"
SHIPPED_TOWER = PACKAGE_ROOT / "references" / "granularity-tower.yaml"


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_granularity_tower", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _mini_tower(carrier_names_by_level: dict[str, list[str]] | None = None) -> dict:
    """A syntactically valid tower; carriers are (re)written by the caller."""
    default_levels = [
        ("L0", "existing", ["bp/contract.py"]),
        ("L1", "partial", ["bp/domains.py"]),
        ("L2", "existing", ["caps/registry.json"]),
        ("L3", "partial", ["arch/constraints.json"]),
        ("L4", "existing", ["arch/module.md"]),
        ("L5", "reserved", []),
        ("L6", "existing", ["scan/impact.py"]),
    ]
    levels = []
    for level_id, status, fallback in default_levels:
        names = (carrier_names_by_level or {}).get(level_id, fallback)
        carriers = [{"path": name, "role": f"载体 of {level_id}"} for name in names]
        entry = {
            "level": level_id,
            "name": f"NAME_{level_id}",
            "object": f"Object {level_id}",
            "governance_points": f"治理点 {level_id}",
            "status": status,
            "carrier": carriers,
        }
        if status == "reserved":
            entry["reserved_note"] = "PR-7b code-unit-registry 预留"
        levels.append(entry)
    return {
        "document_type": "granularity-tower",
        "schema_version": 1,
        "description": "mini tower for tests",
        "levels": levels,
    }


class _TempPackage:
    """A fake package root holding every file the mini tower cites."""

    CITED = (
        "bp/contract.py", "bp/domains.py", "caps/registry.json",
        "arch/constraints.json", "arch/module.md", "scan/impact.py",
    )

    def __init__(self, root: Path):
        self.root = root
        for relative in self.CITED:
            target = root.joinpath(*Path(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# carrier\n", encoding="utf-8")

    def rename(self, relative: str, new_relative: str) -> None:
        target = self.root.joinpath(*Path(relative).parts)
        destination = self.root.joinpath(*Path(new_relative).parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        target.rename(destination)

    def write_tower(self, document: dict) -> Path:
        tower_path = self.root / "tower.yaml"
        import yaml

        tower_path.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
        return tower_path


class MiniTowerValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_valid_mini_tower_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(_mini_tower()), package.root)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(7, report["checks"]["level_count"])
            self.assertEqual(
                {"existing": 4, "partial": 2, "reserved": 1},
                {key: value for key, value in report["checks"]["status_counts"].items() if value},
            )

    def test_carrier_existence_check_goes_red_on_rename(self) -> None:
        """The decisive anti-decoration rule: cite a file that is gone -> red."""
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            package.rename("caps/registry.json", "caps/moved-away.json")
            report = self.module.validate_granularity_tower(package.write_tower(_mini_tower()), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("caps/registry.json" in error and "does not exist" in error for error in report["errors"]),
                report["errors"],
            )

    def test_missing_level_and_duplicate_level_fail(self) -> None:
        broken = _mini_tower()
        broken["levels"] = broken["levels"][:6] + [dict(broken["levels"][5])]
        broken["levels"][-1]["level"] = "L5"  # duplicate L5, L6 dropped
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            joined = "\n".join(report["errors"])
            self.assertIn("missing levels", joined)
            self.assertIn("duplicate levels", joined)

    def test_out_of_order_levels_fail(self) -> None:
        broken = _mini_tower()
        broken["levels"][2], broken["levels"][1] = broken["levels"][1], broken["levels"][2]
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("out of order" in error for error in report["errors"]), report["errors"])

    def test_unknown_top_level_key_fails(self) -> None:
        broken = _mini_tower()
        broken["extra_section"] = {"nope": True}
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("unknown tower top-level key" in e for e in report["errors"]), report["errors"])

    def test_unknown_level_key_and_bad_status_fail(self) -> None:
        broken = _mini_tower()
        broken["levels"][0]["surprise"] = 1
        broken["levels"][1]["status"] = "aspirational"
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            joined = "\n".join(report["errors"])
            self.assertIn("unknown key", joined)
            self.assertIn("status must be one of", joined)

    def test_reserved_level_may_not_cite_carriers(self) -> None:
        broken = _mini_tower({"L5": ["future/code-unit-registry.schema.json"]})
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("reserved levels must keep carrier EMPTY" in e for e in report["errors"]),
                report["errors"],
            )

    def test_nonreserved_level_without_real_carrier_fails(self) -> None:
        # File never created at arch/ghost.json -> non-reserved empty-cited level goes red twice.
        broken = _mini_tower({"L4": ["arch/ghost.json"]})
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("arch/ghost.json" in error and "does not exist" in error for error in report["errors"]),
                report["errors"],
            )

    def test_unsafe_carrier_path_is_rejected(self) -> None:
        broken = _mini_tower({"L0": ["../escape/outside.yaml"]})
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(broken), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("safe POSIX package-relative" in e for e in report["errors"]), report["errors"])

    def test_missing_document_identity_and_load_failure(self) -> None:
        wrong_identity = _mini_tower()
        wrong_identity["document_type"] = "granularity-tower-v2"
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            report = self.module.validate_granularity_tower(package.write_tower(wrong_identity), package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("document_type" in e for e in report["errors"]), report["errors"])
            report = self.module.validate_granularity_tower(package.root / "absent.yaml", package.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("cannot load" in e for e in report["errors"]), report["errors"])


class ShippedTowerCliTests(unittest.TestCase):
    def test_shipped_tower_validates_green_against_the_real_package(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), "--check"],
            capture_output=True, text=True, encoding="utf-8",
        )
        payload = json.loads(result.stdout)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertTrue(payload["ok"], payload["errors"])
        self.assertEqual(["L0", "L1", "L2", "L3", "L4", "L5", "L6"], payload["checks"]["level_ids"])

    def test_cli_reports_failure_for_broken_package(self) -> None:
        """CLI contract: ok=false -> exit code 1, error names the dead carrier."""
        with tempfile.TemporaryDirectory() as tmp:
            package = _TempPackage(Path(tmp))
            package.rename("caps/registry.json", "caps/moved-away.json")
            result = subprocess.run(
                [sys.executable, str(VALIDATOR),
                 "--tower", str(package.write_tower(_mini_tower())), "--package-root", tmp],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(1, result.returncode)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(
                any("caps/registry.json" in e and "does not exist" in e for e in payload["errors"]),
                payload["errors"],
            )


if __name__ == "__main__":
    unittest.main()
