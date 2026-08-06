"""Doc-level contract test: SKILL.md §2.5 target detector rules exist.

Per the design decision in the quality-gate layer split (structure-history
"Quality-gate layer split" section), the target detector is a documentation
contract executed by the main agent, not a runtime script. This test verifies
the SKILL.md contains the required rules so the main agent can follow them
deterministically.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SKILL_MD = (
    PACKAGE_ROOT
    / "components/what-tester-should-do/skills/quality-architecture-gate/SKILL.md"
)
QUALITY_ROOT = SKILL_MD.parent


class QualityGateTargetDetectionTests(unittest.TestCase):
    """SKILL.md §2.5 must declare a target detector with three decision rules."""

    def setUp(self) -> None:
        self.assertTrue(SKILL_MD.is_file(), f"missing: {SKILL_MD}")
        self.text = SKILL_MD.read_text(encoding="utf-8")

    def test_section_2_5_target_detection_exists(self) -> None:
        self.assertIn("## 2.5 目标探测", self.text)

    def test_frontend_manifest_rule_declared(self) -> None:
        """package.json + Vue/React/Angular/... -> frontend."""
        self.assertIn("package.json", self.text)
        for framework in ("Vue", "React", "Angular"):
            self.assertIn(framework, self.text)
        # Rule row must map that manifest to frontend
        self.assertRegex(self.text, r"package\.json.*(?:\n.*)*?frontend")

    def test_backend_manifests_rules_declared(self) -> None:
        """Backend manifests must all be enumerated with backend decision."""
        for manifest in (
            "pom.xml",
            "composer.json",
            "requirements.txt",
            "go.mod",
            "Cargo.toml",
        ):
            self.assertIn(manifest, self.text, f"missing backend manifest: {manifest}")

    def test_monorepo_defaults_to_frontend_with_warning(self) -> None:
        """Both manifests present -> frontend + warning, overridable."""
        self.assertIn("monorepo", self.text)
        # warning path documented
        self.assertIn("warning", self.text)
        # user override flag documented
        self.assertIn("--target backend", self.text)
        self.assertIn("--target frontend", self.text)

    def test_target_gets_persisted_in_report_data_json(self) -> None:
        """探测结果 must land in report-data.json for downstream audit."""
        self.assertIn("report-data.json", self.text)
        # target field is documented
        self.assertIn("project.target", self.text)

    def test_subflow_dispatch_declared(self) -> None:
        """§6.5 declares backend-checks sub-flow with its own check items."""
        self.assertIn("backend-checks", self.text)
        self.assertIn("frontend-checks", self.text)
        self.assertIn("### 6.5", self.text)


class BackendChecksReferenceTests(unittest.TestCase):
    """`references/backend-checks.md` must exist with the five check groups."""

    REF_PATH = (
        PACKAGE_ROOT
        / "components/what-tester-should-do/skills/quality-architecture-gate"
        / "references/backend-checks.md"
    )

    def setUp(self) -> None:
        self.assertTrue(self.REF_PATH.is_file(), f"missing: {self.REF_PATH}")
        self.text = self.REF_PATH.read_text(encoding="utf-8")

    def test_eight_categories_present(self) -> None:
        # PR5: PERFORMANCE / SECURITY / COMPATIBILITY are now first-class test
        # dimensions (split out of NF); all 8 categories must appear in backend-checks.
        for category in ("CODE", "ARCH", "SMOKE", "BUSINESS",
                         "PERFORMANCE", "SECURITY", "COMPATIBILITY", "NF"):
            self.assertIn(category, self.text, f"missing category: {category}")

    def test_layer_terms_present(self) -> None:
        # Common backend layering vocabulary
        for term in ("controller", "service", "repository"):
            self.assertIn(term, self.text.lower())

    def test_health_probe_paths_documented(self) -> None:
        self.assertIn("/health", self.text)


class QualityGateDocumentationContractTests(unittest.TestCase):
    """Current docs must agree with implemented scripts and output ownership."""

    DOCS = (
        SKILL_MD,
        QUALITY_ROOT / "README.md",
        QUALITY_ROOT / "references/output-contract.md",
        PACKAGE_ROOT / "references/skill-index.md",
    )

    def test_script_references_exist_and_removed_detector_stays_removed(self) -> None:
        texts = {
            path: path.read_text(encoding="utf-8")
            for path in self.DOCS
        }
        for path, text in texts.items():
            self.assertNotIn("detect-target.mjs", text, str(path))
            for relative in sorted(set(re.findall(r"scripts/[A-Za-z0-9._-]+\.mjs", text))):
                self.assertTrue((QUALITY_ROOT / relative).is_file(), f"{path}: missing {relative}")

    def test_only_current_invocation_output_root_is_documented(self) -> None:
        for path in self.DOCS:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("frontend-test-report", text, str(path))
        combined = "\n".join(path.read_text(encoding="utf-8") for path in self.DOCS)
        self.assertIn(
            "outputs/skill-invocations/<YYYYMMDD-HHmmss>-quality-architecture-gate/",
            combined,
        )


class ManifestFixtureShapeTests(unittest.TestCase):
    """Sanity check on manifest fixture shape used in the detector doc.

    Not a runtime detector call — just verifies that JSON shapes referenced
    in SKILL.md §2.5 (`dependencies` / `devDependencies` for package.json)
    can be constructed and parsed as the doc claims.
    """

    def test_package_json_vue_shape(self) -> None:
        pkg = {
            "name": "sample",
            "dependencies": {"vue": "^3.4.0"},
        }
        self.assertIn("vue", pkg["dependencies"])

    def test_package_json_react_devdeps_shape(self) -> None:
        pkg = {
            "name": "sample",
            "devDependencies": {"react": "^18.0.0"},
        }
        self.assertIn("react", pkg.get("devDependencies", {}))

    def test_monorepo_both_manifests_present(self) -> None:
        # Doc rule: both frontend + backend manifests exist -> frontend + warning
        files = {"package.json", "pom.xml"}
        has_frontend = "package.json" in files
        has_backend = any(m in files for m in ("pom.xml", "go.mod", "Cargo.toml"))
        self.assertTrue(has_frontend and has_backend)


if __name__ == "__main__":
    unittest.main()
