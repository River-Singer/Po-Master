"""Integration tests for validate_architecture_baseline.py (PR-2, F3/F4).

Fail-closed proof for the architecture baseline validator:
- opt-in silence (no value files -> ok, zero behaviour change);
- authority-map: duplicate fact_type, lane enum, non-empty source_pattern,
  format pin, open vocabulary membership;
- stack-baseline: duplicate capability_id (S3 machine rule), status enum with
  REJECTED rejected, snapshot transition legality (PROPOSED/RETIRED boundaries,
  MIGRATING source, self-supersede, cycles), assumptions/revisit_triggers for
  baseline-holding statuses, owner_lane vs authority-map consistency;
- S4 authority proposal check: frontend lane proposing a technology_selection
  change is an authority violation pointing at ACR / the owner lane;
- scaffold: dry-run default, confirm writes, idempotent, existing files are
  never overwritten (merge-preserving).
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
PLANNED_REL = Path("outputs/frontend/10_planned")


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_architecture_baseline", VALIDATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _authority_map() -> dict:
    return {
        "document_type": "authority-map",
        "schema_version": 1,
        "fact_types": [
            {
                "fact_type": "technology_selection",
                "owner_lane": "architect",
                "source_pattern": "outputs/frontend/10_planned/stack-baseline.yaml",
                "description": "技术选型决策",
            },
            {
                "fact_type": "api_contract",
                "owner_lane": "bp",
                "source_pattern": "outputs/frontend/10_planned/api-requirement-registry.yaml",
                "description": "API 契约",
            },
        ],
    }


def _stack_baseline() -> dict:
    return {
        "document_type": "stack-baseline",
        "schema_version": 1,
        "entries": [
            {
                "capability_id": "DATA.EDITABLE_GRID",
                "technology": "ag-grid",
                "version_constraint": "^33.0.0",
                "owner_lane": "architect",
                "status": "CURRENT",
                "assumptions": ["enterprise-virtualization-required"],
                "revisit_triggers": ["licensing-unacceptable", "performance-target-missed"],
                "introduced_by": "task-08-01",
            },
        ],
    }


class _Project:
    """Temp consumer project with opt-in value files written as JSON-formatted YAML."""

    def __init__(self, tmp: Path):
        self.root = tmp

    def write_planned(self, name: str, document: dict) -> Path:
        target = self.root / PLANNED_REL / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def write_authority_map(self, document: dict | None = None) -> Path:
        return self.write_planned("authority-map.yaml", document if document is not None else _authority_map())

    def write_stack_baseline(self, document: dict | None = None) -> Path:
        return self.write_planned("stack-baseline.yaml", document if document is not None else _stack_baseline())


class OptInSilenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_no_value_files_is_silently_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.module.validate_architecture_baseline(Path(tmp))
            self.assertTrue(report["ok"], report["errors"])
            self.assertFalse(report["checks"]["authority_map_present"])
            self.assertFalse(report["checks"]["stack_baseline_present"])

    def test_cli_exit_zero_on_empty_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", tmp],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue(json.loads(result.stdout)["ok"])

    def test_check_flag_is_an_accepted_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", tmp, "--check"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)


class AuthorityMapValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _validate(self, tmp: Path) -> dict:
        return self.module.validate_architecture_baseline(tmp)

    def test_valid_authority_map_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            project.write_authority_map()
            report = self._validate(project.root)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(2, report["checks"]["fact_type_count"])

    def test_duplicate_fact_type_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _authority_map()
            data["fact_types"].append(dict(data["fact_types"][0]))
            project.write_authority_map(data)
            report = self._validate(project.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("duplicate fact_type" in e for e in report["errors"]), report["errors"])

    def test_owner_lane_outside_enum_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _authority_map()
            data["fact_types"][0]["owner_lane"] = "devops"
            project.write_authority_map(data)
            report = self._validate(project.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("owner_lane must be one of" in e for e in report["errors"]), report["errors"])

    def test_empty_source_pattern_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _authority_map()
            data["fact_types"][0]["source_pattern"] = "  "
            project.write_authority_map(data)
            report = self._validate(project.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("source_pattern must be non-empty" in e for e in report["errors"]), report["errors"])

    def test_fact_type_format_is_pinned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _authority_map()
            data["fact_types"][0]["fact_type"] = "Technology Selection"
            project.write_authority_map(data)
            report = self._validate(project.root)
            self.assertFalse(report["ok"])
            self.assertTrue(any("snake_case" in e for e in report["errors"]), report["errors"])

    def test_vocabulary_membership_is_open(self) -> None:
        """Unknown-but-well-formed fact_type rows are accepted (extensible vocabulary)."""
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _authority_map()
            data["fact_types"].append({
                "fact_type": "localization_glossary",
                "owner_lane": "documenter",
                "source_pattern": "outputs/frontend/10_planned/ui-content-registry.yaml",
            })
            project.write_authority_map(data)
            report = self._validate(project.root)
            self.assertTrue(report["ok"], report["errors"])


class StackBaselineValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _validate(self, tmp: Path, *, with_authority_map: bool = True) -> dict:
        if with_authority_map:
            _Project(Path(tmp)).write_authority_map()
        return self.module.validate_architecture_baseline(Path(tmp))

    def test_valid_baseline_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _Project(Path(tmp)).write_stack_baseline()
            report = self._validate(tmp)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(1, report["checks"]["entry_count"])
            self.assertEqual(1, report["checks"]["status_counts"]["CURRENT"])

    def test_duplicate_capability_id_is_the_s3_blocker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"].append({
                "capability_id": "DATA.EDITABLE_GRID",
                "technology": "mastergrid",
                "owner_lane": "architect",
                "status": "PROPOSED",
            })
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("duplicate capability_id" in e and "S3" in e for e in report["errors"]),
                report["errors"],
            )

    def test_rejected_status_is_refused_with_acr_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = "REJECTED"
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("REJECTED" in e for e in report["errors"]), report["errors"])

    def test_unknown_status_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = "ACTIVE"
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("status must be one of" in e for e in report["errors"]), report["errors"])

    def test_proposed_entry_must_not_supersede(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = "PROPOSED"
            data["entries"][0]["supersedes"] = "ag-grid"
            data["entries"][0]["technology"] = "mastergrid"
            data["entries"][0].pop("assumptions")
            data["entries"][0].pop("revisit_triggers")
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("PROPOSED entry must not declare supersedes" in e for e in report["errors"]),
                report["errors"],
            )

    def test_migrating_entry_must_declare_supersedes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = "MIGRATING"
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("MIGRATING entry must declare supersedes" in e for e in report["errors"]),
                report["errors"],
            )

    def test_retired_entry_must_not_supersede(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = "RETIRED"
            data["entries"][0].pop("assumptions")
            data["entries"][0].pop("revisit_triggers")
            data["entries"][0]["supersedes"] = "handsontable"
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("RETIRED entry must not declare supersedes" in e for e in report["errors"]),
                report["errors"],
            )

    def test_self_supersede_is_an_illegal_transition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["supersedes"] = "ag-grid"
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("self-supersede" in e for e in report["errors"]), report["errors"])

    def test_supersede_cycle_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            # ag-grid supersedes chartjs while chartjs supersedes ag-grid -> cycle.
            data["entries"][0]["supersedes"] = "chartjs"
            data["entries"].append({
                "capability_id": "CHART.LINE",
                "technology": "chartjs",
                "owner_lane": "architect",
                "status": "PROPOSED",
                "supersedes": "ag-grid",
            })
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("cycle" in e for e in report["errors"]), report["errors"])

    def _baseline_holding_status_requires(self, status: str, drop: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["status"] = status
            data["entries"][0].pop(drop)
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"], status)
            self.assertTrue(
                any(status in e and drop in e for e in report["errors"]),
                (status, drop, report["errors"]),
            )

    def test_baseline_holding_statuses_require_assumptions_and_triggers(self) -> None:
        for status in ("CURRENT", "CHALLENGED", "MIGRATING"):
            for drop in ("assumptions", "revisit_triggers"):
                self._baseline_holding_status_requires(status, drop)

    def test_empty_string_in_assumptions_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["assumptions"] = ["  "]
            project.write_stack_baseline(data)
            report = self._validate(tmp)
            self.assertFalse(report["ok"])
            self.assertTrue(any("assumptions" in e for e in report["errors"]), report["errors"])

    def test_owner_lane_consistency_with_authority_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["owner_lane"] = "frontend"
            project.write_stack_baseline(data)
            report = self._validate(tmp)  # authority-map declares architect for technology_selection
            self.assertFalse(report["ok"])
            self.assertTrue(
                any("not an authority-declared technology owner" in e for e in report["errors"]),
                report["errors"],
            )

    def test_owner_lane_consistency_skipped_without_authority_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            data = _stack_baseline()
            data["entries"][0]["owner_lane"] = "frontend"
            project.write_stack_baseline(data)
            report = self._validate(tmp, with_authority_map=False)
            self.assertTrue(report["ok"], report["errors"])


class AuthorityProposalTests(unittest.TestCase):
    """S4: BP/frontend lane proposing technology_selection changes is an authority violation."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _proposal(self) -> list[dict]:
        return [{
            "fact_type": "technology_selection",
            "target": "outputs/frontend/10_planned/stack-baseline.yaml",
            "change": "DATA.EDITABLE_GRID: ag-grid -> mastergrid",
        }]

    def _project(self, tmp: Path) -> Path:
        project = _Project(Path(tmp))
        project.write_authority_map()
        project.write_stack_baseline()
        return project.root

    def test_frontend_lane_proposing_technology_selection_is_violation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            report = self.module.validate_architecture_baseline(root, proposal_path=None)  # baseline sanity
            self.assertTrue(report["ok"], report["errors"])
            errors = self.module.check_authority_proposal(self._proposal(), self.module._load_yaml(
                root / PLANNED_REL / "authority-map.yaml")[0], "frontend")
            self.assertTrue(errors, "S4 mismatch must error")
            joined = "\n".join(errors)
            self.assertIn("technology_selection", joined)
            self.assertIn("architect", joined)
            self.assertIn("ACR", joined)
            self.assertIn("owner lane", joined)

    def test_owner_lane_proposal_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            authority_map, _ = self.module._load_yaml(root / PLANNED_REL / "authority-map.yaml")
            errors = self.module.check_authority_proposal(self._proposal(), authority_map, "architect")
            self.assertEqual([], errors)

    def test_ungoverned_fact_type_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            authority_map, _ = self.module._load_yaml(root / PLANNED_REL / "authority-map.yaml")
            proposal = [{"fact_type": "visual_tokens", "target": "tokens.yaml", "change": "new palette"}]
            errors = self.module.check_authority_proposal(proposal, authority_map, "designer")
            self.assertTrue(any("未登记" in e or "fail-closed" in e for e in errors), errors)

    def test_missing_actor_lane_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            authority_map, _ = self.module._load_yaml(root / PLANNED_REL / "authority-map.yaml")
            errors = self.module.check_authority_proposal(self._proposal(), authority_map, None)
            self.assertTrue(any("actor lane" in e for e in errors), errors)

    def test_invalid_actor_lane_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            authority_map, _ = self.module._load_yaml(root / PLANNED_REL / "authority-map.yaml")
            errors = self.module.check_authority_proposal(self._proposal(), authority_map, "qa")
            self.assertTrue(any("must be one of" in e for e in errors), errors)

    def test_proposal_without_authority_map_fails_closed(self) -> None:
        errors = self.module.check_authority_proposal(self._proposal(), None, "frontend")
        self.assertTrue(any("authority-map" in e for e in errors), errors)

    def test_object_form_proposal_with_actor_lane(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            authority_map, _ = self.module._load_yaml(root / PLANNED_REL / "authority-map.yaml")
            document = {"actor_lane": "bp", "changes": self._proposal()}
            errors = self.module.check_authority_proposal(document, authority_map, None)
            self.assertTrue(any("authority 越权" in e for e in errors), errors)

    def test_cli_proposal_flag_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp)
            proposal_file = Path(tmp) / "proposal.json"
            proposal_file.write_text(json.dumps(self._proposal()), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", str(root),
                 "--proposal", str(proposal_file), "--actor-lane", "frontend"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(1, result.returncode)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(any("ACR" in e for e in payload["errors"]), payload["errors"])


class AcrLinkageTests(unittest.TestCase):
    """PR-6 值侧闭环：CHALLENGED/MIGRATING 条目必须引用 APPROVED+ 的 ACR。

    Opt-in by ledger existence (S8 counter-example): without
    acr-ledger.yaml the outputs are identical to pre-PR-6 (the PR-2 suites
    above stay untouched and green); with an adopted ledger a disturbed-status
    entry without an approved ACR is 未批准基线变更.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def _ledger(self, entries: list[dict]) -> dict:
        return {"document_type": "acr-ledger", "schema_version": 1, "entries": entries}

    def _migrating_entry(self, **overrides) -> dict:
        entry = {
            "capability_id": "DATA.EDITABLE_GRID", "technology": "mastergrid",
            "owner_lane": "architect", "status": "MIGRATING",
            "supersedes": "ag-grid",
            "assumptions": ["needs-modern-virtualization"],
            "revisit_triggers": ["licensing-unacceptable"],
        }
        entry.update(overrides)
        return entry

    def _baseline(self, entries: list[dict]) -> dict:
        return {"document_type": "stack-baseline", "schema_version": 1, "entries": entries}

    def test_check_is_silent_without_ledger(self) -> None:
        self.assertEqual(
            [], self.module.check_acr_linkage(self._baseline([self._migrating_entry()]), None),
        )

    def test_missing_or_unknown_or_unapproved_reference_blocked(self) -> None:
        baseline = self._baseline([
            self._migrating_entry(),                              # no acr_id
            self._migrating_entry(capability_id="OTHER.X", acr_id="ACR-999"),
            self._migrating_entry(capability_id="THIRD.Y", acr_id="ACR-001"),
        ])
        ledger = self._ledger([{"acr_id": "ACR-001", "status": "PROPOSED"}])
        errors = self.module.check_acr_linkage(baseline, ledger)
        self.assertEqual(3, len(errors), errors)
        self.assertTrue(all("未批准基线变更" in e for e in errors), errors)
        self.assertTrue(any("缺少 acr_id" in e for e in errors))
        self.assertTrue(any("不存在" in e for e in errors))
        self.assertTrue(any("尚未 APPROVED" in e for e in errors))

    def test_approved_and_beyond_references_pass(self) -> None:
        for status in ("APPROVED", "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED"):
            baseline = self._baseline([self._migrating_entry(acr_id="ACR-001")])
            ledger = self._ledger([{"acr_id": "ACR-001", "status": status}])
            self.assertEqual([], self.module.check_acr_linkage(baseline, ledger), status)

    def test_undisturbed_statuses_are_exempt(self) -> None:
        entries = [
            self._migrating_entry(status=status, supersedes=None if status != "MIGRATING" else "ag-grid")
            for status in ("CURRENT", "DEPRECATED")
        ] + [self._migrating_entry()]
        entries[-1]["capability_id"] = "GRID.TWO"
        # All rows lack acr_id; only CHALLENGED/MIGRATING matter once adopted.
        entries = [e for e in entries]
        baseline = self._baseline(entries)
        ledger = self._ledger([])
        errors = self.module.check_acr_linkage(baseline, ledger)
        # CURRENT / DEPRECATED rows never appear; MIGRATING row flagged only.
        self.assertEqual(1, len(errors), errors)

    def test_full_validation_report_includes_ledger_presence_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _Project(Path(tmp))
            project.write_authority_map()
            project.write_stack_baseline()
            report = self.module.validate_architecture_baseline(Path(tmp))
            self.assertTrue(report["ok"], report["errors"])
            self.assertIn("acr_ledger_present", report["checks"])
            self.assertFalse(report["checks"]["acr_ledger_present"])


class ScaffoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_module()

    def test_scaffold_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.module.scaffold_architecture_baseline(Path(tmp), confirm=False)
            self.assertTrue(report["ok"], report["errors"])
            self.assertTrue(report["scaffold"]["dry_run"])
            self.assertEqual(
                ["planned", "planned"],
                [change["status"] for change in report["scaffold"]["changes"]],
            )
            self.assertFalse((Path(tmp) / PLANNED_REL / "authority-map.yaml").exists())
            self.assertFalse((Path(tmp) / PLANNED_REL / "stack-baseline.yaml").exists())

    def test_scaffold_confirm_creates_skeletons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.module.scaffold_architecture_baseline(Path(tmp), confirm=True)
            self.assertTrue(report["ok"], report["errors"])
            authority_map = (Path(tmp) / PLANNED_REL / "authority-map.yaml").read_text(encoding="utf-8")
            stack_baseline = (Path(tmp) / PLANNED_REL / "stack-baseline.yaml").read_text(encoding="utf-8")
            # Skeletons are JSON-formatted YAML and carry TODO decision fields.
            import yaml
            am_doc = yaml.safe_load(authority_map)
            self.assertEqual("authority-map", am_doc["document_type"])
            self.assertEqual(12, len(am_doc["fact_types"]))
            self.assertTrue(all(row["owner_lane"] == "TODO" for row in am_doc["fact_types"]))
            sb_doc = yaml.safe_load(stack_baseline)
            self.assertEqual("stack-baseline", sb_doc["document_type"])
            entry = sb_doc["entries"][0]
            self.assertEqual("PROPOSED", entry["status"])
            self.assertTrue(str(entry["capability_id"]).startswith("TODO"))

    def test_scaffold_is_idempotent_and_preserves_existing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.module.scaffold_architecture_baseline(root, confirm=True)
            first = (root / PLANNED_REL / "authority-map.yaml").read_bytes()
            # Human fills a decision field.
            human = (root / PLANNED_REL / "authority-map.yaml")
            document = json.loads(first.decode("utf-8"))
            document["fact_types"][0]["owner_lane"] = "architect"
            human.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
            human_bytes = human.read_bytes()
            report = self.module.scaffold_architecture_baseline(root, confirm=True)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(
                ["exists-preserved", "exists-preserved"],
                sorted(change["status"] for change in report["scaffold"]["changes"]),
            )
            self.assertEqual(human_bytes, human.read_bytes(), "scaffold must never overwrite human content")

    def test_cli_scaffold_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", tmp, "--scaffold"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertFalse((Path(tmp) / PLANNED_REL / "authority-map.yaml").exists())
            result = subprocess.run(
                [sys.executable, str(VALIDATOR), "--project-root", tmp, "--scaffold", "--confirm"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((Path(tmp) / PLANNED_REL / "authority-map.yaml").is_file())


if __name__ == "__main__":
    unittest.main()
