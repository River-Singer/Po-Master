"""Machine-check the package documentation and artifact-registry snapshot."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "manifests/components.lock.yaml").read_text(encoding="utf-8"))
SCHEMAS = ROOT / "components/what-frontend-coding-should-do/references/schemas"


class DocumentGovernanceTests(unittest.TestCase):
    def test_documented_structure_counts_match_authorities(self) -> None:
        contracts = json.loads((SCHEMAS / "document-contracts.json").read_text(encoding="utf-8"))
        index = json.loads((SCHEMAS / "contract-index.json").read_text(encoding="utf-8"))
        role_skills = list((ROOT / "components").glob("*/skills/*/SKILL.md"))
        frontend_protocols = list(
            (ROOT / "components/frontend-hard-spec/assets/universal").glob("*-protocol.md")
        )
        backend_protocols = list(
            (ROOT / "components/backend-hard-spec/assets/universal").glob("*-protocol.md")
        )
        backend_overlays = list(
            (ROOT / "components/backend-hard-spec/assets/stacks").glob("*/*-overlay.md")
        )
        snapshot = {
            "structure_version": MANIFEST["structure_version"],
            "fixed_components": len(MANIFEST["fixed_component_ids"]),
            "role_subskills": len(role_skills),
            "frontend_protocols": len(frontend_protocols),
            "backend_protocols": len(backend_protocols),
            "backend_stack_overlays": len(backend_overlays),
            "frontend_document_types": len(contracts["document_types"]),
            "frontend_machine_paths": len(index["machine_source_paths"]),
        }
        self.assertEqual(
            {
                "structure_version": 23,
                "fixed_components": 9,
                "role_subskills": 9,
                "frontend_protocols": 45,
                "backend_protocols": 32,
                "backend_stack_overlays": 14,
                "frontend_document_types": 100,
                "frontend_machine_paths": 100,
            },
            snapshot,
        )
        for document in (ROOT / "SKILL.md", ROOT / "README.md"):
            text = document.read_text(encoding="utf-8")
            for key, value in snapshot.items():
                self.assertIn(f"{key}: `{value}`", text, f"stale {key} in {document.name}")

    def test_frontend_artifact_registry_is_closed_and_executable(self) -> None:
        contracts = json.loads((SCHEMAS / "document-contracts.json").read_text(encoding="utf-8"))
        index = json.loads((SCHEMAS / "contract-index.json").read_text(encoding="utf-8"))
        rows = index["machine_source_paths"]
        self.assertEqual(set(contracts["document_types"]), {row["document_type"] for row in rows})
        self.assertEqual(len(rows), len({row["path"] for row in rows}))
        defaults = index["registry_defaults"]
        self.assertEqual("what-frontend-coding-should-do", defaults["owner_component"])
        self.assertTrue((ROOT / defaults["producer"]).is_dir())
        self.assertTrue((ROOT / defaults["validator"]).is_file())
        owner = next(
            component for component in MANIFEST["components"]
            if component["component_id"] == defaults["owner_component"]
        )
        active_roots = owner["output_ownership"]["active_roots"]
        for row in rows:
            matches = [root for root in active_roots if row["path"] == root or row["path"].startswith(root + "/")]
            self.assertEqual(1, len(matches), f"registry path lacks one active owner: {row}")

    def test_bp_internal_fork_and_backend_links_are_explicit(self) -> None:
        components = {row["component_id"]: row for row in MANIFEST["components"]}
        bp = components["what-bp-should-do"]
        lock = bp["content_locks"][0]
        self.assertEqual("active", bp["status"])
        self.assertEqual("authoritative-package-source", bp["sync_policy"])
        self.assertEqual("package-internal-fork", lock["source"]["authority"])
        self.assertTrue(lock["source"]["provenance_path"].startswith("package://"))
        self.assertIn(".trellis/spec/guides/product/BP-BLUEPRINT.md", bp["output_ownership"]["active_roots"])
        for relative in ("components/backend-hard-spec/SKILL.md", "components/backend-hard-spec/README.md"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("pomaster-merge-contract", text)
            self.assertIn("../../references/component-contract.md", text)


if __name__ == "__main__":
    unittest.main()
