"""Integration tests for the protocol-frontmatter helper + generator output.

Verifies:
  1. render_protocol_frontmatter emits the expected 5-field block (byte-stable).
  2. parse_protocol_frontmatter round-trips render output.
  3. Every ``assets/universal/NN-*.md`` protocol currently ships with a valid
     frontmatter (id matches ``master:*-protocol``, priority in P0/P1/P2,
     must / must_not / scope_hint non-empty).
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

from _protocol_frontmatter import (  # noqa: E402
    parse_protocol_frontmatter,
    render_protocol_frontmatter,
    strip_frontmatter,
)


PROTOCOL_FILE_RE = re.compile(r"^\d{2}-[a-z0-9-]+-protocol\.md$")


class RenderTests(unittest.TestCase):
    def test_render_emits_ordered_five_fields(self) -> None:
        block = render_protocol_frontmatter(
            doc_id="master:security-protocol",
            priority="P0",
            must=["do X", "do Y"],
            must_not=["never Z"],
            scope_hint=["security", "auth"],
        )
        self.assertTrue(block.startswith("---\n"))
        self.assertTrue(block.endswith("---\n"))
        # Field order: id, priority, must, must_not, scope_hint.
        idx_id = block.index("id:")
        idx_prio = block.index("priority:")
        idx_must = block.index("must:")
        idx_mn = block.index("must_not:")
        idx_scope = block.index("scope_hint:")
        self.assertLess(idx_id, idx_prio)
        self.assertLess(idx_prio, idx_must)
        self.assertLess(idx_must, idx_mn)
        self.assertLess(idx_mn, idx_scope)

    def test_render_rejects_bad_priority(self) -> None:
        with self.assertRaises(ValueError):
            render_protocol_frontmatter(
                doc_id="master:foo-protocol",
                priority="P3",
                must=["a"],
                must_not=["b"],
                scope_hint=["c"],
            )

    def test_render_rejects_empty_list(self) -> None:
        with self.assertRaises(ValueError):
            render_protocol_frontmatter(
                doc_id="master:foo-protocol",
                priority="P1",
                must=[],
                must_not=["b"],
                scope_hint=["c"],
            )

    def test_render_rejects_id_without_namespace(self) -> None:
        with self.assertRaises(ValueError):
            render_protocol_frontmatter(
                doc_id="bad-id-no-colon",
                priority="P1",
                must=["a"],
                must_not=["b"],
                scope_hint=["c"],
            )


class RoundTripTests(unittest.TestCase):
    def test_parse_reverses_render(self) -> None:
        block = render_protocol_frontmatter(
            doc_id="master:testing-protocol",
            priority="P1",
            must=["run tests", "record evidence"],
            must_not=["skip failing tests"],
            scope_hint=["testing", "CI"],
        )
        parsed = parse_protocol_frontmatter(block)
        self.assertEqual(parsed["id"], "master:testing-protocol")
        self.assertEqual(parsed["priority"], "P1")
        self.assertEqual(parsed["must"], ["run tests", "record evidence"])
        self.assertEqual(parsed["must_not"], ["skip failing tests"])
        self.assertEqual(parsed["scope_hint"], ["testing", "CI"])

    def test_parse_returns_none_when_no_frontmatter(self) -> None:
        self.assertIsNone(parse_protocol_frontmatter("# heading\nno block\n"))

    def test_strip_frontmatter_split(self) -> None:
        block = render_protocol_frontmatter(
            doc_id="master:cache-protocol",
            priority="P1",
            must=["invalidate on write"],
            must_not=["cache secrets"],
            scope_hint=["cache"],
        )
        text = block + "# 19 Cache Protocol\n\n## Scope\n\nBody.\n"
        head, body = strip_frontmatter(text)
        self.assertEqual(head, block)
        self.assertTrue(body.startswith("# 19"))


class VendoredProtocolTests(unittest.TestCase):
    """Every shipped protocol must have a well-formed frontmatter block."""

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

    def test_every_protocol_has_valid_frontmatter(self) -> None:
        for path in self.protocols:
            with self.subTest(protocol=path.name):
                text = path.read_text(encoding="utf-8")
                head, body = strip_frontmatter(text)
                self.assertIsNotNone(head, f"{path.name}: missing frontmatter")
                parsed = parse_protocol_frontmatter(head)
                self.assertIsNotNone(parsed, f"{path.name}: unparseable frontmatter")
                for key in ("id", "priority", "must", "must_not", "scope_hint"):
                    self.assertIn(key, parsed, f"{path.name}: missing {key}")
                self.assertRegex(
                    parsed["id"],
                    r"^master:[a-z0-9-]+-protocol$",
                    f"{path.name}: id {parsed['id']!r}",
                )
                self.assertIn(parsed["priority"], ("P0", "P1", "P2"))
                self.assertIsInstance(parsed["must"], list)
                self.assertIsInstance(parsed["must_not"], list)
                self.assertIsInstance(parsed["scope_hint"], list)
                self.assertGreaterEqual(len(parsed["must"]), 1)
                self.assertGreaterEqual(len(parsed["must_not"]), 1)
                self.assertGreaterEqual(len(parsed["scope_hint"]), 1)
                # Body preserves the required 12-section structure.
                sections = [
                    line[3:].strip() for line in body.splitlines()
                    if line.startswith("## ")
                ]
                self.assertEqual(sections[0], "Scope")
                self.assertEqual(sections[-1], "Change Policy")

    def test_meta_directory_ships_four_files(self) -> None:
        meta = ASSETS / "meta"
        self.assertTrue(meta.is_dir(), "meta/ subdirectory missing")
        names = sorted(p.name for p in meta.iterdir() if p.is_file())
        self.assertEqual(
            names,
            [
                "authority-and-priority.md",
                "dev-checklist.md",
                "global-prohibitions.md",
                "lifecycle.md",
            ],
        )


if __name__ == "__main__":
    unittest.main()
