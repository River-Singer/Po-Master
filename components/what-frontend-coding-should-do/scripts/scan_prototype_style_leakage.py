#!/usr/bin/env python3
r"""Scan prototype-extraction artifacts for Style-Blind leakage (F13, PR-8b).

PR-8b of 08-23-governance-kernel-evolution (PRD chapter 4 / theme A): the
extraction artifact (prototype-ux-content-spec.yaml) is supposed to hold
STYLE-BLIND semantic content - what the prototype MEANS, not how it is painted.
When AI extracts from HTML it leaks implementation noise into the artifact:
CSS declarations, class-name patterns, Tailwind utilities, colour values, px
sizes, style keys. Those leaks were undetectable because nothing scanned the
extracted TEXT for them.

This script is the deterministic half of the fix (the schema fields /
Style-Blind discipline are the convention half). It mirrors the PR-8a
denominator-reconciliation pattern: an independent runnable scanner, opt-in by
artifact presence, wired into ``compile_frontend_prototype_extraction.py
--check`` at the tail.

WHAT is scanned: every human-readable STRING value inside each
``pages[]`` entry (scope/structure/skeleton extractions, surfaces, flows...).
Identifier-ish keys (``id``, ``*_ref``, ``status``, ``page_id``...) are NEVER
scanned - they are locators, not extracted prose.

Blacklist (built-in baseline; value-constraint regexes, deterministic):

  css_declaration   real CSS ``prop: value;`` (requires the property prefix,
                    colon AND trailing semicolon - bare words never match)
  class_name        BEM (``block__elem`` / ``block--mod``) or hash
                    (``css-xxxx`` / ``xxxxxxClass``) class patterns
  tailwind          utility-with-value forms (``p-4`` / ``w-full`` /
                    ``text-sm`` / ``items-center``...) - deliberately NOT the
                    bare words ``flex``/``grid`` which collide with component
                    category names (research gotcha)
  color_value       ``#rrggbb`` / ``rgb()`` / ``hsla()`` literals
  size_literal      ``\d+(px|rem|em)`` strings inside prose
  style_key         style/fontFamily/fontSize/background used as a KEY
                    (``key:`` or ``key=``)

Escape hatch (research requirement): ``style_leakage_whitelist`` at the
ux-content spec top level is a list of EXACT substrings. A finding whose
matched sample contains any whitelist substring is dropped. This absorbs the
three documented false-positive classes (business words colliding with utility
names, token references in token-governed projects, legitimate integer column
widths) without weakening the baseline for everyone else.

Progressive discipline (PRD 12.2, D1 混合式渐进沉淀): the spec's top-level
``style_leakage_enforcement`` selects the mode. Default / absent = ``advisory``:
findings are reported but ``ok`` stays True (warnings only, gate stays green).
``fail_closed`` = findings make ``ok`` False and the compiler --check turns them
into errors. Round one is advisory; projects opt into fail-closed after cleaning
their first-round findings.

Output contract (scanner style, mirrors reconcile_prototype_denominators):

  {"ok": bool, "applicable": bool, "enforcement": "advisory"|"fail_closed",
   "finding_count": int,
   "findings": [{"page", "field_path", "sample", "rule"}], ...}

``applicable`` is False (silent, exit 0) when the ux-content spec is absent or
unparseable - a project without prototype extraction sees zero behaviour change
(PRD 12.3).

Exit codes: 0 = scan completed and (advisory OR no findings); 1 = fail_closed
mode with findings, or an unexpected failure.
"""
from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterator

import yaml

# Force UTF-8 stdout/stderr on Windows so Chinese finding text survives piped
# runs (same pattern as reconcile_prototype_denominators.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

UX_CONTENT_PATH = "outputs/frontend/10_planned/prototype-ux-content-spec.yaml"

# Keys whose values are locators/identifiers, never extracted prose - skipped.
_SKIP_KEYS = frozenset({
    "id", "page_id", "status", "document_type", "schema_version",
    "blueprint_sha256", "updated_at", "prototype_version", "surface_type",
    "enforcement", "style_leakage_enforcement",
})
_SKIP_KEY_SUFFIXES = ("_ref", "_refs", "_id", "_ids", "_sha256")

