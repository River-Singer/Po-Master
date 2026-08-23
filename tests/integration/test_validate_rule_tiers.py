"""Integration tests for validate_rule_tiers.py (fail-closed proof).

Runs the validator against the real package (must pass with exit 0) and against
broken registry / directory copies in temp directories (must report errors):
deleted entry, extra entry, wrong priority, missing override_reason, out-of-band
tier, L3 missing never_blocks_write, L0/L2 entries claiming never_blocks_write,
unknown keys, bad schema_version, and a universal directory missing a protocol.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = PACKAGE_ROOT / "scripts" / "validate_rule_tiers.py"
REGISTRY = PACKAGE_ROOT / "references" / "rule-tier-registry.yaml"
UNIVERSAL_DIR = PACKAGE_ROOT / "components" / "frontend-hard-spec" / "assets" / "universal"


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_rule_tiers", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _TempRegistry:
    """Copy the real registry (and optionally the universal dir) into a temp dir."""

    def __enter__(self) -> "_TempRegistry":
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.registry = self.root / "rule-tier-registry.yaml"
        shutil.copyfile(REGISTRY, self.registry)
        self.universal = UNIVERSAL_DIR
        return self

    def __exit__(self, *exc) -> None:
        self._tmp.cleanup()

    def load(self) -> dict:
        import yaml

        return yaml.safe_load(self.registry.read_text(encoding="utf-8"))

    def save(self, data: dict) -> None:
        import yaml

        self.registry.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

    def copy_universal(self) -> Path:
        target = self.root / "universal"
        shutil.copytree(UNIVERSAL_DIR, target)
        self.universal = target
        return target


class ValidateRuleTiersPassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_real_package_validates_ok(self) -> None:
        report = self.module.validate_rule_tiers(REGISTRY, UNIVERSAL_DIR)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(45, report["checks"]["registry_entry_count"])

    def test_cli_exit_zero_on_real_package(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])

    def test_check_flag_is_an_accepted_alias(self) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)


class ValidateRuleTiersFailClosedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _validate(self, fixture: _TempRegistry) -> dict:
        return self.module.validate_rule_tiers(fixture.registry, fixture.universal)

    def test_deleted_protocol_entry_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["protocol_tiers"] = [
                entry for entry in data["protocol_tiers"]
                if entry["file"] != "17-permission-protocol.md"
            ]
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("missing protocol_tiers entry" in error and "17-permission" in error for error in report["errors"]),
                report["errors"],
            )

    def test_extra_protocol_entry_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["protocol_tiers"].append(
                {"file": "99-fabricated-protocol.md", "priority": "P2", "tier": "L3", "never_blocks_write": True}
            )
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("no universal protocol file" in error for error in report["errors"]), report["errors"])

    def test_wrong_priority_against_index_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            for entry in data["protocol_tiers"]:
                if entry["file"] == "06-change-governance-protocol.md":
                    entry["priority"] = "P1"  # index declares P0
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("06-change-governance" in error and "disagrees with index.md" in error for error in report["errors"]),
                report["errors"],
            )

    def test_deviation_without_override_reason_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            for entry in data["protocol_tiers"]:
                if entry["file"] == "04-security-protocol.md":
                    entry.pop("override_reason", None)  # tier L0 deviates from P0 default L1
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("04-security" in error and "override_reason" in error for error in report["errors"]),
                report["errors"],
            )

    def test_out_of_band_tier_fails_even_with_reason(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            for entry in data["protocol_tiers"]:
                if entry["file"] == "33-release-versioning-protocol.md":
                    entry["tier"] = "L0"  # P2 band is [L3] only
                    entry["override_reason"] = "attempted band escape"
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("outside the P2 band" in error for error in report["errors"]), report["errors"])

    def test_l3_entry_missing_never_blocks_write_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            for entry in data["protocol_tiers"]:
                if entry["file"] == "35-mock-protocol.md":
                    entry.pop("never_blocks_write", None)
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("35-mock" in error and "never_blocks_write" in error for error in report["errors"]),
                report["errors"],
            )

    def test_blocking_tier_entry_claiming_never_blocks_write_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            for entry in data["protocol_tiers"]:
                if entry["file"] == "12-business-rules-protocol.md":
                    entry["never_blocks_write"] = True  # L2 must block
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("12-business-rules" in error and "must not declare never_blocks_write" in error for error in report["errors"]),
                report["errors"],
            )

    def test_l3_tier_definition_without_never_blocks_write_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["tiers"]["L3"].pop("never_blocks_write", None)
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("tiers.L3" in error and "never_blocks_write" in error for error in report["errors"]),
                report["errors"],
            )

    def test_unknown_entry_key_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["protocol_tiers"][0]["weight"] = 7
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("unknown key" in error for error in report["errors"]), report["errors"])

    def test_bad_schema_version_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["schema_version"] = 2
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("schema_version" in error for error in report["errors"]), report["errors"])

    def test_universal_directory_missing_a_protocol_fails(self) -> None:
        with _TempRegistry() as fixture:
            fixture.copy_universal()
            (fixture.universal / "20-testing-protocol.md").unlink()
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("no universal protocol file" in error and "20-testing" in error for error in report["errors"]),
                report["errors"],
            )

    def test_cli_exit_one_on_broken_registry(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["protocol_tiers"] = data["protocol_tiers"][:10]
            fixture.save(data)
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--registry", str(fixture.registry)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(1, result.returncode)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(payload["errors"])


if __name__ == "__main__":
    unittest.main()
