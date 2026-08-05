from __future__ import annotations

import sys
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

from validate_output_ownership import load_manifest  # noqa: E402


MATURITY_LEVELS = (
    "NOT_STARTED",
    "SCAFFOLDED",
    "FOUNDATIONAL",
    "PARTIAL",
    "OPERATIONAL",
    "HARDENED",
    "MATURE",
)

# Expected maturity per component for the 2026-07-31 honesty snapshot, updated
# 2026-08-05 when what-designer-should-do gained its first real sub-skill. A
# component is NOT_STARTED/SCAFFOLDED when its compilers still emit placeholders
# or its skills/ directory is empty; OPERATIONAL when real tasks can run
# end-to-end; HARDENED/MATURE when validated on real projects with drift/recovery
# handled.
EXPECTED_MATURITY = {
    "frontend-hard-spec": "MATURE",
    "what-bp-should-do": "HARDENED",
    "what-frontend-coding-should-do": "OPERATIONAL",
    "backend-hard-spec": "SCAFFOLDED",
    "what-backend-coding-should-do": "FOUNDATIONAL",
    "what-architect-should-do": "SCAFFOLDED",
    "what-tester-should-do": "FOUNDATIONAL",
    # SCAFFOLDED (was NOT_STARTED): visual-design-execution-pack is mounted, but
    # it is a pure-prompt SOP whose enforcement lives in the frontend component's
    # compiler, and the other five visual skills are still unmounted.
    "what-designer-should-do": "SCAFFOLDED",
    "what-documenter-should-do": "NOT_STARTED",
}


class MaturityModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = load_manifest(PACKAGE_ROOT / "manifests" / "components.lock.yaml")

    def test_every_component_declares_a_recognized_maturity(self) -> None:
        for component in self.manifest["components"]:
            component_id = component["component_id"]
            maturity = component.get("maturity")
            self.assertIn(
                maturity,
                MATURITY_LEVELS,
                f"{component_id} maturity {maturity!r} not in {MATURITY_LEVELS}",
            )

    def test_maturity_snapshot_matches_expected_honest_baseline(self) -> None:
        actual = {item["component_id"]: item.get("maturity") for item in self.manifest["components"]}
        self.assertEqual(EXPECTED_MATURITY, actual)

    def test_maturity_is_orthogonal_to_package_status(self) -> None:
        # package_status (vendored/active/role/role skeleton) expresses whether a
        # component is mounted and routable; maturity expresses how deep its
        # content runs. The two must not collapse into one axis: a vendored
        # component may be SCAFFOLDED (backend-hard-spec) or MATURE
        # (frontend-hard-spec), and an active component may be NOT_STARTED
        # (what-documenter-should-do) or OPERATIONAL (what-frontend-coding-should-do).
        seen_pairs: set[tuple[str, str]] = set()
        for component in self.manifest["components"]:
            status = component["status"]
            maturity = component["maturity"]
            seen_pairs.add((status, maturity))
        # vendored -> both SCAFFOLDED and MATURE appear (proves non-collapsing)
        vendored_maturities = {m for (s, m) in seen_pairs if s == "vendored"}
        self.assertIn("MATURE", vendored_maturities)
        self.assertIn("SCAFFOLDED", vendored_maturities)
        # active -> both NOT_STARTED and OPERATIONAL appear
        active_maturities = {m for (s, m) in seen_pairs if s == "active"}
        self.assertIn("OPERATIONAL", active_maturities)
        self.assertIn("NOT_STARTED", active_maturities)

    def test_not_started_components_own_no_active_outputs(self) -> None:
        # A NOT_STARTED maturity must not claim delivery authority. This keeps
        # the honesty model enforceable: if a component says it has not started,
        # it cannot also own outputs/** roots.
        for component in self.manifest["components"]:
            if component.get("maturity") == "NOT_STARTED":
                active = component.get("output_ownership", {}).get("active_roots", [])
                self.assertEqual(
                    [],
                    active,
                    f"{component['component_id']} is NOT_STARTED but owns active roots {active}",
                )


if __name__ == "__main__":
    unittest.main()