# --- Blacklist patterns (value-constraint regexes; deterministic) ------------
# css_declaration: require a real property prefix + colon + value + semicolon.
_CSS_DECL_RE = re.compile(
    r"\b(?:color|background(?:-color|-image)?|font(?:-size|-family|-weight)?|"
    r"margin(?:-(?:top|right|bottom|left))?|padding(?:-(?:top|right|bottom|left))?|"
    r"border(?:-(?:width|radius|color|style))?|display|position|"
    r"width|height|top|right|bottom|left|z-index|line-height|"
    r"text-align|vertical-align|overflow|flex-direction|gap)\s*:\s*[^;\n]{1,60};",
    re.IGNORECASE,
)
# class_name: BEM block__elem / block--mod, or hash css-xxxx / xxxxxxClass.
_CLASS_BEM_RE = re.compile(r"\b[a-z][a-z0-9]+(?:__[\w-]+|--[\w-]+)\b")
_CLASS_HASH_RE = re.compile(r"\bcss-[0-9a-f]{4,}\b|\b[a-z0-9]{6,}Class\b")
# tailwind: utility-WITH-value forms only (never bare flex/grid - those collide
# with component category names per research gotcha #1).
_TAILWIND_RE = re.compile(
    r"\b(?:"
    r"[pm][xytrbl]?-\d+(?:\.\d)?"               # p-4, px-2, mt-1.5
    r"|gap-\d+|space-[xy]-\d+"                  # gap-4, space-x-2
    r"|w-(?:full|screen|\d+)|h-(?:full|screen|\d+)"  # w-full, h-screen, w-1/2-ish
    r"|(?:text|bg|border|rounded|shadow|font)-(?:xs|sm|base|lg|xl|\d+xl|\d+)\b"
    r"|(?:items|justify|content|self)-(?:start|end|center|between|around|stretch)"
    r"|(?:col|row)-(?:span|start|end)-\d+"
    r")\b",
    re.IGNORECASE,
)
# color_value: hex / rgb() / hsl() literals.
_COLOR_RE = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\(", re.IGNORECASE
)
# size_literal: \d+(px|rem|em) inside prose.
_SIZE_RE = re.compile(r"\b\d+(?:\.\d+)?(?:px|rem|em)\b", re.IGNORECASE)
# style_key: style/font keys used as a KEY (key: or key=).
_STYLE_KEY_RE = re.compile(
    r"\b(?:style|fontFamily|fontSize|fontWeight|lineHeight|backgroundColor)\s*[:=]",
)

_RULES: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    ("css_declaration", _CSS_DECL_RE),
    ("class_name_bem", _CLASS_BEM_RE),
    ("class_name_hash", _CLASS_HASH_RE),
    ("tailwind_utility", _TAILWIND_RE),
    ("color_value", _COLOR_RE),
    ("size_literal", _SIZE_RE),
    ("style_key", _STYLE_KEY_RE),
)

_SAMPLE_LEN = 48


class StyleLeakageError(ValueError):
    """Raised on unexpected scan failure (fail-closed driver only)."""


def _load_spec(root: Path) -> Any:
    path = root.joinpath(*UX_CONTENT_PATH.split("/"))
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
        return yaml.safe_load(text)
    except (OSError, yaml.YAMLError, UnicodeError):
        return None


def _iter_prose(node: Any, path: str) -> Iterator[tuple[str, str]]:
    """Yield (field_path, string_value) for every human-readable string under
    *node*, skipping identifier/locator keys."""
    if isinstance(node, dict):
        for key, value in node.items():
            if not isinstance(key, str):
                continue
            lowered = key.lower()
            if lowered in _SKIP_KEYS or any(
                lowered.endswith(sfx) for sfx in _SKIP_KEY_SUFFIXES
            ):
                continue
            child_path = f"{path}.{key}" if path else key
            yield from _iter_prose(value, child_path)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _iter_prose(item, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def _all_matches(text: str) -> list[tuple[str, str]]:
    """Return one (rule, sample) per blacklist rule that hits *text*.

    One representative sample per rule (not per occurrence) keeps a heavily
    leaked field actionable without flooding the report: fix the flagged rule,
    re-scan to confirm. Bounded at len(_RULES) findings per string.
    """
    hits: list[tuple[str, str]] = []
    for rule, pattern in _RULES:
        match = pattern.search(text)
        if match:
            sample = match.group(0)
            if len(sample) > _SAMPLE_LEN:
                sample = sample[:_SAMPLE_LEN] + "..."
            hits.append((rule, sample))
    return hits


def _whitelisted(sample: str, whitelist: list[str]) -> bool:
    return any(token and token in sample for token in whitelist)


def scan_prototype_style_leakage(root: Path | str) -> dict[str, Any]:
    """Scan the ux-content spec's per-page prose for style leakage."""
    root = Path(root)
    report: dict[str, Any] = {
        "ok": True,
        "applicable": False,
        "enforcement": "advisory",
        "finding_count": 0,
        "findings": [],
    }
    spec = _load_spec(root)
    if not isinstance(spec, dict):
        return report  # opt-in by file presence: silent when absent/unparseable.

    report["applicable"] = True
    enforcement = spec.get("style_leakage_enforcement")
    if enforcement == "fail_closed":
        report["enforcement"] = "fail_closed"
    whitelist = [
        token for token in (spec.get("style_leakage_whitelist") or [])
        if isinstance(token, str) and token
    ]

    pages = spec.get("pages")
    page_list = pages if isinstance(pages, list) else []
    findings: list[dict[str, Any]] = []
    for index, page in enumerate(page_list):
        if not isinstance(page, dict):
            continue
        page_id = page.get("page_id")
        page_label = page_id if isinstance(page_id, str) and page_id else f"pages[{index}]"
        for field_path, text in _iter_prose(page, ""):
            for rule, sample in _all_matches(text):
                if _whitelisted(sample, whitelist) or _whitelisted(text, whitelist):
                    continue
                findings.append({
                    "page": page_label,
                    "field_path": field_path,
                    "sample": sample,
                    "rule": rule,
                })

    report["findings"] = findings
    report["finding_count"] = len(findings)
    if findings and report["enforcement"] == "fail_closed":
        report["ok"] = False
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run the style-leakage scan (default mode; kept for CLI symmetry with the compiler).",
    )
    args = parser.parse_args(argv)

    try:
        report = scan_prototype_style_leakage(args.project_root)
    except (OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
