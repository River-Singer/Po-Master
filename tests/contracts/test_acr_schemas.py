"""Contract tests for the F8/F9 ACR/Deviation-Permit schemas (PR-6).

Pins the structural contract of acr-ledger.schema.json and
deviation-permits.schema.json: document identities, the seven-state ACR
process vocabulary (REJECTED present, unlike the architecture-object enum),
lane enum alignment, the exact 15-item impact-assessment vocabulary
(additionalProperties: false), the jsonschema if/then provenance chains
(APPROVED+ demands reviewer/decider; BASELINE_UPDATED+ demands
baseline_applied_at; IMPLEMENTATION_ALLOWED demands the full chain; REJECTED
demands its reason), and the Deviation Permit common-field family with the
required expires_when + deviation triple.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = PACKAGE_ROOT / "components/what-architect-should-do/references/schemas"
ACR_SCHEMA_PATH = SCHEMA_DIR / "acr-ledger.schema.json"
PERMITS_SCHEMA_PATH = SCHEMA_DIR / "deviation-permits.schema.json"

LANES = ["frontend", "backend", "bp", "architect", "designer", "documenter"]
ACR_STATUSES = [
    "PROPOSED", "REVIEWED", "APPROVED",
    "BASELINE_UPDATED", "SPEC_UPDATED", "IMPLEMENTATION_ALLOWED",
    "REJECTED",
]
IMPACT_ITEMS = [
    "trigger", "existing_assumption", "broken_assumption", "current_limitation",
    "proposed_capability", "owner_layer", "api", "data", "backend", "security",
    "performance", "migration", "compatibility", "test", "rollback",
]


def _validator(schema):
    try:
        import jsonschema
    except ImportError:  # pragma: no cover - requirements.txt pins jsonschema
        raise unittest.SkipTest("jsonschema not installed")
    return jsonschema.Draft202012Validator(schema)


class AcrLedgerSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(ACR_SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_schema_identity(self) -> None:
        self.assertEqual("https://json-schema.org/draft/2020-12/schema", self.schema["$schema"])
        self.assertEqual(
            "https://pomaster.local/schemas/acr-ledger.schema.json", self.schema["$id"])
        properties = self.schema["properties"]
        self.assertEqual("acr-ledger", properties["document_type"]["const"])
        self.assertEqual(1, properties["schema_version"]["const"])
        self.assertIn("entries", self.schema["required"])

    def test_status_is_the_seven_state_acr_specialization(self) -> None:
        status = self.schema["$defs"]["status"]
        self.assertEqual(ACR_STATUSES, status["enum"])
        # Unlike the architecture-object enum (stack-baseline), REJECTED lives here.
        self.assertIn("REJECTED", status["enum"])

    def test_owner_lane_enum_matches_pomaster_lanes(self) -> None:
        self.assertEqual(LANES, self.schema["$defs"]["owner_lane"]["enum"])

    def test_impact_vocabulary_is_exactly_fifteen_and_closed(self) -> None:
        assessment = self.schema["$defs"]["impact_assessment"]
        self.assertEqual(sorted(IMPACT_ITEMS), sorted(assessment["properties"]))
        self.assertFalse(assessment["additionalProperties"])
        entry = self.schema["$defs"]["entry"]
        self.assertEqual("^ACR-[0-9]{3,}$", entry["properties"]["acr_id"]["pattern"])
        self.assertEqual("^ACR-[0-9]{3,}$", entry["properties"]["supersedes"]["pattern"])
        self.assertEqual(["action", "at"], self.schema["$defs"]["entry"]["properties"]["history"]["items"]["required"])

    def _base_entry(self) -> dict:
        return {
            "acr_id": "ACR-001",
            "title": "受控变化",
            "status": "PROPOSED",
            "trigger": {"description": "需求文本"},
            "submitted_by": "frontend",
            "submitted_at": "2026-08-27T00:00:00+00:00",
        }

    def _document(self, entry: dict) -> dict:
        return {
            "document_type": "acr-ledger",
            "schema_version": 1,
            "entries": [entry],
        }

    def test_if_then_chains_demand_state_provenance(self) -> None:
        validator = _validator(self.schema)
        approved = self._base_entry()
        approved.update({"status": "APPROVED"})
        errors = list(validator.iter_errors(self._document(approved)))
        self.assertTrue(
            any(error.validator == "required" for error in errors),
            "APPROVED without reviewed_by/decided_by must fail the if/then chain",
        )
        approved.update({
            "reviewed_by": "backend", "decided_by": "architect",
            "reviewed_at": "t1", "decided_at": "t2",
            "impact_assessment": {item: "x" for item in IMPACT_ITEMS},
        })
        self.assertEqual([], list(validator.iter_errors(self._document(approved))))

        advancing = dict(approved)
        advancing["status"] = "BASELINE_UPDATED"
        errors = list(validator.iter_errors(self._document(advancing)))
        self.assertTrue(any(error.validator == "required" for error in errors))
        advancing["baseline_applied_at"] = "t3"
        self.assertEqual([], list(validator.iter_errors(self._document(advancing))))

        allowed = dict(advancing)
        allowed.update({
            "status": "IMPLEMENTATION_ALLOWED",
            "spec_updated_at": "t4",
        })
        errors = list(validator.iter_errors(self._document(allowed)))
        self.assertTrue(any(error.validator == "required" for error in errors))
        allowed["implementation_allowed_at"] = "t5"
        self.assertEqual([], list(validator.iter_errors(self._document(allowed))))

    def test_implementation_allowed_demands_spec_stamp_too(self) -> None:
        """spec_updated_at 的 if 条件必须是越态枚举（const SPEC_UPDATED 在
        IMPLEMENTATION_ALLOWED 态永假 → 全链时间戳要求被静默跳过）。"""
        validator = _validator(self.schema)
        forged = self._base_entry()
        forged.update({
            "status": "IMPLEMENTATION_ALLOWED",
            "reviewed_by": "backend", "decided_by": "architect",
            "reviewed_at": "t1", "decided_at": "t2",
            "baseline_applied_at": "t3",
            "implementation_allowed_at": "t5",
            # spec_updated_at deliberately MISSING.
        })
        errors = list(validator.iter_errors(self._document(forged)))
        self.assertTrue(
            any(error.validator == "required" and "spec_updated_at" in str(error.message)
                for error in errors),
            f"IMPLEMENTATION_ALLOWED 缺 spec_updated_at 必须被 schema 拦截: "
            f"{[str(e.message) for e in errors]}",
        )
        complete = dict(forged, spec_updated_at="t4")
        self.assertEqual([], list(validator.iter_errors(self._document(complete))))

    def test_rejected_demands_reason(self) -> None:
        validator = _validator(self.schema)
        rejected = self._base_entry()
        rejected["status"] = "REJECTED"
        errors = list(validator.iter_errors(self._document(rejected)))
        self.assertTrue(any(error.validator == "required" for error in errors))
        rejected["rejection_reason"] = "性价比不足"
        self.assertEqual([], list(validator.iter_errors(self._document(rejected))))


class DeviationPermitsSchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(PERMITS_SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.permit_def = cls.schema["$defs"]["permit"]

    def test_schema_identity(self) -> None:
        self.assertEqual(
            "https://pomaster.local/schemas/deviation-permits.schema.json",
            self.schema["$id"],
        )
        properties = self.schema["properties"]
        self.assertEqual("deviation-permits", properties["document_type"]["const"])
        self.assertEqual(1, properties["schema_version"]["const"])
        self.assertIn("permits", self.schema["required"])

    def test_common_permit_family_plus_deviation_triple(self) -> None:
        required = set(self.permit_def["required"])
        for field in ("id", "type", "holder", "reason", "bound_to", "scope",
                      "granted_by", "expires_when", "status"):
            self.assertIn(field, required, field)
        properties = self.permit_def["properties"]
        self.assertEqual("deviation", properties["type"]["const"])
        self.assertEqual("^DEV-[0-9]{3,}$", properties["id"]["pattern"])
        for field in ("allowed_legacy", "restrictions", "new_forbidden"):
            self.assertIn(field, properties, field)
        statuses = self.schema["$defs"]["status"]["enum"]
        self.assertEqual(["ACTIVE", "CLEARED"], statuses)

    def test_cleared_requires_provenance(self) -> None:
        validator = _validator(self.schema)

        def _document(permit: dict) -> dict:
            return {"document_type": "deviation-permits", "schema_version": 1, "permits": [permit]}

        base = {
            "id": "DEV-001", "type": "deviation", "holder": "frontend-team",
            "reason": "迁移窗口", "bound_to": "ACR-001",
            "scope": {"allowed": [], "denied": []},
            "granted_by": "architect", "expires_when": "event:migration-complete:ACR-001",
        }
        active = dict(base, status="ACTIVE")
        self.assertEqual([], list(validator.iter_errors(_document(active))))

        cleared_without = dict(base, status="CLEARED")
        errors = list(validator.iter_errors(_document(cleared_without)))
        self.assertTrue(any(error.validator == "required" for error in errors))
        cleared_with = dict(cleared_without, cleared_by="architect", cleared_at="t")
        self.assertEqual([], list(validator.iter_errors(_document(cleared_with))))


if __name__ == "__main__":
    unittest.main()
