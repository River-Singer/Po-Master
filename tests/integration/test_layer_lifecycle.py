"""Integration tests for the PR-7a layer lifecycle (architecture-constraints).

Covers, against validate_architecture_baseline.py + the extended
architecture-constraints.schema.json:

- legal transition matrix: CREATE -> PLANNED (with justification) -> PROMOTE
  to ACTIVE (>= 4 evidenced promotion criteria, PRD chapter 8 六选≥4) -> DEPRECATE -> RETIRED; a
  MERGE carrying reason + target passes;
- promotion threshold boundary (PRD chapter 8, MIN_PROMOTION_MET = 4):
  exactly 4 met -> accepted; exactly 3 met -> rejected;
- illegal transitions fail closed:
  * PROMOTE with < 3 met rows / missing evidence_ref / unknown or duplicated
    criterion;
  * ACTIVE -> RETIRED without any DEPRECATE op in the history;
  * MERGE/DEMOTE/REMOVE without target; ops without at/reason;
  * status outside the Layer vocabulary (and the CURRENT-vs-ACTIVE word trap);
  * PLANNED without promotion_evidence and without revisit_triggers;
- advisory (never blocking): PLANNED / DEPRECATED layers emit warnings
  pointing at manage_acr.py with the rule-tier L1 CURRENT_BASELINE vocabulary
  while ``ok`` stays true - L1 提示不硬拦，不重演"过严卡死";
- opt-in twice over: a legacy architecture-constraints.yaml WITHOUT any new
  field keeps the report byte-identical to pre-PR-7a (frozen key inventory +
  masked-bytes comparison), and produces zero warnings/lifecycle errors;
- jsonschema if/then contract of the schema itself (legacy doc clean;
  PLANNED demands justification; met=true demands evidence_ref; MERGE-family
  demands target).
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
VALIDATOR = PACKAGE_ROOT / "components/what-architect-should-do/scripts/validate_architecture_baseline.py"
SCHEMA_PATH = (
    PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas/architecture-constraints.schema.json"
)
PLANNED_REL = Path("outputs/frontend/10_planned")


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_architecture_baseline", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _document(layers: list[dict]) -> dict:
    return {
        "document_type": "architecture-constraints",
        "schema_version": 1,
        "blueprint_sha256": "0" * 64,
        "architecture_name": "FSD",
        "layers": layers,
    }


# Six-condition evidence table (PRD chapter 8 order); used to build ledgers
# with an exact number of met rows for the >= 4 boundary tests.
_CRITERIA_EVIDENCE = (
    ("independent_responsibility", "docs/arch.md#shared"),
    ("multi_module_consumption", "pages/a,b,c import @/shared/ui"),
    ("stable_contract", "@/shared/ui barrel"),
    ("independent_evolution_cadence", "change-velocity log 07-01..08-20"),
    ("independent_quality_attributes", "perf budget isolates rendering"),
    ("explicit_dependency_direction", "forbidden_imports + may_depend_on pinned"),
)

FULL_PROMOTION_OPS = [
    {"op": "CREATE", "at": "2026-08-01T00:00:00+00:00", "reason": "candidate from src/ scan"},
    {"op": "PROMOTE", "at": "2026-08-20T00:00:00+00:00", "reason": ">=4 promotion conditions evidenced"},
]


def _met_rows(count: int) -> list[dict]:
    """Exactly ``count`` met rows (each with evidence_ref); the rest present but unmet."""
    rows: list[dict] = []
    for index, (criterion, evidence) in enumerate(_CRITERIA_EVIDENCE):
        met = index < count
        row: dict = {"criterion": criterion, "met": met}
        if met:
            row["evidence_ref"] = evidence
        rows.append(row)
    return rows


class LayerLifecycleMatrixTests(unittest.TestCase):
    """Direct unit-level validation over the document structure."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _lifecycle(self, layers):
        return self.module.validate_layer_lifecycle(_document(layers))

    def test_legal_full_promotion_chain_passes(self) -> None:
        errors, warnings = self._lifecycle([
            {
                "layer": "shared/ui",
                "responsibility": "UI 基础组件与 Token",
                "public_api": "@/shared/ui",
                "status": "ACTIVE",
                "owner": "architect",
                "may_depend_on": ["entities"],
                "promotion_evidence": _met_rows(4),
                "lifecycle_ops": FULL_PROMOTION_OPS,
            },
        ])
        self.assertEqual([], errors, errors)
        self.assertEqual([], warnings)

    def test_legal_planned_with_triggers_passes(self) -> None:
        errors, warnings = self._lifecycle([
            {
                "layer": "features/reporting",
                "responsibility": "报表域切片（候选）",
                "public_api": "@/features/reporting",
                "status": "PLANNED",
                "revisit_triggers": ["second-report-page-requested"],
            },
        ])
        self.assertEqual([], errors, errors)
        self.assertEqual(1, len(warnings))
        self.assertIn("manage_acr.py", warnings[0])

    def test_legal_deprecated_to_retired_passes(self) -> None:
        errors, _ = self._lifecycle([
            {
                "layer": "pages/legacy-admin",
                "responsibility": "旧管理台",
                "public_api": "n/a (removed)",
                "status": "RETIRED",
                "lifecycle_ops": [
                    {"op": "DEPRECATE", "at": "2026-07-01T00:00:00+00:00", "reason": "replaced by features/admin"},
                    {"op": "MERGE", "at": "2026-06-20T00:00:00+00:00", "reason": "absorbed into features/admin", "target": "features/admin"},
                    {"op": "CREATE", "at": "2025-01-01T00:00:00+00:00", "reason": "original admin console"},
                ],
            },
        ])
        self.assertEqual([], errors, errors)

    def test_promotion_threshold_three_met_rejected_and_one_met_rejected(self) -> None:
        """PRD 第 8 章 六选≥4 边界：恰好 3 条 met 升层被拒（旧口径 ≥3 已纠正）；
        同槽补一个远低于阈值的场景（1 条 met）。通过侧由
        test_legal_full_promotion_chain_passes 承担（恰好 4 条 met 放行）。"""
        errors, _ = self._lifecycle([
            {
                "layer": "boundary-short",
                "responsibility": "r",
                "public_api": "p",
                "status": "ACTIVE",
                "promotion_evidence": _met_rows(3),
                "lifecycle_ops": [FULL_PROMOTION_OPS[1]],  # PROMOTE only
            },
        ])
        self.assertEqual(1, len(errors), errors)
        self.assertIn("当前 3", errors[0])
        self.assertIn("六选 ≥4", errors[0])
        self.assertIn("PRD 第 8 章", errors[0])
        errors, _ = self._lifecycle([
            {
                "layer": "far-below",
                "responsibility": "r",
                "public_api": "p",
                "status": "ACTIVE",
                "promotion_evidence": _met_rows(1),
                "lifecycle_ops": FULL_PROMOTION_OPS,
            },
        ])
        self.assertTrue(any("PROMOTE 到 ACTIVE" in e and "当前 1" in e for e in errors), errors)

    def test_promote_without_any_evidence_ledger_fails(self) -> None:
        errors, _ = self._lifecycle([
            {"layer": "y", "responsibility": "r", "public_api": "p", "lifecycle_ops": [{"op": "PROMOTE", "at": "t", "reason": "gut feeling"}]},
        ])
        self.assertTrue(any("PROMOTE 到 ACTIVE" in e and "当前 0" in e for e in errors), errors)

    def test_unmet_condition_needs_no_reference_but_met_true_requires_one(self) -> None:
        errors, _ = self._lifecycle([
            {
                "layer": "z",
                "responsibility": "r",
                "public_api": "p",
                "promotion_evidence": [
                    {"criterion": "stable_contract", "met": False},                      # fine
                    {"criterion": "multi_module_consumption", "met": True},               # missing ref
                ],
            },
        ])
        self.assertEqual(1, len(errors), errors)
        self.assertIn("met=true requires a non-empty evidence_ref", errors[0])

    def test_unknown_and_duplicate_criteria_fail(self) -> None:
        errors, _ = self._lifecycle([
            {
                "layer": "w",
                "responsibility": "r",
                "public_api": "p",
                "promotion_evidence": [
                    {"criterion": "looks_nice", "met": False},
                    {"criterion": "stable_contract", "met": False},
                    {"criterion": "stable_contract", "met": True, "evidence_ref": "dup"},
                ],
            },
        ])
        joined = "\n".join(errors)
        self.assertIn("criterion must be one of", joined)
        self.assertIn("duplicate promotion criterion", joined)

    def test_active_to_retired_without_deprecate_is_rejected(self) -> None:
        errors, _ = self._lifecycle([
            {
                "layer": "old",
                "responsibility": "r",
                "public_api": "p",
                "status": "RETIRED",
                "lifecycle_ops": [
                    {"op": "CREATE", "at": "t0", "reason": "r"},
                    {"op": "REMOVE", "at": "t1", "reason": "gone", "target": "trash"},
                ],
            },
        ])
        self.assertTrue(any("ACTIVE 不可直接 RETIRED" in e for e in errors), errors)

    def test_merge_demote_remove_require_target_and_ops_require_at_reason(self) -> None:
        errors, _ = self._lifecycle([
            {
                "layer": "ops-rules",
                "responsibility": "r",
                "public_api": "p",
                "lifecycle_ops": [
                    {"op": "MERGE", "at": "t", "reason": "no target"},
                    {"op": "DEMOTE", "reason": "no timestamp either", "target": "PLANNED"},
                    {"op": "REMOVE", "at": "", "reason": "", "target": "nowhere"},
                    {"op": "RESURRECT", "at": "t", "reason": "not an op"},
                ],
            },
        ])
        joined = "\n".join(errors)
        self.assertIn("target is required for MERGE", joined)
        self.assertIn("at must be a non-empty string", joined)
        self.assertIn("reason must be a non-empty string", joined)
        self.assertIn("op must be one of", joined)

    def test_status_vocabulary_and_current_word_trap(self) -> None:
        errors, _ = self._lifecycle([
            {"layer": "a", "responsibility": "r", "public_api": "p", "status": "WIP"},
            {"layer": "b", "responsibility": "r", "public_api": "p", "status": "CURRENT"},
        ])
        joined = "\n".join(errors)
        self.assertEqual(2, len([e for e in errors if "status must be one of" in e]), errors)
        self.assertIn("uses ACTIVE here", joined)

    def test_planned_without_justification_fails_closed(self) -> None:
        errors, _ = self._lifecycle([
            {"layer": "mystery", "responsibility": "r", "public_api": "p", "status": "PLANNED"},
        ])
        self.assertTrue(
            any("status=PLANNED requires promotion_evidence or revisit_triggers" in e for e in errors),
            errors,
        )

    def test_may_depend_on_only_rows_are_lifecycle_active(self) -> None:
        """owner/may_depend_on presence alone flips checks on (enum etc. still apply)."""
        module = self.module
        document = _document([{"layer": "a", "responsibility": "r", "public_api": "p", "owner": "architect"}])
        self.assertTrue(module._has_layer_lifecycle_data(document))
        document2 = _document([{"layer": "b", "responsibility": "r", "public_api": "p"}])
        self.assertFalse(module._has_layer_lifecycle_data(document2))


