"""Integration tests for the v14 no-frontmatter frontend protocol format.

Verifies:
  1. Every ``assets/universal/NN-*.md`` protocol ships without YAML frontmatter.
  2. Every protocol body contains the required 12 H2 sections in order.
  3. The protocol map in index.md is consistent with the 45 flat protocol files.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components" / "frontend-hard-spec"
ASSETS = COMPONENT / "assets" / "universal"
sys.path.insert(0, str(COMPONENT / "scripts"))

import inject  # noqa: E402


PROTOCOL_FILE_RE = re.compile(r"^\d{2,3}-[a-z0-9-]+-protocol\.md$")
REQUIRED_SECTIONS = [
    "Scope",
    "Non-Scope",
    "Terms",
    "MUST",
    "MUST NOT",
    "SHOULD",
    "Contract",
    "Checklist",
    "Examples",
    "Anti-patterns",
    "Ownership",
    "Change Policy",
]


class NoFrontmatterProtocolTests(unittest.TestCase):
    """Every shipped protocol must have no frontmatter and valid H2 structure."""

    def setUp(self) -> None:
        self.protocols = sorted(
            p for p in ASSETS.iterdir()
            if p.is_file() and PROTOCOL_FILE_RE.match(p.name)
        )
        self.assertEqual(
            len(self.protocols),
            45,
            f"expected 45 protocol files, saw {len(self.protocols)}",
        )
        self.index_text = (ASSETS / "index.md").read_text(encoding="utf-8")

    def test_every_protocol_has_no_frontmatter(self) -> None:
        for path in self.protocols:
            with self.subTest(protocol=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertFalse(
                    text.startswith("---\n"),
                    f"{path.name}: v14 protocols must not have YAML frontmatter",
                )

    def test_every_protocol_has_required_h2_sections(self) -> None:
        for path in self.protocols:
            with self.subTest(protocol=path.name):
                text = path.read_text(encoding="utf-8")
                sections = [
                    line[3:].strip() for line in text.splitlines()
                    if line.startswith("## ")
                ]
                self.assertEqual(
                    REQUIRED_SECTIONS,
                    sections,
                    f"{path.name}: unexpected H2 sections",
                )

    def test_protocol_map_matches_files(self) -> None:
        docmap = inject.parse_protocol_map(self.index_text)
        self.assertEqual(len(self.protocols), len(docmap))
        expected_filenames = {p.name for p in self.protocols}
        actual_filenames = {meta["filename"] for meta in docmap.values()}
        self.assertEqual(expected_filenames, actual_filenames)

    def test_meta_directory_is_absent(self) -> None:
        meta = ASSETS / "meta"
        self.assertFalse(
            meta.exists(),
            "v14 removed the meta/ elaboration subdirectory",
        )

    def test_stack_overlay_sources_are_explicit_and_bounded(self) -> None:
        stacks = COMPONENT / "assets" / "stacks"
        self.assertEqual(
            {"antdesign", "css", "geist", "vue3"},
            {path.name for path in stacks.iterdir() if path.is_dir()},
        )
        self.assertEqual(8, len(list(stacks.glob("*/*.md"))))


if __name__ == "__main__":
    unittest.main()
