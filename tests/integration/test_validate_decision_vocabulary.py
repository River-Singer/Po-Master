"""Integration tests for validate_decision_vocabulary.py (fail-closed proof).

Runs the validator against the real registry (must pass with exit 0) and against
broken copies in temp directories (must report errors): missing state, empty
meaning, wrong execution pair, noop_note misplaced, mapping value outside the
real vocabulary, declared vocabulary drift, missing mapping cell, wrong receipt
pairing, SATISFIED marked no_equivalent, missing/extra admission class, and
merge_forbidden flipped off.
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
VALIDATOR = PACKAGE_ROOT / "scripts" / "validate_decision_vocabulary.py"
REGISTRY = PACKAGE_ROOT / "references" / "decision-vocabulary.yaml"


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_decision_vocabulary", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _TempRegistry:
    def __enter__(self) -> "_TempRegistry":
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "decision-vocabulary.yaml"
        shutil.copyfile(REGISTRY, self.path)
        return self

    def __exit__(self, *exc) -> None:
        self._tmp.cleanup()

    def load(self) -> dict:
        import yaml

        return yaml.safe_load(self.path.read_text(encoding="utf-8"))

    def save(self, data: dict) -> None:
        import yaml

        self.path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )


class ValidateDecisionVocabularyPassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_real_registry_validates_ok(self) -> None:
        report = self.module.validate_decision_vocabulary(REGISTRY)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(5, report["checks"]["state_count"])

    def test_cli_exit_zero_on_real_registry(self) -> None:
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


class ValidateDecisionVocabularyFailClosedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _validate(self, fixture: _TempRegistry) -> dict:
        return self.module.validate_decision_vocabulary(fixture.path)

    def test_missing_state_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"].pop("UNCERTAIN")
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("missing state: UNCERTAIN" in error for error in report["errors"]), report["errors"])

    def test_empty_meaning_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"]["GAP"]["meaning"] = "  "
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("GAP.meaning" in error for error in report["errors"]), report["errors"])

    def test_wrong_execution_pair_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"]["SATISFIED"]["development"] = "BLOCKED"
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("SATISFIED.development" in error and "ALLOWED" in error for error in report["errors"]),
                report["errors"],
            )

    def test_noop_note_required_on_satisfied(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"]["SATISFIED"].pop("noop_note")
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("noop_note is required" in error for error in report["errors"]), report["errors"])

    def test_noop_note_forbidden_outside_satisfied(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"]["GAP"]["noop_note"] = "misplaced"
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("GAP must not carry noop_note" in error for error in report["errors"]), report["errors"])

    def test_mapping_value_outside_real_vocabulary_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["mapping"]["gap_checklist"]["by_state"]["GAP"]["values"] = ["deferred"]
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("not a real gap_checklist vocabulary word" in error for error in report["errors"]),
                report["errors"],
            )

    def test_declared_vocabulary_drift_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["mapping"]["maintain_receipt"]["vocabulary"] = [
                "changed", "already_current", "no_relevant_impact", "blocked", "skipped",
            ]
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("maintain_receipt.vocabulary must equal" in error for error in report["errors"]),
                report["errors"],
            )

    def test_missing_mapping_cell_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["mapping"]["page_readiness"]["by_state"].pop("EVOLUTION_REQUIRED")
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("page_readiness" in error and "missing state: EVOLUTION_REQUIRED" in error for error in report["errors"]),
                report["errors"],
            )

    def test_wrong_receipt_pairing_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["mapping"]["maintain_receipt"]["by_state"]["SATISFIED"]["values"] = ["changed"]
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("SATISFIED.values" in error and "PRD" in error for error in report["errors"]),
                report["errors"],
            )

    def test_satisfied_marked_no_equivalent_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["mapping"]["page_readiness"]["by_state"]["SATISFIED"] = {
                "value": None, "no_equivalent": True, "note": "wrong",
            }
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("SATISFIED must not be no_equivalent" in error for error in report["errors"]),
                report["errors"],
            )

    def test_missing_admission_class_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["orthogonality"]["admission_classes"] = [
                entry for entry in data["orthogonality"]["admission_classes"]
                if entry["id"] != "takeover"
            ]
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("missing admission class: takeover" in error for error in report["errors"]), report["errors"])

    def test_unknown_admission_class_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["orthogonality"]["admission_classes"].append({"id": "fast-path", "meaning": "not real"})
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("unknown admission class: fast-path" in error for error in report["errors"]), report["errors"])

    def test_admission_alias_must_target_a_formal_class(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["orthogonality"]["admission_aliases"]["facts-change"] = "fast-path"
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("admission_aliases[facts-change] targets unknown admission class: fast-path" in error
                    for error in report["errors"]),
                report["errors"],
            )

    def test_admission_alias_must_not_shadow_a_formal_class(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["orthogonality"]["admission_aliases"]["rebind"] = "evidence-advance"
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("must not shadow a formal class: rebind" in error for error in report["errors"]),
                report["errors"],
            )

    def test_merge_forbidden_flipped_off_fails(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["orthogonality"]["merge_forbidden"] = False
            fixture.save(data)
            report = self._validate(fixture)
            self.assertFalse(report["ok"])
            self.assertTrue(any("merge_forbidden" in error for error in report["errors"]), report["errors"])

    def test_cli_exit_one_on_broken_registry(self) -> None:
        with _TempRegistry() as fixture:
            data = fixture.load()
            data["decision_states"].pop("GAP")
            fixture.save(data)
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--registry", str(fixture.path)],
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