class AdvisoryNotBlockingTests(unittest.TestCase):
    """L1 CURRENT_BASELINE linkage: advisory guidance, never a hard block."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_planned_and_deprecated_warn_but_ok_stays_true_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            planned_root = root / PLANNED_REL
            planned_root.mkdir(parents=True)
            constraints = _document([
                {"layer": "features/bulk-edit", "responsibility": "候选层", "public_api": "@/features/bulk-edit",
                 "status": "PLANNED", "revisit_triggers": ["bulk-edit-ne Confirmed"]},
                {"layer": "pages/legacy-admin", "responsibility": "旧台", "public_api": "-",
                 "status": "DEPRECATED"},
                {"layer": "app", "responsibility": "壳", "public_api": "@/app"},   # legacy row, untouched
            ])
            (planned_root / "architecture-constraints.yaml").write_text(
                json.dumps(constraints, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            report = self.module.validate_architecture_baseline(root)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(0, len(report["errors"]))
            self.assertEqual(2, report["checks"]["architecture_constraints"]["advisory_warning_count"])
            joined = "\n".join(report["warnings"])
            self.assertIn("manage_acr.py", joined)
            self.assertIn("CURRENT_BASELINE", joined)
            # Advisory only: this is NOT how an error path looks.
            self.assertNotIn(joined, "\n".join(report["errors"]))


class BackwardCompatibilityByteFreezeTests(unittest.TestCase):
    """PRD 12.3: legacy fixture -> byte-identical output vs pre-PR-7a.

    The frozen inventory below was captured from validate_architecture_baseline
    BEFORE the PR-7a extension landed (HEAD fa5618f behaviour on fixtures)."""

    TOP_LEVEL_KEYS = ["authority_map", "checks", "errors", "ok", "project_root", "stack_baseline"]
    CHECK_KEYS = [
        "acr_ledger_present", "authority_map_present", "entry_count",
        "fact_type_count", "proposal_checked", "stack_baseline_present", "status_counts",
    ]

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _legacy_project(self, tmp: Path) -> Path:
        root = Path(tmp)
        planned = root / PLANNED_REL
        planned.mkdir(parents=True)
        authority_map = {
            "document_type": "authority-map", "schema_version": 1,
            "fact_types": [{
                "fact_type": "technology_selection", "owner_lane": "architect",
                "source_pattern": str(PLANNED_REL / "stack-baseline.yaml"),
            }],
        }
        stack_baseline = {
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": [{
                "capability_id": "DATA.GRID", "technology": "ag-grid", "owner_lane": "architect",
                "status": "CURRENT", "assumptions": ["a"], "revisit_triggers": ["t"],
            }],
        }
        # Legacy architecture-constraints row: NO lifecycle fields at all.
        constraints = _document([
            {"layer": "shared/ui", "responsibility": "UI 基础组件", "public_api": "@/shared/ui"},
            {"layer": "entities", "responsibility": "实体层", "public_api": "@/entities"},
        ])
        (planned / "authority-map.yaml").write_text(json.dumps(authority_map), encoding="utf-8")
        (planned / "stack-baseline.yaml").write_text(json.dumps(stack_baseline), encoding="utf-8")
        (planned / "architecture-constraints.yaml").write_text(
            json.dumps(constraints, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return root

    def test_report_keys_are_exactly_the_pre_pr7a_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.module.validate_architecture_baseline(self._legacy_project(Path(tmp)))
            self.assertEqual(self.TOP_LEVEL_KEYS, sorted(report.keys()))
            self.assertEqual(self.CHECK_KEYS, sorted(report["checks"].keys()))
            self.assertNotIn("warnings", report)

    def test_legacy_stdout_bytes_identical_modulo_documented_volatile_paths(self) -> None:
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            report_a = self.module.validate_architecture_baseline(self._legacy_project(Path(first)))
            report_b = self.module.validate_architecture_baseline(self._legacy_project(Path(second)))
            volatile = ("project_root", "authority_map", "stack_baseline")
            frozen_a = {key: value for key, value in report_a.items() if key not in volatile}
            frozen_b = {key: value for key, value in report_b.items() if key not in volatile}
            # Byte-level equality of the non-path section across two roots.
            self.assertEqual(
                json.dumps(frozen_a, ensure_ascii=False, sort_keys=True, indent=2),
                json.dumps(frozen_b, ensure_ascii=False, sort_keys=True, indent=2),
            )
            # And exactly the pre-change bytes on that section.
            expected = json.dumps({
                "checks": {
                    "acr_ledger_present": False,
                    "authority_map_present": True,
                    "entry_count": 1,
                    "fact_type_count": 1,
                    "proposal_checked": False,
                    "stack_baseline_present": True,
                    "status_counts": {
                        "CHALLENGED": 0, "CURRENT": 1, "DEPRECATED": 0,
                        "MIGRATING": 0, "PROPOSED": 0, "RETIRED": 0,
                    },
                },
                "errors": [],
                "ok": True,
            }, ensure_ascii=False, sort_keys=True, indent=2)
            actual = json.dumps(frozen_a, ensure_ascii=False, sort_keys=True, indent=2)
            self.assertEqual(expected, actual)

    def test_cli_exit_zero_for_legacy_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", tmp, "--check"],
                capture_output=True, text=True, encoding="utf-8",
            )
            payload = json.loads(result.stdout)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertNotIn("warnings", payload)
            self.assertNotIn("architecture_constraints", payload["checks"])


class ArchitectureConstraintsSchemaContractTests(unittest.TestCase):
    """jsonschema if/then pins on the extended $defs.layer."""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            import jsonschema

            cls.jsonschema = jsonschema
        except ImportError:  # pragma: no cover - requirements.txt pins jsonschema
            raise unittest.SkipTest("jsonschema not installed")
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.validator = cls.jsonschema.Draft202012Validator(cls.schema)

    def _errors(self, layers: list[dict]) -> list[str]:
        document = _document(layers)
        return [error.message for error in self.validator.iter_errors(document)]

    def test_layer_status_enum_pins_pr7a_specialization(self) -> None:
        enum_value = self.schema["$defs"]["layer_status"]["enum"]
        self.assertEqual(
            ["NOT_REQUIRED", "PLANNED", "ACTIVE", "DEPRECATED", "RETIRED"], enum_value
        )
        self.assertNotIn("CURRENT", enum_value, "CURRENT belongs to the architecture-object specialization")

    def test_promotion_criteria_order_is_pinned(self) -> None:
        self.assertEqual(
            [
                "independent_responsibility",
                "multi_module_consumption",
                "stable_contract",
                "independent_evolution_cadence",
                "independent_quality_attributes",
                "explicit_dependency_direction",
            ],
            self.schema["$defs"]["promotion_criterion"]["enum"],
        )

    def test_legacy_layers_stay_clean_under_schema(self) -> None:
        self.assertEqual([], self._errors([
            {"layer": "shared/ui", "responsibility": "r", "public_api": "p"},
        ]))

    def test_planned_requires_evidence_or_triggers_at_schema_level(self) -> None:
        # Structural pin of the if/then clause.
        layer_all_of = self.schema["$defs"]["layer"]["allOf"]
        planned_clauses = [
            clause for clause in layer_all_of
            if clause.get("if", {}).get("properties", {}).get("status", {}).get("const") == "PLANNED"
        ]
        self.assertEqual(1, len(planned_clauses))
        options = planned_clauses[0]["then"]["anyOf"]
        required_alternatives = sorted(option["required"][0] for option in options)
        self.assertEqual(["promotion_evidence", "revisit_triggers"], required_alternatives)
        # Behavioral pin: exactly one error (the anyOf) for a reasonless PLANNED row.
        messages = self._errors([
            {"layer": "x", "responsibility": "r", "public_api": "p", "status": "PLANNED"}
        ])
        self.assertEqual(1, len(messages), messages)

    def test_other_statuses_do_not_trigger_the_planned_clause(self) -> None:
        for status in ("NOT_REQUIRED", "ACTIVE", "DEPRECATED", "RETIRED"):
            self.assertEqual([], self._errors([
                {"layer": "x", "responsibility": "r", "public_api": "p", "status": status}
            ]), status)

    def test_absent_status_does_not_trigger_the_planned_clause_either(self) -> None:
        self.assertEqual([], self._errors([
            {"layer": "x", "responsibility": "r", "public_api": "p"}
        ]))

    def test_merge_family_requires_target_at_schema_level(self) -> None:
        messages = self._errors([
            {"layer": "x", "responsibility": "r", "public_api": "p",
             "lifecycle_ops": [{"op": "MERGE", "at": "t", "reason": "r"}]}
        ])
        self.assertEqual(1, len(messages), messages)
        self.assertIn("target", messages[0])
        # A well-formed MERGE is clean.
        self.assertEqual([], self._errors([
            {"layer": "x", "responsibility": "r", "public_api": "p",
             "lifecycle_ops": [{"op": "MERGE", "at": "t", "reason": "r", "target": "features/x"}]}
        ]))

    def test_met_true_requires_evidence_ref_at_schema_level(self) -> None:
        messages = self._errors([
            {"layer": "x", "responsibility": "r", "public_api": "p",
             "promotion_evidence": [{"criterion": "stable_contract", "met": True}]}
        ])
        self.assertEqual(1, len(messages), messages)
        self.assertIn("evidence_ref", messages[0])


if __name__ == "__main__":
    unittest.main()
