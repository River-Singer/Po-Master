"""Integration tests for the three-way reconciliation report (PR-9, §0 S12/S13).

Scenario coverage:

- S13 三态混合: sidecar records with planned / discovered / verified / stale
  states land in the correct Planned / Implemented-unverified / Verified
  columns; the pages dimension crosses the blueprint + readiness denominators
  against traceability page nodes; absent data sources are reported as n/a and
  NEVER fabricated (empty project -> empty rows with availability=false);
- S12 防线: implemented-but-not-verified drift lands in ``pending_reconcile``
  (listed, never auto-reconciled), verified rows stay out of it, stale/missing
  carry typed reasons; an expired ACTIVE Deviation Permit lands in blockers;
- opt-in generation: dry-run writes nothing; --confirm writes canonical bytes
  at outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml, byte-stable
  across reruns; the output path stays inside outputs/** (fail-closed);
- PR-6 deferred closeout mount: evaluate_semantic_completeness's closeout
  evidence carries a deviation-permit-expiry check that blocks on expired
  ACTIVE permits and silently passes without the opt-in files.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "scripts"))

TOOL = PACKAGE_ROOT / "scripts/reconcile_three_way.py"
SIDECARS = "outputs/frontend/20_verified"
PLANNED = "outputs/frontend/10_planned"
REPORT_REL = "outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml"


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RECONCILE = _load_module(TOOL, "reconcile_three_way_module")
SEMANTIC = _load_module(
    PACKAGE_ROOT / "scripts/evaluate_semantic_completeness.py",
    "semantic_completeness_for_pr9_tests",
)


class _Project:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def cleanup(self) -> None:
        self.tmp.cleanup()

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(TOOL), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def payload(self, result: subprocess.CompletedProcess) -> dict:
        stream = result.stdout if result.stdout.strip() else result.stderr
        return json.loads(stream)

    def write(self, relative: str, document) -> Path:
        target = self.root.joinpath(*Path(relative).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True),
                          encoding="utf-8")
        return target


def _record(id_: str, state: str, file_path: str = "src/x.ts") -> dict:
    return {"id": id_, "file_path": file_path, "file_sha256": "0" * 64,
            "evidence_state": state}


def _write_mixed_sidecars(project: _Project) -> None:
    project.write(f"{SIDECARS}/01_code-anatomy.yaml", {
        "document_type": "code-anatomy",
        "coordinates": [
            _record("CODE-A", "verified"),
            _record("CODE-B", "discovered"),
            _record("CODE-C", "stale"),
        ],
        "routes": [_record("ROUTE-M", "missing")],
    })
    project.write(f"{SIDECARS}/02_runtime-build-map.yaml", {
        "document_type": "runtime-build-map",
        "entries": [_record("RUNTIME-V", "verified")],
    })
    project.write(f"{SIDECARS}/03_api-integration-map.yaml", {
        "document_type": "api-integration-map",
        "operations": [_record("API-P", "planned", "n/a-planned")],
    })
    project.write(f"{SIDECARS}/04_test-acceptance-map.yaml", {
        "document_type": "test-acceptance-map",
        "acceptances": [],
    })


class S13ThreeStateSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        _write_mixed_sidecars(self.project)

    def test_records_dimension_splits_the_three_states_exactly(self) -> None:
        report = RECONCILE.build_report(self.project.root, task_id="T", review_range="r")
        dimension = report["dimensions"]["implementation_records"]
        self.assertTrue(dimension["available"])
        counts = dimension["counts"]
        self.assertEqual(6, counts["total"])
        self.assertEqual(1, counts["planned"])                  # API-P
        self.assertEqual(2, counts["implemented_unverified"])   # CODE-B + CODE-C
        self.assertEqual(2, counts["verified"])                 # CODE-A + RUNTIME-V
        self.assertEqual(1, counts["stale"])                    # CODE-C
        self.assertEqual(1, counts["previously_verified_lost"])  # ROUTE-M
        by_state: dict[str, list[str]] = {}
        for row in dimension["rows"]:
            by_state.setdefault(row["evidence_state"], []).append(row["id"])
        self.assertEqual(["CODE-A", "RUNTIME-V"], sorted(by_state["verified"]))
        self.assertEqual(["CODE-B"], by_state["discovered"])
        self.assertEqual(["CODE-C"], by_state["stale"])
        self.assertEqual(["API-P"], by_state["planned"])
        missing_row = next(row for row in dimension["rows"] if row["id"] == "ROUTE-M")
        self.assertFalse(missing_row["verified"])
        self.assertTrue(missing_row["previously_verified_lost"])

    def test_pages_dimension_crosses_dual_denominators_against_traceability(self) -> None:
        self.project.write(f"{PLANNED}/screen-blueprints/page-one.yaml", {
            "page": {"id": "PAGE.ONE"},
        })
        self.project.write(f"{PLANNED}/page-readiness-registry.yaml", {
            "document_type": "page-readiness-registry",
            "pages": [
                {"page_id": "PAGE.ONE", "status": "READY"},
                {"page_id": "PAGE.TWO", "status": "READY"},
            ],
        })
        self.project.write(f"{SIDECARS}/05_traceability-impact-graph.yaml", {"nodes": [
            {"id": "PAGE.ONE", "kind": "page", "coordinate_state": "verified"},
            {"id": "PAGE.NEVER-PLANNED", "kind": "page", "coordinate_state": "discovered"},
        ]})
        report = RECONCILE.build_report(self.project.root, task_id="T", review_range="r")
        pages = report["dimensions"]["pages"]
        rows = {row["page_id"]: row for row in pages["rows"]}
        # A trace node with no planned declaration stays OUT of the page rows.
        self.assertEqual({"PAGE.ONE", "PAGE.TWO"}, set(rows))
        self.assertTrue(rows["PAGE.ONE"]["declared_in_blueprint"])
        self.assertTrue(rows["PAGE.ONE"]["declared_in_readiness"])
        self.assertTrue(rows["PAGE.ONE"]["verified"])
        self.assertFalse(rows["PAGE.TWO"]["verified"])
        views = report["views"]
        self.assertIn("PAGE.TWO", views["in_implemented_not_planned"])
        self.assertEqual([], views["in_planned_not_implemented"])
        self.assertEqual(["PAGE.TWO"], views["declared_but_not_verified_pages"])
        serialized = json.dumps(report)
        self.assertNotIn("PAGE.NEVER-PLANNED", serialized)

    def test_empty_project_reports_na_sources_without_fabrication(self) -> None:
        fresh = _Project()
        self.addCleanup(fresh.cleanup)
        report = RECONCILE.build_report(fresh.root, task_id="T", review_range="r")
        records = report["dimensions"]["implementation_records"]
        self.assertFalse(records["available"])
        self.assertEqual([], records["rows"])
        self.assertIn("n/a", records["counts"].get("note", ""))
        pages = report["dimensions"]["pages"]
        self.assertEqual(
            {"screen-blueprints", "page-readiness-registry", "traceability-graph"},
            set(pages["n_a_sources"]),
        )
        self.assertEqual([], pages["rows"])


class S12DriftAndPermitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        _write_mixed_sidecars(self.project)

    def test_implemented_but_unverified_lands_in_pending_reconcile_only(self) -> None:
        report = RECONCILE.build_report(self.project.root, task_id="T", review_range="r")
        pending = {item["id"]: item for item in report["pending_reconcile"]["items"]}
        self.assertEqual({"CODE-B", "CODE-C", "ROUTE-M"}, set(pending))
        self.assertEqual("drifted-after-verification", pending["CODE-C"]["reason"])
        self.assertEqual("previously-verified-record-now-missing",
                         pending["ROUTE-M"]["reason"])
        self.assertEqual("implemented-but-not-verified",
                         pending["CODE-B"]["reason"])
        # VERIFIED records never enter pending_reconcile - only VERIFIED 算数.
        self.assertNotIn("CODE-A", pending)
        self.assertNotIn("RUNTIME-V", pending)

    def test_expired_active_deviation_permit_becomes_a_blocker(self) -> None:
        self.project.write(f"{PLANNED}/deviation-permits.yaml", {
            "document_type": "deviation-permits", "schema_version": 1,
            "permits": [
                {"id": "DEV-001", "type": "deviation", "holder": "frontend-team",
                 "reason": "legacy window", "bound_to": "ACR-001",
                 "scope": {"allowed": ["src/legacy"], "denied": []},
                 "granted_by": "architect",
                 "expires_when": "2020-01-01", "status": "ACTIVE"},
                {"id": "DEV-002", "type": "deviation", "holder": "frontend-team",
                 "reason": "future debt", "bound_to": "ACR-002",
                 "scope": {"allowed": ["src/tmp"], "denied": []},
                 "granted_by": "architect",
                 "expires_when": "2999-12-31", "status": "ACTIVE"},
            ],
        })
        report = RECONCILE.build_report(self.project.root, task_id="T", review_range="r")
        self.assertFalse(report["ok"])
        self.assertEqual(["DEV-001"], report["blockers"]["deviation_permits_expired_active"])
        self.assertEqual(1, len(report["blockers"]["messages"]))
        self.assertIn("manage_acr.py clear", report["blockers"]["messages"][0])

    def test_open_blocking_drift_items_surface(self) -> None:
        self.project.write(f"{SIDECARS}/06_drift-register.yaml", {
            "document_type": "drift-register",
            "items": [
                {"id": "DRIFT-BLOCKING", "state": "open", "blocking": True},
                {"id": "DRIFT-OPEN-NONBLOCK", "state": "open", "blocking": False},
                {"id": "DRIFT-CLOSED", "state": "resolved", "blocking": True},
            ],
        })
        report = RECONCILE.build_report(self.project.root, task_id="T", review_range="r")
        self.assertEqual(["DRIFT-BLOCKING"], report["views"]["open_blocking_drift_items"])


class CloseoutMountTests(unittest.TestCase):
    """PR-6 deferred consumption: expired ACTIVE permits block closeout."""

    def _permit_document(self, expires_when: str, status: str) -> dict:
        return {
            "document_type": "deviation-permits", "schema_version": 1,
            "permits": [{"id": "DEV-009", "type": "deviation", "holder": "lane",
                         "reason": "r", "bound_to": "ACR-001",
                         "scope": {"allowed": [], "denied": []},
                         "granted_by": "architect",
                         "expires_when": expires_when, "status": status}],
        }

    def test_blocked_on_expired_active_permit(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write(f"{PLANNED}/deviation-permits.yaml",
                      self._permit_document("2020-01-01", "ACTIVE"))
        blocked = SEMANTIC._deviation_permit_expiry_check(project.root)
        self.assertEqual("blocked", blocked["status"])
        self.assertEqual(["DEV-009"], blocked["expired_active_permits"])
        self.assertTrue(blocked["evidence"])

    def test_cleared_expired_permit_stays_non_blocking(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        project.write(f"{PLANNED}/deviation-permits.yaml",
                      self._permit_document("2020-01-01", "CLEARED"))
        result = SEMANTIC._deviation_permit_expiry_check(project.root)
        self.assertEqual("passed", result["status"])
        self.assertEqual([], result["expired_active_permits"])

    def test_silently_passes_without_optin_files(self) -> None:
        project = _Project()
        self.addCleanup(project.cleanup)
        result = SEMANTIC._deviation_permit_expiry_check(project.root)
        self.assertEqual("passed", result["status"])
        self.assertIn("opt-in", result["reason"])


class GenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = _Project()
        self.addCleanup(self.project.cleanup)
        _write_mixed_sidecars(self.project)

    def test_dry_run_writes_nothing(self) -> None:
        dry = self.project.run("--task-id", "T", "--review-range", "r")
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        dry_payload = self.project.payload(dry)
        self.assertTrue(dry_payload["dry_run"])
        self.assertFalse(dry_payload["written"])
        self.assertFalse((self.project.root / REPORT_REL).exists())

    def test_confirm_writes_canonical_bytes_and_reruns_are_byte_stable(self) -> None:
        first = self.project.run("--task-id", "T", "--review-range", "r", "--confirm")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        payload = self.project.payload(first)
        self.assertTrue(payload["written"])
        report_path = self.project.root.joinpath(*Path(REPORT_REL).parts)
        first_bytes = report_path.read_bytes()
        loaded = json.loads(first_bytes.decode("utf-8"))
        self.assertEqual("three-way-reconciliation-report", loaded["document_type"])
        self.assertEqual(
            json.dumps(loaded, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            first_bytes.decode("utf-8"),
        )
        second = self.project.run("--task-id", "T", "--review-range", "r", "--confirm")
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        self.assertEqual(first_bytes, report_path.read_bytes())
        self.assertEqual(payload["sha256"], self.project.payload(second)["sha256"])

    def test_unsafe_output_path_is_rejected_fail_closed(self) -> None:
        result = self.project.run("--confirm", "--output", ".trellis/spec/evil.yaml")
        self.assertEqual(1, result.returncode)
        self.assertIn("outside outputs", result.stderr)


if __name__ == "__main__":
    unittest.main()
